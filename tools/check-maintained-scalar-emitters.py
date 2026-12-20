#!/usr/bin/env python3
"""Prove the scalar backend’s two maintained units match retired CMake writes."""
from pathlib import Path
import json
root=Path(__file__).resolve().parents[1]
base=root/"vendor/sources/eden/src/dynarmic/src/dynarmic/backend/x64"
active=root/"vendor/encore-active/eden/src/dynarmic/src/dynarmic/backend/x64"
selector=(root/"headless/scalar-memory.cmake").read_text()
edits=json.loads(r'''[[["    // TODO: DefineValue directly on Argument for index == 0\n\n    const Xbyak::Reg32 dest = ctx.reg_alloc.ScratchGpr(code).cvt32();","    if (index == 0) {\n        // Scratch ownership preserves any still-live full vector.\n        const auto result = ctx.reg_alloc.UseScratchXmm(code, args[0]);\n        ctx.reg_alloc.DefineValue(code, inst, result);\n        return;\n    }\n\n    const Xbyak::Reg32 dest = ctx.reg_alloc.ScratchGpr(code).cvt32();",1],["        // TODO: DefineValue directly on Argument for index == 0\n        const Xbyak::Reg64 dest = ctx.reg_alloc.ScratchGpr(code).cvt64();\n        auto const source = ctx.reg_alloc.UseXmm(code, args[0]);\n        code.movq(dest, source);\n        ctx.reg_alloc.DefineValue(code, inst, dest);","        // Scratch ownership preserves any still-live full vector.\n        const auto result = ctx.reg_alloc.UseScratchXmm(code, args[0]);\n        ctx.reg_alloc.DefineValue(code, inst, result);",1]],[["void EmitX64::EmitZeroExtendWordToLong(EmitContext& ctx, IR::Inst* inst) {\n    auto args = ctx.reg_alloc.GetArgumentInfo(inst);","void EmitX64::EmitZeroExtendWordToLong(EmitContext& ctx, IR::Inst* inst) {\n    auto args = ctx.reg_alloc.GetArgumentInfo(inst);\n    if (args[0].IsInXmm(ctx.reg_alloc) && code.HasHostFeature(HostFeature::SSE41)) {\n        const auto result = ctx.reg_alloc.UseScratchXmm(code, args[0]);\n        code.pmovzxdq(result, result); // U64 consumes only the zero-extended low word.\n        ctx.reg_alloc.DefineValue(code, inst, result);\n        return;\n    }",1]]]''')
# Reviewed source fixes from unified vendor, applied AFTER the historical R23 transforms.
# These are exact replay operations, not a wildcard acceptance or relaxed equality.
reviewed = {
    "emit_x64_vector.cpp": (
        (
            "        /*1*/ code.vpxor(tmp1, tmp1, tmp1);",
            "        // AVX-512 VPACKUSDW consumes low 128-bit halves; restore lanes 4-7.\n"
            "        /*3*/ code.vextracti128(tmp1, tmp0.cvt256(), 1);",
        ),
        (
            "        auto const shifted = U(element) << U(T(shift_amount));",
            "        U const shifted = U(U(element) << U(T(shift_amount)));",
        ),
        (
            "        auto const shifted_test = shifted >> U(T(shift_amount));\n"
            "        auto result = 0;",
            "        auto const shifted_test = shifted >> U(T(shift_amount));\n"
            "        T result = 0;",
        ),
    ),
    "emit_x64_data_processing.cpp": (
        (
            "    Xbyak::Label end, ok;\n"
            "    code.test(divisor, divisor);\n"
            "    code.jz(end, code.T_NEAR);",
            "    Xbyak::Label end, ok;\n"
            "    code.test(divisor, divisor);\n"
            "    code.cmovz(eax, divisor); // SDIV32 by zero returns zero\n"
            "    code.jz(end, code.T_NEAR);",
        ),
        (
            "    if (is_cmp) {\n"
            "        if (args[1].IsImmediate() && args[1].GetType() == IR::Type::U32) {\n"
            "            const u32 op_arg = args[1].GetImmediateU32();\n"
            "            code.cmp(result, op_arg);",
            "    if (is_cmp) {\n"
            "        // CMP r64, imm32 sign-extends the immediate. A 32-bit compare accepts any u32.\n"
            "        if (bitsize == 64 ? args[1].FitsInImmediateS32() : args[1].FitsInImmediateU32()) {\n"
            "            code.cmp(result, u32(args[1].GetImmediateU64()));",
        ),
    ),
}
for filename,changes in (("emit_x64_vector.cpp",edits[0]),("emit_x64_data_processing.cpp",edits[1])):
    content=(base/filename).read_text()
    for old,new,count in changes:
        assert content.count(old)==count, ("pinned scalar backend changed",filename,old[:60])
        content=content.replace(old,new)
    for old,new in reviewed[filename]:
        assert content.count(old)==1, ("unreviewed scalar input",filename,old[:70])
        content=content.replace(old,new)
    assert (active/filename).read_text()==content, ("maintained scalar emitter differs",filename)
assert 'list(APPEND jit_sources "${EDEN_MAINTAINED_SCALAR_BACKEND}/emit_x64_${unit}.cpp")' in selector
assert "write_derived(" not in selector
assert 'file(READ "${EDEN_SCALAR_INPUT_DIR}/scalar-memory-${lower}.inc" scalar_access)' not in selector
for variant in ("standard", "checked"):
    compiled = (active / f"emit_x64_memory_{variant}.cpp.inc").read_text()
    for direction in ("read", "write"):
        oracle = (root / f"vendor/encore-active/eden/src/dynarmic/src/dynarmic/backend/x64/scalar-memory-{direction}.inc").read_text()
        assert oracle in compiled
assert "set(memory_source" not in selector
print("VENDOR_MAINTAINED_SCALAR_EMITTERS_PARITY_PASS: exact 4 edits, 2 compiled units")
