#!/usr/bin/env python3
"""ROM SF2 第 2 版: エミュを基準にして採点する音色の計画 (実機テイクの無い音色: 旧マップの差分、CM-64、旧マップのキット)。

    local/venv/bin/python tools/sf2/v2/make_emu_plan.py <音色の一覧.json> [--kits kits_mapN.json --lsb N ...] -o plan.json

音色の一覧: [{"msb", "lsb", "program" (0 から), "name"}] (make_rom_sf2 の select_all で選んだもの)。
旋律: 鍵 21〜108 を 6 半音おき (+108)、ベロシティ 127 / 96 / 64 / 32。保持は適応型 (最長 4 s)、離鍵後は無音まで (最長 8 s)。
キット: 鳴る鍵 (楽器の参照がありレベル > 0) をベロシティ 127 / 64 で、保持 0.3 s。
出力は tools/sampling/emu_sample_plan.py の計画の形 (mode 'planned')。id は <マップ>Map/MMM-LLL-PPP (キットは drum-000-LLL-PPP)。
"""
import argparse
import json

MAPS = {1: '55Map', 2: '88Map', 3: '88ProMap', 4: '8850Map'}
KEYS = list(range(21, 109, 6)) + [108]
VELS = (127, 96, 64, 32)


def tone_plan(t):
    lsb = t['lsb']
    return {'id': f"{MAPS[lsb]}/{t['msb']:03d}-{lsb:03d}-{t['program'] + 1:03d}", 'name': t['name'], 'msb': t['msb'],
            'lsb': lsb, 'program': t['program'], 'drum': False, 'mode': 'planned', 'hold': 4.0, 'release': 8.0,
            'layers': [{'lo': 1, 'hi': 127, 'velocity': v} for v in VELS],
            'zones': [{'lo': k, 'hi': k, 'root': k} for k in KEYS]}


def kit_plan(k, lsb):
    keys = [i for i, r in enumerate(k['refs']) if r < 2640 and k['level'][i]]
    return {'id': f"{MAPS[lsb]}/drum-000-{lsb:03d}-{k['program'] + 1:03d}", 'name': k['name'], 'msb': 0, 'lsb': lsb,
            'program': k['program'], 'drum': True, 'mode': 'planned', 'hold': 0.3, 'release': 8.0,
            'drumKeys': [{'key': i, 'layers': [{'velocity': 127, 'lo': 65, 'hi': 127}, {'velocity': 64, 'lo': 1, 'hi': 64}]}
                         for i in keys]}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('tones')
    ap.add_argument('--kits', action='append', default=[])
    ap.add_argument('--lsb', action='append', type=int, default=[])
    ap.add_argument('-o', required=True)
    a = ap.parse_args()
    plans = [tone_plan(t) for t in json.load(open(a.tones))]
    for path, lsb in zip(a.kits, a.lsb):
        seen = set()
        for k in json.load(open(path)):
            sig = (tuple(k['refs']), k['name'])
            if k['name'] and sig not in seen and any(r < 2640 for r in k['refs']):
                seen.add(sig)
                plans.append(kit_plan(k, lsb))
    json.dump({'format': 'emu-reference', 'tones': plans}, open(a.o, 'w'), indent=1)
    print(len(plans), '音色・キット')


if __name__ == '__main__':
    main()
