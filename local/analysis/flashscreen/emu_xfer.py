# 転送中・吸い出し中の画面の確かめ (2026-12-19): (1) 転送を途中でやめたら 3 秒で元の画面へ戻るか、(2) 吸い出しの命令で吸い出しの画面が出るか
#   local/venv/bin/python local/analysis/flashscreen/emu_xfer.py IMAGE.bin
import os, subprocess, sys, tempfile
R = os.path.abspath(__file__).split('/local/')[0]
sys.path[:0] = [f'{R}/tools', f'{R}/tools/common', f'{R}/tools/firmware', f'{R}/tools/custom']
import toolpath  # noqa
import numpy as np
import sc8850_usbflash_send as H, sc8850_bench as B, xp_probe as X, sc8850_ui as U, sc8850_flashscreen as FS
img_p = sys.argv[1]
rom = open(f'{R}/local/rom/stock/sc8850_program.bin', 'rb').read()
up, dump = [np.array([[(s[y * 20 + x // 8] >> (7 - x % 8)) & 1 for x in range(160)] for y in range(64)])
            for s in (FS.screens(rom)[0], FS.dump_screen(rom))]
d = tempfile.mkdtemp()
new = bytearray(open(img_p, 'rb').read()); new[0xf0000:0xf0010] = bytes(range(16))
old = open(img_p, 'rb').read()
diff = [p for p in range(H.PAGES) if H.page_hash(old, p) != H.page_hash(bytes(new), p)]
recs = H.records(bytes(new), diff, old) * 20           # 記録は同じものを並べて数を増やすだけ (COMMIT は送らない)
msgs, count, total = H.stage_messages(recs)
lines = ['writes 0', 'wait 32000', f'lcd {d}/a0.pbm']
for m in msgs[:8]:                                    # BEGIN と 7 通だけ送ってやめる
    lines += [f'midip 0 {m.hex(" ")}', 'wait 1600']
lines += [f'lcd {d}/a1.pbm', 'wait 64000', f'lcd {d}/a2.pbm', 'wait 64000', f'lcd {d}/a3.pbm']
req = H.dt1(16, bytes([0]) + H.sept(0xd00000, 5) + H.sept(4, 4))   # 吸い出し: データ ROM の 4 通
lines += [f'midip 0 {req.hex(" ")}', 'wait 3200', f'lcd {d}/b1.pbm', 'wait 32000', f'lcd {d}/b2.pbm', 'wait 128000', f'lcd {d}/b3.pbm']
subprocess.run([X.DRIVER, B.emu_roms(img_p), X.WAVE, f'{d}/t'], input='\n'.join(lines) + '\n', text=True, capture_output=True)
lab = {'a0': '送る前', 'a1': '7 通送った直後', 'a2': 'やめて 2 秒', 'a3': 'やめて 4 秒', 'b1': '吸い出しの直後', 'b2': '1 秒後', 'b3': '5 秒後'}
for k, t in lab.items():
    a = np.array(U.pbm(f'{d}/{k}.pbm')) != 0
    print(f'{t:14s} 書き換え中の画面との違い {int((a != up).sum()):5d}  吸い出しの画面との違い {int((a != dump).sum()):5d}  棒 {int(a[44:52, 48:112].sum()) // 8}')
