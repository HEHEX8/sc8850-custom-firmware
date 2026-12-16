# Build 0080 (= Build 0079 + 8850SEQ のメーター・回数の命令で固まるのを直す)

2026-10-19 作成。作り方: `local/venv/bin/python tools/custom/sc8850_build_custom.py local/builds/build80 --build 80 --splash local/firmware/splash/splash_user2.png --splash-ms 2000 --lsp`

## 直したもの
- 8850SEQ で実機の再生を始めると本体が応答しなくなった (Build 0079)。再生の始めに送るメーター (45 30 0E) と回数 (45 30 0F) で固まる
- 原因: メーター出力 (tools/custom/sc8850_meterout.py) が、返事を送るのに usbflash の振り分けの rbeg・send を呼ぶ。その番地を
  吸い出しの命令 16 を足す前の振り分け (`UFL.build()`) から取っていた。Build 0079 から命令 16 が Build 系列にいつも入り、
  振り分けが 16 バイト後ろへずれた (rbeg 0x2dc27a → 0x2dc28a、send 0x2dc2d0 → 0x2dc2e0) ので、命令の途中へ飛んでいた
- 直し方: sc8850_meterout.image_patches に romdump を渡し、像と同じ形で組んだ振り分けのラベルを使う。像の振り分けと一致するかの検査も足した
- 0079 との違いは 0x2d7480 / 0x2d7484 の 2 つの番地と、版・日時・検査和だけ
- 影響: 30 0E / 30 0F を使う Build 0079 だけ (汎用版 G 系列はメーター出力を入れないので関係なし。R0001〜R0003 も同じずれを持つ (像で確認)。Build 0077・0078 は正しい)

## 実機 (2026-10-19)
- USB で書き込み 15 s、全ページ一致
- 30 0F・30 0E にそれぞれ返事 (30 7F 0F / 30 7F 0E)、その後も RQ1 に答える (0079 では同じ 3 通で固まった)
- `seqtool play BadApple_SC-8850_v3.mid --raw --module --counts --stop-first --ask-at-start --meters --until 15` が最後まで通り、その後も応答
