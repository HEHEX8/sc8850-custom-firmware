// 検証用: XP の IRAM3 パラメーターの追従が目標 (Reverb Time 0xe1 → 14400) に届くか
#include "xp/xp_dsp.h"
#include <cstdio>

int main()
{
	for(const bool lands : {false, true})
	{
		for(const uint16_t rate : {64, 256, 1024, 4096, 16384, 65535})
		{
			xpLib::Dsp d;
			d.setRampLandsOnTarget(lands);
			d.setIram3Target(0x1b, 0xe1, 0);
			const std::array<uint16_t, 4> rates{rate, rate, rate, rate};
			for(uint32_t i = 0; i < 2000000; ++i)
				d.stepIram3Ramps(rates, 0, static_cast<uint8_t>(i));
			const auto cell = d.state().iram3[0x1b | 0x20];
			const auto current = static_cast<int16_t>((cell >> 10) & 0xffff);
			std::printf("lands=%d rate=%5u: current %d (target %d)\n", lands, rate, current, 0xe1 * 64);
		}
	}
}
