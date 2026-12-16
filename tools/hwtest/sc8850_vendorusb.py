#!/usr/bin/env python3
"""純正の SC-8850 (USB が Roland 独自の Vendor の顔、専用ドライバーが要る) へ、ドライバーなしで USB の MIDI を送る (2026-10-21)。
純正のサブ MCU は口 2 番 (クラス FF / 00 / FF) の代替 0 に bulk の送り 0x01・受け 0x81 を持ち、中身は標準の USB-MIDI と同じ
4 バイトの包み {ケーブル << 4 | CIN, 3 バイト} (Linux の snd-usb-audio は QUIRK_MIDI_FIXED_ENDPOINT で扱う。ケーブル 0-3 = Part A-D、
4 / 5 = MIDI 1 / 2、tools/custom/sc8850_usbmidi.py)。macOS ではこの口にドライバーがつかないので、libusb (Homebrew) で直接開ける。
SD-90 の ~/Documents/Claude/SD90_Analysis/tools/sd90_usbsend.py と同じ作り。改造版 (クラス準拠の顔) には口 2 番がないので使えない。

    local/venv/bin/python tools/hwtest/sc8850_vendorusb.py info
    local/venv/bin/python tools/hwtest/sc8850_vendorusb.py send [--cable 0] "f0 7e 10 06 01 f7" "wait:500" "90 3c 64" ... [listen:1.0]
    local/venv/bin/python tools/hwtest/sc8850_vendorusb.py play FILE.mid      (トラックの FF 21 のポート n をケーブル n へ、同じ時刻はまとめて 1 回で)
"""
import argparse
import ctypes as C
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
import smf_to_xptrace as SMF  # noqa: E402

VID, PID = 0x0582, 0x0003
IFACE, ALT, EP_OUT, EP_IN = 2, 0, 0x01, 0x81
MAXP = 64
LIB = '/opt/homebrew/lib/libusb-1.0.dylib'


def packets(msg, cable=0):
    """MIDI の 1 通を USB-MIDI の 4 バイトの包みの並びにする"""
    hi = cable << 4
    if msg[0] == 0xF0:
        out, i = bytearray(), 0
        while i < len(msg):
            part = msg[i:i + 3]
            if i + 3 < len(msg):
                out += bytes([hi | 0x4]) + part
            else:
                out += bytes([hi | (0x4 + len(part))]) + part + bytes(3 - len(part))
            i += 3
        return bytes(out)
    st = msg[0] >> 4
    return bytes([hi | st]) + msg + bytes(3 - len(msg))


