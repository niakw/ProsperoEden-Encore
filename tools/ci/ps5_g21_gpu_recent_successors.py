# SPDX-License-Identifier: GPL-3.0-or-later
"""Pinned G21 review receipts for subsequent live GL GPU owners.

These exact per-file reverse deltas reproduce the earlier historical G21
source byte-for-byte, in memory only. Native/host source and tests are not
changed; any future file update requires explicit review before admission.
"""
# filename -> (shipping live Git blob, exact immediate predecessor, reverse hunks)
RECENT = {
  "gpu_gl_host.cpp": [
    "98fc985983b52e728d037fbcdf4a47527a487f83",
    "f9b74ccd3f2f146fb1abc3942caa338355e18b67",
    [
      [
        "#include <list>\n#include <memory>\n#include <utility>\n#include <vector>\n\n#include \"common/assert.h\"\n#include \"common/settings.h\"\n#include \"common/settings_enums.h\"\n#include \"core/core.h\"\n#include \"core/native_renderer_lifetime.h\"\n#include \"core/core_timing.h\"\n#include \"core/gpu_dirty_memory_manager.h\"\n#include \"core/frontend/emu_window.h\"\n#include \"core/frontend/graphics_context.h\"\n#include \"core/hle/service/nvdrv/nvdata.h\"",
        "#include <list>\n#include <memory>\n#include <utility>\n\n#include \"common/assert.h\"\n#include \"common/settings.h\"\n#include \"common/settings_enums.h\"\n#include \"core/core.h\"\n#include \"core/native_renderer_lifetime.h\"\n#include \"core/core_timing.h\"\n#include \"core/frontend/emu_window.h\"\n#include \"core/frontend/graphics_context.h\"\n#include \"core/hle/service/nvdrv/nvdata.h\""
      ],
      [
        "\n    /// Synchronizes CPU writes with Host GPU memory.\n    void InvalidateGPUCache() {\n        // Gather owns its collector lock. Publish the entire batch afterwards,\n        // so cache readback can inspect pending CPU writes without reentering it.\n        std::vector<std::pair<DAddr, u64>> writes;\n        std::function<void(PAddr, size_t)> callback_writes(\n            [&writes](PAddr address, size_t size) { writes.emplace_back(address, size); });\n        system.GatherGPUDirtyMemory(callback_writes);\n        if (!writes.empty()) renderer->ReadRasterizer()->OnCacheInvalidations(writes);\n    }\n\n    void ForEachPendingCpuWrite(const std::function<void(DAddr, size_t)>& callback) {\n        for (auto& manager : system.GetGPUDirtyMemoryManager()) manager.ForEachPending(callback);\n    }\n\n    /// Signal the ending of command list.\n    void OnCommandListEnd() {\n        renderer->ReadRasterizer()->ReleaseFences(false);",
        "\n    /// Synchronizes CPU writes with Host GPU memory.\n    void InvalidateGPUCache() {\n        std::function<void(PAddr, size_t)> callback_writes([this](PAddr address, size_t size) {\n            renderer->ReadRasterizer()->OnCacheInvalidation(address, size);\n        });\n        system.GatherGPUDirtyMemory(callback_writes);\n    }\n\n    /// Signal the ending of command list.\n    void OnCommandListEnd() {\n        renderer->ReadRasterizer()->ReleaseFences(false);"
      ],
      [
        "        }\n        raster_area.preemtive = true;\n        const u64 fence = RequestSyncOperation([this, raster_area]() {\n            // Apply collected guest writes on the GPU owner before publishing readback.\n            InvalidateGPUCache();\n            renderer->ReadRasterizer()->FlushRegion(raster_area.start_address, raster_area.end_address - raster_area.start_address);\n        });\n        gpu_thread.TickGPU(is_async);",
        "        }\n        raster_area.preemtive = true;\n        const u64 fence = RequestSyncOperation([this, raster_area]() {\n            renderer->ReadRasterizer()->FlushRegion(raster_area.start_address, raster_area.end_address - raster_area.start_address);\n        });\n        gpu_thread.TickGPU(is_async);"
      ],
      [
        "        gpu_thread.TickGPU(is_async);\n    }\n\n    // Do not block VSync while a previous GPU composite is still executing.\n    // The pending fence remains owned by the GPU: callers must not release\n    // acquired GraphicBuffers or queue another composite until it completes.\n    bool TryWaitForComposite() {\n        const u64 fence = pending_composite_fence;\n        if (fence == 0) {\n            return true;\n        }\n        if (shutting_down.load(std::memory_order_relaxed)) {\n            pending_composite_fence = 0;\n            return true;\n        }\n        if (CurrentSyncRequestFence() < fence) {\n            return false;\n        }\n        // Already completed; retain WaitForSyncOperation's native failure\n        // propagation contract without parking the VSync owner in a GPU wait.\n        WaitForSyncOperation(fence);\n        pending_composite_fence = 0;\n        return true;\n    }\n\n    void WaitForComposite() {\n        const u64 fence = pending_composite_fence;\n        if (fence == 0) {",
        "        gpu_thread.TickGPU(is_async);\n    }\n\n    void WaitForComposite() {\n        const u64 fence = pending_composite_fence;\n        if (fence == 0) {"
      ],
      [
        "    impl->InvalidateGPUCache();\n}\n\nvoid GPU::ForEachPendingCpuWrite(const std::function<void(DAddr, size_t)>& callback) {\n    impl->ForEachPendingCpuWrite(callback);\n}\n\nvoid GPU::OnCommandListEnd() {\n    impl->OnCommandListEnd();\n}",
        "    impl->InvalidateGPUCache();\n}\n\nvoid GPU::OnCommandListEnd() {\n    impl->OnCommandListEnd();\n}"
      ],
      [
        "    impl->RequestComposite(std::move(layers), std::move(fences));\n}\n\nbool GPU::TryWaitForComposite() {\n    return impl->TryWaitForComposite();\n}\n\nvoid GPU::WaitForComposite() {\n    impl->WaitForComposite();\n}",
        "    impl->RequestComposite(std::move(layers), std::move(fences));\n}\n\nvoid GPU::WaitForComposite() {\n    impl->WaitForComposite();\n}"
      ]
    ]
  ],
  "gpu_gl_host_dev.cpp": [
    "1bfe96c9c3946ac723a712c7eaee465d70bd02ab",
    "8fd3d5cfa2dda24c3be6663ec842feb232995723",
    [
      [
        "        gpu_thread.TickGPU(is_async);\n    }\n\n    // Do not block VSync while a previous GPU composite is still executing.\n    // The pending fence remains owned by the GPU: callers must not release\n    // acquired GraphicBuffers or queue another composite until it completes.\n    bool TryWaitForComposite() {\n        const u64 fence = pending_composite_fence;\n        if (fence == 0) {\n            return true;\n        }\n        if (shutting_down.load(std::memory_order_relaxed)) {\n            pending_composite_fence = 0;\n            return true;\n        }\n        if (CurrentSyncRequestFence() < fence) {\n            return false;\n        }\n        // Already completed; retain WaitForSyncOperation's native failure\n        // propagation contract without parking the VSync owner in a GPU wait.\n        WaitForSyncOperation(fence);\n        pending_composite_fence = 0;\n        return true;\n    }\n\n    void WaitForComposite() {\n        const u64 fence = pending_composite_fence;\n        if (fence == 0) {",
        "        gpu_thread.TickGPU(is_async);\n    }\n\n    void WaitForComposite() {\n        const u64 fence = pending_composite_fence;\n        if (fence == 0) {"
      ],
      [
        "    impl->RequestComposite(std::move(layers), std::move(fences));\n}\n\nbool GPU::TryWaitForComposite() {\n    return impl->TryWaitForComposite();\n}\n\nvoid GPU::WaitForComposite() {\n    impl->WaitForComposite();\n}",
        "    impl->RequestComposite(std::move(layers), std::move(fences));\n}\n\nvoid GPU::WaitForComposite() {\n    impl->WaitForComposite();\n}"
      ]
    ]
  ],
  "gpu_gl_native.cpp": [
    "3b2f3472e11cd6d2c8655ffc0bc0cf7799b8499a",
    "490f6f08991ea30212c8ecaedbd314e6762ae02d",
    [
      [
        "        }\n        raster_area.preemtive = true;\n        const u64 fence = RequestSyncOperation([this, raster_area]() {\n            // Apply collected guest writes on the GPU owner before publishing readback.\n            InvalidateGPUCache();\n            renderer->ReadRasterizer()->FlushRegion(raster_area.start_address, raster_area.end_address - raster_area.start_address);\n        });\n        gpu_thread.TickGPU(is_async);",
        "        }\n        raster_area.preemtive = true;\n        const u64 fence = RequestSyncOperation([this, raster_area]() {\n            renderer->ReadRasterizer()->FlushRegion(raster_area.start_address, raster_area.end_address - raster_area.start_address);\n        });\n        gpu_thread.TickGPU(is_async);"
      ],
      [
        "    }\n\n    void RequestComposite(std::vector<Tegra::FramebufferConfig>&& layers, std::vector<Service::Nvidia::NvFence>&& fences) {\n        const auto submitted = std::make_shared<std::atomic_bool>(false);\n        const size_t num_fences{fences.size()};\n        size_t current_request_counter{};\n        if (num_fences != 0) {",
        "    }\n\n    void RequestComposite(std::vector<Tegra::FramebufferConfig>&& layers, std::vector<Service::Nvidia::NvFence>&& fences) {\n        const size_t num_fences{fences.size()};\n        size_t current_request_counter{};\n        if (num_fences != 0) {"
      ],
      [
        "            }\n        }\n        pending_composite_fence = RequestSyncOperation(\n            [this, current_request_counter, num_fences, submitted, composite_layers = std::move(layers),\n             composite_fences = std::move(fences)] {\n                if (num_fences == 0) {\n                    renderer->Composite(composite_layers);\n                    submitted->store(true, std::memory_order_release);\n                    return;\n                }\n                auto& syncpoint_manager = system.Host1x().GetSyncpointManager();\n                const auto executer = [this, current_request_counter, submitted, composite_layers]() {\n                    {\n                        std::unique_lock<std::mutex> lk(request_swap_mutex);\n                        if (--request_swap_counters[current_request_counter] != 0) {",
        "            }\n        }\n        pending_composite_fence = RequestSyncOperation(\n            [this, current_request_counter, num_fences, composite_layers = std::move(layers),\n             composite_fences = std::move(fences)] {\n                if (num_fences == 0) {\n                    renderer->Composite(composite_layers);\n                    return;\n                }\n                auto& syncpoint_manager = system.Host1x().GetSyncpointManager();\n                const auto executer = [this, current_request_counter, composite_layers]() {\n                    {\n                        std::unique_lock<std::mutex> lk(request_swap_mutex);\n                        if (--request_swap_counters[current_request_counter] != 0) {"
      ],
      [
        "                        free_swap_counters.push_back(current_request_counter);\n                    }\n                    renderer->Composite(composite_layers);\n                    submitted->store(true, std::memory_order_release);\n                };\n                for (size_t i = 0; i < num_fences; i++) {\n                    syncpoint_manager.RegisterGuestAction(composite_fences[i].id,\n                                                          composite_fences[i].value, executer);\n                }\n            });\n        pending_composite_completion = submitted;\n        gpu_thread.TickGPU(is_async);\n    }\n\n    // Do not block VSync while a previous GPU composite is still executing.\n    // The pending fence remains owned by the GPU: callers must not release\n    // acquired GraphicBuffers or queue another composite until it completes.\n    bool TryWaitForComposite() {\n        const u64 fence = pending_composite_fence;\n        if (fence == 0) {\n            return true;\n        }\n        if (shutting_down.load(std::memory_order_relaxed)) {\n            pending_composite_completion.reset();\n            pending_composite_fence = 0;\n            return true;\n        }\n        if (CurrentSyncRequestFence() < fence) {\n            return false;\n        }\n        // Already completed; retain WaitForSyncOperation's native failure\n        // propagation contract without parking the VSync owner in a GPU wait.\n        WaitForSyncOperation(fence);\n        // Both the producer fence and the actual Vulkan blit must complete.\n        // Never block the VSync owner or manufacture GPU progress.\n        if (!pending_composite_completion ||\n            !pending_composite_completion->load(std::memory_order_acquire) ||\n            !renderer->IsCompositeGpuComplete()) {\n            return false;\n        }\n        pending_composite_completion.reset();\n        pending_composite_fence = 0;\n        return true;\n    }\n\n    void WaitForComposite() {\n        const u64 fence = pending_composite_fence;\n        if (fence == 0) {",
        "                        free_swap_counters.push_back(current_request_counter);\n                    }\n                    renderer->Composite(composite_layers);\n                };\n                for (size_t i = 0; i < num_fences; i++) {\n                    syncpoint_manager.RegisterGuestAction(composite_fences[i].id,\n                                                          composite_fences[i].value, executer);\n                }\n            });\n        gpu_thread.TickGPU(is_async);\n    }\n\n    void WaitForComposite() {\n        const u64 fence = pending_composite_fence;\n        if (fence == 0) {"
      ],
      [
        "    std::mutex request_swap_mutex;\n    bool sync_requests_stopped{}; // Protected by sync_request_mutex.\n    u64 pending_composite_fence{};\n    std::shared_ptr<std::atomic_bool> pending_composite_completion;\n    VideoCommon::GPUThread::ThreadManager gpu_thread;\n};\n",
        "    std::mutex request_swap_mutex;\n    bool sync_requests_stopped{}; // Protected by sync_request_mutex.\n    u64 pending_composite_fence{};\n    VideoCommon::GPUThread::ThreadManager gpu_thread;\n};\n"
      ],
      [
        "    impl->RequestComposite(std::move(layers), std::move(fences));\n}\n\nbool GPU::TryWaitForComposite() {\n    return impl->TryWaitForComposite();\n}\n\nvoid GPU::WaitForComposite() {\n    impl->WaitForComposite();\n}",
        "    impl->RequestComposite(std::move(layers), std::move(fences));\n}\n\nvoid GPU::WaitForComposite() {\n    impl->WaitForComposite();\n}"
      ],
      [
        "    impl->WaitForIdle();\n}\n\n#ifdef PS5_NATIVE\nbool GPU::TryRetireNativeMappings() {\n    // Native image retirement requires the strict Vulkan fence owner.\n    return false;\n}\n#endif\n\nvoid GPU::ObtainContext() {\n    impl->ObtainContext();\n}",
        "    impl->WaitForIdle();\n}\n\nvoid GPU::ObtainContext() {\n    impl->ObtainContext();\n}"
      ]
    ]
  ],
  "gpu_gl_native_dev.cpp": [
    "bc21c37fb6ad9794b1798c08e9126eef704829dc",
    "9a1135b76e2af5f1602def1d903f37be4b7bd4f1",
    [
      [
        "        gpu_thread.TickGPU(is_async);\n    }\n\n    // Do not block VSync while a previous GPU composite is still executing.\n    // The pending fence remains owned by the GPU: callers must not release\n    // acquired GraphicBuffers or queue another composite until it completes.\n    bool TryWaitForComposite() {\n        const u64 fence = pending_composite_fence;\n        if (fence == 0) {\n            return true;\n        }\n        if (shutting_down.load(std::memory_order_relaxed)) {\n            pending_composite_fence = 0;\n            return true;\n        }\n        if (CurrentSyncRequestFence() < fence) {\n            return false;\n        }\n        // Already completed; retain WaitForSyncOperation's native failure\n        // propagation contract without parking the VSync owner in a GPU wait.\n        WaitForSyncOperation(fence);\n        pending_composite_fence = 0;\n        return true;\n    }\n\n    void WaitForComposite() {\n        const u64 fence = pending_composite_fence;\n        if (fence == 0) {",
        "        gpu_thread.TickGPU(is_async);\n    }\n\n    void WaitForComposite() {\n        const u64 fence = pending_composite_fence;\n        if (fence == 0) {"
      ],
      [
        "    impl->RequestComposite(std::move(layers), std::move(fences));\n}\n\nbool GPU::TryWaitForComposite() {\n    return impl->TryWaitForComposite();\n}\n\nvoid GPU::WaitForComposite() {\n    impl->WaitForComposite();\n}",
        "    impl->RequestComposite(std::move(layers), std::move(fences));\n}\n\nvoid GPU::WaitForComposite() {\n    impl->WaitForComposite();\n}"
      ]
    ]
  ]
}
CURRENT = {filename: values[0] for filename, values in RECENT.items()}

def restore_reviewed_gl_successor(filename: str, source: str, git_blob) -> str:
    if filename not in RECENT or git_blob(source) != RECENT[filename][0]:
        return source
    live_sha, prior_sha, hunks = RECENT[filename]
    assert git_blob(source) == live_sha
    for newer, earlier in hunks:
        assert source.count(newer) == 1, ("Ambiguous GL owner successor hunk", filename)
        source = source.replace(newer, earlier, 1)
    assert git_blob(source) == prior_sha, ("GL owner reconstruction changed unrelated bytes", filename)
    return source
