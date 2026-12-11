#!/usr/bin/env python3
"""Exercise the maintained native GPU producer with a saturated real SPSC queue.

The native CMake build compiles vendor/encore-active/eden/src/video_core/gpu_thread.cpp
directly. The retired native-local/headless/gpu_thread.cpp is not a build input.
"""
from pathlib import Path
import shutil
import subprocess
import tempfile

root = Path(__file__).resolve().parents[1]
active = root / "vendor/encore-active/eden/src"
worker = (active / "video_core/gpu_thread.cpp").read_text()
queue_header = (active / "common/bounded_threadsafe_queue.h").read_text()
start = worker.index("u64 ThreadManager::PushCommand(")
method = worker[start:worker.index("\n\n} // namespace VideoCommon::GPUThread", start)]
assert worker.count("u64 ThreadManager::PushCommand(") == 1
assert method.count("state.queue.TryEmplace(") == 1
assert method.count("state.queue.EmplaceWaitWithStopToken(") == 1
assert "state.queue.EmplaceWait(" not in method
assert "std::this_thread::sleep_for(std::chrono::microseconds(100))" not in method
assert method.index("lk.unlock();") < method.index("state.cv.wait(completion_lk, completion_token")
assert "return state.signaled_fence.load(std::memory_order_acquire);" in method
assert "producer.cv.wait(lock, stop_token" in queue_header
assert "std::destroy_at(std::addressof(m_data[pos].value));" in queue_header
main = (root / "headless/main.cpp").read_text()
assert "system.Pause();" not in main

code = r'''
#include "gpu_failure.h"
#include <atomic>
#include <cassert>
#include <chrono>
#include <condition_variable>
#include <cstdint>
#include <future>
#include <mutex>
#include <stop_token>
#include <thread>
#include <utility>
#include "common/bounded_threadsafe_queue.h"
using u64 = std::uint64_t;
using CommandData = int;
struct Item { int command{}; u64 fence{}; bool block{}; };
struct ThreadManager {
    struct {
        std::mutex write_lock;
        std::mutex completion_lock;
        u64 last_fence{};
        std::atomic<u64> signaled_fence{};
        Common::SPSCQueue<Item, 2> queue;
        std::condition_variable_any cv;
    } state;
    std::stop_source stop_source;
    u64 PushCommand(CommandData&&, bool, bool);
};
__METHOD__
int main() {
    using namespace std::chrono_literals;
    Eden::ResetGpuFailureForTitle();
    ThreadManager manager;
    assert(manager.PushCommand(1, false, true) == 1);
    assert(manager.PushCommand(2, false, true) == 2);
    auto blocked = std::async(std::launch::async,
                              [&] { return manager.PushCommand(3, false, true); });
    assert(blocked.wait_for(10ms) == std::future_status::timeout);
    manager.stop_source.request_stop();
    assert(blocked.wait_for(1s) == std::future_status::ready);
    assert(blocked.get() == 0);
    Item item;
    assert(manager.state.queue.TryPop(item) && item.command == 1);
    assert(manager.state.queue.TryPop(item) && item.command == 2);
    assert(!manager.state.queue.TryPop(item));
    assert(manager.PushCommand(4, false, true) == 0);
    assert(!manager.state.queue.TryPop(item));

    ThreadManager synchronous;
    auto fence_wait = std::async(std::launch::async,
                                [&] { return synchronous.PushCommand(5, true, false); });
    assert(fence_wait.wait_for(10ms) == std::future_status::timeout);
    synchronous.stop_source.request_stop();
    assert(fence_wait.wait_for(1s) == std::future_status::ready);
    assert(fence_wait.get() == 0);
    assert(synchronous.state.signaled_fence.load(std::memory_order_acquire) == 0);
}
'''.replace("__METHOD__", method)

compiler = shutil.which("clang++-18") or shutil.which("clang++") or shutil.which("g++")
assert compiler, "C++20 compiler required"
with tempfile.TemporaryDirectory(prefix="encore-native-gpu-producer-") as tmp:
    directory = Path(tmp)
    common = directory / "common"
    common.mkdir()
    # The canonical queue has a platform-specific polyfill include; the
    # extracted method needs only std::stop_token for this host-only fixture.
    (common / "polyfill_thread.h").write_text("#pragma once\n#include <stop_token>\n")
    (common / "bounded_threadsafe_queue.h").write_text(queue_header)
    source = directory / "check.cpp"
    binary = directory / "check"
    source.write_text(code)
    subprocess.run(
        [compiler, "-std=c++20", "-O1", "-pthread", "-Wall", "-Wextra",
         "-Werror", "-fsanitize=address,undefined", "-fno-sanitize-recover=all",
         "-I", str(directory), "-I", str(root / "headless"),
         str(source), "-o", str(binary)],
        check=True, capture_output=True, text=True, timeout=90,
    )
    subprocess.run([str(binary)], check=True, timeout=15)
print("GPU producer cancellation: PASS active method, full queue, ordered contents, stopped enqueue and fence wait")
