# 千本桜 (XG の SMF) の EFX の効きすぎ: MU1000 と比べて直す (2026-10-21、第 110 回)

ユーザーの話 (2026-10-21): 「やっぱりあれだね。EFX 効きすぎ」(Build 0107 + xg3 の実機)。基準は MU1000 で再生して録った FLAC (ユーザー)。
途中で MU1000 をつないでもらった: SD-90 の MIDI OUT 1 (CoreMIDI「EDIROL SD-90 ポート3」) → MU1000 の MIDI IN 1、MU1000 の S/PDIF OUT → SD-90 の S/PDIF IN
(録音の入口「EDIROL SD-90」、44.1 kHz)。曲: /Volumes/SSD_E/01_メディア/音声/#MIDI/YAMAHA MIDI/037013 千本桜/。WAV は git に入れない。

## 曲の設定

Variation = AMP SIMULATOR (0x4B)、P1 (Drive) 127、P4 0x20、つなぎ方 SYSTEM、Return は送らない (64)。only my railgun と同じ作り。
Variation Send (CC94): ch6 Dist.Gtr (LSB 40) 60、ch7 Dist.Gtr 60、ch8 Overdrive 15、ch9 Rock Organ 30。

## 比べたもの (エミュ、xg3 と組んで)

| 名前 | 中身 |
|---|---|
| b105xg2 | Build 0105 (CC94 を拾わない = Variation を挿さない) |
| b107xg3 | Build 0107 (送り 60 → w 約 0.48 → Drive 81、ch6-9 の 4 パートに挿す) |
| v_filt / v_half / v_filthalf | 候補 (variants.py): 最大の送りの半分未満のパートに挿さない / Drive を半分 (40) / 両方 |
| b108xg3 | Build 0108 (歪み系は w >= 1 のときだけ挿す → この曲は挿さない) |

**ch6〜9 だけ** (compare_solo.py、MU1000 は senbon_ch6789.mid を実機で鳴らして録った mu1000_ch6_7_8_9.wav):

| | 波高率 | 120-250 | 250-500 | 500-1k | 1-2k | 4-8k | 8-16k Hz (MU1000 との差 dB) |
|---|---|---|---|---|---|---|---|
| MU1000 | 3.33 | | | | | | |
| b105xg2 / b108xg3 | 3.46 | −1.0 | −0.3 | +0.4 | −0.5 | +1.7 | +2.0 |
| b107xg3 | 2.36 | −3.6 | −4.5 | +1.7 | +2.9 | −1.3 | +5.0 |
| v_half | 2.37 | −3.6 | −4.4 | +1.8 | +2.9 | −2.0 | +2.8 |

全体 (compare.py、MU1000 の FLAC): 1-2 kHz / 2-4 kHz が b105 +0.1 / +0.4、b107 +4.0 / +2.4、候補は +3.9 / +2.2〜2.5 dB。

## わかったこと

- MU1000 は送り 60 でも、ch6-9 の波高率が挿さないときとほぼ同じ (原音が残り、効果音は足されるだけ)
- 8850 の EFX は原音を置き換えるので、Drive を半分にしても挿したパートの音は大きく変わる (アンプの模擬の音色)。挿すパートを絞っても全体の形はほとんど同じ
- → 歪み系は、効果音が原音と同じ大きさ以上 (w >= 1、送り 127 x Return 64 で届く) のときだけ挿す (Build 0108)。この曲と only my railgun では挿さない
