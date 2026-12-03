#!/usr/bin/env python3
"""F07: compile the exact active async pipeline cache flush scheduling method.

Verify normal save, serialization failure, driver read failure and worker
enqueue failure can never strand flush_in_flight, while unchanged rate-limits
are preserved. The release always uses the same native worker and cache.
"""
from pathlib import Path
import shutil
import subprocess
import tempfile

root=Path(__file__).resolve().parents[1]
source=(root/"vendor/encore-active/eden/src/video_core/renderer_vulkan/vk_pipeline_cache_cost.cpp").read_text()
generator=(root/"tools/prepare-vulkan-port.py").read_text()
begin="void PipelineCache::QueueVulkanPipelineCacheFlush() {"
end="\n\nGraphicsPipeline* PipelineCache::CurrentGraphicsPipelineSlowPath() {"
assert source.count(begin)==1 and source.count(end)==1
method=begin+source.split(begin,1)[1].split(end,1)[0]
assert method.count("flush_in_flight.store(false, std::memory_order_release)") == 2
assert "pipelines_since_flush = VULKAN_CACHE_FLUSH_PIPELINES;" in method
# Three independent owner-thread restore sites: atomic worker-failure handoff,
# ordinary enqueue exception and unknown enqueue exception. The worker must
# never write the non-atomic counter directly.
assert method.count("pipelines_since_flush = VULKAN_CACHE_FLUSH_PIPELINES;") == 3
owner_handoff = method.split("flush_worker_failed.exchange(false, std::memory_order_acq_rel)", 1)[1].split("#endif", 1)[0]
assert owner_handoff.count("pipelines_since_flush = VULKAN_CACHE_FLUSH_PIPELINES;") == 1
assert method.split("serialization_thread.QueueWork(", 1)[1].split("    } catch (const std::exception& error) {", 1)[0].count(
    "pipelines_since_flush = VULKAN_CACHE_FLUSH_PIPELINES;") == 0
assert method.count("flush_in_flight.store(false, std::memory_order_release);") == 2
assert "struct ReleaseFlush" in method and "catch (const std::exception& error)" in method
assert "flush_worker_failed.exchange(false, std::memory_order_acq_rel)" in method
assert method.count("flush_worker_failed.store(true, std::memory_order_release)") == 3
assert method.index("pending_first_use_graphics_builds.load(") < method.index("SerializeVulkanPipelineCache(")
assert method.index("pending_first_use_compute_builds.load(") < method.index("SerializeVulkanPipelineCache(")
header=(root/"vendor/encore-active/eden/src/video_core/renderer_vulkan/vk_pipeline_cache.h").read_text()
assert "std::atomic_bool flush_worker_failed{};" in header
for name in ("F07 driver cache worker failure owner handoff state",
             "F07 restore failed cache flush quota on GPU owner",
             "F07 publish driver cache worker failure atomically"):
    assert name in generator
assert "f07_flush_old" in generator and "f07_flush_new" in generator
assert "shader_source.count(f07_flush_old) != 1" in generator

