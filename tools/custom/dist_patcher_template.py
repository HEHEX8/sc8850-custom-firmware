#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""SC-8850 改造ファームウェア @NAME@ を、Roland 純正のプログラム・アップデーターから作る道具。

Roland の配布の SC8850_MIDI.exe (LHA の自己解凍、開かずにそのまま読む) か、それを解いたフォルダー (erase.mid と
p0000.mid 〜 p0015.mid、2000/11/28 版) を読み、プログラム・フラッシュの像 (1 MiB) に戻し、純正であることを SHA-256 で
確かめてから差分を当て、改造版の MIDI アップデーターを書き出す。
この道具の中には純正のプログラムは入っていない (差分は「純正の像の別の場所からの写し」と「新しいバイト」だけ)。

    python3 @SCRIPT@                                  (本体の状態を見て、書き込み・更新・ROM の吸い出し・データ ROM の書き換えを順に進める。
                                                       純正のアップデーター SC8850_MIDI.exe がなければ Roland の配布元から取得する)
    python3 @SCRIPT@ SC8850_MIDI.exe か純正のフォルダー [出力フォルダー] [--skip-ff] [--bin]   (改造版のアップデーターだけを作る)
    python3 @SCRIPT@ SC8850_MIDI.exe か純正のフォルダー [出力フォルダー] [--skip-ff] [--bin]

  --skip-ff  中身がすべて FF のメッセージを省く (約 8 分、省かないと約 10 分)
  --bin      改造版の像 (R01678145_@NAME_LOWER@.bin) も書き出す

    python3 @SCRIPT@ --ports                          (MIDI の出力ポートの一覧)
    python3 @SCRIPT@ --din PORT [--skip-ff]           (作った改造版を、MIDI 出力ポート PORT (番号か名前の一部) から DIN で本体へ流す。
                                                       本体は [F2][EDIT][EXIT][MUTE] を押したまま電源、背面スイッチ MIDI、MIDI IN 2)
    python3 @SCRIPT@ --dump [DIR] [--port NAME]       (この改造版が入った本体から USB で ROM を吸い出し、DIR (省くと SC8850_ROM) に
                                                       sc8850_boot.bin・sc8850_data.bin・sc8850_wave.bin (XP から見た並び) を書く。
                                                       隣に純正があれば sc8850_program.bin も (吸い出しではなく更新データから))
    python3 @SCRIPT@ --data [FILE] [--port NAME]      (吸い出したデータ ROM (FILE、省くと SC8850_ROM/sc8850_data.bin、純正であること) に
                                                       差分を当て、この改造版が入った本体のデータ ROM へ USB で書く。書いたら電源を入れ直す)
    python3 @SCRIPT@ --usb [--port NAME]              (同じ系統の改造版 (G0004 以降の汎用版、開発版) が入った本体のプログラム ROM へ、
                                                       USB で違う所だけを書く。書いたら電源を入れ直す)
