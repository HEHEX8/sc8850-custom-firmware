# Build 0153 (= Build 0152 + 上限は GS・GM1 だけ、上限のとき規格の表示を反転) — 2026-12-15、エミュで確認、2026-12-16 に実機へ書き込んで確認

作り方: `local/venv/bin/python tools/custom/sc8850_build_custom.py local/builds/build153 --build 153 --splash local/firmware/splash/splash_user2.png --splash-ms 2000 --lsp`
解析記録 第 117 回。データ ROM d0003 と組む。0152 との違いは 680 バイト。

- ユーザーの仕様 (2026-12-15):
  - 「このオーバーライドは GS はもちろん、GM でも有効。XG では効かない (下位機種の実際の挙動が不明なため)」
  - 「GM2 は 8850 からの対応だったと思うから、これも効かないように」
  - 「全体オーバーライドが入っているときは、メイン画面の規格表示を反転させる (今は ALL に入らないと見た目で分からない)」
- 0152 の振る舞い (エミュ、local/analysis/mapcap_ext/test_modes.py): GS と GM1 では効いた。XG では効かなかった (XG の音色の選び方は TONE MAP-0 を通らない)。
  GM2 は、CC#32 = 0 を送った曲だけ効いた (GM2 System On で LSB の欄が 122 になり、これは 5 以上なので素通り。CC#32 = 0 で欄が 0 に戻ると TONE MAP-0 = 上限が使われた)
- 変えたこと (tools/custom/sc8850_mapcap.py):
  - effmap (鳴らすマップを決める) と dispmap (表示のマップ) は、XG (0x1052ca0 ≠ 0) と GM2 (パートの構造体の先頭 +0x429 = 0x7f。sc8850_modedisp.py と同じ判定) では
    上限をかけない: LSB の欄が 0 なら 8850 マップ (TONE MAP-0 を使わない)、ほかはそのまま
  - modedraw: 演奏画面の左上の規格の表示 (sc8850_modedisp.py) の代わり。同じ文字を描き、上限が効いているとき (A01 の TONE MAP-0 が 1〜3 で、GS か GM1) は
    3 文字 × 7 行を反転する。modedisp の 3 つの踏み台の呼び先を modedraw に (sc8850_modedisp.ROUTINE_TARGET、sc8850_mods.py で指定)。汎用版は今までどおり
  - 30 11 の命令そのものは 0152 と同じ (曲の側の 40 4x 01 も今までどおり欄を書く。XG / GM2 では欄があっても使わない)
- エミュ:
  - 音 (test_modes.py): GS・GM1 は上限 55 と上限なしで差 1.8〜5.5 dB、GS の SC-55 マップとは −56〜−75 dB で一致。XG は上限 55 と上限なしが完全に同じ (−240 dB)。
    GM2 は −40〜−67 dB (音量で 0.01 dB、鳴り始めから約 12 ms 後からのわずかな時間のずれ。上限の効き目ではない。0152 の GM2 にも同じような差があった)、ドラムは完全に同じ
  - 液晶 (test_lcd.py): GS + 上限 55、GM1 + 上限 88Pro で反転。上限なし、上限 55 → 8850 に戻したとき、GM2 + 上限 55、XG + 上限 55 では反転しない
  - 命令 (test_cmd.py): 問い合わせ・v = 1 / 4・範囲外・ポート B・GS リセット後、どれも 0152 と同じ。音の効き目は −61.5 dB で一致
- 実機 (2026-12-16、0152 から 16 ページ・732 バイト、21.8 s、256 ページ一致、flash_153.log):
  - 音 (local/analysis/mapcap_ext/hw_modes.py、曲は CC#32 = 0 / PC 0): GS・GM1 は上限 55 と上限なしで 0.4 dB の差、上限 55 は SC-55 マップ (GS、CC#32 = 1) と
    −56 / −46.5 dB で一致。GM2・XG は上限 55 と上限なしが −72.5 / −70.9 dB (同じ音)
  - 液晶 (hw_lcd.py、フレームバッファーを peek で読む): GS + 上限 55・GM1 + 上限 88Pro で反転、GS + 上限なし・GM2 + 上限 55・XG + 上限 55 では反転しない。エミュと同じ形
- 送る道具: `local/venv/bin/python tools/hwtest/sc8850_mapset.py 55` (引数なしで問い合わせ)
