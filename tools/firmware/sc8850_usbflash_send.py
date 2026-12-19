#!/usr/bin/env python3
"""Updates the SC-8850's program flash over USB through the custom firmware's writer (tools/custom/sc8850_usbflash.py):
reads the module's page hashes, sends only what differs from the new image, commits, and checks the hashes after the
reboot. Needs a build with the writer on the module (Build 0033 and later); the first one goes in with the DIN updater.

    local/venv/bin/python tools/firmware/sc8850_usbflash_send.py hash [IMAGE]          (the module's pages vs IMAGE)
    local/venv/bin/python tools/firmware/sc8850_usbflash_send.py send IMAGE [--base OLD.bin] [--dry-run]
    local/venv/bin/python tools/firmware/sc8850_usbflash_send.py recover            (開発機: 中のハブをつなぎ直させて待つ)
    ... hash|send DATA.bin --device data     データ ROM (2 MiB、512 ページ) を書く (Build 0107 から、第 108 回)。元の像は
                                             local/rom/stock/sc8850_data.bin と local/builds/xgdata/*.bin から探す

The module talks through local/bin/sysexio on "Part A" (rear switch at USB, the class-compliant ports of Build 0019+).
What is on the module is found from its hashes: a build under local/builds/ whose 256 page hashes all match is the base,
and only the words that differ from it are sent; otherwise (or for the pages that do not match) whole 4 KiB pages.
"""
import argparse
import glob
import os
import re
import struct
import subprocess
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
import sc8850_usbflash as UF  # noqa: E402
import paths  # noqa: E402

ROOT = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..'))
SYSEXIO = os.path.join(ROOT, 'local', 'bin', 'sysexio')
PORT = 'Part A'
PAGE, PAGES, BLOCK = 0x1000, 256, 0x10000
MAXDATA = 224                       # payload bytes a STORE (256 packed + 12)
GAP = 16                            # unchanged bytes merged into a record rather than starting a new one
BEGIN, STORE, STATUS, HASH, COMMIT = range(5)
ERRORS = {0: 'none', 1: 'STORE too short', 2: 'bad offset / count', 3: 'staging area full', 0x10: 'COMMIT mismatch'}


def dt1(cmd, data=b''):
    body = bytes([0x30, cmd, 0x00]) + bytes(data)
    return bytes([0xF0, 0x41, 0x10, 0x45, 0x12]) + body + bytes([(-sum(body)) & 0x7f, 0xF7])


def sept(v, n):
    return bytes((v >> (7 * k)) & 0x7f for k in reversed(range(n)))


def unsept(b):
    v = 0
    for x in b:
        v = v << 7 | x
    return v


def pack(d):
    out = bytearray()
    for i in range(0, len(d), 7):
        g = d[i:i + 7]
        out.append(sum(((x >> 7) & 1) << k for k, x in enumerate(g)))
        out += bytes(x & 0x7f for x in g)
    return bytes(out)


def page_hash(img, page):
    s1 = s2 = 0
    for (w,) in struct.iter_unpack('>H', img[page * PAGE:(page + 1) * PAGE]):
        s1 = (s1 + w) & 0xffffffff
        s2 = (s2 + s1) & 0xffffffff
    return ((s2 << 16) | (s1 & 0xffff)) & 0xffffffff


def hashes(img):
    return [page_hash(img, p) for p in range(PAGES)]


def replies(lines):
    """[(command, payload)] from the module's DT1 replies (30 7F cc) in sysexio / xptrace output."""
    out = []
    for line in lines:
        m = re.search(r'F0 41 [0-9A-F]{2} 45 12 30 7F ([0-9A-F ]+?) F7', line.upper())
        if m:
            b = bytes.fromhex(m.group(1))
            if (0x30 + 0x7f + sum(b[:-1]) + b[-1]) & 0x7f == 0:
                out.append((b[0], b[1:-1]))
    return out


def status(payload):
    return dict(version=payload[0], error=payload[1], count=unsept(payload[2:5]), sum=unsept(payload[5:10]),
                used=unsept(payload[10:13]))


def module_hashes(rep, data=False):
    got = {}
    for cmd, p in rep:
        if cmd == HASH and len(p) == 1 + 16 * 5 and bool(p[0] & 32) == data:
            for k in range(16):
                got[(p[0] & 31) * 16 + k] = unsept(p[1 + 5 * k:6 + 5 * k])
    return got


