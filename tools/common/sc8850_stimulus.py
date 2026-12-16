"""One stimulus for the hardware and the emulator (round 89: comparisons must use identical conditions).

The hardware side goes through tools/hwtest/sysexio.swift, which sleeps 50 ms after every message it sends and N ms on
'wait:N'. The emulator side gets the same sequence as xptrace script lines: every message followed by 'wait 1600'
(50 ms at 32 kHz), 'wait:N' as 'wait N * 32'. Build the sequence once with efx_tail() and hand it to either.

    seq = efx_tail(efx_type=0x1104, seed=0)          # sysexio tokens: hex messages and 'wait:N'
    emu_lines(seq)                                   # the same, as xptrace lines
"""
SR = 32000
MSG_GAP_MS = 50                 # sysexio: Thread.sleep(0.05) after each message

# stimulus variants: (keys, velocity, hold ms after the last note-on); 0-3 hand-made, 4-11 generated
SEEDS = {0: ((48, 55, 60, 64, 67, 72), 0x7f, 1500), 1: ((43, 50, 59, 62, 71), 0x64, 1000),
         2: ((36, 52, 57, 64, 69, 76, 81), 0x7f, 2000), 3: ((55, 62, 67, 74), 0x50, 750)}


def _more_seeds():
    """seeds 4-11: chords from a fixed generator (3-7 keys in 36-84, velocity 64-127, hold 0.5-2.5 s), for checking a
    fix over more histories than the four hand-made ones"""
    import random
    rng = random.Random(8850)
    out = {}
    for k in range(4, 12):
        keys = tuple(sorted(rng.sample(range(36, 85), rng.randint(3, 7))))
        out[k] = (keys, rng.randint(64, 127), rng.choice((500, 750, 1000, 1500, 2000, 2500)))
    return out


SEEDS.update(_more_seeds())


def _lspwrite(items):
    """LSPWRITE (30 0D) messages for [(host address, 24-bit word)], 12 per message"""
    def sept(v, n):
        return bytes((v >> (7 * k)) & 0x7f for k in reversed(range(n)))
    out = []
    for i in range(0, len(items), 12):
        body = bytes([0x30, 0x0d, 0x00]) + b''.join(sept(a, 2) + sept(w, 4) for a, w in items[i:i + 12])
        out.append(bytes([0xF0, 0x41, 0x10, 0x45, 0x12]) + body + bytes([(-sum(body)) & 0x7f, 0xF7]))
    return [m.hex(' ').upper() for m in out]


ERAM_CLEAR_MS = 2100             # 65536 samples at 32 kHz: the write position passes every ERAM address once


def lsp_eram_clear():
    """a program that writes 0 to ERAM every sample at the write position (base 0; the position moves one a sample, so
    ERAM_CLEAR_MS later all 64 Ki words are 0): A = 0, then the stock write form (start word with ERAM bits 6, six
    address-digit words 0, a pad, eram.write A = c850 00, round 86/88). The rest of the program area is zeroed so the
    default effect's words do not run alongside. ERAM keeps its contents across effects (round 86), so without this a
    take of a delay or reverb type starts from whatever the previous take left (round 90: 3D Delay / Gate Reverb /
    GTR Multi 3 on the hardware)."""
    # ... and, like every effect program, R[79] / R[77] (the outputs the framework reads) <- 0 each pass: the framework
    # adds 128 into R[79] every pass, which a program that leaves them alone lets run to full scale (a loud pop, round 90)
    words = [0x200100, 0, 0, 0x060000, 0, 0, 0, 0, 0, 0, 0, 0xc85000, 0x087900, 0x087700]
    words += [0] * (0x170 - 0x0a - len(words))
    # written with the LSP stopped (config 0x1001 ... 0x0001): a half-written program running on the old ring / ERAM
    # gives bursts near full scale on the hardware (round 90)
    return _lspwrite([(0x3fff, 0x1001)] + [(0x80 + 0x0a + k, w) for k, w in enumerate(words)] + [(0x3fff, 0x0001)])


