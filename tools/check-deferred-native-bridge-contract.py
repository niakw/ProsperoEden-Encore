#!/usr/bin/env python3
"""Host gate for the inactive developer-only cache replay source bridge.

Validates pinned anchors and CMake OFF parsing, not a native compilation or
correct GPU execution; opt-in ON remains explicitly unqualified.
"""
from pathlib import Path
import json
import hashlib
import runpy
import subprocess
import sys
import tempfile

root=Path(__file__).resolve().parents[1]
# Vendor receipt helpers import sibling modules from vendor/tests; runpy does
# not add the loaded script's directory to sys.path.
if str(root/"vendor/tests") not in sys.path:
    sys.path.insert(0, str(root/"vendor/tests"))
bridge=root/"headless/guest_write_deferred_bridge.cmake"
code=bridge.read_text()
legacy_bridge=root/"tools/fixtures/legacy-guest-write-deferred-bridge.cmake"
legacy_code=legacy_bridge.read_text()
maintained_m06 = root/"vendor/encore-active/eden/src/video_core/memory_manager_deferred.cpp"
maintained_m07 = root/"vendor/encore-active/eden/src/video_core/renderer_vulkan/vk_rasterizer_deferred.cpp"
maintained_m08 = root/"vendor/encore-active/eden/src/video_core/dma_pusher_deferred.cpp"
maintained_m09 = root/"vendor/encore-active/eden/src/video_core/engines/maxwell_dma_deferred.cpp"
maintained_m10 = root/"vendor/encore-active/eden/src/video_core/engines/kepler_compute_deferred.cpp"
maintained_m11 = root/"vendor/encore-active/eden/src/video_core/engines/engine_upload_deferred.cpp"
bridge_runtime = (legacy_code + "\n" + maintained_m06.read_text() +
                  "\n" + maintained_m07.read_text() +
                  "\n" + maintained_m08.read_text() +
                  "\n" + maintained_m09.read_text() + "\n" +
                  maintained_m10.read_text() + "\n" + maintained_m11.read_text())
base=(root/"headless/CMakeLists.txt").read_text()
replay=(root/"headless/gpu_deferred_replay.h").read_text()
perf=(root/"headless/performance.h").read_text()
assert 'option(EDEN_GUEST_WRITE_BRIDGE_DEV "Compile inactive native deferred-write bridge" OFF)' in code
assert "NOT EDEN_DEV_PROFILE" in code and "NOT EDEN_PS5_VULKAN" in code
assert 'include("${CMAKE_CURRENT_LIST_DIR}/guest_write_deferred_bridge.cmake")' not in base
assert 'EDEN_GUEST_WRITE_BRIDGE_DEV' not in base
assert "cpu_write_defer{false}" in perf
assert "cpu_write_defer.store(true" not in code
assert "ScopedReplay" in replay and "replaying_guest_write" in replay
assert "ScopedGuestWriteOrigin" in replay and "guest_write_origin_core = previous" in replay
assert "enum class GuestWriteIntent { NoStore, StoreFollows };" in replay
assert "ScopedGuestStoreIntent" in replay
assert "ScopedGuestCacheMaintenanceIntent" in replay
assert "guest_write_intent = GuestWriteIntent::NoStore;" in replay
assert "Expected exactly two cache-maintenance write callbacks" in legacy_code
assert 'string(REPLACE "${intent_maintenance}" "" maintenance_without "${bridge_cpu}")' in legacy_code
assert "math(EXPR maintenance_count" in legacy_code
assert "guest_write_intent = previous;" in replay
assert "guest_write_intent = GuestWriteIntent::StoreFollows;" in replay
# Fail-closed runtime qualification, independent of any developer toggle.
assert "inline constexpr bool kNativePostStorePublicationReady = false;" in replay
assert bridge_runtime.count("::Eden::GpuDeferredWrite::kNativePostStorePublicationReady") == 2
assert bridge_runtime.index("!::Eden::GpuDeferredWrite::kNativePostStorePublicationReady") < bridge_runtime.index("deferred_cpu_write_queue.Enqueue(core, address, size)")
assert "const bool defer_candidate =\n        ::Eden::GpuDeferredWrite::kNativePostStorePublicationReady &&" in maintained_m07.read_text()
assert bridge_runtime.count("::Eden::GpuDeferredWrite::GuestWriteIntent::StoreFollows") == 2
assert "::Eden::GpuDeferredWrite::ScopedGuestStoreIntent store_intent;" in legacy_code
assert 'string(FIND "${bridge_cpu}" "${${anchor}}" found)' in legacy_code
assert 'string(FIND "${bridge_cpu}" "${NESTED_ANCHOR}" found)' not in legacy_code
# Fail-closed documentation contract: the inactive candidate does not yet
# synchronize deferred writes before either CPU-read fast path. Pin BOTH bypass
# sites so a future change must replace this negative proof with a real ordered
# read/drain qualification before runtime activation can be contemplated.
reader=(root/"vendor/sources/eden/src/core/memory.cpp").read_text()
download=reader.split("void HandleRasterizerDownload(",1)[1].split("void HandleRasterizerWrite(",1)[0]
assert download.index("if (current_area.start_address <= address") < download.index("system.GPU().OnCPURead(address, size)")
gpu_src=(root/"vendor/sources/eden/src/video_core/gpu.cpp").read_text()
gpu_read=gpu_src.split("VideoCore::RasterizerDownloadArea OnCPURead(",1)[1].split("void InvalidateRegion(",1)[0]
assert gpu_read.index("if (raster_area.preemtive)") < gpu_read.index("RequestSyncOperation(")
assert "FlushCaching(" not in gpu_read
assert "HandleRasterizerDownload" not in code
# Known unresolved publication hazard: guest writes can enqueue deferred GPU
# invalidations BEFORE the backing RAM write has occurred. A replay-completion
# ticket is NOT sufficient to assert the new payload has become visible.
# Pin the real source ordering until there is an explicit post-store publication
# protocol and a native read-fence qualification.
write_block=reader.split("bool WriteBlockImpl(",1)[1].split("bool ZeroBlock(",1)[0]
tracked_store=write_block.rsplit("HandleRasterizerWrite(GetInteger(current_vaddr), copy_amount);",1)[1]
assert "std::memcpy(ptr, reinterpret_cast<u8 const*>(buffer) + offset, copy_amount);" in tracked_store
zero_block=reader.split("bool ZeroBlock(",1)[1].split("bool CopyBlock(",1)[0]
assert zero_block.index("HandleRasterizerWrite(GetInteger(current_vaddr), copy_amount);") < zero_block.rindex("std::memset(ptr, 0, copy_amount);")
scalar_write=reader.split("inline void Write(Common::ProcessAddress vaddr,",1)[1].split("bool WriteExclusive(",1)[0]
assert scalar_write.index("HandleRasterizerWrite(addr, sizeof(T));") < scalar_write.index("std::memcpy(ptr, &data, sizeof(T));")
# Exhaustive dispatch-site audit in this pinned implementation. These paths
# cannot all be rewritten by patching WriteBlockImpl alone.
assert reader.count("HandleRasterizerWrite(") == 8
exclusive=reader.split("bool WriteExclusive(Common::ProcessAddress vaddr,",1)[1].split("void HandleRasterizerDownload(",1)[0]
assert exclusive.count("HandleRasterizerWrite(") == 2
assert "Common::AtomicCompareAndSwap(reinterpret_cast<T*>(ptr), data, expected)" in exclusive
assert "Common::AtomicCompareAndSwap(reinterpret_cast<u64*>(ptr), data, expected)" in exclusive
cache_ops=reader.split("Result StoreDataCache(",1)[1].split("void MarkRegionDebug(",1)[0]
assert "Result FlushDataCache(" in cache_ops
assert cache_ops.count("HandleRasterizerWrite(GetInteger(current_vaddr), block_size);") == 2
copy_block=reader.split("bool CopyBlock(",1)[1].split("template <typename Callback>",1)[0]
assert "WriteBlockImpl(dest_addr + offset, ptr, copy_amount, false)" in copy_block
assert "HandleRasterizerDownload(GetInteger(current_vaddr), copy_amount);" in copy_block
# These memory-side callbacks are NOT a complete proof of JIT/fastmem
# publication; the native candidate must remain unreachable.
# The host queue now exposes a completion model. It must not be mistaken for
# a native CPU-read barrier: the real reader still has no GPU-drain request.
queue=(root/"headless/gpu_deferred_write_queue.h").read_text()
for symbol in ("EnqueueTracked", "AcceptedSequence", "CompletedSequence",
               "DrainThrough", "WaitUntil", "Close"):
    assert symbol in queue, symbol
