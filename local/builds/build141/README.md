# Build 0141 (= Build 0140 + XG のドラムのカットオフ 0.75 倍) — 2026-10-23 実機に入れた (途中の版)
作り方: `local/venv/bin/python tools/custom/sc8850_build_custom.py local/builds/build141 --build 141 --splash local/firmware/splash/splash_user2.png --splash-ms 2000 --lsp`
- 1/2 では鍵によって弱すぎ (鍵 30 C0 で 8 kHz −21 / MU1000 −36 dB)、1 倍では強すぎ (鍵 35 C33 で −33 / −15) → 0.75 倍。DANCE の波高率が 2.5 (MU1000 4.9) に下がった
