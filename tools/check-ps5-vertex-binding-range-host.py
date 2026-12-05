#!/usr/bin/env python3
"""Guard native Vulkan vertex binding count from unsigned reversed-range wrap."""
from pathlib import Path
import ast
import shutil
import subprocess
import tempfile

root = Path(__file__).resolve().parents[1]
native = (root / "vendor/encore-active/eden/src/video_core/renderer_vulkan/vk_buffer_cache_cost.cpp").read_text()
pinned = (root / "vendor/sources/eden/src/video_core/renderer_vulkan/vk_buffer_cache.cpp").read_text()
generator = (root / "tools/prepare-vulkan-port.py").read_text()
workflow = (root / ".github/workflows/encore-core-preflight.yml").read_text()
anchor = "void BufferCacheRuntime::BindVertexBuffers("
method = native.split(anchor, 1)[1].split(
    "\nvoid BufferCacheRuntime::BindTransformFeedbackBuffer(", 1)[0]
old = """    const u32 min_binding = (std::min)(bindings.min_index, device_max);
    const u32 max_binding = (std::min)(bindings.max_index, device_max);
    const u32 binding_count = max_binding - min_binding;
    if (binding_count == 0) {
        return;
    }"""
new = """    const u32 min_binding = (std::min)(bindings.min_index, device_max);
    const u32 max_binding = (std::min)(bindings.max_index, device_max);
    // Do not wrap a reversed binding range into a huge Vulkan binding count.
    if (max_binding <= min_binding) {
        return;
    }
    const u32 binding_count = max_binding - min_binding;"""
assert old in pinned
assert method.count(new) == 1
assert method.index(new) < method.index("boost::container::static_vector<VkBuffer,")
assert method.index(new) < method.index("ReserveNullBuffer();")
assert "F07 reject empty vertex binding ranges before cache handle resolution" in generator
assert "F07 trim vertex handles after device limit clamp" in generator
assert "python3 -B tools/check-ps5-vertex-binding-range-host.py" in workflow

tree = ast.parse(generator)
pairs = []
for node in ast.walk(tree):
    if isinstance(node, ast.Dict):
        for key, value in zip(node.keys, node.values):
            if isinstance(key, ast.Constant) and key.value == "vk_buffer_cache":
                for item in value.elts:
                    try:
                        pair = ast.literal_eval(item)
                    except (ValueError, TypeError, SyntaxError):
                        continue
                    if isinstance(pair, tuple) and len(pair) == 2:
                        pairs.append(pair)
assert pairs.count((old, new)) == 1

# Extract the actual native range clamp and early-return logic into a
# host-compiled witness. No source reimplementation of the guard.
prefix = method[method.index("    const u32 device_max ="):method.index(
    "\n#ifdef PS5_NATIVE", method.index("    const u32 device_max ="))]
assert prefix.count("return;") == 1
cpp = r"""
#include <algorithm>
#include <cassert>
#include <cstdint>
#include <limits>
using u32 = std::uint32_t;
struct Device {
    u32 max;
    u32 GetMaxVertexInputBindings() const {return max;}
};
struct Bindings {u32 min_index, max_index;};
struct Witness {
    Device device;
    Bindings bindings;
    u32 count=0;
    void Bind() {
__PREFIX__
        count = binding_count;
    }
};
int main() {
    auto check=[](u32 min, u32 max, u32 cap, u32 count){
        Witness w{{cap},{min,max}};
        w.Bind();
        assert(w.count==count);
    };
    check(0,4,16,4);
    check(3,5,16,2);
    check(3,30,16,13);
    check(16,30,16,0);
    check(7,7,16,0);
    check(8,4,16,0);
    check(19,10,16,0);
    check(0,2,0,0);
    check(std::numeric_limits<u32>::max(),0,16,0);
    check(0,std::numeric_limits<u32>::max(),16,16);
}
""".replace("__PREFIX__", prefix)
clang=shutil.which("clang++-18") or shutil.which("clang++")
assert clang, "Clang with ASan/UBSan required"
with tempfile.TemporaryDirectory(prefix="encore-vertex-bind-") as tmp:
    src=Path(tmp)/"witness.cpp";bin=Path(tmp)/"witness"
    src.write_text(cpp)
    subprocess.run([clang,"-std=c++20","-O2","-Wall","-Wextra","-Werror",
                    "-fsanitize=address,undefined","-fno-sanitize-recover=all",
                    str(src),"-o",str(bin)],check=True,timeout=45)
    subprocess.run([str(bin)],check=True,timeout=30)
