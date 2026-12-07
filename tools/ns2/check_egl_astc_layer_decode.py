#!/usr/bin/env python3
"""N57: verify exact vendor Vulkan ASTC source and run fail-closed preflight."""
from pathlib import Path
import subprocess
import tempfile
from native_astc_vendor_parity import normalized

ROOT = Path(__file__).resolve().parents[2]
CMAKE = (ROOT / "headless/CMakeLists.txt").read_text()
BASE = ROOT / "vendor/encore-active/eden/src/video_core/renderer_vulkan"
SHARED = ROOT / "vendor/encore-active/eden/src"
assert 'option(EDEN_NS2_ASTC_LAYER_DECODE_EXPERIMENTAL' not in CMAKE
assert '# N57: shared PS5 Vulkan ASTC layer decode' in CMAKE
assert 'if(PS5_NATIVE AND EDEN_PS5_VULKAN)' in CMAKE
assert 'EDEN_NS2_ASTC_LAYER_DECODE=1' in CMAKE
assert 'prepare_egl_astc_layer_decode.py' not in CMAKE
assert 'ns2-astc-layer' not in CMAKE
assert 'vk_compute_pass_cost.cpp' in CMAKE
assert 'vk_texture_cache_cost.cpp' in CMAKE
assert 'target_include_directories(video_core BEFORE PUBLIC' in CMAKE
assert 'GetSparseImageMemoryRequirements' not in (BASE / "vk_compute_pass.h").read_text()
old_owners = normalized(ROOT)
assert len(old_owners) == 2
for name in ("vk_texture_cache_cost.cpp", "vk_compute_pass_cost.cpp"):
    assert "EDEN_NS2_ASTC_LAYER_DECODE" not in old_owners[name]

cache_h = (BASE / "vk_texture_cache.h").read_text()
compute_h = (BASE / "vk_compute_pass.h").read_text()
assert "StorageImageLayerView(s32 level, u32 layer)" in cache_h
assert "std::vector<vk::ImageView> storage_layer_views;" in cache_h
assert "IsInitializedForLayerUpload()" in cache_h
assert "AssembleLayers(Image& image" in compute_h
assert "#ifdef EDEN_NS2_ASTC_LAYER_DECODE" in compute_h
# Compile the actual cache accounting helper, not a second implementation.
# The small format and allocation doubles isolate selection and 64-bit arithmetic;
# they do not qualify VMA, driver allocation, fences or integrated GPU execution.
cache_source = (SHARED / "video_core/texture_cache/texture_cache.h").read_text()
wrapper_source = (SHARED / "video_core/vulkan_common/vulkan_wrapper.cpp").read_text()
assert "return original_image.AllocationSize();" in cache_h
assert "vmaGetAllocationInfo(allocator, allocation, &info);" in wrapper_source
assert "if (!handle || !allocator || !allocation)" in wrapper_source
assert cache_source.count("UnscaledImageMemoryBytes(") == 4
assert "total_used_memory += UnscaledImageMemoryBytes(slot_images[image_id]);" in cache_source
assert "const u64 reclaimed_bytes = UnscaledImageMemoryBytes(slot_images[image_id]);" in cache_source
assert "const u64 reclaimed = UnscaledImageMemoryBytes(image);" in cache_source
begin = "template <typename Image>\n[[nodiscard]] u64 UnscaledImageMemoryBytes"
start = cache_source.index(begin)
end = cache_source.index("\n}\n", start) + 2
allocation_fixture = r"""
#include <algorithm>
#include <cassert>
#include <cstdint>
using u64 = std::uint64_t;
using u32 = std::uint32_t;
enum class ImageFlagBits : u32 { None=0, AcceleratedUpload=1, Converted=2 };
constexpr ImageFlagBits operator|(ImageFlagBits a, ImageFlagBits b) {
    return static_cast<ImageFlagBits>(static_cast<u32>(a) | static_cast<u32>(b));
}
constexpr ImageFlagBits operator&(ImageFlagBits a, ImageFlagBits b) {
    return static_cast<ImageFlagBits>(static_cast<u32>(a) & static_cast<u32>(b));
}
constexpr bool True(ImageFlagBits a) { return a != ImageFlagBits::None; }
enum class Format { Astc, Other };
constexpr bool IsPixelFormatASTC(Format f) { return f == Format::Astc; }
constexpr u64 TranscodedAstcSize(u64 n, Format) { return n * 2; }
namespace Common {
constexpr u64 AlignUp(u64 n, u64 alignment) {
    return (n + alignment - 1) / alignment * alignment;
}
}
struct GuestImage {
    struct Info { Format format = Format::Astc; } info;
    ImageFlagBits flags = ImageFlagBits::None;
    u32 guest_size_bytes = 1000;
    u32 unswizzled_size_bytes = 1500;
};
struct DenseImage : GuestImage {
    u64 allocation = 0;
    [[nodiscard]] u64 OriginalAllocationSize() const noexcept { return allocation; }
};
""" + cache_source[start:end] + r"""
int main() {
    DenseImage image{};
    image.allocation = (u64{1} << 32) + 17;
    image.flags = ImageFlagBits::Converted;
    assert(UnscaledImageMemoryBytes(image) == image.allocation);
    image.flags = ImageFlagBits::AcceleratedUpload;
    assert(UnscaledImageMemoryBytes(image) == image.allocation);
    image.flags = ImageFlagBits::AcceleratedUpload | ImageFlagBits::Converted;
    assert(UnscaledImageMemoryBytes(image) == image.allocation);
    image.flags = ImageFlagBits::None;
    assert(UnscaledImageMemoryBytes(image) == 2048);
    image.flags = ImageFlagBits::Converted;
    image.info.format = Format::Other;
    assert(UnscaledImageMemoryBytes(image) == 3072);
    image.info.format = Format::Astc;
    image.allocation = 0;
    assert(UnscaledImageMemoryBytes(image) == 3072);
    GuestImage other_backend{};
    other_backend.flags = ImageFlagBits::Converted;
    assert(UnscaledImageMemoryBytes(other_backend) == 3072);
    other_backend.flags = ImageFlagBits::None;
    assert(UnscaledImageMemoryBytes(other_backend) == 2048);
}
"""

with tempfile.TemporaryDirectory(prefix="n57-vendor-astc-") as t:
    out = Path(t)
    for cxx in ("clang++", "g++"):
        exe = out / ("n57-" + cxx.replace("+", "p"))
        subprocess.run([cxx, "-std=c++20", "-O2", "-Wall", "-Wextra", "-Werror",
                        "-fsanitize=undefined", "-fno-sanitize-recover=all",
                        "-I", str(SHARED),
                        str(ROOT / "tools/ns2/test_egl_astc_decode_contract.cpp"),
                        "-o", str(exe)], check=True)
        subprocess.run([str(exe)], check=True)
        fixture = out / "allocation_contract.cpp"
        fixture.write_text(allocation_fixture)
        alloc_exe = out / ("allocation-" + cxx.replace("+", "p"))
        subprocess.run([cxx, "-std=c++20", "-O2", "-Wall", "-Wextra", "-Werror",
                        "-fsanitize=undefined", "-fno-sanitize-recover=all",
                        str(fixture), "-o", str(alloc_exe)], check=True)
        subprocess.run([str(alloc_exe)], check=True)
print("N57_NATIVE_VENDOR_ASTC_LAYER_OWNER_AND_HOST_CONTRACT_PASS")
