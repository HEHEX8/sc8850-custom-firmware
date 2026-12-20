#!/usr/bin/env python3
"""改造ファームの書き込み部 (tools/custom/sc8850_usbflash.py) を通して、USB で SC-8850 のプログラムのフラッシュを更新する:
本体のページのハッシュを読み、新しい像と違う所だけを送り、確定させ、再起動の後にハッシュを確かめる。本体に書き込み部の
入ったビルド (Build 0033 以降) が要る。最初の 1 つは DIN のアップデーターで入れる。

    local/venv/bin/python tools/firmware/sc8850_usbflash_send.py hash [IMAGE]          (本体のページと IMAGE を比べる)
    local/venv/bin/python tools/firmware/sc8850_usbflash_send.py send IMAGE [--base OLD.bin] [--dry-run]
    local/venv/bin/python tools/firmware/sc8850_usbflash_send.py recover            (開発機: 中のハブをつなぎ直させて待つ)
    ... hash|send DATA.bin --device data     データ ROM (2 MiB、512 ページ) を書く (Build 0107 から、第 108 回)。元の像は
                                             local/rom/stock/sc8850_data.bin と local/builds/xgdata/*.bin から探す

本体とは local/bin/sysexio で "Part A" を通して話す (背面のスイッチは USB、Build 0019 以降のクラス準拠 / class-compliant のポート)。
本体に何が入っているかはハッシュで探す: local/builds/ の下で 256 ページのハッシュがすべて合うビルドを元とし、それと違う語
だけを送る。見つからなければ (または合わないページは) 4 KiB のページをまるごと送る。
"""
import argparse
import glob
import os
import re
import struct
import subprocess
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
import sc8850_usbflash as UF  # noqa: E402
import paths  # noqa: E402

ROOT = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..'))
SYSEXIO = os.path.join(ROOT, 'local', 'bin', 'sysexio')
PORT = 'Part A'
PAGE, PAGES, BLOCK = 0x1000, 256, 0x10000
MAXDATA = 224                       # STORE 1 つの中身のバイト数 (詰めて 256 + 12)
GAP = 16                            # この数までの変わらないバイトは、新しい記録を始めずに前の記録へまとめる
BEGIN, STORE, STATUS, HASH, COMMIT = range(5)
ERRORS = {0: 'なし', 1: 'STORE が短すぎる', 2: '位置 / 数がおかしい', 3: '仮置きの場所がいっぱい', 0x10: 'COMMIT が合わない'}


def dt1(cmd, data=b''):
    body = bytes([0x30, cmd, 0x00]) + bytes(data)
    return bytes([0xF0, 0x41, 0x10, 0x45, 0x12]) + body + bytes([(-sum(body)) & 0x7f, 0xF7])


def sept(v, n):
    return bytes((v >> (7 * k)) & 0x7f for k in reversed(range(n)))


def unsept(b):
    v = 0
    for x in b:
        v = v << 7 | x
    return v


def pack(d):
    out = bytearray()
    for i in range(0, len(d), 7):
        g = d[i:i + 7]
        out.append(sum(((x >> 7) & 1) << k for k, x in enumerate(g)))
        out += bytes(x & 0x7f for x in g)
    return bytes(out)


def page_hash(img, page):
    s1 = s2 = 0
    for (w,) in struct.iter_unpack('>H', img[page * PAGE:(page + 1) * PAGE]):
        s1 = (s1 + w) & 0xffffffff
        s2 = (s2 + s1) & 0xffffffff
    return ((s2 << 16) | (s1 & 0xffff)) & 0xffffffff


def hashes(img):
    return [page_hash(img, p) for p in range(PAGES)]


def replies(lines):
    """sysexio / xptrace の出力の中の本体の DT1 の返事 (30 7F cc) から [(命令, 中身)]。"""
    out = []
    for line in lines:
        m = re.search(r'F0 41 [0-9A-F]{2} 45 12 30 7F ([0-9A-F ]+?) F7', line.upper())
        if m:
            b = bytes.fromhex(m.group(1))
            if (0x30 + 0x7f + sum(b[:-1]) + b[-1]) & 0x7f == 0:
                out.append((b[0], b[1:-1]))
    return out


def status(payload):
    return dict(version=payload[0], error=payload[1], count=unsept(payload[2:5]), sum=unsept(payload[5:10]),
                used=unsept(payload[10:13]))


def module_hashes(rep, data=False):
    got = {}
    for cmd, p in rep:
        if cmd == HASH and len(p) == 1 + 16 * 5 and bool(p[0] & 32) == data:
            for k in range(16):
                got[(p[0] & 31) * 16 + k] = unsept(p[1 + 5 * k:6 + 5 * k])
    return got


