#!/usr/bin/env python3
"""Strict N57 vendor Vulkan parity: reconstruct the precise original F07 owners.

The N57 additions exist only in versioned vendor C++ plus the one small
ASTC assemble include. No executable code generator or replacement TU is used.
"""
from pathlib import Path
import subprocess
import hashlib
import json
import re
import sys

OWNER = Path("vendor/encore-active/eden/src/video_core/renderer_vulkan")
ASTC = Path("vendor/encore-active/eden/src/video_core/renderer_vulkan")
BASELINE = {
    "vk_texture_cache_cost.cpp": ("b2b08b577c3a3f9a4aeda10beb208a1b6d0a07e6",
                                  "3e8c9b250fc97d2d8366cacee3d1b089d3945149"),
    "vk_compute_pass_cost.cpp": ("f6de3b8406e0c312a84b677f6a1c4637ec0cc0f2",
                                 "596f86f2d27c1190f5d57ce6a591e32d419c7f08"),
}
AUXILIARY = {
    "vk_texture_cache.h": "80d2f99e44b13b79d1485cdc8c56e96b457a748d",
    "vk_compute_pass.h": "38e94f9e6c40853829172e2feded3b4d68b9089d",
    "ns2_astc_assemble_layers.inc": "528dd4f4ba78a40a894d9f7c86ad125878201156",
}

def git_blob(data: bytes) -> str:
    import hashlib
    return hashlib.sha1(b"blob " + str(len(data)).encode() + b"\0" + data).hexdigest()

def once(text: str, old: str, new: str) -> str:
    assert text.count(old) == 1, ("N57 vendor source drift", old[:90])
    return text.replace(old, new)


# P2.2 exact additions are removed only for the frozen N57/N73 SHA witness.
# Every byte of these additions is matched before stripping, and runtime
# ownership semantics are separately verified by the P2.2 host guard.
# P2.2b: reverse ONLY exact native cache-pin additions for N57's frozen
# historical SHA. The PS5 runtime still uses the pinned Vulkan owners.
def strip_p22_native_gpu_pins(text: str) -> str:
    text = once(text, "\n    Image(Image&&) = default;\n    Image& operator=(Image&&) = default;\n#ifdef PS5_NATIVE\n    // A reference is held by the REAL GPU descriptor owner until its fence.\n    // The runtime's retirement queue cannot destroy this Vulkan resource\n    // while a native QMD dispatch still pins it.\n    [[nodiscard]] std::shared_ptr<u8> PinNativeGpu() {\n        if (!native_gpu_pin) native_gpu_pin = std::make_shared<u8>(0);\n        return native_gpu_pin;\n    }\n    [[nodiscard]] bool CanRetireNativeGpu() const noexcept {\n        return !native_gpu_pin || native_gpu_pin.use_count() == 1;\n    }\n#endif\n\n\n    void UploadMemory(VkBuffer buffer, VkDeviceSize offset,\n                      std::span<const VideoCommon::BufferImageCopy> copies);\n",
                "\n    Image(Image&&) = default;\n    Image& operator=(Image&&) = default;\n\n    void UploadMemory(VkBuffer buffer, VkDeviceSize offset,\n                      std::span<const VideoCommon::BufferImageCopy> copies);\n")
    text = once(text, "\n    bool NeedsScaleHelper() const;\n\n#ifdef PS5_NATIVE\n    std::shared_ptr<u8> native_gpu_pin;\n#endif\n    Scheduler* scheduler{};\n    TextureCacheRuntime* runtime{};\n\n",
                "\n    bool NeedsScaleHelper() const;\n\n    Scheduler* scheduler{};\n    TextureCacheRuntime* runtime{};\n\n")
    text = once(text, "\n    ImageView(ImageView&&) = default;\n    ImageView& operator=(ImageView&&) = default;\n#ifdef PS5_NATIVE\n    // A reference is held by the REAL GPU descriptor owner until its fence.\n    // The runtime's retirement queue cannot destroy this Vulkan resource\n    // while a native QMD dispatch still pins it.\n    [[nodiscard]] std::shared_ptr<u8> PinNativeGpu() {\n        if (!native_gpu_pin) native_gpu_pin = std::make_shared<u8>(0);\n        return native_gpu_pin;\n    }\n    [[nodiscard]] bool CanRetireNativeGpu() const noexcept {\n        return !native_gpu_pin || native_gpu_pin.use_count() == 1;\n    }\n#endif\n\n\n    [[nodiscard]] VkImageView DepthView();\n\n",
                "\n    ImageView(ImageView&&) = default;\n    ImageView& operator=(ImageView&&) = default;\n\n    [[nodiscard]] VkImageView DepthView();\n\n")
    text = once(text, "    [[nodiscard]] vk::ImageView MakeView(VkFormat vk_format, VkImageAspectFlags aspect_mask,\n                                         std::optional<Shader::TextureType> texture_type = std::nullopt);\n\n#ifdef PS5_NATIVE\n    std::shared_ptr<u8> native_gpu_pin;\n#endif\n    const Device* device = nullptr;\n    const SlotVector<Image>* slot_images = nullptr;\n\n",
                "    [[nodiscard]] vk::ImageView MakeView(VkFormat vk_format, VkImageAspectFlags aspect_mask,\n                                         std::optional<Shader::TextureType> texture_type = std::nullopt);\n\n    const Device* device = nullptr;\n    const SlotVector<Image>* slot_images = nullptr;\n\n")
    text = once(text, "public:\n    explicit Sampler(TextureCacheRuntime&, const Tegra::Texture::TSCEntry&);\n\n\n#ifdef PS5_NATIVE\n    // A reference is held by the REAL GPU descriptor owner until its fence.\n    // The runtime's retirement queue cannot destroy this Vulkan resource\n    // while a native QMD dispatch still pins it.\n    [[nodiscard]] std::shared_ptr<u8> PinNativeGpu() {\n        if (!native_gpu_pin) native_gpu_pin = std::make_shared<u8>(0);\n        return native_gpu_pin;\n    }\n    [[nodiscard]] bool CanRetireNativeGpu() const noexcept {\n        return !native_gpu_pin || native_gpu_pin.use_count() == 1;\n    }\n#endif\n\n    [[nodiscard]] VkSampler Handle() const noexcept {\n        return *variants.front().sampler;\n    }\n",
                "public:\n    explicit Sampler(TextureCacheRuntime&, const Tegra::Texture::TSCEntry&);\n\n    [[nodiscard]] VkSampler Handle() const noexcept {\n        return *variants.front().sampler;\n    }\n")
    text = once(text, "    [[nodiscard]] VkSampler Find(const VariantKey& key) const noexcept;\n    VkSampler Emplace(VariantKey key);\n\n#ifdef PS5_NATIVE\n    std::shared_ptr<u8> native_gpu_pin;\n#endif\n    CustomBorderColorBudget custom_border_color_budget;\n    std::vector<Variant> variants;\n\n",
                "    [[nodiscard]] VkSampler Find(const VariantKey& key) const noexcept;\n    VkSampler Emplace(VariantKey key);\n\n    CustomBorderColorBudget custom_border_color_budget;\n    std::vector<Variant> variants;\n\n")
    return text

