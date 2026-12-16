#!/usr/bin/env python3
"""Verify both selected OpenGL rasterizer profiles are equivalent to the retired CMake versions."""
from pathlib import Path
root = Path(__file__).resolve().parents[1]
pinned = (root / "vendor/sources/eden/src/video_core/renderer_opengl/gl_rasterizer.cpp").read_text()
maintained = root / "vendor/encore-active/eden/src/video_core/renderer_opengl"
cmake = (root / "headless/CMakeLists.txt").read_text()
old_tail = "        }\n    });\n}\n\nvoid RasterizerOpenGL::DrawIndirect()"
new_tail = "        }\n        static unsigned traced_draws{};\n        if (traced_draws < 3) {\n            ++traced_draws;\n            LOG_INFO(Render_OpenGL, \"EDEN_GUEST_GL_DRAW count={} error={}\", traced_draws, glGetError());\n        }\n    });\n}\n\nvoid RasterizerOpenGL::DrawIndirect()"
assert pinned.count(old_tail) == 1
baseline = pinned.replace(old_tail, new_tail)
# Both maintained OpenGL variants share the same cache null-sentinel contract.
# Reproduce the two reviewed native guards before applying DEV-only changes.
indirect_guards = (
    ("        const auto [buffer, offset] = buffer_cache.GetDrawIndirectBuffer();\n        const GLvoid* const gl_offset =",
     "        const auto [buffer, offset] = buffer_cache.GetDrawIndirectBuffer();\n        // Reject empty/unmapped guest command spans before dereferencing the\n        // null buffer sentinel. Only the selected render backend is affected.\n        if (!buffer) {\n            return;\n        }\n        const GLvoid* const gl_offset ="),
    ("            const auto [draw_buffer, offset_base] = buffer_cache.GetDrawIndirectCount();\n            glBindBuffer(GL_PARAMETER_BUFFER, draw_buffer->Handle());",
     "            const auto [draw_buffer, offset_base] = buffer_cache.GetDrawIndirectCount();\n            if (!draw_buffer) {\n                return;\n            }\n            glBindBuffer(GL_PARAMETER_BUFFER, draw_buffer->Handle());"),
)
for before, after in indirect_guards:
    assert baseline.count(before) == 1, "pinned OpenGL indirect draw moved"
    baseline = baseline.replace(before, after)

# Upstream Lichii/Eglantine b13c4c1: WriteMemory normally preserves
# GPU-written sibling bytes on a touched page, but UnmapMemory is discarding
# the mapping and must not perform that download. Keep this exact upstream
# rasterizer call-site delta in both maintained OpenGL profiles.
unmap_before = "        buffer_cache.WriteMemory(addr, size);\n"
unmap_after = "        buffer_cache.WriteMemory(addr, size, false);\n"
unmap_sig = "void RasterizerOpenGL::UnmapMemory(DAddr addr, u64 size) {"
unmap_next = "\nvoid RasterizerOpenGL::ModifyGPUMemory"
assert baseline.count(unmap_sig) == baseline.count(unmap_next) == 1
unmap_prefix, unmap_tail = baseline.split(unmap_sig, 1)
unmap_body, unmap_suffix = unmap_tail.split(unmap_next, 1)
assert unmap_body.count(unmap_before) == 1, "pinned OpenGL unmap call moved"
assert unmap_after not in unmap_body
unmap_body = unmap_body.replace(unmap_before, unmap_after, 1)
baseline = unmap_prefix + unmap_sig + unmap_body + unmap_next + unmap_suffix
assert baseline.split(unmap_sig, 1)[1].split(unmap_next, 1)[0].count(unmap_after) == 1

# Lichii #2719 / Encore clear-target correctness: the clear call already knows
# layer_count and must pass it to TextureCache so only actually-written layers
# can suppress their pending upload.
clear_before = "    texture_cache.UpdateRenderTargets(true);\n"
clear_after = "    texture_cache.UpdateRenderTargets(true, layer_count);\n"
assert baseline.count(clear_before) == 1
baseline = baseline.replace(clear_before, clear_after, 1)

