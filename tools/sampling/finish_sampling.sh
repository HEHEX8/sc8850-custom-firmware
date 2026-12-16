#!/bin/zsh
# After an unattended sampling run: waits for tools/sampling/run_sampling.sh to end, copies the takes
# to <dest>/samples and builds the SoundFonts (48 kHz) into <dest>/sf2.
#   nohup tools/sampling/finish_sampling.sh /Volumes/.../SC8850_SF2 &
cd "${0:A:h}/.."
dest=$1
log="$dest/finish.log"
py=local/venv/bin/python
mkdir -p "$dest/samples" "$dest/sf2" local/sf2

while pgrep -f run_sampling.sh > /dev/null; do sleep 300; done
echo "$(date '+%F %T') sampling ended; copying takes" >> "$log"
rsync -a --exclude '.take.raw' local/samples/ "$dest/samples/" >> "$log" 2>&1

build() {   # build <name> <glob>...
  local name=$1; shift
  local args=()
  for g in "$@"; do args+=(--only "$g"); done
  echo "$(date '+%F %T') building $name" >> "$log"
  $py tools/sf2/make_sf2.py local/samples/auto -o "local/sf2/$name.sf2" --name "${name//_/ }" --rate 48000 "${args[@]}" >> "$log" 2>&1 \
    && cp "local/sf2/$name.sf2" "$dest/sf2/" && echo "$(date '+%F %T') copied $name.sf2" >> "$log"
}

# GM/GS playable set: capital tones and the 8850 map's kits; if that passes the 4 GB a
# SoundFont can hold, tones and kits separately
build SC-8850_GM '8850Map/000-*' '8850Map/drum-*' || {
  build SC-8850_GM_Tones '8850Map/000-*'
  build SC-8850_8850Map_Drums '8850Map/drum-*'
}
for m in 88ProMap 88Map 55Map; do build SC-8850_${m}_Drums "$m/drum-*"; done
echo "$(date '+%F %T') all done" >> "$log"
