#!/usr/bin/env python3
"""Validate release/acquire pipeline readiness on both native Vulkan paths.

Extracts the real pre-wait guard from the maintained graphics and compute
translation units. Host C++20 ASan/UBSan exercises already-built and racing
builder paths with shared non-atomic payload. Does NOT prove PS5 FPS.
"""
from pathlib import Path
import shutil
import subprocess
import tempfile

ROOT=Path(__file__).resolve().parents[1]
FILES=(
    ROOT/"vendor/encore-active/eden/src/video_core/renderer_vulkan/vk_compute_pipeline_cost.cpp",
    ROOT/"vendor/encore-active/eden/src/video_core/renderer_vulkan/vk_graphics_pipeline_cost.cpp",
)
FAST=(ROOT/".github/workflows/encore-core-fast-gate.yml").read_text()
FULL=(ROOT/".github/workflows/encore-core-preflight.yml").read_text()
SCRIPT="python3 -B tools/check-vulkan-pipeline-ready-publication-host.py"
assert SCRIPT in FAST and SCRIPT in FULL
GUARD="    if (!is_built.load(std::memory_order_acquire)) {"
for path in FILES:
    text=path.read_text()
    # Both owners now join their queued builder before closing its lifetime
    # lease. Keep the draw/dispatch acquire and destruction acquires distinct.
    is_graphics = path.name == "vk_graphics_pipeline_cost.cpp"
    assert text.count(GUARD) == 2, path
    if is_graphics:
        destroy = text[text.index("GraphicsPipeline::~GraphicsPipeline()"):
                       text.index("void GraphicsPipeline::QueueOptimizedPipeline(")]
        assert destroy.count(GUARD) == 1
        assert destroy.index("build_condvar.wait(build_lock") < destroy.index(
            "build_queue_lifetime->destroyed = true;") < destroy.index(
            "const auto state = optimize_state;")
        configure = text[text.index("bool GraphicsPipeline::ConfigureDraw("):
                         text.index("GraphicsPipeline::~GraphicsPipeline()")]
    else:
        destroy = text[text.index("ComputePipeline::~ComputePipeline()"):
                       text.index("void ComputePipeline::RunBuild()")]
        assert destroy.count(GUARD) == 1
        assert destroy.index("build_condvar.wait(lock") < destroy.index(
            "build_queue_lifetime->destroyed = true;")
        configure = text[text.index("bool ComputePipeline::Configure("):]
    assert configure.count(GUARD) == 1, path
    assert text.count("is_built.store(true, std::memory_order_release);")==1,path
    assert "if (!is_built.load(std::memory_order::relaxed)) {" not in text,path
    # A thread that observes ready must acquire the pipeline before BindPipeline.
    assert text.index("is_built.store(true, std::memory_order_release);") < text.index(GUARD)
    assert "build_condvar.wait(lock, [this] { return is_built.load(std::memory_order::relaxed); });" in text


# The portable graphics and compute constructors share the same ownership
# contract. Keep the existing native runtime publication witness intact.
PORTABLE=tuple(path.with_name(path.name.replace("_cost.cpp",".cpp")) for path in FILES)
for path in PORTABLE:
    source=path.read_text()
    ctor=source[source.index("::"+("GraphicsPipeline" if "graphics" in path.name else "ComputePipeline")+"("):]
    ctor=ctor[:ctor.index("\n}\n")]
    before=ctor.index("bool build_handed_off = false;")
    guard=ctor.index("if (!build_handed_off && shader_notify)")
    layout=ctor.index("DescriptorLayoutBuilder builder")
    worker=ctor.index("auto func{")
    completion=ctor.index("is_built.store(true, std::memory_order_release);",worker)
    notify=ctor.index("build_condvar.notify_all();",completion)
    queue=ctor.index("->QueueWork",notify)
    handoff=ctor.index("build_handed_off = true;",queue)
    assert before < guard < layout < worker < completion < notify < queue < handoff,path
    assert ctor.count("shader_notify->MarkShaderComplete();")==2,path
    assert "catch (const std::exception& exception)" in ctor and "catch (...)" in ctor,path
    assert "pipeline_statistics && pipeline" in ctor,path
    assert "build_condvar.notify_one()" not in ctor,path
    if "graphics" in path.name:
        assert ctor.index("configure_func = ConfigureFunc(") < queue,path
    else:
        assert "if (is_built.load(std::memory_order_acquire) && !pipeline)" in source,path
print("ENCORE_PORTABLE_PIPELINE_COMPLETION_SOURCE_PASS sources=2")

CPP=r"""
#include <atomic>
#include <cassert>
#include <condition_variable>
#include <cstdint>
#include <cstdio>
#include <mutex>
#include <thread>
struct TestPipeline {
    std::atomic_bool is_built{false};
    std::mutex build_mutex;
    std::condition_variable build_condvar;
    std::uint64_t handle{};
    unsigned took_wait_path{};
    void Build() {
        handle=0x8a55ff0011223344ULL;
        {
            std::scoped_lock lock{build_mutex};
            is_built.store(true, std::memory_order_release);
        }
        build_condvar.notify_all();
    }
    void WaitReady() {
GUARD_INJECT
            ++took_wait_path;
            std::unique_lock lock{build_mutex};
            build_condvar.wait(lock, [this] {
                return is_built.load(std::memory_order_relaxed);
            });
        }
        assert(handle==0x8a55ff0011223344ULL);
    }
};
int main(){
    constexpr unsigned repeats=192;
    unsigned fast{},wait{};
    for(unsigned i=0;i<repeats;++i){
        TestPipeline p;
        p.Build();
        p.WaitReady();
        assert(p.took_wait_path==0);
        ++fast;
    }
    for(unsigned i=0;i<repeats;++i){
        TestPipeline p;
        std::thread worker([&]{p.WaitReady();});
        // Ensure the waiter can actually block and then be notified;
        // immediate publication is also a correct race outcome.
        std::this_thread::yield();
        p.Build();
        worker.join();
        if(p.took_wait_path) ++wait;
    }
    assert(fast==repeats);
    std::printf("VULKAN_PIPELINE_PUBLICATION_PASS ready=%u racing=%u slow=%u\n",
                fast,repeats,wait);
}
""".replace("GUARD_INJECT",GUARD)
compiler=shutil.which("clang++-18") or shutil.which("clang++") or shutil.which("g++")
assert compiler
with tempfile.TemporaryDirectory(prefix="encore-vk-pipeline-ready-") as tmp:
    path=Path(tmp)/"ready.cpp"
    target=Path(tmp)/"ready"
    path.write_text(CPP)
    subprocess.run([compiler,"-std=c++20","-O1","-g","-Wall","-Wextra",
                    "-Werror","-pthread","-fsanitize=address,undefined",
                    "-fno-sanitize-recover=all",str(path),"-o",str(target)],
                   check=True,timeout=90)
    subprocess.run([str(target)],check=True,timeout=30)
print("ENCORE_VULKAN_PIPELINE_PUBLICATION_HOST_PASS sources=2 gpu_console_unmeasured=1")
