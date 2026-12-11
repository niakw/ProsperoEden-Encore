# SPDX-License-Identifier: GPL-3.0-or-later
"""Reversible, exact-source receipt for the subsequent Vulkan GPU composite and readback work.

The live vendor C++ remains untouched. Normalize ONLY its pinned Git blob to the
older G21 shutdown oracle, preserving every historical assertion and negative check.
The current-to-predecessor hunks are checked uniquely, then the whole blob is
verified byte-for-byte; an unreviewed source change cannot pass.
"""
CURRENT = "19c2d5bfc2711b72260ff7048495dfa39049bc3c"
PREDECESSOR = "16951ab6fb8778281510d7d7343d216d10fdc9ce"
# Each pair contains (pinned newer C++ span, original predecessor C++ span).
HUNKS = [
  [
    "// SPDX-FileCopyrightText: Copyright 2018 yuzu Emulator Project\n// SPDX-License-Identifier: GPL-2.0-or-later\n\n#if defined(EDEN_HOST_FRAME_TRACE) && !defined(PS5_NATIVE)\n#include <cstdio>\n#endif\n#include <array>\n#include <atomic>\n#include <chrono>",
    "// SPDX-FileCopyrightText: Copyright 2018 yuzu Emulator Project\n// SPDX-License-Identifier: GPL-2.0-or-later\n\n#include <array>\n#include <atomic>\n#include <chrono>"
  ],
  [
    "#include \"video_core/engines/maxwell_3d.h\"\n#include \"video_core/engines/maxwell_dma.h\"\n#include \"video_core/gpu.h\"\n#include \"video_core/due_composites.h\"\n#include \"video_core/gpu_thread.h\"\n#include \"video_core/host1x/host1x.h\"\n#include \"video_core/host1x/syncpoint_manager.h\"",
    "#include \"video_core/engines/maxwell_3d.h\"\n#include \"video_core/engines/maxwell_dma.h\"\n#include \"video_core/gpu.h\"\n#include \"video_core/gpu_thread.h\"\n#include \"video_core/host1x/host1x.h\"\n#include \"video_core/host1x/syncpoint_manager.h\""
  ],
  [
    "        }\n        raster_area.preemtive = true;\n        const u64 fence = RequestSyncOperation([this, raster_area]() {\n            // Apply collected guest writes on the GPU owner before publishing readback.\n            InvalidateGPUCache();\n            renderer->ReadRasterizer()->FlushRegion(raster_area.start_address, raster_area.end_address - raster_area.start_address);\n        });\n        gpu_thread.TickGPU(is_async);",
    "        }\n        raster_area.preemtive = true;\n        const u64 fence = RequestSyncOperation([this, raster_area]() {\n            renderer->ReadRasterizer()->FlushRegion(raster_area.start_address, raster_area.end_address - raster_area.start_address);\n        });\n        gpu_thread.TickGPU(is_async);"
  ],
  [
    "        gpu_thread.FlushAndInvalidateRegion(addr, size, is_async);\n    }\n\n    // Syncpoint callbacks run on whichever thread publishes the final fence.\n    // Host1x, CDMA and service threads do not own the Vulkan scheduler/context.\n    // Serialize reached presents on the GPU owner before recording commands.\n    void CompositeOnOwner(const VideoCommon::DueComposites::Layers& layers,\n                          const std::shared_ptr<std::atomic_bool>& submitted) {\n        if (shutting_down.load(std::memory_order_acquire)) {\n            return;\n        }\n        const auto composite = [this](const VideoCommon::DueComposites::Layers& ready) {\n            renderer->Composite(ready);\n        };\n        due_composites.Reached(\n            layers, VideoCommon::GPUThread::IsWorkerThread(), composite,\n            [this, composite] {\n                if (shutting_down.load(std::memory_order_acquire)) {\n                    return;\n                }\n                (void)RequestSyncOperation([this, composite] {\n                    due_composites.Run(composite);\n                });\n                // A fence can be signaled by a service thread while the GPU\n                // queue is otherwise idle. Wake its real owner without\n                // blocking the signaling thread or recursively running Vulkan.\n                gpu_thread.TickGPU(true);\n            }, [submitted] {\n                // A Host1x callback merely schedules this work. Publish\n                // completion only after RendererVulkan::Composite executes on\n                // the scheduler owner, including the deferred-fence path.\n                submitted->store(true, std::memory_order_release);\n            });\n    }\n\n    void RequestComposite(std::vector<Tegra::FramebufferConfig>&& layers, std::vector<Service::Nvidia::NvFence>&& fences) {\n        const auto submitted = std::make_shared<std::atomic_bool>(false);\n        const size_t num_fences{fences.size()};\n        size_t current_request_counter{};\n        if (num_fences != 0) {",
    "        gpu_thread.FlushAndInvalidateRegion(addr, size, is_async);\n    }\n\n    void RequestComposite(std::vector<Tegra::FramebufferConfig>&& layers, std::vector<Service::Nvidia::NvFence>&& fences) {\n        const size_t num_fences{fences.size()};\n        size_t current_request_counter{};\n        if (num_fences != 0) {"
  ],
  [
    "                free_swap_counters.pop_front();\n            }\n        }\n        const u64 registration_fence = RequestSyncOperation(\n            [this, current_request_counter, num_fences, submitted, composite_layers = std::move(layers),\n             composite_fences = std::move(fences)] {\n#if defined(EDEN_HOST_FRAME_TRACE) && !defined(PS5_NATIVE)\n                std::fputs(\"EDEN_HOST_FRAME stage=gpu_composite_request_execute\\n\", stderr);\n#endif\n                if (num_fences == 0) {\n#if defined(EDEN_HOST_FRAME_TRACE) && !defined(PS5_NATIVE)\n                    std::fputs(\"EDEN_HOST_FRAME stage=gpu_composite_no_fence\\n\", stderr);\n#endif\n                    CompositeOnOwner(composite_layers, submitted);\n                    return;\n                }\n                auto& syncpoint_manager = system.Host1x().GetSyncpointManager();\n                const auto executer = [this, current_request_counter, submitted, composite_layers]() {\n                    {\n                        std::unique_lock<std::mutex> lk(request_swap_mutex);\n                        if (--request_swap_counters[current_request_counter] != 0) {\n                            return;\n                        }\n                        free_swap_counters.push_back(current_request_counter);\n                    }\n#if defined(EDEN_HOST_FRAME_TRACE) && !defined(PS5_NATIVE)\n                    std::fputs(\"EDEN_HOST_FRAME stage=gpu_composite_fences_reached\\n\", stderr);\n#endif\n                    CompositeOnOwner(composite_layers, submitted);\n                };\n                for (size_t i = 0; i < num_fences; i++) {\n                    syncpoint_manager.RegisterGuestAction(composite_fences[i].id,\n                                                          composite_fences[i].value, executer);\n                }\n            });\n        pending_composite_completion = submitted;\n        pending_composite_fence = registration_fence;\n        gpu_thread.TickGPU(is_async);\n    }\n\n    // Do not block VSync while a previous GPU composite is still executing.\n    // The pending fence remains owned by the GPU: callers must not release\n    // acquired GraphicBuffers or queue another composite until it completes.\n    bool TryWaitForComposite() {\n        const u64 fence = pending_composite_fence;\n        if (fence == 0) {\n            return true;\n        }\n        if (shutting_down.load(std::memory_order_relaxed)) {\n            pending_composite_completion.reset();\n            pending_composite_fence = 0;\n            return true;\n        }\n        if (CurrentSyncRequestFence() < fence) {\n            return false;\n        }\n        // Registration is complete, but the Host1x fence callback may not\n        // yet have submitted the real composite on the Vulkan owner.\n        // This is an already-completed sync request: no blocking wait.\n        WaitForSyncOperation(fence);\n        if (!pending_composite_completion ||\n            !pending_composite_completion->load(std::memory_order_acquire)) {\n            return false;\n        }\n        // A CPU callback finishing is not proof of GPU source-image\n        // retirement. The Vulkan owner polls the real queue timeline.\n        if (!renderer->IsCompositeGpuComplete()) {\n            return false;\n        }\n        pending_composite_completion.reset();\n        pending_composite_fence = 0;\n        return true;\n    }\n\n    void WaitForComposite() {\n        const u64 fence = pending_composite_fence;\n        if (fence == 0) {",
    "                free_swap_counters.pop_front();\n            }\n        }\n        pending_composite_fence = RequestSyncOperation(\n            [this, current_request_counter, num_fences, composite_layers = std::move(layers),\n             composite_fences = std::move(fences)] {\n                if (num_fences == 0) {\n                    renderer->Composite(composite_layers);\n                    return;\n                }\n                auto& syncpoint_manager = system.Host1x().GetSyncpointManager();\n                const auto executer = [this, current_request_counter, composite_layers]() {\n                    {\n                        std::unique_lock<std::mutex> lk(request_swap_mutex);\n                        if (--request_swap_counters[current_request_counter] != 0) {\n                            return;\n                        }\n                        free_swap_counters.push_back(current_request_counter);\n                    }\n                    renderer->Composite(composite_layers);\n                };\n                for (size_t i = 0; i < num_fences; i++) {\n                    syncpoint_manager.RegisterGuestAction(composite_fences[i].id,\n                                                          composite_fences[i].value, executer);\n                }\n            });\n        gpu_thread.TickGPU(is_async);\n    }\n\n    void WaitForComposite() {\n        const u64 fence = pending_composite_fence;\n        if (fence == 0) {"
  ],
  [
    "    std::deque<size_t> request_swap_counters;\n    std::mutex request_swap_mutex;\n    u64 pending_composite_fence{};\n    std::shared_ptr<std::atomic_bool> pending_composite_completion;\n    VideoCommon::DueComposites due_composites;\n    VideoCommon::GPUThread::ThreadManager gpu_thread;\n};\n",
    "    std::deque<size_t> request_swap_counters;\n    std::mutex request_swap_mutex;\n    u64 pending_composite_fence{};\n    VideoCommon::GPUThread::ThreadManager gpu_thread;\n};\n"
  ],
  [
    "    impl->RequestComposite(std::move(layers), std::move(fences));\n}\n\nbool GPU::TryWaitForComposite() {\n    return impl->TryWaitForComposite();\n}\n\nvoid GPU::WaitForComposite() {\n    impl->WaitForComposite();\n}",
    "    impl->RequestComposite(std::move(layers), std::move(fences));\n}\n\nvoid GPU::WaitForComposite() {\n    impl->WaitForComposite();\n}"
  ]
]

