#!/usr/bin/env python3
"""SMF Capture Studio の EffectSilence と同じ前処理を曲に足して、区間を両機で録る (A04 が鳴らない件の再現)。
リセットの 60 ms 後と最後のエフェクト書き込みの後に 40 01 33 / 3A / 58 = 0、最初のノートの直前に 64 と曲の書き込みを送り直す。

    local/venv/bin/python local/analysis/a4_level/effsilence_cut.py 名前 曲.mid 長さ [none|off|nodelay|norestore|cd|full]
"""
import os
import subprocess
import sys
import time

R = os.path.abspath(__file__).split('/local/')[0]
sys.path.insert(0, f'{R}/local/analysis/scr5_compare')
sys.argv, ARGS = sys.argv[:1], sys.argv[1:]
import dual as D  # noqa: E402


def dt1(addr, val):
    body = list(addr) + [val]
    return bytes([0xf0, 0x41, 0x10, 0x42, 0x12] + body + [(128 - sum(body) % 128) % 128, 0xf7])


def levels(v, addrs=(0x33, 0x3a, 0x58)):
    return [dt1((0x40, 0x01, a), v) for a in addrs]


def is_reset(b):
    return b[:5] == b'\xf0\x41\x10\x42\x12' and b[5:8] == b'\x40\x00\x7f' or b[:4] == b'\xf0\x7e\x7f\x09'


def is_eff(b):
    return len(b) >= 10 and b[:5] == b'\xf0\x41\x10\x42\x12' and b[5] == 0x40 and b[6] == 0x01 and 0x30 <= b[7] <= 0x5a


def silence(evs, mode):
    """evs = (秒, バイト列, ポート)。Capture Studio の silencingEffectsUntilFirstNote と同じ形"""
    first = next(i for i, (t, b, p) in enumerate(evs) if b[0] & 0xf0 == 0x90 and b[2])
    note_t, pre, replay, lport = evs[first][0], [], [], evs[first][2]
    addrs = (0x33, 0x3a) if mode == 'nodelay' else (0x33, 0x3a, 0x58)
    last = max([i for i in range(first) if is_eff(evs[i][1])], default=-1)
    for i, (t, b, p) in enumerate(evs[:first]):
        pre.append((t, b, p))
        if is_reset(b):
            replay, lport = [], p
            pre += [(min(t + 0.06, note_t), m, p) for m in levels(0, addrs)]
        elif is_eff(b):
            replay.append((t, b, p))
            if i == last:
                pre += [(t, m, p) for m in levels(0, addrs)]
    restore = [] if mode == 'norestore' else [m for m in levels(64, addrs)] + [b for _, b, _ in replay]
    at = max(evs[first - 1][0] if first else 0, note_t - sum(len(m) for m in restore) * 10 / 31250 - 0.002)
    out = pre + [(at, m, lport) for m in restore]
    out.sort(key=lambda e: e[0])
    return out + evs[first:]


if __name__ == '__main__':
    name, song, secs = ARGS[0], ARGS[1], float(ARGS[2])
    mode = ARGS[3] if len(ARGS) > 3 else 'off'
    evs = D.events_with_port(song)
    if mode not in ('none', 'cd'):
        evs = silence(evs, mode)
    if mode in ('cd', 'full'):
        # Capture Studio: パニックを 4 ポートへ、使っていないポート C / D に GS リセット、曲は 0.25 秒あと
        gs = bytes.fromhex('f041104212 40007f00 41f7'.replace(' ', ''))
        head = [(0.0, bytes([0xb0 | c, cc, 0]), p) for p in range(4) for c in range(16) for cc in (120, 121, 123)]
        head += [(0.05, gs, p) for p in (2, 3)]
        evs = head + [(t + 0.3, b, p) for t, b, p in evs]
    evs = [e for e in evs if e[0] < secs] + [(secs, bytes([0xb0 | c, 0x7b, 0]), p) for p in (0, 1) for c in range(16)]
    smf = f'{R}/local/analysis/a4_level/rec/{name}.mid'
    os.makedirs(os.path.dirname(smf), exist_ok=True)
    D.write_smf(evs, smf)
    D.HERE = os.path.dirname(os.path.dirname(smf)) + '/a4_level'
    if os.environ.get('NORESET'):
        # 本体を初期化しない (Capture Studio と同じく曲の GS リセットだけ)。SC-8850 だけ録る
        wav = f'{R}/local/analysis/a4_level/rec/{name}_sc.wav'
        rec = subprocess.Popen([f'{R}/local/bin/audiorec', 'SC-8850 Capture', str(secs + 3), wav], stdout=subprocess.PIPE, text=True)
        rec.stdout.readline()
        time.sleep(0.3)
        play = subprocess.Popen([f'{R}/local/bin/smfplay', 'SC-8850 Part', smf], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        rec.communicate()
        play.wait()
        print(wav)
    else:
        # dual.py の録音の手順をそのまま (切り出しはしない)
        subprocess.run([f'{R}/local/venv/bin/python', f'{R}/local/analysis/scr5_compare/dual.py', name, smf, '0', str(secs + 0.5)])
