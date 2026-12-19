# エミュで、途中の像 (tools/firmware/sc8850_usbflash_steps.py) を順に USB の書き換えで流す (2026-12-19)。
# 各段: 前の段の像 (エミュのフラッシュの吸い出し) で起動し、送り手と同じ記録を送って COMMIT、フラッシュを吸い出して狙った像と比べる。
# 書き込み部が答えること (STATUS の返事) と、書いた中身が合うことを、全段で確かめる。
#   local/venv/bin/python local/analysis/stockusb/emu_steps.py OLD.bin STEP_DIR
import os
import subprocess
import sys
import tempfile

sys.path[:0] = ['tools', 'tools/common', 'tools/firmware']
import toolpath  # noqa: E402,F401
import sc8850_usbflash_send as H  # noqa: E402
import sc8850_bench as B  # noqa: E402
import xp_probe as X  # noqa: E402


def flash_once(cur, target):
    diff = [p for p in range(H.PAGES) if H.page_hash(cur, p) != H.page_hash(target, p)]
    recs = H.records(target, diff, cur)
    msgs, count, total = H.stage_messages(recs)
    msgs = msgs + [H.dt1(H.COMMIT, H.sept(count, 3) + H.sept(total, 5))]
    d = tempfile.mkdtemp()
    src = os.path.join(d, 'cur.bin')
    open(src, 'wb').write(cur)
    lines = ['writes 0', 'wait 32000']
    for m in msgs:
        lines += [f'midip 0 {m.hex(" ")}', 'wait 1600']
    lines += ['midiout', 'wait 480000', 'midiout', f'dumpflash prog {d}/prog.bin']
    tr = os.path.join(d, 't')
    subprocess.run([X.DRIVER, B.emu_roms(src), X.WAVE, tr], input='\n'.join(lines) + '\n', text=True, capture_output=True)
    rep = [ln for ln in open(tr) if ln.startswith(('MU', 'MO')) and ' 30 7f 02' in ln.lower()]
    fl = open(f'{d}/prog.bin', 'rb').read() if os.path.exists(f'{d}/prog.bin') else b''
    return fl, len(recs), [ln.strip()[:80] for ln in rep[:2]]


if __name__ == '__main__':
    cur = open(sys.argv[1], 'rb').read()
    sdir = sys.argv[2]
    k = 1
    ok = True
    while os.path.exists(os.path.join(sdir, f'step{k}.bin')):
        target = open(os.path.join(sdir, f'step{k}.bin'), 'rb').read()
        fl, n, rep = flash_once(cur, target)
        same = fl == target
        bad = [p for p in range(H.PAGES) if fl and H.page_hash(fl, p) != H.page_hash(target, p)]
        print(f'step{k}: 記録 {n}、STATUS の返事 {len(rep)} 通、書き換え後のフラッシュが狙いと同じ: {same}  違うページ {bad[:8]}')
        for r in rep:
            print('   ', r)
        if not same:
            ok = False
            break
        cur = fl
        k += 1
    print('全段そろった' if ok else '途中で外れた')
