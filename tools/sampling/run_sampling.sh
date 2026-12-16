#!/bin/zsh
# Runs sampling plans one after another, unattended:
#   tools/sampling/run_sampling.sh <output dir> plan1.json [plan2.json ...]
# Each plan logs to <plan>.log next to it. The sampler resumes where it stopped, so after a
# crash or a hang (no log output for 10 minutes) it is simply started again (up to 6 times per
# plan). A stop for disk space ("stopped:") ends everything. Keep the Mac awake with
#   nohup caffeinate -i tools/sampling/run_sampling.sh ... &
cd "${0:A:h}/.."
app=host/.build/release/I2SCapture
out=$1
shift

for plan in "$@"; do
  log="${plan:r}.log"
  for attempt in 1 2 3 4 5 6; do
    pkill -x I2SCapture
    sleep 2
    $app --sample-tones "$plan" "$out" >> "$log" 2>&1 &
    pid=$!
    # watchdog: the sampler logs every note, so 10 quiet minutes means it is stuck
    while kill -0 $pid 2>/dev/null; do
      sleep 30
      if (( $(date +%s) - $(stat -f %m "$log") > 600 )); then
        echo "[supervisor] no output for 10 minutes, killing" >> "$log"
        kill $pid; sleep 5; kill -9 $pid 2>/dev/null
      fi
    done
    wait $pid
    code=$?
    if tail -3 "$log" | grep -q '^done:'; then break; fi
    if tail -3 "$log" | grep -q '^stopped:'; then echo "[supervisor] stopped for disk space" >> "$log"; exit 3; fi
    echo "[supervisor] $(date '+%F %T') sampler exited ($code) before finishing, restart $attempt" >> "$log"
    sleep 10
  done
done
echo "[supervisor] $(date '+%F %T') all plans finished" >> "${1:r}.log"
