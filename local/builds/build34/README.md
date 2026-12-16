# SC-8850 カスタム・ファームウェア Build 0034 (Build 0033 + 計時の計測コマンド BENCH)

**2026-10-08 未明に USB で書き込み済み** (本体はこの版)。版 113C / Build 0034。起動画像は local/firmware/splash/splash_user2.png (2 秒)。
作り方: `local/venv/bin/python tools/custom/sc8850_build_custom.py local/builds/build34 --build 34 --splash local/firmware/splash/splash_user2.png --splash-ms 2000 --lsp`
(計測項目を足すたびに作り直して USB で入れ替えたので、画面の日時は最後に作った時刻。表 45 項目の版が本体に入っている)

## 変更 (解析記録 第 74 回、tools/custom/sc8850_usbflash.py の BENCH)
- 表示用 SysEx 30 05 00 id N(3): 表 BENCH_TESTS の id 番の短いループを N 回、割り込みを止めて (旗 4 なら止めずに)、DMAC を止めて (id のビット 6 なら止めずに) 回し、
  MTU ch2 (φ/1) と ch1 (ch2 の桁上がり) の 32 ビット計数で CPU ステートを測って 30 7F 05 id ステート(5) N(3) を返す。
  ループは位置に依存しない形で、フラッシュ上・DRAM の写し・内蔵 RAM の借用 (割り込み禁止の間だけ 64 B を退避して戻す) で走らせる
- 範囲外の id は何もしない (表 45 項目より大きい番号を送って本体が止まったため、2026-10-08)
- こちら側: tools/firmware/sc8850_bench.py (`hw` / `emu 像` / `compare`、`--load` で SC8850_SERV_RATE.mid の負荷区間の中で割り込みありの計測)

## 実機での結果 (2026-10-08 未明)
- 計測 45 項目の値 (CPU ステート / 1 周) と、それに合わせたエミュの計時の模型は解析記録 第 74 回
- SC8850_SERV_RATE の段の間隔 (負荷): 実機 31.1 ms (local/hwtest/build34/SC8850_SERV_RATE_hw_b34.wav、本体 USB で流してこちらで録音)。
  エミュ: 旧計時 25.7 ms → 較正後 30.3 ms
- 第 75 回: DIAG (30 06 00、起動時のサブ MCU への転送の計時を DRAM 0x100f000 に残す、リテラル 0x2761f4 を stub に)、BENCH の rxpoll / rxgap / txpoll を追加。
  実機: 起動時の転送 2.327 秒、受信のバイトの間隔 パケットの先頭 1170 / それ以外 368 ステート、送信 1 パケット 883 ステート
- 第 77 回: 汎用の peek (30 0A 00) / poke (30 0B 00) / リセット (30 07 00) を追加。XP の掛け算の丸めを実機で実測 (0 方向、模型どおり)、チップ 1 の PRAM / CRAM / IRAM3 を読み出してエミュと比較
- XP の声部 63 (2 個目のチップ) のピッチの行き先へ書く計測をしたが、音への影響は聞こえる範囲ではなし (計測中は無音、次の発音で書き直される)