class Usb:
    def __init__(self):
        self.l = L = C.CDLL(LIB)
        L.libusb_open_device_with_vid_pid.restype = C.c_void_p
        L.libusb_open_device_with_vid_pid.argtypes = [C.c_void_p, C.c_uint16, C.c_uint16]
        L.libusb_bulk_transfer.argtypes = [C.c_void_p, C.c_ubyte, C.c_void_p, C.c_int, C.POINTER(C.c_int), C.c_uint]
        L.libusb_set_configuration.argtypes = [C.c_void_p, C.c_int]
        L.libusb_claim_interface.argtypes = [C.c_void_p, C.c_int]
        L.libusb_release_interface.argtypes = [C.c_void_p, C.c_int]
        L.libusb_set_interface_alt_setting.argtypes = [C.c_void_p, C.c_int, C.c_int]
        L.libusb_close.argtypes = [C.c_void_p]
        L.libusb_error_name.restype = C.c_char_p
        self.ctx = C.c_void_p()
        self.check(L.libusb_init(C.byref(self.ctx)), 'init')
        self.h = L.libusb_open_device_with_vid_pid(self.ctx, VID, PID)
        if not self.h:
            sys.exit('見つからない')
        r = L.libusb_set_configuration(self.h, 1)
        if r not in (0, -6):
            print('構成を選べなかった:', L.libusb_error_name(r).decode(), '(続ける)')
        self.check(L.libusb_claim_interface(self.h, IFACE), '口 2 を使う (改造版には口 2 がない)')
        self.check(L.libusb_set_interface_alt_setting(self.h, IFACE, ALT), f'代替 {ALT}')

    def check(self, r, what):
        if r < 0:
            sys.exit(f'失敗: {what}: {self.l.libusb_error_name(r).decode()}')

    def send(self, data):
        p = 0
        while p < len(data):
            chunk = data[p:p + MAXP]
            buf = C.create_string_buffer(bytes(chunk), len(chunk))
            n = C.c_int()
            self.check(self.l.libusb_bulk_transfer(self.h, EP_OUT, buf, len(chunk), C.byref(n), 2000), '送る')
            p += len(chunk)

    def recv(self, secs):
        """secs のあいだ受けた包み (CIN 0 の詰め物は捨てる) を MIDI のバイト列にまとめて返す"""
        out, end = bytearray(), time.monotonic() + secs
        buf = C.create_string_buffer(MAXP)
        n = C.c_int()
        while time.monotonic() < end:
            r = self.l.libusb_bulk_transfer(self.h, EP_IN, buf, MAXP, C.byref(n), 100)
            if r == 0:
                b = buf.raw[:n.value]
                for i in range(0, len(b) - 3, 4):
                    cin = b[i] & 15
                    k = {0x4: 3, 0x5: 1, 0x6: 2, 0x7: 3, 0x8: 3, 0x9: 3, 0xa: 3, 0xb: 3, 0xc: 2, 0xd: 2, 0xe: 3, 0xf: 1}.get(cin, 0)
                    out += b[i + 1:i + 1 + k]
        return bytes(out)

    def close(self):
        self.l.libusb_release_interface(self.h, IFACE)
        self.l.libusb_close(self.h)


def info():
    u = Usb()
    print('成功')
    u.close()


def send(a):
    u = Usb()
    for m in a.msgs:
        if m.startswith('wait:'):
            time.sleep(int(m[5:]) / 1000)
        elif m.startswith('listen:'):
            print(u.recv(float(m[7:])).hex(' '))
        else:
            u.send(packets(bytes.fromhex(m), a.cable))
    u.close()


def play(a):
    evs, tempos, div = SMF.events(a.mid)
    tmap = sorted(tempos) or [(0, 500000)]          # テンポの表 [(tick, µs / 4 分音符)] をたどって秒に
    if tmap[0][0] != 0:
        tmap.insert(0, (0, 500000))
    starts, acc = [], 0.0
    for k, (tk, us) in enumerate(tmap):
        if k:
            acc += (tk - tmap[k - 1][0]) * tmap[k - 1][1] / 1e6 / div
        starts.append(acc)

    def sec(t):
        k = max(i for i, (tk, _) in enumerate(tmap) if tk <= t)
        return starts[k] + (t - tmap[k][0]) * tmap[k][1] / 1e6 / div
    groups = []
    for t, b, port in evs:                         # 同じ時刻はまとめて 1 回の bulk で (CoreMIDI と同じく塊が一度に届く)
        if groups and groups[-1][0] == t:
            groups[-1][1].extend(packets(b, min(port, 3)))
        else:
            groups.append((t, bytearray(packets(b, min(port, 3)))))
    u = Usb()
    t0 = time.monotonic()
    for t, data in groups:
        w = t0 + sec(t) - time.monotonic()
        if w > 0:
            time.sleep(w)
        u.send(bytes(data))
    u.close()


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest='cmd', required=True)
    sub.add_parser('info')
    s = sub.add_parser('send')
    s.add_argument('--cable', type=int, default=0)
    s.add_argument('msgs', nargs='+')
    p = sub.add_parser('play')
    p.add_argument('mid')
    a = ap.parse_args()
    {'info': lambda a: info(), 'send': send, 'play': play}[a.cmd](a)


if __name__ == '__main__':
    main()
