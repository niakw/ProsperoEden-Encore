#!/usr/bin/env python3
"""P2.4: parse the REAL maintained Vulkan Task/Mesh graphics pipeline owners.

Host Clang C++20 checks actual pinned/active header compatibility, not an
isolated snippet. These are shared Vulkan TUs, without PS5 SDK or GPU activity.
No claim of guest frame, on-console compilation or Vulkan execution.
"""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import os
import platform
import runpy
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[2]
ACTIVE = ROOT / "vendor/encore-active/eden/src/video_core/renderer_vulkan"
SHADER = ROOT / "vendor/encore-active/eden/src"
CPM = ROOT / "vendor/sources/eden-cpm"
OWNERS = (
    "vk_graphics_pipeline_cost.cpp",
    "vk_pipeline_cache_cost.cpp",
    "vulkan_rasterizer.cpp",
)
# Compile real shader-stage construction, native translation environment and
# GPU-source admission too: a graphics TU alone cannot prove that Mesh/Task
# reaches the native Maxwell-to-IR stage or uses the correct CBUF bank.
MESH_STAGE_OWNERS = (
    ROOT / "vendor/encore-active/eden/src/video_core/shader_environment.cpp",
    ROOT / "vendor/encore-active/eden/src/shader_recompiler/frontend/ampere/maxwell_environment.cpp",
    ROOT / "vendor/encore-active/eden/src/video_core/native_shader_capture.cpp",
)
# The real SPIR-V mesh emitter must compile too. The previous six-TU
# witness checked the pipeline but never parsed this stage-buffer lowering.
MESH_SPIRV_OWNERS = (
    SHADER / "shader_recompiler/backend/spirv/emit_spirv_mesh.cpp",
    ROOT / "vendor/encore-active/eden/src/shader_recompiler/backend/spirv/spirv_emit_context.cpp",
)

cmake = (ROOT / "headless/CMakeLists.txt").read_text()
assert "EDEN_NATIVE_TASK_MESH_ROOT" in cmake
assert "shader_recompiler/backend/spirv/emit_spirv_mesh.cpp" in cmake
stage = (SHADER / "shader_recompiler/stage.h").read_text()
assert "Task," in stage and "Mesh," in stage
device = (SHADER / "video_core/vulkan_common/vulkan_device.h").read_text()
device_impl = (SHADER / "video_core/vulkan_common/vulkan_device.cpp").read_text()
raster = (ACTIVE / "vulkan_rasterizer.cpp").read_text()
assert "EDEN_ACTIVE_VULKAN_COMMON" in (ROOT / "headless/vulkan.cmake").read_text()
mesh_property_query = "properties.mesh_shader.sType = VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_MESH_SHADER_PROPERTIES_EXT;"
assert device_impl.index(mesh_property_query) < device_impl.index("physical.GetProperties2(properties2);")
assert "SetNext(next, properties.mesh_shader);" in device_impl
assert raster.count("validate_mesh_pipeline()) return;") == 3
assert "device.SupportsMeshDrawCount(pipeline->HasTaskStage(), *mesh_group_count)" in raster
assert "PrepareDraw(params.is_indexed, std::nullopt," in raster
assert "? DrawParams{0, 1, 0, mesh_group_count, 0, false}" in raster
assert ": MakeDrawParams(draw_state, num_instances, is_indexed);" in raster
assert "cmdbuf.DrawMeshTasksEXT(params.num_vertices, 1, 1);" in raster
assert "bool HasTaskStage() const noexcept" in (ACTIVE / "vk_graphics_pipeline.h").read_text()
assert "IsExtMeshShaderSupported()" in device
for owner in OWNERS:
    assert (ACTIVE / owner).is_file(), owner
for path in MESH_STAGE_OWNERS + MESH_SPIRV_OWNERS:
    assert path.is_file(), path
