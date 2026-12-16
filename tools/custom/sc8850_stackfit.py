#!/usr/bin/env python3
"""ASGN のスタックを内蔵 RAM に戻す (2026-10-21、発音の遅れのチューンナップ)。

Build 0010 の sc8850_servram.py は、SERV / PRON の熱いコードを入れるために USB0 / ASGN / SCRX のスタックを DRAM
(0x107f000-0x107f600) へ移した。ASGN (ボイスの割り当て) は関数呼び出しが多く、退避と復帰が DRAM に行くので、
ノート・オンの塊が重くなった (合成の試験 tools/firmware/sc8850_burstbench.py の 32 音・奪い取りありで 65.7 → 76.4 ms)。

内蔵 RAM の残り: servram の像は 0xfffff374-0xfffff810 (1180 B)。その後ろ 0xfffff810-0xfffffbf4 (996 B) を、測った最大
(64 パートのデモ 60 s: ASGN 308 B、PRON 208 B、SERV 224 B、割り込みはそのときのタスクのスタックに積まれる分を含む) に
余裕を足して 3 つに分け直す:
  ASGN 0xfffff810-0xfffff9a4 (404 B、0088 から servram の像の実際の終わり 0xfffff7c8 から: 476 B)、PRON 0xfffff9a4-0xfffffac4 (288 B)、SERV 0xfffffac4-0xfffffbf4 (304 B)
(一度 380 / 300 / 316 にしたら、ASGN が 64 パートのデモで内蔵 RAM の 320 B まで使い、余裕が 56 B だったので配分を直した)
タスクの表 0x201008 (初めの SP) と番兵の表 0x220bd0 (境目の番地と名前: 起動の 0x220b78 が書き、アイドルの 0x220ba2 が確かめる) を合わせる。
起動時の 0x220b78 は 0xfffff374-0xfffffbf4 を 0x20202020 で埋めてから番兵を書き、そのあと servram のローダーが像を写す。

    local/venv/bin/python tools/custom/sc8850_stackfit.py > patch.txt      (xptrace の progpatch 行、servram の上に)
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
import sc8850_servram as SR  # noqa: E402

BASE = 0x200000
CODE_END_MAX = int(os.environ.get("SF_CODE_END_MAX", "0xfffff848"), 16)                   # servram の像の終わりの上限 (2026-10-21 Build 0099: 0xfffff810 → 0x820。ASGN のスタック 388 B 以上、最大 312 B)


def code_end(img=None):
    """servram の像の実際の終わり (4 B 境界)。0087 から像が枠より短いので、その分 ASGN のスタックを下に広げる (2026-10-21:
    43 曲で ASGN 最大 332 B、割り込みと切り替えの重なりの余裕を取る)"""
    if img is None:
        return CODE_END_MAX
    import sc8850_speedup as SU
    su = bytearray(img)
    for a, d in SU.patches(su):
        su[a - BASE:a - BASE + len(d)] = d
    data, _ = SR.ram_image(bytes(su))
    end = SR.RAM_LO + ((len(data) + 3) & ~3)
    assert end <= CODE_END_MAX
    return end


CODE_END = CODE_END_MAX
ASGN_TOP, PRON_TOP, SERV_TOP = 0xfffff9bc, 0xfffffad4, 0xfffffbf4   # (2026-10-21 Build 0103: 0x9a4 / 0xac4 から 16 B 上へ。SERV 304 → 288 B
                                                                     #  (最大 224 B) の分を ASGN に回す。servram の像が 0xfffff828 まで伸びた)
                                                                     # (Build 0104: さらに PRON 288 → 280 B (最大 212 B) から 8 B を ASGN へ。像は 0xfffff840 まで。
                                                                     #  43 曲で ASGN 最大 328 / 380 B、PRON 212 / 276 B、SERV 224 / 284 B)
# 番兵の表の項目 (番号: 新しい番地)。名前はそのまま (境目の下のスタックの名前とは限らない純正の並び)
GUARDS = {3: CODE_END, 5: ASGN_TOP, 6: PRON_TOP}


def image_patches(img=None):
    if img is not None:
        rd = lambda a: int.from_bytes(img[a - BASE:a - BASE + 4], 'big')
        assert rd(SR.TASK_TABLE + 20 * SR.TASKS['SERV'] + 4) == SERV_TOP
        assert rd(SR.TASK_TABLE + 20 * SR.TASKS['PRON'] + 4) == 0xfffffa40
    out = []
    for name, top in (('ASGN', ASGN_TOP), ('PRON', PRON_TOP)):
        out.append((SR.TASK_TABLE + 20 * SR.TASKS[name] + 4 - BASE, top.to_bytes(4, 'big')))
    guards = dict(GUARDS)
    guards[3] = code_end(img)
    for k, addr in guards.items():
        out.append((SR.GUARD_TABLE + 8 * k - BASE, addr.to_bytes(4, 'big')))
    return out


def script_lines(img=None):
    return [f'progpatch {o:x} ' + ' '.join(f'{b:02x}' for b in d) for o, d in image_patches(img)]


if __name__ == '__main__':
    print('\n'.join(script_lines()))