print("VERTEX_BINDING_RANGE_HOST_PASS normal=3 clamped=2 reversed=3 empty=2")

# Execute the source-extracted guard INCLUDING the handle-creation loop.
# Reversed and clamped-empty ranges must not probe any buffer handle,
# mutate a binding or reserve a substitute NULL buffer.
whole_prefix=method[method.index("    const u32 device_max ="):
                    method.index("    if (device.IsExtExtendedDynamicStateSupported())")]
assert whole_prefix.index("if (max_binding <= min_binding)") < whole_prefix.index("buffer_handles(handle_count)")
extended=r"""
#include <algorithm>
#include <cassert>
#include <cstdint>
#include <limits>
#include <optional>
#include <vector>
using u32=std::uint32_t;
using VkBuffer=std::uint64_t;
constexpr VkBuffer VK_NULL_HANDLE=0;
constexpr std::uint64_t VK_WHOLE_SIZE=~std::uint64_t{0};
namespace VideoCommon {[[maybe_unused]] constexpr std::size_t NUM_VERTEX_BUFFERS=32;}
namespace boost {namespace container{
template<class T,std::size_t Capacity>using static_vector=std::vector<T>;
}}
struct Buffer {
  unsigned* accesses{};VkBuffer value{};
  VkBuffer Handle() const {++*accesses;return value;}
};
struct Bindings {
  u32 min_index{}, max_index{};
  std::vector<Buffer*> buffers{};
  std::vector<u32> offsets{};
  std::vector<std::uint64_t> sizes{};
  std::vector<std::uint64_t> strides{};
};
struct Device {
  u32 max_bindings{};
  bool allows_null{};
  u32 GetMaxVertexInputBindings() const{return max_bindings;}
  bool HasNullDescriptor() const{return allows_null;}
};
struct Host {
  Device device{};
  Bindings bindings{};
  std::optional<VkBuffer> null_buffer{99};
  unsigned substitute_requests{}, selected{};
  void ReserveNullBuffer(){++substitute_requests;}
  void Bind(){
""" + whole_prefix + r"""
  selected=binding_count;
  }
};
int main(){
  unsigned calls=0;
  Buffer absent{&calls,0};
  Host reversed{{16,false},{8,4,{&absent},{9},{123}}};
  reversed.Bind();
  assert(reversed.selected==0 && calls==0 && reversed.substitute_requests==0);
  assert(reversed.bindings.offsets[0]==9 && reversed.bindings.sizes[0]==123);

  Host capped{{8,false},{8,30,{&absent},{9},{123}}};
  capped.Bind();
  assert(capped.selected==0 && calls==0 && capped.substitute_requests==0);
  assert(capped.bindings.offsets[0]==9 && capped.bindings.sizes[0]==123);

  Buffer present{&calls,77};
  Host valid{{16,false},{1,3,{&present,&absent},{3,5},{200,100},{4,8}}};
  valid.Bind();
  assert(valid.selected==2 && calls==2 && valid.substitute_requests==1);
  assert(valid.bindings.offsets[0]==3 && valid.bindings.offsets[1]==0);
  assert(valid.bindings.sizes[1]==VK_WHOLE_SIZE);

  Host maxzero{{0,false},{0,4,{&absent},{4},{8}}};
  maxzero.Bind();
  assert(maxzero.selected==0 && calls==2 && maxzero.substitute_requests==0);

  // The driver exposes only two bindings of the four host entries.
  // Unused tail handles and offset/size data must remain untouched.
  Host clipped{{2,false},{0,4,{&present,&absent,&absent,&absent},
                               {11,13,17,19},{101,103,107,109},{1,2,3,4}}};
  clipped.Bind();
#ifdef PS5_NATIVE
  assert(clipped.selected==2 && calls==4 && clipped.substitute_requests==1);
  assert(clipped.bindings.offsets[2]==17 && clipped.bindings.offsets[3]==19);
  assert(clipped.bindings.sizes[2]==107 && clipped.bindings.sizes[3]==109);
  // A malformed live range must not dereference short host arrays.
  Host short_host{{4,false},{0,3,{&present},{7},{11},{4}}};
  short_host.Bind();
  assert(short_host.selected==0 && calls==4 && short_host.substitute_requests==0);
#else
  // Desktop retains its original all-handles preparation behavior.
  assert(clipped.selected==2 && calls==6 && clipped.substitute_requests==3);
  assert(clipped.bindings.offsets[2]==0 && clipped.bindings.offsets[3]==0);
  assert(clipped.bindings.sizes[2]==VK_WHOLE_SIZE);
#endif
}
"""
with tempfile.TemporaryDirectory(prefix="encore-vertex-early-") as tmp:
    src=Path(tmp)/"vertex.cpp"
    src.write_text(extended)
    for mode in ("-O0","-O2"):
        for ps5 in (False,True):
            bin=Path(tmp)/("vertex"+mode+("-ps5" if ps5 else "-desktop"))
            built=subprocess.run([clang,"-std=c++20",mode,"-Wall","-Wextra","-Werror",
                                  "-fsanitize=undefined","-fno-sanitize-recover=all",
                                  *(["-DPS5_NATIVE=1"] if ps5 else []),
                                  str(src),"-o",str(bin)],capture_output=True,text=True,timeout=45)
            assert built.returncode==0,(mode,ps5,built.stderr[-5000:])
            run=subprocess.run([str(bin)],capture_output=True,text=True,timeout=20)
            assert run.returncode==0,(mode,ps5,run.stderr[-5000:])