assert "return DrainThrough(target, std::forward<Replay>(replay));" in queue
assert "DrainThrough(Ticket target, Replay&& replay)" in queue
assert "target.generation != generation_" in queue
# Prevent cross-address-space ticket aliasing even when sequence and session
# counters align. The queue epoch generator is global to the process.
assert "static inline std::atomic<std::uint64_t> next_generation_{0};" in queue
assert "generation_{FreshGeneration()}" in queue
assert "generation_ = FreshGeneration();" in queue
assert "bool WaitUntil(Sequence sequence)" not in queue
assert "std::optional<Ticket> EnqueueTracked" in queue
# Bounded backlog counts accepted but UNACKNOWLEDGED sequence IDs, not
# vector entries: a GPU snapshot in progress and coalesced eager writes
# must both consume the budget. Rejected reservations require a safe
# synchronous producer fallback, never a silently lost invalidation.
assert "static constexpr Sequence MaxOutstandingWrites = 8192;" in queue
assert "std::optional<Ticket> ReserveOrdered(" in queue
ordered=queue.split("std::optional<Ticket> ReserveOrdered(",1)[1].split("// Host-only legacy publication",1)[0]
for guard in ("if (auto ticket = Reserve(core, address, size)) return ticket;",
              "if (accepted_ - completed_ < MaxOutstandingWrites) continue;",
              "barrier = {accepted_, generation_};",
              "++pending_wake_callbacks_;", "--pending_wake_callbacks_;",
              "if (!WaitUntil(barrier)) return std::nullopt;",
              "failed_ = true;"):
    assert guard in ordered, guard
assert ordered.index("barrier = {accepted_, generation_};") < ordered.index("RequestGpuOrThrow(request_gpu);")
assert ordered.index("RequestGpuOrThrow(request_gpu);") < ordered.index("WaitUntil(barrier)")
assert "deferred_cpu_write_queue.ReserveOrdered(" not in bridge_runtime
assert "CommitPostStore(" not in bridge_runtime
assert "accepted_ - completed_ >= MaxOutstandingWrites" in queue
# Publishing thousands of reservations out of order must not turn the FIFO
# into a quadratic per-frame CPU hotspot. Last-sequence keys are monotone
# across tail merges and prefix drains, allowing log-time lookup.
publish_body=queue.split("std::optional<bool> PublishImpl(Ticket ticket, bool arm_wake = false, bool cancel = false) {",1)[1].split("static std::uint64_t FreshGeneration()",1)[0]
assert "std::lower_bound(" in publish_body
assert "write.last_sequence < sequence" in publish_body
assert "entry->last_sequence != ticket.sequence" in publish_body
# A post-store producer must wake the GPU when a previously blocked FIFO head
# first becomes replayable. RequestGpu runs OUTSIDE the queue mutex, so a
# synchronous callback can acquire the queue and renderer locks safely.
notify_body=queue.split("bool ResolveAndWake(Ticket ticket, bool cancel, RequestGpu&& request_gpu) {",1)[1].split("// Returning true means a blocked/unready FIFO head",1)[0]
assert "PublishImpl(ticket, true, cancel)" in notify_body
assert "return ResolveAndWake(ticket, false, std::forward<RequestGpu>(request_gpu));" in queue
assert "return ResolveAndWake(ticket, true, std::forward<RequestGpu>(request_gpu));" in queue
assert "RequestGpuOrThrow(std::forward<RequestGpu>(request_gpu));" in notify_body
request_guard=queue.split("static void RequestGpuOrThrow(RequestGpu&& request_gpu) {",1)[1].split("bool ResolveAndWake(",1)[0]
assert "std::is_same_v<std::invoke_result_t<RequestGpu>, bool>" in request_guard
assert "if (!std::forward<RequestGpu>(request_gpu)())" in request_guard
assert "throw std::runtime_error" in request_guard
assert "std::forward<RequestGpu>(request_gpu)();" in request_guard
assert "failed_ = true;" in notify_body and "throw;" in notify_body
assert "const bool became_ready = !was_ready && !queue_.empty()" in publish_body
assert "if (arm_wake && became_ready) ++pending_wake_callbacks_;" in publish_body
assert "std::optional<bool> PublishImpl(Ticket ticket, bool arm_wake = false, bool cancel = false)" in queue
assert "entry->cancelled = cancel;" in publish_body
assert "tail.published && !tail.cancelled && tail.core == core" in queue
assert "bool Cancel(Ticket ticket)" in queue
assert "bool CancelAndWake(Ticket ticket, RequestGpu&& request_gpu)" in queue
assert "wake_cv_.wait(lock, [&] { return pending_wake_callbacks_ == 0; });" in queue
assert "pending_wake_callbacks_ != 0" in queue
assert "active_wake_callback_ == this" in queue
assert "active_wake_callback_ = this;" in notify_body
assert "deferred_cpu_write_queue.PublishAndWake(" not in bridge_runtime
assert "deferred_cpu_write_queue.CancelAndWake(" not in bridge_runtime
# Shutdown must be a replay-lifetime barrier, not just a waiter wake-up.
# Without this, the GPU callback can still touch freed rasterizer resources.
close_body=queue.split("void Close() {",1)[1].split("bool ResetAfterQuiescence()",1)[0]
assert close_body.index("closed_ = true;") < close_body.index("std::lock_guard owner(consumer_mutex_);")
assert "completed_cv_.notify_all()" in close_body
assert "if (active_consumer_ == this || active_wake_callback_ == this)" in close_body
drain_body=queue.split("std::uint64_t DrainThrough(Ticket target, Replay&& replay)",1)[1].split("std::uint64_t Drain(Replay&& replay)",1)[0]
assert "std::unique_lock owner(consumer_mutex_);" in drain_body
assert "if (item.cancelled) continue;" in drain_body
assert "return replayed;" in drain_body
assert "if (closed_ || failed_ || target.generation != generation_" in drain_body
# A thrown rasterizer callback has potentially non-atomic side effects.
# Never let the queue acknowledge, retry or accept fresh work after failure.
assert "catch (...)" in drain_body
assert drain_body.index("failed_ = true;") < drain_body.index("throw;")
assert "bool Failed() const" in queue
assert "closed_ || failed_ || ticket.generation != generation_" in queue
assert "completed_ >= ticket.sequence || closed_ || failed_" in queue
# A title that is closing or poisoned must never return a successful read,
# even when its GPU callback previously acknowledged the ticket's watermark.
wait_body=queue.split("bool WaitUntil(Ticket ticket) {",1)[1].split("std::uint64_t DrainThrough(",1)[0]
assert "return !closed_ && !failed_ && generation_ == ticket.generation" in wait_body
assert "if (closed_ || failed_ || accepted_" in queue
assert "failed_ = false;" in queue
# Reset is destructive: it must not race any GPU callback or reopen a live
# title merely because producers have momentarily become idle.
reset_body=queue.split("bool ResetAfterQuiescence() {",1)[1].split("private:",1)[0]
assert reset_body.index("std::lock_guard owner(consumer_mutex_);") < reset_body.index("std::lock_guard lock(mutex_);")
assert "if (active_consumer_ == this) return false;" in reset_body
assert "if (!closed_ || !close_completed_ || pending_wake_callbacks_ != 0)" in reset_body
assert reset_body.index("if (!closed_ || !close_completed_ || pending_wake_callbacks_ != 0)") < reset_body.index("queue_.clear();")
assert "close_completed_ = false;" in queue
assert "close_completed_ = true;" in close_body
assert close_body.index("std::lock_guard owner(consumer_mutex_);") < close_body.index("close_completed_ = true;")
assert "completed_cv_.notify_all()" in queue
assert "WaitUntil(" not in bridge_runtime
# The host candidate now has a publish-after-store contract; the real bridge
# still uses eager Enqueue and must NOT be presented as correctly integrated.
for symbol in ("struct Ticket", "Reserve(", "Publish(Ticket", "WaitUntil(Ticket",
               "generation_", "queue_[ready].published"):
    assert symbol in queue, symbol
