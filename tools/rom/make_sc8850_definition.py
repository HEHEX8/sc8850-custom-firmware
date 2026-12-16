#!/usr/bin/env python3
"""One definition of everything the SC-8850 does on MIDI input, put together from:
- the firmware's own tables (tools/rom/extract_sc8850_program.py): every SysEx address the handler
  accepts, panel names, insertion effects with their parameters and choices
- probing the firmware on the emulation (tools/firmware/sc8850_midi_probe.py): which messages act, and
  what the undocumented ones do
- the data ROM (tools/rom/sc8850_rom.py): tones, their multisamples, drum kits
- the owner's manual's MIDI implementation (local/definitions/sc8850_address_map.txt, facts only) for the
  documented names, ranges and receive switches

Names of what the manual leaves out come from the analysis (marked "source": "analysis").

    local/venv/bin/python tools/rom/make_sc8850_definition.py -o local/definitions/SC-8850_MIDI.json
"""
import argparse
import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
LOCAL = os.path.join(ROOT, 'local')

# ---- channel messages (manual, P.226-229; checked on the emulation where marked) ----

REL = 'relative: 40H = as programmed, 00H-7FH = -64..+63'
CONTROL_CHANGES = [
    (0, 'Bank Select MSB', '00-7F', None, None, 'variation number (GS "variation" = MSB in decimal); drum parts ignore program changes in banks other than 0'),
    (32, 'Bank Select LSB', '00-04', None, None, 'tone map: 0 = map chosen on the panel, 1 = SC-55, 2 = SC-88, 3 = SC-88Pro, 4 = SC-8850'),
    (1, 'Modulation', '00-7F', 0, 'Rx.MODULATION', 'effect set by the part\'s MOD parameters (40 2x 00-0A); default pitch LFO depth'),
    (5, 'Portamento Time', '00-7F', 0, None, '0 = fastest'),
    (6, 'Data Entry MSB', '00-7F', None, None, 'value for the selected RPN/NRPN'),
    (38, 'Data Entry LSB', '00-7F', None, None, 'used by RPN 00 01 / 00 05 only; ignored for NRPN'),
    (7, 'Volume', '00-7F', 100, 'Rx.VOLUME', 'part level (the same value as 40 1x 19)'),
    (10, 'Pan', '00-7F', 64, 'Rx.PANPOT', '00 = left, 40H = centre, 7F = right; on drum parts it shifts every instrument\'s pan'),
    (11, 'Expression', '00-7F', 127, 'Rx.EXPRESSION', 'part level, independent of Volume'),
    (64, 'Hold 1', '00-7F', 0, 'Rx.HOLD1', '0-63 off, 64-127 on'),
    (65, 'Portamento', '00-7F', 0, 'Rx.PORTAMENTO', '0-63 off, 64-127 on'),
    (66, 'Sostenuto', '00-7F', 0, 'Rx.SOSTENUTO', '0-63 off, 64-127 on'),
    (67, 'Soft', '00-7F', 0, 'Rx.SOFT', '0-63 off, 64-127 on'),
    (71, 'Resonance', '00-7F', 64, None, REL + ' (same value as NRPN 01 21 and 40 1x 33) [8850]'),
    (72, 'Release Time', '00-7F', 64, None, REL + ' (NRPN 01 66, 40 1x 36) [8850]'),
    (73, 'Attack Time', '00-7F', 64, None, REL + ' (NRPN 01 63, 40 1x 34) [8850]'),
    (74, 'Cutoff', '00-7F', 64, None, REL + ' (NRPN 01 20, 40 1x 32) [8850]'),
    (75, 'Decay Time', '00-7F', 64, None, REL + ' (NRPN 01 64, 40 1x 35) [8850]'),
    (76, 'Vibrato Rate', '00-7F', 64, None, REL + ' (NRPN 01 08, 40 1x 30) [8850]'),
    (77, 'Vibrato Depth', '00-7F', 64, None, REL + ' (NRPN 01 09, 40 1x 31) [8850]'),
    (78, 'Vibrato Delay', '00-7F', 64, None, REL + ' (NRPN 01 0A, 40 1x 37) [8850]'),
    (84, 'Portamento Control', '00-7F', None, None, 'source note number: the next note glides from it (legato when that note is sounding)'),
    (91, 'Reverb Send', '00-7F', 40, None, 'part reverb send (40 1x 22)'),
    (93, 'Chorus Send', '00-7F', 0, None, 'part chorus send (40 1x 21)'),
    (94, 'Delay Send', '00-7F', 0, None, 'part delay send (40 1x 2C) [8850]'),
    (98, 'NRPN LSB', '00-7F', None, 'Rx.NRPN', 'NRPN is off after power-on, GM1 and GM2 System On; on after GS Reset'),
    (99, 'NRPN MSB', '00-7F', None, 'Rx.NRPN', ''),
    (100, 'RPN LSB', '00-7F', None, 'Rx.RPN', ''),
    (101, 'RPN MSB', '00-7F', None, 'Rx.RPN', ''),
]
ASSIGNABLE = ('Any controller number 00-5F can drive the part\'s CC1 and CC2 controller slots '
              '(40 1x 1F / 40 1x 20 choose the numbers, GS defaults 16 and 17; their effects are set at 40 2x 40-4A / 50-5A)')

