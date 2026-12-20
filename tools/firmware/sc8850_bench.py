#!/usr/bin/env python3
"""SC-8850 の CPU / バスの時間を、実機とエミュで、改造ファームの BENCH の命令から測る
(表示の SysEx 30 05 00、tools/custom/sc8850_usbflash.py の BENCH_TESTS、Build 0034 以降): 試験はそれぞれ、割り込みを止め DMAC を
止めて、ループを N 回と 2N 回まわし、MTU ch1/ch2 で CPU のステート数で測る。その差を N で割ると、1 回にかかる
ステート数になる (タイマーの開始 / 停止の分を除いて)。

    local/venv/bin/python tools/firmware/sc8850_bench.py hw  [--dma] [--out hw.json]
    local/venv/bin/python tools/firmware/sc8850_bench.py emu IMAGE.bin [--dma] [--out emu.json]
    local/venv/bin/python tools/firmware/sc8850_bench.py compare hw.json emu.json
    ... hw / emu --load: 割り込みを入れたままの試験だけ。SC8850_SERV_RATE.mid の 8 秒の所 (伸ばした音 104 個)
    ... hw / emu --rx: USB の受信の郵便受けを、SysEx の洪水の後ろで 1 バイトずつ (1 バイトあたり us)

--dma: DMAC を動かしたままにする (液晶への転送)。試験の番号のビット 6。
"""
import argparse
import json
import os
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
import sc8850_usbflash as UF  # noqa: E402
import sc8850_usbflash_send as H  # noqa: E402

BENCH = 5
N = 1000                         # 2N x 32 バイトが順番の試験の場所に収まること (そこでは 2N <= 2560)


def iterations(i):
    return N * 100 if UF.BENCH_TESTS[i][2] & 4 else N      # 割り込みの試験: 約 100 ms と 200 ms


def requests(dma, only=None):
    out = []
    for i in range(len(UF.BENCH_TESTS)):
        if only is not None and i not in only:
            continue
        if only is None and UF.BENCH_TESTS[i][0] in ('rxpoll', 'rxgap'):
            continue                # 後ろに洪水が要る: --rx
        n0 = iterations(i)
        for n in (n0, 2 * n0):
            out.append(H.dt1(BENCH, bytes([i | (0x40 if dma else 0)]) + H.sept(n, 3)))
    return out


def results(rep):
    got = {}
    for cmd, p in rep:
        if cmd == BENCH and len(p) == 9:
            got[(p[0] & 63, H.unsept(p[6:9]))] = H.unsept(p[1:6])
    table = {}
    for i, (loop, addr, dram, what) in enumerate(UF.BENCH_TESTS):
        n = iterations(i)
        a, b = got.get((i, n)), got.get((i, 2 * n))
        if a is not None and b is not None:
            table[i] = dict(what=what, per_iter=(b - a) / n, overhead=a - (b - a))
    return table


LOAD_MID = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', 'local', 'hwtest', 'SC8850_SERV_RATE.mid')
LOAD_AT = 8.0                    # SC8850_SERV_RATE.mid の何秒目: その負荷の区間 (6-12 秒、伸ばした音 104 個) の中
IRQ_TESTS = [i for i, t in enumerate(UF.BENCH_TESTS) if t[2] & 4]


RX_TESTS = [i for i, t in enumerate(UF.BENCH_TESTS) if t[0] == 'rxpoll']
GAP_TEST = next(i for i, t in enumerate(UF.BENCH_TESTS) if t[0] == 'rxgap')
RX_N = 2000                      # 郵便受けから読むバイト数 (と 2 x RX_N): 要求の後ろの洪水はそれより多く運ぶ
FLOOD = bytes([0xF0, 0x7D]) + bytes(i % 0x60 for i in range(6000)) + bytes([0xF7])   # 非商用の ID: 無視される


