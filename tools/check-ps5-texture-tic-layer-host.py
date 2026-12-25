#!/usr/bin/env python3
"""F04: source-selected TIC view bounds, missing layers and native patch replay."""
from pathlib import Path
import shutil
import subprocess
import tempfile

root = Path(__file__).resolve().parents[1]
pinned = (root / "vendor/sources/eden/src/video_core/texture_cache/texture_cache.h").read_text()
shipping = (root / "vendor/encore-active/eden/src/video_core/texture_cache/texture_cache.h").read_text()
native = (root / "vendor/encore-active/eden/src/video_core/texture_cache/texture_cache.h").read_text()
generator = (root / "tools/prepare-vulkan-port.py").read_text()
installer = (root / "tools/apply-eden-backports.sh").read_text()
patch = root / "headless/backports/eden-ps5-texture-tic-layer-bounds.patch"
cmake = (root / "headless/vulkan.cmake").read_text()
assert "vulkan-cache" in cmake and "target_include_directories(video_core BEFORE PUBLIC" in cmake
assert 'apply_one "$root/headless/backports/eden-ps5-texture-tic-layer-bounds.patch"' in installer
assert "F04 native TIC layer view safety" in generator

def method(source: str) -> str:
    start = source.index("ImageViewId TextureCache<P>::CreateImageView(")
    return source[start:source.index("\ntemplate <class P>", start)]

selected = method(shipping)
assert method(native) == selected, "shipping/native TIC view logic drift"
assert selected in generator, "generator does not reconstruct selected native method"
assert selected.count("#ifdef PS5_NATIVE") == 2
assert selected.count("static_cast<u64>(config.BaseLayer()) * info.layer_stride") == 1
assert selected.index("if (layer_offset > config.Address())") < selected.index(
    "FindOrInsertImage(info, image_gpu_addr)")
assert selected.index("if (!base)") < selected.index("FindOrEmplaceImageView(image_id, view_info)")
assert selected.count("const SubresourceBase base = image.TryFindBase(config.Address()).value();") == 1

patch_text = patch.read_text()
for marker in ("static_cast<u64>(config.BaseLayer()) * info.layer_stride",
               "if (layer_offset > config.Address())",
               "if (!base)"):
    assert marker in patch_text and marker in selected, marker
print("ENCORE_F04_TIC_CANONICAL_OWNER_PASS")


