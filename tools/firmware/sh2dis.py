#!/usr/bin/env python3
"""SH-2 (SH7016) disassembler for the SC-8850 program ROM: table-driven over the whole SH-2 instruction set, with PC-relative
literals resolved (mov.w / mov.l @(disp,pc) show the loaded value; branches show the target).

    local/venv/bin/python tools/firmware/sh2dis.py IMAGE.bin 0x271088 [COUNT]      (bus addresses: the image maps at 0x200000)

SH-3 / SH3-DSP も読める (SD-90 の本体用、docs/SD-90ファーム.md):
    local/venv/bin/python tools/firmware/sh2dis.py --cpu sh3dsp --base 0x88000000 sd90_main.bin 0x88024460 [COUNT]
--cpu sh3 は SH-3 の命令 (ldtlb、ssr / spc / バンク・レジスター、shad / shld、pref) を足す。
--cpu sh3dsp はさらに DSP の命令 (ldrs / ldre / setrc、DSP レジスターの lds / sts、movx / movy / movs、
32 ビットの並列命令) を足す。並列命令の演算の側 (2 語目) は op=0x.... のまま出す。
--cpu sh2 (既定) の出力は今までと同じ。
"""
import argparse
import struct
import sys

BASE = 0x200000

# (mask, value, text) with operand fields: n = Rn (bits 8-11), m = Rm (bits 4-7), d4 / d8 / d12 = displacements, i = imm8
OPS = [
    (0xffff, 0x0009, 'nop'), (0xffff, 0x000b, 'rts'), (0xffff, 0x0008, 'clrt'), (0xffff, 0x0018, 'sett'),
    (0xffff, 0x0028, 'clrmac'), (0xffff, 0x0019, 'div0u'), (0xffff, 0x002b, 'rte'), (0xffff, 0x001b, 'sleep'),
    (0xf0ff, 0x0002, 'stc sr,r{n}'), (0xf0ff, 0x0012, 'stc gbr,r{n}'), (0xf0ff, 0x0022, 'stc vbr,r{n}'),
    (0xf0ff, 0x000a, 'sts mach,r{n}'), (0xf0ff, 0x001a, 'sts macl,r{n}'), (0xf0ff, 0x002a, 'sts pr,r{n}'),
    (0xf0ff, 0x0029, 'movt r{n}'), (0xf0ff, 0x0003, 'bsrf r{n}'), (0xf0ff, 0x0023, 'braf r{n}'),
    (0xf00f, 0x0004, 'mov.b r{m},@(r0,r{n})'), (0xf00f, 0x0005, 'mov.w r{m},@(r0,r{n})'),
    (0xf00f, 0x0006, 'mov.l r{m},@(r0,r{n})'), (0xf00f, 0x0007, 'mul.l r{m},r{n}'),
    (0xf00f, 0x000c, 'mov.b @(r0,r{m}),r{n}'), (0xf00f, 0x000d, 'mov.w @(r0,r{m}),r{n}'),
    (0xf00f, 0x000e, 'mov.l @(r0,r{m}),r{n}'), (0xf00f, 0x000f, 'mac.l @r{m}+,@r{n}+'),
    (0xf000, 0x1000, 'mov.l r{m},@({d4l},r{n})'),
    (0xf00f, 0x2000, 'mov.b r{m},@r{n}'), (0xf00f, 0x2001, 'mov.w r{m},@r{n}'), (0xf00f, 0x2002, 'mov.l r{m},@r{n}'),
    (0xf00f, 0x2004, 'mov.b r{m},@-r{n}'), (0xf00f, 0x2005, 'mov.w r{m},@-r{n}'), (0xf00f, 0x2006, 'mov.l r{m},@-r{n}'),
    (0xf00f, 0x2007, 'div0s r{m},r{n}'), (0xf00f, 0x2008, 'tst r{m},r{n}'), (0xf00f, 0x2009, 'and r{m},r{n}'),
    (0xf00f, 0x200a, 'xor r{m},r{n}'), (0xf00f, 0x200b, 'or r{m},r{n}'), (0xf00f, 0x200c, 'cmp/str r{m},r{n}'),
    (0xf00f, 0x200d, 'xtrct r{m},r{n}'), (0xf00f, 0x200e, 'mulu.w r{m},r{n}'), (0xf00f, 0x200f, 'muls.w r{m},r{n}'),
    (0xf00f, 0x3000, 'cmp/eq r{m},r{n}'), (0xf00f, 0x3002, 'cmp/hs r{m},r{n}'), (0xf00f, 0x3003, 'cmp/ge r{m},r{n}'),
    (0xf00f, 0x3004, 'div1 r{m},r{n}'), (0xf00f, 0x3005, 'dmulu.l r{m},r{n}'), (0xf00f, 0x3006, 'cmp/hi r{m},r{n}'),
    (0xf00f, 0x3007, 'cmp/gt r{m},r{n}'), (0xf00f, 0x3008, 'sub r{m},r{n}'), (0xf00f, 0x300a, 'subc r{m},r{n}'),
    (0xf00f, 0x300b, 'subv r{m},r{n}'), (0xf00f, 0x300c, 'add r{m},r{n}'), (0xf00f, 0x300d, 'dmuls.l r{m},r{n}'),
    (0xf00f, 0x300e, 'addc r{m},r{n}'), (0xf00f, 0x300f, 'addv r{m},r{n}'),
    (0xf0ff, 0x4000, 'shll r{n}'), (0xf0ff, 0x4001, 'shlr r{n}'), (0xf0ff, 0x4002, 'sts.l mach,@-r{n}'),
    (0xf0ff, 0x4003, 'stc.l sr,@-r{n}'), (0xf0ff, 0x4004, 'rotl r{n}'), (0xf0ff, 0x4005, 'rotr r{n}'),
    (0xf0ff, 0x4006, 'lds.l @r{n}+,mach'), (0xf0ff, 0x4007, 'ldc.l @r{n}+,sr'), (0xf0ff, 0x4008, 'shll2 r{n}'),
    (0xf0ff, 0x4009, 'shlr2 r{n}'), (0xf0ff, 0x400a, 'lds r{n},mach'), (0xf0ff, 0x400b, 'jsr @r{n}'),
    (0xf0ff, 0x400e, 'ldc r{n},sr'), (0xf0ff, 0x4010, 'dt r{n}'), (0xf0ff, 0x4011, 'cmp/pz r{n}'),
    (0xf0ff, 0x4012, 'sts.l macl,@-r{n}'), (0xf0ff, 0x4013, 'stc.l gbr,@-r{n}'), (0xf0ff, 0x4015, 'cmp/pl r{n}'),
    (0xf0ff, 0x4016, 'lds.l @r{n}+,macl'), (0xf0ff, 0x4017, 'ldc.l @r{n}+,gbr'), (0xf0ff, 0x4018, 'shll8 r{n}'),
    (0xf0ff, 0x4019, 'shlr8 r{n}'), (0xf0ff, 0x401a, 'lds r{n},macl'), (0xf0ff, 0x401b, 'tas.b @r{n}'),
    (0xf0ff, 0x401e, 'ldc r{n},gbr'), (0xf0ff, 0x4020, 'shal r{n}'), (0xf0ff, 0x4021, 'shar r{n}'),
    (0xf0ff, 0x4022, 'sts.l pr,@-r{n}'), (0xf0ff, 0x4023, 'stc.l vbr,@-r{n}'), (0xf0ff, 0x4024, 'rotcl r{n}'),
    (0xf0ff, 0x4025, 'rotcr r{n}'), (0xf0ff, 0x4026, 'lds.l @r{n}+,pr'), (0xf0ff, 0x4027, 'ldc.l @r{n}+,vbr'),
    (0xf0ff, 0x4028, 'shll16 r{n}'), (0xf0ff, 0x4029, 'shlr16 r{n}'), (0xf0ff, 0x402a, 'lds r{n},pr'),
    (0xf0ff, 0x402b, 'jmp @r{n}'), (0xf0ff, 0x402e, 'ldc r{n},vbr'), (0xf00f, 0x400f, 'mac.w @r{m}+,@r{n}+'),
    (0xf000, 0x5000, 'mov.l @({d4l},r{m}),r{n}'),
    (0xf00f, 0x6000, 'mov.b @r{m},r{n}'), (0xf00f, 0x6001, 'mov.w @r{m},r{n}'), (0xf00f, 0x6002, 'mov.l @r{m},r{n}'),
    (0xf00f, 0x6003, 'mov r{m},r{n}'), (0xf00f, 0x6004, 'mov.b @r{m}+,r{n}'), (0xf00f, 0x6005, 'mov.w @r{m}+,r{n}'),
    (0xf00f, 0x6006, 'mov.l @r{m}+,r{n}'), (0xf00f, 0x6007, 'not r{m},r{n}'), (0xf00f, 0x6008, 'swap.b r{m},r{n}'),
    (0xf00f, 0x6009, 'swap.w r{m},r{n}'), (0xf00f, 0x600a, 'negc r{m},r{n}'), (0xf00f, 0x600b, 'neg r{m},r{n}'),
    (0xf00f, 0x600c, 'extu.b r{m},r{n}'), (0xf00f, 0x600d, 'extu.w r{m},r{n}'), (0xf00f, 0x600e, 'exts.b r{m},r{n}'),
    (0xf00f, 0x600f, 'exts.w r{m},r{n}'),
    (0xf000, 0x7000, 'add #{si},r{n}'),
    (0xff00, 0x8000, 'mov.b r0,@({d4b},r{m})'), (0xff00, 0x8100, 'mov.w r0,@({d4w},r{m})'),
    (0xff00, 0x8400, 'mov.b @({d4b},r{m}),r0'), (0xff00, 0x8500, 'mov.w @({d4w},r{m}),r0'),
    (0xff00, 0x8800, 'cmp/eq #{si},r0'), (0xff00, 0x8900, 'bt {b8}'), (0xff00, 0x8b00, 'bf {b8}'),
    (0xff00, 0x8d00, 'bt/s {b8}'), (0xff00, 0x8f00, 'bf/s {b8}'),
    (0xf000, 0x9000, 'mov.w @({pw}),r{n}'), (0xf000, 0xa000, 'bra {b12}'), (0xf000, 0xb000, 'bsr {b12}'),
    (0xff00, 0xc000, 'mov.b r0,@({ub},gbr)'), (0xff00, 0xc100, 'mov.w r0,@({uw},gbr)'), (0xff00, 0xc200, 'mov.l r0,@({ul},gbr)'),
    (0xff00, 0xc300, 'trapa #{ui}'), (0xff00, 0xc400, 'mov.b @({ub},gbr),r0'), (0xff00, 0xc500, 'mov.w @({uw},gbr),r0'),
    (0xff00, 0xc600, 'mov.l @({ul},gbr),r0'), (0xff00, 0xc700, 'mova @({pl}),r0'), (0xff00, 0xc800, 'tst #{ui},r0'),
    (0xff00, 0xc900, 'and #{ui},r0'), (0xff00, 0xca00, 'xor #{ui},r0'), (0xff00, 0xcb00, 'or #{ui},r0'),
    (0xff00, 0xcc00, 'tst.b #{ui},@(r0,gbr)'), (0xff00, 0xcd00, 'and.b #{ui},@(r0,gbr)'),
    (0xff00, 0xce00, 'xor.b #{ui},@(r0,gbr)'), (0xff00, 0xcf00, 'or.b #{ui},@(r0,gbr)'),
    (0xf000, 0xd000, 'mov.l @({pl}),r{n}'), (0xf000, 0xe000, 'mov #{si},r{n}'),
]


