#!/usr/bin/env python3
"""P0.2 syntax preflight of actual NS2 HLE, NVDRV and Ampere GPU owners.

A host-only source/ABI smoke test; deliberately does not compile PS5-native
rendering, link the console app, or authorize the runtime release flags.
"""
from pathlib import Path
import os, subprocess, shutil, sys, tempfile
r=Path(__file__).resolve().parents[2];deps=r/'vendor/sources/eden-cpm';sdk15=Path('/Library/Developer/CommandLineTools/SDKs/MacOSX15.4.sdk');sdk26=Path('/Library/Developer/CommandLineTools/SDKs/MacOSX26.5.sdk');env=os.environ.copy();env['SDKROOT']=str(sdk15)
inc=['vendor/encore-active/eden/src','vendor/encore-active/eden/src','vendor/encore-active/eden/src','vendor/encore-active/eden/src','vendor/encore-active/eden/src','vendor/encore-active/eden/src','vendor/encore-active/eden/src','vendor/encore-active/eden/src','vendor/encore-active/eden/src','vendor/encore-active/eden/src','vendor/encore-active/eden/src','vendor/encore-active/eden/src','vendor/encore-active/eden/src','vendor/encore-active/eden/src','vendor/encore-active/eden/src','vendor/sources/eden/src','vendor/sources/fmt/include','vendor/sources/eden/src/dynarmic/src']
# Match the one maintained IOCTL header staged into the native CMake include
# overlay. The pinned Eden header lacks the InputCapacity template signature.
ioctl=r/'vendor/encore-active/eden/src/core/hle/service/nvdrv/devices/ioctl_serialization.h'
assert ioctl.is_file() and 'template <size_t InputCapacity = 0' in ioctl.read_text()
ioctl_temp=tempfile.TemporaryDirectory(prefix='encore-ioctl-')
ioctl_dest=Path(ioctl_temp.name)/'core/hle/service/nvdrv/devices/ioctl_serialization.h'
ioctl_dest.parent.mkdir(parents=True,exist_ok=True)
shutil.copyfile(ioctl,ioctl_dest)
# R457's compiled Host1x ABI is materialized by native CMake as a narrow
# one-header include root. The generic h05-syncpoint path does not contain
# the GSV's 64-bit guest-action API; syntax-check the selected shipping header.
syncpoint=r/'vendor/encore-active/eden/src/video_core/host1x/syncpoint_manager.h'
assert syncpoint.is_file()
syncpoint_text=syncpoint.read_text()
for name in ('GetNativeGuestSyncpointValue', 'RegisterNativeGuestAction',
             'DeregisterNativeGuestAction'):
    assert name in syncpoint_text, name
syncpoint_dest=Path(ioctl_temp.name)/'video_core/host1x/syncpoint_manager.h'
syncpoint_dest.parent.mkdir(parents=True,exist_ok=True)
shutil.copyfile(syncpoint,syncpoint_dest)
inc=[Path(ioctl_temp.name),*[r/i for i in inc],*list((deps/'boost/boost-1.90.0/libs').glob('*/include'))]
# Puller now uses the shared GPU failure owner on Linux as well as PS5.
# Match the real headless include graph without introducing a mock header.
assert (r/'headless/gpu_failure.h').is_file()
inc.insert(1, r/'headless')
# The PS5 native NVDRV/AM owners instantiate a large C++20 template graph.
# Ubuntu's Clang 18 frontend has repeatedly crashed while parsing it, even
# when compiled serially. Keep the full six-owner syntax proof on Linux
# using GCC; Clang still checks the other smaller host/native fixtures.
compiler=(shutil.which('g++') if sys.platform=='linux' else None) or shutil.which('clang++') or shutil.which('g++')
flags=[compiler,'-std=c++20',
       '-fsyntax-only','-Wno-unused-parameter','-DFMT_HEADER_ONLY']
if sys.platform=='darwin' and sdk26.is_dir():
    flags+=['-target','arm64-apple-macos15','-nostdinc++',
            '-isystem',str(sdk26/'usr/include/c++/v1')]
flags+=['-I'+str(i) for i in inc if i.is_dir()]
assert flags[0] and all((r/i).exists() for i in [
    'vendor/encore-active/eden/src',
    'vendor/encore-active/eden/src',
    'vendor/encore-active/eden/src',
    'vendor/encore-active/eden/src',
    'vendor/encore-active/eden/src',
    'vendor/encore-active/eden/src',
    'vendor/encore-active/eden/src']), 'Expected pinned NS2 source owners missing'
