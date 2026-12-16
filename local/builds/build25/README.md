# SC-8850 カスタム・ファームウェア Build 0025 (Build 0024 + XG モードの不具合 #31 / #32 / #33 の修正)

**実機では未試験**。版 113C / Build 0025 / 10/07/2026 14:00:00。起動画像は local/firmware/splash/splash_user2.png (2 秒)。
作り方: `local/venv/bin/python tools/custom/sc8850_build_custom.py local/builds/build25 --build 25 --when 2026-10-07T14:00:00 --splash local/firmware/splash/splash_user2.png --splash-ms 2000 --lsp`

## 変更 (tools/custom/sc8850_bugfix.py、解析記録 第 66 回)
- **不具合 #31**: XG の複数バイト書き込みが未実装アドレスで途切れる (パートのバルクは Dry Level 以降、エフェクトのバルクは Reverb Time 以降が捨てられる) のと、
  捨てたバイトごとに GS 側のアドレス変数が進んで約 32,700 バイトで PC = 0 に飛び本体が無応答になるのを、XG 用の読み飛ばし (フラッシュ 0x2b7b00) で直す。
  表 0x201998 の未実装上位 (01 / 03〜07 / 09〜) 宛てはメッセージごと無視、再開先の作り方 (shll2 x 2 → shll8) と Portamento Time の出口も直す
- **不具合 #32**: ドラム・セットアップ 3n rr pp の pp >= 0x10 (EQ、HPF、Velocity Sense) が Pitch Coarse / Pan / Reverb Send に化けるのを本来の比較に直し、番号 n >= 8 (38〜3F) の範囲外書き込みは未使用 RAM 0x1010000 へ逃がす
- **不具合 #33**: Part Mode DRUMS1〜4 が Drum Setup 2〜5 を使う 1 ずれを直す (DRUMS1 ↔ 30、DRUMS2 ↔ 31)

Build 0024 との像の差: 表 0x2019ae-0x2019f7 (4 語)、0x21dbdb-0x21dbdf、0x21dd1b-0x21dd23、0x21dd48-0x21dd59、プール語 0x21ddb9 / 0x21ddcc / 0x21df15 / 0x21e305 / 0x21e425 / 0x21ea61 / 0x21ed41 / 0x21ee61、
即値 0x21e713 / 0x21e749 / 0x21e77f / 0x21e7b9、版文字列 0x220787-、ビルド番号 0x220d43、stub 0x2b7b00-0x2b7b67、末尾の日時

## エミュレーターでの確認 (2026-10-07)
- tools/bughunt/sc8850_xg_check.py --fix --wrap: 8 件 + 暴走の再現がすべて修正後の期待どおり (純正の ROM では純正の期待どおり)
- tools/custom/sc8850_build_check.py (基準 Build 0024、8 曲): XP への書き込み 32408 / 32408 同じ順・同じ値、CPU 例外 0。GS の曲 6 本 (RX_PORT / EFX_ORDER / DRUM_ASSIGN / CHORUS_FB / XG_KEEP / HOCKET64) は音量差 0、
  SC8850_XG_BULK.mid だけ修正どおり変わる (帯域差 9.6 dB)、SC8850_XG_PARTMODE.mid は 0.006 dB
- アップデーター: 復号して像と完全一致 (md5 7fe90af3…)

## 実機で見ること
1. Build 0025 を書き込み、Build 0023 / 0024 と同じに動くこと (USB ポート 6 本、音、ビットマップ、XG 維持とモード表示)
2. 実機検証キュー 14 (local/hwtest/SC8850_XG_*.mid): BULK は両方の和音が暗い、DRUMEQ は全部普通、PARTMODE は最初の 4 発が高い、WRAP は最後に 5 音鳴る (純正では無応答になるはず)
3. 普通の曲 (64 パートのデモなど) が Build 0024 と同じに鳴ること
