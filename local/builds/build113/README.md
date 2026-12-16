# Build 0113 (= Build 0112 + Reverb の校正を正しい録音で作り直し)

2026-10-22 作成。作り方: `local/venv/bin/python tools/custom/sc8850_build_custom.py local/builds/build113 --build 113 --splash local/firmware/splash/splash_user2.png --splash-ms 2000 --lsp`
解析記録 第 112 回、local/analysis/xg_calib/README.md。

0112 の校正の目標 (MU1000 の RT60) は、ffmpeg の録音がサンプルを落として約 2 割短く出ていた。録音を local/bin/audiorec に替えて
12 種類と P1 を測り直し (results/rev_types_b0112_aq.json、rev_p1_b0112_aq.json)、表 local/definitions/xg_reverb_calib.json を作り直した
(rev_fit.py に --mut と、Time の閉ループの補正を足した)。改造のコードは 0112 と同じ。

- 種類の Time: HALL1 49 → 68、HALL2 71 → 85、ROOM1 12 → 16、PLATE 88 → 93 など。TUNNEL は Plate → Hall2 Time 100
- P1 の表: MU1000 の P1 50 は Hall1 4.1 秒 (前の目標 3.5 秒)。8850 の Time の頭打ち (#13) で 3.7 秒ほどまで
- エミュの検査 emu_fx_fuzz.py: 問題 0
