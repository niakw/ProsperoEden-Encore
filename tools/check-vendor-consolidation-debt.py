#!/usr/bin/env python3
"""Do not confuse offline source closure with elimination of source rewrites.

This is a fail-on-regression, NOT a claim that every native source already
builds without a CMake-generated derived unit.
"""
from pathlib import Path
import hashlib
import json

root = Path(__file__).resolve().parents[1]
vendor = root / "vendor"
sources = vendor / "sources"
active = vendor / "encore-active"
c = (root / "headless/CMakeLists.txt").read_text()
vulkan = (root / "headless/vulkan.cmake").read_text()
deps = json.loads((root / "tools/deps.json").read_text())["items"]
root_names = {entry.name for entry in sources.iterdir() if entry.is_dir()}
for dep in deps:
    name = dep["name"]
    if name == "pacbrew":
        assert (vendor / "objects/pacbrew").is_dir(), "pacbrew binary archive not vendored"
    else:
        assert name in root_names, f"missing pinned dependency source: {name}"
for extra in ("eden-cpm", "boilerplate-setup-0"):
    assert extra in root_names, extra
fork_names = {entry.name for entry in active.iterdir() if entry.is_dir()}
for name in ("eden", "ps5-mesa"):
    assert name in fork_names, f"missing active patched tree: {name}"
assert 'file(COPY "${EDEN_ACTIVE_VULKAN}/" DESTINATION "${PORT_BUILD_DIR}")' in vulkan
assert (active/"eden/src/CMakeLists.txt").is_file(), "missing maintained native CMake"
assert 'execute_process(COMMAND python3 "${PORT_ROOT}/tools/prepare-vulkan-port.py"' not in vulkan
# Migration budget: historical ceilings (77/87/225) no longer protect a
# consolidated source tree. Match the remaining reviewed CMake generation
# sites and leave room only for removing them, never for adding new ones.
# For READ/REPLACE the approved pinned exceptions below are subtracted first.
baseline = {"write_derived(": 1, "file(READ": 4, "string(REPLACE": 2}
# Count actual top-level CMake commands, not tokens in comments or quoted text.
# A documentary reference to a retired rewrite must not look like live debt.
import re
counts = {
    name: len(re.findall(rf"^\s*{re.escape(name)}", c, re.M))
    for name in baseline
}
# All generation targets still permitted in the main CMake recipe.
# These are a shrinking allowlist: a migrated target needs no new exemption.
# G23 produces a GLSL resource and is deliberately not treated as C++ debt.
import re
allowed_generated_targets = {
    "${PORT_BUILD_DIR}/include/loading_scene_glsl.h",  # G23: GLSL resource
}
generated_targets = re.findall(r'^\s*write_derived\(\s*"([^"]+)"', c, re.M)
assert len(generated_targets) == counts["write_derived("], (
    "Unrecognized CMake write_derived site", generated_targets)
assert len(generated_targets) == len(set(generated_targets)), (
    "Duplicated CMake generation target", generated_targets)
assert set(generated_targets) <= allowed_generated_targets, (
    "Unreviewed generated CMake source: migrate to vendor/encore-active",
    sorted(set(generated_targets) - allowed_generated_targets))

assert 'function(eden_patch source old new)' not in c
# G11/X06: the last generated C++ has one complete Encore owner per profile.
assert 'write_derived("${derived}"' not in c
assert 'include("${EDEN_PORT_DIR}/native_jit_memory_read_guard.cmake")' not in c
assert 'list(APPEND core_sources "${EDEN_G11_SOURCE}")' in c
assert 'set_source_files_properties("${EDEN_G11_SOURCE}" TARGET_DIRECTORY core PROPERTIES' in c
for bits in (32,64):
    for platform in ("host","native"):
        for profile in ("normal","dev"):
            name = f"arm_dynarmic_{bits}_{platform}_{profile}.cpp"
            assert (active/"eden/src/core/arm/dynarmic/g11"/name).is_file(), name
assert 'write_derived("${derived}"' in (
    root/"tools/fixtures/legacy-g11-jit.cmake").read_text()
# G19: direct ownership from a single full Encore kernel translation unit.
assert 'write_derived("${PORT_BUILD_DIR}/kernel.cpp"' not in c
assert 'file(READ "${PROJECT_SOURCE_DIR}/src/core/hle/kernel/kernel.cpp" kernel_source)' not in c
assert 'list(APPEND core_sources "${EDEN_MAINTAINED_KERNEL_SOURCE}")' in c
assert 'list(FIND core_sources hle/kernel/kernel.cpp eden_g19_pinned_owner)' in c
for name in ("kernel_standard.cpp", "kernel_dev.cpp"):
    assert (active/"eden/src/core/hle/kernel"/name).is_file(), name
assert 'write_derived("${PORT_BUILD_DIR}/kernel.cpp"' in (
    root/"tools/fixtures/legacy-g19-kernel.cmake").read_text()
# G21 no longer injects source-level GPU sync code from CMake.
# All five host/native/DEV variants are maintained as complete C++ sources.
approved_sync = {"file(READ": (), "string(REPLACE": ()}
assert 'gpu_sync_wait_original' not in c
assert 'gpu_tick_lock_original' not in c
assert 'gpu_read_capture_original' not in c
assert 'write_derived("${PORT_BUILD_DIR}/gpu.cpp"' not in c
assert 'list(APPEND video_sources "${EDEN_MAINTAINED_G21_GPU}")' in c
for name in ("gpu_gl_host.cpp", "gpu_gl_host_dev.cpp", "gpu_gl_native.cpp",
             "gpu_gl_native_dev.cpp", "gpu_vulkan.cpp"):
    assert (active/"eden/src/video_core"/name).is_file(), name

# G13/X05 native guard ownership is now in the two complete maintained
# sources. Keep each contract in both, not in CMake string-rewrite fragments.
native_units = [
    (active/"eden/src/core"/name).read_text()
    for name in ("memory_native_standard.cpp", "memory_native_a32.cpp")
]
for unit in native_units:
    assert unit.count("gpu_dirty_managers[core].Collect(subaddress, span);") == 1
    assert unit.count("::Eden::GpuDirty::ForEachRegion(address, size,") == 1
    assert unit.count("ShouldLogUnmappedAccess()") == 11
    assert "std::numeric_limits<u64>::max() - GetInteger(base)" in unit
assert 'write_derived("${eden_gpu_span_tu}"' not in c
assert 'native_gpu_granular_bounds.cmake' not in c
assert not (root / "headless/native_gpu_granular_bounds.cmake").exists()
assert "Pinned GPU read callback lifetime changed" not in c
for name in ("gpu_gl_host.cpp", "gpu_gl_host_dev.cpp",
             "gpu_gl_native.cpp", "gpu_gl_native_dev.cpp"):
    unit = (active/"eden/src/video_core"/name).read_text()
    assert unit.count('RequestSyncOperation([this, raster_area]() {') == 1
vulkan_gpu = (active/"eden/src/video_core/gpu_vulkan.cpp").read_text()
# The queued GPU callback owns its flush range by value. A reference capture
# can outlive OnCPURead's stack frame while the GPU worker drains later.
assert 'RequestSyncOperation([this, raster_area]() {' in vulkan_gpu
assert 'RequestSyncOperation([this, &raster_area]() {' not in vulkan_gpu
assert (root / "tools/check-native-gpu-read-capture-host.py").is_file()
assert "python3 -B tools/check-native-gpu-read-capture-host.py" in (
    root / ".github/workflows/encore-core-preflight.yml").read_text()
assert c.count('list(REMOVE_ITEM video_sources "memory_manager.cpp")') == 1
assert c.count('list(APPEND video_sources "${EDEN_NATIVE_GPU_MEMORY_MANAGER}")') == 1
assert (root / "tools/check-native-gpu-span-range-host.py").is_file()
assert "python3 -B tools/check-native-gpu-span-range-host.py" in (
    root / ".github/workflows/encore-core-preflight.yml").read_text()
assert all(u.count("const auto end_page = (addr + size - 1) >> YUZU_PAGEBITS;") == 2 for u in native_units)
assert (root / "tools/check-native-guest-span-host.py").is_file()
assert "python3 -B tools/check-native-guest-span-host.py" in (
    root / ".github/workflows/encore-core-preflight.yml").read_text()
assert all(u.count("thread_local Common::ScratchBuffer<u32> read_scratch;") == 1 for u in native_units)
assert all(u.count("VideoCore::RasterizerDownloadArea auxiliary_read_area{};") == 1 for u in native_units)
assert (root / "tools/check-native-gpu-read-core-host.py").is_file()
assert "python3 -B tools/check-native-gpu-read-core-host.py" in (
    root / ".github/workflows/encore-core-preflight.yml").read_text()
assert (root / "tools/check-native-gpu-dirty-subregion-host.py").is_file()
assert "python3 -B tools/check-native-gpu-dirty-subregion-host.py" in (
    root / ".github/workflows/encore-core-preflight.yml").read_text()
approved_counts = {}
for name, fragments in approved_sync.items():
    for fragment in fragments:
        assert c.count(fragment) == 1, f"missing pinned GPU sync generation: {fragment}"
    approved_counts[name] = len(fragments)
for name, limit in baseline.items():
    effective_count = counts[name] - approved_counts.get(name, 0)
    assert effective_count <= limit, (
        f"new CMake source override added: {name}: "
        f"baseline={effective_count} > {limit}, total={counts[name]}; "
        "integrate sources under vendor/encore-active instead"
    )

# Regression oracle: the maintained diagnostic IFile TU must be exactly the
# old pinned file + its former CMake replacement (apart from the normalized
# include path); prevent silent semantic drift while removing string rewrites.
fs_rel = "core/hle/service/filesystem/fsp/fs_i_file.cpp"
fs_pinned = (sources / "eden/src" / fs_rel).read_text()
fs_maintained = (active / "eden/src" / fs_rel).read_text()
fs_old = """    R_RETURN(
        backend->Read(reinterpret_cast<size_t*>(out_size.Get()), offset, out_buffer.data(), size));"""
fs_new = """    const auto fs_start = ::Eden::Performance::detailed_gpu_profile.load(std::memory_order_relaxed) ? ::Eden::Performance::NowNs() : 0;
    const Result fs_result =
        backend->Read(reinterpret_cast<size_t*>(out_size.Get()), offset, out_buffer.data(), size);
    if (fs_start) {
        ::Eden::Performance::AddSince(::Eden::Performance::guest_fs_file, fs_start);
        ::Eden::Performance::guest_fs_file_bytes.fetch_add(static_cast<unsigned long long>(*out_size.Get()), std::memory_order_relaxed);
    // Diagnostic only: avoid formatting every file read while quiet.
        LOG_WARNING(Service_FS, "EDEN_FS_FILE_READ offset={:#x} size={} read={} result={:#x} ns={}", offset, size, *out_size.Get(), fs_result.raw, ::Eden::Performance::NowNs() - fs_start);
    }
    R_RETURN(fs_result);"""
assert fs_pinned.count(fs_old) == 1
assert fs_maintained == '#include "performance.h"\n' + fs_pinned.replace(fs_old, fs_new), (
    "Maintained IFile profile TU diverges from the already-audited generated source")
# Native production inherits Eden's complete standard IFile TU; the
# former diagnostic owner is a provenance witness only, not a second target.
assert 'EDEN_MAINTAINED_PROFILE_FS_FILE' not in c
assert 'list(REMOVE_ITEM core_sources "hle/service/filesystem/fsp/fs_i_file.cpp")' not in c
assert 'list(REMOVE_ITEM core_sources "hle/service/filesystem/fsp/fs_i_file.cpp")' not in c
assert 'target_include_directories(core PRIVATE "${EDEN_PORT_DIR}")' in c
assert 'write_derived("${PORT_BUILD_DIR}/gpu_thread.cpp"' not in c
assert 'write_derived("${PORT_BUILD_DIR}/include/common/bounded_threadsafe_queue.h"' not in c
# The stop-aware producer's single implementation is the selected GPU source,
# not a fresh CMake string rewrite or a historical injection fragment.
producer_header = (active / "eden/src/common/bounded_threadsafe_queue.h").read_text()
assert producer_header.count("bool EmplaceWaitWithStopToken(") == 1
assert "producer.cv.wait(lock, stop_token" in producer_header
for variant in ("gpu_thread_dev.cpp", "gpu_thread.cpp"):
    gpu_worker = (active / "eden/src/video_core" / variant).read_text()
    assert "state.queue.EmplaceWaitWithStopToken(stop_source.get_token()," in gpu_worker
assert 'configure_file("${EDEN_ACTIVE_GPU}/include/common/bounded_threadsafe_queue.h"' in c
assert 'string(REPLACE "${gpu_block_wait_original}" "${gpu_block_wait_checked}"' not in c
assert 'configure_file("${EDEN_ACTIVE_GPU}/include/common/bounded_threadsafe_queue.h"' in c
assert 'configure_file("${EDEN_ACTIVE_GPU}/${EDEN_GPU_WORKER_VARIANT}"' in c
assert 'write_derived("${PORT_BUILD_DIR}/fs_i_file.cpp"' not in c
assert "fs_file_source" not in c

storage_rel = "core/hle/service/filesystem/fsp/fs_i_storage.cpp"
storage_pinned = (sources / "eden/src" / storage_rel).read_text()
storage_maintained = (active / "eden/src" / storage_rel).read_text()
storage_old = "    backend->Read(out_bytes.data(), length, offset);"
storage_new = """    const auto fs_start = ::Eden::Performance::detailed_gpu_profile.load(std::memory_order_relaxed) ? ::Eden::Performance::NowNs() : 0;
    const auto fs_read = backend->Read(out_bytes.data(), length, offset);
    if (fs_read != static_cast<std::size_t>(length))
        LOG_ERROR(Service_FS, "EDEN_FS_SHORT_STORAGE offset={:#x} length={} read={} size={}", offset, length, fs_read, backend->GetSize());
    if (fs_start) {
        ::Eden::Performance::AddSince(::Eden::Performance::guest_fs_storage, fs_start);
        ::Eden::Performance::guest_fs_storage_bytes.fetch_add(static_cast<unsigned long long>(length), std::memory_order_relaxed);
    }"""
assert storage_pinned.count(storage_old) == 1
# FW23 R23 adds input-bounds and per-session pacing to the previously
# reviewed IStorage profile. Recover the exact old generated code rather
# than claiming the newer source still equals the former snapshot.
storage_receipt = json.loads(
    (root / "tools/fixtures/r23-i-storage-backport-reverse.json").read_text())
assert storage_receipt["schema_version"] == 1
assert len(storage_receipt["hunks"]) == 5
import hashlib
def source_git_blob(source):
    data = source.encode("utf-8")
    return hashlib.sha1(b"blob " + str(len(data)).encode() + bytes([0]) + data).hexdigest()
assert source_git_blob(storage_maintained) == storage_receipt["combined_blob"]
storage_prior = storage_maintained
for hunk in reversed(storage_receipt["hunks"]):
    assert storage_prior.count(hunk["after"]) == 1, "IStorage R23 hunk context changed"
    storage_prior = storage_prior.replace(hunk["after"], hunk["before"], 1)
assert source_git_blob(storage_prior) == storage_receipt["pre_r23_blob"]
assert storage_prior == '#include "performance.h"\n' + storage_pinned.replace(storage_old, storage_new), (
    "Maintained IStorage historic profile TU cannot be reconstructed")
assert "next_read_tick" in storage_maintained and "out_bytes.size()" in storage_maintained
assert '{5, D<&IStorage::OperateRange>, "OperateRange"}' in storage_maintained
assert "FileSys::OperationId::Invalidate" in storage_maintained
assert "FileSys::OperationId::QueryRange" in storage_maintained
assert "R_THROW(FileSys::ResultNotImplemented);" in storage_maintained
assert 'EDEN_MAINTAINED_PROFILE_FS_STORAGE' not in c
assert 'write_derived("${PORT_BUILD_DIR}/fs_i_storage.cpp"' not in c
assert "fs_storage_source" not in c
assert counts["write_derived("] <= 63, counts
print("VENDOR_MAINTAINED_FS_ISTORAGE_PARITY_PASS: read, short read, pacing, OperateRange invalidate/query")


# FS open diagnostics used to be a CMake loop patching three calls.
# Compare maintained C++ with that exact previous generated content.
fs_system_rel = "core/hle/service/filesystem/fsp/fs_i_filesystem.cpp"
fs_system_pinned = (sources / "eden/src" / fs_system_rel).read_text()
fs_system_maintained = (active / "eden/src" / fs_system_rel).read_text()
fs_system_expected = '#include "performance.h"\n' + fs_system_pinned
fs_system_calls = (
    ("file", """backend->OpenFile(&vfs_file, FileSys::Path(path->str),
                            static_cast<FileSys::OpenMode>(mode))"""),
    ("directory", """backend->OpenDirectory(&vfs_dir, FileSys::Path(path->str),
                                 static_cast<FileSys::OpenDirectoryMode>(mode))"""),
    ("entry", "backend->GetEntryType(&vfs_entry_type, FileSys::Path(path->str))"),
)
for kind, expression in fs_system_calls:
    before = f"    R_TRY({expression});"
    after = (f"    const Result fs_open_result = {expression};\n"
             "    if (::Eden::Performance::detailed_gpu_profile.load(std::memory_order_relaxed))\n"
             f'        LOG_WARNING(Service_FS, "EDEN_FS_OPEN kind={kind} path={{}} result={{:#x}}", path->str, fs_open_result.raw);\n'
             "    R_TRY(fs_open_result);")
    assert fs_system_expected.count(before) == 1, ("unpinned FS-open call", kind)
    fs_system_expected = fs_system_expected.replace(before, after)
assert fs_system_maintained == fs_system_expected, (
    "Maintained IFileSystem diagnostic diverges from former CMake-generated TU")
assert 'EDEN_MAINTAINED_PROFILE_FS_SYSTEM' not in c
assert 'list(REMOVE_ITEM core_sources "hle/service/filesystem/fsp/fs_i_filesystem.cpp")' not in c
assert 'EDEN_MAINTAINED_PROFILE_FS_SYSTEM' not in c
assert 'write_derived("${PORT_BUILD_DIR}/fs_i_filesystem.cpp"' not in c
assert "fs_system_source" not in c
print("VENDOR_MAINTAINED_FS_IFILESYSTEM_PARITY_PASS: three opens, quiet guard, DEV selection")


# Native host-syncpoint callback diagnostic: exact old-generated TU parity.
nvctrl_rel = "core/hle/service/nvdrv/devices/nvhost_ctrl.cpp"
nvctrl_pinned = (sources / "eden/src" / nvctrl_rel).read_text()
nvctrl_maintained = (active / "eden/src" / nvctrl_rel).read_text()
nvctrl_old = """    event.wait_handle =
        host1x_syncpoint_manager.RegisterHostAction(fence_id, target_value, [this, slot]() {
            auto& event_ = events[slot];"""
nvctrl_new = """    const auto wait_start = ::Eden::Performance::detailed_gpu_profile.load(std::memory_order_relaxed) ? ::Eden::Performance::NowNs() : 0;
    event.wait_handle =
        host1x_syncpoint_manager.RegisterHostAction(fence_id, target_value, [this, slot, wait_start]() {
            if (wait_start) ::Eden::Performance::AddSince(::Eden::Performance::guest_sync_wait, wait_start);
            auto& event_ = events[slot];"""
assert nvctrl_pinned.count(nvctrl_old) == 1
# Vendor 47d1916 adds a detailed-only timing split around the already-existing
# synchronous WaitHost fallback. Preserve exact source parity by replaying both
# reviewed deltas: the historical RegisterHostAction timer and this newer
# diagnostic. Functional wait/stall ordering is unchanged.
nvctrl_stall_old = """        if (events[slot].fails > 2) {
            {
                auto lk = system.StallApplication();
                host1x_syncpoint_manager.WaitHost(fence_id, target_value);
                system.UnstallApplication();
            }
            params.value.raw = target_value;
            return true;
        }"""
nvctrl_stall_new = """        if (events[slot].fails > 2) {
            const bool detailed =
                ::Eden::Performance::detailed_gpu_profile.load(std::memory_order_relaxed);
            const long long begin_ns = detailed ? ::Eden::Performance::NowNs() : 0;
            const u32 before = detailed
                ? host1x_syncpoint_manager.GetHostSyncpointValue(fence_id) : 0;
            long long suspended_ns = 0;
            long long wait_ns = 0;
            {
                auto lk = system.StallApplication();
                const long long suspended_at =
                    detailed ? ::Eden::Performance::NowNs() : 0;
                host1x_syncpoint_manager.WaitHost(fence_id, target_value);
                const long long waited_at =
                    detailed ? ::Eden::Performance::NowNs() : 0;
                system.UnstallApplication();
                if (detailed) {
                    suspended_ns = suspended_at - begin_ns;
                    wait_ns = waited_at - suspended_at;
                }
            }
            if (detailed) {
                const u32 after = host1x_syncpoint_manager.GetHostSyncpointValue(fence_id);
                std::fprintf(stderr,
                    "EDEN_NVHOST_STALL slot=%u fence=%u target=%u before=%u after=%u "
                    "suspend_ns=%lld wait_ns=%lld fails=%u\\n",
                    slot, fence_id, target_value, before, after,
                    suspended_ns, wait_ns, events[slot].fails);
            }
            params.value.raw = target_value;
            return true;
        }"""
assert nvctrl_pinned.count(nvctrl_stall_old) == 1
nvctrl_expected = '#include "performance.h"\n' + nvctrl_pinned.replace(nvctrl_old, nvctrl_new)
assert nvctrl_expected.count("#include <cstring>\n") == 1
nvctrl_expected = nvctrl_expected.replace(
    "#include <cstring>\n", "#include <cstring>\n#include <cstdio>\n", 1)
assert nvctrl_expected.count(nvctrl_stall_old) == 1
nvctrl_expected = nvctrl_expected.replace(nvctrl_stall_old, nvctrl_stall_new, 1)
assert nvctrl_maintained == nvctrl_expected, (
    "Maintained nvhost_ctrl diverges from reviewed callback + detailed WaitHost diagnostics")
assert nvctrl_maintained.index("StallApplication") < nvctrl_maintained.index(
    "WaitHost(fence_id, target_value)") < nvctrl_maintained.index("UnstallApplication")
assert "EDEN_NVHOST_STALL" in nvctrl_maintained
assert 'EDEN_MAINTAINED_PROFILE_NVCTRL' not in c
assert 'list(REMOVE_ITEM core_sources "hle/service/nvdrv/devices/nvhost_ctrl.cpp")' not in c
assert 'EDEN_MAINTAINED_PROFILE_NVCTRL' not in c
assert 'write_derived("${PORT_BUILD_DIR}/nvhost_ctrl.cpp"' not in c
assert "ctrl_source" not in c and "ctrl_old" not in c

# The previous one-line CMake wrapper of DequeueBuffer's blocking wait is
# now a real maintained source, identical apart from the necessary include.
dequeue_rel = "core/hle/service/nvnflinger/buffer_queue_producer.cpp"
dequeue_pinned = (sources / "eden/src" / dequeue_rel).read_text()
dequeue_maintained = (active / "eden/src" / dequeue_rel).read_text()
# VI2 external images must survive Free until DetachNextBuffer retrieves
# their identity and fence. Preserve the exact predecessor for the
# historical NS1 producer-dequeue checks; no other source changes allowed.
def queue_blob(source):
    raw = source.encode()
    return hashlib.sha1(b"blob " + str(len(raw)).encode() + b"\0" + raw).hexdigest()
# VI2 AttachBuffer: bounded WouldBlock cause log and transient lock-contention
# retry. Project exactly this reviewed delta away before reconciling the
# historical producer-dequeue receipts; any other source drift fails closed.
if queue_blob(dequeue_maintained) != "d17bf37b527d2df727f82b950018548855e8295e":
    attach_include_new = (
        '#include "core/hle/service/nvnflinger/producer_listener.h"\n'
        '#include <atomic>\n'
        '#include <cstdio>\n'
        '#include <thread>\n'
        '#include <unordered_map>\n')
    attach_include_old = (
        '#include "core/hle/service/nvnflinger/producer_listener.h"\n'
        '#include <unordered_map>\n')
    assert dequeue_maintained.count(attach_include_new) == 1
    dequeue_maintained = dequeue_maintained.replace(
        attach_include_new, attach_include_old, 1)
    attach_diag_begin = "#ifdef PS5_NATIVE\nnamespace {\n// Bounded evidence for VI2 nonblocking AttachBuffer rejections."
    attach_diag_end = "Status BufferQueueProducer::AttachBuffer("
    assert dequeue_maintained.count(attach_diag_begin) == 1
    diag_start = dequeue_maintained.index(attach_diag_begin)
    diag_end = dequeue_maintained.index(attach_diag_end, diag_start)
    diag_block = dequeue_maintained[diag_start:diag_end]
    diag_fingerprint = 14695981039346656037
    for b in diag_block.encode("utf-8"):
        diag_fingerprint = ((diag_fingerprint ^ b) * 1099511628211) & ((1 << 64) - 1)
    assert diag_fingerprint == 0x6D03D3873D2A6748, (
        "VI2 AttachBuffer diagnostic block changed")
    dequeue_maintained = (
        dequeue_maintained[:diag_start] + dequeue_maintained[diag_end:])
    attach_lock_new = r'''    std::unique_lock lock{core->mutex, std::defer_lock};
    u32 lock_retries = 0;
    if (nonblocking) {
        // Present holds the VI2 service lock: never sleep in this path, or
        // the 1 ms release poll that wakes the guest cannot run. A failed
        // try_lock is brief mutex contention, so retry it a bounded number
        // of times with yield. Exhausted slots and an in-progress allocation
        // are not transient lock contention and fail immediately, without
        // publishing a slot or an incorrect release fence.
        constexpr u32 MaxAttachLockAttempts = 8;
        while (!lock.try_lock()) {
            ++lock_retries;
            if (lock_retries >= MaxAttachLockAttempts) {
#ifdef PS5_NATIVE
                LogAttachBlocked("lock_busy", lock_retries, -1, nullptr);
#endif
                return Status::WouldBlock;
            }
            std::this_thread::yield();
        }
#ifdef PS5_NATIVE
        if (lock_retries > 0) LogAttachRetry(lock_retries);
#endif
        if (core->is_allocating) {
#ifdef PS5_NATIVE
            LogAttachBlocked("allocating", lock_retries,
                             core->GetMaxBufferCountLocked(false), slots.data());
#endif
            return Status::WouldBlock;
        }
    } else {
        lock.lock();
        core->WaitWhileAllocatingLocked();
    }'''
    attach_lock_old = r'''    std::unique_lock lock{core->mutex, std::defer_lock};
    if (nonblocking) {
        // Present holds the VI2 service lock: waiting for allocator progress
        // here could starve the release poll that wakes the guest. The caller
        // retries without publishing a slot or an incorrect release fence.
        if (!lock.try_lock() || core->is_allocating) {
            return Status::WouldBlock;
        }
    } else {
        lock.lock();
        core->WaitWhileAllocatingLocked();
    }'''
    assert dequeue_maintained.count(attach_lock_new) == 1
    dequeue_maintained = dequeue_maintained.replace(
        attach_lock_new, attach_lock_old, 1)
    attach_noslot_new = r'''    if (found == BufferQueueCore::INVALID_BUFFER_SLOT) {
        // The VI2 poll cannot acquire its service lock while AttachBuffer
        // is waiting. Fail without stealing a slot or blocking that poll.
#ifdef PS5_NATIVE
        LogAttachBlocked("no_slot", lock_retries, max_buffer_count, slots.data());
#endif
        return Status::WouldBlock;
    }'''
    attach_noslot_old = r'''    if (found == BufferQueueCore::INVALID_BUFFER_SLOT) {
        // The VI2 poll cannot acquire its service lock while AttachBuffer
        // is waiting. Fail without stealing a slot or blocking that poll.
        return Status::WouldBlock;
    }'''
    assert dequeue_maintained.count(attach_noslot_new) == 1
    dequeue_maintained = dequeue_maintained.replace(
        attach_noslot_new, attach_noslot_old, 1)
    assert queue_blob(dequeue_maintained) == "d17bf37b527d2df727f82b950018548855e8295e", (
        "VI2 AttachBuffer diagnostic/retry delta diverged from reviewed predecessor")
# Reconcile the verified VI host-dequeue stop-token fix before legacy
# producer receipts. This is an audit copy; no native runtime is altered.
if queue_blob(dequeue_maintained) == "d17bf37b527d2df727f82b950018548855e8295e":
    for newer, older in (
        ("// Release-wake registrations exist only for active producers and are\n// removed on destruction; the queue", "// Keep the pinned BufferQueueProducer declaration unchanged. Registrations\n// exist only for active producers and are removed on destruction; the queue"),
        ("void BufferQueueProducer::CancelPendingDequeuesForShutdown() {\n    // The global VI stop callback can run while Vulkan is still retiring.\n    // Do not disconnect the consumer, free buffers or signal guest release:\n    // only unblock a host IPC thread so ServerManager can finish its loop.\n    std::scoped_lock lk{core->mutex};\n    if (core->dequeue_shutdown) return;\n    core->dequeue_shutdown = true;\n    core->SignalDequeueCondition(); // broadcast under the shared slot mutex\n}\n\n", ""),
        ("    while (try_again) {\n        if (core->dequeue_shutdown) {\n            // No slot can be handed to the guest after VI shutdown begins.\n            return Status::NoInit;\n        }\n        if (core->is_abandoned) {", "    while (try_again) {\n        if (core->is_abandoned) {"),
    ):
        assert dequeue_maintained.count(newer) == 1, "VI shutdown wake inverse drift"
        dequeue_maintained = dequeue_maintained.replace(newer, older, 1)
    assert queue_blob(dequeue_maintained) == "39b85f6196dd4181ed394cd40621d21531078069", (
        "VI shutdown wake predecessor changed")
# Exact VI2 poll-only detach delta: project to the already qualified
# predecessor before the existing historical producer checks.
poll_detach_before = "Status BufferQueueProducer::DetachNextBuffer(std::shared_ptr<GraphicBuffer>* out_buffer,\n                                             Fence* out_fence) {\n    if (out_buffer == nullptr) {\n        LOG_ERROR(Service_Nvnflinger, \"out_buffer must not be nullptr\");\n        return Status::BadValue;\n    } else if (out_fence == nullptr) {\n        LOG_ERROR(Service_Nvnflinger, \"out_fence must not be nullptr\");\n        return Status::BadValue;\n    }\n\n    std::unique_lock lock{core->mutex};\n    core->WaitWhileAllocatingLocked();\n\n    if (core->is_abandoned) {\n        LOG_ERROR(Service_Nvnflinger, \"BufferQueue has been abandoned\");\n        return Status::NoInit;\n    }\n\n    // Find the oldest valid slot\n    int found = BufferQueueCore::INVALID_BUFFER_SLOT;\n    for (int s = 0; s < BufferQueueDefs::NUM_BUFFER_SLOTS; ++s) {\n        if (slots[s].buffer_state == BufferState::Free && slots[s].graphic_buffer != nullptr) {\n            if (found == BufferQueueCore::INVALID_BUFFER_SLOT ||\n                slots[s].frame_number < slots[found].frame_number) {\n                found = s;\n            }\n        }\n    }\n\n    if (found == BufferQueueCore::INVALID_BUFFER_SLOT) {\n        return Status::NoMemory;\n    }\n\n    LOG_DEBUG(Service_Nvnflinger, \"Detached slot {}\", found);\n\n    *out_buffer = slots[found].graphic_buffer;\n    *out_fence = slots[found].fence;\n\n    core->FreeBufferLocked(found);\n    // Publish host dequeue-generation transition under the queue lock,\n    // then signal the Binder guest event only after dropping that lock.\n    core->SignalDequeueCondition();\n    lock.unlock();\n    buffer_wait_event->Signal(service_context.kernel);\n\n    return Status::NoError;\n}\n\n"
poll_detach_after = "Status BufferQueueProducer::DetachNextBuffer(std::shared_ptr<GraphicBuffer>* out_buffer,\n                                             Fence* out_fence, bool nonblocking) {\n    if (out_buffer == nullptr) {\n        LOG_ERROR(Service_Nvnflinger, \"out_buffer must not be nullptr\");\n        return Status::BadValue;\n    } else if (out_fence == nullptr) {\n        LOG_ERROR(Service_Nvnflinger, \"out_fence must not be nullptr\");\n        return Status::BadValue;\n    }\n\n    std::unique_lock lock{core->mutex, std::defer_lock};\n    if (nonblocking) {\n        // CoreTiming must remain able to deliver the guest's wakeups even\n        // while a BufferQueue owner is allocating or holds the queue mutex.\n        // Leave every slot and release fence untouched; the poll retries.\n        if (!lock.try_lock() || core->is_allocating) {\n            return Status::WouldBlock;\n        }\n    } else {\n        lock.lock();\n        core->WaitWhileAllocatingLocked();\n    }\n\n    if (core->is_abandoned) {\n        LOG_ERROR(Service_Nvnflinger, \"BufferQueue has been abandoned\");\n        return Status::NoInit;\n    }\n\n    // Find the oldest valid slot\n    int found = BufferQueueCore::INVALID_BUFFER_SLOT;\n    for (int s = 0; s < BufferQueueDefs::NUM_BUFFER_SLOTS; ++s) {\n        if (slots[s].buffer_state == BufferState::Free && slots[s].graphic_buffer != nullptr) {\n            if (found == BufferQueueCore::INVALID_BUFFER_SLOT ||\n                slots[s].frame_number < slots[found].frame_number) {\n                found = s;\n            }\n        }\n    }\n\n    if (found == BufferQueueCore::INVALID_BUFFER_SLOT) {\n        return Status::NoMemory;\n    }\n\n    LOG_DEBUG(Service_Nvnflinger, \"Detached slot {}\", found);\n\n    *out_buffer = slots[found].graphic_buffer;\n    *out_fence = slots[found].fence;\n\n    core->FreeBufferLocked(found);\n    // Publish host dequeue-generation transition under the queue lock,\n    // then signal the Binder guest event only after dropping that lock.\n    core->SignalDequeueCondition();\n    lock.unlock();\n    buffer_wait_event->Signal(service_context.kernel);\n\n    return Status::NoError;\n}\n\n"
assert dequeue_maintained.count(poll_detach_after) == 1
dequeue_maintained = dequeue_maintained.replace(poll_detach_after, poll_detach_before, 1)
assert queue_blob(dequeue_maintained) == "6d0ea89645af4da5c17c958f76c11a7d1f34215b"
if queue_blob(dequeue_maintained) == "6d0ea89645af4da5c17c958f76c11a7d1f34215b":
    attach_start = dequeue_maintained.index("Status BufferQueueProducer::AttachBuffer(")
    attach_end = dequeue_maintained.index("\nStatus BufferQueueProducer::QueueBuffer(", attach_start)
    attach_before = "Status BufferQueueProducer::AttachBuffer(s32* out_slot,\n                                         const std::shared_ptr<GraphicBuffer>& buffer) {\n    if (out_slot == nullptr) {\n        LOG_ERROR(Service_Nvnflinger, \"out_slot must not be nullptr\");\n        return Status::BadValue;\n    } else if (buffer == nullptr) {\n        LOG_ERROR(Service_Nvnflinger, \"Cannot attach nullptr buffer\");\n        return Status::BadValue;\n    }\n\n    std::unique_lock lock{core->mutex};\n    core->WaitWhileAllocatingLocked();\n\n    Status return_flags = Status::NoError;\n    s32 found{};\n\n    const auto status = WaitForFreeSlotThenRelock(false, &found, &return_flags, lock);\n    if (status != Status::NoError) {\n        return status;\n    }\n\n    // This should not happen\n    if (found == BufferQueueCore::INVALID_BUFFER_SLOT) {\n        LOG_ERROR(Service_Nvnflinger, \"No available buffer slots\");\n        return Status::Busy;\n    }\n\n    *out_slot = found;\n\n    LOG_DEBUG(Service_Nvnflinger, \"Returning slot {} flags={}\", *out_slot, return_flags);\n\n    slots[*out_slot].graphic_buffer = buffer;\n    slots[*out_slot].buffer_state = BufferState::Dequeued;\n    slots[*out_slot].fence = Fence::NoFence();\n    slots[*out_slot].request_buffer_called = true;\n\n    return return_flags;\n}\n"
    dequeue_maintained = dequeue_maintained[:attach_start] + attach_before + dequeue_maintained[attach_end:]
    assert queue_blob(dequeue_maintained) == "0b2045993b5143b369c5df7190b8b2980e11ebc0"
