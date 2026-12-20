#!/usr/bin/env python3
"""配布物を作る: 改造ファームウェアの像を、Roland 純正のプログラム・アップデーターからの差分として書き出す。

配布物は 1 本の Python スクリプト (標準ライブラリだけ、ひな形は tools/custom/dist_patcher_template.py)。純正のアップデーターを
読んで像に戻し、SHA-256 で純正と確かめ、差分を当て、改造版の MIDI アップデーターを書き出す。差分は次の 2 種類の操作だけで、
純正の像と同じ場所に同じバイトがある部分は持たない:
  C 写し先 写し元 長さ   純正の像 (当てる前) の別の場所からの写し (移設・複製したコード、MINCOPY バイト以上の一致)
  D 写し先 長さ バイト列  新しいバイト
--irom で内蔵 ROM (アップデーターに入っていない) と一致する新しいバイトを数えて知らせる。

    local/venv/bin/python tools/custom/sc8850_dist.py IMAGE.bin OUT_DIR --name G0002 [--stock 純正の像.bin] [--irom sc8850_boot.bin]
        [--check local/firmware/stock_updater]

--exe: Windows 用の exe (tools/custom/dist_patcher_win.c、C ランタイムなしで XP 以降、32 ビット) も作る。i686-w64-mingw32-gcc が要る
(Homebrew の mingw-w64)。--check と一緒なら、Mac では動かせないので exe の中の差分が Python 版と同じことだけ確かめる。

--mac: Mac 用のコマンド (exe と同じ C を tools/custom/dist_win_shim/ の層で、winmm は CoreMIDI。Apple シリコンだけ、macOS 11 以降)。
--check / --sfx と一緒なら、Mac 版でも作り直して比べる。

--sfx: 同じ検査を Roland の配布の自己解凍ファイル (SC8850_MIDI.exe) から行う。

--check: 書き出したスクリプトを純正アップデーターのフォルダーに対して実行し、像と MIDI アップデーターが
tools/custom/sc8850_make_updater.py で作ったものとバイト単位で同じことを確かめる。
"""
import argparse
import base64
import hashlib
import os
import struct
import subprocess
import sys
import tempfile
import zlib

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
import paths  # noqa: E402

TOOLS = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.normpath(os.path.join(TOOLS, '..', '..'))
TEMPLATE = os.path.join(TOOLS, 'dist_patcher_template.py')
WIN_SRC = os.path.join(TOOLS, 'dist_patcher_win.c')
MINGW = 'i686-w64-mingw32-gcc'
MINCOPY = 8                 # 写しにする最短の一致 (これより短い一致は新しいバイトとして持つ)
KEY = 8


def index(src):
    """KEY バイトの並び → 現れる位置 (最大 8 か所)"""
    d = {}
    for i in range(len(src) - KEY + 1):
        lst = d.setdefault(src[i:i + KEY], [])
        if len(lst) < 8:
            lst.append(i)
    return d


def longest(idx, src, new, i):
    """new[i:] と一致する src の最長の位置 (位置, 長さ)"""
    best = (None, 0)
    for j in idx.get(new[i:i + KEY], ()):
        n = KEY
        while i + n < len(new) and j + n < len(src) and src[j + n] == new[i + n]:
            n += 1
        if n > best[1]:
            best = (j, n)
    return best


def diff(stock, new):
    """純正との差分を命令の一覧で返す: [('C', dst, src, n) (純正から写す) | ('D', dst, bytes) (バイトをそのまま書く)]"""
    idx, ops, i, lit = index(stock), [], 0, None
    while i < len(new):
        if new[i] == stock[i]:
            lit, i = None, i + 1
            continue
        j, n = longest(idx, stock, new, i)
        if n >= MINCOPY:
            ops.append(('C', i, j, n))
            lit, i = None, i + n
            continue
        if lit is None:
            lit = ['D', i, bytearray()]
            ops.append(lit)
        lit[2].append(new[i])
        i += 1
    return [tuple(o) if o[0] == 'C' else ('D', o[1], bytes(o[2])) for o in ops]


