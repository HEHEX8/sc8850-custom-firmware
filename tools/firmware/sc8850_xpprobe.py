#!/usr/bin/env python3
"""XP のエフェクトの DSP の計算を実機で測る (#37)。改造ファームの poke の命令で、XP チップ 1 (0xa80000、システムの
リバーブ・コーラス) のプログラムを小さな試験のプログラムに置き換える。試験のプログラムは入力を即値で作り、
係数を掛けて結果を IRAM3 の升に蓄える。それを peek の命令で、純正のファームが IRAM3 を読むのと同じやり方
(0x3200 + 4n をロングで読み、続いて 0x3912 / 0x3910) で読み戻す。終わったら実機をリセットする (リバーブの
プログラムは起動で戻る)。同じメッセージをエミュでも走らせ、模型の答えを得る。

    local/venv/bin/python tools/firmware/sc8850_xpprobe.py hw   [--keep]     (--keep: 終わりにリセットしない)
    local/venv/bin/python tools/firmware/sc8850_xpprobe.py emu IMAGE.bin [--round trunc|floor|near|nearup]

peek / poke / reset の命令のある Build 0034 が要る (tools/custom/sc8850_usbflash.py、表示の SysEx 30 0A / 0B / 07)。
命令の語 (tools/dsp/xp_dsp_dis.py): store はビット 14-15 (1 で IRAM を読む、3 で累算器を蓄える)、IRAM のアドレスは 6-13
(0xc0 + n = IRAM3 の升 n)、op は 0-5 (mode << 4 | function)。function 13 の mode 1 / 2 = acc & / | 即値 (CRAM。入力は正にして作り、負は function 6 で反転)、function 1 = 掛け算を始める (mode 2: IRAM の読みの保持 / latch) を CRAM の係数 (符号付き 14 ビット << {0,1,2,4}、
1.0 = 8192) で、function 5 = acc = 最後の積。
"""
import argparse
import os
import subprocess
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
import sc8850_usbflash_send as H  # noqa: E402

CHIP = 0xa80000
PRAM, CRAM, IRAM3 = CHIP + 0x3400, CHIP + 0x2c00, CHIP + 0x3200
RB_HI, RB_LO = CHIP + 0x3912, CHIP + 0x3910
SLOTS = 288
PEEK, POKE, RESET = 10, 11, 7
IN_CELL, OUT_CELL = 0x10, 0x20        # IRAM3 の升: 入力は 0x10 から、結果は 0x20 から (状態の升、パラメーターより下)

# (入力, CRAM の係数の語): 積の端数が +-1/2、+-1/4、+-3/4 と、両方の符号のちょうど半分 (tie) を覆う
CASES = [(1, 0x1000), (-1, 0x1000), (3, 0x1000), (-3, 0x1000), (1, 0x3000), (-1, 0x3000), (3, 0x3000), (-3, 0x3000),
         (5, 0x0800), (-5, 0x0800), (7, 0x0800), (-7, 0x0800), (1, 0x1800), (-1, 0x1800), (3, 0x2800), (-3, 0x2800),
         (4097, 0x1000), (-4097, 0x1000), (100, 0x0f80), (-100, 0x0f80), (100, 0x3700), (-100, 0x3700),
         (1, 0x1fff), (-1, 0x1fff), (2, 0x0001), (-2, 0x0001), (8191, 0x0001), (-8191, 0x0001)]


def sext(v, bits):
    v &= (1 << bits) - 1
    return v - (1 << bits) if v & (1 << (bits - 1)) else v


def coef(c):
    return sext(c & 0x3fff, 14) << [0, 1, 2, 4][c >> 14]


def word(store=0, mem=0, op=0):
    return (store << 14) | (mem << 6) | op


def program():
    """288 枠の (PRAM の語, CRAM の語)。"""
    pram, cram = [0] * SLOTS, [0] * SLOTS
    pc = 0
    for k, (v, c) in enumerate(CASES):
        steps = [(word(op=0x1d), 0x0000),                       # acc = acc & 0
                 (word(op=0x2d), abs(v) & 0x3fff)]               # acc = acc | |v| (負の即値は
        if v < 0:                                                # 0x00ffffff のようになり、24 ビットの升で飽和する)
            steps.append((word(op=0x06), 0))                     # acc = -acc
        steps += [
                 (word(store=3, mem=0xc0 + IN_CELL + (k & 15)), 0),
                 (word(store=1, mem=0xc0 + IN_CELL + (k & 15)), 0),
                 (word(op=0x21), c),                             # IRAM の読みの保持 (latch) に c を掛ける
                 (word(op=0x05), 0),                             # acc = 積
                 (word(store=3, mem=0xc0 + OUT_CELL + k), 0)]    # 升 <- acc (この枠の ALU の前)
        for w, cr in steps:
            pram[pc], cram[pc] = w, cr
            pc += 1
    assert pc <= SLOTS and OUT_CELL + len(CASES) <= 0x3c
    return pram, cram


