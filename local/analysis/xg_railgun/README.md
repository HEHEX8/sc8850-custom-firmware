# only my railgun (fripSide、XG の SMF) の純正と改造の比べ (2026-10-21、エミュ)

ユーザーの話 (2026-10-21): 「純正との比較」。曲: ~/Desktop/only my railgun -- fripSide.MID (GM1 On → XG System On、16 パート、約 4 分 17 秒)。

| 名前 | プログラム | データ ROM |
|---|---|---|
| stock | 純正 | 純正 |
| b105 | Build 0105 | 純正 |
| b105xg2 | Build 0105 | xg2 |

道具: render.py (曲を鳴らす)、solo.py (指定のチャンネルのノートだけ)、parts.py (曲の終わりの各パートの音色とキット)。WAV は git に入れない。

## 結果

- **音色とキット**: 16 パートとも純正と改造で同じ。ch11 の LSB 40 PC 31 (Feedback Gt.) を含め、曲が選ぶ音色はすべて 8850 の XG の表にもともとある。
  ドラムは ch9 analog kit、ch10 electro kit (どちらもある)。→ データ ROM の改造 (xg1 / xg2) はこの曲では効かない (b105 と b105xg2 は 1 サンプルも違わない)
- **エフェクト**: Reverb (HALL 2、Time 0x19)、Chorus (CHORUS 1) は純正の処理で同じ。Variation は AMP SIMULATOR (0x4B)、つなぎ方 SYSTEM、送りは ch11 / ch12 のギターに 10。
  **送りが CC94 なので、橋渡し (tools/custom/sc8850_xgbridge.py) は反応しない** (反応するのは SysEx 08 nn 14 だけ)。改造でも AMP SIMULATOR は挿さらない。
  ギター 2 本だけ鳴らしても帯域ごとの差は ±0.1 dB、波高率 3.04 / 3.02 で同じ
- **違い**: 改造は約 63 サンプル (2 ms) 早く鳴る (0105 の発音の遅れの改良)。全体の帯域ごとの差は ±0.3 dB 以内、RMS −26.6 / −26.7 dB。
  サンプルの差が大きく見えるのは時間のずれと LFO などの位相のためで、聴いて分かる違いではない見込み

## 聴き比べ (165〜185 s、いちばん厚い 20 秒)

clip_full_stock.wav / clip_full_b105.wav (全体)、clip_guitars_stock.wav / clip_guitars_b105.wav (ch11 / ch12 だけ)

## わかった穴

XG の曲の多くは Variation の送りを CC94 で出す。橋渡しを CC94 にも反応させれば、この曲のギターに AMP SIMULATOR が挿さる。
ただし MU の SYSTEM つなぎは送りの量 (この曲は 10 / 127) だけ混ぜるが、橋渡しは EFX をパートに丸ごと挿す (Drive 127) ので、MU よりずっと強く歪む。

## Build 0106 で直した後 (第 107 回)

橋渡しが CC94 を拾い、SYSTEM つなぎでは送りの量で EFX の効きを下げるようにした (local/builds/build106/README.md)。この曲: 送り 10 x Return 64 → w 約 0.09 → Drive 127 → 19。

| ギター 2 本 (全曲) | RMS | 波高率 | 250-500 Hz | 1-2 kHz | 4-8 kHz |
|---|---|---|---|---|---|
| 純正 | −39.1 dB | 3.04 | 0 | 0 | 0 |
| Build 0106 + xg2 | −35.1 | 2.28 | +5.0 | +9.7 | −3.4 |
| 量の扱いなし (Drive 127、比べ用の写し) | −31.4 | 2.14 | +8.3 | +13.5 | +1.9 |

全体は純正より +0.24 dB (1〜4 kHz で +1.4〜2.1 dB)。聴き比べ: clip_guitars_b106.wav、clip_guitars_fullwet.wav、clip_full_b106.wav。
MU は原音を残して効果音を約 −22 dB 足すだけなので、0106 でもまだ MU より歪む見込み。dt1log.py は橋渡しが出す DT1 を並べる道具。