print("VERTEX_EARLY_REJECTION_HOST_PASS invalid_no_handles=1 clamped_no_null=1"
      " clamped_tail_ignored=1 malformed_rejected=1 desktop_unchanged=1 valid_handles_and_fallback=1 O0_O2=1")

# Source-extracted native transform-feedback input validation. The upstream
# version constructs the fixed-capacity vector even with invalid guest arrays.
tfb_begin="void BufferCacheRuntime::BindTransformFeedbackBuffers("
tfb_end="\nvoid BufferCacheRuntime::ReserveNullBuffer("
assert native.count(tfb_begin)==1 and native.count(tfb_end)==1
tfb_method=native[native.index(tfb_begin):native.index(tfb_end,native.index(tfb_begin))]
assert "F07 reject malformed native transform-feedback binding arrays" in generator
assert "binding_count > VideoCommon::NUM_VERTEX_BUFFERS" in tfb_method
assert "bindings.offsets.size() < binding_count" in tfb_method
assert "bindings.sizes.size() < binding_count" in tfb_method
guard_begin=tfb_method.index("#ifdef PS5_NATIVE")
guard_end=tfb_method.index("#endif",guard_begin)+len("#endif")
tfb_guard=tfb_method[guard_begin:guard_end]
assert tfb_method.index("binding_count == 0") < tfb_method.index("buffer_handles(bindings.buffers.size())")
tfb_cpp=r"""
#include <cassert>
#include <cstddef>
#include <vector>
namespace VideoCommon {[[maybe_unused]] constexpr std::size_t NUM_VERTEX_BUFFERS=32;}
struct HostBindings {
    std::vector<int> buffers,offsets,sizes;
};
struct Guard {
    HostBindings bindings;
    unsigned attempts{};
    void Bind() {
__TFB_GUARD__
        ++attempts;
    }
};
int main(){
    const auto check=[](std::size_t n,std::size_t off,std::size_t sz,[[maybe_unused]] bool accepted) {
        Guard g;
        g.bindings.buffers.resize(n);
        g.bindings.offsets.resize(off);
        g.bindings.sizes.resize(sz);
        g.Bind();
#ifdef PS5_NATIVE
        assert((g.attempts==1)==accepted);
#else
        assert(g.attempts==1);
#endif
    };
    check(0,0,0,false);
    check(1,1,1,true);
    check(8,8,8,true);
    check(32,32,32,true);
    check(33,33,33,false);
    check(3,2,3,false);
    check(3,3,2,false);
    check(3,4,5,true);
}
""".replace("__TFB_GUARD__",tfb_guard)
for mode in (False,True):
    for opt in ("-O0","-O2"):
        with tempfile.TemporaryDirectory(prefix="eden-f07-tfb-guard-") as folder:
            path=Path(folder)/"tfb.cpp"; exe=Path(folder)/"tfb"
            path.write_text(tfb_cpp)
            command=[clang,"-std=c++20",opt,"-Wall","-Wextra","-Werror",
                     "-fsanitize=address,undefined","-fno-sanitize-recover=all",
                     *(['-DPS5_NATIVE=1'] if mode else []),str(path),"-o",str(exe)]
            built=subprocess.run(command,capture_output=True,text=True,timeout=45)
            assert built.returncode==0,(mode,opt,built.stderr[-3200:])
            run=subprocess.run([str(exe)],capture_output=True,text=True,timeout=20)
            assert run.returncode==0,(mode,opt,run.stderr[-3200:])
