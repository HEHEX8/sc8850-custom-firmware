#!/usr/bin/env python3
"""開発版の実機の検証 (2026-10-21 に用意、実機は不在のあいだに作ったので未実行)。手順は同じ置き場の README.md。

    local/venv/bin/python local/analysis/latency_tuning/hw_verify/verify.py 命令 [引数]

命令:
  plan                 各段の書き換えの大きさと、DIN で 1 つ前に戻すメッセージ (din/*.json) を作る (実機は要らない)
  where                本体の中身がどの版かを、ページの検査和で調べる
  flash 版             USB で書き換える (sc8850_usbflash_send.py send、元は本体の今の版)。終わったら電源の入れ直しを待つ
  din 今の版 戻す版    背面スイッチを MIDI にして、DIN から差分を流して戻す (USB が使えなくなったとき)
  smoke 名前           すぐ確かめる: 版、SysEx の返事、ノートの音、起動の記録 (DIAG)。runs/名前/smoke.txt
  quick 名前           遅れの要点だけ (和音 8 / 32 音、奪い取り 32 音、空き 32 音)。runs/名前/
  full 名前            hw_b92 と同じ格子 (塊 3 場面 × 10、和音 7) と BENCH 5 種。runs/名前/
  songs 名前           曲を 60 s ずつ録る (デモ、Bad Apple、jks_main、WYED): 聴き比べ用。runs/名前/song_*.wav
  report               runs/ の結果を表にする (hw_b92 の 0092 と並べる)
"""
import json
import os
import re
import subprocess
import sys
import time

ROOT = os.path.abspath(__file__).split('/local/')[0]
os.chdir(ROOT)
sys.path.insert(0, 'tools')
import toolpath  # noqa: E402,F401
import sc8850_usbflash_send as H  # noqa: E402

D = 'local/analysis/latency_tuning/hw_verify'
PY = 'local/venv/bin/python'
CHAIN = [92, 100, 101, 102, 104]               # 入れる順 (0103 は比べた一長一短の 1 つなので入れない)
DIN_PORT = 'SC-8850 Capture MIDI Out 1'      # オーディオ・インターフェースの MIDI 出力 → SC-8850 の MIDI IN (0090 → 0088 で使った)
CAPTURE = ':SC-8850 Capture'
SMF_PORT = 'SC-8850 Part'
VENDOR = os.environ.get('VERIFY_USB') == 'vendor'   # 純正の測定 (2026-10-21)
SONGS = {'demo': 'local/hwtest/SC8850_64CH_DEMO.mid', 'badapple': 'local/songs/BadApple_SC-8850_v3.mid'}


def img(n):
    return f'local/builds/build{n}/R01678145_custom_b{n:04d}.bin'


def say(log, *a):
    s = ' '.join(str(x) for x in a)
    print(s, flush=True)
    if log:
        log.write(s + '\n')
        log.flush()


def plan():
    os.makedirs(f'{D}/din', exist_ok=True)
    for a, b in zip(CHAIN, CHAIN[1:]):
        old, new = open(img(a), 'rb').read(), open(img(b), 'rb').read()
        diff = [p for p in range(H.PAGES) if H.page_hash(old, p) != H.page_hash(new, p)]
        recs = H.records(new, diff, old)
        print(f'{a:04d} → {b:04d}: ページ {len(diff)}、{sum(len(d) for _, d in recs)} B')
        back = H.records(old, diff, new)        # b が入っている本体を a に戻す
        msgs, count, total = H.stage_messages(back)
        commit = H.dt1(H.COMMIT, H.sept(count, 3) + H.sept(total, 5))
        json.dump([m.hex(' ') for m in msgs] + [commit.hex(' ')], open(f'{D}/din/{b:04d}_to_{a:04d}.json', 'w'))
        print(f'  戻し {b:04d} → {a:04d}: {len(msgs) + 1} 通 → din/{b:04d}_to_{a:04d}.json')


def where():
    got = H.read_hashes(tries=3)
    if len(got) != H.PAGES:
        print('見つからない')
        return None
    for n in sorted({*CHAIN, 103}):
        new = open(img(n), 'rb').read()
        if all(got[p] == H.page_hash(new, p) for p in range(H.PAGES)):
            print(f'本体は Build {n:04d}')
            return n
    path, _ = H.find_base(got)
    print('本体は', os.path.relpath(path, ROOT) if path else '不明 (local/builds/ のどれとも一致しない)')
    return None


def flash(n):
    now = where()
    if now is None:
        sys.exit('失敗')
    r = subprocess.run([PY, 'tools/firmware/sc8850_usbflash_send.py', 'send', img(n), '--base', img(now)])
    sys.exit(r.returncode)


