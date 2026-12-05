#!/usr/bin/env python3
"""Host ASan/UBSan: source-extracted Vulkan worker fatal-exit and queue drain.

Checks the actual maintained constructor lambda, WorkerThread body and
WaitWorker in PS5_NATIVE and non-native configurations. No console timings.
"""
from pathlib import Path
import os
import shutil
import subprocess
import tempfile

ROOT=Path(__file__).resolve().parents[1]
SRC=(ROOT/"headless/vulkan_scheduler_ps5.cpp").read_text()
GEN=(ROOT/"tools/prepare-vulkan-port.py").read_text()
HDR=(ROOT/"headless/vk_scheduler_ps5.h").read_text()
start=HDR.index("    void RegisterOnSubmit(")
REGISTER=HDR[start:HDR.index("\n    }",start)+6]
assert "std::scoped_lock lock{execution_mutex};" in REGISTER
assert "Registration is owner-only" in GEN
CI=(ROOT/".github/workflows/encore-core-preflight.yml").read_text()
def extract(begin, end):
    assert SRC.count(begin)==1, (begin, SRC.count(begin))
    a=SRC.index(begin)
    return SRC[a:SRC.index(end,a)].rstrip()
CTOR=extract("    worker_thread = std::jthread([this](std::stop_token token) {", "\n}\n\nScheduler::~Scheduler")
WAIT=extract("void Scheduler::WaitWorker() {", "\nvoid Scheduler::DispatchWork()")
RETIRE=extract("void Scheduler::StopForShutdown() {", "\nu64 Scheduler::Flush(")
WORKER=extract("void Scheduler::WorkerThread(std::stop_token stop_token) {", "\nvoid Scheduler::AllocateWorkerCommandBuffer()")
assert "RecordGpuFailure(std::current_exception())" in CTOR
assert "RecordGpuFailure(std::current_exception())" in WORKER
assert "PeekGpuFailure()" in WAIT
assert WAIT.count("--queue_drain_waiters;")==1
assert "worker_in_flight = false;" in WORKER
assert "worker_in_flight = true;" in WORKER
assert "bool worker_in_flight{};" in (ROOT/"headless/vk_scheduler_ps5.h").read_text()
assert "event_cv.notify_all();" in CTOR and "event_cv.notify_all();" in WORKER
assert "try {" in WORKER and "catch (...)" in WORKER
assert WORKER.index("::Eden::RecordGpuFailure(")<WORKER.index("event_cv.notify_all();",WORKER.index("::Eden::RecordGpuFailure("))
assert "Publish failure before releasing execution_mutex" in SRC
assert "Background setup failures must also reach native GPU observers." in GEN
assert "python3 -B tools/check-vulkan-worker-fatal-drain-host.py" in CI

