# Build 0155 (= Build 0154 + 改造の不具合 #44 / #45 の修正) — 2026-12-16、エミュで確認、実機へ書き込んで確認

作り方: `local/venv/bin/python tools/custom/sc8850_build_custom.py local/builds/build155 --build 155 --splash local/firmware/splash/splash_user2.png --splash-ms 2000 --lsp`
データ ROM d0003 と組む。0154 との違いは 8 ページ・934 バイト。ユーザーの依頼 (2026-12-16): 「#44 も直す」。

## 修正
- **#44 改造どうしの RAM の重なり**: XG のドラムの拡張表 (sc8850_xgextra.py / xgbridge.py の XTRA_DRUM、0x1010c00〜0x1012c00、8 組 × 128 鍵 × 8 B) の中に、
  XG の文字表示 (sc8850_xgdisp.py、0x1012000〜0x1012114) と XG のドラムの NRPN (sc8850_xgnrpn.py、0x1012100〜0x101211c) の作業 RAM があった
  (xgdisp と xgnrpn どうしも 0x1012100〜0x1012114 で重なる)。作業 RAM を 0x1007000 (xgdisp) と 0x1007200 (xgnrpn) へ移した。
  0x1005000〜0x100efff はどの改造も使わない (0x1006000〜 は #42 の控え)。DRAG64 の頭 25 秒のあとも 0x1006504〜0x100f000 は 0 のまま
- **#45 XG のドラムの拡張を引く表がずれる** (#44 を確かめていて見つけた): 書く側 (3n rr 0B〜0F / 01、ドラムの NRPN) は 3n の n = セットアップの番号を表の番号に
  するのに、引く側 (xgextra のノート・オンの処理) は (パートの +0x0e >> 1) & 7 にしていた。セットアップ 1 (A の Drum2) が表 0、2・3 が表 1、4・5 が表 2 … を引き、
  A の Drum1 以外では、拡張 (Pitch Fine / Cutoff / Resonance / EG) が違うパートに効いていた。+0x0e & 7 に直した。
  0154 までは表 4〜7 を誰も引かなかったので、#44 の書き換えは音に出なかった。#45 を直すと表 5 (ポート C の Drum2) が使われるので、両方を直した

## エミュ (local/analysis/calib_tva/work/roms155)
- b44_ram.py (新): 文字表示とドラムの NRPN のあと、表の中で変わるのは NRPN の正しい効き目の 1 バイト (0x1010d21) だけ (0154 は 110 バイト、0x1012000〜0x101211b)
- b44_ram.py lcd: XG の文字表示 (HELLO SC-8850) と 16×16 の絵の液晶は 0154 と同じ
- b45_setup.py (新): 3n rr 01 (鍵 38 の Pitch Fine) は、セットアップ n のパートにだけ効く (A10 = 30、A01 の Drum2 = 31、B10 = 32、C10 = 34)。
  0154 は A01 の Drum2 が 30、B10 が 31、C10 が 32 で変わった
- 対照 (0155 の作業 RAM だけ古い番地に戻した像、work/b44/): ポート C の Drum2 の鍵 25 / 32 / 33 / 34 の音が、文字表示と NRPN のあとに変わる (+1.7〜−4.8 dB)。0155 は変わらない
- 回帰 (sc8850_build_check.py、基準 0154): XP の書き込み 32380 / 32380 同じ順・同じ値、XG の曲 8 本と GS の曲 3 本の帯域差 0.055 dB 以下

## 実機 (2026-12-16、0154 から 8 ページ・934 バイト、18.9 s、256 ページ一致、local/analysis/latency_tuning/hw_verify/flash_155.log)
- b4445_hw.py (新、work/b4445_result_b155_hw.txt): #45 は、どのパートもセットアップの番号と同じ n の 3n rr 01 でだけ変わる (−0.9 dB、ほかは −240 dB)。
  #44 は、ポート C の Drum2 の鍵 32 / 33 / 34 が文字表示と NRPN の前後で −240 / −99.4 / −240 dB (同じ音)
