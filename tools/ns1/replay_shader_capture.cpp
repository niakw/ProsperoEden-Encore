// SPDX-License-Identifier: GPL-3.0-or-later
// Host-only replay of recorded Maxwell shader environments. No guest program,
// Vulkan device, fabricated CBUF values, or PS5 runtime branch is provided.
#include <array>
#include <bit>
#include <cstring>
#include <filesystem>
#include <fstream>
#include <iostream>
#include <memory>
#include <optional>
#include <string_view>
#include <stdexcept>
#include <string>
#include <type_traits>
#include <unordered_map>
#include <vector>
#define CANNOT_EXPLICITLY_INSTANTIATE
#include "common/settings.h"
#include "shader_recompiler/frontend/maxwell/translate_program.h"
#include "shader_recompiler/host_translate_info.h"
#include "shader_recompiler/ir_opt/passes.h"
#include "video_core/surface.h"

namespace Settings { Values values{}; }
namespace {
struct MissingCapture : std::runtime_error { using std::runtime_error::runtime_error; };
struct Reader {
    std::vector<char> bytes;
    size_t pos{};
    size_t left() const { return bytes.size()-pos; }
    void read(void* output,size_t size) {
        if(size>left()) throw std::runtime_error("truncated capture");
        std::memcpy(output,bytes.data()+pos,size); pos+=size;
    }
    template<class T> T get() {
        static_assert(std::is_trivially_copyable_v<T>);
        T result{}; read(&result,sizeof(result)); return result;
    }
};
static_assert(std::endian::native==std::endian::little);
static_assert(sizeof(Shader::ProgramHeader)==0x50);

class RecordedEnvironment final : public Shader::Environment {
    std::vector<u64> code;
    std::unordered_map<u32,Shader::TextureType> types;
    std::unordered_map<u32,Shader::TexturePixelFormat> formats;
    std::unordered_map<u64,u32> cbufs;
    std::unordered_map<u64,Shader::ReplaceConstant> replacements;
    u32 local{},bound{},low{},high{},viewport{},shared{};
    std::array<u32,3> workgroup{};
public:
    // Wire layout: GenericEnvironment::Serialize, native cache versions 21 and 22.
    // Marker is from shader_environment.cpp. A capture predating the
    // null-TIC ABI is rejected rather than silently interpreted.
    explicit RecordedEnvironment(Reader& r) {
        const u64 size=r.get<u64>(), nt=r.get<u64>(), nf=r.get<u64>(),
                  nc=r.get<u64>(), nr=r.get<u64>();
        local=r.get<u32>();bound=r.get<u32>();start_address=r.get<u32>();
        low=r.get<u32>();high=r.get<u32>();viewport=r.get<u32>();
        const u32 raw_stage=r.get<u32>();
        if(raw_stage>static_cast<u32>(Shader::Stage::VertexA) ||
           size==0 || size>(1U<<20) || size%8 || low>high ||
           u64(high)-low+8!=size || start_address<low || start_address>high ||
           nt>r.left()/8 || nf>r.left()/8 || nc>r.left()/12 || nr>r.left()/12)
            throw std::runtime_error("invalid environment bounds");
        stage=static_cast<Shader::Stage>(raw_stage);
        is_proprietary_driver=bound==2;
        code.resize(size/8);r.read(code.data(),size);
        for(u64 i=0;i<nt;++i) {
            const u32 key=r.get<u32>(), val=r.get<u32>();
            if(val>=Shader::NUM_TEXTURE_TYPES || !types.emplace(key,static_cast<Shader::TextureType>(val)).second)
                throw std::runtime_error("invalid recorded texture type");
        }
        for(u64 i=0;i<nf;++i) {
            const u32 key=r.get<u32>(),val=r.get<u32>();
            if(val>=static_cast<u32>(VideoCore::Surface::PixelFormat::Max) ||
               !formats.emplace(key,static_cast<Shader::TexturePixelFormat>(val)).second)
                throw std::runtime_error("invalid recorded texture format");
        }
        for(u64 i=0;i<nc;++i) {
            const u64 key=r.get<u64>();const u32 val=r.get<u32>();
            if(!cbufs.emplace(key,val).second) throw std::runtime_error("duplicate recorded CBUF");
        }
        // Mirror FileEnvironment::Deserialize exactly. Archived v21
        // environments predate the null-TIC marker; they remain readable
        // after dropping ambiguous 1D types, never inventing texture data.
        constexpr u64 null_marker=0xffffffff00000001ULL;
        const auto marker=cbufs.find(null_marker);
        const bool current=marker!=cbufs.end() && marker->second==1;
        if(marker!=cbufs.end()) cbufs.erase(marker);
        if(!current) {
            for(auto it=types.begin();it!=types.end();) {
                if(it->second==Shader::TextureType::Color1D) {
                    formats.erase(it->first);
                    it=types.erase(it);
                } else {
                    ++it;
                }
            }
        }
        for(u64 i=0;i<nr;++i) {
            const u64 key=r.get<u64>(); const u32 val=r.get<u32>();
            if(val>static_cast<u32>(Shader::ReplaceConstant::DrawID) ||
               !replacements.emplace(key,static_cast<Shader::ReplaceConstant>(val)).second)
                throw std::runtime_error("invalid recorded CBUF replacement");
        }
        if(stage==Shader::Stage::Compute) {
            workgroup=r.get<std::array<u32,3>>();shared=r.get<u32>();
        } else {
            r.read(&sph,sizeof(sph));
            if(stage==Shader::Stage::Geometry) r.read(gp_passthrough_mask.data(),sizeof(gp_passthrough_mask));
        }
    }
    u64 ReadInstruction(u32 address) override {
        if(address<low || address>high || ((address-low)&7))
            throw MissingCapture("instruction "+std::to_string(address));
        return code.at((address-low)/8);
    }
    u32 ReadCbufValue(u32 bank,u32 offset) override {
        const auto it=cbufs.find((u64(bank)<<32)|offset);
        if(it==cbufs.end()) throw MissingCapture("CBUF "+std::to_string(bank)+":"+std::to_string(offset));
        return it->second;
    }
    Shader::TextureType ReadTextureType(u32 handle) override {
        const auto it=types.find(handle);
        if(it==types.end()) throw MissingCapture("TIC type "+std::to_string(handle));
        return it->second;
    }
    Shader::TexturePixelFormat ReadTexturePixelFormat(u32 handle) override {
        const auto it=formats.find(handle);
        if(it==formats.end()) throw MissingCapture("TIC format "+std::to_string(handle));
        return it->second;
    }
    bool IsTexturePixelFormatInteger(u32 handle) override {
        return VideoCore::Surface::IsPixelFormatInteger(
            static_cast<VideoCore::Surface::PixelFormat>(ReadTexturePixelFormat(handle)));
    }
    u32 ReadViewportTransformState() override {return viewport;}
    u32 LocalMemorySize() const override {return local;}
    u32 SharedMemorySize() const override {return shared;}
    u32 TextureBoundBuffer() const override {return bound;}
    std::array<u32,3> WorkgroupSize() const override {return workgroup;}
    bool HasHLEMacroState() const override {return !replacements.empty();}
    std::optional<Shader::ReplaceConstant> GetReplaceConstBuffer(u32 bank,u32 offset) override {
        const auto it=replacements.find((u64(bank)<<32)|offset);
        return it==replacements.end()?std::nullopt:std::optional{it->second};
    }
    void Dump(u64,u64) override {}
};
bool dump_ir{};
}