def strip_p22_runtime_header(text: str) -> str:
    text = once(text, "#include <span>\n#ifdef PS5_NATIVE\n#include <memory>\n#include <vector>\n#endif\n", "#include <span>\n")
    text = once(text, "    void Finish();\n#ifdef PS5_NATIVE\n    ~TextureCacheRuntime();\n    // Retire shared Vulkan cache ownership only after actual GPU completion.\n    // Image views must retire before their backing images.\n    void RetireGpuImage(Image&& image);\n    void RetireGpuImageView(ImageView&& view);\n#endif\n", "    void Finish();\n")
    text = once(text, "    std::vector<std::pair<u64, ResolveShadow>> pending_resolve_shadows;\n#ifdef PS5_NATIVE\n    template <typename T>\n    struct GpuRetireEntry {\n        u64 tick;\n        u64 frame;\n        std::unique_ptr<T> resource;\n    };\n    // Preserve the old eight-frame framebuffer/view ordering in addition\n    // to waiting for the actual GPU timeline; neither condition alone suffices.\n    u64 gpu_retire_frame{};\n    std::vector<GpuRetireEntry<ImageView>> pending_retired_views;\n    std::vector<GpuRetireEntry<Image>> pending_retired_images;\n#endif\n", "    std::vector<std::pair<u64, ResolveShadow>> pending_resolve_shadows;\n")
    return text

def strip_p22_runtime_cpp(text: str) -> str:
    # N57's historical source predates both P2.2's timeline retirement and
    # P2.2b's additional native descriptor pin. Revert the small pin guard
    # first, then strip the already-audited P2.2 retirement block below.
    text = once(text, "    const auto ready = [this, is_free](const auto& pending) {\n        const bool gpu_completed = is_free(pending.tick) &&\n            gpu_retire_frame - pending.frame >= MIN_TEXTURE_RETIRE_FRAMES;\n#ifdef PS5_NATIVE\n        // A guest remap/eviction can race a freshly acquired native image\n        // before that dispatch flushes its timeline. Do not destroy the REAL\n        // VkImage or VkImageView until its final fence-held pin is released.\n        return gpu_completed && pending.resource->CanRetireNativeGpu();\n#else\n        return gpu_completed;\n#endif\n    };",
                "    const auto ready = [this, is_free](const auto& pending) {\n        return is_free(pending.tick) &&\n               gpu_retire_frame - pending.frame >= MIN_TEXTURE_RETIRE_FRAMES;\n    };")
    text = once(text, "\n#ifdef PS5_NATIVE\nTextureCacheRuntime::~TextureCacheRuntime() {\n    // Never destroy Vulkan image/view owners with outstanding GPU commands.\n    // Teardown is the only blocking case; frame reclamation remains async.\n    if (!pending_retired_views.empty() || !pending_retired_images.empty()) {\n        scheduler.Finish();\n        pending_retired_views.clear();\n        pending_retired_images.clear();\n    }\n}\n\nvoid TextureCacheRuntime::RetireGpuImage(Image&& image) {\n    const u64 tick = scheduler.CurrentTick();\n    try {\n        // Reserve BEFORE moving the Vulkan owner: a failed vector growth\n        // must never destroy the temporary image before the GPU drain below.\n        // Geometric growth avoids O(n^2) reallocations under texture churn.\n        if (pending_retired_images.size() == pending_retired_images.capacity()) {\n            const auto capacity = pending_retired_images.capacity();\n            const auto max_size = pending_retired_images.max_size();\n            if (capacity == max_size) throw std::bad_alloc{};\n            pending_retired_images.reserve(\n                capacity + std::min(std::max<std::size_t>(capacity, 8), max_size - capacity));\n        }\n        pending_retired_images.push_back({tick, gpu_retire_frame, std::make_unique<Image>(std::move(image))});\n    } catch (...) {\n        // If queue allocation fails, wait before any moved owner can die.\n        scheduler.Finish();\n        throw;\n    }\n}\n\nvoid TextureCacheRuntime::RetireGpuImageView(ImageView&& view) {\n    const u64 tick = scheduler.CurrentTick();\n    try {\n        // Retain the original view until all throwing container allocation\n        // has completed, then move it into a preallocated retirement slot.\n        // Geometric growth avoids O(n^2) reallocations under texture churn.\n        if (pending_retired_views.size() == pending_retired_views.capacity()) {\n            const auto capacity = pending_retired_views.capacity();\n            const auto max_size = pending_retired_views.max_size();\n            if (capacity == max_size) throw std::bad_alloc{};\n            pending_retired_views.reserve(\n                capacity + std::min(std::max<std::size_t>(capacity, 8), max_size - capacity));\n        }\n        pending_retired_views.push_back({tick, gpu_retire_frame, std::make_unique<ImageView>(std::move(view))});\n    } catch (...) {\n        scheduler.Finish();\n        throw;\n    }\n}\n#endif\n\n", "\n")
    text = once(text, "void TextureCacheRuntime::TickFrame() {\n    static constexpr u32 MAX_UNUSED_SCRATCH_FRAMES = 60;\n#ifdef PS5_NATIVE\n    ++gpu_retire_frame;\n#endif", "void TextureCacheRuntime::TickFrame() {\n    static constexpr u32 MAX_UNUSED_SCRATCH_FRAMES = 60;")
    text = once(text, "if (msaa_scratch_images.empty() && pending_resolve_shadows.empty() &&\n        pending_retired_views.empty() && pending_retired_images.empty()) {", "if (msaa_scratch_images.empty() && pending_resolve_shadows.empty()) {")
    text = once(text, "if (pending_resolve_shadows.empty() && pending_retired_views.empty() &&\n        pending_retired_images.empty() &&\n        std::all_of(msaa_scratch_images.begin(), msaa_scratch_images.end(),", "if (pending_resolve_shadows.empty() &&\n        std::all_of(msaa_scratch_images.begin(), msaa_scratch_images.end(),")
    text = once(text, "\n#ifdef PS5_NATIVE\n    // Erase image views before images: both own real Vulkan resources.\n    // Frame age alone never proves completion of an outstanding GPU tick.\n    // Keep the prior eight-frame framebuffer retirement ordering: the\n    // sentenced framebuffer ring is ticked immediately before this runtime.\n    static constexpr u64 MIN_TEXTURE_RETIRE_FRAMES = 8;\n    const auto ready = [this, is_free](const auto& pending) {\n        return is_free(pending.tick) &&\n               gpu_retire_frame - pending.frame >= MIN_TEXTURE_RETIRE_FRAMES;\n    };\n    std::erase_if(pending_retired_views, ready);\n    std::erase_if(pending_retired_images, ready);\n#endif", "")
    return text


