#!/usr/bin/env python3
"""Execute the real R352 native SurfaceFlinger teardown methods in a tiny C++20 host harness.

Only surrounding external classes are mocked; the actual three methods plus
FindDisplay() are compiled unmodified from our versioned translation unit.
No PS5 SDK, network, GPU hardware or permanent test files are required.
"""
from __future__ import annotations
from pathlib import Path
import os
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import importlib.util

installer = ROOT / "tools/install-vendored-surface-lifecycle.py"
spec = importlib.util.spec_from_file_location("surface_installer", installer)
assert spec and spec.loader
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
original, active = module.check()
composer_original, composer_active = module.check_composer()
source = active.decode()
composer_source = composer_active.decode()

# The second maintained TU is part of the exact native ownership graph.
# Do not let a future staged installer silently omit its inventory contract.
catalog = (ROOT / "docs/EDEN_ACTIVE_SOURCE_CATALOG.md").read_text()
audit = (ROOT / "docs/EDEN_CORE_AUDIT_DEPENDENCIES.md").read_text()
owner = "eden/src/core/hle/service/nvnflinger/hardware_composer.cpp"
assert f"| `{owner}` | `maintained-override` | N23 |" in catalog
assert f"| N23 | P0 | N03,N06 | vendor/encore-active/{owner} |" in audit
original_source = original.decode()


def extract(name: str, prefix: str = "void") -> str:
    marker = prefix + " SurfaceFlinger::" + name + "("
    assert source.count(marker) == 1, marker
    start = source.index(marker)
    brace = source.index("{", start)
    level = 0
    for end in range(brace, len(source)):
        if source[end] == "{":
            level += 1
        elif source[end] == "}":
            level -= 1
            if not level:
                return source[start:end + 1]
    raise ValueError("Unterminated actual SurfaceFlinger method " + name)


methods = "\n\n".join(
    (extract("FindDisplay", "Display*"),
     extract("AddDisplay"),
     extract("RemoveLayerFromDisplayStack"),
     extract("DestroyLayer"),
     extract("RemoveDisplay"),
     extract("FindLayer", "std::shared_ptr<Layer>"),
     extract("AddLayerToDisplayStack"),
     extract("ComposeDisplay", "bool"),
     extract("SetLayerVisibility"),
     extract("MarkGpuRetiredForServiceTeardown"))
)

for marker in ("WaitForComposite();", "RemoveLayerLocked(", "RemoveLayerFromDisplayStack("):
    assert marker in methods
assert methods.count("->WaitForComposite();") == 1
assert methods.count("gpu->TryWaitForComposite()") == 2
assert "m_gpu_retired_for_service_teardown = m_system.IsShuttingDown();" in methods
assert "if (m_system.IsShuttingDown() && !m_gpu_retired_for_service_teardown)" in methods
assert "if (!m_gpu_retired_for_service_teardown)" in methods
assert "if (!display || m_system.IsShuttingDown())" in methods
assert "display->pending_removals.insert(consumer_binder_id);" in methods
assert "if (!gpu->TryWaitForComposite()) {" in methods
assert "*out_swap_interval = 1;" in methods
assert "*out_compose_speed_scale = 1.0f;" in methods
assert "display->pending_removals.erase(consumer_binder_id);" in methods
display_header = (ROOT / "vendor/encore-active/eden/src/core/hle/service/nvnflinger/display.h").read_text()
assert "std::unordered_set<s32> pending_removals;" in display_header
assert "bool pending_removal{};" not in display_header
assert "WaitForComposite();" not in original_source
assert "m_composer.RemoveLayerLocked" not in original_source.split("void SurfaceFlinger::RemoveDisplay", 1)[1].split("bool SurfaceFlinger::ComposeDisplay", 1)[0]
# PS5 CMake selects the unified native core, whose stop token runs before
# GPU destruction; its service objects are destroyed only after GPU retirement.
native_cmake = (ROOT / "headless/CMakeLists.txt").read_text()
assert 'set(EDEN_REVIEWED_DUAL_NPDM ON)' in native_cmake
assert 'vendor/encore-active/eden/src/core/core.cpp' in native_cmake
native_core = (ROOT / "vendor/encore-active/eden/src/core/core.cpp").read_text()
shutdown = native_core.split("    void ShutdownMainProcess() {", 1)[1].split(
    "    bool IsShuttingDown()", 1)[0]
