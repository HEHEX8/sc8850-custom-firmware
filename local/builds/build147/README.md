# Build 0147 (= Build 0146 + ALL モードの INST MAP をその機種として鳴らす) — 2026-10-25、エミュで確認、実機は 2026-12-15 に 0151 として書き込み (パネルでの動きは未確認)

作り方: `local/venv/bin/python tools/custom/sc8850_build_custom.py local/builds/build147 --build 147 --splash local/firmware/splash/splash_user2.png --splash-ms 2000 --lsp`
解析記録 第 113 回。データ ROM d0003 と組む。

- パネルの ALL + INST MAP で選んだマップ (全パートの TONE MAP-0、+0x416) を上限にする。曲の CC#32 / 40 4x 00 が 1〜4 でそれより大きければ、選んだマップで鳴らす
  (88Pro を選ぶ: CC#32 = 1 → SC-55、= 4 → SC-88Pro。55 を選ぶ: CC#32 = 3 / 4 → SC-55)。CC#32 = 0 は純正どおり選んだマップ (tools/custom/sc8850_mapcap.py)
- 既定 (SC-8850 を選んだまま) は純正と同じ。LSB 5 以上 (隠しの 117 / 118、XG の 119、SFX の 125) は触らない。パートの欄は書き換えないので、RQ1 は曲が送った値を返す
- エミュ: 旋律 (パート 1、Piano 1) とドラム (パート 10、STANDARD のスネア) で、88Pro / 55 を選んで CC#32 = 1 / 3 / 4 / なしを受けたときの音が狙いどおりのマップの音と一致。
  sc8850_build_check.py (基準 0146、3 曲) 差なし (XP の書き込み 32408 が同じ値・同じ順)
- 88emuPlayer の ROM を 0147 に差し替えた (2026-10-25)
- 見ていないこと: 液晶の右端のマップの印 (道具の液晶の画像に写らない。曲の指定と選んだマップのどちらを出すか)、実機
