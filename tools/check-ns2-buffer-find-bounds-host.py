#!/usr/bin/env python3
"""Compile the maintained BufferCache::FindBuffer with table/span boundary cases.

The native owner is extracted verbatim; the frozen upstream baseline must
remain untouched. This validates guest-buffer admission without a PS5 build.
"""
from pathlib import Path
import os
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
active = (ROOT / "vendor/encore-active/eden/src/video_core/buffer_cache/buffer_cache.h").read_text()
backport = (ROOT / "vendor/sources/eden/src/video_core/buffer_cache/buffer_cache.h").read_text()
needle = "template <class P>\nBufferId BufferCache<P>::FindBuffer(DAddr device_addr, u32 size, bool sparse_compatible) {"
assert active.count(needle) == backport.count(needle) == 1
begin = active.index(needle)
method = active[begin:active.index("\ntemplate <class P>", begin + len(needle))]
assert "page >= page_table.size()" in method
assert "size > (u64{page_table.size()} << CACHING_PAGEBITS) - device_addr" in method
assert method.index("page >= page_table.size()") < method.index("page_table[page]")
legacy = backport[backport.index(needle):]
legacy = legacy[:legacy.index("\ntemplate <class P>", len(needle))]
assert "page >= page_table.size()" not in legacy  # selected native-only change
base_active = (ROOT / "vendor/encore-active/eden/src/video_core/buffer_cache/buffer_base.h").read_text()
bounds_begin = base_active.index("bool IsInBounds(VAddr addr, u64 size) const noexcept {")
bounds_method = base_active[bounds_begin:base_active.index("\n    }", bounds_begin) + len("\n    }")]
obtain_begin = active.index("template <class P>\nstd::pair<typename P::Buffer*, u64> BufferCache<P>::ObtainCPUBuffer(")
obtain_method = active[obtain_begin:active.index("\ntemplate <class P>", obtain_begin + 20)]
def extract_method(marker):
    i = active.index(marker)
    return active[i:active.index("\ntemplate <class P>", i + len(marker))]