def strip_gpu18_d32_depth_plane(text: str) -> str:
    """Reverse the exact newer NS1 D32S8/D32 depth-plane changes in audit copies.

    The active PS5 vendor and the Vulkan generator MUST retain GPU-18.
    P2.5/N57 historical SHA receipts predate these three reviewed hunks;
    undo only them before replaying that frozen source witness.
    """
    if "mixed_d32_depth_plane" not in text:
        return text
    text = once(text,
        "    // D32_FLOAT_S8_UINT and D32_FLOAT have the SAME 32-bit depth plane.\n"
        "    // A whole-image byte ratio would halve/double the width and corrupt\n"
        "    // Frostbite's depth-only copies. Copy only the depth plane via the\n"
        "    // existing Vulkan image -> buffer -> image transfer, never raw DS texels.\n"
        "    const bool mixed_d32_depth_plane =\n"
        "        (src.info.format == PixelFormat::D32_FLOAT_S8_UINT &&\n"
        "         dst.info.format == PixelFormat::D32_FLOAT) ||\n"
        "        (src.info.format == PixelFormat::D32_FLOAT &&\n"
        "         dst.info.format == PixelFormat::D32_FLOAT_S8_UINT);\n"
        "    const auto bpp_in = mixed_d32_depth_plane\n"
        "                            ? u32{4} : BytesPerBlock(src.info.format) / src_block_width;\n"
        "    const auto bpp_out = mixed_d32_depth_plane\n"
        "                             ? u32{4} : BytesPerBlock(dst.info.format) / dst_block_width;",
        "    const auto bpp_in = BytesPerBlock(src.info.format) / src_block_width;\n"
        "    const auto bpp_out = BytesPerBlock(dst.info.format) / dst_block_width;")
    text = once(text,
        "    if ((src_both || dst_both) && !mixed_d32_depth_plane &&\n"
        "        (!src_both || !dst_both || src.info.format != dst.info.format)) {",
        "    if ((src_both || dst_both) &&\n"
        "        (!src_both || !dst_both || src.info.format != dst.info.format)) {")
    text = once(text,
        "        // Mixed D32S8/D32 transfers stage 32-bit depth only. Padding the\n"
        "        // plane to the packed 64-bit depth+stencil allocation doubles PS5\n"
        "        // scratch VRAM for a 1080p depth copy without moving more pixels.\n"
        "        const size_t plane_bytes = pixels *\n"
        "                                   (mixed_d32_depth_plane ? size_t{4} : img_bpp);",
        "        const size_t plane_bytes = pixels * img_bpp;")
    assert "mixed_d32_depth_plane" not in text, (
        "Unreviewed GPU-18 depth-plane use after exact historical reversal")
    return text


def strip_p25_reinterpret(text: str) -> str:
    """Undo exactly the post-N57 P2.5 Vulkan reinterpret patches for SHA audit.

    These are *normalization only*. The PS5 generator and shipped Vulkan
    source still retain aspect, exact byte width, scratch and layout safety.
    Every removed block is pinned before normalization; no source is changed.
    """
    def remove_hashed(begin: str, end: str, digest: str) -> None:
        nonlocal text
        assert text.count(begin)==1, ('P2.5 Vulkan anchor drift',begin)
        start=text.index(begin)
        stop=text.index(end,start)
        assert stop>start, ('P2.5 Vulkan closing anchor missing',begin)
        block=text[start:stop]
        assert hashlib.sha256(block.encode()).hexdigest()==digest, (
            'P2.5 checked Vulkan source bytes differ',begin)
        text=text[:start]+text[stop:]

    remove_hashed(
        '    // VkBufferImageCopy names a SINGLE depth/stencil aspect.',
        '\n#ifdef PS5_NATIVE\n',
        '728654987e7ccf00cc50cf2c7fd565104534c8a4b4fcc3d3727521a3bdc922dc'
    )
    text=once(text,
        '        if ((static_cast<u64>(bpp_out) * static_cast<u64>(copy.src_offset.x)) % bpp_in ||\n'
        '            (static_cast<u64>(bpp_out) * copy.extent.width) % bpp_in ||\n'
        '            scaled_offset > static_cast<u64>(\n',
        '        if (scaled_offset > static_cast<u64>(\n')
    text=once(text,
        '[src_copy_aspect, bpp_in, bpp_out](const auto& copy) {',
        '[src_aspect_mask, bpp_in, bpp_out](const auto& copy) {')
    text=once(text,'MakeBufferImageCopy(copy2, true, src_copy_aspect);',
                  'MakeBufferImageCopy(copy2, true, src_aspect_mask);')
    text=once(text,
        'std::ranges::transform(copies, vk_out_copies.begin(), [dst_copy_aspect](const auto& copy) {',
        'std::ranges::transform(copies, vk_out_copies.begin(), [dst_aspect_mask](const auto& copy) {')
    text=once(text,'MakeBufferImageCopy(copy, false, dst_copy_aspect);',
                  'MakeBufferImageCopy(copy, false, dst_aspect_mask);')
    remove_hashed(
        '#ifdef PS5_NATIVE\n    // Every VkBufferImageCopy must occupy a disjoint aligned scratch',
        '    const VkBuffer copy_buffer = GetTemporaryBuffer(total_size);',
        'e3c5ace8b00c6b92103a72ee2c400f4b47f897354919b635090c6068202035b0'
    )
    text=once(text,
        '        // The preceding middle_out_barrier transitions dst to\n'
        '        // TRANSFER_DST_OPTIMAL. The Vulkan command MUST name that actual\n'
        '        // layout (VUID-vkCmdCopyBufferToImage-dstImageLayout-00180).\n'
        '        cmdbuf.CopyBufferToImage(copy_buffer, dst_image,\n'
        '                                 VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL, vk_out_copies);',
        '        cmdbuf.CopyBufferToImage(copy_buffer, dst_image, VK_IMAGE_LAYOUT_GENERAL, vk_out_copies);')
    return text

def strip_ps5_full_clear_upload_elision(text: str) -> str:
    """Reverse only the reviewed Lichii/PS5 0078 TextureCache delta.

    The full current blob is pinned before any normalization. Runtime keeps
    the optimization; this helper exists only so frozen R23/N60 oracles can
    still prove their historical bytes exactly.
    """
    current = git_blob(text.encode())
    if current == "7c2ceac388905a883abbcf8354d1b61e66ec2f77":
        return text
    assert current == "744bf30e1421dcce212146f7e26e9d90558676a8", (
        "Unreviewed PS5 full-clear TextureCache source", current)
    scope_begin = "    // Lichii/PS5 patch 0078: a full clear may create a target"
    scope_end = "    auto& flags = maxwell3d->dirty.flags;"
    assert text.count(scope_begin) == 1
    lo = text.index(scope_begin)
    hi = text.index(scope_end, lo)
    text = text[:lo] + text[hi:]
    clear_begin = "    // A new render target that the clear binding overwrites whole needs no"
    clear_end = "\n    if (can_rescale)"
    assert text.count(clear_begin) == 1
    lo = text.index(clear_begin)
    hi = text.index(clear_end, lo)
    text = text[:lo] + "    // TODO: Only upload what we need\n    RefreshContents(new_image, new_image_id);\n" + text[hi:]
    assert git_blob(text.encode()) == "7c2ceac388905a883abbcf8354d1b61e66ec2f77", (
        "PS5 0078 normalization did not recover the reviewed pre-0078 owner")
    return text


def strip_post_r23_active_image_pages(text: str) -> str:
    """Reverse only the PS5 active TextureCache image-page publication.

    The rasterizer's ImagePages::NeverHeld optimization is safe only when the
    actually selected TextureCache publishes ownership before registration.
    R1 predates that optimization. Keep the historical R23 oracle byte-exact by
    stripping this later additive repair before its existing reconstruction.
    """
    text = strip_ps5_full_clear_upload_elision(text)
    assert git_blob(text.encode()) == "7c2ceac388905a883abbcf8354d1b61e66ec2f77", (
        "Unreviewed active TextureCache image-page publication source")
    text = once(text,
        '#include "common/slot_vector.h"\n#ifdef PS5_NATIVE\n#include "image_pages.h"\n#endif\n',
        '#include "common/slot_vector.h"\n')
    text = once(text,
        '    if (False(image.flags & ImageFlagBits::Sparse)) {\n'
        '#ifdef PS5_NATIVE\n'
        '        // RasterizerVulkan may elide later CPU/DMA texture invalidations only\n'
        '        // after this monotonic witness has been published. The shadow Vulkan\n'
        '        // cache already did this; the PS5-selected ns2-astc owner must too.\n'
        '        ::Eden::ImagePages::Mark(image.cpu_addr, image.guest_size_bytes);\n'
        '#endif\n',
        '    if (False(image.flags & ImageFlagBits::Sparse)) {\n')
    text = once(text,
        '        image, [this, image_id, &sparse_maps](GPUVAddr gpu_addr, DAddr cpu_addr, size_t size) {\n'
        '#ifdef PS5_NATIVE\n'
        '            ::Eden::ImagePages::Mark(cpu_addr, size);\n'
        '#endif\n',
        '        image, [this, image_id, &sparse_maps](GPUVAddr gpu_addr, DAddr cpu_addr, size_t size) {\n')
    assert git_blob(text.encode()) == "da6ab6dcea2a1c02fcb2e862d111dc410b025d66", (
        "Active TextureCache image-page reversal did not restore reviewed pre-fix owner")
    return text