def run_hw_rx():
    rep = []
    for i in RX_TESTS:
        for n in (RX_N, 2 * RX_N):
            rep += H.talk([H.dt1(BENCH, bytes([i]) + H.sept(n, 3)), FLOOD], listen=1.0)
    got = {}
    for cmd, p in rep:
        if cmd == BENCH and len(p) == 9:
            got[H.unsept(p[6:9])] = H.unsept(p[1:6])
    return got


def run_emu_rx(image):
    import xp_probe as X
    roms = emu_roms(image)
    lines = ['wait 320000']
    for i in RX_TESTS:
        for n in (RX_N, 2 * RX_N):
            lines += [f'midip 0 {H.dt1(BENCH, bytes([i]) + H.sept(n, 3)).hex(" ")}', 'wait 1600',
                      f'midip 0 {FLOOD.hex(" ")}', 'wait 32000', 'midiout']
    tr = os.path.join(os.path.dirname(roms), 'rx.trace')
    subprocess.run([X.DRIVER, roms, X.WAVE, tr], input='\n'.join(lines) + '\n', text=True, capture_output=True)
    got = {}
    for cmd, p in H.replies(l for l in open(tr) if l.startswith('MU')):
        if cmd == BENCH and len(p) == 9:
            got[H.unsept(p[6:9])] = H.unsept(p[1:6])
    return got


def gaps(diag):
    s0, n0, s1, n1 = diag[3:7]
    return (f'パケットの最初のバイト {n0} 個: {s0 / max(n0, 1):.0f} ステート、ほかのバイト {n1} 個: {s1 / max(n1, 1):.0f} ステート '
            f'(平均 {(s0 + s1) / max(n0 + n1, 1):.0f})')


def diag_values(rep):
    for cmd, p in rep:
        if cmd == 6 and len(p) == 40:
            return [H.unsept(p[5 * k:5 * k + 5]) for k in range(8)]
    return None


def run_hw_gap():
    H.talk([H.dt1(BENCH, bytes([GAP_TEST]) + H.sept(3000, 3)), FLOOD], listen=1.0)
    return diag_values(H.talk([H.dt1(6)], listen=1.0))


def run_emu_gap(image):
    import xp_probe as X
    roms = emu_roms(image)
    lines = ['wait 320000', f'midip 0 {H.dt1(BENCH, bytes([GAP_TEST]) + H.sept(3000, 3)).hex(" ")}', 'wait 1600',
             f'midip 0 {FLOOD.hex(" ")}', 'wait 32000', f'midip 0 {H.dt1(6).hex(" ")}', 'wait 3200', 'midiout']
    tr = os.path.join(os.path.dirname(roms), 'gap.trace')
    subprocess.run([X.DRIVER, roms, X.WAVE, tr], input='\n'.join(lines) + '\n', text=True, capture_output=True)
    return diag_values(H.replies(l for l in open(tr) if l.startswith('MU')))


def emu_roms(image):
    import xp_probe as X
    d = tempfile.mkdtemp()
    roms = os.path.join(d, 'roms')
    os.makedirs(roms)
    for f in os.listdir(X.ROMS):
        if f != 'sc8850_program.bin':
            os.symlink(os.path.join(X.ROMS, f), os.path.join(roms, f))
    with open(image, 'rb') as src, open(os.path.join(roms, 'sc8850_program.bin'), 'wb') as dst:
        dst.write(src.read())
    return roms


def run_hw(dma, load=False):
    if not load:
        return results(H.talk(requests(dma), listen=1.5, gap_ms=100))
    import time
    play = subprocess.Popen([os.path.join(H.ROOT, 'local', 'bin', 'smfplay'), H.PORT, LOAD_MID], stdout=subprocess.DEVNULL)
    time.sleep(LOAD_AT)
    rep = H.talk(requests(dma, IRQ_TESTS), listen=1.0, gap_ms=100)
    play.wait()
    return results(rep)


