// SC-8850 analysis driver (local): boots the board on 88lib, runs a script from stdin and
// logs every per-voice register write of both XP tone chips.
//
//   xptrace <rom dir> <wave image> <trace out> [<wav out>] < script
//
// Script lines:  wait <samples> | midi <hex bytes...> | poke <data flash offset hex> <byte hex>...
//                | mark <text> | quiet (stop writing audio) | audio (resume)
// Trace lines:   <sample> <chip> <bank hex> <voice> <value hex>   and   # <sample> mark <text>
#include <cstdio>
#include <cstdlib>
#include <fstream>
#include <iostream>
#include <sstream>
#include <string>
#include <vector>

#include "88lib/boards/sc8850.h"
#include "cpu/sh2/bus.hpp"
#include <map>
#include <cmath>
#include <algorithm>
#include <deque>
#include <tuple>

static std::map<uint32_t, uint32_t> g_reads;
static bool g_readTraceAll = true;	// false while only readpc is on
static std::map<uint32_t, uint32_t> g_code;
static void codeHook(uint32_t _a) { ++g_code[_a]; }
// readpc: (address << 32 | reading PC) -> count, for reads of [g_pcLo, g_pcHi)
static std::map<uint64_t, uint32_t> g_pairs;
static uint32_t g_pcLo = 0, g_pcHi = 0;
// XPTRACE_WRITEPC="lo hi": log every write into [lo, hi) as 'W sample addr width value pc' to stderr
static uint32_t g_wLo = 0, g_wHi = 0;
static uint64_t* g_nowPtr = nullptr;
static bool g_wAgg = false;
static int g_wStack = 0;	// XPTRACE_WRITESTACK=n: with each logged write, n stack words (return-address candidates) from R15
static sh2::Machine* g_wMachine = nullptr;	// XPTRACE_WRITEAGG=1: count (address, pc) instead of logging; dumped by 'writeagg' as 'WA addr pc n'
static std::map<uint64_t, uint32_t> g_wPairs;
static void writeHook(uint32_t _w, uint32_t _v, uint32_t _pc, uint32_t _pr)
{
	const uint32_t a = _w & 0x0fffffff;
	if (g_wAgg)
	{
		if (a < g_wHi && a + (1u << ((_w >> 28) & 3)) > g_wLo)
			for (uint32_t b = a; b < a + (1u << ((_w >> 28) & 3)); ++b)
				++g_wPairs[(static_cast<uint64_t>(b) << 32) | _pc];
		return;
	}
	if (a >= g_wLo && a < g_wHi)
	{
		std::fprintf(stderr, "W %llu %x %u %x %x %x", g_nowPtr ? static_cast<unsigned long long>(*g_nowPtr) : 0ull, a, 1u << ((_w >> 28) & 3), _v, _pc, _pr);
		static const bool s_sp = std::getenv("XPTRACE_WRITESP") != nullptr;   // 2026-10-21: 末尾に SP (どのタスクの書き込みか)
		if (s_sp && g_wMachine)
			std::fprintf(stderr, " P %x", g_wMachine->cpu().regs().r[15]);
		if (g_wStack && g_wMachine)
		{
			auto& bus = g_wMachine->cpu().bus();
			const uint32_t sp = g_wMachine->cpu().regs().r[15];
			std::fprintf(stderr, " S");
			for (int k = 0; k < g_wStack; ++k)
			{
				const uint32_t w = (static_cast<uint32_t>(bus.read16(sp + 4 * k)) << 16) | bus.read16(sp + 4 * k + 2);
				if (w >= 0x200000 && w < 0x300000 || w < 0x10000) std::fprintf(stderr, " %x", w);
			}
		}
		std::fprintf(stderr, "\n");
	}
}
static void readHook(uint32_t _w)
{
	// bits 28-29: access width (0 byte, 1 word, 2 long); every byte of the access counts
	const uint32_t n = 1u << ((_w >> 28) & 3);
	const uint32_t a0 = _w & 0x0fffffff;
	if (a0 < g_pcHi && a0 + n > g_pcLo)
		++g_pairs[(static_cast<uint64_t>(a0) << 32) | sh2::g_readPc];
	if (!g_readTraceAll)
		return;
	for (uint32_t _a = a0; _a < a0 + n; ++_a)
	if (_a < 0x00010000 || (_a >= 0x00d00000 && _a < 0x00f00000) || (_a >= 0x00200000 && _a < 0x00400000) || (_a >= 0x01000000 && _a < 0x01080000))
		++g_reads[_a];
}


// profile: statistical PC sampling of the SH (a scheduler event every g_profPeriod states). Awake samples
// count (pc, pr, interrupt mask); asleep ones count apart. Busy fraction per 1 ms block for load-over-time.
struct Prof
{
	bool timeline = false;	// profile 2: every awake sample as 'QT states pc pr r15 imask'
	FILE* tr = nullptr;
	sh2::Machine* m = nullptr;
	uint64_t period = 97;
	bool on = false;
	std::map<std::tuple<uint64_t, uint32_t, uint32_t>, uint32_t> hist;	// (pc << 32 | pr, imask, r15) -> n
	uint64_t awake = 0, asleep = 0;
	uint32_t idleLo = 0, idleHi = 0;	// stack of the idle task: samples there at mask 0 count as idle
	std::map<uint64_t, std::pair<uint32_t, uint32_t>> perMs;	// ms -> (busy, total)
};
static Prof g_prof;
static void profTick(void*, uint64_t _when, uint64_t)
{
	if (!g_prof.on)
		return;
	auto& cpu = g_prof.m->cpu();
	const uint64_t ms = _when / 28224;
	auto& pm = g_prof.perMs[ms];
	++pm.second;
	if (cpu.sleeping())
		++g_prof.asleep;
	else
	{
		++g_prof.awake;
		const auto& r = cpu.regs();
		if (!(r.r[15] > g_prof.idleLo && r.r[15] <= g_prof.idleHi && ((r.sr >> 4) & 15) == 0))
			++pm.first;
		++g_prof.hist[{(static_cast<uint64_t>(r.pc) << 32) | r.pr, (r.sr >> 4) & 15, r.r[15]}];
		if (g_prof.timeline)
			std::fprintf(g_prof.tr, "QT %llu %x %x %x %x\n", static_cast<unsigned long long>(cpu.total_states()), r.pc, r.pr, r.r[15], (r.sr >> 4) & 15);
	}
	g_prof.m->sched().schedule(_when + g_prof.period, &profTick, nullptr);
}

static std::vector<uint8_t> readFile(const std::string& _p)
{
	std::ifstream f(_p, std::ios::binary);
	return {std::istreambuf_iterator<char>(f), std::istreambuf_iterator<char>()};
}

