// 解析の道具のための速い LSP の模型。gearmulator 自身の LSP インタープリター (custom_chips/lsp、ヘッダーだけ) を
// ctypes 用の C のインターフェースで包む (tools/dsp/lspfast.py)。ビルド: tools/dsp/build_lspsim.sh
#include "lsp_interpreter.h"
#include <cstring>
#include <memory>

using namespace lspLib;

struct Sim
{
	LSPProgram prog;
	LSPRuntime rt;
};

static int32_t clampOut(int32_t v) { return v; }

extern "C"
{
	void* sim_new() { auto* s = new Sim(); s->prog.clear(); std::memset(&s->rt, 0, sizeof(s->rt)); return s; }
	void sim_free(void* p) { delete static_cast<Sim*>(p); }
	void sim_copy(void* dst, const void* src)
	{
		auto* d = static_cast<Sim*>(dst); const auto* s = static_cast<const Sim*>(src);
		std::memcpy(&d->prog, &s->prog, sizeof(LSPProgram));
		std::memcpy(&d->rt, &s->rt, sizeof(LSPRuntime));
	}
	void sim_set_words(void* p, const int32_t* words)
	{
		auto* s = static_cast<Sim*>(p);
		for (uint32_t i = 0; i < ProgramWords; ++i) s->prog.words[i] = words[i] & 0xffffff;
		s->prog.cacheProgram();
	}
	void sim_reset(void* p) { auto* s = static_cast<Sim*>(p); std::memset(&s->rt, 0, sizeof(s->rt)); }
	void sim_load_ring(void* p, const int32_t* view, const int32_t* accs)
	{
		auto* s = static_cast<Sim*>(p);
		for (uint32_t m = 0; m < DataRingSize; ++m) s->rt.writeRing(static_cast<uint8_t>(m), view[m]);
		if (accs) std::memcpy(s->rt.accs, accs, sizeof(s->rt.accs));
	}
	void sim_get_ring(void* p, int32_t* view)
	{
		auto* s = static_cast<Sim*>(p);
		for (uint32_t m = 0; m < DataRingSize; ++m) view[m] = s->rt.readRing(static_cast<uint8_t>(m));
	}
	void sim_clear_eram(void* p) { static_cast<Sim*>(p)->rt.clearEram(); }
	// ERAM の中身 (EramSize 語、蓄えた形のまま: 20 ビットの標本)。例えば実機の電源投入時の RAM の代わりの雑音
	void sim_set_eram(void* p, const int32_t* v) { std::memcpy(static_cast<Sim*>(p)->rt.eram, v, sizeof(static_cast<Sim*>(p)->rt.eram)); }
	int sim_exec_eram(void* p) { return static_cast<Sim*>(p)->prog.execEram ? 1 : 0; }
	void sim_force_exec_eram(void* p, int on) { static_cast<Sim*>(p)->prog.execEram = on != 0; }
	void sim_two_delay_slots(int on) { lspLib::g_lspTwoDelaySlots = on != 0; }
	// n 標本。inL/inR は null でもよい (無音)。out も null でよい。
	void sim_run(void* p, int n, const int32_t* inL, const int32_t* inR, int32_t* outL, int32_t* outR)
	{
		auto* s = static_cast<Sim*>(p);
		for (int i = 0; i < n; ++i)
		{
			s->rt.audioInL = inL ? inL[i] : 0;
			s->rt.audioInR = inR ? inR[i] : 0;
			LSPInterpreter::runProgram(s->prog, s->rt);
			if (outL) outL[i] = clampOut(s->rt.audioOutL);
			if (outR) outR[i] = clampOut(s->rt.audioOutR);
		}
	}
}
