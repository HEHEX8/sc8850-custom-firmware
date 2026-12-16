#!/usr/bin/env python3
"""ROM SF2 第 2 版の模型: v7 の sc8850_model (M) と同じ呼び出し口で、中身をファームの命令から写した式に入れ替えたもの。

make_rom_sf2 (v7 の写し) は `import fw_model as M` で使う。ここに無い名前は sc8850_model からそのまま借りる
(音高の組み立て pitch_register、鍵域の選び方 zone_key、ROM の読み出しなど。これらは v7 でもファームどおり)。

入れ替えたもの (解析記録 第 102・103 回、tools/sf2/v2/fw_env.py):
- time_factor_key / time_factor_vel: 0xa6f8 / 0xa762 (表 0x4b90・0x4da6、鍵の曲線はデータ ROM の表)
- level_velocity: 0x92fc〜 (曲線 0x1281ee、範囲 a..c → b..d、整数の計算)
- tva_envelope: TIME 表 x 倍率を整数のまま (0xae5c)。段の形は直線 / 表 0x58a8 の曲線
- envelope_curve: 段の模型 (0xdea2) を 100 Hz の刻みで回し、XP の 10 ms の直線ランプでつなぐ
- bias: TVA は 0xa904〜 (dB に換算)、TVF は 0xb01c (半音)
- amp_register: 基準レベル 0xa878 → 振幅の表 (0x51a8 x 0x53a8)。AMP_FULL は全部 127 のときの振幅レジスター
- cutoff_register: 4 x 表 0x5aac (カットオフの値 c = (+2f << 8) + バイアス)
"""
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..'))
try:
    import toolpath  # noqa: E402,F401  (リポジトリの構成)
except ImportError:
    pass                # 比較基盤の平らな道具の木
import fw_env as F  # noqa: E402
import sc8850_model as _M  # noqa: E402

# そのまま借りるもの
for _n in ('rom', 'key_table', 'tuning_table', 'tuning_mode', 'sample_fine_units', 'loop_fine_units', 'zone_level',
           'zone', 'effective_key', 'zone_key', 'key_units', 'pitch_register', 'release_runs', 'vel_curve',
           'UNITS', 'PITCH_OFFSET', 'PITCH_CEIL', 'KEY_LO', 'KEY_HI', 'ROOT', 'DEFS', 'DATA', 'sf'):
    if hasattr(_M, _n):
        globals()[_n] = getattr(_M, _n)

TICK = 0.01
DB_PER_UNIT = 20 * np.log10(F.att_to_amp(0xffff) / F.att_to_amp(0xffff - 256)) / 256   # 対数の 1 単位 (≒ 0.00128 dB)

# 鍵の曲線の表 (データ ROM): (T1-T4, T5)
_KEY_TABLES = {'tva': (0x128a6e, 0x128d6e), 'tvf': (0x127bee, 0x127eee), 'pitch': (0x12696e, 0x1269ee)}


def time_table():
    """TIME 表 (s)。v7 の測った lin_all ではなく ROM の値そのもの (ms / 1000)。"""
    return np.array(F.TIME(), float) / 1000


def key_curve_value(curve, key, release=False, kind='tva'):
    base = _KEY_TABLES[kind][1 if release else 0]
    return F.s8(F.drom()[base + int(curve) * 128 + int(np.clip(key, 0, 127))])


def time_factor_key(n, key, curve=0, release=False, kind='tva'):
    """時間のキーフォローの倍率 (0xa6f8)。n = 深さ − 64。"""
    return F.keyfollow_factor(key_curve_value(curve, key, release, kind), int(n) + 64) / 256


def time_factor_vel(n, vel):
    """時間のベロシティ感度の倍率 (0xa762)。n = 感度 − 64、vel = その段が見るベロシティ。"""
    return F.velocity_factor(int(round(vel)), int(n) + 64) / 256


def level_velocity(p, v):
    """TVA が見るベロシティ (ボイス +0x140)。鳴らない範囲は 0。"""
    lv = F.tva_velocity(int(v), p)
    return 0 if lv is None else lv


