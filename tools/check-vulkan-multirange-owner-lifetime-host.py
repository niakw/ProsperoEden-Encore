#!/usr/bin/env python3
"""Compile maintained Vulkan multi-range retirement and ownership under ASan/UBSan.

Qualifies only native C++ host semantics: both sparse and gathered source
owners trigger retired-tick protection, with no early release while pending.
Not a measurement of real GPU queue completion or console frametimes.
"""
from pathlib import Path
import shutil
import subprocess
import tempfile

ROOT=Path(__file__).resolve().parents[1]
SRC=(ROOT/"vendor/encore-active/eden/src/video_core/renderer_vulkan/vk_multi_range_buffer_cost.cpp").read_text()
PIN=(ROOT/"vendor/sources/eden/src/video_core/renderer_vulkan/vk_multi_range_buffer.cpp").read_text()
GEN=(ROOT/"tools/prepare-vulkan-port.py").read_text()
FLOW=(ROOT/".github/workflows/encore-core-preflight.yml").read_text()
assert "python3 -B tools/check-vulkan-multirange-owner-lifetime-host.py" in FLOW
anchor="    entry.owners.reserve(sources.size());"
sparse="    if (!force_gather && CanBindSparse(sources)) {"
pinned_sparse="    if (CanBindSparse(sources)) {"
assert SRC.count(anchor)==PIN.count(anchor)==1
assert SRC.index(anchor) < SRC.index(sparse,SRC.index("MultiRangeRef MultiRangeBufferCache::Get("))
assert SRC.count(sparse) == 1
# A command gather must not accidentally create sparse memory ownership.
assert "entry.indirect_usage = force_gather;" in SRC
assert PIN.index(anchor) > PIN.index(pinned_sparse,PIN.index("MultiRangeRef MultiRangeBufferCache::Get("))
assert "DropOwner cannot retire a gathered buffer" in SRC
assert "DropOwner cannot retire a gathered buffer" in GEN
first=SRC.index(anchor)
end=SRC.index(sparse,first)
owners=SRC[first:end]
for n in ("entry.owners.reserve(sources.size());","entry.owners.push_back(source.handle);"):
    assert n in owners

def extract(start,end):
    assert SRC.count(start)==1 and SRC.count(end)==1, (start,end)
    return SRC[SRC.index(start):SRC.index(end,SRC.index(start))]
retire=extract("void MultiRangeBufferCache::RetireEntry(","void MultiRangeBufferCache::DrainRetired(")
# In production this RAII timer is meaningful through its real destructor.
# The host double has no destructor side effect; suppress only its warning.
retire=retire.replace("auto timer = Eden::Performance::VulkanTimer(11);",
                      "[[maybe_unused]] auto timer = Eden::Performance::VulkanTimer(11);")
drain=extract("void MultiRangeBufferCache::DrainRetired(","MultiRangeRef MultiRangeBufferCache::Get(")
drop=extract("void MultiRangeBufferCache::DropOwner(","void MultiRangeBufferCache::Invalidate(")
invalidate=SRC[SRC.index("void MultiRangeBufferCache::Invalidate("):SRC.rindex("} // namespace Vulkan")]

