# Plastic Mind (東方怪綺談、XG アレンジの SMF) の純正と改造の比べ (2026-10-21、エミュ)

ユーザーの話 (2026-10-21): 「これでもやってみて」 (only my railgun の比べ local/analysis/xg_railgun/ に続けて)。
曲: ~/Downloads/touhou-midi-collection-06.03.2023/1 - Shooter Games/5 - Mystic Square/7. Plastic Mind (icebhm23230).mid (GM1 On → XG System On、11 パート、1 分 48 秒)。
道具は local/analysis/xg_railgun/ のもの (render.py に書き出し先、solo.py、parts.py)。WAV は git に入れない。

| 名前 | プログラム | データ ROM |
|---|---|---|
| stock | 純正 | 純正 |
| b105xg2 | Build 0105 | xg2 |
| b106xg2 | Build 0106 | xg2 |

## 曲の中身

- バリエーションの音色 6 つ: ch1 LSB 41 PC 1 (MU: Dream)、ch2 LSB 96 PC 57 (FluglHrn)、**ch5 LSB 65 PC 83 (PureLead)**、ch6 LSB 8 PC 49 (Slow Str)、
  ch7 LSB 41 PC 6 (DX+Analg)、ch11 / 12 LSB 32 PC 20 (ChurOrg3)。ドラムは MSB 127 PC 17 (Rock Kit)
- エフェクトの SysEx は無い (Variation は既定の DELAY L,C,R)。CC94 (Variation Send) は ch5 に 6、ch7 に 4

## 結果

- **音色**: 違うのは ch5 だけ。純正は LSB 65 がユーザー音色の道に回り SynCalliope (SC-55 マップの MSB 0 PC 83)、
  0105 / 0106 + xg2 は Roland が XG の表に置いていた Pure PanLead (MU の PureLead に当たる)。ほかの 5 つは 8850 の XG の表にもともとある
- **ch5 と ch7 だけ**: 純正 → 0105 で 60-250 Hz +2.9 dB、250-1k +1.3、1-4k −1.6、4-16k −1.2 (ch5 の音色の違い)。RMS は −25.8 / −25.9 dB
- **CC94 (0106)**: ch5 / ch7 の送りが System Delay への送りになる (既定の Variation がディレイ系なので)。エコーは 340 ms、原音の約 0.035 倍 (約 −29 dB) で小さい。
  0105 と 0106 は時間のずれ 0、帯域ごとの差 0.1 dB 以内。波形の相関は 0.82〜0.89 で、残りの違いは位相の細かい違いと見られる
- **全体**: 純正との差は帯域ごとに ±0.6 dB 以内、RMS −18.5 / −18.6 dB

## 聴き比べ (4〜24 s)

clip_stock.wav / clip_b105xg2.wav / clip_b106xg2.wav (全体)、clip_ch5_7_stock.wav / clip_ch5_7_b105xg2.wav / clip_ch5_7_b106xg2.wav (ch5 と ch7 だけ)
