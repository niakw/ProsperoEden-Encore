// SPDX-License-Identifier: GPL-3.0-or-later
// Host-only Ampere -> real Maxwell CFG -> optimized IR -> SPIR-V emission.
// Synthetic shader only; not a Vulkan pipeline or a PS5 execution test.
#include <array>
#include <algorithm>
#include <cstring>
#include <cstdio>
#include <cstdlib>
#include <fstream>
#include <initializer_list>
#include <memory>
#include <string>
#include <tuple>
#include <spirv/unified1/GLSL.std.450.h>
#include <spirv/unified1/spirv.hpp>
#include <vector>
#define CANNOT_EXPLICITLY_INSTANTIATE
#include "common/settings.h"
#include "shader_recompiler/frontend/ampere/renderer_spirv_bridge.h"
#include "shader_recompiler/frontend/ampere/lower_bridge.h"
#include "shader_recompiler/frontend/maxwell/translate/impl/impl.h"
#include "shader_recompiler/frontend/ampere/native_qmd_compute_environment.h"
#include "shader_recompiler/frontend/ampere/native_indirect_cbuf.h"
#include "shader_recompiler/frontend/ampere/native_atomic_span.h"
#include "shader_recompiler/frontend/ir/modifiers.h"
#include "shader_recompiler/backend/spirv/emit_spirv.h"
#include "shader_recompiler/object_pool.h"
#include "video_core/ns2_shader_spirv_compile.h"
#include "core/hle/service/nvdrv/devices/native_gpu_process_registry.h"
#include "shader_recompiler/frontend/ampere/ir_bridge.h"
#include "shader_recompiler/host_translate_info.h"
#include "shader_recompiler/ir_opt/passes.h"
#include "shader_recompiler/profile.h"
#include "shader_recompiler/runtime_info.h"

namespace Settings { Values values{}; }
using namespace Shader::Ampere;
static void Require(bool ok, const char* why) {
    if (!ok) { std::fprintf(stderr, "NS2 SPIR-V: %s\n", why); std::exit(1); }
}
static bool DrawTimeHandleProgram(const Shader::Info& info) {
    if (info.texture_descriptors.size()!=1) return false;
    const auto& d=info.texture_descriptors[0];
    return d.handle_program!=~0U && !d.has_secondary && d.count==1 &&
           d.handle_program<info.handle_programs.size() &&
           !info.handle_programs[d.handle_program].empty();
}
static bool DrawTimeUnknownRejection(const std::exception& e) {
    return std::string(e.what()).find("unknown for a draw-time handle program") != std::string::npos;
}

struct SyntheticSource final : Shader::Environment {
    explicit SyntheticSource(Shader::Stage stage_=Shader::Stage::VertexB, bool native=false) {
        stage=stage_; start_address=0; has_native_instructions=native;
    }
    u64 ReadInstruction(u32) override { std::abort(); }
    bool distinguish_texture_handles{};
    bool reject_cbuf_reads{};
    std::optional<u32> forbidden_texture_cbuf_bank{};
    u32 ReadCbufValue(u32 bank,u32 offset) override {
        Require(!reject_cbuf_reads, "literal texture handle read from a CBUF");
        Require(!forbidden_texture_cbuf_bank || bank != *forbidden_texture_cbuf_bank,
                "discarded texture handle source was read");
        return distinguish_texture_handles ? offset : 0;
    }
    Shader::TextureType texture_type{};
    Shader::TexturePixelFormat texture_format{};
    Shader::TextureType ReadTextureType(u32 handle) override {
        if (distinguish_texture_handles && handle == 496U) return Shader::TextureType::Buffer;
        return texture_type;
    }
    Shader::TexturePixelFormat ReadTexturePixelFormat(u32) override { return texture_format; }
    bool IsTexturePixelFormatInteger(u32) override { return false; }
    u32 ReadViewportTransformState() override { return 0; }
    u32 texture_bound_buffer{};
    u32 TextureBoundBuffer() const override { return texture_bound_buffer; }
    u32 local_size{};
    u32 local_high_size{};
    u32 LocalMemorySize() const override { return local_size; }
    u32 LocalMemoryHighSize() const override { return local_high_size; }
    u32 SharedMemorySize() const override { return 0; }
    std::array<u32,3> WorkgroupSize() const override {
        return stage == Shader::Stage::Compute ?
            std::array<u32,3>{2,4,8} : std::array<u32,3>{};
    }
    bool HasHLEMacroState() const override { return false; }
    std::optional<Shader::ReplaceConstant> GetReplaceConstBuffer(u32,u32) override { return {}; }
    void Dump(u64,u64) override { std::abort(); }
    void SetIndexedOutputMap(size_t generic, u8 mask) {
        Require(generic < 32, "indexed output map overflow");
        auto& byte = sph.vtg.omap_generic_vector[generic / 2];
        const unsigned shift = static_cast<unsigned>(generic % 2) * 4U;
        byte = static_cast<u8>((byte & ~(0xfU << shift)) | ((mask & 0xfU) << shift));
    }
};
static void Emit(std::vector<u8>& out,u32 a,u32 b=0,u32 c=0,u32 d=0) {
    for (u32 w:{a,b,c,d})
        for (u32 shift=0;shift<32;shift+=8) out.push_back(static_cast<u8>(w>>shift));
}
namespace Kernel { class KProcess {}; }
namespace VideoCommon {
// Host-only link stand-in for the real GMMU reader. The actual compiled
// integration test below directly supplies a bounded fake guest reader.
bool ReadNs2GpuShader(void*, u64, void*, std::size_t) { return false; }
}
struct GuestFixture {
    std::vector<u8> bytes;
    u64 address{0x100000};
    std::size_t reads{};
    Kernel::KProcess* unregister_on_read{};
};
static bool ReadGuest(void* ptr,u64 address,void* output,std::size_t count) {
    auto& fixture=*static_cast<GuestFixture*>(ptr);
    ++fixture.reads;
    if (address<fixture.address) return false;
    const u64 offset=address-fixture.address;
    if (offset>fixture.bytes.size() || count>fixture.bytes.size()-offset)
        return false;
    std::memcpy(output,fixture.bytes.data()+offset,count);
    if (fixture.unregister_on_read) {
        auto* process=fixture.unregister_on_read;
        fixture.unregister_on_read=nullptr;
        Service::Nvidia::Devices::NativeGpuProcessRegistry::Instance().Unregister(process);
    }
    return true;
}
// Exercise the real IR instruction owners used by the QMD3 Compute bridge.
// These are not models of the metadata algorithm: Normalize inspects the
// actual BasicBlock and OpCode/Value objects later passed to SPIR-V.
static void CheckNativeQmdIndirectCbufIR() {
    // This shader compiler is shared with NS1. An opt-in Ampere compilation
    // must restore its thread-local mode on normal, nested and early return.
    Require(!NativeSpirvCbufBoundsActive(), "native CBUF mode leaked into NS1");
    {
        NativeSpirvCbufBoundsScope native;
        Require(NativeSpirvCbufBoundsActive(), "native CBUF mode not enabled");
        {
            NativeSpirvCbufBoundsScope nested;
            Require(NativeSpirvCbufBoundsActive(), "nested native CBUF lost mode");
        }
        Require(NativeSpirvCbufBoundsActive(), "native CBUF nested scope leaked");
    }
    Require(!NativeSpirvCbufBoundsActive(), "native CBUF mode not restored");
    const auto run = [](u32 enabled_mask, bool indirect_bank, bool indirect_offset,
                        u32 bank, u32 byte_offset, bool expected_ok,
                        u32 expected_size) {
        Shader::ObjectPool<Shader::IR::Inst> inst_pool{16};
        Shader::IR::Block block{inst_pool};
        Shader::IR::Program program{};
        program.stage = Shader::Stage::Compute;
        program.blocks.push_back(&block);
        program.info.uses_cbuf_indirect = true;
        for (u32 index = 0; index < Shader::Info::MAX_INDIRECT_CBUFS; ++index) {
            program.info.constant_buffer_descriptors.push_back({index, 1});
            program.info.constant_buffer_mask |= u32{1} << index;
            program.info.constant_buffer_used_sizes[index] = 0x10000U;
        }
        Shader::IR::Value index_value{bank};
        Shader::IR::Value offset_value{byte_offset};
        if (indirect_bank) {
            block.AppendNewInst(Shader::IR::Opcode::IAdd32,
                {Shader::IR::Value{u32{0}}, Shader::IR::Value{u32{1}}});
            index_value = Shader::IR::Value{&block.back()};
        }
        if (indirect_offset) {
            block.AppendNewInst(Shader::IR::Opcode::IAdd32,
                {Shader::IR::Value{u32{0}}, Shader::IR::Value{u32{48}}});
            offset_value = Shader::IR::Value{&block.back()};
        }
        block.AppendNewInst(Shader::IR::Opcode::GetCbufU32,
                            {index_value, offset_value});
        const bool accepted = NormalizeNativeQmdIndirectCbufIR(program, enabled_mask);
        Require(accepted == expected_ok, "IR bank/offset admission mismatch");
        if (!accepted) return;
        Require(program.info.constant_buffer_mask == enabled_mask,
                "IR reflection dropped or fabricated a QMD3 bank");
        u32 seen{};
        for (const auto& desc : program.info.constant_buffer_descriptors) {
            Require(desc.index < 8 && desc.count == 1 &&
                    (enabled_mask & (u32{1} << desc.index)) &&
                    !(seen & (u32{1} << desc.index)),
                    "IR generated an invalid native CBUF descriptor");
            seen |= u32{1} << desc.index;
            Require(program.info.constant_buffer_used_sizes[desc.index] == expected_size,
                    "IR shortened a dynamic CBUF offset or miscomputed static extent");
        }
        Require(seen == enabled_mask, "IR omitted an enabled sparse bank");
    };
    constexpr u32 sparse = (1U << 0) | (1U << 3) | (1U << 7);
    run(sparse, true, false, 0, 28, true, 32);
    run(sparse, true, false, 0, 0xfffc, true, 0x10000);
    run(sparse, true, false, 0, 0xffff, false, 0); // U32 overreads 64 KiB
    run(sparse, true, true, 0, 0, true, 0x10000);
    run(sparse, false, false, 1, 28, false, 0);
    run(sparse, true, false, 0, 0x10000, false, 0);
    run(0, true, false, 0, 28, false, 0);
    // A stale compiler reflection flag cannot conceal a real dynamically
    // selected bank. Otherwise SPIR-V would call an uninitialized indirect
    // CBUF accessor after metadata normalization.
    const auto non_indirect = [&](bool dynamic_bank, bool dynamic_offset,
                                  u32 bank, u32 offset, u32 enabled_mask,
                                  bool accepted) {
        Shader::ObjectPool<Shader::IR::Inst> pool{8};
        Shader::IR::Block block{pool};
        Shader::IR::Program program{};
        program.stage=Shader::Stage::Compute;
        program.blocks.push_back(&block);
        program.info.uses_cbuf_indirect=false;
        program.info.constant_buffer_mask=1;
        program.info.constant_buffer_descriptors.push_back({0,1});
        Shader::IR::Value bank_arg{bank};
        Shader::IR::Value offset_arg{offset};
        if(dynamic_bank) {
            block.AppendNewInst(Shader::IR::Opcode::IAdd32,
                                {Shader::IR::Value{u32{0}},
                                 Shader::IR::Value{u32{1}}});
            bank_arg=Shader::IR::Value{&block.back()};
        }
        if(dynamic_offset) {
            block.AppendNewInst(Shader::IR::Opcode::IAdd32,
                                {Shader::IR::Value{u32{0}},
                                 Shader::IR::Value{u32{16}}});
            offset_arg=Shader::IR::Value{&block.back()};
        }
        block.AppendNewInst(Shader::IR::Opcode::GetCbufU32,
                            {bank_arg,offset_arg});
        Require(NormalizeNativeQmdIndirectCbufIR(program,enabled_mask)==accepted,
                "non-indirect reflection must match actual CBUF selector and 64-KiB bounds");
        if (accepted) {
            const u32 expected=dynamic_offset ? 0x10000U : NativeQmdStaticCbufReadExtent(offset);
            if (program.info.constant_buffer_used_sizes[0] != expected)
                std::fprintf(stderr, "CBUF bank=%u offset=%x dynamic=%d actual=%u expected=%u\n", bank,offset,dynamic_offset,program.info.constant_buffer_used_sizes[0],expected);
            Require(program.info.constant_buffer_used_sizes[0]==expected,
                    "direct QMD3 CBUF read must require the real source extent");
        }
    };
    non_indirect(false,false,0,0,1,true);
    non_indirect(false,true,0,0,1,true);
    non_indirect(true,false,0,0,1,false);
    non_indirect(false,false,8,0,1,false);
    non_indirect(false,false,0,0x10000U,1,false);
    non_indirect(false,false,0,0,2,false);
    non_indirect(false,false,1,0,3,false); // enabled, but NOT reflected
    non_indirect(false,false,0,0xfffc,1,true); // last aligned U32
    non_indirect(false,false,0,0xffff,1,false); // U32 crosses 64-KiB
    non_indirect(false,false,1,16,1,false); // unreflected bank
    std::puts("NS2 QMD3 real IR CBUF sparse/static/dynamic admission: PASS");
}
// P2.3: construct the actual Compute IR used by the native QMD3 binder
// and submit it to the production SPIR-V emitter, not a handwritten SPV.
// Every one of the seven existing float CAS paths must emit valid Vulkan
// modules, not merely compile the emitter's C++ owner.
// P2.3: drive the real SPIR-V emitter through a malformed native IR bank.
// A QMD3 has eight CBUFs; shared NS1's larger uniform table is not an
// excuse to access a missing reflected bank or an invalid array slot.
// Real production IR pass: only a native Fragment's known zero dither bias
// may be stripped from float-bit values (including fully proven Phi inputs).
// Wrong stage, operand order, source type or bank offset must stay unchanged.
static void VerifyNativeFragmentBlitIntegerBias() {
    using namespace Shader;
    using IR::Opcode;
    using IR::Value;
    const auto check = [](bool native, bool float_source, bool subtract,
                          bool bias_first, u32 offset, bool phi,
                          bool mixed_phi, bool expected) {
        ObjectPool<IR::Inst> pool{32};
        IR::Block block{pool};
        IR::Program program{};
        program.stage = Stage::Fragment;
        program.blocks.push_back(&block);
        program.post_order_blocks.push_back(&block);
        block.AppendNewInst(Opcode::GetCbufU32, {Value{17U}, Value{offset}});
        const Value bias{&block.back()};
        Value float_bits{};
        IR::Block incoming_left{pool};
        IR::Block incoming_right{pool};
        if (phi) {
            program.blocks.push_back(&incoming_left);
            program.blocks.push_back(&incoming_right);
            program.post_order_blocks.push_back(&incoming_left);
            program.post_order_blocks.push_back(&incoming_right);
            incoming_left.AppendNewInst(Opcode::BitCastU32F32, {Value{1.0f}});
            const Value first{&incoming_left.back()};
            incoming_right.AppendNewInst(Opcode::BitCastU32F32, {Value{0.5f}});
            const Value second{&incoming_right.back()};
            incoming_left.AddBranch(&block);
            incoming_right.AddBranch(&block);
            // Phi is variable-arity: build the real SSA incoming edges,
            // not AppendNewInst(Phi, {arg0, arg1}), whose arity is zero.
            block.AppendNewInst(Opcode::Phi, {});
            auto& merge = block.back();
            merge.SetFlags(IR::Type::U32);
            merge.AddPhiOperand(&incoming_left, first);
            merge.AddPhiOperand(&incoming_right,
                                mixed_phi ? Value{42U} : second);
            float_bits = Value{&merge};
        } else {
            block.AppendNewInst(Opcode::BitCastU32F32, {Value{1.0f}});
            float_bits = Value{&block.back()};
        }
        const Value other = float_source ? float_bits : Value{42U};
        block.AppendNewInst(subtract ? Opcode::ISub32 : Opcode::IAdd32,
                            {bias_first ? bias : other, bias_first ? other : bias});
        IR::Inst* const arithmetic = &block.back();
        block.AppendNewInst(Opcode::BitCastF32U32, {Value{arithmetic}});
        IR::Inst* const cast = &block.back();
        SyntheticSource env{Stage::Fragment, native};
        Optimization::BlitConstantsPass(env, program);
        const bool stripped = cast->Arg(0).TryInstRecursive() != arithmetic;
        Require(stripped == expected,
                "native fragment blit dither bias changed an unproven integer path");
        if (expected) {
            Require(cast->Arg(0).TryInstRecursive() == other.TryInstRecursive(),
                    "blit dither did not preserve original float bits");
        }
    };
    check(true, true, false, false, 0x10U, false, false, true);
    check(true, true, false, true,  0x14U, false, false, true);
    check(true, true, true,  false, 0x18U, false, false, true);
    check(true, true, true,  true,  0x18U, false, false, false);
    check(false,true, false, false, 0x10U, false, false, false);
    check(true, false,false, false, 0x10U, false, false, false);
    check(true, true, false, false, 0x04U, false, false, false);
    check(true, true, false, false, 0x20U, false, false, false);
    check(true, true, false, false, 0x10U, true,  false, true);
    check(true, true, false, false, 0x10U, true,  true,  false);
    std::puts("NS2 active fragment blit float-bit/dither Phi and negative controls: PASS");
}

static void VerifyNativeCbufBankRefusal() {
    for (const u32 bank : {7U, 8U, 255U}) {
        Shader::ObjectPool<Shader::IR::Inst> pool{8};
        Shader::IR::Block block{pool};
        Shader::IR::Program program{};
        program.stage = Shader::Stage::Compute;
        program.workgroup_size = {1, 1, 1};
        program.blocks.push_back(&block);
        program.info.constant_buffer_mask = 1;
        program.info.constant_buffer_descriptors.push_back({0, 1});
        program.info.constant_buffer_used_sizes[0] = 4;
        block.AppendNewInst(Shader::IR::Opcode::GetCbufU32,
                            {Shader::IR::Value{bank}, Shader::IR::Value{u32{0}}});
        auto& node = program.syntax_list.emplace_back();
        node.type = Shader::IR::AbstractSyntaxNode::Type::Block;
        node.data.block = &block;
        program.syntax_list.emplace_back().type =
            Shader::IR::AbstractSyntaxNode::Type::Return;
        Shader::Backend::Bindings bindings{};
        Shader::Profile profile{};
        profile.supported_spirv = 0x00010500;
        bool rejected = false;
        {
            NativeSpirvCbufBoundsScope native;
            try {
                (void)Shader::Backend::SPIRV::EmitSPIRV(
                    profile, Shader::RuntimeInfo{}, program, bindings);
            } catch (const std::exception& error) {
                rejected = std::string{error.what()}.find(
                    "Native QMD3 CBUF bank") != std::string::npos;
            }
        }
        Require(rejected, "real SPIR-V emitter accepted an invalid QMD3 bank");
        Require(!NativeSpirvCbufBoundsActive(),
                "native CBUF rejection leaked into the NS1 compiler");
    }
}

// Native graphics and native QMD3 share the emitter but not the bank ABI.
static void VerifyNativeGraphicsCbufBanks(const std::string& prefix) {
    using Shader::IR::Opcode;
    using Shader::IR::Value;
    const auto emit = [&](u32 bank, bool reflected, bool accepted) {
        Shader::ObjectPool<Shader::IR::Inst> pool{16};
        Shader::IR::Block block{pool};
        Shader::IR::Program program{};
        program.stage = Shader::Stage::VertexB;
        program.blocks.push_back(&block);
        const u32 reflected_bank = reflected ? bank : 0U;
        program.info.constant_buffer_mask = 1U << reflected_bank;
        program.info.constant_buffer_descriptors.push_back({reflected_bank, 1});
        program.info.constant_buffer_used_sizes[reflected_bank] = 16;
        program.info.used_constant_buffer_types = Shader::IR::Type::U32;
        block.AppendNewInst(Opcode::GetCbufU32, {Value{bank}, Value{u32{0}}});
        auto& node = program.syntax_list.emplace_back();
        node.type = Shader::IR::AbstractSyntaxNode::Type::Block;
        node.data.block = &block;
        program.syntax_list.emplace_back().type =
            Shader::IR::AbstractSyntaxNode::Type::Return;
        Shader::Profile profile{};
        profile.supported_spirv = 0x00010500;
        Shader::Backend::Bindings bindings{};
        std::vector<u32> words;
        bool rejected = false;
        {
            NativeSpirvCbufBoundsScope native;
            try {
                words = Shader::Backend::SPIRV::EmitSPIRV(
                    profile, Shader::RuntimeInfo{}, program, bindings);
            } catch (const std::exception& error) {
                rejected = std::string{error.what()}.find(
                    "Native graphics CBUF bank") != std::string::npos;
                if (!rejected) throw;
            }
        }
        Require(!NativeSpirvCbufBoundsActive(), "graphics CBUF scope leaked");
        Require(accepted != rejected, "native graphics CBUF bank admission mismatch");
        if (!accepted) return;
        Require(words.size() > 5 && words[0] == 0x07230203U,
                "native graphics CBUF module missing");
        std::ofstream file{prefix + "-graphics-cbuf" + std::to_string(bank) + ".spv",
                           std::ios::binary | std::ios::trunc};
        Require(bool(file), "native graphics CBUF module output unavailable");
        file.write(reinterpret_cast<const char*>(words.data()),
                   static_cast<std::streamsize>(words.size()*sizeof(u32)));
        Require(bool(file), "native graphics CBUF module write failed");
    };
    emit(8, true, true);
    emit(17, true, true);
    emit(17, false, false);
    emit(18, false, false);
    emit(255, false, false);
    std::puts("NS2 native graphics CBUF bank ABI: PASS");
}

// Exercise the real indirect accessor for both native stage layouts.
static void VerifyNativeIndirectCbufSelectors(const std::string& prefix) {
    using Shader::IR::Opcode;
    using Shader::IR::Value;
    const auto emit = [&](Shader::Stage stage, u32 mask, const char* name) {
        Shader::ObjectPool<Shader::IR::Inst> pool{16};
        Shader::IR::Block block{pool};
        Shader::IR::Program program{};
        program.stage = stage;
        program.workgroup_size = {1, 1, 1};
        program.blocks.push_back(&block);
        program.info.uses_cbuf_indirect = true;
        program.info.used_indirect_cbuf_types = Shader::IR::Type::U32;
        program.info.constant_buffer_mask = mask;
        for (u32 bank = 0; bank < Shader::Info::MAX_INDIRECT_CBUFS; ++bank) {
            if (!(mask & (1U << bank))) continue;
            program.info.constant_buffer_descriptors.push_back({bank, 1});
            program.info.constant_buffer_used_sizes[bank] = 0x10000U;
        }
        block.AppendNewInst(Opcode::IAdd32, {Value{u32{0}}, Value{u32{3}}});
        const Value bank{&block.back()};
        block.AppendNewInst(Opcode::IAdd32, {Value{u32{0}}, Value{u32{16}}});
        const Value offset{&block.back()};
        block.AppendNewInst(Opcode::GetCbufU32, {bank, offset});
        auto& node = program.syntax_list.emplace_back();
        node.type = Shader::IR::AbstractSyntaxNode::Type::Block;
        node.data.block = &block;
        program.syntax_list.emplace_back().type =
            Shader::IR::AbstractSyntaxNode::Type::Return;
        Shader::Profile profile{};
        profile.supported_spirv = 0x00010500;
        profile.support_descriptor_aliasing = false;
        Shader::Backend::Bindings bindings{};
        std::vector<u32> words;
        {
            NativeSpirvCbufBoundsScope scope;
            words = Shader::Backend::SPIRV::EmitSPIRV(
                profile, Shader::RuntimeInfo{}, program, bindings);
        }
        Require(words.size() > 5 && words[0] == 0x07230203U,
                "native indirect CBUF module missing");
        u32 selector{}, default_label{}, seen{}, current_label{};
        bool guarded_selector = false, default_returns = false;
        for (size_t i = 5; i < words.size();) {
            const u32 count = words[i] >> 16;
            const auto op = static_cast<spv::Op>(words[i] & 0xffffU);
            Require(count && count <= words.size() - i, "malformed indirect CBUF module");
            if (op == spv::Op::OpSwitch) {
                Require(count >= 3 && ((count - 3) % 2 == 0) && !selector,
                        "unexpected indirect CBUF switch");
                selector = words[i + 1];
                default_label = words[i + 2];
                for (u32 j = 3; j < count; j += 2) {
                    const u32 literal = words[i + j];
                    Require(literal < 32 && !(seen & (1U << literal)),
                            "invalid indirect CBUF case");
                    seen |= 1U << literal;
                    Require(words[i + j + 1] != default_label,
                            "default incorrectly aliases a valid CBUF bank");
                }
            } else if (op == spv::Op::OpLabel && count == 2) {
                current_label = words[i + 1];
            } else if (op == spv::Op::OpReturnValue && current_label == default_label &&
                       default_label != 0) {
                default_returns = true;
            }
            i += count;
        }
        for (size_t i = 5; i < words.size();) {
            const u32 count = words[i] >> 16;
            if ((words[i] & 0xffffU) == static_cast<u32>(spv::Op::OpSelect) &&
                count == 6 && words[i + 2] == selector)
                guarded_selector = true;
            i += count;
        }
        Require(selector && seen == mask && guarded_selector && default_returns,
                "native indirect CBUF selector contract mismatch");
        std::ofstream file{prefix + "-" + name + ".spv",
                           std::ios::binary | std::ios::trunc};
        Require(bool(file), "native indirect CBUF output unavailable");
        file.write(reinterpret_cast<const char*>(words.data()),
                   static_cast<std::streamsize>(words.size()*sizeof(u32)));
        Require(bool(file), "native indirect CBUF output write failed");
    };
    emit(Shader::Stage::VertexB, (1U << Shader::Info::MAX_INDIRECT_CBUFS) - 1U,
         "graphics-indirect-cbuf");
    emit(Shader::Stage::Compute, (1U << 0) | (1U << 3) | (1U << 7),
         "compute-indirect-cbuf");
    std::puts("NS2 native indirect CBUF selector layout: PASS");
}

// G06: source-executed negative proof for actual native global CAS routing.
// An SSBO selector beyond the historical 16-bit route mask, a physical
// CBUF index beyond the 18 bank array, and a missing declared CBUF must
// reject before an OpAccessChain can reference an invalid descriptor.
// This is the genuine native SPIR-V emitter, not a modeled helper.
static void VerifyRealGlobalCasInvalidDescriptors() {
    const auto reject=[](u32 count, bool used, u32 cbuf_index,
                         const char* expected, u32 cbuf_offset=0x100U) {
        Shader::ObjectPool<Shader::IR::Inst> pool{8};
        Shader::IR::Block block{pool};
        Shader::IR::Program program{};
        program.stage=Shader::Stage::Compute;
        program.workgroup_size={1,1,1};
        program.blocks.push_back(&block);
        block.AppendNewInst(Shader::IR::Opcode::GlobalAtomicCompareExchange32,
                            {Shader::IR::Value{u64{0x100004}},
                             Shader::IR::Value{u32{7}},
                             Shader::IR::Value{u32{9}}});
        auto& node=program.syntax_list.emplace_back();
        node.type=Shader::IR::AbstractSyntaxNode::Type::Block;
        node.data.block=&block;
        program.syntax_list.emplace_back().type=
            Shader::IR::AbstractSyntaxNode::Type::Return;
        auto& info=program.info;
        info.uses_global_memory=true;
        info.uses_int64=true;
        info.used_storage_buffer_types=Shader::IR::Type::U32;
        info.nvn_buffer_base=0x100U;
        info.nvn_buffer_used[0]=used;
        for(u32 i=0;i<count;++i)
            info.storage_buffers_descriptors.push_back(
                {.cbuf_index=cbuf_index,.cbuf_offset=cbuf_offset,
                 .count=1,.is_written=true});
        Shader::Backend::Bindings bindings{};
        Shader::Profile profile{};
        profile.supported_spirv=0x00010500;
        profile.support_int64=true;
        profile.support_descriptor_aliasing=true;
        profile.min_ssbo_alignment=64;
        const Shader::Ampere::NativeSpirvCbufBoundsScope scope{};
        bool rejected=false;
        try {
            (void)Shader::Backend::SPIRV::EmitSPIRV(
                profile,Shader::RuntimeInfo{},program,bindings);
        } catch(const std::exception& ex) {
            rejected=std::string(ex.what()).find(expected)!=std::string::npos;
            if(!rejected)
                std::fprintf(stderr,"G06 unexpected global CAS refusal: %s\n",ex.what());
        }
        Require(rejected,"real global CAS missing descriptor did not fail closed");
    };
    reject(17,false,0,"Native global memory SSBO selector exceeds routing mask");
    reject(1,true,18,"Global memory SSBO CBUF index out of range");
    reject(1,true,0,"Native global memory SSBO CBUF not bound");
    reject(1,true,0,"Native global memory SSBO CBUF offset outside buffer",0xfff8U);
    reject(1,true,0,"Native global memory SSBO CBUF offset outside buffer",0x102U);
    std::puts("G06_REAL_GLOBAL_CAS_DESCRIPTOR_REFUSAL_PASS "
              "mask_overflow=1 cbuf_out_of_range=1 missing_cbuf=1 "
              "cbuf_extent_overflow=1 cbuf_unaligned=1");
}

// G06 positive: emit actual guest U64 global-CAS address routing through
// authenticated CBUF address/extent and one 64-byte storage descriptor.
// The shader is validated with SPIRV-Tools, then dispatched separately on
// Vulkan; emitted code is never a hand-authored SPIR-V fixture.
static void VerifyRealGlobalCasSpirv(const std::string& prefix, bool wide = false,
                                     bool wide_store = false) {
    Shader::ObjectPool<Shader::IR::Inst> pool{12};
    Shader::IR::Block block{pool};
    Shader::IR::Program program{};
    program.stage=Shader::Stage::Compute;
    program.workgroup_size={1,1,1};
    program.blocks.push_back(&block);
    block.AppendNewInst(Shader::IR::Opcode::GlobalAtomicCompareExchange32,
                        {Shader::IR::Value{u64{0x100004}},
                         Shader::IR::Value{u32{7}},
                         Shader::IR::Value{u32{9}}});
    const Shader::IR::Value old{&block.back()};
    block.AppendNewInst(Shader::IR::Opcode::WriteStorage32,
                        {Shader::IR::Value{u32{0}},
                         Shader::IR::Value{wide_store ? u32{28} : u32{8}},old});
    if (wide) {
        for (const auto& [load, store, address, offset] : {
                 std::tuple{Shader::IR::Opcode::LoadGlobal64, Shader::IR::Opcode::WriteStorage64,
                            u64{0x100008}, u32{16}},
                 std::tuple{Shader::IR::Opcode::LoadGlobal128, Shader::IR::Opcode::WriteStorage128,
                            u64{0x100010}, u32{32}}}) {
            block.AppendNewInst(load, {Shader::IR::Value{address}});
            const Shader::IR::Value data{&block.back()};
            if (wide_store) {
                const bool pair = offset == 16;
                const auto global_store = pair ? Shader::IR::Opcode::WriteGlobal64
                                               : Shader::IR::Opcode::WriteGlobal128;
                // The Vulkan witness binds guest base 0x100004: both guest
                // destinations are naturally aligned, but neither relative
                // byte offset is aligned to the vector width.
                block.AppendNewInst(global_store,
                    {Shader::IR::Value{pair ? u64{0x100028} : u64{0x100030}}, data});
                if (!pair) {
                    // Neither a crossing-end access nor a guest-unaligned
                    // access may write even the first word.
                    block.AppendNewInst(global_store, {Shader::IR::Value{u64{0x100040}}, data});
                    block.AppendNewInst(global_store, {Shader::IR::Value{u64{0x100014}}, data});
                }
            } else {
                block.AppendNewInst(store, {Shader::IR::Value{u32{0}}, Shader::IR::Value{offset}, data});
            }
        }
    }
    auto& node=program.syntax_list.emplace_back();
    node.type=Shader::IR::AbstractSyntaxNode::Type::Block;
    node.data.block=&block;
    program.syntax_list.emplace_back().type=
        Shader::IR::AbstractSyntaxNode::Type::Return;
    auto& info=program.info;
    info.uses_global_memory=true;
    info.uses_int64=true;
    info.stores_global_memory=true;
    info.used_storage_buffer_types=Shader::IR::Type::U32;
    if (wide) info.used_storage_buffer_types |= Shader::IR::Type::U32x2 | Shader::IR::Type::U32x4;
    info.used_constant_buffer_types=
        Shader::IR::Type::U32 | Shader::IR::Type::U32x2;
    info.constant_buffer_descriptors.push_back({.index=0,.count=1});
    info.constant_buffer_used_sizes[0]=0x110;
    // A compact binding at position 0 can represent guest slot 1.
    // Keep the existing Vulkan fixture's CBUF record at byte 0x100.
    info.nvn_buffer_base=0xf0U;
    info.nvn_buffer_used[1]=true;
    info.storage_buffers_descriptors.push_back(
        {.cbuf_index=0,.cbuf_offset=0x100U,.count=1,.is_written=true});
    Shader::Profile profile{};
    profile.supported_spirv=0x00010500;
    profile.support_int64=true;
    profile.support_descriptor_aliasing=true;
    // The live Vulkan backend allocates a unified set for CBUF and SSBO
    // representations. Keep the real fixture's bindings non-overlapping.
    profile.unified_descriptor_binding=true;
    profile.min_ssbo_alignment=wide ? 4 : 64;
    Shader::Backend::Bindings bindings{};
    std::vector<u32> words;
    try {
        const Shader::Ampere::NativeSpirvCbufBoundsScope scope{};
        words=Shader::Backend::SPIRV::EmitSPIRV(
            profile,Shader::RuntimeInfo{},program,bindings);
    } catch(const std::exception& ex) {
        std::fprintf(stderr,"G06 native global CAS emitter failed: %s\n",ex.what());
        Require(false,"positive authenticated global CAS did not emit SPIR-V");
    }
    Require(words.size()>5 && words[0]==0x07230203U,
            "authenticated global CAS shader has no SPIR-V");
    u32 atomic{},calls{},stores{};
    for(std::size_t i=5;i<words.size();) {
        const u32 op=words[i],count=op>>16;
        Require(count && count<=words.size()-i,"malformed global CAS module");
        atomic+=(op&0xffffU)==230U; // OpAtomicCompareExchange
        calls+=(op&0xffffU)==57U; // OpFunctionCall
        stores+=(op&0xffffU)==62U; // OpStore
        i+=count;
    }
    Require(atomic>=1 && calls>=1 && stores>=1,
            "global address route did not call genuine storage CAS/writeback");
    if (wide) Require(calls >= 3, "wide global loads did not reach actual storage helpers");
    if (wide_store) Require(calls >= 7, "wide global stores did not reach actual storage helpers");
    const auto name=prefix+(wide_store ? "-global-wide-store.spv"
                                      : wide ? "-global-wide-load.spv" : "-global-cas.spv");
    std::ofstream file{name,std::ios::binary|std::ios::trunc};
    Require(bool(file),"cannot create native global CAS SPIR-V");
    file.write(reinterpret_cast<const char*>(words.data()),
               static_cast<std::streamsize>(words.size()*sizeof(u32)));
    Require(bool(file),"cannot save native global CAS SPIR-V");
    std::printf("G06_REAL_GLOBAL_CAS_OWNER_SPIRV_EMITTED words=%zu atomic=%u call=%u\n",
                words.size(),atomic,calls);
}

// Real reflection and SPIR-V emission for an exchange which is the only
// Native QMD3 compute storage atomics with a dynamic U32 byte offset read
// the live CBUF descriptor size word and skip the atomic unless the access
// fits and is aligned. The emitted module must pass spirv-val.
static void VerifyNativeStorageAtomicRuntimeBoundsSpirv(const std::string& prefix) {
    using namespace Shader;
    using IR::Opcode;
    using IR::Value;
    ObjectPool<IR::Inst> pool{32};
    IR::Block block{pool};
    IR::Program program{};
    program.stage=Stage::Compute;
    program.workgroup_size={1,1,1};
    program.blocks.push_back(&block);
    program.post_order_blocks.push_back(&block);
    auto& node=program.syntax_list.emplace_back();
    node.type=IR::AbstractSyntaxNode::Type::Block;
    node.data.block=&block;
    program.syntax_list.emplace_back().type=IR::AbstractSyntaxNode::Type::Return;
    auto& info=program.info;
    info.used_storage_buffer_types=IR::Type::U32;
    info.used_constant_buffer_types=IR::Type::U32;
    info.constant_buffer_descriptors.push_back({.index=2,.count=1});
    info.constant_buffer_used_sizes[2]=0x100;
    info.storage_buffers_descriptors.push_back(
        {.cbuf_index=2,.cbuf_offset=0x20,.count=1,.is_written=true});
    const auto emit=[&](Opcode op,std::initializer_list<Value> args) {
        block.AppendNewInst(op,args);
        return Value{&block.back()};
    };
    const auto dynamic_offset=emit(Opcode::IAdd32,{Value{0U},Value{4U}});
    emit(Opcode::StorageAtomicIAdd32,{Value{0U},dynamic_offset,Value{1U}});
    Profile profile{};
    profile.supported_spirv=0x00010500;
    profile.support_descriptor_aliasing=true;
    profile.unified_descriptor_binding=true;
    profile.min_ssbo_alignment=4;
    Backend::Bindings bindings{};
    std::vector<u32> words;
    {
        const Shader::Ampere::NativeSpirvCbufBoundsScope scope{};
        words=Backend::SPIRV::EmitSPIRV(profile,RuntimeInfo{},program,bindings);
    }
    Require(words.size()>5 && words[0]==0x07230203U,
            "runtime-bounded storage atomic SPIR-V missing");
    u32 atomics{},phis{},selections{},conditional{};
    for (size_t i=5;i<words.size();) {
        const u32 n=words[i]>>16;
        Require(n && n<=words.size()-i,"malformed runtime-bounded atomic module");
        const auto op=static_cast<spv::Op>(words[i]&0xffffU);
        atomics+=op==spv::Op::OpAtomicIAdd;
        phis+=op==spv::Op::OpPhi;
        selections+=op==spv::Op::OpSelectionMerge;
        conditional+=op==spv::Op::OpBranchConditional;
        i+=n;
    }
    Require(atomics==1 && phis>=1 && selections>=1 && conditional>=1,
            "dynamic storage atomic lacks runtime CBUF size guard");
    std::ofstream file{prefix+"-storage-atomic-runtime-bounds.spv",
                       std::ios::binary|std::ios::trunc};
    Require(bool(file),"cannot create runtime-bounded atomic SPIR-V");
    file.write(reinterpret_cast<const char*>(words.data()),
               static_cast<std::streamsize>(words.size()*sizeof(u32)));
    Require(bool(file),"cannot write runtime-bounded atomic SPIR-V");
    std::puts("REAL_STORAGE_ATOMIC_RUNTIME_BOUNDS_SPIRV_PASS");
}