def poke_messages(entries, per=16):
    """entries: [(size, address, value)] -> 1 つに最大 `per` 個の書き込みを入れた SysEx のメッセージ。"""
    out = []
    for i in range(0, len(entries), per):
        data = b''.join(bytes([s]) + H.sept(a, 5) + H.sept(v & 0xffffffff, 5) for s, a, v in entries[i:i + per])
        out.append(H.dt1(POKE, data))
    return out


def peek_message(reads):
    return H.dt1(PEEK, b''.join(bytes([s]) + H.sept(a, 5) for s, a in reads))


def readback_reads(cells):
    reads = []
    for n in cells:
        reads += [(4, IRAM3 + 4 * n), (2, RB_HI), (2, RB_LO)]
    return reads


def decode_readback(values):
    """peek の返事の値 (升ごとに long, hi, lo) -> 24 ビット符号付きの升の値。"""
    return [sext(((values[i + 1] & 0xff) << 16) | (values[i + 2] & 0xffff), 24) for i in range(0, len(values), 3)]


def peek_values(rep):
    """すべての peek の返事の値を順に返す (peek のメッセージ 1 つに返事 1 つ: メッセージは小さく、4 升ずつにする)。"""
    out = []
    for cmd, p in rep:
        if cmd == PEEK:
            out += [H.unsept(p[5 * k:5 * k + 5]) for k in range(len(p) // 5)]
    return out or None


def expected(v, c):
    p = v * coef(c)
    q, r = divmod(abs(p), 8192)
    trunc = q if p >= 0 else -q
    floor = p >> 13
    near = (abs(p) + 4096) // 8192 * (1 if p >= 0 else -1)
    nearup = (p + 4096) >> 13
    return dict(trunc=trunc, floor=floor, near=near, nearup=nearup, exact=p / 8192)


def messages():
    pram, cram = program()
    pokes = [(2, CRAM + 2 * i, cram[i]) for i in range(SLOTS)] + [(4, PRAM + 4 * i, pram[i]) for i in range(SLOTS)]
    cells = list(range(OUT_CELL, OUT_CELL + len(CASES)))
    return poke_messages(pokes), [peek_message(readback_reads(cells[i:i + 4])) for i in range(0, len(cells), 4)]


def report(cells):
    rules = ['trunc', 'floor', 'near', 'nearup']
    hits = {r: 0 for r in rules}
    print(f'{"input":>7} {"coef":>6} {"exact":>10} {"got":>7}   ' + ' '.join(f'{r:>6}' for r in rules))
    for (v, c), got in zip(CASES, cells):
        e = expected(v, c)
        for r in rules:
            hits[r] += e[r] == got
        print(f'{v:7d} {c:06x} {e["exact"]:10.4f} {got:7d}   ' + ' '.join(f'{e[r]:6d}' for r in rules))
    print('一致:', ', '.join(f'{r} {hits[r]}/{len(CASES)}' for r in rules))


def run_hw(keep):
    pokes, peek = messages()
    H.talk(pokes, listen=0.3)
    vals = peek_values(H.talk(peek, listen=1.0))
    if not keep:
        H.talk([H.dt1(RESET)], listen=0.2)
    return decode_readback(vals) if vals else None


def run_emu(image, rnd):
    import xp_probe as X
    import sc8850_bench as B
    roms = B.emu_roms(image)
    pokes, peek = messages()
    lines = ['wait 320000'] + sum([[f'midip 0 {m.hex(" ")}', 'wait 640'] for m in pokes], []) + \
            ['wait 3200'] + sum([[f'midip 0 {m.hex(" ")}', 'wait 1600'] for m in peek], []) + ['wait 3200', 'midiout']
    tr = os.path.join(os.path.dirname(roms), 'xp.trace')
    env = dict(os.environ, **({'XP_ROUND': rnd} if rnd != 'trunc' else {}))
    subprocess.run([X.DRIVER, roms, X.WAVE, tr], input='\n'.join(lines) + '\n', text=True, capture_output=True, env=env)
    vals = peek_values(H.replies(l for l in open(tr) if l.startswith('MU')))
    return decode_readback(vals) if vals else None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('mode', choices=['hw', 'emu'])
    ap.add_argument('image', nargs='?')
    ap.add_argument('--keep', action='store_true')
    ap.add_argument('--round', default='trunc')
    a = ap.parse_args()
    cells = run_hw(a.keep) if a.mode == 'hw' else run_emu(a.image, a.round)
    if cells is None:
        sys.exit('読み戻しの返事がない')
    report(cells)


if __name__ == '__main__':
    main()