assert "deferred_cpu_write_queue.Enqueue(core, address, size)" in bridge_runtime
# A GPU replay exception poisons the session; even if upstream catches it,
# no later native command may silently proceed through FlushCaching().
assert "if (deferred_cpu_write_queue.Failed()) std::terminate();" in bridge_runtime
assert bridge_runtime.index("if (deferred_cpu_write_queue.Failed()) std::terminate();") < bridge_runtime.index("if (deferred_cpu_write_queue.Pending())")

assert "deferred_cpu_write_queue.Reserve(" not in bridge_runtime
assert "deferred_cpu_write_queue.Publish(" not in bridge_runtime
assert "cpu_write_defer{false}" in perf
for signature in (
    "EnqueueDeferredCPUWrite",
    "ScopedGuestWriteOrigin guest_origin",
    "deferred_cpu_write_queue",
    "ReplayQueued(",
    "dirty[core].Collect(address, size);",
    "rasterizer->OnCPUWrite(address, size);",
    "gpu_memory->EnqueueDeferredCPUWrite(addr, size)",
    "memory_manager.FlushCaching();",
    "void MaxwellDMA::Launch()",
    "void KeplerCompute::ProcessLaunch()",
    "void State::ProcessData(std::span<const u8> read_buffer)",
    "void DmaPusher::DispatchCalls()",
    "system.GPU().OnCommandListEnd();",
):
    assert signature in bridge_runtime, signature
# M04: maintained complete header must equal its former two pinned rewrites.
# Only the absolute CMake-specific include prefix is normalized to the
# existing headless include directory of core and video_core.
maintained_m04 = root/"vendor/encore-active/eden/src/video_core/memory_manager_deferred.h"
pinned_m04 = (root/"vendor/sources/eden/src/video_core/memory_manager.h").read_text()
assert pinned_m04.count("    void FlushCaching();") == 1
assert pinned_m04.count("    Core::System& system;") == 1
assert "SetNativeSyncpointShim" not in pinned_m04
assert "native_syncpoint_shim" not in pinned_m04
expected_m04 = ('#include "gpu_deferred_replay.h"\n' +
    pinned_m04.replace(
        "    ~MemoryManager();\n\n    static constexpr bool HAS_FLUSH_INVALIDATION = true;",
        "    ~MemoryManager();\n\n"
        "    // Lichii 12125bc / NX2 blocker #46: NVN reads Host1x syncpoints\n"
        "    // through a read-only GPU virtual shim. Zero leaves NS1 unchanged.\n"
        "    void SetNativeSyncpointShim(GPUVAddr address);\n"
        "    static constexpr u32 NumShimSyncpoints = 192;\n\n"
        "    static constexpr bool HAS_FLUSH_INVALIDATION = true;").replace(
        "    void FlushCaching();",
        "    bool EnqueueDeferredCPUWrite(u64 address, u64 size);\n    void FlushCaching();").replace(
        "    Core::System& system;",
        "    ::Eden::GpuDeferredWrite::Queue deferred_cpu_write_queue;\n    Core::System& system;").replace(
        "    static std::atomic<size_t> unique_identifier_generator;\n\n"
        "    Common::ScratchBuffer<u8> tmp_buffer;",
        "    static std::atomic<size_t> unique_identifier_generator;\n"
        "    std::atomic<GPUVAddr> native_syncpoint_shim{0};\n\n"
        "    Common::ScratchBuffer<u8> tmp_buffer;"))
