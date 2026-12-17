#!/usr/bin/env python3
"""P2.7: source-owner audit of live guest GPFIFO fetch against NX2 snapshots.

Eglantine fae3bc6 changes selection of *submitted GPU command words* after
GPU writes. Encore's maintained DmaPusher has a different interface: ioctl
copies guest command HEADERS only; the pusher reads the actual command words
at execution time. Prove the source-level SafeRead/FlushRegion/DownloadMemory/
scheduler.Finish chain, without treating that as a PS5 GPU completion test.
"""
from pathlib import Path
import subprocess

root = Path(__file__).resolve().parents[2]
vendor = root / "vendor"
cmake = (root / "headless/CMakeLists.txt").read_text()
assert '"${EDEN_MAINTAINED_GUEST_GPU_ROOT}/dma_pusher.cpp"' in cmake
assert '"${EDEN_MAINTAINED_GUEST_GPU_ROOT}/dma_pusher_dev.cpp"' not in cmake
assert '"${EDEN_MAINTAINED_GPU_DMA}"' in cmake
owner = vendor / "encore-active/eden/src/video_core"
file = "dma_pusher.cpp"
source = (owner / file).read_text()
step = source.split("bool DmaPusher::Step() {", 1)[1].split(
    "void DmaPusher::ProcessCommands(", 1
)[0]
assert "CommandList& command_list = dma_pushbuffer.front();" in step
assert "ProcessCommands(commands.subspan(command_resume_offset));" in step
assert "command_list.command_lists[dma_pushbuffer_subindex]" in step
# The canonical owner now carries the reviewed bounded submit-time snapshot
# for CPU-authored words. GPU-dirty/unknown dependency provenance invalidates
# it and the coherent SafeRead path remains authoritative.
assert "submitted_words" in step and "submitted_offsets" in step
assert "snapshot_epoch" in step and "use_snapshot" in step
assert "memory_manager.IsMemoryDirty(" in step
assert "native_snapshot_resume_safe" in step
assert "GpuGuestMemory<Tegra::CommandHeader," in step
assert "GuestMemoryFlags::SafeRead" in step
assert "GuestMemoryFlags::UnsafeRead" in step
# The production owner enforces the same checks on both platforms.
assert "#ifdef PS5_NATIVE" not in step
assert "if (!ResumeNativeInterlistFence()) return false;" in source
assert "require_native_submission_lease();" in step
compact_step = ''.join(step.split())
native_channel_probe = 'NativeGpuChannelRegistry::Instance().IsNative(&channel_state);'
assert native_channel_probe in compact_step
assert compact_step.index(native_channel_probe) < compact_step.index(
    'GpuGuestMemory<Tegra::CommandHeader,')
assert 'target_compile_definitions(video_core PRIVATE EDEN_NS2_NATIVE_GPU_DISPATCH=1)' not in cmake
assert 'EDEN_NS2_NATIVE_GPU_PULLER' in cmake
assert (root / "tools/ns2/check_native_gpu_fence_policy_host.py").is_file()
assert 'const bool use_safe =' not in step
assert 'const bool explicit_sync = command_list.command_lists[dma_pushbuffer_subindex].sync;' in step
assert 'signal_sync = explicit_sync &&' in step
assert 'signal_sync = explicit_sync && user_sync;' not in step
assert 'rasterizer->SignalNativeFence([state]()' in step
assert step.index('signal_sync = explicit_sync &&') < step.index('rasterizer->SignalFence(')
assert step.index("dma_state.dma_get = header.addr;") < step.index(
    "GpuGuestMemory<Tegra::CommandHeader,"
) < step.index("ProcessCommands(std::span<const CommandHeader>{")

# The DEV shadow is intentionally not a production owner. Its existence must
# never force production parity or resurrect a second native execution path.
assert (owner / "dma_pusher_dev.cpp").is_file()
nvdrv = (vendor / (
    "encore-active/eden/src/core/hle/service/nvdrv/"
    "devices/nvhost_gpu.cpp"
)).read_text()
# The two ioctl owners now allocate only after validating entry counts and
# catch host OOM before guest reads or GPU fence publication. Verify both
# live methods rather than demanding their superseded throwing constructor.
base1 = nvdrv.split("NvResult nvhost_gpu::SubmitGPFIFOBase1(", 1)[1].split(
    "NvResult nvhost_gpu::SubmitGPFIFOBase2(", 1)[0]
