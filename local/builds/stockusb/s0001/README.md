# S0001: ほぼ純正 + USB の標準化 + USB の書き換え (2026-12-19)

ユーザー「ほぼ純正、USB の標準化と書き換え機能だけつけた ROM 作って」。純正の動きを実機で確かめ、USB で開発版へ戻れるようにするための像。
純正を実機に書くと USB で戻せない (DIN の送り口が要る) ので、その代わり。

- 像: `R01678145_stockusb_s0001.bin` (純正と 1,926 バイト違う)。組み立て: `local/venv/bin/python tools/custom/sc8850_build_stockusb.py local/builds/stockusb/s0001 --build 1`
- 入っているもの (それだけ):
  1. 版の表示: VERSION 画面に版 113B・Build 0001・組み立ての時刻 (サブ MCU へ渡す版 0x0113 は純正のまま)
  2. USB の標準化 (sc8850_usbmidi.py): サブ MCU の記述子だけ。クラス準拠の USB-MIDI、VID:PID 0582:0003 (開発版・汎用版と同じ。Linux では USB-MIDI が出ない)
  3. 表示の SysEx の入口 (sc8850_bitmapfx.py の汎用版の形): 30 xx xx を書き換えへ渡すだけ
  4. USB の書き換え (sc8850_usbflash.py の汎用版の形): 5 命令だけ。**書き終えたら画面に出して止まる → 電源を入れ直す**
- 入っていないもの: DC の直し、速くする改造 (SERV・ASGN・PRON・USB・TCB など)、不具合の直し (#21〜#43 ほか、EFX の切り替えの直しを含む)、XG の改造、
  ALL の仕様変更、吸い出し、起動画面、液晶まわり、起動の時間切れ
- updater/ と updater_skipff/: 起動 ROM の DIN の更新用 MIDI (いざというときの戻り道)

## エミュで確かめたこと
- 鳴り方: SpeedcoreSample (heavy_demo の sq2_k12.mid) を鳴らし、純正とサンプル単位で同じ (違うサンプル 0)
- 記述子: `sc8850_usbmidi.py --check` で問題なし (USB はエミュでは試せない。記述子の改造は開発版・汎用版と同じもので、実機で動いている)
- USB の書き換え: 下の途中の像を両方向に全段流し (local/analysis/stockusb/emu_steps.py)、各段で STATUS の返事が来て、書き換え後のフラッシュが狙いと一致

## 0173 ⇄ S0001 は差が大きい: 途中の像を順に送る
差は約 246 KB、書き込み部の預かり場所 (76 KB) を超える。送り手にそのまま渡すと若いブロックから分けて書き、途中の像が 0173 と純正の混ざりもの
(フックがまだ書いていない場所へ跳ぶ) になって起動しない恐れがある → USB では戻せなくなる。
`tools/firmware/sc8850_usbflash_steps.py` で、どの途中の像も「古い版そのもの」か「新しい版そのもの」として動く順に分けた。
- from0173/step1〜5: step1 が切り替え (両方が使う語、19.6 KB)、2〜5 は後片付け (純正の空き領域に残った 0173 の中身を FF に)。
  step1 の時点で中身は S0001 として動く (エミュで鳴り方が純正と同じ)
- to0173/step1〜5: 1〜4 が準備 (S0001 の空き領域に 0173 の中身を先に書く、S0001 の動きは変わらない)、step5 が切り替え

実機では順に (各段のあと、画面の指示どおり電源を入れ直す):

    local/venv/bin/python tools/firmware/sc8850_usbflash_send.py send local/builds/stockusb/s0001/from0173/step1.bin
    …step2.bin … step5.bin (step5 = R01678145_stockusb_s0001.bin と同じ)

戻すときは to0173/step1〜5。送り手は本体のハッシュから今の像を local/builds/ の中から探す (途中の像もここに置いてあるので見つかる)。
