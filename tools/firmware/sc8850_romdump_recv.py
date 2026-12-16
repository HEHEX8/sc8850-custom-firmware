#!/usr/bin/env python3
"""ROM 吸い出し版のファーム (tools/custom/sc8850_romdump.py、命令 30 10) に ROM を読ませて受け取る。
内蔵ブート ROM (64 KiB、R01783490)、データ ROM (2 MiB、R01561945)、波形 ROM (32 MiB、並べ替え解除後の像
local/rom/stock/sc8850_wave.bin と同じ並び) を読み、メッセージごとの和と番号を確かめ、欠けたところを取り直し、
手元の像 (paths.ROMS) と照らす。プログラム ROM (ファーム自身) は純正アップデーターにあるので読まない。

    local/venv/bin/python tools/firmware/sc8850_romdump_recv.py probe                    (実機: 少しずつ読んで窓の形と待ちを確かめる)
    local/venv/bin/python tools/firmware/sc8850_romdump_recv.py dump boot|data|wave OUT.bin [--xp 0|1] [--delay D]
    local/venv/bin/python tools/firmware/sc8850_romdump_recv.py dump boot OUT.bin --emu IMAGE.bin [--limit N]   (エミュ、試験用)

実機は背面スイッチ USB、Part A。PC 側は local/bin/midistream (tools/hwtest/midistream.swift) を 1 つ起動したまま使う。
dump は途中で止めても OUT.bin.done (済んだ塊の番号) から続ける。
"""
import argparse
import json
import os
import subprocess
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
import paths  # noqa: E402
import sc8850_usbflash_send as H  # noqa: E402

ROOT = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..'))
MIDISTREAM = os.path.join(ROOT, 'local', 'bin', 'midistream')
CMD = 16
MSG = 256                   # 1 通の中身
CHUNK = 1024                # 1 回の命令で頼む通数 (256 KiB、波形は 1 MiB の中に収まる)。頼むたびの往復の待ちを減らす
WAVE = os.path.join(ROOT, 'local', 'rom', 'stock', 'sc8850_wave.bin')
# 対象: (src の種類, 大きさ, 照らす像)
TARGETS = {
    'boot': ('bus', 0x000000, 0x10000, os.path.join(paths.ROMS, 'sc8850_boot.bin')),
    'data': ('bus', 0xd00000, 0x200000, os.path.join(paths.ROMS, 'sc8850_data.bin')),
    'wave': ('wave', 0, 0x2000000, WAVE),
}


def request(src, a, n, delay=None):
    return H.dt1(CMD, bytes([src]) + H.sept(a, 5) + H.sept(n, 4) + (H.sept(delay, 2) if delay is not None else b''))


def unpack(p):
    out = bytearray()
    for i in range(0, len(p), 8):
        g = p[i + 1:i + 8]
        out += bytes(x | (((p[i] >> k) & 1) << 7) for k, x in enumerate(g))
    return bytes(out)


def parse(payloads, a=None):
    """({番号: 256 B}, 終わりの (k, e) か None)。和の合わないもの、頼んだ a と違うもの (前の依頼の遅れた返事) は捨てる"""
    got, end = {}, None
    for c, p in payloads:
        if c != CMD:
            continue
        if p[0] == 0x7f and len(p) == 6:
            end = (H.unsept(p[1:5]), p[5])
            continue
        if len(p) != 1 + 5 + 4 + 293 + 5 or (a is not None and H.unsept(p[1:6]) != a):
            continue
        d = unpack(p[10:303])
        if len(d) == MSG and sum(d) & 0xffffffff == H.unsept(p[303:308]):
            got[H.unsept(p[6:10])] = d
    return got, end


def wave_addr(off):
    """波形の像の位置 → (バンク << 10 | ページ)。4 MiB の ROM 8 個、バンク = 個 << 4 | MiB (実機で確認、2026-10-18。
    エミュも local/xptrace/xp_aperture_bank.patch で同じにした)"""
    cs, mib, page = off >> 22, (off >> 20) & 3, (off >> 10) & 0x3ff
    return (cs << 4 | mib) << 10 | page


