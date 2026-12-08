#!/usr/bin/env python3
"""Native vertex-buffer address ranges must not wrap through 32-bit extent."""
from pathlib import Path
import shutil
import subprocess
import tempfile

root=Path(__file__).resolve().parents[1]
native=(root/"vendor/encore-active/eden/src/video_core/buffer_cache/buffer_cache.h").read_text()
backport=(root/"vendor/sources/eden/src/video_core/buffer_cache/buffer_cache.h").read_text()
start="template <class P>\nvoid BufferCache<P>::UpdateVertexBuffer(u32 index) {"
end="\ntemplate <class P>"
def extract(s):
    assert s.count(start)==1
    i=s.index(start)
    return s[i:s.index(end,i+len(start))]
body=extract(native)
old=extract(backport)
bind_sig="template <class P>\nvoid BufferCache<P>::BindHostVertexBuffers() {"
assert native.count(bind_sig)==1
bi=native.index(bind_sig)
bind_body=native[bi:native.index("\ntemplate <class P>",bi+len(bind_sig))]
assert "runtime.BarrierBeforeVertexRead()" in bind_body
assert "runtime.PrepareMultiRangeIndirectBuffer(key)" in bind_body
assert "const u64 address_size" in body
assert "maxwell3d->GetVertexStreamByteSize(index)" in body
owner=(root/"vendor/encore-active/eden/src/video_core/engines/maxwell_3d.cpp").read_text()
header=(root/"vendor/encore-active/eden/src/video_core/engines/maxwell_3d.h").read_text()
size_start="u64 Maxwell3D::GetVertexStreamByteSize(size_t index) const {"
assert owner.count(size_start)==1
size_body=owner[owner.index(size_start):owner.index("\nu32 Maxwell3D::GetMaxCurrentVertices()",owner.index(size_start))]
assert "last >= begin" in size_body and "last - begin + 1" in size_body
assert "DecodeNativeVertexSize" in size_body
helper_start="    static constexpr u32 NativeVertexSizeMethodBase"
helper_end="    u64 GetVertexStreamByteSize(size_t index) const;"
helpers=header[header.index(helper_start):header.index(helper_end)+len(helper_end)]
assert "CaptureGraphicsTicket(this)" in size_body
assert "static_cast<u64>(~u32{0})" in body
assert "if (size == 0)" in body
assert "const u32 address_size = static_cast<u32>(gpu_addr_end - gpu_addr_begin)" in old
assert "UpdateVertexBufferSlot(index, NULL_BINDING);" in body
guard_sig="[[nodiscard]] constexpr bool IsValidVertexStreamEnd(GPUVAddr begin, u64 size) noexcept {"
assert native.count(guard_sig)==1
guard_begin=native.index(guard_sig)
guard_end=native.index("\n}\n",guard_begin)+2
vertex_guard=native[guard_begin:guard_end]
assert "size <= (std::numeric_limits<GPUVAddr>::max)() - begin" in vertex_guard
fixture=r"""
#include <algorithm>
#include <array>
#include <bit>
#include <cassert>
#include <cstddef>
#include <cstdint>
#include <optional>
#include <span>
#include <limits>
#include <unordered_map>
#include <type_traits>
#include <vector>
using u32=std::uint32_t;
using u64=std::uint64_t;
using GPUVAddr=u64;
using DAddr=u64;
using BufferId=u32;
constexpr u64 operator""_MiB(unsigned long long n) {return n*1024ull*1024ull;}
namespace Dirty { constexpr u32 VertexBuffer0=0, VertexBuffers=2; }
struct Binding {
    DAddr device_addr{};
    GPUVAddr gpu_addr{};
    u32 size{};
    BufferId buffer_id{};
    u32 segment_first{}, segment_count{};
};
constexpr BufferId NULL_BUFFER_ID=0;
struct VirtualSegment {
    GPUVAddr gpu_addr{};
    DAddr device_addr{};
    u32 size{};
};
using VirtualSegments=std::vector<VirtualSegment>;
struct MultiRangeSegment {
    BufferId buffer_id{};
    DAddr device_addr{};
    u32 size{};
};
constexpr Binding NULL_BINDING{};
struct Stream {
    GPUVAddr address{};
    bool enable{true};
    u32 stride{16};
    GPUVAddr Address() const {return address;}
};
struct GPURegs {
    std::array<Stream,2> vertex_streams{};
    std::array<Stream,2> vertex_stream_limits{};
    std::array<u32,0xe00> reg_array{};
    static constexpr u32 NumVertexArrays=32;
};
struct Maxwell3D {
    using Regs=GPURegs;
    GPURegs regs{};
    bool native{};
    struct {std::array<bool,3> flags{true,true,true};} dirty{};
""" + helpers + r"""
};
using GPUState=Maxwell3D;
namespace Service::Nvidia::Devices {
struct NativeGpuChannelRegistry {
    static NativeGpuChannelRegistry& Instance() {
        static NativeGpuChannelRegistry r; return r;
    }
    bool CaptureGraphicsTicket(const Maxwell3D* p) const {return p->native;}
};
}
""" + size_body + r"""
struct Channel {std::array<Binding,2> vertex_buffers{};};
struct Memory {
    bool mapped{true},inside{true};
    bool granular{true},continuous{true};
    u64 max_bytes{2*1024*1024};
    u32 ranges{},lookups{};
    u32 GetID()const{return 1;}
    bool IsGranularRange(GPUVAddr,u64) {return mapped && granular;}
    bool IsContinuousRange(GPUVAddr,u64) {return mapped && continuous;}
    std::optional<DAddr> GpuToCpuAddress(GPUVAddr addr) {
        ++lookups; if(!mapped)return std::nullopt;return DAddr{0x10000}+addr;
    }
    bool IsWithinGPUAddressRange(GPUVAddr) {return inside;}
    u64 MaxContinuousRange(GPUVAddr,u32 size) {
        ++ranges;
        return (std::min)(static_cast<u64>(size),max_bytes);
    }
};
struct VirtualRangeCache {
    VirtualSegments parts{};
    const VirtualSegments* Query(Memory&,GPUVAddr addr,u32 size) {
        parts.clear();
        if (size<2) return nullptr;
        const u32 first=size/2;
        parts.push_back({addr,addr+0x10000,first});
        parts.push_back({addr+first,addr+first+0x30000,size-first});
        return &parts;
    }
};
struct TestBuffer {
    DAddr base{};
    u32 len{};
    bool fallback{};
    u64 Handle()const{return 17;}
    bool IsFallback()const{return fallback;}
    DAddr CpuAddr()const{return base;}
    u64 Offset64(DAddr addr)const{return addr-base;}
    u64 SizeBytes()const{return len;}
    void MarkUsage(u64,u32){}
};
template<class B> struct HostBindings {
    u32 min_index{(std::numeric_limits<u32>::max)()},max_index{};
    std::vector<B*> buffers{};
    std::vector<u64> offsets{};
    std::vector<u32> sizes{},strides{};
};
struct VkRuntime {
    u32 gathers{},barriers{},binds{},sources{},last_size{},last_stride{};
    bool refuse_gather{};
    u64 PrepareMultiRangeIndirectBuffer(u64){++gathers;return refuse_gather?0:77;}
    bool PrefersSparseSources()const{return false;}
    void ResetMultiRange(){sources=0;}
    void PushMultiRangeSource(const TestBuffer&,u64,u32){++sources;}
    void InvalidateMultiRange(u64){}
    void BarrierBeforeVertexRead(){++barriers;}
    void BindVertexBuffer(u32,u64 handle,u64,u32 size,u32 stride){
        assert(handle==77);++binds;last_size=size;last_stride=stride;
    }
    void BindVertexBuffers(HostBindings<TestBuffer>&){}
};
struct GlRuntime {
    void BindVertexBuffers(HostBindings<TestBuffer>&){}
};
struct VulkanFixture {using Buffer=TestBuffer;};
constexpr u32 NUM_VERTEX_BUFFERS=2;
template<class P>struct BufferCache {
    static constexpr bool IS_OPENGL = !std::is_void_v<P> && !std::is_same_v<P,VulkanFixture>;
    using Buffer=TestBuffer;
    GPUState* maxwell3d;
    Memory* gpu_memory;
    Channel* channel_state;
    using Runtime=std::conditional_t<IS_OPENGL,GlRuntime,VkRuntime>;
    Runtime runtime{};
    VirtualRangeCache virtual_ranges{};
    std::vector<MultiRangeSegment> graphics_segments{};
    bool span_admission_failed{};
    u32 finds{},updates{},enabled_vertex_buffers_mask{};
    Binding last{};
    std::array<Binding,NUM_VERTEX_BUFFERS> v_buffer{};
    std::unordered_map<BufferId,TestBuffer> slot_buffers{};
    BufferId FindBuffer(DAddr addr,u32 bytes,bool) {
        assert(bytes!=0);
        ++finds;
        const BufferId id=17+finds;
        slot_buffers.insert_or_assign(id,TestBuffer{addr,bytes,false});
        return id;
    }
    Binding& VertexBufferSlot(u32 index){return v_buffer[index];}
    void UpdateVertexBufferSlot(u32 index,Binding b) {
        ++updates;last=b;v_buffer[index]=b;
        if ((b.buffer_id!=NULL_BUFFER_ID || b.segment_count>=2) && b.size!=0)
            enabled_vertex_buffers_mask|=1u<<index;
        else enabled_vertex_buffers_mask&=~(1u<<index);
    }
    void TouchBuffer(Buffer&,BufferId){}
    void SynchronizeBuffer(Buffer&,DAddr,u32){}
    void UpdateVertexBuffer(u32 index);
    void BindHostVertexBuffers();
};
""" + body + bind_body + r"""
template<class P> void CheckDisabledStream() {
    GPUState regs{};
    Channel channel{};
    Memory mem{};
    BufferCache<P> cache{&regs,&mem,&channel};
    auto& stream=regs.regs.vertex_streams[0];
    stream.address=0x2000;
    regs.regs.vertex_stream_limits[0].address=0x2fff;
    cache.UpdateVertexBuffer(0);
    assert(cache.finds==1 && channel.vertex_buffers[0].size==4096);
    stream.enable=false;
    regs.dirty.flags[0]=true;
    const auto before=mem.lookups;
    for (unsigned draw=0; draw<100; ++draw)
        cache.UpdateVertexBuffer(0);
    // Disabled streams must never translate a GPU address or allocate a
    // host buffer. Native Vulkan retires the dirty flag; desktop/OpenGL
    // retains it for its existing register-update semantics.
    assert(channel.vertex_buffers[0].size==0 && cache.last.size==0);
    assert(mem.lookups==before && cache.finds==1);
#ifdef PS5_NATIVE
    if constexpr (!BufferCache<P>::IS_OPENGL) {
        assert(!regs.dirty.flags[0]);
    } else
#endif
    {
        assert(regs.dirty.flags[0]);
    }
    // Register writes rearm the dirty flag when enabling the stream.
    stream.enable=true;
    regs.dirty.flags[0]=true;
    cache.UpdateVertexBuffer(0);
    assert(cache.finds==2 && channel.vertex_buffers[0].size==4096);
}
int main() {
    CheckDisabledStream<void>();
    CheckDisabledStream<int>();
    GPUState regs{};
    Channel channel{};
    Memory mem{};
    BufferCache<void> cache{&regs,&mem,&channel};
    auto set=[&](u64 first,u64 length) {
        regs.regs.vertex_streams[0].address=first;
        regs.regs.vertex_stream_limits[0].address=first+length-1;
    };
    set(0x2000,4096);
    cache.UpdateVertexBuffer(0);
    assert(channel.vertex_buffers[0].size==4096 && cache.finds==1);
    assert(channel.vertex_buffers[0].device_addr==0x12000);
    assert(mem.ranges==0);
    // Old u32 cast returned zero, dropping a valid (clipped) >=4GiB draw.
    set(0x100000000ull,0x100000000ull);
    cache.UpdateVertexBuffer(0);
    assert(channel.vertex_buffers[0].size==2*1024*1024);
    assert(cache.finds==2 && mem.ranges==1);
    // Old code returned 1 byte rather than a valid multi-megabyte range.
    set(0x200000000ull,0x100000001ull);
    cache.UpdateVertexBuffer(0);
    assert(channel.vertex_buffers[0].size==2*1024*1024);
    assert(cache.finds==3 && mem.ranges==2);
    // Inverted end never produces a wrapped unsigned range.
    regs.regs.vertex_streams[0].address=0x4000;
    regs.regs.vertex_stream_limits[0].address=0x3fff-1;
    cache.UpdateVertexBuffer(0);
    assert(channel.vertex_buffers[0].size==0 && cache.finds==3);
    // Empty post-clamp continuous memory must retire a previous binding.
    set(0x2000,128*1024*1024);
    mem.max_bytes=0;
    cache.UpdateVertexBuffer(0);
    assert(channel.vertex_buffers[0].size==0 && cache.finds==3);
    assert(cache.last.size==0);
    // Unmapped GPU addresses keep the original null slot semantics.
    mem.mapped=false;
    set(0x2000,4096);
    cache.UpdateVertexBuffer(0);
    assert(channel.vertex_buffers[0].size==0 && cache.finds==3);
    // C797 consumes its own byte count, not the legacy end address.
    mem.mapped=true; mem.max_bytes=2*1024*1024;
    regs.native=true;
    regs.regs.vertex_streams[0].address=0x2000;
    regs.regs.vertex_stream_limits[0].address=0;
    auto base=GPUState::NativeVertexSizeMethodBase;
    regs.regs.reg_array[base+1]=4096;
    cache.UpdateVertexBuffer(0);
    assert(channel.vertex_buffers[0].size==4096 && cache.finds==4);
    regs.regs.reg_array[base]=1;
    regs.regs.reg_array[base+1]=0;
    cache.UpdateVertexBuffer(0);
    assert(channel.vertex_buffers[0].size==2*1024*1024 && cache.finds==5);
    regs.regs.reg_array[base]=0;
    cache.UpdateVertexBuffer(0);
    assert(channel.vertex_buffers[0].size==0 && cache.finds==5);
    // Non-dirty ranges must not alter the state.
    regs.dirty.flags[0]=false;
    cache.UpdateVertexBuffer(0);
    assert(cache.finds==5);
    // Vulkan must preserve both guest pages; OpenGL has no GPU gather
    // owner yet and retains its previous physically contiguous prefix.
    regs.native=false;
    regs.dirty.flags[0]=true;
    mem.granular=false; mem.continuous=false;
    mem.max_bytes=1024;
    set(0x2000,4096);
    cache.UpdateVertexBuffer(0);
    assert(channel.vertex_buffers[0].size==4096);
    assert(channel.vertex_buffers[0].segment_count==2);
    assert(channel.vertex_buffers[0].buffer_id==NULL_BUFFER_ID);
    assert(cache.graphics_segments.size()==2);
    const auto before=cache.finds;
    // Segment pool offsets are per draw, even when vertex registers stay clean.
    regs.dirty.flags[0]=false;
    cache.graphics_segments.clear();
    cache.UpdateVertexBuffer(0);
    assert(channel.vertex_buffers[0].segment_count==2);
    assert(cache.graphics_segments.size()==2 && cache.finds==before+2);
    mem.mapped=false;
    cache.UpdateVertexBuffer(0);
    assert(channel.vertex_buffers[0].size==0);

    // Compile the actual vertex binding consumer, not only GMMU admission.
    // Two disjoint CPU owners must be gathered on the GPU and rebound as
    // one virtual vertex stream with the original stride and byte count.
    GPUState g2{};
    Channel c2{};
    Memory m2{};
    BufferCache<VulkanFixture> v{&g2,&m2,&c2};
    m2.granular=false; m2.continuous=false;
    g2.regs.vertex_streams[0].address=0x2000;
    g2.regs.vertex_stream_limits[0].address=0x2fff;
    v.UpdateVertexBuffer(0);
    assert(c2.vertex_buffers[0].segment_count==2);
    v.BindHostVertexBuffers();
    assert(v.runtime.sources==2 && v.runtime.gathers==1);
    assert(v.runtime.barriers==1 && v.runtime.binds==1);
    assert(v.runtime.last_size==4096 && v.runtime.last_stride==16);
    assert(!v.span_admission_failed);
    // A retired/fallback source must refuse before any further binding.
    v.slot_buffers[v.graphics_segments[1].buffer_id].fallback=true;
    v.BindHostVertexBuffers();
    assert(v.span_admission_failed);
    assert(v.runtime.binds==1 && v.runtime.gathers==1);
}
"""
# Replay the real overflow predicate in the same fixture as UpdateVertexBuffer.
fixture=fixture.replace(
    "namespace Dirty { constexpr u32 VertexBuffer0=0, VertexBuffers=2; }",
    vertex_guard+"\nnamespace Dirty { constexpr u32 VertexBuffer0=0, VertexBuffers=2; }",1)
assert fixture.count(guard_sig)==1
compiler=shutil.which("c++") or shutil.which("clang++") or shutil.which("g++")
assert compiler
with tempfile.TemporaryDirectory(prefix="encore-wide-vertex-range-") as d:
    src=Path(d)/"test.cpp";src.write_text(fixture)
    for opt in ("-O0","-O2"):
        for native_flag in ([],["-DPS5_NATIVE"]):
            exe=Path(d)/("vertex"+opt)
            subprocess.run([compiler,"-std=c++20",opt,*native_flag,"-Wall","-Wextra","-Werror",
                            "-fsanitize=undefined",str(src),"-o",str(exe)],
                            check=True,timeout=45)
            subprocess.run([str(exe)],check=True,timeout=20)
            print("NATIVE_WIDE_VERTEX_RANGE_PASS",opt,native_flag)
