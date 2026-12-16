# Build 0106 (= Build 0105 + XG の Variation Send を CC94 でも、SYSTEM つなぎの送りの量) — 実機未試験

2026-10-21 作成。作り方: `local/venv/bin/python tools/custom/sc8850_build_custom.py local/builds/build106 --build 106 --splash local/firmware/splash/splash_user2.png --splash-ms 2000 --lsp`
ユーザーの指示 (2026-10-21): 「橋渡しを CC94 (Variation Send) にも反応させて。SYSTEM つなぎで歪みが強すぎないよう、送りの量の扱いも考えて」
きっかけ: only my railgun (local/analysis/xg_railgun/) のギターの AMP SIMULATOR が、送りが CC94 なので鳴らなかった。

データ ROM は 0105 と同じく xg2 と組む。0105 からの違いは橋渡し (tools/custom/sc8850_xgbridge.py、解析記録 第 107 回) と版の日時だけ。SHA-256 df10f364…

## 変えたこと

| | 0105 | 0106 |
|---|---|---|
| CC94 (XG モード) | ファームが捨てる (0x207d4e) | パートの +0x412 に書き、SysEx 08 nn 14 と同じく Variation Send として扱う (pool 語 0x207e00 → 橋渡しの cc94) |
| SYSTEM つなぎで送りのあるパート | EFX を丸ごと挿す (Drive などは XG の値のまま) | 効きの割合 w = 送り x Return / (127 x 64) (送りはいちばん大きいパート) から量を決める |
| Balance / Mix のある種類 (Reverb、Chorus、Flanger、Hexa Chorus、Phaser、Enhancer、Pitch Shifter、Lo-Fi) | XG の P10 (Dry/Wet) をそのまま | Balance / Mix = 127 w / (1 + w)、EFX Level 127 (Return は w に入れた)。XG の Dry/Wet は出さない |
| Overdrive / Distortion 系 (AMP SIMULATOR、DIST / OD、+ DELAY) | Drive = XG の値 | Drive = XG の値 x 2w / (1 + w) (XG の値を超えない) |
| 量のつまみの無い種類 (Tremolo、Auto Pan、Rotary、EQ、Compressor、Auto Wah) | 送りがあれば挿す | w >= 0.5 のときだけ挿す |
| 送りを種類より先に送る曲 | 送りの後に種類が来ても挿さない | パートごとの送りを覚えておき、種類・つなぎ方・Return が変わるたびに挿し直す (変わったパートにだけ 40 4x 22) |

GS モードの CC94 は今まで通り (Delay Send、+0x412)。

## エミュ

- 橋渡しが出す DT1 (local/analysis/xg_railgun/dt1log.py): 曲と同じ順で Overdrive、CC94 10 → Drive 19、パート 11 / 12 に EFX。
  送りが先 (CC94 100 → 種類) → Drive 56 でパート 1 に、Return 127 → Drive 64 (XG の値で頭打ち)。Chorus に SysEx の送り 64 → Balance 43 と Level 127、
  送り 0 → パートを外す。Tremolo は送り 20 で挿さず 127 で挿す。insertion に切り替えると送りで挿したパートを外し、Variation Part に挿す
- 前からの XG の検査 (tools/bughunt/sc8850_xg_check.py --fix --bridge): 7 件とも期待どおり。partmode は 0105 でも検査の道具が落ちる (今回とは関係なし)
- only my railgun のギター 2 本 (送り 10、Return 64 → w 約 0.09、Drive 127 → 19): 純正より +4.0 dB、波高率 3.04 → 2.28 (歪んで詰まる)。
  量の扱いなし (Drive 127) は +7.7 dB、2.14。全体は純正より +0.24 dB (1〜4 kHz で +1.4〜2.1 dB)

## 気をつける点

- MU の SYSTEM つなぎは原音がそのまま残り、送り 10 なら効果音は約 −22 dB 足されるだけ。8850 の EFX は挿すしかないので、量を下げても原音は残らない。
  この曲のギターは、0106 でも MU よりはっきり歪む見込み (Drive 19 でもアンプの模擬の音色と歪みが乗る)
- 1 つの EFX を分け合うので、送りの違うパートが複数あると、いちばん大きい送りで量が決まる