fixture = r"""
#include <array>
#include <cassert>
#include <cstdint>
#include <optional>
using u32=std::uint32_t;
using u64=std::uint64_t;
using GPUVAddr=u64;
using ImageId=u32;
using ImageViewId=u32;
constexpr ImageViewId NULL_IMAGE_VIEW_ID=0;
#define ASSERT(x) assert(x)
enum class ImageType { Buffer, Texture };
enum class PixelFormat { Invalid, RGBA8Unorm };
enum class ImageViewFlagBits : u32 { Strong=1 };
enum class ImageFlagBits : u32 { Strong=1 };
struct Flags {
    u32 val{};
    template<class T> Flags& operator|=(T x) {val|=static_cast<u32>(x);return *this;}
};
struct TICEntry {
    GPUVAddr address{};
    u32 layer{};
    u32 stride{};
    ImageType type=ImageType::Texture;
    PixelFormat format=PixelFormat::RGBA8Unorm;
    u32 layer_base_0_2{};
    u32 layer_base_3_7{};
    u32 layer_base_8_10{};
    GPUVAddr Address() const {return address;}
    u32 BaseLayer() const {return layer;}
};
inline TICEntry TextureViewHeader(TICEntry entry,bool native) {
    if(native) {
        entry.layer_base_0_2=0;
        entry.layer_base_3_7=0;
        entry.layer_base_8_10=0;
    }
    return entry;
}
struct ImageInfo {
    PixelFormat format;
    ImageType type;
    u32 layer_stride{};
    explicit ImageInfo(const TICEntry& tic)
        :format(tic.format),type(tic.type),layer_stride(tic.stride){}
};
struct ImageViewInfo {
    u32 layer{};
    ImageViewInfo(const TICEntry&,u32 x):layer(x){}
};
struct SubresourceBase {u32 level{},layer{};};
struct ImageBase {
    Flags flags{};
    bool mapped=true;
    std::optional<SubresourceBase> TryFindBase(GPUVAddr) const {
        if(!mapped)return std::nullopt;
        return SubresourceBase{0,4};
    }
};
struct ImageViewBase {Flags flags{};};
struct Runtime {};
struct ViewTable {
    std::array<ImageViewBase,8> items{};
    int inserts{};
    ImageViewId insert(Runtime&,const ImageInfo&,const ImageViewInfo&,GPUVAddr) {
        ++inserts;return 3;
    }
    ImageViewBase& operator[](ImageViewId id) {return items.at(id);}
};
struct GpuMemory {
    bool native=false;
    bool UsesNativeTiling() const {return native;}
};
template<class P> struct TextureCache {
    GpuMemory gpu_mem{};
    GpuMemory* gpu_memory=&gpu_mem;
    Runtime runtime{};
    ViewTable slot_image_views{};
    std::array<ImageBase,8> slot_images{};
    bool allow_image=true;
    GPUVAddr last_gpu_addr{};
    int find_calls{};
    ImageId FindOrInsertImage(const ImageInfo&,GPUVAddr a) {
        ++find_calls;
        last_gpu_addr=a;
        return allow_image?1:0;
    }
    ImageViewId FindOrEmplaceImageView(ImageId id,const ImageViewInfo&) {
        assert(id==1);return 2;
    }
    ImageViewId CreateImageView(const TICEntry& config);
};
""" + "\ntemplate<class P>\n" + selected + r"""
int main() {
    TextureCache<int> cache;
    const TICEntry normal{0x20000,2,0x1000,ImageType::Texture};
    assert(cache.CreateImageView(normal)==2);
    assert(cache.last_gpu_addr==0x1e000);
    assert(cache.slot_images[1].flags.val==1);
    assert(cache.slot_image_views[2].flags.val==1);
    const TICEntry buffer{0x30000,0,0,ImageType::Buffer};
    const int before=cache.find_calls;
    assert(cache.CreateImageView(buffer)==3 && cache.find_calls==before);
    // 65536 * 65536 = 4 GiB: upstream used to truncate the layer offset.
    const TICEntry huge{0x400001000ULL,65536,65536,ImageType::Texture};
    assert(cache.CreateImageView(huge)==2);
#ifdef PS5_NATIVE
    assert(cache.last_gpu_addr==0x300001000ULL);
#else
    assert(cache.last_gpu_addr==0x400001000ULL);
#endif
    cache.allow_image=false;
    assert(cache.CreateImageView(normal)==NULL_IMAGE_VIEW_ID);
    cache.allow_image=true;
#ifdef PS5_NATIVE
    const int called=cache.find_calls;
    assert(cache.CreateImageView({0x1000,2,0x1000,ImageType::Texture})
           ==NULL_IMAGE_VIEW_ID);
    assert(cache.find_calls==called);
    cache.slot_images[1].mapped=false;
    assert(cache.CreateImageView(normal)==NULL_IMAGE_VIEW_ID);
    cache.slot_images[1].mapped=true;
    assert(cache.CreateImageView(normal)==2);
#endif
}
"""
compilers=list(dict.fromkeys(filter(None,(
    shutil.which("clang++"),shutil.which("g++"),shutil.which("c++")))))
assert compilers, "C++20 compiler required"
with tempfile.TemporaryDirectory(prefix="encore-tic-host-") as tmp:
    cpp=Path(tmp)/"tic.cpp"
    cpp.write_text(fixture)
    for compiler in compilers:
        for opt in ("-O0","-O2"):
            for label, defines in (("ps5",["-DPS5_NATIVE"]),("upstream",[])):
                exe=Path(tmp)/(Path(compiler).name+opt+label)
                built=subprocess.run(
                    [compiler,"-std=c++20",opt,"-Wall","-Wextra","-Werror",
                     "-fsanitize=undefined","-fno-sanitize-recover=all",
                     *defines,str(cpp),"-o",str(exe)],
                    capture_output=True,text=True,timeout=50)
                assert built.returncode==0,(compiler,opt,label,built.stderr[-5000:])
                ran=subprocess.run([str(exe)],capture_output=True,text=True,timeout=15)
                assert ran.returncode==0,(compiler,opt,label,ran.stderr[-5000:])
                print("ENCORE_F04_TIC_LAYER_PASS",Path(compiler).name,opt,label)


