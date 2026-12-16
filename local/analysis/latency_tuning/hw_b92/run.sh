#!/bin/zsh
# 実機 (Build 0092) で塊の遅れを測る格子。引数: 場面... (既定 steal free steal+off)。結果は results.txt に 1 行ずつ足す
cd "${0:A:h}/../../../.."     # プロジェクトのルート
D=local/analysis/latency_tuning/hw_b92
modes=(${@:-steal free steal+off})
for m in $modes; do for n in 1 2 4 8 16 24 32 40 48 60; do
  name=${m}_${n}
  local/venv/bin/python tools/hwtest/sc8850_hwburst.py make $D/$name.mid $n 12 $m > /dev/null
  ffmpeg -hide_banner -loglevel error -f avfoundation -i ":SC-8850 Capture" -t 18 -ar 32000 -ac 2 -c:a pcm_s24le -y $D/$name.wav &
  FF=$!; sleep 1
  local/bin/smfplay "SC-8850 Part" $D/$name.mid > /dev/null 2>&1
  wait $FF
  echo "$name $(local/venv/bin/python tools/hwtest/sc8850_hwburst.py score $D/$name.wav $D/$name.mid.json 2>&1 | tail -1)" | tee -a $D/results.txt
done; done