dequeue_old = "        Status status = WaitForFreeSlotThenRelock(async, &found, &return_flags, lock);"
dequeue_new = """#ifdef EDEN_NVNF_DEQUEUE_PROFILE
        const auto dequeue_start = ::Eden::Performance::detailed_gpu_profile.load(std::memory_order_relaxed) ? ::Eden::Performance::NowNs() : 0;
#endif
        Status status = WaitForFreeSlotThenRelock(async, &found, &return_flags, lock);
#ifdef EDEN_NVNF_DEQUEUE_PROFILE
        if (dequeue_start) ::Eden::Performance::AddSince(::Eden::Performance::guest_dequeue_wait, dequeue_start);
#endif"""
assert dequeue_pinned.count(dequeue_old) == 1
detach_before = "    *out_buffer = slots[found].graphic_buffer;\n    *out_fence = slots[found].fence;\n\n    core->FreeBufferLocked(found);\n\n    return Status::NoError;\n}"
detach_after = "    *out_buffer = slots[found].graphic_buffer;\n    *out_fence = slots[found].fence;\n\n    core->FreeBufferLocked(found);\n    // DetachBuffer and CancelBuffer wake waiting producers. The oldest-free\n    // detach path must publish the same state transition to all dequeuers.\n    // Notify under core->mutex so waiters cannot miss the transition.\n    core->SignalDequeueCondition();\n\n    return Status::NoError;\n}"
assert dequeue_pinned.count(detach_before) == 1
dequeue_expected = '#ifdef EDEN_NVNF_DEQUEUE_PROFILE\n#include "performance.h"\n#endif\n' + dequeue_pinned.replace(dequeue_old, dequeue_new)
assert dequeue_expected.count(detach_before) == 1
dequeue_expected = dequeue_expected.replace(detach_before, detach_after)
queue_before = "    item.graphic_buffer.reset();\n    item.slot = BufferItem::INVALID_BUFFER_SLOT;\n\n    if (listener_available) {"
queue_after = "    // Notify consumers with the actual queued item: keep its buffer and slot\n    // alive until the callback completes, outside the BufferQueue mutex.\n    if (listener_available) {"
assert dequeue_expected.count(queue_before) == 1
dequeue_expected = dequeue_expected.replace(queue_before, queue_after)
# Buffer history is opt-in: no per-frame clock on its default-disabled path.
history_before_1 = "        ++core->frame_counter;\n"
history_after_1 = "        // History is normally disabled: avoid unconditional wall-clock work.\n        const bool record_buffer_history = Settings::values.enable_buffer_history.GetValue();\n        ++core->frame_counter;\n"
assert dequeue_expected.count(history_before_1) == 1
dequeue_expected = dequeue_expected.replace(history_before_1, history_after_1)
history_before_2 = "        slots[slot].presentation_time = Common::g_wall_clock.GetTimeNS().count();"
history_after_2 = "        slots[slot].presentation_time = record_buffer_history\n                                            ? Common::g_wall_clock.GetTimeNS().count() : 0;"
assert dequeue_expected.count(history_before_2) == 1
dequeue_expected = dequeue_expected.replace(history_before_2, history_after_2)
history_before_3 = "if (Settings::values.enable_buffer_history.GetValue()) {"
history_after_3 = "if (record_buffer_history) {"
assert dequeue_expected.count(history_before_3) == 2
dequeue_expected = dequeue_expected.replace(history_before_3, history_after_3)
backpressure_before = "        if (too_many_buffers) {\n            LOG_ERROR(Service_Nvnflinger, \"queue size is {}, waiting\", core->queue.size());\n        }"
backpressure_after = "        if (too_many_buffers) {\n            // Backpressure is an expected queue state, not a service failure.\n            // Avoid per-wakeup ERROR formatting/output on the producer hot path.\n            LOG_DEBUG(Service_Nvnflinger, \"queue size is {}, waiting\", core->queue.size());\n        }"
assert dequeue_expected.count(backpressure_before) == 1
dequeue_expected = dequeue_expected.replace(backpressure_before, backpressure_after)

# Dequeue diagnostics must snapshot frame metadata while the core mutex is
# owned; logging a live slot outside the lock races with producer/consumer.
dequeue_frame_before_0 = "    Status return_flags = Status::NoError;\n    bool attached_by_consumer = false;\n"
dequeue_frame_after_0 = "    Status return_flags = Status::NoError;\n    bool attached_by_consumer = false;\n    u64 returned_frame_number{};\n"
assert dequeue_expected.count(dequeue_frame_before_0) == 1
dequeue_expected = dequeue_expected.replace(dequeue_frame_before_0, dequeue_frame_after_0)
dequeue_frame_before_1 = "        *out_fence = slots[found].fence;\n        slots[found].fence = Fence::NoFence();\n"
dequeue_frame_after_1 = "        *out_fence = slots[found].fence;\n        slots[found].fence = Fence::NoFence();\n        // Snapshot the slot metadata while the queue mutex is still owned.\n        returned_frame_number = slots[found].frame_number;\n"
assert dequeue_expected.count(dequeue_frame_before_1) == 1
dequeue_expected = dequeue_expected.replace(dequeue_frame_before_1, dequeue_frame_after_1)
dequeue_frame_before_2 = "            slots[*out_slot].frame_number = UINT32_MAX;\n            slots[*out_slot].graphic_buffer = graphic_buffer;\n"
dequeue_frame_after_2 = "            slots[*out_slot].frame_number = UINT32_MAX;\n            returned_frame_number = UINT32_MAX;\n            slots[*out_slot].graphic_buffer = graphic_buffer;\n"
assert dequeue_expected.count(dequeue_frame_before_2) == 1
dequeue_expected = dequeue_expected.replace(dequeue_frame_before_2, dequeue_frame_after_2)
dequeue_frame_before_3 = "    LOG_DEBUG(Service_Nvnflinger, \"returning slot={} frame={}, flags={}\", *out_slot,\n              slots[*out_slot].frame_number, return_flags);"
dequeue_frame_after_3 = "    LOG_DEBUG(Service_Nvnflinger, \"returning slot={} frame={}, flags={}\", *out_slot,\n              returned_frame_number, return_flags);"
assert dequeue_expected.count(dequeue_frame_before_3) == 1
dequeue_expected = dequeue_expected.replace(dequeue_frame_before_3, dequeue_frame_after_3)
# R435/F05: the prior producer-dequeue oracle is still useful for proving
# byte-for-byte provenance of all old maintained changes, but F05 now adds a
# producer release->guest-event listener. Project ONLY that separately tested
# change away before comparing against the historical expected TU. Fingerprint
# the complete new listener/registry block, so new unchecked code cannot be
# silently absorbed into an arbitrary skipped region.
wake_begin = "// A guest waiting on BufferQueueProducer::GetNativeHandle"
wake_end = "BufferQueueProducer::BufferQueueProducer("
assert dequeue_maintained.count(wake_begin) == 1
assert dequeue_maintained.count(wake_end) == 1
wake_block = dequeue_maintained[
    dequeue_maintained.index(wake_begin):dequeue_maintained.index(wake_end)
]
wake_fingerprint = 14695981039346656037
for wake_byte in wake_block.encode("utf-8"):
    wake_fingerprint = ((wake_fingerprint ^ wake_byte) * 1099511628211) & ((1 << 64) - 1)
assert wake_fingerprint == 0x83686626E6E9D1A7, "F05 producer release wake block changed"
dequeue_legacy_projection = dequeue_maintained.replace(wake_block, "", 1)

# Revert the F05 queue-mutex/kernel-scheduler lock-order repair *before*
# projecting older maintained producer patches onto the pinned Eden source.
# Changes must be present exactly once in their own method; unreviewed
# source drift fails the audit rather than being silently normalized.
def strip_producer_unlocked_signal(method_begin: str, method_end: str,
                                   before: str, after: str) -> None:
    global dequeue_legacy_projection
    start = dequeue_legacy_projection.index(method_begin)
    end = dequeue_legacy_projection.index(method_end, start + len(method_begin))
    part = dequeue_legacy_projection[start:end]
    assert part.count(after) == 1, ("F05 producer lock-order delta drift", method_begin, after[:100])
    part = part.replace(after, before, 1)
    dequeue_legacy_projection = (
        dequeue_legacy_projection[:start] + part + dequeue_legacy_projection[end:]
    )

strip_producer_unlocked_signal("Status BufferQueueProducer::SetBufferCount(", "Status BufferQueueProducer::WaitForFreeSlotThenRelock(",
    "    std::shared_ptr<IConsumerListener> listener;\n    {\n        std::scoped_lock lock{core->mutex};",
    "    std::shared_ptr<IConsumerListener> listener;\n    {\n        std::unique_lock lock{core->mutex};")
strip_producer_unlocked_signal("Status BufferQueueProducer::SetBufferCount(", "Status BufferQueueProducer::WaitForFreeSlotThenRelock(",
    "            // The guest may be sleeping on the Binder native wait handle.\n            buffer_wait_event->Signal(service_context.kernel);",
    "            // Publish only after releasing the queue mutex: kernel event\n            // signaling acquires the scheduler lock.\n            lock.unlock();\n            buffer_wait_event->Signal(service_context.kernel);")
strip_producer_unlocked_signal("Status BufferQueueProducer::SetBufferCount(", "Status BufferQueueProducer::WaitForFreeSlotThenRelock(",
    "        core->override_max_buffer_count = buffer_count;\n        core->SignalDequeueCondition();\n        buffer_wait_event->Signal(service_context.kernel);\n        listener = core->consumer_listener;\n    }\n\n    // Call back without lock held",
    "        core->override_max_buffer_count = buffer_count;\n        core->SignalDequeueCondition();\n        listener = core->consumer_listener;\n    }\n    buffer_wait_event->Signal(service_context.kernel);\n\n    // Call back without lock held")
strip_producer_unlocked_signal("Status BufferQueueProducer::DetachBuffer(", "Status BufferQueueProducer::AttachBuffer(",
    "Status BufferQueueProducer::DetachBuffer(s32 slot) {\n    LOG_DEBUG(Service_Nvnflinger, \"slot {}\", slot);\n\n    std::scoped_lock lock{core->mutex};",
    "Status BufferQueueProducer::DetachBuffer(s32 slot) {\n    LOG_DEBUG(Service_Nvnflinger, \"slot {}\", slot);\n\n    std::unique_lock lock{core->mutex};")
strip_producer_unlocked_signal("Status BufferQueueProducer::DetachBuffer(", "Status BufferQueueProducer::AttachBuffer(",
    "    // Match CancelBuffer: expose this freed slot to guest waiters, too.\n    buffer_wait_event->Signal(service_context.kernel);",
    "    // Host waiter publication stays under the queue lock; guest event\n    // publication must be outside it to avoid scheduler lock inversion.\n    lock.unlock();\n    buffer_wait_event->Signal(service_context.kernel);")
strip_producer_unlocked_signal("Status BufferQueueProducer::DetachBuffer(", "Status BufferQueueProducer::AttachBuffer(",
    "    std::scoped_lock lock{core->mutex};\n    core->WaitWhileAllocatingLocked();",
    "    std::unique_lock lock{core->mutex};\n    core->WaitWhileAllocatingLocked();")
strip_producer_unlocked_signal("Status BufferQueueProducer::DetachBuffer(", "Status BufferQueueProducer::AttachBuffer(",
    "    // DetachBuffer and CancelBuffer wake waiting producers. The oldest-free\n    // detach path must publish the same state transition to all dequeuers.\n    // Notify under core->mutex so waiters cannot miss the transition.\n    core->SignalDequeueCondition();\n    buffer_wait_event->Signal(service_context.kernel);",
    "    // Publish host dequeue-generation transition under the queue lock,\n    // then signal the Binder guest event only after dropping that lock.\n    core->SignalDequeueCondition();\n    lock.unlock();\n    buffer_wait_event->Signal(service_context.kernel);")
strip_producer_unlocked_signal("void BufferQueueProducer::CancelBuffer(", "Status BufferQueueProducer::Query(",
    "    std::scoped_lock lock{core->mutex};",
    "    std::unique_lock lock{core->mutex};")
strip_producer_unlocked_signal("void BufferQueueProducer::CancelBuffer(", "Status BufferQueueProducer::Query(",
    "    core->SignalDequeueCondition();\n    buffer_wait_event->Signal(service_context.kernel);",
    "    core->SignalDequeueCondition();\n    lock.unlock();\n    buffer_wait_event->Signal(service_context.kernel);")
strip_producer_unlocked_signal("Status BufferQueueProducer::Disconnect(", "Status BufferQueueProducer::SetPreallocatedBuffer(",
    "    std::shared_ptr<IConsumerListener> listener;\n    Status status = Status::NoError;",
    "    std::shared_ptr<IConsumerListener> listener;\n    Status status = Status::NoError;\n    bool released_queue = false;")
strip_producer_unlocked_signal("Status BufferQueueProducer::Disconnect(", "Status BufferQueueProducer::SetPreallocatedBuffer(",
    "                core->SignalDequeueCondition();\n                buffer_wait_event->Signal(service_context.kernel);\n                listener = core->consumer_listener;",
    "                core->SignalDequeueCondition();\n                released_queue = true;\n                listener = core->consumer_listener;")
strip_producer_unlocked_signal("Status BufferQueueProducer::Disconnect(", "Status BufferQueueProducer::SetPreallocatedBuffer(",
    "    if (listener) {\n        listener->OnBuffersReleased();",
    "    if (released_queue) {\n        buffer_wait_event->Signal(service_context.kernel);\n    }\n    if (listener) {\n        listener->OnBuffersReleased();")
strip_producer_unlocked_signal("Status BufferQueueProducer::SetPreallocatedBuffer(", "Kernel::KReadableEvent* BufferQueueProducer::GetNativeHandle(",
    "    std::scoped_lock lock{core->mutex};",
    "    std::unique_lock lock{core->mutex};")
strip_producer_unlocked_signal("Status BufferQueueProducer::SetPreallocatedBuffer(", "Kernel::KReadableEvent* BufferQueueProducer::GetNativeHandle(",
    "    core->SignalDequeueCondition();\n    buffer_wait_event->Signal(service_context.kernel);",
    "    core->SignalDequeueCondition();\n    lock.unlock();\n    buffer_wait_event->Signal(service_context.kernel);")


def strip_f05_once(before: str, after: str) -> None:
    global dequeue_legacy_projection
    assert dequeue_legacy_projection.count(after) == 1, ("F05 delta drift", after[:90])
    dequeue_legacy_projection = dequeue_legacy_projection.replace(after, before, 1)

# Opt-in F05 live-wait attribution: this is a native-only diagnostic
# insertion, not part of the upstream BufferQueue producer semantics.
strip_f05_once(
    "            if (!core->WaitForDequeueCondition(lk)) {\n"
    "                // We are no longer running\n"
    "                return Status::NoError;\n"
    "            }",
    "#ifdef EDEN_NVNF_DEQUEUE_PROFILE\n"
    "            // F05: a producer stuck inside this wait never contributes to\n"
    "            // completed DequeueBuffer timings. Publish in-flight waiters only\n"
    "            // in the opt-in profile, without changing the blocking predicate.\n"
    "            ::Eden::Performance::GuestDequeueBlockedScope blocking_scope;\n"
    "#endif\n"
    "            if (!core->WaitForDequeueCondition(lk)) {\n"
    "                // We are no longer running\n"
    "                return Status::NoError;\n"
    "            }",
)

strip_f05_once("", '#include "core/hle/service/nvnflinger/producer_listener.h"\n#include <unordered_map>\n')
strip_f05_once(
    '    buffer_wait_event = service_context.CreateEvent("BufferQueue:WaitEvent");',
    '    buffer_wait_event = service_context.CreateEvent("BufferQueue:WaitEvent");\n'
    '    auto wake = std::make_shared<ProducerReleaseWake>(buffer_wait_event, service_context.kernel);\n'
    '    std::scoped_lock lock{release_wakes_mutex};\n'
    '    release_wakes.emplace(this, std::move(wake));',
)
strip_f05_once(
    "BufferQueueProducer::~BufferQueueProducer() {\n"
    "    service_context.CloseEvent(buffer_wait_event);\n}",
    "BufferQueueProducer::~BufferQueueProducer() {\n"
    "    std::shared_ptr<ProducerReleaseWake> wake;\n"
    "    {\n"
    "        std::scoped_lock lock{release_wakes_mutex};\n"
    "        const auto it = release_wakes.find(this);\n"
    "        if (it != release_wakes.end()) {\n"
    "            wake = std::move(it->second);\n"
    "            release_wakes.erase(it);\n"
    "        }\n"
    "    }\n"
    "    if (wake) wake->Stop();\n"
    "    service_context.CloseEvent(buffer_wait_event);\n}",
)
strip_f05_once(
    '        core->connected_producer_listener = listener;',
    '        // HOS IPC connects with no guest listener. Always keep a local wake\n'
    '        // callback so the kernel wait handle is signalled on consumer release.\n'
    '        // Preserve an explicit listener by forwarding its notification.\n'
    '        if (const auto wake = GetReleaseWake(this)) {\n'
    '            wake->SetDelegate(listener);\n'
    '            core->connected_producer_listener = wake;\n'
    '        } else {\n'
    '            core->connected_producer_listener = listener;\n'
    '        }',
)
# Three pre-existing producer-side free/reset paths also wake the guest
# Binder event when their host dequeue condition changes (F05).
strip_f05_once(
    "            core->override_max_buffer_count = 0;\n"
    "            core->SignalDequeueCondition();\n"
    "            return Status::NoError;",
    "            core->override_max_buffer_count = 0;\n"
    "            core->SignalDequeueCondition();\n"
    "            // The guest may be sleeping on the Binder native wait handle.\n"
    "            buffer_wait_event->Signal(service_context.kernel);\n"
    "            return Status::NoError;",
)
strip_f05_once(
    "    core->FreeBufferLocked(slot);\n"
    "    core->SignalDequeueCondition();\n\n"
    "    return Status::NoError;",
    "    core->FreeBufferLocked(slot);\n"
    "    core->SignalDequeueCondition();\n"
    "    // Match CancelBuffer: expose this freed slot to guest waiters, too.\n"
    "    buffer_wait_event->Signal(service_context.kernel);\n\n"
    "    return Status::NoError;",
)
strip_f05_once(
    "    // Notify under core->mutex so waiters cannot miss the transition.\n"
    "    core->SignalDequeueCondition();\n\n"
    "    return Status::NoError;",
    "    // Notify under core->mutex so waiters cannot miss the transition.\n"
    "    core->SignalDequeueCondition();\n"
    "    buffer_wait_event->Signal(service_context.kernel);\n\n"
    "    return Status::NoError;",
)

# QueueBuffer replacement also frees an old tracked slot; publish a guest
# Binder wake just as CancelBuffer, Detach and consumer ReleaseBuffer do.
strip_f05_once(
    "    BufferItem item;\n"
    "    std::shared_ptr<IConsumerListener> listener_available;\n"
    "    std::shared_ptr<IConsumerListener> listener_replaced;",
    "    BufferItem item;\n"
    "    std::shared_ptr<IConsumerListener> listener_available;\n"
    "    std::shared_ptr<IConsumerListener> listener_replaced;\n"
    "    bool recycled_queued_slot = false;",
)
strip_f05_once(
    "            if (front->is_droppable && core->StillTracking(*front)) {\n"
    "                slots[front->slot].buffer_state = BufferState::Free;\n"
    "                if (record_buffer_history) {",
    "            if (front->is_droppable && core->StillTracking(*front)) {\n"
    "                slots[front->slot].buffer_state = BufferState::Free;\n"
    "                recycled_queued_slot = true;\n"
    "                if (record_buffer_history) {",
)
strip_f05_once(
    "",
    "    if (recycled_queued_slot) {\n"
    "        // KEvent::Signal takes the guest scheduler lock. Never acquire it\n"
    "        // while holding the BufferQueue mutex: an unblocked guest may\n"
    "        // reenter Binder/BufferQueue and reverse that lock order.\n"
    "        buffer_wait_event->Signal(service_context.kernel);\n"
    "    }\n\n",
)
assert dequeue_legacy_projection == dequeue_expected, (
    "Maintained queue-dequeue provenance or the F05 release wake delta diverged"
)
assert 'check-fc27-f05-producer-release-wake-host.py' in (
    root / ".github/workflows/encore-core-fast-gate.yml").read_text()

# Compile one maintained source; CMake owns DEV's compile-time profiler switch.
assert c.count('buffer_queue_producer_standard.cpp') == 0
assert c.count('target_compile_definitions(core PRIVATE EDEN_NVNF_DEQUEUE_PROFILE=1)') == 0
assert c.count('list(APPEND core_sources "${EDEN_MAINTAINED_PROFILE_DEQUEUE}")') == 1
assert c.count('list(REMOVE_ITEM core_sources "hle/service/nvnflinger/buffer_queue_producer.cpp")') == 1
assert 'if(NOT EXISTS "${EDEN_MAINTAINED_PROFILE_DEQUEUE}")' in c
assert 'write_derived("${PORT_BUILD_DIR}/buffer_queue_producer.cpp"' not in c
assert "producer_source" not in c and "producer_old" not in c
# F05: pinned-to-maintained consumer delta for abandonment wake.
consumer_rel = "core/hle/service/nvnflinger/buffer_queue_consumer.cpp"
consumer_pinned = (sources / "eden/src" / consumer_rel).read_text()
consumer_active = (active / "eden/src" / consumer_rel).read_text()
consumer_start = "Status BufferQueueConsumer::Disconnect() {"
consumer_end = "\nStatus BufferQueueConsumer::GetReleasedBuffers("
assert consumer_pinned.count(consumer_start) == 1 and consumer_pinned.count(consumer_end) == 1
consumer_old = consumer_pinned[consumer_pinned.index(consumer_start):
                               consumer_pinned.index(consumer_end)]
consumer_new = """Status BufferQueueConsumer::Disconnect() {
    LOG_DEBUG(Service_Nvnflinger, "called");

    std::shared_ptr<IProducerListener> producer_listener;
    {
        std::scoped_lock lock{core->mutex};
        if (core->consumer_listener == nullptr) {
            LOG_ERROR(Service_Nvnflinger, "no consumer is connected");
            return Status::BadValue;
        }

        core->is_abandoned = true;
        core->consumer_listener = nullptr;
        core->queue.clear();
        core->FreeAllBuffersLocked();
        core->SignalDequeueCondition();
        // A guest blocked on the producer's Binder native handle cannot
        // observe the host condition variable. Publish the terminal wake
        // through the same release listener used for ordinary buffer frees.
        producer_listener = std::move(core->connected_producer_listener);
    }

    // Release callbacks must never execute under core->mutex: a guest or
    // external listener can reenter the queue and otherwise deadlock.
    if (producer_listener) {
        producer_listener->OnBufferReleased();
    }
    return Status::NoError;
}
"""
# Revert only reviewed F05 additions to the pinned source, not arbitrary
# consumer text. Every replacement is unique and changes fail this audit.
assert consumer_active.count(consumer_new) == 1
consumer_legacy_projection = consumer_active.replace(consumer_new, consumer_old, 1)

def strip_consumer_f05_once(before: str, after: str) -> None:
    global consumer_legacy_projection
    assert consumer_legacy_projection.count(after) == 1, (
        "F05 consumer acquisition delta drift", after[:120])
    consumer_legacy_projection = consumer_legacy_projection.replace(after, before, 1)

# F05: discard of an untracked/stale buffer is NOT a release of an
# available producer slot. Keep the new notification predicate independent
# of the host dequeuer's more general queue-size broadcast.
strip_consumer_f05_once(
    "    bool dropped_queued_frames = false;",
    "    bool dropped_queued_frames = false;\n"
    "    bool freed_tracked_slot = false;",
)
strip_consumer_f05_once(
    "                slots[front->slot].buffer_state = BufferState::Free;\n"
    "            }\n\n"
    "            core->queue.erase(front);",
    "                slots[front->slot].buffer_state = BufferState::Free;\n"
    "                freed_tracked_slot = true;\n"
    "            }\n\n"
    "            core->queue.erase(front);",
)
strip_consumer_f05_once(
    "                const auto listener = core->connected_producer_listener;\n"
    "                lock.unlock();\n"
    "                if (listener) listener->OnBufferReleased();",
    "                if (freed_tracked_slot) {\n"
    "                    const auto listener = core->connected_producer_listener;\n"
    "                    lock.unlock();\n"
    "                    if (listener) listener->OnBufferReleased();\n"
    "                }",
)
strip_consumer_f05_once(
    "    if (dropped_queued_frames) {\n"
    "        // A dropped queued buffer is another producer-availability transition.",
    "    if (freed_tracked_slot) {\n"
    "        // Only a freed tracked slot creates a guest producer-availability transition.",
)

strip_consumer_f05_once(
    "    std::scoped_lock lock{core->mutex};",
    "    std::unique_lock lock{core->mutex};\n"
    "    bool dropped_queued_frames = false;",
)
strip_consumer_f05_once(
    "            core->queue.erase(front);\n"
    "            front = core->queue.begin();",
    "            core->queue.erase(front);\n"
    "            dropped_queued_frames = true;\n"
    "            front = core->queue.begin();",
)
strip_consumer_f05_once(
    '            LOG_DEBUG(Service_Nvnflinger, "defer desire={} expect={}", desired_present,\n'
    '                      expected_present.count());\n'
    '            return Status::PresentLater;',
    '            LOG_DEBUG(Service_Nvnflinger, "defer desire={} expect={}", desired_present,\n'
    '                      expected_present.count());\n'
    '            if (dropped_queued_frames) {\n'
    '                // Even without an acquired frame, discarded entries can make\n'
    '                // producer progress. Wake both host dequeuers and guest Binder\n'
    '                // waiters. Never invoke a callback while core->mutex is held.\n'
    '                core->SignalDequeueCondition();\n'
    '                const auto listener = core->connected_producer_listener;\n'
    '                lock.unlock();\n'
    '                if (listener) listener->OnBufferReleased();\n'
    '            }\n'
    '            return Status::PresentLater;',
)
strip_consumer_f05_once(
    "    core->queue.erase(front);\n\n"
    "    // We might have freed a slot while dropping old buffers, or the producer  may be blocked\n"
    "    // waiting for the number of buffers in the queue to decrease.\n"
    "    core->SignalDequeueCondition();\n\n"
    "    return Status::NoError;",
    "    core->queue.erase(front);\n\n"
    "    // We might have freed a slot while dropping old buffers, or the producer\n"
    "    // may be blocked waiting for the number of queued buffers to decrease.\n"
    "    core->SignalDequeueCondition();\n"
    "    if (dropped_queued_frames) {\n"
    "        // A dropped queued buffer is another producer-availability transition.\n"
    "        // The host condition is insufficient for the guest's Binder wait handle.\n"
    "        const auto listener = core->connected_producer_listener;\n"
    "        lock.unlock();\n"
    "        if (listener) listener->OnBufferReleased();\n"
    "    }\n\n"
    "    return Status::NoError;",
)
assert consumer_legacy_projection == consumer_pinned, (
    "Maintained consumer acquire/disconnect diverged from pinned reviewed F05 deltas"
)
assert c.count('list(REMOVE_ITEM core_sources "hle/service/nvnflinger/buffer_queue_consumer.cpp")') == 1
assert c.count('list(APPEND core_sources "\x24{EDEN_MAINTAINED_NVNF_CONSUMER}")') == 1
print("VENDOR_MAINTAINED_NVNF_CONSUMER_PARITY_PASS: teardown Binder wake")

print("VENDOR_MAINTAINED_DEQUEUE_PARITY_PASS: wait timing, detach wake, DEV selection")

print("VENDOR_MAINTAINED_NVCTRL_PARITY_PASS: async callback capture, quiet clock, DEV selection")

print("VENDOR_MAINTAINED_FS_IFILE_PARITY_PASS: pinned native DEV source, no CMake rewrite")



# HLE request dispatch: reproduce both historical CMake substitutions against
# the pinned file. The filesystem caller probe is applied to BOTH dispatch
# wrappers, even though we intentionally make no new runtime behavior changes.
hle_rel = "core/hle/service/service.cpp"
hle_pinned = (sources / "eden/src" / hle_rel).read_text()
hle_maintained = (active / "eden/src" / hle_rel).read_text()
hle_expected = '#include "performance.h"\n#include "core/arm/debug.h"\n' + hle_pinned
hle_calls = ("        InvokeRequest(ctx);", "            InvokeRequestTipc(ctx);")
hle_metric = """            if (profile_hle)
                ::Eden::Performance::RecordHle(service_name, ctx.GetCommand(), ::Eden::Performance::NowNs() - hle_start);
"""
for call in hle_calls:
    assert hle_expected.count(call) == 1, ("missing pinned HLE request dispatch", call)
    wrapper = ("""        {
            const bool profile_hle = ::Eden::Performance::detailed_gpu_profile.load(std::memory_order_relaxed);
            const auto hle_start = profile_hle ? ::Eden::Performance::NowNs() : 0;
""" + call + "\n" + hle_metric + "        }")
    hle_expected = hle_expected.replace(call, wrapper)