def records(new, pages, base=None):
    """(offset, bytes) records that turn the pages into new's: word differences against base, or whole pages."""
    out = []
    for p in sorted(pages):
        lo, hi = p * PAGE, (p + 1) * PAGE
        if base is None:
            runs = [(lo, hi)]
        else:
            runs, start, last = [], None, None
            for o in range(lo, hi, 2):
                if new[o:o + 2] != base[o:o + 2]:
                    if start is not None and o - last > GAP:
                        runs.append((start, last))
                        start = None
                    start = o if start is None else start
                    last = o + 2
            if start is not None:
                runs.append((start, last))
        for s, e in runs:
            for o in range(s, e, MAXDATA):
                out.append((o, bytes(new[o:min(o + MAXDATA, e)])))
    return out


DEVICE = 'program'                  # --device data でデータ ROM (BEGIN に 1 を付け、HASH のブロックは 32 から)


def npages():
    return 512 if DEVICE == 'data' else PAGES


def size():
    return 0x200000 if DEVICE == 'data' else 0x100000


def stage_messages(recs):
    # BEGIN: 書き込む先 (0 プログラム ROM / 1 データ ROM) と全体の記録の数 (2026-12-19 から。0174 より後の開発版は転送中の画面の棒に使う、
    # それより前の書き込み部は 1 バイト目しか読まない)
    msgs = [dt1(BEGIN, bytes([1 if DEVICE == 'data' else 0]) + sept(len(recs), 3))] + [dt1(STORE, sept(o, 3) + pack(d)) for o, d in recs] + [dt1(STATUS)]
    total = sum(o + sum(d) for o, d in recs) & 0xffffffff
    return msgs, len(recs), total


def find_base(got):
    if DEVICE == 'data':
        paths_ = [os.path.join(paths.ROMS, 'sc8850_data.bin')] + sorted(glob.glob(os.path.join(ROOT, 'local', 'builds', 'xgdata', '*.bin')))
    else:
        paths_ = sorted(glob.glob(os.path.join(ROOT, 'local', 'builds', '**', 'R01678145*.bin'), recursive=True))
    for path in paths_:
        img = open(path, 'rb').read()
        if len(img) == size() and all(page_hash(img, p) == h for p, h in got.items()):
            return path, img
    return None, None


# --- the module through sysexio -------------------------------------------------------------------------------------

STAGE_LIMIT = 76000                 # bytes of records the module's staging area takes (80 KiB with headers)


def talk(msgs, listen=1.5, gap_ms=0):
    """Sends the messages (sysexio waits 50 ms after each, plus gap_ms) and returns the module's replies."""
    args = [SYSEXIO, PORT] + sum([[m.hex(' ')] + ([f'wait:{gap_ms}'] if gap_ms else []) for m in msgs], []) + [f'listen:{listen}']
    p = subprocess.run(args, capture_output=True, text=True)
    if p.returncode:
        raise RuntimeError(p.stdout + p.stderr)
    return replies(l for l in p.stdout.splitlines() if ' IN ' in l)


# 開発機 (中に USB ハブ、IC4 の RESET と GP0 の間にダイオード) では、再起動の後に SC-8850 がハブの下で認識されないことがあり、
# ハブごとつなぎ直すと必ず戻る (local/builds/build78/README.md)。tools/hwtest/usbhubreset.swift をパスワードなしの sudo で動かせる
# ようにしてあれば (置き場所は paths の hubreset、既定 /usr/local/libexec/usbhubreset)、答えないときに自動で使う
HUBRESET = paths.get('hubreset', '/usr/local/libexec/usbhubreset')


def hub_reset():
    """中のハブをつなぎ直させる。sudo の設定がなければ何もしない (False)"""
    if not os.path.exists(HUBRESET):
        return False
    p = subprocess.run(['sudo', '-n', HUBRESET, '--capture'], capture_output=True, text=True)
    return p.returncode == 0


def wait_module(tries=150, hub_after=15.0):
    """本体が 256 ページのハッシュに答えるまで待つ。hub_after 秒たっても答えなければ一度だけハブをつなぎ直させる"""
    t0, hub_done, got = time.time(), False, {}
    for _ in range(tries):
        got = read_hashes()
        if len(got) == PAGES:
            return got
        if not hub_done and time.time() - t0 > hub_after:
            hub_done = True
            if hub_reset():
                print('答えないので中のハブをつなぎ直させた')
                time.sleep(3)
    return got


