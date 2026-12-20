#!/usr/bin/env python3
"""エミュで MIDI を鳴らしている間に、SC-8850 のファーム自身のエラーの報告を見つける。表明 (assertion) の
メッセージ (parameter not found / over range、icon number invalid / not found、NULL pointer) は、
ファームが起動時に RAM 0x10602c0-0x10603b0 へ写す書式の型で、表明が働いたときにだけ読まれる。
警告の定義 (SYSTEM ERROR!、MIDI Buffer Full!、MIDI Offline!、BULK DATA
Load Error!、BULK DATA DEVICE ID Error!、No Drum Set) は RAM 0x1060184-0x1060298 にある。
ファームのコードがどちらかの範囲を読めば、それがエラーの報告。
MIDI / USB の入力の状態の吹き出し (MIDI Buff. Full、MIDI Off Line、...、No Drum Set) は、どちらの範囲も読まない別の道を通る:
0x289554 がプログラム ROM 0x2782e8-0x2783a6 の文字列を 0x2950aa へ渡し、0x2950aa がその番地を
今の吹き出しとして RAM 0x1060298 へ蓄える。この書き込みを見張り、('popup', text) として報告する (普通の USB On Line、
Completed.、User Inst Writing... は除く)。
さらに 'rangescan' が、走りの終わりにすべてのパラメーター ID x 副番号 (パート) について、ファーム自身の値の読み出し (0x296d52) と
範囲の引き (0x297ce4) を呼ぶ。だから、そのパラメーターを描く画面が一度もなくても範囲の外の状態を
捕まえられる (0x296d0a の表明は表示のコードからしか働かない)。これに当たったものは ('range', 'pid/sub value [lo,hi]') として報告する。
CPU のエラーの例外 (不正な命令、スロットの不正命令、CPU/DMA のアドレスエラー、TRAPA) とリセット
(XPTRACE_EXC) は ('exception', 'vec N @pc') として報告する。普通に動いていれば 1 つも起きない。

    from sc8850_errwatch import run_watch
    hits, screen0 = run_watch(['midi f0 43 10 4c 00 00 7e 00 f7', 'wait 16000', ...])
"""
import collections
import os
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
import xp_probe as X  # noqa: E402

TEMPLATES = (0x10602c0, 0x10603b0)
ALERTS = (0x1060184, 0x1060298)
# 型のちょうどのバイトの範囲 (プログラム ROM 0x29d718-0x29d800 の RAM の写し)。その間の
# 語 (0x1060342-0x1060349) は普通の変数
NAMES = [(0x10602c0, 0x10602e5, 'icon number invalid'), (0x10602e5, 0x1060321, 'icon number not found'),
         (0x1060321, 0x1060342, 'NULL pointer'), (0x106034a, 0x1060379, 'parameter not found'),
         (0x1060379, 0x10603a9, 'parameter over range')]
# 書き込みの見張り 1 つで、画面の要求の語 (0x105fe6e、0 = 画面 0) と今の吹き出し (0x1060298) の両方を覆う
SCREEN, POPUP = 0x105fe6e, 0x1060298
WRITEPC = f'{SCREEN:x} {POPUP + 4:x}'
# 吹き出しの文字列 (プログラム ROM、改造版でも同じ)。None = 普通のメッセージで、報告しない
POPUPS = {0x2782e8: 'MIDI Off Line', 0x2782fb: 'MIDI Buff. Full', 0x27830e: 'MIDI Hardware Err', 0x278321: 'Checksum Error',
          0x278334: 'USB Off Line', 0x278347: None, 0x27835a: 'USB Hardware Error', 0x27836d: 'No Instrument',
          0x278380: 'No Drum Set', 0x278393: None, 0x2783a6: None}


def classify(addr):
    if ALERTS[0] <= addr < ALERTS[1]:
        return 'alert #%d' % ((addr - 0x1060190) // 44) if addr >= 0x1060190 else 'alert'
    for a, b, n in NAMES:
        if a <= addr < b:
            return n
    return None


def watch_writes(stderr):
    """XPTRACE_WRITEPC=WRITEPC のときのドライバーの stderr から: (('popup', text) の Counter, 画面 0 が要求されたか)。"""
    kinds, screen0 = collections.Counter(), False
    for l in stderr.splitlines():
        if not l.startswith('W '):
            continue
        f = l.split()
        a, v = int(f[2], 16), int(f[4], 16)
        if a == SCREEN and v == 0:
            screen0 = True
        elif a == POPUP and f[3] == '4' and v:
            text = POPUPS.get(v, f'unknown popup {v:x}')
            if text:
                kinds[('popup', text)] += 1
    return kinds, screen0


def run_watch(lines, env=None, extra_wait=32000, scan=True):
    """スクリプトを走らせる。返すのは (読まれたエラーの種類の Counter, 画面 0 が要求されたか)。"""
    tr = tempfile.mktemp()
    e = dict(os.environ, XPTRACE_READPC=f'{ALERTS[0]:x} {TEMPLATES[1]:x}', XPTRACE_WRITEPC=WRITEPC, XPTRACE_EXC='1')
    e.update(env or {})
    p = subprocess.run([X.DRIVER, X.ROMS, X.WAVE, tr], input='\n'.join(['writes 0'] + list(lines) + [f'wait {extra_wait}', 'readpc 0 0'] + (['rangescan 0 400 0 63', 'rangescan 900 930 0 0'] if scan else [])) + '\n',
                       text=True, capture_output=True, env=e)
    kinds = collections.Counter()
    if os.path.exists(tr):
        for l in open(tr):
            if l.startswith('P '):
                _, a, pc, n = l.split()
                a = int(a, 16)
                k = classify(a)
                if k:
                    kinds[(k, pc)] += int(n)
        os.remove(tr)
    for l in p.stdout.splitlines():
        if l.startswith('R '):
            pid, sub, v, lo, hi = map(int, l.split()[1:6])
            kinds[('range', f'{pid}/{sub} {v} [{lo},{hi}]' + (' hang' if 'hang' in l else ''))] += 1
    for l in p.stderr.splitlines():
        if l.startswith('X '):
            _, _, v, pc = l.split()
            kinds[('exception', f'vec {v} @{pc}')] += 1
    popups, screen0 = watch_writes(p.stderr)
    kinds.update(popups)
    return kinds, screen0
