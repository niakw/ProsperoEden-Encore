#!/usr/bin/env python3
"""Exact BufferCache region-ownership regression for partially covered first pages.

False negatives here can skip guest CPU writes and leave a later registered GPU
buffer stale, even though the monotonic BufferPages witness correctly says
the queried region MAY overlap some buffer.
"""
from pathlib import Path
import shutil
import subprocess
import tempfile

root = Path(__file__).resolve().parents[1]
active = (root / "vendor/encore-active/eden/src/video_core/buffer_cache/buffer_cache.h").read_text()
backport = (root / "vendor/sources/eden/src/video_core/buffer_cache/buffer_cache.h").read_text()
needle = "template <class P>\nbool BufferCache<P>::IsRegionRegistered(DAddr addr, size_t size) {"

def method(source):
    assert source.count(needle) == 1
    begin = source.index(needle)
    return source[begin:source.index("\ntemplate <class P>", begin + len(needle))]

body = method(active)
original = method(backport)
assert original.count("page = Common::DivCeil(end_addr, CACHING_PAGESIZE);") == 1
assert original.count("    const DAddr end_addr = addr + size;") == 1
expected = original.replace("bool BufferCache<P>::IsRegionRegistered(DAddr addr, size_t size) {\n    const DAddr end_addr = addr + size;", "bool BufferCache<P>::IsRegionRegistered(DAddr addr, size_t size) {\n    // An empty CPU write does not overlap any registered cache buffer.\n    if (size == 0) {\n        return false;\n    }\n    // The page_table has exactly 16 GiB of guest-physical address space.\n    // Reject unrepresentable/overflowing spans before addr + size or page_table[].\n    constexpr DAddr kTableAddressLimit = DAddr{1} << 34;\n    if (addr >= kTableAddressLimit || size > kTableAddressLimit - addr) {\n        return false;\n    }\n    const DAddr end_addr = addr + size;").replace(
    "        if (buf_start_addr < end_addr && addr < buf_end_addr) {\n            return true;\n        }\n        page = Common::DivCeil(end_addr, CACHING_PAGESIZE);", "        if (buf_start_addr < end_addr && addr < buf_end_addr) {\n            return true;\n        }\n        // The first page can contain a buffer ending before addr. A later\n        // page may belong to another registered buffer intersecting the span.\n        // Do not skip all remaining pages after one non-overlapping owner.\n        ++page;")
assert body == expected, "native ownership scan differs from reviewed backport transformation"
assert "if (size == 0)" in body
assert body.count("++page;") == 2
assert "page = Common::DivCeil(end_addr, CACHING_PAGESIZE);" not in body
fixture = r"""
#include <cassert>
#include <cstddef>
#include <cstdint>
#include <vector>
using DAddr = std::uint64_t;
using u64 = std::uint64_t;
static constexpr u64 CACHING_PAGEBITS=12;
static constexpr u64 CACHING_PAGESIZE=1ull << CACHING_PAGEBITS;
namespace Common {
template<class T> T DivCeil(T a, T b) { return a / b + (a % b != 0); }
}
struct BufferId {
    std::size_t value{};
    operator std::size_t() const { return value; }
};
struct Buffer {
    DAddr address{};
    std::size_t size{};
    DAddr CpuAddr() const { return address; }
    std::size_t SizeBytes() const { return size; }
};
template<class P>
struct BufferCache {
    std::vector<BufferId> page_table;
    std::vector<Buffer> slot_buffers;
    bool IsRegionRegistered(DAddr addr, size_t size);
};
""" + body + r"""
int main() {
    BufferCache<void> b;
    b.page_table.resize(8);
    b.slot_buffers = {{}, {0x1000,0x400}, {0x2000,0x800}, {0x3100,0x700}};
    b.page_table[1] = {1};
    b.page_table[2] = {2};
    b.page_table[3] = {3};

    // Prior implementation jumped straight to the end when the first
    // registered page ended before the queried span's starting address.
    // The SECOND page is nevertheless a real overlap and must be visited.
    assert(b.IsRegionRegistered(0x1800,0x1000));
    // A gap must remain a gap; seeing a page owner isn't itself an overlap.
    assert(!b.IsRegionRegistered(0x1800,0x100));
    // Direct single-page overlap still succeeds.
    assert(b.IsRegionRegistered(0x1100,0x100));
    // Skipping an unowned intermediate page must not lose page three.
    b.page_table[2] = {};
    assert(b.IsRegionRegistered(0x1800,0x2000));
    // All actual owners absent from the queried range means false.
    assert(!b.IsRegionRegistered(0x1800,0x1600));
    // An empty write is not an overlapping write, even inside a buffer.
    assert(!b.IsRegionRegistered(0x1100,0));
    // Independent direct registration on the later page.
    assert(b.IsRegionRegistered(0x3200,0x80));
    // The actual native page_table is bounded to 16 GiB. Invalid spans
    // must return BEFORE attempting a page_table[] lookup; this small fixture
    // deliberately keeps only eight pages, and UBSan checks the range logic.
    constexpr DAddr limit = DAddr{1} << 34;
    assert(!b.IsRegionRegistered(limit, 1));
    assert(!b.IsRegionRegistered(limit + 0x1000, 1));
    assert(!b.IsRegionRegistered(limit - 0x80, 0x100));
    assert(!b.IsRegionRegistered(~DAddr{0} - 2, 8));
    assert(!b.IsRegionRegistered(~DAddr{0}, 1));
    // A zero-sized query at the maximum address remains a no-op.
    assert(!b.IsRegionRegistered(~DAddr{0}, 0));
}
"""
compiler = shutil.which("c++") or shutil.which("clang++") or shutil.which("g++")
assert compiler, "Host C++ compiler required"
with tempfile.TemporaryDirectory(prefix="encore-region-multipage-") as folder:
    source = Path(folder) / "region.cpp"
    source.write_text(fixture)
    for opt in ("-O0", "-O2"):
        exe = Path(folder) / ("region" + opt)
        subprocess.run([compiler, "-std=c++20", opt, "-Wall", "-Wextra", "-Werror",
                        "-fsanitize=undefined", str(source), "-o", str(exe)],
                       check=True, timeout=45)
        subprocess.run([str(exe)], check=True, timeout=20)
        print("BUFFER_REGION_MULTIPAGE_HOST_PASS", opt)


