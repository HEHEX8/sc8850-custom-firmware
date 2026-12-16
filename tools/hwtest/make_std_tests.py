#!/usr/bin/env python3
"""GS / GM1 / GM2 / XG の規格ごとのテスト曲 (SMF、各 10〜12 秒) と、その区間の説明 (README.md) を作る (2026-10-25)。

録り比べ (03-SC-R5、SC-88Pro、SC-8850、MU など) で、音源がどの規格のどの機能に応えるかを「聴くだけ」で見分けるためのもの。
- ポート A (1〜16 ch) だけ。頭はその規格のリセット、0.5 秒待ってから設定、1.0 秒から演奏。
- 4 本とも同じ短いフレーズ (ド・ミ・ソ・ド、0.22 秒ずつ) とドラムの型 (キック・ハット・スネア・ハット) を使い回す。
- 区間の頭にマーカー (FF 06)。区間ごとに「応える音源」「無視する音源」の聞こえ方を README.md に書く (説明はこのファイルの SONGS が元)。
- 各曲にはその規格で決まっているメッセージだけを入れる。GM1 の曲はバンク・セレクトを送らない (GM1 にない)。
- XG の曲はヤマハ純正の仕様 (MU2000 取扱説明書 2 のデータ・リスト) で組む: ヴァリエーションは INSERTION 接続でパートに挿し、
  ドラムの変更は NRPN ではなくドラム・セットアップ (30 rr)、文字はメッセージ・ウィンドウ (06 00 00)。
- 番地の出どころ: local/definitions/sc8850_address_map.txt (GS)、xg_address_map.txt (MU2000 から起こした XG)、
  sc8850_efx.json (GS の EFX の種類: Distortion = 01 11)。

    local/venv/bin/python tools/hwtest/make_std_tests.py [出力フォルダー]      (既定 local/hwtest/std_tests)
"""
import os
import struct
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
TPS = 960                                   # 1 秒 = 960 tick (120 BPM、分解能 480)

PHRASE = [0, 4, 7, 12]                      # ド・ミ・ソ・ド
DRUMS = [36, 42, 38, 42]                    # キック・ハット・スネア・ハット (メロディーのパートなら C2 F#2 D2 F#2 の音程になる)
STEP, GATE = 0.22, 0.20

# 音色 (GM の番号、0 起点)
NYLON, CLEAN_GT, SAW = 24, 27, 81


