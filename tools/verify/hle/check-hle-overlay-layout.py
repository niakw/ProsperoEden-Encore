#!/usr/bin/env python3
"""Verify source/prepare/test boundaries for maintained HLE overrides.

Only reads versioned files; never modifies source or builds production objects.
"""
from pathlib import Path
import hashlib

root = Path(__file__).resolve().parents[3]
cmake = (root / "headless/CMakeLists.txt").read_text()
module = (root / "vendor/encore-active/eden/native-hle-overrides.cmake").read_text()
workflow = (root / ".github/workflows/encore-core-preflight.yml").read_text()
assert "python3 -B tools/verify/hle/check-hle-overlay-layout.py" in workflow
assert cmake.count('include("${PORT_ROOT}/vendor/encore-active/eden/native-hle-overrides.cmake")') == 1
assert 'write_derived("${PORT_BUILD_DIR}/k_thread.cpp"' not in cmake
assert 'file(READ "${PROJECT_SOURCE_DIR}/src/core/hle/kernel/k_thread.cpp"' not in cmake
assert not any(
    line.lstrip().startswith(("file(READ", "string(REPLACE", "write_derived("))
    for line in module.splitlines()
)
assert module.count("function(encore_replace_core_source pinned relative)") == 1
assert module.count("function(encore_replace_video_source pinned relative)") == 1

def function_body(name: str) -> str:
    start = f"function({name} pinned relative)"
    assert module.count(start) == 1, name
    body = module.split(start, 1)[1].split("endfunction()", 1)[0]
    return body

core_replace = function_body("encore_replace_core_source")
video_replace = function_body("encore_replace_video_source")
for body, target in ((core_replace, "core"), (video_replace, "video_core")):
    assert body.count(f"get_target_property(sources {target} SOURCES)") == 1
    assert body.count("list(FIND sources") == 2
    assert 'list(FIND sources "${pinned}" pinned_index)' in body
    assert 'list(FIND sources "${maintained}" active_index)' in body
    assert body.count("list(REMOVE_ITEM sources") == 1
    assert body.count("list(APPEND sources") == 1
    assert "Duplicate " in body
    assert "source owner moved or missing:" in body
    assert "pinned_index EQUAL -1 AND active_index EQUAL -1" in body
    assert "NOT pinned_index EQUAL -1 AND NOT active_index EQUAL -1" in body
    assert body.index('list(FIND sources "${pinned}" pinned_index)') < body.index("list(REMOVE_ITEM sources")
    assert body.index("list(REMOVE_ITEM sources") < body.index("list(APPEND sources")
assert "if(EDEN_BLOCKING_GUEST_CONTEXT_LOCKS)" in module
assert "if(PS5_NATIVE)" in module
assert 'target_include_directories(core BEFORE PUBLIC "${_encore_sync_root}")' in module

thread_root = root / "vendor/encore-active/eden/src/core/hle/kernel"
sync_root = root / "vendor/encore-active/eden/src/core/hle/kernel"
for relative in (
    "k_thread.cpp", "k_thread.h", "k_slab_heap.h", "k_scheduler.cpp",
    "slab_helpers.h", "k_worker_task_manager.h",
    "k_condition_variable.cpp", "k_address_arbiter.cpp",
    "svc/svc_condition_variable.cpp", "svc/svc_address_arbiter.cpp",
    "svc/svc_synchronization.cpp", "svc/svc_thread.cpp",
):
    assert (thread_root / relative).is_file(), ("missing maintained source", relative)
    assert relative.split("/")[-1] in module, ("missing CMake selection", relative)
assert (sync_root / "k_synchronization_object.h").is_file()

pinned = (root / "vendor/sources/eden/src/core/hle/kernel/k_thread.cpp").read_text()
active = (thread_root / "k_thread.cpp").read_text()
old = """        // Acquire the scheduler lock.
        KScopedSchedulerLock sl{kernel};

        // Signal.
        m_signaled = true;
        KSynchronizationObject::NotifyAvailable(kernel);

        // Close the thread.
        this->Close(kernel);"""
fixed = """        {
            KScopedSchedulerLock sl{kernel};
            m_signaled = true;
            KSynchronizationObject::NotifyAvailable(kernel);
        }

        // Finalization may block; scheduling must be enabled here.
        this->Close(kernel);"""
assert pinned.count(old) == 1
# The maintained wait lifecycle also publishes the wait queue before the
# state transition. Check both narrow deviations from the pinned source.
wait_before = """    void KThread::BeginWait(KernelCore& kernel, KThreadQueue* queue) {
        // Set our state as waiting.
        this->SetState(kernel, ThreadState::Waiting);

        // Set our wait queue.
        m_wait_queue = queue;
    }"""