# The accelerated DMA owner rejects non-representable transfers before
# cache mutation. Replay this reviewed delta in both source copies; only
# the normal owner is selected by CMake.
dma_edits = (
    ("#include <array>\n#include <bitset>",
     "#include <array>\n#include <limits>\n#include <bitset>"),
    ("const Tegra::DMA::ImageOperand& image_operand) {\n    std::scoped_lock lock{buffer_cache.mutex, texture_cache.mutex};",
     "const Tegra::DMA::ImageOperand& image_operand) {\n    // The buffer cache accepts u32 sizes, and GL transfer lengths are signed.\n    // Reject an unrepresentable copy before touching cache state; the DMA\n    // engine retains its bounded software fallback.\n    if (!buffer_operand.FitsByteSize((std::numeric_limits<GLsizei>::max)())) {\n        return false;\n    }\n    const u32 buffer_size = static_cast<u32>(buffer_operand.SizeBytes());\n    std::scoped_lock lock{buffer_cache.mutex, texture_cache.mutex};"),
    ("    const u32 buffer_size = static_cast<u32>(buffer_operand.pitch * buffer_operand.height);\n",
     ""),
)
for before, after in dma_edits:
    assert baseline.count(before) == 1, "pinned OpenGL DMA owner moved"
    baseline = baseline.replace(before, after, 1)

# Query reports can remain GPU-pending even when no buffer is dirty.
# The production OpenGL owner and its development mirror must both retain
# the precise QueryCache condition before the low-accuracy early return.
# Reconstruct the reviewed runtime change instead of weakening the
# byte-for-byte comparison to the pinned source.
query_before = (
    "    if (!Settings::IsGPULevelHigh()) {\n"
    "        return false;\n"
    "    }\n"
    "    if (True(which & VideoCommon::CacheType::TextureCache)) {"
)
query_after = (
    "    // Query reports can still live in the GPU query cache even when\n"
    "    // BufferCache finds no dirty bytes. A native GPFIFO submission must\n"
    "    // not reuse a CPU snapshot over pending query-produced command words.\n"
    "    // Query coherency is mandatory regardless of the NS1 GPU accuracy preset.\n"
    "    if (True(which & VideoCommon::CacheType::QueryCache) &&\n"
    "        query_cache.IsRegionGpuModified(addr, size)) {\n"
    "        return true;\n"
    "    }\n"
) + query_before
flush_sig = "bool RasterizerOpenGL::MustFlushRegion(DAddr addr, u64 size, VideoCommon::CacheType which) {"
flush_end = "\nVideoCore::RasterizerDownloadArea RasterizerOpenGL::GetFlushArea("
assert baseline.count(flush_sig) == baseline.count(flush_end) == 1
flush_prefix, flush_rest = baseline.split(flush_sig, 1)
flush_body, flush_suffix = flush_rest.split(flush_end, 1)
assert flush_body.count(query_before) == 1
assert "query_cache.IsRegionGpuModified(addr, size)" not in flush_body
baseline = flush_prefix + flush_sig + flush_body.replace(
    query_before, query_after, 1
) + flush_end + flush_suffix
assert baseline.split(flush_sig, 1)[1].split(flush_end, 1)[0].count(
    "query_cache.IsRegionGpuModified(addr, size)"
) == 1

