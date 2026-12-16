#!/usr/bin/env python3
"""XG のデータ ROM の改造 (tools/custom/sc8850_xgdata.py) をエミュで確かめる。

    local/venv/bin/python tools/bughunt/sc8850_xgdata_check.py DATA.bin [--program PROG.bin] [--xgbank] [--jobs 8]

--xgbank: プログラムに tools/custom/sc8850_xgbank.py が入っている (Build 0105〜)。LSB 64 / 65 の行も表どおりと予想し、
SFX (MSB 64、CC と SysEx) と MSB 126 のキット (sc8850_xgbank.MAP126) の掃引を足す。

XG System On のあと、パート 1 に前の音色 (XG LSB 0 の同じ番号でない音色) を選んでから、(MSB 0, LSB, PC) を
CC と SysEx (08 00 01-03) の両方で選び、パートの音色の項目 (+0x216) を読む。純正のデータ ROM と並べて、
- 純正で選べたものは同じ音色のまま
- 純正で無視されたもの (前の音色のまま) は、改造で XG LSB 0 の同じ番号の音色になる
を数える。読みは表の項目そのもの (プログラム表の u16)。純正・改造それぞれ、エミュの結果がデータ ROM の表から読んだ
予想と一致するかも数える (LSB 64 / 65 はプログラム側でユーザー音色に回るので予想しない)。
"""
import argparse
import os
import shutil
import struct
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
import xp_probe as X  # noqa: E402
import sc8850_xgdata as XD  # noqa: E402
import sc8850_xgbank as XGB  # noqa: E402

XG_ON = 'midi f0 43 10 4c 00 00 7e 00 f7'
PART1 = 0x103b674 + 1 * 0x450        # XG のパート 00 = 内部のパート 1
TONE = PART1 + 0x216
LSBS = list(range(0, 128))


def romdir(data, program):
    d = tempfile.mkdtemp()
    for f in os.listdir(X.ROMS):
        if f.endswith('.bin'):
            os.symlink(os.path.join(X.ROMS, f), os.path.join(d, f))
    for name, src in (('sc8850_data.bin', data), ('sc8850_program.bin', program)):
        if src:
            os.remove(os.path.join(d, name))
            shutil.copy(src, os.path.join(d, name))
    return d


def sel(path, lsb, pc, msb=0):
    if path == 'cc':
        return [f'midi b0 00 {msb:02x} 20 {lsb:02x}', f'midi c0 {pc:02x}']
    # 08 00 01 MSB LSB PC を 1 通で (XG にチェックサムはない)
    return [f'midi f0 43 10 4c 08 00 01 {msb:02x} {lsb:02x} {pc:02x} f7']


def job(roms, path, lsbs, msb=0):
    lines = ['wait 3200', XG_ON, 'wait 16000']
    for lsb in lsbs:
        for pc in range(128):
            prev = (pc + 64) % 128      # 前の音色: 基本バンクの別の番号
            lines += sel(path, 0, prev) + ['wait 320'] + sel(path, lsb, pc, msb) + ['wait 320', f'peek16 {TONE:x}']
    tr = tempfile.mktemp()
    p = subprocess.run([X.DRIVER, roms, X.WAVE, tr], input='\n'.join(lines) + '\n', text=True, capture_output=True)
    if os.path.exists(tr):
        os.remove(tr)
    vals = [int(l.split()[2], 16) for l in p.stdout.splitlines() if l.startswith('K ')]
    assert len(vals) == len(lsbs) * 128, (len(vals), p.stderr[-500:])
    return {(lsb, pc): vals[i * 128 + pc] for i, lsb in enumerate(lsbs) for pc in range(128)}


def sweep(roms, path, jobs):
    chunks = [LSBS[i:i + 8] for i in range(0, 128, 8)]
    out = {}
    with ThreadPoolExecutor(jobs) as ex:
        for r in ex.map(lambda c: job(roms, path, c), chunks):
            out.update(r)
    return out


SETUP1 = 0x104d79c + 0x50c       # パート 1 のドラム・セットアップ (XG On 直後)
KIT_KEYS = range(24, 88)
ROOM_PC = 8


def kit_records(img):
    return [struct.unpack('>128H', img[XD.KIT0 + 0x50c * k:XD.KIT0 + 0x50c * k + 0x100])[24:88] for k in range(88)]


def kit_job(roms, path, pcs, msb=127):
    lines = ['wait 3200', XG_ON, 'wait 16000']
    for pc in pcs:
        if path == 'cc':
            lines += ['midi b0 00 7f 20 00', f'midi c0 {ROOM_PC:02x}', 'wait 640', f'midi b0 00 {msb:02x}', f'midi c0 {pc:02x}', 'wait 960']
        else:
            lines += [f'midi f0 43 10 4c 08 00 01 7f 00 {ROOM_PC:02x} f7', 'wait 640', f'midi f0 43 10 4c 08 00 01 {msb:02x} 00 {pc:02x} f7', 'wait 960']
        lines += [f'peek16 {SETUP1 + 2 * k:x}' for k in KIT_KEYS]
    tr = tempfile.mktemp()
    p = subprocess.run([X.DRIVER, roms, X.WAVE, tr], input='\n'.join(lines) + '\n', text=True, capture_output=True)
    if os.path.exists(tr):
        os.remove(tr)
    v = [int(l.split()[2], 16) for l in p.stdout.splitlines() if l.startswith('K ')]
    n = len(KIT_KEYS)
    assert len(v) == n * len(pcs)
    return {pc: tuple(v[i * n:(i + 1) * n]) for i, pc in enumerate(pcs)}


