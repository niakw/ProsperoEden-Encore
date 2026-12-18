#!/usr/bin/env python3
"""Compile the actual untextured graphics descriptor gate with cache doubles."""
from pathlib import Path
import subprocess
import tempfile

root=Path(__file__).resolve().parents[1]
path=root/"vendor/encore-active/eden/src/video_core/renderer_vulkan/vk_graphics_pipeline_cost.cpp"
src=path.read_text()
sig="bool GraphicsPipeline::ConfigureImpl(bool is_indexed)"
assert src.count(sig)==1
body=src[src.index(sig):src.index("    ::Eden::Performance::CachePhaseTimer stage_texture_phase",src.index(sig))]
begin=body.index("    if (num_image_elements != 0) {")
gate=body[begin:].rstrip()
assert gate=='''    if (num_image_elements != 0) {
        ::Eden::Performance::CachePhaseTimer cost{
            ::Eden::Performance::CachePhase::TextureDescriptorSync};
        texture_cache.SynchronizeDescriptors(false);
    }'''
# Guarding this table sync is legal only when the descriptor count covers
# every texture, texture buffer, image buffer, and read/write image.
constructor=src[src.index("GraphicsPipeline::GraphicsPipeline("):src.index("    fragment_has_color0_output",src.index("GraphicsPipeline::GraphicsPipeline("))]
for kind in ("texture_buffer_descriptors","image_buffer_descriptors"):
    assert "num_image_elements += Shader::NumDescriptors(info->"+kind+");" in constructor
# Sampled and storage-image counts are now recorded once at pipeline
# construction and reused both for TIC gate accounting and per-stage cursors.
assert "const size_t sampled_views = Shader::NumDescriptors(info->texture_descriptors);" in constructor
assert "const size_t storage_views = Shader::NumDescriptors(info->image_descriptors);" in constructor
assert "stage_sampled_view_counts[stage] = sampled_views;" in constructor
assert "stage_storage_view_counts[stage] = storage_views;" in constructor
assert "num_image_elements += sampled_views;" in constructor
assert "num_image_elements += storage_views;" in constructor
# A nontextured pipeline must still proceed into state setup, buffer work,
# guest descriptor queue handling, and render-target/feedback processing.
after=src[src.index(sig):src.index("bool GraphicsPipeline::ConfigureDraw(",src.index(sig))]
for required in ("texture_cache.FillImageViews(", "buffer_cache.UpdateGraphicsBuffers(",
                 "texture_cache.UpdateRenderTargets(", "texture_cache.CheckFeedbackLoop("):
    assert after.count(required)==1
cmake=(root/"headless/vulkan.cmake").read_text()
assert '"${PORT_BUILD_DIR}/vk_graphics_pipeline_cost.cpp"' in cmake
oracle=(root/"tools/prepare-vulkan-port.py").read_text()
assert "phase == 'TextureDescriptorSync'" in oracle
sample=r'''
#include <cassert>
#include <cstddef>
namespace Eden::Performance {
enum class CachePhase { TextureDescriptorSync };
struct CachePhaseTimer {
    explicit CachePhaseTimer(CachePhase) {}
};
}
struct TextureCache {
    unsigned synchronizations=0;
    void SynchronizeDescriptors(bool compute) {
        assert(!compute);
        ++synchronizations;
    }
};
struct GraphicsPipeline {
    std::size_t num_image_elements=0;
    TextureCache texture_cache;
    void Configure() {
''' + gate + r'''
    }
};
int main() {
    GraphicsPipeline plain;
    plain.Configure();
    assert(plain.texture_cache.synchronizations == 0);
    GraphicsPipeline textured;
    textured.num_image_elements=1;
    textured.Configure();
    textured.Configure();
    assert(textured.texture_cache.synchronizations == 2);
    // Descriptor counts may differ between successive pipelines; a
    // later textured draw must not inherit a skipped sync from the last.
    plain.num_image_elements=3;
    plain.Configure();
    assert(plain.texture_cache.synchronizations == 1);
}
'''
# F07 P0.3: native selected stage host buffer gate is replayed verbatim.
header=(root/"vendor/encore-active/eden/src/video_core/renderer_vulkan/vk_graphics_pipeline.h").read_text()
assert "std::array<bool, NUM_STAGES> stage_has_host_buffer_bindings{};" in header
assert "stage_has_host_buffer_bindings[stage] = info->constant_buffer_mask != 0 ||" in constructor
for kind in ("storage_buffers_descriptors", "texture_buffer_descriptors",
             "image_buffer_descriptors"):
    assert "!info->"+kind+".empty()" in constructor
