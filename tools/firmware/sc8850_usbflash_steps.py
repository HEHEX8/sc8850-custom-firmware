#!/usr/bin/env python3
"""USB の書き換えで、差の大きい版へ移るときの途中の像を作る (2026-12-19)。

書き込み部の預かり場所は 80 KiB (送り手の STAGE_LIMIT)。それより大きい差を送り手 (sc8850_usbflash_send.py) にそのまま渡すと、若いブロックから
何回かに分けて書く。途中の像は古い版と新しい版の混ざりもの (例: 新しい版のフックが、まだ書いていない場所へ跳ぶ) になり、起動しないと USB では戻せない。
ここでは、どの途中の像も「古い版そのもの」か「新しい版そのもの」として動く順に分ける。
  準備:     古い版が使わない場所 (古い版で長い FF の並びの中) に、新しい版の中身を書く。古い版の動きは変わらない。何回に分けてもよい
  切り替え: 古い版が使う場所のうち、新しい版で変わり、新しい版も使う語。1 回で書く (預かり場所に収まらなければ作らない)
  後片付け: 新しい版が使わない場所 (新しい版で長い FF の並び) に残った古い中身を、新しい版のとおりにする。何回に分けてもよい
「使わない」= 長さ FREE_RUN 語以上の FFFF の並びの中 (コードや表の中のたまたまの FFFF は、使っているものとして扱う)。

    local/venv/bin/python tools/firmware/sc8850_usbflash_steps.py OLD.bin NEW.bin OUT_DIR
        → OUT_DIR/step1.bin, step2.bin, … (最後は NEW.bin と同じ)。実機では順に
          local/venv/bin/python tools/firmware/sc8850_usbflash_send.py send OUT_DIR/stepN.bin --base <ひとつ前の像>
          (各段のあと電源を入れ直す。汎用版の形の書き込み部は書き終えたら止まる)
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
import sc8850_usbflash_send as H  # noqa: E402

FREE_RUN = 32                    # この語数以上の FFFF の並びを「使わない場所」とみなす
RECORD_COST = 16                 # 送り手の預かりの見積もりの 1 記録あたりの上乗せ (sc8850_usbflash_send の STAGE_LIMIT の数え方)


def words(img):
    return [int.from_bytes(img[i:i + 2], 'big') for i in range(0, len(img), 2)]


def free_mask(w):
    """語ごとに、長い FFFF の並びの中なら True"""
    out = [False] * len(w)
    i = 0
    while i < len(w):
        if w[i] == 0xffff:
            j = i
            while j < len(w) and w[j] == 0xffff:
                j += 1
            if j - i >= FREE_RUN:
                out[i:j] = [True] * (j - i)
            i = j
        else:
            i += 1
    return out


def cost(img_a, img_b):
    """img_a から img_b へ送るときの預かりの量 (送り手と同じ数え方)"""
    diff = [p for p in range(H.PAGES) if H.page_hash(img_a, p) != H.page_hash(img_b, p)]
    return sum(len(d) + RECORD_COST for _, d in H.records(img_b, diff, img_a))


def chunks(cur, target_words, idx, limit):
    """idx の語を target_words の値にする途中の像を、預かり場所に収まるようにブロックの順で分けて作る"""
    out = []
    byblock = {}
    for i in idx:
        byblock.setdefault((2 * i) >> 16, []).append(i)
    pending = sorted(byblock)
    while pending:
        nxt = bytearray(cur)
        took = []
        for blk in pending:
            trial = bytearray(nxt)
            for i in byblock[blk]:
                trial[2 * i:2 * i + 2] = target_words[i].to_bytes(2, 'big')
            if took and cost(cur, trial) > limit:
                break
            nxt = trial
            took.append(blk)
        assert cost(cur, nxt) <= limit or len(took) == 1, '1 ブロックでも預かり場所に収まらない'
        pending = [b for b in pending if b not in took]
        out.append(bytes(nxt))
        cur = bytes(nxt)
    return out, cur


def plan(old, new, limit=H.STAGE_LIMIT):
    wo, wn = words(old), words(new)
    fo, fn = free_mask(wo), free_mask(wn)
    diff = [i for i in range(len(wo)) if wo[i] != wn[i]]
    prep = [i for i in diff if fo[i]]                          # 古い版が使わない
    clean = [i for i in diff if not fo[i] and fn[i]]           # 古い版は使うが、新しい版は使わない (切り替えの後に)
    switch = [i for i in diff if not fo[i] and not fn[i]]      # 両方が使う: 1 回で
    steps = []
    a, cur = chunks(old, wn, prep, limit)
    steps += [('準備', s) for s in a]
    sw = bytearray(cur)
    for i in switch:
        sw[2 * i:2 * i + 2] = wn[i].to_bytes(2, 'big')
    c = cost(cur, bytes(sw))
    if c > limit:
        raise SystemExit(f'切り替えの差 {c} バイトが預かり場所 {limit} に収まらない: この 2 つの版の間は USB では安全に移れない')
    if switch:
        steps.append(('切り替え', bytes(sw)))
        cur = bytes(sw)
    b, cur = chunks(cur, wn, clean, limit)
    steps += [('後片付け', s) for s in b]
    assert cur == new
    return steps, dict(prep=len(prep), switch=len(switch), clean=len(clean), switch_cost=c)


if __name__ == '__main__':
    old, new, out = open(sys.argv[1], 'rb').read(), open(sys.argv[2], 'rb').read(), sys.argv[3]
    steps, st = plan(old, new)
    os.makedirs(out, exist_ok=True)
    prev = old
    print(f'語の数: 準備 {st["prep"]}、切り替え {st["switch"]} (預かり {st["switch_cost"]} バイト / 上限 {H.STAGE_LIMIT})、後片付け {st["clean"]}')
    for k, (kind, img) in enumerate(steps, 1):
        p = os.path.join(out, f'step{k}.bin')
        open(p, 'wb').write(img)
        print(f'step{k}.bin  {kind}  預かり {cost(prev, img)} バイト')
        prev = img
