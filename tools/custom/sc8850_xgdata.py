#!/usr/bin/env python3
"""データ ROM (R01561945、sc8850_data.bin) の XG の表 (マップ 9 = LSB 119) を MU に近づけた像を作る。

    local/venv/bin/python tools/custom/sc8850_xgdata.py [OUT.bin] [--stage fallback] [--xg1] [--build N] [--when 日時] [--generic]

版の欄 (末尾 0x1fffd0-、TEST 画面の PRM と書き換え画面の日時) に、版 112C (改造の印、純正は 0112)、ビルドの番号 N、
作った時刻 (--when は昔の像を作り直すときだけ) を入れる (2026-10-21、第 108 回)。
番号はデータ ROM の通し番号で、0001 から 10 進 (画面は 16 進の数字で出すので BCD で入れる)。中身の版 (xg1 / xg2 ...) とは別に、作るたびに 1 ずつ増やす
(ユーザーの指示、2026-10-21)。OUT を省くと local/builds/xgdata/sc8850_data_dNNNN.bin、番号は今ある dNNNN の最大 + 1 (--build で指定もできる)。
--generic は汎用版 (配布用) の像: 版を 112A (プログラム ROM の汎用版の 113A に合わせる) にし、番号は汎用版だけの通し番号
(local/builds/xgdata/sc8850_data_gdNNNN.bin、0001 から)。中身は同じ段を当てるので開発版と同じ (ユーザーの指示、2026-12-16)。

既定は xg2 (プログラム側の tools/custom/sc8850_xgbank.py と組む版、第 106 回): msb 64 / 65 の行 (Other Waves) も埋め、
MSB 126 のキット (sc8850_xgbank.MAP126 の行の番号 122〜124) を足す。--xg1 は第 105 回の xg1 (どの Build とも組める) を作る。
xg2 を xgbank の無いプログラムで使うと、XG の LSB 64 / 65 がユーザー音色の道で表を読み、別の音色になる。

段階 (--stage、既定は全部、この順に当てる):
- voices: 8850 の XG の表に無い MU の XG 音色に、近い 8850 の音色を当てる (local/definitions/xg_fill_choices.txt)。
  表を持つ行はその表に書く。表の無い行は、使われない旧形式の表 0 / 1 (0xfc4ce-0xfc6ce、第 40 回で未読を確認) を
  基本の音色の写しにして当てる (2 行まで、当てる数の多い行から)。xg1 では msb 64 / 65 の行は当てられない (下の KEEP_ROWS)。
- kits: MU の XG キット (MSB 127) のうち 8850 に無いものに、近い 8850 のキットを当てる (KITS)。
  無い番号 (0〜119、0 始まり) は Standard Kit (通し番号 89) に落とす。MSB 126 (SFX と Techno / Sakura ほか) は
  プログラムが PC + 119 / 120 で行の外を引くので、データ ROM では足せない。
  キットの選び方: 0x10a4ce = LSB → ドラムの行、0x10a54e + 0x80·行 = PC → 通し番号、0x10a3ce = 通し番号 → キット・レコード (u16)。
  XG は行 4 (0x10a74e)。通し番号の空きは 109〜127。
- fallback: 表にない XG の音色を、MU と同じく基本の音色 (XG LSB 0 = 表 160 の同じ番号) に落とす。
  無いバンク (マップ 9 の MSB 行の 0xFF) は表 160 を指させ、あるバンクの空き (0xFFFF) は表 160 の項目で埋める。
  SFX (msb 125 = 表 204) と、プログラム側でユーザー音色に回る msb 64 / 65 (表 167 / 174) はそのまま。
最後の語は検査和 (語の和、ブート ROM の書き換えモードが確かめる) に直す。
マップ 9 の表 160〜204 はほかのマップと共有していない (第 105 回)。GS の LSB 119 も同じ表を引くので、そちらも変わる。
"""
import argparse
import datetime
import os
import re
import struct
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
import paths  # noqa: E402

