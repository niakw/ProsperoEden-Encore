#!/usr/bin/env python3
"""Source-selected native indexed draw bytes must preserve wide GPU extents."""
from pathlib import Path
import shutil
import subprocess
import tempfile

root=Path(__file__).resolve().parents[1]
native=(root/"vendor/encore-active/eden/src/video_core/buffer_cache/buffer_cache.h").read_text()
backport=(root/"vendor/sources/eden/src/video_core/buffer_cache/buffer_cache.h").read_text()
start="template <class P>\nvoid BufferCache<P>::UpdateIndexBuffer() {"
end="\ntemplate <class P>"
def method(s):
    assert s.count(start)==1
    p=s.index(start)
    return s[p:s.index(end,p+len(start))]
body=method(native)
legacy=method(backport)
validate_start=native.index('bool BufferCache<P>::ValidateIndexBinding()')
validate='template <class P>\n'+native[validate_start:native.index('\ntemplate <class P>',validate_start)]
bind_start=native.index('void BufferCache<P>::BindHostIndexBuffer()')
bind='template <class P>\n'+native[bind_start:native.index('\ntemplate <class P>',bind_start)]
assert 'DeleteBuffer(inline_buffer_id);' in body
assert 'slot_buffers.erase(inline_buffer_id)' not in body
assert "u64 required_count = index.count;" in validate
assert "if constexpr (!HAS_FULL_INDEX_AND_PRIMITIVE_SUPPORT)" in validate
assert "draw_state.topology == Maxwell::PrimitiveTopology::QuadStrip" in validate
assert "const u64 required = (u64{index.first} + required_count) * element_bytes;" in validate
assert validate.index("u64 required_count = index.count;") < validate.index(
    "const u64 required = (u64{index.first} + required_count) * element_bytes;")