# Compile the ACTUAL maintained ResolveOverlaps method as well as the
# ownership scanner. A high stream score at the first 64 KiB cache page
# previously wrapped the unsigned begin-min_page subtraction.
overlap_marker = "typename BufferCache<P>::OverlapResult BufferCache<P>::ResolveOverlaps("
assert active.count(overlap_marker) == 1
start = active.rfind("template <class P>", 0, active.index(overlap_marker))
finish = active.index("\ntemplate <class P>\nvoid BufferCache<P>::JoinOverlap(", start)
overlap = active[start:finish]
assert "begin <= min_page || add_value > begin - min_page" in overlap
assert "begin = (std::min)(begin, min_page);" in overlap
# The cut path must preserve normal deletion/reupload and never introduce
# a synchronous dirty readback into CreateBuffer.
create_start = active.index("BufferId BufferCache<P>::CreateBuffer(")
create_end = active.index("\ntemplate <class P>\nvoid BufferCache<P>::Register(", create_start)
create = active[create_start:create_end]
assert create.index("DeleteBuffer(cut_id);") < create.index("slot_buffers.insert")
assert "DownloadBufferMemory(" not in create
lru = (root / "vendor/encore-active/eden/src/common/lru_cache.h").read_text()
assert "TickType LastTouchTick(size_t id) const noexcept" in lru
assert "return item_pool[id].tick;" in lru

