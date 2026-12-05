#!/usr/bin/env python3
"""C04: compile the real PS5/desktop layer-count resize decision.

No GPU hardware, PS5 FPS, or on-screen pixel freshness is asserted here.
"""
from pathlib import Path
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
blit = (ROOT / "headless/vulkan_blit_screen_r08.cpp").read_text()
header = (ROOT / "headless/vk_blit_screen_r08.h").read_text()
generator = (ROOT / "tools/prepare-vulkan-port.py").read_text()
adapt = (ROOT / "headless/vulkan_window_adapt_r08.cpp").read_text()
fast = (ROOT / ".github/workflows/encore-core-fast-gate.yml").read_text()
full = (ROOT / ".github/workflows/encore-core-preflight.yml").read_text()
command = "python3 -B tools/check-ps5-f07-present-layer-growth-host.py"
assert command in fast and command in full
assert "std::list<Layer> layers{};" in header
# Retaining inactive owners is safe because only the first active configs
# are dereferenced and recorded by the composition pass.
assert "const size_t layer_count = configs.size();" in adapt
assert "auto layer_it = layers.begin();" in adapt
assert "for (size_t i = 0; i < layer_count; i++) {" in adapt
assert "layer_it->ConfigureDraw(" in adapt
cmake = (ROOT / "headless/vulkan.cmake").read_text()
assert '"${EDEN_PORT_DIR}/vulkan_blit_screen_r08.cpp"' in cmake
assert 'configure_file("${EDEN_PORT_DIR}/vk_blit_screen_r08.h"' in cmake
assert '"${EDEN_PORT_DIR}/vulkan_window_adapt_r08.cpp"' in cmake
wait = blit.split("void BlitScreen::WaitIdle(const Device& device) {",1)[1].split("\n}",1)[0]
assert wait.index("scheduler.Finish();") < wait.index("present_manager.WaitPresent();") < wait.index("vk::Check(device.GetLogical().WaitIdle());")
assert "VkExtent2D layer_window_size{};" in header
assert "F07 C04 append-only presentation layers without device idle" in generator
assert blit.count("    if (!rebuild_layers && !retire_excess_layers &&") == 1
assert blit.index("    if (resource_update_required || presentation_recreate_required) {\n        WaitIdle(device);") < blit.index(
    "    if (!rebuild_layers && !retire_excess_layers &&"
)
start = blit.index("    // Presentation layers live in std::list:")
start = blit.rfind("#ifdef PS5_NATIVE", 0, start)
end = blit.index("\n    window_adapt->Draw(", start)
block = blit[start:end]
assert block.count("layers.emplace_back(device, memory_allocator, scheduler, device_memory, image_count,") == 3
assert "if (!rebuild_layers && !retire_excess_layers &&" in block
assert "constexpr size_t kMaxRetainedLayers = 8;" in block
assert "layers.size() > kMaxRetainedLayers && layers.size() > framebuffers.size()" in block
assert "else if (rebuild_layers || retire_excess_layers)" in block
assert "output_sensitive && output_size_changed" in block
assert "layer_window_size = window_size;" in block
assert "if (!layers.empty())" not in block
assert "if (!resource_update_required && !presentation_recreate_required && !layers.empty())" in block
assert block.count("WaitIdle(device);") == 1
assert "#else\n    if (layers.size() != framebuffers.size()) {" in block
assert block.rstrip().endswith("#endif")

