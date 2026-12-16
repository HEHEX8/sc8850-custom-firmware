# ROM 吸い出し版 (R 系列) の改造ファームウェア (やめた系列)

> 2026-10-19: 開発版はすべて Build 系列に載せる決まりにした (docs/改造ビルド.md)。吸い出しは Build 0079 から Build 系列にいつも入る。R0003 = Build 0079 と同じ中身。

> 2026-10-18: 吸い出しの命令は汎用版 G0004 に入れっぱなしにした (local/builds/generic/g0004/)。配る流れは 純正 → G0004 → 吸い出し。
> R 系列は Build 系列 (解析の道具入り) の上で吸い出すときだけ使う。返事の形は G0004 と同じ (頼んだ番地 a を返す)。

本体の ROM を USB で読み出すための版。Build 系列・汎用版 (G 系列) とは別。フォルダーは `rNNNN/`、像は `R01678145_romdump_rNNNN.bin`、
VERSION 画面は **Version 113D** + Build NNNN (+ 作った日時)。

作り方: `local/venv/bin/python tools/custom/sc8850_build_custom.py local/builds/romdump/rNNNN --build N --romdump --splash local/firmware/splash/splash_user2.png --splash-ms 2000 --lsp`
(`--romdump` は tools/custom/sc8850_mods.py の `patches(..., romdump=True)`: tools/custom/sc8850_usbflash.py の振り分けに命令 16 を足し、本体 tools/custom/sc8850_romdump.py を入れる)

## 読めるもの
| ROM | 大きさ | 読み方 | 照らす像 |
|---|---|---|---|
| 内蔵ブート ROM (SH7016、R01783490) | 64 KiB | CPU のバス 0x000000 | paths.ROMS/R01783490.bin |
| データ ROM (R01561945) | 2 MiB | CPU のバス 0xd00000 | paths.ROMS/R01561945.bin |
| 波形 ROM (R01891445 + R01891456) | 32 MiB | XP の波形 ROM の窓 (ページ 0x3920、バンク 0x3922、0x3c00-0x3fff、読み戻し 0x3910) | local/rom/decoded/sc8850_wave.bin (並べ替え解除後) |

プログラム ROM (このファーム自身) は純正アップデーターにあるので読まない。USB のサブ MCU (M37640) の内蔵 ROM は SH から読めない
(サブ MCU の 32 KiB は起動のたびに SH が送るプログラムで、プログラム ROM 0x50674 にある)。

## 使い方 (PC 側)
```
local/venv/bin/python tools/firmware/sc8850_romdump_recv.py probe
local/venv/bin/python tools/firmware/sc8850_romdump_recv.py dump boot local/rom/hwdump/R01783490_hw.bin
local/venv/bin/python tools/firmware/sc8850_romdump_recv.py dump data local/rom/hwdump/R01561945_hw.bin
local/venv/bin/python tools/firmware/sc8850_romdump_recv.py dump wave local/rom/hwdump/sc8850_wave_hw.bin [--xp 1] [--delay D]
```
背面スイッチ USB、Part A。PC 側は local/bin/midistream (tools/hwtest/midistream.swift) を起動したまま、256 KiB (1024 通) ずつ頼んで和と番号を確かめ、欠けは頼み直す。
途中で止めても `OUT.bin.done` から続く。最後に手元の像と照らして「一致」か「不一致 N B」。

