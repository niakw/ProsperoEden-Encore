#!/usr/bin/env python3
"""Host-only witness for the native Compute compilation cache.

Compiles the real cache header, QMD environment and NativeMaxwellEnvironment
production sources with Clang/GCC at -O0/-O2 under UBSan. It checks cache
hit, CBUF/TIC/ReplaceConstBuffer, scalar environment and settings misses,
real-environment scalar parity, failed replay, invalid/malformed trace
rejection, lookup/store outcomes, trace and SPIR-V limits and circular
four-slot eviction. It also locks every compiler-visible QMD environment
override as either traced or fixed.
No PS5 SDK, CMake build, Vulkan device or console is needed.
"""
from pathlib import Path
import os
import platform
import re
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[2]
fixture = ROOT / "tools/ns2/test_native_compute_compile_cache.cpp"
source = fixture.read_text()
for marker in (
    "unchanged environment must hit",
    "hit replays the live CBUF read",
    "unmapped CBUF must fail replay",
    "changed CBUF must miss",
    "changed TIC type must miss",
    "changed TIC format must miss",
    "changed TIC integer flag must miss",
    "changed ReplaceConstBuffer must miss",
    "changed loop safety setting must miss",
    "changed renderer debug setting must miss",
    "changed rescale hack setting must miss",
    "changed resolution up scale must miss",
    "changed resolution down shift must miss",
    "changed resolution up factor must miss",
    "changed resolution down factor must miss",
    "changed resolution active setting must miss",
    "real NativeMaxwellEnvironment exposes production Compute scalars",
    "real environment unchanged must hit",
    "real environment texture bound buffer change must miss",
    "real environment HLE macro state change must miss",
    "real environment shared memory change must miss",
    "real environment workgroup change must miss",
    "real environment local memory size change must miss",
    "real environment local memory high size change must miss",
    "real environment resolves the image texture buffer bank",
    "image texture buffer bank entry must hit",
    "image texture buffer bank hides the underlying scalar",
    "invalid trace must not be inserted",
    "invalid trace leaves the cache empty",
    "malformed trace is stored for replay rejection",
    "malformed trace must fail replay",
    "invalid trace is refused after a valid entry",
    "fifth insert evicts slot zero despite a recent hit",
    "sixth insert evicts the next slot",
    "empty cache reports a key mismatch",
    "valid insert reports stored",
    "unchanged lookup reports a hit",
    "changed CBUF mask reports a key mismatch",
    "changed replayed CBUF reports a replay mismatch",
    "changed setting reports a key mismatch",
    "only the five compiler-visible reads are traced",
    "full read trace replays as a hit",
    "cleared ReplaceConstBuffer reports a replay mismatch",
    "trace over the event limit is invalidated and cleared",
    "overflowed trace is refused",
    "oversized SPIR-V module is refused",
    "module at the SPIR-V word limit is stored",
    "a second cache instance keeps its own entries",
    "NS2 native compute compile cache: PASS",
):
    assert marker in source, f"missing cache witness marker: {marker}"

cache = (ROOT / "vendor/encore-active/eden/src/video_core/renderer_vulkan/"
         "native_compute_compile_cache.h").read_text()
cost = (ROOT / "vendor/encore-active/eden/src/video_core/renderer_vulkan/"
        "vk_pipeline_cache_cost.cpp").read_text()
header = (ROOT / "vendor/encore-active/eden/src/video_core/renderer_vulkan/"
          "vk_pipeline_cache.h").read_text()
assert "MatchesCompileInputTrace" in cache
assert "kCacheSlots = 4" in cache
assert "NativeComputeCacheLookup* outcome = nullptr" in cache
assert "kMaxCachedSpirvWords = 256 * 1024" in cache
assert "kMaxCachedImageWords = 64 * 1024" in cache
assert "Settings::values." not in cache
assert '#include "video_core/renderer_vulkan/native_compute_compile_cache.h"' in cost
assert "class NativeComputeCompileCache final" not in cost
assert "CaptureNativeComputeCompileSettings" in cost
settings_body = cost.split("CaptureNativeComputeCompileSettings() noexcept", 1)[1]
settings_body = settings_body.split("\n}\n", 1)[0]
for setting in (
    "disable_shader_loop_safety_checks",
    "renderer_debug",
    "rescale_hack",
    "Settings::values.resolution_info",
    "resolution.up_scale",
    "resolution.down_shift",
    "resolution.up_factor",
    "resolution.down_factor",
    "resolution.active",
):
    assert setting in settings_body, f"missing compile setting capture: {setting}"
