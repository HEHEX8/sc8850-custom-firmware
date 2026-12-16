# G0007 (汎用版、Build 0156 から) — 2026-12-16、エミュで確認、実機へ書き込んで確認

作り方: `local/venv/bin/python tools/custom/sc8850_build_custom.py local/builds/generic/g0007 --build 7 --generic --lsp`
(汎用版の起動画面は既定で local/firmware/splash/splash_generic.pbm。版表示 113A)

## 方針 (ユーザー、2026-12-16)
- 専用の SysEx を送らないと働かないものは抜く: メーター出力 (30 0E / 0F)、解析の命令 (30 05〜07 / 0A〜0D)、液晶ビットマップの差分表示 (20 1n / 21 / 22)、
  ALL の機種の上限の外からの切り替え (30 11、汎用版の振り分けに命令 17 がない)
- 入れる: ALL モードの仕様変更 (sc8850_mapcap.py。パネルの ALL + INST MAP で上限、上限のとき規格の表示を反転)、ROM の吸い出し (命令 16)、USB の書き換え (30 00〜04)
- 起動画面は入れる。絵は左に Claude のマーク (ユーザーがくれた local/firmware/splash/claude_logo.svg の cls-2 の path、36 ドット)、右に
  「SC-8850」(本体の ROM の 5 × 6 の字を 2 倍) / 「CUSTOM FIRMWARE」(ROM の字) / 細い線 / 「crafted by HEHEX」「powered by Claude」(MS UI Gothic の 12 ドット)。
  ユーザーの「文はかっこよくまとめて」で、打った文をそのまま並べた最初の案から組み直した。日本語の案 (カスタムファーム / 制作 HEHEX / with Claude) は splash_generic_ja.pbm。
  描く道具: local/firmware/splash/make_generic_splash.swift (`local/bin/make_generic_splash 出力.pbm "MS UI Gothic" SVG 36 en|ja`)
- 開発機だけのもの (起動の時間切れと立ち上げ直し sc8850_bootretry.py、書き換えのあとの自動の再起動) は入れない。書き換えのあとは表示して止まる (電源の入れ直し)

## G0006 からの違い
Build 0147〜0156 の汎用の分: ALL モードの INST MAP をその機種として鳴らす (0147〜0153)、確定した不具合の修正 #21 / #39 / #40 / #42 (bugfix3)、
#27 / #43 (bugfix4)、改造どうしの不具合 #44 / #45 (xgdisp / xgnrpn / xgextra)。

## エミュ (local/analysis/calib_tva/work/romsg7、local/analysis/generic_g7/check.py)
- 30 11 で上限 55 を送っても規格の表示は反転しない (効かない)。40 41 01 = 1 (TONE MAP-0) で反転する (黒の割合 0.24 → 0.76)
- 起動画面: エミュの駆動は起動を済ませてから始まるので撮れない。絵のデータ (1728 バイト) が像の 0x2b5c00 にそのまま入っていることを照らした
- 修正の当て場所 (0x206728、0x21e8fc、0x209fe8、0x207f88、0x212398、0x21e694、0x208044、0x204354) と bugfix3 / 4 の領域は 0156 と同じバイト。
  b43_mu.py emu と b27_assign.py は 0156 と同じ結果
- 回帰 (sc8850_build_check.py、基準 0156): GS の 3 曲と XG の 3 曲と POP64 の帯域差 0.089 dB 以下、例外 0。XP の書き込みは 32380 / 32408 で順が違う
  (音の終わりの値の小さなずれと順の入れ替わり。開発版は 0153 から 32380、0146〜0152 と G0006 は 32408。開発版だけの処理の時間の差とみる)

## 実機 (2026-12-16、0156 から 14 ページ・10048 バイト、20.4 s、256 ページ一致、local/analysis/latency_tuning/hw_verify/flash_g0007.log)
- 書き込みは 0156 の書き込み部が行ったので自動で再起動した (汎用版から開発版へ戻すときは電源の入れ直しが要る)。verify.py where は G0007
- USB の命令: STATUS (30 02) は答える。30 11 (上限の問い合わせ) と BENCH (30 05) は答えない (抜けている)。GS の RQ1 は答える
- b43_mu.py (work/b43_hw_g0007.txt): Part Mode の 4 通りで編集を保ち、キットの PC で初期値 (0156 と同じ)。SC8850_DRUM_ASSIGN.mid: −76.1 / −76.1 / −76.1 dB (0156 と同じ)
- 起動画面は液晶を撮る手段がないので、目で見てもらう

## 組むデータ ROM
- local/builds/xgdata/sc8850_data_gd0001.bin (版 112A、番号 0001。中身は d0003 と同じ)。G0006 の配布は d0003 (版 112C) だった