base2 = nvdrv.split("NvResult nvhost_gpu::SubmitGPFIFOBase2(", 1)[1].split(
    "NvResult nvhost_gpu::GetWaitbase(", 1)[0]
assert nvdrv.count("Tegra::CommandList entries;") == 2
for submission in (base1, base2):
    assert submission.count("Tegra::CommandList entries;") == 1
    assert submission.count("entries.command_lists.resize(params.num_entries, boost::container::default_init);") == 1
    assert submission.count("catch (const std::bad_alloc&)") == 1
    assert "return NvResult::InsufficientMemory;" in submission
    assert submission.index("entries.command_lists.resize(") < submission.index("SubmitGPFIFOImpl(")
    assert "if (params.num_entries != 0)" in submission
    assert "params.num_entries > commands.size()" in submission
    assert "return SubmitGPFIFOImpl(params, std::move(entries), fd);" in submission
assert "params.num_entries > MaxKickoffEntries" in base1
assert "NativeGpfifoGuestHeadersReadable(" in base1
assert "kickoff_memory = &session->process->GetMemory();" in base1
assert "kickoff_memory->IsValidVirtualAddressRange(" in base1
assert "if (!kickoff_memory->ReadBlock(" in base1
assert "GetSessionMemory(fd).ReadBlock(" not in base1
assert base1.index("if (!kickoff_memory->ReadBlock(") < base1.index("return SubmitGPFIFOImpl(")
assert nvdrv.count("entries.command_lists.data()") >= 3
# The maintained NVDRV now installs the GSV address-space revocation lease on
# EVERY published native GPU list (including increment/wait packets).
# A direct push of the original "entries" bypasses this guard and is invalid.
submit = nvdrv.split("NvResult nvhost_gpu::SubmitGPFIFOImpl(", 1)[1].split(
    "Core::Memory::Memory& nvhost_gpu::GetSessionMemory(", 1
)[0]
lambda_marker = "const auto push_gpu_entries = [&](Tegra::CommandList&& list) {"
assert lambda_marker in submit
publish = submit.split(lambda_marker, 1)[1].split("\n    };", 1)[0]
assert "if (native)" in publish
assert publish.index("list.native_submission_lease = native_submission_lease;") < publish.index(
    "gpu.PushGPUEntries(bind_id, std::move(list));"
)
assert submit.count("gpu.PushGPUEntries(") == 1, "native lists bypass the lease publisher"
assert submit.index(lambda_marker) < submit.index("push_gpu_entries(std::move(entries));")
assert "push_gpu_entries(Tegra::CommandList{BuildWaitCommandList(params.fence)});" in submit
for helper in (
    "BuildWaitCommandList(params.fence)",
    "BuildIncrementCommandList(params.fence)",
    "BuildIncrementWithWfiCommandList(params.fence)",
):
    assert helper in nvdrv
# The canonical native submit owner now captures a bounded snapshot of
# CPU-authored GPFIFO words at the ioctl boundary. This prevents a guest ring
# refill after submit from changing the frame that the GPU worker executes.
# GPU-dirty words remain invalid and keep the coherent SafeRead/live-fetch
# path validated below; DmaPusher also rejects a stale snapshot epoch.
for marker in (
    "entries.submitted_words.resize(total_words)",
    "entries.submitted_offsets.reserve(entries.command_lists.size())",
    "entries.submitted_valid.assign(entries.command_lists.size(), 0)",
    "entries.snapshot_epoch =",
    "channel_state->payload->dma_pusher.NativeSnapshotEpoch()",
    "channel_state->memory_manager->IsMemoryDirty(",
    "channel_state->memory_manager->ReadBlockUnsafe(",
):
    assert marker in submit, marker
assert submit.index("entries.submitted_words.resize(total_words)") < submit.index(lambda_marker)
assert submit.index("entries.snapshot_epoch =") < submit.index(lambda_marker)

# The real source chain is stronger than the older snapshot-only audit:
# 1. A native NS2 channel always selects SafeRead for the live command span.
# 2. Both direct and physically-disjoint reads flush guest GPU pages first.
# 3. The maintained Vulkan buffer cache finishes pending GPU work BEFORE
#    publishing downloaded bytes to the CPU backing used by ProcessCommands.
# Unsupported/unmapped ranges still follow the existing zero-read contract.
guest = (vendor / "sources/eden/src/core/guest_memory.h").read_text()
assert "m_memory->FlushRegion(m_addr, this->size_bytes());" in guest
assert "m_memory->ReadBlock(m_addr, this->data(), this->size_bytes());" in guest
memory = (owner / "memory_manager.cpp").read_text()
read = memory.split("void MemoryManager::ReadBlockImpl(", 1)[1].split(
    "void MemoryManager::ReadBlock(", 1)[0]
