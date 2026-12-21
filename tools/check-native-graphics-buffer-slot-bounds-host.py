#!/usr/bin/env python3
"""Compile actual selected graphics binding methods against bounded shader slots."""
from pathlib import Path
import shutil
import subprocess
import tempfile

root = Path(__file__).resolve().parents[1]
current = (root / "vendor/encore-active/eden/src/video_core/buffer_cache/buffer_cache.h").read_text()
base = (root / "vendor/sources/eden/src/video_core/buffer_cache/buffer_cache.h").read_text()
base_hdr = (root / "vendor/sources/eden/src/video_core/buffer_cache/buffer_cache_base.h").read_text()
selected_base_hdr = (root / "vendor/encore-active/eden/src/video_core/buffer_cache/buffer_cache_base.h").read_text()
assert "constexpr u32 NUM_STORAGE_BUFFERS = 16;" in base_hdr
assert "constexpr u32 NUM_STORAGE_BUFFERS = static_cast<u32>(Shader::Info::MAX_SSBOS);" in selected_base_hdr
assert 'static_assert(NUM_STORAGE_BUFFERS <= 64, "storage-buffer bitmasks must fit u64");' in selected_base_hdr
assert 'static_assert(NUM_TEXTURE_BUFFERS <= 32, "texture binding masks must fit u32");' in selected_base_hdr
assert "inline bool FitsGraphicsTextureBufferLimit(const Shader::Info& info) {" in selected_base_hdr
selected_vk_cache = (root / "vendor/encore-active/eden/src/video_core/renderer_vulkan/vk_pipeline_cache.cpp").read_text()
selected_gl_cache = (root / "vendor/encore-active/eden/src/video_core/renderer_opengl/gl_shader_cache.cpp").read_text()
for cache_source, log_tag in ((selected_vk_cache, "Render_Vulkan"),
                              (selected_gl_cache, "Render_OpenGL")):
    guard = "if (!VideoCommon::FitsGraphicsTextureBufferLimit(program.info)) {"
    assert cache_source.count(guard) == 1
    guard_pos = cache_source.index(guard)
    info_pos = cache_source.index("infos[stage_index] = &program.info;", guard_pos)
    block = cache_source[guard_pos:info_pos]
    assert f"LOG_WARNING({log_tag}," in block
    assert '"Skipping graphics pipeline {:016x}: stage {} exceeds {} texture and "' in block
    assert '"image buffer bindings",' in block
    assert "hash, stage_index, VideoCommon::NUM_TEXTURE_BUFFERS);" in block
selected_shader_info = (root / "vendor/encore-active/eden/src/shader_recompiler/shader_info.h").read_text()
capacity = int(selected_shader_info.split("MAX_SSBOS{", 1)[1].split("}", 1)[0])
assert capacity == 64
iterator_start = selected_base_hdr.index("    template <typename Mask, typename Func>\n    static void ForEachEnabledBit(")
iterator = selected_base_hdr[iterator_start:selected_base_hdr.index("\n    }", iterator_start) + len("\n    }")]
assert "constexpr u32 NUM_TEXTURE_BUFFERS = 32;" in base_hdr
assert "constexpr u32 NUM_STAGES = 5;" in base_hdr

def grab(src, signature):
    assert src.count(signature) == 1
    start = src.index(signature)
    return src[start:src.index("\ntemplate <class P>", start + len(signature))].rstrip()

signatures = (
    "bool BufferCache<P>::BindGraphicsStorageBuffer(size_t",
    "void BufferCache<P>::BindGraphicsTextureBuffer(size_t",
    "void BufferCache<P>::BindComputeStorageBuffer(size_t",
)
sections = [grab(current, s) for s in signatures]
for index, section in enumerate(sections):
    assert "[[unlikely]]" in section
    if index < 2:  # Compute bindings have no graphics stage parameter.
        assert "stage >= NUM_STAGES" in section
        assert "stage >= NUM_STAGES" not in grab(base, signatures[index])
    else:
        assert "cbuf_index >= kepler_compute->launch_description.const_buffer_config.size()" not in grab(base, signatures[index])
