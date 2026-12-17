#!/usr/bin/env python3
"""Exercise the REAL native GPFIFO admission block before GPU mutations.

Extracts the verified owner source block and executes it with process, FD,
fence and channel stand-ins. Native invalid flags and cross-process FDs
must not initialize a channel, reserve a fence or bind a GPU owner.
Desktop/NS1 remains governed by its old submission rules.
"""
from pathlib import Path
import os
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[2]
OWNER = (ROOT / "vendor/encore-active/eden/src/core/hle/service/nvdrv/devices/nvhost_gpu.cpp").read_text()
entry = OWNER.split("NvResult nvhost_gpu::SubmitGPFIFOImpl(", 1)[1].split(
    "Core::Memory::Memory& nvhost_gpu::GetSessionMemory(", 1)[0]
start = "    const bool native = UsesNativeAbi(fd);"
end = "    // P2.7: every native GPFIFO entry must refer to a fully mapped GMMU"
assert entry.count(start) == entry.count(end) == 1
admission = entry[entry.index(start):entry.index(end)]
assert "if (native && !native_plan)" in admission
native_plan_guard = admission.split("if (native && !native_plan)", 1)[1].split(
    "// A native GPU device may expose multiple FDs.", 1)[0]
assert "return NvResult::BadParameter;" in native_plan_guard
assert "EDEN_NS2_GPFIFO_REJECT" in native_plan_guard
assert "if (!opened || opened->process != native_owner)" in admission
assert "if (!native_channel_enabled)" in admission
assert "if (!native_gpfifo_configured)" in admission
assert admission.index("if (!native_channel_enabled)") < admission.index(
    "if (!native_gpfifo_configured)") < admission.index(
    "for (const auto& [other_fd, session_id] : sessions)")
assert admission.index("if (!native_channel_enabled)") < admission.index(
    "for (const auto& [other_fd, session_id] : sessions)")
assert "return NvResult::InvalidState;" in admission.split(
    "if (!native_channel_enabled)",1)[1].split(
    "for (const auto& [other_fd, session_id] : sessions)",1)[0]
assert "native_channel_registry.Bind(" not in admission
assert "NativeGpuChannelRegistry::Instance().Bind(" not in admission
assert "system.GPU().InitChannel(" not in admission
assert "IncrementSyncpointMaxExt(" not in admission
assert "params.fence.id =" not in admission
assert entry.index("if (native && !native_plan)") < entry.index(
    "system.GPU().InitChannel(") < entry.index(
    "native_channel_registry.Bind(") < entry.index(
    "IncrementSyncpointMaxExt(")
assert admission.index("NativeEpochCurrent(fd)") < admission.index("CaptureNativeSubmissionLease()") < admission.index("if (!native_channel_enabled)")
assert "if (!native_submission_lease)" in admission
assert "list.native_submission_lease = native_submission_lease;" in entry
assert "const u32 increment = native\n        ? native_plan->increment_total" in entry
assert "BuildIncrementCommandList(params.fence, native_completion)" in entry
assert "BuildIncrementWithWfiCommandList(params.fence, native_completion)" in entry
print("P2_7_GPFIFO_ORDERED_NATIVE_OWNER_SOURCE_PASS", flush=True)

