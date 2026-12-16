#!/usr/bin/env python3
"""複数の SF2 を 1 つにまとめる (ROM SF2 第 2 版の GM1 簡易版用)。

    local/venv/bin/python tools/sf2/v2/sf2_merge.py OUT.sf2 IN1.sf2 IN2.sf2 ... [--name 'SC-8850 GM1']

サンプル (smpl と sm24)、インストゥルメント、プリセットを順に足し、番号をずらしてつなぐ。
同じ (バンク, プログラム) のプリセットが複数あれば先のファイルを残す。
SF2 2.04 の上限 (pgen / igen / pbag / ibag / pmod / imod / inst / shdr が 65535 以下) を超えるときは書かずに止める。
"""
import argparse
import struct
import sys


def chunks(b, off, end):
    out = []
    while off < end:
        cid, size = b[off:off + 4], struct.unpack('<I', b[off + 4:off + 8])[0]
        out.append((cid, off + 8, size))
        off += 8 + size + (size & 1)
    return out


def read_sf2(path):
    b = open(path, 'rb').read()
    assert b[:4] == b'RIFF' and b[8:12] == b'sfbk', path
    top = {}
    for cid, off, size in chunks(b, 12, len(b)):
        if cid == b'LIST':
            top[b[off:off + 4]] = (off + 4, off + size)
    info = {cid: b[o:o + s] for cid, o, s in chunks(b, *top[b'INFO'])}
    sdta = {cid: b[o:o + s] for cid, o, s in chunks(b, *top[b'sdta'])}
    pdta = {cid: b[o:o + s] for cid, o, s in chunks(b, *top[b'pdta'])}
    return info, sdta, pdta


REC = {b'phdr': 38, b'pbag': 4, b'pmod': 10, b'pgen': 4, b'inst': 22, b'ibag': 4, b'imod': 10, b'igen': 4, b'shdr': 46}


