#!/bin/sh
# 切り分け: 環境変数を付けて組み、起動 2 秒の例外を数える (2026-12-19)。 使い方: env ... sh bootexc.sh 名前
cd ~/Claude/SC8850_Analysis
D=local/analysis/rtos_area/work/b_$1
local/venv/bin/python tools/custom/sc8850_build_custom.py $D --build 172 --splash local/firmware/splash/splash_user2.png --splash-ms 2000 --lsp > /dev/null 2>&1 || { echo "$1: 組めない"; exit; }
local/venv/bin/python - $D/R01678145_custom_b0172.bin $1 <<'PY'
import sys; sys.path[:0]=['tools','tools/common','tools/firmware']
import toolpath, subprocess, os, xp_probe as X, sc8850_bench as B
r=subprocess.run([X.DRIVER,B.emu_roms(sys.argv[1]),X.WAVE,os.devnull],input='wait 64000\n',text=True,capture_output=True,env=dict(os.environ, XPTRACE_EXC='1'))
xs=[l for l in r.stderr.splitlines() if l.startswith('X ')]
print(sys.argv[2], '例外', len(xs), xs[0] if xs else '')
PY