SEL = 0x109dce            # 選択表: LSB → マップ、その後ろに 0x80 ずつマップごとの MSB → 表の番号
PROG = 0xfc4ce            # プログラム表: 0x100 B ずつ、u16 BE x 128
XG_MAP = 9
XG_BASE_TABLE = 160       # XG LSB 0 の表
KEEP_ROWS = {64, 65, 125} # 埋めない行: 64 / 65 はプログラム側でユーザー音色に回る (項目の意味が違う)、125 は SFX
FREE_TABLES = [0, 1]      # 使われない旧形式の表
CHOICES = os.path.join(paths.ROOT, 'local', 'definitions', 'xg_fill_choices.txt')
KIT0 = 0x10a84e           # キット・レコード 0x50c B ずつ
KIT_SLOT = 0x10a3ce       # 通し番号 → キット・レコード (u16 BE x 128)
KIT_ROW = 0x10a54e        # 行ごとの PC → 通し番号 (0x80 B ずつ)
XG_KIT_ROW = 4
XG_STD_SLOT = 89
# MU の PC (0 始まり): (名前, 当てるもの)。('slot', n) は今ある通し番号、('kit', k) は新しい通し番号でキット・レコード k
KITS = {
    9: ('DarkRKit', ('slot', 91)),        # room kit
    17: ('RockKit2', ('slot', 92)),       # rock kit
    26: ('AnlgKit2', ('kit', 11)),        # TR-808
    27: ('DanceKit', ('kit', 12)),        # DANCE
    28: ('HipHpKit', ('kit', 4)),         # HIP HOP
    29: ('JunglKit', ('kit', 5)),         # JUNGLE
    30: ('ApogeeKt', ('kit', 6)),         # TECHNO
    31: ('PergeeKt', ('kit', 16)),        # TR-909
    33: ('JazzKit2', ('slot', 95)),       # jazz kit
    41: ('BrshKit2', ('kit', 20)),        # BRUSH 2
}
# MSB 126 の行の番号 (sc8850_xgbank.MAP126) → キット・レコード。xg2 だけ
KITS126 = {122: ('Techno', 6),           # TECHNO
           123: ('Sakura / China', 26),  # ASIA
           124: ('Small Latin', 23)}     # ETHNIC
XG1 = False                              # True: xg1 (msb 64 / 65 の行を触らない、MSB 126 のキットを足さない)
STAGES = ('voices', 'kits', 'fallback', 'swaps', 'levels', 'drums')


def row_addr(m):
    return SEL + 0x80 * (1 + m)


def table(img, i):
    return list(struct.unpack('>128H', img[PROG + 0x100 * i:PROG + 0x100 * i + 0x100]))


def put_table(img, i, t):
    img[PROG + 0x100 * i:PROG + 0x100 * i + 0x100] = struct.pack('>128H', *t)


def keep_rows():
    return KEEP_ROWS if XG1 else KEEP_ROWS - {64, 65}


def read_choices():
    out = []
    for l in open(CHOICES):
        l = l.split('#')[0].split()
        if l:
            out.append((int(l[0]), int(l[1]) - 1, int(l[2], 16)))
    return out


def voices(img, log):
    base = table(img, XG_BASE_TABLE)
    r = row_addr(XG_MAP)
    rows = {}
    for lsb, pc, e in read_choices():
        rows.setdefault(lsb, []).append((pc, e))
    put = keep = 0
    newrows = sorted((l for l in rows if img[r + l] == 0xff and l not in keep_rows()), key=lambda l: -len(rows[l]))
    free = list(FREE_TABLES)
    dropped = []
    for lsb in newrows:
        if not free:
            dropped.append(lsb)
            continue
        t = free.pop(0)
        put_table(img, t, base)
        img[r + lsb] = t
    roland = 0
    for lsb, picks in rows.items():
        if lsb in keep_rows():
            keep += len(picks)
            continue
        t = img[r + lsb]
        if t == 0xff:
            continue
        tab = table(img, t)
        for pc, e in picks:
            if tab[pc] not in (0xffff, base[pc]):
                roland += 1                 # Roland が置いた音色がある (msb 64 / 65 の行): そちらを残す
                continue
            tab[pc] = e
            put += 1
        put_table(img, t, tab)
    log.append(f'voices: {put} 個を当てた (新しい表を使った行 {[l for l in newrows if l not in dropped]})、'
               f'msb 64 / 65 の行で当てられない {keep} 個、Roland の音色を残した {roland} 個、表が足りず落とした行 {dropped}')


