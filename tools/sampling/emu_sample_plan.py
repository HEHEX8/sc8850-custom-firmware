#!/usr/bin/env python3
"""Samples a plan on the emulator instead of the module: the "virtual" twin of
`I2SCapture --sample-tones plan.json outdir` (planned mode), written in the same layout (tone.json,
kKKK_vVVV.wav, index.jsonl) so tools/sf2/make_sf2.py and tools/sf2/zone_merge.py use it unchanged.

    local/venv/bin/python tools/sampling/emu_sample_plan.py <outdir> plan1.json [plan2.json ...] [-j 14]

The emulator is the instrumented gearmulator SC-8850 (local/xptrace, voice-control tick 100 Hz, the
timer fix of gearmulator PR #308). Against the hardware takes its level curves agree to <= 0.1 dB and
its 1/3-octave spectra to ~0.0 dB for most tones; waveforms of tones with LFOs differ in phase only.
Each tone is one emulator run, set up exactly as the hardware sampler does (GS reset, master tune and
part settings, effect levels 0 -> idle output exact digital zero; controller reset, CC7/11 127, pan 64,
sends 0) and recorded note by note: melodic notes held adaptively (xptrace `holdadaptive`, the same
rule as ToneSampler.adaptiveRelease), drums for the plan's hold; after note-off until the output is
digital zero again (`waitzero`, All Sound Off after the plan's release time). The emulator's output
is the module's I2S level (EMU_GAIN 1) and is kept as the 24-bit integers it produces.
Resumable: a tone with a tone.json is skipped.
"""
import argparse
import json
import os
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ProcessPoolExecutor

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
import xp_probe as X  # noqa: E402

SR = 32000
EMU_GAIN = 1.0           # module I2S / emulator output at the same settings (an earlier 1.6139 = +4.16 dB was
                         # CC7 100 vs 127, (127/100)^2)
RELEASE_MIN = float(os.environ.get('EMU_RELEASE_MIN', '0'))   # 離鍵後に待つ上限の下限 (s、実機の録り直しで延ばした余韻に合わせる)
LEAD = 1300              # zero frames before note-on, about what the hardware takes have
FULL = (1 << 23) - 1


def write_wav24(path, x):
    """x: int32 array (frames, 2), written as 24-bit PCM stereo."""
    b = x.astype('<i4').view(np.uint8).reshape(-1, 4)[:, :3].tobytes()
    hdr = (b'RIFF' + (36 + len(b)).to_bytes(4, 'little') + b'WAVEfmt ' + (16).to_bytes(4, 'little')
           + (1).to_bytes(2, 'little') + (2).to_bytes(2, 'little') + SR.to_bytes(4, 'little')
           + (SR * 6).to_bytes(4, 'little') + (6).to_bytes(2, 'little') + (24).to_bytes(2, 'little')
           + b'data' + len(b).to_bytes(4, 'little'))
    tmp = path + '.tmp'
    with open(tmp, 'wb') as f:
        f.write(hdr)
        f.write(b)
    os.replace(tmp, path)


def notes_of(t):
    """[(key, velocity, extra)] in recording order, as ToneSampler.runPlanned."""
    out = []
    if t['drum']:
        for k in t.get('drumKeys', []):
            if 'sameAs' in k:
                continue
            for l in k.get('layers', []):
                out.append((k['key'], l['velocity'], {'drumKey': k, 'layer': l}))
    else:
        for l in t.get('layers', []):
            for z in t.get('zones', []):
                out.append((z['root'], l['velocity'], {'layer': l, 'zone': z}))
    return out


def given_holds(t, holds_root):
    """実機テイクの保持時間 (鍵, ベロシティ) → 秒。テイクの横の JSON から (--holds)。"""
    out = {}
    if not holds_root or t['drum']:
        return out
    d = os.path.join(holds_root, t['id'].split('/')[-1])
    for key, vel, _ in notes_of(t):
        p = os.path.join(d, f'k{key:03d}_v{vel:03d}.json')
        if os.path.exists(p):
            h = json.load(open(p)).get('hold')
            if h:
                out[(key, vel)] = float(h)
    return out