cmake=(r/'headless/CMakeLists.txt').read_text()
assert 'configure_file("${EDEN_MAINTAINED_IOCTL}"' in cmake
assert 'configure_file("${EDEN_MAINTAINED_HOST1X_HEADER}"' in cmake
assert 'target_include_directories(core BEFORE PUBLIC "${EDEN_HOST1X_SYNCPOINT_ABI_ROOT}")' in cmake
# This syntax gate must select the same MemoryManager public header as the
# shipping PS5 graph. The NS2 NVDRV owner calls the syncpoint shim API
# unconditionally, while pinned Eden does not expose that combined shim/tiling ABI.
native_tiling=r/'vendor/encore-active/eden/src'
selected_mm=native_tiling/'video_core/memory_manager.h'
assert selected_mm.is_file(), 'Shipping native-tiling MemoryManager header missing'
mmh=selected_mm.read_text()
for required in ('void SetNativeSyncpointShim(GPUVAddr address);',
                 'static constexpr u32 NumShimSyncpoints = 192;',
                 'std::atomic<GPUVAddr> native_syncpoint_shim{0};',
                 'void EnableNativeTiling()', 'bool native_tiling{};'):
    assert required in mmh, ('Shipping MemoryManager ABI missing',required)
assert 'EnqueueDeferredCPUWrite' not in mmh, 'Experimental guest-write bridge is not shipping owner'
assert 'target_include_directories(core BEFORE PRIVATE "${EDEN_NS2_NATIVE_TILING_ROOT}")' in cmake
assert 'target_include_directories(video_core BEFORE PRIVATE "${EDEN_NS2_NATIVE_TILING_ROOT}")' in cmake
assert 'EDEN_NS2_GPU_SESSION_SOURCE' in cmake and 'EDEN_NS2_NVDRV_GPU_SOURCE' in cmake
# gpu_session.cpp owns bounded PS5-only command admission telemetry just like
# gpu_worker.cpp and graphics_supervisor.cpp. The 19-Nov artifact audit proved
# that a TU-local definition is required: core does not define PS5_NATIVE
# globally. Keep the real session owner observable in the next native binary.
session_native_flag = '''set_property(SOURCE "${EDEN_NS2_GPU_SESSION_SOURCE}"
        TARGET_DIRECTORY core APPEND PROPERTY COMPILE_DEFINITIONS "PS5_NATIVE=1")'''
worker_native_flag = '''set_property(SOURCE "${EDEN_NS2_GPU_WORKER_SOURCE}"
        TARGET_DIRECTORY core APPEND PROPERTY COMPILE_DEFINITIONS "PS5_NATIVE=1")'''
assert session_native_flag in cmake, 'Selected GPU session lost PS5_NATIVE command telemetry'
assert worker_native_flag in cmake, 'Selected GPU worker lost PS5_NATIVE command telemetry'
assert 'EDEN_NS2_RASTERIZER_INTERFACE' in cmake
# The actual PS5 target must use the same paired NVDRV declaration and
# implementation as this host syntax probe. Otherwise GSV 1402 compiles here
# but fails in the native build against the older pinned Eden class.
native_nvdrv_dir=r/'vendor/encore-active/eden/src/core/hle/service/nvdrv'
for file in ('nvdrv_interface.h', 'nvdrv_interface.cpp'):
    assert 'InitializeForProcess' in (native_nvdrv_dir/file).read_text(), file
for selected_owner in (
    'set(EDEN_NS2_NVDRV_SESSION_ROOT',
    'configure_file("${EDEN_NS2_NVDRV_SESSION_HEADER}"',
    'list(REMOVE_ITEM eden_ns2_nvdrv_session_sources',
    '"hle/service/nvdrv/nvdrv_interface.cpp")',
    'list(APPEND eden_ns2_nvdrv_session_sources',
    '"${EDEN_NS2_NVDRV_SESSION_SOURCE}")',
    'target_include_directories(core BEFORE PRIVATE "${EDEN_NS2_NVDRV_SESSION_INCLUDE}")',
):
    assert selected_owner in cmake, ('Native NVDRV process-session selection missing', selected_owner)
for forbidden in ('EDEN_NS2_GPU_SESSION_EXPERIMENTAL','EDEN_NS2_NVDRV_EXPERIMENTAL',
                  'EDEN_NS2_VULKAN_SHADER_BRIDGE_EXPERIMENTAL',
                  'EDEN_FINAL_RELEASE_PROFILE'):
    assert forbidden not in cmake
