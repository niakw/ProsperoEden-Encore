#!/usr/bin/env python3
"""F07 BCn 3D batch layout and publication must match in both maintained owners."""
from pathlib import Path
import shutil
import subprocess
import tempfile
root=Path(__file__).resolve().parents[1]
src=(root/"vendor/encore-active/eden/src/video_core/renderer_vulkan/vk_compute_pass_cost.cpp").read_text()
gen=(root/"tools/prepare-vulkan-port.py").read_text()
begin=src.index("void BlockLinearUnswizzle3DPass::UnswizzleChunk(")
method=src[begin:src.index("\n} // namespace Vulkan",begin)]
host=(root/"vendor/encore-active/eden/src/video_core/renderer_vulkan/vk_compute_pass.cpp").read_text()
host_begin=host.index("void BlockLinearUnswizzle3DPass::UnswizzleChunk(")
host_method=host[host_begin:host.index("\n} // namespace Vulkan",host_begin)]
anchor="        // Initialized images are in GENERAL"
assert method[method.index(anchor):]==host_method[host_method.index(anchor):]
predicate="const bool was_initialized = image.initialized;"
commit_state="""if (dst_image != VK_NULL_HANDLE && out_buffer != VK_NULL_HANDLE) {
        image.initialized = true;
    }"""
for owner in (method,host_method):
    assert owner.count(predicate)==1 and owner.count(commit_state)==1
    assert owner.index(predicate)<owner.index("scheduler.Record(")
    assert owner.index(commit_state)>owner.rindex("    });")
    assert "z_start == 0" not in owner
# The ordinary upload helpers must also publish identical scopes.
def upload_helper(name):
    text=(root/"vendor/encore-active/eden/src/video_core/renderer_vulkan"/name).read_text()
    start=text.index("void CopyBufferToImage(vk::CommandBuffer cmdbuf")
    return text[start:text.index("\n[[nodiscard]] VkImageBlit MakeImageBlit",start)]
upload=upload_helper("vk_texture_cache_cost.cpp")
assert upload==upload_helper("vk_texture_cache.cpp")
assert upload.count("vk::PIPELINE_STAGE_GRAPHICS_COMPUTE_TRANSFER")==2
assert "VK_ACCESS_TRANSFER_WRITE_BIT;" in upload
assert "VK_ACCESS_TRANSFER_READ_BIT;" in upload
def initializer(token):
    pos=method.index(token)
    end=method.index("        };",pos)+len("        };")
    return method[pos:end]
pre=initializer("const VkImageMemoryBarrier pre_barrier{")
post=initializer("const VkImageMemoryBarrier post_barrier{")
assert "F07 preserve native BCn 3D image layout between GPU batches" in gen
assert "F07 synchronize native BCn 3D reused image before transfer" in gen
assert "F07 avoid all commands source barrier for first native BCn3D batch" in gen
assert "VK_IMAGE_LAYOUT_GENERAL" in pre
assert "VK_IMAGE_LAYOUT_GENERAL" in post
assert method.index("VK_PIPELINE_STAGE_ALL_COMMANDS_BIT") < method.index(
    "VK_PIPELINE_STAGE_TRANSFER_BIT,\n            0,\n            nullptr, buffer_barrier, pre_barrier")
# Compile the exact source-selected arguments, not a separately invented
# equivalent. Both owners were compared above, including the post-copy call.
barrier_start=method.index("cmdbuf.PipelineBarrier(", method.index("Single barrier handles both buffer and image."))
stage_src=method[barrier_start:]
stage_fragment=stage_src[stage_src.index("was_initialized ?"):stage_src.index(",\n            VK_PIPELINE_STAGE_TRANSFER_BIT,")]+";"
post_src=method[method.index("cmdbuf.PipelineBarrier(",method.index("const VkImageMemoryBarrier post_barrier{")):]
post_stage=post_src.split("VK_PIPELINE_STAGE_TRANSFER_BIT,",1)[1].split(",",1)[0].strip()
assert post_stage=="vk::PIPELINE_STAGE_GRAPHICS_COMPUTE_TRANSFER"
wrapper=(root/"vendor/encore-active/eden/src/video_core/vulkan_common/vulkan_wrapper.h").read_text()
stage_defs=wrapper[wrapper.index("inline constexpr VkPipelineStageFlags PIPELINE_STAGE_GRAPHICS_COMPUTE ="):wrapper.index("inline constexpr VkPipelineStageFlags PIPELINE_STAGE_GRAPHICS_COMPUTE_TRANSFER_HOST =")]

for wf in (".github/workflows/encore-core-fast-gate.yml",
           ".github/workflows/encore-core-preflight.yml"):
    assert "python3 -B tools/check-ps5-f07-bcn-image-layout-chain-host.py" in (root/wf).read_text()
