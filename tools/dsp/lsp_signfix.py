"""跳びを使わない DC ブロッカーの直しの探索 (第 89 回): 「y < 0 なら s += 2」を跳びなしで行い、アキュムレーター X が
空いている所ならどこにでも置けるようにする (跳びの形は空いた尾でしか使えず、そこには 2 つ入らない):
    a    X = R[y] * 0                      (置き換え。下の下位バイトの語は、これを通して R[y] を読む)
    a+1  X += R[y] の下位バイト 1           (c050 01: floor(y / 32768) = -32768 <= y < 0 なら -1、y < 32768 ならほかは 0)
    e    R[75] <- X; X = R[75] * -2        (ring[75] は各プログラムの、読む前に書く作業用。e >= a + 4)
    f    X += R[s]                         (ブロッカーが s を格納した後)
    i    R[s] <- X                         (s - 2 floor(y / 32768); i >= f + 3)
FORM=2 (環境変数): 2 つ目の floor、e2 R[75] <- X; X = R[75] * 1/128 を e と * -2 (いまは e3 >= e2 + 3 にある) の間に置く。すると
直しは s - 2 floor(y / 2^22) = |y| < 2^22 ならちょうど +2 / 0 (floor 1 つの形は演奏中にもっと漏れる: -56 dB)。
実機の危険を避ける (第 89 回): 即値の被演算子を持つ MUL lo の直後に被演算子の語を置かない。下位バイトの語の
直後にプログラムの即値を置かない。
判定: Python の模型と、純正 + 同じ直しをパスの終わりに当てたもの (理想) が、ぴったり等しいこと。
    使い方: lsp_signfix.py PROG Y S FROM [SPAN]          環境変数 PRE="y,s,X,a,e,f,i[,e2];..." (16 進): もう置いた直し
    環境変数 MAXFOUND (0 = すべて)、JOBS、ORACLE="y,s" (16 進): 理想の直しのセルが語のものと違うとき (第 91 回:
    次のパスの早い所、最初の読みより前に直した状態は、1 パス前にそれを格納したセルのパスの終わりの直しと
    等しい: 語は R[3e]、理想は R[3d])、EXTRA="pc:word;..." (16 進): 先にプログラムへ OR する語""" 
import os
import random
import sys
import time

sys.path.insert(0, 'tools')
import toolpath  # noqa: E402,F401
sys.path.insert(0, 'tools/custom')
sys.path.insert(0, 'tools/dsp')
import lsp_blockfix as B  # noqa: E402
from lsp_sim import Lsp, decode  # noqa: E402

n = int(sys.argv[1]); yc = int(sys.argv[2], 16); sc = int(sys.argv[3], 16); lo = int(sys.argv[4], 16)
SPAN = int(sys.argv[5]) if len(sys.argv) > 5 else 24
nn, name, w = [p for p in B.programs() if p[0] == n][0]
base = [0] * (B.LAST + 1)
base[B.BASE:B.BASE + len(w)] = w
prot = B.protected(n)
win = set(k for x in B.eram_accesses(base) for k in range(x - 13, x + 1))
zero = lambda x: (x & 0xf8ffff) == 0
fw = B.framework()


FORM = int(os.environ.get('FORM', '1'))
K = int(os.environ.get('K', '2'))            # y < 0 のときに足す量 (1-4)


def place(p, y, s, X, a, e, f, i, e2=None, k=None):
    k = K if k is None else k
    dig = lambda pc: p[pc] & 0x070000
    bb = 0x40 if X == 'B' else 0
    st = (0x10 if X == 'B' else 0x08)
    p[a] = dig(a) | (0x20 | bb) << 16 | (0x80 | y) << 8                  # X = R[y] * 0 (置き換え)
    p[a + 1] = (0xe0 if X == 'B' else 0xc0) << 16 | 0x5001               # X += 下位バイト 1
    if e2 is not None:
        p[e] = dig(e) | (0x20 | bb | st) << 16 | 0x7501                  # R[75] <- X; X = R[75] * 1 >> 7 (floor / 128)
        e = e2
    p[e] = dig(e) | (0x20 | bb | st) << 16 | 0xf500 | (-32 * k) & 0xff   # R[75] <- X; X = R[75] * -32k >> 5
    p[f] = dig(f) | bb << 16 | (0x80 | s) << 8 | 0x20                    # X += R[s] * 1.0
    p[i] = dig(i) | (0x10 if X == 'B' else 0x08) << 16 | s << 8          # R[s] <- X
    return p


