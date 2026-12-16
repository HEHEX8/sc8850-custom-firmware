#!/usr/bin/env python3
"""SC-8850 のファームのエンベロープ (内蔵 ROM R01783490 の命令を写したもの)。

1 段 = 構造体 (内蔵 ROM 0xdea2 の処理):
  +0 段の番号、+1 速さの補正 (0 でなければ 0x946c の倍率)、+2 XP のランプの速さ、+4 形 (0x4000 = 直線、0 = 表の曲線)、
  +6 速さ、+8 始めの値、+10 目的値、+12 出力、+14 進み具合 (0〜0xffff)、+16 持ち越しの刻み
  刻みごと: 進み具合 += (経過した刻み + 持ち越し) × 速さ。0x10000 以上なら 持ち越し = (超えた分) / 速さ、出力 = 目的値で段を終える。
  直線 (0xdf96): 出力 = 始め ± |目的 − 始め| × 進み具合 >> 16
  曲線 (0xdfce): E = 0x58a8 の表を ~進み具合 の上位バイトで引き、下位バイトで補間。出力 = 目的 ± |始め − 目的| × E >> 16
時間 (0xae5c): t = (バイト & 0x7f) + 補正 を 0..127 に収め、ms = TIME[t] (0x4a90)。8 ms 以下は 0。
  ms = ms × 倍率1 >> 8 (0xffff で頭打ち)、さらに × 倍率2 >> 8。速さ (0xac84〜): ms <= 10 なら 0xffff、ほかは 0xa0000 // ms。
レベル (0xaee8): 減衰 a → 振幅 = 0x51a8[a >> 8] × 0x53a8[a & 0xff] >> 16。レベル x → 減衰は 0x50a8[x]。
"""
import os
import struct
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..'))
try:
    import toolpath  # noqa: E402,F401  (リポジトリの構成)
except ImportError:
    pass                # 比較基盤の平らな道具の木
import paths  # noqa: E402

_IROM = None


def irom():
    global _IROM
    if _IROM is None:
        _IROM = open(os.path.join(paths.ROMS, 'sc8850_boot.bin'), 'rb').read()
    return _IROM


def u16s(addr, n):
    return struct.unpack(f'>{n}H', irom()[addr:addr + 2 * n])


def TIME():
    return u16s(0x4a90, 128)


def CURVE():
    return u16s(0x58a8, 256)


def LEVEL_ATT():
    return u16s(0x50a8, 128)


def att_to_amp(a):
    """0xaee8: 減衰 (u16) → 振幅 (u16)。"""
    a &= 0xffff
    c = u16s(0x51a8 + 2 * (a >> 8), 1)[0]
    f = u16s(0x53a8 + 2 * (a & 0xff), 1)[0]
    return (c * f) >> 16


def time_ms(byte, offset=0, f1=0x100, f2=0x100):
    """0xae5c: 時間のバイト → ms (倍率 0x100 = 1 倍)。"""
    t = (byte & 0x7f) + offset
    if t < 0:
        return 0
    t = min(t, 127)
    ms = TIME()[t]
    if ms <= 8:
        return 0
    ms = min((ms * f1) >> 8, 0xffff)
    ms = min((ms * f2) >> 8, 0xffff)
    return ms


def rate_of(ms):
    return 0xffff if ms <= 10 else 0xa0000 // ms


class Segment:
    """内蔵 ROM 0xdea2 の 1 段。"""

    def __init__(self, start, target, ms, linear):
        self.start, self.target = start & 0xffff, target & 0xffff
        self.rate = rate_of(ms)
        self.linear = linear
        self.progress = 0
        self.carry = 0
        self.out = self.start
        self.done = False

    def tick(self, elapsed=1):
        p = self.progress + (elapsed + self.carry) * self.rate
        self.carry = 0
        if p >= 0x10000:
            p -= 0xffff
            self.carry = p // self.rate if self.rate else 0
            self.progress = 0xffff
            self.out = self.target
            self.done = True
            return self.out
        self.progress = p
        if p == 0xffff:                 # 0xdf58: ちょうど 0xffff でも目的値で終わる
            self.out = self.target
            self.done = True
            return self.out
        s, t = self.start, self.target
        if self.linear:
            d = t - s
            self.out = s + ((d * p) >> 16) if d >= 0 else s - (((-d) * p) >> 16)
        else:
            w = (~p) & 0xffff
            i, fr = w >> 8, w & 0xff
            C = CURVE()
            e0 = C[i]
            e1 = u16s(0x58a8 + 2 * (i + 1), 1)[0]      # i = 255 では表の次の語を読む (ファームのまま)
            e = (e0 + (((e1 - e0) * fr) >> 8)) & 0xffff
            d = t - s
            if d >= 0:
                self.out = s + ((d * ((~e) & 0xffff)) >> 16)
            else:
                self.out = t + (((-d) * e) >> 16)
        self.out &= 0xffff
        return self.out