code = r"""
#include <cassert>
#include <cstddef>
#include <cstdio>
#include <list>
#include <vector>
struct Device {};
struct Allocator {};
struct Scheduler {};
struct Memory {};
struct WindowSize { unsigned width{}, height{}; };
using VkExtent2D = WindowSize;
namespace Settings { enum class ScalingFilter { Bilinear, Fsr, Sgsr, SgsrEdge, Anime4K3D, Anime4KSoft, Anime4KDenoise }; }
struct Filters {};
struct Adapt { int GetDescriptorSetLayout() const {return 7;} };
struct Layer {
    static inline unsigned made=0;
    static inline unsigned destroyed=0;
    unsigned generation{};
    WindowSize output{};
    Layer(const Device&,Allocator&,Scheduler&,Memory&,std::size_t,
          WindowSize size,int,Filters&) : generation(++made), output(size) {}
    Layer(const Layer&)=delete;
    Layer& operator=(const Layer&)=delete;
    ~Layer() {++destroyed;}
};
struct Screen {
    Device device{};
    Allocator memory_allocator{};
    Scheduler scheduler{};
    Memory device_memory{};
    std::size_t image_count{3};
    Filters filters{};
    Adapt adapt{};
    Adapt* window_adapt{&adapt};
    Settings::ScalingFilter scaling_filter{Settings::ScalingFilter::Bilinear};
    std::list<Layer> layers{};
    VkExtent2D layer_window_size{};
    unsigned idle_calls{};
    void WaitIdle(const Device&) {++idle_calls;}
    void Apply(std::size_t n, [[maybe_unused]] bool resource_update_required,
               unsigned width=1280, unsigned height=720, [[maybe_unused]] bool presentation_recreate_required=false) {
        std::vector<int> framebuffers(n);
        const WindowSize window_size{width,height};
__ACTUAL_DECISION__
    }
};
int main() {
    Screen b;
    b.Apply(1,false);
    assert(b.layers.size()==1 && b.idle_calls==0 && Layer::made==1);
    [[maybe_unused]] const Layer* const first=&b.layers.front();
    [[maybe_unused]] const unsigned generation=first->generation;
    b.Apply(3,false);
    assert(b.layers.size()==3);
#ifdef PS5_NATIVE
    assert(b.idle_calls==0 && Layer::made==3 && Layer::destroyed==0);
    assert(&b.layers.front()==first && b.layers.front().generation==generation);
#else
    assert(b.idle_calls==0 && Layer::made==4 && Layer::destroyed==1);
#endif
    b.Apply(3,false);
#ifdef PS5_NATIVE
    assert(b.idle_calls==0 && Layer::made==3 && Layer::destroyed==0);
#else
    assert(b.idle_calls==0 && Layer::made==4 && Layer::destroyed==1);
#endif
    b.Apply(1,false);
#ifdef PS5_NATIVE
    // Shrinking the active draw count must not destroy cached layer owners.
    assert(b.layers.size()==3 && b.idle_calls==0);
    assert(Layer::made==3 && Layer::destroyed==0);
    b.Apply(3,false);
    assert(b.layers.size()==3 && b.idle_calls==0);
    assert(Layer::made==3 && Layer::destroyed==0);
    assert(&b.layers.front()==first);
    b.Apply(1,false);
    assert(b.layers.size()==3 && b.idle_calls==0);
#else
    assert(b.layers.size()==1);
    assert(b.idle_calls==0 && Layer::made==5 && Layer::destroyed==4);
#endif
    b.Apply(1,true);
#ifdef PS5_NATIVE
    // Caller already waited before a settings/descriptor-layout change.
    // Rebuild exactly once even with unchanged frame count, not twice-idle.
    assert(b.idle_calls==0 && b.layers.size()==1 && Layer::made==4 && Layer::destroyed==3);
#else
    assert(b.idle_calls==0 && Layer::made==5 && Layer::destroyed==4);
#endif
#ifdef PS5_NATIVE
    // FSR and both SGSR modes own output-sized images created by Layer.
    // Same-size growth keeps identities; a changed screen rectangle must
    // drain and rebuild even if the swapchain extent and layer count match.
    for (const auto filter : {Settings::ScalingFilter::Fsr,
                              Settings::ScalingFilter::Sgsr,
                              Settings::ScalingFilter::SgsrEdge,
                              Settings::ScalingFilter::Anime4K3D,
                              Settings::ScalingFilter::Anime4KSoft,
                              Settings::ScalingFilter::Anime4KDenoise}) {
        Screen f;
        f.scaling_filter=filter;
        f.Apply(1,false,1280,720);
        const Layer* const first=&f.layers.front();
        f.Apply(3,false,1280,720);
        assert(f.idle_calls==0 && &f.layers.front()==first);
        f.Apply(3,false,1920,1080);
        assert(f.idle_calls==1 && f.layers.size()==3);
        for (const Layer& layer : f.layers)
            assert(layer.output.width==1920 && layer.output.height==1080);
        const Layer* const refreshed=&f.layers.front();
        f.Apply(4,false,1920,1080);
        assert(f.idle_calls==1 && &f.layers.front()==refreshed);
    }
    // Alternating guest HUD layer visibility must not force a device-wide idle.
    Screen alternating;
    for(unsigned tick=0;tick<240;++tick) alternating.Apply(tick%2?3:1,false);
    assert(alternating.layers.size()==3 && alternating.idle_calls==0);
    // A bilinear layer has no output-sized constructor resources.
    Screen plain;
    plain.Apply(1,false,1280,720);
    const Layer* const plain_first=&plain.layers.front();
    plain.Apply(3,false,1920,1080);
    assert(plain.idle_calls==0 && &plain.layers.front()==plain_first);
    // Keep at most eight *spare* layer owners. Over-budget shrink must
    // block until queued readers are complete, then rebuild exact actives.
    Screen budget;
    budget.Apply(9,false);
    assert(budget.layers.size()==9 && budget.idle_calls==0);
    budget.Apply(8,false);
    assert(budget.layers.size()==8 && budget.idle_calls==1);
    budget.Apply(2,false);
    assert(budget.layers.size()==8 && budget.idle_calls==1);
    budget.Apply(8,false);
    assert(budget.layers.size()==8 && budget.idle_calls==1);
#endif
    std::puts("F07_C04_LAYER_GROWTH_PASS");
}
""".replace("__ACTUAL_DECISION__",block)
compiler=shutil.which("clang++") or shutil.which("g++")
assert compiler, "C++20 compiler required"
with tempfile.TemporaryDirectory(prefix="f07-c04-layer-growth-") as d:
    source=Path(d)/"growth.cpp"
    source.write_text(code)
    for native in (False,True):
        for opt in ("-O0","-O2"):
            executable=Path(d)/("growth-"+str(int(native))+opt)
            cmd=[compiler,"-std=c++20",opt,"-Wall","-Wextra","-Werror",
                 "-fsanitize=undefined","-fno-sanitize-recover=all",
                 *(["-DPS5_NATIVE=1"] if native else []),
                 str(source),"-o",str(executable)]
            built=subprocess.run(cmd,capture_output=True,text=True,timeout=60)
            assert built.returncode==0,(native,opt,built.stderr[-6000:])
            result=subprocess.run([str(executable)],capture_output=True,text=True,timeout=20)
            assert result.returncode==0,(native,opt,result.stderr[-4000:])
            assert "F07_C04_LAYER_GROWTH_PASS" in result.stdout
            print("F07_C04_LAYER_GROWTH_PASS native="+str(int(native)),opt)
