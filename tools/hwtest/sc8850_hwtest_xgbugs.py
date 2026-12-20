#!/usr/bin/env python3
"""第 66 回の XG モードのファームのバグ (docs/不具合候補.md #31-#34) の実機の試験: MIDI IN A / USB の
ポート A への SMF 5 つ。どれも XG System On で始まり、GS リセットで終わる。

  SC8850_XG_BULK.mid     #31  パート 1 のマルチパートの一括ダンプ (08 00 00、41 バイト: Strings、Note Shift +12、Reverb Send 127、Vibrato
                              Rate +32 / Depth 127、Cutoff -16) の後に和音。次に同じ Cutoff / Vibrato / Reverb を 1 つずつの書き込みで送り
                              また和音。純正: 最初の和音は明るくビブラートなし (一括は Dry Level の後で
                              捨てられる)。2 つ目だけが、こもって速く深いビブラート。どちらも 1 オクターブ上の Strings。直した後: どちらもこもる。
  SC8850_XG_DRUMEQ.mid   #32  Drum Setup 1 の鍵 36 の EQ Bass Gain 127 (30 24 20 7F) の後にキック。Pitch Coarse を 64 に戻してからキック。
                              純正: 最初のキックは 59 半音上 (クリック音)。直した後: すべて普通。
  SC8850_XG_PARTMODE.mid #33  パート 10 の Part Mode DRUMS1 (08 09 07 02)、Drum Setup 1 の鍵 36 の Pitch Coarse 127、キック。Pitch Coarse を
                              戻し、Drum Setup 2 の鍵 36 の Pitch Coarse 127、キック。純正: 最初のキックは普通、2 つ目が高い (パートが
                              セットアップ 2 に従う)。直した後: 最初が高く、2 つ目が普通。
  SC8850_XG_BANK.mid     #34  パート 1 の Bank MSB 127 だけ (08 00 01 7F) の後にチャンネル 1 の音符。パート 2 の Program Number 0 だけ
                              (08 01 03 00) の後にチャンネル 2 の音符。純正 (直しなし): チャンネル 1 はピアノのまま (MSB だけでは何も
                              しない)。チャンネル 2 がドラムのキットになる (置いておいた MSB 127 が別のパートに当たる)。
  SC8850_XG_WRAP.mid     #31  パートの一括 1500 個 (SysEx 72 KB、30 秒) の後にチャンネル 1 の音符。純正: 一括が約 1360 個で
                              ファームが番地 0 へ跳び、本体が答えなくなる (電源の入れ直しが要る)。直した後: 音符が鳴る。

    local/venv/bin/python tools/hwtest/sc8850_hwtest_xgbugs.py OUTDIR
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
from sc8850_debug_entry import GS_RESET, smf  # noqa: E402

XG_ON = bytes.fromhex('f0 43 10 4c 00 00 7e 00 f7')
BULK = [0x02, 0, 0, 48, 0, 0, 1, 0, 0x4c, 0x08, 0x00, 0x64, 0x40, 0x40, 0x40, 0x00, 0x7f, 0x7f, 0x00, 0x7f, 0x00, 0x60, 0x7f, 0x40,
        0x30, 0x40, 0x40, 0x40, 0x40, 0x40, 0x40, 0x40, 0x0a, 0, 0, 0x40, 0x40, 0x40, 0x0a, 0, 0]
BULK_PLAIN = [0x02, 0, 0, 0, 0, 0, 1, 0, 0x40, 0x08, 0x00, 0x64, 0x40, 0x40, 0x40, 0x00, 0x7f, 0x7f, 0x00, 0x28, 0x00, 0x40, 0x40, 0x40,
              0x40, 0x40, 0x40, 0x40, 0x40, 0x40, 0x40, 0x40, 0x0a, 0, 0, 0x40, 0x40, 0x40, 0x0a, 0, 0]
WRAP_N, WRAP_STEP = 1500, 0.02


def xg(addr, data):
    return bytes([0xF0, 0x43, 0x10, 0x4C] + list(addr) + list(data) + [0xF7])


def notes(ch, keys, t0, step, length, vel=100):
    ev = []
    for i, k in enumerate(keys):
        ks = k if isinstance(k, (list, tuple)) else [k]
        ev += [(t0 + i * step, bytes([0x90 | ch, x, vel])) for x in ks]
        ev += [(t0 + i * step + length, bytes([0x80 | ch, x, 0])) for x in ks]
    return ev


def bulk_test():
    chord = [[60, 64, 67]] * 3
    ev = [(0.0, XG_ON), (1.0, xg([0x08, 0x00, 0x00], BULK))] + notes(0, chord, 1.5, 0.9, 0.7)
    ev += [(5.0, xg([0x08, 0x00, 0x18], [0x30])), (5.1, xg([0x08, 0x00, 0x16], [0x7f])), (5.2, xg([0x08, 0x00, 0x15], [0x60])), (5.3, xg([0x08, 0x00, 0x13], [0x7f]))]
    ev += notes(0, chord, 5.5, 0.9, 0.7) + [(9.0, GS_RESET)]
    return ev


def drumeq_test():
    ev = [(0.0, XG_ON), (1.0, xg([0x30, 0x24, 0x20], [0x7f]))] + notes(9, [36] * 4, 1.5, 0.5, 0.2, 110)
    ev += [(3.5, xg([0x30, 0x24, 0x00], [0x40]))] + notes(9, [36] * 4, 4.0, 0.5, 0.2, 110) + [(7.0, GS_RESET)]
    return ev


def partmode_test():
    ev = [(0.0, XG_ON), (1.0, xg([0x08, 0x09, 0x07], [0x02])), (1.5, xg([0x30, 0x24, 0x00], [0x7f]))] + notes(9, [36] * 4, 2.0, 0.5, 0.2, 110)
    ev += [(4.0, xg([0x30, 0x24, 0x00], [0x40])), (4.1, xg([0x31, 0x24, 0x00], [0x7f]))] + notes(9, [36] * 4, 4.5, 0.5, 0.2, 110)
    ev += [(7.5, GS_RESET)]
    return ev


def bank_test():
    arp = [60, 64, 67, 72]
    ev = [(0.0, XG_ON), (1.0, xg([0x08, 0x00, 0x01], [0x7f]))] + notes(0, arp, 1.5, 0.4, 0.3)
    ev += [(4.0, xg([0x08, 0x01, 0x03], [0x00]))] + notes(1, arp, 4.5, 0.4, 0.3) + [(7.0, GS_RESET)]
    return ev


def wrap_test():
    ev = [(0.0, XG_ON)] + [(1.0 + i * WRAP_STEP, xg([0x08, 0x00, 0x00], BULK_PLAIN)) for i in range(WRAP_N)]
    t = 1.0 + WRAP_N * WRAP_STEP + 2.0
    ev += notes(0, [60, 64, 67, 72, 76], t, 1.0, 0.5) + [(t + 6.0, GS_RESET)]
    return ev


FILES = {'SC8850_XG_BULK.mid': (bulk_test, 'SC8850 XG BULK'), 'SC8850_XG_DRUMEQ.mid': (drumeq_test, 'SC8850 XG DRUMEQ'),
         'SC8850_XG_PARTMODE.mid': (partmode_test, 'SC8850 XG PARTMODE'), 'SC8850_XG_BANK.mid': (bank_test, 'SC8850 XG BANK'),
         'SC8850_XG_WRAP.mid': (wrap_test, 'SC8850 XG WRAP')}


def main():
    out = sys.argv[1]
    os.makedirs(out, exist_ok=True)
    for fn, (f, name) in FILES.items():
        data = smf(f(), name)
        open(os.path.join(out, fn), 'wb').write(data)
        print(fn, len(data), 'bytes')


if __name__ == '__main__':
    main()
