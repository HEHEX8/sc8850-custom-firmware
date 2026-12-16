#!/usr/bin/env python3
"""USB のサブ MCU (M37640) が SH へ USB-MIDI のパケットの 2〜4 バイト目を渡す OBE 割り込みを短くする (2026-10-21、Build 0101。
実機は未試験。エミュのサブ MCU は命令を実行しない模型なので、ここの模擬 (simulate) でしか確かめていない)。

元の OBE 割り込み 0x0cdb (C で書かれている): A / X / Y と ゼロ・ページ $a0 $a1 $a4 $a5 を積み、ソフトウェア・スタックの X を読み、
  $4d (DBB1 の状態) の bit 0 (OBF、SH がまだ読んでいない) が立っていれば何もしない、
  $bd の bit 7 (事象のリングを送っている) なら事象を送る、
  そうでなければ MIDI の道 ($bc = 0: USB の FIFO からパケットを組み立てて 1 バイト目、1 / 2 / 3: 組み立て済みの $cd / $ce / $cf)
  → 全部戻して RTI。実機では 1 バイトの受け渡しの間が 13 µs (第 75 回)
速い道 (ベクター 0x74 を FAST へ): A だけを積み、OBF が立っていれば戻る、$bd の bit 7 か $bc が 1〜3 以外なら元の 0x0cdb へ
  (A を戻してから跳ぶ。元は CLT から始まるので同じ)、$bc = 1〜3 は元と同じ順 ($bc を進め、状態 = ($4d & 0x0b) + 0x50、データ) で書いて RTI。

    local/venv/bin/python tools/custom/sc8850_obefast.py      (元と速い道を模擬で照らし合わせる)
"""
ORG = 0x3000                 # サブ MCU の像の空き (0x108a-0x7fef は 0、usbmidi は 0x1100-)
VECTOR = 0x74                # OBE (割り込み 2) のベクター
ORIG = 0x0cdb
SUB_IMAGE = 0x250674         # プログラムのフラッシュの中のサブ MCU の像

