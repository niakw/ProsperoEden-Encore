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
using u32=std::uint32_t;
using VkBuffer=std::uint64_t;
using VkImage=std::uint64_t;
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
int main() {
    Check(false);
    Check(true);
    CheckImageCopy();
    CheckAstc();
    std::puts("F04_NATIVE_VULKAN_UPLOAD_BARRIER_PASS initial=1 reused=1 "
              "mip_layer_range=1 transfer_prior_writes=1 "
               "all_graphics_compute_transfer=1 fragment_vertex_sampling=1 "
              "image_copy_source_and_destination=1 astc_full_and_layer=1 "
              "scope=source_extracted_host_mock_command_buffer");
}
""".replace("__SOURCE__",segment).replace("__STAGES__",stage_defs)\
    .replace("__COPY_ARRAYS__",copy_arrays)\
    .replace("__ASTC_FULL_PRE__",full_astc[0]).replace("__ASTC_FULL_POST__",full_astc[1])\
    .replace("__ASTC_LAYER_PRE__",partial_astc[0]).replace("__ASTC_LAYER_POST__",partial_astc[1])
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
