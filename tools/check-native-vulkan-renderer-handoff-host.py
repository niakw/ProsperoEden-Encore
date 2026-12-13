#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""F05: source-extracted Vulkan renderer -> async presentation ownership replay.

Compile real RendererVulkan::Composite plus PresentManager::{GetRenderFrame,
Present, WaitPresent, PresentThread} in ONE C++20 executable at -O0 and -O2.
Only GPU draw calls, swapchain/copy, scheduling and timing are host stand-ins.
This distinguishes OnFrameDisplayed callbacks from completed host copies.
No real Vulkan WSI, GPU work, HLE guest frame pacing, or PS5 gameplay proof.
"""
from pathlib import Path
import os
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
RENDER = (ROOT / "vendor/encore-active/eden/src/video_core/renderer_vulkan/vulkan_renderer.cpp").read_text()
PRESENT = (ROOT / "vendor/encore-active/eden/src/video_core/renderer_vulkan/vulkan_present_manager.cpp").read_text()
FAST = (ROOT / ".github/workflows/encore-core-fast-gate.yml").read_text()
FULL = (ROOT / ".github/workflows/encore-core-preflight.yml").read_text()
INVOCATION = "python3 -B tools/check-native-vulkan-renderer-handoff-host.py"
assert INVOCATION in FAST and INVOCATION in FULL
assert "vulkan_present_manager.cpp" in (ROOT / "headless/vulkan.cmake").read_text()
assert "vulkan_renderer.cpp" in (ROOT / "headless/vulkan.cmake").read_text()

def native(text: str, start: str) -> str:
    assert text.count(start) == 1, ("source drift", start)
    begin = text.index(start)
    brace = text.index("{", begin)
    depth = 0
    for index in range(brace, len(text)):
        if text[index] == "{":
            depth += 1
        elif text[index] == "}":
            depth -= 1
            if depth == 0:
                return text[begin:index + 1]
    raise AssertionError("Unbalanced source: " + start)

methods = "\n\n".join(native(PRESENT, m) for m in (
    "Frame* PresentManager::GetRenderFrame() {",
    "void PresentManager::Present(Frame* frame) {",
    "void PresentManager::WaitPresent() {",
    "void PresentManager::PresentThread(std::stop_token token) {",
))
composite = native(RENDER, "void RendererVulkan::Composite(")
assert "SCOPE_EXIT" in composite and "render_window.OnFrameDisplayed();" in composite
assert composite.index("render_window.OnFrameDisplayed();") < composite.index("present_manager.Present(frame);")
assert "present_manager.GetRenderFrame()" in composite
assert "present_manager.Present(frame);" in composite
assert "scheduler.DispatchWork();" in composite
assert "if (::Eden::Display::SkipFrame())" in composite
assert "last_composite_tick.store(scheduler.Flush(*frame->render_ready)" in composite
assert "std::memory_order_release" in composite
assert "present_in_flight = false;" in methods
assert "CopyToSwapchain(frame);" in methods
assert "free_queue.push_back(frame);" in methods
assert "frame_cv.notify_all();" in methods

cpp = r"""
#include "frame_metrics.h"
#include <algorithm>
#include <atomic>
#include <cassert>
#include <chrono>
#include <condition_variable>
#include <cstdint>
#include <cstdio>
#include <deque>
#include <exception>
#include <memory>
#include <mutex>
#include <span>
#include <stop_token>
#include <thread>
#include <utility>
#include <vector>
using namespace std::chrono_literals;
namespace vk {struct CommandBuffer {};}
namespace Common {
enum class ThreadPriority { High };
void SetCurrentThreadName(const char*) {}
void SetCurrentThreadPriority(ThreadPriority) {}
void SetCurrentThreadToPerformanceCores() {}
}
namespace Eden::Performance {
inline int gpu_present_wait{},gpu_present_free_wait{},gpu_present_fence_wait{};
struct DiagnosticTimer {explicit DiagnosticTimer(int&) {}};
}
namespace Eden::Display {
inline bool skip{};
bool SkipFrame() {return skip;}
}
template<class F> struct ScopeGuard {F f;~ScopeGuard(){f();}};
struct ScopeTag {};
template<class F> ScopeGuard<F> operator+(ScopeTag,F f) {return {std::move(f)};}
#define ENCORE_JOIN_IMPL(a,b) a##b
#define ENCORE_JOIN(a,b) ENCORE_JOIN_IMPL(a,b)
#define SCOPE_EXIT [[maybe_unused]] auto ENCORE_JOIN(_exit_,__LINE__) = ScopeTag{} + [&]()
namespace Tegra {
struct FramebufferConfig {std::uint64_t address{};};
}
struct Frame {
    std::uint32_t game{},hud{},index{};
    std::uint32_t game_frame_presents{1};
    inline static int ready{};
    int* render_ready{&ready};
    struct PresentFence {void Wait(){}void Reset(){}} present_done;
};
struct Scheduler {
    unsigned flushes{},dispatches{},request_context{};
    template<class F> void Record(F&& f){f(vk::CommandBuffer{});}
    void WaitWorker(){}
    std::uint64_t Flush(int) {return ++flushes;}
    void DispatchWork(){++dispatches;}
    void RequestOutsideRenderPassOperationContext(){++request_context;}
};
class PresentManager {
public:
    Scheduler scheduler;
    std::deque<Frame*> present_queue,free_queue;
    std::condition_variable_any frame_cv;
    std::condition_variable_any present_ready_cv;
    std::condition_variable free_cv;
    std::mutex swapchain_mutex,queue_mutex,free_mutex;
    bool present_in_flight{};
    std::size_t present_waiters{}; // guarded by queue_mutex
    std::size_t free_waiters{}; // guarded by free_mutex
    bool use_present_thread{true};
    std::exception_ptr present_failure;
    std::jthread present_thread;
    std::vector<Frame> frames;
    std::vector<std::pair<std::uint32_t,std::uint32_t>> presented;
    std::mutex result_mutex;
    std::mutex hold_mutex;
    std::condition_variable hold_cv;
    bool hold_copy{};
    unsigned copies{};
    explicit PresentManager(size_t count):frames(count) {
        for(auto& f:frames)free_queue.push_back(&f);
        present_thread=std::jthread([this](std::stop_token token){PresentThread(token);});
    }
    ~PresentManager(){
        {
            std::lock_guard lock{hold_mutex};
            hold_copy=false;
        }
        hold_cv.notify_all();
        present_thread.request_stop();
        present_ready_cv.notify_all();
        if(present_thread.joinable())present_thread.join();
    }
    int SwapchainImageCount()const{return 3;}
    int SwapchainImageViewFormat()const{return 1;}
    Frame* GetRenderFrame();
    void Present(Frame*);
    void WaitPresent();
    void PresentThread(std::stop_token);
    void CopyToSwapchain(Frame* frame){
        // Deterministic blocked-copy path separates callback from delivery,
        // with no driver timing or fake FPS measurement.
        {
            std::unique_lock lock{hold_mutex};
            hold_cv.wait(lock,[this]{return !hold_copy;});
        }
        std::lock_guard lock{result_mutex};
        assert(frame->game_frame_presents==1);
        presented.emplace_back(frame->game,frame->hud);
        ++copies;
    }
};
__PRESENT_METHODS__
struct RenderWindow {
    bool shown{true};
    unsigned displayed{};
    void OnFrameDisplayed(){++displayed;}
    bool IsShown()const{return shown;}
    int GetFramebufferLayout()const{return 0;}
};
struct GPU {
    unsigned notifications{};
    void RendererFrameEndNotify(){++notifications;}
};
struct Rasterizer {
    unsigned ticks{};
    void TickFrame(){++ticks;}
};
struct Device {};
struct Blit {
    unsigned draws{};
    void DrawToFrame(Device&,Rasterizer&,Frame* frame,
                     std::span<const Tegra::FramebufferConfig> layers,
                     int,int,int,bool) {
        assert(layers.size()==2);
        frame->game=static_cast<std::uint32_t>(layers[0].address);
        frame->hud=static_cast<std::uint32_t>(layers[1].address);
        ++draws;
    }
};
class RendererVulkan {
public:
    PresentManager& present_manager;
    RenderWindow render_window;
    Scheduler scheduler;
    std::atomic<std::uint64_t> last_composite_tick{};
    GPU gpu;
    Rasterizer rasterizer;
    Device device;
    Blit blit_swapchain;
    unsigned captures{},screenshots{};
    explicit RendererVulkan(PresentManager& p):present_manager(p){}
    void RenderAppletCaptureLayer(std::span<const Tegra::FramebufferConfig>){++captures;}
    void RenderScreenshot(std::span<const Tegra::FramebufferConfig>){++screenshots;}
    void Composite(std::span<const Tegra::FramebufferConfig>);
};
__RENDER_METHOD__
static void Deliver(RendererVulkan& renderer,std::uint32_t game,std::uint32_t hud) {
    const Tegra::FramebufferConfig pair[]={{game},{hud}};
    renderer.Composite(pair);
}
int main(){
    PresentManager present{7};
    // Every reused real frame must discard the previous synthetic pacing count.
    for(auto& frame:present.frames) frame.game_frame_presents=3;
    RendererVulkan renderer{present};
    // OnFrameDisplayed is a GPU-worker callback, not a swapchain ACK.
    // Hold the real PresentThread's copy while the callback returns.
    {
        std::lock_guard lock{present.hold_mutex};
        present.hold_copy=true;
    }
    Deliver(renderer,100,200);
    assert(renderer.render_window.displayed==1);
    assert(present.presented.empty());
    {
        std::lock_guard lock{present.hold_mutex};
        present.hold_copy=false;
    }
    present.hold_cv.notify_all();
    present.WaitPresent();
    assert((present.presented==std::vector<std::pair<std::uint32_t,std::uint32_t>>{{100,200}}));

    constexpr unsigned ticks=240;
    std::vector<std::pair<std::uint32_t,std::uint32_t>> expected={{100,200}};
    std::uint32_t game=100;
    for(unsigned tick=0;tick<ticks;++tick){
        const bool paused=tick>=100 && tick<112;
        if(!paused && tick%2==0) ++game; // game every 2 ticks, HUD every tick
        const std::uint32_t hud=2000+tick;
        Deliver(renderer,game,hud);
        expected.emplace_back(game,hud);
        if(paused) assert(game==150);
    }
    present.WaitPresent();
    assert(present.presented==expected);
    assert(present.copies==ticks+1);
    assert(renderer.render_window.displayed==ticks+1);
    assert(renderer.gpu.notifications==ticks+1);
    assert(renderer.rasterizer.ticks==ticks+1);
    assert(renderer.scheduler.dispatches==ticks+1);
    // The extracted Vulkan compositor must publish the exact submitted
    // GPU tick. A CPU presentation callback alone cannot release VI2's
    // guest GraphicBuffer before the corresponding queue retirement.
    assert(renderer.scheduler.flushes==ticks+1);
    assert(renderer.last_composite_tick.load(std::memory_order_acquire)==ticks+1);
    assert(renderer.blit_swapchain.draws==ticks+1);
    {
        std::lock_guard lock{present.queue_mutex};
        assert(present.present_queue.empty() && !present.present_in_flight);
    }
    {
        std::lock_guard lock{present.free_mutex};
        assert(present.free_queue.size()==7);
    }

    // Skipped and hidden frames must not enter the Vulkan present queue.
    Eden::Display::skip=true;
    Deliver(renderer,900,901);
    Eden::Display::skip=false;
    renderer.render_window.shown=false;
    Deliver(renderer,902,903);
    renderer.render_window.shown=true;
    present.WaitPresent();
    assert(present.presented==expected);
    assert(renderer.render_window.displayed==ticks+3);
    assert(renderer.gpu.notifications==ticks+2);
    assert(renderer.rasterizer.ticks==ticks+2);
    assert(renderer.blit_swapchain.draws==ticks+1);
    std::printf("F05_VULKAN_RENDER_PRESENT_HOST_PASS frames=%u callbacks=%u "
                "game_hz=30 hud_hz=60 pause_ticks=12 pool=7\n",
                present.copies,renderer.render_window.displayed);
    std::puts("F05_VULKAN_WSI_NOT_PROVEN real_gpu_and_scanout_unmeasured");
}
"""
cpp=cpp.replace("__PRESENT_METHODS__",methods).replace("__RENDER_METHOD__",composite)
assert "__PRESENT_METHODS__" not in cpp and "__RENDER_METHOD__" not in cpp
compiler=shutil.which("clang++-18") or shutil.which("clang++") or shutil.which("g++")
assert compiler, "C++20 compiler required"
compiler_env = os.environ.copy()
fixture_include = []
if sys.platform == "darwin":
    # Apple CLT 15.4 SDK links correctly here, but its libc++ disables
    # std::stop_token/jthread. The CLT 26.5 C++ headers support them and
    # link to the installed libc++ with the 15.4 SDK. This is a HOST
    # witness compiler environment, never an alteration to PS5 sources.
    sdk = Path("/Library/Developer/CommandLineTools/SDKs/MacOSX15.4.sdk")
    headers = Path("/Library/Developer/CommandLineTools/SDKs/MacOSX26.5.sdk/usr/include/c++/v1")
    if sdk.is_dir() and headers.is_dir():
        compiler_env.setdefault("SDKROOT", str(sdk))
        fixture_include = ["-nostdinc++", "-isystem", str(headers)]
with tempfile.TemporaryDirectory(prefix="encore-f05-vulkan-present-") as tmp:
    src=Path(tmp)/"replay.cpp"
    src.write_text(cpp)
    for opt in ("-O0","-O2"):
        exe=Path(tmp)/("present"+opt)
        built=subprocess.run([compiler,*fixture_include,"-std=c++20",opt,"-I",str(ROOT/"headless"),"-pthread","-Wall","-Wextra",
                              "-Werror","-fsanitize=undefined","-fno-sanitize-recover=all",
                              str(src),"-o",str(exe)],capture_output=True,text=True,timeout=75,env=compiler_env)
        assert built.returncode==0,(opt,built.stderr[-5000:])
        run=subprocess.run([str(exe)],capture_output=True,text=True,timeout=30)
        assert run.returncode==0,(opt,run.stderr[-3500:])
        print(run.stdout.strip(),opt)


# The R08 overlay is the native renderer selected by CMake.
# The older fixture above executes Record immediately; model its deferred
# publication here so a producer cannot depend on a subsequent guest draw.
active = (ROOT / "headless/vulkan_renderer_r08.cpp").read_text()
cmake = (ROOT / "headless/vulkan.cmake").read_text()
assert '"'+chr(36)+'{EDEN_PORT_DIR}/vulkan_renderer_r08.cpp"' in cmake
loading = native(active, "void RendererVulkan::PresentLoading() {")
active_composite = native(active, "void RendererVulkan::Composite(")
def publish_tail(body, frame):
    start = body.index("present_manager.Present(" + frame + ");")
    end = body.index("scheduler.DispatchWork();", start) + len("scheduler.DispatchWork();")
    tail = body[start:end]
    assert tail.count("present_manager.Present(") == 1
    assert "scheduler.Flush(" not in tail
    return tail
loading_tail = publish_tail(loading, "frame")
assert loading.index("scheduler.Flush(*frame->render_ready)") < loading.index(loading_tail)
assert loading.index(loading_tail) < loading.index("OnLoadingQueued()")
lsfg_tail = publish_tail(active_composite, "generated")
assert active_composite.index("scheduler.Flush(*generated->render_ready)") < active_composite.index(lsfg_tail)
assert active_composite.index(lsfg_tail) < active_composite.index("OnGeneratedQueued()")
active_present = (ROOT / "headless/vulkan_present_manager_ps5.cpp").read_text()
assert "scheduler.Record([this, frame]" in native(active_present, "void PresentManager::Present(Frame* frame) {")
publish_cpp = r"""
#include <cassert>
#include <functional>
#include <vector>
#include <utility>
struct Scheduler {
    unsigned flushes{};
    std::vector<std::function<void()>> pending;
    void DispatchWork() {
        auto work=std::move(pending);
        pending.clear();
        for(auto& fn:work)fn();
    }
    void Flush(int){DispatchWork();++flushes;}
    void Record(std::function<void()> fn){pending.push_back(std::move(fn));}
};
struct Frame {int ready=1;};
struct PresentManager {
    Scheduler& scheduler;
    unsigned published{};
    void Present(Frame* frame) {
        scheduler.Record([this,frame]{assert(frame->ready);++published;});
    }
};
void PublishLoading(Scheduler& scheduler, PresentManager& present_manager, Frame* frame) {
    scheduler.Flush(frame->ready);
    LOADING_TAIL
}
void PublishGenerated(Scheduler& scheduler, PresentManager& present_manager, Frame* generated) {
    scheduler.Flush(generated->ready);
    LSFG_TAIL
}
int main(){
    for(unsigned i=0;i<1000;++i){
        Frame f; Scheduler s; PresentManager p{s};
        PublishLoading(s,p,&f);
        assert(p.published==1 && s.pending.empty() && s.flushes==1);
        PublishGenerated(s,p,&f);
        assert(p.published==2 && s.pending.empty() && s.flushes==2);
    }
}
""".replace("LOADING_TAIL",loading_tail).replace("LSFG_TAIL",lsfg_tail)
with tempfile.TemporaryDirectory(prefix="encore-r08-publish-") as tmp:
    src=Path(tmp)/"publish.cpp"
    src.write_text(publish_cpp)
    for opt in ("-O0","-O2"):
        exe=Path(tmp)/("publish"+opt)
        subprocess.run([compiler,*fixture_include,"-std=c++20",opt,"-Wall","-Wextra",
            "-Werror","-fsanitize=undefined","-fno-sanitize-recover=all",str(src),"-o",str(exe)],
            check=True,timeout=75,env=compiler_env)
        subprocess.run([str(exe)],check=True,timeout=20)
        print("R08_DEFERRED_PRESENT_PUBLICATION_PASS",opt,"loading=1000 generated=1000 extra_gpu_flushes=0 scope=host_mock")


# P0: PS5 native compiles R08, not the portable Vulkan renderer above.
# Compile the actual R08 retirement methods, with an explicit GPU timeline
# separating Vulkan submission from retirement, at O0 and O2.
R08 = (ROOT / "headless/vulkan_renderer_r08.cpp").read_text()
R08_H = (ROOT / "headless/renderer_vulkan_r08.h").read_text()
NATIVE_CMAKE = (ROOT / "headless/vulkan.cmake").read_text()
NATIVE_GPU = (ROOT / "vendor/encore-active/eden/src/video_core/gpu_gl_native.cpp").read_text()
R08_SCHEDULER = (ROOT / "headless/vk_scheduler_ps5.h").read_text()
assert 'vulkan_renderer_r08.cpp' in NATIVE_CMAKE and 'renderer_vulkan_r08.h' in NATIVE_CMAKE
assert "renderer->IsCompositeGpuComplete()" in NATIVE_GPU
active = native(R08, "void RendererVulkan::Composite(")
capture = native(R08, "bool RendererVulkan::RenderAppletCaptureLayer(")
unpresented = native(R08, "void RendererVulkan::FlushUnpresentedAppletCapture(")
query = native(R08_H, "[[nodiscard]] bool IsCompositeGpuComplete() override {")
publish = native(R08_H, "void PublishCompositeTick(u64 tick) noexcept {")
refresh_poll = native(R08_SCHEDULER, "[[nodiscard]] bool IsRetired(u64 tick) {")
loading_release = native(R08, "if (!framebuffers.empty() && loading_artwork_tick &&")
assert "scheduler.IsRetired(loading_artwork_tick)" in loading_release
assert "scheduler.IsFree(loading_artwork_tick)" not in loading_release
assert "loading_artwork_buffer = {};" in loading_release
assert "blit_swapchain.RetireLoadingArtwork();" in loading_release
assert "Eden::LaunchHandoff::Clear();" in loading_release
assert "scheduler.IsRetired(tick)" in query and "scheduler.IsFree(tick)" not in query
assert "master_semaphore->Refresh();" in refresh_poll
assert "return false;" in capture and "return true;" in capture
assert capture.index("blit_applet.DrawToFrame(") < capture.index("return true;")
assert active.count("FlushUnpresentedAppletCapture(applet_capture_recorded);") == 2
assert active.index("const bool applet_capture_recorded = RenderAppletCaptureLayer(") < active.index("if (!render_window.IsShown())")
assert active.index("FlushUnpresentedAppletCapture(applet_capture_recorded);") < active.index("if (::Eden::Display::SkipFrame())")
assert active.index("const u64 real_tick = scheduler.Flush(*frame->render_ready);") < active.index("PublishCompositeTick(real_tick);") < active.index("present_manager.Present(frame);")
assert "scheduler.Flush()" in unpresented and "scheduler.DispatchWork()" in unpresented
retirement_cpp = r"""
#include <atomic>
#include <cassert>
#include <cstdint>
#include <limits>
#include <cstdio>
using u64=std::uint64_t;
namespace Eden::LaunchHandoff {
inline unsigned clears{};
void Clear(){++clears;}
}
struct MasterSemaphore {
    std::atomic<u64> gpu_completed{99}, cached_completed{99};
    unsigned refreshes{};
    bool IsFree(u64 tick) const noexcept {
        return cached_completed.load(std::memory_order_acquire)>=tick;
    }
    void Refresh() {
        ++refreshes;
        cached_completed.store(gpu_completed.load(std::memory_order_acquire),
                               std::memory_order_release);
    }
};
struct Scheduler {
    MasterSemaphore timeline;
    MasterSemaphore* master_semaphore{&timeline};
    u64 next{100};
    unsigned flushes{},dispatches{};
    u64 Flush() {++flushes;return ++next;}
    void DispatchWork() {++dispatches;}
    __REFRESH_POLL__
};
struct RendererBase {
    virtual ~RendererBase()=default;
    virtual bool IsCompositeGpuComplete() {return true;}
};
class RendererVulkan final : public RendererBase {
public:
    Scheduler scheduler;
    struct {
        bool has_guest_frame{};
        bool empty() const {return !has_guest_frame;}
    } framebuffers;
    bool loading_artwork_buffer{true};
    bool loading_artwork_unavailable{};
    u64 loading_artwork_tick{};
    struct {
        unsigned retires{};
        void RetireLoadingArtwork(){++retires;}
    } blit_swapchain;
    void TryRetireLoading() {
        __LOADING_RELEASE__
    }
    std::atomic<u64> last_composite_tick{};
    __RETIRE_POLL__
    __PUBLISH_TICK__
    void FlushUnpresentedAppletCapture(bool captured);
};
__NO_PRESENT__
int main() {
    RendererVulkan r;
    assert(r.IsCompositeGpuComplete());
    r.PublishCompositeTick(100);
    assert(!r.IsCompositeGpuComplete());
    r.scheduler.timeline.gpu_completed.store(100,std::memory_order_release);
    // The true GPU progressed; the cached tick has not. Poll must refresh it.
    assert(!r.scheduler.timeline.IsFree(100));
    assert(r.IsCompositeGpuComplete());
    assert(r.scheduler.timeline.refreshes==2);
    assert(r.IsCompositeGpuComplete() && r.scheduler.timeline.refreshes==2);
    r.FlushUnpresentedAppletCapture(false);
    assert(r.scheduler.flushes==0 && r.scheduler.dispatches==0);
    r.FlushUnpresentedAppletCapture(true);
    assert(r.scheduler.flushes==1 && r.scheduler.dispatches==1);
    assert(r.last_composite_tick.load()==101 && !r.IsCompositeGpuComplete());
    r.scheduler.timeline.gpu_completed.store(101,std::memory_order_release);
    assert(!r.scheduler.timeline.IsFree(101));
    assert(r.IsCompositeGpuComplete());
    r.FlushUnpresentedAppletCapture(true);
    assert(r.scheduler.flushes==2 && r.scheduler.dispatches==2);
    assert(r.last_composite_tick.load()==102 && !r.IsCompositeGpuComplete());
    r.scheduler.timeline.gpu_completed.store(102,std::memory_order_release);
    assert(!r.scheduler.timeline.IsFree(102));
    assert(r.IsCompositeGpuComplete());
    r.PublishCompositeTick(0);
    assert(r.last_composite_tick.load()==std::numeric_limits<u64>::max());
    assert(!r.IsCompositeGpuComplete());
    // The loading artwork uses a distinct already-submitted GPU copy.
    // A guest frame and the REAL GPU tick are both required to retire it.
    r.loading_artwork_tick=103;
    r.TryRetireLoading();
    assert(r.loading_artwork_buffer && r.blit_swapchain.retires==0);
    r.framebuffers.has_guest_frame=true;
    r.TryRetireLoading();
    assert(r.loading_artwork_buffer && r.blit_swapchain.retires==0);
    r.scheduler.timeline.gpu_completed.store(103,std::memory_order_release);
    assert(!r.scheduler.timeline.IsFree(103));
    r.TryRetireLoading();
    assert(!r.loading_artwork_buffer && r.loading_artwork_unavailable);
    assert(r.loading_artwork_tick==0 && r.blit_swapchain.retires==1);
    assert(Eden::LaunchHandoff::clears==1);
    r.TryRetireLoading();
    assert(r.blit_swapchain.retires==1 && Eden::LaunchHandoff::clears==1);
    std::puts("F05_R08_PS5_VULKAN_GPU_RETIREMENT_PASS normal=1 hidden_capture=1 skipped_capture=1 no_capture=1 zero_tick_quarantine=1 refreshed_stale_gpu_tick=1 loading_artwork_retired=1");
}
"""
retirement_cpp=(retirement_cpp.replace("__RETIRE_POLL__",query)
    .replace("__PUBLISH_TICK__",publish)
    .replace("__REFRESH_POLL__",refresh_poll)
    .replace("__LOADING_RELEASE__",loading_release)
    .replace("__NO_PRESENT__",unpresented))
with tempfile.TemporaryDirectory(prefix="encore-r08-retirement-") as tmp:
    src=Path(tmp)/"retirement.cpp"
    src.write_text(retirement_cpp)
    for opt in ("-O0","-O2"):
        exe=Path(tmp)/("retirement"+opt)
        built=subprocess.run(
            [compiler,*fixture_include,"-std=c++20",opt,"-Wall","-Wextra","-Werror",
             "-fsanitize=undefined","-fno-sanitize-recover=all",
             str(src),"-o",str(exe)],
            capture_output=True,text=True,timeout=75,env=compiler_env)
        assert built.returncode==0,(opt,built.stderr[-3500:])
        executed=subprocess.run([str(exe)],capture_output=True,text=True,timeout=20)
        assert executed.returncode==0,(opt,executed.stderr[-3500:])
        print(executed.stdout.strip(),opt)