CPP=r"""
#include <atomic>
#include <cassert>
#include <chrono>
#include <condition_variable>
#include <exception>
#include <future>
#include <functional>
#include <memory>
#include <mutex>
#include <queue>
#include <stdexcept>
#include <stop_token>
#include <thread>
#include <utility>
#include <vector>
#ifdef PS5_NATIVE
#include "gpu_failure.h"
namespace Eden::Performance {
inline void ProbeSchedulerOnce(const char*) {}
}
#endif
namespace Common {
enum class ThreadPriority { Critical };
inline void SetCurrentThreadName(const char*) {}
inline void SetCurrentThreadPriority(ThreadPriority) {}
inline void SetCurrentThreadToPerformanceCores() {}
}
struct CommandChunk {
    enum Kind { Ordinary, ThrowExecute, ThrowAllocate };
    Kind kind=Ordinary;
    std::atomic<unsigned>* completed=nullptr;
    bool HasSubmit() const { return kind==ThrowAllocate; }
    void ExecuteAll(int,int) {
        if(kind==ThrowExecute) throw std::runtime_error("Vulkan command callback");
        if(completed) completed->fetch_add(1);
    }
};
enum VkResult { VK_SUCCESS, VK_ERROR_DEVICE_LOST, VK_ERROR_OUT_OF_HOST_MEMORY };
class Scheduler {
public:
    std::queue<std::unique_ptr<CommandChunk>> work_queue;
    std::unique_ptr<CommandChunk> chunk, failed_chunk;
    bool device_retired{};
    void StopForShutdown();
    void ConfirmDeviceRetiredForShutdown(VkResult result);
    std::vector<std::unique_ptr<CommandChunk>> chunk_reserve;
    std::mutex execution_mutex, reserve_mutex, queue_mutex;
    std::function<void()> on_submit;
INJECT_REGISTER
    std::condition_variable_any event_cv;
    unsigned queue_drain_waiters{};
    bool worker_in_flight{};
    std::jthread worker_thread;
    std::atomic<unsigned> completed{0};
    int current_cmdbuf=0,current_upload_cmdbuf=0;
    Scheduler() {
INJECT_CTOR
    }
    ~Scheduler() {
        worker_thread.request_stop();
        event_cv.notify_all();
        if(worker_thread.joinable()) worker_thread.join();
    }
    void DispatchWork() {}
    void AllocateWorkerCommandBuffer() {
        throw std::runtime_error("Vulkan allocation");
    }
    void Push(CommandChunk::Kind kind) {
        auto command=std::make_unique<CommandChunk>();
        command->kind=kind;
        command->completed=&completed;
        {
            std::scoped_lock lock{queue_mutex};
            work_queue.push(std::move(command));
        }
        event_cv.notify_all();
    }
    void WaitWorker();
    void WorkerThread(std::stop_token stop_token);
};
INJECT_WAIT
INJECT_WORKER
INJECT_RETIRE
int main() {
    using namespace std::chrono_literals;
#ifdef PS5_NATIVE
    Eden::ResetGpuFailureForTitle();
    {
        Scheduler scheduler;
        std::unique_lock lock{scheduler.execution_mutex};
        std::promise<void> started;
        auto entered=started.get_future();
        auto replacement=std::async(std::launch::async,[&] {
            started.set_value();
            scheduler.RegisterOnSubmit([] {});
        });
        entered.wait();
        assert(replacement.wait_for(50ms)==std::future_status::timeout);
        lock.unlock();
        assert(replacement.wait_for(4s)==std::future_status::ready);
        replacement.get();
        assert(scheduler.on_submit);
    }
#endif
    {
        Scheduler scheduler;
        scheduler.Push(CommandChunk::Ordinary);
        auto future=std::async(std::launch::async,[&] { scheduler.WaitWorker(); });
        assert(future.wait_for(4s)==std::future_status::ready);
        future.get();
        assert(scheduler.completed.load()==1);
        assert(scheduler.queue_drain_waiters==0);
    }
#ifdef PS5_NATIVE
    {
        Scheduler scheduler;
        // Leave another command queued behind the failing one. Without the
        // fail-aware drain predicate, WaitWorker would never complete.
        scheduler.Push(CommandChunk::ThrowExecute);
        scheduler.Push(CommandChunk::Ordinary);
        auto future=std::async(std::launch::async,[&] { scheduler.WaitWorker(); });
        assert(future.wait_for(4s)==std::future_status::ready);
        bool caught=false;
        try { future.get(); } catch(const std::runtime_error& e) {
            caught=std::string(e.what())=="Vulkan command callback";
        }
        assert(caught && scheduler.queue_drain_waiters==0);
        assert(scheduler.completed.load()==0 && Eden::PeekGpuFailure());
        assert(Eden::TakeGpuFailure());
        assert(Eden::PeekGpuFailure());
        bool premature=false;
        try { scheduler.ConfirmDeviceRetiredForShutdown(VK_SUCCESS); }
        catch(const std::logic_error&) { premature=true; }
        assert(premature && !scheduler.device_retired);
        scheduler.StopForShutdown();
        assert(scheduler.failed_chunk);
        bool unsafe=false;
        try { scheduler.ConfirmDeviceRetiredForShutdown(VK_ERROR_OUT_OF_HOST_MEMORY); }
        catch(const std::logic_error&) { unsafe=true; }
        assert(unsafe && scheduler.failed_chunk && !scheduler.device_retired);
        scheduler.ConfirmDeviceRetiredForShutdown(VK_ERROR_DEVICE_LOST);
        assert(scheduler.device_retired && !scheduler.failed_chunk && scheduler.work_queue.empty());
        scheduler.WaitWorker();
    }
    Eden::ResetGpuFailureForTitle();
    {
        Scheduler scheduler;
        scheduler.Push(CommandChunk::ThrowAllocate);
        auto future=std::async(std::launch::async,[&] { scheduler.WaitWorker(); });
        assert(future.wait_for(4s)==std::future_status::ready);
        bool caught=false;
        try { future.get(); } catch(const std::runtime_error& e) {
            caught=std::string(e.what())=="Vulkan allocation";
        }
        assert(caught && scheduler.queue_drain_waiters==0);
    }
    Eden::ResetGpuFailureForTitle();
#endif
}
""".replace("INJECT_REGISTER",REGISTER).replace("INJECT_CTOR",CTOR).replace("INJECT_WAIT",WAIT).replace("INJECT_WORKER",WORKER).replace("INJECT_RETIRE",RETIRE)
compiler=os.environ.get("CXX") or shutil.which("clang++") or shutil.which("g++")
assert compiler, "C++20 compiler required"
with tempfile.TemporaryDirectory(prefix="encore-vulkan-worker-fatal-") as tmp:
    d=Path(tmp)
    src=d/"worker.cpp"
    src.write_text(CPP)
    for name,flags in (("host",[]),("native",["-DPS5_NATIVE=1"])):
        exe=d/name
        subprocess.run([compiler,"-std=c++20","-O1","-Wall","-Wextra",
            "-pthread","-fsanitize=address,undefined","-fno-sanitize-recover=all",
            "-I",str(ROOT/"headless"),*flags,str(src),"-o",str(exe)],
            check=True,capture_output=True,text=True,timeout=70)
        result=subprocess.run([str(exe)],capture_output=True,text=True,timeout=20)
        assert result.returncode==0,(name,result.stdout[-900:],result.stderr[-1600:])
print("ENCORE_VULKAN_WORKER_FATAL_DRAIN_PASS source_extracted=3 host_normal=1 native_failure=2 waiters_released=1 sanitizer=1")


# The native semaphore and guest-fence overrides are CMake-selected, not
# alternate experimental paths. Compile their actual blocking methods.
master = (ROOT/"headless/vulkan_master_semaphore_ps5.cpp").read_text()
fences = (ROOT/"headless/fence_manager_ps5.h").read_text()
cmake = (ROOT/"headless/vulkan.cmake").read_text()
for name in ("vulkan_master_semaphore_ps5.cpp", "fence_manager_ps5.h", "vk_fence_manager_ps5.h"):
    assert name in cmake
assert "list(REMOVE_ITEM video_sources renderer_vulkan/vk_master_semaphore.cpp)" in cmake
assert "~FenceManager() override { StopFenceThread(); }" in (
    ROOT/"headless/vk_fence_manager_ps5.h").read_text()