def kit_sweep(roms, img, path, jobs, msb=127):
    """PC ごとに、RAM に写ったキット・レコードの番号 (一致するもの) を返す。"""
    recs = kit_records(img)
    res = {}
    with ThreadPoolExecutor(jobs) as ex:
        for r in ex.map(lambda c: kit_job(roms, path, c, msb), [list(range(i, i + 16)) for i in range(0, 128, 16)]):
            res.update(r)
    return {pc: next((k for k in range(88) if recs[k] == w), None) for pc, w in res.items()}


def kit_expect(img, pc, prev, msb=127):
    if msb == 126:
        pc = XGB.MAP126.get(pc, XGB.NO_KIT)     # xgbank の対応 (--xgbank のときだけ予想する)
    slot = img[XD.KIT_ROW + 0x80 * XD.XG_KIT_ROW + pc]
    if slot == 0xff:
        return prev
    return struct.unpack('>H', img[XD.KIT_SLOT + 2 * slot:XD.KIT_SLOT + 2 * slot + 2])[0]


def expect(img, path, lsb, pc, prev, xgbank=False):
    """データ ROM の表から読んだ予想。CC は LSB 101 以上を 0 として扱う (純正の決まり)。表に無ければ前の音色のまま。"""
    if path == 'cc' and lsb >= 101:
        lsb = 0
    row = img[XD.row_addr(XD.XG_MAP) + lsb]
    if row == 0xff or (lsb in (64, 65) and not xgbank):
        return None                     # 無い / プログラム側の別の道 (ユーザー音色): 予想しない
    e = XD.table(img, row)[pc]
    return prev if e == 0xffff else e


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('data')
    ap.add_argument('--program', default=os.path.join(X.ROOT, 'local', 'builds', 'build92', 'R01678145_custom_b0092.bin'))
    ap.add_argument('--jobs', type=int, default=8)
    ap.add_argument('--xgbank', action='store_true')
    a = ap.parse_args()
    stock, mod = romdir(None, a.program), romdir(a.data, a.program)
    simg = open(os.path.join(X.ROMS, 'sc8850_data.bin'), 'rb').read()
    mimg = open(a.data, 'rb').read()
    for path in ('cc', 'sysex'):
        s, m = sweep(stock, path, a.jobs), sweep(mod, path, a.jobs)
        for name, img, res in (('純正', simg, s), ('改造', mimg, m)):
            ok = ng = skip = 0
            bad = []
            for (lsb, pc), v in res.items():
                e = expect(img, path, lsb, pc, res[(0, (pc + 64) % 128)], a.xgbank)
                if e is None:
                    skip += 1
                elif e == v:
                    ok += 1
                else:
                    ng += 1
                    bad.append((lsb, pc + 1, hex(e), hex(v)))
            print(f'{path} {name}: 表どおり {ok}、違う {ng}、予想しない {skip}', bad[:10])
        same = sum(1 for k in s if s[k] == m[k] and s[k] != s[(0, (k[1] + 64) % 128)])
        newly = sum(1 for k in s if s[k] == s[(0, (k[1] + 64) % 128)] and m[k] != s[k])
        lost = [k for k in s if s[k] != s[(0, (k[1] + 64) % 128)] and m[k] != s[k]]
        print(f'  純正で選べて同じ音色 {same}、新しく鳴るようになった {newly}、純正と違う音色になった {len(lost)}', lost[:10])
    for path in ('cc', 'sysex'):
        s, m = kit_sweep(stock, simg, path, a.jobs), kit_sweep(mod, mimg, path, a.jobs)
        for name, img, res in (('純正', simg, s), ('改造', mimg, m)):
            room = kit_expect(img, ROOM_PC, None)
            ok = [pc for pc in res if res[pc] == kit_expect(img, pc, room)]
            ng = [(pc + 1, res[pc], kit_expect(img, pc, room)) for pc in res if res[pc] != kit_expect(img, pc, room)]
            print(f'キット {path} {name}: 表どおり {len(ok)}、違う {len(ng)}', ng[:16])
    if a.xgbank:
        for path in ('cc', 'sysex'):
            # SFX (MSB 64): CC と SysEx のどちらも SFX の行 (msb 125) を引く
            res = {}
            with ThreadPoolExecutor(a.jobs) as ex:
                for r in ex.map(lambda c: job(mod, path, c, 64), [[0]]):
                    res.update(r)
            row = mimg[XD.row_addr(XD.XG_MAP) + 125]
            tab = XD.table(mimg, row)
            prev = {pc: XD.table(mimg, XD.XG_BASE_TABLE)[(pc + 64) % 128] for pc in range(128)}
            ng = [(pc + 1, hex(v)) for (l, pc), v in res.items() if v != (prev[pc] if tab[pc] == 0xffff else tab[pc])]
            print(f'SFX (MSB 64) {path}: 表どおり {128 - len(ng)}、違う {len(ng)}', ng[:10])
            # MSB 126 のキット
            m = kit_sweep(mod, mimg, path, a.jobs, 126)
            room = kit_expect(mimg, ROOM_PC, None)
            ng = [(pc + 1, m[pc], kit_expect(mimg, pc, room, 126)) for pc in m if m[pc] != kit_expect(mimg, pc, room, 126)]
            hit = {pc + 1: m[pc] for pc in m if m[pc] != room}
            print(f'MSB 126 {path}: 表どおり {128 - len(ng)}、違う {len(ng)}', ng[:12], '鳴ったキット', hit)
    shutil.rmtree(stock)
    shutil.rmtree(mod)


if __name__ == '__main__':
    main()