def tva_velocity_or_none(p, v):
    return F.tva_velocity(int(v), p)


def tva_envelope(p, key, vel):
    """[(長さ s, 目的の振幅 0..1、直線か)] x 5 (T1-T4 とリリース)。長さはファームの整数の計算 (ms)。
    目的の振幅は L / 127 の 2 乗 (表どおり)。"""
    tv = level_velocity(p, vel) or 1
    kf = F.keyfollow_factor(F.tva_key_curve(p[0x65], key), p[0x67])
    kf5 = F.keyfollow_factor(F.tva_key_curve(p[0x66], key, True), p[0x68])
    v12, v35 = F.velocity_factor(tv, p[0x69]), F.velocity_factor(tv, p[0x6a])
    fac = [(kf, v12), (kf, v12), (kf, v35), (kf, v35), (kf5, v35)]
    lv = [(x / 127) ** 2 for x in p[0x5a:0x5e]]
    segs = []
    for i in range(5):
        b = p[0x5e + i]
        ms = F.time_ms(b, 0, *fac[i])
        segs.append((ms / 1000, lv[i] if i < 4 else 0.0, bool(b & 0x80)))
    return segs


def _env_ticks(p, key, vel, off_s, n_ticks, running=False):
    """ファームの段の模型で 100 Hz の出力列 (振幅、0..1 は L = 127 のとき 1)。off_s = 離鍵の時刻 (s)。"""
    BASE = 0xffff
    A = F.LEVEL_ATT()
    full = F.att_to_amp(BASE)
    tv = level_velocity(p, vel) or 1
    kf = F.keyfollow_factor(F.tva_key_curve(p[0x65], key), p[0x67])
    kf5 = F.keyfollow_factor(F.tva_key_curve(p[0x66], key, True), p[0x68])
    v12, v35 = F.velocity_factor(tv, p[0x69]), F.velocity_factor(tv, p[0x6a])
    fac = [(kf, v12), (kf, v12), (kf, v35), (kf, v35), (kf5, v35)]
    L = list(p[0x5a:0x5e])
    T = list(p[0x5e:0x63])
    tgt = [F.att_to_amp(BASE - A[x]) if BASE - A[x] > 0 else 0 for x in L]
    seg = F.Segment(0, tgt[0], F.time_ms(T[0], 0, *fac[0]), T[0] & 0x80)
    st = 0
    rel = None
    off_tick = int(np.ceil(off_s / TICK)) if np.isfinite(off_s) else n_ticks + 1
    out = np.zeros(n_ticks)
    for j in range(n_ticks):
        if j > 0:
            if j == off_tick:
                if running:
                    rel = F.Segment(0xffff, 0, F.time_ms(T[4], 0, *fac[4]), T[4] & 0x80)
                else:
                    seg = F.Segment(seg.out, 0, F.time_ms(T[4], 0, *fac[4]), T[4] & 0x80)
                    st = 5
            elif seg.done and st < 3:
                st += 1
                seg = F.Segment(seg.out, tgt[st], F.time_ms(T[st], 0, *fac[st]), T[st] & 0x80)
        o = seg.out if seg.done and st >= 3 else seg.tick(1)
        if rel is not None:
            r = rel.out if rel.done else rel.tick(1)
            o = (o * r) >> 16
        out[j] = o / full
    return out