assert "std::unique_lock queue_lock{guard, std::defer_lock};" in fences
assert "guard.lock();" not in fences and "guard.unlock();" not in fences
assert "std::function<void()> func([state]" in fences
assert "std::scoped_lock lock{guard};\n                fence_thread.request_stop();" in fences
assert "if (auto failure = ::Eden::PeekGpuFailure()) std::rethrow_exception(failure);\n            PopAsyncFlushes();" in fences
start=master.index("constexpr u64 kFailurePollNs")
helper=master[start:master.index("\nMasterSemaphore::MasterSemaphore",start)]
start=master.index("void MasterSemaphore::Wait(u64 tick)")
wait=master[start:master.index("\nVkResult MasterSemaphore::SubmitQueue(",start)]
start=master.index("void MasterSemaphore::WaitThread(")
thread=master[start:master.index("\nvk::Fence MasterSemaphore::GetFreeFence()",start)]
start=fences.index("    void WaitPendingFences(")
guest_wait=fences[start:fences.index("\nprotected:",start)]
assert thread.index("vk::Check(result);") < thread.index("pending->Reset();") < thread.index("gpu_tick.store(")
assert thread.index("vk::Check(result);") < thread.index("wait_queue.pop();")
assert "gpu_tick.wait(" not in wait
assert "wait_cv.wait_for(lock," in wait
assert "wait_cv.notify_all();" in thread
assert "std::scoped_lock lock{wait_mutex, free_mutex};" in thread
submit_owner = master[master.index("    const auto submit_owned_fence ="):master.index("    if (device.HasSynchronization2())",master.index("    const auto submit_owned_fence ="))]
assert submit_owner.index("wait_queue.emplace(") < submit_owner.index("submit(*wait_queue.back().second)")
assert submit_owner.index("RecordGpuFailure(") < submit_owner.index("wait_cv.notify_all();")
cpp=r"""
#include <atomic>
#include <cassert>
#include <chrono>
#include <condition_variable>
#include <deque>
#include <functional>
#include <future>
#include <memory>
#include <mutex>
#include <queue>
#include <stdexcept>
#include <thread>
#include <utility>
#include "gpu_failure.h"
using u64=std::uint64_t;
using namespace std::chrono_literals;
enum VkResult { VK_SUCCESS, VK_TIMEOUT, VK_ERROR_DEVICE_LOST };
namespace vk {
struct FenceState {
    std::atomic<VkResult> result{VK_TIMEOUT};
    unsigned resets{};
};
struct Fence {
    std::shared_ptr<FenceState> state;
    int operator*() const { return 1; }
    VkResult Wait(u64) const { std::this_thread::sleep_for(1ms); return state->result.load(); }
    void Reset() { ++state->resets; }
};
void Check(VkResult r) {
    if(r!=VK_SUCCESS) throw std::runtime_error("fence error");
}
}
struct Semaphore {
    bool enabled{};
    std::atomic<bool> completed{};
    explicit operator bool() const { return enabled; }
    bool Wait(u64,u64) { std::this_thread::sleep_for(1ms); return completed.load(); }
};
class MasterSemaphore {
public:
    Semaphore semaphore;
    std::atomic<u64> gpu_tick{};
    std::mutex wait_mutex,free_mutex;
    std::condition_variable_any wait_cv;
    std::queue<std::pair<u64,vk::Fence>> wait_queue;
    std::deque<vk::Fence> free_queue;
    bool IsFree(u64 tick) const { return gpu_tick.load()>=tick; }
    void Refresh() { if(semaphore.completed.load()) gpu_tick.store(9); }
    void Wait(u64);
    void WaitThread(std::stop_token);
    vk::Fence GetFreeFence() { return {std::make_shared<vk::FenceState>()}; }
    VkResult SubmitOwned(u64 host_tick, VkResult result, bool& called);
};
INJECT_HELPER
VkResult MasterSemaphore::SubmitOwned(u64 host_tick, VkResult result, bool& called) {
INJECT_SUBMIT
    return submit_owned_fence([&](auto){ called=true; return result; });
}
INJECT_WAIT
INJECT_THREAD
struct Guest {
    static constexpr bool can_async_check=true;
    std::function<void()> pending;
    std::promise<void> queued;
    void SignalFence(std::function<void()> cb, bool force) { assert(force); pending=std::move(cb); queued.set_value(); }
    template<bool> void TryReleasePendingFences() {}
INJECT_GUEST
};
static void fail() { Eden::RecordGpuFailure(std::make_exception_ptr(std::runtime_error("submit error"))); }
static bool failed(std::future<void>& f) {
    assert(f.wait_for(2s)==std::future_status::ready);
    try { f.get(); } catch(const std::runtime_error&) { return true; }
    return false;
}
int main() {
    for(bool timeline:{false,true}) {
        Eden::ResetGpuFailureForTitle();
        MasterSemaphore m;
        m.semaphore.enabled=timeline;
        auto f=std::async(std::launch::async,[&]{m.Wait(9);});
        std::this_thread::sleep_for(5ms);
        fail();
        assert(Eden::TakeGpuFailure()); // UI delivery cannot clear fatal state
        assert(failed(f) && m.gpu_tick.load()==0);
    }
    Eden::ResetGpuFailureForTitle();
    {
        MasterSemaphore m;
        m.semaphore.enabled=true;
        auto f=std::async(std::launch::async,[&]{m.Wait(9);});
        m.semaphore.completed.store(true);
        assert(f.wait_for(2s)==std::future_status::ready);
        f.get();
        assert(m.IsFree(9));
    }
    for(bool error:{false,true}) {
        Eden::ResetGpuFailureForTitle();
        MasterSemaphore m;
        auto state=std::make_shared<vk::FenceState>();
        state->result.store(error ? VK_ERROR_DEVICE_LOST : VK_SUCCESS);
        m.wait_queue.emplace(7,vk::Fence{state});
        std::jthread worker([&](std::stop_token stop){
            try { m.WaitThread(stop); } catch(...) { Eden::RecordGpuFailure(std::current_exception()); }
        });
        const auto deadline=std::chrono::steady_clock::now()+2s;
        while(!m.IsFree(7) && !Eden::PeekGpuFailure() &&
              std::chrono::steady_clock::now()<deadline) std::this_thread::sleep_for(1ms);
        worker.request_stop(); m.wait_cv.notify_all(); worker.join();
        if(error) {
            assert(Eden::PeekGpuFailure() && m.gpu_tick.load()==0);
            assert(m.wait_queue.size()==1 && m.free_queue.empty() && state->resets==0);
        } else {
            assert(m.IsFree(7) && m.wait_queue.empty() && m.free_queue.size()==1 && state->resets==1);
        }
    }
    Eden::ResetGpuFailureForTitle();
    {
        MasterSemaphore m;
        bool called=false;
        assert(m.SubmitOwned(7,VK_ERROR_DEVICE_LOST,called)==VK_ERROR_DEVICE_LOST);
        assert(called && Eden::PeekGpuFailure() && m.wait_queue.size()==1);
        assert(m.gpu_tick.load()==0 && m.free_queue.empty());
        auto f=std::async(std::launch::async,[&]{m.WaitThread({});});
        assert(failed(f)); // rejected submission cannot be consumed or published
        assert(m.wait_queue.size()==1);
    }
    Eden::ResetGpuFailureForTitle();
    {
        Guest g;
        auto queued=g.queued.get_future();
        auto f=std::async(std::launch::async,[&]{g.WaitPendingFences(true);});
        assert(queued.wait_for(2s)==std::future_status::ready);
        fail();
        assert(failed(f));
        // Callback still owns its state after the waiter has unwound.
        g.pending();
    }
    Eden::ResetGpuFailureForTitle();
    {
        Guest g;
        auto queued=g.queued.get_future();
        auto f=std::async(std::launch::async,[&]{g.WaitPendingFences(true);});
        assert(queued.wait_for(2s)==std::future_status::ready);
        g.pending();
        assert(f.wait_for(2s)==std::future_status::ready);
        f.get();
    }
}
""".replace("INJECT_HELPER",helper).replace("INJECT_WAIT",wait).replace("INJECT_THREAD",thread).replace("INJECT_GUEST",guest_wait).replace("INJECT_SUBMIT",submit_owner)
with tempfile.TemporaryDirectory(prefix="encore-native-fatal-fences-") as tmp:
    d=Path(tmp)
    src=d/"fences.cpp"
    src.write_text(cpp)
    for opt in ("-O0","-O2"):
        exe=d/("fences"+opt[1:])
        subprocess.run([compiler,"-std=c++20",opt,"-Wall","-Wextra","-Werror","-pthread",
            "-fsanitize=address,undefined","-fno-sanitize-recover=all",
            "-I",str(ROOT/"headless"),str(src),"-o",str(exe)],check=True,timeout=70)
        subprocess.run([str(exe)],check=True,timeout=20)
