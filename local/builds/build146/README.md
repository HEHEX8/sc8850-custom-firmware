# Build 0146 (= Build 0145 + UTIL > INIT に Initialize XG) — 2026-10-23 実機に入れた

作り方: `local/venv/bin/python tools/custom/sc8850_build_custom.py local/builds/build146 --build 146 --splash local/firmware/splash/splash_user2.png --splash-ms 2000 --lsp`
解析記録 第 112 回。データ ROM d0003 と組む。

- UTIL > INIT の一覧に「Initialize XG」(5 番目) を足した (tools/custom/sc8850_xginit.py)。選んで [ENTER] →「Initialize Sure?」→ [ENTER] で「XG Initializing...」を 1 秒出し、
  XG System On をパネルの仮の入力に送る (外から XG System On を受けたときと同じ道)。ほかの 4 項目は純正のまま
- 一覧の文字列の表 (初期値つきデータ、ROM 0x29d508 → RAM 0x10600b0) は後ろに空きがないので、5 語 + 0 の表をフラッシュに置き、表を読む 3 か所の pool 語を向けた。
  実行 0x2920c0 は番号 4 以上で無限ループに入るので、番号を取る pool 語 0x292154 を差し替えて 4 を先に受ける
- エミュ: 一覧に 5 行 (純正と同じ行の間)、確認の画面、XG モードに入る、Initialize All / GS もこれまでどおり。emu_fx_fuzz.py 問題 0
- 実機: ユーザーが動作を確かめた (2026-10-23)
