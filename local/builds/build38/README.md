# SC-8850 カスタム・ファームウェア Build 0038 (XP の 3 つの入口を「出力を 0 へ」の nudge に、EFX の直流カット修正は 3 本だけ)

**2026-10-08 に USB で書き込み、実機で確認** (local/hwtest/build38/)。版 113C / Build 0038。起動画像は local/firmware/splash/splash_user2.png (2 秒)。
作り方: `local/venv/bin/python tools/custom/sc8850_build_custom.py local/builds/build38 --build 38 --splash local/firmware/splash/splash_user2.png --splash-ms 2000 --lsp`

## Build 0035 からの変更 (解析記録 第 79〜82 回)
- XP のリバーブ (チップ 1)・コーラス・ディレイ (チップ 0) の入口の直流カットの nudge を、状態 S ではなく出力 A を 0 へ寄せる形 (S −= clamp(A, −1, 1)) に。
  EFX からの送りに乗る一定の直流も入口で打ち消す (Build 0035 の形では約 200 LSB が素通りして帰還ループの種になった)
- EFX (LSP) のプログラムの直流カット修正 (第 35〜36 回、40 本) を、効果が確かめられた 3 本だけに絞った: Rotary (9)、Tremolo Chorus (13)、Chorus//Delay (39)。
  ほかの 37 本 (Lo-Fi 1 を含む) は純正のプログラムに戻した

## 確認
- エミュ (65 種 × 刺激 4 通り、和音の 30 秒後): 完全な 0 は 40 本修正 219 / 修正なし 209 / 5 本だけ 221 回 (260 回中)。演奏中の差は Build 0036 比 0.1 dB 以下
- 実機 (Build 0037 / 0038 / 0036 / 修正なし、各タイプ 1〜4 回): Rotary・TremoloChorus は修正ありで 0、なしで揺れが残る。Cho/Delay 修正あり 4/4・なし 3/4。
  DS→Delay は差なし (4/4)、OD1/OD2 は修正ありの方が悪い (2/4 対 4/4)、Distortion は差なし (修正あり 1/3、純正 1/4、残りは rms 73・直流 +16)。3 Tap Delay は 0
- 残る EFX 自身の揺れ (実機): Tremolo (rms 10.7)、Rotary Multi (3.9)、Distortion (73、起きたり起きなかったり)、OD1/OD2 (59、修正ありのとき)。エミュの値とよく合う
