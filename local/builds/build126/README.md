# Build 0126 (= Build 0124 + XG の CC71 / CC74 の換算、Delay の中央の時間の換算) — 2026-10-22 実機に入れた

作り方: `local/venv/bin/python tools/custom/sc8850_build_custom.py local/builds/build126 --build 126 --splash local/firmware/splash/splash_user2.png --splash-ms 2000 --lsp`
解析記録 第 112 回 (おジャ魔女の 2 曲の「音量差」の調べ)。途中の版 0125 (CC の換算だけ)。

- 0125: XG モードの CC71 (Harmonic Content) / CC74 (Brightness) を表で直してから純正の処理へ (CC の表 0x200568 / 0x200574 → sc8850_xgvar.py の 0x2d9b00〜)。
  8850 は CC74 を下げると閉じすぎ (32 で 高い倍音 MU1000 −17 / 8850 −27 dB)、上げると開きが足りず、CC71 は Resonance が強すぎた (96 で +5.6 / +12.1)。
  CC74 は 64 より下を 0.6 倍に縮め上を 2 倍、CC71 は 64 との差を半分 → Saw Lead で CC71 96 が +4 / +4、CC74 32 が −17 / −13。GS モードは純正のまま
- 0126: 橋渡しの xform 7 (XG の遅れ 0.1 ms → GS の Delay Time Center) を目盛りから引く形に。純正 + 橋渡しは v / 256 + 1 の近似で、
  DANCE! おジャ魔女の DELAY L,R の 131.4 ms が 0.6 ms (共鳴して太く大きく) になっていた → 130 ms。DANCE の ch12 は 8850 で 3.5 dB 小さくなった
- エミュの検査 emu_fx_fuzz.py: 問題 0