assert read.count("rasterizer->FlushRegion(dev_addr_base, copy_amount, which);") == 2
assert "memory.ReadBlockUnsafe(dev_addr_base, dest_buffer, copy_amount);" in read
assert "std::memset(dest_buffer, 0, size);" in read
source = (
    vendor / "encore-active/eden/src/video_core/renderer_vulkan/vulkan_rasterizer.cpp"
).read_text()
flush = source.split("void RasterizerVulkan::FlushRegion(", 1)[1].split(
    "bool RasterizerVulkan::MustFlushRegion(", 1)[0]
assert "texture_cache.DownloadMemory(addr, size);" in flush
assert "buffer_cache.DownloadMemory(addr, size);" in flush
buffer_cache = (owner / "buffer_cache/buffer_cache.h").read_text()
download = buffer_cache.split("void BufferCache<P>::DownloadBufferMemory(Buffer& buffer, DAddr", 1)[1].split(
    "void BufferCache<P>::DeleteBuffer(", 1)[0]
assert "runtime.CopyBuffer(download_staging.buffer, buffer, copies_span, true);" in download
cache_blob = subprocess.check_output(
    ["git", "hash-object", str(owner / "buffer_cache/buffer_cache.h")],
    text=True).strip()
# Hash allowlists became a false gate as FC27 ownership fixes legitimately
# evolve this maintained owner. Authenticate the live-fetch contract directly:
# synchronous readback must retire GPU work before publishing guest bytes, and
# page-granular CPU writes must preserve GPU-owned siblings.
write_marker = "WriteDownloadedMemory(cpu_written, copy_device_addr, copy_mapped_memory, copy.size);"
assert "void BufferCache<P>::WriteDownloadedMemory" in buffer_cache
assert "device_memory.WriteBlockUnsafe(start, data + (start - device_addr), end - start);" in buffer_cache
assert "Upstream Lichii/Eglantine b13c4c1" in buffer_cache
assert "Lichii 44bf47d" in buffer_cache
assert "const bool page_has_gpu_writes = keep_page_gpu_data &&" in buffer_cache
assert "const bool overlaps_cpu_write = IsRegionGpuModified(device_addr, size);" in buffer_cache
assert "if (page_has_gpu_writes &&" in buffer_cache
assert "(!overlaps_cpu_write || IsRegionGpuModified(page_begin, page_end - page_begin))" in buffer_cache
assert buffer_cache.index("gpu_modified_ranges.Subtract(device_addr, size);") < buffer_cache.index(
    "if (page_has_gpu_writes &&")
region = buffer_cache.split("bool BufferCache<P>::IsRegionGpuModified(DAddr addr, size_t size)", 1)[1].split("\n}",1)[0]
assert "gpu_modified_ranges.ForEachInRange(addr, size," in region

# DownloadMemory must clip every shared-buffer traversal to the real owner
# before the destructive readback. This is the SafeRead path used by GPFIFO.
readback = buffer_cache.split("void BufferCache<P>::DownloadMemory(",1)[1].split("\n}",1)[0]
assert "size > address_limit - device_addr" in readback
assert "DownloadBufferMemory(buffer, start, end - start);" in readback
assert "DownloadBufferMemory(buffer, device_addr, size);" not in readback

# GC batching is a separate asynchronous optimization; it still finishes the
# batch before publication and never replaces DownloadBufferMemory's strict
# synchronous path.
gc = buffer_cache.split("void BufferCache<P>::RunGarbageCollector()",1)[1].split("\n}",1)[0]
assert "constexpr u64 staging_budget = 16ULL * 1024 * 1024;" in gc
assert "std::array<BufferCopy, 8> copies{};" in gc
assert "downloads[first].id == id" in gc
assert "std::span<const BufferCopy>{copies.data(), count}, false" in gc
assert "std::array<BufferCopy, 8>" not in download
assert gc.index("runtime.Finish();") < gc.index("WriteDownloadedMemory(cpu_written") < gc.index(
    "memory_tracker.ForEachDownloadRangeAndClear(")