print("F07_NATIVE_TFB_BINDINGS_GUARD_PASS native_empty=1 overcapacity=1 short_arrays=1 desktop_original=1 O0=1 O2=1")

# Source-extracted index fallback: preserving a stale guest offset after
# replacing the lost VkBuffer with a 4-byte null buffer is invalid Vulkan.
index_begin="void BufferCacheRuntime::BindIndexBuffer("
index_end="\nvoid BufferCacheRuntime::BindQuadIndexBuffer("
assert native.count(index_begin)==1 and native.count(index_end)==1
index_method=native[native.index(index_begin):native.index(index_end,native.index(index_begin))]
old_index="if (vk_buffer == VK_NULL_HANDLE) {"
assert index_method.count(old_index)==1
index_start=index_method.index("    "+old_index)
index_stop=index_method.index("\n    scheduler.Record(",index_start)
index_fallback=index_method[index_start:index_stop]
assert "vk_offset = 0;" in index_fallback
assert "F07 reset native null index fallback byte offset" in generator
index_cpp=r"""
#include <cassert>
#include <cstdint>
#include <memory>
using VkBuffer=std::uint64_t;
using VkDeviceSize=std::uint64_t;
constexpr VkBuffer VK_NULL_HANDLE=0;
struct Guard {
    VkBuffer vk_buffer{};
    VkDeviceSize vk_offset{};
    std::unique_ptr<VkBuffer> null_buffer;
    unsigned created{};
    void ReserveNullBuffer() {
        ++created;
        null_buffer=std::make_unique<VkBuffer>(777);
    }
    void Bind() {
__INDEX_FALLBACK__
    }
};
int main(){
    Guard missing;
    missing.vk_buffer=VK_NULL_HANDLE;
    missing.vk_offset=123456;
    missing.Bind();
    assert(missing.vk_buffer==777 && missing.created==1);
#ifdef PS5_NATIVE
    assert(missing.vk_offset==0);
#else
    assert(missing.vk_offset==123456);
#endif
    Guard valid;
    valid.vk_buffer=12;valid.vk_offset=96;
    valid.Bind();
    assert(valid.vk_buffer==12 && valid.vk_offset==96 && valid.created==0);
}
""".replace("__INDEX_FALLBACK__",index_fallback)
for mode in (False,True):
    for opt in ("-O0","-O2"):
        with tempfile.TemporaryDirectory(prefix="eden-f07-null-index-") as folder:
            path=Path(folder)/"index.cpp";exe=Path(folder)/"index"
            path.write_text(index_cpp)
            cmd=[clang,"-std=c++20",opt,"-Wall","-Wextra","-Werror",
                 "-fsanitize=address,undefined","-fno-sanitize-recover=all",
                 *(['-DPS5_NATIVE=1'] if mode else []),str(path),"-o",str(exe)]
            built=subprocess.run(cmd,capture_output=True,text=True,timeout=45)
            assert built.returncode==0,(mode,opt,built.stderr[-3600:])
            run=subprocess.run([str(exe)],capture_output=True,text=True,timeout=20)
            assert run.returncode==0,(mode,opt,run.stderr[-3600:])
