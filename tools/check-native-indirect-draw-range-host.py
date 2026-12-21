#!/usr/bin/env python3
"""Execute the current GPU indirect command ABI, direct and fragmented bindings."""
from pathlib import Path
import shutil
import subprocess
import tempfile

root = Path(__file__).resolve().parents[1]
active = (root / "vendor/encore-active/eden/src/video_core/buffer_cache/buffer_cache.h").read_text()
backport = (root / "vendor/sources/eden/src/video_core/buffer_cache/buffer_cache.h").read_text()
start = "template <class P>\nvoid BufferCache<P>::UpdateDrawIndirect() {"
end = "\ntemplate <class P>"
def method(text):
    assert text.count(start) == 1
    i = text.index(start)
    return text[i:text.index(end, i + len(start))]
native = method(active)
legacy = method(backport)
assert "if (size == 0 || size > static_cast<size_t>(~u32{0}))" in native
assert "if (size == 0 || size > static_cast<size_t>(~u32{0}))" not in legacy
assert native.index("if (size == 0") < native.index("GpuToCpuAddress(gpu_addr)")
assert native.count("binding = NULL_BINDING;") == 9
assert native.index("IsContinuousRange(gpu_addr, size)") < native.index("GpuToCpuAddress(gpu_addr)")
assert native.count("virtual_ranges.Query(") == 1
assert native.count("const VirtualSegments segments = *found;") == 1
assert native.count("graphics_segments.resize(first);") == 1
assert native.index("graphics_segments.resize(first);") < native.index("binding = Binding{")
assert "params.is_byte_count ? sizeof(u32)" in native
assert "IsValidIndirectDrawCommandSpan(params.buffer_size" in native

# The exact selected ABI rejects malformed command/count/stride spans before
# the first GMMU walk. Keep this helper source-owned and execute it too.
helper_begin = "[[nodiscard]] constexpr bool IsValidIndirectDrawCommandSpan("
helper_end = "\nstatic_assert(IsValidIndirectDrawCommandSpan("
assert active.count(helper_begin) == 1
at = active.index(helper_begin)
abi = active[at:active.index(helper_end, at)]
assert "draw_count - 1 <= (size - command_bytes) / stride" in abi