assert "ssbo_index >= NUM_STORAGE_BUFFERS" in sections[0]
assert "tbo_index >= NUM_TEXTURE_BUFFERS" in sections[1]
assert "cbuf_index >= maxwell3d->state.shader_stages[stage].const_buffers.size()" in sections[0]
assert "cbuf_index >= kepler_compute->launch_description.const_buffer_config.size()" in sections[2]
assert sections[2].index("cbuf_index >= kepler_compute") < sections[2].index(">> cbuf_index")
assert "channel_state->compute_storage_buffers[ssbo_index] = NULL_BINDING;" in sections[2]
assert "written_compute_storage_buffers &= ~(u64{1} << ssbo_index)" in sections[2]
assert sections[0].index("ssbo_index >= NUM_STORAGE_BUFFERS") < sections[0].index(">> ssbo_index")
assert sections[1].index("tbo_index >= NUM_TEXTURE_BUFFERS") < sections[1].index("<< tbo_index")
sections.extend(grab(current, signature) for signature in (
    "void BufferCache<P>::UnbindGraphicsStorageBuffers(size_t",
    "void BufferCache<P>::UnbindComputeStorageBuffers()",
))
# Compile the real validated GPU descriptor address helper used before any
# memory-manager lookup; don't replace its 8/16-byte overflow contract.
address_sig = "constexpr bool IsValidSsboDescriptorAddress("
address_begin = current.index(address_sig)
address_end = current.index("\n\nstatic_assert(IsValidSsboDescriptorAddress(", address_begin)
address_helper = current[address_begin:address_end]
assert "base + offset <= max_addr - (descriptor_bytes - 1)" in address_helper