assert 'if(PS5_NATIVE AND EDEN_REVIEWED_DUAL_NPDM)' in cmake
sources=['vendor/encore-active/eden/src/core/hle/service/nvdrv/devices/nvhost_as_gpu.cpp','vendor/encore-active/eden/src/core/hle/service/nvdrv/devices/nvhost_gpu.cpp','vendor/encore-active/eden/src/video_core/engines/puller.cpp','vendor/encore-active/eden/src/core/hle/service/am/service/gpu_session.cpp','vendor/encore-active/eden/src/core/hle/service/am/service/gpu_worker.cpp','vendor/encore-active/eden/src/core/hle/service/am/service/graphics_supervisor.cpp']
def run(p):
    owner=r/p
    assert owner.is_file(),p
    o=subprocess.run(flags+[str(owner)],capture_output=True,text=True,env=env,timeout=80)
    return p,o.returncode,o.stderr[-3300:]
# Six full NVDRV/graphics TUs instantiate substantial C++20 templates.
# On the shared Linux runner, four simultaneous Clang frontends can crash
# before diagnostics are produced. Keep every real owner, but check in
# bounded sequence so compilation failures remain attributable to one TU.
results=[]
for path in sources:
    p,rc,err=run(path)
    results.append((p,rc,err))
    print(('PASS' if rc==0 else 'FAIL')+' P0_2_SOURCE_TU '+p,flush=True)
    if rc:
        print(err[-3100:],file=sys.stderr,flush=True)
        raise AssertionError(('P0.2 native GPU source syntax failed',p,rc))
assert len(results)==6 and all(rc==0 for _,rc,_ in results), 'P0.2 NS2 native owner syntax failed'

# The unified QMD3 puller must compile with the actual PS5 rasterizer ABI:
# earlier desktop-only TU probes did not instantiate DispatchNativeCompute.
# The real Vulkan renderer owns shader capture; no duplicate diagnostic read
# is permitted on the latency-sensitive GPU worker path.
puller = r/'vendor/encore-active/eden/src/video_core/engines/puller.cpp'
body = puller.read_text()
assert body.count('pusher.rasterizer->DispatchNativeCompute(*launch)') == 1
assert 'CaptureNativeComputeShader(' not in body
assert 'EDEN_NS2_COMPUTE_SHADER_CAPTURE' not in body
assert 'if (!mapped || !release_targets_mapped) {' in body
assert 'EDEN_NS2_COMPUTE_PREPARE_REJECTED count=%u attempt=%u mapped=%u release_targets=%u program=%llx' in body
assert 'EDEN_NS2_COMPUTE_DISPATCH count=%u accepted=%u reject=%u program=%llx' in body
abi = r/'vendor/encore-active/eden/src'
native_flags = [
    flags[0], '-I'+str(abi), '-I'+str(r/'headless'),
    *flags[1:], '-DPS5_NATIVE=1']
built = subprocess.run(native_flags+[str(puller)], capture_output=True,
                       text=True, env=env, timeout=95)
assert built.returncode == 0, ('PS5 native QMD3 puller ABI',built.stderr[-3500:])
print('P2_7_NATIVE_QMD3_SINGLE_SHADER_CAPTURE_PASS native_abi=1 dispatch=1 redundancy=0')
# P2.7: compile the REAL DMA cursor and native scheduler implementation
# against the same DmaPusher/Puller headers and PS5-native Rasterizer ABI.
# Checking the Puller alone misses a broken dispatch/resume boundary.
native_gpfifo_owners = [
    r/'vendor/encore-active/eden/src/video_core/dma_pusher.cpp',
    r/'vendor/encore-active/eden/src/video_core/control/scheduler.cpp',
    r/'vendor/encore-active/eden/src/video_core/control/channel_state.cpp',
]
# Exact production receipt for the NVN2 split-method continuation fix.
# The actual source TU is compiled below with PS5_NATIVE and the shipping
# native DmaPusher ABI; these source seals prevent a same-pin semantic drift.
import hashlib
dma_owner = native_gpfifo_owners[0]
dma_header = r/'vendor/encore-active/eden/src/video_core/dma_pusher.h'
def git_blob(path):
    raw=path.read_bytes()
    return hashlib.sha1(b'blob '+str(len(raw)).encode()+bytes([0])+raw).hexdigest()
# Reviewed fence parking / AS revocation / H17 successors plus 8d3eaa48
# inter-list callback lifetime hardening. Exact blobs only.
def git_blob_text(source):
    raw=source.encode()
    return hashlib.sha1(b'blob '+str(len(raw)).encode()+bytes([0])+raw).hexdigest()

