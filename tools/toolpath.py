"""tools/ の下のフォルダーをすべて sys.path に載せる。あるフォルダーの道具が、ほかのフォルダーのモジュールを名前だけで import できる。
道具はどれも頭で次を書く
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
    import toolpath  # noqa: E402,F401
toolpath.script('name.py') はほかの道具のパスを返す (subprocess で呼ぶとき用)。"""
import os
import sys

TOOLS = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(TOOLS)
DIRS = sorted(os.path.join(TOOLS, d) for d in os.listdir(TOOLS)
              if os.path.isdir(os.path.join(TOOLS, d)) and not d.startswith(('_', '.')))
for _d in reversed(DIRS):
    if _d not in sys.path:
        sys.path.insert(1, _d)


def script(name):
    for d in DIRS:
        p = os.path.join(d, name)
        if os.path.exists(p):
            return p
    raise FileNotFoundError(name)