assert (shutdown.index("stop_event.request_stop();") <
        shutdown.index("gpu_core.reset();") <
        shutdown.index("services.reset();"))
vi_loop = (ROOT / "vendor/encore-active/eden/src/core/hle/service/vi/vi.cpp").read_text()
assert 'std::stop_callback cb(token, [=] { container->OnTerminate(); });' in vi_loop
vi_container = (ROOT / "vendor/encore-active/eden/src/core/hle/service/vi/container.cpp").read_text()
vi_destructor = vi_container.split("Container::~Container() {", 1)[1].split(
    "void Container::OnTerminate()", 1)[0]
vi_stop = vi_container.split("void Container::OnTerminate() {", 1)[1].split(
    "SharedBufferManager* Container::GetSharedBufferManager()", 1)[0]
assert "m_is_shut_down = true;" in vi_stop
assert "DestroyLayerLocked(" not in vi_stop and "RemoveDisplay(" not in vi_stop
assert (vi_destructor.index("this->OnTerminate();") <
        vi_destructor.index("MarkGpuRetiredForServiceTeardown();") <
        vi_destructor.index("DestroyLayerLocked(") <
        vi_destructor.index("RemoveDisplay("))
vi_compose = vi_container.split("bool Container::ComposeOnDisplay(", 1)[1].split(
    "return m_surface_flinger->ComposeDisplay(", 1)[0]
assert "if (m_is_shut_down)" in vi_compose

