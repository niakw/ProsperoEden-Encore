#!/usr/bin/env python3
"""R428 source oracle: Boost small_vector and bounded ASTC recompression scratch."""
from pathlib import Path
import shutil
import subprocess
import tempfile
root = Path(__file__).resolve().parents[1]
cmake = (root / "headless/CMakeLists.txt").read_text()
# R428's texture header is now compiled from the versioned active fork.
# Preserve the exact original header + Boost-version declaration instead of
# preserving an obsolete generated-file assertion.
active_header = (root / "vendor/encore-active/eden/src/video_core/texture_cache/util.h").read_text()
original_header = (root / "vendor/sources/eden/src/video_core/texture_cache/util.h").read_text()
expected_header = original_header.replace(
    "#include <boost/container/small_vector.hpp>",
    "#include <boost/container/small_vector.hpp>\n#include <boost/version.hpp>")
for old, new in (
    ("using LevelArray = std::array<u32, MAX_MIP_LEVELS>;",
     "using LevelArray = std::array<u64, MAX_MIP_LEVELS>;"),
    ("[[nodiscard]] u32 CalculateGuestSizeInBytes(const ImageInfo& info) noexcept;",
     "[[nodiscard]] bool IsImageSizeSupported(const ImageInfo& info) noexcept;\n\n"
     "[[nodiscard]] u64 CalculateGuestSizeInBytes(const ImageInfo& info) noexcept;"),
    ("[[nodiscard]] u32 CalculateUnswizzledSizeBytes(const ImageInfo& info) noexcept;",
     "[[nodiscard]] u64 CalculateUnswizzledSizeBytes(const ImageInfo& info) noexcept;"),
    ("[[nodiscard]] u32 CalculateConvertedSizeBytes(const ImageInfo& info) noexcept;",
     "[[nodiscard]] u64 CalculateConvertedSizeBytes(const ImageInfo& info) noexcept;"),
    ("[[nodiscard]] u32 CalculateLayerStride(const ImageInfo& info) noexcept;",
     "[[nodiscard]] u64 CalculateLayerStride(const ImageInfo& info) noexcept;"),
    ("[[nodiscard]] u32 CalculateLayerSize(const ImageInfo& info) noexcept;",
     "[[nodiscard]] u64 CalculateLayerSize(const ImageInfo& info) noexcept;"),
    ("[[nodiscard]] boost::container::small_vector<u32, 16> CalculateSliceOffsets(const ImageInfo& info);",
     "[[nodiscard]] boost::container::small_vector<u64, 16> CalculateSliceOffsets(const ImageInfo& info);"),
    ("[[nodiscard]] u32 MapSizeBytes(const ImageBase& image);",
     "[[nodiscard]] u64 MapSizeBytes(const ImageBase& image);"),
):
    assert expected_header.count(old) == 1, old
    expected_header = expected_header.replace(old, new, 1)
assert active_header == expected_header
assert '#include <boost/version.hpp>' in active_header
assert 'target_include_directories(video_core BEFORE PRIVATE "${EDEN_SMALL_VECTOR_ROOT}")' in cmake
assert 'file(READ "${PROJECT_SOURCE_DIR}/src/video_core/texture_cache/util.h"' not in cmake
assert 'file(READ "${PROJECT_SOURCE_DIR}/src/video_core/texture_cache/util.cpp"' not in cmake
assert 'set(EDEN_MAINTAINED_TEXTURE_UTIL' in cmake
assert 'Pinned Eden ASTC ConvertImage changed; requalify R428' not in cmake
astc = (root / "vendor/encore-active/eden/src/video_core/texture_cache/util.cpp").read_text()
# Logging was moved to the maintained versioned unit. Keep R428's
# bounded-flush semantics and assert exact pinned-source transformation parity,
# instead of requiring the removed configure-time CMake generator.
logging = (root / "vendor/encore-active/eden/src/common/logging.cpp").read_text()
original_logging = (root / "vendor/sources/eden/src/common/logging.cpp").read_text()
assert 'file(READ "${PROJECT_SOURCE_DIR}/src/common/logging.cpp"' not in cmake
assert 'set(EDEN_MAINTAINED_LOGGING ' in cmake
assert 'list(APPEND eden_common_sources "${EDEN_MAINTAINED_LOGGING}")' in cmake
assert 'get_target_property(eden_common_sources common SOURCES)' in cmake
assert 'list(REMOVE_ITEM eden_common_sources "logging.cpp")' in cmake
assert 'flush_now - error_flushed_ms.load(std::memory_order_relaxed) >= 100' in logging
assert 'write_limit_exceeded ||' in logging
assert original_logging.count("            file->Flush();") >= 1
assert logging.count("            file->Flush();") >= 1
assert "std::atomic<long long> error_flushed_ms{-1000};" in logging
assert 'const u32 layers = copy.image_subresource.num_layers * copy.image_extent.depth;' in astc
assert 'input_offset.subspan(layer * layer_input)' in astc
assert 'output.subspan(output_offset + layer * layer_output)' in astc
# Extract the actual successor expression; preserve the one-layer invariant.
import re
scratch = re.search(r"const size_t layer_scratch_bytes = [^;]+;", astc).group()
assert 'decode_scratch.resize_destructive(layer_scratch_bytes);' in astc
assert 'copy.buffer_size = layer_output * layers;' in astc
assert 'size_t output_offset = 0;' in astc
assert 'u64 output_size = 0;' in astc
assert 'output_size = SatAdd(' in astc
assert 'SatMul(SatMul(plane_dim, u64{mip_size.depth}),' in astc
assert 'u64(info.resources.layers)) /' in astc
sizing = re.search(
    r"output_size = SatAdd\(\s*output_size, SatMul\(SatMul\(plane_dim, u64\{mip_size\.depth\}\),"
    r"\s*u64\(info\.resources\.layers\)\) /\s*bpp_div\);", astc).group()
