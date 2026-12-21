#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""F05: native nvdisp -> GPU::Impl -> Host1x syncpoint composite replay.

Compile the actual nvdisp::Composite/WaitForComposite, GPU::Impl
RequestComposite/WaitForComposite, and SyncpointManager RegisterAction /
IncrementGuest / Increment C++ bodies together. External GPU scheduler,
Vulkan renderer, driver nvmap and timing are explicitly mocked.
No emulator game/SDK, scanout, GPU completion or FC27 performance proof.
"""
from pathlib import Path
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
NV = (ROOT/"vendor/encore-active/eden/src/core/hle/service/nvdrv/devices/nvdisp_disp0.cpp").read_text()
GPU = (ROOT/"vendor/encore-active/eden/src/video_core/gpu_vulkan.cpp").read_text()
NATIVE_GPU = (ROOT/"vendor/encore-active/eden/src/video_core/gpu_gl_native.cpp").read_text()
CMAKE = (ROOT/"headless/CMakeLists.txt").read_text()
assert 'set(EDEN_MAINTAINED_G21_GPU "${EDEN_G21_GPU_ROOT}/gpu_gl_native.cpp")' in CMAKE
SYNC = (ROOT/"vendor/encore-active/eden/src/video_core/host1x/syncpoint_manager.cpp").read_text()
SYNC_HDR = (ROOT/"vendor/encore-active/eden/src/video_core/host1x/syncpoint_manager.h").read_text()
DUE = (ROOT/"vendor/encore-active/eden/src/video_core/due_composites.h").read_text()
FAST = (ROOT/".github/workflows/encore-core-fast-gate.yml").read_text()
FULL = (ROOT/".github/workflows/encore-core-preflight.yml").read_text()
NAME = "python3 -B tools/check-native-gpu-composite-syncpoint-host.py"
assert NAME in FAST and NAME in FULL

def extract(text, signature):
    assert text.count(signature) == 1, ("source drift", signature)
    start = text.index(signature)
    brace = text.index("{", start)
    depth = 0
    for end in range(brace, len(text)):
        if text[end] == "{":
            depth += 1
        elif text[end] == "}":
            depth -= 1
            if depth == 0:
                return text[start:end+1]
    raise AssertionError(("unbalanced source", signature))

nv_methods = "\n".join(extract(NV, marker) for marker in (
    "void nvdisp_disp0::Composite(",
    "void nvdisp_disp0::WaitForComposite(",
))
gpu_methods = "\n".join(extract(GPU, marker) for marker in (
    "    void CompositeOnOwner(",
    "    void RequestComposite(",
    "    bool TryWaitForComposite()",
    "    void WaitForComposite(",
))
native_guest_struct_begin = NATIVE_GPU.index("    struct GuestCompositeAction {")
native_guest_struct_end = NATIVE_GPU.index(
    "    void PruneCompletedCompositeGuestActions()", native_guest_struct_begin)
native_guest_struct = NATIVE_GPU[native_guest_struct_begin:native_guest_struct_end]
native_methods = "\n".join([
    extract(NATIVE_GPU, "    void CompositeOnOwner("),
    native_guest_struct,
    extract(NATIVE_GPU, "    void PruneCompletedCompositeGuestActions()"),
    extract(NATIVE_GPU, "    void CancelCompositeGuestActions()"),
    extract(NATIVE_GPU, "    void TrackCompositeGuestAction("),
    extract(NATIVE_GPU, "    void RequestComposite("),
    extract(NATIVE_GPU, "    bool TryWaitForComposite()"),
    extract(NATIVE_GPU, "    void WaitForComposite("),
])
assert "renderer->Composite(composite_layers);" not in native_methods
assert "VideoCommon::GPUThread::IsWorkerThread()" in native_methods
assert "sync.DeregisterGuestAction(action.syncpoint, action.handle)" in native_methods
assert "using ActionHandle = u64;" in SYNC_HDR
assert "static constexpr size_t NUM_MAX_SYNCPOINTS = 192;" in SYNC_HDR
# The source-extracted NV display owner must reject an impossible Host1x
# fence before RegisterGuestAction: the bad layer is dropped before it can
# strand the VI2 compositor.
assert "Tegra::Host1x::SyncpointManager::NUM_MAX_SYNCPOINTS" in nv_methods
assert "num_fences > acquire.fences.size()" in nv_methods
assert nv_methods.index("if (invalid_fence)") < nv_methods.index(
    "output_layers.emplace_back(")
assert "output_fences.resize(first_fence);" in nv_methods
# NvMap handle invalidation must never turn a missing SMMU mapping into a
# black zero-address GPU composite, even when the acquire fence is valid.
assert "const auto handle = nvmap.GetHandle(layer.buffer_handle);" in nv_methods
assert "std::scoped_lock lock{handle->mutex};" in nv_methods
assert "handle->allocated && !handle->native_retired" in nv_methods
assert "handle->pins > 0" in nv_methods
assert "layer.offset < handle->size" in nv_methods
assert "std::numeric_limits<u64>::max() - layer.offset" in nv_methods
assert nv_methods.index("if (!buffer_address)") < nv_methods.index(
    "output_layers.emplace_back(")
assert ".address = buffer_address," in nv_methods
assert "struct DueActions" in SYNC_HDR and "action_done_cv" in SYNC_HDR
assert "due->pending.splice(" in SYNC
assert "due->running = due->pending.front().id;" in SYNC
assert "due_actions.push_back(*due);" in SYNC
assert "due_actions.erase(due_actions.iterator_to(*due));" in SYNC
assert "action_done_cv.notify_all();" in SYNC
assert SYNC.index("due.emplace();") < SYNC.index("syncpoint.fetch_add(")
assert SYNC.index("wait_cv.notify_all();") < SYNC.index("due->pending.splice(")

sync_methods = "\n".join(extract(SYNC, marker) for marker in (
    "SyncpointManager::ActionHandle SyncpointManager::RegisterAction(",
    "void SyncpointManager::DeregisterAction(",
    "void SyncpointManager::DeregisterGuestAction(",
    "void SyncpointManager::IncrementGuest(u32 id) {",
    "void SyncpointManager::Increment(",
))
assert "system.GPU().RequestComposite(std::move(output_layers), std::move(output_fences));" in nv_methods
assert "const u64 registration_fence = RequestSyncOperation(" in gpu_methods
assert "pending_composite_completion = submitted;" in gpu_methods
assert "pending_composite_fence = registration_fence;" in gpu_methods
assert "submitted->store(true, std::memory_order_release);" in gpu_methods
assert "syncpoint_manager.RegisterGuestAction(" in gpu_methods
assert "due_composites.Reached(" in gpu_methods
assert "renderer->Composite(ready);" in gpu_methods
assert "VideoCommon::GPUThread::IsWorkerThread()" in gpu_methods
assert "gpu_thread.TickGPU(true);" in gpu_methods
assert "WaitForSyncOperation(fence);" in gpu_methods
assert "action();" in sync_methods and "due->pending.splice(" in sync_methods

cpp = r"""
#include <algorithm>
#include <array>
#include <atomic>
#include <cassert>
#include <condition_variable>
#include <cstddef>
#include <cstdint>
#include <cstdio>
#include <deque>
#include <functional>
#include <list>
#include <limits>
#include <memory>
#include <mutex>
#include <optional>
#include <span>
#include <thread>
#include <utility>
#include <vector>
using u32 = std::uint32_t;
using u64 = std::uint64_t;
#define LOG_ERROR(...) ((void)0)
namespace Common {
template<class T> struct IntrusiveListBaseNode {};
template<class T> struct IntrusiveListBaseTraits {
  class ListType {
    std::array<T*,64> items{};
    std::size_t count{};
  public:
    struct iterator {
      ListType* owner{}; std::size_t index{};
      T& operator*() const { return *owner->items[index]; }
      T* operator->() const { return owner->items[index]; }
      iterator& operator++(){ ++index; return *this; }
      bool operator==(const iterator& rhs) const { return owner==rhs.owner && index==rhs.index; }
      bool operator!=(const iterator& rhs) const { return !(*this==rhs); }
    };
    iterator begin(){ return {this,0}; } iterator end(){ return {this,count}; }
    void push_back(T& value){ assert(count<items.size()); items[count++]=&value; }
    iterator iterator_to(T& value){
      for(std::size_t i=0;i<count;++i) if(items[i]==&value) return {this,i};
      assert(false); return end();
    }
    iterator erase(iterator pos){
      for(std::size_t i=pos.index+1;i<count;++i) items[i-1]=items[i];
      --count; return {this,pos.index};
    }
  };
};
}
namespace detail {
template<class F> struct ScopeGuard {
    F f; explicit ScopeGuard(F x):f(std::move(x)){} ~ScopeGuard(){f();}
};
struct ScopeGuardOnExit {};
template<class F> ScopeGuard<F> operator+(ScopeGuardOnExit,F&& f){
    return ScopeGuard<F>{std::forward<F>(f)};
}
}
#define TEST_CONCAT_INNER(a,b) a##b
#define TEST_CONCAT(a,b) TEST_CONCAT_INNER(a,b)
#define SCOPE_EXIT auto TEST_CONCAT(scope_exit_,__LINE__)=detail::ScopeGuardOnExit{} + [&]()
namespace Service::Nvidia {
struct NvFence { int id{-1}; u32 value{}; };
}
namespace Tegra {
enum class BlendMode { Opaque };
struct FramebufferConfig {
    u64 address{};
    // Match the native framebuffer ABI: device offset and dimensions are u32.
    std::uint32_t offset{},width{},height{},stride{};
    int pixel_format{};
    int transform_flags{},crop_rect{};
    BlendMode blending{};
    bool native_tiling{};
    std::uint32_t layer_stack_mask{};
};
namespace Host1x {
class SyncpointManager {
public:
    static constexpr size_t NUM_MAX_SYNCPOINTS = 192;
    struct RegisteredAction {
        u32 expected_value{};
        u64 id{};
        std::function<void()> action;
        u64 native_target{};
        bool native_wide{};
        RegisteredAction(u32 v,u64 id_,std::function<void()>&& a)
            : expected_value(v),id(id_),action(std::move(a)) {}
    };
    using ActionHandle=u64;
    using GuestMirror=std::function<void(u32,u64)>;
    static constexpr bool IsNativeGuestActionReady(u64 current,u64 target,bool wide) {
        return wide ? current >= target
                    : ((static_cast<u32>(current) - static_cast<u32>(target)) & 0x80000000U) == 0;
    }
    static constexpr bool IsWrappingGuestActionReady(u32 current,u32 target) {
        return ((current - target) & 0x80000000U) == 0;
    }
    template<typename Func>
    ActionHandle RegisterGuestAction(u32 id,u32 expected,Func&& action) {
        if (id>=NUM_MAX_SYNCPOINTS) {
            LOG_ERROR(HW_GPU, "Ignoring guest action on invalid syncpoint {:#x}", id);
            action();
            return {};
        }
        return RegisterAction(syncpoints_guest[id],guest_action_storage[id],
                              expected,std::move(action));
    }
    ActionHandle RegisterAction(std::atomic<u32>&,std::list<RegisteredAction>&,
                                u32,std::function<void()>&&);
    void IncrementGuest(u32);
    void DeregisterAction(std::list<RegisteredAction>&, const ActionHandle&);
    void DeregisterGuestAction(u32 id, const ActionHandle& handle);
    size_t PendingGuestActions(u32 id) const { return guest_action_storage.at(id).size(); }
private:
    void Increment(std::atomic<u32>&,std::condition_variable&,
                   std::list<RegisteredAction>&,std::optional<u32> = std::nullopt,
                   std::list<RegisteredAction>* = nullptr,
                   const std::function<void()>& = {});
    struct DueActions : Common::IntrusiveListBaseNode<DueActions> {
        std::list<RegisteredAction> pending;
        ActionHandle running{};
        std::thread::id thread{std::this_thread::get_id()};
    };
    std::array<std::atomic<u32>,NUM_MAX_SYNCPOINTS> syncpoints_guest{};
    std::array<std::atomic<u64>,NUM_MAX_SYNCPOINTS> native_guest_counts{};
    std::array<std::list<RegisteredAction>,NUM_MAX_SYNCPOINTS> native_guest_actions;
    std::array<std::list<RegisteredAction>,NUM_MAX_SYNCPOINTS> wrapping_guest_actions;
    std::array<std::list<RegisteredAction>,NUM_MAX_SYNCPOINTS> guest_action_storage;
    std::mutex guard;
    u64 last_action_id{};
    GuestMirror guest_mirror;
    Common::IntrusiveListBaseTraits<DueActions>::ListType due_actions;
    std::condition_variable wait_guest_cv;
    std::condition_variable action_done_cv;
};
__SYNC_METHODS__
struct Host1x {
    SyncpointManager manager;
    SyncpointManager& GetSyncpointManager() {return manager;}
};
} // namespace Host1x
struct Renderer {
    std::vector<std::vector<u64>> deliveries;
    std::atomic_bool gpu_retired{true};
    bool IsCompositeGpuComplete() const {
        return gpu_retired.load(std::memory_order_acquire);
    }
    void Composite(std::span<const FramebufferConfig> layers) {
        // Only the GPU owner may render. Syncpoint publishers never own it.
        assert(VideoCommon::GPUThread::IsWorkerThread());
        std::vector<u64> ids;
        for (const auto& layer:layers) {
            assert(layer.native_tiling);
            ids.push_back(layer.address);
        }
        deliveries.push_back(std::move(ids));
    }
};
class GPU;
} // namespace Tegra
namespace Core {
struct PerfStats {
    unsigned ended{},begun{};
    void EndSystemFrame(){++ended;}
    void BeginSystemFrame(){++begun;}
};
struct SpeedLimiter {
    unsigned calls{};
    void DoSpeedLimiting(u64){++calls;}
};
struct CoreTiming {
    u64 GetGlobalTimeUs(){return 0;}
};
struct System {
    Tegra::GPU* gpu{};
    Tegra::Host1x::Host1x host;
    PerfStats perf;
    SpeedLimiter limiter;
    CoreTiming timing;
    Tegra::GPU& GPU();
    Tegra::Host1x::Host1x& Host1x(){return host;}
    PerfStats& GetPerfStats(){return perf;}
    SpeedLimiter& SpeedLimiter(){return limiter;}
    CoreTiming& CoreTiming(){return timing;}
};
} // namespace Core
namespace Tegra {
class GPU {
public:
    struct Impl {
        Core::System& system;
        Renderer* renderer{};
        bool is_async{true};
        std::atomic_bool shutting_down{};
        u64 pending_composite_fence{};
        std::shared_ptr<std::atomic_bool> pending_composite_completion{};
        u64 last_sync_fence{};
        u64 signaled_sync_fence{};
        unsigned wait_calls{},tick_calls{};
        std::deque<std::function<void()>> operations;
        std::deque<size_t> free_swap_counters;
        std::deque<size_t> request_swap_counters;
        std::mutex request_swap_mutex;
        VideoCommon::DueComposites due_composites;
        struct Scheduler {
            Impl* impl{};
            // Ticking queues work, but does not execute it on the signaler.
            void TickGPU(bool){++impl->tick_calls;}
        } gpu_thread{this};
        explicit Impl(Core::System& s,Renderer& r):system(s),renderer(&r){}
        template<class F> u64 RequestSyncOperation(F&& f) {
            operations.emplace_back(std::forward<F>(f));
            return ++last_sync_fence;
        }
        void Drain() {
            assert(!VideoCommon::GPUThread::IsWorkerThread());
            VideoCommon::GPUThread::owner_thread = true;
            while(!operations.empty()){
                auto fn=std::move(operations.front());
                operations.pop_front();
                fn();
                ++signaled_sync_fence;
            }
            VideoCommon::GPUThread::owner_thread = false;
        }
        u64 CurrentSyncRequestFence() const {
            return signaled_sync_fence;
        }
        void WaitForSyncOperation(u64 fence){
            ++wait_calls;
            assert(signaled_sync_fence>=fence);
        }
__GPU_METHODS__
__GPU_FIELDS__
    };
    Impl impl;
    explicit GPU(Core::System& s,Renderer& r):impl(s,r){}
    void RequestComposite(std::vector<FramebufferConfig>&& layers,
                          std::vector<Service::Nvidia::NvFence>&& fences) {
        impl.RequestComposite(std::move(layers),std::move(fences));
    }
    void WaitForComposite(){impl.WaitForComposite();}
};
} // namespace Tegra
Tegra::GPU& Core::System::GPU(){assert(gpu);return *gpu;}
namespace Common::ADPF {
inline unsigned reports=0;
void ReportFrameInterval(){++reports;}
}
namespace Service::Nvnflinger {
struct Fence {
    size_t num_fences{};
    std::array<Nvidia::NvFence,4> fences{};
};
struct HwcLayer {
    int buffer_handle{};
    std::uint32_t offset{},width{},height{},stride{}; // Actual HwcLayer unsigned layout.
    int format{};
    int transform{},crop_rect{},blending{};
    std::uint32_t layer_stack_mask{};
    Fence acquire_fence{};
};
}
namespace Kernel { class KProcess {}; }
namespace Service::Nvidia::NvCore {
struct SessionId { std::size_t id{}; };
struct Session { Kernel::KProcess* process{}; };
struct Container {
    Kernel::KProcess process;
    Session session{&process};
    Session* GetSession(SessionId id){return id.id==1?&session:nullptr;}
};
}
namespace Service::Nvidia::Devices {
class NativeGpuProcessRegistry {
public:
    static NativeGpuProcessRegistry& Instance(){static NativeGpuProcessRegistry r;return r;}
    bool Contains(const Kernel::KProcess* process) const {return process!=nullptr;}
};
Tegra::BlendMode ConvertBlending(int){return Tegra::BlendMode::Opaque;}
struct NvMap {
    struct Handle {
        std::mutex mutex;
        NvCore::SessionId session_id{1};
        bool allocated{true};
        bool native_retired{};
        std::int64_t pins{1};
        u64 size{4096};
        u64 d_address{};
    };
    std::shared_ptr<Handle> GetHandle(int id) {
        if (id < 0 || id == 1903) return {};
        auto result = std::make_shared<Handle>();
        result->allocated = id != 1900;
        result->native_retired = id == 1901;
        result->pins = id == 1904 ? 0 : 1;
        result->d_address = id == 1902 ? 0 : id == 1906
            ? std::numeric_limits<u64>::max() - 1 : 0x100000ULL + static_cast<u64>(id);
        return result;
    }
};
class nvdisp_disp0 {
public:
    Core::System& system;
    NvCore::Container container;
    NvMap nvmap;
    explicit nvdisp_disp0(Core::System& s):system(s){}
    void Composite(std::span<const Service::Nvnflinger::HwcLayer>);
    void WaitForComposite();
};
__NV_METHODS__
} // namespace Service::Nvidia::Devices