// 64-bit SSBO atomic. The lowered variants must not use undeclared aliases.
static void VerifyStorageAtomicExchange64Spirv(const std::string& prefix) {
    using namespace Shader;
    using IR::Opcode;
    using IR::Value;
    struct Case { const char* name; bool int64, atomics, alias; };
    for (const Case c : {Case{"native",true,true,true},
                        Case{"no-alias",true,true,false},
                        Case{"no-atomic64",true,false,true},
                        Case{"lowered",false,false,true},
                        Case{"lowered-no-alias",false,false,false}}) {
        ObjectPool<IR::Inst> pool{32};
        IR::Block block{pool};
        IR::Program program{};
        program.stage=Stage::Compute;
        program.workgroup_size={1,1,1};
        program.blocks.push_back(&block);
        program.post_order_blocks.push_back(&block);
        auto& node=program.syntax_list.emplace_back();
        node.type=IR::AbstractSyntaxNode::Type::Block;
        node.data.block=&block;
        program.syntax_list.emplace_back().type=IR::AbstractSyntaxNode::Type::Return;
        const auto emit=[&](Opcode op,std::initializer_list<Value> args) {
            block.AppendNewInst(op,args);
            return Value{&block.back()};
        };
        const auto pair=emit(Opcode::CompositeConstructU32x2,
                             {Value{0x12345678U},Value{0x9abcdef0U}});
        const auto packed=emit(Opcode::PackUint2x32,{pair});
        const auto old=emit(Opcode::StorageAtomicExchange64,
                            {Value{0U},Value{0U},packed});
        const auto unpacked=emit(Opcode::UnpackUint2x32,{old});
        const auto low=emit(Opcode::CompositeExtractU32x2,{unpacked,Value{0U}});
        emit(Opcode::WriteStorage32,{Value{0U},Value{8U},low});
        // Only the resolved binding is supplied. Reflection must discover
        // all the necessary storage views and capability bits itself.
        program.info.storage_buffers_descriptors.push_back(
            {.cbuf_index=0,.cbuf_offset=0x310U,.count=1,.is_written=true});
        if (!c.int64) {
            Optimization::LowerInt64ToInt32(program);
            Optimization::IdentityRemovalPass(program);
            Require(old.InstRecursive()->GetOpcode()==Opcode::StorageAtomicExchange32x2,
                    "64-bit exchange did not lower to two words");
        }
        SyntheticSource env{Stage::Compute};
        Optimization::CollectShaderInfoPass(env,program);
        const auto required=c.int64 ? (IR::Type::U64 | IR::Type::U32x2) : IR::Type::U32x2;
        Require((program.info.used_storage_buffer_types & required)==required &&
                program.info.uses_int64_bit_atomics==c.int64,
                "exchange-only shader lost typed SSBO reflection");
        Profile profile{};
        profile.supported_spirv=0x00010500;
        profile.support_int64=c.int64;
        profile.support_int64_atomics=c.atomics;
        profile.support_descriptor_aliasing=c.alias;
        profile.unified_descriptor_binding=true;
        Backend::Bindings bindings{};
        const auto words=Backend::SPIRV::EmitSPIRV(profile,RuntimeInfo{},program,bindings);
        Require(words.size()>5 && words[0]==0x07230203U,"exchange SPIR-V missing");
        u32 atomic{},stores{};
        bool int64_atomic_cap{};
        for (size_t i=5;i<words.size();) {
            const u32 n=words[i]>>16;
            Require(n && n<=words.size()-i,"malformed exchange module");
            const auto op=static_cast<spv::Op>(words[i]&0xffffU);
            atomic+=op==spv::Op::OpAtomicExchange;
            stores+=op==spv::Op::OpStore;
            if (op==spv::Op::OpCapability && n==2)
                int64_atomic_cap|=words[i+1]==static_cast<u32>(spv::CapabilityInt64Atomics);
            i+=n;
        }
        Require(atomic==unsigned(c.int64 && c.atomics && c.alias) &&
                int64_atomic_cap==(c.int64 && c.atomics) &&
                stores==(c.alias && !c.atomics ? 2U : 1U),
                "exchange native or explicit fallback emission differs");
        std::ofstream file{prefix+"-storage-exchange64-"+c.name+".spv",
                           std::ios::binary|std::ios::trunc};
        Require(bool(file),"cannot create exchange SPIR-V");
        file.write(reinterpret_cast<const char*>(words.data()),
                   static_cast<std::streamsize>(words.size()*sizeof(u32)));
        Require(bool(file),"cannot write exchange SPIR-V");
    }
    std::puts("REAL_STORAGE_ATOMIC_EXCHANGE64_SPIRV_PASS profiles=5");
}

static void VerifyRealFloatCasSpirv(const std::string& prefix) {
    using Shader::IR::Opcode;
    using Shader::IR::Value;
    constexpr std::array<std::pair<Opcode, const char*>,8> cases{{
        {Opcode::StorageAtomicCompareExchange32,"u32-cas"},
        {Opcode::StorageAtomicAddF32,"f32-add"},
        {Opcode::StorageAtomicAddF16x2,"f16x2-add"},
        {Opcode::StorageAtomicMinF16x2,"f16x2-min"},
        {Opcode::StorageAtomicMaxF16x2,"f16x2-max"},
        {Opcode::StorageAtomicAddF32x2,"f32x2-add"},
        {Opcode::StorageAtomicMinF32x2,"f32x2-min"},
        {Opcode::StorageAtomicMaxF32x2,"f32x2-max"},
    }};
    for (const auto& [opcode,label] : cases) {
        Shader::ObjectPool<Shader::IR::Inst> pool{32};
        Shader::IR::Block block{pool};
        Shader::IR::Program program{};
        program.stage=Shader::Stage::Compute;
        program.workgroup_size={1,1,1};
        program.blocks.push_back(&block);
        auto& node=program.syntax_list.emplace_back();
        node.type=Shader::IR::AbstractSyntaxNode::Type::Block;
        node.data.block=&block;
        program.syntax_list.emplace_back().type=
            Shader::IR::AbstractSyntaxNode::Type::Return;
        auto& info=program.info;
        info.storage_buffers_descriptors.push_back({0,0,1,true});
        info.used_storage_buffer_types=Shader::IR::Type::U32;
        Value value{f32{1.25f}};
        switch(opcode) {
        case Opcode::StorageAtomicCompareExchange32:
            value=Value{u32{9}};
            break;
        case Opcode::StorageAtomicAddF32:
            info.uses_atomic_f32_add=true;
            break;
        case Opcode::StorageAtomicAddF16x2:
        case Opcode::StorageAtomicMinF16x2:
        case Opcode::StorageAtomicMaxF16x2:
            info.uses_fp16=true;
            if(opcode==Opcode::StorageAtomicAddF16x2)info.uses_atomic_f16x2_add=true;
            if(opcode==Opcode::StorageAtomicMinF16x2)info.uses_atomic_f16x2_min=true;
            if(opcode==Opcode::StorageAtomicMaxF16x2)info.uses_atomic_f16x2_max=true;
            block.AppendNewInst(Opcode::UnpackFloat2x16,{Value{u32{0x3c00bc00}}});
            value=Value{&block.back()};
            break;
        default:
            if(opcode==Opcode::StorageAtomicAddF32x2)info.uses_atomic_f32x2_add=true;
            if(opcode==Opcode::StorageAtomicMinF32x2)info.uses_atomic_f32x2_min=true;
            if(opcode==Opcode::StorageAtomicMaxF32x2)info.uses_atomic_f32x2_max=true;
            block.AppendNewInst(Opcode::CompositeConstructF32x2,
                                {Value{f32{1.25f}},Value{f32{-2.0f}}});
            value=Value{&block.back()};
            break;
        }
        if (opcode == Opcode::StorageAtomicCompareExchange32) {
            block.AppendNewInst(opcode,{Value{u32{0}},Value{u32{4}},
                                        Value{u32{7}}, value});
            // Export the actual atomic return value through a second SSBO
            // word: host Vulkan will verify both the old and final values.
            const Value previous{&block.back()};
            block.AppendNewInst(Opcode::WriteStorage32,
                                {Value{u32{0}},Value{u32{8}},previous});
        } else {
            block.AppendNewInst(opcode,{Value{u32{0}},Value{u32{4}},value});
        }
        if (opcode == Opcode::StorageAtomicCompareExchange32) {
            // Use the SAME real IR later emitted into the Vulkan module.
            // No detached mock offset: the production QMD3 span collector
            // must prove binding 0 / byte 4 / width 4 before submission.
            const auto spans=CollectNativeQmdAtomicSpans(program);
            Require(spans && spans->size()==1 &&
                    spans->front().binding==0 && spans->front().offset==4 &&
                    spans->front().width==4,
                    "G05 genuine CAS IR has no authenticated 4-byte span");
            struct HostBinding {
                bool known_size{},is_written{};
                u64 gpu_address{},bytes{};
            };
            std::array<HostBinding,1> live{{{true,true,0x1000,64}}};
            const std::span<const NativeAtomicSpan> exact{*spans};
            Require(NativeQmdAtomicSpansFitBindings(exact,live),
                    "G05 native span should fit the real 64-byte SSBO");
            live[0].bytes=7;
            Require(!NativeQmdAtomicSpansFitBindings(exact,live),
                    "G05 short backing wrongly admits atomic");
            live[0].bytes=64;
            live[0].gpu_address=0x1002;
            Require(!NativeQmdAtomicSpansFitBindings(exact,live),
                    "G05 unaligned physical SSBO base wrongly admitted");
            live[0].gpu_address=0x1000;
            live[0].is_written=false;
            Require(!NativeQmdAtomicSpansFitBindings(exact,live),
                    "G05 read-only atomic SSBO wrongly admitted");
            live[0].is_written=true;
            live[0].known_size=false;
            Require(!NativeQmdAtomicSpansFitBindings(exact,live),
                    "G05 unknown backing span wrongly admitted");
            std::puts("G05_REAL_IR_ATOMIC_LIVE_SPAN_PASS binding=0 offset=4 "
                      "width=4 extent=64 invalid_size_alignment_rights=refused");
        }
        Shader::Backend::Bindings bindings{};
        Shader::Profile profile{};
        profile.supported_spirv=0x00010500;
        profile.support_int16=true;
        profile.support_descriptor_aliasing=true;
        std::vector<u32> words;
        try {
            words=Shader::Backend::SPIRV::EmitSPIRV(
                profile,Shader::RuntimeInfo{},program,bindings);
        } catch(const std::exception& ex) {
            std::fprintf(stderr,"CAS SPIR-V %s: %s\n",label,ex.what());
            Require(false,"real CAS SPIR-V emission threw");
        }
        Require(words.size()>5 && words[0]==0x07230203U,
                "real floating CAS failed to produce a SPIR-V module");
        u32 atomic_exchanges{};
        for (std::size_t pos=5;pos<words.size();) {
            const u32 encoded=words[pos];
            const u32 count=encoded>>16;
            Require(count && count<=words.size()-pos,
                    "real CAS SPIR-V has malformed instruction stream");
            atomic_exchanges+=(encoded&0xffffU)==230U; // OpAtomicCompareExchange
            pos+=count;
        }
        Require(atomic_exchanges>=1,
                "floating CAS did not emit an atomic compare-exchange");
        const auto path=prefix+"-"+label+".spv";
        std::ofstream file{path,std::ios::binary|std::ios::trunc};
        Require(bool(file),"cannot export real float CAS module");
        file.write(reinterpret_cast<const char*>(words.data()),
                   static_cast<std::streamsize>(words.size()*sizeof(u32)));
        Require(bool(file),"cannot flush real float CAS SPIR-V module");
        std::printf("P2_3_REAL_CAS_SPIRV_EMITTED %s %zu\n",label,words.size());
    }
}
// P2.4: emit real Task and Mesh EXT modules through the same maintained
// IR -> SPIR-V backend as native NS2 graphics. Syntax-only tests cannot
// prove OpEmitMeshTasksEXT or OpSetMeshOutputsEXT are present and valid.
static void VerifyRealTaskMeshSpirv(const std::string& prefix) {
    using Shader::IR::Opcode;
    struct MeshCase {
        Shader::Stage stage;
        u32 topology;
        u32 indices;
        const char* suffix;
        spv::ExecutionMode mode;
        spv::BuiltIn index_builtin;
    };
    for (bool empty : {false, true}) for (const auto& test : std::array{
            MeshCase{Shader::Stage::Task, 4U, 0U, "-task.spv",
                     spv::ExecutionModeLocalSize, spv::BuiltInPosition},
            MeshCase{Shader::Stage::Mesh, 4U, 3U, "-mesh.spv",
                     spv::ExecutionModeOutputTrianglesEXT, spv::BuiltInPrimitiveTriangleIndicesEXT},
            MeshCase{Shader::Stage::Mesh, 0U, 1U, "-mesh-points.spv",
                     spv::ExecutionModeOutputPoints, spv::BuiltInPrimitivePointIndicesEXT},
            MeshCase{Shader::Stage::Mesh, 1U, 2U, "-mesh-lines.spv",
                     spv::ExecutionModeOutputLinesEXT, spv::BuiltInPrimitiveLineIndicesEXT}}) {
        const auto stage = test.stage;
        const bool is_task = stage == Shader::Stage::Task;
        Shader::ObjectPool<Shader::IR::Inst> pool{16};
        Shader::IR::Block block{pool};
        Shader::IR::Program program{};
        program.stage = stage;
        program.workgroup_size = {empty ? 32U : 1U, 1U, 1U};
        program.mesh.payload_words = 2;
        program.info.is_task = is_task;
        program.info.is_mesh = !is_task;
        program.info.uses_local_invocation_id = !is_task;
        program.info.uses_workgroup_id = true;
        if (!is_task) {
            program.mesh.max_vertices = 3;
            program.mesh.max_primitives = 1;
            program.mesh.topology = test.topology;
            for (const auto component : {
                    Shader::IR::Attribute::PositionX,
                    Shader::IR::Attribute::PositionY,
                    Shader::IR::Attribute::PositionZ,
                    Shader::IR::Attribute::PositionW}) {
                program.mesh.vertex_lines.push_back(static_cast<u32>(component));
            }
        }
        program.blocks.push_back(&block);
        block.AppendNewInst(Opcode::Prologue, {});
        if (!empty) {
        // Lower actual ISBERD/ISBEWR IR through the maintained backend.
        // The prior Task/Mesh fixture emitted only Prologue/Epilogue,
        // which never exercised guest stage-buffer data transfers.
        block.AppendNewInst(Opcode::IsbeRead, {Shader::IR::Value{u32{0}}});
        const Shader::IR::Value incoming{&block.back()};
        block.AppendNewInst(Opcode::IsbeWriteAttribute,
                            {Shader::IR::Value{u32{0}}, incoming});
        if (is_task) {
            // Task output payload word 1 carries the mesh-group count.
            block.AppendNewInst(Opcode::IsbeWriteAttribute,
                                {Shader::IR::Value{u32{4}},
                                 Shader::IR::Value{u32{1}}});
        } else {
            // Write the primitive count and exactly the topology's index
            // bytes through the real stage-buffer map ABI.
            block.AppendNewInst(Opcode::IsbeWriteMapU32,
                                {Shader::IR::Value{u32{3}},
                                 Shader::IR::Value{u32{1}}});
            for (u32 lane = 0; lane < test.indices; ++lane) {
                block.AppendNewInst(Opcode::IsbeWriteMapU8,
                                    {Shader::IR::Value{u32{4 + lane}},
                                     Shader::IR::Value{lane}});
            }
        }
        }
        block.AppendNewInst(Opcode::Epilogue, {});
        auto& node = program.syntax_list.emplace_back();
        node.type = Shader::IR::AbstractSyntaxNode::Type::Block;
        node.data.block = &block;
        program.syntax_list.emplace_back().type =
            Shader::IR::AbstractSyntaxNode::Type::Return;
        Shader::Backend::Bindings bindings{};
        Shader::Profile profile{};
        profile.supported_spirv = 0x00010500;
        std::vector<u32> words;
        Shader::RuntimeInfo runtime{};
        if (!is_task && test.topology == 0) runtime.fixed_state_point_size = 2.0f;
        try {
            words = Shader::Backend::SPIRV::EmitSPIRV(
                profile, runtime, program, bindings);
        } catch (const std::exception& ex) {
            std::fprintf(stderr, "Native %s SPIR-V: %s\n",
                         is_task ? "Task" : "Mesh", ex.what());
            Require(false, "real Task/Mesh SPIR-V emission threw");
        }
        Require(words.size() > 5 && words[0] == 0x07230203U,
                "real Task/Mesh emission did not produce a SPIR-V module");
        const u32 required_opcode = static_cast<u32>(is_task
            ? spv::Op::OpEmitMeshTasksEXT : spv::Op::OpSetMeshOutputsEXT);
        u32 found{};
        std::size_t terminal{};
        for (std::size_t pos = 5; pos < words.size();) {
            const u32 encoded = words[pos];
            const u32 count = encoded >> 16;
            Require(count && count <= words.size() - pos,
                    "invalid instruction length in real Task/Mesh SPIR-V");
            if ((encoded & 0xffffU) == required_opcode) {
                ++found;
                terminal = pos;
                Require(count == (is_task ? 5U : 3U), "invalid mesh terminal operand count");
            }
            pos += count;
        }
        Require(found == 1, "native Task/Mesh terminal/output opcode missing");
        // Restrict task-counter checks to the actual SPIR-V entry function.
        // Earlier module helper functions may contain their own control
        // barriers. A barrier there cannot order a guest Task/Mesh counter.
        u32 entry_function{};
        for (std::size_t pos = 5; pos < words.size(); pos += words[pos] >> 16) {
            if (static_cast<spv::Op>(words[pos] & 0xffffU) == spv::Op::OpEntryPoint) {
                Require(!entry_function && (words[pos] >> 16) >= 4,
                        "real Task/Mesh module contains multiple or malformed entry points");
                entry_function = words[pos + 2];
            }
        }
        Require(entry_function != 0, "real Task/Mesh module has no entry point");
        std::vector<bool> entry_instruction(words.size(), false);
        bool in_entry{}, found_entry{};
        for (std::size_t pos = 5; pos < words.size(); pos += words[pos] >> 16) {
            const auto op = static_cast<spv::Op>(words[pos] & 0xffffU);
            if (op == spv::Op::OpFunction) {
                Require((words[pos] >> 16) == 5,
                        "malformed SPIR-V OpFunction in Task/Mesh module");
                in_entry = words[pos + 2] == entry_function;
                found_entry |= in_entry;
            }
            entry_instruction[pos] = in_entry;
            if (op == spv::Op::OpFunctionEnd) in_entry = false;
        }
        Require(found_entry, "Task/Mesh entry function not present in module");

        const auto constant_is = [&](u32 id, u32 value) {
            for (std::size_t pos = 5; pos < words.size(); pos += words[pos] >> 16) {
                if (static_cast<spv::Op>(words[pos] & 0xffffU) == spv::Op::OpConstant &&
                    (words[pos] >> 16) == 4 && words[pos + 2] == id &&
                    words[pos + 3] == value) return true;
            }
            return false;
        };
        if (is_task) {
            u32 payload{}, count_pointer{};
            bool before_barrier = true;
            bool cleared{}, bounded{};
            u32 seen_atomic{}, last_atomic_ptr{}, last_atomic_scope{}, last_atomic_semantics{}, last_atomic_value{};
            for (std::size_t pos = 5; pos < words.size(); pos += words[pos] >> 16) {
                const auto op = static_cast<spv::Op>(words[pos] & 0xffffU);
                const u32 n = words[pos] >> 16;
                if (op == spv::Op::OpVariable && n >= 4 &&
                    words[pos + 3] == static_cast<u32>(spv::StorageClassTaskPayloadWorkgroupEXT)) {
                    payload = words[pos + 2];
                }
                // Validate only instructions on the authenticated entry
                // function, never a barrier in another helper function.
                if (!entry_instruction[pos]) continue;
                if (before_barrier && payload && op == spv::Op::OpAccessChain && n == 5 &&
                    words[pos + 3] == payload && constant_is(words[pos + 4], 1U)) {
                    count_pointer = words[pos + 2];
                }
                if (before_barrier && count_pointer && op == spv::Op::OpStore && n >= 3 &&
                    words[pos + 1] == count_pointer) {
                    Require(false, "task count has a racy non-atomic initialization");
                }
                // Sirit 1.0.5 OpAtomicStore inserts an invalid result ID and
                // drops its final operand. The selected native compiler
                // initializes atomically with a correctly encoded exchange.
                if (before_barrier && op == spv::Op::OpAtomicStore) {
                    Require(false, "Task counter uses malformed Sirit atomic store");
                }
                if (before_barrier && op == spv::Op::OpAtomicExchange) {
                    Require(n == 7, "Task counter has an invalid atomic exchange");
                    ++seen_atomic;
                    last_atomic_ptr = words[pos + 3];
                    last_atomic_scope = words[pos + 4];
                    last_atomic_semantics = words[pos + 5];
                    last_atomic_value = words[pos + 6];
                }
                if (before_barrier && count_pointer && op == spv::Op::OpAtomicExchange && n == 7 &&
                    words[pos + 3] == count_pointer &&
                    constant_is(words[pos + 4], static_cast<u32>(spv::ScopeWorkgroup)) &&
                    constant_is(words[pos + 5], 0U) && constant_is(words[pos + 6], 0U)) {
                    Require(!cleared, "duplicate task counter initialization");
                    cleared = true;
                }
                if (before_barrier && op == spv::Op::OpControlBarrier) {
                    const u32 semantics = static_cast<u32>(spv::MemorySemanticsAcquireReleaseMask |
                                                           spv::MemorySemanticsWorkgroupMemoryMask);
                    const bool ordered = cleared && n == 4 &&
                            constant_is(words[pos + 1], static_cast<u32>(spv::ScopeWorkgroup)) &&
                            constant_is(words[pos + 2], static_cast<u32>(spv::ScopeWorkgroup)) &&
                            constant_is(words[pos + 3], semantics);
                    if (!ordered) {
                        // Only on a FAILED host qualification: record enough
                        // SPIR-V operands to separate a missing atomic
                        // exchange from a misidentified pointer or barrier scope.
                        std::fprintf(stderr,
                            "P24_TASK_BARRIER_DIAG empty=%u cleared=%u n=%u "
                            "payload=%u pointer=%u scope=%u mem_scope=%u semantics=%u "
                            "w_scope=%u w_mem_scope=%u w_semantics=%u "
                            "atomics=%u atomic_ptr=%u atomic_scope=%u atomic_sem=%u atomic_value=%u "
                            "atomic_scope_ok=%u atomic_sem_ok=%u atomic_value_ok=%u\n",
                            unsigned(empty), unsigned(cleared), n, payload, count_pointer,
                            n > 1 ? words[pos + 1] : 0U,
                            n > 2 ? words[pos + 2] : 0U,
                            n > 3 ? words[pos + 3] : 0U,
                            n > 1 && constant_is(words[pos + 1], static_cast<u32>(spv::ScopeWorkgroup)),
                            n > 2 && constant_is(words[pos + 2], static_cast<u32>(spv::ScopeWorkgroup)),
                            n > 3 && constant_is(words[pos + 3], semantics),
                            seen_atomic, last_atomic_ptr, last_atomic_scope,
                            last_atomic_semantics, last_atomic_value,
                            constant_is(last_atomic_scope, static_cast<u32>(spv::ScopeWorkgroup)),
                            constant_is(last_atomic_semantics, 0U),
                            constant_is(last_atomic_value, 0U));
                    }
                    Require(ordered, "task counter initialization lacks a workgroup barrier");
                    before_barrier = false;
                }
                if (op == spv::Op::OpExtInst && n == 7 &&
                    words[pos + 2] == words[terminal + 1] &&
                    words[pos + 4] == GLSLstd450UMin &&
                    constant_is(words[pos + 6], 65535U)) {
                    bounded = true;
                }
            }
            Require(cleared && !before_barrier, "task count not initialized before guest execution");
            Require(bounded, "task mesh workgroup count not bounded before dispatch");
        } else {
            // Follow the output count back through UMin and OpLoad to the
            // actual shared counter. A generic atomic exchange elsewhere
            // does not prove that the initialized count reaches mesh outputs.
            u32 count_load{}, count_variable{};
            for (std::size_t pos = 5; pos < words.size(); pos += words[pos] >> 16) {
                const auto op = static_cast<spv::Op>(words[pos] & 0xffffU);
                const u32 n = words[pos] >> 16;
                if (!entry_instruction[pos]) continue;
                if (op == spv::Op::OpExtInst && n == 7 &&
                    words[pos + 2] == words[terminal + 2] &&
                    words[pos + 4] == GLSLstd450UMin) count_load = words[pos + 5];
            }
            for (std::size_t pos = 5; pos < words.size(); pos += words[pos] >> 16) {
                const auto op = static_cast<spv::Op>(words[pos] & 0xffffU);
                const u32 n = words[pos] >> 16;
                if (!entry_instruction[pos]) continue;
                if (count_load && op == spv::Op::OpLoad && n >= 4 &&
                    words[pos + 2] == count_load) count_variable = words[pos + 3];
            }
            Require(count_variable != 0, "mesh output count has no source variable");
            bool cleared{}, barrier{};
            for (std::size_t pos = 5; pos < words.size(); pos += words[pos] >> 16) {
                const auto op = static_cast<spv::Op>(words[pos] & 0xffffU);
                const u32 n = words[pos] >> 16;
                if (!entry_instruction[pos]) continue;
                if (op == spv::Op::OpStore && n >= 3 && words[pos + 1] == count_variable)
                    Require(false, "mesh count has a racy non-atomic initialization");
                if (op == spv::Op::OpAtomicStore) {
                    Require(false, "Mesh counter uses malformed Sirit atomic store");
                }
                if (op == spv::Op::OpAtomicExchange && n == 7 &&
                    words[pos + 3] == count_variable &&
                    constant_is(words[pos + 4], static_cast<u32>(spv::ScopeWorkgroup)) &&
                    constant_is(words[pos + 5], 0U) && constant_is(words[pos + 6], 0U)) {
                    Require(!cleared, "duplicate mesh counter initialization");
                    cleared = true;
                }
                if (op == spv::Op::OpControlBarrier) {
                    const u32 semantics = static_cast<u32>(spv::MemorySemanticsAcquireReleaseMask |
                                                           spv::MemorySemanticsWorkgroupMemoryMask);
                    Require(cleared && n == 4 &&
                            constant_is(words[pos + 1], static_cast<u32>(spv::ScopeWorkgroup)) &&
                            constant_is(words[pos + 2], static_cast<u32>(spv::ScopeWorkgroup)) &&
                            constant_is(words[pos + 3], semantics),
                            "mesh counter initialization lacks a workgroup barrier");
                    barrier = true;
                    break;
                }
            }
            Require(cleared && barrier, "mesh primitive count was not initialized");
            u32 index_guards{};
            u32 cull_output{}, index_output{}, point_output{};
            bool execution_mode{};
            for (std::size_t pos = 5; pos < words.size(); pos += words[pos] >> 16) {
                const auto op = static_cast<spv::Op>(words[pos] & 0xffffU);
                const u32 n = words[pos] >> 16;
                if (op == spv::Op::OpUGreaterThanEqual && n == 5 &&
                    words[pos + 4] == words[terminal + 1]) ++index_guards;
                if (op == spv::Op::OpExecutionMode && n == 3 &&
                    words[pos + 2] == static_cast<u32>(test.mode)) execution_mode = true;
                if (op == spv::Op::OpDecorate && n == 4 &&
                    words[pos + 2] == static_cast<u32>(spv::DecorationBuiltIn)) {
                    const auto builtin = static_cast<spv::BuiltIn>(words[pos + 3]);
                    if (builtin == spv::BuiltInCullPrimitiveEXT) cull_output = words[pos + 1];
                    if (builtin == test.index_builtin) index_output = words[pos + 1];
                    if (builtin == spv::BuiltInPointSize) point_output = words[pos + 1];
                }
            }
            Require(index_guards == test.indices && cull_output && index_output && execution_mode,
                    "native mesh topology, index bounds or execution mode missing");
            Require((point_output != 0) == (test.topology == 0), "mesh PointSize output mismatch");
            u32 cull_pointer{}, point_pointer{};
            bool cull_store{}, point_store{};
            for (std::size_t pos = 5; pos < words.size(); pos += words[pos] >> 16) {
                const auto op = static_cast<spv::Op>(words[pos] & 0xffffU);
                const u32 n = words[pos] >> 16;
                if (op == spv::Op::OpAccessChain && n == 5 && words[pos + 3] == cull_output)
                    cull_pointer = words[pos + 2];
                if (point_output && op == spv::Op::OpAccessChain && n == 5 &&
                    words[pos + 3] == point_output) point_pointer = words[pos + 2];
                if (cull_pointer && op == spv::Op::OpStore && n >= 3 &&
                    words[pos + 1] == cull_pointer) cull_store = true;
                if (point_pointer && op == spv::Op::OpStore && n >= 3 &&
                    words[pos + 1] == point_pointer && constant_is(words[pos + 2], 0x40000000U))
                    point_store = true;
            }
            Require(cull_store, "mesh CullPrimitive output is not written");
            if (test.topology == 0) Require(point_store, "fixed mesh point size is not written");
        }
        const auto path = prefix + (empty ? "-empty" : "") + test.suffix;
        std::ofstream file{path, std::ios::binary | std::ios::trunc};
        Require(bool(file), "cannot open Task/Mesh SPIR-V module output");
        file.write(reinterpret_cast<const char*>(words.data()),
                   static_cast<std::streamsize>(words.size() * sizeof(u32)));
        Require(bool(file), "cannot write Task/Mesh SPIR-V module");
        std::printf("P2_4_REAL_%s_SPIRV_EMITTED words=%zu empty=%u atomic_init=1\n",
                    is_task ? "TASK" : "MESH", words.size(), unsigned(empty));
    }
}
// Negative P2.4 ABI cases: an invalid Task/Mesh program must fail before
// declaring a SPIR-V module, not clamp a zero-sized array or overflow a
// workgroup allocation. Check the actual rejection reason, not any exception.
static void VerifyTaskMeshInvalidDimensions() {
    struct Case {
        Shader::Stage stage;
        u32 threads;
        u32 payload;
        u32 vertices;
        u32 primitives;
        const char* expected;
        u32 topology = 4U;
    };
    const std::array cases{
        Case{Shader::Stage::Task, 1, 0, 0, 0, "Invalid native Task/Mesh shader dimensions"},
        Case{Shader::Stage::Task, 1, 1, 0, 0, "Invalid native Task/Mesh shader dimensions"},
        Case{Shader::Stage::Task, 0, 2, 0, 0, "Invalid native Task/Mesh shader dimensions"},
        Case{Shader::Stage::Mesh, 0, 0, 3, 1, "Invalid native Task/Mesh shader dimensions"},
        Case{Shader::Stage::Mesh, 1, 0, 0, 1, "Invalid native Task/Mesh shader dimensions"},
        Case{Shader::Stage::Mesh, 1, 0, 3, 0, "Invalid native Task/Mesh shader dimensions"},
        Case{Shader::Stage::Mesh, 1, 0, 3, 0xffffffffU,
             "Native Mesh output region exceeds u32 indexing"},
        Case{Shader::Stage::Mesh, 1, 0, 0xffffffffU, 1,
             "Native Mesh output region exceeds u32 indexing"},
        Case{Shader::Stage::Mesh, 1, 2, 3, 1, "Unsupported native Mesh topology", 2U},
    };
    for (const Case& t : cases) {
        Shader::IR::Program program{};
        program.stage = t.stage;
        program.workgroup_size = {t.threads, 1, 1};
        program.mesh.payload_words = t.payload;
        program.mesh.max_vertices = t.vertices;
        program.mesh.max_primitives = t.primitives;
        program.mesh.topology = t.topology;
        program.mesh.vertex_lines.push_back(
            static_cast<u32>(Shader::IR::Attribute::PositionX));
        Shader::Backend::Bindings bindings{};
        Shader::Profile profile{};
        profile.supported_spirv = 0x00010500;
        bool expected_rejection{};
        try {
            (void)Shader::Backend::SPIRV::EmitSPIRV(
                profile, Shader::RuntimeInfo{}, program, bindings);
        } catch (const std::exception& exception) {
            expected_rejection = std::string(exception.what()).find(t.expected)
                                 != std::string::npos;
        }
        Require(expected_rejection, "native Task/Mesh invalid dimension not rejected");
    }
    std::puts("P2_4_REAL_TASK_MESH_NEGATIVE_DIMENSIONS_PASS count=9");
}
// P2.2c: verify descriptor arrays through the actual native SPIR-V
// emitter. A CMake-selected DefineTextureBuffers implementation is not
// enough until OpTypeArray and Vulkan validation accept a live module.
static void VerifyRealTextureBufferArraySpirv(const std::string& prefix) {
    const auto compile = [&](u32 descriptor_count, bool expect_reject,
                             bool nonuniform_supported) {
        Shader::ObjectPool<Shader::IR::Inst> pool{8};
        Shader::IR::Block block{pool};
        Shader::IR::Program program{};
        program.stage = Shader::Stage::Compute;
        program.workgroup_size = {1, 1, 1};
        program.blocks.push_back(&block);
        auto& node = program.syntax_list.emplace_back();
        node.type = Shader::IR::AbstractSyntaxNode::Type::Block;
        node.data.block = &block;
        program.syntax_list.emplace_back().type =
            Shader::IR::AbstractSyntaxNode::Type::Return;
        Shader::TextureBufferDescriptor descriptor{};
        descriptor.count = descriptor_count;
        program.info.texture_buffer_descriptors.push_back(descriptor);
        if (descriptor_count == 2) {
            // Verify an actual element-1 texel read in the real SPIR-V
            // backend, not merely an unused declaration of OpTypeArray.
            Shader::IR::TextureInstInfo info{};
            // This maintained IR ABI stores the texture kind in raw bits
            // 16..18; its BitField assignment operators are intentionally
            // deleted, so construct the flag word in one operation.
            info.raw = static_cast<u32>(Shader::TextureType::Buffer) << 16;
            block.AppendNewInst(
                Shader::IR::Opcode::ImageFetch,
                {Shader::IR::Value{u32{1}}, Shader::IR::Value{u32{4}},
                 Shader::IR::Value{}, Shader::IR::Value{},
                 Shader::IR::Value{}});
            block.back().SetFlags(info);
            // Exercise a truly non-uniform runtime guest descriptor index:
            // an SSBO-selected value masked to [0,1], not a constant OpIAdd
            // that the emitter can prove uniform.
            program.info.storage_buffers_descriptors.push_back({0, 0, 1, true});
            program.info.used_storage_buffer_types = Shader::IR::Type::U32;
            block.AppendNewInst(
                Shader::IR::Opcode::LoadStorage32,
                {Shader::IR::Value{u32{0}}, Shader::IR::Value{u32{0}}});
            const Shader::IR::Value guest_index{&block.back()};
            block.AppendNewInst(
                Shader::IR::Opcode::BitwiseAnd32,
                {guest_index, Shader::IR::Value{u32{1}}});
            const Shader::IR::Value dynamic_index{&block.back()};
            block.AppendNewInst(
                Shader::IR::Opcode::ImageFetch,
                {dynamic_index, Shader::IR::Value{u32{8}},
                 Shader::IR::Value{}, Shader::IR::Value{},
                 Shader::IR::Value{}});
            block.back().SetFlags(info);
        }
        Shader::Profile profile{};
        profile.supported_spirv = 0x00010500;
        // The production G01 emitter refuses dynamic descriptor-array
        // indexes unless Vulkan advertises the precise texel-buffer
        // non-uniform indexing feature. Test both allowed and forbidden
        // paths with the exact same genuine IR and SPIR-V emitter.
        profile.support_uniform_texel_buffer_array_nonuniform_indexing =
            nonuniform_supported;
        Shader::Backend::Bindings bindings{};
        std::vector<u32> words;
        try {
            // Real native compiler scope is thread-local; NS1 remains intact.
            NativeSpirvCbufBoundsScope native_bounds;
            words = Shader::Backend::SPIRV::EmitSPIRV(
                profile, Shader::RuntimeInfo{}, program, bindings);
        } catch (const std::exception& ex) {
            const std::string why{ex.what()};
            const bool refused_empty = descriptor_count == 0 &&
                why.find("Empty texture buffer descriptor array") != std::string::npos;
            const bool refused_nonuniform = descriptor_count == 2 &&
                !nonuniform_supported &&
                why.find("Native dynamic image descriptor requires non-uniform indexing support")
                    != std::string::npos;
            Require(expect_reject && (refused_empty || refused_nonuniform),
                    "texture-buffer descriptor rejection was not the expected ABI guard");
            return;
        }
        Require(!expect_reject && words.size() > 5 && words[0] == 0x07230203U,
                "native texture-buffer descriptor array produced no SPIR-V");
        u32 arrays{};
        u32 fetches{};
        u32 address_chains{};
        for (std::size_t pos = 5; pos < words.size();) {
            const u32 encoded = words[pos];
            const u32 count = encoded >> 16;
            Require(count && count <= words.size() - pos,
                    "invalid real texture-buffer SPIR-V instruction stream");
            arrays += (encoded & 0xffffU) == static_cast<u32>(spv::Op::OpTypeArray);
            fetches += (encoded & 0xffffU) == static_cast<u32>(spv::Op::OpImageFetch);
            address_chains += (encoded & 0xffffU) == static_cast<u32>(spv::Op::OpAccessChain);
            pos += count;
        }
        Require(arrays >= 1, "missing SPIR-V OpTypeArray for texture buffers");
        Require(fetches == 2 && address_chains >= 2,
                "native literal/dynamic texel fetch did not index the real descriptor array");
        const std::string file_name = prefix + "-texbuf-array.spv";
        std::ofstream output{file_name, std::ios::binary | std::ios::trunc};
        Require(bool(output), "cannot open descriptor array module");
        output.write(reinterpret_cast<const char*>(words.data()),
                     static_cast<std::streamsize>(words.size() * sizeof(u32)));
        Require(bool(output), "cannot write descriptor array module");
    };
    compile(2, false, true); // Valid OpAccessChain with advertised Vulkan capability.
    compile(2, true, false); // Missing capability must fail before emitting a guest texture.
    compile(0, true, true); // Missing descriptor must fail independently of capability.
    std::puts("P2_2C_REAL_TEXTURE_BUFFER_ARRAY_SPIRV_EMITTED count=2 indexed_fetch=2 dynamic_index=1 zero_rejected=1 capability_refused=1");
}
// G07: genuine native image-buffer descriptor fetch -> SSBO write.
// This is a real SPIR-V emitter path, subsequently dispatched by Vulkan;
// the separate sampled-image/TIC+TSC path is NOT claimed by this fixture.
static void VerifyNativeTexelSsboSpirv(const std::string& prefix) {
    using Shader::IR::Opcode;
    using Shader::IR::Value;
    Shader::ObjectPool<Shader::IR::Inst> pool{32};
    Shader::IR::Block block{pool};
    Shader::IR::Program program{};
    program.stage = Shader::Stage::Compute;
    program.workgroup_size = {1, 1, 1};
    program.blocks.push_back(&block);
    auto& node = program.syntax_list.emplace_back();
    node.type = Shader::IR::AbstractSyntaxNode::Type::Block;
    node.data.block = &block;
    program.syntax_list.emplace_back().type =
        Shader::IR::AbstractSyntaxNode::Type::Return;
    Shader::TextureBufferDescriptor texel{};
    texel.count = 2;
    program.info.texture_buffer_descriptors.push_back(texel);
    Shader::TextureDescriptor sampled{};
    sampled.type = Shader::TextureType::Color2D;
    sampled.count = 1;
    program.info.texture_descriptors.push_back(sampled);
    program.info.storage_buffers_descriptors.push_back({0, 0, 1, true});
    program.info.used_storage_buffer_types = Shader::IR::Type::U32;
    Shader::IR::TextureInstInfo image{};
    image.raw = static_cast<u32>(Shader::TextureType::Buffer) << 16;
    const auto fetch_and_commit = [&](Value descriptor, u32 texel_index, u32 offset) {
        block.AppendNewInst(Opcode::ImageFetch,
            {descriptor, Value{texel_index}, Value{}, Value{}, Value{}});
        block.back().SetFlags(image);
        const Value pixel{&block.back()};
        block.AppendNewInst(Opcode::CompositeExtractF32x4,
                            {pixel, Value{u32{0}}});
        const Value channel{&block.back()};
        block.AppendNewInst(Opcode::BitCastU32F32, {channel});
        const Value bits{&block.back()};
        block.AppendNewInst(Opcode::WriteStorage32,
                            {Value{u32{0}}, Value{offset}, bits});
    };
    // First and last selected descriptors must remain distinct. The
    // second index is non-immediate IR, not a constant OpAccessChain index.
    fetch_and_commit(Value{u32{0}}, 4, 0);
    // Actual runtime guest descriptor selection: read the SSBO word
    // at byte offset 12; index is NOT a constant IR expression.
    block.AppendNewInst(Opcode::LoadStorage32,
                        {Value{u32{0}}, Value{u32{12}}});
    const Value source_descriptor_index{&block.back()};
    // The guest shader itself masks the SSBO-selected descriptor to [0,1].
    block.AppendNewInst(Opcode::BitwiseAnd32,
                        {source_descriptor_index, Value{u32{1}}});
    const Value runtime_descriptor_index{&block.back()};
    fetch_and_commit(runtime_descriptor_index, 8, 4);
    // The real 2D sampled-image path reads TIC/TSC as a combined
    // sampler+view descriptor. Fetch pixel (1,0) at integer LOD 0 and
    // publish its red channel in the same actual SSBO commit.
    block.AppendNewInst(Opcode::CompositeConstructU32x2,
                        {Value{u32{1}}, Value{u32{0}}});
    const Value pixel_coords{&block.back()};
    block.AppendNewInst(Opcode::ImageFetch,
        {Value{u32{0}}, pixel_coords, Value{}, Value{u32{0}}, Value{}});
    Shader::IR::TextureInstInfo sampled_info{};
    sampled_info.raw = static_cast<u32>(Shader::TextureType::Color2D) << 16;
    block.back().SetFlags(sampled_info);
    const Value sampled_pixel{&block.back()};
    block.AppendNewInst(Opcode::CompositeExtractF32x4,
                        {sampled_pixel, Value{u32{0}}});
    const Value sampled_red{&block.back()};
    block.AppendNewInst(Opcode::BitCastU32F32, {sampled_red});
    const Value sampled_bits{&block.back()};
    block.AppendNewInst(Opcode::WriteStorage32,
                        {Value{u32{0}}, Value{u32{8}}, sampled_bits});
    Shader::Profile profile{};
    profile.supported_spirv = 0x00010500;
    profile.unified_descriptor_binding = true;
    profile.support_descriptor_aliasing = true;
    // The live G07 SSBO value chooses a uniform texel-buffer descriptor.
    // Its selected Vulkan device must advertise non-uniform indexing;
    // this is an allowed-path fixture, not a fallback binding.
    profile.support_uniform_texel_buffer_array_nonuniform_indexing = true;
    Shader::Backend::Bindings bindings{};
    NativeSpirvCbufBoundsScope native_bounds;
    const auto words = Shader::Backend::SPIRV::EmitSPIRV(
        profile, Shader::RuntimeInfo{}, program, bindings);
    Require(words.size() > 5 && words[0] == 0x07230203U,
            "G07 real texture/SSBO module missing");
    u32 image_fetches{}, storage_writes{}, descriptor_chains{};
    for (std::size_t at = 5; at < words.size();) {
        const u32 n = words[at] >> 16;
        Require(n && n <= words.size() - at, "G07 malformed SPIR-V");
        const u32 op = words[at] & 0xffffU;
        image_fetches += op == static_cast<u32>(spv::Op::OpImageFetch);
        storage_writes += op == static_cast<u32>(spv::Op::OpStore);
        descriptor_chains += op == static_cast<u32>(spv::Op::OpAccessChain);
        at += n;
    }
    Require(image_fetches == 3 && storage_writes >= 3 &&
            descriptor_chains >= 2,
            "G07 real source failed to commit texel and sampled 2D image resources");
    const auto file_name = prefix + "-g07-texel-ssbo.spv";
    std::ofstream file{file_name, std::ios::binary | std::ios::trunc};
    Require(bool(file), "cannot open G07 real SPIR-V output");
    file.write(reinterpret_cast<const char*>(words.data()),
               static_cast<std::streamsize>(words.size() * sizeof(u32)));
    Require(bool(file), "cannot write G07 real SPIR-V output");
    std::printf("G07_REAL_NATIVE_TEXEL_SSBO_SPIRV_EMITTED words=%zu reads=%u stores=%u\n",
                words.size(), image_fetches, storage_writes);
    // Actual backend negative: an unbounded guest SSBO word must not be
    // accepted as a Vulkan texture descriptor, even if two views exist.
    Shader::ObjectPool<Shader::IR::Inst> unsafe_pool{8};
    Shader::IR::Block unsafe_block{unsafe_pool};
    Shader::IR::Program unsafe_program{};
    unsafe_program.stage = Shader::Stage::Compute;
    unsafe_program.workgroup_size = {1, 1, 1};
    unsafe_program.blocks.push_back(&unsafe_block);
    auto& unsafe_node = unsafe_program.syntax_list.emplace_back();
    unsafe_node.type = Shader::IR::AbstractSyntaxNode::Type::Block;
    unsafe_node.data.block = &unsafe_block;
    unsafe_program.syntax_list.emplace_back().type =
        Shader::IR::AbstractSyntaxNode::Type::Return;
    Shader::TextureBufferDescriptor unbounded_texel{};
    unbounded_texel.count = 2;
    unsafe_program.info.texture_buffer_descriptors.push_back(unbounded_texel);
    unsafe_program.info.storage_buffers_descriptors.push_back({0, 0, 1, false});
    unsafe_program.info.used_storage_buffer_types = Shader::IR::Type::U32;
    unsafe_block.AppendNewInst(Opcode::LoadStorage32,
                               {Value{u32{0}}, Value{u32{12}}});
    const Value unsafe_index{&unsafe_block.back()};
    unsafe_block.AppendNewInst(Opcode::ImageFetch,
        {unsafe_index, Value{u32{4}}, Value{}, Value{}, Value{}});
    unsafe_block.back().SetFlags(image);
    bool real_unbounded_refused = false;
    try {
        (void)Shader::Backend::SPIRV::EmitSPIRV(
            profile, Shader::RuntimeInfo{}, unsafe_program, bindings);
    } catch (const std::exception& e) {
        real_unbounded_refused = std::string_view(e.what()).find(
            "Native dynamic image descriptor index unbounded")
                != std::string_view::npos;
    }
    Require(real_unbounded_refused,
        "G01 actual unbounded guest descriptor index was not rejected");
    std::puts("G01_REAL_NATIVE_DYNAMIC_DESCRIPTOR_OOB_FAIL_CLOSED_PASS");
}

