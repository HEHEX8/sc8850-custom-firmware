# Build 0124 (= Build 0119 + 残りの Variation の種類) — 2026-10-22 実機に入れた

作り方: `local/venv/bin/python tools/custom/sc8850_build_custom.py local/builds/build124 --build 124 --splash local/firmware/splash/splash_user2.png --splash-ms 2000 --lsp`
解析記録 第 112 回。途中の版 0120〜0123 (README なし、下に経過)。

- 0120: 曲が送る Variation の P を表で EFX の値に (橋渡しの VPARAM_HOOK、sc8850_xgvar.py の 0x2d9800〜)。
  橋渡しは P の値をそのまま EFX へ写していた (XG の LFO 6 = 0.25 Hz が EFX の Rate の 6 段目 = 0.35 Hz)。
  表は資料の目盛り (sc8850_efx_domino.json の choices) と XG の table#1 / table#2 から計算 (8850 の Tremolo の測定 92 → 4.66 Hz と表 4.65 Hz が一致)。
  Chorus / Celeste / Ens Detune / Flanger / Symphonic / Phaser / Tremolo / Auto Pan / Auto Wah の速さと Pre Delay、Tremolo / Auto Pan の深さ (半分)。
  種類を選んだときの既定も XG の既定を同じ表に通す。実機: CHORUS1 (Variation) の揺れの速さ MU1000 1.27 / 8850 1.25 Hz、P1 32 で 6.74 / 6.74 Hz
- 0121: REVERSE GATE を Gate Reverb の Reverse に、ROTARY の Hi Gain −12 dB (効き目は小さい: 高い倍音 −0.7 dB)、
  AUTO WAH / TOUCH WAH を LPF・Peak 30 (高い倍音 +14.8 → +0.8 dB、MU1000 −1.9。持続音 −9.0 → +0.5、MU1000 +3.8)
- 0122 / 0123: Gate 系と AMBIENCE の大きさの試し。EFX の Level は原音ごと絞る (持続音が 2.9 dB 下がった)、Mix を下げても持続音が下がる → やめた
- 0124: AMBIENCE だけ Mix を半分 (橋渡しの MIX_SCALE): 尾 −7.0 → −16.5 dB (MU1000 −47.5)、持続音 +3.0 → +0.8 (MU1000 +3.4)
- 合わせられないもの: EQ / Compressor / Exciter / 歪み系の大きさ (MU1000 の SYSTEM つなぎは原音に効果音を並べて足し 6〜10 dB 大きくなる。8850 は挿すだけ)
- エミュの検査 emu_fx_fuzz.py: 問題 0
