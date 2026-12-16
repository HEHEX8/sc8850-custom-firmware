# Build 0135 (= Build 0134 + XG モードの NRPN) — 2026-10-23 作成、実機は束の測定のあとで

作り方: `local/venv/bin/python tools/custom/sc8850_build_custom.py local/builds/build135 --build 135 --splash local/firmware/splash/splash_user2.png --splash-ms 2000 --lsp`
解析記録 第 112 回。データ ROM d0003 と組む。

- **XG On で Rcv NRPN を切らない** (sc8850_xgvol.py の nrpn_m / nrpn_d): 純正の XG On は全パートの Rcv NRPN (+0x39e bit 7) を切るので、XG モードでは
  パートの NRPN (01 08 / 09 / 0A / 20 / 21 / 63 / 64 / 66) もドラムの NRPN (18 / 1A / 1C〜1F) も効かなかった (MU の既定は ON。束の 107 曲中 55 曲が NRPN を使う)。
  XG On のパートごとのループ (GS から 0x20d3de〜、XG 中から 0x21df7e〜) が最後に呼ぶ 0x209f42 / 0x20a0c8 を包み、そのあとでビットを立てる
- **XG だけのドラムの NRPN** (sc8850_xgnrpn.py、0x2dac00〜): 14 Cutoff / 15 Resonance / 16 Attack / 17 Decay / 19 Pitch Fine を、XG の SysEx 3n rr 0B / 0C / 0D /
  0E・0F / 01 にしてパネルの仮の入力へ (NRPN の処理 0x208a28 の表の語 0x2013c4 を差し替え)
- エミュ: XG モードでパートの NRPN 7 種とドラムの NRPN 9 種が効く (カットオフ 0 で重心 2563 → 391 Hz、ドラムのアタック 127 で山 6 → 162 ms など)。emu_fx_fuzz.py 問題 0