print("F07_NATIVE_NULL_INDEX_OFFSET_PASS native_offset_reset=1 real_index_unchanged=1 desktop_original=1 O0=1 O2=1")


# Dynamic vertex input without EDS consumes stride through SetVertexInputEXT.
# Preserve the invalidation before the actual BufferCache clears VertexBuffers.
stride_owners = [
    root/"vendor/encore-active/eden/src/video_core/renderer_vulkan"/name
    for name in ("vk_graphics_pipeline.cpp", "vk_graphics_pipeline_cost.cpp")
]
guard_start = "    if (key.state.dynamic_vertex_input && !key.state.extended_dynamic_state &&"
guards = []
for path in stride_owners:
    source = path.read_text()
    assert source.count(guard_start) == 1
    begin = source.index(guard_start)
    end = source.index("\n    }", begin) + len("\n    }")
    guard = source[begin:end]
    assert begin < source.index("buffer_cache.UpdateGraphicsBuffers(is_indexed)")
    guards.append(guard)
assert guards[0] == guards[1]
stride_cpp = r"""
#include <cassert>
#include <array>
namespace VideoCommon::Dirty {constexpr unsigned VertexBuffers=0;}
namespace Dirty {constexpr unsigned VertexInput=1;}
struct Maxwell {struct {std::array<bool,2> flags{};} dirty;};
struct Pipeline {struct {bool dynamic_vertex_input,extended_dynamic_state;} state;};
void Preserve(Pipeline key,Maxwell* maxwell3d) {
""" + guards[0] + r"""
}
int main() {
    for (unsigned mask=0;mask<16;++mask) {
        const bool dynamic=mask&1,eds=mask&2,buffer=mask&4,input=mask&8;
        Maxwell m{{{buffer,input}}};
        Preserve({{dynamic,eds}},&m);
        assert(m.dirty.flags[0]==buffer);
        m.dirty.flags[0]=false; // Geometry update consumes this flag.
        assert(m.dirty.flags[1]==(input||(dynamic&&!eds&&buffer)));
    }
}
"""
with tempfile.TemporaryDirectory(prefix="encore-vertex-stride-") as tmp:
    src=Path(tmp)/"stride.cpp"
    src.write_text(stride_cpp)
    for opt in ("-O0","-O2"):
        binary=Path(tmp)/("stride"+opt)
        subprocess.run([clang,"-std=c++20",opt,"-Wall","-Wextra","-Werror",
                        "-fsanitize=undefined","-fno-sanitize-recover=all",
                        str(src),"-o",str(binary)],check=True,timeout=45)
        subprocess.run([str(binary)],check=True,timeout=20)
print("VERTEX_STRIDE_INVALIDATION_PASS combinations=16 O0_O2=1")


