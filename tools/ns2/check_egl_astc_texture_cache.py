#!/usr/bin/env python3
"""N60: exact vendor-owned ASTC cache bridge parity; no native header generator."""
from pathlib import Path
import hashlib
import subprocess
from native_astc_vendor_parity import reverse_r23_checked_astc, strip_post_r23_active_image_pages

ROOT = Path(__file__).resolve().parents[2]
PIN = ROOT / "vendor/sources/eden/src/video_core/texture_cache"
ACTIVE = ROOT / "vendor/encore-active/eden/src/video_core/texture_cache"
OWNER = ROOT / "vendor/encore-active/eden/src/video_core/texture_cache"
CMAKE = (ROOT / "headless/CMakeLists.txt").read_text()

def once(src, old, new):
    assert src.count(old) == 1, ("N60 source owner changed", old[:75])
    return src.replace(old, new)

# Pinned upstream image_base plus the two reviewed NS2 deltas: the canonical
# saturating u64 size fields (#3267) and the ASTC dirty-layer tracker.
image = once((PIN / "image_base.h").read_text(),
    '#include "video_core/texture_cache/image_info.h"',
    '''#include "video_core/texture_cache/image_info.h"
#ifdef EDEN_NS2_ASTC_CACHE_BRIDGE
#include <optional>
#include "video_core/texture_cache/ns2_astc_layer_plan.h"
#endif''')
image = once(image,
    "    u32 guest_size_bytes = 0;\n    u32 unswizzled_size_bytes = 0;\n    u32 converted_size_bytes = 0;",
    "    u64 guest_size_bytes = 0;\n    u64 unswizzled_size_bytes = 0;\n    u64 converted_size_bytes = 0;")
image = once(image,
    "    std::array<u32, MAX_MIP_LEVELS> mip_level_offsets{};",
    "    std::array<u64, MAX_MIP_LEVELS> mip_level_offsets{};")
image = once(image,
    "    boost::container::small_vector<u32, 16> slice_offsets;",
    "    boost::container::small_vector<u64, 16> slice_offsets;")
image = once(image, "    u64 guest_size_bytes = 0;",
    '''    u64 guest_size_bytes = 0;
#ifdef EDEN_NS2_ASTC_CACHE_BRIDGE
    // A real cached image tracks guest dirty layers, not a per-title override.
    std::optional<Eden::NS2::Eglantine::AstcDirtyLayerPlanner> ns2_astc_dirty;
#endif''')
assert (OWNER / "image_base.h").read_text() == image, "N60 ImageBase owner/parity drift"

# The canonical layout owns the former ASTC, NS2 runtime and Vulkan variants in
# one selected header. Pin its exact reviewed bytes and assert the gated
# declarations remain present instead of comparing it to another checkout.
VULKAN = ROOT / "vendor/encore-active/eden/src/video_core/texture_cache"
gate = "#ifdef PS5_NATIVE"
astc_declarations = '''#ifdef EDEN_NS2_ASTC_CACHE_BRIDGE
    bool Ns2AstcEligible(const ImageBase&) const noexcept;
    bool Ns2UploadDirtyLayers(Image&);
#endif

    struct PendingUnswizzle {'''
assert (ACTIVE / "texture_cache_base.h").read_text().count(astc_declarations) == 1, (
    "N60 ASTC declaration drift")

def native_block(text: str, following: str) -> str:
    # The shared PS5 compilation guard also surrounds unrelated code; only
    # the exact QMD image-view/sampler declaration or implementation block
    # may be stripped for legacy NS1 ASTC source parity.
    signature = ("    // An already authenticated native TIC/TSC record" if
                 "Fill image_view_ids" in following else
                 "// NS2 and NS1 use one TextureCache channel map")
    start = gate + "\n" + signature
    assert text.count(start) == 1, "N60 native ABI gate drift"
    tail = text.split(start, 1)[1]
    assert tail.count(following) == 1, "N60 native ABI footer drift"
    result = start + tail.split(following, 1)[0]
    assert result.endswith("#endif\n"), "N60 native ABI block not closed"
    return result

