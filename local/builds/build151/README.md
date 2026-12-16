# Build 0151 (= Build 0150 + マップにないドラムのキットは同じ系統の近いキットに) — 2026-10-25、エミュで確認、88emuPlayer に入れた、実機は 2026-12-15 に 0151 として書き込み (パネルでの動きは未確認)

作り方: `local/venv/bin/python tools/custom/sc8850_build_custom.py local/builds/build151 --build 151 --splash local/firmware/splash/splash_user2.png --splash-ms 2000 --lsp`
解析記録 第 113 回。データ ROM d0003 と組む。

- 純正: 選んだマップにキットがないと (0x206d4e が 0xffff)、「No Drum Set」を出して前のキットのまま
- 改造: 0x206614 から kitfind へ。マップ 1〜4 のとき、同じ系統 (PC を 8 で切った組) の中で求めた PC から下へ順に試し、見つかったキットにする。
  1 始まりの 28〜31 (CR-78 / TR-606 / TR-707 / TR-909) は先に 26 (TR-808)。見つかればパートの PC も書き換える。系統に 1 つも無ければ純正どおり (tools/custom/sc8850_mapcap.py)
- エミュ (55 を選ぶ、1 始まり): 2 → 1 STANDARD、10 → 9 ROOM、27 / 31 → 26 TR-808、50 → 49 ORCHESTRA、59 → 57 SFX、ポップアップなし。71 は純正どおり No Drum Set。
  8850 のままなら送ったとおり。0150 の音色・表示・旋律とドラムの音は同じ。sc8850_build_check.py (基準 0150、3 曲) 差なし
- 見ていないこと: 実機
