# 音色のサンプリングと SoundFont

音源の音色を 1 音ずつ I2S のまま録り、SoundFont 2.04 (24 bit) にする。音源内部のマルチサンプルの区切り
(鍵盤のゾーン・ベロシティの層) を実際に鳴らして見つけ、区切りごとに 1 音だけを本番の長さで録る。

作った SoundFont と録った音は音源メーカーの波形そのものなので、個人で使う範囲にとどめる。出力は `local/` 以下
(git 管理外) に置く。

## 流れ

```bash
# 解析用の Python (numpy / scipy) と検証用の FluidSynth
python3 -m venv local/venv && local/venv/bin/pip install numpy scipy
brew install fluid-synth

# 1. 収録計画 (音源定義ファイルから)
tools/sampling/sampler_plan.py local/instruments/SC-8850.domino.xml --auto --capital -o local/samples/gm128.json
tools/sampling/sampler_plan.py local/instruments/SC-8850.domino.xml --auto --no-tones --drums all -o local/samples/drums.json

# 2. 収録 (アプリを終了してから。途中で止めても同じコマンドで続きから)
host/.build/release/I2SCapture --sample-tones local/samples/gm128.json local/samples/auto

# 3. SoundFont
local/venv/bin/python tools/sf2/make_sf2.py local/samples/auto -o local/SC-8850.sf2 --rate 48000 \
    --only '8850Map/000-*' --only '8850Map/drum-*'

# 4. 検証: 全鍵を録った音色 (計画を --auto なしで作る) と、FluidSynth で鳴らした SoundFont を 1 音ずつ比べる
local/venv/bin/python tools/sf2/sf2_check.py local/SC-8850.sf2 local/samples/8850Map/000-004-001 --hold 2.5
```

長時間の無人運転は `tools/sampling/run_sampling.sh` (計画を順に実行、落ちたり 10 分止まったりしたら再開) と
`tools/sampling/finish_sampling.sh` (終了後に素材を別の場所へ同期し SoundFont を作る) を `nohup caffeinate -i` で動かす。
出力先の空きが 10 GB を切ると収録は止まる。

## ROM とエミュレーターから計画を立てる (SC-8850)

音源の ROM と 88emu のエミュレーター (88EmuCli) があれば、鍵盤やベロシティを実機で探らずに、録る音を先に決められる。
実機では決まった音だけを録る (`planned` モード)。ROM やエミュレーターの音は使わず、SoundFont の素材は実機の I2S 録音。

```bash
R=".../roms"; CLI="local/emu88player/88EmuCli"
# 音色データ ROM (2 MiB) から: 音色 → パーシャル → マルチサンプルのゾーン、ベロシティ範囲、ドラムキット
local/venv/bin/python tools/rom/sc8850_rom.py "$R/R01561945.bin" --map local/instruments/SC-8850.domino.xml \
    -o local/rom/8850map.json --kits local/rom/kits.json
# エミュレーターで: 音色ごとのベロシティによる音色変化 (全音色 1.5 分)、キット間で同じ音のキー (10 分)
local/venv/bin/python tools/sampling/emu_velocity_survey.py --cli $CLI --roms "$R" --tones local/rom/8850map.json -o local/sampling_plans/velocity_8850.json
local/venv/bin/python tools/sampling/emu_drum_dedup.py --cli $CLI --roms "$R" --definition local/instruments/SC-8850.domino.xml \
    -o local/sampling_plans/drum_groups_8850.json
# (ドラムの異なる音もベロシティ調査: drum_groups から channel 9 / key の一覧を作って emu_velocity_survey に渡す)
# 計画
local/venv/bin/python tools/sampling/make_plan.py --rom-tones local/rom/8850map.json --tone-survey local/sampling_plans/velocity_8850.json \
    --drum-groups local/sampling_plans/drum_groups_8850.json --drum-survey local/sampling_plans/velocity_drums_8850.json -o local/samples/plan_8850.json
# 実機で録る (または tools/sampling/emu_sample.py でエミュレーターに録らせて、仕組みを検証する)
host/.build/release/I2SCapture --sample-tones local/samples/plan_8850.json local/samples/planned
```

- **ROM** (`sc8850_rom.py`): 音色レコードは 256 バイトでパーシャル 2 つ (4 パーシャルの音色は 2 レコード)、
  パーシャルはマルチサンプル番号とベロシティ範囲 (a–b でフェードイン、c–d でフェードアウトの台形) を持つ。
  マルチサンプルは 1347 個 (ゾーンの上端の鍵とサンプル番号)、ドラムキットは 88 個 (キーごとの楽器・レベル・音程・パン・
  排他グループ・センド)。8850 Map の 1262 音色は名前の並びで ROM の音色に対応づける。実測 (Piano 1、Strings) と一致した
- **エミュレーター**: 実時間の約 14 倍で、同じ入力には毎回同じ出力。発音直後の音色は実機とほぼ同じだが、エンベロープが
  実機より速い (Piano 1 秒で -1 dB、シンバル 2 秒で -14 dB) ので、SoundFont の素材には使わない
