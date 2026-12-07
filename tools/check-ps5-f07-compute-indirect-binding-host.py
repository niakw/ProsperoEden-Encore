#!/usr/bin/env python3
"""F07 P0.3: execute selected Vulkan compute-indirect command path on the host.

The source fragment is taken verbatim from active DispatchCompute. In either mode an absent or undersized guest buffer must return before
recording barriers or using Handle(). Valid dispatch and barriers are preserved.
No actual PS5 Vulkan device, guest compute program, or FC27 is emulated.
"""
from pathlib import Path
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
path = ROOT / "vendor/encore-active/eden/src/video_core/renderer_vulkan/vulkan_rasterizer.cpp"
active = path.read_text()
generator = (ROOT / "tools/prepare-vulkan-port.py").read_text()
pinned = (ROOT / "vendor/sources/eden/src/video_core/renderer_vulkan/vk_rasterizer.cpp")
fast = (ROOT / ".github/workflows/encore-core-fast-gate.yml").read_text()
preflight = (ROOT / ".github/workflows/encore-core-preflight.yml").read_text()
invocation = "python3 -B tools/check-ps5-f07-compute-indirect-binding-host.py"
assert invocation in fast and invocation in preflight
assert "F07 reject unmapped indirect compute buffer before Vulkan commands" in generator
assert "F07 compute indirect reject null Vulkan handles" in generator

method_start = "void RasterizerVulkan::DispatchCompute() {"
method_end = "\n}\n"
assert active.count(method_start) == 1
start = active.index(method_start)
end = active.index(method_end, start)
method = active[start:end]
branch_start = "    if (indirect_address) {\n"
branch_end = "\n    }\n    scheduler.RequestOutsideRenderPassOperationContext();"
branch_stop = method.index(branch_end) + len("\n    }\n")
direct_end = "    // Log compute dispatch"
direct_chunk = method[branch_stop:method.index(direct_end)]
assert direct_chunk.count("scheduler.Record(") == 1
assert "Lichii #1246" in direct_chunk
assert direct_chunk.index("cmdbuf.PipelineBarrier") < direct_chunk.index("if (!pipeline->IsBound()) {")
assert method.count(branch_start) == method.count(branch_end) == 1
chunk = method[method.index(branch_start):branch_stop]
assert chunk.count("buffer_cache.ObtainBuffer(*indirect_address, 12, sync_info, post_op)") == 1
assert "ObtainBufferOperation::DoNothing" in chunk
assert "ObtainBufferOperation::DiscardWrite" not in chunk
assert chunk.count("buffer->MarkUsage(offset, 12);") == 1
guard = "if (!buffer || buffer->IsFallback() || buffer->SizeBytes() < 12 || offset % 4 != 0 ||"
legacy_gl_guard = "if (!buffer || buffer->SizeBytes() < 12 || offset % 4 != 0 ||"
assert chunk.count(guard) == 1
assert "offset > buffer->SizeBytes() - 12 || buffer->Handle() == VK_NULL_HANDLE" in chunk
assert chunk.count("scheduler.RequestOutsideRenderPassOperationContext();") == 1
assert chunk.count("indirect_buffer = buffer->Handle()") == 1
assert chunk.index(guard) < chunk.index("scheduler.RequestOutsideRenderPassOperationContext();")
assert chunk.index("scheduler.RequestOutsideRenderPassOperationContext();") < chunk.index("indirect_buffer = buffer->Handle()")
assert chunk.count("scheduler.Record(") == 1
assert chunk.index("COMPUTE_INPUT_BARRIER") < chunk.index("if (!pipeline->IsBound()) {")
assert chunk.index("COMPUTE_INPUT_BARRIER") < chunk.index("if (::Eden::DevVulkan::compute_barriers)")
assert "#ifdef PS5_NATIVE" not in chunk
# The source marks the complete, validated indirect argument range as used
# before recording; do not require the obsolete immediate #endif -> scheduler
# adjacency. Neither MarkUsage nor a Vulkan command may run on a null handle.
assert "buffer->MarkUsage(offset, 12);\n        scheduler.RequestOutsideRenderPassOperationContext();" in chunk
assert chunk.index(guard) < chunk.index("buffer->MarkUsage(offset, 12);") < chunk.index("scheduler.RequestOutsideRenderPassOperationContext();")