# (ラベル, バイト列 or (命令, ラベル)) の並び。分岐は (op, 'label') / (op, zp, 'label') で相対を後で埋める
SRC = [
    ('fast', [0x12]),                    # CLT
    (None, [0x48]),                      # PHA
    (None, ('bb', 0x07, 0x4d, 'full')),  # BBS 0,$4d,full  (OBF: SH がまだ読んでいない)
    (None, ('bb', 0xe7, 0xbd, 'orig')),  # BBS 7,$bd,orig  (事象のリングを送っている)
    (None, [0xa5, 0xbc]),                # LDA $bc
    (None, [0xc9, 0x01]),                # CMP #1
    (None, ('br', 0xf0, 's1')),          # BEQ s1
    (None, [0xc9, 0x02]),                # CMP #2
    (None, ('br', 0xf0, 's2')),          # BEQ s2
    (None, [0xc9, 0x03]),                # CMP #3
    (None, ('br', 0xf0, 's3')),          # BEQ s3
    (None, ('br', 0x80, 'bc0x')),        # $bc = 0 ならパケットの 1 バイト目、それ以外 (> 3) は元へ
    ('s1', [0x3c, 0x02, 0xbc]),          # LDM #2,$bc
    (None, [0xa5, 0xcd]),                # LDA $cd
    (None, ('br', 0x80, 'out')),
    ('s2', [0x3c, 0x03, 0xbc]),          # LDM #3,$bc
    (None, [0xa5, 0xce]),                # LDA $ce
    (None, ('br', 0x80, 'out')),
    ('s3', [0x3c, 0x00, 0xbc]),          # LDM #0,$bc
    (None, [0xa5, 0xcf]),                # LDA $cf
    ('out', [0x48]),                     # PHA (データ)
    (None, [0xa5, 0x4d, 0x29, 0x0b, 0x18, 0x69, 0x50, 0x85, 0x4d]),   # LDA $4d ; AND #$0b ; CLC ; ADC #$50 ; STA $4d (状態が先)
    (None, [0x68, 0x85, 0x4c]),          # PLA ; STA $4c (データ: ここで SH へ)
    ('full', [0x68, 0x40]),              # PLA ; RTI
    ('orig', [0x68, 0x4c, ORIG & 0xff, ORIG >> 8]),   # PLA ; JMP $0cdb
    # ---- パケットの 1 バイト目 (元 0x0d54-0x0d8c と 0x0fe1 を一続きに。FIFO のレジスターを読む順と回数は元と同じ)
    ('bc0x', [0xc9, 0x00]),              # CMP #0
    (None, ('br', 0xd0, 'orig')),        # BNE orig ($bc > 3)
    (None, [0x98, 0x48]),                # TYA ; PHA (Y を積む)
    (None, [0x3c, 0x81, 0x58]),          # LDM #$81,$58   (EP1 を選ぶ)
    ('rd', [0xa5, 0x5a, 0x85, 0xa8]),    # LDA $5a ; STA $a8
    (None, ('bb', 0x17, 0xa8, 'none')),  # BBC 0,$a8,none (パケットがない)
    (None, [0xa5, 0x5d, 0x85, 0xa8]),    # LDA $5d ; STA $a8 (バイト数)
    ('lp', [0xa5, 0xa8]),                # LDA $a8
    (None, ('br', 0xf0, 'rd')),          # BEQ rd
    (None, [0xa5, 0x61, 0x85, 0xcb]),    # LDA $61 ; STA $cb (FIFO の 1 バイト)
    (None, ('br', 0xf0, 'zero')),        # BEQ zero
    (None, [0x3c, 0x00, 0xc9]),          # LDM #0,$c9 (0 でないバイト: 0 の数を戻す)
    (None, ('br', 0x80, 'store')),
    ('zero', [0xe6, 0xc9, 0xa9, 0x03, 0xc5, 0xc9]),   # INC $c9 ; LDA #3 ; CMP $c9
    (None, ('br', 0xb0, 'store')),       # BCS store (0 が 3 つまでは入れる)
    (None, [0x3c, 0x00, 0xca]),          # LDM #0,$ca (4 つ目からは組み立てをやり直す)
    (None, ('br', 0x80, 'next')),
    ('store', [0xa4, 0xca, 0xc0, 0x04]), # LDY $ca ; CPY #4
    (None, ('br', 0xb0, 'next')),        # BCS next (範囲外は入れない、元と同じ)
    (None, [0xa5, 0xcb, 0x99, 0xcc, 0x00]),   # LDA $cb ; STA $00cc,Y
    (None, [0xc0, 0x03]),                # CPY #3
    (None, ('br', 0xf0, 'done')),        # BEQ done (4 バイトそろった)
    (None, [0xc8, 0x84, 0xca]),          # INY ; STY $ca
    ('next', [0xc6, 0xa8]),              # DEC $a8
    (None, ('br', 0x80, 'lp')),
    ('done', [0x3c, 0x00, 0xca, 0x0f, 0xbd, 0x3c, 0x01, 0xbc]),   # LDM #0,$ca ; SEB 0,$bd ; LDM #1,$bc
    (None, [0xa5, 0x4d, 0x29, 0x0b, 0x18, 0x69, 0x54, 0x85, 0x4d]),   # 状態 = ($4d & 0x0b) + 0x54 (パケットの頭)
    (None, [0xa5, 0xcc, 0x85, 0x4c]),    # LDA $cc ; STA $4c
    (None, [0x68, 0xa8, 0x68, 0x40]),    # PLA ; TAY ; PLA ; RTI
    ('none', [0x1f, 0xbd]),              # CLB 0,$bd (送るものがない)
    (None, [0x68, 0xa8, 0x68, 0x40]),    # PLA ; TAY ; PLA ; RTI
]


def assemble(org=ORG):
    labels, at = {}, org
    for lab, ins in SRC:
        if lab:
            labels[lab] = at
        at += len(ins) if isinstance(ins, list) else (3 if ins[0] == 'bb' else 2)
    out, at = bytearray(), org
    for lab, ins in SRC:
        if isinstance(ins, list):
            out += bytes(ins)
            at += len(ins)
            continue
        if ins[0] == 'bb':
            rel = labels[ins[3]] - (at + 3)
            assert -128 <= rel < 128
            out += bytes([ins[1], ins[2], rel & 0xff])
            at += 3
        else:
            rel = labels[ins[2]] - (at + 2)
            assert -128 <= rel < 128
            out += bytes([ins[1], rel & 0xff])
            at += 2
    return bytes(out), labels