def envelope_curve(segs, t, off, running=False, p=None, key=60, vel=127):
    """振幅 (0..1) を時刻 t (s) で。p が渡されればファームの段の模型 (_env_ticks) で、無ければ v7 の近似。
    刻みの間は XP の 10 ms の直線ランプでつなぐ (最初の書き込みはノート・オンから約 1.2 ms)。"""
    t = np.asarray(t, float)
    if p is None:
        return _M.envelope_curve(segs, t, off, running)
    n = int(np.ceil((t.max() if len(t) else 0) / TICK)) + 4
    tj = tick_times(n)
    off_tick = int(np.searchsorted(tj, off)) if np.isfinite(off) else n + 1      # 離鍵を処理する最初の刻み
    ticks = _env_ticks(p, key, vel, off_tick * TICK - 1e-9 if np.isfinite(off) else off, max(n, 2), running)
    # 刻み j の目的値は時刻 tj[j] から XP の直線ランプで向かう (最初は即時、以後 10 ms)
    xs, ys = [0.0], [0.0]
    for j, v in enumerate(ticks):
        if j == 0:
            xs += [tj[0], tj[0] + 1e-5]
            ys += [0.0, v]
        else:
            end = min(tj[j] + TICK, tj[j + 1] if j + 1 < len(tj) else tj[j] + TICK)
            # ランプが終わる前に次の刻みが来たら、その時点の値から次へ (途中の値で区切る)
            frac = (end - tj[j]) / TICK
            xs += [tj[j], end]
            ys += [ys[-1], ys[-1] + (v - ys[-1]) * frac]
    return np.interp(t, xs, ys)


def tick_times(n):
    """ファームが音量の目的値を書く時刻 (s、ノート・オンから)。正解データの中央値: 1.75 / 4.25 / 12.5 ms、以後 10 ms おき。"""
    tj = np.zeros(n)
    tj[:2] = (0.00175, 0.00425)[:min(n, 2)]
    if n > 2:
        tj[2:] = 0.0125 + np.arange(n - 2) * TICK
    return tj


# ---- レベル、バイアス、フィルター -------------------------------------------------------------
AMP_FULL = F.att_to_amp(0xffff) * 4          # XP の amp レジスター (0x1500 の値) で、全部 127 のとき


def bias(kind, direction, level_byte, key, p=None):
    """TVA のバイアス (dB、頭打ちは amp_register 側) / TVF のバイアス (半音)。direction = 曲線のバイト、level_byte = 深さ。"""
    key = int(np.clip(key, 0, 127))
    if kind == 'abias':
        cv = F.s8(F.drom()[0x1286ee + int(direction) * 128 + key])
        return F.bias_units(cv, int(level_byte)) * DB_PER_UNIT
    o = 0x126fee + (int(direction) & 15) * 256 + key * 2
    v = F.s16(int.from_bytes(F.drom()[o:o + 2], 'big'))
    s = int(level_byte) - 64
    if s == 0 or v == 0:
        return 0.0
    t = F.u16s(0x55a8 + 2 * abs(s), 1)[0]
    m = (t * abs(v)) >> 9
    return (m if (s < 0) == (v < 0) else -m) / 256


def amp_register(header, p, key, vel, env_level=None):
    """XP の amp レジスター (0x1500 の値) で、エンベロープのレベル env_level (既定は L4) のとき (0xa878 の基準から)。"""
    lv = p[0x5d] if env_level is None else int(round(env_level))
    # ベロシティの音量は生成器の velocity_db が別に受け持つ: vel = 127 は「ベロシティの減衰なし」(TVA 用ベロシティ 127)
    tv = 127 if vel >= 127 else (F.tva_velocity(int(vel), p) or 1)
    b = F.tva_base(p, header, int(key), int(vel), tv=tv)
    A = F.LEVEL_ATT()
    x = b - A[int(np.clip(lv, 0, 127))]
    return F.att_to_amp(x) * 4 if x > 0 else 0


def cutoff_value(p, key):
    """カットオフの値 c (1/256 半音) = (+2f << 8) + キー・バイアス、0..0x7fff。"""
    return int(np.clip((p[0x2f] << 8) + F.tvf_keybias(p, int(key)), 0, 0x7fff))


def cutoff_register(p, key, res=None):
    """XP の TVF-F の目的値 (0x1300)。エンベロープ・LFO なし。"""
    return F.tvf_cutoff_reg(cutoff_value(p, key), p[0x30] if res is None else res)


# v7 の生成器が起動時に呼ぶだけの名前 (第 2 版では表を ROM から直接引くので中身は要らない)
_BIAS = {}


def _bias_tables():
    return {}


def time_key_curve(curve, release=False, kind='tva'):
    return None