cpp = r"""
#include <cassert>
#include <cstddef>
#include <cstdint>
#include <limits>
#include <optional>
#include <vector>
using u32=std::uint32_t;
using u64=std::uint64_t;
using GPUVAddr=u64;
using DAddr=u64;
using BufferId=u32;
// Match the active BufferCache sentinel in the isolated source fixture.
inline constexpr BufferId NULL_BUFFER_ID=0;
ABI
struct Binding {
    DAddr device_addr{}; GPUVAddr gpu_addr{}; u32 size{}; BufferId buffer_id{};
    u32 segment_first{}, segment_count{};
};
inline constexpr Binding NULL_BINDING{};
struct DrawIndirect {
    bool include_count{},is_indexed{},is_byte_count{};
    size_t max_draw_counts{4},stride{16};
    GPUVAddr count_start_address{0x1000},indirect_start_address{0x2000};
    size_t buffer_size{64};
};
struct Memory {
    bool mapped{true},contiguous{true},granular{};
    bool IsGranularRange(GPUVAddr,size_t) const{return mapped&&granular;}
    bool IsContinuousRange(GPUVAddr,size_t) const{return mapped&&contiguous;}
    unsigned translations{};
    std::optional<DAddr> GpuToCpuAddress(GPUVAddr addr) {
        ++translations;
        return mapped ? std::optional<DAddr>(addr+0x10000) : std::nullopt;
    }
};
struct State {Binding count_buffer_binding{},indirect_buffer_binding{};};
struct VirtualSegment {DAddr device_addr{};u32 size{};};
using VirtualSegments=std::vector<VirtualSegment>;
struct MultiRangeSegment {BufferId buffer_id{};DAddr device_addr{};u32 size{};};
struct Ranges {
    VirtualSegments segments{};
    const VirtualSegments* Query(Memory&,GPUVAddr,u32) {
        return segments.empty() ? nullptr : &segments;
    }
};
struct Runtime {
    bool PrefersSparseSources() const{return false;}
    u64 PrepareMultiRangeIndirectBuffer(u64){return 1;}
};
template<class P> struct BufferCache {
    DrawIndirect* current_draw_indirect{};
    Memory* gpu_memory{};
    State* channel_state{};
    unsigned finds{};
    Runtime runtime{};
    Ranges virtual_ranges{};
    std::vector<MultiRangeSegment> graphics_segments{};
    DAddr failed_address{};
    BufferId FindBuffer(DAddr address,u32 size,bool) {
        assert(size!=0);
        ++finds;
        return address==failed_address ? 0u : 17u;
    }
    void UpdateDrawIndirect();
};
METHOD
int main() {
    static_assert(sizeof(size_t)>=8);
    assert(IsValidIndirectDrawCommandSpan(64,4,16,false,false,false));
    assert(!IsValidIndirectDrawCommandSpan(63,4,16,false,false,false));
    assert(!IsValidIndirectDrawCommandSpan(64,4,0,false,false,false));
    assert(!IsValidIndirectDrawCommandSpan(16,2,16,false,false,false));
    assert(IsValidIndirectDrawCommandSpan(20,1,0,true,false,false));
    assert(IsValidIndirectDrawCommandSpan(4,1,12,false,true,false));
    assert(!IsValidIndirectDrawCommandSpan(4,1,12,false,true,true));
    DrawIndirect d{};
    Memory m{};
    State state{};
    BufferCache<void> cache{&d,&m,&state};
    d.include_count=true;
    cache.UpdateDrawIndirect();
    assert(cache.finds==2 && m.translations==2);
    assert(state.count_buffer_binding.size==4 && state.indirect_buffer_binding.size==64);
    d.include_count=false;
    d.buffer_size=0;
    cache.UpdateDrawIndirect();
    assert(cache.finds==2 && m.translations==2);
    assert(!state.indirect_buffer_binding.size && !state.count_buffer_binding.size);
    d.buffer_size=static_cast<size_t>(std::numeric_limits<u32>::max())+1;
    state.indirect_buffer_binding=Binding{.device_addr=1,.size=42,.buffer_id=17};
    cache.UpdateDrawIndirect();
    assert(cache.finds==2 && !state.indirect_buffer_binding.size);
    d.buffer_size=std::numeric_limits<u32>::max();
    cache.UpdateDrawIndirect();
    assert(cache.finds==3 && state.indirect_buffer_binding.size==64);
    m.mapped=false;
    d.buffer_size=64;
    cache.UpdateDrawIndirect();
    assert(cache.finds==3 && !state.indirect_buffer_binding.size);
    const auto previously_translated=m.translations;
    d.buffer_size=std::numeric_limits<size_t>::max();
    cache.UpdateDrawIndirect();
    assert(m.translations==previously_translated && cache.finds==3);
    m.mapped=true;d.buffer_size=64;m.contiguous=false;
    cache.UpdateDrawIndirect();
    assert(cache.finds==3 && !state.indirect_buffer_binding.size);
    m.granular=true;
    cache.UpdateDrawIndirect();
    assert(cache.finds==4 && state.indirect_buffer_binding.size==64);
    d.indirect_start_address=0x2001;
    cache.UpdateDrawIndirect();
    assert(cache.finds==4 && !state.indirect_buffer_binding.size);
    d.indirect_start_address=std::numeric_limits<u64>::max()-3;
    cache.UpdateDrawIndirect();
    assert(cache.finds==4 && !state.indirect_buffer_binding.size);
    // GPU-produced command words on physically disjoint pages must preserve
    // both exact segments; a failed second owner rolls back the pool.
    d.indirect_start_address=0x2000;
    m.granular=false;
    cache.virtual_ranges.segments={{0x12000,32},{0x22000,32}};
    cache.UpdateDrawIndirect();
    assert(cache.finds==6 && state.indirect_buffer_binding.segment_count==2);
    assert(state.indirect_buffer_binding.size==64 && cache.graphics_segments.size()==2);
    cache.failed_address=0x22000;
    cache.UpdateDrawIndirect();
    assert(cache.finds==8 && !state.indirect_buffer_binding.size);
    assert(cache.graphics_segments.size()==2);
    cache.failed_address=0;
    // The guest count-buffer word is a separate, direct binding. It must not
    // accidentally adopt the command stream's two-segment list.
    m.contiguous=true;
    d.include_count=true;
    cache.UpdateDrawIndirect();
    assert(state.count_buffer_binding.segment_count==0 && state.count_buffer_binding.size==4);
}
""".replace("ABI",abi).replace("METHOD",native)
compiler = shutil.which("c++") or shutil.which("clang++") or shutil.which("g++")
assert compiler, "C++20 compiler required"
with tempfile.TemporaryDirectory(prefix="encore-indirect-range-") as tmp:
    source=Path(tmp)/"indirect.cpp"
    source.write_text(cpp)
    for opt in ("-O0","-O2"):
        binary=Path(tmp)/("indirect"+opt)
        subprocess.run([compiler,"-std=c++20",opt,"-Wall","-Wextra","-Werror",
                        "-fsanitize=undefined","-fno-sanitize-recover=all",
                        str(source),"-o",str(binary)],check=True,timeout=45)
        subprocess.run([str(binary)],check=True,timeout=20)
        print("NATIVE_INDIRECT_DRAW_RANGE_PASS",opt)


# Exercise the exact MME admission arithmetic in the active shared macro owner.
macro = (root / "vendor/encore-active/eden/src/video_core/macro.cpp").read_text()
hle_start = macro.index("        const u64 stride = (u64{5} + padding)")
hle_end = macro.index("        const u32 estimate", hle_start)
hle = macro[hle_start:hle_end]
assert "params.buffer_size = buffer_size;" in macro[hle_end:macro.index("void HLE_MultiDrawIndexedIndirectCount::Fallback", hle_end)]
fallback_start = macro.index("    const u64 indirect_words = u64{5} + padding;")
fallback_end = macro.index("    for (std::size_t index = first_draw;", fallback_start)
fallback = macro[fallback_start:fallback_end]
route_start = macro.index("        if (start_indirect != 0) {")
route_end = macro.index("        const u32 padding", route_start)
route = macro[route_start:route_end]
assert route_end < hle_start
guards = []
for owner, words in (("HLE_DrawArraysIndirect", 5), ("HLE_DrawIndexedIndirect", 6)):
    for entry in ("Execute", "Fallback"):
        begin = macro.index(" {\n", macro.index("void " + owner + "::" + entry + "(")) + 3
        guard = macro[begin:macro.index("\n    }", begin) + len("\n    }")]
        assert guard.startswith(f"    if (parameters.size() < {words})")
        guards.append(
            f"bool Args{len(guards)}(std::span<const u32> parameters) {{\n"
            + guard.replace("return;", "return false;") + "\n    return true;\n}\n"
        )