assert "stage_has_image_bindings[stage]" in constructor
assert "PushImageDescriptors(texture_cache, guest_descriptor_queue" in after
start=after.index("        if (stage_has_host_buffer_bindings[stage]) {")
stop=after.index("        const auto& info{stage_infos[stage]};",start)
host_gate=after[start:stop]
assert host_gate.count("buffer_cache.BindHostStageBuffers(stage);")==1
assert "CachePhase::StageHostBuffers" in host_gate
assert oracle.count("'F07 P0.3 omit empty host buffer stage walks'")==1

host_fixture=r'''
#include <array>
#include <cassert>
#include <cstddef>
namespace Eden::Performance {
enum class CachePhase { StageHostBuffers };
struct CachePhaseTimer { explicit CachePhaseTimer(CachePhase) {} };
}
struct BufferCache {
    std::array<unsigned,5> calls{};
    bool admission_failed{};
    bool reject_stage_one{};
    [[nodiscard]] bool HasBufferAdmissionFailure() const noexcept {
        return admission_failed;
    }
    void BindHostStageBuffers(std::size_t stage) {
        ++calls[stage];
        if (reject_stage_one && stage == 1) admission_failed = true;
    }
};
struct Pipeline {
    std::array<bool,5> stage_has_host_buffer_bindings{};
    BufferCache buffer_cache;
    unsigned descriptor_publications{};
    void Run(std::size_t stage) {
'''+host_gate+r'''
        // An unsuccessful host buffer admission must not publish the later
        // stage's descriptor queue (or the next draw's resource ownership).
        ++descriptor_publications;
    }
};
int main() {
    Pipeline p;
    for(std::size_t i=0;i<5;++i) p.Run(i);
    for(unsigned v:p.buffer_cache.calls) assert(v==0);
    p.stage_has_host_buffer_bindings={true,true,true,false,false};
    for(std::size_t i=0;i<5;++i) p.Run(i);
    assert(p.buffer_cache.calls[0]==1);
    assert(p.buffer_cache.calls[1]==1);
    assert(p.buffer_cache.calls[2]==1);
    assert(p.buffer_cache.calls[3]==0);
    assert(p.buffer_cache.calls[4]==0);
    p.stage_has_host_buffer_bindings={false,false,false,false,false};
    for(std::size_t i=0;i<5;++i) p.Run(i);
    assert(p.buffer_cache.calls[0]==1);
    // Production ConfigureImpl checks this failure before and after the
    // selected host binding gate. Keep the final barrier in this source
    // fixture: a failed stage must not publish downstream descriptors.
    Pipeline rejected;
    rejected.stage_has_host_buffer_bindings={true,true,true,false,false};
    rejected.buffer_cache.reject_stage_one=true;
    rejected.Run(0);
    rejected.Run(1);
    assert(rejected.buffer_cache.calls[0]==1);
    assert(rejected.buffer_cache.calls[1]==1);
    assert(rejected.descriptor_publications==1);
    rejected.Run(2);
    assert(rejected.descriptor_publications==1);
    // No false failure is inherited by a new pipeline with empty stages.
    Pipeline empty;
    empty.Run(4);
    assert(empty.descriptor_publications==1);
}
'''
with tempfile.TemporaryDirectory(prefix="encore-f07-stage-buffers-") as tmp:
    cpp=Path(tmp)/"stage.cpp"
    cpp.write_text(host_fixture)
    for optimization in ("-O0","-O2"):
        exe=Path(tmp)/optimization
        subprocess.run(["c++","-std=c++20",optimization,"-Wall","-Wextra",
                        "-Werror",str(cpp),"-o",str(exe)],check=True)
        subprocess.run([str(exe)],check=True)
        print("ENCORE_F07_EMPTY_STAGE_HOST_BUFFERS_PASS",optimization)

