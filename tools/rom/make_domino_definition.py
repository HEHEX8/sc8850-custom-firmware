#!/usr/bin/env python3
"""Domino instrument definition (音源定義ファイル) for the Roland SC-8850, built from this project's own analysis.

Domino (Takabo Soft) reads one ModuleData XML file per module, in Shift_JIS (CP932). This writes one for the
SC-8850 from the project's data only; the official Takabo file (local/instruments/SC-8850.domino.xml) was used
as a format reference and to cross-check, not as a source. Inputs (all repo-local):

- local/definitions/SC-8850_MIDI.json (tools/rom/make_sc8850_definition.py): the EFX type table of the program ROM
  (0x26E60, 65 types with Thru), the firmware's SysEx parameter table (every address a macro sends is checked
  against it), universal SysEx
- local/definitions/sc8850_efx.json: the owner's manual EFX numbers and names
- local/definitions/sc8850_efx_domino.json: the EFX parameter pages re-read from the program ROM R01678145 with
  the display-format-0 items that tools/rom/extract_sc8850_program.py drops (28 parameters of 2V/FB P.Shifter,
  Lo-Fi 1/2, Kbd Multi), the ROM value-label lists, the per-type defaults read back from the firmware RAM on the
  88emu emulation, and the EFX type names the LCD shows (data ROM 0x197998)
- local/definitions/sc8850_maps_all.json: the four tone maps (LSB 1 SC-55, 2 SC-88, 3 SC-88Pro, 4 SC-8850,
  with the CM-64 banks MSB 126/127 in all four), decoded from the data ROM selector tables (0x109DCE, 0xFC4CE)
  and checked on the emulation (81,920 selections); names = the LCD display list (data ROM 0x14C78C); plus the
  GM2 bank, the user instruments and the undocumented LSB 119 map
- local/definitions/sc8850_kits_all.json: every kit of every map with the keys that sound (every key of every
  kit played on the emulation), key names from the LCD list (data ROM 0x15C398); kit names = the kit record
  name the LCD shows. Two kits reuse a ROM kit whose keys have no name of their own in that map, and there the
  LCD shows another kit's names or '--------' (emulated LCD, all 128 keys of all 155 kits): CM-64/32L (PC 128)
  is ROM kit 37 in every map, so its keys take the SC-55 map names ('CM Kick', 'CM Snare', ...); the SC-88Pro
  TR-808 is ROM kit 11 like the SC-8850 TR-808, so its keys 97-127 take the SC-8850 map names

Facts from emulator runs that decide ranges and defaults (sc8850-dev:/root/domino_work/dm_mapping, xc_cc, maps):
- only device ID 10H is accepted (7FH broadcast too is ignored), so every Roland message uses 41 10 42 12
- 40 1x/2x/4x address the part of the port the message arrives on; Domino sends a track's events to the
  track's port, so #1RCH/#2RCH/#4RCH reach all 64 parts A01-D16
- 00 00 7F 01 gives the same state as GS Reset: there is no SC-88 mode; SC-88 compatibility = tone maps
- out-of-range values: clamped (Pre-LPF, key shift, CC1/2 numbers, assign mode, output) or ignored
  (delay time 00/74-7F, ratio 00/79-7F, part mode > 2, LSB-0 map 00/> 4, EFX assign > 1): Min/Max follow that
- drum instrument settings (41 m? rr, NRPN 18-1F rr) return to the kit's values on a Program Change
- 41 mF rr (undocumented) selects chorus (0) or delay (1) send per drum instrument (audio test)
- a program change to a variation that does not exist is ignored (the part keeps its tone), in every map
- the reverb/chorus/delay levels at 0 (40 01 33/3A/58) are the only way to get digital silence
- 40 4x 00 (TONE MAP NUMBER) is stored but never used to pick a tone (any order with PC, emulator audio), so no
  macro sends it; 40 4x 01 (the map of LSB 0) works
- 0C 10 00 (panel M.Tune) is clamped to 0018H-07E8H (+-100.0 cent, linear), also writes 40 00 00, and is what a
  GS Reset / GM On puts back into 40 00 00
- GM2 controller destination (7F 7F 09 0x) values are stored unclamped (pitch/cutoff/amp neutral = 40H), and
  the CC form reuses the part's CC2 slot (40 1x 20, 40 2x 50-5A)
- an EFX type value outside the type table selects Thru

Sync (MIDI機器の状態を合わせる): one synced macro per parameter. Channel messages (CC, RPN, NRPN) and the SysEx
parameters without a channel-message route are synced; SysEx copies of a CC/RPN parameter, universal copies of
a GS parameter, type selectors, and the per-type EFX macros (many macros per address, send order undocumented)
are not. The generic EFX parameters 1-19 and the shared Level/sends are synced instead.

EFX: every type folder holds its type-set macro and one macro per parameter of that type (name, range, default
and control-source mark of that type), so a macro's memo is right wherever it is inserted from and this repo's
MIDI monitor (which reads the type from the folder) labels every parameter. Only the parameters that mean the
same in every type are shared through links: Level (40 03 16) and the three sends (40 03 17-19).

Display language (the user's rule): Japanese everywhere, except where English reads better than katakana
(effect and synth terms: Reverb, Chorus, Delay, EQ, EFX, Pan, Expression, Cutoff, LFO, TVF, Pitch Bend, ...,
MIDI message names). Tone, kit and drum instrument names stay as the module shows them.

    python3 tools/rom/make_domino_definition.py                  # writes local/instruments/SC-8850_analysis.domino.xml
    python3 tools/rom/make_domino_definition.py -o OUT.xml
    python3 tools/rom/make_domino_definition.py --check FILE.xml # only check an existing file

The checks (always run after writing): Shift_JIS (CP932, JIS X 0208 only) round trip, strict XML parse, unique
IDs and resolvable links/tables/templates, Data grammar, Roland checksum brackets exactly around address + data,
every Roland address present in the firmware parameter table, value ranges fit the bytes sent, (MSB, LSB, PC)
unique across maps, table-valued defaults/links/template values are table entries, no two synced macros with
the same Data, no link to a type-specific EFX macro, no '\\n' in folder memos, no katakana for the effect terms
the user wants in English.
"""
import argparse
import collections
import json
import math
import os
import re
import sys
import xml.etree.ElementTree as ET

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
DEFS = os.path.join(ROOT, 'local', 'definitions')
OUT = os.path.join(ROOT, 'local', 'instruments', 'SC-8850_analysis.domino.xml')

MODULE = {'Name': 'SC-8850 (解析版)', 'Folder': 'Roland', 'Priority': '101', 'FileCreator': 'HEHEX8 / SMF Capture Studio (SC-8850 ROM・ファーム解析)',
          'FileVersion': '1.00', 'WebSite': 'https://github.com/HEHEX8/smf-capture-studio'}

DEV = '10H'   # the only device ID the firmware accepts (emulator: 7F/00/11/1F ignored)


def rsx(addr, data):
    """Roland DT1. Domino sums the bytes between [ and ] and puts the checksum where ] is."""
    return '@SYSEX F0H 41H %s 42H 12H [ %s %s ] F7H' % (DEV, addr, data)


def hx(v):
    return '%02XH' % v


def V(mn=0, mx=127, default=None, offset=0, table=None, typ=None, name=None):
    d = {'min': mn, 'max': mx}
    if offset:
        d['offset'] = offset
    if default is not None:
        d['default'] = default
    if table is not None:
        d['tableId'] = table
    if typ:
        d['type'] = typ
    if name:
        d['name'] = name
    return d


def KEY(default=36):
    return {'min': 0, 'max': 127, 'default': default, 'type': 'Key', 'name': 'ノート'}


# event-list colours
C_SYS, C_REV, C_EFX, C_PART, C_VOL, C_PAN, C_PB, C_MOD, C_CC = '#800000', '#006600', '#008080', '#000099', '#CC0000', '#0066CC', '#0FA806', '#1C1CFB', '#333333'
C_DRUM, C_SCALE, C_UNDOC, C_USER, C_GM2 = '#993300', '#660099', '#666666', '#996600', '#006666'

# CCM IDs used across sections (0-127 are the CC numbers themselves)
ID_PB, ID_PBR, ID_RPN_NULL = 130, 140, 144
ID_GM_ON, ID_GS_RESET, ID_GM2_ON, ID_GM_OFF, ID_MODE_SET = 200, 201, 202, 203, 204
ID_REV_TYPE, ID_REV_LEVEL, ID_CHO_TYPE, ID_CHO_LEVEL, ID_DLY_TYPE, ID_DLY_LEVEL = 220, 223, 227, 229, 240, 248
ID_EFX_TYPE, ID_EFX_LEVEL = 260, 280       # 261-279 generic EFX parameters 1-19, 280 = parameter 20 (Level)
ID_PART_MODE, ID_EFX_ASSIGN, ID_LSB0_MAP, ID_BLOCK_PORT = 302, 320, 323, 212
ID_LSB0_MAP_GATE = 433
ID_SCALE = 437
ID_UNDOC, ID_GM2 = 450, 461                # 450-460, 461-481
ID_EFX_THRU = 484                          # 485-1254: EFX type-set and per-type parameter macros
ID_EFX_LAST = 1254
ID_USER = 1255                             # 1255-1300: user instruments and user drum sets


class Definition:
    def __init__(self):
        self.tables = collections.OrderedDict()
        self.ccms = collections.OrderedDict()
        self.folders = []
        self.templates = []
        self.efx_types = []
        self.default = None
        self.instruments = []   # [(map name, [(pc, pcname, [(msb, lsb, name)])])]
        self.drumsets = []      # [(map name, [(pc, pcname, [(msb, lsb, name, [(key, name)])])])]

    def table(self, tid, entries, source=''):
        assert tid not in self.tables, tid
        self.tables[tid] = {'id': tid, 'entries': [(str(l), int(v)) for l, v in entries], 'source': source}
        return tid

    def ccm(self, i, name, data, value=None, gate=None, memo='', color=None, sync=None, source=''):
        assert i not in self.ccms, i
        assert 0 <= i <= 1300, i
        if i < 128:
            assert re.fullmatch(r'@CC %d (#VL|\d+)' % i, data), (i, data)
        self.ccms[i] = {'id': i, 'name': name, 'data': data, 'value': value, 'gate': gate, 'memo': memo,
                        'color': color, 'sync': sync, 'source': source}
        return i


def folder(name, memo=''):
    return {'name': name, 'memo': memo, 'items': []}


def add(f, i, link=None):
    f['items'].append(('ccm', i) if link is None else ('link', i, link))


# ---------------------------------------------------------------------------------------------------- data

def load_data(defs):
    j = lambda n: json.load(open(os.path.join(defs, n), encoding='utf-8'))
    return {'midi': j('SC-8850_MIDI.json'), 'manual_efx': j('sc8850_efx.json'), 'efx': j('sc8850_efx_domino.json'),
            'maps': j('sc8850_maps_all.json'), 'kits': j('sc8850_kits_all.json')}


# ---------------------------------------------------------------------------------------------------- tables

REV_TYPES = ['Room 1', 'Room 2', 'Room 3', 'Hall 1', 'Hall 2', 'Plate', 'Delay', 'Panning Delay']
CHO_TYPES = ['Chorus 1', 'Chorus 2', 'Chorus 3', 'Chorus 4', 'Feedback Chorus', 'Flanger', 'Short Delay', 'Short Delay (FB)']
DLY_TYPES = ['Delay 1', 'Delay 2', 'Delay 3', 'Delay 4', 'Pan Delay 1', 'Pan Delay 2', 'Pan Delay 3', 'Pan Delay 4', 'Delay to Reverb', 'Pan Repeat']
NOTES = ['C', 'C#', 'D', 'D#', 'E', 'F', 'F#', 'G', 'G#', 'A', 'A#', 'B']
MAP_NAMES = {1: 'SC-55', 2: 'SC-88', 3: 'SC-88Pro', 4: 'SC-8850'}


def delay_time_label(v):
    """manual P.236 DELAY TIME CENTER value -> time (piecewise). Checked against the delay presets:
    61H = 340ms, 6AH = 550ms, 73H = 1.0s, 53H = 130ms, 5DH = 260ms."""
    segs = [(0x01, 0x14, 0.1, 0.1), (0x14, 0x23, 2.0, 0.2), (0x23, 0x2D, 5.0, 0.5), (0x2D, 0x37, 10.0, 1.0),
            (0x37, 0x46, 20.0, 2.0), (0x46, 0x50, 50.0, 5.0), (0x50, 0x5A, 100.0, 10.0), (0x5A, 0x69, 200.0, 20.0),
            (0x69, 0x73, 500.0, 50.0)]
    for a, b, base, step in segs:
        if a <= v <= b:
            ms = base + (v - a) * step
            break
    if ms >= 1000:
        return '1.0s'
    return ('%.1fms' % ms) if ms < 10 else ('%dms' % round(ms))


def bal_label(v, a='D', b='E'):
    if v < 64:
        return '%s>%d%s' % (a, int((v - 1) * 100 / 63) if v >= 1 else 0, b)
    if v == 64:
        return '%s=%s' % (a, b)
    return '%s%d<%s' % (a, int((127 - v) * 100 / 63), b)


class T:
    """Table IDs (values filled by build_tables)."""


def build_tables(D, data):
    t = D.table
    T.OFFON = t(1, [('オフ', 0), ('オン', 1)], 'generic 0/1 switch')
    T.DISEN = t(2, [('無効', 0), ('有効', 1)], 'generic 0/1')
    T.RX = t(3, [('受信しない', 0), ('受信する', 1)], 'Rx.* switches (manual OFF/ON; firmware: any non-zero = ON, emulator)')
    T.PC = t(4, [(str(i + 1), i) for i in range(128)], 'program number 1-128 for data 00-7F')
    T.RXCH = t(5, [(str(i + 1), i) for i in range(16)] + [('受信しない (OFF)', 16)], 'manual 40 1x 02: 00-0F = ch1-16, 10 = OFF')
    T.PORT = t(6, [('ポート A', 0), ('ポート B', 1), ('ポート C', 2), ('ポート D', 3)], 'manual 00 01 xx')
    T.REV = t(7, [(n, i) for i, n in enumerate(REV_TYPES)], 'SC-8850_MIDI.json 400130 enum (manual)')
    T.REVCH = t(8, [('%d (%s)' % (i, n), i) for i, n in enumerate(REV_TYPES)], 'manual: character n = algorithm of macro n')
    T.CHO = t(9, [(n, i) for i, n in enumerate(CHO_TYPES)], '400138 enum')
    T.DLY = t(10, [(n, i) for i, n in enumerate(DLY_TYPES)], '400150; program ROM 0x221D4 labels (10 types)')
    T.DLYTIME = t(11, [(delay_time_label(v), v) for v in range(1, 0x74)], 'manual P.236 table (01-73H); emulator: 00H and 74H-7FH are ignored')
    T.DLYRATIO = t(12, [('%d%%' % int(v * 100 / 24 + 0.5), v) for v in range(1, 0x79)], 'manual: ratio = value x 100/24 %; emulator: 00H, 79H-7FH ignored')
    T.EQLF = t(13, [('200Hz', 0), ('400Hz', 1)], '400200 enum')
    T.EQHF = t(14, [('3kHz', 0), ('6kHz', 1)], '400202 enum')
    T.EFX = t(15, [('%02d %s' % (x['num'], x['name']), int(x['code'][:2], 16) * 128 + int(x['code'][2:], 16)) for x in efx_type_list(data)],
              "program ROM 0x26E60 type table (65 entries with Thru); names: owner's manual; value = MSB*128+LSB of 40 03 00")
    T.CSRC = t(16, [('オフ', 0)] + [('CC%d' % i, i) for i in range(1, 96)] + [('Ch Pressure (CAf)', 96), ('Pitch Bend', 97)],
               'program ROM label list at file offset 0x9DDE8: Off, CC 1..CC95, CAf, Bend (index = data)')
    T.RHYTHM = t(17, [('通常 (OFF)', 0), ('ドラム 1 (MAP1)', 1), ('ドラム 2 (MAP2)', 2)], '401x15 enum')
    T.MONOPOLY = t(18, [('Mono', 0), ('Poly', 1)], '401x13 enum')
    T.ASSIGN = t(19, [('Single', 0), ('Limited-Multi', 1), ('Full-Multi', 2)], '401x14 enum; emulator: 7FH clamps to 2')
    T.OUT = t(20, [('OUTPUT-1', 0), ('OUTPUT-2', 1), ('OUTPUT-2L', 2), ('OUTPUT-2R', 3)], '404x21 enum; emulator clamps >3 to 3')
    T.EFXASG = t(21, [('使わない (BYPASS)', 0), ('使う (EFX)', 1)], '404x22 enum; emulator: >1 ignored')
    T.MAP = t(22, [('パネル選択 (LSB 0 のマップ)', 0), ('SC-55 マップ', 1), ('SC-88 マップ', 2), ('SC-88Pro マップ', 3), ('SC-8850 マップ', 4)],
              'Bank Select LSB (CC#32) = tone map (manual; emulator: 5-127 ignored except 119/122)')
    T.MAP0 = t(23, [('SC-55 マップ', 1), ('SC-88 マップ', 2), ('SC-88Pro マップ', 3), ('SC-8850 マップ', 4)], '404x01 enum; emulator: 00H/>04H ignored')
    T.PANRND = t(24, [('ランダム', 0)] + [('L%d' % (64 - v), v) for v in range(1, 64)] + [('中央', 64)] + [('R%d' % (v - 64), v) for v in range(65, 128)],
                 'part pan / drum pan: 00 = random, 01-40-7F = L63-C-R63 (manual)')
    T.BLOCK = t(25, [('%s%02d (BLOCK%02X)' % ('ABCD'[b >> 4], 10 if (b & 15) == 0 else (b & 15) if (b & 15) < 10 else (b & 15) + 1, b), b) for b in range(64)],
                '00 01 00-3F: BLOCKgx, x = 0 part 10, 1-9 parts 1-9, A-F parts 11-16 (manual P.237)')

    def gate_part(tid, hi):
        return t(tid, [('パート %d' % p, hi | (0 if p == 10 else p if p < 10 else p - 1)) for p in range(1, 17)],
                 'Roland block numbers: part 10 -> x=0, 1-9 -> 1-9, 11-16 -> A-F')
    T.GPART1, T.GPART2, T.GPART4 = gate_part(26, 0x10), gate_part(27, 0x20), gate_part(28, 0x40)
    T.CDEST = t(29, [('音程', 0), ('Cutoff', 1), ('音量', 2), ('LFO 音程', 3), ('LFO Cutoff', 4), ('LFO 音量', 5)], 'universal 7F 7F 09 0x: pp 0-5 (manual)')
    T.GM2REV = t(30, [('Small Room (Room1)', 0), ('Medium Room (Room2)', 1), ('Large Room (Room3)', 2), ('Medium Hall (Hall1)', 3),
                      ('Large Hall (Hall2)', 4), ('Plate (Plate)', 8)], 'manual: GM2 global parameter control, SC-8850 display in ()')
    T.GM2CHO = t(31, [('Chorus1', 0), ('Chorus2', 1), ('Chorus3', 2), ('Chorus4', 3), ('FB Chorus', 4), ('Flanger', 5)], 'manual')
    T.PARTSW = t(32, [('オフ (消音)', 0), ('オン', 127)], 'undocumented 40 4x 19: 00 off, 01-7F on (emulator)')
    T.DRCD = t(33, [('Chorus', 0), ('Delay', 1)], 'undocumented 41 mF rr (emulator: 0 = chorus send active, non-zero = delay send active)')
    T.ROTSPD = t(34, [('Slow', 0), ('Fast', 127)], 'manual EFX appendix: Speed Slow/Fast = 00/7F (ROM display format 4)')

    def steps16(labels):
        # every value 0-127 gets its step's label (8 values per step), so defaults such as 127 and values read
        # from an SMF are shown by name (Takabo's tables repeat labels the same way)
        return [(labels[v >> 3], v) for v in range(128)]
    HFD = ['315Hz', '400Hz', '500Hz', '630Hz', '800Hz', '1kHz', '1.25kHz', '1.6kHz', '2kHz', '2.5kHz', '3.15kHz', '4kHz', '5kHz', '6.3kHz', '8kHz', 'Bypass']
    CUT = ['250Hz', '315Hz', '400Hz', '500Hz', '630Hz', '800Hz', '1kHz', '1.25kHz', '1.6kHz', '2kHz', '2.5kHz', '3.15kHz', '4kHz', '5kHz', '6.3kHz', '8kHz']
    EQF = ['200Hz', '250Hz', '315Hz', '400Hz', '500Hz', '630Hz', '800Hz', '1kHz', '1.25kHz', '1.6kHz', '2kHz', '2.5kHz', '3.15kHz', '4kHz', '5kHz', '6.3kHz']
    LPF = ['250Hz', '315Hz', '400Hz', '500Hz', '630Hz', '800Hz', '1kHz', '1.25kHz', '1.6kHz', '2kHz', '2.5kHz', '3.15kHz', '4kHz', '5kHz', '6.3kHz', 'Bypass']
    T.HFD = t(40, steps16(HFD), 'manual conversion table col.8 (16 steps x 8 values); program ROM array 0xA0810')
    T.CUT = t(41, steps16(CUT), 'manual col.9; program ROM array 0xA0850 (its 3.15Hz is a ROM typo for 3.15kHz)')
    T.EQF = t(42, steps16(EQF), 'manual col.10; program ROM array 0xA0890')
    T.LPF = t(43, steps16(LPF), 'manual col.11; program ROM array 0xA08D0')
    T.ACC = t(44, steps16([str(i) for i in range(16)]), 'manual col.14; ROM format 18')
    def az_label(v):
        s = max(0, min(30, (v - 2) >> 2))
        return '180 (後方)' if s in (0, 30) else '0 (正面)' if s == 15 else 'L%d' % (180 - 12 * s) if s < 15 else 'R%d' % (12 * (s - 15))
    T.AZ = t(45, [(az_label(v), v) for v in range(128)],
             'manual col.13 (runs from 02H: 180, 06H: L168 ... 3EH: 0 ... 76H: R168, 7AH: 180); LCD step = (value-2)>>2 (emulator); every value 0-127 labelled')
    T.FB = t(46, [('%+d%%' % ((v - 64) * 2) if v != 64 else '0%', v) for v in range(15, 114)], 'manual appendix 0F-71H = -98%..+98%')
    T.FINE = t(47, [('%+d' % ((v - 64) * 2) if v != 64 else '0', v) for v in range(14, 115)], 'manual appendix 0E-72H = -100..+100 cent')
    T.PHASE = t(48, [(str(v * 2), v) for v in range(0, 91)], 'manual appendix 00-5AH = 0..180 degrees')
    T.GATE = t(49, [('%dms' % ((v + 1) * 5), v) for v in range(0, 100)], 'manual appendix Gate Time 00-63H = 5..500ms')
    T.BAL = t(50, [(bal_label(v), v) for v in range(1, 128)], 'manual: D>0E - D=E - D0<E; intermediate labels approximate')
    T.LBAL = t(51, [(bal_label(v, 'A', 'B'), v) for v in range(1, 128)], 'manual: A>0B - A=B - A0<B')


