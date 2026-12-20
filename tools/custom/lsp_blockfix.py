#!/usr/bin/env python3
"""挿入 EFX の入力の DC ブロッカー (DC blocker) を元から直す (バグ候補 #14、LSP 側)。

SC-8850 の EFX のプログラムのほとんど (65 本、約 110 か所) に、同じ漏れのある DC ブロッカーがある:

    k-5  A = R[s]                      状態 s
    k-4  R75 <- x;  A += R75 * 0.9922  y = s + 0.998 x (k-3 の細かい項と合わせて)
    k-3  A += (R75 * u) >> 15          (imm50 の微調整)
    k-2  -                             (空きの語)
    k-1  A = R[s]
    k    R[t] <- y;  A += R[t] * -1/128   floor(-y/128)
    k+1  A += (R[t] * 0x80) >> 15        floor(y/256)      -> s + L(y), L = floor(-y/128) + floor(y/256)
    k+4  R[s-1] <- A                   新しい状態 (3 命令前を読む、つまり k+1 の後の値)

LSP の右シフトは負の無限大の向きに丸める: y > 0 なら L <= -1 で s は 0 に戻る。y が -256..-129 なら 2 つの
項が打ち消し合って s が止まり、-128..-1 なら L = -1 で s がその帯へ下がっていく。なので、入力がなくても
ブロッカーの出力 y に小さな負の DC が残り、エフェクトの後段 (無音で利得が最大のコンプレッサー、
ディストーション) がそれを -42 dBFS まで持ち上げることがある。

直しは負の側を正の側の鏡写しにする: y < 0 のとき L + 2 (= -L(-y)。ただし 128 のちょうど倍数では
LSP の 1 単位だけ多い)。足す命令は、プログラムの空いた尾のブロックに置き、空きの語 k-2 からの跳びで入る
(k-1 は跳びの遅延スロット / delay slot で走るので、どの命令も前と同じアキュムレーターの履歴を見る):

    X0  orig k              X1  orig k+1             X2  A = R[t] * 1.0        X3  -
    X4  R[s-1] <- A (s+L)   X5  jmp.nonneg A (y) -> X8                         X6  A = R[s-1] * 1.0
    X7  A += 2              X8  jmp -> k+2            X9  - (遅延スロット)

元の k+4 の格納は、直した値を読む (3 命令前は X9)。空いた尾は、0x170 の枠組み (framework) への跳びで
始まるので、ブロックは呼ばれたときだけ走る。

    local/venv/bin/python tools/custom/lsp_blockfix.py check        # 全プログラム: 直す所、無入力と雑音の試験 (lsp_sim)

2026-10-04 (Build 0017 以降): patch3() が patch() に代わる。Build 0005 / 0016 を実機で試して分かったこと:
  - LSP は跳びの語の後に遅延スロットが 2 つある (確かめ: その模型で鳴らした Build 0005 のデモ 01 が実機の録音と
    一致する。どちらも 57 Hz の線が -34.7 dB)。上の k-2 からの入口は、k を遅延スロットで走らせ、ブロックの中でも
    もう一度走らせていた (floor(-y/128) が 2 回);
  - ERAM の番地はどれも、転送の前に実際に走った 13 命令のビット 16〜18 から作られるので、ブロックを差し込むと
    ずれる。fit_windows() は、ブロック自身の語に、それが押しのけた純正の語のビットを与える;
  - 純正のプログラムが使う符号化だけを使う: jmp = 0xc86f.. / 0xc86e..、"A = 2" = 0x200102、"A += R[x] * 1.0" = 0x00xx20。
block3: 状態の格納の後の空きの語から入り (または格納をやり直し)、y (または正の写し) と状態のセルを読み、
y < 0 なら 2 を足す。遅延スロットが 1 つでも 2 つでも同じ。作業用のリングのセルがあれば A を退避 / 復帰する。
block4: k-2 から入る (遅延スロット 2 つ)。block3 が届かない型 A のブロッカー用。
2026-10-08 (第 85 回、実機の LSP の読み戻し): 純正の条件つきの跳びは遅延スロットが 1 つで、跳びの語そのものが A を書く
(A = src * 跳び先のバイト、置き換え)。ここのブロックは遅延スロット 2 つ・A は変わらない、という模型で作った。残したもの
(LSP_KEEP) は実機で確かめてあり、新しいエミュの決まりでも同じ結果になる。新しい直しの決まり: 格納が跳びより前の A を
読まないようにする (hand60 は跳びの後で A を計算し直す)。inplace3: 尾が満杯のプログラムのために、プログラムの
空きの語に直しを置く。
"""
import json
import os
import random
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
from lsp_sim import Lsp, decode, S_RD0, S_WLATCH  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
LSPDIR = os.path.join(ROOT, 'local', 'rom', 'unpacked', 'lsp')
BASE, LAST = 0x0a, 0x16f           # プログラムの語はスロット 0x0a から読み込まれる。枠組みは 0x170 から
FRAMEWORK = 0x170


def protected(n):
    """ファームがパラメーターの値で書き換えるプログラムのスロット (local/analysis/lsp_params.json、プログラム n を使う
    EFX の種類から): ROM の語が 0 でも、跳びにも直しにも使わない。"""
    idx = json.load(open(os.path.join(LSPDIR, 'index.json')))['programs']
    types = [u['type'] for p in idx if p['program'] == n for u in p['usedBy']]
    P = json.load(open(os.path.join(ROOT, 'local', 'analysis', 'lsp_params.json')))
    out = set()
    for t in types:
        for v in P.get(t, {}).get('params', {}).values():
            out |= {int(x, 16) for x in v['slots']}
            out |= {int(x, 16) for x in v.get('eramTaps', {})}
    return out


def eram_windows(words):
    """ERAM の転送の制御の窓 (読みまでの 12 命令、書きまでの 8 命令) の中にあるプログラムのスロット。
    LSP は ERAM の番地を実際に走った命令の制御ビットから作るので、窓の中の跳びや変えた語は、実機で番地を
    壊す (Build 0005: Lo-Fi 1 が飽和した 2823 Hz の音に張り付いた)。lsp_sim とエミュは窓をスロットから静的に取るので、
    これが見えなかった。"""
    img = [0] * BASE + list(words)
    L = Lsp(img)
    out = set()
    for pc, o in enumerate(L.ins):
        if getattr(o, 'eread', False) or getattr(o, 'ewrite', False):
            out |= set(range(pc - (12 if o.eread else 8), pc + 1))
    return out


