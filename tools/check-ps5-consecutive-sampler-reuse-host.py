#!/usr/bin/env python3
"""Execute selected graphics sampler memo across stages with bounded conflicts."""
from pathlib import Path
import shutil
import re
import subprocess
import tempfile

root = Path(__file__).resolve().parents[1]
native = (root / "vendor/encore-active/eden/src/video_core/renderer_vulkan/vk_graphics_pipeline_cost.cpp").read_text()
pinned = (root / "vendor/sources/eden/src/video_core/renderer_vulkan/vk_graphics_pipeline.cpp").read_text()
memo_marker = "    // Sampler table mapping is stable while the paired guest cache locks are"
assert native.count(memo_marker) == 1
# This is the source compiled by the native PS5 Vulkan CMake target; do not
# measure an inactive generator or an unselected standalone copy.
cmake=(root/"headless/vulkan.cmake").read_text()
assert 'file(COPY ' in cmake and 'EDEN_ACTIVE_VULKAN' in cmake
assert 'vk_graphics_pipeline' in cmake and '_cost.cpp' in cmake
assert 'PORT_BUILD_DIR' in cmake

begin = native.index(memo_marker)
end = native.index("    const auto config_stage{[&](size_t stage)", begin)
memo = native[begin:end]
assert memo.count("std::array<SamplerMemo, 16> sampler_memo;") == 1
assert memo.count("u32 occupied_sampler_slots{};") == 1
assert memo.count("texture_cache.GetSamplerId(handle, false)") == 2
assert memo.count("occupied_sampler_slots |= bit;") == 1
assert "entry.valid" not in memo
assert memo.count("entry.handle == handle") == 1
loop_begin = native.index("        for (const auto& desc : info.texture_descriptors)", end)
loop_end = native.index("        if constexpr (Spec::has_images) {", loop_begin)
loop = native[loop_begin:loop_end]
assert loop.count("views.push_back({handle.first});") == 1
assert loop.count("samplers.push_back(resolve_sampler(handle.second));") == 1
# The reference implementation is the exact pinned historical C++ descriptor
# loop, not a rewritten reference approximating the former behavior.
pinned_begin=pinned.index("        for (const auto& desc : info.texture_descriptors) {")
pinned_end=pinned.index("        if constexpr (Spec::has_images) {",pinned_begin)
pinned_loop=pinned[pinned_begin:pinned_end]
assert pinned_loop.count("VideoCommon::SamplerId sampler{texture_cache.GetSamplerId(handle.second, false)};")==1
assert pinned_loop.count("samplers.push_back(sampler);")==1
assert pinned_loop.count("views.push_back({handle.first});")==1


# F07 P0.4: an empty FillImageViews call also resets the deletion/retry latch.
# Keep the sampler memo's parity check tied to that selected graphics block,
# without reinstating the unsafe empty-view skip.
fill_marker = "    // FillImageViews resets the image-deletion/retry latch"
assert native.count(fill_marker) == 1
fill_at = native.index(fill_marker)
fill_end = native.index("\n    }", fill_at) + len("\n    }")
fill_block = native[fill_at:fill_end]
assert fill_block.count("texture_cache.FillImageViews(") == 1
assert "if (!views.empty())" not in fill_block
assert native.index("texture_cache.UpdateRenderTargets(false)") > fill_end
assert native.index("texture_cache.CheckFeedbackLoop(") > fill_end

