// SPDX-License-Identifier: GPL-3.0-or-later
#include <array>
#include <cassert>
#include <cstdint>
#include "shader_recompiler/frontend/ir/attribute.h"
#include "video_core/native_vprs.h"

int main() {
    using namespace Shader::IR;
    static_assert(static_cast<std::uint64_t>(Attribute::VprsTableIndex) == 23);
    static_assert(Attribute::VprsTableIndex != Attribute::ViewportMask);
    assert(NameOf(Attribute::VprsTableIndex) == "VprsTableIndex");

    std::array<u32, 16> controls{}, rates_a{}, rates_b{};
    auto state = Tegra::ClassifyNativeVprs(controls, rates_a, rates_b);
    assert(state.enabled == 0 && state.coarse == 0 && state.unsupported == 0);
    assert(state.AllowsFullRate(true) && state.AllowsFullRate(false));

    // Disabled tables ignore their rate nibbles.
    rates_a.fill(0x44444444U);
    rates_b.fill(0x44444444U);
    state = Tegra::ClassifyNativeVprs(controls, rates_a, rates_b);
    assert(state.enabled == 0 && state.unsupported == 0 && state.AllowsFullRate(true));

    // Rate 5 is full pixel rate and is safe even when the fragment writes memory.
    controls[0] = 1;
    rates_a[0] = 0x55555555U;
    rates_b[0] = 0x55555555U;
    state = Tegra::ClassifyNativeVprs(controls, rates_a, rates_b);
    assert(state.enabled == 1 && state.coarse == 0 && state.unsupported == 0);
    assert(state.AllowsFullRate(true) && state.AllowsFullRate(false));

    // Rate 6..11 is coarse: only admitted when the fragment does not write memory.
    rates_a[0] = 0x66666666U;
    rates_b[0] = 0xbbbbbbbbU;
    state = Tegra::ClassifyNativeVprs(controls, rates_a, rates_b);
    assert(state.enabled == 1 && state.coarse == 1 && state.unsupported == 0);
    assert(!state.AllowsFullRate(true) && state.AllowsFullRate(false));

    // Table 15 maps to bit 15 of the enabled mask.
    controls.fill(0);
    controls[15] = 1;
    rates_a.fill(0x55555555U);
    rates_b.fill(0x55555555U);
    state = Tegra::ClassifyNativeVprs(controls, rates_a, rates_b);
    assert(state.enabled == 0x8000U && state.coarse == 0 && state.unsupported == 0);
    assert(state.AllowsFullRate(true));

    // Rate 4 and rate 12 are unsupported and fail closed even without writes.
    for (const u32 rate : {0U, 4U, 12U, 15U}) {
        controls.fill(0);
        controls[0] = 1;
        rates_a.fill(rate | (rate << 4) | (rate << 8) | (rate << 12) | (rate << 16) |
                     (rate << 20) | (rate << 24) | (rate << 28));
        rates_b.fill(0);
        state = Tegra::ClassifyNativeVprs(controls, rates_a, rates_b);
        assert(state.enabled == 1 && state.unsupported == 1);
        assert(!state.AllowsFullRate(false) && !state.AllowsFullRate(true));
    }
    return 0;
}