// G02: the ACTUAL SPIR-V backend must emit a fully split transform-feedback
// output: two vec2 declarations at the same generic location, with disjoint
// component decorations and byte ranges in one 16-byte guest stream.
static void VerifyRealTransformFeedbackSpirv(const std::string& prefix) {
    using Shader::IR::Opcode;
    using Shader::IR::Value;
    using Shader::IR::Attribute;
    Shader::ObjectPool<Shader::IR::Inst> pool{16};
    Shader::IR::Block block{pool};
    Shader::IR::Program program{};
    program.stage=Shader::Stage::VertexB;
    program.blocks.push_back(&block);
    for (const auto attr : {Attribute::Generic0X, Attribute::Generic0Y,
                            Attribute::Generic0Z, Attribute::Generic0W}) {
        program.info.stores.Set(attr);
        block.AppendNewInst(Opcode::SetAttribute,
                            {Value{attr}, Value{f32{2.5f}}, Value{u32{0}}});
    }
    auto& node=program.syntax_list.emplace_back();
    node.type=Shader::IR::AbstractSyntaxNode::Type::Block;
    node.data.block=&block;
    program.syntax_list.emplace_back().type=
        Shader::IR::AbstractSyntaxNode::Type::Return;
    Shader::RuntimeInfo runtime{};
    runtime.xfb_count=36;
    runtime.xfb_varyings[32].buffer=0;
    runtime.xfb_varyings[32].stream=0;
    runtime.xfb_varyings[32].stride=16;
    runtime.xfb_varyings[32].offset=0;
    runtime.xfb_varyings[32].components=2;
    runtime.xfb_varyings[34].buffer=0;
    runtime.xfb_varyings[34].stream=0;
    runtime.xfb_varyings[34].stride=16;
    runtime.xfb_varyings[34].offset=8;
    runtime.xfb_varyings[34].components=2;
    Shader::Profile profile{};
    profile.supported_spirv=0x00010500;
    Shader::Backend::Bindings bindings{};
    const auto words=Shader::Backend::SPIRV::EmitSPIRV(
        profile,runtime,program,bindings);
    Require(words.size()>5 && words[0]==0x07230203U,
            "real G02 transform-feedback emitter returned no SPIR-V");
    u32 stores{},xfb_decorations{},offset0{},offset8{},component2{},xfb_mode{};
    for (std::size_t i=5;i<words.size();) {
        const u32 word=words[i],count=word>>16,op=word&0xffffU;
        Require(count && count<=words.size()-i,"malformed G02 SPIR-V");
        if (op==static_cast<u32>(spv::Op::OpStore))++stores;
        if (op==static_cast<u32>(spv::Op::OpExecutionMode) && count>=3 &&
            words[i+2]==11U /* SPIR-V ExecutionMode Xfb */)++xfb_mode;
        if (op==static_cast<u32>(spv::Op::OpDecorate) && count>=4) {
            const auto decoration=words[i+2];
            if(decoration==36U /* SPIR-V Decoration XfbBuffer */)++xfb_decorations;
            if(decoration==35U /* SPIR-V Decoration Offset */) {
                offset0+=words[i+3]==0;
                offset8+=words[i+3]==8;
            }
            if(decoration==31U /* SPIR-V Decoration Component */)
                component2+=words[i+3]==2;
        }
        i+=count;
    }
    if (!(stores>=4 && xfb_decorations>=2 && offset0>=1 &&
          offset8>=1 && component2>=1 && xfb_mode>=1)) {
        std::fprintf(stderr,
                     "G02_REAL_XFB_OWNER_DIAGNOSTIC stores=%u buffer=%u "
                     "offset0=%u offset8=%u component2=%u mode=%u words=%zu\\n",
                     stores,xfb_decorations,offset0,offset8,component2,
                     xfb_mode,words.size());
    }
    Require(stores>=4 && xfb_decorations>=2 && offset0>=1 &&
            offset8>=1 && component2>=1 && xfb_mode>=1,
            "actual G02 XFB streams did not split/store four components");
    const auto path=prefix+"-xfb-split.spv";
    std::ofstream file{path,std::ios::binary|std::ios::trunc};
    Require(bool(file),"unable to write real G02 transform-feedback SPIR-V");
    file.write(reinterpret_cast<const char*>(words.data()),
               static_cast<std::streamsize>(words.size()*sizeof(u32)));
    Require(bool(file),"incomplete real G02 transform-feedback module");
    // An Xfb execution mode cannot belong to Fragment. The ACTUAL native
    // emitter must reject the stage instead of exporting an invalid module.
    program.stage=Shader::Stage::Fragment;
    bool invalid_stage_refused{};
    try {
        (void)Shader::Backend::SPIRV::EmitSPIRV(
            profile,runtime,program,bindings);
    } catch (const std::exception& exception) {
        invalid_stage_refused=std::string(exception.what()).find(
            "Transform feedback on unsupported shader stage") != std::string::npos;
    }
    Require(invalid_stage_refused,
            "native G02 Xfb Fragment stage silently accepted");
    std::printf("P2_G02_REAL_XFB_SPLIT_SPIRV_EMITTED words=%zu stores=%u stage_refused=1\n",
                words.size(),stores);
}

// Lichii #3471: indexed stores use ONLY header output-map locations, while
// direct SetAttribute outputs remain declared even if omitted by the map.
// Run the actual shader reflection and SPIR-V emitter for NS1 and native NS2.
static void VerifyIndexedStoreDirectOutputs(const std::string& prefix) {
    using namespace Shader;
    using IR::Attribute;
    using IR::Opcode;
    using IR::Value;
    for (const bool native : {false,true}) {
        ObjectPool<IR::Inst> pool{16};
        IR::Block block{pool};
        IR::Program program{};
        program.stage=Stage::VertexB;
        program.blocks.push_back(&block);
        program.post_order_blocks.push_back(&block);
        // A merged VertexA program may carry an inherited header-only output:
        // it must not be reinterpreted as a new direct store.
        program.info.stores.Set(Attribute::Generic3X);
        block.AppendNewInst(Opcode::SetAttributeIndexed,
                            {Value{u32{0x80}},Value{f32{1.25f}},Value{u32{0}}});
        block.AppendNewInst(Opcode::SetAttribute,
                            {Value{Attribute::Generic2X},Value{f32{2.25f}},Value{u32{0}}});
        auto& node=program.syntax_list.emplace_back();
        node.type=IR::AbstractSyntaxNode::Type::Block;
        node.data.block=&block;
        program.syntax_list.emplace_back().type=IR::AbstractSyntaxNode::Type::Return;

        SyntheticSource env{Stage::VertexB,native};
        env.SetIndexedOutputMap(0,15);
        Optimization::CollectShaderInfoPass(env,program);
        Require(program.info.stores_indexed_attributes,
                "actual SetAttributeIndexed was not collected");
        Require(program.info.stores.Generic(0)&&program.info.stores.Generic(2)&&
                !program.info.stores.Generic(3),
                "output map removed direct output or retained inherited output");
        Require(program.info.indexed_stores.Generic(0)&&
                !program.info.indexed_stores.Generic(2)&&
                !program.info.indexed_stores.Generic(3),
                "indexed store gained forbidden direct-only outputs");
        Require(!program.info.indexed_stores.AnyComponent(Attribute::PositionX),
                "indexed store invented position");

        Profile profile{};
        profile.supported_spirv=0x00010500;
        Backend::Bindings bindings{};
        const auto words=Backend::SPIRV::EmitSPIRV(profile,RuntimeInfo{},program,bindings);
        Require(words.size()>5&&words[0]==0x07230203U,
                "indexed/direct output shader emitted no SPIR-V");
        bool direct_location=false,map_location=false,map_case=false;
        bool rogue_case=false;
        u32 dispatch_count{};
        for (size_t i=5;i<words.size();) {
            const u32 n=words[i]>>16;
            const auto op=words[i]&0xffffU;
            Require(n&&n<=words.size()-i,"invalid indexed-store SPIR-V record");
            if (op==static_cast<u32>(spv::Op::OpDecorate) && n>=4 &&
                words[i+2]==30U /* Location */) {
                direct_location|=words[i+3]==2U;
                map_location|=words[i+3]==0U;
            }
            if (op==static_cast<u32>(spv::Op::OpSwitch) && n>=3) {
                ++dispatch_count;
                for (u32 j=3;j+1<n;j+=2) {
                    const u32 attr=words[i+j];
                    map_case|=attr==(static_cast<u32>(Attribute::Generic0X)>>2);
                    rogue_case|=attr==(static_cast<u32>(Attribute::Generic2X)>>2)||
                                attr==(static_cast<u32>(Attribute::Generic3X)>>2);
                }
            }
            i+=n;
        }
        Require(map_location&&direct_location&&map_case&&!rogue_case&&dispatch_count>=1,
                "indexed store dispatch/outputs diverged from guest header and direct IR");
        const auto name=prefix+(native?"-native":"-ns1")+"-indexed-direct-output.spv";
        std::ofstream out{name,std::ios::binary|std::ios::trunc};
        Require(bool(out),"unable to write indexed/direct output SPIR-V");
        out.write(reinterpret_cast<const char*>(words.data()),
                  static_cast<std::streamsize>(words.size()*sizeof(u32)));
        Require(bool(out),"incomplete indexed/direct output SPIR-V module");
    }
    std::puts("INDEXED_DIRECT_OUTPUT_SPIRV_PASS ns1_ns2=1 header_g0=1 direct_g2=1 inherited_g3_excluded=1 dispatch_exact=1");
}

// P2.4/G03: exercise actual non-generic tessellation patch inputs/outputs.
// The SPIR-V backend must not treat TessLevelOuter/Inner as generic location
// attributes: they are built-in Patch variables on *different* stages.
static void VerifyRealTessPatchSpirv(const std::string& prefix) {
    using Shader::IR::Opcode;
    using Shader::IR::Patch;
    using Shader::IR::Value;
    constexpr std::array<Patch, 6> patches{
        Patch::TessellationLodLeft, Patch::TessellationLodTop,
        Patch::TessellationLodRight, Patch::TessellationLodBottom,
        Patch::TessellationLodInteriorU, Patch::TessellationLodInteriorV,
    };
    for (const Shader::Stage stage : {Shader::Stage::TessellationControl,
                                      Shader::Stage::TessellationEval}) {
        const bool control = stage == Shader::Stage::TessellationControl;
        Shader::ObjectPool<Shader::IR::Inst> pool{32};
        Shader::IR::Block block{pool};
        Shader::IR::Program program{};
        program.stage = stage;
        program.invocations = 3;
        program.blocks.push_back(&block);
        if (control) {
            program.info.stores_tess_level_outer = true;
            program.info.stores_tess_level_inner = true;
        }
        for (const Patch patch : patches) {
            if (control) {
                block.AppendNewInst(
                    Opcode::SetPatch, {Value{patch}, Value{f32{2.5f}}});
            }
            block.AppendNewInst(Opcode::GetPatch, {Value{patch}});
        }
        auto& node = program.syntax_list.emplace_back();
        node.type = Shader::IR::AbstractSyntaxNode::Type::Block;
        node.data.block = &block;
        program.syntax_list.emplace_back().type =
            Shader::IR::AbstractSyntaxNode::Type::Return;
        Shader::Backend::Bindings bindings{};
        Shader::Profile profile{};
        profile.supported_spirv = 0x00010500;
        Shader::RuntimeInfo runtime{};
        runtime.tess_primitive = Shader::TessPrimitive::Triangles;
        runtime.tess_spacing = Shader::TessSpacing::Equal;
        std::vector<u32> words;
        try {
            words = Shader::Backend::SPIRV::EmitSPIRV(
                profile, runtime, program, bindings);
        } catch (const std::exception& ex) {
            std::fprintf(stderr, "Real TCS/TES patch emitter: %s\n", ex.what());
            Require(false, "tessellation patch ABI unexpectedly rejected");
        }
        Require(words.size() > 5 && words[0] == 0x07230203U,
                "TCS/TES patch emitter produced no SPIR-V");
        // Stable wire-format SPIR-V decoration/builtin numbers, independent
        // of the scoped/unscoped C++ enumerator spelling in pinned headers.
        constexpr u32 DecorationBuiltIn = 11U;
        constexpr u32 DecorationPatch = 15U;
        constexpr u32 BuiltInTessLevelOuter = 11U;
        constexpr u32 BuiltInTessLevelInner = 12U;
        u32 reads{}, writes{}, outer{}, inner{}, patch_decorations{};
        for (std::size_t i = 5; i < words.size();) {
            const u32 op = words[i], count = op >> 16;
            Require(count && count <= words.size() - i,
                    "malformed real TCS/TES patch module");
            reads += (op & 0xffffU) == static_cast<u32>(spv::Op::OpLoad);
            writes += (op & 0xffffU) == static_cast<u32>(spv::Op::OpStore);
            if ((op & 0xffffU) == static_cast<u32>(spv::Op::OpDecorate) &&
                count >= 3) {
                patch_decorations += words[i + 2] == DecorationPatch;
                if (count >= 4 &&
                    words[i + 2] == DecorationBuiltIn) {
                    outer += words[i + 3] == BuiltInTessLevelOuter;
                    inner += words[i + 3] == BuiltInTessLevelInner;
                }
            }
            i += count;
        }
        Require(reads >= 6 && (!control || writes >= 6),
                "TCS/TES real patch levels not loaded/stored");
        Require(outer >= 1 && inner >= 1 && patch_decorations >= 2,
                "TCS/TES SPIR-V built-in Patch decorations missing");
        const auto path = prefix +
            (control ? "-tess-control.spv" : "-tess-eval.spv");
        std::ofstream file{path, std::ios::binary | std::ios::trunc};
        Require(bool(file), "cannot open real TCS/TES patch module output");
        file.write(reinterpret_cast<const char*>(words.data()),
                   static_cast<std::streamsize>(words.size() * sizeof(u32)));
        Require(bool(file), "cannot write real TCS/TES patch module output");
        std::printf("P2_4_REAL_TESS_%s_PATCH_SPIRV_EMITTED slots=6 words=%zu\n",
                    control ? "CONTROL" : "EVAL", words.size());
    }
}

// Exercise a genuine native SUST.BA.B32 instruction, not hand-built image IR.
static void VerifyNativeByteAddressedStore(const std::string& prefix) {
    std::array<u8, 0x50> header{};
    constexpr u32 pred = 7U << 12;
    std::vector<u8> code;
    Emit(code, pred | 0x802U | (1U << 16), 0x12345678U, 15U << 8);
    Emit(code, pred | 0x802U | (2U << 16), 8U, 15U << 8);
    Emit(code, pred | 0x802U | (3U << 16), 1U, 15U << 8);
    Emit(code, pred | 0xb9dU | (2U << 24), 1U | (3U << 29), 0x0010a900U);
    Emit(code, pred | 0x94dU, 0, 7U << 23);
    const auto compile = [&](Shader::TexturePixelFormat format, Shader::TextureType type,
                             bool packed_support = false) {
        auto image = BuildMaxwellShaderImage(header, code, static_cast<u32>(Shader::Stage::Compute));
        Require(image.ValidForCompiler(), "native byte-addressed SUST lowering missing");
        auto source = std::make_unique<SyntheticSource>(Shader::Stage::Compute);
        source->texture_type = type;
        source->texture_format = format;
        Require(!source->HasNativeInstructions(), "ordinary Maxwell environment marked native");
        auto env = NativeMaxwellEnvironment::CreateComputeOwned(std::move(source), std::move(image));
        Require(env && env->HasNativeInstructions(), "native SUST environment missing");
        Shader::HostTranslateInfo host{};
        host.min_ssbo_alignment = 64;
        host.support_byte_addressed_r16 = packed_support;
        Shader::Profile profile{};
        profile.supported_spirv = 0x00010500;
        profile.unified_descriptor_binding = true;
        return CompileReviewedNativeComputeSpirv(*env, host, profile, Shader::RuntimeInfo{});
    };
    const auto compiled = compile(Shader::TexturePixelFormat::R32_UINT, Shader::TextureType::Color2D);
    Require(compiled.ComputeMetadataReady() && compiled.info->image_descriptors.size() == 1,
            "B32 SUST real compiler reflection absent");
    const auto& desc = compiled.info->image_descriptors.front();
    Require(desc.is_byte_addressed && desc.is_integer && desc.is_written &&
            desc.type == Shader::TextureType::Color2D &&
            desc.format == Shader::ImageFormat::R32_UINT && desc.count == 1,
            "B32 SUST lost physical R32_UINT storage contract");
    u32 writes{}, coherent{};
    for (std::size_t at = 5; at < compiled.words.size();) {
        const u32 n = compiled.words[at] >> 16;
        Require(n && n <= compiled.words.size() - at, "B32 malformed SPIR-V");
        const u32 op = compiled.words[at] & 0xffffU;
        writes += op == static_cast<u32>(spv::Op::OpImageWrite);
        coherent += op == static_cast<u32>(spv::Op::OpDecorate) && n >= 3 &&
                    compiled.words[at + 2] == static_cast<u32>(spv::DecorationCoherent);
        at += n;
    }
    Require(writes == 1 && coherent >= 1, "B32 SUST lost coherent image write");
    const auto packed = compile(Shader::TexturePixelFormat::R16_FLOAT, Shader::TextureType::Color2D);
    Require(packed.status == NativeSpirvStatus::CompilationFailed && packed.words.empty(),
            "B32 store incorrectly accepted packed R16");
    const auto wrong_type = compile(Shader::TexturePixelFormat::R32_UINT, Shader::TextureType::Color1D);
    Require(wrong_type.status == NativeSpirvStatus::CompilationFailed && wrong_type.words.empty(),
            "B32 store incorrectly accepted a non-2D texture");
    std::ofstream file{prefix + "-byte-addressed-b32.spv", std::ios::binary | std::ios::trunc};
    Require(bool(file), "cannot open B32 SPIR-V output");
    file.write(reinterpret_cast<const char*>(compiled.words.data()),
               static_cast<std::streamsize>(compiled.words.size() * sizeof(u32)));
    Require(bool(file), "cannot write B32 SPIR-V output");
    std::puts("REAL_NATIVE_B32_BYTE_ADDRESSED_STORE_EMITTED");
    const auto packed_enabled = compile(Shader::TexturePixelFormat::R16_FLOAT,
                                        Shader::TextureType::Color2D, true);
    Require(packed_enabled.ComputeMetadataReady() &&
            packed_enabled.info->image_descriptors.size() == 1,
            "Packed R16 owner did not compile a native B32 store");
    const auto& packed_desc = packed_enabled.info->image_descriptors.front();
    Require(packed_desc.is_byte_addressed && packed_desc.is_integer && packed_desc.is_written &&
            !packed_desc.is_read && packed_desc.type == Shader::TextureType::Color2D &&
            packed_desc.format == Shader::ImageFormat::R32_UINT && packed_desc.count == 1,
            "Packed R16 store lost its physical R32_UINT shadow contract");
    const auto packed_wrong_type = compile(Shader::TexturePixelFormat::R16_FLOAT,
                                           Shader::TextureType::Color1D, true);
    Require(packed_wrong_type.status == NativeSpirvStatus::CompilationFailed &&
            packed_wrong_type.words.empty(), "Packed R16 accepted a non-2D texture");
    std::ofstream packed_file{prefix + "-byte-addressed-r16.spv",
                              std::ios::binary | std::ios::trunc};
    Require(bool(packed_file), "cannot open packed R16 SPIR-V output");
    packed_file.write(reinterpret_cast<const char*>(packed_enabled.words.data()),
                     static_cast<std::streamsize>(packed_enabled.words.size() * sizeof(u32)));
    Require(bool(packed_file), "cannot write packed R16 SPIR-V output");
    std::puts("REAL_NATIVE_R16_BYTE_ADDRESSED_STORE_EMITTED");
}

// Round-trip a native formatted surface read into a write using the real
// shared compiler. The descriptor reflects both directions and the actual
// dimension. Host pixel contents are not executed by this witness.
static void VerifyNativeFormattedSurface(const std::string& prefix) {
    constexpr u32 pred = 7U << 12;
    std::array<u8, 0x50> header{};
    struct Case { u32 dimension, mask; Shader::TextureType type; const char* name; };
    const std::array cases{
        Case{0, 1, Shader::TextureType::Color1D, "1d-r"},
        Case{1, 3, Shader::TextureType::Buffer, "buffer-rg"},
        Case{3, 3, Shader::TextureType::Color2D, "2d-rg"},
        Case{4, 15, Shader::TextureType::ColorArray2D, "array-rgba"},
        Case{5, 1, Shader::TextureType::Color3D, "3d-r"},
    };
    for (const auto& test : cases) {
        std::vector<u8> code;
        for (u32 reg = 8; reg < 11; ++reg)
            Emit(code, pred | 0x802U | (reg << 16), 0U, 15U << 8);
        Emit(code, pred | 0xb97U | (4U << 16) | (8U << 24),
             test.dimension << 29, 0x001e0000U | (test.mask << 8));
        Emit(code, pred | 0xb9bU | (8U << 24),
             4U | (test.dimension << 29), 0x00100000U | (test.mask << 8));
        Emit(code, pred | 0x94dU, 0, 7U << 23);
        auto image = BuildMaxwellShaderImage(header, code, static_cast<u32>(Shader::Stage::Compute));
        Require(image.ValidForCompiler(), "native formatted surface lowering missing");
        auto source = std::make_unique<SyntheticSource>(Shader::Stage::Compute);
        source->texture_type = test.type;
        auto env = NativeMaxwellEnvironment::CreateComputeOwned(std::move(source), std::move(image));
        Require(bool(env), "native formatted surface environment missing");
        Shader::HostTranslateInfo host{};
        host.min_ssbo_alignment = 64;
        Shader::Profile profile{};
        profile.supported_spirv = 0x00010500;
        profile.unified_descriptor_binding = true;
        profile.support_typeless_image_loads = true;
        const auto compiled = CompileReviewedNativeComputeSpirv(*env, host, profile, Shader::RuntimeInfo{});
        Require(compiled.ComputeMetadataReady(), "native formatted surface compilation failed");
        if (test.type == Shader::TextureType::Buffer) {
            Require(compiled.info->image_buffer_descriptors.size() == 1 &&
                    compiled.info->image_buffer_descriptors.front().is_read &&
                    compiled.info->image_buffer_descriptors.front().is_written &&
                    compiled.info->image_descriptors.empty(), "native formatted texel reflection mismatch");
        } else {
            Require(compiled.info->image_descriptors.size() == 1 &&
                    compiled.info->image_descriptors.front().type == test.type &&
                    compiled.info->image_descriptors.front().is_read &&
                    compiled.info->image_descriptors.front().is_written,
                    "native formatted storage image reflection mismatch");
        }
        u32 reads{}, writes{};
        for (std::size_t at = 5; at < compiled.words.size();) {
            const u32 n = compiled.words[at] >> 16;
            Require(n && n <= compiled.words.size() - at, "formatted surface malformed SPIR-V");
            const u32 op = compiled.words[at] & 0xffffU;
            reads += op == static_cast<u32>(spv::Op::OpImageRead);
            writes += op == static_cast<u32>(spv::Op::OpImageWrite);
            at += n;
        }
        Require(reads == 1 && writes == 1, "native formatted surface read/write optimized away");
        std::ofstream file{prefix + "-surface-" + test.name + ".spv", std::ios::binary | std::ios::trunc};
        Require(bool(file), "cannot open formatted surface module");
        file.write(reinterpret_cast<const char*>(compiled.words.data()),
                   static_cast<std::streamsize>(compiled.words.size() * sizeof(u32)));
        Require(bool(file), "cannot write formatted surface module");
    }
    std::puts("REAL_NATIVE_FORMATTED_SURFACE_MODULES_EMITTED");
}

// Exercise the real late IR budget pass on multiple reflected programs.
static void VerifyFinalStorageBudget() {
    using namespace Shader;
    IR::Program first{}, second{};
    first.stage = Stage::VertexB;
    second.stage = Stage::Fragment;
    first.info.storage_buffers_descriptors.push_back({0, 0, 2, false});
    second.info.storage_buffers_descriptors.push_back({0, 0, 1, false});
    HostTranslateInfo host{};
    host.max_per_stage_descriptor_storage_buffers = 2;
    host.max_descriptor_set_storage_buffers = 3;
    const std::array programs{&first, &second};
    const auto check = [&](u32 a, u32 b, bool expected) {
        first.info.storage_buffers_descriptors[0].count = a;
        second.info.storage_buffers_descriptors[0].count = b;
        bool accepted = true;
        try {
            Optimization::LimitPipelineSampledTextureArrays(programs, host);
        } catch (const std::exception&) {
            accepted = false;
        }
        Require(accepted == expected, "fixed SSBO stage/set capacity mismatch");
        Require(first.info.storage_buffers_descriptors[0].count == a &&
                second.info.storage_buffers_descriptors[0].count == b,
                "fixed SSBO descriptors must never be truncated");
    };
    check(2, 1, true);
    check(3, 1, false);
    check(2, 2, false);
    check(0, 1, false);
    host.max_per_stage_descriptor_storage_buffers = 0;
    host.max_descriptor_set_storage_buffers = 0;
    check(2, 2, true);
    Require(host.StorageBufferLimit(8) == 8, "default host SSBO capacity changed");
    host.max_descriptor_set_storage_buffers = 2;
    Require(host.StorageBufferLimit(8) == 2, "set capacity must limit reflection");
    std::puts("REAL_FINAL_STORAGE_BUDGET_IR_PASS");
}

static void VerifyFinalSampledBudget(const std::string& prefix) {
    using namespace Shader;
    using IR::Opcode;
    using IR::Value;
    ObjectPool<IR::Inst> pool{32};
    IR::Block block{pool};
    IR::Program first{}, second{};
    first.stage = Stage::Compute;
    first.workgroup_size = {1, 1, 1};
    first.blocks.push_back(&block);
    first.post_order_blocks.push_back(&block);
    auto& node = first.syntax_list.emplace_back();
    node.type = IR::AbstractSyntaxNode::Type::Block;
    node.data.block = &block;
    first.syntax_list.emplace_back().type = IR::AbstractSyntaxNode::Type::Return;
    second.stage = Stage::Fragment;
    const auto add = [](Info& info, u32 count, u32 offset) {
        TextureDescriptor desc{};
        desc.type = TextureType::Color2D;
        desc.count = count;
        desc.cbuf_offset = offset;
        desc.size_shift = 2;
        info.texture_descriptors.push_back(desc);
    };
    add(first.info, 9, 0);
    add(first.info, 3, 64);
    add(second.info, 8, 0);
    add(second.info, 1, 64);
    TextureBufferDescriptor texel{};
    texel.count = 2;
    second.info.texture_buffer_descriptors.push_back(texel);
    first.info.storage_buffers_descriptors.push_back({0, 0, 1, false});
    first.info.used_storage_buffer_types = IR::Type::U32;
    block.AppendNewInst(Opcode::LoadStorage32, {Value{0U}, Value{0U}});
    const Value runtime_index{&block.back()};
    block.AppendNewInst(Opcode::CompositeConstructU32x2, {Value{0U}, Value{0U}});
    const Value coords{&block.back()};
    const auto fetch = [&](u32 index) {
        block.AppendNewInst(Opcode::ImageFetch,
                            {runtime_index, coords, Value{}, Value{0U}, Value{}});
        IR::TextureInstInfo flags{};
        flags.type.Assign(TextureType::Color2D);
        flags.descriptor_index.Assign(index);
        block.back().SetFlags(flags);
        return &block.back();
    };
    auto* a = fetch(0);
    auto* b = fetch(1);
    // Pre-existing bounds are part of the production texture pass contract.
    // The test uses an explicit literal for the unshrunk second descriptor.
    b->SetArg(0, Value{2U});
    HostTranslateInfo host{};
    host.max_per_stage_descriptor_samplers = 16;
    host.max_per_stage_descriptor_sampled_images = 16;
    host.max_per_stage_resources = 16;
    host.max_descriptor_set_samplers = 12;
    host.max_descriptor_set_sampled_images = 14;
    const std::array programs{&first, &second};
    Optimization::LimitPipelineSampledTextureArrays(programs, host);
    Require(first.info.texture_descriptors[0].count == 4 &&
            first.info.texture_descriptors[1].count == 3 &&
            second.info.texture_descriptors[0].count == 4 &&
            second.info.texture_descriptors[1].count == 1 &&
            second.info.texture_buffer_descriptors[0].count == 2,
            "late budget failed to preserve small arrays and fixed descriptors");
    Require(a->Arg(0).InstRecursive()->GetOpcode() == Opcode::UMin32 &&
            a->Arg(0).InstRecursive()->Arg(1).U32() == 3 &&
            b->Arg(0).IsImmediate() && b->Arg(0).U32() == 2,
            "late budget failed to rewrite actual sampled array consumer");
    Profile profile{};
    profile.supported_spirv = 0x00010500;
    profile.unified_descriptor_binding = true;
    profile.support_descriptor_aliasing = true;
    profile.support_sampled_image_array_nonuniform_indexing = true;
    Backend::Bindings bindings{};
    NativeSpirvCbufBoundsScope native_bounds;
    const auto words = Backend::SPIRV::EmitSPIRV(profile, RuntimeInfo{}, first, bindings);
    Require(words.size() > 5 && words[0] == 0x07230203U, "late budget SPIR-V missing");
    std::ofstream file{prefix + "-late-sampled-budget.spv", std::ios::binary | std::ios::trunc};
    file.write(reinterpret_cast<const char*>(words.data()),
               static_cast<std::streamsize>(words.size() * sizeof(u32)));
    Require(bool(file), "late budget export failed");
    host.max_descriptor_set_samplers = 4;
    host.max_descriptor_set_sampled_images = 6;
    Optimization::LimitPipelineSampledTextureArrays(programs, host);
    Require(a->Arg(0).IsEmpty() && b->Arg(0).IsEmpty() &&
            first.info.texture_descriptors[0].count == 1 &&
            first.info.texture_descriptors[1].count == 1,
            "late budget singleton consumers retain stale array indices");
    host.max_descriptor_set_samplers = 3;
    bool refused{};
    try {
        Optimization::LimitPipelineSampledTextureArrays(programs, host);
    } catch (const std::exception&) {
        refused = true;
    }
    Require(refused && second.info.texture_buffer_descriptors[0].count == 2,
            "late budget silently discarded fixed resources");
    std::puts("REAL_FINAL_SAMPLED_BUDGET_IR_PASS");
}

