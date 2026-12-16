# SC-8850 カスタム・ファームウェア Build 0028 (Build 0027 + XG の 3 番: GS に対応物のない XG パラメーター + 不具合 #34 の修正)

**実機では未試験**。版 113C / Build 0028 / 10/07/2026 21:54:51 (#34 の修正を入れて作り直し。21:35:05 の像は使わない)。起動画像は local/firmware/splash/splash_user2.png (2 秒)。
作り方 (日時は作った時刻が入る。同じ像を作り直すときだけ `--when 2026-10-07T21:54:51`): `local/venv/bin/python tools/custom/sc8850_build_custom.py local/builds/build28 --build 28 --splash local/firmware/splash/splash_user2.png --splash-ms 2000 --lsp`
md5 a61a5e31a69a7c165cf7972e4c093b28 (アップデーターを復号して像と一致)

## 変更 (解析記録 第 69 回)
- **XG の追加実装** (tools/custom/sc8850_xgextra.py、フラッシュ 0x2d9000〜0x2d92b0、RAM 0x1010900〜0x1012c00): GS に対応物がなく翻訳できなかった XG パラメーターを自前の表に持ち、ノート・オンの関門 (0x2098d4) とボイス組み立て (PRON の部分音コピー 0x206da0) で近似する
  - パート 08 nn 6D / 6E **Velocity Limit** Low / High: 範囲外のベロシティのノートを Note Limit と同じ場所で捨てる
  - パート 08 nn 69〜6C **Pitch EG** (Initial Level / Attack Time / Release Level / Release Time): 音色自身にピッチ・エンベロープが無いとき、部分音コピーに付ける (深さ 12 半音、時間は TIME 表の v/2 = 2 ms〜1.9 秒)
  - ドラム 3n rr 01 / 0B / 0C / 0D / 0E / 0F **Pitch Fine / Filter Cutoff / Resonance / EG Attack / Decay 1 / Decay 2**: 鍵ごとに部分音コピーの微調整 (+0x11、セント) / TVF カットオフ (+0x2f) / レゾナンス (+0x30) / TVA の T1〜T3 (+0x5e〜0x60、半分の刻み) に加算
  - 表は XG System On と GS リセット (0x207f88 の呼び出し元 9 か所) で中立値に戻し、合言葉 (RAM 0x10108f8) が無いあいだは何もしない (起動直後の GS の曲は無関係)
- **不具合 #34 の修正**: XG SysEx のバンク (08 nn 01 / 02) をパートごとに溜め、Program Number (03) はそのパートの保留か今のバンクを使う (別パートの値が乗らない)。Detune (09 / 0A) はどちらか 1 バイトでもパートの値に効く。差し替えは 0x21e3ce と 0x21e870 の入口
- ブリッジ側 (sc8850_xgbridge.py): パート・ハンドラーの「無視」出口 (0x21dd14、lo 69〜7F とパート 64 以上) をブリッジの直接入口にし、69〜6E を表に保存する。パート 64 以上は無視
- ドラム・セットアップのハンドラー表 0x201a50 の 01 / 0B〜0F の項目と、バルク連鎖のプール語 2 つを自前の stub に差し替え (純正の連鎖は 0D を飛ばす = 不具合候補 #36、害なし)

Build 0027 との像の差: 0x201a54 / 0x201a7c〜0x201a8f (ドラム表)、0x20616c / 0x20e848 / 0x212f74 / 0x21ce24 / 0x21cf80 / 0x21d7bc / 0x21e018 / 0x20d4a0 (リセットのプール語)、0x206ea0 (PRON のコピー呼び出し)、0x209920〜0x20992f + 0x2099bc (ノートの関門)、0x21dd16 / 0x21ddb4、0x21efc0 / 0x21f070、0x21e3ce / 0x21e870 (#34)、ブリッジ 0x2d8000〜 (x_part)、追加 stub 0x2d9000〜、ビルド番号、末尾の日時

## エミュレーターでの確認 (2026-10-07)
- tools/bughunt/sc8850_xgextra_check.py: 保存 (パート 6 個、ドラム単発 6 個、バルク 16 バイトの連鎖)、GS リセットで中立、Velocity Limit 64〜96 で 50 / 110 のノートが鳴らず 80 が鳴る、ドラム鍵 36 の Pitch Fine +63 → ピッチ +860 (= 63 セント)、Cutoff +63 → TVF +240、Resonance で Q が変わる、Attack +63 → 立ち上がり 0 → 170 ms、Pitch EG (Initial +63、Attack 48) → 開始 +12 半音から 0.3 秒で戻る。5 / 5
- tools/bughunt/sc8850_xg_check.py --fix --bridge --wrap: 9 / 9 (#34 の bank_stale / detune_lsb も修正後の値)。XG_BANK.mid のエミュ: ch2 の重心 3778 Hz (0027、ドラム) → 955 Hz (0028、ピアノのまま)
- tools/custom/sc8850_build_check.py (基準 Build 0027、7 曲): 書き込み 32408 / 32408 同じ順・同じ値、音量差 0.05 dB 以下、CPU 例外 0。Hisoutensoku 30 秒・Bad Apple (ブラック MIDI) 5 秒とも例外 0
- 実機デモ local/hwtest/SC8850_XG_EXTRA.mid のエミュ: SC8850_XG_EXTRA_emu.wav (0028) と SC8850_XG_EXTRA_emu_b27.wav (0027): 区間 1 は 8 音中 4 音が消える、区間 2 は 500 → 260 Hz、区間 3 はキックの重心 122 / 2036 Hz、スネア 185 → 190 Hz、立ち上がり 100 → 255 ms

## 実機で見ること
1. Build 0028 を書き込み、実機検証キュー 17 (local/hwtest/SC8850_XG_EXTRA.mid) の 3 区間と、local/hwtest/SC8850_XG_BANK.mid で ch2 もピアノのままになること (#34)
2. Build 0027 と同じに動くこと: Hisoutensoku が最後まで鳴る、XG ブリッジのデモ、GS の曲
3. 手持ちの XG の曲 (ドラムのカットオフ / ピッチ EG を使うもの) の聞こえ方