int main(int argc, char** argv)
{
	if (argc < 4)
	{
		std::fprintf(stderr, "usage: xptrace <rom dir> <wave image> <trace out> [<wav out>] < script\n");
		return 1;
	}
	const std::string dir = argv[1];
	auto wave = readFile(argv[2]);
	std::vector<uint8_t> w0(wave.begin(), wave.begin() + 0x1000000), w1(wave.begin() + 0x1000000, wave.end());
	// the script; leading 'rompatch <offset hex> <bytes hex...>' lines change the data ROM before boot
	std::vector<std::string> script;
	for (std::string l; std::getline(std::cin, l);)
		script.push_back(l);
	auto data = readFile(dir + "/sc8850_data.bin");
	auto prog = readFile(dir + "/sc8850_program.bin");
	for (const auto& l : script)
	{
		std::istringstream is(l);
		std::string cmd, a, h;
		is >> cmd;
		if (cmd != "rompatch" && cmd != "progpatch")
			continue;
		auto& target = cmd == "rompatch" ? data : prog;
		is >> a;
		auto addr = std::strtoul(a.c_str(), nullptr, 16);
		while (is >> h)
			target.at(addr++) = static_cast<uint8_t>(std::strtoul(h.c_str(), nullptr, 16));
	}
	// XPTRACE_LSP2DELAY=1: the LSP's taken jumps land two instructions after the jump word (lsp_interpreter.h)
	const bool factory = std::getenv("XPTRACE_NO_FACTORY") == nullptr;
	emu88Lib::Sc8850 sc(readFile(dir + "/sc8850_boot.bin"), std::move(prog), std::move(data), w0, w1, factory);
	if (!sc.isValid())
	{
		std::fprintf(stderr, "board not valid\n");
		return 1;
	}
	FILE* tr = std::fopen(argv[3], "w");
	FILE* wav = argc > 4 ? std::fopen(argv[4], "wb") : nullptr;
	uint64_t now = 0;
	bool audio = true;
	// the last 0.2 s of output (frames), for the sampler commands (holdadaptive, waitzero)
	std::deque<std::pair<int32_t, int32_t>> recent;
	uint64_t snapEvery = 0;
	auto snapshot = [&]()
	{
		for (int c = 0; c < 2; ++c)
		{
			const auto& st = sc.xp(c).state();
			for (size_t v = 0; v < xpLib::XP::nMaxVoices; ++v)
			{
				const auto& vs = st.voices[v];
				if (vs.ampCurrent_1e00 == 0 && vs.tvaGain_2700 == 0)
					continue;
				std::fprintf(tr, "S %llu %d %zu %x %x %x %x %x %x %x %x %x %x %x %x\n", static_cast<unsigned long long>(now), c, v,
							 vs.pitchCurrent_1b00, vs.tvfFCurrent_1c00, vs.tvfQCurrent_2100, vs.ampCurrent_1e00,
							 vs.ampModCurrent_1d00, vs.tvaGain_2700, vs.mixer_3a00[0], vs.mixer_3a00[1], vs.waveControl_0000,
							 vs.filterConfig_2000, vs.sampleCurrent_0100, vs.dpcmAccumulator_0c00);
			}
		}
	};
	for (int c = 0; c < 2; ++c)
		sc.xp(c).traceWrite = [&, c](uint16_t _bank, uint16_t _voice, uint32_t _value)
		{ std::fprintf(tr, "%llu %d %04x %u %x\n", static_cast<unsigned long long>(now), c, _bank, _voice, _value); };

	auto run = [&](uint64_t _n)
	{
		for (uint64_t i = 0; i < _n; ++i)
		{
			const auto s = sc.renderSample();
			++now;
			recent.emplace_back(static_cast<int32_t>(s.first), static_cast<int32_t>(s.second));
			if (recent.size() > 6400)
				recent.pop_front();
			if (snapEvery && now % snapEvery == 0)
				snapshot();
			if (wav && audio)
			{
				const float f[2] = {s.first / 8388608.0f, s.second / 8388608.0f};
				std::fwrite(f, sizeof(f), 1, wav);
			}
		}
	};
	// power-on: the intro and the firmware's own setup, unlogged (XPTRACE_COVER=1: read and code
	// traces run from reset, as if the script began with readtrace 1 / codetrace 1)
	if (std::getenv("XPTRACE_COVER"))
	{
		sh2::g_readTrace = readHook;
		sh2::g_codeTrace = codeHook;
	}
	auto trace = sc.xp(0).traceWrite;
	sc.xp(0).traceWrite = nullptr;
	auto trace1 = sc.xp(1).traceWrite;
	sc.xp(1).traceWrite = nullptr;
	const bool a0 = audio;
	audio = false;
	g_nowPtr = &now;
	if (const char* wp = std::getenv("XPTRACE_WRITEPC"))
	{
		char* e = nullptr;
		g_wLo = std::strtoul(wp, &e, 16);
		g_wHi = std::strtoul(e, nullptr, 16);
		sh2::g_writeTrace = writeHook;
		g_wAgg = std::getenv("XPTRACE_WRITEAGG") != nullptr;
		g_wStack = std::getenv("XPTRACE_WRITESTACK") ? std::atoi(std::getenv("XPTRACE_WRITESTACK")) : 0;
		g_wMachine = &sc.machine();
	}
	// XPTRACE_EXC=1: CPU error exceptions (illegal / slot illegal / address errors / TRAPA) and resets to stderr as 'X <now> vec pc'
	if (std::getenv("XPTRACE_EXC"))
		sh2::g_excTrace = [](uint32_t _v, uint32_t _pc) { std::fprintf(stderr, "X %llu %u %x\n", g_nowPtr ? static_cast<unsigned long long>(*g_nowPtr) : 0ull, _v, _pc); };
	// XPTRACE_READPC="lo hi" (hex): readpc from power-on; dump with 'readpc 0 0'
	if (const char* rp = std::getenv("XPTRACE_READPC"))
	{
		char* e = nullptr;
		g_pcLo = std::strtoul(rp, &e, 16);
		g_pcHi = std::strtoul(e, nullptr, 16);
		if (!sh2::g_readTrace)
		{
			g_readTraceAll = false;
			sh2::g_readTrace = readHook;
		}
	}
	// XPTRACE_DIN=1: rear selector at MIDI (physical DIN in, SCI 0) instead of USB
	const bool din = std::getenv("XPTRACE_DIN") != nullptr;
	const uint8_t sciPort = std::getenv("XPTRACE_SCIPORT") ? static_cast<uint8_t>(std::atoi(std::getenv("XPTRACE_SCIPORT"))) : 0;
	if (din)
		sc.setMidiTransport(emu88Lib::Sc8850::MidiTransport::Sci);
	// XPTRACE_SELV=<hex 0..3ff>: rear selector voltage (after XPTRACE_DIN)
	if (const char* sv = std::getenv("XPTRACE_SELV"))
		sc.setSelv(static_cast<uint16_t>(std::strtoul(sv, nullptr, 16)));
	// XPTRACE_BOOTBUTTONS=<hex bitmap of Sc8850Button>: buttons held through power-on (released after 3 s)
	if (const char* bb = std::getenv("XPTRACE_BOOTBUTTONS"))
	{
		// one press every 50 ms (each key packet needs its own gate-array interrupt), held until 3 s
		const uint32_t want = static_cast<uint32_t>(std::strtoul(bb, nullptr, 16));
		const double t0 = std::getenv("XPTRACE_BOOTDELAY") ? std::atof(std::getenv("XPTRACE_BOOTDELAY")) : 0.0;
		run(static_cast<uint64_t>(t0 * 32000));
		uint32_t held = 0;
		uint64_t used = static_cast<uint64_t>(t0 * 32000);
		if (std::getenv("XPTRACE_BOOTALL"))
			sc.setButtons(held = want);
		else
		for (uint32_t i = 0; i < 32; ++i)
			if (want & (1u << i))
			{
				held |= 1u << i;
				sc.setButtons(held);
				run(1600);
				used += 1600;
			}
		run(used < 3 * 32000 ? 3 * 32000 - used : 0);
		sc.setButtons(0);
		run(7 * 32000);
	}
	else if (const char* bf = std::getenv("XPTRACE_BOOTFRAMES"))
	{
		// XPTRACE_BOOTFRAMES=<dir>: the display every 50 ms through the 10 s power-on, as <dir>/boot_NNN.pbm
		for (uint32_t i = 0; i < 200; ++i)
		{
			run(1600);
			std::vector<uint8_t> px;
			sc.lcd().renderMono(px);
			const auto w = sc.lcd().width(), h = sc.lcd().height();
			char path[1024];
			std::snprintf(path, sizeof(path), "%s/boot_%03u.pbm", bf, i);
			if (FILE* f = std::fopen(path, "wb"))
			{
				std::fprintf(f, "P1\n%u %u\n", static_cast<unsigned>(w), static_cast<unsigned>(h));
				for (uint32_t y = 0; y < h; ++y)
				{
					for (uint32_t x = 0; x < w; ++x)
						std::fputc(px[y * w + x] ? '1' : '0', f);
					std::fputc('\n', f);
				}
				std::fclose(f);
			}
		}
	}
	else
	run(10 * 32000);
	audio = a0;
	sc.xp(0).traceWrite = trace;
	sc.xp(1).traceWrite = trace1;

	for (const auto& line : script)
	{
		std::istringstream is(line);
		std::string cmd;
		is >> cmd;
		if (cmd == "wait")
		{
			uint64_t n;
			is >> n;
			run(n);
		}
		else if (cmd == "midi")
		{
			std::vector<uint8_t> b;
			std::string h;
			while (is >> h)
				b.push_back(static_cast<uint8_t>(std::strtoul(h.c_str(), nullptr, 16)));
			if (din)
			{
				// 31250 baud: one byte per 320 us = ~10 samples
				for (const auto c : b)
				{
					sc.sciMidiIn(sciPort, c);
					run(11);
				}
			}
			else
			sc.usbMidiIn(0, b.data(), b.size());
		}
		else if (cmd == "midip")	// midip <usb port 0|1> <hex bytes...>: MIDI on USB port A / B
		{
			int port;
			is >> port;
			std::vector<uint8_t> b;
			std::string h;
			while (is >> h)
				b.push_back(static_cast<uint8_t>(std::strtoul(h.c_str(), nullptr, 16)));
			sc.usbMidiIn(static_cast<uint8_t>(port), b.data(), b.size());
		}
		else if (cmd == "poke16")	// poke16 <hex addr> <hex value>: a bus write (experiment, e.g. BSC wait states)
		{
			std::string a, v;
			is >> a >> v;
			sc.machine().cpu().bus().write16(static_cast<uint32_t>(std::strtoul(a.c_str(), nullptr, 16)), static_cast<uint16_t>(std::strtoul(v.c_str(), nullptr, 16)));
		}
		else if (cmd == "peek16")	// peek16 <hex addr>: 'K addr value' to stdout (a bus read, e.g. BSC registers)
		{
			std::string a;
			is >> a;
			const uint32_t ad = static_cast<uint32_t>(std::strtoul(a.c_str(), nullptr, 16));
			std::printf("K %x %04x\n", ad, sc.machine().cpu().bus().read16(ad));
		}
		else if (cmd == "poke")
		{
			std::string a, h;
			is >> a;
			uint32_t addr = std::strtoul(a.c_str(), nullptr, 16);
			while (is >> h)
			{
				if (auto* p = sc.busPtr(0x00d00000u + addr))
					*p = static_cast<uint8_t>(std::strtoul(h.c_str(), nullptr, 16));
				++addr;
			}
		}
		else if (cmd == "mark")
		{
			std::string rest;
			std::getline(is, rest);
			std::fprintf(tr, "# %llu mark%s\n", static_cast<unsigned long long>(now), rest.c_str());
		}
		else if (cmd == "readtrace")
		{
			int on;
			is >> on;
			if (on)
			{
				g_reads.clear();
				sh2::g_readTrace = readHook;
			}
			else
			{
				sh2::g_readTrace = nullptr;
				for (const auto& [a, n] : g_reads)
					std::fprintf(tr, "R %x %u\n", a, n);
			}
		}
		else if (cmd == "codetrace")
		{
			int on;
			is >> on;
			if (on)
			{
				g_code.clear();
				sh2::g_codeTrace = codeHook;
			}
			else
			{
				sh2::g_codeTrace = nullptr;
				for (const auto& [a, n] : g_code)
					std::fprintf(tr, "C %x %u\n", a, n);
			}
		}
		else if (cmd == "profile")	// profile 1|2 [period states [idle stack lo hi]] (2: also every awake sample as 'QT states pc pr r15 imask') | profile 0: dump 'Q pc pr imask n', 'QS awake asleep', 'QM ms awake total'
		{
			int on;
			is >> on;
			if (on)
			{
				uint64_t per = 97;
				std::string lo, hi;
				is >> per >> lo >> hi;
				g_prof = Prof{};
				g_prof.m = &sc.machine();
				g_prof.period = per ? per : 97;
				g_prof.on = true;
				g_prof.timeline = on == 2;
				g_prof.tr = tr;
				if (!hi.empty())
				{
					g_prof.idleLo = static_cast<uint32_t>(std::strtoul(lo.c_str(), nullptr, 16));
					g_prof.idleHi = static_cast<uint32_t>(std::strtoul(hi.c_str(), nullptr, 16));
				}
				g_prof.m->sched().schedule(g_prof.m->now() + g_prof.period, &profTick, nullptr);
			}
			else
			{
				g_prof.on = false;
				for (const auto& [k, n] : g_prof.hist)
					std::fprintf(tr, "Q %x %x %u %u %x\n", static_cast<uint32_t>(std::get<0>(k) >> 32), static_cast<uint32_t>(std::get<0>(k)), std::get<1>(k), n, std::get<2>(k));
				for (const auto& [ms, v] : g_prof.perMs)
					std::fprintf(tr, "QM %llu %u %u\n", static_cast<unsigned long long>(ms), v.first, v.second);
				std::fprintf(tr, "QS %llu %llu\n", static_cast<unsigned long long>(g_prof.awake), static_cast<unsigned long long>(g_prof.asleep));
			}
		}
		else if (cmd == "button")	// button <index (Sc8850Button)> <1 pressed | 0 released>
		{
			int b, on;
			is >> b >> on;
			sc.setButton(static_cast<uint32_t>(b), on != 0);
		}
		else if (cmd == "encoder")	// encoder <delta>
		{
			int dlt;
			is >> dlt;
			sc.turnEncoder(static_cast<int8_t>(dlt));
		}
		else if (cmd == "lcd")	// lcd <path>: the display as a PBM image
		{
			std::string path;
			is >> path;
			std::vector<uint8_t> px;
			sc.lcd().renderMono(px);
			const auto w = sc.lcd().width(), h = sc.lcd().height();
			if (FILE* f = std::fopen(path.c_str(), "wb"))
			{
				std::fprintf(f, "P1\n%u %u\n", static_cast<unsigned>(w), static_cast<unsigned>(h));
				for (uint32_t y = 0; y < h; ++y)
				{
					for (uint32_t x = 0; x < w; ++x)
						std::fputc(px[y * w + x] ? '1' : '0', f);
					std::fputc('\n', f);
				}
				std::fclose(f);
			}
		}
		else if (cmd == "dumplsp")	// dumplsp <path>: the LSP host address space 0x000-0x1ff as 24-bit big-endian words (ring 0x00-0x7f, program 0x80-0x1ff)
		{
			std::string path;
			is >> path;
			if (FILE* f = std::fopen(path.c_str(), "wb"))
			{
				for (uint32_t a = 0; a < 0x200; ++a)
				{
					const int32_t w = sc.lspChip().readIram(a);
					const uint8_t b[3] = {static_cast<uint8_t>(w >> 16), static_cast<uint8_t>(w >> 8), static_cast<uint8_t>(w)};
					std::fwrite(b, 1, 3, f);
				}
				std::fclose(f);
			}
		}
		else if (cmd == "lspclear")	// lspclear <ring|eram|all>: zero the LSP data ring (host 0x00-0x7f) and / or its ERAM (experiment: idle DC of the EFX)
		{
			std::string what;
			is >> what;
			if (what == "ring" || what == "all")
				for (uint16_t a = 0; a < 0x80; ++a) const_cast<lspLib::LSPDispatcher&>(sc.lspChip()).writeIram(a, 0);
			if (what == "eram" || what == "all")
				const_cast<lspLib::LSPDispatcher&>(sc.lspChip()).clearERAM();
		}
		else if (cmd == "lspwrite")	// lspwrite <host addr hex> <word hex>: one LSP host word (ring 0x00-0x7f, program 0x80-0x1ff), as the SH writes it (experiment)
		{
			std::string a, w;
			is >> a >> w;
			const_cast<lspLib::LSPDispatcher&>(sc.lspChip()).writeIram(static_cast<uint16_t>(std::stoul(a, nullptr, 16)), static_cast<int32_t>(std::stoul(w, nullptr, 16)));
		}
		else if (cmd == "lspset")	// lspset <memOffs hex> <value dec>: one LSP ring cell in instruction view (as lspring shows it), experiment
		{
			std::string m; int v;
			is >> m >> v;
			const_cast<lspLib::LSPRuntime&>(sc.lspChip().runtime()).writeRing(static_cast<uint8_t>(std::stoul(m, nullptr, 16)), v);
		}
		else if (cmd == "lsptrace")	// lsptrace <path> <passes>: the LSP interpreter writes 'pass pc(host) A B eramRead' per executed instruction (experiment; needs the interpreter, as the default two-delay-slot model)
		{
			std::string path; int n;
			is >> path >> n;
			lspLib::g_lspTraceFile = std::fopen(path.c_str(), "w");
			lspLib::g_lspTracePasses = n;
			lspLib::g_lspTracePass = 0;
		}
		else if (cmd == "lspio")	// lspio: one line 'L inL inR outL outR' (the LSP's last input words from XP0 SDOC and its output)
		{
			const auto io = sc.lspIo();
			std::printf("L %d %d %d %d\n", io[0], io[1], io[2], io[3]);
		}
		else if (cmd == "lspring")	// lspring <path>: the LSP ring in instruction view (memOffs 0x00-0x7f, s32 LE), then accumulators a0-a5
		{
			std::string path;
			is >> path;
			const auto& rt = sc.lspChip().runtime();
			if (FILE* f = std::fopen(path.c_str(), "wb"))
			{
				for (uint32_t m = 0; m < 0x80; ++m) { const int32_t v = rt.readRing(static_cast<uint8_t>(m)); std::fwrite(&v, 4, 1, f); }
				std::fwrite(rt.accs, 4, 6, f);
				std::fclose(f);
			}
		}
		else if (cmd == "lspstate")	// lspstate <path>: lspring's ring + accumulators, then eramPos, eramSecondTapOffs, multiplCoef1, multiplCoef2, eramWriteLatch, jumpPending, then ERAM (65536 x s32 LE, 20-bit units) - the whole state, for tools/dsp/lsp_sim.py
		{
			std::string path;
			is >> path;
			const auto& rt = sc.lspChip().runtime();
			if (FILE* f = std::fopen(path.c_str(), "wb"))
			{
				for (uint32_t m = 0; m < 0x80; ++m) { const int32_t v = rt.readRing(static_cast<uint8_t>(m)); std::fwrite(&v, 4, 1, f); }
				std::fwrite(rt.accs, 4, 6, f);
				const int32_t ex[6] = {rt.eramPos, rt.eramSecondTapOffs, rt.multiplCoef1, rt.multiplCoef2, rt.eramWriteLatch, rt.jumpPending};
				std::fwrite(ex, 4, 6, f);
				std::fwrite(rt.eram, 4, lspLib::EramSize, f);
				std::fclose(f);
			}
		}
		else if (cmd == "reboot")	// reboot: power-cycle the board (flash contents stay); run the boot with 'wait'
		{
			sc.reset();
		}
		else if (cmd == "dumpflash")	// dumpflash <prog|data> <path>: the flash array as the board holds it
		{
			std::string which, path;
			is >> which >> path;
			const auto& img = which == "data" ? sc.dataRom() : sc.programRom();
			if (FILE* f = std::fopen(path.c_str(), "wb"))
			{
				std::fwrite(img.data(), 1, img.size(), f);
				std::fclose(f);
			}
		}
		else if (cmd == "dumpsub")	// dumpsub <path>: the program the SH uploaded to the USB/MIDI sub-MCU
		{
			std::string path;
			is >> path;
			const auto& prog = sc.usbMcu().uploadedProgram();
			if (FILE* f = std::fopen(path.c_str(), "wb"))
			{
				std::fwrite(prog.data(), 1, prog.size(), f);
				std::fclose(f);
			}
		}
		else if (cmd == "readpc")	// readpc <lo> <hi> (hex bus addresses): record which PC reads there; readpc 0 0 dumps 'P addr pc n'
		{
			std::string lo, hi;
			is >> lo >> hi;
			g_pcLo = std::strtoul(lo.c_str(), nullptr, 16);
			g_pcHi = std::strtoul(hi.c_str(), nullptr, 16);
			if (g_pcHi > g_pcLo)
			{
				g_pairs.clear();
				if (!sh2::g_readTrace)
				{
					g_readTraceAll = false;
					sh2::g_readTrace = readHook;
				}
			}
			else
			{
				for (const auto& [k, c] : g_pairs)
					std::fprintf(tr, "P %x %x %u\n", static_cast<uint32_t>(k >> 32), static_cast<uint32_t>(k), c);
				g_pairs.clear();
				if (!g_readTraceAll)
				{
					sh2::g_readTrace = nullptr;
					g_readTraceAll = true;
				}
			}
		}
		else if (cmd == "dumpxpdsp")	// dumpxpdsp <chip 0|1> <path>: the XP effects DSP program (PRAM, u32 BE), coefficients (CRAM, u16 BE), IRAM3 (64 x u32 BE)
		{
			int c;
			std::string path;
			is >> c >> path;
			const auto& dsp = sc.xp(c).dsp();
			FILE* f = std::fopen(path.c_str(), "wb");
			for (const auto w : dsp.pram())
			{
				const uint8_t b[4] = {static_cast<uint8_t>(w >> 24), static_cast<uint8_t>(w >> 16), static_cast<uint8_t>(w >> 8), static_cast<uint8_t>(w)};
				std::fwrite(b, 1, 4, f);
			}
			for (const auto w : dsp.cram())
			{
				const uint8_t b[2] = {static_cast<uint8_t>(w >> 8), static_cast<uint8_t>(w)};
				std::fwrite(b, 1, 2, f);
			}
			for (const auto w : dsp.iram3())	// then IRAM3 (64 x u32 BE): the host's parameter cells
			{
				const uint8_t b[4] = {static_cast<uint8_t>(w >> 24), static_cast<uint8_t>(w >> 16), static_cast<uint8_t>(w >> 8), static_cast<uint8_t>(w)};
				std::fwrite(b, 1, 4, f);
			}
			std::fclose(f);
		}
		else if (cmd == "dumpxperam")	// dumpxperam <chip> <path>: the XP effects DSP external RAM as s32 LE (24-bit sign-extended), then eramPos (u32)
		{
			int c;
			std::string path;
			is >> c >> path;
			const auto& dsp = sc.xp(c).dsp();
			FILE* f = std::fopen(path.c_str(), "wb");
			for (const auto w : dsp.eram())
			{
				const int32_t v = static_cast<int32_t>(w << 8) >> 8;
				std::fwrite(&v, 4, 1, f);
			}
			const uint32_t pos = dsp.eramPos();
			std::fwrite(&pos, 4, 1, f);
			std::fclose(f);
		}
		else if (cmd == "printi3")	// printi3 <chip> <lo> <hi>: 'I3 <sample> v..' IRAM3 cells [lo, hi) (hex) as signed 24-bit, to stdout
		{
			int c;
			std::string lo, hi;
			is >> c >> lo >> hi;
			auto& dsp = sc.xp(c).dsp();
			std::printf("I3 %llu", static_cast<unsigned long long>(now));
			for (uint32_t i = std::strtoul(lo.c_str(), nullptr, 16); i < std::strtoul(hi.c_str(), nullptr, 16) && i < 0x40; ++i)
				std::printf(" %d", static_cast<int32_t>(dsp.iram3()[i] << 8) >> 8);
			std::printf("\n");
		}
		else if (cmd == "zeroxp")	// zeroxp <chip> eram <lo> <hi> | i3 <lo> <hi>: zero ERAM offsets [lo, hi) relative to the current eramPos, or IRAM3 cells [lo, hi) (hex; #37 experiments)
		{
			int c;
			std::string what, lo, hi;
			is >> c >> what >> lo >> hi;
			auto& dsp = sc.xp(c).dsp();
			const uint32_t l = static_cast<uint32_t>(std::strtoul(lo.c_str(), nullptr, 16)), h = static_cast<uint32_t>(std::strtoul(hi.c_str(), nullptr, 16));
			if (what == "eram")
				for (uint32_t o = l; o < h; ++o) dsp.eram()[(dsp.eramPos() + o) & 0xffff] = 0;
			else
				for (uint32_t i = l; i < h && i < 0x40; ++i) dsp.iram3()[i] = 0;
		}
		else if (cmd == "clearxperam")	// clearxperam <chip>: zero the XP effects DSP external RAM (experiment: is the all-zero state stable?)
		{
			int c;
			is >> c;
			std::string what;
			is >> what;
			auto& dsp = sc.xp(c).dsp();
			dsp.eram().fill(0);
			if (what == "all")	// also the processing state: IRAM1 / IRAM2 (not the IRAM3 parameter cells) and the latches
			{
				dsp.state().iram1.fill(0);
				dsp.state().iram2.fill(0);
				dsp.state().accumulator = 0;
				dsp.state().iramReadLatch = 0;
				dsp.state().multiplyResultLatch = 0;
				dsp.state().multiplyFeedbackLatch = 0;
			}
			if (what == "all" || what == "state3")	// IRAM3 cells below 0x30: the program's own state (filters, LFOs), not host parameters
				for (size_t i = 0; i < 0x30; ++i)
					dsp.iram3()[i] = 0;
		}
		else if (cmd == "xpio")	// xpio <chip>: nonzero IRAM1 / IRAM2 cells and serial input words of the XP effects DSP (24-bit signed)
		{
			int c;
			is >> c;
			auto& st = sc.xp(c).dsp().state();
			std::printf("I %d", c);
			for (size_t i = 0; i < st.iram1.size(); ++i) if (st.iram1[i]) std::printf(" i1[%02zx]=%d", i, static_cast<int32_t>(st.iram1[i] << 8) >> 8);
			for (size_t i = 0; i < st.iram2.size(); ++i) if (st.iram2[i]) std::printf(" i2[%02zx]=%d", i, static_cast<int32_t>(st.iram2[i] << 8) >> 8);
			for (size_t b = 0; b < 2; ++b)
				for (size_t i = 0; i < st.serialInput[b].size(); ++i) if (st.serialInput[b][i]) std::printf(" sin%zu[%zu]=%d", b, i, st.serialInput[b][i]);
			std::printf("\n");
			std::fflush(stdout);
		}
		else if (cmd == "xpvoices")	// xpvoices <chip>: 出力が 0 でないボイスを 'V chip voice out amp1e00 tva2700 released mix0..3 wave0000 cur0100' で (第 117 回、EFX の雑音の調べ)
		{
			int c;
			is >> c;
			const auto& st = sc.xp(c).state();
			for (size_t v = 0; v < st.voices.size(); ++v)
			{
				const auto& vo = st.voices[v];
				if (!vo.filterOutput_2a00 && !(vo.resetState_3900.released && vo.tvaGain_2700))
					continue;
				std::printf("V %d %zu %d %x %x %d %x %x %x %x %x %x\n", c, v, static_cast<int32_t>(vo.filterOutput_2a00 << 8) >> 8,
							vo.ampCurrent_1e00, vo.tvaGain_2700, vo.resetState_3900.released ? 1 : 0, vo.mixer_3a00[0], vo.mixer_3a00[1],
							vo.mixer_3a00[2], vo.mixer_3a00[3], vo.waveControl_0000, vo.sampleCurrent_0100);
			}
			std::fflush(stdout);
		}
		else if (cmd == "pokexpi3")	// pokexpi3 <chip> <cell hex> <value>: set one IRAM3 cell (experiment)
		{
			int c;
			std::string cell;
			long v;
			is >> c >> cell >> v;
			sc.xp(c).dsp().iram3()[std::strtoul(cell.c_str(), nullptr, 16) & 63] = static_cast<uint32_t>(v) & 0xffffff;
		}
		else if (cmd == "xpwrite")	// xpwrite <chip> <register hex> <value hex>: a host write to an XP chip, as the SH does (e.g. CRAM 0x2c00 + 2 x slot)
		{
			int c;
			std::string a, v;
			is >> c >> a >> v;
			sc.xp(c).hostWrite(static_cast<uint16_t>(std::strtoul(a.c_str(), nullptr, 16)), static_cast<uint16_t>(std::strtoul(v.c_str(), nullptr, 16)));
		}
		else if (cmd == "xpstate")	// xpstate <chip>: one line to stdout 'X chip nonzeroEram maxAbsEram sumEram nonzeroIram3 nonzeroIram1+2'
		{
			int c;
			is >> c;
			const auto& dsp = sc.xp(c).dsp();
			size_t nz = 0, n3 = 0, n12 = 0;
			int64_t mx = 0, sum = 0;
			for (const auto w : dsp.eram())
			{
				const int32_t v = static_cast<int32_t>(w << 8) >> 8;
				if (v) { ++nz; sum += v; mx = std::max<int64_t>(mx, v < 0 ? -v : v); }
			}
			for (const auto w : dsp.iram3()) if (w) ++n3;
			for (const auto w : dsp.state().iram1) if (w) ++n12;
			for (const auto w : dsp.state().iram2) if (w) ++n12;
			std::printf("X %d %zu %lld %lld %zu %zu\n", c, nz, static_cast<long long>(mx), static_cast<long long>(sum), n3, n12);
			std::fflush(stdout);
		}
		else if (cmd == "echo")	// echo <text>: a line to stdout (tags rangescan output)
		{
			std::string rest;
			std::getline(is, rest);
			// 第 117 回: 末尾に内部の時刻 (now) も出す (書き込みの記録の時刻と突き合わせるため)
			std::printf("E%s now=%llu\n", rest.c_str(), static_cast<unsigned long long>(now));
		}
		else if (cmd == "rangescan")	// rangescan <pidLo> <pidHi> <subLo> <subHi> [all]: firmware value (0x296d52) and range (0x297ce4) of each parameter; 'R pid sub value min max' to stdout (out of range only, or all)
		{
			int pl, ph, sl, shi;
			std::string all;
			is >> pl >> ph >> sl >> shi >> all;
			auto& cpu = sc.machine().cpu();
			const auto saved = cpu.regs();
			const uint64_t t0 = cpu.total_states();
			const bool sleep0 = cpu.sleeping();
			// the calls must leave no trace: RAM (external + on-chip) is put back afterwards
			std::vector<uint8_t> ram(0x80000), iram(0x1000);
			for (uint32_t a = 0; a < 0x80000; ++a) { auto* q = sc.busPtr(0x01000000 + a); ram[a] = q ? *q : 0; }
			for (uint32_t a = 0; a < 0x1000; ++a) { auto* q = sc.busPtr(0xfffff000 + a); iram[a] = q ? *q : 0; }
			constexpr uint32_t Ret = 0x00000400;	// any even address the calls never reach
			auto call = [&](uint32_t fn, uint32_t r4, uint32_t r5, uint32_t r6, uint32_t r7, bool& ok) -> uint32_t
			{
				auto& r = cpu.regs();
				r = saved;
				r.sr |= 0xf0;
				r.r[15] = (saved.r[15] - 0x400) & ~3u;
				r.r[4] = r4; r.r[5] = r5; r.r[6] = r6; r.r[7] = r7;
				r.pr = Ret;
				r.pc = fn;
				ok = false;
				cpu.set_sleeping(false);
				for (int i = 0; i < 200000; ++i)
				{
					cpu.step();
					if (cpu.regs().pc == Ret) { ok = true; break; }
				}
				cpu.rewind_states(t0);
				return cpu.regs().r[0];
			};
			const uint32_t scratch = (saved.r[15] - 0x300) & ~3u;
			for (int pid = pl; pid <= ph; ++pid)
				for (int sub = sl; sub <= shi; ++sub)
				{
					bool ok1, ok2;
					const int16_t v = static_cast<int16_t>(call(0x296d52, pid, sub, 0, 0, ok1));
					if (auto* q = sc.busPtr(scratch)) for (int k = 0; k < 8; ++k) q[k] = 0;
					call(0x297ce4, pid, sub, scratch, scratch + 4, ok2);
					auto rd16 = [&](uint32_t a) { auto* q = sc.busPtr(a); return static_cast<int16_t>(q ? (q[0] << 8) | q[1] : 0); };
					const int16_t lo = rd16(scratch), hi = rd16(scratch + 4);
					if (!ok1 || !ok2 || all == "all" || v < lo || v > hi)
						std::printf("R %d %d %d %d %d%s\n", pid, sub, v, lo, hi, (!ok1 || !ok2) ? " hang" : "");
				}
			cpu.regs() = saved;
			cpu.set_sleeping(sleep0);
			cpu.rewind_states(t0);
			for (uint32_t a = 0; a < 0x80000; ++a) if (auto* q = sc.busPtr(0x01000000 + a)) *q = ram[a];
			for (uint32_t a = 0; a < 0x1000; ++a) if (auto* q = sc.busPtr(0xfffff000 + a)) *q = iram[a];
			std::fflush(stdout);
		}
		else if (cmd == "midiout")	// midiout: drain MIDI OUT to the trace: 'MO <sample> <hex bytes>' (DIN, both transmitters), 'MU <sample> <port> <hex>' (USB)
		{
			std::vector<uint8_t> phys;
			sc.readPhysicalMidiOut(phys);
			if (!phys.empty())
			{
				std::fprintf(tr, "MO %llu", static_cast<unsigned long long>(now));
				for (const auto b : phys) std::fprintf(tr, " %02x", b);
				std::fprintf(tr, "\n");
			}
			std::vector<synthLib::SMidiEvent> ev;
			sc.readMidiOut(ev);
			for (const auto& e : ev)
			{
				std::fprintf(tr, "MU %llu %u", static_cast<unsigned long long>(now), e.port);
				if (!e.sysex.empty()) for (const auto b : e.sysex) std::fprintf(tr, " %02x", b);
				else std::fprintf(tr, " %02x %02x %02x", e.a, e.b, e.c);
				std::fprintf(tr, "\n");
			}
		}
		else if (cmd == "writeagg")	// writeagg: dump the XPTRACE_WRITEAGG counts ('WA addr pc n') to the trace
		{
			for (const auto& [k, n] : g_wPairs)
				std::fprintf(tr, "WA %x %x %u\n", static_cast<uint32_t>(k >> 32), static_cast<uint32_t>(k), n);
		}
		else if (cmd == "callram")	// callram <fn hex> <r4> <r5> <r6> <r7>: call a firmware function and keep its RAM changes (registers, time put back)
		{
			std::string f;
			int r4, r5, r6, r7;
			is >> f >> r4 >> r5 >> r6 >> r7;
			auto& cpu = sc.machine().cpu();
			const auto saved = cpu.regs();
			const uint64_t t0 = cpu.total_states();
			const bool sleep0 = cpu.sleeping();
			auto& r = cpu.regs();
			r.sr |= 0xf0;
			r.r[15] = (saved.r[15] - 0x400) & ~3u;
			r.r[4] = static_cast<uint32_t>(r4); r.r[5] = static_cast<uint32_t>(r5); r.r[6] = static_cast<uint32_t>(r6); r.r[7] = static_cast<uint32_t>(r7);
			r.pr = 0x400;
			r.pc = static_cast<uint32_t>(std::strtoul(f.c_str(), nullptr, 16));
			cpu.set_sleeping(false);
			for (int i = 0; i < 5000000; ++i) { cpu.step(); if (cpu.regs().pc == 0x400) break; }
			cpu.regs() = saved;
			cpu.set_sleeping(sleep0);
			cpu.rewind_states(t0);
		}
		else if (cmd == "calltime")	// calltime <fn hex> <r4> <r5> [n]: call a firmware function n times (as rangescan does, r6 / r7 = scratch);
		{							// 'T fn r4 r5 states r0' with the states of one call (the machine state is put back)
			std::string f;
			int r4, r5, n = 1;
			is >> f >> r4 >> r5 >> n;
			const bool steps = n < 0;	// n < 0: one call, every instruction as 'TS pc states' (single-stepped)
			if (steps)
				n = 1;
			const uint32_t fn = static_cast<uint32_t>(std::strtoul(f.c_str(), nullptr, 16));
			auto& cpu = sc.machine().cpu();
			const auto saved = cpu.regs();
			const uint64_t t0 = cpu.total_states();
			const bool sleep0 = cpu.sleeping();
			std::vector<uint8_t> ram(0x80000), iram(0x1000);
			for (uint32_t a = 0; a < 0x80000; ++a) { auto* q = sc.busPtr(0x01000000 + a); ram[a] = q ? *q : 0; }
			for (uint32_t a = 0; a < 0x1000; ++a) { auto* q = sc.busPtr(0xfffff000 + a); iram[a] = q ? *q : 0; }
			constexpr uint32_t Ret = 0x00000400;
			// XPTRACE_CALLSP=<hex>: stack for the call (default: 0x400 below the current task's SP; needed when that
			// region holds code, as with tools/sc8850_servram.py's on-chip RAM image)
			const uint32_t callSp = std::getenv("XPTRACE_CALLSP") ? static_cast<uint32_t>(std::strtoul(std::getenv("XPTRACE_CALLSP"), nullptr, 16)) : ((saved.r[15] - 0x400) & ~3u);
			const uint32_t scratch = callSp + 0x100;
			uint64_t used = 0;
			uint32_t r0 = 0;
			for (int k = 0; k < n; ++k)
			{
				auto& r = cpu.regs();
				r = saved;
				r.sr |= 0xf0;
				r.r[15] = callSp;
				r.r[4] = static_cast<uint32_t>(r4); r.r[5] = static_cast<uint32_t>(r5); r.r[6] = scratch; r.r[7] = scratch + 4;
				r.pr = Ret;
				r.pc = fn;
				cpu.set_sleeping(false);
				if (std::getenv("XPTRACE_CALLNOIRQ"))	// 呼んでいる間は割り込みを受けない (ほかのタスクへの切り替えも起きない、2026-12-18)
					cpu.set_irq_block(true);
				const uint64_t s0 = cpu.total_states();
				for (int i = 0; i < 5000000; ++i)
				{
					const uint32_t pc = cpu.regs().pc;
					const uint64_t b = cpu.total_states();
					cpu.step();
					if (steps)
						std::printf("TS %x %llu\n", pc, static_cast<unsigned long long>(cpu.total_states() - b));
					if (cpu.regs().pc == Ret) break;
				}
				used = cpu.total_states() - s0;
				cpu.set_irq_block(false);
				r0 = cpu.regs().r[0];
				cpu.rewind_states(t0);
			}
			std::printf("T %x %d %d %llu %x\n", fn, r4, r5, static_cast<unsigned long long>(used), r0);
			cpu.regs() = saved;
			cpu.set_sleeping(sleep0);
			cpu.rewind_states(t0);
			for (uint32_t a = 0; a < 0x80000; ++a) if (auto* q = sc.busPtr(0x01000000 + a)) *q = ram[a];
			for (uint32_t a = 0; a < 0x1000; ++a) if (auto* q = sc.busPtr(0xfffff000 + a)) *q = iram[a];
			std::fflush(stdout);
		}
		else if (cmd == "pokeram")
		{
			std::string a, h;
			is >> a;
			uint32_t addr = std::strtoul(a.c_str(), nullptr, 16);
			const uint32_t a0 = addr;
			while (is >> h)
			{
				if (auto* q = sc.busPtr(addr))
					*q = static_cast<uint8_t>(std::strtoul(h.c_str(), nullptr, 16));
				++addr;
			}
			sc.machine().cpu().invalidate_range(a0, addr - a0);	// 解読済みの命令を捨てる (実行したことのあるコードの書き換え、2026-12-18)
		}
		else if (cmd == "dumpram")
		{
			std::string path;
			is >> path;
			FILE* f = std::fopen(path.c_str(), "wb");
			for (uint32_t a = 0x01000000; a < 0x01080000; ++a)
			{
				const auto* q = sc.busPtr(a);
				const uint8_t b = q ? *q : 0;
				std::fwrite(&b, 1, 1, f);
			}
			std::fclose(f);
		}
		else if (cmd == "snap")
			is >> snapEvery;
		else if (cmd == "writerange")	// writerange <lo hex> <hi hex>: XPTRACE_WRITEPC の記録の範囲を途中で替える (2026-12-18、0 0 で止める)
		{
			std::string lo, hi;
			is >> lo >> hi;
			g_wLo = std::strtoul(lo.c_str(), nullptr, 16);
			g_wHi = std::strtoul(hi.c_str(), nullptr, 16);
		}
		else if (cmd == "writes")
		{
			int on;
			is >> on;
			for (int c = 0; c < 2; ++c)
				sc.xp(c).traceWrite = on ? (c ? trace1 : trace) : nullptr;
		}
		else if (cmd == "holdadaptive")
		{
			// As the hardware sampler (ToneSampler.adaptiveRelease): after note-on, every 0.1 s look at
			// the RMS of the last 0.2 s; from 1.2 s on release when 60 dB below the loudest, settled (10
			// levels within +-1.5 dB of their median) or, from 3 s, decaying steadily (slope < -0.5 dB/s,
			// line within 1.5 dB); `longest` samples at the latest. Sends the note-off and logs the hold.
			int ch, key;
			uint64_t longest;
			is >> ch >> key >> longest;
			const uint64_t on = now;
			auto rmsDb = [&]()
			{
				double e = 0;
				for (const auto& f : recent) e += double(f.first) * f.first + double(f.second) * f.second;
				const double r = recent.empty() ? 0 : std::sqrt(e / (2.0 * recent.size()));
				return r > 0 ? 20 * std::log10(r / 8388608.0) : -200.0;
			};
			std::vector<double> levels;
			double loudest = -200;
			run(static_cast<uint64_t>(0.23 * 32000));
			while (true)
			{
				const double elapsed = double(now - on) / 32000.0;
				const double level = rmsDb();
				levels.push_back(level);
				loudest = std::max(loudest, level);
				bool done = now - on >= longest;
				if (elapsed >= 1.2 && !done)
				{
					if (level < loudest - 60)
						done = true;
					else if (levels.size() >= 10)
					{
						std::vector<double> last(levels.end() - 10, levels.end());
						auto sorted = last;
						std::sort(sorted.begin(), sorted.end());
						const double median = sorted[5];
						bool settled = true;
						for (double v : last) settled = settled && std::fabs(v - median) <= 1.5;
						if (settled)
							done = true;
						else if (elapsed >= 3.0)
						{
							double mx = 0.45, my = 0;
							for (double v : last) my += v / 10;
							double sxy = 0, sxx = 0;
							for (int i = 0; i < 10; ++i) { sxy += (i * 0.1 - mx) * (last[i] - my); sxx += (i * 0.1 - mx) * (i * 0.1 - mx); }
							const double slope = sxy / sxx;
							double worst = 0;
							for (int i = 0; i < 10; ++i) worst = std::max(worst, std::fabs(my + slope * (i * 0.1 - mx) - last[i]));
							if (slope < -0.5 && worst < 1.5) done = true;
						}
					}
				}
				if (done)
				{
					uint8_t off[3] = {static_cast<uint8_t>(0x80 | ch), static_cast<uint8_t>(key), 0};
					sc.usbMidiIn(0, off, 3);
					std::fprintf(tr, "# %llu hold %llu\n", static_cast<unsigned long long>(now), static_cast<unsigned long long>(now - on));
					break;
				}
				run(3200);
			}
		}
		else if (cmd == "waitzero")
		{
			// As the hardware sampler after note-off: stop once the last 50 ms are all zero twice in a
			// row (checked every 50 ms); still sounding after `max` samples: All Sound Off on `ch`, then
			// wait for zero again (2 s at most). Logs whether the tail was cut.
			uint64_t maxn;
			int ch;
			is >> maxn >> ch;
			auto zero = [&]()
			{
				if (recent.size() < 1600) return false;
				for (auto it = recent.end() - 1600; it != recent.end(); ++it)
					if (it->first || it->second) return false;
				return true;
			};
			int quiet = 0;
			uint64_t waited = 0;
			while (waited < maxn && quiet < 2) { run(1600); waited += 1600; quiet = zero() ? quiet + 1 : 0; }
			const bool cut = quiet < 2;
			if (cut)
			{
				uint8_t aso[3] = {static_cast<uint8_t>(0xB0 | ch), 120, 0};
				sc.usbMidiIn(0, aso, 3);
				uint64_t extra = 0;
				while (extra < 64000 && quiet < 2) { run(1600); extra += 1600; quiet = zero() ? quiet + 1 : 0; }
			}
			std::fprintf(tr, "# %llu zero cut=%d\n", static_cast<unsigned long long>(now), cut ? 1 : 0);
		}
		else if (cmd == "quiet")
			audio = false;
		else if (cmd == "audio")
			audio = true;
	}
	std::fclose(tr);
	if (wav)
		std::fclose(wav);
	return 0;
}