def encode(ops, stock, new):
    out = bytearray(b'SC8850P1' + hashlib.sha256(stock).digest() + hashlib.sha256(new).digest())
    for o in ops:
        if o[0] == 'C':
            out += b'C' + struct.pack('>III', o[1], o[2], o[3])
        else:
            out += b'D' + struct.pack('>II', o[1], len(o[2])) + o[2]
    return bytes(out + b'E')


def apply(ops, stock):
    img = bytearray(stock)
    for o in ops:
        if o[0] == 'C':
            img[o[1]:o[1] + o[3]] = stock[o[2]:o[2] + o[3]]
        else:
            img[o[1]:o[1] + len(o[2])] = o[2]
    return bytes(img)


def irom_hits(ops, irom):
    """新しいバイトのうち、内蔵 ROM と 16 バイト以上一致する部分 [(写し先, 内蔵 ROM の番地, 長さ)]"""
    idx, out = index(irom), []
    for o in ops:
        if o[0] != 'D':
            continue
        d, i = o[2], 0
        while i + 16 <= len(d):
            j, n = longest(idx, irom, d, i)
            if n >= 16:
                out.append((o[1] + i, j, n))
                i += n
            else:
                i += 1
    return out


# 吸い出しの照合に使う既知の ROM の SHA-256 (中身は配らない)。実機の吸い出し (2026-10-18、local/rom/hwdump/) と一致した値。
# 波形は XP から見た並びの 32 MiB (local/rom/stock/sc8850_wave.bin)。ROM の置き場の名前に頼らないよう値で持つ
ROM_SHA256 = {
    '@SHA_BOOT@': 'dc5caf0841819fce6b9279af92b381a7211baa85822ef2bb1f9249296975ced0',
    '@SHA_DATA@': '48eeceb4dbba45b66e0d3f3c325896bc7913ba19bdf61c4a0690ae6f936cd863',
    '@SHA_WAVE@': '3cfac9db381527a4bc21033a297518c4122b0af392996b036bd38dbada4ba1e2',
}
STOCK_UPDATER = os.path.join(ROOT, 'local', 'firmware', 'stock_updater')   # 純正のアップデーター (2000/11/28) を解いたもの
STOCK_SHA256 = '19e670a82eebe4ff8610aab8013470a749d31a029483ce9e46ade85acdff5aab'


def rom_hashes():
    return dict(ROM_SHA256)


def stock_image(path=None):
    """純正のプログラムの像: path (像のファイル) か、なければ純正のアップデーターから配る道具と同じ読み方で作る。SHA-256 で確かめる"""
    if path:
        img = open(path, 'rb').read()
    else:
        import importlib.util
        spec = importlib.util.spec_from_file_location('dist_template', TEMPLATE)
        t = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(t)
        img = t.read_updater(STOCK_UPDATER)
    assert hashlib.sha256(img).hexdigest() == STOCK_SHA256, '純正の像ではない'
    return img


def data_blob(new_data):
    """データ ROM の差分: 'SC8850D1' 純正の SHA-256 結果の SHA-256、(番地 4 B、長さ 2 B、バイト列) の並び、長さ 0 で終わり。
    純正のデータ ROM は吸い出しの照合の値 (ROM_SHA256 の @SHA_DATA@) と同じもの (local/rom/stock/sc8850_data.bin)"""
    old = open(os.path.join(paths.ROMS, 'sc8850_data.bin'), 'rb').read()
    assert hashlib.sha256(old).hexdigest() == ROM_SHA256['@SHA_DATA@'] and len(new_data) == len(old)
    out = bytearray(b'SC8850D1' + bytes.fromhex(ROM_SHA256['@SHA_DATA@']) + hashlib.sha256(new_data).digest())
    o = 0
    while o < len(old):
        if old[o] == new_data[o]:
            o += 1
            continue
        e = o
        while e < len(old) and e - o < 0xffff and (old[e] != new_data[e] or old[e:e + 8] != new_data[e:e + 8]):
            e += 1
        out += struct.pack('>IH', o, e - o) + new_data[o:e]
        o = e
    return bytes(out + struct.pack('>IH', 0, 0))


