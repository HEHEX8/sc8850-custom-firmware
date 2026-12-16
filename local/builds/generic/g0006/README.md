# SC-8850 汎用版の改造ファームウェア G0006 (G0005 + XG の再生を MU1000 に合わせる校正)

2026-10-23 作成 (Build 0146 から専用の機能を抜いたもの、画面 Version 113A、Build 0006)。配布物は local/dist/g0006/ (sc8850_g0006.py、.exe、_mac、README.md)。
**データ ROM の差分と組む** (d0003、配る道具の `--data` で、利用者が吸い出したデータ ROM に当てて USB で書く)。
作り方: `local/venv/bin/python tools/custom/sc8850_build_custom.py local/builds/generic/g0006 --build 6 --generic --lsp`、
`local/venv/bin/python tools/custom/sc8850_dist.py local/builds/generic/g0006/R01678145_generic_g0006.bin local/dist/g0006 --name G0006 --data local/builds/xgdata/sc8850_data_d0003.bin --exe --mac --check local/firmware/stock_updater --sfx local/firmware/stock_updater_sfx/SC8850_MIDI.exe`
ユーザーの方針 (2026-10-23): 「最終的な結論が出たらそれを汎用版にも落とし込む。データ ROM は吸い出した後にできるバイナリ (普通純正) からパッチを当てて書き込む」

## G0005 からの変更 (解析記録 第 110〜112 回、Build 0105〜0146)
- XG のエフェクトを MU1000 に合わせた: Reverb の種類ごとの長さと大きさ、Chorus の 14 種類 (Flanger の遅れ、入力をステレオで扱う種類も)、Variation の各種類、CC94 の送り
- XG の音色・ドラム・キットの選び方 (MSB 64 / 126 など)、XG の音色ごとの大きさ (CC7 に音色ごとの倍率、プログラム・チェンジでも掛け直す。ドラムのパートには掛けない)
- XG モードの CC71 / CC72 / CC74 と NRPN 01 20 / 21 / 66 の効き方を MU1000 に合わせた換算
- **XG On で Rcv NRPN を切らない** (純正は XG モードで NRPN がひとつも効かなかった)、XG だけのドラムの NRPN (14〜17 / 19)、ドラムの鍵ごとのカットオフ・レゾナンス・アタック・ディケイを MU1000 の効き方に (0137〜0144)
- **外からの GS の SysEx で XG を抜けない** (抜けるのは GS リセットとシステム・モードの切り替えだけ)
- **XG の表示メッセージ** (Display Letter / Display Bitmap) を液晶に
- **UTIL > INIT に Initialize XG** (Build 0146)
- 抜いたもの (Build 系列だけ): 起動画面、メーター出力、診断の命令 (G0005 と同じ)

## 確かめたこと
- エミュ: emu_fx_fuzz.py 問題 0、外からの GS の DT1 で XG のまま (GS リセット・システム・モードでだけ抜ける)、XG の文字と 16×16 の絵、XG モードの NRPN
- 実機: XG の部分は同じ中身の Build 0146 で確かめた (G0006 そのものは書き込んでいない。汎用版の書き込み部は自分で再起動しないので、開発版へ戻すのに電源の入れ直しが要るため)
- データ ROM の書き換え (`--data`): 試しの配布物で、Python 版・Mac 版とも、純正に戻した実機のデータ ROM へ d0003 を書いて 512 ページ一致 (2026-10-23)。exe は同じ C のソースで、Windows の実機では未確認
- 配布物: 純正のフォルダー・自己解凍の両方から、アップデーター 17 本 (全部 / --skip-ff) と像が同じ (Python・Mac 版)
- 像の SHA-256 2a4d729d19ce78241c91ef0e6e4d4125df30bd35038c95e3dd4b5a69a5f68ea9
