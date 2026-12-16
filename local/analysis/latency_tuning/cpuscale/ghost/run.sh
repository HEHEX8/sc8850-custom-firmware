#!/bin/zsh
# 影のボイスでプツッという音が出ないかを確かめる (第 117 回)。試験曲を作り、CPUSCALE=64 で影あり・なしを描いて an.py で比べる
cd "$(dirname "$0")/../../../../.."
G=local/analysis/latency_tuning/cpuscale/ghost; mkdir -p $G/work
for spec in "16 16" "80 80" "180 80 8"; do
  set -- ${=spec}; local/venv/bin/python $G/mk.py $G/steal_p$1.mid $2 $3
  for g in 0 1; do
    XPTRACE_CPUSCALE=64 XPTRACE_GHOSTDAMP=$g XPTRACE_GHOSTDEBUG=$G/work/dbg_$1_$g.txt \
      local/venv/bin/python tools/common/smf_to_xptrace.py $G/steal_p$1.mid $G/work/p$1_g$g.wav --tail 1 > /dev/null &
  done
done
wait
grep -h ghostdamp $G/work/dbg_*.txt
local/venv/bin/python $G/an.py 16 80 180