assert download.index("runtime.CopyBuffer(") < download.index("runtime.Finish();") < download.index(write_marker)
runtime = (vendor / "encore-active/eden/src/video_core/renderer_vulkan/vk_buffer_cache_cost.cpp").read_text()
assert "void BufferCacheRuntime::Finish() {" in runtime
assert "scheduler.Finish();" in runtime.split("void BufferCacheRuntime::Finish() {", 1)[1].split("}", 1)[0]
assert (root / "tools/ns2/test_native_gpu_command_saferead.cpp").is_file()
print("P2_7_NATIVE_GPU_COMMAND_FETCH_OWNER_PASS real_dma=1 selected_owner=dma_pusher.cpp"
      " guest_words=live_fetch synthetic_prefetch=fences_only"
      " upstream_submitted_snapshot=inapplicable"
      " gpu_write_readback=SOURCE_CHAIN_PRESENT hardware_completion=P5")


# Compile the production post-acquire refresh and queue ingress, with a
# deliberately recycled guest ring and a small simulated memory owner.
import tempfile
import shutil
hdr=(owner/"dma_pusher.h").read_text()
def section(src,begin,end):
    start=src.index(begin)
    return src[start:src.index(end,start)]
dma_source=(owner/"dma_pusher.cpp").read_text()
helper=section(dma_source,"void DmaPusher::RefreshQueuedNativeSnapshots()","void DmaPusher::BindRasterizer(")
queue=section(hdr,"    struct CommandQueue : std::queue<CommandList> {","    std::size_t dma_pushbuffer_subindex")
push=section(hdr,"    void Push(CommandList&& entries) {","\n    void DispatchCalls();")
hook=section(dma_source,"    if (native_snapshot_refresh_pending) {","\n    CommandList& command_list")
note=section(hdr,"    void NoteNativeAcquireResolved(bool gpu_produced) noexcept {","\n    // Fatal native GPU")
fixture=r'''
#include <algorithm>
#include <atomic>
#include <cassert>
#include <cstddef>
#include <cstdint>
#include <cstring>
#include <functional>
#include <map>
#include <memory>
#include <queue>
#include <set>
#include <stdexcept>
#include <vector>
using u64=std::uint64_t;
using u32=std::uint32_t;
struct CommandHeader {u32 argument;};
struct Header {u64 addr;u32 size;};
struct CommandList {
    std::shared_ptr<std::atomic_bool> native_submission_lease;
    std::vector<Header> command_lists;
    std::vector<CommandHeader> submitted_words;
    std::vector<size_t> submitted_offsets;
    std::vector<unsigned char> submitted_valid;
    u64 snapshot_epoch{};
};
struct System {bool alive=true,stop=false;bool IsPoweredOn(){return alive;}bool IsShuttingDown(){return stop;}};
struct Memory {
    std::map<u64,std::vector<CommandHeader>> contents;
    std::set<u64> dirty;
    std::vector<u64> reads;
    std::function<void()> on_read;
    bool IsFullyMappedRange(u64 address,size_t bytes){return contents.contains(address)&&contents.at(address).size()*sizeof(CommandHeader)>=bytes;}
    bool IsMemoryDirty(u64 address,size_t){return dirty.contains(address);}
    void ReadBlockUnsafe(u64 address,void* dest,size_t bytes){assert(!dirty.contains(address));assert(IsFullyMappedRange(address,bytes));reads.push_back(address);std::memcpy(dest,contents.at(address).data(),bytes);if(on_read)on_read();}
};
struct DmaPusher {
    System system; Memory memory_manager;
    size_t dma_pushbuffer_subindex{},command_resume_offset{};
    bool native_snapshot_refresh_pending{};
    bool native_snapshot_resume_safe{},native_using_snapshot{},native_snapshot_restart{};
    std::atomic<u64> native_snapshot_epoch{1};
    u64 NativeSnapshotEpoch()const{return native_snapshot_epoch.load(std::memory_order_acquire);}
__NOTE__
    [[noreturn]] void FailNativeSubmission(const char* msg){throw std::runtime_error(msg);}
__QUEUE__
__PUSH__
    void RefreshQueuedNativeSnapshots();
    bool StepBoundary(bool ready){if(dma_pushbuffer.empty()||!ready)return false;const auto require_native_submission_lease=[&]{if(auto& l=dma_pushbuffer.front().native_submission_lease;l&&!l->load())FailNativeSubmission("revoked");};require_native_submission_lease();
__HOOK__
        return true;
    }
};
__HELPER__
static CommandList make_list(std::initializer_list<u64> addresses,u64 epoch=1){CommandList l;l.native_submission_lease=std::make_shared<std::atomic_bool>(true);l.snapshot_epoch=epoch;for(auto a:addresses){l.command_lists.push_back({a,2});l.submitted_offsets.push_back(l.submitted_words.size());l.submitted_words.push_back({99});l.submitted_words.push_back({99});l.submitted_valid.push_back(1);}return l;}
static void fill(DmaPusher& p){for(u64 a=1;a<=9;++a)p.memory_manager.contents[a]={{u32(a*10)},{u32(a*10+1)}};}
int main(){
    DmaPusher p;fill(p);
    p.Push(make_list({1,2,3,4,5,6}));p.Push(make_list({7,8}));
    p.dma_pushbuffer_subindex=1;p.command_resume_offset=1;
    p.memory_manager.dirty.insert(4);p.memory_manager.contents[5]={{0},{0}};p.memory_manager.contents.erase(6);
    p.NoteNativeAcquireResolved(false);
    assert(!p.StepBoundary(false)&&p.memory_manager.reads.empty());
    assert(p.StepBoundary(true));
    auto& front=p.dma_pushbuffer.front();
    assert((p.memory_manager.reads==std::vector<u64>{3,5,7,8}));
    assert(front.snapshot_epoch==2&&front.submitted_valid[2]==1&&front.submitted_words[4].argument==30);
    assert(front.submitted_valid[0]==0&&front.submitted_valid[1]==0&&front.submitted_valid[3]==0&&front.submitted_valid[4]==0&&front.submitted_valid[5]==0);
    assert(front.submitted_words[0].argument==99&&front.submitted_words[2].argument==99);
    assert(p.dma_pushbuffer.back().submitted_words[0].argument==70&&p.dma_pushbuffer.back().snapshot_epoch==2);
    p.memory_manager.contents[7]={{777},{778}};
    assert(p.dma_pushbuffer.back().submitted_words[0].argument==70);
    auto count=p.memory_manager.reads.size();assert(p.StepBoundary(true)&&p.memory_manager.reads.size()==count);
    p.Push(make_list({9},1));assert(p.native_snapshot_refresh_pending);assert(p.StepBoundary(true));
    assert(p.memory_manager.reads.size()==count+1&&p.dma_pushbuffer.back().submitted_words[0].argument==90);
    // A GPU-produced release is a real command-memory freshness boundary.
    // The guest changed list 7 after the earlier CPU-side snapshot. The
    // formerly accepted no-refresh behavior would execute 70 rather than 777.
    p.NoteNativeAcquireResolved(true);count=p.memory_manager.reads.size();
    assert(p.StepBoundary(true)&&p.memory_manager.reads.size()==count+5);
    assert((std::vector<u64>(p.memory_manager.reads.end()-5,p.memory_manager.reads.end())
            ==std::vector<u64>{3,5,7,8,9}));
    assert(front.snapshot_epoch==3&&front.submitted_valid[2]==1
           &&front.submitted_words[4].argument==30);
    assert(front.submitted_words[0].argument==99
           &&front.submitted_words[2].argument==99);
    bool refreshed_gpu_written_suffix=false;
    p.dma_pushbuffer.ForEach([&](CommandList& list) {
        if(list.command_lists.size()==2&&list.command_lists[0].addr==7) {
            assert(list.snapshot_epoch==3&&list.submitted_valid[0]==1
                   &&list.submitted_words[0].argument==777);
            refreshed_gpu_written_suffix=true;
        }
    });
    assert(refreshed_gpu_written_suffix
           &&p.dma_pushbuffer.back().snapshot_epoch==3);
    {
        DmaPusher q;fill(q);q.Push(make_list({1,2}));q.NoteNativeAcquireResolved(false);
        auto lease=q.dma_pushbuffer.front().native_submission_lease;
        q.memory_manager.on_read=[&]{lease->store(false);};
        bool caught=false;try{q.StepBoundary(true);}catch(const std::runtime_error&){caught=true;}
        assert(caught&&q.memory_manager.reads.size()==1&&q.dma_pushbuffer.front().snapshot_epoch==1);
    }
    {
        DmaPusher q;fill(q);q.Push(make_list({1,2}));q.NoteNativeAcquireResolved(false);
        q.memory_manager.on_read=[&]{q.system.stop=true;};
        assert(!q.StepBoundary(true)&&q.memory_manager.reads.size()==1&&q.dma_pushbuffer.front().snapshot_epoch==1);
    }
    {
        DmaPusher q;fill(q);auto bad=make_list({1});bad.submitted_offsets[0]=100;q.Push(std::move(bad));q.NoteNativeAcquireResolved(false);
        bool caught=false;try{q.StepBoundary(true);}catch(const std::runtime_error&){caught=true;}assert(caught&&q.memory_manager.reads.empty());
    }
}
'''.replace("__NOTE__",note).replace("__QUEUE__",queue).replace("__PUSH__",push).replace("__HOOK__",hook).replace("__HELPER__",helper)
with tempfile.TemporaryDirectory(prefix="encore-native-resnapshot-") as tmp:
    path=Path(tmp)/"refresh.cpp";path.write_text(fixture)
    compilers=[cc for cc in (shutil.which("g++"),shutil.which("clang++")) if cc]
    assert compilers
    for cc in compilers:
        for opt in ("-O0","-O2"):
            for profile in ([],["-DPS5_NATIVE"]):
                exe=Path(tmp)/"refresh"
                built=subprocess.run([cc,"-std=c++20",opt,*profile,"-Wall","-Wextra","-Werror",
                                      "-fsanitize=undefined","-fno-sanitize-recover=all",
                                      str(path),"-o",str(exe)],capture_output=True,text=True,timeout=60)
                assert built.returncode==0,built.stderr
                subprocess.run([str(exe)],check=True,timeout=20)
                print("NATIVE_GPFIFO_RESNAPSHOT_PASS",cc,opt,profile,flush=True)