dma_receipt=dma_owner.read_text()

# Lot29 (#3555): Fermi2D method-range admission extends the current owner.
# Reverse only this reviewed delta in the AUDIT COPY before the historical
# GPFIFO receipt chain below; the actual TU is still compiled further down.
for lot29_current, lot29_predecessor in (
    ('#include "video_core/engines/fermi_2d.h"\n', ''),
    ('    case Engines::EngineTypes::Fermi2D:\n'
     '        return method < Engines::Fermi2D::Regs::NUM_REGS;\n', ''),
):
    assert dma_receipt.count(lot29_current) == 1
    dma_receipt = dma_receipt.replace(lot29_current, lot29_predecessor, 1)
assert git_blob_text(dma_receipt) == 'ac85a416ae9dd8cbe7cc641316bba2f6dc7979cf'

# The 17 Dec GPFIFO correction changes the live command freshness owner
# for a GPU-produced semaphore. The old exact source receipt must still be
# checked: invert ONLY the reviewed successor delta in the AUDIT COPY,
# preserving every historical hash, assertion and production source path.
for current, predecessor in (
    ("                // An acquire can release after CPU OR GPU wrote new commands.\n                // Re-enter at the next word, preserving the consumed prefix,\n                // and fetch the unread suffix coherently from guest memory.", "                // An acquire inside this snapshot was satisfied by CPU or\n                // unknown provenance. Re-enter the same entry at the exact\n                // next word and fetch the remainder coherently from memory."),
    ("            // All words through the semaphore were consumed, but nothing\n            // following it. A pending acquire parks the channel; a release\n            // from ANY producer restarts the unread suffix from live memory.", "            // All words through the semaphore were consumed, but nothing\n            // following it. A pending acquire parks the channel; an immediate\n            // CPU/unknown release simply restarts this entry from live memory."),
):
    assert dma_receipt.count(current) == 1
    dma_receipt = dma_receipt.replace(current, predecessor, 1)
assert git_blob_text(dma_receipt) == 'ba35e7540e831c53eca0dd5f65d03765da2f91c1'
if git_blob_text(dma_receipt) == 'ba35e7540e831c53eca0dd5f65d03765da2f91c1':
    before, after = "        const bool explicit_sync = command_list.command_lists[dma_pushbuffer_subindex].sync;\n        const bool user_sync = Settings::values.sync_memory_operations.GetValue();\n        // A native NS2 GPFIFO fence is part of the guest-visible ordering\n        // contract, not an optional host quality preset. Its previous\n        // Compute/3D writes must retire BEFORE the next live command list\n        // is read, even if the user's NS1 sync optimization is disabled.\n        signal_sync = explicit_sync &&\n            (user_sync || Service::Nvidia::Devices::NativeGpuChannelRegistry::\n                              Instance().IsNative(&channel_state));\n    }\n\n    if (signal_sync) {\n        // An NS2 explicit inter-list dependency needs actual GPU retirement,\n        // not the renderer's configurable immediate/cache-only fence.\n        // The next Step used to block on the callback anyway; wait once here\n        // and never publish a false acknowledgement under Fast fence policy.\n        if (Service::Nvidia::Devices::NativeGpuChannelRegistry::Instance().IsNative(\n                &channel_state)) {\n            // Queue one strict backend fence and park this channel until\n            // its callback retires. Other channels and worker commands can\n            // make progress in the meantime, without weakening ordering.\n            auto state = std::make_shared<NativeInterlistFenceState>();\n            native_interlist_fence = state;\n            if (!rasterizer->SignalNativeFence([state]() {\n                    state->complete.store(true, std::memory_order_release);\n                })) {\n                native_interlist_fence.reset();\n                FailNativeSubmission(\"Native GPFIFO inter-list fence unavailable\");\n            }\n            return true;\n        }\n", "        const bool explicit_sync = command_list.command_lists[dma_pushbuffer_subindex].sync;\n        const bool user_sync = Settings::values.sync_memory_operations.GetValue();\n#ifdef PS5_NATIVE\n        // A native NS2 GPFIFO fence is part of the guest-visible ordering\n        // contract, not an optional host quality preset. Its previous\n        // Compute/3D writes must retire BEFORE the next live command list\n        // is read, even if the user's NS1 sync optimization is disabled.\n        signal_sync = explicit_sync &&\n            (user_sync || Service::Nvidia::Devices::NativeGpuChannelRegistry::\n                              Instance().IsNative(&channel_state));\n#else\n        signal_sync = explicit_sync && user_sync;\n#endif\n    }\n\n    if (signal_sync) {\n#ifdef PS5_NATIVE\n        // An NS2 explicit inter-list dependency needs actual GPU retirement,\n        // not the renderer's configurable immediate/cache-only fence.\n        // The next Step used to block on the callback anyway; wait once here\n        // and never publish a false acknowledgement under Fast fence policy.\n        if (Service::Nvidia::Devices::NativeGpuChannelRegistry::Instance().IsNative(\n                &channel_state)) {\n            // Queue one strict backend fence and park this channel until\n            // its callback retires. Other channels and worker commands can\n            // make progress in the meantime, without weakening ordering.\n            auto state = std::make_shared<NativeInterlistFenceState>();\n            native_interlist_fence = state;\n            if (!rasterizer->SignalNativeFence([state]() {\n                    state->complete.store(true, std::memory_order_release);\n                })) {\n                native_interlist_fence.reset();\n                FailNativeSubmission(\"Native GPFIFO inter-list fence unavailable\");\n            }\n            return true;\n        }\n#endif\n"
    assert dma_receipt.count(before) == 1
    dma_receipt = dma_receipt.replace(before, after, 1)
    assert git_blob_text(dma_receipt) == '0949d1fbd9c28de83c075a4e397a9bf96d2091ce'
