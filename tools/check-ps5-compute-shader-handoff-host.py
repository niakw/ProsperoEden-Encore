#!/usr/bin/env python3
"""Source-extracted compute ShaderNotify transfer, failure-before/pass-after host."""
from pathlib import Path
import shutil
import subprocess
import tempfile

root = Path(__file__).resolve().parents[1]
src = (root / "vendor/encore-active/eden/src/video_core/renderer_vulkan/vk_compute_pipeline_cost.cpp").read_text()
gen = (root / "tools/prepare-vulkan-port.py").read_text()
ctor = src[src.index("ComputePipeline::ComputePipeline("):src.index("void ComputePipeline::PreflightDescriptorScratch()")]
mark = """    if (shader_notify) {
        shader_notify->MarkShaderBuilding();
    }
"""
assert ctor.count(mark) == 1
a = ctor.index("#ifdef PS5_NATIVE\n    // Layout setup and worker queue admission")
b = ctor.index("#endif\n", a) + len("#endif\n")
guard = ctor[a:b]
start = "    build_task = std::move(func);\n    if (thread_worker) {"
i = ctor.index(start)
# The selected native ComputePipeline now defines a destructor between
# the constructor and RunBuild, to retire late queued callbacks. Extract the
# constructor handoff only; the destructor has its own lifetime replay.
j = ctor.index("\n}\n\nComputePipeline::~ComputePipeline()", i)
handoff = ctor[i:j]
assert "if (!build_handed_off && shader_notify)" in guard
assert handoff.count("build_handed_off = true;") == 2
assert handoff.index("build_task = std::move(func);") < handoff.index("if (thread_worker)")
assert handoff.index("pending_first_use_compute_builds.fetch_add(1, std::memory_order_release);") < handoff.index("thread_worker->QueueWork([this, lease = build_queue_lifetime]")
assert handoff.index("thread_worker->QueueWork([this, lease = build_queue_lifetime]") < handoff.index("build_handed_off = true;")
# A GPU FIFO callback may take RunBuild first. Count the actual builder, not
# the queued ticket whose early return would admit speculative optimization.
assert handoff.count("pending_first_use_compute_builds.fetch_sub(1, std::memory_order_release);") == 1
assert "thread_worker->QueueWork([this, lease = build_queue_lifetime] {" in handoff
assert "std::scoped_lock lock{lease->mutex};" in handoff
assert "if (lease->destroyed) return;" in handoff
assert handoff.index("std::scoped_lock lock{lease->mutex};") < handoff.index(
    "if (lease->destroyed) return;") < handoff.index("RunBuild();")
func = ctor[ctor.index("    auto func{["):i]
builder_scope = func[func.index("        SCOPE_EXIT {"):func.index("        };", func.index("        SCOPE_EXIT {")) + len("        };")]
assert builder_scope.count("pending_first_use_compute_builds.fetch_sub(1, std::memory_order_release);") == 1
assert "if (counted_first_use)" in builder_scope
assert func.index("pending_first_use_compute_builds.fetch_sub(1, std::memory_order_release);") < func.index(
    '::Eden::Performance::ProbeSchedulerOnce("VkPipelineBuilder")')
assert ctor.count("pending_first_use_compute_builds.fetch_sub(1, std::memory_order_release);") == 2
assert handoff.count("RunBuild();") >= 2
assert "F07 counted compute worker handoff" in gen
assert "F07 compute shader build notification unwind" in gen
assert "F07 compute worker completion ownership transfer" in gen

