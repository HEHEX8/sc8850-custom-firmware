# LSP 再配置の検討の作業ファイル (docs/LSP再配置ビルド検討.md)

リポジトリの根から実行する (例: `local/venv/bin/python local/analysis/relayout_study/survey.py`)。

- survey.py / slide.py / slide_static.py / sites2.py / slide2.py: 検討の段階の実験 (空きの量、順番を保つずらしの可否)
- 63_both.json: PH / Rotary の入口 + ロータリー部の修正を並べ替えで入れた像 (tools/dsp/lsp_relayout.py --pre ... の出力、program = 語 0x0a〜0x16f)
- 43_R.json → 43_both.json: OD / Rotary の R 入口、その上に L 入口 (--base)
- make_rom.py SRC.bin OUTDIR n=像.json ...: 改造ビルドの像の再配置済み LSP プログラム集で n 番だけ差し替え、エミュ用の ROM フォルダーを作る
- emucmp.py / emucmp2.py: エミュの生出力を、純正 + XPTRACE_LSP_FIXCELLS と比べる (長さを揃えること)
- ccvar.py: lsp_sim で、係数の組を変えながら「純正 + 理想の修正」と比べる
