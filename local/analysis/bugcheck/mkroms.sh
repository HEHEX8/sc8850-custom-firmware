#!/bin/sh
# 改造版の像から、エミュの像のフォルダー (プログラムだけ差し替え、ほかは純正へのリンク) を作る。
#   sh local/analysis/bugcheck/mkroms.sh 154   → local/analysis/calib_tva/work/roms154
cd "$(dirname "$0")/../../.." || exit 1
N=$1; R=$PWD/local/analysis/calib_tva/work/roms$N
mkdir -p "$R"
for f in sc8850_boot.bin sc8850_data.bin sc8850_wave.bin sc8850_wave_chip1.bin sc8850_wave_chip2.bin; do ln -sf "$PWD/local/rom/stock/$f" "$R/$f"; done
cp "local/builds/build$N/R01678145_custom_b0$N.bin" "$R/sc8850_program.bin" && echo "$R"
