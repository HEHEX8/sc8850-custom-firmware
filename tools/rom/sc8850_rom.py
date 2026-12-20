#!/usr/bin/env python3
"""SC-8850 のデータ ROM (2 MiB のもの、R01561945 / sc8850_data.bin) を読む: 音色、そのパーシャル、
パーシャルが使うマルチサンプル (キーの区間) とサンプル。

    local/venv/bin/python tools/rom/sc8850_rom.py DATA.bin --tone "Piano 1"
    local/venv/bin/python tools/rom/sc8850_rom.py DATA.bin --map local/instruments/SC-8850.domino.xml -o local/rom/8850map.json

並び (本体と突き合わせて求めた。番地はデータ ROM の中の位置):
- 0x100: 音色の記録、1 つ 256 バイト: 名前 (12)、共通のパラメーター、その後に 0x6e バイトのパーシャルが 2 つ
  (+0x24 と +0x92)。パーシャルの +2: マルチサンプルの番号 (u16 BE、FFFF = 使わない)。
  +0x4f: ベロシティの範囲を 4 つの値で: 下端、下のフェードの終わり、上のフェードの始まり、上端
  (台形。80 80 127 127 = 80 から上、フェードなし)
- 0xfc4ce: 2 つの記録にまたがる音色 (4 パーシャル) の記録の番号、u16 BE、FFFF で終わる。
  ファームはこの一覧もその記録も読まない: 4 パーシャルの音色の古い形 (0xfc4ce = 1 つ目の記録、0xfc5ce = 2 つ目の記録、
  それぞれ 128 枠)。ファームは代わりに 0xa5100 の 4 パーシャルの記録を鳴らし、その最初の 122 個はこの組とバイト単位で一致する
- 0xb4500: マルチサンプル、1 つ 0x8c バイト: 名前 (12)、区間ごとの上端のキー (32、昇順、最後は 127)、
  区間ごとのサンプルの番号 (u16 BE x 32)、区間ごとの値 (32)
- 0x10a84e: ドラムキット、1 つ 0x50c バイト、ファームの RAM の写し (0x4d79c) と同じ並び: 128 キーそれぞれの
  楽器 (音色の記録、u16 BE、FFFF = なし)、その後にキーごとのパラメーターが 8 つ (各 128 バイト)、その後に名前 (12)
  (前の読み方では名前を記録の頭と取り違え、名前を次のキットのキーと組にしていた):
  レベル、音程 (60 = そのまま)、排他のグループ、パン、リバーブ・コーラス・ディレイの送り、Rx のスイッチ (ビット 4
  ノート・オン、ビット 0 ノート・オフ: 0x11 = ノート・オフでキーが止まる、例 Snare Roll)。キットは 88:
  8850 のマップの 38 が先、その後に古いマップと GM2 のもの
- そのすぐ後: サンプル、1 つ 22 バイト: 旗と始まりの番地 (4)、?、元のキー (+6)、
  ループの始まり (3、+7)、終わり (4、+10)、...
音色の番号は、余分な記録 (ステレオの音色の L の半分、ほかのマップの音色) を飛ばすと 8850 のマップの順
(プログラム、次にバンクの MSB) に並ぶ。--map は名前で突き合わせる。
"""
import argparse
import json
import re
import struct
import sys
import xml.etree.ElementTree as ET
import difflib

TONES, TONE_SIZE, TONE_COUNT = 0x100, 256, 2641
PARTIALS = (0x24, 0x92)
PAIR_LIST = 0xfc4ce
MS_TABLE, MS_SIZE = 0xb4500, 0x8c
SMP_SIZE = 22
KITS, KIT_SIZE, KIT_COUNT = 0x10a84e, 0x50c, 88
KIT_PARAMS = ('level', 'pitch', 'group', 'pan', 'reverb', 'chorus', 'delay', 'rx')


