# Build 0112 (= Build 0108 + XG の Reverb を MU1000 に合わせる) — 2026-10-22 実機に入れた

2026-10-22 作成。作り方: `local/venv/bin/python tools/custom/sc8850_build_custom.py local/builds/build112 --build 112 --splash local/firmware/splash/splash_user2.png --splash-ms 2000 --lsp`
ユーザーの話 (2026-10-21): 「MU1000 を基準に SC-8850 の XG エフェクト各種を校正してみる」。解析記録 第 111 回、local/analysis/xg_calib/README.md。

0108 からの違い: tools/custom/sc8850_xgrev.py (校正の表 local/definitions/xg_reverb_calib.json) と、橋渡しの XG On の初期化 (倍率と Return を 64)。
- 種類の表 0x201a90 の Character / Time を MU1000 の既定に合うものに
- P1 (Reverb Time) を Character x P1 の表で Time に (Plate の行は MU1000 の PLATE の曲線)
- 種類ごとの大きさの倍率: 種類を選ぶときと Return のときに Level = Return x 倍率 / 64

途中の版: 0109 (最初の表)、0110 (3 回の中央値で作り直し)、**0109 / 0110 は P1 を受けると固まる** (0x21e254 の pool 語を潰していた)、
0111 (それを直した版)、0112 (Plate の P1 の行を直した版)。どれもエミュの検査 local/analysis/xg_calib/emu_fx_fuzz.py は 0111 から通る。

実機 (MU1000 と同時に測った): 12 種類の RT60 は MU1000 の 0.83〜1.08 倍、大きさの差 −1.4〜+1.3 dB、P1 0〜50 は ±15 % ほど。起動・Identity・ノートは正常
