#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""F04: execute native CPU-modified texture refresh and upload-byte handoff.

Extract RefreshContents and UploadImageContents from the CMake-selected Vulkan
texture cache. Mock the GPU image/staging allocator and elementary format
decoder to verify ordering, byte revisions and branches under UBSan at O0/O2.
This does not verify a hardware Vulkan transfer, image formats or FC27 pixels.
"""
from pathlib import Path
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
path = ROOT/"vendor/encore-active/eden/src/video_core/texture_cache/texture_cache.h"
src = path.read_text()
cmake = (ROOT/"headless/vulkan.cmake").read_text()
fast = (ROOT/".github/workflows/encore-core-fast-gate.yml").read_text()
pre = (ROOT/".github/workflows/encore-core-preflight.yml").read_text()
invocation = "python3 -B tools/check-fc27-f04-native-upload-revision-host.py"
assert invocation in fast and invocation in pre
assert 'EDEN_ACTIVE_VULKAN' in cmake and 'vulkan-cache' in cmake
start = "template <class P>\nvoid TextureCache<P>::RefreshContents("
end = "\ntemplate <class P>\nImageViewId TextureCache<P>::CreateImageView("
assert src.count(start) == src.count(end) == 1
method = src[src.index(start):src.index(end,src.index(start))]
async_start = "template <class P>\nvoid TextureCache<P>::TickAsyncDecode()"
async_end = "\ntemplate <class P>"
async_tick = src[src.index(async_start):src.index(async_end,src.index(async_start)+len(async_start))]
bridge = path.with_name("ns2_astc_texture_cache_bridge.inc").read_text()
batch_start = "[&](u32, u64 bytes) {"
batch_end = ",\n            [&](u64 guest"
assert bridge.count(batch_start) == 1 and bridge.count(batch_end) == 1
astc_begin_batch = bridge[bridge.index(batch_start):bridge.index(batch_end,bridge.index(batch_start))]
selected = (ROOT/"vendor/encore-active/eden/src/video_core/texture_cache/texture_cache.h").read_text()
upload_start = "void TextureCache<P>::UploadImageContents("
upload_end = "\ntemplate <class P>"
def extract_upload(body):
    begin = body.index(upload_start)
    return body[begin:body.index(upload_end, begin)]
assert extract_upload(selected) == extract_upload(src), "native upload bounds owner divergence"
assert "MapSizeBytes(image)," in extract_upload(selected)
assert "UploadImageContents(image, staging);" in method
assert "runtime.InsertUploadMemoryBarrier();" in method
assert "gpu_memory->ReadBlock" in method
assert "ConvertImage(unswizzle_data_buffer" in method
assert "image.UploadMemory(staging, copies);" in method
assert method.count("image.flags &= ~ImageFlagBits::CpuModified;")==1
assert "QueueAsyncDecode(image, image_id);" in method
assert "swizzle_chunk_size != 0 && swizzle_slices_per_batch != 0" in method
assert "F07 reject uninitialized BCn 3D async queue budgets" in (
    ROOT/"tools/prepare-vulkan-port.py").read_text()
assert "staging.mapped_span.size_bytes() < upload_size" in method
assert method.index("staging.mapped_span.size_bytes() < upload_size") < method.index("UploadImageContents(image, staging);")
assert "F07 reject short native sync upload staging" in (ROOT/"tools/prepare-vulkan-port.py").read_text()

cpp = r"""
#include <algorithm>
#include <array>
#include <atomic>
#include <cassert>
#include <cstddef>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <memory>
#include <mutex>
#include <optional>
#include <stdexcept>
#include <span>
#include <type_traits>
#include <utility>
#include <vector>
// The source-extracted F07 upload guard uses the same RAII unwind contract
// as the production cache. Keep this fixture's image flags and page counter real.
struct HostScopeExitMaker {};
template<class F> struct HostScopeExit {
    F f;
    ~HostScopeExit() { f(); }
};
template<class F>
HostScopeExit<std::decay_t<F>> operator+(HostScopeExitMaker, F&& f) {
    return {std::forward<F>(f)};
}
#define SCOPE_EXIT auto _f07_upload_scope = HostScopeExitMaker{} + [&]
using u8 = std::uint8_t;
using u32 = std::uint32_t;
using u64 = std::uint64_t;
using GPUVAddr = u64;
using ImageId = std::size_t;
enum class ImageFlagBits : unsigned {
    CpuModified=1,AsynchronousDecode=2,GpuModified=4,AcceleratedUpload=8,
    Converted=16,Tracked=32,IsDecoding=64,Remapped=128
};
struct Flags {
    unsigned bits{};
    Flags& operator&=(unsigned mask){bits &= mask;return *this;}
    Flags& operator|=(ImageFlagBits bit){bits|=static_cast<unsigned>(bit);return *this;}
};
constexpr unsigned operator~(ImageFlagBits b){return ~static_cast<unsigned>(b);}
inline bool True(Flags f,ImageFlagBits bit){return (f.bits&static_cast<unsigned>(bit))!=0;}
inline bool False(Flags f,ImageFlagBits bit){return !True(f,bit);}
inline bool True(unsigned b){return b!=0;}
inline bool False(unsigned b){return b==0;}
constexpr unsigned operator&(Flags f,ImageFlagBits b) {
    return f.bits & static_cast<unsigned>(b);
}
constexpr unsigned operator&(Flags f,unsigned b){return f.bits&b;}
struct Info {
    unsigned num_samples=1;
    unsigned format=0;
    enum class Type{e2D,e3D} type=Type::e2D;
    struct Resources {int levels=1,layers=1;} resources;
};
using ImageType = Info::Type;
struct Buffer {
    std::vector<u8> values;
    void resize_destructive(std::size_t size){values.resize(size);}
    operator std::span<u8>(){return values;}
};
struct Staging {
    std::shared_ptr<std::vector<u8>> data;
    std::span<u8> mapped_span;
    bool buffer{};
    Staging()=default;
    explicit Staging(std::size_t n):data(std::make_shared<std::vector<u8>>(n)),mapped_span(*data),buffer(true){}
};
struct Image {
    Flags flags{};
    Info info{};
    GPUVAddr gpu_addr=128;
    std::size_t guest_size_bytes=64,unswizzled_size_bytes=64;
    std::array<u8,64> device_bytes{};
    unsigned uploads=0;
    bool reject_upload{};
    template<class Copies>
    void UploadMemory(Staging& staging, const Copies& copies) {
        if(reject_upload)throw std::runtime_error("upload rejected");
        assert(copies.size()==1);
        assert(staging.mapped_span.size_bytes()==device_bytes.size());
        std::copy(staging.mapped_span.begin(),staging.mapped_span.end(),device_bytes.begin());
        ++uploads;
    }
};
namespace Settings {
struct Toggle {bool value=false;bool GetValue()const{return value;}};
struct Values {Toggle gpu_unswizzle_enabled;};
inline Values values{};
}
namespace VideoCommon { enum class CacheType {NoTextureCache}; }
struct Memory {
    std::array<u8,256> bytes{};
    unsigned read_calls=0;
    std::size_t last_read_size=0;
    bool native_tiling{};
    bool UsesNativeTiling() const { return native_tiling; }
    void ReadBlock(GPUVAddr at,void* dst,std::size_t length,VideoCommon::CacheType) {
        assert(at<=bytes.size() && length<=bytes.size()-at);
        std::memcpy(dst,bytes.data()+at,length);
        ++read_calls;
        last_read_size=length;
    }
};
namespace Tegra::Memory {
enum class GuestMemoryFlags {UnsafeRead};
template<class T,GuestMemoryFlags F> struct GpuGuestMemory {
    std::span<const T> data;
    GpuGuestMemory(::Memory& m,GPUVAddr at,std::size_t length,Buffer*) {
        assert(at<=m.bytes.size() && length<=m.bytes.size()-at);
        data={m.bytes.data()+at,length};
    }
    operator std::span<const T>()const{return data;}
};
}
struct Runtime {
    unsigned allocations=0,barriers=0,accelerated=0,transitions=0;
    Image* image_to_verify=nullptr;
    std::shared_ptr<std::vector<u8>> last_stage;
    std::array<u8,64> expected{};
    bool can_upload_msaa=true;
    bool can_accelerate_bcn=true;
    bool CanAccelerateBcn3D() const{return can_accelerate_bcn;}
    bool reject_staging{};
    bool short_staging{};
    bool null_staging{};
    bool rounded_staging{};
    bool last_native_tiling{};
    bool reject_barrier{};
    Staging UploadStagingBuffer(std::size_t n) {
        ++allocations;
        if(reject_staging)throw std::bad_alloc{};
        Staging s{short_staging?n-1:rounded_staging?n+16:n};
        s.buffer=!null_staging;
        last_stage=s.data;
        return s;
    }
    bool CanUploadMSAA()const{return can_upload_msaa;}
    void TransitionImageLayout(Image&){++transitions;}
    template<class Copies> void AccelerateImageUpload(Image& image,Staging& staging,
                                                      const Copies& copies,int,int,bool native_tiling=false) {
        last_native_tiling=native_tiling;
        assert(copies.size()==1);
        std::copy_n(staging.mapped_span.begin(),image.device_bytes.size(),image.device_bytes.begin());
        ++accelerated;
        ++image.uploads;
    }
    void InsertUploadMemoryBarrier() {
        if(reject_barrier)throw std::runtime_error("barrier rejected");
        assert(image_to_verify);
        assert(image_to_verify->device_bytes==expected);
        assert(image_to_verify->uploads==barriers+1);
        ++barriers;
    }
};
namespace Vulkan { using TextureCacheRuntime = ::Runtime; }
namespace Eden::Performance {
// Keep the host upload fixture compatible with the shipping F07 sampled
// diagnostics. These stand-ins intentionally preserve the same no-op effects:
// image bytes, barriers and cache ownership are validated independently.
enum class CachePhase {
    TextureCpuRefresh, TextureAliasScan, TextureAliasCopy,
    TextureUploadStaging, TextureUploadContents, TextureUploadBarrier
};
struct CachePhaseTimer {
    explicit CachePhaseTimer(CachePhase) {}
    void Stop() noexcept {}
};
}
#define LOG_WARNING(...) ((void)0)
#define HW_GPU 0
bool IsPixelFormatBCn(unsigned fmt){return fmt==42;}
std::size_t MapSizeBytes(const Image& image){return image.unswizzled_size_bytes;}
std::vector<int> FullUploadSwizzles(const Info&){return {1};}
template<class T> T FixSmallVectorADL(T t){return t;}
template<class Reader,class Dst>
std::vector<int> UnswizzleImage(Memory&,GPUVAddr,const Info&,const Reader& in,Dst& output){
    const std::span<const u8> input=in;
    std::span<u8> dest=output;
    assert(input.size()==dest.size());
    std::copy(input.begin(),input.end(),dest.begin());
    return {1};
}
void ConvertImage(Buffer& buf,const Info&,std::span<u8> staging,const std::vector<int>& copies) {
    assert(copies.size()==1);
    assert(buf.values.size()==staging.size());
    for(std::size_t i=0;i<staging.size();++i)staging[i]=buf.values[i]^u8{0xff};
}
struct AsyncDecodeContext {
    ImageId image_id{};
    bool cancelled{};
#ifdef PS5_NATIVE
    std::atomic_bool complete{true};
#else
    bool complete{true};
#endif
    std::mutex mutex;
    std::vector<u8> decoded_data;
    std::vector<int> copies{1};
};
template<class P> struct TextureCache {
    std::vector<std::unique_ptr<AsyncDecodeContext>> async_decodes;
    std::array<Image,2> slot_images;
    Memory memory{};
    Memory* gpu_memory=&memory;
    Runtime runtime{};
    Buffer swizzle_data_buffer,unswizzle_data_buffer;
    std::size_t gpu_unswizzle_maxsize=65536;
    std::size_t swizzle_chunk_size{}, swizzle_slices_per_batch{};
    unsigned tracked=0,async_decode=0,async_unswizzle=0,untrack_count=0;
    bool fail_track=false;
    void TrackImage(Image& img,ImageId){
        ++tracked;
        img.flags |= ImageFlagBits::Tracked;
        if(fail_track)throw std::runtime_error("tracked registration failure");
    }
    void UntrackImage(Image& img,ImageId){
        assert(True(img.flags & ImageFlagBits::Tracked));
        img.flags.bits &= ~static_cast<unsigned>(ImageFlagBits::Tracked);
        ++untrack_count;
    }
    void QueueAsyncDecode(Image&,ImageId){++async_decode;}
    void QueueAsyncUnswizzle(Image&,ImageId){++async_unswizzle;}
    void RefreshContents(Image&,ImageId);
    void TickAsyncDecode();
    template<class StagingBuffer> void UploadImageContents(Image&,StagingBuffer&);
};
__METHODS__
__ASYNC_TICK__
static void Changed(Image& image){image.flags.bits|=static_cast<unsigned>(ImageFlagBits::CpuModified);}
static std::array<u8,64> Data(const Memory& m,GPUVAddr addr,bool converted=false){
    std::array<u8,64> out{};
    for(std::size_t i=0;i<out.size();++i)
        out[i]=converted ? m.bytes[addr+i]^u8{0xff} : m.bytes[addr+i];
    return out;
}
static void TestAsyncRetirement(){
    // Exercise the real cache consumer with an accepted worker context, an
    // invalidated guest revision, invalid staging, and rejected GPU publication.
    for(int failure=0;failure<=11;++failure){
        TextureCache<int> cache;
        Image& image=cache.slot_images[0];
        image.flags |= ImageFlagBits::IsDecoding;
        image.flags |= ImageFlagBits::Tracked;
        cache.runtime.image_to_verify=&image;
        cache.runtime.expected.fill(0x7d);
        auto context=std::make_unique<AsyncDecodeContext>();
        context->decoded_data.assign(64,0x7d);
        if(failure==1)context->decoded_data.clear();
        if(failure==2)context->decoded_data.resize(63);
        if(failure==3)image.flags|=ImageFlagBits::CpuModified;
        if(failure==4)image.flags|=ImageFlagBits::Remapped;
        if(failure==5)cache.runtime.null_staging=true;
        if(failure==6)cache.runtime.short_staging=true;
        if(failure==7)cache.runtime.reject_staging=true;
        if(failure==8)image.reject_upload=true;
        if(failure==9)cache.runtime.reject_barrier=true;
        if(failure==10)context->cancelled=true;
        if(failure==11)context->complete=false;
        cache.async_decodes.push_back(std::move(context));
        cache.TickAsyncDecode();
        if(failure==11){
            assert(cache.async_decodes.size()==1 && image.uploads==0);
            assert(True(image.flags & ImageFlagBits::IsDecoding));
            continue;
        }
        assert(cache.async_decodes.empty());
        if(failure==10){
            assert(image.uploads==0 && cache.runtime.allocations==0);
            continue;
        }
        assert(False(image.flags & ImageFlagBits::IsDecoding));
        if(failure==0){
            assert(image.uploads==1 && cache.runtime.barriers==1);
            assert(image.device_bytes==cache.runtime.expected);
            assert(False(image.flags & ImageFlagBits::CpuModified));
        }else{
            assert(True(image.flags & ImageFlagBits::CpuModified));
            assert(False(image.flags & ImageFlagBits::Tracked));
            assert(cache.untrack_count==1 && cache.runtime.barriers==0);
            assert(image.uploads==static_cast<unsigned>(failure==9));
        }
    }
    std::puts("F04_ASYNC_TEXTURE_RETIREMENT_PASS cases=12");
}
static void TestAstcPartialAdmission(){
    for(int failure=0;failure<4;++failure){
        Runtime runtime;
        std::optional<Staging> staging;
        runtime.null_staging=failure==1;
        runtime.short_staging=failure==2;
        runtime.rounded_staging=failure==3;
        auto begin_batch=__ASTC_BEGIN_BATCH__;
        assert(begin_batch(0,64)==(failure==0 || failure==3));
        assert(runtime.allocations==1);
    }
    std::puts("F04_ASTC_PARTIAL_STAGING_ADMISSION_PASS cases=4");
}
int main(){
    TestAsyncRetirement();
    TestAstcPartialAdmission();
    TextureCache<int> cache;
    Image image;
    cache.runtime.image_to_verify=&image;
    for(std::size_t i=0;i<cache.memory.bytes.size();++i)
        cache.memory.bytes[i]=static_cast<u8>((i*43+7)%251);
    auto& m=cache.memory;
    // Clean view has no upload, staging allocation, nor barrier.
    cache.RefreshContents(image,0);
    assert(cache.runtime.allocations==0 && cache.tracked==0);
    // CPU writes: a real image revision must reach staging and the GPU image
    // before the barrier announces that the revision is visible to sampling.
    Changed(image);
    cache.runtime.expected=Data(m,image.gpu_addr);
    cache.RefreshContents(image,0);
    assert(image.device_bytes==cache.runtime.expected);
    assert(image.uploads==1 && cache.runtime.barriers==1);
    assert(cache.runtime.allocations==1 && cache.tracked==1);
    assert(False(image.flags & ImageFlagBits::CpuModified));
    cache.RefreshContents(image,0);
    assert(image.uploads==1);
    // Later CPU content must replace the old texture instead of reusing a
    // previously valid TIC/view with stale bytes.
    for(unsigned i=0;i<64;++i)m.bytes[image.gpu_addr+i]=static_cast<u8>(0x90+i);
    Changed(image);
    cache.runtime.expected=Data(m,image.gpu_addr);
    cache.RefreshContents(image,0);
    assert(image.uploads==2 && cache.runtime.barriers==2);
    assert(cache.runtime.allocations==2 && cache.tracked==2);
    // Converted texture path must upload *converted* data, not original guest bytes.
    for(unsigned i=0;i<64;++i)m.bytes[image.gpu_addr+i]=static_cast<u8>(0x20+i);
    Changed(image);
    image.flags.bits|=static_cast<unsigned>(ImageFlagBits::Converted);
    cache.runtime.expected=Data(m,image.gpu_addr,true);
    cache.RefreshContents(image,0);
    assert(image.uploads==3 && cache.runtime.barriers==3);
    assert(image.device_bytes==cache.runtime.expected);
    image.flags.bits&=~static_cast<unsigned>(ImageFlagBits::Converted);
    // Accelerated upload must receive the source payload and publish it before barrier.
    for(unsigned i=0;i<64;++i)m.bytes[image.gpu_addr+i]=static_cast<u8>(0x40+i);
    Changed(image);
    image.flags.bits|=static_cast<unsigned>(ImageFlagBits::AcceleratedUpload);
    cache.runtime.expected=Data(m,image.gpu_addr);
    cache.runtime.rounded_staging=true;
    cache.RefreshContents(image,0);
    cache.runtime.rounded_staging=false;
    assert(cache.runtime.accelerated==1 && m.read_calls==1);
    assert(!cache.runtime.last_native_tiling);
    assert(m.last_read_size==image.guest_size_bytes);
    assert(cache.runtime.last_stage->size()==image.guest_size_bytes+16);
    assert(image.uploads==4 && cache.runtime.barriers==4);
    // Deferred async image has no immediate barrier or staging reuse.
    image.flags.bits&=~static_cast<unsigned>(ImageFlagBits::AcceleratedUpload);
    image.flags.bits|=static_cast<unsigned>(ImageFlagBits::AsynchronousDecode);
    Changed(image);
    cache.RefreshContents(image,0);
    assert(cache.async_decode==1 && image.uploads==4);
    assert(cache.runtime.barriers==4 && cache.runtime.allocations==4);
    // An older async job owns this texture. A new guest CPU revision must
    // stay dirty and must not queue a competing stale decode.
    image.flags |= ImageFlagBits::IsDecoding;
    Changed(image);
    const unsigned queued_before=cache.async_decode;
    const unsigned tracked_before=cache.tracked;
    cache.RefreshContents(image,0);
    assert(cache.async_decode==queued_before);
    assert(cache.tracked==tracked_before);
    assert(True(image.flags & ImageFlagBits::CpuModified));
    // After that job completes, the pending revision can be admitted.
    image.flags.bits&=~static_cast<unsigned>(ImageFlagBits::IsDecoding);
    cache.RefreshContents(image,0);
    assert(cache.async_decode==queued_before+1);
    assert(False(image.flags & ImageFlagBits::CpuModified));
    image.flags.bits&=~static_cast<unsigned>(ImageFlagBits::AsynchronousDecode);
    // Unsupported MSAA uploads must transition without pretending pixels changed.
    image.info.num_samples=4;
    cache.runtime.can_upload_msaa=false;
    Changed(image);
    cache.RefreshContents(image,0);
    assert(cache.runtime.transitions==1 && image.uploads==4);
    assert(cache.runtime.barriers==4 && cache.runtime.allocations==4);
    // Failure registering a CPU revision must not hide it from a later upload.
    image.info.num_samples=1;
    Changed(image);
    cache.fail_track=true;
    bool threw=false;
    try { cache.RefreshContents(image,0); }
    catch(const std::runtime_error&) { threw=true; }
    assert(threw && True(image.flags & ImageFlagBits::CpuModified));
    assert(False(image.flags & ImageFlagBits::Tracked));
    assert(image.uploads==4 && cache.runtime.barriers==4);
    cache.fail_track=false;
    cache.runtime.expected=Data(m,image.gpu_addr);
    cache.RefreshContents(image,0);
    assert(image.uploads==5 && cache.runtime.barriers==5);
    assert(False(image.flags & ImageFlagBits::CpuModified));
    for(unsigned i=0;i<64;++i)m.bytes[image.gpu_addr+i]=static_cast<u8>(0x60+i);
    Changed(image);
    cache.runtime.expected=Data(m,image.gpu_addr);
    cache.runtime.reject_staging=true;
    const auto before_uploads=image.uploads;
    const auto before_barriers=cache.runtime.barriers;
    cache.RefreshContents(image,0);
    assert(image.uploads==before_uploads && cache.runtime.barriers==before_barriers);
    assert(True(image.flags & ImageFlagBits::CpuModified));
    assert(False(image.flags & ImageFlagBits::Tracked));
    cache.runtime.reject_staging=false;
    cache.RefreshContents(image,0);
    assert(image.uploads==6 && cache.runtime.barriers==6);
    assert(image.device_bytes==cache.runtime.expected);
    assert(False(image.flags & ImageFlagBits::CpuModified));
    for(unsigned i=0;i<64;++i)m.bytes[image.gpu_addr+i]=static_cast<u8>(0x70+i);
    Changed(image);
    cache.runtime.expected=Data(m,image.gpu_addr);
    cache.runtime.short_staging=true;
    const auto prior_uploads=image.uploads;
    const auto prior_barriers=cache.runtime.barriers;
    cache.RefreshContents(image,0);
    assert(image.uploads==prior_uploads && cache.runtime.barriers==prior_barriers);
    assert(True(image.flags & ImageFlagBits::CpuModified));
    assert(False(image.flags & ImageFlagBits::Tracked));
    cache.runtime.short_staging=false;
    cache.RefreshContents(image,0);
    assert(image.uploads==7 && cache.runtime.barriers==7);
    assert(image.device_bytes==cache.runtime.expected);
    assert(False(image.flags & ImageFlagBits::CpuModified));
    // A full mapped CPU span with an invalid Vulkan handle cannot publish the
    // texture. The guest revision must remain dirty until the next attempt.
    for(unsigned i=0;i<64;++i)m.bytes[image.gpu_addr+i]=static_cast<u8>(0x80+i);
    Changed(image);
    cache.runtime.expected=Data(m,image.gpu_addr);
    cache.runtime.null_staging=true;
    const auto before_null_uploads=image.uploads;
    const auto before_null_barriers=cache.runtime.barriers;
    cache.RefreshContents(image,0);
    assert(image.uploads==before_null_uploads && cache.runtime.barriers==before_null_barriers);
    assert(True(image.flags & ImageFlagBits::CpuModified));
    assert(False(image.flags & ImageFlagBits::Tracked));
    cache.runtime.null_staging=false;
    cache.RefreshContents(image,0);
    assert(image.uploads==8 && cache.runtime.barriers==8);
    assert(image.device_bytes==cache.runtime.expected);
    assert(False(image.flags & ImageFlagBits::CpuModified));
#ifdef PS5_NATIVE
    // Enabling GPU 3D unswizzle after constructing a CPU-only cache must not
    // queue a zero-progress task: use the ordinary synchronous refresh.
    image.info.type=ImageType::e3D;
    image.info.format=42;
    cache.gpu_unswizzle_maxsize=0;
    Settings::values.gpu_unswizzle_enabled.value=true;
    Changed(image);
    cache.runtime.expected=Data(m,image.gpu_addr);
    cache.RefreshContents(image,0);
    assert(cache.async_unswizzle==0 && image.uploads==9);
    assert(cache.runtime.barriers==9);
    cache.swizzle_chunk_size=16;
    cache.swizzle_slices_per_batch=128;
    Changed(image);
    cache.RefreshContents(image,0);
    assert(cache.async_unswizzle==1 && image.uploads==9);
    Settings::values.gpu_unswizzle_enabled.value=false;
#endif
    // Replay the complete accelerated upload with the other channel layout.
    TextureCache<int> native_cache;
    Image native_image;
    native_cache.memory.native_tiling=true;
    native_cache.runtime.image_to_verify=&native_image;
    native_cache.runtime.expected=Data(native_cache.memory,native_image.gpu_addr);
    native_image.flags |= ImageFlagBits::AcceleratedUpload;
    Changed(native_image);
    native_cache.RefreshContents(native_image,0);
    assert(native_cache.runtime.accelerated==1 && native_cache.runtime.last_native_tiling);
    assert(native_cache.runtime.barriers==1);
#ifdef PS5_NATIVE
    // Unsupported compressed output must use the existing conversion path.
    for(bool converted : {false,true}) {
        TextureCache<int> fallback;
        Image volume;
        volume.info.type=ImageType::e3D;
        volume.info.format=42;
        fallback.gpu_unswizzle_maxsize=0;
        fallback.swizzle_chunk_size=16;
        fallback.swizzle_slices_per_batch=4;
        fallback.runtime.can_accelerate_bcn=converted;
        fallback.runtime.image_to_verify=&volume;
        if(converted) volume.flags|=ImageFlagBits::Converted;
        Changed(volume);
        fallback.runtime.expected=Data(fallback.memory,volume.gpu_addr,converted);
        Settings::values.gpu_unswizzle_enabled.value=true;
        fallback.RefreshContents(volume,0);
        assert(fallback.async_unswizzle==0 && volume.uploads==1);
        assert(fallback.runtime.barriers==1);
    }
    Settings::values.gpu_unswizzle_enabled.value=false;
    std::puts("F04_NATIVE_TEXTURE_UPLOAD_REVISION_PASS ordinary=2 converted=1 "
              "accelerated=1 async=1 msaa_transition=1 barriers=4 "
              "registration_failure_recovered=1 staging_oom_recovered=1 short_mapping_recovered=1 null_handle_recovered=1 runtime_unswizzle_toggle_guard=1 scope=source_extracted_host_mock_staging_no_gpu");
#else
    std::puts("F04_PORTABLE_TEXTURE_UPLOAD_REVISION_PASS scope=source_extracted_host_mock_staging_no_gpu");
#endif
}
""".replace("__METHODS__",method).replace("__ASYNC_TICK__",async_tick).replace("__ASTC_BEGIN_BATCH__",astc_begin_batch)
compiler=shutil.which("clang++-18") or shutil.which("clang++") or shutil.which("g++")
assert compiler, "C++20 compiler required"
with tempfile.TemporaryDirectory(prefix="encore-f04-upload-") as td:
    path=Path(td)/"upload.cpp"
    path.write_text(cpp)
    for opt in ("-O0","-O2"):
        for native in (True,False):
            mode="NATIVE" if native else "PORTABLE"
            exe=Path(td)/("upload"+opt+mode)
            built=subprocess.run([compiler,"-std=c++20",opt,*(["-DPS5_NATIVE"] if native else []),
                                  "-Wall","-Wextra","-Werror","-fsanitize=undefined",
                                  "-fno-sanitize-recover=all",str(path),"-o",str(exe)],
                                 text=True,capture_output=True,timeout=75)
            assert built.returncode==0,(mode,opt,built.stderr[-6000:])
            ran=subprocess.run([str(exe)],text=True,capture_output=True,timeout=20)
            assert ran.returncode==0,(mode,opt,ran.stdout,ran.stderr[-5000:])
            assert f"F04_{mode}_TEXTURE_UPLOAD_REVISION_PASS" in ran.stdout
            assert "F04_ASYNC_TEXTURE_RETIREMENT_PASS cases=12" in ran.stdout
            assert "F04_ASTC_PARTIAL_STAGING_ADMISSION_PASS cases=4" in ran.stdout
            print(ran.stdout.strip(),mode,opt,flush=True)
print("F04_REAL_VULKAN_TRANSFER_FORMATS_AND_PIXELS_NOT_PROVEN")
