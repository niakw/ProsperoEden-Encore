// SPDX-License-Identifier: GPL-3.0-or-later
// Native Ampere physical attribute lowering, from the production ISA bridge.
#include <array>
#include <cassert>
#include <cstdio>
#include <cstdlib>
#include <cstdint>
#include "shader_recompiler/frontend/ampere/lower_to_maxwell.h"
#include "shader_recompiler/frontend/ampere/lower_bridge.h"
#include "shader_recompiler/frontend/ampere/probe.h"
#include "shader_recompiler/frontend/ampere/register_pressure.h"

using namespace Shader::Ampere;
constexpr Instruction Exit{{0x0000794dU, 0, 0x03800000U, 0x000fea00U}};

static void Require(bool good, const char* message) {
    if (!good) {
        std::fprintf(stderr, "P0_AMPERE_PHYSICAL_ATTRIBUTE_FAIL %s\n", message);
        std::exit(1);
    }
}
static Instruction Al2p(u32 dest, u32 index, u32 offset) {
    return Instruction{{(7U << 12) | 0x920U | (dest << 16) | (index << 24),
                        offset << 8, 0, 0x000fe200U}};
}
static Instruction Ald(u32 dest, u32 index, u32 addr, u32 count, bool physical) {
    return Instruction{{(7U << 12) | 0x321U | (dest << 16) | (index << 24),
                        255U | (addr << 8),
                        ((count - 1) << 10) | (physical ? 1U << 13 : 0U),
                        0x000fe200U}};
}
static Instruction Ast(u32 index, u32 addr, u32 value, u32 count, bool physical) {
    return Instruction{{(7U << 12) | 0x322U | (255U << 16) | (index << 24),
                        value | (addr << 8),
                        255U | ((count - 1) << 10) | (physical ? 1U << 13 : 0U),
                        0x000fe200U}};
}
static std::array<u8, 2 * sizeof(Instruction)> Encode(const Instruction& insn) {
    std::array<u8, 2 * sizeof(Instruction)> bytes{};
    const std::array code{insn, Exit};
    for (u32 i = 0; i < code.size(); ++i)
        for (u32 word = 0; word < 4; ++word)
            for (u32 byte = 0; byte < 4; ++byte)
                bytes[i * sizeof(Instruction) + word * 4 + byte] =
                    static_cast<u8>(code[i].words[word] >> (byte * 8));
    return bytes;
}
static LowerBridgeResult Bridged(const Instruction& insn) {
    const auto bytes = Encode(insn);
    return LowerReviewedToMaxwell(bytes);
}
static u64 ActualWord(const Instruction& insn) {
    const auto out = Bridged(insn);
    Require(out.Ready(), "valid instruction rejected by ISA/Maxwell bridge");
    Require(out.source_instruction_offsets.size() == 2, "missing source offsets");
    const auto i = out.source_instruction_offsets[0];
    Require(i < out.maxwell_instructions.size(), "invalid translated word index");
    return out.maxwell_instructions[i];
}
int main() {
    // AL2P R16, R7, 0xbc: physical address, not the register's contents.
    const auto addr = Al2p(16, 7, 0xbc);
    const auto* row = FindOpcodeRow(0x920);
    Require(row && FirstUnreviewedBit(addr, *row) < 0, "NAK AL2P row");
    Require(Classify(0x920).pure, "AL2P must remain a pure register operation");
    const u64 expected = 0xefa0000000070000ULL | 16ULL |
                         (7ULL << 8) | (0xbcULL << 20);
    Require(ActualWord(addr) == expected, "AL2P register + offset semantics");
    auto negative = addr;
    negative.words[1] |= 1U; // unsupported modifier in source-B
    Require(!Bridged(negative).Ready(), "AL2P rejected non-physical source mode");
    negative = addr;
    negative.words[2] = 1U << 10;
    Require(!Bridged(negative).Ready(), "AL2P rejected extra mode bit");

    const auto ald = Ald(4, 16, 0, 4, true);
    const auto ast = Ast(16, 0, 8, 4, true);
    Require(((ActualWord(ald) >> 8) & 255U) == 16 &&
            ((ActualWord(ald) >> 47) & 3U) == 3,
            "physical ALD address register and width");
    Require(((ActualWord(ast) >> 8) & 255U) == 16 &&
            ((ActualWord(ast) >> 47) & 3U) == 3,
            "physical AST address register and width");
    // Sequence preserves AL2P before its physical consumers.
    const std::array sequence{addr, ald, ast, Exit};
    const auto lowered = LowerToMaxwell(sequence);
    Require(static_cast<bool>(lowered) &&
            lowered.source_instruction_offsets.size() == sequence.size(),
            "combined AL2P/ALD/AST program");
    Require(lowered.source_instruction_offsets[0] <
            lowered.source_instruction_offsets[1] &&
            lowered.source_instruction_offsets[1] <
            lowered.source_instruction_offsets[2],
            "physical attribute read/write order");

    negative = ald;
    negative.words[2] &= ~(1U << 13);
    Require(!Bridged(negative).Ready(), "nonphysical indexed ALD rejected");
    negative = ast;
    negative.words[2] &= ~(1U << 13);
    Require(!Bridged(negative).Ready(), "nonphysical indexed AST rejected");
    negative = ald;
    negative.words[1] |= 4U << 8;
    Require(!Bridged(negative).Ready(), "physical ALD forbids second displacement");
    negative = ast;
    negative.words[1] |= 4U << 8;
    Require(!Bridged(negative).Ready(), "physical AST forbids second displacement");
    negative = ast;
    negative.words[0] = (negative.words[0] & ~(255U << 16)) | (1U << 16);
    Require(!Bridged(negative).Ready(), "reserved AST destination rejected");
    negative = ast;
    negative.words[1] = 255U; // multiple RZ vector stores would wrap into R0
    Require(!Bridged(negative).Ready(), "physical RZ vector must not wrap");
    negative = ald;
    negative.words[0] = (negative.words[0] & ~(255U << 24)) | (255U << 24);
    Require(!Bridged(negative).Ready(), "physical address register must be real");

    // Legacy direct indexed-free ALD/AST remain valid.
    const auto legacy_ald=Ald(4,255,0x80,1,false);
    const auto legacy_ast=Ast(255,0x80,8,1,false);
    Require(Bridged(legacy_ald).Ready(), "legacy direct ALD preserved");
    Require(Bridged(legacy_ast).Ready(), "legacy direct AST preserved");
    Require(PrepareRegisterPressure(Al2p(244,7,0x20), 240).valid,
            "AL2P shadow-register owner");
    std::puts("P0_AMPERE_PHYSICAL_ATTRIBUTE_PASS real_probe=1 real_maxwell_lowerer=1"
              " physical_ald_ast=1 invalid_modes_refused=1 legacy_direct=1");
}