cpp = r'''
#include <cassert>
#include <cstdint>
#include <cstdio>
#include <map>
#include <optional>
#include <atomic>
#include <memory>
#include <new>
#include "core/hle/service/nvdrv/devices/native_gpu_submission.h"
using u32 = std::uint32_t;
using Service::Nvidia::Devices::PlanNativeSubmission;
using Service::Nvidia::Devices::NativeSubmissionPlan;
namespace Kernel { struct KProcess { int identity{}; }; }
enum class NvResult { Success, BadParameter, InvalidState, NotImplemented, InsufficientMemory };
struct SubmissionFlags {
    u32 raw{};
    struct FenceWait {
        bool set{};
        bool Value() const { return set; }
    } fence_wait{};
};
struct Fence { u32 id{}; u32 value{}; };
namespace Tegra {
struct NativeSyncpointWait {u32 id,threshold; std::shared_ptr<const std::atomic<bool>> lease;};
struct Entries {std::optional<NativeSyncpointWait> native_syncpoint_wait;};
}
struct SyncpointManager {
    bool fail{};
    std::shared_ptr<std::atomic<bool>> lease=std::make_shared<std::atomic<bool>>(true);
    std::shared_ptr<const std::atomic<bool>> CaptureNativeSyncpointLease(u32 id) {
        if(id!=1) return {};
        if(fail) throw std::bad_alloc{};
        return lease;
    }
};
struct Params { SubmissionFlags flags{}; Fence fence{}; };
struct Session { const Kernel::KProcess* process{}; };
struct SessionRegistry {
    std::map<int, Session> entries;
    const Session* GetSession(int id) const {
        auto it = entries.find(id);
        return it == entries.end() ? nullptr : &it->second;
    }
};
struct nvhost_as_gpu {
    std::shared_ptr<std::atomic_bool> lease=std::make_shared<std::atomic_bool>(true);
    std::shared_ptr<const std::atomic_bool> CaptureNativeSubmissionLease() const {
        return lease && lease->load() ? lease : nullptr;
    }
};
struct ChannelState { std::shared_ptr<void> address_space_owner; };
struct Gpu {
    std::shared_ptr<nvhost_as_gpu> as=std::make_shared<nvhost_as_gpu>();
    std::shared_ptr<ChannelState> channel_state=std::make_shared<ChannelState>(ChannelState{as});
    bool epoch_current=true;
    bool NativeEpochCurrent(int) const { return epoch_current; }
    bool native{};
    bool native_channel_enabled{};
    bool native_gpfifo_configured{};
    std::map<int,u32> pre_native_gpfifo_entries;
    std::map<int,int> sessions;
    SessionRegistry core;
    SyncpointManager syncpoint_manager;
    unsigned initializations{}, binds{}, enqueues{}, reservations{};
    std::optional<Tegra::NativeSyncpointWait> submitted_wait;
    bool UsesNativeAbi(int) const { return native; }
    bool AdoptPreNativeGpfifo(int fd) {
        const auto allocation = pre_native_gpfifo_entries.find(fd);
        if (allocation == pre_native_gpfifo_entries.end())
            return false;
        if (!NativeEpochCurrent(fd) ||
            !Service::Nvidia::Devices::ValidNativeGpfifoLegacyAllocationCount(allocation->second))
            return false;
        native_gpfifo_configured = true;
        pre_native_gpfifo_entries.erase(allocation);
        return true;
    }
    NvResult Submit(Params& params,int fd) {
        Tegra::Entries entries{};
__ADMISSION__
        submitted_wait=entries.native_syncpoint_wait;
        ++initializations;
        if (native) ++binds;
        ++reservations;
        ++enqueues;
        return NvResult::Success;
    }
};
static_assert(!PlanNativeSubmission(0x400, 0, true));
static_assert(!PlanNativeSubmission(0x101, 1, true));
static_assert(PlanNativeSubmission(0x102, 64, true)->increment_total == 66);
// Exercise native legacy allocation admission with the actual selected
// constexpr owner. An arbitrary non-power-of-two size remains legal.
static_assert(!Service::Nvidia::Devices::ValidNativeGpfifoLegacyAllocationCount(0));
static_assert(Service::Nvidia::Devices::ValidNativeGpfifoLegacyAllocationCount(1));
static_assert(Service::Nvidia::Devices::ValidNativeGpfifoLegacyAllocationCount(7));
static_assert(Service::Nvidia::Devices::ValidNativeGpfifoLegacyAllocationCount(1U << 28));
static_assert(!Service::Nvidia::Devices::ValidNativeGpfifoLegacyAllocationCount((1U << 28) + 1));
static_assert(!Service::Nvidia::Devices::ValidNativeGpfifoLegacyAllocationCount(0xFFFF'FFFFU));
int main() {
    Kernel::KProcess alice{1},bob{2};
    Gpu gpu;
    gpu.native=true;
    gpu.native_channel_enabled=true; // successful GPFIFO allocation / setup-bind
    gpu.sessions[42]=1;
    gpu.core.entries[1]={&alice};
    auto denied=[&](u32 flags,u32 count,NvResult expected) {
        Params p{{flags,{(flags&1U)!=0}},{1,count}};
        assert(gpu.Submit(p,42)==expected);
        assert(gpu.initializations==0 && gpu.binds==0 &&
               gpu.enqueues==0 && gpu.reservations==0);
    };
    denied(0x400,0,NvResult::BadParameter); // unknown native bit
    denied(0x100,65,NvResult::BadParameter); // too many completions
    denied(0x101,1,NvResult::BadParameter);  // waiting while completing
    denied(0xFFFF'FFFFU,0,NvResult::BadParameter);
    // CHANNEL_ENABLE without ALLOC_GPFIFO/SETUP_BIND must not publish a
    // native GPU command or reserve even a zero-entry completion fence.
    denied(0x102,3,NvResult::InvalidState);
    // A GPFIFO successfully allocated before GSV publication is promoted
    // only for the exact FD after native identity/epoch validation.
    Gpu promoted;
    promoted.native=true;
    promoted.native_channel_enabled=false;
    promoted.sessions[42]=1;
    promoted.core.entries[1]={&alice};
    promoted.pre_native_gpfifo_entries[42]=7;
    Params promoted_submit{{0x102},{1,3}};
    assert(promoted.Submit(promoted_submit,42)==NvResult::Success);
    assert(promoted.native_gpfifo_configured &&
           promoted.native_channel_enabled &&
           promoted.pre_native_gpfifo_entries.empty() &&
           promoted.initializations==1 && promoted.binds==1 &&
           promoted.reservations==1 && promoted.enqueues==1);
    gpu.native_gpfifo_configured=true; // actual successful allocation
    gpu.epoch_current=false;
    denied(0x102,3,NvResult::InvalidState);
    gpu.epoch_current=true;
    gpu.as->lease->store(false);
    denied(0x102,3,NvResult::InvalidState);
    gpu.as->lease->store(true);
    gpu.channel_state->address_space_owner.reset();
    denied(0x102,3,NvResult::InvalidState);
    gpu.channel_state->address_space_owner=gpu.as;
    gpu.sessions[77]=2;
    gpu.core.entries[2]={&bob};
    denied(0x102,3,NvResult::InvalidState); // other FD foreign process
    gpu.sessions[77]=1;                    // other FD same process allowed
    denied(0x102,65,NvResult::BadParameter);
    gpu.core.entries.erase(1);
    denied(0x102,3,NvResult::InvalidState); // retired session
    gpu.core.entries[1]={&alice};
    gpu.native_channel_enabled=false;
    denied(0x102,3,NvResult::InvalidState); // disabled native channel fails closed
    gpu.native_channel_enabled=true;
    // Allocation failure and invalid reservation must precede publication.
    gpu.syncpoint_manager.fail=true;
    denied(0x1,7,NvResult::InsufficientMemory);
    gpu.syncpoint_manager.fail=false;
    Params invalid_syncpoint{{0x1,{true}},{99,7}};
    assert(gpu.Submit(invalid_syncpoint,42)==NvResult::BadParameter);
    assert(gpu.initializations==0 && gpu.binds==0 &&
           gpu.enqueues==0 && gpu.reservations==0);
    Params valid{{0x102},{1,64}};
    assert(gpu.Submit(valid,42)==NvResult::Success);
    assert(gpu.initializations==1 && gpu.binds==1 &&
           gpu.reservations==1 && gpu.enqueues==1);
    const auto plan=PlanNativeSubmission(valid.flags.raw,valid.fence.value,true);
    assert(plan && plan->increment_total==66 && plan->completion_count==64);
    // An unsatisfied wait is admitted as host-only metadata, not a guest command.
    Params ready{{0x1,{true}},{1,7}};
    assert(gpu.Submit(ready,42)==NvResult::Success);
    assert(gpu.submitted_wait && gpu.submitted_wait->id==1 &&
           gpu.submitted_wait->threshold==7 && gpu.submitted_wait->lease==gpu.syncpoint_manager.lease);
    assert(gpu.initializations==2 && gpu.binds==2 &&
           gpu.reservations==2 && gpu.enqueues==2);
    Gpu maxwell;
    maxwell.native=false;
    Params legacy{{0x400},{1,65}};
    assert(maxwell.Submit(legacy,42)==NvResult::Success);
    assert(maxwell.initializations==1 && maxwell.binds==0 &&
           maxwell.reservations==1 && maxwell.enqueues==1);
    std::puts("P2_7_GPFIFO_PREINIT_NATIVE_REJECTION_PASS flags=4 foreign_fd=1 "
              "retired_fd=1 max_completion=64 ns1_unchanged=1 native_wait_queued=1 bad_syncpoint=1 lease_oom=1 channel_disable=1 unallocated_submit=1");
}
'''.replace("__ADMISSION__", admission)
includes = ROOT / "vendor/encore-active/eden/src"
assert (includes/"core/hle/service/nvdrv/devices/native_gpu_submission.h").is_file()
env = os.environ.copy()
sdk = Path("/Library/Developer/CommandLineTools/SDKs/MacOSX15.4.sdk")
if sdk.is_dir():
    env["SDKROOT"] = str(sdk)