test = r"""
#include <atomic>
#include <cassert>
#include <cstdio>
#include <functional>
#include <memory>
#include <mutex>
#include <stdexcept>
#include <type_traits>
#include <utility>
std::atomic<unsigned> pending_first_use_compute_builds{0};
struct Maker {};
template<class F> struct ScopeGuard { F f; ~ScopeGuard() { f(); } };
template<class F> ScopeGuard<std::decay_t<F>> operator+(Maker, F&& f) {
    return {std::forward<F>(f)};
}
#define SCOPE_EXIT auto _scope = Maker{} + [&]
struct Notify {
    int start{}, done{}, pending{};
    void MarkShaderBuilding() { ++start; ++pending; }
    void MarkShaderComplete() { ++done; assert(pending > 0); --pending; }
};
struct Worker {
    std::function<void()> job;
    bool reject{};
    void QueueWork(std::function<void()> fn) {
        if (reject) throw std::runtime_error("queue");
        job = std::move(fn);
    }
};
struct BuildQueueLifetime {
    std::mutex mutex;
    bool destroyed{};
};
struct Harness {
    std::shared_ptr<BuildQueueLifetime> build_queue_lifetime =
        std::make_shared<BuildQueueLifetime>();
    Notify* shader_notify{};
    Worker* thread_worker{};
    std::function<void()> build_task;
    std::atomic_bool build_claimed{false};

    void RunBuild() {
        if (build_claimed.exchange(true, std::memory_order_acq_rel)) return;
        auto task=std::move(build_task);
        build_task=nullptr;
        task();
    }

    void Build(bool fail_setup) {
MARK
#ifndef OLD_BUG
GUARD
#else
        [[maybe_unused]] bool build_handed_off = false;
#endif
        if (fail_setup) throw std::runtime_error("layout");
        auto func = [this, counted_first_use = (thread_worker != nullptr)] {
BUILDER_SCOPE
            if (shader_notify) shader_notify->MarkShaderComplete();
        };
HANDOFF
    }
};
void Try(Notify* n, Worker* w, bool setup) {
    Harness harness;
    harness.shader_notify = n;
    harness.thread_worker = w;
    try { harness.Build(setup); } catch (const std::runtime_error&) {}
}
int main() {
#ifdef OLD_BUG
    Notify old;
    Try(&old, nullptr, true);
    assert(old.start == 1 && old.done == 0 && old.pending == 1);
    std::puts("COMPUTE_NOTIFY_LEAK_BEFORE");
#else
    Notify a;
    Try(&a, nullptr, false);
    assert(a.start == 1 && a.done == 1 && a.pending == 0);
    Notify b;
    Try(&b, nullptr, true);
    assert(b.start == 1 && b.done == 1 && b.pending == 0);
    Worker bad;
    bad.reject = true;
    Notify c;
    Try(&c, &bad, false);
    assert(c.start == 1 && c.done == 1 && c.pending == 0 && !bad.job);
    assert(pending_first_use_compute_builds.load() == 0);
    Worker good;
    Notify d;
    Harness deferred;
    deferred.shader_notify = &d;
    deferred.thread_worker = &good;
    deferred.Build(false);
    assert(d.start == 1 && d.done == 0 && d.pending == 1 && good.job);
    assert(pending_first_use_compute_builds.load() == 1);
    good.job();
    assert(d.done == 1 && d.pending == 0);
    assert(pending_first_use_compute_builds.load() == 0);
    Worker empty;
    Harness no_notify;
    no_notify.thread_worker = &empty;
    no_notify.Build(false);
    assert(empty.job);
    empty.job();
    assert(pending_first_use_compute_builds.load() == 0);
    std::puts("COMPUTE_NOTIFY_HANDOFF_PASS");
#endif
}
"""
# Replace standalone placeholders only: never rewrite result strings containing HANDOFF.
test = (test.replace("\nMARK\n", "\n" + mark)
            .replace("\nGUARD\n", "\n" + guard)
            .replace("\nHANDOFF\n", "\n" + handoff + "\n")
            .replace("\nBUILDER_SCOPE\n", "\n" + builder_scope + "\n"))
compiler = shutil.which("clang++") or shutil.which("g++") or shutil.which("c++")
assert compiler, "C++20 compiler required"
with tempfile.TemporaryDirectory(prefix="eden-compute-notify-") as directory:
    path = Path(directory) / "notify.cpp"
    path.write_text(test)
    for opt in ("-O0", "-O2"):
        for old in (True, False):
            exe = Path(directory) / (opt[1:] + ("-old" if old else "-fixed"))
            subprocess.run([compiler, "-std=c++20", opt, "-DPS5_NATIVE",
                            "-Wall", "-Wextra", "-Werror", "-fsanitize=undefined",
                            "-fno-sanitize-recover=all",
                            *([] if not old else ["-DOLD_BUG"]), str(path), "-o", str(exe)],
                           check=True, timeout=40)
            result = subprocess.run([str(exe)], capture_output=True, text=True,
                                    check=True, timeout=15)
            assert ("COMPUTE_NOTIFY_LEAK_BEFORE" if old else
                    "COMPUTE_NOTIFY_HANDOFF_PASS") in result.stdout
print("F07_COMPUTE_NOTIFY_HANDOFF_PASS before=leak after=balanced O0=1 O2=1")
