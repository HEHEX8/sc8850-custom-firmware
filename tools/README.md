# tools — 用途別の目次

実行はプロジェクトのルートから `local/venv/bin/python tools/<分類>/<名前>.py`。各道具の先頭の説明 (docstring) に使い方がある。
分類をまたぐ import は tools/toolpath.py が解決する (各道具の先頭 2 行: `sys.path.insert(0, … '..')` と `import toolpath`)。
ROM の場所などマシン固有の設定は tools/common/paths.py (`local/paths.json` か環境変数 `SC8850_ROMS` で上書き)。

## common/ — 共通: ROM の場所、エミュレーター (xptrace) の駆動、SMF の再生、パネル操作

| 道具 | 説明 |
|---|---|
| `make_public.py` | 公開用の写しを作る (2026-12-16)。 |
| `paths.py` | Machine-specific locations for the tools, in one place. |
| `sc8850_panel_tour.py` | Opens every panel screen / SHIFT combo / power-on combo / hidden screen and saves LCD strips (docs/パネル操作.md). |
| `sc8850_stimulus.py` | One stimulus for the hardware and the emulator (round 89: comparisons must use identical conditions). |
| `sc8850_ui.py` | Drive the SC-8850 front panel in the emulator and collect LCD images and MIDI OUT. |
| `smf_multi_xptrace.py` | SC-8850 のエミュ (local xptrace) を K 台並べて SMF を鳴らし、出力を足して 32 kHz ステレオの WAV に書く (録音用、実機超え)。 |
| `smf_to_xptrace.py` | Plays a Standard MIDI File (format 0/1) through the instrumented SC-8850 emulator (local xptrace) |
| `tools_index.py` | tools/README.md の目次に載っていない道具を、各道具の頭の説明 (docstring か最初のコメント) の 1 行目から足す (2026-12-19)。 |
| `xp_probe.py` | White-box probing of the SC-8850 firmware: runs the board on 88lib through the local driver |
| `xp_ui.py` | Panel and LCD helpers for the instrumented SC-8850 emulator (local xptrace): press buttons, |
| `xptrace_probe.py` | SMF をエミュ (local xptrace) で鳴らし、台本の決まった標本の位置に xptrace の命令を差し込む (第 117 回、2026-12-15)。 |

## rom/ — ROM の解読: データ ROM・波形 ROM・ドラム・キット、音色モデル、定義ファイル (Domino ほか) の生成