# This active M04 successor adds one read-only, acquire-load shim getter.
# Reconstruct the frozen source byte-for-byte after removing only that
# reviewed getter; retain the existing full header parity check.
current_m04 = maintained_m04.read_text()
shim_getter = (
    "    // A channel may expose only an existing, initialized shim mapping,\n"
    "    // never a guessed GPU virtual address.\n"
    "    [[nodiscard]] GPUVAddr GetNativeSyncpointShim() const noexcept {\n"
    "        return native_syncpoint_shim.load(std::memory_order_acquire);\n"
    "    }\n"
)
assert current_m04.count(shim_getter) == 1, "M04 selected getter source drift"
assert current_m04.replace(shim_getter, "", 1) == expected_m04, "M04 maintained header parity drift"
assert 'configure_file("${EDEN_DEFERRED_MEMORY_HEADER}"' in code
assert 'write_derived("${PORT_BUILD_DIR}/include/video_core/memory_manager.h"' not in code
assert 'target_include_directories(core PRIVATE "${EDEN_PORT_DIR}")' in base
assert 'target_include_directories(video_core PRIVATE "${EDEN_PORT_DIR}")' in base
assert "void SetNativeSyncpointShim(GPUVAddr address);" in maintained_m04.read_text()
assert "std::atomic<GPUVAddr> native_syncpoint_shim{0};" in maintained_m04.read_text()
print("ENCORE_M04_MAINTAINED_HEADER_PARITY_PASS", "ns2_syncpoint_shim=selected")

# M05: preserve the exactly generated experimental GPU-dirty collector.
pinned_dirty = (root/"vendor/sources/eden/src/core/gpu_dirty_memory_manager.h").read_text()
dirty_entry = "    void Collect(PAddr address, size_t size) {\n        TransformAddress t = BuildTransform(address, size);"
dirty_nested = "                    std::scoped_lock lk(guard);\n                    back_buffer.emplace_back(tmp);"
assert pinned_dirty.count(dirty_entry) == 1
assert pinned_dirty.count(dirty_nested) == 1
expected_dirty = pinned_dirty.replace(dirty_entry,
    "    void Collect(PAddr address, size_t size) {\n        std::scoped_lock lk(guard);\n        TransformAddress t = BuildTransform(address, size);").replace(
    dirty_nested, "                    back_buffer.emplace_back(tmp);")
maintained_dirty = root/"vendor/encore-active/eden/src/core/gpu_dirty_memory_manager_deferred.h"
assert maintained_dirty.read_text() == expected_dirty, "M05 maintained source differs from generated source"
assert 'configure_file("${EDEN_DEFERRED_DIRTY_HEADER}"' in code
assert 'write_derived("${PORT_BUILD_DIR}/deferred-core/core/gpu_dirty_memory_manager.h"' not in code
print("ENCORE_M05_MAINTAINED_DIRTY_HEADER_PARITY_PASS")

# M06: independently replay the former CMake replacement from a test-only
# oracle. CMake must never consume this fixture during a normal build.
original_m06 = (root/"vendor/sources/eden/src/video_core/memory_manager.cpp").read_text()
oracle_m06 = (root/"tools/fixtures/deferred-memory-manager-flush-oracle.inc").read_text()
assert original_m06.count('#include "memory_manager.h"') == 1
assert original_m06.count("void MemoryManager::FlushCaching() {") == 1
assert oracle_m06.count("bool MemoryManager::EnqueueDeferredCPUWrite(") == 1
assert oracle_m06.count("void MemoryManager::FlushCaching() {") == 1
expected_m06 = ('#include "core/gpu_dirty_memory_manager.h"\n'
    '#include "performance.h"\n'
    '#include "gpu_deferred_replay.h"\n' +
    original_m06.replace('#include "memory_manager.h"',
        '#include "video_core/memory_manager.h"').replace(
        "void MemoryManager::FlushCaching() {", oracle_m06))
assert maintained_m06.read_text() == expected_m06, "M06 source deviates from former generator"
assert 'configure_file("${EDEN_DEFERRED_MEMORY_SOURCE}"' in code
assert 'write_derived("${PORT_BUILD_DIR}/memory_manager_deferred.cpp"' not in code
print("ENCORE_M06_MAINTAINED_MEMORY_SOURCE_PARITY_PASS")

# M07: canonical owner migration split the shipping renderer and the
# maintained DEV replay variant into independently evolving owners. Pin both
# current reviewed blobs and require each owner to keep its draw guard and
# the shared deferred-write/display-safety contract.
m07_active_path=root/"vendor/encore-active/eden/src/video_core/renderer_vulkan/vulkan_rasterizer.cpp"
m07_deferred_path=root/"vendor/encore-active/eden/src/video_core/renderer_vulkan/vk_rasterizer_deferred.cpp"
m07_active=m07_active_path.read_text()
m07_deferred=m07_deferred_path.read_text()
def m07_source_blob(value):
    raw=value.encode("utf-8")
    return hashlib.sha1(b"blob "+str(len(raw)).encode()+b"\0"+raw).hexdigest()
assert m07_source_blob(m07_active)=="50969e3ccc9db95048aa32176ac4aba35a744773", \
    "M07 shipping rasterizer source drift"
assert m07_source_blob(m07_deferred)=="087525e0780b784f5d1c72636f2ed0fb45fc2f5d", \
    "M07 deferred rasterizer source drift"
m07_native_draw_guard="CanExecuteRecordedDraw()"
m07_guest_draw_guard="CanExecuteDraw()"
assert m07_active.count(m07_native_draw_guard)==4
assert m07_active.count(m07_guest_draw_guard)==0
assert m07_deferred.count(m07_guest_draw_guard)==4
assert m07_deferred.count(m07_native_draw_guard)==0
m07_entry="bool RasterizerVulkan::OnCPUWrite(DAddr addr, u64 size) {"
assert m07_active.count(m07_entry)==m07_deferred.count(m07_entry)==1
assert m07_active.count("EnqueueDeferredCPUWrite(")==0
assert m07_deferred.count("EnqueueDeferredCPUWrite(addr, size)")==1
assert "::Eden::GpuDeferredWrite::kNativePostStorePublicationReady &&" in m07_deferred
assert "!::Eden::GpuDeferredWrite::replaying_guest_write" in m07_deferred
for label, selection in (("shipping", m07_active), ("deferred", m07_deferred)):
    display_tag="RasterizerVulkan::AccelerateDisplay("
    assert selection.count(display_tag)==1, (label, display_tag)
    display=selection.split(display_tag,1)[1].split("return info;",1)[0]
    assert display.count("gpu_memory->FlushCaching();")==1, label
    assert display.index("gpu_memory->FlushCaching();") < display.index(
        "std::scoped_lock lock{texture_cache.mutex};"), label
    null_guard="if (info.image == VK_NULL_HANDLE || info.image_view == VK_NULL_HANDLE)"
    assert display.count(null_guard)==1, label
    assert display.index(null_guard) < display.index(
        "query_cache.NotifySegment(false);"), label

def m07_method(selection, signature):
    assert selection.count(signature)==1, signature
    start=selection.index(signature)
    end=selection.find("\nvoid RasterizerVulkan::",start+len(signature))
    return selection[start:end if end!=-1 else len(selection)]