def script_for(t, notes, given=None):
    ch = 9 if t['drum'] else 0
    lines = ['writes 0', 'quiet']          # xptrace writes audio from the first command unless told otherwise
    for m in X.normalize_state():
        lines.append('midi ' + X.hexs(m))
    lines.append(f'wait {int(0.3 * SR)}')
    for cc, v in ((121, 0), (0, t['msb']), (32, t['lsb'])):
        lines.append('midi ' + X.hexs(bytes([0xB0 | ch, cc, v])))
    lines.append('midi ' + X.hexs(bytes([0xC0 | ch, t['program']])))
    for cc, v in ((7, 127), (11, 127), (10, 64), (91, 0), (93, 0), (94, 0)):
        lines.append('midi ' + X.hexs(bytes([0xB0 | ch, cc, v])))
    lines.append(f'wait {int(0.3 * SR)}')
    lines += ['mark start', 'audio']
    for key, vel, _ in notes:
        lines.append(f'mark n {key} {vel}')
        lines.append('midi ' + X.hexs(bytes([0x90 | ch, key, vel])))
        if t['drum']:
            lines.append(f'wait {int(round(t["hold"] * SR))}')
            lines.append('midi ' + X.hexs(bytes([0x80 | ch, key, 0])))
        elif given and (key, vel) in given:
            # 実機テイクと同じ時間だけ押さえる (条件をそろえる)
            lines.append(f'wait {int(round(given[(key, vel)] * SR))}')
            lines.append('midi ' + X.hexs(bytes([0x80 | ch, key, 0])))
        else:
            lines.append(f'holdadaptive {ch} {key} {int(round(t["hold"] * SR))}')
        lines.append(f'waitzero {int(round(max(t["release"], RELEASE_MIN) * SR))} {ch}')
        lines.append(f'mark e {key} {vel}')
    return lines


