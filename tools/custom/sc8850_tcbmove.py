#!/usr/bin/env python3
"""RTOS の管理区画を並べ替えて内蔵 RAM を空け、SERV の枠のループを内蔵 RAM に置く (2026-12-19、Build 0172、開発版)。

ユーザー: 「RTOS の管理区画の並べ替えもやってみて」。調べ: local/analysis/other_tasks/README.md の「内蔵 RAM の取り合いを洗い直す」。

内蔵 RAM 0xfffff088-0xfffff374 には 11 個のタスクの TCB (1 つ 0x44 B) がタスクの順に並ぶ。分かったこと:
- 起動時の準備 (フラッシュ 0x220908) はタスクの表 0x201008 の 3 列目の番地に TCB を作る (番号から計算しない)
- 優先度の比べ (内蔵 ROM 0x298e など) は TCB の +16 にある待ち行列の番地 (0xfffff018-) で行い、TCB の番地では比べない
- 内蔵 ROM が持つ TCB の番地は USB0 (0xfffff088、0x2e4c) だけ。ほかはフラッシュの定数 (mov.l @(disp,PC)) とタスクの表
そこで、スタックが DRAM にあって切り替えの少ない 6 つ (PLAY / DISP / MAIN / POLL / EFCT / idle) の TCB を DRAM
(前の ASGN のスタックの跡 0x107f210-、起動時に 0 で埋められるだけで使われていない) へ出し、SERV の TCB を PLAY の跡 0xfffff110 へ移す。
内蔵 RAM に残るのは USB0 088 / ASGN 0cc / SERV 110 / SCRX 154 / PRON 198 で、0xfffff1dc-0xfffff374 (408 B) が空く。
そこに servtight の枠のループ slot2 (400 B) を内蔵 RAM の番地で組み直して置く。
写すのは起動の後: 起動の初期化はタスクが始まるまで 0xfffff374 の直下をスタックに使う (0170 では idle の TCB に重なっていた) ので、
起動中に写すと潰れる。1 巡の枠が呼ぶ定数 0x21f740 をフラッシュの入口 ENTRY へ向け、入口は初めの 1 回だけ (印 FLAG、DRAM、起動時に 0)
枠のループを内蔵 RAM へ写してから跳ぶ。2 回目からは印を見て跳ぶだけ (フラッシュの 7 命令、1 巡に 1 回)。
    外すとき: MODS_NO_TCBMOVE=1
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
import sh2asm as SA  # noqa: E402
import sc8850_servram as SR  # noqa: E402
import sc8850_servtight as ST  # noqa: E402

BASE = 0x200000
TASK_TABLE = 0x201008
NAMES = ['USB0', 'ASGN', 'PLAY', 'SCRX', 'PRON', 'DISP', 'MAIN', 'POLL', 'EFCT', 'SERV', 'idle']
OLD = {i: 0xfffff088 + 0x44 * i for i in range(11)}
DRAM_TCB = 0x107f210                    # 6 つ (前の ASGN のスタックの跡、0x107f200 は番兵)
DRAM_TCB2 = 0x107f600                   # 4 つ (SCRX のスタック 0x107f400-0x107f600 の上。起動時の 0 埋めのほかは誰も使わない、2026-12-19 に 2 曲で確かめた)
STAGE2 = not os.environ.get('TCBMOVE_STAGE1')   # 2 段目 (Build 0173): USB0 のほかの TCB をすべて DRAM へ、主ループの熱い所も内蔵 RAM へ
NEW = {}
for k, i in enumerate((2, 5, 6, 7, 8, 10)):
    NEW[i] = DRAM_TCB + 0x44 * k
if STAGE2:
    for k, i in enumerate((1, 3, 4, 9)):
        NEW[i] = DRAM_TCB2 + 0x44 * k
    FREE_LO = 0xfffff0cc
else:
    NEW[9] = 0xfffff110
    FREE_LO = 0xfffff1dc
LITS_EXPECT = {1: None, 2: 2, 3: None, 4: None, 5: 0, 6: 11, 7: 0, 8: 2, 9: 1, 10: 0}   # 0170 で数えた定数の数 (None は数を確かめない)
FREE_HI = 0xfffff374
ENTRY, BLOB = 0x2d5c00, 0x2d5c40        # 空きフラッシュ (blitfast 0x2d5a00-0x2d5c00 の後ろ、notefix 0x2d6000 の前)
FLAG = 0x107f20c                        # 写したかの印 (DRAM、前の ASGN のスタックの跡。0x107f200 は番兵)
LIMIT = 0x2d6000


def tcb_literals(img):
    """[(定数の番地, TCB の番号)]: mov.l @(disp,PC) で読まれ、値が動かす TCB の頭と同じもの"""
    want = {OLD[i]: i for i in NEW}
    hits = set()
    for o in range(0, len(img) - 1, 2):
        w = int.from_bytes(img[o:o + 2], 'big')
        if w >> 12 == 0xd:
            la = ((BASE + o + 4) & ~3) + (w & 0xff) * 4
            if BASE <= la < BASE + len(img) - 3:
                v = int.from_bytes(img[la - BASE:la - BASE + 4], 'big')
                if v in want:
                    hits.add((la, want[v]))
    return sorted(hits)


def entry():
    """1 巡の枠から呼ばれる入口。r0-r3 だけを使い、pr はそのまま (jmp で内蔵 RAM の枠のループへ)。"""
    return SA.assemble(ENTRY, f"""