base_owned = (OWNER / "texture_cache_base.h").read_text()
base_owned_sha = subprocess.check_output([
    "git", "hash-object", str(OWNER / "texture_cache_base.h")
], text=True).strip()
# Reviewed canonical owner: merged NS1/NS2 cache ABI, ASTC declarations,
# draw-time handle texture admission (ReadImageTableEntry) and clear state.
assert base_owned_sha == "a0c3ceb6430a10916a1e5530da2ec74a2b8adfc9", (
    "N60/0078 CacheBase selected source owner drift", base_owned_sha
)
base_footer = "\n    /// Fill image_view_ids"
base_native = native_block(base_owned, base_footer)
assert base_native == native_block(
    (VULKAN / "texture_cache_base.h").read_text(), base_footer
), "N60 ASTC native declaration ABI diverged from shared Vulkan owner"
assert base_native.count("    // An already authenticated native TIC/TSC record") == 1
assert base_native.count("    [[nodiscard]] ImageViewId AcquireNativeImageView(") == 1
assert base_native.count("    [[nodiscard]] std::shared_ptr<u8> PinNativeSampler(SamplerId id);") == 1
owner_marker = """// Host ABI witness: when the ASTC profile is selected, the active
// TextureCache header must be THIS maintained variant, not Vulkan's
// similarly named cache base or the historical Eden owner.
#if defined(EDEN_NS2_ASTC_CACHE_BRIDGE)
#define EDEN_NS2_ASTC_TEXTURE_CACHE_OWNER_SELECTED 1
#endif

"""
assert base_owned.count(owner_marker) == 1, "N60 ASTC owner provenance drift"
assert base_owned.count("#include <memory>\n") == 1
clear_flag = """    /// True only while UpdateRenderTargets(true) binds a clear target; JoinImages
    /// uses it to skip an initial upload that a proven full clear overwrites.
    bool clearing_render_targets = false;
"""
assert base_owned.count(clear_flag) == 1, "N60/0078 clear-state declaration drift"
assert base_owned.count(
    "    /// Read a live synchronized image table entry without changing the view-change latch\n"
    "    [[nodiscard]] std::optional<TICEntry> ReadImageTableEntry(u32 index, bool compute);\n"
) == 1, "N60/0078 draw-time texture table reader declaration drift"
legacy_base = base_owned.replace(astc_declarations, "    struct PendingUnswizzle {", 1)
prepare_recreate_decl = (
    "    /// Prepare a view and rebuild it on the rescaled image if preparing retired it\n"
    "    [[nodiscard]] ImageViewId PrepareOrRecreateImageView(const TICEntry& descriptor,\n"
    "                                                        ImageViewId image_view_id);\n\n"
)
for removed in (owner_marker, clear_flag, "#include <memory>\n",
                prepare_recreate_decl, "\n" + base_native):
    assert legacy_base.count(removed) == 1, "N60 legacy base reversal drift"
    legacy_base = legacy_base.replace(removed, "", 1)
legacy_base_sha = hashlib.sha1(
    b"blob " + str(len(legacy_base.encode())).encode() + b"\0" + legacy_base.encode()
).hexdigest()
assert legacy_base_sha == "d2103ef85222147addc32eed659bc00a42b21530", (
    "N60 legacy base owner parity drift", legacy_base_sha
)

tex = (OWNER / "texture_cache.h").read_text()
impl_footer = "\ntemplate <class P>\nImageViewId TextureCache<P>::VisitImageView"
impl_native = native_block(tex, impl_footer)
assert impl_native == native_block(
    (VULKAN / "texture_cache.h").read_text(), impl_footer
), "N60 ASTC native implementation ABI diverged from shared Vulkan owner"
# The pre-F07 N60/R4 oracle is immutable. Only run historical byte
# reconstruction for the original reviewed source. The new PS5 source is a
# fully byte-sealed successor with the previous shadow F07 methods restored.
owner_full_sha = subprocess.check_output(
    ["git", "hash-object", str(OWNER / "texture_cache.h")], text=True
).strip()
assert owner_full_sha in {"744bf30e1421dcce212146f7e26e9d90558676a8", "0d99f9a861c645562519f71d62f4f49bfedd8101", "859a9e46fb63a97fee82c8ea6b1566317264f98f", "c7cb95ecaf388b925fc29582499bbd4b54a77f75", "b09d417956f2e2998079d85fd7f510ce53274aa0", "c8d6ba7d304b5cf32bc60853401699cb410d16ff"}, (
    "N60/R4 selected TextureCache owner drift", owner_full_sha)
if owner_full_sha == "744bf30e1421dcce212146f7e26e9d90558676a8":
    legacy_tex = reverse_r23_checked_astc(
        ROOT, "texture_cache.h", strip_post_r23_active_image_pages(tex)
    ).replace(impl_native + "\n", "", 1)
    legacy_sha = subprocess.run(
        ["git", "hash-object", "--stdin"], input=legacy_tex,
        text=True, check=True, capture_output=True
    ).stdout.strip()
    # The original N60 baseline was fc3125dc... before R4's independently
    # reviewed native volume-copy path. Require the exact integrated R4 owner and
    # its guarded source, rather than treating R4 as a source-parity regression.
    owner_full_sha = subprocess.check_output([
        "git", "hash-object", str(OWNER / "texture_cache.h")
    ], text=True).strip()
    assert owner_full_sha == "744bf30e1421dcce212146f7e26e9d90558676a8", (
        "N60/R4 ASTC selected source owner drift", owner_full_sha
    )
    assert legacy_sha == "77f6051ea65933df920669ad61499f5847ad7516", (
        "N60/R4 normalized selected ASTC implementation changed", legacy_sha
    )
