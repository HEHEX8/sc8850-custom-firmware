# エミュで USB の書き換え (OLD → NEW) を流し、COMMIT の後の液晶を時間ごとに取り出す (2026-12-19、書き換えの画面の確かめ)。
#   local/venv/bin/python local/analysis/flashscreen/emu_screen.py OLD.bin NEW.bin [--fail]
# --fail: 書き込みに失敗させる代わりに、NEW の 1 ブロックを「書いても合わない」形にはできないので、失敗の画面は表示の手順だけを
#         別に確かめる (ここでは扱わない)。結果: work/<OLD名>/lcd_NNN.pbm と、並べた sheet.png
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
R = HERE.split('/local/')[0]
sys.path[:0] = [f'{R}/tools', f'{R}/tools/common', f'{R}/tools/firmware', f'{R}/tools/custom']
import toolpath  # noqa: E402,F401
import numpy as np  # noqa: E402
import sc8850_usbflash_send as H  # noqa: E402
import sc8850_bench as B  # noqa: E402
import xp_probe as X  # noqa: E402
import sc8850_ui as U  # noqa: E402
import sc8850_flashscreen as FS  # noqa: E402

SR = 32000
old_p, new_p = sys.argv[1], sys.argv[2]
old, new = open(old_p, 'rb').read(), open(new_p, 'rb').read()
diff = [p for p in range(H.PAGES) if H.page_hash(old, p) != H.page_hash(new, p)]
recs = H.records(new, diff, old)
msgs, count, total = H.stage_messages(recs)
msgs = msgs + [H.dt1(H.COMMIT, H.sept(count, 3) + H.sept(total, 5))]
out = os.path.join(HERE, 'work', os.path.splitext(os.path.basename(old_p))[0])
os.makedirs(out, exist_ok=True)
for f in os.listdir(out):
    os.remove(os.path.join(out, f))
d = tempfile.mkdtemp()
lines = ['writes 0', 'wait 32000', f'lcd {out}/lcd_before.pbm']
for i, m in enumerate(msgs):              # 転送中も 4 通ごとに液晶を取る
    lines += [f'midip 0 {m.hex(" ")}', 'wait 1600']
    if i % 4 == 3 and i < len(msgs) - 1:
        lines += [f'lcd {out}/tx_{i:04d}.pbm']
step = SR // 10                      # COMMIT の後 0.1 秒ごと
for k in range(60):
    lines += ['wait %d' % step, f'lcd {out}/lcd_{k:03d}.pbm']
lines += [f'dumpflash prog {d}/prog.bin']
tr = os.path.join(d, 't')
subprocess.run([X.DRIVER, B.emu_roms(old_p), X.WAVE, tr], input='\n'.join(lines) + '\n', text=True, capture_output=True)
fl = open(f'{d}/prog.bin', 'rb').read() if os.path.exists(f'{d}/prog.bin') else b''
print('書き換え後のフラッシュが NEW と同じ:', fl == new, ' 記録', count)
ok = FS.screens(open(f'{R}/local/rom/stock/sc8850_program.bin', 'rb').read())
ref = [np.array([[(s[y * 20 + x // 8] >> (7 - x % 8)) & 1 for x in range(160)] for y in range(64)]) for s in ok]
txs = sorted(f for f in os.listdir(out) if f.startswith('tx_'))
for f in txs:
    a = np.array(U.pbm(os.path.join(out, f))) != 0
    near = [int((a != r).sum()) for r in ref]
    print(f'転送 {f[3:7]} 通目  画面との違うドット (書き換え中 / 完了 / 失敗) {near}  棒 {int(a[44:52, 48:112].sum()) // 8} ドット')
prev = None
for k in range(60):
    p = f'{out}/lcd_{k:03d}.pbm'
    if not os.path.exists(p):
        continue
    a = np.array(U.pbm(p)) != 0
    near = [int((a != r).sum()) for r in ref]
    bar = int(a[44:52, 48:112].sum()) // 8
    sig = (near, bar)
    if sig != prev:
        print(f'{(k + 1) / 10:4.1f} 秒  画面との違うドット (書き換え中 / 完了 / 失敗) {near}  棒 {bar} ドット')
        prev = sig
