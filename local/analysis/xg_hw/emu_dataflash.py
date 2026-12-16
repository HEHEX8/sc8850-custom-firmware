#!/usr/bin/env python3
"""データ ROM の USB 書き換え (Build 0107、tools/custom/sc8850_usbflash.py の BEGIN 01) をエミュで確かめる (第 108 回)。
HASH (ブロック 32-63) の返事が手元の像と合うか、差分を STORE → COMMIT したあとのデータ側のフラッシュが新しい像と一致するか。

    local/venv/bin/python local/analysis/xg_hw/emu_dataflash.py PROGRAM.bin OLD_DATA.bin NEW_DATA.bin
    local/venv/bin/python local/analysis/xg_hw/emu_dataflash.py PROGRAM.bin PROGRAM.bin NEW_PROGRAM.bin program
"""
import os
import subprocess
import sys
import tempfile

R = os.path.abspath(__file__).split('/local/')[0]
sys.path.insert(0, f'{R}/tools')
import toolpath  # noqa: E402,F401
import xp_probe as X  # noqa: E402
import sc8850_xgdata_check as C  # noqa: E402
import sc8850_usbflash_send as H  # noqa: E402

prog, old_p, new_p = sys.argv[1:4]
DEV = sys.argv[4] if len(sys.argv) > 4 else 'data'     # program: プログラム ROM の書き換えが前のまま動くか (OLD は PROGRAM と同じ像)
old, new = open(old_p, 'rb').read(), open(new_p, 'rb').read()
H.DEVICE = DEV
diff = [p for p in range(H.npages()) if H.page_hash(old, p) != H.page_hash(new, p)]
recs = H.records(new, diff, old)
msgs, count, total = H.stage_messages(recs)
commit = H.dt1(H.COMMIT, H.sept(count, 3) + H.sept(total, 5))
print(f'違うページ {len(diff)}、記録 {count}、{sum(len(d) for _, d in recs)} バイト、ブロック {sorted({o >> 16 for o, _ in recs})}')
roms = C.romdir(old_p, prog) if DEV == 'data' else C.romdir(None, old_p)
out = tempfile.mkdtemp()
lines = ['wait 64000']
for b in list(range(32, 64)) + [0]:            # USB (Part A) から。返事はトレースの MU の行 (midiout で書き出す)
    lines += [f'midip 0 {H.dt1(H.HASH, bytes([b])).hex(" ")}', 'wait 3200', 'midiout']
for m in msgs:
    lines += [f'midip 0 {m.hex(" ")}', 'wait 1600']
lines += ['wait 3200', 'midiout', f'midip 0 {commit.hex(" ")}', 'wait 640000', f'dumpflash {"data" if DEV == "data" else "prog"} {out}/data.bin', f'lcd {out}/done.pbm']
p = subprocess.run([X.DRIVER, roms, X.WAVE, f'{out}/t'], input='\n'.join(lines) + '\n', text=True, capture_output=True,
                   env=dict(os.environ, XPTRACE_DATAFLASH='1'))
rep = H.replies(l for l in open(f'{out}/t', errors='replace') if l.startswith('MU'))
hd = H.module_hashes(rep, data=True)
hp = H.module_hashes(rep, data=False)
print('HASH データ側', len(hd), 'ページ、手元と一致', all(hd[k] == H.page_hash(old, k) for k in hd),
      '/ プログラム側', len(hp), 'ページ、一致', all(hp[k] == H.page_hash(open(prog, 'rb').read(), k) for k in hp))
st = [H.status(pl) for c, pl in rep if c == H.STATUS]
print('STATUS', st[-1] if st else None, '予想 count', count, 'sum', hex(total))
got = open(f'{out}/data.bin', 'rb').read() if os.path.exists(f'{out}/data.bin') else b''
print('書き込み後のデータ側のフラッシュ', '新しい像と一致' if got == new else f'違う ({sum(a != b for a, b in zip(got, new))} バイト、長さ {len(got)})')
print('画面', f'{out}/done.pbm')
