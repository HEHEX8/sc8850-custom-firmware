# SC-8850 カスタム・ファームウェア Build 0041 (Build 0040 + LSP 書き込みコマンド 30 0D)

**2026-10-08 に USB で書き込み** (音の処理は Build 0040 と同じ)。版 113C / Build 0041。
作り方: `local/venv/bin/python tools/custom/sc8850_build_custom.py local/builds/build41 --build 41 --splash local/firmware/splash/splash_user2.png --splash-ms 2000 --lsp`

## 変更 (解析記録 第 86 回)
- USB 書き込み器にコマンド 30 0D (LSPWRITE): LSP のホスト語を純正 0x2711f8 と同じ手順で書く (割り込み禁止、0x5c0003 bit 0 待ち、データ 4 / 3 / 2、番地 1 / 0)。
  番地 0x3fff の語は LSP の設定レジスター (0x5c0006) へ (0x1001 = 止める、0x0001 = 動かす)。
  tools/firmware/sc8850_lspprobe.py が試験用プログラムを入れて、30 0C の読み出しで結果を見る
