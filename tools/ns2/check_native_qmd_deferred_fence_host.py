#!/usr/bin/env python3
"""P4.2: execute current native QMD/report callbacks and real publication helper.
Host memory and fence retirement are controlled doubles, not hardware Vulkan.
"""
from pathlib import Path
import os
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[2]
source = (ROOT / "vendor/encore-active/eden/src/video_core/engines/puller.cpp").read_text()

def fenced_body(marker):
    assert source.count(marker) == 1, marker
    mark = source.index(marker)
    start = source.rindex("                auto& process_registry =", 0, mark)
    end = source.index("\n            })) {", mark)
    body = source[start:end]
    for token in ("SCOPE_EXIT", "EndGpuSemaphoreRelease(", "catch (...)",
                  "RecordGpuFailure(failure)", ".ReportFault(channel)",
                  "PublishNativeSemaphoreWord("):
        assert body.count(token) == 1, token
    assert body.index("EndGpuSemaphoreRelease(") < body.index("try {")
    assert body.index("RecordGpuFailure(failure)") < body.index(".ReportFault(channel)")
    return body

reduction = fenced_body("// The deferred fence may execute after a sparse GMMU unmap.")
release = fenced_body("// A QMD3 dispatch can already be accepted when this")
helper_start = "template <typename Memory, typename Combine>\n[[nodiscard]] bool PublishNativeSemaphoreWord("
assert source.count(helper_start) == 1
begin = source.index(helper_start)
helper = source[begin:source.index("\n} // Anonymous namespace", begin)]
queue_start = "struct NativeSemaphoreReleaseLease {"
assert source.count(queue_start) == 1
begin = source.index(queue_start)
queue = source[begin:source.index("// 0xC797 Ampere host SEM_EXECUTE", begin)]
assert "SignalNativeFence(std::move(completion))" in queue