def onebased(D, mx, cache={}):
    if mx not in cache:
        cache[mx] = D.table(52 + len(cache), [(str(v + 1), v) for v in range(mx + 1)],
                            'ROM display format 0 (plain); manual appendix shows 1-%d for 00-%02XH' % (mx + 1, mx))
    return cache[mx]


# ROM label lists -> tables, Japanese where a natural word exists
LABEL_JA = {('Off', 'LPF', 'HPF'): ['オフ', 'LPF', 'HPF'], ('Down', 'Up'): ['下降', '上昇'], ('Normal', 'Invert'): ['正相', '逆相'],
            ('Normal', 'Cross'): ['ノーマル', 'クロス'], ('Speaker', 'Phones'): ['スピーカー', 'ヘッドホン'], ('White', 'Pink'): ['ホワイト', 'ピンク'],
            ('Mono', 'Stereo'): ['モノ', 'ステレオ'], ('Odrv', 'Dist'): ['Overdrive', 'Distortion'], ('Chorus', 'Flangr'): ['Chorus', 'Flanger'],
            ('Trem', 'Pan'): ['Tremolo', 'Pan'], ('-', '+'): ['反時計回り (-)', '時計回り (+)'], ('a', 'i', 'u', 'e', 'o'): ['あ', 'い', 'う', 'え', 'お'],
            ('Tri', 'Sqr', 'Sin', 'Saw1', 'Saw2'): ['三角波', '矩形波', '正弦波', 'ノコギリ波1', 'ノコギリ波2'],
            ('0', '+6', '+12', '+18'): ['0dB', '+6dB', '+12dB', '+18dB'], ('LP', 'EP', 'SP', 'RND'): ['LP', 'EP', 'SP', 'ランダム']}


RATE_LISTS = {'0x1062fb8', '0x10631b8'}    # 0.05-10.0 (126 steps), 0.05-6.40 (128 steps)


def rom_table(D, data, ptr, n, cache={}, next_tid=[60]):
    if (ptr, n) in cache:
        return cache[(ptr, n)]
    L = data['efx']['labelLists'][ptr]
    labels = L['labels'][:n]
    ja = LABEL_JA.get(tuple(labels), labels)
    if ptr in RATE_LISTS:     # the LCD shows rates without a unit
        ja = [l + 'Hz' for l in ja]
    tid = next_tid[0]
    next_tid[0] += 1
    D.table(tid, [(l, i) for i, l in enumerate(ja)],
            'program ROM label list, file offset %s (RAM %s), %d entries used' % (L['romOffset'], ptr, len(labels)))
    cache[(ptr, n)] = tid
    return tid


# ---------------------------------------------------------------------------------------------------- EFX

EFX_CAT = [('Filter 系', range(1, 5)), ('歪み系', range(5, 7)), ('Modulation 系', range(7, 14)),
           ('Compressor 系', range(14, 16)), ('Chorus 系', range(16, 21)), ('Delay・Reverb 系', range(21, 29)),
           ('Pitch Shift 系', range(29, 31)), ('その他', range(31, 35)), ('直列 2', range(35, 47)),
           ('直列マルチ', range(47, 56)), ('並列 2', range(56, 65))]

# effect terms the user wants in English: their katakana must not appear in any visible text (checked)
KATAKANA_BANNED = ['リバーブ', 'ディレイ', 'コーラス', 'モジュレーション', 'フィルター', 'フィルタ', 'コンプレッサー', 'ピッチ',
                   'ベロシティ', 'プレッシャー', 'ローター', 'インサーション', 'フランジャー', 'フェイザー', 'トレモロ', 'ビブラート',
                   'パンポット', 'エクスプレッション', 'ポルタメント', 'サステイン', 'ソステヌート', 'カットオフ', 'レゾナンス',
                   'アタック', 'ディケイ', 'リリース', 'ピッチベンド', 'イコライザー', 'エンハンサー', 'ロータリー', 'ワウ']

# EFX parameter display names: the ROM panel label -> Japanese where a natural word exists, English terms kept
EFXN = {
    'AW Depth': 'Auto Wah 深さ', 'AW Fil': 'Auto Wah Filter', 'AW Filter': 'Auto Wah Filter', 'AW Level': 'Auto Wah 音量',
    'AW Man': 'Auto Wah 中心周波数', 'AW Pan': 'Auto Wah Pan', 'AW Peak': 'Auto Wah Peak', 'AW Pol': 'Auto Wah 方向',
    'AW Rate': 'Auto Wah 速さ', 'AW Sens': 'Auto Wah 感度', 'AW Sw': 'Auto Wah オン/オフ', 'Accel': '加速',
    'Amp Sw': 'Amp オン/オフ', 'Amp Type': 'Amp タイプ', 'Attack': 'Attack', 'Azimuth': '方向 (Azimuth)', 'Balance': 'Dry/Wet',
    'Band 1': '帯域1 ゲイン', 'Band 2': '帯域2 ゲイン', 'Band 3': '帯域3 ゲイン', 'Band 4': '帯域4 ゲイン', 'Band 5': '帯域5 ゲイン',
    'Band 6': '帯域6 ゲイン', 'Band 7': '帯域7 ゲイン', 'Band 8': '帯域8 ゲイン',
    'CF Depth': 'Cho/FL 深さ', 'CF Dly': 'Cho/FL 遅れ時間', 'CF Fb': 'Cho/FL Feedback', 'CF LPF': 'Cho/FL LPF', 'CF Mix': 'Cho/FL Mix',
    'CF Rate': 'Cho/FL 速さ', 'CF Sel': 'Chorus/Flanger 切替', 'Cho Bal': 'Chorus Dry/Wet', 'Cho Depth': 'Chorus 深さ',
    'Cho Dly': 'Chorus 遅れ時間', 'Cho Level': 'Chorus 音量', 'Cho Pan': 'Chorus Pan', 'Cho Rate': 'Chorus 速さ',
    'Clockwise': '回転方向', 'Cmp Atck': 'Comp Attack', 'Cmp Level': 'Comp 音量', 'Cmp Sus': 'Comp Sustain', 'Cmp Sw': 'Comp オン/オフ',
    'Cutoff': 'Cutoff', 'DS Amp': 'DS Amp タイプ', 'DS Amp Sw': 'DS Amp オン/オフ', 'DS Drive': 'DS Drive', 'DS Pan': 'DS Pan',
    'Depth': '深さ', 'Depth Dev': '深さ ばらつき', 'DiscLPF': 'レコード・ノイズ LPF', 'DiscNz Lev': 'レコード・ノイズ 音量', 'DiscType': 'レコード 種類',
    'Dly Bal': 'Delay Dry/Wet', 'Dly Fb': 'Delay Feedback', 'Dly HF': 'Delay 高域減衰',
    'Dly Lev 1': 'Delay 音量 1', 'Dly Lev 2': 'Delay 音量 2', 'Dly Lev 3': 'Delay 音量 3', 'Dly Lev 4': 'Delay 音量 4',
    'Dly Lev C': 'Delay 音量 C', 'Dly Lev L': 'Delay 音量 L', 'Dly Lev R': 'Delay 音量 R', 'Dly Level': 'Delay 音量', 'Dly Mix': 'Delay Mix',
    'Dly Pan': 'Delay Pan', 'Dly Time': 'Delay 時間', 'Dly Tm 1': 'Delay 時間 1', 'Dly Tm 2': 'Delay 時間 2', 'Dly Tm 3': 'Delay 時間 3',
    'Dly Tm 4': 'Delay 時間 4', 'Dly Tm C': 'Delay 時間 C', 'Dly Tm L': 'Delay 時間 L', 'Dly Tm R': 'Delay 時間 R',
    'Drive': 'Drive', 'Drive Sw': 'Drive オン/オフ', 'EFX Pan': '出力 Pan', 'EFX To Cho': 'Chorus 送り量', 'EFX To Dly': 'Delay 送り量',
    'EFX To Rev': 'Reverb 送り量', 'EH Mix': 'Enhancer Mix', 'EH Sens': 'Enhancer 感度', 'EQ H Gain': 'EQ 高域 ゲイン', 'EQ L Gain': 'EQ 低域 ゲイン',
    'EQ M Fq': 'EQ 中域 周波数', 'EQ M Gain': 'EQ 中域 ゲイン', 'EQ M Q': 'EQ 中域 Q', 'FL Bal': 'Flanger Dry/Wet', 'FL Depth': 'Flanger 深さ',
    'FL Dly': 'Flanger 遅れ時間', 'FL Fb': 'Flanger Feedback', 'FL Level': 'Flanger 音量', 'FL Pan': 'Flanger Pan', 'FL Rate': 'Flanger 速さ',
    'Fb Mode': 'Feedback モード', 'Feedback': 'Feedback', 'Fil Type': 'Filter タイプ', 'Gate Time': 'Gate 時間', 'HF Dump': '高域減衰',
    'Hi Accl': 'Rotary 高域 加速', 'Hi Fast': 'Rotary 高域 Fast 速さ', 'Hi Freq': '高域 周波数', 'Hi Gain': '高域 ゲイン', 'Hi Level': 'Rotary 高域 音量',
    'Hi Slow': 'Rotary 高域 Slow 速さ', 'Hum LPF': 'Hum LPF', 'Hum Level': 'Hum 音量', 'Hum Type': 'Hum 周波数', 'L.Bal': 'A/B バランス', 'Level': '出力音量',
    'Low Accl': 'Rotary 低域 加速', 'Low Fast': 'Rotary 低域 Fast 速さ', 'Low Freq': '低域 周波数', 'Low Gain': '低域 ゲイン', 'Low Level': 'Rotary 低域 音量',
    'Low Slow': 'Rotary 低域 Slow 速さ', 'M/S': 'モノ/ステレオ', 'M1 Freq': '中域1 周波数', 'M1 Gain': '中域1 ゲイン', 'M1 Q': '中域1 Q',
    'M2 Freq': '中域2 周波数', 'M2 Gain': '中域2 ゲイン', 'M2 Q': '中域2 Q', 'Manual': '中心周波数', 'Mix': 'Mix', 'Mod Depth': 'Mod 深さ',
    'Mod Phase': 'Mod 位相', 'Mod Rate': 'Mod 速さ', 'Mod Wave': 'Mod 波形', 'OD Amp': 'OD Amp タイプ', 'OD Amp Sw': 'OD Amp オン/オフ',
    'OD Drive': 'OD Drive', 'OD H Gain': 'OD 高域 ゲイン', 'OD L Gain': 'OD 低域 ゲイン', 'OD Level': 'OD 音量', 'OD Pan': 'OD Pan',
    'OD Sel': 'OD 種類', 'OD Sw': 'OD オン/オフ', 'OD1 Amp': 'OD1 Amp タイプ', 'OD1 Amp Sw': 'OD1 Amp オン/オフ', 'OD1 Drive': 'OD1 Drive',
    'OD1 Level': 'OD1 音量', 'OD1 Pan': 'OD1 Pan', 'OD1 Sel': 'OD1 種類', 'OD2 Amp': 'OD2 Amp タイプ', 'OD2 Amp Sw': 'OD2 Amp オン/オフ',
    'OD2 Drive': 'OD2 Drive', 'OD2 Level': 'OD2 音量', 'OD2 Pan': 'OD2 Pan', 'OD2 Sel': 'OD2 種類', 'Out': '出力先', 'PH Depth': 'Phaser 深さ',
    'PH Level': 'Phaser 音量', 'PH Man': 'Phaser 中心周波数', 'PH Mix': 'Phaser Mix', 'PH Pan': 'Phaser Pan', 'PH Rate': 'Phaser 速さ',
    'PH Reso': 'Phaser Resonance', 'PS Bal': 'Pitch Shifter Dry/Wet', 'Pan': '出力 Pan', 'Pan Dev': 'Pan ばらつき', 'Pan(Mono)': '出力 Pan (モノ)',
    'Peak': 'Peak', 'Phase': '位相', 'Phase L': '位相 L', 'Phase R': '位相 R', 'Polarity': '方向', 'Post Gain': '出力ゲイン', 'Pre Dly': 'Pre Delay',
    'Pre Dly Dev': 'Pre Delay ばらつき', 'Pre Filter': 'Pre Filter', 'R.Detune': 'ラジオ 同調ずれ', 'R.Nz Lev': 'ラジオ・ノイズ 音量',
    'RT H Fast': 'Rotary 高域 Fast 速さ', 'RT H Slow': 'Rotary 高域 Slow 速さ', 'RT Hi Accl': 'Rotary 高域 加速', 'RT Hi Lev': 'Rotary 高域 音量',
    'RT L Fast': 'Rotary 低域 Fast 速さ', 'RT L Slow': 'Rotary 低域 Slow 速さ', 'RT Level': 'Rotary 音量', 'RT Lo Accl': 'Rotary 低域 加速',
    'RT Lo Lev': 'Rotary 低域 音量', 'RT Pan': 'Rotary Pan', 'RT Sept': 'Rotary 定位の広がり', 'RT Speed': 'Rotary Slow/Fast', 'Rate': '速さ',
    'Ratio': '圧縮比', 'Release': 'Release', 'Reso': 'Resonance', 'Sens': '感度', 'Separate': '定位の広がり', 'Speed': 'Slow/Fast',
    'Step Rate': 'Step 速さ', 'Sustain': 'Sustain', 'TP Mod Dep': 'Trem/Pan 深さ', 'TP Mod RT': 'Trem/Pan 速さ', 'TP Mod WV': 'Trem/Pan 波形',
    'TP Sel': 'Tremolo/Pan 切替', 'TP Sw': 'Trem/Pan オン/オフ', 'Threshold': 'Threshold', 'Time': '残響時間', 'Trem Phase': 'Tremolo 位相',
    'Trem Rate': 'Tremolo 速さ', 'Trem Sep': 'Tremolo 定位の広がり', 'Turn': '回転', 'Type': '種類', 'Vowel': '母音', 'W/P LPF': 'ノイズ LPF',
    'W/P Level': 'ノイズ 音量', 'W/P Sel': 'ノイズ 種類', 'Wah Fil': 'Wah Filter', 'Wah Man': 'Wah 中心周波数', 'Wah Peak': 'Wah Peak',
    'Wah Sw': 'Wah オン/オフ', 'Width': '帯域幅 (Q)',
    'Coarse 1': '音程1 (半音)', 'Coarse 2': '音程2 (半音)', 'Fine 1': '音程1 微調整', 'Fine 2': '音程2 微調整', 'Pre Dly 1': 'Pre Delay 1',
    'Pre Dly 2': 'Pre Delay 2', 'EFX Pan 1': 'Pan 1', 'EFX Pan 2': 'Pan 2', 'Shift Mode': 'Shift モード', 'P.Coarse': '音程 (半音)', 'P.Fine': '音程 微調整',
    'Mode': 'Shift モード', 'PS Coarse': 'Pitch Shifter 音程 (半音)', 'PS Fine': 'Pitch Shifter 微調整', 'PS Mode': 'Pitch Shifter モード',
    'Lo-Fi Type': 'Lo-Fi タイプ', 'Post Filter': 'Post Filter', 'RM Mod Freq': 'Ring Mod 周波数', 'RM Bal': 'Ring Mod Dry/Wet'}


