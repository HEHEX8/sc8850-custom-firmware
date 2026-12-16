# SC-8850 カスタム・ファームウェア Build 0020 (Build 0019 + 不具合 #20 の修正) — Build 0021 で置き換え、書き込まない

**実機では未試験**。版 113C / Build 0020 / 10/05/2026 15:00:00。起動画像は local/firmware/splash/splash_user2.png (2 秒)。
作り方: `local/venv/bin/python tools/custom/sc8850_build_custom.py local/builds/build20 --build 20 --when 2026-10-05T15:00:00 --splash local/firmware/splash/splash_user2.png --splash-ms 2000 --lsp`
(Build 0019 も同じ指定で再現できる: --build 19 --when 2026-10-05T12:00:00)

## 変更 (tools/custom/sc8850_bugfix.py の #20)
GS Delay の時間 (40 01 52-54、時間の違う Delay マクロ) を変えると、遅延線の組み直しの手順が XP チップ 0 の CRAM 0x97 (Chorus の帰還係数) を 0 にしたまま
戻さないため Chorus Feedback が効かなくなる (純正の不具合、エミュとコードで確認、実機未確認)。
手順の最後の状態 6 (0x25c9a0) の入口を追加コード 0x2b7a00 (56 B) に向け、Chorus の設定 (*0x1053424 の +2) から CRAM 0x97 を書き戻してから
純正の状態 6 へ進む。組み直し中の一時的な 0 はそのまま。Build 0019 との差は 0x222044 (状態表の 1 語)、0x2b7a00-0x2b7a37、版・日時・チェックサムだけ。
#19 (Stereo-EQ の周波数の切り捨て) は入れていない (周波数のバイトだけ丸めても 315 Hz の段が 298.5 Hz にしかならず、記録の作り直しが要る)。

## エミュレーターでの確認 (2026-10-05)
- local/hwtest/SC8850_CHORUS_FB.mid: 尾 / 打撃 純正 +16 / −44 / +16 dB → Build 0020 +16 / +16 / +16 dB
- Delay Time と Delay マクロを変えたあとの XP チップ 0: 純正との差は CRAM 151 (0x97) だけ (PRAM / IRAM3 は同じ)
- tools/custom/sc8850_build_check.py (基準 Build 0019): XP への書き込み 32408 / 32408 同じ順・同じ値、CPU 例外 0。
  SC8850_PEQ_FREQ.mid / SC8850_REVERB_TIME.mid は完全に同じ、SC8850_CHORUS_FB.mid だけ変わる (意図どおり)
- アップデーター: p0000〜p0015 を復号して像と完全一致 (md5 da8897a0…)

## 実機で見ること
1. まず純正か今のビルドで実機検証キュー 9 (SC8850_CHORUS_FB.mid) を録り、#20 が実機でも起きることを確かめる
2. Build 0020 を書き込み、同じ曲で第 2 段もこだまが続く (+16 dB 前後) ことを確かめる
3. Build 0019 の確認項目 (USB の列挙など、build19/README.md) はこのビルドでも同じように見られる