def run_emu(image, dma, load=False):
    import xp_probe as X
    import smf_to_xptrace as S
    d = tempfile.mkdtemp()
    roms = os.path.join(d, 'roms')
    os.makedirs(roms)
    for f in os.listdir(X.ROMS):
        if f != 'sc8850_program.bin':
            os.symlink(os.path.join(X.ROMS, f), os.path.join(roms, f))
    with open(image, 'rb') as src, open(os.path.join(roms, 'sc8850_program.bin'), 'wb') as dst:
        dst.write(src.read())
    lines = ['wait 320000']
    only = None
    if load:                     # LOAD_AT までの曲 (その台本は、ドライバーの起動の待ちの後に始まる)
        lines, t, only = [], 0, IRQ_TESTS
        for l in S.script(LOAD_MID, tail=0.0).lines:
            if l.startswith('wait'):
                n = min(int(l.split()[1]), int(LOAD_AT * 32000) - t)
                if n <= 0:
                    break
                lines.append(f'wait {n}')
                t += n
            else:
                lines.append(l)
    for m in requests(dma, only):
        lines += [f'midip 0 {m.hex(" ")}', 'wait 3200', 'midiout']
    lines += ['wait 32000', 'midiout']          # 最後の (いちばん長い) 試験の返事
    tr = os.path.join(d, 'b.trace')
    subprocess.run([X.DRIVER, roms, X.WAVE, tr], input='\n'.join(lines) + '\n', text=True, capture_output=True)
    return results(H.replies(l for l in open(tr) if l.startswith('MU')))


def show(table):
    base = {0: table.get(0, {}).get('per_iter'), 1: table.get(1, {}).get('per_iter')}
    for i, t in sorted(table.items()):
        dram = UF.BENCH_TESTS[i][2]
        extra = ''
        if i >= 2 and dram < 2 and base[dram] is not None and UF.BENCH_TESTS[i][0].endswith('8'):
            extra = f'  -> 1 命令あたり {(t["per_iter"] - base[dram]) / 8:6.2f} ステート'
        print(f'{i:2d} 1 回あたり {t["per_iter"]:9.2f} ステート{extra}   {t["what"]}')


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('mode', choices=['hw', 'emu', 'compare'])
    ap.add_argument('files', nargs='*')
    ap.add_argument('--dma', action='store_true')
    ap.add_argument('--load', action='store_true', help='割り込みの試験だけ。SC8850_SERV_RATE.mid の負荷の区間の中で')
    ap.add_argument('--out')
    ap.add_argument('--gap', action='store_true', help='受信の郵便受けのバイトの間隔。パケットの最初のバイトとほかのもの')
    ap.add_argument('--rx', action='store_true', help='USB の受信の試験だけ。要求ごとに後ろに SysEx の洪水を置く')
    a = ap.parse_args()
    if a.gap:
        d = run_hw_gap() if a.mode == 'hw' else run_emu_gap(a.files[0])
        print(gaps(d) if d else 'no answer')
        return
    if a.rx:
        got = run_hw_rx() if a.mode == 'hw' else run_emu_rx(a.files[0])
        if RX_N in got and 2 * RX_N in got:
            per = (got[2 * RX_N] - got[RX_N]) / RX_N
            print(f'USB の受信の郵便受け: {per:.1f} ステート = 1 バイト {per / 28.224:.2f} us ({got})')
        else:
            print('返事なし', got)
        return
    if a.mode == 'compare':
        hw, emu = (json.load(open(f)) for f in a.files)
        for k in sorted(hw, key=int):
            h, e = hw[k]['per_iter'], emu.get(k, {}).get('per_iter')
            print(f'{int(k):2d} 実機 {h:9.2f}  エミュ {e if e is None else round(e, 2)!s:>9}  比 {h / e if e else 0:5.3f}   {hw[k]["what"]}')
        return
    table = run_hw(a.dma, a.load) if a.mode == 'hw' else run_emu(a.files[0], a.dma, a.load)
    show(table)
    if not a.load and len(table) < len(UF.BENCH_TESTS) - len(RX_TESTS) - 1:
        print(f'{len(UF.BENCH_TESTS)} 個の試験のうち、答えたのは {len(table)} 個だけ')
    if a.out:
        json.dump({str(k): v for k, v in table.items()}, open(a.out, 'w'), indent=1)


if __name__ == '__main__':
    main()
