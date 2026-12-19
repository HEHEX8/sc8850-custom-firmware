# SC-8850 の隠し XG モード: XG パラメーター・チェンジの効き方 (Build 0067)

2026-10-11 作成。8850SEQ が XG の曲を作るときに「送ってよいもの」を決めるための資料。

> **2026-12-19 の注記: この資料の表は Build 0067 の時点のもの。** そのあと Build 0105〜0146 (2026-10-21〜25) で XG の再生を MU1000 に合わせた
> (版ごとは [更新履歴_開発版.md](更新履歴_開発版.md) の「XG の再生を MU1000 に合わせる」、汎用版は G0006 から、詳しくは解析記録 第 105〜112 回)。主な違い:
> - Reverb / Chorus / Variation の値の換算を、MU1000 と同時に録って詰めた (0112〜0124)。下の表の「近似」はそれより前の形
> - **CC94 (Variation Send) が効く**、SYSTEM つなぎの EFX でも送りの量が効く (0106)
> - **XG モードで NRPN が効く** (純正の XG On が切る Rcv NRPN を立てる)、XG だけのドラムの NRPN 14〜17 / 19 も効く (0135、ドラムのアタック・ディケイの向きは 0137)
> - CC71 / CC72 / CC74 の換算 (0126〜0129)、CC7 に音色ごとの倍率 (0128〜0145)、音色・キットの選び方 (0105、データ ROM の XG 版と組む)
> - 外からの GS の SysEx で XG を抜けない、XG の表示メッセージ (0134)、UTIL > INIT に Initialize XG (0146)
> - XG のドラムの拡張の表のずれ (#45) と RAM の重なり (#44) を直した (0155)

## 凡例と根拠

- **効き方**
  - **純正**: 純正ファームの XG 処理がそのまま反映する。
  - **ブリッジ**: 改造の XG → GS ブリッジ (tools/custom/sc8850_xgbridge.py、Build 0026〜) が GS の DT1 に訳して反映する。
    中身は近似。
  - **追加**: 改造の XG extras (tools/custom/sc8850_xgextra.py、Build 0028〜) が自前の表に保存する。
    ノート・オンとボイスの組み立てのときに当てる。
  - **×**: 効かない (受けても何も変わらない)。
- **根拠**
  - 【エ】= 今回、Build 0067 の ROM (local/builds/build67/R01678145_custom_b0067.bin) でエミュを動かして確認した。
    XG System On のあと 1 通ずつ送り、RAM 0x1000000〜0x107ffff の差分を見た (パラメーターごとに範囲の下端と上端の 2 値)。
    ブリッジの項目は、DT1 の組み立てバッファー 0x1010800 の変化と、GS 側の値の変化の両方を見た。
    (作業スクリプトと生の結果は一時領域に置いたもので、残していない)
  - 【記】= docs/解析記録.md (第 23・66・67・69 回)、docs/不具合候補.md、改造のソースの表から読んだだけ。
  - 【実】= 実機で確認済み (記録による)。
- **XG のデバイス番号**: F0 43 1n 4C の n は 0〜F のどれでも受ける (本体の番号と照合しない)【エ】。
- **2 バイトの項目**: 2 バイトのもの (Type MSB/LSB、Variation P1〜P10、Insertion の 30〜43、Detune) は、**偶数番地から 2 バイトを 1 通で送る**のが安全。
  - ブリッジは MSB を 1 つの共通の溜め場所 (状態 +5) に溜め、LSB が来たときに適用する。
  - この溜め場所は Variation と Insertion で共有している。MSB だけ・LSB だけの別送りは、別の項目の MSB が混ざるおそれがある【記: ソース】。

## 1. システム (F0 43 1n 4C 00 00 xx)

| 番地 | パラメーター | 効き方 | 写し先・変換 | 注意 |
|---|---|---|---|---|
| 00 00 00〜03 | Master Tune (4 ニブル) | 純正【エ】 | 内部のマスター・チューン (0x10527b2) | 0x7ff で頭打ち【記】 |
| 00 00 04 | Master Volume | 純正【エ】 | 0x10527b4 (GS 40 00 04 と同じ所) | |
| 00 00 05 | Master Attenuator | ×【エ】 | 読むだけ | |
| 00 00 06 | Transpose | 純正【エ】 | 0x10527b7 | 40〜88 に丸め【記】 |
| 00 00 7D | Drum Setup Reset | ×【エ】 | 読むだけ | ドラム・セットアップは戻らない |
| 00 00 7E | XG System On | 純正 + 改造【記・実】 | XG の旗 = 1、GS リセット、全パートのマップ 119。改造は先にブリッジの状態と extras の表を中立に戻す | 中で GS リセットを走らせ、GS リセットより重い。受信の再開はエミュで約 48 ms (Build 0067、GS リセットは約 37 ms)。送った後は 55 ms 待つ (実機は未測定) |
| 00 00 7F | All Parameter Reset | 部分的【エ】 | 全パートに 0x208056【記】 | パート音量・ドラム・エフェクトは戻らない (エミュ)。初期化には XG System On を使う |

## 2. エフェクト (02 01 xx: Reverb / Chorus / Variation)

### Reverb

| 番地 | パラメーター | 効き方 | 写し先・変換 | 注意 |
|---|---|---|---|---|
| 02 01 00-01 | Reverb Type MSB / LSB | 純正【エ】 | GS Reverb Macro / Character。HALL1→Hall1、HALL2→Hall2、ROOM1〜3→Room1〜3、STAGE1/2→Hall1、PLATE→Plate、WHITE ROOM / CANYON / BASEMENT→Room1、TUNNEL→Plate【記】 | NO EFFECT (00 00) と表にない LSB は無視 (リバーブは止まらない)。止めたいときは Reverb Return 0 |
| 02 01 02 | Reverb P1 (Reverb Time) | 純正【エ】 | GS Reverb Time。XG 0〜69 → 折れ線表 0x21e198【記】 | |
| 02 01 03 | P2 (Diffusion) | ×【エ】 | | |
| 02 01 04 | P3 (Initial Delay) | ブリッジ【エ】 | GS Pre-delay 40 01 37 = 値 x2 (127 で頭打ち) | |
| 02 01 05 | P4 (HPF) | ×【エ】 | | |
| 02 01 06 | P5 (LPF Cutoff) | ブリッジ【エ】 | GS Pre-LPF 40 01 32。0x38 から 4 刻みで 0〜7 | 粗い近似 |
| 02 01 07〜0B、10〜15 | P6〜P16 | ×【エ】 | | |
| 02 01 0C | Reverb Return | 純正【エ】 | GS Reverb Level | |
| 02 01 0D | Reverb Pan | ×【エ】 | | |

### Chorus

| 番地 | パラメーター | 効き方 | 写し先・変換 | 注意 |
|---|---|---|---|---|
| 02 01 20-21 | Chorus Type MSB / LSB | 純正【エ】 | GS Chorus Macro。CHORUS1〜3 / CELESTE1〜3→Chorus1、LSB 02 のもの→Chorus3、FLANGER1〜3→Flanger、SYMPHONIC / PHASER / ENSEMBLE DETUNE→Chorus1【記】 | 2 バイトで送る (LSB で決まる)。表にないものは無視 |
| 02 01 22 | P1 (LFO Freq) | ブリッジ【エ】 | GS Chorus Rate 40 01 3D (そのまま) | 値の尺度は近似 |
| 02 01 23 | P2 (LFO PM Depth) | ブリッジ【エ】 | GS Chorus Depth 3E | 〃 |
| 02 01 24 | P3 (Feedback) | ブリッジ【エ】 | GS Chorus Feedback 3B | 〃 (XG は 64 中心の ±、GS は 0〜127) |
| 02 01 25 | P4 (Delay Offset) | ブリッジ【エ】 | GS Chorus Delay 3C | 〃 |
| 02 01 26〜2B、30〜35 | P5〜P16 | ×【エ】 | | |
| 02 01 2C | Chorus Return | 純正【エ】 | GS Chorus Level | |
| 02 01 2D | Chorus Pan | ×【エ】 | | |
| 02 01 2E | Send Chorus To Reverb | ブリッジ【エ】 | GS Chorus Send To Reverb 3F | |

### Variation

本体のエフェクトは「EFX (挿入エフェクト) 1 系統 + System Delay」。ブリッジは Variation をタイプによって振り分ける。

- **ディレイ系** (DELAY L,C,R / DELAY L,R / ECHO / CROSS DELAY): 本体の System Delay に写す。
- **それ以外**: EFX に写す。
- 接続が SYSTEM のときは、Variation Send > 0 のパートに EFX を挿す。
- 接続が INSERTION のときは、Variation Part のパートだけに EFX を挿す。
- EFX は 1 系統なので、後から設定した方 (Variation か Insertion 1) が持つ。
- XG On 直後のブリッジの状態は「ディレイ系 / SYSTEM / パートなし」【記】。

| 番地 | パラメーター | 効き方 | 写し先・変換 | 注意 |
|---|---|---|---|---|
| 02 01 40-41 | Variation Type MSB / LSB | ブリッジ【エ】 | EFX Type 40 03 00 (下の表)。ディレイ系なら EFX を外して System Delay | 2 バイトで送る。LSB の違いは無視 (MSB の LSB 0 の項目に)、未知は Thru |
| 02 01 42〜55 (2 バイトずつ) | Variation P1〜P10 | ブリッジ (タイプの写像にある P だけ)【エ】 | EFX のパラメーター 40 03 03〜16 か、System Delay 40 01 5x。14 ビット値 (MSB<<7\|LSB) を変換 (EFX へは 127 で頭打ち) | 必ず MSB・LSB を 1 通で。EFX を Insertion 1 が持っているあいだは無視 |
| 02 01 56 | Variation Return | ブリッジ【エ】 | EFX Level 40 03 16 (EFX のとき) / Delay Level 40 01 58 (ディレイ系) | |
| 02 01 57 | Variation Pan | ×【エ】 | | |
| 02 01 58 | Send Variation To Reverb | ブリッジ【エ】 | EFX Send To Reverb 40 03 17 / Delay Send To Reverb 40 01 5A | |
| 02 01 59 | Send Variation To Chorus | ブリッジ (EFX のときだけ)【エ】 | EFX Send To Chorus 40 03 18 | ディレイ系では × (GS の Delay にコーラスへの送りがない) |
| 02 01 5A | Variation Connection | ブリッジ【エ】 | ブリッジの状態 + EFX の パート・スイッチ 40 4x 22 を出し直す | |
| 02 01 5B | Variation Part Number | ブリッジ【エ】 | INSERTION 接続のとき、そのパートに EFX を挿す (前のパートは外す) | 7F = なし |
| 02 01 5C〜60 | MW / Bend / CAT / AC1 / AC2 Variation Control Depth | ×【エ】 | | |
| 02 01 70〜75 | Variation P11〜P16 | ブリッジ (写像にある P だけ。今の表には P11 以降の写し先なし)【エ】 | | 実質 × |

**Variation / Insertion のタイプの写像** (XGFX 表)【記: sc8850_xgbridge.py。代表は【エ】で確認】

- HALL / ROOM / STAGE / PLATE / KARAOKE / AMBIENCE → Reverb (EFX 01 55)
- ER / GATE / REVERSE GATE → Gate Reverb
- CHORUS / CELESTE / ENSEMBLE DETUNE → Stereo Chorus
- FLANGER → Stereo Flanger
- SYMPHONIC → Hexa Chorus
- ROTARY SP (2 種) → Rotary
- TREMOLO → Tremolo
- AUTO PAN → Auto Pan
- PHASER → Phaser
- DISTORTION → Distortion
- OVERDRIVE / AMP SIM → Overdrive
- 3-BAND / 2-BAND EQ → Equalizer
- AUTO WAH / TOUCH WAH → Auto Wah
- PITCH CHANGE → 2 Pitch Shifter (Coarse のみ)
- AURAL EXCITER → Enhancer
- COMPRESSOR → Compressor
- LO-FI → Lo-Fi
- (COMP / WAH +) DIST + DELAY → DS → Delay
- (COMP / WAH +) OD + DELAY → OD → Delay
- NOISE GATE / VOICE CANCEL / THRU / NO EFFECT → Thru
- ディレイ系 4 種 → System Delay。写す先は次のとおり。ほかの P は ×。
  - 遅れ時間 (0.1 ms 単位) → Delay Time Center 40 01 52 (値 / 128 + 1)
  - Feedback → 59
  - レベル → 58
  - High Damp → 51
- 各タイプで写す P は 2〜7 個。例: FLANGER = P1 Freq, P2 Depth, P3 FB, P4 Delay, P7 EQ, P9, P10。
  それ以外の P を送っても変わらない。
- 値の尺度は同系統の EFX パラメーターに並べただけ (近似)。

## 3. Multi EQ (02 40 xx)

本体の EQ (GS 40 02 00〜03 の 2 バンド) に写す。

| 番地 | パラメーター | 効き方 | 写し先・変換 | 注意 |
|---|---|---|---|---|
| 02 40 00 | EQ Type (flat / jazz / pops / rock / classic) | ×【エ】 | | プリセットは使えない。Gain / Freq を直接送る |
| 02 40 01 | EQ Gain 1 | ブリッジ【エ】 | EQ Low Gain 40 02 01 (そのまま) | |
| 02 40 02 | EQ Frequency 1 | ブリッジ【エ】 | EQ Low Freq 40 02 00: 0x17 (280 Hz) 以上 → 400 Hz、未満 → 200 Hz | 2 択 |
| 02 40 03 / 04 | EQ Q1 / Shape 1 | ×【エ】 | | |
| 02 40 05〜0F | EQ バンド 2〜4 (Gain / Freq / Q) | ×【エ】 | | |
| 02 40 11 | EQ Gain 5 | ブリッジ【エ】 | EQ High Gain 40 02 03 | |
| 02 40 12 | EQ Frequency 5 | ブリッジ【エ】 | EQ High Freq 40 02 02: 0x2F (4.5 kHz) 以上 → 6 kHz、未満 → 3 kHz | 2 択 |
| 02 40 13 / 14 | EQ Q5 / Shape 5 | ×【エ】 | | |

- GS の EQ はパートごとに EQ スイッチ (40 4x 20) があり、オンのパートにだけ掛かる。
  XG の Multi EQ は全体に掛かるので、聞こえ方は違う【記: GS の仕様】。

## 4. Insertion Effect (03 nn xx)

| 番地 | パラメーター | 効き方 | 写し先・変換 | 注意 |
|---|---|---|---|---|
| 03 00 00-01 | Insertion 1 Type MSB / LSB | ブリッジ【エ】 | EFX Type (Variation と同じ表)。ディレイ系は何もしない | 2 バイトで送る。EFX は Insertion 1 のものになる |
| 03 00 02〜0B | Insertion 1 P1〜P10 (1 バイト形) | ブリッジ (写像にある P だけ)【エ】 | EFX パラメーター | |
| 03 00 0C | Insertion 1 Part Number | ブリッジ【エ】 | そのパートに EFX を挿す (40 4x 22) | XG On 後は 7F (なし)。**送らないと EFX がどのパートにも掛からない** |
| 03 00 0D〜11 | MW / Bend / CAT / AC1 / AC2 Control Depth | ×【エ】 | | |
| 03 00 20〜25 | Insertion 1 P11〜P16 | ブリッジ (写像にある P だけ)【エ】 | | 今の表では実質 × |
| 03 00 30〜43 (2 バイトずつ) | Insertion 1 P1〜P10 (2 バイト形) | ブリッジ【エ】 | 1 バイト形と同じ (14 ビット値を変換) | MSB・LSB を 1 通で |
| 03 01 xx 以降 | Insertion 2〜4 | ×【エ】 | | 何も起きない (#31 の修正で安全に読み飛ばす) |

## 5. マルチパート (08 nn xx、nn = 00〜3F)

- パート nn は 64 パートすべてを受ける (nn ≥ 0x40 は無視)【記】。
- 以下、パート 1 (nn = 00) で確認した。

| 番地 | パラメーター | 効き方 | 写し先・変換 | 注意 |
|---|---|---|---|---|
| 08 nn 00 | Element Reserve | ×【記】 | | |
| 08 nn 01 | Bank Select MSB | 純正 + #34 修正【エ・実】 | パートごとの保留 (extras 表 +6) に溜めるだけ。03 で適用 | 01 だけでは音色は変わらない。MSB 127 → ドラム、126 → SFX キット (PC+119)、64 → SFX (マップ 125)、ほか → LSB を GS の CC0 相当に【記】 |
| 08 nn 02 | Bank Select LSB | 純正 + #34 修正【エ・実】 | 保留 +7 に溜めるだけ。03 で適用 | 8850 の XG 音色表にないバリエーションは 0 に戻る【記】 |
| 08 nn 03 | Program Number | 純正【エ】 | 音色の切り替え。そのパートの保留の MSB / LSB を使う (なければ今のバンク) | **01 02 03 の 3 バイトを 1 通 (08 nn 01 MSB LSB PC) で送るのが確実** |
| 08 nn 04 | Rcv Channel | 純正【エ】 | +0x3a0 | 16 以上 = OFF |
| 08 nn 05 | Mono/Poly | 純正【エ】 | +0x3a1 bit7 | |
| 08 nn 06 | Same Note Key On Assign | 純正【エ】 | +0x3a1 | |
| 08 nn 07 | Part Mode | 純正 + #33 修正【エ・実】 | NORMAL / DRUM / DRUMS1〜4。DRUM と DRUMS1 はどちらもセットアップ 0、DRUMS2 → 1 … | NORMAL を送り直すとパートが初期化される (エミュで多数の値が変化) |
| 08 nn 08 | Note Shift | 純正【エ】 | +0x3a2 | |
| 08 nn 09-0A | Detune MSB / LSB | 純正 + #34 修正【エ】 | +0x3a3 の上位 / 下位ニブルに直接 | 0067 では LSB だけ送っても正しい |
| 08 nn 0B | Volume | 純正【エ】 | +0x3a4 / +0x435 | |
| 08 nn 0C / 0D | Velocity Sense Depth / Offset | 純正【エ】 | +0x3a6 / +0x3a7 | |
| 08 nn 0E | Pan | 純正【エ】 | +0x3a5 | |
| 08 nn 0F / 10 | Note Limit Low / High | 純正【エ】 | +0x3a8 / +0x3a9 | |
| 08 nn 11 | Dry Level | ×【エ】 | | 実装しない方針【記】 |
| 08 nn 12 | Chorus Send | 純正【エ】 | +0x3aa | |
| 08 nn 13 | Reverb Send | 純正【エ】 | +0x3ab | |
| 08 nn 14 | Variation Send | ブリッジ【エ】 | Variation がディレイ系 → GS Delay Send 40 1x 2C (+0x412)。それ以外で SYSTEM 接続 → EFX のパート・スイッチ 40 4x 22 = (値 > 0) | EFX のときは量ではなくオン / オフだけ。INSERTION 接続では無視 (Variation Part で決まる) |
| 08 nn 15〜17 | Vibrato Rate / Depth / Delay | 純正【エ】 | +0x3ac / +0x3ad / +0x3b3 | |
| 08 nn 18 / 19 | LPF Cutoff / Resonance | 純正【エ】 | +0x3ae / +0x3af | |
| 08 nn 1A〜1C | EG Attack / Decay / Release | 純正【エ】 | +0x3b0〜0x3b2 | |
| 08 nn 1D〜28 | MW / Bend の 6 項目ずつ | 純正【エ】 | +0x3c4〜 / +0x3d0〜 | |
| 08 nn 30〜40 | Rcv スイッチ 17 種 | 純正【エ】 | +0x39e / +0x39f のビット、+0x3b4 (Bank) | **XG On 直後の Rcv NRPN は OFF** (下の 7 章) |
| 08 nn 41〜4C | Scale Tuning C〜B | 純正【エ】 | +0x3b6〜0x3c1 | |
| 08 nn 4D〜58 | CAT / PAT の 6 項目ずつ | 純正【エ】 | +0x3dc〜 / +0x3e8〜 | |
| 08 nn 59 / 60 | AC1 / AC2 Controller Number | 純正【エ】 | +0x3c2 / +0x3c3 | |
| 08 nn 5A〜5F、61〜66 | AC1 / AC2 の 6 項目ずつ | 純正【エ】 | +0x3f4〜 / +0x400〜 | |
| 08 nn 67 / 68 | Portamento Switch / Time | 純正【エ】 | +0x4 / +0x42b | |
| 08 nn 69〜6C | Pitch EG Initial Lv / Attack / Release Lv / Release Time | 追加【エ】 | extras 表に保存。音色に自前のピッチ EG がないときだけ、深さ 12 半音の EG を足す | 近似。音色が自前のピッチ EG を持つと効かない |
| 08 nn 6D / 6E | Velocity Limit Low / High | 追加【エ (音でも確認)】 | 範囲外のベロシティのノートを捨てる | エミュ: Low 100 で vel 100 は鳴り、101 で消えた |
| 08 nn 72 / 73 / 76 / 77 | パートの EQ (Bass / Treble の Gain / Freq) | ×【エ】 | | |
| 0A nn 20 | HPF Cutoff | ×【エ】 | | |
| 10 0j xx | A/D パート | ×【エ】 | | 8850 に A/D 入力なし |

## 6. ドラム・セットアップ (3n rr xx、n = 0〜3、rr = 鍵)

- セットアップ番号 n は 0〜3。8850 の表は 8 組あるが、XG で使うのは DRUMS1〜4。
- 確認はセットアップ 0・鍵 36 (rr = 24) で行った。

| 番地 | パラメーター | 効き方 | 写し先・変換 | 注意 |
|---|---|---|---|---|
| 3n rr 00 | Pitch Coarse | 純正【エ】 | セットアップ +0x180+鍵 | |
| 3n rr 01 | Pitch Fine | 追加【エ】 | extras 表 → 部分音の微調整 (+ (値 − 64) セント) | |
| 3n rr 02 | Level | 純正【エ】 | +0x100+鍵 | |
| 3n rr 03 | Alternate Group | 純正【エ】 | +0x200+鍵 | |
| 3n rr 04 | Pan | 純正【エ】 | +0x280+鍵 | |
| 3n rr 05 | Reverb Send | 純正【エ】 | +0x300+鍵 | |
| 3n rr 06 | Chorus Send | 純正【エ】 | +0x380+鍵 | |
| 3n rr 07 | Variation Send | ブリッジ【エ】 | GS ドラムの Delay Send 41 m9 rr (m = n & 1、ポート = n >> 1) | Variation のタイプに関係なく **System Delay への送り**になる (EFX には行かない) |
| 3n rr 08 | Key Assign | ×【エ】 | | |
| 3n rr 09 | Rcv Note Off | 純正【エ】 | +0x480+鍵 の bit0 | |
| 3n rr 0A | Rcv Note On | 効く【エ (音でも確認: 0 で鳴らない)】 | +0x480+鍵 の bit4 | 記録 (第 66 回) では未実装とされていたが、0067 のエミュでは効く。実機は未確認 |
| 3n rr 0B / 0C | LPF Cutoff / Resonance | 追加【エ】 | extras 表 → 部分音の TVF カットオフ / レゾナンス + (値 − 64) | |
| 3n rr 0D〜0F | EG Attack / Decay1 / Decay2 | 追加【エ】 | extras 表 → TVA の T1 / T2 / T3 に (値 − 64) の半分 | |
| 3n rr 20 / 21 / 24 / 25 | EQ Bass / Treble の Gain / Freq | ×【エ】 | | 純正では Pitch Coarse / Pan / Reverb Send を壊していた (#32)。0067 では無視 (修正済み) |
| 3n rr 50 / 60 / 61 | HPF Cutoff / Velocity Sense Pitch / LPF | ×【記 (#32 修正)】 | | 50 / 60 / 61 は掃引で × を確認【エ】 |
| 34〜3F rr xx | セットアップ 4 以上 | ×【記 (#32 修正)】 | 未使用 RAM のダミーに書く | 純正ではタスクのスタック等を壊していた |

## 7. XG モードを保つための決まり

### 7.1 Roland の SysEx で XG を抜ける条件【エ: モデル ID・デバイス ID・命令 ID を全部掃引】

**Build 0134 から (2026-10-22)**: 下の条件に当たっても、XG を抜けるのは明示的なリセット (モデル 42 の DT1 で 40 00 7F = GS リセット、00 00 7F = システム・モード) だけ。
ほかの DT1 / RQ1 (パートの音量・表示 45 など) は XG のまま GS の処理へ渡り、反映される (sc8850_xgkeep.py、エミュと実機で確かめた)。下は純正と 0133 までの動き。

XG モード中に、次の 4 つを全部満たす SysEx を受けると XG を抜ける。

- F0 41 で始まる。
- デバイス ID = 本体のデバイス ID (既定 0x10)。
- モデル ID = 0x42 (GS) か 0x45 (表示)。
- 命令 = 0x11 (RQ1) か 0x12 (DT1)。

抜けるときに起きること:

- 抜けた瞬間に **GS リセットが走る** (XG 旗 = 0、全パートの音量・マップ・エフェクトが GS の初期値に戻る)。
- 抜けるきっかけになったメッセージ自体は **反映されない**。
  - 例: パート 1 の音量 DT1 → 音量は 100 (初期値) のまま。
- チェックサムが誤っていても抜ける (チェックサムより前に判定する)。
- **RQ1 (データの問い合わせ) でも抜ける**。XG の曲の途中で本体の状態を RQ1 で読むと、XG が解けて GS リセットされる。

抜けないもの (エミュで確認):

- デバイス ID が本体と違うもの (0x11、0x7F を含む)。
- モデル ID が 42 / 45 以外のもの (MT-32 の 16 など)。
- 命令が 11 / 12 以外のもの。
- 中身のない F0 41 F7。

改造の独自の SysEx (USB の書き換え、LSP の読み出し、表示など) も Roland 形式なので、上の条件に当たれば XG が解ける (個別には未確認)。

**再確認 (2026-10-11、8850SEQ の問い合わせ)**: 「改造ファームはこの制限を消している」という記憶があったので、Build 0067 と純正のエミュで次の 8 通りを確かめ直した。
- 手順: XG System On → XG のパート 1 の音量を 50 → 下のメッセージ → 200 ms 後に XG の旗 (RAM 0x1052ca0) とパート 1 の音量 (+0x3a4) を読む。
- 送ったもの:
  - GS の DT1 4 種: パートの音量 40 11 19、エフェクト 40 01 30、ドラムの鍵 41 01 24、ユーザー音色 20 00 00。
  - 液晶の表示 45 10 00 00、改造のコマンド 30 0E 00 / 30 0F 00、GS の RQ1。
- 結果: **0067 も純正も、8 通りすべてで XG を抜けた** (旗 0)。音量は GS リセットの既定の 100 に戻り、DT1 で送った値は入らなかった。
- 改造で XG を保つのは、パネルの操作と、ブリッジが内部で作る DT1 だけ (どちらもパネル用の受信バッファーを通るもの、7.4)。外から届く Roland の SysEx の扱いは変えていない。
- 実機で外からの GS の SysEx で抜けることは、まだ直接は確かめていない。

### 7.2 ユニバーサル SysEx【エ】

| メッセージ | XG モード中の結果 |
|---|---|
| GM1 System On (F0 7E 7F 09 01 F7) | XG を抜ける (GM1 のリセット) |
| GM System Off (7E 7F 09 02) | XG を抜ける (リセット) |
| GM2 System On (7E 7F 09 03) | XG を抜ける (GM2 のリセット) |
| Master Volume (F0 7F 7F 04 01 ll mm F7) | XG のまま効く (XG の 00 00 04 と同じ所) |
| Master Fine Tuning (7F 7F 04 03) | XG のまま効く |
| Master Coarse Tuning (7F 7F 04 04) | XG のまま効く (Transpose と同じ所) |
| Master Balance (7F 7F 04 02) | XG のまま。目に見える変化なし |

- ユニバーサル SysEx の振り分けは、デバイス ID を見ていない【記: 逆アセンブル 0x21cc18 / 0x21cc7c】。

### 7.3 Yamaha の SysEx【エ】

- **モデル ID を見ていない**。F0 43 1n の後のバイトが 4C 以外 (MU 固有の 49、27 など) でも、続く番地を XG (4C) の番地として処理する。
  - 例: F0 43 10 49 08 00 0B 20 F7 でパート 1 の音量が 0x20 になった。
  - **MU 固有 (49) のメッセージや他のヤマハ機のメッセージは送らない**こと。
- XG のバルク・ダンプ (F0 43 0n 4C …、デバイス 0x00〜0x0F) は無視される。
  - 複数バイトを一度に送りたいときは、パラメーター・チェンジ (1n) に複数のデータ・バイトを並べる。
  - #31 の修正で、0067 では途中に未実装の番地を挟んでも後ろが正しく効く【エ】。

### 7.4 パネル操作【記・実】

- 純正では、パネル操作で XG を抜ける。経路は 2 つ。
  - キー処理の中のモード再設定。
  - 値の変更がパネル自身から Roland DT1 として流れること。
- 改造の xgkeep (Build 0005〜) は 2 つとも止める。
  - 全 21 ボタンとつまみの操作で XG のまま (エミュ)。
  - INC / つまみ / MUTE / SOLO / INST MAP の変更はそのまま反映する。
  - 実機でも XG 維持を確認済み (実機検証キュー)。
- 外から来る GS SysEx は、Build 0133 までは従来どおり XG を抜けた。0134 から抜けるのは GS リセットとシステム・モードだけ (7.1)。

### 7.5 そのほか【エ】

- XG System On を 2 回目に送ると XG のまま初期化される (パートの音量も戻る)。

## 8. チャンネル・メッセージ (XG モード中)【エ】

| メッセージ | 結果 |
|---|---|
| CC 91 / 93 (Reverb / Chorus Send) | 効く (+0x3ab / +0x3aa) |
| CC 71 / 74 / 75 (Resonance / Cutoff / Decay) | 効く (+0x3af / +0x3ae / +0x3b1)。ほかの音色 CC も GS と同じ扱いとみられる |
| CC 72 / 73 (Release / Attack)、76 / 77 / 78 (Vibrato Rate / Depth / Delay) | 効く (+0x3b2 / +0x3b0、+0x3ac / +0x3ad / +0x3b3)。SysEx 08 nn 1C / 1A / 15 / 16 / 17 と同じ所で、音の効き方も同じ (第 98 回、音でも確認) |
| RPN 00 01 (Fine Tune) | 効く (±100 セント、LSB まで効く)。GM1 / GM2 / GS でも同じ |
| **CC 94 (XG: Variation Send)** | **× 何も変わらない** (純正〜Build 0105)。GS モードでは Delay Send (+0x412) になるが、XG モードでは無視。**Build 0106 から SysEx 08 nn 14 と同じ Variation Send として効く** (第 107 回、橋渡し) |
| CC 0 / 32 + PC | 効く。MSB 127 → ドラム、126 → SFX キット、64 → SFX、LSB → バリエーション。PC の時点で決まる |
| RPN 00 00 / 00 02 / 00 05 | 効く (Bend Range、Coarse Tune、Modulation Depth Range) |
| **NRPN** | **Build 0135 から XG On のあとも Rcv NRPN は ON** (MU と同じ。XG 中だけのドラムの NRPN 14〜17 / 19 も XG の SysEx に訳して効く)。以下は純正〜0134: **XG System On の直後は全パートの Rcv NRPN が OFF**。08 nn 37 01 で ON にすると、GS と共通の NRPN が効く (01 08 / 01 20 などのパートの NRPN、ドラムの 18 / 1A / 1C / 1D / 1E / 1F) |
| ドラムの NRPN 1F rr (XG: Variation Send) | Rcv NRPN ON のとき、GS の意味の Delay Send になる (タイプに関係なく) |
| ドラムの NRPN 14〜17 / 19 rr (XG だけのもの: Cutoff / Resonance / Attack / Decay / Pitch Fine) | × (Rcv NRPN ON でも変わらない)。SysEx 3n rr 0B〜0F / 01 で送る |

## 9. 不具合と修正の状況 (Build 0067 に全部入り)

| 番号 | 中身 | 純正の害 | 修正 | 0067 での確認 |
|---|---|---|---|---|
| #10 | XG の MSB 126 で PC 8 以上 | エラー表示 | Build 0008 | 実機確認済み【記・実】 |
| #31 | 未実装の番地を飛ばす処理が GS の変数で動く | バルクの後半が全部消える。約 32 KB の未実装バイトで本体が固まる (WRAP) | Build 0025 (ブリッジが置き換え) | エミュで パート・バルク / エフェクト・バルク が正しく効く【エ】。実機確認 (Build 0026)【実】 |
| #32 | ドラム・セットアップの範囲検査が働かない | 3n rr 20 / 24 / 25 / 50 / 60 が別の項目を壊す。38〜3F がスタックを壊す | Build 0025 | 30 24 20 で Pitch Coarse が変わらない【エ】。実機確認【実】 |
| #33 | Part Mode とセットアップ番号の 1 ずれ | DRUMS1 が Drum Setup 2 に従う | Build 0025 | 実機確認【実】 |
| #34 | Bank MSB / LSB / Detune MSB の共通バッファー | 別のパートの 03 に前のパートの MSB / LSB が乗る。Detune LSB だけで -100 セント | Build 0028 (パートごとの保留) | パート 1 に MSB 127 → パート 2 に PC 0 でもパート 2 はドラムにならない、Detune LSB だけで 0x8c【エ】。実機確認 (Build 0029)【実】 |
| #36 | ドラムのバルク連鎖が 0D を飛ばす | 純正は害なし | Build 0028 の stub は正しい順 | 【記】 |

### シーケンサーが気をつける送り方

- **XG On → 待つ**: 中で GS リセットが走る。受信の再開はエミュで約 48 ms (Build 0067)。55 ms 待つ (GS リセットの 45 ms では足りない。実機は未測定)。
- **XG の曲では Roland の SysEx (GS の DT1 / RQ1 / GS リセット) を一切送らない** (7.1)。
  - 送ると XG が解けて GS リセットされ、そのメッセージも捨てられる。
  - 本体の状態を読む RQ1 も同じ。
  - GM / GM2 System On も送らない。
- **音色選択**は次のどちらかで。
  - SysEx: 08 nn 01 MSB LSB PC を 1 通で。
  - チャンネル・メッセージ: CC0 / CC32 / PC。
  - 0067 では #34 修正で別送りも正しく働く。ただし 01 / 02 だけでは音色は変わらず、03 (PC) で決まる。
  - CC で選んだバンクと SysEx の保留は別々に持つ (MU では同じパラメーター)。混ぜない方が無難【記】。
- **2 バイトの項目は 1 通で**: Variation Type、Variation P1〜P10、Insertion Type、Insertion の 30〜43、Detune。
  ブリッジの MSB の溜め場所は 1 つを共用している。
- **Insertion 1 は Part Number (03 00 0C) を必ず送る**。XG On 後は 7F で、どのパートにも掛からない。
- **EFX は 1 系統**: Variation (ディレイ系以外) と Insertion 1 を同時に使うと、後から設定した方だけが残る。
  - 両方使いたいときは、Variation をディレイ系 (System Delay に行く) にする。
- **Variation Send は SYSTEM 接続で EFX のときはオン / オフだけ**。送りの量は効かない (**Build 0106 から送りの量も効く**)。
  - ディレイ系なら Delay Send の量として効く。
- **CC 94 は効かない**。Variation の送りはパートの SysEx (08 nn 14) で (**Build 0106 から CC94 も効く**)。
- **NRPN を使うなら先に 08 nn 37 01** (XG On で OFF になる。**Build 0135 からは XG On でも切らない**)。
  - XG 固有のドラム NRPN (14〜17、19) は効かないので SysEx で (**Build 0135 から効く**)。
- **Reverb Type に NO EFFECT は効かない** (無視される)。止めるなら Reverb Return 0。
- **送っても無駄なもの**:
  - Reverb / Chorus の P (上の表以外)、Reverb / Chorus Pan
  - EQ Type、EQ バンド 2〜4、Q / Shape
  - Insertion 2〜4
  - 各種 Control Depth、Variation Pan、Dry Level
  - パートの EQ、HPF、A/D
  - ドラムの EQ / HPF / Key Assign
  - Master Attenuator、Drum Setup Reset
  - All Parameter Reset (部分的)
- **他のヤマハ機の SysEx を混ぜない** (モデル ID を見ないので XG 番地として誤って効く)。

## 10. 未確認・宿題

- ~~ブリッジの値の変換 (尺度) は近似。どの程度 MU に近いかは実機の耳で未評価。~~ → 済: Build 0112〜0124 で MU1000 と同時に録って合わせた (解析記録 第 111〜112 回)。
- XG extras (Pitch EG、Velocity Limit、ドラムの Fine / Cutoff / Reso / EG) の実機の聴き比べの記録は見つからなかった。
  #34 の修正だけ実機で確認済み。→ ドラムの Cutoff / Reso / EG は MU1000 と 2 台で詰めた (0136〜0144)、表のずれ #45 を直して実機で確認 (0155)。Pitch EG・Velocity Limit の実機の記録は今も無い。
- ドラムの Rcv Note On (0A) は 0067 のエミュで効く。記録 (第 66 回) と食い違うので、純正 ROM での再確認と実機確認が要る。
- All Parameter Reset が実際に何を戻すか。
- 改造の独自 SysEx (USB 書き換え・LSP 読み出し・ビットマップ表示) を XG モード中に受けたとき XG が解けるか。
