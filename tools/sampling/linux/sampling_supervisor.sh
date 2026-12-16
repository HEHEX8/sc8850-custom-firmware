#!/bin/zsh
# Runs sampling plans one after another, unattended (Linux, i2scap; the macOS run uses
# tools/sampling/run_sampling.sh with the app):
#   tools/sampling/linux/sampling_supervisor.sh <output dir> plan1.json [plan2.json ...]
# Each plan logs to <plan>.log next to it. The sampler resumes where it stopped, so after a
# crash or a hang (no log output for 10 minutes) it is simply started again (up to 6 times per
# plan). A stop for disk space ("stopped:" / exit 3) or a bad plan (exit 2) ends everything.
# SIGTERM (systemctl stop) is passed on to i2scap, which silences the module before quitting.
i2scap=${I2SCAP:-/opt/sc8850/bin/i2scap}
quiet=${WATCHDOG_SECONDS:-600}     # no log output this long = stuck
check=${CHECK_SECONDS:-30}
out=$1
shift
first_log="${1:r}.log"
pid=
trap '[[ -n $pid ]] && kill -TERM $pid 2>/dev/null; wait $pid 2>/dev/null; echo "[supervisor] $(date "+%F %T") stopped by signal" >> "$log"; exit 143' TERM INT

mtime() { stat -c %Y "$1" 2>/dev/null || stat -f %m "$1"; }

for plan in "$@"; do
  log="${plan:r}.log"
  for attempt in 1 2 3 4 5 6; do
    [[ -z $I2SCAP_TEST ]] && pkill -x i2scap 2>/dev/null && sleep 2
    echo "[supervisor] $(date '+%F %T') start $plan (attempt $attempt)" >> "$log"
    "$i2scap" sample-tones "$plan" "$out" >> "$log" 2>&1 &
    pid=$!
    # watchdog: the sampler logs every note, so 10 quiet minutes means it is stuck
    while kill -0 $pid 2>/dev/null; do
      sleep $check
      if (( $(date +%s) - $(mtime "$log") > quiet )); then
        echo "[supervisor] $(date '+%F %T') no output for $quiet s, killing" >> "$log"
        kill -TERM $pid; sleep 5; kill -9 $pid 2>/dev/null
      fi
    done
    wait $pid
    code=$?
    pid=
    if (( code == 0 )) && tail -5 "$log" | grep -q '^done:'; then break; fi
    if (( code == 3 )) || tail -5 "$log" | grep -q '^stopped: .*GB free'; then
      echo "[supervisor] $(date '+%F %T') stopped for disk space" >> "$log"; exit 3
    fi
    if (( code == 2 )); then echo "[supervisor] $(date '+%F %T') cannot start (exit 2), giving up" >> "$log"; exit 2; fi
    echo "[supervisor] $(date '+%F %T') sampler exited ($code) before finishing, restart $attempt" >> "$log"
    sleep ${RESTART_SECONDS:-10}
  done
done
echo "[supervisor] $(date '+%F %T') all plans finished" >> "$first_log"