m07_active_write=m07_method(m07_active,"bool RasterizerVulkan::OnCPUWrite(DAddr addr, u64 size) {")
m07_deferred_write=m07_method(m07_deferred,"bool RasterizerVulkan::OnCPUWrite(DAddr addr, u64 size) {")
m07_active_unmap=m07_method(m07_active,"void RasterizerVulkan::UnmapMemory(DAddr addr, u64 size) {")
m07_deferred_unmap=m07_method(m07_deferred,"void RasterizerVulkan::UnmapMemory(DAddr addr, u64 size) {")
m07_active_single=m07_method(m07_active,"void RasterizerVulkan::OnCacheInvalidation(DAddr addr, u64 size) {")
m07_deferred_single=m07_method(m07_deferred,"void RasterizerVulkan::OnCacheInvalidation(DAddr addr, u64 size) {")
m07_active_batch=m07_method(m07_active,"void RasterizerVulkan::OnCacheInvalidations(std::span<const std::pair<DAddr, u64>> ranges) {")
for label, selection in (("shipping",m07_active),("deferred",m07_deferred)):
    write_body=(m07_active_write if label=="shipping" else m07_deferred_write)
    unmap_body=(m07_active_unmap if label=="shipping" else m07_deferred_unmap)
    single_body=(m07_active_single if label=="shipping" else m07_deferred_single)
    assert "buffer_cache.OnCPUWrite(addr, size)" in write_body, label
    assert "::Eden::BufferPages::NeverRegistered(addr, size)" in write_body, label
    assert "::Eden::ImagePages::NeverHeld(addr, size)" in write_body, label
    assert "MarkFollowingPages(" in write_body, label
    assert write_body.index("::Eden::ImagePages::NeverHeld(addr, size)") < write_body.index(
        "texture_cache.WriteMemory(addr, size);"), label
    assert write_body.index("texture_cache.WriteMemory(addr, size);") < write_body.index(
        "pipeline_cache.InvalidateRegion(addr, size);"), label
    for token in (
        "::Eden::ImagePages::NeverHeld(addr, size)",
        "texture_cache.UnmapMemory(addr, size);",
        "::Eden::BufferPages::NeverRegistered(addr, size)",
        "buffer_cache.WriteMemory(addr, size, false);",
        "pipeline_cache.OnCacheInvalidation(addr, size);",
    ):
        assert token in unmap_body, (label,token)
    assert unmap_body.index("::Eden::ImagePages::NeverHeld(addr, size)") < unmap_body.index(
        "texture_cache.UnmapMemory(addr, size);"), label
    assert unmap_body.index("::Eden::BufferPages::NeverRegistered(addr, size)") < unmap_body.index(
        "buffer_cache.WriteMemory(addr, size, false);"), label
    assert unmap_body.index("texture_cache.UnmapMemory(addr, size);") < unmap_body.index(
        "pipeline_cache.OnCacheInvalidation(addr, size);"), label
    assert single_body.count("::Eden::ImagePages::NeverHeld(addr, size)")==1, label
    assert single_body.count("::Eden::BufferPages::NeverRegistered(addr, size)")==1, label
    assert single_body.index("::Eden::ImagePages::NeverHeld(addr, size)") < single_body.index(
        "texture_cache.WriteMemory(addr, size);"), label
    assert single_body.index("::Eden::BufferPages::NeverRegistered(addr, size)") < single_body.index(
        "buffer_cache.WriteMemory(addr, size);"), label
    assert single_body.index("buffer_cache.WriteMemory(addr, size);") < single_body.index(
        "pipeline_cache.InvalidateRegion(addr, size);"), label
# Shipping keeps its deferred page-caching fallback and worker-thread guard.
assert "VideoCommon::DeferredPageCaching deferred;" in m07_active_write
assert "VideoCommon::t_deferred_page_caching = &deferred;" in m07_active_write
assert "VideoCommon::GPUThread::IsWorkerThread()" in m07_active_write
assert "TryLockGuestBufferCacheBriefly(buffer_cache.mutex)" in m07_active_write
assert m07_active_write.index("device_memory.BeginDeferredCachedUpdates();") < m07_active_write.index(
    "deferred.ApplyAll();") < m07_active_write.index("device_memory.EndDeferredCachedUpdates();")
# The DEV deferred-write candidate must retain every predicate component and
# the try-lock fallback that enqueues instead of blocking on the buffer mutex.
assert "const bool defer_candidate =" in m07_deferred_write
m07_predicate=m07_deferred_write.split("const bool defer_candidate =",1)[1].split(";",1)[0]
for token in (
    "::Eden::GpuDeferredWrite::kNativePostStorePublicationReady",
    "::Eden::Performance::cpu_write_defer.load(std::memory_order_relaxed)",
    "::Eden::GpuDeferredWrite::guest_write_origin_core < ::Eden::GpuDeferredWrite::Queue::Cores",
    "::Eden::GpuDeferredWrite::guest_write_intent ==",
    "::Eden::GpuDeferredWrite::GuestWriteIntent::StoreFollows",
    "!::Eden::GpuDeferredWrite::replaying_guest_write",
):
    assert token in m07_predicate, token
assert "if (!defer_candidate) {" in m07_deferred_write
assert "else if (!buffer_cache.mutex.try_lock()) {" in m07_deferred_write
assert "if (gpu_memory->EnqueueDeferredCPUWrite(addr, size)) return false;" in m07_deferred_write
assert m07_deferred_write.index("if (!defer_candidate) {") < m07_deferred_write.index(
    "else if (!buffer_cache.mutex.try_lock()) {")
assert m07_deferred_write.index("else if (!buffer_cache.mutex.try_lock()) {") < m07_deferred_write.index(
    "if (gpu_memory->EnqueueDeferredCPUWrite(addr, size)) return false;")
assert m07_deferred_write.count("::Eden::Performance::GuestCacheLock(buffer_cache.mutex, false);")==2
# The shipping batch invalidation claims the whole buffer batch once, before
# any BufferCache write, and keeps both owner-witness gates.
assert "::Eden::BufferPages::NeverRegistered(addr, size)" in m07_active_batch
assert "::Eden::ImagePages::NeverHeld(addr, size)" in m07_active_batch
assert m07_active_batch.count("buffer_cache.ClaimCpuWrites(ranges);")==1
assert m07_active_batch.index("buffer_cache.ClaimCpuWrites(ranges);") < m07_active_batch.index(
    "buffer_cache.WriteMemory(addr, size);")
assert m07_active_batch.index("buffer_cache.WriteMemory(addr, size);") < m07_active_batch.rindex(
    "pipeline_cache.InvalidateRegion(addr, size);")
print("ENCORE_M07_MAINTAINED_VULKAN_PARITY_PASS current_variants=1 draw_guards=4 display_remap=1 deferred_write=1 cache_invalidation=1 unmap=1")

# M08: DEV G20 DMA source plus two exact former bridge flush insertions.
g20_dev_dma = (root/"vendor/encore-active/eden/src/video_core/dma_pusher_dev.cpp").read_text()
m08_entry = "void DmaPusher::DispatchCalls() {"
m08_fence = "    system.GPU().OnCommandListEnd();"
assert g20_dev_dma.count(m08_entry) == g20_dev_dma.count(m08_fence) == 1
expected_m08 = g20_dev_dma.replace(
    m08_entry, m08_entry + "\n    memory_manager.FlushCaching();").replace(
    m08_fence, "    memory_manager.FlushCaching();\n" + m08_fence)
