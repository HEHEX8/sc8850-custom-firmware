# SC-8850: GTR Multi 3 plays an extra echo about 448 ms late

- **Emulator:** 88emu (SC-8850)
- **Plugin Format:** All
- **DAW:** All
- **Operating System:** All
- **Patch:** `0002-LSP-an-ERAM-write-whose-start-word-is-nine-slots-bac.patch`
- **Attachment:** `SC8850_GTR_MULTI3_DELAY.mid`

## Summary

With the insertion EFX "GTR Multi 3" at Delay Time 0, 88emu plays an extra echo about 448 ms after
each note. My SC-8850 plays none, the same as with "GTR Multi 1".

## Steps to reproduce

1. Use the SC-8850 with the stock ROMs.
2. Play `SC8850_GTR_MULTI3_DELAY.mid`:
   - It sends GS Reset, sets the EFX to GTR Multi 1 (40 03 00 = 04 00) with Delay Time 0, and plays
     a few notes.
   - Then it switches to GTR Multi 3 (04 02) with the same parameters and plays the same notes.
3. **Expected (SC-8850):** both halves sound alike, with no echo.
4. **Actual (88emu main):** in the GTR Multi 3 half, each note comes back about 0.45 s later at
   about -23 dBFS.

Peak level per 100 ms block of a note in the second half (88emu main, then with the patch):

```
main   : -23 -48 -48 -54 -23 -43 -48 -50 -56 -59 ...   (second hit = the extra echo)
patched: -17 -42 -42 -48 -51 -55 -58 -61 -63 -64 ...
```

## Cause and fix

`LSPProgram::decodeEram()` takes a write's address from a fixed position: eight slots before the
write. That matches the start word of the write (slot 0x10 without a source, ext-RAM control bits
set) in every ROM program except for one write in GTR Multi 3, which has one more instruction in
between. There the fixed position lands one word off, and the delay line is written at the wrong
offset.

The patch moves the start back by one slot when the eight-slot position is not a start word but
the word before it is. No other write in the ROM programs is affected. With the patch, GTR Multi 3
gives the same delays as GTR Multi 1 (0 / 321 / 636 ms at Delay Time 0 / 64 / 127), and the test
file sounds like my unit.
