# データ ROM の XG 版 (xg1 / xg2 / xg3、番号 d0001〜) — d0001 を 2026-10-21 実機に入れた

- **gd0001** (2026-12-16、汎用版): d0003 と同じ中身で、版の欄を汎用版の印 **112A** (プログラム ROM の汎用版 113A に合わせる)、番号を汎用版だけの通し番号 0001 にしたもの。
  作り方 `local/venv/bin/python tools/custom/sc8850_xgdata.py --generic` (番号は今ある gdNNNN の最大 + 1)。d0003 との違いは 0x1fffd3〜0x1fffff の 20 バイト (版の欄と検査和) だけ。
  SHA-256 933e0d75a81a5ae333ad4a194f5b02aff2e84019c5305d57583fac96124b81c1。G0007 の配布で当てるのはこれ (G0006 の配布は d0003 のまま)。実機には未書き込み

- **番号** (2026-10-21〜): 中身の版とは別の通し番号 dNNNN (0001 から 10 進、版の欄に BCD で入る)。`tools/custom/sc8850_xgdata.py` を引数なしで流すと、
  今ある dNNNN の最大 + 1 で sc8850_data_dNNNN.bin を作る。**d0001** = xg3 と同じ中身 (2026-10-21 実機に入れた)。

- **xg3** (sc8850_data_xg3.bin): xg2 と同じ中身に、版の欄 (末尾 0x1fffd0〜: 版 112C、番号 0003、作った時刻 2026-10-21 21:25:59) を入れたもの。
  道具は作るたびに版の欄を入れる (番号は名前の xgN か --build、時刻は今)。**実機: Build 0107 の USB 書き換えで入れた (42.7 秒、2 MiB 全量一致)**。
  書き方: `local/venv/bin/python tools/firmware/sc8850_usbflash_send.py send local/builds/xgdata/sc8850_data_xgN.bin --device data` (Build 0107 以降)。
  純正に戻すときは同じ命令で local/rom/stock/sc8850_data.bin を送る

- **xg2** (sc8850_data_xg2.bin、updater_xg2/、updater_skipff_xg2/): Build 0105 以降と組む版。下の「データ ROM だけでは届かなかったもの」の
  LSB 64 / 65 と MSB 126 を、プログラム側 (tools/custom/sc8850_xgbank.py) と合わせて通した。作り方は引数なし、xg1 は --xg1。
  xg1 との違い: LSB 64 / 65 の行を埋める (Roland が置いていた 80 音色はそのまま、20 音色を当て、空きは基本の音色)、
  MSB 126 の行の番号 122 / 123 / 124 に TECHNO / ASIA / ETHNIC (Techno K/S・Hi・Lo、Sakura・China、Small Latin)。純正との差 10,848 バイト、SHA-256 7a04ce23…
  エミュ (Build 0105): 音色 CC 16,384 通り・SysEx・SFX・MSB 126 すべて表どおり、書き換えモードでフラッシュが像と一致。
  xgbank の無い Build と組むと、XG の LSB 64 / 65 はユーザー音色の道で表を読んで別の音色になる。
- **xg1** (以下): どの Build とも組める版。

2026-10-21 作成。ユーザーの話 (2026-10-21): 「音色は Roland なのに XG がちゃんと鳴るって面白そう」。
データ ROM (R01561945、2 MiB) の XG の表 (マップ 9、LSB 119) とキットの表だけを書き換え、MU に近い選ばれ方にしたもの。プログラム ROM はそのまま (どの Build とも組み合わせられる)。

作り方: `local/venv/bin/python tools/custom/sc8850_xgdata.py local/builds/xgdata/sc8850_data_xg1.bin`
確かめ方: `local/venv/bin/python tools/bughunt/sc8850_xgdata_check.py local/builds/xgdata/sc8850_data_xg1.bin` (プログラムは既定で Build 0092、約 1 分)

| ファイル | 中身 |
|---|---|
| sc8850_data_xg1.bin | 像 (2 MiB、最後の語は検査和に直してある)。SHA-256 3d45f960… 純正との差 10,483 バイト |
| updater/ | MIDI アップデーター (erase.mid + p0000〜p0031、全量で約 20 分) |
| updater_skipff/ | 同じもので、224 バイトがすべて FF の通を抜いたもの (空きが 1.4 MB あるので短い) |

## 変えたこと

1. **表に無い XG 音色は基本の音色に落とす** (MU と同じ)。純正は無視して前の音色のまま鳴らしていた。
   無いバンク 79 行を XG LSB 0 の表に向け、あるバンクの空き 4,924 個を基本の音色で埋めた。
2. **MU の XG 音色のうち 8850 に無いものに近い 8850 の音色を当てた** (51 個、local/definitions/xg_fill_choices.txt)。
   MU2000 の一覧 (local/definitions/xg_voices_mu2000.json、MSB 0 で 1,065 音色) と突き合わせて、同じ番号の 8850 の音色から名前と系統で選んだ。耳では未確認。
3. **XG キットを 10 個足し、無い番号は Standard Kit に** (MSB 127): Dark Room / Rock 2 / Analog 2 (TR-808) / Dance / Hip Hop / Jungle / Apogee (TECHNO) / Perigee (TR-909) / Jazz 2 / Brush 2。
   GS のキットを当てたものは鍵 13〜26 の並びが XG と違う (GM の範囲 35〜81 は同じ)。