- **計画** (`make_plan.py`): ゾーンは ROM から (幅 6 半音超は分割、21〜108 鍵)。ベロシティの層は ROM のパーシャルの
  切り替わりで分け、その中の音色変化は静的なローパスで 2 dB 以内に再現できればベロシティ→カットオフのモジュレーター
  (量・曲線・Q を当てはめる) で表し、できなければ 3 dB 変わるごとに層を増やす。ドラムはエミュレーターでビット単位に
  同じ音のキーを別キットの参照にする。8850 Map: 旋律 約 6.4 万ノート (307 層がフィルター)、ドラム 2629 ノート
- **planned モード**: 計画の層 × ゾーン (ドラムはキーごとの層) だけを録り、auto モードと同じ形の `tone.json` を書く

### 実機での本番 (planned)

計画は段階ごとに分けて録る (`make_plan.py` の出力を分割したもの)。

| 計画 | 内容 | ノート | 実機の目安 |
|---|---|---|---|
| `plan_validate.json` | Piano 1 / Strings / Flute / Saw Wave / STANDARD 1 | 218 | 15 分 |
| `plan_gm128.json` | 8850 Map のキャピタル 128 音色 | 6492 | 5.6 時間 |
| `plan_drums.json` | 8850 Map の 38 キット (他キットと同じ音のキーは参照) | 2629 | 1.3 時間 |
| `plan_rest.json` | 8850 Map の残り 1134 音色 | 57240 | 50 時間 |

```bash
# 実機とエミュレーターは同じ状態から始める: GS リセットに加え、GS リセットで戻らない 0C 10 00 (本体側マスター・チューン)
# と全パートの 40 4x 19 / 30-37 を既定値に送る (Swift の calibrate と tools/firmware/emu_probe.py normalize_state が同じもの)。
# エミュレーター側の検証素材 (同じ計画): local/samples/emu_validate (tools/sampling/emu_sample.py で作成済み)
# 最初に検証: 起動時の行が "idle DC 0/0" (エフェクトのレベル 0 で DC が消えた) か、
# 保持の打ち切り ("held 2.3s" など) が働くか、Piano 1 を全鍵の実録と比べて音量・スペクトルが揃うか
host/.build/release/I2SCapture --sample-tones local/samples/plan_validate.json local/samples/planned
local/venv/bin/python tools/sf2/make_sf2.py local/samples/planned -o local/validate.sf2 --rate 48000 --gain-db -3.5
local/venv/bin/python tools/sf2/sf2_check.py local/validate.sf2 local/samples/8850Map/000-004-001 --hold 2.5
# 実機とエミュレーターの差 (同じ状態から): 保持中の音量、リリースの速さ、発音直後のスペクトル
local/venv/bin/python tools/sampling/compare_emu_hw.py local/samples/planned local/samples/emu_validate

# 本番: 監視付きで順に。録り終えた音色は SSD へ移す (ローカルには tone.json だけ残る)
nohup caffeinate -i tools/sampling/run_sampling.sh local/samples/planned local/samples/plan_gm128.json \
    local/samples/plan_drums.json local/samples/plan_rest.json > /dev/null 2>&1 &
nohup tools/sampling/archive_takes.sh local/samples/planned "/Volumes/SSD_E/03_制作・作業場/SC8850_SF2/samples/planned" > /dev/null 2>&1 &
```

- **保持の打ち切り**: 旋律の本番は計画の保持時間 (4 秒) を上限に、200 ms の音量を 100 ms ごとに見て、1 秒間 ±1.5 dB に
  落ち着いた、3 秒以降に一定の傾きで減衰している、ピークから 60 dB 下がった、のどれかでノートオフする (1.2 秒未満は
  打ち切らない)。使った保持時間は WAV と同名の `.json` と `tone.json` に残し、`make_sf2.py` はそれでノートオフの位置を知る。
  エミュレーターの 6492 ノートで試算すると平均 2.25 秒 (固定 4 秒の 56%)
- **SoundFont の大きさ**: 1 ファイルのジェネレーターは 65535 個まで (SF2 の索引が 16 ビット)。GM 128 音色で超えるので
  `--only` でプログラムの範囲に分けて作る。分けたファイルは `--gain-db` を揃え、音源の出力レベルの関係を保つ

## 収録 (`--sample-tones`)

- MIDI 1 のパート 1 (ドラムはパート 10)。起動時に GS リセット、音色ごとにコントローラーのリセット・バンクと音色・
  CC7 / 11 = 127、パン中央、リバーブ / コーラス / ディレイのセンド 0 (エフェクトの無い音)
