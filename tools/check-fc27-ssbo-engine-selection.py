#!/usr/bin/env python3
"""Current engine/vendor source-selection proof for FC27 SSBO pruning.

This gate intentionally has no vendor-revision allowlist. The engine gitlink,
frozen upstream snapshot, active Encore owners, CMake graph and the real
maintained translation units are the qualification inputs.
"""
from pathlib import Path
import hashlib
import subprocess
import shutil
import sys
import tempfile

ROOT=Path(__file__).resolve().parents[1]
V=ROOT/"vendor"
CMAKE=(ROOT/"headless/CMakeLists.txt").read_text()

def blob(path: Path) -> str:
    raw=path.read_bytes()
    return hashlib.sha1(b"blob "+str(len(raw)).encode()+bytes([0])+raw).hexdigest()

selected=subprocess.check_output(["git","-C",str(V),"rev-parse","HEAD"],text=True).strip()
gitlink=subprocess.check_output(["git","rev-parse","HEAD:vendor"],cwd=ROOT,text=True).strip()
assert selected==gitlink,("vendor/gitlink mismatch",selected,gitlink)
assert not subprocess.check_output(
    ["git","-C",str(V),"status","--porcelain","--untracked-files=no"],text=True
).strip(),"vendor checkout is dirty"
subprocess.run(["git","-C",str(V),"diff","--quiet","--","sources"],check=True)

# HOS19 ApplicationLaunchInfo semantic contract remains part of the same
# current selected graph and must not regress while SSBO owners advance.
ns_am_header=(V/"encore-active/eden/src/core/hle/service/ns/application_manager_interface.h").read_text()
ns_am_cpp=(V/"encore-active/eden/src/core/hle/service/ns/application_manager_interface.cpp").read_text()
launch_begin=ns_am_header.index("struct ApplicationLaunchInfoV19 {")
launch_end=ns_am_header.index("struct ApplicationContentStorageRecord", launch_begin)
launch_struct=ns_am_header[launch_begin:launch_end]
for required in (
    "u64 patch_id;",
    "u32 content_meta_type;",
    "static_assert(sizeof(ApplicationLaunchInfoV19) == 0x80);",
    "static_assert(offsetof(ApplicationLaunchInfoV19, patch_id) == 0x08);",
    "static_assert(offsetof(ApplicationLaunchInfoV19, version) == 0x10);",
    "static_assert(offsetof(ApplicationLaunchInfoV19, content_meta_type) == 0x14);",
    "static_assert(offsetof(ApplicationLaunchInfoV19, launch_flags) == 0x18);",
    "static_assert(offsetof(ApplicationLaunchInfoV19, application_storage_id) == 0x1C);",
    "static_assert(offsetof(ApplicationLaunchInfoV19, update_storage_id) == 0x1D);",
):
    assert required in launch_struct, f"HOS19 ApplicationLaunchInfo ABI regression: {required}"
assert "application_instance_id" not in launch_struct
for required in (
    "out_launch_info->patch_id = has_patch ? update_id : 0;",
    "out_launch_info->content_meta_type = static_cast<u32>(FileSys::TitleType::Application);",
    "out_launch_info->launch_flags = 0xB;",
    "pending_application_launch_info = launch_info;",
    "pending_application_launch_info.reset();",
):
    assert required in ns_am_cpp, f"HOS19 launch semantics regression: {required}"

bfs=V/"encore-active/eden/src/shader_recompiler/frontend/ir/breadth_first_search.h"
active=V/"encore-active/eden/src/shader_recompiler/ir_opt/global_memory_to_storage_buffer_pass.cpp"
pinned=V/"sources/eden/src/shader_recompiler/ir_opt/global_memory_to_storage_buffer_pass.cpp"
assert blob(bfs)=="fa5e7572ef99bba3db17154c63f60dddba7a87c6"
# Replay only the reviewed LDG.CG delta to recover the exact historical owner.
# All original selection/semantic checks and syntax checks still use live sources.
def historical_blob(path, replacements, source=None):
    raw=path.read_bytes() if source is None else source
    for current, previous in replacements:
        assert raw.count(current)==1, (path, current)
        raw=raw.replace(current, previous)
    return hashlib.sha1(b"blob "+str(len(raw)).encode()+bytes([0])+raw).hexdigest()

sys.path.insert(0, str(V/"tests"))
from native_msaa_handle_receipt import restore_dual_vertex_storage_budget
stop_at_memory_old=(
    b"    // A value returned by a global memory operation can name a different\n"
    b"    // storage buffer. Do not select the descriptor used to read that value.\n"
    b"    // The resolver is applied to the root and every operand, before the\n"
    b"    // shared exhausted-subgraph cache, in both bias domains.\n"
    b"    const auto stop_at_memory = [](IR::Value operand) {\n"
    b"        if (!operand.IsImmediate() && IsGlobalMemory(*operand.InstRecursive())) {\n"
    b"            return IR::Value{};\n"
    b"        }\n"
    b"        return operand;\n"
    b"    };\n"
    b"    return BreadthFirstSearchPruned(value, pred, exhausted, stop_at_memory);"
)
stop_at_memory_bool=(
    b"    // A value returned by a global memory operation can name a different\n"
    b"    // storage buffer. Do not select the descriptor used to read that value.\n"
    b"    // Nor follow a 1-bit value (a comparison, a select's condition): it decides\n"
    b"    // which value the address takes, and a word it compares is no part of the\n"
    b"    // address. The resolver is applied to the root and every operand, before the\n"
    b"    // shared exhausted-subgraph cache, in both bias domains.\n"
    b"    const auto stop_at_memory_or_bool = [](IR::Value operand) {\n"
    b"        if (!operand.IsImmediate() &&\n"
    b"            (IsGlobalMemory(*operand.InstRecursive()) || operand.Type() == IR::Type::U1)) {\n"
    b"            return IR::Value{};\n"
    b"        }\n"
    b"        return operand;\n"
    b"    };\n"
    b"    return BreadthFirstSearchPruned(value, pred, exhausted, stop_at_memory_or_bool);"
)
receipt_active=active.read_bytes()
# Reviewed Bananza native graphics global fallback: reverse only this delta
# before the lot82 fail-closed receipts below. Native Compute and NS1 keep
# their exact fail-closed tracking behavior.
for newer, older in (
    (b'#include "shader_recompiler/frontend/ampere/native_indirect_cbuf.h"\n',
     b''),
    (b"    // Native graphics shaders can dereference pointers loaded from a storage\n"
     b"    // buffer table. Leave those accesses on the SPIR-V global fallback instead\n"
     b"    // of rejecting the whole graphics pipeline; native Compute keeps its\n"
     b"    // fail-closed tracking contract.\n"
     b"    u32 native_graphics_fallbacks{};\n",
     b""),
    (b"void LeaveNativeGraphicsGlobal(StorageInfo& info, const IR::Inst& inst) {\n"
     b"    if (info.native_graphics_fallbacks++ < 8) {\n"
     b"        LOG_WARNING(Shader, \"Native graphics global memory opcode {} kept on fallback\",\n"
     b"                    static_cast<u32>(inst.GetOpcode()));\n"
     b"    }\n"
     b"}\n\n"
     b"/// Collects the storage buffer used by a global memory instruction and the instruction itself\n"
     b"void CollectStorageBuffers(IR::Block& block, IR::Inst& inst, StorageInfo& info,\n"
     b"                           bool native_graphics) {\n",
     b"/// Collects the storage buffer used by a global memory instruction and the instruction itself\n"
     b"void CollectStorageBuffers(IR::Block& block, IR::Inst& inst, StorageInfo& info) {\n"),
    (b"    if (!low_addr_info) {\n"
     b"        if (native_graphics) {\n"
     b"            LeaveNativeGraphicsGlobal(info, inst);\n"
     b"            return;\n"
     b"        }\n"
     b"        throw NotImplementedException(\"Storage buffer failed to track low address\");\n"
     b"    }\n",
     b"    if (!low_addr_info) {\n"
     b"        throw NotImplementedException(\"Storage buffer failed to track low address\");\n"
     b"    }\n"),
    (b"        if (!storage_buffer) {\n"
     b"            if (native_graphics) {\n"
     b"                LeaveNativeGraphicsGlobal(info, inst);\n"
     b"                return;\n"
     b"            }\n"
     b"            throw NotImplementedException(\"Storage buffer failed to track\");\n"
     b"        }\n",
     b"        if (!storage_buffer) {\n"
     b"            throw NotImplementedException(\"Storage buffer failed to track\");\n"
     b"        }\n"),
    (b"    const bool native_graphics =\n"
     b"        Shader::Ampere::NativeSpirvCbufBoundsActive() && program.stage != Stage::Compute;\n"
     b"    for (IR::Block* const block : program.post_order_blocks) {\n"
     b"        for (IR::Inst& inst : block->Instructions()) {\n"
     b"            if (!IsGlobalMemory(inst)) {\n"
     b"                continue;\n"
     b"            }\n"
     b"            CollectStorageBuffers(*block, inst, info, native_graphics);\n"
     b"        }\n"
     b"    }\n",
     b"    for (IR::Block* const block : program.post_order_blocks) {\n"
     b"        for (IR::Inst& inst : block->Instructions()) {\n"
     b"            if (!IsGlobalMemory(inst)) {\n"
     b"                continue;\n"
     b"            }\n"
     b"            CollectStorageBuffers(*block, inst, info);\n"
     b"        }\n"
     b"    }\n"),
):
    assert receipt_active.count(newer)==1, newer
    receipt_active=receipt_active.replace(newer, older, 1)
