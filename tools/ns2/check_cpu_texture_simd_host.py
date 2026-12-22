#!/usr/bin/env python3
"""P1.4: execute the vendored SSE4.1 ASTC decode and BC1/BC3 compression paths.

Lichii #3722 adds a scalar-equivalent SSE4.1 ASTC LDR block decoder; Lichii
#3723 adds scalar-equivalent SSE4.1 BC1/BC3 block compressors. The fixtures use
the upstream golden hashes and stb_dxt byte comparison, compiled once with
SSE4.1 enabled and once with the scalar fallback. They compile the real active
vendor sources against a tiny worker/boost shim; no PS5 build, Vulkan run or
console result is claimed.
"""
from pathlib import Path
import os
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[2]
VROOT = ROOT / "vendor"
if not (VROOT / "encore-active").exists():
    VROOT = ROOT.parent / "vendor"
SRC = VROOT / "encore-active/eden/src"
EXTERNALS = VROOT / "encore-active/eden/externals"

astc = (SRC / "video_core/textures/astc.cpp").read_text()
bcn = (SRC / "video_core/textures/bcn.cpp").read_text()

assert "if defined(ARCHITECTURE_x86_64) &&" in astc
assert "(defined(__SSE4_1__) || (defined(_MSC_VER) && !defined(__clang__)))" in astc
assert "#define ASTC_SSE41 1" in astc
assert '#include "common/cpu_features.h"' in astc
assert "namespace FastLDR {" in astc
assert "if (Common::g_cpu_caps.sse4_1 && FastLDR::Decode(in, bw, bh, out)) {" in astc
assert "static void DecompressBlockFast(std::span<const u8, 16> in, u32 bw, u32 bh," in astc
assert "DecompressBlock(in, bw, bh, out);" in astc
assert "DecompressBlockFast(blockPtr, block_width, block_height, uncompData);" in astc
assert "if defined(ARCHITECTURE_x86_64) &&" in bcn
assert "(defined(__SSE4_1__) || (defined(_MSC_VER) && !defined(__clang__)))" in bcn
assert "#define BCN_SSE41 1" in bcn
assert '#include "common/cpu_features.h"' in bcn
assert "namespace FastBC {" in bcn
assert "if (Common::g_cpu_caps.sse4_1 && width - x >= 4 && height - y >= 4) {" in bcn
assert "if (FastBC::Compress<ThresholdAlpha>(block_output, &data[coord]," in bcn
assert "if (smallest < 128) {" in bcn
assert "stb_compress_bc1_block(block_output, block_input, any_alpha," in bcn
assert "stb_compress_bc3_block(block_output, block_input, STB_DXT_NORMAL);" in bcn
assert "static void CompressColor" in bcn and "static void CompressAlpha" in bcn

for rel in ("video_core/textures/astc.cpp", "video_core/textures/bcn.cpp"):
    assert rel in (ROOT / "tools/check-ns2-vendor-p0p1-fixes-host.py").read_text()

