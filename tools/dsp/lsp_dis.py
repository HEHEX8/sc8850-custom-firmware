#!/usr/bin/env python3
"""SC-8850 のエフェクト DSP (富士通 MB87837「LSP」) のマイクロコードの逆アセンブラー。gearmulator の lspLib の
命令の解き方に従う (custom_chips/lsp/lsp_program.h、lsp_interpreter.h)。

    local/venv/bin/python tools/dsp/lsp_dis.py local/rom/unpacked/lsp/25_Reverb.bin        # 一覧
    local/venv/bin/python tools/dsp/lsp_dis.py --summary local/rom/unpacked/lsp/index.json  # プログラムごとに 1 行

プログラムの語は 24 ビット: ii (命令 / 書きの制御)、rr (メモリーのずれ、倍率、スロット)、cc (係数)。
  ii & 0xe0: 0x80 MUL、0xc0/0xe0 特殊 (slot = rr & 0x1f)、0xa0 |x| つきの MAC、それ以外は MAC
  ii & 0x18: 演算の前に ring[memOffs] へ蓄えるアキュムレーターの履歴の値 (A 飽和、B 飽和、A 生)
  ii & 0x07: ERAM の番地の 3 ビット。ERAM のアクセスの前の 6 個がその番地を作る
  rr & 0x7f: リングのずれ (1-4 は代わりに 1 << 7/12/17/22 の即値を選ぶ)、rr & 0x80: シフト 5 (でなければ 7)
SC-8850 の読み込み係 (プログラム ROM 0x271088) は、プログラムの語 k を LSP のホストの番地 0x8a + k に書く。つまり
プログラムの枠 0x0a + k。枠 0-9 と 0 の埋めは ROM のプログラムの一部ではない。
"""
import argparse
import json
import os
import sys

SLOTS = {0x0d: 'jmp.neg', 0x0e: 'jmp.nonneg', 0x0f: 'jmp', 0x10: 'eram.write', 0x13: 'tap2+coef1', 0x14: 'coef1',
         0x15: 'coef2', 0x18: 'audio.out', 0x1a: 'eram.read0', 0x1b: 'eram.read1', 0x1c: 'eram.read2',
         0x1d: 'eram.read3', 0x1e: 'audio.in'}
SRC = {0: None, 0x08: 'A', 0x10: 'B', 0x18: 'Araw'}
RATE = 32000.0          # 仮定した LSP の標本化の頻度 (このエミュの XP の出力の頻度)
SLOTS_TOTAL, BASE = 384, 0x0a