def strip_gpu51_x8d24_conversion(text: str) -> str:
    """Reverse only GPU-51's X8_D24 conversion dispatch from the Vulkan cache TU."""
    current = "e9191238ccddd94aa22570eba501fb05fff5b207"
    predecessor = "16a8ad80677d992b557ec90283a8f3b483b97440"
    blob = git_blob(text.encode())
    if blob == predecessor:
        return text
    assert blob == current, ("Unreviewed GPU-51 Vulkan texture source", blob)
    text = once(text,
        "        if (src_view.format == PixelFormat::X8_D24_UNORM) {\n"
        "            return blit_image_helper.ConvertX8D24ToABGR8(dst, src_view);\n"
        "        }\n",
        "")
    text = once(text,
        "    case PixelFormat::X8_D24_UNORM:\n"
        "        if (src_view.format == PixelFormat::A8B8G8R8_UNORM) {\n"
        "            return blit_image_helper.ConvertABGR8ToX8D24(dst, src_view);\n"
        "        }\n"
        "        break;\n",
        "")
    assert git_blob(text.encode()) == predecessor, (
        "GPU-51 Vulkan texture reversal did not restore GPU-47 owner")
    print("ENCORE_NS1_GPU51_ASTC_TEXTURE_EXACT_REVERSE_PASS", flush=True)
    return text


def strip_gpu47_framebuffer_device_limits(text: str) -> str:
    """Reverse only GPU-47's framebuffer-limit clamp from the Vulkan cache TU."""
    current = "16a8ad80677d992b557ec90283a8f3b483b97440"
    predecessor = "a12ef3892565ce80f17c30b3cb54fa337718ccff"
    blob = git_blob(text.encode())
    if blob == predecessor:
        return text
    assert blob == current, ("Unreviewed GPU-47 Vulkan texture source", blob)
    limit_block = (
        "    // Vulkan framebuffer dimensions are device limits, not guest clip limits.\n"
        "    // Attachment-less draws can retain a 32768x32768 surface clip even when\n"
        "    // the host only exposes 16384. Clamp every framebuffer before creation.\n"
        "    const auto clamp_extent = [&runtime](VkExtent2D extent) {\n"
        "        extent.width =\n"
        "            (std::max)(1U, (std::min)(extent.width, runtime.device.GetMaxFramebufferWidth()));\n"
        "        extent.height =\n"
        "            (std::max)(1U, (std::min)(extent.height, runtime.device.GetMaxFramebufferHeight()));\n"
        "        return extent;\n"
        "    };\n"
        "    layers = (std::max)(1U, (std::min)(layers, runtime.device.GetMaxFramebufferLayers()));\n"
    )
    text = once(text, limit_block, "")
    text = once(text,
        "        const VkExtent2D extent = clamp_extent(\n"
        "            {(std::min)(render_area.width, width), (std::min)(render_area.height, height)});",
        "        const VkExtent2D extent{(std::min)(render_area.width, width),\n"
        "                                (std::min)(render_area.height, height)};")
    text = once(text, "    render_area = clamp_extent(render_area);\n", "")
    assert git_blob(text.encode()) == predecessor, (
        "GPU-47 Vulkan texture reversal did not restore GPU-46 owner")
    print("ENCORE_NS1_GPU47_ASTC_TEXTURE_EXACT_REVERSE_PASS", flush=True)
    return text


def strip_gpu46_framebuffer_layer_source(text: str) -> str:
    """Reverse only GPU-46's attachment-min layer policy from the Vulkan cache TU."""
    current = "a12ef3892565ce80f17c30b3cb54fa337718ccff"
    predecessor = "88c2221eae24b0b3c46e81dfdb27c3a833f77fc6"
    blob = git_blob(text.encode())
    if blob == predecessor:
        return text
    assert blob == current, ("Unreviewed GPU-46 Vulkan texture source", blob)
    for newer, older in (
        ("    s32 num_layers = (std::numeric_limits<s32>::max)();",
         "    s32 num_layers = 1;"),
        ("        num_layers = (std::min)(num_layers, color_buffer->range.extent.layers);",
         "        num_layers = (std::max)(num_layers, color_buffer->range.extent.layers);"),
        ("        num_layers = (std::min)(num_layers, depth_buffer->range.extent.layers);",
         "        num_layers = (std::max)(num_layers, depth_buffer->range.extent.layers);"),
        ("    if (num_layers == (std::numeric_limits<s32>::max)()) {\n"
         "        num_layers = 1;\n"
         "    }\n"
         "    layers = static_cast<u32>((std::max)(num_layers, 1));\n", ""),
        ("        CreateMixedSamplesFramebuffer(runtime, color_buffers, attachments, renderpass_key,\n"
         "                                      layers, extent);",
         "        CreateMixedSamplesFramebuffer(runtime, color_buffers, attachments, renderpass_key,\n"
         "                                      static_cast<u32>((std::max)(num_layers, 1)), extent);"),
        ("    if (do_resolve_color) {\n"
         "        for (size_t index = 0; index < NUM_RT; ++index) {",
         "    if (do_resolve_color) {\n"
         "        const u32 layers = static_cast<u32>((std::max)(num_layers, 1));\n"
         "        for (size_t index = 0; index < NUM_RT; ++index) {"),
        ("    if (do_resolve_depth_stencil) {\n"
         "        const VkFormat vk_format =",
         "    if (do_resolve_depth_stencil) {\n"
         "        const u32 layers = static_cast<u32>((std::max)(num_layers, 1));\n"
         "        const VkFormat vk_format ="),
        ("    CreateVkFramebuffer(runtime, attachments, layers);",
         "    CreateVkFramebuffer(runtime, attachments, static_cast<u32>((std::max)(num_layers, 1)));"),
    ):
        assert text.count(newer) == 1, ("GPU-46 texture source hunk drift", newer[:80])
        text = text.replace(newer, older, 1)
    assert git_blob(text.encode()) == predecessor, (
        "GPU-46 Vulkan texture reversal did not restore exact predecessor")
    print("ENCORE_NS1_GPU46_ASTC_TEXTURE_EXACT_REVERSE_PASS", flush=True)
    return text


def strip_gpu46_framebuffer_layer_header(text: str) -> str:
    """Reverse only GPU-46's private Framebuffer layer accessor/state for old ASTC receipts."""
    current = "6623a5d5164d4b09f1ea9089b62b7c5fdfdfaa05"
    predecessor = "1b725abab76168d9787d9b062d7406df733cf49d"
    blob = git_blob(text.encode())
    if blob == predecessor:
        return text
    assert blob == current, ("Unreviewed GPU-46 framebuffer header source", blob)
    text = once(text, (
        "    [[nodiscard]] u32 Layers() const noexcept {\n"
        "        return layers;\n"
        "    }\n\n"
    ), "")
    text = once(text, (
        "    u32 num_images = 0;\n"
        "    u32 layers = 1;\n"
    ), "    u32 num_images = 0;\n")
    assert git_blob(text.encode()) == predecessor, (
        "GPU-46 ASTC header reversal did not restore exact predecessor")
    print("ENCORE_NS1_GPU46_ASTC_HEADER_EXACT_REVERSE_PASS", flush=True)
    return text