with tempfile.TemporaryDirectory(prefix="encore-nontexture-tic-") as tmp:
    cpp=Path(tmp)/"test.cpp"
    cpp.write_text(sample)
    for optimization in ("-O0","-O2"):
        exe=Path(tmp)/optimization
        subprocess.run(["c++","-std=c++20",optimization,"-Wall","-Wextra","-Werror",
                        str(cpp),"-o",str(exe)],check=True)
        subprocess.run([str(exe)],check=True)
        print("ENCORE_UNTEXTURED_GRAPHICS_TIC_SKIP_PASS",optimization)


# Compile the maintained graphics descriptor CBUF admission against actual
# stage/descriptor shapes. The GPU driver is not emulated by this fixture.
portable=(root/"vendor/encore-active/eden/src/video_core/renderer_vulkan/vk_graphics_pipeline.cpp").read_text()
cost_config=src[src.index("bool GraphicsPipeline::ConfigureImpl(bool is_indexed)"):
                src.index("bool GraphicsPipeline::ConfigureDraw(")]
portable_config=portable[portable.index("bool GraphicsPipeline::ConfigureImpl(bool is_indexed)"):
                         portable.index("bool GraphicsPipeline::ConfigureDraw(")]
assert "P0 reject invalid guest graphics CBUF handle tables" in oracle
# Verify neither configured draw path tries to validate stale stage-local CBUF data.
for source_owner in (src, portable):
    configure_draw = source_owner[source_owner.index("bool GraphicsPipeline::ConfigureDraw("):]
    assert "mapped_handle_span(" not in configure_draw