def kits(img, log):
    row = KIT_ROW + 0x80 * XG_KIT_ROW
    slots = list(struct.unpack('>128H', img[KIT_SLOT:KIT_SLOT + 0x100]))
    nxt = slots.index(0xffff)
    added = []
    for pc, (name, (kind, n)) in sorted(KITS.items()):
        assert img[row + pc] == 0xff, pc
        if kind == 'kit':
            slots[nxt] = n
            n, nxt = nxt, nxt + 1
        img[row + pc] = n
        added.append(name)
    if not XG1:
        for idx, (name, k) in sorted(KITS126.items()):
            assert img[row + idx] == 0xff, idx
            slots[nxt] = k
            img[row + idx] = nxt
            nxt += 1
            added.append(f'MSB 126 {name}')
    img[KIT_SLOT:KIT_SLOT + 0x100] = struct.pack('>128H', *slots)
    filled = 0
    for pc in range(120):
        if img[row + pc] == 0xff:
            img[row + pc] = XG_STD_SLOT
            filled += 1
    log.append(f'kits: {len(added)} キットを足した ({", ".join(added)})、無い番号 {filled} 個を Standard Kit に')


def fallback(img, log):
    base = table(img, XG_BASE_TABLE)
    assert 0xffff not in base
    r = row_addr(XG_MAP)
    banks = filled = 0
    for msb in range(128):
        t = img[r + msb]
        if t == 0xff:
            if msb in keep_rows() or msb >= 126:
                continue          # 126 / 127 はドラム (プログラム側で別の道)
            img[r + msb] = XG_BASE_TABLE
            banks += 1
            continue
        if msb in keep_rows() or t == XG_BASE_TABLE:
            continue
        tab = table(img, t)
        n = sum(1 for x in tab if x == 0xffff)
        put_table(img, t, [base[p] if x == 0xffff else x for p, x in enumerate(tab)])
        filled += n
    log.append(f'fallback: 無いバンク {banks} 行を表 {XG_BASE_TABLE} へ、空き {filled} 個を基本の音色で埋めた')


TONE0, TONE_SIZE, TONE_LEVEL = 0x100, 0x100, 0x0c       # 2 パーシャル音色のレコード (見出し +00 = 音色レベル、振幅 ∝ (x/127)²)
LEVELS = os.path.join(paths.ROOT, 'local', 'definitions', 'xg_voice_levels.json')
LEVEL_MIN_DB = 1.5


SWAPS = os.path.join(paths.ROOT, 'local', 'definitions', 'xg_voice_swaps.json')


def owner_ok(img, lsb):
    """XG の行 lsb の表を、この行だけが使っているか (表 160 は LSB 0 だけ)。共有の表を直すと、ほかのバンクの音色まで変わる"""
    r = row_addr(XG_MAP)
    t = img[r + lsb]
    if t == 0xff:
        return False
    if t == XG_BASE_TABLE:
        return lsb == 0
    return sum(1 for m in range(128) if img[r + m] == t) == 1


def swaps(img, log):
    """XG の音色を、MU1000 の録音により近い 8850 の音色に差し替える (第 112 回、local/analysis/xg_calib/tone_match.py / voice_fit.py が選ぶ)。
    swaps: {"LSB PC(1 始まり)": "表の項目 (0x....、GS のマップと同じ書式)"}"""
    import json
    if not os.path.exists(SWAPS):
        log.append('swaps: 表が無いので飛ばした')
        return
    sw = json.load(open(SWAPS))['swaps']
    r = row_addr(XG_MAP)
    tabs, n, skipped = {}, 0, 0
    for key, entry in sw.items():
        lsb, prog = (int(x) for x in key.split())
        t = img[r + lsb]
        if lsb in keep_rows() or not owner_ok(img, lsb):
            skipped += 1
            continue
        tab = tabs.setdefault(t, table(img, t))
        tab[prog - 1] = int(entry, 16)
        n += 1
    for t, tab in tabs.items():
        put_table(img, t, tab)
    log.append(f'swaps: {n} 個を差し替えた、飛ばした {skipped}')


