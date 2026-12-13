// SPDX-FileCopyrightText: Copyright 2026 Eden Emulator Project
// SPDX-License-Identifier: GPL-3.0-or-later

// SPDX-FileCopyrightText: Copyright 2018 yuzu Emulator Project
// SPDX-License-Identifier: GPL-2.0-or-later

#pragma once

#include <array>
#include <atomic>
#include <limits>
#include <memory>
#include <string>
#include <variant>

#include "common/dynamic_library.h"
#include "video_core/host1x/gpu_device_memory_manager.h"
#include "video_core/renderer_base.h"
#ifdef HAS_LSFG
#include "video_core/renderer_vulkan/present/frame_gen.h"
#endif
#include "video_core/renderer_vulkan/vk_blit_screen.h"
#include "video_core/renderer_vulkan/vk_present_manager.h"
#include "video_core/renderer_vulkan/vk_rasterizer.h"
#include "video_core/renderer_vulkan/vk_scheduler.h"
#include "video_core/renderer_vulkan/vk_state_tracker.h"
#include "video_core/renderer_vulkan/vk_swapchain.h"
#include "video_core/renderer_vulkan/vk_turbo_mode.h"
#include "video_core/vulkan_common/vulkan_device.h"
#include "video_core/vulkan_common/vulkan_memory_allocator.h"
#include "video_core/vulkan_common/vulkan_wrapper.h"
#include "mihawk_capture_fences.h"
#include "framegen_present_gate.h"

namespace Core::Memory {
class Memory;
}

namespace Tegra {
class GPU;
}

namespace Eden::FeatureLab { class MihawkNativeSession; class Fsr3OpticalSession; }

namespace Vulkan {

Device CreateDevice(const vk::Instance& instance, const vk::InstanceDispatch& dld,
                    VkSurfaceKHR surface);

class RendererVulkan final : public VideoCore::RendererBase {
public:
    explicit RendererVulkan(Core::Frontend::EmuWindow& emu_window,
                            Tegra::MaxwellDeviceMemoryManager& device_memory_, Tegra::GPU& gpu_,
                            std::unique_ptr<Core::Frontend::GraphicsContext> context_);
    ~RendererVulkan() override;

    void PresentLoading();
    void Composite(std::span<const Tegra::FramebufferConfig> framebuffers) override;
    // Native PS5 uses this header instead of the vendor's portable Vulkan header.
    // The guest BufferQueue must not release a source image before its Vulkan read retires.
    [[nodiscard]] bool IsCompositeGpuComplete() override {
        const u64 tick = last_composite_tick.load(std::memory_order_acquire);
        return tick == 0 || (tick != std::numeric_limits<u64>::max() && scheduler.IsRetired(tick));
    }

    std::vector<u8> GetAppletCaptureBuffer() override;

    VideoCore::RasterizerInterface* ReadRasterizer() override {
        return &rasterizer;
    }

    [[nodiscard]] std::string GetDeviceVendor() const override {
        return device.GetDriverName();
    }

    // Enhanced platform-specific initialization
    void InitializePlatformSpecific();

private:
    void InterpolateFrames(Frame* prev_frame, Frame* curr_frame);
    Frame* previous_frame = nullptr;  // Store the previous frame for interpolation
    VkCommandBuffer BeginSingleTimeCommands();
    void EndSingleTimeCommands(VkCommandBuffer command_buffer);
    void Report() const;

    vk::Buffer RenderToBuffer(std::span<const Tegra::FramebufferConfig> framebuffers,
                              const Layout::FramebufferLayout& layout, VkFormat format,
                              VkDeviceSize buffer_size);
    void RenderScreenshot(std::span<const Tegra::FramebufferConfig> framebuffers);
    bool RenderAppletCaptureLayer(std::span<const Tegra::FramebufferConfig> framebuffers);
    // Zero from Flush is not a valid retirement receipt: quarantine instead.
    void PublishCompositeTick(u64 tick) noexcept {
        last_composite_tick.store(tick ? tick : std::numeric_limits<u64>::max(),
                                  std::memory_order_release);
    }
    void FlushUnpresentedAppletCapture(bool captured);

    std::vector<Tegra::FramebufferConfig> applet_capture_layers;
    std::vector<Tegra::FramebufferConfig> screenshot_layer_scratch;

    Tegra::MaxwellDeviceMemoryManager& device_memory;
    Tegra::GPU& gpu;

    std::shared_ptr<Common::DynamicLibrary> library;
    vk::InstanceDispatch dld;

    // Keep original handles for compatibility with existing code
    vk::Instance instance;

    vk::DebugUtilsMessenger debug_messenger;

    vk::SurfaceKHR surface;

    Device device;
    MemoryAllocator memory_allocator;
    StateTracker state_tracker;
    Scheduler scheduler;
    std::atomic<u64> last_composite_tick{};
    Swapchain swapchain;
    PresentManager present_manager;
    BlitScreen blit_swapchain;
    BlitScreen blit_capture;
    BlitScreen blit_applet;
    RasterizerVulkan rasterizer;
#ifdef HAS_LSFG
    FrameGen frame_gen;
#endif
    std::optional<TurboMode> turbo_mode;
    // One native session per renderer/title, destroyed before VkDevice.
    std::unique_ptr<Eden::FeatureLab::MihawkNativeSession> mihawk_native;
    bool mihawk_init_attempted = false;
    Eden::FeatureLab::MihawkCaptureFences mihawk_capture_fences{};
    Eden::FeatureLab::FramegenPresentGate mihawk_present_gate{};
    u64 mihawk_source_sequence = 0;
    u64 mihawk_previous_source_ns = 0;
    // Source-only AMD FSR3 optical flow (distinct from FSR1 upscaling).
    std::unique_ptr<Eden::FeatureLab::Fsr3OpticalSession> fsr3_optical;
    Eden::FeatureLab::FramegenPresentGate fsr3_present_gate{};
    bool fsr3_init_attempted = false;
    u64 fsr3_source_sequence = 0;
    u64 fsr3_previous_source_ns = 0;
    u64 fsr3_last_capture_tick = 0;
    u64 fsr3_last_capture_id = 0;

#ifdef PS5_NATIVE
    // Immutable, title-scoped upload storage. Scheduler drains in destructor
    // before this buffer is destroyed; never retire it while a copy is queued.
    vk::Buffer loading_artwork_buffer{};
    u32 loading_artwork_width{}, loading_artwork_height{}, loading_artwork_attempts{};
    VkFormat loading_artwork_format{VK_FORMAT_UNDEFINED};
    u64 loading_artwork_tick{};
    bool loading_artwork_unavailable{};
#endif
    bool loading_boot_trace{true};
    Frame applet_frame{};
};

} // namespace Vulkan
