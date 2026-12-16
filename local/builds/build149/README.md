# Build 0149 (= Build 0148 + パート画面の ▶ も選んだ機種のマップで出す) — 2026-10-25、エミュで確認、88emuPlayer に入れた、実機は 2026-12-15 に 0151 として書き込み (パネルでの動きは未確認)

作り方: `local/venv/bin/python tools/custom/sc8850_build_custom.py local/builds/build149 --build 149 --splash local/firmware/splash/splash_user2.png --splash-ms 2000 --lsp`
解析記録 第 113 回。データ ROM d0003 と組む。

- ユーザーの報告: ALL で 55 マップにしているのに 88Pro マップになっているチャンネルがある。音は 0147 から 55 で鳴っていたが、パート画面の ▶ は
  「パラメーター 320 (LSB の欄)、0 なら 321 (TONE MAP-0)」で描く値を求めていて (0x29009c と、表示の更新 0x288952 の中の同じ並び)、曲の CC#32 = 3 をそのまま 88Pro と出していた
- 両方を dispmap (0147 の頭打ちと同じ規則) に通す (tools/custom/sc8850_mapcap.py)。0x29009c は 10 か所の画面処理から呼ばれ、表示用のマップはここで決まる
- エミュ: 55 を選んで CC#32 = 3 / 4 / 1 / 0 → ▶ は 55 / 55 / 55 / 55 (0148 は 88Pro / 8850 / 55 / 55)。88Pro を選ぶと 88Pro / 88Pro / 55 / 88Pro。
  ALL 画面の ▶ と音は 0148 と同じ。sc8850_build_check.py (基準 0148、3 曲) 差なし
- 見ていないこと: 実機