assert hle_expected.count(hle_metric) == 2
hle_trace = """            if (::Eden::Performance::trace_fs_callers.load(std::memory_order_relaxed) && std::string_view{service_name} == "IFileSystem") {
                std::string frames;
                for (const auto& entry : Core::GetBacktrace(&ctx.GetThread()))
                    frames += fmt::format(" {}+{:X}", entry.module, entry.offset);
                LOG_WARNING(Service_FS, "EDEN_FS_CALLER command={} thread={} name={} frames={}", ctx.GetCommand(),
                            ctx.GetThread().GetThreadId(), Core::GetThreadName(&ctx.GetThread()).value_or("-"), frames);
            }
"""
hle_expected = hle_expected.replace(hle_metric, hle_metric + hle_trace)
# R23 #54 moves per-guest read pacing into IStorage; the legacy common
# HLE 600us NVDEC sleep must not remain. Reconstruct the new source
# from exact historical diagnostics plus these three intentional changes.
hle_dispatch_r23 = (
    ('    , is_i_storage{std::string_view{service_name_} == "IStorage"}\n', ''),
    ('    const auto command = ctx.GetCommand();\n'
     '    auto it = handlers.find(command);\n'
     '    const bool is_cmd_read = command == 0;',
     '    auto it = handlers.find(ctx.GetCommand());'),
    ('    if (is_i_storage && is_cmd_read) {\n'
     '        const auto* const process = ctx.GetThread().GetOwnerProcess();\n'
     '        if (process != nullptr && system.IsNVDECActiveForProcess(process->GetId())) {\n'
     '            std::this_thread::sleep_for(std::chrono::microseconds{600});\n'
     '        }\n'
     '    }', ''),
)
for earlier, later in hle_dispatch_r23:
    assert hle_expected.count(earlier) == 1, "R23 HLE historical context moved"
    hle_expected = hle_expected.replace(earlier, later, 1)
assert "std::this_thread::sleep_for(std::chrono::microseconds{600})" not in hle_maintained
assert "is_i_storage" not in hle_maintained
# The selected shared HLE owner also gained the reviewed NS1 optional
# no-op registry and explicit fail-closed response for known unsupported
# commands. Rewind only those byte-sealed additions on an audit copy; the
# shipping source and the R23/FC27 runtime behaviour stay unchanged.
_hle_bytes = hle_maintained.encode("utf-8")
_hle_blob = hashlib.sha1(
    b"blob " + str(len(_hle_bytes)).encode() + b"\0" + _hle_bytes
).hexdigest()
# Rewind only the exact reviewed IPC publication delta on the audit copy.
# Retain the complete predecessor hash and the historical parity checks.
if _hle_blob == "a25bb04daa5d60387f37ac86dc33be2d76702e09":
    _old_publication = "    if (system.IsPoweredOn()) {\n        ctx.WriteToOutgoingCommandBuffer();\n    }"
    _new_publication = "    if (system.IsPoweredOn() && !ctx.GetIsDeferred()) {\n        const auto publication_result = ctx.WriteToOutgoingCommandBuffer();\n        if (R_FAILED(publication_result)) {\n            return publication_result;\n        }\n    }"
    assert hle_maintained.count(_new_publication) == 1
    hle_maintained = hle_maintained.replace(_new_publication, _old_publication, 1)
    _raw = hle_maintained.encode("utf-8")
    _hle_blob = hashlib.sha1(b"blob " + str(len(_raw)).encode() + b"\0" + _raw).hexdigest()
    assert _hle_blob == "bc293c4f0b404f790f3dabc421c3fcb048fb542a", ("IPC publication predecessor changed", _hle_blob)
# The current baseline selects platform generation from effective NPDM state.
if _hle_blob == "bc293c4f0b404f790f3dabc421c3fcb048fb542a":
    _old_generation = "    // Eden's pre-NS2 KProcess has no IsSwitch2() field. An NPDM-confirmed\n    // 04xxxxxxxxxxxxxx program ID is the exact NS2 platform family.\n    return process != nullptr && (process->GetProgramId() >> 56) == 0x04;"
    _new_generation = "    // Use the generation carried by the effective NPDM-loaded process. Do not\n    // infer platform generation from a game/program-id prefix.\n    return process != nullptr && process->IsSwitch2();"
    assert hle_maintained.count(_new_generation) == 1
    hle_maintained = hle_maintained.replace(_new_generation, _old_generation, 1)
    _raw = hle_maintained.encode("utf-8")
    _hle_blob = hashlib.sha1(b"blob " + str(len(_raw)).encode() + b"\0" + _raw).hexdigest()
    assert _hle_blob == "e388765fb2cf372adc01c2c3ec174955659ccc2a", ("NPDM HLE predecessor changed", _hle_blob)
# The shipping HLE predecessor was extended by the reviewed NX2
# typed-placeholder replies in vendor f5c80c9. Reconstruct exactly the
# pre-NX2 HLE snapshot on an AUDIT COPY before applying the historical
# NS1 optional-noop reversal below. Assert both complete Git blob hashes.
if _hle_blob == "e388765fb2cf372adc01c2c3ec174955659ccc2a":
    _h = hle_maintained
    for _include in (
        "#include <set>\n",
        "#include <mutex>\n",
        "#include <string>\n",
        '#include "core/hle/kernel/k_thread.h"\n',
        '#include "core/hle/kernel/k_event.h"\n',
        '#include "core/hle/service/kernel_helpers.h"\n',
        '#include "core/hle/service/nx2_stub_interface.h"\n',
    ):
        assert _h.count(_include) == 1, ("NX2 HLE include drift", _include)
        _h = _h.replace(_include, "", 1)
    _new_teardown = """    // Wait for requests and retire the per-service placeholder event.
    const auto guard = ServiceFrameworkBase::LockService();
    if (stub_event) {
        stub_context->CloseEvent(stub_event);
    }"""
    _old_teardown = """    // Wait for other threads to release access before destroying
    const auto guard = ServiceFrameworkBase::LockService();"""
    assert _h.count(_new_teardown) == 1
    _h = _h.replace(_new_teardown, _old_teardown, 1)
    _start = _h.index("namespace {\n\nconstexpr u32 Nx2StubWords")
    _end = _h.index("void ServiceFrameworkBase::RegisterHandlersBase(", _start)
    _stub = _h[_start:_end]
    assert all(item in _stub for item in (
        "bool IsNx2PlaceholderCaller(", "void ServiceFrameworkBase::StubReplyZeroed(",
        "void ServiceFrameworkBase::StubReplyEvent(",
        "void ServiceFrameworkBase::StubReplyInterface("))
    _h = _h[:_start] + _h[_end:]
    _start = _h.index(
        "    if (Settings::values.use_auto_stub ||",
        _h.index("void ServiceFrameworkBase::ReportUnimplementedFunction("))
    _end = _h.index(
        "}\n\nvoid ServiceFrameworkBase::InvokeRequest(", _start)
    _old_report = """    system.GetReporter().SaveUnimplementedFunctionReport(ctx, ctx.GetCommand(), function_name, service_name);
    UNIMPLEMENTED_MSG("Unknown / unimplemented {}", fmt::to_string(buf));
    if (Settings::values.use_auto_stub) {
        LOG_WARNING(Service, "Using auto stub fallback!");
        IPC::ResponseBuilder rb{ctx, 2};
        rb.Push(ResultSuccess);
    } else if (info != nullptr) {
        // not implemented yet on Encore: this command ID is known, but no handler contract exists.
        // Fail closed instead of leaving request words in the outgoing IPC buffer or faking success.
        LOG_WARNING(Service, "Known command has no Encore implementation: {}::{} ({})", service_name,
                    ctx.GetCommand(), function_name);
        IPC::ResponseBuilder rb{ctx, 2};
        rb.Push(Kernel::ResultNotImplemented);
    }
"""
    _h = _h[:_start] + _old_report + _h[_end:]
    _raw = _h.encode("utf-8")
    _reconstructed = hashlib.sha1(
        b"blob " + str(len(_raw)).encode() + b"\0" + _raw
    ).hexdigest()
    assert _reconstructed == "be358b0db916b14ab3e92b22a67ec56505b3d86e", (
        "Lichii NX2 HLE predecessor changed", _reconstructed)
    hle_maintained = _h
    _hle_blob = _reconstructed
if _hle_blob == "be358b0db916b14ab3e92b22a67ec56505b3d86e":
    _h = hle_maintained
    _include = '#include "core/hle/kernel/svc_results.h"\n'
    assert _h.count(_include) == 1
    _h = _h.replace(_include, "", 1)
    _helper_start = _h.index("[[nodiscard]] static bool IsSafeOptionalNoOp(")
    _helper_end = _h.index("/// @brief Creates a function string", _helper_start)
    _helper = _h[_helper_start:_helper_end]
    assert 'service_name == "pdm:ntfy"' in _helper
    assert 'service_name == "erpt:c"' in _helper
    assert 'service_name == "ISelfController"' in _helper
    _h = _h[:_helper_start] + _h[_helper_end:]
    _no_op_start = _h.index("    if (info != nullptr && IsSafeOptionalNoOp(")
    _no_op_end = _h.index(
        "    system.GetReporter().SaveUnimplementedFunctionReport", _no_op_start
    )
    _no_op = _h[_no_op_start:_no_op_end]
    assert "rb.Push(ResultSuccess);" in _no_op and "return;" in _no_op
    _h = _h[:_no_op_start] + _h[_no_op_end:]
    _known_fail_closed = """    } else if (info != nullptr) {
        // not implemented yet on Encore: this command ID is known, but no handler contract exists.
        // Fail closed instead of leaving request words in the outgoing IPC buffer or faking success.
        LOG_WARNING(Service, "Known command has no Encore implementation: {}::{} ({})", service_name,
                    ctx.GetCommand(), function_name);
        IPC::ResponseBuilder rb{ctx, 2};
        rb.Push(Kernel::ResultNotImplemented);
    }
}"""
    assert _h.count(_known_fail_closed) == 1
    _h = _h.replace(_known_fail_closed, "    }\n}", 1)
    hle_maintained = _h
assert hle_maintained == hle_expected, (
    "R23 per-IStorage pacing changed HLE beyond three reviewed mutations")
print("ENCORE_R23_HLE_DISPATCH_ISOLATION_PASS", "legacy_600us_sleep=0", "profile_receipts=2")
# Synchronous IPC: request ID and timing are captured BEFORE the potentially
# blocking call; the exact historical body is maintained, not regenerated.
ipc_rel = "core/hle/kernel/svc/svc_ipc.cpp"
ipc_pinned = (sources / "eden/src" / ipc_rel).read_text()
ipc_maintained = (active / "eden/src" / ipc_rel).read_text()
ipc_old = "    R_RETURN(session->SendSyncRequest(kernel, message, buffer_size));"
ipc_new = """    const bool ipc_profile = ::Eden::Performance::detailed_gpu_profile.load(std::memory_order_relaxed);
    const auto ipc_start = ipc_profile ? ::Eden::Performance::NowNs() : 0;
    const auto ipc_tid = ipc_profile ? GetCurrentThread(kernel).GetThreadId() : 0;
    auto* const ipc_slot = ipc_profile ? ::Eden::Performance::BeginGuestIpc(ipc_tid, ipc_start) : nullptr;
    const Result ipc_result = session->SendSyncRequest(kernel, message, buffer_size);
    if (ipc_profile) ::Eden::Performance::FinishGuestIpc(ipc_slot, ipc_tid, ipc_start, ::Eden::Performance::NowNs() - ipc_start);
    R_RETURN(ipc_result);"""
assert ipc_pinned.count(ipc_old) == 1
ipc_timeout_old = """                timeout = kernel.HardwareTimer().GetTick() + offset_tick + 2;
                if (timeout <= 0) {
                    timeout = (std::numeric_limits<s64>::max)();
                }"""
ipc_timeout_fixed = """                s64 absolute{};
                if (__builtin_add_overflow(kernel.HardwareTimer().GetTick(), offset_tick,
                                           &absolute) ||
                    __builtin_add_overflow(absolute, s64{2}, &absolute) ||
                    absolute <= 0) {
                    timeout = (std::numeric_limits<s64>::max)();
                } else {
                    timeout = absolute;
                }"""
assert ipc_pinned.count(ipc_timeout_old) == 1
ipc_index_old = """            s32 index;
            Result result = KSynchronizationObject::Wait(kernel, std::addressof(index), objs, num_objects, timeout);"""
ipc_index_fixed = """            // Wait may return cancellation/termination before setting the index.
            // Never propagate an indeterminate slot on non-timeout failures.
            s32 index{-1};
            Result result = KSynchronizationObject::Wait(kernel, std::addressof(index), objs, num_objects, timeout);"""
assert ipc_pinned.count(ipc_index_old) == 1
ipc_expected = ('#include "performance.h"\n' +
                ipc_pinned.replace(ipc_old, ipc_new).replace(ipc_timeout_old, ipc_timeout_fixed).replace(ipc_index_old, ipc_index_fixed))
assert ipc_maintained == ipc_expected, (
    "Maintained DEV IPC source diverges from pinned + profiler + deadline and slot guards")
ipc_standard = (active / "eden/src/core/hle/kernel/svc/svc_ipc_standard.cpp").read_text()
# Final IPC source adds one fail-closed check *only* for impossible success
# indices; DEV remains the pinned profile with its instrumented timestamps.
ipc_success_old = """            if (R_SUCCEEDED(result)) {
                KServerSession* session = objs[index]->DynamicCast<KServerSession*>();"""
ipc_success_safe = """            if (R_SUCCEEDED(result)) {
                // Even a successful wake must identify an actual queued object.
                // Fail closed rather than indexing before/after the wait buffer
                // if an unexpected native wakeup publishes an invalid slot.
                if (index < 0 || index >= num_objects || objs[index] == nullptr) {
                    *out_index = -1;
                    R_THROW(ResultOutOfRange);
                }
                KServerSession* session = objs[index]->DynamicCast<KServerSession*>();"""
assert ipc_pinned.count(ipc_success_old) == 1
ipc_standard_expected = (ipc_pinned.replace(ipc_timeout_old, ipc_timeout_fixed)
                         .replace(ipc_index_old, ipc_index_fixed)
                         .replace(ipc_success_old, ipc_success_safe))

# Lichii 3140648 adds one reviewed scheduling handoff around SendSyncRequest:
# same-core lower-priority workers are allowed to reach their first blocking
# point before the caller reuses stack-backed startup arguments. Reverse that
# complete function and its two new includes, then require byte-for-byte parity
# with the already reconstructed timeout/index/success-slot source.
def _whole_function(text, signature):
    assert text.count(signature) == 1, signature
    start = text.index(signature)
    opening = text.index("{", start)
    depth = 0
    for pos in range(opening, len(text)):
        if text[pos] == "{":
            depth += 1
        elif text[pos] == "}":
            depth -= 1
            if depth == 0:
                return text[start:pos + 1]
    raise AssertionError(("unbalanced function", signature))

ipc_send_signature = "Result SendSyncRequestImpl("
ipc_standard_send = _whole_function(ipc_standard, ipc_send_signature)
ipc_pinned_send = _whole_function(ipc_pinned, ipc_send_signature)
for marker in (
    "GetPendingStartedThreads()",
    "std::chrono::milliseconds(20)",
    "KScopedSchedulerLock sl{kernel};",
    "thread->Close(kernel);",
    "pending.clear();",
):
    assert marker in ipc_standard_send, ("Lichii 3140648 IPC handoff missing", marker)
    assert marker not in ipc_pinned_send, ("Pinned Eden unexpectedly contains handoff", marker)

ipc_standard_rewound = ipc_standard.replace(
    ipc_standard_send, ipc_pinned_send, 1)
assert ipc_standard_rewound.count("#include <chrono>\n\n") == 1
ipc_standard_rewound = ipc_standard_rewound.replace("#include <chrono>\n\n", "", 1)
ipc_scheduler_include = '#include "core/hle/kernel/k_scheduler.h"\n'
assert ipc_standard_rewound.count(ipc_scheduler_include) == 1
ipc_standard_rewound = ipc_standard_rewound.replace(ipc_scheduler_include, "", 1)
assert ipc_standard_rewound == ipc_standard_expected, (
    "Maintained normal IPC diverges beyond reviewed Lichii 3140648 handoff + "
    "deadline/index/success-slot fixes")
print("VENDOR_MAINTAINED_IPC_3140648_REVERSE_PASS", "handoff=exact", "includes=exact")
assert 'list(APPEND core_sources "${EDEN_MAINTAINED_SVC_IPC_STANDARD}")' in c
# The maintained normal SVC now owns the native IPC process; the old
# HLE/DEV services remain exact source-provenance witnesses but are not
# separately selectable or compiled into the unified application.
assert 'EDEN_MAINTAINED_PROFILE_HLE_SERVICE' not in c
assert 'EDEN_MAINTAINED_PROFILE_SVC_IPC' not in c
assert c.count('list(APPEND core_sources "${EDEN_MAINTAINED_SVC_IPC_STANDARD}")') == 1
assert c.count('list(REMOVE_ITEM core_sources "hle/kernel/svc/svc_ipc.cpp")') == 1
assert 'list(REMOVE_ITEM core_sources "hle/service/service.cpp" "hle/kernel/svc/svc_ipc.cpp")' not in c
for legacy_name in ('hle_service.cpp','svc_ipc.cpp'):
    assert f'write_derived("${{PORT_BUILD_DIR}}/{legacy_name}"' not in c
for name in ("hle_source", "ipc_source", "hle_call", "ipc_old"):
    # Reject only the former standalone rewrite variables. New tracked owners
    # legitimately use names such as eden_ns2_early_hle_sources.
    assert not re.search(rf"(?<![A-Za-z0-9_]){name}(?![A-Za-z0-9_])", c), (
        "legacy configure-time HLE rewrite still referenced", name)
print("VENDOR_MAINTAINED_HLE_IPC_PARITY_PASS: both dispatches, caller traces, guest IPC attribution, DEV source unselected")

# Native common/runtime unit selection must be real maintained C++, not
# transient CMake string-rewritten source. Exact source parity is checked,
# with the former absolute include replaced by the tracked include directory.
thread_rel = "common/thread.cpp"
thread_original = (sources / "eden/src" / thread_rel).read_text()
thread_maintained = (active / "eden/src" / thread_rel).read_text()
thread_old = "void SetCurrentThreadName(const char* name) {"
thread_new = thread_old + "\n    ::Eden::Performance::RegisterWorker(name);"
assert thread_original.count(thread_old) == 1
assert thread_maintained == '#include "performance.h"\n' + thread_original.replace(thread_old, thread_new)
assert c.count('list(APPEND common_sources "${EDEN_MAINTAINED_NATIVE_THREAD}")') == 1
assert 'list(REMOVE_ITEM common_sources thread.cpp)' in c
assert 'write_derived("${PORT_BUILD_DIR}/thread.cpp"' not in c
assert 'file(READ "${PROJECT_SOURCE_DIR}/src/common/thread.cpp" thread_source)' not in c
fs_native_rel = "common/fs/fs.cpp"
fs_native_original = (sources / "eden/src" / fs_native_rel).read_text()
fs_native_maintained = (active / "eden/src" / fs_native_rel).read_text()
fs_native_old = "fs::directory_iterator(path, ec)"
assert fs_native_original.count(fs_native_old) == 2
fs_native_expected = '#include "native_directory.h"\n' + fs_native_original.replace(
    fs_native_old, "Eden::ReadNativeDirectory(path, ec)")
assert fs_native_maintained == fs_native_expected
assert c.count('list(APPEND common_sources "${EDEN_MAINTAINED_NATIVE_FS}")') == 1
assert 'list(REMOVE_ITEM common_sources fs/fs.cpp)' in c
assert 'write_derived("${PORT_BUILD_DIR}/fs.cpp"' not in c
assert 'file(READ "${PROJECT_SOURCE_DIR}/src/common/fs/fs.cpp" fs_source)' not in c
assert 'target_include_directories(common PRIVATE "${EDEN_PORT_DIR}")' in c
# Verify native common sources are selected exactly once and originals removed.
native_common_block = c.split("    get_target_property(common_sources common SOURCES)", 1)[1].split(
    '    set_property(TARGET common PROPERTY SOURCES "${common_sources}")', 1)[0]
assert native_common_block.count("list(REMOVE_ITEM common_sources thread.cpp)") == 1
assert native_common_block.count("list(REMOVE_ITEM common_sources fs/fs.cpp)") == 1
assert native_common_block.count("list(APPEND common_sources") == 4
for former_read in ("thread_source", "fs_source"):
    assert former_read not in native_common_block
for name in ("EDEN_MAINTAINED_NATIVE_THREAD", "EDEN_MAINTAINED_NATIVE_FS"):
    assert ('if(NOT EXISTS "${' + name + '}")') in native_common_block

print("VENDOR_MAINTAINED_COMMON_RUNTIME_PARITY_PASS: thread name, two iterators, native-only selection")

# Native CPU feature detection: move the CPUID 0x15 fallback out of its
# leaf-specific block without changing the existing host frequency heuristic.
cpu_rel = "common/cpu_features.cpp"
cpu_pinned = (sources / "eden/src" / cpu_rel).read_text()
cpu_active = (active / "eden/src" / cpu_rel).read_text()
cpu_fallback = """        } else {
            caps.tsc_frequency = X64::EstimateRDTSCFrequency();
        }"""
cpu_leaf16 = "    if (max_std_fn >= 0x16) {"
cpu_leaf16_new = """    if (caps.invariant_tsc && caps.tsc_frequency < 1'000'000'000ULL) {
        caps.tsc_frequency = X64::EstimateRDTSCFrequency();
    }

    if (max_std_fn >= 0x16) {"""
assert cpu_pinned.count(cpu_fallback) == cpu_pinned.count(cpu_leaf16) == 1
cpu_expected = cpu_pinned.replace(cpu_fallback, "        }").replace(cpu_leaf16, cpu_leaf16_new)
# N76/N77 adds only the audited, opt-in guest-rate block to the shared owner.
# Reverse its exact bytes for the original TSC parity check; reject drift.
ns2_cpu_header = "#ifdef EDEN_NS2_GUEST_COUNTER\n#include \"encore/guest_counter_policy.h\"\n#endif\n"
ns2_cpu_block = "#ifdef EDEN_NS2_GUEST_COUNTER\n    // Shared guest-clock policy: Nintendo's second-generation SDK converts\n    // CNT ticks using 31.25 MHz. Keep the original fast path for Switch 1.\n    if (Eden::GuestCounter::Rate() != Eden::GuestCounter::Switch1Hz) {\n        if (!invariant)\n            return static_cast<s64>(Eden::GuestCounter::NanosecondsToGuest(\n                static_cast<u64>(GetUptime())));\n        const u64 factor = Eden::GuestCounter::NativeFactor();\n        if (factor != 0)\n            return MultiplyHigh(GetUptime(), factor);\n        // A missing host clock calibration must not divide by zero or\n        // silently keep the wrong 19.2 MHz guest rate.\n        if (rdtsc_frequency == 0)\n            return 0;\n        return MultiplyHigh(GetUptime(),\n                            GetFixedPoint64Factor(Eden::GuestCounter::Rate(),\n                                                  rdtsc_frequency));\n    }\n#endif\n"
if "#ifdef EDEN_NS2_GUEST_COUNTER" in cpu_active:
    assert cpu_active.count(ns2_cpu_header) == 1, "N76 header modified or duplicated"
    assert cpu_active.count(ns2_cpu_block) == 1, "N76 timing block modified or duplicated"
    cpu_active = cpu_active.replace(ns2_cpu_header, "").replace(ns2_cpu_block, "")
# R23 #114 corrects nanoseconds-to-ticks for >1GHz invariant RDTSC:
# the former Q0.64 coefficient could overflow. Reverse its two exact
# reviewed source changes after the existing N76 guest-rate reversal.
# Preserve the original generated TSC parity witness unchanged.
cpu_r23_constructor = (
    "    , ms_rdtsc_factor{invariant_ ? GetFixedPoint64Factor(MsRatio::den, rdtsc_frequency_) : 0}\n"
    "    , cntpct_rdtsc_factor{invariant_ ? GetFixedPoint64Factor(CNTFRQ, rdtsc_frequency_) : 0}")
cpu_r23_previous_constructor = (
    "    , ms_rdtsc_factor{invariant_ ? GetFixedPoint64Factor(MsRatio::den, rdtsc_frequency_) : 0}\n"
    "    , rdtsc_ns_factor{invariant_ ? GetFixedPoint64Factor(rdtsc_frequency_, NsRatio::den) : 1}\n"
    "    , cntpct_rdtsc_factor{invariant_ ? GetFixedPoint64Factor(CNTFRQ, rdtsc_frequency_) : 0}")
cpu_r23_new_ticks = """    if (!invariant) {
        return static_cast<u64>(ns.count());
    }
    // A nanosecond-to-RDTSC ratio greater than one does not fit in
    // 0.64 fixed-point: at 2/3/4 GHz the old factor wraps to zero.
    // The product fits in 128 bits for any signed nanosecond duration
    // and any measured 64-bit host frequency.
    if (ns.count() <= 0) {
        return 0;
    }
    const auto product = static_cast<unsigned __int128>(ns.count()) *
                         static_cast<unsigned __int128>(rdtsc_frequency);
    return static_cast<u64>(product / NsRatio::den);"""
cpu_r23_prior_ticks = (
    "    return invariant ? MultiplyHigh(ns.count(), rdtsc_ns_factor) : ns.count();")
assert cpu_active.count(cpu_r23_constructor) == 1
assert cpu_active.count(cpu_r23_new_ticks) == 1
assert "static_cast<unsigned __int128>(rdtsc_frequency)" in cpu_active
cpu_previous = cpu_active.replace(
    cpu_r23_constructor, cpu_r23_previous_constructor, 1).replace(
    cpu_r23_new_ticks, cpu_r23_prior_ticks, 1)
assert cpu_previous == cpu_expected, (
    "R23 nanosecond-to-RDTSC overflow fix changed unrelated TSC source")
print("ENCORE_R23_RDTSC_OVERFLOW_REVERSE_PASS", "u128=1", "legacy_Q064=restored_oracle")
assert c.count('list(APPEND common_sources "${EDEN_MAINTAINED_NATIVE_CPU_FEATURES}")') == 1
assert 'list(REMOVE_ITEM common_sources cpu_features.cpp)' in c
assert 'if(NOT EXISTS "${EDEN_MAINTAINED_NATIVE_CPU_FEATURES}")' in c
assert 'write_derived("${PORT_BUILD_DIR}/cpu_features.cpp"' not in c
assert 'file(READ "${PROJECT_SOURCE_DIR}/src/common/cpu_features.cpp" features_source)' not in c

# Native writable/cache/config roots and the legacy-compatibility folder.
# Header normalization is safe because the common target carries the same
# EDEN_PORT_DIR private include root used by the previous generated file.
paths_rel = "common/fs/path_util.cpp"
paths_pinned = (sources / "eden/src" / paths_rel).read_text()
paths_active = (active / "eden/src" / paths_rel).read_text()
paths_old = "#else\n        eden_path = GetCurrentDir() / PORTABLE_DIR;"
paths_new = """#elif defined(PS5_NATIVE)
        eden_path = Eden::UserDir();
        eden_path_cache = eden_path / CACHE_DIR;
        eden_path_config = eden_path / CONFIG_DIR;
#else
        eden_path = GetCurrentDir() / PORTABLE_DIR;"""
legacy_old = "#else\n        // In Ryujinx's infinite wisdom"
legacy_new = """#elif defined(PS5_NATIVE)
        GenerateLegacyPath(EmuPath::RyujinxDir, eden_path / RYUJINX_DIR);
#else
        // In Ryujinx's infinite wisdom"""
assert paths_pinned.count(paths_old) == paths_pinned.count(legacy_old) == 1
paths_expected = '#include "storage_paths.h"\n' + paths_pinned.replace(
    paths_old, paths_new).replace(legacy_old, legacy_new)
assert paths_active == paths_expected, "Native user/config path source differs from prior generator"
assert c.count('list(APPEND common_sources "${EDEN_MAINTAINED_NATIVE_PATHS}")') == 1
assert 'list(REMOVE_ITEM common_sources fs/path_util.cpp)' in c
assert 'if(NOT EXISTS "${EDEN_MAINTAINED_NATIVE_PATHS}")' in c
assert 'target_include_directories(common PRIVATE "${EDEN_PORT_DIR}")' in c
assert 'write_derived("${PORT_BUILD_DIR}/path_util.cpp"' not in c
assert 'file(READ "${PROJECT_SOURCE_DIR}/src/common/fs/path_util.cpp" paths_source)' not in c
print("VENDOR_MAINTAINED_NATIVE_TSC_PATH_PARITY_PASS: CPUID fallback, native roots, DEV build selection")

# Native getifaddrs interface provider: exactly three platform-branch
# substitutions used to be emitted as a generated CMake translation unit.
interfaces_rel = "core/internal_network/network_interface.cpp"
interfaces_pinned = (sources / "eden/src" / interfaces_rel).read_text()
interfaces_active = (active / "eden/src" / interfaces_rel).read_text()
interface_replacements = (
    ("defined(__linux__) || defined(__ANDROID__)",
     "defined(__linux__) || defined(__ANDROID__) || defined(__FreeBSD__)"),
    ("defined(__ANDROID__) || defined(__linux__)",
     "defined(__ANDROID__) || defined(__linux__) || defined(__FreeBSD__)"),
    ("#ifdef __ANDROID__", "#if defined(__ANDROID__) || defined(__FreeBSD__)"),
)
interface_expected = interfaces_pinned
for old_branch, native_branch in interface_replacements:
    assert interface_expected.count(old_branch) == 1, ("native interface branch changed", old_branch)
    interface_expected = interface_expected.replace(old_branch, native_branch)
assert interfaces_active == interface_expected, "Native network interfaces diverge from previous CMake source"
assert c.count('list(APPEND core_sources "${EDEN_MAINTAINED_NATIVE_NET_INTERFACES}")') == 1
assert 'list(REMOVE_ITEM core_sources internal_network/network_interface.cpp)' in c
assert 'if(NOT EXISTS "${EDEN_MAINTAINED_NATIVE_NET_INTERFACES}")' in c
assert 'write_derived("${PORT_BUILD_DIR}/network_interface.cpp"' not in c
assert 'file(READ "${PROJECT_SOURCE_DIR}/src/core/internal_network/network_interface.cpp" interfaces_source)' not in c
print("VENDOR_MAINTAINED_NATIVE_NET_INTERFACES_PARITY_PASS: getifaddrs branch, native-only selection")





# Firmware system root: preserved transformation and selected native C++.
native_fs_rel = "core/hle/service/filesystem/filesystem.cpp"
native_fs_pinned = (sources / "eden/src" / native_fs_rel).read_text()
native_fs_active = (active / "eden/src" / native_fs_rel).read_text()
native_fs_old = "nand_directory, std::move(load_directory), std::move(dump_directory));"
native_fs_new = ('nand_directory, std::move(load_directory), std::move(dump_directory), '
                 'vfs.OpenDirectory(Eden::AssetsPath("firmware"), FileSys::OpenMode::Read));')
assert native_fs_pinned.count(native_fs_old) == 1
# H01 adds one exact native-only FS registration rollback owner after the
# original audited firmware-root transformation. Reject ANY other source
# drift; never relax the historical native filesystem parity contract.
h01_fs_rollback = (
    "void FileSystemController::UnregisterProcessIfPresent(ProcessId process_id) {\n"
    "    // A KProcess may reject AFTER its ExeFS loader already registered a\n"
    "    // RomFS factory. Remove only that process's entry, never Reset() the\n"
    "    // filesystem controller (which would discard other live NS1/NS2 titles).\n"
    "    std::scoped_lock lk{registration_lock};\n"
    "    registrations.erase(process_id);\n"
    "}\n\n"
)
assert native_fs_active.count(h01_fs_rollback) == 1
# R23 #113 prevents an additional bundled program from erasing the
# current application's temporary saves. Reverse only its byte-exact
# conditional block, keeping both the old firmware-root generator witness
# and H01's per-process RomFS rollback intact.
r23_fs_temporary_guard = """    // Switch temporary save storage starts empty for an application, but
    // multiple bundled programs share the same storage lifetime. Preparing
    // it in every SaveDataFactory ctor deletes a sibling program's live data.
    // CreateFactories is initialized once for the application controller;
    // overwrite explicitly starts a new generation and resets bis_factory.
    if (bis_factory == nullptr) {
        const auto save_directory =
            vfs.OpenDirectory(Common::FS::GetEdenPathString(EdenPath::SaveDir), rw_mode);
        if (save_directory != nullptr) {
            save_directory->DeleteSubdirectoryRecursive("temp");
        }
    }

"""
assert native_fs_active.count(r23_fs_temporary_guard) == 1, (
    "R23 bundled-program temp-save guard moved")
import hashlib
native_fs_raw = native_fs_active.encode("utf-8")
assert hashlib.sha1(
    b"blob " + str(len(native_fs_raw)).encode() + bytes([0]) + native_fs_raw
).hexdigest() == "b0cb0c6a1b0ecf7dc8e82718e352f2f04c521b2b", (
    "Unreviewed native FS firmware/parent-program source drift")
native_fs_historical = native_fs_active.replace(h01_fs_rollback, "", 1).replace(
    r23_fs_temporary_guard, "", 1)
assert native_fs_historical == (
    '#include "assets_dir.h"\n'
    + native_fs_pinned.replace(native_fs_old, native_fs_new)
), "Native R23 FS source not reversible to firmware-root baseline"
print("ENCORE_R23_FS_TEMP_SAVE_ISOLATION_PASS", "application_owner=1", "H01_rollback=1")
h01_fs_header = (active / "eden/src/core/hle/service/filesystem/filesystem.h").read_text()
assert "void UnregisterProcessIfPresent(ProcessId process_id);" in h01_fs_header
assert c.count('list(REMOVE_ITEM core_sources hle/service/filesystem/filesystem.cpp)') == 1
assert c.count('list(APPEND core_sources "${EDEN_MAINTAINED_NATIVE_FILESYSTEM}")') == 1
assert 'if(NOT EXISTS "${EDEN_MAINTAINED_NATIVE_FILESYSTEM}")' in c
assert 'target_include_directories(core PRIVATE "${EDEN_PORT_DIR}")' in c
assert 'write_derived("${PORT_BUILD_DIR}/filesystem.cpp"' not in c
assert 'file(READ "${PROJECT_SOURCE_DIR}/src/core/hle/service/filesystem/filesystem.cpp" fs_service)' not in c
print("VENDOR_MAINTAINED_NATIVE_FILESYSTEM_PARITY_PASS: firmware and selection")