mock = r'''
#include <algorithm>
#include <cassert>
#include <cstdint>
#include <cstdio>
#include <memory>
#include <string>
#include <unordered_set>
#include <vector>
using u64 = std::uint64_t;
using s32 = std::int32_t;
using u32 = std::uint32_t;
using f32 = float;
namespace Nvidia { namespace Devices { struct nvdisp_disp0 {}; } }
struct Layer {
    s32 consumer_id;
    bool visible{true};
};
struct DisplayStack {
    std::vector<std::shared_ptr<Layer>> layers;
    bool HasLayers() const { return !layers.empty(); }
    std::shared_ptr<Layer> FindLayer(s32 id) {
        for (auto& layer : layers)
            if (layer->consumer_id == id) return layer;
        return {};
    }
};
struct Display {
    u64 id{};
    DisplayStack stack;
    std::unordered_set<s32> pending_removals{};
};
struct MasterLayers { std::vector<std::shared_ptr<Layer>> layers; };
struct MockSystem {
    bool shutting_down{};
    bool IsShuttingDown() const { return shutting_down; }
};
struct MockGpu {
    std::vector<std::string>* events{};
    bool ready{true};
    void WaitForComposite() { events->push_back("wait"); }
    bool TryWaitForComposite() { events->push_back("try"); return ready; }
};
struct MockNvDrv {
    MockGpu* gpu{};
    template<class T> MockGpu* GetDevice(int) { return gpu; }
};
struct MockComposer {
    std::vector<std::string>* events{};
    void RemoveLayerLocked(Display&, s32 id) {
        events->push_back("release:" + std::to_string(id));
    }
    u32 ComposeLocked(f32* speed, Display&, MockGpu&) {
        *speed = 1.0f;
        events->push_back("compose");
        return 1;
    }
};
class SurfaceFlinger {
public:
    std::vector<std::string> events;
    MockSystem m_system{};
    bool m_gpu_retired_for_service_teardown{};
    MockGpu gpu{&events};
    MockNvDrv driver{&gpu};
    MockNvDrv* nvdrv{&driver};
    int disp_fd{};
    MockComposer m_composer{&events};
    MasterLayers m_layers;
    std::vector<Display> m_displays;

    Display* FindDisplay(u64 display_id);
    void AddDisplay(u64 display_id);
    void MarkGpuRetiredForServiceTeardown();
    void RemoveDisplay(u64 display_id);
    void DestroyLayer(s32 consumer_binder_id);
    void RemoveLayerFromDisplayStack(u64 display_id, s32 consumer_binder_id);
    std::shared_ptr<Layer> FindLayer(s32 consumer_binder_id);
    void AddLayerToDisplayStack(u64 display_id, s32 consumer_binder_id);
    bool ComposeDisplay(s32* out_swap_interval, f32* out_compose_speed_scale, u64 display_id);
    void SetLayerVisibility(s32 consumer_binder_id, bool visible);

    std::shared_ptr<Layer> attach(u64 display, s32 id) {
        auto value = std::make_shared<Layer>(Layer{id});
        auto found = FindDisplay(display);
        assert(found);
        found->stack.layers.push_back(value);
        m_layers.layers.push_back(value);
        return value;
    }
};
'''
checks = r'''
int main() {
    {
        // A duplicate display ID must not create a hidden second stack;
        // teardown has to release exactly the stack known to FindDisplay.
        SurfaceFlinger s;
        s.AddDisplay(42);
        s.AddDisplay(42);
        assert(s.m_displays.size() == 1);
        auto layer = std::make_shared<Layer>(Layer{7});
        s.m_layers.layers.push_back(layer);
        s.AddLayerToDisplayStack(42, 7);
        assert(s.m_displays[0].stack.layers.size() == 1);
        s.RemoveDisplay(42);
        assert(s.m_displays.empty());
        assert((s.events == std::vector<std::string>{"wait", "release:7"}));
        s.AddDisplay(43);
        s.AddDisplay(44);
        assert(s.m_displays.size() == 2);
        assert(s.m_displays[0].id == 43 && s.m_displays[1].id == 44);
    }
    {
        // A binder can be attached to several displays, but only once per
        // display. Duplicate calls must not double-compose one BufferItem.
        SurfaceFlinger s;
        s.m_displays.push_back(Display{1, {}});
        s.m_displays.push_back(Display{2, {}});
        auto a = std::make_shared<Layer>(Layer{7});
        auto b = std::make_shared<Layer>(Layer{9});
        s.m_layers.layers = {a, b};
        s.AddLayerToDisplayStack(1, 7);
        s.AddLayerToDisplayStack(1, 7);
        s.AddLayerToDisplayStack(1, 9);
        s.AddLayerToDisplayStack(1, 7);
        s.AddLayerToDisplayStack(2, 7);
        s.AddLayerToDisplayStack(2, 7);
        s.AddLayerToDisplayStack(1, 99); // unknown binder, no insertion
        s.AddLayerToDisplayStack(99, 7); // unknown display, no insertion
        assert(s.m_displays[0].stack.layers.size() == 2);
        assert(s.m_displays[1].stack.layers.size() == 1);
        assert(s.m_displays[0].stack.layers[0] == a);
        assert(s.m_displays[0].stack.layers[1] == b);
        assert(s.m_displays[1].stack.layers[0] == a);
        s.RemoveLayerFromDisplayStack(1, 7);
        assert(s.m_displays[0].stack.layers.size() == 1);
        assert(s.m_displays[1].stack.layers.size() == 1);
        // Display 2 still owns the same BufferItemConsumer. Display 1
        // cannot release the only acquired slot at this boundary.
        assert((s.events == std::vector<std::string>{"try"}));
        s.RemoveLayerFromDisplayStack(1, 7); // no second release
        assert(s.events.size() == 1);
        s.RemoveDisplay(2);
        // Only the final display detaches and releases this slot.
        assert((s.events == std::vector<std::string>{
            "try", "wait", "release:7"}));
    }
    {
        SurfaceFlinger s;
        s.m_displays.push_back(Display{42, {}});
        s.attach(42, 7);
        s.RemoveLayerFromDisplayStack(42, 7);
        assert((s.events == std::vector<std::string>{"try", "release:7"}));
        assert(s.m_displays[0].stack.layers.empty());
        s.RemoveLayerFromDisplayStack(42, 7); // idempotent; no needless fence waits
        assert(s.events.size() == 2);
    }
    {
        SurfaceFlinger s;
        s.m_displays.push_back(Display{99, {}});
        s.attach(99, 17);
        s.DestroyLayer(17); // Container::OnTerminate bypasses CloseLayerLocked
        assert((s.events == std::vector<std::string>{"try", "release:17"}));
        assert(s.m_displays[0].stack.layers.empty());
        assert(s.m_layers.layers.empty());
        s.DestroyLayer(17);
        assert(s.events.size() == 2);
    }
    {
        SurfaceFlinger s;
        s.m_displays.push_back(Display{13, {}});
        s.attach(13, 23);
        s.attach(13, 24);
        s.RemoveDisplay(13);
        assert((s.events == std::vector<std::string>{"wait", "release:23", "release:24"}));
        assert(s.m_displays.empty());
        s.RemoveDisplay(13);
        assert(s.events.size() == 3);
    }
    {
        SurfaceFlinger s;
        s.m_displays.push_back(Display{1, {}});
        s.m_displays.push_back(Display{2, {}});
        auto shared = std::make_shared<Layer>(Layer{6});
        s.m_layers.layers.push_back(shared);
        s.AddLayerToDisplayStack(1, 6);
        s.AddLayerToDisplayStack(2, 6);
        s.DestroyLayer(6);
        // DestroyLayer closes both stacks, but their shared buffer can
        // be released only after the final detach.
        assert((s.events == std::vector<std::string>{
            "try", "try", "release:6"
        }));
        assert(s.m_displays[0].stack.layers.empty());
        assert(s.m_displays[1].stack.layers.empty());
    }

    {
        // Close in flight: logical disappearance must not free a GPU source.
        SurfaceFlinger s;
        s.AddDisplay(85);
        auto layer = s.attach(85, 51);
        s.gpu.ready = false;
        s.RemoveLayerFromDisplayStack(85, 51);
        assert(s.m_displays[0].pending_removals.contains(51) && layer->visible);
        assert(s.m_displays[0].stack.layers.size() == 1);
        assert((s.events == std::vector<std::string>{"try"}));
        s.RemoveLayerFromDisplayStack(85, 51);
        assert(s.events.size() == 1);
        s32 interval = 0;
        f32 speed = 0;
        assert(s.ComposeDisplay(&interval, &speed, 85));
        assert((s.events == std::vector<std::string>{"try", "try"}));
        assert(interval == 1 && speed == 1.0f);
        assert(s.m_displays[0].pending_removals.contains(51) &&
               s.m_displays[0].stack.layers.size() == 1);
        s.gpu.ready = true;
        assert(!s.ComposeDisplay(&interval, &speed, 85));
        assert(s.m_displays[0].stack.layers.empty() && s.m_displays[0].pending_removals.empty());
        assert((s.events == std::vector<std::string>{
            "try", "try", "try", "release:51"}));
    }
    {
        // Close/Open races with GPU retirement: cancel the pending close and
        // restore the previously negotiated visibility without duplication.
        SurfaceFlinger s;
        s.AddDisplay(86);
        auto layer = s.attach(86, 52);
        s.gpu.ready = false;
        s.RemoveLayerFromDisplayStack(86, 52);
        assert(s.m_displays[0].pending_removals.contains(52) && layer->visible);
        s.AddLayerToDisplayStack(86, 52);
        assert(s.m_displays[0].pending_removals.empty() && layer->visible);
        assert(s.m_displays[0].stack.layers.size() == 1);
        assert(s.events.size() == 1);
        s.SetLayerVisibility(52, false);
        assert(!layer->visible);
        s.RemoveLayerFromDisplayStack(86, 52);
        assert(s.m_displays[0].pending_removals.contains(52) && !layer->visible);
        s.SetLayerVisibility(52, true);
        assert(layer->visible && s.m_displays[0].pending_removals.contains(52));
        s.AddLayerToDisplayStack(86, 52);
        assert(s.m_displays[0].pending_removals.empty() && layer->visible);
        assert(s.m_displays[0].stack.layers.size() == 1);
        assert(s.events.size() == 2);
    }
    {
        // DestroyLayer invalidates master lookup, not the queued GPU buffer.
        SurfaceFlinger s;
        s.AddDisplay(87);
        auto layer = s.attach(87, 53);
        s.gpu.ready = false;
        s.DestroyLayer(53);
        assert(s.m_layers.layers.empty());
        assert(s.m_displays[0].pending_removals.contains(53) && layer->visible);
        assert(s.m_displays[0].stack.layers.size() == 1);
        s32 interval = 0;
        f32 speed = 0;
        assert(s.ComposeDisplay(&interval, &speed, 87));
        assert(s.m_displays[0].stack.layers.size() == 1);
        s.gpu.ready = true;
        assert(!s.ComposeDisplay(&interval, &speed, 87));
        assert(s.m_displays[0].stack.layers.empty());
        assert((s.events == std::vector<std::string>{
            "try", "try", "try", "release:53"}));
    }

    {
        // A single shared Layer is attached to two displays. Closing the
        // first display must never change the other's visibility or consume
        // the shared GraphicBuffer until the last display detaches.
        SurfaceFlinger s;
        s.AddDisplay(91);
        s.AddDisplay(92);
        auto layer = std::make_shared<Layer>(Layer{61});
        s.m_layers.layers.push_back(layer);
        s.AddLayerToDisplayStack(91, 61);
        s.AddLayerToDisplayStack(92, 61);
        assert(s.m_displays[0].stack.layers[0] == s.m_displays[1].stack.layers[0]);
        s.gpu.ready = false;
        s.RemoveLayerFromDisplayStack(91, 61);
        assert(s.m_displays[0].pending_removals.contains(61));
        assert(s.m_displays[1].pending_removals.empty() && layer->visible);
        s.AddLayerToDisplayStack(92, 61);
        assert(s.m_displays[0].pending_removals.contains(61));
        s.gpu.ready = true;
        s32 interval = 0;
        f32 speed = 0;
        assert(!s.ComposeDisplay(&interval, &speed, 91));
        assert(s.m_displays[0].stack.layers.empty());
        assert(s.m_displays[1].stack.layers.size() == 1);
        assert((s.events == std::vector<std::string>{"try", "try"}));
        assert(s.ComposeDisplay(&interval, &speed, 92));
        assert(s.events.back() == "compose");
        s.RemoveLayerFromDisplayStack(92, 61);
        assert(s.m_displays[1].stack.layers.empty());
        assert(s.events.back() == "release:61");
        assert(std::count(s.events.begin(), s.events.end(), "release:61") == 1);
    }
    {
        // Pending close is scoped to the display. Reopening on display 91
        // must not cancel the pending close of the same layer on 92.
        SurfaceFlinger s;
        s.AddDisplay(91);
        s.AddDisplay(92);
        auto layer = std::make_shared<Layer>(Layer{62});
        s.m_layers.layers.push_back(layer);
        s.AddLayerToDisplayStack(91, 62);
        s.AddLayerToDisplayStack(92, 62);
        s.gpu.ready = false;
        s.RemoveLayerFromDisplayStack(91, 62);
        s.RemoveLayerFromDisplayStack(92, 62);
        s.AddLayerToDisplayStack(91, 62);
        assert(s.m_displays[0].pending_removals.empty());
        assert(s.m_displays[1].pending_removals.contains(62));
        assert(layer->visible);
        s.gpu.ready = true;
        s32 interval = 0;
        f32 speed = 0;
        assert(!s.ComposeDisplay(&interval, &speed, 92));
        assert(s.m_displays[0].stack.layers.size() == 1);
        assert(std::count(s.events.begin(), s.events.end(), "release:62") == 0);
        s.RemoveLayerFromDisplayStack(91, 62);
        assert(std::count(s.events.begin(), s.events.end(), "release:62") == 1);
    }

    {
        // Display teardown is not the final owner of a shared layer.
        // Destroying one display must retain the acquired buffer for the
        // other display; only the last removed display releases it once.
        SurfaceFlinger s;
        s.AddDisplay(93);
        s.AddDisplay(94);
        auto layer = std::make_shared<Layer>(Layer{63});
        s.m_layers.layers.push_back(layer);
        s.AddLayerToDisplayStack(93, 63);
        s.AddLayerToDisplayStack(94, 63);
        s.RemoveDisplay(93);
        assert(s.m_displays.size() == 1 && s.m_displays[0].id == 94);
        assert((s.events == std::vector<std::string>{"wait"}));
        s.RemoveDisplay(94);
        assert(s.m_displays.empty());
        assert((s.events == std::vector<std::string>{
            "wait", "wait", "release:63"}));
    }
    {
        // The global stop token runs before gpu_core.reset. A guest buffer
        // remains owned until the final service destructor, not callback.
        SurfaceFlinger s;
        s.AddDisplay(95);
        s.attach(95, 71);
        s.gpu.ready = false;
        s.m_system.shutting_down = true;
        s.RemoveLayerFromDisplayStack(95, 71);
        assert(s.m_displays[0].pending_removals.contains(71));
        assert(s.events.empty());
        s32 interval = 0;
        f32 speed = 0;
        assert(!s.ComposeDisplay(&interval, &speed, 95));
        assert(s.events.empty());
        s.RemoveDisplay(95);
        assert(s.m_displays.size() == 1 && s.events.empty());
        s.MarkGpuRetiredForServiceTeardown();
        s.RemoveDisplay(95);
        assert(s.m_displays.empty());
        assert((s.events == std::vector<std::string>{"release:71"}));
    }
    {
        // A service lifetime ending without global shutdown must still
        // wait on the actual GPU owner, not claim backend retirement.
        SurfaceFlinger s;
        s.AddDisplay(96);
        s.attach(96, 72);
        s.MarkGpuRetiredForServiceTeardown();
        assert(!s.m_gpu_retired_for_service_teardown);
        s.RemoveDisplay(96);
        assert((s.events == std::vector<std::string>{"wait", "release:72"}));
    }
    std::puts("SURFACE_DEFERRED_VULKAN_RETIREMENT_PASS");
    std::puts("SURFACE_LIFECYCLE_HOST_PASS actual source method bodies, acquired-slot cleanup and fence order");
}
'''