assert "const u64 index_count" in body
assert "maxwell3d->GetIndexBufferByteSize(index_buffer_ref)" in body
owner=(root/"vendor/encore-active/eden/src/video_core/engines/maxwell_3d.cpp").read_text()
regs_header=(root/"vendor/encore-active/eden/src/video_core/engines/maxwell_3d.h").read_text()
helper_begin=regs_header.index("    static constexpr u64 DecodeNativeVertexSize(")
helper_end=regs_header.index("    u32 GetMaxCurrentVertices();",helper_begin)
helpers=regs_header[helper_begin:helper_end].replace("    u64 GetVertexStreamByteSize(size_t index) const;","")
size_begin=owner.index("u64 Maxwell3D::GetIndexBufferByteSize(")
size_end=owner.index("\nu32 Maxwell3D::ProcessShadowRam(",size_begin)
size_owner=owner[size_begin:size_end]
dirty_begin=owner.index("void Maxwell3D::ProcessDirtyRegisters(")
dirty_end=owner.index("\nvoid Maxwell3D::ProcessMethodCall(",dirty_begin)
dirty_owner=owner[dirty_begin:dirty_end]
assert "GetIndexBufferByteSize(regs.index_buffer)" in size_owner
assert "end > begin ? end - begin : 0" in size_owner
vertex_begin=regs_header.index("    static constexpr u32 NativeVertexSizeMethodBase")
helpers=regs_header[vertex_begin:helper_begin]+helpers
assert "static_cast<u64>(~u32{0})" in body
assert "const u32 address_size = static_cast<u32>(gpu_addr_end - gpu_addr_begin)" in legacy
assert "const u32 draw_size = (index_buffer_ref.count + index_buffer_ref.first)" in legacy
cpp=r"""
#include <algorithm>
#include <array>
#include <cassert>
#include <cstdint>
#include <cstddef>
#include <optional>
#include <vector>
#include <unordered_map>
#include <span>
#include <limits>
#include <type_traits>
#include <cstring>
#include <climits>
using u32=std::uint32_t;
using u64=std::uint64_t;
using DAddr=u64;
using GPUVAddr=u64;
using BufferId=u32;
namespace VideoCommon::Dirty { constexpr u32 IndexBuffer=0,VertexBuffers=1,VertexBuffer0=2; }
namespace Dirty=VideoCommon::Dirty;
namespace Maxwell {
enum class PrimitiveTopology { Triangles, Quads, QuadStrip };
}
namespace Common {
template<class T> T AlignUp(T n,T block){return n%block ? n + block - (n%block) : n;}
}
struct Binding {
    DAddr device_addr{};
    GPUVAddr gpu_addr{};
    u32 size{};
    BufferId buffer_id{};
    u32 segment_first{}, segment_count{};
};
struct MultiRangeSegment {
    BufferId buffer_id{};
    DAddr device_addr{};
    u32 size{};
};
struct VirtualSegment {
    GPUVAddr gpu_addr{};
    DAddr device_addr{};
    u32 size{};
};
using VirtualSegments=std::vector<VirtualSegment>;
struct BufferCopy {
    u64 src_offset{}, dst_offset{};
    std::size_t size{};
};
constexpr Binding NULL_BINDING{};
constexpr BufferId NULL_BUFFER_ID=0;
struct IndexReference {
    GPUVAddr start{0x1000},end{0x2000};
    u32 count{16},first{};
    int format{};
    GPUVAddr StartAddress() const{return start;}
    GPUVAddr EndAddress() const{return end;}
    u32 FormatSizeInBytes() const{return 4;}
};
struct DrawState {
    std::vector<std::uint8_t> inline_index_draw_indexes{};
    Maxwell::PrimitiveTopology topology{};
    IndexReference index_buffer{};
};
struct Maxwell3D {
    struct Regs {
        using IndexBuffer=IndexReference;
        static constexpr u32 NumVertexArrays=32;
        std::array<u32,0xe00> reg_array{};
        IndexBuffer index_buffer{};
    } regs{};
    struct {DrawState draw_state{};} draw_manager{};
    struct {std::array<bool,34> flags{true}; std::array<std::array<u32,0xe00>,1> tables{};} dirty{};
    bool native{};
    struct {u64 GetMemoryLayoutSize(GPUVAddr,u64 bytes) {return bytes;}} memory_manager;
    u32 GetMaxCurrentVertices(){return 0;}
    size_t EstimateIndexBufferSize();
    void ProcessDirtyRegisters(u32 method,u32 argument);
""" + helpers + r"""
};
using Graphics=Maxwell3D;
namespace Service::Nvidia::Devices {
struct NativeGpuChannelRegistry {
    static NativeGpuChannelRegistry& Instance(){static NativeGpuChannelRegistry r;return r;}
    bool CaptureGraphicsTicket(const Maxwell3D* p)const{return p->native;}
};
}
""" + size_owner + dirty_owner + r"""
struct Memory {
    bool mapped{true}, contiguous{true}, split_mapped{false};
    u32 GetID()const{return 1;}
    bool IsGranularRange(GPUVAddr,u64)const{return false;}
    bool IsContinuousRange(GPUVAddr,u64)const{return contiguous;}
    // Indirect draws use the maintained mapping-revision-aware maximal span.
    u64 MaxContinuousRange(GPUVAddr,u64 bytes)const{return contiguous ? bytes : 0;}
    unsigned queries{};
    std::optional<DAddr> GpuToCpuAddress(GPUVAddr addr){
        ++queries;
        if (!mapped) return std::nullopt;
        return addr+0x10000;
    }
};
struct VirtualRangeCache {
    VirtualSegments parts{};
    const VirtualSegments* Query(struct Memory& mem, GPUVAddr addr, u32 size) {
        parts.clear();
        if (!mem.mapped || !mem.split_mapped || size < 2) return nullptr;
        const u32 first=std::min(size,u32{32});
        parts.push_back(VirtualSegment{addr,addr+0x10000,first});
        parts.push_back(VirtualSegment{addr+first,addr+first+0x20000,size-first});
        return &parts;
    }
};
struct TestBuffer {
    size_t sz{};
    DAddr base{};
    bool fallback{};
    size_t SizeBytes() const{return sz;}
    DAddr CpuAddr() const{return base;}
    u64 Handle()const{return 17;}
    bool IsFallback()const{return fallback;}
    bool IsInBounds(DAddr a,u64 n)const{return a>=base && a-base<=sz && n<=sz-(a-base);}
    u64 Offset64(DAddr a)const{return a-base;}
    void MarkUsage(u64,u32){}
    void ImmediateUpload(u32,const std::vector<std::uint8_t>&){}
};
struct GlRuntime {};
struct VkRuntime {
    u32 gathers{}, barriers{}, binds{};
    u64 last_bound{};
    bool refuse_gather{};
    std::vector<std::pair<u64,u32>> sources{};
    bool PrefersSparseSources()const{return false;}
    void ResetMultiRange(){sources.clear();}
    void PushMultiRangeSource(const TestBuffer& buffer,u64 offset,u32 size){
        assert(buffer.Handle()!=0);
        sources.push_back({offset,size});
    }
    void InvalidateMultiRange(u64){}
    u64 PrepareMultiRangeIndirectBuffer(u64){
        ++gathers;
        return refuse_gather ? 0 : 77;
    }
    void BarrierBeforeIndexRead(){++barriers;}
    bool CanBindIndexBuffer(Maxwell::PrimitiveTopology,int,u64 offset,u32 size,
                            u32,u32,u64 backing)const{
        return offset<=backing && size<=backing-offset;
    }
    void BindIndexBuffer(Maxwell::PrimitiveTopology,int,u32,u32,u64 handle,u64,u32){
        ++binds;last_bound=handle;
    }
    void BindIndexBuffer(Maxwell::PrimitiveTopology,int,u32,u32,TestBuffer& buffer,u64,u32){
        ++binds;last_bound=buffer.Handle();
    }
};
template<class P>struct BufferCache {
    static constexpr bool HAS_FULL_INDEX_AND_PRIMITIVE_SUPPORT = !std::is_void_v<P>;
    static constexpr u32 CACHING_PAGESIZE=4096;
    Graphics* maxwell3d;
    Memory* gpu_memory;
    struct {Binding index_buffer{};}* channel_state;
    BufferId inline_buffer_id=NULL_BUFFER_ID;
    std::unordered_map<BufferId,TestBuffer> slot_buffers{};
    std::vector<MultiRangeSegment> graphics_segments{};
    VirtualRangeCache virtual_ranges{};
    BufferId next_id=20;
    unsigned finds{},retired{};
    bool span_admission_failed{};
    void* current_draw_indirect{};
    using Runtime=std::conditional_t<std::is_void_v<P>,VkRuntime,GlRuntime>;
    Runtime runtime{};
    using Buffer=TestBuffer;
    static constexpr bool USE_MEMORY_MAPS_FOR_UPLOADS=false;
    void TouchBuffer(Buffer&,BufferId){}
    void SynchronizeBuffer(Buffer&,DAddr,u32){}
    void CreateInlineBuffer(u64 size){
        assert(!inline_buffer_id);
        inline_buffer_id=++next_id;
        slot_buffers.insert_or_assign(inline_buffer_id,TestBuffer{size,0,false});
    }
    void DeleteBuffer(BufferId id){
        assert(id==inline_buffer_id);
        ++retired;
        slot_buffers.erase(id);
        inline_buffer_id=0;
    }
    BufferId FindBuffer(DAddr address,u32 size,bool){
        assert(size>0);++finds;
        if (gpu_memory->split_mapped) {
            const BufferId id=++next_id;
            slot_buffers.insert_or_assign(id,TestBuffer{size,address,false});
            return id;
        }
        slot_buffers.insert_or_assign(17,TestBuffer{size,address,false});
        return 17;
    }
    bool ValidateIndexBinding();
    void UpdateIndexBuffer();
    void BindHostIndexBuffer();
};
""" + body + validate + bind + r"""
int main(){
    Graphics g;
    Memory mem;
    struct {Binding index_buffer{};} c;
    // Nested anonymous channel type cannot be named externally. Construct
    // the actual BufferCache and point at its own compatible state below.
}
"""
# Remove inline main and use the actual nested type through a pointer.
cpp=cpp[:cpp.index("int main(){")] + r"""
int main(){
    Graphics g;
    Memory mem;
    BufferCache<void> cache{};
    decltype(cache.channel_state) state_ptr{};
    (void)state_ptr;
    // Pointer's target is anonymous, so create the target via decltype.
    std::remove_pointer_t<decltype(cache.channel_state)> state{};
    cache.maxwell3d=&g;cache.gpu_memory=&mem;cache.channel_state=&state;
    auto& ref=g.draw_manager.draw_state.index_buffer;
    ref.start=0x2000;ref.end=0x3000;ref.first=0;ref.count=16;
    cache.UpdateIndexBuffer();
    assert(state.index_buffer.size==64 && cache.finds==1);
    assert(cache.ValidateIndexBinding());
    // Previously end-start narrowed to zero before comparing draw bytes.
    // Every independent draw reasserts the IndexBuffer dirty register.
    g.dirty.flags[Dirty::IndexBuffer]=true;
    ref.start=0x100000000ull;ref.end=ref.start+0x100000000ull;
    cache.UpdateIndexBuffer();
    assert(state.index_buffer.size==64 && cache.finds==2);
    // A live GPU indirect command carries its own index count/firstIndex.
    // The full guest-declared extent cannot be truncated to FindBuffer(u32):
    // the GPU might read beyond a seemingly valid 4-GiB prefix.
    cache.current_draw_indirect=&cache;
    g.dirty.flags[Dirty::IndexBuffer]=true;
    cache.UpdateIndexBuffer();
    assert(state.index_buffer.size==0 && state.index_buffer.buffer_id==0);
    assert(cache.finds==2);
    cache.current_draw_indirect=nullptr;
    // Previously count+first overflowed to zero.
    // Every independent draw reasserts the IndexBuffer dirty register.
    g.dirty.flags[Dirty::IndexBuffer]=true;
    ref.start=0x2000;ref.end=0x3000;
    ref.count=0xffffffffu;ref.first=1u;
    cache.UpdateIndexBuffer();
    assert(state.index_buffer.size==4096 && cache.finds==3);
    assert(!cache.ValidateIndexBinding());
    // Invalid reversed GPU range safely disables the stale index binding.
    // Every independent draw reasserts the IndexBuffer dirty register.
    g.dirty.flags[Dirty::IndexBuffer]=true;
    ref.start=0x3000;ref.end=0x2fff;
    cache.UpdateIndexBuffer();
    assert(state.index_buffer.size==0 && cache.finds==3);
    // Translation failures remain null, no FindBuffer call.
    // Every independent draw reasserts the IndexBuffer dirty register.
    g.dirty.flags[Dirty::IndexBuffer]=true;
    mem.mapped=false;ref.start=0x2000;ref.end=0x3000;
    cache.UpdateIndexBuffer();
    assert(state.index_buffer.size==0 && cache.finds==3);
    // Inline index data still takes its original non-GPU-address route.
    // Every independent draw reasserts the IndexBuffer dirty register.
    g.dirty.flags[Dirty::IndexBuffer]=true;
    g.draw_manager.draw_state.inline_index_draw_indexes={0,1,2};
    cache.UpdateIndexBuffer();
    assert(state.index_buffer.size==3 && state.index_buffer.buffer_id!=0);
    auto old_id=cache.inline_buffer_id;
    g.draw_manager.draw_state.inline_index_draw_indexes.resize(8192);
    ref.first=0;ref.count=2048;
    g.dirty.flags[Dirty::IndexBuffer]=true;
    cache.UpdateIndexBuffer();
    assert(cache.retired==1 && cache.inline_buffer_id!=old_id && !cache.slot_buffers.contains(old_id));
    assert(cache.ValidateIndexBinding());
    cache.slot_buffers[cache.inline_buffer_id].fallback=true;
    assert(!cache.ValidateIndexBinding());
    cache.slot_buffers[cache.inline_buffer_id].fallback=false;
    g.draw_manager.draw_state.inline_index_draw_indexes.clear();
    g.dirty.flags[Dirty::IndexBuffer]=true;
    mem.mapped=true;mem.contiguous=false;
    ref.first=0;ref.count=16;
    cache.UpdateIndexBuffer();
    assert(state.index_buffer.size==0 && !cache.ValidateIndexBinding());
    // Unlike direct indexed draws, an indirect command must authenticate
    // the whole guest-declared index extent through MaxContinuousRange.
    cache.current_draw_indirect=&cache;
    ref.start=0x2000;ref.end=0x3000;ref.first=0;ref.count=0;
    g.dirty.flags[Dirty::IndexBuffer]=true;
    cache.UpdateIndexBuffer();
    assert(state.index_buffer.size==0 && !cache.ValidateIndexBinding());
    mem.contiguous=true;
    g.dirty.flags[Dirty::IndexBuffer]=true;
    cache.UpdateIndexBuffer();
    assert(state.index_buffer.size==4096 && cache.ValidateIndexBinding());
    cache.current_draw_indirect=nullptr;

    // Actual ValidateIndexBinding: Vulkan expansion ignores incomplete
    // trailing indices; GL native primitive support keeps its original
    // index-count admission. Never erase the source or relax old cases.
    mem.contiguous=true;
    ref.start=0x2000;ref.end=ref.start+16;ref.first=0;ref.count=5;
    g.draw_manager.draw_state.topology=Maxwell::PrimitiveTopology::Quads;
    g.dirty.flags[Dirty::IndexBuffer]=true;
    cache.UpdateIndexBuffer();
    assert(state.index_buffer.size==16);
    assert(cache.ValidateIndexBinding()); // one complete quad, fifth unused
    ref.count=7;
    assert(cache.ValidateIndexBinding()); // still only one complete quad
    ref.count=8;
    assert(!cache.ValidateIndexBinding()); // two quads need 32 bytes

    g.draw_manager.draw_state.topology=Maxwell::PrimitiveTopology::QuadStrip;
    ref.count=5;
    assert(cache.ValidateIndexBinding()); // first quad requires four indices
    ref.count=6;
    assert(!cache.ValidateIndexBinding()); // second quad needs six indices
    ref.end=ref.start+24;
    g.dirty.flags[Dirty::IndexBuffer]=true;
    ref.count=7;
    cache.UpdateIndexBuffer();
    assert(state.index_buffer.size==24 && cache.ValidateIndexBinding());
    ref.count=8;
    assert(!cache.ValidateIndexBinding());

    g.draw_manager.draw_state.topology=Maxwell::PrimitiveTopology::Triangles;
    ref.end=ref.start+16;ref.count=5;
    g.dirty.flags[Dirty::IndexBuffer]=true;
    cache.UpdateIndexBuffer();
    assert(!cache.ValidateIndexBinding()); // no non-quad relaxation
    g.draw_manager.draw_state.topology=Maxwell::PrimitiveTopology::Quads;
    BufferCache<int> gl{};
    std::remove_pointer_t<decltype(gl.channel_state)> gl_state{};
    gl.maxwell3d=&g;gl.gpu_memory=&mem;gl.channel_state=&gl_state;
    g.dirty.flags[Dirty::IndexBuffer]=true;
    gl.UpdateIndexBuffer();
    assert(gl_state.index_buffer.size==16 && !gl.ValidateIndexBinding());

    // Vulkan must preserve guest index order across separate physical pages,
    // copy from live GPU owners, and bind the gathered INDEX_BUFFER.
    g.draw_manager.draw_state.topology=Maxwell::PrimitiveTopology::Triangles;
    ref.start=0x2000;ref.end=ref.start+256;ref.first=0;ref.count=64;
    mem.contiguous=false;mem.split_mapped=true;
    g.dirty.flags[Dirty::IndexBuffer]=true;
    cache.UpdateIndexBuffer();
    assert(state.index_buffer.segment_count==2 && cache.graphics_segments.size()==2);
    assert(cache.ValidateIndexBinding());
    cache.BindHostIndexBuffer();
    assert(cache.runtime.sources.size()==2);
    assert(cache.runtime.gathers==1 && cache.runtime.barriers==1);
    assert(cache.runtime.binds==1 && cache.runtime.last_bound==77);
    // Rebuild per-draw segments even when the guest registers remain unchanged.
    cache.graphics_segments.clear();
    g.dirty.flags[Dirty::IndexBuffer]=false;
    cache.UpdateIndexBuffer();
    assert(cache.graphics_segments.size()==2 && cache.ValidateIndexBinding());
    // An absent or fallback owner cannot satisfy a Vulkan index fetch.
    auto missing=cache.graphics_segments[1].buffer_id;
    cache.slot_buffers[missing].fallback=true;
    assert(!cache.ValidateIndexBinding());
    cache.slot_buffers[missing].fallback=false;
    cache.runtime.refuse_gather=true;
    cache.span_admission_failed=false;
    cache.BindHostIndexBuffer();
    assert(cache.span_admission_failed && cache.runtime.binds==1);
    // A hole in the logical index range stays fail-closed.
    mem.split_mapped=false;
    g.dirty.flags[Dirty::IndexBuffer]=true;
    cache.UpdateIndexBuffer();
    assert(state.index_buffer.size==0 && !cache.ValidateIndexBinding());

    // Actual C797 method writes (both words), owner decode, cache update and
    // index admission. Legacy limit intentionally zero on a valid NS2 draw.
    g.native=true; mem.contiguous=true;
    ref.start=0x2000;ref.end=0;ref.first=2;ref.count=16;
    constexpr u32 method=Graphics::NativeIndexSizeMethodBase;
    static_assert(method==0x8e);
    g.dirty.tables[0].fill(1); // ordinary dirty table does NOT select IndexBuffer
    g.dirty.flags[0]=false;
    g.ProcessDirtyRegisters(method,0);
    assert(g.dirty.flags[0]);
    g.dirty.flags[0]=false;
    g.ProcessDirtyRegisters(method+1,256);
    assert(g.dirty.flags[0]);
    cache.UpdateIndexBuffer();
    assert(state.index_buffer.size==72 && cache.ValidateIndexBinding());
    g.regs.index_buffer=ref;
    assert(g.EstimateIndexBufferSize()==64);
    cache.current_draw_indirect=&cache;
    g.dirty.flags[0]=true;
    cache.UpdateIndexBuffer();
    assert(state.index_buffer.size==256 && cache.ValidateIndexBinding());
    g.ProcessDirtyRegisters(method,1);
    assert(g.GetIndexBufferByteSize(ref)==(u64{1}<<32)+256);
    cache.UpdateIndexBuffer();
    assert(state.index_buffer.size==0 && !cache.ValidateIndexBinding());
    cache.current_draw_indirect=nullptr;
    g.ProcessDirtyRegisters(method,0xffffff00);
    assert(g.GetIndexBufferByteSize(ref)==256);
    g.ProcessDirtyRegisters(method+1,0);
    ref.end=ref.start+4096; // no fallback to Maxwell limit for native
    cache.UpdateIndexBuffer();
    assert(state.index_buffer.size==0 && !cache.ValidateIndexBinding());
    g.ProcessDirtyRegisters(method+1,256);
    ref.start=~u64{0}-127;
    assert(g.GetIndexBufferByteSize(ref)==0);
    ref.start=0x2000;ref.end=0x3000;
    g.native=false;
    g.dirty.flags[0]=false;
    g.ProcessDirtyRegisters(method+1,0);
    assert(!g.dirty.flags[0]);
    assert(g.GetIndexBufferByteSize(ref)==4096);
    g.dirty.flags[0]=true;
    cache.UpdateIndexBuffer();
    assert(state.index_buffer.size==72 && cache.ValidateIndexBinding());
}
"""
cpp=cpp.replace("#include <unordered_map>","#include <unordered_map>\n#include <type_traits>")
compiler=shutil.which("c++") or shutil.which("clang++") or shutil.which("g++")
assert compiler
with tempfile.TemporaryDirectory(prefix="encore-wide-index-") as d:
    path=Path(d)/"index.cpp";path.write_text(cpp)
    for opt in ("-O0","-O2"):
        exe=Path(d)/("index"+opt)
        subprocess.run([compiler,"-std=c++20",opt,"-Wall","-Wextra","-Werror",
                        "-fsanitize=undefined",str(path),"-o",str(exe)],
                       check=True,timeout=45)
        subprocess.run([str(exe)],check=True,timeout=20)
        print("NATIVE_WIDE_INDEX_RANGE_PASS",opt)