# Physical null-buffer substitute: keep allocation, view and descriptor contracts
# identical in the three maintained owners. Compile the actual header binding
# functions, with a recording descriptor queue (not a Vulkan execution test).
fallback_header = (root / "vendor/encore-active/eden/src/video_core/renderer_vulkan/vk_buffer_cache.h").read_text()
fallback_owners = [
    root / "vendor/encore-active/eden/src/video_core/renderer_vulkan/vk_buffer_cache.cpp",
    root / "vendor/encore-active/eden/src/video_core/renderer_vulkan/vk_buffer_cache_cost.cpp",
    root / "headless/vk_buffer_cache_shutdown_ps5.cpp",
]
for owner in fallback_owners:
    source = owner.read_text()
    allocation = source.split("vk::Buffer BufferCacheRuntime::CreateNullBuffer() {", 1)[1]
    assert ".size = FALLBACK_BUFFER_SIZE," in allocation, owner
    for usage in ("UNIFORM_BUFFER", "STORAGE_BUFFER", "UNIFORM_TEXEL_BUFFER", "STORAGE_TEXEL_BUFFER", "TRANSFER_SRC"):
        assert "VK_BUFFER_USAGE_" + usage + "_BIT" in allocation, (owner, usage)
    assert allocation.index("cmdbuf.FillBuffer(") < allocation.index("cmdbuf.PipelineBarrier("), owner
    assert "VK_ACCESS_TRANSFER_WRITE_BIT" in allocation and "VK_PIPELINE_STAGE_ALL_COMMANDS_BIT" in allocation
    view = source.split("VkBufferView Buffer::View(", 1)[1].split("\n}", 1)[0]
    assert "size = FALLBACK_BUFFER_SIZE;" in view
    assert ".range = is_null ? VK_WHOLE_SIZE : static_cast<VkDeviceSize>(size)" in view
    assert "PixelFormat::R8_UNORM" in view
