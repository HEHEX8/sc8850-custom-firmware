# Build 0103 (= Build 0102 + 内蔵 RAM の配分替え: SERV の copy68 を出し、PRON の部分音コピー 0x206da0 を入れる) — 実機未試験

2026-10-21 作成。作り方: `local/venv/bin/python tools/custom/sc8850_build_custom.py local/builds/build103 --build 103 --splash local/firmware/splash/splash_user2.png --splash-ms 2000 --lsp`
(元に戻した像は環境変数 SR_NO_DA0=1 を付けて作る)。ユーザーの指示 (2026-10-21): 「内蔵 RAM の取り合いの続き を進めるだけ進めて」

## 変更
- tools/custom/sc8850_servram.py の DA0: SERV の枠のループの 68 B のコピー (copy68_loop、148 B) を内蔵 RAM に写さず、フラッシュの fastcopy.COPY68 (0x2b4000) のまま
  (sc8850_mods.py は DA0 のとき fastcopy の 0x21f650 の書き込みを残す)
- PRON の部分音コピー 0x206da0-0x206ec4 (定数の置き場まで 292 B) を内蔵 RAM (0xfffff680) に写す。呼ぶのは 0x20716c の定数 0x20722c だけなので、
  そこを写しの番地にし (late_patches が内蔵 RAM の 0x20716c の写しの置き場にも入れる)、フラッシュの頭も写しへ跳ぶ形に。
  写しの中の定数 0x206ea0 (xgextra の部分コピー 0x2d90b8) も、最後の像の値で上書きする
- 内蔵 RAM の像 1060 → 1204 B (0xfffff374-0xfffff828)。tools/custom/sc8850_stackfit.py: ASGN / PRON の上端を 16 B 上へ (0x9b4 / 0xad4)、
  SERV 304 → 288 B。CODE_END_MAX 0xfffff830

## エミュ (ms、0102 → 0103)
| | 0102 | 0103 |
|---|---|---|
| 和音 8 / 32 音 | 13.59 / 49.09 | 13.41 / 48.44 (−1.3 %) |
| 奪い取り 32 / 60 音 | 49.22 / 70.59 | 48.78 / 70.14 (−0.9 / −0.6 %) |
| 空き 32 / 60 音 | 58.78 / 80.20 | 58.12 / 79.58 (−1.1 / −0.8 %) |
| デモ 中央値 / 90 % / 99 % | 4.3 / 11.4 / 24.5 | 4.4 / 11.4 / 24.7 |
| Bad Apple 中央値 / 90 % / 99 % | 3.7 / 8.2 / 22.3 | 3.7 / 8.0 / 21.9 |
| SERV の巡回の間隔の中央値 (デモ / Bad Apple、sc8850_latency.py) | 35.6 / 21.7 | 37.5 / 22.2 (**+5 / +2 %**) |

- 合成の試験では少し速く、曲では変わらない。SERV の巡回は少し遅い (エンベロープ・LFO の更新の間隔)。一長一短
- 奪い取りの試験のキー・オン 992 回は 0102 と一致。空きの塊とデモの並びは割り当てるボイスがずれるが、時刻だけが変わった版どうし
  (0099 / 0100、0097 / 0098) でも同じ形のずれが出る
- スタックの最大 (60 s): Bad Apple ASGN 312 / 392 B、PRON 216 / 284 B、SERV 224 / 284 B。デモ 276 / 212 / 224 B
  (local/analysis/latency_tuning/stackdepth3.py に TOPS=fffff9b4,fffffad4 ASGN_LO=fffff82c)

## 実機で確かめること
0102 までの確認のあと、run_chord.sh で和音の遅れを 0102 と比べる。混んだ曲の音の動きが 0102 と聴き分けられれば SR_NO_DA0=1 の像に戻す