assert "qmd_env.BeginCompileInputTrace()" in cost
assert "qmd_env.EndCompileInputTrace()" in cost
assert "std::make_unique<NativeComputeCompileCache>()" in cost
assert "native_compute_compile_cache->Find(" in cost
assert "native_compute_compile_cache->Insert(" in cost
assert "EDEN_NS2_COMPUTE_COMPILE_CACHE" in cost
assert "LogNativeComputeCompileCache" in cost
assert "NativeComputeLookupMissReason" in cost
assert "NativeComputeStoreFailureReason" in cost
assert "template <" not in cache
assert "class NativeComputeCompileCache final" in cache
assert "NativeMaxwellEnvironment& env" in cache
assert "class NativeComputeCompileCache;" in header
assert "NativeComputeCompileCache<" not in header
assert "std::unique_ptr<NativeComputeCompileCache> native_compute_compile_cache;" in header

# Lock every QMD environment override: compiler-visible guest reads must be
# recorded in the trace, and every other override must stay non-read or fixed
# by the cache key.
qmd = (ROOT / "vendor/encore-active/eden/src/shader_recompiler/frontend/ampere/"
       "native_qmd_compute_environment.h").read_text()
assert "kMaxCompileInputEvents = 16 * 1024" in qmd
traced_reads = {
    "ReadCbufValue",
    "ReadTextureType",
    "ReadTexturePixelFormat",
    "IsTexturePixelFormatInteger",
    "GetReplaceConstBuffer",
}
fixed_reads = {
    "ReadInstruction",
    "ReadViewportTransformState",
    "TextureBoundBuffer",
    "LocalMemorySize",
    "LocalMemoryHighSize",
    "SharedMemorySize",
    "WorkgroupSize",
    "HasHLEMacroState",
    "Dump",
}
overrides = {}
for match in re.finditer(
        r"([A-Za-z_]\w*)\s*\([^;{}]*\)\s*(?:const\s*)?override\s*\{", qmd):
    body_end = qmd.find("\n    }", match.end())
    assert body_end != -1, f"unterminated override: {match.group(1)}"
    overrides[match.group(1)] = qmd[match.end():body_end]
assert set(overrides) == traced_reads | fixed_reads, (
    f"unexpected NativeQmdComputeEnvironment overrides: {sorted(overrides)}")
for name in sorted(traced_reads):
    assert "RecordCompileInput(" in overrides[name], (
        f"untraced compiler-visible read: {name}")
for name in sorted(fixed_reads):
    assert "RecordCompileInput(" not in overrides[name], (
        f"fixed read unexpectedly traced: {name}")
assert qmd.count("ReadStorageDescriptor") == 2, (
    "ReadStorageDescriptor must stay outside the compiler trace")

base = ROOT / "vendor/sources/eden-cpm"
ampere = (ROOT / "vendor/encore-active/eden/src/shader_recompiler/frontend/ampere")
sources = [
    fixture,
    ampere / "maxwell_environment.cpp",
    ampere / "maxwell_image.cpp",
    ampere / "lower_bridge.cpp",
    ampere / "probe.cpp",
]
includes = [
    base / "fmt/12.1.0/include",
    ROOT / "vendor/encore-active/eden/src",
]
includes += sorted((base / "boost/boost-1.90.0/libs").glob("*/include"))
environment = os.environ.copy()
if platform.system() == "Darwin":
    environment.setdefault(
        "SDKROOT", "/Library/Developer/CommandLineTools/SDKs/MacOSX15.4.sdk")

compilers = []
for compiler in ("clang++", "g++"):
    binary = shutil.which(compiler)
    assert binary, f"Missing compiler: {compiler}"
    compilers.append(binary)

with tempfile.TemporaryDirectory(prefix="eden-native-compute-compile-cache-") as tmp:
    for compiler in compilers:
        for optimization in ("-O0", "-O2"):
            output = Path(tmp) / (
                f"compute-compile-cache-{Path(compiler).name}-{optimization[1:]}")
            cmd = [
                compiler, "-std=c++20", optimization,
                "-Wall", "-Wextra", "-Werror", "-Wno-unused-parameter",
                "-fsanitize=undefined", "-fno-sanitize-recover=all",
                "-pthread",
                *("-I" + str(path) for path in includes),
                *map(str, sources), "-o", str(output),
            ]
            result = subprocess.run(cmd, text=True, capture_output=True,
                                    env=environment, timeout=180)
            assert result.returncode == 0, (
                compiler, optimization, result.stderr[-5000:])
            result = subprocess.run([str(output)], text=True, capture_output=True,
                                    env=environment, timeout=90)
            assert result.returncode == 0, (
                compiler, optimization, result.stdout[-2000:], result.stderr[-5000:])
            assert "NS2 native compute compile cache: PASS" in result.stdout, result.stdout
            print(f"NATIVE_COMPUTE_COMPILE_CACHE_HOST_PASS {Path(compiler).name} "
                  f"{optimization}", flush=True)

print("NATIVE_COMPUTE_COMPILE_CACHE_CONTRACT_PASS "
      "hit=unchanged miss=CBUF/TIC/settings/settings-key lookup=key/replay "
      "invalid_trace=refused trace_limit=16384 spirv_limit=256K slots=4 circular=1 "
      "outcomes=cached/not_stored traced_reads=5 real_env=NativeMaxwellEnvironment")