# Guard the native byte-count HLE before it publishes unsupported indirect topology.
byte_begin = macro.index("void HLE_DrawIndirectByteCount::Execute(")
byte_end = macro.index("void HLE_DrawIndirectByteCount::Fallback(", byte_begin)
byte_body = macro[byte_begin:byte_end]
byte_guard_start = byte_body.index("        if (!IsTopologySafe(topology)) {")
byte_guard_end = byte_body.index("        auto& params", byte_guard_start)
assert byte_guard_start < byte_body.index("params.is_byte_count = true;")
byte_guard = byte_body[byte_guard_start:byte_guard_end]

macro_cpp = r"""
#include <algorithm>
#include <array>
#include <cassert>
#include <cstddef>
#include <cstdint>
#include <limits>
#include <span>
using u32=std::uint32_t;
using u64=std::uint64_t;
bool AdmitHLE(u32 start_indirect, u32 end_indirect, u32 padding, u64* mapped_bytes = nullptr) {
    if (start_indirect >= end_indirect) return false;
INJECT_HLE
    if (mapped_bytes) *mapped_bytes = buffer_size;
    return true;
}
bool AdmitFallback(u32 start_indirect, u32 end_indirect, u32 padding,
                   std::size_t max_draws, std::span<const u32> parameters) {
    if (start_indirect >= end_indirect) return false;
INJECT_FALLBACK
    return true;
}
bool RouteIndirect(u32 start_indirect, int& calls) {
    const int system = 0, maxwell3d = 0, parameters = 0;
    auto Fallback = [&](int, int, int) { ++calls; };
INJECT_ROUTE
    return true;
}
INJECT_GUARDS
bool RouteByteCount(u32 topology, unsigned& fallbacks) {
    const int system = 0, maxwell3d = 0, parameters = 0;
    auto Fallback = [&](int, int, int) { ++fallbacks; };
    auto IsTopologySafe = [](u32 value) { return value == 4; };
INJECT_BYTE_ROUTE
    return true;
}
int main() {
    unsigned byte_fallbacks = 0;
    assert(RouteByteCount(4, byte_fallbacks) && byte_fallbacks == 0);
    assert(!RouteByteCount(5, byte_fallbacks) && byte_fallbacks == 1);
    assert(!RouteByteCount(6, byte_fallbacks) && byte_fallbacks == 2);
    int fallback_calls = 0;
    assert(RouteIndirect(0, fallback_calls) && fallback_calls == 0);
    assert(!RouteIndirect(1, fallback_calls) && fallback_calls == 1);
    assert(!RouteIndirect(0xffffffffU, fallback_calls) && fallback_calls == 2);
    std::array<u32,6> args{};
    for (size_t n = 0; n <= args.size(); ++n) {
        const auto span = std::span<const u32>{args}.first(n);
        assert(Args0(span) == (n >= 5));
        assert(Args1(span) == (n >= 5));
        assert(Args2(span) == (n >= 6));
        assert(Args3(span) == (n >= 6));
    }
    constexpr u32 max = std::numeric_limits<u32>::max();
    assert(AdmitHLE(0,1,0));
    assert(AdmitHLE(1,2,7));
    assert(!AdmitHLE(0,1,max));
    assert(!AdmitHLE(0,1,max/4));
    assert(AdmitHLE(0,1,max/4-5));
    assert(!AdmitHLE(0,max,0));
    assert(!AdmitHLE(1,1,0));
    // The final record requires its five words, not its trailing padding.
    u64 mapped_bytes = 0;
    assert(AdmitHLE(0,1,7,&mapped_bytes) && mapped_bytes == 20);
    assert(AdmitHLE(0,2,7,&mapped_bytes) && mapped_bytes == 68);
    assert(AdmitHLE(0,2,0,&mapped_bytes) && mapped_bytes == 40);
    assert(AdmitHLE(0,1,max/4-5,&mapped_bytes) && mapped_bytes == 20);
    assert(AdmitHLE(0,2,max/4-10,&mapped_bytes) && mapped_bytes == u64{max}-3);
    assert(!AdmitHLE(0,2,max/4-9,&mapped_bytes));
    std::array<u32,10> one{};
    std::array<u32,18> two{};
    assert(AdmitFallback(0,1,0,1,one));
    assert(AdmitFallback(0,2,3,2,two));
    assert(!AdmitFallback(0,2,3,2,one));
    assert(!AdmitFallback(0,1,0,1,std::span<const u32>{one}.first(9)));
    assert(!AdmitFallback(0,1,0,0,one));
    assert(!AdmitFallback(max-1,max,max,1,two));
    assert(!AdmitFallback(1,2,max,1,two));
}
""".replace("INJECT_HLE", hle.replace("return;", "return false;")).replace(
    "INJECT_FALLBACK", fallback.replace("return;", "return false;")).replace(\
    "INJECT_ROUTE", route.replace("return;", "return false;")).replace(\
    "INJECT_GUARDS", "\n".join(guards)).replace(\
    "INJECT_BYTE_ROUTE", byte_guard.replace("return;", "return false;"))
