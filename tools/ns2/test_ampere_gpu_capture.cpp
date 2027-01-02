// SPDX-License-Identifier: GPL-3.0-or-later
// Synthetic mapped-memory fixture for the actual Ampere GPU shader capture.
// Does not execute GPU code or require access to copyrighted game images.
#include <algorithm>
#include <array>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <limits>
#include <optional>
#include <stdexcept>
#include <vector>
#include "shader_recompiler/frontend/ampere/capture.h"
#include "shader_recompiler/frontend/ampere/program_capture.h"
#include "shader_recompiler/stage.h"

using namespace Shader::Ampere;
struct MappedMemory {
    u64 base{0x100000};
    std::vector<u8> data;
    std::size_t mapped_bytes{};
    u32 reads{};
    bool reject_batch{};
    bool throw_on_batch{};
    u64 throw_at_address{};
};
static bool Read(void* opaque, u64 address, void* destination, std::size_t size) {
    auto& mem = *static_cast<MappedMemory*>(opaque);
    ++mem.reads;
    if ((mem.throw_at_address && address == mem.throw_at_address) ||
        (mem.throw_on_batch && size > 16))
        throw std::runtime_error("guest mapping changed during shader capture");
    if (!destination || !size || address < mem.base || (mem.reject_batch && size > 16))
        return false;
    const u64 offset = address - mem.base;
    if (offset > mem.mapped_bytes || size > mem.mapped_bytes - offset ||
        offset > mem.data.size() || size > mem.data.size() - offset)
        return false;
    std::memcpy(destination, mem.data.data() + offset, size);
    return true;
}
struct MutatingGpuRead {
    MappedMemory* memory{};
    u64 watch_address{};
    std::size_t watch_size{};
    u32 watch_hits{};
};
static bool ReadMutatingGpu(void* context, u64 address, void* destination,
                            std::size_t size) {
    auto& fixture=*static_cast<MutatingGpuRead*>(context);
    if (!Read(fixture.memory,address,destination,size)) return false;
    if (address==fixture.watch_address && size==fixture.watch_size &&
        ++fixture.watch_hits>=2)
        static_cast<u8*>(destination)[0]^=1U;
    return true;
}
static void Require(bool condition, const char* why) {
    if (!condition) {
        std::fprintf(stderr, "NS2 shader memory capture FAIL: %s\n", why);
        std::exit(1);
    }
}
static void Push(std::vector<u8>& dst, u32 a, u32 b=0, u32 c=0, u32 d=0) {
    for (u32 word : {a,b,c,d})
        for (u32 byte=0;byte!=4;++byte)
            dst.push_back(static_cast<u8>(word >> (byte*8)));
}
struct CbufFixture {
    std::array<u32,16> entries{};
    u32 reads{};
    bool missing{};
    bool throw_reader{};
    bool mutate_between_reads{};
};
static std::optional<u32> ReadCheckedCbuf(void* context,u32 bank,u32 offset) {
    auto& cbuf=*static_cast<CbufFixture*>(context);
    ++cbuf.reads;
    if (cbuf.throw_reader)
        throw std::runtime_error("CBUF guest mapping changed");
    if (cbuf.missing || bank!=7 || offset<0xffc0U ||
        offset>=0x10000U || offset&3U)
        return {};
    const u32 word=(offset-0xffc0U)/4;
    if (cbuf.mutate_between_reads && cbuf.reads>16 && word==0)
        return 0x100U;
    return cbuf.entries[word];
}