## 配布の道具: 純正の版の確かめ (2026-12-16、ユーザーの指示)
- DIN の書き込みの前に、本体のプログラム ROM の今の版を画面 ([F3] + PART [◀] + [DEC] を押したまま電源) で見て打ってもらう。Version 0113 / Build 0029 でなければ「中止」
  (安全のための確かめなので、シリアル No. の答えにかかわらず止める。シリアル No. は純正の説明書の縛りに従うだけで、範囲の外でも自己責任で続けられる)
- 道具: tools/custom/dist_patcher_template.py (version_ok) と dist_patcher_win.c (exe / Mac 版、version_ok)。G0006 の配布物には入っていない (G0007 から)
- 試し: 一時置き場に G0007 の配布物を作り (--exe --mac --check はすべて一致)、Python 版と Mac 版で 0112/0029・0113/0030 → シリアルを聞く前に中止、
  0113/0029・" 113 "/29 → シリアル No. の確かめへ進む。exe は Mac で動かせないので組めることだけ
- 版が違うときの案内に「先に公式のアップデーターで更新」は入れない (公式のアップデーターも全体を書くので意味がない、ユーザー 2026-12-16)。見るのはプログラム ROM だけで、データ ROM は確かめない (あとから吸い出して戻せるため)
- 配布の説明書 (local/dist/g0007/README.md) を書くときに、手順にこの確かめを入れる

## 配布物 (2026-12-16)
- 作り方: `local/venv/bin/python tools/custom/sc8850_dist.py local/builds/generic/g0007/R01678145_generic_g0007.bin local/dist/g0007 --name G0007 --data local/builds/xgdata/sc8850_data_gd0001.bin --exe --mac --check local/firmware/stock_updater --sfx local/firmware/stock_updater_sfx/SC8850_MIDI.exe`
  (Python 版・Mac 版、純正のフォルダーと自己解凍ファイルの両方から作り直してアップデーター 17 本と像がすべて一致。データ ROM の差分を純正に当てると gd0001 と同じ)
- 版の確かめ (DIN) は、純正 (0113 / 0029) と汎用版 (113A / 0001〜0007) を通す。
- USB でプログラム ROM を書く (--usb、選択肢 5、ユーザー 2026-12-16「カスタムROMから同系統のカスタムは容認」): 本体の書き込み部にハッシュを聞き、違うページを
  吸い出しの命令 (src 0、0x200000〜) で読み、語の差だけを送る (置き場 80 KiB を超えるなら送らない)。G0004 以降の汎用版と開発版。G0001〜G0003 は吸い出しの命令がないので DIN。
  語の差の見積り: G0006 → 5.9 KB、G0004 → 23.5 KB、0156 → 10.6 KB。実機: Python 版 (試しの G0006 用) で G0007 → G0006 78 通、Mac 版で G0006 → G0007、どちらも電源の入れ直しのあと照合一致。
  C 版はデータ ROM と送る部分を w_stage にまとめた。試し: 0112/0029・113A/0008・113C/0156 は中止、113A/0005・113a/7・0113/0029 はシリアル No. へ進む (Python 版と Mac 版)
- 純正に戻すのは公式のアップデーターを DIN で (ユーザー 2026-12-16)。USB では置き場 (80 KiB) に入らない (G0007 → 純正は 118 ページ・約 214 KB)
- 説明書 local/dist/g0007/README.md、zip は local/dist/SC8850_G0007.zip (SC8850_G0007/ の下に README.md・sc8850_g0007.exe・.py・_mac、
  作り直した)
- 純正のアップデーターは同封しない。道具のフォルダーになければ、聞いてから Roland の配布元 (http://lib.roland.co.jp/support/jp/downloads/res/1811948/SC8850_MIDI.exe、
  ユーザーの指定 2026-12-16) から取ってくる (Python は urllib、exe は WinINet で DLL に wininet が加わる、Mac 版は層で /usr/bin/curl)。大きさ 435,023 と SHA-256 で確かめてから置く。
  試し: 空のフォルダーで選択肢 1 → y で Python 版・Mac 版とも取ってきて成功 (出力は同じ)、n なら「見つからない」