fixture = r"""
#include <algorithm>
#include <atomic>
#include <memory>
#include <cassert>
#include <cstdint>
#include <cstdio>
#include <exception>
#include <functional>
#include <optional>
#include <stdexcept>
#include <utility>
#include "gpu_failure.h"
#include "video_core/native_qmd.h"
using u32 = std::uint32_t;
using u64 = std::uint64_t;
using GPUVAddr = u64;
template<class F> struct ScopeExit { F fn; ~ScopeExit(){fn();} };
struct ScopeTag {};
template<class F> ScopeExit<F> operator+(ScopeTag,F&& f){return {std::forward<F>(f)};}
#define JOIN2(a,b) a##b
#define JOIN(a,b) JOIN2(a,b)
#define SCOPE_EXIT auto JOIN(scope_,__LINE__) = ScopeTag{} + [&]()
namespace Service::Nvidia::Devices {
class NativeGpuChannelRegistry {
public:
    bool current{true};
    unsigned faults{};
    static NativeGpuChannelRegistry& Instance(){static NativeGpuChannelRegistry r;return r;}
    bool IsCurrent(const int* channel, int ticket)const{return current && channel && ticket==7;}
    void ReportFault(const int* channel){assert(channel);++faults;}
};
class NativeGpuProcessRegistry {
public:
    using Ticket=unsigned;
    enum class SemaphoreDirectResult {Tracked,OutOfResource};
    unsigned begins{},ends{},pending{},publications{};
    bool refuse_direct{};
    static NativeGpuProcessRegistry& Instance(){static NativeGpuProcessRegistry r;return r;}
    bool BeginGpuSemaphoreRelease(Ticket t,u64 a,u64 d){
        assert(t==7 && a==0x2000 && d==0x9000 && pending==0);
        ++begins;++pending;return true;
    }
    void EndGpuSemaphoreRelease(Ticket t,u64 a,u64 d){
        assert(t==7 && a==0x2000 && d==0x9000 && pending==1);
        ++ends;--pending;
    }
    std::optional<u32> ReadSemaphoreShadow(Ticket,u64,u32)const{return std::nullopt;}
    bool IsSemaphoreDirectWord(Ticket,u64)const{return false;}
    bool SetSemaphoreShadow(Ticket,u64,u32,u32){return false;}
    SemaphoreDirectResult NoteDirectSemaphoreRelease(Ticket,u64,u64)const{
        return refuse_direct?SemaphoreDirectResult::OutOfResource:SemaphoreDirectResult::Tracked;
    }
    void RecordGpuSemaphoreValue(Ticket t,u64,u64,u32){
        assert(t==7 && pending==1);++publications;
    }
};
}
using NativeProcessTicket=Service::Nvidia::Devices::NativeGpuProcessRegistry::Ticket;
struct Memory {
    bool mapped=true, remapped=false, mirror_remapped=false;
    bool fail_map=false,fail_read=false,fail_write=false;
    u32 stored=5, replacement_word=777, mirror_word=20, mirror_replacement=888;
    unsigned writes{};
    bool IsFullyMappedRange(u64 a,std::size_t n)const{
        if(fail_map)throw std::runtime_error("mapping race");
        return mapped && n==4 && (a==0x2000 || a==0x3000);
    }
    u32* GetPointer(u64 a){
        if(!IsFullyMappedRange(a,4))return nullptr;
        return a==0x2000?(remapped?&replacement_word:&stored):
            (mirror_remapped?&mirror_replacement:&mirror_word);
    }
    std::optional<u64> GpuToCpuAddress(u64 a,std::size_t n)const{
        if(!IsFullyMappedRange(a,n))return std::nullopt;
        return a==0x2000?0x9000:0xa000;
    }
    template<class T>T Read(u64 a){
        if(fail_read)throw std::runtime_error("guest read fault");
        return static_cast<T>(*GetPointer(a));
    }
    template<class T>void Write(u64 a,T value){
        if(fail_write)throw std::runtime_error("guest write fault");
        *GetPointer(a)=static_cast<u32>(value);++writes;
    }
};
__HELPER__
struct Rasterizer {
    bool available{true},throw_before_transfer{},throw_after_transfer{};
    std::function<void()> pending;
    bool SignalNativeFence(std::function<void()>&& f){
        if(throw_before_transfer)throw std::runtime_error("fence rejected before transfer");
        if(!available)return false;
        assert(!pending);pending=std::move(f);
        if(throw_after_transfer)throw std::runtime_error("fence failed after transfer");
        return true;
    }
    void Retire(){assert(pending);auto f=std::move(pending);pending={};f();}
};
struct DmaPusher{Rasterizer* rasterizer{};};
__QUEUE__
int main(){
    using Channels=Service::Nvidia::Devices::NativeGpuChannelRegistry;
    using Processes=Service::Nvidia::Devices::NativeGpuProcessRegistry;
    auto& channels=Channels::Instance();
    auto& processes=Processes::Instance();
    Rasterizer rasterizer;
    DmaPusher pusher{&rasterizer};
    Memory data;
    int owner=42;
    const auto* channel=&owner;
    auto* memory=&data;
    // Real callbacks capture runtime command fields by value. Model them as
    // arguments, not constant-expression locals (Clang rejects redundant
    // captures of the latter under -Werror).
    const auto submit=[&](bool qmd,bool mirrored=false, int ticket=7,
                          NativeProcessTicket process_ticket=7,
                          u64 address=0x2000, u64 release_device=0x9000,
                          u32 payload=3, u32 reduction=0, u32 flags=1u<<26,
                          bool reduction_enabled=true){
        const u64 addr=address;
        const auto* backing=data.GetPointer(address);
        const auto mirror=mirrored?std::optional<GPUVAddr>{0x3000}:std::nullopt;
        const auto* mirror_backing=mirror?data.GetPointer(*mirror):nullptr;
        assert(backing && (!mirror || mirror_backing));
        assert(processes.BeginGpuSemaphoreRelease(process_ticket,address,release_device));
        std::function<void()> callback;
        if(qmd){
            callback=[channel,memory,ticket,process_ticket,addr,payload,flags,backing,
                      mirror,mirror_backing,release_device]{
__RELEASE__
            };
        }else{
            callback=[channel,memory,ticket,process_ticket,address,payload,reduction,
                      reduction_enabled,backing,mirror,mirror_backing,release_device]{
__REDUCTION__
            };
        }
        if(!QueueNativeSemaphoreRelease(pusher,process_ticket,address,release_device,
                                        std::move(callback))){
            return false;
        }
        assert(processes.pending==1);
        return true;
    };
    const auto retire=[&]{
        rasterizer.Retire();
        assert(processes.pending==0 && processes.begins==processes.ends);
    };
    for(bool qmd : {false,true}){
        Eden::ResetGpuFailureForTitle();
        const auto start=data.stored;
        const auto writes=data.writes;
        const auto pubs=processes.publications;
        const auto faults=channels.faults;
        assert(submit(qmd));
        assert(data.stored==start && data.writes==writes && processes.publications==pubs);
        retire();
        assert(data.stored==start+3 && data.writes==writes+1 &&
               processes.publications==pubs+1 && !Eden::PeekGpuFailure());
        for(unsigned mode=0;mode<6;++mode){
            Eden::ResetGpuFailureForTitle();
            assert(submit(qmd));
            if(mode==0)data.mapped=false;
            if(mode==1)data.fail_map=true;
            if(mode==2)data.fail_read=true;
            if(mode==3)data.fail_write=true;
            if(mode==4)data.remapped=true;
            if(mode==5)processes.refuse_direct=true;
            retire();
            assert(data.writes==writes+1 && data.stored==start+3 &&
                   data.replacement_word==777 && processes.publications==pubs+1 &&
                   Eden::PeekGpuFailure() && channels.faults==faults+mode+1);
            data.mapped=true;data.fail_map=false;data.fail_read=false;
            data.fail_write=false;data.remapped=false;processes.refuse_direct=false;
        }
        Eden::ResetGpuFailureForTitle();
        assert(submit(qmd,true));data.mirror_remapped=true;retire();
        assert(data.writes==writes+1 && data.mirror_replacement==888 &&
               processes.publications==pubs+1 && Eden::PeekGpuFailure());
        data.mirror_remapped=false;
        Eden::ResetGpuFailureForTitle();
        assert(submit(qmd,true));retire();
        assert(data.stored==start+6 && data.writes==writes+3 &&
               processes.publications==pubs+3 && !Eden::PeekGpuFailure());
        assert(submit(qmd));channels.current=false;retire();channels.current=true;
        assert(data.writes==writes+3 && processes.publications==pubs+3 &&
               !Eden::PeekGpuFailure());
        rasterizer.available=false;
        assert(!submit(qmd));
        assert(!rasterizer.pending && processes.pending==0 &&
               processes.begins==processes.ends && data.writes==writes+3);
        rasterizer.available=true;
        for(bool after : {false,true}){
            rasterizer.throw_before_transfer=!after;
            rasterizer.throw_after_transfer=after;
            bool failed=false;
            try{(void)submit(qmd);}
            catch(const std::runtime_error&){failed=true;}
            assert(failed && processes.pending==0 && processes.begins==processes.ends);
            assert(static_cast<bool>(rasterizer.pending)==after);
            if(after)rasterizer.Retire(); // cancelled callback is inert
            assert(data.writes==writes+3 && processes.publications==pubs+3);
            rasterizer.throw_before_transfer=false;rasterizer.throw_after_transfer=false;
        }
        assert(submit(qmd));
        auto retained=rasterizer.pending;
        rasterizer.pending={};
        assert(processes.pending==1); // a live backend copy still owns the lease
        retained={};
        assert(processes.pending==0 && processes.begins==processes.ends);
        assert(data.writes==writes+3 && processes.publications==pubs+3);
        assert(submit(qmd));
        auto duplicate=rasterizer.pending;
        retire();
        duplicate(); // exactly one retirement even with copied callbacks
        assert(data.writes==writes+4 && processes.publications==pubs+4);
        assert(processes.pending==0 && processes.begins==processes.ends);
    }
    assert(data.mirror_word==26 && channels.faults==14);
    std::puts("P4_2_NATIVE_DEFERRED_FENCE_FAULT_HOST_PASS");
}
"""
fixture = (fixture.replace("__REDUCTION__", reduction).replace("__RELEASE__", release)
           .replace("__HELPER__", helper).replace("__QUEUE__", queue))