// Run the actual selected constant propagation pass on guest bitfield IR.
// Shared NS1/NS2 compiler semantics; no copied arithmetic model.
static void VerifyConstantFoldImmediates() {
    using namespace Shader;
    using IR::Opcode;
    using IR::Value;
    const auto check = [](Opcode op, std::initializer_list<Value> args, u32 expected) {
        ObjectPool<IR::Inst> pool{32};
        IR::Block block{pool};
        IR::Program program{};
        program.blocks.push_back(&block);
        program.post_order_blocks.push_back(&block);
        block.AppendNewInst(op, args);
        const Value result{&block.back()};
        SyntheticSource env;
        Optimization::ConstantPropagationPass(env, program);
        const auto folded = result.Resolve();
        Require(folded.IsImmediate() && folded.U32() == expected,
                "guest immediate bitfield/shift constant folding mismatch");
    };
    check(Opcode::BitFieldInsert, {Value{0U}, Value{0xffffffffU}, Value{8U}, Value{4U}}, 0xf00U);
    check(Opcode::BitFieldInsert, {Value{0x12345678U}, Value{0xffffffffU}, Value{12U}, Value{0U}}, 0x12345678U);
    check(Opcode::BitFieldInsert, {Value{0x12345678U}, Value{0x9abcdef0U}, Value{0U}, Value{32U}}, 0x9abcdef0U);
    check(Opcode::BitFieldInsert, {Value{0x12345678U}, Value{0xffffffffU}, Value{32U}, Value{8U}}, 0x12345678U);
    check(Opcode::BitFieldInsert, {Value{0U}, Value{0xffffffffU}, Value{28U}, Value{8U}}, 0xf0000000U);
    check(Opcode::BitFieldUExtract, {Value{0xabcd1234U}, Value{28U}, Value{8U}}, 0xaU);
    check(Opcode::BitFieldUExtract, {Value{0xabcd1234U}, Value{32U}, Value{4U}}, 0U);
    check(Opcode::BitFieldUExtract, {Value{0xabcd1234U}, Value{0U}, Value{40U}}, 0xabcd1234U);
    check(Opcode::BitFieldSExtract, {Value{0x80000000U}, Value{28U}, Value{8U}}, 0xfffffff8U);
    check(Opcode::BitFieldSExtract, {Value{0xffffffffU}, Value{4U}, Value{0U}}, 0U);
    check(Opcode::BitFieldSExtract, {Value{0x80000000U}, Value{32U}, Value{4U}}, 0xffffffffU);
    check(Opcode::ShiftRightArithmetic32, {Value{0x80000000U}, Value{0xfffffff0U}}, 0xffffffffU);
    check(Opcode::ShiftRightArithmetic32, {Value{0x7fffffffU}, Value{40U}}, 0U);
    // Real dynamic register operands pass through the same shared Maxwell
    // translator for both guest generations. Verify the actual bitfield IR
    // is bounded before any backend sees it (not just selected afterward).
    for (bool native : {false, true}) {
        for (u32 kind = 0; kind < 3; ++kind) {
            ObjectPool<IR::Inst> pool{64};
            IR::Block block{pool};
            SyntheticSource env{Stage::Compute, native};
            Maxwell::TranslatorVisitor translator{env, block};
            const u64 word = (2ULL << 8) | (3ULL << 20) | (4ULL << 39) | 1ULL;
            if (kind == 2) {
                translator.BFI_reg(word);
            } else {
                translator.BFE_reg(word | (kind == 1 ? 1ULL << 48 : 0ULL));
            }
            const auto opcode = kind == 2 ? Opcode::BitFieldInsert :
                                kind == 1 ? Opcode::BitFieldSExtract : Opcode::BitFieldUExtract;
            const size_t offset_arg = kind == 2 ? 2 : 1;
            u32 bounded{};
            for (auto& inst : block.Instructions()) {
                if (inst.GetOpcode() != opcode || inst.Arg(offset_arg).IsImmediate()) continue;
                const auto* offset = inst.Arg(offset_arg).InstRecursive();
                const auto* count = inst.Arg(offset_arg + 1).InstRecursive();
                Require(offset && offset->GetOpcode() == Opcode::UMin32 &&
                        offset->Arg(1).IsImmediate() && offset->Arg(1).U32() == 31U,
                        "dynamic BFE/BFI offset is not bounded before emission");
                Require(count && count->GetOpcode() == Opcode::UMin32,
                        "dynamic BFE/BFI width is not bounded before emission");
                ++bounded;
            }
            Require(bounded == 1, "dynamic BFE/BFI did not reach its bounded IR operation");
        }
    }
    // Exercise the real register translators in both guest modes. The
    // unselected arm must not contain a shift outside the 32-bit domain.
    for (bool native : {false, true}) {
        for (bool wrapped : {false, true}) {
            for (u32 kind = 0; kind < 3; ++kind) {
                ObjectPool<IR::Inst> pool{64};
                IR::Block block{pool};
                SyntheticSource env{Stage::Compute, native};
                Maxwell::TranslatorVisitor translator{env, block};
                const u64 word = (2ULL << 8) | (3ULL << 20) | 1ULL |
                                 (wrapped ? 1ULL << 39 : 0ULL);
                if (kind == 0) {
                    translator.SHL_reg(word);
                } else {
                    translator.SHR_reg(word | (kind == 2 ? 1ULL << 48 : 0ULL));
                }
                const auto opcode = kind == 0 ? Opcode::ShiftLeftLogical32 :
                                    kind == 1 ? Opcode::ShiftRightLogical32 :
                                                Opcode::ShiftRightArithmetic32;
                const IR::Inst* dynamic{};
                for (auto& inst : block.Instructions()) {
                    if (inst.GetOpcode() != opcode || inst.Arg(1).IsImmediate()) continue;
                    Require(!dynamic, "duplicate dynamic guest shift");
                    dynamic = &inst;
                    const auto* amount = inst.Arg(1).InstRecursive();
                    Require(amount && amount->GetOpcode() ==
                                (wrapped ? Opcode::BitwiseAnd32 : Opcode::UMin32) &&
                            amount->Arg(1).IsImmediate() && amount->Arg(1).U32() == 31U,
                            "dynamic guest shift operand is not bounded");
                }
                Require(dynamic, "missing dynamic guest shift");
                if (wrapped) continue;
                u32 saturation{};
                for (auto& inst : block.Instructions()) {
                    if (inst.GetOpcode() != Opcode::SelectU32 || inst.Arg(1).IsImmediate() ||
                        inst.Arg(1).InstRecursive() != dynamic) continue;
                    const auto fallback = inst.Arg(2);
                    if (kind != 2) {
                        Require(fallback.IsImmediate() && fallback.U32() == 0U,
                                "logical oversized shift does not return zero");
                    } else {
                        Require(!fallback.IsImmediate(), "signed saturation is not data dependent");
                        const auto* sign = fallback.InstRecursive();
                        Require(sign && sign->GetOpcode() == Opcode::ShiftRightArithmetic32 &&
                                sign->Arg(1).IsImmediate() && sign->Arg(1).U32() == 31U &&
                                !sign->Arg(0).IsImmediate() && !dynamic->Arg(0).IsImmediate() &&
                                sign->Arg(0).InstRecursive() == dynamic->Arg(0).InstRecursive(),
                                "signed oversized shift does not replicate the input sign");
                    }
                    ++saturation;
                }
                Require(saturation == 1, "missing guest shift saturation");
            }
        }
    }
    std::puts("REAL_GUEST_CONSTANT_FOLD_IMMEDIATES_PASS");
}

// Exercise the real constant propagation pass on proven and unproven masks.
static void VerifyPredicateMaskSMax() {
    using namespace Shader;
    using IR::Opcode;
    using IR::Value;
    const auto check = [](u32 a, u32 b, bool reverse, bool proven) {
        ObjectPool<IR::Inst> pool{32};
        IR::Block block{pool};
        IR::Program program{};
        program.blocks.push_back(&block);
        program.post_order_blocks.push_back(&block);
        block.AppendNewInst(Opcode::LoadStorage32, {Value{0U}, Value{0U}});
        const Value runtime{&block.back()};
        block.AppendNewInst(Opcode::IEqual, {runtime, Value{0U}});
        const Value condition{&block.back()};
        block.AppendNewInst(Opcode::SelectU32, {condition, Value{a}, Value{b}});
        const Value mask{&block.back()};
        block.AppendNewInst(Opcode::INeg32, {mask});
        const Value neg{&block.back()};
        block.AppendNewInst(Opcode::SMax32, reverse ?
            std::initializer_list<Value>{neg, mask} : std::initializer_list<Value>{mask, neg});
        const Value result{&block.back()};
        SyntheticSource env;
        Optimization::ConstantPropagationPass(env, program);
        const auto folded = result.Resolve();
        if (proven) {
            Require(!folded.IsImmediate() && folded.InstRecursive()->GetOpcode() == Opcode::SelectU32,
                    "proven predicate mask did not normalize");
            const auto* inst = folded.InstRecursive();
            Require(inst->Arg(0).Resolve() == condition.Resolve() &&
                    inst->Arg(1).U32() == (a != 0 ? 1U : 0U) &&
                    inst->Arg(2).U32() == (b != 0 ? 1U : 0U),
                    "predicate mask normalization changed branch values");
        } else {
            Require(!folded.IsImmediate() && folded.InstRecursive()->GetOpcode() == Opcode::SMax32,
                    "unproven signed maximum was incorrectly normalized");
        }
    };
    check(0xffffffffU, 0U, false, true);
    check(0U, 1U, true, true);
    check(2U, 0U, false, false);
    check(0x80000000U, 1U, true, false);
    std::puts("REAL_PREDICATE_MASK_SMAX_PASS");
}

// Keep the real SPIR-V path for constant, dynamic and depth-reference PTP gathers.
static void VerifyDynamicAoffiSpirv(const std::string& prefix) {
    using namespace Shader;
    using IR::Opcode;
    using IR::Value;
    ObjectPool<IR::Inst> pool{128};
    IR::Block block{pool};
    IR::Program program{};
    program.stage = Stage::Fragment;
    program.blocks.push_back(&block);
    program.post_order_blocks.push_back(&block);
    auto& node = program.syntax_list.emplace_back();
    node.type = IR::AbstractSyntaxNode::Type::Block;
    node.data.block = &block;
    program.syntax_list.emplace_back().type = IR::AbstractSyntaxNode::Type::Return;
    for (bool depth : {false, true}) {
        TextureDescriptor desc{};
        desc.type = TextureType::Color2D;
        desc.is_depth = depth;
        desc.count = 1;
        desc.cbuf_offset = depth ? 16U : 0U;
        desc.size_shift = 2;
        program.info.texture_descriptors.push_back(desc);
    }
    program.info.storage_buffers_descriptors.push_back({0, 0, 1, false});
    program.info.used_storage_buffer_types = IR::Type::U32;
    block.AppendNewInst(Opcode::LoadStorage32, {Value{0U}, Value{0U}});
    const Value runtime{&block.back()};
    block.AppendNewInst(Opcode::CompositeConstructU32x2, {runtime, Value{0U}});
    const Value dynamic_offset{&block.back()};
    block.AppendNewInst(Opcode::CompositeConstructF32x2, {Value{0.5f}, Value{0.25f}});
    const Value coords{&block.back()};
    block.AppendNewInst(Opcode::CompositeConstructF32x3, {Value{0.5f}, Value{0.25f}, Value{1.0f}});
    const Value coords_array{&block.back()};
    block.AppendNewInst(Opcode::CompositeConstructF32x4, {Value{1.0f}, Value{0.0f}, Value{0.0f}, Value{1.0f}});
    const Value derivatives{&block.back()};
    const auto add_sample = [&](Opcode opcode, Value index, Value coordinate, Value third,
                                Value fourth, Value fifth, TextureType type, bool depth,
                                u32 descriptor, bool has_bias, bool has_lod_clamp,
                                u32 num_derivatives) {
        if (opcode == Opcode::ImageSampleImplicitLod) {
            block.AppendNewInst(opcode, {index, coordinate, third, fourth});
        } else if (opcode == Opcode::ImageSampleExplicitLod) {
            block.AppendNewInst(opcode, {index, coordinate, third, fourth});
        } else if (opcode == Opcode::ImageSampleDrefImplicitLod ||
                   opcode == Opcode::ImageSampleDrefExplicitLod) {
            block.AppendNewInst(opcode, {index, coordinate, third, fourth, fifth});
        } else {
            block.AppendNewInst(opcode, {index, coordinate, third, fourth, fifth});
        }
        IR::TextureInstInfo flags{};
        flags.type.Assign(type);
        flags.is_depth.Assign(depth ? 1 : 0);
        flags.descriptor_index.Assign(descriptor);
        flags.has_bias.Assign(has_bias ? 1 : 0);
        flags.has_lod_clamp.Assign(has_lod_clamp ? 1 : 0);
        flags.num_derivatives.Assign(num_derivatives);
        block.back().SetFlags(flags);
    };
    add_sample(Opcode::ImageSampleImplicitLod, Value{}, coords, Value{0.25f},
               dynamic_offset, Value{}, TextureType::Color2D, false, 0, true, false, 0);
    add_sample(Opcode::ImageSampleImplicitLod, Value{}, coords_array, Value{0.25f},
               dynamic_offset, Value{}, TextureType::ColorArray2D, false, 0, true, false, 0);
    add_sample(Opcode::ImageSampleExplicitLod, Value{}, coords, Value{1.0f},
               dynamic_offset, Value{}, TextureType::Color2D, false, 0, false, false, 0);
    add_sample(Opcode::ImageSampleDrefImplicitLod, Value{}, coords, Value{0.5f},
               Value{0.25f}, dynamic_offset, TextureType::Color2D, true, 1, true, false, 0);
    add_sample(Opcode::ImageSampleDrefExplicitLod, Value{}, coords, Value{0.5f},
               Value{1.0f}, dynamic_offset, TextureType::Color2D, true, 1, false, false, 0);
    add_sample(Opcode::ImageGradient, Value{}, coords, derivatives, dynamic_offset,
               Value{0.0f}, TextureType::Color2D, false, 0, false, true, 2);
    Profile profile{};
    profile.supported_spirv = 0x00010500;
    profile.unified_descriptor_binding = true;
    profile.support_descriptor_aliasing = true;
    Backend::Bindings bindings{};
    NativeSpirvCbufBoundsScope native_bounds;
    const auto words = Backend::SPIRV::EmitSPIRV(profile, RuntimeInfo{}, program, bindings);
    Require(words.size() > 5 && words[0] == 0x07230203U, "AOFFI SPIR-V missing");
    u32 samples{};
    u32 query_lod{};
    u32 query_levels{};
    u32 query_size{};
    constexpr u32 forbidden_offset_operands =
        static_cast<u32>(spv::ImageOperandsOffsetMask) |
        static_cast<u32>(spv::ImageOperandsConstOffsetMask);
    for (size_t i = 5; i < words.size();) {
        const u32 n = words[i] >> 16;
        Require(n != 0 && i + n <= words.size(), "malformed AOFFI SPIR-V");
        const auto op = static_cast<spv::Op>(words[i] & 0xffffU);
        if (op == spv::Op::OpImageSampleImplicitLod ||
            op == spv::Op::OpImageSampleExplicitLod ||
            op == spv::Op::OpImageSampleDrefImplicitLod ||
            op == spv::Op::OpImageSampleDrefExplicitLod) {
            ++samples;
            const size_t mask_index =
                (op == spv::Op::OpImageSampleDrefImplicitLod ||
                 op == spv::Op::OpImageSampleDrefExplicitLod) ? 6U : 5U;
            Require(n > mask_index, "dynamic AOFFI sample lost its operands");
            Require((words[i + mask_index] & forbidden_offset_operands) == 0,
                    "dynamic AOFFI offset was silently dropped into an image operand");
        }
        if (op == spv::Op::OpImageQueryLod) ++query_lod;
        if (op == spv::Op::OpImageQueryLevels) ++query_levels;
        if (op == spv::Op::OpImageQuerySizeLod) ++query_size;
        i += n;
    }
    Require(samples == 6 && query_lod == 3 && query_levels == 5 && query_size == 6,
            "dynamic AOFFI did not query mip dimensions for every sample variant");
    std::ofstream file{prefix + "-dynamic-aoffi.spv", std::ios::binary | std::ios::trunc};
    file.write(reinterpret_cast<const char*>(words.data()),
               static_cast<std::streamsize>(words.size() * sizeof(u32)));
    Require(bool(file), "dynamic AOFFI SPIR-V export failed");
    std::puts("REAL_DYNAMIC_AOFFI_SPIRV_PASS");
}

static void VerifyGatherPtp(const std::string& prefix) {
    using namespace Shader;
    using IR::Opcode;
    using IR::Value;
    ObjectPool<IR::Inst> pool{64};
    IR::Block block{pool};
    IR::Program program{};
    program.stage = Stage::Fragment;
    program.blocks.push_back(&block);
    program.post_order_blocks.push_back(&block);
    auto& node = program.syntax_list.emplace_back();
    node.type = IR::AbstractSyntaxNode::Type::Block;
    node.data.block = &block;
    program.syntax_list.emplace_back().type = IR::AbstractSyntaxNode::Type::Return;
    for (bool depth : {false, true}) {
        TextureDescriptor desc{};
        desc.type = TextureType::Color2D;
        desc.is_depth = depth;
        desc.count = 1;
        desc.cbuf_offset = depth ? 16U : 0U;
        desc.size_shift = 2;
        program.info.texture_descriptors.push_back(desc);
    }
    program.info.storage_buffers_descriptors.push_back({0, 0, 1, false});
    program.info.used_storage_buffer_types = IR::Type::U32;
    block.AppendNewInst(Opcode::LoadStorage32, {Value{0U}, Value{0U}});
    const Value runtime{&block.back()};
    block.AppendNewInst(Opcode::CompositeConstructF32x2, {Value{0.5f}, Value{0.5f}});
    const Value coords{&block.back()};
    block.AppendNewInst(Opcode::CompositeConstructU32x4, {runtime, Value{0U}, Value{1U}, Value{0U}});
    const Value dynamic{&block.back()};
    block.AppendNewInst(Opcode::CompositeConstructU32x4, {Value{0U}, Value{0U}, Value{1U}, Value{1U}});
    const Value constant{&block.back()};
    for (bool depth : {false, true}) {
        for (bool dyn : {false, true}) {
            if (depth) {
                block.AppendNewInst(Opcode::ImageGatherDref,
                    {Value{}, coords, dyn ? dynamic : constant, constant, Value{0.5f}});
            } else {
                block.AppendNewInst(Opcode::ImageGather,
                    {Value{}, coords, dyn ? dynamic : constant, constant});
            }
            IR::TextureInstInfo flags{};
            flags.type.Assign(TextureType::Color2D);
            flags.is_depth.Assign(depth ? 1 : 0);
            flags.descriptor_index.Assign(depth ? 1 : 0);
            block.back().SetFlags(flags);
        }
    }
    // Exercise both sparse gather families with and without optional operands.
    // The existing ordinary PTP cases below must retain their exact counts.
    block.AppendNewInst(Opcode::CompositeConstructU32x2, {Value{0U}, Value{1U}});
    const Value sparse_offset{&block.back()};
    program.info.uses_sparse_residency = true;
    for (bool depth : {false, true}) {
        for (bool with_offset : {false, true}) {
            const Value offset = with_offset ? sparse_offset : Value{};
            if (depth) {
                block.AppendNewInst(Opcode::ImageGatherDref,
                    {Value{}, coords, offset, Value{}, Value{0.5f}});
            } else {
                block.AppendNewInst(Opcode::ImageGather,
                    {Value{}, coords, offset, Value{}});
            }
            IR::TextureInstInfo flags{};
            flags.type.Assign(TextureType::Color2D);
            flags.is_depth.Assign(depth ? 1 : 0);
            flags.descriptor_index.Assign(depth ? 1 : 0);
            block.back().SetFlags(flags);
            const Value gather{&block.back()};
            block.AppendNewInst(Opcode::GetSparseFromOp, {gather});
        }
    }
    Profile profile{};
    profile.supported_spirv = 0x00010500;
    profile.unified_descriptor_binding = true;
    profile.support_descriptor_aliasing = true;
    Backend::Bindings bindings{};
    NativeSpirvCbufBoundsScope native_bounds;
    const auto words = Backend::SPIRV::EmitSPIRV(profile, RuntimeInfo{}, program, bindings);
    Require(words.size() > 5 && words[0] == 0x07230203U, "PTP SPIR-V missing");
    std::array<u32, 2> dynamic_gathers{}, constant_gathers{};
    std::array<u32, 2> sparse_masked{}, sparse_unmasked{};
    for (size_t i = 5; i < words.size();) {
        const auto n = words[i] >> 16;
        Require(n != 0 && i + n <= words.size(), "malformed PTP SPIR-V");
        const auto op = static_cast<spv::Op>(words[i] & 0xffffU);
        if (op == spv::Op::OpImageGather || op == spv::Op::OpImageDrefGather) {
            const size_t kind = op == spv::Op::OpImageDrefGather ? 1 : 0;
            Require(n >= 8, "PTP gather lost its offsets");
            dynamic_gathers[kind] += words[i+6] == static_cast<u32>(spv::ImageOperandsOffsetMask);
            constant_gathers[kind] += words[i+6] == static_cast<u32>(spv::ImageOperandsConstOffsetsMask);
        }
        if (op == spv::Op::OpImageSparseGather || op == spv::Op::OpImageSparseDrefGather) {
            const size_t kind = op == spv::Op::OpImageSparseDrefGather ? 1 : 0;
            Require(n == 6 || n == 8, "sparse gather instruction length mismatch");
            if (n == 8) {
                Require(words[i+6] == static_cast<u32>(spv::ImageOperandsConstOffsetMask),
                        "sparse gather offset mask mismatch");
                Require(words[i+7] != 0, "sparse gather offset definition missing");
                ++sparse_masked[kind];
            } else {
                ++sparse_unmasked[kind];
            }
        }
        i += n;
    }
    Require(sparse_masked == std::array<u32, 2>{1, 1} &&
            sparse_unmasked == std::array<u32, 2>{1, 1},
            "sparse gather variants incomplete");
    Require(dynamic_gathers == std::array<u32, 2>{4, 4} &&
            constant_gathers == std::array<u32, 2>{1, 1},
            "PTP did not preserve the four dynamic taps and constant gather");
    std::ofstream file{prefix + "-gather-ptp.spv", std::ios::binary | std::ios::trunc};
    file.write(reinterpret_cast<const char*>(words.data()),
               static_cast<std::streamsize>(words.size() * sizeof(u32)));
    Require(bool(file), "PTP SPIR-V export failed");
    std::puts("REAL_DYNAMIC_GATHER_PTP_PASS");
}

// Rectangular normalization must query the same final descriptor and element
// as its sample, including after a preceding unrelated binding.
static void VerifyRectSampleTextureQuery() {
    using namespace Shader;
    using IR::Opcode;
    using IR::Value;
    ObjectPool<IR::Inst> pool{64};
    IR::Block block{pool};
    IR::Program program{};
    program.stage = Stage::Fragment;
    program.blocks.push_back(&block);
    program.post_order_blocks.push_back(&block);
    SyntheticSource env{Stage::Fragment};
    env.texture_type = TextureType::Color2DRect;
    HostTranslateInfo host{};
    host.max_per_stage_descriptor_sampled_images = 32;
    host.max_per_stage_descriptor_samplers = 32;
    host.max_descriptor_set_sampled_images = 32;
    host.max_descriptor_set_samplers = 32;
    host.max_per_stage_resources = 32;
    block.AppendNewInst(Opcode::CompositeConstructF32x2, {Value{0.5f}, Value{0.5f}});
    const Value coords{&block.back()};
    const auto sample = [&](Opcode op, Value handle) {
        block.AppendNewInst(op, {handle, coords, Value{}, Value{}});
        IR::TextureInstInfo flags{};
        flags.type.Assign(TextureType::Color2D);
        block.back().SetFlags(flags);
        return &block.back();
    };
    auto* first = sample(Opcode::BoundImageSampleImplicitLod, Value{0U});
    auto* second = sample(Opcode::BoundImageSampleImplicitLod, Value{16U});
    block.AppendNewInst(Opcode::ShiftLeftLogical32, {Value{2U}, Value{3U}});
    const Value offset{&block.back()};
    block.AppendNewInst(Opcode::IAdd32, {Value{64U}, offset});
    const Value dynamic_offset{&block.back()};
    block.AppendNewInst(Opcode::GetCbufU32, {Value{0U}, dynamic_offset});
    auto* third = sample(Opcode::BindlessImageSampleImplicitLod, Value{&block.back()});
    Optimization::TexturePass(env, program, host);
    Require(program.info.texture_descriptors.size() == 3 &&
            program.info.texture_descriptors[2].count > 1,
            "rect test did not produce three descriptors including an array");
    std::array<IR::Inst*, 3> samples{first, second, third};
    std::array<u32, 3> queries{};
    for (IR::Inst& inst : block.Instructions()) {
        if (inst.GetOpcode() != Opcode::ImageQueryDimensions) continue;
        const u32 index = inst.Flags<IR::TextureInstInfo>().descriptor_index.Value();
        Require(index < samples.size(), "rect query has invalid descriptor");
        ++queries[index];
        const auto element = samples[index]->Arg(0);
        if (element.IsEmpty()) {
            Require(inst.Arg(0).IsImmediate() && inst.Arg(0).U32() == 0,
                    "rect singleton query index is not zero");
        } else {
            Require(inst.Arg(0) == element, "rect array query selected a different element");
        }
    }
    Require(queries == std::array<u32, 3>{1, 1, 1} && !third->Arg(0).IsEmpty(),
            "rect queries do not match all final sample bindings");
    std::puts("REAL_RECT_TEXTURE_QUERY_BINDING_PASS");
}

// Dimension queries have no type before TIC resolution. Count the same
// sampled array once and do not charge texel buffers against the sampler budget.
static void VerifyResolvedTextureArrayBudget() {
    using namespace Shader;
    using IR::Opcode;
    using IR::Value;
    for (bool native : {false, true}) {
        ObjectPool<IR::Inst> pool{96};
        IR::Block block{pool};
        IR::Program program{};
        program.stage = Stage::Fragment;
        program.blocks.push_back(&block);
        program.post_order_blocks.push_back(&block);
        SyntheticSource env{Stage::Fragment, native};
        env.distinguish_texture_handles = true;
        env.texture_type = TextureType::Color2D;
        HostTranslateInfo host{};
        host.max_per_stage_descriptor_sampled_images = 32;
        host.max_descriptor_set_sampled_images = 32;
        host.max_per_stage_descriptor_samplers = 32;
        host.max_descriptor_set_samplers = 32;
        host.max_per_stage_resources = 32;
        block.AppendNewInst(Opcode::ShiftLeftLogical32, {Value{1U}, Value{3U}});
        const Value offset{&block.back()};
        const auto handle = [&](u32 base) {
            block.AppendNewInst(Opcode::IAdd32, {Value{base}, offset});
            block.AppendNewInst(Opcode::GetCbufU32, {Value{0U}, Value{&block.back()}});
            return Value{&block.back()};
        };
        const Value image = handle(64U);
        const Value buffer = handle(496U);
        block.AppendNewInst(Opcode::CompositeConstructF32x2, {Value{0.5f}, Value{0.5f}});
        const Value coords{&block.back()};
        block.AppendNewInst(Opcode::BindlessImageSampleImplicitLod,
                            {image, coords, Value{}, Value{}});
        auto* sample = &block.back();
        IR::TextureInstInfo sample_flags{};
        sample_flags.type.Assign(TextureType::Color2D);
        sample->SetFlags(sample_flags);
        const auto query = [&](Value h) {
            block.AppendNewInst(Opcode::BindlessImageQueryDimensions,
                                {h, Value{0U}, Value{false}});
            IR::TextureInstInfo flags{};
            flags.type.Assign(TextureType::Color1D);
            block.back().SetFlags(flags);
            return &block.back();
        };
        auto* image_query = query(image);
        auto* buffer_query = query(buffer);
        block.AppendNewInst(Opcode::BindlessImageFetch,
                            {buffer, Value{1U}, Value{}, Value{0U}, Value{}});
        auto* fetch = &block.back();
        IR::TextureInstInfo fetch_flags{};
        fetch_flags.type.Assign(TextureType::Color1D);
        fetch->SetFlags(fetch_flags);
        Optimization::TexturePass(env, program, host);
        Require(program.info.texture_descriptors.size() == 1 &&
                    program.info.texture_descriptors[0].count == 32,
                "dimension queries unnecessarily shortened a sampled array");
        Require(program.info.texture_buffer_descriptors.size() == 1 &&
                    program.info.texture_buffer_descriptors[0].count == 2,
                "texel buffer query/fetch did not share the full reflected buffer array");
        const auto index = [](const IR::Inst* inst) {
            return inst->Flags<IR::TextureInstInfo>().descriptor_index.Value();
        };
        Require(index(sample) == index(image_query) && index(fetch) == index(buffer_query) &&
                    image_query->Flags<IR::TextureInstInfo>().type == TextureType::Color2D &&
                    fetch->Flags<IR::TextureInstInfo>().type == TextureType::Buffer &&
                    buffer_query->Flags<IR::TextureInstInfo>().type == TextureType::Buffer,
                "budget and descriptor reflection disagree on resolved texture types");
        Require(!sample->Arg(0).IsEmpty() && !image_query->Arg(0).IsEmpty() &&
                    !fetch->Arg(0).IsEmpty() && !buffer_query->Arg(0).IsEmpty(),
                "a dynamic texture element was lost");
    }
    std::puts("REAL_RESOLVED_TEXTURE_ARRAY_BUDGET_PASS");
}

// Same-index TIC/TSC arrays have one shader-side element. Independent
// indices or strides must never become a single arbitrary CBUF word.
static void VerifySharedIndexDynamicTextureHandles() {
    using namespace Shader;
    using IR::Opcode;
    using IR::Value;
    for (bool native : {false, true}) {
        for (u32 mode : {0U, 1U, 2U, 3U, 4U, 5U, 6U, 7U}) {
            ObjectPool<IR::Inst> pool{96};
            IR::Block block{pool};
            IR::Program program{};
            program.stage = Stage::Fragment;
            program.blocks.push_back(&block);
            program.post_order_blocks.push_back(&block);
            SyntheticSource env{Stage::Fragment, native};
            env.texture_type = TextureType::Color2D;
            HostTranslateInfo host{};
            host.max_per_stage_descriptor_sampled_images = 64;
            host.max_descriptor_set_sampled_images = 64;
            host.max_per_stage_descriptor_samplers = 64;
            host.max_descriptor_set_samplers = 64;
            host.max_per_stage_resources = 64;
            const auto emit = [&](Opcode op, std::initializer_list<Value> args) {
                block.AppendNewInst(op, args);
                return Value{&block.back()};
            };
            const Value index = emit(Opcode::GetCbufU32, {Value{2U}, Value{0U}});
            const Value other = mode == 1 || mode == 7
                ? emit(Opcode::GetCbufU32, {Value{2U}, Value{4U}}) : index;
            const auto table = [&](u32 bank, u32 base, Value i, u32 shift, bool multiply) {
                const auto scaled = multiply
                    ? (bank == 0 ? emit(Opcode::IMul32,{Value{1U<<shift},i})
                                 : emit(Opcode::IMul32,{i,Value{1U<<shift}}))
                    : emit(Opcode::ShiftLeftLogical32, {i, Value{shift}});
                const auto offset = base ? emit(Opcode::IAdd32, {Value{base}, scaled}) : scaled;
                return emit(Opcode::GetCbufU32, {Value{bank}, offset});
            };
            const u32 lhs_shift=mode>=4 ? 4U : 3U;
            const u32 rhs_shift=mode==2 ? 4U : mode==6 ? 5U : lhs_shift;
            const u32 lhs_base=mode==5 ? 0U : 64U;
            const auto lhs = table(0, lhs_base, index, lhs_shift, mode>=4);
            const auto rhs = table(1, 128, other, rhs_shift, mode>=3 && mode!=4);
            const auto handle = emit(Opcode::BitwiseOr32, {lhs, rhs});
            const auto coords = emit(Opcode::CompositeConstructF32x2, {Value{0.5f}, Value{0.5f}});
            const auto sample = [&](Value h) {
                block.AppendNewInst(Opcode::BindlessImageSampleImplicitLod,
                                    {h, coords, Value{}, Value{}});
                IR::TextureInstInfo flags{};
                flags.type.Assign(TextureType::Color2D);
                block.back().SetFlags(flags);
                return &block.back();
            };
            auto* first = sample(handle);
            if (mode == 1 || mode == 2 || mode == 6 || mode == 7) {
                bool rejected{};
                try { Optimization::TexturePass(env, program, host); }
                catch (const std::exception& e) {
                    const std::string message=e.what();
                    rejected = message.find("Independent dynamic texture handle tables") != std::string::npos ||
                               message.find("unknown for a draw-time handle program") != std::string::npos;
                }
                if (!rejected) {
                    // Independent tables must never fall through BFS. They are
                    // either rejected or emitted as an explicit draw-time handle
                    // program over the live guest words.
                    const u32 binding{first->Flags<IR::TextureInstInfo>()
                                          .descriptor_index.Value()};
                    Require(binding < program.info.texture_descriptors.size(),
                            "independent TIC/TSC tables must not fall through BFS");
                    const auto& desc{program.info.texture_descriptors[binding]};
                    Require(desc.handle_program != ~0U && !desc.has_secondary &&
                                desc.count == 1 &&
                                desc.handle_program < program.info.handle_programs.size() &&
                                !program.info.handle_programs[desc.handle_program].empty(),
                            "independent TIC/TSC tables must not fall through BFS");
                }
                continue;
            }
            auto* reversed = sample(emit(Opcode::BitwiseOr32, {rhs, lhs}));
            const auto fixed = emit(Opcode::GetCbufU32, {Value{1U}, Value{128U}});
            auto* fixed_sample = sample(emit(Opcode::BitwiseOr32, {lhs, fixed}));
            Optimization::TexturePass(env, program, host);
            const auto binding = [](const IR::Inst* inst) {
                return inst->Flags<IR::TextureInstInfo>().descriptor_index.Value();
            };
            Require(program.info.texture_descriptors.size() == 2 &&
                    binding(first) == binding(reversed) &&
                    binding(first) != binding(fixed_sample),
                    "shared-index and fixed-sampler descriptors lost their identities");
            const auto& pair = program.info.texture_descriptors[binding(first)];
            const auto& single = program.info.texture_descriptors[binding(fixed_sample)];
            Require(pair.has_secondary && pair.secondary_is_dynamic && pair.count > 1 &&
                    pair.cbuf_index == 0 && pair.cbuf_offset == lhs_base &&
                    pair.secondary_cbuf_index == 1 && pair.secondary_cbuf_offset == 128 &&
                    pair.size_shift == lhs_shift && !first->Arg(0).IsEmpty() &&
                    single.has_secondary && !single.secondary_is_dynamic,
                    "paired dynamic table reflection is incomplete");
            const u32 byte_offset=2U<<lhs_shift;
            Require(SecondaryTextureHandleOffset(pair, byte_offset) == 128U+byte_offset &&
                    SecondaryTextureHandleOffset(single, byte_offset) == 128,
                    "secondary offset helper disagrees with reflected mode");
            Info merged{};
            const auto joined = Optimization::JoinTextureInfo(merged, program.info);
            Require(joined.textures.size() == 2 && merged.texture_descriptors.size() == 2,
                    "dual vertex reflection merged a dynamic and static secondary");
        }
    }
    std::puts("REAL_SHARED_INDEX_TEXTURE_HANDLE_PASS NS1_NS2=1 independent_explicit=1 stride_explicit=1");
}
// The byte stride selected by reflection must agree with the IR
// element calculation for every descriptor family, including a direct
// multiplied offset with no IADD and a bounded FLO index.
static void VerifyMultiplicativeTextureStride() {
    using namespace Shader;
    using IR::Opcode;
    using IR::Value;
    for (bool native : {false,true}) {
        for (u32 mode=0;mode<4;++mode) {
            ObjectPool<IR::Inst> pool{96};
            IR::Block block{pool};
            IR::Program program{};
            program.stage=Stage::Fragment;
            program.blocks.push_back(&block);
            program.post_order_blocks.push_back(&block);
            SyntheticSource env{Stage::Fragment,native};
            env.texture_type=TextureType::Color2D;
            HostTranslateInfo host{};
            host.max_per_stage_descriptor_sampled_images=128;
            host.max_descriptor_set_sampled_images=128;
            host.max_per_stage_descriptor_samplers=128;
            host.max_descriptor_set_samplers=128;
            host.max_per_stage_resources=128;
            const auto emit=[&](Opcode op,std::initializer_list<Value> args) {
                block.AppendNewInst(op,args);
                return Value{&block.back()};
            };
            const auto raw=emit(Opcode::GetCbufU32,{Value{2U},Value{0U}});
            const auto idx=mode==2 ? emit(Opcode::FindUMsb32,{raw}) : raw;
            const u32 shift=(mode&1) ? 5U : 4U;
            const u32 base=(mode==1 || mode==2) ? 64U : 0U;
            const auto scaled=(mode&1) ? emit(Opcode::IMul32,{Value{1U<<shift},idx})
                                       : emit(Opcode::IMul32,{idx,Value{1U<<shift}});
            const auto offset=base ? emit(Opcode::IAdd32,{Value{base},scaled}) : scaled;
            const auto handle=emit(Opcode::GetCbufU32,{Value{0U},offset});
            const auto coords=emit(Opcode::CompositeConstructF32x2,{Value{0.5f},Value{0.5f}});
            const auto mark=[&](TextureType type) {
                IR::TextureInstInfo flags{};
                flags.type.Assign(type);
                block.back().SetFlags(flags);
                return &block.back();
            };
            block.AppendNewInst(Opcode::BindlessImageSampleImplicitLod,{handle,coords,Value{},Value{}});
            const auto* sample=mark(TextureType::Color2D);
            block.AppendNewInst(Opcode::BindlessImageFetch,{handle,Value{1U},Value{},Value{0U},Value{}});
            const auto* buffer=mark(TextureType::Buffer);
            const auto icoords=emit(Opcode::CompositeConstructU32x2,{Value{1U},Value{2U}});
            block.AppendNewInst(Opcode::BindlessImageRead,{handle,icoords});
            const auto* image=mark(TextureType::Color2D);
            block.AppendNewInst(Opcode::BindlessImageRead,{handle,Value{1U}});
            const auto* image_buffer=mark(TextureType::Buffer);
            Optimization::TexturePass(env,program,host);
            const u32 count=mode==2 ? 32U : (std::min)(128U,1U+(2048U-base-8U)/(1U<<shift));
            const auto check=[&](const auto& descriptors,const IR::Inst* inst) {
                if (descriptors.size()!=1) return false;
                const auto& d=descriptors[0];
                if (d.cbuf_index!=0 || d.cbuf_offset!=base || d.count!=count ||
                    d.size_shift!=shift || inst->Arg(0).IsEmpty()) return false;
                const auto* clamp=inst->Arg(0).TryInstRecursive();
                if (!clamp || clamp->GetOpcode()!=Opcode::UMin32 ||
                    !clamp->Arg(1).IsImmediate() || clamp->Arg(1).U32()!=count-1) return false;
                const auto* element=clamp->Arg(0).TryInstRecursive();
                return element && element->GetOpcode()==Opcode::ShiftRightLogical32 &&
                       element->Arg(0).Resolve()==scaled.Resolve() &&
                       element->Arg(1).IsImmediate() && element->Arg(1).U32()==shift;
            };
            Require(check(program.info.texture_descriptors,sample) &&
                    check(program.info.texture_buffer_descriptors,buffer) &&
                    check(program.info.image_descriptors,image) &&
                    check(program.info.image_buffer_descriptors,image_buffer),
                    "multiplicative handle stride, bound or emitted index differs");
        }
    }
    std::puts("REAL_MULTIPLICATIVE_TEXTURE_STRIDE_PASS NS1_NS2=1 families=4");
}