print("ENCORE_NATIVE_GPU_FATAL_FENCES_PASS timeline=1 fallback=1 fence_result=2 rejected_submit=1 late_callback=1 normal_callback=1 O0_O2=2 ASan_UBSan=1")

# The failure-aware source is now selected in the existing native build path.
assert 'configure_file("${EDEN_PORT_DIR}/vulkan_scheduler_ps5.cpp"' in cmake
assert 'configure_file("${EDEN_PORT_DIR}/vk_scheduler_ps5.h"' in cmake
assert 'configure_file("${EDEN_PORT_DIR}/vulkan_present_manager_ps5.cpp"' in cmake
assert "event_cv.wait_for(ql, std::chrono::milliseconds(10));" in WAIT
assert "~CommandChunk()" in HDR
assert "first = command->GetNext();" in SRC
presentation = (ROOT/"headless/vulkan_present_manager_ps5.cpp").read_text()
assert "vk::Check(device.GetGraphicsQueue().Submit(submit_info, *frame->present_done));" in presentation
assert "frame->present_done.Wait(10'000'000)" in presentation
assert "if (present_thread.joinable()) present_thread.join();" in presentation
assert "failed_chunk = std::move(work);" in WORKER
assert "if (device_retired) return;" in WAIT
assert RETIRE.index("result != VK_SUCCESS && result != VK_ERROR_DEVICE_LOST") < RETIRE.index("failed_chunk.reset();")
assert "KnownGpuTick" not in RETIRE and "gpu_tick" not in RETIRE
assert "if (scheduler.IsDeviceRetiredForShutdown()) return;" in (ROOT/"headless/vk_buffer_cache_shutdown_ps5.cpp").read_text()



# A surface loss after successful copy submission is NOT retryable with the
# same Frame: render_ready has already been consumed and present_done is in use.
# Exercise the selected outer retry and post-submit tail, not the old generator.
outer_start = presentation.index("void PresentManager::CopyToSwapchain(Frame* frame) {")
outer_end = presentation.index("\nvoid PresentManager::CopyToSwapchainImpl(", outer_start)
outer = presentation[outer_start:outer_end]
tail_start = presentation.index("    // The successful submit consumed render_ready")
tail_end = presentation.index("\n}\n", tail_start)
tail = presentation[tail_start:tail_end]
assert presentation.index("Submit(submit_info, *frame->present_done)", outer_end) < tail_start
assert "except.GetResult() != VK_ERROR_SURFACE_LOST_KHR || ::Eden::PeekGpuFailure()" in outer
assert tail.index("swapchain.Present(render_semaphore);") < tail.index("::Eden::RecordGpuFailure(std::current_exception());") < tail.index("::Eden::FrameMetrics::OnSwapchainPresentReturned();")
present_cpp = r"""
#include <cassert>
#include <cstdint>
#include <exception>
#include <stdexcept>
#include <initializer_list>
#include "gpu_failure.h"
using u32=std::uint32_t;
constexpr u32 MAX_PRESENT_ATTEMPTS=3;
constexpr int VK_ERROR_SURFACE_LOST_KHR=-1000000000, VK_ERROR_DEVICE_LOST=-4;
namespace vk {
struct Exception: std::exception {
    int result;
    explicit Exception(int r):result(r){}
    int GetResult() const { return result; }
};
}
namespace Eden::FrameMetrics {
unsigned returned{};
void OnSwapchainPresentReturned(){++returned;}
}
struct Frame { bool render_ready=true; unsigned submissions{}; };
struct Swapchain {
    int error{};
    void Present(int){if(error)throw vk::Exception(error);}
};
struct PresentManager {
    int pre_errors{}, attempts{}, recreations{}, discards{}, prior_failure{};
    Swapchain swapchain;
    void RecreateSwapchain(Frame*){++recreations;}
    void DiscardFrame(Frame* frame){
        assert(frame->render_ready);
        frame->render_ready=false;
        ++discards;
    }
    void CopyToSwapchain(Frame*);
    void CopyToSwapchainImpl(Frame*);
};
INJECT_OUTER
void PresentManager::CopyToSwapchainImpl(Frame* frame) {
    ++attempts;
    if(prior_failure){
        Eden::RecordGpuFailure(std::make_exception_ptr(vk::Exception(VK_ERROR_SURFACE_LOST_KHR)));
        throw vk::Exception(VK_ERROR_SURFACE_LOST_KHR);
    }
    if(pre_errors>0){--pre_errors;throw vk::Exception(VK_ERROR_SURFACE_LOST_KHR);}
    assert(frame->render_ready);
    frame->render_ready=false;
    ++frame->submissions;
    const int render_semaphore=1;
INJECT_TAIL
}
int main(){
    for(int repetition=0;repetition<100;++repetition)
    for(int pre=0;pre<5;++pre)
    for(int post:{0,VK_ERROR_SURFACE_LOST_KHR,VK_ERROR_DEVICE_LOST})
    for(int prior:{0,1}){
        Eden::ResetGpuFailureForTitle();
        Eden::FrameMetrics::returned=0;
        Frame f;
        PresentManager p;
        p.pre_errors=pre;p.swapchain.error=post;p.prior_failure=prior;
        bool thrown=false;
        try{p.CopyToSwapchain(&f);}catch(const vk::Exception&){thrown=true;}
        if(prior){
            assert(thrown&&p.attempts==1&&p.recreations==0&&f.submissions==0&&p.discards==0);
        }else if(pre>=3){
            assert(!thrown&&p.attempts==3&&p.recreations==2&&p.discards==1&&f.submissions==0);
        }else{
            assert(p.attempts==pre+1&&p.recreations==pre&&p.discards==0&&f.submissions==1);
            assert(thrown==(post!=0));
            assert(Eden::FrameMetrics::returned==(post==0?1u:0u));
            assert(bool(Eden::PeekGpuFailure())==(post!=0));
        }
    }
    Eden::ResetGpuFailureForTitle();
}
""".replace("INJECT_OUTER",outer).replace("INJECT_TAIL",tail)
with tempfile.TemporaryDirectory(prefix="encore-present-submit-retirement-") as tmp:
    d=Path(tmp)
    src=d/"present.cpp"
    src.write_text(present_cpp)
    for opt in ("-O0","-O2"):
        exe=d/("present"+opt[1:])
        subprocess.run([compiler,"-std=c++20",opt,"-Wall","-Wextra","-Werror","-pthread",
            "-fsanitize=address,undefined","-fno-sanitize-recover=all",
            "-I",str(ROOT/"headless"),str(src),"-o",str(exe)],check=True,timeout=70)
        subprocess.run([str(exe)],check=True,timeout=20)
