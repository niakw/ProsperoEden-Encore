#!/usr/bin/env python3
"""Qualify the CURRENT engine/vendor runtime graph for FC27 and NS2 P0.

This gate deliberately has no historical SHA allowlist.  vendor/sources is a
frozen upstream dependency; maintained Encore owners live in encore-active and
the engine must select the current vendor gitlink directly.
"""
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
VENDOR = ROOT / "vendor"
ACTIVE = VENDOR / "encore-active"
SOURCES = VENDOR / "sources"

entry = subprocess.check_output(
    ["git", "ls-tree", "HEAD", "vendor"], cwd=ROOT, text=True
).split()
assert len(entry) == 4 and entry[0] == "160000" and entry[1] == "commit"
vendor_head = subprocess.check_output(
    ["git", "rev-parse", "HEAD"], cwd=VENDOR, text=True
).strip()
assert vendor_head == entry[2], ("vendor/gitlink mismatch", vendor_head, entry[2])
assert not subprocess.check_output(
    ["git", "status", "--porcelain", "--untracked-files=no"], cwd=VENDOR, text=True
).strip(), "vendor checkout is dirty"
subprocess.run(["git", "diff", "--quiet", "--", "sources"], cwd=VENDOR, check=True)

# One source-of-truth gate owns path/CMake selection.  Do not duplicate a
# revision catalogue here.
subprocess.run(
    [sys.executable, "-B", str(ROOT / "tools/check-active-cmake-source-boundary.py")],
    check=True,
)

cmake = (ROOT / "headless/CMakeLists.txt").read_text()
for token in (
    "vendor/encore-active",
    "EDEN_GPU_WORKER",
    "encore-active/eden",
):
    assert token in cmake, token
for forbidden in ("gpu_thread_quiet.cpp", "gpu_thread_dev.cpp"):
    assert forbidden not in cmake, ("legacy GPU owner selected", forbidden)

owners = {
    "eden/src/video_core/gpu_thread.cpp": (
        "scheduler.HasPendingNativeChannels()",
        "state.signaled_fence.store(next.fence, std::memory_order_release)",
        "Eden::RecordGpuFailure(std::current_exception())",
    ),
    "eden/src/video_core/buffer_cache/word_manager.h": (
        "tracker->UpdatePagesCachedBatch(coalesced, delta);",
        "CollectChangedRanges",
        "ApplyCollectedRanges",
    ),
    "eden/src/core/device_memory_manager.h": (
        "UpdatePagesCachedBatch",
        "mapping_guard",
        "process_registry_guard",
    ),
    "eden/src/video_core/renderer_vulkan/vulkan_rasterizer.cpp": (
        "GuestCacheLock(buffer_cache.mutex, false)",
        "gpu_modified = buffer_cache.OnCPUWrite(addr, size);",
        "BufferWriteAhead::MarkFollowingPages",
    ),
    "eden/src/core/hle/service/am/service/graphics_supervisor.cpp": (
        "HasCpuBlockedNativeChannels",
        "c->previous_present_fence_id",
        "RegisterGuestAction",
    ),
    "eden/src/video_core/control/scheduler.cpp": (
        "HasCpuBlockedNativeChannels",
        "ResumePendingNative",
    ),
    "eden/src/video_core/engines/puller.cpp": (
        "NativeGpuProcessRegistry",
        "RecordGpuSemaphoreValue",
        "ProcessNativeSemaphoreExecute",
    ),
}
for relative, markers in owners.items():
    path = ACTIVE / relative
    assert path.is_file(), ("missing current owner", relative)
    source = path.read_text()
    for marker in markers:
        assert marker in source, (relative, marker)

# FC27 2026-11-28 regression recovery: restore only the guarded Lichii #1518
# page-untrack path that was present in the last PS5 build reaching guest GPU
# submission. Tracking (+1) remains synchronous, GPU-worker writes never defer,
# and Unmap waits for every deferred decrement before recycling backing.
word = (ACTIVE / "eden/src/video_core/buffer_cache/word_manager.h").read_text()
device_h = (ACTIVE / "eden/src/core/device_memory_manager.h").read_text()
device_inc = (ACTIVE / "eden/src/core/device_memory_manager.inc").read_text()
raster = (ACTIVE / "eden/src/video_core/renderer_vulkan/vulkan_rasterizer.cpp").read_text()
gpu_thread = (ACTIVE / "eden/src/video_core/gpu_thread.h").read_text()
for marker in (
    "class DeferredPageCaching",
    "t_deferred_page_caching",
    'ASSERT_MSG(delta < 0,',
):
    assert marker in word, ("guarded deferred untrack missing", marker)
for marker in (
    "BeginDeferredCachedUpdates",
    "EndDeferredCachedUpdates",
    "std::atomic<u32> deferred_cached_updates{};",
):
    assert marker in device_h, ("deferred epoch missing", marker)
assert "deferred_cached_updates.load(std::memory_order_acquire)" in device_inc
assert "std::this_thread::yield()" in device_inc
for marker in (
    "static thread_local VideoCommon::DeferredPageCaching deferred;",
    "!VideoCommon::GPUThread::IsWorkerThread()",
    "device_memory.BeginDeferredCachedUpdates();",
    "deferred.ApplyAll();",
    "device_memory.EndDeferredCachedUpdates();",
):
    assert marker in raster, ("guarded deferred publication missing", marker)
assert "bool IsWorkerThread() noexcept" in gpu_thread

gsv = (ACTIVE / "eden/src/core/hle/service/am/service/graphics_supervisor.cpp").read_text()
for forbidden in (
    "DonkeyKongBananzaProgramId",
    "OcarinaOfTimeProgramId",
    "DuskbloodsProgramId",
    "WaitForBananzaPresentFence",
):
    assert forbidden not in gsv, ("title-specific Present policy returned", forbidden)

for test in (
    "fc27_deferred_page_protection_host.py",
    "fc27_gpu_page_sibling_preservation_host.py",
    "ns2_gpu_identity_mapping_source.py",
    "ns2_syncpt_bootstrap_source.py",
):
    path = VENDOR / "tests" / test
    assert path.is_file(), test
    subprocess.run([sys.executable, "-B", str(path)], cwd=VENDOR, check=True)

print(
    "CURRENT_VENDOR_RUNTIME_GRAPH_PASS "
    "gitlink=1 sources_frozen=1 encore_active=1 "
    "fc27_page_protection=sync ns2_generic_present=1 title_id_policy=0"
)