// A fully folded bindless handle is a raw descriptor value, not a CBUF
// address. Cover all four descriptor families with the real TexturePass.
// Two-word storage handles must preserve the same raw TIC expression as
// sampled descriptors, without allocating a sampled-image/sampler binding.
static void VerifyPairedStorageHandles() {
    using namespace Shader;
    using IR::Opcode;
    using IR::Value;
    for (bool native : {false,true}) {
        for (u32 mode=0;mode<5;++mode) {
            ObjectPool<IR::Inst> pool{128};
            IR::Block block{pool};
            IR::Program program{};
            program.stage=Stage::Fragment;
            program.blocks.push_back(&block);
            program.post_order_blocks.push_back(&block);
            SyntheticSource env{Stage::Fragment,native};
            env.texture_type=TextureType::Color2D;
            HostTranslateInfo host{};
            host.max_per_stage_descriptor_sampled_images=64;
            host.max_descriptor_set_sampled_images=64;
            host.max_per_stage_descriptor_samplers=64;
            host.max_descriptor_set_samplers=64;
            host.max_per_stage_resources=64;
            const auto emit=[&](Opcode op,std::initializer_list<Value> args) {
                block.AppendNewInst(op,args);
                return Value{&block.back()};
            };
            const auto index=emit(Opcode::GetCbufU32,{Value{2U},Value{0U}});
            const auto scaled=emit(Opcode::ShiftLeftLogical32,{index,Value{3U}});
            const auto other=mode==4
                ? emit(Opcode::ShiftLeftLogical32,
                       {emit(Opcode::GetCbufU32,{Value{2U},Value{4U}}),Value{3U}})
                : mode==3 ? emit(Opcode::IMul32,{Value{8U},index}) : scaled;
            const auto word=[&](u32 bank,u32 offset,bool dynamic,Value stride) {
                const auto address=dynamic ? emit(Opcode::IAdd32,{Value{offset},stride}) : Value{offset};
                return emit(Opcode::GetCbufU32,{Value{bank},address});
            };
            const bool dynamic=mode!=0;
            const bool paired_dynamic=mode>=2;
            const auto a=emit(Opcode::BitwiseAnd32,{word(0,64,dynamic,scaled),Value{0xffU}});
            const auto b=emit(Opcode::BitwiseAnd32,{word(1,128,paired_dynamic,other),Value{0xffU}});
            const auto shifted=emit(Opcode::ShiftLeftLogical32,{b,Value{8U}});
            const auto handle=emit(Opcode::BitwiseOr32,
                                   {emit(Opcode::BitwiseOr32,{a,shifted}),Value{0x10000U}});
            const auto icoords=emit(Opcode::CompositeConstructU32x2,{Value{1U},Value{2U}});
            const auto read=[&](TextureType type,Value h) {
                block.AppendNewInst(Opcode::BindlessImageRead,
                                    {h,type==TextureType::Buffer ? Value{1U} : icoords});
                IR::TextureInstInfo flags{};
                flags.type.Assign(type);
                flags.image_format.Assign(ImageFormat::R32_UINT);
                block.back().SetFlags(flags);
                return &block.back();
            };
            auto* image=read(TextureType::Color2D,handle);
            auto* buffer=read(TextureType::Buffer,handle);
            if (mode==4) {
                bool rejected{};
                try { Optimization::TexturePass(env,program,host); }
                catch (const std::exception& e) {
                    const std::string message=e.what();
                    rejected=message.find("Independent dynamic texture handle tables")!=std::string::npos ||
                             message.find("unknown for a draw-time handle program")!=std::string::npos;
                }
                if (!rejected) {
                    // Independent storage handle arrays are either rejected or
                    // emitted as an explicit draw-time handle program; neither
                    // may collapse to an arbitrary single CBUF element.
                    const auto valid=[](const auto& descriptors,
                                        const std::vector<std::vector<u32>>& programs) {
                        if (descriptors.size()!=1) return false;
                        const auto& d=descriptors[0];
                        return d.handle_program!=~0U && !d.has_secondary &&
                               d.count==1 && d.handle_program<programs.size() &&
                               !programs[d.handle_program].empty();
                    };
                    Require(valid(program.info.image_descriptors,
                                  program.info.handle_programs) &&
                            valid(program.info.image_buffer_descriptors,
                                  program.info.handle_programs),
                            "independent storage handle arrays must not select arbitrary elements");
                }
                continue;
            }
            auto* image_repeat=read(TextureType::Color2D,handle);
            auto* buffer_repeat=read(TextureType::Buffer,handle);
            // Change only the second source offset; the descriptor must not
            // merge with the existing primary and lose the second word.
            const auto c=emit(Opcode::BitwiseAnd32,{word(1,136,paired_dynamic,other),Value{0xffU}});
            const auto alternate=emit(Opcode::BitwiseOr32,
                {emit(Opcode::BitwiseOr32,{a,emit(Opcode::ShiftLeftLogical32,{c,Value{8U}})}),
                 Value{0x10000U}});
            auto* image_other=read(TextureType::Color2D,alternate);
            auto* buffer_other=read(TextureType::Buffer,alternate);
            Optimization::TexturePass(env,program,host);
            const auto binding=[](const IR::Inst* inst) {
                return inst->Flags<IR::TextureInstInfo>().descriptor_index.Value();
            };
            const auto check=[&](const auto& descriptors,const IR::Inst* first,
                                 const IR::Inst* repeat,const IR::Inst* second) {
                if (descriptors.size()!=2 || binding(first)!=binding(repeat) ||
                    binding(first)==binding(second)) return false;
                const auto& d=descriptors[binding(first)];
                const auto& e=descriptors[binding(second)];
                return d.has_secondary && e.has_secondary &&
                       d.cbuf_index==0 && d.cbuf_offset==64 &&
                       d.secondary_cbuf_index==1 && d.secondary_cbuf_offset==128 &&
                       e.secondary_cbuf_offset==136 &&
                       d.shift_left==0 && d.secondary_shift_left==8 &&
                       d.primary_mask==0xffU && d.secondary_mask==0xffU &&
                       d.literal_bits==0x10000U && d.secondary_is_dynamic==paired_dynamic &&
                       d.is_read && !d.is_written &&
                       d.size_shift==3 && (d.count>1)==dynamic &&
                       first->Arg(0).IsEmpty()!=dynamic &&
                       SecondaryTextureHandleOffset(d,16U)==(paired_dynamic ? 144U : 128U);
            };
            Require(check(program.info.image_descriptors,image,image_repeat,image_other) &&
                    check(program.info.image_buffer_descriptors,buffer,buffer_repeat,buffer_other) &&
                    program.info.texture_descriptors.empty() &&
                    program.info.texture_buffer_descriptors.empty(),
                    "storage pair reflection, identity or index is incomplete");
            Info merged{};
            const auto joined=Optimization::JoinTextureInfo(merged,program.info);
            Require(joined.images.size()==2 && joined.image_buffers.size()==2 &&
                    merged.image_descriptors.size()==2 && merged.image_buffer_descriptors.size()==2,
                    "dual-stage storage pair descriptor identity lost");
            // Rejoining identical storage descriptors must reuse the slots.
            const auto repeat_join=Optimization::JoinTextureInfo(merged,program.info);
            Require(repeat_join.images==joined.images && repeat_join.image_buffers==joined.image_buffers &&
                    merged.image_descriptors.size()==2 && merged.image_buffer_descriptors.size()==2,
                    "duplicate storage pairs were not deduplicated");
        }
    }
    std::puts("REAL_PAIRED_STORAGE_HANDLES_PASS NS1_NS2=1 families=2 fixed=1 mixed=1 dynamic=1 independent_explicit=1");
}

// Execute the bound instruction path as well as bindless reflection.
static void VerifyBoundTextureBankBoundaries() {
    using namespace Shader;
    using IR::Opcode;
    using IR::Value;
    for (bool native : {false,true}) {
        for (u32 bank : {0U,17U,18U,31U,0xffffffffU}) {
            ObjectPool<IR::Inst> pool{32};
            IR::Block block{pool};
            IR::Program program{};
            program.stage=Stage::Fragment;
            program.blocks.push_back(&block);
            program.post_order_blocks.push_back(&block);
            SyntheticSource env{Stage::Fragment,native};
            env.texture_type=TextureType::Color2D;
            env.texture_bound_buffer=bank;
            env.reject_cbuf_reads=bank>=Info::MAX_CBUFS;
            HostTranslateInfo host{};
            host.max_per_stage_descriptor_sampled_images=64;
            host.max_descriptor_set_sampled_images=64;
            host.max_per_stage_descriptor_samplers=64;
            host.max_descriptor_set_samplers=64;
            host.max_per_stage_resources=64;
            block.AppendNewInst(Opcode::CompositeConstructF32x2,{Value{0.5f},Value{0.5f}});
            const Value coords{&block.back()};
            block.AppendNewInst(Opcode::BoundImageSampleImplicitLod,{Value{64U},coords,Value{},Value{}});
            IR::TextureInstInfo flags{};
            flags.type.Assign(TextureType::Color2D);
            block.back().SetFlags(flags);
            if (bank>=Info::MAX_CBUFS) {
                bool rejected{};
                try { Optimization::TexturePass(env,program,host); }
                catch (const std::exception& e) {
                    rejected=std::string(e.what()).find("Invalid bound texture CBUF bank")!=std::string::npos;
                }
                Require(rejected && program.info.texture_descriptors.empty(),
                        "invalid bound bank escaped before reflection");
            } else {
                Optimization::TexturePass(env,program,host);
                Require(program.info.texture_descriptors.size()==1 &&
                        program.info.texture_descriptors[0].cbuf_index==bank &&
                        program.info.texture_descriptors[0].cbuf_offset==64U,
                        "valid bound bank regressed");
            }
        }
    }
    std::puts("REAL_BOUND_TEXTURE_BANK_BOUNDARIES_PASS NS1_NS2=1");
}

// A rejected load must not reflect the CBUF word used to address it.
static void VerifyHandleLoadBoundaries() {
    using namespace Shader;
    using IR::Opcode;
    using IR::Value;
    for (bool native : {false,true}) {
        for (u32 mode=0;mode<16;++mode) {
            ObjectPool<IR::Inst> pool{96};
            IR::Block block{pool};
            IR::Program program{};
            program.stage=Stage::Fragment;
            program.blocks.push_back(&block);
            program.post_order_blocks.push_back(&block);
            SyntheticSource env{Stage::Fragment,native};
            env.texture_type=TextureType::Color2D;
            env.reject_cbuf_reads=mode<12;
            HostTranslateInfo host{};
            host.max_per_stage_descriptor_sampled_images=64;
            host.max_descriptor_set_sampled_images=64;
            host.max_per_stage_descriptor_samplers=64;
            host.max_descriptor_set_samplers=64;
            host.max_per_stage_resources=64;
            const auto emit=[&](Opcode op,std::initializer_list<Value> args) {
                block.AppendNewInst(op,args);
                return Value{&block.back()};
            };
            const auto addr=emit(Opcode::GetCbufU32,{Value{2U},Value{32U}});
            const auto read=[&](Value bank,Value offset) {
                return emit(Opcode::GetCbufU32,{bank,offset});
            };
            const auto add=[&](Value a,Value b) { return emit(Opcode::IAdd32,{a,b}); };
            const auto mul=[&](Value a,u32 n) { return emit(Opcode::IMul32,{a,Value{n}}); };
            const auto icoords=emit(Opcode::CompositeConstructU32x2,{Value{1U},Value{2U}});
            Value handle{};
            const char* rejection=nullptr;
            switch (mode) {
            case 0:
                handle=read(addr,Value{64U});
                rejection="Variable bindless handle CBUF bank"; break;
            case 1:
                handle=read(Value{0U},addr);
                rejection="Unsupported bindless handle CBUF offset"; break;
            case 2:
                handle=read(Value{0U},add(addr,read(Value{3U},Value{4U})));
                rejection="Bindless handle CBUF offset has no fixed base"; break;
            case 3:
                handle=read(Value{IMMEDIATE_HANDLE_CBUF_INDEX},addr);
                rejection="Invalid bindless handle CBUF bank"; break;
            case 4:
                handle=read(Value{0U},mul(addr,12U));
                rejection="Unsupported bindless handle CBUF offset"; break;
            case 5:
                handle=read(Value{0U},add(Value{64U},mul(addr,12U)));
                rejection="Unsupported bindless handle CBUF multiplier"; break;
            case 6:
                handle=emit(Opcode::LoadStorage32,{Value{0U},addr});
                rejection="Bindless handle from unsupported memory load"; break;
            case 7:
                handle=emit(Opcode::LoadGlobal32,
                            {emit(Opcode::GetCbufU32x2,{Value{2U},Value{32U}})});
                rejection="Bindless handle from unsupported memory load"; break;
            case 8:
                handle=emit(Opcode::LoadSharedU32,{addr});
                rejection="Bindless handle from unsupported memory load"; break;
            case 9:
                handle=emit(Opcode::LoadLocal,{addr});
                rejection="Bindless handle from unsupported memory load"; break;
            case 10:
                handle=emit(Opcode::GetCbufU16,{Value{0U},addr});
                rejection="Bindless handle from unsupported memory load"; break;
            case 11:
                handle=emit(Opcode::CompositeExtractU32x2,
                            {emit(Opcode::GetCbufU32x2,{Value{0U},addr}),Value{0U}});
                rejection="Unsupported bindless handle CBUF offset"; break;
            case 12:
                handle=read(Value{0U},Value{64U}); break;
            case 13:
                // A fixed base with an arbitrary byte offset has no descriptor
                // stride and must use a handle program or reject, never stride 8.
                handle=read(Value{0U},add(Value{64U},addr));
                rejection="Unsupported bindless handle CBUF offset"; break;
            case 14:
                handle=read(Value{0U},add(Value{64U},mul(addr,16U))); break;
            default:
                // A sub-descriptor left shift (stride 4) is not a TIC stride.
                handle=read(Value{0U},emit(Opcode::ShiftLeftLogical32,{addr,Value{2U}}));
                rejection="Unsupported bindless handle CBUF offset"; break;
            }
            const auto coords=emit(Opcode::CompositeConstructF32x2,{Value{0.5f},Value{0.5f}});
            const auto mark=[&](TextureType type) {
                IR::TextureInstInfo flags{};
                flags.type.Assign(type);
                block.back().SetFlags(flags);
                return &block.back();
            };
            block.AppendNewInst(Opcode::BindlessImageSampleImplicitLod,{handle,coords,Value{},Value{}});
            const auto* sample=mark(TextureType::Color2D);
            block.AppendNewInst(Opcode::BindlessImageRead,{handle,icoords});
            const auto* image=mark(TextureType::Color2D);
            if (rejection) {
                bool rejected{};
                try { Optimization::TexturePass(env,program,host); }
                catch (const std::exception& e) {
                    rejected=std::string(e.what()).find(rejection)!=std::string::npos ||
                             DrawTimeUnknownRejection(e);
                }
                const bool program_mode=mode==1 || mode==2 || mode==4 || mode==5 ||
                                        mode==6 || mode==11 || mode==13 || mode==15;
                if (program_mode && !rejected) {
                    const auto covered=[&](const auto& descriptors) {
                        if (descriptors.size()!=1) return false;
                        const auto& d=descriptors[0];
                        return d.handle_program!=~0U && !d.has_secondary && d.count==1 &&
                               d.cbuf_index==0 && d.cbuf_offset==0 &&
                               d.handle_program<program.info.handle_programs.size() &&
                               !program.info.handle_programs[d.handle_program].empty();
                    };
                    Require(covered(program.info.texture_descriptors) &&
                            covered(program.info.image_descriptors),
                            "supported draw-time handle program reflection is missing");
                    continue;
                }
                Require(rejected && program.info.texture_descriptors.empty() &&
                        program.info.image_descriptors.empty(),
                        "unsupported load reflected its address rather than its value");
                continue;
            }
            Optimization::TexturePass(env,program,host);
            const auto check=[&](const auto& descriptors,const IR::Inst* inst) {
                return descriptors.size()==1 && descriptors[0].cbuf_index==0 &&
                       descriptors[0].cbuf_offset==64U &&
                       descriptors[0].size_shift==(mode==14 ? 4U : 3U) &&
                       (descriptors[0].count>1)==(mode!=12) &&
                       inst->Arg(0).IsEmpty()==(mode==12);
            };
            Require(check(program.info.texture_descriptors,sample) &&
                    check(program.info.image_descriptors,image),
                    "supported fixed and dynamic CBUF loads regressed");
        }
    }
    std::puts("REAL_HANDLE_LOAD_BOUNDARIES_PASS NS1_NS2=1 rejected=16 program=16 supported=6");
}

// An unmodelled handle operation must never let the static tracker descend
// into an operand and publish an unrelated CBUF word. A supported draw-time
// expression (UClamp32) must use an explicit handle program; an expression
// no program can represent (FindUMsb32) must reject the shader. Sampled reads
// keep provisional metadata from the declared instruction type (floating-point,
// instruction MSAA/depth flags); the draw-time TIC guard validates the live TIC
// before any view is bound. Image queries and storage images still reject at
// compile time, while a texel buffer fetch keeps accepting as a Buffer.
static void VerifyUnsupportedHandleFailClosed() {
    using namespace Shader;
    using IR::Opcode;
    using IR::Value;
    for (bool native : {false,true}) {
        for (u32 mode=0;mode<7;++mode) {
            ObjectPool<IR::Inst> pool{96};
            IR::Block block{pool};
            IR::Program program{};
            program.stage=Stage::Fragment;
            program.blocks.push_back(&block);
            program.post_order_blocks.push_back(&block);
            SyntheticSource env{Stage::Fragment,native};
            env.texture_type=TextureType::Color2D;
            HostTranslateInfo host{};
            host.max_per_stage_descriptor_sampled_images=64;
            host.max_descriptor_set_sampled_images=64;
            host.max_per_stage_descriptor_samplers=64;
            host.max_descriptor_set_samplers=64;
            host.max_per_stage_resources=64;
            host.support_snorm_render_buffer=true;
            const auto emit=[&](Opcode op,std::initializer_list<Value> args) {
                block.AppendNewInst(op,args);
                return Value{&block.back()};
            };
            const auto word=emit(Opcode::GetCbufU32,{Value{0U},Value{64U}});
            const Value clamp_handle=emit(Opcode::UClamp32,{word,Value{0U},Value{0xffffU}});
            Value handle=clamp_handle;
            if (mode==1) handle=emit(Opcode::FindUMsb32,{word});
            if (mode==4) {
                const auto addr=emit(Opcode::GetCbufU32,{Value{2U},Value{32U}});
                const Value shifted=emit(Opcode::ShiftLeftLogical32,{addr,Value{2U}});
                handle=emit(Opcode::GetCbufU32,{Value{0U},shifted});
            }
            const auto has_program=[&](const auto& desc) {
                return desc.handle_program!=~0U && desc.count==1 &&
                       desc.handle_program<program.info.handle_programs.size() &&
                       !program.info.handle_programs[desc.handle_program].empty();
            };
            if (mode==0) {
                const auto icoords=emit(Opcode::CompositeConstructU32x2,{Value{1U},Value{2U}});
                block.AppendNewInst(Opcode::BindlessImageFetch,
                                    {handle,icoords,Value{},Value{},Value{}});
                IR::TextureInstInfo flags{};
                flags.type.Assign(TextureType::Buffer);
                block.back().SetFlags(flags);
                Optimization::TexturePass(env,program,host);
                const auto& descs=program.info.texture_buffer_descriptors;
                Require(descs.size()==1 && has_program(descs[0]) &&
                            program.info.texture_descriptors.empty(),
                        "supported texel buffer clamp handle did not use a draw-time program");
            } else if (mode==2 || mode==4) {
                const auto coords=emit(Opcode::CompositeConstructF32x2,{Value{0.5f},Value{0.5f}});
                block.AppendNewInst(Opcode::BindlessImageSampleImplicitLod,
                                    {handle,coords,Value{},Value{}});
                IR::TextureInstInfo flags{};
                flags.type.Assign(TextureType::Color2D);
                block.back().SetFlags(flags);
                Optimization::TexturePass(env,program,host);
                const auto& descs=program.info.texture_descriptors;
                Require(descs.size()==1 && has_program(descs[0]) &&
                            descs[0].cbuf_index==0 && descs[0].cbuf_offset==0 &&
                            descs[0].type==TextureType::Color2D && !descs[0].is_depth &&
                            !descs[0].is_multisample && !descs[0].is_integer &&
                            program.info.texture_buffer_descriptors.empty(),
                        "supported sampled clamp handle lost its provisional declared metadata");
            } else if (mode==3) {
                const auto icoords=emit(Opcode::CompositeConstructU32x2,{Value{1U},Value{2U}});
                block.AppendNewInst(Opcode::BindlessImageRead,{handle,icoords});
                IR::TextureInstInfo flags{};
                flags.type.Assign(TextureType::Color2D);
                block.back().SetFlags(flags);
                bool rejected{};
                try { Optimization::TexturePass(env,program,host); }
                catch (const std::exception& e) {
                    rejected = std::string(e.what()).find(
                        "Texture pixel format is unknown for a draw-time handle program") != std::string::npos;
                }
                Require(rejected && program.info.image_descriptors.empty(),
                        "draw-time handle image read assumed a fixed pixel format");
            } else if (mode==5) {
                const auto icoords=emit(Opcode::CompositeConstructU32x2,{Value{1U},Value{2U}});
                block.AppendNewInst(Opcode::BindlessImageFetch,
                                    {handle,icoords,Value{},Value{},Value{}});
                IR::TextureInstInfo flags{};
                flags.type.Assign(TextureType::Color1D);
                block.back().SetFlags(flags);
                Optimization::TexturePass(env,program,host);
                const auto& descs=program.info.texture_descriptors;
                Require(descs.size()==1 && has_program(descs[0]) &&
                            descs[0].type==TextureType::Color1D && !descs[0].is_depth &&
                            !descs[0].is_multisample && !descs[0].is_integer &&
                            program.info.texture_buffer_descriptors.empty(),
                        "declared 1D fetch handle did not keep its declared type");
            } else if (mode==6) {
                block.AppendNewInst(Opcode::BindlessImageQueryDimensions,
                                    {handle,Value{0U},Value{false}});
                IR::TextureInstInfo flags{};
                flags.type.Assign(TextureType::Color2D);
                block.back().SetFlags(flags);
                bool rejected{};
                try { Optimization::TexturePass(env,program,host); }
                catch (const std::exception& e) {
                    rejected = std::string(e.what()).find(
                        "Texture type is unknown for a draw-time handle program") != std::string::npos;
                }
                Require(rejected && program.info.texture_descriptors.empty() &&
                            program.info.texture_buffer_descriptors.empty(),
                        "draw-time handle dimension query assumed a fixed TIC type");
            } else {
                const auto coords=emit(Opcode::CompositeConstructF32x2,{Value{0.5f},Value{0.5f}});
                block.AppendNewInst(Opcode::BindlessImageSampleImplicitLod,
                                    {handle,coords,Value{},Value{}});
                IR::TextureInstInfo flags{};
                flags.type.Assign(TextureType::Color2D);
                block.back().SetFlags(flags);
                bool rejected{};
                try { Optimization::TexturePass(env,program,host); }
                catch (const std::exception& e) {
                    const std::string message=e.what();
                    if (mode==1) {
                        rejected = message.find("Unsupported bindless handle operation") != std::string::npos;
                    } else {
                        rejected = message.find("Unsupported bindless handle CBUF offset") != std::string::npos ||
                                   DrawTimeUnknownRejection(e);
                    }
                }
                Require(rejected && program.info.texture_descriptors.empty(),
                        "unsupported draw-time handle expression published a fixed descriptor");
            }
        }
    }
    std::puts("REAL_UNSUPPORTED_HANDLE_FAIL_CLOSED_PASS NS1_NS2=1 program=4 rejected=3");
}

// A global memory access with no trackable SSBO declaration must reject the
// shader instead of silently using an unbounded global memory fallback.
static void VerifyStorageBufferFallbackFailClosed() {
    using namespace Shader;
    using IR::Opcode;
    using IR::Value;
    for (u32 mode=0;mode<3;++mode) {
        ObjectPool<IR::Inst> pool{64};
        IR::Block block{pool};
        IR::Program program{};
        program.stage=Stage::Compute;
        program.blocks.push_back(&block);
        program.post_order_blocks.push_back(&block);
        HostTranslateInfo host{};
        host.min_ssbo_alignment=16;
        host.max_per_stage_descriptor_storage_buffers=8;
        host.max_descriptor_set_storage_buffers=8;
        const auto emit=[&](Opcode op,std::initializer_list<Value> args) {
            block.AppendNewInst(op,args);
            return Value{&block.back()};
        };
        Value address{};
        const char* expected=nullptr;
        if (mode==0) {
            address=Value{u64{0x1000}};
            expected="Storage buffer failed to track low address";
        } else if (mode==1) {
            const Value untracked=emit(Opcode::BitwiseOr32,{Value{0x1234U},Value{0x80U}});
            address=emit(Opcode::CompositeConstructU32x2,{untracked,Value{0U}});
            expected="Storage buffer failed to track";
        } else {
            const Value low=emit(Opcode::GetCbufU32,{Value{2U},Value{32U}});
            address=emit(Opcode::CompositeConstructU32x2,{low,Value{0U}});
        }
        emit(Opcode::LoadGlobal32,{address});
        if (expected) {
            bool rejected{};
            try { Optimization::GlobalMemoryToStorageBufferPass(program,host); }
            catch (const std::exception& e) {
                rejected=std::string(e.what()).find(expected)!=std::string::npos;
            }
            Require(rejected && program.info.storage_buffers_descriptors.empty(),
                    "untrackable global memory silently used the global fallback");
        } else {
            Optimization::GlobalMemoryToStorageBufferPass(program,host);
            Require(program.info.storage_buffers_descriptors.size()==1,
                    "trackable storage buffer declaration regressed");
        }
    }
    std::puts("REAL_STORAGE_BUFFER_FALLBACK_FAIL_CLOSED_PASS rejected=2 accepted=1");
}

static void VerifyImmediateTextureHandles() {
    using namespace Shader;
    using IR::Opcode;
    using IR::Value;
    for (bool native : {false, true}) {
        ObjectPool<IR::Inst> pool{96};
        IR::Block block{pool};
        IR::Program program{};
        program.stage = Stage::Fragment;
        program.blocks.push_back(&block);
        program.post_order_blocks.push_back(&block);
        SyntheticSource env{Stage::Fragment, native};
        env.texture_type = TextureType::Color2D;
        env.distinguish_texture_handles = true;
        env.reject_cbuf_reads = true;
        HostTranslateInfo host{};
        host.max_per_stage_descriptor_sampled_images = 32;
        host.max_descriptor_set_sampled_images = 32;
        host.max_per_stage_descriptor_samplers = 32;
        host.max_descriptor_set_samplers = 32;
        host.max_per_stage_resources = 32;
        block.AppendNewInst(Opcode::CompositeConstructF32x2, {Value{0.5f}, Value{0.5f}});
        const Value coords{&block.back()};
        const auto mark = [&](TextureType type) {
            IR::TextureInstInfo flags{};
            flags.type.Assign(type);
            block.back().SetFlags(flags);
            return &block.back();
        };
        block.AppendNewInst(Opcode::BindlessImageSampleImplicitLod,
                            {Value{0x12345003U}, coords, Value{}, Value{}});
        auto* sample = mark(TextureType::Color2D);
        block.AppendNewInst(Opcode::BindlessImageQueryDimensions,
                            {Value{496U}, Value{0U}, Value{false}});
        auto* buffer = mark(TextureType::Color1D);
        block.AppendNewInst(Opcode::CompositeConstructU32x2, {Value{1U}, Value{2U}});
        const Value icoords{&block.back()};
        block.AppendNewInst(Opcode::BindlessImageRead, {Value{0U}, icoords});
        auto* image = mark(TextureType::Color2D);
        block.AppendNewInst(Opcode::BindlessImageRead, {Value{496U}, Value{1U}});
        auto* image_buffer = mark(TextureType::Buffer);
        Optimization::TexturePass(env, program, host);
        const auto check = [](const auto& descriptors, const IR::Inst* inst, u32 raw) {
            const auto idx = inst->Flags<IR::TextureInstInfo>().descriptor_index.Value();
            return descriptors.size() == 1 && idx == 0 &&
                   descriptors[idx].cbuf_index == IMMEDIATE_HANDLE_CBUF_INDEX &&
                   descriptors[idx].cbuf_offset == raw && descriptors[idx].count == 1 &&
                   inst->Arg(0).IsEmpty();
        };
        Require(check(program.info.texture_descriptors, sample, 0x12345003U) &&
                check(program.info.texture_buffer_descriptors, buffer, 496U) &&
                check(program.info.image_descriptors, image, 0U) &&
                check(program.info.image_buffer_descriptors, image_buffer, 496U),
                "literal TIC/TSC reflection lost the raw handle or descriptor family");
    }
    std::puts("REAL_IMMEDIATE_TEXTURE_HANDLE_PASS NS1_NS2=1 families=4 zero=1 unaligned_raw=1");
}

// Texture reflection and the runtime binders must use the same arithmetic,
// including a single shifted word, distinct masks, and storage images.
static void VerifyAffineTextureHandles() {
    using namespace Shader;
    using IR::Opcode;
    using IR::Value;
    for (bool native : {false, true}) {
        ObjectPool<IR::Inst> pool{96};
        IR::Block block{pool};
        IR::Program program{};
        program.stage = Stage::Fragment;
        program.blocks.push_back(&block);
        program.post_order_blocks.push_back(&block);
        SyntheticSource env{Stage::Fragment, native};
        env.texture_type = TextureType::Color2D;
        env.distinguish_texture_handles = true;
        HostTranslateInfo host{};
        host.max_per_stage_descriptor_sampled_images = 32;
        host.max_descriptor_set_sampled_images = 32;
        host.max_per_stage_descriptor_samplers = 32;
        host.max_descriptor_set_samplers = 32;
        host.max_per_stage_resources = 32;
        const auto emit = [&](Opcode op, std::initializer_list<Value> args) {
            block.AppendNewInst(op, args);
            return Value{&block.back()};
        };
        const auto raw = emit(Opcode::GetCbufU32, {Value{0U}, Value{124U}});
        const auto shifted = emit(Opcode::ShiftLeftLogical32, {raw, Value{2U}});
        const auto full = emit(Opcode::BitwiseAnd32, {shifted, Value{0x1f0U}});
        const auto small = emit(Opcode::BitwiseAnd32, {shifted, Value{0xf0U}});
        const auto zero = emit(Opcode::BitwiseAnd32, {shifted, Value{0U}});
        const auto coords = emit(Opcode::CompositeConstructF32x2, {Value{0.5f}, Value{0.5f}});
        const auto mark = [&](TextureType type) {
            IR::TextureInstInfo flags{};
            flags.type.Assign(type);
            block.back().SetFlags(flags);
            return &block.back();
        };
        const auto sample = [&](Value h) {
            block.AppendNewInst(Opcode::BindlessImageSampleImplicitLod,
                                {h, coords, Value{}, Value{}});
            return mark(TextureType::Color2D);
        };
        auto* a = sample(small);
        auto* z = sample(zero);
        block.AppendNewInst(Opcode::BindlessImageQueryDimensions,
                            {full, Value{0U}, Value{false}});
        auto* buffer = mark(TextureType::Color1D);
        const auto icoords = emit(Opcode::CompositeConstructU32x2, {Value{1U}, Value{2U}});
        block.AppendNewInst(Opcode::BindlessImageRead, {small, icoords});
        auto* image = mark(TextureType::Color2D);
        block.AppendNewInst(Opcode::BindlessImageRead, {full, Value{1U}});
        auto* image_buffer = mark(TextureType::Buffer);
        Optimization::TexturePass(env, program, host);
        const auto check = [](const auto& descriptors, const IR::Inst* inst, u32 expected) {
            const auto idx = inst->Flags<IR::TextureInstInfo>().descriptor_index.Value();
            if (idx >= descriptors.size()) return false;
            const auto& d = descriptors[idx];
            return d.cbuf_index == 0 && d.cbuf_offset == 124 &&
                   TransformTextureHandleWord(124U, d.primary_mask, d.shift_left) == expected &&
                   d.count == 1;
        };
        Require(program.info.texture_descriptors.size() == 2 &&
                check(program.info.texture_descriptors, a, 240U) &&
                check(program.info.texture_descriptors, z, 0U) &&
                check(program.info.texture_buffer_descriptors, buffer, 496U) &&
                check(program.info.image_descriptors, image, 240U) &&
                check(program.info.image_buffer_descriptors, image_buffer, 496U),
                "masked/shifted CBUF handle lost reflection or TIC format identity");
        Info merged{};
        const auto joined = Optimization::JoinTextureInfo(merged, program.info);
        Require(joined.textures.size() == 2 && merged.texture_descriptors.size() == 2,
                "different handle masks merged into one binding");
    }
    std::puts("REAL_AFFINE_TEXTURE_HANDLE_PASS NS1_NS2=1 families=4");
}


static void VerifyWideCbufTextureHandleLanes() {
    // The production TexturePass, not a copied tracking helper, must reflect
    // both halves of a native/legacy eight-byte CBUF load. The upper lane
    // starts at base+4 but shares the lower lane's original eight-byte array
    // extent. A second eight-byte size check at base+4 loses the last entry.
    using namespace Shader;
    using IR::Opcode;
    using IR::Value;
    for (bool native : {false, true}) {
        for (bool dynamic : {false, true}) {
            ObjectPool<IR::Inst> pool{96};
            IR::Block block{pool};
            IR::Program program{};
            program.stage = Stage::Fragment;
            program.blocks.push_back(&block);
            program.post_order_blocks.push_back(&block);
            SyntheticSource env{Stage::Fragment, native};
            env.texture_type = TextureType::Color2D;
            env.distinguish_texture_handles = true;
            HostTranslateInfo host{};
            host.max_per_stage_descriptor_sampled_images = 16;
            host.max_descriptor_set_sampled_images = 16;
            host.max_per_stage_descriptor_samplers = 16;
            host.max_descriptor_set_samplers = 16;
            host.max_per_stage_resources = 16;
            const auto emit = [&](Opcode op, std::initializer_list<Value> args) {
                block.AppendNewInst(op, args);
                return Value{&block.back()};
            };
            Value offset{240U};
            if (dynamic) {
                const auto index = emit(Opcode::GetCbufU32, {Value{0U}, Value{32U}});
                const auto scaled = emit(Opcode::ShiftLeftLogical32,
                                         {index, Value{3U}});
                offset = emit(Opcode::IAdd32, {Value{240U}, scaled});
            }
            const auto pair = emit(Opcode::GetCbufU32x2, {Value{1U}, offset});
            const auto low = emit(Opcode::CompositeExtractU32x2,
                                  {pair, Value{0U}});
            const auto high = emit(Opcode::CompositeExtractU32x2,
                                   {pair, Value{1U}});
            const auto coords = emit(Opcode::CompositeConstructF32x2,
                                     {Value{0.5f}, Value{0.5f}});
            const auto sample = [&](Value handle) {
                block.AppendNewInst(Opcode::BindlessImageSampleImplicitLod,
                                    {handle, coords, Value{}, Value{}});
                IR::TextureInstInfo flags{};
                flags.type.Assign(TextureType::Color2D);
                block.back().SetFlags(flags);
                return &block.back();
            };
            auto* a = sample(low);
            auto* b = sample(high);
            Optimization::TexturePass(env, program, host);
            const auto check = [&](const IR::Inst* inst, u32 expected_offset) {
                const auto idx = inst->Flags<IR::TextureInstInfo>().descriptor_index.Value();
                if (idx >= program.info.texture_descriptors.size()) return false;
                const auto& d = program.info.texture_descriptors[idx];
                // Dynamic arrays MUST keep the shader-side element selector.
                // Only a single static descriptor discards Arg(0).
                const bool keeps_index = !inst->Arg(0).IsEmpty();
                return keeps_index == dynamic &&
                       d.cbuf_index == 1 && d.cbuf_offset == expected_offset &&
                       d.count == (dynamic ? 2U : 1U);
            };
            const bool valid = program.info.texture_descriptors.size() == 2 &&
                               check(a, 240U) && check(b, 244U);
            if (!valid) {
                std::fprintf(stderr,
                    "REAL_WIDE_CBUF_CASE native=%u dynamic=%u count=%zu aidx=%u bidx=%u a_arg0=%u b_arg0=%u\n",
                    unsigned(native), unsigned(dynamic), program.info.texture_descriptors.size(),
                    a->Flags<IR::TextureInstInfo>().descriptor_index.Value(),
                    b->Flags<IR::TextureInstInfo>().descriptor_index.Value(),
                    unsigned(!a->Arg(0).IsEmpty()), unsigned(!b->Arg(0).IsEmpty()));
                for (const auto& descriptor : program.info.texture_descriptors) {
                    std::fprintf(stderr,
                        "REAL_WIDE_CBUF_DESC bank=%u offset=%u count=%u shift=%u\n",
                        descriptor.cbuf_index, descriptor.cbuf_offset,
                        descriptor.count, descriptor.size_shift);
                }
            }
            Require(valid,
                    "wide CBUF high lane lost bank/word, dynamic selector or final valid pair");
        }
    }
    std::puts("REAL_WIDE_CBUF_TEXTURE_HANDLE_PASS NS1_NS2=1 static=2 dynamic=2 full_pair_extent=1");
}

