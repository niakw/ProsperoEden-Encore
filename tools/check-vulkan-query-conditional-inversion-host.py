#!/usr/bin/env python3
"""Source-extracted Vulkan conditional-render state inversion ASan/UBSan witness.

A single VkBuffer/VkDeviceSize can support either inverted or normal
comparison. Reusing it must re-record the flags when equality flips.
"""
from pathlib import Path
import shutil
import subprocess
import tempfile
ROOT=Path(__file__).resolve().parents[1]
NATIVE=(ROOT/"vendor/encore-active/eden/src/video_core/renderer_vulkan/vulkan_query_cache.cpp").read_text()
PINNED=(ROOT/"vendor/sources/eden/src/video_core/renderer_vulkan/vk_query_cache.cpp").read_text()
GEN=(ROOT/"tools/prepare-vulkan-port.py").read_text()
FLOW=(ROOT/".github/workflows/encore-core-preflight.yml").read_text()
assert "python3 -B tools/check-vulkan-query-conditional-inversion-host.py" in FLOW
assert "impl->hcr_setup.flags == flags" in NATIVE and "impl->hcr_setup.flags == flags" in GEN
def grab(text, result):
    start=result+" QueryCacheRuntime::HostConditionalRenderingCompareValueImpl("
    end=result+" QueryCacheRuntime::HostConditionalRenderingCompareBCImpl("
    assert text.count(start)==text.count(end)==1
    return text[text.index(start):text.index(end)]
current=grab(NATIVE, "bool")
baseline=grab(PINNED, "void")
assert "impl->hcr_setup.flags == flags" not in baseline
assert current.count("impl->hcr_setup.flags = flags;")==1
cpp=r"""
#include <cassert>
#include <cstdint>
#include <cstdio>
#include <mutex>
#include <utility>
using u32=std::uint32_t;
using u64=std::uint64_t;
using VkBuffer=u32;
[[maybe_unused]] constexpr VkBuffer VK_NULL_HANDLE=0;
using VkConditionalRenderingFlagsEXT=u32;
constexpr u32 VK_CONDITIONAL_RENDERING_INVERTED_BIT_EXT=1;
namespace VideoCommon {
struct LookupData{u64 address;};
enum class ObtainBufferSynchronize{FullSynchronize};
enum class ObtainBufferOperation{DoNothing};
}
struct Buffer {
    bool fallback{};
    u64 base{1170}, capacity{u64{1}<<34};
    unsigned uses{};
    VkBuffer Handle()const{return 17;}
    bool IsFallback()const{return fallback;}
    u64 CpuAddr()const{return base;}
    bool IsInBounds(u64 addr,u64 size)const{return addr>=base && addr-base<=capacity && size<=capacity-(addr-base);}
    void MarkUsage(u64 offset,u64 size){assert(offset<=capacity && size<=capacity-offset);++uses;}
};
struct BufferCache {
    std::mutex mutex;
    Buffer storage;
    u64 offset{64};
    std::pair<Buffer*,u64> ObtainCPUBuffer(u64,u32,
        VideoCommon::ObtainBufferSynchronize,
        VideoCommon::ObtainBufferOperation){return {&storage,offset};}
};
struct Setup{VkBuffer buffer{};u64 offset{};VkConditionalRenderingFlagsEXT flags{};};
struct Impl{
    BufferCache buffer_cache;
    VkBuffer hcr_buffer{};
    u64 hcr_offset{};
    Setup hcr_setup{};
    bool hcr_is_set=false,is_hcr_running=false;
};
struct QueryCacheRuntime {
    Impl owner{};
    Impl* impl=&owner;
    int pauses=0,resumes=0;
    void PauseHostConditionalRendering(){++pauses; impl->is_hcr_running=false;}
    void ResumeHostConditionalRendering(){++resumes; impl->is_hcr_running=true;}
    void EndHostConditionalRendering(){if(impl->is_hcr_running)PauseHostConditionalRendering();impl->hcr_is_set=false;impl->hcr_buffer=0;impl->hcr_offset=0;}
    RESULT_TYPE HostConditionalRenderingCompareValueImpl(VideoCommon::LookupData,bool);
};
INJECT
int main(){
    QueryCacheRuntime q;
    VideoCommon::LookupData guest{1234};
    q.HostConditionalRenderingCompareValueImpl(guest,true);
    assert(q.impl->hcr_setup.buffer==17 && q.impl->hcr_setup.offset==64);
    assert(q.impl->hcr_setup.flags==1 && q.impl->hcr_is_set);
    q.impl->is_hcr_running=true;
    q.HostConditionalRenderingCompareValueImpl(guest,true);
    assert(q.pauses==0 && q.resumes==0 && q.impl->is_hcr_running);
    q.HostConditionalRenderingCompareValueImpl(guest,false);
    assert(q.impl->hcr_setup.flags==0);
    assert(q.pauses==1 && q.resumes==1 && q.impl->is_hcr_running);
    q.HostConditionalRenderingCompareValueImpl(guest,false);
    assert(q.pauses==1 && q.resumes==1);
    q.HostConditionalRenderingCompareValueImpl(guest,true);
    assert(q.impl->hcr_setup.flags==1);
    assert(q.pauses==2 && q.resumes==2);
#ifndef HISTORICAL
    q.impl->buffer_cache.storage.fallback=true;
    const auto uses=q.impl->buffer_cache.storage.uses;
    assert(!q.HostConditionalRenderingCompareValueImpl(guest,true));
    assert(!q.impl->hcr_is_set && !q.impl->is_hcr_running &&
           q.impl->buffer_cache.storage.uses==uses);
    q.impl->buffer_cache.storage.fallback=false;
    q.impl->buffer_cache.offset=65;
    assert(!q.HostConditionalRenderingCompareValueImpl(guest,true));
    q.impl->buffer_cache.offset=(u64{1}<<32)+64;
    guest.address=(u64{1}<<32)+1234;
    assert(q.HostConditionalRenderingCompareValueImpl(guest,false));
    assert(q.impl->hcr_setup.offset==(u64{1}<<32)+64);
#endif
    std::puts("ENCORE_CONDITIONAL_INVERSION_STATE_PASS");
}
"""
compiler=shutil.which("clang++-18") or shutil.which("clang++") or shutil.which("g++")
assert compiler,"C++20 compiler required"
with tempfile.TemporaryDirectory(prefix="encore-conditional-invert-") as td:
    folder=Path(td)
    for label,method,positive in (("pinned",baseline,False),("active",current,True)):
        source=folder/(label+".cpp")
        exe=folder/label
        source.write_text(cpp.replace("INJECT",method).replace("RESULT_TYPE", "bool" if positive else "void"))
        flags=[] if positive else ["-DHISTORICAL"]
        subprocess.run([compiler,"-std=c++20","-O1","-g","-Wall","-Wextra","-Werror",*flags,
                        "-fsanitize=address,undefined","-fno-sanitize-recover=all",
                        str(source),"-o",str(exe)],check=True,timeout=90)
        result=subprocess.run([str(exe)],capture_output=True,text=True,timeout=30)
        if positive:
            assert result.returncode==0,(label,result.stderr)
        else:
            assert result.returncode!=0, "Pinned baseline unexpectedly accepted inverted state"
print("HOST_VULKAN_QUERY_CONDITIONAL_INVERSION_PASS; console timing unverified")
