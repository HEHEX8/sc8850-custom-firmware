# SC-8850: XP effect parameters stop a few units short of their target (Reverb Time 14396 vs 14400)

- **Emulator:** 88emu (SC-8850)
- **Plugin Format:** All
- **DAW:** All
- **Operating System:** All
- **Patch:** `0006-XP-SC-8850-an-IRAM3-parameter-ramp-whose-step-rounds.patch`
- **Attachment:** `rampcheck.cpp`

## Summary

`Dsp::stepIram3Ramps` stops moving a parameter once the step rounds to zero, so the parameter ends
a few units short of its target. On my SC-8850, every settled parameter sits exactly on its target.

## Description

After a stock boot, my unit holds exactly the targets:

| parameter | SC-8850 | 88emu main |
|---|---:|---:|
| Reverb Time (target 0xe1 << 6) | 14400 | 14396 |
| output gain | 13056 (= 51/32) | 13052 |

The program and coefficient memories match 88emu exactly; only these parameter cells differ.

These few units can be heard, in a way. After some songs, my unit's system reverb keeps a tiny ±1
LSB limit cycle running: it builds up over about 10 s after the tail and does not stop. With exact
parameters, my local 88emu build (based on 2.2.27) reproduces it closely:

| after the song | share of non-zero samples, rms (LSB) |
|---|---|
| SC-8850 | 15 % / 0.5 → 26 % / 0.6 → 30 % / 0.6 |
| emulator with the fix | 7 % / 0.3 → 22 % / 0.5 → 27 % / 0.6 |
| emulator before the fix | 78 % / 2.5, and a different structure |

With the fix, the values are mostly ±1 with an occasional ±3, as on the unit, and the neighbour
and L/R correlations match to within 0.05.

I could not repeat this with current main plus the patch through the C interface
(`emu88_render_float`). There, the output after the song sits at a constant +43 LSB (24-bit) on
both channels, before and after the patch, and no limit cycle is visible. The direct check below
does show the patch working.

The patch adds `Dsp::setRampLandsOnTarget()`, off by default, and the SC-8850 board turns it on for
both XPs. When the step of a moving ramp rounds to zero, the ramp lands on its target. I kept it
opt-in because I could not check the other XP boards.

## Steps to reproduce

`rampcheck.cpp` drives `Dsp::stepIram3Ramps` toward the target 0xe1 (14400) at several rates:

```
rate    64   256  1024  4096 16384 65535
main  14338 14386 14398 14400 14400 14400
fix   14400 14400 14400 14400 14400 14400
```

If you would like more detail on how I got the values from my unit, feel free to contact me.