def din(now, back):
    path = f'{D}/din/{now:04d}_to_{back:04d}.json'
    msgs = json.load(open(path))
    args = []
    for m in msgs:
        args += [m, 'wait:200']
    print(f'{path}: {len(msgs)} 通を {DIN_PORT} へ (背面スイッチは MIDI に)')
    r = subprocess.run(['local/bin/sysexio', DIN_PORT, 'wait:800', *args, 'listen:0.5'], capture_output=True, text=True)
    print(r.stdout[-800:], r.stderr[-300:])
    print('画面に「Update complete!」が出たら電源を入れ直し、背面スイッチを USB に戻して `verify.py where` で確かめる')


def diag():
    for _ in range(3):
        try:
            for c, p in H.talk([H.dt1(6, b'\x00')], listen=1.0):
                if c == 6:
                    v = [sum((p[i + k] & 0x7f) << (7 * (4 - k)) for k in range(5)) for i in range(0, len(p) - 4, 5)]
                    ms = lambda x: round(x / 28224, 1)
                    return dict(total=ms(v[0]), e0=ms(v[3]), boots=v[2],
                                timeouts=[(v[4] >> (24 - 8 * k)) & 255 for k in range(4)] + [(v[5] >> (24 - 8 * k)) & 255 for k in range(3)],
                                stage=v[5] & 255)
        except RuntimeError:
            pass
        time.sleep(2)
    return None


def record(out, secs, play=None, sysex=None):
    ff = subprocess.Popen(['ffmpeg', '-hide_banner', '-loglevel', 'error', '-f', 'avfoundation', '-i', CAPTURE, '-t', str(secs),
                           '-ar', '32000', '-ac', '2', '-c:a', 'pcm_s24le', '-y', out])
    time.sleep(1)
    if play:                                   # VERIFY_USB=vendor: 純正 (Vendor の顔) へ libusb で (tools/hwtest/sc8850_vendorusb.py)
        if VENDOR:
            subprocess.run([PY, 'tools/hwtest/sc8850_vendorusb.py', 'play', play], capture_output=True)
        else:
            subprocess.run(['local/bin/smfplay', SMF_PORT, play], capture_output=True)
    if sysex:
        if VENDOR:
            subprocess.run([PY, 'tools/hwtest/sc8850_vendorusb.py', 'send', *sysex], capture_output=True)
        else:
            subprocess.run(['local/bin/sysexio', H.PORT, *sysex], capture_output=True)
    ff.wait()