// Reflect right shifts through the active TexturePass and all descriptor
// families, not through a duplicate evaluator. Check irreversible bit loss.
static void VerifyRightShiftTextureHandles() {
    using namespace Shader;
    using IR::Opcode;
    using IR::Value;
    for (bool native : {false, true}) {
        for (u32 mode : {0U,1U,2U,3U,4U,5U,6U,7U}) {
            ObjectPool<IR::Inst> pool{128};
            IR::Block block{pool};
            IR::Program program{};
            program.stage = Stage::Fragment;
            program.blocks.push_back(&block);
            program.post_order_blocks.push_back(&block);
            SyntheticSource env{Stage::Fragment, native};
            env.texture_type = TextureType::Color2D;
            HostTranslateInfo host{};
            host.max_per_stage_descriptor_sampled_images = 64;
            host.max_descriptor_set_sampled_images = 64;
            host.max_per_stage_descriptor_samplers = 64;
            host.max_descriptor_set_samplers = 64;
            host.max_per_stage_resources = 64;
            const auto emit = [&](Opcode op, std::initializer_list<Value> args) {
                block.AppendNewInst(op, args);
                return Value{&block.back()};
            };
            const auto shl = [&](Value a, u32 n) {
                return emit(Opcode::ShiftLeftLogical32, {a, Value{n}});
            };
            const auto shr = [&](Value a, u32 n) {
                return emit(Opcode::ShiftRightLogical32, {a, Value{n}});
            };
            const auto bit_or = [&](Value a, Value b) {
                return emit(Opcode::BitwiseOr32, {a,b});
            };
            const auto bit_and = [&](Value a, u32 n) {
                return emit(Opcode::BitwiseAnd32, {a,Value{n}});
            };
            const auto index = emit(Opcode::GetCbufU32, {Value{2U},Value{0U}});
            const auto offset = mode == 6
                ? emit(Opcode::IAdd32, {Value{64U},shl(index,3)}) : Value{64U};
            const auto a = emit(Opcode::GetCbufU32, {Value{0U},offset});
            const auto b = emit(Opcode::GetCbufU32, {Value{1U},Value{128U}});
            Value handle{};
            constexpr u32 word = 0xabcdefabU;
            constexpr u32 other = 0x01234567U;
            u32 expected{};
            switch (mode) {
            case 0:
                handle = shr(a,4); expected = word >> 4; break;
            case 1:
                handle = shl(shr(a,4),4); expected = (word >> 4) << 4; break;
            case 2:
                handle = shr(shl(a,7),7); expected = (word << 7) >> 7; break;
            case 3:
                handle = shr(bit_or(a,shl(b,4)),8);
                expected = (word | (other << 4)) >> 8; break;
            case 4:
                handle = shr(Value{0xf0000030U},4);
                expected = 0x0f000003U; env.reject_cbuf_reads = true; break;
            case 5:
                handle = shr(a,31); expected = word >> 31; break;
            case 6:
                handle = bit_and(shr(bit_or(a,Value{0x80000000U}),3),0x1fffffffU);
                expected = ((word | 0x80000000U) >> 3) & 0x1fffffffU; break;
            default:
                handle = emit(Opcode::ShiftRightLogical32, {a,index}); break;
            }
            const auto coords = emit(Opcode::CompositeConstructF32x2,{Value{0.5f},Value{0.5f}});
            const auto mark = [&](TextureType type) {
                IR::TextureInstInfo flags{};
                flags.type.Assign(type);
                block.back().SetFlags(flags);
                return &block.back();
            };
            block.AppendNewInst(Opcode::BindlessImageSampleImplicitLod,{handle,coords,Value{},Value{}});
            const auto* sample = mark(TextureType::Color2D);
            if (mode == 0) {
                block.AppendNewInst(Opcode::BindlessImageFetch,{handle,Value{1U},Value{},Value{0U},Value{}});
                mark(TextureType::Buffer);
                const auto icoords = emit(Opcode::CompositeConstructU32x2,{Value{1U},Value{2U}});
                block.AppendNewInst(Opcode::BindlessImageRead,{handle,icoords});
                mark(TextureType::Color2D);
                block.AppendNewInst(Opcode::BindlessImageRead,{handle,Value{1U}});
                mark(TextureType::Buffer);
            }
            if (mode == 7) {
                bool rejected{};
                try { Optimization::TexturePass(env,program,host); }
                catch (const std::exception& e) {
                    rejected = std::string(e.what()).find("Variable bindless handle shift") != std::string::npos ||
                               DrawTimeUnknownRejection(e);
                }
                Require((rejected && program.info.texture_descriptors.empty()) ||
                        (!rejected && DrawTimeHandleProgram(program.info)),
                        "variable shift fell through to partial reflection");
                continue;
            }
            Optimization::TexturePass(env,program,host);
            Require(program.info.texture_descriptors.size() == 1,
                    "logical right shift failed real texture reflection");
            const auto& d = program.info.texture_descriptors[0];
            if (mode == 4) {
                Require(d.cbuf_index == IMMEDIATE_HANDLE_CBUF_INDEX &&
                        d.cbuf_offset == expected && d.shift_left == 0,
                        "literal right shift read an address or lost bits");
                continue;
            }
            const auto raw = [](u32 bank) { return bank == 0 ? 0xabcdefabU : 0x01234567U; };
            const u32 primary = TransformTextureHandleWord(raw(d.cbuf_index),d.primary_mask,d.shift_left);
            const u32 secondary = d.has_secondary
                ? TransformTextureHandleWord(raw(d.secondary_cbuf_index),d.secondary_mask,d.secondary_shift_left) : 0U;
            Require((primary | secondary | d.literal_bits) == expected &&
                    d.has_secondary == (mode == 3) &&
                    TransformTextureHandleWordWide(raw(d.cbuf_index),d.primary_mask,d.shift_left) == primary,
                    "right shift reflection lost guest bits or QMD wide-word equivalence");
            Require(mode != 6 || (d.count > 1 && d.size_shift == 3 && !sample->Arg(0).IsEmpty()),
                    "right-shifted dynamic table lost its shader index");
            if (mode == 0) {
                const auto check = [&](const auto& descriptors) {
                    return descriptors.size() == 1 &&
                           descriptors[0].cbuf_index == 0 && descriptors[0].cbuf_offset == 64 &&
                           descriptors[0].shift_left == (TEXTURE_HANDLE_RIGHT_SHIFT | 4U) &&
                           TransformTextureHandleWord(word,descriptors[0].primary_mask,
                                                      descriptors[0].shift_left) == expected;
                };
                Require(check(program.info.texture_buffer_descriptors) &&
                        check(program.info.image_descriptors) &&
                        check(program.info.image_buffer_descriptors),
                        "right shift missing from a descriptor family");
            }
        }
    }
    std::puts("REAL_RIGHT_SHIFT_TEXTURE_HANDLES_PASS NS1_NS2=1");
}

// XOR is not OR unless the variable bits are disjoint or the same
// source cancels bit-for-bit. An unresolved Select cannot choose one arm.
static void VerifyExactXorSelectTextureHandles() {
    using namespace Shader;
    using IR::Opcode;
    using IR::Value;
    for (bool native : {false,true}) {
        for (u32 mode : {0U,1U,2U,3U,4U,5U,6U,7U,8U,9U}) {
            ObjectPool<IR::Inst> pool{128};
            IR::Block block{pool};
            IR::Program program{};
            program.stage = Stage::Fragment;
            program.blocks.push_back(&block);
            program.post_order_blocks.push_back(&block);
            SyntheticSource env{Stage::Fragment,native};
            env.texture_type = TextureType::Color2D;
            HostTranslateInfo host{};
            host.max_per_stage_descriptor_sampled_images = 64;
            host.max_descriptor_set_sampled_images = 64;
            host.max_per_stage_descriptor_samplers = 64;
            host.max_descriptor_set_samplers = 64;
            host.max_per_stage_resources = 64;
            const auto emit = [&](Opcode op, std::initializer_list<Value> args) {
                block.AppendNewInst(op,args);
                return Value{&block.back()};
            };
            const auto word = [&](u32 bank,u32 offset) {
                return emit(Opcode::GetCbufU32,{Value{bank},Value{offset}});
            };
            const auto mask = [&](Value a,u32 n) { return emit(Opcode::BitwiseAnd32,{a,Value{n}}); };
            const auto bits = [&](Value a,u32 n) { return emit(Opcode::BitwiseOr32,{a,Value{n}}); };
            const auto x = [&](Value a,Value b) { return emit(Opcode::BitwiseXor32,{a,b}); };
            const auto a = word(0,64);
            const auto same_a = word(0,64);
            const auto b = word(1,128);
            const auto condition = emit(Opcode::INotEqual,{word(2,0),Value{0U}});
            constexpr u32 av = 0xabcdefabU;
            constexpr u32 bv = 0x12345678U;
            Value handle{};
            u32 expected{};
            switch (mode) {
            case 0:
                handle = x(Value{0xf0000012U},Value{0x00000010U});
                expected = 0xf0000002U; env.reject_cbuf_reads = true; break;
            case 1:
                handle = x(mask(a,0xffU),mask(same_a,0xf0U));
                expected = (av & 0xffU) ^ (av & 0xf0U); break;
            case 2:
                handle = x(bits(mask(a,0x0fU),0x80000000U),Value{0x80000100U});
                expected = ((av & 0x0fU) | 0x80000000U) ^ 0x80000100U; break;
            case 3:
                handle = x(bits(mask(a,0x0fU),0x80000000U),
                           bits(mask(b,0xf0U),0x80000000U));
                expected = (av & 0x0fU) ^ (bv & 0xf0U); break;
            case 4:
                handle = emit(Opcode::SelectU32,{condition,mask(a,0xffU),mask(same_a,0xffU)});
                expected = av & 0xffU; break;
            case 5:
                handle = emit(Opcode::SelectU32,{condition,a,b}); break;
            case 6:
                handle = x(a,Value{1U}); break;
            case 7:
                handle = x(a,b); break;
            case 8:
                // A forced-one bit suppresses the underlying word. Its
                // cancellation must remove that position from both masks.
                handle = x(bits(mask(a,0xffU),0x80U),bits(mask(same_a,0x80U),0x80U));
                expected = ((av & 0xffU) | 0x80U) ^ ((av & 0x80U) | 0x80U); break;
            default:
                // Identical dynamic sources may be emitted twice by SSA.
                const auto scaled = emit(Opcode::ShiftLeftLogical32,{word(2,4),Value{3U}});
                const auto offset = emit(Opcode::IAdd32,{Value{64U},scaled});
                const auto first = emit(Opcode::GetCbufU32,{Value{0U},offset});
                const auto second = emit(Opcode::GetCbufU32,{Value{0U},offset});
                handle = emit(Opcode::SelectU32,{condition,mask(first,0xffU),mask(second,0xffU)});
                expected = av & 0xffU; break;
            }
            const auto coords = emit(Opcode::CompositeConstructF32x2,{Value{0.5f},Value{0.5f}});
            const auto mark = [&](TextureType type) {
                IR::TextureInstInfo flags{};
                flags.type.Assign(type);
                block.back().SetFlags(flags);
                return &block.back();
            };
            block.AppendNewInst(Opcode::BindlessImageSampleImplicitLod,{handle,coords,Value{},Value{}});
            const auto* sample = mark(TextureType::Color2D);
            if (mode == 1) {
                block.AppendNewInst(Opcode::BindlessImageFetch,{handle,Value{1U},Value{},Value{0U},Value{}});
                mark(TextureType::Buffer);
                const auto icoords = emit(Opcode::CompositeConstructU32x2,{Value{1U},Value{2U}});
                block.AppendNewInst(Opcode::BindlessImageRead,{handle,icoords});
                mark(TextureType::Color2D);
                block.AppendNewInst(Opcode::BindlessImageRead,{handle,Value{1U}});
                mark(TextureType::Buffer);
            }
            if (mode >= 5 && mode <= 7) {
                bool rejected{};
                try { Optimization::TexturePass(env,program,host); }
                catch (const std::exception& e) {
                    const auto message = std::string(e.what());
                    rejected = message.find(mode == 5 ? "Distinct bindless handle select arms" :
                        (mode == 6 ? "Bindless handle XOR inverts variable bits" :
                                     "Overlapping variable bindless handle XOR terms")) != std::string::npos ||
                        DrawTimeUnknownRejection(e);
                }
                Require((rejected && program.info.texture_descriptors.empty()) ||
                        (!rejected && DrawTimeHandleProgram(program.info)),
                        "unsupported XOR/select fell back to partial reflection");
                continue;
            }
            Optimization::TexturePass(env,program,host);
            Require(program.info.texture_descriptors.size() == 1,
                    "exact XOR/select did not reflect a binding");
            const auto& d = program.info.texture_descriptors[0];
            if (mode == 0) {
                Require(d.cbuf_index == IMMEDIATE_HANDLE_CBUF_INDEX && d.cbuf_offset == expected,
                        "literal XOR was not folded exactly");
                continue;
            }
            const auto raw = [&](u32 bank) { return bank == 0 ? av : bv; };
            const u32 primary = TransformTextureHandleWord(raw(d.cbuf_index),d.primary_mask,d.shift_left);
            const u32 secondary = d.has_secondary
                ? TransformTextureHandleWord(raw(d.secondary_cbuf_index),d.secondary_mask,d.secondary_shift_left) : 0U;
            Require((primary | secondary | d.literal_bits) == expected &&
                    d.has_secondary == (mode == 3),
                    "exact XOR/select reflection lost bits or introduced a source");
            Require(mode != 9 || (d.count > 1 && d.size_shift == 3 && !sample->Arg(0).IsEmpty()),
                    "equivalent dynamic select lost its table index");
            if (mode == 1) {
                const auto check = [&](const auto& descriptors) {
                    return descriptors.size() == 1 && descriptors[0].cbuf_index == 0 &&
                           descriptors[0].cbuf_offset == 64 && descriptors[0].primary_mask == 0x0fU &&
                           descriptors[0].literal_bits == 0U;
                };
                Require(check(program.info.texture_buffer_descriptors) &&
                        check(program.info.image_descriptors) &&
                        check(program.info.image_buffer_descriptors),
                        "same-word XOR not reflected in all descriptor families");
            }
        }
    }
    std::puts("REAL_EXACT_XOR_SELECT_TEXTURE_HANDLES_PASS NS1_NS2=1");
}

// Real TexturePass bit-field handling: constant positions, boundaries,
// signed extension only when proved, and exact composition of two sources.
static void VerifyBitFieldTextureHandles() {
    using namespace Shader;
    using IR::Opcode;
    using IR::Value;
    for (bool native : {false,true}) {
        for (u32 mode=0;mode<16;++mode) {
            ObjectPool<IR::Inst> pool{128};
            IR::Block block{pool};
            IR::Program program{};
            program.stage=Stage::Fragment;
            program.blocks.push_back(&block);
            program.post_order_blocks.push_back(&block);
            SyntheticSource env{Stage::Fragment,native};
            env.texture_type=TextureType::Color2D;
            HostTranslateInfo host{};
            host.max_per_stage_descriptor_sampled_images=64;
            host.max_descriptor_set_sampled_images=64;
            host.max_per_stage_descriptor_samplers=64;
            host.max_descriptor_set_samplers=64;
            host.max_per_stage_resources=64;
            const auto emit=[&](Opcode op,std::initializer_list<Value> args) {
                block.AppendNewInst(op,args);
                return Value{&block.back()};
            };
            const auto word=[&](u32 bank,Value offset) {
                return emit(Opcode::GetCbufU32,{Value{bank},offset});
            };
            const auto extract=[&](Value a,u32 offset,u32 width,bool sign=false) {
                return emit(sign ? Opcode::BitFieldSExtract : Opcode::BitFieldUExtract,
                            {a,Value{offset},Value{width}});
            };
            const auto insert=[&](Value a,Value b,u32 offset,u32 width) {
                return emit(Opcode::BitFieldInsert,{a,b,Value{offset},Value{width}});
            };
            const auto mask=[&](Value a,u32 bits) {
                return emit(Opcode::BitwiseAnd32,{a,Value{bits}});
            };
            const auto a=word(0,Value{64U});
            const auto b=word(1,Value{128U});
            constexpr u32 av=0xabcdefabU,bv=0x12345678U;
            Value handle{};
            u32 expected{};
            const char* rejection=nullptr;
            switch(mode) {
            case 0:
                handle=extract(a,8,12); expected=(av>>8)&0xfffU; break;
            case 1:
                handle=extract(a,0,32); expected=av; break;
            case 2:
                handle=extract(a,30,8); expected=av>>30; break;
            case 3:
                handle=extract(a,7,0); env.reject_cbuf_reads=true; break;
            case 4:
                handle=extract(a,32,8); env.reject_cbuf_reads=true; break;
            case 5:
                handle=extract(Value{0xa0U},4,4,true);
                expected=0xfffffffaU; env.reject_cbuf_reads=true; break;
            case 6:
                handle=extract(mask(a,0x7fU),0,8,true); expected=av&0x7fU; break;
            case 7:
                handle=extract(emit(Opcode::BitwiseOr32,{mask(a,0x7fU),Value{0x80U}}),0,8,true);
                expected=(av&0x7fU)|0xffffff80U; break;
            case 8:
                handle=extract(a,0,8,true);
                rejection="Variable bindless handle sign extension"; break;
            case 9:
                handle=insert(a,b,8,8); expected=(av&~0xff00U)|((bv&0xffU)<<8); break;
            case 10:
                handle=insert(a,Value{5U},28,8); expected=(av&0x0fffffffU)|0x50000000U; break;
            case 11:
                handle=insert(a,b,5,0); expected=av; break;
            case 12:
                handle=insert(a,b,0,32); expected=bv; break;
            case 13:
                handle=emit(Opcode::BitFieldInsert,{a,b,Value{8U},word(2,Value{0U})});
                rejection="Variable bindless handle insertion field"; break;
            case 14:
                handle=emit(Opcode::BitFieldUExtract,{a,word(2,Value{0U}),Value{8U}});
                rejection="Variable bindless handle extraction field"; break;
            default: {
                const auto scaled=emit(Opcode::ShiftLeftLogical32,
                                      {word(2,Value{0U}),Value{3U}});
                const auto offset=emit(Opcode::IAdd32,{Value{64U},scaled});
                handle=insert(word(0,offset),b,16,8);
                expected=(av&~0xff0000U)|((bv&0xffU)<<16); break;
            }
            }
            const auto coords=emit(Opcode::CompositeConstructF32x2,{Value{0.5f},Value{0.5f}});
            const auto mark=[&](TextureType type) {
                IR::TextureInstInfo flags{};
                flags.type.Assign(type);
                block.back().SetFlags(flags);
                return &block.back();
            };
            block.AppendNewInst(Opcode::BindlessImageSampleImplicitLod,{handle,coords,Value{},Value{}});
            const auto* sample=mark(TextureType::Color2D);
            if (mode==0 || mode==10) {
                block.AppendNewInst(Opcode::BindlessImageFetch,{handle,Value{1U},Value{},Value{0U},Value{}});
                mark(TextureType::Buffer);
                const auto icoords=emit(Opcode::CompositeConstructU32x2,{Value{1U},Value{2U}});
                block.AppendNewInst(Opcode::BindlessImageRead,{handle,icoords});
                mark(TextureType::Color2D);
                block.AppendNewInst(Opcode::BindlessImageRead,{handle,Value{1U}});
                mark(TextureType::Buffer);
            }
            if (rejection) {
                bool rejected{};
                try { Optimization::TexturePass(env,program,host); }
                catch (const std::exception& e) {
                    rejected=std::string(e.what()).find(rejection)!=std::string::npos ||
                             DrawTimeUnknownRejection(e);
                }
                Require((rejected && program.info.texture_descriptors.empty()) ||
                        (!rejected && DrawTimeHandleProgram(program.info)),
                        "unrepresentable bit field fell through to partial reflection");
                continue;
            }
            Optimization::TexturePass(env,program,host);
            Require(program.info.texture_descriptors.size()==1,
                    "exact bit field failed real descriptor reflection");
            const auto& d=program.info.texture_descriptors[0];
            if (mode>=3 && mode<=5) {
                Require(d.cbuf_index==IMMEDIATE_HANDLE_CBUF_INDEX && d.cbuf_offset==expected,
                        "constant bit field was not reflected as an exact literal");
                continue;
            }
            const auto raw=[&](u32 bank) { return bank==0 ? av : bv; };
            const u32 primary=TransformTextureHandleWord(raw(d.cbuf_index),d.primary_mask,d.shift_left);
            const u32 secondary=d.has_secondary ?
                TransformTextureHandleWord(raw(d.secondary_cbuf_index),d.secondary_mask,d.secondary_shift_left) : 0U;
            Require((primary|secondary|d.literal_bits)==expected &&
                    d.has_secondary==(mode==9 || mode==15),
                    "bit field lost a source, sign or preserved base bits");
            Require(mode!=15 || (d.count>1 && d.size_shift==3 && !d.secondary_is_dynamic &&
                                  !sample->Arg(0).IsEmpty()),
                    "bit field insertion lost dynamic primary or fixed secondary");
            if (mode==0 || mode==10) {
                const auto check=[&](const auto& descriptors) {
                    return descriptors.size()==1 && descriptors[0].cbuf_index==0 &&
                           descriptors[0].cbuf_offset==64 &&
                           (TransformTextureHandleWord(av,descriptors[0].primary_mask,
                                                        descriptors[0].shift_left) |
                            descriptors[0].literal_bits)==expected;
                };
                Require(check(program.info.texture_buffer_descriptors) &&
                        check(program.info.image_descriptors) &&
                        check(program.info.image_buffer_descriptors),
                        "bit field transform missing from a descriptor family");
            }
        }
    }
    std::puts("REAL_BIT_FIELD_TEXTURE_HANDLES_PASS NS1_NS2=1");
}

// Arithmetic accepted only with an exact proof. A masked-out pair must
// not need the discarded bank or prevent storage-image reflection.
static void VerifyHandleArithmeticAndDeadPairs() {
    using namespace Shader;
    using IR::Opcode;
    using IR::Value;
    for (bool native : {false,true}) {
        for (u32 mode=0;mode<29;++mode) {
            ObjectPool<IR::Inst> pool{128};
            IR::Block block{pool};
            IR::Program program{};
            program.stage=Stage::Fragment;
            program.blocks.push_back(&block);
            program.post_order_blocks.push_back(&block);
            SyntheticSource env{Stage::Fragment,native};
            env.texture_type=TextureType::Color2D;
            HostTranslateInfo host{};
            host.max_per_stage_descriptor_sampled_images=64;
            host.max_descriptor_set_sampled_images=64;
            host.max_per_stage_descriptor_samplers=64;
            host.max_descriptor_set_samplers=64;
            host.max_per_stage_resources=64;
            const auto emit=[&](Opcode op,std::initializer_list<Value> args) {
                block.AppendNewInst(op,args);
                return Value{&block.back()};
            };
            const auto word=[&](u32 bank,Value offset) {
                return emit(Opcode::GetCbufU32,{Value{bank},offset});
            };
            const auto mask=[&](Value a,u32 n) { return emit(Opcode::BitwiseAnd32,{a,Value{n}}); };
            const auto either=[&](Value a,Value b) { return emit(Opcode::BitwiseOr32,{a,b}); };
            const auto add=[&](Value a,Value b) { return emit(Opcode::IAdd32,{a,b}); };
            const auto a=word(0,Value{64U});
            const auto b=word(1,Value{128U});
            constexpr u32 av=0xabcdefabU,bv=0x12345678U,cv=0x87654321U;
            const auto pair=[&] { return either(mask(a,0xffU),mask(b,0xff00U)); };
            Value handle{};
            u32 expected{};
            const char* rejection=nullptr;
            switch(mode) {
            case 0:
                handle=add(mask(a,0xffU),mask(b,0xff00U));
                expected=(av&0xffU)+(bv&0xff00U); break;
            case 1:
                handle=add(mask(a,0xffU),Value{0x80000000U});
                expected=(av&0xffU)+0x80000000U; break;
            case 2:
                handle=emit(Opcode::IMul32,{mask(a,0xffU),Value{256U}});
                expected=(av&0xffU)*256U; break;
            case 3:
                handle=emit(Opcode::IMul32,{a,Value{0U}});
                env.reject_cbuf_reads=true; break;
            case 4:
                handle=emit(Opcode::ISub32,{a,word(0,Value{64U})});
                env.reject_cbuf_reads=true; break;
            case 5:
                handle=add(Value{0xffffffffU},Value{4U}); expected=3U;
                env.reject_cbuf_reads=true; break;
            case 6:
                handle=add(a,Value{1U}); rejection="Bindless handle addition can carry"; break;
            case 7:
                handle=emit(Opcode::IMul32,{a,Value{3U}});
                rejection="Bindless handle multiplication needs a general program"; break;
            case 8:
                handle=emit(Opcode::ISub32,{a,b});
                rejection="Bindless handle subtraction needs a general program"; break;
            case 9:
                handle=mask(pair(),0xffU); expected=av&0xffU;
                env.forbidden_texture_cbuf_bank=1U; break;
            case 10:
                handle=mask(pair(),0xff00U); expected=bv&0xff00U;
                env.forbidden_texture_cbuf_bank=0U; break;
            case 11:
                handle=mask(pair(),0xff0000U); env.reject_cbuf_reads=true; break;
            case 12:
            case 13: {
                const auto scaled=emit(Opcode::ShiftLeftLogical32,
                                      {word(2,Value{0U}),Value{3U}});
                const auto da=word(0,add(Value{64U},scaled));
                const auto db=mode==12 ? b : word(1,add(Value{128U},scaled));
                handle=mask(either(mask(da,0xffU),mask(db,0xff00U)),0xff00U);
                expected=bv&0xff00U; env.forbidden_texture_cbuf_bank=0U; break;
            }
            case 14:
                handle=either(mask(pair(),0xffU),mask(word(3,Value{192U}),0xff0000U));
                expected=(av&0xffU)|(cv&0xff0000U); env.forbidden_texture_cbuf_bank=1U; break;
            case 15:
                handle=either(pair(),Value{0xff00U});
                expected=(av&0xffU)|0xff00U; env.forbidden_texture_cbuf_bank=1U; break;
            case 16:
                handle=add(a,word(0,Value{64U})); expected=av+av; break;
            case 17:
                handle=add(pair(),pair()); expected=((av&0xffU)|(bv&0xff00U))<<1; break;
            case 18:
                handle=emit(Opcode::ShiftRightArithmetic32,{mask(a,0x7fffffffU),Value{4U}});
                expected=(av&0x7fffffffU)>>4; break;
            case 19:
                handle=emit(Opcode::ShiftRightArithmetic32,
                            {either(mask(a,0xffU),Value{0x80000000U}),Value{4U}});
                expected=0xf8000000U|((av&0xffU)>>4); break;
            case 20:
                handle=emit(Opcode::ShiftRightArithmetic32,{Value{0x80000000U},Value{32U}});
                expected=~0U; env.reject_cbuf_reads=true; break;
            case 21:
                handle=emit(Opcode::ShiftRightArithmetic32,{a,Value{4U}});
                rejection="Variable bindless handle arithmetic shift sign"; break;
            case 22:
                handle=emit(Opcode::ShiftRightArithmetic32,{a,b});
                rejection="Variable bindless handle arithmetic shift"; break;
            case 23:
                handle=emit(Opcode::BitwiseNot32,{Value{0x1234U}});
                expected=~0x1234U; env.reject_cbuf_reads=true; break;
            case 24:
                handle=emit(Opcode::INeg32,{Value{0x1234U}});
                expected=0U-0x1234U; env.reject_cbuf_reads=true; break;
            case 25:
                handle=emit(Opcode::BitwiseNot32,{a});
                rejection="Variable bindless handle unary arithmetic"; break;
            case 26:
                handle=emit(Opcode::INeg32,{a});
                rejection="Variable bindless handle unary arithmetic"; break;
            case 27:
                handle=emit(Opcode::ShiftRightArithmetic32,{a,Value{0U}});
                expected=av; break;
            default:
                handle=emit(Opcode::ShiftRightArithmetic32,
                            {either(mask(a,0xffU),Value{0x80000000U}),Value{63U}});
                expected=~0U; env.reject_cbuf_reads=true; break;
            }
            const auto coords=emit(Opcode::CompositeConstructF32x2,{Value{0.5f},Value{0.5f}});
            const auto mark=[&](TextureType type) {
                IR::TextureInstInfo flags{};
                flags.type.Assign(type);
                block.back().SetFlags(flags);
                return &block.back();
            };
            block.AppendNewInst(Opcode::BindlessImageSampleImplicitLod,{handle,coords,Value{},Value{}});
            const auto* sample=mark(TextureType::Color2D);
            const bool pair_expected=mode==0 || mode==14 || mode==17;
            const bool immediate=mode==3 || mode==4 || mode==5 || mode==11 ||
                                 mode==20 || mode==23 || mode==24 || mode==28;
            if (!pair_expected && !rejection) {
                block.AppendNewInst(Opcode::BindlessImageFetch,{handle,Value{1U},Value{},Value{0U},Value{}});
                mark(TextureType::Buffer);
                const auto icoords=emit(Opcode::CompositeConstructU32x2,{Value{1U},Value{2U}});
                block.AppendNewInst(Opcode::BindlessImageRead,{handle,icoords});
                mark(TextureType::Color2D);
                block.AppendNewInst(Opcode::BindlessImageRead,{handle,Value{1U}});
                mark(TextureType::Buffer);
            }
            if (rejection) {
                bool rejected{};
                try { Optimization::TexturePass(env,program,host); }
                catch (const std::exception& e) {
                    rejected=std::string(e.what()).find(rejection)!=std::string::npos ||
                             DrawTimeUnknownRejection(e);
                }
                Require((rejected && program.info.texture_descriptors.empty()) ||
                        (!rejected && DrawTimeHandleProgram(program.info)),
                        "unsupported arithmetic fell through to partial reflection");
                continue;
            }
            Optimization::TexturePass(env,program,host);
            Require(program.info.texture_descriptors.size()==1,
                    "exact arithmetic did not reflect a binding");
            const auto& d=program.info.texture_descriptors[0];
            const auto raw=[&](u32 bank) { return bank==0 ? av : bank==1 ? bv : cv; };
            const auto eval=[&](const auto& desc) {
                if (desc.cbuf_index==IMMEDIATE_HANDLE_CBUF_INDEX) return desc.cbuf_offset;
                return TransformTextureHandleWord(raw(desc.cbuf_index),desc.primary_mask,desc.shift_left) |
                       desc.literal_bits;
            };
            const u32 secondary=d.has_secondary ?
                TransformTextureHandleWord(raw(d.secondary_cbuf_index),d.secondary_mask,d.secondary_shift_left) : 0U;
            Require(d.has_secondary==pair_expected &&
                    (eval(d)|secondary)==expected &&
                    (d.cbuf_index==IMMEDIATE_HANDLE_CBUF_INDEX)==immediate,
                    "arithmetic or dead-pair elimination changed the raw handle");
            Require((mode!=12 || (d.cbuf_index==1 && d.count==1 && sample->Arg(0).IsEmpty())) &&
                    (mode!=13 || (d.cbuf_index==1 && d.count>1 && d.size_shift==3 &&
                                  !sample->Arg(0).IsEmpty())),
                    "discarded primary changed the surviving table index");
            if (!pair_expected) {
                const auto check=[&](const auto& descriptors) {
                    return descriptors.size()==1 && eval(descriptors[0])==expected &&
                           descriptors[0].cbuf_index==d.cbuf_index &&
                           descriptors[0].cbuf_offset==d.cbuf_offset &&
                           descriptors[0].count==d.count;
                };
                Require(check(program.info.texture_buffer_descriptors) &&
                        check(program.info.image_descriptors) &&
                        check(program.info.image_buffer_descriptors),
                        "arithmetic or pruning not reflected in all descriptor families");
            }
        }
    }
    std::puts("REAL_HANDLE_ARITHMETIC_DEAD_PAIRS_PASS NS1_NS2=1");
}

// Reflect AND across the complete expression, not a CBUF found by BFS.
// Resolve phi only if all defined incoming values have one binding.
static void VerifyHandleIntersectionAndPhi() {
    using namespace Shader;
    using IR::Opcode;
    using IR::Value;
    for (bool native : {false,true}) {
        for (u32 mode=0;mode<12;++mode) {
            ObjectPool<IR::Inst> pool{128};
            IR::Block block{pool}, left{pool}, right{pool};
            IR::Program program{};
            program.stage=Stage::Fragment;
            program.blocks.push_back(&block);
            program.post_order_blocks.push_back(&block);
            SyntheticSource env{Stage::Fragment,native};
            env.texture_type=TextureType::Color2D;
            HostTranslateInfo host{};
            host.max_per_stage_descriptor_sampled_images=64;
            host.max_descriptor_set_sampled_images=64;
            host.max_per_stage_descriptor_samplers=64;
            host.max_descriptor_set_samplers=64;
            host.max_per_stage_resources=64;
            const auto emit=[&](Opcode op,std::initializer_list<Value> args) {
                block.AppendNewInst(op,args);
                return Value{&block.back()};
            };
            const auto word=[&](u32 bank,Value offset) {
                return emit(Opcode::GetCbufU32,{Value{bank},offset});
            };
            const auto mask=[&](Value a,u32 n) { return emit(Opcode::BitwiseAnd32,{a,Value{n}}); };
            const auto either=[&](Value a,Value b) { return emit(Opcode::BitwiseOr32,{a,b}); };
            const auto both=[&](Value a,Value b) { return emit(Opcode::BitwiseAnd32,{a,b}); };
            constexpr u32 av=0xabcdefabU,bv=0x12345678U;
            Value handle{};
            u32 expected{};
            const char* rejection=nullptr;
            if (mode>=8) {
                program.blocks.push_back(&left);
                program.blocks.push_back(&right);
                program.post_order_blocks.push_back(&left);
                program.post_order_blocks.push_back(&right);
                left.AddBranch(&block);
                right.AddBranch(&block);
                left.AppendNewInst(Opcode::GetCbufU32,{Value{0U},Value{64U}});
                const Value incoming_left=mode==11 ? Value{0x123U} : Value{&left.back()};
                if (mode==9) {
                    right.AppendNewInst(Opcode::UndefU32,{});
                } else {
                    right.AppendNewInst(Opcode::GetCbufU32,
                                        {Value{mode==10 ? 2U : 0U},Value{64U}});
                }
                const Value incoming_right=mode==11 ? Value{0x123U} : Value{&right.back()};
                block.AppendNewInst(Opcode::Phi,{});
                auto& phi=block.back();
                phi.SetFlags(IR::Type::U32);
                phi.AddPhiOperand(&left,incoming_left);
                phi.AddPhiOperand(&right,incoming_right);
                handle=Value{&phi};
                expected=mode==11 ? 0x123U : av;
                if (mode==11) env.reject_cbuf_reads=true;
                if (mode==10) rejection="Distinct bindless handle phi arms";
            } else {
                const auto a=word(0,Value{64U});
                const auto b=word(2,Value{128U});
                switch (mode) {
                case 0:
                    handle=both(mask(a,0xffU),mask(word(0,Value{64U}),0xf0U));
                    expected=av&0xf0U; break;
                case 1:
                    handle=both(mask(a,0xffU),mask(b,0xff00U));
                    env.reject_cbuf_reads=true; break;
                case 2:
                    handle=both(either(mask(a,0xffU),Value{0x10000U}),
                                either(mask(b,0xff00U),Value{0x1000fU}));
                    expected=(av&0x0fU)|0x10000U;
                    env.forbidden_texture_cbuf_bank=2U; break;
                case 3:
                    handle=both(either(mask(a,0xffU),mask(b,0xff00U)),
                                either(mask(b,0xf000U),mask(a,0xf0U)));
                    expected=(av&0xf0U)|(bv&0xf000U); break;
                case 4:
                    handle=both(a,b); rejection="Distinct variable bindless handle AND terms"; break;
                case 5:
                    // Keep the historical bank-1 specialized mask read.
                    handle=both(a,word(1,Value{128U}));
                    env.distinguish_texture_handles=true;
                    expected=av&128U; break;
                case 6: {
                    const auto scaled=emit(Opcode::ShiftLeftLogical32,
                                          {word(3,Value{0U}),Value{3U}});
                    const auto offset=emit(Opcode::IAdd32,{Value{64U},scaled});
                    handle=both(mask(word(0,offset),0xffU),mask(word(0,offset),0xf0U));
                    expected=av&0xf0U; break;
                }
                default:
                    handle=both(either(mask(a,0xffU),mask(b,0xff00U)),mask(a,0xf0U));
                    expected=av&0xf0U; env.forbidden_texture_cbuf_bank=2U; break;
                }
            }
            const auto coords=emit(Opcode::CompositeConstructF32x2,{Value{0.5f},Value{0.5f}});
            const auto mark=[&](TextureType type) {
                IR::TextureInstInfo flags{};
                flags.type.Assign(type);
                block.back().SetFlags(flags);
                return &block.back();
            };
            block.AppendNewInst(Opcode::BindlessImageSampleImplicitLod,{handle,coords,Value{},Value{}});
            const auto* sample=mark(TextureType::Color2D);
            if (mode!=3 && !rejection) {
                block.AppendNewInst(Opcode::BindlessImageFetch,{handle,Value{1U},Value{},Value{0U},Value{}});
                mark(TextureType::Buffer);
                const auto icoords=emit(Opcode::CompositeConstructU32x2,{Value{1U},Value{2U}});
                block.AppendNewInst(Opcode::BindlessImageRead,{handle,icoords});
                mark(TextureType::Color2D);
                block.AppendNewInst(Opcode::BindlessImageRead,{handle,Value{1U}});
                mark(TextureType::Buffer);
            }
            if (rejection) {
                bool rejected{};
                try { Optimization::TexturePass(env,program,host); }
                catch (const std::exception& e) {
                    rejected=std::string(e.what()).find(rejection)!=std::string::npos ||
                             DrawTimeUnknownRejection(e);
                }
                Require((rejected && program.info.texture_descriptors.empty()) ||
                        (mode != 10 && !rejected && DrawTimeHandleProgram(program.info)),
                        "incompatible AND/phi selected an arbitrary source");
                continue;
            }
            Optimization::TexturePass(env,program,host);
            Require(program.info.texture_descriptors.size()==1,
                    "exact AND/phi failed real descriptor reflection");
            const auto& d=program.info.texture_descriptors[0];
            const auto raw=[&](u32 bank) { return bank==0 ? av : bv; };
            const auto eval=[&](const auto& desc) {
                if (desc.cbuf_index==IMMEDIATE_HANDLE_CBUF_INDEX) return desc.cbuf_offset;
                return TransformTextureHandleWord(raw(desc.cbuf_index),desc.primary_mask,desc.shift_left) |
                       desc.literal_bits;
            };
            const u32 secondary=d.has_secondary ?
                TransformTextureHandleWord(raw(d.secondary_cbuf_index),d.secondary_mask,d.secondary_shift_left) : 0U;
            Require(d.has_secondary==(mode==3) && (eval(d)|secondary)==expected &&
                    (d.cbuf_index==IMMEDIATE_HANDLE_CBUF_INDEX)==(mode==1 || mode==11),
                    "AND/phi reflection lost contributing bits or kept an undefined source");
            Require(mode!=6 || (d.count>1 && d.size_shift==3 && !sample->Arg(0).IsEmpty()),
                    "AND of dynamic words lost its shared index");
            if (mode!=3) {
                const auto check=[&](const auto& descriptors) {
                    return descriptors.size()==1 && eval(descriptors[0])==expected &&
                           descriptors[0].cbuf_index==d.cbuf_index &&
                           descriptors[0].cbuf_offset==d.cbuf_offset;
                };
                Require(check(program.info.texture_buffer_descriptors) &&
                        check(program.info.image_descriptors) &&
                        check(program.info.image_buffer_descriptors),
                        "AND/phi descriptor family mismatch");
            }
        }
    }
    std::puts("REAL_HANDLE_INTERSECTION_PHI_PASS NS1_NS2=1");
}

