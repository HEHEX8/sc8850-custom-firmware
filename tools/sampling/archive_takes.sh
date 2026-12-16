#!/bin/zsh
# Moves finished tones' takes off the local disk while sampling runs: every 10 minutes, each tone
# folder that has its tone.json (the sampler writes it last) is copied to <dest> and its WAVs are
# removed locally. tone.json stays, so the sampler still skips the tone on a rerun; build the
# SoundFont from <dest>. Does nothing while <dest> is unreachable (an unmounted share).
#   nohup tools/sampling/archive_takes.sh local/samples/planned "/Volumes/SSD_E/.../samples/planned" &
src=${1:?source}
dest=${2:?destination}
log="$src/archive.log"
while true; do
  if [[ -d "${dest:h}" ]]; then
    mkdir -p "$dest"
    for t in "$src"/**/tone.json(N); do
      dir=${t:h}
      rel=${dir#$src/}
      [[ -n $(print -l "$dir"/*.wav(N)) ]] || continue
      if rsync -a --exclude '.take.raw' "$dir/" "$dest/$rel/" >> "$log" 2>&1; then
        # remove only what arrived intact (same size)
        for w in "$dir"/*.wav(N) "$dir"/k*.json(N); do
          [[ -f "$dest/$rel/${w:t}" && $(stat -f %z "$w") == $(stat -f %z "$dest/$rel/${w:t}") ]] && rm -f "$w"
        done
        rm -rf "$dir/scan"
        echo "$(date '+%F %T') archived $rel" >> "$log"
      fi
    done
  fi
  pgrep -f run_sampling.sh > /dev/null || pgrep -x I2SCapture > /dev/null || { sleep 60; pgrep -x I2SCapture > /dev/null || break; }
  sleep 600
done
echo "$(date '+%F %T') sampling ended; archiver stopped" >> "$log"
