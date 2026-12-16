#!/bin/zsh
# 実機 (Build 0092) で、ふつうの和音 (ピアノ、塊の間 2 s、ボイスは空いている) の遅れ。結果は results.txt に足す
cd "${0:A:h}/../../../.."     # プロジェクトのルート
D=local/analysis/latency_tuning/hw_b92
ns=(${@:-1 2 4 8 16 32 60}); [ $# -eq 0 ] && ns=(1 2 4 8 16 32 60)
for n in $ns; do
  name=chord_${n}
  local/venv/bin/python tools/hwtest/sc8850_hwburst.py make $D/$name.mid $n 12 free 0 2.0 > /dev/null
  ffmpeg -hide_banner -loglevel error -f avfoundation -i ":SC-8850 Capture" -t 29 -ar 32000 -ac 2 -c:a pcm_s24le -y $D/$name.wav &
  FF=$!; sleep 1
  local/bin/smfplay "SC-8850 Part" $D/$name.mid > /dev/null 2>&1
  wait $FF
  echo "$name $(local/venv/bin/python tools/hwtest/sc8850_hwburst.py score $D/$name.wav $D/$name.mid.json 2>&1 | tail -1)" | tee -a $D/results.txt
done
