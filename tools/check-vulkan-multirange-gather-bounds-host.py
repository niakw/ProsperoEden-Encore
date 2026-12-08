#!/usr/bin/env python3
"""Actual maintained GPU multi-range Get preflight, ASan/UBSan.

Validate that the sparse-fallback gathered path rejects invalid offsets and
sizes *before* buffer allocation/copy. Not a native GPU performance test.
"""
from pathlib import Path
import shutil
import subprocess
import tempfile
ROOT=Path(__file__).resolve().parents[1]
SOURCE=(ROOT/"vendor/encore-active/eden/src/video_core/renderer_vulkan/vk_multi_range_buffer_cost.cpp").read_text()
PORTABLE=(ROOT/"vendor/encore-active/eden/src/video_core/renderer_vulkan/vk_multi_range_buffer.cpp").read_text()
PIN=(ROOT/"vendor/sources/eden/src/video_core/renderer_vulkan/vk_multi_range_buffer.cpp").read_text()
GEN=(ROOT/"tools/prepare-vulkan-port.py").read_text()
CI=(ROOT/".github/workflows/encore-core-preflight.yml").read_text()
assert "python3 -B tools/check-vulkan-multirange-gather-bounds-host.py" in CI
assert "source.handle == VK_NULL_HANDLE" in SOURCE and "covered += source.size;" in GEN
method="MultiRangeRef MultiRangeBufferCache::Get("
start="    if (sources.empty() || total == 0) {"
end="    if (!retired.empty()) {"
assert SOURCE.count(method)==PIN.count(method)==1
after=SOURCE[SOURCE.index(method):]
baseline=PIN[PIN.index(method):]
assert after.index(start)<after.index(end)
preflight=after[after.index(start):after.index(end)]
assert "source.size > total - covered" in preflight
assert "source.offset > std::numeric_limits<VkDeviceSize>::max() - source.size" in preflight
assert "source.handle == VK_NULL_HANDLE" not in baseline[baseline.index(start):baseline.index(end)]
native_ref="return MultiRangeRef{};"
assert preflight.count(native_ref)==3
portable=PORTABLE[PORTABLE.index(method):]
portable_preflight=portable[portable.index(start):portable.index(end)]
assert "source.handle == VK_NULL_HANDLE" in portable_preflight
assert portable_preflight.count(native_ref)==3
program_template=r"""
#include <array>
#include <cassert>
#include <cstddef>
#include <cstdint>
#include <cstdio>
#include <limits>
#include <span>
using VkBuffer=std::uint64_t;
using VkDeviceSize=std::uint64_t;
constexpr VkBuffer VK_NULL_HANDLE=0;
struct MultiRangeSource {
    VkBuffer handle;
    VkDeviceSize offset;
    VkDeviceSize size;
};
bool Validate(std::span<const MultiRangeSource> sources,VkDeviceSize total) {
INJECT
    return true;
}
int main(){
    constexpr auto MAX=std::numeric_limits<VkDeviceSize>::max();
    std::array<MultiRangeSource,2> valid={{{17,0,64},{23,128,64}}};
    assert(Validate(valid,128));
    assert(!Validate(valid,256)); // a trailing hole has no source bytes
    assert(!Validate(valid,127));
    assert(!Validate(valid,129));
    assert(!Validate(valid,0));
    assert(!Validate(std::span<const MultiRangeSource>{},128));
    auto bad=valid;
    bad[0].handle=0;assert(!Validate(bad,128));
    bad=valid;bad[0].size=0;assert(!Validate(bad,128));
    bad=valid;bad[0].size=MAX;assert(!Validate(bad,128));
    bad=valid;bad[0].offset=MAX-15;bad[0].size=64;
    assert(!Validate(bad,128));
    bad=valid;bad[0].offset=MAX-64;bad[0].size=64;
    assert(Validate(bad,128)); // exact upper edge does not overflow
    std::puts("ENCORE_MULTIRANGE_GATHER_INPUT_BOUNDS_PASS");
}
"""
compiler=shutil.which("clang++-18") or shutil.which("clang++") or shutil.which("g++")
assert compiler
with tempfile.TemporaryDirectory(prefix="encore-multirange-gather-") as folder:
    f=Path(folder);p=f/"test.cpp";exe=f/"test"
    for label, fragment in (("native",preflight),("portable",portable_preflight)):
        p.write_text(program_template.replace("INJECT",fragment.replace(native_ref,"return false;")))
        subprocess.run([compiler,"-std=c++20","-O1","-g","-Wall","-Wextra","-Werror",
                        "-fsanitize=address,undefined","-fno-sanitize-recover=all",
                        str(p),"-o",str(exe)],check=True,timeout=90)
        subprocess.run([str(exe)],check=True,timeout=30)
        print("MULTIRANGE_GATHER_BOUNDS_OWNER",label)