# Source parity for non-owning RomFS builder parents: the old CMake
# substitutions targeted TWO directory/file contexts and TWO assignments.
romfs_rel = "core/file_sys/fsmitm_romfsbuild.cpp"
romfs_pinned = (sources / "eden/src" / romfs_rel).read_text()
romfs_active = (active / "eden/src" / romfs_rel).read_text()
romfs_rewrites = (
    ("    std::shared_ptr<RomFSBuildDirectoryContext> parent;",
     "    RomFSBuildDirectoryContext* parent = nullptr;"),
    ("parent = std::move(parent_dir_ctx);", "parent = parent_dir_ctx.get();"),
)
for old,new in romfs_rewrites:
    assert romfs_pinned.count(old) == 2, ("pinned RomFS parent drift", old)
    romfs_pinned = romfs_pinned.replace(old,new)
# C01 replaces recursive shared_ptr destructor chains with bounded
# iterative link release. Keep the previous parent-pointer generator
# baseline, reversing exactly one reviewed destructor body and no more.
romfs_c01_destructor = """// Cut sibling/child shared-owner chains before vectors release the nodes.
// Parents are non-owning; every child remains owned by the builder vectors.
// Destruction is O(nodes) without recursive shared_ptr teardown stack growth.
RomFSBuildContext::~RomFSBuildContext() {
    for (auto& file : files) {
        file->sibling.reset();
    }
    for (auto& dir : directories) {
        dir->child.reset();
        dir->sibling.reset();
        dir->file.reset();
    }
}"""
assert romfs_active.count(romfs_c01_destructor) == 1, "C01 maintained RomFS teardown changed"
romfs_raw = romfs_active.encode("utf-8")
assert hashlib.sha1(
    b"blob " + str(len(romfs_raw)).encode() + bytes([0]) + romfs_raw
).hexdigest() == "1c592ef2a44052d7b0e31156bb23a62fec6f6d41", (
    "Unreviewed C01 full RomFS owner")
assert romfs_active.replace(
    romfs_c01_destructor, "RomFSBuildContext::~RomFSBuildContext() = default;", 1
) == romfs_pinned, "C01 RomFS source does not reconstruct the original parent ABI"
print("ENCORE_C01_ROMFS_ITERATIVE_DESTRUCTOR_PASS", "source_pin=1", "old_parent_abi=1")
assert c.count('list(REMOVE_ITEM core_sources file_sys/fsmitm_romfsbuild.cpp)') == 1
assert c.count('list(APPEND core_sources "${EDEN_MAINTAINED_ROMFS_BUILDER}")') == 1
assert 'if(NOT EXISTS "${EDEN_MAINTAINED_ROMFS_BUILDER}")' in c
assert 'write_derived("${PORT_BUILD_DIR}/fsmitm_romfsbuild.cpp"' not in c
assert 'file(READ "${PROJECT_SOURCE_DIR}/src/core/file_sys/fsmitm_romfsbuild.cpp"' not in c
print("VENDOR_MAINTAINED_ROMFS_BUILDER_PARITY_PASS: two non-owning links, two assignments")

# Native BISFactory is a coordinated header/source pair: constructors and
# firmware root, plus the lookup-only mod directory behavior, match the
# former configure-time substitutions byte-for-byte.
bis_header_pinned = (sources / "eden/src/core/file_sys/bis_factory.h").read_text()
bis_header_maintained = (active / "eden/include/core/file_sys/bis_factory.h").read_text()
bis_header_old = "VirtualDir dump_root);"
bis_header_new = "VirtualDir dump_root, VirtualDir firmware_root = {});"
assert bis_header_pinned.count(bis_header_old) == 1
assert bis_header_maintained == bis_header_pinned.replace(bis_header_old,bis_header_new)
bis_cpp_pinned = (sources / "eden/src/core/file_sys/bis_factory.cpp").read_text()
bis_cpp_maintained = (active / "eden/src/core/file_sys/bis_factory.cpp").read_text()
bis_rewrites = (
    ("VirtualDir dump_root_)", "VirtualDir dump_root_, VirtualDir firmware_root)"),
    ('GetOrCreateDirectoryRelative(nand_root, "/system/Contents/registered")',
     'firmware_root ? std::move(firmware_root) : GetOrCreateDirectoryRelative(nand_root, "/system/Contents/registered")'),
    ('    return GetOrCreateDirectoryRelative(load_root, fmt::format("/{:016X}", title_id));\n'
     '}\n\nVirtualDir BISFactory::GetModificationDumpRoot',
     '    const auto wanted = fmt::format("{:016X}", title_id);\n'
     '    if (load_root != nullptr)\n'
     '        for (const auto& folder : load_root->GetSubdirectories())\n'
     '            if (Common::ToUpper(folder->GetName()) == wanted) return folder;\n'
     '    return nullptr;\n'
     '}\n\nVirtualDir BISFactory::GetModificationDumpRoot'),
)
for old,new in bis_rewrites:
    assert bis_cpp_pinned.count(old) == 1, ("pinned BISFactory contract drift",old)
    bis_cpp_pinned = bis_cpp_pinned.replace(old,new)
assert bis_cpp_maintained == '#include "common/string_util.h"\n' + bis_cpp_pinned
assert c.count('list(REMOVE_ITEM core_sources file_sys/bis_factory.cpp)') == 1
assert c.count('list(APPEND core_sources "${EDEN_MAINTAINED_BIS_SOURCE}")') == 1
assert 'target_include_directories(core BEFORE PUBLIC "${EDEN_MAINTAINED_BIS_INCLUDE_ROOT}")' in c
assert 'file(REMOVE "${PORT_BUILD_DIR}/include/core/file_sys/bis_factory.h")' in c
assert 'write_derived("${PORT_BUILD_DIR}/bis_factory.cpp"' not in c
assert 'write_derived("${PORT_BUILD_DIR}/include/core/file_sys/bis_factory.h"' not in c
assert 'file(READ "${PROJECT_SOURCE_DIR}/src/core/file_sys/bis_factory.cpp"' not in c
assert 'file(READ "${PROJECT_SOURCE_DIR}/src/core/file_sys/bis_factory.h"' not in c
print("VENDOR_MAINTAINED_BIS_PAIR_PARITY_PASS: API, firmware root, mods and native selection")

# Renderer factory parity: Vulkan keeps the untouched source while the
# OpenGL-only native profile selects the tracked two-removal variant.
pinned_factory = (sources / "eden/src/video_core/video_core.cpp").read_text()
maintained_gl_factory = (active / "eden/src/video_core/video_core_opengl.cpp").read_text()
gl_removals = (
    '#include "video_core/renderer_vulkan/renderer_vulkan.h"',
    '    case Settings::RendererBackend::Vulkan:\n'
    '        return std::make_unique<Vulkan::RendererVulkan>(emu_window, device_memory, gpu, std::move(context));\n',
)
for removed in gl_removals:
    assert pinned_factory.count(removed) == 1, ("pinned factory drift",removed)
    pinned_factory = pinned_factory.replace(removed, "")
assert maintained_gl_factory == pinned_factory
factory_select = ('list(REMOVE_ITEM video_sources video_core.cpp gpu.cpp)\n'
                  'if(EDEN_PS5_VULKAN)\n'
                  '    list(APPEND video_sources video_core.cpp)\n'
                  'else()\n'
                  '    list(APPEND video_sources "${EDEN_MAINTAINED_GL_VIDEO_FACTORY}")\n'
                  'endif()')
assert factory_select in c
assert 'if(NOT EXISTS "${EDEN_MAINTAINED_GL_VIDEO_FACTORY}")' in c
assert 'write_derived("${PORT_BUILD_DIR}/video_core.cpp"' not in c
assert 'file(READ "${PROJECT_SOURCE_DIR}/src/video_core/video_core.cpp" video_factory)' not in c
print("VENDOR_VIDEO_FACTORY_SELECTION_PASS: pinned Vulkan and maintained OpenGL")

# RendererOpenGL previously passed through an identity CMake file copy.
# The pinned source already belongs to video_core; do not duplicate objects.
assert 'file(READ "${PROJECT_SOURCE_DIR}/src/video_core/renderer_opengl/renderer_opengl.cpp" renderer_source)' not in c
assert 'write_derived("${PORT_BUILD_DIR}/renderer_opengl.cpp"' not in c
assert 'list(REMOVE_ITEM video_sources renderer_opengl/renderer_opengl.cpp)' not in c
assert 'list(APPEND video_sources "${PORT_BUILD_DIR}/renderer_opengl.cpp")' not in c
assert 'renderer_opengl/renderer_opengl.cpp' in (sources / "eden/src/video_core/CMakeLists.txt").read_text()
# Stale generated renderer must not remain an explicit Vulkan rebuild dependency.
assert '${PORT_BUILD_DIR}/renderer_opengl.cpp' not in vulkan
assert '${PROJECT_SOURCE_DIR}/src/video_core/renderer_opengl/renderer_opengl.cpp' in vulkan
print("VENDOR_OPENGL_RENDERER_IDENTITY_COPY_REMOVED: pinned source selected")

# GL source parity and conditional selection: exact old CMake substitutions.
native_gl_buffer = "video_core/renderer_opengl/gl_buffer_cache.cpp"
native_gl_query = "video_core/renderer_opengl/gl_query_cache.cpp"
pinned_gl_buffer = (sources/"eden/src"/native_gl_buffer).read_text()
pinned_gl_query = (sources/"eden/src"/native_gl_query).read_text()
old_buf = "static_cast<GLsizeiptr>(size), GL_RED, GL_UNSIGNED_INT, &value);"
new_buf = "static_cast<GLsizeiptr>(size), GL_RED_INTEGER, GL_UNSIGNED_INT, &value);"
old_qry = "const bool slice_counter = WaitPending() && stream.IsEnabled();"
new_qry = "const bool slice_counter = false; // PS5: do not split cached query reads."
assert pinned_gl_buffer.count(old_buf) == 1
assert pinned_gl_query.count(old_qry) == 1
assert (active/"eden/src"/native_gl_buffer).read_text() == pinned_gl_buffer.replace(old_buf,new_buf)
assert (active/"eden/src"/native_gl_query).read_text() == pinned_gl_query.replace(old_qry,new_qry)
assert c.count('list(APPEND video_sources "${EDEN_MAINTAINED_GL_BUFFER_CACHE}")') == 1
assert c.count('list(APPEND video_sources "${EDEN_MAINTAINED_GL_QUERY_CACHE}")') == 1
assert 'if(NOT EXISTS "${EDEN_MAINTAINED_GL_BUFFER_CACHE}")' in c
assert 'if(NOT EXISTS "${EDEN_MAINTAINED_GL_QUERY_CACHE}")' in c
assert 'write_derived("${PORT_BUILD_DIR}/gl_buffer_cache.cpp"' not in c
assert 'write_derived("${PORT_BUILD_DIR}/gl_query_cache.cpp"' not in c
assert 'file(READ "${PROJECT_SOURCE_DIR}/src/video_core/renderer_opengl/gl_buffer_cache.cpp" buffer_source)' not in c
assert 'file(READ "${PROJECT_SOURCE_DIR}/src/video_core/renderer_opengl/gl_query_cache.cpp" query_source)' not in c
print("VENDOR_MAINTAINED_GL_CACHE_PARITY_PASS buffer=1 native_query=1")

# The native compiler-rt TLS unit is maintained, not rewritten by CMake.
emutls_upstream = (sources/"compiler-rt/emutls.c").read_text()
emutls_original = "#define EMUTLS_SKIP_DESTRUCTOR_ROUNDS 0"
emutls_updated = "#define EMUTLS_SKIP_DESTRUCTOR_ROUNDS 1"
assert emutls_upstream.count(emutls_original) == 1
assert (active/"compiler-rt/emutls.c").read_text() == emutls_upstream.replace(emutls_original,emutls_updated)
assert c.count('target_sources(common PRIVATE "${EDEN_MAINTAINED_EMUTLS}" "${COMPILER_RT}/cpu_model_x86.c")') == 1
assert 'if(NOT EXISTS "${EDEN_MAINTAINED_EMUTLS}")' in c
assert 'target_include_directories(common PRIVATE "${COMPILER_RT}")' in c
assert 'write_derived("${PORT_BUILD_DIR}/emutls.c"' not in c
assert 'file(READ "${COMPILER_RT}/emutls.c" emutls)' not in c
print("VENDOR_COMPILER_RT_EMUTLS_PARITY_PASS native_rounds=1")

# Native development GL texture diagnostics: preserve old CMake output.
gl_src = (sources / "eden/src/video_core/renderer_opengl/gl_texture_cache.cpp").read_text()
gl_anchor = "dst_origin.y, dst_origin.z, region.width, region.height, region.depth);"
gl_trace = "        static unsigned copy_errors = 0;\n        const GLenum copy_error = copy_errors < 8 ? glGetError() : GL_NO_ERROR;\n        if (copy_error && copy_errors++ < 8) {\n            GLint sw = 0, dw = 0;\n            glGetTextureLevelParameteriv(src_name, src_origin.level, GL_TEXTURE_WIDTH, &sw);\n            glGetTextureLevelParameteriv(dst_name, dst_origin.level, GL_TEXTURE_WIDTH, &dw);\n            std::printf(\"EDEN_DEV_COPY error=%x src=%u target=%x level=%d x=%d width=%d dst=%u target=%x level=%d x=%d width=%d extent=%dx%dx%d\\n\", copy_error, src_name, src_target, src_origin.level, src_origin.x, sw, dst_name, dst_target, dst_origin.level, dst_origin.x, dw, region.width, region.height, region.depth);\n        }"
assert gl_src.count(gl_anchor) == 1, "Pinned development GL copy site drift"
gl_old_generated = "#include <cstdio>\n" + gl_src.replace(gl_anchor, gl_anchor + "\n" + gl_trace)
assert (active / "eden/src/video_core/renderer_opengl/gl_texture_cache.cpp").read_text() == gl_old_generated
assert c.count('list(APPEND video_sources "${EDEN_MAINTAINED_DEV_GL_TEXTURE}")') == 0
assert 'if(NOT EXISTS "${EDEN_MAINTAINED_DEV_GL_TEXTURE}")' not in c
assert 'write_derived("${PORT_BUILD_DIR}/gl_texture_cache.cpp"' not in c
assert 'file(READ "${PROJECT_SOURCE_DIR}/src/video_core/renderer_opengl/gl_texture_cache.cpp" texture_source)' not in c
assert 'renderer_opengl/gl_texture_cache.cpp' in (sources / "eden/src/video_core/CMakeLists.txt").read_text()
print("MAINTAINED_GL_TEXTURE_DEV_PARITY_PASS: bounded copy instrumentation")

# A32 fastmem must derive from the *installed shipping backport*, not from
# the original pinned Eden file that is overwritten before CMake configure.
shipping_memory = (active / "eden/src/core/memory.cpp").read_text()
a32_memory = (active / "eden/src/core/memory.cpp").read_text()
old_fastmem_guard = "        if (process.IsApplication() && Settings::IsFastmemEnabled()) {"
new_fastmem_guard = "        if (process.IsApplication() && !process.Is64Bit() && Settings::IsFastmemEnabled()) {"
assert shipping_memory.count(old_fastmem_guard) == 1, "shipping memory ABI/input changed"
assert a32_memory == shipping_memory.replace(old_fastmem_guard, new_fastmem_guard)
assert c.count('list(APPEND core_sources "${EDEN_MAINTAINED_A32_MEMORY}")') == 1
assert 'if(NOT EXISTS "${EDEN_MAINTAINED_A32_MEMORY}")' in c
assert 'if(EDEN_A32_FASTMEM)' in c
# G13/X05 no longer derives source in CMake: one selected full native TU.
for label in ("a32","standard"):
    chosen = 'memory_native_'+label+'.cpp'
    assert 'set(EDEN_NATIVE_GUEST_SOURCE "${EDEN_NATIVE_MEMORY_ROOT}/'+chosen+'")' in c
    unit = (active/"eden/src/core"/chosen).read_text()
    assert unit.count("ShouldLogUnmappedAccess()") == 11
    assert "std::numeric_limits<u64>::max() - GetInteger(base)" in unit
assert 'file(READ "${eden_cpu_memory_tu}" eden_cpu_memory)' not in c
assert 'include("${EDEN_PORT_DIR}/native_guest_range_overflow.cmake")' not in c
assert 'set_property(SOURCE "${EDEN_NATIVE_GUEST_SOURCE}" TARGET_DIRECTORY core' in c
assert not (root/"headless/native_guest_range_overflow.cmake").exists()
print("MAINTAINED_NATIVE_MEMORY_SOURCE_OWNER_PASS profiles=2")

# Maintained nvdrv session ownership must match the exact pinned generator.
nvdrv_rel = "core/hle/service/nvdrv/core/container.cpp"
nvdrv_pinned = (sources / "eden/src" / nvdrv_rel).read_text()
nvdrv_expected = "#include \"core/core.h\"\n#include <utility>\n" + nvdrv_pinned
for before, after in (
    ("    session.is_active = true;",
     "    process->Open(impl->host1x.System().Kernel()); // Paired with the final CloseSession after SMMU unregistration.\n    session.is_active = true;"),
    ("void Container::CloseSession(SessionId session_id) {\n    std::scoped_lock lk(impl->session_guard);",
     "void Container::CloseSession(SessionId session_id) {\n    std::unique_lock lk(impl->session_guard);"),
    ("    impl->id_pool.emplace_front(session_id.id);",
     "    impl->id_pool.emplace_front(session_id.id);\n    auto* process = std::exchange(session.process, nullptr);\n    lk.unlock(); // Process finalization may close other services.\n    process->Close(impl->host1x.System().Kernel());"),
):
    assert nvdrv_expected.count(before) == 1, ("nvdrv source anchor drift", before)
    nvdrv_expected = nvdrv_expected.replace(before, after)
# P1.3: the production-owner CloseSession now refuses out-of-range IDs,
# duplicate final closes, inactive sessions, and null process owners BEFORE
# decrementing or unmapping. Reconstruct the exact ten-line addition from
# the pinned historical unit; all earlier edits retain strict byte parity.
original_close = (
    "    std::unique_lock lk(impl->session_guard);\n"
    "    auto& session = impl->sessions[session_id.id];\n"
    "    if (--session.ref_count > 0) {\n"
)
checked_close = (
    "    std::unique_lock lk(impl->session_guard);\n"
    "    // SessionId originates in the NVDRV FD table; stale and malformed FDs\n"
    "    // must not index outside the stable deque or close a reused ASID twice.\n"
    "    // Keep the existing lock through NvMap cleanup: the cleanup may call\n"
    "    // GetSession recursively and already depends on that ordering.\n"
    "    if (session_id.id >= impl->sessions.size()) {\n"
    "        return;\n"
    "    }\n"
    "    auto& session = impl->sessions[session_id.id];\n"
    "    if (!session.is_active || session.ref_count <= 0 || !session.process) {\n"
    "        return;\n"
    "    }\n"
    "    if (--session.ref_count > 0) {\n"
)
assert nvdrv_expected.count(original_close) == 1, "N07 pinned session close changed"
nvdrv_expected = nvdrv_expected.replace(original_close, checked_close)
# P1.3: GetSession guards malformed and closed guest FDs before returning a
# borrowed process/session. Preserve byte-for-byte parity with the complete
# maintained vendor owner instead of relaxing the frozen source comparison.
original_get = (
    "Session* Container::GetSession(SessionId session_id) {\n"
    "    std::atomic_thread_fence(std::memory_order_acquire);\n"
    "    return &impl->sessions[session_id.id];\n"
    "}"
)
guarded_get = (
    "Session* Container::GetSession(SessionId session_id) {\n"
    "    // FD-derived IDs must not index past the deque or borrow closed sessions.\n"
    "    // This is a lookup guard, not a lifetime lease across concurrent Close.\n"
    "    std::atomic_thread_fence(std::memory_order_acquire);\n"
    "    if (session_id.id >= impl->sessions.size()) {\n"
    "        return nullptr;\n"
    "    }\n"
    "    auto& session = impl->sessions[session_id.id];\n"
    "    return session.is_active && session.process ? &session : nullptr;\n"
    "}"
)
assert nvdrv_expected.count(original_get) == 1, "N07 pinned session lookup changed"
nvdrv_expected = nvdrv_expected.replace(original_get, guarded_get)
# The retained NS2 GPU NVDRV owner adds a process-authenticated session lease
# for native child handles. The historical source receipt predates this
# shipping owner. Reverse exactly the reviewed addition on an audit copy,
# never strip arbitrary changes or modify the production C++ source.
nvdrv_maintained = (active / "eden/src" / nvdrv_rel).read_text()
_nvdrv_bytes = nvdrv_maintained.encode("utf-8")
_nvdrv_blob = hashlib.sha1(
    b"blob " + str(len(_nvdrv_bytes)).encode() + b"\0" + _nvdrv_bytes
).hexdigest()
if _nvdrv_blob == "eec4677538f53cd709f8f6bee9975f3cba0426a0":
    _limits = "#include <limits>\n"
    _retain = """bool Container::RetainSession(SessionId id, const Kernel::KProcess* process) {
    if (!process) return false;
    const std::scoped_lock lock{impl->session_guard};
    if (id.id >= impl->sessions.size()) return false;
    auto& session = impl->sessions[id.id];
    if (!session.is_active || session.process != process || session.ref_count <= 0 ||
        session.ref_count == std::numeric_limits<s32>::max())
        return false;
    ++session.ref_count;
    return true;
}

"""
    assert nvdrv_maintained.count(_limits) == 1
    assert nvdrv_maintained.count(_retain) == 1
    nvdrv_maintained = nvdrv_maintained.replace(_limits, "", 1).replace(_retain, "", 1)
assert nvdrv_maintained == nvdrv_expected
assert c.count('list(APPEND core_sources "${EDEN_MAINTAINED_NVDRV_CONTAINER}")') == 1
assert 'if(NOT EXISTS "${EDEN_MAINTAINED_NVDRV_CONTAINER}")' in c
assert 'write_derived("${PORT_BUILD_DIR}/nvdrv_container.cpp"' not in c
assert 'file(READ "${PROJECT_SOURCE_DIR}/src/core/hle/service/nvdrv/core/container.cpp" nvcontainer)' not in c
print("VENDOR_MAINTAINED_NVDRV_SESSION_PARITY_PASS source=1 selections=1 invalid_close=refused")

# The direct controller TU must reproduce the previous CMake-generated TU.
rumble_original = (sources / "eden/src/hid_core/frontend/emulated_controller.cpp").read_text()
rumble_site = "    output_params[LeftIndex] = left_joycon;\n    output_params[RightIndex] = right_joycon;\n"
rumble_insert = "    if (output_params[LeftIndex].Get(\"engine\", \"\").empty()) {\n        const auto rumble_port = std::to_string(Service::HID::NpadIdTypeToIndex(npad_id_type));\n        output_params[LeftIndex] = Common::ParamPackage{\"engine:virtual_gamepad,port:\" + rumble_port + \",pad:1\"};\n        output_params[RightIndex] = Common::ParamPackage{\"engine:virtual_gamepad,port:\" + rumble_port + \",pad:2\"};\n    }\n"
assert rumble_original.count(rumble_site) == 1, "pinned rumble source site changed"
rumble_generated = "#include <string>\n" + rumble_original.replace(rumble_site, rumble_site + rumble_insert)
# NS1 R23 #95 removes the obsolete 48-state controller_connected matrix
# and reconnects from the live selected player's state. Reconstruct exactly
# the reviewed maintained source from the old injected rumble source.
legacy_button_entry = """void EmulatedController::SetButton(const Common::Input::CallbackStatus& callback, std::size_t index, Common::UUID uuid) {
    const auto player_index = Service::HID::NpadIdTypeToIndex(npad_id_type);
    const auto& player = Settings::values.players.GetValue()[player_index];

    if (index >= controller.button_values.size()) {"""
revised_button_entry = """void EmulatedController::SetButton(const Common::Input::CallbackStatus& callback, std::size_t index, Common::UUID uuid) {
    if (index >= controller.button_values.size()) {"""
legacy_reconnect = """    if (!is_connected) {
        if (npad_type == NpadStyleIndex::Handheld) {
            if (npad_id_type == NpadIdType::Handheld) {
                Connect();
                controller_connected[player_index] = true;
            }
        } else if (npad_type != NpadStyleIndex::Handheld) {
            if (npad_id_type == NpadIdType::Player1) {
                Connect();
                controller_connected[player_index] = true;
            } else if (player.connected && !controller_connected[player_index]) {
                Connect();
                controller_connected[player_index] = true;
            }
        }"""
revised_reconnect = """    const auto player_index = Service::HID::NpadIdTypeToIndex(npad_id_type);
    const auto& player = Settings::values.players.GetValue()[player_index];
    if (player.connected) {
        Connect();"""
assert rumble_generated.count(legacy_button_entry) == 1
assert rumble_generated.count(legacy_reconnect) == 1
rumble_r23 = rumble_generated.replace(legacy_button_entry, revised_button_entry, 1)
rumble_r23 = rumble_r23.replace(legacy_reconnect, revised_reconnect, 1)
rumble_maintained = (active / "eden/src/hid_core/frontend/emulated_controller.cpp").read_text()
import hashlib
def r23_blob_sha(text):
    raw = text.encode("utf-8")
    return hashlib.sha1(b"blob " + str(len(raw)).encode() + bytes([0]) + raw).hexdigest()
assert r23_blob_sha(rumble_maintained) == "9ce2506de27fceb18567ad9be12e8da4430fe140"
assert rumble_maintained == rumble_r23, (
    "R23 live-player reconnect or rumble input changed beyond two reviewed edits")
assert "controller_connected[player_index]" not in rumble_maintained
print("ENCORE_R23_HID_CONTROLLER_RECONNECT_PARITY_PASS", "legacy_matrix=0", "rumble=1")
assert 'list(APPEND controller_sources "${EDEN_MAINTAINED_RUMBLE_CONTROLLER}")' in c
assert 'if(NOT EXISTS "${EDEN_MAINTAINED_RUMBLE_CONTROLLER}")' in c
assert 'write_derived("${PORT_BUILD_DIR}/emulated_controller.cpp"' not in c
print("MAINTAINED_RUMBLE_UNIT_PARITY_PASS selection=hid_core")


# Exact old-source parity for NPad: this must reproduce the former build
# generator applied to the immutable shipping-backport snapshot, not an
# independently rewritten input implementation.
npad_shipping = (active / "eden/src/hid_core/resources/npad/npad.cpp").read_text()
npad_old_pair = "        auto& controller = controller_data[aruid_index][controller_idx];\n        const auto is_connected = controller.device->IsConnected();"
npad_new_pair = "        auto& controller = controller_data[aruid_index][controller_idx];\n        if (controller.device == nullptr) {\n            continue;  // ProsperoEden: this applet resource is not activated yet\n        }\n        const auto is_connected = controller.device->IsConnected();"
npad_old_entry = "void NPad::ControllerUpdate(Kernel::KernelCore& kernel, Core::HID::ControllerTriggerType type, std::size_t controller_idx) {\n"
npad_new_entry = "void NPad::ControllerUpdate(Kernel::KernelCore& kernel, Core::HID::ControllerTriggerType type, std::size_t controller_idx) {\n    if (applet_resource_holder.applet_resource == nullptr) {\n        return;\n    }\n"
assert npad_shipping.count(npad_old_pair) == npad_shipping.count(npad_old_entry) == 1
npad_expected = npad_shipping.replace(npad_old_pair, npad_new_pair).replace(
    npad_old_entry, npad_new_entry)
# R23 #19 adds precisely one constructor reset and one successful
# JoyHold-type orientation update after the previously proven NPad guards.
npad_r23_constructor = """{
    for (std::size_t i = 0; i < abstracted_pads.size(); ++i) {
        abstracted_pads[i].SetNpadId(IndexToNpadIdType(i));"""
npad_r23_initialized = """{
    // A newly initialized game begins with upright single Joy-Cons.
    hid_core.SetJoyHoldHorizontal(false);
    for (std::size_t i = 0; i < abstracted_pads.size(); ++i) {
        abstracted_pads[i].SetNpadId(IndexToNpadIdType(i));"""
npad_r23_prior_hold = "    return npad_resource.SetNpadJoyHoldType(aruid, hold_type);"
npad_r23_checked_hold = """    const Result result = npad_resource.SetNpadJoyHoldType(aruid, hold_type);
    if (result.IsSuccess()) {
        hid_core.SetJoyHoldHorizontal(hold_type == NpadJoyHoldType::Horizontal);
    }
    return result;"""
assert npad_expected.count(npad_r23_constructor) == 1
assert npad_expected.count(npad_r23_prior_hold) == 1
npad_r23 = npad_expected.replace(npad_r23_constructor, npad_r23_initialized, 1)
npad_r23 = npad_r23.replace(npad_r23_prior_hold, npad_r23_checked_hold, 1)
npad_maintained = (active / "eden/src/hid_core/resources/npad/npad.cpp").read_text()
assert r23_blob_sha(npad_maintained) == "001df5c99e36d176f6db72d0c7c542737e897dc9"
npad_release_diag = npad_maintained
release_includes = "#include <atomic>\\n#include <chrono>\\n#include <cstdio>\\n".replace("\\n", "\n")
assert npad_release_diag.count(release_includes) == 1
npad_release_diag = npad_release_diag.replace(release_includes, "", 1)
release_helper = """#ifdef PS5_NATIVE
extern "C" bool eden_native_detailed_logging() noexcept __attribute__((weak));
#endif

namespace Service::HID {
namespace {
[[nodiscard]] bool EdenDetailedNpadLogging() noexcept {
#ifdef PS5_NATIVE
    return eden_native_detailed_logging && eden_native_detailed_logging();
#else
    return false;
#endif
}
} // namespace
"""
assert npad_release_diag.count(release_helper) == 1
npad_release_diag = npad_release_diag.replace(release_helper, "namespace Service::HID {\n", 1)
release_start = "                if (EdenDetailedNpadLogging()) {\n"
release_end = "                break;\n            case Core::HID::NpadStyleIndex::Handheld:"
release_loc = npad_release_diag.index(release_start)
release_tail = npad_release_diag.index(release_end, release_loc)
release_body = npad_release_diag[release_loc:release_tail]
for marker in ("EDEN_NPAD_PLUS_LIFO edges=%llu", "EDEN_NPAD_PROGRESS fullkey_writes=%llu",
               "eden_edges <= 64", "std::chrono::steady_clock::now()", "sample=%llu",
               "mono_ns=%lld"):
    assert marker in release_body, ("release NPad diagnostic drift", marker)
assert "WriteNextEntry" not in release_body
npad_release_diag = npad_release_diag[:release_loc] + npad_release_diag[release_tail:]
assert r23_blob_sha(npad_release_diag) == "454138c445bc140568068737646349cac98a686d"
assert npad_release_diag == npad_r23, (
    "Shipping NPad changed beyond R23 edits plus bounded Detailed diagnostic")
print("ENCORE_R23_NPAD_ORIENTATION_SOURCE_PASS", "reset=1", "successful_hold_update=1",
      "release_detailed_plus=1")
assert c.count('list(APPEND npad_sources "${EDEN_NPAD_SELECTED}")') == 1
assert c.count('list(FILTER npad_sources EXCLUDE REGEX "(^|/)npad\\\\.cpp$")') == 1
assert 'write_derived("${PORT_BUILD_DIR}/npad.cpp"' not in c
assert 'file(READ "${PROJECT_SOURCE_DIR}/src/hid_core/resources/npad/npad.cpp" npad_source)' not in c
print("MAINTAINED_NPAD_SOURCE_PARITY_PASS guards=2 selection=hid_core")

# Dev NPad is not another instrumented CMake-generated translation unit.
# It is the guarded normal source with one scoped Fullkey event witness.
npad_dev = (active / "eden/src/hid_core/resources/npad/npad_pause_diag.cpp").read_text()
npad_prefix = "#include <atomic>\\n#include <cstdio>\\n".replace("\\n", "\n")
assert npad_dev.startswith(npad_prefix)
npad_dev_body = npad_dev[len(npad_prefix):]
fullkey_start = "                npad->fullkey_lifo.WriteNextEntry(pad_state);\n"
fullkey_end = "                break;\n            case Core::HID::NpadStyleIndex::Handheld:"
assert npad_expected.count(fullkey_start + fullkey_end) == 1
assert npad_dev_body.count(fullkey_end) == 1
loc = npad_dev_body.index(fullkey_start + "                {")
tail = npad_dev_body.index(fullkey_end, loc)
instrumentation = npad_dev_body[loc+len(fullkey_start):tail]
for essential in (
    "eden_fullkey_writes.fetch_add(", "eden_fullkey_plus_edges.fetch_add(",
    "eden_fullkey_last_plus.exchange(", "EDEN_NPAD_PLUS_LIFO edges=%llu",
    "EDEN_NPAD_PROGRESS fullkey_writes=%llu", "std::memory_order_relaxed",
):
    assert essential in instrumentation, ("diagnostic NPad witness missing", essential)