wait_after = """    void KThread::BeginWait(KernelCore& kernel, KThreadQueue* queue) {
        // Publish the wait queue before exposing the waiting state.
        // A scheduler state-change observer must not see a waiting thread
        // with no queue to route its wakeup/cancellation to.
        m_wait_queue = queue;
        this->SetState(kernel, ThreadState::Waiting);
    }"""
assert pinned.count(wait_before) == 1
notify_before = "    void KThread::NotifyAvailable(KernelCore& kernel, KSynchronizationObject* signaled_object, Result wait_result) {\n        // Lock the scheduler.\n        KScopedSchedulerLock sl(kernel);\n        // If we're waiting, notify our queue that we're available.\n        if (this->GetState() == ThreadState::Waiting) {\n            m_wait_queue->NotifyAvailable(kernel, this, signaled_object, wait_result);\n        }\n    }"
notify_after = "    void KThread::NotifyAvailable(KernelCore& kernel, KSynchronizationObject* signaled_object, Result wait_result) {\n        // Lock the scheduler.\n        KScopedSchedulerLock sl(kernel);\n        // If we're waiting, notify our queue that we're available.\n        if (this->GetState() == ThreadState::Waiting) {\n            if (m_wait_queue == nullptr) {\n                ASSERT_MSG(false, \"wait_queue is nullptr!\");\n                return;\n            }\n            m_wait_queue->NotifyAvailable(kernel, this, signaled_object, wait_result);\n        }\n    }"
cancel_before = "    void KThread::CancelWait(KernelCore& kernel, Result wait_result, bool cancel_timer_task) {\n        // Lock the scheduler.\n        KScopedSchedulerLock sl(kernel);\n        // If we're waiting, notify our queue that we're available.\n        if (this->GetState() == ThreadState::Waiting) {\n            m_wait_queue->CancelWait(kernel, this, wait_result, cancel_timer_task);\n        }\n    }"
cancel_after = "    void KThread::CancelWait(KernelCore& kernel, Result wait_result, bool cancel_timer_task) {\n        // Lock the scheduler.\n        KScopedSchedulerLock sl(kernel);\n        // If we're waiting, notify our queue that we're available.\n        if (this->GetState() == ThreadState::Waiting) {\n            if (m_wait_queue == nullptr) {\n                ASSERT_MSG(false, \"wait_queue is nullptr!\");\n                return;\n            }\n            m_wait_queue->CancelWait(kernel, this, wait_result, cancel_timer_task);\n        }\n    }"
assert pinned.count(notify_before) == pinned.count(cancel_before) == 1
# A no-op state transition must not publish an identical atomic state.
state_before = "        const ThreadState old_state = m_thread_state.load(std::memory_order_relaxed);\n        m_thread_state.store(\n            static_cast<ThreadState>((old_state & ~ThreadState::Mask) | (state & ThreadState::Mask)),\n            std::memory_order_relaxed);\n        if (m_thread_state.load(std::memory_order_relaxed) != old_state) {\n            KScheduler::OnThreadStateChanged(kernel, this, old_state);\n        }"
state_after = "        const ThreadState old_state = m_thread_state.load(std::memory_order_relaxed);\n        const ThreadState next_state = static_cast<ThreadState>(\n            (old_state & ~ThreadState::Mask) | (state & ThreadState::Mask));\n        // Scheduler lock serializes state transitions. Avoid an atomic store\n        // and second atomic load for an unchanged runnable/waiting state.\n        if (next_state != old_state) {\n            m_thread_state.store(next_state, std::memory_order_relaxed);\n            KScheduler::OnThreadStateChanged(kernel, this, old_state);\n        }"
# Suspend flag updates already check whether scheduler notification is necessary.
# Their relaxed atomic store must follow the same non-noop condition.
update_before = """    void KThread::UpdateState(KernelCore& kernel) {
        ASSERT(KScheduler::IsSchedulerLockedByCurrentThread(kernel));

        // Set our suspend flags in state.
        const ThreadState old_state = m_thread_state.load(std::memory_order_relaxed);
        const auto new_state =
            static_cast<ThreadState>(this->GetSuspendFlags()) | (old_state & ThreadState::Mask);
        m_thread_state.store(new_state, std::memory_order_relaxed);

        // Note the state change in scheduler.
        if (new_state != old_state) {
            KScheduler::OnThreadStateChanged(kernel, this, old_state);
        }
    }"""
