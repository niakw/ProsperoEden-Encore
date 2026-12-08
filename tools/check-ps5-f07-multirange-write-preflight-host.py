#!/usr/bin/env python3
"""F07: compile source-selected writable multi-range rejection under O0/O2.

The GPU source must avoid expensive gathered fallback allocation when sparse
binding is unavailable. Read-only gathers, sparse writes and desktop keep
the previous result and FIFO commands. No real PS5 GPU/FPS proof.
"""
from pathlib import Path
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
source = (ROOT / "headless/vk_buffer_cache_shutdown_ps5.cpp").read_text()
generator = (ROOT / "tools/prepare-vulkan-port.py").read_text()
cost = (ROOT / "vendor/encore-active/eden/src/video_core/renderer_vulkan/vk_multi_range_buffer_cost.cpp").read_text()
portable = (ROOT / "vendor/encore-active/eden/src/video_core/renderer_vulkan/vk_multi_range_buffer.cpp").read_text()
header = (ROOT / "vendor/encore-active/eden/src/video_core/renderer_vulkan/vk_multi_range_buffer.h").read_text()
cmake = (ROOT / "headless/vulkan.cmake").read_text()
assert 'configure_file("${EDEN_PORT_DIR}/vk_buffer_cache_shutdown_ps5.cpp"' in cmake
fast = (ROOT / ".github/workflows/encore-core-fast-gate.yml").read_text()
pre = (ROOT / ".github/workflows/encore-core-preflight.yml").read_text()
call = "python3 -B tools/check-ps5-f07-multirange-write-preflight-host.py"
assert call in fast and call in pre
assert "F07 reject unsupported native writable multirange before fallback allocation" in generator
begin = "bool BufferCacheRuntime::BindMultiRangeStorageBuffer(u64 key, bool is_written) {"
end = "\nbool BufferCacheRuntime::CanBindIndexBuffer("
assert source.count(begin)==1
# BindMultiRangeStorageBuffer ends at the next actual C++ method.
# The formerly used BindIndexBuffer anchor swallowed CanBindIndexBuffer too,
# giving the isolated source-extracted fixture unrelated Vulkan symbols.
body = source[source.index(begin):source.index(end,source.index(begin))]
assert "if (is_written && !multi_range_buffers.use_sparse)" in body
assert "multi_range_sources, multi_range_total, is_written);" in body
# The current multi-range ABI includes the explicit force-gather route for
# indirect reads. The writable storage path must leave that flag disabled.
assert "VkDeviceSize total, bool require_sparse = false," in header
assert "bool force_gather = false);" in header
for owner in (cost, portable):
    begin_get = owner.index("MultiRangeRef MultiRangeBufferCache::Get(")
    end_get = owner.index("void MultiRangeBufferCache::MarkGathered(", begin_get)
    get = owner[begin_get:end_get]
    assert "VkDeviceSize total, bool require_sparse, bool force_gather)" in get
    assert "if ((require_sparse && force_gather) ||" in get
    assert "(require_sparse && !CanBindSparse(sources)))" in get
    assert get.count("if (require_sparse && !entry.sparse_handle)") == 2
    assert get.index("if ((require_sparse && force_gather) ||") < get.index("const u64 content")
    assert get.rindex("if (require_sparse && !entry.sparse_handle)") < get.index(
        "entry.gathered = memory_allocator.CreateBuffer(")