# Check the actual portable/GL owners as well; their driver calls are not
# exercised by the native fragment fixture below.
for name, handle_guard, consumer in (
    ("renderer_vulkan/vk_rasterizer.cpp", "VK_NULL_HANDLE", "scheduler.Record("),
    ("renderer_opengl/gl_rasterizer.cpp", "0", "glDispatchComputeIndirect("),
):
    owner = (path.parents[1] / name).read_text()
    begin = owner.index("::DispatchCompute() {")
    end = owner.index("\n}\n", begin)
    method_other = owner[begin:end]
    empty_guard = "if (!indirect_address && (dim[0] == 0 || dim[1] == 0 || dim[2] == 0))"
    assert method_other.index("gpu_memory->ReadBlock(address, dim.data(), bytes);") < method_other.index(empty_guard) < method_other.index("pipeline->Configure(")
    start_other = method_other.index(branch_start)
    stop_other = method_other.index("\n        return;\n    }", start_other)
    indirect = method_other[start_other:stop_other]
    assert "ObtainBufferOperation::DoNothing" in indirect
    assert "ObtainBufferOperation::DiscardWrite" not in indirect
    expected_guard = legacy_gl_guard if handle_guard == "0" else guard
    assert expected_guard in indirect
    assert "offset > buffer->SizeBytes() - 12 || buffer->Handle() == " + handle_guard in indirect
    assert indirect.index(expected_guard) < indirect.index("buffer->MarkUsage(offset, 12);") < indirect.index(consumer)
    if handle_guard != "0":
        assert method_other.index("device.GetMaxComputeWorkGroupCount()") < method_other.index("pipeline->Configure(")
        assert method_other.count("device.GetMaxComputeWorkGroupCount()") == 1
    if handle_guard == "0":
        assert indirect.index("GL_COMMAND_BARRIER_BIT") < indirect.index(consumer)
        assert "++num_queued_commands;" in indirect
        assert "has_written_global_memory |= pipeline->WritesGlobalMemory();" in indirect
    else:
        assert indirect.index("VK_ACCESS_INDIRECT_COMMAND_READ_BIT") < indirect.index("cmdbuf.DispatchIndirect(")
        assert "VK_PIPELINE_STAGE_DRAW_INDIRECT_BIT" in indirect