// Link-wrap only the existing compiler's actual TexturePass, never implement
// a second pass. Its pre-pass IR is dumped locally only on exception.
#define TEXTURE_PASS_SYMBOL "_ZN6Shader12Optimization11TexturePassERNS_11EnvironmentERNS_2IR7ProgramERKNS_17HostTranslateInfoE"
extern "C" void RealTexturePass(Shader::Environment&,Shader::IR::Program&,
    const Shader::HostTranslateInfo&) asm("__real_" TEXTURE_PASS_SYMBOL);
extern "C" void WrapTexturePass(Shader::Environment&,Shader::IR::Program&,
    const Shader::HostTranslateInfo&) asm("__wrap_" TEXTURE_PASS_SYMBOL);
void WrapTexturePass(Shader::Environment& env,Shader::IR::Program& program,
                     const Shader::HostTranslateInfo& host) {
    std::string before;
    if(dump_ir) before=Shader::IR::DumpProgram(program);
    try {RealTexturePass(env,program,host);}
    catch(...) {
        if(dump_ir) std::cerr<<"BEGIN_PRE_TEXTURE_IR\n"<<before<<"\nEND_PRE_TEXTURE_IR\n";
        throw;
    }
}

int main(int argc,char** argv) {
    if(argc<2) {
        std::cerr<<"usage: ns1-shader-replay [--dump-ir] capture.bin [...]\n";
        return 2;
    }
    // The failed cache does not serialize HostTranslateInfo. Use a declared
    // RADV-like baseline, not a claim of exact PS5 hardware feature parity.
    Shader::HostTranslateInfo host{};
    host.min_ssbo_alignment=4;
    host.support_float64=true;host.support_float16=true;host.support_int64=true;
    host.support_snorm_render_buffer=true;host.support_viewport_index_layer=true;
    host.support_conditional_barrier=true;host.support_attribute_texture_handle=true;
    host.ApplyDescriptorLimitPolicy();
    bool failed=false;unsigned files=0;
    for(int i=1;i<argc;++i) {
        if(std::string_view(argv[i])=="--dump-ir"){dump_ir=true;continue;}
        ++files;
        try {
            const auto path=std::filesystem::path(argv[i]);
            const auto length=std::filesystem::file_size(path);
            if(length<16 || length>(16U<<20)) throw std::runtime_error("capture file size outside bounds");
            Reader r; r.bytes.resize(static_cast<size_t>(length));
            std::ifstream in(path,std::ios::binary);
            if(!in.read(r.bytes.data(),r.bytes.size())) throw std::runtime_error("capture read failed");
            const auto magic=r.get<std::array<char,8>>();
            const u32 version = r.get<u32>();
            // v22 invalidates stale compiled texture specializations; the
            // serialized environment layout is unchanged from v21. The
            // standalone replay tool may still read archived v21 captures.
            if(magic!=std::array<char,8>{'y','u','z','u','c','a','c','h'}||
               (version!=21&&version!=22))
                throw std::runtime_error("unsupported cache header/version");
            const auto count=r.get<u32>();
            if(count==0||count>6)throw std::runtime_error("invalid environment count");
            std::vector<std::unique_ptr<RecordedEnvironment>> envs;
            for(u32 j=0;j<count;++j) envs.push_back(std::make_unique<RecordedEnvironment>(r));
            // v21 PS5 graphics key is opaque to the IR translator. Do not
            // claim full pipeline replay, or read an unknown trailing record.
            if(r.left()==0 || r.left()>4096)throw std::runtime_error("invalid opaque pipeline key tail");
            for(size_t j=0;j<envs.size();++j) {
                auto& env=*envs[j];
                std::cout<<"REPLAY_ENV file="<<path.filename().string()<<" index="<<j
                    <<" stage="<<static_cast<u32>(env.ShaderStage())<<" ";
                try {
                    Shader::ObjectPool<Shader::IR::Inst> inst;
                    Shader::ObjectPool<Shader::IR::Block> blocks;
                    Shader::ObjectPool<Shader::Maxwell::Flow::Block> cfg_blocks;
                    const u32 offset=env.StartAddress()+
                        (env.ShaderStage()==Shader::Stage::Compute?0U:static_cast<u32>(sizeof(Shader::ProgramHeader)));
                    Shader::Maxwell::Flow::CFG cfg(env,cfg_blocks,offset,
                        env.ShaderStage()==Shader::Stage::VertexA);
                    auto program=Shader::Maxwell::TranslateProgram(inst,blocks,env,cfg,host);
                    std::cout<<"status=IR_ACCEPTED blocks="<<program.blocks.size()<<"\n";
                } catch(const MissingCapture& e) {
                    failed=true;std::cout<<"status=CAPTURE_INCOMPLETE reason="<<e.what()<<"\n";
                } catch(const std::exception& e) {
                    failed=true;std::cout<<"status=IR_REJECTED reason="<<e.what()<<"\n";
                }
            }
        } catch(const std::exception& e) {
            failed=true;std::cout<<"REPLAY_FILE status=INVALID reason="<<e.what()<<"\n";
        }
    }
    if(!files)return 2;
    return failed?1:0;
}