# SH-3 で増えた命令 (SH-2 では未定義の語なので、表の後ろに足しても SH-2 の解読は変わらない)
OPS_SH3 = [
    (0xffff, 0x0038, 'ldtlb'), (0xffff, 0x0048, 'clrs'), (0xffff, 0x0058, 'sets'),
    (0xf0ff, 0x0083, 'pref @r{n}'),
    (0xf0ff, 0x0032, 'stc ssr,r{n}'), (0xf0ff, 0x0042, 'stc spc,r{n}'), (0xf08f, 0x0082, 'stc r{b}_bank,r{n}'),
    (0xf0ff, 0x4033, 'stc.l ssr,@-r{n}'), (0xf0ff, 0x4043, 'stc.l spc,@-r{n}'), (0xf08f, 0x4083, 'stc.l r{b}_bank,@-r{n}'),
    (0xf0ff, 0x403e, 'ldc r{n},ssr'), (0xf0ff, 0x404e, 'ldc r{n},spc'), (0xf08f, 0x408e, 'ldc r{n},r{b}_bank'),
    (0xf0ff, 0x4037, 'ldc.l @r{n}+,ssr'), (0xf0ff, 0x4047, 'ldc.l @r{n}+,spc'), (0xf08f, 0x4087, 'ldc.l @r{n}+,r{b}_bank'),
    (0xf00f, 0x400c, 'shad r{m},r{n}'), (0xf00f, 0x400d, 'shld r{m},r{n}'),
]