# Compile the actual geometry admission consumer. Once a gather has
# failed, no remaining vertex, transform feedback or indirect bind may run.
geo_start=native.index('void BufferCache<P>::BindHostGeometryBuffers(bool is_indexed)')
geometry='template <class P>\n'+native[geo_start:native.index('\ntemplate <class P>',geo_start)]
geometry_cpp=r"""
#include <cassert>
#include <cstdint>
#include <type_traits>
using u32=std::uint32_t;
namespace Maxwell { enum class PrimitiveTopology { Triangles, Quads, QuadStrip }; }
struct DrawState {
    Maxwell::PrimitiveTopology topology{Maxwell::PrimitiveTopology::Triangles};
    struct {u32 first{},count{};} vertex_buffer{};
};
struct DummyGraphics {
    struct {DrawState draw_state{};} draw_manager{};
};
struct DummyRuntime {
    u32 quad{};
    void BindQuadIndexBuffer(Maxwell::PrimitiveTopology,u32,u32){++quad;}
};
template<class P>struct BufferCache {
    static constexpr bool HAS_FULL_INDEX_AND_PRIMITIVE_SUPPORT=!std::is_void_v<P>;
    DummyGraphics* maxwell3d{};
    DummyRuntime runtime{};
    bool span_admission_failed{};
    void* current_draw_indirect{};
    u32 index{},vertex{},feedback{},indirect{};
    bool fail_index{},fail_vertex{},fail_feedback{};
    void BindHostIndexBuffer(){++index;if(fail_index)span_admission_failed=true;}
    void BindHostVertexBuffers(){++vertex;if(fail_vertex)span_admission_failed=true;}
    void BindHostTransformFeedbackBuffers(){++feedback;if(fail_feedback)span_admission_failed=true;}
    void BindHostDrawIndirectBuffers(){++indirect;}
    void BindHostGeometryBuffers(bool is_indexed);
};
""" + geometry + r"""
int main() {
    DummyGraphics graphics{};
    int indirect_command{};
    BufferCache<void> index_failure{};index_failure.maxwell3d=&graphics;
    index_failure.current_draw_indirect=&indirect_command;
    index_failure.fail_index=true;
    index_failure.BindHostGeometryBuffers(true);
    assert(index_failure.index==1 && index_failure.vertex==0 &&
           index_failure.feedback==0 && index_failure.indirect==0);
    BufferCache<void> vertex_failure{};vertex_failure.maxwell3d=&graphics;
    vertex_failure.current_draw_indirect=&indirect_command;
    vertex_failure.fail_vertex=true;
    vertex_failure.BindHostGeometryBuffers(true);
    assert(vertex_failure.index==1 && vertex_failure.vertex==1 &&
           vertex_failure.feedback==0 && vertex_failure.indirect==0);
    BufferCache<void> feedback_failure{};feedback_failure.maxwell3d=&graphics;
    feedback_failure.current_draw_indirect=&indirect_command;
    feedback_failure.fail_feedback=true;
    feedback_failure.BindHostGeometryBuffers(true);
    assert(feedback_failure.index==1 && feedback_failure.vertex==1 &&
           feedback_failure.feedback==1 && feedback_failure.indirect==0);
    BufferCache<void> success{};success.maxwell3d=&graphics;
    success.current_draw_indirect=&indirect_command;
    success.BindHostGeometryBuffers(true);
    assert(success.index==1 && success.vertex==1 &&
           success.feedback==1 && success.indirect==1 &&
           !success.span_admission_failed);
    graphics.draw_manager.draw_state.topology=Maxwell::PrimitiveTopology::Quads;
    BufferCache<void> nonindexed{};nonindexed.maxwell3d=&graphics;
    nonindexed.BindHostGeometryBuffers(false);
    assert(nonindexed.runtime.quad==1 && nonindexed.index==0 &&
           nonindexed.vertex==1 && nonindexed.feedback==1);
    BufferCache<int> desktop{};desktop.maxwell3d=&graphics;
    desktop.BindHostGeometryBuffers(false);
    assert(desktop.runtime.quad==0 && desktop.index==0 &&
           desktop.vertex==1 && desktop.feedback==1);
}
"""
with tempfile.TemporaryDirectory(prefix="encore-geometry-admission-") as d:
    src=Path(d)/"geometry.cpp";src.write_text(geometry_cpp)
    for opt in ("-O0","-O2"):
        exe=Path(d)/("geometry"+opt)
        subprocess.run([compiler,"-std=c++20",opt,"-Wall","-Wextra","-Werror",
                        "-fsanitize=undefined",str(src),"-o",str(exe)],
                       check=True,timeout=45)
        subprocess.run([str(exe)],check=True,timeout=20)
        print("NATIVE_GEOMETRY_FAIL_CLOSED_PASS",opt)