assert instrumentation.startswith("                {\n") and instrumentation.endswith("                }\n")
assert npad_dev_body[:loc+len(fullkey_start)] + npad_dev_body[tail:] == npad_expected, (
    "DEV NPad diverges outside the Fullkey diagnostic witness")
assert npad_dev_body.count(npad_new_pair) == 1 and npad_dev_body.count(npad_new_entry) == 1
assert 'set(EDEN_NPAD_SELECTED "${EDEN_MAINTAINED_NPAD_DEV}")' not in c
assert 'set(EDEN_NPAD_SELECTED "${EDEN_MAINTAINED_NPAD}")' in c
assert c.count('list(APPEND npad_sources "${EDEN_NPAD_SELECTED}")') == 1
assert 'write_derived("${PORT_BUILD_DIR}/npad_pause_diag.cpp"' not in c
assert 'list(APPEND eden_npad_sources "${PORT_BUILD_DIR}/npad_pause_diag.cpp")' not in c
print("MAINTAINED_NPAD_DEV_PARITY_PASS guards=2 scoped_fullkey_witness=1 selection=exclusive")




# Exact parity with the four former pinned CMake patch-manager replacements.
pm_base = (root / "vendor/sources/eden/src/core/file_sys/patch_manager.cpp").read_text()
pm_pairs = [["std::vector<VirtualDir> patch_dirs = {sdmc_load_dir};","std::vector<VirtualDir> patch_dirs;\n    if (sdmc_load_dir) patch_dirs.push_back(sdmc_load_dir);"],["    std::vector<VirtualDir> patch_dirs = load_dir->GetSubdirectories();\n    if (std::find(disabled.cbegin(), disabled.cend(), \"SDMC\") == disabled.cend()) {","    std::vector<VirtualDir> patch_dirs;\n    if (load_dir != nullptr) patch_dirs = load_dir->GetSubdirectories();\n    if (sdmc_load_dir != nullptr && std::find(disabled.cbegin(), disabled.cend(), \"SDMC\") == disabled.cend()) {"],["const auto this_build_id = fmt::format(\"{:0<64}\", name.substr(0, name.find('.')));","const auto this_build_id = fmt::format(\"{:0<64}\", Common::ToUpper(name.substr(0, name.find('.'))));"],["        LOG_ERROR(Loader, \"Cannot load mods for invalid title_id={:016X}\", title_id);\n",""]]
pm_expected = pm_base
for pos, (old, new) in enumerate(pm_pairs):
    assert pm_expected.count(old) == (1, 1, 1, 3)[pos], ("pinned patch manager drift", pos)
    pm_expected = pm_expected.replace(old, new)
# R23 #113 parent-program sharing adds 20 reviewed source-delta regions
# on top of the previous four-modification PatchManager generator.
# Reverse exactly to the frozen baseline before checking old parity.
pm_current = (active / "eden/src/core/file_sys/patch_manager.cpp").read_text()
pm_receipt = json.loads(
    (root / "tools/fixtures/r23-parent-patch-manager-reverse.json").read_text())
assert pm_receipt["schema_version"] == 1 and len(pm_receipt["hunks"]) == 20
pm_pre_effective_exefs = pm_current
for previous, current in (
        ("    if (Settings::values.dump_exefs) {", "    if (dump_requested && Settings::values.dump_exefs) {"),
        ("VirtualDir PatchManager::PatchExeFS(VirtualDir exefs) const {", "VirtualDir PatchManager::PatchExeFS(VirtualDir exefs, bool dump_requested) const {"),
):
    assert pm_pre_effective_exefs.count(current) == 1, "PatchManager probe delta drift"
    pm_pre_effective_exefs = pm_pre_effective_exefs.replace(current, previous, 1)
assert r23_blob_sha(pm_pre_effective_exefs) == pm_receipt["post_r23_blob"], (
    "Unreviewed PatchManager parent-program source", r23_blob_sha(pm_current))
pm_recovered = pm_pre_effective_exefs
for pm_hunk in reversed(pm_receipt["hunks"]):
    assert pm_recovered.count(pm_hunk["after"]) == 1, (
        "PatchManager R23 source edit context drift")
    pm_recovered = pm_recovered.replace(pm_hunk["after"], pm_hunk["before"], 1)
assert r23_blob_sha(pm_recovered) == pm_receipt["pre_r23_generated_blob"]
assert pm_recovered == pm_expected, (
    "Parent-program PatchManager differs beyond source-exact reviewed R23 delta")
for semantic in ("GetParentApplicationId", "GetDisabledAddons",
                 "GetModificationLoadRoot", "parent_title_id", "GetControlMetadata"):
    assert semantic in pm_current, ("Parent-program lookup disappeared", semantic)
print("ENCORE_R23_PARENT_PROGRAM_PATCH_MANAGER_PASS",
      "hunks=20", "historical_four_patches=preserved")
assert 'list(APPEND core_sources "${EDEN_MAINTAINED_IPS_LAYER}" "${EDEN_MAINTAINED_PATCH_MANAGER}")' in c
assert 'write_derived("${PORT_BUILD_DIR}/patch_manager.cpp"' not in c
assert 'file(READ "${PROJECT_SOURCE_DIR}/src/core/file_sys/patch_manager.cpp" patch_source)' not in c
print("MAINTAINED_PATCH_MANAGER_PARITY_PASS four substitutions three logs")


# Former X02 slot-vector source generation: exact pinned input replacement.
slot_base = (root / "vendor/sources/eden/src/common/slot_vector.h").read_text()
slot_old = "[[nodiscard]] SlotId insert(Args&&... args) noexcept {\n        const u32 index = FreeValueIndex();\n        new (&values[index].object) T(std::forward<Args>(args)...);"
slot_new = "[[nodiscard]] SlotId insert(Args&&... args) {\n        const u32 index = FreeValueIndex();\n        try {\n            new (&values[index].object) T(std::forward<Args>(args)...);\n        } catch (...) {\n            free_list.push_back(index); // Restores the popped slot without allocating.\n            throw;\n        }"
assert slot_base.count(slot_old) == 1, "Pinned SlotVector constructor changed"
slot_expected = slot_base.replace(slot_old, slot_new)
slot_maintained = active / "eden/src/common/slot_vector.h"
import runpy
slot_receipt = runpy.run_path(str(root / "vendor/tests/native_msaa_handle_receipt.py"))
assert slot_receipt["restore_native_qmd_image_write"]("slot_vector.h", slot_maintained.read_text()) == slot_expected, "Maintained SlotVector does not match former CMake"
assert 'target_include_directories(common BEFORE PUBLIC "${EDEN_MAINTAINED_SLOT_VECTOR_ROOT}")' in c
assert 'target_include_directories(video_core BEFORE PRIVATE "${EDEN_MAINTAINED_SLOT_VECTOR_ROOT}")' in c
assert "slot_vector_recovery.cmake" not in c
print("MAINTAINED_SLOT_VECTOR_PARITY_PASS header=common/slot_vector.h")


# X01 historical MacroJIT recovery -- complete source equals old generator.
macro_original = (root / "vendor/sources/eden/src/video_core/macro.cpp").read_text()
macro_replacements = [["        u32 carry_flag{};","        u32 carry_flag{};\n        std::exception_ptr failure;\n        bool failed{};"],["    program(&state, parameters.data(), parameters.data() + parameters.size());","    program(&state, parameters.data(), parameters.data() + parameters.size());\n    if (state.failure) std::rethrow_exception(state.failure);"],["static void MacroJIT_SendThunk(Core::System* system, Engines::Maxwell3D* maxwell3d, Macro::MethodAddress method_address, u32 value) {\n    maxwell3d->CallMethod(*system, method_address.address, value, true);\n}","static void MacroJIT_SendThunk(MacroJITx64Impl::JITState* state, Macro::MethodAddress method_address, u32 value) noexcept {\n    try {\n        state->maxwell3d->CallMethod(*state->system, method_address.address, value, true);\n    } catch (...) {\n        state->failure = std::current_exception();\n        state->failed = true;\n    }\n}"],["    mov(Common::X64::ABI_PARAM1, qword[STATE + offsetof(JITState, system)]);\n    mov(Common::X64::ABI_PARAM2, qword[STATE + offsetof(JITState, maxwell3d)]);\n    mov(Common::X64::ABI_PARAM3.cvt32(), METHOD_ADDRESS);\n    mov(Common::X64::ABI_PARAM4.cvt32(), value);","    mov(Common::X64::ABI_PARAM3.cvt32(), value);\n    mov(Common::X64::ABI_PARAM2.cvt32(), METHOD_ADDRESS);\n    mov(Common::X64::ABI_PARAM1, STATE);"],["    Common::X64::ABI_PopRegistersAndAdjustStack(*this, PersistentCallerSavedRegs(), 0);\n\n    Xbyak::Label dont_process{};","    Common::X64::ABI_PopRegistersAndAdjustStack(*this, PersistentCallerSavedRegs(), 0);\n    cmp(byte[STATE + offsetof(JITState, failed)], 0);\n    jne(end_of_code, T_NEAR);\n\n    Xbyak::Label dont_process{};"]]
macro_derived = "#include <exception>\n" + macro_original
for idx, (before, after) in enumerate(macro_replacements):
    assert macro_derived.count(before) == 1, ("MacroJIT pinned hunk drift", idx)
    macro_derived = macro_derived.replace(before, after)
assert (active / "eden/src/video_core/macro.cpp").read_text() == macro_derived
assert 'list(APPEND video_sources "${EDEN_MAINTAINED_MACRO}")' in c
assert 'macro_recovery.cmake' not in c
print("MAINTAINED_MACRO_RECOVERY_PARITY_PASS anchors=5")


# A single canonical override root does not mean every native frontend .inc
# is an upstream patch. Make ALL headless CMake modules and fragments visible,
# so no additional source mutation can appear without review.
single_source_doc = (root / "docs/EDEN_OVERRIDE_SOURCE_OF_TRUTH.md").read_text()
def single_source_table(begin_tag, end_tag):
    assert single_source_doc.count(begin_tag) == single_source_doc.count(end_tag) == 1
    return [
        line.split("`", 2)[1]
        for line in single_source_doc.split(begin_tag)[1].split(end_tag)[0].splitlines()
        if line.startswith("| `headless/")
    ]
candidates_modules = sorted(p.relative_to(root).as_posix() for p in (root/"headless").rglob("*.cmake"))
candidates_fragments = sorted(p.relative_to(root).as_posix() for p in (root/"headless").rglob("*.inc"))
assert single_source_table("<!-- SINGLE_SOURCE_CMAKE_START -->", "<!-- SINGLE_SOURCE_CMAKE_END -->") == candidates_modules, (
    "undocumented headless CMake code/override module", candidates_modules)
assert single_source_table("<!-- SINGLE_SOURCE_FRAGMENTS_START -->", "<!-- SINGLE_SOURCE_FRAGMENTS_END -->") == candidates_fragments, (
    "undocumented headless injected fragment", candidates_fragments)
# Both module and fragment inventories are checked by exact path equality above;
# a second migration-stage numeric assertion would become stale after deletions.
# Derive the expected scope counters from the actual tracked inputs, then
# compare their rendered values with the architecture document. Do not freeze
# migration-stage totals into a separate test (which goes stale every move).
import re
main_generators = len(re.findall(r'write_derived\(\s*"([^"]+)"', c))
# Count exact targets, not just the number of writes: a new generator in
# a previously reviewed module must never hide behind an unchanged total.
module_sites = [
    (name, target)
    for name in candidates_modules
    for target in re.findall(
        r'^\s*write_derived\(\s*"([^"]+)"',
        (root / name).read_text(), re.M
    )
]
module_generators = len(module_sites)
migration_doc = (root / "docs/EDEN_OVERRIDE_MIGRATION_INVENTORY.md").read_text()
module_begin = "<!-- MODULE_GENERATORS_START -->"
module_end = "<!-- MODULE_GENERATORS_END -->"
assert migration_doc.count(module_begin) == migration_doc.count(module_end) == 1
documented_module_sites = re.findall(
    r'^\|\s*M\d+\s*\|\s*\x60([^\x60]+)\x60\s*\|\s*\x60([^\x60]+)\x60\s*\|',
    migration_doc.split(module_begin)[1].split(module_end)[0], re.M
)
assert module_sites == documented_module_sites, (
    "Undocumented CMake module-generated source: migrate to Encore or "
    "review and document its exact owner/target",
    module_sites, documented_module_sites
)
print("ENCORE_MODULE_GENERATOR_OWNER_PASS", f"sites={module_generators}")
source_catalog = (root / "docs/EDEN_ACTIVE_SOURCE_CATALOG.md").read_text()
catalog_start = "<!-- ACTIVE_SOURCE_CATALOG_START -->"
catalog_end = "<!-- ACTIVE_SOURCE_CATALOG_END -->"
assert source_catalog.count(catalog_start) == source_catalog.count(catalog_end) == 1
catalog_rows = re.findall(
    r"^\| \x60[^\x60]+\x60 \|", source_catalog.split(catalog_start)[1].split(catalog_end)[0], re.M
)
main_noun = "générateur" if main_generators == 1 else "générateurs"
assert f"**{main_generators} {main_noun}**" in single_source_doc
module_noun = "générateur" if module_generators == 1 else "générateurs"
assert f"**{module_generators} {module_noun}**" in single_source_doc
total_sites = main_generators + module_generators
site_noun = "site" if total_sites == 1 else "sites"
assert f"**{total_sites} {site_noun}**" in single_source_doc
assert f"**{len(catalog_rows)} sources et en-têtes suivis**" in single_source_doc
for deleted_module in ("headless/macro_recovery.cmake", "headless/slot_vector_recovery.cmake"):
    assert not (root/deleted_module).exists(), ("legacy source generator reintroduced", deleted_module)
print("ENCORE_SINGLE_SOURCE_SCOPE_PASS", f"modules={len(candidates_modules)}", f"fragments={len(candidates_fragments)}")


# Byte-exact relocation of six shared-JIT inputs. Do not permit another
# physical owner under headless after moving the authoritative source.
import subprocess


def check_canonical_git_object(source, expected, label):
    """Prove stored Git object identity and working-tree consistency."""
    relative = source.relative_to(root).as_posix()
    # Git stores vendor sources under the submodule's own HEAD once the
    # parent tracks vendor as a 160000 gitlink. Keep the same canonical
    # blob assertion in both layouts rather than weakening the proof.
    vendor_entry = subprocess.run(
        ["git", "ls-tree", "HEAD", "--", "vendor"], cwd=root,
        check=True, capture_output=True, text=True).stdout.strip()
    is_gitlink = vendor_entry.startswith("160000 commit ") and vendor_entry.endswith("\tvendor")
    repository = root / "vendor" if is_gitlink and relative.startswith("vendor/") else root
    git_path = relative.removeprefix("vendor/") if repository != root else relative
    actual = subprocess.run(
        ["git", "rev-parse", f"HEAD:{git_path}"], cwd=repository,
        check=True, capture_output=True, text=True).stdout.strip()
    assert actual == expected, (label, "Git source blob drift", relative, actual)
    # git diff uses tracked text filters, so this does not mistake a
    # checkout EOL conversion for an intentional source modification.
    result = subprocess.run(["git", "diff", "--quiet", "HEAD", "--", git_path], cwd=repository)
    assert result.returncode == 0, (label, "dirty canonical source", relative)


shared_jit_blobs = {
    "jit_group.h": "50e7f0993ea3db6902bd11bfac496659dce54fb3",
    "jit_group_support.inc": "22cf4c406003cbe2fe1295503dc879086f2ee65e",
    "jit_impl.inc": "953bb5e8455848e143c523b86f1128c4192bc84b",
    "jit_links.inc": "7dfe9cf7eabaabe90c61e74e1242c7712cec3503",
    "jit_push_rsb.inc": "08d4ab5765ef788748ba1c7b283a9cbcfad0d047",
    "jit_state_args.inc": "bee5fe16657a46647690f69c73596b8ee1d03ea4",
}
assert all(re.fullmatch(r"[0-9a-f]{40}", sha) for sha in shared_jit_blobs.values()), "Malformed canonical JIT Git object ID"
for filename, original_blob in shared_jit_blobs.items():
    source = active / "eden/src/dynarmic/src/dynarmic/backend/x64" / filename
    assert source.is_file() and not (root / "headless/dynarmic" / filename).exists(), (
        "duplicate shared JIT fragment or missing canonical owner", filename)
    check_canonical_git_object(source, original_blob, "JIT")
shared_jit_selector = (root / "headless/dynarmic/shared-jit.cmake").read_text()
assert 'set(EDEN_SHARED_JIT_DIR "${PORT_ROOT}/vendor/encore-active/eden/src/dynarmic/src/dynarmic/backend/x64")' in shared_jit_selector
assert ('configure_file("${EDEN_SHARED_JIT_DIR}/jit_group.h"\n'
        '        "${PORT_BUILD_DIR}/include/dynarmic/backend/x64/jit_group.h" COPYONLY)') in shared_jit_selector
assert 'file(READ "${EDEN_SHARED_JIT_DIR}/jit_group.h" eden_group_header)' not in shared_jit_selector
assert 'write_derived("${PORT_BUILD_DIR}/include/dynarmic/backend/x64/jit_group.h"' not in shared_jit_selector
# Exact M01 parity: an A64JitState header, not a build-time string rewrite.
jit_state_pinned = (sources / "eden/src/dynarmic/src/dynarmic/backend/x64/a64_jitstate.h").read_text()
jit_state_anchor = "    std::array<u64, RSB_SIZE> rsb_codeptrs;\n"
jit_state_added = "\n    // ProsperoEden: what generated code reads instead of embedding it, so that any core can run\n    // code another core compiled (jit_group.h): this core's callbacks and JIT object, TPIDR\n    // registers, exclusive monitor slots, configuration and fast dispatch table.\n    void* eden_callbacks = nullptr;\n    void* eden_jit = nullptr;\n    u64* eden_tpidr_el0 = nullptr;\n    const u64* eden_tpidrro_el0 = nullptr;\n    void* eden_exclusive_address = nullptr;\n    void* eden_exclusive_value = nullptr;\n    const void* eden_conf = nullptr;\n    void* eden_fast_dispatch = nullptr;\n"
assert jit_state_pinned.count(jit_state_anchor) == 1, "Pinned A64JitState layout drift"
jit_state_expected = jit_state_pinned.replace(jit_state_anchor, jit_state_anchor + jit_state_added)
assert (active / "eden/src/dynarmic/src/dynarmic/backend/x64/a64_jitstate.h").read_text() == jit_state_expected, (
    "Maintained A64JitState differs from historical M01 generation")
assert ('configure_file("${EDEN_SHARED_JIT_DIR}/a64_jitstate.h"\n'
        '        "${PORT_BUILD_DIR}/include/${eden_jitstate_relative}" COPYONLY)') in shared_jit_selector
assert 'write_derived("${PORT_BUILD_DIR}/include/${eden_jitstate_relative}"' not in shared_jit_selector
assert 'file(READ "${PROJECT_SOURCE_DIR}/src/dynarmic/src/${eden_jitstate_relative}"' not in shared_jit_selector
print("ENCORE_SHARED_JIT_STATE_PARITY_PASS M01 exact historical layout, direct maintained copy")
# M03 exact parity: the canonical callback translation unit reproduces
# the previous generated includes, args registry and two call substitutions.
callback_original = (sources / "eden/src/dynarmic/src/dynarmic/backend/x64/callback.cpp").read_text()
callback_args = (active / "eden/src/dynarmic/src/dynarmic/backend/x64/jit_state_args.inc").read_text()
callback_changes = (
    ("namespace Dynarmic::Backend::X64 {\n",
     "namespace Dynarmic::Backend::X64 {\n" + callback_args),
    ("    code.mov(code.ABI_PARAM1, arg);\n    code.CallFunction(fn);\n}",
     "    EdenLoadArg(code, code.ABI_PARAM1, arg);\n    code.CallFunction(fn);\n}"),
    ("    code.mov(code.ABI_PARAM2, arg);\n#endif",
     "    EdenLoadArg(code, code.ABI_PARAM2, arg);\n#endif"),
)
callback_expected = callback_original
for before, after in callback_changes:
    assert callback_expected.count(before) == 1, ("Pinned shared-JIT callback anchor drift", before)
    callback_expected = callback_expected.replace(before, after)
callback_expected = "#include <array>\n#include <atomic>\n#include <cstdlib>\n#include <optional>\n" + callback_expected
assert (active / "eden/src/dynarmic/src/dynarmic/backend/x64/callback.cpp").read_text() == callback_expected, (
    "Maintained shared-JIT callback differs from M03 output")
assert ('configure_file("${EDEN_SHARED_JIT_DIR}/callback.cpp"\n'
        '        "${PORT_BUILD_DIR}/callback.cpp" COPYONLY)') in shared_jit_selector
assert 'write_derived("${PORT_BUILD_DIR}/callback.cpp"' not in shared_jit_selector
assert 'file(READ "${PROJECT_SOURCE_DIR}/src/dynarmic/src/dynarmic/backend/x64/callback.cpp"' not in shared_jit_selector
print("ENCORE_SHARED_JIT_CALLBACK_PARITY_PASS M03 full tracked C++")
print("ENCORE_SHARED_JIT_SOURCE_OWNERS_PASS", len(shared_jit_blobs))


# Scalar Dynarmic fragments have one physical authority in encore-active.
# These are original Git blobs, not regenerated C++ from CMake strings.
scalar_canonical_blobs = {
    "scalar-fold.inc": "00dcb6ae900c314c396b61013e2adf9ec42a0fa8",
    "scalar-memory-read.inc": "4c3c1ad419af0fbd01bb64b2aac9be65b7b31fc0",
    "scalar-memory-write.inc": "3d86e3e8ca2294a4dfe244063950db583dc22af9",
}
for filename, expected in scalar_canonical_blobs.items():
    source = active / "eden/src/dynarmic/src/dynarmic/backend/x64" / filename
    assert source.is_file() and not (root / "headless" / filename).exists(), (
        "scalar injection has duplicate or missing authority", filename)
    check_canonical_git_object(source, expected, "scalar")
scalar_module = (root / "headless/scalar-memory.cmake").read_text()
assert 'file(READ "${EDEN_SCALAR_INPUT_DIR}/scalar-memory-${lower}.inc" scalar_access)' not in scalar_module
assert "set(memory_source" not in scalar_module
for variant in ("standard", "checked"):
    compiled = (active / f"eden/src/dynarmic/src/dynarmic/backend/x64/emit_x64_memory_{variant}.cpp.inc").read_text()
    for direction in ("read", "write"):
        oracle = (active / f"eden/src/dynarmic/src/dynarmic/backend/x64/scalar-memory-{direction}.inc").read_text()
        assert oracle in compiled, ("lost scalar fallback", variant, direction)
assert not (root / "headless/checked-fastmem.cmake").exists()
assert 'write_derived("' not in scalar_module
assert 'list(APPEND jit_sources "${EDEN_MAINTAINED_SCALAR_BACKEND}/emit_x64_${unit}.cpp")' in scalar_module
for unit in ("vector", "data_processing"):
    assert (active / f"eden/src/dynarmic/src/dynarmic/backend/x64/emit_x64_{unit}.cpp").is_file()
assert (root / "tools/check-maintained-scalar-emitters.py").is_file()
# Both Fermi2D variants are full tracked sources; native CMake selects,
# and the ordinary mode remains OFF for unqualified layered copies.
for fermi_variant in ("fermi_2d_observed.cpp", "fermi_2d_experimental.cpp"):
    assert (active / "eden/src/video_core/engines" / fermi_variant).is_file()
fermi_selector = (root / "headless/gpu_native_observability.cmake").read_text()
assert 'EDEN_UNQUALIFIED_FERMI2D_COPY' not in fermi_selector
assert 'fermi_2d_experimental.cpp' not in fermi_selector
assert 'fermi_2d_observed.cpp' in fermi_selector
assert 'write_derived(' not in fermi_selector
assert (root / "tools/check-maintained-fermi2d-variants.py").is_file()
print("VENDOR_MAINTAINED_FERMI2D_VARIANTS_OWNER_PASS")

# Maxwell PRMT translations now live in the complete tracked shader unit.
assert (active / "eden/src/shader_recompiler/frontend/maxwell/translate/impl/not_implemented.cpp").is_file()
assert 'target_sources(shader_recompiler PRIVATE "${EDEN_MAINTAINED_NATIVE_PRMT}")' in (root / "headless/gpu_native_observability.cmake").read_text()
assert (root / "tools/check-maintained-maxwell-prmt.py").is_file()
print("VENDOR_MAINTAINED_PRMT_OWNER_PASS")

# OpenGL rasterizer diagnostics now compile from one selected full source.
gl_rasterizer_dir = active / "eden/src/video_core/renderer_opengl"
assert (gl_rasterizer_dir / "gl_rasterizer.cpp").is_file()
assert (gl_rasterizer_dir / "gl_rasterizer_dev.cpp").is_file()
assert 'list(APPEND video_sources "${EDEN_MAINTAINED_GL_RASTERIZER}")' in c
assert 'write_derived("${PORT_BUILD_DIR}/gl_rasterizer.cpp"' not in c
assert (root / "tools/check-maintained-opengl-rasterizer.py").is_file()
print("VENDOR_MAINTAINED_GL_RASTERIZER_OWNER_PASS")

# Native GPU software blitter has a tracked complete source based on the
# shipping backport; the former three edits are tested outside CMake.
assert (active / "eden/src/video_core/engines/sw_blitter/blitter.cpp").is_file()
assert 'target_sources(video_core PRIVATE "${EDEN_MAINTAINED_NATIVE_BLITTER}")' in (root / "headless/gpu_native_observability.cmake").read_text()
assert (root / "tools/check-maintained-sw-blitter.py").is_file()
print("VENDOR_MAINTAINED_SW_BLITTER_OWNER_PASS")

# KProcess finalization timing is selected from a complete DEV-only TU.
assert (active / "eden/src/core/hle/kernel/k_process.cpp").is_file()
assert 'list(APPEND process_core_sources "${EDEN_MAINTAINED_DEV_PROCESS}")' not in c
assert 'write_derived("${PORT_BUILD_DIR}/k_process.cpp"' not in c
assert (root / "tools/check-maintained-kprocess-dev.py").is_file()
print("VENDOR_MAINTAINED_KPROCESS_DEV_OWNER_PASS")

# Xbyak writable alias uses a complete tagged header. Only the separate
# code_source transformation remains indirect, explicitly inventoried.
assert (active / "eden-cpm/xbyak/v7.40.1/xbyak/xbyak.h").is_file()
assert 'configure_file("${EDEN_MAINTAINED_XBYAK_HEADER}"' in (root / "headless/jit-alias.cmake").read_text()
assert (root / "tools/check-maintained-xbyak-alias.py").is_file()
print("VENDOR_MAINTAINED_XBYAK_OWNER_PASS")

# Dynarmic block-range pair is maintained and the old headless source pair
# is retired. The build selects the complete units directly.
assert (active / "eden/src/dynarmic/backend/block_range_information.cpp").is_file()
assert (active / "eden/src/dynarmic/backend/block_range_information.h").is_file()
assert 'target_sources(dynarmic PRIVATE\n    "${EDEN_MAINTAINED_BLOCK_RANGE_DIR}/block_range_information.cpp")' in c
assert (root / "tools/check-maintained-block-range.py").is_file()
print("VENDOR_MAINTAINED_BLOCK_RANGE_OWNER_PASS")

# Native JIT constant pool has a complete tracked source and explicit selector.
assert (active / "eden/src/dynarmic/backend/x64/constant_pool.cpp").is_file()
assert 'target_sources(dynarmic PRIVATE "${EDEN_MAINTAINED_CONSTANT_POOL}")' in (root / "headless/jit-alias.cmake").read_text()
assert (root / "tools/check-maintained-constant-pool.py").is_file()
print("VENDOR_MAINTAINED_CONSTANT_POOL_OWNER_PASS")

# RegAlloc now has complete tracked sources and one explicit selector.
regalloc_dir = active / "eden/src/dynarmic/backend/x64"
assert (regalloc_dir / "reg_alloc.h").is_file() and (regalloc_dir / "reg_alloc.cpp").is_file()
assert "write_derived(" not in (root / "headless/dynarmic/reg_alloc.cmake").read_text()
assert (root / "tools/check-maintained-reg-alloc.py").is_file()
print("VENDOR_MAINTAINED_REGALLOC_OWNER_PASS")

# Sparse memory table is maintained as a full header; replay lives in a standalone host oracle.
assert (active / "eden/src/common/sparse_large_vector.h").is_file()
assert 'configure_file("${EDEN_MAINTAINED_SPARSE_VECTOR}"' in c
assert 'write_derived("${PORT_BUILD_DIR}/sparse/common/sparse_large_vector.h"' not in c
assert (root / "tools/check-maintained-sparse-vector.py").is_file()
print("VENDOR_MAINTAINED_SPARSE_OWNER_PASS")

# Dynarmic scalar source-only equivalence, no generator in CMake.
scalar_root = sources / "eden/src/dynarmic/src/dynarmic"
base_impl = (scalar_root / "frontend/A64/translate/impl/impl.cpp").read_text()
old_r = "    return ir.VectorGetElement(bitsize, ir.GetQ(vec), 0);"
new_r = "    return ir.VectorGetElement(bitsize, bitsize == 32 || bitsize == 64 ? V(bitsize, vec) : ir.GetQ(vec), 0);"
old_w = "    ir.SetQ(vec, ir.ZeroExtendToQuad(value));"
new_w = ("    if (bitsize == 32 || bitsize == 64) {\n"
         "        V(bitsize, vec, ir.ZeroExtendToQuad(value));\n"
         "    } else {\n"
         "        ir.SetQ(vec, ir.ZeroExtendToQuad(value));\n"
         "    }")
assert base_impl.count(old_r) == base_impl.count(old_w) == 1
assert (active / "eden/src/dynarmic/frontend/A64/translate/impl/impl.cpp").read_text() == base_impl.replace(old_r, new_r).replace(old_w, new_w)
base_trans = (scalar_root / "frontend/A64/translate/a64_translate.cpp").read_text()
old_inc = '"dynarmic/frontend/A64/translate/impl/impl.cpp"'
assert base_trans.count(old_inc) == 1
# The production A64 v8.1-v8.5 backport adds exactly three native-guarded
# implementation includes (Lichii 11aac324, vendor #192). Preserve the
# original scalar include rewrite and fail closed on any other difference.
native_a64_anchor = '#include "dynarmic/frontend/A64/translate/impl/load_store_load_literal.cpp"'
native_a64_includes = (
    '#if defined(EDEN_NS2_A64_V81_V85)\n'
    '#include "dynarmic/frontend/A64/translate/impl/load_store_atomic.cpp"\n'
    '#include "dynarmic/frontend/A64/translate/impl/memory_tagging.cpp"\n'
    '#include "dynarmic/frontend/A64/translate/impl/pointer_authentication.cpp"\n'
    '#endif\n'
)
assert base_trans.count(native_a64_anchor) == 1
native_a64_expected = base_trans.replace(old_inc, '"impl/impl.cpp"').replace(
    native_a64_anchor, native_a64_includes + native_a64_anchor, 1)
assert (active / "eden/src/dynarmic/frontend/A64/translate/a64_translate.cpp").read_text() == native_a64_expected, (
    "Maintained A64 translator deviates from exact reviewed native ARMv8.1-v8.5 includes")
print("VENDOR_MAINTAINED_A64_V81_V85_TRANSLATOR_PARITY_PASS includes=3 guard=1")
base_opt = (scalar_root / "ir/opt_passes.cpp").read_text()
opt_anchor = "        case Op::LeastSignificantWord:\n            FoldLeastSignificantWord(inst);\n            break;"
assert base_opt.count(opt_anchor) == 1
fold_oracle = (active / "eden/src/dynarmic/src/dynarmic/backend/x64/scalar-fold.inc").read_text()
scalar_expected = base_opt.replace(opt_anchor, opt_anchor + "\n" + fold_oracle)
scalar_r23_previous = "    if (conf.HasOptimization(OptimizationFlag::GetSetElimination)) {"
scalar_r23_checked = (
    "    if (conf.HasOptimization(OptimizationFlag::GetSetElimination) && "
    "!conf.check_halt_on_memory_access) {")
assert scalar_expected.count(scalar_r23_previous) == 1
scalar_r23_source = scalar_expected.replace(
    scalar_r23_previous, scalar_r23_checked, 1)
scalar_maintained = (active / "eden/src/dynarmic/ir/opt_passes.cpp").read_text()
assert r23_blob_sha(scalar_maintained) == "3e423f113f6c6236e4e12028450b85c941a03606"
assert scalar_maintained == scalar_r23_source, (
    "R23 Dynarmic memory-access halt guard changed beyond reviewed single predicate")
