#!/usr/bin/env python3
"""P2.3: compile real QMD3 SSBO write-commit code AFTER stage validation.

Exercises actual renderer commit hunk with real NativeQmdResourcePlan and
NativeQmdContiguousGpuSpan; no Vulkan driver or PS5 build is involved.
"""
from pathlib import Path
import os
import shutil
import subprocess
import tempfile

ROOT=Path(__file__).resolve().parents[2]
VENDOR=ROOT/'vendor/encore-active/eden'
RENDERERS=[VENDOR/'src/video_core/renderer_vulkan/vulkan_rasterizer.cpp']
PIPELINE=(VENDOR/'src/video_core/renderer_vulkan/vk_compute_pipeline_cost.cpp').read_text()
configure=PIPELINE.split('bool ComputePipeline::ConfigureNative(',1)[1].split(
    '\n#endif',1)[0]
assert 'ObtainBufferOperation::MarkAsWritten' not in configure
assert 'Do not mark any guest SSBO written yet.' in configure
# Extract the shipping native ConfigureNative layout guard verbatim. A
# missing VkPipeline/VkPipelineLayout or required VkDescriptorSetLayout must
# abort BEFORE descriptor reservation and guest write tracking.
LAYOUT_START='        if (!pipeline || !pipeline_layout ||'
assert configure.count(LAYOUT_START) == 1
layout_guard = LAYOUT_START + configure.split(LAYOUT_START,1)[1].split(
    '            return configure_reject("pipeline_missing");',1)[0] + (
    '            return configure_reject("pipeline_missing");')
assert configure.index(layout_guard) < configure.index('using BoundBuffer = NativeComputeBufferBinding;')
# Execute actual ConfigureNative image/texel descriptor admission, rather
# than asserting that the producer happens to contain source fragments.
IMG_BEGIN='    for (size_t i = 0; i < images.size(); ++i) {'
IMG_END='    // Refuse a mismatched TIC-backed texel span'
TEX_BEGIN='    for (size_t i = 0; i < texels.size(); ++i) {'
TEX_END='    // Never bind the wrong bank.'
assert configure.count(IMG_BEGIN)==configure.count(IMG_END)==1
assert configure.count(TEX_BEGIN)==configure.count(TEX_END)==1
image_guard=IMG_BEGIN+configure.split(IMG_BEGIN,1)[1].split(IMG_END,1)[0]
texel_guard=TEX_BEGIN+configure.split(TEX_BEGIN,1)[1].split(TEX_END,1)[0]
assert configure.index(image_guard)<configure.index(texel_guard)<configure.index('using BoundBuffer = NativeComputeBufferBinding;')
OWNER_BEGIN='    using BoundBuffer = NativeComputeBufferBinding;'
OWNER_END='    VkDeviceSize descriptor_buffer_offset{};'
assert configure.count(OWNER_BEGIN)==configure.count(OWNER_END)==1
owner_stage=OWNER_BEGIN+configure.split(OWNER_BEGIN,1)[1].split(OWNER_END,1)[0]
assert 'buffer_cache.BufferOperations(' in owner_stage
assert 'buffer_cache.LookupCPUBuffer(' in owner_stage
assert 'ObtainBuffer(' not in configure.split(OWNER_END,1)[1]
HEADER=(VENDOR/'src/video_core/renderer_vulkan/vk_compute_pipeline.h').read_text()
receipt=HEADER[HEADER.index('struct NativeComputeBufferBinding {'):HEADER.index('struct NativeComputeTexelBinding {')]
ANCHOR='        // Deferred GPU write tracking is a commit, not descriptor staging.\n'
END='        const auto dim = launch.grid;'
blocks=[]
publication=[]
for path in RENDERERS:
    code=path.read_text()
    assert code.count(ANCHOR)==1 and code.count(END)==1
    native=code.split('bool RasterizerVulkan::DispatchNativeCompute(',1)[1].split('\nvoid RasterizerVulkan::DispatchCompute(',1)[0]
    check=native.index('staged_image_tables->MatchesSnapshot(')
    verify=native.index('buffer_cache.LookupCPUBuffer(binding.physical, binding.bytes)')
    commit=native.index('buffer_cache.CommitRegisteredBufferWrite(binding.physical, binding.bytes)')
    dispatch=native.index('cmdbuf.Dispatch(dim[0], dim[1], dim[2]);')
    assert native.index('resources->SameBufferBindings(*after_binding)')<check<verify<dispatch<commit
    assert native.index('if (!current_after_staging) {',check)<verify
    assert native.index('return commit_reject("binding_mapping")')<verify
    assert 'ObtainBuffer(' not in native[native.index(ANCHOR):]
    chunk=code.split(ANCHOR,1)[1].split(END,1)[0]
    blocks.append(ANCHOR+chunk)
    publish=native.index('        // Publish only after the actual dispatch closure was accepted.')
    assert dispatch < publish
    publication.append(native[publish:native.index('        // Scheduler::Record is deferred',publish)])
