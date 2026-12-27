#!/usr/bin/env python3
"""P0.2: real native 64-slot QMD3->Vulkan staging host witness.

Compiles/runs the maintained QMD3 environment fixture; it tests 64 real
descriptor records, strict refusal of 65, last-slot unmap, and rollback.
No PS5 SDK, CMake build, Vulkan device or console needed.
"""
from pathlib import Path
import os
import platform
import shutil
import subprocess

ROOT = Path(__file__).resolve().parents[2]
fixture = ROOT / "tools/ns2/test_native_qmd_compute_environment.cpp"
source = fixture.read_text()
assert "wide_info.storage_buffers_descriptors.push_back({0,0,64,true});" in source
assert "wide->storage_buffers.size() == 64" in source
assert "wide_info.storage_buffers_descriptors[0].count = 65;" in source
assert "forged.storage_buffers.push_back(forged.storage_buffers.back());" in source
assert "wide_bindings == 63 && rollback_count == 1" in source
assert "wide_bindings == 0 && rollback_count == 1" in source

native = (ROOT / "vendor/encore-active/eden/src/shader_recompiler/frontend/ampere/native_qmd_compute_environment.h").read_text()
vulkan = (ROOT / "vendor/encore-active/eden/src/video_core/renderer_vulkan/vk_compute_pipeline_cost.cpp").read_text()
legacy = (ROOT / "vendor/sources/eden/src/video_core/buffer_cache/buffer_cache_base.h").read_text()
selected = (ROOT / "vendor/encore-active/eden/src/video_core/buffer_cache/buffer_cache_base.h").read_text()
assert "storage_buffers.size() > kNativeQmdStorageSlots" in native
assert "desc.count > kNativeQmdStorageSlots - result.storage_buffers.size()" in native
assert "std::array<Mapping, 8 + kNativeQmdStorageSlots> bound{};" in native
assert "snapshot.count == 65" in source
assert "kNativeQmdMaxImageHandles == 1024" in source
assert "kNativeQmdMaxImageHandles" in native and "= 1024;" in native
assert native.count("kNativeQmdMaxImageHandles") >= 10
assert "kMaxEntries =\n        kNativeQmdMaxImageHandles + kNativeQmdStorageSlots + 64;" in native
assert "bool ComputePipeline::ConfigureNative(" in vulkan
cache = (ROOT / "vendor/encore-active/eden/src/video_core/renderer_vulkan/"
         "native_compute_reuse_cache.h").read_text()
pipeline_cache = (ROOT / "vendor/encore-active/eden/src/video_core/renderer_vulkan/"
                  "vk_pipeline_cache_cost.cpp").read_text()
assert "kBudgetBytes = 16ULL * 1024 * 1024;" in cache
assert "native_compute_reuse.Find(" in pipeline_cache
assert "native_compute_reuse.Fits(" in pipeline_cache
assert "native_compute_reuse.Insert(" in pipeline_cache
reuse_method = pipeline_cache.split("PipelineCache::CreateNativeComputePipeline(", 1)[1].split(
    "#endif", 1)[0]
assert "65536" not in reuse_method and "size() == 12" not in reuse_method
native_method = vulkan.split("bool ComputePipeline::ConfigureNative(",1)[1]
assert "resources.StageVulkanBufferBindings(" in native_method
assert "buffer_cache.ObtainBuffer(" in native_method
assert "buffer_cache.BindComputeStorageBuffer(" not in native_method
assert "constexpr u32 NUM_STORAGE_BUFFERS = 16;" in legacy
assert "constexpr u32 NUM_STORAGE_BUFFERS = static_cast<u32>(Shader::Info::MAX_SSBOS);" in selected
assert 'static_assert(NUM_STORAGE_BUFFERS <= 64, "storage-buffer bitmasks must fit u64");' in selected
assert "u64 enabled_compute_storage_buffers = 0;" in selected
assert "u64 written_compute_storage_buffers = 0;" in selected

base = ROOT / "vendor/sources/eden-cpm"
includes = [
    base / "fmt/12.1.0/include",
    ROOT / "vendor/encore-active/eden/src",
    ROOT / "vendor/encore-active/eden/src",
    ROOT / "vendor/sources/eden/src",
]
includes += sorted((base/"boost/boost-1.90.0/libs").glob("*/include"))
assert len(includes) > 100
environment = os.environ.copy()
if platform.system() == "Darwin":
    environment.setdefault(
        "SDKROOT", "/Library/Developer/CommandLineTools/SDKs/MacOSX26.5.sdk")
build = ROOT / ".build-local"
build.mkdir(exist_ok=True)
for compiler in ("clang++", "g++"):
    binary = shutil.which(compiler)
    assert binary, f"Missing compiler: {compiler}"
    for optimization in ("-O0", "-O2"):
        output = build / f"p02-qmd64-{compiler.replace('+','p')}-{optimization[1:]}"
        cmd = [
            binary, "-std=c++20", optimization,
            "-Wall", "-Wextra", "-Werror", "-Wno-unused-parameter",
            "-fsanitize=undefined", "-fno-sanitize-recover=all",
            *("-I"+str(p) for p in includes), str(fixture), "-o", str(output),
        ]
        result = subprocess.run(cmd, text=True, capture_output=True,
                                env=environment, timeout=150)
        assert result.returncode == 0, (compiler, optimization, result.stderr[-4000:])
        result = subprocess.run([str(output)], text=True, capture_output=True,
                                env=environment, timeout=90)
        assert result.returncode == 0, (
            compiler, optimization, result.stdout[-2000:], result.stderr[-4000:])
        print(f"P0_2_QMD64_REAL_STAGING_PASS {compiler} {optimization}", flush=True)
print("P0_2_QMD64_SHARED_ABI_PASS valid=64 refused=65 owner=ObtainBuffer selected=64 snapshot_capacity=72")