print("F07_C04_NO_GPU_OR_CONSOLE_FRAME_PROOF")

# Exercise the exact per-slot/global resource decision, independently of Vulkan.
slot_decision = blit.split("    bool resource_update_required = false;",1)[1].split("    const VkExtent2D window_size",1)[0]
slot_decision = "    bool resource_update_required = false;" + slot_decision
present_header = (ROOT / "headless/vk_present_manager_r08.h").read_text()
present_cpp = (ROOT / "headless/vulkan_present_manager_ps5.cpp").read_text()
assert "VkFormat image_view_format{VK_FORMAT_UNDEFINED};" in present_header
recreate = present_cpp.split("void PresentManager::RecreateFrame(",1)[1].split("void PresentManager::WaitPresent()",1)[0]
assert recreate.index("frame->framebuffer = dld.CreateFramebuffer(") < recreate.index("frame->image_view_format = image_view_format;")
slot_code = r"""
#include <cassert>
#include <cstddef>
using VkFormat = int;
enum class FrameTarget { Swapchain, Capture };
struct Device {};
struct Layout { unsigned width, height; };
struct Frame { unsigned width{}, height{}; VkFormat image_format{}, image_view_format{}; };
struct Filters { int mode{}; int get_scaling_filter() const { return mode; } };
struct Adapt { int GetRenderPass() const { return 1; } };
struct PresentManager {
    unsigned recreated{};
    VkFormat image_format{1};
    VkFormat SwapchainImageFormat() const { return image_format; }
    void RecreateFrame(Frame* frame, unsigned w, unsigned h, VkFormat format, int) {
        ++recreated; *frame = {w,h,image_format,format};
    }
};
struct Screen {
    Adapt adapt{};
    Adapt* window_adapt{};
    Filters filters{};
    int scaling_filter{};
    std::size_t image_count{3}, image_index{2};
    VkFormat swapchain_view_format{};
    PresentManager present_manager{};
    unsigned drains{}, rebuilds{};
    void WaitIdle(const Device&) { ++drains; }
    void SetWindowAdaptPass(const Device&) {
        window_adapt=&adapt; scaling_filter=filters.mode; ++rebuilds;
    }
    void Draw(const Device& device, Frame* frame, const Layout& layout,
              std::size_t current_swapchain_image_count, VkFormat current_swapchain_view_format,
              FrameTarget target = FrameTarget::Swapchain) {
__SLOT_DECISION__
    }
};
int main() {
    Device device;
    Screen s;
    Frame slots[3]{};
    for (auto& f : slots) s.Draw(device,&f,{1280,720},3,1);
    assert(s.rebuilds==1 && s.present_manager.recreated==3 && s.drains==3);
    s.image_index=2;
    for (auto& f : slots) s.Draw(device,&f,{1920,1080},3,1);
    assert(s.rebuilds==1 && s.present_manager.recreated==6 && s.drains==6);
    assert(s.image_index==2);
    for (auto& f : slots) s.Draw(device,&f,{1920,1080},3,2);
    assert(s.rebuilds==2 && s.present_manager.recreated==9 && s.drains==9);
    for (const auto& f : slots) assert(f.image_view_format==2);
    for (auto& f : slots) s.Draw(device,&f,{1920,1080},3,2);
    assert(s.rebuilds==2 && s.present_manager.recreated==9 && s.drains==9);
    s.present_manager.image_format=3;
    for (auto& f : slots) s.Draw(device,&f,{1920,1080},3,2);
    assert(s.rebuilds==2 && s.present_manager.recreated==12 && s.drains==12);
    for (const auto& f : slots) assert(f.image_format==3);
    s.filters.mode=1;
    s.Draw(device,&slots[0],{1920,1080},3,2);
    assert(s.rebuilds==3 && s.present_manager.recreated==12 && s.drains==13);
    s.Draw(device,&slots[0],{1920,1080},4,2);
    assert(s.rebuilds==4 && s.present_manager.recreated==12 && s.drains==14);
    // Capture storage survives differing WSI format and a changed capture pass.
    Screen capture;
    capture.window_adapt=&capture.adapt;
    capture.image_count=1;
    capture.swapchain_view_format=7;
    Frame offscreen{1280,720,7,7};
    capture.Draw(device,&offscreen,{1280,720},1,7,FrameTarget::Capture);
    assert(capture.drains==0 && capture.present_manager.recreated==0);
    capture.present_manager.image_format=9;
    capture.Draw(device,&offscreen,{1280,720},1,7,FrameTarget::Capture);
    assert(capture.drains==0 && capture.present_manager.recreated==0);
    capture.filters.mode=1;
    capture.Draw(device,&offscreen,{1280,720},1,7,FrameTarget::Capture);
    assert(capture.drains==1 && capture.rebuilds==1 && capture.present_manager.recreated==0);
    assert(offscreen.image_format==7 && offscreen.image_view_format==7);
}
""".replace("__SLOT_DECISION__",slot_decision)
with tempfile.TemporaryDirectory(prefix="f07-present-slot-") as d:
    source=Path(d)/"slot.cpp"; source.write_text(slot_code)
    for opt in ("-O0","-O2"):
        executable=Path(d)/("slot"+opt)
        subprocess.run([compiler,"-std=c++20",opt,"-Wall","-Wextra","-Werror",
                        "-fsanitize=undefined","-fno-sanitize-recover=all",str(source),"-o",str(executable)],check=True,timeout=60)
        subprocess.run([str(executable)],check=True,timeout=20)
        print("F07_PRESENT_SLOT_RESOURCE_PASS",opt)
