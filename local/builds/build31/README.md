# SC-8850 カスタム・ファームウェア Build 0031 (Build 0030 + 不具合 #19 の修正)

**実機では未試験**。版 113C / Build 0031 / 10/07/2026 23:31:13。起動画像は local/firmware/splash/splash_user2.png (2 秒)。
作り方 (同じ像を作り直すときだけ `--when 2026-10-07T23:31:13`): `local/venv/bin/python tools/custom/sc8850_build_custom.py local/builds/build31 --build 31 --splash local/firmware/splash/splash_user2.png --splash-ms 2000 --lsp`
md5 00461ce5c31183aca1aa1391299f286f (アップデーターを復号して像と一致)

## 変更 (解析記録 第 71 回、tools/custom/sc8850_peqfix.py)
- **#19 パラメトリック EQ (Stereo-EQ の M1 / M2、Spectrum の帯) の周波数が表示より低い** (2026-10-05 に実機で確定、315 Hz → 279 Hz):
  周波数の段ごとの係数 F (表 0x22c728) は 2 sin(πf/fs) を 8 ビットに切り捨てたもので、記録 (0x22c74a〜、17 段 × ゲイン 25 × Q 5 の 5 バイト) は切り捨て前の F を前提に作られていた。
  極の位置は記録の c2 / c3 と F の積で決まるので、F の表は変えずに (Spectrum の LSP プログラムも同じ F を持つ)、全記録の c2 / c3 / c5 を表示どおりの周波数の RBJ ピーキング EQ (Q = 表示 / 2) から作り直した。
  近い符号を両方の桁 (1/128、1/32) で試し、応答の誤差が最小のものを採る。c1 はそのまま (内部の音量を変えない)。ゲイン 0 の記録はそのまま
- 段ごとの誤差 (ゲイン ±6 / ±12 dB、Q 全部、モデル上): peq_report.txt。例: 315 Hz の段はピーク −211〜−125 セント・最大誤差 7.1 dB → −39〜+47 セント・0.7 dB。
  250 Hz の Q9 だけ 2.6 dB 残る (F が小さい段で Q が高いと 8 ビットの係数の刻みが粗い。純正は 3.2 dB)

Build 0030 との像の差: 記録 0x22c74a〜0x22ee5a の一部 (5,906 バイト)、ビルド番号、末尾の日時

## エミュレーターでの確認 (2026-10-07)
- local/hwtest/SC8850_PEQ_FREQ.mid (正弦波の掃引、M1 Q9 +12 dB): 315 Hz 279.2 → 316.5 Hz、630 Hz 598.8 → 638.0 Hz (測定の刻み 1/4 半音)、400 Hz 398.8 Hz (対照、変わらず)。ゲインは +11.8 → +12.0 dB
- Spectrum (同じ記録を使う) の帯 1 / 2 (Width 9 +12 dB): 239.3 → 258.4 Hz、478.9 → 498.8 Hz
- tools/custom/sc8850_build_check.py (基準 Build 0030、8 曲): 書き込み 32408 / 32408 同じ、例外 0、音の差なし。XG の追加機能 ALL OK、DIN 起動・Hisoutensoku 全曲で例外 0

## 実機で見ること
1. Build 0031 を書き込み、local/hwtest/SC8850_PEQ_FREQ.mid を録音 → `tools/hwtest/sc8850_hwtest_peqfreq.py measure`: 315 Hz の山が 316 Hz 前後 (Build 0022 の実機は 279.2 Hz)
2. #29 (Build 0030 の分): エディット・オールの M.Tune と U.INST で [DEC]+[INC] が出ること