program = f"#define ACTIVE_STORAGE_SLOTS {capacity}\n" + r"""
#include <array>
#include <bit>
#include <cassert>
#include <cstddef>
#include <cstdint>
#include <cstdio>
#include <initializer_list>
#include <limits>
#include <optional>
#include "video_core/native_graphics_cbuf_bounds.h"
// The production owner is namespace VideoCommon; the isolated C++ fixture
// extracts its member body into a global test class without changing it.
using VideoCommon::NativeRootTableAlias;
using VideoCommon::NativeRootTableStorageWords;
using u32 = std::uint32_t;
using u64 = std::uint64_t;
using GPUVAddr = std::uint64_t;
constexpr size_t NUM_STAGES = 5;
constexpr size_t NUM_STORAGE_BUFFERS = ACTIVE_STORAGE_SLOTS;
constexpr size_t NUM_TEXTURE_BUFFERS = 32;
enum class PixelFormat { R8 };
#define LOG_ERROR(...) (void)0
#define LOG_WARNING(...) (void)0
struct StorageBinding {
    u32 buffer_id{};
    GPUVAddr address{};
    u32 bank{};
    bool writable{};
    u32 size{};
};
constexpr StorageBinding NULL_BINDING{};
struct TextureBinding {
    u32 buffer_id{};
};
struct ConstBuffer { GPUVAddr address{100}; u32 size{4096}; bool enabled{true}; };
struct ShaderStage { std::array<ConstBuffer, 18> const_buffers{}; };
struct StageState { std::array<ShaderStage, NUM_STAGES> shader_stages{}; };
struct RootTables {
    std::array<std::array<u32,64>,8> tables{};
    bool loaded{};
};
struct Maxwell { StageState state; RootTables root_tables; };
struct ComputeConfig { u32 size{4096}; GPUVAddr Address() const { return 100; } };
struct LaunchDescription {
    u32 const_buffer_enable_mask{0xff};
    std::array<ComputeConfig,8> const_buffer_config{};
};
struct Kepler { LaunchDescription launch_description{}; };
struct Memory {
    bool mapped{true};
    bool IsFullyMappedRange(GPUVAddr,u32) const { return mapped; }
};
#define ASSERT(cond) assert(cond)
struct State {
    std::array<u64, NUM_STAGES> enabled_storage_buffers{};
    std::array<u64, NUM_STAGES> written_storage_buffers{};
    std::array<u32, NUM_STAGES> enabled_texture_buffers{};
    std::array<u32, NUM_STAGES> written_texture_buffers{};
    std::array<u32, NUM_STAGES> image_texture_buffers{};
    std::array<std::array<StorageBinding, NUM_STORAGE_BUFFERS>, NUM_STAGES> storage_buffers{};
    std::array<std::array<TextureBinding, NUM_TEXTURE_BUFFERS>, NUM_STAGES> texture_buffers{};
    u32 total_graphics_storage_buffers{};
    u64 enabled_compute_storage_buffers{};
    u64 written_compute_storage_buffers{};
    u32 total_compute_storage_buffers{};
    u32 image_compute_texture_buffers{};
    std::array<StorageBinding, NUM_STORAGE_BUFFERS> compute_storage_buffers{};
};
struct Runtime {
    bool limit{};
    u32 max_bindings{16};
    bool ShouldLimitDynamicStorageBuffers() const { return limit; }
    u32 GetMaxDynamicStorageBuffers() const { return max_bindings; }
};
constexpr u32 NULL_BUFFER_ID = 0;
template <class P> struct BufferCache {
    static constexpr bool SEPARATE_IMAGE_BUFFERS_BINDINGS = true;
    State* channel_state{};
    Maxwell* maxwell3d{};
    Kepler* kepler_compute{};
    Memory memory{};
    Memory* gpu_memory{&memory};
    Runtime runtime{};
    unsigned storage_reads{};
    bool missing_storage{};
    std::optional<u64> last_resolved_addr{};
    std::optional<u64> last_resolved_size{};
    StorageBinding StorageBufferBinding(GPUVAddr address, u32 bank, bool writable,
                                        bool has_size_word, bool nvn_sized=false,
                                        std::optional<u64> resolved_addr=std::nullopt,
                                        std::optional<u64> resolved_size=std::nullopt) {
        assert((!resolved_addr && has_size_word && !nvn_sized) ||
               (resolved_addr && nvn_sized &&
                (!has_size_word || resolved_size.has_value())));
        ++storage_reads;
        last_resolved_addr = resolved_addr;
        last_resolved_size = resolved_size;
        if (missing_storage) return NULL_BINDING;
        return {1, resolved_addr.value_or(address), bank, writable, 64};
    }
    TextureBinding GetTextureBufferBinding(GPUVAddr, u32, PixelFormat) { return {1}; }
""" + address_helper + "\n" + iterator + r"""
    bool BindGraphicsStorageBuffer(size_t stage, size_t ssbo_index, u32 cbuf_index,
                                   u32 cbuf_offset, bool is_written, bool nvn_sized=false);
    void BindGraphicsTextureBuffer(size_t stage, size_t tbo_index, GPUVAddr gpu_addr,
                                   u32 size, PixelFormat format, bool is_written, bool is_image);
    void BindComputeStorageBuffer(size_t ssbo_index, u32 cbuf_index,
                                  u32 cbuf_offset, bool is_written);
    void UnbindGraphicsStorageBuffers(size_t stage);
    void UnbindComputeStorageBuffers();
};
""" + "\n\n".join("template <class P>\n"+v for v in sections) + r"""
int main() {
    State state{};
    Maxwell maxwell{};
    Kepler compute{};
    BufferCache<void> cache{};
    cache.kepler_compute = &compute;
    cache.channel_state = &state;
    cache.maxwell3d = &maxwell;
    // NS1 direct descriptors must retain bank, byte offset, order and
    // read/write semantics across a complete bind/unbind cycle.
    {
        State direct{};
        BufferCache<void> legacy{};
        legacy.channel_state = &direct;
        legacy.maxwell3d = &maxwell;
        legacy.kepler_compute = &compute;
        legacy.runtime.limit = true;
        for (u32 slot = 0; slot < 16; ++slot) {
            const bool writable = (slot % 2) != 0;
            assert(legacy.BindGraphicsStorageBuffer(4, slot, slot, 16 * slot, writable));
            const auto graphics = direct.storage_buffers[4][slot];
            assert(graphics.address == 100 + 16 * slot && graphics.bank == slot &&
                   graphics.writable == writable);
            legacy.BindComputeStorageBuffer(slot, slot % 8, 16 * slot, writable);
            const auto comp = direct.compute_storage_buffers[slot];
            assert(comp.address == 100 + 16 * slot && comp.bank == slot % 8 &&
                   comp.writable == writable);
        }
        assert(direct.enabled_storage_buffers[4] == 0xffff &&
               direct.written_storage_buffers[4] == 0xaaaa);
        assert(direct.enabled_compute_storage_buffers == 0xffff &&
               direct.written_compute_storage_buffers == 0xaaaa);
        assert(direct.total_graphics_storage_buffers == 16 &&
               direct.total_compute_storage_buffers == 16);
        const auto reads = legacy.storage_reads;
        assert(!legacy.BindGraphicsStorageBuffer(4, 16, 0, 0, true));
        legacy.BindComputeStorageBuffer(16, 0, 0, true);
        assert(legacy.storage_reads == reads);
        legacy.UnbindGraphicsStorageBuffers(4);
        legacy.UnbindComputeStorageBuffers();
        assert(!direct.enabled_storage_buffers[4] && !direct.written_storage_buffers[4] &&
               !direct.enabled_compute_storage_buffers && !direct.written_compute_storage_buffers);
        assert(!direct.total_graphics_storage_buffers && !direct.total_compute_storage_buffers);
        // High bits must count as real bindings and retire exactly once.
        legacy.runtime.max_bindings = 64;
        for (u32 slot : {3U, 31U, 32U, 63U}) {
            assert(legacy.BindGraphicsStorageBuffer(1, slot, 5, 12, true));
            legacy.BindComputeStorageBuffer(slot, 7, 12, true);
        }
        assert(direct.total_graphics_storage_buffers == 4 &&
               direct.total_compute_storage_buffers == 4);
        legacy.UnbindGraphicsStorageBuffers(1);
        legacy.UnbindComputeStorageBuffers();
        assert(!direct.enabled_storage_buffers[1] && !direct.written_storage_buffers[1] &&
               !direct.enabled_compute_storage_buffers && !direct.written_compute_storage_buffers);
        assert(!direct.total_graphics_storage_buffers && !direct.total_compute_storage_buffers);
    }
    // An enabled CBUF may point to a missing storage resource. A null
    // descriptor must retain its index but never dirty the dummy buffer.
    {
        State null_state{};
        BufferCache<void> null_cache{};
        null_cache.channel_state = &null_state;
        null_cache.maxwell3d = &maxwell;
        null_cache.kepler_compute = &compute;
        for (u32 slot : {3U, 63U}) {
            const u64 mask = u64{1} << slot;
            null_cache.missing_storage = true;
            assert(!null_cache.BindGraphicsStorageBuffer(1, slot, 5, 0, true));
            null_cache.BindComputeStorageBuffer(slot, 7, 0, true);
            assert(null_state.storage_buffers[1][slot].size == 0);
            assert(null_state.compute_storage_buffers[slot].size == 0);
            assert((null_state.enabled_storage_buffers[1] & mask) != 0);
            assert((null_state.enabled_compute_storage_buffers & mask) != 0);
            assert((null_state.written_storage_buffers[1] & mask) == 0);
            assert((null_state.written_compute_storage_buffers & mask) == 0);
            null_cache.missing_storage = false;
            assert(null_cache.BindGraphicsStorageBuffer(1, slot, 5, 0, true));
            null_cache.BindComputeStorageBuffer(slot, 7, 0, true);
            assert((null_state.written_storage_buffers[1] & mask) != 0);
            assert((null_state.written_compute_storage_buffers & mask) != 0);
        }
    }
    // Invalid mapped backing and a short CBUF must not create storage reads.
    const auto probe_reads = cache.storage_reads;
    cache.memory.mapped = false;
    assert(!cache.BindGraphicsStorageBuffer(4, 15, 0, 2, true));
    assert(cache.storage_reads == probe_reads);
    cache.memory.mapped = true;
    maxwell.state.shader_stages[4].const_buffers[0].size = 2;
    assert(!cache.BindGraphicsStorageBuffer(4, 15, 0, 2, true));
    assert(cache.storage_reads == probe_reads);
    maxwell.state.shader_stages[4].const_buffers[0].size = 4096;
    // Valid endpoints must keep their masks and exact descriptor slots.
    assert(cache.BindGraphicsStorageBuffer(4, 15, 0, 2, true));
    assert(state.enabled_storage_buffers[4] == (u32{1} << 15));
    assert(state.written_storage_buffers[4] == (u32{1} << 15));
    assert(state.storage_buffers[4][15].buffer_id == 1);
    cache.BindGraphicsTextureBuffer(4, 31, 120, 64, PixelFormat::R8, true, true);
    assert(state.enabled_texture_buffers[4] == (u32{1} << 31));
    assert(state.written_texture_buffers[4] == (u32{1} << 31));
    assert(state.texture_buffers[4][31].buffer_id == 1);
    for (size_t slot : {size_t{16}, size_t{31}, size_t{32}, size_t{63}}) {
        assert(cache.BindGraphicsStorageBuffer(4, slot, 0, 2, true));
        assert(state.storage_buffers[4][slot].buffer_id == 1);
    }
    const u64 expected = (u64{1} << 15) | (u64{1} << 16) | (u64{1} << 31) |
                         (u64{1} << 32) | (u64{1} << 63);
    assert(state.enabled_storage_buffers[4] == expected);
    assert(state.written_storage_buffers[4] == expected);
    std::array<u32, 5> visited{};
    size_t visits{};
    BufferCache<void>::ForEachEnabledBit(expected, [&](u32 index) {
        assert(visits < visited.size());
        visited[visits++] = index;
    });
    const std::array<u32, 5> expected_indices{15, 16, 31, 32, 63};
    assert(visits == visited.size() && visited == expected_indices);
    visits = 0;
    BufferCache<void>::ForEachEnabledBit(u32{1} << 31, [&](u32 index) {
        assert(index == 31);
        ++visits;
    });
    assert(visits == 1);
    const auto saved_storage = state.enabled_storage_buffers[4];
    const auto saved_texture = state.enabled_texture_buffers[4];
    const auto saved_total = state.total_graphics_storage_buffers;
    // Reject first overflowing index and arbitrary large index.
    for (size_t bad : {size_t{64}, size_t{1024}}) {
        assert(!cache.BindGraphicsStorageBuffer(4, bad, 0, 2, true));
    }
    for (size_t bad : {size_t{32}, size_t{1024}}) {
        cache.BindGraphicsTextureBuffer(4, bad, 120, 64, PixelFormat::R8, true, true);
    }
    // Reject stage overrun, even for otherwise valid descriptor slots.
    assert(!cache.BindGraphicsStorageBuffer(5, 0, 0, 2, true));
    cache.BindGraphicsTextureBuffer(5, 0, 120, 64, PixelFormat::R8, true, true);
    assert(state.enabled_storage_buffers[4] == saved_storage);
    assert(state.enabled_texture_buffers[4] == saved_texture);
    assert(state.total_graphics_storage_buffers == saved_total);
    // Driver dynamic limit is still accounted only for live bindings.
    cache.runtime.limit = true;
    assert(cache.BindGraphicsStorageBuffer(2, 0, 0, 2, false));
    assert(state.total_graphics_storage_buffers == saved_total + 1);
    for (size_t slot = 1; slot < 16; ++slot) {
        assert(cache.BindGraphicsStorageBuffer(2, slot, 0, 2, false));
    }
    assert(state.total_graphics_storage_buffers == saved_total + 16);
    assert(!cache.BindGraphicsStorageBuffer(2, 16, 0, 2, false));
    assert(state.total_graphics_storage_buffers == saved_total + 16);
    cache.runtime.limit = false;
    // Graphics shader constant-buffer array has 18 entries, 0..17 inclusive.
    assert(cache.BindGraphicsStorageBuffer(0, 1, 17, 0, false));
    const auto gfx_before = state.enabled_storage_buffers[0];
    assert(!cache.BindGraphicsStorageBuffer(0, 2, 18, 0, true));
    assert(!cache.BindGraphicsStorageBuffer(0, 2, 1000, 0, true));
    assert(state.enabled_storage_buffers[0] == gfx_before);
    // A disabled graphics CBUF retains its descriptor position at both
    // sides of the old 32-bit boundary, without reading its stale address.
    for (size_t slot : {size_t{3}, size_t{32}, size_t{63}}) {
        const u64 mask = u64{1} << slot;
        assert(cache.BindGraphicsStorageBuffer(1, slot, 5, 0, true));
        assert(state.storage_buffers[1][slot].buffer_id == 1);
        assert((state.written_storage_buffers[1] & mask) != 0);
        const auto reads_before = cache.storage_reads;
        const auto total_before = state.total_graphics_storage_buffers;
        maxwell.state.shader_stages[1].const_buffers[5].enabled = false;
        assert(!cache.BindGraphicsStorageBuffer(1, slot, 5, 0, true));
        assert(cache.storage_reads == reads_before);
        assert(state.storage_buffers[1][slot].buffer_id == 0);
        assert((state.enabled_storage_buffers[1] & mask) != 0);
        assert((state.written_storage_buffers[1] & mask) == 0);
        assert(state.total_graphics_storage_buffers == total_before);
        maxwell.state.shader_stages[1].const_buffers[5].enabled = true;
        assert(cache.BindGraphicsStorageBuffer(1, slot, 5, 0, true));
        assert(cache.storage_reads == reads_before + 1);
        assert(state.storage_buffers[1][slot].buffer_id == 1);
        assert((state.written_storage_buffers[1] & mask) != 0);
    }
    assert(state.enabled_storage_buffers[1] ==
           ((u64{1} << 3) | (u64{1} << 32) | (u64{1} << 63)));
    assert(state.written_storage_buffers[1] == state.enabled_storage_buffers[1]);
    // Real selected graphics binding consumes register-owned NVN2 SSBO
    // pointer and optional size, even if the descriptor's GMMU page is absent.
    {
        State roots_state{};
        BufferCache<void> roots_cache{};
        roots_cache.channel_state=&roots_state;
        roots_cache.maxwell3d=&maxwell;
        roots_cache.kepler_compute=&compute;
        auto& table=maxwell.root_tables;
        auto& bank=maxwell.state.shader_stages[0].const_buffers[17];
        bank.enabled=false;
        table.tables[7][60]=0x10020U;
        table.tables[7][61]=0;
        table.tables[7][62]=0x2000U;
        table.tables[7][63]=0;
        roots_cache.memory.mapped=false; // no GMMU descriptor read
        const auto reads_before=roots_cache.storage_reads;
        assert(!roots_cache.BindGraphicsStorageBuffer(0,4,17,2032,true));
        assert(roots_cache.storage_reads==reads_before);
        assert(roots_state.storage_buffers[0][4].buffer_id==0);
        table.loaded=true;
        assert(roots_cache.BindGraphicsStorageBuffer(0,4,17,2032,true));
        assert(roots_cache.last_resolved_addr==0x10020U);
        assert(roots_cache.last_resolved_size==0x2000U);
        assert(roots_state.storage_buffers[0][4].address==0x10020U);
        assert((roots_state.written_storage_buffers[0]&(u64{1}<<4))!=0);
        table.tables[7][60]=0x10040U;
        assert(roots_cache.BindGraphicsStorageBuffer(0,4,17,2032,true));
        assert(roots_state.storage_buffers[0][4].address==0x10040U);
        assert(!roots_cache.BindGraphicsStorageBuffer(0,4,17,2044,true));
        assert(roots_state.storage_buffers[0][4].buffer_id==0);
        assert((roots_state.written_storage_buffers[0]&(u64{1}<<4))==0);
        assert(!roots_cache.BindGraphicsStorageBuffer(0,4,17,2033,true));
        table.tables[7][62]=0x3000;
        table.tables[7][63]=0;
        assert(roots_cache.BindGraphicsStorageBuffer(0,4,17,2040,false));
        assert(roots_cache.last_resolved_addr==0x3000);
        assert(!roots_cache.last_resolved_size);
        // A genuine bank-17 CBUF overrides the same root-table bytes.
        bank.enabled=true;
        roots_cache.memory.mapped=true;
        assert(roots_cache.BindGraphicsStorageBuffer(0,4,17,16,false));
        assert(roots_state.storage_buffers[0][4].address==116);
        assert(!roots_cache.last_resolved_addr);
        bank.enabled=false;
        table.loaded=false;
        assert(!roots_cache.BindGraphicsStorageBuffer(0,4,17,2032,true));
        assert((roots_state.written_storage_buffers[0]&(u64{1}<<4))==0);
        bank.enabled=true;
    }
    // Compute constant-buffer enable mask and its table only cover 0..7.
    cache.BindComputeStorageBuffer(0, 7, 0, true);
    assert(state.enabled_compute_storage_buffers == 1U);
    assert(state.written_compute_storage_buffers == 1U);
    assert(state.compute_storage_buffers[0].buffer_id == 1);
    auto comp_before = state.total_compute_storage_buffers;
    cache.BindComputeStorageBuffer(1, 8, 0, true);
    cache.BindComputeStorageBuffer(1, 1000, 0, true);
    assert(state.enabled_compute_storage_buffers == 1U);
    assert(state.total_compute_storage_buffers == comp_before);
    // Rebinding a previously valid SSBO from a disabled compute CBUF must
    // clear the previous launch's buffer and write tracking.
    cache.BindComputeStorageBuffer(2, 7, 0, true);
    assert(state.compute_storage_buffers[2].buffer_id == 1);
    assert((state.written_compute_storage_buffers & (1U << 2)) != 0);
    compute.launch_description.const_buffer_enable_mask = 0;
    cache.BindComputeStorageBuffer(2, 7, 0, true);
    assert(state.compute_storage_buffers[2].buffer_id == 0);
    assert((state.written_compute_storage_buffers & (1U << 2)) == 0);
    // The descriptor slot stays occupied to preserve host binding indices.
    assert((state.enabled_compute_storage_buffers & (1U << 2)) != 0);
    compute.launch_description.const_buffer_enable_mask = 0xff;
    cache.BindComputeStorageBuffer(32, 7, 0, true);
    cache.BindComputeStorageBuffer(63, 7, 0, true);
    assert(state.compute_storage_buffers[32].buffer_id == 1);
    assert(state.compute_storage_buffers[63].buffer_id == 1);
    assert((state.enabled_compute_storage_buffers & (u64{1} << 63)) != 0);
    assert((state.written_compute_storage_buffers & (u64{1} << 63)) != 0);
    const auto compute_mask = state.enabled_compute_storage_buffers;
    cache.BindComputeStorageBuffer(64, 7, 0, true);
    assert(state.enabled_compute_storage_buffers == compute_mask);
    compute.launch_description.const_buffer_enable_mask = 0;
    cache.BindComputeStorageBuffer(63, 7, 0, true);
    assert(state.compute_storage_buffers[63].buffer_id == 0);
    assert((state.written_compute_storage_buffers & (u64{1} << 63)) == 0);
    assert((state.enabled_compute_storage_buffers & (u64{1} << 63)) != 0);
}
"""
compiler = shutil.which("clang++") or shutil.which("g++") or shutil.which("c++")
assert compiler
with tempfile.TemporaryDirectory(prefix="encore-gfx-bound-") as directory:
    source = Path(directory) / "bound.cpp"
    source.write_text(program)
    for opt in ("-O0", "-O2"):
        binary = Path(directory) / ("bound" + opt)
        subprocess.run([compiler, "-std=c++20", opt, "-Wall", "-Wextra", "-Werror",
                        "-fsanitize=address,undefined", "-fno-sanitize-recover=all",
                        "-I",str(root/"vendor/encore-active/eden/src"),
                        str(source), "-o", str(binary)], check=True, timeout=45)
        subprocess.run([str(binary)], check=True, timeout=20)
        print("NATIVE_GRAPHICS_SLOT_BOUNDS_PASS", opt)


