# Build 0133 (= Build 0132 + 遅い音色の CC7 の倍率を実機の 2 台で閉ループ) — 2026-10-22 実機に入れた

作り方: `local/venv/bin/python tools/custom/sc8850_build_custom.py local/builds/build133 --build 133 --splash local/firmware/splash/splash_user2.png --splash-ms 2000 --lsp`
解析記録 第 112 回。データ ROM d0003 と組む。

- 遅い音色 380 と速い音色の基準 59 を、2.0 秒の音 (音全体のエネルギー) で 2 台で測り (local/analysis/xg_calib/slow_hw.py)、基準の差の中央値 (−2.67 dB) を除いた残りが 1 dB 以上の 188 音色の倍率を直した。表は 590 音色
- 実機: 同じ 120 音色で残りのずれ 中央 0.92 → 0.26 dB、1 dB 以上 57 → 11
- 曲 (30 秒目から 40 秒): 波高率 (MU1000 / 0129 / 0133) DANCE 5.0 / 4.9 / 3.8、BAN2 3.5 / 3.4 / 4.5、千本桜 2.7 / 2.8 / 3.1。音色 1 つずつはそろったが曲の強弱の幅は 0129 より離れた (調べ中)
- エミュの検査 emu_fx_fuzz.py: 問題 0