DATA = None                 # --data: 配るデータ ROM の像 (なければデータ ROM の書き換えなし)


def script(name, stock, new, blob):
    b64 = base64.b64encode(zlib.compress(blob, 9)).decode()
    body = '\n'.join(b64[k:k + 100] for k in range(0, len(b64), 100))
    dbody, dsha = '', ''
    if DATA is not None:
        dd = open(DATA, 'rb').read()
        d64 = base64.b64encode(zlib.compress(data_blob(dd), 9)).decode()
        dbody, dsha = '\n'.join(d64[k:k + 100] for k in range(0, len(d64), 100)), hashlib.sha256(dd).hexdigest()
    s = open(TEMPLATE, encoding='utf-8').read()
    fname = f'sc8850_{name.lower()}.py'
    for k, v in (('@NAME_LOWER@', name.lower()), ('@NAME@', name), ('@SCRIPT@', fname),
                 ('@STOCK_SHA256@', hashlib.sha256(stock).hexdigest()), ('@RESULT_SHA256@', hashlib.sha256(new).hexdigest()),
                 ('@PATCH@', body), ('@DATA_PATCH@', dbody), ('@DATA_RESULT_SHA256@', dsha)) + tuple(rom_hashes().items()):
        s = s.replace(k, v)
    return fname, s


def patch_header(name, stock, new, blob):
    """exe に埋め込む patch_data.h の中身 (差分、照合値、吸い出しの照合に使う ROM の SHA-256)"""
    rows = ',\n'.join(', '.join(f'0x{b:02x}' for b in blob[k:k + 24]) for k in range(0, len(blob), 24))
    return (f'#define PATCH_NAME_W L"{name}"\n#define PATCH_NAME_LOWER_W L"{name.lower()}"\n'
            f'#define PATCH_EXE_W L"sc8850_{name.lower()}.exe"\n'
            f'#define STOCK_SHA256 "{hashlib.sha256(stock).hexdigest()}"\n#define RESULT_SHA256 "{hashlib.sha256(new).hexdigest()}"\n'
            + ''.join(f'#define {k.strip("@")} "{v}"\n' for k, v in rom_hashes().items()) +
            f'static const unsigned char patch_blob[{len(blob)}] = {{\n{rows}\n}};\n' + data_header())


def data_header():
    """データ ROM の差分 (圧縮しない) と照合値。--data がなければ空 (DATA_BLOB_N 0)"""
    if DATA is None:
        return '#define DATA_RESULT_SHA256 ""\n#define DATA_BLOB_N 0u\nstatic const unsigned char data_blob[1] = {0};\n'
    dd = open(DATA, 'rb').read()
    db = data_blob(dd)
    rows = ',\n'.join(', '.join(f'0x{b:02x}' for b in db[k:k + 24]) for k in range(0, len(db), 24))
    return (f'#define DATA_RESULT_SHA256 "{hashlib.sha256(dd).hexdigest()}"\n#define DATA_BLOB_N {len(db)}u\n'
            f'static const unsigned char data_blob[{len(db)}] = {{\n{rows}\n}};\n')


def shim_test(name, stock, new, blob, out, release=False):
    """同じ C のソースを、Windows API の置き換えの層 (tools/custom/dist_win_shim/、winmm は CoreMIDI) で Mac 向けに作る。
    release なら配る Mac 版 (sc8850_gNNNN_mac、arm64 だけ、macOS 11 以降、記号を落とす。Intel の Mac は考えない)"""
    tmp = tempfile.mkdtemp()
    open(os.path.join(tmp, 'patch_data.h'), 'w').write(patch_header(name, stock, new, blob))
    # Mac のディスクは大文字小文字を区別しないので、出力のフォルダー SC8850_GNNNN とぶつからない名前にする
    path = os.path.join(out, f'sc8850_{name.lower()}' + ('_mac' if release else '_shimtest'))
    shim = os.path.join(TOOLS, 'dist_win_shim')
    arch = ['-arch', 'arm64', '-mmacosx-version-min=11.0', '-Wl,-S', '-Wl,-x'] if release else []
    subprocess.run(['clang', '-O2', '-std=c99', '-Wall', '-Wno-unused-function', '-fno-builtin'] + arch + ['-I', shim, '-I', tmp, WIN_SRC,
                    os.path.join(shim, 'dist_win_shim.c'), '-framework', 'CoreMIDI', '-framework', 'CoreFoundation', '-o', path], check=True)
    return path