assert "P0 native multirange pass actual SSBO write intent to sparse owner" in generator
assert body.index("if (is_written && !multi_range_buffers.use_sparse)") < body.index("multi_range_buffers.Get(")
assert body.count("if (is_written && !ref.sparse)") == 1
assert "#ifdef PS5_NATIVE" in body and "std::array<VideoCommon::BufferCopy, 8> grouped_copies{};" in body
assert "if (source.handle != grouped_source || grouped_count == grouped_copies.size())" in body
assert "flush_group();" in body and "multi_range_buffers.MarkGathered(key);" in body
assert "last.src_offset + last.size == source.offset" in body
assert "last.dst_offset + last.size == dst_offset" in body
assert "F07 fuse adjacent Vulkan multirange guest bytes within source-local copy batch" in generator
assert "F07 coalesce adjacent native multirange gather slices into bounded FIFO batches" in generator
cpp = r"""
#include <array>
#include <cassert>
#include <cstddef>
#include <cstdint>
#include <span>
#include <vector>
using u64 = std::uint64_t;
using VkDeviceSize = std::uint64_t;
using VkBuffer = std::uint64_t;
constexpr VkBuffer VK_NULL_HANDLE=0;
namespace Eden::DevVulkan { inline bool disable_multi_range=false; }
struct Device {};
struct Scheduler {};
struct Allocator {};
struct MultiRangeSource { VkBuffer handle{2}; VkDeviceSize offset{}; VkDeviceSize size{8}; };
struct MultiRangeRef {
    VkBuffer handle{5};
    VkDeviceSize address{11},size{8};
    bool sparse{},needs_gather{true};
};
namespace VideoCommon {
struct BufferCopy { u64 src_offset{},dst_offset{}; std::size_t size{}; };
}
struct MultiRangeBufferCache {
    bool use_sparse{},compatible{true},sparse_failure{};
    unsigned gets{},marked{},gathered_allocations{};
    MultiRangeRef Get(Device&,Scheduler&,Allocator&,u64,
                      const std::vector<MultiRangeSource>&,VkDeviceSize total,
                      bool require_sparse) {
        ++gets;
        const bool bound_sparse=use_sparse && compatible && !sparse_failure;
        if (require_sparse && !bound_sparse)
            return MultiRangeRef{VK_NULL_HANDLE,0,0,false,false};
        if (!bound_sparse) ++gathered_allocations;
        return MultiRangeRef{5,11,total,bound_sparse,!bound_sparse};
    }
    void MarkGathered(u64) {++marked;}
};
struct Queue {
    unsigned adds{};
    void AddBuffer(VkBuffer, VkDeviceSize, VkDeviceSize, VkDeviceSize){++adds;}
};
struct BufferCacheRuntime {
    Device device{};
    Scheduler scheduler{};
    Allocator memory_allocator{};
    MultiRangeBufferCache multi_range_buffers{};
    std::vector<MultiRangeSource> multi_range_sources{{}};
    VkDeviceSize multi_range_total{8};
    Queue guest_descriptor_queue{};
    struct ActualCopy { VkBuffer source{}; u64 src{}, dst{}, size{}; };
    std::vector<ActualCopy> recorded;
    std::vector<std::size_t> group_sizes;
    unsigned before{},after{},copies{};
    void PreCopyBarrier(){++before;}
    void PostCopyBarrier(){++after;}
    template<class T>
    void CopyBuffer(VkBuffer target,VkBuffer src,const T& regions,bool barrier) {
        assert(target==5 && !barrier);
        assert(!regions.empty() && regions.size() <= 8);
        ++copies;
        group_sizes.push_back(regions.size());
        for (const auto& v:regions)recorded.push_back({src,v.src_offset,v.dst_offset,v.size});
    }
    bool BindMultiRangeStorageBuffer(u64,bool);
};
__SOURCE__
int main() {
    {
        BufferCacheRuntime c;
        assert(!c.BindMultiRangeStorageBuffer(1,true));
#ifdef PS5_NATIVE
        assert(c.multi_range_buffers.gets==0 && c.copies==0);
#else
        assert(c.multi_range_buffers.gets==1 && c.copies==0);
#endif
        assert(c.guest_descriptor_queue.adds==0);
    }
    {
        BufferCacheRuntime c;
        assert(c.BindMultiRangeStorageBuffer(1,false));
        assert(c.multi_range_buffers.gets==1 && c.copies==1);
        assert(c.before==1 && c.after==1);
        assert(c.recorded.size()==1 && c.recorded[0].source==2);
        assert(c.multi_range_buffers.marked==1 && c.guest_descriptor_queue.adds==1);
    }
    {
        // 3 repeated owner slices, 2 of a new owner, 9 of a third.
        // PS5: one + one + two bounded batches; desktop unchanged.
        BufferCacheRuntime c;
        c.multi_range_sources.clear();
        u64 total=0;
        std::vector<BufferCacheRuntime::ActualCopy> expected;
        for (unsigned i=0;i<14;++i) {
            const VkBuffer owner = i<3?2:(i<5?7:11);
            const u64 size = static_cast<u64>(i%5+1)*8;
            const u64 offset = static_cast<u64>(i*64);
            c.multi_range_sources.push_back({owner,offset,size});
            expected.push_back({owner,offset,total,size});
            total+=size;
        }
        c.multi_range_total=total;
        assert(c.BindMultiRangeStorageBuffer(5,false));
        assert(c.before==1 && c.after==1 && c.multi_range_buffers.marked==1);
        assert(c.recorded.size()==14 && c.guest_descriptor_queue.adds==1);
        for(std::size_t i=0;i<expected.size();++i) {
            const auto& actual=c.recorded[i];
            const auto& wanted=expected[i];
            assert(actual.source==wanted.source && actual.src==wanted.src &&
                   actual.dst==wanted.dst && actual.size==wanted.size);
        }
#ifdef PS5_NATIVE
        assert(c.copies==4 && (c.group_sizes==std::vector<std::size_t>{3,2,8,1}));
#else
        assert(c.copies==14 && c.group_sizes.size()==14);
#endif
    }
    {
        // The source+destination must BOTH be contiguous to combine
        // bytes; a gap retains a distinct Vulkan region in the same group.
        BufferCacheRuntime c;
        c.multi_range_sources = {{2,0,8},{2,8,16},{2,24,8},
                                 {7,0,8},{7,16,8},{7,24,8}};
        c.multi_range_total=56;
        assert(c.BindMultiRangeStorageBuffer(12,false));
        assert(c.before==1 && c.after==1);
#ifdef PS5_NATIVE
        assert(c.copies==2 && (c.group_sizes==std::vector<std::size_t>{1,2}));
        assert(c.recorded.size()==3);
        assert(c.recorded[0].source==2 && c.recorded[0].src==0 &&
               c.recorded[0].dst==0 && c.recorded[0].size==32);
        assert(c.recorded[1].source==7 && c.recorded[1].src==0 &&
               c.recorded[1].dst==32 && c.recorded[1].size==8);
        assert(c.recorded[2].source==7 && c.recorded[2].src==16 &&
               c.recorded[2].dst==40 && c.recorded[2].size==16);
#else
        assert(c.copies==6 && c.recorded.size()==6);
#endif
        assert(c.multi_range_buffers.marked==1 && c.guest_descriptor_queue.adds==1);
    }
    {
        BufferCacheRuntime c;
        c.multi_range_buffers.use_sparse=true;
        assert(c.BindMultiRangeStorageBuffer(1,true));
        assert(c.multi_range_buffers.gets==1 && c.copies==0);
        assert(c.before==0 && c.after==0 && c.guest_descriptor_queue.adds==1);
    }
    {
        // Sparse support may exist globally while THIS guest mapping has
        // incompatible offsets. Writable binds must not allocate a gather.
        BufferCacheRuntime c;
        c.multi_range_buffers.use_sparse=true;
        c.multi_range_buffers.compatible=false;
        assert(!c.BindMultiRangeStorageBuffer(3,true));
        assert(c.multi_range_buffers.gets==1);
        assert(c.multi_range_buffers.gathered_allocations==0);
        assert(c.guest_descriptor_queue.adds==0);
        // A read-only descriptor remains eligible for a real gathered copy.
        assert(c.BindMultiRangeStorageBuffer(3,false));
        assert(c.multi_range_buffers.gathered_allocations==1);
        assert(c.guest_descriptor_queue.adds==1);
    }
    {
        // A compatible sparse source can still fail vkQueueBindSparse.
        BufferCacheRuntime c;
        c.multi_range_buffers.use_sparse=true;
        c.multi_range_buffers.sparse_failure=true;
        assert(!c.BindMultiRangeStorageBuffer(4,true));
        assert(c.multi_range_buffers.gathered_allocations==0);
        assert(c.guest_descriptor_queue.adds==0);
    }
    {
        BufferCacheRuntime c;
        c.multi_range_sources.clear();
        assert(!c.BindMultiRangeStorageBuffer(1,true));
        assert(c.multi_range_buffers.gets==0);
    }
    {
        BufferCacheRuntime c;
        Eden::DevVulkan::disable_multi_range=true;
        assert(!c.BindMultiRangeStorageBuffer(1,true));
        assert(c.multi_range_buffers.gets==0);
        Eden::DevVulkan::disable_multi_range=false;
    }
}
""".replace("__SOURCE__",body)
compiler = shutil.which("clang++") or shutil.which("g++")
assert compiler, "C++20 compiler required"
with tempfile.TemporaryDirectory(prefix="f07-multirange-writes-") as d:
    src=Path(d)/"multi.cpp"
    src.write_text(cpp)
    for native in (False,True):
        for opt in ("-O0","-O2"):
            exe=Path(d)/(str(int(native))+opt)
            cmd=[compiler,"-std=c++20",opt,"-Wall","-Wextra","-Werror",
                 "-fsanitize=undefined","-fno-sanitize-recover=all",
                 *(["-DPS5_NATIVE=1"] if native else []),str(src),"-o",str(exe)]
            result=subprocess.run(cmd,capture_output=True,text=True,timeout=60)
            assert result.returncode==0,(native,opt,result.stderr[-5000:])
            result=subprocess.run([str(exe)],capture_output=True,text=True,timeout=20)
            assert result.returncode==0,(native,opt,result.stderr[-5000:])
            print("F07_MULTIRANGE_WRITE_PREFLIGHT_PASS native="+str(int(native)),opt)