with tempfile.TemporaryDirectory(prefix="encore-mme-indirect-range-") as tmp:
    source = Path(tmp) / "mme.cpp"
    source.write_text(macro_cpp)
    for opt in ("-O0", "-O2"):
        binary = Path(tmp) / ("mme" + opt)
        subprocess.run([compiler, "-std=c++20", opt, "-Wall", "-Wextra",
                        "-Werror", "-fsanitize=undefined",
                        "-fno-sanitize-recover=all", str(source), "-o",
                        str(binary)], check=True, timeout=45)
        subprocess.run([str(binary)], check=True, timeout=20)
        print("MME_INDIRECT_DRAW_RANGE_PASS", opt)


# The same selected macro unit contains shader-stage/CBUF helpers. Check
# exact native admission guards and compile their arithmetic, not a model.
def macro_owner(name):
    begin = macro.index("void " + name + "::Execute(")
    end = macro.index("\nvoid ", begin)
    return macro[begin:end]

pair = macro_owner("HLE_D7333D26E0A93EDE")
shader = macro_owner("HLE_BindShader")
clear_cb = macro_owner("HLE_ClearConstBuffer")
guard_pair = pair[pair.index("    if (parameters.empty()"):pair.index("    maxwell3d.RefreshParameters();")]
guard_shader = shader[shader.index("    if (parameters.size() < 5)"):shader.index("    maxwell3d.RefreshParameters();")]
guard_clear = clear_cb[clear_cb.index("    if (parameters.size() < 3)"):clear_cb.index("    maxwell3d.RefreshParameters();")]
assert pair.index("if (parameters.empty()") < pair.index("shadow_scratch[42 + index]")
guard_shader_index = shader.index("index >= regs.pipelines.size()")
assert guard_shader_index < shader.index("bind_group_id >= Maxwell3D::Regs::MaxShaderStage")
assert shader.index("bind_group_id >= Maxwell3D::Regs::MaxShaderStage") < shader.index("return;", guard_shader_index)
assert shader.index("bind_group_id >= Maxwell3D::Regs::MaxShaderStage") < shader.index("regs.pipelines[index].offset = parameters[2];")
assert "regs.pipelines[index & 0xF]" not in shader
assert clear_cb.index("clear_words > base_size / sizeof(u32)") < clear_cb.index("ProcessCBMultiData(")
for name, check in (
    ("HLE_C713C83D8F63CCF3", "parameters.empty()"),
    ("HLE_SetRasterBoundingBox", "parameters.empty()"),
    ("HLE_ClearMemory", "parameters.size() < 3"),
    ("HLE_TransformFeedbackSetup", "parameters.size() < 2"),
):
    owner = macro_owner(name)
    assert owner.index(check) < owner.index("maxwell3d.RefreshParameters();")
layer = macro_owner("HLE_MultiLayerClear")
assert layer.index("parameters.size() != 1") < layer.index("parameters[0]")
interp = macro[macro.index("void MacroInterpreterImpl::Execute("):macro.index("void MacroInterpreterImpl::Reset(")]
assert interp.index("if (params.empty())") < interp.index("params[0]")
bounds_cpp = r"""
#include <array>
#include <cassert>
#include <cstddef>
#include <cstdint>
#include <limits>
#include <span>
using u32 = std::uint32_t;
using u64 = std::uint64_t;
struct Maxwell3D {
    struct Regs { static constexpr size_t MaxShaderStage = 5; };
    struct {
        std::array<int, 6> pipelines{};
        std::array<u32, 256> shadow_scratch{};
    } regs;
};
bool CanPair(std::span<const u32> parameters) {
INJECT_PAIR
    return true;
}
bool CanBindShader(std::span<const u32> parameters, Maxwell3D& maxwell3d) {
INJECT_SHADER
    return true;
}
bool CanClearNativeMacro(std::span<const u32> parameters, size_t base_size) {
    static constexpr std::array<u32, 0x7000> zeroes{};
INJECT_CLEAR
    return true;
}
int main() {
    Maxwell3D graphics{};
    std::array<u32, 5> a{};
    assert(!CanPair(std::span<const u32>{a}.first(0)));
    a[0]=4; assert(CanPair(std::span<const u32>{a}.first(1)));
    a[0]=5; assert(!CanPair(std::span<const u32>{a}.first(1)));
    a[0]=std::numeric_limits<u32>::max(); assert(!CanPair(std::span<const u32>{a}.first(1)));
    a={};
    assert(!CanBindShader(std::span<const u32>{a}.first(4),graphics));
    assert(CanBindShader(a,graphics));
    a[0]=5; assert(CanBindShader(a,graphics));
    a[0]=6; assert(!CanBindShader(a,graphics));
    a[0]=16; assert(!CanBindShader(a,graphics));
    a[0]=222; assert(!CanBindShader(a,graphics));
    a[0]=0;a[3]=4; assert(CanBindShader(a,graphics));
    a[3]=5; assert(!CanBindShader(a,graphics));
    a[3]=0x84; assert(CanBindShader(a,graphics));
    a[3]=0x85; assert(!CanBindShader(a,graphics));
    a={};
    assert(!CanClearNativeMacro(std::span<const u32>{a}.first(2),0x7000));
    a[2]=0x700; assert(CanClearNativeMacro(a,0x7000));
    a[2]=0x701; assert(!CanClearNativeMacro(a,0x7000));
    a[2]=0x5f0; assert(CanClearNativeMacro(a,0x5f00));
    a[2]=0x5f1; assert(!CanClearNativeMacro(a,0x5f00));
    a[2]=std::numeric_limits<u32>::max(); assert(!CanClearNativeMacro(a,0x7000));
}
""".replace("INJECT_PAIR", guard_pair.replace("return;", "return false;")).replace(
    "INJECT_SHADER", guard_shader.replace("return;", "return false;")).replace(
    "INJECT_CLEAR", guard_clear.replace("return;", "return false;"))
