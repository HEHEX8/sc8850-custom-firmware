# XP: the TVA gain smoothing has a +3 bias and never settles on its target

- **Emulator:** 88emu (found on the SC-8850; the XP model is shared by the SC-88 family boards)
- **Plugin Format:** All
- **DAW:** All
- **Operating System:** All
- **Patch:** `0004-XP-the-TVA-gain-settles-exactly-on-its-target-step-r.patch`

## Summary

`XP::stepTvaGain` (xp.cpp) moves the gain with `(7 * gain + target + 3) >> 3`. Because of the +3
bias, the gain stops 3 above a falling target and 4 below a rising one. As a result, release tails
hang at gain 3 until the voice is reset, and quiet notes sit up to about 1 dB off. Recordings of
my SC-8850 show neither.

## Description

The patch moves the gain 1/8 of the way to the target per frame, rounding the step away from zero,
so the gain settles exactly on the target from either side.

I compared single-note recordings of my SC-8850 (digital output) with 88emu for Piano 1, 38 notes.
With this change and the TVF change in report 05 together, the difference in the first 0-2 ms of
each note dropped from -20 dB to -48 dB.

## Steps to reproduce

Play a quiet note (Piano 1, velocity 30, 1 s) and let it release:
- **main:** the tail fades to about -93 dBFS and stops there when the voice is reset.
- **with the patch:** the gain reaches 0. The tail goes down to about -102 dBFS and ends about
  60 ms earlier.

I verified this only on the SC-8850. I have not checked the other boards that use the XP model.