class Hw:
    """実機: midistream を起動したまま命令を送り、返事を読む"""
    def __init__(self, port=H.PORT):
        self.p = subprocess.Popen([MIDISTREAM, port], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, bufsize=1)
        line = self.p.stdout.readline().strip()
        if line != 'READY':
            raise SystemExit('見つからない')
        os.set_blocking(self.p.stdout.fileno(), False)
        self.buf = ''

    def lines(self, timeout):
        t0 = time.time()
        while time.time() - t0 < timeout:
            try:
                s = os.read(self.p.stdout.fileno(), 1 << 20).decode()
            except BlockingIOError:
                s = ''
            if s:
                self.buf += s
                *done, self.buf = self.buf.split('\n')
                for l in done:
                    t0 = time.time()
                    yield l
            else:
                time.sleep(0.005)

    def run(self, msg, timeout=2.0):
        """命令 1 つ: 終わりのメッセージか、timeout 秒何も来なくなるまでの返事"""
        self.p.stdin.write(msg.hex() + '\n')
        self.p.stdin.flush()
        out = []
        for l in self.lines(timeout):
            if not l.startswith('IN '):
                continue
            h = l[3:]
            r = H.replies([' '.join(h[i:i + 2] for i in range(0, len(h), 2))])
            out += r
            if r and r[0][0] == CMD and r[0][1][:1] == b'\x7f':
                break
        return parse(out, H.unsept(msg[9:14]))

    def close(self):
        try:
            self.p.stdin.write('q\n')
            self.p.stdin.flush()
        except BrokenPipeError:
            pass
        self.p.wait(timeout=5)


class Emu:
    """エミュ: 命令ごとに起動から流す (遅い、試験用)"""
    def __init__(self, image):
        import sc8850_bench as B
        self.roms = B.emu_roms(image)

    def run(self, msg, timeout=None):
        import xp_probe as X
        n = H.unsept(msg[14:18]) if len(msg) > 18 else 1
        lines = ['wait 320000', f'midip 0 {msg.hex(" ")}', f'wait {8000 + 800 * n}', 'midiout']
        tr = os.path.join(os.path.dirname(self.roms), 'xp.trace')
        subprocess.run([X.DRIVER, self.roms, X.WAVE, tr], input='\n'.join(lines) + '\n', text=True, capture_output=True)
        return parse(H.replies(l for l in open(tr) if l.startswith('MU')), H.unsept(msg[9:14]))

    def close(self):
        pass


def fetch_bus(link, addr, nbytes):
    """バスの nbytes (256 の倍数) を addr から。番号 i は addr + 256 i"""
    n = nbytes // MSG
    have = {}
    todo = [(0, n)]
    for _ in range(4):
        for lo, hi in todo:
            got, _ = link.run(request(0, addr + lo * MSG, hi - lo))
            have.update({lo + i: d for i, d in got.items() if 0 <= i < hi - lo})
        todo = runs([i for i in range(n) if i not in have])
        if not todo:
            return b''.join(have[i] for i in range(n))
    return None


