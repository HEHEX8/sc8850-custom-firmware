# SH-2: a PC-relative load or MOVA in a delay slot uses the wrong PC

- **Emulator:** 88emu (SC-8850; the fix is in the shared SH-2 core)
- **Plugin Format:** All (not format-specific)
- **DAW:** All (not DAW-specific)
- **Operating System:** All
- **Patch:** `0001-SH-2-a-PC-relative-load-or-MOVA-in-a-delay-slot-uses.patch` (against main b8e1a28d)

## Summary

A `MOV.W @(disp,PC)`, `MOV.L @(disp,PC)` or `MOVA` in the delay slot of a branch reads from its own
address + 4. The SH-1/SH-2 computes the address from the branch destination + 2 instead.

## Description

The SH-1/SH-2 programming manual (MOV / MOVA notes) says that a PC-relative instruction in a delay
slot sees PC = branch destination + 2. `source/cpu/sh2/exec.cpp` passes the slot's own `pc` to
`Insn::exec`, so the load reads the literal next to the slot instead of the one next to the target.

The stock SC-8850 code does not seem to use this pattern, so the stock sound should not be
affected. I ran into it while testing some SH-2 code: the code behaved as the manual describes on
my unit, but differently in 88emu.

## Steps to reproduce

Run the new unit test in the patch (`test_pc_relative_in_delay_slot` in
`source/cpu/sh2/tests/test_sh2_cpu.cpp`). Without the fix it fails three times:

```
r[1] == 0x600DF00D   (got 0xBAD0BAD0)     MOV.L in the slot of BRA
r[0] == kRam + 0x24  (got 0xFFFFF018)     MOVA in the slot of BSR
r[2] == 0x1234       (got 0x5555)         MOV.W in the slot of BRA
```

## The fix

- The delayed-branch helpers now also record the destination address in `branch_target_`. The
  direct-cell paths did not set it before.
- `MovwPc` / `MovlPc` / `Mova` in a slot get `branch_target_ - 2` as their pc, because `Insn` adds 4.
- A not-taken `BT/S` / `BF/S` keeps the fall-through address, so its slot behaves as before.

All SH-2 tests pass (`sh2_*`, `sh7034`, `sh7042`), and so does the whole ctest run (72/72).
The SH-3 core (`source/cpu/sh3/exec.cpp`) may need the same rule; I have not looked into it.
