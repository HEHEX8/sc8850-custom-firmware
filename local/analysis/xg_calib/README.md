# XG のエフェクトを MU1000 に合わせる (2026-10-21〜22、第 111 回〜)

ユーザーの話 (2026-10-21): 「MU1000 を基準に SC-8850 の XG エフェクト各種を校正してみる」「時間はかかるだろうからじっくりやって」。
つなぎ方と測るときの決まりは、記憶の mu1000-reference-rig と dual.py の頭。録音は local/hwtest/xg_calib/ (git に入れない)。

## 道具

| 道具 | 中身 |
|---|---|
| dual.py | MU1000 と 8850 に同じ刺激を同時に流して録る。毎回 SD-90 のミキサーを送る。印 (ch16 の Side Stick) で時刻をそろえる。片方だけ・GS モードも |
| measure.py | 測り方: 送り 0 と 127 の録音のエネルギーを 10 ms ごとに差し引いた「残響だけ」の包絡線から RT60 (床の 6 dB 上で打ち切り、−5〜−25 dB)、大きさ、帯域ごとの RT60 |
| rev_types.py | XG の Reverb の 12 種類 (既定のパラメーター)。刺激は ch10 の Claves (尾が短い)、空打ち 1 発のあと本番、3 回の中央値 |
| gs_rev_sweep.py | 8850 だけ、GS モード: Character (Room1〜Plate) x Time → RT60 / 大きさ、Level → 大きさ |
| mu_rev_time.py | MU1000 だけ: P1 (Reverb Time) → RT60 |
| rev_p1.py | P1 と Return を 2 台で同時に |
| rev_fit.py | 上の測定から校正の表 local/definitions/xg_reverb_calib.json を作る (tools/custom/sc8850_xgrev.py が読む) |
| emu_fx_fuzz.py | エミュで XG のエフェクトの番地を全部送り、例外と音を確かめる (実機に入れる前に必ず通す) |

## Reverb (Build 0109〜0112、tools/custom/sc8850_xgrev.py)

8850 の純正: XG の種類を表 0x201a90 で GS の Character と Time に写すだけ。Return はそのまま GS の Level、P1 は 2 本の折れ線。

| | 純正 (0108) | 0110〜0112 |
|---|---|---|
| 12 種類の RT60 (8850 / MU1000) | 0.28〜2.5 倍 (CANYON 0.28、BASEMENT 2.5、ROOM1 1.6、PLATE 1.45) | 0.83〜1.08 倍 |
| 12 種類の大きさの差 | −7.4〜+1.6 dB (ROOM1 −7.4、HALL2 −5.8、WHITE ROOM −5.8) | −1.4〜+1.3 dB |
| P1 0〜50 (HALL1 / ROOM1 / STAGE1 / PLATE) | 種類の写し方なり | ±15 % ほど (P1 = 0 だけ種類で差: MU1000 0.15〜0.60 秒、8850 0.25〜0.32 秒) |

- 種類の選び直し: HALL2 / ROOM1 / WHITE ROOM → Hall1 (純正の型では大きさが 5〜7 dB 足りない)、CANYON → Room2 Time 105 (純正の Room1 では 1.3 秒止まり)。
  ほかは純正と同じ型で Time だけ変える。種類ごとの倍率は閉ループ (測った差) で決めた
- 8850 の Level は振幅に比例 (32 / 64 / 96 / 127 → −9.1 / −3.2 / +0.3 / +2.7 dB)、Time は 112 で頭打ち (不具合 #13)
- MU1000 は XG On ごとに直接音が ±1.5 dB、Hall 系の RT60 が ±10 % 揺れる → 3 回の中央値。それでも日によって Hall 系は ±10 % 動く
- 0109 / 0110 は P1 を受けると固まった (P1 の書き換えの範囲が 0x21e254 の pool 語 = 0x9478 を nop で潰していた)。0111 で直し、emu_fx_fuzz.py を足した

## 録音の抜け (2026-10-22、第 112 回)

ffmpeg の avfoundation で SD-90 を録ると、サンプルのかたまりが落ちて時間が約 15 % 詰まっていた (0.5 秒おきのクリックが 407〜453 ms)。
dual.py の録音を local/bin/audiorec (tools/hwtest/audiorec.swift、CoreAudio の AudioQueue) に替えて 500.0 ms ちょうど。
MU1000 の RT60 は前の測定より約 2 割長く、0112 の校正は短すぎた → 測り直して Build 0113: 12 種類の RT60 の比 0.95〜1.11、大きさの差 ±0.1 dB。

## Chorus (Build 0114〜0115、tools/custom/sc8850_xgcho.py)

| 道具 | 中身 |
|---|---|
| cho_meas.py | 原音を左いっぱい、右 = 効果音だけ (8850 の Chorus の入力はモノラルの和)。0.1 秒おきの Metronome Click ごとに遅れ → 最短の遅れ・LFO・揺れ・大きさ |
| gs_cho_sweep.py | 8850 だけ GS: Rate / Depth / Delay / Feedback / Level |
| cho_types.py | 14 種類 (2 台)、MU1000 の CHORUS1 の P1〜P4、系統ごとの掃引 |
| cho_fit.py | 表 local/definitions/xg_chorus_calib.json を作る (--closed で倍率の閉ループ) |

- 8850 の純正: P1〜P10 を捨てる、14 種類を GS の Chorus1 / Chorus3 / Flanger の型に写すだけ、種類を選ぶと Level が 64 に戻る
- 8850 の GS の Chorus: 遅れは Delay から上へだけ揺れる (Delay 0〜127 → 0〜23.8 ms)、揺れ 0.256 ms / Depth、LFO 0.122 Hz / Rate
- MU1000: LFO = 資料の table#1 (P1)、揺れ 0.148 ms / P2、最短の遅れ = 6.7 ms + table#2 (P4)。XG の既定の値 (CHORUS1 6 / 54 / 77 / 106 など) は測った値と一致
- 入力をステレオで扱う種類 (CHORUS4 / CELESTE4 / FLANGER1〜3 / ENS DETUNE) は右に出ないので測れない。MU1000 の Dry Level 0 も Variation の
  Insertion もドラムのパートでは効果音だけにならなかった → XG の既定から換算 (Flanger 系は GS の Flanger の型の Delay のまま)
- 0x2e0000 から先は本体が設定を保存する所 (エミュの工場出荷の初期化で消えて分かった)。改造に使わない
- 結果は local/builds/build115/README.md
