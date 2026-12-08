#!/usr/bin/env python3
"""Native indirect-draw null sentinel: compile real cache binding/getter bodies."""
from pathlib import Path
import shutil
import subprocess
import tempfile

root = Path(__file__).resolve().parents[1]
cache = (root / "vendor/encore-active/eden/src/video_core/buffer_cache/buffer_cache.h").read_text()
raster = (root / "vendor/encore-active/eden/src/video_core/renderer_vulkan/vulkan_rasterizer.cpp").read_text()
legacy = (root / "vendor/sources/eden/src/video_core/buffer_cache/buffer_cache.h").read_text()

def method(source, signature, end="\ntemplate <class P>"):
    at = source.index(signature)
    assert source.count(signature) == 1
    tail = source.find(end, at+len(signature))
    if tail < 0:
        # GetDrawIndirectBuffer is the final method before the namespace close.
        tail = source.index("\n} // namespace VideoCommon", at)
    return source[at:tail].rstrip()

names = [
    "void BufferCache<P>::BindHostDrawIndirectBuffers() {",
    "std::pair<typename BufferCache<P>::Buffer*, u64> BufferCache<P>::GetDrawIndirectCount() {",
    "std::pair<typename BufferCache<P>::Buffer*, u64> BufferCache<P>::GetDrawIndirectBuffer() {"
]
sections = [method(cache, name) for name in names]
admission = method(cache, "bool BufferCache<P>::UpdateGraphicsBuffers(bool is_indexed) {")
assert admission.index("while (channel_state->has_deleted_buffers)") < admission.index("GetDrawIndirectBuffer()") < admission.index("if (span_admission_failed)")
assert "current_draw_indirect->include_count && !GetDrawIndirectCount().first" in admission
assert all("NULL_BUFFER_ID || binding.size == 0" in sec for sec in sections)
assert all("!buffer->Handle()" in sec for sec in sections)
assert all("buffer->IsFallback()" in sec for sec in sections)
assert all(sec.index("!buffer->Handle()") < sec.index("TouchBuffer") if
           "TouchBuffer" in sec else sec.index("!buffer->Handle()") < sec.index("return {buffer, offset}")
           for sec in sections)
assert all("NULL_BUFFER_ID || binding.size == 0" not in method(legacy, name.replace("Buffer*, u64>", "Buffer*, u32>"))
           for name in names)
draw = method(raster, "void RasterizerVulkan::DrawIndirect() {", "\nvoid RasterizerVulkan::DrawTexture()")
# The selected Vulkan owner now accepts either a direct cache handle or a
# post-gather GPU handle. The older pointer-based null test belongs solely to
# the disabled bridge, not to the active rasterizer.
assert draw.count("buffer_cache.GetDrawIndirectGpuBuffer()") == 1
assert draw.count("if (buffer_obj == VK_NULL_HANDLE)") == 1
assert draw.index("if (buffer_obj == VK_NULL_HANDLE)") < draw.index("scheduler.Record(")
assert draw.index("if (!draw_buffer)") < draw.index("draw_buffer->Handle()")
assert draw.count("if (!draw_buffer)") == 1
assert draw.count("CanExecuteRecordedDraw()") == 3
assert draw.count("buffer_obj, offset") >= 3
assert draw.count("buffer_cache.SetDrawIndirect(") == 2
assert "buffer_cache.SetDrawIndirect(nullptr);" in draw
# Vulkan feature/stride admission is now before resource/descriptor binding.
for required in ("device.CanDrawIndirectCount()", "device.CanDrawIndirectMulti(",
                 "device.CanDrawIndirectByteCount(", "maxDrawIndirectCount"):
    assert required in draw
assert draw.index("device.CanDrawIndirectCount()") < draw.index("buffer_cache.SetDrawIndirect(&params);")
# The portable owner owns the identical command/feature validation contract.
portable=(root / "vendor/encore-active/eden/src/video_core/renderer_vulkan/vk_rasterizer.cpp").read_text()
portable_draw=method(portable,"void RasterizerVulkan::DrawIndirect() {",
                     "\nvoid RasterizerVulkan::DrawTexture()")