static Service::Nvnflinger::HwcLayer MakeLayer(int handle,
                                              std::initializer_list<Service::Nvidia::NvFence> fences) {
    Service::Nvnflinger::HwcLayer layer{};
    layer.buffer_handle=handle;
    layer.width=1920;layer.height=1080;layer.stride=1920;
    layer.acquire_fence.num_fences=fences.size();
    assert(fences.size()<=layer.acquire_fence.fences.size());
    std::copy(fences.begin(),fences.end(),layer.acquire_fence.fences.begin());
    return layer;
}
int main() {
    Core::System system;
    Tegra::Renderer renderer;
    Tegra::GPU gpu(system,renderer);
    system.gpu=&gpu;
    Service::Nvidia::Devices::nvdisp_disp0 display(system);
    auto& sync=system.Host1x().GetSyncpointManager();
    using F=Service::Nvidia::NvFence;
    const auto submit=[&](std::initializer_list<Service::Nvnflinger::HwcLayer> layers,
                          bool blocking_wait=true){
        std::vector<Service::Nvnflinger::HwcLayer> list(layers);
        display.Composite(list);
        gpu.impl.Drain();
        if (blocking_wait) display.WaitForComposite();
    };
    // A malformed acquire fence must drop its entire layer, never count as
    // satisfied or register a callback that can never fire. Keep other
    // layers' dependencies intact, including rollback of partially staged
    // valid fences in an otherwise invalid layer.
    auto oversized = MakeLayer(72,{F{6,1}});
    oversized.acquire_fence.num_fences = 5; // physical array has only 4
    submit({MakeLayer(7,{}), MakeLayer(70,{F{4,1}, F{192,2}}),
            MakeLayer(71,{F{500,1}}), oversized,
            MakeLayer(1900,{F{4,1}}), MakeLayer(1901,{}),
            MakeLayer(1902,{}), MakeLayer(1903,{})});
    assert(sync.PendingGuestActions(4)==0);
    assert(sync.PendingGuestActions(6)==0);
    assert(renderer.deliveries.size()==1);
    assert((renderer.deliveries.back()==std::vector<u64>{0x100007ULL}));
    assert(gpu.impl.request_swap_counters.empty());

    // If every layer was rejected, nvdisp must not enqueue an empty
    // renderer composite or count a phantom frame. A blank draw here
    // could overwrite the last valid image during a transient bad fence.
    const u64 last_submitted = gpu.impl.last_sync_fence;
    submit({MakeLayer(72,{F{4,1},F{192,2}}),
            MakeLayer(73,{F{500,1}})});
    assert(gpu.impl.last_sync_fence == last_submitted);
    assert(renderer.deliveries.size()==1);
    assert(system.perf.ended==1 && system.perf.begun==1);
    // Valid-looking fences cannot rescue an unmapped, unallocated, freed
    // or unknown buffer. In a fully invalid batch, nothing is submitted.
    auto outside = MakeLayer(1905,{});
    outside.offset = 4096; // Exact end: no framebuffer byte is owned.
    auto overflow = MakeLayer(1906,{});
    overflow.offset = 3; // Device base MAX-1 + 3 would wrap.
    submit({MakeLayer(1900,{F{4,1}}), MakeLayer(1901,{}),
            MakeLayer(1902,{}), MakeLayer(1903,{}),
            MakeLayer(1904,{}), outside, overflow});
    assert(sync.PendingGuestActions(4)==0);
    assert(gpu.impl.last_sync_fence == last_submitted);
    assert(renderer.deliveries.size()==1);
    assert(system.perf.ended==1 && system.perf.begun==1);

    // Two distinct outstanding fences. Registration finishes before the
    // renderer can submit: the native VSync admission must return false.
    submit({MakeLayer(8,{F{4,1}}),MakeLayer(9,{F{5,1}})}, false);
    assert(renderer.deliveries.size()==1 && gpu.impl.wait_calls==1);
    assert(!gpu.impl.TryWaitForComposite());
    assert(gpu.impl.pending_composite_fence!=0 &&
           gpu.impl.pending_composite_completion &&
           !gpu.impl.pending_composite_completion->load(std::memory_order_acquire));
    assert(gpu.impl.wait_calls==2);
    assert(gpu.impl.request_swap_counters.size()==1);
    sync.IncrementGuest(5);
    assert(renderer.deliveries.size()==1);
    // The final guest fence arrives from a service thread without GPU context.
    std::thread service_fence{[&]{sync.IncrementGuest(4);}};
    service_fence.join();
    assert(renderer.deliveries.size()==1);
    gpu.impl.Drain();
    assert(renderer.deliveries.size()==2);
    // The Host1x callback ran, but Vulkan can still read this guest image.
    // A nonblocking VSync must keep ownership until real GPU retirement.
    renderer.gpu_retired.store(false,std::memory_order_release);
    assert(!gpu.impl.TryWaitForComposite());
    assert(gpu.impl.pending_composite_fence!=0 &&
           gpu.impl.pending_composite_completion);
    renderer.gpu_retired.store(true,std::memory_order_release);
    assert(gpu.impl.TryWaitForComposite());
    assert(gpu.impl.pending_composite_fence==0 &&
           !gpu.impl.pending_composite_completion);
    assert((renderer.deliveries.back()==std::vector<u64>{0x100008ULL,0x100009ULL}));
    assert(gpu.impl.free_swap_counters.size()==1);

    // Duplicate syncpoint id, different thresholds, and invalid id filtering.
    submit({MakeLayer(10,{F{-1,123},F{6,1},F{6,2}})});
    assert(renderer.deliveries.size()==2);
    sync.IncrementGuest(6);
    assert(renderer.deliveries.size()==2);
    sync.IncrementGuest(6);
    assert(renderer.deliveries.size()==2);
    gpu.impl.Drain();
    assert(renderer.deliveries.size()==3 && renderer.deliveries.back()[0]==0x10000aULL);
    assert(gpu.impl.request_swap_counters.size()==1); // reuse released counter

    // Guest fence already satisfied at registration: real RegisterAction runs
    // it synchronously. Multiple callbacks must still publish only ONE frame.
    // Boundary ID 191 is the final VALID legacy Host1x syncpoint.
    submit({MakeLayer(11,{F{4,1},F{5,1},F{191,0}})});
    assert(renderer.deliveries.size()==4);
    assert(renderer.deliveries.back()[0]==0x10000bULL);

    // Long stress: alternate deferred and immediate fence paths. No phantom
    // completion and no unbounded growth of request counter slots.
    for(u32 i=0;i<256;++i){
        const u32 required=i+1;
        submit({MakeLayer(100+static_cast<int>(i),{F{9,required},F{10,required}})});
        const auto prior=renderer.deliveries.size();
        sync.IncrementGuest(10);
        assert(renderer.deliveries.size()==prior);
        sync.IncrementGuest(9);
        assert(renderer.deliveries.size()==prior);
        gpu.impl.Drain();
        assert(renderer.deliveries.size()==prior+1);
        assert(gpu.impl.request_swap_counters.size()==1);
        assert(gpu.impl.free_swap_counters.size()==1);
    }
    assert(system.perf.ended==260 && system.perf.begun==260);
    assert(system.limiter.calls==260);
    assert(Common::ADPF::reports==260);
    // One ordinary Wait was replaced by TWO nonblocking admissions:
    // first denied while waiting for Host1x, then accepted after submission.
    assert(gpu.impl.wait_calls==262);
    // 260 registrations and 258 off-owner wakeups. Already-reached
    // callbacks run on the owner and need no extra tick.
    assert(gpu.impl.tick_calls==518);
    assert(renderer.deliveries.size()==260);
#ifdef TEST_NATIVE_OWNER
    // The GPU timeline may retire first while the Host1x signaling callback
    // is still returning. Only BOTH receipts permit nonblocking pruning.
    gpu.impl.PruneCompletedCompositeGuestActions();
    assert(gpu.impl.composite_actions.empty());
    const auto rendered = std::make_shared<std::atomic_bool>(true);
    const auto still_in_callback = std::make_shared<std::atomic_bool>(false);
    gpu.impl.composite_actions.push_back({11, 0, rendered, still_in_callback});
    gpu.impl.PruneCompletedCompositeGuestActions();
    assert(gpu.impl.composite_actions.size() == 1);
    still_in_callback->store(true, std::memory_order_release);
    gpu.impl.PruneCompletedCompositeGuestActions();
    assert(gpu.impl.composite_actions.empty());

    // A Host1x action remains pending while the selected PS5 GPU stops.
    // Deregister it before the owner can be destroyed, then publish its
    // guest syncpoint: no stale callback may render or access its counters.
    submit({MakeLayer(900,{F{11,1}})}, false);
    assert(sync.PendingGuestActions(11)==1);
    assert(!gpu.impl.TryWaitForComposite());
    gpu.impl.shutting_down.store(true,std::memory_order_release);
    gpu.impl.CancelCompositeGuestActions();
    assert(sync.PendingGuestActions(11)==0);
    assert(gpu.impl.composite_actions.empty());
    const auto old_deliveries = renderer.deliveries.size();
    sync.IncrementGuest(11);
    gpu.impl.Drain();
    assert(renderer.deliveries.size()==old_deliveries);
#endif
    std::puts("F05_NV_DISP_GPU_SYNCPOINT_SOURCE_PASS requests=260 delayed_and_immediate_fences=verified owner_thread_only=1 service_signal=1");
    std::puts("F05_VSYNC_DEFERRED_SUBMISSION_SOURCE_PASS blocked_before_guest_fence=1 completed_after_owner=1 malformed_layer_rejected=1 legacy_last_fence=191");
    std::puts("F05_DISPLAY_SCANOUT_NOT_PROVEN host_gpu_submit_only");
}
"""
# Compile the actual maintained DueComposites class, not a local test copy.
due_begin = DUE.index("class DueComposites {")
due_end = DUE.index("} // namespace VideoCommon", due_begin)
due_class = DUE[due_begin:due_end]
cpp = cpp.replace("namespace Host1x {\nclass SyncpointManager {",
                  "} // namespace Tegra\nnamespace VideoCommon {\n" + due_class +
                  "\nnamespace GPUThread {\n"
                  "inline thread_local bool owner_thread{};\n"
                  "inline bool IsWorkerThread() noexcept { return owner_thread; }\n"
                  "} // namespace GPUThread\n} // namespace VideoCommon\n"
                  "namespace Tegra {\nnamespace Host1x {\nclass SyncpointManager {")
assert "class DueComposites" in cpp
assert "IsWorkerThread() noexcept" in cpp

cpp=cpp.replace("__NV_METHODS__",nv_methods)
cpp=cpp.replace("__SYNC_METHODS__",sync_methods)
compiler=shutil.which("clang++-18") or shutil.which("clang++") or shutil.which("g++")
assert compiler, "C++20 compiler required"
with tempfile.TemporaryDirectory(prefix="eden-f05-native-syncpoint-") as temp:
    for label, methods, extra_fields in (
        ("vulkan", gpu_methods, ""),
        ("ps5-native", native_methods, """
        std::mutex composite_action_mutex;
        std::list<GuestCompositeAction> composite_actions;
        """),
    ):
        source_text = cpp.replace("__GPU_METHODS__", methods).replace(
            "__GPU_FIELDS__", extra_fields)
        assert "__GPU_METHODS__" not in source_text and "__NV_METHODS__" not in source_text
        if label == "ps5-native":
            source_text = "#define TEST_NATIVE_OWNER 1\n" + source_text
        src=Path(temp)/(label+".cpp")
        src.write_text(source_text)
        for opt in ("-O0","-O2"):
            exe=Path(temp)/(label+"-"+opt)
            build=subprocess.run([compiler,"-std=c++20",opt,"-Wall","-Wextra",
                                  "-Werror","-pthread","-fsanitize=undefined",
                                  "-fno-sanitize-recover=all",str(src),"-o",str(exe)],
                                 capture_output=True,text=True,timeout=50)
            assert build.returncode==0,(label,opt,build.stderr[-4500:])
            run=subprocess.run([str(exe)],capture_output=True,text=True,timeout=25)
            assert run.returncode==0,(label,opt,run.stderr[-3000:])
            print(run.stdout.strip(),label,opt)
