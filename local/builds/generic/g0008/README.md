# G0008 (汎用版、Build 0179 から) — 2026-12-19、エミュで確認、実機へ書き込んで確認

作り方: `local/venv/bin/python tools/custom/sc8850_build_custom.py local/builds/generic/g0008 --build 8 --generic --lsp`
(起動画面は既定の local/firmware/splash/splash_generic.pbm、版表示 113A。組むデータ ROM は G0007 と同じ local/builds/xgdata/sc8850_data_gd0001.bin)

## 方針の変更 (ユーザー、2026-12-19)
液晶ビットマップの表示を汎用版にも入れる (「応答性良くなったしこの機会に入れよう」)。あわせて、開発版で入れてきたことを汎用版に落とし込む。
開発版だけに残すのは次のものだけ (tools/custom/sc8850_mods.py の `patches` の `not generic`):
- 専用ソフト向け: メーター出力 (30 0E / 0F、8850SEQ)、解析の命令 (BENCH・DIAG・PEEK / POKE・LSP の読み書き)、ALL の上限の外からの切り替え (30 11)
- 開発機の配線が前提: 起動の時間切れと立ち上げ直し (sc8850_bootretry.py)、書き換えのあとの自動の再起動 (汎用版は完了の画面を出して止まる。電源の入れ直し)
- 試しのまま既定で入れていないもの (MODS_RAMSWAP、MODS_SLOT2RAM)

## G0007 からの違い (Build 0157〜0179 の分)
- 液晶ビットマップの表示 (sc8850_bitmapfx.py): 差分・即時表示 20 1n / 21 / 22、圧縮 (0157)、生の行 23 / 24 と USB の近道・液晶へ直に (0177)、
  全面反転・その場で解く印 (0178)、組み立て場所 MSGBUF を sendlend の表から外す修正 (0179。G0007 の sendlend と重ならないよう最初から 0x107a800)
- F1 + F4 で液晶を止める (sc8850_lcdoff.py、0158)
- SERV の 1 巡を詰める (sc8850_servtight.py、0159〜0166)、液晶の写し・メーターのレベル・メーターのループ・1 ビットの絵の描画を速く
  (lcdfast / levelfast / meterloop / blitfast、0167〜0170)、TCB の並べ替え (tcbmove、0172)、比べずに書く棒 (playmeter の fast)
- USB の転送中・吸い出し中・書き換えの画面 (sc8850_xferscreen.py、sc8850_usbflash.py の screen、0174〜0176)。書き込み部は完了の画面で止まる形

## エミュ (local/analysis/generic_g8/work、データ ROM gd0001)
- 回帰 (sc8850_build_check.py): 0179 と比べて XP の書き込み 32408 / 32408 で順も同じ、3 曲の帯域差 0.042 dB 以下、例外 0。
  G0007 と比べても 32408 / 32408 で同じ、帯域差 0.088 dB 以下
- 映像 (local/analysis/video_fps/emu_fps.py): 全面の書き直し 20.7 fps、反転の市松 59.3 fps、Bad Apple 29.7 fps (0179 と同じ)
- 離鍵のぶつ切り (local/analysis/release_cut): 映像 1 コマ / 20 コマの後の曲で 0 (0178 の不具合は入っていない)
- 書き換えの画面 (local/analysis/flashscreen/emu_screen.py、G0008 → G0007): 転送中の画面と棒、COMMIT の後の進み具合、完了の画面 (違うドット 0)。書いた後のフラッシュは G0007 と同じ
- 開発版 0179 を組み直すと、組んだ時刻の欄と検査和のほかは同じバイト (汎用版の変更は開発版に影響しない)
- usbflash.present は G0008 の書き込み部を見分ける (配布の道具の USB の書き換えに使える)

