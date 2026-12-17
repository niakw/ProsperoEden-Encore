#!/usr/bin/env python3
"""Compile the selected C++ masked-MRT and framebuffer cache owners (host only).

The original functions come directly from the maintained vendor headers and
template implementation. Stand-in register layouts are only their interfaces,
not a copy of the tested algorithms. This is not a GPU draw or PS5 proof.
"""
from pathlib import Path
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
EDEN = ROOT / "vendor/encore-active/eden/src"
helper = EDEN / "video_core/renderer_vulkan/disabled_color_aliases.h"
targets = EDEN / "video_core/texture_cache/render_targets.h"
cache = EDEN / "video_core/texture_cache/texture_cache.h"
pipeline = EDEN / "video_core/renderer_vulkan/vk_graphics_pipeline_cost.cpp"
portable = EDEN / "video_core/renderer_vulkan/vk_graphics_pipeline.cpp"
fixed = EDEN / "video_core/renderer_vulkan/fixed_pipeline_state.cpp"
header = EDEN / "video_core/renderer_vulkan/vk_graphics_pipeline.h"
native = EDEN / "video_core/renderer_vulkan/vulkan_rasterizer.cpp"

assert helper.is_file() and targets.is_file() and cache.is_file()
for owner in (pipeline, portable):
    s = owner.read_text()
    assert s.count("const Framebuffer* GraphicsPipeline::DrawFramebuffer() const") == 1
    assert s.count("scheduler.RequestRenderpass(DrawFramebuffer());") == 1
    assert "color_slots |= static_cast<u8>(1U << i);" in s
assert 'color_formats = DrawColorFormats(regs);' in fixed.read_text()
assert 'u8 color_slots{0xff};' in header.read_text()
assert 'const Framebuffer* const framebuffer = texture_cache.GetFramebuffer();' in native.read_text(), "clear/copy native full slots changed"
assert 'GetFramebufferId(render_targets.WithColorSlots(color_slots))' in cache.read_text()
assert 'last_framebuffer_color_slots == color_slots' in cache.read_text()

start = 'template <class P>\ntypename P::Framebuffer* TextureCache<P>::GetFramebuffer(u8 color_slots) {'
source = cache.read_text()
assert source.count(start) == 1
body = source.split(start, 1)[1].split('\n}\n', 1)[0]
getter = start + body + '\n}\n'
compiler = shutil.which("clang++") or shutil.which("g++")
assert compiler, "C++20 host compiler unavailable"