int main() {
    constexpr u32 pred_true=7u<<12;
    constexpr u32 exit_true=7u<<23;
    MappedMemory mem{};
    mem.data.resize(0x80);
    mem.data[0]=0x38;
    Push(mem.data,pred_true|0x918); // native NOP
    Push(mem.data,pred_true|0x94d,0,exit_true); // native EXIT
    mem.mapped_bytes=mem.data.size();
    auto ok=CaptureNativeGraphicsShader(mem.base,4,Read,&mem);
    Require(ok.Ready() && ok.captured_native_bytes==32 &&
            ok.image.consumed_native_bytes==32 &&
            ok.image.TranslateNativeAddress(0).has_value(),
            "read mapped native program, detect EXIT and lower to Maxwell image");
    Require(mem.reads==5,"graphics header and code are reauthenticated before publication");
    // Compute starts at the real QMD program code, not at a fabricated
    // graphics header. Only the actual mapped 16-byte instructions are read.
    const auto compute=CaptureNativeComputeShader(mem.base+0x80,Read,&mem);
    Require(compute.Ready() && compute.captured_native_bytes==32 &&
            compute.image.native_stage==static_cast<u32>(Shader::Stage::Compute) &&
            compute.image.diagnostic_cache_key!=ok.image.diagnostic_cache_key &&
            compute.image.ReadMaxwellInstruction(0x50).has_value(),
            "compute capture must use a separate headerless stage domain");
    Require(mem.reads==8,
            "compute capture rechecks its real QMD code without a graphics header");
    // A lowering failure must preserve its bounded diagnostic reason for
    // the production capture log (never a silent reset).
    std::array<u8, 0x50> empty_header{};
    std::vector<u8> unknown_code;
    Push(unknown_code, 0x00000fffU);
    const auto rejected_image = BuildMaxwellShaderImage(
        empty_header, unknown_code, static_cast<u32>(Shader::Stage::Fragment));
    Require(!rejected_image.Ready() &&
            rejected_image.status == MaxwellImageStatus::LoweringFailed &&
            rejected_image.lowering_status == LowerBridgeStatus::UnrecognizedOpcode &&
            rejected_image.failed_native_offset == 0 &&
            !rejected_image.lowering_reason.empty(),
            "lowering failure preserves its bounded diagnostic reason");
    // Native QMD3 shader code can live above the 32-bit-PCAS or legacy
    // 40-bit GPU address window. The capture reader must not alias the
    // low guest address when a valid 49-bit GPU VA is supplied.
    MappedMemory high_shader{};
    high_shader.base = 0x10100000000ULL;
    high_shader.data = mem.data;
    high_shader.mapped_bytes = high_shader.data.size();
    const auto upper_compute = CaptureNativeComputeShader(
        high_shader.base+0x80,Read,&high_shader);
    Require(upper_compute.Ready() &&
            upper_compute.captured_native_bytes==32 &&
            high_shader.reads==3 &&
            upper_compute.image.diagnostic_cache_key==
                compute.image.diagnostic_cache_key,
            "49-bit native Compute GPU address retains exact program bytes");
    // The renderer moves the translated Maxwell image to SPIR-V, but must
    // retain its original Ampere program words across descriptor staging.
    Require(compute.captured_compute_bytes.size()==32 &&
            compute.ComputeSourceMatches(mem.base+0x80,Read,&mem) &&
            !ok.ComputeSourceMatches(mem.base+0x80,Read,&mem) &&
            upper_compute.ComputeSourceMatches(
                high_shader.base+0x80,Read,&high_shader),
            "only captured QMD code keeps a verified 49-bit live source");
    mem.data[0x80]^=1U;
    Require(!compute.ComputeSourceMatches(mem.base+0x80,Read,&mem),
            "same GPU VA and changed native opcode must fail final replay");
    mem.data[0x80]^=1U;
    mem.reject_batch=true;
    Require(compute.ComputeSourceMatches(mem.base+0x80,Read,&mem),
            "dispatch recheck permits exact 16-byte readers");
    mem.reject_batch=false;
    mem.throw_on_batch=true;
    Require(compute.ComputeSourceMatches(mem.base+0x80,Read,&mem),
            "throwing speculative batch falls back to exact word reads");
    mem.throw_on_batch=false;
    mem.throw_at_address=mem.base+0x80;
    Require(!compute.ComputeSourceMatches(mem.base+0x80,Read,&mem),
            "throwing live GMMU callback refuses stale Compute publication");
    mem.throw_at_address=0;
    auto moved_compute=CaptureNativeComputeShader(mem.base+0x80,Read,&mem);
    auto moved_image=std::move(moved_compute.image);
    Require(moved_image.Ready() &&
            moved_compute.ComputeSourceMatches(mem.base+0x80,Read,&mem),
            "source admission survives moving original image into SPIR-V");
    mem.mapped_bytes=0x80+16;
    Require(!compute.ComputeSourceMatches(mem.base+0x80,Read,&mem),
            "final partially unmapped QMD program is refused");
    mem.mapped_bytes=mem.data.size();

    mem.mapped_bytes=0x80+16;
    const auto compute_fault=CaptureNativeComputeShader(mem.base+0x80,Read,&mem);
    Require(compute_fault.status==NativeCaptureStatus::Unmapped &&
            compute_fault.first_error_offset==16 &&
            compute_fault.image.code.empty(),
            "compute second instruction unmapped rejects with code-relative offset");
    mem.mapped_bytes=mem.data.size();
    // Exception in the guest reader must become the same fail-closed
    // Unmapped result as an ordinary GMMU read failure, with exact offsets.
    mem.throw_at_address=mem.base;
    const auto throwing_header=CaptureNativeGraphicsShader(mem.base,4,Read,&mem);
    Require(throwing_header.status==NativeCaptureStatus::Unmapped &&
            throwing_header.image.code.empty(),
            "throwing graphics header reader fails closed");
    mem.throw_at_address=mem.base+0x90;
    const auto throwing_compute=CaptureNativeComputeShader(mem.base+0x80,Read,&mem);
    Require(throwing_compute.status==NativeCaptureStatus::Unmapped &&
            throwing_compute.first_error_offset==16 &&
            throwing_compute.image.code.empty(),
            "throwing compute second-instruction read preserves failure offset");
    mem.throw_at_address=0;
    const auto reads_before_invalid_stage=mem.reads;
    Require(CaptureNativeGraphicsShader(
                mem.base,static_cast<u32>(Shader::Stage::Compute),Read,&mem).status==
                NativeCaptureStatus::InvalidInput,
            "compute stage requires distinct QMD metadata, not graphics SPH");
    Require(CaptureNativeGraphicsShader(mem.base,0xffffffffU,Read,&mem).status==
                NativeCaptureStatus::InvalidInput,
            "out-of-range stage cannot build graphics shader cache identity");
    Require(mem.reads==reads_before_invalid_stage,
            "invalid stages fail before a single guest GMMU read");
    auto stable=CaptureNativeGraphicsShader(mem.base,4,Read,&mem);
    Require(stable.Ready() &&
            stable.image.diagnostic_cache_key==ok.image.diagnostic_cache_key,
            "source-verified repeated capture gives stable diagnostic identity");

    mem.mapped_bytes=0x80+16;
    auto fault=CaptureNativeGraphicsShader(mem.base,4,Read,&mem);
    Require(fault.status==NativeCaptureStatus::Unmapped &&
            fault.first_error_offset==0x90 &&
            fault.image.code.empty(),
            "guest memory fault at second instruction yields no partial shader");
    mem.mapped_bytes=0x4f;
    auto header_fault=CaptureNativeGraphicsShader(mem.base,4,Read,&mem);
    Require(header_fault.status==NativeCaptureStatus::Unmapped &&
            header_fault.image.code.empty(),
            "native header must be fully mapped");
    mem.mapped_bytes=mem.data.size();

    // Linear (non-BRX) native programs must also reject a shader/header
    // rewrite between the initial capture and eventual Vulkan publication.
    // A one-instruction EXIT makes both reads exact rather than page batches.
    MappedMemory linear_shader{};
    linear_shader.data.resize(0x80);
    Push(linear_shader.data,pred_true|0x94d,0,exit_true);
    linear_shader.mapped_bytes=linear_shader.data.size();
    MutatingGpuRead linear_code{&linear_shader,linear_shader.base+0x80U,16U};
    const auto stale_code=CaptureNativeGraphicsShader(
        linear_shader.base,4,ReadMutatingGpu,&linear_code);
    Require(stale_code.status==NativeCaptureStatus::TranslationFailed &&
            stale_code.first_error_offset==0x80U &&
            !stale_code.failed_lowering_instruction.has_value() &&
            stale_code.image.code.empty() && linear_code.watch_hits==2,
            "non-BRX shader mutation rejected before GPU pipeline publication");
    MutatingGpuRead linear_header{&linear_shader,linear_shader.base,0x80U};
    const auto stale_header=CaptureNativeGraphicsShader(
        linear_shader.base,4,ReadMutatingGpu,&linear_header);
    Require(stale_header.status==NativeCaptureStatus::TranslationFailed &&
            stale_header.first_error_offset==0 &&
            stale_header.image.code.empty() && linear_header.watch_hits==2,
            "non-BRX graphics header rewrite rejected after code compilation");
    MutatingGpuRead compute_code{&linear_shader,linear_shader.base+0x80U,16U};
    const auto stale_compute=CaptureNativeComputeShader(
        linear_shader.base+0x80U,ReadMutatingGpu,&compute_code);
    Require(stale_compute.status==NativeCaptureStatus::TranslationFailed &&
            stale_compute.first_error_offset==0 &&
            stale_compute.image.code.empty() && compute_code.watch_hits==2,
            "non-BRX QMD code rewrite refused with code-relative offset");

    mem.data.resize(0x80);
    Push(mem.data,pred_true|0x947,0xffffffe0u,0); // BRA invalid target
    mem.mapped_bytes=mem.data.size();
    auto branch=CaptureNativeGraphicsShader(mem.base,4,Read,&mem);
    Require(branch.status==NativeCaptureStatus::InvalidBranch &&
            branch.first_error_offset==0x80 &&
            branch.image.code.empty(),
            "out-of-bounds native branch is rejected before compiler");
    mem.data.resize(0x80);
    Push(mem.data,pred_true|0x949); // BRX requires unimplemented CBUF table
    Push(mem.data,pred_true|0x94d,0,exit_true);
    mem.mapped_bytes=mem.data.size();
    auto indirect=CaptureNativeGraphicsShader(mem.base,4,Read,&mem);
    Require(indirect.status==NativeCaptureStatus::UnresolvedIndirectBranch &&
            indirect.first_error_offset==0x80 &&
            indirect.image.code.empty(),
            "BRX must not become a valid image without target-table resolution");
    mem.data.resize(0x80);
    Push(mem.data,pred_true|0x958); // Uniform BRXU is indirect too.
    Push(mem.data,pred_true|0x94d,0,exit_true);
    mem.mapped_bytes=mem.data.size();
    const auto indirect_uniform=CaptureNativeGraphicsShader(mem.base,4,Read,&mem);
    Require(indirect_uniform.status==NativeCaptureStatus::UnresolvedIndirectBranch &&
            indirect_uniform.first_error_offset==0x80 &&
            indirect_uniform.image.code.empty(),
            "BRXU must not publish an untracked native-PC shader");

    // The existing native-PC jump-table recognizer is useful only as a
    // preflight; the CBUF words still require a native->Maxwell address
    // transform and shader-visible value remap before a BRX can execute.
    // Validate the last possible 16-entry U32 table and reject wrap/invalid
    // banks without performing any guest CBUF reads.
    std::vector<Instruction> motif{
        Instruction{{pred_true|0x817U|(4U<<16),15U,0x03800000U,0}},
        Instruction{{pred_true|0x819U|(5U<<16)|(4U<<24),2U,0x000006ffU,0}},
        Instruction{{pred_true|0xb82U|(6U<<16)|(5U<<24),
                     (7U<<22)|(0xffc0U<<6),0x00000800U,0}},
        Instruction{{pred_true|0x949U|(6U<<24),0xffffffc0U,0x0383ffffU,0}},
    };
    auto single_motif=motif;
    single_motif[0].words[1]=0; // IMNMX bounds the selector to [0,0]
    const auto single_table=TrackCaptureIndirectBranches(single_motif);
    Require(single_table.size()==1 && single_table[0].entries==1 &&
            single_table[0].cbuf_index==7 && single_table[0].cbuf_offset==0xffc0U,
            "canonical BRX with one exact CBUF target is a valid dispatch");
    // The true native NVN2 BRX selector can read only its own 256-byte root
    // table. Every accepted motif must stay inside one of banks 24..31;
    // 18..23 are neither Maxwell CBUF banks nor legal root selectors.
    for (u32 bank = 24; bank < 32; ++bank) {
        auto native_root = motif;
        native_root[2].words[1] = (bank << 22) | (192U << 6);
        const auto roots = TrackCaptureIndirectBranches(native_root);
        Require(roots.size() == 1 && roots[0].cbuf_index == bank &&
                roots[0].cbuf_offset == 192 && roots[0].entries == 16,
                "BRX NVN2 root-bank last 16-word table accepted");
        native_root[2].words[1] = (bank << 22) | (196U << 6);
        Require(TrackCaptureIndirectBranches(native_root).empty(),
                "BRX root-bank 16-word table may not cross next table");
        native_root[0].words[1] = 0; // one-word table at final 252.
        native_root[2].words[1] = (bank << 22) | (252U << 6);
        const auto final_word = TrackCaptureIndirectBranches(native_root);
        Require(final_word.size() == 1 && final_word[0].entries == 1 &&
                final_word[0].cbuf_offset == 252,
                "BRX can read last aligned root word without overflowing");
        native_root[2].words[1] = (bank << 22) | (256U << 6);
        Require(TrackCaptureIndirectBranches(native_root).empty(),
                "BRX root-bank read beyond 256 bytes rejected");
    }
    for (u32 bank : {18U, 23U}) {
        auto reserved = motif;
        reserved[2].words[1] = (bank << 22) | (192U << 6);
        Require(TrackCaptureIndirectBranches(reserved).empty(),
                "BRX reserved nonphysical and nonroot bank rejected");
    }
    // A verified indirect CBUF target can exceed the old 4096-word shader
    // limit only if the exact destination exists in the captured source.
    std::vector<Instruction> large_branch(4098,
        Instruction{{pred_true|0x918U,0,0,0}});
    std::copy(single_motif.begin(),single_motif.end(),large_branch.begin());
    large_branch[4097] = Instruction{{pred_true|0x94dU,0,exit_true,0}};
    CaptureIndirectResult large_table{};
    large_table.base=0;
    large_table.tables.push_back({
        .branch=3, .cbuf_index=7, .cbuf_offset=0xffc0U,
        .values={4097U*16U}, .targets={4097U}});
    const auto large_plans=MakeNativeIndirectBranchPlans(large_table,large_branch);
    Require(large_plans && large_plans->size()==1 &&
            large_plans->front().targets.size()==1 &&
            large_plans->front().targets.front().native_instruction_index==4097,
            "BRX plan authenticates real native PC beyond former 4096 limit");
    large_branch.pop_back();
    Require(!MakeNativeIndirectBranchPlans(large_table,large_branch),
            "BRX plan refuses stale CBUF target beyond actual guest capture");
    auto table=TrackCaptureIndirectBranches(motif);
    Require(table.size()==1 && table[0].index==3 &&
            table[0].cbuf_index==7 && table[0].cbuf_offset==0xffc0U &&
            table[0].entries==16 && table[0].pc_base==0,
            "BRX table ending at 64-KiB CBUF boundary is valid metadata");
    auto header_motif=motif;
    header_motif[3].words[1]=0xffffff40U; // index 3 base -0x80
    const auto header_table=TrackCaptureIndirectBranches(header_motif);
    Require(header_table.size()==1 && header_table[0].pc_base==-s64{0x80},
            "graphics-header-relative BRX base is tracked without guessing");
    auto spaced_motif=motif;
    spaced_motif.insert(spaced_motif.begin()+1,
                        Instruction{{pred_true|0x918U,0,0,0}});
    // BRX moved one native instruction: its absolute-zero relative base
    // must change from -64 to -80 bytes as well.
    spaced_motif[4].words[1]=0xffffffb0U;
    Require(TrackCaptureIndirectBranches(spaced_motif).size()==1,
            "canonical NOP between jump-table definitions is transparent");
    // Real NVIDIA NOPs carry scheduling control in word 3 (for example
    // 0x000fea00); the lowerer ignores word 3, so the selector tracker must
    // treat them exactly like the all-zero fixture NOP.
    auto scheduled_nop_motif=motif;
    scheduled_nop_motif.insert(scheduled_nop_motif.begin()+1,
        Instruction{{pred_true|0x918U,0,0,0x000fea00U}});
    scheduled_nop_motif.insert(scheduled_nop_motif.begin()+3,
        Instruction{{pred_true|0x918U,0,0,0x000fea00U}});
    scheduled_nop_motif.insert(scheduled_nop_motif.begin()+5,
        Instruction{{pred_true|0x918U,0,0,0x000fea00U}});
    scheduled_nop_motif[6].words[1]=0xffffff90U; // BRX index 6: base zero
    const auto scheduled_nops=TrackCaptureIndirectBranches(scheduled_nop_motif);
    Require(scheduled_nops.size()==1 && scheduled_nops[0].index==6 &&
            scheduled_nops[0].entries==16 &&
            scheduled_nops[0].cbuf_index==7 &&
            scheduled_nops[0].cbuf_offset==0xffc0U,
            "scheduling-control NOP words between selector stages are transparent");
    // The documented native pattern loads the c[1] table, then runs a
    // conditional BRA before the BRX: its fallthrough keeps the loaded value.
    auto conditional_branch_motif=motif;
    conditional_branch_motif.insert(conditional_branch_motif.begin()+3,
        Instruction{{0x947U,0U,0x03800000U,0x000fea00U}}); // @P0 BRA next
    conditional_branch_motif[4].words[1]=0xffffffb0U; // BRX index 4: base zero
    Require(TrackCaptureIndirectBranches(conditional_branch_motif).size()==1,
            "conditional BRA between LDC and BRX keeps the tracked selector");
    // An unconditional BRA that skips past the BRX cannot prove the load
    // reaches the branch through fallthrough.
    auto skipping_branch_motif=motif;
    skipping_branch_motif.insert(skipping_branch_motif.begin()+3,
        Instruction{{pred_true|0x947U,0x10U,0x03800000U,0x000fea00U}});
    skipping_branch_motif[4].words[1]=0xffffffb0U;
    Require(TrackCaptureIndirectBranches(skipping_branch_motif).empty(),
            "unconditional BRA skipping over BRX cannot reuse the stale load");
    auto clobbered_motif=motif;
    clobbered_motif.insert(clobbered_motif.begin()+3,
                          Instruction{{pred_true|0x202U|(6U<<16),0,0,0}});
    clobbered_motif[4].words[1]=0xffffffb0U;
    Require(TrackCaptureIndirectBranches(clobbered_motif).empty(),
            "intervening register overwrite cannot reuse stale LDC target");
    // Work scheduled between the selector stages is stepped over as long
    // as it does not write a tracked register (the real DKB vertex shader
    // interleaves MUFU/FMUL/SHF between clamp, scale, LDC and BRX).
    auto interleaved_motif=motif;
    interleaved_motif.insert(interleaved_motif.begin()+1,
        Instruction{{0x000B7B08U,0x00C06C00U,0x00001000U,0x000E2600U}}); // MUFU R11
    interleaved_motif.insert(interleaved_motif.begin()+3,
        Instruction{{0x0B0B7A20U,0x00C06900U,0x00410000U,0x000FE200U}}); // FMUL R11
    interleaved_motif[5].words[1]=0xffffffa0U;
    const auto interleaved_table=TrackCaptureIndirectBranches(interleaved_motif);
    Require(interleaved_table.size()==1 && interleaved_table[0].index==5 &&
            interleaved_table[0].entries==16,
            "interleaved writes to unrelated registers keep the selector chain");
    auto interleaved_clobber=motif;
    interleaved_clobber.insert(interleaved_clobber.begin()+1,
        Instruction{{pred_true|0x202U|(4U<<16),9U,0x00000f00U,0}}); // MOV R4, R9
    interleaved_clobber[4].words[1]=0xffffffb0U;
    Require(TrackCaptureIndirectBranches(interleaved_clobber).empty(),
            "interleaved write to a tracked selector register fails closed");
    // Real DKB SilverStar vertex shader (build bc43fefcd3, pos 54..66):
    // IMNMX R6,[0,13]; MUFU/FMUL/SHF unrelated; SHF R12=R6<<2;
    // LDC R6=c[1][R12]; MUFU/FMUL/SHF unrelated; BRX R6.
    std::vector<Instruction> dkb_motif(67, Instruction{{pred_true|0x918U,0,0,0}});
    const std::array<std::array<u32,4>,13> dkb_words{{
        {{0x05057812U,0x0000000FU,0x078EC0FFU,0x000FCE00U}}, // 54 LOP3
        {{0x00008947U,0x00000680U,0x03800000U,0x000FEA00U}}, // 55 @!P0 BRA
        {{0x05067817U,0x0000000DU,0x03800000U,0x000FE200U}}, // 56 IMNMX R6,[0,13]
        {{0x000B7B08U,0x00C06C00U,0x00001000U,0x000E2600U}}, // 57 MUFU R11
        {{0x060C7819U,0x00000002U,0x000006FFU,0x000FC800U}}, // 58 SHF.L R12=R6<<2
        {{0x0C067B82U,0x00400000U,0x00000800U,0x000E6200U}}, // 59 LDC R6=c[1][R12]
        {{0x000A7B08U,0x00C06D00U,0x00001000U,0x000EA200U}}, // 60 MUFU R10
        {{0x0B097A20U,0x00C06800U,0x00410000U,0x041FE200U}}, // 61 FMUL R9
        {{0x0B0B7A20U,0x00C06900U,0x00410000U,0x000FE200U}}, // 62 FMUL R11
        {{0x0A087A20U,0x00C06A00U,0x00410000U,0x044FE200U}}, // 63 FMUL R8
        {{0x0A0A7A20U,0x00C06B00U,0x00410000U,0x000FE200U}}, // 64 FMUL R10
        {{0xFF077819U,0x0000001FU,0x00011406U,0x002FC800U}}, // 65 SHF.R R7=R6>>31
        {{0x06007949U,0xFFFFFBD0U,0x0383FFFFU,0x000FEA00U}}, // 66 BRX R6
    }};
    for(std::size_t i=0;i<dkb_words.size();++i)
        dkb_motif[54+i]=Instruction{{dkb_words[i][0],dkb_words[i][1],
                                     dkb_words[i][2],dkb_words[i][3]}};
    const auto dkb_table=TrackCaptureIndirectBranches(dkb_motif);
    Require(dkb_table.size()==1 && dkb_table[0].index==66 &&
            dkb_table[0].cbuf_index==1 && dkb_table[0].cbuf_offset==0 &&
            dkb_table[0].entries==14 && dkb_table[0].pc_base==0,
            "DKB scheduled MUFU/FMUL/SHF work around selector chain stays tracked");
    motif[2].words[1]=(7U<<22)|(0xffc4U<<6);
    Require(TrackCaptureIndirectBranches(motif).empty(),
            "BRX table crossing 64-KiB CBUF boundary must not be read");
    motif[2].words[1]=(18U<<22)|(0xffc0U<<6);
    Require(TrackCaptureIndirectBranches(motif).empty(),
            "BRX CBUF bank outside 18 reflected shader banks rejected");

    // BRXU table resolution: a uniform byte index produced through R2UR
    // after a GPR clamp/scale, or through uniform clamp + USHF/UIMAD. Both
    // forms feed an indexed 32-bit ULDC and a self-relative uniform BRXU.
    std::vector<Instruction> brxu_motif{
        Instruction{{pred_true|0x817U|(4U<<16),15U,0x03800000U,0}},
        Instruction{{pred_true|0x819U|(5U<<16)|(4U<<24),2U,0x000006ffU,0}},
        Instruction{{pred_true|0x3c2U|(4U<<16)|(5U<<24),0U,0x000e0000U,0}},
        Instruction{{pred_true|0xabbU|(12U<<16)|(4U<<24),
                     (7U<<22)|(0xffc0U<<6),0x08000800U,0}},
        Instruction{{pred_true|0x958U|(12U<<24),0xffffffb0U,0x0b83ffffU,0}},
    };
    const auto gpr_brxu=TrackCaptureIndirectBranches(brxu_motif);
    Require(gpr_brxu.size()==1 && gpr_brxu[0].index==4 &&
            gpr_brxu[0].cbuf_index==7 && gpr_brxu[0].cbuf_offset==0xffc0U &&
            gpr_brxu[0].entries==16,
            "canonical R2UR BRXU table is tracked with exact index and bounds");
    std::vector<Instruction> uniform_brxu_motif{
        Instruction{{pred_true|0x88cU|(4U<<24),15U,0x0bf01070U,0}},
        Instruction{{pred_true|0x887U|(5U<<16)|(4U<<24),15U,0x08000000U,0}},
        Instruction{{pred_true|0x899U|(6U<<16)|(5U<<24),2U,0x0800063fU,0}},
        Instruction{{pred_true|0xabbU|(12U<<16)|(6U<<24),
                     (7U<<22)|(0xffc0U<<6),0x08000800U,0}},
        Instruction{{pred_true|0x958U|(12U<<24),0xffffffb0U,0x0b83ffffU,0}},
    };
    const auto uniform_brxu=TrackCaptureIndirectBranches(uniform_brxu_motif);
    Require(uniform_brxu.size()==1 && uniform_brxu[0].index==4 &&
            uniform_brxu[0].cbuf_index==7 && uniform_brxu[0].cbuf_offset==0xffc0U &&
            uniform_brxu[0].entries==16,
            "canonical uniform-clamp BRXU table is tracked with exact bounds");
    auto imad_brxu_motif=brxu_motif;
    imad_brxu_motif[1]=Instruction{{pred_true|0x824U|(5U<<16)|(4U<<24),
                                    4U,0x078e00ffU,0}};
    Require(TrackCaptureIndirectBranches(imad_brxu_motif).size()==1,
            "BRXU accepts IMAD power-of-two x4 selector scaling");
    auto spaced_brxu=brxu_motif;
    spaced_brxu.insert(spaced_brxu.begin()+4,
                       Instruction{{pred_true|0x918U,0,0,0}});
    spaced_brxu[5].words[1]=0xffffffa0U;
    Require(TrackCaptureIndirectBranches(spaced_brxu).size()==1,
            "canonical NOP before BRXU is transparent");
    auto interleaved_brxu=brxu_motif;
    interleaved_brxu.insert(interleaved_brxu.begin()+4,
        Instruction{{pred_true|0x202U|(9U<<16),0U,0x00000f00U,0}}); // MOV R9, R0
    interleaved_brxu[5].words[1]=0xffffffa0U;
    Require(TrackCaptureIndirectBranches(interleaved_brxu).size()==1,
            "unrelated GPR write between ULDC and BRXU leaves the chain intact");
    auto clobbered_brxu=brxu_motif;
    clobbered_brxu.insert(clobbered_brxu.begin()+4,
        Instruction{{pred_true|0xc82U|(12U<<16),4U,0x08000000U,0}}); // UMOV U12, U4
    clobbered_brxu[5].words[1]=0xffffffa0U;
    Require(TrackCaptureIndirectBranches(clobbered_brxu).empty(),
            "uniform overwrite between ULDC and BRXU fails closed");
    auto no_r2ur=brxu_motif;
    no_r2ur.erase(no_r2ur.begin()+2);
    no_r2ur[3].words[1]=0xffffffc0U;
    Require(TrackCaptureIndirectBranches(no_r2ur).empty(),
            "BRXU without a canonical R2UR index producer is rejected");
    auto bad_scale=brxu_motif;
    bad_scale[1].words[1]=1;
    Require(TrackCaptureIndirectBranches(bad_scale).empty(),
            "BRXU selector scale must be exactly four bytes");
    auto wide_bound=brxu_motif;
    wide_bound[0].words[1]=16;
    Require(TrackCaptureIndirectBranches(wide_bound).empty(),
            "BRXU tables larger than sixteen entries are rejected");
    auto wrong_mode=brxu_motif;
    wrong_mode[4].words[2]=0x0383ffffU;
    Require(TrackCaptureIndirectBranches(wrong_mode).empty(),
            "BRXU requires its uniform computed branch mode");
    auto wrong_base=brxu_motif;
    wrong_base[4].words[1]=0xffffffc0U;
    Require(TrackCaptureIndirectBranches(wrong_base).empty(),
            "BRXU relative offset must resolve to absolute native PC base zero");
    auto bank_reserved=brxu_motif;
    bank_reserved[3].words[1]=(18U<<22)|(0xffc0U<<6);
    Require(TrackCaptureIndirectBranches(bank_reserved).empty(),
            "BRXU reserved nonphysical CBUF bank rejected");
    auto root_brxu=brxu_motif;
    root_brxu[3].words[1]=(24U<<22)|(192U<<6);
    const auto root_brxu_tables=TrackCaptureIndirectBranches(root_brxu);
    Require(root_brxu_tables.size()==1 && root_brxu_tables[0].cbuf_index==24 &&
            root_brxu_tables[0].cbuf_offset==192 &&
            root_brxu_tables[0].entries==16,
            "BRXU NVN2 root-bank last 16-word table accepted");
    root_brxu[3].words[1]=(24U<<22)|(196U<<6);
    Require(TrackCaptureIndirectBranches(root_brxu).empty(),
            "BRXU root-bank table may not cross next root table");
    auto missing_uisetp=uniform_brxu_motif;
    missing_uisetp.erase(missing_uisetp.begin());
    missing_uisetp[3].words[1]=0xffffffc0U;
    Require(TrackCaptureIndirectBranches(missing_uisetp).empty(),
            "uniform BRXU clamp requires canonical UISETP/USEL pair");
    auto wide_uniform_bound=uniform_brxu_motif;
    wide_uniform_bound[0].words[1]=16;
    wide_uniform_bound[1].words[1]=16;
    Require(TrackCaptureIndirectBranches(wide_uniform_bound).empty(),
            "uniform BRXU clamp cannot expose more than sixteen entries");

    const auto make_brxu_memory=[&](const std::vector<Instruction>& motif) {
        MappedMemory memory{};
        memory.data.resize(0x80);
        memory.data[0]=0x38;
        for(const auto& instruction : motif)
            Push(memory.data,instruction.words[0],instruction.words[1],
                 instruction.words[2],instruction.words[3]);
        Push(memory.data,pred_true|0x94dU,0,exit_true);
        for(u32 i=0;i<4;++i) Push(memory.data,pred_true|0x918U);
        Push(memory.data,pred_true|0x947U,0xfffffff0U,0x0383ffffU);
        memory.mapped_bytes=memory.data.size();
        return memory;
    };
    auto header_brxu_motif=brxu_motif;
    header_brxu_motif[4].words[1]=0xffffff30U; // index 4 base -0x80
    auto uniform_header_motif=uniform_brxu_motif;
    uniform_header_motif[4].words[1]=0xffffff30U;
    auto brxu_memory=make_brxu_memory(header_brxu_motif);
    CbufFixture brxu_cbuf{};
    for(u32 i=0;i<brxu_cbuf.entries.size();++i)
        brxu_cbuf.entries[i]=i&1 ? 0x110U : 0x80U;
    const auto compiled_brxu=CaptureNativeGraphicsShaderChecked(
        brxu_memory.base,4,Read,&brxu_memory,ReadCheckedCbuf,&brxu_cbuf);
    Require(compiled_brxu.Ready() && compiled_brxu.image.ValidForCompiler() &&
            compiled_brxu.captured_native_bytes==11*sizeof(Instruction) &&
            compiled_brxu.image.TranslateNativeAddress(9*16).has_value() &&
            compiled_brxu.image.TranslateNativeAddress(0).has_value() &&
            brxu_cbuf.reads>=3*brxu_cbuf.entries.size(),
            "checked graphics BRXU captures post-EXIT target and lowers dispatch");
    auto uniform_brxu_memory=make_brxu_memory(uniform_header_motif);
    CbufFixture uniform_brxu_cbuf{};
    for(u32 i=0;i<uniform_brxu_cbuf.entries.size();++i)
        uniform_brxu_cbuf.entries[i]=i&1 ? 0x110U : 0x80U;
    const auto compiled_uniform_brxu=CaptureNativeGraphicsShaderChecked(
        uniform_brxu_memory.base,4,Read,&uniform_brxu_memory,
        ReadCheckedCbuf,&uniform_brxu_cbuf);
    Require(compiled_uniform_brxu.Ready() &&
            compiled_uniform_brxu.image.ValidForCompiler() &&
            compiled_uniform_brxu.captured_native_bytes==11*sizeof(Instruction),
            "checked graphics uniform-clamp BRXU lowers through ULDC/USEL path");
    const auto no_cbuf_brxu=CaptureNativeGraphicsShader(
        brxu_memory.base,4,Read,&brxu_memory);
    Require(no_cbuf_brxu.status==NativeCaptureStatus::UnresolvedIndirectBranch &&
            no_cbuf_brxu.first_error_offset==0x80U+4U*sizeof(Instruction) &&
            no_cbuf_brxu.image.code.empty() &&
            no_cbuf_brxu.failed_lowering_instruction.has_value() &&
            ((*no_cbuf_brxu.failed_lowering_instruction)[0]&0xfffU)==0x958U,
            "BRXU without authenticated CBUF callback fails closed with BRXU words");
    CbufFixture missing_brxu_cbuf{};
    missing_brxu_cbuf.missing=true;
    const auto missing_brxu=CaptureNativeGraphicsShaderChecked(
        brxu_memory.base,4,Read,&brxu_memory,ReadCheckedCbuf,&missing_brxu_cbuf);
    Require(!missing_brxu.Ready() && missing_brxu.image.code.empty() &&
            missing_brxu.status==NativeCaptureStatus::UnresolvedIndirectBranch &&
            missing_brxu.failed_lowering_instruction.has_value() &&
            ((*missing_brxu.failed_lowering_instruction)[0]&0xfffU)==0x958U,
            "BRXU missing CBUF mapping rolls back and reports the BRXU instruction");
    CbufFixture misaligned_brxu_cbuf{};
    for(u32 i=0;i<misaligned_brxu_cbuf.entries.size();++i)
        misaligned_brxu_cbuf.entries[i]=i&1 ? 0x110U : 0x80U;
    misaligned_brxu_cbuf.entries[0]=0x81U;
    const auto misaligned_brxu=CaptureNativeGraphicsShaderChecked(
        brxu_memory.base,4,Read,&brxu_memory,ReadCheckedCbuf,&misaligned_brxu_cbuf);
    Require(!misaligned_brxu.Ready() && misaligned_brxu.image.code.empty(),
            "BRXU refuses misaligned native CBUF target");
    auto racing_brxu_cbuf=brxu_cbuf;
    racing_brxu_cbuf.reads=0;
    racing_brxu_cbuf.mutate_between_reads=true;
    const auto racing_brxu=CaptureNativeGraphicsShaderChecked(
        brxu_memory.base,4,Read,&brxu_memory,ReadCheckedCbuf,&racing_brxu_cbuf);
    Require(!racing_brxu.Ready() && racing_brxu.image.code.empty() &&
            racing_brxu.failed_lowering_instruction.has_value() &&
            ((*racing_brxu.failed_lowering_instruction)[0]&0xfffU)==0x958U,
            "BRXU CBUF mutation between reads refuses publication");

    // Exact native-PC -> emitted-Maxwell-PC map. No arithmetic 16:8
    // assumption: a native instruction may expand and Maxwell has scheduler
    // words. The actual captured image must resolve both entries.
    CaptureIndirectResult captured_table{};
    captured_table.tables.push_back({
        .branch=0, .cbuf_index=7, .cbuf_offset=0xfff8U,
        .values={0x80U,0x90U}, .targets={0,1}});
    const auto mapped_header_table=TranslateCaptureIndirectTargets(
        captured_table,ok.image,CaptureIndirectValueOrigin::GraphicsHeader);
    Require(mapped_header_table && mapped_header_table->size()==1 &&
            mapped_header_table->front().entries.size()==2 &&
            mapped_header_table->front().cbuf_index==7 &&
            mapped_header_table->front().cbuf_offset==0xfff8U &&
            mapped_header_table->front().entries[0].native_code_offset==0 &&
            mapped_header_table->front().entries[0].maxwell_byte_offset==
                *ok.image.TranslateNativeAddress(0) &&
            mapped_header_table->front().entries[1].native_code_offset==16 &&
            mapped_header_table->front().entries[1].maxwell_byte_offset==
                *ok.image.TranslateNativeAddress(16),
            "BRX native shader-header table maps every PC through actual Maxwell image");
    Require(!TranslateCaptureIndirectTargets(
                captured_table,ok.image,CaptureIndirectValueOrigin::NativeCode),
            "BRX must not interpret header-relative entries as code-relative");
    captured_table.tables[0].values={0,16};
    const auto mapped_code_table=TranslateCaptureIndirectTargets(
        captured_table,ok.image,CaptureIndirectValueOrigin::NativeCode);
    Require(mapped_code_table && mapped_code_table->front().entries[0].raw_value==0 &&
            mapped_code_table->front().entries[0].maxwell_byte_offset==
                *ok.image.TranslateNativeAddress(0),
            "BRX zero is a valid code-relative target, not a missing entry");
    Require(!TranslateCaptureIndirectTargets(
                captured_table,ok.image,CaptureIndirectValueOrigin::GraphicsHeader),
            "code-relative zero must not become a graphics-header-relative PC");
    captured_table.tables[0].values={0x80U,0x91U};
    Require(!TranslateCaptureIndirectTargets(
                captured_table,ok.image,CaptureIndirectValueOrigin::GraphicsHeader),
            "BRX misaligned entry invalidates complete target map");
    captured_table.tables[0].values={0x80U,0xa0U};
    CaptureIndirectTranslateDiagnostic translate_diag{};
    Require(!TranslateCaptureIndirectTargets(
                captured_table,ok.image,CaptureIndirectValueOrigin::GraphicsHeader,
                0x80, &translate_diag) &&
            std::strcmp(translate_diag.check, "target-beyond-consumed") == 0 &&
            translate_diag.branch == 0 && translate_diag.cbuf_index == 7 &&
            translate_diag.cbuf_offset == 0xfff8U &&
            translate_diag.entry == 1 && translate_diag.value == 0xa0U &&
            translate_diag.native_offset == 0x20U,
            "BRX target beyond captured shader invalidates complete target map");
    captured_table.tables[0].values={0x80U,0x90U};
    captured_table.tables[0].cbuf_offset=0xfffcU;
    Require(!TranslateCaptureIndirectTargets(
                captured_table,ok.image,CaptureIndirectValueOrigin::GraphicsHeader),
            "BRX table that wraps 64 KiB CBUF must not map");
    captured_table.tables[0].cbuf_offset=0xfff8U;
    captured_table.tables[0].cbuf_index=18;
    Require(!TranslateCaptureIndirectTargets(
                captured_table,ok.image,CaptureIndirectValueOrigin::GraphicsHeader),
            "BRX table with invalid CBUF bank must not map");
    captured_table.tables[0].cbuf_index=7;
    // Lowering may leave two distinct native instructions at the same
    // emitted address. Such an image can be structurally valid for linear
    // translation, but may never be used as an indirect branch target map.
    auto aliased_image=ok.image;
    const std::size_t map_count=static_cast<std::size_t>(
        aliased_image.code[aliased_image.code.size()-2]);
    const std::size_t map_start=aliased_image.code.size()-map_count-2;
    aliased_image.code[map_start+1]=aliased_image.code[map_start];
    translate_diag = {};
    Require(aliased_image.ValidForCompiler() &&
            !TranslateCaptureIndirectTargets(
                captured_table,aliased_image,CaptureIndirectValueOrigin::GraphicsHeader,
                0x80, &translate_diag) &&
            std::strcmp(translate_diag.check, "duplicate-maxwell") == 0 &&
            translate_diag.entry == 1 &&
            translate_diag.native_offset == 16 &&
            translate_diag.maxwell_offset ==
                *aliased_image.TranslateNativeAddress(0),
            "two distinct native BRX targets must not alias one Maxwell PC");
    captured_table.tables.push_back(captured_table.tables[0]);
    Require(!TranslateCaptureIndirectTargets(
                captured_table,ok.image,CaptureIndirectValueOrigin::GraphicsHeader),
            "duplicate BRX index must not publish competing target tables");

    // Extend a recognized BRX source capture beyond its first EXIT using
    // explicit CBUF origin, immutable snapshot verification and bounded
    // per-instruction reads. Neither this test nor the helper executes BRX.
    auto source_motif=motif;
    source_motif[2].words[1]=(7U<<22)|(0xffc0U<<6);
    source_motif[3].words[1]=0xffffff40U; // header-relative base -0x80
    source_motif.push_back(Instruction{{pred_true|0x94d,0,exit_true,0}});
    ProgramCaptureState initial_capture;
    for (u32 i=0; i<source_motif.size(); ++i)
        initial_capture.Observe(source_motif[i],i);
    std::array<u32,16> guest_targets{};
    for (u32 i=0;i<guest_targets.size();++i)
        guest_targets[i]=i&1U ? 0x100U : 0x80U;
    const auto cbuf_reader=[&](u32 bank,u32 offset)->std::optional<u32> {
        if (bank!=7 || offset<0xffc0U || offset>=0x10000U || offset&3U)
            return {};
        return guest_targets[(offset-0xffc0U)/4];
    };
    const auto tail_reader=[&](u32 index)->std::optional<Instruction> {
        if (index<5 || index>9) return {};
        // BRX captures close on the canonical self-branch, not an EXIT,
        // because a jump-table target may still follow the earlier EXIT.
        if (index==9) return Instruction{{pred_true|0x947,0xfffffff0u,0x0383ffffu,0}};
        return Instruction{{pred_true|0x918,0,0,0}};
    };
    auto extended_source=source_motif;
    auto extended_state=initial_capture;
    const auto extended=ResolveCaptureIndirectBranchesChecked(
        extended_source,extended_state,
        CaptureIndirectValueOrigin::GraphicsHeader,tail_reader,cbuf_reader);
    Require(extended && extended->extended && extended->base==0x80U &&
            extended->tables.size()==1 && extended->tables[0].branch==3 &&
            extended->tables[0].values.size()==16 &&
            extended->tables[0].targets.size()==2 &&
            extended->tables[0].targets[0]==0 &&
            extended->tables[0].targets[1]==8 &&
            extended_source.size()==10,
            "BRX capture extends beyond earlier EXIT through final verified target");
    const auto dispatch_plans=MakeNativeIndirectBranchPlans(
        *extended,extended_source);
    Require(dispatch_plans && dispatch_plans->size()==1 &&
            dispatch_plans->front().branch_instruction_index==3 &&
            dispatch_plans->front().raw_pc_base==0x80U &&
            dispatch_plans->front().targets.size()==16 &&
            dispatch_plans->front().targets[0].native_value==0x80U &&
            dispatch_plans->front().targets[1].native_instruction_index==8,
            "verified BRX CBUF snapshot produces exact compiler dispatch plan");
    auto native_origin_source=source_motif;
    auto native_origin_state=initial_capture;
    IndirectBranchRejection reject{};
    Require(!ResolveCaptureIndirectBranchesChecked(
                native_origin_source,native_origin_state,
                CaptureIndirectValueOrigin::NativeCode,
                tail_reader,cbuf_reader,&reject) &&
            native_origin_source.size()==source_motif.size() &&
            reject.kind==IndirectBranchRejectKind::PcBase &&
            reject.branch==3 && reject.branches==1,
            "BRX table origin must agree with the encoded native branch base");
    auto malformed_capture=*extended;
    malformed_capture.tables[0].cbuf_index=18;
    reject={};
    Require(!MakeNativeIndirectBranchPlans(malformed_capture,extended_source,&reject) &&
            reject.kind==IndirectBranchRejectKind::PlanMismatch &&
            reject.branch==3 && reject.bank==18,
            "BRX plan cannot bind a different CBUF bank than captured shader");
    malformed_capture=*extended;
    malformed_capture.tables[0].values[1]=0x91U;
    reject={};
    Require(!MakeNativeIndirectBranchPlans(malformed_capture,extended_source,&reject) &&
            reject.kind==IndirectBranchRejectKind::ValueMisaligned &&
            reject.branch==3 && reject.bank==7 && reject.offset==0xffc0U &&
            reject.entry==1 && reject.value==0x91U,
            "BRX plan rejects non-16-byte native target alignment");
    malformed_capture=*extended;
    malformed_capture.tables[0].values[1]=0x120U;
    reject={};
    Require(!MakeNativeIndirectBranchPlans(malformed_capture,extended_source,&reject) &&
            reject.kind==IndirectBranchRejectKind::TargetOutOfCapture &&
            reject.branch==3 && reject.entry==1 && reject.value==0x120U &&
            reject.target==10,
            "BRX plan rejects a target beyond the captured native program");
    auto mutated_source=extended_source;
    mutated_source[3].words[0]=pred_true|0x958U;
    reject={};
    Require(!MakeNativeIndirectBranchPlans(*extended,mutated_source,&reject) &&
            reject.kind==IndirectBranchRejectKind::MotifMismatch,
            "BRX plan must reject a newly replaced BRXU opcode");
    guest_targets[1]=0x81U;
    auto bad_source=source_motif;
    auto bad_state=initial_capture;
    reject={};
    Require(!ResolveCaptureIndirectBranchesChecked(
                bad_source,bad_state,CaptureIndirectValueOrigin::GraphicsHeader,
                tail_reader,cbuf_reader,&reject) && bad_source.size()==source_motif.size() &&
            reject.kind==IndirectBranchRejectKind::ValueMisaligned &&
            reject.branch==3 && reject.bank==7 && reject.offset==0xffc0U &&
            reject.entry==1 && reject.value==0x81U,
            "misaligned BRX CBUF target rejects without mutating source");
    guest_targets[1]=0x100U;
    const auto missing_cbuf_word=[&](u32 bank,u32 offset)->std::optional<u32> {
        if (offset==0xffc4U) return {};
        return cbuf_reader(bank,offset);
    };
    bad_source=source_motif;
    bad_state=initial_capture;
    reject={};
    Require(!ResolveCaptureIndirectBranchesChecked(
                bad_source,bad_state,CaptureIndirectValueOrigin::GraphicsHeader,
                tail_reader,missing_cbuf_word,&reject) &&
            bad_source.size()==source_motif.size() &&
            reject.kind==IndirectBranchRejectKind::CbufMissing &&
            reject.branch==3 && reject.bank==7 && reject.offset==0xffc0U &&
            reject.entry==1,
            "missing BRX CBUF table word rejects with bank, offset and entry");
    guest_targets[1]=0x100080U; // (value - 0x80) / 16 == 65536
    bad_source=source_motif;
    bad_state=initial_capture;
    reject={};
    Require(!ResolveCaptureIndirectBranchesChecked(
                bad_source,bad_state,CaptureIndirectValueOrigin::GraphicsHeader,
                tail_reader,cbuf_reader,&reject) &&
            bad_source.size()==source_motif.size() &&
            reject.kind==IndirectBranchRejectKind::TargetOutOfCapture &&
            reject.branch==3 && reject.entry==1 && reject.value==0x100080U &&
            reject.target==ProgramCaptureState::MaximumInstructions,
            "BRX target beyond the capture window rejects before reading");
    guest_targets[1]=0x100U;
    bad_source=source_motif;
    bad_state=initial_capture;
    const auto faulting_tail=[&](u32 index)->std::optional<Instruction> {
        return index>=8 ? std::nullopt : tail_reader(index);
    };
    reject={};
    Require(!ResolveCaptureIndirectBranchesChecked(
                bad_source,bad_state,CaptureIndirectValueOrigin::GraphicsHeader,
                faulting_tail,cbuf_reader,&reject) &&
            bad_source.size()==source_motif.size() &&
            reject.kind==IndirectBranchRejectKind::TailUnmapped &&
            reject.target==8,
            "BRX GMMU fault while extending shader rolls back all appended instructions");
    bad_source=source_motif;
    bad_state=initial_capture;
    const auto unexpected_brx=[&](u32 index)->std::optional<Instruction> {
        if (index==6) return Instruction{{pred_true|0x958,0,0,0}};
        return tail_reader(index);
    };
    reject={};
    Require(!ResolveCaptureIndirectBranchesChecked(
                bad_source,bad_state,CaptureIndirectValueOrigin::GraphicsHeader,
                unexpected_brx,cbuf_reader,&reject) &&
            bad_source.size()==source_motif.size() &&
            reject.kind==IndirectBranchRejectKind::TailUntrackedBranch &&
            reject.target==6,
            "BRX extended tail must reject newly discovered untracked BRXU");
    bad_source=source_motif;
    bad_state=initial_capture;
    u32 snapshot_reads{};
    const auto changing_table=[&](u32 bank,u32 offset)->std::optional<u32> {
        ++snapshot_reads;
        const auto value=cbuf_reader(bank,offset);
        if (!value) return {};
        return snapshot_reads>16 && offset==0xffc0U
            ? std::optional<u32>{0x100U} : value;
    };
    reject={};
    Require(!ResolveCaptureIndirectBranchesChecked(
                bad_source,bad_state,CaptureIndirectValueOrigin::GraphicsHeader,
                tail_reader,changing_table,&reject) &&
            bad_source.size()==source_motif.size() &&
            reject.kind==IndirectBranchRejectKind::CbufChanged &&
            reject.branch==3 && reject.entry==0 && reject.value==0x100U,
            "BRX changed guest CBUF between read and capture must roll back");
    bad_source=source_motif;
    bad_state=initial_capture;
    const auto throwing_table=[&](u32,u32)->std::optional<u32> {
        throw std::runtime_error("guest CBUF mapping changed");
    };
    reject={};
    Require(!ResolveCaptureIndirectBranchesChecked(
                bad_source,bad_state,CaptureIndirectValueOrigin::GraphicsHeader,
                tail_reader,throwing_table,&reject) &&
            bad_source.size()==source_motif.size() &&
            reject.kind==IndirectBranchRejectKind::Exception,
            "BRX throwing CBUF reader must roll back without publishing a shader");


    // GMMU 49-bit admission applies to every real source/CBUF read, not
    // just host-u64 overflow. A mock reader may claim that out-of-range
    // synthetic bytes are mapped; the capture must still refuse them.
    constexpr u64 GmmuLimit49=u64{1}<<49;
    Require(NativeGpuRange49(GmmuLimit49-16,16) &&
            !NativeGpuRange49(GmmuLimit49-16,17) &&
            !NativeGpuRange49(GmmuLimit49,1) &&
            !NativeGpuRange49(1,0) &&
            !NativeGpuRange49(~u64{0},16),
            "native shader GMMU reads enforce complete 49-bit range");
    MappedMemory edge_shader{};
    edge_shader.base=GmmuLimit49-0xa0U;
    edge_shader.data.resize(0x80U);
    edge_shader.data[0]=0x38;
    Push(edge_shader.data,pred_true|0x918U);
    Push(edge_shader.data,pred_true|0x94dU,0,exit_true);
    edge_shader.mapped_bytes=edge_shader.data.size();
    const auto valid_edge_shader=CaptureNativeGraphicsShader(
        edge_shader.base,4,Read,&edge_shader);
    Require(valid_edge_shader.Ready() &&
            valid_edge_shader.captured_native_bytes==2*sizeof(Instruction),
            "short native shader ending at top of 49-bit VA stays supported");
    edge_shader.base=GmmuLimit49-0x90U;
    const auto over_edge_shader=CaptureNativeGraphicsShader(
        edge_shader.base,4,Read,&edge_shader);
    Require(over_edge_shader.status==NativeCaptureStatus::Unmapped &&
            over_edge_shader.first_error_offset==0x90U &&
            over_edge_shader.image.code.empty(),
            "native shader rejects second instruction beyond 49-bit VA even if mock maps it");

    // Exercise the real checked capture/lowerer handoff. The native shader
    // has a tracked BRX at instruction 3, a first EXIT at 4, and a target
    // after that EXIT. The executing CBUF value remains an original guest PC.
    MappedMemory brx_memory{};
    brx_memory.data.resize(0x80);
    brx_memory.data[0]=0x38;
    Push(brx_memory.data,pred_true|0x817U|(4U<<16),15U,0x03800000U);
    Push(brx_memory.data,pred_true|0x819U|(5U<<16)|(4U<<24),2U,0x000006ffU);
    Push(brx_memory.data,pred_true|0xb82U|(6U<<16)|(5U<<24),
         (7U<<22)|(0xffc0U<<6),0x00000800U);
    Push(brx_memory.data,pred_true|0x949U|(6U<<24),0xffffffc0U,0x0383ffffU);
    Push(brx_memory.data,pred_true|0x94dU,0,exit_true);
    for(u32 i=0;i<4;++i) Push(brx_memory.data,pred_true|0x918U);
    Push(brx_memory.data,pred_true|0x947U,0xfffffff0U,0x0383ffffU);
    brx_memory.mapped_bytes=brx_memory.data.size();
    // A canonical IMNMX clamp-to-zero also encodes a valid ONE-entry
    // indirect CBUF table. The original two-entry minimum erroneously
    // refused this legitimate degenerate switch; the checked BRX still
    // compares the guest native PC and never jumps to its raw byte offset.
    auto single_brx_memory=brx_memory;
    // Instruction 0 IMNMX immediate bound changes from 15 to zero.
    for(u32 byte=0;byte<4;++byte)
        single_brx_memory.data[0x80+4+byte]=0;
    CbufFixture single_brx_cbuf{};
    single_brx_cbuf.entries[0]=0x40U; // code-relative native EXIT at index 4
    const auto single_brx=CaptureNativeGraphicsShaderChecked(
        single_brx_memory.base,4,Read,&single_brx_memory,
        ReadCheckedCbuf,&single_brx_cbuf);
    Require(single_brx.Ready() && single_brx.image.ValidForCompiler() &&
            single_brx.image.TranslateNativeAddress(4*16).has_value() &&
            single_brx_cbuf.reads>=3,
            "single-entry BRX table uses checked native PC and real lowered target");
    // A CBUF unmap must refuse the same shader; no bare Maxwell indirect
    // branch may run as a fallback for the missing one-element table.
    single_brx_cbuf.missing=true;
    const auto missing_single=CaptureNativeGraphicsShaderChecked(
        single_brx_memory.base,4,Read,&single_brx_memory,
        ReadCheckedCbuf,&single_brx_cbuf);
    Require(!missing_single.Ready() && missing_single.image.code.empty(),
            "single-entry BRX refuses missing CBUF mapping");
    single_brx_cbuf.missing=false;
    single_brx_cbuf.entries[0]=0x41U;
    const auto unaligned_single=CaptureNativeGraphicsShaderChecked(
        single_brx_memory.base,4,Read,&single_brx_memory,
        ReadCheckedCbuf,&single_brx_cbuf);
    Require(!unaligned_single.Ready() && unaligned_single.image.code.empty(),
            "single-entry BRX refuses misaligned guest native PC");
    CbufFixture stable_cbuf{};
    for(u32 i=0;i<stable_cbuf.entries.size();++i)
        stable_cbuf.entries[i]=i&1 ? 0x100U : 0x80U;
    auto header_brx_memory=brx_memory;
    const u32 header_brx_word=0xffffff40U; // index 3 base -0x80
    for(u32 i=0;i<4;++i)
        header_brx_memory.data[0x80+3*16+4+i]=
            static_cast<u8>(header_brx_word>>(i*8));
    const auto compiled_brx=CaptureNativeGraphicsShaderChecked(
        header_brx_memory.base,4,Read,&header_brx_memory,
        ReadCheckedCbuf,&stable_cbuf);
    Require(compiled_brx.Ready() &&
            compiled_brx.captured_native_bytes==10*sizeof(Instruction) &&
            compiled_brx.image.ValidForCompiler() &&
            compiled_brx.image.TranslateNativeAddress(8*16).has_value() &&
            stable_cbuf.reads>=3*stable_cbuf.entries.size(),
            "checked graphics BRX captures post-EXIT target and lowers dispatch");
    // Verify the code-relative convention independently. The BRX encoded
    // base (0, not -0x80) selects it even when every value is >= 0x80 and
    // a header-relative interpretation would also map inside the shader.
    for(u32 i=0;i<stable_cbuf.entries.size();++i)
        stable_cbuf.entries[i]=i&1 ? 0x90U : 0x80U;
    stable_cbuf.reads=0;
    const auto code_relative_brx=CaptureNativeGraphicsShaderChecked(
        brx_memory.base,4,Read,&brx_memory,ReadCheckedCbuf,&stable_cbuf);
    Require(code_relative_brx.Ready() &&
            code_relative_brx.captured_native_bytes==10*sizeof(Instruction) &&
            code_relative_brx.image.ValidForCompiler() &&
            code_relative_brx.image.TranslateNativeAddress(8*16).has_value() &&
            code_relative_brx.image.TranslateNativeAddress(9*16).has_value() &&
            code_relative_brx.image.diagnostic_cache_key!=
                compiled_brx.image.diagnostic_cache_key,
            "code-relative BRX uses its encoded base, never a guessed origin");
    // A long shader where both interpretations would be structurally valid
    // resolves deterministically from the BRX base instead of rejecting.
    MappedMemory long_brx_memory{};
    long_brx_memory.data.resize(0x80);
    long_brx_memory.data[0]=0x38;
    Push(long_brx_memory.data,pred_true|0x817U|(4U<<16),15U,0x03800000U);
    Push(long_brx_memory.data,pred_true|0x819U|(5U<<16)|(4U<<24),2U,0x000006ffU);
    Push(long_brx_memory.data,pred_true|0xb82U|(6U<<16)|(5U<<24),
         (7U<<22)|(0xffc0U<<6),0x00000800U);
    Push(long_brx_memory.data,pred_true|0x949U|(6U<<24),0xffffffc0U,0x0383ffffU);
    Push(long_brx_memory.data,pred_true|0x94dU,0,exit_true);
    for (u32 i=5;i<19;++i) {
        if (i==16 || i==17)
            Push(long_brx_memory.data,
                 pred_true|0x202U|(1U<<16),2U,15U<<8);
        else
            Push(long_brx_memory.data,pred_true|0x918U);
    }
    Push(long_brx_memory.data,pred_true|0x947U,0xfffffff0U,0x0383ffffU);
    long_brx_memory.mapped_bytes=long_brx_memory.data.size();
    for(u32 i=0;i<stable_cbuf.entries.size();++i)
        stable_cbuf.entries[i]=i&1 ? 0x110U : 0x100U;
    stable_cbuf.reads=0;
    const auto deterministic_brx=CaptureNativeGraphicsShaderChecked(
        long_brx_memory.base,4,Read,&long_brx_memory,
        ReadCheckedCbuf,&stable_cbuf);
    Require(deterministic_brx.Ready() &&
            deterministic_brx.captured_native_bytes==20*sizeof(Instruction) &&
            deterministic_brx.image.ValidForCompiler() &&
            deterministic_brx.image.TranslateNativeAddress(16*16).has_value() &&
            deterministic_brx.image.TranslateNativeAddress(17*16).has_value(),
            "code-relative BRX resolves deterministically when both origins map");
    for(u32 i=0;i<stable_cbuf.entries.size();++i)
        stable_cbuf.entries[i]=i&1 ? 0x90U : 0x80U;
    stable_cbuf.reads=0;
    const auto no_cbuf_brx=CaptureNativeGraphicsShader(
        brx_memory.base,4,Read,&brx_memory);
    Require(no_cbuf_brx.status==NativeCaptureStatus::UnresolvedIndirectBranch,
            "BRX without authenticated CBUF callback remains fail-closed");
    stable_cbuf.reads=0;
    stable_cbuf.mutate_between_reads=true;
    const auto racing_brx=CaptureNativeGraphicsShaderChecked(
        brx_memory.base,4,Read,&brx_memory,ReadCheckedCbuf,&stable_cbuf);
    Require(!racing_brx.Ready() && racing_brx.image.code.empty(),
            "CBUF remap between snapshot passes never publishes shader");
    stable_cbuf.mutate_between_reads=false;
    stable_cbuf.missing=true;
    const auto unmapped_brx=CaptureNativeGraphicsShaderChecked(
        brx_memory.base,4,Read,&brx_memory,ReadCheckedCbuf,&stable_cbuf);
    Require(!unmapped_brx.Ready() && unmapped_brx.image.code.empty(),
            "missing native CBUF bank prevents indirect shader publication");
    stable_cbuf.missing=false;
    stable_cbuf.throw_reader=true;
    const auto throwing_brx=CaptureNativeGraphicsShaderChecked(
        brx_memory.base,4,Read,&brx_memory,ReadCheckedCbuf,&stable_cbuf);
    Require(!throwing_brx.Ready() && throwing_brx.image.code.empty(),
            "throwing CBUF callback cannot escape GPU capture or expose partial image");
    stable_cbuf.throw_reader=false;
    // A shader rewrite after its initial read but before pipeline
    // publication must fail even if the checked CBUF table is unchanged.
    MutatingGpuRead modified_code{&brx_memory,brx_memory.base+0x80U,16U};
    const auto changed_shader=CaptureNativeGraphicsShaderChecked(
        brx_memory.base,4,ReadMutatingGpu,&modified_code,
        ReadCheckedCbuf,&stable_cbuf);
    Require(changed_shader.status==NativeCaptureStatus::TranslationFailed &&
            changed_shader.first_error_offset==0x80U &&
            changed_shader.image.code.empty() &&
            modified_code.watch_hits>=2,
            "BRX rechecks all native source words after CBUF resolution");
    MutatingGpuRead modified_header{&brx_memory,brx_memory.base,0x80U};
    const auto changed_header=CaptureNativeGraphicsShaderChecked(
        brx_memory.base,4,ReadMutatingGpu,&modified_header,
        ReadCheckedCbuf,&stable_cbuf);
    Require(changed_header.status==NativeCaptureStatus::TranslationFailed &&
            changed_header.image.code.empty() &&
            modified_header.watch_hits>=2,
            "BRX rechecks graphics SPH bytes before image publication");

    // Headerless compute BRX uses the same verified jump-table snapshot,
    // but only code-relative targets exist: there is no 0x80 graphics SPH.
    // The original compute entrypoint stays fail-closed without CBUF words.
    MappedMemory compute_brx{};
    Push(compute_brx.data,pred_true|0x817U|(4U<<16),15U,0x03800000U);
    Push(compute_brx.data,pred_true|0x819U|(5U<<16)|(4U<<24),2U,0x000006ffU);
    Push(compute_brx.data,pred_true|0xb82U|(6U<<16)|(5U<<24),
         (7U<<22)|(0xffc0U<<6),0x00000800U);
    Push(compute_brx.data,pred_true|0x949U|(6U<<24),0xffffffc0U,0x0383ffffU);
    Push(compute_brx.data,pred_true|0x94dU,0,exit_true);
    for(u32 i=0;i<4;++i) Push(compute_brx.data,pred_true|0x918U);
    Push(compute_brx.data,pred_true|0x947U,0xfffffff0U,0x0383ffffU);
    compute_brx.mapped_bytes=compute_brx.data.size();
    CbufFixture compute_cbuf{};
    for(u32 i=0;i<compute_cbuf.entries.size();++i)
        compute_cbuf.entries[i]=i&1 ? 9U*16U : 1U*16U;
    const auto compute_checked=CaptureNativeComputeShaderChecked(
        compute_brx.base,Read,&compute_brx,ReadCheckedCbuf,&compute_cbuf);
    Require(compute_checked.Ready() &&
            compute_checked.captured_native_bytes==10*sizeof(Instruction) &&
            compute_checked.image.ValidForCompiler() &&
            compute_checked.image.native_stage==
                static_cast<u32>(Shader::Stage::Compute) &&
            compute_checked.image.TranslateNativeAddress(8*16).has_value() &&
            compute_cbuf.reads>=3*compute_cbuf.entries.size(),
            "checked compute BRX captures code-relative table and lowers dispatch");
    compute_cbuf.missing=true;
    const auto compute_missing=CaptureNativeComputeShaderChecked(
        compute_brx.base,Read,&compute_brx,ReadCheckedCbuf,&compute_cbuf);
    Require(!compute_missing.Ready() && compute_missing.image.code.empty(),
            "compute BRX refuses missing QMD CBUF mapping");
    compute_cbuf.missing=false;
    compute_cbuf.entries[1]=0x91U;
    const auto compute_bad=CaptureNativeComputeShaderChecked(
        compute_brx.base,Read,&compute_brx,ReadCheckedCbuf,&compute_cbuf);
    Require(!compute_bad.Ready() && compute_bad.image.code.empty(),
            "compute BRX refuses misaligned native PC target");
    Require(!CaptureNativeComputeShaderChecked(
                compute_brx.base,Read,&compute_brx,nullptr,&compute_cbuf).Ready(),
            "compute BRX refuses null authenticated CBUF callback");
    const auto compute_legacy=CaptureNativeComputeShader(
        compute_brx.base,Read,&compute_brx);
    Require(compute_legacy.status==NativeCaptureStatus::UnresolvedIndirectBranch &&
            compute_legacy.first_error_offset==3*16 &&
            compute_legacy.failed_lowering_instruction.has_value() &&
            (*compute_legacy.failed_lowering_instruction)[0]==
                (pred_true|0x949U|(6U<<24)) &&
            compute_legacy.image.code.empty(),
            "compute BRX without authenticated CBUF callback remains fail-closed");

    // A computed switch inside a BSSY/BSYNC scope is valid when every
    // dispatch target stays inside that scope; the join is still executed.
    {
        auto scoped_brx = [&] {
            MappedMemory m{};
            // BSSY B0 targets the instruction after BSYNC at index 10.
            Push(m.data,pred_true|0x945U,10U*16U,0x03800000U);
            Push(m.data,pred_true|0x817U|(4U<<16),15U,0x03800000U);
            Push(m.data,pred_true|0x819U|(5U<<16)|(4U<<24),2U,0x000006ffU);
            Push(m.data,pred_true|0xb82U|(6U<<16)|(5U<<24),
                 (7U<<22)|(0xffc0U<<6),0x00000800U);
            Push(m.data,pred_true|0x949U|(6U<<24),0xffffffb0U,0x0383ffffU);
            Push(m.data,pred_true|0x94dU,0,exit_true);
            for(u32 i=0;i<4;++i) Push(m.data,pred_true|0x918U);
            Push(m.data,pred_true|0x941U,0,0x03800000U);
            Push(m.data,pred_true|0x947U,0xfffffff0U,0x0383ffffU);
            m.mapped_bytes=m.data.size();
            return m;
        };
        auto scoped=scoped_brx();
        CbufFixture scoped_cbuf{};
        for(u32 i=0;i<scoped_cbuf.entries.size();++i)
            scoped_cbuf.entries[i]=i&1 ? 9U*16U : 1U*16U;
        const auto scoped_checked=CaptureNativeComputeShaderChecked(
            scoped.base,Read,&scoped,ReadCheckedCbuf,&scoped_cbuf);
        Require(scoped_checked.Ready() &&
                scoped_checked.image.ValidForCompiler() &&
                scoped_checked.image.TranslateNativeAddress(1*16).has_value() &&
                scoped_checked.image.TranslateNativeAddress(9*16).has_value() &&
                scoped_checked.image.TranslateNativeAddress(10*16).has_value(),
                "BRX inside BSSY scope lowers when every target stays inside the scope");
        for(u32 i=0;i<scoped_cbuf.entries.size();++i)
            scoped_cbuf.entries[i]=i&1 ? 11U*16U : 1U*16U;
        const auto escaped=CaptureNativeComputeShaderChecked(
            scoped.base,Read,&scoped,ReadCheckedCbuf,&scoped_cbuf);
        Require(!escaped.Ready() && escaped.image.code.empty(),
                "BRX target leaving its BSSY scope remains fail-closed");
    }
    // Full-mask WARPSYNC inside a scope is a convergence hint, not a reason
    // to drop the shader; Eden executes the lanes as written.
    {
        MappedMemory warpsync{};
        Push(warpsync.data,pred_true|0x945U,2U*16U,0x03800000U);
        Push(warpsync.data,0x7948U,0xffffffffU,0x03800000U);
        Push(warpsync.data,pred_true|0x941U,0,0x03800000U);
        Push(warpsync.data,pred_true|0x94dU,0,exit_true);
        warpsync.mapped_bytes=warpsync.data.size();
        const auto warpsync_checked=CaptureNativeComputeShader(
            warpsync.base,Read,&warpsync);
        Require(warpsync_checked.Ready() &&
                warpsync_checked.image.ValidForCompiler(),
                "full-mask WARPSYNC inside a BSSY scope lowers as a convergence hint");
    }
    // Only the full-warp mask is a convergence hint for independent lanes.
    // A partial-mask WARPSYNC must stay fail-closed.
    {
        MappedMemory partial{};
        Push(partial.data,pred_true|0x945U,2U*16U,0x03800000U);
        Push(partial.data,0x7948U,1U,0x03800000U);
        Push(partial.data,pred_true|0x941U,0,0x03800000U);
        Push(partial.data,pred_true|0x94dU,0,exit_true);
        partial.mapped_bytes=partial.data.size();
        const auto partial_checked=CaptureNativeComputeShader(partial.base,Read,&partial);
        Require(!partial_checked.Ready() && partial_checked.image.code.empty(),
                "partial-mask WARPSYNC remains fail-closed");
    }
    const auto lower_compute_sequence =
        [&](const std::vector<std::array<u32, 4>>& sequence, const char* why) {
            MappedMemory fixture{};
            for (const auto& insn : sequence)
                Push(fixture.data, insn[0], insn[1], insn[2], insn[3]);
            Push(fixture.data, pred_true | 0x94dU, 0, exit_true);
            fixture.mapped_bytes = fixture.data.size();
            auto lowered = CaptureNativeComputeShader(fixture.base, Read, &fixture);
            Require(lowered.Ready() && lowered.image.ValidForCompiler(), why);
            return std::move(lowered.image);
        };
    const auto maxwell_has = [](const auto& image, u64 mask, u64 value) {
        for (u32 address = image.first_instruction_address;
             address < image.instruction_end_address; address += 8) {
            const auto word = image.ReadMaxwellInstruction(address);
            if (word && (*word & mask) == value) return true;
        }
        return false;
    };
    // Recent Ampere AOFFI forms (word2 bit 76) lower into Maxwell's packed
    // signed-offset encodings instead of being rejected.
    const std::array<u32, 4> tex_aoffi_words{
        0xB60U | pred_true, 4U | (1U << 29),
        2U | 0xF00U | (1U << 12) | (7U << 17), 0U};
    const auto tex_aoffi = lower_compute_sequence({tex_aoffi_words},
                                                  "Ampere 0xb60 2D AOFFI lowers");
    Require(maxwell_has(tex_aoffi, 0xff00000000000000ULL | (1ULL << 54),
                        0xc000000000000000ULL | (1ULL << 54)),
            "Ampere 0xb60 AOFFI reaches Maxwell TEX with offset bit");
    const std::array<u32, 4> tld4_aoffi_words{
        0xB63U | pred_true, 4U | (1U << 29),
        2U | 0xF00U | (1U << 12) | (7U << 17), 0U};
    const auto tld4_aoffi = lower_compute_sequence({tld4_aoffi_words},
                                                   "Ampere 0xb63 2D AOFFI lowers");
    Require(maxwell_has(tld4_aoffi, 0xff00000000000000ULL | (1ULL << 51),
                        0xdf00000000000000ULL | (1ULL << 51)),
            "Ampere 0xb63 AOFFI reaches Maxwell TLD4S with offset bit");
    const std::array<u32, 4> tld_aoffi_words{
        0xB66U | pred_true, 4U | (1U << 29),
        2U | 0xF00U | (1U << 12) | (7U << 17) | (1U << 23), 0U};
    const auto tld_aoffi = lower_compute_sequence({tld_aoffi_words},
                                                  "Ampere 0xb66 2D AOFFI lowers");
    Require(maxwell_has(tld_aoffi,
                        0xff00000000000000ULL | (0xfULL << 53),
                        0xda00000000000000ULL | (4ULL << 53)),
            "Ampere 0xb66 AOFFI reaches Maxwell TLDS paired-offset encoding");
    const std::array<u32, 4> txd_aoffi_words{
        0xB6CU | pred_true | (2U << 24), 1U << 29,
        2U | 0xF00U | (1U << 12) | (7U << 17) | (1U << 20), 0U};
    const auto txd_aoffi = lower_compute_sequence({txd_aoffi_words},
                                                  "Ampere 0xb6c 2D AOFFI lowers");
    Require(maxwell_has(txd_aoffi, 0xff00000000000000ULL | (1ULL << 35),
                        0xde00000000000000ULL | (1ULL << 35)),
            "Ampere 0xb6c AOFFI reaches Maxwell TXD with offset bit");
    // Authentic Ampere shared/local spills lower to Maxwell STS/LDS/STL/LDL.
    {
        MappedMemory spill_mem{};
        Push(spill_mem.data, pred_true | 0x388U | (255U << 24), 1U, 4U << 9);
        Push(spill_mem.data, pred_true | 0x984U | (2U << 16) | (255U << 24), 0U, 4U << 9);
        Push(spill_mem.data, pred_true | 0x387U | (255U << 24), 2U, 0x00100800U);
        Push(spill_mem.data, pred_true | 0x983U | (3U << 16) | (255U << 24), 0U, 0x00100800U);
        Push(spill_mem.data, pred_true | 0x94dU, 0, exit_true);
        spill_mem.mapped_bytes = spill_mem.data.size();
        const auto spill_checked = CaptureNativeComputeShader(spill_mem.base, Read, &spill_mem);
        Require(spill_checked.Ready() && spill_checked.image.ValidForCompiler(),
                "native STS/LDS/STL/LDL spill sequence lowers");
        constexpr u64 width_mask = 0xfff8000000000000ULL;
        Require(maxwell_has(spill_checked.image, width_mask,
                            0xef58000000000000ULL) &&
                maxwell_has(spill_checked.image, width_mask,
                            0xef48000000000000ULL) &&
                maxwell_has(spill_checked.image, width_mask,
                            0xef50000000000000ULL) &&
                maxwell_has(spill_checked.image, width_mask,
                            0xef40000000000000ULL),
                "native STS/LDS/STL/LDL lower to Maxwell memory operations");
    }

    mem.data.resize(0x80);
    Push(mem.data,pred_true|0xfff);
    Push(mem.data,pred_true|0x94d,0,exit_true);
    mem.mapped_bytes=mem.data.size();
    auto unsupported=CaptureNativeGraphicsShader(mem.base,4,Read,&mem);
    Require(unsupported.status==NativeCaptureStatus::TranslationFailed &&
            unsupported.image.code.empty() &&
            unsupported.failed_lowering_instruction.has_value() &&
            (*unsupported.failed_lowering_instruction)[0] == (pred_true|0xfff) &&
            (*unsupported.failed_lowering_instruction)[1] == 0 &&
            (*unsupported.failed_lowering_instruction)[2] == 0 &&
            (*unsupported.failed_lowering_instruction)[3] == 0,
            "unrecognized native opcodes fail closed with original instruction");

    // P2.4: the *real GMMU capture* must admit a legal Compute shader
    // crossing the former 4096-instruction clamp, reauthenticate its
    // original bytes, and deliver a compiler-eligible Maxwell image.
    mem.data.resize(0x80);
    for (u32 index = 0; index < 4096; ++index)
        Push(mem.data, pred_true | 0x918);
    Push(mem.data, pred_true | 0x94d, 0, exit_true);
    mem.mapped_bytes = mem.data.size();
    const auto complete_4097 = CaptureNativeComputeShader(
        mem.base + 0x80, Read, &mem);
    Require(complete_4097.Ready() &&
            complete_4097.captured_native_bytes == 4097 * 16 &&
            complete_4097.image.ValidForCompiler() &&
            complete_4097.ComputeSourceMatches(mem.base + 0x80, Read, &mem),
            "4097-instruction real Compute shader traverses capture/image/SSBO source replay");
    mem.data[0x80 + 4096 * 16] ^= 1U;
    Require(!complete_4097.ComputeSourceMatches(mem.base + 0x80, Read, &mem),
            "large Compute shader checks last instruction after translation");
    mem.data.resize(0x80);
    for (u32 index = 0; index < 65536; ++index)
        Push(mem.data, pred_true | 0x918);
    mem.mapped_bytes = mem.data.size();
    const auto unterminated = CaptureNativeGraphicsShader(mem.base, 4, Read, &mem);
    Require(unterminated.status == NativeCaptureStatus::NoTerminator &&
            unterminated.captured_native_bytes == 65536 * 16 &&
            unterminated.image.code.empty(),
            "full supported shader window without EXIT cannot fabricate a valid image");
    Require(CaptureNativeGraphicsShader(mem.base,4,nullptr,&mem).status==
                NativeCaptureStatus::InvalidInput,
            "null memory reader must fail before any guest access");
    Require(CaptureNativeGraphicsShader(std::numeric_limits<u64>::max()-10,4,Read,&mem).status==
                NativeCaptureStatus::InvalidInput,
            "GPU address arithmetic overflow rejected before guest access");
    // A mapped long shader spans several 4 KiB GMMU pages. The coherent
    // reader should batch operations within each page without changing the
    // exact native instruction stream or consuming memory beyond termination.
    MappedMemory long_shader{};
    long_shader.base=0x200000;
    long_shader.data.resize(0x80);
    for (u32 index=0;index<512;++index)
        Push(long_shader.data,pred_true|0x918);
    Push(long_shader.data,pred_true|0x94d,0,exit_true);
    long_shader.mapped_bytes=long_shader.data.size();
    const auto long_result=CaptureNativeComputeShader(
        long_shader.base+0x80,Read,&long_shader);
    Require(long_result.Ready() &&
            long_result.captured_native_bytes==513*16 &&
            long_shader.reads < 20,
            "long native shaders use bounded coherent GPU page reads");
    // A reader that only accepts 16-byte accesses must still work exactly.
    long_shader.reads=0;
    long_shader.reject_batch=true;
    const auto non_batched=CaptureNativeComputeShader(
        long_shader.base+0x80,Read,&long_shader);
    Require(non_batched.Ready() &&
            non_batched.image.diagnostic_cache_key==
                long_result.image.diagnostic_cache_key &&
            long_shader.reads >= 513,
            "failed page prefetch falls back to exact mapped instruction reads");
    // A speculative 4-KiB batch reader may throw while an exact
    // 16-byte instruction reader remains valid. Retry the exact reads
    // rather than converting a valid shader into a false GPU mapping fault.
    long_shader.reject_batch=false;
    long_shader.throw_on_batch=true;
    long_shader.reads=0;
    const auto throwing_batch=CaptureNativeComputeShader(
        long_shader.base+0x80,Read,&long_shader);
    Require(throwing_batch.Ready() &&
            throwing_batch.image.diagnostic_cache_key==
                long_result.image.diagnostic_cache_key &&
            long_shader.reads>=513,
            "throwing prefetch falls back to exact per-instruction reads");
    long_shader.throw_on_batch=false;
    // Last instruction missing: the status and byte-accurate fault offset
    // must match the historical per-instruction implementation.
    long_shader.reject_batch=false;
    long_shader.reads=0;
    long_shader.mapped_bytes-=16;
    const auto end_fault=CaptureNativeComputeShader(
        long_shader.base+0x80,Read,&long_shader);
    Require(end_fault.status==NativeCaptureStatus::Unmapped &&
            end_fault.first_error_offset==512*16 &&
            end_fault.image.code.empty(),
            "partial final page returns the original unmapped shader offset");
    std::puts("NS2 mapped native shader capture: PASS (no PS5 game execution)");
}