with tempfile.TemporaryDirectory(prefix="encore-hle-bounds-") as tmp:
    source = Path(tmp) / "macro_bounds.cpp"
    source.write_text(bounds_cpp)
    for opt in ("-O0", "-O2"):
        binary = Path(tmp) / ("bounds" + opt)
        subprocess.run([compiler, "-std=c++20", opt, "-Wall", "-Wextra",
                        "-Werror", "-fsanitize=undefined",
                        "-fno-sanitize-recover=all", str(source), "-o",
                        str(binary)], check=True, timeout=45)
        subprocess.run([str(binary)], check=True, timeout=20)
        print("NATIVE_HLE_MACRO_BOUNDS_PASS", opt)


# HLE ClearMemory must share the selected EngineUpload 64 MiB staging
# admission and must round partial-word tails up, not leave them unwritten.
upload = (root / "vendor/encore-active/eden/src/video_core/engines/engine_upload.cpp").read_text()
assert "constexpr u64 MaxInlineUploadBytes = u64{64} << 20;" in upload
clear_begin = macro.index("void HLE_ClearMemory::Execute(")
clear_end = macro.index("void HLE_TransformFeedbackSetup::Execute(", clear_begin)
clear = macro[clear_begin:clear_end]
guard_begin = clear.index("    if (parameters.size() < 3)")
guard_end = clear.index("    maxwell3d.RefreshParameters();", guard_begin)
guard = clear[guard_begin:guard_end]
assert "const u32 needed_memory" in guard
assert guard.index("upload_bytes > MaxInlineUploadBytes") < clear.index("zero_memory.resize")
assert "upload_bytes % sizeof(u32) != 0" in guard
clear_cpp = r"""
#include <cassert>
#include <cstddef>
#include <cstdint>
#include <span>
using u32 = std::uint32_t;
bool AdmitClearMemory(std::span<const u32> parameters, u32& words) {
INJECT_CLEAR
    words = needed_memory;
    return true;
}
int main() {
    u32 count = 0x55;
    assert(!AdmitClearMemory({}, count) && count == 0x55);
    u32 v[3]{0, 0, 0};
    assert(!AdmitClearMemory(std::span<const u32>{v}.first(2), count));
    assert(!AdmitClearMemory(v, count));
    v[2]=1; assert(AdmitClearMemory(v,count) && count==1);
    v[2]=3; assert(AdmitClearMemory(v,count) && count==1);
    v[2]=4; assert(AdmitClearMemory(v,count) && count==1);
    v[2]=5; assert(AdmitClearMemory(v,count) && count==2);
    v[2]=64U<<20; assert(AdmitClearMemory(v,count) && count==(16U<<20));
    v[2]=(64U<<20)+1; assert(!AdmitClearMemory(v,count) && count==(16U<<20));
    v[2]=0xffffffffU; assert(!AdmitClearMemory(v,count));
}
""".replace("INJECT_CLEAR",guard.replace("return;", "return false;"))
with tempfile.TemporaryDirectory(prefix="encore-hle-clear-size-") as tmp:
    source = Path(tmp) / "clear.cpp"
    source.write_text(clear_cpp)
    for opt in ("-O0", "-O2"):
        binary = Path(tmp) / ("clear" + opt)
        subprocess.run([compiler, "-std=c++20", opt, "-Wall", "-Wextra",
                        "-Werror", "-fsanitize=undefined",
                        "-fno-sanitize-recover=all", str(source), "-o",
                        str(binary)], check=True, timeout=45)
        subprocess.run([str(binary)], check=True, timeout=20)
        print("MME_CLEAR_MEMORY_BOUND_PASS", opt)


# The guest macro interpreter must stop before an out-of-range opcode or
# parameter read. Execute the maintained FetchParameter and Send methods,
# plus the exact Step admission guard; JIT execution is NOT inferred.
step_begin = macro.index("bool MacroInterpreterImpl::Step(")
step_end = macro.index("u32 MacroInterpreterImpl::GetALUResult(", step_begin)
step_body = macro[step_begin:step_end]
guard_begin = step_body.index("    if ((pc % sizeof(u32)) != 0")
guard_end = step_body.index("    u32 base_address = pc;", guard_begin)
opcode_guard = step_body[guard_begin:guard_end]
assert "pc = (std::numeric_limits<u32>::max)();" in opcode_guard
assert "return pc != (std::numeric_limits<u32>::max)();" in step_body
send_begin = macro.index("void MacroInterpreterImpl::Send(")
send_end = macro.index("\nu32 MacroInterpreterImpl::Read(", send_begin)
send = macro[send_begin:send_end]
fetch_begin = macro.index("u32 MacroInterpreterImpl::FetchParameter()")
fetch_end = macro.index("\n#ifdef ARCHITECTURE_x86_64", fetch_begin)
fetch = macro[fetch_begin:fetch_end]
assert "if (pc == (std::numeric_limits<u32>::max)())" in send
assert fetch.index("next_parameter_index >= parameters.size()") < fetch.index("parameters[next_parameter_index++]")
execute = macro[macro.index("void MacroInterpreterImpl::Execute("):macro.index("void MacroInterpreterImpl::Reset(")]
assert "ASSERT(pc == (std::numeric_limits<u32>::max)() ||" in execute

