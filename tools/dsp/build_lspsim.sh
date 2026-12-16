#!/bin/sh
# Builds tools/dsp/liblspsim.dylib (gearmulator's LSP interpreter for tools/dsp/lspfast.py).
cd "$(dirname "$0")/../.." && clang++ -std=c++17 -O2 -shared -fPIC -I local/gearmulator/source/ronaldo/custom_chips/lsp tools/dsp/lspsim.cpp -o tools/dsp/liblspsim.dylib