cpp=r"""
#include <cassert>
#include <cstdint>
using VkAccessFlags=std::uint32_t;
using VkPipelineStageFlags=std::uint32_t;
constexpr VkPipelineStageFlags VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT=0x10;
constexpr VkPipelineStageFlags VK_PIPELINE_STAGE_ALL_COMMANDS_BIT=0x100;
constexpr VkPipelineStageFlags VK_PIPELINE_STAGE_ALL_GRAPHICS_BIT=0x200;
constexpr VkPipelineStageFlags VK_PIPELINE_STAGE_TRANSFER_BIT=0x400;
namespace vk {
""" + stage_defs + r"""
}
using VkImage=std::uint64_t;
using VkImageAspectFlags=std::uint32_t;
struct SubresourceRange { VkImageAspectFlags aspect; int mip; int levels; int layer; int layers; };
struct VkImageMemoryBarrier {
    int sType; const void* pNext; VkAccessFlags srcAccessMask;
    VkAccessFlags dstAccessMask; int oldLayout; int newLayout;
    std::uint32_t srcQueueFamilyIndex, dstQueueFamilyIndex;
    VkImage image; SubresourceRange subresourceRange;
};
constexpr int VK_STRUCTURE_TYPE_IMAGE_MEMORY_BARRIER=1;
constexpr unsigned VK_ACCESS_TRANSFER_WRITE_BIT=0x1;
constexpr unsigned VK_ACCESS_SHADER_READ_BIT=0x2;
constexpr unsigned VK_ACCESS_SHADER_WRITE_BIT=0x4;
constexpr unsigned VK_ACCESS_TRANSFER_READ_BIT=0x20;
[[maybe_unused]] constexpr unsigned VK_ACCESS_MEMORY_READ_BIT=0x8;
[[maybe_unused]] constexpr unsigned VK_ACCESS_MEMORY_WRITE_BIT=0x10;
constexpr int VK_IMAGE_LAYOUT_UNDEFINED=0;
constexpr int VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL=1;
constexpr int VK_IMAGE_LAYOUT_GENERAL=2;
constexpr std::uint32_t VK_QUEUE_FAMILY_IGNORED=~std::uint32_t{};
VkPipelineStageFlags SrcStage(bool was_initialized) {
    const VkPipelineStageFlags stage =
""" + stage_fragment + r"""
    return stage;
}
VkPipelineStageFlags PostStage() { return """ + post_stage + r"""; }
VkImageMemoryBarrier Pre(bool was_initialized) {
    const VkImage dst_image=55;
    const VkImageAspectFlags aspect=7;
""" + pre + r"""
    return pre_barrier;
}
VkImageMemoryBarrier Post() {
    const VkImage dst_image=55;
    const VkImageAspectFlags aspect=7;
""" + post + r"""
    return post_barrier;
}
struct ImageState { bool initialized{}; };
bool QueueChunk(ImageState& image, bool accepted, VkImage dst_image, VkImage out_buffer) {
    constexpr VkImage VK_NULL_HANDLE=0;
""" + predicate + r"""
    if (accepted) {
""" + commit_state + r"""
    }
    return was_initialized;
}
int main() {
    ImageState image{};
    assert(!QueueChunk(image,false,55,66) && !image.initialized);
    assert(!QueueChunk(image,true,0,66) && !image.initialized);
    assert(!QueueChunk(image,true,55,0) && !image.initialized);
    assert(!QueueChunk(image,true,55,66) && image.initialized);
    // Both a subsequent Z batch and a restarted Z=0 upload share GENERAL.
    assert(QueueChunk(image,true,55,66) && image.initialized);
    assert(QueueChunk(image,false,55,66) && image.initialized);
    auto first=Pre(false);
    auto next=Pre(true);
    const auto post=Post();
    assert(SrcStage(false)==VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT);
    assert(SrcStage(true)==VK_PIPELINE_STAGE_ALL_COMMANDS_BIT);
    assert(PostStage()==(VK_PIPELINE_STAGE_ALL_GRAPHICS_BIT |
                         VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT |
                         VK_PIPELINE_STAGE_TRANSFER_BIT));
    assert(first.oldLayout==VK_IMAGE_LAYOUT_UNDEFINED);
    assert(first.srcAccessMask==0);
    assert(first.newLayout==VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL);
    assert(post.oldLayout==VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL);
    assert(post.newLayout==VK_IMAGE_LAYOUT_GENERAL);
    assert(post.srcAccessMask==VK_ACCESS_TRANSFER_WRITE_BIT);
    assert(next.oldLayout==post.newLayout);
    assert((next.srcAccessMask & VK_ACCESS_MEMORY_WRITE_BIT)!=0);
    assert((next.srcAccessMask & VK_ACCESS_MEMORY_READ_BIT)!=0);
    assert(post.dstAccessMask==(VK_ACCESS_SHADER_READ_BIT | VK_ACCESS_SHADER_WRITE_BIT |
                               VK_ACCESS_TRANSFER_READ_BIT | VK_ACCESS_TRANSFER_WRITE_BIT));
    assert(next.newLayout==VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL);
    assert(next.image==post.image);
}
"""
compiler=shutil.which("clang++-18") or shutil.which("clang++") or shutil.which("g++")
assert compiler
with tempfile.TemporaryDirectory(prefix="f07-bcn-layout-") as td:
    path=Path(td)/"layout.cpp"
    path.write_text(cpp)
    for native in (True,False):
        for opt in ("-O0","-O2"):
            out=Path(td)/(("ps5" if native else "desktop")+opt[1:])
            cmd=[compiler,"-std=c++20",opt,"-Wall","-Wextra","-Werror",
                 "-fsanitize=undefined","-fno-sanitize-recover=all",
                 *(['-DPS5_NATIVE=1'] if native else []),str(path),"-o",str(out)]
            b=subprocess.run(cmd,capture_output=True,text=True,timeout=45)
            assert b.returncode==0,(native,opt,b.stderr[-4000:])
            t=subprocess.run([str(out)],capture_output=True,text=True,timeout=10)
            assert t.returncode==0,(native,opt,t.stderr[-3000:])
print("F07_BCN3D_LAYOUT_CHAIN_PASS fresh_undefined=1 reused_general=1 restart_general=1 rejected_state_preserved=1 post_general=1 fresh_compute_only=1 reused_all_commands_both=1 post_all_graphics_compute_transfer=1 matching_owners=1 O0=1 O2=1 UBSan=1")