# Compile the actual image-base resolver alongside the TIC witness, with the
# existing u32 guest-size ABI and the real full-width helper. No GPU is mocked
# into reporting an image; these are address/subresource contract assertions.
base_source = (root / "vendor/encore-active/eden/src/video_core/texture_cache/image_base.cpp").read_text()
base_cmake = (root / "vendor/encore-active/eden/src/video_core/CMakeLists.txt").read_text()
assert "texture_cache/image_base.cpp" in base_cmake
helper_start = base_source.index("[[nodiscard]] std::pair", base_source.index("/// Returns the base layer"))
helper = base_source[helper_start:base_source.index("\n[[nodiscard]] bool ValidateLayers", helper_start)]
resolver_start = base_source.index("std::optional<SubresourceBase> ImageBase::TryFindBase(")
resolver = base_source[resolver_start:base_source.index("\nImageViewId ImageBase::FindView", resolver_start)]
base_fixture = r"""
#include <algorithm>
#include <array>
#include <cassert>
#include <cstdint>
#include <optional>
#include <utility>
#include <vector>
using u32=std::uint32_t;
using u64=std::uint64_t;
using s32=std::int32_t;
using GPUVAddr=u64;
enum class ImageType { e2D, e3D };
struct ImageInfo {
    ImageType type=ImageType::e2D;
    u32 layer_stride=0x1000;
    struct {s32 levels=2, layers=3;} resources;
};
struct SubresourceBase {s32 level{}, layer{};};
struct ImageBase {
    ImageInfo info;
    u32 guest_size_bytes=0x3000;
    GPUVAddr gpu_addr=0x100000;
    std::array<u32,16> mip_level_offsets{0,0x800};
    std::vector<u32> slice_offsets;
    std::vector<SubresourceBase> slice_subresources;
    std::optional<SubresourceBase> TryFindBase(GPUVAddr) const noexcept;
};
""" + helper + resolver + r"""
int main() {
    ImageBase image;
    const auto base=image.gpu_addr;
    auto first=image.TryFindBase(base);
    assert(first && first->layer==0 && first->level==0);
    auto mip=image.TryFindBase(base+0x1800);
    assert(mip && mip->layer==1 && mip->level==1);
    auto last=image.TryFindBase(base+0x2800);
    assert(last && last->layer==2 && last->level==1);
    assert(!image.TryFindBase(base-1));
    assert(!image.TryFindBase(base+0x3000));
    assert(!image.TryFindBase(base+0x100));
    assert(!image.TryFindBase(base+(1ULL<<32)));
    assert(!image.TryFindBase(base+(1ULL<<32)+0x1800));
    image.guest_size_bytes=0x4000;
    assert(!image.TryFindBase(base+0x3000)); // layer count is exclusive
    image.info.resources.layers=0;
    assert(!image.TryFindBase(base));
    image.info.resources.layers=3;
    for (s32 invalid : {s32{-1}, s32{0}, static_cast<s32>(image.mip_level_offsets.size()+1)}) {
        image.info.resources.levels=invalid;
        assert(!image.TryFindBase(base));
    }
    image.info.resources.levels=static_cast<s32>(image.mip_level_offsets.size());
    assert(image.TryFindBase(base));
    image.info.resources.levels=2;
    image.info.layer_stride=0x40000000;
    image.guest_size_bytes=0xc0000000;
    auto wide=image.TryFindBase(base+0x80000800ULL);
    assert(wide && wide->layer==2 && wide->level==1);
    image.info.layer_stride=0;
    image.guest_size_bytes=0x1000;
    auto single=image.TryFindBase(base+0x800);
    assert(single && single->layer==0 && single->level==1);
    image.guest_size_bytes=0;
    assert(!image.TryFindBase(base));
    image.info.type=ImageType::e3D;
    image.guest_size_bytes=0x2000;
    image.slice_offsets={0,0x1000};
    image.slice_subresources={{0,0},{1,2}};
    auto slice=image.TryFindBase(base+0x1000);
    assert(slice && slice->level==1 && slice->layer==2);
    assert(!image.TryFindBase(base+0x2000));
    assert(!image.TryFindBase(base+(1ULL<<32)+0x1000));
    image.slice_subresources.resize(1);
    assert(!image.TryFindBase(base+0x1000));
    image.slice_subresources.push_back({2,0});
    assert(!image.TryFindBase(base+0x1000));
    image.slice_subresources[1]={1,-1};
    assert(!image.TryFindBase(base+0x1000));
    image.slice_subresources[1]={1,2};
    assert(image.TryFindBase(base+0x1000));
}
"""
with tempfile.TemporaryDirectory(prefix="encore-subresource-host-") as tmp:
    cpp=Path(tmp)/"subresource.cpp"
    cpp.write_text(base_fixture)
    for compiler in compilers:
        for opt in ("-O0","-O2"):
            exe=Path(tmp)/(Path(compiler).name+opt)
            built=subprocess.run(
                [compiler,"-std=c++20",opt,"-Wall","-Wextra","-Werror",
                 "-fsanitize=undefined","-fno-sanitize-recover=all",
                 str(cpp),"-o",str(exe)],
                capture_output=True,text=True,timeout=50)
            assert built.returncode==0,(compiler,opt,built.stderr[-5000:])
            ran=subprocess.run([str(exe)],capture_output=True,text=True,timeout=15)
            assert ran.returncode==0,(compiler,opt,ran.stderr[-5000:])
            print("ENCORE_F04_REAL_SUBRESOURCE_RANGE_PASS",Path(compiler).name,opt)