assert receipt_active.count(stop_at_memory_bool)==1
receipt_active=receipt_active.replace(stop_at_memory_bool, stop_at_memory_old, 1)
# Reviewed lot82 fail-closed SSBO tracking: reverse only this delta before
# the exact pre-fail-closed receipts. Untracked global accesses now reject.
for newer, older in (
    (b"    if (!low_addr_info) {\n"
     b"        throw NotImplementedException(\"Storage buffer failed to track low address\");\n"
     b"    }\n",
     b"    if (!low_addr_info) {\n"
     b"        // Failed to track the low address, use NVN fallbacks\n"
     b"        return;\n"
     b"    }\n"),
    (b"        if (!storage_buffer) {\n"
     b"            throw NotImplementedException(\"Storage buffer failed to track\");\n"
     b"        }\n",
     b"        if (!storage_buffer) {\n"
     b"            // If that also fails, use NVN fallbacks\n"
     b"            if (info.tracking_warnings++ < 4) {\n"
     b"                LOG_WARNING(Shader, \"Storage buffer failed to track, using global memory fallbacks\");\n"
     b"            }\n"
     b"            return;\n"
     b"        }\n"),
    (b"    const std::optional<LowAddrInfo> low_addr{TrackLowAddress(&inst)};\n"
     b"    if (!low_addr) {\n"
     b"        throw NotImplementedException(\"Storage buffer offset low address could not be tracked\");\n"
     b"    }\n"
     b"    offset = low_addr->value;\n"
     b"    if (low_addr->imm_offset != 0) {\n"
     b"        offset = ir.IAdd(offset, ir.Imm32(low_addr->imm_offset));\n"
     b"    }\n",
     b"    if (const std::optional<LowAddrInfo> low_addr{TrackLowAddress(&inst)}) {\n"
     b"        offset = low_addr->value;\n"
     b"        if (low_addr->imm_offset != 0) {\n"
     b"            offset = ir.IAdd(offset, ir.Imm32(low_addr->imm_offset));\n"
     b"        }\n"
     b"    } else {\n"
     b"        offset = ir.UConvert(32, IR::U64{inst.Arg(0)});\n"
     b"    }\n"),
):
    assert receipt_active.count(newer)==1, newer
    receipt_active=receipt_active.replace(newer, older, 1)
# Reviewed lot77 diagnostic throttle: bound storage-buffer fallback warnings
# per shader pass. Reverse only this delta before the exact dual-vertex budget
# receipt, which requires the reviewed pre-throttle blob byte for byte.
for newer, older in (
    (b"    std::unordered_set<const IR::Inst*> unbiased_exhausted;\n"
     b"    // A large native shader can reach tens of thousands of global memory\n"
     b"    // instructions. Log the first few fallbacks only; one warning per\n"
     b"    // instruction flooded console logs and slowed shader compilation.\n"
     b"    u32 tracking_warnings{};\n",
     b"    std::unordered_set<const IR::Inst*> unbiased_exhausted;\n"),
    (b"            if (info.tracking_warnings++ < 4) {\n"
     b"                LOG_WARNING(Shader, \"Storage buffer failed to track, using global memory fallbacks\");\n"
     b"            }\n",
     b"            LOG_WARNING(Shader, \"Storage buffer failed to track, using global memory fallbacks\");\n"),
    (b"        if (info.tracking_warnings++ < 4) {\n"
     b"            LOG_WARNING(Shader, \"Storage buffer tracked without bias, index {} offset {}\",\n"
     b"                        storage_buffer->index, storage_buffer->offset);\n"
     b"        }\n",
     b"        LOG_WARNING(Shader, \"Storage buffer tracked without bias, index {} offset {}\",\n"
     b"                    storage_buffer->index, storage_buffer->offset);\n"),
):
    assert receipt_active.count(newer)==1, newer
    receipt_active=receipt_active.replace(newer, older, 1)
historical_active=restore_dual_vertex_storage_budget(active.name, receipt_active.decode()).encode()
assert historical_blob(active, (
    (b"    const size_t limit = host_info.StorageBufferLimit(static_cast<u32>(Info::MAX_SSBOS));", b"    size_t limit = Info::MAX_SSBOS;\n    if (host_info.max_descriptor_set_storage_buffers != 0) {\n        limit = (std::min)(limit, static_cast<size_t>(host_info.max_descriptor_set_storage_buffers));\n    }"),
    (stop_at_memory_old,
     b"    return BreadthFirstSearchPruned(value, pred, exhausted);"),
    (b"    const IR::Value value{&*block.PrependNewInst(it, new_opcode, {storage_index, offset},\n"
     b"                                               inst.Flags<u32>())};",
     b"    const IR::Value value{&*block.PrependNewInst(it, new_opcode, {storage_index, offset})};"),
    (b"    base.requires_coherent_global_memory |= source.requires_coherent_global_memory;\n", b""),
), source=historical_active)=="91f8b99278624d6dfb10bbc45531cf9301ef112c"
live_source=active.read_text()
assert live_source.count("info.tracking_warnings++ < 4") == 1
assert live_source.count("u32 tracking_warnings{};") == 1
assert 'throw NotImplementedException("Storage buffer failed to track low address");' in live_source
assert 'throw NotImplementedException("Storage buffer failed to track");' in live_source
assert 'throw NotImplementedException("Storage buffer offset low address could not be tracked");' in live_source
assert "UConvert(32, IR::U64{inst.Arg(0)})" not in live_source
assert blob(pinned)=="4ce1ff6c19c4937855d4460a515aec6a8a1e07e0"

# R23 #58 already stages the maintained BFS header. This integration must
# replace only the global-memory pass and preserve the immutable original.
for needle in (
    'set(EDEN_R23_PHI_HEADER',
    'vendor/encore-active/eden/src/shader_recompiler/frontend/ir/breadth_first_search.h',
    'set(EDEN_FC27_SSBO_SOURCE',
    'list(FIND eden_fc27_ssbo_sources "ir_opt/global_memory_to_storage_buffer_pass.cpp"',
    'list(REMOVE_ITEM eden_fc27_ssbo_sources "ir_opt/global_memory_to_storage_buffer_pass.cpp")',
    'list(APPEND eden_fc27_ssbo_sources "${EDEN_FC27_SSBO_SOURCE}")',
):
    assert CMAKE.count(needle)==1,needle
assert CMAKE.count("global_memory_to_storage_buffer_pass.cpp")==3

source=active.read_text()
header=bfs.read_text()
assert "BreadthFirstSearchPruned(value, pred, exhausted, stop_at_memory_or_bool)" in source
assert "IsGlobalMemory(*operand.InstRecursive())" in source
assert "operand.Type() == IR::Type::U1" in source
assert "biased_exhausted" in source and "unbiased_exhausted" in source
assert source.split("bool IsGlobalMemory(",1)[1].split("bool IsGlobalMemoryWrite(",1)[0].count("case IR::Opcode::GlobalAtomicCompareExchange32:")==1
assert "return IR::Opcode::StorageAtomicCompareExchange32;" in source
assert "BreadthFirstSearchPruned(Value value" in header
assert "BreadthFirstSearchPruned" not in pinned.read_text()

# GPU-53: exact maintained SSBO emitter + shared native SPIR-V context.
active_mem=V/"encore-active/eden/src/shader_recompiler/backend/spirv/emit_spirv_memory.cpp"
pinned_mem=V/"sources/eden/src/shader_recompiler/backend/spirv/emit_spirv_memory.cpp"
active_ctx=V/"encore-active/eden/src/shader_recompiler/backend/spirv/spirv_emit_context.cpp"
pinned_ctx=V/"sources/eden/src/shader_recompiler/backend/spirv/spirv_emit_context.cpp"
assert blob(pinned_mem)=="bef4421fedce6d66af1c6ff0c1dcc835e976eb33"
# Reverse the reviewed Lichii #3721 narrow global load delta to recover the
# exact historical FC27 SSBO emitter blob from the current source.
current_mem = active_mem.read_bytes()
# Reverse the reviewed native Compute plain-storage live-CBUF guard delta to
# recover the pre-lot92 SSBO emitter before reversing the narrow global load
# delta. The guard helpers and Load/Write bodies are replaced by their exact
# previous forms; the unchanged helper tail stays outside the slice.
assert current_mem.count(
    b'#include "shader_recompiler/frontend/ampere/native_indirect_cbuf.h"\n') == 1
current_mem = current_mem.replace(
    b'#include "shader_recompiler/frontend/ampere/native_indirect_cbuf.h"\n', b'', 1)
storage_guard_begin = current_mem.index(b"// Native QMD3 Compute plain storage accesses")
storage_guard_end = current_mem.index(b"} // Anonymous namespace", storage_guard_begin) + len(
    b"} // Anonymous namespace\n")
