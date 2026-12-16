# Build 0083 (= Build 0082 + OD1 / OD2・Distortion の EQ の補正を 2 倍に)

2026-10-21 作成。作り方: `local/venv/bin/python tools/custom/sc8850_build_custom.py local/builds/build83 --build 83 --splash local/firmware/splash/splash_user2.png --splash-ms 2000 --lsp`

## 直したもの
- WYED-M_k.mid を 0:56 / 1:17 で一時停止すると、R に 2 kHz の矩形波 (−94.6 dBFS) が残り続ける (実機の 0082。純正はエミュで −48 dBFS の直流が残る)
- 原因と調べ方は local/analysis/wyed_od2_limitcycle/README.md。OD2 の 97 Hz の EQ の状態 (ring[50]) が「負なら +4」では 0 をまたげず、
  −124 付近で周期 16 のリミット・サイクルに入る
- 直し方: 同じ補正をもう 1 組 (実質 +8)。OD1 / OD2 は ring[50] と ring[25]、Distortion は ring[25] (tools/custom/lsp_blockfix.py の hand42 / hand4)
- 0082 との違いは LSP のプログラムの置き場 (0x2a29xx / 0x2a2axx / 0x2abdxx) と、版・日時・検査和だけ

## エミュ
- 無音試験 (Distortion / OD1 / OD2、刺激 12 通り): すべて完全な 0 (0082 と同じ)。曲の 0:56 の一時停止の再現も 0
- 演奏中: 帯域ごとの音量の違いは 0082 と最大 0.12 dB

## 実機 (2026-10-21)
- USB で書き込み 14.1 s、全 256 ページ一致
- 0082 で再現した 1:17 の一時停止 (rms R 71、セル 50 が −128〜−121) を、0083 で同じく止めて 10 s 完全な 0