_DROM = None


def drom():
    global _DROM
    if _DROM is None:
        _DROM = open(os.path.join(paths.ROMS, 'sc8850_data.bin'), 'rb').read()
    return _DROM


def s8(x):
    return x - 256 if x >= 128 else x


def s16(x):
    x &= 0xffff
    return x - 0x10000 if x >= 0x8000 else x


def T4B90(i):
    return irom()[0x4b90 + i]


def F4DA6(i):
    return u16s(0x4da6 + 2 * s16(i), 1)[0]


def keyfollow_factor(curve_val, depth):
    """0xa6f8: 時間のキーフォローの倍率 (0x100 = 1 倍)。curve_val = 鍵の曲線の値 (符号つきバイト)、depth = パーシャルのバイト。"""
    r4 = (curve_val + 128) & 0xff
    s = depth - 64
    if s == 0:
        return 0x100
    if s < 0:
        r4 = (-r4) & 0xff
        if r4 == 0:
            r4 = 255
        s = -s
    c = r4 - 128
    if c == 0:
        return 0x100
    t = T4B90(s)
    if c >= 0:
        i = ((t * c * 2) >> 8) + 128
    else:
        i = 128 - (((-c) * t * 2) >> 8)
    return F4DA6(i)


def tva_key_curve(curve, key, t5=False):
    """データ ROM 0x128a6e (T1-T4) / 0x128d6e (T5) + 曲線番号 × 128 + 鍵 の符号つきバイト。"""
    base = 0x128d6e if t5 else 0x128a6e
    return s8(drom()[base + curve * 128 + key])


def velocity_factor(v, sens):
    """0xa762: 時間のベロシティ感度の倍率 (0x100 = 1 倍)。v = ボイスのベロシティ、sens = パーシャルのバイト。"""
    x = 64 - v
    y = sens - 64
    if x == 0 or y == 0:
        return 0x100
    t = T4B90(2 * abs(y))
    m = s16(2 * abs(x) * t * 2) >> 8
    i = 128 + m if (x < 0) == (y < 0) else 128 - m
    return F4DA6(i)


def tva_velocity(v, P):
    """内蔵 ROM 0x92fc〜0x93c4: 鍵のベロシティ v → TVA が見るベロシティ (ボイス +0x140)。範囲外 (鳴らない) は None。
    P = パーシャルの 0x6e バイト (+4e 曲線、+4f..52 = a, b, c, d)。a > c の逆向きの範囲はまだ写していない。"""
    a, b, c, d = P[0x4f], P[0x50], P[0x51], P[0x52]
    if a > c:
        raise NotImplementedError('逆向きのベロシティ範囲')
    if v < a or v > c:
        return None
    if c == a:
        u = 127
    else:
        q = ((v - a) << 8) // (c - a)
        u = 127 if q > 255 else q >> 1
    g = drom()[0x1281ee + (P[0x4e] & 15) * 128 + u]
    e = d - b
    m = (((abs(e) * g + 127) * 2) >> 8) & 0xff        # 0x946c のバイト入れ替えで上位バイトを取る
    lv = (b - m if e < 0 else b + m) & 0xff
    return lv if lv else 1


def bias_units(curve_val, depth):
    """0xa904〜0xa992: TVA バイアスの対数の増減 (正 = 大きく)。curve_val = データ ROM 0x1286ee[+54][鍵] (符号つき)、depth = +55。"""
    s = depth - 64
    c = curve_val
    m = (T4B90(abs(s)) * abs(c) * 2) >> 8 if s else 0
    d = irom()[0x4fa6 + m] << 8
    return d if (s < 0) == (c < 0) else -d


