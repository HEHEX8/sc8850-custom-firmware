#!/usr/bin/env python3
"""I2S Capture diagnostics (no dependencies).

  tools/sampling/diag.py status              device counters
  tools/sampling/diag.py bitmap [slots]      per-bit activity of the I2S slots (what is on the wire)
  tools/sampling/diag.py raw                 16 raw receiver words
  tools/sampling/diag.py tone on|off         replace the audio with a bit-exact test signal
  tools/sampling/diag.py wav FILE            bit usage of a recorded WAV (+ test tone verification)

Works while the I2S Capture app is running (retries if the app's polling
collides with a command).
"""
import glob
import json
import os
import select
import struct
import sys
import termios
import time


def open_port():
    # macOS: the board's callout device; Linux: the capture container's node, else ttyACM*
    ports = sorted(glob.glob("/dev/cu.usbmodem*")) + sorted(glob.glob("/dev/sc8850/ctl")) + sorted(glob.glob("/dev/ttyACM*"))
    for p in ports:
        try:
            fd = os.open(p, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
        except OSError:
            continue
        a = termios.tcgetattr(fd)
        a[0] = a[1] = a[3] = 0
        termios.tcsetattr(fd, termios.TCSANOW, a)
        if "OK" in command(fd, "PING", 1.0) or "OK" in command(fd, "PING", 1.0):
            return fd
        os.close(fd)
    sys.exit("device not found (is it connected? quit the app first)")


def command(fd, cmd, timeout=4.0):
    termios.tcflush(fd, termios.TCIFLUSH)
    os.write(fd, (cmd + "\n").encode())
    buf = b""
    end = time.time() + timeout
    while time.time() < end:
        r, _, _ = select.select([fd], [], [], 0.05)
        if r:
            try:
                buf += os.read(fd, 8192)
            except BlockingIOError:
                continue  # another process (the app) took the data first
            if buf.endswith(b"\n") and (b"OK" in buf or b"ERR" in buf):
                break
    return buf.decode(errors="replace").strip()


def ask(fd, cmd, check=lambda p: True, tries=4):
    """Sends cmd; retries when the reply was taken by the running app or does
    not belong to this command."""
    last = ""
    for _ in range(tries):
        last = command(fd, cmd)
        line = [l for l in last.splitlines() if l.startswith(("OK", "ERR"))]
        if line and line[-1].startswith("OK"):
            p = line[-1][2:].strip()
            try:
                if check(p):
                    return p
            except Exception:
                pass
        elif line and line[-1].startswith("ERR"):
            sys.exit(line[-1])
        time.sleep(0.3)
    sys.exit(last or "no reply")


def show_bitmap(data):
    print("slot bit position: 0 = first BCK after the LRCK edge, 31 = last")
    print("value = how often the bit was 1 (per mille). Static bits show 0 or 1000.\n")
    for lv in ("H", "L"):
        d = data[lv]
        print(f"LRCK={lv}: {d['slots']} slots   length <32:{d['len'][0]} =32:{d['len'][1]} 33-63:{d['len'][2]} >=64:{d['len'][3]}")
        active = []
        for k, pm in enumerate(d["ones"]):
            bar = "#" * (pm // 25)
            state = "static" if pm in (0, 1000) else "ACTIVE"
            if state == "ACTIVE":
                active.append(k)
            print(f"  {k:2d} {pm:5d} {state:6s} {bar}")
        if active:
            print(f"  -> data toggles at positions {active[0]}..{active[-1]} "
                  f"({active[-1] - active[0] + 1} bits)\n")
        else:
            print("  -> no activity (play something on the instrument)\n")


def wav_check(path):
    with open(path, "rb") as f:
        b = f.read()
    pos = 12
    fmt = None
    while pos + 8 <= len(b):
        cid, size = b[pos:pos + 4], struct.unpack("<I", b[pos + 4:pos + 8])[0]
        if cid == b"fmt ":
            tag, ch, rate, _, align, container = struct.unpack("<HHIIHH", b[pos + 8:pos + 24])
            valid = struct.unpack("<H", b[pos + 26:pos + 28])[0] if tag == 0xFFFE else container
            fmt = (ch, rate, container, valid, align)
        elif cid == b"data":
            data = b[pos + 8:pos + 8 + size]
            break
        pos += 8 + size + (size & 1)
    ch, rate, container, valid, align = fmt
    nb = container // 8
    frames = len(data) // align
    print(f"{path}\n  {rate} Hz, {valid}-bit in {container}-bit, {ch} ch, {frames} frames ({frames / rate:.2f} s)")
    used = [[0] * container for _ in range(ch)]
    step = max(1, frames // 400000)
    samples = [[], []]
    for i in range(0, frames, step):
        for c in range(ch):
            o = i * align + c * nb
            v = int.from_bytes(data[o:o + nb], "little")
            for k in range(container):
                if v >> k & 1:
                    used[c][k] += 1
            if c < 2 and len(samples[c]) < 200000 and step == 1:
                samples[c].append(v)
    for c in range(ch):
        bits = [k for k in range(container) if used[c][k]]
        print(f"  ch{c}: bits in use {bits[0] if bits else '-'}..{bits[-1] if bits else '-'} "
              f"(lowest set bit {bits[0] if bits else '-'}) -> effective resolution "
              f"{container - bits[0] if bits else 0} bits")
    # Test tone: Rch increments by 0x010101 (masked) every frame.
    if step == 1 and len(samples[1]) > 1000:
        mask = (1 << valid) - 1
        shift = container - valid
        r = [v >> shift for v in samples[1]]
        good = sum(1 for a, b2 in zip(r, r[1:]) if (b2 - a) & mask == 0x010101 & mask)
        if good > len(r) * 0.5:
            bad = len(r) - 1 - good
            print(f"  test tone detected: {bad} frame discontinuities in {len(r)} frames "
                  f"({'BIT EXACT' if bad == 0 else 'DATA LOST/CHANGED'})")


def main():
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    cmd = sys.argv[1]
    if cmd == "wav":
        wav_check(sys.argv[2])
        return
    fd = open_port()
    if cmd == "status":
        print(json.dumps(json.loads(ask(fd, "STATUS", lambda p: "uptime_ms" in json.loads(p))), indent=1))
    elif cmd == "bitmap":
        n = sys.argv[2] if len(sys.argv) > 2 else "32000"
        show_bitmap(json.loads(ask(fd, "BITMAP " + n, lambda p: "ones" in json.loads(p)["H"])))
    elif cmd == "raw":
        for pair in ask(fd, "RAW", lambda p: ":" in p.split()[0] and len(p.split()) == 16).split():
            d, m = (int(x, 16) for x in pair.split(":"))
            high = not (m >> 31)
            n = (m if high else (~m & 0xFFFFFFFF)) + 1
            print(f"LRCK={'H' if high else 'L'} n={n:2d} data={d:032b}")
    elif cmd == "tone":
        print(ask(fd, "TONE " + sys.argv[2].upper(), lambda p: p.startswith("tone")))
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main()