# Replay the reviewed compute-indirect and physical inline-DMA admission deltas.
for before, after in (
    ("    if (indirect_address) {\n        // DispatchIndirect\n        static constexpr auto sync_info = VideoCommon::ObtainBufferSynchronize::FullSynchronize;\n        const auto post_op = VideoCommon::ObtainBufferOperation::DiscardWrite;\n        const auto [buffer, offset] =\n            buffer_cache.ObtainBuffer(*indirect_address, 12, sync_info, post_op);\n        glBindBuffer(GL_DISPATCH_INDIRECT_BUFFER, buffer->Handle());\n        glDispatchComputeIndirect(static_cast<GLintptr>(offset));\n        return;\n    }\n",
     "    if (indirect_address) {\n        // DispatchIndirect\n        static constexpr auto sync_info = VideoCommon::ObtainBufferSynchronize::FullSynchronize;\n        const auto post_op = VideoCommon::ObtainBufferOperation::DoNothing;\n        const auto [buffer, offset] =\n            buffer_cache.ObtainBuffer(*indirect_address, 12, sync_info, post_op);\n        if (!buffer || buffer->SizeBytes() < 12 || offset % 4 != 0 ||\n            offset > buffer->SizeBytes() - 12 || buffer->Handle() == 0) {\n            return;\n        }\n        buffer->MarkUsage(offset, 12);\n        glMemoryBarrier(GL_COMMAND_BARRIER_BIT | GL_SHADER_STORAGE_BARRIER_BIT |\n                        GL_SHADER_IMAGE_ACCESS_BARRIER_BIT | GL_UNIFORM_BARRIER_BIT |\n                        GL_TEXTURE_FETCH_BARRIER_BIT);\n        glBindBuffer(GL_DISPATCH_INDIRECT_BUFFER, buffer->Handle());\n        glDispatchComputeIndirect(static_cast<GLintptr>(offset));\n        ++num_queued_commands;\n        has_written_global_memory |= pipeline->WritesGlobalMemory();\n        return;\n    }\n"),
    ("void RasterizerOpenGL::AccelerateInlineToMemory(GPUVAddr address, size_t copy_size,\n                                                std::span<const u8> memory) {\n    auto cpu_addr = gpu_memory->GpuToCpuAddress(address);\n    if (!cpu_addr) [[unlikely]] {\n        gpu_memory->WriteBlock(address, memory.data(), copy_size);\n        return;\n    }\n    gpu_memory->WriteBlockUnsafe(address, memory.data(), copy_size);\n    {\n        std::unique_lock<std::recursive_mutex> lock{buffer_cache.mutex};\n        if (!buffer_cache.InlineMemory(*cpu_addr, copy_size, memory)) {\n            buffer_cache.WriteMemory(*cpu_addr, copy_size);\n        }\n    }\n    {\n        std::scoped_lock lock_texture{texture_cache.mutex};\n        texture_cache.WriteMemory(*cpu_addr, copy_size);\n    }\n    shader_cache.InvalidateRegion(*cpu_addr, copy_size);\n    query_cache.InvalidateRegion(*cpu_addr, copy_size);\n}\n",
     "void RasterizerOpenGL::AccelerateInlineToMemory(GPUVAddr address, size_t copy_size,\n                                                std::span<const u8> memory) {\n    if (copy_size == 0 || copy_size > memory.size()) {\n        return;\n    }\n    auto cpu_addr = gpu_memory->GpuToCpuAddress(address);\n    if (!cpu_addr) [[unlikely]] {\n        gpu_memory->WriteBlock(address, memory.data(), copy_size);\n        return;\n    }\n    // One translated physical interval is valid only for contiguous GMMU pages.\n    // The ordinary WriteBlock path invalidates every translated physical span.\n    if (!gpu_memory->IsGranularRange(address, copy_size) &&\n        !gpu_memory->IsContinuousRange(address, copy_size)) {\n        if (!gpu_memory->IsFullyMappedRange(address, copy_size)) {\n            return;\n        }\n        gpu_memory->WriteBlock(address, memory.data(), copy_size);\n        return;\n    }\n    gpu_memory->WriteBlockUnsafe(address, memory.data(), copy_size);\n    {\n        std::unique_lock<std::recursive_mutex> lock{buffer_cache.mutex};\n        if (!buffer_cache.InlineMemory(*cpu_addr, copy_size, memory)) {\n            buffer_cache.WriteMemory(*cpu_addr, copy_size);\n        }\n    }\n    {\n        std::scoped_lock lock_texture{texture_cache.mutex};\n        texture_cache.WriteMemory(*cpu_addr, copy_size);\n    }\n    shader_cache.InvalidateRegion(*cpu_addr, copy_size);\n    query_cache.InvalidateRegion(*cpu_addr, copy_size);\n}\n"),
):
    assert baseline.count(before) == 1, "pinned OpenGL inline/indirect owner moved"
    baseline = baseline.replace(before, after, 1)
dma_acquire = "        buffer_cache.ObtainBuffer(buffer_operand.address, buffer_size, sync_info, post_op);"
dma_guard = "\n    // The fallback buffer may have a valid backend handle but no guest storage.\n    if (!buffer || buffer_size == 0 || buffer->SizeBytes() < buffer_size ||\n        offset > buffer->SizeBytes() - buffer_size || buffer->Handle() == 0) {\n        return false;\n    }"
assert baseline.count(dma_acquire) == 1
baseline = baseline.replace(dma_acquire, dma_acquire + dma_guard, 1)
for before, after in (
    ("    const auto post_op = IS_IMAGE_UPLOAD ? VideoCommon::ObtainBufferOperation::DoNothing\n                                         : VideoCommon::ObtainBufferOperation::MarkAsWritten;", "    // Acquisition alone must not publish a GPU write: alignment and the\n    // backend handle still need to be accepted.\n    static constexpr auto post_op = VideoCommon::ObtainBufferOperation::DoNothing;"),
    ("        if (offset % BytesPerBlock(image->info.format)) {\n            return false;\n        }\n        texture_cache.DownloadImageIntoBuffer(", "        const u32 block_bytes = BytesPerBlock(image->info.format);\n        if (block_bytes == 0 || offset % block_bytes != 0 ||\n            !buffer_cache.MarkObtainedBufferWritten(buffer_operand.address, buffer_size,\n                                                   *buffer, offset)) {\n            return false;\n        }\n        texture_cache.DownloadImageIntoBuffer("),
):
    assert baseline.count(before) == 1, "DMA write admission anchor moved"
    baseline = baseline.replace(before, after, 1)
