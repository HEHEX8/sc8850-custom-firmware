# local/songs — 試験に使う曲 (SMF) と元の音源

2026-10-23 に、プロジェクトの外にあった曲をここへ写した (元は消していない)。道具からは `paths.SONGS`
(tools/common/paths.py) か、local/ の下のスクリプトなら `R + '/local/songs/…'` で指す。
古い記録 (docs/解析記録.md ほか) に出てくる元の場所は、下の表で読み替える。
NAS (/Volumes/SSD_E) はバックアップ先なので、NAS にある曲 (YAMAHA MIDI の千本桜ほか、xg_hw/rec.py・song_dual.py) はここへ写さず NAS から読む。

| ここ | 元の場所 | 使う所 |
|---|---|---|
| `YamahaCurrent/` | ~/Downloads/YamahaCurrent | XG の SMF 107 曲。XG の校正 (local/analysis/xg_hw/corpus_parts.py、results/ の path はここからの相対) |
| `touhou-midi-collection-06.03.2023/` | ~/Downloads/touhou-midi-collection-06.03.2023 | Plastic Mind (xg_hw/rec.py・song_dual.py)、ブラック MIDI の Bad Apple (実機検証キュー)、Night of Nights |
| `jks_main/` | ~/Downloads/jks_main | 遅れの確かめ (latency_tuning/hw_verify/verify.py)、jks_bigraw |
| `WYED-M_k/` | ~/Downloads/WYED-M_k | 遅れの確かめ (verify.py)、wyed_od2_limitcycle |
| `only my railgun -- fripSide.MID` | ~/Desktop | XG の校正 (rec.py・song_dual.py の railgun) |
| `arrange/` | ~/Downloads (flac・ナイト・オブ・ナイツ)、~/Claude/BADAPPLE_8850/work/ref/msgs_nc31610.mid | local/arrange/ のアレンジの元 (Bad Apple のアルバム音源と MSGS の SMF、Night of Knights) |