# Verify the actual early blit admission fragment, with only image/address
# lookup substituted. The real Fermi2D caller owns the software fallback.
cache_source = (root / "vendor/encore-active/eden/src/video_core/texture_cache/texture_cache.h").read_text()
blit_start = cache_source.index("bool TextureCache<P>::BlitImage(")
gate_start = cache_source.index("    const auto src_base = slot_images[src_id].TryFindBase(src.Address());", blit_start)
gate_end = cache_source.index("    PrepareImage(src_id, false, false);", gate_start)
gate = cache_source[gate_start:gate_end]
blit_fixture = r"""
#include <cassert>
#include <optional>
struct Surface { int addr; int Address() const { return addr; } };
struct Image { bool valid; int address; std::optional<int> TryFindBase(int a) const {
    if (!valid || a != address) return std::nullopt;
    return a;
} };
bool Admit(Image (&slot_images)[2], Surface src, Surface dst, int& prepared) {
    constexpr int src_id=0, dst_id=1;
""" + gate + r"""
    ++prepared;
    return true;
}
int main() {
    Image images[2]={{true,1},{true,2}};
    int prepared=0;
    assert(Admit(images,{1},{2},prepared) && prepared==1);
    images[0].valid=false;
    assert(!Admit(images,{1},{2},prepared) && prepared==1);
    images[0].valid=true;
    images[1].valid=false;
    assert(!Admit(images,{1},{2},prepared) && prepared==1);
    images[1].valid=true;
    assert(!Admit(images,{1},{3},prepared) && prepared==1);
    assert(Admit(images,{1},{2},prepared) && prepared==2);
}
"""
with tempfile.TemporaryDirectory(prefix="encore-blit-admission-host-") as tmp:
    cpp=Path(tmp)/"blit.cpp"
    cpp.write_text(blit_fixture)
    for compiler in compilers:
        for opt in ("-O0","-O2"):
            exe=Path(tmp)/(Path(compiler).name+opt)
            subprocess.run([compiler,"-std=c++20",opt,"-Wall","-Wextra","-Werror",
                            "-fsanitize=undefined","-fno-sanitize-recover=all",
                            str(cpp),"-o",str(exe)],check=True,timeout=50)
            subprocess.run([str(exe)],check=True,timeout=15)
            print("ENCORE_F04_BLIT_ADMISSION_PASS",Path(compiler).name,opt)