interp_cpp = r"""
#include <array>
#include <cassert>
#include <cstddef>
#include <cstdint>
#include <limits>
#include <span>
#include <vector>
using u32 = std::uint32_t;
namespace Core { struct System {}; }
namespace Engines {
struct Maxwell3D {
    unsigned sends{};
    void CallMethod(Core::System&,u32,u32,bool){++sends;}
};
}
struct Bit {
    u32 raw{};
    operator u32() const { return raw; }
    u32 Value() const { return raw; }
    void Assign(u32 v) { raw=v; }
};
struct MacroInterpreterImpl {
    std::vector<u32> parameters;
    u32 next_parameter_index{};
    u32 pc{};
    struct { Bit address{},increment{}; } method_address{};
    u32 FetchParameter();
    void Send(Core::System&,Engines::Maxwell3D&,u32);
};
INJECT_FETCH
INJECT_SEND
bool AdmitOpcode(u32& pc, std::span<const u32> code) {
INJECT_GUARD
    return true;
}
int main() {
    std::array<u32,2> ops{};
    u32 pc=0;
    assert(AdmitOpcode(pc,ops));
    pc=4; assert(AdmitOpcode(pc,ops));
    pc=8; assert(!AdmitOpcode(pc,ops) && pc==std::numeric_limits<u32>::max());
    pc=2; assert(!AdmitOpcode(pc,ops) && pc==std::numeric_limits<u32>::max());
    pc=0; assert(!AdmitOpcode(pc,std::span<const u32>{}) && pc==std::numeric_limits<u32>::max());
    MacroInterpreterImpl macro{};
    Core::System core{};
    Engines::Maxwell3D gpu{};
    macro.parameters={0x1234};
    assert(macro.FetchParameter()==0x1234);
    assert(macro.next_parameter_index==1);
    macro.pc=1;
    assert(macro.FetchParameter()==0);
    assert(macro.pc==std::numeric_limits<u32>::max());
    macro.Send(core,gpu,7);
    assert(gpu.sends==0);
    macro.pc=0;
    macro.Send(core,gpu,7);
    assert(gpu.sends==1);
}
""".replace("INJECT_FETCH",fetch).replace("INJECT_SEND",send).replace("INJECT_GUARD",opcode_guard)
with tempfile.TemporaryDirectory(prefix="encore-mme-interpreter-") as tmp:
    source = Path(tmp) / "interp.cpp"
    source.write_text(interp_cpp)
    for opt in ("-O0", "-O2"):
        binary = Path(tmp) / ("interp" + opt)
        subprocess.run([compiler, "-std=c++20", opt, "-Wall", "-Wextra",
                        "-Werror", "-fsanitize=undefined",
                        "-fno-sanitize-recover=all", str(source), "-o",
                        str(binary)], check=True, timeout=45)
        subprocess.run([str(binary)], check=True, timeout=20)
        print("MME_INTERPRETER_OPCODE_BOUND_PASS", opt)


# The native x64 JIT path is distinct from the MME interpreter. Upstream
# logged exhausted parameters, then fell through into dword[PARAMETERS].
# Check the actual emission ordering and taken-branch destination admission.
jit_fetch = macro[macro.index("Xbyak::Reg32 MacroJITx64Impl::Compile_FetchParameter()"):
                  macro.index("Xbyak::Reg32 MacroJITx64Impl::Compile_GetRegister(")]
assert jit_fetch.index("cmp(PARAMETERS, MAX_PARAMETER)") < jit_fetch.index("jb(parameter_ok, T_NEAR)")
assert jit_fetch.index("Common::X64::CallFarFunction(*this, &MacroJIT_ErrorThunk)") < jit_fetch.index(
    "Common::X64::ABI_PopRegistersAndAdjustStack(*this, PersistentCallerSavedRegs(), 0)")
assert jit_fetch.index("jmp(end_of_code, T_NEAR)") < jit_fetch.index("L(parameter_ok)")
assert jit_fetch.index("L(parameter_ok)") < jit_fetch.index("mov(eax, dword[PARAMETERS])")
jit_exec = macro[macro.index("void MacroJITx64Impl::Execute("):
                 macro.index("void MacroJITx64Impl::Compile_ALU(")]
assert jit_exec.index("if (parameters.empty())") < jit_exec.index("parameters.data() + parameters.size()")
jit_branch = macro[macro.index("void MacroJITx64Impl::Compile_Branch("):
                   macro.index("void MacroJITx64Impl::Optimizer_ScanFlags(")]
assert "jump_address < 0 ? labels.size()" in jit_branch
assert "target_index < code.size() && target_index < labels.size()" in jit_branch
assert "labels[jump_address]" not in jit_branch
assert jit_branch.count("target_label") == 5
jit_exit = macro[macro.index("bool MacroJITx64Impl::Compile_NextInstruction("):
                 macro.index("static void MacroJIT_ErrorThunk")]