def efx_type_list(data):
    """[{num, name, rom, lcd, code}] for the 65 types of the program ROM type table, numbered and named as in the manual
    (the four types the manual file lacks take the number and name from the LCD list)."""
    man = {t['type']: t for t in data['manual_efx']}
    lcd = {t['type']: t['name'] for t in data['efx']['displayNames']}
    out = []
    for t in data['midi']['insertionEffects']['types']:
        code = t['type']
        if code in man:
            num, name = man[code]['number'], man[code]['name']
        else:
            m = re.match(r'(\d+) (.+)', lcd[code])
            num, name = int(m.group(1)), m.group(2)
        out.append({'num': num, 'name': name, 'rom': t['name'], 'lcd': lcd.get(code, ''), 'code': code})
    return out


def efx_value_spec(D, data, p):
    """-> (min, max, offset, tableId, unitNote) for a ROM EFX page item."""
    f = p['format']
    arg, mx = p['argument'], p['maximum']
    if f == 'number':
        return arg, mx, 0, None, ''
    if f == 'none':
        return 0, mx, 0, onebased(D, mx), '表示は 1-%d' % (mx + 1)
    if f == 'gain dB':
        return -12, 12, 64, None, 'dB (34H-4CH)'
    if f == 'pan':
        return -64, 63, 64, None, 'L63-R63 (00H と 01H はどちらも L63)'
    if f == 'switch':
        return 0, 1, 0, T.OFFON, ''
    if f == 'choice':
        return 0, mx, 0, rom_table(D, data, p['labelPtr'], mx + 1), ''
    if f == 2:
        return 0, 20, 0, None, ''
    if f == 4:
        return 0, 127, 0, T.ROTSPD, 'Slow=00H, Fast=7FH'
    if f == 6:
        return 15, 113, 0, T.FB, ''
    if f == 7:
        lo, hi = mx >> 16, mx & 0xFFFF
        return lo - 64, hi - 64, 64, None, '半音' if hi == 0x4C else ''
    if f == 11:
        return 0, 99, 0, T.GATE, ''
    if f == 12:
        return 14, 114, 0, T.FINE, 'セント (2 セント単位)'
    if f == 13:
        return 0, 90, 0, T.PHASE, '度'
    fixed = {14: T.HFD, 15: T.CUT, 16: T.EQF, 17: T.LPF, 18: T.ACC}
    if f in fixed:
        return 0, 127, 0, fixed[f], '8 値ごとに 1 段'
    if f == 19:
        return 1, 127, 0, T.BAL, ''
    if f == 20:
        return 1, 127, 0, T.LBAL, ''
    if f == 21:
        return 0, 127, 0, T.AZ, ''
    raise ValueError((p['name'], f))


# ---------------------------------------------------------------------------------------------------- CCMs

