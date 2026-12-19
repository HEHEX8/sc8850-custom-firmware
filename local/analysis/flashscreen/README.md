# USB の書き換え・転送・吸い出しの画面の確かめ (2026-12-19、Build 0174〜0176)

改造は tools/custom/sc8850_flashscreen.py (書き換え中・完了・失敗の 3 枚)、tools/custom/sc8850_xferscreen.py (転送中・吸い出し中)、
tools/custom/sc8850_usbflash.py の screen。各版の結果は local/builds/build174〜176/README.md。

- emu_screen.py: エミュで USB の書き換え (OLD → NEW) を流し、転送中と COMMIT の後の液晶を時間ごとに取り出して 3 枚の画面と比べる
- emu_xfer.py: 転送を途中でやめたら 3 秒で元の画面へ戻るか、吸い出しの命令で吸い出しの画面が出るか
- emu_fail.py: 失敗の画面 (データ ROM の 1 ブロックを書かせて合わない形にする)
- emu_trace.py: COMMIT の後 0.3 秒の命令の記録から、書き込み部と内蔵 ROM の液晶の関数が何回動いたか
- preview/: 3 枚の画面と吸い出しの画面の絵