def run_tone(args):
    t, out, holds_root = args
    tone_dir = os.path.join(out, t['id'])
    if os.path.exists(os.path.join(tone_dir, 'tone.json')):
        return t['id'], 'skipped', 0
    notes = notes_of(t)
    if not notes:
        return t['id'], 'no notes', 0
    given = given_holds(t, holds_root)
    t0 = time.time()
    tmp = tempfile.mkdtemp()
    tr, wav = os.path.join(tmp, 't.trace'), os.path.join(tmp, 't.raw')
    subprocess.run([X.DRIVER, X.ROMS, X.WAVE, tr, wav], input='\n'.join(script_for(t, notes, given)) + '\n',
                   text=True, check=True, capture_output=True)
    start, ons, ends, holds, cuts = None, [], [], [], []
    for line in open(tr):
        if not line.startswith('#'):
            continue
        p = line.split()
        at = int(p[1])
        if p[2:4] == ['mark', 'start']:
            start = at
        elif p[2:4] == ['mark', 'n']:
            ons.append(at)
        elif p[2:4] == ['mark', 'e']:
            ends.append(at)
        elif p[2] == 'hold':
            holds.append(int(p[3]) / SR)
        elif p[2] == 'zero':
            cuts.append(p[3] == 'cut=1')
    a = np.fromfile(wav, np.float32).reshape(-1, 2)
    os.remove(tr)
    os.remove(wav)
    os.rmdir(tmp)
    # back to the integers the emulator produced, then to the module's level
    x = np.clip(np.round(a.astype(np.float64) * 8388608.0 * EMU_GAIN), -FULL - 1, FULL).astype(np.int32)
    os.makedirs(tone_dir, exist_ok=True)
    index = []
    # 実機の保持で押さえた音は xptrace が hold を記録しないので、こちらで差し込む
    if given:
        it = iter(holds)
        holds = [given[(k, v)] if (k, v) in given else next(it) for k, v, _ in notes if not t['drum']]
    hi = iter(holds)
    recorded = []
    for (key, vel, extra), on, end, cut in zip(notes, ons, ends, cuts):
        s = max(0, on - start - LEAD)
        seg = x[s:end - start]
        name = f'k{key:03d}_v{vel:03d}.wav'
        write_wav24(os.path.join(tone_dir, name), seg)
        peak = int(np.abs(seg.astype(np.int64)).max()) if len(seg) else 0
        peak_db = round(20 * np.log10(peak / (1 << 23)), 1) if peak else -200.0
        n = {'file': name, 'peakDb': peak_db, 'tailCut': bool(cut), 'clipped': bool(peak >= FULL)}
        hold = None if t['drum'] else next(hi)
        if hold is not None:
            n['hold'] = round(hold, 3)
            with open(os.path.join(tone_dir, name[:-4] + '.json'), 'w') as f:
                json.dump({'hold': round(hold, 3)}, f)
        recorded.append((key, vel, extra, n))
        index.append({'tone': t['id'], 'key': key, 'velocity': vel, 'file': f"{t['id']}/{name}", 'frames': len(seg),
                      'short': False, 'hold': hold if hold is not None else t['hold'],
                      'released': 'timeout' if cut else 'silent', 'peakDb': peak_db, 'clipped': n['clipped']})
    info = {'id': t['id'], 'name': t['name'], 'msb': t['msb'], 'lsb': t['lsb'], 'program': t['program'],
            'drum': t['drum'], 'sampleRate': SR, 'bits': 24, 'volume': 127, 'hold': t['hold'], 'source': 'emulator'}
    if t['drum']:
        keys, by_key = [], {}
        for key, vel, extra, n in recorded:
            l = extra['layer']
            n = n | {'velocity': vel, 'lo': l.get('lo'), 'hi': l.get('hi')}
            if 'filter' in l:
                n['filter'] = l['filter']
            by_key.setdefault(key, (extra['drumKey'], []))[1].append(n)
        for k in t.get('drumKeys', []):
            if 'sameAs' in k:
                keys.append({'key': k['key'], 'sameAs': k['sameAs']})
            elif k['key'] in by_key:
                v = k.get('velocity') or {}
                keys.append({'key': k['key'], 'sweep': v.get('sweep', []), 'starts': v.get('starts', []),
                             'determined': True, 'notes': by_key[k['key']][1]})
        info['keys'] = keys
    else:
        layers = []
        for l in t.get('layers', []):
            zs = [n | e['zone'] for key, vel, e, n in recorded if e['layer'] is l]
            layer = {'lo': l.get('lo', 1), 'hi': l.get('hi', 127), 'velocity': l['velocity'], 'zones': zs}
            if 'filter' in l:
                layer['filter'] = l['filter']
            layers.append(layer)
        info['velocity'] = t.get('velocity') or {}
        info['layers'] = layers
    with open(os.path.join(tone_dir, 'index.part.jsonl'), 'w') as f:
        for e in index:
            f.write(json.dumps(e, sort_keys=True) + '\n')
    tmpj = os.path.join(tone_dir, 'tone.json.tmp')
    with open(tmpj, 'w') as f:
        json.dump(info, f, indent=2, sort_keys=True)
    os.replace(tmpj, os.path.join(tone_dir, 'tone.json'))     # last: marks the tone done
    return t['id'], f'{len(recorded)} notes, {sum(cuts)} tails cut', time.time() - t0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('out')
    ap.add_argument('plans', nargs='+')
    ap.add_argument('-j', '--jobs', type=int, default=len(os.sched_getaffinity(0)) if hasattr(os, 'sched_getaffinity') else os.cpu_count())
    ap.add_argument('--only', action='append', help='tone ids (glob)')
    ap.add_argument('--holds', help='実機テイクの根 (例 planned_hw/8850Map): 旋律の音を各テイクの保持時間で離鍵する')
    a = ap.parse_args()
    import fnmatch
    tones = []
    for p in a.plans:
        tones += json.load(open(p))['tones']
    if a.only:
        tones = [t for t in tones if any(fnmatch.fnmatch(t['id'], x) for x in a.only)]
    t0 = time.time()
    done = 0
    with ProcessPoolExecutor(a.jobs) as ex:
        for tid, msg, sec in ex.map(run_tone, [(t, a.out, a.holds) for t in tones]):
            done += 1
            el = time.time() - t0
            print(f'[{done}/{len(tones)}] {tid}: {msg} ({sec:.0f} s)  elapsed {el / 60:.1f} min, '
                  f'eta {el / done * (len(tones) - done) / 3600:.1f} h', flush=True)


if __name__ == '__main__':
    main()
