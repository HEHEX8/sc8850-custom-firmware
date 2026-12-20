#!/usr/bin/env python3
"""本体で、LSP の輪の 1 マスを毎サンプル記録する (第 89 回)。走っているプログラムの末尾に置いた 5 語の探りが、1 巡ごとに
R[TAG] へ目印を、R[TAG + 1] へそのマスの値を書く。改造ファームの LSPDUMP のモード 2 (30 0C 02 目印) は、ホストの番地 0 が
目印になるまで待ち、そこから番地を下りながら 1 サンプルに 1 つ読む。これで輪が回っても同じ論理上のマスを追え、値の 512 個の
続いたサンプルが取れる。同じ探りをエミュでも走らせる (その lsptrace は探りの読み込みの語の後の値を出す)。両方の列の要約を出し、JSON に書く。

    local/venv/bin/python tools/firmware/sc8850_lsptrack.py OUT.json --efx-type 1107 --cell 77 [--slot 169] [--wait 12]
        [--image IMAGE.bin] [--tag-cell 5b] [--hw-only | --emu-only] [--src A|B]   (--src: マスの代わりにアキュムレーター)

Build 0044 以降が要る (LSPDUMP のモード 2)。探りは --slot から 5 語を上書きし (既定: プログラムの後の最初の空き語)、
R[TAG]、R[TAG + 1] はプログラムが使っていない所でなければならない (lsp_blockfix.py が輪の空きの並びを出す)。
"""
import argparse
import json
import os
import subprocess
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
import sc8850_usbflash_send as H  # noqa: E402
import sc8850_lspdump as D  # noqa: E402
import sc8850_lspprobe as P  # noqa: E402

TAG_WORD = P.imm(4, 0x7f, 'A', True)      # A = 127 << 15 = 4161536
TAG = 0x7f << 15


def probe(cell, src, tag_cell):
    """A = 目印; A = R[cell] (またはアキュムレーター src); -; R[tag] <- A (目印); R[tag + 1] <- A (値)"""
    load = P.mac(cell, 0x20, 'A', True, None, shift5=True) if src is None else 0
    second = P.store(tag_cell + 1, src) if src else P.store(tag_cell + 1)
    return [TAG_WORD, load, 0, P.store(tag_cell), second]


def setup_msgs(a):
    class Args:
        efx_type, wait, no_notes, seed = a.efx_type, a.wait, a.no_notes, a.seed
    return D.setup(Args)


def kick_msgs(v):
    """LSP を止め、輪のマスをすべて v にして走らせる (全マスが同じなので輪の回り具合が効かず、実機とエミュが
    まったく同じ状態からプログラムを始める。第 90 回)"""
    return [bytes.fromhex(m) for m in D.S._lspwrite([(0x3fff, 0x1001)] + [(c, v & 0xffffff) for c in range(0x80)] +
                                                    [(0x3fff, 0x0001)])]


