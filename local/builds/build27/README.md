# SC-8850 カスタム・ファームウェア Build 0027 (Build 0026 + #30 修正 stub の遅延スロットの直し)

**2026-10-07 夜に書き込み、Hisoutensoku の切り出し (local/hwtest/hisou/build27/) が最後まで鳴ることを実機で確認。ブラック MIDI (#30 そのもの) は未**。版 113C / Build 0027 / 10/07/2026 20:49:53。起動画像は local/firmware/splash/splash_user2.png (2 秒)。
作り方 (日時は作った時刻が入る。同じ像を作り直すときだけ `--when 2026-10-07T20:49:53`): `local/venv/bin/python tools/custom/sc8850_build_custom.py local/builds/build27 --build 27 --splash local/firmware/splash/splash_user2.png --splash-ms 2000 --lsp`
md5 a8ddc7954e67364823fd1213b2bbbabe

## 変更 (解析記録 第 68 回)
- **Build 0026 が密度の高い曲で固まる原因の修正**: Build 0024 の不具合 #30 の修正 stub (tools/custom/sc8850_notefix.py、フラッシュ 0x2d6000) は入口 3 つが `bra` の遅延スロットに PC 相対のリテラル・ロード (`mov.l #0x74aa,r3` など) を置いていた。
  実機の SH-2 は遅延スロットの PC 相対ロードを「分岐先 + 2」を基準に計算する (エミュと sh2asm は自分の番地 + 4 で計算していた) ので、実機では r3 がプールの別の語 (0x026c0254) になり `jmp @r3` で暴走する。
  stub はボイスの奪い取り (空きボイス 0) で初めて走るので、Build 0024〜0026 では奪い取りが起きる曲 (ユーザー報告: Our Hisoutensoku (XG) の 0:14、ブラック MIDI) で必ず固まっていた
- 入口を「ロード → bra → nop」に並べ替え (stub 96 B)。表 0x200400 / 0x20040c / 0x200418 の 9 項目は新しい入口 0x2d6000 / 0x2d6006 / 0x2d600c
- sh2asm は遅延スロットの PC 相対ロードを拒否するようにした。エミュの SH-2 コアも実機の規則に直した (local/xptrace/sh2_slot_pcrel.patch)

Build 0026 との像の差: 表 0x200410〜0x200423 (入口の番地)、stub 0x2d6000〜0x2d605f、ビルド番号、末尾の日時

## エミュレーターでの確認 (2026-10-07、実機の規則に直したエミュ)
- Build 0026 の再現: Our Hisoutensoku (XG) で曲の 14.0 秒 (最初の奪い取り) に stub の入口からアドレス・エラー (ベクター 9、0x200412〜) → 不正命令の連続 = 固まる。ブラック MIDI の Bad Apple でも 1.6 秒で同じ
- Build 0027: Hisoutensoku 全曲 170 秒で例外 0 (stub の 15 語が実行され、候補探索 0x74aa / 0x756e が走る)。Bad Apple の先頭 5 秒 (#30 の再現) で例外 0 (修復路 0x73cc も通る)
- tools/custom/sc8850_build_check.py (基準 Build 0026、6 曲: RX_PORT / EFX_ORDER / CHORUS_FB / XG_KEEP / HOCKET64 / XG_BULK): XP への書き込み 32408 / 32408 同じ順・同じ値、音量差 0、CPU 例外 0

## 実機で見ること
1. Build 0027 を書き込み、「4. Our Hisoutensoku (icebhm23230 - XG).mid」を最後まで鳴らす (USB でも DIN でも)。0:14〜0:15 で固まらないこと
2. local/hwtest/hisou/ の切り出し 3 本 (Build 0026 では全部固まった) も通ること
3. ブラック MIDI の Bad Apple (China Black Music Team 2014) を本体 USB で流す: 音は出ずに詰まるが、送信を止めれば応答が戻り、固まらないこと (#30 の修正が実機で効くことの初めての確認)
4. Build 0026 と同じに動くこと (USB ポート 6 本、音、ビットマップ、XG のブリッジ)