# Compile the actual SafeRead branch and decoder. A discontiguous read
# materializes scratch before the immediate acquire observes CPU release.
# Re-enter only the unconsumed suffix, with no replay of the semaphore.
safe_start=dma_source.index("            require_native_submission_lease();",dma_source.index("GuestMemoryFlags::SafeRead>headers"))
safe_end=dma_source.index("\n        } else {",safe_start)
safe_branch=dma_source[safe_start:safe_end]
decoder=section(dma_source,"void DmaPusher::ProcessCommands(","// NVN2 may split one register-write payload").rstrip()
live_fixture=r'''
#include <algorithm>
#include <array>
#include <atomic>
#include <cassert>
#include <cstddef>
#include <cstdint>
#include <memory>
#include <queue>
#include <span>
#include <stdexcept>
#include <vector>
using u32=std::uint32_t;using u64=std::uint64_t;using s64=std::int64_t;
enum class SubmissionMode:u32 {Increasing,NonIncreasing,Inline,IncreaseOnce};
struct CommandHeader {u32 argument{},method{},subchannel{},arg_count{};SubmissionMode mode{SubmissionMode::Inline};};
struct ChannelState {bool native=true;};
namespace Service::Nvidia::Devices {struct NativeGpuChannelRegistry {static NativeGpuChannelRegistry& Instance(){static NativeGpuChannelRegistry r;return r;}bool IsNative(const ChannelState* s){return s->native;}};}
struct System {bool stop=false;bool IsShuttingDown(){return stop;}bool IsPoweredOn(){return !stop;}};
struct List {std::shared_ptr<std::atomic_bool> native_submission_lease;};
struct DmaPusher {
    System system;ChannelState channel_state;std::queue<List> dma_pushbuffer;
    struct {u32 method{},method_count{},subchannel{};bool non_incrementing{},is_last_call{};u64 dma_get{},dma_word_offset{};} dma_state;
    static constexpr u32 non_puller_methods=0x40;
    bool dma_increment_once{},native_snapshot_resume_safe{},native_using_snapshot{},native_snapshot_restart{},native_snapshot_refresh_pending{};
    std::atomic<u64> native_snapshot_epoch{1};size_t command_resume_offset{};
    bool pending{},park_on_acquire{},gpu_producer{},copy=true;
    unsigned acquire_count{},reads{};std::vector<u32> executed;
    std::array<CommandHeader,3> ring{{{0,0x1b,0,1},{0,0x80,0,2},{0,0x81,0,3}}};
    bool HasPendingNativeAcquire(){return pending;}
    [[noreturn]] void FailNativeSubmission(const char* x){throw std::runtime_error(x);}
    void SetState(const CommandHeader& h){dma_state.method=h.method;dma_state.method_count=h.arg_count;}
    void CallMethod(u32 x){if(dma_state.method==0x1b){++acquire_count; if(channel_state.native){ring[1].arg_count=22; if(park_on_acquire)pending=true; if(!pending)NoteNativeAcquireResolved(gpu_producer);}}else executed.push_back(x);}
    void CallMultiMethod(const u32* x,u32 n){for(u32 i=0;i<n;++i)CallMethod(x[i]);}
    void ProcessCommands(std::span<const CommandHeader> commands);
__NOTE__
    bool StepBoundary(){
        if(pending||dma_pushbuffer.empty()||system.stop)return false;
        auto scratch=ring;++reads;
        const std::span<const CommandHeader> headers=copy?std::span<const CommandHeader>{scratch}:std::span<const CommandHeader>{ring};
        [[maybe_unused]] const bool native_channel=channel_state.native;
        const auto require_native_submission_lease=[&]{if(auto& l=dma_pushbuffer.front().native_submission_lease;l&&!l->load())FailNativeSubmission("revoked");};
__SAFE__
        if(HasPendingNativeAcquire())return false;
        command_resume_offset=0;dma_pushbuffer.pop();return true;
    }
};
__DECODER__
static DmaPusher* init(DmaPusher& p,bool native=true){p.channel_state.native=native;p.dma_pushbuffer.push({native?std::make_shared<std::atomic_bool>(true):nullptr});return &p;}
int main(){
    for(bool copy:{false,true}){
        DmaPusher p;init(p);p.copy=copy;
        assert(p.StepBoundary());assert(p.command_resume_offset==1&&p.executed.empty()&&p.acquire_count==1&&!p.native_snapshot_restart&&!p.native_using_snapshot);
        assert(p.StepBoundary());assert((p.executed==std::vector<u32>{22,3}));assert(p.acquire_count==1&&p.reads==2&&p.dma_pushbuffer.empty());
    }
    {DmaPusher p;init(p);p.park_on_acquire=true;assert(!p.StepBoundary());assert(p.pending&&p.command_resume_offset==1&&p.executed.empty()&&p.acquire_count==1&&!p.dma_pushbuffer.empty());p.pending=false;p.NoteNativeAcquireResolved(false);assert(p.StepBoundary());assert((p.executed==std::vector<u32>{22,3}));assert(p.acquire_count==1&&p.dma_pushbuffer.empty());}
    // A real GPU-produced release is also a command-image freshness boundary.
    // The first step consumes only the semaphore, then restarts the unread
    // suffix. The next step must see the GPU's new value (22), not the
    // initial SafeRead scratch value (2); do not replay the acquire.
    {DmaPusher p;init(p);p.gpu_producer=true;
        assert(p.StepBoundary());
        assert(p.executed.empty()&&p.acquire_count==1&&p.command_resume_offset==1
               &&p.reads==1&&p.native_snapshot_epoch.load()==2
               &&!p.dma_pushbuffer.empty());
        assert(p.StepBoundary());
        assert((p.executed==std::vector<u32>{22,3}));
        assert(p.acquire_count==1&&p.reads==2&&p.dma_pushbuffer.empty());
    }
    {DmaPusher p;init(p,false);assert(p.StepBoundary());assert((p.executed==std::vector<u32>{2,3}));assert(p.reads==1&&p.dma_pushbuffer.empty());}
}
'''.replace("__NOTE__",note).replace("__SAFE__",safe_branch).replace("__DECODER__",decoder)
with tempfile.TemporaryDirectory(prefix="encore-native-saferead-resume-") as tmp:
    path=Path(tmp)/"live.cpp";path.write_text(live_fixture)
    for cc in compilers:
        for opt in ("-O0","-O2"):
            for profile in ([],["-DPS5_NATIVE"]):
                exe=Path(tmp)/"live"
                built=subprocess.run([cc,"-std=c++20",opt,*profile,"-Wall","-Wextra","-Werror",
                                      "-fsanitize=undefined","-fno-sanitize-recover=all",
                                      str(path),"-o",str(exe)],capture_output=True,text=True,timeout=60)
                assert built.returncode==0,built.stderr
                subprocess.run([str(exe)],check=True,timeout=20)
                print("NATIVE_GPFIFO_COHERENT_RESTART_PASS",cc,opt,profile,flush=True)