def run_hw(a, probes, slot):
    """probes: [(名前, 語)]。1 回の実行の中で順に記録する (同じ落ち着いた状態)"""
    args = setup_msgs(a)
    subprocess.run([H.SYSEXIO, H.PORT] + args + ['listen:0.1'], capture_output=True)
    out = {}
    for name, words in probes:
        if words:
            items = [(0x80 + slot + k, w) for k, w in enumerate(words)]
            H.talk([H.dt1(P.LSPWRITE, b''.join(H.sept(x, 2) + H.sept(w, 4) for x, w in items))], listen=0.3)
        if a.kick is not None:
            H.talk(kick_msgs(a.kick), listen=0.0)
        time.sleep(a.settle)
        H.talk([H.dt1(D.LSPDUMP, bytes([2]) + H.sept(TAG, 5))], listen=0.6)
        vals = []
        n = 513
        for i in range(0, n, 64):
            vals += D.P.peek_values(H.talk(D.peeks(n)[i // 4:(i + 64) // 4], listen=0.5)) or []
        if len(vals) != n:
            sys.exit(f'{n} 個のうち {len(vals)} 個しか読めなかった')
        out[name] = ([P.sx(v) for v in vals[:512]], vals[512])
    H.talk([D.gs(0x40007f, [0])], listen=0.3)
    return out


def run_emu(a, probes, slot):
    import xp_probe as X
    import sc8850_bench as B
    roms = B.emu_roms(a.image)
    d = os.path.dirname(roms)
    lines = ['wait 320000'] + D.S.emu_lines(setup_msgs(a), 'midip 0')
    for i, (name, words) in enumerate(probes):
        lines += [f'lspwrite {0x80 + slot + k:x} {w:x}' for k, w in enumerate(words)]
        if a.kick is not None:          # 実機と同じメッセージを送り、その窓を探すための長い記録を取る
            lines += ['wait 9600'] + D.S.emu_lines([m.hex(' ') for m in kick_msgs(a.kick)], 'midip 0')
            lines += [f'lsptrace {d}/tr{i}.txt {int((a.settle + 1.5) * 32000)}', f'wait {int((a.settle + 1.6) * 32000)}']
            continue
        lines += [f'wait {int(a.settle * 32000)}', f'lsptrace {d}/tr{i}.txt 520', 'wait 600']
    subprocess.run([X.DRIVER, roms, X.WAVE, os.path.join(d, 't')], input='\n'.join(lines) + '\n', text=True, capture_output=True)
    pc = 0x80 + (int(a.emu_pc, 16) if a.emu_pc else slot + 1)
    out = {}
    for i, (name, words) in enumerate(probes):
        v = []
        for l in open(os.path.join(d, f'tr{i}.txt')):
            ps, p, av, bv, e = l.split()
            if int(p, 16) == pc:
                v.append(int(bv if a.src == 'B' else av))
        out[name] = v if a.kick is not None else v[:512]
    return out


def summary(v):
    import numpy as np
    x = np.array(v, dtype=float)
    d = np.diff(x)
    steps = np.nonzero(d)[0]
    return dict(n=len(v), min=int(x.min()), max=int(x.max()), mean=round(float(x.mean()), 1), changes=int(len(steps)),
                first=v[:24])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('out')
    ap.add_argument('--efx-type', required=True)
    ap.add_argument('--seed', type=int, default=0, help='刺激の変種 0-11 (tools/common/sc8850_stimulus.py)')
    ap.add_argument('--cell', help='記録する輪の位置 (16 進、, 区切りでいくつでも)。同じ実行の中で順に記録する')
    ap.add_argument('--src', choices=['A', 'B'], help='マスの代わりにアキュムレーター (その移り変わり) を記録する')
    ap.add_argument('--slot', help='探りの最初の語 (プログラムの枠、16 進)。既定: プログラムの後')
    ap.add_argument('--tag-cell', default='5b')
    ap.add_argument('--wait', type=float, default=12, help='和音から探りを入れるまでの秒')
    ap.add_argument('--settle', type=float, default=1.0, help='探りを入れてから記録するまでの秒')
    ap.add_argument('--image', default=os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', 'local', 'builds', 'build44', 'R01678145_custom_b0044.bin'))
    ap.add_argument('--tag-value', help='探りの語を置かない: 実機でこの値 (16 進、24 ビット) を持つマスの次のマスを追う')
    ap.add_argument('--emu-pc', help='--tag-value と一緒に: エミュはその代わりに、このプログラムの枠 (16 進) の後の A を記録する (lsptrace)')
    ap.add_argument('--no-notes', action='store_true', help='和音を鳴らさずにエフェクトを設定する')
    ap.add_argument('--kick', type=int, help='探りを入れた後: LSP を止め、輪のマスをすべて KICK にして走らせる (決まった始まり)')
    ap.add_argument('--hw-only', action='store_true')
    ap.add_argument('--emu-only', action='store_true')
    a = ap.parse_args()
    import lsp_blockfix as B
    t = int(a.efx_type, 16)
    prog = next(p['program'] for p in json.load(open(os.path.join(B.LSPDIR, 'index.json')))['programs']
                for u in p['usedBy'] if u['type'] == '%04x' % t)
    pw = next(w for k, _, w in B.programs() if k == prog)
    slot = B.BASE + len(pw) if a.slot is None else int(a.slot, 16)
    stock = [0] * B.BASE + list(pw) + [0] * (B.LAST + 1 - B.BASE - len(pw))
    cells = a.cell.split(',') if a.cell else ['']
    if a.tag_value:
        global TAG
        TAG = int(a.tag_value, 16) & 0xffffff
        probes = [('tagged', [])]
    else:
        probes = [(c or a.src, probe(int(c, 16) if c else 0, a.src, int(a.tag_cell, 16))) for c in cells]
        # 探りが ERAM の番地の桁 (ii のビット 0-2、読み書きの前の窓) を持つ 0 の語に入ることがある:
        # プログラムの ERAM の番地が動かないよう、その桁は残す (第 90 回、GTR Multi 3 にはほかに 5 語の空きがない)
        for k in range(5):
            if slot + k <= B.LAST:
                assert stock[slot + k] & 0xf8ffff == 0, f'枠 {slot + k:#x} にプログラムの語がある'
        probes = [(n, [w | (stock[slot + k] & 0x070000 if slot + k <= B.LAST else 0) for k, w in enumerate(ws)])
                  for n, ws in probes]
    res = dict(efx_type=a.efx_type, cells=cells, src=a.src, slot=slot, wait=a.wait, hw={}, emu={})
    hw = run_hw(a, probes, slot) if not a.emu_only else {}
    emu = run_emu(a, probes, slot) if not a.hw_only else {}
    for name, _ in probes:
        if name in hw:
            v, polls = hw[name]
            res['hw'][name] = v
            print(f'hw  [{name}]', '目印あり' if polls else '目印が見つからない', summary(v))
        if name in emu:
            res['emu'][name] = emu[name]
            print(f'emu [{name}]', summary(emu[name]))
    json.dump(res, open(a.out, 'w'))


if __name__ == '__main__':
    main()