if git_blob_text(dma_receipt) == '0949d1fbd9c28de83c075a4e397a9bf96d2091ce':
    # The PS5 preprocessed owner is unchanged; restore the former host guards.
    route_hunks = [[9,["#ifdef PS5_NATIVE"]],[10,["#endif"]],[20,["#ifdef PS5_NATIVE"]],[22,["#endif"]],[54,["#ifdef PS5_NATIVE"]],[119,["#else","bool DmaPusher::ResumeNativeAcquire() {","    // Host dispatch cannot retire a native-only GPU dependency. Never","    // report completion if a native wait reaches the host scheduler.","    if (HasPendingNativeAcquire())","        throw std::runtime_error(\"Native GPU acquire unavailable on host\");","    return true;","}","#endif"]],[121,["#ifdef PS5_NATIVE"]],[125,["#else","    dma_pushbuffer_subindex = 0;","#endif"]],[127,["#ifdef PS5_NATIVE"]],[130,["#endif"]],[134,["#ifdef PS5_NATIVE"]],[140,["#endif"]],[159,["#ifdef PS5_NATIVE"]],[181,["#endif"]],[190,["#ifdef PS5_NATIVE"]],[192,["#endif"]],[196,["#ifdef PS5_NATIVE"]],[211,["#else","        ProcessCommands(command_list.prefetch_command_list);","#endif"]],[222,["#ifdef PS5_NATIVE"]],[225,["#endif"]],[227,["#ifdef PS5_NATIVE"]],[231,["#endif"]],[234,["#ifdef PS5_NATIVE"]],[235,["#endif"]],[238,["#ifdef PS5_NATIVE"]],[252,["#ifdef PS5_NATIVE"]],[259,["#else","            return false;","#endif"]],[279,["#endif"]],[289,["#ifdef PS5_NATIVE"]],[337,["#endif"]],[339,["#ifdef PS5_NATIVE"]],[355,["#else","            ProcessCommands(headers);","#endif"]],[357,["#ifdef PS5_NATIVE"]],[363,["#else","            ProcessCommands(headers);","#endif"]],[366,["#ifdef PS5_NATIVE"]],[381,["#endif"]],[382,["#ifdef PS5_NATIVE"]],[389,["#endif"]],[440,["#ifdef PS5_NATIVE"]],[441,["#endif"]],[442,["#ifdef PS5_NATIVE"]],[454,["#endif"]],[458,["#ifdef PS5_NATIVE"]],[459,["#endif"]],[462,["#ifdef PS5_NATIVE"]],[469,["#endif"]],[476,["#ifdef PS5_NATIVE"]],[477,["#endif"]],[516,["#ifdef PS5_NATIVE"]],[523,["#endif"]],[696,["#ifdef PS5_NATIVE"]],[749,["#endif"]]]
    restored_lines = dma_receipt.split("\n")
    for at, added in reversed(route_hunks):
        restored_lines[at:at] = added
    dma_receipt = "\n".join(restored_lines)
    assert git_blob_text(dma_receipt) == '265fc9298e4c9b8bef7bd6aaf84632af969e210b'