# Compile the actual shared UINT8 plan (also used by the PS5 overlay).
# The old shader still widens bytes starting at descriptor offset zero;
# only the output binding skips the converted alignment prefix.
vk_root=root/"vendor/encore-active/eden/src/video_core/renderer_vulkan"
header=(vk_root/"vk_compute_pass.h").read_text()
start=header.index("struct Uint8IndexConversionPlan {")
end=header.index("class Uint8Pass final",start)
plan=header[start:end]
for path in (vk_root/"vk_compute_pass.cpp",vk_root/"vk_compute_pass_cost.cpp"):
    code=path.read_text()
    start=code.index("Uint8Pass::Assemble(")
    end=code.index("QuadIndexedPass::QuadIndexedPass",start)
    method=code[start:end]
    assert "PlanUint8IndexConversion(" in method
    assert "plan->input_offset, plan->input_count" in method
    assert "staging.offset + plan->output_bias" in method
    assert "VK_ACCESS_INDEX_READ_BIT" in method
    assert "VK_ACCESS_VERTEX_ATTRIBUTE_READ_BIT" not in method
for path in (vk_root/"vk_buffer_cache.cpp",vk_root/"vk_buffer_cache_cost.cpp",
             root/"headless/vk_buffer_cache_shutdown_ps5.cpp"):
    code=path.read_text()
    start=code.index("bool BufferCacheRuntime::CanBindIndexBuffer(")
    end=code.index("void BufferCacheRuntime::BindIndexBuffer(",start)
    assert "PlanUint8IndexConversion(" in code[start:end]
    assert "uint8_pass->Assemble(size, buffer, offset)" in code[end:]