assert 'u64{mip_size.depth}' in sizing and 'u64(info.resources.layers)' in sizing
assert 'level_size / (std::max)(layers, 1u)' not in astc
assert 'list(REMOVE_ITEM video_sources texture_cache/util.cpp)' in cmake
assert 'list(APPEND video_sources "${EDEN_MAINTAINED_TEXTURE_UTIL}")' in cmake
assert cmake.index('list(APPEND video_sources "${EDEN_MAINTAINED_TEXTURE_UTIL}")') < cmake.index(
    'set_property(TARGET video_core PROPERTY SOURCES "${video_sources}")')
cxx = shutil.which("c++") or shutil.which("g++") or shutil.which("clang++")
assert cxx, "C++ host compiler unavailable"
cpp = r"""
#include <boost/container/small_vector.hpp>
#include <boost/version.hpp>
#include <cassert>
#include <cstddef>
#include <cstdint>
#include <type_traits>
#include <vector>
using u32 = std::uint32_t;
using u64 = std::uint64_t;
template<typename T, std::size_t N>
#if BOOST_VERSION >= 108100 || __GNUC__ > 12
boost::container::small_vector<T,N> FixSmallVectorADL(
    const boost::container::small_vector<T,N>& v) { return v; }
#else
std::vector<T> FixSmallVectorADL(
    const boost::container::small_vector<T,N>& v) { return {v.begin(),v.end()}; }
#endif
constexpr u32 DivideUp(u32 a,u32 b){return (a+b-1)/b;}
constexpr u32 AlignUp(u32 a,u32 b){return DivideUp(a,b)*b;}
constexpr u64 SatAdd(u64 a, u64 b) {
    const u64 sum = a + b;
    return sum < a ? UINT64_MAX : sum;
}
constexpr u64 SatMul(u64 a, u64 b) {
    if (a != 0 && b > UINT64_MAX / a) {
        return UINT64_MAX;
    }
    return a * b;
}
using std::size_t;
enum class PixelFormat { A8B8G8R8_UNORM };
constexpr u32 BytesPerBlock(PixelFormat){return 4;}
struct Extent { u32 width,height,depth; };
struct Copy { Extent image_extent; };
constexpr size_t ScratchBytes(Copy copy) {
    __SCRATCH__
    return layer_scratch_bytes;
}
struct Info { struct {u32 layers;} resources; };
constexpr u64 MipBytes(Extent mip_size, Info info, u32 bpp_div) {
    const u64 plane_dim = u64{AlignUp(mip_size.width, 4U)} * AlignUp(mip_size.height, 4U);
    u64 output_size = 0;
    __SIZING__
    return output_size;
}
int main(){
    // Old aggregate RGBA size wraps to zero before dividing by layer count.
    const u32 old_level=4096u*4096u*128u*4u;
    assert(old_level==0);
    assert(ScratchBytes({{4096,4096,128}})==64ull*1024*1024);
    assert(ScratchBytes({{5,7,1}})==140);
    assert(MipBytes({4096,4096,1},{{256}},2)==2147483648ULL);
    assert(MipBytes({32,32,4},{{2}},2)==4096ULL);
    assert(MipBytes({16,16,2},{{2}},1)==1024ULL);
    assert(MipBytes({65536,65536,16384},{{UINT32_MAX}},1)==UINT64_MAX);
    // First error flush is immediate, next flush at 100 ms, oversized log forces a flush.
    long long last_flush=-1000;
    const auto flush_error = [&](long long now, bool oversized) {
        if(oversized || now-last_flush>=100) { last_flush=now; return true; }
        return false;
    };
    assert(flush_error(1000,false));
    assert(!flush_error(1001,false));
    assert(!flush_error(1099,false));
    assert(flush_error(1100,false));
    assert(flush_error(1110,true));
    static_assert(BOOST_VERSION >= 108100, "Modern Boost must select small_vector");
    using V=boost::container::small_vector<int,16>;
    static_assert(std::is_same_v<decltype(FixSmallVectorADL(V{})),V>);
    for(u32 w: {4u,5u,64u,128u,1024u})
      for(u32 h: {4u,5u,128u,1024u})
        for(u32 tw: {4u,5u,6u,8u})
          for(u32 th: {4u,5u,8u})
            for(u32 layers: {1u,2u,9u,121u}) {
              const u32 layer_input=DivideUp(w,tw)*DivideUp(h,th)*16;
              const u32 layer_pixels=w*h*4;
              const u32 layer_output=AlignUp(w,4)*AlignUp(h,4);
              assert(layer_input>0 && layer_output>0);
              // Distinct per-layer offsets are contiguous without overlap.
              for(u32 layer=0;layer<layers;layer++)
                assert(std::size_t(layer)*layer_output+layer_output <=
                       std::size_t(layers)*layer_output);
              assert(layer_pixels*layers/layers==layer_pixels);
            }
}
"""
with tempfile.TemporaryDirectory(prefix="eden-r428-") as directory:
    src = Path(directory) / "fixture.cpp"
    binary = Path(directory) / "fixture"
    src.write_text(cpp.replace("__SCRATCH__", scratch).replace("__SIZING__", sizing))
    subprocess.run([cxx, "-std=c++20", "-O2", str(src), "-o", str(binary)],
                   check=True, timeout=90)
    subprocess.run([str(binary)], check=True, timeout=90)