with tempfile.TemporaryDirectory(prefix="eden-surface-lifecycle-") as tmp:
    stage = Path(tmp)
    (stage / "GIT-COMMIT").write_text(module.EDEN_COMMIT + "\n")
    target = stage / module.PATH
    target.parent.mkdir(parents=True)
    target.write_bytes(original)
    composer_target = stage / module.COMPOSER_PATH
    composer_target.parent.mkdir(parents=True, exist_ok=True)
    composer_target.write_bytes(composer_original)
    module.install(stage)
    assert composer_target.read_bytes() == composer_active
    assert target.read_bytes() == active
    assert composer_target.read_bytes() == composer_active
    module.install(stage)
    # Canonical encore-active owners are authoritative for the disposable
    # pinned scratch tree. Exercise predecessor and arbitrary stale scratch
    # bytes, then require deterministic replacement plus idempotence.
    dedup_guard = """    if (const auto attached = std::find_if(
            display->stack.layers.begin(), display->stack.layers.end(),
            [consumer_binder_id](const auto& layer) {
                return layer->consumer_id == consumer_binder_id;
            }); attached != display->stack.layers.end()) {
        // A close/reopen race cancels only this display's pending
        // removal; other displays retain their own lifecycle.
        if (*attached == layer) {
            display->pending_removals.erase(consumer_binder_id);
        }
        return;
    }

"""
    display_guard = (
        "    // A display ID must identify exactly one stack and buffer owner.\n"
        "    if (FindDisplay(display_id) != nullptr) {\n"
        "        return;\n"
        "    }\n"
    )
    assert source.count(dedup_guard) == 1
    assert source.count(display_guard) == 1
    for predecessor in (
        source.replace(dedup_guard, "").replace(display_guard, "").encode(),
        source.replace(display_guard, "").encode(),
        b"unexpected stale scratch source",
    ):
        target.write_bytes(predecessor)
        module.install(stage)
        assert target.read_bytes() == active
        assert composer_target.read_bytes() == composer_active
    composer_target.write_bytes(b"unexpected stale composer scratch source")
    module.install(stage)
    assert composer_target.read_bytes() == composer_active
    assert target.read_bytes() == active
    module.install(stage)
    unit = stage / "test.cpp"
    binary = stage / "test"
    unit.write_text(mock + methods + checks)
    env = os.environ.copy()
    if sys.platform == "darwin":
        # Older Apple linker cannot parse the SDK v27 architecture tags.
        for name in ("MacOSX15.4.sdk", "MacOSX15.sdk"):
            candidate = Path("/Library/Developer/CommandLineTools/SDKs") / name
            if candidate.is_dir():
                env["SDKROOT"] = str(candidate)
                break
    subprocess.run(["c++", "-std=c++20", "-O1", "-Wall", "-Wextra", "-Werror",
                    str(unit), "-o", str(binary)], check=True, timeout=50, env=env)
    subprocess.run([str(binary)], check=True, timeout=10)

