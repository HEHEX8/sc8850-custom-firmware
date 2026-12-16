# 改造ビルド置き場

一覧・現状・作り方は [docs/改造ビルド.md](../../docs/改造ビルド.md)。

- `build19/` 〜 `build22/`: 現役 (次に書き込む候補は build22)
- `archive/`: Build 0002〜0018 と計測用 build13diag、Build 0001 の README、過去の作業ファイル (`archive/work/`)
- 直下の `R01678145_dcfix.bin` (Build 0001 の像)、`lsp_framework.dump`、`lsp_validation.json`、`updater/` は
  tools/custom/lsp_blockfix.py / lsp_validate.py / sc8850_dcfix_patch.py が読み書きする作業データ