class Song:
    def __init__(self, name, title):
        self.name, self.title = name, title
        self.ev = []                        # (秒, 順番, バイト列)
        self.sections = []                  # (秒, マーカー, 機能, 応える音源, 無視する音源)

    def add(self, t, msg):
        self.ev.append((t, len(self.ev), bytes(msg)))

    def section(self, t, marker, what, on, off):
        self.add(t, b'\xff\x06' + bytes([len(marker)]) + marker.encode('ascii'))
        self.sections.append((t, marker, what, on, off))

    # --- チャンネル・メッセージ ---
    def cc(self, t, ch, n, v):
        self.add(t, [0xB0 | ch, n, v])

    def pc(self, t, ch, p, msb=None, lsb=None):
        if msb is not None:
            self.cc(t, ch, 0, msb)
        if lsb is not None:
            self.cc(t, ch, 32, lsb)
        self.add(t + 0.005, [0xC0 | ch, p])

    def note(self, t, ch, key, dur, vel=100):
        self.add(t, [0x90 | ch, key, vel])
        self.add(t + dur, [0x80 | ch, key, 0])

    def bend(self, t, ch, v):              # v: -8192〜8191
        v += 8192
        self.add(t, [0xE0 | ch, v & 0x7F, v >> 7])

    def rpn(self, t, ch, msb, lsb, d_msb, d_lsb=None):
        self.cc(t, ch, 101, msb)
        self.cc(t, ch, 100, lsb)
        self.cc(t, ch, 6, d_msb)
        if d_lsb is not None:
            self.cc(t, ch, 38, d_lsb)
        self.cc(t, ch, 101, 127)            # RPN を閉じる
        self.cc(t, ch, 100, 127)

    def nrpn(self, t, ch, msb, lsb, val):
        self.cc(t, ch, 99, msb)
        self.cc(t, ch, 98, lsb)
        self.cc(t, ch, 6, val)

    # --- 型 ---
    def phrase(self, t, ch, base=60, vel=100):
        for i, k in enumerate(PHRASE):
            self.note(t + i * STEP, ch, base + k, GATE, vel)

    def drums(self, t, ch, vel=100):
        for i, k in enumerate(DRUMS):
            self.note(t + i * STEP, ch, k, GATE, vel)

    def sweep(self, t0, t1, v0, v1, n, fn):
        """t0〜t1 に n+1 回、v0 → v1 の値で fn(t, v) を呼ぶ"""
        for i in range(n + 1):
            fn(t0 + (t1 - t0) * i / n, round(v0 + (v1 - v0) * i / n))

    def smf(self):
        trk = b'\x00\xff\x03' + vlq(len(self.title)) + self.title.encode('ascii')
        trk += b'\x00\xff\x51\x03' + (500000).to_bytes(3, 'big')
        last = 0
        for t, _, m in sorted(self.ev):
            tick = int(round(t * TPS))
            trk += vlq(tick - last)
            last = tick
            if m[0] == 0xF0:
                trk += b'\xf0' + vlq(len(m) - 1) + m[1:]
            else:
                trk += m
        trk += b'\x00\xff\x2f\x00'
        return b'MThd' + struct.pack('>IHHH', 6, 0, 1, TPS // 2) + b'MTrk' + struct.pack('>I', len(trk)) + trk


def vlq(v):
    out = [v & 0x7F]
    v >>= 7
    while v:
        out.insert(0, 0x80 | (v & 0x7F))
        v >>= 7
    return bytes(out)


def gs_dt1(addr, data, model=0x42):
    a = list(addr) + list(data)
    return [0xF0, 0x41, 0x10, model, 0x12] + a + [(128 - sum(a) % 128) % 128, 0xF7]


def gs_part(ch):
    """GS のパートの番地の中位バイトの下位: 1〜9 → 1〜9、10 → 0、11〜16 → A〜F"""
    return 0 if ch == 9 else (ch + 1 if ch < 9 else ch)


def xg(addr, data):
    return [0xF0, 0x43, 0x10, 0x4C] + list(addr) + list(data) + [0xF7]


GM_ON = [0xF0, 0x7E, 0x7F, 0x09, 0x01, 0xF7]
GM2_ON = [0xF0, 0x7E, 0x7F, 0x09, 0x03, 0xF7]
GS_RESET = gs_dt1([0x40, 0x00, 0x7F], [0x00])
XG_ON = xg([0x00, 0x00, 0x7E], [0x00])


def baseline(s):
    s.section(1.0, 'S1 baseline', '基準: ch1 ピアノのフレーズと ch10 のドラム',
              'どの音源でも同じ (ピアノのド・ミ・ソ・ド + キック・ハット・スネア・ハット)。以後の区間の聞き比べの基準',
              '—')
    s.phrase(1.0, 0)
    s.drums(1.0, 9)


# ---------------------------------------------------------------- GM1
def song_gm1():
    s = Song('gm1', 'GM1 feature test')
    s.add(0.0, GM_ON)
    s.pc(0.6, 0, 0)
    baseline(s)

    s.rpn(2.1, 0, 0, 0, 12, 0)                                   # RPN 0: ベンド幅 12 半音
    s.section(2.2, 'S2 RPN0 bend 12', 'RPN 0 (ピッチ・ベンドの幅) = 12 半音、C4 を伸ばして最大までベンド',
              'C4 が 1 オクターブ上の C5 まで滑らかに上がる (GM1 の必須機能、全音源が応えるはず)',
              '幅が既定の 2 半音のまま: D4 までしか上がらない')
    s.note(2.2, 0, 60, 1.15)
    s.sweep(2.4, 3.0, 0, 8191, 12, lambda t, v: s.bend(t, 0, v))
    s.bend(3.42, 0, 0)

    s.rpn(3.45, 0, 0, 2, 0x47)                                   # RPN 2: コース・チューン +7 半音
    s.section(3.5, 'S3 RPN2 coarse +7', 'RPN 2 (コース・チューン) = +7 半音でフレーズ',
              'フレーズが 5 度上 (ソ・シ・レ・ソ) で鳴る', '基準と同じ高さ (ド・ミ・ソ・ド)')
    s.phrase(3.5, 0)
    s.rpn(4.5, 0, 0, 2, 0x40)

    s.section(4.6, 'S4 CC64 CC10', 'ホールド (CC64) を踏んだままフレーズ、パン (CC10) を左端 → 右端',
              '4 音が重なって伸び、左から右へ動く', '音が切れる / 中央のまま (この区間はどの GM 音源でも応えるはず)')
    s.cc(4.6, 0, 64, 127)
    s.phrase(4.6, 0)
    s.sweep(4.6, 5.6, 0, 127, 20, lambda t, v: s.cc(t, 0, 10, v))
    s.cc(5.6, 0, 64, 0)
    s.cc(5.75, 0, 10, 64)

    s.section(5.8, 'S5 CC1 CC11', 'C4 を伸ばしてモジュレーション (CC1) = 127、後半でエクスプレッション (CC11) を 127 → 0',
              'ビブラートがかかり、後半で消えていく', 'ビブラートなし / 音量が下がらない')
    s.note(5.8, 0, 60, 1.2)
    s.cc(5.9, 0, 1, 127)
    s.sweep(6.4, 6.95, 127, 0, 11, lambda t, v: s.cc(t, 0, 11, v))
    s.cc(7.02, 0, 1, 0)
    s.cc(7.02, 0, 11, 127)

    s.pc(7.04, 0, NYLON)
    s.section(7.1, 'S6 program change', 'プログラム・チェンジ: Nylon Gt (プログラム 25) でフレーズ。ほかの 3 曲のギターの区間の比べる元',
              'ナイロン・ギター', 'ピアノのまま')
    s.phrase(7.1, 0)
    s.section(8.1, 'S7 CC7 volume', 'ボリューム (CC7) をフレーズの間に 100 → 0',
              'フレーズが小さくなって消える', '音量が変わらない')
    s.phrase(8.1, 0)
    s.sweep(8.1, 8.9, 100, 0, 16, lambda t, v: s.cc(t, 0, 7, v))
    s.cc(9.2, 0, 7, 100)
    s.add(9.3, [0xB0, 121, 0])
    return s


# ---------------------------------------------------------------- GM2
def gm2_global_reverb(pp, vv):
    return [0xF0, 0x7F, 0x7F, 0x04, 0x05, 0x01, 0x01, 0x01, 0x01, 0x01, pp, vv, 0xF7]


def song_gm2():
    s = Song('gm2', 'GM2 feature test')
    s.add(0.0, GM2_ON)
    s.pc(0.6, 0, 0, msb=121, lsb=0)
    baseline(s)

    s.pc(2.14, 0, NYLON, msb=121, lsb=0)
    s.section(2.2, 'S2 nylon 121/0', '比べる元: GM2 のバンク 121/0 の Nylon Gt (プログラム 25)', 'ナイロン・ギター', '—')
    s.phrase(2.2, 0)
    s.pc(3.14, 0, NYLON, msb=121, lsb=1)
    s.section(3.2, 'S3 ukulele 121/1', 'GM2 のバリエーション: バンク 121/1 + プログラム 25',
              'ウクレレ (S2 より高く細い)', 'S2 と同じナイロン・ギター (MSB 121 を知らない音源は元の音色に戻す)')
    s.phrase(3.2, 0)

    s.pc(4.12, 10, 0, msb=120, lsb=0)
    s.section(4.2, 'S4 ch11 drum MSB120', 'GM2 のドラム: ch11 にバンク MSB 120 + プログラム 1、ドラムの型を ch11 で',
              'ch11 がドラムになる (キック・ハット・スネア・ハット)', 'ピアノの低い音程 C2・F#2・D2・F#2 が鳴る')
    s.drums(4.2, 10)

    s.add(5.12, gm2_global_reverb(0, 0))                          # Small Room、時間 0
    s.cc(5.12, 0, 91, 127)
    s.pc(5.14, 0, 0, msb=121, lsb=0)
    s.section(5.2, 'S5 reverb small room', 'GM2 のグローバル・パラメーター・コントロール: リバーブ = Small Room、時間 0、ピアノの和音を短く 1 発 (送り 127)',
              '短く小さな部屋の響き (すぐ消える)', 'S6 と同じ響き (どちらも既定のリバーブ)')
    for k in (60, 64, 67):
        s.note(5.25, 0, k, 0.15)
    s.add(6.12, gm2_global_reverb(0, 4))                          # Large Hall
    s.add(6.14, gm2_global_reverb(1, 127))                        # 時間 127 (約 8.8 秒)
    s.section(6.2, 'S6 reverb large hall', '同じく: リバーブ = Large Hall、時間 127、同じ和音を 1 発',
              '長く大きなホールの響き (区間の終わりまで残る)', 'S5 と同じ響き')
    for k in (60, 64, 67):
        s.note(6.25, 0, k, 0.15)
    s.cc(7.3, 0, 91, 40)
    s.add(7.32, gm2_global_reverb(1, 64))

    s.pc(7.34, 0, SAW, msb=121, lsb=0)
    s.cc(7.36, 0, 71, 127)                                       # レゾナンス最大
    s.cc(7.36, 0, 74, 0)
    s.section(7.4, 'S7 CC71 CC74', 'サウンド・コントローラー: Saw Wave の C3 を伸ばし、CC71 (レゾナンス) = 127、CC74 (明るさ) を 0 → 127',
              'こもった音からピュンと鳴くフィルターの開き (ワウのような掃き上げ)。XG 音源も CC71 / 74 に応える',
              '明るさが変わらない平らなノコギリ波 (SC-88Pro などの GS 音源)')
    s.note(7.4, 0, 48, 1.2)
    s.sweep(7.6, 8.5, 0, 127, 18, lambda t, v: s.cc(t, 0, 74, v))
    s.cc(8.62, 0, 71, 64)
    s.cc(8.62, 0, 74, 64)

    s.add(8.62, [0xF0, 0x7F, 0x7F, 0x09, 0x01, 0x00, 0x00, 0x4C, 0xF7])   # ch1 のチャンネル・プレッシャー → 音程 +12
    s.section(8.7, 'S8 CAf pitch +12', 'コントローラーの行き先 (チャンネル・プレッシャー → 音程 +12 半音): C4 を伸ばし、途中でプレッシャー 127',
              '途中で 1 オクターブ上に跳ぶ', '高さが変わらない')
    s.note(8.7, 0, 60, 1.0)
    s.add(9.2, [0xD0, 127])
    s.add(9.72, [0xD0, 0])

    s.rpn(9.74, 0, 0, 5, 4, 0)                                   # RPN 5: モジュレーションの深さの幅 4 半音
    s.section(9.8, 'S9 RPN5 mod range', 'RPN 5 (モジュレーションの深さの幅) = 4 半音、C4 を伸ばして CC1 = 127',
              '上下に大きく (±4 半音近く) うねるビブラート', 'GM1 の S5 と同じくらいの小さなビブラート')
    s.note(9.8, 0, 60, 1.1)
    s.cc(9.9, 0, 1, 127)
    s.cc(10.92, 0, 1, 0)

    for key, nn, vv in ((36, 0x07, 0), (38, 0x0A, 0), (42, 0x0A, 127)):      # キック音量 0、スネア左端、ハット右端
        s.add(10.92, [0xF0, 0x7F, 0x7F, 0x0A, 0x01, 0x09, key, nn, vv, 0xF7])
    s.section(11.0, 'S10 key-based', 'キー・ベースト・インストゥルメント・コントロール (ch10): キックの音量 0、スネアを左端、ハットを右端',
              'キックが消え、スネアは左、ハットは右から', 'S1 と同じ (キックあり、定位も既定)')
    s.drums(11.0, 9)
    s.add(12.2, [0xB0, 121, 0])
    return s


# ---------------------------------------------------------------- GS
def song_gs():
    s = Song('gs', 'GS feature test')
    s.add(0.0, GS_RESET)
    s.pc(0.65, 0, 0, msb=0)
    baseline(s)

    s.pc(2.14, 0, NYLON, msb=0)
    s.section(2.2, 'S2 nylon 0', '比べる元: バンク 0 の Nylon Gt (プログラム 25)', 'ナイロン・ギター', '—')
    s.phrase(2.2, 0)
    s.pc(3.14, 0, NYLON, msb=8)
    s.section(3.2, 'S3 ukulele bank8', 'GS のバリエーション: バンク MSB 8 + プログラム 25',
              'ウクレレ', 'S2 と同じナイロン・ギター (GM 音源、XG 音源は MSB 8 を知らない)')
    s.phrase(3.2, 0)

    s.add(4.05, gs_dt1([0x40, 0x10 | gs_part(10), 0x15], [0x01]))   # パート 11 (40 1A 15) を Use for Rhythm Part = MAP1
    s.section(4.2, 'S4 ch11 rhythm part', 'GS の Use for Rhythm Part: パート 11 (40 1A 15) = 1、ドラムの型を ch11 で',
              'ch11 がドラムになる (キック・ハット・スネア・ハット)', 'ピアノの低い音程 C2・F#2・D2・F#2 が鳴る')
    s.drums(4.2, 10)

    s.pc(5.1, 0, SAW, msb=0)
    s.nrpn(5.14, 0, 0x01, 0x21, 0x72)                            # TVF レゾナンス最大
    s.nrpn(5.16, 0, 0x01, 0x20, 0x0E)                            # TVF カットオフ最小から
    s.section(5.2, 'S5 NRPN TVF', 'GS の NRPN: Saw Wave の C3 を伸ばし、TVF レゾナンス (01 21) = 最大、カットオフ (01 20) を最小 → 最大',
              'こもった音からピュンと鳴くフィルターの開き。XG 音源も同じ NRPN に応える', '明るさが変わらない平らなノコギリ波')
    s.note(5.2, 0, 48, 1.3)
    s.sweep(5.4, 6.4, 0x0E, 0x72, 20, lambda t, v: s.cc(t, 0, 6, v))
    s.nrpn(6.52, 0, 0x01, 0x20, 0x40)
    s.nrpn(6.52, 0, 0x01, 0x21, 0x40)

    s.pc(6.53, 0, 0, msb=0)
    s.nrpn(6.54, 0, 0x01, 0x08, 0x72)                            # ビブラートの速さ
    s.nrpn(6.54, 0, 0x01, 0x09, 0x72)                            # ビブラートの深さ
    s.nrpn(6.54, 0, 0x01, 0x0A, 0x0E)                            # ビブラートの遅れ (すぐかかる)
    s.section(6.6, 'S6 NRPN vibrato', 'GS の NRPN: ピアノの C4 を伸ばし、ビブラートの速さ (01 08)・深さ (01 09) = 最大、遅れ (01 0A) = 最小',
              '速く深いビブラートがすぐかかる (CC1 は送っていない)。XG 音源も応える', 'ビブラートなしのピアノ')
    s.note(6.6, 0, 60, 1.1)
    for lsb in (0x08, 0x09, 0x0A):
        s.nrpn(7.72, 0, 0x01, lsb, 0x40)

    s.nrpn(7.7, 9, 0x18, 38, 0x58)                               # スネアの音程 +24 半音
    s.nrpn(7.71, 9, 0x1A, 36, 0x00)                              # キックの音量 0
    s.section(7.75, 'S7 NRPN drum', 'GS のドラムの NRPN (ch10): スネアの音程 (18 26) = +24 半音、キックの音量 (1A 24) = 0',
              'キックが消え、スネアが 2 オクターブ上のポコッとした音になる。XG 音源もこの NRPN に応える',
              'S1 と同じ (キックあり、普通のスネア)')
    s.drums(7.75, 9)

    s.pc(8.55, 0, CLEAN_GT, msb=0)
    s.add(8.58, gs_dt1([0x40, 0x03, 0x00], [0x01, 0x11]))         # EFX の種類 = Distortion (01 11)
    s.add(8.62, gs_dt1([0x40, 0x03, 0x03], [0x7F]))               # Drive 127
    s.add(8.64, gs_dt1([0x40, 0x03, 0x16], [0x60]))               # Output Level 96
    s.section(8.75, 'S8 EFX off', '比べる元: Clean Gt のフレーズ (EFX は Distortion に設定済み、パート 1 にはまだ挿していない)',
              'クリーン・ギター', '—')
    s.phrase(8.75, 0)
    s.add(9.66, gs_dt1([0x40, 0x40 | gs_part(0), 0x22], [0x01]))  # パート 1 を EFX へ (40 41 22)
    s.section(9.75, 'S9 EFX distortion', 'GS のインサーション・エフェクト: パート 1 を EFX (Distortion、Drive 127) へ (40 41 22 = 1)',
              '同じフレーズがひずんだギターになる (SC-88Pro 以降)', 'S8 と同じクリーン・ギター (SC-55、SC-88 (無印)、GM / XG 音源)')
    s.phrase(9.75, 0)

    # 機種の見分け: SC-8850 / SC-8820 のマップにだけある音色 (SC-88Pro のマップにない番地)。ch2 で、同じ PC の MSB 0 を鳴らしてから切り替える。
    # SC-88Pro は無い番地で「No INSTRUMENT」になり、MSB 0 の音色のまま (または MSB 0 に戻る) なので、前半と後半が同じ音になる。
    t = 10.9
    for n, (prog, msb, name, cap) in enumerate(MODEL_TONES):
        s.pc(t - 0.06, 1, prog - 1, msb=0)
        s.section(t, f'S{10 + n} {name}', f'SC-8850 / SC-8820 のマップだけの音色: 前半は PC {prog} の MSB 0 ({cap})、後半は MSB {msb} ({name}) を C4 で',
                  f'後半が {name} に変わる (SC-8850、SC-8820)', f'後半も {cap} のまま (SC-88Pro、SC-88、SC-55。SC-88Pro は画面に No INSTRUMENT)')
        s.note(t, 1, 60, 0.4)
        s.pc(t + 0.45, 1, prog - 1, msb=msb)
        s.note(t + 0.5, 1, 60, 0.4)
        t += 1.1
    s.add(t, [0xB0, 121, 0])
    s.add(t, [0xB1, 121, 0])
    return s


# SC-8850 / SC-8820 のマップにだけある音色 (PC は 1 起点、MSB、名前、同じ PC の MSB 0)。local/definitions/sc8850_maps_all.json の LSB 4 にあって LSB 3 にない番地
MODEL_TONES = [(126, 21, 'Key Typing', 'Helicopter'),
               (127, 23, 'Voice ComeOn', 'Applause'),
               (117, 27, 'Dholak 1', 'Taiko')]


# ---------------------------------------------------------------- XG (ヤマハ純正の仕様)
def song_xg():
    s = Song('xg', 'XG feature test')
    s.add(0.0, XG_ON)
    s.add(0.6, xg([0x06, 0x00, 0x00], list(b'XG FEATURE TEST')))   # メッセージ・ウィンドウ (3 秒表示)
    s.pc(0.65, 0, 0, msb=0, lsb=0)
    baseline(s)

    s.pc(2.14, 0, NYLON, msb=0, lsb=0)
    s.section(2.2, 'S2 nylon 0/0', '比べる元: XG の 0/0 の NylonGtr (プログラム 25)', 'ナイロン・ギター', '—')
    s.phrase(2.2, 0)
    s.pc(3.14, 0, NYLON, msb=0, lsb=96)
    s.section(3.2, 'S3 ukulele 0/96', 'XG のバリエーション: バンク MSB 0 / LSB 96 + プログラム 25 (MU2000 の XG Voice List で Ukulele)',
              'ウクレレ', 'S2 と同じナイロン・ギター (LSB 96 を知らない音源。GS 音源は LSB を音色マップの選択として扱う)')
    s.phrase(3.2, 0)

    s.pc(4.12, 10, 0, msb=127, lsb=0)
    s.section(4.2, 'S4 ch11 drum MSB127', 'XG のドラム・ボイス: ch11 にバンク MSB 127 + プログラム 1、ドラムの型を ch11 で',
              'ch11 がドラムになる (キック・ハット・スネア・ハット)',
              'ピアノの低い音程 C2・F#2・D2・F#2 (GS 音源の MSB 127 は MT-32 系の音色のまま音程で鳴る)')
    s.drums(4.2, 10)

    s.pc(5.1, 0, SAW, msb=0, lsb=0)
    s.add(5.14, xg([0x08, 0x00, 0x19], [0x70]))                  # パート 1 のフィルターのレゾナンス
    s.add(5.16, xg([0x08, 0x00, 0x18], [0x10]))                  # カットオフを低く
    s.section(5.2, 'S5 multi part filter', 'XG のマルチパート・パラメーター: SawLd の C3 を伸ばし、レゾナンス (08 00 19) を上げ、カットオフ (08 00 18) を低 → 高',
              'こもった音からピュンと鳴くフィルターの開き', '明るさが変わらない平らなノコギリ波 (XG の SysEx を受けない音源)')
    s.note(5.2, 0, 48, 1.3)
    s.sweep(5.4, 6.4, 0x10, 0x7F, 14, lambda t, v: s.add(t, xg([0x08, 0x00, 0x18], [v])))
    s.add(6.52, xg([0x08, 0x00, 0x18], [0x40]))
    s.add(6.54, xg([0x08, 0x00, 0x19], [0x40]))

    s.add(6.4, xg([0x08, 0x09, 0x07], [0x02]))                   # パート 10 = DRUMS1 (XG On の既定と同じ。念のため)
    s.add(6.45, xg([0x30, 38, 0x00], [0x58]))                    # ドラム・セットアップ 1: スネアの音程 +24 半音
    s.add(6.47, xg([0x30, 36, 0x02], [0x00]))                    # キックの音量 0
    s.section(6.6, 'S6 drum setup', 'XG のドラム・セットアップ 1 (ch10): スネアの PITCH COARSE (30 26 00) = +24、キックの LEVEL (30 24 02) = 0',
              'キックが消え、スネアが 2 オクターブ上のポコッとした音になる', 'S1 と同じ (キックあり、普通のスネア)')
    s.drums(6.6, 9)

    s.pc(7.3, 0, CLEAN_GT, msb=0, lsb=0)
    s.add(7.35, xg([0x02, 0x01, 0x40], [0x49, 0x00]))           # ヴァリエーション = DISTORTION (49 00)。種類の既定値が入る
    s.add(7.42, xg([0x02, 0x01, 0x42], [0x00, 0x7F]))           # パラメーター 1 Drive = 127
    s.add(7.44, xg([0x02, 0x01, 0x54], [0x00, 0x7F]))           # パラメーター 10 Dry/Wet = D<W63 (ひずみだけ)
    s.add(7.46, xg([0x02, 0x01, 0x5A], [0x00]))                 # 接続 = INSERTION (既定)
    s.add(7.48, xg([0x02, 0x01, 0x5B], [0x7F]))                 # パート = OFF (既定)
    s.section(7.6, 'S7 variation off', '比べる元: CleanGtr のフレーズ (ヴァリエーションは DISTORTION・INSERTION 接続、まだどのパートにも挿していない)',
              'クリーン・ギター', '—')
    s.phrase(7.6, 0)
    s.add(8.5, xg([0x02, 0x01, 0x5B], [0x00]))                  # パート 1 に挿す
    s.section(8.6, 'S8 variation distortion', 'XG のヴァリエーション・エフェクトをインサーションとしてパート 1 に (02 01 5B = 00)',
              '同じフレーズがひずんだギターになる', 'S7 と同じクリーン・ギター (XG の SysEx を受けない音源)')
    s.phrase(8.6, 0)
    s.add(9.8, [0xB0, 121, 0])
    return s


SONGS = [('gm1', 'GM1', 'GM System On (F0 7E 7F 09 01 F7)', song_gm1),
         ('gm2', 'GM2', 'GM2 System On (F0 7E 7F 09 03 F7)', song_gm2),
         ('gs', 'GS', 'GS リセット (F0 41 10 42 12 40 00 7F 00 41 F7)', song_gs),
         ('xg', 'XG', 'XG System On (F0 43 10 4C 00 00 7E 00 F7)', song_xg)]

NOTES = """## 共通
- ポート A (1〜16 ch) だけ。0 秒にリセット、0.5〜0.65 秒に設定、1.0 秒から演奏。各区間の頭にマーカー (FF 06、英字の短い名前)。
- フレーズ: ド・ミ・ソ・ド (C4 E4 G4 C5、0.22 秒ずつ)。ドラムの型: キック・ハット・スネア・ハット (鍵 36 42 38 42)。
  ドラムにならないパートでこの型を鳴らすと、C2・F#2・D2・F#2 の音程になる。
- 「応える」「無視する」は規格どおりの予想。実際の音源ごとの結果は録音で確かめる。
- 各曲にはその規格で決まっているメッセージだけを入れる (GM1 の曲にバンク・セレクトなし、GS の曲に RPN・モデル 45 の画面の文字なし、など)。
- XG の曲のメッセージ・ウィンドウ (06 00 00) は音に出ないので区間にしていない (画面で見る)。
- GS の曲の S10〜S12 (機種の見分け) はバンク・セレクト LSB を送らない: LSB 0 = 本体で選んでいるマップ。SC-8850 / SC-8820 は電源を入れたときの SC-8850 (SC-8820) マップのまま録る。
"""


def readme(songs):
    out = ['# 規格ごとのテスト曲 (GS / GM1 / GM2 / XG)', '',
           '`tools/hwtest/make_std_tests.py` が作る。録音を聴く・比べるだけで、音源がどの規格のどの機能に応えるかを見分けるためのもの。', '',
           NOTES]
    for (name, label, reset, _), s in zip(SONGS, songs):
        end = max(t for t, _, _ in s.ev)
        out += [f'## {label} — std_{name}.mid (約 {end:.1f} 秒、頭は {reset})', '',
                '| 秒 | マーカー | 機能 | 応える音源 | 無視する音源 |', '|---|---|---|---|---|']
        out += [f'| {t:.2f} | {m} | {w} | {on} | {off} |' for t, m, w, on, off in s.sections]
        out.append('')
    return '\n'.join(out)


def main():
    outdir = sys.argv[1] if len(sys.argv) > 1 else os.path.join(ROOT, 'local', 'hwtest', 'std_tests')
    os.makedirs(outdir, exist_ok=True)
    songs = [fn() for _, _, _, fn in SONGS]
    for (name, _, _, _), s in zip(SONGS, songs):
        with open(os.path.join(outdir, f'std_{name}.mid'), 'wb') as f:
            f.write(s.smf())
    with open(os.path.join(outdir, 'README.md'), 'w') as f:
        f.write(readme(songs))
    print('成功')


if __name__ == '__main__':
    main()