def mac_check(path, blob):
    """Mac 版: Apple シリコン向けで、差分がそのまま入っていること、使う枠組みが CoreMIDI / CoreFoundation と標準だけ"""
    d = open(path, 'rb').read()
    archs = subprocess.run(['lipo', '-archs', path], capture_output=True, text=True, check=True).stdout.split()
    libs = [l.split()[0] for l in subprocess.run(['otool', '-L', path], capture_output=True, text=True, check=True).stdout.splitlines()
            if l.startswith('\t')]          # CPU ごとの見出し行 (字下げなし) は除く
    libs = sorted({os.path.basename(l) for l in libs})
    print(f'mac: {os.path.getsize(path)} バイト、CPU {archs}、差分を含む {blob in d}、使うもの {libs}')
    assert blob in d and archs == ['arm64'] and set(libs) <= {'CoreMIDI', 'CoreFoundation', 'libSystem.B.dylib'}


def exe(name, stock, new, blob, out):
    """Windows 用の exe を作る (差分は patch_data.h として埋め込む)"""
    tmp = tempfile.mkdtemp()
    open(os.path.join(tmp, 'patch_data.h'), 'w').write(patch_header(name, stock, new, blob))
    path = os.path.join(out, f'sc8850_{name.lower()}.exe')
    subprocess.run([MINGW, '-O2', '-municode', '-std=c99', '-Wall', '-Wno-unused-function', '-finput-charset=UTF-8',
                    '-fno-builtin', '-fno-tree-loop-distribute-patterns', '-fno-stack-protector', '-march=i686', '-I', tmp, WIN_SRC,
                    '-o', path, '-nostdlib', '-Wl,-e,_start', '-Wl,--subsystem,console:5.01', '-Wl,--major-os-version,5',
                    '-Wl,--minor-os-version,1', '-s', '-lkernel32', '-lshell32', '-lwinmm', '-lwininet', '-lgcc'], check=True)
    return path


def exe_check(path, blob):
    """exe の中に差分がそのまま入っていること、読む DLL が kernel32 / shell32 / winmm / wininet (純正を取ってくる) だけで、XP 向けの版であること"""
    d = open(path, 'rb').read()
    dump = subprocess.run([MINGW.replace('gcc', 'objdump'), '-p', path], capture_output=True, text=True, check=True).stdout
    dlls = sorted(l.split(':')[1].strip() for l in dump.splitlines() if 'DLL Name' in l)
    ver = [l.split()[-1] for l in dump.splitlines() if l.startswith(('MajorSubsystemVersion', 'MinorSubsystemVersion'))]
    print(f'exe: {os.path.getsize(path)} バイト、差分を含む {blob in d}、DLL {dlls}、サブシステムの版 {".".join(ver)}')
    assert blob in d and set(x.lower() for x in dlls) <= {'kernel32.dll', 'shell32.dll', 'winmm.dll', 'wininet.dll'} and ver == ['5', '1']