assert maintained_m08.read_text() == expected_m08, "M08 maintained DEV DMA source drift"
assert 'configure_file("${EDEN_DEFERRED_DMA_SOURCE}"' in code
assert 'write_derived("${PORT_BUILD_DIR}/dma_pusher_deferred.cpp"' not in code
assert '"${EDEN_MAINTAINED_GPU_DMA}"' in code
assert 'list(APPEND video_sources "${EDEN_MAINTAINED_GPU_DMA}" "${EDEN_MAINTAINED_GPU_PULLER}")' in base
print("ENCORE_M08_MAINTAINED_DMA_PARITY_PASS")

# M09-M11: parity oracles; no source rewriting in CMake.
original_m09 = (root/"vendor/sources/eden/src/video_core/engines/maxwell_dma.cpp").read_text()
anchor_m09 = "void MaxwellDMA::Launch() {"
assert original_m09.count(anchor_m09) == 1, "M09 original anchor drift"
expected_m09 = original_m09.replace(anchor_m09,
    anchor_m09 + "\n    memory_manager.FlushCaching();")
assert maintained_m09.read_text() == expected_m09, "M09 maintained source parity drift"
assert 'configure_file("${EDEN_DEFERRED_MAXWELL_SOURCE}"' in code
assert 'write_derived("${PORT_BUILD_DIR}/maxwell_dma_deferred.cpp"' not in code
print("ENCORE_M09_MAINTAINED_ENGINE_PARITY_PASS")

original_m10 = (root/"vendor/sources/eden/src/video_core/engines/kepler_compute.cpp").read_text()
anchor_m10 = "void KeplerCompute::ProcessLaunch() {"
assert original_m10.count(anchor_m10) == 1, "M10 original anchor drift"
expected_m10 = original_m10.replace(anchor_m10,
    anchor_m10 + "\n    memory_manager.FlushCaching();")
assert maintained_m10.read_text() == expected_m10, "M10 maintained source parity drift"
assert 'configure_file("${EDEN_DEFERRED_KEPLER_SOURCE}"' in code
assert 'write_derived("${PORT_BUILD_DIR}/kepler_compute_deferred.cpp"' not in code
print("ENCORE_M10_MAINTAINED_ENGINE_PARITY_PASS")

original_m11 = (root/"vendor/sources/eden/src/video_core/engines/engine_upload.cpp").read_text()
anchor_m11 = "void State::ProcessData(std::span<const u8> read_buffer) {"
assert original_m11.count(anchor_m11) == 1, "M11 original anchor drift"
expected_m11 = original_m11.replace(anchor_m11,
    anchor_m11 + "\n    memory_manager.FlushCaching();")
# Lichii nx2 native tiling extends SwizzleSubrect with a layout selector.
# Encore's guest bridge must retain BOTH that reviewed NS2 argument and the
# M11 cache-coherency flush; accepting either change alone would hide a
# regression in the other contract.
m11_swizzle_old = """                                       regs.dest.BlockDepth(), regs.line_length_in);"""
m11_swizzle_native = """                                       regs.dest.BlockDepth(), regs.line_length_in,
                                       memory_manager.UsesNativeTiling());"""
assert expected_m11.count(m11_swizzle_old) == 1, "M11 pinned swizzle anchor drift"
expected_m11 = expected_m11.replace(m11_swizzle_old, m11_swizzle_native)
maintained_m11_text = maintained_m11.read_text()
assert maintained_m11_text == expected_m11, "M11 maintained source parity drift"
assert maintained_m11_text.count("memory_manager.FlushCaching();") == 1
assert maintained_m11_text.count("memory_manager.UsesNativeTiling()") == 1
assert 'configure_file("${EDEN_DEFERRED_UPLOAD_SOURCE}"' in code
assert 'write_derived("${PORT_BUILD_DIR}/engine_upload_deferred.cpp"' not in code
print("ENCORE_M11_MAINTAINED_ENGINE_PARITY_PASS")

pins={
    "video_core/memory_manager.h":["    void FlushCaching();","    Core::System& system;"],
    "video_core/memory_manager.cpp":['#include "memory_manager.h"',"void MemoryManager::FlushCaching() {"],
    "video_core/engines/maxwell_dma.cpp":["void MaxwellDMA::Launch() {"],
    "video_core/engines/engine_upload.cpp":["void State::ProcessData(std::span<const u8> read_buffer) {"],
    "video_core/engines/kepler_compute.cpp":["void KeplerCompute::ProcessLaunch() {"],
    "video_core/dma_pusher.cpp":["void DmaPusher::DispatchCalls() {","    system.GPU().OnCommandListEnd();"],
}
for file, anchors in pins.items():
    text=(root/"vendor/sources/eden/src"/file).read_text()
    for needle in anchors:assert needle in text,(file,needle)
vk=(root/"vendor/encore-active/eden/src/video_core/renderer_vulkan/vulkan_rasterizer.cpp").read_text()
for needle in ("bool RasterizerVulkan::OnCPUWrite(DAddr addr, u64 size) {",
               "GuestCacheLock(buffer_cache.mutex, false)",
               "GuestCacheLock(texture_cache.mutex, true)"):
    assert needle in vk,needle
with tempfile.TemporaryDirectory(prefix="encore-bridge-config-") as d:
    subprocess.run(["cmake","-P",str(bridge)],cwd=d,check=True,
                   timeout=20,capture_output=True,text=True)