Python 3.6 以降、標準ライブラリだけで動く。書き込みの手順は同梱の README を参照。
"""
import argparse
import base64
import glob
import hashlib
import os
import re
import struct
import sys
import time
import zlib

NAME = '@NAME@'
STOCK_SHA256 = '@STOCK_SHA256@'
RESULT_SHA256 = '@RESULT_SHA256@'
SIZE = 0x100000
BASE = 0x200000                     # プログラム・フラッシュのバス番地
PATCH = '''
@PATCH@
'''
DATA_STOCK_SHA256 = '@SHA_DATA@'                    # 純正のデータ ROM (吸い出しの照合と同じ値)
DATA_RESULT_SHA256 = '@DATA_RESULT_SHA256@'
DATA_PATCH = '''
@DATA_PATCH@
'''


# ---- LHA (-lh0- / -lh5-、見出し level 0〜2) の展開: 純正の配布の自己解凍ファイルを開かずに読む --------------------------
DICBIT, NC, NT, NP, CBIT, TBIT, PBIT = 13, 510, 19, 14, 9, 5, 4


def crc16(d):
    c = 0
    for x in d:
        c ^= x
        for _ in range(8):
            c = (c >> 1) ^ 0xa001 if c & 1 else c >> 1
    return c


class Bits:
    def __init__(self, d):
        self.d, self.p, self.buf, self.n = d, 0, 0, 0

    def peek(self, k):
        while self.n < k:
            self.buf = (self.buf << 8) | (self.d[self.p] if self.p < len(self.d) else 0)
            self.p += 1
            self.n += 8
        return (self.buf >> (self.n - k)) & ((1 << k) - 1)

    def get(self, k):
        if k == 0:
            return 0
        v = self.peek(k)
        self.n -= k
        self.buf &= (1 << self.n) - 1
        return v


class Huff:
    """符号長から作る正準ハフマン (LHA の make_table と同じ割り当て)。長さ 0 の 1 記号だけのときは 0 ビットで返す"""

    def __init__(self, lens, single=None):
        self.single = single
        if single is not None:
            return
        self.count = [0] * 17
        for l in lens:
            self.count[l] += 1
        self.count[0] = 0
        self.syms = [s for l in range(1, 17) for s, x in enumerate(lens) if x == l]

    def decode(self, b):
        if self.single is not None:
            return self.single
        code = first = idx = 0
        for l in range(1, 17):
            code |= b.get(1)
            c = self.count[l]
            if code - first < c:
                return self.syms[idx + code - first]
            idx += c
            first = (first + c) << 1
            code <<= 1
        raise ValueError('壊れた符号')


def read_pt(b, nn, nbit, special):
    n = b.get(nbit)
    if n == 0:
        return Huff(None, b.get(nbit))
    lens, i = [0] * nn, 0
    while i < n:
        c = b.peek(3)
        if c == 7:
            b.get(3)
            while b.get(1):
                c += 1
        else:
            b.get(3)
        lens[i] = c
        i += 1
        if i == special:
            for _ in range(b.get(2)):
                lens[i] = 0
                i += 1
    return Huff(lens)


def read_c(b, pt):
    n = b.get(CBIT)
    if n == 0:
        return Huff(None, b.get(CBIT))
    lens, i = [0] * NC, 0
    while i < n:
        c = pt.decode(b)
        if c <= 2:
            k = 1 if c == 0 else b.get(4) + 3 if c == 1 else b.get(CBIT) + 20
            for _ in range(k):
                lens[i] = 0
                i += 1
        else:
            lens[i] = c - 2
            i += 1
    return Huff(lens)


def lh5(data, size):
    b, out, left = Bits(data), bytearray(), 0
    while len(out) < size:
        if left == 0:
            left = b.get(16)
            pt = read_pt(b, NT, TBIT, 3)
            ch = read_c(b, pt)
            pp = read_pt(b, NP, PBIT, -1)
        left -= 1
        c = ch.decode(b)
        if c < 256:
            out.append(c)
        else:
            n = c - 253
            j = pp.decode(b)
            if j:
                j = (1 << (j - 1)) + b.get(j - 1)
            s = len(out) - j - 1
            for k in range(n):
                out.append(out[s + k])
    return bytes(out[:size])


def entries(d):
    """自己解凍の頭を飛ばして LHA の各ファイル (名前, 中身) を返す"""
    p = 0
    while True:
        p = d.find(b'-lh', p)
        if p < 2:
            raise ValueError('LHA の書庫が見つからない')
        if d[p + 4:p + 5] == b'-' and d[p + 18] in (0, 1, 2):
            break
        p += 1
    p -= 2
    out = []
    while p < len(d) and d[p]:
        lvl = d[p + 20]
        method = d[p + 2:p + 7]
        cs, size = struct.unpack('<II', d[p + 7:p + 15])
        if lvl == 2:
            hs = struct.unpack('<H', d[p:p + 2])[0]
            crc = struct.unpack('<H', d[p + 21:p + 23])[0]
            q, name = p + 24, b''
            while True:
                n = struct.unpack('<H', d[q:q + 2])[0]
                if not n:
                    break
                if d[q + 2] == 1:
                    name = d[q + 3:q + n]
                q += n
            body = p + hs
        else:
            hs = d[p] + 2
            nl = d[p + 21]
            name = d[p + 22:p + 22 + nl]
            crc = struct.unpack('<H', d[p + 22 + nl:p + 24 + nl])[0]
            body = p + hs
            if lvl == 1:
                q = body - 2
                while True:
                    n = struct.unpack('<H', d[q:q + 2])[0]
                    if not n:
                        break
                    if d[q + 2] == 1:
                        name = d[q + 3:q + n]
                    q += n
                    cs -= n
                body = q + 2
        raw = d[body:body + cs]
        data = raw if method == b'-lh0-' else lh5(raw, size) if method == b'-lh5-' else None
        if data is None:
            raise ValueError(f'対応していない方式 {method}')
        if crc16(data) != crc:
            raise ValueError(f'{name} の CRC が合わない')
        out.append((name.decode('latin-1'), data))
        p = body + cs
    return out


# ---- SMF と純正アップデーターの読み込み ----------------------------------------------------------------------
def vlq_read(b, q):
    v = 0
    while True:
        x = b[q]
        q += 1
        v = (v << 7) | (x & 0x7f)
        if not x & 0x80:
            return v, q


def sysex_messages(path, d):
    """SMF の中の SysEx (F0 ... F7) をすべて返す"""
    if d[:4] != b'MThd':
        raise ValueError(f'{path}: SMF ではない')
    ntr = struct.unpack('>H', d[10:12])[0]
    p, out = 8 + struct.unpack('>I', d[4:8])[0], []
    for _ in range(ntr):
        if d[p:p + 4] != b'MTrk':
            raise ValueError(f'{path}: トラックが壊れている')
        n = struct.unpack('>I', d[p + 4:p + 8])[0]
        b, q, rs = d[p + 8:p + 8 + n], 0, 0
        p += 8 + n
        while q < len(b):
            _, q = vlq_read(b, q)
            s = b[q]
            if s == 0xff:
                typ = b[q + 1]
                n2, q = vlq_read(b, q + 2)
                q += n2
                if typ == 0x2f:
                    break
            elif s in (0xf0, 0xf7):
                n2, q2 = vlq_read(b, q + 1)
                if s == 0xf0:
                    out.append(b'\xf0' + b[q2:q2 + n2])
                q = q2 + n2
            else:
                if s & 0x80:
                    rs, q = s, q + 1
                q += 1 if rs & 0xf0 in (0xc0, 0xd0) else 2
    return out


def unpack(b):
    out = bytearray()
    for i in range(0, len(b), 8):
        h = b[i]
        for k, x in enumerate(b[i + 1:i + 8]):
            out.append(x | (((h >> k) & 1) << 7))
    return bytes(out)


def archive_files(path, strict=False):
    """自己解凍ファイル (LHA) の中の pNNNN.mid {名前: 中身}。LHA でなければ None。strict なら、壊れた書庫は失敗にする"""
    d = open(path, 'rb').read()
    try:
        files = {os.path.basename(n.replace('\\', '/')).lower(): x for n, x in entries(d)}
    except (ValueError, IndexError, struct.error) as e:
        if strict and 'LHA の書庫が見つからない' not in str(e):
            raise SystemExit('書庫が壊れています')
        return None
    return files if 'p0000.mid' in files else None


def serial_ok(s):
    """純正のアップデーター (2000/11/28) の説明書の対象のシリアル No. (* は英数字 1 文字):
    *M91495〜*M99999、*N*****、*O00100〜*O09031。この範囲の外の本体には使わない
    (http://static.roland.com/support_archive/jp/SC-8850_1811948_readme_jp.html)"""
    if len(s) != 7 or not s[2:].isdigit():
        return False
    c, v = s[1].upper(), int(s[2:])
    return (c == 'M' and v >= 91495) or c == 'N' or (c == 'O' and 100 <= v <= 9031)


def version_ok(ver, build):
    """本体のプログラム ROM の今の版が、差分の元の公式アップデーター (2000/11/28) か汎用版か。
    [F3] + PART [◀] + [DEC] を押したまま電源を入れると出る画面の Version 0113 / Build 0029。
    安全のための確かめなので、シリアル No. の答えにかかわらず、違えば書き込まない (ユーザーの指示、2026-12-16)"""
    v, b = ver.strip().upper(), build.strip()
    if v in ('0113', '113') and b in ('0029', '29'):       # 純正
        return True
    return v == '113A' and b.isdigit() and 1 <= int(b) <= int(NAME[1:])      # 汎用版 G0001〜この版 (DIN で入れ替える。上限は版の名前から、2026-12-19)


def version_newer(ver, build):
    """本体のプログラム ROM が、この道具より新しい汎用版か (書き戻すかを聞く、2026-12-19 ユーザーの指示)"""
    v, b = ver.strip().upper(), build.strip()
    return v == '113A' and b.isdigit() and len(b) <= 4 and int(b) > int(NAME[1:])


class Cancelled(Exception):
    """書き込まずに止めた (シリアル No. が対象の外で続けなかった、または純正の版が違った)"""


class NotFound(Exception):
    pass


def find_archive(folder, me):
    """フォルダーの中の純正の自己解凍ファイル (SC8850_MIDI.exe を先に、ほかの .exe も中身を見る)"""
    exes = sorted(glob.glob(os.path.join(folder, '*.[eE][xX][eE]')), key=lambda f: os.path.basename(f).lower() != 'sc8850_midi.exe')
    for f in exes:
        if os.path.abspath(f) != os.path.abspath(me) and os.path.getsize(f) < 16 << 20 and archive_files(f):
            return f
    return None


def find_input(folder, me):
    """フォルダーの中を探す: 自己解凍ファイル、解いた p0000.mid、1 段下のフォルダー (自己解凍ファイルを実行すると SC8850_MIDI/ に出る) の同じもの"""
    for sub in [folder] + sorted(glob.glob(os.path.join(folder, '*', ''))):
        f = find_archive(sub, me)
        if f:
            return f
        if glob.glob(os.path.join(sub, '[pP]0000.[mM][iI][dD]')):
            return sub
    return None


STOCK_URL = 'http://lib.roland.co.jp/support/jp/downloads/res/1811948/SC8850_MIDI.exe'      # Roland の配布 (同封はしない)
STOCK_SFX_SIZE = 435023
STOCK_SFX_SHA256 = 'd12cc7ef71a00b0bde8e532ef6faa7b532bae57a40c3e75b3e976b7fbcba0a6b'


def fetch_stock(folder):
    """純正のアップデーターが見つからないとき: Roland の配布元から取ってきて folder/SC8850_MIDI.exe に置く。
    大きさと SHA-256 で純正と確かめ、違えば置かない。置いた場所を返す"""
    ui_info('純正のアップデーター (SC8850_MIDI.exe) がないので、Roland の配布元から取得します')
    ui_info(STOCK_URL, dim=True)
    import urllib.request
    try:
        with urllib.request.urlopen(STOCK_URL, timeout=60) as r:
            data = r.read(STOCK_SFX_SIZE + 1)
    except Exception:
        raise SystemExit('純正のアップデーターを取得できませんでした (ネットワークを確かめてください)')
    if len(data) != STOCK_SFX_SIZE or hashlib.sha256(data).hexdigest() != STOCK_SFX_SHA256:
        raise SystemExit('取得したファイルが純正のアップデーターと違うため、置きませんでした')
    path = os.path.join(folder, 'SC8850_MIDI.exe')
    with open(path, 'wb') as f:
        f.write(data)
    ui_ok(f'取得しました (SC8850_MIDI.exe、{len(data):,} バイト)')
    return path


def stock_files(path):
    """{pNNNN.mid: 中身} を、自己解凍ファイル・.mid・フォルダーのどれからでも"""
    if os.path.isfile(path) and not path.lower().endswith('.mid'):
        files = archive_files(path, strict=True)
        if files is None:
            raise NotFound(path)
        return files
    folder = os.path.dirname(path) if os.path.isfile(path) else path
    files = sorted(glob.glob(os.path.join(folder, '[pP][0-9][0-9][0-9][0-9].[mM][iI][dD]')))
    if not files:                                   # 解いていない自己解凍ファイルだけが置いてあるフォルダー
        f = find_input(folder, __file__)
        if f and not os.path.isdir(f):
            return stock_files(f)
    return {os.path.basename(f).lower(): open(f, 'rb').read() for f in files}


def read_updater(path):
    files = {k: v for k, v in stock_files(path).items() if len(k) == 9 and k[0] == 'p' and k[1:5].isdigit()}
    if sorted(files) != [f'p{k:04d}.mid' for k in range(16)]:
        raise NotFound(path)
    img = bytearray(b'\xff' * SIZE)
    for f in sorted(files):
        for m in sysex_messages(f, files[f]):
            if m[:6] != b'\xf0\x41\x00\x45\x00\x12' or m[-1] != 0xf7:
                continue
            if sum(m[6:-1]) & 0x7f:
                raise SystemExit(f'{f}: 検査和の合わないメッセージがあります')
            r = m[6:10]
            addr = ((r[0] << 21) | (r[1] << 14) | (r[2] << 7) | r[3]) - BASE
            d = unpack(m[10:-2])
            if not 0 <= addr <= SIZE - len(d):
                raise SystemExit(f'{f}: 範囲の外の番地があります ({addr + BASE:#x})')
            img[addr:addr + len(d)] = d
    return bytes(img)


# ---- 差分 ----------------------------------------------------------------------------------------------------
def apply_patch(stock):
    """差分: 'C' 写し先 写し元 長さ (純正の像から) / 'D' 写し先 長さ バイト列 / 'E' 終わり (数はすべて 32 ビット、ビッグ・エンディアン)"""
    p = zlib.decompress(base64.b64decode(''.join(PATCH.split())))
    if p[:8] != b'SC8850P1' or p[8:40].hex() != STOCK_SHA256 or p[40:72].hex() != RESULT_SHA256:
        raise SystemExit('差分の頭が合いません (道具が壊れています)')
    img, q = bytearray(stock), 72
    while True:
        op = p[q:q + 1]
        if op == b'C':
            dst, src, n = struct.unpack('>III', p[q + 1:q + 13])
            img[dst:dst + n] = stock[src:src + n]
            q += 13
        elif op == b'D':
            dst, n = struct.unpack('>II', p[q + 1:q + 9])
            img[dst:dst + n] = p[q + 9:q + 9 + n]
            q += 9 + n
        elif op == b'E':
            break
        else:
            raise SystemExit('差分が壊れています')
    if len(img) != SIZE:
        raise SystemExit('差分が壊れています (大きさ)')
    return bytes(img)


# ---- 改造版の MIDI アップデーター (純正と同じ形: 64 KiB ごとに 1 本、1 メッセージ 224 バイト、125 ms 間隔) ---------
def vlq(n):
    out = [n & 0x7f]
    n >>= 7
    while n:
        out.insert(0, 0x80 | (n & 0x7f))
        n >>= 7
    return bytes(out)


def pack(d):
    out = bytearray()
    for i in range(0, len(d), 7):
        g = d[i:i + 7]
        h = 0
        for k, x in enumerate(g):
            h |= ((x >> 7) & 1) << k
        out.append(h)
        out += bytes(x & 0x7f for x in g)
    return bytes(out)


def message(addr, data):
    a = bytes([(addr >> 21) & 0x7f, (addr >> 14) & 0x7f, (addr >> 7) & 0x7f, addr & 0x7f])
    core = a + pack(data)
    return bytes([0xf0, 0x41, 0x00, 0x45, 0x00, 0x12]) + core + bytes([(-sum(core)) & 0x7f, 0xf7])


def smf(events, div):
    trk = b''.join(vlq(d) + e for d, e in events) + b'\x00\xff\x2f\x00'
    return b'MThd' + struct.pack('>IHHH', 6, 0, 1, div) + b'MTrk' + struct.pack('>I', len(trk)) + trk


def text(s):
    b = s.encode('ascii')
    return b'\xff\x01' + vlq(len(b)) + b


def write_updater(img, outdir, skip_ff):
    os.makedirs(outdir, exist_ok=True)
    head = [(0, b'\xff\x58\x04\x04\x02\x18\x08'), (0, b'\xff\x51\x03\x2d\xc6\xc0')]   # 4 分音符 3 秒、24 tick: 125 ms
    for blk in range(SIZE // 0x10000):
        evs = head + [(0, text(f'BLOCK{blk} LODING'))]
        for off in range(blk * 0x10000, (blk + 1) * 0x10000, 224):
            d = img[off:min(off + 224, (blk + 1) * 0x10000)]
            # 起動 ROM は先にフラッシュ全体を消し、最後の番地で終わるメッセージの後で止まるので、FF だけのメッセージ (最後以外) は省いてよい
            if skip_ff and d == b'\xff' * len(d) and off + len(d) < SIZE:
                continue
            m = message(BASE + off, d)
            evs.append((1, b'\xf0' + vlq(len(m) - 1) + m[1:]))
        word_sum = sum(struct.unpack('>32768H', img[blk * 0x10000:(blk + 1) * 0x10000])) & 0xffff
        evs.append((1, text(f'CHECK SUM = {word_sum:04X}')))
        open(os.path.join(outdir, f'p{blk:04d}.mid'), 'wb').write(smf(evs, 24))
    unlock = bytes.fromhex('F041104500127F010000000001007FF7')
    open(os.path.join(outdir, 'erase.mid'), 'wb').write(
        smf([(0, b'\xff\x58\x04\x04\x02\x18\x08'), (0, b'\xff\x51\x03\x07\xa1\x20'),
             (24, b'\xf0' + vlq(len(unlock) - 1) + unlock[1:])], 96))


# ---- MIDI (Mac は CoreMIDI、Windows は winmm。ctypes だけで、追加の部品は要らない) -----------------------------------
class SysexAssembler:
    """届いたバイト列から完全な SysEx (F0 .. F7) だけを取り出す (呼び戻しの中は付け足すだけ、区切りは take で探す)"""
    REALTIME = bytes(range(0xf8, 0x100))

    def __init__(self):
        self.buf, self.chunks = bytearray(), []

    def feed(self, data):
        self.chunks.append(data)

    def take(self):
        if self.chunks:
            self.buf += b''.join(self.chunks)
            self.chunks = []
        out = []
        while True:
            e = self.buf.find(0xf7)
            if e < 0:
                break
            part = bytes(self.buf[:e + 1]).translate(None, self.REALTIME)   # SysEx の途中に来るクロックなどを除く
            del self.buf[:e + 1]
            s = part.rfind(0xf0)
            if s >= 0 and not any(x & 0x80 for x in part[s + 1:-1]):
                out.append(part[s:])
        if len(self.buf) > 1 << 16 and self.buf.find(0xf0) < 0:
            self.buf.clear()
        return out


class CoreMidi:
    """macOS の CoreMIDI。受け取りは CoreMIDI のスレッドからの呼び戻し"""

    def __init__(self):
        import ctypes
        import platform
        import threading
        self.c = ctypes
        self.cm = ctypes.cdll.LoadLibrary('/System/Library/Frameworks/CoreMIDI.framework/CoreMIDI')
        self.cf = ctypes.cdll.LoadLibrary('/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation')
        self.arm = platform.machine() == 'arm64'
        cm, cf, c = self.cm, self.cf, ctypes
        cm.MIDIGetNumberOfDestinations.restype = c.c_ulong
        cm.MIDIGetNumberOfSources.restype = c.c_ulong
        cm.MIDIGetDestination.restype = c.c_uint32
        cm.MIDIGetDestination.argtypes = [c.c_ulong]
        cm.MIDIGetSource.restype = c.c_uint32
        cm.MIDIGetSource.argtypes = [c.c_ulong]
        cm.MIDIObjectGetStringProperty.argtypes = [c.c_uint32, c.c_void_p, c.POINTER(c.c_void_p)]
        cm.MIDIClientCreate.argtypes = [c.c_void_p, c.c_void_p, c.c_void_p, c.POINTER(c.c_uint32)]
        cm.MIDIOutputPortCreate.argtypes = [c.c_uint32, c.c_void_p, c.POINTER(c.c_uint32)]
        cm.MIDIInputPortCreate.argtypes = [c.c_uint32, c.c_void_p, c.c_void_p, c.c_void_p, c.POINTER(c.c_uint32)]
        cm.MIDIPortConnectSource.argtypes = [c.c_uint32, c.c_uint32, c.c_void_p]
        cm.MIDISend.argtypes = [c.c_uint32, c.c_uint32, c.c_void_p]
        cm.MIDIClientDispose.argtypes = [c.c_uint32]
        cf.CFStringCreateWithCString.restype = c.c_void_p
        cf.CFStringCreateWithCString.argtypes = [c.c_void_p, c.c_char_p, c.c_uint32]
        cf.CFStringGetCString.argtypes = [c.c_void_p, c.c_char_p, c.c_long, c.c_uint32]
        cf.CFRelease.argtypes = [c.c_void_p]
        self.display_name = c.c_void_p.in_dll(cm, 'kMIDIPropertyDisplayName')
        self.lock = threading.Lock()
        self.incoming = []                          # 呼び戻しが付け足す (self.lock の中で)
        self.asm = SysexAssembler()
        self.client = self.out_port = self.in_port = None
        self.dest = None

    def _cfstr(self, s):
        return self.cf.CFStringCreateWithCString(None, s.encode('utf-8'), 0x08000100)

    def _name(self, obj):
        p = self.c.c_void_p()
        if self.cm.MIDIObjectGetStringProperty(obj, self.display_name, self.c.byref(p)) or not p.value:
            return '?'
        buf = self.c.create_string_buffer(512)
        self.cf.CFStringGetCString(p, buf, 512, 0x08000100)
        self.cf.CFRelease(p)
        return buf.value.decode('utf-8', 'replace')

    def outputs(self):
        return [self._name(self.cm.MIDIGetDestination(i)) for i in range(self.cm.MIDIGetNumberOfDestinations())]

    def inputs(self):
        return [self._name(self.cm.MIDIGetSource(i)) for i in range(self.cm.MIDIGetNumberOfSources())]

    def _client(self):
        if self.client is None:
            client = self.c.c_uint32()
            if self.cm.MIDIClientCreate(self._cfstr('sc8850'), None, None, self.c.byref(client)):
                raise SystemExit('MIDI を開けません')
            self.client = client.value
        return self.client

    def open_out(self, index):
        port = self.c.c_uint32()
        self.cm.MIDIOutputPortCreate(self._client(), self._cfstr('out'), self.c.byref(port))
        self.out_port, self.dest = port.value, self.cm.MIDIGetDestination(index)

    def open_in(self, indexes):
        c = self.c
        self._proc = c.CFUNCTYPE(None, c.c_void_p, c.c_void_p, c.c_void_p)(self._read)
        port = c.c_uint32()
        self.cm.MIDIInputPortCreate(self._client(), self._cfstr('in'), self._proc, None, c.byref(port))
        self.in_port = port.value
        for i in indexes:
            self.cm.MIDIPortConnectSource(self.in_port, self.cm.MIDIGetSource(i), None)

    def _read(self, plist, ref, conn):
        c = self.c
        n = c.c_uint32.from_address(plist).value
        p = plist + 4
        for _ in range(n):
            length = c.c_uint16.from_address(p + 8).value
            data = c.string_at(p + 10, length)
            with self.lock:
                self.incoming.append(data)
            p += 10 + length
            if self.arm:
                p = (p + 3) & ~3

    def send(self, msg):
        """1 つの SysEx を、256 バイト以下のパケットに分けて 1 つのパケット・リストで"""
        chunks = [msg[k:k + 256] for k in range(0, len(msg), 256)]
        buf = bytearray(struct.pack('<I', len(chunks)))
        for ch in chunks:
            buf += struct.pack('<QH', 0, len(ch)) + ch
            while self.arm and len(buf) % 4:
                buf += b'\0'
        raw = self.c.create_string_buffer(bytes(buf), len(buf))
        if self.cm.MIDISend(self.out_port, self.dest, raw):
            raise SystemExit('MIDI で送れません')

    def take(self):
        with self.lock:
            chunks, self.incoming = self.incoming, []
        for d in chunks:
            self.asm.feed(d)
        return self.asm.take()

    def close(self):
        if self.client is not None:
            self.cm.MIDIClientDispose(self.client)
            self.client = None


class WinMidi:
    """Windows の winmm。受け取りは呼び戻しを使わず、用意したバッファーの済みの印を見て回る"""
    NBUF, BUFSIZE = 64, 4096

    def __init__(self):
        import ctypes
        from ctypes import wintypes as w
        self.c = ctypes
        self.mm = ctypes.windll.winmm

        class OutCaps(ctypes.Structure):
            _fields_ = [('wMid', w.WORD), ('wPid', w.WORD), ('vDriverVersion', w.UINT), ('szPname', w.WCHAR * 32),
                        ('wTechnology', w.WORD), ('wVoices', w.WORD), ('wNotes', w.WORD), ('wChannelMask', w.WORD),
                        ('dwSupport', w.DWORD)]

        class InCaps(ctypes.Structure):
            _fields_ = [('wMid', w.WORD), ('wPid', w.WORD), ('vDriverVersion', w.UINT), ('szPname', w.WCHAR * 32),
                        ('dwSupport', w.DWORD)]

        class Hdr(ctypes.Structure):
            _fields_ = [('lpData', ctypes.c_void_p), ('dwBufferLength', w.DWORD), ('dwBytesRecorded', w.DWORD),
                        ('dwUser', ctypes.c_size_t), ('dwFlags', w.DWORD), ('lpNext', ctypes.c_void_p),
                        ('reserved', ctypes.c_size_t), ('dwOffset', w.DWORD), ('dwReserved', ctypes.c_size_t * 8)]
        self.OutCaps, self.InCaps, self.Hdr = OutCaps, InCaps, Hdr
        self.hout = self.hin = None
        self.bufs = []
        self.asm = SysexAssembler()
        self.next = 0

    def outputs(self):
        out = []
        for i in range(self.mm.midiOutGetNumDevs()):
            caps = self.OutCaps()
            self.mm.midiOutGetDevCapsW(i, self.c.byref(caps), self.c.sizeof(caps))
            out.append(caps.szPname)
        return out

    def inputs(self):
        out = []
        for i in range(self.mm.midiInGetNumDevs()):
            caps = self.InCaps()
            self.mm.midiInGetDevCapsW(i, self.c.byref(caps), self.c.sizeof(caps))
            out.append(caps.szPname)
        return out

    def open_out(self, index):
        h = self.c.c_void_p()
        if self.mm.midiOutOpen(self.c.byref(h), index, None, None, 0):
            raise SystemExit('MIDI を開けません')
        self.hout = h

    def open_in(self, indexes):
        c = self.c
        h = c.c_void_p()
        if self.mm.midiInOpen(c.byref(h), indexes[0], None, None, 0):
            raise SystemExit('MIDI を開けません')
        self.hin = h
        for _ in range(self.NBUF):
            mem = c.create_string_buffer(self.BUFSIZE)
            hdr = self.Hdr()
            hdr.lpData, hdr.dwBufferLength = c.cast(mem, c.c_void_p), self.BUFSIZE
            self.mm.midiInPrepareHeader(h, c.byref(hdr), c.sizeof(hdr))
            self.mm.midiInAddBuffer(h, c.byref(hdr), c.sizeof(hdr))
            self.bufs.append((hdr, mem))
        self.mm.midiInStart(h)

    def send(self, msg):
        c = self.c
        mem = c.create_string_buffer(bytes(msg), len(msg))
        hdr = self.Hdr()
        hdr.lpData, hdr.dwBufferLength = c.cast(mem, c.c_void_p), len(msg)
        self.mm.midiOutPrepareHeader(self.hout, c.byref(hdr), c.sizeof(hdr))
        if self.mm.midiOutLongMsg(self.hout, c.byref(hdr), c.sizeof(hdr)):
            raise SystemExit('MIDI で送れません')
        t = time.monotonic()
        while not hdr.dwFlags & 1 and time.monotonic() - t < 10:          # MHDR_DONE
            time.sleep(0.001)
        self.mm.midiOutUnprepareHeader(self.hout, c.byref(hdr), c.sizeof(hdr))

    def take(self):
        c = self.c
        while self.hin is not None:                 # 足した順に返ってくる
            hdr, mem = self.bufs[self.next]
            if not hdr.dwFlags & 1:
                break
            self.asm.feed(mem.raw[:hdr.dwBytesRecorded])
            self.mm.midiInUnprepareHeader(self.hin, c.byref(hdr), c.sizeof(hdr))
            hdr.dwFlags, hdr.dwBytesRecorded = 0, 0
            self.mm.midiInPrepareHeader(self.hin, c.byref(hdr), c.sizeof(hdr))
            self.mm.midiInAddBuffer(self.hin, c.byref(hdr), c.sizeof(hdr))
            self.next = (self.next + 1) % self.NBUF
        return self.asm.take()

    def close(self):
        c = self.c
        if self.hin is not None:
            self.mm.midiInStop(self.hin)
            self.mm.midiInReset(self.hin)
            for hdr, _ in self.bufs:
                self.mm.midiInUnprepareHeader(self.hin, c.byref(hdr), c.sizeof(hdr))
            self.mm.midiInClose(self.hin)
            self.hin = None
        if self.hout is not None:
            self.mm.midiOutReset(self.hout)
            self.mm.midiOutClose(self.hout)
            self.hout = None


def midi():
    if sys.platform == 'darwin':
        return CoreMidi()
    if sys.platform == 'win32':
        return WinMidi()
    raise SystemExit('この OS では MIDI を使えません')


def pick(names, want):
    """want (番号か名前の一部) に合うポートの番号。合わなければ NotFound"""
    if want is not None and str(want).isdigit() and int(want) < len(names):
        return int(want)
    hits = [i for i, n in enumerate(names) if want is not None and str(want).lower() in n.lower()]
    if len(hits) != 1 and want is not None:
        hits = [i for i in hits if names[i].lower() == str(want).lower()] or hits[:1]
    if not hits:
        raise NotFound(want)
    return hits[0]


def module_ports(m, want=None):
    """本体の USB の Part A: (出力の番号, [入力の番号])。want で名前を指定できる"""
    def best(names):
        if want is not None:
            return [pick(names, want)]
        c = [i for i, n in enumerate(names) if '8850' in n]
        for rule in (lambda n: 'part a' in n.lower(), lambda n: not re.match(r'(?i)midi(in|out)\d', n)):
            hit = [i for i in c if rule(names[i])]
            if hit:
                return hit[:1]
        if not c:
            raise NotFound('SC-8850')
        return c[:1]
    return best(m.outputs())[0], best(m.inputs())


# ---- DIN で純正の起動 ROM の書き換えモードへ流す ([F2][EDIT][EXIT][MUTE] を押したまま電源、背面スイッチ MIDI、MIDI IN 2) ----
UNLOCK = bytes.fromhex('F041104500127F010000000001007FF7')
ERASE_WAIT = 60                     # 合言葉の後、全域の消去 (1 ブロック最大約 3 秒 x 16) が終わるまで
INTERVAL = 0.125                    # 純正のアップデーターと同じ 1 通 125 ms (272 バイトは 31250 bps で 87 ms)
MIN_GAP = 0.120                     # 遅れた通の次も、送ってからこれだけは空ける (起動 ROM が書く間に次のバイトが来ないよう)
BLOCK_GAP = 0.5


def din_messages(img, skip_ff):
    """64 KiB ごとの通の並び (write_updater と同じ中身)"""
    blocks = []
    for blk in range(SIZE // 0x10000):
        msgs = []
        for off in range(blk * 0x10000, (blk + 1) * 0x10000, 224):
            d = img[off:min(off + 224, (blk + 1) * 0x10000)]
            if skip_ff and d == b'\xff' * len(d) and off + len(d) < SIZE:
                continue
            msgs.append(message(BASE + off, d))
        blocks.append(msgs)
    return blocks


# ---- 画面の部品 (色は端末が対応しているときだけ。幅のあいまいな罫線の文字は使わない) ----
def _color_on():
    if not sys.stdout.isatty() or os.environ.get('NO_COLOR'):
        return False
    if os.name == 'nt':
        os.system('')                               # Windows 10 以降の端末で色の指定を有効にする
    return True


COLOR = _color_on()


def col(t, code):
    return f'\x1b[{code}m{t}\x1b[0m' if COLOR else t


def ui_title():
    print()
    print('  ' + col(f' SC-8850 カスタム・ファームウェア {NAME} ', '1;97;44'))
    print('  ' + col('=' * 48, '34'))


def ui_step(text):
    PROG['step'] += 1
    end_line()
    print()
    print('  ' + col(f'[{PROG["step"]}]', '1;36') + ' ' + col(text, '1'))


def end_line():
    if PROG['line']:
        print()
        PROG['line'] = False


def ui_ok(t):
    end_line()
    print('      ' + col('OK', '1;32') + '  ' + t)


def ui_info(t, dim=False):
    end_line()
    print('      ' + col('-', '36') + '   ' + (col(t, '2') if dim else t))


def ui_warn(t):
    end_line()
    print('      ' + col('注意', '1;33') + ' ' + t)


def ui_err(t):
    end_line()
    print('      ' + col('失敗', '1;31') + ' ' + t)


def ui_ask(q, default=True):
    """はい / いいえを聞く。Enter だけなら default。入力が尽きたら いいえ"""
    end_line()
    try:
        s = input('      ' + col('？', '1;35') + '   ' + q + (' [Y/n]: ' if default else ' [y/N]: ')).strip().lower()
    except EOFError:
        print()
        return False
    return default if not s else s in ('y', 'yes', 'はい')


def ui_enter(q):
    end_line()
    try:
        input('      ' + col('→', '1;35') + '   ' + q + ' (Enter): ')
    except EOFError:
        print()
        time.sleep(30)


def ui_input(q):
    end_line()
    try:
        return input('      ' + col('？', '1;35') + '   ' + q + ': ')
    except EOFError:
        print()
        return ''


# 進み具合: 同じ行に上書きする (済んだ塊の通数 done、全体 total、通数で数える)
PROG = {'done': 0, 'total': 0, 'shown': -1, 't': 0.0, 't0': 0.0, 'line': False, 'step': 0}
BAR = 24


def bar_line(per, tail):
    """\r      [■■■■    ]  41%  tail を同じ行に上書きする (色が使えれば色の帯、なければ # と .)"""
    PROG['line'] = True
    k = per * BAR // 100
    bar = col(' ' * k, '42') + col(' ' * (BAR - k), '100') if COLOR else '#' * k + '.' * (BAR - k)
    sys.stdout.write(f'\r      [{bar}] {per:3d}%  {tail}\x1b[K' if COLOR else f'\r      [{bar}] {per:3d}%  {tail}   ')
    sys.stdout.flush()


def mmss(t):
    return f'{int(t) // 60}:{int(t) % 60:02d}'


def left_text(t):
    """推定の残り時間"""
    t = int(t + 0.5)
    return f'残り 約 {t // 60} 分 {t % 60:02d} 秒' if t >= 60 else f'残り 約 {t} 秒'


def din_bar(start, total, done=False):
    """DIN: 予定の全体時間に対する経過時間 (遅れたら 99% で待つ)"""
    e = total if done else min(time.monotonic() - start, total)
    per = 100 if done else min(99, int(e * 100 / total))
    bar_line(per, f'{mmss(e)} / {mmss(total)}  ' + ('' if done else left_text(total - e)))


def progress(now, force=False):
    """吸い出し: バイトで数え、推定の残り時間を出す"""
    p = PROG
    if not p['total']:
        return
    now = min(now, p['total'])
    if not force and (now == p['shown'] or time.monotonic() - p['t'] < 0.2):
        return
    p['shown'], p['t'] = now, time.monotonic()
    el = p['t'] - p['t0']
    tail = f'{now * 256:,} / {p["total"] * 256:,} バイト'
    if 0 < now < p['total'] and el > 1.0:
        tail += '  ' + left_text(el * (p['total'] - now) / now)
    bar_line(now * 100 // p['total'], tail)


def din_send(img, port, skip_ff, erase_wait=ERASE_WAIT):
    m = midi()
    try:
        m.open_out(pick(m.outputs(), port))
        blocks = list(din_messages(img, skip_ff))
        m.send(UNLOCK)
        start = time.monotonic()
        total = erase_wait + sum(len(b) for b in blocks) * INTERVAL + len(blocks) * BLOCK_GAP + 1.0     # 予定の全体時間

        def wait(until):                              # until (time.monotonic の時刻) まで、進み具合を描きながら待つ
            while True:
                din_bar(start, total)
                left = until - time.monotonic()
                if left <= 0:
                    return
                time.sleep(min(left, 0.2))
        wait(start + erase_wait)
        t = last = time.monotonic()
        for msgs in blocks:
            for msg in msgs:
                t += INTERVAL
                wait(max(t, last + MIN_GAP))
                last = time.monotonic()
                m.send(msg)
            t += BLOCK_GAP
        wait(t + 1.0)                                 # 最後の通が線を通り終えるまで
        din_bar(start, total, done=True)
    finally:
        m.close()


# ---- ROM の吸い出し (本体にこの改造ファームウェアが入っていること。USB、Part A) ----------------------------------------
# 命令 30 10 00 src a(5) n(4): src 0 = CPU のバス (a = 番地)、1 = XP0 の波形 ROM の窓 (a = バンク << 10 | ページ)。
# 返事は 1 通 256 バイトずつ: 30 7F 10 src a(5) i(4) 詰めたデータ(293) 和(5)、最後に 30 7F 10 7F k(4) e
DUMP_CMD, DUMP_MSG, DUMP_CHUNK = 16, 256, 1024     # 1 回に 1024 通 (256 KiB) を頼む
DUMPS = [   # (書き出す名前, src, 番地, 大きさ, SHA-256)。波形は XP から見た並びの 32 MiB 1 つ (チップごとには分けない)
    ('sc8850_boot.bin', 0, 0x000000, 0x10000, '@SHA_BOOT@'),
    ('sc8850_data.bin', 0, 0xd00000, 0x200000, '@SHA_DATA@'),
    ('sc8850_wave.bin', 1, 0, 0x2000000, '@SHA_WAVE@'),
]


def sept(v, n):
    return bytes((v >> (7 * k)) & 0x7f for k in reversed(range(n)))


def unsept(b):
    v = 0
    for x in b:
        v = v << 7 | x
    return v


def dump_request(src, a, n):
    body = bytes([0x30, DUMP_CMD, 0x00, src]) + sept(a, 5) + sept(n, 4)
    return bytes([0xf0, 0x41, 0x10, 0x45, 0x12]) + body + bytes([(-sum(body)) & 0x7f, 0xf7])


def dump_parse(msgs, a):
    """({番号: 256 バイト}, 終わりが来たか)。頼んだ a と違う返事 (前の依頼の遅れた返事) は捨てる"""
    got, end = {}, False
    for m in msgs:
        if len(m) < 12 or m[:8] != bytes([0xf0, 0x41, 0x10, 0x45, 0x12, 0x30, 0x7f, DUMP_CMD]) or sum(m[5:-1]) & 0x7f:
            continue
        p = m[8:-2]
        if p[0] == 0x7f and len(p) == 6:
            end = True
        elif len(p) == 308 and unsept(p[1:6]) == a:
            d = unpack(p[10:303])
            if len(d) == DUMP_MSG and sum(d) & 0xffffffff == unsept(p[303:308]):
                got[unsept(p[6:10])] = d
    return got, end


def dump_ask(m, src, a, n, timeout=3.0, on_got=None):
    m.take()
    m.send(dump_request(src, a, n))
    got, t = {}, time.monotonic()
    while time.monotonic() - t < timeout:
        msgs = m.take()
        if msgs:
            g, end = dump_parse(msgs, a)
            got.update(g)
            if on_got:
                on_got(len(got))
            t = time.monotonic()
            if end:
                break
        else:
            time.sleep(0.002)
    return got


def wave_window(off):
    """XP から見た波形の位置 → 窓の (バンク << 10 | ページ)。4 MiB の ROM 8 個、バンク = 個 << 4 | MiB (実機で確認)"""
    return ((off >> 22) << 4 | ((off >> 20) & 3)) << 10 | (off >> 10) & 0x3ff


def dump_chunk(m, src, addr, size, patience=60.0):
    """addr から size バイト (256 KiB 以内、波形なら同じ 1 MiB の中)。欠けた通は頼み直す。patience 秒なにも増えなければ失敗"""
    n, have = size // DUMP_MSG, {}
    last = time.monotonic()
    while True:
        todo = [i for i in range(n) if i not in have]
        if not todo:
            PROG['done'] += n
            progress(PROG['done'], True)
            return b''.join(have[i] for i in range(n))
        if time.monotonic() - last > patience:
            raise SystemExit(f'吸い出しで取りこぼしがありました ({addr:#x})')
        lo = todo[0] - todo[0] % 4 if src else todo[0]
        hi = todo[-1] + 1
        a = addr + lo * DUMP_MSG if src == 0 else wave_window(addr) + lo // 4
        before = len(have)
        on_got = lambda k: progress(PROG['done'] + min(n, before + k))
        for i, d in dump_ask(m, src, a, hi - lo, timeout=2.0, on_got=on_got).items():
            if 0 <= lo + i < n:
                have.setdefault(lo + i, d)
        if len(have) > before:
            last = time.monotonic()


ROM_SHA = {'boot': '@SHA_BOOT@', 'data': '@SHA_DATA@', 'wave': '@SHA_WAVE@'}
DUMP_LABELS = {'sc8850_boot.bin': 'CPU の内蔵 ROM', 'sc8850_data.bin': 'データ ROM', 'sc8850_wave.bin': '波形 ROM'}


def data_version(m):
    """本体のデータ ROM の版の欄 (末尾 0x1fffd0〜): (版, 番号)。純正は (0x0112, 0x0028)。読めなければ None"""
    got = dump_ask(m, 0, 0xd00000 + 0x1fff00, 1)
    if 0 not in got:
        return None
    d = got[0]
    return struct.unpack('>I', d[0xd0:0xd4])[0], struct.unpack('>I', d[0xd4:0xd8])[0]


def dump_all(outdir, port=None, prog=None):
    """吸い出して書き出す (ファイルごとに分けて進み具合と推定の残り時間を出す)。prog (純正の像、なければ None) は
    吸い出しではなく更新データから作ったもので、sc8850_program.bin に書く。すべて既知の中身と一致すれば True"""
    os.makedirs(outdir, exist_ok=True)
    m = midi()
    ok = True
    try:
        o, ins = module_ports(m, port)
        m.open_out(o)
        m.open_in(ins)
        time.sleep(0.6)                             # 接続の直後は CoreMIDI が少し保留する
        if not dump_ask(m, 0, 0, 1):
            raise NotFound('本体が ROM の吸い出しに答えません')
        dv = data_version(m)
        if dv and dv[0] != 0x0112:
            ui_warn(f'本体のデータ ROM は書き換えられています (版 {dv[0]:04X}、番号 {dv[1]:04X})。'
                    '吸い出しはできますが、純正の中身ではありません')
        if prog is not None:
            open(os.path.join(outdir, 'sc8850_program.bin'), 'wb').write(prog)
        for k, (name, src, addr, size, sha) in enumerate(DUMPS):
            end_line()
            print(f'      {col(f"{k + 1}/{len(DUMPS)}", "36")}  {DUMP_LABELS[name]} ({name}、{size:,} バイト)')
            PROG.update(done=0, total=size // DUMP_MSG, shown=-1, t0=time.monotonic())
            progress(0, True)
            step = DUMP_CHUNK * DUMP_MSG
            img = b''.join(dump_chunk(m, src, addr + k2 if src == 0 else k2, min(step, size - k2)) for k2 in range(0, size, step))
            open(os.path.join(outdir, name), 'wb').write(img)
            el = time.monotonic() - PROG['t0']
            same = hashlib.sha256(img).hexdigest() == sha
            ok &= same
            bar_line(100, f'{size:,} バイト  {mmss(el)} で完了' + ('' if same else '  (既知の中身と違います)'))
        end_line()
    finally:
        m.close()
    return ok


# ---- データ ROM の書き換え (本体にこの改造ファームウェアが入っていること。USB、Part A) ----------------------------------
# 吸い出したデータ ROM (純正) に差分を当て、違う語だけを書き換えの命令 (30 00〜30 04) で送る。命令の形は改造ファームウェアの書き込み部と同じ:
# 30 00 00 01 BEGIN (データ ROM)、30 01 00 番地(3) 詰めたデータ STORE、30 02 00 STATUS、30 03 00 b HASH (b = 32〜63: データ ROM の 64 KiB)、
# 30 04 00 件数(3) 和(5) COMMIT。返事は 30 7F cc ...
W_BEGIN, W_STORE, W_STATUS, W_HASH, W_COMMIT = range(5)
W_MAXDATA, W_GAP, W_GAP_S = 224, 16, 0.05
DSIZE, DPAGE = 0x200000, 0x1000


def data_apply(stock):
    """データ ROM の差分: 'SC8850D1' 純正の SHA-256 結果の SHA-256、(番地 4 B、長さ 2 B、バイト列) の並び、長さ 0 で終わり"""
    p = zlib.decompress(base64.b64decode(''.join(DATA_PATCH.split())))
    if p[:8] != b'SC8850D1' or p[8:40].hex() != DATA_STOCK_SHA256 or p[40:72].hex() != DATA_RESULT_SHA256:
        raise SystemExit('データ ROM の差分の頭が合いません (道具が壊れています)')
    img, q = bytearray(stock), 72
    while True:
        dst, n = struct.unpack('>IH', p[q:q + 6])
        q += 6
        if n == 0:
            break
        img[dst:dst + n] = p[q:q + n]
        q += n
    return bytes(img)


def w_dt1(cmd, data=b''):
    body = bytes([0x30, cmd, 0x00]) + bytes(data)
    return bytes([0xf0, 0x41, 0x10, 0x45, 0x12]) + body + bytes([(-sum(body)) & 0x7f, 0xf7])


def w_replies(msgs):
    """[(命令, 中身)]: 本体の返事 F0 41 dev 45 12 30 7F cc ... sum F7"""
    out = []
    for m in msgs:
        if len(m) >= 10 and m[:2] == b'\xf0\x41' and m[3:7] == b'\x45\x12\x30\x7f' and sum(m[5:-1]) & 0x7f == 0:
            out.append((m[7], m[8:-2]))
    return out


def w_page_hash(img, page):
    s1 = s2 = 0
    for (w,) in struct.iter_unpack('>H', img[page * DPAGE:(page + 1) * DPAGE]):
        s1 = (s1 + w) & 0xffffffff
        s2 = (s2 + s1) & 0xffffffff
    return ((s2 << 16) | (s1 & 0xffff)) & 0xffffffff


def data_hashes(m):
    """本体のデータ ROM の 512 ページのハッシュ ({ページ: 値})。64 KiB ごとに 1 通ずつ頼む"""
    got = {}
    for b in range(32, 64):
        m.take()
        m.send(w_dt1(W_HASH, bytes([b])))
        t = time.monotonic()
        while time.monotonic() - t < 1.0 and (b - 32) * 16 + 15 not in got:
            time.sleep(0.01)
            for c, p in w_replies(m.take()):
                if c == W_HASH and len(p) == 81 and p[0] & 32:
                    for k in range(16):
                        got[(p[0] & 31) * 16 + k] = unsept(p[1 + 5 * k:6 + 5 * k])
    return got


def data_records(old, new):
    """違う語を W_GAP バイト以内でまとめた (番地, バイト列)。ページの中で切り、1 通 W_MAXDATA バイトまで"""
    runs, start, last = [], None, None
    for o in range(0, DSIZE, 2):
        if start is not None and o % DPAGE == 0:   # 記録は 4 KiB のページをまたげない (本体が「番地が不正」で断る)
            runs.append((start, last))
            start = None
        if new[o:o + 2] != old[o:o + 2]:
            if start is not None and o - last > W_GAP:
                runs.append((start, last))
                start = None
            start = o if start is None else start
            last = o + 2
    if start is not None:
        runs.append((start, last))
    return [(o, new[o:min(o + W_MAXDATA, e)]) for s, e in runs for o in range(s, e, W_MAXDATA)]


def open_module(port):
    m = midi()
    o, ins = module_ports(m, port)
    m.open_out(o)
    m.open_in(ins)
    time.sleep(0.6)                                 # 接続の直後は CoreMIDI が少し保留する
    return m


def data_write(path, port=None):
    """吸い出したデータ ROM (純正) に差分を当てて本体に書く。成功なら True"""
    if not DATA_PATCH.strip():
        raise SystemExit('この版にはデータ ROM の差分がありません')
    if path is None:
        path = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'SC8850_ROM', 'sc8850_data.bin')
    if not os.path.exists(path):
        raise NotFound(path)
    old = open(path, 'rb').read()
    if hashlib.sha256(old).hexdigest() != DATA_STOCK_SHA256:
        raise SystemExit('純正のデータ ROM の吸い出しではありません')
    new = data_apply(old)
    if hashlib.sha256(new).hexdigest() != DATA_RESULT_SHA256:
        raise SystemExit('差分を当てた結果が合いません')
    m = open_module(port)
    try:
        got = {}
        for _ in range(3):
            got = data_hashes(m)
            if len(got) == 512:
                break
        if len(got) != 512:
            raise NotFound('本体がデータ ROM の書き換えに答えません')
        if all(got[p] == w_page_hash(new, p) for p in range(512)):
            return True                             # 書いてある
        if any(got[p] != w_page_hash(old, p) for p in range(512)):
            raise SystemExit('本体のデータ ROM が吸い出しと違います')
        recs = data_records(old, new)
        total = sum(o + sum(d) for o, d in recs) & 0xffffffff
        msgs = [w_dt1(W_BEGIN, b'\x01')] + [w_dt1(W_STORE, sept(o, 3) + pack(d)) for o, d in recs]
        m.take()
        for k, msg in enumerate(msgs):
            m.send(msg)
            time.sleep(W_GAP_S)
            if k % 10 == 9 or k + 1 == len(msgs):
                bar_line((k + 1) * 100 // len(msgs), f'送っています  {k + 1} / {len(msgs)} 通')
        m.take()
        m.send(w_dt1(W_STATUS))
        st, t = None, time.monotonic()
        while st is None and time.monotonic() - t < 3.0:
            time.sleep(0.02)
            for c, p in w_replies(m.take()):
                if c == W_STATUS and len(p) >= 13:
                    st = (p[1], unsept(p[2:5]), unsept(p[5:10]))
        if st is None or st[0] or st[1] != len(recs) or st[2] != total:
            raise SystemExit('送った中身が本体にそろいませんでした (書き込んでいません)')
        m.send(w_dt1(W_COMMIT, sept(len(recs), 3) + sept(total, 5)))
        time.sleep(0.5)
    finally:
        m.close()
    if PROG['line']:
        print()
        PROG['line'] = False
    try:                                            # 書き込み部は書いたあと止まる (画面に Update complete!)
        ui_enter('本体の画面に「* Update complete! *」が出たら、電源を入れ直してください。立ち上がったら')
    except EOFError:
        time.sleep(30)
    for _ in range(30):                             # 本体が USB に戻るまで
        try:
            m = open_module(port)
        except NotFound:
            time.sleep(2)
            continue
        try:
            got = data_hashes(m)
        finally:
            m.close()
        if len(got) == 512:
            return all(got[p] == w_page_hash(new, p) for p in range(512))
        time.sleep(2)
    raise NotFound('書いたあと、本体が USB で答えません')


PSIZE, PBASE = 0x100000, 0x200000                 # プログラム ROM (256 ページ、CPU から見て 0x200000〜)
STAGE_MAX = 0x14000                                 # 書き込み部の置き場 (本体の RAM、80 KiB)


def prog_hashes(m):
    """本体のプログラム ROM の 256 ページのハッシュ ({ページ: 値})。64 KiB ごとに 1 通ずつ頼む"""
    got = {}
    for b in range(16):
        m.take()
        m.send(w_dt1(W_HASH, bytes([b])))
        t = time.monotonic()
        while time.monotonic() - t < 1.0 and b * 16 + 15 not in got:
            time.sleep(0.01)
            for c, p in w_replies(m.take()):
                if c == W_HASH and len(p) == 81 and not p[0] & 32:
                    for k in range(16):
                        got[(p[0] & 31) * 16 + k] = unsept(p[1 + 5 * k:6 + 5 * k])
    return got


def prog_records(old, new, pages):
    """違う語を W_GAP バイト以内でまとめた (番地, バイト列)。ページの中で切り、1 通 W_MAXDATA バイトまで"""
    out = []
    for pg in pages:
        runs, start, last = [], None, None
        for o in range(pg * DPAGE, (pg + 1) * DPAGE, 2):
            if new[o:o + 2] != old[o:o + 2]:
                if start is not None and o - last > W_GAP:
                    runs.append((start, last))
                    start = None
                start = o if start is None else start
                last = o + 2
        if start is not None:
            runs.append((start, last))
        out += [(o, new[o:min(o + W_MAXDATA, e)]) for s, e in runs for o in range(s, e, W_MAXDATA)]
    return out


def prog_write(img, port=None):
    """同じ系統の改造版 (USB の書き込み部と吸い出しの命令を持つもの) が入った本体のプログラム ROM を、USB で img にする。
    違うページを本体から読み、語の差だけを送る (書き込み部の置き場は 80 KiB なので、ページ丸ごとは送らない)。成功なら True"""
    m = open_module(port)
    try:
        got = {}
        for _ in range(3):
            got = prog_hashes(m)
            if len(got) == 256:
                break
        if len(got) != 256:
            raise NotFound('本体が USB の書き換えに答えません (同じ系統の改造版ではありません)')
        pages = [p for p in range(256) if got[p] != w_page_hash(img, p)]
        if not pages:
            return True                             # 書いてある
        old = bytearray(img)
        for k, p in enumerate(pages):               # 違うページを本体から読む
            d = dump_chunk(m, 0, PBASE + p * DPAGE, DPAGE)
            if len(d) != DPAGE:
                raise NotFound('本体のプログラム ROM を読めません (吸い出しの命令がない版です。DIN で書き込んでください)')
            old[p * DPAGE:(p + 1) * DPAGE] = d
            if w_page_hash(old, p) != got[p]:
                raise SystemExit('読んだページがハッシュと合いません')
            bar_line((k + 1) * 100 // len(pages), f'違うページを読んでいます  {k + 1} / {len(pages)}')
        end_line()
        recs = prog_records(old, img, pages)
        if sum(len(d) + 8 for o, d in recs) > STAGE_MAX:
            raise SystemExit('違いが大きすぎて USB では送れません (DIN で書き込んでください)')
        total = sum(o + sum(d) for o, d in recs) & 0xffffffff
        msgs = [w_dt1(W_BEGIN)] + [w_dt1(W_STORE, sept(o, 3) + pack(d)) for o, d in recs]
        m.take()
        for k, msg in enumerate(msgs):
            m.send(msg)
            time.sleep(W_GAP_S)
            if k % 10 == 9 or k + 1 == len(msgs):
                bar_line((k + 1) * 100 // len(msgs), f'送っています  {k + 1} / {len(msgs)} 通')
        m.take()
        m.send(w_dt1(W_STATUS))
        st, t = None, time.monotonic()
        while st is None and time.monotonic() - t < 3.0:
            time.sleep(0.02)
            for c, p in w_replies(m.take()):
                if c == W_STATUS and len(p) >= 13:
                    st = (p[1], unsept(p[2:5]), unsept(p[5:10]))
        if st is None or st[0] or st[1] != len(recs) or st[2] != total:
            raise SystemExit('送った中身が本体にそろいませんでした (書き込んでいません)')
        m.send(w_dt1(W_COMMIT, sept(len(recs), 3) + sept(total, 5)))
        time.sleep(0.5)
    finally:
        m.close()
    if PROG['line']:
        print()
        PROG['line'] = False
    try:                                            # 汎用版の書き込み部は書いたあと止まる (画面に Update complete!)
        ui_enter('本体の画面に「* Update complete! *」が出たら、電源を入れ直してください (開発版は自動で立ち上がります)。立ち上がったら')
    except EOFError:
        time.sleep(30)
    for _ in range(30):                             # 本体が USB に戻るまで
        try:
            m = open_module(port)
        except NotFound:
            time.sleep(2)
            continue
        try:
            got = prog_hashes(m)
        finally:
            m.close()
        if len(got) == 256:
            return all(got[p] == w_page_hash(img, p) for p in range(256))
        time.sleep(2)
    raise NotFound('書いたあと、本体が USB で答えません')


def list_ports():
    m = midi()
    try:
        for i, n in enumerate(m.outputs()):
            print(f'{i}: {n}')
    finally:
        m.close()


def ask_num(prompt, lo, hi):
    """番号を聞く (lo〜hi 以外なら聞き直す)。入力が尽きたら None"""
    while True:
        try:
            s = input(prompt).strip()
        except EOFError:
            return None
        if s.isdigit() and lo <= int(s) <= hi:
            return int(s)


def run(a):
    if a.stock is None:                             # 引数なし: この道具のフォルダーから探し、そこに作る
        here = os.path.dirname(os.path.abspath(__file__))
        a.stock = find_input(here, __file__) or fetch_stock(here)
        if a.stock is None:
            raise NotFound(here)
        if a.out is None:
            a.out = os.path.join(here, 'SC8850_' + NAME)
    if a.out is None:                               # 自己解凍ファイル・.mid・解いたフォルダーは、その隣に。中を探したフォルダーなら、その中に
        p = os.path.abspath(a.stock)
        if os.path.isdir(p) and not glob.glob(os.path.join(p, '[pP]0000.[mM][iI][dD]')):
            a.out = os.path.join(p, 'SC8850_' + NAME)
        else:
            a.out = os.path.join(os.path.dirname(p.rstrip(os.sep)) if os.path.isdir(p) else
                                 os.path.dirname(os.path.dirname(p)) if p.lower().endswith('.mid') else os.path.dirname(p), 'SC8850_' + NAME)
    stock = read_updater(a.stock)
    if hashlib.sha256(stock).hexdigest() != STOCK_SHA256:
        raise SystemExit('純正のプログラム・アップデーター (2000/11/28 版) ではありません')
    img = apply_patch(stock)
    if hashlib.sha256(img).hexdigest() != RESULT_SHA256:
        raise SystemExit('差分を当てた結果が合いません')
    if getattr(a, 'usb', False):                     # USB で、同じ系統の改造版が入った本体へ書く (版とシリアル No. は書き込み部が答えることで代える)
        if not prog_write(img, a.port):
            raise SystemExit('書いたあとのハッシュが合いません')
        return
    if a.din is not None:                            # DIN で本体へ流す (アップデーターのフォルダーは作らない)
        din_checks()
        if getattr(a, 'ask_ready', False):
            din_ready()
        din_send(img, a.din, a.skip_ff, a.erase_wait)
        return
    write_updater(img, a.out, a.skip_ff)
    if a.bin:
        open(os.path.join(a.out, f'R01678145_{NAME.lower()}.bin'), 'wb').write(img)


def din_checks():
    """DIN で書き込む前の確かめ: プログラム ROM の版 (違えば、シリアル No. にかかわらず止める) とシリアル No."""
    ui_info('[F3] + PART [◀] + [DEC] を押したまま本体の電源を入れると、プログラム ROM の版の画面が出ます')
    ver = ui_input('画面の Version (4 桁)')
    bld = ui_input('画面の Build (4 桁)')
    if version_newer(ver, bld):                     # 未来の版: 古い版へ書き戻すかを聞く (既定はいいえ)
        ui_warn(f'この道具 ({NAME}) より新しい版 (Version 113A / Build {int(bld.strip()):04d}) が入っています')
        if not ui_ask(f'{NAME} に書き戻しますか？', default=False):
            raise Cancelled()
    elif not version_ok(ver, bld):
        ui_err('プログラム ROM の版が、純正の Version 0113 / Build 0029 でも汎用版の 113A でもないため、書き込みません')
        raise Cancelled()
    ui_ok('プログラム ROM の版を確かめました')
    serial = ui_input('本体背面のシリアル No.').strip()
    if not serial_ok(serial):                       # 範囲の外でも、自己責任なら続けられる
        ui_warn('純正のアップデーターの説明書の対象 (*M91495〜*M99999、*N*****、*O00100〜*O09031) の外です')
        if not ui_ask('自己責任で続けますか？', default=False):
            raise Cancelled()
    else:
        ui_ok('シリアル No. は対象の範囲です')


def din_ready():
    ui_info('MIDI インターフェースの OUT を本体の MIDI IN 2 につなぎ、背面のスイッチを MIDI にしてください')
    ui_enter('[F2][EDIT][EXIT][MUTE] を押したまま本体の電源を入れ、Program Updater の画面になったら')


def load_image(here):
    """純正のアップデーターを探し (なければ取得し)、差分を当てた改造版の像を返す"""
    src = find_input(here, __file__)
    if src is None:
        src = fetch_stock(here)
    else:
        ui_ok(f'純正のアップデーターがあります ({os.path.basename(src.rstrip(os.sep))})')
    stock = read_updater(src)
    if hashlib.sha256(stock).hexdigest() != STOCK_SHA256:
        raise SystemExit('純正のプログラム・アップデーター (2000/11/28 版) ではありません')
    img = apply_patch(stock)
    if hashlib.sha256(img).hexdigest() != RESULT_SHA256:
        raise SystemExit('差分を当てた結果が合いません')
    return img


def updater_ok(out):
    try:
        return hashlib.sha256(read_updater(out)).hexdigest() == RESULT_SHA256
    except (Exception, SystemExit):
        return False


def probe(port):
    """本体を調べる: {'found', 'ours', 'ver', 'build', 'data'}。found = USB で見える、ours = 書き込み部が答える、
    ver / build = プログラム ROM の版表示 (吸い出しの命令で読む。読めなければ None)、data = データ ROM の (版, 番号)"""
    r = {'found': False, 'ours': False, 'ver': None, 'build': None, 'data': None}
    try:
        m = open_module(port)
    except NotFound:
        return r
    r['found'] = True
    try:
        got = {}
        for _ in range(2):
            got = prog_hashes(m)
            if len(got) == 256 or not got:          # まったく答えなければ 1 回で見切る
                break
        r['ours'] = len(got) == 256
        lit = dump_ask(m, 0, 0x29ae00, 1).get(0) if r['ours'] else None    # VERSION 画面の 2 つの読み出し関数の番地 (0x29ae78 / 0x29ae7c)
        if lit:
            vals = []
            for off in (0x78, 0x7c):
                a = struct.unpack('>I', lit[off:off + 4])[0]
                blk = dump_ask(m, 0, a & ~0xff, 1).get(0)
                q = blk[a & 0xff:(a & 0xff) + 10] if blk and (a & 0xff) <= 0xf6 else b''
                vals.append(struct.unpack('>H', q[8:10])[0] if q[:8] == bytes.fromhex('9002000b00090009') else None)
            r['ver'], r['build'] = vals
        r['data'] = data_version(m) if r['ours'] else None
    finally:
        m.close()
    return r


def bcd(v):
    return int(f'{v:x}') if v is not None and f'{v:x}'.isdigit() else None


def roms_done(romdir):
    """SC8850_ROM に吸い出しがそろっているか (内蔵 ROM と波形 ROM は既知の中身、データ ROM は大きさだけ)"""
    def sha_of(n):
        f = os.path.join(romdir, n)
        return hashlib.sha256(open(f, 'rb').read()).hexdigest() if os.path.isfile(f) else None
    d = os.path.join(romdir, 'sc8850_data.bin')
    return (sha_of('sc8850_boot.bin') == ROM_SHA['boot'] and sha_of('sc8850_wave.bin') == ROM_SHA['wave']
            and os.path.isfile(d) and os.path.getsize(d) == DSIZE)


def wizard(a):
    """引数なしで開いたとき: 本体の状態を見て、書き込み・更新・吸い出し・データ ROM の書き換えを順に進める"""
    here = os.path.dirname(os.path.abspath(__file__))
    romdir = os.path.join(here, 'SC8850_ROM')
    num = int(NAME[1:])
    img = None
    ui_title()
    while True:
        ui_step('本体を確かめています (USB)')
        dev = probe(a.port)
        if not dev['found'] or not dev['ours']:
            if dev['found']:
                ui_warn('USB で SC-8850 が見つかりましたが、書き込み部が答えません (純正か、別の系統の改造版です)')
            else:
                ui_warn('USB で SC-8850 が見つかりません')
                ui_info('改造版が入っているなら、USB ケーブルと背面のスイッチ (USB) を確かめてください')
            if not ui_ask(f'DIN で {NAME} を書き込みますか？'):
                raise Cancelled()
            ui_step(f'{NAME} を用意しています')
            img = img or load_image(here)
            out = os.path.join(here, 'SC8850_' + NAME)
            if updater_ok(out):
                ui_ok(f'改造版のアップデーターは生成済みです (SC8850_{NAME})')
            else:
                write_updater(img, out, True)
                ui_ok(f'改造版のアップデーターを生成しました (SC8850_{NAME})')
            din_flow(img, a)
            continue
        ver, build = dev['ver'], bcd(dev['build'])
        if ver is None:
            ui_warn('同じ系統の改造版が入っていますが、版を読めません (G0001〜G0003)')
            ui_info('この版からは USB で更新できません。DIN で書き込んでください')
            if not ui_ask(f'DIN で {NAME} を書き込みますか？'):
                raise Cancelled()
            ui_step(f'{NAME} を用意しています')
            img = img or load_image(here)
            din_flow(img, a)
            continue
        label = f'Version {ver:04X} / Build {build:04d}' if build is not None else f'Version {ver:04X}'
        if ver == 0x113A and build == num:
            ui_ok(f'{NAME} が入っています ({label})')
            break
        if ver == 0x113A and build is not None and build > num:
            ui_warn(f'この道具 ({NAME}) より新しい版が入っています ({label})')   # 書き戻すかを聞く (既定はいいえ、2026-12-19)
            if not ui_ask(f'USB で {NAME} に書き戻しますか？', default=False):
                ui_info('何もせずに終わります')
                return
            ui_step(f'{NAME} に書き戻しています (USB)')
        else:
            ui_warn(('古い汎用版' if ver == 0x113A else '開発版') + f'が入っています ({label})')
            if not ui_ask(f'USB で {NAME} に更新しますか？'):
                raise Cancelled()
            ui_step(f'{NAME} に更新しています (USB)')
        img = img or load_image(here)
        if not prog_write(img, a.port):
            raise SystemExit('書いたあとのハッシュが合いません')
        ui_ok(f'{NAME} に更新しました')
    # ROM の吸い出し
    ui_step('ROM の吸い出し')
    dv = dev['data']
    if roms_done(romdir):
        ui_ok('吸い出し済みです (SC8850_ROM)')
    elif ui_ask('本体の ROM を吸い出して保存しますか？ (約 8 分)'):
        prog = None
        try:
            src = find_input(here, __file__)
            prog = read_updater(src) if src else None
            prog = prog if prog and hashlib.sha256(prog).hexdigest() == STOCK_SHA256 else None
        except (Exception, SystemExit):
            prog = None
        if dump_all(romdir, a.port, prog):
            ui_ok('吸い出して SC8850_ROM に保存しました (すべて既知の中身と一致)')
        elif dv and dv[0] != 0x0112 and roms_done(romdir):
            ui_ok('吸い出して SC8850_ROM に保存しました (データ ROM は書き換え済みの中身です)')
        else:
            ui_warn('吸い出して保存しましたが、既知の中身と違うものがあります')
    else:
        ui_info('吸い出しは行いませんでした')
    # データ ROM
    ui_step('データ ROM')
    if dv is None:
        ui_warn('データ ROM の版を読めませんでした')
    elif dv[0] == 0x0112:
        ui_info('データ ROM は純正のままです。書き換えると、XG の音色・ドラム・キットの選び方と音色ごとの大きさの補いが働きます (推奨)')
        dfile = os.path.join(romdir, 'sc8850_data.bin')
        stock_ok = os.path.isfile(dfile) and hashlib.sha256(open(dfile, 'rb').read()).hexdigest() == DATA_STOCK_SHA256
        if not DATA_PATCH.strip():
            ui_info('この版にはデータ ROM の差分がありません')
        elif not stock_ok:
            ui_info('書き換えには純正のデータ ROM の吸い出し (SC8850_ROM/sc8850_data.bin) が要ります。先に吸い出してください')
        elif ui_ask('データ ROM を書き換えますか？ (約 1 分)'):
            if data_write(dfile, a.port):
                ui_ok('データ ROM を書き換えました')
            else:
                raise SystemExit('書いたあとのデータ ROM の照合が合いません')
    elif dv[0] == 0x112A:
        ui_ok(f'データ ROM は書き換え済みです (版 112A、番号 {dv[1]:04X})')
    else:
        ui_ok(f'データ ROM は書き換え済みです (版 {dv[0]:04X}、番号 {dv[1]:04X})' +
              ('。中身は ' + NAME + ' のものと同じです' if dv == (0x112C, 0x0003) else ''))
    end_line()
    print()
    print('  ' + col(' もう何もすることはありません。 ', '1;30;42'))


def din_flow(img, a):
    ui_step('DIN で書き込みます')
    din_checks()
    port = pick_port_ui()
    din_ready()
    ui_info('書き込んでいます。途中で電源を切ったり、ケーブルを抜いたりしないでください (約 8 分)')
    din_send(img, port, True, a.erase_wait)
    end_line()
    ui_ok('書き込みが終わりました')
    ui_info('本体の電源を切り、背面のスイッチを USB にして USB ケーブルをつなぎ、電源を入れてください')
    ui_enter('立ち上がったら')


def pick_port_ui():
    m = midi()
    try:
        names = m.outputs()
    finally:
        m.close()
    if not names:
        raise NotFound('MIDI の出力ポートがありません')
    for i, n in enumerate(names):
        print(f'          {col(str(i), "36")}: {n}')
    while True:
        s = ui_input('DIN で送る MIDI の出力ポートの番号').strip()
        if s.isdigit() and int(s) < len(names):
            return s
        if not sys.stdin.isatty() and not s:
            raise SystemExit('ポートが選ばれませんでした')


RESULT_TEXT = {'成功': ('完了しました', '1;32'), '中止': ('中止しました', '1;33'), '見つからない': ('見つかりませんでした', '1;33'),
               '不一致': ('終わりましたが、照合が合いません', '1;33'), '失敗': ('失敗しました', '1;31')}


def end(word, why=None):
    """結果 (成功 / 中止 / 見つからない / 不一致 / 失敗) と、あればその理由"""
    end_line()
    text, c = RESULT_TEXT[word]
    print()
    print('  ' + col(f'[{word}]', c) + ' ' + text + (f' ({why})' if why else ''))


def wait_close():
    if len(sys.argv) <= 1 and os.name == 'nt':      # ダブルクリックで開いた窓は、読めるように閉じる前に待つ
        try:
            input('\n  Enter で閉じます')
        except EOFError:
            pass


def main():
    """表示は結果の 1 語だけ (成功 / 失敗 / 見つからない、吸い出しで既知の中身と違えば 不一致)。--ports はポートの一覧"""
    ap = argparse.ArgumentParser(description=f'SC-8850 改造ファームウェア {NAME} を純正アップデーターから作る・流す、ROM を吸い出す')
    ap.add_argument('stock', nargs='?', help='SC8850_MIDI.exe か、それを解いたフォルダー (省くと、この道具と同じフォルダーから探す)')
    ap.add_argument('out', nargs='?', help='出力フォルダー')
    ap.add_argument('--skip-ff', action='store_true', help='FF だけのメッセージを省く (約 8 分)')
    ap.add_argument('--bin', action='store_true', help='改造版の像も書き出す')
    ap.add_argument('--ports', action='store_true', help='MIDI の出力ポートの一覧')
    ap.add_argument('--din', metavar='PORT', help='作った改造版を、この MIDI 出力ポート (番号か名前の一部) から DIN で本体へ流す')
    ap.add_argument('--dump', nargs='?', const='', metavar='DIR', help='本体 (この改造版が入ったもの、USB) から ROM を吸い出す')
    ap.add_argument('--port', help='吸い出し・データ ROM の書き換えに使う本体の USB のポート (名前の一部、省くと自動)')
    ap.add_argument('--data', nargs='?', const='', metavar='FILE', help='吸い出したデータ ROM (純正) に差分を当てて本体へ USB で書く')
    ap.add_argument('--usb', action='store_true', help='同じ系統の改造版が入った本体へ、USB で違う所だけを書く')
    ap.add_argument('--erase-wait', type=float, default=ERASE_WAIT, help=argparse.SUPPRESS)
    a = ap.parse_args()
    try:
        if len(sys.argv) <= 1:                       # 引数なし (ダブルクリックなど): 本体の状態を見て順に進める
            wizard(a)
            wait_close()
            return
        if a.ports:
            list_ports()
            return
        if a.data is not None:
            if not data_write(a.data or None, a.port):
                end('不一致')
                sys.exit(3)
        elif a.dump is not None:
            outdir = a.dump or os.path.join(os.path.dirname(os.path.abspath(__file__)), 'SC8850_ROM')
            here = os.path.dirname(os.path.abspath(__file__))
            prog = None
            try:                                     # 道具のフォルダーに純正があれば、そこから sc8850_program.bin を作る
                src = find_input(here, __file__)
                if src is not None:
                    prog = read_updater(src)
                    if hashlib.sha256(prog).hexdigest() != STOCK_SHA256:
                        prog = None
            except Exception:
                prog = None
            if not dump_all(outdir, a.port, prog):
                end('不一致')
                sys.exit(3)
        else:
            run(a)
    except Cancelled:
        end('中止')
        wait_close()
        sys.exit(4)
    except NotFound as e:
        end('見つからない', str(e) if e.args and not os.sep in str(e) else None)
        wait_close()
        sys.exit(2)
    except SystemExit as e:
        if e.code in (0, 3, None):
            raise
        end('失敗', e.code if isinstance(e.code, str) else None)
        wait_close()
        sys.exit(1)
    except KeyboardInterrupt:
        end('中止')
        sys.exit(4)
    except Exception as e:
        end('失敗', f'{type(e).__name__}: {e}')
        wait_close()
        sys.exit(1)
    end('成功')


if __name__ == '__main__':
    main()