img = list(base)
for item in filter(None, os.environ.get('PRE', '').split(';')):     # "y,s,X,a,e,f,i[,e2]" はもう置いたもの、間は ';'
    q = item.split(',')
    img = place(img, *((int(q[0], 16), int(q[1], 16), q[2]) + tuple(int(x, 16) for x in q[3:8])),
                k=int(q[8]) if len(q) > 8 else 2)
for item in filter(None, os.environ.get('EXTRA', '').split(';')):   # "pc:word" (16 進) を先に OR する (第 91 回: y の写しを
    pc, word = (int(x, 16) for x in item.split(':'))                # 空きのセルに残し、次のパスで直すため)
    img[pc] |= word
free = [pc for pc in range(lo, B.LAST + 1) if zero(img[pc]) and pc not in prot]
fs = set(free)


def writes(x, acc):
    if zero(x):
        return False
    d = decode(x & 0xffffff)
    if d.op == 'sp':
        return bool(d.writes or d.slot in (0x0d, 0x0e, 0x0f)) and d.accB == (acc == 'B')
    return d.writes and d.accB == (acc == 'B')


def hazard(pc):           # pc の被演算子の語は、取っておかれた被演算子を読んでしまう (直前に即値の MUL lo)
    d = decode(img[pc - 1] & 0xffffff)
    return d.op == 'mul' and d.mlow and bool(d.imm)


def imm_after(pc):        # こちらの下位バイトの語の次のプログラムの語が即値を使う (0 を足してしまう)
    if pc >= len(img):
        return False
    d = decode(img[pc] & 0xffffff)
    return d.op in ('mac', 'mul') and bool(d.imm) and not d.zero


# 静的なふるい分け (第 91 回): 遅いのは候補ごとの模型の実行で、ほとんどの候補は語だけから読み取れる形で
# プログラムを壊す。プログラムがアキュムレーター X を読むと、q - 1 (q での足し込み) か q - 3 (src: 格納 / 特殊命令、
# パイプライン) の時点の値を取る。その時点までの X の最後の書き込みが、プログラムの語でなく直しの語
# (a、a + 1、e、e2、f) のとき、ちょうど誤る。ring[75] も同じ: プログラムがそれを読むと (同じ語での自前の格納なしに)、
# その前の最後の格納が直しのもの (e、e2) のとき誤る。プログラムの語の書き込みは前からの累積の配列なので、
# 候補 1 つは数回の引き当てで済む。判定はあくまで模型。
N = len(img)
dec = [decode(x & 0xffffff) if not zero(x) else None for x in img]
LASTW, READS, NEXTW = {}, {}, {}
for X in ('A', 'B'):
    lw, n = [-1] * N, -1
    for k in range(N):
        if writes(img[k], X):
            n = k
        lw[k] = n
    LASTW[X] = lw                                       # k 以前のプログラムの X の最後の書き込み
    rd = []
    for q, d in enumerate(dec):
        if d is None:
            continue
        if writes(img[q], X) and not d.replace:
            rd.append(q - 1)
        if d.src == X or (X == 'A' and d.src == 'R'):
            rd.append(q - 3)
    READS[X] = sorted(t for t in rd if t >= 0)
    nw, n = [N] * (N + 1), N
    for k in range(N - 1, -1, -1):
        if writes(img[k], X):
            n = k
        nw[k] = n
    NEXTW[X] = nw                                       # k 以後のプログラムの X の最初の書き込み
st75, n = [-1] * N, -1
for k in range(N):
    if dec[k] is not None and dec[k].op is not None and dec[k].mem == 0x75 and dec[k].src is not None:
        n = k
    st75[k] = n                                         # k 以前のプログラムの ring[75] への最後の格納
R75R = [k for k, d in enumerate(dec) if d is not None and d.op in ('mac', 'mul') and d.mem == 0x75 and not d.imm
        and d.src is None]
import bisect  # noqa: E402