// Repeated reads of one source word must not occupy separate descriptors or
// turn a representable nested OR into an arbitrary subset of its operands.
static void VerifyRepeatedTextureHandleWords() {
    using namespace Shader;
    using IR::Opcode;
    using IR::Value;
    for (bool native : {false, true}) {
        for (u32 mode : {0U, 1U, 2U, 3U, 4U, 5U}) {
            ObjectPool<IR::Inst> pool{128};
            IR::Block block{pool};
            IR::Program program{};
            program.stage = Stage::Fragment;
            program.blocks.push_back(&block);
            program.post_order_blocks.push_back(&block);
            SyntheticSource env{Stage::Fragment, native};
            env.texture_type = TextureType::Color2D;
            HostTranslateInfo host{};
            host.max_per_stage_descriptor_sampled_images = 64;
            host.max_descriptor_set_sampled_images = 64;
            host.max_per_stage_descriptor_samplers = 64;
            host.max_descriptor_set_samplers = 64;
            host.max_per_stage_resources = 64;
            const auto emit = [&](Opcode op, std::initializer_list<Value> args) {
                block.AppendNewInst(op, args);
                return Value{&block.back()};
            };
            const auto index = emit(Opcode::GetCbufU32, {Value{2U}, Value{0U}});
            const auto word = [&](u32 bank, u32 offset) {
                if (mode != 3)
                    return emit(Opcode::GetCbufU32, {Value{bank}, Value{offset}});
                const auto scaled = emit(Opcode::ShiftLeftLogical32, {index, Value{3U}});
                const auto address = emit(Opcode::IAdd32, {Value{offset}, scaled});
                return emit(Opcode::GetCbufU32, {Value{bank}, address});
            };
            const auto mask = [&](Value a, u32 bits) {
                return emit(Opcode::BitwiseAnd32, {a, Value{bits}});
            };
            const auto combine = [&](Value a, Value b) {
                return emit(Opcode::BitwiseOr32, {a, b});
            };
            const auto a = mask(word(0, 64), 0xf0U);
            const auto repeated_a = mask(word(0, 64), 0x0fU);
            const auto b = mask(word(1, 128), 0xff00U);
            Value handle{};
            if (mode == 0) {
                handle = combine(a, repeated_a);
            } else if (mode == 1) {
                handle = combine(combine(a, b), repeated_a);
            } else if (mode == 2 || mode == 3) {
                const auto repeated_b = mask(word(1, 128), 0xf0000U);
                handle = combine(combine(a, b), combine(repeated_b, repeated_a));
            } else if (mode == 4) {
                handle = combine(combine(a, b), word(3, 192));
            } else {
                const auto shifted = emit(Opcode::ShiftLeftLogical32, {repeated_a, Value{1U}});
                handle = combine(a, shifted);
            }
            handle = combine(handle, Value{0x80000000U});
            const auto coords = emit(Opcode::CompositeConstructF32x2, {Value{0.5f}, Value{0.5f}});
            const auto mark = [&](TextureType type) {
                IR::TextureInstInfo flags{};
                flags.type.Assign(type);
                block.back().SetFlags(flags);
                return &block.back();
            };
            block.AppendNewInst(Opcode::BindlessImageSampleImplicitLod,
                                {handle, coords, Value{}, Value{}});
            const auto* sample = mark(TextureType::Color2D);
            if (mode == 0) {
                block.AppendNewInst(Opcode::BindlessImageFetch,
                                    {handle, Value{1U}, Value{}, Value{0U}, Value{}});
                mark(TextureType::Buffer);
                const auto icoords = emit(Opcode::CompositeConstructU32x2, {Value{1U}, Value{2U}});
                block.AppendNewInst(Opcode::BindlessImageRead, {handle, icoords});
                mark(TextureType::Color2D);
                block.AppendNewInst(Opcode::BindlessImageRead, {handle, Value{1U}});
                mark(TextureType::Buffer);
            }
            if (mode == 4) {
                bool rejected{};
                try { Optimization::TexturePass(env, program, host); }
                catch (const std::exception& e) {
                    rejected = std::string(e.what()).find("More than two distinct bindless handle terms")
                               != std::string::npos || DrawTimeUnknownRejection(e);
                }
                if (!rejected) {
                    Require(program.info.texture_descriptors.size() == 1 &&
                            program.info.texture_descriptors[0].handle_program != ~0U &&
                            !program.info.texture_descriptors[0].has_secondary &&
                            program.info.texture_descriptors[0].count == 1 &&
                            program.info.texture_descriptors[0].handle_program <
                                program.info.handle_programs.size() &&
                            !program.info.handle_programs[
                                program.info.texture_descriptors[0].handle_program].empty(),
                            "third distinct word fell through to partial reflection");
                    continue;
                }
                Require(program.info.texture_descriptors.empty(),
                        "third distinct word fell through to partial reflection");
                continue;
            }
            Optimization::TexturePass(env, program, host);
            Require(program.info.texture_descriptors.size() == 1 &&
                    sample->Flags<IR::TextureInstInfo>().descriptor_index.Value() == 0,
                    "repeated word reflection produced a wrong binding");
            const auto& d = program.info.texture_descriptors[0];
            Require(d.cbuf_index == 0 && d.cbuf_offset == 64 &&
                    d.primary_mask == (mode == 5 ? 0xf0U : 0xffU) &&
                    d.shift_left == 0 && d.literal_bits == 0x80000000U &&
                    d.has_secondary == (mode != 0),
                    "repeated word lost its exact source, mask or literal bits");
            if (mode == 0) {
                const auto check = [](const auto& descriptors) {
                    return descriptors.size() == 1 && descriptors[0].cbuf_index == 0 &&
                           descriptors[0].cbuf_offset == 64 && descriptors[0].primary_mask == 0xffU &&
                           descriptors[0].shift_left == 0 && descriptors[0].literal_bits == 0x80000000U;
                };
                Require(check(program.info.texture_buffer_descriptors) &&
                        check(program.info.image_descriptors) &&
                        check(program.info.image_buffer_descriptors),
                        "repeated source was not reflected in all descriptor families");
            } else {
                Require(d.secondary_cbuf_index == (mode == 5 ? 0U : 1U) &&
                        d.secondary_cbuf_offset == (mode == 5 ? 64U : 128U) &&
                        d.secondary_shift_left == (mode == 5 ? 1U : 0U) &&
                        d.secondary_mask == (mode == 5 ? 0x0fU :
                            (mode == 1 ? 0xff00U : 0xfff00U)) &&
                        d.secondary_is_dynamic == (mode == 3),
                        "repeated pair merged distinct terms or lost the secondary mask");
                Require(mode != 3 || (d.count > 1 && d.size_shift == 3 &&
                                      !sample->Arg(0).IsEmpty()),
                        "shared array index lost during repeated word folding");
            }
        }
    }
    std::puts("REAL_REPEATED_TEXTURE_HANDLE_WORDS_PASS NS1_NS2=1");
}

// The selected vector lane, not another lane or its insertion index, owns
// the descriptor. Literal OR bits must survive reflection and later AND/SHL.
// TrackCached's active path must terminate across recursive SSA searches,
// unwind on rejection, and keep successful acyclic reflection unchanged.
static void VerifyBoundedHandleTracking() {
    using namespace Shader;
    using IR::Opcode;
    using IR::Value;
    for (bool native : {false,true}) {
        SyntheticSource env{Stage::Fragment, native};
        HostTranslateInfo host{};
        host.max_per_stage_descriptor_sampled_images = 32;
        host.max_descriptor_set_sampled_images = 32;
        host.max_per_stage_descriptor_samplers = 32;
        host.max_descriptor_set_samplers = 32;
        host.max_per_stage_resources = 32;
        for (u32 mode : {0U,1U,2U,3U,4U,5U,6U,7U,8U,9U,10U,11U,12U,13U,14U,15U,
                         16U,17U,18U,19U,20U,21U}) {
            ObjectPool<IR::Inst> pool{256};
            IR::Block entry{pool}, body{pool};
            IR::Program program{};
            program.stage = Stage::Fragment;
            program.blocks.push_back(&entry);
            program.blocks.push_back(&body);
            program.post_order_blocks.push_back(&body);
            program.post_order_blocks.push_back(&entry);
            entry.AddBranch(&body);
            entry.AppendNewInst(Opcode::GetCbufU32, {Value{0U},Value{64U}});
            Value handle{&entry.back()};
            if (mode == 0 || mode >= 3) {
                body.AddBranch(&body);
                body.AppendNewInst(Opcode::Phi,{});
                auto& phi = body.back();
                phi.SetFlags(IR::Type::U32);
                phi.AddPhiOperand(&entry, handle);
                if (mode == 0) {
                    // Value-changing loop: must still fail closed.
                    body.AppendNewInst(Opcode::BitwiseOr32,{Value{&phi},Value{1U}});
                    handle = Value{&body.back()};
                } else if (mode == 4) {
                    // Identity-only loop: the value is provably unchanged.
                    body.AppendNewInst(Opcode::Identity,{Value{&phi}});
                    body.back().SetFlags(IR::Type::U32);
                    handle = Value{&body.back()};
                } else if (mode >= 5 && mode <= 10) {
                    // Exact arithmetic/bitwise SSA identities: the same
                    // handle reaches the loop header on every iteration.
                    switch (mode) {
                    case 5: body.AppendNewInst(Opcode::BitwiseOr32,
                                              {Value{&phi},Value{0U}}); break;
                    case 6: body.AppendNewInst(Opcode::BitwiseXor32,
                                              {Value{0U},Value{&phi}}); break;
                    case 7: body.AppendNewInst(Opcode::BitwiseAnd32,
                                              {Value{&phi},Value{~u32{0}}}); break;
                    case 8: body.AppendNewInst(Opcode::IAdd32,
                                              {Value{0U},Value{&phi}}); break;
                    case 9: body.AppendNewInst(Opcode::IMul32,
                                              {Value{&phi},Value{1U}}); break;
                    default: body.AppendNewInst(Opcode::ShiftLeftLogical32,
                                                {Value{&phi},Value{0U}}); break;
                    }
                    handle = Value{&body.back()};
                } else if (mode >= 11 && mode <= 15) {
                    // Near-identity but value-changing backedges must never
                    // silently inherit the initial CBUF descriptor.
                    switch (mode) {
                    case 11: body.AppendNewInst(Opcode::BitwiseAnd32,
                                               {Value{&phi},Value{0xfffffffeU}}); break;
                    case 12: body.AppendNewInst(Opcode::ShiftLeftLogical32,
                                               {Value{&phi},Value{1U}}); break;
                    case 13: body.AppendNewInst(Opcode::IMul32,
                                               {Value{&phi},Value{2U}}); break;
                    case 14: body.AppendNewInst(Opcode::BitwiseXor32,
                                               {Value{&phi},Value{1U}}); break;
                    default: body.AppendNewInst(Opcode::IAdd32,
                                                {Value{&phi},Value{1U}}); break;
                    }
                    handle = Value{&body.back()};
                } else if (mode >= 16 && mode <= 18) {
                    // Exact one-sided subtraction and zero right-shifts
                    // preserve every bit of the dynamically loaded handle.
                    switch (mode) {
                    case 16: body.AppendNewInst(Opcode::ISub32,
                                               {Value{&phi},Value{0U}}); break;
                    case 17: body.AppendNewInst(Opcode::ShiftRightLogical32,
                                               {Value{&phi},Value{0U}}); break;
                    default: body.AppendNewInst(Opcode::ShiftRightArithmetic32,
                                                {Value{&phi},Value{0U}}); break;
                    }
                    handle = Value{&body.back()};
                } else if (mode >= 19) {
                    // The same instructions with rhs=1 are NOT identities.
                    switch (mode) {
                    case 19: body.AppendNewInst(Opcode::ISub32,
                                               {Value{&phi},Value{1U}}); break;
                    case 20: body.AppendNewInst(Opcode::ShiftRightLogical32,
                                               {Value{&phi},Value{1U}}); break;
                    default: body.AppendNewInst(Opcode::ShiftRightArithmetic32,
                                                {Value{&phi},Value{1U}}); break;
                    }
                    handle = Value{&body.back()};
                } else {
                    // Direct loop self-edge is also invariant.
                    handle = Value{&phi};
                }
                phi.AddPhiOperand(&body,handle);
            } else {
                const u32 depth = mode == 1 ? 140U : 12U;
                for (u32 i = 0; i < depth; ++i) {
                    body.AppendNewInst(Opcode::BitwiseOr32,{handle,Value{1U}});
                    handle = Value{&body.back()};
                }
            }
            body.AppendNewInst(Opcode::CompositeConstructF32x2,{Value{0.5f},Value{0.5f}});
            const Value coords{&body.back()};
            body.AppendNewInst(Opcode::BindlessImageSampleImplicitLod,
                               {handle,coords,Value{},Value{}});
            IR::TextureInstInfo flags{};
            flags.type.Assign(TextureType::Color2D);
            body.back().SetFlags(flags);
            bool rejected{};
            try { Optimization::TexturePass(env,program,host); }
            catch (const std::exception& ex) {
                const auto message = std::string(ex.what());
                rejected = (mode == 1
                    ? message.find("Bindless handle tracking depth") != std::string::npos
                    : message.find("Cyclic bindless handle expression") != std::string::npos) ||
                    DrawTimeUnknownRejection(ex);
            }
            Require(env.track_depth == 0, "handle tracking scope leaked");
            for (const auto& entry : env.track_cache)
                Require(entry.second.has_value(), "active tracking marker leaked");
            if (mode < 2 || (mode >= 11 && mode <= 15) || mode >= 19) {
                Require((rejected && program.info.texture_descriptors.empty()) ||
                        (mode == 1 && !rejected && DrawTimeHandleProgram(program.info)),
                        "value-changing recursive handle was not rejected before reflection");
            } else {
                Require(!rejected && program.info.texture_descriptors.size() == 1 &&
                        program.info.texture_descriptors[0].cbuf_offset == 64 &&
                        program.info.texture_descriptors[0].literal_bits == (mode == 2 ? 1U : 0U),
                        "valid acyclic or neutral-loop handle failed after rejection");
            }
        }
    }
    std::puts("REAL_BOUNDED_HANDLE_TRACKING_PASS NS1_NS2=1");
}

// Source-backed regression for the cyclic-tracker exception contract.
// A loop-carried handle may be impossible to reflect, yet (handle & 0)
// is mathematically zero. Nonzero masks must continue to fail closed.
static void VerifyCyclicZeroMaskHandleRecovery() {
    using namespace Shader;
    using IR::Opcode;
    using IR::Value;
    for (bool native : {false, true}) {
        for (u32 mask : {0U, 0xffU, ~u32{0}}) {
            ObjectPool<IR::Inst> pool{96};
            IR::Block entry{pool}, loop{pool};
            IR::Program program{};
            program.stage = Stage::Fragment;
            program.blocks.push_back(&entry);
            program.blocks.push_back(&loop);
            program.post_order_blocks.push_back(&loop);
            program.post_order_blocks.push_back(&entry);
            entry.AddBranch(&loop);
            entry.AppendNewInst(Opcode::GetCbufU32, {Value{0U}, Value{64U}});
            const Value seed{&entry.back()};
            loop.AddBranch(&loop);
            loop.AppendNewInst(Opcode::Phi, {});
            auto& phi = loop.back();
            phi.SetFlags(IR::Type::U32);
            phi.AddPhiOperand(&entry, seed);
            loop.AppendNewInst(Opcode::BitwiseOr32, {Value{&phi}, Value{1U}});
            const Value backedge{&loop.back()};
            phi.AddPhiOperand(&loop, backedge);
            loop.AppendNewInst(Opcode::BitwiseAnd32, {backedge, Value{mask}});
            const Value handle{&loop.back()};
            loop.AppendNewInst(Opcode::CompositeConstructF32x2,
                               {Value{0.5f}, Value{0.5f}});
            const Value coords{&loop.back()};
            loop.AppendNewInst(Opcode::BindlessImageSampleImplicitLod,
                               {handle, coords, Value{}, Value{}});
            auto* sample = &loop.back();
            IR::TextureInstInfo flags{};
            flags.type.Assign(TextureType::Color2D);
            sample->SetFlags(flags);
            SyntheticSource env{Stage::Fragment, native};
            env.texture_type = TextureType::Color2D;
            HostTranslateInfo host{};
            host.max_per_stage_descriptor_sampled_images = 32;
            host.max_descriptor_set_sampled_images = 32;
            host.max_per_stage_descriptor_samplers = 32;
            host.max_descriptor_set_samplers = 32;
            host.max_per_stage_resources = 32;
            bool rejected{};
            try {
                Optimization::TexturePass(env, program, host);
            } catch (const std::exception& e) {
                rejected = std::string(e.what()).find(
                    "Cyclic bindless handle expression is not implemented") != std::string::npos;
            }
            Require(env.track_depth == 0, "cyclic AND tracking scope leaked");
            for (const auto& entry : env.track_cache) {
                Require(entry.second.has_value(),
                        "cyclic AND tracking left an active cache marker");
            }
            if (mask == 0) {
                Require(!rejected && program.info.texture_descriptors.size() == 1,
                        "zero-masked cyclic handle was still rejected by TexturePass");
                const auto& d = program.info.texture_descriptors[0];
                Require(d.cbuf_index == IMMEDIATE_HANDLE_CBUF_INDEX &&
                        d.cbuf_offset == 0 && d.count == 1 &&
                        sample->Arg(0).IsEmpty(),
                        "zero-masked cycle did not reflect the exact zero TIC");
            } else {
                Require(rejected && program.info.texture_descriptors.empty(),
                        "nonzero-masked cyclic handle escaped fail-closed tracking");
            }
        }
    }
    std::puts("REAL_CYCLIC_ZERO_MASK_HANDLE_PASS NS1_NS2=1 zero_recovered=2 nonzero_refused=4");
}

// Real Maxwell IR witness for self-subtraction before texture-handle tracing.
// A changing loop-carried Phi is NOT an invariant descriptor, but Phi - Phi
// is zero on every iteration. Never read a current CBUF snapshot to prove it.
static void VerifyCyclicSelfSubtractionHandles() {
    using namespace Shader;
    using IR::Opcode;
    using IR::Value;
    for (bool native : {false, true}) {
        for (bool identical : {true, false}) {
            ObjectPool<IR::Inst> pool{96};
            IR::Block entry{pool}, loop{pool};
            IR::Program program{};
            program.stage = Stage::Fragment;
            program.blocks.push_back(&entry);
            program.blocks.push_back(&loop);
            program.post_order_blocks.push_back(&loop);
            program.post_order_blocks.push_back(&entry);
            entry.AddBranch(&loop);
            entry.AppendNewInst(Opcode::GetCbufU32, {Value{0U}, Value{64U}});
            const Value seed{&entry.back()};
            loop.AddBranch(&loop);
            loop.AppendNewInst(Opcode::Phi, {});
            auto& phi = loop.back();
            phi.SetFlags(IR::Type::U32);
            phi.AddPhiOperand(&entry, seed);
            loop.AppendNewInst(Opcode::BitwiseOr32, {Value{&phi}, Value{1U}});
            const Value changing{&loop.back()};
            phi.AddPhiOperand(&loop, changing);
            loop.AppendNewInst(Opcode::ISub32, {Value{&phi},
                                                identical ? Value{&phi} : changing});
            const Value handle{&loop.back()};
            loop.AppendNewInst(Opcode::CompositeConstructF32x2,
                               {Value{0.5f}, Value{0.5f}});
            const Value coords{&loop.back()};
            loop.AppendNewInst(Opcode::BindlessImageSampleImplicitLod,
                               {handle, coords, Value{}, Value{}});
            auto* sample = &loop.back();
            IR::TextureInstInfo flags{};
            flags.type.Assign(TextureType::Color2D);
            sample->SetFlags(flags);
            SyntheticSource env{Stage::Fragment, native};
            env.texture_type = TextureType::Color2D;
            HostTranslateInfo host{};
            host.max_per_stage_descriptor_sampled_images = 32;
            host.max_descriptor_set_sampled_images = 32;
            host.max_per_stage_descriptor_samplers = 32;
            host.max_descriptor_set_samplers = 32;
            host.max_per_stage_resources = 32;
            Optimization::ConstantPropagationPass(env, program);
            const auto folded = handle.Resolve();
            if (identical) {
                Require(folded.IsImmediate() && folded.U32() == 0,
                        "dynamic Phi self-subtraction was not folded to zero");
            } else {
                Require(!folded.IsImmediate(),
                        "non-identical Phi subtraction was falsely folded");
            }
            bool rejected{};
            try {
                Optimization::TexturePass(env, program, host);
            } catch (const std::exception& e) {
                rejected = std::string(e.what()).find(
                    "Cyclic bindless handle expression is not implemented") != std::string::npos;
            }
            Require(env.track_depth == 0, "cyclic subtraction tracking scope leaked");
            for (const auto& entry : env.track_cache) {
                Require(entry.second.has_value(),
                        "cyclic subtraction left an active reflection marker");
            }
            if (identical) {
                Require(!rejected && program.info.texture_descriptors.size() == 1,
                        "self-subtracted cyclic handle did not materialize");
                const auto& desc = program.info.texture_descriptors[0];
                Require(desc.cbuf_index == IMMEDIATE_HANDLE_CBUF_INDEX &&
                        desc.cbuf_offset == 0 && desc.count == 1 &&
                        sample->Arg(0).IsEmpty(),
                        "self-subtraction did not retain literal zero TIC");
            } else {
                Require(rejected && program.info.texture_descriptors.empty(),
                        "changing Phi subtraction escaped strict descriptor proof");
            }
        }
    }
    std::puts("REAL_CYCLIC_SELF_SUBTRACTION_PASS NS1_NS2=1 zero_recovered=2 nonzero_refused=2");
}

// A syntactically constrained initial handle is a fixed point of a matching
// AND/OR update across a Phi loop. Do not select the initial CBUF when a
// backedge can change bits: that would silently misbind later iterations.
static void VerifyIdempotentMaskedHandleLoops() {
    using namespace Shader;
    using IR::Opcode;
    using IR::Value;
    struct Case { Opcode opcode; u32 seed_mask, back_mask; bool invariant; };
    const std::array cases{
        Case{Opcode::BitwiseAnd32, 0xf0U, 0xf0U, true},
        Case{Opcode::BitwiseAnd32, 0x30U, 0xf0U, true},
        Case{Opcode::BitwiseAnd32, 0xffU, 0xf0U, false},
        Case{Opcode::BitwiseOr32,  0x10U, 0x10U, true},
        Case{Opcode::BitwiseOr32,  0x30U, 0x10U, true},
        Case{Opcode::BitwiseOr32,  0x08U, 0x10U, false},
    };
    for (bool native : {false,true}) {
        for (const auto& test : cases) {
            ObjectPool<IR::Inst> pool{96};
            IR::Block entry{pool}, body{pool};
            IR::Program program{};
            program.stage=Stage::Fragment;
            program.blocks.push_back(&entry);
            program.blocks.push_back(&body);
            program.post_order_blocks.push_back(&body);
            program.post_order_blocks.push_back(&entry);
            entry.AddBranch(&body);
            entry.AppendNewInst(Opcode::GetCbufU32,{Value{0U},Value{64U}});
            const Value raw{&entry.back()};
            entry.AppendNewInst(test.opcode,{raw,Value{test.seed_mask}});
            const Value seed{&entry.back()};
            body.AddBranch(&body);
            body.AppendNewInst(Opcode::Phi,{});
            auto& phi=body.back();
            phi.SetFlags(IR::Type::U32);
            phi.AddPhiOperand(&entry,seed);
            body.AppendNewInst(test.opcode,{Value{&phi},Value{test.back_mask}});
            phi.AddPhiOperand(&body,Value{&body.back()});
            body.AppendNewInst(Opcode::CompositeConstructF32x2,
                               {Value{0.5f},Value{0.5f}});
            const Value coords{&body.back()};
            body.AppendNewInst(Opcode::BindlessImageSampleImplicitLod,
                               {Value{&phi},coords,Value{},Value{}});
            auto* sample=&body.back();
            IR::TextureInstInfo flags{};
            flags.type.Assign(TextureType::Color2D);
            sample->SetFlags(flags);
            SyntheticSource env{Stage::Fragment,native};
            env.texture_type=TextureType::Color2D;
            HostTranslateInfo host{};
            host.max_per_stage_descriptor_sampled_images=32;
            host.max_descriptor_set_sampled_images=32;
            host.max_per_stage_descriptor_samplers=32;
            host.max_descriptor_set_samplers=32;
            host.max_per_stage_resources=32;
            bool rejected{};
            try { Optimization::TexturePass(env,program,host); }
            catch(const std::exception& e) {
                rejected=std::string(e.what()).find(
                    "Cyclic bindless handle expression")!=std::string::npos;
            }
            Require(env.track_depth==0,"idempotent Phi tracking scope leaked");
            for (const auto& key : env.track_cache)
                Require(key.second.has_value(),"idempotent Phi active marker leaked");
            if(test.invariant) {
                Require(!rejected && program.info.texture_descriptors.size()==1 &&
                        sample->Arg(0).IsEmpty(),
                        "provable masked Phi fixed point was not reflected");
                const auto& d=program.info.texture_descriptors[0];
                Require(d.cbuf_index==0 && d.cbuf_offset==64 && d.count==1 &&
                        d.primary_mask == (test.opcode==Opcode::BitwiseAnd32
                                           ? test.seed_mask : ~u32{0}) &&
                        d.literal_bits == (test.opcode==Opcode::BitwiseOr32
                                           ? test.seed_mask : 0U),
                        "idempotent Phi lost initial CBUF mask or forced-one bits");
            } else {
                Require(rejected && program.info.texture_descriptors.empty(),
                        "value-changing masked Phi incorrectly inherited the initial handle");
            }
        }
    }
    std::puts("REAL_IDEMPOTENT_MASKED_PHI_PASS NS1_NS2=1 invariant=8 reject=4");
}

static void VerifyVectorAndLiteralTextureHandles() {
    using namespace Shader;
    using IR::Opcode;
    using IR::Value;
    for (bool native : {false, true}) {
        for (u32 mode : {0U, 1U, 2U, 3U, 4U, 5U}) {
            ObjectPool<IR::Inst> pool{96};
            IR::Block block{pool};
            IR::Program program{};
            program.stage = Stage::Fragment;
            program.blocks.push_back(&block);
            program.post_order_blocks.push_back(&block);
            SyntheticSource env{Stage::Fragment, native};
            env.texture_type = TextureType::Color2D;
            env.distinguish_texture_handles = true;
            HostTranslateInfo host{};
            host.max_per_stage_descriptor_sampled_images = 32;
            host.max_descriptor_set_sampled_images = 32;
            host.max_per_stage_descriptor_samplers = 32;
            host.max_descriptor_set_samplers = 32;
            host.max_per_stage_resources = 32;
            const auto emit = [&](Opcode op, std::initializer_list<Value> args) {
                block.AppendNewInst(op, args);
                return Value{&block.back()};
            };
            const auto a = emit(Opcode::GetCbufU32, {Value{0U}, Value{16U}});
            const auto b = emit(Opcode::GetCbufU32, {Value{1U}, Value{32U}});
            const auto c = emit(Opcode::GetCbufU32, {Value{2U}, Value{48U}});
            const auto d = emit(Opcode::GetCbufU32, {Value{3U}, Value{64U}});
            Value selected{};
            u32 bank{}, offset{};
            switch (mode) {
            case 0:
                selected = emit(Opcode::CompositeExtractU32x2, {
                    emit(Opcode::CompositeConstructU32x2, {a, b}), Value{0U}});
                bank = 0; offset = 16;
                break;
            case 1:
                selected = emit(Opcode::CompositeExtractU32x3, {
                    emit(Opcode::CompositeConstructU32x3, {a, b, c}), Value{1U}});
                bank = 1; offset = 32;
                break;
            case 2:
                selected = emit(Opcode::CompositeExtractU32x4, {
                    emit(Opcode::CompositeInsertU32x4, {
                        emit(Opcode::CompositeConstructU32x4, {a, b, c, d}), a, Value{2U}}),
                    Value{2U}});
                bank = 0; offset = 16;
                break;
            case 3:
                selected = emit(Opcode::CompositeExtractU32x4, {
                    emit(Opcode::CompositeInsertU32x4, {
                        emit(Opcode::CompositeConstructU32x4, {a, b, c, d}), a, Value{2U}}),
                    Value{3U}});
                bank = 3; offset = 64;
                break;
            case 4:
                selected = emit(Opcode::SelectU32, {Value{false}, a, c});
                bank = 2; offset = 48;
                break;
            default:
                selected = emit(Opcode::CompositeExtractU32x2, {
                    emit(Opcode::CompositeConstructU32x2, {a, Value{7U}}), Value{1U}});
                env.reject_cbuf_reads = true;
                break;
            }
            const auto literal_or = emit(Opcode::BitwiseOr32, {selected, Value{0x1003U}});
            const auto masked = emit(Opcode::BitwiseAnd32, {literal_or, Value{0xffU}});
            const auto shifted = emit(Opcode::ShiftLeftLogical32, {masked, Value{1U}});
            const auto handle = emit(Opcode::BitwiseOr32, {shifted, Value{0x80000000U}});
            const auto coords = emit(Opcode::CompositeConstructF32x2, {Value{0.5f}, Value{0.5f}});
            const auto mark = [&](TextureType type) {
                IR::TextureInstInfo flags{};
                flags.type.Assign(type);
                block.back().SetFlags(flags);
                return &block.back();
            };
            block.AppendNewInst(Opcode::BindlessImageSampleImplicitLod,
                                {handle, coords, Value{}, Value{}});
            auto* sample = mark(TextureType::Color2D);
            const auto icoords = emit(Opcode::CompositeConstructU32x2, {Value{1U}, Value{2U}});
            block.AppendNewInst(Opcode::BindlessImageRead, {handle, icoords});
            auto* image = mark(TextureType::Color2D);
            block.AppendNewInst(Opcode::BindlessImageRead, {handle, Value{1U}});
            auto* image_buffer = mark(TextureType::Buffer);
            Optimization::TexturePass(env, program, host);
            const u32 expected = (((((mode == 5 ? 7U : offset) | 0x1003U) & 0xffU) << 1)
                                  | 0x80000000U);
            const auto check = [&](const auto& descriptors, const IR::Inst* inst) {
                const auto idx = inst->Flags<IR::TextureInstInfo>().descriptor_index.Value();
                if (descriptors.size() != 1 || idx != 0 || !inst->Arg(0).IsEmpty()) return false;
                const auto& desc = descriptors[idx];
                if (mode == 5)
                    return desc.cbuf_index == IMMEDIATE_HANDLE_CBUF_INDEX &&
                           desc.cbuf_offset == expected && desc.literal_bits == 0;
                return desc.cbuf_index == bank && desc.cbuf_offset == offset &&
                       desc.literal_bits == 0x80000006U &&
                       (TransformTextureHandleWord(offset, desc.primary_mask, desc.shift_left) |
                        desc.literal_bits) == expected;
            };
            Require(check(program.info.texture_descriptors, sample) &&
                    check(program.info.image_descriptors, image) &&
                    check(program.info.image_buffer_descriptors, image_buffer),
                    "vector lane or literal OR bits lost in real TexturePass");
        }
    }
    std::puts("REAL_VECTOR_LITERAL_TEXTURE_HANDLE_PASS NS1_NS2=1 vector_lanes=6");
}

// Exercise the real SPIR-V emitter on a runtime floating-point input.
// Both the normal Vulkan profile and the historical clamp-workaround profile
// must use numeric min/max (single NaN selects the numeric operand).
static void VerifyNumericFloatClamp() {
    using namespace Shader;
    using IR::Opcode;
    using IR::Value;
    for (bool workaround : {false, true}) {
        ObjectPool<IR::Inst> pool{32};
        IR::Block block{pool};
        IR::Program program{};
        program.stage = Stage::Compute;
        program.workgroup_size = {1, 1, 1};
        program.blocks.push_back(&block);
        program.post_order_blocks.push_back(&block);
        auto& node = program.syntax_list.emplace_back();
        node.type = IR::AbstractSyntaxNode::Type::Block;
        node.data.block = &block;
        program.syntax_list.emplace_back().type = IR::AbstractSyntaxNode::Type::Return;
        program.info.storage_buffers_descriptors.push_back({0, 0, 1, true});
        program.info.used_storage_buffer_types = IR::Type::U32;
        block.AppendNewInst(Opcode::LoadStorage32, {Value{0U}, Value{0U}});
        block.AppendNewInst(Opcode::BitCastF32U32, {Value{&block.back()}});
        const Value input{&block.back()};
        block.AppendNewInst(Opcode::FPSaturate32, {input});
        block.AppendNewInst(Opcode::BitCastU32F32, {Value{&block.back()}});
        block.AppendNewInst(Opcode::WriteStorage32, {Value{0U}, Value{4U}, Value{&block.back()}});
        block.AppendNewInst(Opcode::FPClamp32, {input, Value{-0.5f}, Value{0.5f}});
        block.AppendNewInst(Opcode::BitCastU32F32, {Value{&block.back()}});
        block.AppendNewInst(Opcode::WriteStorage32, {Value{0U}, Value{8U}, Value{&block.back()}});
        Profile profile{};
        profile.supported_spirv = 0x00010500;
        profile.unified_descriptor_binding = true;
        profile.support_descriptor_aliasing = true;
        profile.has_broken_spirv_clamp = workaround;
        Backend::Bindings bindings{};
        const auto words = Backend::SPIRV::EmitSPIRV(profile, RuntimeInfo{}, program, bindings);
        Require(words.size() > 5 && words[0] == 0x07230203U, "numeric clamp SPIR-V missing");
        u32 nmin{}, nmax{}, fclamp{};
        for (size_t i = 5; i < words.size();) {
            const u32 n = words[i] >> 16;
            Require(n && n <= words.size() - i, "malformed numeric clamp SPIR-V");
            if ((words[i] & 0xffffU) == static_cast<u32>(spv::Op::OpExtInst)) {
                Require(n >= 5, "invalid extended instruction");
                // GLSL.std.450 FClamp=43, NMin=79, NMax=80.
                fclamp += words[i+4] == 43;
                nmin += words[i+4] == 79;
                nmax += words[i+4] == 80;
            }
            i += n;
        }
        Require(nmin == 2 && nmax == 2 && fclamp == 0,
                "saturation or clamp emitted undefined-NaN semantics");
    }
    std::puts("REAL_NUMERIC_FLOAT_CLAMP_PASS");
}

// Exercise the real native-only MUFU decoder and the active SPIR-V emitter.
static void VerifyNativeTanh() {
    using namespace Shader;
    using IR::Opcode;
    using IR::Value;
    const u64 word = 0x5080000000000000ULL | (7ULL << 16) | (9ULL << 20) |
                     (2ULL << 8) | 4ULL;
    for (bool native : {false,true}) {
        ObjectPool<IR::Inst> pool{32};
        IR::Block block{pool};
        SyntheticSource env{Stage::Compute,native};
        Maxwell::TranslatorVisitor translator{env,block};
        bool rejected{};
        try { translator.MUFU(word); } catch (const std::exception&) { rejected = true; }
        Require(rejected != native, "MUFU.TANH native admission differs from reference");
        u32 tanh{};
        for (auto& inst : block.Instructions()) tanh += inst.GetOpcode() == Opcode::FPTanh;
        Require(tanh == unsigned(native), "MUFU.TANH did not reach its real IR opcode");
    }
    ObjectPool<IR::Inst> pool{32};
    IR::Block block{pool};
    IR::Program program{};
    program.stage = Stage::Compute;
    program.workgroup_size = {1,1,1};
    program.blocks.push_back(&block);
    program.post_order_blocks.push_back(&block);
    auto& node = program.syntax_list.emplace_back();
    node.type = IR::AbstractSyntaxNode::Type::Block;
    node.data.block = &block;
    program.syntax_list.emplace_back().type = IR::AbstractSyntaxNode::Type::Return;
    program.info.storage_buffers_descriptors.push_back({0,0,1,true});
    program.info.used_storage_buffer_types = IR::Type::U32;
    block.AppendNewInst(Opcode::LoadStorage32, {Value{0U},Value{0U}});
    block.AppendNewInst(Opcode::BitCastF32U32, {Value{&block.back()}});
    block.AppendNewInst(Opcode::FPTanh, {Value{&block.back()}});
    block.AppendNewInst(Opcode::BitCastU32F32, {Value{&block.back()}});
    block.AppendNewInst(Opcode::WriteStorage32, {Value{0U},Value{4U},Value{&block.back()}});
    Profile profile{};
    profile.supported_spirv = 0x00010500;
    profile.unified_descriptor_binding = true;
    profile.support_descriptor_aliasing = true;
    Backend::Bindings bindings{};
    const auto words = Backend::SPIRV::EmitSPIRV(profile,RuntimeInfo{},program,bindings);
    Require(words.size()>5 && words[0]==0x07230203U, "native TANH SPIR-V missing");
    u32 divisions{},selects{},sign_ors{},exp2{};
    for (size_t i=5;i<words.size();) {
        const u32 n=words[i]>>16;
        Require(n && n<=words.size()-i,"malformed TANH SPIR-V");
        const auto op=static_cast<spv::Op>(words[i]&0xffffU);
        divisions+=op==spv::Op::OpFDiv;
        selects+=op==spv::Op::OpSelect;
        sign_ors+=op==spv::Op::OpBitwiseOr;
        if(op==spv::Op::OpExtInst && n>=5) exp2+=words[i+4]==29;
        i+=n;
    }
    Require(divisions==1 && selects>=2 && sign_ors>=1 && exp2==1,
            "TANH lost stable magnitude, tiny-input or sign handling");
    std::puts("REAL_NATIVE_TANH_PASS");
}

// Exercise the real reviewed Ampere lowerer and Maxwell LDG decoder,
// then the storage conversion, reflection and SPIR-V barrier/SSBO owners.
// A value loaded through a tracked pointer is not that pointer's low word.
// An unresolved second access must reject the whole shader instead of
// publishing a partial SSBO reflection or a guest global-memory fallback.
static void VerifyGlobalPointerLoadBoundary() {
    using namespace Shader;
    using IR::Opcode;
    for (bool native : {false,true}) {
        for (bool addend : {false,true}) {
            ObjectPool<IR::Inst> pool{64};
            IR::Block block{pool};
            IR::Program program{};
            program.stage=Stage::Compute;
            program.blocks.push_back(&block);
            program.post_order_blocks.push_back(&block);
            SyntheticSource env{Stage::Compute,native};
            IR::IREmitter ir{block};
            const auto lo=ir.GetCbuf(ir.Imm32(0),ir.Imm32(0x100));
            const auto hi=ir.GetCbuf(ir.Imm32(0),ir.Imm32(0x104));
            const auto ptr=ir.PackUint2x32(ir.CompositeConstruct(lo,hi));
            const auto loaded=ir.LoadGlobal32(ptr,false);
            const IR::U32 next_lo=addend ? IR::U32{ir.IAdd(loaded,ir.Imm32(4))} : loaded;
            const auto next=ir.PackUint2x32(ir.CompositeConstruct(next_lo,ir.Imm32(0)));
            ir.WriteGlobal32(next,ir.Imm32(7));
            HostTranslateInfo host{};
            host.min_ssbo_alignment=64;
            bool rejected{};
            try {
                Optimization::GlobalMemoryToStorageBufferPass(program,host);
            } catch (const std::exception& e) {
                rejected=std::string(e.what()).find("Storage buffer failed to track")!=
                         std::string::npos;
            }
            Require(rejected && program.info.storage_buffers_descriptors.empty(),
                    "unresolved indirect global access used a partial SSBO or global fallback");
        }
    }
    std::puts("REAL_GLOBAL_POINTER_LOAD_BOUNDARY_PASS NS1_NS2=1");
}

