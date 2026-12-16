# SC-8850: bank decoding of the XP's host wave ROM window (0x3922)

- **Emulator:** 88emu (SC-8850)
- **Plugin Format:** All
- **DAW:** All
- **Operating System:** All
- **Patch:** `0007-XP-SC-8850-the-wave-ROM-aperture-s-bank-register-sel.patch`
- **Priority:** low. The stock firmware does not use the window, so the stock sound is unaffected.

## Summary

The comment in `xp.h` says the SC-8850's host window bank register (0x3922) selects the 1 MiB banks
as 0/4/8/C, and the board maps it with `apertureBankShift = 2`. On my unit, the low nibble selects
the MiB by its low two bits (0/1/2/3), and bits 2-3 are ignored. Bits 4-6 select the 4 MiB chip,
as modelled.

## Description

On my unit, every MiB of every chip can be reached through the window of either XP with
`bank = chip << 4 | MiB`. In 88emu, MiB values 1-3 shift down to 0 (`1 >> 2 = 0`), so the same
writes reach only the first MiB of each chip.

The patch adds a bank mask parameter to `mapWaveRom`. Its default is 0x0f, so other boards are
unchanged. The SC-8850 board maps its chips with shift 0 and mask 0x03.

## Steps to reproduce

Write 0x3920 = page and 0x3922 = (chip << 4) | 1, read 0x3c00, then read 0x3910.
- **SC-8850:** returns the word at 1 MiB + page × 1 KiB of that chip.
- **88emu main:** returns the word at page × 1 KiB (MiB 0).

If you would like more detail, feel free to contact me.