print("ENCORE_PRESENT_POST_SUBMIT_SURFACE_LOSS_PASS cases_per_optimization=3000 O0_O2=2 retry_pre_submit=1 no_double_wait=1 ASan_UBSan=1")

# Console ee5d6d57: FC27 exit reproduced twice with "guest wait after device retirement".
# Exercise the real selected R24 Layer release (not the historical vendor layer).
layer = (ROOT/"headless/vulkan_present_layer_r24.cpp").read_text()
start = layer.index("void Layer::ReleaseRawImages() {")
release = layer[start:layer.index("\nu64 Layer::CalculateBufferSize",start)]
assert "if (!scheduler.IsDeviceRetiredForShutdown())" in release
layer_cpp = r"""
#include <algorithm>
#include <cassert>
#include <cstdint>
#include <stdexcept>
#include <vector>
using u64=std::uint64_t;
struct Scheduler {
    bool retired{};
    unsigned waits{};
    u64 completed{};
    bool IsDeviceRetiredForShutdown() const {return retired;}
    void Wait(u64 tick) {
        if(retired) throw std::logic_error("guest wait after device retirement");
        ++waits; completed=tick;
    }
};
struct Buffer {bool live=true;void reset(){live=false;}};
struct Layer {
    Scheduler scheduler;
    std::vector<u64> resource_ticks{3,8,2,0};
    std::vector<int> neural_sessions{1},neural_views{1},neural_images{1},
        raw_image_views{1},raw_images{1};
    bool neural_model_failed=true;
    Buffer buffer;
    void ReleaseRawImages();
};
INJECT_RELEASE
int main() {
    for(bool retired:{false,true}) {
        Layer l;l.scheduler.retired=retired;
        l.ReleaseRawImages();
        assert(l.scheduler.waits==(retired?0u:1u));
        assert(l.scheduler.completed==(retired?0u:8u));
        assert(l.neural_sessions.empty() && l.neural_views.empty() && l.neural_images.empty());
        assert(l.raw_image_views.empty() && l.raw_images.empty() && !l.buffer.live);
    }
}
""".replace("INJECT_RELEASE",release)
with tempfile.TemporaryDirectory(prefix="encore-layer-retirement-") as tmp:
    d=Path(tmp); src=d/"layer.cpp"; src.write_text(layer_cpp)
    for opt in ("-O0","-O2"):
        exe=d/("layer"+opt[1:])
        subprocess.run([compiler,"-std=c++20",opt,"-DPS5_NATIVE=1","-Wall","-Wextra","-Werror",
            "-fsanitize=address,undefined","-fno-sanitize-recover=all",str(src),"-o",str(exe)],check=True,timeout=40)
        subprocess.run([str(exe)],check=True,timeout=12)
print("ENCORE_R24_LAYER_RETIREMENT_PASS normal_wait=1 retired_wait=0 no_fake_tick=1")

