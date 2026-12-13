#!/usr/bin/env python3
"""Verify selected Vulkan first-use shader completion ownership.

Extracts the actual early-construction RAII guard from the maintained C++
constructor. Host scenarios cover setup failures, queue failures, synchronous
and asynchronous worker completion. This is a source-contract/host proof only,
not a complete native pipeline compilation or a PS5 frame-time result.
"""
from pathlib import Path
import shutil
import subprocess
import tempfile

root = Path(__file__).resolve().parents[1]
source = (root / "vendor/encore-active/eden/src/video_core/renderer_vulkan/vk_graphics_pipeline_cost.cpp").read_text()
begin = source.index("GraphicsPipeline::GraphicsPipeline(")
end = source.index("\nvoid GraphicsPipeline::AddTransition(", begin)
ctor = source[begin:end]

mark = """    if (shader_notify) {
        shader_notify->MarkShaderBuilding();
    }
"""
guard_begin = ctor.index("    bool build_handed_off = false;")
# A new forced-MSAA renderpass admission follows this RAII block in
# production. Extract ONLY the bounded SCOPE_EXIT guard into the mock.
# Treat the actual new renderpass owner as a separate positive source
# contract: the worker still must never race its creation.
guard_end = ctor.index("    };\n", guard_begin) + len("    };\n")
guard = ctor[guard_begin:guard_end]
renderpass_setup = ctor[guard_end:ctor.index("    for (size_t stage = 0;", guard_end)]
assert renderpass_setup.count("if (key.state.forced_color_resolve)") == 1
assert "native_render_pass = render_pass_cache.Get(MakeRenderPassKey(key.state, device));" in renderpass_setup
assert ctor.index("native_render_pass = render_pass_cache.Get(") < ctor.index("    for (size_t stage = 0;")
assert ctor.count(mark) == 1
assert "SCOPE_EXIT {" in guard
assert "if (!build_handed_off && shader_notify)" in guard
assert "shader_notify->MarkShaderComplete();" in guard
assert ctor.count("build_handed_off = true;") == 2
assert ctor.index("configure_func = ConfigureFunc(spv_modules, stage_infos);") < (
    ctor.index("worker_thread->QueueWork(")
)
assert ctor.index("configure_func = ConfigureFunc(spv_modules, stage_infos);") < (
    ctor.index("    if (worker_thread) {")
)
assert ctor.index("build_handed_off = true;") > ctor.index("worker_thread->QueueWork(")
# First-use builders are now claimed by RunBuild() whether queued or inline.
# Keep the construction/notification handoff ordering, without relying on
# the historical synchronous func() comment removed by the upstream adaptation.
assert "build_task = std::move(func);" in ctor
assert "worker_thread->QueueWork([this, lease = build_queue_lifetime] {" in ctor
assert "std::scoped_lock lock{lease->mutex};" in ctor
assert "if (lease->destroyed) return;" in ctor
destructor = source.split("GraphicsPipeline::~GraphicsPipeline()", 1)[1]
assert destructor.index("build_condvar.wait") < destructor.index(
    "build_queue_lifetime->destroyed = true;")
assert ctor.index("build_task = std::move(func);") < ctor.index("    if (worker_thread) {")
assert ctor.index("build_handed_off = true;") < ctor.index("    } else {\n        build_handed_off = true;\n        RunBuild();")
assert ctor.count("RunBuild();") >= 2

# The exact real guard, including its destructor lambda, is compiled. Only
# descriptor preparation and worker queue ownership are stand-ins.
# A ready build may release cache-owner lifetime before the builder worker
# returns. The active native C++ and generated counterpart must drop their
# member-held callable before invoking the completion-publishing callback.
for owner in ("vk_graphics_pipeline_cost.cpp", "vk_compute_pipeline_cost.cpp"):
    compiled_owner = (root / "vendor/encore-active/eden/src/video_core/renderer_vulkan" / owner).read_text()
    callback = compiled_owner.split("::RunBuild() {", 1)[1].split("\n}", 1)[0]
    assert "auto task = std::move(build_task);" in callback, owner
    assert "build_task = nullptr;\n    task();" in callback, owner
    assert "build_task();\n    build_task = nullptr;" not in callback, owner


