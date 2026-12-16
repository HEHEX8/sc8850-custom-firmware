# SC-8850 汎用版の改造ファームウェア G0001 (Build 0067 − 専用ソフト向けの実装)

2026-10-12 作成 (画面 Version 113A、Build 0001、10/12/2026 22:47:05)。**実機未試験**。
作り方: `local/venv/bin/python tools/custom/sc8850_build_custom.py local/builds/generic/g0001 --build 1 --generic --splash local/firmware/splash/splash_user2.png --splash-ms 2000 --lsp`

## 中身
Build 0067 から、8850SEQ 用のメーター・回数の出力 (30 0E / 0F) と、解析の道具用の命令 (BENCH、DIAG と起動計時、診断リセット、PEEK / POKE、LSP の読み書き) を抜いた。
USB の書き換えは BEGIN / STORE / STATUS / HASH / COMMIT の 5 命令だけ残した (書き込み部の RAM のコードは 0067 と同じ)。詳細は [../README.md](../README.md)。

## 確認 (エミュ)
- 組み立て道具の変更で既存系列が変わらないこと: Build 0067 を `--when 2026-10-10T22:26:55` で作り直し、バイト単位で同一
- Build 0067 との違い: 9 ページ (0x220000 日時と版、0x274000 / 0x276000 フックのリテラル、0x2a1000 版表示、0x2d7000 メーター出力、0x2dc000 書き換えの振り分け、
  0x2dd000 / 0x2de000 BENCH・DIAG、0x2ff000 検査和)。リテラル 4 つは Build 0063 / 純正と同じ値
- 回帰検査 (基準 Build 0067、tools/custom/sc8850_build_check.py): XP の書き込み 32408 / 32408 が同じ順、例外なし。10 曲の帯域差は 0.10 dB 以内
  (64CH_DEMO 0.089、XG_BRIDGE 0.023、HOCKET64 0.100、ほか 0.021 以下)。余韻の最後の 1 秒の最大値も 0067 と同じ
- USB (Part A) の命令: STATUS・HASH (32 ページ、像の page_hash と一致)・BEGIN / STORE / STATUS の段取り (数と和が送った側と一致) が 0067 と同じ返事。
  外した命令 30 05 / 06 / 07 / 0A〜0F は返事なしで何もしない (0067 は 30 07 で再起動する)。その後の GS の RQ1 にも正常に返る
- MIDI アップデーター (updater/) を復号すると像と一致

## 実機で見ること
- Build 0067 から USB の差分書き換え (`sc8850_usbflash_send.py send local/builds/generic/g0001/R01678145_generic_g0001.bin`、9 ページ・5.4 KB、ブロック 2 / 7 / 10 / 13 / 15)。
  書き込み後に `hash` で 256 ページ一致
- VERSION 画面が 113A / 0001 / 10/12/2026 22:47:05
- 音が出ること、RQ1 の返事、GS リセット直後の RQ1 が約 41 ms (0067 と同じ)
- Build 系列へ戻すときも USB の差分書き換え (例: build67 の像を send)