with tempfile.TemporaryDirectory(prefix="encore-native-preinit-") as temp:
    source = Path(temp)/"native_preinit.cpp"
    source.write_text(cpp)
    for compiler in ("clang++", "g++"):
        binary = shutil.which(compiler)
        assert binary
        for opt in ("-O0","-O2"):
            output=Path(temp)/("test-"+compiler.replace("+","p")+opt)
            proc=subprocess.run([
                binary,"-std=c++20",opt,"-Wall","-Wextra","-Werror",
                "-fsanitize=undefined","-fno-sanitize-recover=all",
                "-I",str(includes),str(source),"-o",str(output),
            ],text=True,capture_output=True,env=env,timeout=80)
            assert proc.returncode==0, (compiler,opt,proc.stderr[-5000:])
            result=subprocess.run([str(output)],text=True,capture_output=True,
                                  env=env,timeout=30)
            assert result.returncode==0,(compiler,opt,result.stderr[-4000:])
            print(compiler,opt,result.stdout.strip(),flush=True)
print("P2_7_GPFIFO_PREFLIGHT_HOST_ALL_PASS",flush=True)

# Execute the production lease retirement and pusher wait code, not a copy
# of the predicate. Host and guest counters deliberately diverge.
sync_src=(ROOT/"vendor/encore-active/eden/src/core/hle/service/nvdrv/core/syncpoint_manager.cpp").read_text()
lease_code=sync_src[ sync_src.index("void SyncpointManager::FreeSyncpoint("):sync_src.index("bool SyncpointManager::IsSyncpointAllocated(")]
dma_src=(ROOT/"vendor/encore-active/eden/src/video_core/dma_pusher.cpp").read_text()
# The wait and lease replay owner is shared by Linux and PS5.
resume_code=dma_src[dma_src.index("bool DmaPusher::ResumeNativeInterlistFence() {"):dma_src.index("\nvoid DmaPusher::DispatchCalls()")]
assert "Native GPU acquire unavailable on host" not in dma_src
assert "#else" not in resume_code
assert "if (!ResumeNativeAcquire())" in dma_src
wait_cpp=r'''
#include <atomic>
#include <cassert>
#include <cstdint>
#include <memory>
#include <mutex>
#include <optional>
#include <queue>
#include <stdexcept>
#include <functional>
#include <array>
#include <exception>
using u32=std::uint32_t;
#define ASSERT(x) assert(x)
struct SyncpointManager {
    static constexpr unsigned SyncpointCount=192;
    struct Info {bool reserved{}; std::shared_ptr<std::atomic<bool>> native_wait_lease;};
    std::array<Info,SyncpointCount> syncpoints{};
    std::mutex reservation_lock;
    struct Host {
        std::array<bool,192> live{};
        Host& GetSyncpointManager(){return *this;}
        void SetNativeShimReservation(u32 id,bool reserved){live.at(id)=reserved;}
    } host1x;
    void FreeSyncpoint(u32 id);
    std::shared_ptr<const std::atomic<bool>> CaptureNativeSyncpointLease(u32 id);
};
__LEASE__
struct Counter {
    u32 host{},guest{};
    unsigned reads{};
    std::function<void()> on_read;
    u32 GetHostSyncpointValue(u32 id) {assert(id==1); ++reads; if(on_read) on_read(); return host;}
};
struct Host {Counter counter; Counter& GetSyncpointManager(){return counter;}};
struct System {
    Host h;
    bool powered=true, shutting_down=false;
    Host& Host1x(){return h;}
    bool IsPoweredOn() const {return powered;}
    bool IsShuttingDown() const {return shutting_down;}
};
namespace Eden {
std::exception_ptr failure;
std::exception_ptr PeekGpuFailure(){return failure;}
}
struct Channel {};
namespace Service::Nvidia::Devices {
struct NativeGpuChannelRegistry {
    static NativeGpuChannelRegistry& Instance(){static NativeGpuChannelRegistry r;return r;}
    bool IsNative(Channel*){return true;}
};
}
struct Rasterizer {
    unsigned polls{};
    std::function<void()> on_poll;
    void ReleaseFences(bool force){assert(!force);++polls;if(on_poll)on_poll();}
};
struct DmaPusher;
struct Puller {
    bool ready=true;
    unsigned calls{};
    std::function<void()> on_resume;
    bool ResumeNativeAcquire(DmaPusher&){++calls;if(on_resume)on_resume();return ready;}
};
struct Wait {u32 id,threshold;std::shared_ptr<const std::atomic<bool>> lease;};
struct List {
    std::optional<Wait> native_syncpoint_wait;
    std::shared_ptr<const std::atomic<bool>> native_submission_lease{};
};
struct DmaPusher {
    Puller puller;std::queue<List> dma_pushbuffer;Channel channel_state;
    System system;Rasterizer raster;Rasterizer* rasterizer=&raster;
    unsigned cpu_unknown_resolutions{};
    struct NativeInterlistFenceState {std::atomic<bool> complete{false};};
    std::shared_ptr<NativeInterlistFenceState> native_interlist_fence;
    bool signal_sync{};
    bool ResumeNativeInterlistFence();
    bool ResumeNativeAcquire();
    void NoteNativeAcquireResolved(bool gpu_produced) {
        assert(!gpu_produced);
        ++cpu_unknown_resolutions;
    }
    [[noreturn]] void FailNativeSubmission(const char* reason) { throw std::runtime_error(reason); }
};
__RESUME__
int main(){
    SyncpointManager m;
    assert(!m.CaptureNativeSyncpointLease(0));
    assert(!m.CaptureNativeSyncpointLease(1));
    m.syncpoints[1].reserved=true;
    auto old=m.CaptureNativeSyncpointLease(1);
    assert(old && old==m.CaptureNativeSyncpointLease(1));
    DmaPusher d;
    d.dma_pushbuffer.push({Wait{1,7,old}});
    d.system.h.counter.guest=99; d.system.h.counter.host=6;
    auto fence=std::make_shared<DmaPusher::NativeInterlistFenceState>();
    d.native_interlist_fence=fence;
    d.signal_sync=true;
    assert(!d.ResumeNativeAcquire() && d.raster.polls==0);
    d.system.shutting_down=true;
    assert(!d.ResumeNativeAcquire() && d.signal_sync);
    d.system.shutting_down=false;
    Eden::failure=std::make_exception_ptr(std::runtime_error("controlled failure"));
    bool failed=false;
    try {d.ResumeNativeAcquire();} catch(const std::runtime_error&){failed=true;}
    assert(failed && d.native_interlist_fence==fence && d.raster.polls==0);
    Eden::failure=nullptr;
    fence->complete.store(true,std::memory_order_release);
    assert(!d.ResumeNativeAcquire() && d.raster.polls==1);
    assert(!d.native_interlist_fence && !d.signal_sync);
    d.puller.ready=false;
    assert(!d.ResumeNativeAcquire() && d.raster.polls==1);
    d.puller.ready=true;d.system.h.counter.host=7;
    assert(d.ResumeNativeAcquire() && d.raster.polls==2);
    assert(d.cpu_unknown_resolutions==1);
    assert(d.ResumeNativeAcquire() && d.raster.polls==2);
    assert(d.cpu_unknown_resolutions==1);
    d.dma_pushbuffer.pop();
    d.dma_pushbuffer.push({Wait{1,0,old}});
    d.system.h.counter.host=0xffffffffu;
    assert(!d.ResumeNativeAcquire());
    d.system.h.counter.host=0;
    assert(d.ResumeNativeAcquire());
    assert(d.cpu_unknown_resolutions==2);
    d.dma_pushbuffer.pop();
    d.dma_pushbuffer.push({Wait{1,9,old}});
    m.FreeSyncpoint(1); m.syncpoints[1].reserved=true;
    auto fresh=m.CaptureNativeSyncpointLease(1);
    assert(fresh && fresh!=old && !old->load() && fresh->load());
    try {d.ResumeNativeAcquire();assert(false);} catch(const std::runtime_error&){}
    d.dma_pushbuffer.pop();
    d.dma_pushbuffer.push({Wait{1,9,fresh}});
    d.system.h.counter.host=9;
    d.system.h.counter.on_read=[&]{m.FreeSyncpoint(1);};
    try {d.ResumeNativeAcquire();assert(false);} catch(const std::runtime_error&){}
    assert(d.cpu_unknown_resolutions==2);
    // Exercise the scheduler's direct replay entry, without calling Step.
    auto rejected=[](DmaPusher& pusher) {
        try {pusher.ResumeNativeAcquire();}
        catch(const std::runtime_error&){return true;}
        return false;
    };
    for(int stage=0;stage<4;++stage) {
        DmaPusher pusher;
        auto as=std::make_shared<std::atomic_bool>(true);
        auto reservation=std::make_shared<std::atomic_bool>(true);
        pusher.dma_pushbuffer.push({Wait{1,7,reservation},as});
        pusher.system.h.counter.host=7;
        if(stage==0)as->store(false);
        if(stage==1)pusher.puller.on_resume=[&]{as->store(false);};
        if(stage==2)pusher.raster.on_poll=[&]{as->store(false);};
        if(stage==3)pusher.system.h.counter.on_read=[&]{as->store(false);};
        assert(rejected(pusher));
        assert(pusher.dma_pushbuffer.front().native_syncpoint_wait);
        assert(pusher.cpu_unknown_resolutions==0);
        assert(pusher.puller.calls==static_cast<unsigned>(stage>=1));
        assert(pusher.raster.polls==static_cast<unsigned>(stage>=2));
        assert(pusher.system.h.counter.reads==static_cast<unsigned>(stage>=3));
    }
    {
        DmaPusher pusher;
        auto as=std::make_shared<std::atomic_bool>(false);
        pusher.dma_pushbuffer.push({{},as});
        auto fence=std::make_shared<DmaPusher::NativeInterlistFenceState>();
        fence->complete=true;
        pusher.native_interlist_fence=fence;
        pusher.signal_sync=true;
        assert(rejected(pusher));
        assert(pusher.native_interlist_fence==fence && pusher.signal_sync && pusher.puller.calls==0);
    }
    {
        DmaPusher pusher;
        pusher.system.shutting_down=true;
        assert(!pusher.ResumeNativeAcquire() && pusher.puller.calls==0);
        pusher.system.shutting_down=false;
        pusher.system.powered=false;
        assert(!pusher.ResumeNativeAcquire() && pusher.puller.calls==0);
    }
    {
        DmaPusher pusher;
        auto as=std::make_shared<std::atomic_bool>(true);
        auto reservation=std::make_shared<std::atomic_bool>(true);
        pusher.dma_pushbuffer.push({Wait{1,7,reservation},as});
        pusher.system.h.counter.host=6;
        assert(!pusher.ResumeNativeAcquire());
        pusher.system.h.counter.host=7;
        assert(pusher.ResumeNativeAcquire());
        assert(!pusher.dma_pushbuffer.front().native_syncpoint_wait && pusher.cpu_unknown_resolutions==1);
    }
    return 0;
}
'''.replace("__LEASE__",lease_code).replace("__RESUME__",resume_code)
with tempfile.TemporaryDirectory(prefix="encore-native-wait-") as temp:
    source=Path(temp)/"wait.cpp"
    source.write_text(wait_cpp)
    for compiler in ("clang++","g++"):
        for opt in ("-O0","-O2"):
            output=Path(temp)/"wait"
            subprocess.run([compiler,"-std=c++20",opt,"-Wall","-Wextra","-Werror","-fsanitize=undefined","-fno-sanitize-recover=all",str(source),"-o",str(output)],check=True,env=env,timeout=80)
            subprocess.run([str(output)],check=True,env=env,timeout=30)
            print(compiler,opt,"NATIVE_GPFIFO_HOST_FENCE_LEASE_PASS",flush=True)