## 実機 (2026-12-19、0179 から USB で 59 通・9120 バイト、24.5 s、256 ページ一致、local/analysis/latency_tuning/hw_verify/flash_179toG0008.log)
- 書き込みは 0179 の書き込み部が行ったので自動で再起動した。verify.py where は G0008
- BENCH (30 05) は答えない (0 / 64、抜けている)
- 離鍵のぶつ切りの確かめ (local/analysis/release_cut/hwtry.sh): 起動直後・反転の市松 60 fps の後・Bad Apple 60 fps の後とも 0
- 同じ曲の録音を 0179 と比べて帯域ごとの差 0.04 dB 以下
- 映像の出方は液晶を撮る手段がないので、目で見てもらう
- 0179 へ戻すには、USB で書いた後に電源を入れ直す (汎用版の書き込み部は完了の画面で止まる)

## 重さ (開発版だけの処理を抜いた分、2026-12-19)
- エミュ (servrate_n.py emu、負荷の区間の SERV の 1 巡の中央 ms): 1 / 2 / 4 / 8 パートで 0179 が 10.00 / 14.91 / 28.00 / 28.00、
  G0008 が 10.00 / 14.94 / 28.02 / 28.00。違いは測りの揺れの内。開発版だけの常駐処理 (メーター出力の MAIN の刻みのフックと USB の待ちのフック) は、
  メーター出力を頼まれていない間はほとんど何もしないため
- 実機 G0008 (液晶は点けたまま、段の間隔の中央 ms、local/analysis/generic_g8/hw): 2 パート 15.3 / 15.4、4 パート 28.6 / 28.6、8 パート 28.6 / 28.5。
  手元にある実機の値は 0173 (15.5〜15.6、29.9〜30.3、29.3〜30.3) まで。0179 は実機で測っていないので、G0008 との差はまだ言えない

## 配布物 (2026-12-19)
- 作り方: `local/venv/bin/python tools/custom/sc8850_dist.py local/builds/generic/g0008/R01678145_generic_g0008.bin local/dist/g0008 --name G0008 --data local/builds/xgdata/sc8850_data_gd0001.bin --exe --mac --check local/firmware/stock_updater --sfx local/firmware/stock_updater_sfx/SC8850_MIDI.exe`
  (Python 版・Mac 版、純正のフォルダーと自己解凍ファイルの両方から作り直して、アップデーター 17 本と像がすべて一致)
- USB の更新の差分 (置き場 76,000 B に入るか): G0004 42,332 B、G0005 39,192 B、G0006 25,402 B、G0007 19,068 B。どれも入る
- 配布の道具の直し: DIN の版の確かめの上限を版の名前から (G0007 の道具は Build 7 で決め打ちだった)。
  **この道具より新しい改造版 (113A で Build が大きい) を見つけたら、書き戻すかを聞く** (既定はいいえ。ユーザー 2026-12-19。純正の版の話ではない)。
  試し: Python 版は疑似の本体 (local/analysis/dist_ui/fake_probe.py newer) でいいえ → 何もせず終わる、はい → 書き戻しへ。
  Mac 版の DIN: 113A/0009 → 書き戻すかを聞く、113A/0008・0113/0029 → シリアル No. へ、113A/0010x・113C/0179 → 中止。C 版の USB の分かれ道は組めることだけ
- 内蔵 ROM と一致する新しいバイト 1177 は G0007 の配布と同じ部分 (増えていない)
- tools/custom/sc8850_bitmapfx.py の作る道具に `--mixed` (生の行と反転を混ぜた形)。参照の復号で最後のコマと一致
- SERV の 1 巡の純正比 (エミュ、servrate_n、中央 ms): 2 パート 純正 25.6 / G0007 19.3 / G0008 14.9、4 パート 45.8 / 34.9 / 28.0、8 パート 45.8 / 34.9 / 28.0
  (純正は純正のデータ ROM、ほかは gd0001)
- 説明書 local/dist/g0008/README.md、リリースの説明 local/dist/g0008/release_notes.md、zip は local/dist/SC8850_G0008.zip

## 公開 (2026-12-19)
- 公開の倉庫 https://github.com/HEHEX8/sc8850-custom-firmware に `make_public.py` の写しを 1 コミット (dab873e) で載せた。離鍵の調べの市販曲 (release_cut の .mid / .txt) は外した
- リリース g0008 (Latest) に SC8850_G0008.zip (378,577 バイト、SHA-256 4f3b42dd…bd40) を上げた。落として手元と一致。説明は local/dist/g0008/release_notes.md