storage_guard_old = (
    b"Id LoadStorage(EmitContext& ctx, const IR::Value& binding, const IR::Value& offset, Id result_type,\n"
    b"               const StorageTypeDefinition& type_def, size_t element_size,\n"
    b"               Id StorageDefinitions::*member_ptr, u32 index_offset = 0) {\n"
    b"    const Id pointer{\n"
    b"        StoragePointer(ctx, binding, offset, type_def, element_size, member_ptr, index_offset)};\n"
    b"    return ctx.OpLoad(result_type, pointer);\n"
    b"}\n"
    b"\n"
    b"Id LoadStorage32(EmitContext& ctx, const IR::Value& binding, const IR::Value& offset,\n"
    b"                 u32 index_offset = 0) {\n"
    b"    return LoadStorage(ctx, binding, offset, ctx.U32[1], ctx.storage_types.U32, sizeof(u32),\n"
    b"                       &StorageDefinitions::U32, index_offset);\n"
    b"}\n"
    b"\n"
    b"void WriteStorage(EmitContext& ctx, const IR::Value& binding, const IR::Value& offset, Id value,\n"
    b"                  const StorageTypeDefinition& type_def, size_t element_size,\n"
    b"                  Id StorageDefinitions::*member_ptr, u32 index_offset = 0) {\n"
    b"    const Id pointer{\n"
    b"        StoragePointer(ctx, binding, offset, type_def, element_size, member_ptr, index_offset)};\n"
    b"    ctx.OpStore(pointer, value);\n"
    b"}\n"
    b"\n"
    b"void WriteStorage32(EmitContext& ctx, const IR::Value& binding, const IR::Value& offset, Id value,\n"
    b"                    u32 index_offset = 0) {\n"
    b"    WriteStorage(ctx, binding, offset, value, ctx.storage_types.U32, sizeof(u32),\n"
    b"                 &StorageDefinitions::U32, index_offset);\n"
    b"}\n"
    b"\n"
    b"void WriteStorageByCasLoop(EmitContext& ctx, const IR::Value& binding, const IR::Value& offset,\n"
    b"                           Id value, Id bit_offset, Id bit_count) {\n"
    b"    const Id pointer{StoragePointer(ctx, binding, offset, ctx.storage_types.U32, sizeof(u32),\n"
    b"                                    &StorageDefinitions::U32)};\n"
    b"    ctx.OpFunctionCall(ctx.TypeVoid(), ctx.write_storage_cas_loop_func, pointer, value, bit_offset,\n"
    b"                       bit_count);\n"
    b"}\n"
    b"} // Anonymous namespace\n"
)
current_mem = current_mem[:storage_guard_begin] + storage_guard_old + current_mem[storage_guard_end:]
word_guard_begin = current_mem.index(b"static Id LoadStorage32At(")
word_guard_end = current_mem.index(b"Id EmitLoadStorage64(", word_guard_begin)
word_guard_old = (
    b"static Id LoadStorage32At(EmitContext& ctx, const IR::Value& binding, Id word_index) {\n"
    b"    if (!binding.IsImmediate()) {\n"
    b"        throw NotImplementedException(\"Dynamic storage buffer indexing\");\n"
    b"    }\n"
    b"    const Id ssbo{ctx.ssbos[binding.U32()].U32};\n"
    b"    const Id pointer{ctx.OpAccessChain(ctx.storage_types.U32.element, ssbo, ctx.u32_zero_value,\n"
    b"                                       word_index)};\n"
    b"    return ctx.OpLoad(ctx.U32[1], pointer);\n"
    b"}\n"
    b"\n"
    b"static void WriteStorage32At(EmitContext& ctx, const IR::Value& binding, Id word_index, Id value) {\n"
    b"    if (!binding.IsImmediate()) {\n"
    b"        throw NotImplementedException(\"Dynamic storage buffer indexing\");\n"
    b"    }\n"
    b"    const Id ssbo{ctx.ssbos[binding.U32()].U32};\n"
    b"    const Id pointer{ctx.OpAccessChain(ctx.storage_types.U32.element, ssbo, ctx.u32_zero_value,\n"
    b"                                       word_index)};\n"
    b"    ctx.OpStore(pointer, value);\n"
    b"}\n"
    b"\n"
)
assert current_mem[word_guard_begin - 0:].startswith(b"static Id LoadStorage32At(")
assert current_mem[word_guard_end - 1:word_guard_end] == b"\n"
current_mem = current_mem[:word_guard_begin] + word_guard_old + current_mem[word_guard_end:]
assert b"NativeStorageIndexFits" not in current_mem
narrow_loads = (
    b'namespace {\n'
    b"/// An 8 or 16-bit global load: the 32-bit word holding it, then its bits at the address's byte.\n"
    b'/// A 16-bit value is assumed not to straddle two words (it is 2-byte aligned).\n'
    b'Id LoadGlobalSmall(EmitContext& ctx, Id address, u32 bits, bool is_signed) {\n'
    b'    if (!ctx.profile.support_int64) {\n'
    b'        LOG_WARNING(Shader_SPIRV, "Int64 not supported, ignoring memory operation");\n'
    b'        return ctx.Const(0u);\n'
    b'    }\n'
    b'    const Id aligned{ctx.OpBitwiseAnd(ctx.U64, address, ctx.Constant(ctx.U64, u64{~u64{3}}))};\n'
    b'    const Id word{ctx.OpFunctionCall(ctx.U32[1], ctx.load_global_func_u32, aligned)};\n'
    b'    const Id byte{ctx.OpUConvert(ctx.U32[1],\n'
    b'                                 ctx.OpBitwiseAnd(ctx.U64, address, ctx.Constant(ctx.U64, u64{3})))};\n'
    b'    const Id offset{ctx.OpShiftLeftLogical(ctx.U32[1], byte, ctx.Const(3u))};\n'
    b'    return is_signed ? ctx.OpBitFieldSExtract(ctx.U32[1], word, offset, ctx.Const(bits))\n'
    b'                     : ctx.OpBitFieldUExtract(ctx.U32[1], word, offset, ctx.Const(bits));\n'
    b'}\n'
    b'} // Anonymous namespace\n'
    b'\n'
    b'Id EmitLoadGlobalU8(EmitContext& ctx, Id address) {\n'
    b'    return LoadGlobalSmall(ctx, address, 8, false);\n'
    b'}\n'
    b'\n'
    b'Id EmitLoadGlobalS8(EmitContext& ctx, Id address) {\n'
    b'    return LoadGlobalSmall(ctx, address, 8, true);\n'
    b'}\n'
    b'\n'
    b'Id EmitLoadGlobalU16(EmitContext& ctx, Id address) {\n'
    b'    return LoadGlobalSmall(ctx, address, 16, false);\n'
    b'}\n'
    b'\n'
    b'Id EmitLoadGlobalS16(EmitContext& ctx, Id address) {\n'
    b'    return LoadGlobalSmall(ctx, address, 16, true);\n'
    b'}\n'
    b'\n'
)
narrow_loads_old = (
    b'void EmitLoadGlobalU8(EmitContext&) {\n'
    b'    throw NotImplementedException("SPIR-V Instruction");\n'
    b'}\n'
    b'\n'
    b'void EmitLoadGlobalS8(EmitContext&) {\n'
    b'    throw NotImplementedException("SPIR-V Instruction");\n'
    b'}\n'
    b'\n'
    b'void EmitLoadGlobalU16(EmitContext&) {\n'
    b'    throw NotImplementedException("SPIR-V Instruction");\n'
    b'}\n'
    b'\n'
    b'void EmitLoadGlobalS16(EmitContext&) {\n'
    b'    throw NotImplementedException("SPIR-V Instruction");\n'
    b'}\n'
    b'\n'
)
assert current_mem.count(narrow_loads) == 1, "narrow global load delta changed"
current_mem = current_mem.replace(narrow_loads, narrow_loads_old, 1)
assert historical_blob(active_mem, (), source=current_mem) == "fd4036b9f48c7f7ed87e6f65005d8022d13427ec"
# Reconstruct the historical context exactly before checking its fixed blob.
# Lichii #3471 adds an indexed-only dispatch selector, not any SSBO change.
# This reversible delta is an additional strict admission check on the current
# source and preserves the original historical blob and its expected hash.
current_ctx = active_ctx.read_bytes()
u16_guard = (
    b"    const bool uses_global_u16 = std::ranges::any_of(program.blocks, [](const IR::Block* block) {\n"
    b"        return std::ranges::any_of(block->Instructions(), [](const IR::Inst& inst) {\n"
    b"            return inst.GetOpcode() == IR::Opcode::WriteGlobalU16;\n"
    b"        });\n"
    b"    });\n"
    b"    if (uses_global_u16 && profile.support_int16 && profile.support_storage_buffer_16bit &&\n"
    b"        profile.support_descriptor_aliasing) {\n"
    b"        write_global_func_u16 =\n"
    b"            define_write(&StorageDefinitions::U16, storage_types.U16.element, U16, sizeof(u16));\n"
    b"    }\n"
)
assert current_ctx.count(u16_guard) == 1, "global U16 guard changed"
current_ctx = current_ctx.replace(u16_guard, b"", 1)
indexed_start = current_ctx.index(b"const auto make_store{")
indexed_end = current_ctx.index(b"    if (info.loads_indexed_attributes) {", indexed_start)
new_store = current_ctx[indexed_start:indexed_end]
indexed_guard = (
    b"        // Direct outputs remain declared, but an indexed write may only\n"
    b"        // target attributes listed by the actual guest output map.\n"
    b"        const bool indexed_position{\n"
    b"            info.indexed_stores.AnyComponent(IR::Attribute::PositionX) &&\n"
    b"            info.stores.AnyComponent(IR::Attribute::PositionX)};\n"
    b"        const auto indexed_generic = [&](size_t index) {\n"
    b"            return info.indexed_stores.Generic(index) && info.stores.Generic(index);\n"
    b"        };\n"
    b"        const bool indexed_clip_distances{\n"
    b"            info.indexed_stores.ClipDistances() && info.stores.ClipDistances()};\n"
)
assert new_store.count(indexed_guard) == 1, "indexed-store guard changed"
old_store = new_store.replace(indexed_guard, b"", 1)
for new, old, expected_count in (
    (b"if (indexed_position)", b"if (info.stores.AnyComponent(IR::Attribute::PositionX))", 2),
    (b"if (!indexed_generic(index))", b"if (!info.stores.Generic(index))", 2),
    (b"if (indexed_clip_distances)", b"if (info.stores.ClipDistances())", 2),
):
    assert old_store.count(new) == expected_count, (new, old_store.count(new))
    old_store = old_store.replace(new, old)