- 1 音 1 WAV、USB で届いたまま (DC カットなし)。ノートオフ後は無音 (DC を除いて -96 dBFS) になるまで待つ
- `full` モード: 計画の全鍵 × 全ベロシティ。`auto` モード (`--auto`):
  1. **ベロシティ**: 鍵 60 で 16 刻みの短音 (0.35 秒、All Sound Off で切る)。同じ音を 2 回鳴らして揺れを測り、
     波形が決定的な音色は波形の差 (null)、揺れる音色 (ノイズ・自由に回る LFO) は 1/3 オクターブの帯域形状で比べる。
     サンプルが切り替わる所は二分探索で 1 刻みまで絞る。切り替えの無いなだらかな変化 (ベロシティで動くフィルター) も、
     層の一番上の音から形状が 1.5 dB 離れるごとに層を分ける
  2. **鍵盤**: サンプルが切り替わる層ごとに 21〜108 鍵の短音を鳴らし、`tools/sampling/tone_zones.py` が隣の鍵を半音
     リサンプルして比べる (倍音軸のスペクトルと null)。区切りの所だけが大きく跳ぶ。幅が 6 半音を超えるゾーンは分けて録る
     (ゾーンの中でも音源はキーに合わせてフィルターや減衰を変える)
  3. **本番**: ゾーンの代表鍵 × 層だけを 4 秒保持で録る。終わったら鍵盤スキャンの短音は消す (`zones.json` に解析を残す)
  4. `tone.json` を書いて完了 (これがある音色は次回飛ばす)
- **ドラム**: キーごとにベロシティの層だけを調べる。最初の v127 の短音を録音済みの全キーと比べ、左右とも音量差 0.05 dB 以内・
  null -30 dB 以下なら同じ楽器として録音を参照し (`sameAs`)、残りを録らない。キットは大半の楽器を共有しているので、
  2 つ目以降のキットは数分で終わる。パン・音量・音程を変えた楽器は別に録る
- 1 音色の失敗では止まらない (記録して次へ。3 音色続けて失敗すると止まる)

## SoundFont (`make_sf2.py`)

- 音の頭 (ピークの 0.1%) から。DC を除く
- **ループ**: 保持中の音が落ち着いた所 (200 ms 平滑で最終レベルの ±1.5 dB) から、ループ終点直前の波形と最もよく
  つながる始点を相互相関で探す (左右共通)。合いが 0.995 未満ならつなぎ目をクロスフェード (ノイズは等パワー)。
  保持中に減衰する音色はループ区間の音量を平らにし、測った減衰率をエンベロープの Hold / Decay で続ける。
  保持中に 60 dB 以上減衰した音はループしない
- **リリース**: ノートオフ後の減衰率 (dB/秒) から
- **音量**: 録ったベロシティの音量が入っているので、SoundFont のベロシティ曲線で下がる分を上げてから、バンク全体に
  1 つのゲイン (最大が -0.5 dBFS)。音色間の音量の比は音源のまま。`initialAttenuation` は使わない (シンセで解釈が違う)
- **ベロシティ曲線**: 既定のベロシティ→音量のモジュレーターを、層の中で音量だけが変わる所から求めた量に置き換える
  (旋律は音色ごと、ドラムは楽器ごと)。既定のベロシティ→フィルターは量 0 で打ち消す (明るさは録った音に入っている)
- ステレオは左右リンクの 2 サンプル、左右が同じならモノラル 1 サンプル。ドラムは bank 128、ハイハットなどは排他グループ。
  キット間で同じ楽器は 1 つのサンプルを共有する
- `--rate 48000`: 48 kHz にして格納する (15.9 kHz まで平坦なフィルター、ループ本体は 1 周期として FFT でリサンプル)。
  32 kHz のままだと 44.1 / 48 kHz で鳴らすシンセの補間で 12〜16 kHz が 3〜5 dB 落ちる (シンバル・ハイハットで目立つ)。
  48 kHz 格納なら 48 kHz 再生で -0.3 dB、44.1 kHz で -1.5 dB。大きさは 1.5 倍
- `--only` で音色 ID (glob) を選ぶ。4 GB (RIFF の上限) を超えるときは分けて作る

## SC-8850 で分かったこと

- 無音でも I2S の出力に約 -1082 / 2^23 の DC と ±1 LSB の揺れが残る。エフェクト (リバーブ・コーラス・ディレイ) の
  帰還ループが丸めで一定値に張り付いた状態 (リミットサイクル) で、3 つのエフェクトのレベル (`40 01 33` / `3A` / `58`) を
  すべて 0 にすると消えてデジタルの無音になる。GS リセット・All Sound Off・エフェクトのタイプ変更では消えない
  (88EmuCli のエミュレーションで確認。実機では未確認)。収録は開始時にこの 3 つを 0 にする
- ステレオの音色は左右のパーシャルの発音開始がノートごとに ±3 サンプル揺れる (ボイスの割り当て)。取り込みの問題ではない。
  比べるときは左右それぞれで時間を合わせる
- Piano 1: ゾーンの区切り 35 / 41 / 48 / 53 / 59 / 65 / 68 / 72 / 77 / 86 / 91、v80 でサンプルが切り替わる。
  ベロシティ曲線は SoundFont 既定 (960 cB) より緩い 750 cB。SoundFont を全鍵 × 4 ベロシティの実録と比べて
  音量 ±0.8 dB、スペクトル差 約 1 dB
- STANDARD 2 は 122 キー中 76 キーが STANDARD 1 と同じ音
- 目安: 旋律の音色 1 つ 2〜12 分 (層の数による)、ドラムキット 1 つ 17 分 (重複の多いキットは数分)