overlap_fixture = r"""
#include <algorithm>
#include <cassert>
#include <cstddef>
#include <cstdint>
#include <utility>
#include <vector>
#include <cstdio>
using DAddr=std::uint64_t; using u64=std::uint64_t; using u32=std::uint32_t; using s32=std::int32_t;
namespace Common { template<class T> T DivCeil(T a,T b) { return a/b + (a%b!=0); } }
namespace Core { constexpr DAddr DEVICE_PAGESIZE=4096; }
namespace Tegra { struct MaxwellDeviceMemoryManager { static constexpr unsigned AS_BITS=34; }; }
namespace boost::container { template<class T,std::size_t N> using small_vector=std::vector<T>; }
struct BufferId { std::size_t id{}; operator std::size_t() const {return id;} };
struct Buffer { DAddr address{}; u32 size{}; int score{}; bool picked{};
    DAddr CpuAddr() const{return address;} u32 SizeBytes() const{return size;}
    int StreamScore() const{return score;} bool IsPicked() const{return picked;}
    void Pick(){picked=true;} std::size_t getLRUID() const{return 0;}
};
struct RangeSet { bool dirty{}; bool Intersects(DAddr,size_t) const{return dirty;} };
struct Tracker { bool dirty{}; bool IsRegionGpuModified(DAddr,size_t) const{return dirty;} };
struct Async { bool dirty{}; template<class F> void ForEachInRange(DAddr addr,size_t size,F f) const { if(dirty) f(addr,addr+size,1); } };
struct LRU { u64 tick{}; u64 LastTouchTick(size_t) const noexcept{return tick;} };
template<class P> class BufferCache {
public:
    static constexpr bool IS_OPENGL=P::gl;
    static constexpr unsigned CACHING_PAGEBITS=16;
    static constexpr DAddr CACHING_PAGESIZE=DAddr{1}<<CACHING_PAGEBITS;
    struct OverlapResult { std::vector<BufferId> ids,cut; DAddr begin{},end{}; bool has_stream_leap{}; };
    std::vector<BufferId> page_table=std::vector<BufferId>(8192);
    std::vector<Buffer> slot_buffers=std::vector<Buffer>(1);
    u64 frame_tick=2; LRU lru_cache{1}; bool gpu_dirty{}; Tracker memory_tracker;
    RangeSet uncommitted_gpu_modified_ranges; std::vector<RangeSet> committed_gpu_modified_ranges;
    Async async_downloads;
    bool IsRegionGpuModified(DAddr,size_t) const{return gpu_dirty;}
    OverlapResult ResolveOverlaps(DAddr,u32);
};
struct Vulkan { static constexpr bool gl=false; }; struct OpenGL { static constexpr bool gl=true; };
""" + overlap + r"""
int main() {
    constexpr DAddr page=0x10000;
    constexpr u32 large=128*1024*1024;
    constexpr DAddr start=page*256;
    auto check=[&](DAddr addr,DAddr wanted_begin) {
        BufferCache<Vulkan> cache;
        cache.slot_buffers.push_back(Buffer{addr,2*u32(page),17,false});
        cache.page_table[addr>>16]=BufferId{1};
        cache.page_table[(addr>>16)+1]=BufferId{1};
        const auto result=cache.ResolveOverlaps(addr,u32(page));
        assert(result.has_stream_leap && result.begin==wanted_begin);
        assert(result.end==addr+2*page && result.ids.size()==1 && result.cut.empty());
    };
    check(page,page); check(2*page,page+Core::DEVICE_PAGESIZE); check(0x2000000,0x2000000-page*128);
    for(int condition=0;condition<9;++condition){
        BufferCache<Vulkan> c;
        u32 old_size=condition==7?large-u32(page):large;
        c.slot_buffers.push_back({start,old_size,0,false});
        for(u64 i=start/page;i<(start+old_size)/page;++i)c.page_table[i]={1};
        c.lru_cache.tick=condition==1?c.frame_tick:1;
        c.gpu_dirty=condition==2; c.memory_tracker.dirty=condition==3;
        c.uncommitted_gpu_modified_ranges.dirty=condition==4;
        c.committed_gpu_modified_ranges={{false},{condition==5}};
        c.async_downloads.dirty=condition==6;
        DAddr request=start+old_size-(condition==8?2:1)*page;
        auto r=c.ResolveOverlaps(request,4*1024*1024);
#ifdef PS5_NATIVE
        bool cut=condition==0;
#else
        bool cut=false;
#endif
        assert(r.cut.size()==size_t(cut)); assert(r.ids.size()==size_t(!cut));
        assert(r.begin==(cut?request:start)); assert(r.end==request+4*1024*1024);
    }
    BufferCache<OpenGL> gl;
    gl.slot_buffers.push_back({start,large,0,false});
    for(u64 i=start/page;i<(start+large)/page;++i)gl.page_table[i]={1};
    auto r=gl.ResolveOverlaps(start+large-page,4*1024*1024);
    assert(r.cut.empty() && r.ids.size()==1);
    // Two old large clean owners share one page each with a bridging range.
    BufferCache<Vulkan> c;
    c.slot_buffers.push_back({start,large,0,false});
    c.slot_buffers.push_back({start+large+page,large,0,false});
    for(u64 i=start/page;i<(start+large)/page;++i)c.page_table[i]={1};
    for(u64 i=(start+large+page)/page;i<(start+2*large+page)/page;++i)c.page_table[i]={2};
    auto both=c.ResolveOverlaps(start+large-page,3*page);
#ifdef PS5_NATIVE
    assert(both.cut.size()==2 && both.ids.empty());
    assert(both.end-both.begin==3*page);
#else
    assert(both.cut.empty() && both.ids.size()==2);
#endif
    std::puts("PASS: old clean cut, 8 exclusions, bridge, GL, stream boundaries");
}
"""
with tempfile.TemporaryDirectory(prefix="encore-buffer-stream-") as folder:
    source = Path(folder) / "stream.cpp"
    source.write_text(overlap_fixture)
    for opt in ("-O0","-O2"):
        for profile in ("native", "desktop"):
            exe = Path(folder) / ("stream"+opt+profile)
            flags = ["-DPS5_NATIVE"] if profile == "native" else []
            subprocess.run([compiler,"-std=c++20",opt,"-Wall","-Wextra","-Werror",
                            "-fsanitize=undefined",*flags,str(source),"-o",str(exe)],
                           check=True,timeout=60)
            subprocess.run([str(exe)],check=True,timeout=20)
            print("BUFFER_OVERLAP_STREAM_BOUNDARY_PASS",opt,profile)
            print("BUFFER_OVERLAP_CLEAN_CHAIN_PASS",opt,profile)