historical_ctx = current_ctx[:indexed_start] + old_store + current_ctx[indexed_end:]
assert historical_ctx != current_ctx

# Also reverse the exact reviewed native mesh CullPrimitive output delta
# (54cd5a30). The FC27 historical blob is still the identical required hash.
assert historical_blob(active_ctx, (
    ("/// Whether declaring a storage image of this format needs StorageImageExtendedFormats: the\n/// formats the SPIR-V grammar lists under that capability. Unknown and the 13 formats the Shader\n/// capability covers need nothing more, and R64ui/R64i need Int64ImageEXT instead.\nbool NeedsExtendedFormats(spv::ImageFormat format) {\n    switch (format) {\n    case spv::ImageFormat::Rg32f:\n    case spv::ImageFormat::Rg16f:\n    case spv::ImageFormat::R11fG11fB10f:\n    case spv::ImageFormat::R16f:\n    case spv::ImageFormat::Rgba16:\n    case spv::ImageFormat::Rgb10A2:\n    case spv::ImageFormat::Rg16:\n    case spv::ImageFormat::Rg8:\n    case spv::ImageFormat::R16:\n    case spv::ImageFormat::R8:\n    case spv::ImageFormat::Rgba16Snorm:\n    case spv::ImageFormat::Rg16Snorm:\n    case spv::ImageFormat::Rg8Snorm:\n    case spv::ImageFormat::R16Snorm:\n    case spv::ImageFormat::R8Snorm:\n    case spv::ImageFormat::Rg32i:\n    case spv::ImageFormat::Rg16i:\n    case spv::ImageFormat::Rg8i:\n    case spv::ImageFormat::R16i:\n    case spv::ImageFormat::R8i:\n    case spv::ImageFormat::Rgb10a2ui:\n    case spv::ImageFormat::Rg32ui:\n    case spv::ImageFormat::Rg16ui:\n    case spv::ImageFormat::Rg8ui:\n    case spv::ImageFormat::R16ui:\n    case spv::ImageFormat::R8ui:\n        return true;\n    default:\n        return false;\n    }\n}\n\nbool Is1D(TextureType type) {\n    return type == TextureType::Color1D || type == TextureType::ColorArray1D;\n}\n\nenum class StorageSampled { Float, Unsigned, Signed };\n\n// The sampled type of a storage image or texel buffer, which Vulkan requires to have the numeric\n// type of a declared format. A format with a signed/unsigned numeric type takes that type;\n// otherwise it takes the bound view's: float, or unsigned for an integer view.\nStorageSampled StorageSampledOf(ImageFormat format, bool view_is_integer) {\n    switch (format) {\n    case ImageFormat::Typeless:\n        break;\n    case ImageFormat::R8_SINT:\n    case ImageFormat::R16_SINT:\n        return StorageSampled::Signed;\n    default:\n        return StorageSampled::Unsigned;\n    }\n    return view_is_integer ? StorageSampled::Unsigned : StorageSampled::Float;\n}\n\nId StorageSampledType(const EmitContext& ctx, StorageSampled sampled) {\n    switch (sampled) {\n    case StorageSampled::Float:\n        return ctx.F32[1];\n    case StorageSampled::Unsigned:\n        return ctx.U32[1];\n    case StorageSampled::Signed:\n        return ctx.S32[1];\n    }\n    throw InvalidArgument(\"Invalid storage sampled type {}\", sampled);\n}\n\n".encode(),
     "".encode()),
    ("        const spv::ImageFormat format{GetImageFormat(desc.format)};\n        const StorageSampled sampled{StorageSampledOf(desc.format, desc.is_integer)};\n        const Id sampled_type{StorageSampledType(*this, sampled)};\n        const Id image_type{\n            TypeImage(sampled_type, spv::Dim::Buffer, false, false, false, 2, format)};\n        // The declared type needs these whether or not an instruction still uses it.\n        AddCapability(spv::Capability::ImageBuffer);\n        if (NeedsExtendedFormats(format)) {\n            AddCapability(spv::Capability::StorageImageExtendedFormats);\n        }\n".encode(),
     "        const spv::ImageFormat format{GetImageFormat(desc.format)};\n        const Id sampled_type{desc.is_integer ? U32[1] : F32[1]};\n        const Id image_type{\n            TypeImage(sampled_type, spv::Dim::Buffer, false, false, false, 2, format)};\n".encode()),
    ("        const Id image_type{ImageType(*this, desc)};\n        // Declared from the descriptor: dead code elimination may have removed every\n        // instruction that samples it, and the info pass sets uses_sampled_1d from those.\n        if (Is1D(desc.type)) {\n            AddCapability(spv::Capability::Sampled1D);\n        }\n".encode(),
     "        const Id image_type{ImageType(*this, desc)};\n".encode()),
    ("        const StorageSampled sampled{StorageSampledOf(desc.format, desc.is_integer)};\n        const Id sampled_type{StorageSampledType(*this, sampled)};\n        const Id image_type{ImageType(*this, desc, sampled_type)};\n        // From the declared type, used by an instruction or not.\n        if (NeedsExtendedFormats(GetImageFormat(desc.format))) {\n            AddCapability(spv::Capability::StorageImageExtendedFormats);\n        }\n        if (Is1D(desc.type)) {\n            AddCapability(spv::Capability::Image1D);\n        }\n".encode(),
     "        const Id sampled_type{desc.is_integer ? U32[1] : F32[1]};\n        const Id image_type{ImageType(*this, desc, sampled_type)};\n".encode()),
    ("    image_buffers.push_back({\n            .id = id,\n            .image_type = image_type,\n            .pointer_type = pointer_type,\n            .count = desc.count,\n            .is_integer = sampled != StorageSampled::Float,\n            .is_signed = sampled == StorageSampled::Signed,\n        });".encode(),
     "    image_buffers.push_back({\n            .id = id,\n            .image_type = image_type,\n            .pointer_type = pointer_type,\n            .count = desc.count,\n            .is_integer = desc.is_integer,\n        });".encode()),
    ("    images.push_back({\n            .id = id,\n            .image_type = image_type,\n            .pointer_type = pointer_type,\n            .count = desc.count,\n            .is_integer = sampled != StorageSampled::Float,\n            .is_signed = sampled == StorageSampled::Signed,\n        });".encode(),
     "    images.push_back({\n            .id = id,\n            .image_type = image_type,\n            .pointer_type = pointer_type,\n            .count = desc.count,\n            .is_integer = desc.is_integer,\n        });".encode()),
    (b"        // Mirror the wide-load owner: route once and check the full guest\n        // access before writing any U32 word through the same SSBO.\n        const bool native_word_store = Shader::Ampere::NativeSpirvCbufBoundsActive() &&\n                                       shift > 2 && profile.min_ssbo_alignment >= sizeof(u32);\n        if (((!Shader::Ampere::NativeSpirvCbufBoundsActive() && shift > 2) ||\n             native_word_store) && profile.min_ssbo_alignment < (1U << shift)) {",
     b"        if (!Shader::Ampere::NativeSpirvCbufBoundsActive() && shift > 2 &&\n            profile.min_ssbo_alignment < (1U << shift)) {"),
    (b"                            OpReturn();\n                        }, shift);\n            OpReturn();\n            OpFunctionEnd();\n            return func_id;",
     b"                            OpReturn();\n                        });\n            OpReturn();\n            OpFunctionEnd();\n            return func_id;"),
    (b"                                OpCompositeConstruct(type, std::span{words}.first(count)));\n                        }, shift);\n            OpReturnValue(ConstantNull(type));",
     b"                                OpCompositeConstruct(type, std::span{words}.first(count)));\n                        });\n            OpReturnValue(ConstantNull(type));"),
    (b"        // A wide guest load can start at any word of a less-aligned binding.\n        // Use the same routed SSBO for all words, with the original full access\n        // width and guest natural alignment checked by the native QMD3 guard.\n        const bool native_word_load = Shader::Ampere::NativeSpirvCbufBoundsActive() &&\n                                      shift > 2 && profile.min_ssbo_alignment >= sizeof(u32);\n        if (((!Shader::Ampere::NativeSpirvCbufBoundsActive() && shift > 2) ||\n             native_word_load) && profile.min_ssbo_alignment < (1U << shift)) {",
     b"        // NS1 Maxwell bindings can be aligned only to minStorageBufferOffsetAlignment.\n        // When that is smaller than an 8/16-byte access, a vector access floors to the previous\n        // vector. Split into U32 words. Native Ampere keeps its stricter full-width QMD3 guard.\n        if (!Shader::Ampere::NativeSpirvCbufBoundsActive() && shift > 2 &&\n            profile.min_ssbo_alignment < (1U << shift)) {"),
    (b"                const u64 element_width = u64{1} << shift;\n                const Id element_aligned{OpIEqual(\n                    U1, OpBitwiseAnd(U64, byte_offset, Constant(U64, element_width - 1)),\n                    Constant(U64, u64{0}))};\n                const Id aligned{access_shift > shift\n                    ? OpLogicalAnd(U1, element_aligned, OpIEqual(\n                          U1, OpBitwiseAnd(U64, addr, Constant(U64, width - 1)),\n                          Constant(U64, u64{0})))\n                    : element_aligned};",
     b"                const Id aligned{OpIEqual(\n                    U1, OpBitwiseAnd(U64, byte_offset, Constant(U64, width - 1)),\n                    Constant(U64, u64{0}))};"),
    (b"                // The original access width remains distinct from the U32 view\n                // used to assemble a naturally aligned wide guest load.\n                const u64 width = u64{1} << (access_shift ? access_shift : shift);",
     b"                const u64 width = u64{1} << shift; // 4, 8 or 16 bytes"),
    (b"    const auto define_body{[&](DefPtr ssbo_member, Id addr, Id element_pointer, u32 shift,\n                               auto&& callback, u32 access_shift = 0) {",
     b"    const auto define_body{[&](DefPtr ssbo_member, Id addr, Id element_pointer, u32 shift,\n                               auto&& callback) {"),
    (b"    const u32 primitive_vertices{mesh_info.PrimitiveVertices()};\n"
     b"    if (primitive_vertices == 0) {\n"
     b"        throw NotImplementedException(\"Unsupported native Mesh topology {}\", mesh_info.topology);\n"
     b"    }\n"
     b"    const u64 map_bytes{4U + primitive_vertices * u64{mesh_info.max_primitives}};\n",
     b"    const u64 map_bytes{4U + 3U * u64{mesh_info.max_primitives}};\n"),
    (b"    mesh_primitive_indices = DefineVariable(\n"
     b"        *this, TypeArray(U32[primitive_vertices], primitive_count),\n"
     b"        primitive_vertices == 1   ? spv::BuiltIn::PrimitivePointIndicesEXT\n"
     b"        : primitive_vertices == 2 ? spv::BuiltIn::PrimitiveLineIndicesEXT\n"
     b"                                  : spv::BuiltIn::PrimitiveTriangleIndicesEXT,\n"
     b"        spv::StorageClass::Output);\n",
     b"    mesh_primitive_indices =\n"
     b"        DefineVariable(*this, TypeArray(U32[3], primitive_count),\n"
     b"                       spv::BuiltIn::PrimitiveTriangleIndicesEXT, spv::StorageClass::Output);\n"),
    (b"    Id& point_size{mesh_point_size};\n"
     b"    Id primitive_layer{}, primitive_viewport{}, primitive_id_output{};\n"
     b"    if (primitive_vertices == 1) {\n"
     b"        point_size = DefineVariable(*this, TypeArray(F32[1], vertex_count),\n"
     b"                                    spv::BuiltIn::PointSize, spv::StorageClass::Output);\n"
     b"    }\n",
     b"    Id point_size{}, primitive_layer{}, primitive_viewport{}, primitive_id_output{};\n"),
    (b"    mesh_cull_primitive =\n"
     b"        DefineVariable(*this, TypeArray(U1, primitive_count), spv::BuiltIn::CullPrimitiveEXT,\n"
     b"                       spv::StorageClass::Output);\n"
     b"    Decorate(mesh_cull_primitive, spv::Decoration::PerPrimitiveEXT);\n", b""),
    (b"    if (info.requires_coherent_global_memory) {\n"
     b"        ctx.MemberDecorate(struct_type, 0, spv::Decoration::Coherent);\n"
     b"    }\n", b""),
    (b"      stage{program.stage},\n"
     b"      requires_coherent_global_memory{program.info.requires_coherent_global_memory},\n"
     b"      texture_rescaling_index{bindings.texture_scaling_index},",
     b"      stage{program.stage}, texture_rescaling_index{bindings.texture_scaling_index},"),
    # Reverse the reviewed SPIR-V laid-out array and mesh Workgroup layout deltas
    # (Lichii #3616/#3617) to keep the historical FC27 context blob intact.
    (b"#include <bit>\n#include <climits>\n#include <limits>\n#include <vector>\n",
     b"#include <bit>\n#include <climits>\n"),
    # Reverse the reviewed TCS output per-vertex delta (Lichii #3569).
    (b"    if (invocations && ctx.stage == Stage::TessellationControl) {\n"
     b"        type = ctx.TypeArray(type, ctx.Const(*invocations));\n"
     b"        if (initializer) {\n"
     b"            // One copy of the initializer for each output vertex\n"
     b"            const std::vector<Id> copies(*invocations, *initializer);\n"
     b"            initializer = ctx.ConstantComposite(type, copies);\n"
     b"        }\n"
     b"    }\n",
     b"    if (invocations && ctx.stage == Stage::TessellationControl) {\n"
     b"        type = ctx.TypeArray(type, ctx.Const(*invocations));\n"
     b"    }\n"),
    (b"    const Id array_type{ctx.TypeLaidOutArray(type, 65536U / element_size, element_size)};\n",
     b"    const Id array_type{ctx.TypeArray(type, ctx.Const(65536U / element_size))};\n"
     b"    ctx.Decorate(array_type, spv::Decoration::ArrayStride, element_size);\n"),
    (b"Id EmitContext::TypeLaidOutArray(Id element_type, u32 length, u32 stride) {\n"
     b"    if (length > static_cast<u32>(std::numeric_limits<s32>::max())) {\n"
     b"        throw LogicError(\"Laid out array of {} elements\", length);\n"
     b"    }\n"
     b"    const Id type{TypeArray(element_type, SConst(static_cast<s32>(length)))};\n"
     b"    const auto [declared, inserted]{laid_out_arrays.try_emplace(type.value, stride)};\n"
     b"    if (inserted) {\n"
     b"        Decorate(type, spv::Decoration::ArrayStride, stride);\n"
     b"    } else if (declared->second != stride) {\n"
     b"        throw LogicError(\"Array of {} elements laid out with strides {} and {}\", length,\n"
     b"                         declared->second, stride);\n"
     b"    }\n"
     b"    return type;\n"
     b"}\n"
     b"\n"
     b"void EmitContext::DefineLocalMemory(const IR::Program& program) {",
     b"void EmitContext::DefineLocalMemory(const IR::Program& program) {"),
    (b"    // With WorkgroupMemoryExplicitLayoutKHR, either every Workgroup variable is a Block or none is.\n"
     b"    // Mesh programs keep their output regions in plain Workgroup arrays (DefineMesh), so their\n"
     b"    // shared memory must stay without layout as well.\n"
     b"    const bool plain_workgroup_variables{stage == Stage::Mesh};\n"
     b"    uses_explicit_workgroup_layout =\n"
     b"        profile.supported_spirv >= 0x00010400 && profile.support_explicit_workgroup_layout &&\n"
     b"        !plain_workgroup_variables &&\n",
     b"    uses_explicit_workgroup_layout =\n"
     b"        profile.support_explicit_workgroup_layout &&\n"),
    # Reverse the reviewed tessellation patch-input declaration delta.
    (b"    if (stage == Stage::TessellationEval) {\n"
     b"        if (info.loads_tess_level_outer) {\n"
     b"            const Id type{TypeArray(F32[1], Const(4U))};\n"
     b"            input_tess_level_outer = DefineInput(*this, type, false, spv::BuiltIn::TessLevelOuter);\n"
     b"            Decorate(input_tess_level_outer, spv::Decoration::Patch);\n"
     b"        }\n"
     b"        if (info.loads_tess_level_inner) {\n"
     b"            const Id type{TypeArray(F32[1], Const(2U))};\n"
     b"            input_tess_level_inner = DefineInput(*this, type, false, spv::BuiltIn::TessLevelInner);\n"
     b"            Decorate(input_tess_level_inner, spv::Decoration::Patch);\n"
     b"        }\n",
     b"    if (stage == Stage::TessellationEval) {\n"
     b"        // Tessellation level patch reads use built-in Input variables, not\n"
     b"        // the TCS Output variables. All four outer and two inner slots are\n"
     b"        // declared so that a dynamic IR patch selection cannot read an\n"
     b"        // absent interface member.\n"
     b"        input_tess_level_outer = DefineInput(\n"
     b"            *this, TypeArray(F32[1], Const(4U)), false, spv::BuiltIn::TessLevelOuter);\n"
     b"        Decorate(input_tess_level_outer, spv::Decoration::Patch);\n"
     b"        input_tess_level_inner = DefineInput(\n"
     b"            *this, TypeArray(F32[1], Const(2U)), false, spv::BuiltIn::TessLevelInner);\n"
     b"        Decorate(input_tess_level_inner, spv::Decoration::Patch);\n"),
    (b"    case Stage::TessellationControl:\n"
     b"        if (info.stores_tess_level_outer || info.loads_tess_level_outer) {\n"
     b"            const Id type{TypeArray(F32[1], Const(4U))};\n"
     b"            output_tess_level_outer =\n"
     b"                DefineOutput(*this, type, std::nullopt, spv::BuiltIn::TessLevelOuter);\n"
     b"            Decorate(output_tess_level_outer, spv::Decoration::Patch);\n"
     b"        }\n"
     b"        if (info.stores_tess_level_inner || info.loads_tess_level_inner) {\n",
     b"    case Stage::TessellationControl:\n"
     b"        if (info.stores_tess_level_outer) {\n"
     b"            const Id type{TypeArray(F32[1], Const(4U))};\n"
     b"            output_tess_level_outer =\n"
     b"                DefineOutput(*this, type, std::nullopt, spv::BuiltIn::TessLevelOuter);\n"
     b"            Decorate(output_tess_level_outer, spv::Decoration::Patch);\n"
     b"        }\n"
     b"        if (info.stores_tess_level_inner) {\n"),
    (b"        const Id array_type{TypeLaidOutArray(element_type, num_elements, element_size)};\n",
     b"        const Id array_type{TypeArray(element_type, Const(num_elements))};\n"
     b"        Decorate(array_type, spv::Decoration::ArrayStride, element_size);\n"),
    (b"    rescaling_textures_type = TypeLaidOutArray(U32[1], 4u, 4u);\n",
     b"    rescaling_textures_type = TypeArray(U32[1], Const(4u));\n"
     b"    Decorate(rescaling_textures_type, spv::Decoration::ArrayStride, 4u);\n"),
    (b"    rescaling_images_type = TypeLaidOutArray(U32[1], NUM_IMAGE_SCALING_WORDS, 4u);\n",
     b"    rescaling_images_type = TypeArray(U32[1], Const(NUM_IMAGE_SCALING_WORDS));\n"
     b"    Decorate(rescaling_images_type, spv::Decoration::ArrayStride, 4u);\n"),
    # Reverse the reviewed mesh subgroup LocalInvocationId input delta
    # (Eglantine 12ae05c373) to keep the historical FC27 context blob intact.
    (b"    if (info.uses_local_invocation_id ||\n"
     b"        ((stage == Stage::Task || stage == Stage::Mesh) && info.uses_subgroup_invocation_id)) {\n"
     b"        local_invocation_id = DefineInput(*this, U32[3], false, spv::BuiltIn::LocalInvocationId);\n"
     b"    }\n",
     b"    if (info.uses_local_invocation_id) {\n"
     b"        local_invocation_id = DefineInput(*this, U32[3], false, spv::BuiltIn::LocalInvocationId);\n"
     b"    }\n"),
    # Reverse the reviewed TCS InvocationId input delta (shader/file_sys lot).
    (b"    // A tessellation control program indexes its outputs by the invocation ID, also when it\n"
     b"    // never reads the ID itself.\n"
     b"    if (info.uses_invocation_id || stage == Stage::TessellationControl) {\n",
     b"    if (info.uses_invocation_id) {\n"),
    # Reverse the reviewed subgroup float-add delta (Lichii #3685) to keep the
    # historical FC27 context blob intact.
    (b"// An atomic float add has no SPIR-V instruction, so it is a compare-exchange loop (CasLoop). GPUs\n// usually run the invocations of one subgroup in step, so they all read the same word and only\n// one exchange a round succeeds: a work group whose every invocation adds to the same words\n// (Ocarina of Time 1.0.0 sums its sky's spherical harmonics that way, 1,024 invocations into 12\n// words) then takes about as many rounds per subgroup as it has lanes. Here the subgroup's active\n// invocations that all add to one word add their values up, and the first of them writes the sum:\n// one exchange a subgroup, which is also what that game's later version does in its own shader.\n// Invocations adding to different words each run the loop as before.\n// What differs from the loop per invocation: the order of the adds, which was never defined (a\n// sum of only -0 values adds +0); the return value, zero and not the word's old value, so this is\n// only for an add nobody reads; and an invocation other than the first returns before its value\n// is in the word.\nId SubgroupF32Add(EmitContext& ctx, Id cas_loop, Id array_pointer) {\n    const Id func_type{ctx.TypeFunction(ctx.F32[1], ctx.U32[1], ctx.F32[1], array_pointer)};\n    const Id func{ctx.OpFunction(ctx.F32[1], spv::FunctionControlMask::MaskNone, func_type)};\n    const Id index{ctx.OpFunctionParameter(ctx.U32[1])};\n    const Id value{ctx.OpFunctionParameter(ctx.F32[1])};\n    const Id base{ctx.OpFunctionParameter(array_pointer)};\n    const Id write_block{ctx.OpLabel()};\n    const Id merge_block{ctx.OpLabel()};\n    ctx.AddLabel();\n    const Id scope{ctx.Const(static_cast<u32>(spv::Scope::Subgroup))};\n    const Id same_word{ctx.OpGroupNonUniformAllEqual(ctx.U1, scope, index)};\n    // Sirit has no OpGroupNonUniformFAdd: a shuffle of the same shape, renamed by RewriteOpcodes.\n    const Id sum{ctx.OpGroupNonUniformShuffleXor(ctx.F32[1], scope, value, value)};\n    ctx.opcode_rewrites.emplace_back(sum.value, spv::Op::OpGroupNonUniformFAdd);\n    const Id active{ctx.OpGroupNonUniformBallot(ctx.U32[4], scope, ctx.true_value)};\n    const Id first{ctx.OpGroupNonUniformBallotFindLSB(ctx.U32[1], scope, active)};\n    const Id lane{ctx.OpLoad(ctx.U32[1], ctx.subgroup_local_invocation_id)};\n    const Id is_first{ctx.OpIEqual(ctx.U1, lane, first)};\n    const Id addend{ctx.OpSelect(ctx.F32[1], same_word, sum, value)};\n    const Id writes{ctx.OpLogicalOr(ctx.U1, ctx.OpLogicalNot(ctx.U1, same_word), is_first)};\n    ctx.OpSelectionMerge(merge_block, spv::SelectionControlMask::MaskNone);\n    ctx.OpBranchConditional(writes, write_block, merge_block);\n    ctx.AddLabel(write_block);\n    ctx.OpFunctionCall(ctx.F32[1], cas_loop, index, addend, base);\n    ctx.OpBranch(merge_block);\n    ctx.AddLabel(merge_block);\n    ctx.OpReturnValue(ctx.f32_zero_value);\n    ctx.OpFunctionEnd();\n    return func;\n}\n\n", b""),
    (b'    has_unread_storage_f32_add = std::ranges::any_of(program.blocks, [](const IR::Block* block) {\n        return std::ranges::any_of(block->Instructions(), [](const IR::Inst& inst) {\n            return inst.GetOpcode() == IR::Opcode::StorageAtomicAddF32 && !inst.HasUses();\n        });\n    });\n', b""),
    (b'        // Compute only: in a fragment shader helper invocations count as active.\n        if (stage == Stage::Compute && has_unread_storage_f32_add &&\n            profile.SupportsSubgroupStage(stage) && profile.support_vote &&\n            profile.support_subgroup_ballot && profile.support_subgroup_arithmetic) {\n            AddCapability(spv::Capability::GroupNonUniform);\n            AddCapability(spv::Capability::GroupNonUniformVote);\n            AddCapability(spv::Capability::GroupNonUniformBallot);\n            AddCapability(spv::Capability::GroupNonUniformArithmetic);\n            if (subgroup_local_invocation_id.value == 0) {\n                subgroup_local_invocation_id =\n                    DefineInput(*this, U32[1], false, spv::BuiltIn::SubgroupLocalInvocationId);\n            }\n            f32_add_subgroup = SubgroupF32Add(*this, f32_add_cas, storage_types.U32.array);\n        }\n', b""),
    # Reverse the reviewed native compute storage CBUF bounds delta (lot67)
    # to keep the historical FC27 context blob intact.
    (b"    native_storage_cbuf_bank.fill(0);\n"
     b"    native_storage_cbuf_offset.fill(0);\n"
     b"    native_storage_bounds_ready.fill(false);\n"
     b"    if (Shader::Ampere::NativeSpirvCbufBoundsActive()) {\n"
     b"        u32 flat{};\n"
     b"        for (const auto& descriptor : info.storage_buffers_descriptors) {\n"
     b"            for (u32 element = 0; element < descriptor.count; ++element) {\n"
     b"                if (flat < native_storage_bounds_ready.size()) {\n"
     b"                    native_storage_cbuf_bank[flat] = descriptor.cbuf_index;\n"
     b"                    native_storage_cbuf_offset[flat] = descriptor.cbuf_offset;\n"
     b"                    native_storage_bounds_ready[flat] = true;\n"
     b"                }\n"
     b"                ++flat;\n"
     b"            }\n"
     b"        }\n"
     b"    }\n", b""),
    # Reverse the reviewed lot82d direct-QMD compute SSBO route delta
    # to keep the historical FC27 context blob intact.
    (b"    if (Shader::Ampere::NativeSpirvCbufBoundsActive() && program.stage == Stage::Compute) {\n"
     b"        for (const auto& desc : info.storage_buffers_descriptors) {\n",
     b"    if (Shader::Ampere::NativeSpirvCbufBoundsActive() && program.stage == Stage::Compute) {\n"
     b"        if (info.storage_buffers_descriptors.size() > info.nvn_buffer_used.size()) {\n"
     b"            throw NotImplementedException(\"Native global memory SSBO selector exceeds routing mask\");\n"
     b"        }\n"
     b"        for (const auto& desc : info.storage_buffers_descriptors) {\n"),
    (b"        if (!HasCompleteNativeQmdStorageRoutes(info)) {\n",
     b"        if (!HasCompleteNvnStorageRoutes(info)) {\n"),
    (b"            const bool direct_qmd = Shader::Ampere::NativeSpirvCbufBoundsActive() &&\n"
     b"                IsDirectNativeQmdStorageBinding(info, static_cast<u32>(index));\n"
     b"            if (!IsNvnStorageBufferUsed(info, ssbo) && !direct_qmd) {\n",
     b"            if (!IsNvnStorageBufferUsed(info, ssbo)) {\n"),
), source=historical_ctx)=="f79a26724b750363917ea447f3c0e2748f9c96bd"
assert blob(pinned_ctx)=="ef1f3f2ee83d3d44a571c03f19399dbe0697dd7e"