cbuf_fixture=r"""
#include <array>
#include <cassert>
#include <cstddef>
#include <cstdint>
#include <limits>
#include <vector>
using u32=std::uint32_t;
using u64=std::uint64_t;
using GPUVAddr=u64;
#include "video_core/native_graphics_cbuf_bounds.h"
struct GpuMemory {
    bool mapped{true};
    bool IsGranularRange(GPUVAddr,u64) const { return mapped; }
    bool IsFullyMappedRange(GPUVAddr,u64) const { return mapped; }
    template <typename T> T Read(GPUVAddr addr) const { return static_cast<T>(addr); }
};
namespace VideoCommon { struct CbufBinding { GPUVAddr address{}; u32 size{}; }; }
struct Shader {
    static constexpr u32 IMMEDIATE_HANDLE_CBUF_INDEX=0xfffe;
    static constexpr u32 ATTRIBUTE_HANDLE_CBUF_INDEX=0xffff;
};
struct Spec {
    static constexpr bool has_texture_buffers=true;
    static constexpr bool has_image_buffers=true;
    static constexpr bool has_images=true;
};
struct Desc {
    u32 count{1};
    u32 handle_program{~0U};
    u32 cbuf_index{};
    u32 secondary_cbuf_index{};
    u32 size_shift{};
    u32 cbuf_offset{};
    u32 secondary_cbuf_offset{};
    bool has_secondary{};
    bool secondary_is_dynamic{};
};
struct Info {
    std::vector<u32> handle_programs;
    std::vector<Desc> texture_buffer_descriptors;
    std::vector<Desc> image_buffer_descriptors;
    std::vector<Desc> texture_descriptors;
    std::vector<Desc> image_descriptors;
};
struct Checker {
    struct Cbuf { bool enabled{true}; u64 size{u64{1} << 32}; GPUVAddr address{}; };
    std::array<Cbuf,18> cbufs{};
    struct RootTables { std::array<std::array<u32,64>,8> tables{}; bool loaded{}; } root_tables;
    GpuMemory memory{};
    GpuMemory* gpu_memory{&memory};
    bool Check(const Info& info, u32* word=nullptr, u32 bank=0, u32 offset=0) const {
INJECT
        if (word) *word = read_cbuf_word(bank, offset);
        return true;
    }
};
int main(){
    Checker checker;
    Info info{};
    info.texture_descriptors.push_back({});
    info.image_descriptors.push_back({});
    info.texture_buffer_descriptors.push_back({});
    info.image_buffer_descriptors.push_back({});
    assert(checker.Check(info));
    info.texture_descriptors[0].cbuf_index=18;
    assert(!checker.Check(info));
    info.texture_descriptors[0].cbuf_index=2;
    checker.cbufs[2].enabled=false;
    assert(!checker.Check(info));
    checker.cbufs[2].enabled=true;
    info.texture_descriptors[0].has_secondary=true;
    info.texture_descriptors[0].secondary_cbuf_index=18;
    assert(!checker.Check(info));
    info.texture_descriptors[0].secondary_cbuf_index=3;
    checker.cbufs[3].enabled=false;
    assert(!checker.Check(info));
    checker.cbufs[3].enabled=true;
    info.texture_descriptors[0].has_secondary=false;
    info.texture_descriptors[0].size_shift=32;
    assert(!checker.Check(info));
    info.texture_descriptors[0].count=0;
    assert(checker.Check(info)); // no read for a zero-count descriptor
    info.texture_descriptors[0].count=1;
    info.texture_descriptors[0].size_shift=0;
    info.texture_descriptors[0].cbuf_index=Shader::IMMEDIATE_HANDLE_CBUF_INDEX;
    assert(checker.Check(info));
    info.texture_descriptors[0].count=2;
    assert(!checker.Check(info)); // immediate CBUF handles are one element
    info.texture_descriptors[0].count=1;
    info.texture_descriptors[0].cbuf_index=Shader::ATTRIBUTE_HANDLE_CBUF_INDEX;
#ifdef NATIVE_COST
    assert(checker.Check(info));
#else
    assert(!checker.Check(info)); // portable lacks attribute-handle consumer
#endif
    info.texture_descriptors[0].cbuf_index=0;
    info.image_buffer_descriptors[0].secondary_cbuf_index=19;
    info.image_buffer_descriptors[0].has_secondary=true;
    assert(!checker.Check(info));
    info.image_buffer_descriptors[0].has_secondary=false;
    info.texture_descriptors[0].count=3;
    info.texture_descriptors[0].cbuf_index=0;
    info.texture_descriptors[0].size_shift=2;
    info.texture_descriptors[0].cbuf_offset=0xfffffffc;
    assert(!checker.Check(info)); // final index wraps 32-bit word offset
    info.texture_descriptors[0].cbuf_offset=0xfffffff4;
    assert(checker.Check(info)); // last complete four-byte word fits
    info.texture_descriptors[0].has_secondary=true;
    info.texture_descriptors[0].secondary_cbuf_index=1;
    info.texture_descriptors[0].secondary_is_dynamic=true;
    info.texture_descriptors[0].secondary_cbuf_offset=0xfffffffc;
    assert(!checker.Check(info)); // dynamic secondary overflows
    info.texture_descriptors[0].secondary_is_dynamic=false;
    assert(checker.Check(info)); // static secondary remains one word
    info.texture_descriptors[0].has_secondary=false;
    info.texture_descriptors[0].cbuf_offset=0;
    info.texture_descriptors[0].size_shift=31;
    assert(!checker.Check(info)); // 64-bit multiplication rejects overflow
    info.texture_descriptors[0].count=1;
    assert(checker.Check(info));
    checker.memory.mapped=false;
    assert(!checker.Check(info));
    checker.memory.mapped=true;
    checker.cbufs[0].size=3;
    assert(!checker.Check(info));
    checker.cbufs[0].size=u64{1} << 32;
    checker.cbufs[0].address=(std::numeric_limits<GPUVAddr>::max)()-3;
    assert(!checker.Check(info));
    checker.cbufs[0].address=0;
    assert(checker.Check(info));
    auto& desc=info.texture_descriptors[0];
    desc.cbuf_index=17;
    desc.size_shift=2;
    desc.cbuf_offset=2044;
    checker.cbufs[17].enabled=false;
    assert(!checker.Check(info)); // root tables have not been loaded
    checker.root_tables.loaded=true;
    checker.root_tables.tables[7][63]=0x12345678;
    u32 value{};
    assert(checker.Check(info,&value,17,2044) && value==0x12345678);
    checker.root_tables.tables[7][63]=0x87654321;
    assert(checker.Check(info,&value,17,2044) && value==0x87654321);
    desc.count=2;
    assert(!checker.Check(info)); // final root word would exceed 2048 bytes
    desc.cbuf_offset=2040;
    assert(checker.Check(info));
    desc.count=3; desc.cbuf_offset=0; desc.size_shift=1;
    assert(!checker.Check(info)); // unaligned intermediate root word
    desc.count=1; desc.size_shift=2; desc.cbuf_offset=3;
    assert(!checker.Check(info)); // misaligned root word
    desc.cbuf_offset=2044;
    checker.cbufs[17].enabled=true; checker.cbufs[17].address=0x10000;
    assert(checker.Check(info,&value,17,2044) && value==0x107fc);
    checker.cbufs[17].enabled=false;
    desc.cbuf_index=0; desc.cbuf_offset=0;
    desc.has_secondary=true; desc.secondary_cbuf_index=17;
    desc.secondary_cbuf_offset=2044; desc.secondary_is_dynamic=false;
    assert(checker.Check(info,&value,17,2044) && value==0x87654321);
    desc.secondary_is_dynamic=true; desc.count=2;
    assert(!checker.Check(info));
}
"""
with tempfile.TemporaryDirectory(prefix="encore-graphics-cbuf-admit-") as directory:
    for label, owner, extra in (
        ("native-cost",cost_config,["-DNATIVE_COST"]),
        ("desktop",portable_config,[]),
    ):
        begin=owner.index("    const auto mapped_handle_span =")
        end=owner.index("        const auto read_handle{",begin)
        actual=owner[begin:end]
        assert actual.count("const auto mapped_handle_span =") == 1
        assert actual.count("const auto valid_handles{") == 1
        assert actual.count("mapped_handle_span(desc.cbuf_index") == 1
        assert actual.count("!mapped_handle_span(desc.secondary_cbuf_index") == 1
        assert "IsGranularRange(begin, bytes)" in actual
        assert "IsFullyMappedRange(begin, bytes)" in actual
        assert "desc.cbuf_index >= cbufs.size()" in actual
        assert "desc.secondary_cbuf_index >= cbufs.size()" in actual
        assert "desc.size_shift >= 32" in actual
        assert "last_index_offset > u64{~u32{0}} - desc.cbuf_offset" in actual
        assert "last_index_offset > u64{~u32{0}} - desc.secondary_cbuf_offset" in actual
        assert "desc.secondary_is_dynamic" in actual
        assert owner.index("mapped_handle_span(desc.cbuf_index",begin) < owner.index(
            "const auto read_handle{",begin)
        assert actual.index("desc.cbuf_index >= cbufs.size()") < owner.index(
            "ASSERT(cbufs[desc.cbuf_index].enabled ||",begin)
        file=Path(directory)/(label+".cpp")
        file.write_text(cbuf_fixture.replace("INJECT",actual))
        for opt in ("-O0","-O2"):
            binary=Path(directory)/(label+opt)
            subprocess.run(["c++","-std=c++20",opt,"-Wall","-Wextra","-Werror",
                            "-fsanitize=undefined","-fno-sanitize-recover=all",
                            "-I",str(root/"vendor/encore-active/eden/src"),
                            *extra,str(file),"-o",str(binary)],check=True,timeout=45)
            subprocess.run([str(binary)],check=True,timeout=20)
            print("GRAPHICS_CBUF_HANDLE_ADMISSION_PASS",label,opt,"root_words=live")