else:
    shadow = (VULKAN / "texture_cache.h").read_text()
    for signature in (
        "void TextureCache<P>::QueueAsyncUnswizzle(",
        "void TextureCache<P>::TickAsyncDecode()",
        "TextureCache<P>::TryFindFramebufferImageView(",
    ):
        def selected_method(body):
            return body.split(signature, 1)[1].split("\n}\n", 1)[0]
        assert selected_method(tex) == selected_method(shadow), (
            "selected F07 method does not match reviewed shadow owner", signature)
    if owner_full_sha in {"859a9e46fb63a97fee82c8ea6b1566317264f98f", "c7cb95ecaf388b925fc29582499bbd4b54a77f75"}:
        signature = "void TextureCache<P>::TickAsyncUnswizzle()"
        assert selected_method(tex) == selected_method(shadow), (
            "selected PS5 BCn 3D F07 safety diverged from tested Vulkan owner")
    if owner_full_sha == "c7cb95ecaf388b925fc29582499bbd4b54a77f75":
        queue_signature = "void TextureCache<P>::QueueAsyncDecode("
        selected_queue = tex.split(queue_signature, 1)[1].split("\n}\n", 1)[0]
        shadow_queue = shadow.split(queue_signature, 1)[1].split("\n}\n", 1)[0]
        alloc_marker = "Common::ScratchBuffer<u8> local_unswizzle_data_buffer;"
        assert alloc_marker in selected_queue and alloc_marker in shadow_queue
        assert "local_unswizzle_data_buffer.resize_destructive(image.unswizzled_size_bytes);" in selected_queue
    for marker in (
        "bool upload_completed = false;",
        "if (!upload_completed)",
        "if (True(image.flags & ImageFlagBits::IsDecoding))",
        "if (!staging.buffer || staging.mapped_span.size_bytes() < upload_size)",
        "catch (const std::bad_alloc&)",
    ):
        assert marker in tex, ("selected F07 upload rollback missing", marker)
assert tex.count("#if defined(PS5_NATIVE) && defined(EDEN_NS2_VOLUME_COPY)") == 2
assert tex.count("copy_native_volume_slice") == 2
assert "registry.IsGraphicsCurrent(maxwell3d, *ticket)" in tex
assert "if (copy_native_volume_slice()) {\n        return true;" in tex
bridge_sha = subprocess.check_output([
    "git", "hash-object", str(OWNER / "ns2_astc_texture_cache_bridge.inc")
], text=True).strip()
# Reviewed partial-cache successor (vendor receipt _ASTC_PARTIAL_20261207).
assert bridge_sha == "97be692a30792308b600c29383314d4038d03235", (
    "N60 ASTC bridge owner bytes changed", bridge_sha
)
bridge = (OWNER / "ns2_astc_texture_cache_bridge.inc").read_text()
upstream = (ACTIVE / "texture_cache.h").read_text()
needle = "runtime.AccelerateImageUpload(image, staging, FixSmallVectorADL(uploads), 0, 0);"
assert upstream.count(needle) == tex.count(needle) == 1, "full ASTC upload fallback lost"
assert upstream.count("UploadImageContents(image, staging);") == tex.count(
    "UploadImageContents(image, staging);"), "full image upload call count changed"
for marker in ("#ifdef EDEN_NS2_ASTC_CACHE_BRIDGE",
               "ns2_astc_dirty->MarkWrite(cpu_addr, size)",
               "image.ns2_astc_dirty.reset()",
               "if (Ns2UploadDirtyLayers(image))",
               '#include "video_core/texture_cache/ns2_astc_texture_cache_bridge.inc"'):
    assert marker in tex, ("N60 integration owner contract missing", marker)
for marker in ("Ns2AstcEligible(", "Ns2UploadDirtyLayers(",
               "UploadAstcDirtyLayerBatches(", "runtime.AccelerateImageUploadLayers(",
               "runtime.Finish();", "staging.reset();"):
    assert marker in bridge, ("N60 method owner contract missing", marker)
assert bridge.index("runtime.AccelerateImageUploadLayers(") < bridge.index(
    "runtime.Finish();") < bridge.index("staging.reset();"), "unsafe GPU staging lifetime"

assert "EDEN_NS2_ASTC_CACHE_BRIDGE=1" in CMAKE
assert "target_compile_definitions(core PUBLIC EDEN_NS2_ASTC_CACHE_BRIDGE=1)" in CMAKE
assert "target_compile_definitions(video_core PUBLIC EDEN_NS2_ASTC_CACHE_BRIDGE=1)" in CMAKE
assert "option(EDEN_NS2_ASTC_TEXTURE_CACHE_BRIDGE_EXPERIMENTAL" not in CMAKE
assert "# N60: one shared PS5 Vulkan texture-cache/ImageBase ABI" in CMAKE
assert "if(PS5_NATIVE AND EDEN_PS5_VULKAN)" in CMAKE
assert "prepare_egl_astc_texture_cache.py" not in CMAKE
assert "ns2-astc-cache/include" not in CMAKE
assert "EDEN_NS2_ASTC_SCRATCH_TRIM=1" in CMAKE
print("N60_VENDOR_ASTC_CACHE_OWNER_GPU_STAGING_LIFETIME_AND_FULL_FALLBACK_PASS")