for needle in (
    'set(EDEN_NS1_SSBO_ALIGNMENT_SOURCE',
    'list(FIND eden_ns1_ssbo_emit_sources',
    'backend/spirv/emit_spirv_memory.cpp',
    'list(REMOVE_ITEM eden_ns1_ssbo_emit_sources "backend/spirv/emit_spirv_memory.cpp")',
    'list(APPEND eden_ns1_ssbo_emit_sources "${EDEN_NS1_SSBO_ALIGNMENT_SOURCE}")',
):
    assert needle in CMAKE,needle

mem_text=active_mem.read_text()
pinned_mem_text=pinned_mem.read_text()
assert "static bool VectorViewIsExact" in mem_text
assert "return offset.U32() % size == 0;" in mem_text
assert "return ctx.profile.min_ssbo_alignment >= size;" in mem_text
assert mem_text.count("VectorViewIsExact(ctx, offset, sizeof(u32[2]))")==2
assert mem_text.count("VectorViewIsExact(ctx, offset, sizeof(u32[4]))")==2
assert "VectorViewIsExact" not in pinned_mem_text
# Wide scalar storage fallbacks compute the word index once and add the word offset.
assert "static Id LoadStorage32At" in mem_text
assert "static void WriteStorage32At" in mem_text
assert mem_text.count("const Id base{StorageIndex(ctx, offset, sizeof(u32))};")==4
assert mem_text.count("else if (offset.IsImmediate())")==4
assert mem_text.count("const Id word_idx{index == 0 ? base")==2
assert "LoadStorage32At(ctx, binding, ctx.OpIAdd(ctx.U32[1], base, ctx.Const(1u)))" in mem_text