## エミュの結果 (Build 0092 と組み合わせて)

- 音色: CC と SysEx (08 nn 01-03) で LSB 0〜127 × PC 1〜128 を全部選び、パートの音色の項目がデータ ROM の表どおり (違い 0)。
  純正で選べた音色は 1 つも変わらない。新しく鳴るようになった組み合わせ: CC 12,269、SysEx 15,339。
- キット: PC 1〜128 を CC と SysEx で選び、RAM に写ったキットが表どおり。表どおりでないのは
  CC の PC 121〜128 (プログラム側の決まりで Standard、純正も同じ) と PC 65 / 66 (表に番号が入ったので、プログラムがユーザー・ドラム・セットに回す。SysEx は純正でもそう) だけ。
- 書き換えモード: updater_skipff をエミュの [F3][EDIT][EXIT][MUTE] で流して、フラッシュが像と一致 (下の「書き換え」)。

## データ ROM だけでは届かなかったもの (プログラム側の仕事)

- **LSB 64 / 65 (Other Waves) の 70 音色**: プログラムが msb 64 / 65 の行をユーザー音色に回すので、表に書いても届かない。XG モードのときだけ回さないようにすれば当てられる。
- **表の無い行 (LSB 73〜90 の 9 行)**: プログラム表を置ける空きが、使われない旧形式の表 0 / 1 の 2 枚しかない (表の番号は 1 バイトで、すぐ後ろに選択表とキットがある)。LSB 74 と 77 に使った。
- **MSB 126 のキット** (Techno K/S / Hi / Lo、Sakura、Small Latin、China): プログラムが PC + 119 / 120 で行を引くので、PC 3 以上は行の外 (不具合 #10 の仲間)。
- CC の LSB 101 以上を 0 とみなす決まり、SysEx の MSB 64 がユーザー音色を引く件 (MU は SFX) もプログラム側。

## 書き換え (実機は未試験)

純正のアップデーターにはデータ ROM 用の更新が無いので、壊すと純正では戻せない。戻すには吸い出した純正の像 (local/rom/stock/sc8850_data.bin) から同じ道具でアップデーターを作って流す。
手順はプログラム ROM の DIN 書き換えと同じで、電源投入時に押すのが [F3][EDIT][EXIT][MUTE] (データ ROM の書き換えモード)、MIDI IN 2、背面スイッチ MIDI。

## d0002 (2026-10-22、第 112 回): XG の音色の差し替えと大きさの補い

作り方: `local/venv/bin/python tools/custom/sc8850_xgdata.py --build 2` (段 swaps / levels、表 local/definitions/xg_voice_swaps.json / xg_voice_levels.json、
作り方 local/analysis/xg_calib/voice_levels.py → emu_tones.py → tone_match.py → voice_fit.py)。プログラムは Build 0127 と組む。
- XG の 1065 音色を MU1000 と 8850 で測った (C3 / C5、強さ 100)。8850 の音色の候補 (GS の 4 つのマップの 1612) はエミュで鳴らした
  (エミュと実機の 8850 の大きさの差は中央値 0.03 dB、形の距離 0.58)
- 差し替え: 同じプログラム番号の候補が今の音色より 3 以上近いもの (効果音 PC 113〜128 は外す) を 287 音色 (共有の表の 61 は飛ばした)
- 大きさ: 補う量 = −(8850 − MU1000 − 全音色の中央値 +9.9 dB)。使われない 2 パーシャル音色のレコード (A 組 232 件) に写しを作り音色レベルを変え、
  XG の表を写しへ。補う量の大きい音色から 279 音色 (2 dB 刻み、±12 dB で止める、立ち上がりの遅い 378 音色は外す)
- エミュで: 大きさの釣り合いのずれ 中央 2.59 → 1.56 dB、6 dB を超える音色 157 → 102、形の距離 10.5 → 9.1
- 実機: Ovrdrive +5.4 → −0.6、MuteStlG +14.4 → +2.3、CleanGtr −5.3 → −0.3、Bass&Ld −3.4 → −2.5 dB

## d0003 (2026-10-22、第 112 回): XG のドラム・キットの鍵ごとの差し替えと大きさ

d0002 + 段 drums (表 local/definitions/xg_drum_fit.json、作り方 local/analysis/xg_calib/drum_levels.py → emu_kits.py → kit_fit.py)。
- XG の基本の 9 キット (レコード 68〜76、XG の行だけが使う) の鍵 27〜87 を 2 台で測り、8850 のほかのキット (GS の 68 レコード) で同じ鍵の楽器をエミュで鳴らして、
  今より 3 以上近い楽器に 184 鍵を差し替え (楽器とピッチ)、大きさは鍵のレベルの欄で 355 鍵を補った (2 台の差の中央値 −4.7 dB を除く)
- エミュ: 大きさのずれ 中央 2.04 → 0.32 dB、6 dB を超える鍵 35 → 1、形の距離 15.97 → 13.88。ROM のキットの書き換えは音に届く
- 実機: Standard Kit 2.72 → 0.29 dB、Rock Kit 1.96 → 0.39 dB
- xgdata で足したキット (DanceKit など) は GS のレコードを借りているので、さわっていない