def records(new, pages, base=None):
    """ページを new のものにする (位置, バイト列) の記録: base との語の違いか、ページまるごと。"""
    out = []
    for p in sorted(pages):
        lo, hi = p * PAGE, (p + 1) * PAGE
        if base is None:
            runs = [(lo, hi)]
        else:
            runs, start, last = [], None, None
            for o in range(lo, hi, 2):
                if new[o:o + 2] != base[o:o + 2]:
                    if start is not None and o - last > GAP:
                        runs.append((start, last))
                        start = None
                    start = o if start is None else start
                    last = o + 2
            if start is not None:
                runs.append((start, last))
        for s, e in runs:
            for o in range(s, e, MAXDATA):
                out.append((o, bytes(new[o:min(o + MAXDATA, e)])))
    return out


DEVICE = 'program'                  # --device data でデータ ROM (BEGIN に 1 を付け、HASH のブロックは 32 から)


def npages():
    return 512 if DEVICE == 'data' else PAGES


def size():
    return 0x200000 if DEVICE == 'data' else 0x100000


def stage_messages(recs):
    # BEGIN: 書き込む先 (0 プログラム ROM / 1 データ ROM) と全体の記録の数 (2026-12-19 から。0174 より後の開発版は転送中の画面の棒に使う、
    # それより前の書き込み部は 1 バイト目しか読まない)
    msgs = [dt1(BEGIN, bytes([1 if DEVICE == 'data' else 0]) + sept(len(recs), 3))] + [dt1(STORE, sept(o, 3) + pack(d)) for o, d in recs] + [dt1(STATUS)]
    total = sum(o + sum(d) for o, d in recs) & 0xffffffff
    return msgs, len(recs), total


def find_base(got):
    if DEVICE == 'data':
        paths_ = [os.path.join(paths.ROMS, 'sc8850_data.bin')] + sorted(glob.glob(os.path.join(ROOT, 'local', 'builds', 'xgdata', '*.bin')))
    else:
        paths_ = sorted(glob.glob(os.path.join(ROOT, 'local', 'builds', '**', 'R01678145*.bin'), recursive=True))
    for path in paths_:
        img = open(path, 'rb').read()
        if len(img) == size() and all(page_hash(img, p) == h for p, h in got.items()):
            return path, img
    return None, None


# --- sysexio を通した本体 -----------------------------------------------------------------------------------------

STAGE_LIMIT = 76000                 # 本体の仮置きの場所に入る記録のバイト数 (頭を含めて 80 KiB)


def talk(msgs, listen=1.5, gap_ms=0):
    """メッセージを送り (sysexio は 1 つごとに 50 ms と gap_ms 待つ)、本体の返事を返す。"""
    args = [SYSEXIO, PORT] + sum([[m.hex(' ')] + ([f'wait:{gap_ms}'] if gap_ms else []) for m in msgs], []) + [f'listen:{listen}']
    p = subprocess.run(args, capture_output=True, text=True)
    if p.returncode:
        raise RuntimeError(p.stdout + p.stderr)
    return replies(l for l in p.stdout.splitlines() if ' IN ' in l)


# 開発機 (中に USB ハブ、IC4 の RESET と GP0 の間にダイオード) では、再起動の後に SC-8850 がハブの下で認識されないことがあり、
# ハブごとつなぎ直すと必ず戻る (local/builds/build78/README.md)。tools/hwtest/usbhubreset.swift をパスワードなしの sudo で動かせる
# ようにしてあれば (置き場所は paths の hubreset、既定 /usr/local/libexec/usbhubreset)、答えないときに自動で使う
HUBRESET = paths.get('hubreset', '/usr/local/libexec/usbhubreset')


def hub_reset():
    """中のハブをつなぎ直させる。sudo の設定がなければ何もしない (False)"""
    if not os.path.exists(HUBRESET):
        return False
    p = subprocess.run(['sudo', '-n', HUBRESET, '--capture'], capture_output=True, text=True)
    return p.returncode == 0


def wait_module(tries=150, hub_after=15.0):
    """本体が 256 ページのハッシュに答えるまで待つ。hub_after 秒たっても答えなければ一度だけハブをつなぎ直させる"""
    t0, hub_done, got = time.time(), False, {}
    for _ in range(tries):
        got = read_hashes()
        if len(got) == PAGES:
            return got
        if not hub_done and time.time() - t0 > hub_after:
            hub_done = True
            if hub_reset():
                print('答えないので中のハブをつなぎ直させた')
                time.sleep(3)
    return got