def lsp_clear():
    """the custom firmware's LSPWRITE (30 0D, Build 0041+): stop the LSP (config 0x1001), zero the ring (host 0x00-0x7f),
    run (0x0001). The stock firmware never clears the ring when it loads an effect, so whatever the previous effect left
    there feeds the next one (a burst at the switch, and later stuck states that depend on the history, round 89);
    starting every take from a zeroed ring makes the hardware and the emulator start from the same state. Clear it under
    the default effect (after a GS reset): restarting an effect whose program has a DC offset of its own (Distortion's
    shaper) from a zeroed ring gives a settling burst of its own. ERAM is not cleared."""
    return _lspwrite([(0x3fff, 0x1001)] + [(a, 0) for a in range(0x80)] + [(0x3fff, 0x0001)])


def gs(addr, data):
    body = [(addr >> 16) & 0x7f, (addr >> 8) & 0x7f, addr & 0x7f] + list(data)
    return bytes([0xF0, 0x41, 0x10, 0x42, 0x12] + body + [(-sum(body)) & 0x7f, 0xF7]).hex(' ').upper()


def efx_tail(efx_type=None, efx_params=(), seed=0, sys0=False, delay=None, chorus=None, notes=True, clear=True):
    """GS reset, the effect set up, part 1 (program 0, volume 127, sends 0 except the one under test), a chord, release.
    efx_type: insertion effect (part 1 through it); efx_params: (n, v) EFX parameter n (1-20) = v;
    delay = (macro, feedback or None) / chorus = (macro, feedback or None) instead of an EFX; sys0: the system effects' levels 0;
    clear: after the GS reset (the default through effect), zero ERAM (lsp_eram_clear) and the LSP ring (lsp_clear);
    both need the custom firmware's 30 0D"""
    keys, vel, hold = SEEDS[seed]
    seq = [gs(0x40007f, [0]), 'wait:300']                # GS reset: back to the default (through) effect
    if clear:                                             # then zeroed ERAM and ring under it, so every take starts alike
        # the ERAM clear replaces the program behind the firmware's back; the firmware reloads only on a type change and
        # the GS default is Thru (00 00), so go through Stereo EQ (01 00) and reset again: the default program is back
        # (without this a Thru take stayed silent, round 90)
        seq += lsp_eram_clear() + [f'wait:{ERAM_CLEAR_MS}', gs(0x400300, [0x01, 0x00]), 'wait:300',
                                   gs(0x40007f, [0]), 'wait:300'] + lsp_clear() + ['wait:300']
    cc = None
    if efx_type is not None:
        seq += [gs(0x400300, [efx_type >> 8, efx_type & 0xff]), 'wait:100', gs(0x404122, [1]), 'wait:200']
        for n, v in efx_params:
            seq += [gs(0x400302 + n, [v]), 'wait:50']
    elif delay is not None:
        seq += [gs(0x400150, [delay[0]]), gs(0x40015a, [0])] + ([gs(0x400159, [delay[1]])] if delay[1] is not None else [])
        cc = 0x5e
    elif chorus is not None:
        seq += [gs(0x400138, [chorus[0]]), gs(0x40013f, [0]), gs(0x400140, [0])] + \
               ([gs(0x40013b, [chorus[1]])] if chorus[1] is not None else [])
        cc = 0x5d
    if sys0:
        seq += [gs(0x400133, [0]), gs(0x40013a, [0]), gs(0x400158, [0])]
    seq += ['B0 5B 00', 'B0 5D 00', 'B0 5E 00'] + ([f'B0 {cc:02X} 7F'] if cc else []) + ['B0 07 7F', 'C0 00', 'wait:300']
    if notes:
        seq += [f'90 {n:02X} {vel:02X}' for n in keys] + [f'wait:{hold}'] + [f'80 {n:02X} 00' for n in keys]
    return seq


def emu_lines(seq, cmd='midi'):
    """xptrace script lines with sysexio's timing (cmd 'midi', or 'midip 0' for the USB port)"""
    out = []
    for tok in seq:
        if tok.startswith('wait:'):
            out.append(f'wait {int(tok[5:]) * SR // 1000}')
        else:
            out += [f'{cmd} ' + tok.lower(), f'wait {MSG_GAP_MS * SR // 1000}']
    return out
