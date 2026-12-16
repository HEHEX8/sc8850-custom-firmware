# SC-8850 汎用版の改造ファームウェア G0004 (G0003 + #41 の修正 + ROM の吸い出し)

2026-10-18 作成、2026-10-19 に作り直し (Build 0079 から専用の機能を抜いたもの) (画面 Version 113A、Build 0004)。**実機未試験**。配布物は local/dist/g0004/ (sc8850_g0004.py、sc8850_g0004.exe、Mac 版 sc8850_g0004_mac、README.md)。
作り方: `local/venv/bin/python tools/custom/sc8850_build_custom.py local/builds/generic/g0004 --build 4 --generic --romdump --lsp`

## 中身
- G0003 (Build 0067 から専用ソフト向けを抜いたもの) に、Build 0069 の #41 の修正 (ポート C / D でもコーラスとディレイを両方、sc8850_sendlend.py) が入る
- **ROM の吸い出しの命令 30 10** (tools/custom/sc8850_romdump.py、1064 B + 振り分け 16 B。本体は内蔵 RAM へ写して動かし、出口で元に戻す)。内蔵ブート ROM・データ ROM・XP の窓からの波形 ROM を USB へ直接流す。
  命令を受けたときだけ動く (その間は割り込みを止めるので音と表示が止まる)。ユーザーの判断で汎用版に入れっぱなし (2026-10-18)

- USB の書き換えの最後は再起動せず、画面に「* Update complete! *」「Turn the power off and on again.」を出して止まる (Build 0076 と同じ、local/builds/build76/README.md)

## 流れ (配布の道具 sc8850_g0004.py / .exe)
純正 →(`--din PORT`: DIN で起動 ROM の書き換えモードへ流す)→ G0004 →(`--dump`: USB で ROM を吸い出す、任意)
- `--din`: 合言葉 → 消去の待ち 60 秒 (1 ブロック最大約 3 秒 x 16、LH28F800SG のデータシート) → 1 通 125 ms・ブロックの間 0.5 s (I2S_Capture の SC-8850 Updater と同じ)
- `--dump`: 256 KiB (1024 通) ずつ頼み、和・番号・頼んだ番地で確かめ、欠けは頼み直す (60 秒増えなければ失敗)。波形は XP から見た並びを
  チップの中の並び (gearmulator の Pcm16 の配線の逆) に戻して R01891445 / R01891456 として書く。4 つとも既知の SHA-256 と照らす

## 確認 (Mac、2026-10-18)
- エミュ: 内蔵 ROM・データ ROM・波形 ROM (XP0 / XP1、途中の位置) が像と一致 (tools/firmware/sc8850_romdump_recv.py --emu)
- 配布の道具: `--check` でアップデーター 17 本 (全部 / --skip-ff) と像がビルドと同じ。exe と同じ C を試験用の層 (tools/custom/dist_win_shim/、winmm は CoreMIDI) で
  Mac 向けに組み、アップデーターの出力が Python 版とバイト単位で同じ
- 偽の本体 (tools/custom/dist_fake_sc8850.swift、CoreMIDI の仮想ポート) で `--dump` と `--din` を試験 (結果は下)

## 実機で見ること
1. 純正の本体に `--din` で書き込めること (MIDI IN 2、"Update complete!")
2. `--dump` の 4 ファイルが既知の中身と一致すること。波形の窓は R0001 で実機確認済み (2026-10-18、バンク = 個 << 4 | MiB、全量一致)
3. 配布はこの 2 つを実機で確かめてから

## Mac 版 (2026-10-19)
- `sc8850_dist.py --mac` で sc8850_g0004_mac (Apple シリコンだけ、macOS 11 以降。Intel の Mac は考えない)。exe と同じ C を tools/custom/dist_win_shim/ の層で (winmm は CoreMIDI)
- 純正のフォルダー・自己解凍ファイルの両方から作ったアップデーター 17 本 (全部 / --skip-ff) と像が、Python 版と同じ
- Apple シリコンで `--ports` が本体のポートを出す。吸い出しは同じソースの試験版で実機一致済み (8 分 6 秒)