obtain_gpu_method = extract_method("template <class P>\nstd::pair<typename P::Buffer*, u64> BufferCache<P>::ObtainBuffer(")
inline_method = extract_method("template <class P>\nbool BufferCache<P>::InlineMemory(")
inline_impl = extract_method("template <class P>\nbool BufferCache<P>::InlineMemoryImplementation(")
cached_write = extract_method("template <class P>\nvoid BufferCache<P>::CachedWriteMemory(")
mark_method = extract_method("template <class P>\nbool BufferCache<P>::MarkObtainedBufferWritten(")
fixture = r'''
#include <cassert>
#include <cstdint>
#include <cstddef>
#include <vector>
#include <utility>
#include <array>
#include <span>
#include <cstring>
#include <algorithm>
#include <optional>
using u8 = std::uint8_t;
using u32 = std::uint32_t;
using u64 = std::uint64_t;
using DAddr = u64;
using VAddr = u64;
using GPUVAddr = u64;
using BufferId = unsigned;
constexpr BufferId NULL_BUFFER_ID = 0;
constexpr DAddr DEVICE_PAGESIZE = 4096;
namespace Common {
DAddr AlignDown(DAddr x, DAddr p) { return x & ~(p - 1); }
DAddr AlignUp(DAddr x, DAddr p) { return AlignDown(x + p - 1, p); }
}
struct BufferCopy { u64 src_offset, dst_offset, size; };
namespace Settings { bool IsGPUFenceBehaviorAccurate() { return false; } }
struct Buffer {
    DAddr cpu_addr{};
    u64 bytes{};
    u64 SizeBytes() const { return bytes; }
    DAddr CpuAddr() const { return cpu_addr; }
    u32 Offset(DAddr addr) const { return static_cast<u32>(addr - cpu_addr); }
''' + bounds_method + r'''
    bool IsSparseCompatible() const { return true; }
    bool handle{true};
    bool Handle() const { return handle; }
    unsigned immediate_uploads{};
    u64 last_offset{};
    void ImmediateUpload(u64 offset, std::span<const u8> data) {
        assert(offset <= bytes && data.size() <= bytes - offset);
        ++immediate_uploads;
        last_offset = offset;
    }
};
enum class ObtainBufferSynchronize { None, FullSynchronize };
enum class ObtainBufferOperation { DoNothing, MarkAsWritten, DiscardWrite, MarkQuery };
struct Params { using Buffer = ::Buffer; static constexpr bool UseMaps = false; };
struct MappedParams : Params { static constexpr bool UseMaps = true; };
struct Runtime {
    std::array<u8, 128> bytes{};
    unsigned copies{};
    u64 offset{};
    struct Staging { u64 offset; int buffer; std::span<u8> mapped_span; };
    Staging UploadStagingBuffer(size_t n) {
        assert(n <= bytes.size());
        return {0, 1, std::span<u8>(bytes).first(n)};
    }
    bool CanReorderUpload(Buffer&, std::span<BufferCopy>) { return false; }
    void CopyBuffer(Buffer& buffer, int, std::span<BufferCopy> regions, bool, bool) {
        assert(regions.size() == 1 && regions[0].dst_offset <= buffer.bytes &&
               regions[0].size <= buffer.bytes - regions[0].dst_offset);
        ++copies;
        offset = regions[0].dst_offset;
    }
};
struct Scratch : std::vector<u8> {
    void resize_destructive(size_t n) { resize(n); }
};
template<class P> class BufferCache {
public:
    using Buffer = typename P::Buffer;
    static constexpr u32 CACHING_PAGEBITS = 16;
    static constexpr bool USE_MEMORY_MAPS_FOR_UPLOADS = P::UseMaps;
    Runtime runtime;
    struct Mapping {
        bool present{true}, granular{true}, continuous{true};
        unsigned translations{};
        bool IsGranularRange(GPUVAddr, u32 n) { return present && n && granular; }
        bool IsContinuousRange(GPUVAddr, u32 n) { return present && n && continuous; }
        std::optional<DAddr> GpuToCpuAddress(GPUVAddr a) {
            ++translations;
            return present ? std::optional<DAddr>{a} : std::nullopt;
        }
    } mapping;
    Mapping* gpu_memory = &mapping;
    bool MarkObtainedBufferWritten(GPUVAddr, u32, const Buffer&, u64);
    Scratch tmp_buffer;
    struct DeviceMemory {
        unsigned reads{};
        void ReadBlockUnsafe(DAddr, u8* data, size_t n) {
            ++reads;
            std::fill_n(data, n, u8{0x5a});
        }
    } device_memory;
    struct Tracker {
        unsigned marks{};
        void MarkRegionAsCpuModified(DAddr, u64) { ++marks; }
    } memory_tracker;
    unsigned fallbacks{};
    bool registered{true}, gpu_dirty{true};
    bool IsRegionRegistered(DAddr, size_t) { return registered; }
    bool IsRegionGpuModified(DAddr, size_t) { return gpu_dirty; }
    void WriteMemory(DAddr, u64) { ++fallbacks; }
    bool InlineMemory(DAddr, size_t, std::span<const u8>);
    bool InlineMemoryImplementation(DAddr, u32, std::span<const u8>);
    void CachedWriteMemory(DAddr, u64);
    std::vector<BufferId> page_table = std::vector<BufferId>(1 << (34 - CACHING_PAGEBITS));
    std::vector<Buffer> slot_buffers = {{}, {0x10000, 4096}, {0x20000, 0}};
    unsigned creations{};
    bool span_admission_failed{};
    unsigned synchronizations{};
    unsigned uploads{};
    unsigned writes{};
    unsigned discards{};
    struct Ranges {
        unsigned subtractions{};
        void Subtract(DAddr, u32) { ++subtractions; }
    } gpu_modified_ranges;
    void SynchronizeBuffer(Buffer&, DAddr, u32) { ++uploads; }
    void MarkWrittenBuffer(BufferId, DAddr, u32) { ++writes; }
    void ClearDownload(DAddr, u32) { ++discards; }
    std::pair<Buffer*, u64> ObtainBuffer(GPUVAddr, u32, ObtainBufferSynchronize, ObtainBufferOperation);
    std::pair<Buffer*, u64> ObtainCPUBuffer(DAddr, u32, ObtainBufferSynchronize, ObtainBufferOperation);
    void SynchronizeBufferWrites(Buffer&) { ++synchronizations; }
    BufferId CreateBuffer(DAddr, u64, bool) { ++creations; return 2; }
    BufferId FindBuffer(DAddr device_addr, u32 size, bool sparse_compatible);
};
''' + method + obtain_gpu_method + obtain_method + inline_method + inline_impl + cached_write + mark_method + r'''
template<class P> void TestInline() {
    BufferCache<P> b;
    b.page_table[1] = 1;
    const std::array<u8, 32> payload{};
    assert(!b.InlineMemory(0x10020, 0, payload));
    assert(!b.InlineMemory(0x10020, u64{1} << 32, payload));
    assert(!b.InlineMemory(0x10020, 33, payload));
    assert(!b.InlineMemory(0, 32, payload));
    assert(!b.InlineMemory(0x20100, 32, payload));
    assert(b.uploads == 0 && b.discards == 0 &&
           b.gpu_modified_ranges.subtractions == 0 && b.runtime.copies == 0 &&
           b.slot_buffers[1].immediate_uploads == 0);
    assert(b.InlineMemory(0x10020, 32, payload));
    assert(b.uploads == 1 && b.discards == 1 && b.gpu_modified_ranges.subtractions == 1);
    if constexpr (P::UseMaps) {
        assert(b.runtime.copies == 1 && b.runtime.offset == 32);
        assert(b.slot_buffers[1].immediate_uploads == 0);
    } else {
        assert(b.slot_buffers[1].immediate_uploads == 1 && b.slot_buffers[1].last_offset == 32);
        assert(b.runtime.copies == 0);
    }
    b.CachedWriteMemory(0x10020, u64{1} << 32);
    assert(b.fallbacks == 1 && b.device_memory.reads == 0 && b.tmp_buffer.empty());
    b.CachedWriteMemory(0x10020, 32);
    assert(b.uploads == 2 && b.discards == 2 && b.device_memory.reads == 1);
    b.CachedWriteMemory(0, 32);
    assert(b.fallbacks == 2 && b.uploads == 2 && b.discards == 2);
    b.gpu_dirty = false;
    b.CachedWriteMemory(0x10020, 32);
    assert(b.memory_tracker.marks == 1 && b.device_memory.reads == 2);
}
int main() {
    TestInline<Params>();
    TestInline<MappedParams>();
    BufferCache<Params> b;
    constexpr DAddr limit = DAddr{1} << 34;
    b.page_table[1] = 1;
    assert(b.FindBuffer(0, 16, false) == 0);
    assert(b.FindBuffer(0x10020, 0, false) == 0);
    assert(!b.span_admission_failed && b.creations == 0);
    assert(b.FindBuffer(0x10020, 32, false) == 1);
    assert(b.creations == 0 && b.synchronizations == 0);
    assert(b.FindBuffer(0x20100, 16, false) == 2);
    assert(b.creations == 1);
    assert(b.FindBuffer(limit - 64, 64, false) == 2);
    assert(b.creations == 2);
    assert(b.FindBuffer(limit - 64, 65, false) == 0);
    assert(b.span_admission_failed);
    b.span_admission_failed = false;
    assert(b.FindBuffer(limit - 1, 2, false) == 0);
    assert(b.span_admission_failed);
    b.span_admission_failed = false;
    assert(b.FindBuffer(limit, 1, false) == 0);
    assert(b.span_admission_failed);
    assert(b.FindBuffer(limit + 65536, 1, false) == 0);
    assert(b.FindBuffer(~DAddr{0}, 1, false) == 0);
    assert(b.FindBuffer(limit - 1, ~u32{0}, false) == 0);
    assert(b.creations == 2 && b.synchronizations == 0);
    assert(b.span_admission_failed);
    b.span_admission_failed = false;
    const Buffer bounds{0x10000, 4096};
    assert(bounds.IsInBounds(0x10000, 4096));
    assert(bounds.IsInBounds(0x11000, 0));
    assert(!bounds.IsInBounds(0x11000, 1));
    assert(!bounds.IsInBounds(0xffff, 1));
    assert(!bounds.IsInBounds(0x10020, ~u64{0}));
    assert(!bounds.IsInBounds(~u64{0}, 1));
    const Buffer wide{0x10000, u64{1} << 32};
    assert(wide.IsInBounds(0x10000, u64{1} << 32));
    assert(!wide.IsInBounds(0x10001, u64{1} << 32));
    for (auto op : {ObtainBufferOperation::MarkAsWritten, ObtainBufferOperation::DiscardWrite}) {
        auto [owner, offset] = b.ObtainCPUBuffer(limit - 1, 2, ObtainBufferSynchronize::FullSynchronize, op);
        assert(owner == &b.slot_buffers[0] && offset == 0);
    }
    assert(b.uploads == 0 && b.writes == 0 && b.discards == 0 && b.gpu_modified_ranges.subtractions == 0);
    for (auto op : {ObtainBufferOperation::MarkAsWritten, ObtainBufferOperation::DiscardWrite}) {
        auto invalid = b.ObtainCPUBuffer(0x20100, 32, ObtainBufferSynchronize::FullSynchronize, op);
        assert(invalid.first == &b.slot_buffers[0] && invalid.second == 0);
        auto empty = b.ObtainCPUBuffer(0x10020, 0, ObtainBufferSynchronize::FullSynchronize, op);
        assert(empty.first == &b.slot_buffers[0] && empty.second == 0);
    }
    // Metadata-only wide owner: acquisition must preserve its relative
    // offset, even though CreateBuffer still caps real owner sizes.
    b.slot_buffers[1].bytes = (u64{1} << 32) + 4096;
    const DAddr far = 0x10000 + (u64{1} << 32);
    b.page_table[far >> b.CACHING_PAGEBITS] = 1;
    auto wide_offset = b.ObtainCPUBuffer(far, 32, ObtainBufferSynchronize::FullSynchronize,
                                         ObtainBufferOperation::DoNothing);
    assert(wide_offset.first == &b.slot_buffers[1] && wide_offset.second == (u64{1} << 32));
    assert(b.uploads == 1 && b.writes == 0 && b.discards == 0 && b.gpu_modified_ranges.subtractions == 0);
    assert(b.MarkObtainedBufferWritten(far, 32, *wide_offset.first, wide_offset.second));
    assert(!b.MarkObtainedBufferWritten(far, 32, *wide_offset.first, 0));
    assert(b.writes == 1);
    b.uploads = 0;
    b.writes = 0;
    b.slot_buffers[1].bytes = 4096;
    auto [owner, offset] = b.ObtainCPUBuffer(0x10020, 32, ObtainBufferSynchronize::FullSynchronize,
                                            ObtainBufferOperation::MarkAsWritten);
    assert(owner == &b.slot_buffers[1] && offset == 32);
    assert(b.uploads == 1 && b.writes == 1);
    auto discard = b.ObtainCPUBuffer(0x10020, 32, ObtainBufferSynchronize::None,
                                     ObtainBufferOperation::DiscardWrite);
    assert(discard.first == owner && discard.second == offset);
    assert(b.discards == 1 && b.gpu_modified_ranges.subtractions == 1);
    assert(!b.MarkObtainedBufferWritten(0x10020, 0, *owner, 32));
    assert(!b.MarkObtainedBufferWritten(0x10020, 32, *owner, 31));
    assert(!b.MarkObtainedBufferWritten(0x10020, 32, b.slot_buffers[2], 32));
    assert(!b.MarkObtainedBufferWritten(limit, 32, *owner, 32));
    assert(!b.MarkObtainedBufferWritten(0x10ff0, 32, *owner, 0xff0));
    owner->handle = false;
    assert(!b.MarkObtainedBufferWritten(0x10020, 32, *owner, 32));
    owner->handle = true;
    b.mapping.present = false;
    assert(!b.MarkObtainedBufferWritten(0x10020, 32, *owner, 32));
    b.mapping.present = true;
    assert(b.writes == 1);
    assert(b.MarkObtainedBufferWritten(0x10020, 32, *owner, 32));
    assert(b.writes == 2 && b.uploads == 1 && b.discards == 1);
    // A translated first page is not proof of a physical span. Exercise
    // both actual single-owner acquisition and write publication methods.
    BufferCache<Params> g;
    g.page_table[1]=1;
    g.slot_buffers[1].bytes=8192;
    g.mapping.granular=false;
    g.mapping.continuous=false;
    for (auto op : {ObtainBufferOperation::DoNothing, ObtainBufferOperation::MarkAsWritten,
                    ObtainBufferOperation::DiscardWrite}) {
        auto rejected=g.ObtainBuffer(0x10ff0,32,ObtainBufferSynchronize::FullSynchronize,op);
        assert(rejected.first==&g.slot_buffers[0] && rejected.second==0);
    }
    assert(!g.MarkObtainedBufferWritten(0x10ff0,32,g.slot_buffers[1],0xff0));
    assert(g.mapping.translations==0 && g.creations==0 && g.uploads==0 && g.writes==0 &&
           g.discards==0 && g.gpu_modified_ranges.subtractions==0);
    g.mapping.continuous=true;
    auto valid=g.ObtainBuffer(0x10ff0,32,ObtainBufferSynchronize::FullSynchronize,
                              ObtainBufferOperation::DoNothing);
    assert(valid.first==&g.slot_buffers[1] && valid.second==0xff0 && g.uploads==1);
    assert(g.MarkObtainedBufferWritten(0x10ff0,32,*valid.first,valid.second));
    g.mapping.continuous=false;
    assert(!g.MarkObtainedBufferWritten(0x10ff0,32,*valid.first,valid.second));
    assert(g.writes==1);
    g.mapping.granular=true;
    auto granular=g.ObtainBuffer(0x10020,32,ObtainBufferSynchronize::None,
                                 ObtainBufferOperation::DoNothing);
    assert(granular.first==&g.slot_buffers[1] && granular.second==32);
    g.gpu_memory=nullptr;
    auto missing=g.ObtainBuffer(0x10020,32,ObtainBufferSynchronize::FullSynchronize,
                                ObtainBufferOperation::MarkAsWritten);
    assert(missing.first==&g.slot_buffers[0] && missing.second==0);
    assert(!g.MarkObtainedBufferWritten(0x10020,32,*granular.first,granular.second));
    assert(g.writes==1 && g.uploads==1);
}
'''
compiler = shutil.which("clang++") or shutil.which("c++") or shutil.which("g++")
assert compiler, "C++ compiler required"
env = dict(os.environ)
if Path("/Library/Developer/CommandLineTools/SDKs/MacOSX15.4.sdk").exists():
    env["SDKROOT"] = "/Library/Developer/CommandLineTools/SDKs/MacOSX15.4.sdk"
with tempfile.TemporaryDirectory(prefix="ns2-buffer-find-") as folder:
    source = Path(folder) / "test.cpp"
    source.write_text(fixture)
    for opt in ("-O0", "-O2"):
        exe = Path(folder) / ("test" + opt)
        subprocess.run([compiler, "-std=c++20", opt, "-Wall", "-Wextra", "-Werror",
                        "-fsanitize=undefined", "-fno-sanitize-recover=all",
                        str(source), "-o", str(exe)], check=True, timeout=45, env=env)
        subprocess.run([str(exe)], check=True, timeout=25, env=env)
        print("NS2_NATIVE_BUFFER_FIND_BOUNDS_PASS", opt)
