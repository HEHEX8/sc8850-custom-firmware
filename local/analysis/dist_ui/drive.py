#!/usr/bin/env python3
"""配布の道具を疑似端末で動かし、問いに決まった答えを返して画面を記録する (色つきの表示の確かめ用)。

    python3 local/analysis/dist_ui/drive.py LOG 答え1,答え2,... -- 命令 [引数...]

問い (「[Y/n]:」「[y/N]:」「(Enter):」「: 」で終わる行) が出るたびに、答えを順に 1 つずつ送る。"""
import os, pty, select, sys, time

log, answers = sys.argv[1], sys.argv[2].split(',') if sys.argv[2] else []
cmd = sys.argv[sys.argv.index('--') + 1:]
pid, fd = pty.fork()
if pid == 0:
    os.execvp(cmd[0], cmd)
out, buf = open(log, 'wb'), b''
while True:
    r, _, _ = select.select([fd], [], [], 0.5)
    if r:
        try:
            d = os.read(fd, 4096)
        except OSError:
            break
        if not d:
            break
        out.write(d); out.flush()
        buf = (buf + d)[-400:]
        tail = buf.decode('utf-8', 'ignore').rstrip(' ')
        if answers and (tail.endswith('[Y/n]:') or tail.endswith('[y/N]:') or tail.endswith('(Enter):') or tail.endswith(':')):
            time.sleep(0.2)
            os.write(fd, (answers.pop(0) + '\n').encode())
            buf = b''
    else:
        try:
            if os.waitpid(pid, os.WNOHANG)[0]:
                break
        except ChildProcessError:
            break
print('終了')
