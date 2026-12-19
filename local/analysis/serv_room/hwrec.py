#!/usr/bin/env python3
"""実機で SMF を流して録る (verify.py の record を借りる)。  hwrec.py 出力.wav 秒 SMF"""
import sys
p = 'local/analysis/latency_tuning/hw_verify/verify.py'
V = {'__file__': __import__('os').path.abspath(p)}
exec(compile(open(p, encoding='utf-8').read().split("\nif __name__")[0], p, 'exec'), V)
V['record'](sys.argv[1], float(sys.argv[2]), play=sys.argv[3])
