# 実機を基準にした TVA と発音の時刻の校正 (第 117 回、2026-12-15)

ユーザーの依頼: 「実機を基準に校正を試みる」、続けて「原因まで追う」。
[docs/ボイスの式.md](../../../docs/ボイスの式.md) のメモにある実機との差を、実機 (デジタル出力の録音) とエミュ (local xptrace、N=1) の同じ刺激で測り直した。
2 つの差を確かめた。

- 発音の頭: 最初の約 20 標本は実機が 5〜8 % 大きい。
- 離鍵の尾: 実機が約 10 % 長い。

## 結論
- **振幅の道はほぼ合っている。XP の模型は変えていない。**
  - Sine Wave (鍵 60、ベロシティー 100 / 30): 実機とエミュを標本の単位でそろえて引くと、頭 (0〜20 標本) の差は −41〜−47 dB、保持の差は −46〜−49 dB。
  - Piano 1 (ベロシティー 100): 頭の 20〜200 標本の差が −53 dB。
  - 離鍵のあとの減り方の形も同じ (1 周期ごとの包絡が 0.5 dB 以内で重なる)。
- **「頭の 20 標本は実機が 5〜8 % 大きい」は再現しない。** 頭 0〜20 標本の音量の比 (実機 / エミュ) は次のとおり。
  - Piano 1 ベロシティー 100: 1.024。
  - Sine Wave: 1.008 / 1.004。
  - 弱い音 (Piano 1 / Strings ベロシティー 30) は 0.90 / 0.78。ただし値が数 LSB の区間なので、比はあてにならない。
- **「離鍵の尾は実機が約 10 % 長い」は、模型の差ではなかった。離鍵の処理が約 10 ms の刻みに乗っていて、その刻みとの位置で決まる。**
  - 1 回の録音の中では、どの試行も同じ位置になる。試行の間隔 1.8 s が刻みの整数倍だから。録音ごとに、刻みとの位置が変わる。
  - 同じ刺激でも、減り始めの位置 (目印のノート・オンから) は回によって変わった。
    - 実機 3 回: 136 / 297 / 141 標本。
    - エミュ: 169 標本。
  - 離鍵を 0.5 ms ずつ 40 回ずらすと、実機もエミュも同じ鋸歯の形になる (stim_sweep)。範囲と平均は次のとおり。
    - 実機: 88〜404 標本、平均 207〜234。
    - エミュ: 91〜353 標本、平均 199〜221。
  - 前のメモ (実機の尾が長い) は、たまたま実機の刻みの位置が遅かった回を見ていた。
- **ノート・オンの時刻も合っている。最初に「エミュが 0.15〜0.4 ms 遅い」と見えたのは、比べたファームの版が違ったから。**
  - 実機には改造版の Build 0146 が入っている (`hw_verify/verify.py where` で確かめた)。最初はエミュを純正の ROM で鳴らしていた。
  - 0146 の像 (work/roms146/: プログラムだけ local/builds/build146 に差し替え) で鳴らすと、どの試験も実機と重なる。
  - stim_chord: ch3 (音量 0) に N 音の和音を送り、同じ瞬間の最後に目印を鳴らす。--hold は、8 音を前から鳴らしておく版。

  | N 音 | エミュ 純正 | エミュ 0146 | 実機 (0146) | --hold エミュ 0146 | --hold 実機 |
  |---|---|---|---|---|---|
  | 0 | −1.3 | −1.7 | −1.0 | −1.7 | −0.7 |
  | 1 | 23.3 | 16.3 | 13.3 | 17.0 | 15.7 |
  | 4 | 86.7 | 65.3 | 69.7 | 68.0 | 70.7 |
  | 8 | 170.3 | 138.3 | 132.0 | 138.3 | 133.7 |
  | 16 | 341.7 | 277.0 | 274.3 | 277.3 | 274.3 |
  | 32 | 721.7 | 587.3 | 580.0 | 678.3 | 670.7 |
  | 48 | 1677.0 | 1431.3 | 1444.0 | 1431.3 | 1437.3 |

  - 単位は標本 (目印の遅れ、3 回の平均)。
  - 0146 は、1 音あたり実機と 1〜3 % 以内で合う。純正は約 1.25 倍遅い。この比は、遅れの短縮の改造の効き目そのもの。
  - stim_on も 0146 で合う。
    - hold: エミュ +1.9、実機 +2.6 / +1.9。
    - hold4: エミュ −32.5、実機 −30.1 / −31.5。
  - stim_sweep (離鍵の刻み) も、エミュ 0146 は 92〜373 標本で、実機 (88〜404) と同じ鋸歯になった。
  - 振幅は版によらない。0146 で鳴らすと Piano 1 の差は、20〜200 標本が −73 dB、保持が −67 dB だった。
  - 残りは頭の 20 標本の 1〜2 % (差 −34〜−43 dB) だけ。