assert "buffer_cache.GetDrawIndirectGpuBuffer()" in portable_draw
assert portable_draw.index("if (buffer_obj == VK_NULL_HANDLE)") < portable_draw.index("scheduler.Record(")
assert portable_draw.index("if (!draw_buffer || draw_buffer->Handle() == VK_NULL_HANDLE)") < portable_draw.index("draw_buffer_obj = draw_buffer->Handle()")
for required in ("device.CanDrawIndirectCount()", "device.CanDrawIndirectMulti(",
                 "device.CanDrawIndirectByteCount(", "maxDrawIndirectCount"):
    assert required in portable_draw
# Both native OpenGL profiles also use this shared BufferCache getter.
for profile in ("gl_rasterizer.cpp", "gl_rasterizer_dev.cpp"):
    gl = (root / "vendor/encore-active/eden/src/video_core/renderer_opengl" / profile).read_text()
    gl_draw = method(gl, "void RasterizerOpenGL::DrawIndirect() {", "\nvoid RasterizerOpenGL::DrawTexture()")
    assert gl_draw.index("if (!buffer)") < gl_draw.index("buffer->Handle()"), profile
    assert gl_draw.index("if (!draw_buffer)") < gl_draw.index("draw_buffer->Handle()"), profile

# Disabled post-store experiment must not reintroduce a null Vulkan submit.
deferred = (root / "vendor/encore-active/eden/src/video_core/renderer_vulkan/vk_rasterizer_deferred.cpp").read_text()
guest_draw = method(deferred, "void RasterizerVulkan::DrawIndirect() {", "\nvoid RasterizerVulkan::DrawTexture()")
# The disabled bridge is a historical pointer-based owner. Preserve its
# original null and pipeline checks, without incorrectly claiming that its
# command source semantics match current GPU-gathered Vulkan.
assert guest_draw.count("CanExecuteDraw()") == 3
assert guest_draw.index("if (!buffer)") < guest_draw.index("buffer->Handle()")
assert guest_draw.index("if (!draw_buffer)") < guest_draw.index("draw_buffer->Handle()")
# The native mesh indirect ABI remains an explicit refusal, not a legacy draw.
native_indirect_mesh_guard = "        // A native mesh indirect command has a different buffer ABI.\n        // Reject it explicitly; invoking legacy DrawIndirect would use the\n        // wrong command format and could corrupt the render stream.\n        if (mesh_draw) {\n            ::Eden::Performance::RecordGraphicsDrawDrop(\n                ::Eden::Performance::GraphicsDrawDrop::ConfigureRejected);\n            LOG_ERROR(Render_Vulkan, \"Task/Mesh indirect draw unsupported\");\n            return;\n        }\n"
assert draw.count(native_indirect_mesh_guard) == 1
assert draw.index("if (mesh_draw)") < draw.index("GetDrawIndirectGpuBuffer()")
# The active owner refuses mesh and unsupported Vulkan indirect extensions
# before attempting a live GPU handle; the legacy bridge lacks those gates.
native_indirect_admission = "PrepareDraw(params.is_indexed, std::nullopt, [this, &params] {"
legacy_indirect_admission = "PrepareDraw(params.is_indexed, [this, &params] {"
assert draw.count(native_indirect_admission) == 1
assert guest_draw.count(legacy_indirect_admission) == 1
assert "GetDrawIndirectGpuBuffer()" not in guest_draw
assert "CanDrawIndirectCount()" not in guest_draw
prepare = method(raster, "void RasterizerVulkan::PrepareDraw(bool is_indexed,",
                 "\nvoid RasterizerVulkan::CollectAttributeHandleRuns(")
assert prepare.index("if (!mesh_group_count)") < prepare.index("pipeline->Configure(is_indexed)")
assert prepare.index("if (!validate_mesh_pipeline()) return;") < prepare.index("pipeline->Configure(is_indexed)")