cpp=r"""
#include <algorithm>
#include <cassert>
#include <cstdint>
#include <cstdio>
#include <memory>
#include <span>
#include <unordered_map>
#include <utility>
#include <vector>
#include <boost/container/static_vector.hpp>
#include <boost/container/small_vector.hpp>
using u64=std::uint64_t;using VkBuffer=u64;
constexpr VkBuffer VK_NULL_HANDLE=0;
namespace Eden {
namespace Performance {struct VulkanTimer { explicit VulkanTimer(int){} };}
namespace DevVulkan {inline bool trace_pipelines=false;}
void Report(const char*,const char*){}
}
namespace Vulkan {
struct MultiRangeSource {VkBuffer handle{};};
struct Handle {
    std::shared_ptr<int> value{};
    Handle()=default;
    explicit Handle(int x):value(std::make_shared<int>(x)){}
    explicit operator bool() const {return bool(value);}
};
struct Scheduler {
    u64 now=1,completed=0;
    unsigned waits=0,flushes=0;
    Scheduler& GetMasterSemaphore(){return *this;}
    u64 KnownGpuTick() const{return completed;}
    u64 CurrentTick() const{return now;}
    bool IsFree(u64 tick) const{return tick<=completed;}
    void Wait(u64 tick) {assert(tick<=now);if(tick>=now){++flushes;++now;}completed=std::max(completed,tick);++waits;}
};
class MultiRangeBufferCache {
public:
    static constexpr size_t MAX_RETIRED=256;
    struct Entry {
        Handle sparse_handle,gathered;
        std::vector<VkBuffer> owners;
        bool dirty=true;
    };
    struct Retired {Handle handle,gathered;u64 tick{};};
    std::unordered_map<u64,Entry> entries;
#ifdef PS5_NATIVE
    boost::container::small_vector<Retired,MAX_RETIRED> retired;
#else
    boost::container::static_vector<Retired,MAX_RETIRED> retired;
#endif
    void Track(Entry& entry,std::span<const MultiRangeSource> sources) {
INJECT_OWNERS
    }
    void RetireEntry(Scheduler&,Entry&);
    void DrainRetired(Scheduler&);
    void DropOwner(Scheduler&,VkBuffer);
    void Invalidate(u64);
};
INJECT_RETIRE
INJECT_DRAIN
INJECT_DROP
INJECT_INVALIDATE
}
int main() {
    using namespace Vulkan;
    MultiRangeBufferCache cache;
    Scheduler sched;
    const MultiRangeSource source1{17},source2{23};
    auto add=[&](u64 key,VkBuffer handle,bool sparse,int id){
        MultiRangeBufferCache::Entry entry{};
        if(sparse)entry.sparse_handle=Handle(id);
        else entry.gathered=Handle(id);
        const MultiRangeSource sources[]={MultiRangeSource{handle}};
        cache.Track(entry,sources);
        assert(entry.owners.size()==1 && entry.owners[0]==handle);
        auto weak=std::weak_ptr<int>(sparse?entry.sparse_handle.value:entry.gathered.value);
        cache.entries.emplace(key,std::move(entry));
        return weak;
    };
    auto gathered=add(1,source1.handle,false,111);
    auto sparse=add(2,source1.handle,true,222);
    auto independent=add(3,source2.handle,false,333);
    cache.entries[3].dirty=false;
    cache.Invalidate(3);
    assert(cache.entries[3].dirty);
    cache.DropOwner(sched,0); // null owner is a no-op
    assert(cache.entries.size()==3);
    cache.DropOwner(sched,source1.handle);
    assert(cache.entries.size()==1 && cache.retired.size()==2);
    assert(!gathered.expired() && !sparse.expired() && !independent.expired());
    cache.DrainRetired(sched);
    assert(cache.retired.size()==2); // no premature GPU-free
    sched.completed=sched.now;
    cache.DrainRetired(sched);
    assert(cache.retired.empty() && gathered.expired() && sparse.expired());
    assert(!independent.expired());
    cache.DropOwner(sched,source2.handle);
    assert(cache.entries.empty() && cache.retired.size()==1);
    sched.completed=sched.now;
    cache.DrainRetired(sched);
    assert(independent.expired());
    // Saturate the fixed retirement queue and prove oldest-tick backpressure
    // reclaims safely without exceeding static_vector capacity.
    sched.completed=0;
    for(u64 i=0;i<300;++i){
        sched.now=i+20;
        auto w=add(i+100,900+i,(i%2)==0,1000+int(i));
        cache.DropOwner(sched,900+i);
        assert(cache.entries.empty());
        assert(cache.retired.size()<=MultiRangeBufferCache::MAX_RETIRED);
        if(i>=256)assert(sched.waits>0);
        if(i>=256)assert(!w.expired());
    }
    sched.completed=sched.now;
    cache.DrainRetired(sched);
    assert(cache.retired.empty() && sched.waits>0);
#ifdef PS5_NATIVE
    // More than 256 aliases in ONE recording tick cannot force a flush.
    // The original fixed queue called Wait(now) and released earlier owners
    // before the current draw had necessarily recorded its descriptor usage.
    sched.now=1000;
    sched.completed=999;
    sched.waits=sched.flushes=0;
    std::vector<std::weak_ptr<int>> held;
    for(u64 i=0;i<300;++i){
        held.push_back(add(i+1000,2000+i,(i%2)==0,2000+int(i)));
        cache.DropOwner(sched,2000+i);
    }
    assert(sched.waits==0 && sched.flushes==0 && cache.retired.size()==300);
    cache.DrainRetired(sched);
    for(const auto& w:held)assert(!w.expired());
    ++sched.now;
    auto newer=add(2000,3000,true,3000);
    cache.DropOwner(sched,3000);
    assert(sched.waits==1 && sched.flushes==0 && cache.retired.size()==1);
    for(const auto& w:held)assert(w.expired());
    assert(!newer.expired());
    sched.completed=sched.now;
    cache.DrainRetired(sched);
    assert(cache.retired.empty() && newer.expired());
#endif
    std::puts("ENCORE_MULTIRANGE_OWNER_RETIREMENT_PASS");
}
""".replace("INJECT_OWNERS",owners).replace("INJECT_RETIRE",retire).replace(
    "INJECT_DRAIN",drain).replace("INJECT_DROP",drop).replace(
    "INJECT_INVALIDATE",invalidate)
compiler=shutil.which("clang++-18") or shutil.which("clang++") or shutil.which("g++")
assert compiler,"C++20 compiler required"
with tempfile.TemporaryDirectory(prefix="encore-vulkan-owner-lifetime-") as name:
    folder=Path(name);source=folder/"test.cpp";exe=folder/"test"
    source.write_text(cpp)
    for native_flags in ([],["-DPS5_NATIVE"]):
        subprocess.run([compiler,"-std=c++20","-O1","-g","-Wall","-Wextra","-Werror",
                        *native_flags,"-fsanitize=address,undefined","-fno-sanitize-recover=all",
                        str(source),"-o",str(exe)],check=True,timeout=90)
        subprocess.run([str(exe)],check=True,timeout=30)