## 配布の道具: 1 つの流れと見やすい画面 (2026-12-16、ユーザーの指示)
- 引数なしで開くと、選択肢 (1〜5) の代わりに本体の状態を見て順に進める (Python 版は wizard、C 版も wizard):
  1. USB で本体を調べる (probe): 書き込み部が HASH に答えるか (まったく答えなければ 1 回で見切る、約 16 秒)、
     プログラム ROM の版表示を吸い出しの命令で読む (0x29ae78 / 0x29ae7c の番地の先の `mov.w @(4,pc),r0; rts; nop; nop` の即値。Build は BCD)、
     データ ROM の版の欄 (0xd00000 + 0x1fffd0〜) を読む
  2. 答えない (USB で見えない・純正・別の系統): DIN で書き込む。純正がなければ聞かずに取得し、SC8850_G0007 がなければ作る (あれば読み戻して照合)、
     版とシリアル No. の確かめ、ポートを選ぶ、書き換えの画面にしてもらって流す、USB にして電源を入れ直してもらい 1 に戻る
  3. 版を読めない (G0001〜G0003): DIN。113A で Build が古い・開発版 (113C): USB で更新を聞く (prog_write)。新しい版: 何もせずに終わる
  4. G0007: SC8850_ROM に吸い出しがそろっていなければ吸い出すかを聞く (内蔵 ROM と波形 ROM は SHA-256、データ ROM は大きさ)
  5. データ ROM が純正 (0112) なら書き換えを勧める (吸い出しが純正のときだけ)。書き換え済みなら版と番号を出す
  6. 「もう何もすることはありません。」で終わる
- 引数で動かす形 (作る、--din、--usb、--dump、--data、--ports) は残した。選択肢はなくした
- 表示: 文はすべて です・ます。題の帯、手順の番号 [1]〜、OK / - / 注意 / 失敗 / ？ / → の印、結果は「[成功] 完了しました」などと理由も出す。
  色は端末のときだけ (Python は ANSI、Windows は os.system('') で有効に。exe は SetConsoleTextAttribute、Mac 版の層はそれを ANSI に置き換える。NO_COLOR で切る)
- 吸い出し: 内蔵 ROM・データ ROM・波形 ROM を 1/3〜3/3 で分けて出し、バイト (3 桁区切り) と推定の残り時間、終わりに経過時間。
  本体のデータ ROM が純正でなければ「吸い出しはできますが、純正の中身ではありません」と知らせる。ファイル名は変えない
- DIN の進み具合にも残りの時間を出す
- 試し: local/analysis/dist_ui/ (drive.py は疑似端末で問いに答えて画面を記録、fake_probe.py は本体の状態を差し替えて Python 版の分かれ道を通す、
  edit_c.py は C 版に当てた編集)。状態 6 通り (見えない・純正・G0001〜3・G0005・開発版・新しい版) の分かれ道は思いどおり。
  実機 (G0007、データ ROM d0003) で Python 版の流れ: G0007 と読み、吸い出し (データ ROM の通知つき)、データ ROM は書き換え済み、で終わる。
  Mac 版の --din: 版の違い・シリアルの範囲の外で中止 (表示は Python 版と同じ)
- Mac 版の流れ (実機、G0007): G0007 と読み、吸い出し 3 つ (波形 7:37)、データ ROM の通知、「データ ROM は書き換え済みの中身です」、で終わる。吸い出しは Python 版と同じバイト。
  吸い出しがそろったフォルダーでもう一度開くと、聞かずに 2.6 秒で「もう何もすることはありません。」(Python 版も同じ)。
  画面の記録は ansi_html.py で HTML にできる (work/dist_ui/mac_wizard.html)
- 配布物と zip (local/dist/SC8850_G0007.zip) を作り直した (--check はすべて一致、Python 版・Mac 版は試したものと同じバイト)。説明書は流れに合わせて です・ます で書き直した。
  仕様書 (Claude Docs) の「書き込みと戻し方」に流れの一文を足した
- 試していないもの: exe の実行 (組めることだけ)、流れの USB の更新の道を実機で (分かれ道は fake_probe.py で確かめた)。DIN の書き込みは前の試しで確かめ済みとし、流れの中では通さない (純正に戻すと手間がかかるため、ユーザー 2026-12-16)

## 公開 (2026-12-16)
- 公開の倉庫 https://github.com/HEHEX8/sc8850-custom-firmware に、`tools/common/make_public.py` の写しを 1 つのコミットで載せた
  (ROM 由来の表・録音・市販曲の抜き出し・ビルドの像を除き、ホームのパスとメールアドレスを伏せる。コミットの名前は GitHub の伏せたメール)
- リリース g0007 に SC8850_G0007.zip を上げた。MIT License を付け、LICENSE を入れて上げ直した (344,565 バイト)。さらに、純正からの初回の書き込みだけ SC-8850 以外の DIN の MIDI の送り口が要ることを説明書・リリース・公開の README に明記して上げ直した (344,674 バイト、SHA-256 1460b62e…758b)。説明は local/dist/g0007/release_notes.md
- 写しを更新するときは、`make_public.py` で作り直したものを公開の倉庫の作業場 (~/Claude/sc8850-custom-firmware) に写してコミットする
