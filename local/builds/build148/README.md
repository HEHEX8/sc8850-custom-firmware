# Build 0148 (= Build 0147 + ALL 画面に入ったとき今のマップの段に ▶ を出す) — 2026-10-25、エミュで確認、88emuPlayer に入れた、実機は 2026-12-15 に 0151 として書き込み (パネルでの動きは未確認)

作り方: `local/venv/bin/python tools/custom/sc8850_build_custom.py local/builds/build148 --build 148 --splash local/firmware/splash/splash_user2.png --splash-ms 2000 --lsp`
解析記録 第 113 回。データ ROM d0003 と組む。

- マップの印は液晶の右端の ▶ (行 28 / 35 / 42 / 49 = 8850 / 88Pro / 88 / 55)。純正は ALL 画面に入るたびにカーソル (0x105f1ba) を 0 にして ▶ を消し、
  INST MAP の 1 回目で必ず 8850 にして全パートへ入れていた (55 にしてから入り直して 1 回押すと 8850 に戻る)
- ALL 画面に入る処理 0x28939a を呼ぶ 17 か所の pool 語を新しい処理に向け、カーソルをパート 1 の TONE MAP-0 にする (tools/custom/sc8850_mapcap.py の allenter)。
  入った直後に今の指定の段に ▶ が出て、押すと次の段 (8850 → 88Pro → 88 → 55 → 8850) へ進む
- エミュ: 入る → 押す 4 回 → 抜ける → 入り直す → 押す → 抜けて入り直す で ▶ が 8850 / 88Pro / 88 / 55 / 8850 / (パート画面) / 8850 / 88Pro / 88Pro。
  0147 のマップの頭打ちも旋律で同じ結果。sc8850_build_check.py (基準 0147、3 曲) 差なし
- 見ていないこと: 実機
