# Build 0132 (= Build 0131 + CC7 の倍率をドラムのパートに掛けない) — 2026-10-22 実機に入れた

作り方: `local/venv/bin/python tools/custom/sc8850_build_custom.py local/builds/build132 --build 132 --splash local/firmware/splash/splash_user2.png --splash-ms 2000 --lsp`
解析記録 第 112 回。データ ROM d0003 と組む。

- XG モードの CC7 の倍率 (sc8850_xgvol.py の scale) を、パートの +0x14 (ドラム・セットアップ、0 でなければドラム) が 0 でないときは掛けない。
  0128〜0131 は ch10 の PC 16 (Power Kit) に旋律の LSB 0 PC 16 の倍率 78 (−8.6 dB) が掛かっていた (0130 で遅い音色を足したときに表に入った)
- 実機: Power Kit の鍵 36 / 38 が −40.5 / −40.7 → −31.7 / −31.8 dB (Standard Kit −31.6 / −33.3)。BAN2 の 63 / 125 Hz が MU1000 との差 −4.2 / −6.6 → −1.5 / −3.9 dB
- エミュの検査 emu_fx_fuzz.py: 問題 0