def build_ccms(D, data):
    ccm = D.ccm
    F_FAV = folder('よく使う', 'よく使うマクロへのリンク集です。実体は各フォルダにあります。')

    # ---------------- system
    F_SYS = folder('システム', 'モジュール全体にかかる設定 (リセット、マスター音量など)。')
    ccm(ID_GM_ON, 'GM System On', '@SYSEX F0H 7EH 7FH 09H 01H F7H', memo='GM1 の初期状態にします。Bank Select と NRPN を受信しなくなります。\\n次のメッセージまで 50ms 以上あけてください。', color=C_SYS, source='universalSysEx')
    ccm(ID_GS_RESET, 'GS リセット', rsx('40H 00H 7FH', '00H'), memo='GS の初期状態にします (NRPN も受信するようになります)。\\n次のメッセージまで 50ms 以上あけてください (取扱説明書)。', color=C_SYS, source='manual 40 00 7F; emulator: events right after it are still applied')
    ccm(ID_GM2_ON, 'GM2 System On', '@SYSEX F0H 7EH 7FH 09H 03H F7H', memo='GM2 の初期状態と音色配列にします。次のメッセージまで 50ms 以上あけてください。', color=C_SYS, source='universalSysEx [8850]')
    ccm(ID_GM_OFF, 'GM System Off', '@SYSEX F0H 7EH 7FH 09H 02H F7H', memo='GM/GM2 を抜けて GS の初期状態に戻します。', color=C_SYS, source='universalSysEx [8850]')
    ccm(ID_MODE_SET, 'システム・モード設定', rsx('00H 00H 7FH', '00H'), memo='SYSTEM MODE SET (MODE-1)。GS リセットと同じ処理です。\\n実機ファームのエミュレーターで 01 を送っても同じリセットになり、SC-88 モードのような別モードはありませんでした。SC-88 などとの互換は音色マップで行います (テンプレート「マップ選択」)。', color=C_SYS, source='manual 00 00 7F; emulator: data 01 gives the identical state to 00')
    no_sync_copy = '\\n「マスター音量」と同じ値を書き換えるため、「MIDI機器の状態を合わせる」の対象にしていません。'
    ccm(205, 'マスター音量', rsx('40H 00H 04H', '#VL'), V(0, 127, 127), memo='モジュール全体の音量。', color=C_VOL, sync='Last', source='400004')
    ccm(206, 'マスター音量 (ユニバーサル)', '@SYSEX F0H 7FH 7FH 04H 01H 00H #VL F7H', V(0, 127, 127), memo='GM 標準のマスター音量 (Master Volume)。下位バイトは 0 で送ります。' + no_sync_copy, color=C_VOL, source='universalSysEx 7F 7F 04 01; emulator: writes 40 00 04')
    ccm(207, 'マスター音程 (微調整)', rsx('40H 00H 00H', '#VF4 #VF3 #VF2 #VF1'), V(-1000, 1000, 0, 1024, name='0.1セント'), memo='全体の音程を 0.1 セント単位で調整します (-100.0 - +100.0 セント)。\\n4 バイトのニブル (0018H-07E8H、0400H = 0)。GS リセットではパネルの M.Tune の値 (通常 0) に戻ります。', color=C_PB, sync='Last', source='manual 40 00 00; emulator: 00 0C 00 00 = +100 cent; GS Reset / GM On copy 0C 10 00 into it')
    ccm(208, 'マスター移調', rsx('40H 00H 05H', '#VL'), V(-24, 24, 0, 64, name='半音'), memo='全体を半音単位で移調します (Master Key Shift)。範囲外は端の値になります。', color=C_PB, sync='Last', source='400005 (28H-58H), emulator clamps')
    ccm(209, 'マスター Pan', rsx('40H 00H 06H', '#VL'), V(-63, 63, 0, 64), memo='全体の定位 (-63 = L63、0 = 中央、+63 = R63)。', color=C_PAN, sync='Last', source='400006 (01H-7FH)')
    ccm(210, 'マスター音程 微調整 (ユニバーサル)', '@SYSEX F0H 7FH 7FH 04H 03H #VL #VH F7H', V(-8192, 8191, 0, 8192), memo='Master Fine Tuning (ユニバーサル)。-100 - +99.99 セント (下位・上位の順に送ります)。\\n「マスター音程 (微調整)」と同じ値を書き換えるため、「MIDI機器の状態を合わせる」の対象にしていません。', color=C_PB, source='universalSysEx 7F 7F 04 03 ll mm; emulator: writes 40 00 00')
    ccm(211, 'マスター移調 (ユニバーサル)', '@SYSEX F0H 7FH 7FH 04H 04H 00H #VL F7H', V(-24, 24, 0, 64, name='半音'), memo='Master Coarse Tuning (ユニバーサル)。半音単位 (-24 - +24)。\\n「マスター移調」と同じ値を書き換えるため、「MIDI機器の状態を合わせる」の対象にしていません。', color=C_PB, source='universalSysEx 7F 7F 04 04; emulator: writes 40 00 05')
    ccm(ID_BLOCK_PORT, '受信ポート (ブロック指定)', rsx('00H 01H', '#GL #VL'), V(0, 3, 0, table=T.PORT), gate=V(0, 63, 0, table=T.BLOCK, name='ブロック'),
        memo='Gate で選んだブロック (A01-D16) がチャンネル・メッセージを受け取る MIDI IN ポート。\\n初期状態は A01-A16 = ポート A ... D01-D16 = ポート D。', color=C_SYS, sync='LastEachGate', source='manual 00 01 00-3F')
    for i in (ID_GS_RESET, ID_GM_ON, ID_GM2_ON, ID_GM_OFF, ID_MODE_SET, 205, 206, 207, 208, 209, 210, 211, ID_BLOCK_PORT):
        add(F_SYS, i)

    # ---------------- effects
    F_FX = folder('エフェクト', 'システム・エフェクト (Reverb / Chorus / Delay / EQ) と EFX (パートにかける Insertion Effect)。')
    no_sync = '\\nタイプを変えるとパラメーターが初期値に戻るため、「MIDI機器の状態を合わせる」の対象にしていません。'
    F_REV = folder('Reverb', 'Reverb タイプを選ぶと以下のパラメーターがタイプの初期値になります。タイプを先に送ってください。')
    REV = [(ID_REV_TYPE, 'Reverb タイプ', 0x30, V(0, 7, 4, table=T.REV), 'Reverb の種類。選ぶと以下のパラメーターがタイプの値になります。' + no_sync),
           (221, 'Reverb Character', 0x31, V(0, 7, 4, table=T.REVCH), '残響の性格。0-5 は Reverb、6-7 は Delay 系のアルゴリズム。'),
           (222, 'Reverb Pre-LPF', 0x32, V(0, 7, 0), 'Reverb へ入る音の高域を削ります (0 = 削らない)。7 を超える値は 7 になります。'),
           (ID_REV_LEVEL, 'Reverb 音量', 0x33, V(0, 127, 64), '残響音の大きさ。'),
           (224, 'Reverb 残響時間', 0x34, V(0, 127, 64), '残響の長さ。'),
           (225, 'Reverb Delay Feedback', 0x35, V(0, 127, 0), 'Character 6/7 (Delay 系) のときの繰り返し量。'),
           (226, 'Reverb Pre Delay', 0x37, V(0, 127, 0, name='ms'), '残響が始まるまでの時間 (0-127ms)。')]
    for i, n, a, v, m in REV:
        ccm(i, n, rsx('40H 01H', hx(a) + ' #VL'), v, memo=m, color=C_REV, sync=None if i == ID_REV_TYPE else 'Last', source='40 01 %02X' % a)
        add(F_REV, i)
    F_CHO = folder('Chorus', 'Chorus タイプを選ぶと以下のパラメーターがタイプの初期値になります。タイプを先に送ってください。')
    CHO = [(ID_CHO_TYPE, 'Chorus タイプ', 0x38, V(0, 7, 2, table=T.CHO), 'Chorus の種類。選ぶと以下のパラメーターがタイプの値になります。' + no_sync),
           (228, 'Chorus Pre-LPF', 0x39, V(0, 7, 0), 'Chorus へ入る音の高域を削ります (0 = 削らない)。'),
           (ID_CHO_LEVEL, 'Chorus 音量', 0x3A, V(0, 127, 64), 'Chorus 音の大きさ。'),
           (230, 'Chorus Feedback', 0x3B, V(0, 127, 8), '繰り返しの量。'),
           (231, 'Chorus 遅れ時間', 0x3C, V(0, 127, 80), 'Chorus の遅れ時間。'),
           (232, 'Chorus 速さ', 0x3D, V(0, 127, 3), 'うねりの速さ。'),
           (233, 'Chorus 深さ', 0x3E, V(0, 127, 19), 'うねりの深さ。'),
           (234, 'Chorus → Reverb 送り量', 0x3F, V(0, 127, 0), 'Chorus 音を Reverb へ送る量。'),
           (235, 'Chorus → Delay 送り量', 0x40, V(0, 127, 0), 'Chorus 音を Delay へ送る量。')]
    for i, n, a, v, m in CHO:
        ccm(i, n, rsx('40H 01H', hx(a) + ' #VL'), v, memo=m, color=C_REV, sync=None if i == ID_CHO_TYPE else 'Last', source='40 01 %02X' % a)
        add(F_CHO, i)
    F_DLY = folder('Delay', 'Delay タイプを選ぶと以下のパラメーターがタイプの初期値になります。タイプを先に送ってください。')
    DLY = [(ID_DLY_TYPE, 'Delay タイプ', 0x50, V(0, 9, 0, table=T.DLY), 'Delay の種類。選ぶと以下のパラメーターがタイプの値になります。' + no_sync),
           (241, 'Delay Pre-LPF', 0x51, V(0, 7, 0), 'Delay へ入る音の高域を削ります (0 = 削らない)。'),
           (242, 'Delay 時間 (中央)', 0x52, V(1, 115, 97, table=T.DLYTIME), '中央の Delay 音の遅れ (0.1ms - 1.0s)。\\n範囲外 (00H、74H 以上) は無視されます (エミュレーターで確認)。'),
           (243, 'Delay 時間比 (左)', 0x53, V(1, 120, 1, table=T.DLYRATIO), '中央に対する左の遅れの比 (4% - 500%)。'),
           (244, 'Delay 時間比 (右)', 0x54, V(1, 120, 1, table=T.DLYRATIO), '中央に対する右の遅れの比 (4% - 500%)。'),
           (245, 'Delay 音量 (中央)', 0x55, V(0, 127, 127), '中央の Delay 音の大きさ。'),
           (246, 'Delay 音量 (左)', 0x56, V(0, 127, 0), '左の Delay 音の大きさ。'),
           (247, 'Delay 音量 (右)', 0x57, V(0, 127, 0), '右の Delay 音の大きさ。'),
           (ID_DLY_LEVEL, 'Delay 音量', 0x58, V(0, 127, 64), 'Delay 音全体の大きさ。'),
           (249, 'Delay Feedback', 0x59, V(-64, 63, 16, 64), '繰り返しの量 (マイナスは位相を反転して繰り返します)。'),
           (250, 'Delay → Reverb 送り量', 0x5A, V(0, 127, 0), 'Delay 音を Reverb へ送る量。')]
    for i, n, a, v, m in DLY:
        ccm(i, n, rsx('40H 01H', hx(a) + ' #VL'), v, memo=m, color=C_REV, sync=None if i == ID_DLY_TYPE else 'Last', source='40 01 %02X' % a)
        add(F_DLY, i)
    F_EQ = folder('EQ', 'システム EQ (2 バンド)。パートごとのオン/オフは「パート」→「基本」の「パート EQ」。')
    EQ = [(252, 'EQ 低域 周波数', 0, V(0, 1, 0, table=T.EQLF), ''), (253, 'EQ 低域 ゲイン', 1, V(-12, 12, 0, 64, name='dB'), '-12 - +12dB'),
          (254, 'EQ 高域 周波数', 2, V(0, 1, 0, table=T.EQHF), ''), (255, 'EQ 高域 ゲイン', 3, V(-12, 12, 0, 64, name='dB'), '-12 - +12dB')]
    for i, n, a, v, m in EQ:
        ccm(i, n, rsx('40H 02H', hx(a) + ' #VL'), v, memo='システム EQ。' + m, color=C_REV, sync='Last', source='40 02 %02X' % a)
        add(F_EQ, i)

    F_EFX = folder('EFX', 'EFX (Insertion Effect) は「EFX 使用」を「使う」にしたパートにかかります。タイプのフォルダの「EFX タイプ: ...」を先に送り、続けてそのフォルダのパラメーターを送ってください (タイプを選ぶと全パラメーターがそのタイプの初期値に戻ります)。「MIDI機器の状態を合わせる」で送るのは「共通」と「パラメーター 1-20 (汎用)」のマクロだけです。タイプのフォルダのマクロは同じアドレスに何十個もあり、送る順序が決まっていないため対象にしていません。')
    F_EFXC = folder('共通', 'どのタイプでも同じ意味のパラメーター。')
    ccm(ID_EFX_TYPE, 'EFX タイプ', rsx('40H 03H 00H', '#VH #VL'), V(0, 17 * 128 + 8, 0, table=T.EFX), memo='EFX の種類 (2 バイト)。選ぶと各パラメーターがタイプの初期値になります。表にない値を送ると Thru になります (エミュレーターで確認)。' + no_sync, color=C_EFX, source='40 03 00; emulator: values outside the type table select Thru')
    ccm(ID_EFX_LEVEL, 'EFX 出力音量', rsx('40H 03H 16H', '#VL'), V(0, 127, 127),
        memo='EFX の出力の大きさ (パラメーター 20、40 03 16)。どのタイプでも同じ意味です。値 0 - 127。\\n初期値はタイプごとに異なります (タイプのフォルダから入れると、そのタイプの初期値になります)。\\nコントロール元で動かせるかどうかもタイプによります (タイプのフォルダの説明を参照)。',
        color=C_EFX, sync='Last', source='40 03 16 = Level in all 64 types (program ROM EFX pages)')
    ccm(281, 'EFX → Reverb 送り量', rsx('40H 03H 17H', '#VL'), V(0, 127, 40), memo='EFX の出力を Reverb へ送る量。どのタイプでも初期値 40 (実機ファームで確認)。', color=C_EFX, sync='Last', source='40 03 17; firmware default 40 in all types')
    ccm(282, 'EFX → Chorus 送り量', rsx('40H 03H 18H', '#VL'), V(0, 127, 0), memo='EFX の出力を Chorus へ送る量。どのタイプでも初期値 0。', color=C_EFX, sync='Last', source='40 03 18')
    ccm(283, 'EFX → Delay 送り量', rsx('40H 03H 19H', '#VL'), V(0, 127, 0), memo='EFX の出力を Delay へ送る量。どのタイプでも初期値 0。', color=C_EFX, sync='Last', source='40 03 19')
    ccm(284, 'EFX コントロール元 1', rsx('40H 03H 1BH', '#VL'), V(0, 97, 0, table=T.CSRC), memo='パネル表示で + の付いたパラメーターを動かすコントローラー。\\n値の意味はプログラム ROM の表で確定 (96 = Ch Pressure、97 = Pitch Bend)。', color=C_EFX, sync='Last', source='40 03 1B; labels from ROM 0x9DDE8')
    ccm(285, 'EFX コントロール深さ 1', rsx('40H 03H 1CH', '#VL'), V(-64, 63, 0, 64), memo='コントロール元 1 で動かす量。-64 = -100%、0 = 0%、+63 = +100% (取扱説明書: 00H-40H-7FH)。液晶の刻みは未確認。', color=C_EFX, sync='Last', source='40 03 1C')
    ccm(286, 'EFX コントロール元 2', rsx('40H 03H 1DH', '#VL'), V(0, 97, 0, table=T.CSRC), memo='パネル表示で # の付いたパラメーターを動かすコントローラー。', color=C_EFX, sync='Last', source='40 03 1D')
    ccm(287, 'EFX コントロール深さ 2', rsx('40H 03H 1EH', '#VL'), V(-64, 63, 0, 64), memo='コントロール元 2 で動かす量。-64 = -100%、0 = 0%、+63 = +100%。', color=C_EFX, sync='Last', source='40 03 1E')
    ccm(288, 'EFX 出力を EQ に通す', rsx('40H 03H 1FH', '#VL'), V(0, 1, 1, table=T.OFFON), memo='EFX SEND EQ SWITCH。取扱説明書に説明がなく、名前からの推定です。', color=C_EFX, sync='Last', source='40 03 1F')
    for i in (ID_EFX_TYPE, ID_EFX_LEVEL, 281, 282, 283, 284, 285, 286, 287, 288):
        add(F_EFXC, i)
    F_EFXP = folder('パラメーター 1-20 (汎用)', 'タイプに関係なく、EFX パラメーター番号で直接送ります。意味はタイプごとに異なります。「MIDI機器の状態を合わせる」の対象です (EFX タイプは送らないので、機器側のタイプが合っているときに正しくなります)。')
    for k in range(19):
        ccm(261 + k, 'EFX パラメーター %d' % (k + 1), rsx('40H 03H', hx(3 + k) + ' #VL'), V(0, 127, 0), memo='40 03 %02X。意味はタイプごとに異なります (タイプのフォルダを参照)。' % (3 + k), color=C_EFX, sync='Last', source='40 03 %02X' % (3 + k))
        add(F_EFXP, 261 + k)
    add(F_EFXP, ID_EFX_LEVEL, {})     # parameter 20 = Level in every type

    # per-type folders: the type-set macro and one macro per parameter of that type
    pages = {t['type']: t for t in data['efx']['pages']}
    emu = data['efx']['firmwareDefaults']['efx']
    shared = {'400316': ID_EFX_LEVEL, '400317': 281, '400318': 282, '400319': 283}
    next_id = [ID_EFX_THRU + 1]
    param_ids = []

    def param_ccm(p, default, tname):
        rn = p['name']
        jn = EFXN[rn]
        if rn == 'Speed' and p['format'] != 4:     # 3D Auto: Speed is a rate
            jn = '回転速さ'
        mn, mx, off, tid, unit = efx_value_spec(D, data, p)
        addr = p['address']
        memo = ['%s のパラメーター。パネル表示: %s%s (40 03 %s)' % (tname, p.get('mark') or '', rn, addr[4:])]
        if p.get('mark') == '+':
            memo.append('このタイプでは EFX コントロール元 1 で動かせます。')
        elif p.get('mark') == '#':
            memo.append('このタイプでは EFX コントロール元 2 で動かせます。')
        if unit:
            memo.append('単位: ' + unit)
        i = next_id[0]
        next_id[0] += 1
        ccm(i, 'EFX ' + jn, rsx('40H 03H', addr[4:] + 'H #VL'), V(mn, mx, None if default is None else default - off, off, table=tid),
            memo='\\n'.join(memo), color=C_EFX, source='program ROM EFX page item %s (%s)' % (rn, p.get('romItem')))
        param_ids.append(i)
        return i

    for info in efx_type_list(data):
        code = info['code']
        msb, lsb = int(code[:2], 16), int(code[2:], 16)
        tname = '%02d %s' % (info['num'], info['name'])
        tf = folder(tname)
        if code == '0000':
            tf['memo'] = 'EFX を使わない状態 (電源投入時・GS リセット後)。'
            ccm(ID_EFX_THRU, 'EFX タイプ: 00 Thru', rsx('40H 03H 00H', '00H 00H'), memo='EFX を通しません (初期状態)。', color=C_EFX, source='40 03 00 = 00 00')
            add(tf, ID_EFX_THRU)
            D.efx_types.append(dict(info, selectId=ID_EFX_THRU, folder=tf, params=[]))
            continue
        sel = next_id[0]
        next_id[0] += 1
        ccm(sel, 'EFX タイプ: %s' % tname, rsx('40H 03H 00H', '%02XH %02XH' % (msb, lsb)),
            memo='EFX を %s にします (40 03 00 = %02X %02X、液晶表示 %s)。\\n各パラメーターはタイプの初期値に設定されます。このフォルダの値はその初期値です (実機ファームで確認)。' % (info['name'], msb, lsb, info['lcd']),
            color=C_EFX, source='program ROM type table')
        add(tf, sel)
        plist = []
        marks = {'+': [], '#': []}
        for p in pages[code]['params']:
            a = int(p['address'][4:], 16)
            idx = a - 3
            dflt = emu[code][idx] if 0 <= idx < 23 else None
            if p.get('mark') in marks:
                marks[p['mark']].append('回転速さ' if p['name'] == 'Speed' and p['format'] != 4 else EFXN[p['name']])
            if p['address'] in shared:
                cid = shared[p['address']]
                add(tf, cid, {'Value': dflt})
                plist.append({'address': p['address'], 'ccm': cid, 'default': dflt})
                continue
            cid = param_ccm(p, dflt, tname)
            add(tf, cid)
            plist.append({'address': p['address'], 'ccm': cid, 'default': dflt})
        tm = ['EFX タイプ %s と、そのパラメーター (値はこのタイプの初期値)。' % tname]
        for mk, src in (('+', 1), ('#', 2)):
            if marks[mk]:
                tm.append('コントロール元 %d で動かせるもの (%s): %s。' % (src, mk, '、'.join(marks[mk])))
        tf['memo'] = ''.join(tm)
        D.efx_types.append(dict(info, selectId=sel, folder=tf, params=plist))
    assert next_id[0] - 1 <= ID_EFX_LAST, next_id
    # the same display name at different addresses (e.g. "EFX 速さ" is parameter 2 in one type, 5 in another):
    # add the parameter number so events in the list can be told apart
    addrs = collections.defaultdict(set)
    for i in param_ids:
        addrs[D.ccms[i]['name']].add(D.ccms[i]['data'])
    for i in param_ids:
        c = D.ccms[i]
        if len(addrs[c['name']]) > 1:
            n = int(re.search(r'40H 03H (\w\w)H', c['data']).group(1), 16) - 2
            c['name'] = '%s (P%d)' % (c['name'], n)
    # generic parameters first: Domino rebuilds CCM events from an SMF by Data pattern, and the generic macro
    # (full 0-127 range) should be the first match for 40 03 03-15 (lowest ID and first in the file)
    F_EFX['items'] += [('folder', F_EFXC), ('folder', F_EFXP)]
    for x in D.efx_types:
        if x['code'] == '0000':
            F_EFX['items'].append(('folder', x['folder']))
    for cat, rng in EFX_CAT:
        cf = folder(cat)
        for x in D.efx_types:
            if x['num'] in rng:
                cf['items'].append(('folder', x['folder']))
        F_EFX['items'].append(('folder', cf))
    F_FX['items'] += [('folder', F_REV), ('folder', F_CHO), ('folder', F_DLY), ('folder', F_EQ), ('folder', F_EFX)]

    # ---------------- part
    F_PART = folder('パート', 'このトラックのパートに送ります。パートはトラックのポートとチャンネルで決まります (A01-D16)。パートごとのトラックに置いてください (別のパートを設定するときは「パート指定 (Gate)」)。')
    ns_cc = lambda what: '\\n%s と同じ値を書き換えるため、「MIDI機器の状態を合わせる」の対象にしていません (%s の方が対象です)。' % (what, what)
    F_PB = folder('基本')
    ccm(300, '音色番号 (SysEx)', rsx('40H #1RCH 00H', '#GL #VL'), V(0, 127, 0, table=T.PC), gate=V(0, 127, 0, name='Bank MSB'), memo='Program Change の SysEx 版。Gate = Bank Select MSB (バリエーション番号)、Value = プログラム番号。', color=C_PART, source='401x00 (2 bytes)')
    ccm(301, '受信チャンネル', rsx('40H #1RCH 02H', '#VL'), V(0, 16, 0, table=T.RXCH), memo='このパートが受信する MIDI チャンネル。初期値はパート番号と同じ。', color=C_PART, sync='Last', source='401x02')
    ccm(ID_PART_MODE, 'パートの種類', rsx('40H #1RCH 15H', '#VL'), V(0, 2, 0, table=T.RHYTHM), memo='通常パートかドラム・パート (マップ1/2) か (USE FOR RHYTHM PART)。初期値: パート 10 = ドラム 1、他 = 通常。\\n範囲外の値は無視されます (エミュレーターで確認)。', color=C_PART, source='401x15; emulator: >2 ignored')
    ccm(303, 'Mono/Poly', rsx('40H #1RCH 13H', '#VL'), V(0, 1, 1, table=T.MONOPOLY), memo='同時発音の方式。', color=C_PART, sync='Last', source='401x13')
    ccm(304, 'Assign Mode', rsx('40H #1RCH 14H', '#VL'), V(0, 2, 1, table=T.ASSIGN), memo='同じノートを重ねて弾いたときの発音の仕方。SC-8850/88Pro/88 マップでは初期値 Limited-Multi。', color=C_PART, sync='Last', source='401x14')
    ccm(305, '移調', rsx('40H #1RCH 16H', '#VL'), V(-24, 24, 0, 64, name='半音'), memo='このパートを半音単位で移調します (Key Shift)。範囲外は端の値になります。', color=C_PB, sync='Last', source='401x16; emulator clamps 28H-58H')
    ccm(306, '音程オフセット (Hz)', rsx('40H #1RCH 17H', '#VF2 #VF1'), V(-120, 120, 0, 128, name='0.1Hz'), memo='音域によらず一定の周波数だけずらします。取扱説明書では -12.0 - +12.0Hz (0.1Hz 単位) ですが、エミュレーターで音源部に設定される音程から計算すると、±120 で約 ±15-16Hz でした。\\n2 バイトのニブル (08H 00H = 0Hz)。', color=C_PB, sync='Last', source='401x17-18 nibbles 08-F8')
    ccm(307, '音程 微調整 (セント)', rsx('40H #1RCH 2AH', '#VH #VL'), V(-8192, 8191, 0, 8192), memo='-100 - +100 セント (2 バイト、40H 00H = 0)。' + ns_cc('RPN の「音程 微調整 (RPN)」'), color=C_PB, source='401x2A [8850]; emulator: RPN 1 writes it')
    ccm(308, 'パート音量 (SysEx)', rsx('40H #1RCH 19H', '#VL'), V(0, 127, 100), memo='CC#7 (音量) と同じ値です。' + ns_cc('CC#7'), color=C_VOL, source='401x19')
    ccm(309, 'パート Pan (SysEx)', rsx('40H #1RCH 1CH', '#VL'), V(0, 127, 64, table=T.PANRND), memo='00H = ランダム (発音ごとに定位が変わる。CC#10 では指定できません)。' + ns_cc('CC#10'), color=C_PAN, source='401x1C')
    ccm(310, 'Velocity 感度 深さ', rsx('40H #1RCH 1AH', '#VL'), V(0, 127, 64), memo='Velocity による音量変化の大きさ。', color=C_PART, sync='Last', source='401x1A')
    ccm(311, 'Velocity 感度 オフセット', rsx('40H #1RCH 1BH', '#VL'), V(0, 127, 64), memo='Velocity に加える一定量。', color=C_PART, sync='Last', source='401x1B')
    ccm(312, '鍵域 下限', rsx('40H #1RCH 1DH', '#VL'), V(0, 127, 0, typ='Key'), memo='これより低いノートを発音しません。', color=C_PART, sync='Last', source='401x1D')
    ccm(313, '鍵域 上限', rsx('40H #1RCH 1EH', '#VL'), V(0, 127, 127, typ='Key'), memo='これより高いノートを発音しません。', color=C_PART, sync='Last', source='401x1E')
    ccm(314, 'CC1 コントローラー番号', rsx('40H #1RCH 1FH', '#VL'), V(0, 95, 16), memo='「CC1 → ...」の設定で使うコントローラー番号 (0-95)。96 以上は 95 になります。', color=C_PART, sync='Last', source='401x1F; emulator clamps to 5FH')
    ccm(315, 'CC2 コントローラー番号', rsx('40H #1RCH 20H', '#VL'), V(0, 95, 17), memo='「CC2 → ...」の設定で使うコントローラー番号 (0-95)。', color=C_PART, sync='Last', source='401x20')
    ccm(316, 'Reverb 送り量 (SysEx)', rsx('40H #1RCH 22H', '#VL'), V(0, 127, 40), memo='CC#91 と同じ値です。' + ns_cc('CC#91'), color=C_REV, source='401x22')
    ccm(317, 'Chorus 送り量 (SysEx)', rsx('40H #1RCH 21H', '#VL'), V(0, 127, 0), memo='CC#93 と同じ値です。' + ns_cc('CC#93'), color=C_REV, source='401x21')
    ccm(318, 'Delay 送り量 (SysEx)', rsx('40H #1RCH 2CH', '#VL'), V(0, 127, 0), memo='CC#94 と同じ値です。' + ns_cc('CC#94'), color=C_REV, source='401x2C')
    ccm(319, 'パート EQ', rsx('40H #4RCH 20H', '#VL'), V(0, 1, 1, table=T.DISEN), memo='システム EQ をこのパートにかけるか。', color=C_REV, sync='Last', source='404x20')
    ccm(ID_EFX_ASSIGN, 'EFX 使用', rsx('40H #4RCH 22H', '#VL'), V(0, 1, 0, table=T.EFXASG), memo='このパートに EFX (Insertion Effect) をかけるか。', color=C_EFX, sync='Last', source='404x22')
    ccm(321, '出力先', rsx('40H #4RCH 21H', '#VL'), V(0, 3, 0, table=T.OUT), memo='OUTPUT-2 系はエフェクトを通らない出力です。', color=C_PART, sync='Last', source='404x21')
    # 40 4x 00 (TONE MAP NUMBER) has no macro: the firmware stores it but never uses it to pick a tone (emulator)
    ccm(ID_LSB0_MAP, 'LSB 0 のマップ', rsx('40H #4RCH 01H', '#VL'), V(1, 4, 4, table=T.MAP0), memo='Bank Select LSB 0 (パネル選択) で使うマップ (TONE MAP-0 NUMBER)。電源投入時は SC-8850 マップ。\\nエミュレーターでは GS リセットで戻りませんでした。00H・05H 以上は無視されます。\\nマップは Program Change の Bank Select LSB (1-4) でも選べます。取扱説明書の TONE MAP NUMBER (40 4x 00) は書き込んでも音色が変わらないため (エミュレーターで確認)、マクロにしていません。', color=C_PART, source='404x01; emulator: out-of-range ignored, kept over GS Reset; 404x00 has no effect')
    for i in list(range(300, 322)) + [ID_LSB0_MAP]:
        add(F_PB, i)
    F_RX = folder('受信設定', 'パートが各メッセージを受信するかどうか。')
    RXS = [(0x03, 'Pitch Bend 受信'), (0x04, 'Ch Pressure 受信'), (0x05, 'Program Change 受信'), (0x06, 'Control Change 受信'),
           (0x07, 'Poly Pressure 受信'), (0x08, 'ノート受信'), (0x09, 'RPN 受信'), (0x0A, 'NRPN 受信'), (0x0B, 'Modulation 受信'),
           (0x0C, '音量 受信'), (0x0D, 'Pan 受信'), (0x0E, 'Expression 受信'), (0x0F, 'Hold 受信'), (0x10, 'Portamento 受信'),
           (0x11, 'Sostenuto 受信'), (0x12, 'Soft 受信'), (0x23, 'Bank Select 受信'), (0x24, 'Bank Select LSB 受信')]
    for k, (a, n) in enumerate(RXS):
        memo = '初期値は「受信する」。0 以外は「受信する」として扱われます (エミュレーター)。'
        if a == 0x0A:
            memo = '電源投入時・GM System On では受信しない、GS リセット後は受信する。'
        if a == 0x23:
            memo = 'GM System On で受信しない、GS リセット・GM2 System On で受信する。'
        ccm(330 + k, n, rsx('40H #1RCH', hx(a) + ' #VL'), V(0, 1, 1, table=T.RX), memo=memo, color=C_PART, sync='Last', source='401x%02X' % a)
        add(F_RX, 330 + k)
    F_TM = folder('音色変更 (SysEx)', 'CC#71-78・NRPN と同じ値を SysEx で設定します (相対値、0 = 音色どおり)。')
    TM = ['Vibrato 速さ', 'Vibrato 深さ', 'Cutoff', 'Resonance', 'Attack', 'Decay', 'Release', 'Vibrato 遅れ']
    for k, n in enumerate(TM):
        ccm(350 + k, n + ' (SysEx)', rsx('40H #1RCH', hx(0x30 + k) + ' #VL'), V(-64, 63, 0, 64), memo='40 1x %02X。CC・NRPN の同じ項目と値を共有します。' % (0x30 + k) + ns_cc('CC#%d' % [76, 77, 74, 71, 73, 75, 72, 78][k]), color=C_MOD, source='401x%02X' % (0x30 + k))
        add(F_TM, 350 + k)
    F_CTL = folder('コントローラー設定', '各コントローラーで何をどれだけ動かすか (40 2x)。')
    SRC = [('Modulation', 0x00, 'Mod'), ('Pitch Bend', 0x10, 'Bend'), ('Ch Pressure', 0x20, 'CAf'), ('Poly Pressure', 0x30, 'PAf'), ('CC1', 0x40, 'CC1'), ('CC2', 0x50, 'CC2')]
    DST = [('音程', V(-24, 24, 0, 64, name='半音'), '半音 (-24 - +24)'), ('Cutoff', V(-64, 63, 0, 64), '-9600 - +9600 セント'), ('音量', V(-64, 63, 0, 64), '-100 - +100%'),
           ('LFO1 速さ', V(-64, 63, 0, 64), '-10.0 - +10.0Hz'), ('LFO1 音程の深さ', V(0, 127, 0), '0 - 600 セント'), ('LFO1 TVF の深さ', V(0, 127, 0), '0 - 2400 セント'),
           ('LFO1 TVA の深さ', V(0, 127, 0), '0 - 100%'), ('LFO2 速さ', V(-64, 63, 0, 64), '-10.0 - +10.0Hz'), ('LFO2 音程の深さ', V(0, 127, 0), '0 - 600 セント'),
           ('LFO2 TVF の深さ', V(0, 127, 0), '0 - 2400 セント'), ('LFO2 TVA の深さ', V(0, 127, 0), '0 - 100%')]
    cid = 360
    for sname, base, short in SRC:
        sf = folder(sname)
        for k, (dname, v, unit) in enumerate(DST):
            vv = dict(v)
            memo = '%s で %s を動かす量。範囲 %s。' % (sname, dname, unit)
            sync = 'Last'
            if short == 'Mod' and k == 4:
                vv['default'] = 10
                memo += ns_cc('RPN の「Modulation 幅 (RPN)」')
                sync = None
            if short == 'Bend' and k == 0:
                vv = V(0, 24, 2, 64, name='半音')
                memo = 'Pitch Bend の幅 (0 - +24 半音)。' + ns_cc('RPN の「Pitch Bend 幅」')
                sync = None
            if k == 0 and short != 'Bend':
                memo += ' 範囲外は端の値になります。'
            ccm(cid, '%s → %s' % (short, dname), rsx('40H #2RCH', hx(base + k) + ' #VL'), vv, memo=memo, color=C_PART, sync=sync, source='402x%02X' % (base + k))
            add(sf, cid)
            cid += 1
        F_CTL['items'].append(('folder', sf))
    assert cid <= 426
    F_PGATE = folder('パート指定 (Gate)', 'セットアップ用トラックから他のパートを設定するとき用。Gate でパート (同じポート内) を選びます。')
    ccm(430, 'パートの種類 (パート指定)', rsx('40H #GL 15H', '#VL'), V(0, 2, 0, table=T.RHYTHM), gate=V(16, 31, 17, table=T.GPART1, name='パート'), memo='Gate でパートを選び、通常/ドラム (マップ1/2) を設定します。', color=C_PART, source='401x15')
    ccm(431, 'パート音量 (パート指定)', rsx('40H #GL 19H', '#VL'), V(0, 127, 100), gate=V(16, 31, 17, table=T.GPART1, name='パート'), memo='Gate でパートを選び、音量を設定します。' + ns_cc('そのパートの CC#7'), color=C_VOL, source='401x19')
    ccm(432, '受信チャンネル (パート指定)', rsx('40H #GL 02H', '#VL'), V(0, 16, 0, table=T.RXCH), gate=V(16, 31, 17, table=T.GPART1, name='パート'), memo='Gate でパートを選び、受信チャンネルを設定します。' + ns_cc('「受信チャンネル」'), color=C_PART, source='401x02')
    ccm(ID_LSB0_MAP_GATE, 'LSB 0 のマップ (パート指定)', rsx('40H #GL 01H', '#VL'), V(1, 4, 4, table=T.MAP0), gate=V(64, 79, 65, table=T.GPART4, name='パート'), memo='Gate でパートを選び、LSB 0 (パネル選択) で使うマップを設定します。', color=C_PART, source='404x01')
    ccm(435, 'EFX 使用 (パート指定)', rsx('40H #GL 22H', '#VL'), V(0, 1, 0, table=T.EFXASG), gate=V(64, 79, 65, table=T.GPART4, name='パート'), memo='Gate でパートを選び、EFX を使うかどうかを設定します。' + ns_cc('「EFX 使用」'), color=C_EFX, source='404x22')
    ccm(436, 'Pitch Bend 幅 (パート指定)', rsx('40H #GL 10H', '#VL'), V(0, 24, 2, 64, name='半音'), gate=V(32, 47, 33, table=T.GPART2, name='パート'), memo='Gate でパートを選び、Pitch Bend の幅を設定します (0 - +24 半音)。' + ns_cc('RPN の「Pitch Bend 幅」'), color=C_PB, source='402x10')
    for i in (430, 431, 432, ID_LSB0_MAP_GATE, 435, 436):
        add(F_PGATE, i)
    F_PART['items'] += [('folder', F_PB), ('folder', F_RX), ('folder', F_TM), ('folder', F_CTL), ('folder', F_PGATE)]

    # ---------------- controllers
    F_CTRL = folder('コントローラー', 'チャンネル・メッセージ (CC、Pitch Bend、Ch Pressure、Poly Pressure、RPN/NRPN)。')
    F_PERF = folder('演奏')
    ccm(ID_PB, 'Pitch Bend', '@PB #VH #VL', V(-8192, 8191, 0, 8192), memo='音程をなめらかに変えます。幅は「Pitch Bend 幅」(初期値 ±2 半音)。', color=C_PB, sync='Last', source='En')
    ccm(ID_PBR, 'Pitch Bend 幅', '@RPN 00H 00H #VL #NONE', V(0, 24, 2, name='半音'), memo='RPN 0 (Pitch Bend Sensitivity)。0-24 半音。', color=C_PB, sync='Last', source='rpn 00 00')
    ccm(1, 'Modulation', '@CC 1 #VL', V(0, 127, 0), memo='初期設定では音程の揺れ (LFO1 音程の深さ) を加えます。', color=C_MOD, sync='Last', source='CC1')
    ccm(11, 'Expression', '@CC 11 #VL', V(0, 127, 127), memo='音量 (CC#7) とは別にかかる音量。', color=C_VOL, sync='Last', source='CC11')
    ccm(7, '音量', '@CC 7 #VL', V(0, 127, 100), memo='パートの音量 (Volume)。', color=C_VOL, sync='Last', source='CC7')
    ccm(10, 'Pan', '@CC 10 #VL', V(-64, 63, 0, 64), memo='定位 (-64 = 左端、0 = 中央、+63 = 右端)。ドラム・パートでは全楽器の定位をずらします。', color=C_PAN, sync='Last', source='CC10')
    ccm(64, 'Hold', '@CC 64 #VL', V(0, 127, 0), memo='0-63 オフ、64-127 オン。\\n音が鳴り続けないよう「MIDI機器の状態を合わせる」の対象にしていません。', color=C_MOD, source='CC64')
    ccm(66, 'Sostenuto', '@CC 66 #VL', V(0, 127, 0), memo='0-63 オフ、64-127 オン。「MIDI機器の状態を合わせる」の対象外。', color=C_MOD, source='CC66')
    ccm(67, 'Soft', '@CC 67 #VL', V(0, 127, 0), memo='0-63 オフ、64-127 オン。', color=C_MOD, sync='Last', source='CC67')
    ccm(65, 'Portamento', '@CC 65 #VL', V(0, 127, 0), memo='0-63 オフ、64-127 オン。', color=C_MOD, sync='Last', source='CC65')
    ccm(5, 'Portamento 時間', '@CC 5 #VL', V(0, 127, 0), memo='音程が移る時間 (0 が最も速い)。', color=C_MOD, sync='Last', source='CC5')
    ccm(84, 'Portamento 開始音', '@CC 84 #VL', V(0, 127, 60, typ='Key'), memo='次のノートをこの音からなめらかに変化させます (Portamento Control)。', color=C_MOD, source='CC84')
    ccm(132, 'Ch Pressure', '@CP #VL', V(0, 127, 0), memo='Channel Pressure (Aftertouch)。効果は「Ch Pressure → ...」で設定します (初期状態は効果なし)。', color=C_MOD, sync='Last', source='Dn')
    ccm(131, 'Poly Pressure', '@PKP #GL #VL', V(0, 127, 0), gate=KEY(60), memo='Gate = ノート。効果は「Poly Pressure → ...」で設定します。', color=C_MOD, sync='LastEachGate', source='An')
    ccm(16, '汎用 CC1 (CC#16)', '@CC 16 #VL', V(0, 127, 0), memo='パートの「CC1」コントローラー (初期値 CC#16)。効果は「CC1 → ...」で設定します。', color=C_MOD, sync='Last', source='40 1x 1F default 16')
    ccm(17, '汎用 CC2 (CC#17)', '@CC 17 #VL', V(0, 127, 0), memo='パートの「CC2」コントローラー (初期値 CC#17)。効果は「CC2 → ...」で設定します。', color=C_MOD, sync='Last', source='40 1x 20 default 17')
    for i in (ID_PB, ID_PBR, 1, 11, 7, 10, 64, 66, 67, 65, 5, 84, 132, 131, 16, 17):
        add(F_PERF, i)
    F_SEND = folder('エフェクト送り量')
    ccm(91, 'Reverb 送り量', '@CC 91 #VL', V(0, 127, 40), memo='Reverb へ送る量。', color=C_REV, sync='Last', source='CC91')
    ccm(93, 'Chorus 送り量', '@CC 93 #VL', V(0, 127, 0), memo='Chorus へ送る量。', color=C_REV, sync='Last', source='CC93')
    ccm(94, 'Delay 送り量', '@CC 94 #VL', V(0, 127, 0), memo='Delay へ送る量。取扱説明書: C・D グループのパートでは Chorus と同時にかけられないことがあります (未確認)。', color=C_REV, sync='Last', source='CC94')
    for i in (91, 93, 94):
        add(F_SEND, i)
    F_TMC = folder('音色変更 (CC)', '音色本来の値からの相対変化 (0 = 音色どおり)。')
    for n, name in [(74, 'Cutoff (相対)'), (71, 'Resonance (相対)'), (73, 'Attack (相対)'), (75, 'Decay (相対)'), (72, 'Release (相対)'),
                    (76, 'Vibrato 速さ'), (77, 'Vibrato 深さ'), (78, 'Vibrato 遅れ')]:
        ccm(n, name, '@CC %d #VL' % n, V(-64, 63, 0, 64), memo='-64 - +63 (0 = 音色どおり)。NRPN・SysEx の同じ項目と値を共有します。', color=C_MOD, sync='Last', source='CC%d' % n)
        add(F_TMC, n)
    F_NRPN = folder('NRPN (音色変更)', 'CC#71-78 と同じ値を NRPN で送ります (従来の GS データ用)。')
    for i, n, l in [(150, 'Vibrato 速さ (NRPN)', 0x08), (151, 'Vibrato 深さ (NRPN)', 0x09), (152, 'Vibrato 遅れ (NRPN)', 0x0A), (153, 'Cutoff (NRPN)', 0x20),
                    (154, 'Resonance (NRPN)', 0x21), (155, 'Attack (NRPN)', 0x63), (156, 'Decay (NRPN)', 0x64), (157, 'Release (NRPN)', 0x66)]:
        ccm(i, n, '@NRPN 01H %02XH #VL #NONE' % l, V(-64, 63, 0, 64), memo='NRPN 01 %02X (相対値)。GS リセット後に受信します。\\nCC#71-78 の同じ項目と値を共有します。1 つのトラックではどちらか一方を使ってください (「MIDI機器の状態を合わせる」で両方が送られると、送る順序によっては古い方の値になります)。' % l, color=C_MOD, sync='Last', source='nrpn 01 %02X' % l)
        add(F_NRPN, i)
    F_RPN = folder('RPN')
    ccm(141, '音程 微調整 (RPN)', '@RPN 00H 01H #VH #VL', V(-8192, 8191, 0, 8192), memo='RPN 1 (Master Fine Tuning)。このパートの音程を -100 - +99.99 セント。', color=C_PB, sync='Last', source='rpn 00 01')
    ccm(142, '移調 (RPN)', '@RPN 00H 02H #VL #NONE', V(-24, 24, 0, 64, name='半音'), memo='RPN 2 (Master Coarse Tuning)。このパートの音程を半音単位 (-24 - +24)。', color=C_PB, sync='Last', source='rpn 00 02')
    ccm(143, 'Modulation 幅 (RPN)', '@RPN 00H 05H #GL #VL', V(0, 127, 64), gate=V(0, 4, 0, name='半音'), memo='RPN 5 (Modulation Depth Range)。Gate = 半音 (0-4)、Value = セント (0-127 = 0-100)。初期値は Gate 0・Value 64 (GS/GM2 の既定値。Value 0 だと Modulation で揺れなくなります)。\\n「Mod → LFO1 音程の深さ」(40 2x 04) と同じ値を書き換えます。', color=C_MOD, sync='Last', source='rpn 00 05 [8850]')
    ccm(ID_RPN_NULL, 'RPN/NRPN 解除', '@RPN 7FH 7FH #NONE #NONE', memo='RPN Null。以後の Data Entry を無視させます (RPN/NRPN を送った後に送ると安全)。', color=C_CC, source='rpn 7F 7F')
    add(F_RPN, ID_PBR, {})
    for i in (141, 142, 143, ID_RPN_NULL):
        add(F_RPN, i)
    F_RAW = folder('CC (直接)', 'Bank Select や RPN/NRPN の番号・値を個別に送るとき用。')
    for n, name, m in [(0, 'Bank Select MSB', 'バリエーション番号 (Program Change の前に送ります)。'),
                       (32, 'Bank Select LSB (マップ)', '0 = パネル選択、1 = SC-55、2 = SC-88、3 = SC-88Pro、4 = SC-8850 マップ。'),
                       (6, 'Data Entry MSB', 'RPN/NRPN の値。'), (38, 'Data Entry LSB', 'RPN 1・5 のみ使います。'), (99, 'NRPN MSB', 'NRPN の番号 (上位)。'),
                       (98, 'NRPN LSB', 'NRPN の番号 (下位)。'), (101, 'RPN MSB', 'RPN の番号 (上位)。'), (100, 'RPN LSB', 'RPN の番号 (下位)。')]:
        ccm(n, name, '@CC %d #VL' % n, V(0, 127, 0, table=T.MAP if n == 32 else None), memo=m, color=C_CC, source='CC%d' % n)
        add(F_RAW, n)
    F_MODE = folder('チャンネル・モード')
    for n, name, m in [(120, '全消音 (All Sound Off)', 'このチャンネルの音をすぐに止めます。'),
                       (121, 'コントローラー初期化', 'Reset All Controllers。Pitch Bend 0、Modulation 0、Expression 127、Hold 等オフ、RPN/NRPN 解除。'),
                       (123, 'All Notes Off', 'ノートを離します (Hold・Sostenuto 中は保持)。'), (124, 'OMNI オフ', 'All Notes Off として働きます。'),
                       (125, 'OMNI オン', 'All Notes Off として働きます (OMNI はオフのまま)。'),
                       (126, 'MONO', '全消音・All Notes Off の後、Mono にします。'), (127, 'POLY', '全消音・All Notes Off の後、Poly にします。')]:
        ccm(n, name, '@CC %d 0' % n, memo=m, color=C_CC, source='channelModeMessages')
        add(F_MODE, n)
    F_CTRL['items'] += [('folder', F_PERF), ('folder', F_SEND), ('folder', F_TMC), ('folder', F_NRPN), ('folder', F_RPN), ('folder', F_RAW), ('folder', F_MODE)]

    # ---------------- drums
    F_DRUM = folder('ドラム', 'ドラム・パートの楽器ごとの設定 (Gate = 楽器のノート)。Program Change を受けるとキットの値に戻るので (エミュレーターで確認)、Program Change の後に置いてください。')
    F_DN = folder('NRPN (このパートのマップ)', 'このパートが使っているドラム・マップに書き込みます。')
    for i, n, m, v, memo in [(160, 'ドラム 音程', 0x18, V(-64, 63, 0, 64, name='半音'), '相対値 (半音、-64 - +63)。発音ノート (SysEx) を「キットの値 + 値」に書き換えます。'),
                             (161, 'ドラム 音量', 0x1A, V(0, 127, 127), '0-127 (絶対値)。初期値はキットごと。'),
                             (162, 'ドラム Pan', 0x1C, V(0, 127, 64, table=T.PANRND), '00H = ランダム、01H-7FH = L63 - R63 (絶対値)。'),
                             (163, 'ドラム Reverb 送り量', 0x1D, V(0, 127, 0), '0-127。'),
                             (164, 'ドラム Chorus 送り量', 0x1E, V(0, 127, 0), '0-127。Delay 送り量と排他 (後から送った方が有効)。'),
                             (165, 'ドラム Delay 送り量', 0x1F, V(0, 127, 0), '0-127。Chorus 送り量と排他 (後から送った方が有効)。')]:
        ccm(i, n, '@NRPN %02XH #GL #VL #NONE' % m, v, gate=KEY(), memo='NRPN %02X rr。%s' % (m, memo), color=C_DRUM, sync='LastEachGate', source='nrpn %02X rr; emulator: writes the drum map (41 m? rr)' % m)
        add(F_DN, i)
    DS = [(1, '発音ノート', V(0, 127, 60, typ='Key'), '楽器の音程をノート番号で指定します (60 = 元の音程)。'), (2, '音量', V(0, 127, 127), ''),
          (3, '排他グループ', V(0, 127, 0), '同じ番号 (1 以上) の楽器は同時に鳴りません (0 = なし)。'), (4, 'Pan', V(0, 127, 64, table=T.PANRND), '00H = ランダム。'),
          (5, 'Reverb 送り量', V(0, 127, 0), ''), (6, 'Chorus 送り量', V(0, 127, 0), 'Delay 送り量と排他。'), (7, 'Note Off 受信', V(0, 1, 0, table=T.RX), ''),
          (8, 'Note On 受信', V(0, 1, 1, table=T.RX), ''), (9, 'Delay 送り量', V(0, 127, 0), 'Chorus 送り量と排他。'),
          (15, 'Chorus/Delay 切替', V(0, 1, 0, table=T.DRCD), '【未公開・動作確認済み】この楽器の送りを Chorus と Delay のどちらにするか。\\nエミュレーターの音響試験で、1 のとき Delay 音が出ることを確認。')]
    dmaps = []
    cid = 170
    for m in (0, 1):
        fm = folder('SysEx マップ%d' % (m + 1), 'ドラム・マップ%d (41 %d? rr) に直接書き込みます。「パートの種類」がドラム %d のパートに効きます。' % (m + 1, m, m + 1))
        for p, n, v, memo in DS:
            nrpn = {1: 'ドラム 音程', 2: 'ドラム 音量', 4: 'ドラム Pan', 5: 'ドラム Reverb 送り量', 6: 'ドラム Chorus 送り量', 9: 'ドラム Delay 送り量'}.get(p)
            extra = ('\\nNRPN の「%s」(このパートのマップ) と同じ値を書き換えるため、「MIDI機器の状態を合わせる」の対象にしていません。' % nrpn) if nrpn else ''
            ccm(cid, 'ドラム %s (マップ%d)' % (n, m + 1), rsx('41H %02XH' % (m * 16 + p), '#GL #VL'), v, gate=KEY(),
                memo=('41 %X%X rr。' % (m, p)) + memo + extra, color=C_DRUM if p != 15 else C_UNDOC, sync=None if nrpn else 'LastEachGate',
                source=('41 %X%X rr' % (m, p)) + ('; undocumented, emulator audio test' if p == 15 else ''))
            add(fm, cid)
            cid += 1
        dmaps.append(fm)
    F_DRUM['items'] += [('folder', F_DN), ('folder', dmaps[0]), ('folder', dmaps[1])]

    # ---------------- scale tune
    F_SCALE = folder('音律 (Scale Tune)', 'オクターブ内の各音を -64 - +63 セント微調整します (全オクターブ共通、このパートのみ)。音律の例はテンプレート「音律」にあります。')
    for k, n in enumerate(NOTES):
        ccm(ID_SCALE + k, '音律 %s' % n, rsx('40H #1RCH', hx(0x40 + k) + ' #VL'), V(-64, 63, 0, 64, name='セント'), memo='%s の音程をセント単位で調整します (SCALE TUNING)。' % n, color=C_SCALE, sync='Last', source='401x%02X' % (0x40 + k))
        add(F_SCALE, ID_SCALE + k)

    # ---------------- undocumented but confirmed
    F_UND = folder('未公開 (動作確認済み)', '取扱説明書にないが、実機ファームのパラメーター表にあり、エミュレーターで効果を確認したもの。')
    ccm(450, 'パートのオン/オフ', rsx('40H #4RCH 19H', '#VL'), V(0, 127, 127, table=T.PARTSW), memo='00H でこのパートを即座に消音します (鳴っている音も)。01H-7FH でオン。', color=C_UNDOC, sync='Last', source='404x19 firmware table; emulator -77 dB within 0.2 s')
    for k, n in enumerate(['Vibrato 速さ', 'Vibrato 深さ', 'Cutoff', 'Resonance', 'Attack', 'Decay', 'Release', 'Vibrato 遅れ']):
        ccm(451 + k, 'パネル音色変更 %s' % n, rsx('40H #4RCH', hx(0x30 + k) + ' #VL'), V(-64, 63, 0, 64), memo='パネル側の音色変更 (40 4x %02X)。CC・NRPN・40 1x %02X の値に加算されます。' % (0x30 + k, 0x30 + k), color=C_UNDOC, sync='Last', source='404x%02X firmware table; emulator' % (0x30 + k))
    ccm(459, 'マスター音程 (パネル M.Tune)', rsx('0CH 10H 00H', '#VF4 #VF3 #VF2 #VF1'), V(-1000, 1000, 0, 1024, name='0.1セント'),
        memo='パネルの M.Tune。0.1 セント単位で ±100.0 セント (0018H-07E8H。範囲外は端の値になります)。\\n送ると現在のマスター音程 (40 00 00) も同じ値になり、GS リセット・GM System On では 40 00 00 がこの値に戻ります。M.Tune 自体は GS リセットで戻りません。\\n「マスター音程 (微調整)」と同じ値を書き換えるため、「MIDI機器の状態を合わせる」の対象にしていません。',
        color=C_UNDOC, source='0C1000 firmware table; emulator pitch register: linear 0.1 cent, clamped to 0018H-07E8H, copied to 40 00 00 and restored there by GS Reset / GM On')
    GM2_NEUTRAL = '音程・Cutoff・音量は 64 が中立 (0 だと下がります: 音程は -24 半音)。LFO 音程・LFO Cutoff・LFO 音量は 0 = なし。'
    ccm(460, 'GM2 割当: Poly Pressure', '@SYSEX F0H 7FH 7FH 09H 02H #CH #GL #VL F7H', V(0, 127, 64), gate=V(0, 5, 0, table=T.CDEST, name='動かす先'),
        memo='Poly Pressure で動かす先 (Gate) と量 (Value)。GM2 形式。取扱説明書に記載はありませんが、受信を確認しました (40 2x 30-3A に書き込み)。\\n' + GM2_NEUTRAL + '\\n「Poly Pressure → ...」と同じ値を書き換えるため、「MIDI機器の状態を合わせる」の対象にしていません。',
        color=C_UNDOC, source='7F 7F 09 02 (emulator acted; value stored unclamped)')
    for i in (450,) + tuple(range(451, 459)) + (459, 460):
        add(F_UND, i)
    add(F_UND, 179, {})   # drum chorus/delay select, map 1
    add(F_UND, 189, {})   # map 2

    # ---------------- GM2 / universal
    F_GM2 = folder('GM2・ユニバーサル', 'GM2 形式のメッセージ (SC-8850 で受信できるもの)。どれも GS 形式の同じ設定を書き換えるため、「MIDI機器の状態を合わせる」の対象にしていません。')
    g = ID_GM2
    ns_gm2 = lambda what: '\\n%s と同じ値を書き換えるため、「MIDI機器の状態を合わせる」の対象にしていません。' % what
    ccm(g, 'GM2 割当: Ch Pressure', '@SYSEX F0H 7FH 7FH 09H 01H #CH #GL #VL F7H', V(0, 127, 64), gate=V(0, 5, 0, table=T.CDEST, name='動かす先'),
        memo='Channel Pressure で動かす先 (Gate) と量 (Value)。\\n' + GM2_NEUTRAL + ns_gm2('「Ch Pressure → ...」(40 2x 20-2A)'), color=C_GM2, source='7F 7F 09 01; emulator: value stored unclamped (0 = -24 semitones)')
    CC2_NOTE = '\\nこのパートの CC2 の設定 (「CC2 コントローラー番号」40 1x 20 と「CC2 → ...」40 2x 50-5A) を上書きして実現されます。GM2 の CC 割当はパートごとに 1 つだけです (エミュレーターで確認)。'
    for k, dn in enumerate(['音程', 'Cutoff', '音量', 'LFO 音程', 'LFO Cutoff', 'LFO 音量']):
        ccm(g + 1 + k, 'GM2 割当: CC → %s' % dn, '@SYSEX F0H 7FH 7FH 09H 03H #CH #GL %02XH #VL F7H' % k, V(0, 127, 64 if k < 3 else 0), gate=V(1, 95, 17, name='CC番号'),
            memo='Gate = CC 番号 (1-31、64-95。初期値 17 = CC2 の初期の番号)、Value = 量。' + ('64 が中立 (0 だと下がります)。' if k < 3 else '0 = なし。') + CC2_NOTE + ns_gm2('「CC2 → ...」'),
            color=C_GM2, source='7F 7F 09 03; emulator: writes 40 1x 20 and 40 2x 5%X' % k)
    for i, n, c, dv, same in [(g + 7, '音量', 0x07, 127, '音量'), (g + 8, 'Pan', 0x0A, 64, 'Pan'), (g + 9, 'Reverb 送り量', 0x5B, 0, 'Reverb 送り量'), (g + 10, 'Chorus 送り量', 0x5D, 0, 'Chorus 送り量')]:
        ccm(i, 'ドラム %s (GM2)' % n, '@SYSEX F0H 7FH 7FH 0AH 01H #CH #GL %02XH #VL F7H' % c, V(0, 127, dv), gate=KEY(),
            memo='Key-Based Instrument Control。ドラム・パートのみ有効 (エミュレーターで確認)。' + ns_gm2('NRPN の「ドラム %s」' % same), color=C_GM2, source='7F 7F 0A 01; emulator: writes 41 m? rr of the part map')
    ccm(g + 11, 'GM2 Reverb タイプ', '@SYSEX F0H 7FH 7FH 04H 05H 01H 01H 01H 01H 01H 00H #VL F7H', V(0, 8, 4, table=T.GM2REV), memo='Global Parameter Control。括弧内は SC-8850 の表示。Reverb タイプを選ぶとパラメーターがタイプの初期値に戻ります。', color=C_GM2, source='7F 7F 04 05 ... 01 00')
    ccm(g + 12, 'GM2 Reverb 時間', '@SYSEX F0H 7FH 7FH 04H 05H 01H 01H 01H 01H 01H 01H #VL F7H', V(0, 127, 64), memo='Global Parameter Control。' + ns_gm2('「Reverb 残響時間」(40 01 34)'), color=C_GM2, source='... 01 01; emulator: 40 01 34')
    ccm(g + 13, 'GM2 Chorus タイプ', '@SYSEX F0H 7FH 7FH 04H 05H 01H 01H 01H 01H 02H 00H #VL F7H', V(0, 5, 2, table=T.GM2CHO), memo='Global Parameter Control。Chorus タイプを選ぶとパラメーターがタイプの初期値に戻ります。', color=C_GM2, source='... 02 00')
    for k, (n, gs) in enumerate([('Mod 速さ', 'Chorus 速さ'), ('Mod 深さ', 'Chorus 深さ'), ('Feedback', 'Chorus Feedback'), ('Reverb 送り量', 'Chorus → Reverb 送り量')]):
        ccm(g + 14 + k, 'GM2 Chorus %s' % n, '@SYSEX F0H 7FH 7FH 04H 05H 01H 01H 01H 01H 02H %02XH #VL F7H' % (k + 1), V(0, 127, 0), memo='Global Parameter Control。' + ns_gm2('「%s」' % gs), color=C_GM2, source='... 02 %02X; emulator: 40 01 3D/3E/3B/3F' % (k + 1))
    for k, (n, cents) in enumerate([('平均律', [0] * 12), ('純正律 (主音 C)', [0, -8, 4, 16, -14, -2, -10, 2, 14, -16, 14, -12]),
                                    ('アラビア風音階', [-6, 45, -2, -12, -51, -8, 43, -4, 47, 0, -10, -49])]):
        ccm(g + 18 + k, '全チャンネル音律: %s' % n, '@SYSEX F0H 7EH 7FH 08H 08H 03H 7FH 7FH %s F7H' % ' '.join('%02XH' % (64 + c) for c in cents),
            memo='Scale/Octave Tuning (1 バイト形式) を 16 チャンネル全部に送ります。値は取扱説明書の設定例。', color=C_GM2, source='7E 7F 08 08 [8850] + manual scale examples')
    assert g + 20 < ID_EFX_THRU
    for i in range(g, g + 21):
        add(F_GM2, i)

    # ---------------- user tones / drums
    F_USER = folder('ユーザー音色・ドラム', 'ユーザー音色 (Bank Select MSB 64/65) とユーザー・ドラム・セット (PC 65/66) の編集。モジュールに記憶されます。')
    UT = [(0, '元音色のマップ', V(1, 4, 4, table=T.MAP0)), (1, '元音色の Bank MSB', V(0, 127, 0)), (2, '元音色の PC', V(0, 127, 0, table=T.PC), '初期値は Gate と同じ番号 (工場出荷時)。'),
          (3, 'Vibrato 速さ', V(-64, 63, 0, 64)), (4, 'Vibrato 深さ', V(-64, 63, 0, 64)), (5, 'Cutoff', V(-64, 63, 0, 64)), (6, 'Resonance', V(-64, 63, 0, 64)),
          (7, 'Attack', V(-64, 63, 0, 64)), (8, 'Decay', V(-64, 63, 0, 64)), (9, 'Release', V(-64, 63, 0, 64)), (10, 'Vibrato 遅れ', V(-64, 63, 0, 64))]
    # factory contents (emulator RQ1): MSB 64 = the SC-88 map tones, MSB 65 = the SC-55 map tones; source PC = the program
    cid = ID_USER
    for b in (0, 1):
        fu = folder('ユーザー音色 MSB %d' % (64 + b))
        for p, n, v, *note in UT:
            if p == 0:
                v = dict(v, default=2 if b == 0 else 1)
            ccm(cid, 'ユーザー%d %s' % (64 + b, n), rsx('20H %02XH' % (b * 16 + p), '#GL #VL'), v, gate=V(0, 127, 0, table=T.PC, name='PC'),
                memo='Gate = ユーザー音色のプログラム番号。20 %X%X pp。' % (b, p) + (note[0] if note else ''), color=C_USER, sync='LastEachGate',
                source='20 b%X pp; factory value read back on the emulator' % p)
            add(fu, cid)
            cid += 1
        F_USER['items'].append(('folder', fu))
    UD = [(1, '発音ノート', V(0, 127, 60, typ='Key')), (2, '音量', V(0, 127, 127)), (3, '排他グループ', V(0, 127, 0)), (4, 'Pan', V(0, 127, 64, table=T.PANRND)),
          (5, 'Reverb 送り量', V(0, 127, 0)), (6, 'Chorus 送り量', V(0, 127, 0)), (7, 'Note Off 受信', V(0, 1, 0, table=T.RX)), (8, 'Note On 受信', V(0, 1, 1, table=T.RX)),
          (9, 'Delay 送り量', V(0, 127, 0)), (10, '元のマップ', V(1, 4, 4, table=T.MAP0)), (11, '元のドラム・セット PC', V(0, 127, 0, table=T.PC)),
          (12, '元のノート', V(0, 127, 60, typ='Key'), '初期値は Gate と同じノート (工場出荷時)。')]
    # factory contents (emulator RQ1 21 dA-dC rr): set 65 = SC-88 map STANDARD 1, set 66 = SC-55 map STANDARD, same key
    for d in (0, 1):
        fd = folder('ユーザー・ドラム %d' % (65 + d))
        for p, n, v, *note in UD:
            if p == 10:
                v = dict(v, default=2 if d == 0 else 1)
            ccm(cid, 'ユーザードラム%d %s' % (65 + d, n), rsx('21H %02XH' % (d * 16 + p), '#GL #VL'), v, gate=KEY(),
                memo='Gate = 楽器のノート。21 %X%X rr。' % (d, p) + (note[0] if note else ''), color=C_USER, sync='LastEachGate', source='21 d%X rr' % p)
            add(fd, cid)
            cid += 1
        F_USER['items'].append(('folder', fd))
    assert cid == 1301, cid

    for i in (ID_PB, ID_PBR, 7, 11, 10, 1, 64, 91, 93, 94, 74, 71, ID_GS_RESET, ID_PART_MODE, ID_EFX_ASSIGN, ID_EFX_TYPE):
        add(F_FAV, i, {})
    D.folders = [F_FAV, F_SYS, F_FX, F_PART, F_CTRL, F_DRUM, F_SCALE, F_UND, F_GM2, F_USER]


