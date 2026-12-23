// SPDX-License-Identifier: GPL-3.0-or-later
// Host witness for WrapGeneric trailing-byte zeroing in ioctl_serialization.h.
// Switch 2 ioctls copy these outputs verbatim into guest memory, so bytes past
// the structures actually written must never keep stale caller contents.
#include <array>
#include <cassert>
#include <cstdint>
#include <span>
#include <vector>
#include "core/hle/service/nvdrv/nvdata.h"
#include "core/hle/service/nvdrv/devices/ioctl_serialization.h"

using namespace Service::Nvidia::Devices;
using Service::Nvidia::NvResult;

struct FixedArg {
    u32 a;
};
struct InlOutArg {
    u32 v;
};

static u32 le32(const u8* p) {
    return u32{p[0]} | (u32{p[1]} << 8) | (u32{p[2]} << 16) | (u32{p[3]} << 24);
}

int main() {
    // Fixed output smaller than the caller buffer: trailing bytes become zero.
    {
        auto call = [](FixedArg& f, auto&, auto&, auto&) -> NvResult {
            f.a = 0x55667788;
            return NvResult::Success;
        };
        std::array<u8, 16> output;
        output.fill(0xcd);
        std::array<u8, 4> inline_output;
        inline_output.fill(0xef);
        const auto result = WrapGeneric<FixedArg, Null, Null, InlOutArg>(
            call, std::span<const u8>{}, std::span<const u8>{},
            std::span<u8>(output), std::span<u8>(inline_output));
        assert(result == NvResult::Success);
        assert(le32(output.data()) == 0x55667788);
        for (size_t i = sizeof(FixedArg); i < output.size(); ++i) {
            assert(output[i] == 0);
        }
        // One inline output written, trailing inline bytes zeroed.
        assert(le32(inline_output.data()) == 0);
        for (size_t i = sizeof(InlOutArg); i < inline_output.size(); ++i) {
            assert(inline_output[i] == 0);
        }
    }
    // Inline output fully written plus an extra trailing square.
    {
        auto call = [](FixedArg& f, auto&, auto&, auto& out) -> NvResult {
            f.a = 0x01020304;
            if (!out.empty()) {
                out.front().v = 0x0a0b0c0d;
            }
            return NvResult::Success;
        };
        std::array<u8, 8> output;
        output.fill(0xaa);
        std::array<u8, 12> inline_output;
        inline_output.fill(0xbb);
        const auto result = WrapGeneric<FixedArg, Null, Null, InlOutArg>(
            call, std::span<const u8>{}, std::span<const u8>{},
            std::span<u8>(output), std::span<u8>(inline_output));
        assert(result == NvResult::Success);
        assert(le32(output.data()) == 0x01020304);
        for (size_t i = sizeof(FixedArg); i < output.size(); ++i) {
            assert(output[i] == 0);
        }
        assert(le32(inline_output.data()) == 0x0a0b0c0d);
        for (size_t i = sizeof(InlOutArg); i < inline_output.size(); ++i) {
            assert(inline_output[i] == 0);
        }
    }
    return 0;
}