if git_blob_text(dma_receipt) == '265fc9298e4c9b8bef7bd6aaf84632af969e210b':
    # Reverse only the shared Ampere routing repair on the receipt copy.
    route_deltas = (
        ("#include \"core/hle/service/nvdrv/devices/native_gpu_channel_registry.h\"\n#ifdef PS5_NATIVE\n", "#ifdef PS5_NATIVE\n#include \"core/hle/service/nvdrv/devices/native_gpu_channel_registry.h\"\n"),
        ("        // Native Ampere MME and QMD use the Puller-owned decoder, not the\n        // Maxwell/Kepler execution mask or register bounds. Preserve the\n        // legacy NS1 path below and never dispatch a retired Ampere bind.\n        if (puller.UsesAmpereEngine(dma_state.subchannel)) {\n            if (!Service::Nvidia::Devices::NativeGpuChannelRegistry::Instance().IsNative(\n                    &channel_state)) {\n                FailNativeSubmission(\"Native Ampere engine owner retired\");\n            }\n            if (!subchannel->method_sink.empty()) {\n                subchannel->ConsumeSink(system);\n            }\n            subchannel->current_dma_segment = dma_state.dma_get + dma_state.dma_word_offset;\n            puller.CallEngineMethod(*this, Engines::Puller::MethodCall{\n                dma_state.method, argument, dma_state.subchannel, dma_state.method_count,\n            });\n            return;\n        }\n", ""),
        ("        // Native Ampere MME and QMD use the Puller-owned decoder, not the\n        // Maxwell/Kepler execution mask or register bounds. Preserve the\n        // legacy NS1 path below and never dispatch a retired Ampere bind.\n        if (puller.UsesAmpereEngine(dma_state.subchannel)) {\n            if (!Service::Nvidia::Devices::NativeGpuChannelRegistry::Instance().IsNative(\n                    &channel_state)) {\n                FailNativeSubmission(\"Native Ampere engine owner retired\");\n            }\n            if (!subchannel->method_sink.empty()) {\n                subchannel->ConsumeSink(system);\n            }\n            subchannel->current_dma_segment = dma_state.dma_get + dma_state.dma_word_offset;\n            puller.CallEngineMultiMethod(*this, dma_state.method, dma_state.subchannel,\n                                         base_start, num_methods, dma_state.method_count);\n            return;\n        }\n", ""),
    )
    for before, after in route_deltas:
        assert dma_receipt.count(before) == 1
        dma_receipt = dma_receipt.replace(before, after, 1)
    assert git_blob_text(dma_receipt) == '3691612111408d8081a20470bcc264ff73bfba8d'
if git_blob_text(dma_receipt) == '3691612111408d8081a20470bcc264ff73bfba8d':
    # Reverse only the coherent live-read restart on the audit copy.
    live_restart="            require_native_submission_lease();\n            // SafeRead can materialize a discontiguous guest range in scratch\n            // storage before an inline CPU acquire observes its release.\n            // Treat that command image like a submit-time snapshot: stop at\n            // the acquire and fetch the unconsumed suffix again coherently.\n            native_using_snapshot = native_channel;\n            ProcessCommands(std::span<const CommandHeader>{\n                headers.data(), headers.size()}.subspan(command_resume_offset));\n            native_using_snapshot = false;\n            if (native_snapshot_restart) {\n                native_snapshot_restart = false;\n                return true;\n            }\n#else\n            ProcessCommands(headers);\n#endif"
    assert dma_receipt.count(live_restart)==1
    dma_receipt=dma_receipt.replace(live_restart,"            require_native_submission_lease();\n            ProcessCommands(std::span<const CommandHeader>{\n                headers.data(), headers.size()}.subspan(command_resume_offset));\n#else\n            ProcessCommands(headers);\n#endif",1)
    assert git_blob_text(dma_receipt)=='b36ea9bc379a0c24ec5a52dd0cdcab4456309f48'
if git_blob_text(dma_receipt) == 'b36ea9bc379a0c24ec5a52dd0cdcab4456309f48':
    start=dma_receipt.index("#ifdef PS5_NATIVE\nvoid DmaPusher::RefreshQueuedNativeSnapshots()")
    end=dma_receipt.index("void DmaPusher::BindRasterizer(",start)
    dma_receipt=dma_receipt[:start]+dma_receipt[end:]
    hook="    if (native_snapshot_refresh_pending) {\n        RefreshQueuedNativeSnapshots();\n        if (system.IsShuttingDown() || !system.IsPoweredOn()) return false;\n        require_native_submission_lease();\n    }\n"
    assert dma_receipt.count(hook)==1
    dma_receipt=dma_receipt.replace(hook,"",1)
    assert git_blob_text(dma_receipt)=='446b19d9ce5eb8668c4f20fec059bddc4a15c723'