assert 'if (!staged_buffer_mappings.Matches(' in blocks[0]
assert 'ValidateGpuBufferMappings(' not in blocks[0]
CPP=r'''
#include <algorithm>
#include <array>
#include <cassert>
#include <cstddef>
#include <cstdint>
#include <memory>
#include <mutex>
#include <optional>
#include <utility>
#include <vector>
#include "shader_recompiler/frontend/ampere/native_qmd_compute_environment.h"
#include "video_core/surface.h"
#include "video_core/texture_cache/types.h"
#ifndef VK_NULL_HANDLE
#define VK_NULL_HANDLE 0
#endif
namespace VideoCommon {
enum class ObtainBufferSynchronize { NoSynchronize, FullSynchronize };
enum class ObtainBufferOperation { DoNothing, MarkAsWritten };
}
bool NativeLayoutsReady(bool pipeline, bool pipeline_layout,
                        bool descriptor_set_layout, std::size_t num_descriptor_entries) {
    const auto configure_reject = [](const char*) { return false; };
__LAYOUT_GUARD__
    return true;
}
struct MockImage {
    u64 view{1};
    bool image_pin{true};
    bool view_pin{true};
    u64 guest_gpu_address{0x10000};
    u32 guest_bytes{4096};
    bool storage{};
    u64 sampler{7};
    bool sampler_pin{true};
    bool null_image{};
    VideoCommon::ImageViewId cache_view{1};
    u64 guest_cpu_address{0x4000000};
};
bool NativeImageBindingsReady(const std::vector<MockImage>& images,
                              std::size_t sampled) {
    const auto configure_reject = [](const char*) { return false; };
__REAL_IMAGE_GUARD__
    return true;
}
struct MockGpuMemory {
    bool refuse{};
    bool moved{};
    bool split{};
    std::optional<u64> GpuToCpuAddress(u64 address) {
        if(refuse && address>=0x20000 && address<0x21000) return {};
        return address+0x4000000+(moved ? 0x1000000 : 0)+
               ((split && address>=0x21000 && address<0x22000) ? 0x1000 : 0);
    }
};
struct MockBuffer {
    u64 handle{11};
    bool fallback{};
    u64 Handle() const {return handle;}
    u64 DeviceAddress() const {return handle*0x100000;}
    bool IsFallback() const {return fallback;}
    void MarkUsage(u64,u32) {}
};
struct MockBufferCache {
    std::mutex mutex;
    MockBuffer buffer;
    MockBuffer invalid{33,true};
    u64 reject_address{};
    u64 wrong_offset_address{};
    bool enqueue_accepted{};
    std::vector<std::pair<u64,u32>> writes;
    auto LookupCPUBuffer(u64 address,u32) {
        const auto gpu=address-0x4000000;
        return std::make_pair(gpu==reject_address ? &invalid : &buffer,
                              gpu+(gpu==wrong_offset_address ? 4 : 0));
    }
    void CommitRegisteredBufferWrite(u64 address,u32 bytes) {
        assert(enqueue_accepted);
        writes.emplace_back(address,bytes);
    }
};
struct MockTexel {
    u64 guest_gpu_address;
    u32 guest_bytes;
    bool is_written;
    VideoCore::Surface::PixelFormat format{VideoCore::Surface::PixelFormat::A8B8G8R8_UNORM};
    bool storage{};
    u64 guest_cpu_address{};
};
bool NativeTexelBindingsReady(const std::vector<MockTexel>& texels,
                              std::size_t sampled_texel) {
    const auto configure_reject = [](const char*) { return false; };
__REAL_TEXEL_GUARD__
    return true;
}
using VkBuffer=u64;
using VkDeviceAddress=u64;
using VkDeviceSize=u64;
__RECEIPT__
struct Buffer {
    u64 handle{};
    bool fallback{};
    u64 Handle() const { return handle; }
    u64 DeviceAddress() const { return handle*0x100000; }
    u64 CpuAddr() const { return 0x4000000; }
    bool IsFallback() const { return fallback; }
    bool IsInBounds(u64 a,u32 n) const {
        return a>=CpuAddr() && a-CpuAddr()+n<=0x100000;
    }
    void MarkUsage(u64,u32) {}
};
constexpr VkDeviceSize FALLBACK_BUFFER_SIZE = 0x10000;
struct MockLogicalDevice {
    VkDeviceAddress GetBufferDeviceAddress(VkBuffer) const { return 0; }
};
struct MockDevice {
    bool HasNullDescriptor() const { return true; }
    bool IsBufferDeviceAddressSupported() const { return false; }
    MockLogicalDevice GetLogical() const { return {}; }
};
struct MockRuntime {
    VkBuffer NullStorageBuffer() { return 0; }
};
struct StageCache {
    MockDevice device;
    MockRuntime runtime;
    Buffer initial{11}, merged{22}, invalid{33,true};
    bool changed{}, deleted{}, reject{}, wrong_lookup{};
    unsigned attempts{};
    template<class F> void BufferOperations(F&& f) {
        do { deleted=false; ++attempts; f(); } while(deleted);
    }
    auto ObtainBuffer(u64 a,u32,VideoCommon::ObtainBufferSynchronize sync,
                      VideoCommon::ObtainBufferOperation op) {
        assert(sync==VideoCommon::ObtainBufferSynchronize::FullSynchronize);
        assert(op==VideoCommon::ObtainBufferOperation::DoNothing);
        if(a==0x40000 && reject) return std::pair{&invalid,a};
        if(a==0x40000 && !changed) { changed=true; deleted=true; }
        return std::pair{changed ? &merged : &initial,a};
    }
    auto LookupCPUBuffer(u64 a,u32) {
        return std::pair{wrong_lookup ? &initial : (changed ? &merged : &initial),
                         a-0x4000000};
    }
};
bool StageOwners(const Shader::Ampere::NativeQmdResourcePlan& resources,
                 MockGpuMemory& gpu_memory, StageCache& buffer_cache,
                 const std::vector<MockTexel>& texels,std::vector<u64>& handles) {
    std::vector<MockImage> images;
    const bool with_images=!texels.empty();
    const bool uses_descriptor_buffer=true;
    const size_t num_descriptor_entries=resources.uniform_buffers.size()+
        resources.storage_buffers.size()+texels.size();
    const auto configure_reject = [](const char*) { return false; };
    auto& device = buffer_cache.device;
    const auto mapped=[&](u64 a,u32 n,u64* cpu=nullptr){
        const auto map=[&](u64 addr){ return gpu_memory.GpuToCpuAddress(addr); };
        if (cpu) return Shader::Ampere::NativeQmdContiguousGpuSpanAddress(a,n,map,cpu);
        return Shader::Ampere::NativeQmdContiguousGpuSpan(a,n,map);
    };
__OWNER_STAGE__
    for(const auto& item:accepted) handles.push_back(item.handle);
    assert(accepted.size()==staged.size()+staged_texels.size());
    return true;
}
struct MockPinnedImage {
    VideoCommon::ImageViewId cache_view{1};
    std::shared_ptr<u8> image_pin=std::make_shared<u8>(0);
    std::shared_ptr<u8> view_pin=std::make_shared<u8>(0);
    bool is_written=true;
    bool null_image{};
    u64 guest_gpu_address=0x50000;
    u64 guest_cpu_address=0x4050000;
    u32 guest_bytes=4096;
    bool guest_noncontiguous{};
};
struct MockPinnedLifetime { std::vector<MockPinnedImage> images; };
struct MockPackedBacking {
    u64 gpu_addr{},cpu_addr{};
    u32 guest_size_bytes{};
    u64 Handle() const {return 1;}
};
struct MockPackedView {
    MockPackedBacking backing{};
    struct {u32 width{},height{};} size;
    const MockPackedBacking* NativeBackingImage() const {return &backing;}
};
const MockPackedBacking* NativePackedR16Backing(const MockPackedView& view,int) {
    return view.NativeBackingImage();
}
struct MockPackedR16 {
    VideoCommon::ImageViewId cache_view{};
    u64 original{},guest_cpu_address{};
    u32 guest_bytes{};
    struct {u32 width{},height{};} extent;
    bool Overlaps(u64 address,u32 bytes) const {
        return address<guest_cpu_address+guest_bytes && guest_cpu_address<address+bytes;
    }
};
struct MockTextureCache {
    std::mutex mutex;
    bool valid_channel=true;
    std::vector<VideoCommon::ImageId> writes;
    bool NativeChannelMatches(int, MockGpuMemory&) {return valid_channel;}
    std::optional<VideoCommon::ImageId> ResolveNativePinnedImage(
        VideoCommon::ImageViewId id, const std::shared_ptr<u8>& image_pin,
        const std::shared_ptr<u8>& view_pin, bool) {
        if(id.Value()!=1 || !image_pin || !view_pin) return {};
        return VideoCommon::ImageId{7};
    }
    MockPackedView GetImageView(VideoCommon::ImageViewId) const {return {};}
    void MarkModification(VideoCommon::ImageId id) {writes.push_back(id);}
};
inline bool NativeComputeReject(int) { return false; }
struct MockRasterizer {
    MockTextureCache texture_cache;
    std::shared_ptr<MockPinnedLifetime> pinned_lifetime;
    int engine{},device{};
    std::shared_ptr<MockPackedR16> packed_r16;
    int* kepler_compute=&engine;
    std::unique_ptr<MockGpuMemory> gpu_memory=std::make_unique<MockGpuMemory>();
    MockBufferCache buffer_cache;
    std::vector<MockTexel> texels;
    Shader::Ampere::NativeQmdContiguousSpanCache contiguous_spans;
    std::unique_ptr<Shader::Ampere::NativeQmdResourcePlan> resources=
        std::make_unique<Shader::Ampere::NativeQmdResourcePlan>();
    bool Commit(bool remap_after_staging=false, bool enqueue_success=true) {
        const auto& native_texels=texels;
        contiguous_spans.Clear();
        Shader::Ampere::NativeQmdPhysicalBufferSnapshot staged_buffer_mappings{};
        if (!staged_buffer_mappings.Capture(
                *resources, [this](u64 address) {
                    return gpu_memory->GpuToCpuAddress(address);
                }, &contiguous_spans))
            return false;
        // Descriptor receipts deliberately retain the original handle and
        // offset even if a later lookup returns another owner.
        std::vector<NativeComputeBufferBinding> staged_native_buffers;
        auto stage=[&](u64 gpu,u32 bytes,bool written) {
            const auto physical=gpu_memory->GpuToCpuAddress(gpu);
            if(!physical) return false;
            staged_native_buffers.push_back({11,11*0x100000,gpu,bytes,gpu,*physical,written});
            return true;
        };
        for(const auto& u:resources->uniform_buffers)
            if(!stage(u.gpu_address,u.bytes,false))return false;
        for(const auto& s:resources->storage_buffers)
            if(!stage(s.gpu_address,s.bytes,s.is_written))return false;
        for(const auto& t:texels)
            if(!stage(t.guest_gpu_address,t.guest_bytes,t.is_written))return false;
        buffer_cache.enqueue_accepted=false;
        // Simulate a guest remapping otherwise fully contiguous VA pages
        // after ConfigureNative staged buffers but before write-commit.
        if (remap_after_staging) gpu_memory->moved=true;
__COMMIT__
        if(!enqueue_success) return false;
        buffer_cache.enqueue_accepted=true;
        assert(buffer_commit_lock.owns_lock());
        assert(!pinned_lifetime || texture_commit_lock.owns_lock());
__PUBLISH__
        assert(!texture_commit_lock.owns_lock() && !buffer_commit_lock.owns_lock());
        return true;
    }
};
int main() {
    assert(!NativeLayoutsReady(false,true,true,1));
    assert(!NativeLayoutsReady(true,false,true,1));
    assert(!NativeLayoutsReady(true,true,false,1));
    assert(NativeLayoutsReady(true,true,false,0)); // no descriptor shader
    assert(NativeLayoutsReady(true,true,true,1));
    std::vector<MockImage> images(2);
    images[1].storage=true; images[1].sampler=VK_NULL_HANDLE;
    assert(NativeImageBindingsReady(images,1));
    images[0].sampler_pin=false;
    assert(!NativeImageBindingsReady(images,1));
    images[0].sampler_pin=true; images[1].view_pin=false;
    assert(!NativeImageBindingsReady(images,1));
    images[1].view_pin=true; images[1].sampler=7;
    assert(!NativeImageBindingsReady(images,1));
    images[1].sampler=VK_NULL_HANDLE; images[1].storage=false;
    assert(!NativeImageBindingsReady(images,1));
    images[1].storage=true; images[0].guest_bytes=0;
    assert(!NativeImageBindingsReady(images,1));
    images[0].guest_bytes=4096; images[0].image_pin=false;
    assert(!NativeImageBindingsReady(images,1));
    images[0].image_pin=true;
    assert(NativeImageBindingsReady(images,1));
    std::vector<MockTexel> checked_texels{
        MockTexel{0x10000,4096,false},MockTexel{0x20000,4096,true}};
    checked_texels[1].storage=true;
    assert(NativeTexelBindingsReady(checked_texels,1));
    checked_texels[0].format=VideoCore::Surface::PixelFormat::Invalid;
    assert(!NativeTexelBindingsReady(checked_texels,1));
    checked_texels[0].format=VideoCore::Surface::PixelFormat::A8B8G8R8_UNORM;
    checked_texels[1].storage=false;
    assert(!NativeTexelBindingsReady(checked_texels,1));
    checked_texels[1].storage=true;
    checked_texels[0].guest_gpu_address=0;
    assert(!NativeTexelBindingsReady(checked_texels,1));
    checked_texels[0].guest_gpu_address=0x10000;
    assert(NativeTexelBindingsReady(checked_texels,1));
    MockRasterizer renderer;
    auto& plan=*renderer.resources;
    using Shader::Ampere::NativeQmdStorageBinding;
    plan.storage_buffers.push_back(NativeQmdStorageBinding{0x10000,16,false,true});
    plan.storage_buffers.push_back(NativeQmdStorageBinding{0x20000,0x3000,true,true});
    std::vector<MockTexel> stage_texels{{0x40000,4096,true}};
    stage_texels[0].guest_cpu_address=0x4040000;
    StageCache stage_cache;
    std::vector<u64> handles;
    assert(StageOwners(plan,*renderer.gpu_memory,stage_cache,stage_texels,handles));
    assert(stage_cache.attempts==2 && handles.size()==3);
    assert(std::all_of(handles.begin(),handles.end(),[](u64 h){return h==22;}));
    handles.clear();
    StageCache rejected_stage;
    rejected_stage.reject=true;
    assert(!StageOwners(plan,*renderer.gpu_memory,rejected_stage,stage_texels,handles));
    assert(handles.empty());
    stage_cache.wrong_lookup=true;
    assert(!StageOwners(plan,*renderer.gpu_memory,stage_cache,stage_texels,handles));
    assert(handles.empty());
    assert(renderer.Commit());
    assert(renderer.buffer_cache.writes.size()==1);
    assert(renderer.buffer_cache.writes[0].first==0x4020000);
    renderer.buffer_cache.writes.clear();
    assert(!renderer.Commit(true));
    assert(renderer.buffer_cache.writes.empty());
    renderer.gpu_memory->moved=false;
    assert(renderer.Commit());
    renderer.buffer_cache.writes.clear();
    // A contiguous guest VA with an independently remapped interior
    // 4 KiB page must fail before any GPU-dirty mark, even if its first
    // GMMU page still resolves to the same physical address.
    renderer.gpu_memory->split=true;
    assert(!renderer.Commit());
    assert(renderer.buffer_cache.writes.empty());
    renderer.gpu_memory->split=false;
    assert(renderer.Commit());
    renderer.buffer_cache.writes.clear();
    // Mapping preflight runs to completion before any cache dirty marking.
    renderer.gpu_memory->refuse=true;
    assert(!renderer.Commit());
    assert(renderer.buffer_cache.writes.empty());
    renderer.gpu_memory->refuse=false;
    plan.storage_buffers[1].known_size=false;
    assert(!renderer.Commit());
    assert(renderer.buffer_cache.writes.empty());
    plan.storage_buffers[1].known_size=true;
    plan.storage_buffers[1].gpu_address=0;
    assert(!renderer.Commit());
    assert(renderer.buffer_cache.writes.empty());
    plan.storage_buffers[1].gpu_address=0x20000;
    plan.storage_buffers[1].is_written=false;
    assert(renderer.Commit() && renderer.buffer_cache.writes.empty());
    plan.storage_buffers[1].is_written=true;
    renderer.buffer_cache.buffer.handle=0;
    assert(!renderer.Commit());
    assert(renderer.buffer_cache.writes.empty());
    renderer.buffer_cache.buffer.handle=11;
    renderer.buffer_cache.reject_address=0x10000; // read-only descriptor
    assert(!renderer.Commit() && renderer.buffer_cache.writes.empty());
    renderer.buffer_cache.reject_address=0;
    renderer.buffer_cache.wrong_offset_address=0x10000;
    assert(!renderer.Commit() && renderer.buffer_cache.writes.empty());
    renderer.buffer_cache.wrong_offset_address=0;
    assert(!renderer.Commit(false,false) && renderer.buffer_cache.writes.empty());
    // All write targets must be validated before the first dirty mark.
    plan.storage_buffers.push_back(NativeQmdStorageBinding{0x30000,16,true,true});
    renderer.buffer_cache.reject_address=0x30000;
    assert(!renderer.Commit());
    assert(renderer.buffer_cache.writes.empty());
    renderer.buffer_cache.reject_address=0;
    assert(renderer.Commit());
    assert(renderer.buffer_cache.writes.size()==2);
    assert(renderer.buffer_cache.writes[0].first==0x4020000);
    assert(renderer.buffer_cache.writes[1].first==0x4030000);
    // The newer P2.2 texel path must share the SAME preflight-before-dirty
    // transaction, not be omitted by an obsolete storage-only fixture.
    renderer.buffer_cache.writes.clear();
    renderer.texels.push_back(MockTexel{0x40000,4096,true});
    renderer.buffer_cache.reject_address=0x40000;
    assert(!renderer.Commit());
    assert(renderer.buffer_cache.writes.empty());
    renderer.buffer_cache.reject_address=0;
    assert(renderer.Commit());
    assert(renderer.buffer_cache.writes.size()==3);
    assert(renderer.buffer_cache.writes[2].first==0x4040000);
    renderer.buffer_cache.writes.clear();
    renderer.texels[0].is_written=false;
    assert(renderer.Commit());
    assert(renderer.buffer_cache.writes.size()==2);
    // Images are not marked until enqueue and all descriptors pass preflight.
    renderer.pinned_lifetime=std::make_shared<MockPinnedLifetime>();
    auto& bindings=renderer.pinned_lifetime->images;
    bindings.emplace_back();
    bindings.push_back(bindings.front());
    assert(renderer.Commit());
    assert(renderer.texture_cache.writes.size()==1);
    renderer.texture_cache.writes.clear();
    bindings[1].view_pin.reset();
    renderer.buffer_cache.writes.clear();
    assert(!renderer.Commit());
    assert(renderer.texture_cache.writes.empty() && renderer.buffer_cache.writes.empty());
    bindings[1]=bindings[0];
    bindings[1].guest_cpu_address++;
    assert(!renderer.Commit());
    assert(renderer.texture_cache.writes.empty());
    bindings[1]=bindings[0];
    renderer.buffer_cache.reject_address=0x30000;
    assert(!renderer.Commit());
    assert(renderer.texture_cache.writes.empty());
    renderer.buffer_cache.reject_address=0;
    renderer.buffer_cache.writes.clear();
    assert(!renderer.Commit(false,false));
    assert(renderer.buffer_cache.writes.empty());
    assert(renderer.texture_cache.writes.empty());
    bindings[0].is_written=bindings[1].is_written=false;
    assert(renderer.Commit());
    assert(renderer.texture_cache.writes.empty());
}
'''.replace('__PUBLISH__',publication[0]).replace('__COMMIT__',blocks[0]).replace('__LAYOUT_GUARD__',layout_guard).replace(
    '__REAL_IMAGE_GUARD__',image_guard).replace('__REAL_TEXEL_GUARD__',texel_guard).replace('__OWNER_STAGE__',owner_stage).replace('__RECEIPT__',receipt)