print("ENCORE_R23_SCALAR_HALT_GUARD_PASS", "fold_previous=retained", "halt_guard=1")
assert 'target_sources(dynarmic PRIVATE\n    "${EDEN_MAINTAINED_SCALAR_TRANSLATOR}"\n    "${EDEN_MAINTAINED_SCALAR_OPT}")' in c
for retired in ("scalar_impl.cpp", "a64_translate.cpp", "opt_passes.cpp"):
    assert 'write_derived("${PORT_BUILD_DIR}/' + retired + '"' not in c
assert 'file(READ "${EDEN_SCALAR_INPUT_DIR}/scalar-fold.inc" scalar_fold)' not in c
print("VENDOR_MAINTAINED_SCALAR_TUS_PARITY_PASS: scalar lanes, local impl include, IR folding")
assert 'set_property(DIRECTORY APPEND PROPERTY CMAKE_CONFIGURE_DEPENDS ${EDEN_SCALAR_INPUTS})' in c
assert 'set(EDEN_SCALAR_INPUT_DIR' in c
print("ENCORE_SCALAR_CANONICAL_INPUTS_PASS", len(scalar_canonical_blobs))


# The five previous Vulkan injection fragments are retained solely as
# historical comparison fixtures, never inputs to the shipping renderer.
vulkan_oracle_sources = {
    "vulkan_loading.inc": "2dbae2a22ac0a7ce17e9b39c9b08ba35d896fc01",
    "vulkan_hud_prepare.inc": "36c585ed6726206722450450be7f0c5bb3cafb2d",
    "vulkan_hud_draw.inc": "794563c243b53ecccc4191f2a7de1b7dad0d2b2a",
    "vulkan_gc_downloads.inc": "f59f02df433d65a89467aab8c4845f3c9e0b03ae",
    "vulkan_download_batch.inc": "f3e36e0432f7026a65620329f79cbbe20e1c898a",
}
for filename, expected_git_blob in vulkan_oracle_sources.items():
    oracle = active / "eden-vulkan-oracles" / filename
    assert oracle.is_file() and not (root / "headless" / filename).exists()
    check_canonical_git_object(oracle, expected_git_blob, "Vulkan oracle")
    assert filename not in vulkan, ("test fixture is still a native CMake input", filename)
assert (active / "eden/src/video_core/renderer_vulkan/vulkan_renderer.cpp").is_file()
print("ENCORE_VULKAN_ORACLE_SCOPE_PASS", len(vulkan_oracle_sources))


# GPU memory manager: exact reconstruction of the retired native CMake source.
# This is an offline witness, never an alternate generated production file.
gpu_expected = (root / "vendor/sources/eden/src/video_core/memory_manager.cpp").read_text()
gpu_hunks = [
    ('#include "memory_manager.h"\n', "", 1),
    ("    if (!IsContinuousRange(src_addr, size)) {", "    if (size == 0 || src_addr >= address_space_size ||\n        size > address_space_size - src_addr ||\n        !IsContinuousRange(src_addr, size)) {", 2),
    ("bool MemoryManager::IsGranularRange(GPUVAddr gpu_addr, std::size_t size) const {\n", "bool MemoryManager::IsGranularRange(GPUVAddr gpu_addr, std::size_t size) const {\n    if (gpu_addr >= address_space_size || size == 0 || size > address_space_size - gpu_addr) {\n        return false;\n    }\n", 1),
    ("            const std::size_t page{(page_index & big_page_mask) + size};\n            return page <= big_page_size;", "            return size <= big_page_size - (gpu_addr & big_page_mask);", 1),
    ("const std::size_t page{(gpu_addr & Core::DEVICE_PAGEMASK) + size};\n", "", 2),
    ("return page <= Core::DEVICE_PAGESIZE;", "return size <= Core::DEVICE_PAGESIZE - (gpu_addr & Core::DEVICE_PAGEMASK);", 2),
]
for index, (before, after, expected_count) in enumerate(gpu_hunks):
    assert gpu_expected.count(before) == expected_count, ("GPU pinned anchor drift", index)
    gpu_expected = gpu_expected.replace(before, after)
gpu_maintained = active / "eden/src/video_core/memory_manager.cpp"
assert gpu_maintained.is_file()
gpu_actual = gpu_maintained.read_text()
if gpu_actual != gpu_expected:
    # N51 optional changed-PTE batching is in the same production source owner.
    # Both *complete* source identities must remain exact; no regex deletion
    # or blind acceptance of other video_core/memory_manager.cpp changes.
    import hashlib
    def git_blob_id(text):
        raw = text.encode()
        return hashlib.sha1(b"blob " + str(len(raw)).encode() + b"\0" + raw).hexdigest()
    assert git_blob_id(gpu_expected) == "f30099dfb5df01d9cd787d199e3e61f28205669a", (
        "pre-NS2 GPU source baseline drift")
    # The N51 GPU batching owner has one later, independently reviewed P1.2
    # revision. P1.2 adds checked cross-page scalars and a physical-backing
    # fallback. Match the *entire* canonical blob; do not accept a general
    # source variant or declare the historical five-hunk oracle identical.
    owner_sha = git_blob_id(gpu_actual)
    if "All old mappings have been evicted" in gpu_actual:
        # Reverse the precise P1.2/N51 pre-invalidation patch and prove
        # byte-for-byte identity with the previous fully reviewed owner.
        import runpy
        recover_preinvalidate = runpy.run_path(
            str(root / "tools/ns2/native_gpu_preinvalidate_review.py")
        )["recover_prior_memory_manager"]
        gpu_actual = recover_preinvalidate(gpu_actual)
        owner_sha = git_blob_id(gpu_actual)
        assert owner_sha == "b43eae6863527b47b98892f5bfa68b7f685c0b28"
        assert (root / "tools/ns2/check_native_gpu_pte_remap_host.py").is_file()
    if '#include "native_gpu_page_remap.h"' in gpu_actual:
        # The reviewed change is confined to remapping a still-Mapped GPU
        # VA to a different physical page. Reconstruct the exact previous
        # P1.2/N51 owner, then run every historical parity assertion on it.
        import runpy
        recover_remap = runpy.run_path(
            str(root / "tools/ns2/native_gpu_pte_remap_review.py")
        )["recover_prior_memory_manager"]
        gpu_actual = recover_remap(gpu_actual)
        owner_sha = git_blob_id(gpu_actual)
        assert owner_sha == "836c0653652957a996db89ba7a7d5c48db1350a8", (
            "P1.2 physical remap diff exceeds reviewed small/big PTE changes")
        assert (root / "tools/ns2/check_native_gpu_pte_remap_host.py").is_file()
        assert (active / "eden/src/video_core/native_gpu_page_remap.h").is_file()
    n51_sha = "c7923dbbef27a9088dbfcb33c162e3c7069679c1"
    p12_sha = "7dba34b3e300515cd5b0a8579fe893072cb70b24"
    # Complete P1.2 successor reviewed against the historical generated TU:
    # bounds checks on unmap, sparse walks and GMMU address ranges; physical
    # device-backed block fallbacks and scalar paging are preserved. This is
    # an exact blob admission, never a general substring-based exception.
    p12_bounded_sha = "b5caf9fa5b0477b005249d4b87bac89934bf4c50"
    p12_walk_guarded_sha = "836c0653652957a996db89ba7a7d5c48db1350a8"
    assert owner_sha in (n51_sha, p12_sha, p12_bounded_sha, p12_walk_guarded_sha), (
        "unreviewed changed-PTE/P1.2 GPU source drift", owner_sha)
    assert "#ifdef EDEN_NS2_GPU_RANGE_BATCH" in gpu_actual
    if owner_sha in (p12_sha, p12_bounded_sha, p12_walk_guarded_sha):
        assert '#include "native_paged_scalar.h"' in gpu_actual
        assert "Eden::GpuScalar::Read(addr, value" in gpu_actual
        assert "Eden::GpuScalar::Write(addr, data" in gpu_actual
        assert gpu_actual.count("memory.GetSpan(dev_addr_base, copy_amount)") == 4
        assert "memory.ReadBlockUnsafe(dev_addr_base, dest_buffer, copy_amount)" in gpu_actual
        assert "memory.WriteBlockUnsafe(dev_addr_base, src_buffer, copy_amount)" in gpu_actual
        if owner_sha in (p12_bounded_sha, p12_walk_guarded_sha):
            assert gpu_actual.count("size > address_space_size -") >= 7
            assert "const size_t page_last{((addr + size - 1) >> page_bits) + 1};" in gpu_actual
            assert "GetSubmappedRangeImpl<true>(gpu_addr, size, result);" in gpu_actual
    if owner_sha == p12_walk_guarded_sha:
        # Not just a new allowlist entry: remove precisely the three audited
        # range guards and prove the complete previous owner blob reappears.
        # Any other code mutation would break this replay even if someone
        # inadvertently updated an opaque hash in the inventory.
        exact_guards = (
            """    // Every mapped/unmapped guest region traverses this common PTE walker.
    // Neither a wrapped 64-bit range nor a span past the configured 40/49-bit
    // guest VA limit may probe the backing page table, even via SafeRead.
    if (size == 0 || gpu_src_addr >= address_space_size ||
        size > address_space_size - gpu_src_addr) return;
""",
            """    // Invalid GPU command spans follow the existing unmapped-read contract:
    // return zero bytes without visiting an out-of-range PTE or stale page.
    if (size == 0) return;
    if (gpu_src_addr >= address_space_size ||
        size > address_space_size - gpu_src_addr) {
        std::memset(dest_buffer, 0, size);
        return;
    }
""",
            """    // A refused write must not queue a dirty interval with a wrapping address.
    if (size == 0 || gpu_dest_addr >= address_space_size ||
        size > address_space_size - gpu_dest_addr) return;
""",
        )
        previous_owner = gpu_actual
        for guard in exact_guards:
            assert previous_owner.count(guard) == 1, "missing P1.2 walker guard"
            previous_owner = previous_owner.replace(guard, "")
        assert git_blob_id(previous_owner) == p12_bounded_sha, (
            "P1.2 GPU PTE walker mutation exceeds exactly reviewed guards")
        walker_test = root / "tools/ns2/check_native_gpu_memory_walker_bounds_host.py"
        assert walker_test.is_file() and "MemoryOperation" in walker_test.read_text()
    # N51's independent source-normalisation witness must also pin both
    # complete blobs and recheck all batching operands after removing N51.
    n51_guard = (root / "tools/ns2/check_egl_gpu_range_batch.py").read_text()
    assert f'n51_original = "{n51_sha}"' in n51_guard
    assert f'p12_protected = "{p12_sha}"' in n51_guard
    assert f'p12_bounded = "{p12_bounded_sha}"' in n51_guard
    assert f'p12_walk_guarded = "{p12_walk_guarded_sha}"' in n51_guard
    assert 't.count("memory.GetSpan(dev_addr_base, copy_amount)") == 4' in n51_guard

assert 'list(APPEND video_sources "${EDEN_NATIVE_GPU_MEMORY_MANAGER}")' in c
assert c.count('list(REMOVE_ITEM video_sources "memory_manager.cpp")') == 1
assert 'write_derived("${eden_gpu_span_tu}"' not in c
print("MAINTAINED_GPU_MEMORY_MANAGER_PARITY_PASS patches=5 sites=8 selection=video_core")

# Exact historical CMake generation witness; never produces production code.
network_original = (root / "vendor/sources/eden/src/core/internal_network/network.cpp").read_text()
network_old_start = "void Initialize() {\n    if (pipe("
network_old_end = "void Finalize() {\n    if (interrupt_pipe_fd"
network_init = "void Initialize() {\n    if (socketpair(AF_UNIX, SOCK_STREAM, 0, interrupt_pipe_fd) != 0)\n        throw std::runtime_error(\"Native wakeup socketpair failed\");\n    try {\n        unsigned char value = 0x5a, received = 0;\n        errno = 0;\n        const auto written = send(interrupt_pipe_fd[1], &value, 1, MSG_DONTWAIT);\n        const int write_error = errno;\n        errno = 0;\n        const auto count = recv(interrupt_pipe_fd[0], &received, 1, MSG_DONTWAIT);\n        const int read_error = errno;\n        std::printf(\"EDEN_SOCKET_PRIME write=%lld write_errno=%d read=%lld read_errno=%d value=%u\\n\",\n            static_cast<long long>(written), write_error, static_cast<long long>(count), read_error, received);\n        if (written != 1 || count != 1 || received != value)\n            throw std::runtime_error(\"Native wakeup socketpair initialization failed\");\n    } catch (...) {\n        for (int& fd : interrupt_pipe_fd) { close(fd); fd = -1; }\n        throw;\n    }\n}\n\n"
network_interrupt = "    errno = 0;\n    const auto written = send(interrupt_pipe_fd[1], &value, sizeof(value), MSG_DONTWAIT);\n    const int write_error = errno;\n    // A full nonblocking stream already has a pending wakeup for poll().\n    if (written == -1 && (write_error == EAGAIN || write_error == EWOULDBLOCK)) return;\n    if (written != 1) std::fprintf(stderr, \"EDEN_SOCKET_INTERRUPT result=%lld errno=%d\\n\",\n        static_cast<long long>(written), write_error);\n    ASSERT(written == 1);\n"
assert network_original.count("namespace Network {") == 1
assert network_original.count(network_old_start) == 1
assert network_original.count(network_old_end) >= 1
network_expected = network_original.replace("namespace Network {",
    "namespace Network {\\n#ifndef IPPROTO_DCCP\\nconstexpr int IPPROTO_DCCP = 33;\\n#endif".replace("\\n", "\n"))
begin = network_expected.index(network_old_start)
ending = network_expected.index(network_old_end, begin)
network_expected = network_expected[:begin] + network_init + network_expected[ending:]
old_write = "    ASSERT(write(interrupt_pipe_fd[1], &value, sizeof(value)) == 1);"
old_read = "ssize_t ret = read(interrupt_pipe_fd[0], &value, sizeof(value));"
assert network_expected.count(old_write) == 1 and network_expected.count(old_read) == 1
network_expected = network_expected.replace(old_write, network_interrupt)
network_expected = network_expected.replace(old_read,
    "ssize_t ret = recv(interrupt_pipe_fd[0], &value, sizeof(value), MSG_DONTWAIT);")
network_expected = "#include <cstdio>\\n#include <stdexcept>\\n".replace("\\n", "\n") + network_expected
network_eagain_old = "    if (err == Errno::AGAIN || err == Errno::TIMEDOUT || err == Errno::INPROGRESS) {\n        // These happen during normal operation, so only log them at debug level.\n        LOG_DEBUG(Network, \"Socket operation error: {}\", Common::NativeErrorToString(e));\n        return err;\n    }"
network_eagain_new = "    if (err == Errno::AGAIN) {\n        return err;\n    }\n    if (err == Errno::TIMEDOUT || err == Errno::INPROGRESS) {\n        LOG_DEBUG(Network, \"Socket operation error: {}\", Common::NativeErrorToString(e));\n        return err;\n    }"
assert network_expected.count(network_eagain_old) == 1
network_expected = network_expected.replace(network_eagain_old, network_eagain_new)
assert (active / "eden/src/core/internal_network/network.cpp").read_text() == network_expected
assert 'list(APPEND core_sources "${EDEN_NATIVE_NETWORK_SOURCE}")' in c
assert 'write_derived("${PORT_BUILD_DIR}/network.cpp"' not in c
print("MAINTAINED_NETWORK_SOURCE_PARITY_PASS transformations=6")


gpu_injection_blobs = {
    "gpu_sync_failure_wait.inc": "8840ab6d3e440321191765a823496e7f68d7feb3",
}
for filename, expected_blob in gpu_injection_blobs.items():
    input_source = active / "eden/src/video_core" / filename
    assert input_source.is_file() and not (root / "headless" / filename).exists()
    check_canonical_git_object(input_source, expected_blob, "GPU injection")
    # G21 no longer injects this historic method from active CMake.
    # Preserve its canonical blob only as a parity oracle while proving the
    # full native GPU owners contain the same failure-aware wait.
    legacy_g21 = (root / "tools/fixtures/legacy-g21-gpu.cmake").read_text()
    assert f'/eden-core/gpu-injections/{filename}"' in legacy_g21
    assert f'/eden-core/gpu-injections/{filename}"' not in c
    historic_wait = input_source.read_text().strip()
    for gpu_name in ("gpu_gl_host.cpp", "gpu_gl_host_dev.cpp",
                     "gpu_gl_native.cpp", "gpu_gl_native_dev.cpp"):
        unit = (active/"eden/src/video_core"/gpu_name).read_text()
        assert historic_wait in unit, ("G21 wait drift", gpu_name)
# The old queue injection was redundant and has been removed outright:
# the same stop-aware method has a single shipping owner in canonical eden.
assert not (active / "eden/src/video_core/gpu_queue_stop_wait.inc").exists()
assert 'gpu_queue_stop_wait.inc' not in c
queue_header = (active / "eden/src/common/bounded_threadsafe_queue.h").read_text()
assert queue_header.count("bool EmplaceWaitWithStopToken(") == 1
for variant in ("gpu_thread_dev.cpp", "gpu_thread.cpp"):
    worker = (active / "eden/src/video_core" / variant).read_text()
    assert "state.queue.EmplaceWaitWithStopToken(stop_source.get_token()," in worker
assert 'configure_file("${EDEN_ACTIVE_GPU}/include/common/bounded_threadsafe_queue.h"' in c
print("ENCORE_GPU_INJECTIONS_CANONICAL_PASS", len(gpu_injection_blobs))


# Historical CMake transformations are an exact oracle only, never compiled.
vi_pinned = (root/"vendor/sources/eden/src/core/hle/service/vi/conductor.cpp").read_text()
vi_pairs = [["    for (auto& [display_id, manager] : m_vsync_managers) {\n        m_container.ComposeOnDisplay(&m_swap_interval, &m_compose_speed_scale, display_id);\n        manager.SignalVsync(m_system.Kernel());\n    }","    if (const int compose_delay = ::Eden::Performance::compose_delay_us.load(std::memory_order_relaxed);\n        compose_delay > 0 && m_system.IsMulticore()) {\n        for (auto& [display_id, manager] : m_vsync_managers) {\n            manager.SignalVsync(m_system.Kernel());\n        }\n        std::this_thread::sleep_for(std::chrono::microseconds(compose_delay));\n        for (auto& [display_id, manager] : m_vsync_managers) {\n            m_container.ComposeOnDisplay(&m_swap_interval, &m_compose_speed_scale, display_id);\n        }\n        return;\n    }\n    for (auto& [display_id, manager] : m_vsync_managers) {\n        m_container.ComposeOnDisplay(&m_swap_interval, &m_compose_speed_scale, display_id);\n        manager.SignalVsync(m_system.Kernel());\n    }"],["    const f32 effective_fps = 60.f / static_cast<f32>(m_swap_interval);\n    return static_cast<s64>(speed_scale * (1000000000.f / effective_fps));","    const f32 effective_fps = 60.f / static_cast<f32>(m_swap_interval);\n    ::Eden::Display::game_millihertz.store(static_cast<int>(effective_fps * 1000.f / speed_scale),\n                                           std::memory_order_relaxed);\n    return static_cast<s64>(speed_scale * (1000000000.f / effective_fps));"]]
for old, new in vi_pairs:
    assert vi_pinned.count(old)==1, ("pinned VI source drift", old[:65])
    vi_pinned=vi_pinned.replace(old,new)
vi_expected="#include \"display_refresh.h\"\n#include \"performance.h\"\n#include <thread>\n"+vi_pinned
assert (active/"eden/src/core/hle/service/vi/conductor.cpp").read_text()==vi_expected, "VI source parity mismatch"
assert 'list(APPEND core_sources "${EDEN_MAINTAINED_VI_CONDUCTOR}")' in c
assert 'target_include_directories(core PRIVATE "${EDEN_PORT_DIR}")' in c
assert 'write_derived("${PORT_BUILD_DIR}/vi_conductor.cpp"' not in c
print("ENCORE_VI_CONDUCTOR_PARITY_PASS",len(vi_pairs))


# Earlier pinned spin-lock generator is retired. The owned translation unit
# is a byte-exact copy of its old emitted C++ at migration; this Git blob
# locks the accepted source, while the prefix remains from pinned Dynarmic.
spin_source = active / "eden/src/dynarmic/common/spin_lock_x64.cpp"
check_canonical_git_object(spin_source, "20568a7d13151800c0b436b3864876f469bd0214", "native spin lock")
# Warning-only change after original migration: the upstream prefix is still
# verified byte-exact below; the current native owner consumes the retained
# cg_mode as a no-op to avoid unused-variable warnings.
assert spin_source.read_text().count("(void)default_cg_mode;") == 1
spin_pinned = (root/"vendor/sources/eden/src/dynarmic/src/dynarmic/common/spin_lock_x64.cpp").read_text()
spin_marker = "namespace {\\nstruct SpinLockImpl".replace("\\n","\n")
assert spin_pinned.count(spin_marker)==1
assert spin_source.read_text().startswith(spin_pinned.split(spin_marker,1)[0])
assert spin_source.read_text().count("void SpinLock::Lock() noexcept") == 1
assert spin_source.read_text().count("void SpinLock::Unlock() noexcept") == 1
assert "__atomic_exchange_n(&storage, 1, __ATOMIC_SEQ_CST)" in spin_source.read_text()
assert 'target_sources(dynarmic PRIVATE "${EDEN_MAINTAINED_SPIN_LOCK}")' in c
assert 'write_derived("${PORT_BUILD_DIR}/spin_lock_x64.cpp"' not in c
assert not (root/"headless/spin-lock.inc").exists()
print("ENCORE_NATIVE_SPIN_LOCK_SOURCE_PASS")

# Historical CMake IPS/patch-text fixes (eight eden_patch substitutions plus
# the function-body splice) now have one canonical C++ owner. This SHA is
# the exact Git blob calculated from the old generator on the pinned source.
ips_layer = active / "eden/src/core/file_sys/ips_layer.cpp"
check_canonical_git_object(ips_layer, "f6687abf25ef2874c06c2523c530b5ba197e6d45", "IPS")
assert 'set(EDEN_MAINTAINED_IPS_LAYER' in c
assert 'list(APPEND core_sources "${EDEN_MAINTAINED_IPS_LAYER}" "${EDEN_MAINTAINED_PATCH_MANAGER}")' in c
assert 'write_derived("${PORT_BUILD_DIR}/ips_layer.cpp"' not in c
assert 'file(READ "${PROJECT_SOURCE_DIR}/src/core/file_sys/ips_layer.cpp" ips_source)' not in c
assert "set(ips_escape [=[" not in c
print("MAINTAINED_IPS_LAYER_SOURCE_PASS pinned_generator_blob=f6687abf")


# R428 per-layer ASTC scratch is now a canonical, selected C++ source. Its
# Git blob was derived by applying the single historical CMake raw-string
# replacement against the pinned Eden texture utility.
astc_maintained = active / "eden/src/video_core/texture_cache/util.cpp"
# Preserve the complete R428 source except named 3D-layout/policy changes.
import hashlib
astc_previous = astc_maintained.read_text()
# The PS5 native GOB decoder flag was added only to the maintained
# texture-cache upload/readback sites. Revert those two exact blocks before
# replaying the already-qualified R428 ASTC and R312 TIC source hashes.
native_upload = '''            // Guest-physical image uploads must use the channel's native GOB
            // layout, exactly like MaxwellDMA, I2M and the Fermi blitter.
            SwizzleTexture(dst, src, bytes_per_block, num_tiles.width, num_tiles.height,
                           num_tiles.depth, block.height, block.depth
#ifdef PS5_NATIVE
                           , 1, gpu_memory.UsesNativeTiling()
#endif
            );'''
old_upload = '''            SwizzleTexture(dst, src, bytes_per_block, num_tiles.width, num_tiles.height,
                           num_tiles.depth, block.height, block.depth);'''
native_download = '''            UnswizzleTexture(dst, src, 1U << bpp_log2, num_tiles.width, num_tiles.height,
                             num_tiles.depth, block.height, block.depth, stride_alignment
#ifdef PS5_NATIVE
                             , gpu_memory.UsesNativeTiling()
#endif
            );'''
old_download = '''            UnswizzleTexture(dst, src, 1U << bpp_log2, num_tiles.width, num_tiles.height,
                             num_tiles.depth, block.height, block.depth, stride_alignment);'''
assert astc_previous.count(native_upload) == 1
assert astc_previous.count(native_download) == 1
astc_previous = astc_previous.replace(native_upload, old_upload).replace(native_download, old_download)
# This selected translation unit now includes the native-only R312 texture
# descriptor guard. Verify its complete semantics, then reverse *only* this
# reviewed delta before comparing against the pinned R428 ASTC git blob.
# Any other change to the texture owner continues to fail closed.
tic_begin = astc_previous.index("bool IsValidEntry(")
tic_end = astc_previous.index("\nboost::container::small_vector<BufferImageCopy", tic_begin)
tic_active = astc_previous[tic_begin:tic_end]
tic_baseline = (root / "vendor/sources/eden/src/video_core/texture_cache/util.cpp").read_text()
tic_base_start = tic_baseline.index("bool IsValidEntry(")
tic_base_end = tic_baseline.index("\nboost::container::small_vector<BufferImageCopy", tic_base_start)
tic_baseline = tic_baseline[tic_base_start:tic_base_end]
expected_tic_native = '''bool IsValidEntry(const Tegra::MemoryManager& gpu_memory, const TICEntry& config) {
#ifdef PS5_NATIVE
    // The zero TIC format is invalid. Reject it before constructing a
    // fallback RGBA image view (which can sample unrelated guest backing).
    if (config.format == static_cast<Tegra::Texture::TextureFormat>(0)) {
        return false;
    }
#endif
    const GPUVAddr address = config.Address();
    if (address == 0) {
        return false;
    }
    if (address >= (1ULL << 40)) {
        return false;
    }
    if (gpu_memory.GpuToCpuAddress(address).has_value()) {
        return true;
    }
#ifdef PS5_NATIVE
    // The range overload can succeed when only a *later* page is mapped.
    // That is not proof the first page of a non-sparse texture exists.
    if (config.is_sparse == 0) {
        return false;
    }
#endif
    const ImageInfo info{config};
    const size_t guest_size_bytes = CalculateGuestSizeInBytes(info);
    return gpu_memory.GpuToCpuAddress(address, guest_size_bytes).has_value();
}'''
assert tic_active == expected_tic_native + '\n', 'native TIC guard unreviewed drift'
assert astc_previous.count(tic_active) == 1
astc_previous = astc_previous.replace(tic_active, tic_baseline)
astc_layout_edits = [
    ('    u32 output_offset = 0;\n    Common::ScratchBuffer<u8> decode_scratch;\n\n    const Extent2D tile_size = DefaultBlockSize(info.format);', '    if (copies.empty()) {\n        return;\n    }\n    u32 output_offset = 0;\n    Common::ScratchBuffer<u8> decode_scratch;\n\n    // One conversion must use one format policy for all its mip levels.\n    const auto recompression_setting = Settings::values.astc_recompression.GetValue();\n    const bool astc = IsPixelFormatASTC(info.format);\n    const Extent2D tile_size = DefaultBlockSize(info.format);'),
    ('        const auto recompression_setting = Settings::values.astc_recompression.GetValue();\n        const bool astc = IsPixelFormatASTC(info.format);\n\n        if (astc && recompression_setting == Settings::AstcRecompression::Uncompressed) {', '        if (astc && recompression_setting == Settings::AstcRecompression::Uncompressed) {'),
    ('                             copy.image_subresource.num_layers *\n                             BytesPerBlock(PixelFormat::A8B8G8R8_UNORM);', '                             copy.image_extent.depth * copy.image_subresource.num_layers *\n                             BytesPerBlock(PixelFormat::A8B8G8R8_UNORM);'),
    ('                             copy.image_subresource.num_layers *\n                             ConvertedBytesPerBlock(info.format);', '                             copy.image_extent.depth * copy.image_subresource.num_layers *\n                             ConvertedBytesPerBlock(info.format);'),
]
for before, after in reversed(astc_layout_edits):
    assert astc_previous.count(after) == 1, 'texture layout delta drift'
    astc_previous = astc_previous.replace(after, before)
astc_blob = astc_previous.encode()
assert hashlib.sha1(b'blob ' + str(len(astc_blob)).encode() + b'\0' + astc_blob).hexdigest() == '8f393887e88d7e38681fea109074338bba5b26fc', 'unreviewed texture utility drift'
assert 'list(APPEND video_sources "${EDEN_MAINTAINED_TEXTURE_UTIL}")' in c
assert 'set(EDEN_MAINTAINED_TEXTURE_UTIL' in c
assert 'write_derived("${PORT_BUILD_DIR}/texture_cache_util.cpp"' not in c
assert 'file(READ "${PROJECT_SOURCE_DIR}/src/video_core/texture_cache/util.cpp" eden_texture_util)' not in c
assert 'set(eden_astc_decode_old [=[' not in c
print("MAINTAINED_ASTC_TEXTURE_PARITY_PASS R428")


# The host-only GPU header is tracked in Encore too: byte-for-byte
# equivalence to the old CMake fallback (8 queue slots plus stop/join).
host_original = (root / "vendor/sources/eden/src/video_core/gpu_thread.h").read_text()
host_queue_old = "using CommandQueue = Common::SPSCQueue<CommandDataContainer>;"
host_queue_new = "using CommandQueue = Common::SPSCQueue<CommandDataContainer, 8>;"
host_stop_old = "    ~ThreadManager();"
host_stop_new = "    ~ThreadManager();\\n    void Stop() { thread.request_stop(); if (thread.joinable()) thread.join(); }".replace("\\n", "\n")
assert host_original.count(host_queue_old) == host_original.count(host_stop_old) == 1
host_expected = host_original.replace(host_queue_old, host_queue_new).replace(host_stop_old, host_stop_new)
host_canonical = active / "eden/src/video_core/gpu_thread.h"
assert host_canonical.read_text() == host_expected, "Host GPU header parity drift"
assert 'configure_file("${EDEN_MAINTAINED_HOST_GPU_HEADER}"' in c
assert 'write_derived("${PORT_BUILD_DIR}/include/video_core/gpu_thread.h"' not in c
print("MAINTAINED_HOST_GPU_HEADER_PARITY_PASS slots=8 stop_join=1")


# The previous CMake shader cache generator used a pinned source prefix,
# one recovery include and the original namespace tail. Compare the
# directly selected complete source to that exact old textual contract.
shader_pinned = (root / "vendor/sources/eden/src/video_core/shader_environment.cpp").read_text()
shader_begin = shader_pinned.find("void LoadPipelines(")
shader_end = shader_pinned.rfind("} // namespace VideoCommon")
assert shader_begin > 0 and shader_end > shader_begin
shader_prefix = "#include <cstdio>\n#include <new>\n#include <stdexcept>\n#include <system_error>\n"
shader_expected = (shader_prefix + shader_pinned[:shader_begin] +
                   '#include "shader_cache_reader.inc"\n\n' +
                   shader_pinned[shader_end:])
shader_maintained = active / "eden/src/video_core/shader_environment.cpp"
reader_maintained = active / "eden/src/video_core/shader_cache_reader.inc"
# P2.4 NVN mesh-stage admission is additive to the shipping shader cache
# owner. Reverse only the three exact authenticated-graphics additions and
# still require byte-for-byte parity with the generated historical source.
shader_mesh = shader_maintained.read_text()
# Reverse the root-table reader on the audit copy only, preserving the
# prior immutable shader snapshot and bounds receipts byte-for-byte.
if "Invalid or unloaded NVN2 root table word" in shader_mesh:
    for newer, older in (
        ("#include \"video_core/shader_environment.h\"\n#include \"video_core/native_graphics_cbuf_bounds.h\"\n", "#include \"video_core/shader_environment.h\"\n"),
        ("        // NVN2 root tables are register-owned, not GMMU-backed. The native\n        // shader path is synchronous; never bypass the immutable worker snapshot.\n        if (NativeRootTableAlias(cbuf_index, cbuf.enabled)) {\n            const auto word = NativeRootTableWord(maxwell3d->root_tables, cbuf_offset);\n            if (!word) {\n                throw Shader::LogicError(\"Invalid or unloaded NVN2 root table word\");\n            }\n            value = *word;\n        } else {\n            ASSERT(cbuf.enabled);\n            if (cbuf_offset < cbuf.size) {\n                value = gpu_memory->Read<u32>(cbuf.address + cbuf_offset);\n            }\n        }", "        ASSERT(cbuf.enabled);\n        if (cbuf_offset < cbuf.size) {\n            value = gpu_memory->Read<u32>(cbuf.address + cbuf_offset);\n        }"),
    ):
        assert shader_mesh.count(newer) == 1
        shader_mesh = shader_mesh.replace(newer, older, 1)
    raw = shader_mesh.encode()
    assert hashlib.sha1(b"blob " + str(len(raw)).encode() + bytes([0]) + raw).hexdigest() == "ca5f9983ead0eb5df51e7191b506c4498229b447"
