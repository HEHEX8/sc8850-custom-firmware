# SC-8850 カスタム・ファームウェア Build 0054 (Build 0053 + Gate Reverb の修正)

2026-10-09 に USB で書き込み、実機で確認 (local/hwtest/build54/、解析記録 第 90 回)。
作り方: `local/venv/bin/python tools/custom/sc8850_build_custom.py local/builds/build54 --build 54 --splash local/firmware/splash/splash_user2.png --splash-ms 2000 --lsp`

## 変更 (hand26)
- Gate Reverb (プログラム 26): 入口の直流カット (状態 ring[07]、出力は ERAM と一時セルにしか置かれない) に sign_fix。入力が無音のとき y = 状態なので、
  y の代わりに状態の符号を使う (「状態が負なら +2」)

## 確認
- エミュ: 刺激 12 通りすべてで出力が完全な 0、内部で動くセルも 0 (修正前は 6 通りで残り)。鳴っている間の Build 0053 との差 −60〜−62 dB
- 実機: Gate Reverb を刺激 12 通り、すべて完全な 0 (修正前は 2 回中 1 回で残り)