RPN = [
    ('00', '00', 'Pitch Bend Sensitivity', 'MSB 00-18 (0-24 semitones, default 2); LSB ignored'),
    ('00', '01', 'Master Fine Tuning', 'MSB/LSB 0000-4000-7F7F (-100..+99.99 cents)'),
    ('00', '02', 'Master Coarse Tuning', 'MSB 28-40-58 (-24..+24 semitones); LSB ignored'),
    ('00', '05', 'Modulation Depth Range', 'MSB 00-04 semitones, LSB 00-7F (0-100 cents) [8850]'),
    ('7F', '7F', 'RPN Null', 'deselects RPN/NRPN; later data entries are ignored'),
]
NRPN = [
    ('01', '08', 'Vibrato Rate', REL), ('01', '09', 'Vibrato Depth', REL), ('01', '0A', 'Vibrato Delay', REL),
    ('01', '20', 'TVF Cutoff Frequency', REL), ('01', '21', 'TVF Resonance', REL),
    ('01', '63', 'TVF & TVA Envelope Attack Time', REL), ('01', '64', 'TVF & TVA Envelope Decay Time', REL),
    ('01', '66', 'TVF & TVA Envelope Release Time', REL),
    ('18', 'rr', 'Drum Instrument Pitch Coarse', 'rr = note; 00-40-7F (-64..+63 semitones, relative)'),
    ('1A', 'rr', 'Drum Instrument TVA Level', 'rr = note; 00-7F absolute'),
    ('1C', 'rr', 'Drum Instrument Panpot', 'rr = note; 00 = random, 01-40-7F left-centre-right, absolute'),
    ('1D', 'rr', 'Drum Instrument Reverb Send', 'rr = note; 00-7F absolute'),
    ('1E', 'rr', 'Drum Instrument Chorus Send', 'rr = note; 00-7F absolute'),
    ('1F', 'rr', 'Drum Instrument Delay Send', 'rr = note; 00-7F absolute (chorus and delay send are exclusive per instrument)'),
]
OTHER_CHANNEL = [
    {'status': '8n', 'name': 'Note Off', 'notes': 'velocity ignored; drum instruments only with Rx.NOTE OFF on'},
    {'status': '9n', 'name': 'Note On', 'notes': 'velocity 01-7F; Rx.NOTE MESSAGE; drum instruments with Rx.NOTE ON'},
    {'status': 'An', 'name': 'Polyphonic Key Pressure', 'notes': 'Rx.POLY PRESSURE; effect set at 40 2x 30-3A (none by default)'},
    {'status': 'Cn', 'name': 'Program Change', 'notes': 'Rx.PROGRAM CHANGE; applies from the next note'},
    {'status': 'Dn', 'name': 'Channel Pressure', 'notes': 'Rx.CH PRESSURE; effect set at 40 2x 20-2A (none by default)'},
    {'status': 'En', 'name': 'Pitch Bend', 'notes': 'Rx.PITCH BEND; effect set at 40 2x 10-1A (pitch by default)'},
]
MODE = [
    (120, 'All Sound Off', 'silences the channel at once'),
    (121, 'Reset All Controllers', 'bend 0, pressures 0, modulation 0, expression 127, hold/portamento/sostenuto/soft off, RPN/NRPN deselected (their values kept)'),
    (123, 'All Notes Off', 'releases the channel\'s notes (hold and sostenuto still hold them)'),
    (124, 'OMNI OFF', 'as All Notes Off'),
    (125, 'OMNI ON', 'as All Notes Off; OMNI stays off'),
    (126, 'MONO', 'as All Sound Off + All Notes Off, then mode 4 (M = 1) whatever the value'),
    (127, 'POLY', 'as All Sound Off + All Notes Off, then mode 3'),
]
REALTIME = [{'status': 'FE', 'name': 'Active Sensing', 'notes': 'once received, 420 ms without messages acts as All Sound Off, All Notes Off and Reset All Controllers'}]

