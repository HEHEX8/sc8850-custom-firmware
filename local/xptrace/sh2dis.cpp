// sh2dis <像> <読み込む番地 16 進> <始め 16 進> <終わり 16 進>: ROM の像 (ビッグエンディアン) の SH-2 逆アセンブル。
// PC 相対の定数 (mov.w/mov.l @(disp,PC)) の値を ';' のあとに出す。
#include <cstdio>
#include <cstdlib>
#include <fstream>
#include <iterator>
#include <vector>

#include "cpu/sh2/decode.hpp"
#include "cpu/sh2/disasm.hpp"

int main(int argc, char** argv)
{
	if (argc < 5) { std::fprintf(stderr, "usage: sh2dis image base from to\n"); return 1; }
	std::ifstream f(argv[1], std::ios::binary);
	std::vector<uint8_t> d((std::istreambuf_iterator<char>(f)), std::istreambuf_iterator<char>());
	const uint32_t base = std::strtoul(argv[2], nullptr, 16), from = std::strtoul(argv[3], nullptr, 16), to = std::strtoul(argv[4], nullptr, 16);
	auto rd16 = [&](uint32_t a) -> int { a -= base; return a + 1 < d.size() ? (d[a] << 8 | d[a + 1]) : -1; };
	auto rd32 = [&](uint32_t a) -> long { const int h = rd16(a), l = rd16(a + 2); return h < 0 || l < 0 ? -1 : (long(h) << 16 | l); };
	for (uint32_t pc = from & ~1u; pc < to; pc += 2)
	{
		const int w = rd16(pc);
		if (w < 0) break;
		const auto di = sh2::decode(static_cast<uint16_t>(w));
		std::printf("%08x  %04x  %s", pc, w, sh2::disassemble(di, pc).c_str());
		if (di.op == sh2::Op::MovwPc) { const int v = rd16(pc + 4 + di.imm); std::printf("    ; =%04x", v); }
		if (di.op == sh2::Op::MovlPc) { const long v = rd32(((pc + 4) & ~3u) + di.imm); std::printf("    ; =%08lx", v); }
		if (di.op == sh2::Op::Mova) std::printf("    ; =%08x", ((pc + 4) & ~3u) + di.imm);
		std::printf("\n");
	}
	return 0;
}