def check(path, stock_dir, new, run=None):
    """書き出したスクリプト (run があればその命令、Mac 版など) を純正アップデーターに当て、像と MIDI アップデーターを
    sc8850_make_updater.py の出力と比べる"""
    tmp = tempfile.mkdtemp()
    for skip in (False, True):
        out, ref = os.path.join(tmp, f'out{int(skip)}'), os.path.join(tmp, f'ref{int(skip)}')
        subprocess.run((run or [sys.executable, '-I', path]) + [stock_dir, out, '--bin'] + (['--skip-ff'] if skip else []),
                       check=True, capture_output=True)
        img_path = os.path.join(tmp, 'new.bin')
        open(img_path, 'wb').write(new)
        subprocess.run([sys.executable, os.path.join(TOOLS, 'sc8850_make_updater.py'), img_path, ref, '--device', 'program']
                       + (['--skip-ff'] if skip else []), check=True, capture_output=True)
        names = sorted(f for f in os.listdir(ref))
        same = all(open(os.path.join(out, f), 'rb').read() == open(os.path.join(ref, f), 'rb').read() for f in names)
        binok = [f for f in os.listdir(out) if f.endswith('.bin')]
        binok = len(binok) == 1 and open(os.path.join(out, binok[0]), 'rb').read() == new
        print(f'検査 ({"Mac 版、" if run else ""}{"--skip-ff" if skip else "全部"}): アップデーター {len(names)} 本が同じ {same}、像が同じ {binok}')
        assert same and binok


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('image')
    ap.add_argument('out')
    ap.add_argument('--name', required=True, help='版の名前 (例 G0002)')
    ap.add_argument('--stock', help='純正の像 (省くと local/firmware/stock_updater から作る)')
    ap.add_argument('--irom', default=os.path.join(paths.ROMS, 'sc8850_boot.bin'))
    ap.add_argument('--exe', action='store_true', help='Windows 用の exe も作る')
    ap.add_argument('--mac', action='store_true', help='Mac 用のコマンドも作る (exe と同じ C、Apple シリコン)')
    ap.add_argument('--shim-test', metavar='DIR', help='exe と同じ C を試験用の層で Mac 向けに DIR へ作る (偽の本体と試す)')
    ap.add_argument('--sfx', help='Roland の配布の SC8850_MIDI.exe (LHA の自己解凍)。書き出したスクリプトでそこから作り直して比べる')
    ap.add_argument('--check', help='純正アップデーターのフォルダー (書き出したスクリプトで作り直して比べる)')
    ap.add_argument('--data', help='配るデータ ROM の像 (純正のデータ ROM からの差分を埋め込み、--data で本体へ USB で書けるようにする)')
    a = ap.parse_args()
    global DATA
    DATA = a.data
    stock, new = stock_image(a.stock), open(a.image, 'rb').read()
    assert len(stock) == len(new) == 0x100000
    ops = diff(stock, new)
    assert apply(ops, stock) == new
    blob = encode(ops, stock, new)
    nc = sum(o[3] for o in ops if o[0] == 'C')
    nd = sum(len(o[2]) for o in ops if o[0] == 'D')
    print(f'差分: 写し {sum(o[0] == "C" for o in ops)} 個 {nc} バイト、新しいバイト {sum(o[0] == "D" for o in ops)} 個 {nd} バイト、'
          f'差分 {len(blob)} バイト (圧縮 {len(zlib.compress(blob, 9))})')
    if a.irom and os.path.exists(a.irom):
        hits = irom_hits(ops, open(a.irom, 'rb').read())
        print(f'内蔵 ROM と一致する新しいバイト: {sum(h[2] for h in hits)} バイト ' +
              ' '.join(f'{0x200000 + d:#x}<-{s:#x}({n})' for d, s, n in hits))
    os.makedirs(a.out, exist_ok=True)
    fname, s = script(a.name, stock, new, blob)
    path = os.path.join(a.out, fname)
    open(path, 'w', encoding='utf-8').write(s)
    print(path)
    if a.exe:
        xp = exe(a.name, stock, new, blob, a.out)
        print(xp)
        exe_check(xp, blob)
    mac = None
    if a.mac:
        mac = shim_test(a.name, stock, new, blob, a.out, release=True)
        print(mac)
        mac_check(mac, blob)
    if a.shim_test:
        os.makedirs(a.shim_test, exist_ok=True)
        print(shim_test(a.name, stock, new, blob, a.shim_test))
    for src in filter(None, (a.check, a.sfx)):
        check(path, src, new)
        if mac:
            check(path, src, new, run=[mac])


if __name__ == '__main__':
    main()
