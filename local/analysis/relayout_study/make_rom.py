"""build44 image with LSP programs replaced: make_rom.py SRC.bin OUTDIR n=result.json ..."""
import sys, os, json, struct
sys.path.insert(0,'tools'); import toolpath; sys.path.insert(0,'tools/custom')
import sc8850_dcfix_patch as P
import paths
src, outdir = sys.argv[1], sys.argv[2]
rep = {}
for a in sys.argv[3:]:
    n, f = a.split('=')
    r = json.load(open(f))
    r = r[0] if isinstance(r, list) else r
    rep[int(n)] = [int(x, 16) for x in r['program']]
d = bytearray(open(src, 'rb').read())
lit = lambda a: struct.unpack('>I', d[a - 0x200000:a - 0x200000 + 4])[0]
idx, base = lit(P.LOADER_INDEX_LIT), lit(P.LOADER_BASE_LIT)
assert (idx, base) == (P.NEW_INDEX, P.NEW_BASE), (hex(idx), hex(base))
progs, end = [], 0
for n in range(P.LSP_COUNT):
    off, cnt = struct.unpack('>HH', d[idx - 0x200000 + 4 * n: idx - 0x200000 + 4 * n + 4])
    o = base - 0x200000 + 4 * off
    progs.append([struct.unpack('>I', d[o + 4 * k:o + 4 * k + 4])[0] for k in range(cnt)])
    end = max(end, o + 4 * cnt)
for n, w in rep.items():
    old = progs[n]
    # keep the stock length when the tail beyond it is zero (the loader zero-fills)
    while len(w) > len(old) and w[-1] == 0:
        w = w[:-1]
    progs[n] = w
blob, index = b'', b''
for w in progs:
    index += struct.pack('>HH', len(blob) // 4, len(w))
    blob += b''.join(struct.pack('>I', x & 0xffffff) for x in w)
o = base - 0x200000
assert all(x == 0xff for x in d[end:o + len(blob)]) or o + len(blob) <= end
assert base + len(blob) < 0x2e0000
d[o:o + len(blob)] = blob
if o + len(blob) < end:
    d[o + len(blob):end] = b'\xff' * (end - o - len(blob))
d[idx - 0x200000: idx - 0x200000 + len(index)] = index
s = sum(struct.unpack('>%dH' % (len(d) // 2 - 1), bytes(d[:-2]))) & 0xffff
d[-2:] = struct.pack('>H', s)
os.makedirs(outdir, exist_ok=True)
for f in os.listdir(paths.ROMS):
    t = os.path.join(outdir, f)
    if f == 'R01678145.bin':
        continue
    if not os.path.exists(t):
        os.symlink(os.path.join(paths.ROMS, f), t)
open(os.path.join(outdir, 'R01678145.bin'), 'wb').write(d)
print('wrote', outdir, {n: len(progs[n]) for n in rep})