def zone_level_for(P, key):
    """ボイス +0x12c: 鍵域ごとのレベル (マルチサンプル +108〜)。鍵域の選び方は sc8850_model.zone_key と +04 のずらし。"""
    import sc8850_model as M
    ms = int.from_bytes(P[2:4], 'big')
    if ms >= 1347:                      # 使われていないパーシャル
        return 127
    zk = min(max(M.zone_key(P, key) - P[0x04] + 64, 0), 127)
    o = 0xb4500 + ms * 0x8c
    keys = list(drom()[o + 12:o + 44])
    i = next((i for i, hi in enumerate(keys) if zk <= hi), 31)
    return drom()[o + 108 + i]


def tva_base(P, hdr, key, vel, extra_level=None, tv=None):
    """0xa878: TVA の基準の対数レベル (RAM 0x01000b58)。extra_level = ボイス +0x143 (既定は見出し +00)。
    ボイス +0x12d / +0x12e (足し引きの補正) は 0 とみなす。"""
    A = LEVEL_ATT()
    lim = 0xffff

    def clamp(b):
        return min(max(b, 1), lim)
    b = (~A[P[0x53]]) & 0xffff
    if b == 0:
        b = 1
    cv = s8(drom()[0x1286ee + P[0x54] * 128 + key])
    b = clamp(b + bias_units(cv, P[0x55]))
    if tv is None:
        tv = tva_velocity(vel, P)
    for x in (tv, zone_level_for(P, key), hdr[0] if extra_level is None else extra_level):
        b = b - A[x]
        if b <= 0:
            b = 1
    return b


# ---------------------------------------------------------------- TVF
def tvf_velocity(v, P):
    """0x928a〜: TVF 用ベロシティ (ボイス +0x141) = 曲線 0x126a6e[+2e & 15][v]。"""
    return drom()[0x126a6e + (P[0x2e] & 15) * 128 + v]


def tvf_keybias(P, key):
    """0xb01c: TVF のキー・バイアス (カットオフの 1/256 単位、正 = 上げる)。表 0x126fee の s16 語 [+32 & 15][鍵]、深さ +33、表 0x55a8。"""
    o = 0x126fee + (P[0x32] & 15) * 256 + key * 2
    v = s16(int.from_bytes(drom()[o:o + 2], 'big'))
    s = P[0x33] - 64
    if s == 0 or v == 0:
        return 0
    t = u16s(0x55a8 + 2 * abs(s), 1)[0]
    m = (t * abs(v)) >> 9
    return m if (s < 0) == (v < 0) else -m


def tvf_depth_factor(P, tvfvel):
    """0xb1b4: TVF エンベロープ深さのベロシティ感度 → (倍率 0..0x7fff, 反転の旗)。"""
    d = P[0x4a] - 64
    if d == 0:
        return 0x7fff, 0
    w = u16s(0x55d2 + 2 * abs(d), 1)[0] * (127 - tvfvel)
    val = s16(0x7fff - w) if d > 0 else s16(0x8001 + w)
    return (val, 0) if val >= 0 else (-val, 1)


def tvf_level(P, L, fac, flag):
    """0xb0d2: TVF エンベロープのレベル L (0..127) → カットオフの相対値 (1/256 単位)。"""
    d = L - 64
    neg = flag
    if d < 0:
        neg ^= 1
        d = -d
    if d == 0:
        return 0
    depth = int.from_bytes(P[0x38:0x3a], 'big')
    r1 = (fac * depth) << 1
    hi = (r1 >> 16) & 0xffff
    m = (hi * irom()[0x4a50 + d]) >> 7
    return -m if neg else m


def tvf_time_ms(byte, offset=0, f1=0x100, f2=0x100):
    """0xb422: TVA の 0xae5c と同じ形 (補正は 0x01000b76)。"""
    return time_ms(byte, offset, f1, f2)


def tvf_cutoff_reg(c, res):
    """0xe90c: カットオフの値 c (0..0x7fff) → XP の TVF-F の目的値 (0x1300 に書く値、下位 1 ビットを除く)。"""
    c = min(max(c, 0), 0x7fff)
    i, fr = c >> 8, c & 0xff
    t0 = u16s(0x5aac + 2 * i, 1)[0]
    if fr:
        t1 = u16s(0x5aac + 2 * (i + 1), 1)[0]
        t0 = (t0 + (((t1 - t0) & 0xffff) * fr >> 8)) & 0xffff
    lim = u16s(0x5bae + 2 * res, 1)[0]
    return min(t0, lim) * 4