# Compile the exact maintained Kepler compute descriptor admission policy;
# QMD3's native ConfigureNative is separately owned and not modeled here.
compute_cost=(root/"vendor/encore-active/eden/src/video_core/renderer_vulkan/vk_compute_pipeline_cost.cpp").read_text()
compute_portable=(root/"vendor/encore-active/eden/src/video_core/renderer_vulkan/vk_compute_pipeline.cpp").read_text()
assert "P0 Kepler compute CBUF descriptor guard before queue publication" in oracle
kepler_fixture=r"""
#include <array>
#include <cassert>
#include <cstddef>
#include <cstdint>
#include <limits>
#include <vector>
using u32=std::uint32_t;
using u64=std::uint64_t;
using GPUVAddr=u64;
struct GpuMemory {
    bool mapped{true};
    bool granular{true};
    bool IsGranularRange(GPUVAddr,u64) const { return mapped && granular; }
    bool IsFullyMappedRange(GPUVAddr,u64) const { return mapped; }
};
namespace VideoCommon { struct CbufBinding { GPUVAddr address{}; u32 size{}; }; }
struct Shader {
    static constexpr u32 IMMEDIATE_HANDLE_CBUF_INDEX=0xfffe;
};
struct Desc {
    u32 count{1};
    u32 handle_program{~0U};
    u32 cbuf_index{};
    u32 secondary_cbuf_index{};
    u32 size_shift{};
    u32 cbuf_offset{};
    u32 secondary_cbuf_offset{};
    bool has_secondary{};
    bool secondary_is_dynamic{};
};
struct Info {
    std::vector<u32> handle_programs;
    std::vector<Desc> texture_buffer_descriptors;
    std::vector<Desc> image_buffer_descriptors;
    std::vector<Desc> texture_descriptors;
    std::vector<Desc> image_descriptors;
};
struct Qmd {
    struct Cbuf {
        u64 size{u64{1} << 32};
        GPUVAddr address{};
        GPUVAddr Address() const { return address; }
    };
    u32 const_buffer_enable_mask{0xff};
    std::array<Cbuf,8> const_buffer_config{};
};
struct Kepler {
    Qmd launch_description;
};
struct Checker {
    Kepler kepler_compute{};
    GpuMemory gpu_memory{};
    bool Check(const Info& info) const {
        const auto& qmd{kepler_compute.launch_description};
        const auto& cbufs{qmd.const_buffer_config};
INJECT
        return true;
    }
};
int main(){
    Checker checker;
    Info info{};
    info.texture_descriptors.push_back({});
    info.image_buffer_descriptors.push_back({});
    info.texture_buffer_descriptors.push_back({});
    info.image_descriptors.push_back({});
    assert(checker.Check(info));
    info.texture_descriptors[0].cbuf_index=8;
    assert(!checker.Check(info));
    info.texture_descriptors[0].cbuf_index=2;
    checker.kepler_compute.launch_description.const_buffer_enable_mask &= ~(1u<<2);
    assert(!checker.Check(info));
    checker.kepler_compute.launch_description.const_buffer_enable_mask=0xff;
    info.texture_descriptors[0].has_secondary=true;
    info.texture_descriptors[0].secondary_cbuf_index=8;
    assert(!checker.Check(info));
    info.texture_descriptors[0].secondary_cbuf_index=3;
    checker.kepler_compute.launch_description.const_buffer_enable_mask &= ~(1u<<3);
    assert(!checker.Check(info));
    checker.kepler_compute.launch_description.const_buffer_enable_mask=0xff;
    info.texture_descriptors[0].has_secondary=false;
    info.texture_descriptors[0].size_shift=32;
    assert(!checker.Check(info));
    info.texture_descriptors[0].count=0;
    assert(checker.Check(info));
    info.texture_descriptors[0].count=1;
    info.texture_descriptors[0].size_shift=0;
    info.texture_descriptors[0].cbuf_index=Shader::IMMEDIATE_HANDLE_CBUF_INDEX;
    assert(checker.Check(info));
    info.texture_descriptors[0].count=2;
    assert(!checker.Check(info));
    info.texture_descriptors[0].count=1;
    info.texture_descriptors[0].cbuf_index=0xffff;
    assert(!checker.Check(info));
    info.texture_descriptors[0].cbuf_index=0;
    info.image_descriptors[0].has_secondary=true;
    info.image_descriptors[0].secondary_cbuf_index=32;
    assert(!checker.Check(info));
    info.image_descriptors[0].has_secondary=false;
    info.texture_descriptors[0].count=3;
    info.texture_descriptors[0].cbuf_index=0;
    info.texture_descriptors[0].size_shift=2;
    info.texture_descriptors[0].cbuf_offset=0xfffffffc;
    assert(!checker.Check(info)); // final index wraps 32-bit word offset
    info.texture_descriptors[0].cbuf_offset=0xfffffff4;
    assert(checker.Check(info)); // last complete four-byte word fits
    info.texture_descriptors[0].has_secondary=true;
    info.texture_descriptors[0].secondary_cbuf_index=1;
    info.texture_descriptors[0].secondary_is_dynamic=true;
    info.texture_descriptors[0].secondary_cbuf_offset=0xfffffffc;
    assert(!checker.Check(info)); // dynamic secondary overflows
    info.texture_descriptors[0].secondary_is_dynamic=false;
    assert(checker.Check(info)); // static secondary remains one word
    info.texture_descriptors[0].has_secondary=false;
    info.texture_descriptors[0].cbuf_offset=0;
    info.texture_descriptors[0].size_shift=31;
    assert(!checker.Check(info)); // 64-bit multiplication rejects overflow
    info.texture_descriptors[0].count=1;
    assert(checker.Check(info));
    checker.gpu_memory.granular=false;
    assert(checker.Check(info)); // fully mapped but multi-page path
    checker.gpu_memory.mapped=false;
    assert(!checker.Check(info)); // reject unmapped CBUF words
    checker.gpu_memory.mapped=true;
    checker.gpu_memory.granular=true;
    checker.kepler_compute.launch_description.const_buffer_config[0].size=3;
    assert(!checker.Check(info)); // truncated final u32 word
    checker.kepler_compute.launch_description.const_buffer_config[0].size=u64{1}<<32;
    checker.kepler_compute.launch_description.const_buffer_config[0].address=
        (std::numeric_limits<GPUVAddr>::max)()-3;
    assert(!checker.Check(info)); // base + last word crosses GPUVAddr
    checker.kepler_compute.launch_description.const_buffer_config[0].address=0;
    assert(checker.Check(info));
}
"""
with tempfile.TemporaryDirectory(prefix="encore-kepler-cbuf-admit-") as directory:
    for label, source in (("cost",compute_cost),("portable",compute_portable)):
        begin=source.index("bool ComputePipeline::Configure(")
        end=source.index("const auto read_handle{",begin)
        owner=source[begin:end]
        assert owner.count("const auto& qmd{kepler_compute.launch_description};")==1
        assert owner.count("const auto& cbufs{qmd.const_buffer_config};")==1
        first=owner.index("    const auto mapped_handle_span =")
        last=owner.index("    }\n",owner.index("    if (!valid_handles(info.texture_buffer_descriptors)",first))+6
        actual=owner[first:last]
        assert actual.count("const auto mapped_handle_span =") == 1
        assert actual.count("const auto valid_handles{") == 1
        assert actual.count("mapped_handle_span(desc.cbuf_index") == 1
        assert actual.count("!mapped_handle_span(desc.secondary_cbuf_index") == 1
        assert "IsGranularRange(begin, bytes)" in actual
        assert "IsFullyMappedRange(begin, bytes)" in actual
        assert "desc.cbuf_index >= cbufs.size()" in actual
        assert "desc.secondary_cbuf_index >= cbufs.size()" in actual
        assert "desc.size_shift >= 32" in actual
        assert "last_index_offset > u64{~u32{0}} - desc.cbuf_offset" in actual
        assert "last_index_offset > u64{~u32{0}} - desc.secondary_cbuf_offset" in actual
        assert "desc.secondary_is_dynamic" in actual
        assert owner.index("    if (!valid_handles(info.texture_buffer_descriptors)") < owner.index(
            "guest_descriptor_queue.Acquire",first)
        file=Path(directory)/(label+".cpp")
        file.write_text(kepler_fixture.replace("INJECT",actual))
        for opt in ("-O0","-O2"):
            binary=Path(directory)/(label+opt)
            subprocess.run(["c++","-std=c++20",opt,"-Wall","-Wextra","-Werror",
                            "-fsanitize=undefined","-fno-sanitize-recover=all",
                            str(file),"-o",str(binary)],check=True,timeout=45)
            subprocess.run([str(binary)],check=True,timeout=20)
            print("COMPUTE_CBUF_HANDLE_ADMISSION_PASS",label,opt)
