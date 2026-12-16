# Build 0085 (= Build 0084 + notefix の速い道を組み直す + xgextra の部分音のコピーを速く)

2026-10-21 作成。作り方: `local/venv/bin/python tools/custom/sc8850_build_custom.py local/builds/build85 --build 85 --splash local/firmware/splash/splash_user2.png --splash-ms 2000 --lsp`

## 変更
- tools/custom/sc8850_notefix.py: 入口ごとに一直線 (bra をなくし、よく通る道では分岐が成立しない形)。判定は同じ。
  候補探索の表から 1 音あたり約 150 回呼ばれるので、成立する bt / bf 1 回 (フェッチ 1 行) の差が効く
- tools/custom/sc8850_xgextra.py: PRON の 110 B の部分音のコピー (0x206db4 の 0x840) を、sc8850_resetfast.py の速いコピー (0x2db000) に
- 0084 との違いは 0x200400 (候補探索の表)、0x2d6000、0x2d9100 と、版・日時・検査和だけ

## エミュ (tools/firmware/sc8850_burstbench.py)
| | 奪い取り 32 音 | 60 音 | 空き 32 音 | 60 音 |
|---|---|---|---|---|
| 0084 | 70.8 | 109.7 | 85.1 | 117.4 |
| 0085 | 68.4 | 105.8 | 77.6 | 111.7 |
- 回帰 (sc8850_build_check.py、基準 0084、7 曲): XP の書き込み 32408 件が値も順も一致、例外 0。XG の追加機能の試験 (sc8850_xgextra_check.py) の出力は 0084 と同じ
- #30 (ブラック MIDI で固まる): China Black Music Team の Bad Apple を 25 s 流し、40 s 後の RQ1 に 0084 / 0085 は返事、notefix を外した像は返事なし

## 実機 (2026-10-21、音で測る: 塊のパートは音量 0、塊の 0.3 s 前の D14 の目印を基準に、塊の直後の D16 の目印の立ち上がりまで)
| | 奪い取り 32 音 | 60 音 | 空き 32 音 |
|---|---|---|---|
| 0083 | 75.8 | 122.1 | |
| 0084 | 67.5 | 106.2 | |
| 0085 | 65.5 | 102.9 | 74.5 |
- 書き換えの後の再起動でロゴのまま止まった (既知の形 C、build75 の README)。ユーザーが電源を入れ直して戻った。0084 の書き換えでも中のハブのつなぎ直しが走った
