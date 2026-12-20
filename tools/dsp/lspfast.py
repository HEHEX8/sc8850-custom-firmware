#!/usr/bin/env python3
"""tools/dsp/liblspsim.dylib (gearmulator の LSP 解釈器、tools/dsp/build_lspsim.sh で作る) の ctypes の包み:
tools/dsp/lsp_sim.py と同じ模型で、約 1000 倍速い。

    from lspfast import Fast
    m = Fast(words)                 # 384 個のプログラムの語
    m.load_ring(view, accs)         # 任意。xptrace の 'lspring' が書く命令の見方で
    outL, outR = m.run(n, inL=None, inR=None)   # numpy の int32 の配列
    m2 = m.copy()
"""
import ctypes
import os

import numpy as np

_lib = ctypes.CDLL(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'liblspsim.dylib'))
_lib.sim_new.restype = ctypes.c_void_p
for name, args in (('sim_free', [ctypes.c_void_p]), ('sim_copy', [ctypes.c_void_p, ctypes.c_void_p]),
                   ('sim_set_words', [ctypes.c_void_p, ctypes.c_void_p]), ('sim_reset', [ctypes.c_void_p]),
                   ('sim_load_ring', [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p]),
                   ('sim_get_ring', [ctypes.c_void_p, ctypes.c_void_p]), ('sim_clear_eram', [ctypes.c_void_p]),
                   ('sim_set_eram', [ctypes.c_void_p, ctypes.c_void_p]), ('sim_exec_eram', [ctypes.c_void_p]), ('sim_force_exec_eram', [ctypes.c_void_p, ctypes.c_int]), ('sim_two_delay_slots', [ctypes.c_int]),
                   ('sim_run', [ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p])):
    getattr(_lib, name).argtypes = args


def two_delay_slots(on):
    """全体: 跳ぶ跳びは跳びの語の 2 命令後に着く (実機についての仮説)。"""
    _lib.sim_two_delay_slots(int(bool(on)))


def _ptr(a):
    return None if a is None else a.ctypes.data_as(ctypes.c_void_p)


class Fast:
    def __init__(self, words=None):
        self.h = _lib.sim_new()
        if words is not None:
            self.set_words(words)

    def __del__(self):
        if getattr(self, 'h', None):
            _lib.sim_free(self.h)

    def set_words(self, words):
        w = np.zeros(384, np.int32)
        w[:len(words)] = np.asarray(words, np.int64) & 0xffffff
        _lib.sim_set_words(self.h, _ptr(w))

    def copy(self):
        c = Fast()
        _lib.sim_copy(c.h, self.h)
        return c

    def load_ring(self, view, accs=None):
        v = np.asarray(view, np.int32)
        a = None if accs is None else np.asarray(accs, np.int32)
        _lib.sim_load_ring(self.h, _ptr(v), _ptr(a))

    def set_eram(self, values):
        """ERAM の語 (EramSize 個、蓄える 20 ビットの形)。"""
        _lib.sim_set_eram(self.h, _ptr(np.ascontiguousarray(values, np.int32)))

    def exec_eram(self):
        """プログラムが実行の順の ERAM の番地を要するとき True (アクセスの窓の中に跳び先がある)。"""
        return bool(_lib.sim_exec_eram(self.h))

    def force_exec_eram(self, on):
        """実行の順の ERAM の選び方を上書きする (False: 2026-10-03 より前と同じく静的な番地)。"""
        _lib.sim_force_exec_eram(self.h, int(bool(on)))

    def ring(self):
        v = np.zeros(128, np.int32)
        _lib.sim_get_ring(self.h, _ptr(v))
        return v

    def run(self, n, inL=None, inR=None):
        oL, oR = np.zeros(n, np.int32), np.zeros(n, np.int32)
        iL = None if inL is None else np.ascontiguousarray(inL, np.int32)
        iR = None if inR is None else np.ascontiguousarray(inR, np.int32)
        _lib.sim_run(self.h, n, _ptr(iL), _ptr(iR), _ptr(oL), _ptr(oR))
        return oL, oR