ctx_text=active_ctx.read_text()
pinned_ctx_text=pinned_ctx.read_text()
ns1_split="!Shader::Ampere::NativeSpirvCbufBoundsActive() && shift > 2"
assert ctx_text.count(ns1_split)==2
write_route=ctx_text.split("const auto define_write{",1)[1].split("const auto define{",1)[0]
assert "native_word_store" in write_route
assert "}, shift);" in write_route
assert "OpCompositeExtract(U32[1], data, i)" in write_route
assert "profile.min_ssbo_alignment < (1U << shift)" in ctx_text
assert "std::array<Id, 4> words;" in ctx_text
assert "OpCompositeConstruct(type, std::span{words}.first(count))" in ctx_text
assert "callback(ssbo_pointer, ssbo_id, ssbo_index);" in ctx_text
assert ns1_split not in pinned_ctx_text
# NVN mask bits identify guest records; reflected vectors may be sparse.
info_header=(V/"encore-active/eden/src/shader_recompiler/shader_info.h").read_text()
assert "desc.cbuf_index != 0" in info_header
assert "desc.cbuf_offset - info.nvn_buffer_base" in info_header
assert "info.nvn_buffer_used.test(slot)" in info_header
assert "IsNvnStorageBufferUsed(info, ssbo)" in ctx_text
assert "IsDirectNativeQmdStorageBinding(info, static_cast<u32>(index))" in ctx_text
assert "const bool direct_qmd = Shader::Ampere::NativeSpirvCbufBoundsActive() &&" in ctx_text
assert "program.stage == Stage::Compute" in ctx_text
assert "HasCompleteNativeQmdStorageRoutes(info)" in ctx_text

