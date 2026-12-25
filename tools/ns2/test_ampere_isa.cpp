// SPDX-License-Identifier: GPL-3.0-or-later
// Synthetic SM70+/Ampere instruction and native-to-Maxwell address-map tests.
// This does not claim SM86 shader execution or RADV compatibility.
#include <array>
#include <cassert>
#include <cstdint>
#include <string_view>
#include <vector>
#include "shader_recompiler/frontend/ampere/instruction.h"
#include "shader_recompiler/frontend/ampere/classify.h"
#include "shader_recompiler/frontend/ampere/ampere_isa_table.h"
#include "shader_recompiler/frontend/ampere/probe.h"
#include "shader_recompiler/frontend/ampere/program_address_map.h"
#include "shader_recompiler/frontend/ampere/native_graphics_stage_policy.h"

using namespace Shader::Ampere;
static_assert(sizeof(Instruction)==16);
static_assert(Classify(0x947).kind==OpKind::Bra);
static_assert(Classify(0x94d).kind==OpKind::Exit);
static_assert(Classify(0x950).kind==OpKind::Ret);
static_assert(Classify(0x918).kind==OpKind::Nop);
static_assert(Classify(0x210).pure);




int main() {
    assert(RelativeOffset48(Instruction{{0,0,0,0}})==0);
    assert(RelativeOffset30(Instruction{{0,0,0,0}})==0);
    assert(RelativeOffset48(Instruction{{0,0,0x20000,0}})<0);
    assert(ISA_ROW_COUNT==629);
    const auto* add=FindOpcodeRow(0x210);
    assert(add && std::string_view(add->name)=="IAdd3/IAdd3X");
    assert(FindOpcodeRow(0x1210)==add); // Explicit 12-bit opcode mask
    assert(FindOpcodeRow(0xfff)==nullptr);
    Instruction zero{{0,0,0,0}};
    assert(FirstUnreviewedBit(zero,*add)==-1);
    Instruction unknown{{0,0,0,1}};
    assert(FirstUnreviewedBit(unknown,*add)==96);
    assert(zero.Bits(0,12)==0);
    Instruction cross{{0xffffffff,0xffffffff,0,0}};
    assert(cross.Bits(29,8)==0xff);
    assert(cross.Bits(63,2)==1);

    std::vector<std::uint64_t> code(100,0);
    assert(!HasNativeAddressMap(code));
    assert(!NativeProgramAddress(code,0));
    std::array<std::uint32_t,3> offsets{0,1,2};
    AppendNativeAddressMap(code,offsets);
    assert(HasNativeAddressMap(code));
    assert(NativeProgramAddress(code,0)==std::optional<std::uint32_t>{0x50});
    assert(NativeProgramAddress(code,16)==std::optional<std::uint32_t>{0x58});
    assert(NativeProgramAddress(code,32)==std::optional<std::uint32_t>{0x68});
    assert(!NativeProgramAddress(code,1)); // Ampere instructions align to 16 bytes
    assert(!NativeProgramAddress(code,48)); // count=3
    // SYNC -> barrier must not be reached by an illegal computed branch.
    code[0x50/8]=0xf0f800000007000fULL;
    code[0x58/8]=0xef98000000070100ULL;
    assert(!NativeProgramAddress(code,16));
    // Table validation (BuildMaxwellShaderImage) checks only that the map
    // entry resolves; the barrier rejection stays only for computed branches.
    assert(NativeProgramAddress(code,16,false)==std::optional<std::uint32_t>{0x58});
    code[code.size()-2]=65537;
    assert(!NativeProgramAddress(code,0));
    code[code.size()-2]=3;
    code.back()=0;
    assert(!NativeProgramAddress(code,0));
    // P2.4: VertexB is required, and paired tessellation and Geometry
    // enter only through the linked Vulkan graphics pipeline.
    // Standalone stages must never fabricate tessellation interfaces.
    for (u32 mask : {0x02U, 0x03U, 0x22U, 0x23U,
                     0x12U, 0x13U, 0x32U, 0x33U,
                     0x0eU, 0x0fU, 0x1eU, 0x2eU, 0x3fU})
        assert(NativeGraphicsStageMaskSupported(mask));
    for (u32 mask : {0x00U, 0x01U, 0x04U, 0x06U, 0x08U, 0x10U,
                     0x20U, 0x21U, 0x24U, 0x26U, 0x40U, 0xffU})
        assert(!NativeGraphicsStageMaskSupported(mask));

    // NVC597 SET_MESH_CONTROL selects a distinct ABI. A solo Mesh is
    // installed in VertexB; a Task in VertexB is paired with Mesh in
    // TessControl (bit 2), NOT TessEval (bit 3).
    for (u32 mask : {0x02U, 0x06U, 0x12U, 0x16U,
                     0x22U, 0x26U, 0x32U, 0x36U})
        assert(NativeMeshGraphicsStageMaskSupported(mask, true));
    for (u32 mask : {0x00U, 0x01U, 0x03U, 0x08U, 0x0aU,
                     0x0eU, 0x20U, 0x3aU, 0x40U, 0xffU})
        assert(!NativeMeshGraphicsStageMaskSupported(mask, true));
    assert(NativeMeshGraphicsStageMaskSupported(0x0eU, false));
    assert(NativeMeshTaskPresent(0x06U, true));
    assert(!NativeMeshTaskPresent(0x02U, true));
    assert(!NativeMeshTaskPresent(0x06U, false));
    const auto task = static_cast<Shader::Stage>(
        static_cast<u32>(Shader::Stage::VertexA) + 1U);
    const auto mesh = static_cast<Shader::Stage>(
        static_cast<u32>(Shader::Stage::VertexA) + 2U);
    // Stage identity alone cannot give a Mesh CBUF bank: solo Mesh and
    // Task+Mesh use different physical register slots.
    assert(NativeGraphicsCbufBank(mesh) == ~u32{0});
    assert(NativeMeshSlotCbufBank(task, true) == 0U);
    assert(NativeMeshSlotCbufBank(task, false) == ~u32{0});
    assert(NativeMeshSlotCbufBank(mesh, true) == 1U);
    assert(NativeMeshSlotCbufBank(mesh, false) == 0U);
}