fixture = r"""#include <algorithm>
#include <array>
#include <cassert>
#include <cstdio>
#include <cstring>
#include <random>
#include <vector>

#include <stb_dxt.h>

#include "common/common_types.h"
#include "common/cpu_features.h"
#include "common/div_ceil.h"
#include "video_core/textures/astc.h"
#include "video_core/textures/bcn.h"
#include "video_core/textures/workers.h"

namespace Common {
const CPUCaps g_cpu_caps = [] {
    CPUCaps caps{};
    caps.sse4_1 = true;
    return caps;
}();
}
namespace Tegra::Texture {
Common::ThreadWorker& GetThreadWorkers() {
    static Common::ThreadWorker worker;
    return worker;
}
}

namespace {
std::array<u8, 64> MakeBlock(std::mt19937& rng, u32 kind) {
    std::array<u8, 64> pixels;
    const u32 first = static_cast<u32>(rng());
    const u32 second = static_cast<u32>(rng());
    for (u32 i = 0; i < 16; ++i) {
        const u32 noise = static_cast<u32>(rng());
        for (u32 c = 0; c < 4; ++c) {
            const u32 a = (first >> (8 * c)) & 0xFF;
            const u32 b = (second >> (8 * c)) & 0xFF;
            const u32 n = (noise >> (8 * c)) & 0xFF;
            u32 value = n;
            switch (kind) {
            case 1: value = a; break;
            case 2: value = (noise & 1) != 0 ? a : b; break;
            case 3: value = (a * (15 - i) + b * i) / 15; break;
            case 4: value = (std::min)(a + n % 4, 255U); break;
            case 5: value = (n & 1) != 0 ? 255 : 0; break;
            default: break;
            }
            pixels[i * 4 + c] = static_cast<u8>(value);
        }
        if ((first & 0x10000) != 0) pixels[i * 4 + 3] = 255;
    }
    return pixels;
}
std::vector<u8> Expected(const std::vector<u8>& image, u32 width, u32 height, u32 depth, bool bc1) {
    const size_t bytes = bc1 ? 8 : 16;
    std::vector<u8> output(size_t{Common::DivCeil(width, 4U)} * Common::DivCeil(height, 4U) * depth * bytes);
    u8* dest = output.data();
    for (u32 z = 0; z < depth; ++z) {
        for (u32 y = 0; y < height; y += 4) {
            for (u32 x = 0; x < width; x += 4, dest += bytes) {
                std::array<u8, 64> block{};
                bool any_alpha = false;
                for (u32 j = 0; j < (std::min)(4U, height - y); ++j) {
                    for (u32 i = 0; i < (std::min)(4U, width - x); ++i) {
                        const u8* const pixel = &image[((size_t{z} * height + y + j) * width + x + i) * 4];
                        if (bc1 && pixel[3] < 128) { any_alpha = true; continue; }
                        std::memcpy(&block[(j * 4 + i) * 4], pixel, 4);
                        if (bc1) block[(j * 4 + i) * 4 + 3] = 255;
                    }
                }
                if (bc1) stb_compress_bc1_block(dest, block.data(), any_alpha, STB_DXT_NORMAL);
                else stb_compress_bc3_block(dest, block.data(), STB_DXT_NORMAL);
            }
        }
    }
    return output;
}
u64 Fnv1a(const std::vector<u8>& bytes, u64 seed) {
    u64 hash = seed;
    for (u8 b : bytes) { hash ^= b; hash *= 0x100000001b3ULL; }
    return hash;
}
u64 BlockModesHash(u32 block_width, u32 block_height) {
    std::mt19937_64 rng(0x4D4F444500ULL + block_width * 16 + block_height);
    std::vector<u8> blocks(2048 * 16 * 16);
    for (size_t i = 0; i < blocks.size() / 16; ++i) {
        u64 low = (rng() & ~u64{0x7FF}) | (i % 2048);
        if (i / 2048 % 2 != 0) low &= ~u64{0x1800};
        const u64 high = rng();
        for (size_t byte = 0; byte < 8; ++byte) {
            blocks[i * 16 + byte] = static_cast<u8>(low >> (byte * 8));
            blocks[i * 16 + 8 + byte] = static_cast<u8>(high >> (byte * 8));
        }
    }
    const u32 width = 128 * block_width - 1;
    const u32 height = 128 * block_height - 3;
    std::vector<u8> output(size_t{width} * height * 2 * 4);
    Tegra::Texture::ASTC::Decompress(blocks, width, height, 2, block_width, block_height, output);
    return Fnv1a(output, 14695981039346656037ULL);
}
} // namespace

int main() {
    struct ExpectedMode { u32 width, height; u64 hash; };
    const ExpectedMode expected[] = {
        {4, 4, 0xb95bb3f90da5d68fULL},   {5, 4, 0xacee9d96001720f1ULL},
        {5, 5, 0x456bd9211355cfb3ULL},   {6, 5, 0x6cdac5690d3f07f6ULL},
        {6, 6, 0xc3bbe3b8eb5a149bULL},   {8, 5, 0xaeda27c36c3bd00bULL},
        {8, 6, 0xd13b449c9841101aULL},   {8, 8, 0x7b4f4900794245b6ULL},
        {10, 5, 0x1c05ff168472dc65ULL},  {10, 6, 0xaabd6e4e611ba19cULL},
        {10, 8, 0xe580646474cfa4adULL},  {10, 10, 0x121d6b447a869517ULL},
        {12, 10, 0xfd66c3afb32a5ea1ULL}, {12, 12, 0x2b278083767aee72ULL},
    };
    for (const auto& e : expected) {
        const u64 h = BlockModesHash(e.width, e.height);
        if (h != e.hash) {
            std::fprintf(stderr, "ASTC mismatch %ux%u got=%016llx want=%016llx\n", e.width, e.height,
                         static_cast<unsigned long long>(h), static_cast<unsigned long long>(e.hash));
            return 1;
        }
    }
    std::puts("ASTC_SIMD_GOLDEN_PASS 14");
    std::mt19937 rng{1};
    const std::array<std::array<u32, 3>, 6> sizes{
        {{256, 256, 1}, {253, 126, 3}, {4, 4, 1}, {3, 3, 2}, {1, 9, 1}, {130, 5, 1}}};
    for (const auto& [width, height, depth] : sizes) {
        std::vector<u8> image(size_t{width} * height * depth * 4);
        for (u32 z = 0; z < depth; ++z) {
            for (u32 y = 0; y < height; y += 4) {
                for (u32 x = 0; x < width; x += 4) {
                    const std::array<u8, 64> block = MakeBlock(rng, (x / 4 + y / 4) % 6);
                    for (u32 j = 0; j < (std::min)(4U, height - y); ++j) {
                        std::memcpy(&image[((size_t{z} * height + y + j) * width + x) * 4],
                                    &block[j * 16], (std::min)(4U, width - x) * 4);
                    }
                }
            }
        }
        std::vector<u8> exp = Expected(image, width, height, depth, true);
        std::vector<u8> out(exp.size(), 0);
        Tegra::Texture::BCN::CompressBC1(image, width, height, depth, out);
        if (out != exp) { std::fprintf(stderr, "BC1 mismatch %ux%ux%u\n", width, height, depth); return 1; }
        exp = Expected(image, width, height, depth, false);
        out.assign(exp.size(), u8{0});
        Tegra::Texture::BCN::CompressBC3(image, width, height, depth, out);
        if (out != exp) { std::fprintf(stderr, "BC3 mismatch %ux%ux%u\n", width, height, depth); return 1; }
    }
    std::puts("BCN_SIMD_STB_MATCH_PASS 12");
    return 0;
}
"""