## 一覧
- **R0001** (2026-10-18、返事に頼んだ番地 a を足して作り直し) = Build 0069 + 吸い出しの命令 30 10。Build 0069 との差は 7 ページ 1840 B (版・日時、吸い出しの本体 0x2d2600〜、usbflash の振り分けが 16 B 伸びて後ろがずれる、検査和)。
  エミュで確認: 内蔵 ROM・データ ROM・波形 ROM (XP0 / XP1、待ち 0 / 8) の 5 か所が像と一致、32 KiB の dump が一致、吸い出しの後も STATUS の返事が普段どおり。
  エミュの速さ 16 KiB / 0.33 s (約 49 KB/s、全部で約 12 分)。
  **実機 (2026-10-18)**: Build 0069 から USB で書き込み (再起動後に返事がなく、電源の入れ直しで戻った、HASH 全ページ一致)。probe で波形の窓のバンクの MiB が
  下位 2 ビットと分かり道具を直した (待ち 0 / 8 / 64 とも同じ、XP0 / XP1 とも同じ)。dump: 内蔵ブート ROM 1.9 s、データ ROM 40 s、波形 ROM 770 s (約 44 KB/s)、**3 つとも手元の像と全量一致**
- **R0002** (2026-10-18) = Build 0077 + 速くした吸い出し。(USB で書き込み、16 s で自動の再起動、HASH 全ページ一致)。
  速くしたところ: (1) 1 バイト送るたびに次の通を少しずつ作る (作るのと送るのを重ねる)、(2) 本体を SH7016 の内蔵 RAM 0xfffff374〜 (servram の写しの場所) へ写して動かす。
  入口で割り込みを止め、その場所を DRAM 0x1077000 へ退避し、出口で戻す (エミュで前後の 326 語の一致を確認)、(3) PC 側は 1 回に 1024 通 (前は 64 通) を頼む。
  エミュ: 1 通 4.50 → 2.84 ms (1 バイト約 189 ステート、サブ MCU の受け取りの限度 170 にほぼ届いた)。1024 通を続けても落ちない。
  **実機**: データ ROM 2 MiB 28 s (前 40 s)、波形 ROM 32 MiB **465 s (前 770 s、約 70 KiB/s)**、どちらも手元の像と全量一致。
  偽の本体 (dist_fake_sc8850、CoreMIDI の仮想ポート) は 1024 通ずつだと Mac の受け取りが途中で止まる (64 通ずつなら通る)。実機では起きない
- **R0003** (2026-10-19) = R0002 + USB の VID:PID を汎用版と同じ Roland の 0582:0003 に (開発版もそろえた、sc8850_mods.py)。
  実機: USB で書き込み 15 s (自動の再起動)、Mac で 0582:0003 と見え、HASH・吸い出しとも普段どおり。Linux では USB の MIDI が使えなくなる (汎用版と同じ)
- 配る道具 (G0004 の Python 版と、exe と同じ C) の --dump を R0002 の実機で: 4 つとも約 8 分 7 秒、既知の中身と一致

## 実機で見ること (R0001)
1. Build 0069 から USB で書き込み: `local/venv/bin/python tools/firmware/sc8850_usbflash_send.py send local/builds/romdump/r0001/R01678145_romdump_r0001.bin`、前後で `hash`
2. `probe`: boot / data が「一致」なら直接の読み出しは正しい。波形の窓は純正の SC-8850 のファームが使わない (エミュの XP の模型は JV 系のファームの使い方から) ので、
   ここが本題。XP0 / XP1 × 待ち 0 / 8 / 64 × 4 か所が「一致」か。「上下逆で一致」ならバイトの順、「像の … の頭と同じ」ならバンクの割り当てが違う (wave_addr を直す)。
   どれも不一致なら窓の読み方 (読み戻しまでの時間、0x3908 の設定) から考え直す
3. 一致したら dump boot / data / wave。波形は 32 MiB で 12 分以上
4. 戻す: `sc8850_usbflash_send.py send local/builds/build69/R01678145_custom_b0069.bin`

## 注意
- 命令の間は割り込みを止めるので音・表示は止まる (吸い出し専用)。郵便箱が約 0x40000 回空かなければ打ち切って戻る (e = 1)
- 波形の窓のバンクとページは読み終えると 0 に戻す (純正は起動から書かない、エミュで確認)
- DRAM 0x1076000-0x1076420 は usbflash の STAGE の末尾。吸い出しの後に書き換えるなら BEGIN からやり直す (send は必ず BEGIN から始める)