def free_records():
    """使われない 2 パーシャル音色のレコード (A 組 244 件、第 40 回): 純正の旧形式の表 0xfc4ce の前半の番号と、その + 1"""
    stock = open(os.path.join(paths.ROMS, 'sc8850_data.bin'), 'rb').read()
    a = [x for x in table(stock, 0) if x != 0xffff]
    return sorted(set(a) | {x + 1 for x in a})


def levels(img, log):
    """XG の音色ごとの大きさを MU1000 にそろえる (第 112 回): 補う量 (dB、local/definitions/xg_voice_levels.json の corrections) の音色は、
    元のレコードの写しを使われないレコードに作って音色レベルを変え、XG の表の項目を写しへ向ける (GS の音色は変えない)"""
    import json
    if not os.path.exists(LEVELS):
        log.append('levels: 表が無いので飛ばした')
        return
    corr = json.load(open(LEVELS))['corrections']
    free = free_records()
    used = set()
    for t in range(2, (SEL - PROG) // 0x100):        # プログラム表は選択表の手前まで
        used |= set(table(img, t))
    free = [r for r in free if r not in used]
    r = row_addr(XG_MAP)
    clones, made, skipped, capped = {}, 0, 0, 0
    tabs = {}
    for key, db in sorted(corr.items(), key=lambda kv: -abs(kv[1])):   # 空きのレコードは 232 件しか無いので、補う量の大きい音色から
        lsb, prog = (int(x) for x in key.split())
        if abs(db) < LEVEL_MIN_DB:
            continue
        t = img[r + lsb]
        if lsb in keep_rows() or not owner_ok(img, lsb):
            skipped += 1
            continue
        tab = tabs.setdefault(t, table(img, t))
        rec = tab[prog - 1]
        if rec == 0xffff or rec >= 2640:
            skipped += 1
            continue
        step = int(round(db / 2)) * 2                                     # 2 dB 刻み (同じ写しを使い回せる音色を増やす)
        k = (rec, step)
        if k not in clones:
            if not free:
                skipped += 1
                continue
            new = free.pop(0)
            src = TONE0 + TONE_SIZE * rec
            img[TONE0 + TONE_SIZE * new:TONE0 + TONE_SIZE * new + TONE_SIZE] = img[src:src + TONE_SIZE]
            lv = img[src + TONE_LEVEL]
            nl = int(round(lv * 10 ** (step / 40)))
            if nl > 127:
                nl, capped = 127, capped + 1
            img[TONE0 + TONE_SIZE * new + TONE_LEVEL] = max(1, nl)
            clones[k] = new
            made += 1
        tab[prog - 1] = clones[k]
    for t, tab in tabs.items():
        put_table(img, t, tab)
    log.append(f'levels: 写しのレコード {made} 個 (残りの空き {len(free)})、向け直した XG の音色 {sum(1 for k, d in corr.items() if abs(d) >= LEVEL_MIN_DB) - skipped}、'
               f'表の外で飛ばした {skipped}、127 で止めた {capped}')


DRUMS = os.path.join(paths.ROOT, 'local', 'definitions', 'xg_drum_fit.json')
XG_KIT_RECORDS = range(68, 77)              # XG の行 (行 4) だけが使うキットのレコード (第 112 回で確かめた)


def drums(img, log):
    """XG のキットの鍵ごとの楽器・ピッチ・レベルを書く (第 112 回、local/analysis/xg_calib/kit_fit.py が決める)。XG だけのレコード 68〜76 に限る"""
    import json
    if not os.path.exists(DRUMS):
        log.append('drums: 表が無いので飛ばした')
        return
    recs = json.load(open(DRUMS))['records']
    n_inst = n_lv = 0
    for rec, keys in recs.items():
        rec = int(rec)
        assert rec in XG_KIT_RECORDS, rec
        base = KIT0 + 0x50c * rec
        for key, e in keys.items():
            key = int(key)
            if 'inst' in e:
                img[base + 2 * key:base + 2 * key + 2] = struct.pack('>H', e['inst'])
                img[base + 0x100 + 0x80 * 1 + key] = e['pitch']
                n_inst += 1
            img[base + 0x100 + key] = e['level']
            n_lv += 1
    log.append(f'drums: 楽器を差し替えた鍵 {n_inst}、レベルを書いた鍵 {n_lv}')


VER_AT, BUILD_AT, DATE_AT, TIME_AT, TAIL_AT = 0x1fffd0, 0x1fffd4, 0x1fffd8, 0x1fffe3, 0x1fffee
VERSION = 0x112C                 # 純正は 0x0112。プログラム ROM の改造の 113C に合わせる
VERSION_GENERIC = 0x112A         # 汎用版。プログラム ROM の汎用版の 113A に合わせる


def stamp(img, build, when, version=VERSION):
    """版の欄: 版と番号は 32 ビット (画面は 16 進の数字で出すので番号は BCD)、日時は純正と同じ形の文字"""
    assert bytes(img[DATE_AT:DATE_AT + 11]) == b'08/25/1999\x00' or bytes(img[DATE_AT + 2:DATE_AT + 3]) == b'/'
    img[VER_AT:VER_AT + 4] = struct.pack('>I', version)
    img[BUILD_AT:BUILD_AT + 4] = struct.pack('>I', int(str(build), 16))
    img[DATE_AT:DATE_AT + 11] = when.strftime('%m/%d/%Y').encode() + b'\x00'
    img[TIME_AT:TIME_AT + 9] = when.strftime('%H:%M:%S').encode() + b'\x00'
    img[TAIL_AT:TAIL_AT + 16] = when.strftime('%m/%d/%y%H:%M:%S').encode()


def fix_checksum(img):
    w = struct.unpack('>%dH' % (len(img) // 2), img)
    img[-2:] = struct.pack('>H', sum(w[:-1]) & 0xffff)


XGDIR = os.path.join(paths.ROOT, 'local', 'builds', 'xgdata')


def next_number(prefix='d'):
    nums = [int(m.group(1)) for f in os.listdir(XGDIR) for m in [re.fullmatch(r'sc8850_data_' + prefix + r'(\d{4})\.bin', f)] if m]
    return max(nums, default=0) + 1


def build(src, stages, number=None, when=None, version=VERSION):
    img = bytearray(src)
    log = []
    for s in stages:
        globals()[s](img, log)
    if number is not None:
        stamp(img, number, when or datetime.datetime.now().replace(microsecond=0), version)
    fix_checksum(img)
    return img, log


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('out', nargs='?')
    ap.add_argument('--src', default=os.path.join(paths.ROMS, 'sc8850_data.bin'))
    ap.add_argument('--stage', nargs='*', choices=STAGES, default=list(STAGES))
    ap.add_argument('--xg1', action='store_true', help='第 105 回の xg1 (どの Build とも組める)')
    ap.add_argument('--build', type=int, help='版の欄の番号 (省くと今ある dNNNN の最大 + 1)')
    ap.add_argument('--when', help='作った時刻 YYYY-MM-DDTHH:MM:SS (昔の像を作り直すときだけ、ふだんは今)')
    ap.add_argument('--generic', action='store_true', help='汎用版の像 (版 112A、番号は sc8850_data_gdNNNN の通し番号)')
    ap.add_argument('--no-stamp', action='store_true', help='版の欄を純正のまま (xg1 / xg2 の最初の像を作り直すとき)')
    a = ap.parse_args()
    global XG1
    XG1 = a.xg1
    number = None
    if not a.no_stamp:
        number = a.build if a.build is not None else next_number('gd' if a.generic else 'd')
        assert 1 <= number <= 9999
    prefix, version = ('gd', VERSION_GENERIC) if a.generic else ('d', VERSION)
    a.out = a.out or os.path.join(XGDIR, f'sc8850_data_{prefix}{number:04d}.bin')
    when = datetime.datetime.fromisoformat(a.when) if a.when else datetime.datetime.now().replace(microsecond=0)
    img, log = build(open(a.src, 'rb').read(), a.stage, number, when, version)
    if number is not None:
        print('版', f'{version:04X}', '番号', f'{number:04d}', '時刻', when.isoformat(sep=' '))
    with open(a.out, 'wb') as f:
        f.write(img)
    print('\n'.join(log))


if __name__ == '__main__':
    main()