# The production shutdown overlay must retain the strict Ampere completion
# ABI, not merely the inactive vendor generic fence/header declaration.
strict_native = fences.split("    void SignalNativeSyncPoint(u32 value) {", 1)[1].split("\n    void WaitPendingFences(", 1)[0]
assert "CreateFence(false)" in strict_native
assert "SignalFence(" not in strict_native
assert strict_native.index("uncommitted_operations.emplace_back(std::move(retire))") < strict_native.index("QueueFence(new_fence)") < strict_native.index("fences.emplace(std::move(new_fence), std::move(uncommitted_operations), true)") < strict_native.index("syncpoint_manager.IncrementGuest(value)")
assert "std::queue<PendingFence> fences;" in fences and "pending_operations" not in fences
assert "current_operations.swap(fences.front().operations);" in fences
assert "force_wait || entry.strict || ShouldWait()" in fences
assert strict_native.count("syncpoint_manager.IncrementHost(value)") == 1
assert strict_native.index("fences.emplace(") < strict_native.index("syncpoint_manager.IncrementGuest(value, [&]")
handoff = strict_native.split("syncpoint_manager.IncrementGuest(value, [&] {",1)[1].split("});",1)[0]
assert "queue_lock.unlock();" in handoff and "cv.notify_all();" in handoff
assert "lease = syncpoint_manager.CaptureGpuRetirement(value)" in strict_native
assert fences.count("lease = syncpoint_manager.CaptureGpuRetirement(value)") == 2
assert "::Eden::RecordGpuFailure(std::current_exception());" in strict_native
native_fence = fences.split("    void SignalNativeFence(std::function<void()>&& complete) {", 1)[1].split("\n    // Native Ampere completion", 1)[0]
assert "CreateFence(false)" in native_fence
assert "SignalFence(" not in native_fence
assert native_fence.index("uncommitted_operations.emplace_back(std::move(complete))") < native_fence.index("QueueFence(new_fence)") < native_fence.index("fences.emplace(std::move(new_fence), std::move(uncommitted_operations), true)")
assert "::Eden::RecordGpuFailure(std::current_exception());" in native_fence
rasterizer_shutdown = (ROOT/"headless/vk_rasterizer_shutdown_ps5.h").read_text()
assert "bool SignalNativeSyncPoint(u32 value) override;" in rasterizer_shutdown
assert "bool SignalNativeFence(std::function<void()>&& func) override;" in rasterizer_shutdown
assert 'configure_file("${EDEN_PORT_DIR}/vk_rasterizer_shutdown_ps5.h"' in cmake
assert 'configure_file("${EDEN_PORT_DIR}/fence_manager_ps5.h"' in cmake
print("NS2_STRICT_NATIVE_COMPLETION_SELECTED_SHUTDOWN_OVERLAYS_PASS")

# Forced retirement is neither a policy-selected immediate callback nor a cache-only fence.
forced_signal = fences.split("    void SignalFence(std::function<void()>&& func, bool force_retirement",1)[1].split("\n    void SignalSyncPoint(",1)[0]
assert "const bool delay_fence = force_retirement ||" in forced_signal
assert "CreateFence(!force_retirement && !should_flush)" in forced_signal
assert "SignalFence(std::move(func), true);" in guest_wait
assert "force_retirement);" in forced_signal
retire = fences.split("    void TryReleasePendingFences() {", 1)[1].split(
    "\n    void ReleaseThreadFunc(", 1)[0]
assert "auto& entry = fences.front();" in retire
assert "if ((force_wait || entry.strict || ShouldWait()) && !IsFenceSignaled(current_fence))" in retire
assert retire.index("if ((force_wait || entry.strict || ShouldWait())") < retire.index(
    "WaitFence(current_fence);") < retire.index("PopAsyncFlushes();") < retire.index("operation();")
assert retire.index("return;") < retire.index("PopAsyncFlushes();")
print("ENCORE_FORCED_FENCE_RETIREMENT_POLICY_SOURCE_PASS")