def reverse_r23_checked_astc(root: Path, name: str, text: str) -> str:
    """Restore the exact historic ASTC owner from the new TIR/retirement ABI."""
    receipts = {
        "vk_texture_cache.h": "r23-native-astc-vk-header-reverse.json",
        "texture_cache.h": "r23-ns2-astc-tir-source-reverse.json",
    }
    assert name in receipts
    record = json.loads((root / "tools/fixtures" / receipts[name]).read_text())
    assert record["schema_version"] == 1
    assert len(record["hunks"]) in (1, 3)
    assert git_blob(text.encode()) == record["combined_blob"], (
        "Unreviewed R23/ASTC integrated source", name)
    for hunk in reversed(record["hunks"]):
        assert text.count(hunk["after"]) == 1, ("ASTC reverse hunk drift", name)
        text = text.replace(hunk["after"], hunk["before"], 1)
    assert git_blob(text.encode()) == record["baseline_blob"], (
        "ASTC historic source reconstruction failed", name)
    return text


def strip_post_n73_msaa_attachment_header(text: str) -> str:
    """Reverse only the newer exact native MSAA guest-attachment identity API.

    This source was extended after N57/N73 to allow strict full-colour clear
    admission in the single common Vulkan rasterizer. Match its ENTIRE
    reviewed raw blob before removing any bytes; old N57/N73 SHAs remain
    immutable and still must match after their own independent reversal.
    """
    assert git_blob(text.encode()) == "0ac78498630e8d2f4b8c363741ae1f8180cd5b11", (
        "Unreviewed post-N73 ASTC framebuffer header drift")
    text = once(text, (
        "    // The maintained Vulkan framebuffer owner records exact guest attachment\n"
        "    // handles during CreateFramebuffer. Expose the same bounded, immutable\n"
        "    // attachment identity here even when the NS2 ASTC overlay is selected.\n"
        "    [[nodiscard]] VkImage ColorAttachmentImage(u32 rt) const noexcept {\n"
        "        return rt < NUM_RT ? color_attachment_images[rt] : VK_NULL_HANDLE;\n"
        "    }\n"
        "    [[nodiscard]] VkImageView ColorAttachmentView(u32 rt) const noexcept {\n"
        "        return rt < NUM_RT ? color_attachment_views[rt] : VK_NULL_HANDLE;\n"
        "    }\n"
        "    [[nodiscard]] VkImageSubresourceRange ColorAttachmentRange(u32 rt) const noexcept {\n"
        "        return rt < NUM_RT ? color_attachment_ranges[rt] : VkImageSubresourceRange{};\n"
        "    }\n\n"
    ), "")
    text = once(text, (
        "    std::array<VkImage, NUM_RT> color_attachment_images{};\n"
        "    std::array<VkImageView, NUM_RT> color_attachment_views{};\n"
        "    std::array<VkImageSubresourceRange, NUM_RT> color_attachment_ranges{};\n"
    ), "")
    return text


def strip_post_n73_msaa_framebuffer_source(text: str) -> str:
    """Undo only post-N73 guest colour identity captures from the real TU.

    The native Framebuffer owner must still record each attachment, but its
    historical N57/N73 normalization must not silently absorb these additions.
    """
    text = once(text, (
        "    color_attachment_images.fill(VK_NULL_HANDLE);\n"
        "    color_attachment_views.fill(VK_NULL_HANDLE);\n"
        "    color_attachment_ranges.fill(VkImageSubresourceRange{});\n"
    ), "")
    text = once(text, (
        "        color_attachment_images[index] = color_buffer->ImageHandle();\n"
        "        color_attachment_views[index] = color_buffer->RenderTarget();\n"
        "        color_attachment_ranges[index] = MakeSubresourceRange(color_buffer);\n"
    ), "")
    return text


def strip_same_image_blit_layout(text: str) -> str:
    """Reverse only the exact reviewed post-MSAA same-image blit delta.

    Historic callers keep their original full-file SHA oracles. Runtime
    sources retain the correction; only this in-memory witness is rewound.
    """
    if git_blob(text.encode()) != "27a3c820667b0bf0774b9ab3c88e5a9e00032c4f":
        return text
    start = "void TextureCacheRuntime::BlitImage("
    end = "\nvoid TextureCacheRuntime::ConvertImage("
    assert text.count(start) == text.count(end) == 1
    lo = text.index(start)
    hi = text.index(end, lo)
    block = text[lo:hi]
    for new, old in [["    // Lichii #1466: same-image mip blits must keep the shared image in GENERAL.\n    const VkImageLayout dst_layout =\n        src_image == dst_image ? VK_IMAGE_LAYOUT_GENERAL : VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL;\n    scheduler.RequestOutsideRenderPassOperationContext();","    scheduler.RequestOutsideRenderPassOperationContext();"],["                      aspect_mask, is_resolve, dst_layout](vk::CommandBuffer cmdbuf) {","                      aspect_mask, is_resolve](vk::CommandBuffer cmdbuf) {"],[".newLayout = dst_layout,",".newLayout = VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL,"],[".oldLayout = dst_layout,",".oldLayout = VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL,"],["                                dst_layout,\n                                MakeImageResolve","                                VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL,\n                                MakeImageResolve"],["src_image, VK_IMAGE_LAYOUT_GENERAL, dst_image, dst_layout,","src_image, VK_IMAGE_LAYOUT_GENERAL, dst_image, VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL,"]]:
        block = once(block, new, old)
    recovered = text[:lo] + block + text[hi:]
    assert git_blob(recovered.encode()) == "2b344e2c9adce18a7037194cc4d5f81a5c6df144", (
        "Same-image blit source normalization did not recover exact prior owner")
    print("ENCORE_SAME_IMAGE_BLIT_REVERSE_PASS historical_TIR_and_MSAA_receipts_preserved=1",
          flush=True)
    return recovered