print("HOST_MULTIRANGE_GATHER_BOUNDS_PASS; PS5 frametimes unmeasured")


# Compile the actual BufferCache segment admission/publication methods, not a
# second implementation of their policy. The fixture models only their owners.
CACHE=(ROOT/"vendor/encore-active/eden/src/video_core/buffer_cache/buffer_cache.h").read_text()
begin="template <class P>\nvoid BufferCache<P>::ResolveMultiRangeStorage("
end="template <class P>\nvoid BufferCache<P>::BindHostGraphicsStorageBuffers("
assert CACHE.count(begin)==CACHE.count(end)==1
methods=CACHE[CACHE.index(begin):CACHE.index(end)]
assert "runtime.InvalidateMultiRange(key);" in methods
assert methods.index("runtime.InvalidateMultiRange(key);") < methods.index("if (!runtime.BindMultiRangeStorageBuffer(key, is_written))")
cpp=r"""
#include <cassert>
#include <cstdint>
#include <cstddef>
#include <span>
#include <vector>
#include <unordered_map>
using u64=std::uint64_t;
using u32=std::uint32_t;
using GPUVAddr=u64;
using DAddr=u64;
using BufferId=u32;
struct Binding {
 DAddr device_addr{}; GPUVAddr gpu_addr{}; u32 size{}; BufferId buffer_id{};
 u32 segment_first{},segment_count{};
};
struct VirtualSegment { DAddr device_addr; u32 size; };
using VirtualSegments=std::vector<VirtualSegment>;
struct MultiRangeSegment { BufferId buffer_id; DAddr device_addr; u32 size; };
struct Memory { u64 GetID() const { return 7; } };
struct Ranges {
 VirtualSegments segments;
 const VirtualSegments* Query(Memory&,GPUVAddr,u32) { return &segments; }
};
struct Buffer {
 DAddr base{}; u64 size{64}; unsigned usages{};
 bool fallback{}, live{true};
 u64 Handle() const { return live ? 17 : 0; }
 bool IsFallback() const { return fallback; }
 DAddr CpuAddr() const { return base; }
 u64 Offset64(DAddr addr) const { return addr-base; }
 u64 SizeBytes() const { return size; }
 void MarkUsage(u64 offset,u32 bytes) { assert(offset<=size && bytes<=size-offset); ++usages; }
};
struct Runtime {
 bool sparse{},accept{true}; unsigned invalidations{},binds{},sources{}; bool dirty{};
 bool PrefersSparseSources() const { return sparse; }
 void ResetMultiRange() { sources=0; }
 void PushMultiRangeSource(const Buffer&,u64,u32) { ++sources; }
 void InvalidateMultiRange(u64) { ++invalidations; dirty=true; }
 bool BindMultiRangeStorageBuffer(u64,bool written) {
   assert(dirty && sources==2); ++binds; dirty=false;
   return accept && (!written || sparse);
 }
};
template<class P> struct BufferCache {
 Runtime runtime;
 Memory memory;
 Memory* gpu_memory=&memory;
 Ranges virtual_ranges;
 std::unordered_map<BufferId,Buffer> slot_buffers{{1,{4096,64,0}},{2,{8192,64,0}}};
 bool span_admission_failed{};
 unsigned marks{},sync_marks{},lookups{};
 DAddr failed_address{};
 BufferId FindBuffer(DAddr addr,u32,bool) {
   ++lookups;
   if(addr==failed_address)return 0;
   return addr==4096?1:addr==8192?2:0;
 }
 void TouchBuffer(Buffer&,BufferId) {}
 bool SynchronizeBuffer(Buffer&,DAddr,u32) { return false; }
 void MarkWrittenBuffer(BufferId,DAddr,u32,bool sync) { ++marks; sync_marks+=sync; }
 void ResolveMultiRangeStorage(Binding&,bool,std::vector<MultiRangeSegment>&);
 bool BindMultiRangeStorage(const Binding&,bool,std::span<const MultiRangeSegment>,bool=false);
};
INJECT
int main() {
 using Cache=BufferCache<int>;
 const Binding initial{4096,16384,16,0,0,0};
 std::vector<MultiRangeSegment> pool;
 {
   Cache c; auto b=initial; c.virtual_ranges.segments={{4096,16}};
   c.ResolveMultiRangeStorage(b,true,pool);
   assert(!c.span_admission_failed && b.segment_count==0 && c.lookups==0);
   c.virtual_ranges.segments={{8192,16}};
   c.ResolveMultiRangeStorage(b,false,pool);
   assert(c.span_admission_failed);
 }
 {
   Cache c; auto b=initial;
   c.ResolveMultiRangeStorage(b,false,pool);
   assert(c.span_admission_failed && c.lookups==0);
 }
 {
   Cache c; auto b=initial; c.virtual_ranges.segments={{4096,8},{8192,8}};
   c.ResolveMultiRangeStorage(b,true,pool);
   assert(c.span_admission_failed && c.lookups==0 && pool.empty());
 }
 {
   Cache c; auto b=initial; c.virtual_ranges.segments={{4096,8},{8192,8}};
   c.failed_address=8192;
   c.ResolveMultiRangeStorage(b,false,pool);
   assert(c.span_admission_failed && b.segment_count==0 && pool.empty());
 }
 {
   Cache c; auto b=initial; c.virtual_ranges.segments={{4096,8},{8192,8}};
   c.ResolveMultiRangeStorage(b,false,pool);
   assert(!c.span_admission_failed && b.segment_count==2 && c.lookups==2);
   assert(c.BindMultiRangeStorage(b,false,pool));
   assert(c.BindMultiRangeStorage(b,false,pool));
   assert(c.runtime.invalidations==2 && c.runtime.binds==2 && c.marks==0);
   c.runtime.sparse=true; c.runtime.accept=false;
   assert(!c.BindMultiRangeStorage(b,true,pool,true) && c.marks==0);
   c.runtime.accept=true;
   assert(c.BindMultiRangeStorage(b,true,pool,true));
   assert(c.marks==2 && c.sync_marks==2);
   // A synthetic buffer may have a nonzero Vulkan handle, but no real
   // guest backing. Reject the entire pair BEFORE Touch/MarkUsage/Bind.
   c.slot_buffers[1].fallback=true;
   const auto before=c.runtime.binds;
   assert(!c.BindMultiRangeStorage(b,false,pool));
   assert(c.runtime.binds==before && c.marks==2);
   c.slot_buffers[1].fallback=false;
   c.slot_buffers[2].live=false;
   assert(!c.BindMultiRangeStorage(b,true,pool,true));
   assert(c.runtime.binds==before && c.marks==2);
   c.slot_buffers[2].live=true;
   pool[1].buffer_id=0;
   assert(!c.BindMultiRangeStorage(b,true,pool,true) && c.marks==2);
   pool[1].buffer_id=2; pool[1].size=65;
   assert(!c.BindMultiRangeStorage(b,false,pool) && c.marks==2);
   pool.clear();
 }
}
""".replace("INJECT",methods)
with tempfile.TemporaryDirectory(prefix="encore-multirange-admission-") as folder:
    root=Path(folder); source=root/"admission.cpp"; source.write_text(cpp)
    for opt in ("-O0","-O2"):
        exe=root/("admission"+opt)
        subprocess.run([compiler,"-std=c++20",opt,"-g","-Wall","-Wextra","-Werror",
                        "-fsanitize=address,undefined","-fno-sanitize-recover=all",
                        str(source),"-o",str(exe)],check=True,timeout=90)
        subprocess.run([str(exe)],check=True,timeout=30)
print("HOST_MULTIRANGE_ADMISSION_AND_PUBLICATION_PASS; native device unmeasured")