SHIM_BOOST = """#pragma once
#include <vector>
namespace boost::container {
template <std::size_t N> struct inplace_alignment {};
template <bool B> struct throw_on_overflow {};
template <class... Ts> struct static_vector_options { using type = void; };
template <class T, std::size_t N, class Options = void>
class static_vector : public std::vector<T> {
public:
    using std::vector<T>::vector;
};
} // namespace boost::container
"""

SHIM_WORKERS = """#pragma once
namespace Common {
struct ThreadWorker {
    template <class F> void QueueWork(F&& f) { f(); }
    void WaitForRequests() {}
};
} // namespace Common
namespace Tegra::Texture {
Common::ThreadWorker& GetThreadWorkers();
}
"""

compilers = list(dict.fromkeys(filter(None, (shutil.which("clang++"), shutil.which("g++")))))
assert compilers, "a C++20 host compiler is required"
modes = (("sse4.1", ["-msse4.1"]), ("scalar", []))
with tempfile.TemporaryDirectory(prefix="encore-cpu-texture-simd-") as tmp:
    scratch = Path(tmp)
    (scratch / "boost/container").mkdir(parents=True)
    (scratch / "video_core/textures").mkdir(parents=True)
    (scratch / "boost/container/static_vector.hpp").write_text(SHIM_BOOST)
    (scratch / "video_core/textures/workers.h").write_text(SHIM_WORKERS)
    cpp = scratch / "simd_test.cpp"
    cpp.write_text(fixture)
    for compiler in compilers:
        for mode, mode_flags in modes:
            exe = scratch / f"{Path(compiler).name}-{mode}"
            command = [
                compiler, "-std=c++20", "-O2", "-DNDEBUG", "-DARCHITECTURE_x86_64",
                "-Wall", "-Wextra", "-Wno-unused-parameter",
                *mode_flags,
                "-I", str(scratch),
                "-I", str(SRC),
                "-I", str(EXTERNALS),
                "-I", str(EXTERNALS / "stb"),
                str(cpp),
                str(SRC / "video_core/textures/astc.cpp"),
                str(SRC / "video_core/textures/bcn.cpp"),
                str(EXTERNALS / "stb/stb_dxt.cpp"),
                "-o", str(exe),
            ]
            built = subprocess.run(command, capture_output=True, text=True, timeout=180)
            assert built.returncode == 0, (compiler, mode, built.stderr[-6000:])
            ran = subprocess.run([str(exe)], capture_output=True, text=True, timeout=120)
            assert ran.returncode == 0, (compiler, mode, ran.stderr[-4000:])
            assert "ASTC_SIMD_GOLDEN_PASS 14" in ran.stdout, (compiler, mode, ran.stdout)
            assert "BCN_SIMD_STB_MATCH_PASS 12" in ran.stdout, (compiler, mode, ran.stdout)

print("CPU_TEXTURE_SIMD_HOST_PASS modes=2 astc_modes=14 bcn_cases=12 compilers=" + ",".join(Path(c).name for c in compilers))