# SH3-DSP の CPU 側の命令 (F で始まる DSP の命令は dsp_f() で読む)
_DSPREG = {6: 'dsr', 7: 'a0', 8: 'x0', 9: 'x1', 10: 'y0', 11: 'y1'}
OPS_DSP = [
    (0xf0ff, 0x0052, 'stc mod,r{n}'), (0xf0ff, 0x0062, 'stc rs,r{n}'), (0xf0ff, 0x0072, 'stc re,r{n}'),
    (0xf0ff, 0x4053, 'stc.l mod,@-r{n}'), (0xf0ff, 0x4063, 'stc.l rs,@-r{n}'), (0xf0ff, 0x4073, 'stc.l re,@-r{n}'),
    (0xf0ff, 0x405e, 'ldc r{n},mod'), (0xf0ff, 0x406e, 'ldc r{n},rs'), (0xf0ff, 0x407e, 'ldc r{n},re'),
    (0xf0ff, 0x4057, 'ldc.l @r{n}+,mod'), (0xf0ff, 0x4067, 'ldc.l @r{n}+,rs'), (0xf0ff, 0x4077, 'ldc.l @r{n}+,re'),
    (0xff00, 0x8c00, 'ldrs {b8}'), (0xff00, 0x8e00, 'ldre {b8}'),
    (0xff00, 0x8200, 'setrc #{ui}'), (0xf0ff, 0x4014, 'setrc r{n}'),
] + [(0xf0ff, 0x000a | k << 4, f'sts {r},r{{n}}') for k, r in _DSPREG.items()] \
  + [(0xf0ff, 0x4002 | k << 4, f'sts.l {r},@-r{{n}}') for k, r in _DSPREG.items()] \
  + [(0xf0ff, 0x400a | k << 4, f'lds r{{n}},{r}') for k, r in _DSPREG.items()] \
  + [(0xf0ff, 0x4006 | k << 4, f'lds.l @r{{n}}+,{r}') for k, r in _DSPREG.items()]