print("R428 PASS: pinned Boost type and ASTC per-layer scratch/output arithmetic")

# Compile the actual CPU decoder's dispatch/addressing function. Only the worker
# scheduler and individual ASTC block reconstruction are substituted: the real
# span validation, layer, block, edge-tile and destination indexing execute.
decoder_source = (root / "vendor/encore-active/eden/src/video_core/textures/astc.cpp").read_text()
decoder_start = decoder_source.index("void Decompress(std::span<const uint8_t> data,")
decoder_end = decoder_source.index("\n} // namespace Tegra::Texture::ASTC", decoder_start)
decoder = decoder_source[decoder_start:decoder_end]
assert "DecompressBlockFast(blockPtr, block_width, block_height, uncompData);" in decoder
depth_expr = re.search(r"const size_t depth_offset = [^;]+;", decoder).group()
block_expr = re.search(r"const size_t block_index = [^;]+;", decoder).group()
decoder_cpp = r"""
#include <algorithm>
#include <array>
#include <cassert>
#include <cstddef>
#include <cstdint>
#include <cstring>
#include <new>
#include <span>
#include <utility>
#include <vector>
using u8 = std::uint8_t;
using u32 = std::uint32_t;
using std::size_t;
namespace Common {
struct ThreadWorker {
    size_t queued = 0;
    template<class F> void QueueWork(F&& f) { ++queued; f(); }
    void WaitForRequests() {}
};
}
Common::ThreadWorker worker;
Common::ThreadWorker& GetThreadWorkers() { return worker; }
void DecompressBlockFast(std::span<const u8,16> in, u32, u32, std::array<u32,144>& out) {
    out.fill(u32{in[0]} * 0x01010101u);
}
__DECODER__
constexpr size_t LayerOffset(u32 z, u32 height, u32 width) {
    __DEPTH__
    return depth_offset;
}
constexpr size_t BlockIndex(u32 z, u32 rows, u32 cols, u32 y_index, u32 x_index) {
    __BLOCK__
    return block_index;
}
static_assert(LayerOffset(64,4096,4096) == (size_t{1} << 32));
static_assert(LayerOffset(127,4096,4096) == 127ull*64*1024*1024);
static_assert(BlockIndex(4096,1024,1024,0,0) == (size_t{1} << 32));
int main() {
    constexpr u32 width=5, height=7, depth=2;
    std::vector<u8> data(2*2*depth*16);
    for (size_t i=0;i<data.size()/16;++i) data[i*16]=static_cast<u8>(i+1);
    std::vector<u8> output(width*height*depth*4,0);
    Decompress(data,width,height,depth,4,4,output);
    assert(worker.queued==4);
    for (u32 z=0;z<depth;++z)
        for (u32 y=0;y<height;++y)
            for (u32 x=0;x<width;++x)
                for (u32 c=0;c<4;++c)
                    assert(output[((z*height+y)*width+x)*4+c] == 1+z*4+(y/4)*2+x/4);
    const auto expect_reject = [&](auto in, auto out, u32 w, u32 h, u32 d, u32 bw, u32 bh) {
        const auto queued = worker.queued;
        const auto before = output;
        bool rejected=false;
        try { Decompress(in,w,h,d,bw,bh,out); }
        catch (const std::bad_alloc&) { rejected=true; }
        assert(rejected && worker.queued==queued && before==output);
    };
    expect_reject(std::span<const u8>{data}.first(data.size()-1),std::span<u8>{output},width,height,depth,4,4);
    expect_reject(std::span<const u8>{data},std::span<u8>{output}.first(output.size()-1),width,height,depth,4,4);
    expect_reject(std::span<const u8>{data},std::span<u8>{output},width,height,depth,0,4);
    expect_reject(std::span<const u8>{data},std::span<u8>{output},width,height,depth,13,4);
    expect_reject(std::span<const u8>{data},std::span<u8>{output},0xffffffffu,0xffffffffu,0xffffffffu,4,4);
    Decompress({},0,height,depth,4,4,{});
    assert(worker.queued==4);
}
"""
with tempfile.TemporaryDirectory(prefix="eden-r428-decode-") as directory:
    src = Path(directory) / "decode.cpp"
    binary = Path(directory) / "decode"
    src.write_text(decoder_cpp.replace("__DECODER__", decoder).replace("__DEPTH__", depth_expr).replace("__BLOCK__", block_expr))
    subprocess.run([cxx, "-std=c++20", "-O2", str(src), "-o", str(binary)], check=True, timeout=90)
    subprocess.run([str(binary)], check=True, timeout=90)