# Replay the exact pre-lock fragmented indirect dispatch admission.
dispatch_start = "void RasterizerOpenGL::DispatchCompute() {"
dispatch_end = "\n}\n"
start = baseline.index(dispatch_start)
end = baseline.index(dispatch_end, start)
body = baseline[start:end]
decl = "    const auto& qmd{kepler_compute->launch_description};\n    auto indirect_address = kepler_compute->GetIndirectComputeAddress();\n"
preflight = "    const auto& qmd{kepler_compute->launch_description};\n    auto indirect_address = kepler_compute->GetIndirectComputeAddress();\n    std::array<u32, 3> dim{qmd.grid_dim_x, qmd.grid_dim_y, qmd.grid_dim_z};\n    // An indirect command spans three guest words, not necessarily one\n    // physical allocation. Gather fragmented mappings before cache locks:\n    // ReadBlock flushes GPU owners and may acquire the same cache mutexes.\n    if (indirect_address.has_value()) {\n        const auto address = *indirect_address;\n        constexpr size_t bytes = 3 * sizeof(u32);\n        if (address % sizeof(u32) != 0) {\n            return;\n        }\n        if (!gpu_memory->IsGranularRange(address, bytes) &&\n            !gpu_memory->IsContinuousRange(address, bytes)) {\n            if (!gpu_memory->IsFullyMappedRange(address, bytes)) {\n                return;\n            }\n            gpu_memory->ReadBlock(address, dim.data(), bytes);\n            indirect_address.reset();\n        }\n    }\n    // A direct dispatch with an empty axis launches no workgroups. Do not\n    // publish storage/image writes for a command that cannot execute a shader.\n    if (!indirect_address && (dim[0] == 0 || dim[1] == 0 || dim[2] == 0)) {\n        return;\n    }\n    // The gathered dimensions now reach glDispatchCompute as direct counts.\n    // Check the real host limits only on this exceptional readback path.\n    if (kepler_compute->GetIndirectComputeAddress() && !indirect_address) {\n        for (GLuint axis = 0; axis < dim.size(); ++axis) {\n            GLint limit = 0;\n            glGetIntegeri_v(GL_MAX_COMPUTE_WORK_GROUP_COUNT, axis, &limit);\n            if (limit <= 0 || dim[axis] > static_cast<u32>(limit)) {\n                return;\n            }\n        }\n    }\n"
assert body.count(decl) == 1
body = body.replace(decl, "", 1)
flush = "    gpu_memory->FlushCaching();\n"
assert body.count(flush) == 1
body = body.replace(flush, flush+preflight, 1)
direct = "    glDispatchCompute(qmd.grid_dim_x, qmd.grid_dim_y, qmd.grid_dim_z);"
assert body.count(direct) == 1
body = body.replace(direct, "    glDispatchCompute(dim[0], dim[1], dim[2]);", 1)
configure_old = "    pipeline->Configure();"
configure_new = "    if (!pipeline->Configure()) {\n        return;\n    }"
assert body.count(configure_old) == 1
body = body.replace(configure_old, configure_new, 1)
baseline = baseline[:start]+body+baseline[end:]
assert (maintained / "gl_rasterizer.cpp").read_text() == baseline
dev = "#include \"dev_render_passes.inc\"\n#include \"performance.h\"\n" + baseline
assert dev.count("        static unsigned traced_draws{};") == 1
dev = dev.replace("        static unsigned traced_draws{};", "        CaptureDevelopmentPass();\n        static unsigned traced_draws{};")
draw_sig = "void RasterizerOpenGL::Draw(bool is_indexed, u32 instance_count) {"
assert dev.count(draw_sig) == 1
dev = dev.replace(draw_sig, draw_sig + "\n    ::Eden::Performance::Timer draw_timer(::Eden::Performance::rasterizer_draw);")
assert (maintained / "gl_rasterizer_dev.cpp").read_text() == dev
assert "CaptureDevelopmentPass();" not in baseline
assert "rasterizer_draw" not in baseline
assert 'list(APPEND video_sources "${EDEN_MAINTAINED_GL_RASTERIZER}")' in cmake
assert '"${EDEN_MAINTAINED_GL_RASTERIZER_ROOT}/gl_rasterizer_dev.cpp"' not in cmake
assert '"${EDEN_MAINTAINED_GL_RASTERIZER_ROOT}/gl_rasterizer.cpp"' in cmake
assert 'target_include_directories(video_core PRIVATE "${EDEN_PORT_DIR}")' in cmake
assert 'write_derived("${PORT_BUILD_DIR}/gl_rasterizer.cpp"' not in cmake
assert 'file(READ "${PROJECT_SOURCE_DIR}/src/video_core/renderer_opengl/gl_rasterizer.cpp"' not in cmake
print("MAINTAINED_OPENGL_RASTERIZER_PARITY_PASS native_selected=normal dev_source=reviewed no_second_profile=1")

