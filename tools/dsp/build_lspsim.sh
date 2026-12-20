#!/bin/sh
# tools/dsp/liblspsim.dylib (tools/dsp/lspfast.py が使う、gearmulator の LSP の解釈器 / interpreter) を作る。
cd "$(dirname "$0")/../.." && clang++ -std=c++17 -O2 -shared -fPIC -I local/gearmulator/source/ronaldo/custom_chips/lsp tools/dsp/lspsim.cpp -o tools/dsp/liblspsim.dylib
