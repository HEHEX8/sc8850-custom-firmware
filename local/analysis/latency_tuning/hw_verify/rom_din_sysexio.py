#!/usr/bin/env python3
# 起動 ROM の書き換えの画面へ、プログラム / データの像を DIN で流す (sysexio 版、2026-10-21)。合言葉 (消去) は送らない:
# 本体は [F2] (プログラム) / [F3] (データ) + [EDIT][EXIT][MUTE] の画面で消去を終え、"Please play SMF" で待っている前提。
# 1 通 224 バイト (tools/custom/sc8850_make_updater.py の形)、125 ms おき、FF だけの通は省く (最後の通は送る)。
#   local/venv/bin/python local/analysis/latency_tuning/hw_verify/rom_din_sysexio.py program|data 像 出力ポート [--unlock | --from ブロック | --dry]
# 順: 書き換えの画面で --unlock (消去が始まる) → 「Please play SMF」になってから合言葉なしで流す
import hashlib, os, subprocess, sys, time
R = os.path.abspath(__file__).split('/local/')[0]
sys.path.insert(0, f'{R}/tools/custom'); sys.path.insert(0, f'{R}/tools')
import toolpath  # noqa
import sc8850_make_updater as MU
dev, path, port = sys.argv[1], sys.argv[2], sys.argv[3]
first = int(sys.argv[sys.argv.index('--from') + 1]) if '--from' in sys.argv else 0
img = open(path, 'rb').read()
base = MU.BASES[dev]
assert len(img) == {'program': 0x100000, 'data': 0x200000}[dev]
blocks = []
for blk in range(len(img) // 0x10000):
    msgs = []
    for off in range(blk * 0x10000, (blk + 1) * 0x10000, 224):
        d = img[off:min(off + 224, (blk + 1) * 0x10000)]
        if d == b'\xff' * len(d) and off + len(d) < len(img):
            continue
        msgs.append(MU.message(base + off, d))
    blocks.append(msgs)
print(f'{dev} {os.path.basename(path)} sha256 {hashlib.sha256(img).hexdigest()[:16]} 通 {sum(map(len, blocks))} 予定 {sum(map(len, blocks)) * 0.125 / 60:.1f} 分', flush=True)
if '--dry' in sys.argv:
    sys.exit()
if '--unlock' in sys.argv:                     # 合言葉だけ送って終わる (消去が始まる。erase.mid と同じ 16 バイト)
    r = subprocess.run([f'{R}/local/bin/sysexio', port, 'F041104500127F010000000001007FF7', 'listen:0.5'], capture_output=True, text=True)
    print('合言葉', '成功' if ' OUT ' in r.stdout else '失敗')
    sys.exit()
t0 = time.monotonic()
for k, msgs in enumerate(blocks):
    if k < first:
        continue
    args = []
    for m in msgs:
        args += [m.hex(), 'wait:75']          # sysexio は 1 通ごとに 50 ms 休む: 合わせて 125 ms
    r = subprocess.run([f'{R}/local/bin/sysexio', port, *args, 'listen:1.0'], capture_output=True, text=True)
    sent = r.stdout.count(' OUT ')
    print(f'ブロック {k:2d}: {sent} / {len(msgs)} 通  {time.monotonic() - t0:5.0f} s', flush=True)
    if sent != len(msgs):
        sys.exit('失敗')
print('成功')
