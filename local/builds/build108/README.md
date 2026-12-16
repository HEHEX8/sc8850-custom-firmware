# Build 0108 (= Build 0107 + 歪み系の Variation は w >= 1 のときだけ挿す) — 2026-10-21 実機に入れた

2026-10-21 作成。作り方: `local/venv/bin/python tools/custom/sc8850_build_custom.py local/builds/build108 --build 108 --splash local/firmware/splash/splash_user2.png --splash-ms 2000 --lsp`
ユーザーの話 (2026-10-21): 千本桜で「やっぱりあれだね。EFX 効きすぎ」。MU1000 の録音と比べて直した (local/analysis/xg_senbon/README.md、解析記録 第 110 回)。

## 0107 からの違い (tools/custom/sc8850_xgbridge.py の DRIVE_MIN)

SYSTEM つなぎの Variation が歪み系 (Overdrive / Distortion、XG の AMP SIMULATOR / DISTORTION / OVERDRIVE、+ DELAY の組み合わせ) のとき、
効きの割合 w = 送り x Return / (127 x 64) が 1 以上 (F >= 64) のときだけ挿す。それより小さいときは挿さない (原音のまま)。
挿すときの Drive は 0106 と同じ (XG の値 x 2w / (1 + w)、XG の値で頭打ち)。Balance / Mix のある種類と、つまみの無い種類 (w >= 0.5) は 0106 と同じ。

## 確かめたこと

- 橋渡しが出す DT1: 千本桜の送り (60 / 60 / 15 / 30) では EFX をどのパートにも挿さない。送り 127 (w 約 1) なら Drive 127 で挿す。Chorus は 0106 と同じ (Balance 43、Level 127)
- エミュの千本桜の ch6〜9: 0105 (挿さない) と同じ音 (MU1000 にいちばん近い)
- 実機: 0107 → 0108 を USB で (33 秒、ハブのつなぎ直し 1 回)。256 ページ一致
