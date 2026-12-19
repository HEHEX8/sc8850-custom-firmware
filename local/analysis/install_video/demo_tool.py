#!/usr/bin/env python3
"""導入の動画のために、配布の道具 (Python 版) を純正の本体からの流れで動かす (本体と MIDI は差し替え、2026-12-16)。

    python3 local/analysis/install_video/demo_tool.py 道具.py 速さ

- 道具の文・進み具合・確かめはそのまま動かす。本体を調べる処理、MIDI の出入り、Roland からの取得、
  ROM の吸い出しの中身、データ ROM の書き換えの送り先だけを差し替える
- 時計は仮想: time.sleep(x) は仮想の時計を x 進め、実際には x / 速さ だけ待つ。進み具合の「残り 約 …」は本物の見積もりのまま
- 本体の状態: 1 回目は純正 (USB で見えるが書き込み部が答えない)、DIN で書いたあとは G0007 (データ ROM は純正)
- 吸い出しの中身は local/rom/stock の ROM (本物と同じ速さの見積もりで進む: 内蔵 ROM 約 2 秒、データ ROM 約 27 秒、波形 ROM 約 7 分 38 秒)
"""
import hashlib
import importlib.util
import io
import os
import sys
import time
import urllib.request

R = os.path.abspath(os.path.join(os.path.dirname(__file__), '../../..'))
tool, SPEED = sys.argv[1], float(sys.argv[2])

# ---- 仮想の時計 ----
_real_sleep, _real_mono = time.sleep, time.monotonic
V = {'t': _real_mono()}


def vsleep(x):
    if x > 0:
        V['t'] += x
        _real_sleep(x / SPEED)


time.sleep = vsleep
time.monotonic = lambda: V['t']

spec = importlib.util.spec_from_file_location('tool', tool)
t = importlib.util.module_from_spec(spec)
spec.loader.exec_module(t)


# ---- Roland からの取得: 手元の SC8850_MIDI.exe を返す (少し待つ) ----
class Resp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def urlopen(url, timeout=None):
    vsleep(2.5 * SPEED / 4)
    return Resp(open(os.path.join(R, 'local/firmware/stock_updater_sfx/SC8850_MIDI.exe'), 'rb').read())


urllib.request.urlopen = urlopen


# ---- MIDI ----
class FakeMidi:
    def outputs(self):
        return ['USB MIDI Interface', 'SC-8850 Part A', 'SC-8850 Part B']

    def inputs(self):
        return ['USB MIDI Interface', 'SC-8850 Part A', 'SC-8850 Part B']

    def open_out(self, i):
        pass

    def open_in(self, i):
        pass

    def send(self, m):
        pass

    def take(self):
        return []

    def close(self):
        pass


t.midi = lambda: FakeMidi()
t.module_ports = lambda m, want=None: (1, [1])

# ---- 本体の状態 ----
STATE = {'n': 0}


def probe(port):
    vsleep(1.5)
    STATE['n'] += 1
    if STATE['n'] == 1:                                # 純正: USB-MIDI では見えるが、書き込み部は答えない
        return dict(found=True, ours=False, ver=None, build=None, data=None)
    return dict(found=True, ours=True, ver=0x113A, build=0x0007, data=(0x0112, 0x0028))


t.probe = probe

# ---- 吸い出し: 中身は手元の純正の ROM、速さは実機の見積もり ----
ROMS = {0x000000: 'sc8850_boot.bin', 0xd00000: 'sc8850_data.bin'}
RATE = {0: 2 * 1024 * 1024 / 27.0, 1: 32 * 1024 * 1024 / 458.0}   # バイト / 秒 (実機: データ ROM 0:27、波形 ROM 7:38)
CACHE = {}


def rom(name):
    if name not in CACHE:
        CACHE[name] = open(os.path.join(R, 'local/rom/stock', name), 'rb').read()
    return CACHE[name]


def dump_chunk(m, src, addr, size, patience=60.0):
    n = size // t.DUMP_MSG
    if src == 0:
        base = 0xd00000 if addr >= 0xd00000 else 0
        data = rom(ROMS[base])[addr - base:addr - base + size]
        rate = RATE[0] if base else 32 * 1024.0
    else:
        data = rom('sc8850_wave.bin')[addr:addr + size]
        rate = RATE[1]
    step = 16                                        # 16 通 (4 KiB) ごとに描く
    for k in range(0, n, step):
        vsleep(min(step, n - k) * t.DUMP_MSG / rate)
        t.progress(t.PROG['done'] + min(n, k + step))
    t.PROG['done'] += n
    t.progress(t.PROG['done'], True)
    return data


t.dump_chunk = dump_chunk
t.dump_ask = lambda m, src, a, n, timeout=3.0, on_got=None: {0: bytes(256)}
t.data_version = lambda m: (0x0112, 0x0028)


# ---- データ ROM の書き換え: 送る通の数と表示は道具と同じ、送り先だけ差し替え ----
def data_write(path, port=None):
    old = open(path, 'rb').read()
    new = t.data_apply(old)
    assert hashlib.sha256(new).hexdigest() == t.DATA_RESULT_SHA256
    recs = t.data_records(old, new)
    vsleep(1.2)                                      # 512 ページのハッシュを読む
    n = len(recs) + 1
    for k in range(n):
        vsleep(t.W_GAP_S)
        if k % 10 == 9 or k + 1 == n:
            t.bar_line((k + 1) * 100 // n, f'送っています  {k + 1} / {n} 通')
    vsleep(0.5)
    if t.PROG['line']:
        print()
        t.PROG['line'] = False
    t.ui_enter('本体の画面に「* Update complete! *」が出たら、電源を入れ直してください。立ち上がったら')
    vsleep(6.0)
    return True


t.data_write = data_write

sys.argv = [tool]
t.main()