update_after = """    void KThread::UpdateState(KernelCore& kernel) {
        ASSERT(KScheduler::IsSchedulerLockedByCurrentThread(kernel));

        // Set our suspend flags in state.
        const ThreadState old_state = m_thread_state.load(std::memory_order_relaxed);
        const auto new_state =
            static_cast<ThreadState>(this->GetSuspendFlags()) | (old_state & ThreadState::Mask);

        // The scheduler lock serializes updates. Avoid a redundant relaxed
        // atomic store when the suspend flags already match the requested state.
        if (new_state != old_state) {
            m_thread_state.store(new_state, std::memory_order_relaxed);
            // Note the actual state change in scheduler.
            KScheduler::OnThreadStateChanged(kernel, this, old_state);
        }
    }"""
assert pinned.count(update_before) == 1
assert pinned.count(state_before) == 1
finalize_before = """    void KThread::Finalize(KernelCore& kernel) {
        // If the thread has an owner process, unregister it."""
finalize_after = """    void KThread::Finalize(KernelCore& kernel) {
        // A starter may exit without issuing the IPC that normally releases
        // these retained worker references.
        for (KThread* thread : m_pending_started_threads) {
            thread->Close(kernel);
        }
        m_pending_started_threads.clear();

        // If the thread has an owner process, unregister it."""
# NS1 homebrew TLS ABI: older libnx NROs retain a pointer at TLS+0x108;
# the maintained runtime suppresses the newer CPU-time write only for those
# untitled NS1 application processes. Preserve the exact native guard and the
# bounded Linux-only first-thread observation while retaining full file parity.
tls_before = """    void KThread::UpdateTlsThreadCpuTime(KernelCore& kernel, s64 switch_tick) {
        if (!this->IsUserThread()) {
            return;
        }
        if (m_tls_address == 0) {
            return;
        }

        const s64 value = this->GetCpuTime() - switch_tick;
        auto& memory = this->GetOwnerProcess()->GetMemory();
        memory.Write64(m_tls_address + offsetof(ThreadLocalRegion, thread_cpu_time), static_cast<u64>(value));
    }

"""
tls_after = """    void KThread::UpdateTlsThreadCpuTime(KernelCore& kernel, s64 switch_tick) {
        if (!this->IsUserThread()) {
            return;
        }
        if (m_tls_address == 0) {
            return;
        }

        // Older libnx NROs keep thread-local pointer slots beginning at
        // TLS+0x108. Updating Horizon's newer thread_cpu_time field at
        // exactly that address replaces slot zero with an elapsed-tick
        // value, which the homebrew later dereferences as a guest pointer.
        // Preserve the kernel field for NS2 and titled NS1 applications;
        // NROs use the default metadata program ID 0 on the active loader.
        // This is a process-ABI compatibility decision, not a game list.
        auto* const owner = this->GetOwnerProcess();
#ifndef PS5_NATIVE
        // Discriminate a kernel TLS+0x108 write from a guest TLS write. Only
        // the first scheduled user thread is sampled. No guest state change.
        static std::atomic_flag first_tls_policy = ATOMIC_FLAG_INIT;
        if (owner != nullptr &&
            !first_tls_policy.test_and_set(std::memory_order_relaxed)) {
            auto& guest_mem = owner->GetMemory();
            const auto slot = m_tls_address + offsetof(ThreadLocalRegion, thread_cpu_time);
            const bool mapped = guest_mem.IsValidVirtualAddressRange(slot, sizeof(u64));
            const bool skip = !owner->IsSwitch2() && owner->IsApplication() &&
                              owner->GetProgramId() == 0;
            LOG_ERROR(Kernel,
                      "EDEN_NS1_TLS_POLICY program={:#x} application={} switch2={} "
                      "tls={:#x} slot108={:#x} mapped={} old_value={:#x} "
                      "skip_kernel_write={} cpu_time={} switch_tick={}",
                      owner->GetProgramId(), owner->IsApplication(),
                      owner->IsSwitch2(), GetInteger(m_tls_address), GetInteger(slot),
                      mapped, mapped ? guest_mem.Read64(slot) : 0,
                      skip, this->GetCpuTime(), switch_tick);
        }
#endif
        if (owner == nullptr ||
            (!owner->IsSwitch2() && owner->IsApplication() && owner->GetProgramId() == 0)) {
            return;
        }

        const s64 value = this->GetCpuTime() - switch_tick;
        auto& memory = owner->GetMemory();
        memory.Write64(m_tls_address + offsetof(ThreadLocalRegion, thread_cpu_time), static_cast<u64>(value));
    }

"""
assert pinned.count(tls_before) == 1
assert active.count(tls_after) == 1
expected_thread = (pinned.replace(old, fixed).replace(wait_before, wait_after)
                   .replace(notify_before, notify_after)
                   .replace(cancel_before, cancel_after)
                   .replace(state_before, state_after)
                   .replace(update_before, update_after)
                    .replace(tls_before, tls_after))
