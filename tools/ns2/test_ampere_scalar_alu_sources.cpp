// SPDX-License-Identifier: GPL-3.0-or-later
// P2.4: actual Ampere -> Maxwell lowering, without a game or fake renderer.
#include <array>
#include <cassert>
#include <cstdio>
#include <cstdlib>
#include "shader_recompiler/frontend/ampere/lower_to_maxwell.h"
#include "shader_recompiler/frontend/ampere/probe.h"
#include "shader_recompiler/frontend/ampere/lower_bridge.h"

using namespace Shader::Ampere;
constexpr Instruction Exit{{0x0000794dU, 0, 0x03800000U, 0x000fea00U}};

static Instruction Frnd(u32 op, u32 dest, u32 src, u32 bank = 0) {
    return Instruction{{(7U << 12) | op | (dest << 16),
                        op == 0xb07 ? (src << 6) | (bank << 22) : src,
                        (2U << 11) | (2U << 20), 0x000fe200U}};
}
static Instruction UniformSel(u32 opcode, u32 dest, u32 source_a, u32 source_b) {
    // The 0xc07 variant encodes a uniform source B (UR0..UR62 or UR63=RZ).
    return Instruction{{(7U << 12) | opcode | (dest << 16) | (source_a << 24),
                        source_b, 7U << 23, 0x000fe200U}};
}
static LoweredProgram Lower(const Instruction& inst) {
    const std::array code{inst, Exit};
    return LowerToMaxwell(code);
}
static bool Reviewed(const Instruction& inst) {
    const auto* row = FindOpcodeRow(inst.Bits(0,12));
    return row && FirstUnreviewedBit(inst,*row) < 0;
}
static std::array<u8, 2 * sizeof(Instruction)> Encode(const Instruction& inst) {
    std::array<u8, 2 * sizeof(Instruction)> bytes{};
    const std::array code{inst, Exit};
    for (u32 i = 0; i < code.size(); ++i)
        for (u32 word = 0; word < 4; ++word)
            for (u32 byte = 0; byte < 4; ++byte)
                bytes[i * sizeof(Instruction) + word * 4 + byte] =
                    static_cast<u8>(code[i].words[word] >> (byte * 8));
    return bytes;
}
static LowerBridgeResult Bridge(const Instruction& inst) {
    const auto bytes=Encode(inst);
    return LowerReviewedToMaxwell(bytes);
}
static void Require(bool pass, const char* why) {
    if (!pass) {
        std::fprintf(stderr,"NS2 native FRND CBUF FAIL: %s\n", why);
        std::exit(1);
    }
}
int main() {
    // Lichii NX2_NOTES row 93: an unconditional R2UR publishes the
    // broadcast lane's value rather than choosing an old uniform handle
    // by P6. Run the real reviewed Ampere translator and renderer bridge.
    for (const u32 pred : {7U, 1U}) {
        const Instruction r2ur{{(pred << 12) | 0x3c2U | (5U << 16) | (21U << 24),
                                 0U, 0x000e0000U, 0x000fe200U}};
        Require(Reviewed(r2ur), "R2UR reviewed ISA encoding");
        const auto lowered = Lower(r2ur);
        Require(bool(lowered), lowered.error.data());
        const auto bridged = Bridge(r2ur);
        Require(bridged.Ready(), bridged.reason.data());
        constexpr u32 target=221; // guest UR5 in protected Maxwell R221
        const u64 direct = 0x5c98000000070000ULL | target |
                           (15ULL << 39) | (251ULL << 20);
        const u64 fallback = 0x5ca0000000070000ULL | target | (251ULL << 8) |
                             (u64{target} << 20) | (6ULL << 39);
        bool has_direct{},has_fallback{};
        for(const u64 word:lowered.instructions) {
            has_direct |= word==direct;
            has_fallback |= word==fallback;
        }
        Require(pred==7 ? has_direct && !has_fallback
                        : has_fallback && !has_direct,
                "R2UR unpredicated direct value vs predicated old-value fallback");
        Require(bridged.maxwell_instructions == lowered.instructions,
                "R2UR renderer bridge must retain the exact reviewed lowering");
    }
    const Instruction invalid_r2ur{{(7U << 12) | 0x3c2U | (63U << 16),
                                    0U, 0x000e0000U, 0x000fe200U}};
    Require(!Lower(invalid_r2ur), "R2UR must reject an invalid URZ destination");
    for (const auto& [bank, offset] : std::array<std::pair<u32,u32>, 3>{
            {{0,4},{7,508},{17,65532}}}) {
        const auto inst=Frnd(0xb07,5,offset,bank);
        Require(Reviewed(inst), "CBUF source must be admitted by actual ISA field table");
        const auto lowered=Lower(inst);
        Require(bool(lowered), lowered.error.data());
        Require(lowered.source_instruction_offsets.size()==2, "two input offsets");
        const u64 word=lowered.instructions[lowered.source_instruction_offsets[0]];
        Require((word >> 56)==0x4c, "Maxwell FRND CBUF opcode");
        Require((word & 255)==5, "destination register retained");
        Require(((word>>20)&0x3fff)==offset/4, "constant byte offset converted to words");
        Require(((word>>34)&0x1f)==bank, "constant buffer bank retained");
        const auto reviewed=Bridge(inst);
        Require(reviewed.Ready(), reviewed.reason.data());
        Require(reviewed.preflight.recognized==2 &&
                reviewed.consumed_native_bytes==2*sizeof(Instruction) &&
                reviewed.maxwell_instructions[reviewed.source_instruction_offsets[0]]==word,
                "renderer bridge accepts the reviewed CBUF semantics, no private lowerer path");
    }
    const auto register_form=Frnd(0x307,5,22);
    Require(Reviewed(register_form), "GPR source still accepted by ISA table");
    const auto original=Lower(register_form);
    Require(bool(original), original.error.data());
    const u64 gpr_word=original.instructions[original.source_instruction_offsets[0]];
    Require((gpr_word>>56)==0x5c, "native register FRND unchanged");
    Require(((gpr_word>>20)&255)==22, "native register source unchanged");
    Require(Bridge(register_form).Ready(), "normal FRND remains accepted in the full bridge");

    // Exact fragment instruction rejected in real Ring Racers attempt 3.
    const Instruction ring_i2f{{0x00037b06U,0x00800100U,0x00201400U,0x000e4200U}};
    const auto ring_out=Bridge(ring_i2f);
    Require(Reviewed(ring_i2f) && ring_out.Ready(), "Ring Racers I2F.S32 CBUF lowers");
    Require(ring_out.maxwell_instructions[ring_out.source_instruction_offsets[0]] ==
            (0x4cb8000000000000ULL | (7ULL<<16) | (2ULL<<34) | (1ULL<<20) | 0x2a03ULL),
            "Ring Racers retains c[2][4], signed F32 destination R3");
    for (const u32 round : {0U,1U,2U,3U}) {
        for (const u32 sign : {0U,1U}) {
            for (const auto& [bank,offset] : std::array<std::pair<u32,u32>,4>{{
                 {0,0},{7,508},{17,65532},{31,252}}}) {
                const Instruction inst{{0x00032b06U,(bank<<22)|(offset<<6),
                    0x00201000U|(sign<<10)|(round<<14),0x000e4200U}};
                const auto out=Bridge(inst);
                Require(out.Ready(),out.reason.data());
                const u64 word=out.maxwell_instructions[out.source_instruction_offsets[0]];
                const u32 expected_bank=bank>=24?17:bank;
                const u32 expected_offset=offset+(bank>=24?(bank-24)*256:0);
                Require((word>>51)==0x997U && (word&255)==3 &&
                        ((word>>16)&15)==2 && ((word>>8)&3)==2 && ((word>>10)&3)==2 &&
                        ((word>>13)&1)==sign && ((word>>39)&3)==round &&
                        ((word>>34)&31)==expected_bank && ((word>>20)&0x3fff)==expected_offset/4,
                        "I2F32 CBUF preserves sign, rounding, predicate, root remap");
            }
        }
    }
    for (const u32 bits : {0x00800040U,18U<<22,(31U<<22)|(256U<<6),0x00800100U|(1U<<28),0x00800101U}) {
        auto inst=ring_i2f;
        inst.words[1]=bits;
        Require(!Bridge(inst).Ready(),"I2F32 rejects unaligned, out-of-range or modified CBUF");
    }
    auto invalid_ring=ring_i2f;
    invalid_ring.words[2]=0x00301400U;
    Require(!Bridge(invalid_ring).Ready(),"I2F32 refuses wide integer mode on narrow opcode");

    // nxnative 622f58fe: movie upscaler uses I2F.F32.U64.RP c[1][0].
    // Exercise the real reviewed bridge, all four rounding modes, both signs,
    // and exact source encoding. Numerical IR/SPIR-V execution is separate.
    for (const u32 round : {0U, 1U, 2U, 3U}) {
        for (const u32 sign : {0U, 1U}) {
            for (const auto& [op, bits, expected] :
                 std::array<std::array<u32,3>,5>{{
                     {{0x312U, 4U, 4U}},
                     {{0xb12U, 1U << 22, 0U}},
                     {{0xb12U, (0xfff8U << 6) | (17U << 22), 0x3ffeU}},
                     {{0xd12U, 4U, 220U}},
                     {{0xd12U, 18U, 202U}}
                 }}) {
                const Instruction inst{{(7U<<12)|op|(6U<<16),bits,
                    0x00301000U|(sign<<10)|(round<<14),0x000e3000U}};
                Require(Reviewed(inst), "I2F64 encoding in actual ISA table");
                const auto out=Bridge(inst);
                Require(out.Ready(),out.reason.data());
                const u64 word=out.maxwell_instructions[out.source_instruction_offsets[0]];
                Require((word>>51)==(op==0xb12U?0x997U:0xb97U) &&
                        (word&255)==6 && ((word>>8)&3)==2 && ((word>>10)&3)==3 &&
                        ((word>>13)&1)==sign && ((word>>39)&3)==round &&
                        ((word>>20)&(op==0xb12U?0x3fffU:255U))==expected,
                        "I2F64 retains signedness, pair, rounding, and F32 destination");
                if(op==0xb12U)
                    Require(((word>>34)&31)==((bits>>22)&31),"I2F64 CBUF binding retained");
            }
        }
    }
    const Instruction game_i2f{{0x00067b12U,0x00400000U,0x00309000U,0x000e3000U}};
    const auto game_i2f_out=Bridge(game_i2f);
    Require(game_i2f_out.Ready() &&
            game_i2f_out.maxwell_instructions[game_i2f_out.source_instruction_offsets[0]] ==
                (0x4cb8000000000000ULL | (7ULL<<16) | (1ULL<<34) | (2ULL<<39) | 0xe06ULL),
            "observed movie-upscaler I2F.F32.U64.RP exact CBUF lowering");
    auto invalid_i2f=game_i2f;
    invalid_i2f.words[1]|=4U<<6;
    Require(!Bridge(invalid_i2f).Ready(),"I2F64 refuses unaligned CBUF pair");
    invalid_i2f=game_i2f;
    invalid_i2f.words[1]=18U<<22;
    Require(!Bridge(invalid_i2f).Ready(),"I2F64 refuses invalid CBUF bank");
    invalid_i2f=game_i2f;
    invalid_i2f.words[0]=(invalid_i2f.words[0]&~0xfffU)|0x912U;
    Require(!Bridge(invalid_i2f).Ready(),"I2F64 refuses unknown immediate semantics");
    invalid_i2f=game_i2f;
    invalid_i2f.words[0]=(invalid_i2f.words[0]&~0xfffU)|0xd12U;
    invalid_i2f.words[1]=63U;
    Require(!Bridge(invalid_i2f).Ready(),"I2F64 refuses a uniform pair crossing URZ");
    invalid_i2f.words[1]=3U;
    Require(!Bridge(invalid_i2f).Ready(),"I2F64 refuses unaligned UR pair");
    invalid_i2f.words[1]=4U;
    invalid_i2f.words[0]=(invalid_i2f.words[0]&~0x00ff0000U)|(220U<<16);
    Require(!Bridge(invalid_i2f).Ready(),"I2F64 protects both uniform words from a GPR alias");

    // The canonical F2F.F16.F32 conversion shares the original Maxwell
    // F2F opcode for GPR, 32-bit literal, direct CBUF, and uniform source.
    for (const u32 bits : {0U,0x3f800000U,0xbf800000U,0x7fc00001U}) {
        const Instruction inst{{(7U<<12)|0x904U|(5U<<16),bits,
                                0x00200800U,0x000fe200U}};
        Require(Reviewed(inst),"F2F immediate ISA recognized");
        const auto out=Bridge(inst);
        Require(out.Ready(),out.reason.data());
        bool materialized=false,converted=false;
        for (const u64 word:out.maxwell_instructions) {
            if ((word>>56)==0x01 && (word&255)==251 &&
                ((word>>20)&0xffffffffULL)==bits) materialized=true;
            if ((word>>56)==0x5c && (word&255)==5 &&
                ((word>>20)&255)==251 && ((word>>8)&3)==1 &&
                ((word>>10)&3)==2 && ((word>>45)&1)==0 &&
                ((word>>49)&1)==0) converted=true;
        }
        Require(materialized && converted,"F2F immediate preserves IEEE-754 word and emits Maxwell F16 conversion");
    }
    for (const auto& [bank,offset] :
         std::array<std::pair<u32,u32>,2>{{{0,4},{17,508}}}) {
        const Instruction inst{{(7U<<12)|0xb04U|(5U<<16),
                           (offset<<6)|(bank<<22),0x00200800U,0x000fe200U}};
        Require(Reviewed(inst),"F2F CBUF admitted by actual ISA table");
        const auto out=Bridge(inst);
        Require(out.Ready(),out.reason.data());
        const u64 word=out.maxwell_instructions[out.source_instruction_offsets[0]];
        Require((word>>56)==0x4c && (word&255)==5 &&
                ((word>>20)&0x3fff)==offset/4 && ((word>>34)&31)==bank &&
                ((word>>8)&3)==1 && ((word>>10)&3)==2,
                "F2F directly converts an exact bound CBUF F32 word");
    }
    for (const auto& [reg,expected] :
         std::array<std::pair<u32,u32>,3>{{{2,218},{17,201},{63,255}}}) {
        const Instruction inst{{(7U<<12)|0xd04U|(5U<<16),reg,
                                0x08200800U,0x000fe200U}};
        Require(Reviewed(inst),"F2F uniform admitted by actual ISA table");
        const auto out=Bridge(inst);
        Require(out.Ready(),out.reason.data());
        const u64 word=out.maxwell_instructions[out.source_instruction_offsets[0]];
        Require((word>>56)==0x5c && (word&255)==5 &&
                ((word>>20)&255)==expected,
                "F2F uses protected uniform register source");
    }
    // Exact NCES fragment instruction from TestBench 47451457904-9,
    // plus register, predicate, and rejection controls. The real bridge
    // must emit a numeric F16 -> F32 conversion, not a MOV of packed bits.
    const Instruction captured_f2f{{0x00027304U, 0x00000002U,
                                    0x00101000U, 0x000e0200U}};
    Require(Reviewed(captured_f2f), "captured F2F.F32.F16 ISA recognized");
    for (const u32 pred : {0U, 3U, 7U, 8U, 11U}) {
        for (const u32 source : {0U, 2U, 17U, 127U, 255U}) {
            Instruction inst = captured_f2f;
            inst.words[0] = (5U << 16) | (pred << 12) | 0x304U;
            inst.words[1] = source;
            const auto out = Bridge(inst);
            Require(out.Ready(), out.reason.data());
            const u64 word = out.maxwell_instructions[out.source_instruction_offsets[0]];
            Require((word >> 52) == 0x5ca && (word & 255) == 5 &&
                    ((word >> 16) & 15) == pred &&
                    ((word >> 20) & 255) == source &&
                    ((word >> 8) & 3) == 2 && ((word >> 10) & 3) == 1 &&
                    ((word >> 41) & 1) == 0,
                    "canonical F2F widening preserves GPR, predicate and low-half conversion");
        }
    }
    const auto exact_widen = Bridge(captured_f2f);
    Require(exact_widen.Ready() &&
            exact_widen.maxwell_instructions[exact_widen.source_instruction_offsets[0]] ==
                0x5ca8000000270602ULL,
            "exact observed F2F lowers to Maxwell F32.F16 R2,R2");
    auto unsupported_widen = captured_f2f;
    unsupported_widen.words[2] |= 1U << 16; // native FTZ not admitted
    Require(!Bridge(unsupported_widen).Ready(), "unqualified widening FTZ refused");
    unsupported_widen = captured_f2f;
    unsupported_widen.words[0] = (unsupported_widen.words[0] & ~0xfffU) | 0x904U;
    Require(!Bridge(unsupported_widen).Ready(), "unqualified widening immediate refused");
    const Instruction invalid_f2f{{(7U<<12)|0xb04U|(5U<<16),
                           (3U<<6)|(7U<<22),0x00200800U,0x000fe200U}};
    Require(!Bridge(invalid_f2f).Ready(),"F2F refuses unaligned CBUF bytes");
    const Instruction invalid_f2f_ur{{(7U<<12)|0xd04U|(5U<<16),
                                     64U,0x08200800U,0x000fe200U}};
    Require(!Bridge(invalid_f2f_ur).Ready(),"F2F rejects invalid uniform register");
    // F2I.F32.S32 accepts the 32-bit immediate form 0x905. Preserve the
    // floating input bits including sign and NaN, then reuse the existing
    // signed/unsigned conversion path with the same rounding and FTZ bits.
    for (u32 bits : {0U, 0x3f800000U, 0xbf800000U, 0x7fc00001U}) {
        const Instruction inst{{(7U<<12)|0x905U|(5U<<16),bits,
                                0x00203100U,0x000fe200U}};
        Require(Reviewed(inst),"F2I immediate accepted by actual Ampere ISA table");
        const auto out=Bridge(inst);
        Require(out.Ready(),out.reason.data());
        bool materialized=false,converted=false;
        for (const u64 word : out.maxwell_instructions) {
            if ((word>>56)==0x01 && (word&255)==252 &&
                ((word>>20)&0xffffffffULL)==bits) materialized=true;
            if ((word>>56)==0x5c && (word&255)==5 &&
                ((word>>20)&255)==252 && ((word>>12)&1)==1)
                converted=true;
        }
        Require(materialized && converted,"F2I retains full literal and uses actual signed Maxwell conversion");
    }
    Instruction bad_f2i{{(7U<<12)|0x905U|(5U<<16),0x3f800000U,
                          0x00203101U,0x000fe200U}};
    Require(!Bridge(bad_f2i).Ready(),"F2I immediate unreviewed rounding format is rejected");
    // Review the complete FRND source family through the real rendering
    // bridge. A negative or NaN bit-pattern must remain the exact literal
    // (not be interpreted as its sign/abs modifier bits).
    for (const u32 bits : {0U, 0x3f800000U, 0xbf800000U, 0x7fc00001U}) {
        const Instruction inst{{(7U<<12)|0x907U|(5U<<16),bits,
                                (2U<<11)|(2U<<20),0x000fe200U}};
        Require(Reviewed(inst),"FRND immediate passes native ISA field review");
        const auto out=Bridge(inst);
        Require(out.Ready(),out.reason.data());
        bool materialized=false, rounded=false;
        for (const u64 word : out.maxwell_instructions) {
            if ((word>>56)==0x01 && (word&255)==251 &&
                ((word>>20)&0xffffffffULL)==bits) materialized=true;
            if ((word>>56)==0x5c && (word&255)==5 &&
                ((word>>20)&255)==251 && ((word>>45)&1)==0 &&
                ((word>>49)&1)==0) rounded=true;
        }
        Require(materialized && rounded,"FRND full IEEE-754 literal reaches native round opcode");
    }
    for (const auto& [source,expected] :
         std::array<std::pair<u32,u32>,3>{{{3,219},{18,202},{63,255}}}) {
        const Instruction uniform_frnd{{(7U<<12)|0xd07U|(5U<<16),source,
                          (2U<<11)|(2U<<20)|0x08000000U,0x000fe200U}};
        Require(Reviewed(uniform_frnd),"FRND uniform passes actual ISA review");
        const auto out=Bridge(uniform_frnd);
        Require(out.Ready(),out.reason.data());
        const u64 word=out.maxwell_instructions[out.source_instruction_offsets[0]];
        Require((word>>56)==0x5c && ((word>>20)&255)==expected &&
                (word&255)==5,"FRND uses protected native uniform register source");
    }
    Instruction bad_frnd_uniform{{(7U<<12)|0xd07U|(5U<<16),64U,
                       (2U<<11)|(2U<<20)|0x08000000U,0x000fe200U}};
    Require(!Bridge(bad_frnd_uniform).Ready(),"FRND refuses out-of-table uniform source");
    bad_frnd_uniform.words[0]=(7U<<12)|0xd07U|(220U<<16);
    bad_frnd_uniform.words[1]=4;
    Require(!Bridge(bad_frnd_uniform).Ready(),"FRND uniform register bank cannot alias output");
    // Native NVN2 root tables 24..31 are intentionally concatenated into
    // Maxwell constant bank 17. Exercise the last table and its exact upper
    // direct-read boundary so this fixture follows the shipping lowerer.
    const auto root_frnd=Frnd(0xb07,5,252,31);
    Require(Reviewed(root_frnd), "FRND root-table CBUF passes actual ISA review");
    const auto root_lowered=Lower(root_frnd);
    Require(bool(root_lowered), root_lowered.error.data());
    const u64 root_word=root_lowered.instructions[root_lowered.source_instruction_offsets[0]];
    Require((root_word>>56)==0x4c && (root_word&255)==5,
            "FRND root-table CBUF keeps constant-source opcode and destination");
    Require(((root_word>>20)&0x3fff)==511 && ((root_word>>34)&0x1f)==17,
            "native bank 31 offset 252 maps to Maxwell bank 17 word 511");
    Require(Bridge(root_frnd).Ready(),
            "renderer bridge accepts reviewed NVN2 root-table FRND semantics");

    for (const auto invalid : {Frnd(0xb07,5,1,7),   // unaligned byte offset
                              Frnd(0xb07,5,4,18),  // neither a legacy nor root-table bank
                              Frnd(0xb07,5,256,31)}) { // direct read escapes 256-byte root table
        Require(!Lower(invalid), "invalid CBUF rejected, not reinterpreted as a GPR");
        Require(Bridge(invalid).status==LowerBridgeStatus::UnsupportedSemantics,
                "bridge rejects invalid CBUF with explicit unsupported semantics");
    }
    auto bad_round=Frnd(0xb07,5,4,7);
    bad_round.words[2] ^= 1U << 11;
    Require(!Lower(bad_round), "unreviewed floating mode still refused");
    Require(!Bridge(bad_round).Ready(), "real bridge rejects invalid FRND mode");
    // P2.4: SEL's uniform-B form (0xc07) is decoded by the same scalar
    // ALU owner as register SEL (0x207), not a shader-wide replacement.
    for (const auto& [ureg, expected_gpr] :
         std::array<std::pair<u32,u32>, 3>{{{4,220},{17,201},{63,255}}}) {
        const auto select=UniformSel(0xc07,5,6,ureg);
        Require(Reviewed(select), "uniform SEL must pass the original ISA table");
        const auto bridge=Bridge(select);
        Require(bridge.Ready(), bridge.reason.data());
        const u64 word=bridge.maxwell_instructions[bridge.source_instruction_offsets[0]];
        Require((word>>56)==0x5c && (word&255)==5,
                "Maxwell SEL reused, destination retained");
        Require(((word>>8)&255)==6, "SEL direct source A preserved");
        Require(((word>>20)&255)==expected_gpr,
                "SEL uniform-B operand mapped to the protected register bank");
    }
    const auto bad_ureg=UniformSel(0xc07,5,6,64);
    Require(!Bridge(bad_ureg).Ready(), "out-of-table uniform source must fail closed");
    const auto alias=UniformSel(0xc07,220,6,4);
    Require(!Bridge(alias).Ready(), "uniform bank cannot alias a high output GPR");
    const auto reg_sel=UniformSel(0x207,5,6,8);
    Require(Bridge(reg_sel).Ready(), "normal scalar SEL remains functional");
    // Uniform FSET (0xc0a) uses the same actual bank owner as uniform SEL,
    // but must keep its own float-comparison opcode, operation and predicate.
    for (const auto& [ureg, expected_gpr] :
         std::array<std::pair<u32,u32>,3>{{{4,220},{17,201},{63,255}}}) {
        const auto compare=UniformSel(0xc0a,5,6,ureg);
        Require(Reviewed(compare), "uniform FSET fields admitted by reviewed ISA");
        const auto bridge=Bridge(compare);
        Require(bridge.Ready(), bridge.reason.data());
        const u64 word=bridge.maxwell_instructions[bridge.source_instruction_offsets[0]];
        Require((word>>56)==0x58 && (word&255)==5,
                "uniform FSET uses Maxwell floating comparison, destination preserved");
        Require(((word>>8)&255)==6, "FSET direct source A preserved");
        Require(((word>>20)&255)==expected_gpr,
                "FSET uniform B mapped into the protected UR register bank");
    }
    Require(!Bridge(UniformSel(0xc0a,5,6,64)).Ready(),
            "invalid FSET uniform register cannot compile");
    Require(!Bridge(UniformSel(0xc0a,220,6,4)).Ready(),
            "FSET uniform bank must not overwrite high destination");
    auto bad_mode=UniformSel(0xc0a,5,6,4);
    bad_mode.words[2] |= 3U << 10; // invalid floating operation selection
    Require(!Bridge(bad_mode).Ready(), "unreviewed FSET operation refused");
    Require(Bridge(UniformSel(0x20a,5,6,8)).Ready(),
            "ordinary FSET regression guard");
    // Immediate MUFU 0x908 is decoded as operand(1) using the same
    // floating-point operation path as the register and uniform variants.
    // Prove the emitted Maxwell instruction uses a materialized source,
    // rather than treating the 32-bit immediate as an uninitialized GPR.
    const auto immediate_mufu=[](u32 bits, u32 operation=2) {
        return Instruction{{(7U << 12) | 0x908 | (5U << 16), bits,
                            operation << 10, 0x000fe200U}};
    };
    const auto mufu=immediate_mufu(0x3f800000U);
    Require(Reviewed(mufu), "immediate MUFU admitted by native ISA table");
    const auto lowered_mufu=Bridge(mufu);
    Require(lowered_mufu.Ready(), lowered_mufu.reason.data());
    bool has_mufu=false;
    for (const u64 word:lowered_mufu.maxwell_instructions) {
        if ((word>>52)==0x508) {
            Require(((word>>8)&255)==251, "immediate MUFU must use materialized operand R251");
            Require(((word>>20)&255)==2, "MUFU operation selector must survive lowering");
            has_mufu=true;
        }
    }
    Require(has_mufu && lowered_mufu.maxwell_instructions.size()>=3,
            "immediate materialization followed by real Maxwell MUFU");
    const auto other_mufu=Bridge(immediate_mufu(0x40000000U));
    Require(other_mufu.Ready() &&
            other_mufu.maxwell_instructions!=lowered_mufu.maxwell_instructions,
            "MUFU immediate bytes must affect the generated Maxwell program");
    auto bad_mufu=immediate_mufu(0x3f800000U);
    bad_mufu.words[0]|=3U<<24; // illegal source A for immediate form
    Require(!Bridge(bad_mufu).Ready(), "MUFU immediate source A must be empty");
    bad_mufu=immediate_mufu(0x3f800000U);
    bad_mufu.words[2]|=1U<<16; // unknown modifier, forbidden by ISA/mode
    Require(!Bridge(bad_mufu).Ready(), "MUFU immediate modifier rejected");
    bad_mufu=immediate_mufu(0x3f800000U,7); // unsupported hardware function mode
    Require(!Bridge(bad_mufu).Ready(), "MUFU unsupported operation rejected");
    // UPOPC: read a uniform GPR and write the uniform destination, using
    // the real front end, actual ISA masks and Maxwell opcode bits.
    const auto uniform_popc=[](u32 dest, u32 src, bool invert=false) {
        return Instruction{{(7U << 12) | 0x2bf | (dest << 16),
                            src | (invert ? 0x80000000U : 0U),
                            0x08000000U, 0x000fe200U}};
    };
    for (const auto& [rd,ra,dst_gpr,src_gpr] :
         std::array<std::array<u32,4>,4>{{{{5,4,221,220}},{{17,18,201,202}},
                                           {{62,63,182,255}},{{8,16,224,200}}}}) {
        const auto insn=uniform_popc(rd,ra);
        Require(Reviewed(insn), "uniform POPC must pass reviewed ISA masks");
        const auto bridge=Bridge(insn);
        Require(bridge.Ready(), bridge.reason.data());
        const u64 word=bridge.maxwell_instructions[bridge.source_instruction_offsets[0]];
        Require((word & 0xff000000000f0000ULL) ==
                (0x5c08000000070000ULL & 0xff000000000f0000ULL),
                "uniform POPC maps to genuine Maxwell population count");
        Require((word & 255)==dst_gpr && ((word>>20)&255)==src_gpr,
                "uniform POPC source and destination use the reserved UR bank");
    }
    const auto inverted=Bridge(uniform_popc(5,4,true));
    Require(inverted.Ready() &&
            ((inverted.maxwell_instructions[inverted.source_instruction_offsets[0]]>>40)&1U)==1,
            "uniform POPC inversion bit preserved");
    Require(!Bridge(uniform_popc(63,4)).Ready(), "UR63 cannot be written");
    Require(!Bridge(uniform_popc(5,64)).Ready(), "out-of-table uniform source rejected");
    auto predicated_popc=uniform_popc(5,4);
    predicated_popc.words[0]=(predicated_popc.words[0]&~0xf000U)|(1U<<12);
    Require(!Bridge(predicated_popc).Ready(), "unrepresentable UPOPC predication rejected");
    auto reserved_popc=uniform_popc(5,4);
    reserved_popc.words[1]|=1U<<30;
    Require(!Bridge(reserved_popc).Ready(), "unreviewed UPOPC source mode rejected");
    // UIMAD 0x4a4 has an immediate addend in word[1]. The two
    // multiplicands and destination live in the UR bank; a 32-bit literal
    // must never be interpreted as an uninitialised Maxwell register.
    const auto uniform_imad=[](u32 dst,u32 a,u32 b,u32 literal,u32 pred=7) {
        return Instruction{{(pred << 12) | 0x4a4 | (dst << 16) | (a << 24),
                            literal, 0x078e0000U | b, 0x000fe200U}};
    };
    for (const auto& [dst,a,b,expected_dst,expected_a,expected_b] :
         std::array<std::array<u32,6>,3>{{{{5,4,8,221,220,224}},
                                           {{18,17,62,202,201,182}},
                                           {{6,63,16,222,255,200}}}}) {
        const auto op=uniform_imad(dst,a,b,0x12345678U);
        Require(Reviewed(op), "uniform IMAD immediate accepted by reviewed ISA");
        const auto result=Bridge(op);
        Require(result.Ready(),result.reason.data());
        const auto& words=result.maxwell_instructions;
        bool found_product=false, found_destination=false;
        for (const u64 word:words) {
            if ((word>>56)==0x5b && ((word>>8)&255)==expected_a &&
                ((word>>20)&255)==expected_b) found_product=true;
            if ((word>>56)==0x5c && (word&255)==expected_dst)
                found_destination=true;
        }
        Require(found_product && found_destination,
                "UIMAD immediate keeps both uniform multiplicands and output");
        const auto distinct=Bridge(uniform_imad(dst,a,b,0x87654321U));
        Require(distinct.Ready() && distinct.maxwell_instructions!=words,
                "native IMAD 32-bit immediate changes actual Maxwell program");
    }
    Require(!Bridge(uniform_imad(5,4,64,0x12345678U)).Ready(),
            "out-of-range uniform multiplier rejected");
    Require(!Bridge(uniform_imad(5,64,8,0x12345678U)).Ready(),
            "out-of-range uniform multiplicand rejected");
    Require(!Bridge(uniform_imad(5,4,8,0x12345678U,1)).Ready(),
            "unverified UIMAD uniform predication refused");
    auto bad_uimad=uniform_imad(5,4,8,0x12345678U);
    bad_uimad.words[2]^=1U<<24;
    Require(!Bridge(bad_uimad).Ready(),"non-reviewed UIMAD mode rejected");
    // IABS immediates preserve the complete 32-bit signed magnitude input;
    // notably INT32_MIN is not folded with host abs (which would overflow).
    for (const u32 literal : {0U,1U,0x7fffffffU,0x80000000U,0xffffffffU}) {
        const Instruction abs_imm{{(7U<<12)|0x813U|(5U<<16),literal,0,0x000fe200U}};
        Require(Reviewed(abs_imm),"IABS 32-bit immediate accepted by actual ISA table");
        const auto out=Bridge(abs_imm);
        Require(out.Ready(),out.reason.data());
        bool found_literal=false,found_abs=false;
        for (const u64 word : out.maxwell_instructions) {
            if ((word>>56)==0x01 && (word&255)==251 &&
                ((word>>20)&0xffffffffULL)==literal) found_literal=true;
            if ((word&0xfff0000000000000ULL)==0x5ce0000000000000ULL &&
                (word&255)==5 && ((word>>20)&255)==251)
                found_abs=true;
        }
        Require(found_literal && found_abs,"IABS sends full signed immediate to genuine Maxwell absolute opcode");
    }
    Instruction invalid_abs{{(7U<<12)|0x813U|(5U<<16),0x80000000U,1,0x000fe200U}};
    Require(!Bridge(invalid_abs).Ready(),"IABS literal unknown mode fails before Maxwell emission");
    // FLO shares one Maxwell leading-bit implementation, now also for
    // literal and CBUF inputs. The sign bit of a literal is not an invert flag.
    for (const u32 op : {0x300U,0x900U,0xb00U,0xd00U}) {
        const u32 raw = op==0x300 ? 13U :
                        op==0x900 ? 0x8000ffffU :
                        op==0xb00 ? ((508U<<6)|(7U<<22)) : 17U;
        const Instruction flo{{(7U<<12)|op|(5U<<16),raw,
                               0x000e0000U | (op==0xd00?0x08000000U:0U),
                               0x000fe200U}};
        Require(Reviewed(flo),"FLO source form must be accepted by actual ISA");
        const auto out=Bridge(flo);
        Require(out.Ready(),out.reason.data());
        const u32 expected=op==0x300?13U:op==0xd00?201U:251U;
        bool found=false;
        for(const u64 word:out.maxwell_instructions)
            if((word&0xffff000000000000ULL)==0x5c30000000000000ULL &&
                (word&255)==5 && ((word>>20)&255)==expected &&
                ((word>>40)&1)==0) found=true;
        Require(found,"FLO emits actual Maxwell leading-bit instruction");
        if (op==0x900) {
            bool has_imm=false;
            for(const u64 word:out.maxwell_instructions)
                if((word>>56)==0x01 && (word&255)==251 &&
                   ((word>>20)&0xffffffffULL)==0x8000ffffULL) has_imm=true;
            Require(has_imm,"FLO immediate sign bit remains source data");
        }
    }
    const auto bad_flo=[](u32 offset,u32 bank){
        return Instruction{{(7U<<12)|0xb00U|(5U<<16),
                            (offset<<6)|(bank<<22),0x000e0000U,0x000fe200U}};
    };
    Require(!Bridge(bad_flo(3,7)).Ready(),"FLO CBUF refuses unaligned data");
    Require(!Bridge(bad_flo(4,18)).Ready(),"FLO CBUF refuses disabled bank");
    // P2.4: native bit reversal and population count from GPR, 32-bit
    // literal, CBUF (byte addressed) and uniform register. These modes
    // share real Maxwell ALU opcodes, not per-game shader replacements.
    const auto unary=[](u32 op,u32 dst,u32 source,u32 bank=0) {
        const bool constant=op==0xb01 || op==0xb09;
        const bool uniform=op==0xd01 || op==0xd09;
        return Instruction{{(7U<<12)|op|(dst<<16),
            constant ? ((source<<6)|(bank<<22)) : source,
            uniform ? 0x08000000U : 0U,0x000fe200U}};
    };
    const auto find_word=[](const LowerBridgeResult& out,u64 mask,u64 match) {
        for(const u64 word:out.maxwell_instructions)
            if((word&mask)==match)return word;
        return u64{};
    };
    constexpr u64 high_opcode_mask=0xffff000000000000ULL;
    for (const auto& [op,src,expected] :
        std::array<std::array<u32,3>,4>{{{{0x301,13,13}},{{0x901,0x81234567U,251}},
                                          {{0xb01,508,251}},{{0xd01,17,201}}}}) {
        const auto inst=unary(op,5,src,op==0xb01?7U:0U);
        Require(Reviewed(inst),"BREV GPR/immediate/CBUF/UR recognized by real ISA table");
        const auto out=Bridge(inst);
        Require(out.Ready(),out.reason.data());
        const u64 rev=find_word(out,high_opcode_mask,0x3828000000000000ULL);
        Require(rev && (rev&255)==5 && ((rev>>8)&255)==expected,
                "BREV emits original Maxwell bit-reverse and matching source GPR");
        if(op==0x901) {
            const u64 imm=find_word(out,0xff00000000000000ULL,0x0100000000000000ULL);
            Require(imm && ((imm>>20)&0xffffffffULL)==0x81234567ULL,
                    "BREV full 32-bit literal preserved with high bit");
        }
        if(op==0xb01) {
            const u64 ldc=find_word(out,0xffff000000000000ULL,0x4c98000000000000ULL);
            Require(ldc && ((ldc>>20)&0x3fff)==508/4 && ((ldc>>34)&31)==7,
                    "BREV CBUF reads exact source word from bank and offset");
        }
    }
    for(const auto op:{0x309U,0x909U,0xb09U,0xd09U}) {
        const auto inst=unary(op,5,op==0x309 ? 13U :
                             op==0x909 ? 0x80000001U :
                             op==0xb09 ? 65532U : 17U,
                             op==0xb09?17U:0U);
        Require(Reviewed(inst),"POPC GPR/literal/CBUF/UR recognized by real ISA table");
        const auto out=Bridge(inst);
        Require(out.Ready(),out.reason.data());
        const u64 word=find_word(out,0xffff000000000000ULL,0x5c08000000000000ULL);
        const u32 expected=op==0x309?13U:op==0xd09?201U:251U;
        Require(word && (word&255)==5 && ((word>>20)&255)==expected,
                "POPC emits native Maxwell population count with correct source");
        Require(((word>>40)&1)==0,"literal high bit is data, not POPC inversion");
    }
    auto negative=unary(0xb01,5,3,7);
    Require(!Bridge(negative).Ready(),"unaligned BREV CBUF never reads prior word");
    Require(!Bridge(unary(0xb01,5,4,18)).Ready(),"BREV CBUF bank outside range refused");
    Require(!Bridge(unary(0xb09,5,65532,18)).Ready(),"POPC CBUF bank outside range refused");
    Require(!Bridge(unary(0xd01,5,64)).Ready(),"BREV invalid uniform register refused");
    Require(!Bridge(unary(0xd01,220,4)).Ready(),"BREV uniform bank cannot overlap result");
    auto unreviewed=unary(0x901,5,1);unreviewed.words[2]=1;
    Require(!Bridge(unreviewed).Ready(),"BREV immediate unsupported mode fails closed");
    auto popc_cbuf_inverted=unary(0xb09,5,508,7);
    popc_cbuf_inverted.words[1]|=0x80000000U;
    const auto inverted_result=Bridge(popc_cbuf_inverted);
    Require(inverted_result.Ready(),"POPC CBUF encoded invert bit accepted");
    const auto inverted_word=find_word(inverted_result,high_opcode_mask,
                                       0x5c08000000000000ULL);
    Require(((inverted_word>>40)&1)==1,"POPC CBUF inversion preserved");
    // Batch imported from Lichii nx2, exercised only after all forms are
    // integrated: direct evidence from the real Ampere probe + Maxwell bridge.
    // No title ID, simulated renderer or PS5-specific success conditions.
    const std::array<Instruction,9> imported_isa{{
        Instruction{{(7U<<12)|0xc3eU|(4U<<16)|(255U<<24),
                     1U,0x080000ffU,0x000fe200U}},                 // uniform F2FP
        Instruction{{(7U<<12)|0x243U|(4U<<16)|(255U<<24),
                     2U,0x000004ffU,0x000fe200U}},                 // packed F2IP
        Instruction{{(7U<<12)|0x593U|(6U<<16)|(8U<<24),
                     7U|(3U<<29),0x001ee000U,0x000fe200U}},       // surface atomic
        Instruction{{(7U<<12)|0xb9dU|(4U<<24),
                     6U|(3U<<29),0x0010a900U,0x000fe200U}},       // byte surface store
        Instruction{{(7U<<12)|0x367U|(8U<<16)|(2U<<24),
                     4U|(1U<<27)|(1U<<28)|(1U<<29),
                     255U|(3U<<8)|(7U<<17)|(1U<<23),0x000fe200U}},// bindless TLD
        Instruction{{(7U<<12)|0xf6cU|(8U<<16)|(2U<<24),
                     12U|(1U<<8)|(1U<<29),
                     0x081e0000U|255U|(3U<<8),0x000fe200U}},      // uniform TXD
        Instruction{{(7U<<12)|0x987U|(255U<<24),
                     16U,0x0810083fU,0x000fe200U}},               // uniform addr ST
        Instruction{{(7U<<12)|0x36aU|(8U<<16)|(2U<<24),
                     6U|(1U<<27)|(1U<<29),255U|(1U<<8),
                     0x000fe200U}},                               // register TMML
        Instruction{{(7U<<12)|0xf69U|(8U<<16)|(2U<<24),
                     255U|(1U<<8)|(1U<<29),
                     255U|(1U<<8)|(1U<<27),0x000fe200U}},          // uniform TMML
    }};
    for (const auto& inst : imported_isa) {
        Require(Reviewed(inst),"Lichii imported mode must pass real ISA/probe");
        const auto result=Bridge(inst);
        Require(result.Ready(),"Lichii imported mode must produce Maxwell instructions");
        Require(!result.maxwell_instructions.empty(),"Lichii imported mode must emit code");
    }
    auto bad_surface_atomic=imported_isa[2];
    bad_surface_atomic.words[2]|=9U<<23;
    Require(!Bridge(bad_surface_atomic).Ready(),"surface atomic operation outside reviewed set refused");
    auto bad_byte_store=imported_isa[3];
    bad_byte_store.words[1]|=18U<<22;
    Require(!Bridge(bad_byte_store).Ready(),"byte surface store unknown binding refused");
    auto bad_texel_fetch=imported_isa[4];
    bad_texel_fetch.words[2]&=~(15U<<8);
    Require(!Bridge(bad_texel_fetch).Ready(),"bindless texel fetch empty mask refused");
    auto bad_gradient=imported_isa[5];
    bad_gradient.words[1]|=6U<<29;
    Require(!Bridge(bad_gradient).Ready(),"uniform gradient unsupported dimension refused");
    auto bad_uniform=imported_isa[0];
    bad_uniform.words[1]=64U;
    Require(!Bridge(bad_uniform).Ready(),"uniform float pack invalid UR refused");
    auto bad_local=imported_isa[6];
    bad_local.words[1]|=1U<<8;
    Require(!Bridge(bad_local).Ready(),"local store misaligned address refused");
    auto bad_lod=imported_isa[8];
    bad_lod.words[1]=(bad_lod.words[1]&~(63U<<8))|(63U<<8);
    Require(!Bridge(bad_lod).Ready(),"uniform texture handle outside range refused");
    std::puts("P2_4_LICHII_GENERIC_ISA_BATCH_PASS");
    std::puts("P2_4_REAL_AMPERE_SCALAR_ALU_SOURCE_PASS");
}
