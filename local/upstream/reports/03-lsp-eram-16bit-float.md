# LSP: values stored in the delay RAM keep less precision on the SC-8850

- **Emulator:** 88emu (found on the SC-8850; the LSP model is also used by the SC-88Pro and SC-8820 boards)
- **Plugin Format:** All
- **DAW:** All
- **Operating System:** All
- **Patch:** `0003-LSP-an-ERAM-word-is-a-16-bit-float-14-bit-mantissa-2.patch`

## Summary

88emu stores an LSP external-RAM (ERAM) write as `latch >> 4`, a 20-bit integer. On my SC-8850 the
stored value behaves like a 16-bit float: a 14-bit signed mantissa and a 2-bit exponent. Each value
keeps the finest of the steps 16, 64, 256 and 1024 (in 24-bit units) whose mantissa fits
-8192..8191, and is floored.

## Description

Some examples from my unit:

| written  | stored on the SC-8850 | 88emu main |
|---------:|----------------------:|-----------:|
|   262143 |                262080 |     262128 |
|  1048575 |               1048320 |    1048560 |
|  -131073 |               -131136 |    -131088 |
|  8388607 |               8387584 |    8388592 |

Below about 131000 both rules give the same value. All 25 points I measured, including both sides
of every boundary, fit the float rule.

The difference is tiny. It shows only when the signal inside the delay line is louder than about
-36 dBFS, and only in the lowest bits. I compared about 260 EFX recordings from my unit with the
emulator. With the float rule, the number of bit-identical matches went from 231 to 232, and the
3D Delay and Reverb results changed slightly. In 88emu, a loud chord through Stereo Delay (EFX
01 60) changes by up to -81 dBFS between main and the patch.

## The fix

`eramStoreValue()` in `lsp_common.h` holds the rule, with `static_assert`s for the values above.
The interpreter calls it, and the three JIT back ends emit the same selection (cmov on x86, csel
on arm64, select on wasm).

Tested:
- macOS arm64: the JIT and the interpreter give bit-identical output. I forced the interpreter
  with a temporary switch and checked that the JIT was really in use.
- x86-64: builds (universal binary), but I could not run it here.
- wasm: syntax-checked only.

The write value is always a 24-bit signed number (saturated or sign-extended), so it always fits
the 1024 step and no saturation case is needed.

If you would like more detail on how I measured this, feel free to contact me.
