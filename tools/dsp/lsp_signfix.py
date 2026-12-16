"""branch-free DC-blocker correction search (round 89): 's += 2 when y < 0' without a jump, so it can sit anywhere an
accumulator X is free (the jump forms only work in the free tail, where two of them do not fit):
    a    X = R[y] * 0                      (replace; the low-byte word below reads R[y] through it)
    a+1  X += low byte 1 of R[y]           (c050 01: floor(y / 32768) = -1 for -32768 <= y < 0, else 0 for y < 32768)
    e    R[75] <- X; X = R[75] * -2        (ring[75] is the programs' write-before-read scratch; e >= a + 4)
    f    X += R[s]                         (after the blocker stored s)
    i    R[s] <- X                         (s - 2 floor(y / 32768); i >= f + 3)
FORM=2 (env): a second floor, e2 R[75] <- X; X = R[75] * 1/128 between e and the * -2 (now at e3 >= e2 + 3), so the
correction is s - 2 floor(y / 2^22) = exactly +2 / 0 for |y| < 2^22 (the one-floor form leaks more while playing: -56 dB).
Hardware hazards kept out (round 89): no operand word right after a MUL lo with an immediate operand, and no program
immediate right after the low-byte word.
Judge: the Python model vs stock + the same correction applied at the end of the pass (ideal), exact equality.
    usage: lsp_signfix.py PROG Y S FROM [SPAN]          env PRE="y,s,X,a,e,f,i[,e2];..." (hex): fixes already placed
    env MAXFOUND (0 = all), JOBS, ORACLE="y,s" (hex): the ideal correction's cells when they differ from the words' (round 91:
    a state corrected early in the next pass, before its first read, equals the end-of-pass correction of the cell it was
    stored to one pass before: words on R[3e], oracle on R[3d]), EXTRA="pc:word;..." (hex): words ORed into the program first""" 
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
K = int(os.environ.get('K', '2'))            # the amount added when y < 0 (1-4)


def place(p, y, s, X, a, e, f, i, e2=None, k=None):
    k = K if k is None else k
    dig = lambda pc: p[pc] & 0x070000
    bb = 0x40 if X == 'B' else 0
    st = (0x10 if X == 'B' else 0x08)
    p[a] = dig(a) | (0x20 | bb) << 16 | (0x80 | y) << 8                  # X = R[y] * 0 (replace)
    p[a + 1] = (0xe0 if X == 'B' else 0xc0) << 16 | 0x5001               # X += low byte 1
    if e2 is not None:
        p[e] = dig(e) | (0x20 | bb | st) << 16 | 0x7501                  # R[75] <- X; X = R[75] * 1 >> 7 (floor / 128)
        e = e2
    p[e] = dig(e) | (0x20 | bb | st) << 16 | 0xf500 | (-32 * k) & 0xff   # R[75] <- X; X = R[75] * -32k >> 5
    p[f] = dig(f) | bb << 16 | (0x80 | s) << 8 | 0x20                    # X += R[s] * 1.0
    p[i] = dig(i) | (0x10 if X == 'B' else 0x08) << 16 | s << 8          # R[s] <- X
    return p


img = list(base)
for item in filter(None, os.environ.get('PRE', '').split(';')):     # "y,s,X,a,e,f,i[,e2]" placed already, ';' between
    q = item.split(',')
    img = place(img, *((int(q[0], 16), int(q[1], 16), q[2]) + tuple(int(x, 16) for x in q[3:8])),
                k=int(q[8]) if len(q) > 8 else 2)
for item in filter(None, os.environ.get('EXTRA', '').split(';')):   # "pc:word" (hex) ORed in first (round 91: a copy of y
    pc, word = (int(x, 16) for x in item.split(':'))                # kept in a spare cell for a correction in the next pass)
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


def hazard(pc):           # an operand word at pc would read a latched operand (MUL lo with an immediate just before)
    d = decode(img[pc - 1] & 0xffffff)
    return d.op == 'mul' and d.mlow and bool(d.imm)


def imm_after(pc):        # the program word after our low-byte word uses an immediate (it would add 0)
    if pc >= len(img):
        return False
    d = decode(img[pc] & 0xffffff)
    return d.op in ('mac', 'mul') and bool(d.imm) and not d.zero


# static screening (round 91): the slow part was the model run per candidate, and most candidates break the program in a
# way readable from the words alone. A program read of accumulator X takes the value as of q - 1 (an accumulate at q) or
# q - 3 (a source: store / special, the pipeline); it goes wrong exactly when the last write of X up to that time is one
# of the correction's words (a, a + 1, e, e2, f) rather than a program word. Likewise ring[75]: a program read of it
# (without its own store in the same word) goes wrong when the last store before it is the correction's (e, e2). The
# program words' writes are prefix arrays, so a candidate costs a few lookups; the model stays the judge.
N = len(img)
dec = [decode(x & 0xffffff) if not zero(x) else None for x in img]
LASTW, READS, NEXTW = {}, {}, {}
for X in ('A', 'B'):
    lw, n = [-1] * N, -1
    for k in range(N):
        if writes(img[k], X):
            n = k
        lw[k] = n
    LASTW[X] = lw                                       # the last program write of X at or before k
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
    NEXTW[X] = nw                                       # the first program write of X at or after k
st75, n = [-1] * N, -1
for k in range(N):
    if dec[k] is not None and dec[k].op is not None and dec[k].mem == 0x75 and dec[k].src is not None:
        n = k
    st75[k] = n                                         # the last program store to ring[75] at or before k
R75R = [k for k, d in enumerate(dec) if d is not None and d.op in ('mac', 'mul') and d.mem == 0x75 and not d.imm
        and d.src is None]
import bisect  # noqa: E402


def x_ok(X, ours, f):
    """no program read of X sees one of our writes (ours: sorted slots); reads after the program's next write past f are safe"""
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
            return True if q > last else None           # the program stored again: later reads are its own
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


QUICK = 128          # first stage: most wrong placements differ within the first samples (round 91)


def run(p, oracle, n=None, ref_quick=None):
    L = Lsp(B.full(p[B.BASE:], fw)); out = []
    for k, x in enumerate(sig[:n]):
        out.append(L.step(x, x // 3))
        if oracle:
            fix(L, oy, os_)
        if ref_quick is not None and k == QUICK - 1 and out != ref_quick:
            return None
    return out, [L.rr(m) for m in range(128) if not (os.environ.get('ORACLE') and m == sc)]   # with ORACLE the words'
    # cell is a pass behind the reference at the end (its correction comes in the next pass); the outputs still decide


oy, os_ = (int(x, 16) for x in os.environ['ORACLE'].split(',')) if os.environ.get('ORACLE') else (yc, sc)
ref = run(img, True)
ref_q = run(img, True, QUICK)[0]       # outputs only: a correction early in the next pass leaves the ring a pass behind


def test(c):
    return c if run(place(list(img), yc, sc, *c), False, ref_quick=ref_q) == ref else None


def ordered():
    """candidates that pass the static screening first (likely right), then the rest: nothing is dropped"""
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
    print('found', len(found), 'of', k + 1, 'tried in', round(time.time() - t0), 's')