class Rom:
    def __init__(self, path):
        self.d = open(path, 'rb').read()
        d = self.d
        self.names = [d[TONES + i * TONE_SIZE:TONES + i * TONE_SIZE + 12].decode('ascii', 'replace').rstrip()
                      for i in range(TONE_COUNT)]
        pairs, o = [], PAIR_LIST
        while struct.unpack('>H', d[o:o + 2])[0] != 0xffff:
            pairs.append(struct.unpack('>H', d[o:o + 2])[0])
            o += 2
        self.pairs = set(pairs)
        # マルチサンプルの表: 区間のキーが正しい昇順の並びである間は記録とみなす
        self.ms_count = 0
        while True:
            o = MS_TABLE + self.ms_count * MS_SIZE
            keys = list(d[o + 12:o + 44])
            if not all(32 <= c < 127 for c in d[o:o + 12]) or keys[-1] != 127 or keys != sorted(keys):
                break
            self.ms_count += 1
        self.samples_at = MS_TABLE + self.ms_count * MS_SIZE
        self.sample_count = (PAIR_LIST - self.samples_at) // SMP_SIZE
        # 音色: 記録 1 つ、4 パーシャルの音色は 2 つ
        self.tones, i = [], 0
        while i < TONE_COUNT:
            n = 2 if i in self.pairs else 1
            self.tones.append((i, n))
            i += n

    def multisample(self, n):
        d, o = self.d, MS_TABLE + n * MS_SIZE
        keys = list(d[o + 12:o + 44])
        count = keys.index(127) + 1
        smp = struct.unpack('>32H', d[o + 44:o + 108])[:count]
        zones, lo = [], 0
        for hi, s in zip(keys[:count], smp):
            zones.append({'lo': lo, 'hi': hi, 'sample': s,
                          'root': self.sample(s)['root'] if s < self.sample_count else None})
            lo = hi + 1
        return {'number': n, 'name': d[o:o + 12].decode('ascii', 'replace').rstrip(), 'zones': zones}

    def sample(self, n):
        r = self.d[self.samples_at + n * SMP_SIZE:self.samples_at + (n + 1) * SMP_SIZE]
        return {'number': n, 'root': r[6], 'start': struct.unpack('>I', bytes([r[0] & 0x0f]) + r[1:4])[0],
                'flags': r[0] >> 4, 'loop': struct.unpack('>I', b'\0' + r[7:10])[0],
                'end': struct.unpack('>I', r[10:14])[0]}

    def kit(self, k):
        d, o = self.d, KITS + k * KIT_SIZE
        refs = struct.unpack('>128H', d[o:o + 256])
        params = [d[o + 256 + p * 128:o + 256 + (p + 1) * 128] for p in range(len(KIT_PARAMS))]
        rec2tone = {rec: t for t, (rec, n) in enumerate(self.tones)}
        keys = []
        for key, r in enumerate(refs):
            if r == 0xffff:
                continue
            e = {'key': key, 'record': r, 'instrument': self.names[r]} | {n: params[i][key] for i, n in enumerate(KIT_PARAMS)}
            e['tone'] = rec2tone.get(r)
            keys.append(e)
        return {'number': k, 'name': d[o + 0x500:o + 0x50c].decode('ascii', 'replace').rstrip(), 'keys': keys}

    def partials(self, record, count):
        out = []
        for rec in range(record, record + count):
            r = self.d[TONES + rec * TONE_SIZE:TONES + (rec + 1) * TONE_SIZE]
            for b in PARTIALS:
                ms = struct.unpack('>H', r[b + 2:b + 4])[0]
                if ms == 0xffff:
                    continue
                out.append({'record': rec, 'multisample': ms, 'velocity': list(r[b + 0x4f:b + 0x53])})
        return out

    def tone(self, t):
        rec, n = self.tones[t]
        parts = self.partials(rec, n)
        for p in parts:
            m = self.multisample(p['multisample'])
            p['msName'] = m['name']
            p['zones'] = m['zones']
        return {'record': rec, 'records': n, 'name': self.names[rec], 'partials': parts}


def norm(s):
    return re.sub(r'[^a-z0-9]', '', s.lower())


def domino_map(path, name):
    raw = open(path, 'rb').read()
    m = re.search(rb'encoding="([^"]+)"', raw[:200])
    text = re.sub(r'<\?xml[^>]*\?>', '', raw.decode(m.group(1).decode() if m else 'utf-8', 'replace'), count=1)
    root = ET.fromstring(text)
    mp = [x for x in root.find('InstrumentList').findall('Map') if x.get('Name') == name][0]
    return [(int(pc.get('PC')) - 1, int(b.get('MSB')), int(b.get('LSB')), b.get('Name'))
            for pc in mp.findall('PC') for b in pc.findall('Bank')]