UNIVERSAL = [
    ('7E 7F 09 01', 'GM1 System On', 'GM initial state; Rx.BANK SELECT and Rx.NRPN off; wait 50 ms'),
    ('7E 7F 09 02', 'GM System Off', 'back to the GS initial state [8850]'),
    ('7E 7F 09 03', 'GM2 System On', 'GM2 messages and tone layout [8850]'),
    ('7E dev 06 01', 'Identity Request', 'answered with Identity Reply 7E dev 06 02 41 42 00 00 06 ss ss ss ss'),
    ('7E 7F 08 08 ff gg hh ss*12', 'Scale/Octave Tuning (1-byte)', 'channels by bitmap, 12 offsets 00-40-7F (-64..+63 cents) [8850]'),
    ('7F 7F 04 01 ll mm', 'Master Volume', 'll ignored'),
    ('7F 7F 04 03 ll mm', 'Master Fine Tuning', '0000-4000-7F7F (-100..+99.9 cents) [8850]'),
    ('7F 7F 04 04 ll mm', 'Master Coarse Tuning', 'mm 28-40-58 (-24..+24 semitones) [8850]'),
    ('7F 7F 04 05 01 01 01 01 01 pp vv', 'Global Parameter Control: Reverb', 'pp 0 type (00-04, 08), 1 time [8850]'),
    ('7F 7F 04 05 01 01 01 01 02 pp vv', 'Global Parameter Control: Chorus', 'pp 0 type, 1 rate, 2 depth, 3 feedback, 4 send to reverb [8850]'),
    ('7F 7F 09 01 0n pp rr', 'Controller Destination: Channel Pressure', 'pp 0 pitch, 1 cutoff, 2 amplitude, 3 LFO pitch, 4 LFO filter, 5 LFO amplitude [8850]'),
    ('7F 7F 09 03 0n cc pp rr', 'Controller Destination: Control Change', 'cc 01-1F, 40-5F; pp as above [8850]'),
    ('7F 7F 0A 01 0n kk nn vv', 'Key-Based Instrument Control', 'drum instruments only; nn 07 level, 0A pan, 5B reverb, 5D chorus [8850]'),
]
# universal messages probed on the emulation that the manual does not list
UNIVERSAL_PROBED = [
    ('7F 7F 09 02 0n pp rr', 'Controller Destination: Polyphonic Key Pressure', True,
     'acted on (pp 0 = pitch shifted the sound like the channel pressure form); not in the manual'),
    ('7F 7F 04 02 ll mm', 'Master Balance', False, 'ignored'),
    ('7F 7F 08 02 ...', 'MIDI Tuning: single note (real time)', False, 'ignored'),
    ('7E 7F 08 09 ...', 'Scale/Octave Tuning (2-byte)', False, 'ignored'),
]