# The two GMMU translations must refer to the same physical aligned
# descriptor prefix. Upstream's unchecked subtraction could wrap and bind an
# unrelated host owner, especially across a remap inside the alignment.
ssbo_owner = grab(current, "Binding BufferCache<P>::StorageBufferBinding(")
assert "resolved_addr ? *resolved_addr" in ssbo_owner
assert "resolved_addr ? resolved_size.value_or(0)" in ssbo_owner
assert ssbo_owner.index("resolved_addr ? *resolved_addr") < ssbo_owner.index(
    "IsWithinGPUAddressRange(gpu_addr)")
assert "const u64 prefix_bytes = gpu_addr - aligned_gpu_addr;" in ssbo_owner
assert "size > (std::numeric_limits<GPUVAddr>::max)() - gpu_addr" in ssbo_owner
assert ssbo_owner.index("size > (std::numeric_limits<GPUVAddr>::max)() - gpu_addr") < ssbo_owner.index(
    "const GPUVAddr aligned_gpu_addr = Common::AlignDown(gpu_addr, alignment);")
assert "*aligned_device_addr > (std::numeric_limits<DAddr>::max)() - prefix_bytes" in ssbo_owner
assert "*device_addr != *aligned_device_addr + prefix_bytes" in ssbo_owner
assert ssbo_owner.index("if (!device_addr)") < ssbo_owner.index(
    "const u64 prefix_bytes = gpu_addr - aligned_gpu_addr;")
