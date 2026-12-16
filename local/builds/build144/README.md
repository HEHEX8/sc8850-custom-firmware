# Build 0144 (= Build 0143 + XG のドラムのアタックと上げる向きのカットオフを効かせない) — 2026-10-23 実機に入れた

作り方: `local/venv/bin/python tools/custom/sc8850_build_custom.py local/builds/build144 --build 144 --splash local/firmware/splash/splash_user2.png --splash-ms 2000 --lsp`
解析記録 第 112 回。データ ROM d0003 と組む。

- XG のドラムの鍵ごとの設定 (NRPN 14〜17 / SysEx 3n rr 0B〜0F、sc8850_xgextra.py) を MU1000 の効き方に合わせた (0140〜0144 のまとめ):
  カットオフは下げる向きだけ 0.75 倍 (上げる向きは MU1000 で変わらない)、レゾナンスは減衰の向きに直して 1/2、アタックは効かせない
  (MU1000 はキック A40 / A20・スネア A96 で 0.0 dB)、ディケイは 1/4 (向きは 0137 で直した)
- 実機 (drum_nrpn_hw.py、DANCE のキット PC 24): 鍵 30 の C0 R0 で MU1000 −1.1 / 8850 0139 +11.5 → 0144 −0.1 dB。DANCE の区間で波高率 MU1000 4.9 / 0139 10.4 / 0144 4.6、
  帯域の差 |中央| 0134 2.2 → 0144 1.5 dB、ドラムのパートの差 −1.1 dB。BAN2 / 千本桜は 0134 とほぼ同じ
- エミュの検査 emu_fx_fuzz.py: 問題 0
