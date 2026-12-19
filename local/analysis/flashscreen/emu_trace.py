# エミュで COMMIT の後 0.3 秒の命令の記録を取り、書き込み部 (RAMCODE) と内蔵 ROM の液晶の関数が何回動いたかを見る (2026-12-19)
#   local/venv/bin/python local/analysis/flashscreen/emu_trace.py OLD.bin NEW.bin
import os, subprocess, sys, tempfile
R = os.path.abspath(__file__).split('/local/')[0]
sys.path[:0] = [f'{R}/tools', f'{R}/tools/common', f'{R}/tools/firmware', f'{R}/tools/custom']
import toolpath  # noqa
import sc8850_usbflash_send as H, sc8850_bench as B, xp_probe as X, sc8850_usbflash as U, sh2asm as SA
old, new = open(sys.argv[1], 'rb').read(), open(sys.argv[2], 'rb').read()
diff = [p for p in range(H.PAGES) if H.page_hash(old, p) != H.page_hash(new, p)]
msgs, count, total = H.stage_messages(H.records(new, diff, old))
lines = ['writes 0', 'wait 32000'] + sum([[f'midip 0 {m.hex(" ")}', 'wait 1600'] for m in msgs], [])
lines += ['codetrace 1', f'midip 0 {H.dt1(H.COMMIT, H.sept(count, 3) + H.sept(total, 5)).hex(" ")}', 'wait 9600', 'codetrace 0']
d = tempfile.mkdtemp(); tr = os.path.join(d, 't')
subprocess.run([X.DRIVER, B.emu_roms(sys.argv[1]), X.WAVE, tr], input='\n'.join(lines) + '\n', text=True, capture_output=True)
c = {}
for ln in open(tr):
    if ln.startswith('C '):
        a, n = ln.split()[1:]; c[int(a, 16)] = int(n)
src = U._screen_src(U.RAM_SRC, True).replace('@@FINISH@@', U.FINISH_SCREEN_REBOOT)
_, lab = SA.assemble(U.RAMCODE, U._src(src))
for name in ('ram', 'scrinit', 'show', 'sh_l', 'bar', 'b_row', 'blk', 'try', 'fin', 'f_ok', 'f_w', 'hang'):
    print(f'{name:8s} {lab[name]:x}  {c.get(lab[name], 0)}')
for a in (0x24c4, 0x2426, 0x3740, 0x374c, 0x382e):
    print(f'内蔵 ROM {a:x}  {c.get(a, 0)}')
