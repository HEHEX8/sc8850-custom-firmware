# 汎用版 G0008 の確かめ (2026-12-19)

結果は local/builds/generic/g0008/README.md。
- work/roms_g8・roms_b179・roms_g7: エミュの像のフォルダー (プログラムだけ差し替え、データ ROM は gd0001)
- work/check_*.txt: 回帰の確かめ (tools/custom/sc8850_build_check.py) の 0179 → G0008、G0007 → G0008
- work/emu_*sr*.txt: SERV の 1 巡 (local/analysis/serv_room/servrate_n.py emu) の純正・G0007・0179・G0008
- hw/: 実機 G0008 の負荷の曲の録音 (段の間隔 = SERV の 1 巡、tools/hwtest/sc8850_hwtest_servrate.py analyze)