# ---------------------------------------------------------------------------------------------------- templates

def build_templates(D, data):
    tl = D.templates

    def T_(tid, name, memo, events, fold):
        tl.append({'id': tid, 'name': name, 'memo': memo, 'events': events, 'folder': fold})

    def cc(i, v=None, g=None):
        e = {'cc': i}
        if v is not None:
            e['value'] = v
        if g is not None:
            e['gate'] = g
        return e

    def pc(mode='Auto'):
        return {'pc': True, 'mode': mode, 'PC': 1, 'MSB': 0, 'LSB': 4}

    T_(0, 'パート初期化', 'Program Change (SC-8850 マップの 1 番。リズム・トラックではドラム・セット)、音量 100、Pan 中央、Expression 127、送り量 (Reverb 40 / Chorus 0 / Delay 0)、Pitch Bend 幅 2、RPN 解除、Modulation 0、Pitch Bend 0。\\nどれも GS リセット直後の値です。編集の出発点にしてください。',
       [pc('Auto'), cc(7, 100), cc(10, 0), cc(11, 127), cc(91, 40), cc(93, 0), cc(94, 0), cc(ID_PBR, 2), cc(ID_RPN_NULL), cc(1, 0), cc(ID_PB, 0)], '初期化')
    T_(1, 'パート初期化 (ドラム)', 'ドラム・セット (SC-8850 マップの STANDARD 1) を選び、音量・Pan・Expression・送り量を初期値にします。', [pc('Drumset'), cc(7, 100), cc(10, 0), cc(11, 127), cc(91, 40), cc(93, 0), cc(94, 0)], '初期化')
    T_(2, 'GS リセット', 'GS リセットを送ります。次のイベントまで 50ms 以上 (120BPM・分解能 480 で 60 Tick 以上) あけてください。', [cc(ID_GS_RESET), {'comment': 'GS リセット: 次のイベントまで 50ms 以上あける'}], '初期化')
    T_(3, 'GM2 System On', 'GM2 モードにします。次のイベントまで 50ms 以上あけてください。', [cc(ID_GM2_ON), {'comment': 'GM2 System On: 次のイベントまで 50ms 以上あける'}], '初期化')
    T_(4, '音色変更をリセット', 'Cutoff・Resonance・Attack・Decay・Release・Vibrato を音色どおり (0) に戻します。', [cc(n, 0) for n in (74, 71, 73, 75, 72, 76, 77, 78)], '初期化')
    T_(5, 'エフェクト無効 (デジタル無音)', 'Reverb・Chorus・Delay の音量を 0 にします (40 01 33 / 3A / 58)。\\n無音時にエフェクトが出す一定値 (DC) が消え、出力が完全な 0 になります。GS リセットや All Sound Off では消えません。',
       [cc(ID_REV_LEVEL, 0), cc(ID_CHO_LEVEL, 0), cc(ID_DLY_LEVEL, 0)], '初期化')
    T_(6, 'エフェクト送り量 0 (このパート)', 'このパートの Reverb・Chorus・Delay 送り量を 0 にします。', [cc(91, 0), cc(93, 0), cc(94, 0)], '初期化')
    T_(7, 'RPN/NRPN 解除', 'RPN Null を送ります。', [cc(ID_RPN_NULL)], '初期化')
    T_(8, 'エフェクト初期値 (GS)', 'GS リセット直後と同じエフェクト設定を送ります (Reverb Hall 2 / Chorus 3 / Delay 1 / EQ 平坦 / EFX Thru)。値はエミュレーターで GS リセット後の RAM と照合済み。',
       [cc(ID_REV_TYPE, 4), cc(ID_REV_LEVEL, 64), cc(ID_CHO_TYPE, 2), cc(ID_CHO_LEVEL, 64), cc(ID_DLY_TYPE, 0), cc(ID_DLY_LEVEL, 64), cc(252, 0), cc(253, 0), cc(254, 0), cc(255, 0), cc(ID_EFX_TYPE, 0)], '初期化')
    T_(9, 'GM System On', 'GM1 モードにします。次のイベントまで 50ms 以上あけてください。', [cc(ID_GM_ON), {'comment': 'GM System On: 次のイベントまで 50ms 以上あける'}], '初期化')
    tid = 10
    for p in (1, 2, 3, 4, 5, 7, 12, 24):
        T_(tid, 'Pitch Bend 幅 %d' % p, 'RPN で Pitch Bend の幅を %d 半音にして、RPN を解除します。' % p, [cc(ID_PBR, p), cc(ID_RPN_NULL)], 'Pitch Bend 幅')
        tid += 1
    for k in (4, 3, 2, 1):
        n = MAP_NAMES[k]
        T_(tid, 'このパートの LSB 0 を %s マップに' % n,
           'このパートで Bank Select LSB 0 (パネル選択) の Program Change が %s マップの音色を選ぶようにします (LSB 0 のマップ = %d)。\\nLSB 1-4 を付けた Program Change はそのマップのままです。この後に Program Change を置いてください。' % (n, k),
           [cc(ID_LSB0_MAP, k)], 'マップ選択')
        tid += 1
    for k in (4, 3, 2, 1):
        n = MAP_NAMES[k]
        gates = [0x40 | (0 if p == 10 else p if p < 10 else p - 1) for p in range(1, 17)]
        T_(tid, '全パートの LSB 0 を %s マップに (%s 互換)' % (n, n),
           'このポートの 16 パートで、Bank Select LSB 0 (パネル選択) が %s マップになるようにします。\\nSC-8850 には SC-88 モードのような別モードがないため (エミュレーターで確認)、LSB を送らない %s 用のデータはこれで互換にします。' % (n, n),
           [cc(ID_LSB0_MAP_GATE, k, g) for g in gates], 'マップ選択')
        tid += 1
    T_(tid, 'ドラム・パートにする (マップ1)', 'このパートをドラム・パート (ドラム 1) にします。', [cc(ID_PART_MODE, 1)], 'ドラム')
    tid += 1
    T_(tid, 'ドラム・パートにする (マップ2)', '2 つ目のドラム・パート (ドラム 2) にします。キットの編集をパート 10 と分けたいときに使います。', [cc(ID_PART_MODE, 2)], 'ドラム')
    tid += 1
    T_(tid, '通常パートに戻す', 'このパートを通常のパートに戻します。', [cc(ID_PART_MODE, 0)], 'ドラム')
    tid += 1
    T_(tid, 'ポートとブロックを標準に', 'ブロック A01-A16 = ポート A ... D01-D16 = ポート D (受信ポートの割り当てを初期状態に戻します)。', [cc(ID_BLOCK_PORT, b >> 4, b) for b in range(64)], '複数ポート')
    tid += 1
    T_(tid, 'マスター設定を初期値に', 'マスター音量 127、マスター音程 0、マスター移調 0、マスター Pan 中央。', [cc(205, 127), cc(207, 0), cc(208, 0), cc(209, 0)], 'マスター')
    tid += 1
    emu = data['efx']['firmwareDefaults']
    for m, n in enumerate(REV_TYPES):
        r = emu['reverb'][str(m)]   # macro, character, preLPF, level, time, fb, (unused), predelay
        T_(tid, 'Reverb: %s' % n, 'Reverb タイプとその初期値 (実機ファームで確認、取扱説明書の表と一致)。',
           [cc(ID_REV_TYPE, m), cc(221, r[1]), cc(222, r[2]), cc(ID_REV_LEVEL, r[3]), cc(224, r[4]), cc(225, r[5]), cc(226, r[7])], 'エフェクト・プリセット/Reverb')
        tid += 1
    for m, n in enumerate(CHO_TYPES):
        c = emu['chorus'][str(m)]   # macro, preLPF, level, fb, delay, rate, depth, toRev, toDly
        T_(tid, 'Chorus: %s' % n, 'Chorus タイプとその初期値 (実機ファームで確認、取扱説明書の表と一致)。',
           [cc(ID_CHO_TYPE, m), cc(228, c[1]), cc(ID_CHO_LEVEL, c[2]), cc(230, c[3]), cc(231, c[4]), cc(232, c[5]), cc(233, c[6]), cc(234, c[7]), cc(235, c[8])], 'エフェクト・プリセット/Chorus')
        tid += 1
    for m, n in enumerate(DLY_TYPES):
        d = emu['delay'][str(m)]    # macro, preLPF, timeC, ratioL, ratioR, levC, levL, levR, level, fb, toRev
        T_(tid, 'Delay: %s' % n, 'Delay タイプとその初期値 (実機ファームで確認、取扱説明書の表と一致)。',
           [cc(ID_DLY_TYPE, m), cc(241, d[1]), cc(242, d[2]), cc(243, d[3]), cc(244, d[4]), cc(245, d[5]), cc(246, d[6]), cc(247, d[7]), cc(ID_DLY_LEVEL, d[8]), cc(249, d[9] - 64), cc(250, d[10])], 'エフェクト・プリセット/Delay')
        tid += 1
    for info in D.efx_types:
        ev = [cc(info['selectId'])]
        for p in info['params']:
            off = (D.ccms[p['ccm']]['value'] or {}).get('offset', 0)
            if p['default'] is not None:
                ev.append(cc(p['ccm'], p['default'] - off))
        cat = [c for c, r in EFX_CAT if info['num'] in r]
        T_(tid, 'EFX: %02d %s' % (info['num'], info['name']), 'EFX タイプと全パラメーターの初期値 (実機ファームで確認)。\\nEFX をかけるパートでは「EFX 使用」を「使う」にしてください。', ev,
           'エフェクト・プリセット/EFX' + ('/' + cat[0] if cat else ''))
        tid += 1
    just_c = [0, -8, 4, 16, -14, -2, -10, 2, 14, -16, 14, -12]
    T_(tid, '平均律', '音律を全て 0 にします (初期状態)。', [cc(ID_SCALE + k, 0) for k in range(12)], '音律')
    tid += 1
    for key in range(12):
        vals = [just_c[(n - key) % 12] for n in range(12)]
        T_(tid, '純正律 (主音 %s)' % NOTES[key], '取扱説明書の純正律 (主音 C) を主音 %s に移したもの。' % NOTES[key], [cc(ID_SCALE + k, vals[k]) for k in range(12)], '音律')
        tid += 1
    T_(tid, 'アラビア風音階', '取扱説明書の設定例。', [cc(ID_SCALE + k, v) for k, v in enumerate([-6, 45, -2, -12, -51, -8, 43, -4, 47, 0, -10, -49])], '音律')
    tid += 1
    pyth = []
    for n in range(12):
        k = (n * 7) % 12
        fifths = k if k <= 6 else k - 12
        r = 1.5 ** fifths
        while r >= 2:
            r /= 2
        while r < 1:
            r *= 2
        pyth.append(round(1200 * math.log2(r) - 100 * n))
    T_(tid, 'ピタゴラス音律 (主音 C)', '計算値 (純正 5 度の積み重ね)。', [cc(ID_SCALE + k, v) for k, v in enumerate(pyth)], '音律')
    tid += 1
    mean = []
    for n in range(12):
        k = (n * 7) % 12
        fifths = k if k <= 8 else k - 12      # Eb .. G#
        c = (fifths * (1200 * math.log2(1.5) - 21.506 / 4)) % 1200
        mean.append(round(c - 100 * n))
    T_(tid, '中全音律 (1/4 コンマ、主音 C)', '計算値 (E♭ - G# の範囲)。', [cc(ID_SCALE + k, v) for k, v in enumerate(mean)], '音律')
    tid += 1