# SysEx addresses the firmware accepts that the manual does not list, with what they did
UNDOCUMENTED_ADDRESSES = {
    '0C1000': {'name': 'SYSTEM MASTER TUNE', 'size': 4, 'range': '0000-0400-07FF (nibbles; -100..+100 cents, higher values act as 07FF)',
               'function': 'the panel\'s M.Tune: tunes the whole module like 40 00 00, but a GS Reset does not reset it',
               'evidence': 'program ROM parameter table (panel name "M.Tune"); emulation: 0000 -97 c, 0200 -42 c, 0400 0, 0600 +58 c, 07FF-0FFF +102 c; kept across GS Reset while 40 00 00 is reset'},
    '404X19': {'name': 'PART SWITCH', 'size': 1, 'range': '00 = off, 01-7F = on',
               'function': 'mutes the part at once (sounding notes too); only that part',
               'evidence': 'program ROM parameter table; emulation: 00 silenced the playing part (-77 dB within 0.2 s), 01/40/7F no change, other parts unaffected'},
    '404X30': {'name': 'PANEL TONE MODIFY: VIBRATO RATE', 'size': 1, 'range': REL},
    '404X31': {'name': 'PANEL TONE MODIFY: VIBRATO DEPTH', 'size': 1, 'range': REL},
    '404X32': {'name': 'PANEL TONE MODIFY: TVF CUTOFF', 'size': 1, 'range': REL},
    '404X33': {'name': 'PANEL TONE MODIFY: TVF RESONANCE', 'size': 1, 'range': REL},
    '404X34': {'name': 'PANEL TONE MODIFY: ATTACK TIME', 'size': 1, 'range': REL},
    '404X35': {'name': 'PANEL TONE MODIFY: DECAY TIME', 'size': 1, 'range': REL},
    '404X36': {'name': 'PANEL TONE MODIFY: RELEASE TIME', 'size': 1, 'range': REL},
    '404X37': {'name': 'PANEL TONE MODIFY: VIBRATO DELAY', 'size': 1, 'range': REL},
    '41MFRR': {'name': 'DRUM SETUP PARAMETER F (function unknown)', 'size': 1, 'range': '00-7F accepted',
               'function': 'accepted by the firmware for every key of both drum maps; no audible effect found',
               'evidence': 'program ROM parameter table (41 0F rr, 41 1F rr); emulation: values 00-7F on the snare changed neither level, pan, pitch, timbre nor envelope, with or without the insertion effect'},
}
PANEL_MODIFY_NOTE = ('a second tone-modify stage with the same panel names as 40 1x 30-37: CC 71-78, NRPN 01 xx and '
                     '40 1x 3x share one value, this one adds to it (cutoff 20H on both: brightness x0.47 each, x0.24 together)')


def load(path):
    return json.load(open(path)) if path and os.path.exists(path) else None


def manual_map(path):
    out = {}
    for line in open(path, encoding='utf-8'):
        a, size, rng, name, fmt = line.rstrip('\n').split('|', 4)
        out[a.upper()] = {'size': int(size, 16), 'range': rng, 'name': name, 'format': json.loads(fmt)}
    return out


def generic(address, scope):
    """The manual map's notation for a firmware address: 40 1x/2x/4x for parts, 41 m? rr for the
    drum maps, 20 b? pp for user tones, 21 d? rr for user drum sets."""
    a = address
    if scope == 'part' and a.startswith('40'):
        return f'40{a[2]}X{a[4:]}'
    if a.startswith('41'):
        return '41M000' if a[3] == '0' else f'41M{a[3]}RR'
    if a.startswith('20'):
        return f'20B{a[3]}PP'
    if a.startswith('21'):
        return '21D000' if a[3] == '0' else f'21D{a[3]}RR'
    return a


# families the manual describes as blocks (names and ranges from its MIDI implementation)
USER_TONE = ['SOURCE TONE MAP (1 SC-55 .. 4 SC-8850)', 'SOURCE TONE BANK (CC#00)', 'SOURCE TONE PROGRAM',
             'USER INST MODIFY 1: VIBRATO RATE', 'USER INST MODIFY 2: VIBRATO DEPTH', 'USER INST MODIFY 3: TVF CUTOFF',
             'USER INST MODIFY 4: TVF RESONANCE', 'USER INST MODIFY 5: ATTACK TIME', 'USER INST MODIFY 6: DECAY TIME',
             'USER INST MODIFY 7: RELEASE TIME', 'USER INST MODIFY 8: VIBRATO DELAY']