# Compile the complete selected FenceManager with minimal backend contracts.
# Faults before QueueFence must latch the same fatal state as queue failures.
host1x_header = (ROOT / "vendor/encore-active/eden/src/video_core/host1x/syncpoint_manager.h").read_text()
lease_start = host1x_header.index("    // Keep an ID unavailable to NVDRV")
lease_end = host1x_header.index("    u32 GetGuestSyncpointValue(", lease_start)
lease = host1x_header[lease_start:lease_end]
member_start = host1x_header.index("    std::shared_ptr<std::array<std::atomic<u32>, NUM_MAX_SYNCPOINTS>> gpu_retirement_counts")
member_end = host1x_header.index("    std::array<std::atomic<u32>, NUM_MAX_SYNCPOINTS> syncpoints_guest", member_start)
member = host1x_header[member_start:member_end]
publish_cpp = r"""
#include <array>
#include <cassert>
#include <atomic>
#include <chrono>
#include <future>
#include <stdexcept>
#include <thread>
#include <vector>
#include <memory>
#include <mutex>
#include <functional>
using u32=unsigned;
namespace Settings {
bool IsGPUFenceBehaviorDefault(){return true;}
bool IsGPULevelHigh(){return true;}
bool IsGPUFenceBehaviorBalanced(){return false;}
bool IsGPUFenceBehaviorAccurate(){return false;}
}
namespace Common {
enum class ThreadPriority { High };
void SetCurrentThreadName(const char*) {}
void SetCurrentThreadPriority(ThreadPriority) {}
void SetCurrentThreadToPerformanceCores() {}
}
namespace VideoCore {
struct RasterizerInterface {
    unsigned flushes{},invalidates{};
    void FlushCommands(){++flushes;}
    void InvalidateGPUCache(){++invalidates;}
};
}
namespace Tegra {
namespace Host1x {
class SyncpointManager {
public:
    static constexpr size_t NUM_MAX_SYNCPOINTS=192;
__LEASE__
__MEMBER__
    std::atomic<unsigned> guest{},host{};
    void IncrementGuest(u32){++guest;}
    void IncrementGuest(u32,const std::function<void()>& published){++guest; published();}
    void IncrementHost(u32){++host;}
};
struct Host {SyncpointManager sync;SyncpointManager& GetSyncpointManager(){return sync;}};
}
struct GPU {Host1x::Host h;Host1x::Host& Host1x(){return h;}};
}
namespace VideoCommon {
template<class T,unsigned N>struct DelayedDestructionRing {void Tick(){}void Push(T&&){}};
}
#include "fence_manager_ps5.h"
struct Cache {
    std::mutex mutex;
    unsigned commits{},pops{};
    bool fail_commit{},fail_pop{};
    bool HasUncommittedFlushes() const{return true;}
    bool ShouldWaitAsyncFlushes() const{return true;}
    void AccumulateFlushes(){}
    void CommitAsyncFlushes(){++commits;if(fail_commit)throw std::runtime_error("cache commit");}
    void PopAsyncFlushes(){++pops;if(fail_pop)throw std::runtime_error("cache pop");}
};
struct Fence : VideoCommon::FenceBase {explicit Fence(bool stub):FenceBase(stub){}};
template<bool Async>struct Traits {
    using FenceType=std::shared_ptr<Fence>;
    using TextureCacheType=Cache;using BufferCacheType=Cache;using QueryCacheType=Cache;
    static constexpr bool HAS_ASYNC_CHECK=Async;
};
template<bool Async>struct Manager final:VideoCommon::FenceManager<Traits<Async>>{
    using Base=VideoCommon::FenceManager<Traits<Async>>;
    using F=std::shared_ptr<Fence>;
    unsigned creates{},queues{};
    bool fail_create{},fail_queue{};
    std::atomic_bool hold_retirement{};
    Manager(VideoCore::RasterizerInterface& r,Tegra::GPU& g,Cache& t,Cache& b,Cache& q):Base(r,g,t,b,q){}
    ~Manager() override {this->StopFenceThread();}
    F CreateFence(bool stub) override {++creates;if(fail_create)throw std::runtime_error("create");return std::make_shared<Fence>(stub);}
    void QueueFence(F&) override {++queues;if(fail_queue)throw std::runtime_error("queue");}
    bool IsFenceSignaled(F&) const override{return true;}
    void WaitFence(F&) override{while(hold_retirement.load(std::memory_order_acquire))std::this_thread::yield();}
};
template<class F>void expect_failure(F&& f){bool caught=false;try{f();}catch(const std::runtime_error&){caught=true;}assert(caught);}
template<bool Async>void run() {
    for(int kind=0;kind<3;++kind)for(int stage=0;stage<5;++stage){
        Eden::ResetGpuFailureForTitle();
        VideoCore::RasterizerInterface r;Tegra::GPU g;Cache t,b,q;
        Manager<Async> m(r,g,t,b,q);
        std::atomic<unsigned> calls{};
        auto signal=[&]{if(kind==0)m.SignalFence([&]{++calls;},true);else if(kind==1)m.SignalNativeFence([&]{++calls;});else m.SignalNativeSyncPoint(3);};
        t.fail_commit=stage==0;b.fail_commit=stage==1;q.fail_commit=stage==2;
        m.fail_create=stage==3;m.fail_queue=stage==4;
        expect_failure(signal);
        assert(Eden::PeekGpuFailure()&&Eden::TakeGpuFailure());
        assert(g.h.sync.guest==0&&g.h.sync.host==0&&calls==0);
        const auto commits=t.commits,creates=m.creates,queues=m.queues;
        t.fail_commit=b.fail_commit=q.fail_commit=m.fail_create=m.fail_queue=false;
        expect_failure(signal);
        assert(t.commits==commits&&m.creates==creates&&m.queues==queues);
        assert(!Eden::TakeGpuFailure()); // rethrow is not a new UI event
        assert(Eden::PeekGpuFailure());
    }
    for(int stage=0;stage<3;++stage){
        Eden::ResetGpuFailureForTitle();
        VideoCore::RasterizerInterface r;Tegra::GPU g;Cache t,b,q;
        std::atomic<unsigned> calls{};
        Manager<Async> m(r,g,t,b,q);
        t.fail_pop=stage==0;b.fail_pop=stage==1;q.fail_pop=stage==2;
        m.SignalNativeFence([&]{++calls;});
        expect_failure([&]{m.WaitPendingFences(true);});
        assert(Eden::PeekGpuFailure()&&Eden::TakeGpuFailure()&&calls==0);
        expect_failure([&]{m.SignalNativeSyncPoint(3);});
        assert(g.h.sync.guest==0&&g.h.sync.host==0);
        assert(!Eden::TakeGpuFailure());
    }
    Eden::ResetGpuFailureForTitle();
    {
        VideoCore::RasterizerInterface r;Tegra::GPU g;Cache t,b,q;
        Manager<Async> m(r,g,t,b,q);
        std::atomic<unsigned> calls{};
        m.SignalNativeFence([&]{++calls;});
        m.SignalNativeSyncPoint(3);
        m.WaitPendingFences(true);
        assert(calls==1&&g.h.sync.guest==1&&g.h.sync.host==1);
        assert(t.commits==t.pops&&b.commits==b.pops&&q.commits==q.pops);
        assert(!Eden::PeekGpuFailure());
    }
    Eden::ResetGpuFailureForTitle();
}
template<bool Async>void lease_test(){
    for(bool native:{false,true}){
        Eden::ResetGpuFailureForTitle();
        VideoCore::RasterizerInterface r;Tegra::GPU g;Cache t,b,q;
        {
            Manager<Async> m(r,g,t,b,q);
            m.hold_retirement=true;
            if(native)m.SignalNativeSyncPoint(3);else m.SignalSyncPoint(3);
            assert(g.h.sync.guest==1&&g.h.sync.host==0);
            assert(g.h.sync.HasPendingGpuRetirement(3));
            m.hold_retirement=false;
            m.WaitPendingFences(true);
        }
        assert(g.h.sync.host==1&&!g.h.sync.HasPendingGpuRetirement(3));
        Eden::ResetGpuFailureForTitle();
        {
            Manager<Async> m(r,g,t,b,q);m.fail_queue=true;
            expect_failure([&]{m.SignalNativeSyncPoint(4);});
        }
        assert(!g.h.sync.HasPendingGpuRetirement(4)&&g.h.sync.host==1);
    }
    Eden::ResetGpuFailureForTitle();
}
int main(){run<false>();run<true>();lease_test<false>();lease_test<true>();}
""".replace("__LEASE__",lease).replace("__MEMBER__",member)
with tempfile.TemporaryDirectory(prefix="encore-fence-publication-") as tmp:
    d=Path(tmp)
    # The test provides only the external type contracts. The header and
    # fatal-state implementation themselves are the production files.
    import re
    for include in re.findall(r'#include "([^"]+)"',fences):
        if include=="gpu_failure.h": continue
        stub=d/include;stub.parent.mkdir(parents=True,exist_ok=True);stub.write_text("#pragma once\n")
    src=d/"publish.cpp";src.write_text(publish_cpp)
    for opt in ("-O0","-O2"):
        exe=d/"publish"
        subprocess.run([compiler,"-std=c++20",opt,"-Wall","-Wextra","-Werror","-pthread",
            "-fsanitize=address,undefined","-fno-sanitize-recover=all",
            "-I",str(d),"-I",str(ROOT/"headless"),str(src),"-o",str(exe)],check=True,timeout=70)
        subprocess.run([str(exe)],check=True,timeout=20)
