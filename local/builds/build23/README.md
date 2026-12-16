# SC-8850 カスタム・ファームウェア Build 0023 (Build 0022 + 本体 USB の受信の軽量化 + 液晶ビットマップの新しい圧縮)

**実機では未試験**。版 113C / Build 0023 / 10/05/2026 23:15:00。起動画像は local/firmware/splash/splash_user2.png (2 秒)。
作り方: `local/venv/bin/python tools/custom/sc8850_build_custom.py local/builds/build23 --build 23 --when 2026-10-05T23:15:00 --splash local/firmware/splash/splash_user2.png --splash-ms 2000 --lsp`

## 変更
- **本体 USB の受信の軽量化** (tools/custom/sc8850_usbfast.py、解析記録 第 63 回): 1 パケットの SH の負荷がエミュで 24〜40 % 減 (表示 SysEx −34 %)。
  割り込みの軽い入口、USB0 のループで続くバイトを割り込み禁止のまま読む、旗が立っていれば 0x2942 を呼ばない、ASGN のリングへの 8 B を 2 ロングで
- **液晶ビットマップの差分 (21 / 22) を新しい形式に置き換え** (tools/custom/sc8850_bitmapfx.py、解析記録 第 64 回): `21 rr 00` / `22 rr 00` = 行 rr から、
  行ごとの白黒の境目の動きをビット列で。Build 0018〜0022 の `21 hh ll` 形式は使えなくなる (SMF Capture Studio の SC-8850 Bitmap は新しい形式だけを送る)。
  境目の控えに DRAM 0x1078000-0x1078aff、コードは 0x2d2000-0x2d24a7、表 0x2d3c00-0x2d3db0

## エミュレーターでの確認 (2026-10-05)
- tools/custom/sc8850_build_check.py (基準 Build 0022、local/hwtest の 19 曲): XP への書き込み 32408 / 32408 同じ順・同じ値、CPU 例外 0。
  音量差は最大 0.25 dB (64 パートの曲だけ。受信が速くなった分のタイミングのずれ、純正どうしでも数サンプルずらすと同程度)
- ビットマップ: Bad Apple (722x538 を全体を収める) 1002 コマを新形式で送って液晶を撮り、1 ドットも違わない。純正 16 ページ / 20 1n / 10 00 00 の後の差分、
  ランダムな絵、前の状態が不明な送り直しも一致 (83 コマ)
- Bad Apple の一番重い場面 (3390〜3600 コマ、30 fps、7 秒): 転送量 68.5 → 30.4 kB。SH の busy (アイドル 16.1 % を引いた分) 32.9 → 20.4 ポイント
- アップデーター: 復号して像と完全一致 (md5 5de47848…)

## 実機で見ること
1. Build 0023 を書き込み、Audio MIDI 設定に SC-8850 Part A〜D / MIDI 1 / 2 が出て音が出ること (Build 0022 と同じ)
2. USB の受信の上限を測り直す (Build 0022: SysEx 3258 / F8 3729 / CC 2699 / プログラム・チェンジ 1475 パケット/秒、予想 SysEx 約 5000)
3. SC-8850 Bitmap で Bad Apple を流し、3400 コマ目付近と 205〜214 秒付近で止まらないこと
4. 普通の曲 (64 パートのデモなど) が Build 0022 と同じに鳴ること