mesh_emit = MESH_SPIRV_OWNERS[0].read_text()
mesh_context = MESH_SPIRV_OWNERS[1].read_text()
assert "Invalid native Task/Mesh shader dimensions" in mesh_context
assert "Native Mesh output region exceeds u32 indexing" in mesh_context
assert "const u64 vertex_words" in mesh_context
assert "const u64 map_bytes" in mesh_context
assert "TypeArray(U32[1], Const((std::max)(mesh_info.payload_words, 1U)))" in mesh_context
# Ensure invalid dimensions fail explicitly and guest out-of-bounds writes
# cannot alias the final live primitive/payload byte.
assert 'Mesh shader has zero workgroup threads' in mesh_emit
assert 'Task shader payload missing mesh-group count' in mesh_emit
assert 'Mesh shader has no task payload words' in mesh_emit
assert 'index, ctx.Const(ctx.mesh_attribute_words)' in mesh_emit
assert 'address, ctx.Const(ctx.mesh_map_bytes)' in mesh_emit
assert "SharedWord(ctx, ctx.mesh_map, Clamped(" not in mesh_emit
assert "SharedWord(ctx, ctx.mesh_attributes, Clamped(" not in mesh_emit
stage_owner = MESH_STAGE_OWNERS[0].read_text()
assert 'CaptureGraphicsTicket(maxwell3d).has_value()' in stage_owner
assert 'Shader::Stage::Task : Shader::Stage::Mesh' in stage_owner
assert 'IsShaderConfigEnabled(Maxwell::ShaderType::TessellationInit)' in stage_owner
env_owner = MESH_STAGE_OWNERS[1].read_text()
# Task/Mesh registers and primitive-output headers are authenticated by
# native capture/pipeline owners, NOT the common NS1 Shader::Environment ABI.
# The old witness required removed nonexistent virtual accessors and failed
# before syntax-checking the actual Vulkan translation units.
assert 'mesh_registers = source.MeshRegisters();' not in env_owner
assert 'mesh_primitive_header = source.MeshPrimitiveHeader();' not in env_owner
assert 'image.native_stage != static_cast<u32>(source->ShaderStage())' in env_owner
assert 'MatchesCapturedHeader(*source, image)' in env_owner
capture_owner = MESH_STAGE_OWNERS[2].read_text()
assert 'NativeMeshSlotCbufBank(shader_stage, has_task)' in capture_owner
assert 'NativeMeshRegisterPipelineKey(' in capture_owner
assert 'NativeMeshPrimitiveHeaderPipelineKey(' in capture_owner
assert 'NativeMeshPrimitiveHeaderAddress(' in capture_owner
assert 'IsShaderConfigEnabled(Maxwell::ShaderType::Geometry)' in stage_owner
assert 'mesh_primitive_header' in stage_owner
assert 'live_executable_stages' in (ACTIVE / "vk_pipeline_cache_cost.cpp").read_text()
assert 'NativeMeshRegisterPipelineKey(' in (
    ROOT / "vendor/encore-active/eden/src/shader_recompiler/frontend/ampere/native_graphics_stage_policy.h"
).read_text()
cache_owner = (ACTIVE / "vk_pipeline_cache_cost.cpp").read_text()
assert cache_owner.count("NativeMeshSlotCbufBank(stage, has_task)") == 3
# The actual native and portable builders must capture, construct and replay
# the per-stage C797 absolute address rather than the Maxwell base+offset.
portable_owner = (ACTIVE / "vk_pipeline_cache.cpp").read_text()
for owner in (cache_owner, portable_owner):
    assert owner.count("NativeGraphicsProgramAddress(") == 3
    assert "program.reserved[0], program.reserved[1]" in owner
    assert "static_cast<Maxwell::ShaderType>(i), address, 0)" in owner
    assert "base + captured_offsets[i]" not in owner
