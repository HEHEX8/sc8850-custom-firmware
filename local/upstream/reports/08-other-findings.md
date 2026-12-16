# Other small differences (no patch, for information)

These are a few more places where my SC-8850 behaved a little differently from 88emu. None of them
changes the stock sound in a way I could hear, so I did not make patches. If any of them interests
you, I'm happy to share more detail.

- **LSP config register:** on my unit, 0x1001 stops the LSP and 0x0001 starts it. 88emu stops only
  on 0x1021. On the SC-8850 the stock code writes 0x1001 only during start-up, so the sound is the
  same. I left it alone because the SC-88Pro and SC-8820 share the LSP model.
- **LSP instruction forms not used by the stock programs:** a few rarely used instruction
  combinations behave a little differently from the model, such as the accumulator after a jump word
  and immediate operands right after some special words. No stock program uses them.
- **SH7016 bus timing on the SC-8850 board:** a few bus costs are not modelled: the BCR2 SW/CW
  states, a WAIT state on the XP area, DRAM row and refresh costs, and fetch contention. With them,
  timing-sensitive things such as MIDI buffer behaviour line up with my unit within a few percent.
  This affects timing only, not the sound.
- **USB sub-MCU and flash:** some timing of the USB sub-MCU mailbox and the flash write protection
  (block lock-bits, WP#) differ from the model. These matter only for updating and USB start-up,
  not for normal play.
