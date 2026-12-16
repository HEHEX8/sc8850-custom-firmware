# SC-8850 カスタム・ファームウェア Build 0066 (Build 0065 + SCRX の USB0 への旗をまとめる)

2026-10-10 作成、同日 USB で書き込み、**実機で確認** (local/hwtest/build66/、解析記録 第 95 回)。Build 0064 / 0065 は書き込まずにこれへ。
作り方: `local/venv/bin/python tools/custom/sc8850_build_custom.py local/builds/build66 --build 66 --splash local/firmware/splash/splash_user2.png --splash-ms 2000 --lsp`
書き込み: Build 0063 から USB の差分書き換え (`tools/firmware/sc8850_usbflash_send.py send`)。

## 変更 (tools/custom/sc8850_usbout.py に追加)
- 0x25a954 の旗の呼び出し (リテラル 0x25aa00、usbfast の FLAG_STUB の前に入る): SCRX のスタック (0x107f400〜0x107f600) の上で USB0 の 0x1000 を立てようとしたら数えるだけ。
  16 個目で立てる。SCRX の待ち 0x28c0 (リテラル 0x25a6c4) の前に、数えたものがあれば立てる。数は DRAM 0x1063b40 の 1 バイト
- これで SCRX が 1 回に移した返事を、USB のタスクがまとめて送る (Build 0065 の送信の輪)

## エミュの送信割り込みの模型 (local/xptrace/submcu_txedge.patch)
- 今の模型は「キュー 5 の出力のリングに何かあれば割り込みを掛ける」。サブ MCU は SH の RAM を見られないので、実機ではあり得ない
- XPTRACE_USBTXEDGE=1 で「SH が書いたバイトを受け取って IBF が下がったら 1 回」(MBI の IBF0 出力の立ち下がり) に。純正・Build 0063 もこの模型でバルク・ダンプが同じ
- 旗をまとめる効果はこの模型でだけ出る

## 確認 (エミュ)
- 回帰: Build 0065 を基準に XP の書き込み 32408 / 32408 が同じ順、3 曲の帯域差 0.027 dB 以内、例外なし
- バルク・ダンプ ALL 332 通が両方の模型で純正とバイト単位で同じ。USB 書き換えの HASH 16 ブロックと STATUS、メーターの送り出しも両方の模型で正常
- 一般の出力 (バルク・ダンプ中の 1 パケットの費用、ダンプを作る分を含む):
  | | 今の模型 | IBF の立ち下がりの模型 |
  |---|---|---|
  | Build 0063 | 6,858 | 8,459 |
  | Build 0065 | 6,253 | 6,201 |
  | Build 0066 | 6,604 | 4,896 |
- Bad Apple Short v7: オフ 92.59 % (改造なし 92.56 %)、メーター 20 Hz 93.54 % (新しい模型 93.39 %)。探りのノートの遅れの中央・90 %・最大は改造なしと同じ (2.0 / 5.1 / 40.6 ms)。
  新しい模型のメーター 20 Hz だけ 99 % 値が 22.9 → 24.1 ms

## 実機で見ること (実機検証キュー 19)
- 最初に `sc8850_usbflash_send.py hash` (送信の経路を替えた)。RQ1 の返事、バルク・ダンプ、メーター・回数