program = r"""
#include <algorithm>
#include <array>
#include <atomic>
#include <cassert>
#include <chrono>
#include <cstdint>
#include <cstdio>
#include <mutex>
#include <thread>
#include <utility>
#include <vector>
using u32 = std::uint32_t;
namespace VideoCommon { using SamplerId = u32; }
struct Descriptor {
    std::vector<std::pair<u32,u32>> handles;
    u32 count{};
};
struct Info { std::vector<Descriptor> texture_descriptors; };
struct TexCache {
    unsigned lookups{};
    u32 generation_offset{100};
    bool expensive_lookup{};
    std::uint64_t pressure{};
    VideoCommon::SamplerId GetSamplerId(u32 handle, bool compute) {
        assert(!compute);
        ++lookups;
        if (expensive_lookup) {
            // Fixed synthetic cost on BOTH paths. Never represent this as a
            // measurement of real GPU/driver cache lookup latency.
            std::uint64_t value = handle + generation_offset;
            for (unsigned i = 0; i < 1024; ++i)
                value = (value * 1664525ULL + 1013904223ULL) ^ (value >> 7);
            pressure += value;
        }
        return handle + generation_offset;
    }
};
struct View { u32 index{}; };
struct CaseResult {
    std::vector<View> views;
    std::vector<VideoCommon::SamplerId> samplers;
};
static CaseResult configure(const std::array<Info, 2>& stages,
                            TexCache& texture_cache) {
    CaseResult result;
    auto& views = result.views;
    auto& samplers = result.samplers;
    const auto read_handle = [](const auto& desc, u32 index) {
        return desc.handles.at(index);
    };
""" + memo + r"""
    for (const auto& info : stages) {
""" + loop + r"""
    }
    return result;
}
// Comparable direct-reference path: one sampler lookup per descriptor.
// This is an isolated fixture, not a replay of historical guest timing.
static CaseResult configure_reference(const std::array<Info, 2>& stages,
                                      TexCache& texture_cache) {
    CaseResult result;
    auto& views = result.views;
    auto& samplers = result.samplers;
    const auto read_handle = [](const auto& desc, u32 index) {
        return desc.handles.at(index);
    };
    for (const auto& info : stages) {
""" + pinned_loop + r"""
    }
    return result;
}
// Host-only same-draw lock A/B using native-extracted descriptor loops.
// Multiple medians and alternating order reduce scheduler/cache-warm-up bias.
struct LockBudget {std::uint64_t held_ns{}, wait_ns{}, checksum{}; unsigned lookups{};};
using Clock = std::chrono::steady_clock;
using Config = CaseResult(*)(const std::array<Info,2>&,TexCache&);
static LockBudget lock_budget(Config config, const std::array<Info,2>& stages) {
    TexCache cache{};
    cache.expensive_lookup = true;
    std::mutex mutex;
    std::atomic<bool> running{true};
    std::atomic<unsigned> contender_entries{};
    std::thread contender([&] {
        while (running.load(std::memory_order_relaxed)) {
            {std::lock_guard lk(mutex);++contender_entries;}
            std::this_thread::yield();
        }
    });
    LockBudget result{};
    constexpr unsigned draws = 2048;
    for (unsigned i = 0; i < draws; ++i) {
        const auto started=Clock::now();
        mutex.lock();
        const auto entered=Clock::now();
        const auto descriptors=config(stages,cache);
        const auto finished=Clock::now();
        mutex.unlock();
        result.wait_ns+=static_cast<std::uint64_t>(
            std::chrono::duration_cast<std::chrono::nanoseconds>(entered-started).count());
        result.held_ns+=static_cast<std::uint64_t>(
            std::chrono::duration_cast<std::chrono::nanoseconds>(finished-entered).count());
        assert((descriptors.samplers==std::vector<u32>{107,107,109,107,109,109,107}));
    }
    running.store(false,std::memory_order_relaxed);
    contender.join();
    result.lookups=cache.lookups;
    result.checksum=cache.pressure;
    assert(result.checksum != 0); // prevent benchmark optimizer eliminating lookup work
    // The waiter is a real concurrent mutex contender, not a virtual cost.
    assert(contender_entries.load(std::memory_order_relaxed)>0);
    return result;
}
static std::uint64_t median_held(std::array<std::uint64_t,5> ns) {
    std::sort(ns.begin(),ns.end());
    return ns[2];
}
int main() {
    TexCache cache{};
    std::array<Info, 2> stages{};
    auto empty = configure(stages, cache);
    assert(empty.views.empty() && empty.samplers.empty() && cache.lookups == 0);

    stages[0].texture_descriptors = {
        {{{1,7},{2,7},{3,9},{4,7},{5,9}},5},
    };
    stages[1].texture_descriptors = {
        {{{6,9},{7,7}},2},
    };
    auto a = configure(stages, cache);
    assert(cache.lookups == 2); // A,B,A,B across two shader stages.
    assert(a.views.size() == 7 && a.samplers.size() == 7);
    assert(a.views.front().index == 1 && a.views.back().index == 7);
    assert((a.samplers == std::vector<u32>{107,107,109,107,109,109,107}));

    // Quantify work eliminated on the SAME descriptor fixture. Direct lookup
    // has seven cache calls; the maintained per-draw memo has two. Equality
    // of views and IDs guards correctness instead of assuming less work is
    // always safe. No timing or FC27 frame gain is inferred from this mock.
    TexCache reference_cache{};
    const auto reference = configure_reference(stages, reference_cache);
    assert(reference.views.size() == a.views.size());
    for (std::size_t index = 0; index < a.views.size(); ++index)
        assert(reference.views[index].index == a.views[index].index);
    assert(reference.samplers == a.samplers);
    assert(reference_cache.lookups == 7 && cache.lookups == 2);
    std::printf("F01_SAMPLER_LOOKUP_FIXTURE descriptors=7 reference_calls=%u "
                "maintained_calls=%u avoided_calls=%u scope=host_mock\n",
                reference_cache.lookups, cache.lookups,
                reference_cache.lookups - cache.lookups);

    auto b = configure(stages, cache);
    assert(cache.lookups == 4); // No sampler ID outlives a draw.
    assert(b.samplers == a.samplers);

    // Colliding indices now retain both IDs within one draw.
    stages[0].texture_descriptors = {{{{1,7},{2,23},{3,7}},3}};
    stages[1].texture_descriptors = {{{{4,7}},1}};
    auto conflict = configure(stages, cache);
    assert(cache.lookups == 6); // 7,23 each resolved once, later hits.
    assert((conflict.samplers == std::vector<u32>{107,123,107,107}));

    // Texture identity is independent of the sampler identity.
    stages[0].texture_descriptors = {{{{1,7},{1,9},{2,7}},3}};
    stages[1].texture_descriptors.clear();
    auto same_view = configure(stages, cache);
    assert(cache.lookups == 8);
    assert((same_view.samplers == std::vector<u32>{107,109,107}));
    assert(same_view.views[0].index == same_view.views[1].index);

    // A later draw must never retain the previous descriptor generation.
    cache.generation_offset = 200;
    auto refreshed = configure(stages, cache);
    assert(cache.lookups == 10);
    assert((refreshed.samplers == std::vector<u32>{207,209,207}));

    // Restore the identical cross-stage seven-descriptor workload after
    // collision/generation correctness tests changed 'stages' above.
    std::array<Info,2> budget_stages{};
    budget_stages[0].texture_descriptors = {
        {{{1,7},{2,7},{3,9},{4,7},{5,9}},5},
    };
    budget_stages[1].texture_descriptors = {
        {{{6,9},{7,7}},2},
    };
    // Real mutex contender with a fixed synthetic GetSamplerId cost.
    std::array<std::uint64_t,5> old_hold{},current_hold{};
    std::array<std::uint64_t,5> old_wait{},current_wait{};
    for (unsigned round=0;round<5;++round) {
        const auto run_old = [&] {
            auto m=lock_budget(configure_reference,budget_stages);
            assert(m.lookups==2048*7);
            old_hold[round]=m.held_ns;old_wait[round]=m.wait_ns;
        };
        const auto run_new = [&] {
            auto m=lock_budget(configure,budget_stages);
            assert(m.lookups==2048*2);
            current_hold[round]=m.held_ns;current_wait[round]=m.wait_ns;
        };
        if (round%2) {run_new();run_old();}
        else {run_old();run_new();}
    }
    const auto old_median=median_held(old_hold);
    const auto new_median=median_held(current_hold);
    assert(old_median>new_median);
    // Guard against fixture regressions, not a claim of real PS5 gains.
    assert(new_median*10 < old_median*9);
    std::sort(old_wait.begin(),old_wait.end());
    std::sort(current_wait.begin(),current_wait.end());
    std::printf("F01_NATIVE_SOURCE_LOCK_BUDGET draws=2048 descriptors=7 "
                "prior_calls=14336 maintained_calls=4096 "
                "prior_held_ns=%llu maintained_held_ns=%llu "
                "prior_wait_ns=%llu maintained_wait_ns=%llu "
                "scope=host_synthetic_lookup_and_real_contender\n",
                static_cast<unsigned long long>(old_median),
                static_cast<unsigned long long>(new_median),
                static_cast<unsigned long long>(old_wait[2]),
                static_cast<unsigned long long>(current_wait[2]));
    std::puts("F01_NATIVE_SELECTION_SOURCE_PASS ps5_real_latency_unmeasured");
}
"""
compiler = shutil.which("clang++") or shutil.which("g++") or shutil.which("c++")
assert compiler, "C++20 compiler required"
with tempfile.TemporaryDirectory(prefix="encore-gfx-memo-") as temp:
    path = Path(temp) / "sampler.cpp"
    path.write_text(program)
    for opt in ("-O0", "-O2"):
        exe = Path(temp) / ("sampler" + opt)
        subprocess.run([compiler, "-std=c++20", opt, "-pthread", "-Wall", "-Wextra",
                        "-Werror", "-fsanitize=undefined", "-fno-sanitize-recover=all",
                        str(path), "-o", str(exe)], check=True, timeout=45)
        result = subprocess.run([str(exe)], check=True, timeout=20,
                                capture_output=True, text=True)
        expected = ("F01_SAMPLER_LOOKUP_FIXTURE descriptors=7 "
                    "reference_calls=7 maintained_calls=2 avoided_calls=5 "
                    "scope=host_mock")
        assert expected in result.stdout, (opt, result.stdout)
        print(expected, opt, flush=True)
        budget = re.search(r"^F01_NATIVE_SOURCE_LOCK_BUDGET .*?$",
                           result.stdout, re.MULTILINE)
        assert budget, (opt, result.stdout[-2400:])
        selection = "F01_NATIVE_SELECTION_SOURCE_PASS ps5_real_latency_unmeasured"
        assert selection in result.stdout, (opt, result.stdout[-1400:])
        print(budget.group(0), opt, flush=True)
        print(selection, opt, flush=True)
        print("GPU_PER_DRAW_SAMPLER_MEMO_PASS", opt, flush=True)