def build_default(D):
    D.default = {
        'conductor': [{'mark': 'セットアップ', 'tick': 0}, {'tempo': '120.0', 'tick': 0}, {'timeSignature': '4/4', 'tick': 0},
                      {'mark': '曲の開始', 'tick': 1920}, {'eot': 1920}],
        'setup': {'name': 'セットアップ (全体)', 'ch': 1, 'events': [
            {'tick': 0, 'cc': ID_GS_RESET}, {'tick': 0, 'comment': 'GS リセット後 50ms 以上あける'},
            {'tick': 120, 'template': 8}, {'eot': 1920}]},
        'tracks': [{'ch': c, 'name': 'ドラム (パート 10)' if c == 10 else 'パート %d' % c, 'mode': 'Rhythm' if c == 10 else None, 'current': c == 1,
                    'events': [{'tick': 480, 'template': 1 if c == 10 else 0}, {'eot': 1920}]} for c in range(1, 17)],
    }


# ---------------------------------------------------------------------------------------------------- tone maps and kits

def build_lists(D, data):
    maps, extra = data['maps']['maps'], data['maps']['extra']
    kits = data['kits']

    def tone_map(entries, lsb_of):
        by_pc = collections.OrderedDict()
        for t in sorted(entries, key=lambda t: (t['program'], t['msb'])):
            by_pc.setdefault(t['program'], []).append((t['msb'], lsb_of(t), t['name']))
        out = []
        for pc, banks in by_pc.items():
            cap = [b for b in banks if b[0] == 0]
            out.append((pc, (cap or banks)[0][2], banks))
        return out

    for lsb in (4, 3, 2, 1):
        D.instruments.append(('%s マップ (LSB %d)' % (MAP_NAMES[lsb], lsb), tone_map(maps[str(lsb)], lambda t, l=lsb: l)))
    D.instruments.append(('パネル選択マップ (LSB 0、初期値 SC-8850)', tone_map(maps['4'], lambda t: 0)))
    D.instruments.append(('GM2 音色 (MSB 121)', tone_map(extra['gm2'], lambda t: t['lsb'])))
    ui = extra['userInstruments']
    user = [{'msb': 64, 'program': u['program'], 'name': u['default_name']} for u in ui['msb64']] + \
           [{'msb': 65, 'program': u['program'], 'name': u['default_name']} for u in ui['msb65']]
    D.instruments.append(('ユーザー音色 (MSB 64/65、初期内容)', tone_map(user, lambda t: 4)))
    # LSB 119: its tones use the tone record name (the LCD shows unrelated names there), except where the same
    # record has a name in the display list of maps 1-4 ((119, 8, 49) and (119, 0, 50): 'SlowStrings')
    shown = {}
    for l in ('4', '3', '2', '1'):
        for t in maps[l]:
            if t.get('name_source') == 'display list' and t.get('rom_tone'):
                shown.setdefault((t['rom_tone']['kind'], t['rom_tone']['index']), t['name'])
    hidden = []
    for t in extra['hiddenMapLsb119']['tones']:
        if t.get('name_source') != 'display list' and t.get('rom_tone'):
            t = dict(t, name=shown.get((t['rom_tone']['kind'], t['rom_tone']['index']), t['name']))
        hidden.append(t)
    D.instruments.append(('未公開: XG 配列マップ (LSB 119)', tone_map(hidden, lambda t: 119)))

    # key names: the display-list names. The CM-64/32L keys already carry the SC-55 map names (the same ROM kit
    # 37 in every map). The SC-88Pro TR-808 keys 97-127 have no name of their own (LCD '--------'); they take the
    # name the SC-8850 map TR-808 (the same ROM kit 11, same records) gives the key.
    k8850 = {k['program']: {e['key']: e for e in k['keys']} for k in kits['kits']['4']}

    def key_name(e, program):
        if e.get('name_source') == 'tone record':
            f = k8850.get(program, {}).get(e['key'])
            if f and f.get('record') == e.get('record') and f.get('name_source') == 'display list':
                return f['name']
        return e['name']

    def kit_entry(kit, msb, lsb, name=None):
        nm = name or kit.get('ram_name') or kit['name']
        return (kit['program'], nm, [(msb, lsb, nm, [(e['key'], key_name(e, kit['program']) if lsb in (1, 2, 3) else e['name'])
                                                     for e in sorted(kit['keys'], key=lambda e: e['key'])])])

    def user_kits(lsb):
        # user drum sets 65/66 (factory contents) exist in maps 2-4, LSB 0 and LSB 119 (emulator), not in SC-55
        out = []
        for pc in ('65', '66'):
            src = kits['userDrumSetContents'][pc]
            base = [k for k in kits['kits'][str(src['map'])] if k['program'] == src['program']][0]
            k = dict(base, program=int(pc))
            out.append(kit_entry(k, 0, lsb, '%s (ユーザー)' % (base.get('ram_name') or base['name'])))
        return out

    def kit_map(lsb, content_lsb):
        out = [kit_entry(k, 0, lsb) for k in kits['kits'][str(content_lsb)]]
        if content_lsb != 1:
            out += user_kits(lsb)
        return sorted(out, key=lambda x: x[0])

    for lsb in (4, 3, 2, 1):
        D.drumsets.append(('%s マップ (LSB %d)' % (MAP_NAMES[lsb], lsb), kit_map(lsb, lsb)))
    D.drumsets.append(('パネル選択マップ (LSB 0、初期値 SC-8850)', kit_map(0, 4)))
    D.drumsets.append(('GM2 ドラム・セット (MSB 120)', [kit_entry(k, 120, 0) for k in extra['gm2Kits']]))
    D.drumsets.append(('未公開: XG 配列マップ (LSB 119)',
                       sorted([kit_entry(k, 0, 119) for k in extra['hiddenMapLsb119']['kits']] + user_kits(119), key=lambda x: x[0])))


