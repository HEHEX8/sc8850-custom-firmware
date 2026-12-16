#!/bin/zsh
# 録音用の速い CPU + 影のボイス (XPTRACE_GHOSTDAMP) で、重い曲の発音の遅れを測る (第 117 回)
cd ~/Claude/SC8850_Analysis
O=local/analysis/latency_tuning/cpuscale
typeset -A SONGS
SONGS=(demo local/hwtest/SC8850_64CH_DEMO.mid
       ba3 local/arrange/BadApple_SC-8850_v3.mid
       jks local/songs/jks_main/jks_main.mid
       wyed local/songs/WYED-M_k/WYED-M_k.mid
       black "local/songs/touhou-midi-collection-06.03.2023/6 - Arranges/Bad Apple feat. nomico (China Black Music Team 2014)(only for VKBP).mid")
for N in 64; do
  for s in ${(k)SONGS}; do
    to=60; [[ $s == black ]] && to=30
    ( st=$(date +%s); XPTRACE_GHOSTDAMP=1 XPTRACE_CPUSCALE=$N local/venv/bin/python tools/firmware/sc8850_latency.py "${SONGS[$s]}" --every 0.1 --to $to > $O/${s}_n${N}g.txt 2>&1; echo "描画 $(( $(date +%s)-st )) s" >> $O/${s}_n${N}g.txt ) &
  done
done
wait
echo 完了