print("R428 PASS: actual CPU ASTC dispatch addressing and preflight; fast block decoder/worker substituted")

# The pooled Vulkan allocation and cache lookup must use the same wide level.
stage = (root / "vendor/encore-active/eden/src/video_core/renderer_vulkan/vk_staging_buffer_pool.cpp").read_text()
assert "GetCache(usage)[CheckedStagingLevel(size)]" in stage
assert "const u32 log2_size = CheckedStagingLevel(size);" in stage
assert ".size = VkDeviceSize{1} << log2_size," in stage
assert "GetCache(usage)[log2_size].entries.emplace_back" in stage
assert "Common::Log2Ceil<u32>(u32(size))" not in stage
start = stage.index("constexpr u32 CheckedStagingLevel(")
helper = stage[start:stage.index("\n}", start)+2]
stage_cpp = r"""
#include <bit>
#include <cassert>
#include <cstddef>
#include <cstdint>
#include <limits>
#include <new>
using std::size_t;
using u32 = std::uint32_t;
using VkDeviceSize = std::uint64_t;
__HELPER__
static_assert(CheckedStagingLevel(1)==0);
static_assert(CheckedStagingLevel(2)==1);
static_assert(CheckedStagingLevel(3)==2);
static_assert(CheckedStagingLevel(size_t{1}<<32)==32);
static_assert(CheckedStagingLevel((size_t{1}<<32)+1)==33);
static_assert(CheckedStagingLevel(size_t{1}<<63)==63);
int main() {
    for (u32 n=1;n<63;++n) {
        const size_t p=size_t{1}<<n;
        assert(CheckedStagingLevel(p)==n);
        assert(CheckedStagingLevel(p+1)==n+1);
        assert(CheckedStagingLevel(p-1)==(n==1?0:n));
    }
    for (size_t size : {size_t{0}, (size_t{1}<<63)+1, std::numeric_limits<size_t>::max()}) {
        bool rejected=false;
        try { (void)CheckedStagingLevel(size); }
        catch (const std::bad_alloc&) { rejected=true; }
        assert(rejected);
    }
}
"""
stage_cpp = stage_cpp.replace("#include <new>", "#include <new>\n#include <initializer_list>")
with tempfile.TemporaryDirectory(prefix="eden-r428-stage-") as directory:
    src = Path(directory) / "stage.cpp"
    binary = Path(directory) / "stage"
    src.write_text(stage_cpp.replace("__HELPER__", helper))
    subprocess.run([cxx, "-std=c++20", "-O2", str(src), "-o", str(binary)], check=True, timeout=90)
    subprocess.run([str(binary)], check=True, timeout=90)