constant = fallback_header.split("inline constexpr u32 FALLBACK_BUFFER_SIZE = ", 1)[1].split(";", 1)[0]
bind_buffer = "    void BindBuffer(" + fallback_header.split("    void BindBuffer(", 1)[1].split("\n    }", 1)[0] + "\n    }"
bind_texture = "    void BindTextureBuffer(" + fallback_header.split("    void BindTextureBuffer(", 1)[1].split("\n    }", 1)[0] + "\n    }"
fallback_cpp = r"""
#include <cassert>
#include <cstdint>
using u32=std::uint32_t;
using VkDeviceSize=std::uint64_t;
using VkDeviceAddress=std::uint64_t;
using VkBuffer=std::uint64_t;
using VkFormat=int;
constexpr VkBuffer VK_NULL_HANDLE=0;
constexpr VkDeviceSize VK_WHOLE_SIZE=~VkDeviceSize{0};
constexpr VkFormat VK_FORMAT_UNDEFINED=0;
constexpr u32 FALLBACK_BUFFER_SIZE=__SIZE__;
namespace VideoCore::Surface { enum class PixelFormat { Invalid, R8_UNORM, RGBA32 }; }
using Format=VideoCore::Surface::PixelFormat;
struct Buffer {
    VkBuffer handle{};
    VkDeviceAddress address{};
    bool fallback{};
    u32 view_offset{},view_size{};
    Format view_format{};
    VkBuffer Handle() const { return handle; }
    VkDeviceAddress DeviceAddress() const { return address; }
    bool IsFallback() const { return fallback; }
    VkBuffer View(u32 offset,u32 size,Format format) {
        view_offset=offset;view_size=size;view_format=format;
        return handle ? 77 : 0;
    }
};
struct Queue {
    bool descriptor_buffer{};
    VkBuffer handle{};
    VkDeviceAddress address{};
    VkDeviceSize offset{},size{};
    VkFormat format{};
    bool UsesDescriptorBuffer() const { return descriptor_buffer; }
    void AddBuffer(VkBuffer h,VkDeviceAddress a,VkDeviceSize o,VkDeviceSize s) {
        handle=h;address=a;offset=o;size=s;
    }
    void AddTexelBuffer(VkBuffer h,VkDeviceAddress a,VkDeviceSize o,VkDeviceSize s,VkFormat f) {
        AddBuffer(h,a,o,s);format=f;
    }
    void AddTexelBuffer(VkBuffer h) { handle=h; }
};
struct Runtime {
    Queue guest_descriptor_queue;
    VkFormat TexelBufferFormat(Format format) const {
        assert(format!=Format::Invalid);
        return static_cast<int>(format);
    }
__BIND_BUFFER__
__BIND_TEXTURE__
};
int main(){
    Runtime runtime{};
    Buffer null{};
    Buffer fallback{3,4096,true};
    Buffer guest{4,8192,false};
    auto& q=runtime.guest_descriptor_queue;
    runtime.BindBuffer(null,999,0);
    assert(q.handle==0 && q.address==0 && q.offset==0 && q.size==VK_WHOLE_SIZE);
    runtime.BindBuffer(fallback,999,0);
    assert(q.handle==3 && q.address==4096 && q.offset==0 && q.size==16);
    runtime.BindBuffer(guest,32,64);
    assert(q.handle==4 && q.address==8192 && q.offset==32 && q.size==64);
    q.descriptor_buffer=true;
    runtime.BindTextureBuffer(fallback,999,0,Format::Invalid);
    assert(q.address==4096 && q.offset==0 && q.size==16 && q.format==1);
    runtime.BindTextureBuffer(fallback,999,128,Format::RGBA32);
    assert(q.address==4096 && q.offset==0 && q.size==16 && q.format==2);
    runtime.BindTextureBuffer(null,999,0,Format::Invalid);
    assert(q.address==0 && q.format==VK_FORMAT_UNDEFINED);
    runtime.BindTextureBuffer(guest,32,64,Format::RGBA32);
    assert(q.address==8192 && q.offset==32 && q.size==64 && q.format==2);
    q.descriptor_buffer=false;
    runtime.BindTextureBuffer(fallback,999,0,Format::Invalid);
    assert(q.handle==77 && fallback.view_offset==0 && fallback.view_size==16 && fallback.view_format==Format::R8_UNORM);
    runtime.BindTextureBuffer(guest,32,64,Format::RGBA32);
    assert(guest.view_offset==32 && guest.view_size==64 && guest.view_format==Format::RGBA32);
}
""".replace("__SIZE__",constant).replace("__BIND_BUFFER__",bind_buffer).replace("__BIND_TEXTURE__",bind_texture)
with tempfile.TemporaryDirectory(prefix="eden-null-buffer-descriptor-") as folder:
    path=Path(folder)/"fallback.cpp";exe=Path(folder)/"fallback"
    path.write_text(fallback_cpp)
    built=subprocess.run([clang,"-std=c++20","-O2","-Wall","-Wextra","-Werror",
                          "-fsanitize=undefined","-fno-sanitize-recover=all",str(path),"-o",str(exe)],
                         capture_output=True,text=True,timeout=45)
    assert built.returncode==0,built.stderr[-3600:]
    run=subprocess.run([str(exe)],capture_output=True,text=True,timeout=20)
    assert run.returncode==0,run.stderr[-3600:]
print("VULKAN_PHYSICAL_NULL_DESCRIPTOR_CONTRACT_PASS owners=3 host_binding_cases=9 gpu_execution=0")


