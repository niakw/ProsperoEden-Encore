#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""F04: source-extracted Vulkan upload copy/barrier stage and access proof.

Compile the selected CopyBufferToImage helper and its mip/layer range under
O0 and O2 with mock command recording and UBSan. Check transfer-write ->
fragment/vertex shader reads, previous transfer writes, and attachment
writers without issuing a real Vulkan command buffer or sampling GPU pixels.
"""
from pathlib import Path
import shutil
import subprocess
import tempfile

ROOT=Path(__file__).resolve().parents[1]
source=(ROOT/"vendor/encore-active/eden/src/video_core/renderer_vulkan/vk_texture_cache_cost.cpp").read_text()
fast=(ROOT/".github/workflows/encore-core-fast-gate.yml").read_text()
pre=(ROOT/".github/workflows/encore-core-preflight.yml").read_text()
cmake=(ROOT/"headless/vulkan.cmake").read_text()
command="python3 -B tools/check-fc27-f04-native-vulkan-upload-barriers-host.py"
assert command in fast and command in pre
# The maintained file is selected by CMake's cost suffix loop, not a
# literal complete filename in the recipe.
assert "foreach(name vk_fence_manager vk_buffer_cache vk_texture_cache" in cmake
assert 'list(APPEND video_sources "${PORT_BUILD_DIR}/${name}_cost.cpp")' in cmake
start="struct RangedBarrierRange {"
end="\n[[nodiscard]] VkImageBlit MakeImageBlit("
assert source.count(start)==1 and source.count(end)==1
segment=source[source.index(start):source.index(end,source.index(start))]
assert segment.count("void CopyBufferToImage(")==1
assert segment.count("vk::PIPELINE_STAGE_GRAPHICS_COMPUTE_TRANSFER")==2
wrapper=(ROOT/"vendor/encore-active/eden/src/video_core/vulkan_common/vulkan_wrapper.h").read_text()
stage_defs=wrapper[wrapper.index("inline constexpr VkPipelineStageFlags PIPELINE_STAGE_GRAPHICS_COMPUTE ="):wrapper.index("inline constexpr VkPipelineStageFlags PIPELINE_STAGE_GRAPHICS_COMPUTE_TRANSFER_HOST =")]
assert "VK_ACCESS_TRANSFER_WRITE_BIT" in segment
assert "VK_PIPELINE_STAGE_TRANSFER_BIT" in segment
assert segment.count("cmdbuf.PipelineBarrier(")==2
assert segment.count("cmdbuf.CopyBufferToImage(")==1

# Execute the actual barrier initializers for both CopyImage owners and all
# ASTC decode paths. The source-stage assertions verify their actual call sites.
base=ROOT/"vendor/encore-active/eden/src/video_core/renderer_vulkan"
def copy_chain(name):
    text=(base/name).read_text()
    start=text.index("void TextureCacheRuntime::CopyImage(")
    end=text.index("\nvoid TextureCacheRuntime::CopyImageMSAA(",start)
    method=text[start:end]
    chain=method[method.index("        const std::array pre_barriers{"):]
    assert chain.count("vk::PIPELINE_STAGE_GRAPHICS_COMPUTE_TRANSFER")==2
    assert chain.count("cmdbuf.PipelineBarrier(")==2
    assert chain.index("cmdbuf.PipelineBarrier(")<chain.index("cmdbuf.CopyImage(")<chain.rindex("cmdbuf.PipelineBarrier(")
    return chain[:chain.index("        cmdbuf.PipelineBarrier(")]
copy_arrays=copy_chain("vk_texture_cache_cost.cpp")
assert copy_arrays==copy_chain("vk_texture_cache.cpp")

def astc_barriers(name, partial=False):
    text=(base/name).read_text()
    start=text.index("void ASTCDecoderPass::AssembleLayers(" if partial else "void ASTCDecoderPass::Assemble(")
    end=text.index("\n}\n",start)
    method=text[start:end]
    tag="barrier" if partial else "image_barrier"
    token="const VkImageMemoryBarrier "+tag+"{"
    assert method.count(token)==2
    assert method.count("vk::PIPELINE_STAGE_GRAPHICS_COMPUTE_TRANSFER")==2
    assert method.count("cmdbuf.PipelineBarrier(")==2
    assert method.index("cmdbuf.PipelineBarrier(")<method.index("cmdbuf.Dispatch(")<method.rindex("cmdbuf.PipelineBarrier(")
    first,second=method.index(token),method.rindex(token)
    return [method[pos:method.index("\n        };",pos)+len("\n        };")] for pos in (first,second)]
full_astc=astc_barriers("vk_compute_pass_cost.cpp")
assert full_astc==astc_barriers("vk_compute_pass.cpp")
partial_astc=astc_barriers("ns2_astc_assemble_layers.inc",True)

def transition_owner(name):
    src=(base/name).read_text()
    start=src.index("void TextureCacheRuntime::TransitionImageLayout(")
    return src[start:src.index("\n}\n",start)+2]
transition=transition_owner("vk_texture_cache_cost.cpp")
assert transition==transition_owner("vk_texture_cache.cpp")
assert transition.index("image.IsInitialized()") < transition.index("scheduler.Record(") < transition.index("image.ExchangeInitialization()")
def astc_admission(name):
    text=(base/name).read_text()
    start=text.index("void ASTCDecoderPass::Assemble(")
    a=text.index("    scheduler.RequestOutsideRenderPassOperationContext();",start)
    b=text.index("    for (size_t i = 0; i < swizzles.size(); ++i) {",a)
    return text[a:b]
admission=astc_admission("vk_compute_pass_cost.cpp")
assert admission==astc_admission("vk_compute_pass.cpp")
assert admission.index("image.IsInitialized()") < admission.index("scheduler.Record(") < admission.index("image.ExchangeInitialization()")
header=(base/"vk_texture_cache.h").read_text()
i=header.index("    [[nodiscard]] bool IsInitialized() const noexcept")
image_state=header[i:header.index("\n    VkImageView StorageImageView",i)]

cpp=r"""
#include <algorithm>
#include <array>
#include <cassert>
#include <cstddef>
#include <cstdint>
#include <cstdio>
#include <limits>
#include <span>
#include <vector>
#include <utility>
#include <new>
using u32=std::uint32_t;
using VkBuffer=std::uint64_t;
using VkImage=std::uint64_t;
using VkPipeline=std::uint64_t;
using VkPipelineStageFlags=u32;
using VkAccessFlags=u32;
using VkImageAspectFlags=u32;
using VkImageLayout=u32;
constexpr u32 VK_STRUCTURE_TYPE_IMAGE_MEMORY_BARRIER=1;
constexpr u32 VK_QUEUE_FAMILY_IGNORED=~u32{0};
constexpr u32 VK_IMAGE_LAYOUT_UNDEFINED=0;
constexpr u32 VK_IMAGE_LAYOUT_GENERAL=1;
constexpr u32 VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL=2;
constexpr u32 VK_IMAGE_LAYOUT_TRANSFER_SRC_OPTIMAL=3;
constexpr u32 VK_REMAINING_MIP_LEVELS=~u32{0};
constexpr u32 VK_REMAINING_ARRAY_LAYERS=~u32{0};
constexpr u32 VK_ACCESS_SHADER_WRITE_BIT=1<<0;
constexpr u32 VK_ACCESS_COLOR_ATTACHMENT_WRITE_BIT=1<<1;
constexpr u32 VK_ACCESS_DEPTH_STENCIL_ATTACHMENT_WRITE_BIT=1<<2;
constexpr u32 VK_ACCESS_SHADER_READ_BIT=1<<3;
constexpr u32 VK_ACCESS_COLOR_ATTACHMENT_READ_BIT=1<<4;
constexpr u32 VK_ACCESS_DEPTH_STENCIL_ATTACHMENT_READ_BIT=1<<5;
constexpr u32 VK_ACCESS_TRANSFER_WRITE_BIT=1<<6;
constexpr u32 VK_ACCESS_TRANSFER_READ_BIT=1<<7;
constexpr u32 VK_ACCESS_NONE=0;
constexpr u32 VK_ACCESS_MEMORY_READ_BIT=1<<8;
constexpr u32 VK_ACCESS_MEMORY_WRITE_BIT=1<<9;
constexpr u32 VK_PIPELINE_STAGE_TOP_OF_PIPE_BIT=1<<7;
constexpr u32 VK_PIPELINE_BIND_POINT_COMPUTE=1;
constexpr u32 VK_PIPELINE_STAGE_ALL_GRAPHICS_BIT=1<<0;
constexpr u32 VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT=1<<5;
constexpr u32 VK_PIPELINE_STAGE_TRANSFER_BIT=1<<6;
struct VkImageSubresourceLayers {
    u32 aspectMask{},mipLevel{},baseArrayLayer{},layerCount{};
};
struct VkImageSubresourceRange {
    u32 aspectMask{},baseMipLevel{},levelCount{},baseArrayLayer{},layerCount{};
};
struct VkBufferImageCopy {VkImageSubresourceLayers imageSubresource{};};
struct VkImageMemoryBarrier {
    u32 sType{};
    const void* pNext{};
    u32 srcAccessMask{},dstAccessMask{};
    VkImageLayout oldLayout{},newLayout{};
    u32 srcQueueFamilyIndex{},dstQueueFamilyIndex{};
    VkImage image{};
    VkImageSubresourceRange subresourceRange{};
};
struct Trace {
    u32 pre_src{},pre_dst{},post_src{},post_dst{};
    VkImageMemoryBarrier pre{},post{};
    std::vector<int> order;
    unsigned copies{}, regions{};
    VkBuffer buffer{};VkImage image{};
};
namespace vk {
__STAGES__
struct CommandBuffer {
    Trace* trace{};
    void BindPipeline(u32 point,VkPipeline pipeline) {assert(point==VK_PIPELINE_BIND_POINT_COMPUTE && pipeline!=0);}
    void PipelineBarrier(u32 src,u32 dst,u32,
                         const VkImageMemoryBarrier& barrier) {
        assert(trace);
        if (trace->order.empty()) {
            trace->pre_src=src;trace->pre_dst=dst;
            trace->pre=barrier;trace->order.push_back(1);
        } else {
            assert((trace->order==std::vector<int>{1,2}));
            trace->post_src=src;trace->post_dst=dst;
            trace->post=barrier;trace->order.push_back(3);
        }
    }
    void CopyBufferToImage(VkBuffer buffer,VkImage image,u32 layout,
                           std::span<const VkBufferImageCopy> copies) {
        assert(trace && trace->order.size()==1);
        assert(layout==VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL);
        trace->copies++;trace->regions+=static_cast<unsigned>(copies.size());
        trace->buffer=buffer;trace->image=image;trace->order.push_back(2);
    }
    void PipelineBarrier(u32 src,u32 dst,u32,std::nullptr_t,std::nullptr_t,
                         const VkImageMemoryBarrier& barrier) {
        assert(trace && (trace->order==std::vector<int>{1,2}));
        PipelineBarrier(src,dst,0,barrier);
    }
};
}
__SOURCE__
static void Check(bool initialized){
    Trace result{};
    constexpr VkImage image=19;
    constexpr VkBuffer buffer=88;
    constexpr VkImageAspectFlags aspect=3;
    const std::array<VkBufferImageCopy,2> copies{{
        {{aspect,2,4,2}},
        {{aspect,3,6,1}}
    }};
    CopyBufferToImage(vk::CommandBuffer{&result},buffer,image,aspect,initialized,copies);
    assert((result.order==std::vector<int>{1,2,3}));
    assert(result.copies==1 && result.regions==2);
    assert(result.image==image && result.buffer==buffer);
    assert(result.pre.oldLayout==(initialized?VK_IMAGE_LAYOUT_GENERAL:VK_IMAGE_LAYOUT_UNDEFINED));
    assert(result.pre.newLayout==VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL);
    assert(result.post.oldLayout==VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL);
    assert(result.post.newLayout==VK_IMAGE_LAYOUT_GENERAL);
    assert(result.pre.subresourceRange.baseMipLevel==2);
    assert(result.pre.subresourceRange.levelCount==2);
    assert(result.pre.subresourceRange.baseArrayLayer==4);
    assert(result.pre.subresourceRange.layerCount==3);
    assert(result.post.subresourceRange.baseMipLevel==2);
    // Previous transfer writes must be visible before overwriting.
    assert((result.pre.srcAccessMask&VK_ACCESS_TRANSFER_WRITE_BIT)!=0);
    assert((result.pre.srcAccessMask&VK_ACCESS_DEPTH_STENCIL_ATTACHMENT_WRITE_BIT)!=0);
    assert((result.pre.srcAccessMask&VK_ACCESS_SHADER_WRITE_BIT)!=0);
    assert((result.pre.srcAccessMask&VK_ACCESS_COLOR_ATTACHMENT_WRITE_BIT)!=0);
    assert((result.pre_src&VK_PIPELINE_STAGE_TRANSFER_BIT)!=0);
    // ALL_GRAPHICS is a Vulkan aggregate, not the OR of the individual bits.
    constexpr u32 graphics_compute_transfer=VK_PIPELINE_STAGE_ALL_GRAPHICS_BIT |
        VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT | VK_PIPELINE_STAGE_TRANSFER_BIT;
    assert(result.pre_src==graphics_compute_transfer);
    assert(result.pre_dst==VK_PIPELINE_STAGE_TRANSFER_BIT);
    assert(result.pre.dstAccessMask==VK_ACCESS_TRANSFER_WRITE_BIT);
    // A transfer write must be visible before vertex/fragment sampling.
    assert(result.post_src==VK_PIPELINE_STAGE_TRANSFER_BIT);
    assert((result.post.srcAccessMask&VK_ACCESS_TRANSFER_WRITE_BIT)!=0);
    assert((result.post.dstAccessMask&VK_ACCESS_SHADER_READ_BIT)!=0);
    assert((result.post.dstAccessMask&VK_ACCESS_TRANSFER_READ_BIT)!=0);
    assert(result.post_dst==graphics_compute_transfer);
}
static void CheckImageCopy() {
    const VkImage src_image=31,dst_image=32;
    const VkImageAspectFlags aspect_mask=1;
    RangedBarrierRange src_range,dst_range;
    src_range.AddLayers({aspect_mask,1,2,3});
    dst_range.AddLayers({aspect_mask,4,5,2});
__COPY_ARRAYS__
    constexpr u32 writes=VK_ACCESS_SHADER_WRITE_BIT | VK_ACCESS_COLOR_ATTACHMENT_WRITE_BIT |
        VK_ACCESS_DEPTH_STENCIL_ATTACHMENT_WRITE_BIT | VK_ACCESS_TRANSFER_WRITE_BIT;
    constexpr u32 reads=VK_ACCESS_SHADER_READ_BIT | VK_ACCESS_COLOR_ATTACHMENT_READ_BIT |
        VK_ACCESS_DEPTH_STENCIL_ATTACHMENT_READ_BIT | VK_ACCESS_TRANSFER_READ_BIT;
    assert(pre_barriers[0].srcAccessMask==writes && pre_barriers[1].srcAccessMask==writes);
    assert(pre_barriers[0].dstAccessMask==VK_ACCESS_TRANSFER_READ_BIT);
    assert(pre_barriers[1].dstAccessMask==VK_ACCESS_TRANSFER_WRITE_BIT);
    assert(pre_barriers[0].oldLayout==VK_IMAGE_LAYOUT_GENERAL);
    assert(pre_barriers[1].oldLayout==VK_IMAGE_LAYOUT_GENERAL);
    assert(pre_barriers[0].newLayout==VK_IMAGE_LAYOUT_TRANSFER_SRC_OPTIMAL);
    assert(pre_barriers[1].newLayout==VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL);
    assert(post_barriers[0].oldLayout==pre_barriers[0].newLayout);
    assert(post_barriers[1].oldLayout==pre_barriers[1].newLayout);
    assert(post_barriers[0].newLayout==VK_IMAGE_LAYOUT_GENERAL && post_barriers[1].newLayout==VK_IMAGE_LAYOUT_GENERAL);
    assert(post_barriers[0].srcAccessMask==VK_ACCESS_TRANSFER_READ_BIT);
    assert(post_barriers[1].srcAccessMask==VK_ACCESS_TRANSFER_WRITE_BIT);
    for (unsigned i=0;i<2;++i) {
        assert(post_barriers[i].dstAccessMask==(reads|writes));
        assert(post_barriers[i].image==pre_barriers[i].image);
        assert(post_barriers[i].subresourceRange.baseMipLevel==pre_barriers[i].subresourceRange.baseMipLevel);
        assert(post_barriers[i].subresourceRange.baseArrayLayer==pre_barriers[i].subresourceRange.baseArrayLayer);
        assert(post_barriers[i].subresourceRange.layerCount==pre_barriers[i].subresourceRange.layerCount);
    }
    assert(pre_barriers[0].image==src_image && pre_barriers[1].image==dst_image);
    assert(pre_barriers[0].subresourceRange.baseMipLevel==1 && pre_barriers[1].subresourceRange.baseMipLevel==4);
}
static VkImageMemoryBarrier AstcFullPre(bool is_initialized) {
    const VkImage vk_image=91; const VkImageAspectFlags aspect_mask=1;
__ASTC_FULL_PRE__
    return image_barrier;
}
static VkImageMemoryBarrier AstcFullPost() {
    const VkImage vk_image=91; const VkImageAspectFlags aspect_mask=1;
__ASTC_FULL_POST__
    return image_barrier;
}
static VkImageMemoryBarrier AstcLayerPre() {
    const VkImage vk_image=91; const VkImageAspectFlags aspect_mask=1;
__ASTC_LAYER_PRE__
    return barrier;
}
static VkImageMemoryBarrier AstcLayerPost() {
    const VkImage vk_image=91; const VkImageAspectFlags aspect_mask=1;
__ASTC_LAYER_POST__
    return barrier;
}
static void CheckAstc() {
    constexpr u32 writes=VK_ACCESS_SHADER_WRITE_BIT | VK_ACCESS_COLOR_ATTACHMENT_WRITE_BIT |
        VK_ACCESS_DEPTH_STENCIL_ATTACHMENT_WRITE_BIT | VK_ACCESS_TRANSFER_WRITE_BIT;
    constexpr u32 reads=VK_ACCESS_SHADER_READ_BIT | VK_ACCESS_COLOR_ATTACHMENT_READ_BIT |
        VK_ACCESS_DEPTH_STENCIL_ATTACHMENT_READ_BIT | VK_ACCESS_TRANSFER_READ_BIT;
    const auto fresh=AstcFullPre(false);
    assert(fresh.oldLayout==VK_IMAGE_LAYOUT_UNDEFINED && fresh.srcAccessMask==0);
    for (auto pre : {AstcFullPre(true),AstcLayerPre()}) {
        assert(pre.oldLayout==VK_IMAGE_LAYOUT_GENERAL && pre.newLayout==VK_IMAGE_LAYOUT_GENERAL);
        assert(pre.srcAccessMask==writes);
        assert(pre.dstAccessMask==(VK_ACCESS_SHADER_READ_BIT | VK_ACCESS_SHADER_WRITE_BIT));
    }
    for (auto post : {AstcFullPost(),AstcLayerPost()}) {
        assert(post.oldLayout==VK_IMAGE_LAYOUT_GENERAL && post.newLayout==VK_IMAGE_LAYOUT_GENERAL);
        assert(post.srcAccessMask==VK_ACCESS_SHADER_WRITE_BIT && post.dstAccessMask==(reads|writes));
        assert(post.subresourceRange.levelCount==VK_REMAINING_MIP_LEVELS);
        assert(post.subresourceRange.layerCount==VK_REMAINING_ARRAY_LAYERS);
    }
}
struct Image {
    bool initialized{};
    VkImage Handle() const {return 91;}
    VkImageAspectFlags AspectMask() const {return 1;}
__IMAGE_STATE__
};
struct AdmissionScheduler {
    Trace trace{};
    bool reject{};
    unsigned records{};
    void RequestOutsideRenderPassOperationContext(){}
    template<class Fn> void Record(Fn fn) {
        if(reject) throw std::bad_alloc{};
        trace=Trace{};
        fn(vk::CommandBuffer{&trace});
        ++records;
    }
};
struct TextureCacheRuntime {
    AdmissionScheduler scheduler;
    void TransitionImageLayout(Image&);
};
__TRANSITION__
static void QueueAstcTransition(Image& image, AdmissionScheduler& scheduler) {
    const VkPipeline handle=5;
    const VkPipeline* pipeline=&handle;
__ASTC_ADMISSION__
}
static void CheckLayoutAdmission() {
    Image plain{};
    TextureCacheRuntime rt{};
    rt.scheduler.reject=true;
    try {rt.TransitionImageLayout(plain); assert(false);} catch(const std::bad_alloc&){}
    assert(!plain.IsInitialized() && rt.scheduler.records==0);
    rt.scheduler.reject=false;
    rt.TransitionImageLayout(plain);
    assert(plain.IsInitialized() && rt.scheduler.records==1);
    assert(rt.scheduler.trace.pre.oldLayout==VK_IMAGE_LAYOUT_UNDEFINED);
    assert(rt.scheduler.trace.pre_dst & VK_PIPELINE_STAGE_TRANSFER_BIT);
    rt.TransitionImageLayout(plain);
    assert(rt.scheduler.records==1);
    Image astc{};
    AdmissionScheduler sc{};
    sc.reject=true;
    try {QueueAstcTransition(astc,sc);assert(false);} catch(const std::bad_alloc&){}
    assert(!astc.IsInitialized() && sc.records==0);
    sc.reject=false;
    QueueAstcTransition(astc,sc);
    assert(astc.IsInitialized() && sc.trace.pre.oldLayout==VK_IMAGE_LAYOUT_UNDEFINED);
    sc.reject=true;
    try {sc.Record([](vk::CommandBuffer){});assert(false);} catch(const std::bad_alloc&){}
    assert(astc.IsInitialized());
    sc.reject=false;
    QueueAstcTransition(astc,sc);
    assert(sc.trace.pre.oldLayout==VK_IMAGE_LAYOUT_GENERAL);
}
int main() {
    Check(false);
    Check(true);
    CheckImageCopy();
    CheckAstc();
    CheckLayoutAdmission();
    std::puts("F04_NATIVE_VULKAN_UPLOAD_BARRIER_PASS initial=1 reused=1 "
              "mip_layer_range=1 transfer_prior_writes=1 "
               "all_graphics_compute_transfer=1 fragment_vertex_sampling=1 "
              "image_copy_source_and_destination=1 astc_full_and_layer=1 layout_admission_retry=1 "
              "scope=source_extracted_host_mock_command_buffer");
}
""".replace("__SOURCE__",segment).replace("__STAGES__",stage_defs)\
    .replace("__COPY_ARRAYS__",copy_arrays)\
    .replace("__ASTC_FULL_PRE__",full_astc[0]).replace("__ASTC_FULL_POST__",full_astc[1])\
    .replace("__ASTC_LAYER_PRE__",partial_astc[0]).replace("__ASTC_LAYER_POST__",partial_astc[1])\
    .replace("__IMAGE_STATE__",image_state).replace("__TRANSITION__",transition).replace("__ASTC_ADMISSION__",admission)
compiler=shutil.which("clang++-18") or shutil.which("clang++") or shutil.which("g++")
assert compiler,"C++20 compiler required"
with tempfile.TemporaryDirectory(prefix="encore-f04-vk-barriers-") as folder:
    file=Path(folder)/"barrier.cpp"
    file.write_text(cpp)
    for opt in ("-O0","-O2"):
        exe=Path(folder)/("barrier"+opt)
        built=subprocess.run([compiler,"-std=c++20",opt,"-Wall","-Wextra",
            "-Werror","-fsanitize=undefined","-fno-sanitize-recover=all",
            str(file),"-o",str(exe)],capture_output=True,text=True,timeout=70)
        assert built.returncode==0,(opt,built.stderr[-5800:])
        run=subprocess.run([str(exe)],capture_output=True,text=True,timeout=20)
        assert run.returncode==0,(opt,run.stdout,run.stderr[-2800:])
        assert "F04_NATIVE_VULKAN_UPLOAD_BARRIER_PASS" in run.stdout
        print(run.stdout.strip(),opt,flush=True)
print("F04_REAL_GPU_SAMPLING_AND_VULKAN_DRIVER_UNVERIFIED")


# Verify the layout of the actual ASTC push constants and compare the shader
# permutation with the maintained CPU layout for every byte in one GOB.
video=ROOT/"vendor/encore-active/eden/src/video_core"
shader=(video/"host_shaders/astc_decoder.comp").read_text()
cpu=(video/"textures/decoders.cpp").read_text()
def function_body(text, signature):
    assert text.count(signature)==1
    begin=text.index(signature)
    return text[begin:text.index("\n}",begin)+2]

cpu_gob=function_body(cpu,"constexpr u32 NativeGobOffset(")
shader_gob=function_body(shader,"uint SwizzleOffset(uvec2 pos)")
guard="if (native_tiling != 0u) {"
assert shader.count(guard)==1
begin=shader.index(guard)
gpu_layout=shader[begin:shader.index("\n    }",begin)+6]
assert "#ifdef VULKAN\nUNIFORM(7) uint native_tiling;\n#endif" in shader
assert shader.index(guard)<shader.index("offset += swizzle;")
push_structs=[]
for name in ("vk_compute_pass.cpp","vk_compute_pass_cost.cpp"):
    text=(video/"renderer_vulkan"/name).read_text()
    begin=text.index("struct AstcPushConstants {")
    push_structs.append(text[begin:text.index("\n};",begin)+3])
    assert "COMPUTE_PUSH_CONSTANT_RANGE<sizeof(AstcPushConstants)>" in text
    assert ".native_tiling = native_tiling ? 1U : 0U," in text
    assert "params, native_tiling, descriptor_data]" in text
assert push_structs[0]==push_structs[1]
layer=(video/"renderer_vulkan/ns2_astc_assemble_layers.inc").read_text()
assert ".native_tiling = native_tiling ? 1U : 0U," in layer
assert "native_tiling, descriptor_data]" in layer
tiling_cpp=r"""
#include <array>
#include <cassert>
#include <cstddef>
#include <cstdint>
#include <cstdio>
using u32=std::uint32_t;
using uint=u32;
struct uvec2 {uint x,y;};
__CPU_GOB__
__SHADER_GOB__
__PUSH__
static_assert(sizeof(AstcPushConstants)==32);
static_assert(offsetof(AstcPushConstants,native_tiling)==28);
uint ShaderLayout(uint swizzle,uint native_tiling) {
__GPU_LAYOUT__
    return swizzle;
}
int main() {
    std::array<bool,512> seen{}, native_seen{};
    for(uint y=0;y<8;++y) for(uint x=0;x<64;++x) {
        const auto offset=SwizzleOffset({x,y});
        assert(offset<512 && !seen[offset]);
        seen[offset]=true;
        assert(ShaderLayout(offset,0)==offset);
        const auto native=ShaderLayout(offset,1);
        assert(native==NativeGobOffset(offset,true));
        assert(native<512 && !native_seen[native]);
        native_seen[native]=true;
        assert(ShaderLayout(native,1)==offset);
        if(x%16==0) assert(native%16==0);
    }
    std::puts("F04_ASTC_GOB_LAYOUT_PASS bytes=512 modes=2 abi=32 offset=28 GPU_dispatch=unverified");
}
""".replace("__CPU_GOB__",cpu_gob).replace("__SHADER_GOB__",shader_gob)\
    .replace("__PUSH__",push_structs[0]).replace("__GPU_LAYOUT__",gpu_layout)
with tempfile.TemporaryDirectory(prefix="encore-f04-astc-layout-") as folder:
    file=Path(folder)/"tiling.cpp"
    file.write_text(tiling_cpp)
    for opt in ("-O0","-O2"):
        exe=Path(folder)/("tiling"+opt)
        subprocess.run([compiler,"-std=c++20",opt,"-Wall","-Wextra","-Werror",
                        "-fsanitize=undefined","-fno-sanitize-recover=all",
                        str(file),"-o",str(exe)],check=True,timeout=60)
        subprocess.run([str(exe)],check=True,timeout=15)

# Test the production range planner used by the bounded full-array upload.
range_cpp=r"""
#include "astc_layer_batches.h"
#include <cassert>
#include <cstdio>
using namespace Vulkan::Astc;
int main() {
    constexpr std::uint64_t stride=21ull*1024*1024, limit=64ull*1024*1024;
    constexpr std::uint32_t layers=68;
    std::uint64_t bytes=0;
    unsigned batches=0;
    for(std::uint32_t first=0;first<layers;) {
        const auto count=std::min<std::uint32_t>(layers-first,limit/stride);
        const auto r=PlanUploadRange(layers,stride,layers*stride,first,count);
        assert(r && r->first==first && r->count==count);
        assert(r->bytes==count*stride && r->bytes<=limit);
        for(std::uint64_t mip : {0ull,16ull,1024ull}) {
            const auto plan=PlanLayers(0,r->bytes,r->bytes,stride,mip,count,limit,16,65535);
            assert(plan && plan->Range(0)<=r->bytes && plan->Offset(0)==mip);
        }
        bytes+=r->bytes;
        first+=r->count;
        ++batches;
    }
    assert(bytes==layers*stride && batches==23);
    assert(PlanUploadRange(1,0,16,0,0)->bytes==16);
    assert(!PlanUploadRange(layers,stride,layers*stride,layers,1));
    assert(!PlanUploadRange(layers,stride,layers*stride,67,2));
    assert(!PlanUploadRange(layers,stride,layers*stride,1,0));
    assert(!PlanUploadRange(layers,stride,layers*stride-1,0,2));
    assert(!PlanUploadRange(0,stride,0,0,0));
    for(std::uint32_t n=1;n<80;++n)
        for(std::uint32_t first=0;first<n;++first)
            for(std::uint32_t count=1;count<=n-first;++count) {
                const auto r=PlanUploadRange(n,64,n*64,first,count);
                assert(r && r->first==first && r->count==count && r->bytes==64*count);
            }
    std::puts("F04_ASTC_STAGING_RANGE_PASS batches=23 max_request=64MiB GPU_dispatch=unverified");
}
"""
with tempfile.TemporaryDirectory(prefix="encore-f04-astc-range-") as folder:
    file=Path(folder)/"range.cpp"
    file.write_text(range_cpp)
    for opt in ("-O0","-O2"):
        exe=Path(folder)/("range"+opt)
        subprocess.run([compiler,"-std=c++20",opt,"-Wall","-Wextra","-Werror",
                        "-fsanitize=undefined","-fno-sanitize-recover=all",
                        "-I",str(ROOT/"vendor/encore-active/eden/src/video_core/renderer_vulkan"),
                        str(file),"-o",str(exe)],check=True,timeout=60)
        subprocess.run([str(exe)],check=True,timeout=15)


# Bounded ASTC has a single submission/completion owner. The cache's Finish
# submits recorded commands and waits before reusing the staging allocation.
# Legacy whole-image behavior and the partial-dirty API remain unchanged.
for name, legacy in (
    ("vk_compute_pass.cpp", "scheduler.Finish();"),
):
    source=(base/name).read_text()
    method=function_body(source, "void ASTCDecoderPass::Assemble(")
    assert method.count(legacy)==1, name
    gate=method.index("if (layer_count == 0)")
    assert gate < method.index(legacy), name
    assert legacy in method[gate:method.index("}",gate)], name

# PS5-native whole-image decodes queue into the current command buffer and
# share one host submit (Lichii #3707). TickFrame flushes whatever present did
# not already submit.
astc_source=(base/"vk_compute_pass_cost.cpp").read_text()
assert "constexpr u32 ASTC_FLUSH_BATCH = 8;" in astc_source
assert "constexpr size_t MAX_QUEUED_ASTC_BYTES = size_t{16} << 20;" in astc_source
method=function_body(astc_source, "void ASTCDecoderPass::Assemble(")
assert "scheduler.Flush();" not in method
assert "scheduler.Finish();" not in method
gate=method.index("if (layer_count == 0)")
tail=method[gate:method.index("}",gate)]
assert tail.index("++queued_decodes;")<tail.index("queued_bytes += map.mapped_span.size();")<tail.index("SubmitQueuedDecodes();")
assert "if (queued_decodes >= ASTC_FLUSH_BATCH || queued_bytes >= MAX_QUEUED_ASTC_BYTES) {" in tail
submit=function_body(astc_source, "void ASTCDecoderPass::SubmitQueuedDecodes(")
assert submit.count("scheduler.Flush();")==1
assert submit.index("queued_decodes = 0;")<submit.index("scheduler.Flush();")
assert submit.index("queued_bytes = 0;")<submit.index("scheduler.Flush();")
assert submit.index("VulkanTimer(12)")<submit.index("scheduler.Flush();")
pending=function_body(astc_source, "void ASTCDecoderPass::FlushPending(")
assert "scheduler.Flush();" not in pending
assert "if (queued_decodes == 0) {" in pending
assert pending.index("queued_decodes == 0")<pending.index("!scheduler.RecordedSinceSubmit()")<pending.index("SubmitQueuedDecodes();")
assert pending.count("SubmitQueuedDecodes();")==1
header=(base/"vk_compute_pass.h").read_text()
for token in ("void FlushPending();", "void SubmitQueuedDecodes();",
              "u32 queued_decodes{};", "size_t queued_bytes{};"):
    assert header.count(token)==1, token
runtime=(base/"vk_texture_cache_cost.cpp").read_text()
tick=function_body(runtime, "void TextureCacheRuntime::TickFrame()")
assert tick.count("astc_decoder_pass->FlushPending();")==1
assert tick.index("if (astc_decoder_pass) {")<tick.index("astc_decoder_pass->FlushPending();")<tick.index("#ifdef PS5_NATIVE")
print("F04_ASTC_BATCH_SUBMIT_SOURCE_PASS")
cache=(video/"texture_cache"/"texture_cache.h").read_text()
begin=cache.index("bool bounded_astc_upload = false;")
end=cache.index("bounded_astc_upload = true;",begin)
bounded=cache[begin:end]
assert bounded.count("runtime.Finish();")==1
assert bounded.index("runtime.AccelerateImageUpload(")<bounded.index("runtime.Finish();")<bounded.index("first += count;")
print("F04_ASTC_RANGE_SINGLE_COMPLETION_SOURCE_PASS")