assert "*gpu_memory, captured_addresses[i]," in cache_owner
assert "*gpu_memory, addresses[i], static_cast<u32>(stage)," in portable_owner
assert cache_owner.count("NativeMeshGraphicsStageMaskSupported(") == 2
assert "virtual bool DispatchNativeCompute(" in (
    ROOT / "vendor/encore-active/eden/src/video_core/rasterizer_interface.h"
).read_text()
assert "virtual void OnCacheInvalidations(" in (
    ROOT / "vendor/encore-active/eden/src/video_core/rasterizer_interface.h"
).read_text()
assert (
    ROOT / "vendor/encore-active/eden/src/core/hle/service/nvdrv/devices/native_gpu_process_registry.h"
).is_file()
assert "DrawMeshTasksEXT(" in (ACTIVE / "vulkan_rasterizer.cpp").read_text()
assert "StageFlag(const Shader::Info&" in (ACTIVE / "vk_graphics_pipeline_cost.cpp").read_text()
# Vulkan ALL_GRAPHICS excludes task and mesh. The active native layout and
# all three push commands must use the same reflection-derived stage mask.
mesh_pipeline = (ACTIVE / "vk_graphics_pipeline_cost.cpp").read_text()
helper = (ACTIVE / "pipeline_helper.h").read_text()
stage_mask = helper.split("inline VkShaderStageFlags GraphicsPushConstantStages(", 1)[1].split("class DescriptorLayoutBuilder", 1)[0]
assert "VkShaderStageFlags stages = VK_SHADER_STAGE_ALL_GRAPHICS;" in stage_mask
assert "if (info.is_task) stages |= VK_SHADER_STAGE_TASK_BIT_EXT;" in stage_mask
assert "if (info.is_mesh) stages |= VK_SHADER_STAGE_MESH_BIT_EXT;" in stage_mask
assert "is_compute ? VK_SHADER_STAGE_COMPUTE_BIT : graphics_stages" in helper
assert mesh_pipeline.count("GraphicsPushConstantStages(stage_infos)")==2
assert mesh_pipeline.count("cmdbuf.PushConstants(*pipeline_layout, push_stages,")==3
assert "cmdbuf.PushConstants(*pipeline_layout, VK_SHADER_STAGE_ALL_GRAPHICS," not in mesh_pipeline

includes = [
    ROOT / "headless",
    ROOT / "vendor/encore-active/eden/src",
    ROOT / "extras/graphics",
    SHADER,
    # Native Maxwell/Ampere shader captures share this single reviewed
    # frontend root with the real renderer and pipeline-cache TUs.
    ROOT / "vendor/encore-active/eden/src",
    # The reviewed QMD3 command ABI is owned by the shared GPU dispatcher,
    # separate from the Ampere shader frontend. Match CMake's native roots.
    ROOT / "vendor/encore-active/eden/src",
    # Match the actual PS5_NATIVE video_core include order: the maintained
    # GPU/cache ABI overrides must win over the pinned Eden headers.
    ROOT / "vendor/encore-active/eden/src",
    # CMake stages the reviewed PS5-native RasterizerInterface into
    # PORT_BUILD_DIR/include; source-derived host syntax must select the same
    # virtual ABI before the pinned (pre-NS2) interface, never strip override.
    ROOT / "vendor/encore-active/eden/src",
    # NVDRV process tickets are owned by the native HLE overlay, not nvdrv_gpu.
    ROOT / "vendor/encore-active/eden/src",
    ROOT / "vendor/encore-active/eden/src",
    ROOT / "vendor/encore-active/eden/src",
    ROOT / "vendor/encore-active/eden/src",
    ROOT / "vendor/sources/eden/src",
    CPM / "vulkanheaders/v1.4.345/include",
    CPM / "vulkanmemoryallocator/v3.3.0/include",
    CPM / "fmt/12.1.0/include",
    CPM / "sirit/v1.0.5/include",
    CPM / "spirv-headers/vulkan-sdk-1.4.341.0/include",
]
boost = CPM / "boost/boost-1.90.0/libs"
assert boost.is_dir()
includes.extend(sorted(boost.glob("*/include")))
assert len(includes) >= 95
assert all(path.is_dir() for path in includes), "Maintained Vulkan dependency missing"
compiler = shutil.which("clang++-18") or shutil.which("clang++")
assert compiler, "Clang C++20 host compiler not installed"
# These maintained TUs are selected in the PS5_NATIVE Vulkan graph.
# Desktop builds use the pinned upstream owners; compiling this native
# graphics TU without PS5_NATIVE deliberately omits its exact-descriptor
# queue API and is NOT a valid production syntax proof.
command = [compiler, "-std=c++20", "-O0", "-fsyntax-only",
           "-DPS5_NATIVE=1", "-Wno-unused-parameter",
           "-DFMT_HEADER_ONLY",
           *["-I" + str(path) for path in includes]]