print("R428 PASS: actual Vulkan staging level helper, power-of-two boundaries and rejection")

# Execute the real right-side overlap resolver with only format/geometry
# compatibility and precomputed mip tables substituted.
right_start = astc.index("[[nodiscard]] std::optional<SubresourceExtent> ResolveOverlapRightAddress2D(")
right_end = astc.index("\n[[nodiscard]] std::optional<OverlapResult> ResolveOverlapRightAddress(", right_start)
right_owner = astc[right_start:right_end]
texture_types = (root / "vendor/encore-active/eden/src/video_core/texture_cache/types.h").read_text()
mip_limit = re.search(r"constexpr size_t MAX_MIP_LEVELS = (\d+);", texture_types).group(1)
right_cpp = r"""
#include <algorithm>
#include <array>
#include <cassert>
#include <cstdint>
#include <iterator>
#include <limits>
#include <optional>
using u64=std::uint64_t;
using u32=std::uint32_t;
using s32=std::int32_t;
using GPUVAddr=u64;
constexpr unsigned MAX_MIP_LEVELS=__MIP_LIMIT__;
struct SubresourceExtent { s32 levels,layers; };
struct SubresourceBase { s32 level,layer; };
struct ImageInfo {
    SubresourceExtent resources{2,1};
    u32 layer_stride=0;
    u32 payload=160;
    std::array<u32,MAX_MIP_LEVELS> offsets{0,128};
    int block=1;
};
struct ImageBase { ImageInfo info; GPUVAddr gpu_addr; };
u32 CalculateGuestSizeInBytes(const ImageInfo& info) { return info.payload; }
auto CalculateMipLevelOffsets(const ImageInfo& info) { return info.offsets; }
bool IsBlockLinearSizeCompatible(const ImageInfo&,const ImageInfo&,s32,s32,bool) { return true; }
int MipBlockSize(const ImageInfo& info,s32) { return info.block; }
__OWNER__
int main() {
    constexpr u64 origin=0x100000000ull;
    ImageInfo image;
    ImageBase right{ImageInfo{},origin+128};
    auto result=ResolveOverlapRightAddress2D(image,origin,right,true);
    assert(result && result->levels==3 && result->layers==1);
    right.gpu_addr=origin+160;
    assert(!ResolveOverlapRightAddress2D(image,origin,right,true));
    right.gpu_addr=origin+127;
    assert(!ResolveOverlapRightAddress2D(image,origin,right,true));
    image.resources.layers=2;
    assert(!ResolveOverlapRightAddress2D(image,origin,right,true));
    image.layer_stride=256;
    right.gpu_addr=origin+256;
    right.info.resources.layers=3;
    result=ResolveOverlapRightAddress2D(image,origin,right,true);
    assert(result && result->layers==4 && result->levels==2);
    right.gpu_addr=origin+512;
    assert(!ResolveOverlapRightAddress2D(image,origin,right,true));
    right.gpu_addr=origin+256;
    right.info.resources.layers=std::numeric_limits<s32>::max();
    assert(!ResolveOverlapRightAddress2D(image,origin,right,true));
    right.info.resources.layers=1;
    image.layer_stride=0x80000000u;
    image.resources.layers=4;
    right.gpu_addr=origin+(u64{1}<<32)+128;
    result=ResolveOverlapRightAddress2D(image,origin,right,true);
    assert(result && result->layers==4 && result->levels==3);
    image.resources.levels=MAX_MIP_LEVELS+1;
    assert(!ResolveOverlapRightAddress2D(image,origin,right,true));
    image.resources.levels=2;
    right.info.resources.levels=MAX_MIP_LEVELS;
    assert(!ResolveOverlapRightAddress2D(image,origin,right,true));
    right.info.resources.levels=2;
    right.gpu_addr=origin-1;
    assert(!ResolveOverlapRightAddress2D(image,origin,right,true));
}
"""
with tempfile.TemporaryDirectory(prefix="eden-r428-right-overlap-") as directory:
    src = Path(directory) / "overlap.cpp"
    binary = Path(directory) / "overlap"
    src.write_text(right_cpp.replace("__OWNER__", right_owner).replace("__MIP_LIMIT__", mip_limit))
    subprocess.run([cxx, "-std=c++20", "-O2", "-fsanitize=undefined",
                    "-fno-sanitize-recover=all", str(src), "-o", str(binary)],
                   check=True, timeout=90)
    subprocess.run([str(binary)], check=True, timeout=90)
print("R428 PASS: actual right overlap resolver; format and mip geometry substituted")