def read_hashes(tries=1, data=False):
    got = {}
    n = 512 if data else PAGES
    for _ in range(tries):
        try:
        # one block at a time: 16 replies at once overflow the output (emulator: 8 of 16 at 10 ms, all at 100 ms)
            blocks = [32 + b for b in range(32)] if data else list(range(16))
            got = module_hashes(talk([dt1(HASH, bytes([b])) for b in blocks], listen=1.0, gap_ms=50), data)
        except RuntimeError:            # the USB ports come and go while the module reboots
            got = {}
        if len(got) == n:
            return got
        time.sleep(1)
    return got


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('mode', choices=['hash', 'send', 'recover'])
    ap.add_argument('image', nargs='?')
    ap.add_argument('--base', help='the image on the module (default: found from its hashes under local/builds/)')
    ap.add_argument('--dry-run', action='store_true')
    ap.add_argument('--device', choices=['program', 'data'], default='program')
    a = ap.parse_args()
    global DEVICE
    DEVICE = a.device
    data = DEVICE == 'data'
    NP = npages()
    if a.mode == 'recover':                 # 答えないときにハブをつなぎ直させて待つ
        print('成功' if hub_reset() and len(wait_module(tries=20, hub_after=1e9)) == PAGES else '失敗')
        return
    try:
        got = read_hashes(tries=3, data=data)   # a reply now and then gets lost: ask again
    except RuntimeError as e:
        sys.exit(str(e))
    if len(got) != NP:
        sys.exit(f'the module answered {len(got)} of {NP} page hashes: no USB writer on it (or not on USB / Part A'
                 + (', or no data-ROM writer: Build 0107 and later)' if data else ')'))
    path, base = (a.base, open(a.base, 'rb').read()) if a.base else find_base(got)
    print('on the module:', os.path.relpath(path, ROOT) if path else 'no build under local/builds/ matches')
    if not a.image:
        return
    new = open(a.image, 'rb').read()
    assert len(new) == size()
    diff = [p for p in range(NP) if got[p] != page_hash(new, p)]
    print(f'{len(diff)} pages differ from {a.image}:', ' '.join(f'{p * PAGE + (0xd00000 if data else 0x200000):x}' for p in diff))
    if a.mode == 'hash' or not diff:
        return
    if not data and not UF.present(new) and not a.dry_run:
        sys.exit(f'{a.image} has no USB writer: after it the module could only be updated over DIN. Not sent.')
    if base is not None and any(page_hash(base, p) != got[p] for p in diff):
        base = None
    recs = records(new, diff, base)
    blocks = sorted({o >> 16 for o, _ in recs})
    while len(blocks) > 1 and sum(len(d) + 16 for o, d in recs) > STAGE_LIMIT:
        blocks.pop()                    # the staging area holds 80 KiB: the other blocks go with the next send
        recs = [(o, d) for o, d in recs if o >> 16 in blocks]
    if len(blocks) < len({o >> 16 for o, _ in records(new, diff, base)}):
        print(f'the staging area cannot hold every difference: this time blocks {blocks} only; run send again for the rest')
    msgs, count, total = stage_messages(recs)
    nbytes = sum(len(d) for _, d in recs)
    print(f'{count} records, {nbytes} bytes ({"word differences" if base is not None else "whole pages"}), '
          f'blocks {sorted({o >> 16 for o, _ in recs})}')
    if a.dry_run:
        return
    t0 = time.time()
    try:
        st = [status(p) for c, p in talk(msgs) if c == STATUS]
    except RuntimeError as e:
        sys.exit(str(e))
    if not st or st[-1]['error'] or st[-1]['count'] != count or st[-1]['sum'] != total:
        sys.exit(f'staging failed: {st[-1] if st else "no STATUS reply"} (want count {count}, sum {total:#x}); nothing written')
    print(f'staged in {time.time() - t0:.1f} s; committing')
    talk([dt1(COMMIT, sept(count, 3) + sept(total, 5))], listen=0.5)
    # 2026-10-18 からの書き込み部は再起動しない: 画面に "* Update complete! *" と "Turn the power off and on again." を出して止まる
    # (ウォッチドッグの再起動ではサブ MCU が本当にはリセットされず、3〜4 割で USB が戻らないため、local/builds/build75/README.md)。
    # それより前の書き込み部は自分で再起動する。どちらも、本体が答えるようになるまで待ってから照合する
    time.sleep(3 + len({o >> 16 for o, _ in recs}))   # erase about 1 s a block
    print('書き込んだ。本体が答えるまで待つ (開発版は自分で再起動する。答えなければ recover)')
    after = wait_module()
    if data:                                # 本体が答えたら、データ ROM のページを読み直す
        after = read_hashes(tries=5, data=True)
    bad = [p for p in range(NP) if after.get(p) != page_hash(new, p)]
    if bad:
        sys.exit(f'after the update {len(bad)} pages differ (or did not answer): {bad[:16]}. '
                 'Power the module off and on, then run hash; send again, or the DIN updater if it does not start.')
    print(f'done in {time.time() - t0:.1f} s: all {NP} pages match')


if __name__ == '__main__':
    main()