code=r"""
#include <atomic>
#include <cassert>
#include <chrono>
#include <cstddef>
#include <functional>
#include <stdexcept>
#include <string>
#include <utility>
#define Render_Vulkan 1
template<class... Ts> void fake_log(Ts&&...) {}
#define LOG_WARNING(...) fake_log(__VA_ARGS__)
constexpr unsigned CACHE_VERSION=18;
constexpr size_t VULKAN_CACHE_FLUSH_PIPELINES=128;
constexpr size_t VULKAN_CACHE_FLUSH_MIN_SECONDS=30;
struct TestCache {
    bool throw_read{};
    bool throw_unknown{};
    unsigned reads{};
    void Read(size_t* n, void*) {
        ++reads;
        if(throw_unknown) throw 17;
        if(throw_read) throw std::runtime_error("read");
        *n=128;
    }
};
std::atomic<unsigned> pending_first_use_graphics_builds{0};
std::atomic<unsigned> pending_first_use_compute_builds{0};
struct SerializationThread {
    bool throw_enqueue{}, hold{};
    std::function<void()> pending;
    template<class F> void QueueWork(F fn) {
        if(throw_enqueue) throw std::runtime_error("enqueue");
        if(hold) { assert(!pending); pending=std::move(fn); }
        else fn();
    }
    void Run() { auto fn=std::move(pending); assert(fn); fn(); }
};
struct PipelineCache {
    bool use_vulkan_pipeline_cache{true};
    std::string vulkan_pipeline_cache_filename{"pipeline.bin"};
    std::atomic_bool flush_in_flight{false};
#ifdef PS5_NATIVE
    std::atomic_bool flush_worker_failed{false};
#endif
    size_t pipelines_since_flush{127};
    std::chrono::steady_clock::time_point last_flush{};
    std::atomic_size_t last_cache_size{0};
    SerializationThread serialization_thread;
    TestCache vulkan_pipeline_cache;
    bool throw_serialize{};
    bool soft_rejection{};
    void SerializeVulkanPipelineCache(const std::string&, TestCache& cache, unsigned) {
        if(throw_serialize) throw std::runtime_error("save");
#ifdef PS5_NATIVE
        if(soft_rejection) {
            flush_worker_failed.store(true, std::memory_order_release);
            return;
        }
        if(cache.throw_unknown) throw 17;
        if(cache.throw_read) throw std::runtime_error("read");
        last_cache_size.store(128, std::memory_order_relaxed);
#else
        (void)cache;
#endif
    }
    void QueueVulkanPipelineCacheFlush();
};
""" + method + r"""
int main() {
    PipelineCache normal;
    normal.QueueVulkanPipelineCacheFlush();
    assert(!normal.flush_in_flight.load());
    assert(normal.last_cache_size.load()==128);
#ifdef PS5_NATIVE
    assert(normal.vulkan_pipeline_cache.reads==0);
#else
    assert(normal.vulkan_pipeline_cache.reads==1);
#endif
    assert(normal.pipelines_since_flush==0);
    // Time gate must remain intact even after threshold reached.
    normal.pipelines_since_flush=127;
    normal.QueueVulkanPipelineCacheFlush();
    assert(normal.pipelines_since_flush==128);
    PipelineCache io;
    io.vulkan_pipeline_cache.throw_read=true;
    io.QueueVulkanPipelineCacheFlush();
    assert(!io.flush_in_flight.load());
#ifdef PS5_NATIVE
    assert(io.flush_worker_failed.load());
    io.vulkan_pipeline_cache.throw_read=false;
    io.QueueVulkanPipelineCacheFlush();
    assert(io.pipelines_since_flush==VULKAN_CACHE_FLUSH_PIPELINES+1);
    assert(io.last_cache_size.load()==0); // original time gate still active
    assert(!io.flush_worker_failed.load());
    io.last_flush-=std::chrono::seconds(31);
#else
    io.vulkan_pipeline_cache.throw_read=false;
    io.pipelines_since_flush=127;
    io.last_flush={};
#endif
    io.QueueVulkanPipelineCacheFlush();
    assert(io.last_cache_size==128);
    assert(io.pipelines_since_flush==0);
    PipelineCache save;
    save.throw_serialize=true;
    save.QueueVulkanPipelineCacheFlush();
    assert(!save.flush_in_flight.load());
#ifdef PS5_NATIVE
    assert(save.flush_worker_failed.load());
    save.throw_serialize=false;
    save.QueueVulkanPipelineCacheFlush();
    assert(save.pipelines_since_flush==VULKAN_CACHE_FLUSH_PIPELINES+1);
    save.last_flush-=std::chrono::seconds(31);
    save.QueueVulkanPipelineCacheFlush();
    assert(save.last_cache_size.load()==128);
    PipelineCache soft;
    soft.last_cache_size.store(64);
    soft.soft_rejection=true;
    soft.QueueVulkanPipelineCacheFlush();
    assert(!soft.flush_in_flight && soft.flush_worker_failed && soft.last_cache_size==64);
    assert(soft.vulkan_pipeline_cache.reads==0);
    soft.soft_rejection=false;
    soft.QueueVulkanPipelineCacheFlush();
    assert(soft.pipelines_since_flush==VULKAN_CACHE_FLUSH_PIPELINES+1);
    assert(soft.last_cache_size==64);
    soft.last_flush-=std::chrono::seconds(31);
    soft.QueueVulkanPipelineCacheFlush();
    assert(soft.last_cache_size==128 && soft.vulkan_pipeline_cache.reads==0);
    for(unsigned busy=1;busy<4;++busy) for(bool late:{false,true}) {
        PipelineCache deferred;
        deferred.last_cache_size.store(64);
        deferred.serialization_thread.hold=late;
        const auto set_busy=[&](bool on) {
            pending_first_use_graphics_builds.store(on && (busy&1));
            pending_first_use_compute_builds.store(on && (busy&2));
        };
        if(!late) set_busy(true);
        deferred.QueueVulkanPipelineCacheFlush();
        if(late) {
            assert(deferred.flush_in_flight);
            set_busy(true);
            deferred.serialization_thread.Run();
        }
        assert(!deferred.flush_in_flight && deferred.flush_worker_failed &&
               deferred.last_cache_size==64 && deferred.vulkan_pipeline_cache.reads==0);
        set_busy(false);
        deferred.serialization_thread.hold=false;
        deferred.QueueVulkanPipelineCacheFlush();
        assert(deferred.pipelines_since_flush==VULKAN_CACHE_FLUSH_PIPELINES+1 &&
               deferred.last_cache_size==64);
        deferred.last_flush-=std::chrono::seconds(31);
        deferred.QueueVulkanPipelineCacheFlush();
        assert(deferred.last_cache_size==128 && !deferred.flush_in_flight &&
               !deferred.flush_worker_failed && deferred.vulkan_pipeline_cache.reads==0);
    }
    PipelineCache unknown;
    unknown.vulkan_pipeline_cache.throw_unknown=true;
    unknown.QueueVulkanPipelineCacheFlush();
    assert(unknown.flush_worker_failed.load());
    unknown.vulkan_pipeline_cache.throw_unknown=false;
    unknown.QueueVulkanPipelineCacheFlush();
    assert(unknown.pipelines_since_flush==VULKAN_CACHE_FLUSH_PIPELINES+1);
    unknown.last_flush-=std::chrono::seconds(31);
    unknown.QueueVulkanPipelineCacheFlush();
    assert(unknown.last_cache_size.load()==128);
#endif
    PipelineCache queue;
    queue.serialization_thread.throw_enqueue=true;
    queue.QueueVulkanPipelineCacheFlush();
    assert(!queue.flush_in_flight.load());
    // A failed QueueWork must preserve the build budget for retry, while
    // the minimum interval still prevents a rejection storm each frame.
    assert(queue.pipelines_since_flush==VULKAN_CACHE_FLUSH_PIPELINES);
    queue.serialization_thread.throw_enqueue=false;
    queue.QueueVulkanPipelineCacheFlush();
    assert(queue.last_cache_size.load()==0);
    assert(queue.pipelines_since_flush==VULKAN_CACHE_FLUSH_PIPELINES+1);
    queue.last_flush-=std::chrono::seconds(31);
    queue.QueueVulkanPipelineCacheFlush();
    assert(queue.pipelines_since_flush==0 && queue.last_cache_size.load()==128);
}
"""
compiler=shutil.which("clang++") or shutil.which("g++")
assert compiler, "C++ compiler unavailable"
with tempfile.TemporaryDirectory(prefix="eden-f07-flush-") as directory:
    file=Path(directory)/"flush.cpp"
    file.write_text(code)
    for mode in ("-O0","-O2"):
        for native in (False,True):
            exe=Path(directory)/("flush"+mode[1:]+("-ps5" if native else "-desktop"))
            subprocess.run([compiler,"-std=c++20","-pthread",mode,"-Wall","-Wextra","-Werror",
                            *(['-DPS5_NATIVE=1'] if native else []),
                            str(file),"-o",str(exe)],check=True,capture_output=True,text=True,timeout=40)
            subprocess.run([str(exe)],check=True,timeout=15)
print("F07_DRIVER_CACHE_FLUSH_HOST_PASS normal=1 failed_save=1 failed_read=1 failed_enqueue=1 retry_after_cooldown=1 worker_failure_handoff=1 soft_rejection=1 native_no_extra_read=1 foreground_deferral=6 unknown_exception=1 desktop_unchanged=1 O0=1 O2=1")
