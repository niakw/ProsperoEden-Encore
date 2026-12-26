// SPDX-FileCopyrightText: Copyright 2026 Eden Emulator Project
// SPDX-License-Identifier: GPL-3.0-or-later

// SPDX-FileCopyrightText: Copyright 2018 yuzu Emulator Project
// SPDX-License-Identifier: GPL-2.0-or-later

#include <algorithm>
#include <array>
#include <atomic>
#include <cstring>
#include <exception>
#include <memory>
#include <optional>
#include <utility>
#include <cstdio>
#include <string>
#include <vector>

#include <fmt/ranges.h>
#include <algorithm>
#include <chrono>
#include <limits>

#include "common/logging.h"
#include <ranges>
#include "common/scope_exit.h"
#include "common/settings.h"
#include "core/core_timing.h"
#include "core/frontend/graphics_context.h"
#include "video_core/capture.h"
#include "video_core/gpu.h"
#include "video_core/present.h"
#include "video_core/renderer_vulkan/present/util.h"
#include "video_core/renderer_vulkan/renderer_vulkan.h"
#include "prosperoeden/pe/platform/display_egl.hpp"
#include "display_refresh.h"
#include "frame_metrics.h"
#include "gpu_failure.h"
#include "fsr3_optical_session.h"
#include "hud.h"
#include "loading_artwork_transfer.hpp"
#include "mihawk_native_session.h"
#include "mihawk_session_resize.h"
#include "storage_paths.h"
#include "video_core/renderer_vulkan/vk_blit_screen.h"
#include "video_core/renderer_vulkan/vk_rasterizer.h"
#include "video_core/renderer_vulkan/vk_scheduler.h"
#include "video_core/renderer_vulkan/vk_state_tracker.h"
#include "video_core/renderer_vulkan/vk_swapchain.h"
#include "video_core/textures/decoders.h"
#include "video_core/vulkan_common/vulkan_debug_callback.h"
#include "video_core/vulkan_common/vulkan_device.h"
#include "video_core/vulkan_common/vulkan_instance.h"
#include "video_core/vulkan_common/vulkan_library.h"
#include "video_core/vulkan_common/vulkan_memory_allocator.h"
#include "video_core/vulkan_common/vulkan_surface.h"
#include "video_core/vulkan_common/vulkan_wrapper.h"
#ifdef __ANDROID__
#include <jni.h>
#endif
namespace Vulkan {
namespace {

constexpr VkExtent2D CaptureImageSize{
    .width = VideoCore::Capture::LinearWidth,
    .height = VideoCore::Capture::LinearHeight,
};

#ifdef HAS_LSFG
[[nodiscard]] VkExtent2D GuestExtent(std::span<const Tegra::FramebufferConfig> framebuffers) {
    if (framebuffers.empty()) {
        return VkExtent2D{};
    }

    const auto& framebuffer = framebuffers.front();
    if (framebuffer.crop_rect.IsEmpty()) {
        return VkExtent2D{.width = framebuffer.width, .height = framebuffer.height};
    }
    return VkExtent2D{
        .width = static_cast<u32>(framebuffer.crop_rect.GetWidth()),
        .height = static_cast<u32>(framebuffer.crop_rect.GetHeight()),
    };
}
#endif

constexpr VkExtent3D CaptureImageExtent{
    .width = VideoCore::Capture::LinearWidth,
    .height = VideoCore::Capture::LinearHeight,
    .depth = VideoCore::Capture::LinearDepth,
};

constexpr VkFormat CaptureFormat = VK_FORMAT_A8B8G8R8_UNORM_PACK32;

std::string GetReadableVersion(u32 version) {
    return fmt::format("{}.{}.{}", VK_VERSION_MAJOR(version), VK_VERSION_MINOR(version),
                       VK_VERSION_PATCH(version));
}

std::string GetDriverVersion(const Device& device) {
    // Extracted from
    // https://github.com/SaschaWillems/vulkan.gpuinfo.org/blob/5dddea46ea1120b0df14eef8f15ff8e318e35462/functions.php#L308-L314
    const u32 version = device.GetDriverVersion();

    if (device.GetDriverID() == VK_DRIVER_ID_NVIDIA_PROPRIETARY) {
        const u32 major = (version >> 22) & 0x3ff;
        const u32 minor = (version >> 14) & 0x0ff;
        const u32 secondary = (version >> 6) & 0x0ff;
        const u32 tertiary = version & 0x003f;
        return fmt::format("{}.{}.{}.{}", major, minor, secondary, tertiary);
    }
    if (device.GetDriverID() == VK_DRIVER_ID_INTEL_PROPRIETARY_WINDOWS) {
        const u32 major = version >> 14;
        const u32 minor = version & 0x3fff;
        return fmt::format("{}.{}", major, minor);
    }
    return GetReadableVersion(version);
}

std::string BuildCommaSeparatedExtensions(
    const std::set<std::string, std::less<>>& available_extensions) {
    return fmt::format("{}", fmt::join(available_extensions, ","));
}

vk::SurfaceKHR CreateHandoffSurface(
    const vk::Instance& instance,
    const Core::Frontend::EmuWindow::WindowSystemInfo& window_info) {
#ifdef PS5_NATIVE
    if (pe::ps5::Display::has_deferred_scanout() &&
        Eden::Display::requested_hz.load(std::memory_order_relaxed) >= 120) {
        // 119.88 Hz must be qualified by VideoOut while display modes are
        // enumerated. Keep the established early takeover for that case.
        if (!pe::ps5::Display::close_deferred_scanout())
            throw std::runtime_error{"Could not release launcher VideoOut before 120 Hz surface qualification"};
        std::fprintf(stderr,
                     "EDEN_GL_VK_SCANOUT_HANDOFF release=1 boundary=create_surface reason=120hz\n");
    } else if (pe::ps5::Display::has_deferred_scanout()) {
        // The maintained WSI reports the fixed 59.94 Hz mode without opening
        // VideoOut. Keep EGL presenting through surface + logical-device setup.
        std::fprintf(stderr,
                     "EDEN_GL_VK_SCANOUT_HANDOFF retained=1 boundary=pre_swapchain\n");
    }
#endif
    return CreateSurface(instance, window_info);
}

VkSurfaceKHR PrepareHandoffSwapchain(vk::SurfaceKHR& surface) {
#ifdef PS5_NATIVE
    if (pe::ps5::Display::has_deferred_scanout()) {
        // The 60 Hz WSI takes VideoOut in swapchain creation, not mode
        // enumeration. Stop/join EGL immediately before that exact owner
        // boundary: never overlap two scanout owners, while avoiding the
        // former device/allocator/scheduler-sized black interval.
        if (!pe::ps5::Display::close_deferred_scanout())
            throw std::runtime_error{"Could not release launcher VideoOut before Vulkan swapchain creation"};
        std::fprintf(stderr,
                     "EDEN_GL_VK_SCANOUT_HANDOFF release=1 boundary=create_swapchain reason=60hz\n");
    }
#endif
    return *surface;
}

} // Anonymous namespace

Device CreateDevice(const vk::Instance& instance, const vk::InstanceDispatch& dld, VkSurfaceKHR surface) {
    std::fprintf(stderr, "EDEN_VULKAN_BOOT stage=device_enumerate_begin\n");
    const std::vector<VkPhysicalDevice> devices = instance.EnumeratePhysicalDevices();
    const u32 device_index = Settings::values.vulkan_device.GetValue();
    if (device_index >= u32(devices.size())) {
        LOG_ERROR(Render_Vulkan, "Invalid device index {}!", device_index);
        throw vk::Exception(VK_ERROR_INITIALIZATION_FAILED);
    }
    const vk::PhysicalDevice physical_device(devices[device_index], dld);
    std::fprintf(stderr, "EDEN_VULKAN_BOOT stage=device_create_begin\n");
    return Device(*instance, physical_device, surface, dld);
}

RendererVulkan::RendererVulkan(Core::Frontend::EmuWindow& emu_window,
                               Tegra::MaxwellDeviceMemoryManager& device_memory_,
                               Tegra::GPU& gpu_,
                               std::unique_ptr<Core::Frontend::GraphicsContext> context_)
try
    : RendererBase(emu_window, std::move(context_))
    , device_memory(device_memory_)
    , gpu(gpu_)
    , library(OpenLibrary(context.get()))
    , dld()
    // Create raw Vulkan instance first
    , instance(CreateInstance(*library,
                            dld,
                            VK_API_VERSION_1_1,
                            render_window.GetWindowInfo().type,
                            Settings::values.renderer_debug.GetValue()))
    // Create debug messenger if debug is enabled
    , debug_messenger(Settings::values.renderer_debug ? CreateDebugUtilsCallback(instance)
                                                    : vk::DebugUtilsMessenger{})
    // Create surface
    , surface(CreateHandoffSurface(instance, render_window.GetWindowInfo()))
    , device(CreateDevice(instance, dld, *surface))
    , memory_allocator((std::fprintf(stderr, "EDEN_VULKAN_BOOT stage=device_ready\n"), device))
    , state_tracker()
    , scheduler((std::fprintf(stderr, "EDEN_VULKAN_BOOT stage=allocator_ready\n"), device), state_tracker)
    , swapchain((std::fprintf(stderr, "EDEN_VULKAN_BOOT stage=swapchain_begin\n"),
                 PrepareHandoffSwapchain(surface)),
                device,
                scheduler,
               render_window.GetFramebufferLayout().width,
               render_window.GetFramebufferLayout().height)
    , present_manager((std::fprintf(stderr, "EDEN_VULKAN_BOOT stage=swapchain_ready\n"), instance),
                      render_window,
                      device,
                      memory_allocator,
                      scheduler,
                      swapchain,
                      surface)
    , blit_swapchain((std::fprintf(stderr, "EDEN_VULKAN_BOOT stage=present_manager_ready\n"), device_memory),
                   device,
                   memory_allocator,
                   present_manager,
                   scheduler,
                   PresentFiltersForDisplay)
    , blit_capture(device_memory,
                   device,
                   memory_allocator,
                   present_manager,
                   scheduler,
                   PresentFiltersForDisplay)
    , blit_applet(device_memory,
                  device,
                  memory_allocator,
                  present_manager,
                  scheduler,
                  PresentFiltersForAppletCapture)
    , rasterizer(render_window, gpu, device_memory, device, memory_allocator, state_tracker, scheduler)
#ifdef HAS_LSFG
    , frame_gen(memory_allocator, scheduler)
#endif
{

    if (Settings::values.renderer_force_max_clock.GetValue() && device.ShouldBoostClocks()) {
        turbo_mode.emplace(instance, dld);
        scheduler.RegisterOnSubmit([this] { turbo_mode->QueueSubmitted(); });
    }

    std::fprintf(stderr, "EDEN_VULKAN_BOOT stage=renderer_members_ready\n");
    PresentLoading();
    std::fprintf(stderr, "EDEN_VULKAN_BOOT stage=loading_present_returned\n");
    Report();
} catch (const vk::Exception& exception) {
#ifdef PS5_NATIVE
    // A failure before PrepareHandoffSwapchain must not strand the retained
    // launcher EGL owner and its presenter thread.
    if (pe::ps5::Display::has_deferred_scanout())
        (void)pe::ps5::Display::close_deferred_scanout();
#endif
    LOG_ERROR(Render_Vulkan, "Vulkan initialization failed with error: {}", exception.what());
    throw std::runtime_error{fmt::format("Vulkan initialization error {}", exception.what())};
}

RendererVulkan::~RendererVulkan() {
    try {
        scheduler.RegisterOnSubmit([] {});
        // Normal path drains real work before stopping host queue producers.
        scheduler.WaitWorker();
        scheduler.Finish();
        present_manager.WaitPresent();
    } catch (...) {
        ::Eden::RecordGpuFailure(std::current_exception());
    }

    // Guest execution has stopped. Fence callbacks may use the scheduler,
    // so join that producer first; join the scheduler before the presenter
    // so no late callback can enqueue another frame.
    rasterizer.StopFenceWorkerForShutdown();
    scheduler.StopForShutdown();
    present_manager.StopForShutdown();

    // Vulkan Lost Device: VK_ERROR_DEVICE_LOST is equivalent to VK_SUCCESS
    // ONLY for resource-in-use/pending-state determination, never guest
    // completion. All queue producers are joined before this call.
    const VkResult retired = device.GetLogical().WaitIdle();
    if (retired != VK_SUCCESS) {
        try { vk::Check(retired); }
        catch (...) { ::Eden::RecordGpuFailure(std::current_exception()); }
    }
    if (retired != VK_SUCCESS && retired != VK_ERROR_DEVICE_LOST) {
        // No retirement proof: releasing potentially live GPU objects is unsafe.
        std::terminate();
    }
    scheduler.ConfirmDeviceRetiredForShutdown(retired);
    mihawk_native.reset();
    fsr3_optical.reset();
}

void RendererVulkan::Composite(std::span<const Tegra::FramebufferConfig> framebuffers) {
    SCOPE_EXIT {
        render_window.OnFrameDisplayed();
    };

    const bool applet_capture_recorded = RenderAppletCaptureLayer(framebuffers);

    if (!render_window.IsShown()) {
#ifdef PS5_NATIVE
        {
            static std::atomic<u32> hidden_trace{};
            const u32 n = hidden_trace.fetch_add(1, std::memory_order_relaxed) + 1;
            if (n <= 8 || (n & (n - 1)) == 0)
                std::fprintf(stderr, "EDEN_R08_COMPOSITE_SKIP count=%u reason=hidden layers=%zu\n",
                             n, framebuffers.size());
        }
#endif
        // Hidden windows still record applet capture reads of guest images.
        FlushUnpresentedAppletCapture(applet_capture_recorded);
        return;
    }

    RenderScreenshot(framebuffers);
#ifdef PS5_NATIVE
    // Retire only after the final loading copy's actual GPU tick completes.
    // The cached tick can remain stale when no later submit refreshes it:
    // keep the first-guest-frame handoff from retaining the loading image.
    // IsRetired samples the timeline on a miss without WaitIdle / Finish.
    if (!framebuffers.empty() && loading_artwork_tick &&
        loading_artwork_tick != std::numeric_limits<u64>::max() &&
        scheduler.IsRetired(loading_artwork_tick)) {
        loading_artwork_buffer = {};
        blit_swapchain.RetireLoadingArtwork();
        Eden::LaunchHandoff::Clear();
        loading_artwork_unavailable = true;
        loading_artwork_tick = 0;
    }
#endif
#ifdef PS5_NATIVE
    {
        static std::atomic<u32> composite_trace{};
        const u32 n = composite_trace.fetch_add(1, std::memory_order_relaxed) + 1;
        if (n <= 8 || (n & (n - 1)) == 0) {
            const auto& layout = render_window.GetFramebufferLayout();
            std::fprintf(stderr,
                "EDEN_R08_COMPOSITE count=%u layers=%zu shown=%u loading_tick=%llu loading_unavail=%u loading_buf=%u layout=%ux%u\n",
                n, framebuffers.size(), render_window.IsShown() ? 1u : 0u,
                static_cast<unsigned long long>(loading_artwork_tick),
                loading_artwork_unavailable ? 1u : 0u,
                loading_artwork_buffer ? 1u : 0u,
                static_cast<unsigned>(layout.width), static_cast<unsigned>(layout.height));
            const size_t layer_limit = std::min<size_t>(framebuffers.size(), 16);
            for (size_t i = 0; i < layer_limit; ++i) {
                const auto& fb = framebuffers[i];
                std::fprintf(stderr,
                    "EDEN_R08_FB count=%u idx=%zu addr=%llx off=%llu %ux%u stride=%u pf=%u native=%u stack=%u crop_empty=%u\n",
                    n, i, static_cast<unsigned long long>(fb.address),
                    static_cast<unsigned long long>(fb.offset),
                    static_cast<unsigned>(fb.width), static_cast<unsigned>(fb.height),
                    static_cast<unsigned>(fb.stride), static_cast<unsigned>(fb.pixel_format),
                    fb.native_tiling ? 1u : 0u, fb.layer_stack_mask,
                    fb.crop_rect.IsEmpty() ? 1u : 0u);
            }
        }
    }
    {
        static std::atomic<u32> handoff_trace{};
        static u64 last_loading_tick{};
        static bool have_last_loading{};
        if (!have_last_loading || loading_artwork_tick != last_loading_tick) {
            last_loading_tick = loading_artwork_tick;
            have_last_loading = true;
            const u32 n = handoff_trace.fetch_add(1, std::memory_order_relaxed) + 1;
            if (n <= 16 || (n & (n - 1)) == 0) {
                std::fprintf(stderr,
                    "EDEN_R08_HANDOFF count=%u loading_tick=%llu unavailable=%u loading_buf=%u layers=%zu\n",
                    n, static_cast<unsigned long long>(loading_artwork_tick),
                    loading_artwork_unavailable ? 1u : 0u,
                    loading_artwork_buffer ? 1u : 0u, framebuffers.size());
            }
        }
    }
#endif
    // An observed source/composite callback is not an emulated guest FPS
    // measurement. Loading/splash work is accounted separately below.
    ::Eden::FrameMetrics::OnSourceComposite();
    if (::Eden::Display::SkipFrame()) {
#ifdef PS5_NATIVE
        {
            static std::atomic<u32> skip_trace{};
            const u32 n = skip_trace.fetch_add(1, std::memory_order_relaxed) + 1;
            if (n <= 8 || (n & (n - 1)) == 0)
                std::fprintf(stderr, "EDEN_R08_COMPOSITE_SKIP count=%u reason=display layers=%zu\n",
                             n, framebuffers.size());
        }
#endif
        // Skipping scanout must not strand an already-recorded applet capture.
        FlushUnpresentedAppletCapture(applet_capture_recorded);
        ::Eden::FrameMetrics::OnSourceSkipped();
        gpu.RendererFrameEndNotify();
        rasterizer.TickFrame();
        return;
    }
    Frame* frame = present_manager.GetRenderFrame();

    // Keep Encore's own overlay out of BOTH interpolation backends, not only
    // MihawkGen. Draw once AFTER generating on each image; guest HUD pixels
    // remain inseparable without per-game hooks.
    const int native_fg_method =
        Eden::Display::frame_generation_method.load(std::memory_order_relaxed);
    const bool mihawk_selected = native_fg_method == 1 && !framebuffers.empty();
    const bool postprocess_hud_required =
        (native_fg_method >= 1 && native_fg_method <= 3) && !framebuffers.empty();
    Eden::HudSnapshot postprocess_hud =
        postprocess_hud_required ? Eden::GetVulkanHud() : Eden::HudSnapshot{};
    if (postprocess_hud.loading) postprocess_hud = {};
    scheduler.RequestOutsideRenderPassOperationContext();
    blit_swapchain.DrawToFrame(device, rasterizer, frame, framebuffers,
                               render_window.GetFramebufferLayout(), present_manager.SwapchainImageCount(),
                               present_manager.SwapchainImageViewFormat(), !postprocess_hud_required);

#ifdef HAS_LSFG
    // User-selected LSFG only. Do not mix a legacy generator with MihawkGen
    // or turn frame generation on merely because HAS_LSFG was compiled in.
    // Use the same per-composite selection as the native generators and HUD.
    // A menu change during this composite must not select two generators.
    if (native_fg_method == 3) {
    void(frame_gen.WantedGenerations(present_manager.MaxExtraFrames()));

    frame_gen.Process(device, frame, present_manager.SwapchainImageFormat(), GuestExtent(framebuffers));

    const size_t generated_frames = frame_gen.GeneratedFrameCount();
    const u32 lsfg_game_frame_presents = static_cast<u32>(generated_frames) + 1;
    frame->game_frame_presents = lsfg_game_frame_presents;
    for (size_t generation = 0; generation < generated_frames; ++generation) {
        Frame* generated = present_manager.GetRenderFrame();
        generated->game_frame_presents = lsfg_game_frame_presents;
        blit_swapchain.PrepareFrame(device, generated, render_window.GetFramebufferLayout());
        frame_gen.GenerateInto(device, generated, generation);
        // LSFG's shader output is in GENERAL. Native UI is post-composited
        // like MihawkGen, so it never enters optical-flow calculations.
        blit_swapchain.DrawHudOverlay(device, generated, postprocess_hud);
        scheduler.Flush(*generated->render_ready);
        present_manager.Present(generated);
        // Publish the return-to-pool callback before another frame acquisition.
        scheduler.DispatchWork();
        ::Eden::FrameMetrics::OnGeneratedQueued();
    }
    }
#endif

    // The AMD FSR3-derived optical-flow interpolator consumes only the real
    // game frame pair. Its private resources must be fenced before reuse;
    // the real frame is always presented even if generation drops out.
    Frame* fsr3_synthetic = nullptr;
    bool fsr3_generated = false;
    bool fsr3_captured = false;
    if (native_fg_method == 2 && !framebuffers.empty()) {
        ++fsr3_source_sequence;
        const u64 source_ns = static_cast<u64>(
            std::chrono::duration_cast<std::chrono::nanoseconds>(
                std::chrono::steady_clock::now().time_since_epoch()).count());
        const u64 delta_ns = source_ns > fsr3_previous_source_ns
            ? source_ns - fsr3_previous_source_ns : 0;
        fsr3_previous_source_ns = source_ns;
        if (!fsr3_optical)
            fsr3_optical = std::make_unique<Eden::FeatureLab::Fsr3OpticalSession>();
        const auto resize = Eden::FeatureLab::ChooseMihawkSessionAction(
            fsr3_optical->Ready(), fsr3_optical->Width(), fsr3_optical->Height(),
            fsr3_optical->Format(), frame->width, frame->height,
            present_manager.SwapchainImageFormat());
        if (resize == Eden::FeatureLab::MihawkSessionAction::RecreateAfterGpuIdle) {
            scheduler.Finish();
            present_manager.WaitPresent();
            fsr3_optical->Destroy();
            fsr3_init_attempted = false;
            fsr3_present_gate.Reset();
            fsr3_last_capture_tick = 0;
            fsr3_last_capture_id = 0;
        }
        if (resize != Eden::FeatureLab::MihawkSessionAction::InvalidTarget &&
            !fsr3_init_attempted) {
            fsr3_init_attempted = true;
            if (fsr3_optical->Create(
                    dld.vkGetInstanceProcAddr, *instance,
                    device.GetPhysical(), *device.GetLogical(),
                    frame->width, frame->height,
                    present_manager.SwapchainImageFormat()))
                fsr3_present_gate.Reset();
        }
        if (fsr3_optical->Ready()) {
            // The engine keeps TWO source images and one reusable output.
            // Do not touch them while the previous GPU submission is live.
            const bool previous_completed = fsr3_last_capture_tick &&
                scheduler.IsFree(fsr3_last_capture_tick);
            const bool consecutive = fsr3_last_capture_id &&
                fsr3_source_sequence == fsr3_last_capture_id + 1;
            if (!previous_completed || !consecutive)
                fsr3_present_gate.Reset();
            if (fsr3_last_capture_tick == 0 || previous_completed) {
                const int output_mhz =
                    Eden::Display::output_millihertz.load(std::memory_order_relaxed);
                const unsigned output_hz = output_mhz > 0
                    ? static_cast<unsigned>((output_mhz + 500) / 1000) : 0U;
                const unsigned source_fps =
                    delta_ns >= 8'000'000 && delta_ns <= 100'000'000
                    ? static_cast<unsigned>(1'000'000'000ULL / delta_ns) : 0U;
                const Eden::FeatureLab::GraphicsCapabilities caps{
                    .native_vulkan = true,
                    .fsr3_optical_flow = true,
                    .game_fps = source_fps
                };
                const Eden::FeatureLab::PresentGateInput input{
                    .real_frame_id = fsr3_source_sequence,
                    .timestamp_ns = source_ns,
                    .width = frame->width,
                    .height = frame->height,
                    .output_hz = output_hz,
                    .display_mode_verified =
                        output_mhz > 0 && (output_hz == 60 || output_hz == 120)
                };
                const auto decision = fsr3_present_gate.OnRealFrame(
                    Eden::FeatureLab::FrameGeneration::Fsr3Vulkan, caps, input);
                if (decision.eligible() && previous_completed && consecutive) {
                    fsr3_synthetic = present_manager.TryReserveRenderFrame();
                    if (fsr3_synthetic &&
                        (fsr3_synthetic->width != frame->width ||
                         fsr3_synthetic->height != frame->height)) {
                        present_manager.CancelReservedRenderFrame(fsr3_synthetic);
                        fsr3_synthetic = nullptr;
                    }
                    fsr3_generated = fsr3_synthetic != nullptr;
                }
                // Always record the real source when the private GPU images
                // are free. The first copy only primes the optical history.
                scheduler.RequestOutsideRenderPassOperationContext();
                auto* session = fsr3_optical.get();
                const VkImage real_image = *frame->image;
                const VkImage extra_image =
                    fsr3_generated ? *fsr3_synthetic->image : VK_NULL_HANDLE;
                const bool synth = fsr3_generated;
                scheduler.Record([session, real_image, extra_image, synth](
                    vk::CommandBuffer cmd) {
                    (void)session->Record(*cmd, real_image, extra_image, synth);
                });
                fsr3_captured = true;
            }
        }
    } else {
        fsr3_present_gate.Reset();
        fsr3_previous_source_ns = 0;
    }

    // R08 native interpolation. The true guest composite is ALWAYS presented,
    // even when synthesis, GPU pacing, model load or extra FIFO slots fail.
    // The synthetic midpoint must precede the newest real frame in FIFO.
    Eden::FeatureLab::MihawkCapturePermit r08_capture{};
    Frame* r08_synthetic = nullptr;
    bool r08_generated = false;
    if (mihawk_selected) {
        // Zero steady-clock reads or interpolation allocations for the
        // default OFF path. Source IDs count actual compositor callbacks,
        // not generated frames or the game's requested VI cadence.
        ++mihawk_source_sequence;
        const u64 r08_source_ns = static_cast<u64>(
            std::chrono::duration_cast<std::chrono::nanoseconds>(
                std::chrono::steady_clock::now().time_since_epoch()).count());
        const u64 r08_delta_ns = r08_source_ns > mihawk_previous_source_ns
            ? r08_source_ns - mihawk_previous_source_ns : 0;
        mihawk_previous_source_ns = r08_source_ns;
        if (!mihawk_native)
            mihawk_native = std::make_unique<Eden::FeatureLab::MihawkNativeSession>();
        const auto session_action = Eden::FeatureLab::ChooseMihawkSessionAction(
            mihawk_native->Ready(),
            mihawk_native->Images().Width(), mihawk_native->Images().Height(),
            mihawk_native->Images().SourceFormat(),
            frame->width, frame->height, present_manager.SwapchainImageFormat());
        if (session_action == Eden::FeatureLab::MihawkSessionAction::RecreateAfterGpuIdle) {
            // Genuine extent / format change: drain queued commands FIRST.
            // Device-idle and neural network recreation are one-time work
            // per resize, not a hidden VkDeviceWaitIdle in the frame loop.
            scheduler.Finish();
            present_manager.WaitPresent();
            mihawk_native->Destroy();
            mihawk_capture_fences.ResetAfterDeviceIdle();
            mihawk_present_gate.Reset();
            mihawk_previous_source_ns = 0;
            mihawk_init_attempted = false;
        }
        if (session_action != Eden::FeatureLab::MihawkSessionAction::InvalidTarget &&
            !mihawk_init_attempted) {
            mihawk_init_attempted = true;
            const auto model = Eden::AppResourceFile("mihawkgen/network.fgw");
            if (mihawk_native->Create({
                .instance_proc = dld.vkGetInstanceProcAddr,
                .instance = *instance,
                .physical = device.GetPhysical(),
                .device = *device.GetLogical(),
                .compositor_format = present_manager.SwapchainImageFormat(),
                .width = frame->width,
                .height = frame->height,
                .model_path = model
            })) {
                mihawk_capture_fences.ResetAfterDeviceIdle();
                mihawk_present_gate.Reset();
            }
        }
        if (mihawk_native->Ready() &&
            mihawk_native->Images().Width() == frame->width &&
            mihawk_native->Images().Height() == frame->height &&
            mihawk_native->Images().SourceFormat() == present_manager.SwapchainImageFormat()) {
            r08_capture = mihawk_capture_fences.Acquire(
                [this](u64 tick) { return scheduler.IsFree(tick); });
            if (r08_capture.valid) {
                const auto& owned = mihawk_native->Images();
                const auto& private_history = owned.History(r08_capture.slot);
                const Eden::FeatureLab::MihawkSourceRecord source{
                    .source_real = *frame->image,
                    .history_owned = private_history.image,
                    .history_initialized = owned.Initialized(r08_capture.slot),
                    .width = frame->width,
                    .height = frame->height
                };

                if (Eden::FeatureLab::ValidateOwnedSnapshotInput(source)
                    == Eden::FeatureLab::MihawkRecordResult::Recorded) {
                    const int actual_output_mhz =
                        Eden::Display::output_millihertz.load(std::memory_order_relaxed);
                    const unsigned actual_hz = actual_output_mhz > 0
                        ? static_cast<unsigned>((actual_output_mhz + 500) / 1000) : 0U;
                    // Observed compositor interval, NEVER the guest's requested VI
                    // clock or the synthetic display-frame counter.
                    const unsigned observed_fps = r08_delta_ns >= 8'000'000 &&
                        r08_delta_ns <= 100'000'000
                        ? static_cast<unsigned>(1'000'000'000ULL / r08_delta_ns) : 0U;
                    const Eden::FeatureLab::GraphicsCapabilities graphics{
                        .native_vulkan = true,
                        .mihawk_compute = mihawk_native->Ready(),
                        .model_weights_verified_and_loaded = mihawk_native->Ready(),
                        .game_fps = observed_fps
                    };
                    const Eden::FeatureLab::PresentGateInput input{
                        .real_frame_id = mihawk_source_sequence,
                        .timestamp_ns = r08_source_ns,
                        .width = frame->width,
                        .height = frame->height,
                        .output_hz = actual_hz,
                        .display_mode_verified =
                            actual_output_mhz > 0 && (actual_hz == 60 || actual_hz == 120),
                        .overlay_changed = false // Native overlay is applied after FG
                    };
                    const auto decision = mihawk_present_gate.OnRealFrame(
                        Eden::FeatureLab::FrameGeneration::MihawkGen, graphics, input);
                    const bool prior_snapshot_fenced =
                        mihawk_capture_fences.CanGenerate(
                            r08_capture, mihawk_source_sequence,
                            [this](u64 tick) { return scheduler.IsFree(tick); });

                    Eden::FeatureLab::MihawkGenerateRecord neural{};
                    if (decision.eligible() && prior_snapshot_fenced) {
                        // TryReserve never waits and never resets a fence until
                        // the synthetic image is fully prepared for submission.
                        r08_synthetic = present_manager.TryReserveRenderFrame();
                        if (r08_synthetic &&
                            r08_synthetic->width == frame->width &&
                            r08_synthetic->height == frame->height) {
                            const auto format = present_manager.SwapchainImageFormat();
                            const auto& previous = owned.History(r08_capture.slot ^ 1U);
                            neural = {
                                .context = mihawk_native->Context(),
                                .previous_owned = previous.image,
                                .current_owned = private_history.image,
                                .previous_view = previous.view,
                                .current_view = private_history.view,
                                .private_rgba_output = owned.RgbaOutput().image,
                                .private_rgba_view = owned.RgbaOutput().view,
                                .synthetic_present = *r08_synthetic->image,
                                .width = frame->width,
                                .height = frame->height,
                                .descriptor_slot = 0,
                                .context_slot_count = mihawk_native->DescriptorSlots(),
                                .output_was_blitted = mihawk_native->OutputWasBlitted(),
                                .capabilities = {
                                    .enabled = true,
                                    .native_vulkan = true,
                                    .compute_and_storage = mihawk_native->Ready(),
                                    .model_verified_and_loaded = mihawk_native->Ready(),
                                    .blit_rgba_to_present = true,  // probed by allocator
                                    .owned_history_pair = previous.image != private_history.image,
                                    .history_matches_source_format = owned.SourceFormat() == format,
                                    .private_output_rgba8_storage = owned.RgbaOutput().image != VK_NULL_HANDLE,
                                    .present_image_transfer_dst = true, // RecreateFrame usage
                                    .history_descriptor_slots_fenced = prior_snapshot_fenced,
                                    .present_queue_ordered = true, // same scheduler/queue
                                    .native_hud_absent = true, // absent from input snapshot
                                    .available_present_frames =
                                        static_cast<std::uint8_t>(
                                            std::min<std::size_t>(
                                                present_manager.MaxExtraFrames() + 1, 255)),
                                    .width = frame->width,
                                    .height = frame->height,
                                    .compositor_format =
                                        format == VK_FORMAT_R8G8B8A8_UNORM
                                            ? Eden::FeatureLab::ColorFormat::Rgba8Unorm
                                            : format == VK_FORMAT_B8G8R8A8_UNORM
                                                ? Eden::FeatureLab::ColorFormat::Bgra8Unorm
                                                : Eden::FeatureLab::ColorFormat::Other
                                }
                            };
                            r08_generated =
                                Eden::FeatureLab::ValidateNativeMihawkPairInput(neural) ==
                                Eden::FeatureLab::MihawkRecordResult::Recorded;
                        }
                        if (!r08_generated && r08_synthetic) {
                            // No fence reset, no GPU commands: return the slot as-is.
                            present_manager.CancelReservedRenderFrame(r08_synthetic);
                            r08_synthetic = nullptr;
                        }
                    }

                    scheduler.RequestOutsideRenderPassOperationContext();
                    // Scheduler::Record may invoke the callback through a
                    // const wrapper. Keep captured descriptors immutable and
                    // update local copies with the command buffer handle.
                    scheduler.Record([source, neural, r08_generated](vk::CommandBuffer cmd) {
                        auto recorded_source = source;
                        recorded_source.cmd = *cmd;
                        (void)Eden::FeatureLab::RecordOwnedSnapshot(recorded_source);
                        if (r08_generated) {
                            // Source and generated image remain in the same
                            // recorded command buffer and ordered submission.
                            auto recorded_neural = neural;
                            recorded_neural.cmd = *cmd;
                            (void)Eden::FeatureLab::RecordNativeMihawkPair(recorded_neural);
                        }
                    });
                } else {
                    mihawk_capture_fences.AbortUnsubmitted();
                    r08_capture = {};
                }
            }
        }
    } else {
        // Game/menu/renderer switch cannot reuse an old source pair.
        mihawk_present_gate.Reset();
        mihawk_previous_source_ns = 0;
    }

    // Native generated frames and their source frame share one pacing slot.
    // Exactly one native generator can own a synthetic frame in a session.
    if (native_fg_method != 3) {
        const u32 native_game_frame_presents = (r08_generated || fsr3_generated) ? 2U : 1U;
        frame->game_frame_presents = native_game_frame_presents;
        if (r08_generated && r08_synthetic)
            r08_synthetic->game_frame_presents = native_game_frame_presents;
        if (fsr3_generated && fsr3_synthetic)
            fsr3_synthetic->game_frame_presents = native_game_frame_presents;
    }

    // If generated, submit and queue the midpoint FIRST. The original real
    // frame is flushed and queued next. Both use existing PresentManager FIFO.
    if (r08_generated) {
        // Preserve interpolated pixels with a LOAD render pass, then add
        // Encore's native HUD. Framebuffer remains valid, no image copy.
        blit_swapchain.DrawHudOverlay(device, r08_synthetic, postprocess_hud);
        present_manager.ConfirmReservedRenderFrame(r08_synthetic);
        const u64 generated_tick = scheduler.Flush(*r08_synthetic->render_ready);
        if (r08_capture.valid) {
            if (mihawk_capture_fences.Commit(
                    r08_capture, generated_tick, mihawk_source_sequence, true)) {
                mihawk_native->Images().MarkInitialized(r08_capture.slot);
                mihawk_native->MarkOutputBlitted();
            } else {
                // The GPU command was submitted but its tick could not be
                // attested. Preserve quarantine: never reuse private images
                // or claim the output can be overwritten by the next frame.
                mihawk_present_gate.Reset();
            }
        }
        present_manager.Present(r08_synthetic);
        ::Eden::FrameMetrics::OnGeneratedQueued();
    }

    // Exactly one method can own synthetic presentation. The original
    // composite always follows any generated frame in PresentManager FIFO.
    if (fsr3_generated) {
        blit_swapchain.DrawHudOverlay(device, fsr3_synthetic, postprocess_hud);
        present_manager.ConfirmReservedRenderFrame(fsr3_synthetic);
        const u64 synthetic_tick = scheduler.Flush(*fsr3_synthetic->render_ready);
        present_manager.Present(fsr3_synthetic);
        ::Eden::FrameMetrics::OnGeneratedQueued();
        // The real frame flush below fences the full command sequence.
        (void)synthetic_tick;
    }

    // HUD is always restored on the true frame, including when no midpoint
    // could be generated; do not deprive the user of diagnostic overlay.
    if (postprocess_hud_required)
        blit_swapchain.DrawHudOverlay(device, frame, postprocess_hud);
    const u64 real_tick = scheduler.Flush(*frame->render_ready);
    PublishCompositeTick(real_tick);
#ifdef PS5_NATIVE
    {
        static std::atomic<u32> publish_trace{};
        const u32 n = publish_trace.fetch_add(1, std::memory_order_relaxed) + 1;
        if (n <= 8 || (n & (n - 1)) == 0)
            std::fprintf(stderr,
                "EDEN_R08_PUBLISH count=%u real_tick=%llu layers=%zu generated=%u/%u\n",
                n, static_cast<unsigned long long>(real_tick), framebuffers.size(),
                r08_generated ? 1u : 0u, fsr3_generated ? 1u : 0u);
    }
#endif
    if (fsr3_captured) {
        if (real_tick != 0 && real_tick > fsr3_last_capture_tick) {
            fsr3_last_capture_tick = real_tick;
            fsr3_last_capture_id = fsr3_source_sequence;
        } else {
            // The command was submitted but its GPU lifetime is unproven.
            // Quarantine the private history rather than reuse it.
            fsr3_last_capture_tick = std::numeric_limits<u64>::max();
            fsr3_last_capture_id = 0;
            fsr3_present_gate.Reset();
        }
    }
    if (r08_capture.valid && !r08_generated &&
        mihawk_capture_fences.Commit(
            r08_capture, real_tick, mihawk_source_sequence, false)) {
        mihawk_native->Images().MarkInitialized(r08_capture.slot);
    }
    present_manager.Present(frame);
    ::Eden::FrameMetrics::OnRealQueued();
    scheduler.DispatchWork();

    gpu.RendererFrameEndNotify();
    rasterizer.TickFrame();
}

// Runs on the existing GPU worker, before the first guest Composite. Reuse its
// swapchain and composition pass without guest captures or FPS notifications.
void RendererVulkan::PresentLoading() {
    const bool first = std::exchange(loading_boot_trace, false);
    const auto trace = [first](const char* stage) {
        if (first) std::fprintf(stderr, "EDEN_VULKAN_BOOT stage=%s\n", stage);
    };
    trace("loading_frame_acquire_begin");
    Frame* frame = present_manager.GetRenderFrame();
    trace("loading_frame_acquired");
    scheduler.RequestOutsideRenderPassOperationContext();
    // Prepare the output image without the opaque legacy loading HUD.
    blit_swapchain.DrawToFrame(device, rasterizer, frame, {},
                              render_window.GetFramebufferLayout(),
                              present_manager.SwapchainImageCount(),
                              present_manager.SwapchainImageViewFormat(), false);
    trace("loading_frame_blit_ready");
#ifdef PS5_NATIVE
    const VkFormat format = present_manager.SwapchainImageViewFormat();
    const bool animated_artwork = !loading_artwork_buffer &&
        !loading_artwork_unavailable &&
        blit_swapchain.DrawLoadingArtwork(device, frame, format);
    if (!animated_artwork && !loading_artwork_buffer && !loading_artwork_unavailable &&
        frame->width && frame->height && frame->width <= 4096 && frame->height <= 2160) {
        const auto artwork = Eden::LaunchHandoff::Peek();
        const bool bgra = format == VK_FORMAT_B8G8R8A8_UNORM ||
                          format == VK_FORMAT_B8G8R8A8_SRGB;
        const bool rgba = format == VK_FORMAT_R8G8B8A8_UNORM ||
                          format == VK_FORMAT_R8G8B8A8_SRGB ||
                          format == VK_FORMAT_A8B8G8R8_UNORM_PACK32 ||
                          format == VK_FORMAT_A8B8G8R8_SRGB_PACK32;
        if (artwork && Eden::LaunchHandoff::Valid(*artwork) && (bgra || rgba)) {
            ++loading_artwork_attempts;
            try {
                const VkDeviceSize bytes = static_cast<VkDeviceSize>(frame->width) *
                                           frame->height * 4;
                const VkBufferCreateInfo info{
                    .sType = VK_STRUCTURE_TYPE_BUFFER_CREATE_INFO,
                    .pNext = nullptr,
                    .flags = 0,
                    .size = bytes,
                    .usage = VK_BUFFER_USAGE_TRANSFER_SRC_BIT,
                    .sharingMode = VK_SHARING_MODE_EXCLUSIVE,
                    .queueFamilyIndexCount = 0,
                    .pQueueFamilyIndices = nullptr,
                };
                auto buffer = memory_allocator.CreateBuffer(info, MemoryUsage::Upload);
                auto mapped = buffer.Mapped();
                if (Eden::LoadingArtwork::Repack(*artwork, frame->width, frame->height,
                    bgra ? Eden::LoadingArtwork::PixelOrder::BGRA :
                           Eden::LoadingArtwork::PixelOrder::RGBA, mapped)) {
                    buffer.Flush();
                    loading_artwork_buffer = std::move(buffer);
                    loading_artwork_width = frame->width;
                    loading_artwork_height = frame->height;
                    loading_artwork_format = format;
                    Eden::LaunchHandoff::Clear();
                    LOG_INFO(Render_Vulkan, "EDEN_LOADING_ARTWORK_VK ready=1 size={}x{}",
                             loading_artwork_width, loading_artwork_height);
                }
            } catch (const std::exception& e) {
                LOG_WARNING(Render_Vulkan, "EDEN_LOADING_ARTWORK_VK ready=0 reason={}", e.what());
            }
            if (!loading_artwork_buffer && loading_artwork_attempts >= 3) {
                loading_artwork_unavailable = true;
                Eden::LaunchHandoff::Clear();
                LOG_WARNING(Render_Vulkan, "EDEN_LOADING_ARTWORK_VK retries_exhausted=1");
            }
        } else if (!artwork || !(bgra || rgba) || !Eden::LaunchHandoff::Valid(*artwork)) {
            loading_artwork_unavailable = true;
            Eden::LaunchHandoff::Clear();
            LOG_WARNING(Render_Vulkan, "EDEN_LOADING_ARTWORK_VK unavailable format={}",
                        static_cast<u32>(format));
        }
    }
    const bool has_artwork = animated_artwork || (loading_artwork_buffer &&
        loading_artwork_width == frame->width && loading_artwork_height == frame->height &&
        loading_artwork_format == format);
    if (!animated_artwork && has_artwork) {
        const VkImage target = *frame->image;
        const VkBuffer upload = *loading_artwork_buffer;
        const VkBufferImageCopy copy{
            .bufferOffset = 0,
            .bufferRowLength = 0,
            .bufferImageHeight = 0,
            .imageSubresource = {
                .aspectMask = VK_IMAGE_ASPECT_COLOR_BIT,
                .mipLevel = 0,
                .baseArrayLayer = 0,
                .layerCount = 1,
            },
            .imageOffset = {0, 0, 0},
            .imageExtent = {frame->width, frame->height, 1},
        };
        scheduler.RequestOutsideRenderPassOperationContext();
        scheduler.Record([target, upload, copy](vk::CommandBuffer cmdbuf) {
            const VkImageMemoryBarrier to_upload{
                .sType = VK_STRUCTURE_TYPE_IMAGE_MEMORY_BARRIER,
                .pNext = nullptr,
                .srcAccessMask = VK_ACCESS_COLOR_ATTACHMENT_WRITE_BIT,
                .dstAccessMask = VK_ACCESS_TRANSFER_WRITE_BIT,
                .oldLayout = VK_IMAGE_LAYOUT_GENERAL,
                .newLayout = VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL,
                .srcQueueFamilyIndex = VK_QUEUE_FAMILY_IGNORED,
                .dstQueueFamilyIndex = VK_QUEUE_FAMILY_IGNORED,
                .image = target,
                .subresourceRange = {
                    .aspectMask = VK_IMAGE_ASPECT_COLOR_BIT,
                    .baseMipLevel = 0,
                    .levelCount = 1,
                    .baseArrayLayer = 0,
                    .layerCount = 1,
                },
            };
            cmdbuf.PipelineBarrier(VK_PIPELINE_STAGE_COLOR_ATTACHMENT_OUTPUT_BIT,
                                   VK_PIPELINE_STAGE_TRANSFER_BIT, 0, to_upload);
            cmdbuf.CopyBufferToImage(upload, target,
                                     VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL, copy);
            auto to_present = to_upload;
            to_present.srcAccessMask = VK_ACCESS_TRANSFER_WRITE_BIT;
            // The next command is a LOAD color-attachment overlay, not just
            // a presentation read. Make the transfer write visible to both
            // the overlay's color-attachment read/write and the final present.
            to_present.dstAccessMask = VK_ACCESS_MEMORY_READ_BIT |
                                       VK_ACCESS_COLOR_ATTACHMENT_READ_BIT |
                                       VK_ACCESS_COLOR_ATTACHMENT_WRITE_BIT;
            to_present.oldLayout = VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL;
            to_present.newLayout = VK_IMAGE_LAYOUT_GENERAL;
            cmdbuf.PipelineBarrier(VK_PIPELINE_STAGE_TRANSFER_BIT,
                                   VK_PIPELINE_STAGE_ALL_COMMANDS_BIT,
                                   0, to_present);
        });
    }
    // The transparent indicator is drawn over the original artwork. No
    // opaque fullscreen shader or purple strip is allowed on that image.
    auto live_loading = Eden::GetVulkanHud();
    if (live_loading.loading != 0u && live_loading.width != 0u) {
        live_loading.glyphs[0] = has_artwork ? 1u : 0u;
        blit_swapchain.DrawHudOverlay(device, frame, live_loading);
    }
#endif
    trace("loading_hud_recorded");
#ifdef PS5_NATIVE
    const u64 tick = scheduler.Flush(*frame->render_ready);
    if (has_artwork) {
        if (tick && tick > loading_artwork_tick)
            loading_artwork_tick = tick;
        else
            loading_artwork_tick = std::numeric_limits<u64>::max();
    }
#else
    scheduler.Flush(*frame->render_ready);
#endif
    trace("loading_flush_returned");
    present_manager.Present(frame);
    // Flush submitted the render work, but Present records a new callback.
    // Do not leave it waiting for guest execution or the next loading draw.
    scheduler.DispatchWork();
    trace("loading_present_queued");
    ::Eden::FrameMetrics::OnLoadingQueued();
}

void RendererVulkan::Report() const {
    using namespace Common::Literals;
    const std::string vendor_name{device.GetVendorName()};
    const std::string model_name{device.GetModelName()};
    const std::string driver_version = GetDriverVersion(device);
    const std::string driver_name = fmt::format("{} {}", vendor_name, driver_version);

    const std::string api_version = GetReadableVersion(device.ApiVersion());

    const std::string extensions = BuildCommaSeparatedExtensions(device.GetAvailableExtensions());

    const auto available_vram = static_cast<f64>(device.GetDeviceLocalMemory()) / f64{1_GiB};

    LOG_INFO(Render_Vulkan, "Driver: {}", driver_name);
    LOG_INFO(Render_Vulkan, "Device: {}", model_name);
    LOG_INFO(Render_Vulkan, "Vulkan: {}", api_version);
    LOG_INFO(Render_Vulkan, "Available VRAM: {:.2f} GiB", available_vram);
}

vk::Buffer RendererVulkan::RenderToBuffer(std::span<const Tegra::FramebufferConfig> framebuffers,
                                          const Layout::FramebufferLayout& layout, VkFormat format,
                                          VkDeviceSize buffer_size) {
    auto frame = [&]() {
        Frame f{};
        f.width = layout.width;
        f.height = layout.height;
        f.image_format = format;
        f.image_view_format = format;
        f.image =
            CreateWrappedImage(memory_allocator, VkExtent2D{layout.width, layout.height}, format,
                               VK_IMAGE_USAGE_TRANSFER_SRC_BIT);
        f.image_view = CreateWrappedImageView(device, f.image, format);
        f.framebuffer = blit_capture.CreateFramebuffer(device, layout, *f.image_view, format);
        return f;
    }();

    auto dst_buffer = CreateWrappedBuffer(memory_allocator, buffer_size, MemoryUsage::Download);
    blit_capture.DrawToFrame(device, rasterizer, &frame, framebuffers, layout, 1, format, true,
                             BlitScreen::FrameTarget::Capture);

    scheduler.RequestOutsideRenderPassOperationContext();
    scheduler.Record([&](vk::CommandBuffer cmdbuf) {
        DownloadColorImage(cmdbuf, *frame.image, *dst_buffer,
                           VkExtent3D{layout.width, layout.height, 1});
    });

    // Ensure the copy is fully completed before saving the capture
    scheduler.Finish();

    // Copy backing image data to the capture buffer
    dst_buffer.Invalidate();
    return dst_buffer;
}

void RendererVulkan::RenderScreenshot(std::span<const Tegra::FramebufferConfig> framebuffers) {
    if (!renderer_settings.screenshot_requested) {
        return;
    }

    const auto screenshot_layers = Tegra::FilterLayerStack(
        framebuffers, renderer_settings.screenshot_layer_stack, screenshot_layer_scratch);

    const auto& layout{renderer_settings.screenshot_framebuffer_layout};
    const auto dst_buffer = RenderToBuffer(screenshot_layers, layout, VK_FORMAT_B8G8R8A8_UNORM,
                                           layout.width * layout.height * 4);

    std::memcpy(renderer_settings.screenshot_bits, dst_buffer.Mapped().data(),
                dst_buffer.Mapped().size());
    renderer_settings.screenshot_complete_callback(false);
    renderer_settings.screenshot_requested = false;
}

std::vector<u8> RendererVulkan::GetAppletCaptureBuffer() {
    using namespace VideoCore::Capture;

    std::vector<u8> out(VideoCore::Capture::TiledSize);

    if (!applet_frame.image) {
        return out;
    }

    const auto dst_buffer =
        CreateWrappedBuffer(memory_allocator, VideoCore::Capture::TiledSize, MemoryUsage::Download);

    scheduler.RequestOutsideRenderPassOperationContext();
    scheduler.Record([&](vk::CommandBuffer cmdbuf) {
        DownloadColorImage(cmdbuf, *applet_frame.image, *dst_buffer, CaptureImageExtent);
    });

    // Ensure the copy is fully completed before writing the capture
    scheduler.Finish();

    // Swizzle image data to the capture buffer
    dst_buffer.Invalidate();
    Tegra::Texture::SwizzleTexture(out, dst_buffer.Mapped(), BytesPerPixel, LinearWidth,
                                   LinearHeight, LinearDepth, BlockHeight, BlockDepth);

    return out;
}

void RendererVulkan::FlushUnpresentedAppletCapture(bool captured) {
    if (!captured) return;
    // Capture consumed a guest image but no swapchain present will flush it.
    PublishCompositeTick(scheduler.Flush());
    scheduler.DispatchWork();
}

bool RendererVulkan::RenderAppletCaptureLayer(
    std::span<const Tegra::FramebufferConfig> framebuffers) {
    const auto capture_layers = Tegra::FilterLayerStack(
        framebuffers, Service::Nvnflinger::LayerStackId::LastFrame, applet_capture_layers);

    if (capture_layers.empty())
        return false;

    if (!applet_frame.image) {
        // Publish only a complete, correctly sized offscreen owner.
        Frame capture{};
        capture.width = CaptureImageSize.width;
        capture.height = CaptureImageSize.height;
        capture.image_format = CaptureFormat;
        capture.image_view_format = CaptureFormat;
        capture.image = CreateWrappedImage(memory_allocator, CaptureImageSize, CaptureFormat,
                                             VK_IMAGE_USAGE_TRANSFER_SRC_BIT);
        capture.image_view = CreateWrappedImageView(device, capture.image, CaptureFormat);
        capture.framebuffer = blit_applet.CreateFramebuffer(device,
            VideoCore::Capture::Layout, *capture.image_view, CaptureFormat);
        applet_frame = std::move(capture);
    }

    scheduler.RequestOutsideRenderPassOperationContext();
    blit_applet.DrawToFrame(device, rasterizer, &applet_frame, capture_layers, VideoCore::Capture::Layout, 1,
                            CaptureFormat, false, BlitScreen::FrameTarget::Capture);
    return true;
}

} // namespace Vulkan
namespace Eden {
void PresentVulkanLoading(VideoCore::RendererBase& renderer) {
    static_cast<Vulkan::RendererVulkan&>(renderer).PresentLoading();
}
}