- **実機と比べるときは、エミュに実機と同じ版の像を読ませる。** `SC8850_ROMS=<像のフォルダー>` で切り替えられる。
- 時計の速さ: 試行の間隔 (57600 標本) は、実機で −5〜0 ppm。実機の標本の時計と Mac の送り出しは合っている。

## 録音の道具の直し
tools/hwtest/sc8850_hwrec.py は、ffmpeg (avfoundation) をやめて local/bin/audiorec (CoreAudio から直接録る) で録るようにした。

- ffmpeg で "Invalid PCM packet, data has size 4" が出たあと、標本の枠がずれた。途中から 0 dBFS 近い雑音になった。24 ビットで受けても 32 ビットで受けても同じ。
- ほかに ffmpeg の s24le で録る道具がある。sc8850_hwtest_tail.py、sc8850_hwburst.py、sc8850_hwtest_modewait.py、sc8850_hwtest_sendpair.py。
  - これらの録音で急に大きな雑音が出たら、同じ枠のずれを疑う。
  - 完全な 0 の判定 (EFX の無音) は、ずれても変わらない。

## ファイル
| ファイル | 中身 |
|---|---|
| stim.py → stim.mid | GS リセットのあと、Piano 1 / Strings / Sine Wave の鍵 60 を、ベロシティー 100 / 30 で 1 s ずつ |
| compare.py | 音ごとに、保持の音量・頭の 20 標本ずつの比・離鍵から −20〜−100 dB までの時間 |
| diffwave.py | 標本の単位でそろえて引き、区間ごとの差 (dB) と音量の比 |
| release.py | 離鍵の前後の包絡を、半周期ごとの最大で並べる |
| stim_off.py → stim_off.mid / stim_sweep.mid | 左 (ch1) の離鍵と同じ瞬間に、右 (ch2) で目印の音を鳴らす (--sweep で離鍵を 0.5 ms ずつずらす) |
| meas_off.py | 復調で左の振幅を出し、保持から 1.5 dB 下がる点を測る (目印の頭から、標本) |
| stim_on.py → stim_on.mid、meas_on.py | ノート・オンの遅れを、鳴っているボイスの有無で比べる |
| stim_chord.py → stim_chord.mid / stim_chordh.mid (--hold)、meas_chord.py | 和音の大きさ N ごとの目印の遅れ |
| work/roms146/ | 0146 の像 (プログラムだけ差し替え、ほかは local/rom/stock へのリンク)。git の外なので、なければ作り直す |
| work/ | 録音とエミュの出力 (.npy、git の外) |

手順:

    C=local/analysis/calib_tva
    local/venv/bin/python tools/common/smf_to_xptrace.py $C/stim.mid $C/work/emu.npy --tail 2
    local/venv/bin/python tools/hwtest/sc8850_hwrec.py $C/stim.mid $C/work/hw1.npy 30
    local/venv/bin/python $C/compare.py $C/stim.mid.json $C/work/emu.npy $C/work/hw1.npy
    local/venv/bin/python $C/diffwave.py $C/stim.mid.json $C/work/emu.npy $C/work/hw1.npy
    (stim_off / stim_sweep / stim_on / stim_chord も同じ形。録る秒は 33 / 76 / 48 / 70)
    実機と同じ版で鳴らす: R=$C/work/roms146; mkdir -p $R; for f in sc8850_boot.bin sc8850_data.bin sc8850_wave.bin sc8850_wave_chip1.bin sc8850_wave_chip2.bin; do ln -sf $PWD/local/rom/stock/$f $R/; done
    cp local/builds/build146/R01678145_custom_b0146.bin $R/sc8850_program.bin; SC8850_ROMS=$PWD/$R local/venv/bin/python tools/common/smf_to_xptrace.py ...
