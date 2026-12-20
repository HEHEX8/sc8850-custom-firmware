# tools — 用途別の目次

実行はプロジェクトのルートから `local/venv/bin/python tools/<分類>/<名前>.py`。各道具の先頭の説明 (docstring) に使い方がある。
分類をまたぐ import は tools/toolpath.py が解決する (各道具の先頭 2 行: `sys.path.insert(0, … '..')` と `import toolpath`)。
ROM の場所などマシン固有の設定は tools/common/paths.py (`local/paths.json` か環境変数 `SC8850_ROMS` で上書き)。

## common/ — 共通: ROM の場所、エミュレーター (xptrace) の駆動、SMF の再生、パネル操作

| 道具 | 説明 |
|---|---|
| `paths.py` | 道具が使う、マシンごとの場所を 1 か所にまとめる。 |
| `sc8850_panel_tour.py` | パネルの全ての画面 / SHIFT の組み合わせ / 電源投入時の組み合わせ / 隠れた画面を開き、液晶の帯を保存する (docs/パネル操作.md)。 |
| `sc8850_stimulus.py` | 実機とエミュレーターに同じ 1 つの刺激を与える (第 89 回: 比べるときは条件を全く同じにする)。 |
| `sc8850_ui.py` | エミュレーターで SC-8850 の前面パネルを操作し、液晶の像と MIDI OUT を集める。 |
| `smf_multi_xptrace.py` | SC-8850 のエミュ (local xptrace) を K 台並べて SMF を鳴らし、出力を足して 32 kHz ステレオの WAV に書く (録音用、実機超え)。 |
| `smf_to_xptrace.py` | 標準 MIDI ファイル (Standard MIDI File、形式 0/1) を、計測を仕込んだ SC-8850 エミュレーター (local の xptrace) で鳴らす。 |
| `tools_index.py` | tools/README.md の目次に載っていない道具を、各道具の頭の説明 (docstring か最初のコメント) の 1 行目から足す (2026-12-19)。 |
| `xp_probe.py` | SC-8850 のファームを中から調べる (ホワイトボックス / white-box): local のドライバーで 88lib の上に基板を動かし、ファームが XP のボイスに書く値を読む。 |
| `xp_ui.py` | 計測を仕込んだ SC-8850 エミュレーター (local の xptrace) のパネルと液晶の補助: ボタンを押す、エンコーダーを回す、液晶を PBM/PNG で撮る。 |
| `xptrace_probe.py` | SMF をエミュ (local xptrace) で鳴らし、台本の決まった標本の位置に xptrace の命令を差し込む (第 117 回、2026-12-15)。 |

## rom/ — ROM の解読: データ ROM・波形 ROM・ドラム・キット、音色モデル、定義ファイル (Domino ほか) の生成

| 道具 | 説明 |
|---|---|
| `extract_mu2000_map.py` | MU1000/MU2000 の取扱説明書 第 2 巻の本文から、XG (モデル 4C) と MU 固有 (モデル 49) のパラメーター・チェンジの表を取り出す。 |
| `extract_mu2000_voices.py` | MU1000/MU2000 の取扱説明書 第 2 巻の XG Voice List (ノーマルボイス、2〜29 ページ) を表に起こす。 |
| `extract_sc8850_efx.py` | SC-8850 の取扱説明書 (手元の写し) から、インサーション・エフェクト (EFX) の種類とそのパラメーターを取り出す (`pdftotext -layout` の文から)。 |
| `extract_sc8850_program.py` | SC-8850 の制御プログラム (1 MiB の ROM、R01678145 / sc8850_program.bin) 自身が持つパラメーターの知識を読む: SysEx の係が従う表、パネルの名前、インサーション・エフェクトの種類。 |
| `make_domino_definition.py` | このプロジェクト自身の解析から作る、Roland SC-8850 の Domino の音源定義ファイル (instrument definition)。 |
| `make_module_definition.py` | ROM の解析から、アプリ用の SC-8850 の音源の定義を作る。 |
| `make_sc8850_definition.py` | SC-8850 が MIDI の入力で行うことすべてを 1 つの定義にまとめる。元: ファーム自身の表、ほか。 |
| `make_sysex.py` | 全プロファイルが共有する SysEx の番地の辞書 instruments/SysEx.json を作る (全モデルの Roland DT1、ユニバーサル・メッセージ)。 |
| `sc8850_images.py` | ROM の中の絵をすべて PNG で取り出す: プログラム ROM の液晶の像の目録 779 項 (フォント、楽器のアイコン、…) と、ブート ROM の電源投入時のロゴ。 |
| `sc8850_kits.py` | ファームが組み立てたとおりの SC-8850 のドラム・キット: マップのプログラムごとに、ドラム・パートでファームが作業 RAM に写すキットを読む。 |
| `sc8850_partial_tables.py` | パーシャルのパラメーターごとに、ファームがどの表を使うか: Piano 1 (4 パーシャルの音色レコード 0、データ ROM 0xa5100) の 1 バイトを書き換えて調べる。 |
| `sc8850_rom.py` | SC-8850 のデータ ROM (2 MiB のほう、R01561945 / sc8850_data.bin) を読む: 音色、そのパーシャル、使うマルチサンプル (鍵の範囲) とサンプル。 |
| `sc8850_tone_decode.py` | SC-8850 の音色のパーシャルのパラメーター (各 0x6e バイト) を、データ ROM の 1 バイトずつ変えてファームが XP のボイスに書く値から読み解く。 |
| `sc8850_unpack.py` | SC-8850 の波形 ROM を鳴らせるファイルに開く: データ ROM のサンプル表の全サンプルを、FCE-DPCM を解いて 24 ビットのモノラル WAV にする。 |
| `sc8850_wave.py` | SC-8850 の波形 ROM: スクランブルを解いた像 (local/rom/stock/sc8850_wave.bin) と FCE-DPCM の復号器。 |

## firmware/ — ファームウェア (SH / サブ MCU) の解析: 関数地図、網羅調査、読み手の特定、負荷、アップデーター、740 逆アセンブラー

