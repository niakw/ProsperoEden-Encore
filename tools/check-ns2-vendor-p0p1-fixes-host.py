#!/usr/bin/env python3
"""Host witnesses for the generic Lichii/Eglantine fixes selected in encore-active.

Extracts the reviewed code from the active vendor tree and executes it with
small host fixtures (O0/O2, UBSan where requested):

- Lichii #3625: ReplaceUsesWith resolves Identity chains.
- Lichii #3626 (with #3615): Maxwell SHF immediate bits, .HI and 64 clamp.
- Eglantine #1281: constant-buffer image index is dynamically uniform.
- Lichii #3616: SPIR-V laid-out arrays use a distinct signed length constant.
- Lichii #3617: mesh Workgroup variables stay without explicit layout.
- Eglantine #1281: wide storage fallbacks compute the word index once.
- Eglantine 12ae05c373: native Task/Mesh guest lane uses LocalInvocationId.x.
- Eglantine #1281 patch 02: ObjectPool::Free and synchronous compute IR release,
  including the PS5-native vk_pipeline_cache_cost.cpp owner.
- Eglantine #1280 patch 09: EAGAIN socket polls return without logging.
- Eglantine #1282 patch 10: samples flush-list reuse and scheduled host resets.
- Lichii pr3656: host timer one-shot rearm suppresses its own wake (adapted).
- Eglantine #1272 and Lichii #3638: legacy AMD pipeline worker cap and
  Qualcomm 512.676.53 push-descriptor disable markers.
- Lichii #2525: signed IADD overflow includes the negative boundary.
- Lichii NCA verify: stalled reads wait boundedly and stay cancellable.
- Lichii kernel core threads: main and idle threads close on shutdown.
- Lichii dynarmic: negative FPToFixed values round before range checks.
- Lichii IPSwitch: empty records are skipped before memcpy.
- Eglantine logging: FormatLogMessage survives bad_alloc under noexcept.
- Lichii audio/NFC/BCAT: bound depop, performance and resample inputs, key magic
  length and name validation before the first NUL.
- Lichii shader/file_sys/texture: refuse ISBERD register indices, promote IPS32
  shifts in u32, skip empty RangeMap ranges and list transcoded image formats.
- Lichii shader/file_sys: lower double conversions and immediates, read F2I doubles
  from both cbuf words, bound cbuf banks and compressed-storage reads, stop SSBO
  tracking at 1-bit values and emit the TCS invocation ID.
- Lichii shader/file_sys: scalar 1D gradient derivatives and offsets, GLASM 3D
  gradient operands, fail-short compressed data reads and count only bytes read.
- Eglantine #1260: NCA section storage and partition filesystems open on first
  use under a mutex, keeping header validation and update detection eager.
- Eglantine #1323: the x64 dynarmic backend reports block compile start and end,
  and other guest cores wait on a per-process stall gate while a compile runs.
- Lichii #3721 (NS2 subset): SPIR-V narrow global loads, idle throttling of the
  video ready event until input, BGRA storage views for red/blue-swizzled RGBA
  descriptors, and full-surface DMA copies skip reading the destination.
- Lichii #3722/#3723: SSE4.1 ASTC LDR decode and BC1/BC3 compression paths with
  scalar fallback; exercised by check_cpu_texture_simd_host.py.

This is a host-only source witness. It does not build PS5 code, run Vulkan or
claim a console result.
"""
from collections import Counter
from pathlib import Path
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "vendor/encore-active/eden/src"
SHADER = SRC / "shader_recompiler"

compiler = (shutil.which("clang++-18") or shutil.which("clang++") or
            shutil.which("g++") or shutil.which("c++"))
assert compiler, "a C++20 host compiler is required"


def section(text: str, begin: str, end: str, label: str) -> str:
    assert text.count(begin) == 1, (label, "begin", text.count(begin))
    body = text.index(begin) + len(begin)
    stop = text.find(end, body)
    assert stop != -1, (label, "end")
    return text[body:stop]


def compile_and_run(name: str, source: str, options: tuple[str, ...] = ("-O0", "-O2")) -> None:
    with tempfile.TemporaryDirectory(prefix=f"encore-{name}-") as scratch:
        cpp = Path(scratch) / f"{name}.cpp"
        cpp.write_text(source)
        for opt in options:
            exe = Path(scratch) / f"{name}-{opt[1:]}"
            command = [compiler, "-std=c++20", opt, "-Wall", "-Wextra", "-Werror",
                       "-fsanitize=undefined", "-fno-sanitize-recover=all",
                       str(cpp), "-o", str(exe)]
            built = subprocess.run(command, capture_output=True, text=True, timeout=60)
            assert built.returncode == 0, (name, opt, built.stderr[-6000:])
            run = subprocess.run([str(exe)], capture_output=True, text=True, timeout=30)
            assert run.returncode == 0, (name, opt, run.stdout, run.stderr)
            print(run.stdout.strip(), opt)


# --- Lichii #3625: ReplaceUsesWith resolves Identity chains -----------------
micro_path = SHADER / "frontend/ir/microinstruction.cpp"
micro = micro_path.read_text()
replace_body = section(micro,
                       "void Inst::ReplaceUsesWith(Value replacement) {\n",
                       "\n}\n", "ReplaceUsesWith")
assert replace_body.index("while (replacement.IsIdentity())") < replace_body.index("Invalidate();")
assert replace_body.index("while (replacement.IsIdentity())") < replace_body.index("ReplaceOpcode(Opcode::Identity);")
identity_fixture = r'''
#include <array>
#include <cassert>
#include <cstddef>
#include <cstdio>
enum class Opcode { Other = 0, Identity = 1 };
struct Inst;
struct Value {
    ::Inst* inst{};
    bool immediate{};
    bool IsImmediate() const { return immediate; }
    bool IsIdentity() const;
    ::Inst* Inst() const { return inst; }
};
struct Inst {
    Opcode op{Opcode::Other};
    std::array<Value, 1> args{};
    int uses{};
    void Invalidate() {}
    void ReplaceOpcode(Opcode o) { op = o; }
    void Use(const Value&) { ++uses; }
    const Value& Arg(std::size_t i) const { return args[i]; }
    void ReplaceUsesWith(Value replacement);
};
inline bool Value::IsIdentity() const { return inst != nullptr && inst->op == Opcode::Identity; }
void Inst::ReplaceUsesWith(Value replacement) {
__BODY__
}
int main() {
    Inst start;
    Inst inner{Opcode::Identity, {Value{&start, false}}};
    Inst outer{Opcode::Identity, {Value{&inner, false}}};
    Inst sum;
    sum.ReplaceUsesWith(Value{&outer, false});
    assert(sum.op == Opcode::Identity);
    assert(sum.args[0].inst == &start);
    assert(sum.uses == 1);
    // An Identity replaced with itself resolves before it is made an Identity.
    Inst identity{Opcode::Identity, {Value{&start, false}}};
    identity.ReplaceUsesWith(Value{&identity, false});
    assert(identity.args[0].inst == &start);
    // A replaced instruction replaced with an Identity of itself terminates.
    Inst sum2;
    sum2.ReplaceUsesWith(Value{&start, false});
    Inst id2{Opcode::Identity, {Value{&sum2, false}}};
    sum2.ReplaceUsesWith(Value{&id2, false});
    assert(sum2.args[0].inst == &start);
    assert(id2.args[0].inst == &sum2);
    std::puts("NS2_IDENTITY_CHAIN_HOST_PASS");
}
'''.replace("__BODY__", replace_body)
compile_and_run("identity", identity_fixture)

# --- Lichii #3626/#3615: Maxwell SHF ---------------------------------------
shf_path = SHADER / "frontend/maxwell/translate/impl/integer_funnel_shift.cpp"
shf_source = shf_path.read_text()
shf_impl = "enum class MaxShift : u64 {" + section(
    shf_source, "enum class MaxShift : u64 {", "\nvoid TranslatorVisitor::SHF_l_reg", "SHF")
assert "BitField<48, 1, u64> high_result;" in shf_impl
assert "BitField<49, 1, u64> x_mode;" in shf_impl
assert "SHF.L with .HI" in shf_impl
assert shf_source.count("ImmediateAmount(*this, insn)") == 2
assert "GetImm20(insn)" not in shf_source
shf_fixture = r'''
#include <cassert>
#include <cstddef>
#include <cstdint>
#include <cstdio>
#include <exception>
#include <type_traits>
using u32 = std::uint32_t;
using u64 = std::uint64_t;
using s32 = std::int32_t;
using s64 = std::int64_t;
struct LETag {};
template <std::size_t Position, std::size_t Bits, typename T, typename EndianTag = LETag>
struct BitField {
    using Underlying = typename std::conditional_t<std::is_enum_v<T>, std::underlying_type<T>,
                                                   std::enable_if<true, T>>::type;
    using StorageType = std::make_unsigned_t<Underlying>;
    StorageType storage{};
    constexpr operator T() const {
        return static_cast<T>((storage >> Position) & ((StorageType(1) << Bits) - 1));
    }
};
struct NotImplementedException : std::exception {
    template <typename... Args> explicit NotImplementedException(Args&&...) {}
    const char* what() const noexcept override { return "not implemented"; }
};
namespace IR {
enum class Reg : u32 {};
struct Value {
    bool immediate{};
    u32 low{};
    u32 high{};
    bool IsImmediate() const { return immediate; }
};
struct U1 : Value { U1() = default; explicit U1(const Value& v) : Value(v) {} };
struct U32 : Value {
    U32() = default;
    explicit U32(const Value& v) : Value(v) {}
};
struct U32x2 : Value { U32x2() = default; explicit U32x2(const Value& v) : Value(v) {} };
struct U64 : Value { U64() = default; explicit U64(const Value& v) : Value(v) {} };
struct IREmitter {
    U32 Imm32(u32 v) { Value x; x.immediate = true; x.low = v; return U32(x); }
    U32x2 CompositeConstruct(const U32& lo, const U32& hi) {
        Value x; x.low = lo.low; x.high = hi.low; return U32x2(x);
    }
    U64 PackUint2x32(const U32x2& v) { Value x; x.low = v.low; x.high = v.high; return U64(x); }
    Value UnpackUint2x32(const U64& v) { Value x; x.low = v.low; x.high = v.high; return x; }
    U32 CompositeExtract(const Value& v, u32 index) {
        Value x; x.low = index == 0 ? v.low : v.high; return U32(x);
    }
    U32 BitwiseAnd(const U32& a, const U32& b) { Value x; x.low = a.low & b.low; return U32(x); }
    U32 ISub(const U32& a, const U32& b) { Value x; x.low = a.low - b.low; return U32(x); }
    U32 UMin(const U32& a, const U32& b) {
        Value x; x.low = a.low < b.low ? a.low : b.low; return U32(x);
    }
    U1 ILessThan(const U32& a, const U32& b, bool) {
        Value x; x.low = a.low < b.low ? 1U : 0U; return U1(x);
    }
    Value Select(const U1& c, const Value& t, const Value& f) { return c.low != 0 ? t : f; }
    U64 ShiftLeftLogical(const U64& a, const U32& s) {
        u64 x = (u64(a.high) << 32) | a.low; u64 r = x << s.low;
        Value v; v.low = u32(r); v.high = u32(r >> 32); return U64(v);
    }
    U64 ShiftRightLogical(const U64& a, const U32& s) {
        u64 x = (u64(a.high) << 32) | a.low; u64 r = x >> s.low;
        Value v; v.low = u32(r); v.high = u32(r >> 32); return U64(v);
    }
    U64 ShiftRightArithmetic(const U64& a, const U32& s) {
        s64 x = static_cast<s64>((u64(a.high) << 32) | a.low); s64 r = x >> s.low;
        Value v; v.low = u32(static_cast<u64>(r)); v.high = u32(static_cast<u64>(r) >> 32);
        return U64(v);
    }
};
} // namespace IR
struct TranslatorVisitor {
    IR::IREmitter ir;
    IR::U32 regs[8]{};
    unsigned written_reg{~0U};
    IR::U32 written{};
    IR::U32 X(IR::Reg r) const { return regs[static_cast<u32>(r) & 7U]; }
    void X(IR::Reg r, const IR::U32& value) {
        written_reg = static_cast<u32>(r) & 7U; written = value;
    }
};
namespace Shader::Maxwell {
namespace {
__IMPL__
static u32 Ref(u64 x, u32 amount, bool width32, bool right, bool is_signed, bool wrap,
               bool high_word, bool immediate) {
    const u32 max_shift = width32 ? 32U : 63U;
    const u32 safe = wrap ? (amount & (max_shift - 1U)) : (amount < max_shift ? amount : max_shift);
    u64 shifted{};
    if (!right) {
        shifted = x << safe;
    } else if (is_signed) {
        shifted = static_cast<u64>(static_cast<s64>(x) >> safe);
    } else {
        shifted = x >> safe;
    }
    u32 result = high_word ? u32(shifted >> 32) : u32(shifted);
    if (!width32 && !wrap && !(right && is_signed) && !immediate && amount >= 64U) {
        result = 0;
    }
    return result;
}
static u64 Insn(u32 amount, u32 lo_reg, u32 max_shift, u32 dest, u32 cc = 0,
                u32 hi = 0, u32 x_mode = 0, u32 wrap = 0) {
    u64 insn = 0;
    insn |= u64(dest & 0xffU);
    insn |= u64(lo_reg & 0xffU) << 8;
    insn |= u64(amount & 0x3fU) << 20;
    insn |= u64(max_shift & 3U) << 37;
    insn |= u64(cc & 1U) << 47;
    insn |= u64(hi & 1U) << 48;
    insn |= u64(x_mode & 1U) << 49;
    insn |= u64(wrap & 1U) << 50;
    return insn;
}
static void ExpectThrows(TranslatorVisitor& v, u64 insn, const IR::U32& shift,
                         const IR::U32& high, bool right) {
    bool threw{};
    try {
        SHF(v, insn, shift, high, right);
    } catch (const NotImplementedException&) {
        threw = true;
    }
    assert(threw);
}
int run_tests() {
    TranslatorVisitor v;
    const u32 hi_word = 0x89abcdefU;
    const u32 lo_word = 0x01234567U;
    v.regs[1] = IR::IREmitter{}.Imm32(lo_word);
    v.regs[1].immediate = false;
    v.regs[2] = IR::IREmitter{}.Imm32(0U);
    v.regs[2].immediate = false;
    // Immediate amount is bits 20-25, not the GetImm20 mode overlap.
    assert(ImmediateAmount(v, Insn(37, 1, 2, 3)).low == 37U);
    assert(ImmediateAmount(v, Insn(0, 1, 0, 3)).low == 0U);
    const u64 packed = (u64(hi_word) << 32) | lo_word;
    struct Case {
        u32 amount;
        u32 max_shift;
        bool right;
        u32 hi_flag;
        u32 wrap;
        bool register_shift;
    };
    const Case cases[] = {
        {20, 0, true, 0, 0, false},   // SHF.R.U32 immediate
        {32, 0, false, 0, 0, false},  // SHF.L.U32 immediate 32
        {37, 2, true, 0, 0, false},   // SHF.R.U64 immediate 37
        {70, 2, false, 0, 0, true},   // SHF.L.U64 register >= 64
        {64, 2, true, 0, 0, true},    // SHF.R.U64 register 64
        {64, 3, true, 0, 0, true},    // SHF.R.S64 register 64 (sign)
        {20, 3, true, 0, 0, true},    // SHF.R.S64 register 20
        {37, 0, true, 0, 1, true},    // SHF.R.U32.W register
        {20, 2, true, 1, 0, true},    // SHF.R.U64.HI register 20
    };
    for (const Case& c : cases) {
        const bool width32 = c.max_shift == 0;
        const bool is_signed = c.max_shift == 3;
        if (c.register_shift) {
            v.regs[2].low = c.amount;
        }
        const IR::U32 amount = c.register_shift ? v.regs[2] : v.ir.Imm32(c.amount);
        TranslatorVisitor run;
        run.regs[1] = v.regs[1];
        run.regs[2] = v.regs[2];
        const IR::U32 high = run.ir.Imm32(hi_word);
        const u64 insn = Insn(c.amount, 1, c.max_shift, 3, 0, c.hi_flag, 0, c.wrap);
        SHF(run, insn, amount, high, c.right);
        const u32 expected = Ref(packed, c.amount, width32, c.right, is_signed,
                                 c.wrap != 0, !c.right || c.hi_flag != 0,
                                 !c.register_shift);
        if (run.written.low != expected || run.written_reg != 3U) {
            std::fprintf(stderr, "case amount=%u max=%u right=%d hi=%u wrap=%u reg=%d got=%08x want=%08x reg_out=%u\n",
                         c.amount, c.max_shift, int(c.right), c.hi_flag, c.wrap,
                         int(c.register_shift), run.written.low, expected, run.written_reg);
        }
        assert(run.written_reg == 3U);
        assert(run.written.low == expected);
    }
    // Refused encodings.
    ExpectThrows(v, Insn(4, 1, 0, 3, 0, 1, 0, 0), v.ir.Imm32(4), v.ir.Imm32(hi_word), false);
    ExpectThrows(v, Insn(4, 1, 0, 3, 0, 0, 1, 0), v.ir.Imm32(4), v.ir.Imm32(hi_word), true);
    ExpectThrows(v, Insn(4, 1, 1, 3, 0, 0, 0, 0), v.ir.Imm32(4), v.ir.Imm32(hi_word), true);
    ExpectThrows(v, Insn(4, 1, 0, 3, 1, 0, 0, 0), v.ir.Imm32(4), v.ir.Imm32(hi_word), true);
    // Register .S64 shift by 64 gives the sign word.
    assert(Ref(packed, 64, false, true, true, false, false, false) == 0xffffffffU);
    std::puts("NS2_MAXWELL_SHF_HOST_PASS");
    return 0;
}
} // namespace Shader::Maxwell
int main() { return Shader::Maxwell::run_tests(); }
'''.replace("__IMPL__", shf_impl)
compile_and_run("shf", shf_fixture)

# --- Eglantine #1281: constant-buffer image index is dynamically uniform ----
image_path = SHADER / "backend/spirv/emit_spirv_image.cpp"
image = image_path.read_text()
uniform_fn = section(image, "[[nodiscard]] bool IsProvablyDynamicallyUniform(",
                     "\n[[nodiscard]] bool MarkNonUniform(", "IsProvablyDynamicallyUniform")
assert uniform_fn.startswith("const IR::Value& value, int depth = 0) {\n")
uniform_fn = "[[nodiscard]] bool IsProvablyDynamicallyUniform(" + uniform_fn
mark = section(image, "[[nodiscard]] bool MarkNonUniform(", "\nclass ImageOperands", "MarkNonUniform")
assert "const bool uniform_index" in mark
assert mark.index("const bool uniform_index") < mark.index("IsNonUniformSupported")
uniform_guard = mark.index("if (uniform_index) {\n        return false;\n    }")
support_guard = mark.index("if (!IsNonUniformSupported(ctx.profile, kind)) {")
throw_guard = mark.index('throw LogicError("Native dynamic image descriptor requires non-uniform indexing support");')
decorate_guard = mark.index("DecorateNonUniform(ctx, idx);")
assert uniform_guard < support_guard < throw_guard < decorate_guard
assert "NonUniformKind::UniformTexelBuffer" in mark and "NonUniformKind::StorageTexelBuffer" in mark
assert "? index.IsImmediate()" in mark
assert "IsProvablyDynamicallyUniform(index);" in mark
uniform_fixture = r'''
#include <cassert>
#include <cstddef>
#include <cstdio>
#include <deque>
#include <utility>
#include <vector>
namespace IR {
enum class Opcode {
    Other, GetCbufU32, GetCbufU32x2, IAdd32, ISub32, IMul32, ShiftLeftLogical32,
    ShiftRightLogical32, ShiftRightArithmetic32, BitwiseAnd32, BitwiseOr32, BitwiseXor32,
    BitFieldUExtract, BitFieldSExtract, BitFieldInsert, UMin32, UMax32, SMin32, SMax32,
    CompositeExtractU32x2, CompositeExtractU32x3, CompositeExtractU32x4, LoadStorage32
};
struct Inst;
struct Value {
    const Inst* inst{};
    bool immediate{};
    bool IsImmediate() const { return immediate; }
    const Inst* TryInstRecursive() const { return inst; }
};
struct Inst {
    Opcode op{Opcode::Other};
    std::vector<Value> args;
    Opcode GetOpcode() const { return op; }
    std::size_t NumArgs() const { return args.size(); }
    Value Arg(std::size_t i) const { return args[i]; }
};
} // namespace IR
namespace Shader::Backend::SPIRV {
__IMPL__
}
struct Graph {
    std::deque<IR::Inst> insts;
    IR::Value Imm() const { IR::Value v; v.immediate = true; return v; }
    IR::Value Make(IR::Opcode op, std::vector<IR::Value> args) {
        insts.push_back(IR::Inst{op, std::move(args)});
        IR::Value v; v.inst = &insts.back(); return v;
    }
    IR::Value Unary(IR::Opcode op, IR::Value a) { return Make(op, {a}); }
};
int main() {
    using IR::Opcode;
    using Shader::Backend::SPIRV::IsProvablyDynamicallyUniform;
    Graph g;
    const IR::Value imm = g.Imm();
    assert(IsProvablyDynamicallyUniform(imm));
    const IR::Value cbuf = g.Make(Opcode::GetCbufU32, {imm, imm});
    assert(IsProvablyDynamicallyUniform(cbuf));
    const IR::Value add = g.Make(Opcode::IAdd32, {cbuf, imm});
    assert(IsProvablyDynamicallyUniform(add));
    const IR::Value umin = g.Make(Opcode::UMin32, {add, g.Make(Opcode::IMul32, {cbuf, imm})});
    assert(IsProvablyDynamicallyUniform(umin));
    const IR::Value load = g.Make(Opcode::LoadStorage32, {imm, imm});
    assert(!IsProvablyDynamicallyUniform(load));
    assert(!IsProvablyDynamicallyUniform(g.Make(Opcode::IAdd32, {cbuf, load})));
    // Seven IAdd32 levels reach the cbuf operands; eight exceed the depth guard.
    IR::Value chain = cbuf;
    for (int i = 0; i < 7; ++i) chain = g.Unary(Opcode::IAdd32, chain);
    assert(IsProvablyDynamicallyUniform(chain));
    chain = g.Unary(Opcode::IAdd32, chain);
    assert(!IsProvablyDynamicallyUniform(chain));
    std::puts("NS2_UNIFORM_IMAGE_INDEX_HOST_PASS");
}
'''.replace("__IMPL__", uniform_fn)
compile_and_run("uniform-image", uniform_fixture)

# --- Lichii #3616/#3617: SPIR-V laid-out arrays and mesh Workgroup layout ---
context_path = SHADER / "backend/spirv/spirv_emit_context.cpp"
context = context_path.read_text()
header_path = SHADER / "backend/spirv/spirv_emit_context.h"
header = header_path.read_text()
assert "[[nodiscard]] Id TypeLaidOutArray(Id element_type, u32 length, u32 stride);" in header
assert "::Common::unordered_map<u32, u32> laid_out_arrays;" in header
assert "ctx.TypeLaidOutArray(type, 65536U / element_size, element_size)" in context
assert "TypeLaidOutArray(element_type, num_elements, element_size)" in context
assert context.count("= TypeLaidOutArray(U32[1],") == 2
assert "const bool plain_workgroup_variables{stage == Stage::Mesh};" in context
assert "profile.supported_spirv >= 0x00010400 && profile.support_explicit_workgroup_layout &&" in context
assert context.index("const bool plain_workgroup_variables{stage == Stage::Mesh};") < context.index(
    "uses_explicit_workgroup_layout =")
assert context.index("uses_explicit_workgroup_layout =") < context.index(
    "profile.supported_spirv >= 0x00010400 && profile.support_explicit_workgroup_layout &&")
laid_body = section(context, "Id EmitContext::TypeLaidOutArray(Id element_type, u32 length, u32 stride) {",
                    "\n}\n", "TypeLaidOutArray")
laid_fixture = r'''
#include <cassert>
#include <cstdint>
#include <cstdio>
#include <exception>
#include <limits>
#include <map>
#include <utility>
using u32 = std::uint32_t;
using s32 = std::int32_t;
using u64 = std::uint64_t;
namespace spv { enum class Decoration { ArrayStride }; }
struct LogicError : std::exception {
    template <typename... Args> explicit LogicError(Args&&...) {}
    const char* what() const noexcept override { return "logic error"; }
};
namespace Shader::Backend::SPIRV {
struct Id { u32 value{}; };
struct EmitContext {
    std::map<u32, u32> laid_out_arrays;
    std::map<std::pair<u32, u32>, u32> types;
    u32 next_type{1};
    int decorated{};
    u32 last_decorated{};
    u32 last_stride{};
    Id SConst(s32 value) { return Id{0x80000000U | static_cast<u32>(value)}; }
    Id ConstU32(u32 value) { return Id{value}; }
    Id TypeArray(Id element, Id length) {
        const auto key = std::make_pair(element.value, length.value);
        const auto [it, inserted] = types.try_emplace(key, next_type);
        if (inserted) ++next_type;
        return Id{it->second};
    }
    void Decorate(Id type, spv::Decoration, u32 stride) {
        ++decorated; last_decorated = type.value; last_stride = stride;
    }
    Id TypeLaidOutArray(Id element_type, u32 length, u32 stride);
};
Id EmitContext::TypeLaidOutArray(Id element_type, u32 length, u32 stride) {
__BODY__
}
int run_tests() {
    EmitContext ctx;
    const Id first = ctx.TypeLaidOutArray(Id{7}, 4, 4);
    assert(ctx.decorated == 1 && ctx.last_stride == 4U);
    assert(first.value == ctx.TypeArray(Id{7}, ctx.SConst(4)).value);
    assert(first.value != ctx.TypeArray(Id{7}, ctx.ConstU32(4)).value);
    const Id second = ctx.TypeLaidOutArray(Id{7}, 4, 4);
    assert(second.value == first.value && ctx.decorated == 1);
    bool threw{};
    try { (void)ctx.TypeLaidOutArray(Id{7}, 4, 8); } catch (const LogicError&) { threw = true; }
    assert(threw);
    threw = false;
    try { (void)ctx.TypeLaidOutArray(Id{7}, 0x80000000U, 4); } catch (const LogicError&) { threw = true; }
    assert(threw);
    // A shared-memory word array as long as the rescaling words is a distinct type.
    const Id rescaling = ctx.TypeLaidOutArray(Id{9}, 4, 4);
    const Id shared = ctx.TypeLaidOutArray(Id{9}, 4, 4);
    assert(rescaling.value == shared.value);
    assert(shared.value != ctx.TypeArray(Id{9}, ctx.ConstU32(4)).value);
    std::puts("NS2_SPIRV_LAID_OUT_ARRAY_HOST_PASS");
    return 0;
}
} // namespace Shader::Backend::SPIRV
int main() { return Shader::Backend::SPIRV::run_tests(); }
'''.replace("__BODY__", laid_body)
compile_and_run("laid-out-array", laid_fixture)

# --- Eglantine #1281: wide storage fallback computes the word index once ----
memory_path = SHADER / "backend/spirv/emit_spirv_memory.cpp"
memory = memory_path.read_text()
storage_index = "Id StorageIndex(EmitContext& ctx, const IR::Value& offset, size_t element_size,\n" + section(
    memory, "Id StorageIndex(EmitContext& ctx, const IR::Value& offset, size_t element_size,\n",
    "\nId StoragePointer(", "StorageIndex")
def function(text: str, signature: str, label: str) -> str:
    assert text.count(signature) == 1, (label, text.count(signature))
    start = text.index(signature)
    return text[start:text.index("\n}\n", start) + 3]


wide_impl = "\n".join(function(memory, signature, signature) for signature in (
    "static bool VectorViewIsExact(EmitContext& ctx, const IR::Value& offset, u32 size) {",
    "static Id LoadStorage32At(EmitContext& ctx, const IR::Value& binding, Id word_index) {",
    "static void WriteStorage32At(EmitContext& ctx, const IR::Value& binding, Id word_index, Id value) {",
    "Id EmitLoadStorage64(EmitContext& ctx, const IR::Value& binding, const IR::Value& offset) {",
    "Id EmitLoadStorage128(EmitContext& ctx, const IR::Value& binding, const IR::Value& offset) {",
    "void EmitWriteStorage64(EmitContext& ctx, const IR::Value& binding, const IR::Value& offset,\n                        Id value) {",
    "void EmitWriteStorage128(EmitContext& ctx, const IR::Value& binding, const IR::Value& offset,\n                         Id value) {",
))
assert "static Id LoadStorage32At" in wide_impl and "static void WriteStorage32At" in wide_impl
assert wide_impl.count("const Id base{StorageIndex(ctx, offset, sizeof(u32))};") == 4
assert wide_impl.count("else if (offset.IsImmediate())") == 4
wide_fixture = r'''
#include <algorithm>
#include <array>
#include <bit>
#include <cassert>
#include <cstddef>
#include <cstdint>
#include <cstdio>
#include <exception>
#include <map>
#include <string>
#include <vector>
using u32 = std::uint32_t;
namespace spv {
enum class SelectionControlMask { MaskNone };
} // namespace spv
struct NotImplementedException : std::exception {
    template <typename... Args> explicit NotImplementedException(Args&&...) {}
    const char* what() const noexcept override { return "not implemented"; }
};
namespace Shader::IR {
struct Value {
    bool immediate{};
    u32 imm{};
    bool IsImmediate() const { return immediate; }
    u32 U32() const { return imm; }
};
} // namespace Shader::IR
namespace Shader::Backend::SPIRV {
struct Id { u32 value{}; };
struct Profile { bool support_descriptor_aliasing{}; u32 min_ssbo_alignment{}; };
struct StorageTypeDefinition { Id array; Id element; };
struct StorageTypeDefinitions {
    StorageTypeDefinition U8, S8, U16, S16, U32, U64, F32, U32x2, U32x4;
};
struct StorageDefinitions {
    Id U8, S8, U16, S16, U32, F32, U64, U32x2, U32x4;
};
struct EmitContext {
    Profile profile;
    StorageTypeDefinitions storage_types;
    std::array<StorageDefinitions, 8> ssbos{};
    Id u32_zero_value{};
    u32 next_id{1};
    std::map<std::string, int> counts;
    std::vector<u32> scalar_load_offsets;
    std::vector<u32> scalar_store_offsets;
    struct Vec { Id operator[](std::size_t i) const { return Id{static_cast<u32>(i + 1)}; } };
    Vec U32;
    Id NewId() { return Id{next_id++}; }
    Id Const(u32) { return NewId(); }
    Id Def(const IR::Value&) { return NewId(); }
    Id OpShiftRightLogical(Id, Id, Id) { ++counts["shift"]; return NewId(); }
    Id OpIAdd(Id, Id, Id) { ++counts["iadd"]; return NewId(); }
    Id OpAccessChain(Id, Id, Id, Id) { ++counts["access"]; return NewId(); }
    Id OpLoad(Id, Id) { ++counts["load"]; return NewId(); }
    void OpStore(Id, Id) { ++counts["store"]; }
    template <typename... Args>     Id OpCompositeConstruct(Id, const Args&...) {
        ++counts["construct"]; return NewId();
    }
    Id OpCompositeExtract(Id, Id, u32) { ++counts["extract"]; return NewId(); }
    Id OpLabel() { return NewId(); }
    void OpSelectionMerge(Id, spv::SelectionControlMask) {}
    void OpBranchConditional(Id, Id, Id) {}
    void OpBranchConditional(Id, Id, Id, Id) {}
    void OpBranch(Id) {}
    void AddLabel(Id) {}
    Id ConstantNull(Id) { return NewId(); }
    Id OpPhi(Id, Id, Id, Id, Id) { return NewId(); }
};
// Native Compute live-CBUF guards stay inactive in this wide-index fixture.
bool NativeComputeStorageGuardActive(EmitContext&) { return false; }
Id NativeStorageIndexFits(EmitContext&, const IR::Value&, Id, u32) { return Id{}; }
Id NativeStorageAccessIndex(EmitContext&, const IR::Value&, u32, u32) { return Id{}; }
Id LoadStorage(EmitContext& ctx, const IR::Value&, const IR::Value&, Id, const StorageTypeDefinition&,
               std::size_t, Id StorageDefinitions::*, u32 = 0) {
    ++ctx.counts["vector_load"]; return ctx.NewId();
}
Id LoadStorage32(EmitContext& ctx, const IR::Value&, const IR::Value&, u32 index_offset = 0) {
    ++ctx.counts["scalar_load"]; ctx.scalar_load_offsets.push_back(index_offset);
    return ctx.NewId();
}
void WriteStorage(EmitContext& ctx, const IR::Value&, const IR::Value&, Id, const StorageTypeDefinition&,
                  std::size_t, Id StorageDefinitions::*, u32 = 0) {
    ++ctx.counts["vector_store"];
}
void WriteStorage32(EmitContext& ctx, const IR::Value&, const IR::Value&, Id, u32 index_offset = 0) {
    ++ctx.counts["scalar_store"]; ctx.scalar_store_offsets.push_back(index_offset);
}
__INDEX__
__WIDE__
int run_tests() {
    const IR::Value binding{true, 0};
    const IR::Value dynamic_offset{false, 64};
    const IR::Value immediate_offset{true, 4};
    auto fresh = [] {
        EmitContext ctx;
        ctx.profile.support_descriptor_aliasing = true;
        ctx.profile.min_ssbo_alignment = 4;
        return ctx;
    };
    {
        EmitContext ctx = fresh();
        (void)EmitLoadStorage64(ctx, binding, dynamic_offset);
        assert(ctx.counts["shift"] == 1 && ctx.counts["iadd"] == 1);
        assert(ctx.counts["load"] == 2 && ctx.counts["access"] == 2);
        assert(ctx.counts["construct"] == 1 && ctx.counts["scalar_load"] == 0);
    }
    {
        EmitContext ctx = fresh();
        (void)EmitLoadStorage128(ctx, binding, dynamic_offset);
        assert(ctx.counts["shift"] == 1 && ctx.counts["iadd"] == 3);
        assert(ctx.counts["load"] == 4 && ctx.counts["access"] == 4);
        assert(ctx.counts["construct"] == 1 && ctx.counts["scalar_load"] == 0);
    }
    {
        EmitContext ctx = fresh();
        EmitWriteStorage64(ctx, binding, dynamic_offset, Id{99});
        assert(ctx.counts["shift"] == 1 && ctx.counts["iadd"] == 1);
        assert(ctx.counts["extract"] == 2 && ctx.counts["store"] == 2);
        assert(ctx.counts["scalar_store"] == 0);
    }
    {
        EmitContext ctx = fresh();
        EmitWriteStorage128(ctx, binding, dynamic_offset, Id{99});
        assert(ctx.counts["shift"] == 1 && ctx.counts["iadd"] == 3);
        assert(ctx.counts["extract"] == 4 && ctx.counts["store"] == 4);
        assert(ctx.counts["scalar_store"] == 0);
    }
    {
        EmitContext ctx = fresh();
        (void)EmitLoadStorage64(ctx, binding, immediate_offset);
        assert(ctx.counts["scalar_load"] == 2 && ctx.counts["shift"] == 0);
        assert(ctx.counts["iadd"] == 0 && ctx.counts["vector_load"] == 0);
        std::sort(ctx.scalar_load_offsets.begin(), ctx.scalar_load_offsets.end());
        assert((ctx.scalar_load_offsets == std::vector<u32>{0, 1}));
    }
    {
        EmitContext ctx = fresh();
        EmitWriteStorage128(ctx, binding, immediate_offset, Id{99});
        assert(ctx.counts["scalar_store"] == 4 && ctx.counts["shift"] == 0);
        assert((ctx.scalar_store_offsets == std::vector<u32>{0, 1, 2, 3}));
    }
    {
        EmitContext ctx = fresh();
        ctx.profile.min_ssbo_alignment = 8;
        (void)EmitLoadStorage64(ctx, binding, dynamic_offset);
        assert(ctx.counts["vector_load"] == 1 && ctx.counts["shift"] == 0);
        assert(ctx.counts["load"] == 0);
    }
    {
        EmitContext ctx = fresh();
        ctx.profile.min_ssbo_alignment = 16;
        (void)EmitWriteStorage128(ctx, binding, dynamic_offset, Id{99});
        assert(ctx.counts["vector_store"] == 1 && ctx.counts["shift"] == 0);
        assert(ctx.counts["store"] == 0);
    }
    {
        EmitContext ctx = fresh();
        ctx.profile.support_descriptor_aliasing = false;
        ctx.profile.min_ssbo_alignment = 16;
        (void)EmitLoadStorage64(ctx, binding, dynamic_offset);
        assert(ctx.counts["shift"] == 1 && ctx.counts["iadd"] == 1);
        assert(ctx.counts["vector_load"] == 0);
    }
    std::puts("NS2_WIDE_STORAGE_INDEX_HOST_PASS");
    return 0;
}
} // namespace Shader::Backend::SPIRV
int main() { return Shader::Backend::SPIRV::run_tests(); }
'''.replace("__INDEX__", storage_index).replace("__WIDE__", wide_impl)
compile_and_run("wide-storage", wide_fixture)

# --- Eglantine 12ae05c373: native Task/Mesh guest lane uses LocalInvocationId.x ---
warp_path = SHADER / "backend/spirv/emit_spirv_warp.cpp"
warp = warp_path.read_text()
assert ("    if (info.uses_local_invocation_id ||\n"
        "        ((stage == Stage::Task || stage == Stage::Mesh) && "
        "info.uses_subgroup_invocation_id)) {\n"
        "        local_invocation_id = DefineInput(*this, U32[3], false, "
        "spv::BuiltIn::LocalInvocationId);\n"
        "    }\n") in context
assert "Id mesh_cull_primitive{};" in header
mesh_source = (SHADER / "backend/spirv/emit_spirv_mesh.cpp").read_text()
assert "ctx.OpStore(ctx.OpAccessChain(output_bool, ctx.mesh_cull_primitive, primitive)," in mesh_source
assert "out_of_bounds);" in mesh_source
assert "ctx.OpSelect(ctx.U32[1], out_of_bounds, ctx.u32_zero_value, indices[element]);" in mesh_source
stage_helpers = "\n".join(function(warp, signature, signature) for signature in (
    "bool StageSupportsSubgroups(EmitContext& ctx) {",
    "Id GetThreadId(EmitContext& ctx) {",
    "Id GuestLane(EmitContext& ctx, Id index) {",
    "Id EmitLaneId(EmitContext& ctx) {",
))
assert "Sirit::ValidId(ctx.local_invocation_id)" in stage_helpers
assert stage_helpers.count("GuestLane(ctx,") == 2
mesh_lane_fixture = r'''
#include <cassert>
#include <cstdint>
#include <cstdio>
using u32 = std::uint32_t;
namespace Shader::Backend::SPIRV {
struct Id { u32 value{}; };
enum class Stage { Vertex, Fragment, Compute, Task, Mesh };
struct Profile {
    bool warp_size_potentially_larger_than_guest{};
    bool support_subgroup_stage{};
    bool SupportsSubgroupStage(Stage) const { return support_subgroup_stage; }
};
namespace Sirit {
inline bool ValidId(const Id& id) { return id.value != 0; }
}
struct EmitContext {
    Stage stage{};
    Profile profile{};
    Id input_u32{1};
    Id local_invocation_id{};
    Id subgroup_local_invocation_id{2};
    Id u32_zero_value{0};
    Id U32[4]{};
    u32 local_x{};
    u32 subgroup_lane{};
    int loads{};
    int accesses{};
    int ands{};
    int local_loads{};
    int subgroup_loads{};
    Id OpAccessChain(Id pointer_type, Id base, Id index) {
        assert(pointer_type.value == input_u32.value);
        assert(base.value == local_invocation_id.value);
        assert(index.value == u32_zero_value.value);
        ++accesses;
        return Id{0x100};
    }
    Id OpLoad(Id result_type, Id pointer) {
        assert(result_type.value == U32[1].value);
        ++loads;
        if (pointer.value == 0x100) {
            ++local_loads;
            return Id{local_x};
        }
        assert(pointer.value == subgroup_local_invocation_id.value);
        ++subgroup_loads;
        return Id{subgroup_lane};
    }
    Id OpBitwiseAnd(Id result_type, Id lhs, Id rhs) {
        assert(result_type.value == U32[1].value);
        ++ands;
        return Id{lhs.value & rhs.value};
    }
    Id Const(u32 value) const { return Id{value}; }
};
__HELPERS__
} // namespace Shader::Backend::SPIRV
int main() {
    using namespace Shader::Backend::SPIRV;
    {
        EmitContext ctx;
        ctx.stage = Stage::Mesh;
        ctx.profile.support_subgroup_stage = true;
        ctx.local_invocation_id = Id{9};
        ctx.local_x = 70;
        ctx.subgroup_lane = 7;
        const Id lane = EmitLaneId(ctx);
        assert(lane.value == (70U & 31U));
        assert(ctx.accesses == 1 && ctx.local_loads == 1 && ctx.loads == 1);
        assert(ctx.subgroup_loads == 0 && ctx.ands == 1);
    }
    {
        EmitContext ctx;
        ctx.stage = Stage::Task;
        ctx.profile.support_subgroup_stage = true;
        ctx.local_invocation_id = Id{9};
        ctx.local_x = 0x25;
        ctx.subgroup_lane = 7;
        const Id lane = EmitLaneId(ctx);
        assert(lane.value == (0x25U & 31U));
        assert(ctx.local_loads == 1 && ctx.subgroup_loads == 0 && ctx.ands == 1);
    }
    {
        EmitContext ctx;
        ctx.stage = Stage::Mesh;
        ctx.profile.support_subgroup_stage = true;
        ctx.local_invocation_id = Id{};
        ctx.local_x = 70;
        ctx.subgroup_lane = 7;
        const Id lane = EmitLaneId(ctx);
        assert(lane.value == 7);
        assert(ctx.local_loads == 0 && ctx.subgroup_loads == 1 && ctx.accesses == 0);
        assert(ctx.ands == 0);
    }
    {
        EmitContext ctx;
        ctx.stage = Stage::Mesh;
        ctx.profile.support_subgroup_stage = false;
        ctx.local_invocation_id = Id{9};
        ctx.local_x = 70;
        ctx.subgroup_lane = 7;
        const Id lane = EmitLaneId(ctx);
        assert(lane.value == 0);
        assert(ctx.local_loads == 0 && ctx.subgroup_loads == 0 && ctx.accesses == 0);
    }
    {
        EmitContext ctx;
        ctx.stage = Stage::Compute;
        ctx.profile.support_subgroup_stage = true;
        ctx.local_invocation_id = Id{9};
        ctx.local_x = 70;
        ctx.subgroup_lane = 0x45;
        ctx.profile.warp_size_potentially_larger_than_guest = true;
        const Id lane = EmitLaneId(ctx);
        assert(lane.value == (0x45U & 31U));
        assert(ctx.local_loads == 0 && ctx.subgroup_loads == 1 && ctx.ands == 1);
    }
    {
        EmitContext ctx;
        ctx.stage = Stage::Fragment;
        ctx.profile.support_subgroup_stage = true;
        ctx.profile.warp_size_potentially_larger_than_guest = false;
        ctx.subgroup_lane = 0x45;
        const Id lane = EmitLaneId(ctx);
        assert(lane.value == 0x45U);
        assert(ctx.subgroup_loads == 1 && ctx.ands == 0);
    }
    std::puts("NS2_MESH_SUBGROUP_LANE_HOST_PASS");
    return 0;
}
'''.replace("__HELPERS__", stage_helpers)
compile_and_run("mesh-subgroup-lane", mesh_lane_fixture)

# --- Eglantine #1281 patch 02: release compute translation IR before build ---
object_pool_path = SHADER / "object_pool.h"
object_pool_source = object_pool_path.read_text()
assert "void Free() {" in object_pool_source
assert "std::destroy_at(&storage[index].object);" in object_pool_source
assert "std::destroy_n(storage.get(), used_objects);" not in object_pool_source
free_body = section(object_pool_source, "void Free() {\n", "\n    }\n", "ObjectPool::Free")
assert free_body.index("chunks.clear();") < free_body.index("chunks.shrink_to_fit();")
assert free_body.index("chunks.shrink_to_fit();") < free_body.index(
    "node = &chunks.emplace_back(new_chunk_size);")
pool_fixture = r'''
#include <cassert>
#include <cstdio>
#include <vector>
#include "__HEADER__"
struct Counted {
    static inline int live = 0;
    explicit Counted(int value_) : value{value_} { ++live; }
    ~Counted() { --live; }
    int value;
};
int main() {
    Counted::live = 0;
    {
        Shader::ObjectPool<Counted> pool{4};
        for (int index = 0; index < 10; ++index) {
            assert(pool.Create(index)->value == index);
        }
        assert(Counted::live == 10);
        pool.Free();
        assert(Counted::live == 0);
        Counted* first = pool.Create(100);
        for (int index = 0; index < 8; ++index) {
            (void)pool.Create(index);
        }
        assert(first->value == 100);
        assert(Counted::live == 9);
        pool.ReleaseContents();
        assert(Counted::live == 0);
        (void)pool.Create(7);
        assert(Counted::live == 1);
        pool.Free();
        assert(Counted::live == 0);
    }
    assert(Counted::live == 0);
    std::puts("NS2_OBJECT_POOL_FREE_HOST_PASS");
    return 0;
}
'''.replace("__HEADER__", object_pool_path.as_posix())
compile_and_run("object-pool", pool_fixture)

vk_cache_path = SRC / "video_core/renderer_vulkan/vk_pipeline_cache.cpp"
vk_cache = vk_cache_path.read_text()
create_sig = ("std::unique_ptr<ComputePipeline> PipelineCache::CreateComputePipeline(\n"
              "    ShaderPools& pools,")
assert vk_cache.count(create_sig) == 1
create_start = vk_cache.index(create_sig)
create_stop = vk_cache.index("\n} catch (const Shader::Exception& exception) {", create_start)
create_fn = vk_cache[create_start:create_stop]
for required in (
    "std::vector<u32> code{EmitSPIRV(profile, program)};",
    "Common::ThreadWorker* const thread_worker{build_in_parallel ? &workers : nullptr};",
    "const Shader::Info info{std::move(program.info)};",
    "build_in_parallel ? &workers : nullptr",
):
    assert create_fn.count(required) == 1, required
assert "const std::vector<u32> code{" not in create_fn
release = section(create_fn, "if (!thread_worker) {\n", "\n    }\n", "compute release")
for required in (
    "program = {};",
    "code = std::vector<u32>{};",
    "pools.flow_block.Free();",
    "pools.block.Free();",
    "pools.inst.Free();",
):
    assert release.count(required) == 1, required
    assert create_fn.count(required) == 1, required
assert create_fn.index("const Shader::Info info{std::move(program.info)};") < create_fn.index(
    "if (!thread_worker)")
assert create_fn.index("pools.inst.Free();") < create_fn.index(
    "return std::make_unique<ComputePipeline>(")
return_call = create_fn[create_fn.index("return std::make_unique<ComputePipeline>("):]
assert "&shader_notify, info, std::move(spv_module)" in return_call
assert "program.info" not in return_call

# PS5 native compiles vk_pipeline_cache_cost.cpp instead of vk_pipeline_cache.cpp.
# It must keep the same synchronous compute IR/ObjectPool release contract.
cost_cache_path = SRC / "video_core/renderer_vulkan/vk_pipeline_cache_cost.cpp"
cost_cache = cost_cache_path.read_text()
assert cost_cache.count(create_sig) == 1
cost_start = cost_cache.index(create_sig)
cost_stop = cost_cache.index("\n} catch (const Shader::Exception& exception) {", cost_start)
cost_fn = cost_cache[cost_start:cost_stop]
for required in (
    "std::vector<u32> code{([&] {",
    "Common::ThreadWorker* const thread_worker{build_in_parallel ? &workers : nullptr};",
    "const Shader::Info info{std::move(program.info)};",
):
    assert cost_fn.count(required) == 1, required
assert "const std::vector<u32> code{" not in cost_fn
cost_release = section(cost_fn, "if (!thread_worker) {\n", "\n    }\n", "native compute release")
for required in (
    "program = {};",
    "code = std::vector<u32>{};",
    "pools.flow_block.Free();",
    "pools.block.Free();",
    "pools.inst.Free();",
):
    assert cost_release.count(required) == 1, required
    assert cost_fn.count(required) == 1, required
assert cost_fn.index("const Shader::Info info{std::move(program.info)};") < cost_fn.index(
    "if (!thread_worker)")
ps5_marker = cost_fn.index("#ifdef PS5_NATIVE", cost_fn.index("pools.inst.Free();"))
assert cost_fn.index("pools.inst.Free();") < ps5_marker
ps5_branch = cost_fn[ps5_marker:cost_fn.index("#else", ps5_marker)]
desktop_branch = cost_fn[cost_fn.index("#else", ps5_marker):cost_fn.index("#endif", ps5_marker)]
for branch in (ps5_branch, desktop_branch):
    assert "&shader_notify, info, std::move(spv_module)" in branch
    assert "program.info" not in branch
assert "result->SetDiagnosticCacheKeyHash(key.Hash());" in ps5_branch

# --- Eglantine #1280 patch 09: EAGAIN polls return without logging ----------
network_path = SRC / "core/internal_network/network.cpp"
network = network_path.read_text()
network_fn = function(
    network, "Errno GetAndLogLastError(CallType call_type = CallType::Other) {",
    "GetAndLogLastError")
assert "if (err == Errno::AGAIN) {\n        return err;\n    }" in network_fn
assert "if (err == Errno::TIMEDOUT || err == Errno::INPROGRESS) {" in network_fn
assert "Errno::AGAIN ||" not in network_fn
assert network_fn.index("if (err == Errno::AGAIN)") < network_fn.index("LOG_DEBUG")
assert network_fn.index("LOG_DEBUG") < network_fn.index("LOG_ERROR")
network_fixture = r'''
#include <cassert>
#include <cerrno>
#include <cstdio>
enum class CallType { Send, Other };
enum class Errno { AGAIN, TIMEDOUT, INPROGRESS, OTHER };
struct Common {
    static const char* NativeErrorToString(int) { return "error"; }
};
int debug_logs = 0;
int error_logs = 0;
#define LOG_DEBUG(...) (++debug_logs)
#define LOG_ERROR(...) (++error_logs)
Errno TranslateNativeError(int e, CallType) {
    if (e == EAGAIN) return Errno::AGAIN;
    if (e == ETIMEDOUT) return Errno::TIMEDOUT;
    if (e == EINPROGRESS) return Errno::INPROGRESS;
    return Errno::OTHER;
}
__FUNCTION__
int main() {
    auto check = [](int native, Errno expected, int debug, int error) {
        errno = native;
        assert(GetAndLogLastError() == expected);
        assert(debug_logs == debug && error_logs == error);
    };
    check(EAGAIN, Errno::AGAIN, 0, 0);
    check(ETIMEDOUT, Errno::TIMEDOUT, 1, 0);
    check(EINPROGRESS, Errno::INPROGRESS, 2, 0);
    check(EINVAL, Errno::OTHER, 2, 1);
    std::puts("NS2_NETWORK_EAGAIN_HOST_PASS");
    return 0;
}
'''.replace("__FUNCTION__", network_fn)
compile_and_run("network-eagain", network_fixture)

# --- Eglantine #1282 patch 10: query flush reuse and scheduled resets -------
for query_label, query_name in (("portable", "vk_query_cache.cpp"),
                                ("native", "vulkan_query_cache.cpp")):
    query_path = SRC / "video_core/renderer_vulkan" / query_name
    query = query_path.read_text()
    bank_start = query.index("class SamplesQueryBank")
    streamer_start = query.index("class SamplesStreamer", bank_start)
    streamer_stop = query.index("class TFBQueryBank", streamer_start)
    sample_bank = query[bank_start:streamer_start]
    samples_streamer = query[streamer_start:streamer_stop]
    reset = section(sample_bank, "    void Reset() override {\n", "\n    void AddReference",
                    f"{query_label} query reset")
    assert ("        if (device.IsHostQueryResetSupported()) {\n"
            "            scheduler.Record([dev = &device.GetLogical(), pool = *query_pool](vk::CommandBuffer) {\n"
            "                dev->ResetQueryPool(pool, 0, BANK_SIZE);\n"
            "            });\n"
            "        } else {") in reset
    assert "dev.ResetQueryPool(*query_pool, 0, BANK_SIZE);" not in reset
    assert "scheduler.RequestOutsideRenderPassOperationContext();" in reset
    push = section(samples_streamer, "    void PushUnsyncedQueries() override {\n",
                   "\n    void PopUnsyncedQueries", f"{query_label} query push")
    assert "pending_flush_sets.emplace_back(std::move(pending_flush_queries));" in push
    assert ("            if (!spare_flush_queries.empty()) {\n"
            "                pending_flush_queries = std::move(spare_flush_queries.back());\n"
            "                spare_flush_queries.pop_back();\n"
            "            } else {\n"
            "                pending_flush_queries = {};\n"
            "            }") in push
    pop = section(samples_streamer, "    void PopUnsyncedQueries() override {\n",
                  "\n\nprivate:", f"{query_label} query pop")
    assert pop.count("            query->flags |= VideoCommon::QueryFlagBits::IsFinalValueSynced;") == 1
    assert pop.count("        current_flush_queries.clear();") == 1
    after_clear = pop[pop.index("        current_flush_queries.clear();"):]
    assert after_clear.index("std::scoped_lock lk(flush_guard);") < after_clear.index(
        "spare_flush_queries.push_back")
    assert ("        if (spare_flush_queries.size() < MaxSpareFlushQueries) {\n"
            "            spare_flush_queries.push_back(std::move(current_flush_queries));\n"
            "        }") in after_clear
    assert query.count("    static constexpr size_t MaxSpareFlushQueries = 16;\n") == 1
    assert query.count("    std::vector<std::vector<size_t>> spare_flush_queries;\n") == 1

native_query_path = SRC / "video_core/renderer_vulkan/vulkan_query_cache.cpp"
native_query = native_query_path.read_text()
native_bank_start = native_query.index("class SamplesQueryBank")
native_streamer_start = native_query.index("class SamplesStreamer", native_bank_start)
native_streamer_stop = native_query.index("class TFBQueryBank", native_streamer_start)
native_bank = native_query[native_bank_start:native_streamer_start]
native_streamer = native_query[native_streamer_start:native_streamer_stop]
reset_start = native_bank.index("    void Reset() override {")
reset_stop = native_bank.index("\n    void AddReference", reset_start)
reset_method = native_bank[reset_start:reset_stop]
assert reset_method.count(" override") == 1
reset_method = reset_method.replace(" override", "")
push_start = native_streamer.index("    void PushUnsyncedQueries() override {")
pop_start = native_streamer.index("    void PopUnsyncedQueries() override {", push_start)
pop_stop = native_streamer.index("\n\nprivate:", pop_start)
query_methods = native_streamer[push_start:pop_stop]
assert query_methods.count(" override") == 2
query_methods = query_methods.replace(" override", "")
query_reset_fixture = r'''
#include <array>
#include <cassert>
#include <cstddef>
#include <cstdint>
#include <cstdio>
using size_t = std::size_t;
using u64 = std::uint64_t;
using VkQueryPool = std::uint64_t;
#define ASSERT(x) assert(x)
int base_resets = 0;
int scheduled_device_resets = 0;
int unscheduled_device_resets = 0;
int command_resets = 0;
bool recording = false;
VkQueryPool last_pool = 0;
size_t last_start = 999;
size_t last_count = 0;
namespace vk {
struct CommandBuffer {
    void ResetQueryPool(VkQueryPool pool, size_t start, size_t count) const {
        ++command_resets;
        last_pool = pool; last_start = start; last_count = count;
    }
};
}
namespace VideoCommon {
struct BankBase {
    size_t references = 0;
    void Reset() { ++base_resets; }
};
}
struct LogicalDevice {
    void ResetQueryPool(VkQueryPool pool, size_t start, size_t count) const {
        if (recording) { ++scheduled_device_resets; } else { ++unscheduled_device_resets; }
        last_pool = pool; last_start = start; last_count = count;
    }
};
struct Device {
    bool host_reset = true;
    LogicalDevice logical;
    bool IsHostQueryResetSupported() const { return host_reset; }
    const LogicalDevice& GetLogical() const { return logical; }
};
struct Scheduler {
    int records = 0;
    int outside_requests = 0;
    template <typename Func> void Record(Func&& func) {
        ++records;
        recording = true;
        func(vk::CommandBuffer{});
        recording = false;
    }
    void RequestOutsideRenderPassOperationContext() { ++outside_requests; }
};
struct QueryPoolHandle {
    VkQueryPool handle = 9001;
    VkQueryPool operator*() const { return handle; }
};
class SamplesQueryBank : public VideoCommon::BankBase {
public:
    static constexpr size_t BANK_SIZE = 256;
    explicit SamplesQueryBank(const Device& device_, Scheduler& scheduler_)
        : device{device_}, scheduler{scheduler_} {}
    const Device& device;
    Scheduler& scheduler;
    QueryPoolHandle query_pool;
    std::array<u64, BANK_SIZE> host_results{};
    size_t next_bank = 5;
__RESET_METHOD__
};
int main() {
    Device device;
    Scheduler scheduler;
    SamplesQueryBank bank{device, scheduler};
    bank.host_results.fill(9ULL);
    bank.Reset();
    assert(base_resets == 1);
    assert(scheduler.records == 1 && scheduler.outside_requests == 0);
    assert(scheduled_device_resets == 1 && unscheduled_device_resets == 0);
    assert(command_resets == 0);
    assert(last_pool == 9001 && last_start == 0 && last_count == 256);
    assert(bank.next_bank == 0 && bank.host_results[0] == 0);
    device.host_reset = false;
    scheduled_device_resets = command_resets = 0;
    scheduler.records = scheduler.outside_requests = 0;
    last_pool = 0; last_start = 999; last_count = 0;
    bank.next_bank = 7;
    bank.Reset();
    assert(base_resets == 2);
    assert(scheduler.records == 1 && scheduler.outside_requests == 1);
    assert(scheduled_device_resets == 0 && unscheduled_device_resets == 0);
    assert(command_resets == 1);
    assert(last_pool == 9001 && last_start == 0 && last_count == 256);
    assert(bank.next_bank == 0);
    std::puts("NS2_QUERY_BANK_RESET_HOST_PASS");
    return 0;
}
'''.replace("__RESET_METHOD__", reset_method)
compile_and_run("query-bank-reset", query_reset_fixture)
query_flush_fixture = r'''
#include <array>
#include <cassert>
#include <cstddef>
#include <cstdint>
#include <cstdio>
#include <deque>
#include <mutex>
#include <utility>
#include <vector>
using size_t = std::size_t;
using u64 = std::uint64_t;
namespace VideoCommon {
enum QueryFlagBits : unsigned { IsFinalValueSynced = 1 };
struct HostQueryBase {
    size_t size_slots = 2;
    size_t start_bank_id = 0;
    size_t size_banks = 1;
    size_t start_slot = 0;
    u64 value = 0;
    unsigned flags = 0;
};
}
struct SamplesQueryBank {
    std::array<u64, 2> results{3, 4};
    void Sync(size_t, size_t) {}
    const std::array<u64, 2>& GetResults() const { return results; }
};
struct Bank { void Close() {} };
struct Streamer {
    Bank* current_bank = nullptr;
    SamplesQueryBank bank{};
    std::vector<VideoCommon::HostQueryBase> queries;
    int pauses = 0;
    void PauseCounter() { ++pauses; }
    VideoCommon::HostQueryBase* GetQuery(size_t index) { return &queries.at(index); }
    template <bool Flush, typename Func>
    void ApplyBanksWideOp(const std::vector<size_t>& list, Func&& func) {
        (void)Flush;
        for (const size_t index : list) {
            func(&bank, queries.at(index).start_slot, queries.at(index).size_slots);
        }
    }
    template <typename Func>
    void ApplyBankOp(const VideoCommon::HostQueryBase* query, Func&& func) {
        func(&bank, query->start_slot, query->size_slots);
    }
__QUERY_METHODS__
    std::vector<size_t> pending_flush_queries;
    std::deque<std::vector<size_t>> pending_flush_sets;
    static constexpr size_t MaxSpareFlushQueries = 16;
    std::vector<std::vector<size_t>> spare_flush_queries;
    std::mutex flush_guard;
};
int main() {
    Streamer s;
    Bank bank;
    s.current_bank = &bank;
    s.queries.resize(64);
    s.pending_flush_queries = {0, 1};
    s.pending_flush_queries.reserve(64);
    const size_t* first_data = s.pending_flush_queries.data();
    const size_t first_capacity = s.pending_flush_queries.capacity();
    s.PushUnsyncedQueries();
    assert(s.pending_flush_queries.empty());
    assert(s.pending_flush_sets.size() == 1);
    assert(s.pending_flush_sets.front().data() == first_data);
    assert(s.pending_flush_sets.front().size() == 2);
    s.PopUnsyncedQueries();
    assert(s.pending_flush_sets.empty());
    assert(s.spare_flush_queries.size() == 1);
    assert(s.spare_flush_queries.back().empty());
    assert(s.spare_flush_queries.back().data() == first_data);
    assert(s.spare_flush_queries.back().capacity() == first_capacity);
    assert(s.queries[0].value == 7 && s.queries[1].value == 7);
    assert(s.queries[0].flags == VideoCommon::IsFinalValueSynced);
    assert(s.queries[1].flags == VideoCommon::IsFinalValueSynced);
    s.pending_flush_queries = {2, 3};
    s.PushUnsyncedQueries();
    assert(s.pending_flush_queries.empty());
    assert(s.pending_flush_queries.data() == first_data);
    assert(s.pending_flush_queries.capacity() == first_capacity);
    s.PopUnsyncedQueries();
    assert(s.queries[2].value == 7 && s.queries[3].value == 7);
    s.spare_flush_queries.clear();
    for (size_t i = 4; i < 28; ++i) {
        s.pending_flush_queries.push_back(i);
        s.PushUnsyncedQueries();
    }
    assert(s.pending_flush_sets.size() == 24);
    for (int i = 0; i < 24; ++i) {
        s.PopUnsyncedQueries();
    }
    assert(s.pending_flush_sets.empty());
    assert(s.spare_flush_queries.size() == 16);
    for (const auto& spare : s.spare_flush_queries) {
        assert(spare.empty());
    }
    for (size_t i = 4; i < 28; ++i) {
        assert(s.queries[i].value == 7);
        assert(s.queries[i].flags == VideoCommon::IsFinalValueSynced);
    }
    assert(s.pauses == 26);
    std::puts("NS2_QUERY_FLUSH_REUSE_HOST_PASS");
    return 0;
}
'''.replace("__QUERY_METHODS__", query_methods)
compile_and_run("query-flush-reuse", query_flush_fixture)

# --- Lichii pr3656: host timer one-shot rearm suppresses its own wake ---
timing_path = SRC / "core/core_timing.cpp"
timing = timing_path.read_text()
assert timing.count("thread_local const CoreTiming* host_timer{};") == 1
assert timing.count("thread_local const EventType* firing_one_shot{};") == 1
assert timing.count("const FiringOneShotScope firing{event_type.get()};") == 1
assert timing.count(
    "if (host_timer != this || !event_type || firing_one_shot != event_type.get()) {") == 1
assert timing.index("host_timer = this;") < timing.index("on_thread_init();")
scope_start = timing.index("struct FiringOneShotScope {")
scope_stop = timing.index("};", scope_start) + 2
firing_scope = timing[scope_start:scope_stop]
assert "firing_one_shot = event_type_;" in firing_scope
assert "firing_one_shot = previous;" in firing_scope
advance_start = timing.index("std::optional<s64> CoreTiming::Advance() {")
advance_one_shot = timing.index("const FiringOneShotScope firing{event_type.get()};", advance_start)
advance_callback = timing.index("event_type->callback(", advance_one_shot)
assert advance_one_shot < advance_callback < timing.index("basic_lock.lock();", advance_one_shot)
schedule_start = timing.index("void CoreTiming::ScheduleEvent(")
schedule_stop = timing.index("void CoreTiming::ScheduleLoopingEvent(", schedule_start)
schedule_event = timing[schedule_start:schedule_stop].rstrip()
assert "if (host_timer != this || !event_type || firing_one_shot != event_type.get()) {" in schedule_event
assert schedule_event.index("if (host_timer != this") < schedule_event.index("event.Set();")
timer_fixture = r'''
#include <cassert>
#include <chrono>
#include <cstdint>
#include <cstdio>
#include <list>
#include <memory>
#include <mutex>
#include <utility>
using s64 = std::int64_t;
using u64 = std::uint64_t;
struct EventType {};
struct Event {
    s64 time;
    u64 fifo_order;
    std::weak_ptr<EventType> type;
    s64 reschedule_time;
    int handle{};
    Event(s64 time_, u64 fifo_order_, const std::shared_ptr<EventType>& type_, s64 reschedule_time_)
        : time{time_}, fifo_order{fifo_order_}, type{type_}, reschedule_time{reschedule_time_} {}
};
struct Handle {
    int id;
    Event* event;
    Event& operator*() const { return *event; }
    operator int() const { return id; }
};
struct Heap {
    using handle_type = int;
    std::list<Event> items;
    Handle emplace(Event event) {
        items.push_back(event);
        const int id = static_cast<int>(items.size());
        items.back().handle = id;
        return Handle{id, &items.back()};
    }
};
struct MockEvent {
    bool is_set{};
    unsigned sets{};
    void Set() { is_set = true; ++sets; }
    void Reset() { is_set = false; sets = 0; }
};
class CoreTiming;
thread_local const CoreTiming* host_timer{};
thread_local const EventType* firing_one_shot{};
__FIRING_SCOPE__
class CoreTiming {
public:
    using heap_t = Heap;
    Heap event_queue;
    u64 event_fifo_id{};
    std::mutex basic_lock;
    MockEvent event;
    s64 now{100};
    std::chrono::nanoseconds GetGlobalTimeNs() const { return std::chrono::nanoseconds{now}; }
    void ScheduleEvent(std::chrono::nanoseconds ns_into_future,
                       const std::shared_ptr<EventType>& event_type,
                       bool absolute_time = false);
};
__SCHEDULE__
int main() {
    CoreTiming clock;
    auto target = std::make_shared<EventType>();
    auto other = std::make_shared<EventType>();
    assert(firing_one_shot == nullptr);
    clock.ScheduleEvent(std::chrono::nanoseconds{10}, target);
    assert(clock.event.is_set && clock.event.sets == 1);
    assert(clock.event_queue.items.size() == 1);
    clock.event.Reset();
    host_timer = &clock;
    {
        const FiringOneShotScope firing{target.get()};
        assert(firing_one_shot == target.get());
        clock.ScheduleEvent(std::chrono::nanoseconds{10}, target);
        assert(!clock.event.is_set && clock.event.sets == 0);
        clock.ScheduleEvent(std::chrono::nanoseconds{10}, other);
        assert(clock.event.is_set && clock.event.sets == 1);
        clock.event.Reset();
        clock.ScheduleEvent(std::chrono::nanoseconds{10}, nullptr);
        assert(clock.event.is_set && clock.event.sets == 1);
        clock.event.Reset();
        const FiringOneShotScope nested{other.get()};
        assert(firing_one_shot == other.get());
        clock.ScheduleEvent(std::chrono::nanoseconds{10}, target);
        assert(clock.event.is_set && clock.event.sets == 1);
    }
    assert(firing_one_shot == nullptr);
    clock.event.Reset();
    clock.ScheduleEvent(std::chrono::nanoseconds{10}, target);
    assert(clock.event.is_set && clock.event.sets == 1);
    host_timer = nullptr;
    clock.event.Reset();
    {
        const FiringOneShotScope firing{target.get()};
        assert(firing_one_shot == target.get());
        clock.ScheduleEvent(std::chrono::nanoseconds{10}, target);
        assert(clock.event.is_set && clock.event.sets == 1);
    }
    assert(clock.event_queue.items.size() == 7);
    std::puts("NS2_CORE_TIMING_ONE_SHOT_HOST_PASS");
    return 0;
}
'''.replace("__FIRING_SCOPE__", firing_scope).replace("__SCHEDULE__", schedule_event)
compile_and_run("core-timing-one-shot", timer_fixture)

# --- Lichii #3583: mutable swapchain views keep one channel order ----------
vk_swap = (SRC / "video_core/renderer_vulkan/vk_swapchain.cpp").read_text()
vulkan_swap = (SRC / "video_core/renderer_vulkan/vulkan_swapchain.cpp").read_text()
helper_begin = "constexpr std::array<VkFormat, 2> SwapchainViewFormats(VkFormat format) {"
helper_end = "\n}\n\nVkSurfaceFormatKHR ChooseSwapSurfaceFormat("
assert vk_swap.count(helper_begin) == 1
helper_start = vk_swap.index(helper_begin)
swap_helper = vk_swap[helper_start:vk_swap.index(helper_end, helper_start) + 2]
for swap_text, swap_label in ((vk_swap, "vk_swapchain.cpp"),
                              (vulkan_swap, "vulkan_swapchain.cpp")):
    assert swap_helper in swap_text, swap_label
    assert swap_text.count("const auto view_formats = SwapchainViewFormats(swapchain_ci.imageFormat);") == 1, swap_label
    assert ("if (view_formats[1] != VK_FORMAT_UNDEFINED && "
            "device.IsKhrSwapchainMutableFormatEnabled() &&") in swap_text, swap_label
    assert "surface_format.colorSpace == VK_COLOR_SPACE_SRGB_NONLINEAR_KHR) {" in swap_text, swap_label
    assert "const std::array view_formats{" not in swap_text, swap_label
    assert "VK_FORMAT_B8G8R8A8_UNORM,\n        VK_FORMAT_B8G8R8A8_SRGB," not in swap_text, swap_label
vulkan_port = (ROOT / "tools/prepare-vulkan-port.py").read_text()
assert "constexpr std::array<VkFormat, 2> SwapchainViewFormats(VkFormat format)" in vulkan_port
assert ("if (view_formats[1] != VK_FORMAT_UNDEFINED && "
        "device.IsKhrSwapchainMutableFormatEnabled() &&") in vulkan_port
assert "surface_format.colorSpace == VK_COLOR_SPACE_SRGB_NONLINEAR_KHR) {" in vulkan_port
swap_fixture = r'''
#include <array>
#include <cassert>
#include <cstdio>
enum VkFormat {
    VK_FORMAT_UNDEFINED = 0,
    VK_FORMAT_R8G8B8A8_UNORM = 37,
    VK_FORMAT_R8G8B8A8_SRGB = 43,
    VK_FORMAT_B8G8R8A8_UNORM = 44,
    VK_FORMAT_B8G8R8A8_SRGB = 50,
    VK_FORMAT_A2B10G10R10_UNORM_PACK32 = 64,
};
__HELPER__
int main() {
    for (const auto pair : {std::array{VK_FORMAT_R8G8B8A8_UNORM, VK_FORMAT_R8G8B8A8_SRGB},
                            std::array{VK_FORMAT_B8G8R8A8_UNORM, VK_FORMAT_B8G8R8A8_SRGB}}) {
        const std::array reversed{pair[1], pair[0]};
        assert(SwapchainViewFormats(pair[0]) == pair);
        assert(SwapchainViewFormats(pair[1]) == reversed);
    }
    const auto other = SwapchainViewFormats(VK_FORMAT_A2B10G10R10_UNORM_PACK32);
    assert(other[0] == VK_FORMAT_A2B10G10R10_UNORM_PACK32);
    assert(other[1] == VK_FORMAT_UNDEFINED);
    std::puts("NS2_SWAPCHAIN_VIEW_FORMATS_HOST_PASS");
    return 0;
}
'''.replace("__HELPER__", swap_helper)
compile_and_run("swapchain-view-formats", swap_fixture)

# --- Eglantine #1285 patch 03: zero-initialize the IPC command buffer -------
hle_header = (SRC / "core/hle/service/hle_ipc.h").read_text()
hle_source = (SRC / "core/hle/service/hle_ipc.cpp").read_text()
assert "std::array<u32, IPC::COMMAND_BUFFER_LENGTH> cmd_buf{};" in hle_header
assert "std::array<u32, IPC::COMMAND_BUFFER_LENGTH> cmd_buf;" not in hle_header
assert "cmd_buf[0] = 0;" not in hle_source
hle_fixture = r'''
#include <array>
#include <cassert>
#include <cstdint>
#include <cstdio>
using u32 = std::uint32_t;
constexpr std::size_t CommandBufferLength = 64;
struct RequestContext {
    std::array<u32, CommandBufferLength> cmd_buf{};
};
int main() {
    RequestContext context;
    for (u32 word : context.cmd_buf) {
        assert(word == 0);
    }
    std::puts("NS2_IPC_CMD_BUF_ZERO_HOST_PASS");
    return 0;
}
'''
compile_and_run("ipc-cmd-buf-zero", hle_fixture)

# --- Eglantine #1302: size the render queue to host callback demand --------
queue_header = (SRC / "audio_core/sink/playback_queue_limit.h").read_text()
sink_header = (SRC / "audio_core/sink/sink_stream.h").read_text()
sink_source = (SRC / "audio_core/sink/sink_stream.cpp").read_text()
assert "class RenderCallbackDemand {" in queue_header
assert "static constexpr u32 HistoryCallbacks = 512;" in queue_header
assert "constexpr u32 ComputePlaybackQueueLimit(" in queue_header
assert "u64{64}" in queue_header
assert "static constexpr std::size_t SampleBufferCapacity = 0x10000;" in sink_header
assert "static constexpr u32 QueueWaitExtraBlocks = 4;" in sink_header
assert "Common::RingBuffer<s16, SampleBufferCapacity> samples_buffer;" in sink_header
assert "RenderCallbackDemand render_callback_demand;" in sink_header
assert "[[nodiscard]] u32 GetQueueLimit() const;" in sink_header
assert "if (type == StreamType::Render) {\n        render_callback_demand.Observe(num_frames);\n    }" in sink_source
assert "const u32 limit = PlaybackQueueLimit(max_queue_size, QueueWaitExtraBlocks);" in sink_source
assert "return paused || queued_buffers < limit;" in sink_source
assert "if (queued_buffers >= limit + QueueWaitExtraBlocks) {" in sink_source
queue_body = queue_header.replace('#include "common/common_types.h"\n', "").replace('#pragma once\n', "")
queue_fixture = r'''
#include <algorithm>
#include <atomic>
#include <cassert>
#include <cstddef>
#include <cstdint>
#include <cstdio>
using u32 = std::uint32_t;
using u64 = std::uint64_t;
__QUEUE_HEADER__
int main() {
    using namespace AudioCore::Sink;
    constexpr u32 TargetSampleCount = 240;
    RenderCallbackDemand demand;
    assert(demand.RequestFrames() == 0);
    demand.Observe(1024);
    assert(demand.RequestFrames() == 1024);
    for (u32 callback = 1; callback < RenderCallbackDemand::HistoryCallbacks; ++callback) {
        demand.Observe(240);
    }
    assert(demand.RequestFrames() == 1024);
    for (u32 callback = 0; callback < RenderCallbackDemand::HistoryCallbacks - 1; ++callback) {
        demand.Observe(240);
    }
    assert(demand.RequestFrames() == 1024);
    demand.Observe(240);
    assert(demand.RequestFrames() == 240);
    constexpr std::size_t RingCapacity = 0x10000;
    assert(ComputePlaybackQueueLimit(0, TargetSampleCount, 2, RingCapacity, 4, 4) == 4);
    assert(ComputePlaybackQueueLimit(240, TargetSampleCount, 2, RingCapacity, 4, 4) == 4);
    assert(ComputePlaybackQueueLimit(1024, TargetSampleCount, 2, RingCapacity, 4, 4) == 6);
    assert(ComputePlaybackQueueLimit(1920, TargetSampleCount, 2, RingCapacity, 4, 4) == 9);
    assert(ComputePlaybackQueueLimit(100000, TargetSampleCount, 2, RingCapacity, 4, 4) == 64);
    assert(ComputePlaybackQueueLimit(100000, TargetSampleCount, 6, RingCapacity, 4, 4) == 40);
    assert(ComputePlaybackQueueLimit(100000, TargetSampleCount, 6, RingCapacity, 3, 0) == 44);
    assert(ComputePlaybackQueueLimit(0, TargetSampleCount, 2, 0, 4, 4) == 0);
    assert(ComputePlaybackQueueLimit(0, 0, 2, RingCapacity, 4, 4) == 0);
    std::puts("NS2_PLAYBACK_QUEUE_LIMIT_HOST_PASS");
    return 0;
}
'''.replace("__QUEUE_HEADER__", queue_body)
compile_and_run("playback-queue-limit", queue_fixture)

# --- Eglantine #1272 and Lichii #3638: AMD GCN / Qualcomm driver fixes -------
gcn_header = (SRC / "video_core/vulkan_common/amd_legacy_gcn.h").read_text()
device_header = (SRC / "video_core/vulkan_common/vulkan_device.h").read_text()
device_source = (SRC / "video_core/vulkan_common/vulkan_device.cpp").read_text()
cache_source = (SRC / "video_core/renderer_vulkan/vk_pipeline_cache.cpp").read_text()
cost_source = (SRC / "video_core/renderer_vulkan/vk_pipeline_cache_cost.cpp").read_text()
assert "constexpr bool IsAmdLegacyGcnDevice(" in gcn_header
assert "constexpr size_t DriverPipelineWorkerCount(" in gcn_header
assert "size_t{2}" in gcn_header
assert "#include \"video_core/vulkan_common/amd_legacy_gcn.h\"" in device_source
assert "is_amd_legacy_gcn =\n        IsAmdLegacyGcnDevice(is_amd_driver, is_amd," in device_source
assert "properties.properties.vendorID,\n                             properties.properties.deviceID, features.shader_float16_int8.shaderFloat16);" in device_source
# Lichii #3667 moved the driver decision into push_descriptor_policy.h.
push_descriptor_policy = (SRC / "video_core/vulkan_common/push_descriptor_policy.h").read_text()
assert "driver_version == VK_MAKE_VERSION(512, 676, 53)" in push_descriptor_policy
assert "ShouldDisablePushDescriptors(driver_id, properties.properties.driverVersion)" in device_source
assert "RemoveExtension(extensions.push_descriptor, VK_KHR_PUSH_DESCRIPTOR_EXTENSION_NAME);" in device_source
assert "bool IsAmdLegacyGcn() const {" in device_header
assert "bool is_amd_legacy_gcn{};" in device_header
for label, source in (("cache", cache_source), ("cost", cost_source)):
    assert "#include \"video_core/vulkan_common/amd_legacy_gcn.h\"" in source, label
    assert "DriverPipelineWorkerCount(device.HasBrokenParallelShaderCompiling(),\n" in source, label
    assert "device.IsAmdLegacyGcn(), GetTotalPipelineWorkers())" in source, label
    assert "HasBrokenParallelShaderCompiling() ? 1ULL : GetTotalPipelineWorkers()" not in source, label
assert (SRC / "video_core/renderer_vulkan/vk_pipeline_cache_cost.cpp").is_file()
gcn_body = gcn_header.replace('#include "common/common_types.h"\n', '').replace('#pragma once\n', '')
gcn_fixture = r'''
#include <algorithm>
#include <cassert>
#include <cstddef>
#include <cstdint>
#include <cstdio>
using u32 = std::uint32_t;
using size_t = std::size_t;
__GCN_HEADER__
int main() {
    using Vulkan::DriverPipelineWorkerCount;
    using Vulkan::IsAmdLegacyGcnDevice;
    constexpr u32 AmdVendor = 0x1002;
    constexpr u32 NvidiaVendor = 0x10DE;
    assert(IsAmdLegacyGcnDevice(true, true, AmdVendor, 0x67DF, true));
    assert(IsAmdLegacyGcnDevice(true, true, AmdVendor, 0x67C0, true));
    assert(IsAmdLegacyGcnDevice(true, true, AmdVendor, 0x699F, true));
    assert(IsAmdLegacyGcnDevice(true, true, AmdVendor, 0x6FDF, true));
    assert(!IsAmdLegacyGcnDevice(true, true, AmdVendor, 0x67BF, true));
    assert(!IsAmdLegacyGcnDevice(true, true, AmdVendor, 0x69A0, true));
    assert(IsAmdLegacyGcnDevice(true, true, AmdVendor, 0x731F, false));
    assert(!IsAmdLegacyGcnDevice(true, true, AmdVendor, 0x73BF, true));
    assert(!IsAmdLegacyGcnDevice(false, true, AmdVendor, 0x67DF, false));
    assert(!IsAmdLegacyGcnDevice(true, false, NvidiaVendor, 0x67DF, false));
    assert(!IsAmdLegacyGcnDevice(true, false, AmdVendor, 0x2882, true));
    assert(DriverPipelineWorkerCount(false, false, 15) == 15);
    assert(DriverPipelineWorkerCount(false, true, 15) == 2);
    assert(DriverPipelineWorkerCount(false, true, 1) == 1);
    assert(DriverPipelineWorkerCount(true, false, 15) == 1);
    assert(DriverPipelineWorkerCount(true, true, 15) == 1);
    std::puts("NS2_AMD_LEGACY_GCN_HOST_PASS");
    return 0;
}
'''.replace("__GCN_HEADER__", gcn_body)
compile_and_run("amd-legacy-gcn", gcn_fixture)

# --- Lichii #2525: include negative signed IADD overflow boundary ------------
glsl_integer = (SRC / "shader_recompiler/backend/glsl/emit_glsl_integer.cpp").read_text()
spirv_integer = (SRC / "shader_recompiler/backend/spirv/emit_spirv_integer.cpp").read_text()
assert 'fmt::format("int({})<=int({})", b, sub_a)' in glsl_integer
assert 'fmt::format("int({})<int({})", b, sub_a)' not in glsl_integer
assert "ctx.OpSLessThanEqual(ctx.U1, b, sub_a)" in spirv_integer
assert "ctx.OpSLessThan(ctx.U1, b, sub_a)" not in spirv_integer
overrides = (ROOT / "vendor/encore-active/eden/tooling/active-tu-overrides.txt").read_text().splitlines()
for path in ("shader_recompiler/backend/glsl/emit_glsl_integer.cpp",
             "shader_recompiler/backend/spirv/emit_spirv_integer.cpp"):
    assert path in overrides
assert overrides == sorted(set(overrides))
iadd_fixture = r'''
#include <cassert>
#include <cstdint>
#include <cstdio>
#include <limits>
constexpr std::uint32_t S32Max = 0x7fffffffU;
bool Overflow(bool inclusive, std::uint32_t a, std::uint32_t b) {
    const std::uint32_t sub_a = S32Max - a;
    const auto sa = static_cast<std::int32_t>(a);
    const auto sb = static_cast<std::int32_t>(b);
    const auto ss = static_cast<std::int32_t>(sub_a);
    const bool positive = sb > ss;
    const bool negative = inclusive ? sb <= ss : sb < ss;
    return sa >= 0 ? positive : negative;
}
int main() {
    constexpr std::uint32_t NegOne = 0xffffffffU;
    constexpr std::uint32_t IntMin = 0x80000000U;
    constexpr std::uint32_t IntMax = 0x7fffffffU;
    assert(!Overflow(true, NegOne, IntMin + 1U));
    assert(Overflow(true, NegOne, IntMin));
    assert(!Overflow(false, NegOne, IntMin));
    assert(Overflow(true, IntMin, NegOne));
    assert(!Overflow(false, IntMin, NegOne));
    assert(!Overflow(true, 0U, IntMax));
    assert(!Overflow(true, 0U, IntMin));
    assert(!Overflow(true, IntMax, 0U));
    assert(Overflow(true, IntMax, 1U));
    std::puts("NS2_IADD_OVERFLOW_BOUNDARY_HOST_PASS");
    return 0;
}
'''
compile_and_run("iadd-overflow-boundary", iadd_fixture)

# --- Lichii NCA verify: bounded wait on stalled reads ------------------------
nca_source = (SRC / "core/loader/nca.cpp").read_text()
nca_header = (SRC / "core/loader/nca.h").read_text()
assert "#include <thread>" in nca_source
assert "struct VerifyReadPolicy {" in nca_header
assert "ResultStatus ReadForVerification(" in nca_header
assert "extern const VerifyReadPolicy DefaultVerifyReadPolicy;" in nca_header
assert "const VerifyReadPolicy DefaultVerifyReadPolicy{" in nca_source
assert "if (std::chrono::steady_clock::now() - last_data >= policy.stall_limit)" in nca_source
assert "std::this_thread::sleep_for(policy.poll_interval);" in nca_source
assert "if (progress && !progress(processed_size, total_size))" in nca_source
assert "progress_callback, DefaultVerifyReadPolicy);" in nca_source
assert "EVP_MD_CTX* ctx = EVP_MD_CTX_new();\n    if (!ctx)\n        return ResultStatus::ErrorIntegrityVerificationFailed;" in nca_source
nca_start = nca_source.index("const VerifyReadPolicy DefaultVerifyReadPolicy{")
nca_stop = nca_source.index("AppLoader_NCA::AppLoader_NCA(", nca_start)
nca_body = nca_source[nca_start:nca_stop].rstrip()
nca_fixture = r"""
#include <algorithm>
#include <cassert>
#include <chrono>
#include <cstdint>
#include <cstdio>
#include <functional>
#include <memory>
#include <span>
#include <string>
#include <thread>
#include <vector>
using u8 = std::uint8_t;
enum class ResultStatus { Success, ErrorIntegrityVerificationFailed };
#define LOG_ERROR(...) ((void)0)
namespace FileSys {
class FakeFile {
public:
    FakeFile(std::vector<u8> contents, std::size_t stall_at_, std::size_t zero_reads_)
        : data{std::move(contents)}, stall_at{stall_at_}, zero_reads{zero_reads_} {}
    std::size_t GetSize() const { return data.size(); }
    const std::string& GetName() const { return name; }
    std::size_t Read(u8* out, std::size_t length, std::size_t offset) const {
        ++read_calls;
        if (offset >= stall_at && zero_reads != 0) {
            if (zero_reads != ~std::size_t{0}) {
                --zero_reads;
            }
            return 0;
        }
        const std::size_t limit = offset < stall_at ? stall_at - offset : data.size() - offset;
        const std::size_t count = std::min({length, data.size() - offset, limit});
        std::copy_n(data.begin() + static_cast<std::ptrdiff_t>(offset), count, out);
        return count;
    }
    mutable std::size_t read_calls{};
private:
    std::vector<u8> data;
    std::string name{"stub.nca"};
    std::size_t stall_at;
    mutable std::size_t zero_reads;
};
using VirtualFile = std::shared_ptr<FakeFile>;
} // namespace FileSys
namespace Loader {
struct VerifyReadPolicy {
    std::chrono::milliseconds stall_limit;
    std::chrono::milliseconds poll_interval;
};
__NCA_BODY__
} // namespace Loader
int main() {
    assert(Loader::DefaultVerifyReadPolicy.stall_limit == std::chrono::seconds{75});
    assert(Loader::DefaultVerifyReadPolicy.poll_interval == std::chrono::milliseconds{100});
    std::vector<u8> data(300);
    for (std::size_t i = 0; i < data.size(); ++i) data[i] = static_cast<u8>(i * 13 + 7);
    std::vector<u8> buffer(64);
    // Three empty reads, then data resumes.
    {
        auto file = std::make_shared<FileSys::FakeFile>(data, 200, 3);
        std::vector<u8> got;
        std::size_t progress = 0;
        const auto result = Loader::ReadForVerification(
            file, buffer,
            [&got](std::span<const u8> chunk) { got.insert(got.end(), chunk.begin(), chunk.end()); return true; },
            [&progress](std::size_t, std::size_t) { ++progress; return true; },
            {.stall_limit = std::chrono::milliseconds{200}, .poll_interval = std::chrono::milliseconds{1}});
        assert(result == ResultStatus::Success);
        assert(got == data);
        assert(progress >= 1);
        assert(file->read_calls >= 8);
    }
    // A permanent stall fails within the bounded limit.
    {
        auto file = std::make_shared<FileSys::FakeFile>(data, 200, ~std::size_t{0});
        std::vector<u8> got;
        const auto begin = std::chrono::steady_clock::now();
        const auto result = Loader::ReadForVerification(
            file, buffer,
            [&got](std::span<const u8> chunk) { got.insert(got.end(), chunk.begin(), chunk.end()); return true; },
            [](std::size_t, std::size_t) { return true; },
            {.stall_limit = std::chrono::milliseconds{30}, .poll_interval = std::chrono::milliseconds{2}});
        const auto elapsed = std::chrono::steady_clock::now() - begin;
        assert(result == ResultStatus::ErrorIntegrityVerificationFailed);
        assert(got.size() == 200);
        assert(elapsed >= std::chrono::milliseconds{25});
        assert(elapsed < std::chrono::seconds{5});
    }
    // Cancel still works while waiting on an empty read.
    {
        auto file = std::make_shared<FileSys::FakeFile>(data, 200, ~std::size_t{0});
        std::vector<u8> got;
        const auto begin = std::chrono::steady_clock::now();
        const auto result = Loader::ReadForVerification(
            file, buffer,
            [&got](std::span<const u8> chunk) { got.insert(got.end(), chunk.begin(), chunk.end()); return true; },
            [](std::size_t done, std::size_t) { return done < 200; },
            {.stall_limit = std::chrono::seconds{5}, .poll_interval = std::chrono::milliseconds{50}});
        assert(result == ResultStatus::ErrorIntegrityVerificationFailed);
        assert(got.size() == 200);
        assert(std::chrono::steady_clock::now() - begin < std::chrono::seconds{1});
        assert(file->read_calls >= 4);
    }
    // An empty progress function is allowed.
    {
        auto file = std::make_shared<FileSys::FakeFile>(data, 300, 0);
        std::vector<u8> got;
        const auto result = Loader::ReadForVerification(
            file, buffer,
            [&got](std::span<const u8> chunk) { got.insert(got.end(), chunk.begin(), chunk.end()); return true; },
            {}, {.stall_limit = std::chrono::milliseconds{50}, .poll_interval = std::chrono::milliseconds{1}});
        assert(result == ResultStatus::Success);
        assert(got == data);
    }
    std::puts("NS2_NCA_VERIFY_STALL_HOST_PASS");
    return 0;
}
""".replace("__NCA_BODY__", nca_body)
compile_and_run("nca-verify-stall", nca_fixture)

# --- Lichii kernel: close core main and idle threads at shutdown -------------
kernel_source = (SRC / "core/hle/kernel/kernel.cpp").read_text()
assert "for (auto* threads : {&shutdown_threads, &main_threads, &idle_threads})" in kernel_source
assert "for (auto& scheduler : schedulers) {\n            scheduler.reset();" in kernel_source
assert "std::array<KThread*, Core::Hardware::NUM_CPU_CORES> main_threads{};" in kernel_source
assert "std::array<KThread*, Core::Hardware::NUM_CPU_CORES> idle_threads{};" in kernel_source
assert "main_threads[i] = main_thread;" in kernel_source
assert "idle_threads[i] = idle_thread;" in kernel_source
assert "schedulers[core_id].reset();" not in kernel_source
assert "AbortInitialization" not in kernel_source

# --- Lichii dynarmic: negative FPToFixed rounding ----------------------------
fp_source = (SRC / "dynarmic/src/dynarmic/common/fp/op/FPToFixed.cpp").read_text()
assert "if (sign && unsigned_ && exponent >= 0) {" in fp_source
assert "if (sign && unsigned_) {\n        FPProcessException(int_result == 0 ? FPExc::Inexact : FPExc::InvalidOp, fpcr, fpsr);" in fp_source
assert "round_up && !sign ? Safe::LogicalShiftRight<u64>(1, exponent) : 0" in fp_source
assert "round_up ? Safe::LogicalShiftRight<u64>(1, exponent) : 0" not in fp_source

# --- Lichii IPSwitch: skip empty records before memcpy -----------------------
ips_source = (SRC / "core/file_sys/ips_layer.cpp").read_text()
empty_guard = "if (record.second.data.empty()) {\n                    continue;\n                }"
assert empty_guard in ips_source
assert ips_source.index(empty_guard) < ips_source.index("std::memcpy(in_data.data() + record.first")

# --- Eglantine logging: noexcept formatter survives bad_alloc ----------------
logging_source = (SRC / "common/logging.cpp").read_text()
assert "#include <new>" in logging_source
log_start = logging_source.index("std::string FormatLogMessage(const Entry& entry) noexcept {")
log_stop = logging_source.index("\n}\n", log_start) + 3
log_fn = logging_source[log_start:log_stop]
assert "catch (const std::bad_alloc&)" in log_fn
assert "fmt::format(" in log_fn
log_fn = log_fn.replace("fmt::format(", "ProbeFormat(", 1)
log_fixture = r"""
#include <cassert>
#include <chrono>
#include <cstdint>
#include <cstdio>
#include <new>
#include <string>
struct Entry {
    const char* filename;
    std::chrono::microseconds timestamp{};
    int log_class = 0;
    int log_level = 0;
    int line_num = 3;
    const char* function = "unit";
    const char* message = "message";
};
const char* GetLogClassName(int) { return "Core"; }
const char* GetLevelName(int) { return "Warning"; }
static bool force_oom = false;
template <class... Args>
std::string ProbeFormat(const char*, Args&&...) {
    if (force_oom) throw std::bad_alloc{};
    return "formatted";
}
__LOG_FN__
int main() {
    Entry e{"log.cpp"};
    assert(FormatLogMessage(e) == "formatted");
    force_oom = true;
    assert(FormatLogMessage(e).empty());
    force_oom = false;
    e.filename = nullptr;
    assert(FormatLogMessage(e).empty());
    std::puts("NS2_LOGGING_FORMAT_OOM_HOST_PASS");
    return 0;
}
""".replace("__LOG_FN__", log_fn)
compile_and_run("logging-format-oom", log_fixture)

# --- Override manifest includes the newly differing translation units --------
overrides = (ROOT / "vendor/encore-active/eden/tooling/active-tu-overrides.txt").read_text().splitlines()
for path in ("core/hle/kernel/kernel.cpp",
             "dynarmic/src/dynarmic/common/fp/op/FPToFixed.cpp"):
    assert path in overrides, path
assert overrides == sorted(set(overrides))

# --- Lichii BCAT: validate the name only before its first NUL ----------------
bcat_source = (SRC / "core/hle/service/bcat/bcat_util.h").read_text()
assert "#include <algorithm>" in bcat_source and "#include <iterator>" in bcat_source
assert "const auto first_null = std::find(name.begin(), name.end(), '\\0');" in bcat_source
assert "std::count_if(name.begin(), first_null" in bcat_source
assert "if (!has_terminator || length == 0 || bad_chars != 0)" in bcat_source
bcat_start = bcat_source.index("constexpr Result VerifyNameValidInternal(")
bcat_stop = bcat_source.index("\n}\n", bcat_start) + 3
bcat_fn = bcat_source[bcat_start:bcat_stop]
bcat_fixture = r"""
#include <algorithm>
#include <array>
#include <cassert>
#include <cctype>
#include <cstdint>
#include <cstdio>
#include <iterator>
using u8 = std::uint8_t;
enum Result { ResultSuccess, ResultInvalidArgument };
#define LOG_ERROR(...) ((void)0)
__BCAT_FN__
int main() {
    std::array<char, 0x20> name{};
    const char valid[] = "abc_def";
    std::copy(std::begin(valid), std::end(valid), name.begin());
    for (std::size_t i = std::size(valid); i < name.size(); ++i) name[i] = '@';
    assert(VerifyNameValidInternal(name, '.') == ResultSuccess);
    name[3] = '@';
    assert(VerifyNameValidInternal(name, '.') == ResultInvalidArgument);
    name.fill('A');
    assert(VerifyNameValidInternal(name, '-') == ResultInvalidArgument);
    name.fill('\0');
    assert(VerifyNameValidInternal(name, '-') == ResultInvalidArgument);
    name.fill('\0');
    const char dir[] = "dir-name";
    std::copy(std::begin(dir), std::end(dir), name.begin());
    assert(VerifyNameValidInternal(name, '-') == ResultSuccess);
    assert(VerifyNameValidInternal(name, '.') == ResultInvalidArgument);
    std::puts("NS2_BCAT_NAME_NUL_HOST_PASS");
    return 0;
}
""".replace("__BCAT_FN__", bcat_fn)
compile_and_run("bcat-name-nul", bcat_fixture)

# --- Lichii RangeMap: empty and inverted ranges are ignored -------------------
range_map_source = (SRC / "common/range_map.h").read_text()
assert "if (new_address_end <= new_address) {\n            return;\n        }" in range_map_source
range_body = range_map_source.replace("#pragma once\n", "").replace(
    '#include "common/common_types.h"\n', "")
range_fixture = r"""
#include <cassert>
#include <cstdint>
#include <cstdio>
#include <limits>
#include <map>
#include <type_traits>
using u8 = std::uint8_t;
using u64 = std::uint64_t;
using s64 = std::int64_t;
using size_t = std::size_t;
__RANGE_HEADER__
int main() {
    Common::RangeMap<u64, int> map(0);
    map.Map(0, 100, 1);
    map.Map(50, 50, 2);
    assert(map.GetValueAt(0) == 1);
    assert(map.GetValueAt(50) == 1);
    assert(map.GetValueAt(99) == 1);
    assert(map.GetValueAt(100) == 0);
    assert(map.GetContinuousSizeFrom(50) == 50);
    map.Map(70, 60, 2);
    assert(map.GetValueAt(65) == 1);
    assert(map.GetContinuousSizeFrom(50) == 50);
    map.Unmap(60, 60);
    assert(map.GetValueAt(60) == 1);
    assert(map.GetContinuousSizeFrom(50) == 50);
    map.Unmap(60, 80);
    assert(map.GetValueAt(59) == 1);
    assert(map.GetValueAt(60) == 0);
    assert(map.GetValueAt(79) == 0);
    assert(map.GetValueAt(80) == 1);
    assert(map.GetContinuousSizeFrom(0) == 60);
    std::puts("NS2_RANGE_MAP_EMPTY_HOST_PASS");
    return 0;
}
""".replace("__RANGE_HEADER__", range_body)
compile_and_run("range-map-empty", range_fixture)

# --- Lichii audio: DepopPrepare and performance bounds -----------------------
depop_gen = (SRC / "audio_core/renderer/command/command_buffer.cpp").read_text()
depop_cmd = (SRC / "audio_core/renderer/command/mix/depop_prepare.cpp").read_text()
perf_source = (SRC / "audio_core/renderer/performance/performance_manager.cpp").read_text()
assert "const auto depop_entries{static_cast<s64>(buffer.size())};" in depop_gen
assert "index <= (std::numeric_limits<s16>::max)()" in depop_gen
assert "cmd.inputs[i] = in_range ? static_cast<s16>(index) : s16{-1};" in depop_gen
assert "cmd.buffer_count = buffer_count < 0 ? 0 : std::min(static_cast<u32>(buffer_count)," in depop_gen
assert depop_cmd.count("const auto count{std::min(buffer_count, static_cast<u32>(MaxMixBuffers))};") >= 2
assert "if (samples[i] && inputs[i] >= 0) {" in depop_cmd
assert perf_source.count("if (!is_initialized || detail_count >= max_detail_count) {") >= 3
assert perf_source.count("if (!is_initialized || entry_count >= entry_buffer.size()) {") >= 2
assert "detail_count > MaxDetailEntries" not in perf_source

# --- Lichii audio/NFC: negative resample ratio and key magic length ----------
resample_source = (SRC / "audio_core/renderer/command/resample/resample.cpp").read_text()
assert "if (sample_rate_ratio <= 0.0f) {\n        return;\n    }" in resample_source
assert resample_source.index("if (sample_rate_ratio <= 0.0f)") < resample_source.index("switch (src_quality)")
nfc_source = (SRC / "core/hle/service/nfc/common/amiibo_crypto.cpp").read_text()
assert "if (unfixed_info.magic_length > sizeof(unfixed_info.magic_bytes) ||" in nfc_source
assert "locked_secret.magic_length > sizeof(locked_secret.magic_bytes)) {" in nfc_source
assert 'LOG_ERROR(Service_NFP, "Malformed key file: magic_length is out of range");' in nfc_source

# --- Lichii shader: ISBERD patch/primitive reads require immediate index -----
isberd_source = (SRC / "shader_recompiler/frontend/maxwell/translate/impl/internal_stage_buffer_entry_read.cpp").read_text()
assert "if ((mode == Mode::Patch || mode == Mode::Prim) && !index.IsImmediate()) {" in isberd_source
assert 'throw NotImplementedException("ISBERD {} read with a register or skewed index",' in isberd_source
assert "case Mode::Patch: float_index = ir.GetPatch(IR::Patch{index.U32()});" in isberd_source
assert "case Mode::Prim:  float_index = ir.GetAttribute(IR::Attribute{index.U32()});" in isberd_source
assert "index.Patch()" not in isberd_source and "index.Attribute()" not in isberd_source

# --- Lichii IPSwitch: IPS32 offset assembled in u32 --------------------------
ips_source = (SRC / "core/file_sys/ips_layer.cpp").read_text()
assert "const auto word = [](u32 a, u32 b, u32 c, u32 d) {\n            return (a << 24) | (b << 16) | (c << 8) | d;" in ips_source
assert "? word(temp[0], temp[1], temp[2], temp[3])\n            : word(0, temp[0], temp[1], temp[2]);" in ips_source
assert "(temp[0] << 24)" not in ips_source and "(temp[0] << 16)" not in ips_source

# --- Lichii Vulkan: include the transcoded image's own format in its views ---
tex_source = (SRC / "video_core/renderer_vulkan/vk_texture_cache.cpp").read_text()
assert "const VkFormat image_vk_format =\n            MaxwellToVK::SurfaceFormat(device, FormatType::Optimal, false, image_format).format;" in tex_source
assert "std::ranges::find(view_formats[index_a], image_vk_format) ==" in tex_source
assert "view_formats[index_a].push_back(image_vk_format);" in tex_source

# --- Override manifest includes the newly differing translation units --------
overrides = (ROOT / "vendor/encore-active/eden/tooling/active-tu-overrides.txt").read_text().splitlines()
for path in ("audio_core/renderer/command/mix/depop_prepare.cpp",
             "audio_core/renderer/performance/performance_manager.cpp",
             "audio_core/renderer/command/resample/resample.cpp",
             "core/hle/service/nfc/common/amiibo_crypto.cpp"):
    assert path in overrides, path
assert overrides == sorted(set(overrides))

# --- Lichii shader: double lowering, F2I cbuf and cbuf bank bounds -----------
fp64_source = (SRC / "shader_recompiler/ir_opt/lower_fp64_to_fp32.cpp").read_text()
assert "constexpr u32 ExponentBiasDifference = 1023 - 127;" in fp64_source
assert "const IR::U1 underflows{ir.ILessThanEqual(exp, ir.Imm32(ExponentBiasDifference), false)};" in fp64_source
assert "ir.IGreaterThanEqual(exp, ir.Imm32(ExponentBiasDifference + 0xff), false)" in fp64_source
assert "const IR::U32 nan_mantissa{" in fp64_source
assert "ir.Select(overflows, ir.Imm32(0xff), ir.ISub(exp, ir.Imm32(ExponentBiasDifference)))" in fp64_source
assert "const IR::U1 is_zero_or_denormal{ir.IEqual(exp, ir.Imm32(0))};" in fp64_source
assert "const IR::U32 kept_mantissa{ir.Select(is_zero_or_denormal, ir.Imm32(0), mantissa)};" in fp64_source
assert "const IR::Opcode lowered{Replace(inst.GetOpcode())};" in fp64_source
assert "if (value.IsImmediate() && value.Type() == IR::Type::F64) {" in fp64_source
assert "inst.SetArg(arg, IR::Value{static_cast<f32>(value.F64())});" in fp64_source
f2i_source = (SRC / "shader_recompiler/frontend/maxwell/translate/impl/floating_point_conversion_integer.cpp").read_text()
assert "case SrcFormat::F64:\n            return GetDoubleCbuf(insn);" in f2i_source
assert "UnpackCbuf" not in f2i_source and "Unaligned F64 constant buffer offset" not in f2i_source
cf_source = (SRC / "shader_recompiler/frontend/maxwell/control_flow.cpp").read_text()
assert "if (brx_table->cbuf_index >= 18) {" in cf_source
load_constant_source = (SRC / "shader_recompiler/frontend/maxwell/translate/impl/load_constant.cpp").read_text()
assert "if (ldc.index >= 18) {" in load_constant_source
constprop_source = (SRC / "shader_recompiler/ir_opt/constant_propagation_pass.cpp").read_text()
assert "void CheckConstBufferBinding(const IR::Inst& inst) {" in constprop_source
assert "if (binding.IsImmediate() && binding.U32() >= 18) {" in constprop_source
for opcode in ("GetCbufU8", "GetCbufS8", "GetCbufU16", "GetCbufS16", "GetCbufU32x2"):
    assert f"case IR::Opcode::{opcode}:" in constprop_source
assert constprop_source.count("CheckConstBufferBinding(inst);") >= 2

# --- Lichii SPIR-V: TCS invocation ID is always an input ---------------------
spirv_context_source = (SRC / "shader_recompiler/backend/spirv/spirv_emit_context.cpp").read_text()
assert "if (info.uses_invocation_id || stage == Stage::TessellationControl) {" in spirv_context_source

# --- Lichii file_sys: bound compressed-storage reads and sizes ---------------
compressed_source = (SRC / "core/file_sys/fssystem/fssystem_compressed_storage.h").read_text()
assert "#include <limits>" in compressed_source
assert "R_UNLESS(required_access_physical_size >= 0, ResultUnexpectedInCompressedStorageD);" in compressed_source
assert "R_UNLESS(physical_size >= 0 ||" in compressed_source
assert "!CompressionTypeUtility::IsDataStorageAccessRequired(" in compressed_source
assert "read_size <= static_cast<s64>(std::numeric_limits<u32>::max())" in compressed_source
assert "R_UNLESS(size_buffer_required <= cur_size," in compressed_source
assert "ASSERT(size_buffer_required <= cur_size);" not in compressed_source
assert "R_UNLESS(size_buffer_required ==" in compressed_source
assert "ASSERT(size_buffer_required ==" not in compressed_source
assert "copy_size <= pooled_buffer.size() - skip_size," in compressed_source

# --- Lichii shader: SSBO tracking stops at 1-bit values ----------------------
ssbo_source = (SRC / "shader_recompiler/ir_opt/global_memory_to_storage_buffer_pass.cpp").read_text()
assert "const auto stop_at_memory_or_bool = [](IR::Value operand) {" in ssbo_source
assert "(IsGlobalMemory(*operand.InstRecursive()) || operand.Type() == IR::Type::U1)) {" in ssbo_source

# --- Override manifest includes the newly differing translation units --------
overrides = (ROOT / "vendor/encore-active/eden/tooling/active-tu-overrides.txt").read_text().splitlines()
for path in ("shader_recompiler/ir_opt/lower_fp64_to_fp32.cpp",
             "shader_recompiler/frontend/maxwell/translate/impl/floating_point_conversion_integer.cpp",
             "shader_recompiler/frontend/maxwell/translate/impl/load_constant.cpp"):
    assert path in overrides, path
assert overrides == sorted(set(overrides))

# --- Lichii shader: 1D gradient scalar derivatives and GLASM 3D operands ------
spirv_image_source = (SRC / "shader_recompiler/backend/spirv/emit_spirv_image.cpp").read_text()
assert "if (num_derivatives == 1) {" in spirv_image_source
assert "Add(spv::ImageOperandsMask::Grad, deriv_x_accum[0], deriv_y_accum[0]);" in spirv_image_source
tex_grad_source = (SRC / "shader_recompiler/frontend/maxwell/translate/impl/texture_gradient.cpp").read_text()
assert "IR::Value MakeOffset(TranslatorVisitor& v, IR::Reg reg, bool has_lod_clamp, u32 num_derivatives) {" in tex_grad_source
assert "return v.ir.BitFieldExtract(value, v.ir.Imm32(base), v.ir.Imm32(4), true);" in tex_grad_source
assert "offset = MakeOffset(v, last_reg, has_lod_clamp, num_derivatives);" in tex_grad_source
glasm_image_source = (SRC / "shader_recompiler/backend/glasm/emit_glasm_image.cpp").read_text()
assert "if (offset.IsEmpty()) {" in glasm_image_source
assert "return fmt::format(\",({})\", static_cast<s32>(offset.U32()));" in glasm_image_source
assert "const bool three_derivatives{info.num_derivatives >= 3};" in glasm_image_source
assert "const Register third_derivatives{three_derivatives ? Register{ctx.reg_alloc.Consume(offset)}" in glasm_image_source
assert "final_coord" not in glasm_image_source

# --- Lichii file_sys: compressed data read fails short and counts real bytes -
compressed_source = (SRC / "core/file_sys/fssystem/fssystem_compressed_storage.h").read_text()
assert "Result ReadDataStorage(void* buffer, size_t size, s64 offset) {" in compressed_source
assert "R_UNLESS(m_data_storage->Read(static_cast<u8*>(buffer), size," in compressed_source
assert "static_cast<size_t>(offset)) == size," in compressed_source
assert compressed_source.count("R_UNLESS(cur_size == 0, ResultUnexpectedInCompressedStorageD);") == 1
assert (compressed_source.index("R_UNLESS(cur_size == 0, ResultUnexpectedInCompressedStorageD);") >
        compressed_source.index("R_TRY(core.Read("))
assert "const size_t storage_size = this->GetSize();" in compressed_source
assert "const size_t read_size = std::min<size_t>(size, storage_size - offset);" in compressed_source
texture_util_source = (SRC / "video_core/texture_cache/util.cpp").read_text()
assert "const u64 guest_offset_x = static_cast<u64>(copy.image_offset.x) * bytes_per_block;" in texture_util_source
assert "const u64 guest_offset_y = (static_cast<u64>(copy.image_offset.y) + line) * info.pitch;" in texture_util_source
assert "u64{copy.image_offset." not in texture_util_source

# --- Override manifest includes the newly differing translation units --------
overrides = (ROOT / "vendor/encore-active/eden/tooling/active-tu-overrides.txt").read_text().splitlines()
for path in ("shader_recompiler/backend/glasm/emit_glasm_image.cpp",
             "shader_recompiler/frontend/maxwell/translate/impl/texture_gradient.cpp"):
    assert path in overrides, path
assert overrides == sorted(set(overrides))

# --- Lichii numeric and FP exceptions: F2I64 split, GLASM slots, NaN lanes ---
lower64_source = (SRC / "shader_recompiler/ir_opt/lower_int64_to_int32.cpp").read_text()
assert "if (src_bitsize == 64) {" in lower64_source
assert "const IR::F64 high_f{ir.FPFloor(ir.FPMul(value, ir.Imm64(1.0 / 4294967296.0)))};" in lower64_source
assert "const IR::F32 magnitude{is_signed ? IR::F32{ir.FPAbs(value)} : value};" in lower64_source
assert "const IR::U32 borrow{ir.Select(ir.INotEqual(low_magnitude, zero), ir.Imm32(1u), zero)};" in lower64_source
glasm_ctx_source = (SRC / "shader_recompiler/backend/glasm/emit_glasm_context_get_set.cpp").read_text()
assert "const u32 slot{static_cast<u32>(IR::Attribute::PositionX) >> 2};" in glasm_ctx_source
assert "const u32 generic_slot{static_cast<u32>(IR::Attribute::Generic0X) >> 2};" in glasm_ctx_source
assert 'ctx.Add("MOV.F {}.x,0;", ret);' in glasm_ctx_source
x64_fp_source = (SRC / "dynarmic/src/dynarmic/backend/x64/emit_x64_floating_point.cpp").read_text()
assert "FCODE(vcmpunords)(tmp, result, result);" in x64_fp_source
assert "FCODE(cmpunords)(tmp, tmp);" in x64_fp_source
simd_fdiv_source = (SRC / "dynarmic/src/dynarmic/frontend/A64/translate/impl/simd_three_same.cpp").read_text()
assert "const IR::U128 operand1 = operand(Vn);" in simd_fdiv_source
assert "return Q ? value : ir.VectorBroadcastElement(64, value, 0);" in simd_fdiv_source
fccmp_source = (SRC / "dynarmic/src/dynarmic/frontend/A64/translate/impl/floating_point_conditional_compare.cpp").read_text()
assert "const IR::U32U64 zero = v.I(*datasize, 0);" in fccmp_source
assert "v.ir.ConditionalSelect(cond, IR::U32U64{v.V_scalar(*datasize, Vn)}, zero)" in fccmp_source
recip_source = (SRC / "dynarmic/src/dynarmic/frontend/A64/translate/impl/simd_two_register_misc.cpp").read_text()
assert "IR::U128 EstimateOperand(TranslatorVisitor& v, bool Q, Vec Vn) {" in recip_source
assert recip_source.count("const IR::U128 operand = EstimateOperand(*this, Q, Vn);") == 4
for path in ("dynarmic/src/dynarmic/frontend/A64/translate/impl/floating_point_conditional_compare.cpp",
             "dynarmic/src/dynarmic/frontend/A64/translate/impl/simd_three_same.cpp",
             "dynarmic/src/dynarmic/frontend/A64/translate/impl/simd_two_register_misc.cpp",
             "shader_recompiler/ir_opt/lower_int64_to_int32.cpp"):
    assert path in overrides, path
assert overrides == sorted(set(overrides))

# --- Lichii #3311: indirect storage reads stop at refused or short entries ---
indirect_source = (SRC / "core/file_sys/fssystem/fssystem_indirect_storage.cpp").read_text()
indirect_header = (SRC / "core/file_sys/fssystem/fssystem_indirect_storage.h").read_text()
assert "constexpr s64 MissingOriginalReadAllowance = s64{64} << 20;" in indirect_source
assert "if (read < static_cast<size_t>(cur_size)) {" in indirect_source
assert "short_span_end = cur_offset + cur_size;" in indirect_source
assert "if (delivered) {\n        return *delivered;\n    }" in indirect_source
assert "if (R_FAILED(result)) {\n        return static_cast<size_t>(reached - static_cast<s64>(offset));\n    }" in indirect_source
assert "struct IndirectOperateOptions {" in indirect_header
assert "s64* reached{};" in indirect_header
assert "bool skip_missing_original{};" in indirect_header
assert "s64 missing_original_allowance{(std::numeric_limits<s64>::max)()};" in indirect_header
assert "bool* in_continuous_reading{};" in indirect_header

# --- Lichii #2607: demote reordering keeps loop and non-standalone demotes ----
demote_source = (SRC / "shader_recompiler/frontend/maxwell/structured_control_flow.cpp").read_text()
assert "u32 loop_depth{};" in demote_source
assert "if (branch_depth <= 1 && loop_depth == 0)" in demote_source
assert "alone_in_selection" in demote_source
assert "ends_before_epilogue" in demote_source

# --- Lichii #3568: header system inputs stay in stages that own them -------
header_source = (SRC / "shader_recompiler/ir_opt/collect_shader_info_pass.cpp").read_text()
assert "const auto stage_has_input{[stage](IR::Attribute attribute) {" in header_source
assert "const auto set_system_input{" in header_source
assert "return false; // fragment inputs, and fragment programs returned above" in header_source
assert "return stage == Stage::TessellationEval;" in header_source
assert "set_system_input(IR::Attribute::Layer, header.vtg.imap_systemb.rt_array_index != 0);" in header_source
assert "set_system_input(IR::Attribute::VertexId, header.vtg.vertex_id != 0);" in header_source

# --- Lichii #3569: tessellation control built-in outputs are per vertex ---
glsl_ctx_source = (SRC / "shader_recompiler/backend/glsl/emit_glsl_context_get_set.cpp").read_text()
assert "ctx.stage == Stage::TessellationControl ? \"gl_out[gl_InvocationID].\" : \"\"};" in glsl_ctx_source
assert 'ctx.Add("{}gl_Position.{}={};", per_vertex, swizzle, value);' in glsl_ctx_source
assert 'ctx.Add("{}gl_PointSize={};", per_vertex, value);' in glsl_ctx_source
glsl_source = (SRC / "shader_recompiler/backend/glsl/glsl_emit_context.cpp").read_text()
assert "void SetupTessellationControlOutPerVertex(EmitContext& ctx, std::string& header) {" in glsl_source
assert "header += \"}gl_out[];\";" in glsl_source
assert "const bool mirror{ctx.stage == Stage::TessellationEval};" in glsl_source
spirv_set_source = (SRC / "shader_recompiler/backend/spirv/emit_spirv_context_get_set.cpp").read_text()
assert "return OutputAccessChain(ctx, ctx.output_f32, ctx.output_point_size);" in spirv_set_source
spirv_source = (SRC / "shader_recompiler/backend/spirv/spirv_emit_context.cpp").read_text()
assert "const std::vector<Id> copies(*invocations, *initializer);" in spirv_source
assert "initializer = ctx.ConstantComposite(type, copies);" in spirv_source
translate_source = (SRC / "shader_recompiler/frontend/maxwell/translate_program.cpp").read_text()
assert "void RemoveTessellationControlRasterOutputs(IR::Program& program) {" in translate_source
assert "RemoveTessellationControlRasterOutputs(program);" in translate_source
assert "shader_recompiler/frontend/maxwell/translate_program.cpp" in overrides
assert "core/file_sys/fssystem/fssystem_indirect_storage.cpp" in overrides
assert overrides == sorted(set(overrides))

# --- Lichii #3690: prefer a graphics+compute family that can also present ---
vulkan_header = (SRC / "video_core/vulkan_common/vulkan_device.h").read_text()
vulkan_source = (SRC / "video_core/vulkan_common/vulkan_device.cpp").read_text()
assert "struct QueueFamilies {" in vulkan_header
assert "QueueFamilies SelectQueueFamilies(std::span<const VkQueueFamilyProperties> families," in vulkan_header
assert "constexpr VkQueueFlags required = VK_QUEUE_GRAPHICS_BIT | VK_QUEUE_COMPUTE_BIT;" in vulkan_header
assert "family.queueCount > families[*result.graphics].queueCount" in vulkan_header
assert "const auto [graphics, present] = SelectQueueFamilies(" in vulkan_source
assert "Device lacks a queue supporting both graphics and compute" in vulkan_source
assert "present_family = *present;" in vulkan_source
assert "!::Eden::DevVulkan::disable_sparse;" in vulkan_source

# --- Lichii #3039: shutdown ends escalated nvhost waits and stops Host1x ---
core_header = (SRC / "core/core.h").read_text()
core_source = (SRC / "core/core.cpp").read_text()
nvhost_header = (SRC / "core/hle/service/nvdrv/devices/nvhost_ctrl.h").read_text()
nvhost_source = (SRC / "core/hle/service/nvdrv/devices/nvhost_ctrl.cpp").read_text()
host1x_header = (SRC / "video_core/host1x/host1x.h").read_text()
host1x_source = (SRC / "video_core/host1x/host1x.cpp").read_text()
assert "constexpr bool ResumesAfterStall(bool paused, bool stop_requested)" in core_header
assert "std::stop_token StopToken() const;" in core_header
assert "if (stop_event.stop_requested()) {" in core_source
assert "Core::ResumesAfterStall(IsPaused(), stop_event.stop_requested())" in core_source
assert "std::stop_token System::StopToken() const" in core_source
assert "host1x_core->StopDevices();" in core_source
assert "bool WaitHostStalled(Tegra::Host1x::SyncpointManager& manager" in nvhost_header
assert "manager.WaitHost(id, value, stop);\n    return manager.IsReadyHost(id, value);" in nvhost_header
assert "return manager.WaitHost(id, value, stop);" not in nvhost_header
assert "enum class Escalated { No, Reached, Stopped };" in nvhost_source
assert "case Escalated::Stopped:" in nvhost_source
assert "system.StopToken()," in nvhost_source
assert "void StopDevices();" in host1x_header
assert "std::mutex devices_mutex;" in host1x_header
assert "bool devices_stopped{};" in host1x_header
assert "void Host1x::StopDevices()" in host1x_source
assert "if (devices_stopped) {" in host1x_source

# --- Lichii #3538: control flow analysis stays inside the program size ---
env_header = (SRC / "shader_recompiler/environment.h").read_text()
flow_header = (SRC / "shader_recompiler/frontend/maxwell/control_flow.h").read_text()
flow_source = (SRC / "shader_recompiler/frontend/maxwell/control_flow.cpp").read_text()
shader_env_source = (SRC / "video_core/shader_environment.cpp").read_text()
assert "inline constexpr u32 MAX_PROGRAM_SIZE{0x100000};" in env_header
assert "virtual u32 ProgramSizeLimit() const" in env_header
assert "u32 program_size_limit{};" in flow_header
assert "program_size_limit{env_.ProgramSizeLimit()}" in flow_source
assert "const u32 distance{pc_offset < start_offset ? start_offset - pc_offset : pc_offset - start_offset};" in flow_source
assert "if (distance >= program_size_limit) {" in flow_source
assert "Program analysis reached {:#x}, outside {:#x} bytes from its start " in flow_source
assert "u32 FileEnvironment::ProgramSizeLimit() const" in shader_env_source
assert "return std::numeric_limits<u32>::max();" in shader_env_source

# --- Lichii #3541: failed bindless handle searches stay cached per block ---
texture_pass_source = (SRC / "shader_recompiler/ir_opt/texture_pass.cpp").read_text()
assert "std::unordered_set<const IR::Inst*> track_misses;" in env_header
assert "env.track_misses.find(key) != env.track_misses.end()" in texture_pass_source
assert "env.track_misses.insert(key);" in texture_pass_source
assert texture_pass_source.count("env.track_misses.clear();") == 2

# --- Lichii #3667: disable push descriptors on impacted Mesa ANV and Qualcomm ---
push_policy_source = (SRC / "video_core/vulkan_common/push_descriptor_policy.h").read_text()
assert "constexpr bool ShouldDisablePushDescriptors(VkDriverId driver_id, u32 driver_version)" in push_policy_source
assert "driver_id == VK_DRIVER_ID_QUALCOMM_PROPRIETARY" in push_policy_source
assert "driver_version == VK_MAKE_VERSION(512, 676, 53)" in push_policy_source
assert "driver_id == VK_DRIVER_ID_INTEL_OPEN_SOURCE_MESA" in push_policy_source
assert "ShouldDisablePushDescriptors(driver_id, properties.properties.driverVersion)" in vulkan_source
assert "Disabling push descriptors on Mesa ANV to avoid severe performance loss (#3618)" in vulkan_source

# --- Lichii #3680/#3699/#3673/#3687/#3695/#3698: dynarmic x64 and FP fixes ---
data_proc_source = (SRC / "dynarmic/src/dynarmic/backend/x64/emit_x64_data_processing.cpp").read_text()
assert "code.add(result, static_cast<u32>(args[1].GetImmediateS32()));" in data_proc_source
assert "code.sub(result, static_cast<u32>(args[1].GetImmediateS32()));" in data_proc_source
assert "const u32 mask = args[1].GetImmediateU32();" in data_proc_source
assert "code.mov(result.cvt32(), result.cvt32());" in data_proc_source
vector_source = (SRC / "dynarmic/src/dynarmic/backend/x64/emit_x64_vector.cpp").read_text()
assert "code.vinsertps(result, vec, elem, u8(index << 4));" in vector_source
assert "code.vmovsd(result, vec, elem);" in vector_source
vector_fp_source = (SRC / "dynarmic/src/dynarmic/backend/x64/emit_x64_vector_floating_point.cpp").read_text()
assert "bool TryEmitVectorCompare(BlockOfCode& code, EmitContext& ctx, IR::Inst* inst, Compare compare)" in vector_fp_source
assert "code.vcmpltps(result, b, a);" in vector_fp_source
recip_source = (SRC / "dynarmic/src/dynarmic/common/fp/op/FPRecipEstimate.cpp").read_text()
assert "const u64 index = 256 | ((op & Info::mantissa_mask) >> (width - 8));" in recip_source
rsqrt_source = (SRC / "dynarmic/src/dynarmic/common/fp/op/FPRSqrtEstimate.cpp").read_text()
assert "const u64 index = significand >> (exponent & 1);" in rsqrt_source
assert "dynarmic/src/dynarmic/common/fp/op/FPRecipEstimate.cpp" in overrides
assert "dynarmic/src/dynarmic/common/fp/op/FPRSqrtEstimate.cpp" in overrides

# --- Lichii #3688/#3696: AVX vector min/max and D-write GetQ reuse ---
assert "static void EmitAVXVectorMinMax(BlockOfCode& code, EmitContext& ctx, IR::Inst* inst)" in vector_fp_source
assert "FCODE(vmaxp)(result, a, b);" in vector_fp_source
assert "FCODE(vminp)(reverse, b, a);" in vector_fp_source
assert "EmitAVXVectorMinMax<fsize, is_max>(code, ctx, inst);" in vector_fp_source
assert "code.HasHostFeature(HostFeature::AVX) &&" in vector_fp_source
assert "!ctx.HasOptimization(OptimizationFlag::Unsafe_InaccurateNaN)" in vector_fp_source
opt_pass_source = (SRC / "dynarmic/src/dynarmic/ir/opt_passes.cpp").read_text()
assert "info.tracking_type == TrackingType::D && tracking_type == TrackingType::Q &&" in opt_pass_source
assert "info.register_value.GetInstRecursive()->GetOpcode() == IR::Opcode::VectorZeroUpper" in opt_pass_source
assert "get_inst->ReplaceUsesWith(info.register_value);" in opt_pass_source

# --- Lichii #3542: bound recursive and exponential call inlining ---
flow_path = SRC / "shader_recompiler/frontend/maxwell/structured_control_flow.cpp"
flow_header_path = SRC / "shader_recompiler/frontend/maxwell/structured_control_flow.h"
flow_source = flow_path.read_text()
flow_header = flow_header_path.read_text()
assert "CheckCalls(cfg);" in flow_source
assert "g_structured_blocks += function.blocks.size();" in flow_source
assert "static constexpr size_t MaxCallDepth{64};" in flow_source
assert "static constexpr u64 MaxInlinedBlocks{u64{1} << 17};" in flow_source
assert "StructuredBlocks LastStructuredBlocks()" in flow_source
assert "struct StructuredBlocks {" in flow_header
assert "[[nodiscard]] StructuredBlocks LastStructuredBlocks();" in flow_header
flow_checks = section(flow_source, "    /// What inlining every call of a function puts in the tree.",
                      "    void UpdateTreeUp(", "CheckCalls")
flow_fixture = r'''
#include <algorithm>
#include <cassert>
#include <cstdint>
#include <cstdio>
#include <exception>
#include <ranges>
#include <span>
#include <vector>
using u64 = std::uint64_t;
struct NotImplementedException : std::exception {
    template <typename... Args> explicit NotImplementedException(Args&&...) {}
    const char* what() const noexcept override { return "not implemented"; }
};
namespace Flow {
enum class EndClass { Call, Exit };
struct Location { u64 offset{}; u64 Offset() const { return offset; } };
struct Block { EndClass end_class{}; std::size_t function_call{}; };
struct Function { Location entrypoint{}; std::vector<Block> blocks; };
struct CFG {
    std::vector<Function> functions;
    std::span<Function> Functions() { return functions; }
};
} // namespace Flow
thread_local u64 g_checked_blocks{};
thread_local u64 g_structured_blocks{};
class GotoPass {
public:
__CHECKS__
    static constexpr size_t MaxCallDepth{64};
    static constexpr u64 MaxInlinedBlocks{u64{1} << 17};
};
int main() {
    Flow::CFG cfg;
    cfg.functions.resize(2);
    cfg.functions[0].blocks.push_back({Flow::EndClass::Call, 1});
    cfg.functions[1].blocks.push_back({Flow::EndClass::Exit, 0});
    GotoPass pass;
    pass.run(cfg);
    assert(g_checked_blocks == 2);
    // A direct self call is refused.
    Flow::CFG recursive;
    recursive.functions.resize(1);
    recursive.functions[0].blocks.push_back({Flow::EndClass::Call, 0});
    bool threw{};
    try { pass.run(recursive); } catch (const NotImplementedException&) { threw = true; }
    assert(threw);
    // A call chain deeper than MaxCallDepth is refused before inlining.
    Flow::CFG deep;
    deep.functions.resize(66);
    for (size_t i = 0; i < 65; ++i) {
        deep.functions[i].blocks.push_back({Flow::EndClass::Call, i + 1});
    }
    deep.functions[65].blocks.push_back({Flow::EndClass::Exit, 0});
    threw = false;
    try { pass.run(deep); } catch (const NotImplementedException&) { threw = true; }
    assert(threw);
    // A short program whose calls multiply copies is refused by the block budget.
    Flow::CFG exponential;
    exponential.functions.resize(18);
    for (size_t i = 0; i < 17; ++i) {
        exponential.functions[i].blocks.push_back({Flow::EndClass::Call, i + 1});
        exponential.functions[i].blocks.push_back({Flow::EndClass::Call, i + 1});
    }
    exponential.functions[17].blocks.push_back({Flow::EndClass::Exit, 0});
    threw = false;
    try { pass.run(exponential); } catch (const NotImplementedException&) { threw = true; }
    assert(threw);
    std::puts("NS2_STRUCTURED_INLINING_BOUNDS_HOST_PASS");
    return 0;
}
'''.replace("__CHECKS__", flow_checks.replace("\n    ", "\n    "))
flow_fixture = flow_fixture.replace("    void CheckCalls(Flow::CFG& cfg)",
    "    void run(Flow::CFG& cfg) { g_checked_blocks = 0; g_structured_blocks = 0; CheckCalls(cfg); }\n    void CheckCalls(Flow::CFG& cfg)", 1)
compile_and_run("structured-inline-bounds", flow_fixture)

# --- Lichii #3461: declare SPIR-V image capabilities from declared types ---
assert "bool NeedsExtendedFormats(spv::ImageFormat format)" in context
assert "bool Is1D(TextureType type)" in context
assert "AddCapability(spv::Capability::ImageBuffer);" in context
assert context.count("AddCapability(spv::Capability::StorageImageExtendedFormats);") >= 2
assert "AddCapability(spv::Capability::Sampled1D);" in context
assert "AddCapability(spv::Capability::Image1D);" in context
spirv_helpers = section(context, "bool NeedsExtendedFormats(spv::ImageFormat format) {\n",
                        "\n}\n", "NeedsExtendedFormats")
spirv_helpers = "bool NeedsExtendedFormats(spv::ImageFormat format) {\n" + spirv_helpers + "\n}\n"
spirv_helpers += "bool Is1D(TextureType type) {" + section(
    context, "bool Is1D(TextureType type) {\n", "\n}\n", "Is1D") + "\n}\n"
spirv_caps_fixture = r'''
#include <cassert>
#include <cstdio>
namespace spv {
enum class ImageFormat {
    Unknown, Rgba32f, Rgba16f, R32f, Rgba8, Rgba8Snorm, Rgba32i, Rgba16i, Rgba8i, R32i,
    Rgba32ui, Rgba16ui, Rgba8ui, R32ui,
    Rg32f, Rg16f, R11fG11fB10f, R16f, Rgba16, Rgb10A2, Rg16, Rg8, R16, R8,
    Rgba16Snorm, Rg16Snorm, Rg8Snorm, R16Snorm, R8Snorm,
    Rg32i, Rg16i, Rg8i, R16i, R8i, Rgb10a2ui, Rg32ui, Rg16ui, Rg8ui, R16ui, R8ui
};
} // namespace spv
enum class TextureType {
    Color1D, ColorArray1D, Color2D, ColorArray2D, Color3D, ColorCube, ColorArrayCube,
    Buffer, Color2DRect
};
__HELPERS__
int main() {
    using spv::ImageFormat;
    assert(NeedsExtendedFormats(ImageFormat::Rg32ui));
    assert(NeedsExtendedFormats(ImageFormat::R8i));
    assert(NeedsExtendedFormats(ImageFormat::R16ui));
    assert(NeedsExtendedFormats(ImageFormat::Rg32i));
    assert(!NeedsExtendedFormats(ImageFormat::Unknown));
    assert(!NeedsExtendedFormats(ImageFormat::Rgba32f));
    assert(!NeedsExtendedFormats(ImageFormat::R32ui));
    assert(Is1D(TextureType::Color1D));
    assert(Is1D(TextureType::ColorArray1D));
    assert(!Is1D(TextureType::Color2D));
    assert(!Is1D(TextureType::Buffer));
    std::puts("NS2_SPIRV_DECLARED_CAPS_HOST_PASS");
}
'''.replace("__HELPERS__", spirv_helpers)
compile_and_run("spirv-declared-caps", spirv_caps_fixture)

# --- Lichii #3465: storage image sampled type follows the declared format ---
image_source = (SHADER / "backend/spirv/emit_spirv_image.cpp").read_text()
assert "struct StorageImage {" in image_source
assert "StorageImage Image(EmitContext& ctx, const IR::Value& index, IR::TextureInstInfo info)" in image_source
assert image_source.count("return {image, def.is_integer, def.is_signed};") == 2
assert "const Id result_type{is_signed ? ctx.S32[4] : is_integer ? ctx.U32[4] : ctx.F32[4]};" in image_source
assert "if (!is_integer || is_signed) {" in image_source
assert "if (is_signed) {\n        color = ctx.OpBitcast(ctx.S32[4], color);" in image_source
assert "bool is_signed{};" in header
assert header.count("bool is_signed{};") >= 2
assert "enum class StorageSampled { Float, Unsigned, Signed };" in context
assert "StorageSampled StorageSampledOf(ImageFormat format, bool view_is_integer)" in context
assert "Id StorageSampledType(const EmitContext& ctx, StorageSampled sampled)" in context
assert context.count(".is_signed = sampled == StorageSampled::Signed,") >= 2
sampled_fn = "StorageSampled StorageSampledOf(ImageFormat format, bool view_is_integer) {\n" + section(
    context, "StorageSampled StorageSampledOf(ImageFormat format, bool view_is_integer) {\n",
    "\n}\n", "StorageSampledOf") + "\n}\n"
sampled_fixture = r'''
#include <cassert>
#include <cstdio>
enum class ImageFormat {
    Typeless, R8_UINT, R8_SINT, R16_UINT, R16_SINT, R32_UINT, R32G32_UINT, R32G32B32A32_UINT
};
enum class StorageSampled { Float, Unsigned, Signed };
__FN__
int main() {
    assert(StorageSampledOf(ImageFormat::R8_SINT, true) == StorageSampled::Signed);
    assert(StorageSampledOf(ImageFormat::R16_SINT, true) == StorageSampled::Signed);
    assert(StorageSampledOf(ImageFormat::R8_UINT, true) == StorageSampled::Unsigned);
    assert(StorageSampledOf(ImageFormat::R32G32_UINT, true) == StorageSampled::Unsigned);
    assert(StorageSampledOf(ImageFormat::Typeless, false) == StorageSampled::Float);
    assert(StorageSampledOf(ImageFormat::Typeless, true) == StorageSampled::Unsigned);
    std::puts("NS2_STORAGE_IMAGE_SAMPLED_HOST_PASS");
}
'''.replace("__FN__", sampled_fn)
compile_and_run("storage-image-sampled", sampled_fixture)

# --- Lichii #3469/#3466/#3473: barrier scope, 2D gradient, tessellation inputs ---
spirv_barriers = (SHADER / "backend/spirv/emit_spirv_barriers.cpp").read_text()
glsl_barriers = (SHADER / "backend/glsl/emit_glsl_barriers.cpp").read_text()
glasm_barriers = (SHADER / "backend/glasm/emit_glasm_barriers.cpp").read_text()
assert "spv::Scope WorkgroupMemoryScope(const EmitContext& ctx)" in spirv_barriers
assert "case Stage::Task:\n    case Stage::Mesh:\n        return spv::Scope::Workgroup;" in spirv_barriers
assert "if (ctx.stage == Stage::TessellationControl && !ctx.requires_coherent_global_memory &&" in spirv_barriers
assert "ctx.OpControlBarrier(ctx.Const(static_cast<u32>(execution)), invocation, ctx.u32_zero_value);" in spirv_barriers
assert "MemoryBarrier(ctx, WorkgroupMemoryScope(ctx));" in spirv_barriers
assert 'ctx.stage == Stage::Compute ? "groupMemoryBarrier();" : "memoryBarrier();"' in glsl_barriers
assert "if (ctx.info.requires_coherent_global_memory) {" in glsl_barriers
assert 'ctx.stage == Stage::Compute ? "MEMBAR.CTA;" : "MEMBAR;"' in glasm_barriers
assert "if (ctx.info.requires_coherent_global_memory) {" in glasm_barriers
assert "shader_recompiler/shader_info.h" in glsl_barriers and "shader_recompiler/shader_info.h" in glasm_barriers
glsl_image_source = (SHADER / "backend/glsl/emit_glsl_image.cpp").read_text()
assert "vec2({}.xz),vec2({}.yw)" in glsl_image_source
assert "vec2({}.xz),vec2({}.yz)" not in glsl_image_source
glsl_get_set_source = (SHADER / "backend/glsl/emit_glsl_context_get_set.cpp").read_text()
assert "const bool is_array{IsInputArray(ctx.stage)};" in glsl_get_set_source
glsl_context_source = (SHADER / "backend/glsl/glsl_emit_context.cpp").read_text()
assert "const bool is_array{!InputArrayDecorator(stage).empty()};" in glsl_context_source
for path in ("shader_recompiler/backend/glasm/emit_glasm_barriers.cpp",
             "shader_recompiler/backend/glsl/emit_glsl_barriers.cpp",
             "shader_recompiler/backend/glsl/emit_glsl_context_get_set.cpp",
             "shader_recompiler/backend/glsl/emit_glsl_image.cpp",
             "shader_recompiler/backend/glsl/glsl_emit_context.cpp",
             "shader_recompiler/backend/spirv/emit_spirv_barriers.cpp"):
    assert path in overrides
barrier_fn = "spv::Scope WorkgroupMemoryScope(const EmitContext& ctx) {" + section(
    spirv_barriers, "spv::Scope WorkgroupMemoryScope(const EmitContext& ctx) {",
    "\n}\n", "WorkgroupMemoryScope") + "\n}\n"
barrier_fixture = r'''
#include <cassert>
#include <cstdio>
enum class Stage {
    VertexB, TessellationControl, TessellationEval, Geometry, Fragment, Compute, VertexA, Task, Mesh
};
namespace spv { enum class Scope { Device, Workgroup }; }
struct EmitContext { Stage stage; };
namespace Shader::Backend::SPIRV {
__FN__
}
int main() {
    using Shader::Backend::SPIRV::WorkgroupMemoryScope;
    using spv::Scope;
    assert(WorkgroupMemoryScope({Stage::VertexB}) == Scope::Device);
    assert(WorkgroupMemoryScope({Stage::TessellationControl}) == Scope::Device);
    assert(WorkgroupMemoryScope({Stage::TessellationEval}) == Scope::Device);
    assert(WorkgroupMemoryScope({Stage::Geometry}) == Scope::Device);
    assert(WorkgroupMemoryScope({Stage::Fragment}) == Scope::Device);
    assert(WorkgroupMemoryScope({Stage::VertexA}) == Scope::Device);
    assert(WorkgroupMemoryScope({Stage::Compute}) == Scope::Workgroup);
    assert(WorkgroupMemoryScope({Stage::Task}) == Scope::Workgroup);
    assert(WorkgroupMemoryScope({Stage::Mesh}) == Scope::Workgroup);
    std::puts("NS2_BARRIER_SCOPE_HOST_PASS");
}
'''.replace("__FN__", barrier_fn)
compile_and_run("barrier-scope", barrier_fixture)

# --- Lichii #3468: F2I operand range and saturation ----------------------------
f2i_conv_source = (SRC / "shader_recompiler/frontend/maxwell/translate/impl/floating_point_conversion_integer.cpp").read_text()
assert "#include <optional>" in f2i_conv_source
assert "std::optional<IR::U1> at_limit;" in f2i_conv_source
assert "const bool f64_i64{f2i.dest_format == DestFormat::I64 && f2i.src_format == SrcFormat::F64};" in f2i_conv_source
assert "const f64 f64_i64_limit{is_signed ? 0x1p63 : 0x1p64};" in f2i_conv_source
assert "const auto clamp_f32 = [&](IR::F32 value) -> IR::F32 {" in f2i_conv_source
assert "const f32 limit{is_64 ? (is_signed ? 0x1p63f : 0x1p64f) : (is_signed ? 0x1p31f : 0x1p32f)};" in f2i_conv_source
assert "const f32 below_limit{is_64 ? (is_signed ? 0x1.fffffep62f : 0x1.fffffep63f)" in f2i_conv_source
assert "at_limit = v.ir.FPGreaterThanEqual(value, v.ir.Imm32(limit));" in f2i_conv_source
assert "intermediate = clamp_f32(v.ir.FPConvert(32, IR::F16{rounded_value}));" in f2i_conv_source
assert "intermediate = clamp_f32(IR::F32{rounded_value});" in f2i_conv_source
assert "at_limit = v.ir.FPGreaterThanEqual(rounded, v.ir.Imm64(f64_i64_limit));" in f2i_conv_source
assert "const f64 below_limit{is_signed ? 0x1.fffffffffffffp62 : 0x1.fffffffffffffp63};" in f2i_conv_source
assert "result = IR::U64{v.ir.Select(*at_limit, v.ir.Imm64(saturated), result)};" in f2i_conv_source
assert "result = IR::U32{v.ir.Select(*at_limit, v.ir.Imm32(saturated), result)};" in f2i_conv_source
assert "BitField<45, 1, u64> neg;" in f2i_conv_source
assert "BitField<49, 1, u64> abs;" in f2i_conv_source
assert "FPAbsNeg(src_a, f2i.abs != 0, f2i.neg != 0)" in f2i_conv_source
assert "const bool unsigned_f32_i64{f2i.dest_format == DestFormat::I64 &&" in f2i_conv_source
assert "v.ir.Imm32(unsigned_f32_i64 ? 0x1.fffffep63f : static_cast<f32>(max_bound))" in f2i_conv_source
assert "v.ir.FPGreaterThanEqual(op_a, v.ir.Imm32(0x1p64f))" in f2i_conv_source
assert "if (f2i.dest_format != DestFormat::I8) {" in f2i_conv_source
dest_enum = "enum class DestFormat : u64 {" + section(
    f2i_conv_source, "enum class DestFormat : u64 {", "\n};\n", "DestFormat") + "\n};\n"
clamp_bounds_fn = "std::pair<f64, f64> ClampBounds(DestFormat format, bool is_signed) {" + section(
    f2i_conv_source, "std::pair<f64, f64> ClampBounds(DestFormat format, bool is_signed) {",
    "\n}\n", "ClampBounds") + "\n}\n"
clamp_f32_fn = "const auto clamp_f32 = [&](IR::F32 value) -> IR::F32 {" + section(
    f2i_conv_source, "const auto clamp_f32 = [&](IR::F32 value) -> IR::F32 {",
    "\n    };\n", "clamp_f32") + "\n    };\n"
f2i_range_fixture = r'''
#include <cassert>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <limits>
#include <optional>
#include <utility>
using f32 = float;
using f64 = double;
using s8 = std::int8_t;
using u8 = std::uint8_t;
using s16 = std::int16_t;
using s32 = std::int32_t;
using s64 = std::int64_t;
using u16 = std::uint16_t;
using u32 = std::uint32_t;
using u64 = std::uint64_t;
struct NotImplementedException {
    template <typename... Args>
    NotImplementedException(const char*, Args&&...) {}
};
__DEST_ENUM__
__CLAMP_BOUNDS__
namespace IR {
struct U1 { bool v{}; };
struct F32 { f32 v{}; };
}
struct IREmitter {
    IR::F32 Imm32(f32 v) { return {v}; }
    IR::U1 FPIsNan(IR::F32 v) { return {std::isnan(v.v)}; }
    IR::U1 FPGreaterThanEqual(IR::F32 a, IR::F32 b) { return {a.v >= b.v}; }
    IR::U1 LogicalOr(IR::U1 a, IR::U1 b) { return {a.v || b.v}; }
    IR::F32 Select(IR::U1 c, IR::F32 a, IR::F32 b) { return c.v ? a : b; }
    IR::F32 FPClamp(IR::F32 v, IR::F32 lo, IR::F32 hi) {
        return {v.v < lo.v ? lo.v : (v.v > hi.v ? hi.v : v.v)};
    }
};
int main() {
    DestFormat dest_format{DestFormat::I32};
    bool is_signed{true};
    f64 max_bound{};
    f64 min_bound{};
    struct V { IREmitter ir; } v;
    struct F2IFields { DestFormat dest_format; } f2i{dest_format};
    std::optional<IR::U1> at_limit;
__CLAMP_FN__
    auto run = [&](DestFormat d, bool s, f32 in, f32& out, bool& at) {
        dest_format = d;
        is_signed = s;
        f2i.dest_format = d;
        const auto bounds = ClampBounds(d, s);
        max_bound = bounds.first;
        min_bound = bounds.second;
        at_limit.reset();
        out = clamp_f32(IR::F32{in}).v;
        at = at_limit && at_limit->v;
    };
    f32 out{};
    bool at{};
    const f32 inf = std::numeric_limits<f32>::infinity();
    run(DestFormat::I32, true, inf, out, at);
    assert(at && out == 0.0f);
    run(DestFormat::I32, true, 0x1p31f, out, at);
    assert(at && out == 0.0f);
    run(DestFormat::I32, true, 0x1.fffffep30f, out, at);
    assert(!at && out == 0x1.fffffep30f);
    run(DestFormat::I32, true, -inf, out, at);
    assert(!at && out == static_cast<f32>(-2147483648.0));
    run(DestFormat::I32, true, std::numeric_limits<f32>::quiet_NaN(), out, at);
    assert(!at && out == 0.0f);
    run(DestFormat::I32, false, 0x1p32f, out, at);
    assert(at && out == 0.0f);
    run(DestFormat::I32, false, 0x1.fffffep31f, out, at);
    assert(!at && out == 0x1.fffffep31f);
    run(DestFormat::I64, true, 0x1p63f, out, at);
    assert(at && out == 0.0f);
    run(DestFormat::I64, true, 0x1.fffffep62f, out, at);
    assert(!at && out == 0x1.fffffep62f);
    run(DestFormat::I64, false, 0x1p64f, out, at);
    assert(at && out == 0.0f);
    run(DestFormat::I64, false, 0x1.fffffep63f, out, at);
    assert(!at && out == 0x1.fffffep63f);
    run(DestFormat::I16, true, inf, out, at);
    assert(!at && out == 32767.0f);
    run(DestFormat::I16, true, std::numeric_limits<f32>::quiet_NaN(), out, at);
    assert(!at && out == -32768.0f);
    run(DestFormat::I16, false, inf, out, at);
    assert(!at && out == 65535.0f);
    // 8-bit destinations use the dedicated F16/F32/F64 clamp branches, not clamp_f32.
    f64 double_limit{};
    run(DestFormat::I64, true, 0.0f, out, at);
    double_limit = 0x1.fffffffffffffp62;
    assert(static_cast<u64>(double_limit) <= static_cast<u64>((std::numeric_limits<std::int64_t>::max)()));
    assert(double_limit < 0x1p63);
    std::puts("NS2_F2I_RANGE_HOST_PASS");
}
'''.replace("__DEST_ENUM__", dest_enum).replace("__CLAMP_BOUNDS__", clamp_bounds_fn).replace(
    "__CLAMP_FN__", clamp_f32_fn)
compile_and_run("f2i-range", f2i_range_fixture)

# --- Lichii #3113: archive extraction refuses escaping symlinks ----------------
qt_compress_source = (SRC / "qt_common/util/compress.cpp").read_text()
assert "QString ResolveParentInside(const QString& absFilePath, const QString& rootCanonical) {" in qt_compress_source
assert "bool SymlinkTargetInside(const QString& resolvedParent, const QString& target," in qt_compress_source
assert "const QString rootCanonical = QDir(absCleanDir).canonicalPath();" in qt_compress_source
assert "const QString resolvedParent = rootCanonical.isEmpty()" in qt_compress_source
assert "if (resolvedParent.isEmpty() || QFileInfo(absFilePath).isSymLink()) {" in qt_compress_source
assert "if (zip.getCurrentFileInfo(&entryInfo) && entryInfo.isSymbolicLink()) {" in qt_compress_source
assert "entryInfo.uncompressedSize > 4096" in qt_compress_source
assert "if (seen_name) {" in qt_compress_source
assert "return resolved == rootCanonical || resolved.startsWith(rootCanonical + QLatin1Char('/'));" in qt_compress_source
assert "qt_common/util/compress.cpp" in overrides
assert overrides == sorted(set(overrides))

# --- Lichii #3537: texture index word emitted before its texture instruction ---
texture_pass_source = (SRC / "shader_recompiler/ir_opt/texture_pass.cpp").read_text()
assert "class EmissionOrder {" in texture_pass_source
assert "thread_local const IR::Program* g_program{};" in texture_pass_source
assert "thread_local std::optional<EmissionOrder> g_emission_order;" in texture_pass_source
assert "bool DynamicOffsetEmittedBefore(const ConstBufferAddr& addr, const IR::Inst& inst) {" in texture_pass_source
assert "return g_emission_order->Before(addr.dynamic_offset.InstRecursive(), &inst);" in texture_pass_source
assert "if (track_addr && DynamicOffsetEmittedBefore(*track_addr, inst)) {" in texture_pass_source
assert texture_pass_source.count("g_emission_order.reset();") == 2
assert "shader_recompiler/ir_opt/texture_pass.cpp" in overrides
assert overrides == sorted(set(overrides))
emission_order_cls = "class EmissionOrder {" + section(
    texture_pass_source, "class EmissionOrder {", "\n};\n", "EmissionOrder") + "\n};\n"
emission_order_fixture = r'''
#include <cassert>
#include <cstddef>
#include <cstdio>
#include <unordered_map>
#include <vector>
namespace IR {
struct Inst {};
struct Block {
    std::vector<Inst> insts;
    const std::vector<Inst>& Instructions() const { return insts; }
};
struct Program {
    std::vector<const Block*> blocks;
};
}
__CLASS__
int main() {
    IR::Block first{};
    IR::Block second{};
    first.insts.resize(2);
    second.insts.resize(2);
    IR::Program program{};
    program.blocks = {&first, &second};
    const EmissionOrder order{program};
    assert(order.Before(&first.insts[0], &first.insts[1]));
    assert(order.Before(&first.insts[1], &second.insts[0]));
    assert(!order.Before(&second.insts[0], &first.insts[0]));
    assert(!order.Before(&first.insts[0], &first.insts[0]));
    IR::Inst unknown{};
    assert(!order.Before(&unknown, &first.insts[0]));
    assert(!order.Before(&first.insts[0], &unknown));
    std::puts("NS2_TEXTURE_EMISSION_ORDER_HOST_PASS");
}
'''.replace("__CLASS__", emission_order_cls)
compile_and_run("texture-emission-order", emission_order_fixture)

# --- Lichii #3685: unread atomic float adds are summed over the subgroup first ---
emit_spirv_source = (SHADER / "backend/spirv/emit_spirv.cpp").read_text()
emit_atomic_source = (SHADER / "backend/spirv/emit_spirv_atomic.cpp").read_text()
emit_instructions_h = (SHADER / "backend/spirv/emit_spirv_instructions.h").read_text()
emit_context_source = (SHADER / "backend/spirv/spirv_emit_context.cpp").read_text()
emit_context_h = (SHADER / "backend/spirv/spirv_emit_context.h").read_text()
profile_h = (SHADER / "profile.h").read_text()
pipeline_cache_source = (SRC / "video_core/renderer_vulkan/vk_pipeline_cache.cpp").read_text()
assert "if (it->second == spv::Op::OpGroupNonUniformFAdd)" in emit_spirv_source
assert "code[offset + 4] = static_cast<u32>(spv::GroupOperation::Reduce);" in emit_spirv_source
assert "Id EmitStorageAtomicAddF32(EmitContext& ctx, IR::Inst* inst, const IR::Value& binding," in emit_instructions_h
assert "Context& ctx, IR::Inst* inst, const IR::Value& binding" in emit_atomic_source
assert "const bool subgroup{ctx.f32_add_subgroup.value != 0 && !inst->HasUses()};" in emit_atomic_source
assert "subgroup ? ctx.f32_add_subgroup : ctx.f32_add_cas" in emit_atomic_source
assert "Id SubgroupF32Add(EmitContext& ctx, Id cas_loop, Id array_pointer)" in emit_context_source
assert "ctx.OpGroupNonUniformAllEqual(ctx.U1, scope, index)" in emit_context_source
assert "ctx.OpGroupNonUniformShuffleXor(ctx.F32[1], scope, value, value)" in emit_context_source
assert "ctx.opcode_rewrites.emplace_back(sum.value, spv::Op::OpGroupNonUniformFAdd);" in emit_context_source
assert "ctx.OpGroupNonUniformBallotFindLSB(ctx.U32[1], scope, active)" in emit_context_source
assert "ctx.OpLoad(ctx.U32[1], ctx.subgroup_local_invocation_id)" in emit_context_source
assert "has_unread_storage_f32_add = std::ranges::any_of" in emit_context_source
assert "inst.GetOpcode() == IR::Opcode::StorageAtomicAddF32 && !inst.HasUses()" in emit_context_source
assert "profile.SupportsSubgroupStage(stage) && profile.support_vote" in emit_context_source
assert "AddCapability(spv::Capability::GroupNonUniformArithmetic);" in emit_context_source
assert "f32_add_subgroup = SubgroupF32Add(*this, f32_add_cas, storage_types.U32.array);" in emit_context_source
assert "Id f32_add_subgroup{};" in emit_context_h
assert "bool has_unread_storage_f32_add{};" in emit_context_h
assert "bool support_subgroup_ballot{};" in profile_h
assert "bool support_subgroup_arithmetic{};" in profile_h
assert "device.IsSubgroupFeatureSupported(VK_SUBGROUP_FEATURE_BALLOT_BIT)" in pipeline_cache_source
assert "device.IsSubgroupFeatureSupported(VK_SUBGROUP_FEATURE_ARITHMETIC_BIT)" in pipeline_cache_source
assert 'std::getenv("EDEN_NX2_NO_SUBGROUP_FADD") == nullptr' in pipeline_cache_source
for name in ("shader_recompiler/backend/spirv/emit_spirv.cpp",
             "shader_recompiler/backend/spirv/emit_spirv_atomic.cpp",
             "shader_recompiler/backend/spirv/spirv_emit_context.cpp",
             "video_core/renderer_vulkan/vk_pipeline_cache.cpp"):
    assert name in overrides, name
assert overrides == sorted(set(overrides))
rewrite_opcodes_fn = "void RewriteOpcodes(std::vector<u32>& code, std::span<const std::pair<u32, spv::Op>> rewrites) {" + section(
    emit_spirv_source,
    "void RewriteOpcodes(std::vector<u32>& code, std::span<const std::pair<u32, spv::Op>> rewrites) {",
    "\n}\n", "RewriteOpcodes") + "\n}\n"
subgroup_fadd_fixture = r"""
#include <algorithm>
#include <cassert>
#include <cstdint>
#include <cstdio>
#include <span>
#include <utility>
#include <vector>
using u32 = std::uint32_t;
namespace spv {
enum class Op : u32 {
    OpNop = 0,
    OpGroupNonUniformShuffleXor = 0xffff,
    OpGroupNonUniformQuadBroadcast = 0xfffe,
    OpGroupNonUniformFAdd = 0x1234,
};
enum class GroupOperation : u32 { Reduce = 0, InclusiveScan = 1 };
}
__REWRITE_OPCODES__
int main() {
    auto make = [](u32 result_id, spv::Op op, u32 value, u32 mask) {
        return std::vector<u32>{0x07230203u, 0, 0, 0, 0,
                                (6u << 16) | static_cast<u32>(op),
                                1u, result_id, 3u, value, mask};
    };
    const std::pair<u32, spv::Op> rewrite{7u, spv::Op::OpGroupNonUniformFAdd};
    auto code = make(7u, spv::Op::OpGroupNonUniformShuffleXor, 9u, 11u);
    RewriteOpcodes(code, std::span(&rewrite, 1));
    assert((code[5] & 0xffffu) == static_cast<u32>(spv::Op::OpGroupNonUniformFAdd));
    assert((code[5] >> 16) == 6u);
    assert(code[6] == 1u && code[7] == 7u && code[8] == 3u);
    assert(code[9] == static_cast<u32>(spv::GroupOperation::Reduce));
    assert(code[10] == 11u);
    auto other = make(8u, spv::Op::OpGroupNonUniformShuffleXor, 9u, 11u);
    const auto other_before = other;
    RewriteOpcodes(other, std::span(&rewrite, 1));
    assert(other == other_before);
    const std::pair<u32, spv::Op> broadcast{7u, spv::Op::OpNop};
    auto quad = make(7u, spv::Op::OpGroupNonUniformQuadBroadcast, 9u, 11u);
    RewriteOpcodes(quad, std::span(&broadcast, 1));
    assert((quad[5] & 0xffffu) == static_cast<u32>(spv::Op::OpNop));
    assert(quad[9] == 9u);
    RewriteOpcodes(quad, std::span<const std::pair<u32, spv::Op>>());
    std::puts("NS2_SUBGROUP_FADD_HOST_PASS");
}
""".replace("__REWRITE_OPCODES__", rewrite_opcodes_fn)
compile_and_run("subgroup-fadd", subgroup_fadd_fixture)

# --- Lichii #3676: A64 vector FP arithmetic propagates NaNs like ARM ---
vector_fp_arith_source = (SRC / "dynarmic/src/dynarmic/backend/x64/emit_x64_vector_floating_point.cpp").read_text()
assert "void EmitInlineVectorNaNFixup(BlockOfCode& code, Xbyak::Xmm result, Xbyak::Xmm xmm_a, Xbyak::Xmm xmm_b)" in vector_fp_arith_source
assert "void EmitThreeOpVectorArith(BlockOfCode& code, EmitContext& ctx, IR::Inst* inst, VexFn vex_fn, SseFn sse_fn)" in vector_fp_arith_source
assert "EmitInlineVectorNaNFixup<fsize>(code, result, xmm_a, xmm_b);" in vector_fp_arith_source
assert "FCODE(vcmpunordp)(xmm0, result, result);" in vector_fp_arith_source
assert "code.vptest(xmm0, xmm0);" in vector_fp_arith_source
assert "FCODE(vblendvp)(result, result, t2, t1);" in vector_fp_arith_source
assert "code.vpslld(t1, t1, 9);" in vector_fp_arith_source
assert "code.vpsllq(t1, t1, 12);" in vector_fp_arith_source
assert "EmitThreeOpVectorArith<32>(" in vector_fp_arith_source
assert "EmitThreeOpVectorArith<64>(" in vector_fp_arith_source
assert "c.vaddps(d, a, b);" in vector_fp_arith_source
assert "c.vsubps(d, a, b);" in vector_fp_arith_source
assert "c.vmulps(d, a, b);" in vector_fp_arith_source
assert "c.vdivps(d, a, b);" in vector_fp_arith_source
assert "c.vaddpd(d, a, b);" in vector_fp_arith_source
assert "c.vsubpd(d, a, b);" in vector_fp_arith_source
assert "c.vmulpd(d, a, b);" in vector_fp_arith_source
assert "c.vdivpd(d, a, b);" in vector_fp_arith_source
assert "!ctx.FPCR(fpcr_controlled).DN() && !ctx.HasOptimization(OptimizationFlag::Unsafe_InaccurateNaN)" in vector_fp_arith_source
assert "ctx.reg_alloc.DefineValue(code, inst, result);" in vector_fp_arith_source
assert "dynarmic/src/dynarmic/backend/x64/emit_x64_vector_floating_point.cpp" in overrides
# --- Lichii #3275/#3280/#3283/#3284/#3270/#3256: bounded command/service/common paths ---
jit_context_source = (SRC / "core/hle/service/jit/jit_context.cpp").read_text()
assert jit_context_source.count("vaddr > local_memory.size() || sizeof(T) > local_memory.size() - vaddr") == 2
assert "// Not `vaddr + sizeof(T) > size`: that addition wraps for addresses near 2^64." in jit_context_source
bit_util_source = (SRC / "common/bit_util.h").read_text()
assert "if (value == T(0)) {\n        return T(1);\n    }" in bit_util_source
assert "if (value > T(1ULL) << (sizeof(T) * CHAR_BIT - 1)) {\n        return T(0);\n    }" in bit_util_source
msgpack_cpp = (SRC / "core/hle/service/bcat/news/msgpack.cpp").read_text()
msgpack_h = (SRC / "core/hle/service/bcat/news/msgpack.h").read_text()
assert "static constexpr size_t MaxSkipDepth = 64;" in msgpack_h
assert "if (skip_depth >= MaxSkipDepth) {\n        return Fail(\"container nesting too deep\");\n    }" in msgpack_cpp
assert msgpack_cpp.count("--skip_depth;") == 2
fixed_point_source = (SRC / "common/fixed_point.h").read_text()
assert "using unsigned_next_type = std::make_unsigned_t<next_type>;" in fixed_point_source
assert "static_cast<unsigned_next_type>(lhs.to_raw()) *" in fixed_point_source
assert "const unsigned_type x1 = static_cast<unsigned_type>(a_hi) * static_cast<unsigned_type>(b_hi);" in fixed_point_source
multi_wait_source = (SRC / "core/hle/service/os/multi_wait.cpp").read_text()
assert "for (; it != m_wait_list.end() && num_objects < Kernel::Svc::ArgumentHandleCountMax; it++)" in multi_wait_source
assert "LOG_ERROR(Service, \"MultiWait has more than {} holders; excess holders are not waited on\"," in multi_wait_source
audio_system_source = (SRC / "audio_core/renderer/system.cpp").read_text()
assert "if (node_id_base >= voice_context.GetCount()) {\n            break;\n        }" in audio_system_source
for required in (
    "core/hle/service/jit/jit_context.cpp",
    "core/hle/service/bcat/news/msgpack.cpp",
    "core/hle/service/os/multi_wait.cpp",
    "audio_core/renderer/system.cpp",
):
    assert required in overrides

# --- Lichii #3279/#3262/#3276/#3261/#3282/#3264: bounded GPU, codec, input, display paths ---
buffer_cache_source = (SRC / "video_core/buffer_cache/buffer_cache.h").read_text()
assert "// Headroom belongs on the side that just grew: a forward stream appends again" in buffer_cache_source
assert "if (expands_right) {\n                expand_end(CACHING_PAGESIZE * 128);\n            }" in buffer_cache_source
assert "if (expands_left) {\n                expand_begin(CACHING_PAGESIZE * 128);\n            }" in buffer_cache_source
decoders_source = (SRC / "video_core/textures/decoders.cpp").read_text()
assert "Common::AlignUpLog2(static_cast<std::size_t>(width) * bytes_per_pixel," in decoders_source
assert "return static_cast<std::size_t>(width) * height * depth * bytes_per_pixel;" in decoders_source
amiibo_source = (SRC / "input_common/drivers/virtual_amiibo.cpp").read_text()
assert "memcpy(nfc_data.data(), data.data(), (std::min)(data.size_bytes(), nfc_data.size()));" in amiibo_source
vp9_source = (SRC / "video_core/host1x/codecs/vp9.cpp").read_text()
assert "std::clamp(current_frame_info.log2_tile_cols, min_tile_cols_log2, max_tile_cols_log2)" in vp9_source
assert "if (log2_tile_cols < max_tile_cols_log2) {" in vp9_source
vi_source = (SRC / "core/hle/service/vi/application_display_service.cpp").read_text()
assert "R_UNLESS(width > 0 && height > 0, ResultOperationFailed);" in vi_source
assert "const u64 texel_count = static_cast<u64>(width) * static_cast<u64>(height);" in vi_source
assert "const u64 texture_size = texel_count * 4;" in vi_source
blitter_source = (SRC / "video_core/engines/sw_blitter/blitter.cpp").read_text()
assert "if (src_extent_x == 0 || src_extent_y == 0 || dst_extent_x == 0 || dst_extent_y == 0) {" in blitter_source
assert "if (src_extent_x > src.width || src_extent_y > src.height || dst_extent_x > dst.width ||" in blitter_source
assert "input_common/drivers/virtual_amiibo.cpp" in overrides

# --- Lichii #3247/#3248/#3249/#3251/#3252/#3253/#3254/#3255/#3257: bounded audio renderer ids and sections ---
info_updater_source = (SRC / "audio_core/renderer/behavior/info_updater.cpp").read_text()
assert "if (in_param.id >= voice_count || in_param.channel_count == 0 ||" in info_updater_source
assert "in_param.channel_count > MaxChannels ||" in info_updater_source
assert "in_param.channel_resource_ids[channel] >= voice_context.GetStateCount()" in info_updater_source
assert "params.mix_id < 0 || params.mix_id >= mix_context.GetCount()" in info_updater_source
assert "params.dest_mix_id != UnusedMixId &&\n                (params.dest_mix_id < 0 ||" in info_updater_source
assert "params.dest_splitter_id >= static_cast<s32>(splitter_context.GetInfoCount())" in info_updater_source
assert "in_header->splitter_size > expected_input_size - consumed" in info_updater_source
voice_context_source = (SRC / "audio_core/renderer/voice/voice_context.cpp").read_text()
voice_context_h = (SRC / "audio_core/renderer/voice/voice_context.h").read_text()
assert "u32 VoiceContext::GetStateCount() const" in voice_context_source
assert "u32 GetStateCount() const;" in voice_context_h
splitter_context_source = (SRC / "audio_core/renderer/splitter/splitter_context.cpp").read_text()
splitter_context_h = (SRC / "audio_core/renderer/splitter/splitter_context.h").read_text()
assert "bool SplitterContext::Update(const u8* input, const u32 section_size)" in splitter_context_source
assert "section_size < sizeof(InParameterHeader)" in splitter_context_source
assert "splitter_count < 0 || splitter_count > static_cast<s32>(info_count)" in splitter_context_source
assert "count < 0 || count > static_cast<s32>(destinations_count)" in splitter_context_source
assert "bool RecomposeDestination(SplitterInfo& out_info," in splitter_context_h
assert "bool Update(const u8* input, u32 section_size);" in splitter_context_h
command_generator_source = (SRC / "audio_core/renderer/command/command_generator.cpp").read_text()
assert "voice_info.splitter_id >= 0 &&\n            voice_info.splitter_id < splitter_context.GetCount()" in command_generator_source
assert "mix_id >= 0 && mix_id < mix_context.GetCount()" in command_generator_source
assert "LOG_ERROR(Service_Audio, \"Invalid voice mix id {}\", voice_info.mix_id);" in command_generator_source
mix_info_source = (SRC / "audio_core/renderer/mix/mix_info.cpp").read_text()
assert "processing_order < 0 || processing_order >= effect_count" in mix_info_source
assert "destination_id >= 0 &&\n                        static_cast<u32>(destination_id) < edge_matrix.GetNodeCount()" in mix_info_source
for required in (
    "audio_core/renderer/voice/voice_context.cpp",
    "audio_core/renderer/command/command_generator.cpp",
    "audio_core/renderer/splitter/splitter_context.cpp",
    "audio_core/renderer/mix/mix_info.cpp",
):
    assert required in overrides

# --- Lichii #3110/#3112/#3114/#3115/#3149: bounded subrect copies, DMA sinks, extraction and descriptors ---
decoders_source = (SRC / "video_core/textures/decoders.cpp").read_text()
assert "bool SubrectInBounds(std::size_t swizzled_size, std::size_t linear_size, u32 bytes_per_pixel," in decoders_source
assert "extent_x == 0 || num_lines == 0 || depth == 0 || origin_z >= depth" in decoders_source
assert "(std::min<u64>)(slices_used, depth - origin_z) - 1;" in decoders_source
assert "SubrectInBounds(output.size(), input.size(), bytes_per_pixel, width, height, depth," in decoders_source
assert "SubrectInBounds(input.size(), output.size(), bytes_per_pixel, width, height, depth," in decoders_source
assert "SwizzleSubrect rectangle is outside its buffers" in decoders_source
assert "UnswizzleSubrect rectangle is outside its buffers" in decoders_source
fermi_source = (SRC / "video_core/engines/fermi_2d.cpp").read_text()
assert "Ignoring Fermi2D method {:#x} past the register file" in fermi_source
assert "if (method < Regs::NUM_REGS) {\n            regs.reg_array[method] = value;\n        }" in fermi_source
kepler_source = (SRC / "video_core/engines/kepler_memory.cpp").read_text()
assert "Ignoring KeplerMemory method {:#x} past the register file" in kepler_source
assert "if (method < Regs::NUM_REGS) {\n            regs.reg_array[method] = value;\n        }" in kepler_source
content_source = (SRC / "qt_common/util/content.cpp").read_text()
assert "Compress::extractDir(\n        location, qCacheDir, [](std::size_t, std::size_t) { return true; });" in content_source
mod_source = (SRC / "qt_common/util/mod.cpp").read_text()
assert '#include "compress.h"' in mod_source
assert "Compress::extractDir(\n        path, qCacheDir, [](std::size_t, std::size_t) { return true; });" in mod_source
lan_source = (SRC / "core/hle/service/ldn/lan_discovery.cpp").read_text()
assert "constexpr std::size_t ScanResultsMax = 256;" in lan_source
assert "scan_results.size() >= ScanResultsMax" in lan_source
texture_pass_source = (SRC / "shader_recompiler/ir_opt/texture_pass.cpp").read_text()
assert "NumDescriptors(info.texture_buffer_descriptors) + sampler_static_count;" in texture_pass_source
for required in (
    "video_core/engines/kepler_memory.cpp",
    "qt_common/util/content.cpp",
    "qt_common/util/mod.cpp",
):
    assert required in overrides

# --- Lot20 (#3055/#3056/#3068/#3069/#3074/#3075/#3077/#3078/#3080/#3082/#3089/#3092/#3094/#3095/#3099/#3100): bounded service, placeholder, TAS and audio requests ---
system_source = (SRC / "audio_core/renderer/system.cpp").read_text()
assert "if (process_handle_ == 0 || transfer_memory == nullptr) {" in system_source
assert "if (!initialized) {" in system_source
device_command_source = (SRC / "audio_core/renderer/command/sink/device.cpp").read_text()
assert "if (input_index < 0 ||" in device_command_source
registered_cache_source = (SRC / "core/file_sys/registered_cache.cpp").read_text()
assert "constexpr u64 MaxPlaceholderSize = 16ULL << 30; // 16 GiB" in registered_cache_source
assert "if (!PlaceholderFits(dir, size, size)) {" in registered_cache_source
acc_source = (SRC / "core/hle/service/acc/acc.cpp").read_text()
assert "if (!SanitizeJPEGImageSize(buffer)) {" in acc_source
applet_source = (SRC / "core/hle/service/am/service/library_applet_creator.cpp").read_text()
assert "constexpr s64 MaxBufferStorageSize = 0x10000000; // 256 MiB" in applet_source
parcel_source = (SRC / "core/hle/service/nvnflinger/parcel.h").read_text()
assert "ASSERT_OR_EXECUTE(read_index + sizeof(T) <= read_buffer.size(), { return T{}; });" in parcel_source
raw_mii_source = (SRC / "core/hle/service/mii/types/raw_data.cpp").read_text()
assert "ClampVer3Index(color, FromVer3FacelineColorTable.size())" in raw_mii_source
tas_limits_source = (SRC / "input_common/drivers/tas_limits.h").read_text()
assert "inline constexpr long long MaxTasFrames = 1LL << 25;" in tas_limits_source
tas_input_source = (SRC / "input_common/drivers/tas_input.cpp").read_text()
assert "if (!IsTasFrameJumpAllowed(frame_no, num_frames)) {" in tas_input_source
for required in (
    "audio_core/renderer/command/sink/device.cpp",
    "core/file_sys/registered_cache.cpp",
    "core/hle/service/acc/acc.cpp",
    "input_common/drivers/tas_input.cpp",
):
    assert required in overrides

# --- Lot21 (#3081/#3083/#3084/#3085/#3086/#3087/#3098/#3101/#3102): bounded audio renderer and Opus paths ---
decoder_source = (SRC / "audio_core/opus/decoder.cpp").read_text()
assert "bool IsValidSampleRate(u32 sample_rate) {" in decoder_source
assert "R_UNLESS(IsValidSampleRate(params.sample_rate), ResultInvalidOpusSampleRate);" in decoder_source
decode_source = (SRC / "audio_core/renderer/command/data_source/decode.cpp").read_text()
assert "if (sample_rate_ratio.to_raw() == 0) {" in decode_source
assert "wavebuffer.context_size != sizeof(VoiceState::AdpcmContext)" in decode_source
assert "memory.ReadBlockUnsafe(wavebuffer.context, &voice_state.adpcm_context," in decode_source
assert "memory.ReadBlockUnsafe(args.data_address, decode_arg.coefficients.data()," in decode_source
memory_pool_source = (SRC / "audio_core/renderer/memory/memory_pool_info.cpp").read_text()
assert "size_ <= size && address_ - cpu_address <= size - size_" in memory_pool_source
delay_source = (SRC / "audio_core/renderer/command/effect/delay.cpp").read_text()
assert "constexpr u32 MaxDelayLineSamples{0x800000};" in delay_source
circular_sink_source = (SRC / "audio_core/renderer/sink/circular_buffer_sink_info.cpp").read_text()
assert "current_params->input_count = (std::min)(current_params->input_count, MaxChannels);" in circular_sink_source
device_sink_source = (SRC / "audio_core/renderer/sink/device_sink_info.cpp").read_text()
assert "current_params->input_count = (std::min)(current_params->input_count, MaxChannels);" in device_sink_source
assert "in_param.wave_buffer_index >= MaxWaveBuffers" in info_updater_source
assert "in_param.wave_buffer_count > MaxWaveBuffers" in info_updater_source
assert "bool InfoUpdater::Fits(const u64 input_bytes, const u64 output_bytes) const {" in info_updater_source
assert "if (!Fits(in_header->splitter_size, 0)) {" in info_updater_source
assert "u64 total_buffer_count{0};" in info_updater_source
assert "if (params.buffer_count > MaxMixBuffers) {" in info_updater_source
assert "if (input.size() < 0x40 || output.size() < 0x40) {" in system_source
mix_context_source = (SRC / "audio_core/renderer/mix/mix_context.cpp").read_text()
assert "if (mix_id < 0 || mix_id >= count) {" in mix_context_source
edge_matrix_source = (SRC / "audio_core/renderer/nodes/edge_matrix.cpp").read_text()
assert "if (id >= count || destination_id >= count) {" in edge_matrix_source
command_processor_h = (SRC / "audio_core/adsp/apps/audio_renderer/command_list_processor.h").read_text()
assert "std::span<s32> GetMixBuffer(const s64 index) const {" in command_processor_h
for required in (
    "audio_core/opus/decoder.cpp",
    "audio_core/renderer/behavior/info_updater.cpp",
    "audio_core/renderer/command/data_source/adpcm.cpp",
    "audio_core/renderer/command/effect/delay.cpp",
    "audio_core/renderer/memory/memory_pool_info.cpp",
    "audio_core/renderer/sink/circular_buffer_sink_info.cpp",
    "audio_core/renderer/system.cpp",
):
    assert required in overrides

# --- Lot22 (#3093/#3104/#3108): bounded layer raw copies, nvhost remaps and MME macro arguments ---
lot22_layer_source = (SRC / "video_core/renderer_vulkan/present/layer.cpp").read_text()
assert "Guest buffer fields size the copy. Never write outside the staging buffer." in lot22_layer_source
assert "if (image_offset > mapped_span.size() || linear_size > mapped_span.size() - image_offset) {" in lot22_layer_source
lot22_nvhost_source = (SRC / "core/hle/service/nvdrv/devices/nvhost_as_gpu.cpp").read_text()
assert "const u64 handle_offset =\n                static_cast<u64>(entry.handle_offset_big_pages) << vm.big_page_size_bits;" in lot22_nvhost_source
assert "if (handle_offset > handle->size || size > handle->size - handle_offset) {" in lot22_nvhost_source
assert "Remap range is outside handle {}" in lot22_nvhost_source
assert "const u64 source = handle_offset;" in lot22_nvhost_source
lot22_macro_source = (SRC / "video_core/macro.cpp").read_text()
assert "if (index >= regs.pipelines.size() ||\n        34 + size_t{index} >= regs.shadow_scratch.size() ||\n        bind_group_id >= Maxwell3D::Regs::MaxShaderStage) {" in lot22_macro_source
assert "regs.pipelines[index].offset = parameters[2];" in lot22_macro_source
assert "regs.pipelines[index & 0xF]" not in lot22_macro_source
lot22_maxwell_source = (SRC / "video_core/engines/maxwell_3d.cpp").read_text()
assert "u32 Maxwell3D::GetRegisterValue(u32 method) const {\n    ASSERT(method < Regs::NUM_REGS && \"Invalid Maxwell3D register\");\n    if (method >= Regs::NUM_REGS) {\n        return 0;\n    }\n    return regs.reg_array[method];\n}" in lot22_maxwell_source
for required in (
    "core/hle/service/nvdrv/devices/nvhost_as_gpu.cpp",
    "video_core/engines/maxwell_3d.cpp",
    "video_core/macro.cpp",
    "video_core/renderer_vulkan/present/layer.cpp",
):
    assert required in overrides

# --- Lot23 (#3271): bounded shared font extraction ---
lot23_font_source = (SRC / "core/hle/service/am/frontend/applet_web_browser.cpp").read_text()
assert "const auto font_size = font_file->GetSize();" in lot23_font_source
assert "if (font_size < 2 * sizeof(u32) || font_size % sizeof(u32) != 0) {" in lot23_font_source
assert 'SharedFont file \\"{}\\" has invalid size {}!' in lot23_font_source
assert "std::vector<u8> decrypted_data(font_size - 8);" in lot23_font_source
assert "std::vector<u8> decrypted_data(font_file->GetSize() - 8);" not in lot23_font_source
assert "core/hle/service/am/frontend/applet_web_browser.cpp" in overrides

# --- Lot24 (#3267): saturated texture cache size bounds ---
lot24_util_source = (SRC / "video_core/texture_cache/util.cpp").read_text()
assert "constexpr u64 SatAdd(u64 a, u64 b) {" in lot24_util_source
assert "constexpr u64 SatMul(u64 a, u64 b) {" in lot24_util_source
assert "constexpr u64 SatShl(u64 value, u32 shift) {" in lot24_util_source
assert "bool IsImageSizeSupported(const ImageInfo& info) noexcept {" in lot24_util_source
assert "constexpr u64 MaxImageBytes = std::numeric_limits<u32>::max();" in lot24_util_source
assert "u64 CalculateGuestSizeInBytes(const ImageInfo& info) noexcept {" in lot24_util_source
assert "u64 CalculateConvertedSizeBytes(const ImageInfo& info) noexcept {" in lot24_util_source
assert "SatMul(SatMul(NumBlocksPerLayer(info, tile_size), u64(info.resources.layers))," in lot24_util_source
assert "SatMul(SatMul(plane_dim, u64{mip_size.depth})," in lot24_util_source
assert "const u64 layer_size = CalculateLevelBytes(level_sizes, num_levels);" in lot24_util_source
assert "u64 MapSizeBytes(const ImageBase& image) {" in lot24_util_source
assert "constexpr u64 ValidateLayerSize(PixelFormat format" in lot24_util_source
lot24_util_h = (SRC / "video_core/texture_cache/util.h").read_text()
assert "using LevelArray = std::array<u64, MAX_MIP_LEVELS>;" in lot24_util_h
assert "bool IsImageSizeSupported(const ImageInfo& info) noexcept;" in lot24_util_h
assert "u64 CalculateLayerStride(const ImageInfo& info) noexcept;" in lot24_util_h
assert "boost::container::small_vector<u64, 16> CalculateSliceOffsets(const ImageInfo& info);" in lot24_util_h
assert "u64 MapSizeBytes(const ImageBase& image);" in lot24_util_h
lot24_image_base_h = (SRC / "video_core/texture_cache/image_base.h").read_text()
assert "u64 guest_size_bytes = 0;" in lot24_image_base_h
assert "u64 unswizzled_size_bytes = 0;" in lot24_image_base_h
assert "u64 converted_size_bytes = 0;" in lot24_image_base_h
assert "std::array<u64, MAX_MIP_LEVELS> mip_level_offsets{};" in lot24_image_base_h
assert "boost::container::small_vector<u64, 16> slice_offsets;" in lot24_image_base_h
lot24_image_info_source = (SRC / "video_core/texture_cache/image_info.cpp").read_text()
assert "u32 SaturateLayerStride(u64 stride) {" in lot24_image_info_source
assert "(std::min)(stride, u64{std::numeric_limits<u32>::max()})" in lot24_image_info_source
lot24_texture_cache_h = (SRC / "video_core/texture_cache/texture_cache.h").read_text()
assert '#include "common/logging.h"' in lot24_texture_cache_h
assert '#include "common/logging/log.h"' not in lot24_texture_cache_h
lot24_insert_pos = lot24_texture_cache_h.index(
    "ImageId TextureCache<P>::InsertImage(const ImageInfo& info, GPUVAddr gpu_addr,\n"
    "                                     RelaxedOptions options) {\n"
    "    if (!IsImageSizeSupported(info)) {")
assert "Dropping image at {:#x}: type={} format={} {}x{}x{} levels={} layers={} " in lot24_texture_cache_h
assert (lot24_texture_cache_h.index("if (!IsImageSizeSupported(info)) {", lot24_insert_pos) <
        lot24_texture_cache_h.index(
            "std::optional<DAddr> cpu_addr = gpu_memory->GpuToCpuAddress(gpu_addr);",
            lot24_insert_pos))
assert lot24_texture_cache_h.count("std::ranges::find(image.slice_offsets, relative)") == 2
lot24_rasterizer_source = (SRC / "video_core/renderer_vulkan/vulkan_rasterizer.cpp").read_text()
assert "const u64 bytes = VideoCommon::CalculateGuestSizeInBytes(info);" in lot24_rasterizer_source
assert "const u64 guest_bytes =\n                            VideoCommon::CalculateGuestSizeInBytes(pinned_info);" in lot24_rasterizer_source
assert "u64 guest_bytes{};" in lot24_rasterizer_source
assert "bool Overlaps(u64 address, u64 bytes) const" in lot24_rasterizer_source
assert "bytes > Shader::Ampere::kNativeQmdMaxContiguousBytes" in lot24_rasterizer_source
assert "const auto map_image_page = [this](u64 address) {" in lot24_rasterizer_source
assert "image_base, bytes, map_image_page);" in lot24_rasterizer_source
assert "image_base, static_cast<u32>(bytes), map_image_page);" not in lot24_rasterizer_source
lot24_deferred_source = (SRC / "video_core/renderer_vulkan/vk_rasterizer_deferred.cpp").read_text()
assert "const u64 bytes = VideoCommon::CalculateGuestSizeInBytes(info);" in lot24_deferred_source
assert "const u64 guest_bytes =\n                            VideoCommon::CalculateGuestSizeInBytes(pinned_info);" in lot24_deferred_source
assert "image_base, static_cast<u32>(bytes), [this](u64 address) {" in lot24_deferred_source
lot24_vk_texture_cache_h = (SRC / "video_core/renderer_vulkan/vk_texture_cache.h").read_text()
assert "u64 buffer_size = 0;" in lot24_vk_texture_cache_h
assert "return static_cast<u32>(buffer_size);" in lot24_vk_texture_cache_h
lot24_gl_texture_cache_h = (SRC / "video_core/renderer_opengl/gl_texture_cache.h").read_text()
assert "u64 buffer_size = 0;" in lot24_gl_texture_cache_h
assert "return static_cast<u32>(buffer_size);" in lot24_gl_texture_cache_h
lot24_compute_pipeline_h = (SRC / "video_core/renderer_vulkan/vk_compute_pipeline.h").read_text()
assert lot24_compute_pipeline_h.count("u64 guest_bytes{};") == 2
for required in ("video_core/texture_cache/image_info.cpp",):
    assert required in overrides
# These TUs exist only in the active tree, not in the frozen baseline, so the
# frozen-TU override manifest must not list them.
assert "video_core/renderer_vulkan/vk_rasterizer_deferred.cpp" not in overrides
assert "video_core/renderer_vulkan/vulkan_rasterizer.cpp" not in overrides

# --- Lot25 (#3277/#3258 residuals): nvmap unlock ownership and invalid syncpoints ---
lot25_nvmap_core = (SRC / "core/hle/service/nvdrv/core/nvmap.cpp").read_text()
assert ".can_unlock = handle_description->allocated," in lot25_nvmap_core
assert ".can_unlock = true," not in lot25_nvmap_core
lot25_sync_h = (SRC / "video_core/host1x/syncpoint_manager.h").read_text()
assert '#include "common/logging.h"' in lot25_sync_h
assert 'LOG_ERROR(HW_GPU, "Ignoring guest action on invalid syncpoint {:#x}", syncpoint_id);' in lot25_sync_h
assert 'LOG_ERROR(HW_GPU, "Ignoring host action on invalid syncpoint {:#x}", syncpoint_id);' in lot25_sync_h
assert '            action();\n            return {};' in lot25_sync_h
assert '// Matches the callers that guard with `id < NUM_MAX_SYNCPOINTS` and proceed.\n            return true;' in lot25_sync_h
lot25_sync_cpp = (SRC / "video_core/host1x/syncpoint_manager.cpp").read_text()
assert 'LOG_ERROR(HW_GPU, "Ignoring wrapping guest action on invalid syncpoint {:#x}", id);' in lot25_sync_cpp
assert 'LOG_ERROR(HW_GPU, "Ignoring native guest action on invalid syncpoint {:#x}", id);' in lot25_sync_cpp
for required in ("core/hle/service/nvdrv/core/nvmap.cpp", "video_core/host1x/syncpoint_manager.cpp"):
    assert required in overrides

# --- Lot26 (#3403): bound NPDM kernel capability bytes before allocation -----
lot26_npdm_cpp = (SRC / "core/file_sys/program_metadata.cpp").read_text()
lot26_npdm_h = (SRC / "core/file_sys/program_metadata.h").read_text()
assert "MaxKernelCapabilityBytes = 0x8000;" in lot26_npdm_h
lot26_cap_pos = lot26_npdm_cpp.index("static_cast<std::size_t>(aci_header.kac_size) > MaxKernelCapabilityBytes")
lot26_resize_pos = lot26_npdm_cpp.index("aci_kernel_capabilities.resize(aci_header.kac_size / sizeof(u32));")
assert lot26_cap_pos < lot26_resize_pos
assert "if (aci_header.kac_size % sizeof(u32) != 0 ||" in lot26_npdm_cpp
assert "core/file_sys/program_metadata.cpp" in overrides

# --- Lot27 (#3545/#3548/#3552): bounded NIFM profile, CNMT types and browser URL ---
lot27_nifm = (SRC / "core/hle/service/nifm/nifm.cpp").read_text()
assert "const auto& wireless = np->wireless_setting_data;" in lot27_nifm
assert "if (prof.ssid_len >= prof.ssid.size() || prof.ssid_len > wireless.ssid.size()) {" in lot27_nifm
assert "prof.ssid[prof.ssid_len] = '\\0';" in lot27_nifm
lot27_registered = (SRC / "core/file_sys/registered_cache.cpp").read_text()
assert "if (content_type >= ContentRecordType::Count) {" in lot27_registered
lot27_submission = (SRC / "core/file_sys/submission_package.cpp").read_text()
assert "if (rec.type >= ContentRecordType::Count) {" in lot27_submission
lot27_browser = (SRC / "core/hle/service/am/frontend/applet_web_browser.cpp").read_text()
assert "#include <limits>" in lot27_browser
assert '#include "common/alignment.h"' in lot27_browser
assert "constexpr size_t MAX_URL_DATA_SIZE = URL_END_LIMIT - URL_OFFSET;" in lot27_browser
assert "if (last_url.size() >= MAX_URL_DATA_SIZE) {" in lot27_browser
assert "std::memcpy(out_data.data() + current_offset, last_url.c_str(), url_data_size);" in lot27_browser
assert "align_offset" not in lot27_browser
for required in ("core/hle/service/nifm/nifm.cpp", "core/file_sys/registered_cache.cpp",
                 "core/file_sys/submission_package.cpp",
                 "core/hle/service/am/frontend/applet_web_browser.cpp"):
    assert required in overrides

# --- Lot28 (#3547/#3557): bounded certificate output and ADPCM parameters ---
lot28_cert = (SRC / "core/hle/service/ssl/cert_store.cpp").read_text()
assert "constexpr size_t MaxSize = std::numeric_limits<u32>::max();" in lot28_cert
assert "R_UNLESS(headers.size() == der_data_offset && headers.size() <= out_data.size(), ResultUnknown);" in lot28_cert
assert "R_UNLESS(der_datas.size() <= out_data.size() - headers.size(), ResultUnknown);" in lot28_cert
assert "der_size > Common::AlignDown(remaining - HeaderSize, DerAlignment)" in lot28_cert
assert "core/hle/service/ssl/cert_store.cpp" in overrides
lot28_state = (SRC / "audio_core/renderer/voice/voice_state.h").read_text()
assert "using AdpcmCoefficients = std::array<s16, 16>;" in lot28_state
lot28_decode_h = (SRC / "audio_core/renderer/command/data_source/decode.h").read_text()
assert "AdpcmCoefficients coefficients;" in lot28_decode_h
lot28_decode = (SRC / "audio_core/renderer/command/data_source/decode.cpp").read_text()
assert "if (args.data_size != sizeof(AdpcmCoefficients)) {" in lot28_decode
assert "wavebuffer.context_size != sizeof(VoiceState::AdpcmContext)" in lot28_decode
assert "memory.ReadBlockUnsafe(args.data_address, decode_arg.coefficients.data()," in lot28_decode
lot28_voice = (SRC / "audio_core/renderer/voice/voice_info.cpp").read_text()
assert "sample_format == SampleFormat::Adpcm && params.src_data_size != sizeof(AdpcmCoefficients)" in lot28_voice
assert "if (has_adpcm_context && wave_buffer_internal.context_size != sizeof(VoiceState::AdpcmContext)) {" in lot28_voice
for required in ("audio_core/renderer/command/data_source/decode.cpp",
                 "audio_core/renderer/voice/voice_info.cpp"):
    assert required in overrides

# --- Lot29 (#3551/#3555/#3561/#3563): inline keyboard, Fermi2D range, voice channels and RomFS names ---
lot29_swkbd = (SRC / "core/hle/service/am/frontend/applet_software_keyboard.cpp").read_text()
assert '#include "core/hle/service/am/library_applet_storage.h"' in lot29_swkbd
assert "const auto storage = PopInData();" in lot29_swkbd
assert "if (!impl || impl->GetSize() != initialize_arg_size) {" in lot29_swkbd
assert "status = impl->Read(0, &swkbd_initialize_arg, initialize_arg_size);" in lot29_swkbd
assert "Invalid inline software keyboard initialization storage" in lot29_swkbd
assert "applet_->terminate_result = status;" in lot29_swkbd
lot29_dma = (SRC / "video_core/dma_pusher.cpp").read_text()
assert '#include "video_core/engines/fermi_2d.h"' in lot29_dma
assert "case Engines::EngineTypes::Fermi2D:" in lot29_dma
assert "return method < Engines::Fermi2D::Regs::NUM_REGS;" in lot29_dma
assert "in_param.channel_count == 0 ||" in info_updater_source
lot29_romfs = (SRC / "core/file_sys/romfs.cpp").read_text()
assert "entry.name_length == 0xFFFFFFFFU ? available : entry.name_length;" in lot29_romfs
assert "!IsArchivePathComponent(entry->second)" in lot29_romfs
assert "offset == 0 ? !entry->second.empty()" in lot29_romfs
lot29_vfs_h = (SRC / "core/file_sys/vfs/vfs.h").read_text()
lot29_vfs = (SRC / "core/file_sys/vfs/vfs.cpp").read_text()
assert "bool IsArchivePathComponent(std::string_view name);" in lot29_vfs_h
assert "virtual VirtualDir CreateExtractionDirectory(std::string_view base_path," in lot29_vfs_h
assert "bool IsArchivePathComponent(std::string_view name) {" in lot29_vfs
assert "VirtualDir VfsFilesystem::CreateExtractionDirectory(std::string_view, std::string_view) {" in lot29_vfs
lot29_vfs_real_h = (SRC / "core/file_sys/vfs/vfs_real.h").read_text()
lot29_vfs_real = (SRC / "core/file_sys/vfs/vfs_real.cpp").read_text()
assert "OpenMode perms = OpenMode::Read, bool extraction = false);" in lot29_vfs_real_h
assert "bool extraction;" in lot29_vfs_real_h
assert "bool IsExtractionComponent(std::string_view name) {" in lot29_vfs_real
assert "bool CanCreateExtractionEntry(std::string_view path, bool directory) {" in lot29_vfs_real
assert "VirtualDir RealVfsFilesystem::CreateExtractionDirectory(std::string_view base_path," in lot29_vfs_real
assert "if (!IsExtractionComponent(name)) {" in lot29_vfs_real
lot29_browser = (SRC / "core/hle/service/am/frontend/applet_web_browser.cpp").read_text()
assert "const auto temp_dir = system.GetFilesystem()->CreateExtractionDirectory(" in lot29_browser
assert "offline_cache_dir.lexically_relative(cache)" in lot29_browser
assert "Failed to extract offline RomFS" in lot29_browser
for required in ("core/hle/service/am/frontend/applet_software_keyboard.cpp",
                 "video_core/dma_pusher.cpp", "core/file_sys/romfs.cpp",
                 "core/file_sys/vfs/vfs.cpp", "core/file_sys/vfs/vfs_real.cpp",
                 "core/hle/service/am/frontend/applet_web_browser.cpp"):
    assert required in overrides

# --- Lot30 (#3553): graphics texture and image buffer shared per-stage limit ---
lot30_base = (SRC / "video_core/buffer_cache/buffer_cache_base.h").read_text()
assert 'static_assert(NUM_TEXTURE_BUFFERS <= 32, "texture binding masks must fit u32");' in lot30_base
lot30_helper_start = lot30_base.index("inline bool FitsGraphicsTextureBufferLimit")
lot30_helper_end = lot30_base.index("\n\nusing UniformBufferSizes", lot30_helper_start)
lot30_helper = lot30_base[lot30_helper_start:lot30_helper_end]
for cache_rel, log_tag in (("video_core/renderer_vulkan/vk_pipeline_cache.cpp", "Render_Vulkan"),
                           ("video_core/renderer_opengl/gl_shader_cache.cpp", "Render_OpenGL")):
    lot30_cache = (SRC / cache_rel).read_text()
    lot30_guard = "if (!VideoCommon::FitsGraphicsTextureBufferLimit(program.info)) {"
    assert lot30_cache.count(lot30_guard) == 1, cache_rel
    lot30_start = lot30_cache.index(lot30_guard)
    lot30_stop = lot30_cache.index("infos[stage_index] = &program.info;", lot30_start)
    lot30_block = lot30_cache[lot30_start:lot30_stop]
    assert f"LOG_WARNING({log_tag}," in lot30_block, cache_rel
    assert '"Skipping graphics pipeline {:016x}: stage {} exceeds {} texture and "' in lot30_block, cache_rel
    assert '"image buffer bindings",' in lot30_block, cache_rel
    assert "hash, stage_index, VideoCommon::NUM_TEXTURE_BUFFERS);" in lot30_block, cache_rel
lot30_fixture = r"""
#include <cassert>
#include <cstdint>
#include <cstdio>
#include <vector>
using u32 = std::uint32_t;
constexpr u32 NUM_TEXTURE_BUFFERS = 32;
namespace Shader {
struct TextureBufferDescriptor { u32 count; };
struct ImageBufferDescriptor { u32 count; };
struct Info {
    std::vector<TextureBufferDescriptor> texture_buffer_descriptors;
    std::vector<ImageBufferDescriptor> image_buffer_descriptors;
};
}
__HELPER__
int main() {
    Shader::Info info{};
    assert(VideoCommon::FitsGraphicsTextureBufferLimit(info));
    info.texture_buffer_descriptors.push_back({16});
    info.image_buffer_descriptors.push_back({16});
    assert(VideoCommon::FitsGraphicsTextureBufferLimit(info));
    info.image_buffer_descriptors.push_back({1});
    assert(!VideoCommon::FitsGraphicsTextureBufferLimit(info));
    info.texture_buffer_descriptors.clear();
    info.image_buffer_descriptors.clear();
    info.texture_buffer_descriptors.push_back({32});
    info.image_buffer_descriptors.push_back({0});
    assert(VideoCommon::FitsGraphicsTextureBufferLimit(info));
    info.image_buffer_descriptors[0].count = 1;
    assert(!VideoCommon::FitsGraphicsTextureBufferLimit(info));
    info.texture_buffer_descriptors = {{31}};
    info.image_buffer_descriptors = {{2}};
    assert(!VideoCommon::FitsGraphicsTextureBufferLimit(info));
    info.texture_buffer_descriptors = {{1}, {32}};
    info.image_buffer_descriptors = {};
    assert(!VideoCommon::FitsGraphicsTextureBufferLimit(info));
    std::puts("NS2_GRAPHICS_TEXTURE_BUFFER_LIMIT_HOST_PASS");
}
""".replace("__HELPER__", "namespace VideoCommon {\n" + lot30_helper + "\n}")
compile_and_run("graphics-tb-limit", lot30_fixture)

# --- Lot31 (#3564): inline keyboard limits, UTF-16 validation and locking ---
lot31_frontend_h = (SRC / "core/frontend/applets/software_keyboard.h").read_text()
lot31_swkbd = (SRC / "core/hle/service/am/frontend/applet_software_keyboard.cpp").read_text()
lot31_android_h = (SRC / "common/android/applets/software_keyboard.h").read_text()
lot31_android = (SRC / "common/android/applets/software_keyboard.cpp").read_text()
assert "#include <string_view>" in lot31_frontend_h
assert "constexpr std::u16string_view LimitInlineText(std::u16string_view text," in lot31_frontend_h
assert "Leave a surrogate pair intact when it crosses the limit." in lot31_frontend_h
assert "#include <algorithm>" in lot31_swkbd and "#include <utility>" in lot31_swkbd
assert "s32 ClampInlineCursor(s32 cursor, std::size_t text_length) {" in lot31_swkbd
assert "bool IsValidInlineUtf16(std::u16string_view text) {" in lot31_swkbd
assert "std::pair<std::string, u32> EncodeInlineReplyUtf8(std::u16string_view text) {" in lot31_swkbd
assert "text = Core::Frontend::LimitInlineText(text, REPLY_UTF8_SIZE / 3);" in lot31_swkbd
assert "if (!IsValidInlineUtf16(text)) {" in lot31_swkbd
assert "text = u\"\\uFFFD\";" in lot31_swkbd
assert "SubmitTextInline(reply_type, std::move(submitted_text), cursor_position);" in lot31_swkbd
assert lot31_swkbd.count("current_cursor_position = ClampInlineCursor(current_cursor_position, current_text.size());") == 2
assert lot31_swkbd.count("Core::Frontend::LimitInlineText(current_text, DEFAULT_MAX_TEXT_LENGTH).size());") == 2
assert lot31_swkbd.count("Core::Frontend::LimitInlineText(current_text, REPLY_UTF16_SIZE / sizeof(char16_t));") == 6
assert lot31_swkbd.count("const auto [text, text_length] = EncodeInlineReplyUtf8(current_text);") == 5
assert "#include <mutex>" in lot31_android_h
assert "mutable std::mutex m_inline_mutex;" in lot31_android_h
assert "mutable u32 m_inline_max_text_length{};" in lot31_android_h
assert "mutable std::u16string m_current_text;" in lot31_android_h
assert "std::scoped_lock lock{m_inline_mutex};" in lot31_android
assert "m_inline_max_text_length = appear_parameters.max_text_length;" in lot31_android
assert "Core::Frontend::LimitInlineText(submitted_text, remaining);" in lot31_android
assert "text.swap(m_current_text);" in lot31_android
assert "const auto is_high = [](char16_t unit) { return unit >= 0xD800 && unit <= 0xDBFF; };" in lot31_android
assert "const auto is_low = [](char16_t unit) { return unit >= 0xDC00 && unit <= 0xDFFF; };" in lot31_android
def lot31_extract(text: str, start: str, end: str) -> str:
    begin = text.index(start)
    return text[begin:text.index(end, begin)]
lot31_limit = lot31_extract(lot31_frontend_h,
                            "[[nodiscard]] constexpr std::u16string_view LimitInlineText(",
                            "\n\nstruct InlineTextParameters")
lot31_clamp = lot31_extract(lot31_swkbd, "s32 ClampInlineCursor(",
                            "\n\nbool IsValidInlineUtf16")
lot31_valid = lot31_extract(lot31_swkbd, "bool IsValidInlineUtf16(",
                            "\n\nstd::pair<std::string, u32> EncodeInlineReplyUtf8")
lot31_encode = lot31_extract(lot31_swkbd,
                             "std::pair<std::string, u32> EncodeInlineReplyUtf8(",
                             "\n\nconstexpr const char* GetTextCheckResultName")
lot31_fixture = r"""
#include <algorithm>
#include <cassert>
#include <cstdint>
#include <cstdio>
#include <string>
#include <string_view>
#include <utility>
using u32 = std::uint32_t;
using s32 = std::int32_t;
constexpr std::size_t REPLY_UTF8_SIZE = 0x7D4;
namespace Core::Frontend {
__LIMIT__
}
namespace Common {
std::string UTF16ToUTF8(std::u16string_view input) {
    return std::string(input.size() * 3, 'x');
}
}
__CLAMP__
__VALID__
__ENCODE__
int main() {
    using namespace Core::Frontend;
    const char16_t high = char16_t{0xD83D};
    const char16_t low = char16_t{0xDE00};
    const std::u16string emoji{u'a', u'b', u'c', high, low};
    assert(LimitInlineText(emoji, 10) == emoji);
    assert(LimitInlineText(emoji, 4) == std::u16string_view(u"abc"));
    assert(LimitInlineText(emoji, 0).empty());
    const std::u16string bmp = u"abcd";
    assert(LimitInlineText(bmp, 2) == std::u16string_view(u"ab"));
    assert(ClampInlineCursor(-5, 10) == 0);
    assert(ClampInlineCursor(5, 10) == 5);
    assert(ClampInlineCursor(50, 10) == 10);
    assert(ClampInlineCursor(0, 0) == 0);
    assert(IsValidInlineUtf16(std::u16string{}));
    assert(IsValidInlineUtf16(emoji));
    assert(!IsValidInlineUtf16(std::u16string{u'a', char16_t{0xD800}}));
    assert(!IsValidInlineUtf16(std::u16string{char16_t{0xDC00}}));
    assert(!IsValidInlineUtf16(std::u16string{char16_t{0xDE00}, high}));
    auto [ascii, ascii_length] = EncodeInlineReplyUtf8(u"hello");
    assert(ascii.size() == 15 && ascii_length == 5);
    auto [bad, bad_length] = EncodeInlineReplyUtf8(
        std::u16string{u'A', char16_t{0xD800}});
    assert(bad.size() == 3 && bad_length == 1);
    std::u16string long_text(1000, u'a');
    auto [limited, limited_length] = EncodeInlineReplyUtf8(long_text);
    assert(limited_length == REPLY_UTF8_SIZE / 3);
    assert(limited.size() == limited_length * 3);
    std::puts("NS2_SWKBD_INLINE_LIMITS_HOST_PASS");
}
""".replace("__LIMIT__", lot31_limit).replace("__CLAMP__", lot31_clamp).replace(
    "__VALID__", lot31_valid).replace("__ENCODE__", lot31_encode)
compile_and_run("swkbd-inline-limits", lot31_fixture)
lot32_tc = (SRC / "video_core/texture_cache/texture_cache.h").read_text()
assert "A square depth target with no color target is a shadow map." in lot32_tc
assert "std::ranges::all_of(tmp_color_images" in lot32_tc
assert "can_rescale = size.width != size.height;" in lot32_tc
assert (lot32_tc.index("check_rescale(render_targets.depth_buffer_id, tmp_depth_image);") <
        lot32_tc.index("can_rescale = size.width != size.height;") <
        lot32_tc.index("if (can_rescale) {\n            rescaled"))
lot33_shader_info = (SRC / "shader_recompiler/shader_info.h").read_text()
assert "static constexpr size_t MAX_COMPUTE_CBUFS{8};" in lot33_shader_info
lot33_passes = (SRC / "shader_recompiler/ir_opt/passes.h").read_text()
assert "void ValidateConstantBufferBanks(const IR::Program& program);" in lot33_passes
lot33_info = (SRC / "shader_recompiler/ir_opt/collect_shader_info_pass.cpp").read_text()
assert "void ValidateConstantBufferBank(Stage stage, u32 index) {" in lot33_info
assert 'throw RuntimeError("Constant buffer bank {} is out of range for {} (limit {})",' in lot33_info
assert "ValidateConstantBufferBank(stage, bank);" in lot33_info
assert "u32& size{info.constant_buffer_used_sizes[bank]};" in lot33_info
assert "void ValidateConstantBufferBanks(const IR::Program& program) {" in lot33_info
assert "ValidateConstantBufferBank(program.stage, inst.Arg(0).U32());" in lot33_info
assert "Visit(program.stage, info, inst);" in lot33_info
lot33_translate = (SRC / "shader_recompiler/frontend/maxwell/translate_program.cpp").read_text()
assert (lot33_translate.index("Optimization::BlitConstantsPass(env, program);") <
        lot33_translate.index("Optimization::ValidateConstantBufferBanks(program);") <
        lot33_translate.index("Optimization::GlobalMemoryToStorageBufferPass(program, normalized_host_info);"))
lot33_env = (SRC / "video_core/shader_environment.cpp").read_text()
assert "static_assert(Shader::Info::MAX_COMPUTE_CBUFS == Tegra::Engines::KeplerCompute::NumConstBuffers);" in lot33_env
lot33_dmm = (SRC / "core/device_memory_manager.inc").read_text()
assert "void DeviceMemoryManager<Traits>::ReadBlockUnsafe(DAddr address, void* dest_pointer, size_t size) {\n    std::scoped_lock lk(mapping_guard);" in lot33_dmm
lot34_aar = (SRC / "audio_core/adsp/apps/audio_renderer/audio_renderer.cpp").read_text()
assert "main_thread.request_stop();\n    main_thread.join();" in lot34_aar
assert "command_buffers = {};\n    mailbox.Reset();" in lot34_aar
assert "mailbox.Send(Direction::DSP, Message::Shutdown);" not in lot34_aar
assert "case Message::Shutdown:" not in lot34_aar
assert "void AudioRenderer::Wait(std::stop_token stop_token) {\n    auto msg = mailbox.Receive(Direction::Host, stop_token);\n    if (stop_token.stop_requested()) {" in lot34_aar
assert "auto msg{mailbox.Receive(Direction::DSP, stop_token)};\n        if (stop_token.stop_requested()) {\n            return;\n        }" in lot34_aar
assert (lot34_aar.index("main_thread.request_stop();") <
        lot34_aar.index("command_buffers = {};") <
        lot34_aar.index("running = false;"))
lot34_aarh = (SRC / "audio_core/adsp/apps/audio_renderer/audio_renderer.h").read_text()
assert "void Wait(std::stop_token stop_token = {});" in lot34_aarh
lot34_sm = (SRC / "audio_core/renderer/system_manager.cpp").read_text()
assert "audio_renderer.Wait(stop_token);" in lot34_sm
lot34_sink = (SRC / "audio_core/sink/sink_stream.cpp").read_text()
assert "if (queued_buffers >= limit + QueueWaitExtraBlocks) {\n        if (!can_continue()) {\n            WaitingForSpace();\n        }\n        release_cv.wait(lk, stop_token, can_continue);" in lot34_sink
lot34_sinkh = (SRC / "audio_core/sink/sink_stream.h").read_text()
assert "virtual void WaitingForSpace() {}" in lot34_sinkh
lot35_opus = decoder_source
assert lot35_opus.count("const u64 out_bytes{u64{out_samples} * channel_count * sizeof(s16)};") == 2
assert lot35_opus.count("R_UNLESS(out_bytes <= output_data.size_bytes() && out_bytes <= out_data.size_bytes(),\n             ResultBufferTooSmall);") == 2
assert lot35_opus.count("std::memcpy(output_data.data(), out_data.data(), out_bytes);") == 2
lot35_tz = (SRC / "core/hle/service/psc/time/time_zone.cpp").read_text()
assert "#include <algorithm>" in lot35_tz
assert "const size_t out_capacity = std::min(out_times_max_count, out_times.size());" in lot35_tz
assert "R_UNLESS(out_capacity >= 1, ResultInvalidArgument);" in lot35_tz
assert "if (out_capacity < 2) {" in lot35_tz
lot35_tz_impl = lot35_tz[lot35_tz.index("Result TimeZone::ToPosixTimeImpl"):]
assert (lot35_tz_impl.index("const size_t out_capacity") <
        lot35_tz_impl.index("R_TRY(ValidateRule(rule));") <
        lot35_tz_impl.index("out_times[0] = time;"))
lot35_ro = (SRC / "core/hle/service/ro/ro.cpp").read_text()
assert ("Result RegisterProcess(Kernel::KernelCore& kernel, size_t* out_context_id, "
        "Kernel::KProcess* process, u64 process_id) {\n"
        "        // The handle can be one the guest made up, which arrives as a null process.\n"
        "        R_UNLESS(process != nullptr, RO::ResultInvalidProcess);") in lot35_ro
lot35_ssl = (SRC / "core/hle/service/ssl/ssl.cpp").read_text()
assert "R_UNLESS(socket, ResultNoSocket);\n        *out_fd = socket->GetFD();" in lot35_ssl
lot35_hidbus = (SRC / "core/hle/service/hid/hidbus.cpp").read_text()
assert '#include "core/hle/kernel/svc_results.h"' in lot35_hidbus
assert lot35_hidbus.count("R_UNLESS(t_mem, Kernel::ResultInvalidHandle);") == 1
assert (lot35_hidbus.index("R_UNLESS(t_mem, Kernel::ResultInvalidHandle);") <
        lot35_hidbus.index("ASSERT_MSG(t_mem->GetSize() == t_mem_size"))
lot35_irs = (SRC / "core/hle/service/hid/irs.cpp").read_text()
assert '#include "core/hle/kernel/svc_results.h"' in lot35_irs
assert lot35_irs.count("R_UNLESS(t_mem, Kernel::ResultInvalidHandle);") == 2
for required in ("core/hle/service/hid/hidbus.cpp",
                 "core/hle/service/psc/time/time_zone.cpp"):
    assert required in overrides
lot36_sf_path = (SRC / "core/file_sys/fssrv/fssrv_sf_path.h").read_text()
assert "static constexpr bool IsTerminated(const Path& path) {" in lot36_sf_path
assert "return path.str[sizeof(path.str) - 1] == '\\x00';" in lot36_sf_path
lot36_fs = (SRC / "core/hle/service/filesystem/fsp/fs_i_filesystem.cpp").read_text()
assert lot36_fs.count("R_UNLESS(FileSys::Sf::Path::IsTerminated(*path), FileSys::ResultTooLongPath);") == 11
assert lot36_fs.count("R_UNLESS(FileSys::Sf::Path::IsTerminated(*old_path), FileSys::ResultTooLongPath);") == 2
assert lot36_fs.count("R_UNLESS(FileSys::Sf::Path::IsTerminated(*new_path), FileSys::ResultTooLongPath);") == 2
assert (lot36_fs.index("Result IFileSystem::CreateFile") <
        lot36_fs.index("R_UNLESS(FileSys::Sf::Path::IsTerminated(*path), FileSys::ResultTooLongPath);") <
        lot36_fs.index("backend->CreateFile"))
lot36_nifm = (SRC / "core/hle/service/nifm/nifm.cpp").read_text()
assert "constexpr std::size_t uuid_offset = 8;" in lot36_nifm
assert "if (!ctx.CanReadBuffer(0) || ctx.GetReadBufferSize() < uuid_offset + sizeof(u128)) {" in lot36_nifm
assert "const auto buffer = ctx.ReadBuffer(0);" in lot36_nifm
assert "ASSERT_MSG(ctx.GetReadBufferSize() == 0x17c" not in lot36_nifm
lot36_mm = (SRC / "video_core/memory_manager.h").read_text()
assert "bool IsRangeWithinGPUAddressSpace(GPUVAddr gpu_addr, std::size_t size) const {" in lot36_mm
assert "return IsWithinGPUAddressRange(gpu_addr) && size <= address_space_size - gpu_addr;" in lot36_mm
lot36_dec = (SRC / "video_core/host1x/codecs/decoder.cpp").read_text()
assert "const auto packet_data = ComposeFrame();\n    if (packet_data.empty()) {" in lot36_dec
lot36_h264 = (SRC / "video_core/host1x/codecs/h264.cpp").read_text()
assert '#include "common/logging.h"' in lot36_h264
assert (lot36_h264.index("IsRangeWithinGPUAddressSpace(regs.frame_bitstream_offset.Address(),") <
        lot36_h264.index("const auto& params = current_context.h264_parameter_set;"))
lot36_vp8 = (SRC / "video_core/host1x/codecs/vp8.cpp").read_text()
assert '#include "common/logging.h"' in lot36_vp8
assert (lot36_vp8.index("const u64 bitstream_offset = regs.frame_bitstream_offset.Address();") <
        lot36_vp8.index("frame_scratch.resize(header_size + bitstream_size);"))
lot36_vp9 = (SRC / "video_core/host1x/codecs/vp9.cpp").read_text()
assert '#include "common/logging.h"' in lot36_vp9
assert "if (!host1x.gmmu_manager.IsRangeWithinGPUAddressSpace(regs.frame_bitstream_offset.Address()," in lot36_vp9
assert "if (next_frame_occupied) {" in lot36_vp9
assert "if (bitstream.empty()) {\n        return {};\n    }" in lot36_vp9
lot36_vp9h = (SRC / "video_core/host1x/codecs/vp9.h").read_text()
assert "bool next_frame_occupied{};" in lot36_vp9h
lot37_controller = (SRC / "core/hle/service/am/frontend/applet_controller.cpp").read_text()
assert lot37_controller.count("(std::min)(") == 5
assert "(std::min)(private_arg.size(), sizeof(controller_private_arg))" in lot37_controller
assert "(std::min)(user_arg.size(), sizeof(controller_user_arg_old))" in lot37_controller
assert "(std::min)(user_arg.size(), sizeof(controller_user_arg_new))" in lot37_controller
assert "(std::min)(update_arg.size(), sizeof(controller_update_arg))" in lot37_controller
assert "(std::min)(remapping_arg.size(), sizeof(controller_key_remapping_arg))" in lot37_controller
lot37_error = (SRC / "core/hle/service/am/frontend/applet_error.cpp").read_text()
assert "variable = T{};" in lot37_error
assert "(std::min)(data.size(), sizeof(T))" in lot37_error
assert "(std::min)(data.size(), sizeof(ErrorAppletMode))" in lot37_error
lot37_profile = (SRC / "core/hle/service/am/frontend/applet_profile_select.cpp").read_text()
assert lot37_profile.count("(std::min)(user_config.size(),") == 2
lot37_browser = (SRC / "core/hle/service/am/frontend/applet_web_browser.cpp").read_text()
assert "(std::min)(data.size(), sizeof(T))" in lot37_browser
assert "T value{};" in lot37_browser
lot37_applets = (SRC / "core/hle/service/am/frontend/applets.cpp").read_text()
assert "(std::min)(common_data.size(), sizeof(CommonArguments))" in lot37_applets
lot37_fsp = (SRC / "core/hle/service/filesystem/fsp/fsp_srv.cpp").read_text()
assert lot37_fsp.count("R_UNLESS(save_data_controller != nullptr, FileSys::ResultTargetNotFound);") == 25
assert lot37_fsp.count("R_UNLESS(romfs_controller != nullptr, FileSys::ResultTargetNotFound);") == 17
assert "R_TRY(RequireController(" not in lot37_fsp
assert lot37_fsp.index("Result FSP_SRV::OpenSaveDataFileSystem(") < lot37_fsp.index("R_UNLESS(save_data_controller != nullptr, FileSys::ResultTargetNotFound);", lot37_fsp.index("Result FSP_SRV::OpenSaveDataFileSystem("))
lot38_pm = (SRC / "core/hle/service/acc/profile_manager.cpp").read_text()
lot38_pmh = (SRC / "core/hle/service/acc/profile_manager.h").read_text()
assert "bool user_save_file_locked{};" in lot38_pmh
assert "bool user_save_file_damaged{};" in lot38_pmh
lot38_pmh_include = (ROOT / "vendor/encore-active/eden/include/core/hle/service/acc/profile_manager.h").read_text()
assert lot38_pmh_include == lot38_pmh
assert lot38_pm.count("user_save_file_locked = false;") == 1
assert lot38_pm.count("user_save_file_damaged = false;") == 2
assert "const auto status = std::filesystem::status(save_path, error);" in lot38_pm
assert "if (status.type() == std::filesystem::file_type::not_found) {" in lot38_pm
assert "if (error || !std::filesystem::is_regular_file(status) || !save.IsOpen()) {" in lot38_pm
assert "if (user_count == 0) {" in lot38_pm
assert "if (user_save_file_locked) {\n        LOG_ERROR(Service_ACC," in lot38_pm
assert "if (FS::IsFile(save_path) && !FS::RemoveFile(save_path)) {" not in lot38_pm
assert "unreadable += \".unreadable\";" in lot38_pm
assert "temporary += \".tmp\";" in lot38_pm
assert "save.Close();" in lot38_pm
assert "save.WriteObject(raw) && save.Commit();" in lot38_pm
assert (lot38_pm.index("std::filesystem::rename(temporary, save_path, error);") <
        lot38_pm.index("LOG_INFO(Service_ACC, \"Wrote profiles.dat to {}\", path_string);"))
assert (lot38_pm.index("if (user_save_file_locked) {\n        return {};\n    }") <
        lot38_pm.index("std::vector<std::string> good_uuids = FindGoodProfiles();", lot38_pm.index("ProfileManager::FindOrphanedProfiles")))
lot39_lm = (SRC / "core/hle/service/lm/lm.cpp").read_text()
lot39_lmh = (SRC / "core/hle/service/lm/lm_log_reader.h").read_text()
lot39_cmake = (SRC / "core/CMakeLists.txt").read_text()
assert "hle/service/lm/lm_log_reader.h" in lot39_cmake
assert '#include "core/hle/service/lm/lm_log_reader.h"' in lot39_lm
assert "static constexpr std::size_t MaxPendingEntries = 256;" in lot39_lm
assert "static constexpr std::size_t MaxEntrySize = 0x100000;" in lot39_lm
assert "if (entries.size() >= MaxPendingEntries && !entries.contains(entry)) {" in lot39_lm
assert "data.size() - sizeof(LogPacketHeader) > MaxEntrySize - (std::min)(base, MaxEntrySize)" in lot39_lm
assert "LogReader::ReadLeb128(log_data, offset)" in lot39_lm
assert "LogReader::ReadInteger<u32>(log_data, offset, chunk_size)" in lot39_lm
assert "LogReader::ReadInteger<u64>(log_data, offset, chunk_size)" in lot39_lm
assert "ReadAsU64(" not in lot39_lm
assert "u64 ReadLeb128(" not in lot39_lm
assert "inline std::optional<u64> ReadLeb128(std::span<const u8> data, std::size_t& offset) {" in lot39_lmh
assert "if (offset >= data.size()) {\n            return std::nullopt;" in lot39_lmh
assert "inline std::optional<T> ReadInteger(std::span<const u8> data, std::size_t& offset, u64 length) {" in lot39_lmh
assert "if (length != sizeof(T) || offset > data.size() || data.size() - offset < sizeof(T)) {" in lot39_lmh
lot40_swkbd = (SRC / "core/hle/service/am/frontend/applet_software_keyboard.cpp").read_text()
assert "const std::size_t swkbd_common_len =" in lot40_swkbd
assert "const u8* const swkbd_config_rest = swkbd_config_data.data() + swkbd_common_len;" in lot40_swkbd
assert "(std::min)(sizeof(SwkbdConfigOld2), swkbd_config_rest_size)" in lot40_swkbd
assert "(std::min)(text_check_data.size(), sizeof(SwkbdTextCheck))" in lot40_swkbd
assert "std::string_view{reinterpret_cast<const char*>(" in lot40_swkbd
assert "(std::min)(request_data.size(), sizeof(SwkbdRequestCommand))" in lot40_swkbd
assert "const std::size_t calc_command_len =" in lot40_swkbd
assert "const u8* const calc_rest = request_data.data() + calc_command_len;" in lot40_swkbd
assert "(std::min)(sizeof(SwkbdCalcArgCommon), calc_rest_size)" in lot40_swkbd
assert lot40_swkbd.count("if (request_data.size() > sizeof(SwkbdRequestCommand)) {") == 2
assert "std::u16string_view{swkbd_config_common.ok_text.data(), swkbd_config_common.ok_text.size()}" in lot40_swkbd
lot41_vfs_h = (SRC / "core/file_sys/vfs/vfs_real.h").read_text()
lot41_vfs = (SRC / "core/file_sys/vfs/vfs_real.cpp").read_text()
assert "struct RealVfsSharedState" in lot41_vfs_h
assert "std::atomic_bool alive{true};" in lot41_vfs_h
assert "std::shared_ptr<RealVfsSharedState> state;" in lot41_vfs_h
assert "static void RefreshReferenceLocked(RealVfsSharedState& state" in lot41_vfs_h
assert "static void DropReference(RealVfsSharedState& state" in lot41_vfs_h
assert "in_dtor" not in lot41_vfs_h and "in_dtor" not in lot41_vfs
assert "std::make_shared<RealVfsSharedState>()" in lot41_vfs
assert "state->alive.store(false);" in lot41_vfs
assert "RealVfsFilesystem::DropReference(*state, std::move(reference));" in lot41_vfs
assert "if (!state.alive.load())" in lot41_vfs
assert "if (!state->alive.load())" in lot41_vfs
assert "base.list_lock" not in lot41_vfs
lot42_container = (SRC / "core/hle/service/nvdrv/core/container.cpp").read_text()
lot42_nvmap = (SRC / "core/hle/service/nvdrv/core/nvmap.cpp").read_text()
lot42_nvmap_h = (SRC / "core/hle/service/nvdrv/core/nvmap.h").read_text()
assert "[[nodiscard]] std::vector<std::shared_ptr<Handle>> UnmapAllHandles(" in lot42_nvmap_h
assert "std::vector<std::shared_ptr<Handle>> released;" in lot42_nvmap
assert "for (s32 ref = 0; ref < guest_references; ++ref)" in lot42_nvmap
assert "released.push_back(std::move(handle));" in lot42_nvmap
assert "return released;" in lot42_nvmap
lot42_close = section(lot42_container, "void Container::CloseSession(SessionId session_id) {",
                      "\nSession* Container::GetSession", "lot42 CloseSession")
assert "std::vector<std::shared_ptr<NvMap::Handle>> released;" in lot42_close
assert "released = impl->file.UnmapAllHandles(session_id);" in lot42_close
assert lot42_close.index("std::vector<std::shared_ptr<NvMap::Handle>> released;") < lot42_close.index("std::unique_lock lk")
assert lot42_close.index("released = impl->file.UnmapAllHandles") < lot42_close.index("lk.unlock();")
assert lot42_close.index("lk.unlock();") < lot42_close.index("process->Close(")
lot42_test = (ROOT / "vendor/tests/ns2_gpu_identity_mapping_source.py").read_text()
assert "nvmap_cleanup_prefix = \"std::vector<std::shared_ptr<NvMap::Handle>> NvMap::UnmapAllHandles(\"" in lot42_test
assert "std::vector<std::shared_ptr<Handle>> UnmapAllHandles(SessionId session_id);" in lot42_test
assert "assert(released.size() == 4);" in lot42_test
assert "assert(released_foreign.size() == 1);" in lot42_test
lot43_renderer = (SRC / "audio_core/adsp/apps/audio_renderer/audio_renderer.cpp").read_text()
lot43_renderer_h = (SRC / "audio_core/adsp/apps/audio_renderer/audio_renderer.h").read_text()
lot43_command_buffer = (SRC / "audio_core/adsp/apps/audio_renderer/command_buffer.h").read_text()
lot43_system = (SRC / "audio_core/renderer/system.cpp").read_text()
lot43_process_h = (SRC / "core/hle/kernel/k_process.h").read_text()
assert "void AudioRenderer::SetSuspended(s32 session_id) noexcept {" in lot43_renderer
assert "command_buffers[session_id].suspended = true;" in lot43_renderer
assert "buffer.suspended = false;" in lot43_renderer
assert "void AudioRenderer::AppendSilence(Sink::SinkStream& stream) {" in lot43_renderer
assert "stream.AppendBuffer(buffer, {samples.data(), TargetSampleCount * stream.GetSystemChannels()});" in lot43_renderer
assert "if (stream.IsPaused()) {\n        stream.Start();\n    }" in lot43_renderer
assert lot43_renderer.index("if (command_buffer.suspended) {") < lot43_renderer.index("if (command_buffer.buffer != 0) {")
assert "streams[index]->WaitFreeSpace(stop_token);" in lot43_renderer
assert "static void AppendSilence(Sink::SinkStream& stream);" in lot43_renderer_h
assert "void SetSuspended(s32 session_id) noexcept;" in lot43_renderer_h
assert "class SinkStream;" in lot43_renderer_h
assert "bool suspended{}; ///< Output silence; the rest is unset" in lot43_command_buffer
lot43_send = section(lot43_system, "void System::SendCommandToDsp() {", "\nu64 System::GenerateCommand(", "lot43 SendCommandToDsp")
assert "if (remaining_command_count == 0 && process_handle->IsSuspended()) {" in lot43_send
assert "audio_renderer.SetSuspended(session_id);" in lot43_send
assert "adsp_rendered_event->Signal(core.Kernel());" in lot43_send
assert lot43_send.index("if (remaining_command_count == 0 && process_handle->IsSuspended())") < lot43_send.index("u64 command_size{0};")
assert "std::atomic<bool> m_is_suspended{};" in lot43_process_h
assert "bool m_is_suspended : 1" not in lot43_process_h
silence_body = section(lot43_renderer, "void AudioRenderer::AppendSilence(Sink::SinkStream& stream) {", "\n}\n", "lot43 AppendSilence")
silence_fixture = r'''
#include <array>
#include <cassert>
#include <cstdint>
#include <cstdio>
#include <span>
#include <vector>
using u32 = std::uint32_t;
using u64 = std::uint64_t;
using s16 = std::int16_t;
constexpr u32 TargetSampleCount = 240;
constexpr u32 MaxChannels = 6;
namespace Sink {
struct Word {
    u64 value{};
    constexpr Word() = default;
    constexpr Word(u64 v) : value(v) {}
    constexpr operator u64() const { return value; }
};
struct Flag {
    bool value{};
    constexpr Flag() = default;
    constexpr Flag(bool v) : value(v) {}
    constexpr operator bool() const { return value; }
};
struct SinkBuffer { Word frames; Word frames_played; Word tag; Flag consumed; };
struct SinkStream {
    bool paused{true};
    u32 system_channels{6};
    u32 append_calls{};
    SinkBuffer last{};
    std::vector<s16> samples;
    void AppendBuffer(SinkBuffer& buffer, std::span<s16> input) {
        ++append_calls;
        last = buffer;
        samples.assign(input.begin(), input.end());
    }
    bool IsPaused() const { return paused; }
    void Start() { paused = false; }
    u32 GetSystemChannels() const { return system_channels; }
};
}
struct AudioRenderer { static void AppendSilence(Sink::SinkStream& stream); };
void AudioRenderer::AppendSilence(Sink::SinkStream& stream) {
__BODY__
}
int main() {
    Sink::SinkStream paused;
    AudioRenderer::AppendSilence(paused);
    assert(paused.append_calls == 1 && paused.last.frames == TargetSampleCount);
    assert(paused.last.frames_played == 0 && paused.last.tag == 0 && !paused.last.consumed);
    assert(!paused.paused && paused.samples.size() == TargetSampleCount * 6);
    for (const s16 sample : paused.samples) assert(sample == 0);
    Sink::SinkStream stereo;
    stereo.paused = false;
    stereo.system_channels = 2;
    AudioRenderer::AppendSilence(stereo);
    assert(!stereo.paused && stereo.append_calls == 1 && stereo.samples.size() == TargetSampleCount * 2);
    std::puts("NS2_AUDIO_SUSPEND_SILENCE_HOST_PASS");
}
'''.replace("__BODY__", silence_body)
compile_and_run("audio-suspend-silence", silence_fixture)

lot44_funcs = (SRC / "core/file_sys/common_funcs.h").read_text()
lot44_fsp = (SRC / "core/hle/service/filesystem/fsp/fsp_srv.cpp").read_text()
assert "Gets the Switch 1 counterpart of a Switch 2 title ID." in lot44_funcs
switch1_body = section(lot44_funcs,
    "[[nodiscard]] constexpr u64 GetSwitch1ApplicationID(u64 title_id) {",
    "\n}\n", "lot44 GetSwitch1ApplicationID")
assert "constexpr u64 platform_mask = 0xFF00000000000000;" in switch1_body
assert "constexpr u64 switch2_platform = 0x0400000000000000;" in switch1_body
assert "constexpr u64 switch1_platform = 0x0100000000000000;" in switch1_body
assert "if ((title_id & platform_mask) != switch2_platform) {\n        return title_id;\n    }" in switch1_body
assert "return (title_id & ~platform_mask) | switch1_platform;" in switch1_body
switch1_fixture = r'''
#include <cassert>
#include <cstdint>
#include <cstdio>
using u64 = std::uint64_t;
[[nodiscard]] constexpr u64 GetSwitch1ApplicationID(u64 title_id) {
__BODY__
}
int main() {
    static_assert(GetSwitch1ApplicationID(0x0400000000123000ULL) == 0x0100000000123000ULL);
    static_assert(GetSwitch1ApplicationID(0x0100000000123000ULL) == 0x0100000000123000ULL);
    static_assert(GetSwitch1ApplicationID(0x0000000000123000ULL) == 0x0000000000123000ULL);
    static_assert(GetSwitch1ApplicationID(0x0400000000123FFFULL) == 0x0100000000123FFFULL);
    assert(GetSwitch1ApplicationID(0x0400000000123000ULL) == 0x0100000000123000ULL);
    assert(GetSwitch1ApplicationID(0x0100000000123000ULL) == 0x0100000000123000ULL);
    assert(GetSwitch1ApplicationID(0x0000000000123000ULL) == 0x0000000000123000ULL);
    std::puts("NS2_FSP_SWITCH1_MANUAL_HOST_PASS");
}
'''.replace("__BODY__", switch1_body)
compile_and_run("fsp-switch1-manual", switch1_fixture)
lot44_manual = section(lot44_fsp, "Result FSP_SRV::OpenFileSystemWithPatch(",
                       "\n}\n", "lot44 OpenFileSystemWithPatch")
assert "ASSERT(" not in lot44_manual.replace("// to terminate the entire PS5 emulator process with ASSERT().", "")
assert "R_UNLESS(type == FileSystemProxyType::Manual, FileSys::ResultNotImplemented);" in lot44_manual
assert "R_UNLESS(romfs_controller != nullptr, FileSys::ResultTargetNotFound);" in lot44_manual
assert "constexpr auto manual_type = FileSys::ContentRecordType::HtmlDocument;" in lot44_manual
assert lot44_manual.count("romfs_controller->OpenPatchedRomFS(") == 2
assert "auto manual_romfs = romfs_controller->OpenPatchedRomFS(open_program_id, manual_type);" in lot44_manual
assert "if (manual_romfs == nullptr &&\n        FileSys::GetBaseTitleID(open_program_id) ==\n            FileSys::GetBaseTitleID(system.GetApplicationProcessProgramID())) {" in lot44_manual
assert "system.GetAppLoader().ReadManualRomFS(manual_romfs);" in lot44_manual
assert "if (const u64 switch1_id = FileSys::GetSwitch1ApplicationID(open_program_id);\n        manual_romfs == nullptr && switch1_id != open_program_id) {" in lot44_manual
assert "manual_romfs = romfs_controller->OpenPatchedRomFS(switch1_id, manual_type);" in lot44_manual
assert "LOG_INFO(Service_FS, \"Using the manual of the Switch 1 application {:016X}\"," in lot44_manual
assert lot44_manual.index("system.GetAppLoader().ReadManualRomFS(manual_romfs);") < lot44_manual.index("const u64 switch1_id")
assert lot44_manual.index("const u64 switch1_id") < lot44_manual.index("const auto extracted_romfs =")
assert "const auto extracted_romfs =\n        manual_romfs != nullptr ? FileSys::ExtractRomFS(manual_romfs) : nullptr;" in lot44_manual
assert "if (extracted_romfs == nullptr) {\n        LOG_ERROR(Service_FS, \"No manual found for {:016X}\", open_program_id);\n        R_RETURN(FileSys::ResultTargetNotFound);\n    }" in lot44_manual
assert lot44_manual.rstrip().endswith("R_SUCCEED();")

lot45_gp = (SRC / "video_core/renderer_vulkan/vk_graphics_pipeline_cost.cpp").read_text()
lot45_tc = (SRC / "video_core/renderer_vulkan/vk_texture_cache_cost.cpp").read_text()
lot45_tc_h = (SRC / "video_core/renderer_vulkan/vk_texture_cache.h").read_text()
lot45_rast_h = (SRC / "video_core/renderer_vulkan/vk_rasterizer.h").read_text()
lot45_rast = (SRC / "video_core/renderer_vulkan/vulkan_rasterizer.cpp").read_text()
lot45_draw = section(lot45_gp,
    "bool GraphicsPipeline::ConfigureDraw(const RescalingPushConstant& rescaling,",
    "\n}\n", "lot45 ConfigureDraw")
assert "if (const Framebuffer* const framebuffer = DrawFramebuffer();" in lot45_draw
assert "framebuffer && framebuffer->NumImages() > 0 &&" in lot45_draw
assert "framebuffer->Samples() != MaxwellToVK::MsaaMode(key.state.msaa_mode)) {" in lot45_draw
assert "static std::atomic<u32> logged{};" in lot45_draw
assert "logged.fetch_add(1, std::memory_order_relaxed) < 8" in lot45_draw
assert "LOG_WARNING(Render_Vulkan," in lot45_draw
assert lot45_draw.index("DrawFramebuffer();") < lot45_draw.index("guest_descriptor_queue.UpdateCount()")
assert "bool leaves_out_depth{};" in lot45_tc_h
assert "[[nodiscard]] bool LeavesOutDepth() const noexcept {\n        return leaves_out_depth;\n    }" in lot45_tc_h
assert "void ClearFramebuffer(Tegra::Engines::Maxwell3D::Regs& regs, u32 layer_count,\n                          const Framebuffer* framebuffer, bool use_color, bool use_depth,\n                          bool use_stencil);" in lot45_rast_h
lot45_create = section(lot45_tc, "void Framebuffer::CreateFramebuffer(", "\n}\n",
                       "lot45 CreateFramebuffer")
assert "leaves_out_depth = false;" in lot45_create
assert "const auto host_extent = [&](const ImageView& view) {" in lot45_create
assert "VideoCommon::SamplesLog2(static_cast<int>(view.Samples()));" in lot45_create
assert "const VkExtent2D color_extent = host_extent(*color_buffer);" in lot45_create
assert "const bool depth_buffer_attachable = depth_buffer && depth_buffer->RenderTarget();" in lot45_create
assert "const bool mixed_samples_target = IsMixedSamplesTarget(color_buffers, depth_buffer);" in lot45_create
assert "const bool depth_samples_differ = depth_buffer_attachable && num_colors > 0 &&\n                                      depth_buffer->Samples() != samples &&\n                                      !mixed_samples_target;" in lot45_create
assert "leaves_out_depth = depth_samples_differ;" in lot45_create
assert "if (depth_samples_differ) {\n        static std::atomic<u32> logged{};" in lot45_create
assert "logged.fetch_add(1, std::memory_order_relaxed) < 8" in lot45_create
assert "if (depth_buffer_attachable && !depth_samples_differ) {\n        const VkExtent2D depth_extent = host_extent(*depth_buffer);" in lot45_create
assert "if (IsMixedSamplesTarget(color_buffers, depth_buffer)) {\n        const VkExtent2D extent = clamp_extent(\n            {(std::min)(render_area.width, width), (std::min)(render_area.height, height)});\n        CreateMixedSamplesFramebuffer(runtime, color_buffers, attachments, renderpass_key,\n                                      layers, extent);\n        return;\n    }" in lot45_create
assert "renderpass_key.depth_format = PixelFormat::Invalid;" in lot45_create
assert lot45_create.index("leaves_out_depth = false;") < lot45_create.index("const auto host_extent")
assert lot45_create.index("const VkExtent2D color_extent") < lot45_create.index("depth_samples_differ =")
assert lot45_create.index("leaves_out_depth = depth_samples_differ;") < lot45_create.index("if (IsMixedSamplesTarget(color_buffers, depth_buffer))")
assert "if (framebuffer->LeavesOutDepth() && (use_depth || use_stencil)) {" in lot45_rast
assert "ClearFramebuffer(regs, layer_count, framebuffer, true, false, false);" in lot45_rast
assert "ClearFramebuffer(regs, layer_count, texture_cache.GetFramebuffer(0), false, use_depth,\n                         use_stencil);" in lot45_rast
assert "ClearFramebuffer(regs, layer_count, framebuffer, use_color, use_depth, use_stencil);" in lot45_rast
assert lot45_rast.index("std::scoped_lock lock{texture_cache.mutex};") < lot45_rast.index("framebuffer->LeavesOutDepth()")
assert lot45_rast.index("framebuffer->LeavesOutDepth()") < lot45_rast.index("void RasterizerVulkan::ClearFramebuffer(")
lot45_samples_helper = (SRC / "video_core/texture_cache/samples_helper.h").read_text()
lot45_samples_log2 = section(lot45_samples_helper,
    "[[nodiscard]] inline std::pair<int, int> SamplesLog2(int num_samples) {",
    "\n}\n", "lot45 SamplesLog2")
lot45_lambda_start = lot45_tc.index("    const auto host_extent = [&](const ImageView& view) {")
lot45_lambda_end = lot45_tc.index("\n    };", lot45_lambda_start) + len("\n    };")
lot45_host_extent = lot45_tc[lot45_lambda_start:lot45_lambda_end]
lot45_mixed_start = lot45_tc.index("static bool IsMixedSamplesTarget(")
lot45_mixed_end = lot45_tc.index("\n}\n", lot45_mixed_start) + len("\n}\n")
lot45_mixed_func = lot45_tc[lot45_mixed_start:lot45_mixed_end]
lot45_decision_start = lot45_tc.index("    const bool depth_buffer_attachable =")
lot45_decision_end = lot45_tc.index("    leaves_out_depth = depth_samples_differ;", lot45_decision_start) + len("    leaves_out_depth = depth_samples_differ;")
lot45_decision = lot45_tc[lot45_decision_start:lot45_decision_end]
lot45_skip_start = lot45_gp.index("    if (const Framebuffer* const framebuffer = DrawFramebuffer();")
lot45_skip_end = lot45_gp.index("    if (guest_descriptor_queue.UpdateCount()", lot45_skip_start)
lot45_skip = lot45_gp[lot45_skip_start:lot45_skip_end]
lot45_clear_start = lot45_rast.index("    if (framebuffer->LeavesOutDepth() && (use_depth || use_stencil)) {")
lot45_clear_end = lot45_rast.index("    ClearFramebuffer(regs, layer_count, framebuffer, use_color, use_depth, use_stencil);", lot45_clear_start) + len("    ClearFramebuffer(regs, layer_count, framebuffer, use_color, use_depth, use_stencil);")
lot45_clear = lot45_rast[lot45_clear_start:lot45_clear_end]
msaa_fixture = r'''
#include <algorithm>
#include <array>
#include <atomic>
#include <cassert>
#include <cstddef>
#include <cstdint>
#include <cstdio>
#include <span>
#include <utility>
using u32 = std::uint32_t;
enum VkSampleCountFlagBits : u32 {
    VK_SAMPLE_COUNT_1_BIT = 1,
    VK_SAMPLE_COUNT_2_BIT = 2,
    VK_SAMPLE_COUNT_4_BIT = 4,
    VK_SAMPLE_COUNT_8_BIT = 8,
};
struct VkExtent2D { u32 width{}; u32 height{}; };
struct Resolution {
    u32 scale{1};
    u32 ScaleUp(u32 value) const { return value * scale; }
};
#define ASSERT_MSG(...) ((void)0)
namespace VideoCommon {
[[nodiscard]] inline std::pair<int, int> SamplesLog2(int num_samples) {
__SAMPLES_LOG2_BODY__
}
}
constexpr std::size_t NUM_RT = 8;
struct ImageView {
    bool rt{true};
    VkSampleCountFlagBits samples{VK_SAMPLE_COUNT_1_BIT};
    struct { u32 width{}; u32 height{}; } size;
    bool RenderTarget() const { return rt; }
    VkSampleCountFlagBits Samples() const { return samples; }
};
__MIXED_FUNC__
struct DepthDecision {
    bool attachable{};
    bool mixed{};
    bool differ{};
    bool leaves_out{};
};
DepthDecision Decide(std::span<ImageView*, NUM_RT> color_buffers, const ImageView* depth_buffer,
                     u32 num_colors, VkSampleCountFlagBits samples) {
    bool leaves_out_depth = false;
__DECISION__
    return {depth_buffer_attachable, mixed_samples_target, depth_samples_differ, leaves_out_depth};
}
struct Framebuffer {
    u32 images{1};
    VkSampleCountFlagBits samples{VK_SAMPLE_COUNT_1_BIT};
    bool leaves_out_depth{};
    u32 NumImages() const { return images; }
    VkSampleCountFlagBits Samples() const { return samples; }
    bool LeavesOutDepth() const { return leaves_out_depth; }
};
struct PipelineKeyState { int msaa_mode{}; };
struct PipelineKey { PipelineKeyState state; };
PipelineKey key;
namespace MaxwellToVK {
VkSampleCountFlagBits MsaaMode(int mode) { return static_cast<VkSampleCountFlagBits>(mode); }
}
Framebuffer* g_framebuffer{};
Framebuffer* DrawFramebuffer() { return g_framebuffer; }
#define LOG_WARNING(...) ((void)0)
bool DrawSamples() {
__SKIP__
    return true;
}
struct Regs {};
struct TextureCacheMock {
    Framebuffer color_fb;
    Framebuffer depth_fb;
    Framebuffer* GetFramebuffer(std::uint8_t slots = 0xff) {
        return slots == 0xff ? &color_fb : &depth_fb;
    }
};
struct ClearCall { const Framebuffer* fb{}; bool color{}; bool depth{}; bool stencil{}; };
std::array<ClearCall, 4> calls{};
u32 call_count{};
void ClearFramebuffer(Regs&, u32, const Framebuffer* fb, bool color, bool depth, bool stencil) {
    assert(call_count < calls.size());
    calls[call_count++] = {fb, color, depth, stencil};
}
struct ClearHarness {
    TextureCacheMock texture_cache;
    Regs regs;
    u32 layer_count{3};
    bool use_color{};
    bool use_depth{};
    bool use_stencil{};
    void Run() {
        const Framebuffer* const framebuffer = texture_cache.GetFramebuffer();
__CLEAR__
    }
};
int main() {
    ImageView view;
    Resolution runtime_resolution;
    const auto& resolution = runtime_resolution;
    bool is_rescaled = false;
__HOST_EXTENT__
    view.size = {2560, 2560};
    view.samples = VK_SAMPLE_COUNT_4_BIT;
    VkExtent2D extent = host_extent(view);
    assert(extent.width == 1280 && extent.height == 1280);
    view.size = {1920, 1080};
    view.samples = VK_SAMPLE_COUNT_1_BIT;
    extent = host_extent(view);
    assert(extent.width == 1920 && extent.height == 1080);
    view.size = {0, 0};
    extent = host_extent(view);
    assert(extent.width == 1 && extent.height == 1);
    view.size = {2560, 2560};
    view.samples = VK_SAMPLE_COUNT_4_BIT;
    is_rescaled = true;
    runtime_resolution.scale = 2;
    extent = host_extent(view);
    assert(extent.width == 2560 && extent.height == 2560);

    std::array<ImageView*, NUM_RT> colors{};
    ImageView color1;
    ImageView color4;
    ImageView depth1;
    ImageView depth2;
    ImageView depth4;
    color1.samples = VK_SAMPLE_COUNT_1_BIT;
    color4.samples = VK_SAMPLE_COUNT_4_BIT;
    depth1.samples = VK_SAMPLE_COUNT_1_BIT;
    depth2.samples = VK_SAMPLE_COUNT_2_BIT;
    depth4.samples = VK_SAMPLE_COUNT_4_BIT;
    colors[0] = &color1;
    DepthDecision decision = Decide(colors, &depth4, 1, VK_SAMPLE_COUNT_1_BIT);
    assert(decision.mixed && !decision.differ && !decision.leaves_out);
    colors[0] = &color4;
    decision = Decide(colors, &depth1, 1, VK_SAMPLE_COUNT_4_BIT);
    assert(!decision.mixed && decision.differ && decision.leaves_out);
    decision = Decide(colors, &depth2, 1, VK_SAMPLE_COUNT_4_BIT);
    assert(!decision.mixed && decision.differ && decision.leaves_out);
    decision = Decide(colors, &depth4, 1, VK_SAMPLE_COUNT_4_BIT);
    assert(!decision.mixed && !decision.differ && !decision.leaves_out);
    colors[0] = nullptr;
    decision = Decide(colors, &depth4, 0, VK_SAMPLE_COUNT_1_BIT);
    assert(!decision.mixed && !decision.differ && !decision.leaves_out);

    Framebuffer fb1;
    fb1.samples = VK_SAMPLE_COUNT_1_BIT;
    g_framebuffer = &fb1;
    key.state.msaa_mode = VK_SAMPLE_COUNT_4_BIT;
    assert(!DrawSamples());
    key.state.msaa_mode = VK_SAMPLE_COUNT_1_BIT;
    assert(DrawSamples());
    fb1.images = 0;
    key.state.msaa_mode = VK_SAMPLE_COUNT_4_BIT;
    assert(DrawSamples());
    g_framebuffer = nullptr;
    assert(DrawSamples());

    ClearHarness harness;
    harness.texture_cache.color_fb.leaves_out_depth = true;
    harness.use_color = true;
    harness.use_depth = true;
    harness.Run();
    assert(call_count == 2);
    assert(calls[0].fb == &harness.texture_cache.color_fb && calls[0].color &&
           !calls[0].depth && !calls[0].stencil);
    assert(calls[1].fb == &harness.texture_cache.depth_fb && !calls[1].color &&
           calls[1].depth && !calls[1].stencil);
    call_count = 0;
    harness.use_depth = false;
    harness.Run();
    assert(call_count == 1 && calls[0].fb == &harness.texture_cache.color_fb &&
           calls[0].color && !calls[0].depth && !calls[0].stencil);
    call_count = 0;
    harness.use_color = false;
    harness.use_stencil = true;
    harness.Run();
    assert(call_count == 1 && calls[0].fb == &harness.texture_cache.depth_fb &&
           !calls[0].color && !calls[0].depth && calls[0].stencil);
    call_count = 0;
    harness.texture_cache.color_fb.leaves_out_depth = false;
    harness.use_color = true;
    harness.use_depth = true;
    harness.use_stencil = true;
    harness.Run();
    assert(call_count == 1 && calls[0].fb == &harness.texture_cache.color_fb &&
           calls[0].color && calls[0].depth && calls[0].stencil);
    std::puts("NS2_VULKAN_MSAA_SAMPLES_HOST_PASS");
}
'''
msaa_fixture = (msaa_fixture
    .replace("__SAMPLES_LOG2_BODY__", lot45_samples_log2)
    .replace("__MIXED_FUNC__", lot45_mixed_func)
    .replace("__DECISION__", lot45_decision)
    .replace("__SKIP__", lot45_skip)
    .replace("__CLEAR__", lot45_clear)
    .replace("__HOST_EXTENT__", lot45_host_extent))
compile_and_run("vulkan-msaa-samples", msaa_fixture)

# --- Lichii #3707: whole-image ASTC decodes share one host submit ------------
lot46_cp = (SRC / "video_core/renderer_vulkan/vk_compute_pass_cost.cpp").read_text()
lot46_cp_h = (SRC / "video_core/renderer_vulkan/vk_compute_pass.h").read_text()
lot46_tc = (SRC / "video_core/renderer_vulkan/vk_texture_cache_cost.cpp").read_text()
assert "constexpr u32 ASTC_FLUSH_BATCH = 8;" in lot46_cp
assert "constexpr size_t MAX_QUEUED_ASTC_BYTES = size_t{16} << 20;" in lot46_cp
lot46_assemble = section(lot46_cp, "void ASTCDecoderPass::Assemble(", "\n}\n",
                         "lot46 Assemble")
assert "scheduler.Flush();" not in lot46_assemble
assert "scheduler.Finish();" not in lot46_assemble
lot46_tail = lot46_assemble[lot46_assemble.index("if (layer_count == 0) {"):]
assert "++queued_decodes;" in lot46_tail
assert "queued_bytes += map.mapped_span.size();" in lot46_tail
assert "if (queued_decodes >= ASTC_FLUSH_BATCH || queued_bytes >= MAX_QUEUED_ASTC_BYTES) {" in lot46_tail
assert (lot46_tail.index("++queued_decodes;") <
        lot46_tail.index("queued_bytes += map.mapped_span.size();") <
        lot46_tail.index("SubmitQueuedDecodes();"))
lot46_pending = section(lot46_cp, "void ASTCDecoderPass::FlushPending() {\n", "\n}\n",
                        "lot46 FlushPending")
lot46_submit = section(lot46_cp, "void ASTCDecoderPass::SubmitQueuedDecodes() {\n", "\n}\n",
                       "lot46 SubmitQueuedDecodes")
assert lot46_submit.count("scheduler.Flush();") == 1
assert lot46_submit.index("queued_decodes = 0;") < lot46_submit.index("scheduler.Flush();")
assert lot46_submit.index("queued_bytes = 0;") < lot46_submit.index("scheduler.Flush();")
assert lot46_submit.index("VulkanTimer(12)") < lot46_submit.index("scheduler.Flush();")
assert "scheduler.Flush();" not in lot46_pending
assert (lot46_pending.index("if (queued_decodes == 0) {") <
        lot46_pending.index("!scheduler.RecordedSinceSubmit()") <
        lot46_pending.index("SubmitQueuedDecodes();"))
for token in ("void FlushPending();", "void SubmitQueuedDecodes();",
              "u32 queued_decodes{};", "size_t queued_bytes{};"):
    assert lot46_cp_h.count(token) == 1, token
lot46_tick = section(lot46_tc, "void TextureCacheRuntime::TickFrame() {\n", "\n}\n",
                     "lot46 TickFrame")
assert lot46_tick.count("astc_decoder_pass->FlushPending();") == 1
assert (lot46_tick.index("if (astc_decoder_pass) {") <
        lot46_tick.index("astc_decoder_pass->FlushPending();") <
        lot46_tick.index("#ifdef PS5_NATIVE"))

lot46_fixture = r'''
#include <cassert>
#include <cstddef>
#include <cstdint>
#include <cstdio>
using u32 = std::uint32_t;
using size_t = std::size_t;
constexpr u32 ASTC_FLUSH_BATCH = 8;
constexpr size_t MAX_QUEUED_ASTC_BYTES = size_t{16} << 20;
static unsigned timer_events{};
struct Timer { explicit Timer(unsigned) {} ~Timer() { ++timer_events; } };
namespace Eden::Performance { using VulkanTimer = Timer; }
struct Scheduler {
    u32 flushes{};
    bool recorded{true};
    bool RecordedSinceSubmit() const { return recorded; }
    void Flush() { ++flushes; recorded = false; }
};
struct Pass {
    Scheduler& scheduler;
    u32 queued_decodes{};
    size_t queued_bytes{};
    void Queue(size_t bytes) {
        ++queued_decodes;
        queued_bytes += bytes;
        if (queued_decodes >= ASTC_FLUSH_BATCH || queued_bytes >= MAX_QUEUED_ASTC_BYTES) {
            SubmitQueuedDecodes();
        }
    }
void FlushPending() {
__PENDING__
}
void SubmitQueuedDecodes() {
__SUBMIT__
}
};
int main() {
    Scheduler scheduler;
    Pass pass{scheduler};
    pass.FlushPending();
    assert(scheduler.flushes == 0);
    for (u32 i = 0; i < ASTC_FLUSH_BATCH - 1; ++i) pass.Queue(1024);
    assert(scheduler.flushes == 0 && pass.queued_decodes == 7 && pass.queued_bytes == 7 * 1024);
    pass.FlushPending();
    assert(scheduler.flushes == 1 && pass.queued_decodes == 0 && pass.queued_bytes == 0);
    pass.Queue(1024);
    scheduler.recorded = false;
    pass.FlushPending();
    assert(scheduler.flushes == 1 && pass.queued_decodes == 0 && pass.queued_bytes == 0);
    scheduler.recorded = true;
    for (u32 i = 0; i < ASTC_FLUSH_BATCH; ++i) pass.Queue(4096);
    assert(scheduler.flushes == 2 && pass.queued_decodes == 0 && pass.queued_bytes == 0);
    scheduler.recorded = true;
    pass.Queue(MAX_QUEUED_ASTC_BYTES);
    assert(scheduler.flushes == 3 && pass.queued_decodes == 0 && pass.queued_bytes == 0);
    pass.Queue(MAX_QUEUED_ASTC_BYTES - 1);
    assert(scheduler.flushes == 3 && pass.queued_decodes == 1);
    pass.Queue(1);
    assert(scheduler.flushes == 4 && pass.queued_decodes == 0 && pass.queued_bytes == 0);
    scheduler.recorded = true;
    pass.Queue(1024);
    pass.FlushPending();
    assert(scheduler.flushes == 5 && pass.queued_decodes == 0 && pass.queued_bytes == 0);
    pass.FlushPending();
    assert(scheduler.flushes == 5);
    std::puts("NS2_ASTC_BATCH_SUBMIT_HOST_PASS");
}
'''
lot46_fixture = (lot46_fixture
    .replace("__PENDING__", lot46_pending)
    .replace("__SUBMIT__", lot46_submit))
compile_and_run("vulkan-astc-batch-submit", lot46_fixture)

# --- Lot53: runtime regressions (FC27 staging OOM/nvmap, DKB 16-byte release,
# Pokopia MME operands, MKW GSV 1291 diagnostic) ---
lot53_tc = (SRC / "video_core/renderer_vulkan/vk_texture_cache_cost.cpp").read_text()
lot53_upload = section(lot53_tc, "StagingBufferRef TextureCacheRuntime::UploadStagingBuffer(",
                       "\n}\n", "lot53 UploadStagingBuffer")
assert "catch (const vk::Exception& e)" in lot53_upload
assert "VK_ERROR_OUT_OF_DEVICE_MEMORY" in lot53_upload
assert "VK_ERROR_OUT_OF_HOST_MEMORY" in lot53_upload
assert "astc_decoder_pass->FlushPending();" in lot53_upload
assert lot53_upload.count("staging_buffer_pool.Request(") == 2
lot53_tc_desktop = (SRC / "video_core/renderer_vulkan/vk_texture_cache.cpp").read_text()
lot53_upload_desktop = section(lot53_tc_desktop,
                               "StagingBufferRef TextureCacheRuntime::UploadStagingBuffer(",
                               "\n}\n", "lot53 desktop UploadStagingBuffer")
assert "catch (const vk::Exception& e)" not in lot53_upload_desktop
assert "return staging_buffer_pool.Request(size, MemoryUsage::Upload, deferred);" in lot53_upload_desktop
lot53_tick_desktop = section(lot53_tc_desktop, "void TextureCacheRuntime::TickFrame() {\n",
                             "\n}\n", "lot53 desktop TickFrame")
assert "astc_decoder_pass->FlushPending();" not in lot53_tick_desktop
lot53_cp_desktop = (SRC / "video_core/renderer_vulkan/vk_compute_pass.cpp").read_text()
lot53_assemble_desktop = section(lot53_cp_desktop, "void ASTCDecoderPass::Assemble(",
                                 "\n}\n", "lot53 desktop ASTC Assemble")
assert "scheduler.Finish();" in lot53_assemble_desktop
assert "ASTC_FLUSH_BATCH" not in lot53_cp_desktop
assert "SubmitQueuedDecodes" not in lot53_cp_desktop
lot53_nvmap = (SRC / "core/hle/service/nvdrv/devices/nvmap.cpp").read_text()
for token in ("EDEN_NVMAP_MAP_FAILED_DETAIL", "EDEN_NVMAP_MAP_BLOCK",
              "process->GetPageTable().QueryInfo(",
              "process->GetPageTable().Contains(",
              "Kernel::Svc::PageInfo page_info{};",
              "block_index < 16 && cursor < range_end"):
    assert token in lot53_nvmap, token
assert "                Svc::PageInfo page_info{};" not in lot53_nvmap
lot53_sem = (SRC / "video_core/engines/native_ampere_semaphore.h").read_text()
for token in ("IsLegacyRelease16Byte", "(control & 0x1fU) == 2U",
              "(control & (1U << 24)) == 0"):
    assert token in lot53_sem, token
lot53_puller = (SRC / "video_core/engines/puller.cpp").read_text()
for token in ("NativeSemaphore::IsLegacyRelease16Byte(control)",
              "const size_t access_size = legacy_16byte ? 16U : sizeof(u32);",
              "memory->Write<u64>(address + sizeof(u64), timestamp)",
              "memory->Write<u64>(address, static_cast<u64>(value))",
              "Ampere SEMAPHORED: unsupported control=0x%x",
              "outcome.failure_x, outcome.failure_y",
              "result.failure_x, result.failure_y"):
    assert token in lot53_puller, token
lot53_macro = (SRC / "video_core/macro_turing.h").read_text()
for token in ("Word failure_op{};", "Word failure_x{};", "Word failure_y{};",
              "rejected.failure_x = failure_x;"):
    assert token in lot53_macro, token
lot53_gsv = (SRC / "core/hle/service/am/service/graphics_supervisor.cpp").read_text()
lot53_feature = section(
    lot53_gsv, "void IGraphicsSupervisor::CalculateFeatureImagePoolRequirements(",
    "static std::optional<NativeImageRequirements> ParseNativeImageSizingRequest(",
    "lot53 GSV feature pool")
for token in ("EDEN_NS2_GSV_FEATURE_POOL", "preference[0], preference[1]",
              "packet[18]", "request ? request->size : 0"):
    assert token in lot53_feature, token

# --- Eglantine #1260: NCA sections open on first use -------------------------
nca_archive = (SRC / "core/file_sys/content_archive.cpp").read_text()
nca_archive_h = (SRC / "core/file_sys/content_archive.h").read_text()
assert "base_reader = base_nca ? base_nca->reader : nullptr;" in nca_archive
assert "if (!reader->HasFsInfo(i) || R_FAILED(header_reader.Initialize(*reader, i)))" in nca_archive
assert "section.partition = header_reader.GetFsType() == NcaFsHeader::FsType::PartitionFs;" in nca_archive
assert "Result rc = fs.OpenStorage(&filesystems[i]" not in nca_archive
assert "NcaFileSystemDriver fs(base_nca ? base_nca->reader : nullptr, reader);" not in nca_archive
assert nca_archive.count("header_reader.GetEncryptionType() == NcaFsHeader::EncryptionType::AesCtrEx") == 1
assert "void NCA::OpenSection(Section& section) const {" in nca_archive
assert "LOG_ERROR(Loader, \"Cannot open section {} of {}\", section.index, file->GetName());" in nca_archive
assert "section.storage = nullptr;" in nca_archive
assert "section.partition_fs = std::move(pfs);" in nca_archive
for required in ("struct Section {", "void OpenSection(Section& section) const;",
                 "mutable std::mutex sections_mutex;", "mutable std::vector<Section> sections;",
                 "std::shared_ptr<NcaReader> base_reader;"):
    assert required in nca_archive_h, required
for removed in ("std::vector<VirtualDir> dirs;", "std::vector<VirtualFile> files;",
                "VirtualFile romfs = nullptr;", "VirtualDir exefs = nullptr;",
                "VirtualDir logo = nullptr;"):
    assert removed not in nca_archive_h, removed
assert nca_archive_h.count("#include <mutex>") == 1

def nca_function(signature: str) -> str:
    assert nca_archive.count(signature) == 1, signature
    start = nca_archive.index(signature)
    depth = 0
    for pos in range(start, len(nca_archive)):
        if nca_archive[pos] == "{":
            depth += 1
        elif nca_archive[pos] == "}":
            depth -= 1
            if depth == 0:
                return nca_archive[start:pos + 1]
    raise AssertionError(signature)

lot47_methods = {}
for name, signature in (
        ("open", "void NCA::OpenSection(Section& section) const {"),
        ("files", "std::vector<VirtualFile> NCA::GetFiles() const {"),
        ("dirs", "std::vector<VirtualDir> NCA::GetSubdirectories() const {"),
        ("romfs", "VirtualFile NCA::GetRomFS() const {"),
        ("exefs", "VirtualDir NCA::GetExeFS() const {"),
        ("logo", "VirtualDir NCA::GetLogoPartition() const {")):
    body = nca_function(signature)
    assert "std::scoped_lock lock{sections_mutex};" in body or name == "open"
    lot47_methods[name] = body
assert "if (section.opened)" in lot47_methods["open"]
assert "if (section.partition) {\n            continue;\n        }" in lot47_methods["files"]
assert "if (!section.partition) {\n            continue;\n        }" in lot47_methods["dirs"]
assert "!IsDirectoryExeFS(section.partition_fs) &&" in lot47_methods["logo"]
assert "return section.partition_fs;" in lot47_methods["exefs"]
lot47_fixture = r'''
#include <cassert>
#include <cstdint>
#include <cstdio>
#include <memory>
#include <mutex>
#include <string>
#include <utility>
#include <vector>
using s32 = std::int32_t;
struct Result { int code{}; };
inline bool R_FAILED(const Result& result) { return result.code < 0; }
#define LOG_ERROR(...) ((void)0)
namespace Loader {
enum class ResultStatus { Success, ErrorBadNCAHeader, ErrorBadPFSHeader };
}
enum class Kind { RomFs = 0, ExeFS = 1, Logo = 2, Other = 3 };
struct FakeFile {
    Kind kind{Kind::RomFs};
    bool partition_ok{true};
    const std::string& GetName() const { return name; }
    std::string name{"test.nca"};
};
using VirtualFile = std::shared_ptr<FakeFile>;
struct PartitionFilesystem {
    bool exefs{};
    bool logo{};
    bool ok{true};
    explicit PartitionFilesystem(VirtualFile storage) {
        if (!storage) {
            ok = false;
            return;
        }
        exefs = storage->kind == Kind::ExeFS;
        logo = storage->kind == Kind::Logo;
        ok = storage->partition_ok && storage->kind != Kind::Other;
    }
    Loader::ResultStatus GetStatus() const {
        return ok ? Loader::ResultStatus::Success : Loader::ResultStatus::ErrorBadPFSHeader;
    }
};
using VirtualDir = std::shared_ptr<PartitionFilesystem>;
inline bool IsDirectoryExeFS(const VirtualDir& pfs) { return pfs && pfs->exefs; }
inline bool IsDirectoryLogoPartition(const VirtualDir& pfs) { return pfs && pfs->logo; }
struct NcaReader {};
struct NcaFsHeaderReader {};
struct OpenLog {
    std::vector<s32> order;
    int calls{};
    s32 fail_section{-1};
};
OpenLog g_open;
std::vector<Kind> g_section_kind;
std::vector<bool> g_partition_bad;
struct NcaFileSystemDriver {
    NcaFileSystemDriver(std::shared_ptr<NcaReader>, std::shared_ptr<NcaReader>) {}
    Result OpenStorage(VirtualFile* out, NcaFsHeaderReader*, s32 index) {
        ++g_open.calls;
        g_open.order.push_back(index);
        if (g_open.fail_section == index) {
            return {-1};
        }
        auto storage = std::make_shared<FakeFile>();
        storage->kind = g_section_kind[static_cast<std::size_t>(index)];
        storage->partition_ok = !g_partition_bad[static_cast<std::size_t>(index)];
        *out = storage;
        return {0};
    }
};
class NCA {
public:
    struct Section {
        s32 index{};
        bool partition{};
        bool opened{};
        VirtualFile storage;
        VirtualDir partition_fs;
    };
    void OpenSection(Section& section) const;
    std::vector<VirtualFile> GetFiles() const;
    std::vector<VirtualDir> GetSubdirectories() const;
    VirtualFile GetRomFS() const;
    VirtualDir GetExeFS() const;
    VirtualDir GetLogoPartition() const;
    mutable std::mutex sections_mutex;
    mutable std::vector<Section> sections;
    VirtualFile file{std::make_shared<FakeFile>()};
    std::shared_ptr<NcaReader> base_reader;
    std::shared_ptr<NcaReader> reader{std::make_shared<NcaReader>()};
    Loader::ResultStatus status{Loader::ResultStatus::Success};
};
__OPEN__
__FILES__
__DIRS__
__ROMFS__
__EXEFS__
__LOGO__
int main() {
    g_section_kind = {Kind::RomFs, Kind::ExeFS, Kind::Logo, Kind::RomFs, Kind::Other};
    g_partition_bad = {false, false, false, false, true};
    g_open.fail_section = 3;
    NCA nca;
    auto add = [&](s32 index, bool partition) {
        auto& section = nca.sections.emplace_back();
        section.index = index;
        section.partition = partition;
    };
    add(0, false);
    add(1, true);
    add(2, true);
    add(3, false);
    add(4, true);
    assert(g_open.calls == 0);
    assert(!nca.sections[0].opened && !nca.sections[1].opened && !nca.sections[2].opened);
    // ExeFS stops at the first ExeFS partition; later partitions stay closed.
    const auto exefs = nca.GetExeFS();
    assert(exefs && exefs->exefs && !exefs->logo);
    assert(g_open.calls == 1 && (g_open.order == std::vector<s32>{1}));
    assert(!nca.sections[0].opened && !nca.sections[2].opened);
    assert(nca.GetExeFS() == exefs && g_open.calls == 1);
    // Logo skips the already opened ExeFS and opens only the logo partition.
    const auto logo = nca.GetLogoPartition();
    assert(logo && logo->logo && !logo->exefs);
    assert((g_open.order == std::vector<s32>{1, 2}));
    assert(nca.GetLogoPartition() == logo && g_open.calls == 2);
    // A partition whose storage opens but whose PFS is rejected is omitted, not fatal.
    const auto dirs = nca.GetSubdirectories();
    assert(dirs.size() == 2 && g_open.order.back() == 4);
    assert(nca.sections[4].storage != nullptr && nca.sections[4].partition_fs == nullptr);
    assert(dirs[0] == exefs && dirs[1] == logo);
    // GetFiles opens only RomFS sections; a failed open is omitted and does not reopen.
    const auto files = nca.GetFiles();
    assert(files.size() == 1 && files[0] == nca.sections[0].storage);
    assert(nca.sections[3].storage == nullptr && nca.sections[3].opened);
    assert((g_open.order == std::vector<s32>{1, 2, 4, 0, 3}));
    const int calls = g_open.calls;
    assert(nca.GetRomFS() == nca.sections[0].storage);
    assert(nca.GetExeFS() == exefs && nca.GetLogoPartition() == logo);
    assert(nca.GetFiles().size() == 1 && nca.GetSubdirectories().size() == 2);
    assert(g_open.calls == calls);
    // A second RomFS after the failed one is returned when it opens.
    NCA second;
    g_open.order.clear();
    g_open.fail_section = -1;
    g_section_kind = {Kind::RomFs, Kind::RomFs};
    auto& s0 = second.sections.emplace_back();
    s0.index = 0;
    auto& s1 = second.sections.emplace_back();
    s1.index = 1;
    const auto romfs = second.GetRomFS();
    assert(romfs != nullptr && romfs == second.sections[1].storage);
    assert((g_open.order == std::vector<s32>{0, 1}));
    assert(second.GetFiles().size() == 2);
    std::puts("NS2_NCA_LAZY_SECTIONS_HOST_PASS");
    return 0;
}
'''
for key in ("OPEN", "FILES", "DIRS", "ROMFS", "EXEFS", "LOGO"):
    lot47_fixture = lot47_fixture.replace(f"__{key}__", lot47_methods[key.lower()])
compile_and_run("nca-lazy-sections", lot47_fixture)

# --- Eglantine #1323: stall other cores while a block compiles ----------------
arm_interface_h = (SRC / "core/arm/arm_interface.h").read_text()
arm_dynarmic_h = (SRC / "core/arm/dynarmic/arm_dynarmic.h").read_text()
arm_dynarmic_64_h = (SRC / "core/arm/dynarmic/arm_dynarmic_64.h").read_text()
arm_dynarmic_64 = (SRC / "core/arm/dynarmic/arm_dynarmic_64.cpp").read_text()
k_process_h = (SRC / "core/hle/kernel/k_process.h").read_text()
a64_config_h = (SRC / "dynarmic/src/dynarmic/interface/A64/config.h").read_text()
a64_interface = (SRC / "dynarmic/src/dynarmic/backend/x64/a64_interface.cpp").read_text()

assert "#include <atomic>" in arm_interface_h
assert "struct StallGate {\n    std::atomic<u32> stalls{0};\n};" in arm_interface_h
assert "virtual void RequestStallHalt() {}" in arm_interface_h
assert "constexpr Dynarmic::HaltReason StallHalt = Dynarmic::HaltReason::UserDefined7;" in arm_dynarmic_h
for required in ("void CompileBegin() override;", "void CompileEnd() override;",
                 "void RequestStallHalt() override;", "StallGate* m_gate{};"):
    assert required in arm_dynarmic_64_h, required
assert "Core::StallGate m_stall_gate;" in k_process_h
assert "Core::StallGate& GetStallGate() {\n        return m_stall_gate;\n    }" in k_process_h
assert "virtual void CompileBegin() {}" in a64_config_h
assert "virtual void CompileEnd() {}" in a64_config_h
assert "#if defined(__x86_64__) || defined(_M_X64)\n#include <immintrin.h>\n#endif" in arm_dynarmic_64

compile_begin = a64_interface.index("conf.callbacks->CompileBegin();")
reset = a64_interface.index("ir_block.Reset(arch_descriptor);")
translate = a64_interface.index("A64::Translate(ir_block, arch_descriptor, get_code,")
optimize = a64_interface.index("Optimization::Optimize(ir_block, conf, polyfill_options);")
emit = a64_interface.index("const auto entrypoint = emitter.Emit(ir_block).entrypoint;")
compile_end = a64_interface.index("conf.callbacks->CompileEnd();")
assert compile_begin < reset < translate < optimize < emit < compile_end
assert a64_interface.count("conf.callbacks->CompileBegin();") == 1
assert a64_interface.count("conf.callbacks->CompileEnd();") == 1
assert "return emitter.Emit(ir_block).entrypoint;" not in a64_interface

def braces_block(source: str, marker: str) -> str:
    assert source.count(marker) == 1, marker
    start = source.index(marker)
    depth = 0
    seen = False
    for pos in range(start, len(source)):
        ch = source[pos]
        if ch == "{":
            depth += 1
            seen = True
        elif ch == "}":
            depth -= 1
            if seen and depth == 0:
                return source[start:pos + 1]
    raise AssertionError(marker)

lot48_gate = braces_block(arm_interface_h, "struct StallGate {") + ";"
lot48_run = braces_block(arm_dynarmic_64,
                         "HaltReason ArmDynarmic64::RunThread(Kernel::KThread* thread) {")
lot48_begin = braces_block(arm_dynarmic_64, "void DynarmicCallbacks64::CompileBegin() {")
lot48_end = braces_block(arm_dynarmic_64, "void DynarmicCallbacks64::CompileEnd() {")
lot48_halt = braces_block(arm_dynarmic_64, "void ArmDynarmic64::RequestStallHalt() {")
assert "m_jit->ClearExclusiveState();" in lot48_run
assert "if (m_gate == nullptr) {" in lot48_run
assert "m_gate->stalls.load(std::memory_order_acquire) != 0" in lot48_run
assert "if (hr != StallHalt)" in lot48_run
assert "TranslateHaltReason(hr & ~StallHalt)" in lot48_run
assert lot48_run.index("if (m_gate == nullptr)") < lot48_run.index("while (true)")
assert lot48_begin.index("if (gate == nullptr)") < lot48_begin.index("fetch_add")
assert "gate->stalls.fetch_add(1, std::memory_order_acq_rel);" in lot48_begin
assert "if (core != m_parent.m_core_index)" in lot48_begin
assert "arm->RequestStallHalt();" in lot48_begin
assert "gate->stalls.fetch_sub(1, std::memory_order_acq_rel);" in lot48_end
assert "m_jit->HaltExecution(StallHalt);" in lot48_halt
assert "if (m_gate != nullptr)" in lot48_halt
assert ("if (uses_wall_clock && process->IsApplication()) {\n"
        "        m_gate = &process->GetStallGate();\n"
        "    }" in arm_dynarmic_64)

lot48_run_fixture = lot48_run.replace("Kernel::KThread* thread", "Kernel::KThread*")
lot48_fixture = r'''
#include <array>
#include <atomic>
#include <cassert>
#include <chrono>
#include <cstdint>
#include <cstdio>
#include <memory>
#include <thread>
#include <vector>
#if defined(__x86_64__) || defined(_M_X64)
#include <immintrin.h>
#endif
using u32 = std::uint32_t;
namespace Dynarmic {
enum class HaltReason : std::uint32_t {
    None = 0,
    Step = 0x00000001,
    SupervisorCall = 0x04000000,
    UserDefined7 = 0x40000000,
};
constexpr HaltReason operator~(HaltReason hr) {
    return static_cast<HaltReason>(~static_cast<std::uint32_t>(hr));
}
constexpr HaltReason operator|(HaltReason a, HaltReason b) {
    return static_cast<HaltReason>(static_cast<std::uint32_t>(a) | static_cast<std::uint32_t>(b));
}
constexpr HaltReason operator&(HaltReason a, HaltReason b) {
    return static_cast<HaltReason>(static_cast<std::uint32_t>(a) & static_cast<std::uint32_t>(b));
}
} // namespace Dynarmic
using HaltReason = Dynarmic::HaltReason;
constexpr HaltReason StallHalt = Dynarmic::HaltReason::UserDefined7;
constexpr HaltReason TranslateHaltReason(Dynarmic::HaltReason hr) { return hr; }
namespace Core {
__STALL_GATE__
namespace Hardware {
constexpr std::size_t NUM_CPU_CORES = 4;
}
} // namespace Core
using Core::StallGate;
struct ArmInterface {
    virtual ~ArmInterface() = default;
    virtual void RequestStallHalt() {}
};
struct TestArm final : ArmInterface {
    int requests{};
    void RequestStallHalt() override { ++requests; }
};
namespace Kernel {
struct KThread {};
struct KProcess {
    std::array<ArmInterface*, Core::Hardware::NUM_CPU_CORES> arms{};
    Core::StallGate gate;
    Core::StallGate& GetStallGate() { return gate; }
    ArmInterface* GetArmInterface(std::size_t index) const { return arms[index]; }
};
} // namespace Kernel
struct FakeJit {
    std::atomic<int> run_calls{0};
    std::atomic<int> clear_calls{0};
    std::atomic<int> halt_calls{0};
    std::atomic<u32> last_halt{0};
    std::vector<Dynarmic::HaltReason> results;
    std::size_t next{};
    Dynarmic::HaltReason Run() {
        ++run_calls;
        if (next < results.size()) {
            return results[next++];
        }
        return Dynarmic::HaltReason::None;
    }
    void ClearExclusiveState() { ++clear_calls; }
    void HaltExecution(Dynarmic::HaltReason hr) {
        ++halt_calls;
        last_halt.store(static_cast<u32>(hr), std::memory_order_relaxed);
    }
};
class ArmDynarmic64;
class DynarmicCallbacks64 {
public:
    DynarmicCallbacks64(ArmDynarmic64& parent, Kernel::KProcess* process)
        : m_parent(parent), m_process(process) {}
    void CompileBegin();
    void CompileEnd();
    ArmDynarmic64& m_parent;
    Kernel::KProcess* m_process{};
};
class ArmDynarmic64 {
public:
    ArmDynarmic64(std::size_t core_index, StallGate* gate)
        : m_core_index(core_index), m_gate(gate) {}
    HaltReason RunThread(Kernel::KThread* thread);
    void RequestStallHalt();
    std::shared_ptr<FakeJit> m_jit{std::make_shared<FakeJit>()};
    std::size_t m_core_index{};
    StallGate* m_gate{};
};
__RUN__
__BEGIN__
__END__
__HALT__
int main() {
    Kernel::KThread guest_thread;
    {
        Kernel::KProcess process;
        TestArm arm0, arm2, arm3;
        process.arms = {&arm0, nullptr, &arm2, &arm3};
        ArmDynarmic64 compiler(1, &process.gate);
        DynarmicCallbacks64 callbacks(compiler, &process);
        assert(process.gate.stalls.load() == 0);
        callbacks.CompileBegin();
        assert(process.gate.stalls.load() == 1);
        assert(arm0.requests == 1 && arm2.requests == 1 && arm3.requests == 1);
        callbacks.CompileBegin();
        assert(process.gate.stalls.load() == 2);
        assert(arm0.requests == 2 && arm2.requests == 2 && arm3.requests == 2);
        callbacks.CompileEnd();
        assert(process.gate.stalls.load() == 1);
        callbacks.CompileEnd();
        assert(process.gate.stalls.load() == 0);
        ArmDynarmic64 ungated(0, nullptr);
        DynarmicCallbacks64 none(ungated, &process);
        none.CompileBegin();
        none.CompileEnd();
        assert(arm0.requests == 2 && arm2.requests == 2 && arm3.requests == 2);
    }
    {
        StallGate gate;
        ArmDynarmic64 armed(0, &gate);
        armed.RequestStallHalt();
        assert(armed.m_jit->halt_calls.load() == 1);
        assert(armed.m_jit->last_halt.load() == static_cast<u32>(StallHalt));
        ArmDynarmic64 ungated(0, nullptr);
        ungated.RequestStallHalt();
        assert(ungated.m_jit->halt_calls.load() == 0);
    }
    {
        ArmDynarmic64 arm(0, nullptr);
        arm.m_jit->results = {Dynarmic::HaltReason::SupervisorCall};
        assert(arm.RunThread(&guest_thread) == Dynarmic::HaltReason::SupervisorCall);
        assert(arm.m_jit->clear_calls.load() == 1 && arm.m_jit->run_calls.load() == 1);
    }
    {
        StallGate gate;
        ArmDynarmic64 arm(0, &gate);
        arm.m_jit->results = {Dynarmic::HaltReason::SupervisorCall | StallHalt};
        assert(arm.RunThread(&guest_thread) == Dynarmic::HaltReason::SupervisorCall);
        assert(arm.m_jit->run_calls.load() == 1 && arm.m_jit->clear_calls.load() == 1);
    }
    {
        StallGate gate;
        ArmDynarmic64 arm(0, &gate);
        arm.m_jit->results = {StallHalt, Dynarmic::HaltReason::Step};
        assert(arm.RunThread(&guest_thread) == Dynarmic::HaltReason::Step);
        assert(arm.m_jit->run_calls.load() == 2 && arm.m_jit->clear_calls.load() == 1);
    }
    {
        StallGate gate;
        gate.stalls.store(1);
        ArmDynarmic64 arm(0, &gate);
        arm.m_jit->results = {StallHalt, Dynarmic::HaltReason::Step};
        std::atomic<bool> finished{false};
        std::thread worker([&] {
            assert(arm.RunThread(&guest_thread) == Dynarmic::HaltReason::Step);
            finished.store(true);
        });
        std::this_thread::sleep_for(std::chrono::milliseconds(30));
        assert(arm.m_jit->run_calls.load() == 0);
        assert(!finished.load());
        gate.stalls.fetch_sub(1);
        worker.join();
        assert(finished.load() && arm.m_jit->run_calls.load() == 2);
    }
    std::puts("NS2_COMPILE_STALL_GATE_HOST_PASS");
    return 0;
}
'''
for key, value in (("STALL_GATE", lot48_gate), ("RUN", lot48_run_fixture),
                   ("BEGIN", lot48_begin), ("END", lot48_end), ("HALT", lot48_halt)):
    lot48_fixture = lot48_fixture.replace(f"__{key}__", value)
compile_and_run("compile-stall-gate", lot48_fixture)

# --- Lichii #3721 (NS2 subset): narrow SPIR-V global loads ---
emit_memory = (SHADER / "backend/spirv/emit_spirv_memory.cpp").read_text()
assert "Id EmitLoadGlobalU8(EmitContext& ctx, Id address);" in emit_instructions_h
assert "Id EmitLoadGlobalS8(EmitContext& ctx, Id address);" in emit_instructions_h
assert "Id EmitLoadGlobalU16(EmitContext& ctx, Id address);" in emit_instructions_h
assert "Id EmitLoadGlobalS16(EmitContext& ctx, Id address);" in emit_instructions_h
assert "Id LoadGlobalSmall(EmitContext& ctx, Id address, u32 bits, bool is_signed) {" in emit_memory
assert emit_memory.count("ctx.OpFunctionCall(ctx.U32[1], ctx.load_global_func_u32, aligned)") == 1
for old in ("void EmitLoadGlobalU8(EmitContext&) {", "void EmitLoadGlobalS8(EmitContext&) {",
            "void EmitLoadGlobalU16(EmitContext&) {", "void EmitLoadGlobalS16(EmitContext&) {"):
    assert old not in emit_memory
assert emit_memory.count("return LoadGlobalSmall(ctx, address, 8, false);") == 1
assert emit_memory.count("return LoadGlobalSmall(ctx, address, 8, true);") == 1
assert emit_memory.count("return LoadGlobalSmall(ctx, address, 16, false);") == 1
assert emit_memory.count("return LoadGlobalSmall(ctx, address, 16, true);") == 1
load_small = "Id LoadGlobalSmall(" + section(
    emit_memory, "Id LoadGlobalSmall(", "\n}\n", "LoadGlobalSmall") + "\n}\n"
load_small_fns = emit_memory[
    emit_memory.index("Id EmitLoadGlobalU8(EmitContext& ctx, Id address) {"):
    emit_memory.index("Id EmitLoadGlobal32(")]
assert "NotImplementedException" not in load_small_fns
narrow_load_fixture = r'''
#include <cassert>
#include <cstdint>
#include <cstdio>
#include <vector>
using u32 = std::uint32_t;
using u64 = std::uint64_t;
#define LOG_WARNING(...) ((void)0)
namespace Shader::Backend::SPIRV {
struct Id { int v; };
struct Profile { bool support_int64; };
struct EmitContext {
    Profile profile{};
    Id U64{0};
    Id U32[2]{{1}, {2}};
    Id load_global_func_u32{99};
    struct Node { int op; u64 imm; Id a; Id b; Id c; Id d; };
    std::vector<Node> nodes;
    u64 word_base{};
    u32 word{};
    u32 calls{};
    u32 last_call_aligned{};
    Id add(int op, u64 imm = 0, Id a = {0}, Id b = {0}, Id c = {0}, Id d = {0}) {
        nodes.push_back({op, imm, a, b, c, d});
        return Id{static_cast<int>(nodes.size() - 1)};
    }
    Id Const(u32 value) { return add(0, value); }
    Id Constant(Id, u64 value) { return add(0, value); }
    Id OpBitwiseAnd(Id, Id a, Id b) { return add(1, 0, a, b); }
    Id OpFunctionCall(Id, Id func, Id aligned) {
        (void)func;
        ++calls;
        last_call_aligned = static_cast<u32>(eval(aligned));
        return add(2, 0, aligned);
    }
    Id OpUConvert(Id, Id a) { return add(3, 0, a); }
    Id OpShiftLeftLogical(Id, Id a, Id b) { return add(4, 0, a, b); }
    Id OpBitFieldUExtract(Id, Id base, Id off, Id count) { return add(5, 0, base, off, count); }
    Id OpBitFieldSExtract(Id, Id base, Id off, Id count) { return add(6, 0, base, off, count); }
    u64 eval(Id id) const {
        const Node& n = nodes[static_cast<size_t>(id.v)];
        switch (n.op) {
        case 0: return n.imm;
        case 1: return eval(n.a) & eval(n.b);
        case 2: return eval(n.a) == word_base ? word : 0;
        case 3: return static_cast<u32>(eval(n.a));
        case 4: return static_cast<u32>(eval(n.a)) << (static_cast<u32>(eval(n.b)) & 31u);
        case 5: {
            const u32 base = static_cast<u32>(eval(n.a));
            const u32 off = static_cast<u32>(eval(n.b));
            const u32 count = static_cast<u32>(eval(n.c));
            return (base >> off) & (0xffffffffu >> (32u - count));
        }
        case 6: {
            const u32 base = static_cast<u32>(eval(n.a));
            const u32 off = static_cast<u32>(eval(n.b));
            const u32 count = static_cast<u32>(eval(n.c));
            u32 value = base >> off;
            value <<= (32u - count);
            return static_cast<u32>(static_cast<std::int32_t>(value) >> (32u - count));
        }
        }
        return 0;
    }
};
__LOAD_SMALL__
__LOAD_FNS__
}
int main() {
    using namespace Shader::Backend::SPIRV;
    EmitContext ctx{};
    ctx.profile.support_int64 = true;
    ctx.word_base = 0x1000;
    ctx.word = 0x80FF7F01u;
    const auto load = [&](u64 addr, u32 bits, bool sign) {
        ctx.nodes.clear();
        ctx.calls = 0;
        const Id address = ctx.Constant(ctx.U64, addr);
        const Id out = bits == 8
            ? (sign ? EmitLoadGlobalS8(ctx, address) : EmitLoadGlobalU8(ctx, address))
            : (sign ? EmitLoadGlobalS16(ctx, address) : EmitLoadGlobalU16(ctx, address));
        assert(ctx.calls == 1 && ctx.last_call_aligned == 0x1000);
        return static_cast<u32>(ctx.eval(out));
    };
    assert(load(0x1000, 8, false) == 0x01u);
    assert(load(0x1000, 8, true) == 0x01u);
    assert(load(0x1001, 8, true) == 0x7Fu);
    assert(load(0x1003, 8, false) == 0x80u);
    assert(load(0x1003, 8, true) == 0xFFFFFF80u);
    assert(load(0x1000, 16, false) == 0x7F01u);
    assert(load(0x1000, 16, true) == 0x7F01u);
    assert(load(0x1002, 16, false) == 0x80FFu);
    assert(load(0x1002, 16, true) == 0xFFFF80FFu);
    ctx.profile.support_int64 = false;
    ctx.nodes.clear();
    ctx.calls = 0;
    const Id zero = EmitLoadGlobalU8(ctx, ctx.Constant(ctx.U64, 0x1000));
    assert(ctx.calls == 0 && ctx.eval(zero) == 0);
    std::puts("NS2_NARROW_GLOBAL_LOAD_HOST_PASS");
}
'''
narrow_load_fixture = narrow_load_fixture.replace("__LOAD_SMALL__", load_small).replace(
    "__LOAD_FNS__", load_small_fns)
compile_and_run("narrow-global-load", narrow_load_fixture)

# --- Lichii #3721 (NS2 subset): idle-throttled video ready event ---
ready_header = (SRC / "core/hle/service/am/service/native_video_ready_state.h").read_text()
decoder_session = (SRC / "core/hle/service/am/service/graphics_video_decoder_session.cpp").read_text()
assert "if (!m_fed && ++m_idle_ticks % IdleTicksPerSignal != 0) return;" in ready_header
assert "static constexpr std::uint32_t IdleTicksPerSignal = 4;" in ready_header
assert "if (m_running && m_room && m_pulse) m_pulse();" in ready_header
assert "ready->Tick();" in decoder_session
assert "m_ready->Attach([event, &kernel = system.Kernel()]" in decoder_session
assert decoder_session.count("m_ready->SetFed(false);") == 2
assert decoder_session.count("m_ready->SetFed(true);") == 1
assert decoder_session.index("ready->Tick();") < decoder_session.index("m_ready->SetFed(true);")

# --- Lichii #3721 (NS2 subset): storage views swap red and blue ---
texture_cache = (SRC / "video_core/renderer_vulkan/vk_texture_cache.cpp").read_text()
texture_cache_cost = (SRC / "video_core/renderer_vulkan/vk_texture_cache_cost.cpp").read_text()
texture_cache_h = (SRC / "video_core/renderer_vulkan/vk_texture_cache.h").read_text()
swap_begin = "VkFormat ImageView::SwapRedBlueStorageFormat(VkFormat vk_format) const {"
swap_end = "\n}\n\nbool ImageView::IsRescaled() const noexcept {"
assert "[[nodiscard]] VkFormat SwapRedBlueStorageFormat(VkFormat vk_format) const;" in texture_cache_h
swap_desktop = swap_begin + section(texture_cache, swap_begin, swap_end, "swap desktop") + "\n}\n"
swap_cost = swap_begin + section(texture_cache_cost, swap_begin, swap_end, "swap cost") + "\n}\n"
assert swap_desktop == swap_cost
assert texture_cache.count("SwapRedBlueStorageFormat(base_format)") == 1
assert texture_cache_cost.count("SwapRedBlueStorageFormat(base_format)") == 1
assert "swizzle_mapping.r == VK_COMPONENT_SWIZZLE_B" in swap_desktop
assert "swizzle_mapping.a == VK_COMPONENT_SWIZZLE_ONE" in swap_desktop
swap_fixture = r'''
#include <cassert>
#include <cstdio>
using VkFormat = int;
struct VkComponentMapping { int r{}, g{}, b{}, a{}; };
enum {
    VK_COMPONENT_SWIZZLE_IDENTITY = 0, VK_COMPONENT_SWIZZLE_R, VK_COMPONENT_SWIZZLE_G,
    VK_COMPONENT_SWIZZLE_B, VK_COMPONENT_SWIZZLE_A, VK_COMPONENT_SWIZZLE_ONE,
    VK_COMPONENT_SWIZZLE_ZERO,
};
enum {
    VK_FORMAT_UNDEFINED = 0, VK_FORMAT_R8G8B8A8_UNORM = 37,
    VK_FORMAT_A8B8G8R8_UNORM_PACK32 = 44, VK_FORMAT_B8G8R8A8_UNORM = 50,
    VK_FORMAT_R16G16B16A16_SFLOAT = 97,
};
struct ImageView {
    VkComponentMapping swizzle_mapping{};
    VkFormat SwapRedBlueStorageFormat(VkFormat vk_format) const;
};
__SWAP__
int main() {
    ImageView view{};
    view.swizzle_mapping = {VK_COMPONENT_SWIZZLE_B, VK_COMPONENT_SWIZZLE_G,
                            VK_COMPONENT_SWIZZLE_R, VK_COMPONENT_SWIZZLE_A};
    assert(view.SwapRedBlueStorageFormat(VK_FORMAT_A8B8G8R8_UNORM_PACK32) == VK_FORMAT_B8G8R8A8_UNORM);
    assert(view.SwapRedBlueStorageFormat(VK_FORMAT_R8G8B8A8_UNORM) == VK_FORMAT_B8G8R8A8_UNORM);
    assert(view.SwapRedBlueStorageFormat(VK_FORMAT_R16G16B16A16_SFLOAT) == VK_FORMAT_R16G16B16A16_SFLOAT);
    view.swizzle_mapping.a = VK_COMPONENT_SWIZZLE_ONE;
    assert(view.SwapRedBlueStorageFormat(VK_FORMAT_R8G8B8A8_UNORM) == VK_FORMAT_B8G8R8A8_UNORM);
    view.swizzle_mapping.a = VK_COMPONENT_SWIZZLE_ZERO;
    assert(view.SwapRedBlueStorageFormat(VK_FORMAT_R8G8B8A8_UNORM) == VK_FORMAT_R8G8B8A8_UNORM);
    view.swizzle_mapping = {VK_COMPONENT_SWIZZLE_IDENTITY, VK_COMPONENT_SWIZZLE_IDENTITY,
                            VK_COMPONENT_SWIZZLE_IDENTITY, VK_COMPONENT_SWIZZLE_IDENTITY};
    assert(view.SwapRedBlueStorageFormat(VK_FORMAT_R8G8B8A8_UNORM) == VK_FORMAT_R8G8B8A8_UNORM);
    view.swizzle_mapping = {VK_COMPONENT_SWIZZLE_R, VK_COMPONENT_SWIZZLE_G,
                            VK_COMPONENT_SWIZZLE_B, VK_COMPONENT_SWIZZLE_A};
    assert(view.SwapRedBlueStorageFormat(VK_FORMAT_A8B8G8R8_UNORM_PACK32) == VK_FORMAT_A8B8G8R8_UNORM_PACK32);
    std::puts("NS2_STORAGE_VIEW_SWIZZLE_HOST_PASS");
}
'''.replace("__SWAP__", swap_desktop)
compile_and_run("storage-view-swizzle", swap_fixture)

# --- Lichii #3721 (NS2 subset): full-surface DMA skips destination reads ---
dma_source = (SRC / "video_core/engines/maxwell_dma.cpp").read_text()
assert "// A copy over the whole destination surface writes every byte of it: as in" in dma_source
tiled = dma_source[
    dma_source.index("void MaxwellDMA::CopyBlockLinearToBlockLinear() {"):
    dma_source.index("void MaxwellDMA::ReleaseSemaphore() {")]
assert tiled.count("if (covers_full_surface) {") == 1
assert tiled.count("UnsafeReadCachedWrite") == 1
assert tiled.count("SafeReadCachedWrite") == 1
assert tiled.count("swizzle(tmp_write_buffer);") == 2
assert tiled.index("if (covers_full_surface) {") < tiled.index("UnsafeReadCachedWrite")
else_at = tiled.index("} else {", tiled.index("if (covers_full_surface) {"))
first_swizzle = tiled.index("swizzle(tmp_write_buffer);")
second_swizzle = tiled.index("swizzle(tmp_write_buffer);", first_swizzle + 1)
assert (tiled.index("UnsafeReadCachedWrite") < first_swizzle < else_at <
        tiled.index("SafeReadCachedWrite") < second_swizzle)
assert "memory_manager.UsesNativeTiling(), dst.layer);" in tiled
assert "NativeTilingAt" not in dma_source
cond_start = "const bool covers_full_surface ="
cond = tiled[tiled.index(cond_start):]
cond = cond[:cond.index(";\n") + 1]
assert "dst_x_offset == 0 && dst.origin.y.Value() == 0" in cond
assert "x_elements >= dst_width && regs.line_count >= dst.height" in cond
assert "dst.depth == 1 && dst.layer == 0" in cond
dma_fixture = r'''
#include <cassert>
#include <cstdio>
using u32 = unsigned;
struct F { u32 v; u32 Value() const { return v; } };
struct Origin { F y; };
struct Params { u32 width; u32 height; u32 depth; u32 layer; Origin origin; };
struct Regs { u32 line_count; };
int main() {
    struct Case {
        u32 dst_x_offset, dst_y, dst_width, x_elements, dst_height, line_count, dst_depth,
            dst_layer;
        bool expected;
    };
    const Case cases[] = {
        {0, 0, 64, 64, 32, 32, 1, 0, true},
        {1, 0, 64, 64, 32, 32, 1, 0, false},
        {0, 1, 64, 64, 32, 32, 1, 0, false},
        {0, 0, 64, 63, 32, 32, 1, 0, false},
        {0, 0, 64, 64, 32, 31, 1, 0, false},
        {0, 0, 64, 64, 32, 32, 2, 0, false},
        {0, 0, 64, 64, 32, 32, 2, 1, false},
        {0, 0, 64, 128, 32, 64, 1, 0, true},
    };
    for (const Case& c : cases) {
        const u32 dst_x_offset = c.dst_x_offset;
        const u32 dst_width = c.dst_width;
        const u32 x_elements = c.x_elements;
        Regs regs{c.line_count};
        Params dst{c.dst_width, c.dst_height, c.dst_depth, c.dst_layer, {F{c.dst_y}}};
        __COND__
        assert(covers_full_surface == c.expected);
    }
    std::puts("NS2_DMA_FULL_SURFACE_HOST_PASS");
}
'''.replace("__COND__", cond)
compile_and_run("dma-full-surface", dma_fixture)

# --- Lichii #3722/#3723: SSE4.1 ASTC decode and BC1/BC3 compression ---
astc_source = (SRC / "video_core/textures/astc.cpp").read_text()
bcn_source = (SRC / "video_core/textures/bcn.cpp").read_text()
assert "#define ASTC_SSE41 1" in astc_source
assert "(defined(__SSE4_1__) || (defined(_MSC_VER) && !defined(__clang__)))" in astc_source
assert "if (Common::g_cpu_caps.sse4_1 && FastLDR::Decode(in, bw, bh, out)) {" in astc_source
assert "DecompressBlockFast(blockPtr, block_width, block_height, uncompData);" in astc_source
assert "DecompressBlock(in, bw, bh, out);" in astc_source
assert "#define BCN_SSE41 1" in bcn_source
assert "(defined(__SSE4_1__) || (defined(_MSC_VER) && !defined(__clang__)))" in bcn_source
assert "if (Common::g_cpu_caps.sse4_1 && width - x >= 4 && height - y >= 4) {" in bcn_source
assert "FastBC::Compress<ThresholdAlpha>(block_output, &data[coord]," in bcn_source
assert "stb_compress_bc3_block(block_output, block_input, STB_DXT_NORMAL);" in bcn_source
for required in ("shader_recompiler/backend/spirv/emit_spirv_memory.cpp",
                 "video_core/engines/maxwell_dma.cpp",
                 "video_core/renderer_vulkan/vk_texture_cache.cpp"):
    assert required in overrides

for required in ("video_core/host1x/codecs/decoder.cpp",
                 "video_core/host1x/codecs/vp8.cpp"):
    assert required in overrides
assert "core/hle/service/acc/profile_manager.cpp" in overrides
for required in ("core/hle/service/am/frontend/applet_controller.cpp",
                 "core/hle/service/am/frontend/applet_error.cpp",
                 "core/hle/service/am/frontend/applet_profile_select.cpp"):
    assert required in overrides
for required in ("common/android/applets/software_keyboard.cpp",
                 "core/hle/service/am/frontend/applet_software_keyboard.cpp"):
    assert required in overrides

assert overrides == sorted(set(overrides))
assert "core/file_sys/content_archive.cpp" in overrides
assert "dynarmic/src/dynarmic/backend/x64/a64_interface.cpp" in overrides

# FC27 lot59: Turing/Ampere inline draw triggers (subset of #3732).
maxwell_h = (SRC / "video_core/engines/maxwell_3d.h").read_text()
maxwell_cpp = (SRC / "video_core/engines/maxwell_3d.cpp").read_text()
draw_manager = (SRC / "video_core/engines/draw_manager.cpp").read_text()
assert "} inline_draw;" in maxwell_h
assert "ASSERT_REG_POSITION(inline_draw, 0x0260);" in maxwell_h
assert "MAXWELL3D_REG_INDEX(inline_draw.index_count)" in maxwell_cpp
assert "MAXWELL3D_REG_INDEX(inline_draw.vertex_count)" in maxwell_cpp
assert "case MAXWELL3D_REG_INDEX(inline_draw.index_count):" in draw_manager
assert "case MAXWELL3D_REG_INDEX(inline_draw.vertex_count):" in draw_manager
assert "maxwell3d.regs.inline_draw.mode & 0x200" in draw_manager

# FC27 lot60: Ampere 32-bit DMA source/destination origins (#3746 subset).
dma_h = (SRC / "video_core/engines/maxwell_dma.h").read_text()
dma_cpp = (SRC / "video_core/engines/maxwell_dma.cpp").read_text()
tc_h = (SRC / "video_core/texture_cache/texture_cache.h").read_text()
assert "ASSERT_REG_POSITION(src_origin_x, 0x744);" in dma_h
assert "ASSERT_REG_POSITION(src_origin_y, 0x748);" in dma_h
assert "ASSERT_REG_POSITION(dst_origin_x, 0x74C);" in dma_h
assert "ASSERT_REG_POSITION(dst_origin_y, 0x750);" in dma_h
assert "u32 OriginX() const noexcept" in dma_h
assert "u32 OriginY() const noexcept" in dma_h
assert "void MaxwellDMA::WriteRegister(" in dma_cpp
assert "void MaxwellDMA::SyncLegacyOrigins(" in dma_cpp
assert "WriteRegister(regs.reg_array, method, method_argument);" in dma_cpp
assert "SyncLegacyOrigins(regs.reg_array);" in dma_cpp
assert "src_operand.origin_x = regs.src_origin_x;" in dma_cpp
assert "dst_operand.origin_y = regs.dst_origin_y;" in dma_cpp

# FC27 lot62: NS2-only inline draw gate and GSV feature-pool sizing with the
# matching GSV 1211 shape. Lot64 restored upstream MME raw data-RAM indexes
# (no speculative 12-bit tag mask; the mask had hidden the lot63 lane bug as
# a wrong in-range write).
lot62_macro = (SRC / "video_core/macro_turing.h").read_text()
for token in ("value = (*active_dram)[x];",
              "(*active_dram)[x] = y;",
              "data_ram_writes.emplace_back(x, y);"):
    assert token in lot62_macro, token
assert "const Word index = x & 0xfffU;" not in lot62_macro
assert "failure_x = x; failure_y = y;" in lot62_macro
# FC27 lot63: both TU104 ALU lanes read their source operands before either
# destination commits; a per-lane read let ALU0's new R5 corrupt lane 1 DWRITE.
lot63_macro = (SRC / "video_core/macro_turing.h").read_text()
assert "const Word x = get(d.src_a[lane], lane);" not in lot63_macro
for token in ("std::array<Word, 2> xs{}, ys{};",
              "xs[lane] = get(d.src_a[lane], lane);",
              "ys[lane] = get(d.src_b[lane], lane);",
              "const Word x = xs[lane], y = ys[lane];"):
    assert token in lot63_macro, token
lot62_maxwell = (SRC / "video_core/engines/maxwell_3d.cpp").read_text()
lot62_gate = section(lot62_maxwell,
    "    default:\n        // Inline draw triggers exist on the NS2 (Turing/Ampere) 0xC797",
    "        draw_manager.ProcessMethodCall(*this, method, argument);",
    "lot62 inline draw gate")
for token in ("MAXWELL3D_REG_INDEX(inline_draw.index_count)",
              "MAXWELL3D_REG_INDEX(inline_draw.vertex_count)",
              "CaptureGraphicsTicket(this)", "EDEN_NS1_INLINE_DRAW_IGNORED"):
    assert token in lot62_gate, token
lot62_layout = (SRC / "core/hle/service/am/service/native_image_layout.h").read_text()
for token in ("CalculateChatRequiredBufferRequirements(",
              "return CalculateNativeImageSizingRequirements(preference, requested_count);",
              "CalculateChatVideoImageLayout(",
              "chat_pool_shape ? 5U : preference[1]",
              "chat_pool_shape ? 9U : 8U"):
    assert token in lot62_layout, token
lot62_gsv = (SRC / "core/hle/service/am/service/graphics_supervisor.cpp").read_text()
for token in ("if (!request) {",
              "CalculateChatRequiredBufferRequirements(preference, packet[18])",
              "CalculateChatVideoImageLayout(preference, count)",
              "std::max<u32>(packet[18], 1U)"):
    assert token in lot62_gsv, token
assert "ctx.GetCommand() == 1291" not in lot62_gsv.split(
    "void IGraphicsSupervisor::CalculateFeatureImagePoolRequirements(", 1)[1].split(
    "static std::optional<NativeImageRequirements> ParseNativeImageSizingRequest(", 1)[0]
lot62_puller = (SRC / "video_core/engines/puller.cpp").read_text()
for token in ("overlay_staged_guest_writes =",
              "staged_cbuf_writes.Apply(\n",
              "overlay_staged_guest_writes(source, bytes,",
              "overlay_staged_guest_writes(\n"):
    assert token in lot62_puller, token
assert lot62_puller.index("overlay_staged_guest_writes =\n") < lot62_puller.index(
    "overlay_staged_guest_writes(source, bytes,")
assert "const u32 base_x = convert(image_operand.OriginX());" in tc_h
assert "const u32 base_y = image_operand.OriginY();" in tc_h
lot66_gsv = (SRC / "core/hle/service/am/service/graphics_supervisor.cpp").read_text()
for token in ("PlayerDisplayIndex(name)", "m_player_refs[*player]",
              "m_player_notes[*player]", "c->player_display=player;",
              "c->player_display.reset();"):
    assert token in lot66_gsv, token
lot66_info = (SRC / "video_core/texture_cache/image_info.h").read_text()
assert "inline TICEntry TextureViewHeader(TICEntry entry, bool native)" in lot66_info
lot66_tc = (SRC / "video_core/texture_cache/texture_cache.h").read_text()
for token in ("TextureViewHeader(raw_config, native)", "PixelFormat::Invalid"):
    assert token in lot66_tc, token
for name in ("vulkan_rasterizer.cpp", "vk_rasterizer_deferred.cpp"):
    rasterizer = (SRC / "video_core/renderer_vulkan" / name).read_text()
    for token in ("EDEN_NS2_COMPUTE_NATIVE_REJECT line={}",
                  "NativeComputeReject(__LINE__)"):
        assert token in rasterizer, (name, token)

# --- Lot82b: fail-closed texture defaults and SSBO tracking ---
lot82b_env = (SRC / "video_core/shader_environment.cpp").read_text()
assert 'throw Shader::LogicError("Invalid texture type {}"' in lot82b_env
assert 'throw std::out_of_range("Texture TIC handle exceeds texture header limit");' in lot82b_env
assert "ASSERT(handle.first <= tic_limit);" not in lot82b_env
lot82b_handle = (SRC / "video_core/shader_handle_program.h").read_text()
assert "constexpr u32 failed_handle = ~u32{0};" in lot82b_handle
assert ".value_or(failed_handle);" in lot82b_handle
assert "return 0U;" not in lot82b_handle
assert 'throw NotImplementedException("Texture type is unknown for a draw-time handle program");' in texture_pass_source
assert 'throw NotImplementedException("Texture pixel format is unknown for a draw-time handle program");' in texture_pass_source
assert 'throw NotImplementedException("Unsupported bindless handle CBUF offset");' in texture_pass_source
assert 'throw NotImplementedException("Texture descriptor array has no elements");' in texture_pass_source
assert 'throw NotImplementedException("Sampled descriptor array has no elements");' in texture_pass_source
assert "cbuf.handle_program != ~0U) {\n        return TextureType::Color2D;" not in texture_pass_source
assert "cbuf.handle_program != ~0U) {\n        return TexturePixelFormat::A8B8G8R8_UNORM;" not in texture_pass_source
# Lot82c: provisional declared sampled type plus fail-closed draw-time TIC guard.
assert "if (flags.type != TextureType::Color2D || cbuf.handle_program != ~0U) {" in texture_pass_source
assert "texture_inst.cbuf.handle_program == ~0U &&" in texture_pass_source
assert "flags.is_depth == 0 && cbuf.handle_program == ~0U &&" in texture_pass_source
assert "IsStorageImageOpcode(opcode) && !IsAttributeHandle(texture_inst.cbuf) &&" in texture_pass_source
lot82c_guard = lot82b_handle[lot82b_handle.index("// BEGIN handle program TIC guard"):
                              lot82b_handle.index("// END handle program TIC guard")]
for token in ("HandleProgramTextureTypeMatches", "HandleProgramTextureDescriptorMatches",
              "HandleProgramTextureBufferMatches", "ValidateHandleProgramTexture",
              "NormalizeEmptyTexture(tic)", "raw == ~u32{0}"):
    assert token in lot82c_guard, token
lot82c_texture = (SRC / "video_core/textures/texture.h").read_text()
assert "inline void NormalizeEmptyTexture(TICEntry& entry) noexcept" in lot82c_texture
assert "static void NormalizeEmptyTexture" not in lot82b_env
lot82c_cache = (SRC / "video_core/texture_cache/texture_cache.h").read_text()
assert "TextureCache<P>::ReadImageTableEntry" in lot82c_cache
assert "table.current_gpu_addr + index * sizeof(TICEntry)" in lot82c_cache
for rel, compute_tag in (
    ("video_core/renderer_vulkan/vk_graphics_pipeline.cpp", "false"),
    ("video_core/renderer_vulkan/vk_graphics_pipeline_cost.cpp", "false"),
    ("video_core/renderer_vulkan/vk_compute_pipeline.cpp", "true"),
    ("video_core/renderer_vulkan/vk_compute_pipeline_cost.cpp", "true"),
    ("video_core/renderer_opengl/gl_graphics_pipeline.cpp", "false"),
    ("video_core/renderer_opengl/gl_compute_pipeline.cpp", "true"),
):
    lot82c_pipeline = (SRC / rel).read_text()
    assert "ValidateHandleProgramTexture(\n" in lot82c_pipeline, rel
    assert f"texture_cache, desc, raw, via_header_index, {compute_tag}))" in lot82c_pipeline, rel
    assert "handle_program_rejected = true;" in lot82c_pipeline, rel
    if "graphics" in rel:
        assert "return !handle_program_rejected;" in lot82c_pipeline, rel
    else:
        assert "if (handle_program_rejected) {" in lot82c_pipeline, rel
lot82b_ssbo = (SRC / "shader_recompiler/ir_opt/global_memory_to_storage_buffer_pass.cpp").read_text()
assert 'throw NotImplementedException("Storage buffer failed to track low address");' in lot82b_ssbo
assert 'throw NotImplementedException("Storage buffer failed to track");' in lot82b_ssbo
assert 'throw NotImplementedException("Storage buffer offset low address could not be tracked");' in lot82b_ssbo
assert "using global memory fallbacks" not in lot82b_ssbo
assert "UConvert(32, IR::U64{inst.Arg(0)})" not in lot82b_ssbo
# --- Lichii 2026-12-27/28: shader, texture and software blitter fixes --------
maxwell_inc_source = (SHADER / "frontend/maxwell/maxwell.inc").read_text()
assert 'INST(ATOM_status,  "ATOM (status)",  "1110 1110 011- ----")' in maxwell_inc_source
assert 'INST(LDG_status,   "LDG (status)",   "1110 1110 1100 1---")' in maxwell_inc_source
assert maxwell_inc_source.index("INST(ATOM_status,") < maxwell_inc_source.index("INST(ATOMS_cas,")
assert maxwell_inc_source.index("INST(LDG_status,") < maxwell_inc_source.index("INST(ATOMS_cas,")
ni_source = (SHADER / "frontend/maxwell/translate/impl/not_implemented.cpp").read_text()
assert "void TranslatorVisitor::ATOM_status(u64)" in ni_source
assert "ThrowNotImplemented(Opcode::ATOM_status);" in ni_source
assert "void TranslatorVisitor::LDG_status(u64)" in ni_source
assert "ThrowNotImplemented(Opcode::LDG_status);" in ni_source
assert "ImadNegation::PlusOne" in ni_source
assert "imad.extended != 0" in ni_source and "IMAD SAT/CC modifiers" in ni_source
fold_add_source = (SRC / "dynarmic/src/dynarmic/ir/opt_passes.cpp").read_text()
assert "if (combined == 0 && carry.IsZero()) {" in fold_add_source
shader_info_new = (SHADER / "shader_info.h").read_text()
assert "bool loads_tess_level_outer{};" in shader_info_new
assert "bool loads_tess_level_inner{};" in shader_info_new
collect_source = (SHADER / "ir_opt/collect_shader_info_pass.cpp").read_text()
assert "info.loads_tess_level_outer = true;" in collect_source
assert "info.loads_tess_level_inner = true;" in collect_source
spirv_context_new = (SHADER / "backend/spirv/spirv_emit_context.cpp").read_text()
assert "if (info.loads_tess_level_outer) {" in spirv_context_new
assert "if (info.loads_tess_level_inner) {" in spirv_context_new
assert "if (info.stores_tess_level_outer || info.loads_tess_level_outer) {" in spirv_context_new
assert "if (info.stores_tess_level_inner || info.loads_tess_level_inner) {" in spirv_context_new
format_source_new = (SRC / "video_core/texture_cache/format_lookup_table.cpp").read_text()
assert "if (format == TextureFormat::R32G32) {\n        blue = red;\n        alpha = red;\n    }" in format_source_new
assert "Hash(TextureFormat::G8R24, UNORM, UINT, UNORM, UNORM, LINEAR)" in format_source_new
converter_source = (SRC / "video_core/engines/sw_blitter/converter.cpp").read_text()
assert "    One,\n};" in converter_source
for token in ("Swizzle::B, Swizzle::G, Swizzle::R, Swizzle::A};",
              "Swizzle::R, Swizzle::G, Swizzle::B, Swizzle::A};",
              "Swizzle::B, Swizzle::G, Swizzle::R, Swizzle::One};",
              "Swizzle::R, Swizzle::G, Swizzle::B, Swizzle::One};"):
    assert token in converter_source, token
assert "out_component = DecodeHalf(value);" in converter_source
assert "insert_to_word(EncodeHalf(in_component));" in converter_source
assert "static_cast<u32>(std::nearbyint(clamped * static_cast<f64>(maximum)))" in converter_source
converter_half_body = section(
    converter_source,
    "// Half conversion adapted from Eglantine 556ca226d8add9dc40935aa10a35a006f0e283a5.\n",
    "\ntemplate <class ConverterTraits>", "half conversion")
converter_half_fixture = r'''
#include <bit>
#include <cassert>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <initializer_list>
using u16 = std::uint16_t;
using u32 = std::uint32_t;
using s32 = std::int32_t;
using f32 = float;
__HALF_BODY__
int main() {
    assert(DecodeHalf(0x0000) == 0.0f);
    assert(DecodeHalf(0x3c00) == 1.0f);
    assert(DecodeHalf(0xbc00) == -1.0f);
    assert(DecodeHalf(0x3800) == 0.5f);
    assert(EncodeHalf(1.0f) == 0x3c00);
    assert(EncodeHalf(-1.0f) == 0xbc00);
    assert(EncodeHalf(0.5f) == 0x3800);
    assert(EncodeHalf(0.0f) == 0x0000);
    assert(EncodeHalf(-0.0f) == 0x8000);
    assert(EncodeHalf(65536.0f) == 0x7c00);
    for (u32 bits : {0x0000u, 0x8000u, 0x3c00u, 0xbc00u, 0x3800u, 0x7bffu}) {
        const u16 half = static_cast<u16>(bits);
        assert(EncodeHalf(DecodeHalf(half)) == half);
    }
    std::puts("NS2_SW_BLITTER_HALF_HOST_PASS");
}
'''.replace("__HALF_BODY__", converter_half_body)
compile_and_run("sw-blitter-half", converter_half_fixture)
texture_cache_base_new = (SRC / "video_core/texture_cache/texture_cache_base.h").read_text()
texture_cache_new = (SRC / "video_core/texture_cache/texture_cache.h").read_text()
assert "PrepareOrRecreateImageView(const TICEntry& descriptor," in texture_cache_base_new
assert "TextureCache<P>::PrepareOrRecreateImageView" in texture_cache_new
assert "PrepareImageView(pair->second" not in texture_cache_new
assert "slot_image_views.contains(image_view_id)" in texture_cache_new
assert "const ImageViewId prepared = PrepareOrRecreateImageView(descriptor, view_id);" in texture_cache_new
assert "const ImageViewId prepared = PrepareOrRecreateImageView(descriptor, cached);" in texture_cache_new
assert texture_cache_new.count("PrepareOrRecreateImageView(") >= 5
assert "inline constexpr size_t MAX_HANDLE_PROGRAM_STACK = 1024;" in shader_info_new
assert "HandleProgramStackNeed(std::span<const u32> code)" in shader_info_new
assert "RunLongHandleProgram" in shader_info_new
texture_pass_new = (SRC / "shader_recompiler/ir_opt/texture_pass.cpp").read_text()
assert "constexpr size_t MaxHandlePending = 3;" in texture_pass_new
assert "HandleProgramStackNeed(code)" in texture_pass_new
assert "std::ranges::stable_sort(to_replace" in texture_pass_new
assert "last_format_handle" in texture_pass_new
nvhost_ctrl_new = (SRC / "core/hle/service/nvdrv/devices/nvhost_ctrl.cpp").read_text()
assert ("EventState::Signalling) {\n        host1x_syncpoint_manager.DeregisterHostAction("
        "event.assigned_syncpt, event.wait_handle);") in nvhost_ctrl_new
flow_source_new = (SHADER / "frontend/maxwell/structured_control_flow.cpp").read_text()
flow_header_new = (SHADER / "frontend/maxwell/structured_control_flow.h").read_text()
assert "MakeForGoto" in flow_source_new
assert "A program whose gotos take more than {} statements" in flow_source_new
assert "MaxGotoStatements" in flow_header_new
assert "max_goto_statements = MaxGotoStatements" in flow_header_new
assert "EmptyUnreachedBlocks" in flow_source_new
assert "CountEpilogues" in flow_source_new
assert "DefineUnreachedReads" in (SHADER / "ir_opt/ssa_rewrite_pass.cpp").read_text()
translate_source_new = (SHADER / "frontend/maxwell/translate_program.cpp").read_text()
assert "BuildASL left" in translate_source_new
assert "if (program.blocks.size() == program.post_order_blocks.size())" not in translate_source_new
fixed_state_new = (SRC / "video_core/renderer_vulkan/fixed_pipeline_state.h").read_text()
assert "UnpackLineStippleFactor(u32 packed)" in fixed_state_new
assert "line_stipple_factor; ///< The register's factor minus one" in fixed_state_new
assert "FixedPipelineState::UnpackLineStippleFactor(key.state.line_stipple_factor)" in (
    SRC / "video_core/renderer_vulkan/vk_graphics_pipeline.cpp").read_text()
draw_manager_new = (SRC / "video_core/engines/draw_manager.cpp").read_text()
assert "draw_state.index_buffer.first = 0;" in draw_manager_new
assert "draw_state.draw_mode = DrawMode::General;" in draw_manager_new
assert "draw_state.draw_indexed = false;" in draw_manager_new
control_flow_new = (SHADER / "frontend/maxwell/control_flow.cpp").read_text()
control_flow_header_new = (SHADER / "frontend/maxwell/control_flow.h").read_text()
assert "Block* entry_block;" in control_flow_header_new
assert "entry_block = label.block;" in control_flow_new
assert "Location lowest_read;" in control_flow_header_new
assert "table_entries_left{MaxTableReads(program_size_limit)}" in control_flow_new
assert "NameOf(*function.entry_block)" in control_flow_new
assert "if (function.entry_block != &*function.blocks.begin())" in flow_source_new

subprocess.run(["python3", "-B", str(ROOT / "vendor/tests/evaluate_texture_handle_fail_closed_host.py")],
               check=True)
subprocess.run(["python3", "-B", str(ROOT / "vendor/tests/handle_program_tic_guard_host.py")],
               check=True)

print("NS2_FC27_GENERIC_VENDOR_FIXES_PASS identity=1 shf=1 uniform_image=1 laid_out_array=1 wide_storage=1 mesh_lane=1 object_pool_free=1 compute_ir_release=1 network_eagain=1 query_flush_reuse=1 one_shot_timer=1 swapchain_view_formats=1 ipc_cmd_buf_zero=1 playback_queue_limit=1 amd_legacy_gcn=1 qualcomm_push_descriptor=1 iadd_overflow_boundary=1 nca_verify_stall=1 kernel_core_threads=1 fp_to_fixed_negative=1 ips_empty_record=1 logging_oom=1 bcat_name_nul=1 range_map_empty=1 audio_depop_bounds=1 audio_perf_bounds=1 audio_resample_ratio=1 nfc_key_magic=1 isberd_index=1 ips32_shift=1 texture_transcode_format=1 fp64_lower_imm=1 fp64_bias=1 f2i_double_cbuf=1 cbuf_bank_bound=1 tcs_invocation_id=1 compressed_storage_bounds=1 ssbo_bool_stop=1 image_grad_1d=1 glasm_grad_3d=1 compressed_read_short=1 f2i64_split=1 glasm_attr_slot=1 scalar_nan_lane=1 fdiv2s_lanes=1 fccmp_skip_exc=1 recip_est_lanes=1 indirect_short_read=1 demote_loop_keep=1 header_stage_inputs=1 tcs_vertex_outputs=1 queue_family_compute=1 shutdown_wait_stop=1 host1x_stop_devices=1 cfg_size_limit=1 track_miss_cache=1 push_descriptor_policy=1 dynarmic_x64_fixes=1 fp_estimate_refine=1 avx_vector_minmax=1 getq_zero_upper=1 structured_inline_bounds=1 spirv_declared_caps=1 storage_image_signed=1 barrier_scope=1 gradient_2d=1 tessellation_inputs=1 f2i_operand_range=1 qt_compress_symlink=1 texture_emission_order=1 subgroup_fadd=1 avx_vector_nan=1 cmd_robustness=1 gpu_bounds=1 audio_bounds=1 guest_bounds=1 service_bounds=1 audio_hardening=1 layer_nvhost_macro_bounds=1 applet_font_bounds=1 texture_size_bounds=1 syncpoint_invalid_actions=1 nvmap_unlock_allocated=1 npdm_kac_cap=1 nifm_ssid_bounds=1 cnmt_content_type=1 browser_url_bounds=1 cert_store_bounds=1 adpcm_param_bounds=1 swkbd_inline_storage=1 fermi2d_method_range=1 voice_channel_bounds=1 romfs_path_names=1 graphics_texture_buffer_limit=1 swkbd_inline_limits=1 shadow_depth_no_rescale=1 stage_cbuf_banks=1 readblock_mapping_lock=1 audio_stop_stalled_stream=1 opus_decode_out_bytes=1 time_zone_empty_output=1 ro_null_process=1 ssl_socket_null=1 hid_null_tmem=1 path_terminated_sf=1 nifm_temp_profile_bounds=1 host1x_bitstream_bounds=1 applet_arg_bounds=1 fsp_controller_guards=1 profile_atomic_save=1 lm_log_reader_bounds=1 swkbd_parse_bounds=1 vfs_file_lifetime=1 nvmap_close_deferred_release=1 audio_process_suspend=1 fsp_switch1_manual=1 vulkan_msaa_samples=1 astc_batch_submit=1 nca_lazy_sections=1 compile_stall_gate=1 ns2_narrow_global_loads=1 ns2_video_ready_tick=1 storage_view_swizzle=1 dma_full_surface_copy=1 cpu_astc_sse41=1 cpu_bcn_sse41=1 native_build_fix=1 runtime_regressions=1 f2i_bits=1 atom_status=1 foldadd_carry=1 tess_patch_load=1 spirv_layout14=1 r32g32=1 sw_blitter_channels=1 texture_prepare_recreate=1 handle_stack=1 texture_stable_sort=1 nvhost_signalling_rearm=1 goto_limit=1 unreachable_cleanup=1 line_stipple=1 inline_indices=1 entry_block=1 table_entries=1")
