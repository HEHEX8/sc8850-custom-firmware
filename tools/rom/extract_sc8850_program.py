#!/usr/bin/env python3
"""SC-8850 の制御プログラム (1 MiB の ROM、R01678145 / sc8850_program.bin) 自身が、パラメーターについて
知っていることを読む: SysEx の処理が従うパラメーターの表 (受け付けるすべての
番地、その大きさと範囲 / scope)、パラメーターのパネルの名前、挿入
エフェクトの種類とそれぞれのパラメーター (パネルの名前、番地、表示の形式、範囲、選択肢)。
これらはファーム自身の定義で、取扱説明書が載せないものも含む。

    local/venv/bin/python tools/rom/extract_sc8850_program.py PROGRAM.bin -o local/definitions/sc8850_program.json

配置 (SH-2、ビッグエンディアン。ROM は 0x200000 にあり、データの部分は ROM の位置 0x3d458 から RAM の
0x01000000 へ写される):
- 0x3ec28: パラメーター ID、それぞれ 5 バイト: SysEx の番地 (3)、大きさ、範囲 (scope)
  (0 システム、1 パッチ共通、2 パート [40 1x/2x/4x]、3/4 ドラムセットアップ、5 ユーザー音色、6/7 ユーザードラム)
- パネルのメニューの項目、16 バイト: (id << 16, 0, 名前, 0)、エフェクトのページなら
  (名前, id << 16 | 形式, 引数, 最大)。選択肢の `argument` は、その
  名札の指し手の並びの RAM の番地
- 0x26e60: 挿入エフェクトの種類、それぞれ 28 バイト: 名前 (12)、種類 (40 03 00 に送る 2 バイト)、
  2 バイト、処理の指し手 3 つ。そのパラメーターのページは同じ順に続き、どれも
  "EFX To Dly" で終わる
"""
import argparse
import json
import struct

BASE = 0x200000
RAM_BASE, RAM_IN_ROM = 0x01000000, 0x3d458
IDS, ID_COUNT = 0x3ec28, 0x17b
EFX_TYPES, EFX_SIZE = 0x26e60, 28
SCOPES = {0: 'system', 1: 'patch common', 2: 'part', 3: 'drum setup (common)', 4: 'drum setup (per key)',
          5: 'user tone', 6: 'user drum set (common)', 7: 'user drum set (per key)'}
FORMATS = {0: 'none', 1: 'number', 5: 'choice', 8: 'gain dB', 9: 'pan', 10: 'switch'}


class Rom:
    def __init__(self, path):
        self.d = open(path, 'rb').read()

    def u32(self, o):
        return struct.unpack('>I', self.d[o:o + 4])[0]

    def cstr(self, ptr):
        o = ptr - BASE
        if not 0 <= o < len(self.d):
            return None
        e = self.d.find(b'\0', o, o + 40)
        s = self.d[o:e] if e > o else b''
        return s.decode('latin1') if s and all(32 <= c < 127 for c in s) else None

    def labels(self, ram_ptr, count):
        o = ram_ptr - RAM_BASE + RAM_IN_ROM
        if not 0 <= o < len(self.d) - 4 * count:
            return None
        out = [self.cstr(self.u32(o + 4 * i)) for i in range(count)]
        return [x.strip() for x in out] if all(out) else None

    def param_ids(self):
        out = []
        for k in range(ID_COUNT):
            r = self.d[IDS + k * 5:IDS + k * 5 + 5]
            out.append({'id': k, 'address': r[:3].hex().upper(), 'size': r[3], 'scope': SCOPES.get(r[4], r[4])})
        return out

    def panel_names(self):
        """(id << 16, 0, 名前, 0) の項目。"""
        names = {}
        for i in range(0, len(self.d) - 16, 4):
            w0, w1, w2, w3 = struct.unpack('>IIII', self.d[i:i + 16])
            if w0 & 0xffff or w1 or w3 or not 0 < (w0 >> 16) < ID_COUNT:
                continue
            n = self.cstr(w2)
            if n and n.rstrip().endswith(':'):
                names.setdefault(w0 >> 16, []).append(n.strip().rstrip(':').strip())
        return {k: sorted(set(v)) for k, v in names.items()}

    def effect_items(self):
        """(名前, id << 16 | 形式, 引数, 最大) の項目、ROM の順。"""
        items = []
        for i in range(0, len(self.d) - 16, 4):
            w0, w1, w2, w3 = struct.unpack('>IIII', self.d[i:i + 16])
            n = self.cstr(w0)
            pid, fmt = w1 >> 16, w1 & 0xffff
            if not n or not n.rstrip().endswith(':') or not 0 < pid < ID_COUNT or not 0 < fmt < 0x40:
                continue
            item = {'at': i, 'raw': n, 'id': pid, 'format': fmt, 'argument': w2, 'maximum': w3}
            if w2 >= RAM_BASE and w3 < 64:
                item['labels'] = self.labels(w2, w3 + 1)
            items.append(item)
        return items

    def effect_types(self):
        out, o = [], EFX_TYPES
        while True:
            name = self.d[o:o + 12]
            if not all(32 <= c < 127 for c in name):
                break
            out.append({'name': name.decode().strip(), 'type': self.d[o + 12:o + 14].hex().upper(),
                        'algorithm': self.d[o + 15]})
            o += EFX_SIZE
        return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('rom')
    ap.add_argument('-o', '--output', required=True)
    a = ap.parse_args()
    rom = Rom(a.rom)
    ids = rom.param_ids()
    names = rom.panel_names()
    for p in ids:
        if p['id'] in names:
            p['panelNames'] = names[p['id']]

    # エフェクトのページ: 続いた項目、種類ごとに 1 ページ、どれも "EFX To Dly" で閉じる
    items = rom.effect_items()
    pages, cur = [], []
    for it in items:
        if cur and it['at'] != cur[-1]['at'] + 16:
            cur = []
        cur.append(it)
        if it['raw'].strip().startswith('EFX To Dly'):
            pages.append(cur)
            cur = []
    types = rom.effect_types()
    # Thru と使っていない枠 (FFFF) にはページがない
    paged = [t for t in types if t['type'] not in ('0000', 'FFFF') and t['name']]
    for t, page in zip(paged, pages):
        t['params'] = []
        for it in page:
            raw = it['raw'].strip()
            mark = {'+': 'EFX CONTROL target', '#': 'EFX CONTROL target (alternate)'}.get(raw[0])
            p = {'name': raw.lstrip('+#').rstrip(':').strip(), 'address': ids[it['id']]['address'],
                 'format': FORMATS.get(it['format'], it['format'])}
            if mark:
                p['mark'] = raw[0]
            if it.get('labels'):
                p['choices'] = it['labels']
            elif it['format'] in (1,):
                p['range'] = [it['argument'], it['maximum']]
            else:
                p['raw'] = [it['argument'], it['maximum']]
            t['params'].append(p)
    out = {'source': 'SC-8850 control program ROM', 'parameterIds': ids, 'effectTypes': types,
           'unpairedPages': len(pages) - len(paged)}
    json.dump(out, open(a.output, 'w'), indent=1)
    print(f'パラメーター ID {len(ids)} 個 (うちパネルの名前があるもの {sum(1 for p in ids if "panelNames" in p)} 個)、'
          f'エフェクトの種類 {len(types)} 個、エフェクトのページ {len(pages)} 個')


if __name__ == '__main__':
    main()