def image_patches(img):
    """[(プログラムの像の中の位置 (0x200000 を引いたもの), バイト列)]"""
    code, labels = assemble()
    base = SUB_IMAGE - 0x200000
    sub = img[base:base + 0x8000]
    assert sub[VECTOR] | sub[VECTOR + 1] << 8 == ORIG, 'OBE のベクターが 0x0cdb でない'
    assert all(b == 0 for b in sub[ORG:ORG + len(code)]), 'ORG が空いていない'
    return [(base + ORG, code), (base + VECTOR, labels['fast'].to_bytes(2, 'little'))]


# ---- 確かめ: この処理で通る命令だけの M740 の模擬 -------------------------------------------------
class M740:
    def __init__(self, mem):
        self.m = bytearray(mem)
        self.a = self.x = self.y = 0
        self.s = 0xff
        self.n = self.z = self.c = self.t = 0
        self.writes = []                         # (番地, 値): $4c / $4d / $bc への書き込みの順
        self.reads = []                          # (番地, 値): FIFO のレジスターを読んだ順

    def push(self, v):
        self.m[0x100 + self.s] = v & 0xff
        self.s = (self.s - 1) & 0xff

    def pop(self):
        self.s = (self.s + 1) & 0xff
        return self.m[0x100 + self.s]

    def nz(self, v):
        self.n, self.z = (v >> 7) & 1, int(v & 0xff == 0)
        return v & 0xff

    fifo = None                                  # (状態の並び, バイト数の並び, データの並び): $5a / $5d / $61 を読むたびに次を返す

    def rdz(self, a):
        if self.fifo is not None and a in (0x5a, 0x5d, 0x61):
            q = self.fifo[{0x5a: 0, 0x5d: 1, 0x61: 2}[a]]
            v = q.pop(0) if q else 0
            self.reads.append((a, v))
            return v
        return self.m[a]

    def wr(self, a, v):
        self.m[a] = v & 0xff
        if a in (0x4c, 0x4d, 0xbc):
            self.writes.append((a, v & 0xff))

    def run(self, pc, steps=500):
        m = self.m
        rd16 = lambda a: m[a] | m[a + 1] << 8
        rel = lambda v: v - 256 if v & 0x80 else v
        for _ in range(steps):
            op = m[pc]
            b1, b2 = m[pc + 1], m[pc + 2]
            if op == 0x12: self.t = 0; pc += 1
            elif op == 0x48: self.push(self.a); pc += 1
            elif op == 0x68: self.a = self.nz(self.pop()); pc += 1
            elif op == 0x8a: self.a = self.nz(self.x); pc += 1
            elif op == 0x98: self.a = self.nz(self.y); pc += 1
            elif op == 0xaa: self.x = self.nz(self.a); pc += 1
            elif op == 0xa8: self.y = self.nz(self.a); pc += 1
            elif op == 0xa5: self.a = self.nz(self.rdz(b1)); pc += 2
            elif op == 0xa9: self.a = self.nz(b1); pc += 2
            elif op == 0x84: self.wr(b1, self.y); pc += 2
            elif op == 0x99: self.wr((b1 | b2 << 8) + self.y, self.a); pc += 3
            elif op == 0xc8: self.y = self.nz(self.y + 1); pc += 1
            elif op == 0xc6: self.wr(b1, self.nz(m[b1] - 1)); pc += 2
            elif op == 0xe6: self.wr(b1, self.nz(m[b1] + 1)); pc += 2
            elif op == 0xc5:
                v = self.a - m[b1]; self.c = int(v >= 0); self.nz(v); pc += 2
            elif op == 0xc0:
                v = self.y - b1; self.c = int(v >= 0); self.nz(v); pc += 2
            elif op == 0xb0: pc += 2 + (rel(b1) if self.c else 0)
            elif op == 0x20:
                r = pc + 2; self.push(r >> 8); self.push(r); pc = b1 | b2 << 8
            elif op == 0x60:
                lo = self.pop(); hi = self.pop(); pc = (lo | hi << 8) + 1
            elif op & 0x1f in (0x0f, 0x1f):                     # SEB / CLB n,zp
                bit = 1 << (op >> 5)
                self.wr(b1, m[b1] | bit if op & 0x10 == 0 else m[b1] & ~bit); pc += 2
            elif op == 0xa4: self.y = self.nz(self.rdz(b1)); pc += 2
            elif op == 0xad: self.a = self.nz(m[b1 | b2 << 8]); pc += 3
            elif op == 0xae: self.x = self.nz(m[b1 | b2 << 8]); pc += 3
            elif op == 0x85: self.wr(b1, self.a); pc += 2
            elif op == 0x3c: self.wr(b2, b1); pc += 3          # LDM #imm,zp
            elif op == 0x29: self.a = self.nz(self.a & b1); pc += 2
            elif op == 0x18: self.c = 0; pc += 1
            elif op == 0x69:
                v = self.a + b1 + self.c; self.c = int(v > 0xff); self.a = self.nz(v); pc += 2
            elif op == 0xc9:
                v = self.a - b1; self.c = int(v >= 0); self.nz(v); pc += 2
            elif op == 0xcd:
                v = self.a - m[b1 | b2 << 8]; self.c = int(v >= 0); self.nz(v); pc += 3
            elif op in (0xf0, 0xd0, 0x10, 0x30, 0x80):
                take = {0xf0: self.z, 0xd0: not self.z, 0x10: not self.n, 0x30: self.n, 0x80: 1}[op]
                pc += 2 + (rel(b1) if take else 0)
            elif op & 0x1f in (0x07, 0x17):                     # BBS / BBC n,zp,rel
                bit = (m[b1] >> (op >> 5)) & 1
                take = bit if op & 0x10 == 0 else not bit
                pc += 3 + (rel(b2) if take else 0)
            elif op == 0x4c: pc = b1 | b2 << 8
            elif op == 0x40: return 'RTI'
            else:
                return f'未対応の命令 {op:02x} @ {pc:04x}'
        return '長すぎる'


