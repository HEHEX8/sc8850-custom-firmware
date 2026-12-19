#!/bin/bash
# SOLO の代わりの曲を実機で録り、プツッを数える (2026-12-19)。 bash hwtry.sh 名前
cd "$(dirname "$0")"; R=../../..
c=clip_soloA03_0-25
$R/local/bin/audiorec "SC-8850 Capture" 28 rec/${c}_$1.wav > /dev/null 2>&1 & sleep 0.7
$R/local/bin/smfplay "SC-8850 Part" $c.mid > /dev/null 2>&1; wait
~/Claude/BADAPPLE_8850/work/venv/bin/python clicks2.py $c.mid rec/${c}_$1.wav