env = os.environ.copy()
with tempfile.TemporaryDirectory(prefix="encore-task-mesh-host-") as scratch:
    # Execute the actual admission predicate and selected-pipeline validation
    # closure against real Vulkan property declarations. No driver execution.
    limit_start = "    [[nodiscard]] bool SupportsMeshDrawCount("
    limit = limit_start + device.split(limit_start, 1)[1].split("\n    }", 1)[0] + "\n    }"
    admission_start = "    const auto validate_mesh_pipeline ="
    admission = admission_start + raster.split(admission_start, 1)[1].split(
        "\n    if (!validate_mesh_pipeline()) return;", 1)[0]
    fixture = r"""
#include <cassert>
#include <cstdint>
#include <optional>
#include <limits>
#include <vulkan/vulkan_core.h>
using u32 = std::uint32_t;
struct Device {
    bool supported = true;
    struct { VkPhysicalDeviceMeshShaderPropertiesEXT mesh_shader{}; } properties;
    bool IsExtMeshShaderSupported() const { return supported; }
@@LIMIT@@
};
struct Pipeline {
    bool mesh, task;
    bool IsMeshPipeline() const { return mesh; }
    bool HasTaskStage() const { return task; }
};
namespace Eden::Performance {
enum class GraphicsDrawDrop { ConfigureRejected };
unsigned drops{};
void RecordGraphicsDrawDrop(GraphicsDrawDrop) { ++drops; }
}
#define LOG_ERROR(...) ((void)0)
bool validate(Device& device, Pipeline*& pipeline, std::optional<u32>& mesh_group_count,
              bool& mesh_draw) {
@@ADMISSION@@
    return validate_mesh_pipeline();
}
int main() {
    Device device;
    auto& p = device.properties.mesh_shader;
    p.maxTaskWorkGroupCount[0] = 64;
    p.maxTaskWorkGroupCount[1] = p.maxTaskWorkGroupCount[2] = 1;
    p.maxTaskWorkGroupTotalCount = 32;
    p.maxMeshWorkGroupCount[0] = 1024;
    p.maxMeshWorkGroupCount[1] = p.maxMeshWorkGroupCount[2] = 1;
    p.maxMeshWorkGroupTotalCount = 2048;
    assert(device.SupportsMeshDrawCount(true, 0));
    assert(device.SupportsMeshDrawCount(true, 32));
    assert(!device.SupportsMeshDrawCount(true, 33));
    assert(device.SupportsMeshDrawCount(false, 1024));
    assert(!device.SupportsMeshDrawCount(false, 1025));
    assert(!device.SupportsMeshDrawCount(false, std::numeric_limits<u32>::max()));
    p.maxTaskWorkGroupCount[1] = 0;
    assert(!device.SupportsMeshDrawCount(true, 1));
    p.maxTaskWorkGroupCount[1] = 1;
    device.supported = false;
    assert(!device.SupportsMeshDrawCount(false, 0));
    Pipeline classic{false,false}, task{true,true}, mesh{true,false};
    Pipeline* pipeline = &classic;
    std::optional<u32> count;
    bool mesh_draw = true;
    assert(validate(device, pipeline, count, mesh_draw) && !mesh_draw);
    pipeline = &task;
    assert(!validate(device,pipeline,count,mesh_draw) && mesh_draw);
    count = 1;
    assert(!validate(device,pipeline,count,mesh_draw));
    device.supported = true;
    count = 33;
    assert(!validate(device,pipeline,count,mesh_draw));
    pipeline = &mesh;
    assert(validate(device,pipeline,count,mesh_draw));
    pipeline = &classic;
    assert(validate(device,pipeline,count,mesh_draw) && !mesh_draw);
    assert(Eden::Performance::drops == 3);
}
"""
    fixture_path = Path(scratch) / "mesh_draw_limits.cpp"
    fixture_path.write_text(fixture.replace("@@LIMIT@@", limit).replace("@@ADMISSION@@", admission))
    for opt in ("-O0", "-O2"):
        binary = Path(scratch) / ("mesh_draw_limits_" + opt[1:])
        subprocess.run([compiler, "-std=c++20", opt, "-Wall", "-Wextra", "-Werror",
                        "-fsanitize=undefined", "-fno-sanitize-recover=all",
                        "-I" + str(CPM / "vulkanheaders/v1.4.345/include"),
                        str(fixture_path), "-o", str(binary)], check=True, timeout=45)
        subprocess.run([str(binary)], check=True, timeout=20)
    print("P24_MESH_DRAW_LIMITS_PASS task=1 mesh=1 zero=1 axes=1 total=1 indirect=1 reselection=1 O0_O2=1", flush=True)
    sysdir = Path(scratch) / "sys"
    sysdir.mkdir()
    # CMake stages the unified native RasterizerInterface into its generated
    # include root before compiling video_core. Mirror that exact ownership
    # instead of relying on incidental nested include order.
    native_abi_root = Path(scratch) / "native-abi"
    native_abi_dir = native_abi_root / "video_core"
    native_abi_dir.mkdir(parents=True)
    native_abi_source = ROOT / "vendor/encore-active/eden/src/video_core/rasterizer_interface.h"
    shutil.copyfile(native_abi_source, native_abi_dir / "rasterizer_interface.h")
    staged_abi = (native_abi_dir / "rasterizer_interface.h").read_text()
    assert "virtual bool DispatchNativeCompute(" in staged_abi
    assert "virtual void OnCacheInvalidations(" in staged_abi
    command.insert(command.index("-I" + str(includes[0])),
                   "-I" + str(native_abi_root))
    # FreeBSD/Prospero cpuset API is absent from Linux/macOS CI. The shim
    # supplies only declarations needed by syntax-only parsing; no affinity
    # behavior, PS5 headers, object or ELF is synthesized.
    (sysdir / "cpuset.h").write_text(
        "#pragma once\n"
        "#define CPU_LEVEL_WHICH 3\n#define CPU_WHICH_TID 4\n"
        "#ifdef __linux__\n"
        "#include <sched.h>\n"
        "using cpuset_t = cpu_set_t;\n"
        "inline int cpuset_getaffinity(int, int, int, size_t size, cpuset_t* mask) {\n"
        "    return sched_getaffinity(0, size, mask);\n"
        "}\n"
        "#else\n"
        "struct cpuset_t { unsigned long bits[16]; };\n"
        "inline int cpuset_getaffinity(int, int, int, size_t, cpuset_t*) { return -1; }\n"
        "#ifndef CPU_ISSET\n#define CPU_ISSET(cpu, mask) false\n#endif\n"
        "#endif\n")
    # The PS5 renderer uses the *reviewed* 83-source settings.h and a
    # separately staged graphics-enum extension (Msaa2/4/8/16), not
    # pristine Eden Settings::AntiAliasing. This is the identical audited
    # overlay used by headless/CMakeLists.txt for the actual native build.
    graphics_stage = Path(scratch) / "graphics-enums/common"
    graphics_stage.mkdir(parents=True)
    graphics_tools = runpy.run_path(
        str(ROOT / "tools/stage-ps5-graphics-enums.py"))
    _, reviewed = graphics_tools["approved_bytes"]()
    graphics_enums = graphics_tools["extend_graphics_enums"](
        reviewed.decode("utf-8"))
    (graphics_stage / "settings_enums.h").write_text(
        graphics_enums, encoding="utf-8")
    reviewed_settings = (
        ROOT / "vendor/encore-active/eden/src/common/settings.h")
    reviewed_settings_impl = (
        ROOT / "vendor/encore-active/eden/src/common/settings.cpp")
    assert reviewed_settings.is_file() and reviewed_settings_impl.is_file()
    # Use the SAME audited, non-persistent cache overlay that the real
    # native prepare-build script installs. The upstream fence_manager.h
    # requires Strict; a prior witness compiled with the older three-mode
    # backport header and failed before reaching the Vulkan translation unit.
    (graphics_stage / "settings.h").write_text(
        graphics_tools["extend_fence_header"](
            reviewed_settings.read_text(encoding="utf-8")), encoding="utf-8")
    (graphics_stage / "settings.cpp").write_text(
        graphics_tools["extend_fence_implementation"](
            reviewed_settings_impl.read_text(encoding="utf-8")), encoding="utf-8")
    assert "bool IsGPUFenceBehaviorStrict();" in (
        graphics_stage / "settings.h").read_text()
    assert "bool IsGPUFenceBehaviorStrict() {" in (
        graphics_stage / "settings.cpp").read_text()
    command.insert(command.index("-I" + str(includes[0])),
                   "-I" + str(graphics_stage.parent))
    # PS5_NATIVE builds compile the R437 maintained buffer-cache owner from a
    # CMake-generated include overlay (headless/CMakeLists.txt). The source
    # archive alone has a different template/BufferCacheRuntime interface.
    # Recreate the exact tracked header overlay for the real syntax witness.
    buffer_overlay = Path(scratch) / "buffer-pages/video_core/buffer_cache"
    buffer_overlay.mkdir(parents=True)
    maintained_buffer = ROOT / (
        "vendor/encore-active/eden/src/video_core/buffer_cache/buffer_cache.h"
    )
    assert maintained_buffer.is_file(), "R437 maintained BufferCache owner missing"
    shutil.copyfile(maintained_buffer, buffer_overlay / "buffer_cache.h")
    maintained_base = ROOT / (
        "vendor/encore-active/eden/src/video_core/buffer_cache/buffer_cache_base.h"
    )
    assert maintained_base.is_file(), "R437 matching BufferCacheBase owner missing"
    base_contract = maintained_base.read_text()
    assert "bool needs_sync = true" in base_contract
    assert "void SynchronizeBufferWrites(Buffer& buffer);" in base_contract
    assert "constexpr u32 NUM_STORAGE_BUFFERS = static_cast<u32>(Shader::Info::MAX_SSBOS);" in base_contract
    assert 'static_assert(NUM_STORAGE_BUFFERS <= 64, "storage-buffer bitmasks must fit u64");' in base_contract
    assert "EDEN_MAINTAINED_BUFFER_BASE" in cmake
    shutil.copyfile(maintained_base, buffer_overlay / "buffer_cache_base.h")
    # Header search must prefer the PS5-native generated R437 owner over
    # vendor/sources/eden/src; appending this -I selects the wrong template.
    command.insert(command.index("-I" + str(includes[0])),
                   "-I" + str(Path(scratch) / "buffer-pages"))
    command += ["-I" + str(Path(scratch))]
    if platform.system() == "Darwin":
        sdk = next((p for p in (
            Path("/Library/Developer/CommandLineTools/SDKs/MacOSX26.5.sdk"),
            Path("/Library/Developer/CommandLineTools/SDKs/MacOSX27.0.sdk"))
            if (p / "usr/include/c++/v1/__thread/jthread.h").is_file()), None)
        assert sdk, "C++20 Apple SDK missing for host Vulkan syntax witness"
        env["SDKROOT"] = str(sdk)
        shim = Path(scratch) / "arm64-pause-syntax.h"
        shim.write_text(
            "#pragma once\\n#ifdef __aarch64__\\n"
            "#ifndef __builtin_ia32_pause\\n"
            '#define __builtin_ia32_pause() __asm__ __volatile__("yield")\\n'
            "#endif\\n#endif\\n")
        command += ["-target", "arm64-apple-macos15", "-nostdinc++",
                    "-isystem", str(sdk / "usr/include/c++/v1"),
                    "-include", str(shim)]
    def check(source):
        result = subprocess.run(
            command + [str(source)], cwd=ROOT, env=env,
            capture_output=True, text=True, timeout=180)
        return str(source.relative_to(ROOT)), result.returncode, result.stderr[-20000:]
    sources = ([ACTIVE / owner for owner in OWNERS] +
               list(MESH_STAGE_OWNERS) + list(MESH_SPIRV_OWNERS))
    with ThreadPoolExecutor(max_workers=3) as pool:
        checked = list(pool.map(check, sources))
    failures = []
    for owner, code, stderr in checked:
        if code:
            failures.append((owner, stderr))
            print("P24_REAL_VULKAN_TASK_MESH_TU_FAIL", owner, stderr, flush=True)
        else:
            print("P24_REAL_VULKAN_TASK_MESH_TU_PASS", owner, flush=True)
    assert not failures, ("P2.4 maintained Vulkan TU syntax failed", failures)
print("P24_REAL_VULKAN_TASK_MESH_HOST_ONLY_PASS count=8 console=NOT_TESTED", flush=True)
