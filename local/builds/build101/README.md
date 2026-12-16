# Build 0101 (= Build 0100 + USB のサブ MCU の OBE 割り込みの速い道) — 実機未試験。**エミュでは効果も正しさも確かめられない**

2026-10-21 作成。作り方: `local/venv/bin/python tools/custom/sc8850_build_custom.py local/builds/build101 --build 101 --splash local/firmware/splash/splash_user2.png --splash-ms 2000 --lsp`
ユーザーの判断 (2026-10-21): 危険な道 (サブ MCU のプログラムに手を入れる) を選んだ。

## なぜ
USB の MIDI は、サブ MCU (M37640) が 4 バイトのパケットを 1 バイトずつ DBB1 に置き、SH が読むたびに OBE 割り込み (0x0cdb) が次を置く。
実機の間隔はパケットの前 41 µs、パケットの中 13 µs (第 75 回)。塊 33 通で約 2.6 ms、USB0 はこの間ずっと待っていて ASGN は動けない。
0x0cdb は C で書かれていて、2〜4 バイト目でも A / X / Y と $a0 $a1 $a4 $a5 を積み下ろし、仕事は 6 命令ほど。

## 変更 (tools/custom/sc8850_obefast.py、サブ MCU の像の 0x3000- の 62 B とベクター 0x74)
OBE のベクターを 0x3000 へ。A だけを積み、OBF ($4d の bit 0) が立っていれば戻る、事象のリングを送っている ($bd の bit 7) か $bc が 1〜3 以外なら
A を戻して元の 0x0cdb へ跳ぶ。$bc = 1〜3 は元と同じ順に ($bc を進める → 状態 $4d = ($4d & 0x0b) + 0x50 → データ $4c) 書いて RTI。
パケットの 1 バイト目 (USB の FIFO から組み立てる) は元のまま。

## 確かめたこと
- エミュのサブ MCU は命令を実行しない模型 (受け渡しの間隔は実機の値の定数) なので、エミュでは何も変わらない (起動は 0100 と同じ)
- tools/custom/sc8850_obefast.py の小さな M740 の模擬で、元の 0x0cdb と速い道を 15 通りの状態から走らせ、$4c / $4d / $bc への書き込みの順と値、
  A / X / Y、スタックが一致。元へ回す 3 通りは、レジスターとスタックが入口のまま 0x0cdb へ跳ぶ
- 0100 との違いは、版・日時・検査和と、プログラムのフラッシュ 0x2506e8 (ベクター) / 0x253674- (62 B) だけ

## 見込み
バイトの間 13 µs → 7 µs 前後 (割り込みの出入りが大半になる)。1 パケット約 20 µs、塊 33 通で約 0.7 ms (和音 32 音の約 1.5 %)。

## 実機で確かめること (失敗したら)
1. 書き換えのあと USB が使えるか (SysEx の返事、ノート)。使えなければ DIN のライブ更新 (背面スイッチ MIDI) で 0100 に戻す
2. local/analysis/latency_tuning/hw_b92/run_chord.sh で和音の遅れを測る。BENCH の rx / gap (tools/firmware/sc8850_bench.py hw --rx / --gap) で
   受け渡しの間隔を測り、効いていればエミュの UsbReadBusy (335 ステート = 13 µs) を直す

## 実機 (2026-10-21、local/analysis/latency_tuning/hw_verify/README.md)
書き換え・再起動・USB・ノート・起動の記録は正常。遅れと BENCH は hw_verify/README.md の表。