plan_cpp=r"""
#include <cassert>
#include <cstdint>
#include <limits>
#include <optional>
using u16=std::uint16_t;
using u32=std::uint32_t;
using u64=std::uint64_t;
using VkDeviceSize=u64;
"""+plan+r"""
int main() {
    auto p=PlanUint8IndexConversion(4096,1024,256,1<<20,1024);
    assert(p && p->input_offset==4096 && p->input_count==1024 &&
           p->output_size==2048 && p->output_bias==0);
    p=PlanUint8IndexConversion(4099,1024,256,1<<20,1024);
    assert(p && p->input_offset==4096 && p->input_count==1027 &&
           p->output_size==2054 && p->output_bias==6);
    // Metadata-only wide host offset; no allocation.
    p=PlanUint8IndexConversion((u64{1}<<32)+255,1,256,512,1);
    assert(p && p->input_offset==(u64{1}<<32) && p->input_count==256 &&
           p->output_size==512 && p->output_bias==510);
    assert(!PlanUint8IndexConversion(255,1,256,511,1));
    assert(!PlanUint8IndexConversion(1,1024,256,4096,1));
    assert(!PlanUint8IndexConversion(0,0,256,4096,1));
    assert(!PlanUint8IndexConversion(0,1,0,4096,1));
    assert(!PlanUint8IndexConversion(255,~u32{0},256,~u64{0},~u32{0}));
}
"""
with tempfile.TemporaryDirectory(prefix="encore-uint8-align-") as d:
    path=Path(d)/"plan.cpp";path.write_text(plan_cpp)
    for opt in ("-O0","-O2"):
        exe=Path(d)/("plan"+opt)
        subprocess.run([compiler,"-std=c++20",opt,"-Wall","-Wextra","-Werror",
                        "-fsanitize=undefined",str(path),"-o",str(exe)],
                       check=True,timeout=45)
        subprocess.run([str(exe)],check=True,timeout=20)
        print("NATIVE_UINT8_ALIGNED_PLAN_PASS",opt)