host = r"""
#include <cassert>
#include <cstdio>
#include <functional>
#include <stdexcept>
#include <type_traits>
#include <utility>
struct Maker {};
template<class F> struct ScopeGuard {
    F f;
    ~ScopeGuard() { f(); }
};
template<class F> ScopeGuard<std::decay_t<F>> operator+(Maker, F&& f) {
    return {std::forward<F>(f)};
}
#define SCOPE_EXIT auto _guard = Maker{} + [&]
struct Notify {
    int building{}, complete{}, outstanding{};
    void MarkShaderBuilding() { ++building; ++outstanding; }
    void MarkShaderComplete() {
        ++complete;
        --outstanding;
        assert(outstanding >= 0);
    }
};
struct Queue {
    std::function<void()> work;
    bool fail{};
    void QueueWork(std::function<void()> job) {
        if (fail) throw std::runtime_error("queue");
        work = std::move(job);
    }
};
struct Case {
    bool setup_fail{}, configure_fail{}, async{}, build_fail{}, queue_fail{};
};
void Setup(Notify* shader_notify, Queue& queue, Case test) {
MARK
#ifndef NEGATIVE_CONTROL
GUARD
#else
    [[maybe_unused]] bool build_handed_off = false;
#endif
    if (test.setup_fail) throw std::runtime_error("setup");
    if (test.configure_fail) throw std::runtime_error("configure");
    const auto build = [shader_notify, fail = test.build_fail] {
        // The real worker uses its own SCOPE_EXIT to publish completion even
        // when Validate/MakePipeline throws; preserve that one-shot contract.
        if (shader_notify) shader_notify->MarkShaderComplete();
        if (fail) return;
    };
    if (test.async) {
        queue.fail = test.queue_fail;
        queue.QueueWork(build);
        build_handed_off = true;
    } else {
        build_handed_off = true;
        build();
    }
}
void try_setup(Notify& notify, Queue& queue, Case test) {
    try { Setup(&notify, queue, test); }
    catch (const std::runtime_error&) {}
}
int main() {
#ifdef NEGATIVE_CONTROL
    Notify n; Queue q;
    try_setup(n, q, {.setup_fail=true});
    assert(n.building == 1 && n.outstanding == 1 && n.complete == 0);
    std::puts("OLD_SHADER_NOTIFY_LEAK_REPRODUCED");
#else
    for (Case test : {
        Case{.setup_fail=true}, Case{.configure_fail=true},
        Case{.async=true, .queue_fail=true},
        Case{}, Case{.build_fail=true},
        Case{.async=true}, Case{.async=true, .build_fail=true}
    }) {
        Notify n; Queue q;
        try_setup(n, q, test);
        const bool deferred = test.async && !test.setup_fail &&
                              !test.configure_fail && !test.queue_fail;
        if (deferred) {
            assert(n.outstanding == 1 && n.complete == 0);
            assert(static_cast<bool>(q.work));
            q.work();
        }
        assert(n.building == 1 && n.outstanding == 0 && n.complete == 1);
    }
    Queue no_notify;
    Setup(nullptr, no_notify, {.async=true});
    assert(static_cast<bool>(no_notify.work));
    no_notify.work();
    std::puts("PIPELINE_BUILD_HANDOFF_HOST_PASS");
#endif
}
"""
host = host.replace("MARK", mark).replace("GUARD", guard)

compiler = shutil.which("clang++") or shutil.which("g++") or shutil.which("c++")
assert compiler, "C++20 compiler missing"
with tempfile.TemporaryDirectory(prefix="eden-pipeline-handoff-") as temp:
    cpp = Path(temp) / "handoff.cpp"
    cpp.write_text(host)
    for opt in ("-O0", "-O2"):
        flags = [compiler, "-std=c++20", opt, "-Wall", "-Wextra", "-Werror",
                 "-fsanitize=undefined", "-fno-sanitize-recover=all"]
        for negative in (False, True):
            exe = Path(temp) / ("handoff" + opt + ("old" if negative else "new"))
            cmd = [*flags, *(["-DNEGATIVE_CONTROL=1"] if negative else []),
                   str(cpp), "-o", str(exe)]
            built = subprocess.run(cmd, capture_output=True, text=True, timeout=45)
            assert built.returncode == 0, (opt, built.stderr[-3000:])
            run = subprocess.run([str(exe)], capture_output=True, text=True, timeout=15)
            expect = "OLD_SHADER_NOTIFY_LEAK_REPRODUCED" if negative else (
                "PIPELINE_BUILD_HANDOFF_HOST_PASS")
            assert run.returncode == 0 and expect in run.stdout, (
                opt, negative, run.stdout, run.stderr[-3000:])
            print("VULKAN_PIPELINE_BUILD_HANDOFF_PASS", opt,
                  "previous-leak" if negative else "maintained-scenarios")