assert jit_exit.index("static_cast<size_t>(pc) + 1 < code.size()") < jit_exit.index(
    "je(labels[pc + 1], T_NEAR)")
assert "je(end_of_code, T_NEAR);" in jit_exit
jit_compile = macro[macro.index("AnyCachedMacro MacroEngine::Compile("):]
assert "if (!is_interpreted && code.size() <= MAX_CODE_SIZE)" in jit_compile
assert "std::array<Xbyak::Label, MAX_CODE_SIZE> labels;" in macro
assert "std::array<Xbyak::Label, MAX_CODE_SIZE> delay_skip;" in macro

# Compile the same pure bounds used for resolving JIT code label slots. This
# does not claim the generated x64 machine code was executed.
branch_cpp = r"""
#include <cassert>
#include <array>
#include <cstddef>
#include <cstdint>
using s32=std::int32_t;
using u32=std::uint32_t;
int Target(s32 jump_address,size_t code_size,size_t slots) {
    const size_t target_index =
        jump_address < 0 ? slots : static_cast<size_t>(jump_address);
    return target_index < code_size && target_index < slots ? int(target_index) : -1;
}
bool NextDelay(u32 pc,size_t code_size,size_t slots) {
    return static_cast<size_t>(pc) + 1 < code_size &&
           static_cast<size_t>(pc) + 1 < slots;
}
int main() {
    assert(Target(-1,5,65536)==-1);
    assert(Target(0,5,65536)==0);
    assert(Target(4,5,65536)==4);
    assert(Target(5,5,65536)==-1);
    assert(Target(65536,70000,65536)==-1);
    assert(NextDelay(3,5,65536));
    assert(!NextDelay(4,5,65536));
    assert(!NextDelay(65535,65536,65536));
}
"""
with tempfile.TemporaryDirectory(prefix="encore-mme-jit-bounds-") as tmp:
    source = Path(tmp) / "jit_bounds.cpp"
    source.write_text(branch_cpp)
    for opt in ("-O0", "-O2"):
        binary = Path(tmp) / ("jit" + opt)
        subprocess.run([compiler, "-std=c++20", opt, "-Wall", "-Wextra",
                        "-Werror", "-fsanitize=undefined",
                        "-fno-sanitize-recover=all", str(source), "-o",
                        str(binary)], check=True, timeout=45)
        subprocess.run([str(binary)], check=True, timeout=20)
        print("MME_JIT_BOUNDARY_HOST_PASS", opt)


# Guest MME read method indices must be admitted BEFORE looking up the
# Maxwell register bank in either the interpreter or the x64 JIT.
interpreter_step = macro[macro.index("bool MacroInterpreterImpl::Step("):
                         macro.index("u32 MacroInterpreterImpl::GetALUResult(")]
read_case = interpreter_step[interpreter_step.index("    case Macro::Operation::Read: {"):
                             interpreter_step.index("    case Macro::Operation::Branch: {")]
reg_guard_begin = read_case.index("        if (method >= Engines::Maxwell3D::Regs::NUM_REGS)")
reg_guard_end = read_case.index("        u32 result = Read(maxwell3d, method);", reg_guard_begin)
reg_guard = read_case[reg_guard_begin:reg_guard_end]
assert "pc = (std::numeric_limits<u32>::max)();" in reg_guard
jit_read = macro[macro.index("void MacroJITx64Impl::Compile_Read("):
                 macro.index("static void MacroJIT_SendThunk")]
assert jit_read.index("cmp(RESULT, static_cast<u32>(Engines::Maxwell3D::Regs::NUM_REGS))") < jit_read.index(
    "mov(RESULT, dword[rax + offsetof(Engines::Maxwell3D, regs)")
assert "jae(end_of_code, T_NEAR);" in jit_read
assert "jmp(end_of_code, T_NEAR);" in jit_read
reg_cpp = r"""
#include <cassert>
#include <cstddef>
#include <cstdint>
#include <limits>
using u32=std::uint32_t;
namespace Engines { struct Maxwell3D { struct Regs { static constexpr size_t NUM_REGS=0xe00; }; }; }
bool AdmitRegister(u32 method,u32& pc) {
INJECT_REG
    return true;
}
int main() {
    u32 pc=0;
    assert(AdmitRegister(0,pc));
    assert(AdmitRegister(0xdff,pc));
    assert(pc==0);
    assert(!AdmitRegister(0xe00,pc) && pc==std::numeric_limits<u32>::max());
    pc=0;
    assert(!AdmitRegister(0xffffffffU,pc) && pc==std::numeric_limits<u32>::max());
}
""".replace("INJECT_REG",reg_guard)
with tempfile.TemporaryDirectory(prefix="encore-mme-reg-bounds-") as tmp:
    source=Path(tmp)/"reg.cpp"
    source.write_text(reg_cpp)
    for opt in ("-O0","-O2"):
        exe=Path(tmp)/("reg"+opt)
        subprocess.run([compiler,"-std=c++20",opt,"-Wall","-Wextra","-Werror",
                        "-fsanitize=undefined","-fno-sanitize-recover=all",
                        str(source),"-o",str(exe)],check=True,timeout=45)
        subprocess.run([str(exe)],check=True,timeout=20)
        print("MME_REGISTER_READ_BOUND_PASS", opt)

