# Build 0150 (= Build 0149 + マップにない音色は同じ PC の基本音色で鳴らす) — 2026-10-25、エミュで確認、88emuPlayer に入れた、実機は 2026-12-15 に 0151 として書き込み (パネルでの動きは未確認)

作り方: `local/venv/bin/python tools/custom/sc8850_build_custom.py local/builds/build150 --build 150 --splash local/firmware/splash/splash_user2.png --splash-ms 2000 --lsp`
解析記録 第 113 回。データ ROM d0003 と組む。

- 純正: 選んだマップに音色がないと (0x20a29a が 0xffff)、「No Instrument」を出して Piano 1 (MSB 0 / PC 0) にする。下位のマップで鳴らすとよく起きる
- 改造: 0x20a398 (見つからないときの道、4 か所から来る) から nofound へ。MSB が 0 でなく LSB の欄が 0〜4 なら MSB を 0 にして引き直す (tools/custom/sc8850_mapcap.py)。
  MSB 0 でも無い、XG (119) などは純正どおり。パネルで選ばなくても効く (8850 マップにない MSB を受けたときもピアノでなく基本音色)
- エミュ: 55 を選んで CC#32 = 1 / 3 / 4 / 0 で 16/30・10/52・3/48・1/30 → MSB 0 の同じ PC (Dist.Gt.、Choir Aahs、Strings)、ポップアップなし、▶ は 55。
  SC-55 マップにある 8/30 (Feedback Gt) はそのまま。パート画面・ALL 画面の ▶ と旋律の音は 0149 と同じ。sc8850_build_check.py (基準 0149、3 曲) 差なし
- 見ていないこと: ドラムのパートでマップにないキット (MSB は普通 0 なので純正どおりのはず)、実機