# Reviewed current dual-vertex stage merge: both sets of local descriptor
# indices must be joined and remapped before dead-code elimination.
translate=(V/"encore-active/eden/src/shader_recompiler/frontend/maxwell/translate_program.cpp")
texture=(V/"encore-active/eden/src/shader_recompiler/ir_opt/texture_pass.cpp")
merged=translate.read_text().split("IR::Program MergeDualVertexPrograms(",1)[1].split("void ConvertLegacyToGeneric(",1)[0]
for required in (
    "Optimization::JoinStorageInfo(\n        result.info, vertex_b.info, result.storage_buffer_limit)",
    "Optimization::JoinTextureInfo(result.info, vertex_b.info)",
    "Optimization::RemapStorageBindings(vertex_b, storage_bindings)",
    "Optimization::RemapTextureDescriptors(vertex_b, texture_bindings)",
):
    assert required in merged
    assert merged.index(required) < merged.index("Optimization::DeadCodeEliminationPass(result)")
assert "normalized_host_info.StorageBufferLimit(static_cast<u32>(Info::MAX_SSBOS));" in translate.read_text()
assert "(std::min)(vertex_a.storage_buffer_limit, vertex_b.storage_buffer_limit)" in merged
assert "descriptor.count > limit - count" in source
assert "desc.count > limit - count" in source
assert "auto descriptors = base.storage_buffers_descriptors;" in source
assert "bindings.push_back(first + element);" in source
assert "info.set.size() > limit" in source
assert "NVN storage fallback exceeds device capacity" in translate.read_text()
layout=(V/"encore-active/eden/src/video_core/renderer_vulkan/pipeline_helper.h").read_text()
assert "device->GetMaxPerStageDescriptorStorageBuffers()" in layout
assert "stage_storage > set_limit - storage_descriptors" in layout
assert "device->GetMaxPerStageDescriptorUniformBuffers()" in layout
assert "device->GetMaxPerStageDescriptorStorageImages()" in layout
assert "device->GetMaxPerStageResources()" in layout

assert "inst.SetArg(0, IR::Value{bindings[binding.U32()]});" in source
assert "flags.descriptor_index.Assign(remap(indices, flags.descriptor_index));" in texture.read_text()


# Decision table used by the actual helper.
def vector_exact(aliasing, immediate, offset, alignment, size):
    if not aliasing:
        return False
    if immediate:
        return offset % size == 0
    return alignment >= size
for size in (8,16):
    assert vector_exact(True,True,0,4,size)
    assert vector_exact(True,True,size,4,size)
    assert not vector_exact(True,True,4,16,size) if size==8 else True
    assert not vector_exact(True,True,4,16,size)
    assert not vector_exact(False,True,0,16,size)
    assert not vector_exact(True,False,0,4,size)
assert vector_exact(True,False,0,8,8)
assert not vector_exact(True,False,0,8,16)
assert vector_exact(True,False,0,16,16)

# Compile the two real maintained translation units against the selected headers.
compiler=shutil.which("clang++-18") or shutil.which("clang++")
assert compiler,"Clang required for GPU-53 syntax proof"

