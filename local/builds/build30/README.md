# SC-8850 カスタム・ファームウェア Build 0030 (Build 0029 + 不具合 #29 の修正)

**実機では未試験**。版 113C / Build 0030 / 10/07/2026 23:22:28。起動画像は local/firmware/splash/splash_user2.png (2 秒)。
作り方 (同じ像を作り直すときだけ `--when 2026-10-07T23:22:28`): `local/venv/bin/python tools/custom/sc8850_build_custom.py local/builds/build30 --build 30 --splash local/firmware/splash/splash_user2.png --splash-ms 2000 --lsp`
md5 02c71364b7b847d1ee39f6ee3431f661 (アップデーターを復号して像と一致)

## 変更 (解析記録 第 70 回の追記、tools/custom/sc8850_bugfix2.py)
- **#29 M.Tune と U.INST の [DEC]+[INC] 送信** (取説 p.136 に載っているのに何も出ない。2026-10-07 に実機で確定):
  パネルの送信は「項目の番地の RQ1 を作って本体自身の入力に投げ、その返事の DT1 を外へ出す」作り (組み立て 0x274324、バッファー *(0x1054328))。
  M.Tune の番地 0C 10 00 と U.INST の 40 4x 30-37 は RQ1 に答えない番地なので何も出なかった。組み立ての呼び出し (プール 0x2730b8) を stub に向け、
  - M.Tune: RQ1 を GS のマスター・チューン 40 00 00 (4 バイト) 向けに書き換える (パネルの M.Tune が変えるのはこの値)。返事 40 00 00 = 00 04 0x 0y が外へ出る
  - U.INST: 値を 0x296d52 で読み (SubNum は番地のパート・ニブルとポートから戻す)、項目自身の番地で DT1 を作って出力キュー 2 に投げる (GS の返送 0x21cb4c と同じ)

Build 0029 との像の差: 0x2730b8 (組み立ての呼び出し)、stub 0x2da09e〜0x2da1bf、ビルド番号、末尾の日時

## エミュレーターでの確認 (2026-10-07)
- M.Tune: 既定 40 00 00 = 00 04 00 00、5 段上げて 00 04 01 03。U.INST: 項目 1 を 3 回上げて 40 41 31 = 43、項目 2 を 2 回下げて 40 41 37 = 3E、パート 2 で 40 42 31。Master Level / Reverb Send は今までどおり
- tools/bughunt/sc8850_send_check.py (全画面の全項目): 0029 との違いは U.INST の 8 項目と M.Tune が出るようになったことだけ (U.INST は値も検査で一致。M.Tune は検査の表が 0C 10 00 で持つため「番地が表にない」と出るのは想定どおり)
- tools/custom/sc8850_build_check.py (基準 Build 0029、8 曲): 書き込み 32408 / 32408 同じ、例外 0。XG の追加機能の検査 ALL OK、DIN 起動・Hisoutensoku 全曲で例外 0

## 実機で見ること
1. Build 0030 を書き込み、エディット・オールの M.Tune と U.INST のタブで [DEC]+[INC]: 40 00 00 (4 バイト) と 40 4x 3y が出ること (こちらで記録する)
2. Build 0029 と同じに動くこと
