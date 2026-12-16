# Discord message (88emu support channel)

Hi! I own an SC-8850 and have been comparing 88emu with it closely for a while. It's a great
emulation! I did notice a few places where it behaves a little differently from my unit:

1. SH-2 core: a PC-relative load / MOVA in a delay slot uses the wrong PC (per the SH-1/SH-2 manual)
2. GTR Multi 3 plays an extra echo about 448 ms late; my unit plays none
3. LSP: the precision of values stored in the delay RAM
4. XP: the TVA gain smoothing never quite settles on its target (quiet notes and release tails)
5. XP: the TVF follows fast envelope changes a few frames too early
6. XP: effect parameters (e.g. Reverb Time) stop a few units short of their target
7. XP: bank decoding of the host wave ROM window (low priority; the stock firmware doesn't use it)

I have a small patch for each one against current main (b8e1a28d). Each applies on its own, and the
existing tests pass (72/72). Would you prefer them as YouTrack reports, as GitHub pull requests, or
posted here? Happy to give more detail on how I compared things if that helps.