def strip_post_n60_vk_texture_cache_header(text: str) -> str:
    """Reverse only the reviewed post-N60 native header additions on an audit copy."""
    assert git_blob(text.encode()) == "ac0b5222e7af546f1e193f4813aabf04f0b425cf", (
        "Unreviewed post-N60 Vulkan texture-cache header", git_blob(text.encode()))
    for newer, older in (
        ('    bool CanAccelerateBcn3D() const noexcept {\n        return bl3d_unswizzle_pass.has_value();\n    }\n\n', ''),
        ('                               u32 z_start, u32 z_count, bool native_tiling = false);\n', '                               u32 z_start, u32 z_count);\n'),
        ('                                     std::span<const u32> layers, bool native_tiling);\n', '                                     std::span<const u32> layers);\n'),
        ("        // rt_map is zero-initialized for absent guest RT slots. Reading the\n        // packed attachment 0 would falsely accept such a slot whenever a\n        // different target is bound. Resolve the real per-slot view and range\n        // recorded by CreateFramebuffer instead (Lichii's sparse-RT rule).\n        return index < NUM_RT &&\n               color_attachment_views[index] != VK_NULL_HANDLE &&\n               (color_attachment_ranges[index].aspectMask & VK_IMAGE_ASPECT_COLOR_BIT) != 0;\n", '        return (image_ranges.at(rt_map[index]).aspectMask & VK_IMAGE_ASPECT_COLOR_BIT) != 0;\n'),
        ("    }\n\n    /// The depth buffer was left out because its sample count is not the color targets'. A\n    /// framebuffer of it alone can still be cleared.\n    [[nodiscard]] bool LeavesOutDepth() const noexcept {\n        return leaves_out_depth;\n", ''),
        ('    bool leaves_out_depth{};\n', ''),
        ('    // The base and scaled images are accounted separately by TextureCache.\n    [[nodiscard]] u64 OriginalAllocationSize() const noexcept {\n        return original_image.AllocationSize();\n    }\n\n    /// True once the initial layout transition has been accepted by the scheduler.\n    [[nodiscard]] bool IsInitialized() const noexcept { return initialized; }\n\n', ''),
        ('    VkImageView StorageImageRangeView(s32 level, u32 base_layer, u32 layer_count);\n', ''),
        ('    struct AstcStorageRangeView {\n        s32 level;\n        u32 base_layer;\n        u32 layer_count;\n        vk::ImageView view;\n    };\n    // These views refer to the original image and retire with its owner.\n    std::vector<AstcStorageRangeView> astc_storage_range_views;\n', ''),
        ('        // The constructor stores the shared 2D view under Color2D for both\n        // normalized and Rect descriptors, and SPIR-V maps both to the same\n        // 2D image type. Do not index the always-empty Color2DRect slot.\n        const auto slot = texture_type == Shader::TextureType::Color2DRect\n                              ? Shader::TextureType::Color2D\n                              : texture_type;\n        return *image_views[static_cast<size_t>(slot)];\n', '        return *image_views[static_cast<size_t>(texture_type)];\n'),
        ('        return static_cast<u32>(buffer_size);\n', '        return buffer_size;\n'),
        ('    // Host-only bounds for Vulkan views; never rewrite the guest texture range.\n    std::optional<VideoCommon::SubresourceRange> host_view_range;\n', ''),
        ('    u64 buffer_size = 0;\n', '    u32 buffer_size = 0;\n'),
        ('    [[nodiscard]] VkFormat SwapRedBlueStorageFormat(VkFormat vk_format) const;\n', ''),
    ):
        text = once(text, newer, older)
    assert git_blob(text.encode()) == "4d700ffbb50bc011d0bc326bfe9d8bde29341105", (
        "Post-N60 header reverse did not restore packed R16 owner")
    return text


def strip_post_n60_storage_views_header(text: str) -> str:
    """Reverse the reviewed storage-view layout successor before GPU-46 checks."""
    assert git_blob(text.encode()) == "e771b38faedd6b1df0b58ba8b30291734d5eb69f", (
        "Unreviewed post-N60 storage-view header", git_blob(text.encode()))
    for newer, older in (
        ('#include <span>\n#include <vector>\n#ifdef PS5_NATIVE\n#include <memory>\n#endif\n',
         '#include <span>\n#ifdef PS5_NATIVE\n#include <memory>\n#include <vector>\n#endif\n'),
        ('    [[nodiscard]] VkImageView StorageView(Shader::TextureType texture_type,\n'
         '                                          Shader::ImageFormat image_format,\n'
         '                                          bool is_byte_addressed = false);\n',
         '    [[nodiscard]] VkImageView StorageView(Shader::TextureType texture_type,\n'
         '                                          Shader::ImageFormat image_format);\n'),
        ('    struct StorageViewEntry {\n        VkFormat format;\n'
         '        Shader::TextureType type;\n        vk::ImageView handle;\n    };\n',
         '    struct StorageViews {\n'
         '        std::array<vk::ImageView, Shader::NUM_TEXTURE_TYPES> signeds;\n'
         '        std::array<vk::ImageView, Shader::NUM_TEXTURE_TYPES> unsigneds;\n    };\n'),
        ('    // Allocate only the format/dimension pairs actually used by storage\n'
         '    // descriptors, not a full matrix for every texture view on PS5.\n'
         '    std::vector<StorageViewEntry> storage_views;\n    vk::ImageView depth_view;\n',
         '    std::optional<StorageViews> storage_views;\n'
         '    vk::ImageView typeless_storage_view;\n    vk::ImageView depth_view;\n'),
    ):
        text = once(text, newer, older)
    assert git_blob(text.encode()) == "6623a5d5164d4b09f1ea9089b62b7c5fdfdfaa05", (
        "Post-N60 storage-view reverse did not restore GPU-46 predecessor")
    return text