# Compile the actual shared indexed quad admission and the real draw parameters.
# These cover the contract between the packed SSBO and vkCmdDrawIndexed.
quad_start=header.index("struct QuadIndexConversionPlan {")
quad_end=header.index("class QuadIndexedPass final",quad_start)
quad_plan=header[quad_start:quad_end]
for path in (vk_root/"vk_compute_pass.cpp",vk_root/"vk_compute_pass_cost.cpp"):
    code=path.read_text()
    start=code.index("QuadIndexedPass::Assemble(")
    end=code.index("ConditionalRenderingResolvePass::",start)
    method=code[start:end]
    assert "plan.input_offset, plan.input_size" in method
    assert "plan.input_bias, plan.index_shift" in method
    assert "cmdbuf.Dispatch(plan.groups" in method
    assert "VK_ACCESS_INDEX_READ_BIT" in method
for path in (vk_root/"vk_buffer_cache.cpp",vk_root/"vk_buffer_cache_cost.cpp",
             root/"headless/vk_buffer_cache_shutdown_ps5.cpp"):
    code=path.read_text()
    assert "quad_index_pass.Assemble(*plan, buffer, strip)" in code
    assert "plan->input_size <= backing_size - plan->input_offset" in code
    assert "first / VerticesPerStep()" in code
    assert "first % VerticesPerStep()" in code
