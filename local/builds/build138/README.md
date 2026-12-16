# Build 0138 (= Build 0137 + XG の SMF 100 曲のパートで詰めた CC7 の倍率) — 2026-10-23 実機に入れた

作り方: `local/venv/bin/python tools/custom/sc8850_build_custom.py local/builds/build138 --build 138 --splash local/firmware/splash/splash_user2.png --splash-ms 2000 --lsp`
解析記録 第 112 回。データ ROM d0003 と組む。

- ユーザーの XG の SMF (~/Downloads/YamahaCurrent、SoundEffects を除く 107 曲、パートのある 100 曲) を、曲ごとに旋律のパートがいちばん多く鳴る 12 秒で、
  全体とパート 1 つずつを 2 台で鳴らした (local/analysis/xg_hw/corpus_parts.py、0136 で 3 時間)。曲ごとにパートの差の中央値を基準にし、
  音色ごとに曲をまたいだ中央値で 84 音色の倍率を直した (corpus_fit.py。193 音色、|差| 中央 1.50 dB)
- 実機 (直した音色を多く含む 30 曲、239 パート): MU1000 とのずれ |差| 中央 2.40 → 1.30 dB、平均 3.15 → 2.21、2 dB 以上 135 → 88、4 dB 以上 72 → 45
- エミュの検査 emu_fx_fuzz.py: 問題 0
