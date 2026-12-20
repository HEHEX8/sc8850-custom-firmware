// SC-88Pro 解析ドライバー (local、2026-10-25): H8/510 の上で SC-88Pro 基板の制御 ROM を動かし、
// ノート・オンの仕事 (XP へのバスの読み書き、XP のレジスター書き込み、CPU のステート) を記録する。
// 波形 ROM は使わない (全部 0)。CPU の仕事を測るだけなので音は要らない。
//
//   protrace <制御 ROM (1 MiB、CPU のバイト順)> <記録の出力> < 台本
//
// 台本の行: wait <標本 (32 kHz)> | midi <16 進のバイト...> (1 通) | mark <文字> | log 1|0 | pacing 1|0
// 記録の行 (時刻はすべて CPU のステート、10 MHz):
//   B <ステート> <XP の番地> <値> <w|r>     XP のページへのバスの読み書き (1 バイトずつ)
//   X <ステート> <バンク> <ボイス> <値>      XP のレジスター書き込み (xptrace と同じ形)
//   D <ステート> <バイト数>                  サブ MCU が 1 通を CPU に渡した
//   Z <ステート> <眠っていた標本の数>        log 0 のとき: log 1 からの間に CPU が SLEEP だった標本 (32 kHz ごとに見る)
//   # <ステート> mark <文字>
#include <cstdio>
#include <cstdlib>
#include <fstream>
#include <iostream>
#include <sstream>
#include <string>
#include <vector>

#include "88lib/boards/sc88pro.h"

static std::vector<uint8_t> readFile(const std::string& _p)
{
	std::ifstream f(_p, std::ios::binary);
	return {std::istreambuf_iterator<char>(f), std::istreambuf_iterator<char>()};
}

int main(int argc, char** argv)
{
	if (argc < 3)
	{
		std::fprintf(stderr, "usage: protrace <control rom> <trace out> < script\n");
		return 1;
	}
	auto rom = readFile(argv[1]);
	std::vector<uint8_t> wave(emu88Lib::Sc88Pro::WaveRomSize, 0);
	emu88Lib::Sc88Pro sc(std::move(rom), wave, true);
	if (!sc.isValid())
	{
		std::fprintf(stderr, "基板が有効でない (board not valid)\n");
		return 1;
	}
	FILE* tr = std::fopen(argv[2], "w");
	bool log = false;
	uint64_t asleep = 0;
	const auto now = [&]() { return static_cast<unsigned long long>(sc.cycles()); };
	sc.xpBusHook = [&](uint16_t _o, uint8_t _v, bool _w)
	{
		if (log)
			std::fprintf(tr, "B %llu %x %x %c\n", now(), _o, _v, _w ? 'w' : 'r');
	};
	sc.midiDeliverHook = [&](uint32_t _n)
	{
		if (log)
			std::fprintf(tr, "D %llu %u\n", now(), _n);
	};
	sc.xp().traceWrite = [&](uint16_t _bank, uint16_t _voice, uint32_t _value)
	{
		if (log)
			std::fprintf(tr, "X %llu %04x %u %x\n", now(), _bank, _voice, _value);
	};

	std::string line;
	while (std::getline(std::cin, line))
	{
		std::istringstream is(line);
		std::string cmd;
		is >> cmd;
		if (cmd == "wait")
		{
			uint64_t n;
			is >> n;
			for (uint64_t i = 0; i < n; ++i)
			{
				sc.renderSample();
				if (log && sc.machine().cpu().sleeping())
					++asleep;
			}
		}
		else if (cmd == "midi")
		{
			std::vector<uint8_t> b;
			std::string h;
			while (is >> h)
				b.push_back(static_cast<uint8_t>(std::strtoul(h.c_str(), nullptr, 16)));
			if (b.empty())
				continue;
			synthLib::SMidiEvent e(synthLib::MidiEventSource::Unknown, b[0], b.size() > 1 ? b[1] : 0, b.size() > 2 ? b[2] : 0);
			if (b[0] == 0xf0)
			{
				e.a = 0;
				for (auto x : b)
					e.sysex.push_back(x);
			}
			sc.addMidiEvent(e);
		}
		else if (cmd == "mark")
		{
			std::string rest;
			std::getline(is, rest);
			std::fprintf(tr, "# %llu mark%s\n", now(), rest.c_str());
		}
		else if (cmd == "log")
		{
			int on;
			is >> on;
			if (on)
				asleep = 0;
			else if (log)
				std::fprintf(tr, "Z %llu %llu\n", now(), static_cast<unsigned long long>(asleep));
			log = on != 0;
		}
		else if (cmd == "pacing")
		{
			int on;
			is >> on;
			sc.midiWirePacing = on != 0;
		}
	}
	std::fclose(tr);
	return 0;
}