# The active indirect-draw Vulkan owners must publish CPU staging uploads to
# DRAW_INDIRECT, not merely to shader stages. Replay the exact maintained
# control-flow fragments with both native and portable pipeline owners.
base = (root / "vendor/encore-active/eden/src/video_core/buffer_cache/buffer_cache_base.h").read_text()
member_begin = "    [[nodiscard]] bool HasDirectIndirectInput() const noexcept {"
member_end = "    // Only direct owners need a shader/transfer-write -> indirect-read barrier."
assert base.count(member_begin) == 1
at = base.index(member_begin)
direct_owner = base[at:base.index(member_end, at)]
assert "current_draw_indirect" in direct_owner
assert "indirect_buffer_binding.segment_count < 2" in direct_owner

for pipeline_name in ("vk_graphics_pipeline_cost.cpp", "vk_graphics_pipeline.cpp"):
    pipeline = (root / "vendor/encore-active/eden/src/video_core/renderer_vulkan" / pipeline_name).read_text()
    upload_begin = "    const bool uploaded_direct_indirect ="
    upload_end = "    if (buffer_cache.HasBufferAdmissionFailure())"
    final_begin = "    if (uploaded_direct_indirect) {"
    final_end = "    if (!buffer_cache.PrepareDrawIndirectGpuBuffer()) {"
    assert pipeline.count(upload_begin) == pipeline.count(final_begin) == 1, pipeline_name
    i = pipeline.index(upload_begin)
    j = pipeline.index(upload_end, i)
    k = pipeline.index(final_begin, j)
    l = pipeline.index(final_end, k)
    upload_fragment = pipeline[i:j]
    final_fragment = pipeline[k:l]
    assert upload_fragment.index("HasDirectIndirectInput()") < upload_fragment.index("runtime.PostCopyBarrier()")
    assert upload_fragment.index("runtime.PostCopyBarrier()") < upload_fragment.index("any_buffer_uploaded = false")
    assert "buffer_cache.runtime.BarrierBeforeIndirectRead();" in final_fragment
    # Compile the exact maintained member and both boundary fragments.
    ordering_cpp = r"""
#include <cassert>
#include <vector>
struct Binding { unsigned segment_count{}; };
struct State { Binding indirect_buffer_binding{}; };
struct Draw {};
struct Runtime {
    std::vector<char> observed{};
    void PostCopyBarrier() { observed.push_back('S'); }
    void BarrierBeforeIndirectRead() { observed.push_back('I'); }
};
struct BufferCache {
    Runtime runtime{};
    bool any_buffer_uploaded{};
    State* channel_state{};
    Draw* current_draw_indirect{};
DIRECT_MEMBER
};
struct Pipeline {
    BufferCache buffer_cache{};
    void Configure() {
UPLOAD_FRAGMENT
FINAL_FRAGMENT
    }
};
int main() {
    State state{};
    Draw draw{};
    Pipeline p{};
    p.buffer_cache.channel_state=&state;
    p.buffer_cache.any_buffer_uploaded=true;
    p.buffer_cache.current_draw_indirect=&draw;
    p.Configure();
    assert((p.buffer_cache.runtime.observed==std::vector<char>{'S','I'}));
    assert(!p.buffer_cache.any_buffer_uploaded);
    p.buffer_cache.runtime.observed.clear();
    p.Configure();
    assert(p.buffer_cache.runtime.observed.empty());
    // Direct count/command uploads are present only when an indirect
    // command is actually pending.
    p.buffer_cache.current_draw_indirect=nullptr;
    p.buffer_cache.any_buffer_uploaded=true;
    p.Configure();
    assert((p.buffer_cache.runtime.observed==std::vector<char>{'S'}));
    p.buffer_cache.runtime.observed.clear();
    p.buffer_cache.current_draw_indirect=&draw;
    state.indirect_buffer_binding.segment_count=2;
    p.buffer_cache.any_buffer_uploaded=true;
    p.Configure();
    assert((p.buffer_cache.runtime.observed==std::vector<char>{'S'}));
    p.buffer_cache.runtime.observed.clear();
    state.indirect_buffer_binding.segment_count=1;
    p.buffer_cache.any_buffer_uploaded=true;
    p.Configure();
    assert((p.buffer_cache.runtime.observed==std::vector<char>{'S','I'}));
}
""".replace("DIRECT_MEMBER", direct_owner).replace("UPLOAD_FRAGMENT", upload_fragment).replace("FINAL_FRAGMENT", final_fragment)
    with tempfile.TemporaryDirectory(prefix="encore-direct-indirect-upload-") as directory:
        path = Path(directory) / "indirect_upload.cpp"
        path.write_text(ordering_cpp)
        for opt in ("-O0", "-O2"):
            binary = Path(directory) / ("indirect-upload"+opt)
            subprocess.run([compiler, "-std=c++20", opt, "-Wall", "-Wextra", "-Werror",
                            "-fsanitize=undefined", "-fno-sanitize-recover=all",
                            str(path), "-o", str(binary)], check=True, timeout=45)
            subprocess.run([str(binary)], check=True, timeout=20)
            print("DIRECT_INDIRECT_CPU_UPLOAD_BARRIER_PASS", pipeline_name, opt)