# Reverse only the reviewed CBUF bounds guards before checking the exact snapshot owner.
if "Graphics CBUF index out of bounds" in shader_mesh:
    for newer, older in (
        ("        const auto& buffers = maxwell3d->state.shader_stages[stage_index].const_buffers;\n        if (cbuf_index >= buffers.size()) {\n            throw Shader::LogicError(\"Graphics CBUF index out of bounds\");\n        }\n        const auto& cbuf = buffers[cbuf_index];", "        const auto& cbuf{maxwell3d->state.shader_stages[stage_index].const_buffers[cbuf_index]};"),
        ("    if (cbuf_index >= qmd.const_buffer_config.size()) {\n        throw Shader::LogicError(\"Compute CBUF index out of bounds\");\n    }\n    ASSERT(((qmd.const_buffer_enable_mask.Value() >> cbuf_index) & 1) != 0);", "    ASSERT(((qmd.const_buffer_enable_mask.Value() >> cbuf_index) & 1) != 0);"),
    ):
        assert shader_mesh.count(newer) == 1
        shader_mesh = shader_mesh.replace(newer, older, 1)
    raw = shader_mesh.encode()
    assert hashlib.sha1(b"blob " + str(len(raw)).encode() + bytes([0]) + raw).hexdigest() == "2ed48cbbcc9b1c5ee963c78410a6e5caeeafaab1"
# The immutable worker snapshot successor changes this maintained owner again.
# Seal the complete current blob and its worker-isolation witnesses. Older pins
# continue through the detailed reversible historical proof below.
shader_current_bytes = shader_mesh.encode("utf-8")
shader_current_blob = hashlib.sha1(
    b"blob " + str(len(shader_current_bytes)).encode() + bytes([0]) +
    shader_current_bytes
).hexdigest()
if shader_current_blob == "2ed48cbbcc9b1c5ee963c78410a6e5caeeafaab1":
    for witness in (
        "struct ShaderTranslationSnapshotView",
        "parallel shader instruction escaped cached snapshot",
        "parallel shader CBUF read escaped immutable snapshot",
        "shader_translation_snapshot.via_header_index",
        "shader_translation_snapshot.viewport_transform_state",
    ):
        assert witness in shader_mesh, ("immutable shader snapshot witness lost", witness)
    print("ENCORE_IMMUTABLE_SHADER_SNAPSHOT_SOURCE_PASS exact_blob=2ed48cbb "
          "live_maxwell_worker_reads=sealed")
else:
    # FC27 first-use stage translation keeps the immutable shader-environment ABI:
    # reverse ONLY the reviewed worker-safe TIC delta, then replay the existing
    # null-TIC and P2.4 historical proofs byte-for-byte.
    check_canonical_git_object(
        shader_maintained, "253771ae3f57ec04afa4e41ef081f9d730246276",
        "parallel shader TIC environment")
    parallel_tic_reverse = [
        [
    """#ifdef PS5_NATIVE
    namespace {
    // Set only by a shader-translation worker after the GPU owner has flushed the
    // complete TIC pool and while that owner waits for every translation to finish.
    // Thread-local state cannot leak into the GPU thread or another worker job.
    thread_local bool shader_texture_pool_preflushed{};
    }

    void SetShaderTexturePoolPreflushedForThread(bool preflushed) noexcept {
        shader_texture_pool_preflushed = preflushed;
    }
    #endif

    """,
            "",
        ],
        [
    """    Tegra::Texture::TICEntry entry;
    #ifdef PS5_NATIVE
        if (shader_texture_pool_preflushed) {
            // The GPU-owner thread flushed the whole bounded TIC pool before
            // dispatching stage translation and is blocked until this worker ends.
            // Avoid a renderer/cache flush from this worker thread.
            gpu_memory->ReadBlockUnsafe(descriptor_addr, &entry, sizeof(entry));
        } else
    #endif
        {
            gpu_memory->ReadBlock(descriptor_addr, &entry, sizeof(entry));
        }
        NormalizeEmptyTexture(entry);
    """,
    """    Tegra::Texture::TICEntry entry;
        gpu_memory->ReadBlock(descriptor_addr, &entry, sizeof(entry));
        NormalizeEmptyTexture(entry);
    """,
        ],
    ]
    for new, old in parallel_tic_reverse:
        assert shader_mesh.count(new) == 1, "Unexpected parallel TIC shader delta"
        shader_mesh = shader_mesh.replace(new, old, 1)
    parallel_tic_preimage = shader_mesh.encode()
    assert hashlib.sha1(
        b"blob " + str(len(parallel_tic_preimage)).encode() + bytes([0]) +
        parallel_tic_preimage
    ).hexdigest() == "8b4e883aaad5507652e13be211581e4965b7fe89"
    print("ENCORE_PARALLEL_SHADER_TIC_SOURCE_PARITY_PASS historical_source_preserved=1")
    # Null-TIC correction from Lichii #1443. Preserve the frozen historical
    # SHA and exact P2.4 check; reverse only the five reviewed textual deltas.
    if "NULL_TEXTURE_2D_KEY" in shader_mesh:
        null_tic_owner = shader_mesh.encode()
        assert hashlib.sha1(
            b"blob " + str(len(null_tic_owner)).encode() + bytes([0]) + null_tic_owner
        ).hexdigest() == "8b4e883aaad5507652e13be211581e4965b7fe89", (
            "null TIC shader environment predecessor drift")
        null_tic_reverse = [["// Lichii #1443: distinguish an empty TIC from a genuine 1D descriptor.\n// Reserve an impossible guest CBUF index in the existing environment record;\n// the record layout is unchanged and older readers ignore the extra key.\nconstexpr u64 NULL_TEXTURE_2D_KEY = 0xffffffff00000001ULL;\nconstexpr u32 NULL_TEXTURE_2D_VALUE = 1;\n\nstatic void NormalizeEmptyTexture(Tegra::Texture::TICEntry& entry) {\n    if (entry.raw != decltype(entry.raw){}) {\n        return;\n    }\n    entry.format.Assign(Tegra::Texture::TextureFormat::A8B8G8R8);\n    entry.r_type.Assign(Tegra::Texture::ComponentType::UNORM);\n    entry.g_type.Assign(Tegra::Texture::ComponentType::UNORM);\n    entry.b_type.Assign(Tegra::Texture::ComponentType::UNORM);\n    entry.a_type.Assign(Tegra::Texture::ComponentType::UNORM);\n    entry.texture_type.Assign(Tegra::Texture::TextureType::Texture2D);\n    entry.normalized_coords.Assign(1);\n}\n\nstatic void WriteNullTextureMarker(std::ostream& file) {\n    file.write(reinterpret_cast<const char*>(&NULL_TEXTURE_2D_KEY), sizeof(NULL_TEXTURE_2D_KEY))\n        .write(reinterpret_cast<const char*>(&NULL_TEXTURE_2D_VALUE), sizeof(NULL_TEXTURE_2D_VALUE));\n}\n\nstatic void RestoreNullTextureMarker(auto& cbufs, auto& types, auto& formats) {\n    const auto marker = cbufs.find(NULL_TEXTURE_2D_KEY);\n    const bool current = marker != cbufs.end() && marker->second == NULL_TEXTURE_2D_VALUE;\n    if (marker != cbufs.end()) {\n        cbufs.erase(marker);\n    }\n    if (!current) {\n        // Older records cannot distinguish genuine 1D textures from empty TICs.\n        // Omit ambiguous values so the existing missing-value path can rebuild.\n        for (auto it = types.begin(); it != types.end();) {\n            if (it->second == Shader::TextureType::Color1D) {\n                formats.erase(it->first);\n                it = types.erase(it);\n            } else {\n                ++it;\n            }\n        }\n    }\n}\n\n",""],["const u64 num_cbuf_values{static_cast<u64>(cbuf_values.size()) + 1};","const u64 num_cbuf_values{static_cast<u64>(cbuf_values.size())};"],["    WriteNullTextureMarker(file);\n",""],["    NormalizeEmptyTexture(entry);\n",""],["    RestoreNullTextureMarker(cbuf_values, texture_types, texture_pixel_formats);\n",""]]
        for new, old in null_tic_reverse:
            assert shader_mesh.count(new) == 1, "Unexpected null TIC delta"
            shader_mesh = shader_mesh.replace(new, old, 1)
        null_tic_preimage = shader_mesh.encode()
        assert hashlib.sha1(b"blob " + str(len(null_tic_preimage)).encode() + bytes([0]) + null_tic_preimage).hexdigest() == "787cbe84d2a4d587d944f980195932e83979a479"
        print("ENCORE_NULL_TIC_SOURCE_PARITY_PASS historical_source_preserved=1")
    mesh_include = '''#ifdef PS5_NATIVE
    #include "core/hle/service/nvdrv/devices/native_gpu_channel_registry.h"
    #endif
    '''
    assert shader_mesh.count(mesh_include) == 1
    shader_mesh = shader_mesh.replace(mesh_include, '')
    mesh_select = '''#ifdef PS5_NATIVE
        // NVC597 SET_MESH_CONTROL (0x114c) replaces the vertex stage with
        // Task or Mesh. Only a verified native 0xC797 engine may select it.
        const auto& regs = maxwell3d->regs;
        const bool native_mesh =
            Service::Nvidia::Devices::NativeGpuChannelRegistry::Instance()
                .CaptureGraphicsTicket(maxwell3d).has_value() &&
            (regs.reg_array[0x114c / 4] & 1U) != 0;
        const bool has_task = native_mesh &&
            regs.IsShaderConfigEnabled(Maxwell::ShaderType::TessellationInit);
    #else
        constexpr bool native_mesh = false;
        constexpr bool has_task = false;
    #endif
    '''
    assert shader_mesh.count(mesh_select) == 1
    shader_mesh = shader_mesh.replace(mesh_select, '')
    mesh_stage = '''    if (native_mesh &&
            (program == Maxwell::ShaderType::VertexB ||
             program == Maxwell::ShaderType::TessellationInit)) {
            // Physical banks: VertexB=0 (Task or solo Mesh); TCS=1 (Mesh
            // only with Task). No reinterpretation of ordinary NS1 stages.
            stage = program == Maxwell::ShaderType::VertexB && has_task
                        ? Shader::Stage::Task : Shader::Stage::Mesh;
            mesh_registers = {maxwell3d->regs.reg_array[0x1150 / 4],
                              maxwell3d->regs.reg_array[0x1154 / 4],
                              maxwell3d->regs.reg_array[0x1158 / 4]};
            if (stage == Shader::Stage::Mesh &&
                maxwell3d->regs.IsShaderConfigEnabled(Maxwell::ShaderType::Geometry)) {
                // NVC597 uses Geometry only as a per-primitive output map
                // header. Do not compile a phantom geometry shader.
                const auto& geometry = maxwell3d->regs.pipelines[
                    static_cast<std::size_t>(Maxwell::ShaderType::Geometry)];
                const GPUVAddr address =
                    (GPUVAddr{geometry.reserved[0] & 0xffU} << 32) |
                    GPUVAddr{geometry.reserved[1]};
                if (!gpu_memory->IsFullyMappedRange(address, sizeof(mesh_primitive_header))) {
                    throw std::out_of_range("Native mesh primitive-output header unmapped");
                }
                gpu_memory->ReadBlock(address, &mesh_primitive_header,
                                      sizeof(mesh_primitive_header));
            }
        }
    '''
    assert shader_mesh.count(mesh_stage) == 1
    shader_mesh = shader_mesh.replace(mesh_stage, '')
    assert shader_mesh == shader_expected, "Shader cache source differs after exact P2.4 stage normalization"
    print("ENCORE_P24_AUTHENTICATED_SHADER_ENVIRONMENT_PARITY_PASS",
          "mesh_source=versioned native_only=1 ns1_baseline=unchanged")

assert reader_maintained.is_file() and not (root / "headless/shader_cache_reader.inc").exists()
if hashlib.sha1(b"blob " + str(len(reader_maintained.read_bytes())).encode() + bytes([0]) + reader_maintained.read_bytes()).hexdigest() == "4ae7312c2bf0abbd52eefcf2705e6ba2ff410483":
    check_canonical_git_object(reader_maintained, "4ae7312c2bf0abbd52eefcf2705e6ba2ff410483", "shader cache reader OOM successor")
    oom_delta = b'        // Allocation or prewarm admission failure is not evidence of corruption.\n        // Keep every disk record for the next launch; already admitted work is\n        // drained by the loading owner. Do not turn memory pressure into a cold cache.\n        std::fputs("[Eden Encore] shader cache: allocation failed; file preserved\\n", stderr);\n        return;\n'
    raw = reader_maintained.read_bytes()
    assert raw.count(oom_delta) == 1
    raw = raw.replace(oom_delta, b"", 1)
    assert hashlib.sha1(b"blob " + str(len(raw)).encode() + bytes([0]) + raw).hexdigest() == "5d652ca5cd6d8ec919c04902a18d87247673e523"
else:
    check_canonical_git_object(reader_maintained, "5d652ca5cd6d8ec919c04902a18d87247673e523", "shader cache reader")
assert 'list(APPEND video_sources "${EDEN_MAINTAINED_SHADER_ENVIRONMENT}")' in c
assert 'write_derived("${PORT_BUILD_DIR}/shader_environment.cpp"' not in c
print("ENCORE_SHADER_CACHE_SOURCE_PARITY_PASS", "source and reader canonical")


# The selected BSD source equals all five previous CMake instrumentation
# replacements on top of the immutable shipping backport, modulo the
# equivalent quoted header resolved through core's headless include path.
bsd_shipping = (active / "eden/src/core/hle/service/sockets/bsd.cpp").read_text()
bsd_expected = '#include "network_audit.h"\n' + bsd_shipping
bsd_replacements = [["    const Errno result = Translate(file_descriptors[fd]->socket->Connect(Translate(addr_in)));","    const Errno result = Translate(file_descriptors[fd]->socket->Connect(Translate(addr_in)));\n    if ((result == Errno::SUCCESS || result == Errno::ISCONN) && eden_network_audit_active()) {\n        const auto peer = Translate(addr_in);\n        const std::string host = Network::IPv4AddressToString(peer.ip) + \":\" + std::to_string(peer.portno);\n        eden_network_audit_event(\"guest\", \"connect\", host.c_str(), 0, 0);\n    }"],["    return Translate(file_descriptors[fd]->socket->Send(message, flags));","    const auto send_result = Translate(file_descriptors[fd]->socket->Send(message, flags));\n    if (send_result.first > 0 && eden_network_audit_active()) {\n        const std::string descriptor = \"fd:\" + std::to_string(fd);\n        eden_network_audit_event(\"guest\", \"tx\", descriptor.c_str(), send_result.first, 0);\n    }\n    return send_result;"],["    return Translate(file_descriptors[fd]->socket->SendTo(flags, message, p_addr_in));","    const auto sent = Translate(file_descriptors[fd]->socket->SendTo(flags, message, p_addr_in));\n    if (sent.first > 0 && eden_network_audit_active()) {\n        const std::string target = p_addr_in ? Network::IPv4AddressToString(p_addr_in->ip) + \":\" + std::to_string(p_addr_in->portno) : \"fd:\" + std::to_string(fd);\n        eden_network_audit_event(\"guest\", \"tx\", target.c_str(), sent.first, 0);\n    }\n    return sent;"],["    const auto [ret, bsd_errno] = Translate(descriptor.socket->Recv(flags, message));","    const auto [ret, bsd_errno] = Translate(descriptor.socket->Recv(flags, message));\n    if (ret > 0 && eden_network_audit_active()) {\n        const std::string descriptor = \"fd:\" + std::to_string(fd);\n        eden_network_audit_event(\"guest\", \"rx\", descriptor.c_str(), ret, 0);\n    }"],["    const auto [ret, bsd_errno] = Translate(descriptor.socket->RecvFrom(flags, message, p_addr_in));","    const auto [ret, bsd_errno] = Translate(descriptor.socket->RecvFrom(flags, message, p_addr_in));\n    if (ret > 0 && eden_network_audit_active()) {\n        const std::string target = p_addr_in ? Network::IPv4AddressToString(p_addr_in->ip) + \":\" + std::to_string(p_addr_in->portno) : \"fd:\" + std::to_string(fd);\n        eden_network_audit_event(\"guest\", \"rx\", target.c_str(), ret, 0);\n    }"]]
for i, (needle, replacement) in enumerate(bsd_replacements):
    assert bsd_expected.count(needle) == 1, ("shipping guest BSD anchor changed", i)
    bsd_expected = bsd_expected.replace(needle, replacement)
# Lichii NX2 added explicit BSD/bsd:cfg method-table entries without
# changing real socket connect/send/receive paths. Seal the complete revised
# owner to its reviewed Git blob, while preserving the original five-rewrite
# audit as an independently computed predecessor checksum.
bsd_shipping_owner = (active / "eden/src/core/hle/service/sockets/bsd.cpp").read_text()
bsd_shipping_bytes = bsd_shipping_owner.encode("utf-8")
bsd_shipping_sha = hashlib.sha1(
    b"blob " + str(len(bsd_shipping_bytes)).encode() + b"\0" + bsd_shipping_bytes
).hexdigest()
if bsd_shipping_sha == "ed93f589cc98e3d00d85eb50662073b132ba3ca3":
    bsd_predecessor_bytes = bsd_expected.encode("utf-8")
    assert hashlib.sha1(
        b"blob " + str(len(bsd_predecessor_bytes)).encode() + b"\0" + bsd_predecessor_bytes
    ).hexdigest() == "95d02fde586d5d08dc797223cd72ee5cc1668b96"
    for bsd_contract in (
        '{36, &BSD_USA::RegisterClient, "RegisterClientSwitch2"}',
        '{41, &BSD_USA::StubReplyEvent, "Unknown41"}',
        '{44, &BSD_USA::StubReplyZeroed, "Unknown44"}',
        '{100, &BSDCFG::StubReplyZeroed, "Unknown100"}',
        '{104, &BSDCFG::StubReplyZeroed, "Unknown104"}',
    ):
        assert bsd_contract in bsd_shipping_owner, bsd_contract
else:
    assert bsd_shipping_owner == bsd_expected, (
        "audited guest BSD no longer matches the old CMake transformation")
assert 'list(APPEND core_sources "${EDEN_MAINTAINED_GUEST_BSD}")' in c
assert 'write_derived("${PORT_BUILD_DIR}/audited_guest_bsd.cpp"' not in c
assert 'file(READ "${PROJECT_SOURCE_DIR}/src/core/hle/service/sockets/bsd.cpp" audited_bsd)' not in c
assert 'target_include_directories(core PRIVATE "${EDEN_PORT_DIR}")' in c
print("MAINTAINED_GUEST_BSD_PARITY_PASS rewrites=5 shipping_backport=preserved")


# Guest DNS is a complete maintained source selected directly from the
# canonical Eden owner. Domain policy data lives in the engine-owned packaged
# network-hosts.txt and is evaluated through the shared matcher.
dns_selected = (active / "eden/src/core/hle/service/sockets/sfdnsres.cpp").read_text()
assert "static const constexpr std::array blockedDomains" not in dns_selected
assert "IsBlockedHost(" not in dns_selected
assert dns_selected.count("eden_network_host_blocked(host.c_str())") == 2
assert '#include "network_domain_rules.h"' in dns_selected
assert '#include "network_audit.h"' in dns_selected
assert 'list(APPEND core_sources "${EDEN_MAINTAINED_GUEST_DNS}")' in c
assert 'write_derived("${PORT_BUILD_DIR}/audited_guest_dns.cpp"' not in c
assert 'file(READ "${PROJECT_SOURCE_DIR}/src/core/hle/service/sockets/sfdnsres.cpp" audited_dns)' not in c
print("MAINTAINED_GUEST_DNS_SOURCE_PARITY_PASS shared_policy=1 static_blocker=0")

# Exact parity of the four former CMake C++ span-constructor fixes.
# Production only copies the complete versioned nvdrv header.
ioctl_pinned = (root / "vendor/sources/eden/src/core/hle/service/nvdrv/devices/ioctl_serialization.h").read_text()
ioctl_pairs = [["(fixed, inl_out,","(fixed, std::span<InlOutVarArg>{inl_out.data(), inl_out.size()},"],["(var, std::forward","(std::span<VarArg>{var.data(), var.size()}, std::forward"],["(fixed, var,","(fixed, std::span<VarArg>{var.data(), var.size()},"],["(fixed, inl_in,","(fixed, std::span<InlInVarArg>{inl_in.data(), inl_in.size()},"]]
ioctl_expected = ioctl_pinned
for before, after in ioctl_pairs:
    assert ioctl_expected.count(before) == 1, ("ioctl header baseline drift", before)
    ioctl_expected = ioctl_expected.replace(before, after)
ioctl_active = active / "eden/src/core/hle/service/nvdrv/devices/ioctl_serialization.h"
ioctl_active_bytes = ioctl_active.read_bytes()
ioctl_active_text = ioctl_active_bytes.decode()
# Preserve all four historical span-conversion semantics, then seal the
# reviewed Lichii/upstream small-buffer successor byte-for-byte.
for _before, _after in ioctl_pairs:
    assert _after in ioctl_active_text, ("maintained ioctl lost span conversion", _after)
ioctl_blob = hashlib.sha1(
    b"blob " + str(len(ioctl_active_bytes)).encode() + b"\0" + ioctl_active_bytes
).hexdigest()
assert ioctl_blob == "fb508e19110012589de3032fe257236032f098e4", (
    "maintained ioctl optimized successor drift", ioctl_blob)
for token in (
    "using IoctlInputBuffer = std::conditional_t<",
    "boost::container::small_vector<T, Capacity>",
    "size_t InputCapacity = 0",
    "var_args.resize(num_var_args, boost::container::default_init)",
    "inl_in_var_args.resize(num_inl_in_var_args, boost::container::default_init)",
):
    assert token in ioctl_active_text, ("maintained ioctl GPFIFO optimization missing", token)
assert 'configure_file("${EDEN_MAINTAINED_IOCTL}"' in c
assert 'target_include_directories(core BEFORE PRIVATE "${PORT_BUILD_DIR}/include")' in c
assert 'write_derived("${PORT_BUILD_DIR}/include/${ioctl_header}"' not in c
assert 'file(READ "${PROJECT_SOURCE_DIR}/src/${ioctl_header}" ioctl_source)' not in c
print("ENCORE_MAINTAINED_NVDRV_IOCTL_PARITY_PASS replacements=4 gpfifo_inline=512")

# Keep the generator inventory synchronized with every future source migration.
# It catalogs CMake invocations, not physical output files from variable loops.
import re
inventory = (root / "docs/EDEN_OVERRIDE_MIGRATION_INVENTORY.md").read_text()
# Do not hide active non-CMake source transforms behind the CMake-only
# generator counter. The matching inventory names real build entrypoints,
# historical replayers and independent source-equivalence oracles.
assert "## Overrides et générateurs hors CMake principal" in inventory
for relative in (
    "tools/prepare-build.sh", "tools/install-vendored-eden-backports.py",
    "tools/install-vendored-eden-build-flags.py",
    "tools/install-vendored-surface-lifecycle.py",
    "tools/install-vendored-radv.py", "tools/install-active-core-backports.py",
    "tools/apply-eden-backports.sh", "tools/prepare-vulkan-port.py",
    "tools/patch-radv-wsi.py", "tools/sync-encore-overrides.py",
    "tools/sync-glyph-overrides.py", "tools/launcher/strings.py",
    "tools/build-headless-host.sh", "tools/build-opengl-sdk.sh",
    "tools/build-headless-native.sh", "tools/materialize-openssl-cert.py",
    "tools/build-radv-dependencies.sh", "tools/radv-active-inputs.py",
):
    assert (root / relative).is_file(), ("untracked script entrypoint", relative)
    assert "`" + relative + "`" in inventory, ("script override not catalogued", relative)
staging = (root / "tools/prepare-build.sh").read_text()
# Eden preparation is now a pure materialization of the source-complete active
# tree.  Legacy installers below remain independent provenance/replay oracles;
# none may mutate the production scratch source after the copy.
for marker in (
    'active_eden="$root/vendor/encore-active/eden"',
    'cp -a "$active_eden/." "$eden/"',
    'tools/check-encore-active-eden-source-closure.py --staged "$eden"',
):
    assert marker in staging, marker
for obsolete in (
    'install-active-core-backports.py "$eden"',
    'install-vendored-eden-backports.py --repair-owned-cache "$eden"',
    'install-vendored-eden-build-flags.py "$eden"',
    'install-vendored-surface-lifecycle.py "$eden"',
    'install-eden-header-hygiene.py "$eden"',
    'stage-ps5-graphics-enums.py "$eden"',
):
    assert obsolete not in staging, ("legacy Eden scratch mutator still shipping", obsolete)

active_core_installer = (root / "tools/install-active-core-backports.py").read_text()
assert 'ACTIVE = ROOT / "vendor/encore-active/eden"' in active_core_installer
assert "shutil.copyfile(maintained, tmp)" in active_core_installer
assert "maintained_bytes != new:" in active_core_installer
assert "maintained_bytes.replace(header, b\"\").replace(" in active_core_installer
assert "guest_counter, original_counter) != new" in active_core_installer
assert "N76 modified unrelated native A64 source" in active_core_installer
cache_installer = (root / "tools/install-vendored-eden-backports.py").read_text()
assert 'def is_owned_cached_source(destination:Path)->bool:' in cache_installer
assert 'if current!=contract[\'upstream\'] and (' in cache_installer
assert 'saved_stale.get(rel)!=current' in cache_installer
assert 'EDEN_STALE_SOURCE_PRESERVED' in cache_installer
assert 'python3 -B tools/check-vendored-eden-cache-rebase-host.py' in (
    root / ".github/workflows/encore-core-preflight.yml").read_text()
assert 'tools/prepare-vulkan-port.py' not in vulkan
radv_legacy = (root / "tools/patch-radv-wsi.py").read_text()
assert "if not oracle:" in radv_legacy and "Legacy RADV source rewrite disabled" in radv_legacy
assert 'patch-radv-wsi.py --check' in staging
native_builder = (root / "tools/build-headless-native.sh").read_text()
assert 'tools/materialize-openssl-cert.py' in native_builder
radv_builder = (root / "tools/build-radv-dependencies.sh").read_text()
assert "current.write_text(derived)" in radv_builder
assert "trap restore_cross_ini EXIT" in radv_builder
assert 'tools/install-vendored-radv.py' in radv_builder

# Maxwell3D is now a production NS1/NS2 owner, not a DEV-generated fork.
# Keep sources/ immutable and require one active header/TU pair selected by CMake.
maxwell_pinned = (sources / "eden/src/video_core/engines/maxwell_3d.cpp").read_text()
maxwell_active = (active / "eden/src/video_core/engines/maxwell_3d.cpp").read_text()
maxwell_header = (active / "eden/src/video_core/engines/maxwell_3d.h").read_text()
for forbidden in ('#include "performance.h"', "::Eden::Performance::CountCondition"):
    assert forbidden not in maxwell_active, forbidden
for marker in (
    "if (bind_data.shader_slot >= Regs::MaxConstBuffers)",
    "case RootTables::SelectMethod:",
    "case RootTables::LoadMethod:",
    "root_tables.tables[root_tables.selected][root_tables.offset / sizeof(u32)] = argument;",
):
    assert marker in maxwell_active, marker
for marker in (
    "struct RootTables {",
    "static constexpr u32 SelectMethod = 0x504 / sizeof(u32);",
    "static constexpr u32 LoadMethod = 0x508 / sizeof(u32);",
    "std::array<std::array<u32, 64>, 8> tables{};",
):
    assert marker in maxwell_header, marker
assert "RootTables" not in (sources / "eden/src/video_core/engines/maxwell_3d.h").read_text()
for marker in (
    'set(EDEN_NS2_MAXWELL3D_SOURCE',
    'set(EDEN_NS2_MAXWELL3D_HEADER',
    'set(EDEN_NS2_POSITION_PASS_SOURCE',
    'list(FIND eden_ns2_maxwell_sources',
    'list(REMOVE_ITEM eden_ns2_maxwell_sources "engines/maxwell_3d.cpp")',
    'list(APPEND eden_ns2_maxwell_sources "${EDEN_NS2_MAXWELL3D_SOURCE}")',
    'list(REMOVE_ITEM eden_ns2_position_sources "ir_opt/position_pass.cpp")',
    'list(APPEND eden_ns2_position_sources "${EDEN_NS2_POSITION_PASS_SOURCE}")',
):
    assert marker in c, marker
assert 'write_derived("${PORT_BUILD_DIR}/maxwell_3d.cpp"' not in c
print("VENDOR_MAINTAINED_MAXWELL_ROOT_TABLE_OWNER_PASS: active_header=1 active_tu=1 dev_instrumentation=0")

# Native RADV startup: previously generated from the pinned boilerplate,
# with one ps5_fp_ieee call before C++ static initializers.
radv_crt_original = (sources / "boilerplate/tooling/native/app_crt.cpp").read_text()
radv_old = 'extern "C" void _init()\n{'
radv_new = 'extern "C" void ps5_fp_ieee();\nextern "C" void _init()\n{\n    ps5_fp_ieee();'
assert radv_crt_original.count(radv_old) == 1
assert (active / "eden/tooling/native/app_crt_radv.cpp").read_text() == radv_crt_original.replace(radv_old, radv_new)
assert 'set(eden_app_crt "${EDEN_MAINTAINED_RADV_CRT}")' in c
assert 'write_derived("${eden_app_crt}"' not in c
print("VENDOR_MAINTAINED_RADV_CRT_PARITY_PASS: pinned startup and native-only variant")

# R437: the native BufferCache is a tracked header, never reassembled by CMake.
r437_rel = "eden/src/video_core/buffer_cache/buffer_cache.h"
r437_back = (active / "eden/src/video_core/buffer_cache/buffer_cache.h").read_text()
r437_before = ("    const auto size = buffer.SizeBytes();\n    if (insert) {\n"
                "        total_used_memory += Common::AlignUp(size, 1024);")
r437_after = ("    const auto size = buffer.SizeBytes();\n    if (insert) {\n"
               "        ::Eden::BufferPages::Mark(buffer.CpuAddr(), size);\n"
               "        total_used_memory += Common::AlignUp(size, 1024);")
assert r437_back.count(r437_before) == 1
r437_expected = '#include "buffer_pages.h"\n' + r437_back.replace(r437_before, r437_after)
# Preserve the native DMA copy span guard when reconstructing the maintained
# BufferCache header. FindBuffer/SynchronizeBuffer narrow their spans to u32.
copy_before = ("bool BufferCache<P>::DMACopy(GPUVAddr src_address, GPUVAddr dest_address, u64 amount) {\n"
               "    const std::optional<DAddr> cpu_src_address = gpu_memory->GpuToCpuAddress(src_address);")
copy_after = ("bool BufferCache<P>::DMACopy(GPUVAddr src_address, GPUVAddr dest_address, u64 amount) {\n"
              "    // FindBuffer and SynchronizeBuffer accept u32 byte spans. Never truncate\n"
              "    // a wider DMA request: the caller can take its ordinary software path.\n"
              "    // Reject empty copies before dirty-range bookkeeping as well.\n"
              "    if (amount == 0 || amount > static_cast<u64>(~u32{0})) {\n"
              "        return false;\n"
              "    }\n"
              "    const std::optional<DAddr> cpu_src_address = gpu_memory->GpuToCpuAddress(src_address);")
assert r437_expected.count(copy_before) == 1
r437_expected = r437_expected.replace(copy_before, copy_after)
# Vulkan VUID-00117: the production DMA copy cannot submit overlapping
# device-physical spans even if its GPU virtual addresses are different.
overlap_anchor = "    const bool source_dirty = IsRegionRegistered(*cpu_src_address, amount);"
overlap_guard = "    // vkCmdCopyBuffer forbids overlapping source and destination DEVICE\n    // memory (VUID-vkCmdCopyBuffer-pRegions-00117). Distinct GMMU virtual\n    // addresses can alias one physical allocation, and different VkBuffer\n    // handles do not make those overlapping memory accesses legal.\n    // Reject BEFORE dirty-range bookkeeping, ClearDownload, or GPU commands:\n    // MaxwellDMA will read the authoritative source and snapshot the alias.\n    // Compare distances rather than forming a potentially overflowing end.\n    const DAddr source = *cpu_src_address;\n    const DAddr destination = *cpu_dest_address;\n    if ((source <= destination && destination - source < amount) ||\n        (destination < source && source - destination < amount)) {\n        return false;\n    }\n"
assert r437_expected.count(overlap_anchor) == 1
r437_expected = r437_expected.replace(overlap_anchor, overlap_guard + overlap_anchor)

clear_start = r437_expected.index('bool BufferCache<P>::DMAClear(')
clear_end = r437_expected.index('\ntemplate <class P>', clear_start)
clear_body = r437_expected[clear_start:clear_end]
clear_old = '    const bool dest_dirty = IsRegionRegistered(*cpu_dst_address, amount);'
assert clear_body.count(clear_old) == 1
clear_body = clear_body.replace('    const size_t size = amount * sizeof(u32);\n', '').replace(
    clear_old, '    // FindBuffer accepts a u32 byte span; never truncate or issue an empty fill.\n'
    '    if (amount == 0 || amount > static_cast<u64>(~u32{0}) / sizeof(u32)) {\n'
    '        return false;\n'
    '    }\n'
    '    // The DMA amount counts u32 values; registration is measured in bytes.\n'
    '    const size_t size = amount * sizeof(u32);\n'
    '    const bool dest_dirty = IsRegionRegistered(*cpu_dst_address, size);')