assert expected_thread.count(finalize_before) == 1
expected_thread = expected_thread.replace(finalize_before, finalize_after, 1)
assert active == expected_thread, "Unexpected maintained KThread drift"
assert "m_pending_started_threads.clear();" in active
print("HLE_NS2_STARTED_THREAD_FINALIZE_SUCCESSOR_PASS upstream=3140648")
slab_pinned = (root / "vendor/sources/eden/src/core/hle/kernel/slab_helpers.h").read_text()
slab_active = (thread_root / "slab_helpers.h").read_text()
slab_before = """        Free(kernel, static_cast<Derived*>(this));
        if (is_initialized) {
            Derived::PostDestroy(kernel, arg);
        }"""
slab_after = """        if (is_initialized) {
            Derived::PostDestroy(kernel, arg);
        }
        Free(kernel, static_cast<Derived*>(this));"""
assert slab_pinned.count(slab_before) == 2
# The maintained slab index helpers now use the actual KernelCore accessor
# and KSlabHeap::GetObjectIndex ABI in all three template variants.
index_before = "return kernel.SlabHeap<Derived>().GetIndex(static_cast<const Derived*>(this));"
index_other = "return SlabHeap<Derived>(kernel).GetObjectIndex(static_cast<const Derived*>(this));"
index_after = "return kernel.SlabHeap<Derived>().GetObjectIndex(static_cast<const Derived*>(this));"
assert slab_pinned.count(index_before) == 1
assert slab_pinned.count(index_other) == 2
expected_slab = (slab_pinned.replace(slab_before, slab_after)
                 .replace(index_before, index_after)
                 .replace(index_other, index_after))
# Vendor #111 (upstream Lichii #1574 / Eglantine eb579d2) fixes a
# separate KProcess use-after-free: IsInitialized() must not be confused
# with whether an object actually entered the global linked list.
# Admit ONLY the exact reviewed slab raw Git blob, then rewind that one
# additional hunk to retain the full historical source equivalence oracle.
def git_blob_bytes(raw: bytes) -> str:
    return hashlib.sha1(b"blob " + str(len(raw)).encode() + bytes([0]) + raw).hexdigest()
old_slab_blob = "3fa5e0aae7cb1107a3fc05add821af286539bf54"
new_slab_blob = "d072240982af1fca0d571f424ddf1067e25863d3"
raw_slab_blob = git_blob_bytes(slab_active.encode())
if raw_slab_blob == new_slab_blob:
    old_unlink = "if (is_initialized) {\n            kernel.ObjectListContainer().Unregister(this);"
    new_unlink = (
        "// Process load can fail before initialization. Remove only objects\n"
        "        // that were really inserted, even when IsInitialized() is false.\n"
        "        // Conversely, do not unregister an initialized object that was never\n"
        "        // linked after a failed load. Lichii #1574 / Eglantine eb579d2.\n"
        "        if (this->is_linked()) {\n"
        "            kernel.ObjectListContainer().Unregister(this);\n"
        "        }\n"
        "        if (is_initialized) {"
    )
    assert slab_active.count(new_unlink) == 1, "Reviewed linked-list UAF hunk moved"
    previous_slab = slab_active.replace(new_unlink, old_unlink, 1)
    assert git_blob_bytes(previous_slab.encode()) == old_slab_blob
    assert previous_slab == expected_slab, "Post-KProcess HLE slab reconstruction drift"
    print("HLE_KPROCESS_LINKED_SLAB_REVIEWED_SOURCE_PASS historic_oracle=unchanged")
else:
    assert raw_slab_blob == old_slab_blob, "Unreviewed maintained slab helper drift"
    assert slab_active == expected_slab, "Unexpected maintained slab helper drift"
assert slab_active.count(index_after) == 3
worker_pinned = (root / "vendor/sources/eden/src/core/hle/kernel/k_worker_task_manager.h").read_text()
worker_active = (thread_root / "k_worker_task_manager.h").read_text()
worker_old = "    KWorkerTaskManager();"
worker_new = "    KWorkerTaskManager();\n    void WaitForRequests() { m_waiting_thread.WaitForRequests(); }"
assert worker_pinned.count(worker_old) == 1
assert worker_active == worker_pinned.replace(worker_old, worker_new)
assert "configure_file(" in module and "COPYONLY)" in module
assert 'file(READ "${PROJECT_SOURCE_DIR}/src/core/hle/kernel/slab_helpers.h"' not in cmake
assert 'file(READ "${PROJECT_SOURCE_DIR}/src/core/hle/kernel/k_worker_task_manager.h"' not in cmake
print("ENCORE_HLE_SOURCE_LAYOUT_PASS source_files=13 generated_k_thread=0")
