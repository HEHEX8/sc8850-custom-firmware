# SC-8850 カスタム・ファームウェア Build 0021 (Build 0019 + 不具合 #20 と #25 の修正) — Build 0022 で置き換え、書き込まない

**実機では未試験**。版 113C / Build 0021 / 10/05/2026 18:00:00。起動画像は local/firmware/splash/splash_user2.png (2 秒)。Build 0020 (#20 だけ) は書き込まずにこれで置き換える。
作り方: `local/venv/bin/python tools/custom/sc8850_build_custom.py local/builds/build21 --build 21 --when 2026-10-05T18:00:00 --splash local/firmware/splash/splash_user2.png --splash-ms 2000 --lsp`

## 変更 (tools/custom/sc8850_bugfix.py)
- #20 Delay の時間を変えると Chorus Feedback が消える → 遅延線の組み直しの最後 (状態 6) で CRAM 0x97 を Chorus の設定から書き戻す (追加コード 0x2b7a00、状態表 0x222044)。詳細は build20/README.md
- #25 FB P.Shifter を選んだ直後、Hi Gain のシェルビングの b1 が LSP プログラムの像の値 (+0x088d) のままで、既定値 58 (−6 dB) の係数 (0xf7c4) と符号が逆。
  低域 +1.8 dB / 高域 −7.8 dB で鳴る (本来 0 / −6 dB)。58 を送っても変化なしとして省かれる → 像の 2 チャンネル分の cc を 08/8d → f7/c4 に
  (純正の位置 0x2333e0 / 0x233420 と、直流カット修正で組み直した写し 0x2a6408 / 0x2a6448)
- Build 0019 との差: 0x222044、0x2333e3-7、0x233423-7、0x2a640b-f、0x2a644b-f、0x2b7a00-0x2b7a37、版・日時・チェックサム

## エミュレーターでの確認 (2026-10-05)
- tools/custom/sc8850_build_check.py (基準 Build 0019): XP への書き込み 32408 / 32408 同じ順・同じ値、CPU 例外 0。SC8850_REVERB_TIME / SC8850_PEQ_FREQ は完全に同じ、
  SC8850_CHORUS_FB と SC8850_EFX_ORDER だけ変わる (意図どおり)
- SC8850_CHORUS_FB.mid: 尾 / 打撃 +16 / +16 / +16 dB (純正 +16 / −44 / +16)
- SC8850_EFX_ORDER.mid の #25: 選んだ直後 −36.14 dB、Hi Gain 59 → 58 の後 −36.12 dB (純正 −34.37 / −36.13)。#22 / #24 は直していないので純正と同じ
- アップデーター: 復号して像と完全一致 (md5 2cd847f1…)

## 実機で見ること
1. 純正 (か今のビルド) で実機検証キュー 9 (#20) と 10 (#22 / #24 / #25) を録り、実機でも起きることを確かめる
2. Build 0021 を書き込み、SC8850_CHORUS_FB.mid の第 2 段がこだまを続けること、SC8850_EFX_ORDER.mid の #25 の 2 音が同じ音量になることを確かめる
