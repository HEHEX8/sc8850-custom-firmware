# Build 0136 (= Build 0135 + NRPN の換算) — 2026-10-23 実機に入れた

作り方: `local/venv/bin/python tools/custom/sc8850_build_custom.py local/builds/build136 --build 136 --splash local/firmware/splash/splash_user2.png --splash-ms 2000 --lsp`
解析記録 第 112 回。データ ROM d0003 と組む。

- XG モードのパートの NRPN 01 20 / 01 21 / 01 66 (Cutoff / Resonance / Release) を、CC74 / CC71 / CC72 と同じ換算の表で直してから純正へ (sc8850_xgnrpn.py)
- XG だけのドラムの NRPN 16 / 17 (Attack / Decay) は 128 − 値 で XG の SysEx に: MU1000 は速さ (大きいほど速い)、8850 の XG のドラムの設定は時間として効く (2 台で逆向きだった)
- 実機 (nrpn_hw.py、MU1000 / 8850): カットオフ 32 で重心 827 / 582 Hz、96 で 3630 / 3519、ドラムのアタック 96 は 2 台とも変化なし (0135 は 8850 だけ −6.8 dB)、
  ドラムのレベル 64 で −12.0 / −11.9 dB、マスター・ボリューム 64 で −12.4 / −12.3 dB。追わないもの: ドラムのディケイで余韻を伸ばす (8850 は波形の長さまで)、パンの大きさの法則
- 書き換えの直後の 1 本目の測定は、前半の試しでプログラム・チェンジが落ちた (2 回)。3 回目からはそろった。書き換え直後は 1 本空回しする
- エミュの検査 emu_fx_fuzz.py: 問題 0
