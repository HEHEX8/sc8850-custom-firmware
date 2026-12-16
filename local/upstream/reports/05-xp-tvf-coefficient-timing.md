# XP: the TVF follows its ramp too early (2 frames instead of 8)

- **Emulator:** 88emu (found on the SC-8850; the XP model is shared by the SC-88 family boards)
- **Plugin Format:** All
- **DAW:** All
- **Operating System:** All
- **Patch:** `0005-XP-the-TVF-coefficient-is-refreshed-only-in-the-TVF-.patch`

## Summary

In recordings of my SC-8850, each step of a fast filter opening reaches the sound 8 frames after
the TVF ramp moves. In 88emu it arrives after 2.

## Description

The model refreshes the TVF coefficient (0x2200) in two places:
- in the pitch slot (playback counter 6);
- in the TVF-F slot (counter 4), while a ramp is moving.

To match the recordings, the coefficient should be refreshed only in the TVF-F slot, from the value
before that slot's step. It then trails its ramp by one service cycle, as the pitch increment does.

The patch makes the following changes:
- It removes the refresh from both counter-6 paths in `xp_voice.cpp`.
- In `xp.cpp` (case 4, TVF-F), it publishes the coefficient on every TVF-F service, not only while a
  ramp is pending or moving. A ramp's final value then still reaches the filter one service after
  the ramp ends; the counter-6 refresh used to do that.

## Steps to reproduce

Play a patch with a fast TVF envelope attack (for example a synth brass with a short TVF attack)
and compare its first milliseconds with a recording of an SC-8850. With the patch, the filter
opens 6 frames later and lines up with the recording. The -20 dB to -48 dB improvement in report 04
was measured with both changes together.

I verified this only on the SC-8850. I have not checked the other boards that use the XP model.