# Execute the actual pre-lock fragment from the maintained renderer.
pre_start = "    const auto& qmd{kepler_compute->launch_description};"
pre_end = "    ComputePipeline* pipeline{"
gather = method[method.index(pre_start):method.index(pre_end)]
assert gather.index("indirect_address.reset();") < gather.index(empty_guard) < gather.index("device.GetMaxComputeWorkGroupCount()")
assert method.index("device.GetMaxComputeWorkGroupCount()") < method.index("pipeline->Configure(")
assert method.count("device.GetMaxComputeWorkGroupCount()") == 1
assert method.index("gpu_memory->FlushCaching();") < method.index(pre_start)
assert method.index("gpu_memory->ReadBlock(address, dim.data(), bytes);") < method.index("std::scoped_lock lock{texture_cache.mutex, buffer_cache.mutex};")
assert "ReadBlockUnsafe" not in gather
gather_cpp = r"""
#include <array>
#include <cassert>
#include <cstddef>
#include <cstdint>
#include <cstring>
#include <optional>
using u32=std::uint32_t;
using u64=std::uint64_t;
struct Engine {
    struct { u32 grid_dim_x=1,grid_dim_y=2,grid_dim_z=3; } launch_description;
    std::optional<u64> address;
    auto GetIndirectComputeAddress() const { return address; }
};
struct Memory {
    bool granular=false, continuous=false, mapped=true;
    unsigned reads=0;
    std::array<u32,3> gpu_words{7,8,9};
    bool IsGranularRange(u64,size_t n) { assert(n==12); return granular; }
    bool IsContinuousRange(u64,size_t n) { assert(n==12); return continuous; }
    bool IsFullyMappedRange(u64,size_t n) { assert(n==12); return mapped; }
    void ReadBlock(u64,void* out,size_t n) {
        assert(mapped && n==12); ++reads; std::memcpy(out,gpu_words.data(),n);
    }
};
struct Device {
    std::array<u32,3> limits{16,16,16};
    std::array<u32,3> GetMaxComputeWorkGroupCount() const { return limits; }
};
struct Fixture {
    Engine engine;
    Memory memory;
    Device device;
    Engine* kepler_compute=&engine;
    Memory* gpu_memory=&memory;
    bool accepted=false, indirect=false;
    std::array<u32,3> result{};
    void Dispatch() {
__GATHER__
        accepted=true;
        indirect=indirect_address.has_value();
        result=dim;
    }
};
int main(){
    Fixture direct; direct.Dispatch();
    assert(direct.accepted && !direct.indirect && direct.memory.reads==0);
    assert((direct.result==std::array<u32,3>{1,2,3}));
    Fixture contiguous; contiguous.engine.address=4092; contiguous.memory.continuous=true;
    contiguous.Dispatch(); assert(contiguous.accepted && contiguous.indirect && contiguous.memory.reads==0);
    Fixture granular; granular.engine.address=64; granular.memory.granular=true;
    granular.Dispatch(); assert(granular.accepted && granular.indirect && granular.memory.reads==0);
    Fixture fragmented; fragmented.engine.address=4092; fragmented.Dispatch();
    assert(fragmented.accepted && !fragmented.indirect && fragmented.memory.reads==1);
    assert((fragmented.result==std::array<u32,3>{7,8,9}));
    Fixture empty_x; empty_x.engine.launch_description.grid_dim_x=0;
    empty_x.Dispatch(); assert(!empty_x.accepted && empty_x.memory.reads==0);
    Fixture empty_y; empty_y.engine.launch_description.grid_dim_y=0;
    empty_y.Dispatch(); assert(!empty_y.accepted && empty_y.memory.reads==0);
    Fixture empty_z; empty_z.engine.launch_description.grid_dim_z=0;
    empty_z.Dispatch(); assert(!empty_z.accepted && empty_z.memory.reads==0);
    Fixture gathered_empty; gathered_empty.engine.address=4092;
    gathered_empty.memory.gpu_words={7,0,9}; gathered_empty.Dispatch();
    assert(!gathered_empty.accepted && gathered_empty.memory.reads==1);
    Fixture indirect_empty_qmd; indirect_empty_qmd.engine.address=64;
    indirect_empty_qmd.memory.granular=true;
    indirect_empty_qmd.engine.launch_description.grid_dim_y=0;
    indirect_empty_qmd.Dispatch();
    assert(indirect_empty_qmd.accepted && indirect_empty_qmd.indirect && indirect_empty_qmd.memory.reads==0);
    Fixture too_large; too_large.engine.launch_description.grid_dim_x=17;
    too_large.Dispatch(); assert(!too_large.accepted && too_large.memory.reads==0);
    Fixture at_limit; at_limit.engine.launch_description.grid_dim_x=16;
    at_limit.Dispatch(); assert(at_limit.accepted);
    Fixture gathered_too_large; gathered_too_large.engine.address=4092;
    gathered_too_large.memory.gpu_words={7,17,9}; gathered_too_large.Dispatch();
    assert(!gathered_too_large.accepted && gathered_too_large.memory.reads==1);
    Fixture indirect_unknown; indirect_unknown.engine.address=64;
    indirect_unknown.memory.granular=true; indirect_unknown.engine.launch_description.grid_dim_z=17;
    indirect_unknown.Dispatch(); assert(indirect_unknown.accepted && indirect_unknown.indirect);
    Fixture missing; missing.engine.address=4092; missing.memory.mapped=false; missing.Dispatch();
    assert(!missing.accepted && missing.memory.reads==0);
    Fixture unaligned; unaligned.engine.address=4093; unaligned.Dispatch();
    assert(!unaligned.accepted && unaligned.memory.reads==0);
}
""".replace("__GATHER__",gather)