def _historical_normalized(root: Path) -> dict[str, str]:
    import runpy
    vendor_tests = str(root / "vendor/tests")
    if vendor_tests not in sys.path:
        sys.path.insert(0, vendor_tests)
    sync_receipt = runpy.run_path(str(root / "vendor/tests/native_msaa_handle_receipt.py"))
    restore_sync = sync_receipt["restore_texture_sync_20261206"]
    for name, expected in AUXILIARY.items():
        path = root / ASTC / name
        if name == "vk_texture_cache.h":
            import runpy
            receipt = runpy.run_path(str(root / "vendor/tests/native_msaa_handle_receipt.py"))
            normalized_header = strip_post_n60_vk_texture_cache_header(path.read_text())
            selected = strip_gpu46_framebuffer_layer_header(
                strip_post_n60_storage_views_header(
                    receipt["restore_native_qmd_image_write"](name, normalized_header)))
            if git_blob(selected.encode()) in {"7c2ceac388905a883abbcf8354d1b61e66ec2f77", "744bf30e1421dcce212146f7e26e9d90558676a8"}:
                selected = strip_post_r23_active_image_pages(selected)
            n73 = strip_post_n73_msaa_attachment_header(
                reverse_r23_checked_astc(root, "vk_texture_cache.h", selected))
            n73 = strip_p22_native_gpu_pins(n73)
            n73 = strip_p22_runtime_header(n73)
            before = "    void Finish();\n"
            extension = (
                "#ifdef EDEN_NS2_SPARSE_CACHE_PROBE\n"
                "    // N73: native cache-side Vulkan sparse admission/bind/retire probe.\n"
                "    // Never replaces the dense guest texture or samples an unbound image.\n"
                "    [[nodiscard]] bool ProbeSparseImage(const VideoCommon::ImageInfo& info);\n"
                "#endif\n"
            )
            assert n73.count(before + extension) == 1, "N73 ASTC header drift"
            stripped = n73.replace(before + extension, before)
            assert stripped.count(before + "\n\n") == 1, "N73 header whitespace drift"
            stripped = stripped.replace(before + "\n\n", before + "\n", 1)
            assert git_blob(stripped.encode()) == expected, ("N73 auxiliary drift", name)
            continue
        if name == "vk_compute_pass.h":
            # Recover the reviewed ASTC layout ABI before checking the earlier scan declaration.
            selected = restore_sync(name, path.read_text())
            assert git_blob(selected.encode()) == "90718ec00cdb3d46d461afea5ee96c776017a5a6", (
                "Unreviewed Vulkan query scan header")
            selected = once(selected, "size_t first_slot, size_t slot_count, bool read_carry);",
                            "size_t number_of_sums, size_t min_accumulation_limit, size_t max_accumulation_limit);")
            assert git_blob(selected.encode()) == expected, ("N57 query scan header inverse", name)
            continue
        assert git_blob(restore_sync(name, path.read_text()).encode()) == expected, ("N57 auxiliary source drift", name)

    extra = (root / ASTC / "ns2_astc_assemble_layers.inc").read_text()
    for signature in ("void ASTCDecoderPass::AssembleLayers(", "PreflightAstcLayerDecode(",
                      "image.StorageImageLayerView(", "cmdbuf.Dispatch(dx, dy, 1)",
                      "scheduler.Flush();"):
        assert signature in extra, ("N57 layer decode contract", signature)
    assert "image.host_level_offset" not in extra

    result = {}
    for name, (current_sha, previous_sha) in BASELINE.items():
        text = restore_sync(name, (root / OWNER / name).read_text())
        if name == "vk_texture_cache_cost.cpp":
            text = strip_gpu51_x8d24_conversion(text)
            text = strip_gpu47_framebuffer_device_limits(text)
            text = strip_gpu46_framebuffer_layer_source(text)
            # The current vendor C++ is SHA-pinned before removing the newer
            # GPU-18 depth-plane semantics on this historical AUDIT COPY.
            if "mixed_d32_depth_plane" in text:
                assert git_blob(text.encode()) == (
                    "88c2221eae24b0b3c46e81dfdb27c3a833f77fc6"
                ), "Unreviewed NS1 GPU-18 shipping Vulkan texture source"
                text = strip_gpu18_d32_depth_plane(text)
        if name == "vk_texture_cache_cost.cpp":
            # R23 #18 adds target-independent mixed MSAA after N57/N73.
            # Reverse exactly six reviewed hunks to recover the immutable
            # previous NS2 Vulkan texture-cache baseline, then run the
            # original N57/N73/P25 source checks unmodified.
            import json
            receipt = json.loads(
                (root / "tools/fixtures/r23-tir-vk-texture-cache-reverse.json").read_text())
            assert receipt["schema_version"] == 1
            assert len(receipt["patches"]) == 6
            # Vendor #108 (merged after the frozen R23/TIR receipt) changes
            # exactly one MSAA partial-upload offset in the selected Vulkan
            # translation unit. Rewind ONLY that reviewed, raw-blob-pinned
            # addition in memory before applying the original six-hunk oracle.
            # Never normalize arbitrary newer vendor sources.
            text = strip_same_image_blit_layout(text)
            tir_source_sha = git_blob(text.encode())
            if tir_source_sha == "2b344e2c9adce18a7037194cc4d5f81a5c6df144":
                old_msaa = "image_copy.src_offset = {0, 0, 0}"
                new_msaa = (
                    "// CopyBufferToImage places each region at image_offset in the\n"
                    "            // single-sample scratch image. The MSAA copy fragment shader\n"
                    "            // adds src_offset AFTER its sample-space scaling, so (0,0)\n"
                    "            // incorrectly samples the first region for every partial copy.\n"
                    "            image_copy.src_offset = copy.image_offset"
                )
                assert text.count(new_msaa) == 1, "MSAA source receipt anchor drift"
                text = text.replace(new_msaa, old_msaa, 1)
                assert git_blob(text.encode()) == receipt["post_r23_blob"], (
                    "MSAA source normalization failed to recover frozen TIR blob")
                print("ENCORE_P24_MSAA_PARTIAL_UPLOAD_REVERSE_PASS",
                      "reviewed_vendor_blob=2b344e2c historical_TIR_blob=unchanged",
                      flush=True)
            else:
                assert tir_source_sha == receipt["post_r23_blob"], (
                    "TIR new full native source hash drift")
            for h in reversed(receipt["patches"]):
                assert text.count(h["after"]) == 1, "R23 TIR reverse context drift"
                text = text.replace(h["after"], h["before"], 1)
            assert git_blob(text.encode()) == receipt["pre_r23_blob"], (
                "R23 TIR failed to recover exact original NS2 source bytes")
        if name == "vk_texture_cache_cost.cpp":
            text = strip_post_n73_msaa_framebuffer_source(text)
            text = strip_p25_reinterpret(strip_p22_runtime_cpp(text))
        if name == "vk_texture_cache_cost.cpp":
            # N73 is an additive native runtime probe. Strip its exact source
            # changes before applying N57's original hardcoded SHA oracle.
            n73_include = (
                "#include \"video_core/renderer_vulkan/vk_texture_cache.h\"\n"
                "#ifdef EDEN_NS2_SPARSE_CACHE_PROBE\n"
                "#include <atomic>\n"
                "#include \"video_core/renderer_vulkan/ns2_sparse_cache_admission.h\"\n"
                "#include \"video_core/renderer_vulkan/ns2_sparse_bind_transaction.h\"\n"
                "#endif"
            )
            assert text.count(n73_include) == 1, "N73 source include drift"
            text = text.replace(n73_include,
                '#include "video_core/renderer_vulkan/vk_texture_cache.h"')
            begin = "// NS2 N73 BEGIN: one real cache-side VkImage sparse admission/bind/retire probe."
            end = "// NS2 N73 END\n\n"
            assert text.count(begin) == text.count(end) == 1, "N73 source body drift"
            i,j=text.index(begin),text.index(end)
            code=text[i:j + len(end)]
            for witness in ("memory_allocator.CreateSparseImage(image_ci)",
                            "AdmitSparseCacheImage(", "owner.Bind(",
                            "RetireSparseCacheProbe(", "logical.CreateImageView(view_info)",
                            "gpu_unsafe.load(std::memory_order_acquire)",
                            "owner.ReadyForSampling()"):
                assert witness in code, ("N73 changed native VkImage ownership", witness)
            text = text[:i] + text[j + len(end):]
        if name == "vk_compute_pass_cost.cpp":
            # First restore the prior scan ABI, then the previous reviewed barrier delta.
            assert git_blob(text.encode()) == "5d4bc72ed7ce945ee0ac4055dd3b307314310a3f", (
                "Unreviewed Vulkan reset-range scan owner")
            text = once(text, ".first_slot = static_cast<u32>(first_slot),\n                .read_carry = read_carry ? 1U : 0U,",
                        ".min_accumulation_base = static_cast<u32>(min_accumulation_limit),\n                .max_accumulation_base = static_cast<u32>(max_accumulation_limit),")
            text = once(text, "descriptor_data, first_slot, read_carry,\n                          runs_to_do, used_offset, conditional_access",
                        "descriptor_data, min_accumulation_limit, max_accumulation_limit,\n                          runs_to_do, used_offset, conditional_access")
            text = once(text, "AddBuffer(src_buffer, 0, bound_size);\n        compute_pass_descriptor_queue.AddBuffer(dst_buffer, 0, bound_size);",
                        "AddBuffer(src_buffer, 0, number_of_sums * sizeof(u64));\n        compute_pass_descriptor_queue.AddBuffer(dst_buffer, 0, number_of_sums * sizeof(u64));")
            text = once(text, "    const size_t bound_size = (first_slot + slot_count) * sizeof(u64);\n    size_t current_runs = slot_count;\n    size_t offset = first_slot;",
                        "    size_t current_runs = number_of_sums;\n    size_t offset = 0;")
            text = once(text, "VkBuffer src_buffer, size_t first_slot, size_t slot_count,\n                                bool read_carry) {",
                        "VkBuffer src_buffer, size_t number_of_sums,\n                                size_t min_accumulation_limit, size_t max_accumulation_limit) {")
            text = once(text, "    u32 first_slot;\n    u32 read_carry;",
                        "    u32 min_accumulation_base;\n    u32 max_accumulation_base;")
            # Reverse only the reviewed query-scan barrier change on the frozen N57 audit copy.
            assert git_blob(text.encode()) == "690d6886e6c13d9c2c759fc4f68fac87b38e6648", (
                "Unreviewed Vulkan query scan owner")
            text = once(text, "constexpr VkAccessFlags BASE_DST_ACCESS = VK_ACCESS_SHADER_READ_BIT |\n                                              VK_ACCESS_SHADER_WRITE_BIT |\n                                              VK_ACCESS_TRANSFER_WRITE_BIT |\n                                              VK_ACCESS_TRANSFER_READ_BIT |", "constexpr VkAccessFlags BASE_DST_ACCESS = VK_ACCESS_SHADER_READ_BIT |\n                                              VK_ACCESS_TRANSFER_READ_BIT |")
            text = once(text, "vk::PIPELINE_STAGE_GRAPHICS_COMPUTE_TRANSFER |\n                                       (conditional_access ? VK_PIPELINE_STAGE_CONDITIONAL_RENDERING_BIT_EXT : 0),\n                                   0, write_barrier);", "vk::PIPELINE_STAGE_GRAPHICS_COMPUTE, 0, write_barrier);")
            assert git_blob(text.encode()) == current_sha, (
                "Query scan inverse did not recover exact N57 owner")
        assert git_blob(text.encode()) == current_sha, ("N57 maintained source drift", name)
        if name == "vk_texture_cache_cost.cpp":
            # N49's single vendor-owner addition, reversed without masking F07.
            text = once(text,
                '#include "video_core/renderer_vulkan/vk_texture_cache.h"\n'
                '#ifdef EDEN_NS2_VIEW_DIMENSION_GUARD\n'
                '#include "video_core/renderer_vulkan/ns2_view_type_guard.h"\n#endif',
                '#include "video_core/renderer_vulkan/vk_texture_cache.h"')
            start = '#ifdef EDEN_NS2_VIEW_DIMENSION_GUARD\n    // Keep physical 2D/3D dimensionality'
            end = '#endif\n    if (texture_type) {'
            assert text.count(start) == text.count(end) == 1, "N49 guard differs"
            i = text.index(start)
            j = text.index(end, i)
            text = text[:i] + '    if (texture_type) {' + text[j + len(end):]
            assert git_blob(text.encode()) == "46be65804131d8ffcc4951fc70d2cc6a449c2e85", "N49 touched unrelated PS5 GPU source"
            text = once(text, '#include "performance.h"\n#ifdef EDEN_NS2_ASTC_LAYER_DECODE\n#include <stdexcept>\n#endif',
                        '#include "performance.h"')
            text = once(text,
                "                                            VkFormat format, u32 base_layer = 0,\n"
                "                                            u32 layer_count = VK_REMAINING_ARRAY_LAYERS) {",
                "                                            VkFormat format) {")
            text = once(text,
                "            .baseArrayLayer = base_layer,\n            .layerCount = layer_count,",
                "            .baseArrayLayer = 0,\n            .layerCount = VK_REMAINING_ARRAY_LAYERS,")
            begin = "#ifdef EDEN_NS2_ASTC_LAYER_DECODE\nVkImageView Image::StorageImageLayerView("
            end = "#endif\n\nbool Image::IsRescaled() const noexcept {"
            assert text.count(begin) == text.count(end) == 1
            i, j = text.index(begin), text.index(end)
            text = text[:i] + "bool Image::IsRescaled() const noexcept {" + text[j + len(end):]
            begin = "#ifdef EDEN_NS2_ASTC_LAYER_DECODE\nvoid TextureCacheRuntime::AccelerateImageUploadLayers("
            end = "#endif\n\nvoid TextureCacheRuntime::TransitionImageLayout(Image& image) {"
            assert text.count(begin) == text.count(end) == 1
            i, j = text.index(begin), text.index(end)
            text = text[:i] + "void TextureCacheRuntime::TransitionImageLayout(Image& image) {" + text[j + len(end):]
        else:
            text = once(text,
                '#include "video_core/renderer_vulkan/vk_compute_pass.h"\n'
                '#ifdef EDEN_NS2_ASTC_LAYER_DECODE\n#include <stdexcept>\n'
                '#include "video_core/renderer_vulkan/ns2_astc_decode_preflight.h"\n#endif',
                '#include "video_core/renderer_vulkan/vk_compute_pass.h"')
            text = once(text,
                '#ifdef EDEN_NS2_ASTC_LAYER_DECODE\n'
                '#include "video_core/renderer_vulkan/ns2_astc_assemble_layers.inc"\n'
                '#endif\nconstexpr u32 BL3D_BINDING_INPUT_BUFFER  = 0;',
                'constexpr u32 BL3D_BINDING_INPUT_BUFFER  = 0;')
        assert git_blob(text.encode()) == previous_sha, ("N57 changed unrelated F07 native bytes", name)
        result[name] = text
    return result


