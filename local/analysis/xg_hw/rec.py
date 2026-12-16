#!/usr/bin/env python3
"""XG の 2 曲を実機で録る (第 108 回、純正と改造の聴き比べ)。録音は verify.py の record (キャプチャーの 32 kHz、24 bit)。

    local/venv/bin/python local/analysis/xg_hw/rec.py 名前 [曲 ...]
曲: railgun (only my railgun)、plastic (Plastic Mind)、senbon (千本桜)。出力は local/hwtest/xgdata/名前_曲.wav
"""
import importlib.util
import os
import sys

R = os.path.abspath(__file__).split('/local/')[0]
spec = importlib.util.spec_from_file_location('verify', f'{R}/local/analysis/latency_tuning/hw_verify/verify.py')
V = importlib.util.module_from_spec(spec)
spec.loader.exec_module(V)

SONGS = {'railgun': (R + '/local/songs/only my railgun -- fripSide.MID', 262),
         'plastic': (R + '/local/songs/touhou-midi-collection-06.03.2023/1 - Shooter Games/5 - Mystic Square/7. Plastic Mind (icebhm23230).mid', 113),
         'senbon': ('/Volumes/SSD_E/01_メディア/音声/#MIDI/YAMAHA MIDI/037013 千本桜/千本桜 -- 黒うさP feat.初音ミク.MID', 246)}

name = sys.argv[1]
for song in sys.argv[2:] or SONGS:
    path, secs = SONGS[song]
    out = f'{R}/local/hwtest/xgdata/{name}_{song}.wav'
    V.record(out, secs, play=path)
    print(out, round(V.peak_db(out), 1), 'dBFS', flush=True)