cpp = r"""
#include <cassert>
#include <cstddef>
#include <cstdint>
#include <optional>
#include <initializer_list>
#include <utility>
namespace VideoCommon {
enum class ObtainBufferSynchronize { FullSynchronize };
enum class ObtainBufferOperation { DiscardWrite, DoNothing };
}
namespace Eden::DevVulkan { inline bool compute_barriers = false; }
inline constexpr int VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT=1;
inline constexpr int VK_PIPELINE_STAGE_DRAW_INDIRECT_BIT=2;
inline constexpr int COMPUTE_INPUT_BARRIER=3;
inline constexpr int COMPUTE_CONSUMER_STAGES=4;
inline constexpr int COMPUTE_WRITE_BARRIER=5;
struct Counters {
    unsigned contexts{}, records{}, dispatches{}, barriers{};
    int handle{};
    std::size_t offset{};
};
namespace vk {
inline constexpr int PIPELINE_STAGE_GRAPHICS_COMPUTE_TRANSFER=6;
struct CommandBuffer {
    Counters* events{};
    void PipelineBarrier(int,int,int,int){++events->barriers;}
    void DispatchIndirect(int handle, std::size_t offset) {
        ++events->dispatches;
        events->handle=handle;
        events->offset=offset;
    }
};
}
inline constexpr int VK_NULL_HANDLE=0;
struct Buffer {
    int value{91};
    std::size_t capacity{36};
    bool synthetic{};
    bool IsFallback() const { return synthetic; }
    std::size_t SizeBytes() const { return capacity; }
    bool gpu_dirty{true};
    unsigned reads{};
    int argument{73};
    int Handle() const {return value;}
    void MarkUsage(std::size_t offset, std::size_t size) {
        assert(offset==24 && size==12);
        ++reads;
    }
    void UploadNeighbor() { if (!gpu_dirty) argument=0; }
};
struct BufferCache {
    Buffer* active{};
    std::size_t offset{24};
    std::pair<Buffer*,std::size_t> ObtainBuffer(
        std::uint64_t address,std::size_t size,
        VideoCommon::ObtainBufferSynchronize,
        VideoCommon::ObtainBufferOperation op) {
        assert(address==48 && size==12);
        if (active && op==VideoCommon::ObtainBufferOperation::DiscardWrite) active->gpu_dirty=false;
        return {active,offset};
    }
};
struct Pipeline {
    bool bound{true};
    bool IsBound() const {return bound;}
};
struct Scheduler {
    Counters events{};
    void RequestOutsideRenderPassOperationContext(){++events.contexts;}
    template<class Fn> void Record(Fn fn) {
        ++events.records;
        fn(vk::CommandBuffer{&events});
    }
};
struct Cache {
    Buffer storage{};
    BufferCache buffer_cache{&storage};
    Pipeline pipe{};
    Scheduler scheduler{};
    bool mapped{true};
    void Dispatch() {
        buffer_cache.active=mapped ? &storage : nullptr;
        auto* pipeline=&pipe;
        const std::optional<std::uint64_t> indirect_address{48};
__EXTRACTED_BRANCH__
        assert(false && "indirect compute unexpectedly fell through");
    }
};
int main(){
    Cache missing;
    missing.mapped=false;
    missing.Dispatch();
    assert(missing.scheduler.events.contexts==0);
    assert(missing.scheduler.events.records==0);
    assert(missing.scheduler.events.dispatches==0);
    Cache missing_vk;
    missing_vk.storage.value=VK_NULL_HANDLE;
    missing_vk.Dispatch();
    assert(missing_vk.scheduler.events.contexts==0);
    assert(missing_vk.scheduler.events.records==0);
    assert(missing_vk.scheduler.events.dispatches==0);
    // Synthetic fallback has a *valid* Vulkan handle and sufficient nominal
    // bytes, but does not own the guest's indirect command words.
    Cache synthetic;
    synthetic.storage.synthetic=true;
    synthetic.Dispatch();
    assert(synthetic.storage.Handle()!=VK_NULL_HANDLE);
    assert(synthetic.storage.SizeBytes()>=12);
    assert(synthetic.storage.reads==0);
    assert(synthetic.scheduler.events.contexts==0);
    assert(synthetic.scheduler.events.records==0);
    assert(synthetic.scheduler.events.dispatches==0);
    for (const auto capacity : {0u, 11u, 35u}) {
        Cache invalid;
        invalid.storage.capacity=capacity;
        invalid.Dispatch();
        assert(invalid.storage.reads==0);
        assert(invalid.scheduler.events.records==0);
        assert(invalid.scheduler.events.contexts==0);
    }
    Cache misaligned;
    misaligned.buffer_cache.offset=25;
    misaligned.storage.capacity=64;
    misaligned.Dispatch();
    assert(misaligned.storage.reads==0);
    assert(misaligned.scheduler.events.records==0);
    Cache valid;
    valid.Dispatch();
    assert(valid.scheduler.events.contexts==1);
    assert(valid.scheduler.events.records==1);
    assert(valid.scheduler.events.dispatches==1);
    assert(valid.scheduler.events.barriers==1);
    assert(valid.scheduler.events.handle==91);
    assert(valid.scheduler.events.offset==24);
    assert(valid.storage.gpu_dirty && valid.storage.reads==1);
    valid.storage.UploadNeighbor();
    assert(valid.storage.argument==73);

    Eden::DevVulkan::compute_barriers=true;
    Cache with_barriers;
    with_barriers.Dispatch();
    assert(with_barriers.scheduler.events.contexts==1);
    assert(with_barriers.scheduler.events.records==1);
    assert(with_barriers.scheduler.events.dispatches==1);
    assert(with_barriers.scheduler.events.barriers==2);

    Cache not_bound;
    not_bound.pipe.bound=false;
    not_bound.Dispatch();
    assert(not_bound.scheduler.events.records==1);
    assert(not_bound.scheduler.events.barriers==1);
    assert(not_bound.scheduler.events.dispatches==0);
    Eden::DevVulkan::compute_barriers=false;
}
""".replace("__EXTRACTED_BRANCH__",chunk)
compiler=shutil.which("clang++-18") or shutil.which("clang++") or shutil.which("g++")
assert compiler, "F07 compute indirect test requires C++20 compiler"
with tempfile.TemporaryDirectory(prefix="eden-f07-indirect-compute-") as directory:
    source=Path(directory)/"indirect.cpp"
    source.write_text(cpp)
    gather_source=Path(directory)/"gather.cpp"
    gather_source.write_text(gather_cpp)
    for opt in ("-O0","-O2"):
        gather_exe=Path(directory)/("gather"+opt[1:])
        subprocess.run([compiler,"-std=c++20",opt,"-Wall","-Wextra","-Werror","-fsanitize=undefined","-fno-sanitize-recover=all",str(gather_source),"-o",str(gather_exe)],check=True,timeout=45)
        subprocess.run([str(gather_exe)],check=True,timeout=20)
    for opt in ("-O0","-O2"):
        for native in (False,True):
            exe=Path(directory)/("indirect"+opt[1:]+("-ps5" if native else "-desktop"))
            built=subprocess.run(
                [compiler,"-std=c++20",opt,"-Wall","-Wextra","-Werror",
                 "-fsanitize=undefined","-fno-sanitize-recover=all",
                 *(['-DPS5_NATIVE=1'] if native else []),str(source),"-o",str(exe)],
                capture_output=True,text=True,timeout=45)
            assert built.returncode==0,(native,opt,built.stderr[-6500:])
            ran=subprocess.run([str(exe)],capture_output=True,text=True,timeout=20)
            assert ran.returncode==0,(native,opt,ran.stderr[-5000:])
print("F07_COMPUTE_INDIRECT_BINDING_PASS null_reject=1 null_vk_reject=1 fallback_resource_reject=1 fallback_size_reject=1 offset_range_reject=1 offset_alignment_reject=1 no_barrier_on_null=1 valid_dispatch=1 mandatory_input_barrier=1 full_barriers=1 folded_scheduler_command=1 unbound_pipeline=1 indirect_gpu_dirty_preserved=1 read_usage=1 fragmented_gather=1 direct_admission_before_configure=1 gathered_limit_reject=1 empty_direct_and_gathered_reject=1 indirect_qmd_zero_preserved=1 O0=1 O2=1")