# Exercise the precise CacheFramebufferLocked implementation that ships to
# the PS5. Reuse of a still-acquired slot is valid; a RELEASED slot must not
# appear in another layer's new composite when acquire fails.
def extract_composer(name: str) -> str:
    marker = "HardwareComposer::CacheStatus HardwareComposer::" + name + "("
    assert composer_source.count(marker) == 1
    first = composer_source.index(marker)
    opening = composer_source.index("{", first)
    depth = 0
    for end in range(opening, len(composer_source)):
        if composer_source[end] == "{":
            depth += 1
        elif composer_source[end] == "}":
            depth -= 1
            if depth == 0:
                return composer_source[first:end + 1]
    raise AssertionError("Unterminated HardwareComposer native implementation")

composer_method = extract_composer("CacheFramebufferLocked")
assert "if (it->second.is_acquired)" in composer_method
assert "return CacheStatus::CachedBufferReused;" in composer_method
assert "return CacheStatus::NoBufferAvailable;" in composer_method
assert "this->TryAcquireFramebufferLocked(layer, it->second)" in composer_method
compose_real = composer_source.split("u32 HardwareComposer::ComposeLocked(", 1)[1]
assert compose_real.index("if (result == CacheStatus::NoBufferAvailable)") < compose_real.index("const auto& igbp_buffer = *item.graphic_buffer;")
composer_fixture = r"""
#include <cassert>
#include <cstdint>
#include <cstdio>
#include <map>
using ConsumerId = std::int32_t;
struct Layer {};
class HardwareComposer {
public:
    enum class CacheStatus : std::uint32_t {
        NoBufferAvailable, BufferAcquired, CachedBufferReused
    };
    struct Framebuffer {
        int item{-1};
        bool is_acquired{};
    };
    std::map<ConsumerId, Framebuffer> m_framebuffers;
    bool next_available{};
    int next_item{10};
    unsigned attempts{};
    bool TryAcquireFramebufferLocked(Layer&, Framebuffer& framebuffer) {
        ++attempts;
        if (!next_available) return false;
        framebuffer.is_acquired = true;
        framebuffer.item = next_item++;
        next_available = false;
        return true;
    }
    CacheStatus CacheFramebufferLocked(Layer&, ConsumerId);
};
""" + composer_method + r"""
int main() {
    HardwareComposer h;
    Layer layer;
    using Status = HardwareComposer::CacheStatus;
    // First acquire failure must not invent a cached frame.
    assert(h.CacheFramebufferLocked(layer, 7) == Status::NoBufferAvailable);
    assert(h.m_framebuffers.empty());
    h.next_available = true;
    assert(h.CacheFramebufferLocked(layer, 7) == Status::BufferAcquired);
    assert(h.m_framebuffers[7].item == 10 && h.m_framebuffers[7].is_acquired);
    unsigned acquired_calls = h.attempts;
    // Reusing an acquired image is valid until its release.
    assert(h.CacheFramebufferLocked(layer, 7) == Status::CachedBufferReused);
    assert(h.attempts == acquired_calls);
    // Releasing to the producer revokes permission to sample stale memory.
    h.m_framebuffers[7].is_acquired = false;
    assert(h.CacheFramebufferLocked(layer, 7) == Status::NoBufferAvailable);
    assert(h.m_framebuffers[7].item == 10 && !h.m_framebuffers[7].is_acquired);
    assert(h.CacheFramebufferLocked(layer, 7) == Status::NoBufferAvailable);
    // A fresh, valid producer buffer restores the regular presentation path.
    h.next_available = true;
    assert(h.CacheFramebufferLocked(layer, 7) == Status::BufferAcquired);
    assert(h.m_framebuffers[7].item == 11 && h.m_framebuffers[7].is_acquired);
    // Separate layer never inherits an old cached acquisition.
    assert(h.CacheFramebufferLocked(layer, 8) == Status::NoBufferAvailable);
    h.next_available = true;
    assert(h.CacheFramebufferLocked(layer, 8) == Status::BufferAcquired);
    assert(h.m_framebuffers[8].item == 12 && h.m_framebuffers[7].item == 11);
    std::puts("HARDWARE_COMPOSER_RELEASED_FRAME_HOST_PASS");
}
"""
with tempfile.TemporaryDirectory(prefix="eden-composer-released-frame-") as tmp:
    stage = Path(tmp)
    unit = stage / "hardware_composer.cpp"
    unit.write_text(composer_fixture)
    for opt in ("-O0", "-O2"):
        exe = stage / ("hardware_composer" + opt)
        subprocess.run(["c++", "-std=c++20", opt, "-Wall", "-Wextra", "-Werror",
                        "-fsanitize=undefined", "-fno-sanitize-recover=all",
                        str(unit), "-o", str(exe)], check=True, timeout=45)
        subprocess.run([str(exe)], check=True, timeout=15)
        print("COMPOSER_RELEASED_FRAME_NATIVE_HOST_PASS", opt)

# Reuse the real native Composer implementation for a full multi-layer
# acquisition -> release -> presentation regression, not only a status mock.
subprocess.run([sys.executable, str(ROOT / "tools/check-native-hardware-composer-liveness-host.py")], check=True, timeout=110)

print("SURFACE_LIFECYCLE_COMPILER_INPUT_PASS full versioned source, pinned input and conflict rejection")