assert ssbo_owner.index("const u64 prefix_bytes = gpu_addr - aligned_gpu_addr;") < ssbo_owner.index(
    "u64 binding_size = aligned_size;")

# Compile the actual SSBO extent method, independent of the slot-index mock.
ssbo = r"""
#include <algorithm>
#include <cassert>
#include <cstdint>
#include <limits>
#include <optional>
#include <cstdio>
using u32=std::uint32_t;using u64=std::uint64_t;
using GPUVAddr=u64;using DAddr=u64;using BufferId=u32;
constexpr u64 operator""_MiB(unsigned long long n){return n*1024*1024;}
namespace Core {constexpr u64 DEVICE_PAGESIZE=4096;}
namespace Common {
template<class T,class U> T AlignDown(T n,U a){return n&~(T(a)-1);}
template<class T,class U> T AlignUp(T n,U a){return (n+T(a)-1)&~(T(a)-1);}
}
#define LOG_DEBUG(...) ((void)cbuf_index)
#define ASSERT_MSG(x,...) ((void)cbuf_index, (void)(x))
struct Binding {DAddr device_addr{};GPUVAddr gpu_addr{};u32 size{};BufferId buffer_id{};};
constexpr Binding NULL_BINDING{};
struct Memory {
    u64 gpu=0x10020,word=4096,layout=128_MiB;
    u32 reads{};
    u64 address_space_size=1ull<<40;  // Matches the active GMMU default.
    bool IsWithinGPUAddressRange(GPUVAddr addr) const {return addr<address_space_size;}
    std::optional<DAddr> aligned=0x20000,actual=0x20020;
    template<class T>T Read(u64 a){++reads;return static_cast<T>(a==0x1000?gpu:word);}
    u64 GetMemoryLayoutSize(u64){return layout;}
    std::optional<DAddr> GpuToCpuAddress(u64 a){
        return a==Common::AlignDown(gpu,256)?aligned:actual;
    }
};
struct Runtime {u32 GetStorageBufferAlignment()const{return 256;}};
template<class P>struct BufferCache {
    Memory* gpu_memory;Runtime runtime;
    Binding StorageBufferBinding(GPUVAddr,u32,bool,bool,bool,
                                 std::optional<u64> = std::nullopt,
                                 std::optional<u64> = std::nullopt)const;
};
template<class P>
""" + grab(current, "Binding BufferCache<P>::StorageBufferBinding(") + r"""
int main(){
    Memory m;BufferCache<void> b{&m,{}};
    auto get=[&](bool w){return b.StorageBufferBinding(0x1000,0,w,true,false);};
    assert(get(true).size==4128 && get(false).size==8192);
    // Resolved root records must bypass *all* GMMU descriptor-word reads,
    // but still pass the original target-VA/physical-range safety contract.
    const u32 before_reads=m.reads;
    const auto root=b.StorageBufferBinding(0,17,true,true,true,
                                           std::optional<u64>{0x10020},
                                           std::optional<u64>{4096});
    assert(root.size==8_MiB+32 && m.reads==before_reads);
    assert(b.StorageBufferBinding(0,17,true,true,true,
                                  std::optional<u64>{0},
                                  std::optional<u64>{4096}).size==0);
    assert(m.reads==before_reads);
    assert(b.StorageBufferBinding(0,17,false,true,true,
                                  std::optional<u64>{0x10020},
                                  std::optional<u64>{64_MiB}).size==64_MiB+4096);
    assert(m.reads==before_reads);
    m.layout=1ull<<32; m.word=64_MiB;
    assert(get(true).size==64_MiB+32);assert(get(false).size==64_MiB+4096);
    m.word=0;assert(get(true).size==8_MiB+32);assert(get(false).size==8_MiB+4096);
    m.word=(1ull<<32)|1;assert(get(true).size==8_MiB+32);
    m.word=0xffffffff;assert(get(true).size==0&&get(false).size==0);
    m.word=0xfffff000;assert(get(true).size==0xfffff020&&get(false).size==0);
    m.word=4096;m.actual.reset();assert(get(true).size==0&&get(false).size==0);
    m.actual=0x20020;m.aligned.reset();assert(get(true).size==0&&get(false).size==0);
    m.aligned=0x20000;m.actual=~u64{0}-100;assert(get(false).size==0);
    m.actual=0x1000;assert(get(false).size==0);
    // A translated aligned pointer near UINT64_MAX cannot add the
    // alignment prefix without overflowing physical address space.
    m.actual=0x20020;m.aligned=~u64{0}-16;
    assert(get(true).size==0&&get(false).size==0);
    m.aligned=0x20000;
    m.actual=0x20020;m.layout=0;assert(get(true).size==0&&get(false).size==0);
    m.layout=128_MiB;m.gpu=0;assert(get(true).size==0&&get(false).size==0);
    // The guest pointer is admitted against the actual 40-bit GMMU limit,
    // before dereferencing translations or creating a buffer binding.
    m.gpu=1ull<<40;
    m.word=4096;
    assert(get(true).size==0&&get(false).size==0);
    m.gpu=(~u64{0})-4095+32;
    m.word=4063;
    assert(get(true).size==0&&get(false).size==0);
    // The last mapped page is still usable: a writable 4095-byte range
    // and its read-only rounded-page extent both remain representable.
    m.gpu=(1ull<<40)-4096+32;
    m.word=4063;
    assert(get(true).size==4095);
    assert(get(false).size==4096);
    m.word=4064;
    assert(get(true).size==4096&&get(false).size==4096);
}
"""
with tempfile.TemporaryDirectory(prefix="encore-ssbo-extent-") as directory:
    source = Path(directory) / "ssbo.cpp"
    source.write_text(ssbo)
    for opt in ("-O0", "-O2"):
        binary = Path(directory) / ("ssbo" + opt)
        subprocess.run([compiler, "-std=c++20", opt, "-Wall", "-Wextra", "-Werror",
                        "-fsanitize=undefined", "-fno-sanitize-recover=all",
                        str(source), "-o", str(binary)], check=True, timeout=45)
        subprocess.run([str(binary)], check=True, timeout=20)
        print("NATIVE_SSBO_EXTENT_PASS", opt)