print("ENCORE_FENCE_PUBLICATION_FATAL_PASS stages=5 signals=3 pop_stages=3 sync_async=2 O0_O2=2 retirement_lease=1")


# Linux and native PS5 now share the exact failure-aware fence contract.
# Retain the independent immediate/delayed policy witness on the Linux owner.
portable = (ROOT / "vendor/encore-active/eden/src/video_core/fence_manager.h").read_text()
assert portable == fences, "Linux and PS5 fence owners diverged"
portable_vk = (ROOT / "vendor/encore-active/eden/src/video_core/renderer_vulkan/vk_fence_manager.h").read_text()
assert "~FenceManager() override { StopFenceThread(); }" in portable_vk
def portable_extract(begin, end):
    assert portable.count(begin) == 1
    start = portable.index(begin)
    return portable[start:portable.index(end, start)].rstrip()
portable_signal = portable_extract("    void SignalFence(", "\n    void SignalSyncPoint(")
portable_wait = portable_extract("    void WaitPendingFences(", "\nprotected:")
portable_sync = portable_extract("    void SignalSyncPoint(", "\n    // Native C7xx")
portable_cpp = r"""
#include "gpu_failure.h"
#include <array>
#include <atomic>
#include <cassert>
#include <chrono>
#include <cstdint>
#include <condition_variable>
#include <deque>
#include <functional>
#include <future>
#include <memory>
#include <mutex>
#include <queue>
#include <thread>
#include <utility>
namespace Settings {
inline bool delayed=false;
bool IsGPUFenceBehaviorDefault(){return false;}
bool IsGPULevelHigh(){return false;}
bool IsGPUFenceBehaviorBalanced(){return delayed;}
bool IsGPUFenceBehaviorAccurate(){return false;}
}
using u32=std::uint32_t;
class SyncpointManager {
public:
    static constexpr size_t NUM_MAX_SYNCPOINTS=192;
__LEASE__
__MEMBER__
    unsigned guest{},host{};
    void IncrementGuest(u32){++guest;}
    void IncrementGuest(u32,const std::function<void()>& published){++guest; published();}
    void IncrementHost(u32){++host;}
};
struct Test {
    SyncpointManager syncpoint_manager;
    static constexpr bool can_async_check=true;
    struct Fence {bool stub;};
    using TFence=std::shared_ptr<Fence>;
    struct Rasterizer {
        void FlushCommands(){}
        void InvalidateGPUCache(){}
    } rasterizer;
    std::mutex guard;
    std::condition_variable cv;
    std::deque<std::function<void()>> uncommitted_operations;
    struct PendingFence {
        TFence fence;
        std::deque<std::function<void()>> operations;
        bool strict;
        PendingFence(TFence&& f, std::deque<std::function<void()>>&& ops, bool force)
            : fence{std::move(f)}, operations{std::move(ops)}, strict{force} {}
    };
    std::queue<PendingFence> fences;
    bool ShouldFlush(){return false;}
    void CommitAsyncFlushes(){}
    template<bool> void TryReleasePendingFences(){}
    TFence CreateFence(bool stub){return std::make_shared<Fence>(Fence{stub});}
    void QueueFence(TFence&){}
__SIGNAL__
__SYNC__
__WAIT__
    bool retire() {
        std::deque<std::function<void()>> ops;
        bool stub;
        {
            std::unique_lock lk(guard);
            assert(cv.wait_for(lk,std::chrono::seconds(2),[&]{return !fences.empty();}));
            stub=fences.front().fence->stub;
            ops=std::move(fences.front().operations);
            fences.pop();
        }
        for(auto& op:ops) op();
        return stub;
    }
};
int main(){
    using namespace std::chrono_literals;
    for(bool delayed:{false,true}){
        Eden::ResetGpuFailureForTitle();
        Settings::delayed=delayed;
        Test x;
        bool called=false;
        x.SignalFence([&]{called=true;});
        assert(called!=delayed);
        assert(x.retire());
        assert(called);
        x.WaitPendingFences(false);
        assert(x.fences.empty());
        auto wait=std::async(std::launch::async,[&]{x.WaitPendingFences(true);});
        {
            std::unique_lock lk(x.guard);
            assert(x.cv.wait_for(lk,2s,[&]{return !x.fences.empty();}));
            assert(!x.fences.front().fence->stub && x.fences.front().strict);
        }
        assert(wait.wait_for(20ms)==std::future_status::timeout);
        assert(!x.retire());
        assert(wait.wait_for(2s)==std::future_status::ready);
        wait.get();

        // The real lease must prevent allocator reuse until the deferred
        // callback is consumed. Immediate policy must remain immediate.
        x.SignalSyncPoint(3);
        assert(x.syncpoint_manager.guest==1);
        assert(x.syncpoint_manager.host==unsigned(!delayed));
        assert(x.syncpoint_manager.HasPendingGpuRetirement(3)==delayed);
        assert(x.retire());
        assert(x.syncpoint_manager.host==1);
        assert(!x.syncpoint_manager.HasPendingGpuRetirement(3));
        if (delayed) {
            {
                Test abandoned;
                abandoned.SignalSyncPoint(4);
                assert(abandoned.syncpoint_manager.HasPendingGpuRetirement(4));
            }
        }
    }
}
""".replace("__SIGNAL__", portable_signal).replace("__WAIT__", portable_wait).replace(
    "__SYNC__", portable_sync).replace("__LEASE__", lease).replace("__MEMBER__", member)
with tempfile.TemporaryDirectory(prefix="encore-portable-fence-") as tmp:
    d=Path(tmp)
    src=d/"portable.cpp"
    src.write_text(portable_cpp)
    for opt in ("-O0","-O2"):
        exe=d/"portable"
        subprocess.run([compiler,"-std=c++20",opt,"-Wall","-Wextra","-Werror","-pthread",
            "-fsanitize=address,undefined","-fno-sanitize-recover=all",
            "-I",str(ROOT/"headless"),str(src),"-o",str(exe)],check=True,timeout=70)
        subprocess.run([str(exe)],check=True,timeout=20)
print("ENCORE_PORTABLE_FORCED_FENCE_PASS immediate=1 delayed=1 real_fence=1 syncpoint_lease=1 O0_O2=2")
