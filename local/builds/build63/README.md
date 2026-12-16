# SC-8850 カスタム・ファームウェア Build 0063 (Build 0061 + DS → Delay・Cho → Delay・Keyboard Multi)

2026-10-09 に USB で書き込み、実機で確認 (local/hwtest/build63/sweep/、解析記録 第 91 回)。
作り方: `local/venv/bin/python tools/custom/sc8850_build_custom.py local/builds/build63 --build 63 --splash local/firmware/splash/splash_user2.png --splash-ms 2000 --lsp`

## きっかけ
Build 0061 の実機の全 65 種 × 刺激 0〜11 (780 回、local/hwtest/build61/sweep/results.txt): **772 回が完全な 0**。残りは DS → Delay 1 回 (250 ms 周期)、
Cho → Delay 5 回 (250 ms 周期)、Keyboard Multi 2 回 (100 ms 周期)。どれも GTR Multi 3 と同じ「遅延の帰還の直流カットが 0 より下で止まり、ERAM の刻みの模様が回る」形

## 変更 (LSP_HAND に 36 と 61 を追加、32 は DS_DELAY に)
- DS → Delay (プログラム 32): 帰還の直流カット (状態 ring[08]、0x0a1、y は ring[76]) に「y が負なら状態 +2」。末尾の空き `76,08,A,f6,fa,fe,101,fd`
- Cho → Delay (プログラム 36): 入口の直流カット (状態 ring[07]) に「状態が負なら +2」、帰還の直流カット (状態 ring[09]、0x092、y は ring[76]) に「y が負なら状態 +1」。
  末尾の空き `07,07,A,cb,cf,d3,d6,d2;76,09,A,d7,db,df,e2,de,1`
- Keyboard Multi (プログラム 61): 帰還の直流カット (状態 ring[0d]、0x161) は状態が負にならず y (作業セル ring[75] だけ) が負。末尾に空きがないので、
  空きの 0x167 で B (= y) を使っていない ring[44] に写し、次のパスの初め (0x0a〜0x15) で ring[45] の符号から ring[0e] を +1 (lsp_signfix.py に EXTRA を足した)

## 確認
- 実機: 3 種 × 刺激 0〜11 の 36 回すべて完全な 0 (Build 0061 は 8 回残り)
- エミュ: 3 種とも 12 / 12。鳴っている間の Build 0061 との差: DS → Delay −66.8 dB、Cho → Delay −66.5 dB、Keyboard Multi −43.1 dB
  (Keyboard Multi の差は信号に比例して 1 % 程度。補正で状態がわずかに動き、遅延の ERAM の 16 ビット浮動小数点の丸めが変わるためと見ている。未確認)