def x_ok(X, ours, f):
    """プログラムの X の読みが、こちらの書き込み (ours: 並べたスロット) のどれも見ないこと。f の先のプログラムの次の書き込みより後の読みは安全"""
    rd, lw = READS[X], LASTW[X]
    stop = NEXTW[X][f + 1]
    for t in rd[bisect.bisect_left(rd, ours[0]):bisect.bisect_left(rd, stop)]:
        k = bisect.bisect_right(ours, t) - 1
        if k >= 0 and ours[k] > lw[t]:
            return False
    return True


def r75_ok(e, last):
    for q in R75R[bisect.bisect_right(R75R, e):]:
        mine = last if q > last else e
        if st75[q] > mine:
            return True if q > last else None           # プログラムがまた格納した: 後の読みはプログラム自身のもの
        return False
    return True


why = __import__('collections').Counter()


def gen(screen=None):
  for X in ('A', 'B'):
    for a in free:
        if a + 1 not in fs or a + 1 in win or hazard(a) or imm_after(a + 2):
            continue
        for e in free:
            if not (a + 4 <= e <= a + 4 + SPAN) or hazard(e):
                continue
            if any(writes(img[k], X) for k in range(a + 2, e - 2)):
                continue
            for e2 in ([None] if FORM == 1 else free):
                if e2 is not None and (not (e + 3 <= e2 <= e + 3 + SPAN) or hazard(e2) or any(writes(img[k], X) for k in range(e + 1, e2 - 2))):
                    continue
                last = e if e2 is None else e2
                ok75 = r75_ok(e, last) is not False
                for f in free:
                    if not (last < f <= last + SPAN) or hazard(f) or any(writes(img[k], X) for k in range(last + 1, f)):
                        continue
                    good = ok75 and x_ok(X, sorted(x for x in (a, a + 1, e, e2, f) if x is not None), f)
                    if screen is not None and good != screen:
                        continue
                    for i in free:
                        if not (f + 3 <= i <= f + 3 + SPAN) or any(writes(img[k], X) for k in range(f + 1, i - 2)):
                            continue
                        yield (X, a, e, f, i, e2)

random.seed(1)
sig = [random.randint(-3000000, 3000000) if k < 1200 else 0 for k in range(2400)]


def fix(L, y, s):
    L.wr(s + 1, L.rr(s + 1) - K * (L.rr(y + 1) >> (15 if FORM == 1 else 22)))


QUICK = 128          # 1 段目: 間違った配置のほとんどは、最初の数サンプルで違いが出る (第 91 回)


def run(p, oracle, n=None, ref_quick=None):
    L = Lsp(B.full(p[B.BASE:], fw)); out = []
    for k, x in enumerate(sig[:n]):
        out.append(L.step(x, x // 3))
        if oracle:
            fix(L, oy, os_)
        if ref_quick is not None and k == QUICK - 1 and out != ref_quick:
            return None
    return out, [L.rr(m) for m in range(128) if not (os.environ.get('ORACLE') and m == sc)]   # ORACLE があると、語の
    # セルは終わりで基準より 1 パス遅れる (その直しは次のパスで来る)。それでも出力で決める


oy, os_ = (int(x, 16) for x in os.environ['ORACLE'].split(',')) if os.environ.get('ORACLE') else (yc, sc)
ref = run(img, True)
ref_q = run(img, True, QUICK)[0]       # 出力だけ: 次のパスの早い所での直しは、リングを 1 パス遅らせる


def test(c):
    return c if run(place(list(img), yc, sc, *c), False, ref_quick=ref_q) == ref else None


def ordered():
    """静的なふるい分けを通る候補 (正しそう) を先に、次に残り: 何も落とさない"""
    yield from gen(True)
    yield from gen(False)


if __name__ == '__main__':
    MAXF = int(os.environ.get('MAXFOUND', '6'))
    found = []
    t0 = time.time()
    k = -1
    with __import__('multiprocessing').get_context('fork').Pool(int(os.environ.get('JOBS', '8'))) as pool:
        for k, c in enumerate(pool.imap(test, ordered(), 8)):
            if c:
                found.append(c); print('OK  %s a=%x e=%x f=%x i=%x' % c[:5] + ('' if c[5] is None else ' e2=%x' % c[5]))
                sys.stdout.flush()
                if MAXF and len(found) >= MAXF:
                    pool.terminate(); break
    print('見つけた', len(found), '個 /', k + 1, '個を試した、', round(time.time() - t0), '秒')