# Exercise the exact secondary-address helper and all six live renderers.
# Fixed FC27 samplers and same-index dynamic pairs must not be conflated.
owner_dir = root / "vendor/encore-active/eden/src/video_core/renderer_vulkan"
gl_owner_dir = owner_dir.parent / "renderer_opengl"
shader_info = (owner_dir.parent.parent / "shader_recompiler/shader_info.h").read_text()
helper_start = "template <typename Descriptor, typename Offset>\n[[nodiscard]] constexpr Offset SecondaryTextureHandleOffset("
assert shader_info.count(helper_start) == 1
at = shader_info.index(helper_start)
helper = shader_info[shader_info.index("// Exact guest 32-bit handle algebra."):shader_info.index("\n}", at) + 2]
sentinels = "\n".join("[[maybe_unused]] " + line for line in shader_info.splitlines()
                      if line.startswith("constexpr u32 ") and "_HANDLE_CBUF_INDEX = " in line)
assert "ATTRIBUTE_HANDLE_CBUF_INDEX = " in sentinels
assert "IMMEDIATE_HANDLE_CBUF_INDEX = " in sentinels
handle_fixture = r"""
#include <array>
#include <cassert>
#include <cstdint>
#include <type_traits>
#include "video_core/native_graphics_cbuf_bounds.h"
using u32 = std::uint32_t;
using u64 = std::uint64_t;
using GPUVAddr = std::uint64_t;
#define ASSERT(x) assert(x)
namespace Shader {
__HANDLE_SENTINELS__
struct TextureDescriptor {
    u32 cbuf_index{}, cbuf_offset{}, size_shift{}, shift_left{}, count{1};
    bool has_secondary{};
    u32 secondary_cbuf_index{}, secondary_cbuf_offset{}, secondary_shift_left{};
    bool secondary_is_dynamic{};
    u32 primary_mask{~0U}, secondary_mask{~0U};
    u32 literal_bits{};
};
struct TextureBufferDescriptor : TextureDescriptor {};
struct ImageDescriptor {
    u32 cbuf_index{}, cbuf_offset{}, size_shift{}, shift_left{}, count{1};
    u32 primary_mask{~0U};
    u32 literal_bits{};
    bool has_secondary{};
    u32 secondary_cbuf_index{}, secondary_cbuf_offset{}, secondary_shift_left{};
    bool secondary_is_dynamic{};
    u32 secondary_mask{~0U};
};
struct ImageBufferDescriptor : ImageDescriptor {};
__SECONDARY_OFFSET_HELPER__
}
using Shader::TextureDescriptor;
using Shader::TextureBufferDescriptor;
struct Buffer {
    GPUVAddr address{};
    bool enabled{true};
    GPUVAddr Address() const { return address; }
};
struct Memory {
    std::array<u32, 32> words{};
    template<typename T> T Read(GPUVAddr addr) {
        assert(addr % 4 == 0);
        return static_cast<T>(words.at(addr / 4));
    }
};
static u32 TexturePair(u32 raw, bool) { return raw; }
int main() {
    std::array<Buffer, 18> cbufs{{{0,true},{64,true}}};
    cbufs[17].enabled=false;
    [[maybe_unused]] struct RootTables {
        std::array<std::array<u32,64>,8> tables{};
        bool loaded{true};
    } root_tables;
    root_tables.tables[7][61]=0x1234;
    root_tables.tables[7][62]=0x5678;
    root_tables.tables[7][63]=0x42;
    [[maybe_unused]] const struct { u32 const_buffer_enable_mask; } qmd{3};
    [[maybe_unused]] const u32 attribute_handle = 42;
    const bool via_header_index = false;
    Memory memory;
    memory.words[1] = 1;
    memory.words[3] = 2;
    memory.words[5] = 3;
    memory.words[18] = 0x10; // fixed sampler at 64 + 8
    memory.words[20] = 0x22; // deliberately different neighboring words
    memory.words[22] = 0x33;
    memory.words[12] = 0x44; // fixed sampler in primary bank
    __MEMORY_BINDING__
    __READ_HANDLE__
    const auto verify = [&](auto desc) {
        desc.cbuf_index = 0;
        desc.cbuf_offset = 4;
        desc.size_shift = 3;
        desc.shift_left = 1;
        desc.has_secondary = true;
        desc.secondary_cbuf_index = 1;
        desc.secondary_cbuf_offset = 8;
        desc.secondary_shift_left = 8;
        for (u32 i = 0; i < 3; ++i)
            assert(read_handle(desc, i) == (0x1000u | ((i + 1) << 1)));
        desc.secondary_is_dynamic = true;
        constexpr std::array<u32, 3> samplers{0x10,0x22,0x33};
        for (u32 i = 0; i < 3; ++i)
            assert(read_handle(desc, i) == ((samplers[i] << 8) | ((i + 1) << 1)));
        desc.secondary_is_dynamic = false;
        desc.secondary_cbuf_index = 0;
        desc.secondary_cbuf_offset = 48;
        for (u32 i = 0; i < 3; ++i)
            assert(read_handle(desc, i) == (0x4400u | ((i + 1) << 1)));
        desc.primary_mask = 1U;
        desc.secondary_mask = 0x40U;
        for (u32 i = 0; i < 3; ++i)
            assert(read_handle(desc, i) == (0x4000U | (((i + 1) & 1U) << 1)));
        desc.literal_bits = 0x10000003U;
        for (u32 i = 0; i < 3; ++i)
            assert(read_handle(desc, i) == (0x10004003U | (((i + 1) & 1U) << 1)));
        desc.has_secondary = false;
        desc.primary_mask = ~0U;
        for (u32 i = 0; i < 3; ++i)
            assert(read_handle(desc, i) == (0x10000003U | ((i + 1) << 1)));
        desc.literal_bits = 0;
        for (u32 i = 0; i < 3; ++i)
            assert(read_handle(desc, i) == ((i + 1) << 1));
        desc.primary_mask = 1U;
        for (u32 i = 0; i < 3; ++i)
            assert(read_handle(desc, i) == (((i + 1) & 1U) << 1));
        desc.primary_mask = ~0U;
        desc.shift_left = Shader::TEXTURE_HANDLE_RIGHT_SHIFT | 1U;
        for (u32 i = 0; i < 3; ++i)
            assert(read_handle(desc, i) == ((i + 1) >> 1));
        desc.has_secondary = true;
        desc.secondary_mask = ~0U;
        desc.secondary_shift_left = Shader::TEXTURE_HANDLE_RIGHT_SHIFT | 2U;
        for (u32 i = 0; i < 3; ++i)
            assert(read_handle(desc, i) == (((i + 1) >> 1) | (0x44U >> 2)));
        desc.has_secondary = false;
        desc.shift_left = 0;
        desc.cbuf_index = Shader::IMMEDIATE_HANDLE_CBUF_INDEX;
        for (const u32 raw : std::array<u32, 3>{0U, 0x12345003U, 0xffffffffU}) {
            desc.cbuf_offset = raw;
            assert(read_handle(desc, 0) == raw);
        }
    };
    verify(Shader::TextureDescriptor{});
    verify(Shader::TextureBufferDescriptor{});
    verify(Shader::ImageDescriptor{});
    verify(Shader::ImageBufferDescriptor{});
    const auto verify_storage = [&](auto desc) {
        desc.cbuf_index = 0;
        desc.cbuf_offset = 4;
        desc.size_shift = 3;
        desc.primary_mask = 1U;
        desc.shift_left = 4;
        for (u32 i = 0; i < 3; ++i)
            assert(read_handle(desc, i) == (((i + 1) & 1U) << 4));
        desc.literal_bits = 0x120003U;
        for (u32 i = 0; i < 3; ++i)
            assert(read_handle(desc, i) == (0x120003U | (((i + 1) & 1U) << 4)));
        desc.primary_mask = ~0U;
        desc.literal_bits = 0x120000U;
        desc.shift_left = Shader::TEXTURE_HANDLE_RIGHT_SHIFT | 1U;
        for (u32 i = 0; i < 3; ++i)
            assert(read_handle(desc, i) == (0x120000U | ((i + 1) >> 1)));
    };
    verify_storage(Shader::ImageDescriptor{});
    verify_storage(Shader::ImageBufferDescriptor{});
    __ROOT_VERIFY__
    constexpr std::array<u32, 8> values{0,1,7,0x12345003U,0x80000000U,
                                          0xffff0000U,0xffffffffU,0xabcdefffU};
    constexpr std::array<u32, 8> masks{0,1,0x55555555U,0xaaaaaaaaU,
                                         0xffffU,0xfff00000U,0x80000000U,~0U};
    constexpr std::array<u32, 8> shifts{0,1,4,16,30,31,32,63};
    for (u32 word : values) for (u32 mask : masks)
        for (u32 first : shifts) for (u32 second : shifts)
        for (bool right_first : {false,true}) for (bool right_second : {false,true}) {
            u32 stored_mask = ~0U, stored_shift = 0;
            Shader::AppendTextureHandleShift(stored_mask, stored_shift, first, right_first);
            Shader::AppendTextureHandleMask(stored_mask, stored_shift, mask);
            Shader::AppendTextureHandleShift(stored_mask, stored_shift, second, right_second);
            const u32 a = first < 32 ? (right_first ? word >> first : word << first) : 0U;
            const u32 b = second < 32
                ? (right_second ? (a & mask) >> second : (a & mask) << second) : 0U;
            assert(Shader::TransformTextureHandleWord(word, stored_mask, stored_shift) == b);
            assert(Shader::TransformTextureHandleWordWide(word, stored_mask, stored_shift) == b);
        }
    assert(!Shader::ValidTextureHandleShift(32));
    assert(!Shader::ValidTextureHandleShift(Shader::TEXTURE_HANDLE_RIGHT_SHIFT));
    assert(!Shader::ValidTextureHandleShift(Shader::TEXTURE_HANDLE_RIGHT_SHIFT | 32U));
    assert(Shader::TransformTextureHandleWordWide(3U,~0U,31U) > 0xffffffffU);
}
"""
with tempfile.TemporaryDirectory(prefix="encore-fixed-sampler-") as temp:
    owners = [(owner_dir / f"vk_{kind}_pipeline{suffix}.cpp", kind == "graphics")
              for kind in ("graphics", "compute") for suffix in ("", "_cost")]
    owners += [(gl_owner_dir / f"gl_{kind}_pipeline.cpp", True)
               for kind in ("graphics", "compute")]
    for owner, pointer in owners:
        source = owner.read_text()
        start = source.index("const auto read_handle{[&](const auto& desc, u32 index)")
        end = source.index("}};", start) + len("}};")
        handle = source[start:end]
        # The draw-time handle program branch is qualified by the shared
        # descriptor/handle host test; strip only that reviewed branch so this
        # sampler-memo fixture keeps its frozen descriptor-handle stub.
        handle = re.sub(r"\n\s*if \(desc\.handle_program != ~0U\) \{.*?\n\s*\}\n",
                        "\n", handle, count=1, flags=re.S)
        root_verify = ""
        if owner.parent == owner_dir and owner.name.startswith("vk_graphics_pipeline"):
            word_start = source.index("const auto read_cbuf_word =")
            word_end = source.index("};",word_start)+2
            assert word_end < start
            handle = source[word_start:word_end]+"\n"+handle
            root_verify = r"""
    const auto verify_root = [&](auto desc) {
        desc.cbuf_index=17;
        desc.cbuf_offset=2036;
        desc.size_shift=2;
        desc.count=2;
        assert(read_handle(desc,0)==0x1234);
        assert(read_handle(desc,1)==0x5678);
        desc.has_secondary=true;
        desc.secondary_cbuf_index=17;
        desc.secondary_cbuf_offset=2044;
        desc.secondary_shift_left=16;
        assert(read_handle(desc,0)==0x421234);
        assert(read_handle(desc,1)==0x425678);
        desc.primary_mask=0xff;
        desc.literal_bits=0x80000000;
        assert(read_handle(desc,1)==0x80420078);
        root_tables.tables[7][62]=0xabcd;
        assert(read_handle(desc,1)==0x804200cd);
        root_tables.tables[7][62]=0x5678;
    };
    verify_root(Shader::TextureDescriptor{});
    verify_root(Shader::TextureBufferDescriptor{});
    verify_root(Shader::ImageDescriptor{});
    verify_root(Shader::ImageBufferDescriptor{});
"""
        binding = "auto* gpu_memory = &memory;" if pointer else "auto& gpu_memory = memory;"
        fixture = handle_fixture.replace("__HANDLE_SENTINELS__", sentinels).replace(
            "__SECONDARY_OFFSET_HELPER__", helper).replace(
            "__MEMORY_BINDING__", binding).replace("__READ_HANDLE__", handle).replace(
            "__ROOT_VERIFY__", root_verify)
        cpp = Path(temp) / (owner.stem + ".cpp")
        exe = Path(temp) / owner.stem
        cpp.write_text(fixture)
        subprocess.run([compiler, "-std=c++20", "-O2", "-Wall", "-Wextra", "-Werror",
                        "-fsanitize=undefined", "-fno-sanitize-recover=all",
                        "-I",str(owner_dir.parent.parent),str(cpp), "-o", str(exe)], check=True, timeout=45)
        subprocess.run([str(exe)], check=True, timeout=20)
        print(f"FIXED_SECONDARY_SAMPLER_PASS owner={owner.name} descriptors=4 affine=1 shared_index=1 immediate=1 literal_bits=1 right_shift=1 storage_pair=1", flush=True)