def _strip_gated_owner(text: str, macro: str) -> str:
    """Remove one balanced #ifdef <macro> block from an in-memory legacy view."""
    lines = text.splitlines(keepends=True)
    out = []
    depth = 0
    target = re.compile(r'^\s*#if(?:def)?\s+' + re.escape(macro) + r'\b')
    opener = re.compile(r'^\s*#if(?:def|ndef)?\b')
    for line in lines:
        if depth == 0 and target.match(line):
            depth = 1
            continue
        if depth > 0:
            if opener.match(line):
                depth += 1
            elif re.match(r'^\s*#endif\b', line):
                depth -= 1
            continue
        out.append(line)
    assert depth == 0, ("unbalanced gated block", macro)
    return ''.join(out)


def normalized(root: Path) -> dict[str, str]:
    """Pin the current migrated canonical owners and expose legacy ungated views."""
    base = root / ASTC
    pins = {
        "vk_texture_cache.h": "ac0b5222e7af546f1e193f4813aabf04f0b425cf",
        "vk_compute_pass.h": "6f4760509c1465e2d01606487fe3f06c88878077",
        "ns2_astc_assemble_layers.inc": "4e426a33188057c384eed1e2257c103e358e8396",
    }
    for name, expected in pins.items():
        text = (base / name).read_text()
        assert git_blob(text.encode()) == expected, ("N57/N73 auxiliary owner drift", name)
    result = {}
    for name, current, legacy_pin in (
        ("vk_texture_cache_cost.cpp", "bd0afaafb40afcb0030b8800e1187050cd0878d2",
         "465a60e11a50d9e49703cafe43c5cb07bd7765c8"),
        ("vk_compute_pass_cost.cpp", "f5833ef1aa85afacb90b1dd4d32b16d570846635",
         "74b8b57d006ee54111a76efd6efcb578371d12c9"),
    ):
        text = (root / OWNER / name).read_text()
        assert git_blob(text.encode()) == current, ("N57 maintained source drift", name)
        if name == "vk_texture_cache_cost.cpp":
            assert text.count("EDEN_NS2_VIEW_DIMENSION_GUARD") == 2
            text = _strip_gated_owner(text, "EDEN_NS2_VIEW_DIMENSION_GUARD")
            assert text.count("EDEN_NS2_SPARSE_CACHE_PROBE") == 2
            text = _strip_gated_owner(text, "EDEN_NS2_SPARSE_CACHE_PROBE")
        assert text.count("EDEN_NS2_ASTC_LAYER_DECODE") == (3 if name == "vk_texture_cache_cost.cpp" else 2)
        text = _strip_gated_owner(text, "EDEN_NS2_ASTC_LAYER_DECODE")
        assert "EDEN_NS2_VIEW_DIMENSION_GUARD" not in text
        assert "EDEN_NS2_ASTC_LAYER_DECODE" not in text
        assert git_blob(text.encode()) == legacy_pin, ("N57 legacy owner view drift", name)
        result[name] = text
    return result
