# 速い CPU で EFX を切り替えると出る雑音 (第 117 回、2026-12-15)

結果は ../../README.md の「速い CPU で EFX を切り替えると出る雑音」。ここは道具と入力と記録。重い出力は work/ (git の外)。

| ファイル | 中身 |
|---|---|
| s.mid | 東方 MIDI のセッションから届いた再現用 (遠野幻想物語の頭 5 秒、88Pro マップに固定) |
| nonote10.mid | s.mid から音符を抜き、10 秒目に CC101=127 (ch16) を足して長さを保ったもの |
| sweep.py | 切り替えの時刻を k 標本ずらして鳴らす (--traffic で CC の連打) |
| lsp_state.py | xptrace の lspstate の書き出しを見る |
| writes.py | XPTRACE_WRITEPC の書き込みの記録を標本の位置ごとに数える |
| sweep0.txt / sweep1.txt / sweep64.txt / sweepfix.txt | ずらしの結果 (N=1 / N=1 + 連打 / N=64 / N=64 直した版) |
| hw1.wav / hwnn.wav | 実機の録音 (s.mid / 音符なし 10 秒) |

汎用の道具: tools/common/xptrace_probe.py (決まった標本に命令を差し込む)、tools/hwtest/sc8850_hwrec.py (実機で鳴らして録る)。

手順の例 (作業の置き場から):

    D=local/analysis/latency_tuning/cpuscale/efx_noise
    XPTRACE_CPUSCALE=64 local/venv/bin/python tools/common/xptrace_probe.py $D/s.mid $D/work/z --at 56700:56701:1 --cmd "lspclear eram"
    XPTRACE_CPUSCALE=64 local/venv/bin/python tools/common/xptrace_probe.py $D/s.mid $D/work/ls --at 52500:52501:1 --cmd "lspstate $D/work/ls.bin"
    local/venv/bin/python $D/lsp_state.py $D/work/ls.bin
    XPTRACE_CPUSCALE=64 XPTRACE_WRITEPC="5c0000 5c0010" local/venv/bin/python tools/common/xptrace_probe.py $D/s.mid $D/work/lw64
    local/venv/bin/python $D/writes.py $D/work/lw64.err 45000 60000
    local/venv/bin/python tools/hwtest/sc8850_hwrec.py $D/s.mid $D/work/hw.wav 7.5