def fetch_wave(link, xp, off, nbytes, delay=None):
    """波形の像の off から nbytes (1 KiB の倍数、同じ MiB の中)。番号 i はページ + i / 4 の (i % 4) x 256 B"""
    n = nbytes // MSG
    a = wave_addr(off)
    have = {}
    todo = [(0, n)]
    for _ in range(4):
        for lo, hi in todo:
            lo4 = lo - lo % 4            # 頼むのはページの頭から
            got, _ = link.run(request(1 + xp, a + lo4 // 4, hi - lo4, delay))
            have.update({lo4 + i: d for i, d in got.items() if lo <= lo4 + i < hi})
        todo = runs([i for i in range(n) if i not in have])
        if not todo:
            return b''.join(have[i] for i in range(n))
    return None


def runs(idx):
    out = []
    for i in idx:
        if out and out[-1][1] == i:
            out[-1] = (out[-1][0], i + 1)
        else:
            out.append((i, i + 1))
    return out


def dump(link, target, out, xp=0, delay=None, limit=None):
    kind, addr, size, ref = TARGETS[target]
    if limit:
        size = min(size, limit)
    step = CHUNK * MSG
    done_path = out + '.done'
    done = set(json.load(open(done_path))) if os.path.exists(done_path) and os.path.exists(out) else set()
    if not os.path.exists(out) or os.path.getsize(out) != size:
        open(out, 'wb').write(b'\xff' * size)
    f = open(out, 'r+b')
    t0 = time.time()
    for k in range(0, size, step):
        if k // step in done:
            continue
        m = min(step, size - k)
        b = fetch_bus(link, addr + k, m) if kind == 'bus' else fetch_wave(link, xp, k, m, delay)
        if b is None:
            json.dump(sorted(done), open(done_path, 'w'))
            raise SystemExit(f'失敗 {k:#x}')
        f.seek(k)
        f.write(b)
        done.add(k // step)
        if (k + step) % 0x100000 == 0 or k + step >= size:
            json.dump(sorted(done), open(done_path, 'w'))
            print(f'{(k + step) >> 10} KiB {time.time() - t0:.0f} s', flush=True)
    f.close()
    os.remove(done_path)
    img = open(out, 'rb').read()
    if os.path.exists(ref):
        r = open(ref, 'rb').read()[:size]
        diff = sum(1 for x, y in zip(img, r) if x != y)
        print('一致' if diff == 0 else f'不一致 {diff} B')
    else:
        print('成功')


def probe(link):
    """実機で少しずつ: バスの 2 か所、XP0 / XP1 の波形の窓を待ち 0 / 8 / 64 で、手元の像のどこに当たるか"""
    boot = open(TARGETS['boot'][3], 'rb').read()
    data = open(TARGETS['data'][3], 'rb').read()
    wave = open(WAVE, 'rb').read()
    for name, a, ref in (('boot', 0, boot[:1024]), ('data', 0xd00000, data[:1024])):
        b = fetch_bus(link, a, 1024)
        print(name, 'なし' if b is None else '一致' if b == ref else '不一致 ' + b[:16].hex())
    index = {}
    for off in range(0, len(wave), 1024):     # 1 KiB の塊の頭 16 B → 位置 (どこに当たるかを見る)
        index.setdefault(wave[off:off + 16], off)
    for xp in (0, 1):
        for delay in (0, 8, 64):
            for off in (0x000400, 0x0d1c00, 0x5a0000 + 0x2400, 0x1f00000 + 0x8000):
                b = fetch_wave(link, xp, off, 1024, delay)
                if b is None:
                    print(f'xp{xp} d{delay} {off:#x} なし')
                    continue
                at = index.get(b[:16])
                same = b == wave[off:off + 1024]
                swap = bytes(b[i ^ 1] for i in range(len(b))) == wave[off:off + 1024]
                print(f'xp{xp} d{delay} {off:#x}', '一致' if same else '上下逆で一致' if swap else
                      f'不一致 (像の {at:#x} の頭と同じ)' if at is not None else '不一致 ' + b[:16].hex())


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('mode', choices=['probe', 'dump'])
    ap.add_argument('target', nargs='?', choices=list(TARGETS))
    ap.add_argument('out', nargs='?')
    ap.add_argument('--xp', type=int, default=0, choices=[0, 1])
    ap.add_argument('--delay', type=int)
    ap.add_argument('--emu', metavar='IMAGE', help='エミュで (吸い出し版の像)')
    ap.add_argument('--limit', type=lambda s: int(s, 0), help='先頭のこれだけ (試験用)')
    a = ap.parse_args()
    link = Emu(a.emu) if a.emu else Hw()
    try:
        if a.mode == 'probe':
            probe(link)
        else:
            assert a.target and a.out
            dump(link, a.target, a.out, a.xp, a.delay, a.limit)
    finally:
        link.close()


if __name__ == '__main__':
    main()