code = r"""
#include <array>
#include <cassert>
#include <cstddef>
#include <cstdint>
#include <utility>
#include <vector>
using u32 = std::uint32_t;
using u64 = std::uint64_t;
using DAddr = std::uint64_t;
using BufferId = u32;
constexpr BufferId NULL_BUFFER_ID = 0;
struct Binding {
    DAddr device_addr{}; u32 size{}; BufferId buffer_id{};
    u32 segment_first{}, segment_count{};
};
struct State { Binding count_buffer_binding{}; Binding indirect_buffer_binding{}; bool has_deleted_buffers{}; };
namespace Dirty { enum : unsigned { IndexBuffer, VertexBuffers, VertexBuffer0 }; }
constexpr u32 NUM_VERTEX_BUFFERS=4;
struct Maxwell { struct { std::array<bool, NUM_VERTEX_BUFFERS+2> flags{}; } dirty; };
struct Indirect { bool include_count{}; };
template <class P> struct BufferCache {
    struct Buffer {
        u64 base{100};
        bool valid{true}, ready{true}, fallback{};
        unsigned marks{};
        u64 Handle() const { return ready ? 17u : 0u; }
        bool IsFallback() const { return fallback; }
        void MarkUsage(u64,u32 bytes) {assert(bytes);++marks;}
    };
    struct Slots : std::array<Buffer,3> {
        bool contains(BufferId id) const {return id>0 && id<this->size();}
    } slot_buffers{};
    std::pair<Buffer*,u64> LookupCPUBuffer(DAddr address,u32 bytes) {
        if(!bytes || address<100) return {nullptr,0};
        auto id=address==124?2u:1u;
        auto& b=slot_buffers[id];
        if(!b.valid)return {nullptr,0};
        return {&b,address-b.base};
    }
    State* channel_state{};
    Indirect* current_draw_indirect{};
    Maxwell engine{};
    Maxwell* maxwell3d=&engine;
    bool span_admission_failed{}, prepared_indirect_gpu_valid{}, index_valid{true}, retry_once{};
    // UpdateGraphicsBuffers validates a fragmented indirect range against
    // the actual graphics segment pool before allowing the draw.
    std::vector<unsigned> graphics_segments{};
    unsigned updates{}, touches{}, syncs{};
    void DoUpdateGraphicsBuffers(bool) { ++updates; if (retry_once) { retry_once=false; channel_state->has_deleted_buffers=true; } }
    bool ValidateIndexBinding() const { return index_valid; }
    bool UpdateGraphicsBuffers(bool);
    void TouchBuffer(Buffer&, BufferId id) { assert(id); ++touches; }
    void SynchronizeBuffer(Buffer&, DAddr, u32 bytes) {
        assert(bytes); ++syncs;
    }
    void BindHostDrawIndirectBuffers();
    std::pair<Buffer*,u64> GetDrawIndirectCount();
    std::pair<Buffer*,u64> GetDrawIndirectBuffer();
};
""" + "\n\n".join("template <class P>\n"+s for s in sections+[admission]) + r"""
int main() {
    State state{};
    Indirect params{};
    BufferCache<void> cache{};
    cache.channel_state = &state;
    cache.current_draw_indirect = &params;
    // Null sentinel must never be synchronized or used as a command buffer.
    auto empty = cache.GetDrawIndirectBuffer();
    assert(empty.first == nullptr && empty.second == 0);
    assert(cache.GetDrawIndirectCount().first == nullptr);
    params.include_count = true;
    cache.BindHostDrawIndirectBuffers();
    assert(cache.syncs == 0 && cache.touches == 0);
    // A real mapped indirect command is still synchronized and offset.
    state.indirect_buffer_binding = {112,64,1};
    assert(cache.GetDrawIndirectBuffer().first == &cache.slot_buffers[1]);
    assert(cache.GetDrawIndirectBuffer().second == 12);
    cache.BindHostDrawIndirectBuffers();
    assert(cache.syncs == 1 && cache.touches == 1);
    // Missing count buffer must not borrow the normal indirect buffer.
    assert(cache.GetDrawIndirectCount().first == nullptr);
    state.count_buffer_binding = {124,4,2};
    assert(cache.GetDrawIndirectCount().first == &cache.slot_buffers[2]);
    cache.BindHostDrawIndirectBuffers();
    assert(cache.syncs == 3 && cache.touches == 3);
    state.indirect_buffer_binding.size = 0;
    assert(cache.GetDrawIndirectBuffer().first == nullptr);
    cache.BindHostDrawIndirectBuffers();
    assert(cache.syncs == 4 && cache.touches == 4);
    // A non-count draw touches only the live indirect binding.
    state.indirect_buffer_binding = {112,64,1};
    params.include_count = false;
    cache.BindHostDrawIndirectBuffers();
    assert(cache.syncs == 5 && cache.touches == 5);
    assert(cache.slot_buffers[1].marks==3);
    assert(cache.slot_buffers[2].marks==2);
    // A cached ID with the wrong owner or an unaligned offset cannot bind.
    state.indirect_buffer_binding={112,64,2};
    assert(cache.GetDrawIndirectBuffer().first==nullptr);
    cache.BindHostDrawIndirectBuffers();
    assert(cache.syncs==5);
    state.indirect_buffer_binding={113,64,1};
    assert(cache.GetDrawIndirectBuffer().first==nullptr);
    cache.BindHostDrawIndirectBuffers();
    assert(cache.syncs==5);
    state.indirect_buffer_binding={100+(u64{1}<<32),64,1};
    assert(cache.GetDrawIndirectBuffer().second==(u64{1}<<32));
    cache.slot_buffers[1].valid=false;
    assert(cache.GetDrawIndirectBuffer().first==nullptr);
    cache.BindHostDrawIndirectBuffers();
    assert(cache.syncs==5);
    // Slot ownership and a non-null C++ pointer are insufficient: a driver
    // allocation may have failed, or this may be the deliberate null buffer.
    cache.slot_buffers[1].valid=true;
    state.indirect_buffer_binding={112,64,1};
    cache.slot_buffers[1].ready=false;
    assert(cache.GetDrawIndirectBuffer().first==nullptr);
    cache.BindHostDrawIndirectBuffers();
    assert(cache.syncs==5 && cache.touches==5);
    cache.slot_buffers[1].ready=true;
    cache.slot_buffers[1].fallback=true;
    assert(cache.GetDrawIndirectBuffer().first==nullptr);
    cache.BindHostDrawIndirectBuffers();
    assert(cache.syncs==5 && cache.touches==5);
    cache.slot_buffers[1].fallback=false;
    params.include_count=true;
    state.count_buffer_binding={124,4,2};
    cache.slot_buffers[2].ready=false;
    assert(cache.GetDrawIndirectCount().first==nullptr);
    cache.BindHostDrawIndirectBuffers();
    assert(cache.syncs==6 && cache.touches==6); // command only
    cache.slot_buffers[2].ready=true;
    cache.slot_buffers[2].fallback=true;
    assert(cache.GetDrawIndirectCount().first==nullptr);
    cache.BindHostDrawIndirectBuffers();
    assert(cache.syncs==7 && cache.touches==7); // command only
    cache.slot_buffers[2].fallback=false;
    cache.slot_buffers[1].valid=false; // invalidate command owner for admission
    // Admission must fail before binding any geometry or storage resources.
    assert(!cache.UpdateGraphicsBuffers(false));
    assert(cache.span_admission_failed && cache.syncs==7);
    for (bool dirty : cache.engine.dirty.flags) assert(dirty);
    cache.slot_buffers[1].valid=true;
    state.indirect_buffer_binding={112,64,1};
    params.include_count=true;
    state.count_buffer_binding={};
    assert(!cache.UpdateGraphicsBuffers(false));
    state.count_buffer_binding={124,4,2};
    cache.retry_once=true;
    auto previous_updates=cache.updates;
    assert(cache.UpdateGraphicsBuffers(true));
    assert(cache.updates==previous_updates+2 && !cache.span_admission_failed);
    // Non-count draws ignore an absent count owner, and direct draws ignore both.
    params.include_count=false; state.count_buffer_binding={};
    assert(cache.UpdateGraphicsBuffers(false));
    // A real fragmented indirect command is admitted only if its complete
    // segment list is still present. No direct buffer handle is borrowed.
    state.indirect_buffer_binding={};
    state.indirect_buffer_binding.size=64;
    state.indirect_buffer_binding.segment_first=0;
    state.indirect_buffer_binding.segment_count=2;
    cache.graphics_segments={1,2};
    assert(cache.UpdateGraphicsBuffers(false));
    state.indirect_buffer_binding.segment_first=2;
    assert(!cache.UpdateGraphicsBuffers(false));
    assert(cache.span_admission_failed);
    state.indirect_buffer_binding.segment_first=0;
    state.indirect_buffer_binding.segment_count=3;
    assert(!cache.UpdateGraphicsBuffers(false));
    state.indirect_buffer_binding.segment_count=2;
    assert(cache.UpdateGraphicsBuffers(false));
    cache.current_draw_indirect=nullptr; state.indirect_buffer_binding={};
    assert(cache.UpdateGraphicsBuffers(false));
    assert(cache.syncs==7);
}
"""
compiler = shutil.which("c++") or shutil.which("clang++") or shutil.which("g++")
assert compiler, "C++ compiler required"
with tempfile.TemporaryDirectory(prefix="encore-indirect-null-") as tmp:
    source = Path(tmp) / "indirect.cpp"
    source.write_text(code)
    for opt in ("-O0", "-O2"):
        binary = Path(tmp) / ("indirect" + opt)
        subprocess.run([compiler, "-std=c++20", opt, "-Wall", "-Wextra",
                        "-Werror", "-fsanitize=undefined",
                        "-fno-sanitize-recover=all", str(source), "-o",
                        str(binary)], check=True, timeout=45)
        subprocess.run([str(binary)], check=True, timeout=20)
        print("NATIVE_INDIRECT_NULL_BINDING_PASS", opt)

