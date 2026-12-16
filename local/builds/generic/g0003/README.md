# SC-8850 汎用版の改造ファームウェア G0003 (G0002 + USB の番号を Roland の 0582:0003 に)

2026-10-12 作成 (画面 Version 113A、Build 0003、10/12/2026 23:24:16)。**実機未試験**。配布物は local/dist/g0003/ (sc8850_g0003.py、sc8850_g0003.exe、README.md)。
作り方: `local/venv/bin/python tools/custom/sc8850_build_custom.py local/builds/generic/g0003 --build 3 --generic --lsp`

## 中身
G0002 の USB の VID:PID を 1209:0008 (pid.codes の試験用、配布には使えない) から純正と同じ Roland の 0582:0003 に戻した (tools/custom/sc8850_usbmidi.py の GENERIC_VID_PID)。
構成はクラス準拠のまま (0 = AudioControl、1 = MIDIStreaming)。正式な PID はソースの公開が条件で、中身が ROM 由来ばかりのため公開できない (2026-10-12、ユーザー)。
- Linux では USB の MIDI が使えない (snd-usb-audio の 0582:0003 の決め打ちがインターフェイス 2 を探す)。ユーザーの判断で Linux は考えない
- Windows で Roland のドライバーが入っていると、番号の一致でそちらが選ばれる。配布の説明書で外すよう書いた

## 確認
- G0002 との違い: サブ MCU のデバイス・ディスクリプターの VID / PID の 3 バイト (0x2516ab〜0x2516ad) と、日時・版の表示・検査和だけ
- ディスクリプターの検査 (`sc8850_usbmidi.py --check`): 問題なし (Linux の注記だけ)
- 配布物: 純正アップデーターから作ったアップデーター 17 本 (全部 / --skip-ff) と像がビルドのものと同じ。exe は KERNEL32 / SHELL32 だけ、版 5.1
- エミュの回帰検査はしていない (違いは USB の列挙にしか効かず、エミュではサブ MCU の列挙を試せない)

## 実機で見ること
- Mac で 6 ポートが出て、音と SysEx が通ること (番号を戻したので、純正の Roland の番号で Mac が標準のドライバーを使うかの確認を兼ねる)
- Windows 10 / 11 で同じ (Roland のドライバーなし)。Windows での exe の試験は Windows試験.md
- 起動画面が純正のロゴだけ、VERSION 画面が 113A / 0003
