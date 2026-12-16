# SC-8850 カスタム・ファームウェア Build 0029 (Build 0028 + 不具合 #22 / #24 / #28 / #35 の修正)

**実機では未試験**。版 113C / Build 0029 / 10/07/2026 22:39:13 (#28 の修正を入れて作り直し。22:16:43 の像は使わない)。起動画像は local/firmware/splash/splash_user2.png (2 秒)。
**注意: 画面のビルド番号 "0029" は純正 (11/28/2000) と同じ表示**。見分けは日時で。
作り方 (日時は作った時刻が入る。同じ像を作り直すときだけ `--when 2026-10-07T22:39:13`): `local/venv/bin/python tools/custom/sc8850_build_custom.py local/builds/build29 --build 29 --splash local/firmware/splash/splash_user2.png --splash-ms 2000 --lsp`
md5 67b43cddcc47460a0e010abc234b153c (アップデーターを復号して像と一致)

## 変更 (解析記録 第 70 回、tools/custom/sc8850_bugfix2.py)
- **#22 Stereo Flanger の Feedback** (実機で確定済み): 更新関数 0x26d726 は Feedback から作る係数 (LSP の語 0xe7 / 0x12a) を Pre Dly / Depth / Phase の変更時にしか書かない。
  型表の項目 0x226fa4 を stub に向け、純正の関数のあと (更新モード 2〜4) に Depth の枝と同じ 0x26dc0a を今の Feedback で呼ぶ
- **#24 Bass Multi の OD Amp** (実機で確定済み): OD Amp の枝が切り替え中の消音で語 0x165 (EQ Mid の係数) と 0x130 を 0 にし、0x130 しか書き戻さない。
  消音の語 (プール 0x25e1fa、ここだけが読む) を 0x130 に変え、EQ Mid に触らない
- **#28 ドラム画面のセット番号の送信** (2026-10-07 に実機で確定: Build 0028 で 40 11 00 = 00 00、パート 10 は 00 19): [DEC]+[INC] の送信 (0x289dba → 0x290518、r4 = パート、r5 = パラメーター ID) は
  パートを擬似パラメーター 910 から取り、セット番号 (ID 195) ではドラム・パートにならない。送信の飛び先 (プール 0x289eb4) を stub に向け、ID 195 のときだけ [INC] と同じ 0x289fd2 でパートを決める。
  エミュ: 40 11 00 08 05 (パート 1 の音色) → 40 10 00 00 19 (パート 10 の TR-808)。鍵の項目、エディット画面の送信は変わらない
- **#35 起動時の存在しないキューへの投入** (エミュで発見): 背面スイッチ MIDI ではキューが 5 本 (USB なら 6 本、5 番が USB MIDI) なのに、USB の状態のタスク (0x2761fc) が起動時に 5 番へ投入し、
  ヒープの境界 (0xffffffff) をバッファーとしてアドレス・エラー、続けて境界の語と次の領域の数を書き換えていた。キュー投入 0x25a846 の入口で番号を本数 (0x1053344) と比べ、無いキューへの投入は捨てる

Build 0028 との像の差: 0x226fa4 (型表)、0x289eb4 (ドラム画面の送信)、0x25a846〜0x25a84f (キュー投入の入口)、0x25e1fa、stub 0x2da000〜0x2da0a3、ビルド番号、末尾の日時

## エミュレーターでの確認 (2026-10-07)
- tools/bughunt/sc8850_efx_order_check.py (64 タイプ): 順番で DSP が変わるタイプ 純正 6 → 2 (残りは Humanizer (未調査) と Clean Gt Multi 1 (#23、信号に使われない語で取り下げ済み))
- local/hwtest/SC8850_EFX_ORDER.mid のエミュ: #22 の 2 音の差 3.24 dB → 0.25 dB、#24 の 2 kHz の凹み −19.26 / −14.14 / −19.26 dB → −19.26 dB のまま 3 つとも
- 背面スイッチ MIDI (XPTRACE_DIN=1) の起動: CPU 例外 1 → 0
- tools/custom/sc8850_build_check.py (基準 Build 0028、8 曲): XP への書き込み 32408 / 32408 同じ、例外 0。音の差は EFX_ORDER (修正した区間) だけ。XG の追加機能の検査 ALL OK、Hisoutensoku 全曲・Bad Apple 5 秒で例外 0

## 実機で見ること
1. Build 0029 を書き込み、local/hwtest/SC8850_EFX_ORDER.mid を録音して `local/venv/bin/python tools/hwtest/sc8850_hwtest_efxorder.py measure 録音.wav`: #22 の 2 音がほぼ同じ (0.3 dB 以内)、#24 の真ん中の音も −19 dB 前後 (Build 0022 の実機では −14 dB)
2. 背面スイッチ MIDI で起動して普段どおり動くこと (#35 は音に出ない)
3. ドラム画面のセット番号で [DEC]+[INC]: 40 10 00 (ドラム・パート) が出ること (`sc8850_hwtest_replies.py panel`)
4. 実機検証キュー 18 の残り (#16 / #30)
