# SC-8850 カスタム・ファームウェア Build 0022 (Build 0019 + 不具合 #20 / #25 / #26 の修正)

**実機では未試験**。版 113C / Build 0022 / 10/05/2026 21:00:00。起動画像は local/firmware/splash/splash_user2.png (2 秒)。Build 0021 に #26 を加えたもの (0020 / 0021 は書き込まずにこれで置き換え)。
作り方: `local/venv/bin/python tools/custom/sc8850_build_custom.py local/builds/build22 --build 22 --when 2026-10-05T21:00:00 --splash local/firmware/splash/splash_user2.png --splash-ms 2000 --lsp`

## 変更 (tools/custom/sc8850_bugfix.py)
- #20 Delay の時間を変えると Chorus Feedback が消える (local/builds/build20/README.md)
- #25 FB P.Shifter の Hi Gain の像の係数の符号 (local/builds/build21/README.md)
- #26 CHANNEL MSG RX PORT (00 01 bb) が Rx チャンネル OFF のパートをそのポートのチャンネル 1 で鳴らし始める → 0x20ed5a-0x20ed66 の 7 命令をその場で詰め直し、
  OFF (0x40) のときは書き戻さない。通常のポート変更 (チャンネル 5 → ポート B = 20、OFF → ポート C → チャンネル 3 = 34) は純正と同じ

## エミュレーターでの確認 (2026-10-05)
- tools/custom/sc8850_build_check.py (基準 Build 0019): XP への書き込み 32408 / 32408 同じ順・同じ値、CPU 例外 0。変わるのは SC8850_RX_PORT / CHORUS_FB / EFX_ORDER (意図どおり)
- SC8850_RX_PORT.mid: 第 3 段 (ポート A を送り直した後) も無音 (純正は −38.4 dB で鳴る)
- アップデーター: 復号して像と完全一致 (md5 c7a0b745…)

## 実機で見ること
1. 純正 (か今の版) で実機検証キュー 9 / 10 / 11 を録り、#20 / #25 / #26 が実機でも起きることを確かめる
2. Build 0022 を書き込み、同じ曲で直っていることを確かめる