def read_hashes(tries=1, data=False):
    got = {}
    n = 512 if data else PAGES
    for _ in range(tries):
        try:
        # 1 ブロックずつ: 16 個の返事を一度に求めると出力があふれる (エミュ: 10 ms では 16 のうち 8、100 ms なら全部)
            blocks = [32 + b for b in range(32)] if data else list(range(16))
            got = module_hashes(talk([dt1(HASH, bytes([b])) for b in blocks], listen=1.0, gap_ms=50), data)
        except RuntimeError:            # 本体が再起動する間、USB のポートは消えたり現れたりする
            got = {}
        if len(got) == n:
            return got
        time.sleep(1)
    return got


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('mode', choices=['hash', 'send', 'recover'])
    ap.add_argument('image', nargs='?')
    ap.add_argument('--base', help='本体に入っている像 (既定: local/builds/ の下からハッシュで探す)')
    ap.add_argument('--dry-run', action='store_true')
    ap.add_argument('--device', choices=['program', 'data'], default='program')
    a = ap.parse_args()
    global DEVICE
    DEVICE = a.device
    data = DEVICE == 'data'
    NP = npages()
    if a.mode == 'recover':                 # 答えないときにハブをつなぎ直させて待つ
        print('成功' if hub_reset() and len(wait_module(tries=20, hub_after=1e9)) == PAGES else '失敗')
        return
    try:
        got = read_hashes(tries=3, data=data)   # 返事がときどき落ちる: 聞き直す
    except RuntimeError as e:
        sys.exit(str(e))
    if len(got) != NP:
        sys.exit(f'本体は {NP} ページのハッシュのうち {len(got)} しか答えなかった: USB の書き込み部が入っていない (または USB / Part A でない'
                 + (' か、データ ROM の書き込み部がない: Build 0107 以降)' if data else ')'))
    path, base = (a.base, open(a.base, 'rb').read()) if a.base else find_base(got)
    print('本体に入っているもの:', os.path.relpath(path, ROOT) if path else 'local/builds/ の下に合うビルドがない')
    if not a.image:
        return
    new = open(a.image, 'rb').read()
    assert len(new) == size()
    diff = [p for p in range(NP) if got[p] != page_hash(new, p)]
    print(f'{a.image} と違うページが {len(diff)}:', ' '.join(f'{p * PAGE + (0xd00000 if data else 0x200000):x}' for p in diff))
    if a.mode == 'hash' or not diff:
        return
    if not data and not UF.present(new) and not a.dry_run:
        sys.exit(f'{a.image} には USB の書き込み部がない: 入れると、その後は DIN でしか更新できない。送らなかった。')
    if base is not None and any(page_hash(base, p) != got[p] for p in diff):
        base = None
    recs = records(new, diff, base)
    blocks = sorted({o >> 16 for o, _ in recs})
    while len(blocks) > 1 and sum(len(d) + 16 for o, d in recs) > STAGE_LIMIT:
        blocks.pop()                    # 仮置きの場所は 80 KiB: ほかのブロックは次の send で送る
        recs = [(o, d) for o, d in recs if o >> 16 in blocks]
    if len(blocks) < len({o >> 16 for o, _ in records(new, diff, base)}):
        print(f'仮置きの場所に違いが全部は入らない: 今回はブロック {blocks} だけ。残りはもう一度 send する')
    msgs, count, total = stage_messages(recs)
    nbytes = sum(len(d) for _, d in recs)
    print(f'記録 {count}、{nbytes} バイト ({"語の違い" if base is not None else "ページまるごと"})、'
          f'ブロック {sorted({o >> 16 for o, _ in recs})}')
    if a.dry_run:
        return
    t0 = time.time()
    try:
        st = [status(p) for c, p in talk(msgs) if c == STATUS]
    except RuntimeError as e:
        sys.exit(str(e))
    if not st or st[-1]['error'] or st[-1]['count'] != count or st[-1]['sum'] != total:
        sys.exit(f'仮置きに失敗: {st[-1] if st else "STATUS の返事がない"} (数 {count}、和 {total:#x} のはず)。何も書いていない')
    print(f'{time.time() - t0:.1f} 秒で仮置きした。確定させる')
    talk([dt1(COMMIT, sept(count, 3) + sept(total, 5))], listen=0.5)
    # 2026-10-18 からの書き込み部は再起動しない: 画面に "* Update complete! *" と "Turn the power off and on again." を出して止まる
    # (ウォッチドッグの再起動ではサブ MCU が本当にはリセットされず、3〜4 割で USB が戻らないため、local/builds/build75/README.md)。
    # それより前の書き込み部は自分で再起動する。どちらも、本体が答えるようになるまで待ってから照合する
    time.sleep(3 + len({o >> 16 for o, _ in recs}))   # 消去は 1 ブロック約 1 秒
    print('書き込んだ。本体が答えるまで待つ (開発版は自分で再起動する。答えなければ recover)')
    after = wait_module()
    if data:                                # 本体が答えたら、データ ROM のページを読み直す
        after = read_hashes(tries=5, data=True)
    bad = [p for p in range(NP) if after.get(p) != page_hash(new, p)]
    if bad:
        sys.exit(f'更新の後で {len(bad)} ページが違う (または答えない): {bad[:16]}。'
                 '本体の電源を入れ直してから hash を走らせる。もう一度 send するか、起動しなければ DIN のアップデーターで。')
    print(f'{time.time() - t0:.1f} 秒で終わった: {NP} ページすべて合う')


if __name__ == '__main__':
    main()