| 道具 | 説明 |
|---|---|
| `emu_probe.py` | 88EmuCli のエミュで SC-8850 のファームを外から調べる (ブラックボックス / black-box): 試験ごとにリセットし、試すメッセージの有り無しで基準の音を比べる。 |
| `m740_dis.py` | 三菱 740 系 (SC-8850 の USB/MIDI サブ MCU M37640E8 の、6502 をもとにした芯) の逆アセンブラー。 |
| `sc8850_bench.py` | BENCH 命令 (Build 0034 から) で、実機とエミュレーターの CPU / バスの時間を測る: `hw`、`emu IMAGE`、`compare`、`--load` (SERV_RATE の負荷の区間の中)、`--rx` / `--gap` (SysEx を浴びせたときの USB 受信の郵便受け)。第 74・75 回に、これでエミュの SH-2 と USB サブ MCU の時間を合わせた。 |
| `sc8850_burst_profile.py` | 曲の一区間で、タスクごと・関数ごとの時間を測る (時間軸のサンプラー): 負荷の下のノート・オンの経路。 |
| `sc8850_burstbench.py` | ノート・オンの塊の処理時間を短い合成の試験で測る (2026-10-21、発音の遅れのチューンナップ用)。エミュで、USB の 4 ポートに: |
| `sc8850_coverage_agg.py` | S=sys.argv[1] |
| `sc8850_coverage_work.py` | SC-8850 のファームの網羅 (カバレッジ / coverage) を取る仕事: どの仕事も、読みとコードの追跡を入れて基板を起こす。 |
| `sc8850_eramlab.py` | 実機での ERAM の実験 (第 88 回): ファームに純正の Stereo Delay (0x0150、ERAM オン) を読ませ、動いているプログラムの語を LSPWRITE で書き換え、LSPDUMP の掃きで読む。 |
| `sc8850_funcmap.py` | SC-8850 のファーム (内蔵 SH7016 ROM 0x000000、プログラム・フラッシュ 0x200000) の関数の地図: ベクター表・BSR/JSR の跳び先・コードへのポインターの表からたどる。 |
| `sc8850_latency.py` | エミュで、負荷の下の SC-8850 のノート・オンの遅れを測る: USB ポート A で曲を鳴らしながら、ポート B で試しの音を打つ。 |
| `sc8850_load.py` | SC-8850 の SH がどこで時間を使うか: エミュで PC を統計的に拾い (xptrace 'profile')、関数の地図に当てる。 |
| `sc8850_lostnotes.py` | 鳴らずに消えた音を数える (エミュ、2026-10-22)。曲を流しながら音の構造体 (36 B、0x1039xxx) への書き込みを記録し、割り当てた音ごとに |
| `sc8850_lspdump.py` | 改造ファームの命令 30 0C (Build 0040 から) で、実機のインサーション・エフェクトの DSP (LSP) を読む: ホストの空間 0x000-0x1ff (リング、プログラム) を 24 ビットの語で (`dumplsp` の形)、または `--sweep` (番地 0 を 512 回、1 標本に 1 回読む: リングのずれが順に出る)。準備は任意 (`--efx-type`、和音、`--wait`、`--no-notes`)。`emu` は同じメッセージをエミュで流す。 |
| `sc8850_lspprobe.py` | 実機の LSP を 1 命令ずつ測る: 試しのプログラムを LSPWRITE (30 0D、Build 0041 から) で入れ、結果を 30 0C の掃きで読み戻す。同じメッセージをエミュでも流して並べる (`hw` / `emu IMAGE` / `both IMAGE`、`--set N`)。 |
| `sc8850_lsptrack.py` | 実機で LSP のリングの 1 マスを毎標本記録する (第 89 回): 動いているプログラムの末尾に試しの語を 5 つ置く。 |
| `sc8850_midi_probe.py` | 88EmuCli のエミュで、SC-8850 のファームがどの MIDI メッセージに反応するかを調べる。 |
| `sc8850_readers.py` | ROM / RAM の範囲を誰が読むか: 網羅の仕事 (tools/firmware/sc8850_coverage_work.py) を、その範囲に XPTRACE_READPC をかけて流す。 |
| `sc8850_romdump_recv.py` | ROM 吸い出し版 (R 系列、命令 30 10) に内蔵ブート ROM・データ ROM・波形 ROM を読ませて受け取る。`probe` (少しずつ読んで窓の形と待ちを確かめる) / `dump boot|data|wave OUT` (16 KiB ずつ、和と番号を確かめ欠けは頼み直し、手元の像と照らす。`--emu IMAGE` で試験)。PC 側は local/bin/midistream。 |
| `sc8850_updater.py` | SC-8850 の MIDI アップデーター (erase.mid + p0000.mid .. p0015.mid) を、1 MiB のプログラム・フラッシュの像に解く。 |
| `sc8850_updater_emu.py` | MIDI アップデーター (erase.mid + ブロックの SMF) を、実機が受けるのと同じやり方でエミュに流す。 |
| `sc8850_usbflash_send.py` | 改造ファームの書き込み係 (Build 0033 から) で、USB 越しにプログラム・フラッシュを更新する: 実機のページのハッシュを読み、違う所だけを送り (local/builds/ の合う版との語の差分、なければ 4 KiB のページまるごと)、確定し、再起動の後にハッシュを確かめる。`hash [IMAGE]` / `send IMAGE`。差分が実機の 80 KiB の置き場に収まらないときは頭のブロックだけが行く。残りはもう一度 `send` する。 |
| `sc8850_usbflash_steps.py` | USB の書き換えで、差の大きい版へ移るときの途中の像を作る (2026-12-19)。 |
| `sc8850_usblog_read.py` | 調べる版 (tools/custom/sc8850_usblog.py) の記録を PEEK (30 0A) で読んで並べる: 時刻 (起動からの ms)・種類・値。 |
| `sc8850_usbrate.py` | USB-MIDI の 1 パケットあたりの SH のステート (USB ポート A へ、表示の SysEx / F8 / CC を一定の間隔で、または固めて送る)、待機より上の忙しい時間を、タスクごと・関数ごとに。 |
| `sc8850_workarea.py` | SERV の作業域 (0x1004b78 の 248 B、0x1004c7a の 68 B) のどのバイトを、内蔵 ROM のボイスのコードが読み書きするか。 |
| `sc8850_xpprobe.py` | 実機で XP のエフェクト DSP の掛け算の丸めを測る (#37): 試しのプログラムを poke で XP チップ 1 に入れ、結果を peek で読み戻し、リセットする。同じメッセージをエミュでも流す (`--round`)。 |
| `sh_dispatch.py` | コンパイルされた switch (1 つのレジスターに対する比較と分岐の連なり) を、小さな SH-2 の解釈器で case の値ごとにたどる。 |

## dsp/ — エフェクト DSP (LSP / XP DSP): 逆アセンブラー、シミュレーター、パラメーター → 係数の表と数式

| 道具 | 説明 |
|---|---|
| `build_lspsim.sh` | tools/dsp/liblspsim.dylib (tools/dsp/lspfast.py が使う gearmulator の LSP 解釈器) を作る。 |
| `lsp_dis.py` | SC-8850 のエフェクト DSP (富士通 MB87837「LSP」) のマイクロコードの逆アセンブラー (gearmulator の lspLib の命令の解き方に従う)。 |
| `lsp_fixsearch.py` | 散らばった DC ブロッカーの補正の置き場を探す (第 89 回): g で T = R[y]、f1 で V = 2、f2 で V += R[s]、J で jmp.nonneg T -> dest、S で R[s] <- V (跳んだときは飛ばす)。 |
| `lsp_realstate.py` | エミュが読み込んだ後に実際に持つ状態 (xptrace dumplsp / lspring) から、エミュ自身の LSP の入力で EFX のプログラムを LSP の模型で動かす: 0 の状態から動かす模型が見落とすものを捉える。 |
| `lsp_relayout.py` | DC ブロッカーの補正がその場に収まるよう、EFX (LSP) のプログラムの一区間を並べ直す (依存: リングのマス、オフになりうるパラメーターの枠を含むアキュムレーターの作り手、ERAM の窓、imm50)。どの並びも、係数の変種にわたって理想の補正と lsp_sim で比べて判定する。docs/LSP再配置ビルド検討.md |
| `lsp_signfix.py` | 跳びを使わない DC ブロッカーの補正の置き場を探す (第 89 回、lsp_blockfix.sign_fix): y < 0 のとき s += 2 を下位バイトの切り捨て (FORM=2: floor(y / 2^22)) から作り、プログラムの途中の空き語に置く。理想の補正と比べて lsp_sim で判定し、実機の危険 (下位バイト / MUL の下位の語の直後の語) は避ける。 |
| `lsp_sim.py` | SC-8850 のエフェクト DSP (富士通 MB87837「LSP」) の標本単位で正確な模型。gearmulator の参照用の解釈器を移したもの。 |
| `lsp_validate.py` | EFX のプログラムごとに、lsp_blockfix の結果を採るかを決める: そのプログラムを使う EFX の種類を、エミュの実際の読み込み後の状態から直しの有り無しで動かし、無音の出力が元より動かないときだけ採る。 |
| `lspfast.py` | tools/dsp/liblspsim.dylib (gearmulator の LSP 解釈器、tools/dsp/build_lspsim.sh で作る) の ctypes の包み: tools/dsp/lsp_sim.py と同じ模型で、約 1000 倍速い。 |
| `lspsim.cpp` | 解析の道具用の速い LSP の模型: gearmulator 自身の LSP 解釈器を、ctypes 用の C の口 (tools/dsp/lspfast.py) の後ろに置く。作り方: tools/dsp/build_lspsim.sh |
| `sc8850_efx_coef.py` | インサーション EFX のパラメーター -> 係数の表 (プログラム ROM 0x227f9a-0x22f380) の裏にある式を、ROM と照らして確かめる。 |
| `sc8850_efx_display.py` | インサーション EFX のパラメーターの全ての値を、SC-8850 自身のパネルが出すとおりに集める (EFX のパラメーターの表示のコードを動かす)。 |
| `sc8850_efx_display_check.py` | tools/dsp/sc8850_efx_display.py が集めた EFX のパラメーターの表示の表を確かめる: リストの項ごとに、異なる文字列をエンコーダーの順に並べる。 |
| `sc8850_efx_tables.py` | インサーション・エフェクトのパラメーターごとに、ROM のどの表を使うか: EFX の種類ごと、その 20 個のパラメーターのそれぞれに、値 0、8、… 120、127 を書き (GS 40 03 03+p、音を鳴らしながら、各 150 ms)、xptrace の 'readpc' で値によって番地が変わる読みの命令を拾う。 |
| `sc8850_lsp_params.py` | インサーション・エフェクトのパラメーターが、エフェクト DSP のどこに入るか: EFX の種類とパラメーターごとに値 0 / 64 / 127 を入れ、LSP のホストの空間をダンプし、語が変わるプログラムの枠を出す。 |
| `sc8850_sysfx_params.py` | GS のシステム・エフェクトのパラメーター (Reverb 40 01 30-37、Chorus 38-40、Delay 50-5A、EQ 40 02 00-03) が、XP チップのエフェクト DSP のどこに入るか。 |
| `xp_dsp_dis.py` | XP の音源チップの中のエフェクト DSP (SC-8850 のシステムの Reverb / Chorus / Delay) の逆アセンブラー (gearmulator の解き方に従う)。 |

## custom/ — 改造ファームウェア: ビルド、回帰検査、改造の各部品、不具合の修正 (sc8850_bugfix.py)

| 道具 | 説明 |
|---|---|
| `dist_fake_sc8850.swift` | 配布の道具を Mac で試す偽の SC-8850 (CoreMIDI の仮想ポート "SC-8850 Part A" で吸い出しに答え、"Fake DIN" で届いた通を記録)。`--drop` で通を捨てる、`--gap` で通の間隔。仮想ポートは数秒ごとに CoreMIDI が数秒まとめて捨てる (実機の経路とは別、道具の頼み直しで越える)。 |
| `dist_patcher_template.py` | SC-8850 改造ファームウェア @NAME@ を、Roland 純正のプログラム・アップデーターから作る道具。 |
| `dist_patcher_win.c` | SC-8850 改造ファームウェアを Roland 純正のプログラム・アップデーターから作る道具 (Windows 版)。 |
| `dist_win_shim/dist_win_shim.c` | 試験用の層の中身: tools/custom/dist_patcher_win.c (Windows 版の配布の道具) を Mac で動かす。 |
| `lsp_blockfix.py` | インサーション EFX の入力の DC ブロッカーを元から直す (不具合候補 #14、LSP の側)。 |
| `lsp_tailfix.py` | EFX を元から直す 2 段目 (tools/custom/lsp_blockfix.py の後): LSP の切り捨ての丸めで、状態が小さな負の値に留まる減衰の再帰 (1 次の高域・低域の段、帰還のタップ) を直す。 |
| `sc8850_allmeter.py` | ALL の画面のメーターの棒をじかに描く (PART< と PART> を一緒に: 16-A / 32-AB / 32-CD / 64PART)。 |
| `sc8850_bitmap_mux.py` | 曲の SMF に液晶の動画 (連番の白黒画像) を混ぜる。映像の量はコマごとに曲の重さで決める (改造ファームの 21 / 22、本体はそのまま)。 |
| `sc8850_bitmap_sysex.py` | 160 x 64 の像を、SC-8850 の純正の全画面ビットマップの SysEx にする (ファームの変更は要らない)。実機で起動の画面を試すため。 |
| `sc8850_bitmapfx.py` | MIDI 越しのビットマップ表示を速くする (改造ファーム): 表示の SysEx (Roland のモデル ID 0x45、DT1) に、純正の番地と並べて番地を足す。 |
| `sc8850_blitfast.py` | 液晶の裏の絵へ 1 ビットの絵 (文字など) を描く 0x27380c を速くする (2026-12-19、Build 0170、開発版)。 |
| `sc8850_bootdiag.py` | 起動の診断 (計測用の版、普段使いではない): 起動の段ごとの時刻を演奏の画面に出す。 |
| `sc8850_bootretry.py` | 起動時のサブ MCU との挨拶に時間切れと立ち上げ直しを足す (2026-10-21、開発版のみ。実機の試験はまだ)。 |
| `sc8850_bugfix.py` | Fixes for confirmed SC-8850 firmware bugs (docs/不具合候補.md). |
| `sc8850_bugfix2.py` | 第 70 回の直し (Build 0029): #22 Stereo Flanger の Feedback の係数を、種類の更新の関数 (表の項 0x226fa4) の後に書き直す。#24 Bass Multi の OD Amp が EQ Mid の語を消さないように (プール 0x25e1fa)。#35 キューへの投函 0x25a846 は、ないキューへの投函を捨てる (後ろのスイッチが MIDI のときのキュー 5)。 |
| `sc8850_bugfix3.py` | 確定した不具合の修正の第 3 束 (2026-12-16、Build 0154、docs/不具合候補.md)。 |
| `sc8850_bugfix4.py` | 確定した不具合の修正の第 4 束 (2026-12-16、Build 0156、docs/不具合候補.md)。 |
| `sc8850_build_check.py` | 改造したプログラムの像を、実機に入れる前に、エミュで基準の版と比べて後戻りがないか確かめる。 |
| `sc8850_build_custom.py` | 改造した SC-8850 のプログラムの像を作る: DC の直し (tools/custom/sc8850_dcfix_patch.py image --no-routine: XP0 / XP1 の DC の切り) と tools/custom/sc8850_mods.py の SH の改造すべて、アップデーターのチェックサムの直し、そのための MIDI アップデーター。 |
| `sc8850_build_stockusb.py` | ほぼ純正の SC-8850 プログラム ROM を組む (S 系列、2026-12-19)。純正の動きを実機で確かめるための像。 |
| `sc8850_dcfix_patch.py` | 不具合候補 #14 (エフェクトの無音時の DC) のファームの直し: 空きのプログラム・フラッシュに置いた手順を、50 Hz のエフェクトのタスクがコーラスの刻み 0x25c240 の代わりに呼ぶ。 |
| `sc8850_dcfix_try.py` | 無音時の DC のリミット・サイクル (不具合候補 #14) に効く DSP の直しを、エミュで試す: エフェクトの設定の直後に XP チップへホストから書き、音を鳴らし、20 s 後の無音時の DC を出す。 |
| `sc8850_dispfast.py` | 演奏の画面の書き直しを軽くする: 20 Hz のメーターの書き直し 0x293cd2 が、出ている 16 パートのそれぞれでパラメーター 202 と 322 を検査つきの読み 0x296d0a で読むのを減らす。 |
| `sc8850_dist.py` | 配布物を作る: 改造版の像を純正アップデーターからの差分 (写しと新しいバイト) として、標準ライブラリだけの Python 1 本 (ひな形 `dist_patcher_template.py`) と Windows の exe (`dist_patcher_win.c`、kernel32 / shell32 / winmm、XP 以降) に。道具はアップデーターを書き出す・DIN で流す (`--din`)・ROM を吸い出す (`--dump`)。`--check` / `--sfx` で照合、`--shim-test DIR` で exe と同じ C を Mac 向けに (`dist_win_shim/`)。 |
| `sc8850_divfast.py` | ALL の画面の割り算を速くする (PART< と PART> を一緒に: 16-A / 32-AB / 32-CD / 64PART のメーター)。 |
| `sc8850_drawfast.py` | 液晶の描画の基本の手順を速くする: フレーム・バッファー (0x10549f0) は 1 バイトに 6 ドット (1 ドット行 27 バイト) を詰めるので、描くたびに x を 6 で割っていた所を速くする。 |
| `sc8850_efxswitch.py` | EFX の切り替えを速くする試し (2026-10-20、sc8850_efxwait.py の続き。エミュで攻めて、効く組み合わせを選ぶ)。 |
| `sc8850_efxwait.py` | EFX の設定の空ループの待ちを実時間で打ち切る (2026-10-20、jks_main.mid の 3:08 で A02 が鳴らない件)。 |
| `sc8850_fastcopy.py` | SERV を速くする (不具合候補 #15)、すべて空きのプログラム・フラッシュ 0x2b4000 に置く: 枠のループ 0x21f588 の 68 B の状態の写しなど。 |
| `sc8850_fastparam.py` | パラメーターの読み / 範囲の関数 (0x296d52 値、0x297ce4 範囲。パネルの表示の書き直しが使う) を速くする。 |
| `sc8850_flashscreen.py` | USB の書き換えの画面 (2026-12-19): 書き換え中・完了・失敗の 3 枚を、純正のプログラム ROM のアイコンとフォントで組む。 |
| `sc8850_hdrskip.py` | ALL の画面の題は、変わったときだけ描き直す。 |
| `sc8850_lcdfast.py` | 液晶の絵を送る前の写しを内蔵 ROM の写しで (2026-12-19、Build 0167、開発版)。 |
| `sc8850_lcdoff.py` | 液晶の表示を止める (Build 0158、第 118 回、開発版だけ)。F1 と F4 を同時に押すと液晶が消え (バックライトはそのまま)、もう一度押すと戻る。 |
| `sc8850_levelfast.py` | パートのメーターのレベル 0x204e90 を詰めた形に (2026-12-19、Build 0168、開発版)。 |
| `sc8850_make_updater.py` | フラッシュの像から SC-8850 の MIDI アップデーターのファイルを作る (Roland のアップデーターの形、tools/firmware/sc8850_updater.py)。 |
| `sc8850_mapcap.py` | ALL モードの INST MAP を「その機種として鳴らす」指定にする (2026-10-25、ユーザーの依頼)。 |
| `sc8850_meterfps.py` | レベル・メーターを 1 秒に 20 回でなく 40 回更新する (演奏の画面と ALL の画面)。 |
| `sc8850_meterloop.py` | 演奏画面のメーターの 1 回分 0x293cd2 を 1 つのループに書き直す (2026-12-19、Build 0169、開発版)。 |
| `sc8850_meterout.py` | パートのレベル・メーター (64 パート、演奏の画面の棒が出すもの) と入力の止まりの数 (USB の 5 ms の待ち、DIN の Buffer Full) を USB で出す: USB のフラッシュの係を通る命令 30 0E / 30 0F、MAIN の 25 ms の刻みでの押し出しは任意 (Build 0064、第 93 回)。 |
| `sc8850_modedisp.py` | 今のシステムのモード (GS / GM1 / GM2 / XG) を SC-8850 の演奏の画面に出す。 |
| `sc8850_mods.py` | DC の直しのほかの、改造ファームのプログラム ROM への改造すべてをまとめて当てる。 |
| `sc8850_notefast.py` | USB のノート・オン / オフを SCRX を通さずに ASGN のリングへ (2026-10-21、Build 0100。実機は未試験)。 |
| `sc8850_notefix.py` | ボイスの奪い合いでの固まり (不具合 #30、第 65 回) の直し: フラッシュの候補探しの表 0x200400 / 0x20040c / 0x200418 をつなぎ (stub) に通し、内蔵 ROM 0x66c4 が二度と選ばないぶら下がった今の音 (鍵 127) を、0x7258 の空ボイスへの逃げの前に直す。 |
| `sc8850_obefast.py` | USB のサブ MCU (M37640) が SH へ USB-MIDI のパケットの 2〜4 バイト目を渡す OBE 割り込みを短くする (2026-10-21、Build 0101。 |
| `sc8850_peqfix.py` | #19 の直し (第 71 回、Build 0031): パラメトリック EQ のレコード (Stereo-EQ M1 / M2 と Spectrum の帯、0x22c74a-、17 段 x 25 ゲイン x 5 Q) の c2 / c3 / c5 を、表示の周波数での RBJ のピーキング EQ から作り直す。F の表はそのまま。`--report` は段ごとに純正と直した後の山 / 誤差を出す。 |
| `sc8850_playmeter.py` | 演奏の画面のメーターの棒を 1 回で描く (16 パートの画面のレベル・メーター)。 |
| `sc8850_pronfast.py` | PRON のノート・オンの依頼の扱いから、無駄な写しを除く (ノート・オンの遅れ)。 |
| `sc8850_ramswap.py` | 内蔵 RAM の割り振りを変える (2026-12-19、Build 0171、開発版、案 A)。 |
| `sc8850_rectfast.py` | 液晶のフレーム・バッファーの塗りつぶし / 消しの四角を速くする。 |
| `sc8850_resetfast.py` | GS リセットを速くする (第 96 回、Build 0067): リセットの経路の内蔵 ROM のバイトの写し 0x840 を、その場の long の写しに替える。ドラム・セットの写し 0x7abc はフラッシュに写し、0xff の埋め 0xb6fe とパートの消し 0x21f384 は long で。エミュで 60 -> 39 ms、実機でリセットの後の RQ1 の返事が 63.5 -> 40.9 ms。 |
| `sc8850_ringclear.py` | 不具合 #38 (第 91 回) の直し: EFX を変えると、新しいプログラムが前のエフェクトの残した LSP のリングの上で始まる。 |
| `sc8850_romdump.py` | ROM 吸い出し版だけに入れる命令 30 10: CPU のバス (内蔵ブート ROM、データ ROM) か XP の波形 ROM の窓を 256 B ずつ読み、割り込みを止めて USB のサブ MCU の郵便箱へ直接 SysEx で流す。 |
| `sc8850_sendlend.py` | #41 の修正 (第 101 回、Build 0069): 何も運んでいないパート A / B のセルを、コーラスとディレイの両方を使うポート C / D の旋律パートに貸す。発音時の分かれ道 0x206f7e とエフェクトの状態の表 0x23ec04 を差し替え、セルの係数の目標を借り手の値にし、ボイスのレベルを見回りで合わせる (送り先はセルから外さない)。 |
| `sc8850_servram.py` | SERV と PRON のタスクのよく通るコードを、チップの中の RAM から動かす (不具合候補 #15 とノート・オンの遅れ)。 |
| `sc8850_servtight.py` | SERV の 1 巡で、負荷によらず毎回払う分を詰める (2026-12-17、第 118 回、Build 0159、開発版)。 |
| `sc8850_slotskip.py` | SERV の枠の処理のうち、結果が変わらないものを飛ばす (2026-10-21、ユーザー: 「賭けに出よう」。実機は未試験)。 |
| `sc8850_speedtest.py` | SH を速くする直し (xptrace の 'progpatch' の行) を、エミュで確かめて測る。 |
| `sc8850_speedup.py` | SH を速くする直しすべてをまとめる (tools/custom/sc8850_fastcopy.py: SERV の状態の写しと空の枠。tools/custom/sc8850_fastparam.py: パラメーターの読み / 範囲の switch を表で振り分け)。 |
| `sc8850_splash.py` | 起動の画面を替える: プログラムのファームが、純正のロゴの後に自分の 160 x 64 の像を出す。 |
| `sc8850_stackfit.py` | ASGN のスタックを内蔵 RAM に戻す (2026-10-21、発音の遅れのチューンナップ)。 |
| `sc8850_stealbatch.py` | 奪い取りの 1 段目を一括で回す (2026-10-21、発音の遅れのチューンナップ。実機は未試験)。 |
| `sc8850_submcu_pll.py` | **使わない** (実機の Build 0075 で電源投入でも USB が立ち上がらなくなった、local/builds/build75/README.md)。 |
| `sc8850_submcu_trace.py` | 調べる版 (2026-10-18): USB のサブ MCU に途中経過を事象として SH へ送らせる (SH 側は sc8850_usblog.py が全部の事象のバイトを記録)。 |
| `sc8850_tcbmove.py` | RTOS の管理区画を並べ替えて内蔵 RAM を空け、SERV の枠のループを内蔵 RAM に置く (2026-12-19、Build 0172、開発版)。 |
| `sc8850_usbfast.py` | SH での USB-MIDI の入力を安くする (第 63 回): 割り込み MBI を軽く、汲み出しのループをその場に、RTOS の旗は待ちでないときだけ、8 B のイベントの写しを long で。 |
| `sc8850_usbflash.py` | USB 越しのプログラム・フラッシュの更新 (改造ファーム): 表示の SysEx 30 cc 00 (BEGIN / STORE / STATUS / HASH / COMMIT) でレコードを DRAM に置き、COMMIT は書き込み係を DRAM に写したもので、変わった 64 KiB のブロックだけを消して書き、鍵をかけ直し、ウォッチドッグでリセットする。 |
| `sc8850_usblog.py` | 調べる版 (2026-10-18): USB のサブ MCU との起動時の挨拶と USB の事象を DRAM に記録する。ウォッチドッグの再起動の後に |
| `sc8850_usbmidi.py` | SC-8850 をクラス準拠 (class-compliant) の USB MIDI にする (改造ファーム): USB / MIDI サブ MCU の記述子 (descriptor) を変え、Roland のドライバーなしで macOS、Windows、Linux で動かす。 |
| `sc8850_usbout.py` | USB-MIDI の出力を安くする (第 94 回): USB のタスクは IBF を見ながらバイトを書き、次のパケットも自分で取る (1 バイトごとに割り込みとタスクの切り替えをしない)。郵便受けの割り込みは、旗が待ちのときすぐ戻る (Build 0065)。 |
| `sc8850_usbreattach.py` | **使わない** (実機の Build 0074 で悪化: 抜き差ししても戻らなくなった、local/builds/build75/README.md)。 |
| `sc8850_xferscreen.py` | USB の転送中・ROM の吸い出し中の画面 (2026-12-19、開発版だけ)。 |
| `sc8850_xgbank.py` | XG モードの音色・キットの選び方を MU に近づける (第 106 回)。データ ROM の XG 版 xg2 (tools/custom/sc8850_xgdata.py) と組む。 |
| `sc8850_xgbridge.py` | XG -> GS の橋渡し (第 67 回): ファームが無視する XG のパラメーター (Variation / Insertion のエフェクト、コーラス / リバーブ / EQ のパラメーター、センド) を GS の DT1 に訳し、パネルの仮想の MIDI 入力に投函する。 |
| `sc8850_xgcho.py` | XG の Chorus を MU1000 に合わせる (第 112 回、校正の表は local/definitions/xg_chorus_calib.json、作り方は local/analysis/xg_calib/cho_fit.py)。 |
| `sc8850_xgdata.py` | データ ROM (R01561945、sc8850_data.bin) の XG の表 (マップ 9 = LSB 119) を MU に近づけた像を作る。 |
| `sc8850_xgdisp.py` | XG の表示メッセージ (Display Letter 06 00 00〜1F、Display Bitmap 07 00 00〜2F) を 8850 の液晶に出す (2026-10-22、ユーザー |
| `sc8850_xgextra.py` | XG の追加 (第 69 回、Build 0028) と不具合 #34 (パートごとの XG Bank MSB / LSB、Detune のバイトが単独で効く) の直し: GS に対応のない XG のパラメーター (Velocity Limit、Pitch EG、ドラムの鍵ごとの Pitch Fine / Cutoff / Resonance / EG) を RAM の表に持ち (XG On / GS リセットで中立に、印で守る)、ノート・オンの門 (0x209920) と PRON のパーシャルの写し (プール 0x206ea0) で当てる。ドラムの設定の係の表 0x201a50 の項 01 / 0B-0F。 |
| `sc8850_xginit.py` | UTIL > INIT の Initialize の一覧に「Initialize XG」を足す (2026-10-23、ユーザー「UTIL > INIT > の Initialize メニューに XG も追加して」)。 |
| `sc8850_xgkeep.py` | 前面パネルを使っても、隠れた XG のモードを保つ。 |
| `sc8850_xgnrpn.py` | XG モードで、XG だけのドラムの NRPN (14 rr Cutoff、15 rr Resonance、16 rr Attack、17 rr Decay、19 rr Pitch Fine) を効かせる (2026-10-23)。 |
| `sc8850_xgrev.py` | XG の Reverb を MU1000 に合わせる (第 111 回、校正の表は local/definitions/xg_reverb_calib.json、作り方は local/analysis/xg_calib/rev_fit.py)。 |
| `sc8850_xgvar.py` | XG の Variation を MU1000 に合わせる (第 112 回)。まず Delay 系 (DELAY L,C,R / DELAY L,R / ECHO / CROSS DELAY)。 |
| `sc8850_xgvol.py` | XG モードの CC7 (Volume) に音色ごとの倍率を掛ける (第 112 回、データ ROM の写しで直しきれなかった XG の音色の大きさ)。 |
| `sh2asm.py` | 新しいファームのつなぎ (stub) 用の小さな SH-2 の文のアセンブラー (命令の名前、リテラル・プール / `.pool`、分岐の届く範囲の検査)。sc8850_bitmapfx.py が使う。遅延スロット (delay slot) の中の PC 相対の読み (`mov.w` / `mov.l #`、`mova`) は断る: SH-2 はその PC を、スロット自身の番地でなく分岐先 + 2 から取る (第 68 回、Build 0024-0026 の固まり)。 |
| `sh2dis.py` | プログラム ROM 用の SH-2 の逆アセンブラー (SH-2 の命令全部、表で駆動。PC 相対のリテラルを解き、分岐先を出す): `sh2dis.py IMAGE 0x271088 [COUNT]`。第 90 回 (LSP の読み込み係 / EFX の切り替えの段)。`--cpu sh3` / `sh3dsp` と `--base` で SH-3 / SH3-DSP も読む (SD-90 の本体用)。 |

## bughunt/ — 不具合探し: エラー検出、ファズ、全値掃引、設定の順番・初期化の検査

| 道具 | 説明 |
|---|---|
| `sc8850_bank_sweep.py` | バンク・プログラムの選択を総当たりで掃く: システムのモード、MSB、LSB、プログラム番号のそれぞれについて、範囲を外れたパラメーターがないかをファームに聞く。 |
| `sc8850_bulk_check.py` | バルク・ダンプの往復: パラメーターをすべて動かし、大きさごとの RQ1 のダンプを取り、Initialize All の後にダンプを送り返し、値を比べる。 |
| `sc8850_clobber_check.py` | パラメーターの副作用を確かめる (不具合探し、不具合 #17 の類い) |
| `sc8850_efx_init_check.py` | EFX の種類の初期化を確かめる (不具合探し): EFX の種類を選んだ後、どのパラメーターの DSP の状態も、蓄えた既定値が与えるとおりか。 |
| `sc8850_efx_order_check.py` | インサーション EFX のパラメーターの順への依存を確かめる (不具合探し): EFX の種類ごとに 20 個のパラメーターを散らした値に置き、1 つずつ別の値に変えて LSP をダンプする。 |
| `sc8850_efx_silence.py` | 65 種のインサーション・エフェクトのそれぞれの後で、出力がデジタルの無音に戻るか (エミュの 24 ビットの出力、和音の 30 s 後)。`--sys0` はリバーブ / コーラス / ディレイの出力を閉じ、EFX 自身の残りをシステム・エフェクトの残りと見分ける。 |
| `sc8850_efx_stuck.py` | EFX の尾の後、LSP のリングのどのマスが 0 でないまま残るか (第 89 回): 共通の刺激 (tools/common/sc8850_stimulus.py、実機の時間)、無音の後にリング全体を 2 回読む。 |
| `sc8850_errwatch.py` | エミュで MIDI を鳴らす間に、SC-8850 のファーム自身のエラーの知らせ (アサーション / assertion のメッセージ) を捉える。 |
| `sc8850_fuzz.py` | エミュで SC-8850 のファームにでたらめな MIDI を浴びせる (ファジング / fuzzing)。判定はファーム自身のエラーの知らせで行う。 |
| `sc8850_order_check.py` | GS のシステム・エフェクトのパラメーターの順への依存を確かめる (不具合探し、不具合 #20 の類い): パラメーターの組 (A, B) のすべてで、A→B と B→A の後の XP の DSP の状態を比べる。 |
| `sc8850_panel_fuzz.py` | エミュで SC-8850 のファームの前面パネルを、網羅を手がかりにでたらめに操作する (不具合探し) |
| `sc8850_param_sweep.py` | SysEx のパラメーターを総当たりで掃く: 全てのパラメーター ID に全ての値を書き (local/definitions/rom_param_ids.json)、範囲を外れたものがないかをファームに聞く。 |
| `sc8850_path_check.py` | 制御の経路の同値を確かめる (不具合探し): GS の NRPN と、それが表す SysEx のパラメーターが、同じ値を蓄えるか。 |
| `sc8850_reset_check.py` | リセットが残らず効くかを確かめる (不具合探し、不具合候補 #5 の類い) |
| `sc8850_send_check.py` | すべてのタブで [DEC]+[INC] の個別の送信: 各メッセージのチェックサム、番地と値を、読み出しの関数 (getter) と照らす。 |
| `sc8850_send_routing.py` | ボイスの送り 4 本の行き先とコーラス / ディレイの片方落ち (#41) をエミュで確かめる (第 100 回): パートごとの 4 本目のセル、ポート A / C / ドラムでディレイがあるときのコーラスの効き。 |
| `sc8850_sysfx_silence.py` | 同じ問いを、システム・エフェクトだけで (EFX なし): リバーブの性格 x 時間、コーラス / ディレイのマクロ x 既定 / 最大の帰還 (`--fbmax` は長い `--tail` と)。 |
| `sc8850_usersettings_check.py` | User Settings の往復: パラメーターをすべて動かし、パネルから WRITE、その後に GS リセット / LOAD / Startup = User の再起動で比べる。 |
| `sc8850_xg_check.py` | XG モードの SysEx の確かめ (不具合探し、第 66 回。docs/不具合候補.md #31-#34): バルク・ダンプ、ドラムの設定の番地、パートのモードとドラムの設定、バンクのバッファー。`--fix` は直したファームを予想し、`--wrap` は落ちるのを再現し、`--bridge` は XG -> GS の橋渡しを足す。 |
| `sc8850_xg_sweep.py` | XG のパラメーターを総当たりで掃く (local/definitions/xg_address_map.txt、MU2000 の地図で、SC-8850 が受けるものを含む上位の集合)。 |
| `sc8850_xgdata_check.py` | XG のデータ ROM の改造 (tools/custom/sc8850_xgdata.py) をエミュで確かめる。 |
| `sc8850_xgextra_check.py` | エミュで XG の追加 (sc8850_xgextra.py) を確かめる: 蓄え (1 バイトずつとバルク)、GS リセットの後の中立、Velocity Limit、ドラムの Pitch Fine / Cutoff / Resonance / Attack、Pitch EG (`SC8850_ROMS=roms_dir`)。 |

## hwtest/ — 実機テストの作成と録音の測定 (local/hwtest/ の .mid を作る)

| 道具 | 説明 |
|---|---|
| `audiorec.swift` | 音声の入力を CoreAudio の AudioQueue で直接録る (2026-10-22、第 112 回)。 |
| `make_std_tests.py` | GS / GM1 / GM2 / XG の規格ごとのテスト曲 (各 10〜12 秒、区間ごとにマーカー) と区間の説明 README.md を local/hwtest/std_tests/ に作る。録り比べで音源がどの規格の機能に応えるかを見分ける。XG はヤマハ純正 (MU2000) の仕様で組む。 |
| `make_xg_probe.py` | XG の実装の深掘り: XG のメッセージを 1 項目ずつ前と後に同じ音で確かめる SMF (パート・ボイス・ドラム / エフェクト・システム × XG System On / GM System On) を local/hwtest/xg_probe/ に作る。`--measure` で録音を項目ごとに測る (音程の比、音量、左右、明るさ、余韻ほか)。 |
| `make_xg_var_param_probe.py` | 同じ値になった XG のヴァリエーションの種類が中で同じ効果かを、パラメーター 1 を変えて確かめる SMF (xgvarp_delay / chorus / reverb) を作る。`--measure` でこだまの時刻、うねりの速さ、余韻の減り方を測る。 |
| `make_xg_var_probe.py` | XG のヴァリエーションの 98 種 (MU2000 の一覧) を 1 つずつ INSERTION 接続でパート 1 に挿し、前と後に同じフレーズを鳴らす SMF (xgvar_1〜3) を作る。`--measure` で録音を種類ごとに測る (近さ、音量差、明るさ、余韻、左右、揺れ)。 |
| `midistream.swift` | CoreMIDI の接続を張ったまま、標準入力の 1 行ごとに送り、受けた SysEx を 1 行ずつ書く (local/bin/midistream に)。長いやり取り (ROM の吸い出し) 用。 |
| `sc8850_debug_entry.py` | 実機の SC-8850 用の試験のデータ: ファームの不具合 #10 を通って隠れた DEBUG MAIN の画面に入る SMF と、その後に GS へ戻す SMF。 |
| `sc8850_hwburst.py` | 実機でノート・オンの塊の遅れを音で測る (2026-10-21、発音の遅れのチューンナップ)。 |
| `sc8850_hwrec.py` | 実機で SMF を鳴らしながら、デジタル出力 ("SC-8850 Capture"、32 kHz、CoreAudio から local/bin/audiorec で) を録る (第 117 回、2026-12-15)。 |
| `sc8850_hwtest_chofb.py` | 不具合候補 #20 (GS の Delay の時間を変えると、Chorus の Feedback の係数が黙って 0 になる) の実機の試験。 |
| `sc8850_hwtest_drumassign.py` | 不具合候補 #27 (ドラム・セットを選び直すと、ドラム・パートの Assign Mode が 1 に戻る) の実機の試験 |
| `sc8850_hwtest_drumsetsend.py` | 不具合候補 #28 (ドラムの画面のセット番号の送信が、パート A01 の音色を運ぶ) の実機の試験 |
| `sc8850_hwtest_efxorder.py` | 不具合候補 #22、#24、#25 (DSP の状態が送る順に左右されるインサーション EFX のパラメーター) の実機の試験。 |
| `sc8850_hwtest_gtr3.py` | 不具合候補 #12 (GTR Multi 3 のディレイが設定より 448 ms 長い) の実機の試験: ウッドブロックを GTR Multi 1 と GTR Multi 3 に同じ設定で通す SMF。 |
| `sc8850_hwtest_lofi.py` | Build 0005 で聞こえた鳴りっぱなしの音 (2026-10-03) の実機の試験: デモ曲 01 WALL FIVE MIX を DIN で送ると、2823 Hz の飽和した音が残った。 |
| `sc8850_hwtest_meterout.py` | レベル / 数の出力 (tools/custom/sc8850_meterout.py) の実機の確かめ: レベルを画面の棒と、押し出しの頻度、数。 |
| `sc8850_hwtest_modewait.py` | GS リセット / GM1 On / GM2 On / XG On の後、どれだけ早く音色の選択と音が正しく鳴るか (第 97 回): 1 回ごとにクリック、モードのメッセージ、d ms 後に設定と 1 音。音の遅れ、d = 200 ms の回と比べたスペクトル (音色が採られたか失われたか)、8850SEQ が「切れ」に使うレベルの窓で判定する。 |
| `sc8850_hwtest_peqfreq.py` | 不具合候補 #19 (Stereo-EQ M1 の周波数の係数が切り捨てられ、315 Hz が 279 Hz 近くになる) の実機の試験。 |
| `sc8850_hwtest_replies.py` | local/bin/sysexio で実機の MIDI 出力が要る確かめ: `probe` (RQ1 の返事)、`assign` (#17 / #27 の Assign Mode の読み戻し)、`panel` (#28 / #29: [DEC]+[INC] が送るものを記録)。 |
| `sc8850_hwtest_revtime.py` | 不具合候補 #13 (GS の Reverb Time が 108 で頭打ち) の実機の試験: Reverb Time を変えてウッドブロックを 1 打ちずつ鳴らす SMF と、その録音の減衰の測り。 |
| `sc8850_hwtest_rxport.py` | 不具合候補 #26 (CHANNEL MSG RX PORT が、Rx を OFF にしたパートを再びオンにする) の実機の試験 |
| `sc8850_hwtest_sendpair.py` | 実機で #41 (第 100〜101 回): ポート A / C / ドラムでコーラス 127 と 0 の差を同じ設定 2 回の差と比べる。`--lend` は鳴っている A1 のセルを C1 が借りても A1 の音が変わらず、止めた後に残らないか。 |
| `sc8850_hwtest_servrate.py` | 不具合候補 #15 (負荷の下の SERV のボイス制御の頻度) の実機の試験: 試験の SMF とその録音の解析。 |
| `sc8850_hwtest_sweep.py` | 実機の掃き (第 91 回): EFX の種類 x 刺激のすべてを tools/hwtest/sc8850_hwtest_tail.py で (共通の刺激、USB の Part A)、1 回ごとに結果を 1 行。 |
| `sc8850_hwtest_tail.py` | 実機: コーラス / ディレイ / インサーション・エフェクトの尾がどう終わるかを録る (USB で設定と和音、ffmpeg で録音)。出力が数秒ちょうど 0 になったら止める (`--efx-type`、`--efx-param n=v`)。 |
| `sc8850_hwtest_usbflood.py` | #16 の試験: SC8850_USB_FLOOD.mid (ポート A にピッチ・ベンドを 1 秒 8000 回で 3 s、ポート B に 0.25 s ごとの音) と `measure` (ポート B の各音の遅れ)。 |
| `sc8850_hwtest_xgbridge.py` | XG -> GS の橋渡し (Build 0026) の実機の試し: SC8850_XG_BRIDGE.mid、区間ごとに訳した XG の機能を 1 つ。 |
| `sc8850_hwtest_xgbugs.py` | 第 66 回の XG モードのファームの不具合 (#31-#34) の実機の試験: SC8850_XG_BULK / DRUMEQ / PARTMODE / BANK / WRAP.mid。 |
| `sc8850_hwtest_xgextra.py` | XG の追加 (Build 0028) の実機の試し: SC8850_XG_EXTRA.mid、Velocity Limit / Pitch EG / ドラムの鍵ごとの Cutoff、Pitch Fine、EG Attack を 3 区間で。 |
| `sc8850_hwtest_xgkeep.py` | XG を保つ改造 (tools/custom/sc8850_xgkeep.py) とモードの表示 (tools/custom/sc8850_modedisp.py) の実機の試験。 |
| `sc8850_mapset.py` | ALL の INST MAP (機種の上限) を外から切り替える / 問い合わせる (改造版 Build 0152 から、第 117 回 2026-12-15)。 |
| `sc8850_vendorusb.py` | 純正の SC-8850 (USB が Roland 独自の Vendor の顔、専用ドライバーが要る) へ、ドライバーなしで USB の MIDI を送る (2026-10-21)。 |
| `sc8850_voicecheck.py` | エミュで曲を通して空きボイス (RAM 0x10004ac) を見る: ボイスの奪い合いを起こすかが分かる。 |
| `smfplay.swift` | SMF を CoreMIDI の行き先 (Build 0019 からのクラス準拠の USB ポート) へ鳴らす: `swiftc -O tools/hwtest/smfplay.swift -o local/bin/smfplay`。 |
| `sysexio.swift` | CoreMIDI の道具 (local/bin/sysexio に作る): 16 進 / `rq1:` / `dt1:` のメッセージを "Part A" などの行き先へ送り、SC-8850 の出口が返すものをすべて出す (Roland DT1 は解いて)。 |
| `usbhubreset.swift` | SC-8850 の中の USB ハブ (開発機の改造、BSH4U25BK をもとにしたもの、名前 "USB2.0 HUB") を Mac から立ち上げ直させる。 |