# ---------------------------------------------------------------------------------------------------- memo helper

def value_summary(D, v):
    if not v:
        return ''
    off = v.get('offset', 0)
    lo, hi = v['min'], v['max']
    d = v.get('default', lo if lo > 0 else 0 if lo <= 0 <= hi else lo)
    tid = v.get('tableId')
    if tid is not None:
        lab = dict((val, l) for l, val in D.tables[tid]['entries'])
        s = '初期値 %s' % lab.get(d, d)
    else:
        s = '値 %s - %s、初期値 %s' % (fmt_signed(lo, off), fmt_signed(hi, off), fmt_signed(d, off))
        if v.get('name'):
            s += ' (単位 %s)' % v['name']
    return s


def fmt_signed(x, off):
    return ('%+d' % x if x else '0') if off else str(x)


# ---------------------------------------------------------------------------------------------------- XML

NORMALISE = {'〜': '～', '−': '－', '‖': '∥', '¢': '￠', '£': '￡', '¬': '￢'}


def esc(s):
    s = str(s)
    for a, b in NORMALISE.items():
        s = s.replace(a, b)
    return s.replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;').replace('"', '&quot;')


def attrs(pairs):
    return ''.join(' %s="%s"' % (k, esc(v)) for k, v in pairs if v is not None)


def value_tag(tag, v):
    if v is None:
        return None
    lo, hi = v['min'], v['max']
    d = v.get('default')
    if d is None:
        d = 0 if lo <= 0 <= hi else lo
    return '<%s%s />' % (tag, attrs([('Default', d), ('Min', lo), ('Max', hi), ('Offset', v.get('offset')), ('Name', v.get('name')),
                                      ('Type', v.get('type')), ('TableID', v.get('tableId'))]))


def write_xml(D):
    L = []
    w = lambda depth, s: L.append('\t' * depth + s)
    w(0, '<?xml version="1.0" encoding="Shift_JIS"?>')
    w(0, '<ModuleData%s>' % attrs(MODULE.items()))
    w(1, '<RhythmTrackDefault Gate="120" />')
    w(1, '<ExclusiveEventDefault Data="F0H 41H 10H 42H 12H [ ] F7H" />')
    w(1, '<ProgramChangeEventPropertyDlg AutoPreviewDelay="10" />')
    w(1, '<ControlChangeEventDefault ID="7" />')
    w(1, '<PitchBend ID="%d" />' % ID_PB)
    w(1, '<PitchBendRange ID="%d" />' % ID_PBR)

    w(1, '<InstrumentList>')
    for mname, pcs in D.instruments:
        w(2, '<Map%s>' % attrs([('Name', mname)]))
        for pc, pname, banks in pcs:
            w(3, '<PC%s>' % attrs([('Name', pname), ('PC', pc)]))
            for msb, lsb, n in banks:
                w(4, '<Bank%s />' % attrs([('Name', n), ('MSB', msb), ('LSB', lsb)]))
            w(3, '</PC>')
        w(2, '</Map>')
    w(1, '</InstrumentList>')

    w(1, '<DrumSetList>')
    for mname, pcs in D.drumsets:
        w(2, '<Map%s>' % attrs([('Name', mname)]))
        for pc, pname, banks in pcs:
            w(3, '<PC%s>' % attrs([('Name', pname), ('PC', pc)]))
            for msb, lsb, n, tones in banks:
                w(4, '<Bank%s>' % attrs([('Name', n), ('MSB', msb), ('LSB', lsb)]))
                for key, tn in tones:
                    w(5, '<Tone%s />' % attrs([('Name', tn), ('Key', key)]))
                w(4, '</Bank>')
            w(3, '</PC>')
        w(2, '</Map>')
    w(1, '</DrumSetList>')

    w(1, '<ControlChangeMacroList>')
    for t in D.tables.values():
        w(2, '<Table ID="%d">' % t['id'])
        for l, v in t['entries']:
            w(3, '<Entry%s />' % attrs([('Label', l), ('Value', v)]))
        w(2, '</Table>')
    defined = set()

    def write_ccm(depth, c):
        w(depth, '<CCM%s>' % attrs([('ID', c['id']), ('Name', c['name']), ('Color', c['color']), ('Sync', c['sync'])]))
        for tag, v in (('Value', c['value']), ('Gate', c['gate'])):
            s = value_tag(tag, v)
            if s:
                w(depth + 1, s)
        memo = c['memo']
        summ = value_summary(D, c['value'])
        if summ and '初期値' not in memo:
            memo = (memo + '\\n' if memo else '') + summ
        if memo:
            w(depth + 1, '<Memo>%s</Memo>' % esc(memo))
        w(depth + 1, '<Data>%s</Data>' % esc(c['data']))
        w(depth, '</CCM>')

    def write_folder(depth, f):
        w(depth, '<Folder%s>' % attrs([('Name', f['name'])]))
        if f['memo']:
            w(depth + 1, '<Memo>%s</Memo>' % esc(f['memo']))
        for it in f['items']:
            if it[0] == 'folder':
                write_folder(depth + 1, it[1])
            elif it[0] == 'ccm':
                assert it[1] not in defined, it
                defined.add(it[1])
                write_ccm(depth + 1, D.ccms[it[1]])
            else:
                c = D.ccms[it[1]]
                ov = it[2]
                val = ov.get('Value')
                w(depth + 1, '<CCMLink%s />' % attrs([('ID', it[1]), ('Value', val if (val is not None and c['value']) else None), ('Gate', ov.get('Gate'))]))
        w(depth, '</Folder>')
    for f in D.folders:
        write_folder(2, f)
    missing = set(D.ccms) - defined
    assert not missing, sorted(missing)
    w(1, '</ControlChangeMacroList>')

    w(1, '<TemplateList>')
    tree = collections.OrderedDict()
    for t in D.templates:
        node = tree
        for part in t['folder'].split('/'):
            node = node.setdefault(part, collections.OrderedDict())
        node.setdefault(None, []).append(t)

    def write_tfolder(depth, name, node):
        w(depth, '<Folder%s>' % attrs([('Name', name)]))
        for t in node.get(None, []):
            w(depth + 1, '<Template%s>' % attrs([('ID', t['id']), ('Name', t['name'])]))
            if t['memo']:
                w(depth + 2, '<Memo>%s</Memo>' % esc(t['memo']))
            for e in t['events']:
                if 'pc' in e:
                    w(depth + 2, '<PC%s />' % attrs([('PC', e['PC']), ('MSB', e['MSB']), ('LSB', e['LSB']), ('Mode', e['mode'])]))
                elif 'comment' in e:
                    w(depth + 2, '<Comment%s />' % attrs([('Text', e['comment'])]))
                else:
                    w(depth + 2, '<CC%s />' % attrs([('ID', e['cc']), ('Value', e.get('value')), ('Gate', e.get('gate'))]))
            w(depth + 1, '</Template>')
        for k, sub in node.items():
            if k is not None:
                write_tfolder(depth + 1, k, sub)
        w(depth, '</Folder>')
    for k, sub in tree.items():
        write_tfolder(2, k, sub)
    w(1, '</TemplateList>')

    w(1, '<DefaultData>')
    dd = D.default
    w(2, '<Track Mode="Conductor">')
    for e in dd['conductor']:
        if 'mark' in e:
            w(3, '<Mark%s />' % attrs([('Tick', e['tick']), ('Name', e['mark'])]))
        elif 'tempo' in e:
            w(3, '<Tempo%s />' % attrs([('Tick', e['tick']), ('Tempo', e['tempo'])]))
        elif 'timeSignature' in e:
            w(3, '<TimeSignature%s />' % attrs([('Tick', e['tick']), ('TimeSignature', e['timeSignature'])]))
        elif 'eot' in e:
            w(3, '<EOT Tick="%d" />' % e['eot'])
    w(2, '</Track>')

    def track_events(depth, events):
        for e in events:
            if 'eot' in e:
                w(depth, '<EOT Tick="%d" />' % e['eot'])
            elif 'template' in e:
                w(depth, '<Template%s />' % attrs([('ID', e['template']), ('Tick', e['tick']), ('Step', 0)]))
            elif 'comment' in e:
                w(depth, '<Comment%s />' % attrs([('Tick', e['tick']), ('Text', e['comment'])]))
            else:
                w(depth, '<CC%s />' % attrs([('Tick', e['tick']), ('ID', e['cc']), ('Value', e.get('value')), ('Gate', e.get('gate'))]))
    s = dd['setup']
    w(2, '<Track%s>' % attrs([('Name', s['name']), ('Ch', s['ch'])]))
    track_events(3, s['events'])
    w(2, '</Track>')
    for t in dd['tracks']:
        w(2, '<Track%s>' % attrs([('Name', t['name']), ('Ch', t['ch']), ('Mode', t['mode']), ('Current', '1' if t['current'] else None)]))
        track_events(3, t['events'])
        w(2, '</Track>')
    w(1, '</DefaultData>')
    w(0, '</ModuleData>')
    return '\r\n'.join(L) + '\r\n'


