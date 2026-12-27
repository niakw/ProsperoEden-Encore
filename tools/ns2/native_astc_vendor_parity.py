#!/usr/bin/env python3
"""Strict N57 vendor Vulkan parity: current owners plus exact legacy views.

The N57 additions exist only in versioned vendor C++ plus the one small
ASTC assemble include. No executable code generator or replacement TU is used.
"""
from pathlib import Path
import json
import re

OWNER = Path("vendor/encore-active/eden/src/video_core/renderer_vulkan")
ASTC = Path("vendor/encore-active/eden/src/video_core/renderer_vulkan")


def git_blob(data: bytes) -> str:
    import hashlib
    return hashlib.sha1(b"blob " + str(len(data)).encode() + b"\0" + data).hexdigest()


def once(text: str, old: str, new: str) -> str:
    assert text.count(old) == 1, ("N57 vendor source drift", old[:90])
    return text.replace(old, new)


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
    """Pin current canonical owners and expose guarded legacy archive views."""
    base = root / ASTC
    auxiliary_pins = {
        "vk_texture_cache.h": "ac0b5222e7af546f1e193f4813aabf04f0b425cf",
        "vk_compute_pass.h": "6f4760509c1465e2d01606487fe3f06c88878077",
        "ns2_astc_assemble_layers.inc": "4e426a33188057c384eed1e2257c103e358e8396",
    }
    auxiliary = {}
    for name, expected in auxiliary_pins.items():
        text = (base / name).read_text()
        assert git_blob(text.encode()) == expected, ("N57/N73 auxiliary owner drift", name)
        auxiliary[name] = text

    cache_header = auxiliary["vk_texture_cache.h"]
    for token in (
        "StorageImageLayerView(s32 level, u32 layer)",
        "std::vector<vk::ImageView> storage_layer_views;",
        "IsInitializedForLayerUpload()",
    ):
        assert token in cache_header, ("N57 cache header contract drift", token)
    assert cache_header.count("#ifdef EDEN_NS2_SPARSE_CACHE_PROBE") == 1
    assert cache_header.count("#ifdef EDEN_NS2_ASTC_LAYER_DECODE") == 3

    compute_header = auxiliary["vk_compute_pass.h"]
    assert "AssembleLayers(Image& image" in compute_header
    assert "GetSparseImageMemoryRequirements" not in compute_header
    assert compute_header.count("#ifdef EDEN_NS2_ASTC_LAYER_DECODE") == 1

    assemble = auxiliary["ns2_astc_assemble_layers.inc"]
    for token in (
        "void ASTCDecoderPass::AssembleLayers(",
        "image.IsInitializedForLayerUpload()",
        "PreflightAstcLayerDecode(",
        "image.StorageImageLayerView(",
        "cmdbuf.Dispatch(dx, dy, 1);",
        "scheduler.Flush();",
    ):
        assert token in assemble, ("N57 ASTC assemble contract drift", token)
    assert "image.host_level_offset" not in assemble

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
            assert text.count("EDEN_NS2_SPARSE_CACHE_PROBE") == 2
            assert text.count("EDEN_NS2_ASTC_LAYER_DECODE") == 3
            for token in (
                "#include \"video_core/renderer_vulkan/ns2_view_type_guard.h\"",
                "Eden::NS2::Vulkan::CrossDimensionView(view_type, ImageViewType(*texture_type),",
                "ProbeSparseImage(",
                "memory_allocator.CreateSparseImage(image_ci)",
                "GetSparseImageMemoryRequirements(**candidate)",
                "Image::StorageImageLayerView(s32 level, u32 layer)",
                "AccelerateImageUploadLayers(",
                "astc_decoder_pass->AssembleLayers(image, map, swizzles, layers, native_tiling);",
            ):
                assert token in text, ("N57 texture cost contract drift", token)
            text = _strip_gated_owner(text, "EDEN_NS2_VIEW_DIMENSION_GUARD")
            text = _strip_gated_owner(text, "EDEN_NS2_SPARSE_CACHE_PROBE")
        else:
            assert text.count("EDEN_NS2_ASTC_LAYER_DECODE") == 2
            for token in (
                "#include \"video_core/renderer_vulkan/ns2_astc_decode_preflight.h\"",
                "#include \"video_core/renderer_vulkan/ns2_astc_assemble_layers.inc\"",
            ):
                assert token in text, ("N57 compute cost contract drift", token)
            assert text.index("ns2_astc_decode_preflight.h") < text.index(
                "ns2_astc_assemble_layers.inc")
        text = _strip_gated_owner(text, "EDEN_NS2_ASTC_LAYER_DECODE")
        for macro in ("EDEN_NS2_VIEW_DIMENSION_GUARD", "EDEN_NS2_SPARSE_CACHE_PROBE",
                      "EDEN_NS2_ASTC_LAYER_DECODE"):
            assert macro not in text, ("N57 legacy view retained guarded block", name, macro)
        assert git_blob(text.encode()) == legacy_pin, ("N57 legacy owner view drift", name)
        result[name] = text
    return result