r437_expected = r437_expected[:clear_start] + clear_body + r437_expected[clear_end:]
# Native-only buffer registration fix: a non-overlapping owner in the
# first partial page must not hide another owner on a subsequent page.
region_before = "bool BufferCache<P>::IsRegionRegistered(DAddr addr, size_t size) {\n    const DAddr end_addr = addr + size;"
region_after = "bool BufferCache<P>::IsRegionRegistered(DAddr addr, size_t size) {\n    // An empty CPU write does not overlap any registered cache buffer.\n    if (size == 0) {\n        return false;\n    }\n    // The page_table has exactly 16 GiB of guest-physical address space.\n    // Reject unrepresentable/overflowing spans before addr + size or page_table[].\n    constexpr DAddr kTableAddressLimit = DAddr{1} << 34;\n    if (addr >= kTableAddressLimit || size > kTableAddressLimit - addr) {\n        return false;\n    }\n    const DAddr end_addr = addr + size;"
region_skip_before = "        if (buf_start_addr < end_addr && addr < buf_end_addr) {\n            return true;\n        }\n        page = Common::DivCeil(end_addr, CACHING_PAGESIZE);"
region_skip_after = "        if (buf_start_addr < end_addr && addr < buf_end_addr) {\n            return true;\n        }\n        // The first page can contain a buffer ending before addr. A later\n        // page may belong to another registered buffer intersecting the span.\n        // Do not skip all remaining pages after one non-overlapping owner.\n        ++page;"
assert r437_expected.count(region_before) == r437_expected.count(region_skip_before) == 1
r437_expected = r437_expected.replace(region_before, region_after).replace(
    region_skip_before, region_skip_after)
# Native-only zero-tick GPU fence fast path: the scheduler cannot wait
# for tick zero, and the shipping backport remains byte-for-byte pinned.
zero_tick_before = "        const u64 buffer_tick = buffer.getWriteTick();\n        if (!runtime.IsFree(buffer_tick)) {\n            runtime.Wait(buffer_tick);\n        }"
zero_tick_after = "        const u64 buffer_tick = buffer.getWriteTick();\n        // New and never-GPU-written buffers have a zero fence tick.\n        // Scheduler::Wait(0) cannot wait; skip its IsFree semaphore probe.\n        if (buffer_tick != 0 && !runtime.IsFree(buffer_tick)) {\n            runtime.Wait(buffer_tick);\n        }"
assert r437_expected.count(zero_tick_before) == 1
r437_expected = r437_expected.replace(zero_tick_before, zero_tick_after)
# Native-only unmapped uniform CBUF guard. A missing GPU-to-CPU
# translation must clear the previous slot binding without optional UB.
unmapped_uniform_before = "    const std::optional<DAddr> device_addr = gpu_memory->GpuToCpuAddress(gpu_addr);\n    const Binding binding{\n        .device_addr = *device_addr,\n        .size = size,\n        .buffer_id = BufferId{},\n    };"
unmapped_uniform_after = "    const std::optional<DAddr> device_addr = gpu_memory->GpuToCpuAddress(gpu_addr);\n    if (!device_addr) {\n        // An unmapped cbuf is not a valid CPU-backed GPU buffer. Retire any\n        // previous slot binding instead of dereferencing an empty optional.\n        channel_state->uniform_buffers[stage][index] = NULL_BINDING;\n        return;\n    }\n    const Binding binding{\n        .device_addr = *device_addr,\n        .size = size,\n        .buffer_id = BufferId{},\n    };"
assert r437_expected.count(unmapped_uniform_before) == 1
r437_expected = r437_expected.replace(unmapped_uniform_before, unmapped_uniform_after)
# Native-only table-capacity guard ported from Lichii nx2. The span must
# remain in-range as well as its first page; keep pinned backports immutable.
find_page_before = ("BufferId BufferCache<P>::FindBuffer(DAddr device_addr, u32 size, bool sparse_compatible) {\n"
                    "    if (device_addr == 0) {\n        return NULL_BUFFER_ID;\n    }\n"
                    "    const u64 page = device_addr >> CACHING_PAGEBITS;\n")
find_page_after = ("BufferId BufferCache<P>::FindBuffer(DAddr device_addr, u32 size, bool sparse_compatible) {\n"
                   "    // An unmapped/invalid guest-physical address must never index outside\n"
                   "    // the fixed 16 GiB page table. Keep this guard before any buffer lookup.\n"
                   "    const u64 page = device_addr >> CACHING_PAGEBITS;\n"
                   "    if (device_addr == 0 || page >= page_table.size() ||\n"
                   "        size > (u64{page_table.size()} << CACHING_PAGEBITS) - device_addr) {\n"
                   "        return NULL_BUFFER_ID;\n    }\n")
assert r437_expected.count(find_page_before) == 1
r437_expected = r437_expected.replace(find_page_before, find_page_after)
# Native-only vertex buffer extent hardening: never truncate a 64-bit
# guest GPU range to u32 before checking the exclusive-end bounds.
vertex_extent_old = "    const u32 address_size = static_cast<u32>(gpu_addr_end - gpu_addr_begin);\n    u32 size = address_size; // TODO: Analyze stride and number of vertices"
vertex_extent_new = "    // GPU addresses are 64-bit. Truncating the range before validation\n    // could turn a valid >=4 GiB vertex span into zero or a tiny buffer.\n    const u64 address_size =\n        gpu_addr_end > gpu_addr_begin ? gpu_addr_end - gpu_addr_begin : 0;\n    u32 size = static_cast<u32>((std::min)(address_size, static_cast<u64>(~u32{0})));"
vertex_clip_old = "    if (!gpu_memory->IsWithinGPUAddressRange(gpu_addr_end) || size >= 64_MiB) {\n        size = static_cast<u32>(gpu_memory->MaxContinuousRange(gpu_addr_begin, size));\n    }\n    const BufferId buffer_id = FindBuffer(*device_addr, size, false);"
vertex_clip_new = "    if (!gpu_memory->IsWithinGPUAddressRange(gpu_addr_end) || size >= 64_MiB) {\n        size = static_cast<u32>(gpu_memory->MaxContinuousRange(gpu_addr_begin, size));\n        if (size == 0) {\n            // No mapped contiguous data: never create a zero-byte vertex\n            // buffer or retain the previous draw's vertex binding.\n            channel_state->vertex_buffers[index] = NULL_BINDING;\n            UpdateVertexBufferSlot(index, NULL_BINDING);\n            return;\n        }\n    }\n    const BufferId buffer_id = FindBuffer(*device_addr, size, false);"
assert r437_expected.count(vertex_extent_old) == r437_expected.count(vertex_clip_old) == 1
r437_expected = r437_expected.replace(vertex_extent_old, vertex_extent_new).replace(vertex_clip_old, vertex_clip_new)
# Native-only index buffer extent hardening: detect 64-bit GPU limits and
# 32-bit index arithmetic overflow before converting to FindBuffer(u32).
index_before = "    const u32 address_size = static_cast<u32>(gpu_addr_end - gpu_addr_begin);\n    const u32 draw_size = (index_buffer_ref.count + index_buffer_ref.first) * u32(index_buffer_ref.FormatSizeInBytes());\n    const u32 size = (std::min)(address_size, draw_size);"
index_after = "    // Both the GPU range and (first + count) * format size can exceed\n    // 32 bits. Compare their full widths before bounding FindBuffer(u32).\n    const u64 address_size =\n        gpu_addr_end > gpu_addr_begin ? gpu_addr_end - gpu_addr_begin : 0;\n    const u64 index_count =\n        static_cast<u64>(index_buffer_ref.count) + index_buffer_ref.first;\n    const u64 draw_size = index_count * index_buffer_ref.FormatSizeInBytes();\n    const u32 size = static_cast<u32>((std::min)(\n        (std::min)(address_size, draw_size), static_cast<u64>(~u32{0})));"
assert r437_expected.count(index_before) == 1
r437_expected = r437_expected.replace(index_before, index_after)
# Native-only indirect draw extent validation; preserve source replay.
indirect_before = "    const auto update = [this](GPUVAddr gpu_addr, size_t size, Binding& binding) {\n        const std::optional<DAddr> device_addr = gpu_memory->GpuToCpuAddress(gpu_addr);"
indirect_after = "    const auto update = [this](GPUVAddr gpu_addr, size_t size, Binding& binding) {\n        // The binding and FindBuffer accept u32 bytes. An empty or wider\n        // indirect command range must not wrap into a valid-looking buffer.\n        if (size == 0 || size > static_cast<size_t>(~u32{0})) {\n            binding = NULL_BINDING;\n            return;\n        }\n        const std::optional<DAddr> device_addr = gpu_memory->GpuToCpuAddress(gpu_addr);"
assert r437_expected.count(indirect_before) == 1
r437_expected = r437_expected.replace(indirect_before, indirect_after)
# Reject null guest indirect bindings end-to-end: no null-buffer touch or Vulkan submit.
indirect_null_before_0 = "    const auto bind_buffer = [this](const Binding& binding) {\n        Buffer& buffer = slot_buffers[binding.buffer_id];"
indirect_null_after_0 = "    const auto bind_buffer = [this](const Binding& binding) {\n        // An unmapped or rejected guest indirect draw has no real VkBuffer.\n        // Never touch or synchronize the null sentinel as if it were live.\n        if (binding.buffer_id == NULL_BUFFER_ID || binding.size == 0) {\n            return;\n        }\n        Buffer& buffer = slot_buffers[binding.buffer_id];"
assert r437_expected.count(indirect_null_before_0) == 1
r437_expected = r437_expected.replace(indirect_null_before_0, indirect_null_after_0)
indirect_null_before_1 = "std::pair<typename BufferCache<P>::Buffer*, u32> BufferCache<P>::GetDrawIndirectCount() {\n    auto& buffer = slot_buffers[channel_state->count_buffer_binding.buffer_id];\n    return std::make_pair(&buffer, buffer.Offset(channel_state->count_buffer_binding.device_addr));\n}"
indirect_null_after_1 = "std::pair<typename BufferCache<P>::Buffer*, u32> BufferCache<P>::GetDrawIndirectCount() {\n    const Binding& binding = channel_state->count_buffer_binding;\n    if (binding.buffer_id == NULL_BUFFER_ID || binding.size == 0) {\n        return {nullptr, 0};\n    }\n    auto& buffer = slot_buffers[binding.buffer_id];\n    return std::make_pair(&buffer, buffer.Offset(binding.device_addr));\n}"
assert r437_expected.count(indirect_null_before_1) == 1
r437_expected = r437_expected.replace(indirect_null_before_1, indirect_null_after_1)
indirect_null_before_2 = "std::pair<typename BufferCache<P>::Buffer*, u32> BufferCache<P>::GetDrawIndirectBuffer() {\n    auto& buffer = slot_buffers[channel_state->indirect_buffer_binding.buffer_id];\n    return std::make_pair(&buffer,\n                          buffer.Offset(channel_state->indirect_buffer_binding.device_addr));\n}"
indirect_null_after_2 = "std::pair<typename BufferCache<P>::Buffer*, u32> BufferCache<P>::GetDrawIndirectBuffer() {\n    const Binding& binding = channel_state->indirect_buffer_binding;\n    if (binding.buffer_id == NULL_BUFFER_ID || binding.size == 0) {\n        return {nullptr, 0};\n    }\n    auto& buffer = slot_buffers[binding.buffer_id];\n    return std::make_pair(&buffer, buffer.Offset(binding.device_addr));\n}"
assert r437_expected.count(indirect_null_before_2) == 1
r437_expected = r437_expected.replace(indirect_null_before_2, indirect_null_after_2)
# Reject oversized native graphics SSBO/TBO slots before masks or table access.
graphics_slot_before_0 = "bool BufferCache<P>::BindGraphicsStorageBuffer(size_t stage, size_t ssbo_index, u32 cbuf_index,\n                                               u32 cbuf_offset, bool is_written) {\n    const bool already_enabled ="
graphics_slot_after_0 = "bool BufferCache<P>::BindGraphicsStorageBuffer(size_t stage, size_t ssbo_index, u32 cbuf_index,\n                                               u32 cbuf_offset, bool is_written) {\n    // Reject excess shader slots before shifting a u32 mask or indexing the\n    // per-stage storage array. Compute bindings already enforce this limit.\n    if (stage >= NUM_STAGES || ssbo_index >= NUM_STORAGE_BUFFERS) [[unlikely]] {\n        LOG_ERROR(HW_GPU, \"Graphics storage buffer stage={} index={} exceeds supported slots\",\n                  stage, ssbo_index);\n        return false;\n    }\n    const bool already_enabled ="
assert r437_expected.count(graphics_slot_before_0) == 1
r437_expected = r437_expected.replace(graphics_slot_before_0, graphics_slot_after_0)
graphics_slot_before_1 = "void BufferCache<P>::BindGraphicsTextureBuffer(size_t stage, size_t tbo_index, GPUVAddr gpu_addr,\n                                               u32 size, PixelFormat format, bool is_written,\n                                               bool is_image) {\n    channel_state->enabled_texture_buffers[stage] |="
graphics_slot_after_1 = "void BufferCache<P>::BindGraphicsTextureBuffer(size_t stage, size_t tbo_index, GPUVAddr gpu_addr,\n                                               u32 size, PixelFormat format, bool is_written,\n                                               bool is_image) {\n    // A malformed descriptor array must not shift by >=32 or overwrite an\n    // adjacent stage's texture binding. Compute already guards its slots.\n    if (stage >= NUM_STAGES || tbo_index >= NUM_TEXTURE_BUFFERS) [[unlikely]] {\n        LOG_ERROR(HW_GPU, \"Graphics texture buffer stage={} index={} exceeds supported slots\",\n                  stage, tbo_index);\n        return;\n    }\n    channel_state->enabled_texture_buffers[stage] |="
assert r437_expected.count(graphics_slot_before_1) == 1
r437_expected = r437_expected.replace(graphics_slot_before_1, graphics_slot_after_1)
# Maintain bounded graphics and compute SSBO CBUF indices in the selected source.
ssbo_cbuf_before_0 = "    if (stage >= NUM_STAGES || ssbo_index >= NUM_STORAGE_BUFFERS) [[unlikely]] {\n        LOG_ERROR(HW_GPU, \"Graphics storage buffer stage={} index={} exceeds supported slots\",\n                  stage, ssbo_index);"
ssbo_cbuf_after_0 = "    if (stage >= NUM_STAGES || ssbo_index >= NUM_STORAGE_BUFFERS ||\n        cbuf_index >= maxwell3d->state.shader_stages[stage].const_buffers.size()) [[unlikely]] {\n        LOG_ERROR(HW_GPU, \"Graphics SSBO stage={} slot={} cbuf={} exceeds supported slots\",\n                  stage, ssbo_index, cbuf_index);"
assert r437_expected.count(ssbo_cbuf_before_0) == 1
r437_expected = r437_expected.replace(ssbo_cbuf_before_0, ssbo_cbuf_after_0)
ssbo_cbuf_before_1 = "    if (ssbo_index >= channel_state->compute_storage_buffers.size()) [[unlikely]] {\n        LOG_ERROR(HW_GPU, \"Storage buffer index {} exceeds maximum storage buffer count\",\n                  ssbo_index);"
ssbo_cbuf_after_1 = "    if (ssbo_index >= channel_state->compute_storage_buffers.size() ||\n        cbuf_index >= kepler_compute->launch_description.const_buffer_config.size()) [[unlikely]] {\n        LOG_ERROR(HW_GPU, \"Compute SSBO slot={} cbuf={} exceeds supported slots\",\n                  ssbo_index, cbuf_index);"
assert r437_expected.count(ssbo_cbuf_before_1) == 1
r437_expected = r437_expected.replace(ssbo_cbuf_before_1, ssbo_cbuf_after_1)
# Clear previous-launch compute SSBO when its constant buffer is disabled.
compute_cbuf_disabled_before = "    if (((launch_desc.const_buffer_enable_mask >> cbuf_index) & 1) == 0) {\n        LOG_WARNING(HW_GPU, \"Skipped binding SSBO: cbuf index {} is not enabled\", cbuf_index);\n        return;\n    }"
compute_cbuf_disabled_after = "    if (((launch_desc.const_buffer_enable_mask >> cbuf_index) & 1) == 0) {\n        // Preserve the logical descriptor position, but never reuse a buffer\n        // left from an earlier dispatch when this launch disables its CBUF.\n        channel_state->compute_storage_buffers[ssbo_index] = NULL_BINDING;\n        channel_state->written_compute_storage_buffers &= ~(1U << ssbo_index);\n        LOG_WARNING(HW_GPU, \"Skipped binding SSBO: cbuf index {} is not enabled\", cbuf_index);\n        return;\n    }"
assert r437_expected.count(compute_cbuf_disabled_before) == 1
r437_expected = r437_expected.replace(compute_cbuf_disabled_before, compute_cbuf_disabled_after)
# F01: pinned buffer-cache transform also retains mask-write elision.
mask_write_before = "    if (channel_state->enabled_uniform_buffer_masks != mask) {\n        channel_state->fast_bound_uniform_buffers.fill(0);\n        if constexpr (HAS_PERSISTENT_UNIFORM_BUFFER_BINDINGS) {\n            channel_state->dirty_uniform_buffers.fill(~u32{0});\n            channel_state->uniform_buffer_binding_sizes.fill({});\n        }\n    }\n    channel_state->enabled_uniform_buffer_masks = mask;\n    channel_state->uniform_buffer_sizes = sizes;"
mask_write_after = "    if (channel_state->enabled_uniform_buffer_masks != mask) {\n        channel_state->fast_bound_uniform_buffers.fill(0);\n        if constexpr (HAS_PERSISTENT_UNIFORM_BUFFER_BINDINGS) {\n            channel_state->dirty_uniform_buffers.fill(~u32{0});\n            channel_state->uniform_buffer_binding_sizes.fill({});\n        }\n        // A repeat pipeline already has the mask: avoid rewriting all stage\n        // entries on every draw while the buffer/texture cache locks are held.\n        channel_state->enabled_uniform_buffer_masks = mask;\n    }\n    // Equal enabled masks do not imply equal uniform sizes across pipelines.\n    channel_state->uniform_buffer_sizes = sizes;"
assert r437_expected.count(mask_write_before) == 1
r437_expected = r437_expected.replace(mask_write_before, mask_write_after)
# Reproduce the five later F07 native-only buffer-cache deltas independently
# from the pinned backport. Keep these strict anchors in sync with the R437
# source-extracted witness; the complete maintained header is compared below.
# Native buffer-cache memory budget sampling: mirror texture-cache policy
# under low pressure, but never delay an above-watermark GC probe.
budget_old = "    // If we can obtain the memory info, use it instead of the estimate.\n    if (runtime.CanReportMemoryUsage()) {\n        total_used_memory = runtime.GetDeviceMemoryUsage();\n    }\n    if (total_used_memory >= minimum_memory) {\n        RunGarbageCollector();\n    }"
budget_new = "    // If we can obtain the memory info, use it instead of the estimate.\n    if (runtime.CanReportMemoryUsage()) {\n#ifdef PS5_NATIVE\n        // Memory-budget queries use the driver while the buffer cache mutex\n        // is held. Under low pressure, probe on alternating frames; near\n        // the GC watermark, preserve every-frame sampling and prompt reclaim.\n        const bool near_gc_watermark =\n            total_used_memory >= minimum_memory - minimum_memory / 3;\n        if (near_gc_watermark || (frame_tick & 1u) == 0) {\n            total_used_memory = runtime.GetDeviceMemoryUsage();\n        }\n#else\n        total_used_memory = runtime.GetDeviceMemoryUsage();\n#endif\n    }\n    if (total_used_memory >= minimum_memory) {\n        RunGarbageCollector();\n    }"
assert r437_expected.count(budget_old) == 1
r437_expected = r437_expected.replace(budget_old, budget_new)
# Preserve overlapping rolling uniform-hit windows without forward-copy UB.
history_old = "    std::copy_n(channel_state->uniform_cache_hits.begin(),\n                channel_state->uniform_cache_hits.size() - 1,\n                channel_state->uniform_cache_hits.begin() + 1);\n    std::copy_n(channel_state->uniform_cache_shots.begin(),\n                channel_state->uniform_cache_shots.size() - 1,\n                channel_state->uniform_cache_shots.begin() + 1);"
history_new = "    // History shifts overlap their source ranges. Copy from the back so\n    // each previous interval is retained exactly once, even under -O2.\n    std::copy_backward(channel_state->uniform_cache_hits.begin(),\n                       channel_state->uniform_cache_hits.end() - 1,\n                       channel_state->uniform_cache_hits.end());\n    std::copy_backward(channel_state->uniform_cache_shots.begin(),\n                       channel_state->uniform_cache_shots.end() - 1,\n                       channel_state->uniform_cache_shots.end());"
assert r437_expected.count(history_old) == 1
r437_expected = r437_expected.replace(history_old, history_new)
# Do not underflow unsigned frame age during early-pressure buffer GC.
gc_age_old = "    const u64 ticks_to_destroy = aggressive_gc ? 60 : 120;\n    int num_iterations = aggressive_gc ? 64 : 32;"
gc_age_new = "    const u64 ticks_to_destroy = aggressive_gc ? 60 : 120;\n#ifdef PS5_NATIVE\n    // Before a buffer reaches the GC age, subtracting from this unsigned\n    // frame tick wraps to a huge LRU threshold. On startup/pressure bursts\n    // that wrongly evicts young buffers and can force guest downloads.\n    if (frame_tick < ticks_to_destroy) {\n        return;\n    }\n#endif\n    int num_iterations = aggressive_gc ? 64 : 32;"
assert r437_expected.count(gc_age_old) == 1
r437_expected = r437_expected.replace(gc_age_old, gc_age_new)
# A fresh driver memory snapshot can be smaller than the previous buffer's
# rounded size. Unregistering it must never underflow the shared usage counter.
unregister_budget_before = "    } else {\n        total_used_memory -= Common::AlignUp(size, 1024);\n        lru_cache.Free(buffer.getLRUID());\n    }"
unregister_budget_after = "    } else {\n#ifdef PS5_NATIVE\n        // The driver budget snapshot is not an allocation ledger. A stale or\n        // smaller snapshot must not wrap unsigned usage to UINT64_MAX when\n        // removing a previously registered buffer (and trigger GC storms).\n        const u64 accounted_bytes = Common::AlignUp(size, 1024);\n        total_used_memory = total_used_memory >= accounted_bytes\n                                ? total_used_memory - accounted_bytes : 0;\n#else\n        total_used_memory -= Common::AlignUp(size, 1024);\n#endif\n        lru_cache.Free(buffer.getLRUID());\n    }"
assert r437_expected.count(unregister_budget_before) == 1
r437_expected = r437_expected.replace(unregister_budget_before, unregister_budget_after)
# Channel-less homebrew/title teardown must still advance deferred GPU
# staging and destruction on PS5; desktop's original early exit is unchanged.
no_channel_old = "    // Homebrew console apps don't create or bind any channels, so this will be nullptr.\n    if (!channel_state) {\n        return;\n    }\n    runtime.TickFrame(slot_buffers);"
no_channel_new = "    // Homebrew console apps don't create or bind any channels, so this will be nullptr.\n    if (!channel_state) {\n#ifdef PS5_NATIVE\n        // The final channel can disappear while native Vulkan buffers and\n        // deferred staging remain alive. Advance the GPU lifetime scan and\n        // retirement rings even without uniform-cache statistics.\n        runtime.TickFrame(slot_buffers);\n        ++frame_tick;\n        delayed_destruction_ring.Tick();\n        for (auto& buffer : async_buffers_death_ring) {\n            runtime.FreeDeferredStagingBuffer(buffer);\n        }\n        async_buffers_death_ring.clear();\n#endif\n        return;\n    }\n    runtime.TickFrame(slot_buffers);"
assert r437_expected.count(no_channel_old) == 1
r437_expected = r437_expected.replace(no_channel_old, no_channel_new)

# Production R2 overlays the same R437 header. Verify the exact pinned
# new source blob, then remove ONLY its five reviewed R2 hunks before running
# the complete original R437 reconstruction. No suppression or blanket skips.
r437_native_path = active / r437_rel
from r437_stage_overlay import restore_r437_without_production_r2
r437_native = restore_r437_without_production_r2(r437_native_path)
assert r437_native == r437_expected, (
    "R437 maintained buffer cache differs from source reconstruction; "
    "check BufferPages registration, DMA copy bounds and DMA clear bounds"
)
assert 'configure_file("${EDEN_MAINTAINED_BUFFER_PAGES}"' in c
assert 'write_derived("${PORT_BUILD_DIR}/buffer-pages/video_core/buffer_cache/buffer_cache.h"' not in c
print("VENDOR_MAINTAINED_BUFFER_PAGES_PARITY_PASS: shipping backport and native-only selection")
print("VENDOR_SCRIPTED_TRANSFORM_ENTRYPOINTS_PASS staged=5 oracles=2 profile_generators=2")

begin = "<!-- OVERRIDE_GENERATORS_START -->"
end = "<!-- OVERRIDE_GENERATORS_END -->"
assert inventory.count(begin) == inventory.count(end) == 1
recorded = re.findall(r"^\| G\d\d \| \x60([^\x60]+)\x60 \|",
                      inventory.split(begin)[1].split(end)[0], re.M)
current = re.findall(r'write_derived\(\s*"([^"]+)"', c)
assert recorded == current, "CMake-generated override inventory changed: re-inventory targets"
assert len(current) == counts["write_derived("], "dynamic or unquoted generator not cataloged"
print(f"VENDOR_GENERATOR_INVENTORY_PASS entries={len(recorded)}")

# Indirect CMake includes can generate more source units than the primary
# CMake file. Keep the second table exhaustive and order-stable as well.
module_begin = "<!-- MODULE_GENERATORS_START -->"
module_end = "<!-- MODULE_GENERATORS_END -->"
assert inventory.count(module_begin) == inventory.count(module_end) == 1
module_recorded = re.findall(
    r"^\| M\d\d \| \x60([^\x60]+)\x60 \| \x60([^\x60]+)\x60 \|",
    inventory.split(module_begin)[1].split(module_end)[0], re.M)
module_files = (
    "headless/dynarmic/reg_alloc.cmake",
    "headless/dynarmic/shared-jit.cmake",
    "headless/gpu_native_observability.cmake",
    "headless/guest_write_deferred_bridge.cmake",
    "headless/jit-alias.cmake",
    "headless/scalar-memory.cmake",
)
module_current = []
for module in module_files:
    content = (root / module).read_text()
    module_current.extend((module, target) for target in
                          re.findall(r'write_derived\(\s*"([^"]+)"', content))
assert module_recorded == module_current, "Module CMake source generator inventory is stale"
assert len(module_current) == module_generators, (len(module_current), module_generators)
# Indirect X01/X02 are no longer CMake generators: full source units
# live under encore-active, and the parity witnesses above verify them.
for old_module in ("headless/macro_recovery.cmake", "headless/slot_vector_recovery.cmake"):
    assert not (root / old_module).exists(), ("removed CMake mutator returned", old_module)
# Verify the two independently extracted inventories against the generated
# scope counters, rather than pinning a migration-stage total.
assert len(recorded) == main_generators, (len(recorded), main_generators)
assert len(module_recorded) == module_generators, (len(module_recorded), module_generators)
print(f"VENDOR_MODULE_GENERATOR_INVENTORY_PASS entries={len(module_recorded)}")

# Separate ledger: these modules modify source without calling write_derived
# locally. Two materialize an output directly; two mutate source variables
# that a root CMake generator subsequently writes. Never count them as extra
# write_derived call sites, but never silently drop them from the inventory.
indirect_begin, indirect_end = "<!-- INDIRECT_OVERRIDES_START -->", "<!-- INDIRECT_OVERRIDES_END -->"
assert inventory.count(indirect_begin) == inventory.count(indirect_end) == 1
indirect_recorded = re.findall(
    r"^\| X\d\d \| \x60([^\x60]+)\x60 \|",
    inventory.split(indirect_begin)[1].split(indirect_end)[0], re.M)
indirect_expected = ()
assert not (root/"headless/native_jit_memory_read_guard.cmake").exists()
x06_oracle = (root/"tools/fixtures/legacy-x06-native-jit-memory-read-guard.cmake").read_text()
assert "string(REPLACE" in x06_oracle and "wrapper" in x06_oracle
assert indirect_recorded == [entry[0] for entry in indirect_expected], (
    "Unlisted or reordered indirect CMake override; recheck files and symbols")
for module, required in indirect_expected:
    content = (root / module).read_text()
    assert all(token in content for token in required), ("indirect override changed", module)
assert len(indirect_recorded) == len(indirect_expected), (len(indirect_recorded), len(indirect_expected))
print(f"VENDOR_INDIRECT_OVERRIDE_INVENTORY_PASS modules={len(indirect_recorded)} (not generator sites)")

# Third independent source-change mechanism: pinned backport patch replays.
# Count checked calls, not the number of files they touch or optional runs.
replay_begin = "<!-- SOURCE_PATCH_REPLAYS_START -->"
replay_end = "<!-- SOURCE_PATCH_REPLAYS_END -->"
assert inventory.count(replay_begin) == inventory.count(replay_end) == 1
registered_patches = re.findall(
    r"^\| P\d\d \| \x60([^\x60]+\.patch)\x60 \|",
    inventory.split(replay_begin)[1].split(replay_end)[0], re.M)
legacy_replay_source = (root / "tools/apply-eden-backports.sh").read_text()
legacy_calls = re.findall(
    r'^[ \t]*apply_one "\$root/headless/backports/([^"]+\.patch)"',
    legacy_replay_source, re.M)
active_core_installer = (root / "tools/install-active-core-backports.py").read_text()
patch_names = {p.name for p in (root / "headless/backports").glob("*.patch")}
assert len(legacy_calls) == len(set(legacy_calls)) == 53
active_core_patches = sorted(patch_names.difference(legacy_calls))
assert active_core_patches == [
    "eden-dynarmic-icache-coherence.patch",
    "eden-sm-host-wait.patch",
]
assert all(f'headless/backports/{name}' in active_core_installer
           for name in active_core_patches)
assert "if len(names) != 5:" in active_core_installer
assert "git apply --check" not in legacy_replay_source or "git apply" in legacy_replay_source
assert 'git apply "$patch"' in legacy_replay_source
assert "EDEN_EXPERIMENTAL_DUMMY_THREAD_WAITS:-OFF" in legacy_replay_source
assert len(patch_names) == len(registered_patches) == 55
assert registered_patches == legacy_calls + active_core_patches
assert set(registered_patches) == patch_names
print("VENDOR_SOURCE_PATCH_REPLAY_INVENTORY_PASS: 53 replay calls, 2 active-core patches, 55 files")

# Independent source-target audit: 55 registered patches may touch more
# physical translation units than the high-priority function graph names.
# This reports EXACT path gaps; it does not assert all unlisted functions
# have never been checked, nor that the pinned file is selected at runtime.
audit_register = (root / "docs/EDEN_CORE_AUDIT_DEPENDENCIES.md").read_text()
audit_paths = set()
for audit_line in audit_register.splitlines():
    if audit_line.startswith("| ") and len(audit_line.split("|")) > 4 and re.fullmatch(r"[A-Z][0-9]{2,3}", audit_line.split("|")[1].strip()):
        fields = audit_line.split("|")
        if len(fields) >= 5:
            audit_paths.add(fields[4].strip())
patch_target_map = {}
for patch_name in sorted(patch_names):
    patch_body = (root / "headless/backports" / patch_name).read_text()
    target_paths = {line[6:] for line in patch_body.splitlines() if line.startswith("+++ b/")}
    assert target_paths, ("patch has no target paths", patch_name)
    patch_target_map[patch_name] = target_paths
all_patch_targets = set().union(*patch_target_map.values())
def has_exact_audit_path(relative):
    return any(prefix + relative in audit_paths for prefix in (
        "vendor/sources/eden/",
        "vendor/encore-active/eden/",
        "vendor/encore-active/eden/",
        "vendor/encore-active/eden/",
        "vendor/encore-active/eden/src/video_core/renderer_vulkan/",
    ))
shipping_manifest = json.loads((active / "eden/backports/manifest.json").read_text())
shipping_build_recipes = {"src/common/CMakeLists.txt", "src/core/CMakeLists.txt"}
assert shipping_build_recipes <= set(shipping_manifest["entries"])
unmatched_patch_targets = sorted(path for path in all_patch_targets
                                 if path not in shipping_build_recipes
                                 and not has_exact_audit_path(path))
assert not unmatched_patch_targets, ("unowned source patch targets", unmatched_patch_targets)
assert len(patch_target_map) == 55
print("VENDOR_PATCH_TARGET_FOOTPRINT_PASS "
      f"patches={len(patch_target_map)} "
      f"touched_paths={len(all_patch_targets)} "
      f"unmatched_exact_graph={len(unmatched_patch_targets)}")
for missing_path in unmatched_patch_targets:
    print("VENDOR_PATCH_TARGET_NEEDS_OWNER", missing_path)









print(f"VENDOR_SOURCE_PINNED roots={len(root_names)} manifest_items={len(deps)} "
      f"active_forks={len(fork_names)}")
print("VENDOR_REWRITE_DEBT_PARTIAL " +
      " ".join(f"{name}={value}" for name, value in counts.items()) +
      " (ceilings, not a declaration of completion)")
print("VENDOR_NATIVE_VULKAN_SOURCE tracked active copy; generator only comparison oracle")