def recs(pdta, cid):
    d = pdta[cid]
    n = REC[cid]
    return [d[i:i + n] for i in range(0, len(d), n)]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('out')
    ap.add_argument('inputs', nargs='+')
    ap.add_argument('--name', default='SC-8850 GM1')
    a = ap.parse_args()
    smpl, sm24 = bytearray(), bytearray()
    inst, ibag, imod, igen, shdr = ([] for _ in range(5))
    inputs = []
    seen = set()
    has24 = True
    for path in a.inputs:
        info, sdta, pdta = read_sf2(path)
        base_smp = len(smpl) // 2
        has24 = has24 and b'sm24' in sdta
        smpl += sdta[b'smpl']
        if b'sm24' in sdta:
            sm24 += sdta[b'sm24']
        # サンプル (終端の EOS を除く)、開始・終わり・ループをずらす
        s0 = len(shdr)
        for r in recs(pdta, b'shdr')[:-1]:
            name, st, en, ls, le, rate, pitch, corr, link, typ = struct.unpack('<20sIIIIIBbHH', r)
            shdr.append(struct.pack('<20sIIIIIBbHH', name, st + base_smp, en + base_smp, ls + base_smp, le + base_smp, rate,
                                    pitch, corr, link + s0 if link else 0, typ))
        # インストゥルメント
        i0, ib0, ig0, im0 = len(inst), len(ibag), len(igen), len(imod)
        ib = recs(pdta, b'ibag')
        for r in recs(pdta, b'inst')[:-1]:
            name, bag = struct.unpack('<20sH', r)
            inst.append(struct.pack('<20sH', name, bag + ib0))
        for r in ib[:-1]:
            g, m = struct.unpack('<HH', r)
            ibag.append(struct.pack('<HH', g + ig0, m + im0))
        for r in recs(pdta, b'igen')[:-1]:
            op, amt = struct.unpack('<HH', r)
            if op == 53:                      # sampleID
                amt += s0
            igen.append(struct.pack('<HH', op, amt))
        imod += recs(pdta, b'imod')[:-1]
        inputs.append((pdta, i0))
    # プリセット: 入力ごとに bag が指す gen / mod を写し、インストゥルメントの番号をずらす。同じ (バンク, プログラム) は先を残す
    pbag_out, pgen_out, pmod_out = [], [], []
    phdr, seen = [], set()
    for pdta, i0 in inputs:
        pg_all, pm_all = recs(pdta, b'pgen'), recs(pdta, b'pmod')
        ph = recs(pdta, b'phdr')
        pbags = [struct.unpack('<HH', q) for q in recs(pdta, b'pbag')]
        for k, r in enumerate(ph[:-1]):
            name, prog, bank, bag, lib, genre, morph = struct.unpack('<20sHHHIII', r)
            nxt = struct.unpack('<20sHHHIII', ph[k + 1])[3]
            if (bank, prog) in seen:
                continue
            seen.add((bank, prog))
            phdr.append(struct.pack('<20sHHHIII', name, prog, bank, len(pbag_out), lib, genre, morph))
            for b_ in range(bag, nxt):
                g0, m0 = pbags[b_]
                g1, m1 = pbags[b_ + 1]
                pbag_out.append(struct.pack('<HH', len(pgen_out), len(pmod_out)))
                for gr in pg_all[g0:g1]:
                    op, amt = struct.unpack('<HH', gr)
                    if op == 41:              # instrument
                        amt += i0
                    pgen_out.append(struct.pack('<HH', op, amt))
                pmod_out += pm_all[m0:m1]
    counts = {'pgen': len(pgen_out) + 1, 'igen': len(igen) + 1, 'pbag': len(pbag_out) + 1, 'ibag': len(ibag) + 1,
              'pmod': len(pmod_out) + 1, 'imod': len(imod) + 1, 'inst': len(inst) + 1, 'shdr': len(shdr) + 1, 'phdr': len(phdr) + 1}
    over = {k: v for k, v in counts.items() if v > 65535}
    print('数', counts)
    if over:
        print('上限を超える:', over)
        return 1
    # 終端の記録
    phdr.append(struct.pack('<20sHHHIII', b'EOP', 0, 0, len(pbag_out), 0, 0, 0))
    pbag_out.append(struct.pack('<HH', len(pgen_out), len(pmod_out)))
    pmod_out.append(b'\0' * 10)
    pgen_out.append(b'\0' * 4)
    inst.append(struct.pack('<20sH', b'EOI', len(ibag)))
    ibag.append(struct.pack('<HH', len(igen), len(imod)))
    imod.append(b'\0' * 10)
    igen.append(b'\0' * 4)
    shdr.append(struct.pack('<20sIIIIIBbHH', b'EOS', 0, 0, 0, 0, 0, 0, 0, 0, 0))

    def ck(cid, data):
        data = bytes(data)
        return cid + struct.pack('<I', len(data)) + data + (b'\0' if len(data) & 1 else b'')

    def lst(kind, body):
        return b'LIST' + struct.pack('<I', len(body) + 4) + kind + body
    name = a.name.encode()[:255]
    nm = name + b'\0'
    if len(nm) & 1:
        nm += b'\0'            # SF2 の文字列の記録は偶数の長さ
    info = ck(b'ifil', struct.pack('<HH', 2, 4)) + ck(b'isng', b'EMU8000\0') + ck(b'INAM', nm)
    sd = ck(b'smpl', smpl) + (ck(b'sm24', sm24) if has24 and sm24 else b'')
    pd = b''.join(ck(c, b''.join(v)) for c, v in ((b'phdr', phdr), (b'pbag', pbag_out), (b'pmod', pmod_out), (b'pgen', pgen_out),
                                                   (b'inst', inst), (b'ibag', ibag), (b'imod', imod), (b'igen', igen), (b'shdr', shdr)))
    body = b'sfbk' + lst(b'INFO', info) + lst(b'sdta', sd) + lst(b'pdta', pd)
    with open(a.out, 'wb') as f:
        f.write(b'RIFF' + struct.pack('<I', len(body)) + body)
    print(a.out, len(phdr) - 1, 'プリセット')
    return 0


if __name__ == '__main__':
    sys.exit(main())
