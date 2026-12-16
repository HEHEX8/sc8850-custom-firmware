# Build 0107 (= Build 0106 + データ ROM も USB の差分で書き換え) — 2026-10-21 実機に入れた

2026-10-21 作成。作り方: `local/venv/bin/python tools/custom/sc8850_build_custom.py local/builds/build107 --build 107 --splash local/firmware/splash/splash_user2.png --splash-ms 2000 --lsp`
ユーザーの指示 (2026-10-21): 「このデータ ROM も差分のライブ書き込みに対応させて。データ ROM の一括書き込みはプログラム ROM より時間かかるし」

## 0106 からの違い (tools/custom/sc8850_usbflash.py、解析記録 第 108 回)

- BEGIN に 1 バイト (`30 00 00 01`) を付けると、書き込む先がデータ ROM (R01561945、2 MiB、バス 0xd00000、64 KiB x 32 ブロック) になる。
  STORE の番地は 0〜0x1FFFFF、COMMIT はデータ ROM のブロックを消して書き、32 ブロックのロックを掛け直す
- HASH のブロック番号 32〜63 = データ ROM のブロック 0〜31 (0〜15 は今まで通りプログラム ROM)
- **データ ROM の WP# は PE8** (起動 ROM の対応チップ表 0x1104〜: LH28F800 は PEDR bit 9、LH28F160 は bit 8)。書き込み部は書き込む先で上げるビットを変える
- PC 側: `sc8850_usbflash_send.py hash|send DATA.bin --device data` (元の像は local/rom/stock/sc8850_data.bin と local/builds/xgdata/*.bin から探す)

## 確かめたこと

- エミュ (local/analysis/xg_hw/emu_dataflash.py): データ ROM の HASH 512 ページが手元と一致、純正 → xg3 の差分 (58 記録、11,798 バイト、ブロック 15 / 16 / 31) を
  COMMIT してフラッシュが xg3 と一致。プログラム ROM の書き換えも前のまま (空きを変えた像で一致)
- **実機 (2026-10-21)**: 0104 → 0107 を USB で (20 秒)。データ ROM を純正 → xg3 に USB で、**42.7 秒** (ハブのつなぎ直し 1 回を含む)。
  512 ページ一致、USB の吸い出しで 2 MiB 全量一致。DIN で全量を流すと約 20 分
- 最初の 0107 は PE9 しか上げず、実機では命令が通っても中身が変わらなかった (書き込み部は動いて再起動した)。当時のエミュの模型は WP# を見ないので通っていた。第 109 回で模型にロックと WP# を入れ、この誤りもエミュで止まるようにした
- 起動の記録: 挨拶まで 1559.6 ms、時間切れ 0。Identity の返事、ノートの音も正常