sdk = Path("/Library/Developer/CommandLineTools/SDKs/MacOSX15.4.sdk")
env = os.environ.copy()
if sdk.exists():
    env["SDKROOT"] = str(sdk)
compilers = list(dict.fromkeys(filter(None, (
    shutil.which("clang++"), shutil.which("g++")))))
assert compilers
with tempfile.TemporaryDirectory(prefix="eden-qmd-fence-fault-") as folder:
    src = Path(folder) / "test.cpp"
    src.write_text(fixture)
    for compiler in compilers:
        for opt in ("-O0", "-O2"):
            out = Path(folder) / (Path(compiler).name.replace("+", "p") + opt)
            args = [compiler, "-std=c++20", opt, "-Wall", "-Wextra",
                    "-Werror", "-Wno-unused-parameter", "-pthread",
                    "-DPS5_NATIVE=1", "-fsanitize=undefined",
                    "-fno-sanitize-recover=all",
                    "-I"+str(ROOT/"headless"),
                    "-I"+str(ROOT/"vendor/encore-active/eden/src"),
                    str(src), "-o", str(out)]
            built = subprocess.run(args, env=env, text=True,
                                   capture_output=True, timeout=45)
            assert built.returncode == 0, (compiler, built.stderr[-2700:])
            ran = subprocess.run([str(out)], env=env, text=True,
                                 capture_output=True, timeout=15)
            assert ran.returncode == 0, (compiler, ran.stderr[-2700:])
            assert "P4_2_NATIVE_DEFERRED_FENCE_FAULT_HOST_PASS" in ran.stdout
            print("P4_2_NATIVE_DEFERRED_QMD_FENCE_PASS", Path(compiler).name,
                  opt, "read/write/unmap=latched revoked_channel=no_completion", flush=True)
