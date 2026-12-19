# local — データの置き場 (大半は git 管理外)

| 場所 | 中身 | git |
|---|---|---|
| `analysis/` | 解析の結果データ: 関数地図 funcmap.json、網羅調査 coverage.npz、EFX / LSP / システム・エフェクトのパラメーター対応、不具合探しの結果 (order_*.json、efx_init.json) | 管理 |
| `definitions/` | ROM から読んだ表 (音色・キット・カーブ・内蔵 ROM の表、EFX の表示一覧、パラメーター ID)、取扱説明書から起こした SysEx 番地表 (sc8850_address_map.txt、xg_address_map.txt) | 管理 |
| `rom/` | ROM 由来: `decoded/` (並べ替えを解いた波形 ROM)、`unpacked/` (サンプル、デモ曲などの SMF、LSP プログラム、サブ MCU のプログラムと逆アセンブル、液晶アイコン、試験モード画面 …、README あり)、`8850map.json` / `kits.json` (音色・キットの対応表、管理) | 一部 |
| `builds/` | 改造ビルド (build140 以降と、道具が使う build92・100〜104・130。それより古いものは README だけ残し、中身は退避した。`archive/` に 0002-0018)。一覧は docs/更新履歴_開発版.md・docs/更新履歴_汎用版.md | README のみ |
| `firmware/` | `stock_updater/` (公式アップデーター = 純正に戻す)、`updater_gen/` (アップデーター生成の試験)、`splash/` (起動画像) | 外 |
| `hwtest/` | 実機テストの .mid、エミュの予測 (_emu.wav)、実機の録音 (_hw*.wav)。README に各テストの手順と結果。ビルドごとの古い録音 (build22〜69)・hisou は退避した | 外 |
| `reference/` | 資料: サービス・ノート、取扱説明書 (PDF とテキスト)、MIDI 実装、M37640 / AK4324 のデータシート | 外 |
| `instruments/` | Domino / Capture Studio 用の音源定義 (tools/rom/make_*_definition.py が作る) | 外 |
| `bughunt/` | 不具合探しの作業データ (fuzz の記録) | 外 |
| `gearmulator/` | エミュレーター (88lib) のチェックアウトとビルド (`temp/b88` で `ninja xptrace sh2dis`)。改造は patches/ | 外 |
| `upstream/` | 本家 (dsp56300/gearmulator の 88emu) へ送る不具合の報告 (英文) とパッチ。README に一覧と送り方 | 管理 |
| `xptrace/` | 計測ドライバー xptrace.cpp / sh2dis.cpp の元、SH-2 コアの修正 sh2_slot_pcrel.patch (遅延スロットの PC 相対ロードは分岐先 + 2 基準。gearmulator の source/cpu/sh2/exec.cpp に当てる。第 68 回)、xp_floor_switch.patch (実験用: XP_FLOOR=1 で XP の掛け算を負の無限大方向に丸める。既定は今までどおり。第 72 回) | 管理 |
| `venv/` | Python 環境 (numpy, scipy) | 外 |
| `emu88player/` | The Usual Suspects の 88emuPlayer 一式 (88EmuCli、paths.EMU_CLI)。2026-10-23 に ~/Downloads から移した | 外 |
| `songs/` | 試験に使う曲 (SMF) と元の音源 (XG の 107 曲、東方の MIDI 集、アレンジの元 …)。外から写した。README に元の場所 | README のみ |

## 分けたもの (2026-12-19)

`samples/`・`sampling_plans/`・`sf2/` (1 音ずつの録音、録音計画の調べ、SoundFont) は `~/Claude/SC8850_SoundFont/local/` へ移した。
`analysis/dam_spec_r5/`・`analysis/scr5_compare/`・`analysis/oldmodel_bugs/`・`analysis/xp6_noteon_cost/` (03-SC-R5 / DAM-G70 / SC-88Pro) は `~/Claude/03-SC-05_Analysis/` へ移した。
SC-88Pro のエミュの駆動 `xptrace/protrace.cpp` は、gearmulator の組み立てと改造の差分 (patches/) に組み込まれているので、ここに残す (使うのは 03-SC-05_Analysis)。

## 退避したもの (2026-12-16)

もう使わないものは、プロジェクトの外の `~/Claude/SC8850_Archive/` に、元の相対パスのまま移した。一覧は同じ場所の `MANIFEST.txt`。
戻すときは、その相対パスのまま mv で戻す。

- 解析と関係のない作業: `local/arrange/` (Bad Apple ほかのアレンジ)、`local/v7tools/`、`local/analysis/desire_drive_intro/`。
  遅れの確かめ (verify.py) の試験曲 BadApple_SC-8850_v3.mid だけは `local/songs/` に写した。
- 試し・一時のもの: `work/`、`local/sf2tmp/`、`local/hwtest/video/`、配布の道具の吸い出しの試し。
- 古い配布物 `local/dist/g0002`〜`g0006`、古いビルドの中身 (build19〜139。ただし 92・100〜104・130 は残す)、build127_xgstock。
- 古い実機の録音 `local/hwtest/build22`〜`build69`・`hisou`。