def load(path):
    b = open(path, 'rb').read()
    if len(b) == 0x200 * 3:      # LSP のホストの像まるごと (xptrace dumplsp): プログラム = ホスト 0x80-0x1ff
        return [int.from_bytes(b[3 * a:3 * a + 3], 'big') for a in range(0x80, 0x200)]
    words = [0] * SLOTS_TOTAL
    for k in range(len(b) // 4):
        words[BASE + k] = int.from_bytes(b[4 * k + 1:4 * k + 4], 'big')
    return words


def decode(w):
    if w == 0:
        return {'op': 'skip'}
    ii, rr, cc = w >> 16, (w >> 8) & 0xff, w & 0xff
    scc = cc - 256 if cc & 0x80 else cc
    d = {'ii': ii, 'rr': rr, 'cc': scc, 'mem': rr & 0x7f, 'shift': 5 if rr & 0x80 else 7,
         'src': SRC[ii & 0x18], 'ectl': ii & 7}
    d['imm'] = 2 + d['mem'] * 5 if 1 <= d['mem'] <= 4 else 0
    opc = ii & 0xe0
    if opc == 0x80:
        d['op'] = 'mul'
        d.update(lower=bool(cc & 0x40), accB=bool(cc & 0x10), neg=bool(cc & 4), coef2=bool(cc & 2),
                 replace=bool(cc & 8) and not cc & 0x40)
    elif opc in (0xc0, 0xe0):
        d['op'] = 'special'
        d['slot'] = rr & 0x1f
        d['accB'] = bool(ii & 0x20)
        d['replace'] = bool(rr & 0x20)
    else:
        d['op'] = 'macabs' if opc == 0xa0 else 'mac'
        d['accB'] = bool(ii & 0x40)
        d['replace'] = bool(ii & 0x20) or opc == 0xa0
    return d


def eram(words, pc):
    """pc での ERAM のアクセスの (種類, 基点の番地, 2 つ目のタップ)、または None (lsp_program.h の decodeEram)。"""
    d = decode(words[pc])
    if d['op'] != 'special' or d['src'] is None:
        return None
    rd = 0x1a <= d['slot'] <= 0x1d
    wr = d['slot'] == 0x10
    if not (rd or wr):
        return None
    start = pc - (8 if wr else 12)
    if start < 0:
        return None

    def write_start(k):
        e = decode(words[k])
        return e['op'] == 'special' and e['slot'] == 0x10 and e['src'] is None and (words[k] >> 16) & 7 != 0
    # 書きの番地の連なりは、その始めの語 (スロット 0x10、源なし) に続き、普通は 8 つ前。GTR Multi 3 は
    # 命令が 1 つ多い (実機: 448 ms のディレイのずれはない) ので、そのときは 9 つ前の始めの語を取る
    if wr and start >= 1 and not write_start(start) and write_start(start - 1):
        start -= 1
    ctrl = lambda i: (words[start + i] >> 16) & 7
    second = (ctrl(0) & 6) == 4
    base = 0
    for i in range(1, 7):
        inc = ctrl(i) << ((i - 1) * 3)
        if second:
            inc = 1 if (ctrl(i) == 2 and i == 1) else 0
        if i < 6 or ctrl(i) & 1:
            base += inc
    return ('read' if rd else 'write', base & 0xffff, second)


def text(words, pc):
    d = decode(words[pc])
    if d['op'] == 'skip':
        return 'nop'
    acc = 'B' if d.get('accB') else 'A'
    store = f"ring[{d['mem']:02x}]<-{d['src']}; " if d['src'] and d['op'] != 'special' else ''
    operand = f"#1<<{d['imm']}" if d['imm'] else f"ring[{d['mem']:02x}]"
    k = d['cc'] / (1 << d['shift'])
    if d['op'] in ('mac', 'macabs'):
        verb = '=' if d['replace'] else '+='
        s = f"{store}{acc} {verb} {operand} * {k:+.4f}" + (' (abs)' if d['op'] == 'macabs' else '')
    elif d['op'] == 'mul':
        coef = 'coef2' if d['coef2'] else 'coef1'
        verb = '=' if d['replace'] else '+='
        s = f"{store}{acc} {verb} {'-' if d['neg'] else ''}{operand} * {coef}{'.lo' if d['lower'] else '.hi'} >>{d['shift']}"
    else:
        name = SLOTS.get(d['slot'], f"slot{d['slot']:02x}")
        src = d['src'] or '-'
        s = f"{name} {src}"
        if d['slot'] == 0x10 and d['src'] is None and d['cc'] and pc:
            # 前の語の係数の下位バイトも (lspLib の imm50d0): + ring[prev] * ucc / 2^(8 + shift)。
            # なので係数は 2 つの語にまたがる 16 ビット = (符号つきの上位バイト、符号なしの下位バイト)
            p = decode(words[pc - 1])
            fine = (d['cc'] & 0xff) / (1 << (8 + d['shift']))
            s = f"{acc} += ring[{p['mem']:02x}] * {fine:+.6f} (low byte"
            if p['op'] in ('mac', 'macabs') and p['shift'] == d['shift']:
                s += f"; coefficient {p['cc'] / (1 << p['shift']) + fine:+.6f}"
            s += ')'
        if d['slot'] in (0x0d, 0x0e, 0x0f):
            s += f" -> {((d['cc'] & 0xff) << 1) - 0x80:03x}"
        elif d['slot'] in (0x18, 0x1a, 0x1b, 0x1c, 0x1d, 0x1e) and d['cc']:
            s += f"; {acc} {'=' if d['replace'] else '+='} x * {k:+.4f}"
        e = eram(words, pc)
        if e:
            s += f"  [ERAM {e[0]} @{e[1]:04x}{' +tap2' if e[2] else ''} = {e[1] / RATE * 1000:.1f} ms]"
    return s


def summary(words):
    reads, writes, muls, jumps, ins, outs = [], [], 0, 0, [], []
    for pc in range(SLOTS_TOTAL):
        d = decode(words[pc])
        if d['op'] == 'mul':
            muls += 1
        if d['op'] == 'special':
            if d['slot'] in (0x0d, 0x0e, 0x0f):
                jumps += 1
            if d['slot'] == 0x1e:
                ins.append(pc)
            if d['slot'] == 0x18:
                outs.append(pc)
        e = eram(words, pc)
        if e:
            (reads if e[0] == 'read' else writes).append(e[1])
    n = sum(1 for w in words if w)
    return {'words': n, 'eramReads': len(reads), 'eramWrites': len(writes), 'maxTapMs': round(max(reads, default=0) / RATE * 1000, 1),
            'muls': muls, 'jumps': jumps, 'audioIn': ins, 'audioOut': outs}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('path')
    ap.add_argument('--summary', action='store_true')
    a = ap.parse_args()
    if a.summary:
        ix = json.load(open(a.path))
        root = os.path.dirname(a.path)
        for e in ix['programs']:
            s = summary(load(os.path.join(root, e['file'])))
            users = ','.join(u['efx'] for u in e['usedBy']) or '(unused)'
            print(f"{e['program']:2d} {users[:16]:16s} words {s['words']:3d} eram r{s['eramReads']:2d}/w{s['eramWrites']:2d} "
                  f"max tap {s['maxTapMs']:7.1f} ms  mul {s['muls']:2d} jumps {s['jumps']} in {s['audioIn']} out {s['audioOut']}")
        return
    words = load(a.path)
    for pc in range(SLOTS_TOTAL):
        if words[pc]:
            print(f"{pc:03x}  {words[pc]:06x}  {text(words, pc)}")


if __name__ == '__main__':
    main()