CPUS = {'sh2': OPS, 'sh3': OPS + OPS_SH3, 'sh3dsp': OPS + OPS_SH3 + OPS_DSP}

# movs の Ds (4 ビット) と As (2 ビット)
_DS = {5: 'a1', 7: 'a0', 8: 'x0', 9: 'x1', 10: 'y0', 11: 'y1', 12: 'm0', 13: 'a1g', 14: 'm1', 15: 'a0g'}
_AS = ('r4', 'r5', 'r2', 'r3')


def _xy(w):
    """movx / movy の組 (下位 10 ビット): Ax=bit9 (r4/r5)、Ay=bit8 (r6/r7)、Dx=bit7、Dy=bit6、
    X の向き=bit5、Y の向き=bit4、X の番地の形=bit3-2、Y の番地の形=bit1-0 (00 なし、01 @A、10 @A+、11 @A+Ix/Iy)"""
    ax, ay = ('r4', 'r5')[w >> 9 & 1], ('r6', 'r7')[w >> 8 & 1]
    out = []
    xm, ym = w >> 2 & 3, w & 3
    if xm:
        ea = ('', f'@{ax}', f'@{ax}+', f'@{ax}+r8')[xm]
        out.append(f'movx.w {("a0", "a1")[w >> 7 & 1]},{ea}' if w >> 5 & 1 else f'movx.w {ea},{("x0", "x1")[w >> 7 & 1]}')
    if ym:
        ea = ('', f'@{ay}', f'@{ay}+', f'@{ay}+r9')[ym]
        out.append(f'movy.w {("a0", "a1")[w >> 6 & 1]},{ea}' if w >> 4 & 1 else f'movy.w {ea},{("y0", "y1")[w >> 6 & 1]}')
    return out or ['nopx']