# Configure the development CMake path using dummy host targets. This
# exercises current canonical source selection without the native SDK or a
# console build. Each profile is configured through the real bridge file.
with tempfile.TemporaryDirectory(prefix="encore-bridge-on-") as d:
    fake=Path(d)
    (fake/"empty.cpp").write_text("int bridge_host_stub() { return 0; }\n")
    core_root=root/"vendor/encore-active/eden/src/core"
    assert 'set(EDEN_NATIVE_GUEST_SOURCE "${EDEN_NATIVE_MEMORY_ROOT}/memory_native_a32.cpp")' in base
    assert 'set(EDEN_NATIVE_GUEST_SOURCE "${EDEN_NATIVE_MEMORY_ROOT}/memory_native_standard.cpp")' in base
    assert 'set_property(SOURCE "${EDEN_NATIVE_GUEST_SOURCE}" TARGET_DIRECTORY core' in base
    def configure_bridge(mode):
        stage_dir=fake/("stage-"+mode)
        stage_dir.mkdir()
        native_name="memory_native_a32.cpp" if mode=="a32" else "memory_native_standard.cpp"
        native_path=core_root/native_name
        project=r'''cmake_minimum_required(VERSION 3.24)
project(InactiveBridgeConfigure LANGUAGES CXX)
set(PS5_NATIVE ON)
set(EDEN_PS5_VULKAN ON)
set(EDEN_DEV_PROFILE ON)
set(EDEN_GUEST_WRITE_BRIDGE_DEV ON CACHE BOOL "" FORCE)
set(PORT_ROOT "__ROOT__")
set(EDEN_PORT_DIR "__ROOT__/headless")
set(PROJECT_SOURCE_DIR "__ROOT__/vendor/sources/eden")
set(PORT_BUILD_DIR "__STAGE__")
set(EDEN_MAINTAINED_GPU_DMA "__ROOT__/vendor/encore-active/eden/src/video_core/dma_pusher_dev.cpp")
set(EDEN_A32_FASTMEM __A32__)
set(EDEN_NATIVE_GUEST_SOURCE "__NATIVE__")
add_library(video_core STATIC "${CMAKE_CURRENT_SOURCE_DIR}/empty.cpp")
add_library(core STATIC "${CMAKE_CURRENT_SOURCE_DIR}/empty.cpp")
set_property(TARGET core PROPERTY SOURCES "${EDEN_NATIVE_GUEST_SOURCE}")
set_property(TARGET video_core PROPERTY SOURCES
    "memory_manager.cpp"
    "${PORT_BUILD_DIR}/vulkan_rasterizer.cpp"
    "${EDEN_MAINTAINED_GPU_DMA}"
    "engines/maxwell_dma.cpp"
    "engines/kepler_compute.cpp"
    "engines/engine_upload.cpp")
include("__BRIDGE__")
get_target_property(eden_selected_core core SOURCES)
list(FIND eden_selected_core "${EDEN_NATIVE_GUEST_SOURCE}" eden_old_idx)
list(FIND eden_selected_core "${EDEN_DEFERRED_CPU_SOURCE}" eden_new_idx)
if(NOT eden_old_idx EQUAL -1 OR eden_new_idx EQUAL -1)
    message(FATAL_ERROR "DEV memory profile selection drift")
endif()
get_source_file_property(eden_defs "${EDEN_DEFERRED_CPU_SOURCE}"
    TARGET_DIRECTORY core COMPILE_DEFINITIONS)
if(NOT eden_defs MATCHES "PS5_NATIVE=1")
    message(FATAL_ERROR "M12 DEV source lost native per-TU define")
endif()
'''
        project=(project.replace("__ROOT__",str(root))
                 .replace("__STAGE__",str(stage_dir))
                 .replace("__A32__","ON" if mode=="a32" else "OFF")
                 .replace("__NATIVE__",str(native_path))
                 .replace("__BRIDGE__",str(bridge)))
        (fake/"CMakeLists.txt").write_text(project)
        result=subprocess.run(["cmake","-S",str(fake),"-B",str(fake/("build-"+mode))],
                              capture_output=True,text=True,timeout=45)
        if result.returncode:
            print(result.stdout[-3500:])
            print(result.stderr[-3500:])
            raise AssertionError("native ON CMake source translation failed: "+mode)
        return stage_dir

    stage=configure_bridge("standard")
    a32_stage=configure_bridge("a32")
    sources={p.name:p.read_text() for p in stage.iterdir() if p.is_file()}
    for name in ("memory_manager_deferred.cpp","vulkan_rasterizer_deferred.cpp",
                 "dma_pusher_deferred.cpp","maxwell_dma_deferred.cpp",
                 "kepler_compute_deferred.cpp","engine_upload_deferred.cpp"):
        assert name in sources and len(sources[name])>200,name
    mm=sources["memory_manager_deferred.cpp"]
    assert mm == maintained_m06.read_text(), "M06 staged source differs from maintained cpp"
    assert not (stage/"dma_pusher.cpp").exists(), "M08 must not rely on a synthetic DMA source"
    assert "deferred_cpu_write_queue.Enqueue(core, address, size)" in mm
    assert "rasterizer->OnCPUWrite(address, size)" in mm
    assert "dirty[core].Collect(address, size)" in mm
    vk=sources["vulkan_rasterizer_deferred.cpp"]
    assert vk == maintained_m07.read_text(), "M07 configured Vulkan source differs from maintained variant"
    assert vk.count("EnqueueDeferredCPUWrite(addr, size)") == 1
    shipping_vk=m07_active
    assert shipping_vk.count("GuestCacheLock(texture_cache.mutex, true)") >= 2
    assert "GuestCacheLock(buffer_cache.mutex, false)" in shipping_vk
    assert vk.count("GuestCacheLock(texture_cache.mutex, true)") == 1
    assert vk.count("GuestCacheLock texture_wait(texture_cache.mutex, true)") == 1
    assert "texture_cache.mutex.try_lock()" not in vk
    assert "!::Eden::GpuDeferredWrite::replaying_guest_write" in vk
    assert "std::lock_guard lock{buffer_cache.mutex, std::adopt_lock};" in vk
    assert "std::lock_guard lock{texture_cache.mutex, std::adopt_lock};" in vk
    assert sources["dma_pusher_deferred.cpp"] == maintained_m08.read_text()
    assert sources["maxwell_dma_deferred.cpp"] == maintained_m09.read_text()
    assert sources["kepler_compute_deferred.cpp"] == maintained_m10.read_text()
    assert sources["engine_upload_deferred.cpp"] == maintained_m11.read_text()
    h=(stage/"include/video_core/memory_manager.h").read_text()
    assert h == maintained_m04.read_text()
    assert "GpuDeferredWrite::Queue deferred_cpu_write_queue" in h
    assert 'write_derived("' not in code
    assert 'set(bridge_cpu_source "${EDEN_NATIVE_GUEST_SOURCE}")' in code
    assert 'list(APPEND bridge_core_sources "${EDEN_DEFERRED_CPU_SOURCE}")' in code
    assert 'set_property(SOURCE "${EDEN_DEFERRED_CPU_SOURCE}" TARGET_DIRECTORY core' in code
    assert (a32_stage/"vulkan_rasterizer_deferred.cpp").read_text() == maintained_m07.read_text()
    assert (a32_stage/"dma_pusher_deferred.cpp").read_text() == maintained_m08.read_text()
    print("ENCORE_M12_REAL_SELECTOR_BOTH_PROFILES_PASS per_tu_native_define=1")

    guest=(core_root/"memory_native_standard_deferred.cpp").read_text()
    a32_guest=(core_root/"memory_native_a32_deferred.cpp").read_text()
    assert a32_guest != guest, "M12 ignored selected A32 memory variant"
    a32_guard="process.IsApplication() && !process.Is64Bit() && Settings::IsFastmemEnabled()"
    normal_guard="process.IsApplication() && Settings::IsFastmemEnabled()"
    assert a32_guest.count(a32_guard) == 1
    assert guest.count(normal_guard) == 1
    assert a32_guest.replace(a32_guard, normal_guard) == guest, \
        "M12 A32/standard divergence beyond intended fastmem guard"
    for token in ("ScopedGuestWriteOrigin guest_origin",
                  "ScopedGuestStoreIntent store_intent;",
                  "ScopedGuestCacheMaintenanceIntent maintenance_intent;",
                  "ShouldLogUnmappedAccess()",
                  "thread_local Common::ScratchBuffer<u32> read_scratch;",
                  "std::numeric_limits<u64>::max() - GetInteger(base)"):
        assert a32_guest.count(token) == guest.count(token) == (5 if token=="ScopedGuestStoreIntent store_intent;" else 2 if token=="ScopedGuestCacheMaintenanceIntent maintenance_intent;" else 11 if token=="ShouldLogUnmappedAccess()" else 1), \
            ("M12 lost shared native contract", token)
    print("ENCORE_M12_BOTH_NATIVE_MEMORY_PROFILES_PASS default=1 a32=1 bridge_disabled_by_default=1")

    # The maintained native and DEV guest-memory variants are full sources
    # now; no legacy memory.cpp transform is part of the build. Keep the
    # production guards on both native owners and verify the deferred owners
    # retain the complete deferred-write contract.
    native_standard=(core_root/"memory_native_standard.cpp").read_text()
    native_a32_text=(core_root/"memory_native_a32.cpp").read_text()
    assert native_a32_text.replace(a32_guard, normal_guard) == native_standard
    native_walk_guard=("        if (current_page_table == nullptr ||\n"
                       "            !AddressSpaceContains(*current_page_table, addr, size)) {")
    native_span_guard=("        if (!size || current_page_table == nullptr ||\n"
                       "            !AddressSpaceContains(*current_page_table, addr, size)) return nullptr;")
    for label, text in (("standard", native_standard), ("a32", native_a32_text)):
        assert text.count("ShouldLogUnmappedAccess()") == 11, label
        assert text.count(native_walk_guard) == 1, ("PS5 null-page-table crash guard", label)
        assert text.count(native_span_guard) == 1, ("PS5 early audio GetSpan guard", label)
        assert text.count("bool Memory::ReadyForAudioRead() const noexcept") == 1, label
        assert text.count("#if defined(PS5_NATIVE) && defined(EDEN_NS2_SPARSE_BACKING)") == 3, label
        assert text.count("IsDirectBackingAlias(") == 5, label
    for label, text in (("standard", guest), ("a32", a32_guest)):
        assert text.count("ShouldLogUnmappedAccess()") == 11, label
        assert text.count("thread_local Common::ScratchBuffer<u32> read_scratch;") == 1, label
        assert text.count("std::numeric_limits<u64>::max() - GetInteger(base)") == 1, label
        assert text.count("system.GPU().OnCPUWrite(address, size)") == 1, label
    print("ENCORE_FOUR_NATIVE_GUEST_MEMORY_VARIANTS_PARITY_PASS")

    dirty_h=(stage/"deferred-core/core/gpu_dirty_memory_manager.h").read_text()
    assert dirty_h == maintained_dirty.read_text()
    assert dirty_h.count("void Collect(PAddr address, size_t size) {") == 1
    assert "void Collect(PAddr address, size_t size) {\n        std::scoped_lock lk(guard);" in dirty_h
    assert "std::scoped_lock lk(guard);\n                    back_buffer.emplace_back(tmp);" not in dirty_h
    assert '#include "core/gpu_dirty_memory_manager.h"' in mm
    # Compile the historically equivalent maintained GPU-dirty collector
    # against a minimal pinned-page-size shim under ASan and UBSan.
    stub=stage/"fixture/core"
    stub.mkdir(parents=True,exist_ok=True)
    (stub/"device_memory_manager.h").write_text(
        "#pragma once\n#include <cstddef>\n#include <cstdint>\n"
        "using PAddr = std::uint64_t;\nusing u32 = std::uint32_t;\n"
        "using u64 = std::uint64_t;\n"
        "namespace Core { inline constexpr std::size_t DEVICE_PAGEBITS = 12; }\n"
    )
    stress = r'''
#include "core/gpu_dirty_memory_manager.h"
#include <array>
#include <atomic>
#include <cassert>
#include <cstdint>
#include <functional>
#include <thread>
#include <vector>
int main() {
    static constexpr unsigned Cores=4, Writes=400;
    Core::GPUDirtyMemoryManager dirty;
    std::array<std::atomic<bool>,Cores> finished{};
    std::vector<unsigned char> seen(Cores*Writes,0);
    auto receive = [&](PAddr a, std::size_t length) {
        assert(a>=2048 && a%2048==0 && length==64);
        const auto index=a/2048-1;
        assert(index<seen.size());
        ++seen[index];
    };
    std::function<void(PAddr,std::size_t)> callback=receive;
    std::vector<std::thread> writers;
    for(unsigned core=0;core<Cores;++core) writers.emplace_back([&,core] {
        for(unsigned i=0;i<Writes;++i) {
            const auto address=std::uint64_t(core*Writes+i+1)*2048;
            dirty.Collect(address,64);
            if((i%11)==0) std::this_thread::yield();
        }
        finished[core].store(true,std::memory_order_release);
    });
    while(true) {
        dirty.Gather(callback);
        bool all=true;
        for(auto& done:finished) all &= done.load(std::memory_order_acquire);
        if(all) break;
        std::this_thread::yield();
    }
    for(auto& w:writers) w.join();
    dirty.Gather(callback);
    for(unsigned i=0;i<seen.size();++i) assert(seen[i]!=0);

    // Same-region disjoint writes must union their 64-byte dirty masks.
    Core::GPUDirtyMemoryManager blocks;
    std::vector<std::thread> union_writers;
    for(unsigned c=0;c<4;++c) union_writers.emplace_back([&,c] {
        for(unsigned j=0;j<8;++j) blocks.Collect(0x200000+c*512+j*64,64);
    });
    for(auto& w:union_writers) w.join();
    std::vector<std::pair<PAddr,std::size_t>> combined;
    std::function<void(PAddr,std::size_t)> union_callback =
        [&](PAddr a,std::size_t n){combined.emplace_back(a,n);};
    blocks.Gather(union_callback);
    assert(combined.size()==1);
    assert(combined[0].first==0x200000 && combined[0].second==2048);
}
'''
    cpp=stage/"dirty_collector_stress.cpp"
    binary=stage/"dirty_collector_stress"
    cpp.write_text(stress)
    subprocess.run(["clang++","-std=c++20","-O1","-g","-pthread",
                    "-Wall","-Wextra","-Werror","-fsanitize=address,undefined",
                    "-fno-sanitize-recover=all",
                    "-I",str(stage/"deferred-core"),"-I",str(stage/"fixture"),
                    str(cpp),"-o",str(binary)],
                   check=True,timeout=45)
    subprocess.run([str(binary)],check=True,timeout=45)
    print("DEFERRED_GPU_DIRTY_STRESS_PASS producers=4 regions=1600 live_gather=1 mask_union=32")

print("NATIVE_GUEST_WRITE_BRIDGE_SOURCE_PASS default_off=1 dev_on_translations=6 no_runtime_enable=1")
