#!/usr/bin/env python3
"""G10: replay the actual Ampere Compute semaphore-report admission and retire owner.

A resident GMMU mapping WITHOUT the CPU alias required by QueryCache may
not queue a guest semaphore completion. Exercise 4- and 16-byte reports,
reduction, retirement and revoked-owner paths with the real owner C++ method.
GPU completion is deliberately controlled by a mock, not a Vulkan claim.
"""
from pathlib import Path
import os
import shutil
import subprocess
import tempfile

ROOT=Path(__file__).resolve().parents[2]
NATIVE=ROOT/"vendor/encore-active/eden/src"
source=(NATIVE/"video_core/engines/puller.cpp").read_text()
begin="void Puller::ProcessNativeComputeReportSemaphore("
end="\n// Native QMD3 PCAS:"
assert source.count(begin)==source.count(end)==1
owner=begin+source.split(begin,1)[1].split(end,1)[0]
assert owner.index("IsFullyMappedRange(address, write_bytes)") < owner.index(
    "memory->GpuToCpuAddress(address, write_bytes)")
assert owner.index("memory->GpuToCpuAddress(address, write_bytes)") < owner.index(
    "if (reduction_enabled || one_word) {")
assert owner.index("memory->GpuToCpuAddress(address, write_bytes)") < owner.index(
    "QueueNativeSemaphoreRelease(")