print("HOST_MULTIRANGE_OWNER_RETIREMENT_PASS native_fence_progress=unverified")


# Source-owner retirement must not submit the current draw under pressure.
# Compile the actual selected native runtime method and exact vendor holder.
owner_header_dir=ROOT/"vendor/encore-active/eden/src/video_core/renderer_vulkan"
def source_retention(text):
    begin="void BufferCacheRuntime::RetainDeletedBuffer("
    assert text.count(begin)==1
    pos=text.index(begin)
    return text[pos:text.index("\n#endif",pos)]
native_owner=source_retention((ROOT/"headless/vk_buffer_cache_shutdown_ps5.cpp").read_text())
assert native_owner==source_retention((owner_header_dir/"vk_buffer_cache_cost.cpp").read_text())
owner_cpp=r"""
#include <cassert>
#include <memory>
#include <algorithm>
#include <stdexcept>
#include <iostream>
#include <utility>
#include "ns2_gpu_retirement_hold.h"
using u64=std::uint64_t;
struct State {u64 completed{},alias_completed{}; unsigned destroyed{},premature{};};
struct Buffer {
    State* state; u64 tick;
    Buffer(State& s,u64 t):state(&s),tick(t){}
    Buffer(Buffer&& b) noexcept:state(std::exchange(b.state,nullptr)),tick(b.tick){}
    ~Buffer(){if(state){++state->destroyed;if(state->completed<tick||state->alias_completed<tick)++state->premature;}}
};
struct Scheduler {
    State* s; u64 now{1};unsigned waits{},flushes{}; bool no_progress{};
    u64 CurrentTick() const {return now;}
    Scheduler& GetMasterSemaphore(){return *this;}
    u64 KnownGpuTick() const{return s->completed;}
    void Wait(u64 t){++waits;if(t>=now){++flushes;++now;}if(!no_progress)s->completed=std::max(s->completed,t);}
    void Finish(){Wait(now);}
};
struct AliasCache {
    State* s;unsigned drains{};
    void DrainRetired(Scheduler& scheduler){++drains;s->alias_completed=scheduler.KnownGpuTick();}
};
struct BufferCacheRuntime {
    Scheduler scheduler;AliasCache multi_range_buffers;
    Vulkan::NS2Research::GpuRetirementHold<std::unique_ptr<Buffer>,256> deleted_gpu_buffers;
    explicit BufferCacheRuntime(State& s):scheduler{&s},multi_range_buffers{&s}{}
    void RetainDeletedBuffer(Buffer&);
};
""" + native_owner + r"""
int main(){
    State s{};BufferCacheRuntime r(s);r.scheduler.now=100;
    for(unsigned i=0;i<300;++i){Buffer b(s,100);r.RetainDeletedBuffer(b);assert(!b.state);}
    assert(r.scheduler.flushes==0);assert(r.scheduler.waits==0);
    assert(r.deleted_gpu_buffers.Outstanding()==300);assert(s.destroyed==0);
    assert(r.multi_range_buffers.drains==0);
    r.scheduler.now=101;Buffer b(s,101);r.RetainDeletedBuffer(b);
    assert(r.scheduler.waits==1&&r.scheduler.flushes==0);
    assert(r.deleted_gpu_buffers.Outstanding()==1);assert(s.destroyed==300&&s.premature==0);
    s.completed=s.alias_completed=101;r.deleted_gpu_buffers.RetireCompleted(101);
    assert(s.destroyed==301&&s.premature==0);
    Vulkan::NS2Research::GpuRetirementHold<std::unique_ptr<int>,2> h;
    auto p=std::make_unique<int>(1);
    assert(!h.TryRetain(std::move(p),0)&&p);assert(h.TryRetain(std::move(p),4));
    p=std::make_unique<int>(2);assert(h.TryRetain(std::move(p),5));
    p=std::make_unique<int>(3);
    assert(!h.TryRetain(std::move(p),5)&&p);assert(!h.TryRetain(std::move(p),3)&&p);
    assert(h.RetireCompleted(4)==1);assert(h.TryRetain(std::move(p),5));
    p=std::make_unique<int>(4);assert(h.TryRetain(std::move(p),5));
    assert(h.RetireCompleted(4)==0);assert(h.RetireCompleted(5)==3);
    std::cout<<"NATIVE_SOURCE_RETIREMENT_PASS\n";
}
"""
with tempfile.TemporaryDirectory(prefix="encore-native-source-retirement-") as directory:
    src=Path(directory)/"retire-source.cpp"
    src.write_text(owner_cpp)
    for opt in ("-O0","-O2"):
        exe=Path(directory)/("retire-source"+opt)
        subprocess.run([compiler,"-std=c++20",opt,"-Wall","-Wextra","-Werror","-pedantic",
                        "-fsanitize=undefined","-fno-sanitize-recover=all",
                        "-I",str(owner_header_dir),str(src),"-o",str(exe)],check=True,timeout=60)
        subprocess.run([str(exe)],check=True,timeout=20)