# The maintained GPU gather is recorded BEFORE the indirect fetch barrier.
# Compile the actual selected BufferCache member, not a copied implementation.
base = (root / "vendor/encore-active/eden/src/video_core/buffer_cache/buffer_cache_base.h").read_text()
begin = "    [[nodiscard]] bool PrepareDrawIndirectGpuBuffer() {"
end = "\n    template <typename Func>"
assert base.count(begin) == 1
at = base.index(begin)
guard = base[at:base.index(end, at)]
assert guard.count("GetDrawIndirectGpuBuffer().first") == 1
assert guard.count("runtime.BarrierBeforeIndirectRead();") == 2  # requires + guarded call
assert "if constexpr (requires { runtime.BarrierBeforeIndirectRead(); })" in guard
assert guard.index("GetDrawIndirectGpuBuffer().first") < guard.index("runtime.BarrierBeforeIndirectRead();")
assert guard.index("if constexpr (requires { runtime.BarrierBeforeIndirectRead(); })") < guard.rindex("runtime.BarrierBeforeIndirectRead();")
runtime_h = (root / "vendor/encore-active/eden/src/video_core/renderer_vulkan/vk_buffer_cache.h").read_text()
assert "void BarrierBeforeIndirectRead();" in runtime_h
# The previous inline method forced vk_scheduler.h into vk_query_cache.h
# before QueryCacheParams was defined and broke the full Linux runtime build.
assert '#include "video_core/renderer_vulkan/vk_scheduler.h"' not in runtime_h
for cpp_owner in (
    "vendor/encore-active/eden/src/video_core/renderer_vulkan/vk_buffer_cache.cpp",
    "vendor/encore-active/eden/src/video_core/renderer_vulkan/vk_buffer_cache_cost.cpp",
    "headless/vk_buffer_cache_shutdown_ps5.cpp",
):
    owner = (root / cpp_owner).read_text()
    begin = "void BufferCacheRuntime::BarrierBeforeIndirectRead() {"
    end = "\nvoid BufferCacheRuntime::ClearBuffer("
    assert owner.count(begin) == 1, cpp_owner
    barrier = owner[owner.index(begin):owner.index(end, owner.index(begin))]
    assert "VK_PIPELINE_STAGE_DRAW_INDIRECT_BIT" in barrier, cpp_owner
    assert "VK_ACCESS_INDIRECT_COMMAND_READ_BIT" in barrier, cpp_owner
    assert barrier.index("scheduler.RequestOutsideRenderPassOperationContext();") < barrier.index("scheduler.Record(")
    assert "command.PipelineBarrier(vk::PIPELINE_STAGE_GRAPHICS_COMPUTE_TRANSFER," in barrier
