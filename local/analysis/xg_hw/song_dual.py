#!/usr/bin/env python3
"""曲を MU1000 と SC-8850 に同時に流して録る (第 112 回、聞き比べ)。録音は local/bin/audiorec (ffmpeg は SD-90 でサンプルを落とす)。
MU1000 は録る前に SD-90 のミキサーを送る (local/analysis/xg_calib/dual.py の sd90_mix)。秒を指定すると、そこで止めて全部の音を止める。

    local/venv/bin/python local/analysis/xg_hw/song_dual.py 名前 曲 [秒]
    local/venv/bin/python local/analysis/xg_hw/song_dual.py 名前 曲 開始秒 長さ      (その区間だけ: 開始より前の設定 (SysEx・CC・音色) は頭にまとめて送る。
                                                                                ユーザー 2026-10-22「サンプルで流す曲はフルで流す必要が一切ない」)
曲: railgun / plastic / senbon (rec.py と同じ)。出力: local/hwtest/xgdata/名前_曲_mu.wav / _sc.wav
"""
import os
import subprocess
import sys
import time

R = os.path.abspath(__file__).split('/local/')[0]
sys.path.insert(0, f'{R}/local/analysis/xg_calib')
import dual as D  # noqa: E402

SONGS = {'railgun': (R + '/local/songs/only my railgun -- fripSide.MID', 262),
         'plastic': (R + '/local/songs/touhou-midi-collection-06.03.2023/1 - Shooter Games/5 - Mystic Square/7. Plastic Mind (icebhm23230).mid', 113),
         'senbon': ('/Volumes/SSD_E/01_メディア/音声/#MIDI/YAMAHA MIDI/037013 千本桜/千本桜 -- 黒うさP feat.初音ミク.MID', 246),
         'dance': ('011865', 0), 'ban2': ('004494', 0)}     # 番号だけ: YAMAHA MIDI の番号のフォルダーの .MID (名前の濁点が分かれた形 NFD で入っている)
YAMAHA = '/Volumes/SSD_E/01_メディア/音声/#MIDI/YAMAHA MIDI'


def song_path(p):
    import glob
    if '/' in p:
        return p
    d = [x for x in glob.glob(f'{YAMAHA}/*') if os.path.basename(x).startswith(p)][0]
    return [os.path.join(d, f) for f in os.listdir(d) if f.upper().endswith('.MID')][0]
SILENCE = ' '.join(f'{0xb0 | c:02x} 78 00 {0xb0 | c:02x} 7b 00' for c in range(16))


def smf_seconds(path):
    """SMF の長さ (秒): テンポの変化を含めて、いちばん遅い終わりのイベントまで"""
    import struct
    b = open(path, 'rb').read()
    ntrk, div = struct.unpack('>HH', b[10:14])
    pos, ends, tempos = 14, [], []
    for _ in range(ntrk):
        n = struct.unpack('>I', b[pos + 4:pos + 8])[0]
        i, end, tick, st = pos + 8, pos + 8 + n, 0, 0
        while i < end:
            v = 0
            while True:
                c = b[i]; i += 1; v = v << 7 | (c & 0x7f)
                if c < 0x80:
                    break
            tick += v
            c = b[i]
            if c == 0xff:
                t, ln = b[i + 1], b[i + 2]
                j = i + 3
                ln2 = 0
                k = i + 2
                while True:
                    cc = b[k]; k += 1; ln2 = ln2 << 7 | (cc & 0x7f)
                    if cc < 0x80:
                        break
                if t == 0x51:
                    tempos.append((tick, int.from_bytes(b[k:k + 3], 'big')))
                i = k + ln2
            elif c in (0xf0, 0xf7):
                k, ln2 = i + 1, 0
                while True:
                    cc = b[k]; k += 1; ln2 = ln2 << 7 | (cc & 0x7f)
                    if cc < 0x80:
                        break
                i = k + ln2
            else:
                if c & 0x80:
                    st = c; i += 1
                i += 1 if (st & 0xf0) in (0xc0, 0xd0) else 2
        ends.append(tick)
        pos = end
    last, tempos = max(ends), sorted(tempos) or [(0, 500000)]
    sec, t0, us = 0.0, 0, 500000
    for tk, tp in tempos:
        if tk > last:
            break
        sec += (tk - t0) * us / div / 1e6
        t0, us = tk, tp
    return sec + (last - t0) * us / div / 1e6


def silence():
    for port in (D.MU_PORT, D.SC_PORT):
        subprocess.run([f'{R}/local/bin/sysexio', port, SILENCE, 'wait:100'], capture_output=True)


if __name__ == '__main__':
    name, song = sys.argv[1], sys.argv[2]
    path, full = SONGS[song]
    path = song_path(path)
    if not full:                       # 長さを SMF から
        full = smf_seconds(path)
    secs = float(sys.argv[3]) if len(sys.argv) > 3 else full + 3
    if len(sys.argv) > 4:              # 区間だけ
        sys.path.insert(0, f'{R}/local/analysis/xg_hw')
        import part_levels as P
        start, secs = float(sys.argv[3]), float(sys.argv[4])
        evs = P.timed(path)
        pre = [b for t, b in evs if t < start and b[0] & 0xf0 not in (0x80, 0x90)]
        body = [(t - start, b) for t, b in evs if start <= t < start + secs]
        path = f'{R}/local/hwtest/xgdata/{name}_{song}_cut.mid'
        D.write_smf([(0.02 * k, b) for k, b in enumerate(pre)] + [(0.02 * len(pre) + 0.5 + t, b) for t, b in body], path)
        secs += 0.02 * len(pre) + 1.5
    D.sd90_mix()
    silence()
    recs = []
    for dev, inp in (('mu', D.MU_IN), ('sc', D.SC_IN)):
        out = f'{R}/local/hwtest/xgdata/{name}_{song}_{dev}.wav'
        p = subprocess.Popen([f'{R}/local/bin/audiorec', inp, str(secs), out], stdout=subprocess.PIPE, text=True)
        p.stdout.readline()
        recs.append((p, out))
    time.sleep(0.3)
    plays = [subprocess.Popen([f'{R}/local/bin/smfplay', port, path], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
             for port in (D.MU_PORT, D.SC_PORT)]
    for p, out in recs:
        p.communicate()
        print(out, flush=True)
    for p in plays:
        if p.poll() is None:
            p.terminate()
    silence()