tr:     mov.l   #0x{FLAG:x},r1
        mov.l   @r1,r0
        tst     r0,r0
        bf      go
        mov     #1,r0
        mov.l   r0,@r1              ; 先に印 (写す途中で切り替わっても、枠のループを呼ぶのは SERV だけ)
        mov.l   #0x{BLOB:x},r1
        mov.l   #0x{FREE_LO:x},r2
        mov.w   #{(FREE_HI - FREE_LO) // 4},r3
cp:     mov.l   @r1+,r0
        mov.l   r0,@r2
        dt      r3
        bf/s    cp
        add     #4,r2
go:     mov.l   #0x{FREE_LO:x},r0
        jmp     @r0
        nop
        .pool
""")[0]


def apply(out, img):
    """out (sc8850_mods の書き込みの一覧) に足す・書き換える。img は純正の像。ほかの改造をすべて当てた後に呼ぶ。"""
    tmp = bytearray(img)
    for a, d in out:
        tmp[a - BASE:a - BASE + len(d)] = d
    rd = lambda a: int.from_bytes(tmp[a - BASE:a - BASE + 4], 'big')
    for i in range(11):
        assert rd(TASK_TABLE + 20 * i + 8) == OLD[i], (NAMES[i], hex(rd(TASK_TABLE + 20 * i + 8)))

    def put(addr, data):
        k = [j for j, (a2, d2) in enumerate(out) if a2 < addr + len(data) and addr < a2 + len(d2)]
        if not k:
            out.append((addr, data))
            return
        assert len(k) == 1, hex(addr)
        a2, d2 = out[k[0]]
        assert a2 <= addr and addr + len(data) <= a2 + len(d2), hex(addr)
        out[k[0]] = (a2, d2[:addr - a2] + data + d2[addr - a2 + len(data):])

    only = os.environ.get('TCBMOVE_ONLY')        # 切り分け用: 動かす TCB の番号を , で (例 9 または 2,5)
    new_map = {i: v for i, v in NEW.items() if not only or str(i) in only.split(',')}
    lits = [(la, i) for la, i in tcb_literals(bytes(tmp)) if i in new_map]
    for i, n in LITS_EXPECT.items():
        if i not in new_map or n is None:
            continue
        got = [la for la, j in lits if j == i]
        assert len(got) == n, (NAMES[i], [hex(x) for x in got])
    for i, new in new_map.items():
        put(TASK_TABLE + 20 * i + 8, new.to_bytes(4, 'big'))
    for la, i in lits:
        put(la, new_map[i].to_bytes(4, 'big'))
    if os.environ.get('TCBMOVE_NOSLOT'):         # 切り分け用: 枠のループは置かない
        return dict(lits=len(lits))
    if STAGE2:
        return stage2(out, tmp, put)
    # 枠のループを内蔵 RAM の番地で組み、起動時に写す
    tmp[ST.SLOT2_CALLER - BASE:ST.SLOT2_CALLER - BASE + 4] = ST.SLOT2_FN.to_bytes(4, 'big')   # (build_slot2 は元の呼び先を確かめる)
    code2, lab2 = ST.build_slot2(bytes(tmp), org=FREE_LO)
    assert len(code2) <= FREE_HI - FREE_LO, len(code2)
    blob = code2 + bytes(FREE_HI - FREE_LO - len(code2))
    ent = entry()
    assert ENTRY + len(ent) <= BLOB and BLOB + len(blob) <= LIMIT
    assert all(b == 0xff for b in tmp[ENTRY - BASE:LIMIT - BASE])
    out.append((ENTRY, ent))
    out.append((BLOB, blob))
    put(ST.SLOT2_CALLER, ENTRY.to_bytes(4, 'big'))
    return dict(lits=len(lits), slot2=FREE_LO, size=len(code2))


import re  # noqa: E402

BRANCH = re.compile(r'^\s*(?:[A-Za-z_]\w*:)?\s*(bra|bsr|bt|bf|bt/s|bf/s)\s+([A-Za-z_]\w*)\s*(;.*)?$')
LABEL = re.compile(r'^([A-Za-z_]\w*):')


def hot(src, start, end, org, flash):
    """src の start: から end: の手前までを org で組む。中から外のラベルへの跳びは、同じ名前の跳び口
    (mov.l #フラッシュの番地,r0 ; jmp @r0 ; nop: r0 を壊す。跳び先で r0 が要らないことは確かめてある) へ向ける。"""
    lines = src.splitlines()
    i = next(k for k, l in enumerate(lines) if l.startswith(start + ':'))
    j = next(k for k, l in enumerate(lines) if l.startswith(end + ':'))
    body = lines[i:j]
    defined = {m.group(1) for m in (LABEL.match(l) for l in body) if m}
    ext = sorted({m.group(2) for m in (BRANCH.match(l) for l in body) if m} - defined)
    stubs = []
    for L in ext:
        stubs += [f'{L}:  mov.l   #0x{flash[L]:x},r0', '        jmp     @r0', '        nop']
    return SA.assemble(org, '\n'.join(body + stubs + ['        .pool', '']))


def jump_at(addr, target):
    """フラッシュの addr に mov.l @(lit),r0 ; jmp @r0 ; nop (; nop) ; .long target を書くバイト"""
    if addr % 4 == 0:
        return bytes.fromhex('d001402b00090009') + target.to_bytes(4, 'big')
    return bytes.fromhex('d001402b0009') + target.to_bytes(4, 'big')


def stage2(out, tmp, put):
    """0xfffff0cc-0xfffff374 (680 B) に、枠のループの spair〜seven とボイスのループの vgmain〜vnext を置く。
    フラッシュの servtight の写し (0x2d1400 / 0x2d1c00) はそのまま動かし、spair と vgmain の頭を内蔵 RAM への跳びに替える。
    写すのは 1 巡の枠の初めの 1 回 (入口 ENTRY、0172 と同じ)。入口のあとはフラッシュの枠のループ 0x2d1c00 へ跳ぶ。"""
    vsrc = ST.voice_source(bytes(tmp))
    vcode, vlab = SA.assemble(ST.ORG, vsrc)
    assert bytes(tmp[ST.ORG - BASE:ST.ORG - BASE + len(vcode)]) == vcode, 'servtight の本体がフラッシュの形と違う'
    t2 = bytearray(tmp)
    t2[ST.SLOT2_CALLER - BASE:ST.SLOT2_CALLER - BASE + 4] = ST.SLOT2_FN.to_bytes(4, 'big')
    ssrc = ST.slot2_source(bytes(t2))
    scode, slab = SA.assemble(ST.SLOT2_ORG, ssrc)
    assert bytes(tmp[ST.SLOT2_ORG - BASE:ST.SLOT2_ORG - BASE + len(scode)]) == scode, '枠のループがフラッシュの形と違う'
    a = FREE_LO
    c1, l1 = hot(ssrc, 'spair', 'sdone', a, slab)
    a2 = a + ((len(c1) + 3) & ~3)
    c2, l2 = hot(vsrc, 'vgmain', 'vend', a2, vlab)
    end = a2 + len(c2)
    assert end <= FREE_HI, (hex(end), len(c1), len(c2))
    blob = c1 + bytes(a2 - a - len(c1)) + c2
    blob += bytes((-len(blob)) % 4)
    ent = SA.assemble(ENTRY, f"""
tr:     mov.l   #0x{FLAG:x},r1
        mov.l   @r1,r0
        tst     r0,r0
        bf      go
        mov     #1,r0
        mov.l   r0,@r1
        mov.l   #0x{BLOB:x},r1
        mov.l   #0x{FREE_LO:x},r2
        mov.w   #{len(blob) // 4},r3
cp:     mov.l   @r1+,r0
        mov.l   r0,@r2
        dt      r3
        bf/s    cp
        add     #4,r2
go:     mov.l   #0x{ST.SLOT2_ORG:x},r0
        jmp     @r0
        nop
        .pool
""")[0]
    assert ENTRY + len(ent) <= BLOB and BLOB + len(blob) <= LIMIT
    assert all(b == 0xff for b in tmp[ENTRY - BASE:LIMIT - BASE])
    out.append((ENTRY, ent))
    out.append((BLOB, blob))
    put(ST.SLOT2_CALLER, ENTRY.to_bytes(4, 'big'))
    # フラッシュの頭を内蔵 RAM へ (上書きする 10 / 12 B の中へ外から跳んでくる所がないこと)
    for lab, src_labels, ram in (('spair', slab, l1['spair']), ('vgmain', vlab, l2['vgmain'])):
        fa = src_labels[lab]
        j = jump_at(fa, ram)
        inside = [k for k, v in src_labels.items() if fa < v < fa + len(j)]
        assert set(inside) <= {'spl'}, inside        # spl は spair〜seven の中からしか跳んでこない (内蔵 RAM に移る)
        put(fa, j)
    return dict(slot=len(c1), voice=len(c2), end=end)