# GLASM emission and actual binding must agree on the final merged reflection.
shader_cache = (maintained / "gl_shader_cache.cpp").read_text()
compute = (maintained / "gl_compute_pipeline.cpp").read_text()
graphics = (maintained / "gl_graphics_pipeline.cpp").read_text()
merge = shader_cache.index("programs[index] = MergeDualVertexPrograms(")
budget = shader_cache.index("u32 total_storage_buffers{};", merge)
emission = shader_cache.index("const auto runtime_info = MakeRuntimeInfo(", budget)
assert merge < budget < emission
assert "total_storage_buffers += Shader::NumDescriptors(program_vb" not in shader_cache
assert "const size_t first_index = uses_vertex_a && uses_vertex_b ? 1 : 0;" in shader_cache
assert shader_cache[budget:emission].count("if (key.unique_hashes[index] == 0 && !is_emulated_stage)") == 2
assert "total_storage_buffers <= glasm_storage_buffer_limit" in shader_cache
assert "num_storage_buffers <= device.GetMaxGLASMStorageBufferBlocks()" in shader_cache
assert "!is_glasm || num_storage_buffers <= device.GetMaxGLASMStorageBufferBlocks()" in compute
assert "!assembly_shaders || num_storage_buffers <= device.GetMaxGLASMStorageBufferBlocks()" in graphics
print("MAINTAINED_OPENGL_STORAGE_REFLECTION_SOURCE_PASS")

# Actual hardware limits must reach the same translation and emission owners.
device_source = (maintained / "gl_device.cpp").read_text()
device_header = (maintained / "gl_device.h").read_text()
for limit in ("GL_MAX_VERTEX_SHADER_STORAGE_BLOCKS",
              "GL_MAX_TESS_CONTROL_SHADER_STORAGE_BLOCKS",
              "GL_MAX_TESS_EVALUATION_SHADER_STORAGE_BLOCKS",
              "GL_MAX_GEOMETRY_SHADER_STORAGE_BLOCKS",
              "GL_MAX_FRAGMENT_SHADER_STORAGE_BLOCKS",
              "GL_MAX_COMPUTE_SHADER_STORAGE_BLOCKS",
              "GL_MAX_COMBINED_SHADER_STORAGE_BLOCKS",
              "GL_MAX_SHADER_STORAGE_BUFFER_BINDINGS"):
    assert limit in device_source
assert "GetMaxStorageBuffers(Shader::Stage stage)" in device_header
assert "GetMaxCombinedStorageBuffers() const noexcept" in device_header
assert "std::ranges::transform(LIMIT_SSBOS, max_storage_buffers.begin(), storage_limit);" in device_source
assert "info.max_per_stage_descriptor_storage_buffers = device.GetMaxStorageBuffers(stage);" in shader_cache
assert "info.max_descriptor_set_storage_buffers = device.GetMaxCombinedStorageBuffers();" in shader_cache
assert shader_cache.count("Shader::StageFromIndex(index == 0 ? 0 : index - 1)") == 2
assert shader_cache.count("TranslateProgram(pools.inst, pools.block, env, cfg, stage_host_info)") == 3
assert "if (!assembly && count > device.GetMaxStorageBuffers(stage))" in shader_cache
assert "if (!assembly && total_storage_buffers > device.GetMaxCombinedStorageBuffers())" in shader_cache
assert "num_storage_buffers > device.GetMaxStorageBuffers(Shader::Stage::Compute)" in shader_cache
assert "num_storage_buffers > device.GetMaxCombinedStorageBuffers()" in shader_cache
assert "video_core/renderer_opengl/gl_device.cpp" in (
    root / "vendor/encore-active/eden/tooling/active-tu-overrides.txt").read_text()
print("MAINTAINED_OPENGL_HARDWARE_STORAGE_LIMIT_SOURCE_PASS")
