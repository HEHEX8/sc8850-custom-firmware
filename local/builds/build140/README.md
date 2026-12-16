# Build 0140 (= Build 0139 + XG のドラムのレゾナンスの向き、カットオフ 1/2) — 2026-10-23 実機に入れた (途中の版)
作り方: `local/venv/bin/python tools/custom/sc8850_build_custom.py local/builds/build140 --build 140 --splash local/firmware/splash/splash_user2.png --splash-ms 2000 --lsp`
- 0139 で DANCE のドラムが 7 dB 大きく、250 Hz が +16 dB になった件。XG のドラムのレゾナンス (NRPN 15 / SysEx 3n rr 0C) を部分音の +0x30 に (値 − 64) のまま
  足していたが、+0x30 は減衰 (大きいほど共振が弱い、64 = 自動の表) で向きが逆だった (レゾナンス 0 で最大の共振。鍵 30 の C0 R0 で 8850 +11.5 dB / MU1000 −1.1 dB)。
  減衰 − (値 − 64) / 2 に。カットオフは 1/2 (第 69 回からの sc8850_xgextra.py の不具合)
