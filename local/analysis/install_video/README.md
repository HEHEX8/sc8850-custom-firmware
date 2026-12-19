# 導入の動画 (純正の本体から G0007 へ、YouTube 用、2026-12-16)

純正の SC-8850 に G0007 を入れる手順を、エミュの液晶と、本物の配布の道具の画面で見せる動画 (1920x1080、30 fps、約 2 分 40 秒)。
説明は字幕だけ、BGM は自作の曲を改造版のエミュで鳴らしたもの。待ちの長い所 (DIN の書き込み、吸い出し) は早送り。

## 作り方 (重い出力は work/、git の外)
```
local/venv/bin/python local/dist/g0007/sc8850_g0007.py local/firmware/stock_updater_sfx/SC8850_MIDI.exe local/analysis/install_video/work/updater
local/venv/bin/python local/analysis/install_video/emu_capture.py work/updater work/emu                  # 書き込み・起動の液晶 (約 1 分)
local/venv/bin/python local/analysis/install_video/emu_capture.py work/updater work/emu --ver-new work/roms_g0007   # G0007 の版の画面
/usr/bin/python3 local/analysis/install_video/rec.py work/term.jsonl 96 40 'y,0113,0029,ZN12345,0,,,y,y,' -- \
    local/venv/bin/python local/analysis/install_video/demo_tool.py work/demo/SC8850_G0007/sc8850_g0007.py 40
/usr/bin/python3 local/analysis/install_video/bgm.py work/bgm.mid
SC8850_ROMS=$PWD/local/analysis/install_video/work/roms_g0007 local/venv/bin/python tools/common/smf_to_xptrace.py work/bgm.mid work/bgm.wav --tail 4
/usr/bin/python3 local/analysis/install_video/render.py local/analysis/install_video/work work/sc8850_g0007_install.mp4
```
(work/ は local/analysis/install_video/work。roms_g0007 は local/rom/stock の写しのプログラム ROM を emu/flash.bin にしたもの。
manual/ は取扱説明書 p.12・p.16 を pdftoppm -r 300 で絵にしたもの)

| 道具 | すること |
|---|---|
| emu_capture.py | エミュで [F2][EDIT][EXIT][MUTE] で電源を入れ、改造版のアップデーター (SMF) を MIDI IN 2 に流して液晶を 1 秒ごとに撮る。書いた中身は G0007 の像と一致 (dd78b2c7…)。電源を入れ直して起動の 10 秒を 50 ms ごと、版の画面 ([F3]+PART◀+[DEC]) |
| demo_tool.py | 配布の道具 (Python 版) をそのまま動かし、本体を調べる処理・MIDI・Roland からの取得・吸い出しの中身・データ ROM の送り先だけ差し替える。時計は仮想 (残り時間の見積もりは本物のまま、40 倍で進む) |
| rec.py | 疑似端末で動かし、出力を時刻つきで記録する。問いには 1 字ずつ打って答える |
| bgm.py | BGM の SMF (自作、GS、テンポ 92、Fmaj7-Em7-Dm7-Cmaj7 の 16 小節) |
| render.py | 端末の再現 (色・折り返し・上書き)、液晶、字幕、説明の札、取扱説明書の図の引用を組み、ffmpeg で H.264 + AAC に |

## 中身
- 札: 題、用意するもの (初回だけ SC-8850 以外の DIN の MIDI の送り口)、道具の入手、つなぎ方 (取扱説明書 p.16 の図を引用。図は IN 1 につないでいるので、MIDI IN 2 の補足を赤い輪と文で添える)、USB への切り替え (p.12 の図を引用。音は USB からは出ないので、OUTPUT をスピーカーかオーディオ・インターフェースにつなぐことを添える)、終わり (倉庫の URL、引用元、BGM)
- 図の引用は枠で囲んで出典を添え、図は手を加えずに縮めただけ (補足の輪は図の上に重ねる)
- 液晶は純正の普段の画面 → 純正の版の画面 (0113 / 0029) → Program Updater → Update complete! → 起動のロゴ → 改造版の画面 → G0007 の版の画面 (113A / 0007)
- データ ROM の書き換えは USB で、エミュには USB の書き込みがないので液晶は普段の画面のまま