static void VerifyNativeCoherentLoads() {
    using namespace Shader;
    using IR::Opcode;
    struct Case { u32 control; u32 address; bool coherent; };
    for (const auto& test : std::array<Case,3>{{
            {0x081e8900U,255U,false}, {0x081ee900U,255U,true},
            {0x0c1ebd00U,2U,true}}}) {
        std::vector<u8> code;
        Emit(code,(7U<<12)|0x981U|(4U<<16)|(test.address<<24),2U,test.control,0x000fe200U);
        Emit(code,(7U<<12)|0x94dU,0,7U<<23,0x000fea00U);
        const auto lowered = LowerReviewedToMaxwell(code);
        Require(lowered.Ready(), "reviewed scoped LDG failed to lower");
        u32 loads{};
        for (u64 word : lowered.maxwell_instructions) {
            if ((word >> 52) != 0xeedU) continue;
            ++loads;
            Require(((word >> 46) & 3U) == unsigned(test.coherent),
                    "Ampere load lost its cache/coherence mode");
            for (bool native : {false,true}) {
                ObjectPool<IR::Inst> pool{32};
                IR::Block block{pool};
                SyntheticSource env{Stage::Compute,native};
                Maxwell::TranslatorVisitor translator{env,block};
                translator.LDG(word);
                u32 decoded{};
                for (auto& inst : block.Instructions()) {
                    if (inst.GetOpcode() != Opcode::LoadGlobal32 &&
                        inst.GetOpcode() != Opcode::LoadGlobal128) continue;
                    ++decoded;
                    Require((inst.Flags<u32>() & 1U) == unsigned(native && test.coherent),
                            "Maxwell LDG decoder lost the native-only flag");
                }
                Require(decoded == 1, "LDG decoder did not emit one global load");
            }
        }
        Require(loads == 1, "reviewed lowering did not emit one LDG");
    }
    // Exercise the real reflection merge with flattened arrays and a small
    // hardware budget. Equal byte offsets in different CBUFs stay distinct.
    {
        Info base{}, incoming{};
        base.storage_buffers_descriptors.push_back({0, 0x100, 2, false});
        incoming.storage_buffers_descriptors.push_back({0, 0x100, 2, true});
        incoming.storage_buffers_descriptors.push_back({1, 0x100, 2, false});
        incoming.requires_coherent_global_memory = true;
        const auto mapping = Optimization::JoinStorageInfo(base, incoming, 4);
        Require(mapping == std::vector<u32>{0, 1, 2, 3} &&
                    base.storage_buffers_descriptors.size() == 2 &&
                    base.storage_buffers_descriptors[0].is_written &&
                    base.storage_buffers_descriptors[1].cbuf_index == 1 &&
                    base.requires_coherent_global_memory,
                "dual vertex SSBO deduplication or flattened binding map is incorrect");
        Info rejected{};
        rejected.storage_buffers_descriptors.push_back({0, 0x100, 2, false});
        const auto reject = [&](Info& rhs, u32 limit) {
            bool refused = false;
            try {
                (void)Optimization::JoinStorageInfo(rejected, rhs, limit);
            } catch (const std::exception&) {
                refused = true;
            }
            Require(refused && rejected.storage_buffers_descriptors.size() == 1 &&
                        !rejected.storage_buffers_descriptors[0].is_written &&
                        !rejected.requires_coherent_global_memory,
                    "over-budget vertex merge published partial reflection");
        };
        reject(incoming, 3); // each half fits alone, but their union does not
        reject(incoming, 1); // existing half already exceeds the limit
        Info invalid{};
        invalid.storage_buffers_descriptors.push_back({0, 0x200, 0, false});
        reject(invalid, 4); // zero-length descriptor
    }
    for (bool coherent : {false,true}) {
        ObjectPool<IR::Inst> pool{64};
        IR::Block block{pool};
        IR::Program program{};
        program.stage = Stage::Compute;
        program.workgroup_size = {1,1,1};
        program.blocks.push_back(&block);
        program.post_order_blocks.push_back(&block);
        auto& node = program.syntax_list.emplace_back();
        node.type = IR::AbstractSyntaxNode::Type::Block;
        node.data.block = &block;
        program.syntax_list.emplace_back().type = IR::AbstractSyntaxNode::Type::Return;
        IR::IREmitter ir{block};
        const auto lo = ir.GetCbuf(ir.Imm32(0),ir.Imm32(0x100));
        const auto hi = ir.GetCbuf(ir.Imm32(0),ir.Imm32(0x104));
        const auto ptr = ir.PackUint2x32(ir.CompositeConstruct(lo,hi));
        const auto load = ir.LoadGlobal32(ptr,coherent);
        ir.Barrier();
        ir.WriteGlobal32(ir.IAdd(ptr,ir.Imm64(u64{4})),load);
        HostTranslateInfo host{};
        host.min_ssbo_alignment = 64;
        Optimization::GlobalMemoryToStorageBufferPass(program,host);
        Optimization::IdentityRemovalPass(program);
        Optimization::DeadCodeEliminationPass(program);
        u32 rewritten{};
        for (auto& inst : block.Instructions()) {
            if (inst.GetOpcode() == Opcode::LoadStorage32) {
                ++rewritten;
                Require((inst.Flags<u32>() & 1U) == unsigned(coherent),
                        "SSBO conversion discarded load coherence");
            }
        }
        Require(rewritten == 1 && program.info.storage_buffers_descriptors.size() == 1,
                "test did not exercise tracked global-to-storage conversion");
        SyntheticSource env{Stage::Compute};
        Optimization::CollectShaderInfoPass(env,program);
        Require(program.info.requires_coherent_global_memory == coherent,
                "shader reflection discarded load coherence");
        Info merged{};
        const auto map = Optimization::JoinStorageInfo(
            merged, program.info, host.StorageBufferLimit(static_cast<u32>(Info::MAX_SSBOS)));
        Require(map.size() == 1 && merged.requires_coherent_global_memory == coherent,
                "merged shader reflection discarded load coherence");
        Profile profile{};
        profile.supported_spirv = 0x00010500;
        profile.unified_descriptor_binding = true;
        profile.support_descriptor_aliasing = true;
        Backend::Bindings bindings{};
        const auto words = Backend::SPIRV::EmitSPIRV(profile,RuntimeInfo{},program,bindings);
        Require(words.size() > 5 && words[0] == 0x07230203U, "coherent LDG module missing");
        bool decorated{};
        u32 semantics_id{};
        std::vector<std::pair<u32,u32>> constants;
        for (size_t i=5;i<words.size();) {
            const u32 n=words[i]>>16;
            Require(n && n<=words.size()-i,"malformed coherent LDG module");
            const auto op=static_cast<spv::Op>(words[i]&0xffffU);
            if (op==spv::Op::OpMemberDecorate && n>=4)
                decorated |= words[i+3]==static_cast<u32>(spv::DecorationCoherent);
            if (op==spv::Op::OpConstant && n==4)
                constants.emplace_back(words[i+2],words[i+3]);
            if (op==spv::Op::OpControlBarrier && n==4)
                semantics_id=words[i+3];
            i+=n;
        }
        const auto semantic=std::find_if(constants.begin(),constants.end(),
            [semantics_id](const auto& c){return c.first==semantics_id;});
        Require(semantics_id!=0 && semantic!=constants.end(),"control barrier semantics missing");
        const auto uniform=static_cast<u32>(spv::MemorySemanticsUniformMemoryMask);
        Require(decorated==coherent && bool(semantic->second & uniform)==coherent,
                "SPIR-V SSBO/barrier coherence differs from guest load");
    }
    // Untracked addresses also retain the flag for the existing global helper.
    ObjectPool<IR::Inst> pool{8};
    IR::Block block{pool};
    IR::Program program{};
    program.stage=Stage::Compute;
    program.post_order_blocks.push_back(&block);
    IR::IREmitter ir{block};
    static_cast<void>(ir.LoadGlobal32(ir.Imm64(u64{0x1000}),true));
    SyntheticSource env{Stage::Compute};
    Optimization::CollectShaderInfoPass(env,program);
    Require(program.info.requires_coherent_global_memory && program.info.uses_global_memory,
            "untracked global load lost coherence");
    std::puts("REAL_NATIVE_LDG_COHERENCE_PASS");
}

void VerifyNativeLocalLayout() {
    using namespace Shader;
    // Real LDL translator, not an arithmetic model. QMD3 high memory
    // precedes the low region; ordinary Maxwell keeps its linear layout.
    struct Case { bool native; u32 high, address, expected; };
    for (const Case c : {Case{true,32,0xffffe0,0}, Case{true,32,0,8},
                         Case{true,32,0xfffffc,7}, Case{false,32,0,0}}) {
        ObjectPool<IR::Inst> pool{32};
        IR::Block block{pool};
        SyntheticSource env{Stage::Compute,c.native};
        env.local_size=96;
        env.local_high_size=c.high;
        Maxwell::TranslatorVisitor translator{env,block};
        translator.LDL((4ULL<<48)|(u64{c.address}<<20)|(255ULL<<8)|4ULL);
        u32 loads{};
        for (auto& inst : block.Instructions()) {
            if (inst.GetOpcode()!=IR::Opcode::LoadLocal) continue;
            ++loads;
            Require(inst.Arg(0).IsImmediate() && inst.Arg(0).U32()==c.expected,
                    "local high/low address did not reach actual LDL IR");
        }
        Require(loads==1,"native local read was not emitted");
    }
    for (bool store : {false,true}) {
        ObjectPool<IR::Inst> pool{128};
        IR::Block block{pool};
        SyntheticSource env{Stage::Compute,true};
        env.local_size=96;
        env.local_high_size=32;
        Maxwell::TranslatorVisitor translator{env,block};
        const u64 word=(6ULL<<48)|(255ULL<<8)|(store ? 255ULL : 4ULL);
        if (store) translator.STL(word); else translator.LDL(word);
        // GetRegister(RZ) is an IR instruction before optimization, not an
        // immediate zero. Execute the real production constant-folding pass
        // before requiring that all four written words are literal zero.
        IR::Program program{};
        program.stage=Stage::Compute;
        program.blocks.push_back(&block);
        program.post_order_blocks.push_back(&block);
        Optimization::ConstantPropagationPass(env,program);
        u32 count{};
        for (auto& inst : block.Instructions()) {
            if (inst.GetOpcode()!=(store ? IR::Opcode::WriteLocal : IR::Opcode::LoadLocal)) continue;
            ++count;
            if (store) Require(inst.Arg(1).IsImmediate() && inst.Arg(1).U32()==0,
                               "native wide RZ store must write four zero words");
        }
        Require(count==4,"wide local access lost a word");
    }
    std::puts("REAL_NATIVE_LOCAL_LAYOUT_PASS");
}

int main(int argc,char** argv) {
    Require(argc==2,"missing output prefix");
    VerifyConstantFoldImmediates();
    VerifyPredicateMaskSMax();
    VerifyGatherPtp(argv[1]);
    VerifyDynamicAoffiSpirv(argv[1]);
    VerifyNumericFloatClamp();
    VerifyNativeTanh();
    VerifyNativeCoherentLoads();
    VerifyGlobalPointerLoadBoundary();
    VerifyNativeLocalLayout();
    VerifyRectSampleTextureQuery();
    VerifyResolvedTextureArrayBudget();
    VerifySharedIndexDynamicTextureHandles();
    VerifyMultiplicativeTextureStride();
    VerifyPairedStorageHandles();
    VerifyHandleLoadBoundaries();
    VerifyUnsupportedHandleFailClosed();
    VerifyStorageBufferFallbackFailClosed();
    VerifyBoundTextureBankBoundaries();
    VerifyImmediateTextureHandles();
    VerifyAffineTextureHandles();
    VerifyWideCbufTextureHandleLanes();
    VerifyRepeatedTextureHandleWords();
    VerifyRightShiftTextureHandles();
    VerifyExactXorSelectTextureHandles();
    VerifyBitFieldTextureHandles();
    VerifyHandleArithmeticAndDeadPairs();
    VerifyHandleIntersectionAndPhi();
    VerifyVectorAndLiteralTextureHandles();
    VerifyBoundedHandleTracking();
    VerifyCyclicZeroMaskHandleRecovery();
    VerifyCyclicSelfSubtractionHandles();
    VerifyIdempotentMaskedHandleLoops();
    CheckNativeQmdIndirectCbufIR();
    VerifyNativeFragmentBlitIntegerBias();
    VerifyNativeCbufBankRefusal();
    VerifyNativeGraphicsCbufBanks(argv[1]);
    VerifyNativeIndirectCbufSelectors(argv[1]);
    VerifyRealGlobalCasInvalidDescriptors();
    VerifyRealGlobalCasSpirv(argv[1]);
    VerifyRealGlobalCasSpirv(argv[1], true);
    VerifyRealGlobalCasSpirv(argv[1], true, true);
    VerifyNativeStorageAtomicRuntimeBoundsSpirv(argv[1]);
    VerifyStorageAtomicExchange64Spirv(argv[1]);
    VerifyRealFloatCasSpirv(argv[1]);
    VerifyRealTaskMeshSpirv(argv[1]);
    VerifyTaskMeshInvalidDimensions();
    VerifyRealTextureBufferArraySpirv(argv[1]);
    VerifyNativeTexelSsboSpirv(argv[1]);
    VerifyNativeByteAddressedStore(argv[1]);
    VerifyNativeFormattedSurface(argv[1]);
    VerifyFinalStorageBudget();
    VerifyFinalSampledBudget(argv[1]);
    VerifyRealTransformFeedbackSpirv(argv[1]);
    VerifyIndexedStoreDirectOutputs(argv[1]);
    VerifyRealTessPatchSpirv(argv[1]);
    std::array<u8,0x50> header{};
    constexpr u32 pred=7U<<12,exit_true=7U<<23;
    std::vector<u8> code;
    Emit(code,pred|0x918);
    Emit(code,pred|0x202|(1U<<16),2,15U<<8);
    Emit(code,pred|0x918);
    Emit(code,pred|0x918);
    Emit(code,pred|0x94d,0,exit_true);
    auto image=BuildMaxwellShaderImage(header,code,static_cast<u32>(Shader::Stage::VertexB));
    Require(image.ValidForCompiler(),"verified native shader image absent");
    auto env=NativeMaxwellEnvironment::CreateOwned(std::make_unique<SyntheticSource>(),std::move(image));
    Require(bool(env),"owned environment creation failed");
    Shader::HostTranslateInfo host{};
    host.min_ssbo_alignment=64;
    host.support_float64=true;
    host.support_float16=true;
    host.support_int64=true;
    host.support_conditional_barrier=true;
    Shader::Profile profile{};
    profile.supported_spirv=0x00010500; // SPIR-V 1.5
    // P2.4: verify the reviewed BRX dispatch against the REAL graphics
    // Maxwell CFG/IR optimizer and Sirit, beyond the CFG-only spy fixture.
    // All guest addresses here come from a synthetic validated two-target
    // table. No game-specific shader or unchecked Maxwell JMX is involved.
    std::vector<u8> brx_native;
    Emit(brx_native,pred|0x817U|(4U<<16),15U,0x03800000U);
    Emit(brx_native,pred|0x819U|(5U<<16)|(4U<<24),2U,0x000006ffU);
    Emit(brx_native,pred|0xb82U|(6U<<16)|(5U<<24),
         (7U<<22)|(0xffc0U<<6),0x00000800U);
    Emit(brx_native,pred|0x949U|(6U<<24),0xffffffc0U,0x0383ffffU);
    Emit(brx_native,pred|0x94dU,0,exit_true);
    for (u32 i=0;i<4;++i) Emit(brx_native,pred|0x918U);
    Emit(brx_native,pred|0x94dU,0,exit_true);
    NativeIndirectBranchPlan brx_plan{};
    brx_plan.branch_instruction_index=3;
    brx_plan.raw_pc_base=0x80;
    brx_plan.targets={{0x80U,0U},{0x100U,8U}};
    auto brx_image=BuildMaxwellShaderImage(
        header,brx_native,static_cast<u32>(Shader::Stage::VertexB),
        std::span<const NativeIndirectBranchPlan>{&brx_plan,1});
    Require(brx_image.ValidForCompiler(),"checked BRX image not compilable");
    auto brx_env=NativeMaxwellEnvironment::CreateOwned(
        std::make_unique<SyntheticSource>(),std::move(brx_image));
    Require(bool(brx_env),"checked BRX environment not owned");
    const auto brx_spirv=CompileReviewedNativeVertexSpirv(
        *brx_env,host,profile,Shader::RuntimeInfo{},false);
    Require(brx_spirv.PipelineMetadataReady() &&
            brx_spirv.words.size()>5 && brx_spirv.words[0]==0x07230203U,
            "actual BRX CFG/IR/SPIR-V graphics compilation failed");
    // Parsing instruction boundaries proves this SPIR-V still contains a
    // dynamic dispatch instead of merely a valid header and dead branches.
    u32 conditional_branches{};
    u32 loop_merges{};
    for (std::size_t i=5;i<brx_spirv.words.size();) {
        const u32 op=brx_spirv.words[i];
        const u32 words=op>>16;
        Require(words!=0 && words<=brx_spirv.words.size()-i,
                "BRX SPIR-V instruction stream malformed");
        conditional_branches+=(op&0xffffU)==250U; // OpBranchConditional
        loop_merges+=(op&0xffffU)==246U;          // OpLoopMerge
        i+=words;
    }
    Require(conditional_branches>=2 && loop_merges>=1,
            "checked BRX dispatch was optimized out of real shader IR");
    {
        const auto output=std::string(argv[1])+"-brx.spv";
        std::ofstream file{output,std::ios::binary|std::ios::trunc};
        Require(bool(file),"cannot write BRX SPIR-V");
        file.write(reinterpret_cast<const char*>(brx_spirv.words.data()),
                   static_cast<std::streamsize>(brx_spirv.words.size()*sizeof(u32)));
        Require(bool(file),"BRX SPIR-V export failed");
    }
    // Emit an authentic Compute execution model from the same synthetic
    // 128-bit Ampere instruction sequence, without a graphics SPH.
    auto compute_image=BuildMaxwellShaderImage(
        header,code,static_cast<u32>(Shader::Stage::Compute));
    Require(compute_image.ValidForCompiler(),"compute native lowering invalid");
    auto compute_env=NativeMaxwellEnvironment::CreateComputeOwned(
        std::make_unique<SyntheticSource>(Shader::Stage::Compute),
        std::move(compute_image));
    Require(bool(compute_env) && compute_env->StartAddress()==0x50,
            "compute translation environment rejected");
    const auto compute=CompileReviewedNativeComputeSpirv(
        *compute_env,host,profile,Shader::RuntimeInfo{});
    Require(compute.ComputeMetadataReady() &&
            !compute.PipelineMetadataReady() &&
            compute.words.size()>5 && compute.words[0]==0x07230203U,
            "Ampere Compute CFG/IR -> actual SPIR-V failed");

    // Exercise the production-facing QMD3 metadata environment with the
    // ACTUAL reviewed Maxwell CFG/IR/SPIR-V compiler. The earlier synthetic
    // source has no native 49-bit CBUF metadata, so it cannot prove this ABI.
    Tegra::NativeQmdScheduler::Descriptor native_qmd{};
    native_qmd[8]=0x80;
    native_qmd[12]=3; native_qmd[13]=4; native_qmd[14]=5;
    native_qmd[17]=16U; // STS-backed LDC fixture needs real workgroup memory
    native_qmd[23]=64U;
    native_qmd[50]=32U;
    native_qmd[18]=0x30U | (2U<<16);
    native_qmd[19]=4U | (8U<<16);
    native_qmd[20]=1U; // Enabled CBUF0.
    native_qmd[32]=0x12340000U;
    native_qmd[33]=0x10000U | (1U<<19); // GPU VA above 40 bits, 16 bytes.
    native_qmd[48]=0x100000U; native_qmd[49]=0x10000U;
    const auto launch=Tegra::DecodeNativeComputeLaunch(native_qmd);
    Require(launch && launch->constant_buffers[0].gpu_address==0x1000012340000ULL,
            "QMD3 Compute compiler lost native CBUF upper address bits");
    GuestFixture cbuf_guest{};
    cbuf_guest.address=launch->constant_buffers[0].gpu_address;
    cbuf_guest.bytes.resize(16);
    cbuf_guest.bytes[0]=0x78; cbuf_guest.bytes[1]=0x56;
    cbuf_guest.bytes[2]=0x34; cbuf_guest.bytes[3]=0x12;
    auto native_qmd_context=std::make_unique<NativeQmdComputeEnvironment>(
        *launch,ReadGuest,&cbuf_guest,
        std::make_unique<SyntheticSource>(Shader::Stage::Compute));
    Require(native_qmd_context->ReadCbufValue(0,0)==0x12345678 &&
            (native_qmd_context->WorkgroupSize()==std::array<u32,3>{2,4,8}),
            "real QMD context must provide 49-bit mapped CBUF and workgroups");
    auto qmd_image=BuildMaxwellShaderImage(
        header,code,static_cast<u32>(Shader::Stage::Compute));
    auto qmd_compiler_env=NativeMaxwellEnvironment::CreateComputeOwned(
        std::move(native_qmd_context),std::move(qmd_image));
    Require(bool(qmd_compiler_env) && qmd_compiler_env->StartAddress()==0x50 &&
            qmd_compiler_env->LocalMemorySize()==96 &&
            qmd_compiler_env->LocalMemoryHighSize()==32,
            "native QMD environment did not enter compiler CFG");
    const auto real_qmd_spirv=CompileReviewedNativeComputeSpirv(
        *qmd_compiler_env,host,profile,Shader::RuntimeInfo{});
    Require(real_qmd_spirv.ComputeMetadataReady() &&
            real_qmd_spirv.words.size()>5 &&
            real_qmd_spirv.words[0]==0x07230203U,
            "native QMD3 metadata failed real Ampere IR/SPIR-V emission");
    // P2.3: compile real native LDC.U32 (0xb82) through Ampere lowering,
    // Maxwell's byte-offset translator and the native QMD3 CBUF binder.
    // The encoded LDC uses RZ as the byte-offset register, so this is a
    // real direct-bank shader, not synthetic IR manually inserted downstream.
    const auto verify_native_ldc = [&](u32 bank, u32 enabled_mask,
                                        bool should_compile) {
        std::vector<u8> ldc_code;
        Emit(ldc_code, pred | 0x918);
        Emit(ldc_code, pred | 0xb82 | (1U << 16) | (255U << 24),
             bank << 22, 4U << 9); // LDC.U32 R1, c[bank][RZ+0]
        Emit(ldc_code, pred | 0x388 | (255U << 24),
             1U, 4U << 9); // STS.U32 [RZ+0], R1: keep LDC observable
        Emit(ldc_code, pred | 0x918);
        Emit(ldc_code, pred | 0x918);
        Emit(ldc_code, pred | 0x94d, 0, exit_true);
        auto ldc_image = BuildMaxwellShaderImage(
            header, ldc_code, static_cast<u32>(Shader::Stage::Compute));
        Require(ldc_image.ValidForCompiler(), "native LDC image rejected");
        auto ldc_launch = *launch;
        for (u32 i = 0; i < ldc_launch.constant_buffers.size(); ++i) {
            ldc_launch.constant_buffers[i].enabled =
                (enabled_mask & (1U << i)) != 0;
            if (ldc_launch.constant_buffers[i].enabled) {
                ldc_launch.constant_buffers[i].gpu_address = cbuf_guest.address;
                ldc_launch.constant_buffers[i].size = 16;
            }
        }
        auto reader = std::make_unique<NativeQmdComputeEnvironment>(
            ldc_launch, ReadGuest, &cbuf_guest,
            std::make_unique<SyntheticSource>(Shader::Stage::Compute));
        auto* const planner = reader.get();
        auto ldc_env = NativeMaxwellEnvironment::CreateComputeOwned(
            std::move(reader), std::move(ldc_image));
        Require(bool(ldc_env), "native LDC compute environment rejected");
        const auto compiled = CompileReviewedNativeComputeSpirv(
            *ldc_env, host, profile, Shader::RuntimeInfo{},
            Shader::Backend::Bindings{}, enabled_mask);
        if (!should_compile) {
            Require(compiled.status == NativeSpirvStatus::CompilationFailed &&
                    compiled.words.empty(),
                    "unbacked QMD3 bank was accepted by native SPIR-V");
            return;
        }
        Require(compiled.ComputeMetadataReady() &&
                compiled.words.size() > 5 &&
                compiled.words[0] == 0x07230203U,
                "authentic LDC 0xb82 did not reach SPIR-V");
        auto plan = planner->BuildResourcePlan(*compiled.info);
        Require(plan && plan->uniform_buffers.size() == 1 &&
                plan->uniform_buffers[0].qmd_index == bank &&
                plan->uniform_buffers[0].gpu_address == cbuf_guest.address &&
                plan->uniform_buffers[0].bytes == 16,
                "native LDC QMD3 bank and reflected descriptor differ");
        // Validate the actual live LDC path with spirv-val, not just the
        // header-only Compute fixture which has no CBUF instructions.
        const auto output=std::string(argv[1])+"-cbuf"+std::to_string(bank)+".spv";
        std::ofstream file{output,std::ios::binary|std::ios::trunc};
        Require(bool(file),"cannot write native LDC SPIR-V");
        file.write(reinterpret_cast<const char*>(compiled.words.data()),
                   static_cast<std::streamsize>(compiled.words.size()*sizeof(u32)));
        Require(bool(file),"native LDC SPIR-V export failed");
    };
    verify_native_ldc(0, 0x01U, true);
    verify_native_ldc(7, 0x80U, true);
    verify_native_ldc(7, 0x01U, false);
    verify_native_ldc(8, 0xffU, false);
    std::puts("NS2 QMD3 native LDC 0xb82 direct-bank SPIR-V: PASS");

    // The real host Vulkan shader-module/pipeline/queue test consumes THIS
    // QMD3-backed compiler output, rather than the earlier mock source.
    {
        const auto output=std::string(argv[1])+"-compute.spv";
        std::ofstream file{output,std::ios::binary|std::ios::trunc};
        Require(bool(file),"cannot write Compute SPIR-V");
        file.write(reinterpret_cast<const char*>(real_qmd_spirv.words.data()),
                   static_cast<std::streamsize>(real_qmd_spirv.words.size()*sizeof(u32)));
        file.close();
        Require(bool(file),"could not flush Compute SPIR-V");
        std::printf("QMD3 SPIR-V emitted: %s (%zu words)\\n",
                    output.c_str(),real_qmd_spirv.words.size());
    }
    // Distinct workgroups, CB metadata and program ownership must be carried
    // through this real compiler; no guest execution is asserted here.
    std::vector<u32> baseline_direct;
    for (bool dispatcher:{false,true}) {
        const auto compiled=CompileReviewedNativeVertexSpirv(
            *env,host,profile,Shader::RuntimeInfo{},dispatcher);
        Require(compiled.PipelineMetadataReady() && compiled.stage == Shader::Stage::VertexB,
                "native VertexB shader must return pipeline Info and stage");
        const auto& words=compiled.words;
        if (!dispatcher) baseline_direct=words;
        Require(words.size()>5&&words[0]==0x07230203U,"missing SPIR-V magic");
        Require(words[1]==profile.supported_spirv&&words[3]>0,"bad version or ID bound");
        const auto output=std::string(argv[1])+(dispatcher?"-dispatcher.spv":"-direct.spv");
        std::ofstream file{output,std::ios::binary|std::ios::trunc};
        Require(bool(file),"cannot create validation file");
        file.write(reinterpret_cast<const char*>(words.data()),
                   static_cast<std::streamsize>(words.size()*sizeof(u32)));
        file.close();
        Require(bool(file),"cannot flush complete SPIR-V");
        std::printf("SPIR-V emitted: %s (%zu words)\n",output.c_str(),words.size());
    }
    // Compile an actual native Fragment stage through Maxwell IR and Sirit.
    // The explicit stage-aware path must emit a real Fragment execution model;
    // it must not relabel the old VertexB module as Fragment.
    auto fragment_image=BuildMaxwellShaderImage(
        header,code,static_cast<u32>(Shader::Stage::Fragment));
    Require(fragment_image.ValidForCompiler(),"fragment shader lowering invalid");
    auto fragment_env=NativeMaxwellEnvironment::CreateOwned(
        std::make_unique<SyntheticSource>(Shader::Stage::Fragment),
        std::move(fragment_image));
    Require(bool(fragment_env),"fragment source ownership rejected");
    const auto fragment_via_legacy=CompileReviewedNativeVertexSpirv(
        *fragment_env,host,profile,Shader::RuntimeInfo{});
    Require(fragment_via_legacy.status==NativeSpirvStatus::UnsupportedStage &&
            fragment_via_legacy.words.empty(),
            "legacy VertexB API must reject a real Fragment stage");
    const auto fragment=CompileReviewedNativeGraphicsSpirv(
        *fragment_env,host,profile,Shader::RuntimeInfo{});
    Require(fragment.PipelineMetadataReady() && fragment.stage == Shader::Stage::Fragment &&
            fragment.words.size()>5 &&
            fragment.words[0]==0x07230203U && fragment.words[3]!=0,
            "stage-aware native Fragment SPIR-V emission failed");
    {
        const auto output=std::string(argv[1])+"-fragment.spv";
        std::ofstream file{output,std::ios::binary|std::ios::trunc};
        Require(bool(file),"cannot write Fragment SPIR-V");
        file.write(reinterpret_cast<const char*>(fragment.words.data()),
                   static_cast<std::streamsize>(fragment.words.size()*sizeof(u32)));
        file.close();
        Require(bool(file),"could not flush actual Fragment SPIR-V");
    }
    // The VertexA program must run before VertexB, exactly as in the real
    // maintained Vulkan pipeline's MergeDualVertexPrograms call.
    auto merge_a=BuildMaxwellShaderImage(
        header,code,static_cast<u32>(Shader::Stage::VertexA));
    auto merge_b=BuildMaxwellShaderImage(
        header,code,static_cast<u32>(Shader::Stage::VertexB));
    auto merge_env_a=NativeMaxwellEnvironment::CreateOwned(
        std::make_unique<SyntheticSource>(Shader::Stage::VertexA),std::move(merge_a));
    auto merge_env_b=NativeMaxwellEnvironment::CreateOwned(
        std::make_unique<SyntheticSource>(Shader::Stage::VertexB),std::move(merge_b));
    Require(merge_env_a && merge_env_b,
            "both native vertex stages need owned Maxwell environments");
    const auto merged=CompileReviewedNativeMergedVertexSpirv(
        *merge_env_a,*merge_env_b,host,profile,Shader::RuntimeInfo{});
    Require(merged.PipelineMetadataReady() && merged.stage == Shader::Stage::VertexB &&
            merged.words.size()>5 &&
            merged.words[0]==0x07230203U && merged.words[3]!=0,
            "real VertexA+VertexB Maxwell merge SPIR-V emission failed");
    {
        const auto output=std::string(argv[1])+"-merged.spv";
        std::ofstream file{output,std::ios::binary|std::ios::trunc};
        Require(bool(file),"cannot write merged vertex SPIR-V");
        file.write(reinterpret_cast<const char*>(merged.words.data()),
                   static_cast<std::streamsize>(merged.words.size()*sizeof(u32)));
        file.close();Require(bool(file),"could not flush merged native vertex SPIR-V");
    }
    // Native stages must share the same descriptor binding sequence as the
    // maintained Vulkan graphics pipeline; each stage may not restart at 0.
    Shader::Backend::Bindings initial_bindings{};
    initial_bindings.uniform_buffer = 3;
    initial_bindings.texture = 11;
    const auto chained_vertex = CompileReviewedNativeMergedVertexSpirv(
        *merge_env_a,*merge_env_b,host,profile,Shader::RuntimeInfo{},initial_bindings);
    Require(chained_vertex.PipelineMetadataReady() &&
            chained_vertex.next_bindings.uniform_buffer >= initial_bindings.uniform_buffer &&
            chained_vertex.next_bindings.texture >= initial_bindings.texture,
            "native merged vertex pipeline lost the incoming binding seed");
    const auto chained_fragment = CompileReviewedNativeGraphicsSpirv(
        *fragment_env,host,profile,Shader::RuntimeInfo{},false,
        chained_vertex.next_bindings);
    Require(chained_fragment.PipelineMetadataReady() &&
            chained_fragment.stage == Shader::Stage::Fragment &&
            chained_fragment.next_bindings.uniform_buffer >= chained_vertex.next_bindings.uniform_buffer &&
            chained_fragment.next_bindings.texture >= chained_vertex.next_bindings.texture,
            "native graphics stages lost their cumulative Vulkan descriptor bindings");
    const auto rejected_merge=CompileReviewedNativeMergedVertexSpirv(
        *merge_env_b,*merge_env_a,host,profile,Shader::RuntimeInfo{});
    Require(rejected_merge.status==NativeSpirvStatus::UnsupportedStage &&
            rejected_merge.words.empty(),
            "swapped native vertex stages must never generate a module");
    auto vertex_a_image=BuildMaxwellShaderImage(
        header,code,static_cast<u32>(Shader::Stage::VertexA));
    Require(vertex_a_image.ValidForCompiler(),"VertexA negative fixture failed");
    auto vertex_a_env=NativeMaxwellEnvironment::CreateOwned(
        std::make_unique<SyntheticSource>(Shader::Stage::VertexA),
        std::move(vertex_a_image));
    Require(bool(vertex_a_env),"VertexA environment must exist before stage gate");
    const auto rejected=CompileReviewedNativeVertexSpirv(
        *vertex_a_env,host,profile,Shader::RuntimeInfo{});
    Require(rejected.status==NativeSpirvStatus::UnsupportedStage &&
            rejected.words.empty(),"unmerged VertexA must fail closed");
    auto& registry=Service::Nvidia::Devices::NativeGpuProcessRegistry::Instance();
    Kernel::KProcess process{};
    GuestFixture guest{};
    guest.bytes.resize(0x1000+0x80+code.size());
    std::copy(header.begin(),header.end(),guest.bytes.begin());
    std::copy(code.begin(),code.end(),guest.bytes.begin()+0x80);
    std::copy(header.begin(),header.end(),guest.bytes.begin()+0x1000);
    std::copy(code.begin(),code.end(),guest.bytes.begin()+0x1000+0x80);
    auto compile=[&](Shader::Stage stage,bool dispatcher=false) {
        return VideoCommon::CompileCapturedNs2VertexSpirvFromReader(
            &process,std::make_unique<SyntheticSource>(stage),
            guest.address,ReadGuest,&guest,host,profile,Shader::RuntimeInfo{},
            nullptr,dispatcher);
    };
    const auto missing=compile(Shader::Stage::VertexB);
    Require(missing.status==NativeSpirvStatus::InactiveSession &&
            missing.words.empty() && guest.reads==0,
            "unregistered process must not access guest GPU memory");
    Require(registry.Register(&process),"failed creating NS2 session fixture");
    // The explicit session-owned Compute API reads only code bytes, not a
    // shader graphics header. Reject unrelated stages before GMMU access.
    guest.reads=0;
    const auto wrong_compute_stage=VideoCommon::CompileCapturedNs2ComputeSpirvFromReader(
        &process,std::make_unique<SyntheticSource>(Shader::Stage::VertexB),
        guest.address+0x80,ReadGuest,&guest,host,profile,Shader::RuntimeInfo{});
    Require(wrong_compute_stage.status==NativeSpirvStatus::UnsupportedStage &&
            wrong_compute_stage.words.empty() && guest.reads==0,
            "QMD Compute compiler must reject graphics stages before GMMU read");
    const auto session_compute=VideoCommon::CompileCapturedNs2ComputeSpirvFromReader(
        &process,std::make_unique<SyntheticSource>(Shader::Stage::Compute),
        guest.address+0x80,ReadGuest,&guest,host,profile,Shader::RuntimeInfo{});
    Require(session_compute.ComputeMetadataReady() &&
            session_compute.words==compute.words && guest.reads>0,
            "QMD-owned compute capture did not compile identical SPIR-V");
    // The existing graphics-stage isolation tests must begin with a clean
    // guest read counter; the Compute test intentionally performed real reads.
    guest.reads=0;
    const auto token=registry.CaptureTicket(&process);
    Require(token.has_value(),"no live NS2 GPU ticket");
    const auto no_vertex_a=compile(Shader::Stage::VertexA);
    Require(no_vertex_a.status==NativeSpirvStatus::UnsupportedStage &&
            no_vertex_a.words.empty() && guest.reads==0,
            "unmerged VertexA must reject without GMMU reads");
    const auto fragment_legacy=compile(Shader::Stage::Fragment);
    Require(fragment_legacy.status==NativeSpirvStatus::UnsupportedStage &&
            fragment_legacy.words.empty() && guest.reads==0,
            "legacy vertex session API must reject Fragment before GMMU read");
    const auto fragment_capture=VideoCommon::CompileCapturedNs2GraphicsSpirvFromReader(
        &process,std::make_unique<SyntheticSource>(Shader::Stage::Fragment),
        guest.address,ReadGuest,&guest,host,profile,Shader::RuntimeInfo{});
    Require(fragment_capture.PipelineMetadataReady() &&
            fragment_capture.words==fragment.words,
            "authenticated Fragment capture must compile the same SPIR-V module");
    guest.reads=0;
    const auto seeded_guest_fragment=VideoCommon::CompileCapturedNs2GraphicsSpirvFromReader(
        &process,std::make_unique<SyntheticSource>(Shader::Stage::Fragment),
        guest.address,ReadGuest,&guest,host,profile,Shader::RuntimeInfo{},
        nullptr,false,chained_vertex.next_bindings);
    Require(seeded_guest_fragment.PipelineMetadataReady() &&
            seeded_guest_fragment.stage == Shader::Stage::Fragment &&
            seeded_guest_fragment.next_bindings.uniform_buffer >= chained_vertex.next_bindings.uniform_buffer &&
            seeded_guest_fragment.next_bindings.texture >= chained_vertex.next_bindings.texture &&
            guest.reads>0,
            "authenticated GPU capture failed to propagate graphics binding seed");
    guest.reads=0;
    const auto merged_capture=VideoCommon::CompileCapturedNs2MergedVertexSpirvFromReader(
        &process,std::make_unique<SyntheticSource>(Shader::Stage::VertexA),
        std::make_unique<SyntheticSource>(Shader::Stage::VertexB),
        guest.address,guest.address+0x1000,ReadGuest,&guest,
        host,profile,Shader::RuntimeInfo{});
    Require(merged_capture.PipelineMetadataReady() && merged_capture.words==merged.words,
            "same-process native VertexA/B capture must match real merged IR/SPIR-V");
    const auto rejected_pair=VideoCommon::CompileCapturedNs2MergedVertexSpirvFromReader(
        &process,std::make_unique<SyntheticSource>(Shader::Stage::VertexA),
        std::make_unique<SyntheticSource>(Shader::Stage::VertexB),
        guest.address,guest.address,ReadGuest,&guest,
        host,profile,Shader::RuntimeInfo{});
    Require(rejected_pair.status==NativeSpirvStatus::UnsupportedStage &&
            rejected_pair.words.empty(),
            "ambiguous same-address native dual vertex pair must reject");
    const auto complete=compile(Shader::Stage::VertexB);
    Require(complete.PipelineMetadataReady() && complete.words==baseline_direct && guest.reads>0,
            "registered guest shader capture must match real Maxwell SPIR-V");
    guest.reads=0;
    guest.unregister_on_read=&process;
    const auto torn_down=compile(Shader::Stage::VertexB);
    Require(torn_down.status==NativeSpirvStatus::InactiveSession &&
            torn_down.words.empty() && guest.reads>0,
            "session teardown during shader capture must not publish SPIR-V");
    Require(!registry.IsCurrent(*token),"closed session ticket still authorized");
    Require(registry.Register(&process),"failed reopening NS2 session");
    const auto reopened=registry.CaptureTicket(&process);
    Require(reopened && reopened->generation!=token->generation &&
            !registry.IsCurrent(*token),"reopened session reused old ticket");
    const auto after_reopen=compile(Shader::Stage::VertexB,true);
    Require(after_reopen.Ready(),"reopened authenticated session must compile");
    registry.Unregister(&process);
    Require(registry.Count()==0,"test session leaked");
    std::puts("NS2 verified GMMU reader -> Maxwell IR -> SPIR-V: PASS "
              "(no-session/VertexA reject, mid-capture teardown, reopen)");
    std::puts("NS2 real SPIR-V emitter PASS (host-only; Vulkan and PS5 not executed)");
}