# Compile the actual NVDRV reservation-aware methods. The underlying mutex
# is real; record each attempted acquisition to avoid timing-based tests.
reservation_body=sync_src[sync_src.index("bool SyncpointManager::HasSyncpointExpired"):
                          sync_src.index("\n} // namespace Service::Nvidia::NvCore")]
reservation_cpp=r'''
#include <array>
#include <atomic>
#include <cassert>
#include <cstdint>
#include <functional>
#include <mutex>
#include <thread>
#include <vector>
using u32=std::uint32_t;
using s32=std::int32_t;
#define ASSERT(x) ((void)(x))
#define Service_NVDRV 0
template<class... T> void LOG_WARNING(T&&...){}
struct NvFence { s32 id{};u32 value{}; };
// Real mutex with a deterministic observation of acquisition, before blocking.
struct ObservedMutex {
    std::mutex inner;
    std::atomic<unsigned> attempts{0};
    void lock(){attempts.fetch_add(1);inner.lock();}
    void unlock(){inner.unlock();}
};
struct Host {
    std::array<std::atomic<u32>,192> guest{},host{};
    std::function<void(char)> action;
    Host& GetSyncpointManager(){return *this;}
    const Host& GetSyncpointManager()const{return *this;}
    u32 GetHostSyncpointValue(u32 id)const{return host.at(id).load();}
    u32 GetGuestSyncpointValue(u32 id){return guest.at(id).load();}
    void IncrementGuest(u32 id){++guest.at(id);if(action)action('G');}
    void IncrementHost(u32 id){++host.at(id);if(action)action('H');}
};
struct SyncpointManager {
    struct SyncpointInfo {std::atomic<u32> counter_min{},counter_max{};bool interface_managed{},reserved{};};
    std::array<SyncpointInfo,192> syncpoints{};
    mutable ObservedMutex reservation_lock;
    Host host1x;
    bool HasSyncpointExpired(u32,u32)const;
    bool IsSyncpointRetired(u32,u32)const;
    u32 IncrementSyncpointMaxExt(u32,u32);
    u32 ReadSyncpointMinValue(u32);
    u32 UpdateMin(u32);
    u32 CompleteSyncpoint(u32);
    NvFence GetSyncpointFence(u32);
};
''' + reservation_body + r'''
int main(){
    SyncpointManager m;
    auto& s=m.syncpoints[1];
    s.reserved=true;s.counter_min=7;s.counter_max=9;
    m.host1x.host[1]=7;m.host1x.guest[1]=8;
    auto blocked=[&](auto operation){
        std::atomic_bool finished{false};
        m.reservation_lock.lock();
        const unsigned before=m.reservation_lock.attempts.load();
        std::thread t([&]{operation();finished=true;});
        while(m.reservation_lock.attempts.load()==before && !finished.load())std::this_thread::yield();
        const bool bypass=finished.load()||m.reservation_lock.attempts.load()==before;
        m.reservation_lock.unlock();t.join();assert(!bypass);
    };
    blocked([&]{assert(!m.HasSyncpointExpired(1,8));});
    blocked([&]{assert(!m.IsSyncpointRetired(1,8));});
    blocked([&]{assert(m.IncrementSyncpointMaxExt(1,1)==10);});
    blocked([&]{assert(m.ReadSyncpointMinValue(1)==7);});
    blocked([&]{assert(m.UpdateMin(1)==7);});
    blocked([&]{assert(m.GetSyncpointFence(1).value==10);});
    std::vector<char> order;
    m.host1x.action=[&](char c){order.push_back(c);assert(m.GetSyncpointFence(1).value==10);};
    blocked([&]{assert(m.CompleteSyncpoint(1)==10);});
    assert((order==std::vector<char>{'G','G','H','H','H'}));
    blocked([&]{assert(m.IsSyncpointRetired(1,10));});
    s.reserved=false;
    assert(!m.IsSyncpointRetired(1,10));
    assert(m.GetSyncpointFence(1).id==0);assert(!m.HasSyncpointExpired(1,8));
    assert(m.IncrementSyncpointMaxExt(1,1)==0);assert(m.ReadSyncpointMinValue(1)==0);
    assert(m.UpdateMin(1)==0);assert(m.CompleteSyncpoint(1)==0);
    assert(s.counter_max==10&&s.counter_min==10);
    s.reserved=true;s.interface_managed=true;
    s.counter_min=0;s.counter_max=1;assert(m.HasSyncpointExpired(1,0xffffffffU));
    s.interface_managed=false;s.counter_min=0xfffffffeU;s.counter_max=1;
    assert(!m.HasSyncpointExpired(1,0));assert(m.HasSyncpointExpired(1,0xfffffffeU));
    s.counter_max=100000;s.counter_min=0;m.host1x.host[1]=0;m.host1x.guest[1]=0;
    m.host1x.action=nullptr;assert(m.CompleteSyncpoint(1)==0);
    assert(m.host1x.host[1]==0&&m.host1x.guest[1]==0);
}
'''
with tempfile.TemporaryDirectory(prefix="encore-native-reservation-") as temp:
    source=Path(temp)/"reservation.cpp"
    source.write_text(reservation_cpp)
    for compiler in ("clang++","g++"):
        for opt in ("-O0","-O2"):
            output=Path(temp)/"reservation"
            subprocess.run([compiler,"-std=c++20",opt,"-Wall","-Wextra","-Werror",
                            "-pthread","-fsanitize=undefined","-fno-sanitize-recover=all",
                            str(source),"-o",str(output)],check=True,env=env,timeout=80)
            subprocess.run([str(output)],check=True,env=env,timeout=30)
            print(compiler,opt,"NATIVE_SYNCPOINT_RESERVATION_PASS",flush=True)