| 道具 | 説明 |
|---|---|
| `extract_mu2000_map.py` | Extracts the XG (model 4C) and MU native (model 49) parameter change |
| `extract_mu2000_voices.py` | MU1000/MU2000 の取扱説明書 第 2 巻の XG Voice List (ノーマルボイス、2〜29 ページ) を表に起こす。 |
| `extract_sc8850_efx.py` | Insertion-effect (EFX) types and their parameters from the SC-8850 owner's manual (your |
| `extract_sc8850_program.py` | Reads what the SC-8850 control program (the 1 MiB ROM, R01678145 / sc8850_program.bin) |
| `make_domino_definition.py` | Domino instrument definition (音源定義ファイル) for the Roland SC-8850, built from this project's own analysis. |
| `make_module_definition.py` | Builds the app's sound module definition of the SC-8850 from the ROM analysis. |
| `make_sc8850_definition.py` | One definition of everything the SC-8850 does on MIDI input, put together from: |
| `make_sysex.py` | Builds instruments/SysEx.json, the SysEx address dictionary shared by all |
| `sc8850_images.py` | Extracts every picture in the ROMs as PNG: the program ROM's 779-entry LCD image catalog (fonts, instrument icons, ...) and the boot ROM's power-on logo. |
| `sc8850_kits.py` | The SC-8850's drum kits as the firmware sets them up: for every program of a map on the drum |
| `sc8850_partial_tables.py` | Which firmware table each partial parameter uses: patches Piano 1 (4-partial tone record 0, data ROM |
| `sc8850_rom.py` | Reads the SC-8850 data ROM (the 2 MiB one, R01561945 / sc8850_data.bin): tones, their |
| `sc8850_tone_decode.py` | Decodes the SC-8850 tone partial parameters (0x6e bytes each) by changing one byte at a |
| `sc8850_unpack.py` | Unpacks the SC-8850 wave ROM into playable files: every sample of the data ROM's sample table, |
| `sc8850_wave.py` | SC-8850 wave ROM: descrambled image (local/rom/stock/sc8850_wave.bin, the two XP dump-layout |

## firmware/ — ファームウェア (SH / サブ MCU) の解析: 関数地図、網羅調査、読み手の特定、負荷、アップデーター、740 逆アセンブラー

| 道具 | 説明 |
|---|---|
| `emu_probe.py` | Black-box probing of the SC-8850 firmware on the 88EmuCli emulation: each test resets the |
| `m740_dis.py` | Disassembler for the Mitsubishi 740 family (6502-based core of the SC-8850's M37640E8 USB/MIDI |
| `sc8850_bench.py` | CPU / bus timing on the hardware and in the emulator through the BENCH command (Build 0034+): `hw`, `emu IMAGE`, `compare`, `--load` (inside the SERV_RATE load section), `--rx` / `--gap` (the USB receive mailbox behind a SysEx flood). Rounds 74 / 75 calibrated the emulator's SH-2 and USB sub-MCU timing with it. |
| `sc8850_burst_profile.py` | Per-task / per-function time (timeline sampler) in a window of a song: the note-on path under load. |
| `sc8850_burstbench.py` | ノート・オンの塊の処理時間を短い合成の試験で測る (2026-10-21、発音の遅れのチューンナップ用)。エミュで、USB の 4 ポートに: |
| `sc8850_coverage_agg.py` | S=sys.argv[1] |
| `sc8850_coverage_work.py` | Coverage workloads for the SC-8850 firmware: each job boots the board with read and code traces on. |
| `sc8850_eramlab.py` | ERAM experiments on the module (round 88): the firmware loads the stock Stereo Delay (0x0150, ERAM on, its program |
| `sc8850_funcmap.py` | Function map of the SC-8850 firmware (internal SH7016 ROM at 0x000000, program flash at 0x200000): |
| `sc8850_latency.py` | Note-on latency of the SC-8850 under load, in the emulator: a song plays on USB port A while a probe |
| `sc8850_load.py` | Where the SC-8850's SH spends its time: statistical PC sampling in the emulator (xptrace 'profile', |
| `sc8850_lostnotes.py` | 鳴らずに消えた音を数える (エミュ、2026-10-22)。曲を流しながら音の構造体 (36 B、0x1039xxx) への書き込みを記録し、割り当てた音ごとに |
| `sc8850_lspdump.py` | Reads the module's insertion-effect DSP (LSP) through the custom firmware's command 30 0C (Build 0040+): the host space 0x000-0x1ff (ring, program) as 24-bit words (`dumplsp` format), or `--sweep` (address 0 read 512 times, one read a sample: the ring's offsets in turn); optional setup (`--efx-type`, chord, `--wait`, `--no-notes`); `emu` runs the same messages in the emulator. |
| `sc8850_lspprobe.py` | Measures the module's LSP instruction by instruction: test programs through LSPWRITE (30 0D, Build 0041+), results read back with the sweep of 30 0C; the same messages in the emulator, side by side (`hw` / `emu IMAGE` / `both IMAGE`, `--set N`). |
| `sc8850_lsptrack.py` | Records one LSP ring cell every sample on the module (round 89): five probe words at the end of the running program |
| `sc8850_midi_probe.py` | Probes which MIDI messages the SC-8850 firmware acts on, on the 88EmuCli emulation |
| `sc8850_readers.py` | Who reads a ROM / RAM range: runs the coverage workloads (tools/firmware/sc8850_coverage_work.py) with |
| `sc8850_romdump_recv.py` | ROM 吸い出し版 (R 系列、命令 30 10) に内蔵ブート ROM・データ ROM・波形 ROM を読ませて受け取る。`probe` (少しずつ読んで窓の形と待ちを確かめる) / `dump boot|data|wave OUT` (16 KiB ずつ、和と番号を確かめ欠けは頼み直し、手元の像と照らす。`--emu IMAGE` で試験)。PC 側は local/bin/midistream。 |
| `sc8850_updater.py` | Decodes the SC-8850 MIDI updater (erase.mid + p0000.mid .. p0015.mid) into the 1 MiB program |
| `sc8850_updater_emu.py` | Runs a MIDI updater (erase.mid + block SMFs) through the emulator the way the module takes it: |
| `sc8850_usbflash_send.py` | Updates the program flash over USB through the custom firmware's writer (Build 0033+): reads the module's page hashes, sends only what differs (word differences against the matching build under local/builds/, else whole 4 KiB pages), commits, checks the hashes after the reboot. `hash [IMAGE]` / `send IMAGE`. When the differences do not fit the module's 80 KiB staging area, only the first blocks go; run `send` again for the rest. |
| `sc8850_usbflash_steps.py` | USB の書き換えで、差の大きい版へ移るときの途中の像を作る (2026-12-19)。 |
| `sc8850_usblog_read.py` | 調べる版 (tools/custom/sc8850_usblog.py) の記録を PEEK (30 0A) で読んで並べる: 時刻 (起動からの ms)・種類・値。 |
| `sc8850_usbrate.py` | SH states per USB-MIDI packet (display SysEx / F8 / CC paced or in bursts on USB port A), busy time above idle, per task and function. |
| `sc8850_workarea.py` | Which bytes of the SERV work areas (0x1004b78, 248 B; 0x1004c7a, 68 B) the internal-ROM voice code reads |
| `sc8850_xpprobe.py` | Measures the XP effects DSP's multiply rounding on the module (#37): a test program in XP chip 1 through poke, results read back through peek, then reset; the same messages in the emulator (`--round`). |
| `sh_dispatch.py` | Follows a compiled switch (a chain of compares and branches on one register) for each case value with a |

## dsp/ — エフェクト DSP (LSP / XP DSP): 逆アセンブラー、シミュレーター、パラメーター → 係数の表と数式

| 道具 | 説明 |
|---|---|
| `build_lspsim.sh` | Builds tools/dsp/liblspsim.dylib (gearmulator's LSP interpreter for tools/dsp/lspfast.py). |
| `lsp_dis.py` | Disassembler for the SC-8850 effect DSP (Fujitsu MB87837 "LSP") microcode, following the |
| `lsp_fixsearch.py` | scattered DC-blocker correction search (round 89): T = R[y] at g; V = 2 at f1; V += R[s] at f2; jmp.nonneg T at J -> |
| `lsp_realstate.py` | Run an EFX program in the LSP model from the state the emulator really has after loading it (xptrace |
| `lsp_relayout.py` | Re-schedule a region of an EFX (LSP) program so that a DC-blocker correction fits inline (dependencies: ring cells, accumulator producers incl. parameter slots that may switch off, ERAM windows, imm50); every schedule is judged by lsp_sim against the ideal correction over coefficient variants. docs/LSP再配置ビルド検討.md |
| `lsp_signfix.py` | Placement search for the jump-free DC-blocker correction (round 89, lsp_blockfix.sign_fix): s += 2 when y < 0 from low-byte floors (FORM=2: floor(y / 2^22)), placed in free words mid-program; judged by lsp_sim against the ideal correction, hardware hazards (words right after low-byte / MUL-lo words) kept out. |
| `lsp_sim.py` | Sample-exact model of the SC-8850 effect DSP (Fujitsu MB87837 "LSP"), a port of gearmulator's reference |
| `lsp_validate.py` | Decide per EFX program whether the lsp_blockfix result is kept: run each EFX type that uses the program |
| `lspfast.py` | ctypes wrapper of tools/dsp/liblspsim.dylib (gearmulator's LSP interpreter, built by tools/dsp/build_lspsim.sh): |
| `lspsim.cpp` | behind a C interface for ctypes (tools/dsp/lspfast.py). Build: tools/dsp/build_lspsim.sh |
| `sc8850_efx_coef.py` | Formulas behind the insertion EFX parameter -> coefficient tables (program ROM 0x227f9a-0x22f380, |
| `sc8850_efx_display.py` | Every insertion EFX parameter value as the SC-8850's own panel shows it (exercises the EFX parameter display |
| `sc8850_efx_display_check.py` | Checks the EFX parameter display table collected by tools/dsp/sc8850_efx_display.py: per list item, the distinct |
| `sc8850_efx_tables.py` | Which ROM tables each insertion-effect parameter uses: for every EFX type and each of its 20 parameters, writes values 0, 8, ... 120, 127 (GS 40 03 03+p, a note sounding, 150 ms each) with xptrace |
| `sc8850_lsp_params.py` | Where each insertion-effect parameter lands in the effect DSP: for every EFX type and parameter, |
| `sc8850_sysfx_params.py` | Where each GS system-effect parameter (Reverb 40 01 30-37, Chorus 38-40, Delay 50-5A, EQ 40 02 00-03) |
| `xp_dsp_dis.py` | Disassembler for the effects DSP inside the XP tone chips (SC-8850 system Reverb / Chorus / |

## custom/ — 改造ファームウェア: ビルド、回帰検査、改造の各部品、不具合の修正 (sc8850_bugfix.py)

| 道具 | 説明 |
|---|---|
| `dist_fake_sc8850.swift` | 配布の道具を Mac で試す偽の SC-8850 (CoreMIDI の仮想ポート "SC-8850 Part A" で吸い出しに答え、"Fake DIN" で届いた通を記録)。`--drop` で通を捨てる、`--gap` で通の間隔。仮想ポートは数秒ごとに CoreMIDI が数秒まとめて捨てる (実機の経路とは別、道具の頼み直しで越える)。 |
| `dist_patcher_template.py` | SC-8850 改造ファームウェア @NAME@ を、Roland 純正のプログラム・アップデーターから作る道具。 |
| `dist_patcher_win.c` | SC-8850 改造ファームウェアを Roland 純正のプログラム・アップデーターから作る道具 (Windows 版)。 |
| `dist_win_shim/dist_win_shim.c` | 試験用の層の中身: tools/custom/dist_patcher_win.c (Windows 版の配布の道具) を Mac で動かす。 |
| `lsp_blockfix.py` | Fix the insertion EFX's input DC blockers at the source (bug candidate #14, LSP side). |
| `lsp_tailfix.py` | Second step of the EFX source fix (after tools/custom/lsp_blockfix.py): decaying recursions (first-order high / |
| `sc8850_allmeter.py` | ALL-screen meter bars drawn directly (PART< + PART> together; 16-A / 32-AB / 32-CD / 64PART). |
| `sc8850_bitmap_mux.py` | 曲の SMF に液晶の動画 (連番の白黒画像) を混ぜる。映像の量はコマごとに曲の重さで決める (改造ファームの 21 / 22、本体はそのまま)。 |
| `sc8850_bitmap_sysex.py` | A 160 x 64 image as the SC-8850's stock full-screen bitmap SysEx (no firmware change needed), for trying a start-up |
| `sc8850_bitmapfx.py` | Faster bitmap display over MIDI (custom firmware): extra addresses for the display SysEx (Roland model ID 0x45, DT1), |
| `sc8850_blitfast.py` | 液晶の裏の絵へ 1 ビットの絵 (文字など) を描く 0x27380c を速くする (2026-12-19、Build 0170、開発版)。 |
| `sc8850_bootdiag.py` | Boot-time diagnostics (measurement build, not for everyday use): time stamps of the start-up steps shown on the |
| `sc8850_bootretry.py` | 起動時のサブ MCU との挨拶に時間切れと立ち上げ直しを足す (2026-10-21、開発版のみ。実機の試験はまだ)。 |
| `sc8850_bugfix.py` | Fixes for confirmed SC-8850 firmware bugs (docs/不具合候補.md). |
| `sc8850_bugfix2.py` | Round 70 fixes (Build 0029): #22 Stereo Flanger Feedback coefficient rewritten after the type's update function (table entry 0x226fa4), #24 Bass Multi OD Amp no longer mutes the EQ Mid word (pool 0x25e1fa), #35 queue post 0x25a846 drops posts to queues that do not exist (queue 5 with the rear switch at MIDI). |
| `sc8850_bugfix3.py` | 確定した不具合の修正の第 3 束 (2026-12-16、Build 0154、docs/不具合候補.md)。 |
| `sc8850_bugfix4.py` | 確定した不具合の修正の第 4 束 (2026-12-16、Build 0156、docs/不具合候補.md)。 |
| `sc8850_build_check.py` | Regression check of a custom program image against a reference build in the emulator, before it goes to the |
| `sc8850_build_custom.py` | Builds a custom SC-8850 program image: the DC fix (tools/custom/sc8850_dcfix_patch.py image --no-routine: the XP0 / XP1 |
| `sc8850_build_stockusb.py` | ほぼ純正の SC-8850 プログラム ROM を組む (S 系列、2026-12-19)。純正の動きを実機で確かめるための像。 |
| `sc8850_dcfix_patch.py` | Firmware patch for bug candidate #14 (the effects' idle DC): a routine in free program flash that |
| `sc8850_dcfix_try.py` | Try DSP patches against the idle-DC limit cycle (bug candidate #14) in the emulator: apply host |
| `sc8850_dispfast.py` | Lighter play-screen refresh: the 20 Hz meter refresh 0x293cd2 reads, for each of the 16 shown parts, the |
| `sc8850_dist.py` | 配布物を作る: 改造版の像を純正アップデーターからの差分 (写しと新しいバイト) として、標準ライブラリだけの Python 1 本 (ひな形 `dist_patcher_template.py`) と Windows の exe (`dist_patcher_win.c`、kernel32 / shell32 / winmm、XP 以降) に。道具はアップデーターを書き出す・DIN で流す (`--din`)・ROM を吸い出す (`--dump`)。`--check` / `--sfx` で照合、`--shim-test DIR` で exe と同じ C を Mac 向けに (`dist_win_shim/`)。 |
| `sc8850_divfast.py` | Faster divisions in the ALL screen (PART< + PART> together; 16-A / 32-AB / 32-CD / 64PART meters). |
| `sc8850_drawfast.py` | Faster LCD drawing primitives: the frame buffer (0x10549f0) packs 6 dots per byte (27 bytes per dot row), so |
| `sc8850_efxswitch.py` | EFX の切り替えを速くする試し (2026-10-20、sc8850_efxwait.py の続き。エミュで攻めて、効く組み合わせを選ぶ)。 |
| `sc8850_efxwait.py` | EFX の設定の空ループの待ちを実時間で打ち切る (2026-10-20、jks_main.mid の 3:08 で A02 が鳴らない件)。 |
| `sc8850_fastcopy.py` | SERV speed-ups (bug candidate #15), all in free program flash at 0x2b4000: |
| `sc8850_fastparam.py` | Speed-up of the parameter read / range functions (0x296d52 value, 0x297ce4 range; used by the panel's |
| `sc8850_flashscreen.py` | USB の書き換えの画面 (2026-12-19): 書き換え中・完了・失敗の 3 枚を、純正のプログラム ROM のアイコンとフォントで組む。 |
| `sc8850_hdrskip.py` | ALL-screen title redrawn only when it changed. |
| `sc8850_lcdfast.py` | 液晶の絵を送る前の写しを内蔵 ROM の写しで (2026-12-19、Build 0167、開発版)。 |
| `sc8850_lcdoff.py` | 液晶の表示を止める (Build 0158、第 118 回、開発版だけ)。F1 と F4 を同時に押すと液晶が消え (バックライトはそのまま)、もう一度押すと戻る。 |
| `sc8850_levelfast.py` | パートのメーターのレベル 0x204e90 を詰めた形に (2026-12-19、Build 0168、開発版)。 |
| `sc8850_make_updater.py` | Builds SC-8850 MIDI updater files (the format of the Roland updater, tools/firmware/sc8850_updater.py) |
| `sc8850_mapcap.py` | ALL モードの INST MAP を「その機種として鳴らす」指定にする (2026-10-25、ユーザーの依頼)。 |
| `sc8850_meterfps.py` | Level meters at 40 updates a second instead of 20 (play screen and ALL screen). |
| `sc8850_meterloop.py` | 演奏画面のメーターの 1 回分 0x293cd2 を 1 つのループに書き直す (2026-12-19、Build 0169、開発版)。 |
| `sc8850_meterout.py` | Part level meters (64 parts, what the play screen's bars show) and input stall counts (USB 5 ms waits, DIN Buffer Full) out over USB: commands 30 0E / 30 0F through the USB flash handler, optional pushes on MAIN's 25 ms tick (Build 0064, round 93). |
| `sc8850_modedisp.py` | Show the current system mode (GS / GM1 / GM2 / XG) on the SC-8850's play screen. |
| `sc8850_mods.py` | All program-ROM modifications of the custom firmware beyond the DC fix, applied together: |
| `sc8850_notefast.py` | USB のノート・オン / オフを SCRX を通さずに ASGN のリングへ (2026-10-21、Build 0100。実機は未試験)。 |
| `sc8850_notefix.py` | Fix for the voice-stealing hang (bug #30, round 65): the flash candidate-search tables 0x200400 / 0x20040c / 0x200418 go through stubs that repair a part's dangling current note (key 127 never re-selected by internal ROM 0x66c4) before 0x7258's null-voice fallback. |
| `sc8850_obefast.py` | USB のサブ MCU (M37640) が SH へ USB-MIDI のパケットの 2〜4 バイト目を渡す OBE 割り込みを短くする (2026-10-21、Build 0101。 |
| `sc8850_peqfix.py` | #19 fix (round 71, Build 0031): regenerates c2 / c3 / c5 of every parametric EQ record (Stereo-EQ M1 / M2 and the Spectrum bands, 0x22c74a-, 17 steps x 25 gains x 5 Q) from the RBJ peaking EQ at the displayed frequency, F table kept; `--report` prints stock vs fixed peak / error per step. |
| `sc8850_playmeter.py` | Play-screen meter bars drawn in one pass (the 16-part screen's level meters). |
| `sc8850_pronfast.py` | PRON's note-on request handling without the pointless copies (note-on latency). |
| `sc8850_ramswap.py` | 内蔵 RAM の割り振りを変える (2026-12-19、Build 0171、開発版、案 A)。 |
| `sc8850_rectfast.py` | Faster filled / cleared rectangles on the LCD frame buffer. |
| `sc8850_resetfast.py` | Faster GS reset (round 96, Build 0067): long copies in place of the internal ROM's byte copy 0x840 on the reset path, the drum-set copy 0x7abc cloned into flash, the 0xff fill 0xb6fe and the part clear 0x21f384 in longs. 60 -> 39 ms in the emulator, RQ1 after a reset answered in 63.5 -> 40.9 ms on the module. |
| `sc8850_ringclear.py` | Fix for bug #38 (round 91): an EFX change starts the new program on the LSP ring the previous effect left. |
| `sc8850_romdump.py` | ROM 吸い出し版だけに入れる命令 30 10: CPU のバス (内蔵ブート ROM、データ ROM) か XP の波形 ROM の窓を 256 B ずつ読み、割り込みを止めて USB のサブ MCU の郵便箱へ直接 SysEx で流す。 |
| `sc8850_sendlend.py` | #41 の修正 (第 101 回、Build 0069): 何も運んでいないパート A / B のセルを、コーラスとディレイの両方を使うポート C / D の旋律パートに貸す。発音時の分かれ道 0x206f7e とエフェクトの状態の表 0x23ec04 を差し替え、セルの係数の目標を借り手の値にし、ボイスのレベルを見回りで合わせる (送り先はセルから外さない)。 |
| `sc8850_servram.py` | Hot code of the SERV and PRON tasks run from on-chip RAM (bug candidate #15 and the note-on latency). |
| `sc8850_servtight.py` | SERV の 1 巡で、負荷によらず毎回払う分を詰める (2026-12-17、第 118 回、Build 0159、開発版)。 |
| `sc8850_slotskip.py` | SERV の枠の処理のうち、結果が変わらないものを飛ばす (2026-10-21、ユーザー: 「賭けに出よう」。実機は未試験)。 |
| `sc8850_speedtest.py` | Checks and measures an SH speed-up patch (xptrace 'progpatch' lines) in the emulator: |
| `sc8850_speedup.py` | All SH speed-ups together (tools/custom/sc8850_fastcopy.py: SERV state copies and idle slots; |
| `sc8850_splash.py` | Custom start-up screen: the program firmware shows its own 160 x 64 image after the stock logo. |
| `sc8850_stackfit.py` | ASGN のスタックを内蔵 RAM に戻す (2026-10-21、発音の遅れのチューンナップ)。 |
| `sc8850_stealbatch.py` | 奪い取りの 1 段目を一括で回す (2026-10-21、発音の遅れのチューンナップ。実機は未試験)。 |
| `sc8850_submcu_pll.py` | **使わない** (実機の Build 0075 で電源投入でも USB が立ち上がらなくなった、local/builds/build75/README.md)。 |
| `sc8850_submcu_trace.py` | 調べる版 (2026-10-18): USB のサブ MCU に途中経過を事象として SH へ送らせる (SH 側は sc8850_usblog.py が全部の事象のバイトを記録)。 |
| `sc8850_tcbmove.py` | RTOS の管理区画を並べ替えて内蔵 RAM を空け、SERV の枠のループを内蔵 RAM に置く (2026-12-19、Build 0172、開発版)。 |
| `sc8850_usbfast.py` | Cheaper USB-MIDI input on the SH (round 63): lean MBI interrupt, inlined drain loop, RTOS flags only when not pending, 8 B event copy as longs. |
| `sc8850_usbflash.py` | Program-flash update over USB (custom firmware): display SysEx 30 cc 00 (BEGIN / STORE / STATUS / HASH / COMMIT) stages records in DRAM, COMMIT erases and writes only the changed 64 KiB blocks from a DRAM copy of the writer, re-locks, and resets by the watchdog. |
| `sc8850_usblog.py` | 調べる版 (2026-10-18): USB のサブ MCU との起動時の挨拶と USB の事象を DRAM に記録する。ウォッチドッグの再起動の後に |
| `sc8850_usbmidi.py` | Class-compliant USB MIDI for the SC-8850 (custom firmware): the USB / MIDI sub-MCU's descriptors are changed so that |
| `sc8850_usbout.py` | Cheaper USB-MIDI output (round 94): the USB task writes bytes while polling IBF and takes the next packets itself instead of one interrupt and task switch a byte; the mailbox interrupt returns at once when its flag is pending (Build 0065). |
| `sc8850_usbreattach.py` | **使わない** (実機の Build 0074 で悪化: 抜き差ししても戻らなくなった、local/builds/build75/README.md)。 |
| `sc8850_xferscreen.py` | USB の転送中・ROM の吸い出し中の画面 (2026-12-19、開発版だけ)。 |
| `sc8850_xgbank.py` | XG モードの音色・キットの選び方を MU に近づける (第 106 回)。データ ROM の XG 版 xg2 (tools/custom/sc8850_xgdata.py) と組む。 |
| `sc8850_xgbridge.py` | XG -> GS bridge (round 67): XG parameters the firmware ignores (Variation / Insertion effects, chorus / reverb / EQ parameters, sends) are translated into GS DT1 messages posted to the panel's virtual MIDI input. |
| `sc8850_xgcho.py` | XG の Chorus を MU1000 に合わせる (第 112 回、校正の表は local/definitions/xg_chorus_calib.json、作り方は local/analysis/xg_calib/cho_fit.py)。 |
| `sc8850_xgdata.py` | データ ROM (R01561945、sc8850_data.bin) の XG の表 (マップ 9 = LSB 119) を MU に近づけた像を作る。 |
| `sc8850_xgdisp.py` | XG の表示メッセージ (Display Letter 06 00 00〜1F、Display Bitmap 07 00 00〜2F) を 8850 の液晶に出す (2026-10-22、ユーザー |
| `sc8850_xgextra.py` | XG extras (round 69, Build 0028) and the fix for bug #34 (XG Bank MSB / LSB per part, Detune bytes applied alone): XG parameters without a GS counterpart (Velocity Limit, Pitch EG, drum per-key Pitch Fine / Cutoff / Resonance / EG) kept in RAM tables (set to neutral by XG On / GS reset, magic-guarded) and applied in the note-on gate (0x209920) and PRON's partial copy (pool 0x206ea0); drum setup handler table 0x201a50 entries for 01 / 0B-0F. |
| `sc8850_xginit.py` | UTIL > INIT の Initialize の一覧に「Initialize XG」を足す (2026-10-23、ユーザー「UTIL > INIT > の Initialize メニューに XG も追加して」)。 |
| `sc8850_xgkeep.py` | Keep the hidden XG mode while the front panel is used. |
| `sc8850_xgnrpn.py` | XG モードで、XG だけのドラムの NRPN (14 rr Cutoff、15 rr Resonance、16 rr Attack、17 rr Decay、19 rr Pitch Fine) を効かせる (2026-10-23)。 |
| `sc8850_xgrev.py` | XG の Reverb を MU1000 に合わせる (第 111 回、校正の表は local/definitions/xg_reverb_calib.json、作り方は local/analysis/xg_calib/rev_fit.py)。 |
| `sc8850_xgvar.py` | XG の Variation を MU1000 に合わせる (第 112 回)。まず Delay 系 (DELAY L,C,R / DELAY L,R / ECHO / CROSS DELAY)。 |
| `sc8850_xgvol.py` | XG モードの CC7 (Volume) に音色ごとの倍率を掛ける (第 112 回、データ ROM の写しで直しきれなかった XG の音色の大きさ)。 |
| `sh2asm.py` | A small SH-2 text assembler (mnemonics, literal pools / `.pool`, branch range checks) for new firmware stubs (sc8850_bitmapfx.py uses it). Refuses a PC-relative load (`mov.w` / `mov.l #`, `mova`) in a delay slot: the SH-2 takes that PC from the branch destination + 2, not from the slot's own address (round 68, the Build 0024-0026 freeze). |
| `sh2dis.py` | SH-2 disassembler for the program ROM (the whole SH-2 set, table-driven; PC-relative literals resolved, branch targets shown): `sh2dis.py IMAGE 0x271088 [COUNT]`. Round 90 (the LSP loader / EFX switch steps). `--cpu sh3` / `sh3dsp` と `--base` で SH-3 / SH3-DSP も読む (SD-90 の本体用。SD-90 の解析は ~/Claude/SD90_Analysis へ移した (2026-10-17))。 |

## bughunt/ — 不具合探し: エラー検出、ファズ、全値掃引、設定の順番・初期化の検査

| 道具 | 説明 |
|---|---|
| `sc8850_bank_sweep.py` | Exhaustive bank/program select sweep: for each system mode, MSB, LSB and program number, |
| `sc8850_bulk_check.py` | Bulk dump round trip: every parameter moved, RQ1 dump of each size captured, Initialize All, dump sent back, values compared. |
| `sc8850_clobber_check.py` | Parameter side-effect check (bug hunt, the kind of bug #17 was) |
| `sc8850_efx_init_check.py` | EFX type initialisation check (bug hunt): after an EFX type is selected, is every parameter's DSP state what its |
| `sc8850_efx_order_check.py` | Order-dependence check of the insertion EFX parameters (bug hunt): for each EFX type, sets all 20 parameters to |
| `sc8850_efx_silence.py` | Does the output return to digital silence after each of the 65 insertion-effect types (24-bit emulator output, 30 s after a chord)? `--sys0` closes the reverb / chorus / delay outputs to tell the EFX's own residual from the system effects'. |
| `sc8850_efx_stuck.py` | Which LSP ring cells stay nonzero after an EFX's tail (round 89): the shared stimulus (tools/common/sc8850_stimulus.py, |
| `sc8850_errwatch.py` | Detects the SC-8850 firmware's own error reports while the emulator plays MIDI: the assertion |
| `sc8850_fuzz.py` | Random MIDI fuzzing of the SC-8850 firmware in the emulator, judged by the firmware's own error |
| `sc8850_order_check.py` | Order-dependence check of the GS system effect parameters (bug hunt, the kind of bug #20 was): for every pair of |
| `sc8850_panel_fuzz.py` | Coverage-guided front-panel fuzzing of the SC-8850 firmware in the emulator (bug hunt) |
| `sc8850_param_sweep.py` | Exhaustive SysEx parameter sweep: writes every value to every parameter ID (local/definitions/ |
| `sc8850_path_check.py` | Control-path equivalence check (bug hunt): GS NRPNs vs the SysEx parameters they stand for |
| `sc8850_reset_check.py` | Reset completeness check (bug hunt, the kind of bug candidate #5 was) |
| `sc8850_send_check.py` | [DEC]+[INC] individual send on every tab: checksum, address and value of each message against the getter. |
| `sc8850_send_routing.py` | ボイスの送り 4 本の行き先とコーラス / ディレイの片方落ち (#41) をエミュで確かめる (第 100 回): パートごとの 4 本目のセル、ポート A / C / ドラムでディレイがあるときのコーラスの効き。 |
| `sc8850_sysfx_silence.py` | The same question for the system effects on their own (no EFX): reverb characters x times, chorus / delay macros x default / maximum feedback (`--fbmax` with a long `--tail`). |
| `sc8850_usersettings_check.py` | User Settings round trip: every parameter moved, WRITE from the panel, then GS reset / LOAD / Startup = User reboot compared. |
| `sc8850_xg_check.py` | XG-mode SysEx checks (bug hunt, round 66; docs/不具合候補.md #31-#34): bulk dumps, drum setup addresses, part mode vs drum setup, bank buffer; `--fix` expects the fixed firmware, `--wrap` reproduces the crash, `--bridge` adds the XG -> GS bridge. |
| `sc8850_xg_sweep.py` | Exhaustive XG parameter sweep (local/definitions/xg_address_map.txt, the MU2000 map, a superset of what the |
| `sc8850_xgdata_check.py` | XG のデータ ROM の改造 (tools/custom/sc8850_xgdata.py) をエミュで確かめる。 |
| `sc8850_xgextra_check.py` | Checks the XG extras (sc8850_xgextra.py) in the emulator: storage (single bytes and a bulk), neutral after GS reset, Velocity Limit, drum Pitch Fine / Cutoff / Resonance / Attack, Pitch EG (`SC8850_ROMS=roms_dir`). |

## hwtest/ — 実機テストの作成と録音の測定 (local/hwtest/ の .mid を作る)

| 道具 | 説明 |
|---|---|
| `audiorec.swift` | 音声の入力を CoreAudio の AudioQueue で直接録る (2026-10-22、第 112 回)。 |
| `make_std_tests.py` | GS / GM1 / GM2 / XG の規格ごとのテスト曲 (各 10〜12 秒、区間ごとにマーカー) と区間の説明 README.md を local/hwtest/std_tests/ に作る。録り比べで音源がどの規格の機能に応えるかを見分ける。XG はヤマハ純正 (MU2000) の仕様で組む。 |
| `make_xg_probe.py` | XG の実装の深掘り: XG のメッセージを 1 項目ずつ前と後に同じ音で確かめる SMF (パート・ボイス・ドラム / エフェクト・システム × XG System On / GM System On) を local/hwtest/xg_probe/ に作る。`--measure` で録音を項目ごとに測る (音程の比、音量、左右、明るさ、余韻ほか)。 |
| `make_xg_var_param_probe.py` | 同じ値になった XG のヴァリエーションの種類が中で同じ効果かを、パラメーター 1 を変えて確かめる SMF (xgvarp_delay / chorus / reverb) を作る。`--measure` でこだまの時刻、うねりの速さ、余韻の減り方を測る。 |
| `make_xg_var_probe.py` | XG のヴァリエーションの 98 種 (MU2000 の一覧) を 1 つずつ INSERTION 接続でパート 1 に挿し、前と後に同じフレーズを鳴らす SMF (xgvar_1〜3) を作る。`--measure` で録音を種類ごとに測る (近さ、音量差、明るさ、余韻、左右、揺れ)。 |
| `midistream.swift` | CoreMIDI の接続を張ったまま、標準入力の 1 行ごとに送り、受けた SysEx を 1 行ずつ書く (local/bin/midistream に)。長いやり取り (ROM の吸い出し) 用。 |
| `sc8850_debug_entry.py` | Test data for the real SC-8850: SMFs that reach the hidden DEBUG MAIN screen through firmware |
| `sc8850_demo64.py` | A 64-part demo song (4 ports x 16 channels, SMF port meta) for the USB Part A-D route. |
| `sc8850_drag64.py` | あえてもたる 64 パートのデモ (SC-8850)。WALL64 / HOCKET64 の逆で、128 ボイスを使い切って奪い取り (ボイス・スティール / |
| `sc8850_hocket64.py` | 64-part demo within the voice limit: melody, bass and chords passed note by note across the parts (hocket). |
| `sc8850_hwburst.py` | 実機でノート・オンの塊の遅れを音で測る (2026-10-21、発音の遅れのチューンナップ)。 |
| `sc8850_hwrec.py` | 実機で SMF を鳴らしながら、デジタル出力 ("SC-8850 Capture"、32 kHz、CoreAudio から local/bin/audiorec で) を録る (第 117 回、2026-12-15)。 |
| `sc8850_hwtest_chofb.py` | Hardware test for bug candidate #20 (changing the GS Delay time silently zeroes the Chorus |
| `sc8850_hwtest_drumassign.py` | Hardware test for bug candidate #27 (drum set re-selection puts a drum part's Assign Mode back to 1) |
| `sc8850_hwtest_drumsetsend.py` | Hardware test for bug candidate #28 (drum screen set-number send carries part A01's tone) |
| `sc8850_hwtest_efxorder.py` | Hardware test for bug candidates #22, #24 and #25 (insertion EFX parameters whose DSP state depends on the order they are |
| `sc8850_hwtest_gtr3.py` | Hardware test for bug candidate #12 (GTR Multi 3 delay 448 ms longer than set): an SMF that plays |
| `sc8850_hwtest_lofi.py` | Hardware test for the stuck tone heard on Build 0005 (2026-10-03): demo song 01 WALL FIVE MIX sent over DIN left |
| `sc8850_hwtest_meterout.py` | Hardware check of the level / count output (tools/custom/sc8850_meterout.py): levels against the screen's bars, push rates, counts. |
| `sc8850_hwtest_modewait.py` | How soon after a GS reset / GM1 On / GM2 On / XG On a tone select and note sound right (round 97): per trial a click, the mode message, d ms later the setup and a note; judged by the note's lateness, its spectrum against the d = 200 ms trial (tone taken or lost) and the level window 8850SEQ uses for "cut". |
| `sc8850_hwtest_peqfreq.py` | Hardware test for bug candidate #19 (Stereo-EQ M1 frequency coefficient truncated, so 315 Hz |
| `sc8850_hwtest_replies.py` | Checks needing the module's MIDI output through local/bin/sysexio: `probe` (RQ1 reply), `assign` (#17 / #27 Assign Mode read back), `panel` (#28 / #29: log what [DEC]+[INC] sends). |
| `sc8850_hwtest_revtime.py` | Hardware test for bug candidate #13 (GS Reverb Time saturates at 108): an SMF that plays one |
| `sc8850_hwtest_rxport.py` | Hardware test for bug candidate #26 (CHANNEL MSG RX PORT turns an Rx-OFF part back on) |
| `sc8850_hwtest_sendpair.py` | 実機で #41 (第 100〜101 回): ポート A / C / ドラムでコーラス 127 と 0 の差を同じ設定 2 回の差と比べる。`--lend` は鳴っている A1 のセルを C1 が借りても A1 の音が変わらず、止めた後に残らないか。 |
| `sc8850_hwtest_servrate.py` | Hardware test for bug candidate #15 (SERV voice-control rate under load): a test SMF and the analysis of |
| `sc8850_hwtest_sweep.py` | Hardware sweep (round 91): every EFX type x stimulus through tools/hwtest/sc8850_hwtest_tail.py (the shared stimulus, |
| `sc8850_hwtest_tail.py` | Hardware: records how a chorus / delay / insertion-effect tail ends (setup + chord over USB, ffmpeg capture), stopping once the output has been exactly 0 for a few seconds (`--efx-type`, `--efx-param n=v`). |
| `sc8850_hwtest_usbflood.py` | #16 test: SC8850_USB_FLOOD.mid (port A pitch-bend flood at 8000/s for 3 s, port B notes every 0.25 s) and `measure` (each port B note's delay). |
| `sc8850_hwtest_xgbridge.py` | Hardware demo of the XG -> GS bridge (Build 0026): SC8850_XG_BRIDGE.mid, one translated XG feature per segment. |
| `sc8850_hwtest_xgbugs.py` | Hardware tests for the XG-mode firmware bugs of round 66 (#31-#34): SC8850_XG_BULK / DRUMEQ / PARTMODE / BANK / WRAP.mid. |
| `sc8850_hwtest_xgextra.py` | Hardware demo of the XG extras (Build 0028): SC8850_XG_EXTRA.mid, Velocity Limit / Pitch EG / drum per-key Cutoff, Pitch Fine, EG Attack in three segments. |
| `sc8850_hwtest_xgkeep.py` | Hardware test for the XG-keep modification (tools/custom/sc8850_xgkeep.py) and the mode display (tools/custom/sc8850_modedisp.py): |
| `sc8850_mapset.py` | ALL の INST MAP (機種の上限) を外から切り替える / 問い合わせる (改造版 Build 0152 から、第 117 回 2026-12-15)。 |
| `sc8850_pop64.py` | A pop song on all 64 parts (intro / verse / pre / chorus / bridge / last chorus up a tone / outro), choruses filled to just under 128 voices. |
| `sc8850_vendorusb.py` | 純正の SC-8850 (USB が Roland 独自の Vendor の顔、専用ドライバーが要る) へ、ドライバーなしで USB の MIDI を送る (2026-10-21)。 |
| `sc8850_voicecheck.py` | Free voices (RAM 0x10004ac) through a song in the emulator: shows whether it forces voice stealing. |
| `sc8850_wall64.py` | 64-part demo that fills the voices to just under 128 (min 2 free, no stealing): staggered voice-led pads, short release tails, a quiet downbeat. |
| `smfplay.swift` | Plays SMFs to a CoreMIDI destination (the class-compliant USB ports of Build 0019+): `swiftc -O tools/hwtest/smfplay.swift -o local/bin/smfplay`. |
| `sysexio.swift` | CoreMIDI tool (build to local/bin/sysexio): sends hex / `rq1:` / `dt1:` messages to a destination such as "Part A" and prints everything the SC-8850 sources send back, Roland DT1 decoded. |
| `usbhubreset.swift` | SC-8850 の中の USB ハブ (開発機の改造、BSH4U25BK をもとにしたもの、名前 "USB2.0 HUB") を Mac から立ち上げ直させる。 |

