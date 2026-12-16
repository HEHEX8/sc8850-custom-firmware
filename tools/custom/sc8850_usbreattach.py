#!/usr/bin/env python3
"""**使わない** (実機の Build 0074 で悪化: 抜き差ししても戻らなくなった、local/builds/build75/README.md)。
USB のサブ MCU が自分で抜き差しをやり直す (2026-10-18): ウォッチドッグの再起動 (USB の書き換え、診断のリセット) の後、
3〜4 割で Mac が SC-8850 を認めないまま (サブ MCU は USB リセットを 1 回見たきり、SETUP が来ない)、抜き差しで必ず直る件の直し。

main の最後 0x05e2 (JSR 0x05f5 で USB を立ち上げ → CLI → その場で回る) を見張りのループへ:
  立ち上げの後、状態 $a9 が 5 (構成済み) になるのを TIMEOUT 刻み待つ。ならなければ USB の割り込みを止め (CLB 0,$05)、
  USBC ($13) = 0 で USB を切り (DC-DC が止まり D+ の引き上げが外れる = 抜いたのと同じ)、OFF 刻み待って、状態を 2 に戻し
  0x05f5 で立ち上げ直す。事象 0x1b を SH へ (純正の SH は読み捨て、sc8850_usblog.py の記録に残る)。構成済みになったら元どおり回る。
1 刻み = DEY の 256 回 x 256 (約 33 万サイクル)。ticks=True なら 16 刻みごとに事象 0x10 (速さを SH の時刻で測る試験用)。
電源投入でも同じ道を通るが、ふつうは最初の数百 ms で構成済みになるので何も起きない。背面スイッチが USB 以外 ($a8 ≠ 0) の道は変えない。
足すコードはサブ MCU の像 0x2080- (0 の空き)、変数 $2101 / $2103 (同じく像の中の SRAM)。事象を積む補助 0x2000 は
sc8850_submcu_trace.py と同じもの (ここでも置く)。
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
import sc8850_usbmidi as UM  # noqa: E402

PUSH = (0x2000, bytes.fromhex('8d5801 98 48 a900 20270c 68 a8 60'.replace(' ', '')))
HOOK = (0x05e2, bytes.fromhex('20f505'), bytes.fromhex('4c8020'))
TIMEOUT, OFF = 0x40, 0x10


def supervisor(ticks=False, timeout=TIMEOUT, off=OFF):
    tick = '' if not ticks else 'ad0321 290f d005 a910 200020'          # 16 刻みごとに事象 0x10
    body = (
        '20f505'            # JSR $05f5 (USB の立ち上げ)
        '58'                # CLI
        f'a9{timeout:02x} 8d0321'           # L1: 刻みの数
        'a900 8d0121'       # L2
        'a5a9 c905 f0__'    # L3: 構成済みなら done へ
        'a000 88 d0fd'      # 256 回
        'ce0121 d0__'       # → L3
        + tick +
        'ce0321 d0__'       # → L2
        '1f05 3c0013 a91b 200020'           # 切る: USB の割り込みを止め、USBC = 0、事象 0x1b
        f'a9{off:02x} 8d0321'               # 待つ
        'a900 8d0121'       # O2
        'a000 88 d0fd'      # O3/O4
        'ce0121 d0__'       # → O3
        'ce0321 d0__'       # → O2
        '3c02a9 20f505 4c8420'              # 状態 2、立ち上げ直し、→ L1
        '80fe'              # done: 元どおりその場で回る
    ).replace(' ', '')
    return assemble(body)


def assemble(h):
    """'__' の分岐先を順に埋める (L3 → done、L3、L2、O3、O2)"""
    code = bytearray()
    marks = []
    i = 0
    while i < len(h):
        if h[i:i + 2] == '__':
            marks.append(len(code))
            code.append(0)
        else:
            code.append(int(h[i:i + 2], 16))
        i += 2
    # 位置: 本体の固定の並びから求める
    def at(pattern, start=0):
        k = bytes(code).find(bytes.fromhex(pattern), start)
        assert k >= 0, pattern
        return k
    L2 = at('a9008d0121')
    L3 = at('a5a9c905')
    done = len(code) - 2
    O2 = at('a9008d0121', L2 + 1)
    O3 = at('a00088d0fd', O2)
    targets = [done, L3, L2, O3, O2]
    for m, t in zip(marks, targets):
        rel = t - (m + 1)
        assert -128 <= rel <= 127
        code[m] = rel & 0xff
    assert code[at('4c8420'):at('4c8420') + 3] == bytes.fromhex('4c8420')
    return bytes(code)


def image_patches(img, ticks=False):
    sub = img[UM.IMG_OFF:UM.IMG_OFF + 0x8000]
    a, old, new = HOOK
    assert sub[a:a + 3] == old, 'main の最後が純正と違う'
    code = supervisor(ticks)
    assert code[4:6] == bytes.fromhex('a9' + f'{TIMEOUT:02x}') and 0x2080 + 4 == 0x2084   # JMP $2084 の行き先 = L1
    out = [(UM.IMG_OFF + a, new), (UM.IMG_OFF + 0x2080, code)]
    pa, pd = PUSH
    if sub[pa:pa + len(pd)] != pd:
        assert all(b == 0 for b in sub[pa:pa + len(pd)])
        out.append((UM.IMG_OFF + pa, pd))
    assert all(b == 0 for b in sub[0x2080:0x2080 + len(code)])
    return out


if __name__ == '__main__':
    import sc8850_usblog as L
    ticks = '--ticks' in sys.argv
    args = [x for x in sys.argv[1:] if not x.startswith('--')]
    img = bytearray(open(args[0], 'rb').read())
    for o, d in image_patches(bytes(img), ticks):
        img[o:o + len(d)] = d
    open(args[1], 'wb').write(L.fix_checksum(img))