def dsp_f(img, addr, base):
    """F で始まる SH3-DSP の命令: (文字列, 長さ 2 か 4)"""
    w = struct.unpack('>H', img[addr - base:addr - base + 2])[0]
    if w & 0xfc00 == 0xf000:       # 16 ビットの movx / movy
        return ' ; '.join(_xy(w)), 2
    if w & 0xfc00 == 0xf400:       # 16 ビットの movs
        ds = _DS.get(w >> 4 & 15, f'd{w >> 4 & 15}')
        a = _AS[w >> 8 & 3]
        ea = (f'@-{a}', f'@{a}', f'@{a}+', f'@{a}+r8')[w >> 2 & 3]
        sz = '.l' if w & 2 else '.w'
        return (f'movs{sz} {ds},{ea}' if w & 1 else f'movs{sz} {ea},{ds}'), 2
    if w & 0xfc00 == 0xf800:       # 32 ビットの並列命令 (演算は 2 語目)
        if addr - base + 4 > len(img):
            return f'.word 0x{w:04x}', 2
        op = struct.unpack('>H', img[addr - base + 2:addr - base + 4])[0]
        xy = _xy(w)
        return ('ppi op=0x%04x' % op) + ('' if xy == ['nopx'] else ' ; ' + ' ; '.join(xy)), 4
    return f'.word 0x{w:04x}', 2


def decode(img, addr, base=None, cpu='sh2'):
    """one instruction at bus address addr: (text, literal address or None)"""
    text, lit, _ = decode_ex(img, addr, base, cpu)
    return text, lit


def decode_ex(img, addr, base=None, cpu='sh2'):
    """decode() と同じに、命令の長さ (2 か 4) も返す"""
    base = BASE if base is None else base
    w = struct.unpack('>H', img[addr - base:addr - base + 2])[0]
    if cpu == 'sh3dsp' and w >> 12 == 0xf:
        text, size = dsp_f(img, addr, base)
        return text, None, size
    for mask, val, text in CPUS[cpu]:
        if w & mask == val:
            break
    else:
        return f'.word 0x{w:04x}', None, 2
    n, m, i = (w >> 8) & 15, (w >> 4) & 15, w & 0xff
    si = i - 256 if i & 0x80 else i
    lit = None
    f = dict(n=n, m=m, b=m & 7, ui=f'0x{i:02x}', si=si, ub=i, uw=i * 2, ul=i * 4, d4l=(w & 15) * 4, d4b=w & 15,
             d4w=(w & 15) * 2)
    if '{b8}' in text:
        f['b8'] = f'0x{addr + 4 + 2 * si:06x}'
    if '{b12}' in text:
        d = w & 0xfff
        d = d - 0x1000 if d & 0x800 else d
        f['b12'] = f'0x{addr + 4 + 2 * d:06x}'
    if '{pw}' in text:
        lit = addr + 4 + 2 * i
        f['pw'] = f'0x{lit:06x}'
    if '{pl}' in text:
        lit = ((addr + 4) & ~3) + 4 * i
        f['pl'] = f'0x{lit:06x}'
    return text.format(**f), lit, 2


def listing(img, start, count, base=None, cpu='sh2'):
    base = BASE if base is None else base
    out = []
    a = start
    for _ in range(count):
        if a - base + 2 > len(img):
            break
        text, lit, size = decode_ex(img, a, base, cpu)
        note = ''
        if lit is not None and base <= lit < base + len(img) - 4:
            if text.startswith('mov.w'):
                v = struct.unpack('>h', img[lit - base:lit - base + 2])[0]
                note = f'   ; = 0x{v & 0xffff:04x} ({v})'
            elif text.startswith('mov.l'):
                v = struct.unpack('>I', img[lit - base:lit - base + 4])[0]
                note = f'   ; = 0x{v:08x}'
        w = img[a - base:a - base + size].hex()
        out.append(f'{a:06x}  {w}  {text}{note}' if size == 2 else f'{a:06x}  {w}  {text}')
        a += size
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('image')
    ap.add_argument('start')
    ap.add_argument('count', nargs='?', type=int, default=64)
    ap.add_argument('--base', default=hex(BASE), help='イメージの先頭が載る番地 (既定 0x200000)')
    ap.add_argument('--cpu', choices=sorted(CPUS), default='sh2')
    a = ap.parse_args()
    img = open(a.image, 'rb').read()
    print('\n'.join(listing(img, int(a.start, 16), a.count, int(a.base, 16), a.cpu)))


if __name__ == '__main__':
    main()
