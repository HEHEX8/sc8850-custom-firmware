# Build 0130 (= Build 0129 + プログラム・チェンジでの CC7 の倍率の掛け直し、遅い音色の倍率、Flanger 系と ENS DETUNE の Chorus) — 2026-10-22 実機に入れた

作り方: `local/venv/bin/python tools/custom/sc8850_build_custom.py local/builds/build130 --build 130 --splash local/firmware/splash/splash_user2.png --splash-ms 2000 --lsp`
解析記録 第 112 回。データ ROM d0003 と組む。

- XG モードのプログラム・チェンジのあと、覚えた CC7 x 新しい音色の倍率を書き直す (sc8850_xgvol.py の pc)。XG On で覚えた値を 100 に
- 倍率の表 (local/definitions/xg_cc7_scale.json) に遅い音色を足して 539 音色
- XG の FLANGER1〜3 の遅れを Chorus と同じ式で (0129 までは約 24 ms、いまは約 7.5 ms)、ENS DETUNE を測った値で (local/definitions/xg_chorus_calib.json)
- 実機: PC と CC7 の順番によらず同じ大きさ。Chorus 14 種類の d_min・速さ・揺れは MU1000 の値に近く、大きさは Flanger 以外 ±0.1 dB
- エミュの検査 emu_fx_fuzz.py: 問題 0
