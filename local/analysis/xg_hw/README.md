# XG の改造の実機の確かめ (2026-10-21、第 108 回)

録音と吸い出しは local/hwtest/xgdata/ (git に入れない)。

| 道具 | 中身 |
|---|---|
| rec.py 名前 | only my railgun と Plastic Mind を実機で鳴らして録る (local/hwtest/xgdata/名前_曲.wav) |
| compare.py A B | 2 つの状態の録音を、時間を合わせて帯域ごとに比べる (エミュの予想と同じ分け方) |
| emu_dataflash.py PROG OLD NEW [program] | データ ROM (または program) の USB 書き換えをエミュで: HASH の返事、STATUS、書き込み後のフラッシュ |

結果 (0104 + 純正のデータ ROM → 0107 + xg3) は docs/解析記録.md 第 108 回と local/builds/build107/README.md。
録音: b0104stock_*.wav、b0107xg3_*.wav、聴き比べの 20 秒 clip_*.wav。吸い出し: data_before.bin (純正と一致)、data_after.bin (xg3 と一致)。
