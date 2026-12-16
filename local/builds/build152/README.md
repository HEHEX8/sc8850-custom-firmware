# Build 0152 (= Build 0151 + ALL の INST MAP を外から切り替える SysEx) — 2026-12-15、エミュで確認、実機に書き込み (同日)

作り方: `local/venv/bin/python tools/custom/sc8850_build_custom.py local/builds/build152 --build 152 --splash local/firmware/splash/splash_user2.png --splash-ms 2000 --lsp`
解析記録 第 117 回。データ ROM d0003 と組む。

- ユーザーの依頼: 「この機種オーバーライド設定を外部から制御できるようにしたい」(パネルの ALL SOUND CANVAS の INST MAP、パートごとのマップ指定ではない)
- 独自の SysEx **F0 41 10 45 12 30 11 00 v sum F7** (v = 1 SC-55 / 2 SC-88 / 3 SC-88Pro / 4 SC-8850 = 上限なし)。全 64 パートの TONE MAP-0 (+0x416) と
  ALL 画面のカーソル 0x105f1ba を v にする (パネルの INST MAP と同じ値)。データなし・範囲外は変えない。返事 F0 41 10 45 12 30 7F 11 m sum F7 (m = A01 の TONE MAP-0)
  - usbflash の振り分けに命令 17 を足し、tools/custom/sc8850_mapcap.py の mapcmd (0x2dbd00) へ。汎用版には入らない
  - 欄を書くだけ (GS の 40 4x 01 の 0x217e96 と同じ)。鳴っている音色は次のプログラム・チェンジ / バンク・セレクトから変わる。
    パネルの INST MAP の 0x290188 (音色の引き直しつき) を呼ぶ版は、画面の処理 0x290454 が ALL 画面の外で抜けなくなった (エミュ) のでやめた
  - GS リセット・モード 00 / 01 では消えない (純正の TONE MAP-0 と同じ)。曲が 40 4x 01 を送ると、そのパートは曲の値になる
- エミュ (local/analysis/mapcap_ext/test_cmd.py): 問い合わせ・v = 1 / 3 / 4・範囲外・ポート B からの送信・GS リセット後、どれも 64 パートとカーソルと返事が期待どおり。
  SC-55 を指定して CC#32 = 4 の Piano 1 は、CC#32 = 1 と −64.8 dB で一致。30 02 / 30 0E / 30 0A の返事も今までどおり
- 実機 (2026-12-15、0151 から 20 ページ・1980 バイト、21 s): 問い合わせと 55 / 88Pro / 8850 の返事が期待どおり。55 を指定して CC#32 = 4 の Piano 1 は
  CC#32 = 1 と −49 dB (同じ音の録り直しのばらつきと同じ)、8850 マップとははっきり違う (local/analysis/mapcap_ext/cmp_hw.py)。
  smf-capture-studio の「SC8850 機能追加」のセッションへ、プレーヤーに足す依頼として仕様を送った
- 送る道具: `local/venv/bin/python tools/hwtest/sc8850_mapset.py 55` (引数なしで問い合わせ)
