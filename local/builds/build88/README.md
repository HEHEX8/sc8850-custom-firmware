# Build 0088 (= Build 0087 + ASGN のスタックの余裕を広げる)

2026-10-21 作成。作り方: `local/venv/bin/python tools/custom/sc8850_build_custom.py local/builds/build88 --build 88 --splash local/firmware/splash/splash_user2.png --splash-ms 2000 --lsp`

## 変更 (tools/custom/sc8850_stackfit.py の code_end)
- 0087 で servram の内蔵 RAM の像が 1108 B (枠 1180 B) に縮んだので、ASGN のスタックの下の端 (番兵 3) を像の実際の終わり 0xfffff7c8 に下げる:
  ASGN 404 → 476 B。PRON 288 B / SERV 304 B はそのまま。0087 との違いは番兵の表の 2 B と、版・日時・検査和だけ

## なぜ
- 43 曲 (local/hwtest の試験曲 27 + 東方の MIDI 集から 16、各 90 s) で、使われ方の最大は ASGN 332 / PRON 212 / SERV 224 B。0087 では ASGN の余裕が 68 B だった
- 標本の SP で分けると、割り込みなしの最深は ASGN 280 / PRON 144 / SERV 152 B、割り込みの処理が 50〜70 B 足す (割り込みは今のタスクのスタックに積まれる)。
  いちばん深い所に割り込みと RTOS の切り替えが重なっても ASGN が収まるように広げた (純正は 1 本 432 B)

## エミュ
- 0087 と同じ速さ (塊 32 音 60.1 ms)。回帰 (基準 0087): XP の書き込み一致、例外 0、3 曲で音もまったく同じ。ブラック MIDI で固まらない
- スタック (Secret God Matara、90 s): ASGN 332 / 476 B (余裕 140)、PRON 208 / 288、SERV 220 / 304

## 実機 (2026-10-21 2:00 ごろ)
- 0087 から USB で書き換え: 書き込みの後の再起動で答えなくなり、中のハブのつなぎ直し (recover) でも戻らず、Mac から SC-8850 の USB のポートが消えた。
  既知の形 C (書き換え後の再起動でロゴのまま止まる) とみられる。**電源の入れ直しが要る** (ユーザーが朝に)。入れ直したら `sc8850_usbflash_send.py hash` で中身を確かめる
- エミュで同じ手順の書き換え (local/analysis/latency_tuning/emuflash.py: BEGIN / STORE / STATUS / COMMIT を 50 ms おき) を流すと、フラッシュは 0088 と完全に一致し、
  ウォッチドッグの再起動のあと RQ1 に答える → 像の問題ではない
- 入れ直しても起動しなければ、DIN のアップデーター (local/builds/build87/updater_skipff) で 0087 に戻す