with tempfile.TemporaryDirectory(prefix="encore-masked-mrt-") as tmp:
    temp = Path(tmp)
    engine_hdr = temp / "include/video_core/engines/maxwell_3d.h"
    types_hdr = temp / "include/video_core/texture_cache/types.h"
    engine_hdr.parent.mkdir(parents=True)
    types_hdr.parent.mkdir(parents=True)
    engine_hdr.write_text(r'''
#pragma once
#include <array>
#include <cstddef>
#include <cstdint>
using u8 = std::uint8_t;
using u32 = std::uint32_t;
using u64 = std::uint64_t;
namespace Tegra {
enum class RenderTargetFormat : u32 { NONE=0, RGBA8=37, R16=19 };
namespace Engines {
struct Maxwell3D {
    struct Regs {
        static constexpr std::size_t NumRenderTargets = 8;
        struct ColorMask { bool R{},G{},B{},A{}; };
        struct RT {
            u64 addr{};
            RenderTargetFormat format{RenderTargetFormat::NONE};
            u32 width{}, height{}, depth{}, volume{}, base_layer{}, array_pitch{}, tile_mode{};
            u64 Address() const { return addr; }
        };
        struct Control {
            u32 count{};
            std::array<u32, NumRenderTargets> mapping{};
            u32 Map(std::size_t i) const { return mapping[i]; }
        } rt_control;
        std::array<RT, NumRenderTargets> rt{};
        std::array<ColorMask, NumRenderTargets> color_mask{};
        bool color_mask_common{};
    };
};
}
}
''')
    types_hdr.write_text(r'''
#pragma once
#include <array>
#include <bit>
#include <compare>
#include <cstddef>
#include <cstdint>
using u8 = std::uint8_t;
using u32 = std::uint32_t;
using u64 = std::uint64_t;
namespace VideoCommon {
inline constexpr std::size_t NUM_RT=8;
using ImageViewId = u32;
struct Extent2D {
    constexpr auto operator<=>(const Extent2D&) const noexcept = default;
    u32 width{}, height{};
};
}
''')
    cpp = r'''
#include <array>
#include <bit>
#include <cassert>
#include <cstdint>
#include <functional>
#include "video_core/renderer_vulkan/disabled_color_aliases.h"
#include "video_core/texture_cache/render_targets.h"
using Regs = Tegra::Engines::Maxwell3D::Regs;
using namespace VideoCommon;
namespace VideoCommon {
struct Policy { struct Framebuffer { u32 id{}; }; };
template<class P> class TextureCache {
public:
    using FramebufferId = u32;
    RenderTargets render_targets{};
    u64 render_targets_serial{1},last_framebuffer_serial{};
    u8 last_framebuffer_color_slots{};
    FramebufferId last_framebuffer_id{};
    std::array<typename P::Framebuffer,3> slot_framebuffers{{{0},{1},{2}}};
    u32 lookups{};
    FramebufferId GetFramebufferId(const RenderTargets& key) {
        ++lookups;
        return key.color_buffer_ids[1] ? 2 : 1;
    }
    typename P::Framebuffer* GetFramebuffer(u8 color_slots=0xff);
};
}
''' + 'namespace VideoCommon {\n' + getter + '\n}\n' + r'''
int main() {
    Regs regs{};
    regs.rt_control.count=2;
    for (u32 i=0;i<8;i++) regs.rt_control.mapping[i]=i;
    regs.rt[0].addr=0x1000;
    regs.rt[0].format=Tegra::RenderTargetFormat::RGBA8;
    regs.rt[0].width=128; regs.rt[0].height=64;
    regs.rt[1]=regs.rt[0];
    regs.color_mask[0].R=true;
    assert(Vulkan::DisabledColorAliases(regs)==2);
    assert(Vulkan::DrawColorFormats(regs)[1]==0);
    assert(Vulkan::DrawColorFormats(regs)[0]==37);
    regs.color_mask[1].R=true;
    assert(Vulkan::DisabledColorAliases(regs)==0);
    regs.color_mask[1].R=false;
    regs.rt[1].base_layer=1;
    assert(Vulkan::DisabledColorAliases(regs)==0);
    regs.rt[1]=regs.rt[0];
    regs.rt[1].tile_mode=1;
    assert(Vulkan::DisabledColorAliases(regs)==0);
    regs.rt[1]=regs.rt[0];
    regs.rt_control.mapping[1]=0;
    assert(Vulkan::DisabledColorAliases(regs)==0);
    regs.rt_control.mapping[1]=1;
    regs.color_mask_common=true;
    assert(Vulkan::DisabledColorAliases(regs)==0);
    regs.color_mask_common=false;
    regs.color_mask[0].R=false;
    assert(Vulkan::DisabledColorAliases(regs)==2); // keep first disabled slot
    regs.color_mask[0].R=true;
    regs.color_mask[1].R=true;
    regs.rt_control.count=1;
    assert(Vulkan::DisabledColorAliases(regs)==0);

    RenderTargets targets{};
    targets.color_buffer_ids[0]=11; targets.color_buffer_ids[1]=22;
    targets.depth_buffer_id=31;
    const auto masked=targets.WithColorSlots(0xfd);
    assert(masked.color_buffer_ids[0]==11 && masked.color_buffer_ids[1]==0);
    assert(masked.depth_buffer_id==31);
    assert(targets.WithColorSlots(0xff)==targets);
    TextureCache<Policy> cache{};
    cache.render_targets=targets;
    assert(cache.GetFramebuffer()->id==2 && cache.lookups==1);
    assert(cache.GetFramebuffer()->id==2 && cache.lookups==1);
    assert(cache.GetFramebuffer(0xfd)->id==1 && cache.lookups==2);
    assert(cache.GetFramebuffer(0xfd)->id==1 && cache.lookups==2);
    assert(cache.GetFramebuffer()->id==2 && cache.lookups==3);
    ++cache.render_targets_serial;
    assert(cache.GetFramebuffer()->id==2 && cache.lookups==4);
}
''';
    source_file = temp / "test.cpp"
    source_file.write_text(cpp)
    for opt in ("-O0", "-O2"):
        binary = temp / ("masked" + opt)
        subprocess.run([compiler, "-std=c++20", opt, "-Wall", "-Wextra",
                        "-Werror", "-fsanitize=undefined", "-fno-sanitize-recover=all",
                        "-I", str(temp / "include"), "-I", str(EDEN),
                        str(source_file), "-o", str(binary)], check=True, timeout=60)
        subprocess.run([str(binary)], check=True, timeout=20)
print("VULKAN_DISABLED_COLOR_ALIAS_PASS cases=13 source_extracted=1 O0_O2=1 PS5_visual=unverified")