def programs():
    idx = json.load(open(os.path.join(LSPDIR, 'index.json')))['programs']
    out = []
    for p in idx:
        b = open(os.path.join(LSPDIR, p['file']), 'rb').read()
        w = [int.from_bytes(b[4 * k + 1:4 * k + 4], 'big') for k in range(len(b) // 4)]
        out.append((p['program'], p['usedBy'][0]['efx'] if p['usedBy'] else p['file'], w))
    return out


def framework():
    """ファームが書くとおりのスロット 0〜9 と 0x170〜0x17a (動いている機械の吸い出しから: どの種類でも同じ)。"""
    w = Lsp.read_dumplsp(os.path.join(ROOT, 'local', 'builds', 'lsp_framework.dump'))
    return w[:BASE], w[FRAMEWORK:]


def is_mac(w):
    return w and (w >> 16) & 0xe0 not in (0x80, 0xc0, 0xe0)


def is_imm50(w):
    return w and (w >> 16) & 0xe0 in (0xc0, 0xe0) and (w >> 8) & 0x1f == 0x10 and (w >> 16) & 0x18 == 0


def find_sites(words, protect=frozenset()):
    """プログラムの像 (スロットを添え字にした並び) の中の型 A のブロッカー。(k, s, t, 理由 または None) を返す。"""
    sites = []
    for k in range(6, len(words) - 5):
        a, b = words[k], words[k + 1]
        if not (is_mac(a) and a & 0xff == 0xff and is_imm50(b) and b & 0xff == 0x80):
            continue
        t = (a >> 8) & 0x7f
        ld = words[k - 1]
        s = (ld >> 8) & 0x7f
        why = None
        if words[k - 2] != 0 or k - 2 in protect:
            why = 'k-2 が空いていない'
        elif not (is_mac(ld) and (ld >> 16) & 0x20 and (ld >> 16) & 0x18 == 0 and ld & 0xff == 0x20 and ld & 0x8000):
            why = 'k-1 が A = R[s] * 1.0 でない'
        elif (a >> 16) & 0x18 != 0x08 or (a >> 16) & 0x40:
            why = 'k が A を格納しない'
        elif (a >> 16) & 7 or (b >> 16) & 7:
            why = '動かす語に ERAM の番地のビットがある'
        else:
            st = words[k + 4]
            if not (is_mac(st) and (st >> 16) & 0x18 == 0x08 and (st >> 8) & 0x7f == (s - 1) & 0x7f and st & 0xff == 0):
                why = 'k+4 に状態の格納がない'
            elif (k + 2) % 2 and not movable_delay(words[k + 2]):
                why = '戻り先 k+2 が奇数で、k+2 を遅延スロットで走らせられない'
            else:
                for j in (k + 2, k + 3):
                    if words[j] and (words[j] >> 16) & 0x08 and (words[j] >> 16) & 0xe0 not in (0x80,) and (words[j] >> 16) & 0x18 in (0x08, 0x18):
                        if not ((words[j] >> 16) & 0xe0 in (0xc0, 0xe0) and 0x1a <= (words[j] >> 8) & 0x1f <= 0x1d):
                            why = 'k+2/k+3 が A の履歴を読む'
        sites.append((k, s, t, why))
    return sites


def movable_delay(w):
    """この語を戻りの跳びの遅延スロットで走らせられるか (A の履歴に対して 1 歩遅れる。プログラムの順で
    跳びの特殊命令の後)? A の履歴を読む語、前の語の memOffs を使う語 (imm50)、ERAM の番地のビットを持つ語、
    ERAM の読み書き / 跳びの語は不可。"""
    if w == 0:
        return True
    ii, slot = (w >> 16) & 0xff, (w >> 8) & 0x1f
    if ii & 7:
        return False
    if ii & 0xe0 in (0xc0, 0xe0):
        if is_imm50(w) or slot in (0x0d, 0x0e, 0x0f, 0x10) or 0x1a <= slot <= 0x1d:
            return False
    return ii & 0x18 not in (0x08, 0x18)


def acc_of(w):
    """命令が書くアキュムレーター: 'A' / 'B' / None。"""
    if not w:
        return None
    ii = (w >> 16) & 0xff
    if ii & 0xe0 == 0x80:
        return 'B' if w & 0x10 else 'A'
    if ii & 0xe0 in (0xc0, 0xe0):
        return 'B' if ii & 0x20 else 'A'
    return 'B' if ii & 0x40 else 'A'


def src_of(w):
    return {0x08: 'A', 0x10: 'B', 0x18: 'A'}.get((w >> 16) & 0x18) if w else None


def ring_writes(w):
    """この語がリングに書く memOffs (src つきの格納、またはセルを書く特殊命令)。"""
    if not w:
        return set()
    ii, rr = (w >> 16) & 0xff, (w >> 8) & 0xff
    if ii & 0xe0 in (0xc0, 0xe0):
        slot = rr & 0x1f
        if slot == 0x18:
            return {0x78}
        if 0x1a <= slot <= 0x1d:
            return {0x60 + slot}
        if slot == 0x1e:
            return {0x7e}
        return set()
    return {rr & 0x7f} if ii & 0x18 else set()


def replaces(w, x):
    """この語は、アキュムレーター x を読まずに置き換えるか?"""
    if not w or acc_of(w) != x:
        return False
    ii, rr, cc = (w >> 16) & 0xff, (w >> 8) & 0xff, w & 0xff
    if ii & 0xe0 == 0x80:
        return bool(cc & 0x08) and not cc & 0x40
    if ii & 0xe0 in (0xc0, 0xe0):
        slot = rr & 0x1f
        writes = slot in (0x18, 0x1e) or 0x1a <= slot <= 0x1d or (src_of(w) is None and slot == 0x10)
        return writes and bool(rr & 0x20)
    return bool(ii & 0x20) or ii & 0xe0 == 0xa0


def reads(w, x):
    """この語は、アキュムレーター x を途中の値 (足し込み) として、またはその履歴 (src) として読むか?"""
    if not w:
        return False
    if src_of(w) == x:
        return True
    if acc_of(w) == x and not replaces(w, x):
        ii, rr, cc = (w >> 16) & 0xff, (w >> 8) & 0xff, w & 0xff
        if ii & 0xe0 in (0xc0, 0xe0):
            slot = rr & 0x1f
            if not (slot in (0x18, 0x1e) or 0x1a <= slot <= 0x1d or (src_of(w) is None and slot == 0x10)):
                return False
        elif ii & 0xe0 != 0x80 and cc == 0:
            return False                      # 係数 0 の足し込み: 書きも読みもしない
        return True
    return False


def dead_after(img, start, x):
    """アキュムレーター x は、スロット 'start' から先で死んでいるか (順に走るコード)? 履歴の読み (src が x の
    格納と跳び) は、start .. start+2 では、その前の 3 命令、つまり元の語ではなくブロックの最後の語を見るので、
    そこには 1 つもあってはならない -- 'start' で置き換えがあっても (2026-10-04: 戻りの直後の Lo-Fi の R117 <- A を、
    戻りでの置き換えが隠していた)。"""
    if any(src_of(img[pc]) == x for pc in range(start, min(start + 3, len(img)))):
        return False
    for pc in range(start, min(FRAMEWORK, len(img))):
        w = img[pc]
        if (w >> 16) & 0xe0 in (0xc0, 0xe0) and (w >> 8) & 0x1f in (0x0d, 0x0e, 0x0f) and pc != start:
            return False                      # 跳び: 調べるのをやめ、安全側に倒す
        if reads(w, x):
            return False
        if replaces(w, x):
            return True
    return True


def state_sites(img, skip=()):
    """どのブロッカーも、y のセル、状態のセル、状態の格納と組にする: (k, t, cell, q)。"""
    out = []
    for k in range(6, FRAMEWORK - 6):
        a, b = img[k], img[k + 1]
        if k in skip or not (is_mac(a) and a & 0xff == 0xff and is_imm50(b) and b & 0xff == 0x80):
            continue
        x = acc_of(a)                       # 漏れのアキュムレーター (y そのものはもう一方から来ることもある)
        if src_of(a) is None:
            continue
        t = (a >> 8) & 0x7f
        s = None
        for j in range(k + 2, k + 5):
            w = img[j]
            if is_mac(w) and acc_of(w) == x and not replaces(w, x) and w & 0xff == 0x20 and (w >> 8) & 0x80 and src_of(w) is None:
                s = (w >> 8) & 0x7f
                break
        if s is None:
            w = img[k - 1]
            if is_mac(w) and acc_of(w) == x and replaces(w, x) and w & 0xff == 0x20 and (w >> 8) & 0x80:
                s = (w >> 8) & 0x7f
        if s is None:
            continue
        cell = (s - 1) & 0x7f
        for j in range(k + 2, k + 12):
            w = img[j]
            if is_mac(w) and src_of(w) == x and (w >> 8) & 0x7f == cell and w & 0xff == 0:
                out.append((k, t, cell, j))
                break
    return out


def find_post_sites(img, skip=(), protect=frozenset()):
    """状態の格納の後で直すブロッカー: (k, t, 状態のセル, acc, J) または (k, 理由)。"""
    out = []
    for k in range(6, FRAMEWORK - 6):
        a, b = img[k], img[k + 1]
        if k in skip or not (is_mac(a) and a & 0xff == 0xff and is_imm50(b) and b & 0xff == 0x80):
            continue
        x = acc_of(a)
        if src_of(a) is None:
            out.append((k, 'y を格納していない'))
            continue
        t = (a >> 8) & 0x7f
        s = None
        for j in range(k + 2, k + 5):                       # 型 B: X += R[s] * 1.0
            w = img[j]
            if is_mac(w) and acc_of(w) == x and not replaces(w, x) and w & 0xff == 0x20 and (w >> 8) & 0x80 and src_of(w) is None:
                s = (w >> 8) & 0x7f
                break
        if s is None:                                       # 型 A: 直前に X = R[s] * 1.0
            w = img[k - 1]
            if is_mac(w) and acc_of(w) == x and replaces(w, x) and w & 0xff == 0x20 and (w >> 8) & 0x80:
                s = (w >> 8) & 0x7f
        if s is None:
            out.append((k, '状態の読みが見つからない'))
            continue
        cell = (s - 1) & 0x7f
        q = None
        for j in range(k + 2, k + 12):
            w = img[j]
            if is_mac(w) and src_of(w) == x and (w >> 8) & 0x7f == cell and w & 0xff == 0:
                q = j
                break
        if q is None:
            out.append((k, '状態の格納が見つからない'))
            continue
        J = None
        for j in range(q - 1, min(q + 24, FRAMEWORK - 3)):
            # j = q - 1: 格納そのものが跳びの遅延スロットで、ブロックの前に走る
            if j == q:
                continue
            # 跳び元にする空きの語。戻り先は j + 2 (偶数)、j + 2 も空きの語なら j + 3
            if img[j] == 0 and j not in protect and (j % 2 == 0 or img[j + 2] == 0):
                if any(t in ring_writes(img[i]) for i in range(k + 1, j + 2)) or \
                        any(cell in ring_writes(img[i]) for i in range(q + 1, j + 2)) or \
                        (j == q - 1 and k + 1 > q - 1):
                    break
                J = j
                break
        if J is None:
            out.append((k, '格納の後に偶数の空きの語がない'))
            continue
        ret = J + 2 if J % 2 == 0 else J + 3
        # ブロックは遅延スロット J + 1 と戻りの間に走る: 戻りの直後に読むもう一方のアキュムレーターの履歴が、
        # 遅延スロットで変わっていてはならない
        def other_ok(y):
            other = 'B' if y == 'A' else 'A'
            if acc_of(img[J + 1]) == other and writes_acc(img[J + 1]):
                return not any(src_of(img[i]) == other for i in range(ret, ret + 2))
            return True
        acc = next((y for y in ('A', 'B') if dead_after(img, ret, y) and other_ok(y)), None)
        if acc is None:
            out.append((k, '戻りで死んでいるアキュムレーターがない'))
            continue
        out.append((k, t, cell, acc, J))
    return out


def touches(w, x):
    """元の語はアキュムレーター x を少しでも使うか (書く、読む、その履歴を読む)? 係数 0 の
    足し込みも数える: ファームがその係数にパラメーターを書くことがある。"""
    if not w:
        return False
    if src_of(w) == x:
        return True
    if acc_of(w) != x:
        return False
    ii, rr = (w >> 16) & 0xff, (w >> 8) & 0xff
    if ii & 0xe0 in (0xc0, 0xe0):
        slot = rr & 0x1f
        return slot in (0x18, 0x1e) or 0x1a <= slot <= 0x1d or (src_of(w) is None and slot == 0x10)
    return True


def writes_acc(w):
    if not w:
        return False
    ii, rr, cc = (w >> 16) & 0xff, (w >> 8) & 0xff, w & 0xff
    if ii & 0xe0 == 0x80:
        return True
    if ii & 0xe0 in (0xc0, 0xe0):
        slot = rr & 0x1f
        return slot in (0x18, 0x1e) or 0x1a <= slot <= 0x1d or (src_of(w) is None and slot == 0x10)
    return not (cc == 0 and not (ii & 0x20))


def is_jumpish(w):
    return bool(w) and (w >> 16) & 0xe0 in (0xc0, 0xe0) and (w >> 8) & 0x1f in (0x0d, 0x0e, 0x0f)


def jumps(img):
    """プログラムの像の中の、すべての跳びの (跳びの特殊命令のスロット, 跳び先)。"""
    out = []
    for pc in range(1, FRAMEWORK):
        w = img[pc]
        if is_jumpish(w):
            out.append((pc, ((w & 0xff) << 1) - 0x80))
    return out


def y_copies(img, k, t):
    """そのサンプルの後のほうで y の符号を持つセル: t そのものと、Z = R[t] * c (c > 0、MAC の置き換え) で作り
    Z の履歴から格納した写し。floor のシフトでも c * y は y の符号を保つ (負は <= -1 のまま)。"""
    out = [t]
    for j in range(k + 1, min(k + 24, FRAMEWORK)):
        w = img[j]
        if t in ring_writes(w):
            break
        if is_mac(w) and replaces(w, acc_of(w)) and (w >> 8) & 0x7f == t and 0 < (w & 0xff) < 0x80 and not (w >> 16) & 0xe0 == 0xa0:
            z = acc_of(w)
            for i in range(j + 3, min(j + 8, FRAMEWORK)):
                v = img[i]
                if src_of(v) == z and is_mac(v) and v & 0xff == 0 or (src_of(v) == z and is_mac(v)):
                    # j と i - 3 の間で z は変わらないので、格納は Z = c * y を読む
                    if all(not (acc_of(img[m]) == z and writes_acc(img[m])) for m in range(j + 1, i - 2)):
                        out.append((v >> 8) & 0x7f)
                    break
    return out


def inplace(img, k, t, cell, q0, taken, why=None, protect=frozenset()):
    for tt in y_copies(img, k, t):
        r = inplace1(img, k, tt, cell, q0, taken, protect)
        if r:
            return r
    return None


def inplace1(img, k, t, cell, q0, taken, protect=frozenset()):
    """直し (y = R[t] < 0 なら R[cell] += 2) を、状態の格納 q0 の後の空きの語の、アキュムレーターに触れない
    元の語の間に置く。[(スロット, 語)] または None を返す。"""
    for x in ('B', 'A'):
        ab = 0x40 if x == 'B' else 0
        srcb = 0x10 if x == 'B' else 0x08
        limit = FRAMEWORK - 1                 # y と状態が残っている限り、格納の後のどこでもよい
        free = [pc for pc in range(q0 + 1, limit) if img[pc] == 0 and pc not in taken and pc not in protect
                and not is_imm50(img[pc + 1])]
        for p0 in free:
            for p1 in [f for f in free if f >= p0 + 3 and (f + 3) % 2 == 0 and f + 2 in free]:
                ld_cell = [f for f in free if p0 < f < p1 and f >= p1 - 2]
                if p1 + 1 in free:
                    ld = p1 + 1
                elif ld_cell:
                    ld = ld_cell[0]
                else:
                    continue
                qs = [f for f in free if f >= p1 + 5]
                if not qs:
                    break
                q = qs[0]
                span = range(p0, q + 1)
                if any(touches(img[i], x) or is_jumpish(img[i]) for i in span if i not in (p0, p1, ld, p1 + 2, q)):
                    continue
                if any(p0 - 2 <= j <= q or p0 < d <= q + 1 for j, d in jumps(img) if j not in (p1,)):
                    continue
                # 跳ばれる skip はパイプラインの 1 段を取り除く: その後の元の 3 語は、アキュムレーターの履歴を
                # 読んではならない (1 命令ずれる)
                if any(src_of(img[i]) for i in range(p1 + 3, p1 + 6) if i not in (q,)):
                    continue
                if any(t in ring_writes(img[i]) for i in range(k + 1, p0 + 1)):
                    continue
                if any(cell in ring_writes(img[i]) for i in range(q0 + 1, q + 1) if i not in (q,)):
                    continue
                if not dead_after(img, q + 1, x):
                    continue
                if not (img[p1 + 3] == 0 or not touches(img[p1 + 3], x)):
                    continue
                return [(p0, ((0x20 | ab) << 16) | ((0x80 | t) << 8) | 0x20),
                        (p1, ((0xc0 | srcb) << 16) | (0x0e << 8) | ((p1 + 3 + 0x80) // 2)),
                        (ld, ((0x20 | ab) << 16) | ((0x80 | cell) << 8) | 0x20),
                        (p1 + 2, (ab << 16) | (0x01 << 8) | 2),
                        (q, ((srcb | ab) << 16) | (cell << 8))]
    return None


def post_block(items, at, ret):
    """items: アキュムレーター x で直す [(t, cell)]。語を返す (at は偶数)。"""
    t0, c0, x = items[0][0], items[0][1], items[0][2]
    ab = 0x40 if x == 'B' else 0
    srcb = 0x10 if x == 'B' else 0x08
    out = [0] * (6 * len(items) + 4)
    for i, (t, cell, _) in enumerate(items):
        b = 6 * i
        out[b] = ((0x20 | ab) << 16) | ((0x80 | t) << 8) | 0x20            # X = R[t] * 1.0  (y)
        out[b + 3] = ((0xc0 | srcb) << 16) | (0x0e << 8) | ((at + b + 6 + 0x80) // 2)   # jmp.nonneg X(y)
        out[b + 4] = ((0x20 | ab) << 16) | ((0x80 | cell) << 8) | 0x20     # X = R[cell] * 1.0 (遅延スロット)
        out[b + 5] = (ab << 16) | (0x01 << 8) | 2                           # X += 2
        out[b + 8] = ((srcb | ab) << 16) | (cell << 8)                      # R[cell] <- X
    out += [jmp('always', ret), 0]
    return out


def jmp(cond, dest, src_a=False):
    assert dest % 2 == 0 and 0 <= dest <= 0x17e
    slot = {'always': 0x0f, 'nonneg': 0x0e}[cond]
    return ((0xc0 | (0x08 if src_a else 0)) << 16) | (slot << 8) | ((dest + 0x80) // 2)


def block(words, k, s, t, at):
    return [words[k], words[k + 1],
            (0x20 << 16) | ((0x80 | t) << 8) | 0x20,           # A = R[t] * 1.0
            0,
            (0x08 << 16) | (((s - 1) & 0x7f) << 8),            # R[s-1] <- A
            jmp('nonneg', at + 8, src_a=True),
            (0x20 << 16) | ((0x80 | ((s - 1) & 0x7f)) << 8) | 0x20,   # A = R[s-1] * 1.0
            (0x00 << 16) | (0x01 << 8) | 0x02,                 # A += 2
            jmp('always', k + 2 + (k % 2)),
            words[k + 2] if k % 2 else 0]


def nudge(c, at, step=1):
    """偶数のスロット 'at' に置く 10 語: R[c] < 0 なら R[c] += step (tools/custom/lsp_tailfix.py を参照)。"""
    return [(0x20 << 16) | ((0x80 | c) << 8) | 0x20, 0, 0,
            jmp('nonneg', at + 6, src_a=True), 0,
            (0x00 << 16) | (0x01 << 8) | step, 0, 0,
            (0x08 << 16) | (c << 8), 0]


def nudge_run(cells, at):
    """セルごとに R[c] < 0 なら R[c] += 1、1 セル 6 語: 次のセルの読み込みが、前のセルの格納 (3 命令前の
    アキュムレーターを読む) より前に来てもよいように。'at' は偶数。"""
    out = [0] * (6 * len(cells) + 4)
    for i, c in enumerate(cells):
        b = 6 * i
        out[b] = (0x20 << 16) | ((0x80 | c) << 8) | 0x20               # A = R[c] * 1.0
        out[b + 3] = jmp('nonneg', at + b + 6, src_a=True)
        out[b + 5] = (0x00 << 16) | (0x01 << 8) | 1                     # A += 1
        out[b + 8] = (0x08 << 16) | (c << 8)                            # R[c] <- A
    return out


def patch(words, nudges=(), post=True, inline=True, tail=True, protect=frozenset()):
    """words: ROM にあるとおりのプログラム (スロット 0x0a に読み込まれる)。nudges: プログラムの終わりで 0 の向きに
    少し動かす状態のセル (memOffs)。post: 行内のブロックが取れないブロッカーを、状態の格納の後で直す。
    (新しい語, 直した所, すべての所) を返す。収まらないとき新しい語は None。"""
    img = [0] * BASE + list(words) + [0] * (LAST + 1 - BASE - len(words))
    sites = find_sites(img, protect)
    used = [x for x in sites if x[3] is None] if inline else []
    posts = []
    if post:
        done = {k for k, _, _, _ in used}
        posts = [p for p in find_post_sites(img, skip=done, protect=protect) if len(p) == 5]
    # まずその場で直す (尾は要らない)。残りの post は尾のブロックを使う
    inpl, taken = [], set()
    if post:
        for p in find_post_sites(img, skip={k for k, _, _, _ in used}):
            if len(p) != 2 and p[0] in [x[0] for x in posts]:
                pass
        for k, t, cell, q0 in state_sites(img, skip={k for k, _, _, _ in used}):
            pl = inplace(img, k, t, cell, q0, taken, protect=protect)
            if pl:
                inpl.append((k, t, pl))
                taken |= {sl for sl, _ in pl}
                taken |= {sl + 1 for sl, _ in pl}
                for sl, word in pl:              # 次の配置はこの語を見なければならない (範囲が重なってはならない)
                    img[sl] = word
        done_in = {k for k, _, _ in inpl}
        posts = [p for p in posts if p[0] not in done_in] if tail else []
        for k, t, pl in inpl:
            for sl, word in pl:
                img[sl] = word
    groups = {}
    for k, t, cell, acc, J in posts:
        groups.setdefault((J, acc), []).append((t, cell, acc))
    at = max([BASE + len(words)] + [sl + 1 for _, _, pl in inpl for sl, _ in pl])   # 尾の中で、その場の直しの語の後
    at += at % 2
    nlen = (6 * len(nudges) + 4) if nudges else 0
    blen = sum(6 * len(v) + 6 for v in groups.values())
    need = nlen + ((2 + 10 * len(used) + blen) if (used or groups) else 0)
    if at + need > LAST + 1:
        if inline:
            return patch(words, nudges, post, inline=False, protect=protect)
        if tail:
            return patch(words, (), post, inline=False, tail=False, protect=protect)   # その場の直しだけ
        return None, used, sites
    if nudges:
        img[at:at + nlen] = nudge_run(nudges, at)
        at += nlen
    if used or groups:
        img[at] = jmp('always', FRAMEWORK)
        at += 2
        for k, s_, t, _ in used:
            img[k - 2] = jmp('always', at)
            img[at:at + 10] = block(img, k, s_, t, at)
            at += 10
        for (J, acc), items in sorted(groups.items()):
            blk = post_block(items, at, J + 2 if J % 2 == 0 else J + 3)
            img[J] = jmp('always', at)
            img[at:at + len(blk)] = blk
            at += len(blk)
    fixed = used + [(k, None, t, None) for k, t, cell, acc, J in posts] + [(k, None, t, None) for k, t, _ in inpl]
    if not used and not groups and not nudges:
        last = max([BASE + len(words)] + [sl + 1 for _, _, pl in inpl for sl, _ in pl])
        return img[BASE:last], fixed, sites
    return img[BASE:at], fixed, sites


def full(prog_words, fw):
    head, tail = fw
    img = list(head) + list(prog_words) + [0] * (FRAMEWORK - BASE - len(prog_words)) + list(tail)
    return img + [0] * (384 - len(img))


def check_one(item):
    from lspfast import Fast
    import numpy as np
    n, name, w = item
    fw = framework()
    new, used, sites = patch(w, protect=protected(n))
    allk = sorted({k for k, *_ in sites} | {p[0] for p in find_post_sites([0] * BASE + w + [0] * (LAST + 1 - BASE - len(w)))})
    if not allk:
        return None
    if new is None:
        return f'{n:2d} {name:14s} 場所がない ({len(w)} 語)', False
    r = np.random.RandomState(1)
    noise = (r.randn(16000) * 600000).astype(np.int32)
    a, b = Fast(full(w, fw)), Fast(full(new, fw))
    oa, _ = a.run(len(noise), noise, noise)
    ob, _ = b.run(len(noise), noise, noise)
    da = int(np.abs(oa.astype(np.int64) - ob).max())
    ia = a.run(64000)[0][-1]
    ib = b.run(64000)[0][-1]
    ok = 0 <= ib < 256
    return (f'{n:2d} {name:14s} 直した {len(used)}/{len(allk)}  雑音: 最大の差 {da / 256:.2f} XP LSB  無入力の出力 {ia} -> {ib} {"ok" if ok else "NOT ZERO"}'), ok


def check():
    from concurrent.futures import ProcessPoolExecutor
    with ProcessPoolExecutor(10) as ex:
        res = [r for r in ex.map(check_one, programs()) if r]
    for line, _ in res:
        print(line, flush=True)
    print(f'{len(res)} 本のうち、直した後に無入力で 0 になるプログラム {sum(ok for _, ok in res)} 本')


if __name__ == '__main__':
    check()

# --- 跳ばれた跳びの後に 1 命令走っても 2 命令走っても同じに振る舞うブロック ------------------------
# 純正のプログラムはこの違いに頼らない: 跳びの直後の語は 0 か、どちらでも欲しい語で、その次の
# 語は跳び先で上書きされる。Build 0005 / 0016 のブロックはこれに頼っていた (「+2」が条件つきの跳びの 2 語後に
# あったのでいつも走り、ブロックの最初の語が尾から枠組みへの跳びの 2 語後にあったので
# 毎サンプル走った)。Overdrive の種類は実機で鳴った (-21 dB) が、遅延スロットを 1 つで走らせるエミュでは
# 何も出なかった。ここの決まり: どの跳びも 2 語後は 0。入口の跳びはブロッカーの「後」の空きの語 k+2 に置くので、
# k と k+1 はその場で走る。ブロックは状態を格納し (どちらでも同じ値)、格納の後で
# それを直す。
#   X0  R[s-1] <- A (s+L)      X1  A = R[t] * 1.0 (y)     X2  0            X3  0
#   X4  jmp.nonneg A -> X8     X5  A = R[s-1] * 1.0       X6  0            X7  A += 2
#   X8  0                      X9  0                      X10 R[s-1] <- A  X11 jmp -> k+5 (または k+5 の語、jmp -> k+6)
#   X12 0                      X13 0                      (奇数の場合は X14 0  X15 0)

def find_sites2(words, protect=frozenset()):
    """格納の後のブロックで使える型 A のブロッカー: (k, s, t, j, 理由 または None)。j は入口の跳びを置く
    空きの語 (k+2 .. k+13。その 2 語後は 0 か状態の格納 k+4 でなければならない。2 つ目の遅延スロットで
    新しいことが走らないように)。"""
    sites = []
    for k in range(6, len(words) - 18):
        a, b = words[k], words[k + 1]
        if not (is_mac(a) and a & 0xff == 0xff and is_imm50(b) and b & 0xff == 0x80):
            continue
        t = (a >> 8) & 0x7f
        ld = words[k - 1]
        s = (ld >> 8) & 0x7f
        cell = (s - 1) & 0x7f
        why, j = None, None
        st = words[k + 4]
        if not (is_mac(ld) and (ld >> 16) & 0x20 and (ld >> 16) & 0x18 == 0 and ld & 0xff == 0x20 and ld & 0x8000):
            why = 'k-1 が A = R[s] * 1.0 でない'
        elif (a >> 16) & 0x18 != 0x08 or (a >> 16) & 0x40:
            why = 'k が A を格納しない'
        elif not (is_mac(st) and (st >> 16) & 0x18 == 0x08 and (st >> 8) & 0x7f == cell and st & 0xff == 0):
            why = 'k+4 に状態の格納がない'
        else:
            reasons = []
            for jj in range(k + 2, k + 14):
                r = jj + 3 + ((jj + 3) % 2)              # 戻り先 (偶数)。jj+3 が奇数ならその語を写す
                if words[jj] != 0 or (words[jj + 2] != 0 and jj + 2 != k + 4):   # k+4 (状態の格納) は 2 つ目の遅延スロットで走ってもよい: 同じ値
                    reasons.append(f'{jj - k}:空いていない'); continue
                if any(x in protect for x in range(jj, r + 1)):
                    reasons.append(f'{jj - k}:守る語'); continue
                if any(is_jumpish(words[x]) for x in range(jj + 1, r + 1)):
                    reasons.append(f'{jj - k}:跳び'); continue
                if jj > k + 2 and any(t in ring_writes(words[x]) or cell in ring_writes(words[x]) for x in range(k + 5, jj + 2) if x != k + 4):
                    reasons.append(f'{jj - k}:t/cell を書き換える'); continue
                if jj + 1 <= k + 3 and src_of(words[jj + 1]) == 'A' and jj + 1 >= k + 2:
                    pass
                if not dead_after(words, r, 'A'):
                    reasons.append(f'{jj - k}:後で A を読む'); continue
                if (jj + 3) % 2 and ((words[jj + 3] >> 16) & 7 or src_of(words[jj + 3]) == 'A'):
                    reasons.append(f'{jj - k}:写す語が危ない'); continue
                j = jj
                break
            if j is None:
                why = '入口がない: ' + ' '.join(reasons)
        sites.append((k, s, t, j, why))
    return sites


def jmp_stock(cond, dest):
    """純正のプログラムが符号化するとおりの跳びの語 (59 / 31 例): jmp.nonneg = 0xc86e..、無条件の jmp = 0xc86f..
    (Build 0005 / 0016 は無条件の跳びに 0xc00f.. を使っていた。純正のどのプログラムにもない形)。"""
    assert dest % 2 == 0 and 0 <= dest <= 0x17e
    return (0xc86e00 if cond == 'nonneg' else 0xc86f00) | ((dest + 0x80) // 2)


def block2(words, k, s, t, j, at):
    """空きの語 j から入る所のためのブロック。どの語も純正のプログラムが使う符号化で、どの跳びの
    2 語後も 0 (または状態の格納) なので、遅延スロットが 1 つでも 2 つでも同じ結果になる。
      X0  R[s-1] <- A   (j = k+2 のときだけ: 遅延スロットが 1 つだと元の格納 k+4 が跳ばれる。同じ値)
      X1  A = R[t] * 1.0 (y)   X2 0   X3 0   X4 jmp.nonneg A -> X12   X5 0   X6 0
      X7  A = 2 (0x200102)     X8 A += R[s-1] * 1.0     X9 0   X10 0   X11 R[s-1] <- A
      X12 jmp -> r   X13 0   X14 0        (r が奇数: X12 = r の語、X13 jmp -> r+1、X14 0、X15 0)"""
    cell = (s - 1) & 0x7f
    out = [(0x08 << 16) | (cell << 8) if j == k + 2 else 0,            # X0
           (0x20 << 16) | ((0x80 | t) << 8) | 0x20,                     # X1
           0, 0,
           jmp_stock('nonneg', at + 12),                                # X4
           0, 0,
           0x200102,                                                    # X7  A = 2
           (0x00 << 16) | ((0x80 | cell) << 8) | 0x20,                  # X8  A += R[s-1] * 1.0
           0, 0,
           (0x08 << 16) | (cell << 8)]                                  # X11 R[s-1] <- A
    r = j + 3
    if r % 2 == 0:
        out += [jmp_stock('always', r), 0, 0]
    else:
        out += [words[r], jmp_stock('always', r + 1), 0, 0]
    return out


def patch2(words, protect=frozenset()):
    """(新しい語 または None, 直した所, すべての所) を返す。"""
    img = [0] * BASE + list(words) + [0] * (LAST + 1 - BASE - len(words))
    sites = find_sites2(img, protect)
    used = [x for x in sites if x[4] is None]
    at = BASE + len(words)
    at += at % 2

    def need(u):
        return 4 + sum(len(block2(img, k, s_, t, j, 0)) + len(block2(img, k, s_, t, j, 0)) % 2 for k, s_, t, j, _ in u)
    while used and at + need(used) > LAST + 1:      # 尾にブロックが収まるまで、後ろの所から落とす
        used = used[:-1]
    if not used:
        return None, used, sites
    img[at] = jmp_stock('always', FRAMEWORK)
    img[at + 1] = img[at + 2] = img[at + 3] = 0
    at += 4
    for k, s_, t, j, _ in used:
        blk = block2(img, k, s_, t, j, at)
        img[j] = jmp_stock('always', at)
        img[at:at + len(blk)] = blk
        at += len(blk) + len(blk) % 2
    assert at <= LAST + 1
    return img[BASE:LAST + 1], used, sites


# --- 状態の格納の後のどこからでも入る (どの形のブロッカーも、tools/custom/lsp_blockfix.py 2026-10-04) ------------------

def y_cells(img, k, t):
    """そのサンプルの後のほうで y の符号を持つセルごとに (セル, その格納のスロット): t そのもの (スロット k) と、
    Z = R[t] * c (0 < c < 1、MAC の置き換え) で作り Z の履歴から格納した写し (y_copies に格納のスロットを添えたもの)。"""
    out = [(t, k)]
    for j in range(k + 1, min(k + 24, FRAMEWORK)):
        w = img[j]
        if t in ring_writes(w):
            break
        if is_mac(w) and replaces(w, acc_of(w)) and (w >> 8) & 0x7f == t and 0 < (w & 0xff) < 0x80 and not (w >> 16) & 0xe0 == 0xa0:
            z = acc_of(w)
            for i in range(j + 3, min(j + 8, FRAMEWORK)):
                v = img[i]
                if src_of(v) == z and is_mac(v):
                    if all(not (acc_of(img[m]) == z and writes_acc(img[m])) for m in range(j + 1, i - 2)):
                        out.append(((v >> 8) & 0x7f, i))
                    break
    return out


def ctrl(w):
    """命令が転送の窓の中で走ったときに、ERAM の番地に与えるビット。"""
    return (w >> 16) & 7


def eram_accesses(words):
    L = Lsp(list(words) + [0] * max(0, 0x180 - len(words)))
    return [pc for pc, o in enumerate(L.ins) if o.eread or o.ewrite]


def jump_dest(w):
    return (w & 0xff) * 2 - 0x80


def exec_order(img, start, stop, two_delay, taken, limit=600):
    """'start' から、stop 以上のスロットに来るまでに走るスロット (跳びはたどる。条件つきの跳びは「跳ぶ」側へ)。"""
    seq, pc, pending = [], start, None
    while not (stop <= pc < FRAMEWORK) and len(seq) < limit:        # 尾 (>= FRAMEWORK) のブロックはたどる
        seq.append(pc)
        w = img[pc]
        nxt = pc + 1
        if pending is not None:
            dest, n = pending
            n -= 1
            pending = (dest, n) if n else None
            if n == 0:
                nxt = dest
        elif is_jumpish(w) and ((w >> 8) & 0x1f == 0x0f or taken):
            pending = (jump_dest(w), 2 if two_delay else 1)
        pc = nxt
    return seq


def eram_params(seq_words, idx):
    """語の並びの添え字 idx の転送について、Lsp._eram が計算するとおりの ERAM の転送の (tap, base)
    (その前の語は走った順)。"""
    o = decode(seq_words[idx] & 0xffffff)
    rd, wr = S_RD0 <= o.slot <= S_RD0 + 3, o.slot == S_WLATCH
    start = idx - (8 if wr else 12)
    if start < 0:
        return None

    def wstart(i):
        q = decode(seq_words[i] & 0xffffff)
        return q.op == 'sp' and q.src is None and q.slot == S_WLATCH and ctrl(seq_words[i]) != 0
    if wr and start >= 1 and not wstart(start) and wstart(start - 1):
        start -= 1
    c = lambda i: ctrl(seq_words[start + i])
    tap = (c(0) & 6) == 4
    base = 0
    for i in range(1, 7):
        incr = (c(i) << ((i - 1) * 3)) & 0xffff
        if tap:
            incr = 1 if (c(i) == 2 and i == 1) else 0
        if i < 6 or c(i) & 1:
            base += incr
    return tap, base & 0xffff


def fit_windows(stock, new, lo, hi, accesses, own, cases=((False, False), (False, True), (True, False), (True, True))):
    """スロット lo .. hi の ERAM の転送が、新しいプログラムの走る順の中で、純正のプログラムが静的に与える
    制御ビットを見るようにする (LSP は ERAM の番地を、転送の前に実際に走った 13 命令の制御ビットから
    作る: Build 0005)。直し自身の語 ('own': ビット 16〜18 を自由に置けるスロット、つまり跳び以外のすべて) は、
    押しのけた純正の語のビットを取る。押しのけられた元の語は、もともと合っていなければならない。
    cases: (遅延スロット 2 つか, 直しが跳ばれるか)。当てる {スロット: ctrl} か None を返す。"""
    acc = [p for p in accesses if lo <= p <= hi]
    if not acc:
        return {}
    req = {}
    for two, taken in cases:
        seq = exec_order(new, lo - 16, hi + 1, two, taken)
        for p in acc:
            if p not in seq:
                return None
            i = seq.index(p)
            if i < 13:
                return None
            for d in range(1, 14):
                x, want = seq[i - d], ctrl(stock[p - d])
                if x in own:
                    if req.get(x, want) != want:
                        return None
                    req[x] = want
                elif ctrl(new[x]) != want:
                    return None
    trial = list(new)
    for x, v in req.items():
        trial[x] = (trial[x] & ~0x070000) | (v << 16)
    for two, taken in cases:                      # 書き始めの調整を含む、番地の決まりのすべて
        seq = exec_order(trial, lo - 16, hi + 1, two, taken)
        for p in acc:
            i = seq.index(p)
            ex = [trial[x] for x in seq[:i + 1]]
            if eram_params(ex, i) != eram_params(stock, p):
                return None
    return req


def windows_ok(stock, new, lo, hi, accesses):
    return fit_windows(stock, new, lo, hi, accesses, set()) is not None


def ring_reads(words):
    """プログラムがリングから読む memOffs (係数のある MAC、imm50 の前のセル、特殊命令)。"""
    out = set()
    L = Lsp(list(words) + [0] * max(0, 0x180 - len(words)))
    for pc, o in enumerate(L.ins):
        w = words[pc] if pc < len(words) else 0
        if not w:
            continue
        if o.op == 'mac' and o.cc != 0:
            out.add(o.mem)
        elif o.op == 'sp':
            out.add(o.mem)
            if o.imm50:
                out.add(o.prevMem)
    return out


def scratch_cells(words, params=frozenset()):
    """ブロックが作業用に使ってよいリングのセル: このサンプルでプログラムが読まず、古くなって (1 サンプルごとに
    memOffs + 1) 次に読まれる前に書かれるセルに移るもの。パラメーターのスロットは読み + 書きとみなす。"""
    words = analysis_view(words, params)
    reads, writes = ring_reads(words), set()
    for pc, w in enumerate(words):
        writes |= ring_writes(w)
        if pc in params:
            reads.add((w >> 8) & 0x7f); writes.add((w >> 8) & 0x7f)
    out = []
    for f in range(0x08, 0x70):                   # 1〜4 は即値を表し、0 / 5〜7 と 0x70 以上は入出力とつなぎのセル
        ok = f not in reads and f not in writes
        m = f
        while ok:
            m = (m + 1) & 0x7f
            if m in writes:
                break                         # 古くなった作業用の値を誰かが読む前に上書きされる
            if m in reads or m == f:
                ok = False
        if ok:
            out.append(f)
    return out


def analysis_view(words, params):
    """生き死に / リングの解析が見るべきプログラム: パラメーターのスロットの係数のバイトは、ファームが書く
    もの (ROM ではそこが 0 のことが多く、何もしない語に見える) なので、0 でない係数を与える。
    ビット 8〜23 (命令の種類、セル、制御ビット) は ROM のまま: ファームが書くのは係数だけ。"""
    out = list(words)
    for x in params:
        if x < len(out) and out[x] and out[x] & 0xff == 0:
            out[x] |= 0x7f
    return out


def find_sites3(words, params=frozenset(), windows=None, scratch=(), end=None):
    """どのブロッカー (state_sites: k、y のセル t、状態のセル、状態の格納 q) も、入口の跳びを置く空きの語 j と
    y を読むセルと組にする: (k, t, cell, q, j, yc, 理由 または None, extra)。ブロックは格納 q の後に走り
    (q は遅延スロットで走るか、q が j の 2 語後なら X0 としてやり直す)、R[yc] (y かその正の倍数) と R[cell] を読み、
    条件つきで R[cell] を書き換える。なので j は、次に R[yc] / R[cell] を書き換える所までならどこでもよい。
    条件: 語 j と j+2 が空き (j+2 は q でもよい)、j と写す語がパラメーターのスロットでない、近くに跳び
    や ERAM の転送がない、戻りの後の ERAM の転送が同じ制御ビットを見る (fit_windows)、q の後に R[cell] の読みが
    ない、前の語が変わる imm50 がない、そして戻り先 r (= j+3、または j+3 をブロックに写すなら j+4) で A が死んでいる
    -- または、作業用のセルがあれば、入口で A を退避して戻りの前に復帰する。
    extra = {'save': 作業用のセル または None, 'ctrl': {ブロックの添え字: 制御ビット}}。"""
    out = []
    rom = words
    words = analysis_view(rom, params)
    accesses = eram_accesses(words)
    jlist = jumps(words)
    scratch = list(scratch)
    claimed = set()                          # 前のブロッカーにもう与えた入口の語 (j .. j + 4) (第 84 回:
    claimed_j = {}                           # Tremolo の 2 つのブロッカーがどちらも j = 25 を取り、2 つ目の跳びが 1 つ目を置き換えた);
    for k, t, cell, q in state_sites(words):  # 同じ j をもう一度取るのはよい: patch3 はそのようなブロッカーを 1 つのブロックにまとめる
        reasons, found = [], None
        for yc, yat in y_cells(words, k, t):
            if yat in params:
                continue                         # パラメーターで倍率をかけた写し: 符号が y と同じとは限らない
            for jj in range(max(k + 2, yat - 1), min(end or len(words), FRAMEWORK - 6)):
                r = jj + 3 + ((jj + 3) % 2)
                if words[jj] != 0 or (words[jj + 2] != 0 and jj + 2 != q):
                    continue
                if jj not in claimed_j and claimed & set(range(jj, jj + 5)):
                    reasons.append(f'{jj - k}:入口が重なる'); continue
                if jj in claimed_j and (claimed_j[jj] or not dead_after(words, jj + 3 + ((jj + 3) % 2), 'A')):
                    reasons.append(f'{jj - k}:入口を分け合うには A が死んでいる必要'); continue
                if jj + 3 <= q:
                    reasons.append(f'{jj - k}:格納より前'); continue
                if jj in params or (r == jj + 4 and jj + 3 in params):
                    reasons.append(f'{jj - k}:パラメーターのスロット'); continue
                if any(jj - 16 <= a <= r + 15 or jj - 16 <= d <= r + 15 for a, d in jlist):
                    reasons.append(f'{jj - k}:近くに跳び'); continue
                if any(jj + 1 <= p <= r - 1 for p in accesses):
                    reasons.append(f'{jj - k}:中に ERAM の転送'); continue
                if any((yc in ring_writes(words[x]) and x != yat or cell in ring_writes(words[x]) and x != q) for x in range(k + 1, jj + 3)):
                    reasons.append(f'{jj - k}:y/cell を書き換える'); break
                if any(is_mac(words[x]) and (words[x] >> 8) & 0x7f == cell and words[x] & 0xff for x in range(q + 1, jj + 3)):
                    reasons.append(f'{jj - k}:cell を読む'); break
                if is_imm50(words[jj + 1]) or is_imm50(words[r]) or (r == jj + 4 and is_imm50(words[r - 1])):
                    reasons.append(f'{jj - k}:imm50'); continue
                if r == jj + 4 and (src_of(words[jj + 3]) == 'A' or writes_acc(words[jj + 3]) and acc_of(words[jj + 3]) == 'A'):
                    reasons.append(f'{jj - k}:写す語が A を使う'); continue
                save = None
                if not dead_after(words, r, 'A'):
                    # 退避 / 復帰: 戻りの後の語は j+1 の後の A を見る。違いうるのは r そのものでの
                    # 履歴の読み (j の後の値) だけで、j+1 が A を書くとき
                    if not scratch or (writes_acc(words[jj + 1]) and acc_of(words[jj + 1]) == 'A' and src_of(words[r]) == 'A'):
                        reasons.append(f'{jj - k}:後で A を読む'); continue
                    save = scratch[0]
                trial = list(rom) + [0] * max(0, 0x1a0 - len(rom))
                blk = block3(trial, yc, cell, q, jj, FRAMEWORK, save)
                trial[jj] = jmp_stock('always', FRAMEWORK)
                trial[FRAMEWORK:FRAMEWORK + len(blk)] = blk
                own = {FRAMEWORK + i for i, w in enumerate(blk) if not is_jumpish(w)}
                req = fit_windows(rom, trial, jj, r + 14, accesses, own)
                if req is None:
                    reasons.append(f'{jj - k}:ERAM の窓'); continue
                found = (jj, yc, {'save': save, 'ctrl': {x - FRAMEWORK: v for x, v in req.items()}})
                break
            if found:
                break
        if found:
            claimed |= set(range(found[0], found[0] + 5))
            claimed_j[found[0]] = found[2]['save'] is not None
            if found[2]['save'] is not None:
                scratch.pop(0)
            out.append((k, t, cell, q, found[0], found[1], None, found[2]))
        else:
            out.append((k, t, cell, q, None, None, 'no entry: ' + ' '.join(reasons[-6:]), {}))
    return out


def block3(words, yc, cell, q, j, at, save=None, ctrl_bits=None):
    """(yc, cell, q, j) の所のための block2: X0 は、q が j の 2 語後のときだけ状態の格納をやり直す。
    'save' (作業用のセル) があれば、X2 で A の履歴 (j+2 の後の A の値) を退避し、X12 で戻りの跳びの前に
    復帰するので、戻りの後の語は前と同じ A を見る。ctrl_bits: fit_windows からの {添え字: ビット 16〜18}。"""
    out = [(0x08 << 16) | (cell << 8) if j + 2 == q else 0,
           (0x20 << 16) | ((0x80 | yc) << 8) | 0x20,
           (0x08 << 16) | (save << 8) if save is not None else 0,
           0,
           jmp_stock('nonneg', at + 12),
           0, 0,
           0x200102,
           (0x00 << 16) | ((0x80 | cell) << 8) | 0x20,
           0, 0,
           (0x08 << 16) | (cell << 8)]
    r = j + 3
    if save is not None:
        out.append((0x20 << 16) | ((0x80 | save) << 8) | 0x20)
    if r % 2 == 0:
        out += [jmp_stock('always', r), 0, 0]
    else:
        out += [words[r], jmp_stock('always', r + 1), 0, 0]
    for i, v in (ctrl_bits or {}).items():
        out[i] = (out[i] & ~0x070000) | (v << 16)
    return out


def block3m(words, items, j, at, ctrl_bits=None):
    """入口 j を分け合う複数のブロッカーのための block3 (items: [(yc, cell, q, save)]): それぞれの本体を順に並べ、
    最後に戻りを 1 つ置く。"""
    out = []
    for yc, cell, q, save in items:
        b = block3(words, yc, cell, q, j, at + len(out), save)
        body = 12 + (1 if save is not None else 0)
        if out and b[0]:
            b[0] = 0                         # 格納をやり直してよいのは最初の本体だけ
        out += b[:body]
    tail = block3(words, items[-1][0], items[-1][1], items[-1][2], j, at + len(out) - 12 - (1 if items[-1][3] is not None else 0),
                  items[-1][3])
    out += tail[12 + (1 if items[-1][3] is not None else 0):]
    for i, v in (ctrl_bits or {}).items():
        out[i] = (out[i] & ~0x070000) | (v << 16)
    return out


BLOCK = 18          # 最も長いブロック (15 .. 17 語、偶数に揃える)


def inplace3(words, k, t, cell, q, taken, params=frozenset(), accesses=None):
    """空いた尾がないプログラムのために、プログラム自身の空きの語に置く直し:
         p0  A = R[yc] * 1.0 (y)   p0+1  A = 2   p0+2  A += R[cell] * 1.0   p1 = p0+3  jmp.nonneg A(y) -> p1+4
         p1+1, p1+2  元の語 (遅延スロット。0 か A に触れない語)   p1+3  R[cell] <- A   p1+4 (偶数) ...
    遅延スロットが 1 つでも 2 つでも同じ語が走る。跳ばれる跳びが飛ばすのは格納 (と 2 つ目の遅延スロットの、
    A に触れない語) だけ。p1+4 から A が死んでいる必要がある (p1+4 .. p1+6 での履歴の読みが
    直しを見てしまう)。[(スロット, 語)] または None を返す。"""
    rom = words
    words = analysis_view(rom, params)
    accesses = eram_accesses(words) if accesses is None else accesses
    jlist = jumps(words)
    for yc, yat in y_cells(words, k, t):
        if yat in params:
            continue
        lo = max(q + 1, yat + 1)
        for p0 in range(lo, FRAMEWORK - 8):
            p1 = p0 + 3
            if (p1 + 4) % 2:
                continue
            slots = (p0, p0 + 1, p0 + 2, p1, p1 + 3)
            if any(words[x] != 0 or x in taken or x in params for x in slots):
                continue
            mid = (p1 + 1, p1 + 2)
            if any(touches(words[x], 'A') or is_jumpish(words[x]) or is_imm50(words[x]) or x in taken for x in mid):
                continue
            if any(is_imm50(words[x]) for x in (p0 + 1, p0 + 2, p1 + 1, p1 + 4)):
                continue                         # 前の語が変わる語
            if any(p0 - 16 <= a <= p1 + 19 or p0 - 16 <= d <= p1 + 19 for a, d in jlist):
                continue
            if any(p0 <= p <= p1 + 3 for p in accesses):
                continue
            if any((yc in ring_writes(words[x]) and x != yat or cell in ring_writes(words[x]) and x != q) for x in range(k + 1, p1 + 4)):
                break
            if any(is_mac(words[x]) and (words[x] >> 8) & 0x7f == cell and words[x] & 0xff for x in range(q + 1, p1 + 4)):
                break
            if not dead_after(words, p1 + 4, 'A'):
                continue
            pl = [(p0, (0x20 << 16) | ((0x80 | yc) << 8) | 0x20),
                  (p0 + 1, 0x200102),
                  (p0 + 2, (0x00 << 16) | ((0x80 | cell) << 8) | 0x20),
                  (p1, jmp_stock('nonneg', p1 + 4)),
                  (p1 + 3, (0x08 << 16) | (cell << 8))]
            trial = list(rom)
            for sl, w in pl:
                trial[sl] = w
            req = fit_windows(rom, trial, p0, p1 + 18, accesses, {p0, p0 + 1, p0 + 2, p1 + 3})
            if req is None:
                continue
            return [(sl, (w & ~0x070000) | (req.get(sl, 0) << 16)) for sl, w in pl]
    return None


def block4(words, k, t, cell, at, f, ctrl_bits=None):
    """空きの語 k-2 から入る、遅延スロット 2 つ用のブロック (実機の跳び: k-1 と k が遅延スロットで走るので、
    ブロックは k+1 の imm50 から始まる):
      X0  jmp.nonneg A (履歴 = y、k-3 から) -> X8     X1  A += R[t] * 0 (X2 に前のセル t を与える)
      X2  k+1 の写し (imm50: A = s + L(y))              X3  A = 2        X4  0
      X5  R[f] <- A (作業用: X2 の履歴、s + L(y))                X6  A += R[f] * 1.0      X7  0
      X8  jmp -> k+2 (k+2 が奇数: X8 = k+2 の写し、X9 jmp -> k+3)   その後に 0 の語を 2 つ
    そして k+4 (または k+6 までの格納) が、戻りの跳びの 2 語後の履歴を格納する: X6、跳ばれたときは X2。"""
    out = [jmp_stock('nonneg', at + 8),
           (0x00 << 16) | ((0x80 | t) << 8),
           words[k + 1],
           0x200102,
           0,
           (0x08 << 16) | (f << 8),
           (0x00 << 16) | ((0x80 | f) << 8) | 0x20,
           0]
    if (k + 2) % 2 == 0:
        out += [jmp_stock('always', k + 2), 0, 0, 0]
    else:
        out += [words[k + 2], jmp_stock('always', k + 3), 0, 0]
    for i, v in (ctrl_bits or {}).items():
        out[i] = (out[i] & ~0x070000) | (v << 16)
    return out


BLOCK4 = 12


def find_sites4(words, params=frozenset(), skip=()):
    """block4 のための型 A のブロッカー: (k, t, cell, 理由 または None)。k-2 が空き、k+2 .. q-1 が A に触れない (q =
    状態の格納、k+4 .. k+6)、その後 A が死んでいる、近くに跳びや ERAM の転送がない、k+1 に imm50 (写す)。"""
    out = []
    words = analysis_view(words, params)
    accesses = eram_accesses(words)
    jlist = jumps(words)
    for k, t, cell, q in state_sites(words):
        if k in skip:
            continue
        ld, a, b = words[k - 1], words[k], words[k + 1]
        why = None
        if not (k + 4 <= q <= k + 6):
            why = '状態の格納が k+4 .. k+6 にない'
        elif not (is_mac(ld) and replaces(ld, 'A') and ld & 0xff == 0x20 and (ld >> 8) & 0x7f == (cell + 1) & 0x7f):
            why = 'k-1 が A = R[s] * 1.0 でない'
        elif src_of(a) != 'A' or acc_of(a) != 'A' or not is_imm50(b) or acc_of(b) != 'A':
            why = 'k / k+1 が A の形のブロッカーでない'
        elif words[k - 2] != 0:
            why = 'k-2 が空いていない'
        elif (k - 2) in params:
            why = 'k-2 がパラメーターのスロット'
        elif any(touches(words[x], 'A') or is_jumpish(words[x]) or is_imm50(words[x]) for x in range(k + 2, q)):
            why = 'k+2 .. q-1 が A を使う'
        elif (k + 2) % 2 and ((k + 2) in params or is_imm50(words[k + 3])):
            why = 'k+2 を写せない'
        elif not dead_after(words, q + 1, 'A'):
            why = '格納の後で A を読む'
        elif any(k - 18 <= s_ <= k + 20 or k - 18 <= d <= k + 20 for s_, d in jlist):
            why = '近くに跳び'
        elif any(k - 2 <= p <= q for p in accesses):
            why = '中に ERAM の転送'
        out.append((k, t, cell, why))
    return out


def patch3(words, params=frozenset(), windows=None, protect=None, limit=None):
    """(新しい語 または None, 直した所, すべての所) を返す。ブロックは空いた尾に置く: まず遅延スロットの数に
    よらない block3 (状態の格納の後から入る)、次に block3 が届かないブロッカーに block4 (k-2 から入る、遅延スロット 2 つ)。
    尾に収まらないブロッカーは、プログラムに空きの語があれば、その場の直し (inplace3) を受ける。
    limit: 直すブロッカーをこの数までにする (この順で)。"""
    if protect is not None:                      # 古い呼び出し元: 両方に 1 つの集合
        params = protect
    img = [0] * BASE + list(words) + [0] * (LAST + 1 - BASE - len(words))
    stock = list(img)
    view = analysis_view(img, params)
    scratch = scratch_cells(img, params)
    sites = find_sites3(img, params, scratch=scratch, end=BASE + len(words))
    accesses = eram_accesses(view)
    cand = [x for x in sites if x[6] is None]
    if limit is not None:                        # tools/dsp/lsp_validate.py: 全部直すと無入力で揺れるときにブロッカーを減らす
        cand = cand[:limit]
    at = BASE + len(words)
    at += at % 2
    room = LAST + 1 - at - 4
    used = []
    for site in cand:
        n = 12 + (1 if site[7]['save'] is not None else 0) if any(u[4] == site[4] for u in used) else \
            len(block3(img, site[5], site[2], site[3], site[4], 0, site[7]['save']))
        n += n % 2
        if n > room:
            break
        used.append(site)
        room -= n
    # 入口の語を分け合うブロッカー: まとめた 1 つのブロックにし、ERAM の窓に対しても全体で確かめる
    groups = {}
    for site in used:
        groups.setdefault(site[4], []).append(site)
    for jj, grp in list(groups.items()):
        if len(grp) < 2:
            continue
        items = [(x[5], x[2], x[3], x[7]['save']) for x in grp]
        tat = at + 4                         # 尾のブロックが始まる所 (尾自身の跳びの後)
        trial = list(img) + [0] * 0x40
        blk = block3m(trial, items, jj, tat)
        trial[jj] = jmp_stock('always', tat)
        trial[tat:tat + len(blk)] = blk
        own = {tat + i for i, w in enumerate(blk) if not is_jumpish(w)}
        r = jj + 3 + ((jj + 3) % 2)
        req = fit_windows(img, trial, jj, r + 14, accesses, own)
        if req is None:
            used = [x for x in used if x not in grp[1:]]       # 最初のものを残し、まとめを落とす
            groups[jj] = grp[:1]
        else:
            groups[jj] = grp
            for x in grp:
                x[7]['ctrl_m'] = {i - tat: v for i, v in req.items()}
    taken = set()
    for site in used:
        j = site[4]
        taken |= {j, j + 1, j + 2, j + 3, j + 4}
    scratch = [f for f in scratch if f not in {x[7].get('save') for x in used}]
    # 残りに block4 (遅延スロット 2 つ)
    b4 = []
    for k, t, cell, why in find_sites4(img, params, skip={x[0] for x in used}):
        if why or room < BLOCK4 or not scratch or (k - 2) in taken or (limit is not None and len(used) + len(b4) >= limit):
            continue
        f = scratch[0]
        trial = list(stock) + [0] * 0x20
        trial[k - 2] = jmp_stock('always', FRAMEWORK)
        blk = block4(trial, k, t, cell, FRAMEWORK, f)
        trial[FRAMEWORK:FRAMEWORK + BLOCK4] = blk
        own = {FRAMEWORK + i for i, w in enumerate(blk) if not is_jumpish(w)}
        req = fit_windows(stock, trial, k - 2, k + 18, accesses, own, cases=((True, False), (True, True)))
        if req is None:
            continue
        b4.append((k, t, cell, f, {x - FRAMEWORK: v for x, v in req.items()}))
        scratch = scratch[1:]
        room -= BLOCK4
        taken |= set(range(k - 2, k + 7))
    inpl = []
    done = {x[0] for x in used} | {x[0] for x in b4}
    for site in [x for x in sites if x[0] not in done]:
        if limit is not None and len(used) + len(b4) + len(inpl) >= limit:
            break
        k, t, cell, q = site[:4]
        pl = inplace3(img, k, t, cell, q, taken, params, accesses)
        if pl:
            inpl.append((site, pl))
            taken |= {sl for sl, _ in pl} | {sl + 1 for sl, _ in pl}
            for sl, word in pl:
                img[sl] = word
    if not used and not b4 and not inpl:
        return None, [], sites
    if used or b4:
        img[at] = jmp_stock('always', FRAMEWORK)
        img[at + 1] = img[at + 2] = img[at + 3] = 0
        at += 4
        done_j = set()
        for k, t, cell, q, j, yc, _, extra in used:
            if j in done_j:
                continue
            grp = groups.get(j, [])
            if len(grp) > 1:
                blk = block3m(img, [(x[5], x[2], x[3], x[7]['save']) for x in grp], j, at, extra.get('ctrl_m'))
            else:
                blk = block3(img, yc, cell, q, j, at, extra['save'], extra['ctrl'])
            done_j.add(j)
            img[j] = jmp_stock('always', at)
            img[at:at + len(blk)] = blk
            at += len(blk) + len(blk) % 2
        for k, t, cell, f, cb in b4:
            img[k - 2] = jmp_stock('always', at)
            img[at:at + BLOCK4] = block4(img, k, t, cell, at, f, cb)
            at += BLOCK4
        assert at <= LAST + 1
    fixed = used + [(k, t, cell, k + 4, k - 2, f, 'block4', cb) for k, t, cell, f, cb in b4] + \
        [(k, t, cell, q, pl[0][0], (pl[0][1] >> 8) & 0x7f, 'inplace', {}) for (k, t, cell, q, _, _, _, _), pl in inpl]
    end = max(at, max([sl + 1 for _, pl in inpl for sl, _ in pl] + [BASE + len(words)]))
    return img[BASE:end], fixed, sites


def hand60(words):
    """Rhodes Multi (プログラム 60、第 85 回): 純正の最後の DC ブロッカー (L は状態 ring[4c] -> [4b]、y ring[7f]。R は ring[4e] ->
    [4d]、y ring[7e]、スロット 0x119〜0x127) が不感帯 (dead band) に止まり、その後のオートパンがその DC を L / R に振る。
    12 語の空いた窓がないので、終わりの出力の写し (0x162〜0x168: ring[77] <- R の出力、ring[79] <- L の出力、
    係数 0 の語) を空きの語の 2 つの格納にまとめ、直しを 0x163〜0x16f に置く: 純正の
    コードがもう状態 s を格納しているので、y < 0 のときだけ s + 2 を上書きする。y の符号はオート
    パンの出力の符号と同じ (利得 >= 0): A に L の出力、B に R の出力がある (B は書かれない)。純正の形だけを使う (jmp.nonneg A 0xc86e、
    jmp.nonneg B 0xd06e, A = 2, A += R[x] * 1.0, R[x] <- A).
    実機の決まり (第 85 回、tools/firmware/sc8850_lspdump.py で読み戻した): 条件つきの跳びは遅延スロットが 1 つ
    (跳びの語の次の語) で、跳びの語そのものが A を書く (A = src * 跳び先のバイト)。なので跳びの後のものは
    跳びより前の A に頼ってはならない。遅延スロットが 2 つでも同じ結果 (余分な語が A に足すのは、格納が
    跳ばれる道の上だけ):
        160  R[79] <- A (L の出力)       162  R[77] <- B (R の出力)
        163  jmp.nonneg A (L の出力) -> 16a      164  A = 2 (遅延スロット)
        165  A += R[4b]   166  -   167  -     168  R[4b] <- A (s + 2、跳ばない: y < 0)   169  -
        16a  jmp.nonneg B (R の出力) -> 170      16b  A = 2 (遅延スロット)
        16c  A += R[4d]   16d  -   16e  -     16f  R[4d] <- A (s + 2)                     170  枠組み"""
    img = [0] * (LAST + 1)
    img[BASE:BASE + len(words)] = words
    assert BASE + len(words) - 1 == 0x168 and img[0x160] == 0 and img[0x167] == 0
    assert img[0x162:0x169] == [0x20fe00, 0x00ca20, 0x20ff00, 0x00c920, 0x087700, 0, 0x087900]
    patch = {0x160: 0x087900, 0x162: 0x107700,
             0x163: jmp_stock('nonneg', 0x16a), 0x164: 0x200102, 0x165: 0x00cb20, 0x166: 0, 0x167: 0, 0x168: 0x084b00,
             0x169: 0, 0x16a: 0xd06e00 | (FRAMEWORK + 0x80) // 2, 0x16b: 0x200102, 0x16c: 0x00cd20, 0x16d: 0, 0x16e: 0,
             0x16f: 0x084d00}
    for sl, w in patch.items():
        img[sl] = w
    return img[BASE:LAST + 1]


def hand57(words):
    """Cl.Gt.Multi2 (プログラム 57、第 87 回): 入力の DC ブロッカー (状態 ring[07] -> [06] を 0x019 で格納、y ring[1c] を
    0x015 で格納) が不感帯に止まり、その後のコンプレッサー / ワウ / コーラス / ディレイがその DC を動かし続ける。これだけを直すと
    XP が取り除く一定の DC だけが残る (ディレイ自身のブロッカーはそのままでよい)。語は動かせない (至る所が
    パラメーターのスロットで、種類の更新の関数が直に書いた番地で書く) ので、直しはパスの終わりに、
    格納済みの y と状態から (どちらも 0x019 の後で書き換えられない)、詰め物 0x169 と空いた尾で走らせる (A は
    純正の L の出力の格納がその履歴を読んだ後に空き、B は R の出力の格納の後に空く):
        168  R[79] <- A (純正)        169  A = R[1c] (y)          16a  R[77] <- B (純正)
        16b  B = 2                     16c  B += R[06] (s + L)     16d  jmp.nonneg A (y) -> 170 (枠組み)
        16e  - (遅延スロット)            16f  R[06] <- B (s + L + 2、y < 0 のときだけ)
    実機の決まり (第 85 回): 遅延スロットは 1 つ、跳びの語が A を書く (ここではその後で A を使わない)。"""
    img = [0] * (LAST + 1)
    img[BASE:BASE + len(words)] = words
    assert BASE + len(words) - 1 == 0x16a and img[0x169] == 0
    assert img[0x168] == 0x087900 and img[0x16a] == 0x107700 and img[0x019] == 0x080600 and img[0x015] == 0x081cff
    patch = {0x169: 0x209c20, 0x16b: 0x600102, 0x16c: 0x408620, 0x16d: jmp_stock('nonneg', FRAMEWORK), 0x16e: 0,
             0x16f: 0x100600}
    for sl, w in patch.items():
        img[sl] = w
    return img[BASE:LAST + 1]


def sign_fix(img, ycell, scell, acc, a, e, f, i, e2=None, k=2):
    """跳びを使わない DC ブロッカーの直し (第 89 回)。プログラムの途中の空きの語で、アキュムレーター acc が
    a から i - 3 まで使われていない所に置ける (跳びの形は空いた尾でしか使えない):
        a    acc = R[y] * 0                 a+1  acc += R[y] の下位バイト 1 (t = floor(y / 32768))
        e    R[75] <- acc; acc = R[75] / 128 (floor: t / 128 = floor(y / 2^22)、-2^22 <= y < 0 なら -1、ほかは 0)
        e2   R[75] <- acc; acc = R[75] * -2 (ring[75] は各プログラムの、読む前に書く作業用。e >= a + 4、e2 >= e + 3)
        f    acc += R[s]                    i    R[s] <- acc (y < 0 かつ |y| < 2^22 なら s + 2。i >= f + 3)
    k (1〜4、既定 2) は y < 0 のときに足す量 (共振する部分の状態にはブロッカーより多く要る)。
    e2 がないと * -2 は e に置かれ、直しは -2 floor(y / 32768) になる: すると演奏中に |y| とともに大きくなる (-56 dB の
    差)。e2 があれば理想の直しになる (tools/dsp/lsp_signfix.py FORM=2)。使う語の ERAM の番地の桁は
    残す。a + 1 は ERAM の窓の中にあってはならず、その次のプログラムの語は即値を使ってはならない (下位バイトの語の
    直後の即値は、実機では 0 を足す)"""
    used = (a, a + 1, e, f, i) + (() if e2 is None else (e2,))
    assert all(img[x] & 0xf8ffff == 0 for x in used) and img[a + 1] == 0
    assert a + 4 <= e < f and i >= f + 3 and (e2 is None or e + 3 <= e2 < f)
    bb, st = (0x40, 0x10) if acc == 'B' else (0, 0x08)
    img[a] |= (0x20 | bb) << 16 | (0x80 | ycell) << 8
    img[a + 1] = (0xc0 | 0x20 * (acc == 'B')) << 16 | 0x5001
    if e2 is not None:
        img[e] |= (0x20 | bb | st) << 16 | 0x7501
        e = e2
    img[e] |= (0x20 | bb | st) << 16 | 0xf500 | (-32 * k) & 0xff      # * -k (シフト 5。k = 1〜4)
    img[f] |= bb << 16 | (0x80 | scell) << 8 | 0x20
    img[i] |= st << 16 | scell << 8
    return img


def add_const(img, cell, k, acc, a, i):
    """プログラムが格納した後に R[cell] += k (第 89 回): a で acc = R[cell]、a + 1 で acc += k (即値)、i で R[cell] <- acc
    (i >= a + 4。a + 2 から i - 3 までプログラムは acc を使わない)。帰還のあるフィルターの、無入力で張り付いた状態 (floor の
    丸め: リミットサイクル / limit cycle か、0 より下の不感帯) を小さな正の値に動かし、ERAM の書き込みがそれを 0 に切り捨てる (16
    刻み)。即値は下位バイトの語 (50 / d0) の直後に置いてはならない: そこでは実機で 0 を足す (第 89 回、
    lspprobe の組 17)。フィルターの和の中に 1 語の偏りを入れても何も起きなかったのはこのため。"""
    assert all(img[x] & 0xf8ffff == 0 for x in (a, a + 1, i)) and i >= a + 4
    assert not (img[a - 1] >> 16 & 0xd8 == 0xc0 and img[a - 1] >> 8 & 0x3f == 0x10)
    bb, st = (0x40, 0x10) if acc == 'B' else (0, 0x08)
    img[a] |= (0x20 | bb) << 16 | (0x80 | cell) << 8 | 0x20
    img[a + 1] |= bb << 16 | 0x0100 | k
    img[i] |= st << 16 | cell << 8
    return img


def hand43(words):
    """OD / Rotary (プログラム 43、第 87 / 89 回): 入力の DC ブロッカーが 2 つとも不感帯に止まり、オーバードライブが
    その DC を持ち上げる: R (状態 ring[06] -> [05] を 0x021 で格納、y / 2 を 0x022 で ring[0d] へ) と L (状態 ring[08] ->
    [07] を 0x015 で格納、y を 0x011 で ring[20] へ)。第 87 回は R だけを直し (空いた尾への跳び)、
    実機に小さな残りが残った。尾には 2 つ分の場所がないので、どちらもプログラムの途中で sign_fix を使う
    (lsp_signfix.py。Python の模型は理想の直しと等しい)。"""
    img = [0] * (LAST + 1)
    img[BASE:BASE + len(words)] = words
    assert BASE + len(words) - 1 == 0x16c and img[0x16c] == 0x087700
    assert img[0x021] == 0x080500 and img[0x022] == 0x300d76 and img[0x015] == 0x080700 and img[0x011] == 0x0820ff
    sign_fix(img, 0x0d, 0x05, 'A', 0x87, 0x8b, 0x90, 0x93, e2=0x8f)
    sign_fix(img, 0x20, 0x07, 'A', 0xd9, 0xdd, 0xe1, 0xe4, e2=0xe0)
    add_const(img, 0x0f, 4, 'A', 0x6e, 0x72)       # ロータリーの入力の 2 次のフィルター (0x022〜0x02b、y を ring[0f] へ)
    add_const(img, 0x13, 2, 'A', 0x9b, 0x9f)       # 512 ms の線の前のローパス (0x032〜0x037、ring[13])
    return img[BASE:LAST + 1]


def hand63(words):
    """PH / Rotary (プログラム 63、第 87 / 89 回): 入力の DC ブロッカー (状態 ring[11] -> [10] を 0x015 で格納、y / 2
    を 0x016 で ring[16] へ) とロータリーの部分のもの (状態 ring[33] -> [32] を 0x113 で格納、y を 0x10e で ring[76]
    へ) が、どちらも不感帯で止まる。第 87 回は入力のものだけを直し (尾で)、実機には、ロータリーの約 220 サンプルの
    遅延を回る小さな残りが残った。どちらもプログラムの途中で sign_fix を使う (lsp_signfix.py)。"""
    img = [0] * (LAST + 1)
    img[BASE:BASE + len(words)] = words
    assert BASE + len(words) - 1 == 0x168 and img[0x168] == 0x087700
    assert img[0x015] == 0x081000 and img[0x016] == 0x301676 and img[0x113] == 0x103200 and img[0x10e] == 0x4876ff
    sign_fix(img, 0x16, 0x10, 'A', 0x4a, 0x4f, 0x56, 0x59, e2=0x53)
    sign_fix(img, 0x76, 0x32, 'B', 0x116, 0x11a, 0x120, 0x123, e2=0x11f)
    add_const(img, 0x18, 4, 'A', 0x5a, 0x5e)       # 入力のブロッカーの後の 2 次のフィルター (0x016〜0x01f、ring[18])
    add_const(img, 0x1c, 2, 'A', 0x5c, 0x60)       # 512 ms の線の前のローパス (0x026〜0x02b、ring[1c])
    return img[BASE:LAST + 1]


def tail_fix(img, at, ycell, scell):
    """パスの終わりの直しを、'at' に 6 語で置く (偶数。そこでは A と B が空き、跳びは at + 6 に着く):
        A = R[y]; B = 2; B += R[s]; jmp.nonneg A -> at + 6; - (遅延スロット); R[s] <- B (s + 2、y < 0 のときだけ)
    y と s は、ブロッカーが格納した所からパスの終わりまで値を保たなければならない"""
    assert at % 2 == 0 and all(img[x] == 0 for x in range(at, at + 6))
    img[at:at + 6] = [0x200020 | ((0x80 | ycell) << 8), 0x600102, 0x400020 | ((0x80 | scell) << 8),
                      jmp_stock('nonneg', at + 6), 0, 0x100000 | (scell << 8)]
    return img


def hand62(words):
    """Rotary Multi (プログラム 62、第 87 回): ロータリーの部分の DC ブロッカー (状態 ring[08] -> [07] を 0x070 で格納、y
    を 0x06c で B から ring[20] へ) が不感帯に止まる (入力のものは影響しない: XPTRACE_LSP_FIXCELLS)。
    プログラムは 0x15b で終わる。直しは空いた尾に置く (0x15c に tail_fix)。"""
    img = [0] * (LAST + 1)
    img[BASE:BASE + len(words)] = words
    assert BASE + len(words) - 1 == 0x15b and img[0x070] == 0x080700 and img[0x06c] == 0x1020ff
    return tail_fix(img, 0x15c, 0x20, 0x07)[BASE:LAST + 1]


def sign_fixes(img, spec):
    """lsp_signfix.py の PRE の書き方による複数の sign_fix: "y,s,X,a,e,f,i,e2[,k];..." (16 進、k は 10 進)、この順で"""
    for item in spec.split(';'):
        q = item.split(',')
        y, sc, acc = int(q[0], 16), int(q[1], 16), q[2]
        a, e, f, i, e2 = (int(x, 16) for x in q[3:8])
        sign_fix(img, y, sc, acc, a, e, f, i, e2=e2, k=int(q[8]) if len(q) > 8 else 2)
    return img


def hand4(words):
    """Distortion (プログラム 4、第 89 回): 入力の DC ブロッカー (状態 ring[07] -> [06] を 0x019 で格納、y を 0x015 で ring[10] へ)
    とその後の 2 つのフィルターが、無入力で 0 より下で止まる (floor の丸めの不感帯): ハイパス
    (y = 0.94 (x - x1) + 0.875 y1、ring[11]、-7 で張り付く) とローパス (0.73、ring[13]、-11 で張り付く)。ディストーションの
    x2400 の利得で、それが一定の残りになる (実機 rms 72、エミュ 73.5)。3 つすべてに「負なら s += 2」を
    当てると (フィルターの状態はそれ自身の出力のセル)、どのセルも 0 になる (エミュ、XPTRACE_LSP_FIXCELLS +
    lsptrack)。配置は lsp_signfix.py FORM=2 から、つなげて。"""
    img = [0] * (LAST + 1)
    img[BASE:BASE + len(words)] = words
    assert img[0x019] == 0x080600 and img[0x015] == 0x0810ff and img[0x01f] == 0x08117f and img[0x025] == 0x28934c
    sign_fixes(img, '10,06,A,99,9d,a1,a4,a0;11,11,A,a2,a6,aa,ad,a9;13,13,A,a7,ab,af,b2,ae;'
                    '25,25,A,b0,b4,b8,bb,b7,4;'        # + 97 Hz のピーキング EQ の状態 (ring[25]、+4: そのリミットサイクル)
                    '25,25,A,bc,c0,c4,c7,c3,4')        # 2026-10-20: 同じものをもう一度 (合わせて +8、hand42 を参照)
    return img[BASE:LAST + 1]


def hand42(words):
    """OD1 / OD2 (プログラム 42、第 89 回): 両方のチャンネルを Distortion (hand4) と同じように。R (OD2): ブロッカー (状態 ring[09] -> [08]、
    y ring[15])、ハイパス ring[16]、ローパス ring[18]。L (OD1): ブロッカー (ring[07] -> [06]、y ring[0a])、ハイパス
    ring[0b]、2 つ目のハイパス ring[0c]、ローパス ring[0d]。R のブロッカーだけを直すと、R のフィルターが -7 / -11 に残った
    (実機の R の rms 84)。7 つすべてでどのセルも 0 になる (エミュ)。配置は lsp_signfix.py FORM=2 から、つなげて。
    2026-10-20 (WYED-M_k.mid を 0:56 で止めた、Build 0082): 実機では R のピーキング EQ (y = 0.950 x - 1.849 x1 + 0.904 x2
    + 1.849 y1 - 0.854 y2、ring[4e]〜[52]) が約 -124 で 16 サンプルのリミットサイクルに留まった (出力に 157 LSB の
    2 kHz の矩形波): そこでのその語の floor の偏りは 1 サンプルあたり約 -4.7 で +4 より大きいので、y は 0 を越えなかった (エミュの
    偏りはもっと小さく、0 に届いた)。同じ直しを空いた尾にもう一度置くと (合わせて +8。張り付いた機械に動かしたまま
    書き込んだ)、L と R が 0.5 秒のうちにちょうど 0 になった。L の EQ (ring[25]) にも 2 つ目を当てる。"""
    img = [0] * (LAST + 1)
    img[BASE:BASE + len(words)] = words
    assert img[0x015] == 0x080600 and img[0x097] == 0x080800 and img[0x09d] == 0x08167f and img[0x0a3] == 0x28984c
    sign_fixes(img, '15,08,A,10b,110,114,118,113;16,16,A,11b,11f,123,126,122;18,18,A,11d,121,125,128,124;'
                    '0a,06,A,129,12d,131,134,130;0b,0b,A,12b,12f,133,136,132;0c,0c,A,137,13b,13f,142,13e;'
                    '0d,0d,A,139,13d,141,144,140;'
                    '25,25,A,145,149,14d,150,14c,4;50,50,A,147,14b,14f,152,14e,4;'   # + 両方のピーキング EQ の状態 (+4)
                    '50,50,A,153,157,15b,15e,15a,4;25,25,A,15f,163,167,16a,166,4')   # 2026-10-20: 同じものをもう一度 (+8)
    return img[BASE:LAST + 1]


def hand55(words):
    """GTR Multi 3 (プログラム 55、第 90 回): その OD の部分は Distortion (hand4) と同じ: 入力の DC ブロッカー (状態 ring[07]、
    y ring[41])、ハイパス (ring[42])、ローパス (ring[44]) が 0 より下で止まり、トーンのフィルター (t1 ring[47]) が
    -25 / -106 で止まる。Distortion と違い、その DC はさらに ERAM へ進み (LFO で動かすタップのコーラス / フランジャーと
    672 ms のディレイ)、切り捨てられた ERAM の語と動くタップがそれを終わらない揺れに変える (実機 rms 57、
    種 0。エミュはほかの値で止まり、無音のままだった)。トーンのフィルターの 2 つ目のセル (ring[49]) は場所が
    見つからなかった。配置は lsp_signfix.py FORM=2 から、つなげて。
    第 91 回: 実機に残ったもの (rms 55、和音の音程の音) は 5121 サンプルごとに繰り返す = 種類が置くとおりの
    遅延線 (0x167 が ERAM 16384 に書き、0x164 が 21504 で読む: 160 ms)。その帰還は ERAM の -16 / -17 刻みの
    凍った模様を保つ。OD の後の 2 つの DC ブロッカーが 0 より下で止まるため: コーラスの前のもの
    (状態 ring[09] を 0x103 で B から格納、y は ring[75]) とディレイの帰還の中のもの (状態 ring[0b] を
    0x165 で格納): 両方からの DC が切り捨てられた ERAM の語を回る。両方の状態を直すと (負なら +2)、
    線は代わりに一定の 1 刻みに留まる (模型、エミュの無入力の状態から)。格納の後に場所がないので、どちらの
    直しも次のパスの早い所で ring[0a] / ring[0c] に置く。0x0f9 / 0x15c での最初の読みより前
    (lsp_signfix.py ORACLE=09,09 / 0b,0b)。2 つ目の状態変数フィルター (ring[3e] / ring[40]: 模型では -60 の蹴りが
    約 525 Hz で鳴り続ける) を先に試したが (Build 0059): 実機で 12 のうち 9 が残り、良くならず、外した。"""
    img = [0] * (LAST + 1)
    img[BASE:BASE + len(words)] = words
    assert img[0x06d] == 0x4841ff and img[0x078] == 0x100700 and img[0x074] == 0x08427f and img[0x07a] == 0x28c450
    sign_fixes(img, '41,07,A,112,116,11a,11d,119;42,42,A,13e,142,146,149,145;44,44,B,7b,7f,84,87,82;'
                    '47,47,B,132,137,141,144,13a;0a,0a,A,0f,13,17,1a,16;0c,0c,B,23,27,35,38,34')
    return img[BASE:LAST + 1]


def hand26(words):
    """Gate Reverb (プログラム 26、第 90 回): 入力の DC ブロッカー (状態 ring[08] -> ring[07] を 0x01a で格納) は出力を
    じかに ERAM へ書き (0x014)、y は作業用の ring[75] にしか残さない。0 より下で止まり (リング全体が
    -228 ほどで埋まる)、リバーブがそれを残りに変える (エミュで 12 の刺激のうち 6、実機で 2 のうち 1)。
    入力が無音なら y は状態と等しいので、「状態 < 0 なら状態 += 2」(y のセル = 状態のセル): どのセルも 0、
    12 の刺激すべてで無音 (エミュ、XPTRACE_LSP_FIXCELLS 07:07)。配置は lsp_signfix.py FORM=2 から。"""
    img = [0] * (LAST + 1)
    img[BASE:BASE + len(words)] = words
    assert img[0x01a] == 0x0a0700 and img[0x011] == 0x008820 and img[0x017] == 0x008820
    sign_fixes(img, '07,07,A,129,12d,131,134,130')
    return img[BASE:LAST + 1]


def hand20(words):
    """3 Tap Delay (プログラム 20、第 90 回): Gate Reverb (hand26) と同じく、入力の DC ブロッカー (状態 ring[08] -> ring[07]
    を 0x01c で格納) は ERAM へ書き (0x016)、y は作業用にしか残さない。ディレイの帰還 (ring[0c] * 0.31) が
    その入力に足される。「状態 < 0 なら状態 += 2」。エミュ: 12 の刺激すべてで出力は無音 (前は 6)、
    -16 の ERAM の底は中でまだ回る。実機では前は 11 の刺激のうち 3 で残りがあった。"""
    img = [0] * (LAST + 1)
    img[BASE:BASE + len(words)] = words
    assert img[0x01c] == 0x0a0700 and img[0x011] == 0x208820 and img[0x019] == 0x028820
    sign_fixes(img, '07,07,A,57,5b,5f,62,5e')
    return img[BASE:LAST + 1]


def hand25(words):
    """Reverb (プログラム 25、第 90 回): Gate Reverb (hand26) と同じく、入力の DC ブロッカー (状態 ring[08] -> ring[07] を
    0x018 で格納) は y を作業用にしか残さない。「状態 < 0 なら状態 += 2」。前: エミュで 12 の刺激のうち 8、実機で 12 のうち 7
    でまばらな残り (1 サンプルだけで最大 102)。後: エミュで 12 のうち 12 が無音。"""
    img = [0] * (LAST + 1)
    img[BASE:BASE + len(words)] = words
    assert img[0x018] == 0x080700 and img[0x010] == 0x008820 and img[0x015] == 0x008820
    sign_fixes(img, '07,07,A,10d,111,115,118,114')
    return img[BASE:LAST + 1]


def hand21(words):
    """4 Tap Delay (プログラム 21、第 90 回): 3 Tap Delay (hand20) と同じく、入力の DC ブロッカー (状態 ring[08] -> ring[07]
    を 0x01c で格納) は ERAM へ書き、y は作業用にしか残さない。「状態 < 0 なら状態 += 2」。実機では
    刺激 1 で残りがあった (Build 0056)。"""
    img = [0] * (LAST + 1)
    img[BASE:BASE + len(words)] = words
    assert img[0x01c] & 0xf8ffff == 0x080700
    sign_fixes(img, '07,07,A,6b,6f,73,76,72')
    return img[BASE:LAST + 1]


OD_DS_FAMILY_A = ('10,06,A,b8,bc,c0,c3,bf;11,11,A,fa,fe,102,105,101;13,13,A,127,12b,12f,132,12e;'
                  '25,25,A,129,12d,131,134,130,4')             # プログラム 27 / 28 / 30 / 31 (-> Chorus / Flanger)
OD_DS_FAMILY_B = ('10,06,A,da,de,e2,e5,e1;11,11,A,dc,e0,e4,e7,e3;13,13,A,e8,ec,f0,f3,ef;'
                  '25,25,A,ea,ee,f2,f5,f1,4')                  # プログラム 29 / 32 (-> Delay)
# DS -> Delay (プログラム 32、第 91 回): 250 ms のディレイの帰還の中のブロッカー (状態 ring[08] を 0x0a1 で格納、y は
# ring[76]) が遅延線を切り捨ての 1 刻み (-16 / -17) に留める。実機はそれを 250 ms の模様として残した (刺激 4、
# rms 56、Build 0061)。「y < 0 なら状態 += 2」(模型、エミュの無入力の状態から: 線は 0 になる)
DS_DELAY = OD_DS_FAMILY_B + ';76,08,A,f6,fa,fe,101,fd'


def hand_od_ds(spec):
    """OD -> Chorus / Flanger / Delay と DS -> Chorus / Flanger / Delay (プログラム 27〜32、第 90 回): 前段は
    Distortion (hand4) と同じで、リングのセルも同じ (ブロッカーの y ring[10] / 状態 ring[06]、ハイパス ring[11]、ローパス
    ring[13]、97 Hz のピーキング EQ ring[25])。同じ 4 つの直し。直さないと、張り付いた DC がコーラス /
    フランジャーの LFO やディレイに入る (実機の残りは OD -> Chorus / Flanger と DS -> Flanger の刺激 1、エミュは
    DS -> Delay で 12 のうち 2)。配置はプログラム 27 / 32 での lsp_signfix.py FORM=2 から。空きとパラメーターの配置を
    確かめ、プログラムごとに模型を理想と比べた。"""
    def fix(words):
        img = [0] * (LAST + 1)
        img[BASE:BASE + len(words)] = words
        assert img[0x015] == 0x0810ff and img[0x019] == 0x080600 and img[0x01f] & 0xffff00 == 0x081100 and img[0x07a] & 0xffff00 == 0x28a500
        sign_fixes(img, spec)
        return img[BASE:LAST + 1]
    return fix


def hand36(words):
    """Chorus -> Delay (プログラム 36、第 91 回): 実機に 250 ms の模様が残った (12 の刺激のうち 5、rms 52〜59、Build
    0061): 遅延線 (0x093 が ERAM 16384 に書き、0x0a0 が 24384 で読む) が切り捨ての -14 .. -17 刻みを保つ。
    もとは入力の DC ブロッカー (状態 ring[07] を 0x019 で格納) とディレイの帰還の中のブロッカー (状態 ring[09]
    を 0x092 で格納、y は ring[76]) で、どちらも 0 より下で止まる。入力のものに「< 0 なら状態 += 2」、帰還のものに
    「y < 0 なら状態 += 1」で、模型では線が 0 になる (エミュの無入力の状態から)。どちらも空いた尾に置く。"""
    img = [0] * (LAST + 1)
    img[BASE:BASE + len(words)] = words
    assert BASE + len(words) - 1 == 0x0ca and img[0x019] & 0xffff00 == 0x080700 and img[0x092] & 0xffff00 == 0x080900
    sign_fixes(img, '07,07,A,cb,cf,d3,d6,d2;76,09,A,d7,db,df,e2,de,1')
    return img[BASE:LAST + 1]


def hand61(words):
    """Keyboard Multi (プログラム 61、第 91 回): 実機に 100 ms の模様が残った (12 の刺激のうち 2、rms 30〜33、Build 0061):
    ディレイ (0x162 が ERAM 16384 に書き、0x160 が 19584 で読む) が切り捨ての -12 .. -14 刻みを保つ。その帰還の DC
    ブロッカー (状態 ring[0d] を 0x161 で格納、0x158 / 0x15c で ring[0e] として読む。y は作業用の ring[75] にだけあり、その後
    0x15f から 0x169 まで B にある) は、状態が負でないまま y が 0 より下にあるので、状態の符号で直しても何も起きない。
    「y < 0 なら状態 += 1」で線は一定の 1 刻みに留まる (模型、エミュの無入力の状態から)。プログラムは
    0x16e で終わり、格納の後に場所がない: 空いた 0x167 で B (= y) を空きの ring[44] に写し、直しは
    次のパスの早い所で ring[45] / ring[0e] に置く (lsp_signfix.py EXTRA=167:104400 ORACLE=44,0d K=1)。"""
    img = [0] * (LAST + 1)
    img[BASE:BASE + len(words)] = words
    assert img[0x15f] == 0x64f520 and img[0x161] == 0x080d00 and img[0x16a] == 0x607e7f and img[0x167] == 0
    img[0x167] |= 0x104400                         # ring[44] <- B (y)
    sign_fixes(img, '45,0e,A,0a,0e,12,15,11,1')
    return img[BASE:LAST + 1]


def hand49(words):
    """3D Delay (プログラム 49、第 90 / 91 回): 入力の DC ブロッカーがディレイの帰還の中にある (ring[0a] * 0.31 が
    その入力に足される。状態 ring[06] -> ring[05] を 0x019 で格納、y も 0x020 で ring[07] に格納し、それが
    0x023 の ERAM の書き込みへ行く。その書き込みは ERAM 全体をなめるので、ERAM 全体が、-258 近くで張り付いた y の
    切り捨ての -15 / -16 / -17 刻みで埋まる)。第 90 回は「状態 < 0 なら状態 += 2」を試した (Build 0058): 実機で変化なし
    (12 のうち 2 が残り、なしと同じ)。第 91 回: すると状態は 0 で止まり、y はまだ少し 0 より下 (ERAM はずっと -16)。
    「y < 0 なら状態 += 1」(エミュの理想 05:07:1) で、12 の刺激すべてが無音になり、そのうち 5 では中で何も動かない
    (量 2 では 12 のうち 4 が残る。0 のまわりの揺らし / dithering が粗すぎる)。語は第 90 回と同じ、y = ring[07]、k = 1。"""
    img = [0] * (LAST + 1)
    img[BASE:BASE + len(words)] = words
    assert img[0x019] == 0x080500 and img[0x010] & 0xf8ffff == 0x208620 and img[0x020] == 0x28077f
    sign_fixes(img, '07,05,A,ad,b1,b5,b8,b4,1')
    return img[BASE:LAST + 1]


HAND = {4: hand4, 20: hand20, 21: hand21, 27: hand_od_ds(OD_DS_FAMILY_A), 28: hand_od_ds(OD_DS_FAMILY_A),
        29: hand_od_ds(OD_DS_FAMILY_B), 30: hand_od_ds(OD_DS_FAMILY_A), 31: hand_od_ds(OD_DS_FAMILY_A), 32: hand_od_ds(DS_DELAY), 36: hand36, 25: hand25, 26: hand26, 42: hand42, 55: hand55, 60: hand60, 57: hand57, 43: hand43, 63: hand63, 62: hand62, 49: hand49, 61: hand61}