# The real command producer uses vkCmdBindVertexBuffers2EXT with pStrides
# on EDS devices, including full dynamic vertex input. The consumer must
# declare both states in that case (NCES validation VUID 08608).
# Extract the complete dynamic state list, including maximum EDS3 options
# and the mesh exclusions, rather than recoding the selection.
import re
for owner in stride_owners:
    source = owner.read_text()
    begin = source.index("    static_vector<VkDynamicState, 34> dynamic_states{")
    end = source.index("    const VkPipelineDynamicStateCreateInfo dynamic_state_ci", begin)
    body = source[begin:end]
    enums = sorted(set(re.findall(r"VK_DYNAMIC_STATE_[A-Z0-9_]+", body)))
    methods = sorted(set(re.findall(r"device\.(Supports\w+)\(\)", body)))
    fixture = r"""
#include <algorithm>
#include <array>
#include <cassert>
#include <cstddef>
#include <vector>
enum VkDynamicState { __ENUMS__ };
template<class T, std::size_t N> using static_vector = std::vector<T>;
struct Device {
    __METHODS__
};
struct Pipeline {
    struct {
        bool extended_dynamic_state{}, dynamic_vertex_input{};
        bool extended_dynamic_state_2{}, extended_dynamic_state_2_logic_op{};
        bool extended_dynamic_state_3_blend{}, color_write_enable_dynamic{};
        bool extended_dynamic_state_3_enables{};
    } state;
};
std::vector<VkDynamicState> states(Pipeline key, [[maybe_unused]] bool mesh) {
    Device device;
    [[maybe_unused]] auto IsMeshPipeline = [mesh] { return mesh; };
__BODY__
    assert(dynamic_states.size() <= 34);
    auto sorted = dynamic_states;
    std::sort(sorted.begin(), sorted.end());
    assert(std::adjacent_find(sorted.begin(), sorted.end()) == sorted.end());
    return dynamic_states;
}
int main() {
    for (bool eds : {false,true}) for (bool vids : {false,true}) {
        Pipeline p;
        p.state.extended_dynamic_state=eds;
        p.state.dynamic_vertex_input=vids;
        for (bool extras : {false,true}) {
            p.state.extended_dynamic_state_2=extras;
            p.state.extended_dynamic_state_2_logic_op=extras;
            p.state.extended_dynamic_state_3_blend=extras;
            p.state.color_write_enable_dynamic=true;
            p.state.extended_dynamic_state_3_enables=extras;
            const auto v = states(p,false);
            assert(std::count(v.begin(),v.end(),VK_DYNAMIC_STATE_VERTEX_INPUT_BINDING_STRIDE_EXT)==eds);
            assert(std::count(v.begin(),v.end(),VK_DYNAMIC_STATE_VERTEX_INPUT_EXT)==vids);
            if (__HAS_MESH__) {
                const auto mesh = states(p,true);
                assert(std::count(mesh.begin(),mesh.end(),VK_DYNAMIC_STATE_VERTEX_INPUT_BINDING_STRIDE_EXT)==0);
                assert(std::count(mesh.begin(),mesh.end(),VK_DYNAMIC_STATE_VERTEX_INPUT_EXT)==0);
            }
        }
    }
}
""".replace("__ENUMS__",", ".join(enums)).replace("__METHODS__","\n".join(
        "bool "+name+"() const { return true; }" for name in methods)).replace("__BODY__",body).replace(
        "__HAS_MESH__","true" if "IsMeshPipeline()" in body else "false")
    with tempfile.TemporaryDirectory(prefix="encore-vertex-dynamic-state-") as directory:
        cpp = Path(directory)/"states.cpp"
        exe = Path(directory)/"states"
        cpp.write_text(fixture)
        subprocess.run([clang,"-std=c++20","-O2","-Wall","-Wextra","-Werror",
                        "-fsanitize=undefined","-fno-sanitize-recover=all",
                        str(cpp),"-o",str(exe)],check=True,timeout=45)
        subprocess.run([str(exe)],check=True,timeout=20)
    print(f"VERTEX_DYNAMIC_STATE_CONTRACT_PASS owner={owner.name} EDS_VIDS=4 maximal_layout=1")