def check(img_sub):
    """元の 0x0cdb と速い道を、いろいろな状態から走らせて、$4c / $4d / $bc の書き込みと A / X / Y / スタックが同じか"""
    code, labels = assemble()
    import itertools
    bad = 0
    n = 0
    for st4d, bd, bc, cd, ce, cf in itertools.product((0x00, 0x01, 0x08, 0x5b, 0x5a), (0x00, 0x80), (0, 1, 2, 3, 5),
                                                       (0x12,), (0x3c,), (0x7f,)):
        if bd & 0x80 or bc in (0, 5):
            continue                             # 速い道は元へ回すだけ (下で別に確かめる)
        res = []
        for entry in (ORIG, labels['fast']):
            mem = bytearray(img_sub) + bytes(0x10000 - len(img_sub))
            mem[ORG:ORG + len(code)] = code
            mem[0x4d], mem[0xbd], mem[0xbc], mem[0xcd], mem[0xce], mem[0xcf] = st4d, bd, bc, cd, ce, cf
            mem[0x0563] = 0xe0
            cpu = M740(mem)
            cpu.a, cpu.x, cpu.y = 0x11, 0x22, 0x33
            r = cpu.run(entry)
            res.append((r, cpu.writes, cpu.a, cpu.x, cpu.y, cpu.s, bytes(cpu.m[0x4c:0x4e]), cpu.m[0xbc]))
        n += 1
        same = res[0][0] == res[1][0] == 'RTI' and res[0][2:] == res[1][2:] and \
            [w for w in res[0][1] if w[0] != 0x4d or True] == res[1][1]
        if not same:
            bad += 1
            print('違う', hex(st4d), hex(bd), bc, res)
    # 元へ回す場合: 速い道は A を戻して 0x0cdb へ跳ぶだけ (スタックと A / X / Y が入口と同じ)
    for st4d, bd, bc in ((0x00, 0x80, 1), (0x00, 0x80, 0), (0x00, 0x00, 5), (0x00, 0x00, 0xff)):
        mem = bytearray(img_sub) + bytes(0x10000 - len(img_sub))
        mem[ORG:ORG + len(code)] = code
        mem[0x4d], mem[0xbd], mem[0xbc] = st4d, bd, bc
        cpu = M740(mem)
        cpu.a, cpu.x, cpu.y = 0x11, 0x22, 0x33
        pc = labels['fast']
        for _ in range(40):
            if pc == ORIG:
                break
            r = cpu.run(pc, steps=1)
            pc_next = None
            break
        # 1 命令ずつ走らせて 0x0cdb に着くかを見る
        cpu = M740(mem)
        cpu.a, cpu.x, cpu.y = 0x11, 0x22, 0x33
        pc, ok = labels['fast'], False
        for _ in range(40):
            if pc == ORIG:
                ok = (cpu.a, cpu.x, cpu.y, cpu.s) == (0x11, 0x22, 0x33, 0xff) and not cpu.writes
                break
            op = cpu.m[pc]
            size = {0x12: 1, 0x48: 1, 0x68: 1, 0xa5: 2, 0xc9: 2, 0xf0: 2, 0x80: 2, 0x4c: 3}.get(op, 3)
            save = cpu.m[pc:pc + 3]
            r = cpu.run(pc, steps=1)
            # run は 1 命令で止まらないので、次の pc を手で求める
            pc = _next_pc(cpu, pc, save)
        n += 1
        if not ok:
            bad += 1
            print('元へ回らない', hex(st4d), hex(bd), bc)
    # パケットの 1 バイト目 ($bc = 0): FIFO の読み出しの順、ゼロ・ページ、A / X / Y が元と同じか
    import random
    rnd = random.Random(1)
    for k in range(4000):
        st5a = [rnd.choice((0, 1, 1, 1)) for _ in range(3)]
        cnt = [rnd.choice((0, 1, 3, 4, 4, 4, 5, 8)) for _ in range(3)]
        data = [rnd.choice((0, 0, 0x09, 0x90, 0x3c, 0x7f, 0x19)) for _ in range(24)]
        zp = {0x4d: rnd.choice((0x00, 0x08, 0x5a, 0x0b)), 0xbd: rnd.choice((0x00, 0x01, 0x40)), 0xbc: 0,
              0xc9: rnd.randrange(6), 0xca: rnd.randrange(6), 0xa8: 0x55, 0xcb: 0x66,
              0xcc: 1, 0xcd: 2, 0xce: 3, 0xcf: 4}
        res = []
        for entry in (ORIG, labels['fast']):
            mem = bytearray(img_sub) + bytes(0x10000 - len(img_sub))
            mem[ORG:ORG + len(code)] = code
            for a_, v_ in zp.items():
                mem[a_] = v_
            mem[0x0563] = 0xe0
            cpu = M740(mem)
            cpu.fifo = (list(st5a), list(cnt), list(data))
            cpu.a, cpu.x, cpu.y = 0x11, 0x22, 0x33
            r = cpu.run(entry, steps=3000)
            res.append((r, cpu.reads, bytes(cpu.m[0x40:0x100]), cpu.a, cpu.x, cpu.y, cpu.s,
                        [w for w in cpu.writes if w[0] != 0xbc] , cpu.m[0xbc]))
        n += 1
        if not (res[0][0] == res[1][0] == 'RTI' and res[0][1:] == res[1][1:]):
            bad += 1
            if bad < 4:
                print('違う (1 バイト目)', st5a, cnt, data[:8], zp, res[0][0], res[1][0], res[0][1] == res[1][1],
                      res[0][2] == res[1][2], res[0][3:7], res[1][3:7])
    return n, bad