print("F07_NO_PS5_GPU_OR_FPS_PROOF")


# Compile the EXACT maintained sparse-upgrade branch, preserving its original
# gather on failure and retiring it only after successful replacement creation.
upgrade_template = r"""
#include <cassert>
#include <cstddef>
#include <cstdint>
#include <span>
#include <utility>
using u64=std::uint64_t;
using VkDeviceSize=u64;
using VkBuffer=u64;
struct MultiRangeSource { VkBuffer handle{}; };
struct MultiRangeRef {
    bool accepted{};
    explicit operator bool() const { return accepted; }
};
struct SparseBuffer {
    VkBuffer handle{};
    explicit operator bool() const { return handle != 0; }
    VkBuffer operator*() const { return handle; }
};
struct Entry {
    SparseBuffer sparse_handle{};
    VkBuffer gathered{99};
    u64 address{55};
    bool dirty{true};
};
struct Logical {
    u64 GetBufferDeviceAddress(VkBuffer handle) { return handle + 100; }
};
struct Device {
    bool bda{true};
    Logical logical{};
    bool IsBufferDeviceAddressSupported() const { return bda; }
    Logical& GetLogical() { return logical; }
};
struct Scheduler {};
struct Owner {
    bool allow{};
    unsigned creates{}, retires{};
    SparseBuffer CreateSparse(Device&,Scheduler&,std::span<const MultiRangeSource>,
                              VkDeviceSize) {
        ++creates;
        return SparseBuffer{allow ? 17u : 0u};
    }
    void RetireEntry(Scheduler&,Entry& entry) {
        ++retires;
        entry.gathered=0;
        entry.sparse_handle={};
    }
    MultiRangeRef Upgrade(bool require_sparse,Entry& entry,Device& device,
                          Scheduler& scheduler,std::span<const MultiRangeSource> sources,
                          VkDeviceSize total) {
INJECT
        return {true};
    }
};
int main() {
    Owner cache{};
    Entry entry{};
    Device device{};
    Scheduler scheduler{};
    assert(cache.Upgrade(false,entry,device,scheduler,{},4096));
    assert(cache.creates==0 && cache.retires==0 && entry.gathered==99);
    assert(!cache.Upgrade(true,entry,device,scheduler,{},4096));
    assert(cache.creates==1 && cache.retires==0);
    assert(entry.gathered==99 && !entry.sparse_handle && entry.address==55);
    cache.allow=true;
    assert(cache.Upgrade(true,entry,device,scheduler,{},4096));
    assert(cache.creates==2 && cache.retires==1);
    assert(entry.gathered==0 && entry.sparse_handle && *entry.sparse_handle==17);
    assert(entry.address==117 && !entry.dirty);
    assert(cache.Upgrade(true,entry,device,scheduler,{},4096));
    assert(cache.creates==2 && cache.retires==1);
    Owner without_bda{};
    without_bda.allow=true;
    Entry another{};
    device.bda=false;
    assert(without_bda.Upgrade(true,another,device,scheduler,{},4096));
    assert(another.address==0 && without_bda.retires==1);
}
"""
with tempfile.TemporaryDirectory(prefix="encore-sparse-upgrade-") as directory:
    for label, owner in (("native", cost), ("portable", portable)):
        get_start=owner.index("MultiRangeRef MultiRangeBufferCache::Get(")
        get_end=owner.index("void MultiRangeBufferCache::MarkGathered(",get_start)
        get=owner[get_start:get_end]
        start=get.index("        // An earlier read-only bind may have cached a gather")
        end=get.index("        if (entry.content != content)",start)
        fragment=get[start:end]
        assert fragment.index("SparseBuffer replacement = CreateSparse(") < fragment.index(
            "RetireEntry(scheduler, entry);")
        assert fragment.index("if (!replacement)") < fragment.index(
            "RetireEntry(scheduler, entry);")
        assert "entry.dirty = false;" in fragment
        source_file=Path(directory)/(label+".cpp")
        source_file.write_text(upgrade_template.replace("INJECT",fragment))
        for opt in ("-O0","-O2"):
            binary=Path(directory)/(label+opt)
            subprocess.run([compiler,"-std=c++20",opt,"-Wall","-Wextra","-Werror",
                            "-fsanitize=undefined","-fno-sanitize-recover=all",
                            str(source_file),"-o",str(binary)],check=True,timeout=45)
            subprocess.run([str(binary)],check=True,timeout=20)
            print("F07_MULTIRANGE_SPARSE_UPGRADE_PASS",label,opt)
