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
