"""Puts every tools/ subfolder on sys.path, so a tool in one folder imports modules from the others by name.
Each tool starts with
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
    import toolpath  # noqa: E402,F401
and toolpath.script('name.py') gives the path of another tool (for subprocess calls)."""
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