assert "Native Compute report semaphore missing CPU backing" in owner
helper_start="using NativeProcessTicket ="
helper_end="\n} // Anonymous namespace"
assert source.count(helper_start)==source.count(helper_end)==1
helper=helper_start+source.split(helper_start,1)[1].split(helper_end,1)[0]
assert "PublishNativeSemaphoreWord(" in helper
assert "ProcessTicket(" in helper
queue_start="struct NativeSemaphoreReleaseLease {"
queue_end="\n// 0xC797 Ampere host SEM_EXECUTE"
assert source.count(queue_start)==source.count(queue_end)==1
queue_helper=queue_start+source.split(queue_start,1)[1].split(queue_end,1)[0]
assert "QueueNativeSemaphoreRelease(" in queue_helper
assert "EndGpuSemaphoreRelease(" in queue_helper
harness=r"""
#include <algorithm>
#include <array>
#include <atomic>
#include <cassert>
#include <cstddef>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <functional>
#include <memory>
#include <optional>
#include <stdexcept>
#include <tuple>
#include <utility>
#include "video_core/native_qmd.h"
using u32=std::uint32_t;
using u64=std::uint64_t;
using GPUVAddr=u64;
#define LOG_ERROR(...) ((void)0)
#define LOG_WARNING(...) ((void)0)
[[maybe_unused]] constexpr int HW_GPU=1;
template<class F> struct ScopeExit { F fn; ~ScopeExit(){fn();} };
struct ScopeTag {};
template<class F> ScopeExit<F> operator+(ScopeTag,F&& f){return {std::forward<F>(f)};}
#define JOIN2(a,b) a##b
#define JOIN(a,b) JOIN2(a,b)
#define SCOPE_EXIT auto JOIN(scope_,__LINE__) = ScopeTag{} + [&]()
struct ComputeEngine {
    struct {std::array<u32,0x700> reg_array{};} regs;
};
struct Payload {ComputeEngine kepler_compute;};
struct Channel {
    std::shared_ptr<Payload> payload=std::make_shared<Payload>();
};
struct FakeGpu {
    u64 GetTicks() const { return 0x123456789abcdef0ULL; }
};
struct FakeSystem {
    FakeGpu gpu{};
    FakeGpu& GPU(){return gpu;}
    const FakeGpu& GPU()const{return gpu;}
};
namespace Service::Nvidia::Devices {
class NativeGpuChannelRegistry {
public:
    struct Ticket {u32 process{1},generation{2},channel_generation{3};};
    bool alive{true};
    static NativeGpuChannelRegistry& Instance() {
        static NativeGpuChannelRegistry r; return r;
    }
    std::optional<Ticket> CaptureTicket(const Channel*) {
        return alive?std::optional<Ticket>{Ticket{}}:std::nullopt;
    }
    std::optional<Ticket> CaptureComputeTicket(const ComputeEngine*) {
        return alive?std::optional<Ticket>{Ticket{}}:std::nullopt;
    }
    bool IsComputeCurrent(const ComputeEngine*,const Ticket&)const{return alive;}
    bool IsCurrent(const Channel*,const Ticket&)const{return alive;}
    void ReportFault(const Channel*) {}
};
class NativeGpuProcessRegistry {
public:
    struct Ticket {u32 process{1},generation{2};};
    enum class SemaphoreDirectResult {Tracked,NotTracked,OutOfResource};
    unsigned begin_releases{}, end_releases{}, recorded{}, active{};
    std::optional<u32> shadow{};
    bool mirror_enabled{};
    static NativeGpuProcessRegistry& Instance() {
        static NativeGpuProcessRegistry r; return r;
    }
    std::optional<GPUVAddr> SemaphoreMirrorAddress(const Ticket&,GPUVAddr)const {
        return mirror_enabled?std::optional<GPUVAddr>{0x2000}:std::nullopt;
    }
    bool BeginGpuSemaphoreRelease(const Ticket&,GPUVAddr,u64) {
        ++begin_releases; ++active; return true;
    }
    void EndGpuSemaphoreRelease(const Ticket&,GPUVAddr,u64) {
        ++end_releases; if(active) --active;
    }
    void RecordGpuSemaphoreValue(const Ticket&,GPUVAddr,u64,u32) { ++recorded; }
    std::optional<u32> ReadSemaphoreShadow(const Ticket&,u64,u32)const{return shadow;}
    bool SetSemaphoreShadow(const Ticket&,u64,u32 value,u32){shadow=value;return true;}
    SemaphoreDirectResult NoteDirectSemaphoreRelease(const Ticket&,GPUVAddr,u64) {
        return SemaphoreDirectResult::NotTracked;
    }
    bool IsSemaphoreDirectWord(const Ticket&,u64)const{return false;}
};
}
struct MemoryManager {
    bool mapped{true},cpu_alias{true};
    std::array<u32,4> words{{5,0,0,0}};
    unsigned writes{};
    bool IsFullyMappedRange(GPUVAddr address,std::size_t bytes)const{
        return mapped && address==0x1000 && (bytes==4 || bytes==16);
    }
    std::optional<u64> GpuToCpuAddress(GPUVAddr address,std::size_t bytes)const{
        if (!cpu_alias || !IsFullyMappedRange(address,bytes))return std::nullopt;
        return 0x9000;
    }
    u32* GetPointer(GPUVAddr address) {
        if (!mapped || !cpu_alias || address<0x1000 || address>=0x1010 ||
            ((address-0x1000)%4))
            return nullptr;
        return &words[(address-0x1000)/4];
    }
    template<class T> T Read(GPUVAddr a)const{
        assert(mapped && a>=0x1000 && a+sizeof(T)<=0x1010 &&
               ((a-0x1000)%4)==0);
        T value{};
        std::memcpy(&value,reinterpret_cast<const char*>(words.data())+(a-0x1000),
                    sizeof(T));
        return value;
    }
    template<class T> void Write(GPUVAddr a,T val){
        assert(mapped && a>=0x1000 && a+sizeof(T)<=0x1010 &&
               ((a-0x1000)%4)==0);
        std::memcpy(reinterpret_cast<char*>(words.data())+(a-0x1000),&val,sizeof(T));
        ++writes;
    }
};
struct Rasterizer {
    unsigned fences{};
    bool strict_available{true};
    std::function<void()> pending_fence{};
    bool SignalNativeFence(std::function<void()>&& callback) {
        if (!strict_available) return false;
        assert(!pending_fence);
        pending_fence=std::move(callback);
        ++fences;
        return true;
    }
    void CompleteGpu(){
        if(pending_fence){auto callback=std::move(pending_fence);
            pending_fence={};callback();}
    }
};
struct DmaPusher {
    Channel channel_state;
    MemoryManager memory_manager;
    Rasterizer* rasterizer{};
    FakeSystem system{};
    [[noreturn]] void FailNativeSubmission(const char* message) {
        throw std::runtime_error(message);
    }
};
namespace Tegra::Engines {
__REAL_HELPER__
__REAL_QUEUE_HELPER__
struct Puller {
    void ProcessNativeComputeReportSemaphore(DmaPusher&,u32);
};
__ACTUAL_OWNER__
}
int main(){
    using namespace Service::Nvidia::Devices;
    DmaPusher pusher;
    Rasterizer gpu;
    pusher.rasterizer=&gpu;
    auto& regs=pusher.channel_state.payload->kepler_compute.regs.reg_array;
    regs[0x6c0]=0;regs[0x6c1]=0x1000;regs[0x6c2]=17;
    Tegra::Engines::Puller puller;
    auto& process=NativeGpuProcessRegistry::Instance();
    auto denied=[&](u32 control){
        try {puller.ProcessNativeComputeReportSemaphore(pusher,control);}
        catch(const std::runtime_error&){return true;}
        return false;
    };
    const u32 one=1U<<28;
    const u32 reduce=1U<<3;
    pusher.memory_manager.cpu_alias=false;
    assert(denied(one)&&denied(0)&&denied(reduce|one));
    assert(gpu.fences==0&&pusher.memory_manager.writes==0&&
           process.begin_releases==0);
    pusher.memory_manager.cpu_alias=true;
    pusher.memory_manager.mapped=false;
    assert(denied(one)&&denied(reduce|one));
    pusher.memory_manager.mapped=true;
    assert(denied(3|one)); // invalid native operation (control & 3)
    assert(gpu.fences==0&&pusher.memory_manager.writes==0);
    // Release must not become a guest-visible value until host GPU retires.
    puller.ProcessNativeComputeReportSemaphore(pusher,one);
    assert(gpu.fences==1 && gpu.pending_fence);
    assert(process.begin_releases==1 && process.active==1);
    assert(pusher.memory_manager.words[0]==5);
    gpu.CompleteGpu();
    assert(pusher.memory_manager.words[0]==17 && pusher.memory_manager.writes==1);
    assert(process.active==0 && process.end_releases==1 && process.recorded==1);
    // Reduction is registered after admission, never written synchronously.
    regs[0x6c2]=2;
    puller.ProcessNativeComputeReportSemaphore(pusher,reduce|one);
    assert(gpu.fences==2 && pusher.memory_manager.words[0]==17);
    gpu.CompleteGpu();
    assert(pusher.memory_manager.words[0]==19 && pusher.memory_manager.writes==2);
    assert(process.active==0 && process.end_releases==2 && process.recorded==2);
    // Revoked authenticated GPU epoch: pending completion cannot write guest.
    puller.ProcessNativeComputeReportSemaphore(pusher,reduce|one);
    assert(gpu.fences==3);
    NativeGpuChannelRegistry::Instance().alive=false;
    gpu.CompleteGpu();
    assert(pusher.memory_manager.words[0]==19 && pusher.memory_manager.writes==2);
    assert(process.active==0 && process.end_releases==3 && process.recorded==2);
    assert(denied(one));
    // 16-byte timestamp report: payload u64 at +0, timestamp u64 at +8,
    // both written only after real fence retirement.
    NativeGpuChannelRegistry::Instance().alive=true;
    regs[0x6c2]=0x12345678U;
    puller.ProcessNativeComputeReportSemaphore(pusher,0);
    assert(gpu.fences==4 && gpu.pending_fence && pusher.memory_manager.words[0]==19);
    gpu.CompleteGpu();
    assert(pusher.memory_manager.words[0]==0x12345678U &&
           pusher.memory_manager.words[1]==0 &&
           pusher.memory_manager.words[2]==0x9abcdef0U &&
           pusher.memory_manager.words[3]==0x12345678U);
    assert(pusher.memory_manager.writes==4);
    assert(process.active==0 && process.end_releases==4 && process.recorded==3);
    std::puts("G10_NATIVE_COMPUTE_REPORT_REAL_OWNER_PASS"
              " no_cpu_alias=refused unmapped=refused invalid=refused"
              " release_after_retirement=1 reduction_after_retirement=1"
              " timestamp16_after_retirement=1 revoked_epoch_no_write=1"
              " real_vulkan_qmd=not_exercised");
}
""".replace("__REAL_HELPER__",helper).replace(
    "__REAL_QUEUE_HELPER__",queue_helper).replace("__ACTUAL_OWNER__",owner)
compilers=list(dict.fromkeys(x for x in
    (shutil.which("clang++"),shutil.which("g++")) if x))
assert compilers
with tempfile.TemporaryDirectory(prefix="eden-g10-report-") as temp:
    src=Path(temp)/"owner.cpp";src.write_text(harness)
    for cc in compilers:
        for opt in ("-O0","-O2"):
            exe=Path(temp)/(Path(cc).name.replace("+","p")+opt)
            cmd=[cc,"-std=c++20",opt,"-Wall","-Wextra","-Werror",
                 "-fsanitize=undefined","-fno-sanitize-recover=all",
                 "-I"+str(NATIVE),str(src),"-o",str(exe)]
            built=subprocess.run(cmd,capture_output=True,text=True,
                                 timeout=60,env=os.environ.copy())
            assert built.returncode==0,(cc,built.stderr[-6000:])
            result=subprocess.run([str(exe)],capture_output=True,text=True,
                                  timeout=20,env=os.environ.copy())
            assert result.returncode==0,(cc,result.stderr[-6000:])
            print(Path(cc).name,opt,result.stdout.strip(),flush=True)