native_cmake = (root / "headless/vulkan.cmake").read_text()
assert 'configure_file("${EDEN_PORT_DIR}/vk_buffer_cache_shutdown_ps5.cpp"' in native_cmake
gather_code = r"""
#include <cassert>
#include <cstdint>
#include <utility>
#include <vector>
using u64=std::uint64_t;
struct Binding {unsigned segment_count{};};
struct State {Binding indirect_buffer_binding{};};
struct Draw {};
struct Runtime {
    bool valid{true};
    std::vector<char> order{};
    unsigned PrepareMultiRangeIndirectBuffer(u64) {return 1;}
    void BarrierBeforeIndirectRead() {order.push_back('B');}
};
struct RuntimeNoGather {
    std::vector<char> order{};
};
template <class R>
struct Cache {
    R& runtime;
    State* channel_state;
    Draw* current_draw_indirect{};
    bool span_admission_failed{};
    std::pair<unsigned,u64> GetDrawIndirectGpuBuffer() {
        runtime.order.push_back('G');
        if constexpr (requires { runtime.valid; }) {
            return {runtime.valid ? 1u : 0u, 0};
        }
        return {0,0};
    }
INJECT
};
int main() {
    State state{};
    Draw guest{};
    Runtime rt{};
    Cache<Runtime> cache{rt, &state, &guest};
    assert(cache.PrepareDrawIndirectGpuBuffer());
    assert(rt.order.empty()); // direct binding: no gather
    state.indirect_buffer_binding.segment_count=2;
    assert(cache.PrepareDrawIndirectGpuBuffer());
    assert((rt.order == std::vector<char>{'G','B'}));
    rt.order.clear(); rt.valid=false;
    assert(!cache.PrepareDrawIndirectGpuBuffer());
    assert(cache.span_admission_failed);
    assert((rt.order == std::vector<char>{'G'})); // never barrier failed gather
    rt.order.clear(); rt.valid=true;
    cache.current_draw_indirect=nullptr;
    assert(cache.PrepareDrawIndirectGpuBuffer());
    assert(rt.order.empty());
    RuntimeNoGather ng{};
    Cache<RuntimeNoGather> other{ng, &state, &guest};
    assert(other.PrepareDrawIndirectGpuBuffer());
    assert(ng.order.empty());
}
""".replace("INJECT", guard)
with tempfile.TemporaryDirectory(prefix="encore-indirect-gather-fence-") as tmp:
    source = Path(tmp) / "gather.cpp"
    source.write_text(gather_code)
    for opt in ("-O0", "-O2"):
        binary = Path(tmp) / ("gather"+opt)
        subprocess.run([compiler, "-std=c++20", opt, "-Wall", "-Wextra",
                        "-Werror", "-fsanitize=undefined",
                        "-fno-sanitize-recover=all", str(source), "-o",
                        str(binary)], check=True, timeout=45)
        subprocess.run([str(binary)], check=True, timeout=20)
        print("NATIVE_INDIRECT_GATHER_BARRIER_PASS", opt)