USER_TONE_RANGE = ['01-04', '00-7F', '00-7F'] + ['00-40-7F (-64..+63, added to the part\'s tone modify)'] * 8
USER_DRUM = ['USER DRUM SET NAME (12 ASCII)', 'PLAY NOTE', 'LEVEL', 'ASSIGN GROUP', 'PANPOT', 'REVERB SEND LEVEL',
             'CHORUS SEND LEVEL', 'Rx.NOTE OFF', 'Rx.NOTE ON', 'DELAY SEND LEVEL', 'SOURCE DRUM SET MAP (1-4)',
             'SOURCE DRUM SET PROGRAM', 'SOURCE NOTE NUMBER']
USER_DRUM_RANGE = ['20-7F', '00-7F', '00-7F', '00-7F', '00-7F', '00-7F', '00-7F', '00-01', '00-01', '00-7F', '01-04', '00-7F', '00-7F']


def family(g):
    """Name, range and note for addresses the manual gives as a block."""
    if g.startswith('0001'):
        n = int(g[4:], 16)
        return {'name': f'CHANNEL MSG RX PORT BLOCK{n:02X}', 'range': '00-03 (port A-D)',
                'notes': 'the MIDI IN port a part block listens to'}
    if g.startswith('20B'):
        i = int(g[3], 16)
        return {'name': USER_TONE[i], 'range': USER_TONE_RANGE[i],
                'notes': 'user instrument: b = 0/1 (variation 64/65), pp = program'} if i < len(USER_TONE) else None
    if g.startswith('21D'):
        i = int(g[3], 16)
        return {'name': USER_DRUM[i], 'range': USER_DRUM_RANGE[i],
                'notes': 'user drum set: d = 0/1 (set 65/66), rr = note'} if i < len(USER_DRUM) else None
    if g == '401X18':
        return {'name': 'PITCH OFFSET FINE (2nd byte)', 'range': '00-0F',
                'notes': 'the manual lists 40 1x 17 as 2 bytes; the firmware takes each byte at its own address'}
    return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('-o', '--output', required=True)
    ap.add_argument('--program', default=os.path.join(LOCAL, 'definitions', 'sc8850_program.json'))
    ap.add_argument('--probe', nargs='*', default=[os.path.join(LOCAL, 'definitions', 'probe_small.json'),
                                                  os.path.join(LOCAL, 'definitions', 'probe_params.json')])
    ap.add_argument('--tones', default=os.path.join(LOCAL, 'rom_8850map.json'))
    ap.add_argument('--kits', default=os.path.join(LOCAL, 'rom_kits.json'))
    ap.add_argument('--manual-map', default=os.path.join(ROOT, 'local', 'definitions', 'sc8850_address_map.txt'))
    a = ap.parse_args()

    prog = load(a.program)
    probes = [r for p in a.probe for r in (load(p) or [])]
    man = manual_map(a.manual_map)

    acted = {}
    for r in probes:
        if r['kind'] == 'cc' and r.get('effect'):
            acted.setdefault(('cc', r['cc']), []).append(r['value'])
        if r['kind'] in ('nrpn', 'rpn') and r.get('effect'):
            acted.setdefault((r['kind'], '%02X' % r['msb'], '%02X' % r['lsb'] if r['part'] == 'melodic' else 'rr'), True)

    out = {'device': 'Roland SC-8850', 'modelIds': {'42': 'GS (the only model ID the parameter handler accepts)',
                                                     '45': 'display data (10 00 00)'},
           'deviceId': '10H by default (00-1F settable); Identity Reply uses the module\'s own ID',
           'sources': ['SC-8850 control program ROM (parameter table, panel names, effect tables)',
                       'probing the firmware on the 88EmuCli emulation (every CC, RPN, NRPN, model ID)',
                       'SC-8850 data ROM (tones, multisamples, drum kits)',
                       'SC-8850 owner\'s manual MIDI implementation (names, ranges, receive switches)'],
           'channelMessages': OTHER_CHANNEL}

    ccs = []
    for cc, name, rng, default, rx, notes in sorted(CONTROL_CHANGES):
        e = {'cc': cc, 'name': name, 'range': rng, 'notes': notes, 'source': 'manual'}
        if default is not None:
            e['default'] = default
        if rx:
            e['receiveSwitch'] = rx
        if ('cc', cc) in acted:
            e['verified'] = 'acted on the emulation'
        ccs.append(e)
    probed_ccs = {k[1] for k in acted if k[0] == 'cc'}
    documented = {c[0] for c in CONTROL_CHANGES}
    extra = sorted(probed_ccs - documented)
    out['controlChanges'] = ccs
    out['controlChangeNotes'] = [ASSIGNABLE, f'probe: of CC 0-119 only documented numbers changed the sound in the reset state'
                                 + (f'; also {extra}' if extra else '') + ' (portamento, sostenuto and the vibrato controls need a sounding note or a vibrato tone to show)']
    out['rpn'] = [{'msb': m, 'lsb': l, 'name': n, 'value': v, 'source': 'manual',
                   **({'verified': 'acted on the emulation'} if ('rpn', m, l) in acted else {})} for m, l, n, v in RPN]
    out['nrpn'] = [{'msb': m, 'lsb': l, 'name': n, 'value': v, 'source': 'manual',
                    **({'verified': 'acted on the emulation'} if ('nrpn', m, l) in acted else {})} for m, l, n, v in NRPN]
    undoc_param = sorted({(k[1], k[2]) for k in acted if k[0] in ('nrpn', 'rpn')} -
                         {(m, l) for m, l, *_ in NRPN} - {(m, l) for m, l, *_ in RPN})
    out['parameterNumberNotes'] = [f'probe: all 16384 NRPN and RPN numbers were sent (data 00H / 7FH) on a melodic part and '
                                   f'NRPN MSB 00-7F with a drum key on a drum part; beyond the manual\'s: {undoc_param or "none"}']
    out['channelModeMessages'] = [{'cc': c, 'name': n, 'notes': t} for c, n, t in MODE]
    out['systemRealtime'] = REALTIME
    out['universalSysEx'] = [{'bytes': b, 'name': n, 'notes': t, 'source': 'manual'} for b, n, t in UNIVERSAL] + \
        [{'bytes': b, 'name': n, 'supported': s, 'notes': t, 'source': 'analysis'} for b, n, s, t in UNIVERSAL_PROBED]
    out['rolandSysEx'] = {'format': 'F0 41 dev 42 cmd aa bb cc [data | ss tt uu] sum F7',
                          'commands': {'11': 'RQ1 data request (address, size)', '12': 'DT1 data set'},
                          'checksum': '(128 - (sum of address and data bytes) mod 128) mod 128',
                          'partBlocks': 'x in 40 1x / 2x / 4x: 0 = part 10, 1-9 = parts 1-9, A-F = parts 11-16, of the port the message arrives on (the manual maps Port-A)',
                          'drumMaps': 'm in 41 m?: 0 = drum map 1, 1 = drum map 2'}

    # every address the firmware's parameter table has
    params, done = [], set()
    for p in prog['parameterIds']:
        if p['address'] == 'FFFFFF':
            continue
        g = generic(p['address'], p['scope'])
        if g in done and not g.startswith('0001') and 'X' not in g:
            continue          # one row per address pattern (drum maps 1/2, user banks 0/1)
        if g in done:
            continue
        done.add(g)
        e = {'id': p['id'], 'address': g, 'size': p['size'], 'scope': p['scope']}
        m = man.get(g) or man.get(p['address'])
        if m:
            e.update(name=m['name'], range=m['range'], format=m['format'], source='manual + firmware table')
        elif g in UNDOCUMENTED_ADDRESSES or p['address'] in UNDOCUMENTED_ADDRESSES:
            u = UNDOCUMENTED_ADDRESSES.get(g) or UNDOCUMENTED_ADDRESSES[p['address']]
            e.update({k: v for k, v in u.items() if k != 'size'}, source='analysis', documented=False)
            if g.startswith('404X3'):
                e['function'] = PANEL_MODIFY_NOTE
        elif family(g):
            e.update(family(g), source='manual (block) + firmware table')
        else:
            e['source'] = 'firmware table'
        if p.get('panelNames'):
            e['panelNames'] = p['panelNames']
        params.append(e)
    # the manual's rows the table covers by one entry per block (ranges) are kept as they are
    seen = {e['address'] for e in params}
    for addr, m in man.items():
        if addr not in seen:
            e = {'address': addr, 'size': m['size'], 'name': m['name'], 'range': m['range'],
                 'format': m['format'], 'source': 'manual'}
            if addr == '400000':
                e['notes'] = ('not in the firmware parameter table (handled on its own); acts on the emulation '
                              '(00 0C 00 00: +100 cents) and is reset by GS Reset, unlike 0C 10 00')
            params.append(e)
    out['rolandSysEx']['parameters'] = sorted(params, key=lambda e: e['address'])
    out['behaviorNotes'] = [
        'Idle output: the effect processors settle on a constant value (a limit cycle) that shows as a DC offset with '
        '±1 LSB of noise on the digital output (about -1082/2^23 on a unit). Setting the reverb, chorus and delay '
        'levels (40 01 33, 40 01 3A, 40 01 58) all to 0 clears it to digital silence; GS Reset, All Sound Off, '
        'changing effect types or master volume do not.',
        'Tone modify: CC 71-78, NRPN 01 08-66 and 40 1x 30-37 write the same per-part values; 40 4x 30-37 is a '
        'separate stage (the panel\'s) that adds to them; user instruments (20 b3-bA) add a third.',
        'Only model ID 42H is accepted for parameter addresses (every ID 00-7F tried on 40 00 04).',
        'Drum kits: keys a kit does not define sound as the base kit\'s.',
        'Key-Based Instrument Control acts on drum parts only (ignored on a melodic part).',
    ]
    out['rolandSysEx']['undocumented'] = [dict(address=k, **v) for k, v in UNDOCUMENTED_ADDRESSES.items()]

    # insertion effects straight from the firmware
    out['insertionEffects'] = {'typeAddress': '40 03 00 (2 bytes)', 'parameterAddresses': '40 03 03-16 (params 1-20), 17-19 sends to reverb/chorus/delay, 1B-1E EFX control sources and depths',
                               'marks': {'+': 'moved by EFX CONTROL', '#': 'output / alternate EFX CONTROL target'},
                               'rawNote': ('"raw": [argument, maximum] as the firmware stores them; the 126-step times and '
                                           'rates are shown through value tables (ms / Hz) not decoded here: the owner\'s '
                                           'manual lists them (P.225)'),
                               'types': [t for t in prog['effectTypes'] if t['name']]}

    tones, kits = load(a.tones), load(a.kits)
    if tones:
        out['toneMap8850'] = [{'program': t['program'] + 1, 'msb': t['msb'], 'lsb': t['lsb'], 'name': t['name'],
                               'partials': [{'multisample': p['msName'], 'velocity': p['velocity'],
                                             'zones': [[z['lo'], z['hi'], z['root']] for z in p['zones']]} for p in t['partials']],
                               'velocitySplits': t['velocitySplits'], 'zoneStarts': t['zoneStarts']} for t in tones]
    if kits:
        out['drumKits'] = [{'number': k['number'], 'name': k['name'],
                            'keys': [{x: e[x] for x in ('key', 'instrument', 'level', 'pitch', 'group', 'pan', 'reverb', 'chorus', 'delay')}
                                     for e in k['keys']]} for k in kits['kits']]
        out['drumKitNotes'] = ('the ROM kit tables list only what a kit defines; keys it leaves out sound as the base '
                               'kit\'s (confirmed on the emulation: STANDARD 2 keys 0-15 are STANDARD 1\'s)')
    json.dump(out, open(a.output, 'w'), ensure_ascii=False, indent=1)
    n = len(out['rolandSysEx']['parameters'])
    print(f"{len(ccs)} CCs, {len(out['rpn'])} RPN, {len(out['nrpn'])} NRPN, {len(out['universalSysEx'])} universal, "
          f"{n} SysEx parameters ({len(UNDOCUMENTED_ADDRESSES)} undocumented), {len(out['insertionEffects']['types'])} EFX types")


if __name__ == '__main__':
    main()