shader=(vk_root.parent/"host_shaders/vulkan_quad_indexed.comp").read_text()
assert "uint input_bias;" in shader and "output_indexes[primitive * 6u + vertex] = index;" in shader
assert "primitive * 4u + uint(quads_swizzle[vertex])" in shader
assert "primitive * 2u + uint(quad_strip_swizzle[vertex])" in shader
assert "const u64 consumed_indexes = strip ? complete_primitives * 2 + 2" in quad_plan
assert "const u64 used = consumed_indexes * element;" in quad_plan
assert quad_plan.index("const u64 used = consumed_indexes * element;") < quad_plan.index(
    "first_bytes > size || used > size - first_bytes")
cmake=(root/"headless/vulkan.cmake").read_text()
assert "eden-quad-index-spv" in cmake and "VULKAN_QUAD_INDEXED_COMP_SPV" in cmake
quad_fixture=r"""
#include <cassert>
#include <cstdint>
#include <optional>
using u32=std::uint32_t;
using u64=std::uint64_t;
using VkDeviceSize=u64;
namespace Tegra::Engines {
struct Maxwell3D {
    struct Regs {
        enum class IndexFormat { UnsignedByte, UnsignedShort, UnsignedInt };
        enum class PrimitiveTopology { Triangles, Quads, QuadStrip };
    };
    struct DrawManager {
        struct State {
            u32 base_instance{},base_index{};
            Regs::PrimitiveTopology topology{};
            struct { u32 first{},count{}; } index_buffer,vertex_buffer;
        };
    };
};
}
using Maxwell=Tegra::Engines::Maxwell3D::Regs;
struct DrawParams {
    u32 base_instance,num_instances,base_vertex,num_vertices,first_index;
    bool is_indexed;
};
"""+quad_plan
draw_cases=r"""
int main() {
    using F=Maxwell::IndexFormat;
    using T=Maxwell::PrimitiveTopology;
    auto p=PlanQuadIndexConversion(F::UnsignedByte,4099,12,3,7,false,256,4096,1);
    assert(p && p->input_offset==4096 && p->input_bias==6 &&
           p->input_size==12 && p->output_size==24 && p->groups==1);
    p=PlanQuadIndexConversion(F::UnsignedShort,4098,16,1,6,true,256,4096,1);
    assert(p && p->input_offset==4096 && p->input_bias==2 &&
           p->input_size==16 && p->output_size==48 && p->groups==1);
    p=PlanQuadIndexConversion(F::UnsignedInt,(u64{1}<<32)+4,32,1,4,false,256,4096,1);
    assert(p && p->input_offset==(u64{1}<<32) && p->input_bias==2 &&
           p->input_size==24 && p->output_size==24);
    // Incomplete tail vertices are not fetched by the real quad compute
    // shader. Accept only the complete primitive's actual guest bytes.
    p=PlanQuadIndexConversion(F::UnsignedByte,0,4,0,5,false,256,4096,1);
    assert(p && p->input_size==4 && p->output_size==24 && p->groups==1);
    p=PlanQuadIndexConversion(F::UnsignedShort,0,8,0,7,false,256,4096,1);
    assert(p && p->input_size==8 && p->output_size==24);
    p=PlanQuadIndexConversion(F::UnsignedByte,0,4,0,5,true,256,4096,1);
    assert(p && p->input_size==4 && p->output_size==24);
    p=PlanQuadIndexConversion(F::UnsignedShort,0,12,0,7,true,256,4096,1);
    assert(p && p->input_size==12 && p->output_size==48);
    // Last complete primitive still needs every byte it consumes.
    assert(!PlanQuadIndexConversion(F::UnsignedByte,0,3,0,5,false,256,4096,1));
    assert(!PlanQuadIndexConversion(F::UnsignedShort,0,6,0,7,false,256,4096,1));
    assert(!PlanQuadIndexConversion(F::UnsignedByte,0,3,0,5,true,256,4096,1));
    assert(!PlanQuadIndexConversion(F::UnsignedShort,0,10,0,7,true,256,4096,1));
    assert(!PlanQuadIndexConversion(F::UnsignedByte,0,3,0,3,true,256,4096,1));
    assert(!PlanQuadIndexConversion(F::UnsignedByte,0,8,5,4,false,256,4096,1));
    assert(!PlanQuadIndexConversion(F::UnsignedShort,1,16,0,4,false,256,4096,1));
    assert(!PlanQuadIndexConversion(F::UnsignedByte,0,4,0,4,false,256,23,1));
    assert(!PlanQuadIndexConversion(F::UnsignedByte,0,4100,0,4100,false,256,1<<20,1));
    assert(!PlanQuadIndexConversion(F::UnsignedInt,~u64{0}-3,16,1,4,false,256,4096,1));
    assert(QuadTriangleIndexCount(0,true)==0 && QuadTriangleIndexCount(1,true)==0);
    assert(QuadTriangleIndexCount(3,true)==0 && QuadTriangleIndexCount(4,true)==6);
    assert(QuadTriangleIndexCount(6,true)==12 && QuadTriangleIndexCount(7,false)==6);
    assert(QuadTriangleIndexCount(~u32{0},true)>~u32{0});
    Tegra::Engines::Maxwell3D::DrawManager::State state{};
    state.topology=T::Quads;state.index_buffer={5,4};state.base_index=~u32{3};
    auto d=MakeDrawParams(state,2,true);
    assert(d.first_index==0 && d.base_vertex==~u32{3} && d.num_vertices==6 && d.num_instances==2);
    state.topology=T::QuadStrip;state.index_buffer={7,1};
    d=MakeDrawParams(state,1,true);assert(d.num_vertices==0);
    state.vertex_buffer={3,6};
    d=MakeDrawParams(state,1,false);assert(d.first_index==0 && d.base_vertex==0 && d.num_vertices==12);
    state.vertex_buffer={~u32{0},4};
    d=MakeDrawParams(state,1,false);assert(d.num_vertices==0);
    state.topology=T::Triangles;state.index_buffer={7,3};state.base_index=12;
    d=MakeDrawParams(state,1,true);assert(d.first_index==7 && d.base_vertex==12 && d.num_vertices==3);
}
"""
with tempfile.TemporaryDirectory(prefix="encore-quad-plan-") as d:
    for name in ("vk_rasterizer.cpp","vulkan_rasterizer.cpp","vk_rasterizer_deferred.cpp"):
        source=(vk_root/name).read_text()
        start=source.index("DrawParams MakeDrawParams(")
        end=source.index("\n}",start)+2
        path=Path(d)/"quad.cpp";path.write_text(quad_fixture+source[start:end]+draw_cases)
        exe=Path(d)/"quad"
        subprocess.run([compiler,"-std=c++20","-O2","-Wall","-Wextra","-Werror",
                        "-fsanitize=undefined",str(path),"-o",str(exe)],check=True,timeout=45)
        subprocess.run([str(exe)],check=True,timeout=20)
        print("NATIVE_QUAD_INDEX_PLAN_PASS",name)