def align_8850(rom, domino):
    """マップの項目ごとの ROM の音色の番号を名前で求める (いくつか綴りが違い、余分な記録は飛ばす)。"""
    a = [norm(x[3]) for x in domino]
    b = [norm(rom.names[r]) for r, _ in rom.tones]
    sm = difflib.SequenceMatcher(None, a, b, autojunk=False)
    match = {}
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == 'equal' or (tag == 'replace' and i2 - i1 == j2 - j1):
            for k in range(i2 - i1):
                match[i1 + k] = j1 + k
    return match


def velocity_span(v):
    """パーシャルのベロシティの範囲 (a, b, c, d): a と b の間でフェード・イン、c と d の間でフェード・アウトする
    (どちらの順でも)。なので min(a, b) から max(c, d) まで鳴り、max(a, b) から min(c, d) までは満の音量。
    Piano 1 の弱い側 0 10 79 79 は 10 までフェード・インする。Cabasa の 2 つの半分
    0 0 99 127 と 100 70 127 127 は 70 と 127 の間でクロスフェードする。"""
    a, b, c, d = v
    return min(a, b), max(a, b), min(c, d), max(c, d)


def summarize(t):
    """ベロシティに沿って鳴るパーシャルの組が変わる所 (層の境)、クロスフェードの範囲、
    音色のパーシャル全体にわたるキーの区間の境。"""
    spans = [velocity_span(p['velocity']) for p in t['partials']]
    # ベロシティ v にあるパーシャル (音量はフェード中のこともある)
    sets = [frozenset(i for i, (lo, _, _, hi) in enumerate(spans) if lo <= v <= hi) for v in range(1, 128)]
    splits = [v for v in range(2, 128) if sets[v - 1] != sets[v - 2]]
    fades = sorted({(lo, full) for lo, full, _, _ in spans if full > lo and lo > 0} |
                   {(full2, hi) for _, _, full2, hi in spans if hi > full2 and hi < 127} |
                   {(lo, full) for lo, full, _, _ in spans if full > lo and lo == 0 and full > 1})
    keys = sorted({z['lo'] for p in t['partials'] for z in p['zones']} - {0})
    return {'velocitySplits': splits, 'velocityFades': [list(f) for f in fades], 'zoneStarts': keys}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('rom')
    ap.add_argument('--tone', help='この名前の音色を出す')
    ap.add_argument('--map', help='Domino の定義: 8850 のマップを表にする')
    ap.add_argument('-o', '--output')
    ap.add_argument('--kits', help='すべてのドラムキットを楽器付きでこの JSON に書く')
    a = ap.parse_args()
    rom = Rom(a.rom)
    print(f'{TONE_COUNT} 個の記録に音色 {len(rom.tones)}、マルチサンプル {rom.ms_count}', file=sys.stderr)
    if a.tone:
        for t in range(len(rom.tones)):
            if rom.names[rom.tones[t][0]] == a.tone:
                tone = rom.tone(t)
                print(json.dumps(tone | summarize(tone), indent=1))
    if a.map:
        dom = domino_map(a.map, '8850Map')
        match = align_8850(rom, dom)
        out = []
        for k, (pc, msb, lsb, name) in enumerate(dom):
            if k not in match:
                continue
            t = rom.tone(match[k])
            out.append({'program': pc, 'msb': msb, 'lsb': lsb, 'name': name, 'romTone': match[k]} | t | summarize(t))
        print(f'{len(dom)} 個の音色のうち {len(out)} 個を対応づけた', file=sys.stderr)
        if a.output:
            json.dump(out, open(a.output, 'w'), indent=1)
    if a.kits:
        kits = [rom.kit(k) for k in range(KIT_COUNT)]
        insts = {}
        for kit in kits:
            for e in kit['keys']:
                if e['tone'] is not None and e['tone'] not in insts:
                    t = rom.tone(e['tone'])
                    insts[e['tone']] = t | summarize(t)
        json.dump({'kits': kits, 'instruments': insts}, open(a.kits, 'w'), indent=1)
        print(f'キット {len(kits)}、楽器 {len(insts)}', file=sys.stderr)


if __name__ == '__main__':
    main()
