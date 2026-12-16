#!/bin/zsh
# 3 曲を 1・2・3 台で描く (CPUSCALE=64 + 影のボイス)。影の数は台ごとのファイルに出る
cd "$(dirname "$0")/../../../../.."
D=local/analysis/latency_tuning/cpuscale/multi/work; mkdir -p $D
typeset -A SONGS
SONGS=(wyed local/songs/WYED-M_k/WYED-M_k.mid
       demo local/hwtest/SC8850_64CH_DEMO.mid
       black "local/songs/touhou-midi-collection-06.03.2023/6 - Arranges/Bad Apple feat. nomico (China Black Music Team 2014)(only for VKBP).mid")
for s in ${(k)SONGS}; do
  for u in 1 2 3; do
    [[ $s != black && $u == 3 ]] && continue
    ( st=$(date +%s); rm -f $D/${s}_u$u.dbg*; XPTRACE_CPUSCALE=64 XPTRACE_GHOSTDAMP=1 XPTRACE_GHOSTDEBUG=$D/${s}_u$u.dbg \
      local/venv/bin/python tools/common/smf_multi_xptrace.py "${SONGS[$s]}" $D/${s}_u$u.wav --units $u --tail 3 > $D/${s}_u$u.log 2>&1
      echo "描画 $(( $(date +%s)-st )) s" >> $D/${s}_u$u.log ) &
  done
done
wait
echo 完了