boost_caches=sorted((Path.home()/'.cache').glob(
    'ps5-eden-*/source/.cache/cpm/boost/boost-*/libs'))
includes=[ROOT/'vendor/sources/eden-cpm/fmt/12.1.0/include',
          ROOT/'vendor/encore-active/eden/src',
          ROOT/'vendor/encore-active/eden/src',
          ROOT/'vendor/sources/eden/src']
if boost_caches:
    includes.extend(sorted(p for p in boost_caches[-1].rglob('include')
                           if (p/'boost').is_dir()))
env=dict(os.environ)
sdk=Path('/Library/Developer/CommandLineTools/SDKs/MacOSX15.4.sdk')
if sdk.exists():env['SDKROOT']=str(sdk)
compilers=list(dict.fromkeys(filter(None,(shutil.which('clang++'),shutil.which('g++')))))
assert compilers
with tempfile.TemporaryDirectory(prefix='encore-write-commit-') as temp:
    fixture=Path(temp)/'real-commit.cpp';fixture.write_text(CPP)
    for cxx in compilers:
        for opt in (0,2):
            exe=Path(temp)/f'{Path(cxx).name}-O{opt}'
            cmd=[cxx,'-std=c++20',f'-O{opt}','-Wall','-Wextra','-Werror',
                 '-Wno-unused-parameter','-DFMT_HEADER_ONLY',
                 '-fsanitize=undefined','-fno-sanitize-recover=all']
            cmd+=['-I'+str(p) for p in includes]
            cmd+=[str(fixture),'-o',str(exe)]
            built=subprocess.run(cmd,env=env,capture_output=True,text=True,timeout=70)
            assert built.returncode==0,(cxx,built.stderr[-3500:])
            run=subprocess.run([str(exe)],env=env,capture_output=True,text=True,timeout=20)
            assert run.returncode==0,(cxx,run.stderr[-3500:])
            print('P2_3_NATIVE_STORAGE_COMMIT_AFTER_SNAPSHOT_PASS',Path(cxx).name,
                  f'O{opt}', 'mappings=full', 'physical_remap=refused', 'interior_page=refused',
                  'missing_layout=refused', 'missing_image_pin=refused',
                  'wrong_image_kind=refused', 'invalid_texel_format=refused',
                  'writes=known', 'owners=1', 'merged_stage=restarted', 'stale_owner=refused', 'read_only_owner=checked', 'enqueue_failure_clean=1',flush=True)
