# Build 0115 (= Build 0113 + XG の Chorus を MU1000 に合わせる) — 2026-10-22 実機に入れた

2026-10-22 作成。作り方: `local/venv/bin/python tools/custom/sc8850_build_custom.py local/builds/build115 --build 115 --splash local/firmware/splash/splash_user2.png --splash-ms 2000 --lsp`
解析記録 第 112 回、local/analysis/xg_calib/README.md。途中の版 0114 (倍率の閉ループの前)。

0113 からの違い: tools/custom/sc8850_xgcho.py (表 local/definitions/xg_chorus_calib.json、作り方 cho_fit.py) と、橋渡しの変更
(Chorus の P1〜P4 を表引きの換算に、XG On の GS リセットのあとに呼び口 XGON_POST)。置き場は 0x2df400〜0x2dfe00
(0x2e0000 から先は本体の設定の保存場所なので使わない)。
- 種類を選ぶと、種類ごとの Delay / Rate / Depth / Feedback を GS の DT1 で入れ、Level = Return x 種類の倍率 / 64 (純正は Level が 64 に戻っていた)
- P1〜P4 は系統 (Chorus / Celeste / Flanger / その他) ごとの表で GS の値に (橋渡しは値をそのまま写していて、Feedback 64 = 0 が強い Feedback になっていた)
- XG On のあとは CHORUS1 (純正は GS の Chorus3 のまま)

実機 (MU1000 と同じ物差し): CHORUS1 / CHORUS2 / SYMPHONIC / PHASER1 の遅れ・LFO・揺れは MU1000 と数 % 以内、14 種類の大きさの差 ±0.4 dB、
CHORUS1 で P1 / P2 / P4 を動かしても遅れ 0.3 ms・LFO 1 %・揺れ 0.4 ms 以内。
推定のまま: 入力をステレオで扱う種類 (CHORUS4 / CELESTE4 / FLANGER1〜3 / ENS DETUNE) は MU1000 で測れず、XG の既定から換算。
Flanger 系は GS の Flanger の型の Delay のまま、大きさは CHORUS1 を目標にした。エミュの検査 emu_fx_fuzz.py: 問題 0。