def peak_db(path):
    import numpy as np
    b = open(path, 'rb').read()
    i = b.index(b'data') + 8
    v = np.frombuffer(b[i:], np.uint8)
    v = v[:len(v) // 6 * 6].reshape(-1, 3).astype(np.int32)
    x = v[:, 0] | v[:, 1] << 8 | v[:, 2] << 16
    x = np.where(x >= 1 << 23, x - (1 << 24), x)
    return 20 * np.log10(max(np.abs(x).max(), 1) / 2 ** 23)


def smoke(name):
    out = f'{D}/runs/{name}'
    os.makedirs(out, exist_ok=True)
    log = open(f'{out}/smoke.txt', 'a')
    say(log, '==', time.strftime('%Y-%m-%d %H:%M:%S'))
    if VENDOR:
        r = subprocess.run([PY, 'tools/hwtest/sc8850_vendorusb.py', 'send', 'f0 7e 10 06 01 f7', 'listen:1.0'], capture_output=True, text=True)
        say(log, '版', '純正 (Vendor の USB)', 'Identity の返事', r.stdout.strip() or r.stderr.strip())
    else:
        n = where()
        say(log, '版', n)
        r = subprocess.run(['local/bin/sysexio', H.PORT, 'f0 7e 10 06 01 f7', 'listen:1.0'], capture_output=True, text=True)
        say(log, 'Identity の返事', '成功' if ' IN ' in r.stdout else '失敗')
    gs = 'f0 41 10 42 12 40 00 7f 00 41 f7'
    record(f'{out}/smoke_note.wav', 4, sysex=[gs, 'wait:600', '90 3c 64', 'wait:800', '80 3c 00', 'wait:300',
                                               '91 40 64', 'wait:500', '81 40 00'])
    say(log, 'ノートの音 (最大 dBFS)', round(peak_db(f'{out}/smoke_note.wav'), 1), '(−40 より大きければ鳴っている)')
    if not VENDOR:
        say(log, '起動の記録 (DIAG)', diag())


def burst(out, log, name, args, secs):
    subprocess.run([PY, 'tools/hwtest/sc8850_hwburst.py', 'make', f'{out}/{name}.mid', *args], capture_output=True)
    record(f'{out}/{name}.wav', secs, play=f'{out}/{name}.mid')
    r = subprocess.run([PY, 'tools/hwtest/sc8850_hwburst.py', 'score', f'{out}/{name}.wav', f'{out}/{name}.mid.json'],
                       capture_output=True, text=True)
    say(log, name, (r.stdout + r.stderr).strip().splitlines()[-1:])


def measure(name, full):
    out = f'{D}/runs/{name}'
    os.makedirs(out, exist_ok=True)
    log = open(f'{out}/results.txt', 'a')
    say(log, '==', time.strftime('%Y-%m-%d %H:%M:%S'), '版', '純正 (Vendor の USB)' if VENDOR else where())
    if full:
        for m in ('steal', 'free', 'steal+off'):
            for k in (1, 2, 4, 8, 16, 24, 32, 40, 48, 60):
                burst(out, log, f'{m}_{k}', [str(k), '12', m], 18)
        for k in (1, 2, 4, 8, 16, 32, 60):
            burst(out, log, f'chord_{k}', [str(k), '12', 'free', '0', '2.0'], 29)
        for b, extra in () if VENDOR else (('plain', []), ('dma', ['--dma']), ('load', ['--load']), ('rx', ['--rx']), ('gap', ['--gap'])):
            r = subprocess.run([PY, 'tools/firmware/sc8850_bench.py', 'hw', *extra, '--out', f'{out}/bench_{b}.json'],
                               capture_output=True, text=True)
            say(log, 'BENCH', b, '失敗' if r.returncode else '成功', r.stdout.strip().splitlines()[-1:])
    else:
        for k in (8, 32):
            burst(out, log, f'chord_{k}', [str(k), '12', 'free', '0', '2.0'], 29)
        burst(out, log, 'steal_32', ['32', '12', 'steal'], 18)
        burst(out, log, 'free_32', ['32', '12', 'free'], 18)
        if not VENDOR:
            r = subprocess.run([PY, 'tools/firmware/sc8850_bench.py', 'hw', '--gap', '--out', f'{out}/bench_gap.json'], capture_output=True, text=True)
            say(log, 'BENCH gap', '失敗' if r.returncode else '成功', r.stdout.strip().splitlines()[-1:])


def songs(name):
    out = f'{D}/runs/{name}'
    os.makedirs(out, exist_ok=True)
    extra = {'jks_main': ROOT + '/local/songs/jks_main/jks_main.mid', 'wyed': ROOT + '/local/songs/WYED-M_k/WYED-M_k.mid'}
    for k, f in {**SONGS, **{k: v for k, v in extra.items() if os.path.exists(v)}}.items():
        send = [PY, 'tools/hwtest/sc8850_vendorusb.py', 'send'] if VENDOR else ['local/bin/sysexio', H.PORT]
        subprocess.run(send + ['f0 41 10 42 12 40 00 7f 00 41 f7', 'wait:500'], capture_output=True)
        # 60 s だけ録る (曲の再生は録音の終わりで打ち切る)
        ff = subprocess.Popen(['ffmpeg', '-hide_banner', '-loglevel', 'error', '-f', 'avfoundation', '-i', CAPTURE, '-t', '62',
                               '-ar', '32000', '-ac', '2', '-c:a', 'pcm_s24le', '-y', f'{out}/song_{k}.wav'])
        time.sleep(1)
        p = subprocess.Popen([PY, 'tools/hwtest/sc8850_vendorusb.py', 'play', f] if VENDOR else ['local/bin/smfplay', SMF_PORT, f],
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        ff.wait()
        p.terminate()
        p.wait()
        time.sleep(0.5)
        subprocess.run(send + ['b0 7b 00', 'b0 78 00'] + ([] if VENDOR else ['listen:0.1']), capture_output=True)
        print(k, '成功')


def report():
    rows = {}
    for src in ['local/analysis/latency_tuning/hw_b92/results.txt'] + sorted(
            f'{D}/runs/{d}/results.txt' for d in os.listdir(f'{D}/runs') if os.path.exists(f'{D}/runs/{d}/results.txt')):
        tag = '0092 (hw_b92)' if 'hw_b92' in src else src.split('/')[-2]
        for l in open(src):
            m = re.match(r"(\S+) .*?中央値 ([\d.]+)", l) or re.match(r"(\S+) .*?median ([\d.]+)", l)
            if m and not l.startswith('=='):
                rows.setdefault(m.group(1), {})[tag] = float(m.group(2))
    tags = sorted({t for r in rows.values() for t in r}, key=lambda t: (not t.startswith('0092'), t))
    print('| 場面 | ' + ' | '.join(tags) + ' |')
    print('|---|' + '---|' * len(tags))
    for k in sorted(rows):
        print(f'| {k} | ' + ' | '.join(f"{rows[k].get(t, '')}" for t in tags) + ' |')


if __name__ == '__main__':
    cmd = sys.argv[1] if len(sys.argv) > 1 else ''
    if cmd == 'plan':
        plan()
    elif cmd == 'where':
        where()
    elif cmd == 'flash':
        flash(int(sys.argv[2]))
    elif cmd == 'din':
        din(int(sys.argv[2]), int(sys.argv[3]))
    elif cmd == 'smoke':
        smoke(sys.argv[2])
    elif cmd in ('quick', 'full'):
        measure(sys.argv[2], cmd == 'full')
    elif cmd == 'songs':
        songs(sys.argv[2])
    elif cmd == 'report':
        report()
    else:
        print(__doc__)