def _next_pc(cpu, pc, ins):
    op = ins[0]
    rel = lambda v: v - 256 if v & 0x80 else v
    if op in (0x12, 0x48, 0x68):
        return pc + 1
    if op in (0xa5, 0xc9):
        return pc + 2
    if op in (0xf0, 0xd0, 0x80):
        take = {0xf0: cpu.z, 0xd0: not cpu.z, 0x80: 1}[op]
        return pc + 2 + (rel(ins[1]) if take else 0)
    if op & 0x1f == 0x07:
        bit = (cpu.m[ins[1]] >> (op >> 5)) & 1
        return pc + 3 + (rel(ins[2]) if bit else 0)
    if op == 0x4c:
        return ins[1] | ins[2] << 8
    if op == 0x3c:
        return pc + 3
    raise ValueError(hex(op))


if __name__ == '__main__':
    import os
    import sys
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
    import toolpath  # noqa: F401
    import paths
    img = open(sys.argv[1] if len(sys.argv) > 1 else os.path.join(paths.ROMS, 'sc8850_program.bin'), 'rb').read()
    sub = img[SUB_IMAGE - 0x200000:SUB_IMAGE - 0x200000 + 0x8000]
    code, labels = assemble()
    print(len(code), 'B', {k: hex(v) for k, v in labels.items()})
    print('照らし合わせ: %d 通り、違い %d' % check(sub))