if git_blob_text(dma_receipt) == '446b19d9ce5eb8668c4f20fec059bddc4a15c723':
    # Exact reverse on the audit copy only. The actual TU is compiled below.
    guard="    // Scheduler::ResumePendingNative calls this directly, before Step's\n    // submission guard. Check the queued AS lease before polling any parked\n    // inter-list fence, semaphore or NVDRV counter.\n    const auto submission_current = [this] {\n        if (system.IsShuttingDown() || !system.IsPoweredOn()) return false;\n        if (!dma_pushbuffer.empty()) {\n            const auto& lease = dma_pushbuffer.front().native_submission_lease;\n            if (lease && !lease->load(std::memory_order_acquire))\n                FailNativeSubmission(\"Native GPFIFO address-space lease retired during acquire\");\n        }\n        return true;\n    };\n    if (!submission_current()) return false;\n"
    assert dma_receipt.count(guard)==1
    dma_receipt=dma_receipt.replace(guard,"",1)
    recheck="    if (!submission_current()) return false;\n"
    assert dma_receipt.count(recheck)==3
    dma_receipt=dma_receipt.replace(recheck,"")
    assert git_blob_text(dma_receipt)=='a41c03acf59cddad73d80d660c254f3a0cbdcf79'
if git_blob_text(dma_receipt) == 'a41c03acf59cddad73d80d660c254f3a0cbdcf79':
    fallback="#else\nbool DmaPusher::ResumeNativeAcquire() {\n    // Host dispatch cannot retire a native-only GPU dependency. Never\n    // report completion if a native wait reaches the host scheduler.\n    if (HasPendingNativeAcquire())\n        throw std::runtime_error(\"Native GPU acquire unavailable on host\");\n    return true;\n}\n"
    assert dma_receipt.count(fallback)==1
    dma_receipt=dma_receipt.replace(fallback,"",1)
assert git_blob_text(dma_receipt)=='5fde3d41796a391f420d3f198ae57c23ae767323'
header_receipt=dma_header.read_text()

# Independently reverse the same reviewed GPU-freshness change in the
# HEADER receipt only. This must restore the exact predecessor blob or
# abort before any historical receipt is considered; native C++ below
# still compiles the ACTUAL current header and DMA implementation.
assert git_blob_text(dma_header.read_text()) == '27702b3a9c4fd6e78b12a5624afbb761902a1d41'
for current, predecessor in (
    ("    // Snapshot generation shared with NVDRV submission. A completed GPU\n    // semaphore proves ordering, NOT immutability of command memory. Native\n    // titles may populate commands after SubmitGPFIFO from CPU or GPU; every\n    // resolved acquire must invalidate unread submit-time copies.", "    // Snapshot generation shared with NVDRV submission. A CPU/unknown\n    // semaphore release invalidates queued submit-time copies; a value proven\n    // to have been published by GPU retirement keeps them valid."),
    ("    void NoteNativeAcquireResolved(bool gpu_produced) noexcept {\n        // A GPU-produced release is also allowed to precede a GPU-written\n        // command-list suffix. Its fence proves completion, not that the\n        // earlier SubmitGPFIFO snapshot contains the new command words.\n        // Keep the provenance argument for the native semaphore interface;\n        // it must NOT authorize reuse of a stale command image.\n        (void)gpu_produced;\n        native_snapshot_epoch.fetch_add(1, std::memory_order_release);\n        native_snapshot_refresh_pending = true;\n        native_snapshot_resume_safe = false;\n        if (native_using_snapshot)\n            native_snapshot_restart = true;\n    }\n", "    void NoteNativeAcquireResolved(bool gpu_produced) noexcept {\n        if (gpu_produced) {\n            native_snapshot_resume_safe = true;\n            return;\n        }\n        native_snapshot_epoch.fetch_add(1, std::memory_order_release);\n        native_snapshot_refresh_pending = true;\n        native_snapshot_resume_safe = false;\n        if (native_using_snapshot)\n            native_snapshot_restart = true;\n    }\n"),
):
    assert header_receipt.count(current) == 1
    header_receipt = header_receipt.replace(current, predecessor, 1)
