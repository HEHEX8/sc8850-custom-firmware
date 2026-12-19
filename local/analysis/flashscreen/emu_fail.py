# 失敗の画面の確かめ (2026-12-19): エミュはデータ ROM の書き込みの模型を XPTRACE_DATAFLASH なしでは持たないので、データ ROM の
# 1 ブロックを書かせると「3 回書いても合わない」になる。COMMIT の後の液晶を取り、失敗の画面と比べる。
#   local/venv/bin/python local/analysis/flashscreen/emu_fail.py PROGRAM_IMAGE.bin
import os, subprocess, sys, tempfile
R = os.path.abspath(__file__).split('/local/')[0]
sys.path[:0] = [f'{R}/tools', f'{R}/tools/common', f'{R}/tools/firmware', f'{R}/tools/custom']
import toolpath  # noqa
import numpy as np
import sc8850_usbflash_send as H, sc8850_bench as B, xp_probe as X, sc8850_ui as U, sc8850_flashscreen as FS
H.DEVICE = 'data'
data = open(f'{R}/local/rom/stock/sc8850_data.bin', 'rb').read()
new = bytearray(data); new[0x10000:0x10004] = b'\x12\x34\x56\x78'
recs = [(0x10000, bytes(new[0x10000:0x10004]))]
msgs, count, total = H.stage_messages(recs)
msgs += [H.dt1(H.COMMIT, H.sept(count, 3) + H.sept(total, 5))]
d = tempfile.mkdtemp()
lines = ['writes 0', 'wait 32000'] + sum([[f'midip 0 {m.hex(" ")}', 'wait 1600'] for m in msgs], [])
for k in range(30):
    lines += ['wait 3200', f'lcd {d}/l{k:02d}.pbm']
env = {k: v for k, v in os.environ.items() if k != 'XPTRACE_DATAFLASH'}
subprocess.run([X.DRIVER, B.emu_roms(sys.argv[1]), X.WAVE, f'{d}/t'], input='\n'.join(lines) + '\n', text=True, capture_output=True, env=env)
ref = [np.array([[(s[y * 20 + x // 8] >> (7 - x % 8)) & 1 for x in range(160)] for y in range(64)])
       for s in FS.screens(open(f'{R}/local/rom/stock/sc8850_program.bin', 'rb').read())]
prev = None
for k in range(30):
    a = np.array(U.pbm(f'{d}/l{k:02d}.pbm')) != 0
    near = [int((a != r).sum()) for r in ref]
    if near != prev:
        print(f'{(k + 1) / 10:4.1f} 秒  画面との違うドット (書き換え中 / 完了 / 失敗) {near}')
        prev = near
