#!/usr/bin/env python3
"""道具を疑似端末で動かし、出力を時刻つきで記録する。問いには答えを 1 字ずつ打って返す (2026-12-16)。

    python3 local/analysis/install_video/rec.py OUT.jsonl 列 行 答え1,答え2,... -- 命令 [引数...]

OUT.jsonl の各行: {"t": 開始からの秒, "d": 出力 (文字列)}。打った答えも端末のエコーとして出力に入る。
問いの見分け: 出力の末尾が「[Y/n]:」「[y/N]:」「(Enter):」「: 」で終わる。答えの空文字は Enter だけ。"""
import fcntl
import json
import os
import pty
import select
import struct
import sys
import termios
import time

out_path, cols, rows = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
answers = sys.argv[4].split(',') if sys.argv[4] else []
cmd = sys.argv[sys.argv.index('--') + 1:]
pid, fd = pty.fork()
if pid == 0:
    os.environ['TERM'] = 'xterm-256color'
    os.execvp(cmd[0], cmd)
fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack('HHHH', rows, cols, 0, 0))
t0 = time.time()
out, buf = open(out_path, 'w'), b''
while True:
    r, _, _ = select.select([fd], [], [], 0.3)
    if r:
        try:
            d = os.read(fd, 65536)
        except OSError:
            break
        if not d:
            break
        out.write(json.dumps({'t': round(time.time() - t0, 3), 'd': d.decode('utf-8', 'replace')}, ensure_ascii=False) + '\n')
        out.flush()
        buf = (buf + d)[-400:]
        tail = buf.decode('utf-8', 'ignore').replace('\x1b[0m', '').rstrip(' ')
        if answers and any(tail.endswith(s) for s in ('[Y/n]:', '[y/N]:', '(Enter):', ':')):
            time.sleep(1.4)                            # 読む間
            for ch in answers.pop(0):
                os.write(fd, ch.encode())
                time.sleep(0.12)
            time.sleep(0.3)
            os.write(fd, b'\n')
            buf = b''
try:
    os.waitpid(pid, 0)
except ChildProcessError:
    pass