def restore_vulkan_before_composite(source: str, git_blob) -> str:
    assert git_blob(source) == CURRENT, "Unreviewed Vulkan composite successor"
    for newer, earlier in HUNKS:
        assert source.count(newer) == 1, "Ambiguous reviewed Vulkan successor hunk"
        source = source.replace(newer, earlier, 1)
    assert git_blob(source) == PREDECESSOR, "Vulkan successor reconstruction changed other GPU bytes"
    return source

# Earlier pinned successor: native/host channel retirement and the bounded
# GPU mapping-retirement callback. Both remain active in the actual vendor.
NATIVE_RETIRE_CURRENT = "5e3d9430532c4dcd26823437ba8cd0dcafd5253c"
NATIVE_RETIRE_PREDECESSOR = "8d8df3b2603156793afc383fb8738b8aa9b343f8"
NATIVE_RETIRE_HUNKS = [
  [
    "#include <memory>\n#include <utility>\n\n#include \"gpu_failure.h\"\n#include \"common/assert.h\"\n#include \"common/settings.h\"\n#include \"common/settings_enums.h\"",
    "#include <memory>\n#include <utility>\n\n#include \"common/assert.h\"\n#include \"common/settings.h\"\n#include \"common/settings_enums.h\""
  ],
  [
    "    }\n\n    void ReleaseChannel(Control::ChannelState& to_release) {\n        // The canonical host scheduler and worker also implement ordered retirement.\n        // TickWork also runs inside draws, under Scheduler::Push's shared\n        // epoch lease and GPU execution mutex. RetireChannel needs both\n        // locks exclusively. Queue a distinct, blocking FIFO worker command",
    "    }\n\n    void ReleaseChannel(Control::ChannelState& to_release) {\n#if defined(PS5_NATIVE)\n        // TickWork also runs inside draws, under Scheduler::Push's shared\n        // epoch lease and GPU execution mutex. RetireChannel needs both\n        // locks exclusively. Queue a distinct, blocking FIFO worker command"
  ],
  [
    "            if (it != channels.end() && it->second == owner)\n                channels.erase(it);\n        }, is_async);\n    }\n\n    /// Binds a renderer to the GPU.",
    "            if (it != channels.end() && it->second == owner)\n                channels.erase(it);\n        }, is_async);\n#else\n        // Host/non-PS5 scheduler has no native epoch-retirement API.\n        // Preserve its original behavior; no platform-wide ABI change.\n        UNIMPLEMENTED();\n#endif\n    }\n\n    /// Binds a renderer to the GPU."
  ],
  [
    "        WaitForSyncOperation(fence);\n    }\n\n#ifdef PS5_NATIVE\n    bool TryRetireNativeMappings() {\n        // This synchronous IPC path must not join its own GPU worker.\n        if (VideoCommon::GPUThread::IsWorkerThread() ||\n            shutting_down.load(std::memory_order_acquire)) {\n            return false;\n        }\n        // A stopped queue can abandon a command without executing it.\n        // Own the receipt independently of the caller; never infer success\n        // from the return of the blocking queue operation alone.\n        auto retired = std::make_shared<std::atomic_bool>(false);\n        gpu_thread.RetireChannelAtBoundary([this, retired] {\n            if (shutting_down.load(std::memory_order_acquire) ||\n                scheduler.HasPendingNativeChannels()) {\n                return;\n            }\n            // Native Vulkan's forced fence is non-stubbed and waits for\n            // actual backend retirement, independent of guest fence policy.\n            renderer->ReadRasterizer()->ReleaseFences(true);\n            retired->store(true, std::memory_order_release);\n        }, is_async);\n        return retired->load(std::memory_order_acquire) &&\n               !shutting_down.load(std::memory_order_acquire);\n    }\n#endif\n\n    /// Tick pending requests within the GPU.\n    void TickWork() {\n        // Lichii: draws tick even when no CPU sync operation is queued.",
    "        WaitForSyncOperation(fence);\n    }\n\n    /// Tick pending requests within the GPU.\n    void TickWork() {\n        // Lichii: draws tick even when no CPU sync operation is queued."
  ],
  [
    "    impl->WaitForIdle();\n}\n\n#ifdef PS5_NATIVE\nbool GPU::TryRetireNativeMappings() {\n    return impl->TryRetireNativeMappings();\n}\n#endif\n\nvoid GPU::ObtainContext() {\n    impl->ObtainContext();\n}",
    "    impl->WaitForIdle();\n}\n\nvoid GPU::ObtainContext() {\n    impl->ObtainContext();\n}"
  ]
]

def restore_vulkan_before_native_retirement(source: str, git_blob) -> str:
    assert git_blob(source) == NATIVE_RETIRE_CURRENT, "Unreviewed native Vulkan retirement successor"
    for newer, earlier in NATIVE_RETIRE_HUNKS:
        assert source.count(newer) == 1, "Ambiguous reviewed native Vulkan retirement hunk"
        source = source.replace(newer, earlier, 1)
    assert git_blob(source) == NATIVE_RETIRE_PREDECESSOR, "Vulkan native retirement reconstruction changed other GPU bytes"
    return source
