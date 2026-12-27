// SPDX-License-Identifier: GPL-3.0-or-later
// Compile against the REAL upstream Ampere->Maxwell lowerer. This does not
// execute shaders, games, Vulkan commands, or PS5 native code.
#include <array>
#include <cstdio>
#include <cstdlib>
#include <vector>
#include "shader_recompiler/frontend/ampere/lower_bridge.h"
#include "shader_recompiler/frontend/ampere/lower_to_maxwell.h"
#include "shader_recompiler/frontend/ampere/maxwell_image.h"

using namespace Shader::Ampere;
static void check(bool value, const char* why) {
    if (!value) {
        std::fprintf(stderr, "NS2 Ampere lowering FAIL: %s\n", why);
        std::exit(1);
    }
}
static void Emit(std::vector<u8>& dst, u32 word0, u32 word1 = 0,
                 u32 word2 = 0, u32 word3 = 0) {
    for (const u32 word : {word0, word1, word2, word3}) {
        for (unsigned b=0; b<4; ++b)
            dst.push_back(static_cast<u8>(word >> (b * 8)));
    }
}
int main() {
    constexpr u32 PredTrue = 7U << 12;
    constexpr u32 ExitCondTrue = 7U << 23;
    std::vector<u8> code;
    Emit(code, PredTrue | 0x918);                    // NOP
    Emit(code, PredTrue | 0x94d, 0, ExitCondTrue);   // EXIT
    const auto ok = LowerReviewedToMaxwell(code);
    check(ok.Ready() && ok.preflight.instructions == 2 &&
          ok.preflight.recognized == 2 && ok.preflight.control_flow == 1,
          "recognized NOP+EXIT really lowered through native Maxwell frontend");
    check(ok.consumed_native_bytes == code.size() &&
          ok.source_instruction_offsets.size() == 2 &&
          ok.maxwell_instructions.size() >= 2 &&
          ok.source_instruction_offsets[0] <= ok.source_instruction_offsets[1],
          "source offsets and complete input consumption survived lowering");
    check((ok.maxwell_instructions.back() & 0xff0000000000000fULL) ==
          (0xe30000000000000fULL & 0xff0000000000000fULL),
          "an actual Maxwell EXIT opcode was emitted");

    code.clear();
    Emit(code, PredTrue | 0x202 | (1U << 16), 2, 15U << 8); // MOV R1, R2
    Emit(code, PredTrue | 0x94d, 0, ExitCondTrue);
    const auto mov = LowerReviewedToMaxwell(code);
    check(mov.Ready() && mov.source_instruction_offsets.size() == 2 &&
          mov.maxwell_instructions.front() != 0 &&
          mov.maxwell_instructions.front() != ok.maxwell_instructions.front(),
          "real native MOV lowered into a non-NOP Maxwell move");

    // Lichii native FSEL.B 0xC08 (UR operand) must be recognized in
    // the same real ISA ingress and lowerer as other 0x208/0x808/0xA08
    // forms. Keep the existing Maxwell floating-select behavior.
    const Instruction fsel_ur{{0x20207c08U,0x00000005U,0x08800000U,0x000fca00U}};
    const Instruction shader_exit{{PredTrue|0x94dU,0U,ExitCondTrue,0U}};
    const auto fsel_lowered = LowerToMaxwell(std::array{fsel_ur,shader_exit});
    check(bool(fsel_lowered) && fsel_lowered.source_size == 2*sizeof(Instruction) &&
              !fsel_lowered.instructions.empty(),
          "active Ampere FSEL with uniform B lowers to a complete Maxwell shader");
    code.clear();
    Emit(code,fsel_ur.words[0],fsel_ur.words[1],fsel_ur.words[2],fsel_ur.words[3]);
    Emit(code,shader_exit.words[0],shader_exit.words[1],
              shader_exit.words[2],shader_exit.words[3]);
    const auto fsel_reviewed=LowerReviewedToMaxwell(code);
    check(fsel_reviewed.Ready() && fsel_reviewed.consumed_native_bytes==code.size(),
          "real ISA preflight admits and validates native 0xC08 uniform FSEL");
    std::puts("AMPERE_UNIFORM_FSEL_PASS reviewed=1 lowering=1");

    // Lichii's F2I.U16.F16.TRUNC.NTZ (Metroid Prime 4 NS2)
    // is distinct from the F32-to-U16 form. Exercise the real ISA
    // ingress and the emitted Maxwell F16 extraction + U16 conversion.
    for (const bool high : {false, true}) {
        const Instruction f2i{{0x001f7305U, 0x00000017U | (u32{high} << 28),
                               0x0010e800U, 0x000fe200U}};
        const auto lowered=LowerToMaxwell(std::array{f2i,shader_exit});
        check(bool(lowered) && lowered.source_size==2*sizeof(Instruction),
              "F2I.U16.F16.TRUNC.NTZ lowers both H0 and H1 modes");
        const auto extract=std::find_if(lowered.instructions.begin(),lowered.instructions.end(),
            [](u64 word) { return (word>>48)==0x5ca8U; });
        check(extract!=lowered.instructions.end() &&
              (((*extract>>20)&255U)==23U) &&
              (((*extract>>41)&1U)==static_cast<u64>(high)),
              "F2I.F16 extracts the selected H0/H1 source, not a stale F32");
        const auto conversion=std::find_if(lowered.instructions.begin(),lowered.instructions.end(),
            [](u64 word) { return (word>>48)==0x5cb0U; });
        check(conversion!=lowered.instructions.end() &&
              (((*conversion>>8)&3U)==1U) &&
              (((*conversion>>12)&1U)==0U),
              "F2I.F16 emits an unsigned 16-bit Maxwell conversion");
        code.clear();
        Emit(code,f2i.words[0],f2i.words[1],f2i.words[2],f2i.words[3]);
        Emit(code,shader_exit.words[0],shader_exit.words[1],
             shader_exit.words[2],shader_exit.words[3]);
        const auto reviewed=LowerReviewedToMaxwell(code);
        check(reviewed.Ready() && reviewed.consumed_native_bytes==code.size(),
              "F2I.U16.F16 passes actual reviewed ISA ingress");
        Instruction invalid=f2i;
        invalid.words[1]|=0x08000000U; // Not a legal H0/H1 selector.
        check(!LowerToMaxwell(std::array{invalid,shader_exit}),
              "F2I.F16 rejects unrelated source modifiers");
    }
    std::puts("AMPERE_F2I_F16_U16_PASS h0=1 h1=1 ingress=1 invalid=1");

    // EglantinePS5 0004 / current conversion modes: FTZ=0 truncating byte and
    // 16-bit forms, rounding variants of the 16-bit form, the bit-8 signed
    // half source, and the signed F16 saturation sequence.
    for (const u32 control : {
             0x0020e000U, 0x0020e100U, 0x0021e000U, 0x0021e100U, // byte U8/S8 FTZ 0/1
             0x0020e800U, 0x0020e900U, 0x0021e800U, 0x0021e900U, // short U16 FTZ 0/1
             0x00212800U, 0x00216800U, 0x0021a800U,              // small rounding
             0x0010f000U, 0x0010f100U,                            // half FTZ/signed
             0x00103100U, 0x00107100U,                            // signed F16 modes
         }) {
        const Instruction f2i{{0x001f7305U, 0x00000017U, control, 0x000fe200U}};
        const auto lowered = LowerToMaxwell(std::array{f2i, shader_exit});
        check(bool(lowered) && lowered.source_size == 2 * sizeof(Instruction),
              "F2I conversion modifiers lower through native Maxwell frontend");
        code.clear();
        Emit(code, f2i.words[0], f2i.words[1], f2i.words[2], f2i.words[3]);
        Emit(code, shader_exit.words[0], shader_exit.words[1],
             shader_exit.words[2], shader_exit.words[3]);
        const auto reviewed = LowerReviewedToMaxwell(code);
        check(reviewed.Ready() && reviewed.consumed_native_bytes == code.size(),
              "F2I conversion modifiers pass actual reviewed ISA ingress");
    }
    std::puts("AMPERE_F2I_MODES_PASS byte_ftz0=1 short_ftz0=1 small_round=1 "
              "half_bit8=1 signed_half=1 reviewed=1");

    // Lichii #3376: I2F reads destination/source widths, sign, rounding and
    // byte/half selector instead of matching one exact F32 word.
    {
        const Instruction i2f{{0x00287306U, 0x00000028U, 0x00100800U, 0x000fe200U}};
        const auto half = LowerToMaxwell(std::array{i2f, shader_exit});
        check(bool(half) && half.instructions.size() == 2 &&
                  half.instructions[0] == 0x5cb8000002870528ULL,
              "I2F.F16.U16 lowers to Maxwell's half-destination conversion");
        auto upper = i2f;
        upper.words[1] = 0x10000028U;
        const auto high = LowerToMaxwell(std::array{upper, shader_exit});
        check(bool(high) && !high.instructions.empty() &&
                  high.instructions[0] == 0x5cb8040002870528ULL,
              "I2F.F16.U16 selects the high half through Maxwell bits 41-42");
    }
    struct I2FFields {
        u32 mode, source_word, float_format, int_format, is_signed, rounding, selector;
    };
    for (const auto fields : {
             I2FFields{0x00000800U, 0x00000028U, 1, 0, 0, 0, 0},
             I2FFields{0x00000c00U, 0x30000028U, 1, 0, 1, 0, 3},
             I2FFields{0x00001000U, 0x00000028U, 2, 0, 0, 0, 0},
             I2FFields{0x00100800U, 0x10000028U, 1, 1, 0, 0, 2},
             I2FFields{0x00101400U, 0x00000028U, 2, 1, 1, 0, 0},
             I2FFields{0x00200800U, 0x00000028U, 1, 2, 0, 0, 0},
             I2FFields{0x00201400U, 0x00000028U, 2, 2, 1, 0, 0},
             I2FFields{0x00209400U, 0x00000028U, 2, 2, 1, 2, 0},
         }) {
        const Instruction convert{{0x00287306U, fields.source_word, fields.mode, 0x000fe200U}};
        const auto lowered = LowerToMaxwell(std::array{convert, shader_exit});
        check(bool(lowered) && !lowered.instructions.empty(),
              "I2F width/format/rounding fields lower through real frontend");
        const u64 emitted = lowered.instructions.front();
        check((emitted & 0xffU) == 40 && ((emitted >> 8) & 3U) == fields.float_format &&
                  ((emitted >> 10) & 3U) == fields.int_format &&
                  ((emitted >> 13) & 1U) == fields.is_signed &&
                  ((emitted >> 20) & 0xffU) == 40 &&
                  ((emitted >> 39) & 3U) == fields.rounding &&
                  ((emitted >> 41) & 3U) == fields.selector,
              "I2F keeps destination/source widths, sign, rounding and selector");
        code.clear();
        Emit(code, convert.words[0], convert.words[1], convert.words[2], convert.words[3]);
        Emit(code, shader_exit.words[0], shader_exit.words[1], shader_exit.words[2],
             shader_exit.words[3]);
        const auto reviewed = LowerReviewedToMaxwell(code);
        check(reviewed.Ready() && reviewed.consumed_native_bytes == code.size(),
              "I2F width/format fields pass actual reviewed ISA ingress");
    }
    for (const Instruction invalid : {
             Instruction{{0x00287306U, 0x00000028U, 0x00201800U, 0x000fe200U}},
             Instruction{{0x00287306U, 0x00000028U, 0x00301000U, 0x000fe200U}},
             Instruction{{0x00287306U, 0x00000028U, 0x0020d000U, 0x000fe200U}},
             Instruction{{0x00287306U, 0x00000028U, 0x00208800U, 0x000fe200U}},
             Instruction{{0x00287306U, 0x00000028U, 0x00104800U, 0x000fe200U}},
             Instruction{{0x00287306U, 0x20000028U, 0x00100800U, 0x000fe200U}},
             Instruction{{0x00287306U, 0x00000028U, 0x00110800U, 0x000fe200U}},
             Instruction{{0x00287d06U, 0x00000028U, 0x00100800U, 0x000fe200U}},
         }) {
        check(!LowerToMaxwell(std::array{invalid, shader_exit}),
              "I2F rejects unreviewed widths, formats, rounding and uniform bit");
    }
    std::puts("AMPERE_I2F_FIELDS_PASS f16=1 f32=1 signed=1 rounding=1 reviewed=1 invalid=1");

    // Lichii #3526: SURED 0x59f accepts 2D-array dimension 4 with three
    // coordinate registers while keeping the strict direct-descriptor mode.
    for (const u32 dimension : {1U, 3U, 4U, 5U}) {
        const Instruction sured{{0x0000759fU, (dimension << 29) | 0x8400U | 10U, 0x0010e000U, 0}};
        const auto lowered = LowerToMaxwell(std::array{sured, shader_exit});
        check(bool(lowered) && !lowered.instructions.empty() &&
                  (((lowered.instructions.front() >> 33) & 7U) == dimension),
              "SURED preserves buffer/2D/2D-array/3D target dimension");
        code.clear();
        Emit(code, sured.words[0], sured.words[1], sured.words[2], sured.words[3]);
        Emit(code, shader_exit.words[0], shader_exit.words[1], shader_exit.words[2],
             shader_exit.words[3]);
        const auto reviewed = LowerReviewedToMaxwell(code);
        check(reviewed.Ready() && reviewed.consumed_native_bytes == code.size(),
              "SURED dimensions pass actual reviewed ISA ingress");
    }
    for (const u32 dimension : {0U, 2U, 6U, 7U}) {
        const Instruction invalid_sured{
            {0x0000759fU, (dimension << 29) | 0x8400U | 10U, 0x0010e000U, 0}};
        check(!LowerToMaxwell(std::array{invalid_sured, shader_exit}),
              "SURED rejects unsupported target dimensions");
    }
    {
        const Instruction past_scratch{{(244U << 24) | 0x759fU, (4U << 29) | 0x8400U, 0x0010e000U, 0}};
        check(!LowerToMaxwell(std::array{past_scratch, shader_exit}),
              "SURED 2D array rejects a coordinate triple past the scratch limit");
    }
    {
        const Instruction in_pressure{{
            (10U << 24) | 0x759fU, (4U << 29) | 0x8400U | 10U, 0x0010e000U, 0}};
        const auto pressure = PrepareRegisterPressure(in_pressure, 32U);
        check(pressure.valid && pressure.prefix.empty() && pressure.suffix.empty(),
              "SURED register-pressure planning tracks its coordinate registers");
    }
    std::puts("AMPERE_SURED_ARRAY_PASS dims=1,3,4,5 reviewed=1 invalid=1 pressure=1");

    code.resize(1);
    check(LowerReviewedToMaxwell(code).status == LowerBridgeStatus::InvalidInput,
          "partial native instruction rejected before parsing");
    code.clear();
    check(LowerReviewedToMaxwell(code).status == LowerBridgeStatus::InvalidInput,
          "empty shader rejected before lowering");
    // All three real Ampere owners have a 65536-instruction bound. A valid
    // 4097-word shader must not be stopped by a stale 4096-word ingress.
    code.clear();
    for (u32 index=0; index<4096; ++index)
        Emit(code, PredTrue | 0x918);
    Emit(code, PredTrue | 0x94d, 0, ExitCondTrue);
    const auto beyond_4k = LowerReviewedToMaxwell(code);
    check(beyond_4k.Ready() && beyond_4k.consumed_native_bytes == code.size() &&
          beyond_4k.source_instruction_offsets.size() == 4097,
          "complete native 4097-instruction shader reaches actual Maxwell lowering");
    // NVN's authenticated static ATEXIT destination may point past source
    // instruction 4096, but must stay inside the code currently captured.
    std::vector<Instruction> prologue(4098,
        Instruction{{PredTrue | 0x918, 0, 0, 0}});
    prologue[0] = Instruction{{0x0000734e, 0, 0, 0}};
    prologue[1] = Instruction{{0x00037802, 4097u*16, 0x00000f00, 0}};
    prologue[2] = Instruction{{0x00007210, 3, 0x07f1e0ff, 0}};
    prologue[3] = Instruction{{0xff017224, 0xff, 0x000e0401, 0}};
    prologue[4] = Instruction{{0x00007357, 0, 0, 0}};
    check(StaticAtExitTarget(prologue) == 4097,
          "valid ATEXIT handler beyond 4096 instructions accepted");
    prologue.pop_back();
    check(StaticAtExitTarget(prologue) == 4097,
          "five-instruction NVN prefix retains future target for GMMU capture");
    check(!LowerToMaxwell(prologue),
          "lowerer refuses ATEXIT target beyond authenticated source length");
    code.resize((65536U + 1) * 16U);
    check(LowerReviewedToMaxwell(code).status == LowerBridgeStatus::InvalidInput,
          "real 65536-instruction shader ingress limit enforced");

    code.clear();
    Emit(code, PredTrue | 0x202 | (1U << 16) | (1U << 24), 2, 15U << 8);
    Emit(code, PredTrue | 0x94d, 0, ExitCondTrue);
    const auto unknown_bits = LowerReviewedToMaxwell(code);
    check(unknown_bits.status == LowerBridgeStatus::UnreviewedFields &&
          unknown_bits.failed_native_byte_offset == 0 &&
          unknown_bits.maxwell_instructions.empty(),
          "unknown ISA fields must fail closed without fabricated output");

    u32 unknown_opcode = 0;
    while (unknown_opcode != 4096 && FindOpcodeRow(unknown_opcode))
        ++unknown_opcode;
    check(unknown_opcode != 4096, "ISA has deliberately unsupported opcodes");
    code.clear();
    Emit(code, PredTrue | unknown_opcode);
    Emit(code, PredTrue | 0x94d, 0, ExitCondTrue);
    const auto missing = LowerReviewedToMaxwell(code);
    check(missing.status == LowerBridgeStatus::UnrecognizedOpcode &&
          missing.maxwell_instructions.empty(),
          "unrecognized Ampere instruction never lowers via unknown fallback");

    code.clear();
    Emit(code, PredTrue | 0x918);
    const auto no_exit = LowerReviewedToMaxwell(code);
    check(no_exit.status == LowerBridgeStatus::UnsupportedSemantics &&
          no_exit.maxwell_instructions.empty() &&
          !no_exit.reason.empty(),
          "recognizable NOP is not a full executable without an EXIT");

    // Lichii #3004: Encore uses a full uniform-predicate bank exchange
    // rather than a single borrowed guard slot. Exercise the exact logged
    // high-word encodings and a preceding carry-producing ULEA.
    for (const Instruction high : {
            Instruction{{0x3f11e290U,0x11U,0x08ffe43fU,0x000fe200U}},
            Instruction{{0x3f118290U,0x11U,0x0affe43fU,0x000fc400U}}}) {
        const u32 guard=high.Bits(12,4), carry=high.Bits(87,3);
        const Instruction low{{0x22100291U | (guard<<12),0x10U,
                              0x0780003fU | (4U<<11) | (carry<<17),0U}};
        const Instruction exit{{PredTrue|0x94dU,0U,ExitCondTrue,0U}};
        const std::array native{low,high,exit};
        const auto lowered=LowerToMaxwell(native);
        check(bool(lowered) && lowered.source_instruction_offsets.size()==3,
              "guarded ULEA plus UIADD3.X reaches the real lowerer");
        for (u32 index=0;index<2;++index) {
            const auto first=lowered.source_instruction_offsets[index];
            const auto last=lowered.source_instruction_offsets[index+1];
            bool save=false,install=false,publish=false,restore=false;
            for (u32 j=first;j<last;++j) {
                const u64 word=lowered.instructions[j];
                const u64 op=word & 0xfff8000000000000ULL;
                const u32 mask=static_cast<u32>((word>>20)&0x7fU);
                if (mask!=0x7fU) continue;
                save |= op==0x38e8000000000000ULL && (word&255U)==238U;
                install |= op==0x38f0000000000000ULL && ((word>>8)&255U)==239U;
                publish |= op==0x38e8000000000000ULL && (word&255U)==239U;
                restore |= op==0x38f0000000000000ULL && ((word>>8)&255U)==238U;
            }
            check(save && install && publish && restore,
                  "guarded carry operation must preserve ordinary predicates");
        }
        code.clear();
        for (const auto& instruction : native)
            Emit(code,instruction.words[0],instruction.words[1],instruction.words[2],instruction.words[3]);
        const auto reviewed=LowerReviewedToMaxwell(code);
        check(reviewed.Ready() && reviewed.consumed_native_bytes==code.size(),
              "guarded carry sequence passes reviewed ISA ingress");
    }
    std::puts("AMPERE_GUARDED_UNIFORM_CARRY_CHAIN_PASS lowered=1 reviewed=1");

    // P2.4: UISETP may combine its output with a distinct uniform
    // predicate, but must not spill/restore the six unrelated UP lanes.
    // The test executes the real native lowerer and inspects the emitted
    // Maxwell P2R/R2P mask bits, not a copied host-only policy function.
    const auto check_uniform_compare = [&](bool immediate, u32 condition,
                                           u32 output, u32 expected_mask) {
        const u32 word2 = (output << 17) | (7U << 20) |
                          (condition << 23) | (1U << 10);
        const std::array<Instruction,2> native{{
            Instruction{{PredTrue | (immediate ? 0x88cU : 0x28cU) | (2U << 24),
                         immediate ? 123U : 5U, word2, 0}},
            Instruction{{PredTrue | 0x94dU, 0U, ExitCondTrue, 0U}},
        }};
        const auto lowered = LowerToMaxwell(native);
        check(bool(lowered) && lowered.source_size == 32,
              "valid immediate UISETP reaches actual Ampere lowerer");
        std::vector<u32> saved, restored;
        for (const u64 word : lowered.instructions) {
            if ((word & 0xfff8000000000000ULL) == 0x38e8000000000000ULL)
                saved.push_back(static_cast<u32>((word >> 20) & 0x7f));
            if ((word & 0xfff8000000000000ULL) == 0x38f0000000000000ULL)
                restored.push_back(static_cast<u32>((word >> 20) & 0x7f));
        }
        check(saved.size() == 2 && saved[0] == expected_mask &&
              saved[1] == (1U << (6U - output)),
              "UISETP saves only the output and live combine predicate");
        check(restored.size() == (condition == 7 ? 1U : 2U) &&
              restored.back() == expected_mask &&
              (condition == 7 || restored.front() == (1U << (6U - condition))),
              "UISETP restores only affected UP lanes, preserving untouched predicates");
    };
    check_uniform_compare(true, 3U, 2U, (1U << 4) | (1U << 3));
    check_uniform_compare(true, 7U, 2U, 1U << 4);
    check_uniform_compare(false, 3U, 2U, (1U << 4) | (1U << 3));
    check_uniform_compare(false, 7U, 2U, 1U << 4);
    // Invalid predicate controls cannot use this reduced-save lowering.
    const std::array<Instruction,2> bad_uniform{{
        Instruction{{PredTrue | 0x88cU | (2U << 24), 123U,
                     (7U << 17) | (7U << 20) | (3U << 23) | (1U << 10), 0}},
        Instruction{{PredTrue | 0x94dU, 0U, ExitCondTrue, 0U}},
    }};
    check(!LowerToMaxwell(bad_uniform),
          "UISETP with forbidden output predicate must refuse lowering");

    // The unsigned UISETP/USEL clamp is only canonical for USEL condition
    // zero. For other conditions, the actual lowerer must emit its generic
    // uniform select rather than an unconditionally equivalent-looking IMNMX.
    for (const u32 select_condition : {0U, 1U, 4U}) {
        const std::array<Instruction,3> pair{{
            Instruction{{PredTrue | 0x88cU | (5U << 24), 127U,
                         0x0bf01070U | (select_condition << 17), 0U}},
            Instruction{{PredTrue | 0x887U | (2U << 16) | (5U << 24),
                         127U, 0x08000000U | (select_condition << 23), 0U}},
            Instruction{{PredTrue | 0x94dU, 0U, ExitCondTrue, 0U}},
        }};
        const auto lowered = LowerToMaxwell(pair);
        check(bool(lowered) && lowered.source_size == 48,
              "canonical and noncanonical uniform select lower successfully");
        bool fast_clamp = false, generic_select = false;
        for (const u64 word : lowered.instructions) {
            fast_clamp |= (word & 0xfff8000000000000ULL) ==
                          0x3820000000000000ULL;
            generic_select |= (word & 0xfff8000000000000ULL) ==
                              0x5ca0000000000000ULL;
        }
        check(fast_clamp == (select_condition == 0) &&
              generic_select == (select_condition != 0),
              "nonzero USEL condition must not accidentally execute clamp shortcut");
    }

    // A recognized native BRX table must lower to real, relocated Maxwell
    // conditional branches, not a Maxwell BRX with unconverted guest PCs.
    // The direct lowerer test does not authenticate CBUF residency; that is
    // the responsibility of the owning shader-capture front end.
    std::vector<Instruction> computed_program{
        Instruction{{PredTrue|0x949U|(6U<<24),0xffffff70U,0x0383ffffU,0}},
        Instruction{{PredTrue|0x94dU,0,ExitCondTrue,0}},
        Instruction{{PredTrue|0x918U,0,0,0}},
        Instruction{{PredTrue|0x94dU,0,ExitCondTrue,0}},
    };
    NativeIndirectBranchPlan plan{
        .branch_instruction_index=0,
        .raw_pc_base=0x80U,
        .targets={{0x90U,1U},{0xb0U,3U}},
    };
    const auto expanded=LowerToMaxwell(
        computed_program,{},false,std::span<const NativeIndirectBranchPlan>{&plan,1});
    check(expanded && expanded.source_size==4*16 &&
          expanded.source_instruction_offsets.size()==4 &&
          expanded.instructions.size()>10,
          "native BRX emits branch-to-restoration stubs and consumes complete source");
    bool found_integer_equal=false, found_predicated_branch=false;
    bool found_predicate_save=false, found_predicate_restore=false;
    for (const u64 word : expanded.instructions) {
        found_integer_equal |= (word & 0xfff0000000000000ULL)==
                               0x5b60000000000000ULL &&
                               ((word>>49)&7U)==2U;
        found_predicated_branch |= (word & 0xfff000000007000fULL)==
                                   (0xe24000000006000fULL & 0xfff000000007000fULL);
        found_predicate_save |= (word & 0xfff8000000000000ULL)==0x38e8000000000000ULL;
        found_predicate_restore |= (word & 0xfff8000000000000ULL)==0x38f0000000000000ULL;
    }
    check(found_integer_equal && found_predicated_branch &&
          found_predicate_save && found_predicate_restore,
          "BRX dispatch compares actual native CBUF words and preserves P6");
    const std::array<u8,0x50> synthetic_header{};
    std::vector<u8> computed_bytes;
    for (const auto& instruction : computed_program)
        for (u32 word : instruction.words)
            for (u32 i=0;i<4;++i)
                computed_bytes.push_back(static_cast<u8>(word>>(i*8)));
    const auto resolved_image=BuildMaxwellShaderImage(
        synthetic_header,computed_bytes,4,
        std::span<const NativeIndirectBranchPlan>{&plan,1});
    const auto unresolved_image=BuildMaxwellShaderImage(
        synthetic_header,computed_bytes,4);
    check(!unresolved_image.Ready() &&
          LowerReviewedToMaxwell(computed_bytes).status==
              LowerBridgeStatus::UnsupportedSemantics,
          "raw native BRX cannot enter Maxwell CFG without checked CBUF plan");
    check(resolved_image.ValidForCompiler() &&
          resolved_image.consumed_native_bytes==computed_bytes.size() &&
          resolved_image.TranslateNativeAddress(0).has_value() &&
          resolved_image.TranslateNativeAddress(48).has_value() &&
          resolved_image.diagnostic_cache_key!=unresolved_image.diagnostic_cache_key,
          "resolved BRX produces bounded CFG image with distinct branch-table key");
    plan.targets[1].native_instruction_index=123;
    check(!LowerToMaxwell(
              computed_program,{},false,
              std::span<const NativeIndirectBranchPlan>{&plan,1}),
          "BRX targets outside captured shader must be rejected");
    plan.targets[1].native_instruction_index=3;
    plan.targets[1].native_value=plan.targets[0].native_value;
    check(!LowerToMaxwell(
              computed_program,{},false,
              std::span<const NativeIndirectBranchPlan>{&plan,1}),
          "one native BRX raw value cannot map to contradictory blocks");
    plan.targets[1].native_value=0xb0U;
    plan.raw_pc_base=0;
    check(!LowerToMaxwell(
              computed_program,{},false,
              std::span<const NativeIndirectBranchPlan>{&plan,1}),
          "header-relative CBUF PC must not be accepted as code-relative");
    plan.raw_pc_base=0x80U;
    plan.targets[1].native_value=0xa0U;
    check(!LowerToMaxwell(
              computed_program,{},false,
              std::span<const NativeIndirectBranchPlan>{&plan,1}),
          "BRX expected native PC must agree with index plus header origin");
    plan.targets[1].native_value=0xb0U;
    plan.branch_instruction_index=2;
    check(!LowerToMaxwell(
              computed_program,{},false,
              std::span<const NativeIndirectBranchPlan>{&plan,1}),
          "native BRX dispatch plan cannot be attached to a non-branch opcode");

    // Uniform BRXU dispatch uses the same authenticated plan contract; the
    // lowerer compares the mapped uniform register and restores P6.
    std::vector<Instruction> uniform_computed_program{
        Instruction{{PredTrue|0x958U|(12U<<24),0xffffff70U,0x0b83ffffU,0}},
        Instruction{{PredTrue|0x94dU,0,ExitCondTrue,0}},
        Instruction{{PredTrue|0x918U,0,0,0}},
        Instruction{{PredTrue|0x94dU,0,ExitCondTrue,0}},
    };
    NativeIndirectBranchPlan uniform_plan{
        .branch_instruction_index=0,
        .raw_pc_base=0x80U,
        .targets={{0x90U,1U},{0xb0U,3U}},
    };
    const auto uniform_expanded=LowerToMaxwell(
        uniform_computed_program,{},false,
        std::span<const NativeIndirectBranchPlan>{&uniform_plan,1});
    check(uniform_expanded && uniform_expanded.source_size==4*16 &&
          uniform_expanded.source_instruction_offsets.size()==4 &&
          uniform_expanded.instructions.size()>10,
          "native BRXU emits branch-to-restoration stubs and consumes complete source");
    bool uniform_source_compared=false;
    bool brxu_stub_branch=false;
    for (const u64 word : uniform_expanded.instructions) {
        uniform_source_compared |=
            (word & 0xfff0000000000000ULL)==0x5b60000000000000ULL &&
            ((word>>8)&0xffU)==228U && ((word>>49)&7U)==2U;
        brxu_stub_branch |= (word & 0xfff000000007000fULL)==
            (0xe24000000006000fULL & 0xfff000000007000fULL);
    }
    check(uniform_source_compared && brxu_stub_branch,
          "BRXU dispatch compares the mapped uniform register and branches through stubs");
    std::vector<u8> uniform_computed_bytes;
    for (const auto& instruction : uniform_computed_program)
        for (const u32 word : instruction.words)
            for (u32 i=0;i<4;++i)
                uniform_computed_bytes.push_back(static_cast<u8>(word>>(i*8)));
    const auto uniform_unresolved_image=BuildMaxwellShaderImage(
        synthetic_header,uniform_computed_bytes,4);
    const auto uniform_resolved_image=BuildMaxwellShaderImage(
        synthetic_header,uniform_computed_bytes,4,
        std::span<const NativeIndirectBranchPlan>{&uniform_plan,1});
    check(!uniform_unresolved_image.Ready() &&
          LowerReviewedToMaxwell(uniform_computed_bytes).status==
              LowerBridgeStatus::UnsupportedSemantics &&
          uniform_resolved_image.ValidForCompiler() &&
          uniform_resolved_image.TranslateNativeAddress(48).has_value(),
          "raw native BRXU cannot enter Maxwell CFG without checked CBUF plan");

    // A code-relative BRX (base zero) and its plan must agree too.
    std::vector<Instruction> code_relative_program{
        Instruction{{PredTrue|0x949U|(6U<<24),0xfffffff0U,0x0383ffffU,0}},
        Instruction{{PredTrue|0x94dU,0,ExitCondTrue,0}},
        Instruction{{PredTrue|0x918U,0,0,0}},
        Instruction{{PredTrue|0x94dU,0,ExitCondTrue,0}},
    };
    NativeIndirectBranchPlan code_relative_plan{
        .branch_instruction_index=0,
        .raw_pc_base=0U,
        .targets={{0x10U,1U},{0x30U,3U}},
    };
    check(bool(LowerToMaxwell(
              code_relative_program,{},false,
              std::span<const NativeIndirectBranchPlan>{&code_relative_plan,1})),
          "code-relative BRX lowers with a matching base-zero plan");
    code_relative_plan.raw_pc_base=0x80U;
    check(!LowerToMaxwell(
              code_relative_program,{},false,
              std::span<const NativeIndirectBranchPlan>{&code_relative_plan,1}),
          "code-relative BRX cannot bind a header-relative plan");

    // DKB fragment IPA.INDEXED: the real reviewed row must pass preflight
    // and lower to Maxwell IPA with the uniform byte index.
    const Instruction dkb_ipa{{0x04297526U,0x000000ffU,0x080e0021U,0x000e6200U}};
    const auto ipa_lowered=LowerToMaxwell(std::array{dkb_ipa,shader_exit});
    check(bool(ipa_lowered) && ipa_lowered.instructions.size()>=3,
          "captured DKB uniform-index IPA lowers to Maxwell IPA");
    code.clear();
    Emit(code,dkb_ipa.words[0],dkb_ipa.words[1],dkb_ipa.words[2],dkb_ipa.words[3]);
    Emit(code,shader_exit.words[0],shader_exit.words[1],
         shader_exit.words[2],shader_exit.words[3]);
    const auto ipa_reviewed=LowerReviewedToMaxwell(code);
    check(ipa_reviewed.Ready() &&
              ipa_reviewed.preflight.status==ProbeStatus::Recognized &&
              ipa_reviewed.consumed_native_bytes==code.size(),
          "reviewed IPA row admits the exact captured instruction fields");
    code.clear();
    Emit(code,dkb_ipa.words[0],dkb_ipa.words[1],0x080e0121U,dkb_ipa.words[3]);
    Emit(code,shader_exit.words[0],shader_exit.words[1],
         shader_exit.words[2],shader_exit.words[3]);
    check(!LowerReviewedToMaxwell(code).Ready(),
          "unreviewed IPA index mode still fails closed");

    // An unknown NOP field is rejected before the lowerer sees it.
    code.clear();
    Emit(code, PredTrue | 0x918, 1);
    check(LowerReviewedToMaxwell(code).status == LowerBridgeStatus::UnreviewedFields,
          "extra unreviewed words cannot slip through translation");

    std::puts("NS2 Ampere->Maxwell lowering: PASS (host translation only)");
}