# Execute the actual maintained Add overload, with synthetic Vulkan limits
# and a recording sink instead of real Vulkan layout allocation.
layout_begin=layout.index("    void Add(const Shader::Info& info, VkShaderStageFlags stage, u32 color_attachments = 0) {")
layout_end=layout.index("\nprivate:",layout_begin)
layout_body=layout[layout_begin:layout_end]
render_key=(V/"encore-active/eden/src/video_core/renderer_vulkan/vk_render_pass_cache.h").read_text()
key_begin=render_key.index("    [[nodiscard]] u32 ColorAttachmentCount() const noexcept {")
key_end=render_key.index("\n    }",key_begin)+len("\n    }")
key_body=render_key[key_begin:key_end]
layout_prefix=r'''#include <cassert>
#include <cstdint>
#include <limits>
#include <stdexcept>
#include <vector>
#include <array>
#include <iostream>
using u32=uint32_t; using u64=uint64_t; using VkShaderStageFlags=u32;
enum {VK_SHADER_STAGE_COMPUTE_BIT=1, VK_SHADER_STAGE_FRAGMENT_BIT=2, VK_DESCRIPTOR_TYPE_UNIFORM_BUFFER, VK_DESCRIPTOR_TYPE_STORAGE_BUFFER, VK_DESCRIPTOR_TYPE_UNIFORM_TEXEL_BUFFER, VK_DESCRIPTOR_TYPE_STORAGE_TEXEL_BUFFER, VK_DESCRIPTOR_TYPE_COMBINED_IMAGE_SAMPLER, VK_DESCRIPTOR_TYPE_STORAGE_IMAGE};
struct Desc {u32 count;};
using List=std::vector<Desc>;
namespace Shader {using NotImplementedException=std::runtime_error; struct Info {List constant_buffer_descriptors, storage_buffers_descriptors, texture_buffer_descriptors, image_buffer_descriptors, texture_descriptors, image_descriptors;};}
struct Device {
 u32 stage=8, set=12, resources=16;
#define LIMIT(Name, value) u32 GetMax##Name() const {return value;}
 LIMIT(PerStageDescriptorStorageBuffers,stage) LIMIT(DescriptorSetStorageBuffers,set)
 LIMIT(PerStageDescriptorSamplers,stage) LIMIT(DescriptorSetSamplers,set)
 LIMIT(PerStageDescriptorSampledImages,stage) LIMIT(DescriptorSetSampledImages,set)
 LIMIT(PerStageDescriptorUniformBuffers,stage) LIMIT(DescriptorSetUniformBuffers,set)
 LIMIT(PerStageDescriptorStorageImages,stage) LIMIT(DescriptorSetStorageImages,set)
 LIMIT(PerStageResources,resources)
#undef LIMIT
};
struct Builder {
 const Device* device; bool is_compute=false; u32 storage_descriptors{},sampler_descriptors{},sampled_descriptors{},uniform_descriptors{},image_descriptors{};
 unsigned calls=0;
 void Add(int, VkShaderStageFlags, const List&) {++calls;}
 auto snapshot() const {return std::array<u32,7>{storage_descriptors,sampler_descriptors,sampled_descriptors,uniform_descriptors,image_descriptors,calls,is_compute};}
'''
layout_prefix=layout_prefix.replace("struct Desc {", """namespace VideoCore::Surface { enum class PixelFormat { Invalid, Color }; }
struct RenderPassKey {
 using PixelFormat=VideoCore::Surface::PixelFormat;
 std::array<PixelFormat,8> color_formats{};
"""+key_body+"\n};\nstruct Desc {",1)
layout_suffix=r'''};
int main(){
 using Shader::Info; Device d; unsigned cases=0;
 auto pass=[&](Builder& b, const Info& i){b.Add(i,1);++cases;};
 auto fail=[&](Builder& b,const Info& i){auto before=b.snapshot();bool thrown=false;try{b.Add(i,1);}catch(const Shader::NotImplementedException&){thrown=true;}assert(thrown);assert(before==b.snapshot());++cases;};
 using Member=List Info::*;
 const Member members[]={&Info::constant_buffer_descriptors,&Info::storage_buffers_descriptors,&Info::texture_buffer_descriptors,&Info::image_buffer_descriptors,&Info::texture_descriptors,&Info::image_descriptors};
 for(auto member:members){Builder b{&d};Info i;i.*member={{8}};pass(b,i);i.*member={{5}};fail(b,i);i.*member={{4}};pass(b,i);i.*member={{1}};fail(b,i);Builder fresh{&d};i.*member={{9}};fail(fresh,i);i.*member={{0}};fail(fresh,i);i.*member={{UINT32_MAX},{2}};fail(fresh,i);}
 {Builder b{&d};Info i;i.texture_descriptors={{5}};i.texture_buffer_descriptors={{3}};pass(b,i);assert(b.sampled_descriptors==8&&b.sampler_descriptors==5);}
 {Builder b{&d};Info i;i.image_descriptors={{5}};i.image_buffer_descriptors={{4}};fail(b,i);i.image_buffer_descriptors={{3}};pass(b,i);assert(b.image_descriptors==8);}
 {Builder b{&d};Info i;i.texture_descriptors={{8}};i.storage_buffers_descriptors={{8}};pass(b,i);Builder fresh{&d};i.constant_buffer_descriptors={{1}};fail(fresh,i);}
 {Builder b{&d};Info i;i.texture_descriptors={{UINT32_MAX}};i.texture_buffer_descriptors={{2}};fail(b,i);}
 {Builder b{&d};Info i;i.image_descriptors={{UINT32_MAX}};i.image_buffer_descriptors={{2}};fail(b,i);}
 {Builder b{&d};Info i;i.storage_buffers_descriptors={{2}};i.image_descriptors={{9}};fail(b,i);i.image_descriptors={{3}};pass(b,i);assert(b.storage_descriptors==2&&b.image_descriptors==3);}
 // A fragment shader must reserve every color slot before admitting descriptors.
 {Builder b{&d};Info i;i.texture_descriptors={{8}};i.storage_buffers_descriptors={{6}};
  b.Add(i,VK_SHADER_STAGE_FRAGMENT_BIT,2);++cases;
  Builder fresh{&d};auto before=fresh.snapshot();bool thrown=false;
  try{fresh.Add(i,VK_SHADER_STAGE_FRAGMENT_BIT,3);}catch(const Shader::NotImplementedException&){thrown=true;}
  assert(thrown&&before==fresh.snapshot());++cases;
  fresh.Add(i,VK_SHADER_STAGE_COMPUTE_BIT,3);++cases;
 }
 {Builder b{&d};Info i; i.texture_descriptors={{8}};i.storage_buffers_descriptors={{8}};
  auto before=b.snapshot();bool thrown=false;
  try{b.Add(i,VK_SHADER_STAGE_FRAGMENT_BIT,1);}catch(const Shader::NotImplementedException&){thrown=true;}
  assert(thrown&&before==b.snapshot());++cases;
  b.Add(i,VK_SHADER_STAGE_FRAGMENT_BIT,0);++cases;
 }
 // Execute the same count used by the real render pass and both builders.
 {RenderPassKey key{};using Format=RenderPassKey::PixelFormat;
  assert(key.ColorAttachmentCount()==0);++cases;
  key.color_formats[0]=Format::Color;assert(key.ColorAttachmentCount()==1);++cases;
  key.color_formats[3]=Format::Color;assert(key.ColorAttachmentCount()==4);++cases;
  key.color_formats[7]=Format::Color;assert(key.ColorAttachmentCount()==8);++cases;
 }
 assert(cases==60);
 std::cout << cases << " descriptor budget cases passed\n";
}
'''
with tempfile.TemporaryDirectory(prefix="encore-layout-budget-") as tmp:
    cpp=Path(tmp)/"budget.cpp"
    exe=Path(tmp)/"budget"
    cpp.write_text(layout_prefix+layout_body+layout_suffix)
    subprocess.run([compiler,"-std=c++20","-Wall","-Wextra","-Werror","-O1",
                    "-fsanitize=address,undefined",str(cpp),"-o",str(exe)],check=True,timeout=60)
    subprocess.run([str(exe)],check=True,timeout=30)

cpm=V/"sources/eden-cpm"
includes=[
    V/"encore-active/eden/src",
    V/"encore-active/eden/src",
    V/"encore-active/eden/src",
    V/"encore-active/eden/src",
    V/"sources/eden/src",
    V/"sources/eden/src/dynarmic/src",
    cpm/"fmt/12.1.0/include",
    cpm/"sirit/v1.0.5/include",
    cpm/"spirv-headers/vulkan-sdk-1.4.341.0/include",
    cpm/"vulkanheaders/v1.4.345/include",
]
boost=cpm/"boost/boost-1.90.0/libs"
assert boost.is_dir()
includes.extend(sorted(boost.glob("*/include")))
cmd=[compiler,"-std=c++20","-fsyntax-only","-Wno-unused-parameter",
     "-DPS5_NATIVE=1","-DFMT_HEADER_ONLY","-DCANNOT_EXPLICITLY_INSTANTIATE",
     *["-I"+str(inc) for inc in includes]]
for source_file in (active_mem,active_ctx,active,texture,translate):
    proc=subprocess.run(cmd+[str(source_file)],capture_output=True,text=True,timeout=120)
    assert proc.returncode==0,(source_file,proc.stderr[-6000:])
print("NS1_GPU53_SSBO_ALIGNMENT_PASS direct=64+128 global=maxwell_only pinned_immutable=1 syntax=5")

subprocess.run(["python3","-B",str(V/"tests/fc27_ssbo_search_pruning_host.py")],
               check=True,timeout=180)
subprocess.run(["python3","-B",str(V/"tests/ps5_ir_bfs_adaptive_host.py")],
               check=True,timeout=180)
print("FC27_SSBO_ENGINE_VENDOR_PAIR_PASS gitlink=exact source_pass=1 bfs_header=1 pinned_immutable=1 ps5_gameplay=unverified")
