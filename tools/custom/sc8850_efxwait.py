#!/usr/bin/env python3
"""EFX の設定の空ループの待ちを実時間で打ち切る (2026-10-20、jks_main.mid の 3:08 で A02 が鳴らない件)。

EFX の種類ごとの関数 (Reverb は 0x26b648 ほか 17 か所の定数) は、係数を書き直す前後に 0x2705b0 (r4 = n、内側 6 回の空ループを
n 回) で待つ。空いているときは n 1 つが約 145 ステート (n ÷ 194 ms: Reverb の種類を変えたときの 12500 / 15000 で 64 / 77 ms)。
EFCT タスクは優先度が低く、厚い曲では CPU がほとんど回ってこないので、この待ちが実時間で 7 倍ほどに延びる。
EFX の切り替えでは、出力を絞った後の段階 6 (0x270212) の中でこの関数が走るので、その間パートの音が出ない
(jks_main.mid: 3 Tap Delay → Reverb で約 1 秒。純正でも同じ。local/analysis/jks_bigraw/README.md)。

改造: 0x2705b0 の頭を、空きフラッシュの WAIT への飛び先に書き換える (mov.l @(定数),r0 ; jmp @r0)。WAIT は
  - 待ちの長さ L = (n >> 8) + (n >> 10) + (n >> 12) + 2 ms (n ÷ 194 ms 以上)
  - 1 ms の刻み (RTOS の 0xfffff004、内蔵 ROM の 1 ms 割り込み 0x2e50 が数える) が L 進むか、
    純正とほぼ同じ回数 (内側 9 回の dt ループ x n) を回り終えるか、早い方で抜ける。割り込みが止まっていても回数で必ず抜ける
  - 使うのは純正と同じ r0 / r1 / r4 (r2 / r3 は積んで戻す)。n = 0 はすぐ戻る (純正は 2^32 回回る。呼び出しにない)

    local/venv/bin/python tools/custom/sc8850_efxwait.py > patch.txt      (xptrace の progpatch 行)
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
import sc8850_resetfast as RS  # noqa: E402

BASE = 0x200000
ORG, LIMIT = 0x2de400, 0x2de500             # 空きフラッシュ (0x2de294-0x2e0000 は純正もどのビルドも 0xff、resetfast は 0x2dec00-)
DELAY = 0x2705b0                            # 純正の空ループ (0x2705c8 の定数 6 まで)
DELAY_ORIG = bytes.fromhex('e10074ffd00470ff88008bfc000934108bf70009000b000900000006')
TICK = 0xfffff004                           # RTOS の 1 ms の刻み (32 ビット)
INNER = 7                                   # 内側の dt ループの回数 (回数で抜けるとき純正より少し長く: n 1 つ約 155 ステート、純正 145)


def wait():
    a = RS.Asm(ORG)
    a.w += [0x2f26, 0x2f36]                 # r2, r3 を積む
    a.lit(3, TICK)
    a.w += [0x6232]                         # mov.l @r3,r2 : 始めの刻み
    a.w += [0x6143, 0x4119, 0x6013, 0x4009, 0x310c, 0x4009, 0x310c, 0x7102]
    #        mov r4,r1 ; shlr8 r1 ; mov r1,r0 ; shlr2 r0 ; add r0,r1 ; shlr2 r0 ; add r0,r1 ; add #2,r1  (r1 = L)
    a.w += [0x2448]                         # tst r4,r4
    a.br(0x89, 'done')                      # n = 0
    a.label('outer')
    a.w += [0xe000 | INNER]                 # mov #INNER,r0
    a.label('inner')
    a.w += [0x4010]                         # dt r0
    a.br(0x8b, 'inner')
    a.w += [0x6032, 0x3028, 0x3012]         # mov.l @r3,r0 ; sub r2,r0 ; cmp/hs r1,r0 (経った ms >= L)
    a.br(0x89, 'done')
    a.w += [0x4410]                         # dt r4
    a.br(0x8b, 'outer')
    a.label('done')
    a.w += [0x63f6, 0x000b, 0x62f6]         # r3 を戻す ; rts ; r2 を戻す
    code = a.finish()
    assert ORG + len(code) <= LIMIT
    return code


def hook():
    """0x2705b0 に置く飛び先 (WAIT へ跳ぶ): mov.l @(0x2705b8),r0 ; jmp @r0 ; nop ; nop ; .long WAIT"""
    return bytes.fromhex('d001402b00090009') + ORG.to_bytes(4, 'big')


def image_patches(img=None):
    if img is not None:
        assert bytes(img[DELAY - BASE:DELAY - BASE + len(DELAY_ORIG)]) == DELAY_ORIG, '待ちのループが違う'
    return [(ORG - BASE, wait()), (DELAY - BASE, hook())]


def script_lines(img=None):
    return [f'progpatch {o:x} ' + ' '.join(f'{b:02x}' for b in d) for o, d in image_patches(img)]


if __name__ == '__main__':
    print('\n'.join(script_lines()))
