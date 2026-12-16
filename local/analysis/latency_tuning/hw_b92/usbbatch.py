# 実機 (Build 0092) の USB の測定: BENCH の表 4 種と、30 07 の再起動ごとの起動の記録 (DIAG)。結果は hw_b92/ に
import sys, os, subprocess, time, json
sys.path.insert(0, 'tools'); import toolpath
import sc8850_usbflash_send as H
D = 'local/analysis/latency_tuning/hw_b92'
log = open(f'{D}/usbbatch.txt', 'a')
def say(*a):
    s = ' '.join(str(x) for x in a); print(s, flush=True); log.write(s + '\n'); log.flush()
def diag():
    for _ in range(3):
        try:
            for c, p in H.talk([H.dt1(6, b'\x00')], listen=1.0):
                if c == 6:
                    v = [sum((p[i + k] & 0x7f) << (7 * (4 - k)) for k in range(5)) for i in range(0, len(p) - 4, 5)]
                    ms = lambda x: round(x / 28224, 1)
                    return dict(total=ms(v[0]), e0=ms(v[3]), start=ms(v[6]), end=ms(v[7]), boots=v[2],
                                timeouts=[(v[4] >> (24 - 8 * k)) & 255 for k in range(4)] + [(v[5] >> (24 - 8 * k)) & 255 for k in range(3)], stage=v[5] & 255)
        except RuntimeError:
            pass
        time.sleep(2)
    return None
if 'bench' in sys.argv[1:]:
    for name, args in (('plain', []), ('dma', ['--dma']), ('load', ['--load']), ('rx', ['--rx']), ('gap', ['--gap'])):
        r = subprocess.run(['local/venv/bin/python', 'tools/firmware/sc8850_bench.py', 'hw', *args, '--out', f'{D}/bench_{name}.json'], capture_output=True, text=True)
        say('BENCH', name, '失敗' if r.returncode else '済み', r.stdout.strip().splitlines()[-1:] if r.stdout else '', r.stderr[-200:] if r.returncode else '')
if 'reboot' in sys.argv[1:]:
    say('再起動前', diag())
    for i in range(int(os.environ.get('REBOOTS', '10'))):
        try:
            H.talk([H.dt1(7, b'')], listen=0.5)
        except RuntimeError as e:
            say(i, '30 07 を送れない', str(e)[:80]); break
        time.sleep(4)
        got = H.wait_module(tries=60)
        d = diag()
        say(i + 1, 'ページ', len(got), d)