assert git_blob_text(header_receipt) == '43b1982ef0aaef61622636f981aeb1f2fc59ebcf'
if git_blob_text(header_receipt)=='43b1982ef0aaef61622636f981aeb1f2fc59ebcf':
    start=header_receipt.index("    void Push(CommandList&& entries) {")
    end=header_receipt.index("\n    }\n",start)+len("\n    }\n")
    header_receipt=header_receipt[:start]+"    void Push(CommandList&& entries) {\n        dma_pushbuffer.push(std::move(entries));\n    }\n"+header_receipt[end:]
    start=header_receipt.index("    struct CommandQueue : std::queue<CommandList> {")
    end=header_receipt.index("    CommandQueue dma_pushbuffer; ///< Queue of command lists to be processed\n",start)+len("    CommandQueue dma_pushbuffer; ///< Queue of command lists to be processed\n")
    header_receipt=header_receipt[:start]+"    std::queue<CommandList> dma_pushbuffer; ///< Queue of command lists to be processed\n"+header_receipt[end:]
    for marker in ("        native_snapshot_refresh_pending = true;\n",
                   "    void RefreshQueuedNativeSnapshots();\n",
                   "    bool native_snapshot_refresh_pending{};\n"):
        assert header_receipt.count(marker)==1
        header_receipt=header_receipt.replace(marker,"",1)
assert git_blob_text(header_receipt) == '77e3423dedab55befa22374eefb91dbe9fd253a7'
dma_text=dma_owner.read_text()
dma_header_text=dma_header.read_text()
for token in (
    'std::make_shared<NativeInterlistFenceState>()',
    'native_interlist_fence = state;',
    'SignalNativeFence([state]()',
    'bool DmaPusher::ResumeNativeInterlistFence()',
    'if (!ResumeNativeInterlistFence()) return false;',
    'native_interlist_fence->complete.load(std::memory_order_acquire)',
    'state->complete.store(true, std::memory_order_release)',
):
    assert token in dma_text, ('NS2 inter-list fence lifetime drift', token)
assert 'std::shared_ptr<NativeInterlistFenceState> native_interlist_fence;' in dma_header_text
assert 'return native_interlist_fence || puller.HasPendingNativeAcquire()' in dma_header_text
assert 'std::atomic<bool> complete{false};' in dma_header_text
assert 'state->cv' not in dma_text
assert 'SignalNativeFence([this]()' not in dma_text
for token in (
    'native_channel && command_resume_offset == 0',
    'header.addr != split_method_end',
    'header.size != dma_state.method_count',
    'SplitResumesLater(command_list, dma_pushbuffer_subindex + 1)',
    'ResolveSplitMethod(header.addr, park_call)',
    'split_method_end = header.addr + static_cast<GPUVAddr>(header.size) * sizeof(u32)',
    'parked_methods.clear();',
    'require_native_submission_lease();',
    'NativeGpuChannelRegistry::Instance().ReportFault(&channel_state);',
    'FailNativeSubmission("Native GPFIFO address-space lease retired");',
):
    assert token in dma_text, ('NS2 split GPFIFO owner drift',token)
for token in (
    'struct ParkedMethod {',
    'static constexpr std::size_t MaxParkedMethods = 16;',
    'std::vector<ParkedMethod> parked_methods;',
    'GPUVAddr split_method_end{};',
    'std::shared_ptr<const std::atomic<bool>> native_submission_lease;',
):
    assert token in dma_header_text, ('NS2 split GPFIFO ABI drift',token)
assert dma_text.count('ResolveSplitMethod(') == 2
assert dma_text.count('SplitResumesLater(') == 2
for owner in native_gpfifo_owners:
    assert owner.is_file(), owner
    built = subprocess.run(native_flags + [str(owner)], capture_output=True,
                           text=True, env=env, timeout=95)
    if built.returncode:
        print('P2_7_NATIVE_GPFIFO_SOURCE_TU_FAIL',owner,built.stderr[-4500:],
              file=sys.stderr,flush=True)
        raise AssertionError(('Native GPFIFO source ABI invalid',str(owner)))
    print('P2_7_NATIVE_GPFIFO_SOURCE_TU_PASS',owner,flush=True)
print('P2_7_NATIVE_GPFIFO_DISPATCH_SYNTAX_PASS units=4 host_only=1 m2mf_default=1')
print('P0_2_NATIVE_GPU_BOOT_SOURCES_SYNTAX_PASS 6/6 host_only=1 PS5_build=OFF',flush=True)