# ---------------------------------------------------------------------------------------------------- checks

VARS = {'#VL', '#VH', '#GL', '#GH', '#CH', '#1CH', '#2CH', '#3CH', '#PCH', '#1RCH', '#2RCH', '#4RCH', '#VF1', '#VF2', '#VF3', '#VF4', '#NONE'}
APP_TOKENS = {'#VL', '#VH', '#GL', '#VF1', '#VF2', '#VF3', '#VF4', '#1RCH', '#2RCH', '#4RCH'}


def lit(tok):
    m = re.fullmatch(r'([0-9A-Fa-f]{1,2})[Hh]', tok)
    if m:
        return int(m.group(1), 16)
    if re.fullmatch(r'\d+', tok):
        return int(tok)
    return None


def jis_ok(raw):
    """True if the CP932 bytes hold only ASCII, half-width kana and JIS X 0208 (no NEC/IBM extensions)."""
    i = 0
    while i < len(raw):
        b = raw[i]
        if b < 0x80 or 0xA1 <= b <= 0xDF:
            i += 1
            continue
        if b == 0x87 or 0xED <= b <= 0xEE or 0xFA <= b <= 0xFC:
            return False
        i += 2
    return True


def roland_address_set(midi):
    """Every byte address the firmware parameter table covers, x/m/b/d/rr/pp as wildcards."""
    cover = set()
    for p in midi['rolandSysEx']['parameters']:
        a = p['address'].upper()
        size = p.get('size', 1) or 1
        base = int(re.sub(r'[^0-9A-F]', '0', a[4:]), 16) if re.fullmatch(r'[0-9A-F]{2}', a[4:]) else None
        if base is None:   # rr / pp as the last byte
            cover.add(a)
            continue
        for k in range(size):
            cover.add(a[:4] + '%02X' % (base + k))
    for u in midi['rolandSysEx'].get('undocumented', []):
        a = u['address'].upper()
        for k in range(u.get('size', 1) or 1):
            cover.add(a[:4] + '%02X' % (int(a[4:], 16) + k) if re.fullmatch(r'[0-9A-F]{2}', a[4:]) else a)
    return cover


def check(path, midi=None):
    """Check a written definition. Returns (errors, stats)."""
    errors = []
    raw = open(path, 'rb').read()
    if not raw.startswith(b'<?xml version="1.0" encoding="Shift_JIS"?>\r\n'):
        errors.append('declaration / CRLF')
    try:
        text = raw.decode('cp932')
    except UnicodeDecodeError as e:
        return ['not CP932: %s' % e], {}
    if text.encode('cp932') != raw:
        errors.append('CP932 round trip differs')
    if not jis_ok(raw):
        errors.append('characters outside JIS X 0208 (NEC/IBM extensions)')
    rest = text.replace('\r\n', '')
    if '\r' in rest or '\n' in rest:
        errors.append('bare CR or LF')
    body = re.sub(r'^<\?xml[^>]*\?>', '', text)
    try:
        root = ET.fromstring(body)
    except ET.ParseError as e:
        return errors + ['XML: %s' % e], {}
    stats = collections.Counter()
    cover = roland_address_set(midi) if midi else None

    # tone and drum lists
    for sec in ('InstrumentList', 'DrumSetList'):
        seen = {}
        for m in root.find(sec).findall('Map'):
            stats[sec + ' maps'] += 1
            for pc in m.findall('PC'):
                n = int(pc.get('PC'))
                if not 1 <= n <= 128:
                    errors.append('%s PC %s' % (sec, n))
                banks = pc.findall('Bank')
                if not banks:
                    errors.append('%s %s PC %d without Bank' % (sec, m.get('Name'), n))
                for b in banks:
                    stats[sec + ' banks'] += 1
                    k = (int(b.get('MSB')), int(b.get('LSB')), n)
                    if k in seen:
                        errors.append('%s duplicate (MSB, LSB, PC) %s in %s and %s' % (sec, k, seen[k], m.get('Name')))
                    seen[k] = m.get('Name')
                    for t in b.findall('Tone'):
                        stats['drum tones'] += 1
                        if not 0 <= int(t.get('Key')) <= 127:
                            errors.append('Tone key %s' % t.get('Key'))

    cml = root.find('ControlChangeMacroList')
    tables = {}
    for t in cml.iter('Table'):
        tid = int(t.get('ID'))
        if tid in tables:
            errors.append('duplicate Table %d' % tid)
        tables[tid] = [int(e.get('Value')) for e in t.findall('Entry')]
    ccms = {}
    for c in cml.iter('CCM'):
        i = int(c.get('ID'))
        if i in ccms:
            errors.append('duplicate CCM %d' % i)
        if not 0 <= i <= 1300:
            errors.append('CCM ID %d out of range' % i)
        ccms[i] = c
    for l in cml.iter('CCMLink'):
        if int(l.get('ID')) not in ccms:
            errors.append('CCMLink to missing %s' % l.get('ID'))
    stats['CCM'] = len(ccms)
    stats['CCMLink'] = sum(1 for _ in cml.iter('CCMLink'))
    stats['Table'] = len(tables)

    for i, c in ccms.items():
        name = '%d %s' % (i, c.get('Name'))
        vt, gt = c.find('Value'), c.find('Gate')
        for tag in (vt, gt):
            if tag is None:
                continue
            lo, hi, d = int(tag.get('Min', 0)), int(tag.get('Max', 127)), int(tag.get('Default', 0))
            if not lo <= d <= hi:
                errors.append('%s: default %d outside %d..%d' % (name, d, lo, hi))
            if tag.get('TableID') is not None:
                tid = int(tag.get('TableID'))
                if tid not in tables:
                    errors.append('%s: missing table %d' % (name, tid))
                elif any(not lo <= v <= hi for v in tables[tid]):
                    errors.append('%s: table %d entries outside %d..%d' % (name, tid, lo, hi))
        data = c.findtext('Data') or ''
        toks = data.split(' ')
        if '' in toks:
            errors.append('%s: double space in Data' % name)
        cmds = [k for k, t in enumerate(toks) if t.startswith('@')]
        if cmds != [0]:
            errors.append('%s: expected one command' % name)
            continue
        cmd, args = toks[0], toks[1:]
        for k, a in enumerate(args):
            if cmd == '@SYSEX' and k in (0, len(args) - 1):
                continue
            if a.startswith('#') and a not in VARS:
                errors.append('%s: unknown variable %s' % (name, a))
            if not a.startswith('#') and a not in '[]' and lit(a) is None:
                errors.append('%s: bad literal %s' % (name, a))
            if lit(a) is not None and lit(a) > 0x7F and cmd != '@CC':
                errors.append('%s: literal > 7FH %s' % (name, a))

        # value range must fit the bytes sent
        def span(tag):
            if tag is None:
                return None
            off = int(tag.get('Offset', 0))
            return int(tag.get('Min', 0)) + off, int(tag.get('Max', 127)) + off
        vs, gs = span(vt), span(gt)
        if vs:
            cap = 16383 if '#VH' in args else 0xFFFF if '#VF4' in args else 0xFF if '#VF2' in args else 127
            if cmd == '@PB':
                cap = 16383
            if vs[0] < 0 or vs[1] > cap:
                errors.append('%s: sent value %s exceeds 0..%d' % (name, vs, cap))
            if not any(v in args for v in ('#VL', '#VH', '#VF1')):
                errors.append('%s: Value not used in Data' % name)
        elif any(v in args for v in ('#VL', '#VH', '#VF1')):
            errors.append('%s: Data uses #V* without Value' % name)
        if gs:
            if gs[0] < 0 or gs[1] > 127:
                errors.append('%s: sent gate %s exceeds 0..127' % (name, gs))
            if '#GL' not in args:
                errors.append('%s: Gate not used in Data' % name)
        elif '#GL' in args:
            errors.append('%s: Data uses #GL without Gate' % name)

        if cmd == '@CC':
            if len(args) != 2 or (i < 128 and lit(args[0]) != i):
                errors.append('%s: @CC form' % name)
        elif cmd in ('@RPN', '@NRPN'):
            if len(args) != 4 or '#NONE' in args[:2] or (args[2] == '#NONE' and args[3] != '#NONE'):
                errors.append('%s: %s form' % (name, cmd))
        elif cmd == '@PB':
            if args != ['#VH', '#VL']:
                errors.append('%s: @PB form' % name)
        elif cmd == '@CP':
            if args != ['#VL']:
                errors.append('%s: @CP form' % name)
        elif cmd == '@PKP':
            if args != ['#GL', '#VL']:
                errors.append('%s: @PKP form' % name)
        elif cmd == '@SYSEX':
            stats['SysEx CCM'] += 1
            if args[0] != 'F0H' or args[-1] != 'F7H':
                errors.append('%s: SysEx framing' % name)
            if any(a.startswith('0x') or re.fullmatch(r'\d{2,}', a) for a in args):
                errors.append('%s: literal not in NNH form' % name)
            if any(a.startswith('#') and a not in APP_TOKENS and a != '#CH' for a in args):
                errors.append('%s: token the repo parser cannot read' % name)
            if args[1:5] == ['41H', '10H', '42H', '12H']:
                stats['Roland DT1 CCM'] += 1
                # checksum brackets: exactly one pair, from the first address byte to the byte before F7H
                if args.count('[') != 1 or args.count(']') != 1 or args[5] != '[' or args[-2] != ']':
                    errors.append('%s: checksum brackets not around address+data' % name)
                    continue
                inner = args[6:-2]
                if len(inner) < 4:
                    errors.append('%s: address+data too short' % name)
                    continue
                if cover is not None:
                    bad = roland_written(inner, c, tables)
                    miss = [a for a in bad if a not in cover]
                    if miss:
                        errors.append('%s: address not in the firmware parameter table: %s' % (name, miss))
            else:
                if '[' in args or ']' in args:
                    errors.append('%s: checksum brackets on a non-Roland message' % name)
                if args[1] not in ('7EH', '7FH'):
                    errors.append('%s: unexpected SysEx header' % name)
        else:
            errors.append('%s: unknown command %s' % (name, cmd))

    # folders: memo line breaks, EFX type folders hold their own parameter macros (links only to shared ones)
    type_folder_ccms = set()

    def walk(el, depth):
        stats['folder depth max'] = max(stats['folder depth max'], depth)
        if el.tag == 'Folder':
            if '\\n' in (el.findtext('Memo') or ''):
                errors.append('folder %s: \\n in a folder memo (undocumented there)' % el.get('Name'))
            own = [c for c in el.findall('CCM') if re.search(r'40H 03H 00H [0-9A-F]{2}H [0-9A-F]{2}H \] F7H', c.findtext('Data') or '')]
            if own:
                for c in el.findall('CCM'):
                    if c not in own:
                        type_folder_ccms.add(int(c.get('ID')))
        for ch in el:
            if ch.tag == 'Folder':
                walk(ch, depth + 1)
    walk(cml, 0)
    for l in cml.iter('CCMLink'):
        if int(l.get('ID')) in type_folder_ccms:
            errors.append('CCMLink to the type-specific EFX macro %s (its memo belongs to another type)' % l.get('ID'))

    # table-valued fields: defaults and the values given by links, templates and default data are table entries
    def entry_ok(i, att, val):
        tag = ccms[i].find(att)
        if tag is None or tag.get('TableID') is None:
            return True
        return int(val) in tables.get(int(tag.get('TableID')), [])
    for i, c in ccms.items():
        for att in ('Value', 'Gate'):
            tag = c.find(att)
            if tag is not None and tag.get('TableID') is not None and not entry_ok(i, att, tag.get('Default', 0)):
                errors.append('%d %s: %s default %s is not a table entry' % (i, c.get('Name'), att, tag.get('Default', 0)))
    for el in list(cml.iter('CCMLink')) + list(root.find('TemplateList').iter('CC')) + list(root.find('DefaultData').iter('CC')):
        i = int(el.get('ID'))
        for att in ('Value', 'Gate'):
            if el.get(att) is not None and i in ccms and not entry_ok(i, att, el.get(att)):
                errors.append('%s to CCM %d: %s %s is not a table entry' % (el.tag, i, att, el.get(att)))

    # sync: never two synced macros that send the same Data
    synced = collections.defaultdict(list)
    for i, c in ccms.items():
        if c.get('Sync'):
            synced[c.findtext('Data')].append(i)
            stats['Sync'] += 1
    for d, ids in synced.items():
        if len(ids) > 1:
            errors.append('synced macros with the same Data %s: %s' % (d, ids))

    # the user's language rule: effect terms in English, not katakana
    visible = []
    for el in cml.iter():
        for att in ('Name', 'Label'):
            if el.get(att):
                visible.append(el.get(att))
        if el.tag == 'Memo':
            visible.append(el.text or '')
    for el in list(root.find('TemplateList').iter()) + list(root.find('DefaultData').iter()):
        for att in ('Name', 'Text'):
            if el.get(att):
                visible.append(el.get(att))
        if el.tag == 'Memo':
            visible.append(el.text or '')
    for m in root.find('InstrumentList').findall('Map') + root.find('DrumSetList').findall('Map'):
        visible.append(m.get('Name'))
    for v in visible:
        for w in KATAKANA_BANNED:
            if w in v:
                errors.append('katakana %s in %r' % (w, v[:60]))

    # templates and default data
    tl = root.find('TemplateList')
    tids = set()
    for t in tl.iter('Template'):
        stats['Template'] += 1
        if t.get('ID') is not None:
            if int(t.get('ID')) in tids:
                errors.append('duplicate Template %s' % t.get('ID'))
            tids.add(int(t.get('ID')))
        for e in t.findall('CC'):
            i = int(e.get('ID'))
            if i not in ccms:
                errors.append('Template %s: missing CCM %d' % (t.get('Name'), i))
                continue
            for att, tag in (('Value', ccms[i].find('Value')), ('Gate', ccms[i].find('Gate'))):
                if e.get(att) is not None:
                    if tag is None:
                        errors.append('Template %s: %s given to CCM %d without %s' % (t.get('Name'), att, i, att))
                    elif not int(tag.get('Min', 0)) <= int(e.get(att)) <= int(tag.get('Max', 127)):
                        errors.append('Template %s: CCM %d %s %s out of range' % (t.get('Name'), i, att, e.get(att)))
    dd = root.find('DefaultData')
    if sum(1 for t in dd.findall('Track') if t.get('Mode') == 'Conductor') != 1:
        errors.append('DefaultData: one conductor track expected')
    for t in dd.findall('Track'):
        for e in t:
            if e.tag == 'Template' and int(e.get('ID')) not in tids:
                errors.append('DefaultData: missing template %s' % e.get('ID'))
            if e.tag == 'CC' and int(e.get('ID')) not in ccms:
                errors.append('DefaultData: missing CCM %s' % e.get('ID'))
    stats['DefaultData tracks'] = len(dd.findall('Track'))
    return errors, stats


def roland_written(inner, c, tables):
    """Normalised firmware addresses (as in rolandSysEx.parameters) of every byte a Roland macro writes."""
    a1, a2, a3, dat = inner[0], inner[1], inner[2], inner[3:]
    n = len(dat)
    if a1 == '40H' and a2 in ('#1RCH', '#2RCH', '#4RCH'):
        pre = '40' + a2[1] + 'X'
    elif a1 == '40H' and a2 == '#GL':
        g = c.find('Gate')
        hi = int(g.get('Min')) >> 4
        pre = '40%dX' % hi
    elif a1 == '41H':
        m = lit(a2)
        return ['41M%XRR' % (m & 15)] if a3 == '#GL' else ['41M%X%02X' % (m & 15, lit(a3))]
    elif a1 == '20H':
        return ['20B%XPP' % (lit(a2) & 15)]
    elif a1 == '21H':
        return ['21D%XRR' % (lit(a2) & 15)]
    elif a1 == '00H' and a2 == '01H' and a3 == '#GL':
        return ['000100']
    else:
        pre = '%02X%02X' % (lit(a1), lit(a2))
    base = lit(a3)
    return ['%s%02X' % (pre, base + k) for k in range(n)]


# ---------------------------------------------------------------------------------------------------- main

def build(defs):
    data = load_data(defs)
    D = Definition()
    build_tables(D, data)
    build_ccms(D, data)
    build_templates(D, data)
    build_default(D)
    build_lists(D, data)
    return D, data


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('-o', '--output', default=OUT, help='definition file to write (default: %(default)s)')
    ap.add_argument('--definitions', default=DEFS, help='folder with the input JSON (default: %(default)s)')
    ap.add_argument('--check', metavar='FILE', help='only check an existing definition file')
    a = ap.parse_args()
    midi = json.load(open(os.path.join(a.definitions, 'SC-8850_MIDI.json'), encoding='utf-8'))
    if a.check:
        errors, stats = check(a.check, midi)
    else:
        D, data = build(a.definitions)
        text = write_xml(D)
        raw = text.encode('cp932')    # raises on anything Shift_JIS cannot hold
        os.makedirs(os.path.dirname(os.path.abspath(a.output)), exist_ok=True)
        with open(a.output, 'wb') as f:
            f.write(raw)
        errors, stats = check(a.output, midi)
        stats['Template folders'] = len({t['folder'] for t in D.templates})
        print('wrote %s (%d bytes)' % (a.output, len(raw)))
    for k in sorted(stats):
        print('  %-24s %d' % (k, stats[k]))
    for e in errors:
        print('ERROR', e)
    if errors:
        sys.exit(1)
    print('checks passed')


if __name__ == '__main__':
    main()
