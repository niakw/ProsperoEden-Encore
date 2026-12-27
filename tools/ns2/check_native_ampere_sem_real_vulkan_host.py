#!/usr/bin/env python3
"""G10: real Vulkan fence retirement across actual Ampere SEM_EXECUTE owners.

Source-extracted maintained puller is executed with two independent channels.
The release is implemented as a real vkCmdFillBuffer + vkQueueSubmit + VkFence
against a coherent guest semaphore word, not a synthetic CompleteGpuFence().
The GMMU admission and linked-remap entry points reuse this exact fixture.
This DOES NOT execute native QMD3 nor prove PS5 guest queue completion.
"""
from pathlib import Path
import os
import shutil
import subprocess
import tempfile

ROOT=Path(__file__).resolve().parents[2]
NATIVE=ROOT/"vendor/encore-active/eden/src"
source=(NATIVE/"video_core/engines/puller.cpp").read_text()
start="struct CoherentNativeSemaphoreValue {"
stop="void Puller::ProcessSemaphoreAcquire("
assert source.count(start)==source.count(stop)==1
owner=start+source.split(start,1)[1].split(stop,1)[0]
for needle in ("bool Puller::ResumeNativeAcquire(",
               "void Puller::ProcessNativeSemaphoreExecute(",
               "QueueNativeSemaphoreRelease(", "ReadCoherentNativeSemaphore("):
    assert needle in owner,needle
helper_start="using NativeProcessTicket ="
assert source.count(helper_start)==1
helper=helper_start+source.split(helper_start,1)[1].split("\n} // Anonymous namespace",1)[0]
assert "PublishNativeSemaphoreWord(" in helper
assert "ProcessTicket(" in helper
# The native semaphore owners must no longer select different Linux/PS5
# implementations. Execute the common source in the ordinary host build.
# The only PS5_NATIVE guards allowed in this extracted region are the bounded
# LogNativeAcquirePark diagnostic helper and its two call sites; the semaphore
# acquire/resume logic itself must stay shared.
import re as _re
_native_guards = _re.findall(r"#ifdef PS5_NATIVE\n.*?#endif", owner, _re.S)
assert owner.count("#ifdef PS5_NATIVE") == len(_native_guards) == 3
assert set(_native_guards) == {
    '''#ifdef PS5_NATIVE
static void LogNativeAcquirePark(u64 address, u32 value, u32 operation,
                                 u32 observed, bool shim) {
    static std::atomic<u32> parks{};
    const auto n = parks.fetch_add(1, std::memory_order_relaxed) + 1;
    if (n <= 16 || (n & (n - 1)) == 0)
        std::fprintf(stderr,
            "EDEN_NS2_ACQUIRE_PARK count=%u addr=0x%llx want=%u seen=%u op=%u shim=%u\\n",
            n, static_cast<unsigned long long>(address), value, observed,
            operation, shim ? 1U : 0U);
}
#endif''',
    '''#ifdef PS5_NATIVE
            LogNativeAcquirePark(address, value, operation, observed, true);
#endif''',
    '''#ifdef PS5_NATIVE
        LogNativeAcquirePark(address, value, operation, observed.value, false);
#endif''',
}, _native_guards
assert "#ifdef PS5_NATIVE" not in helper
fixture=r"""
#include <vulkan/vulkan.h>
#include <array>
#include <atomic>
#include <memory>
#include <cassert>
#include <cstddef>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <chrono>
#include <thread>
#include <cstdlib>
#include <functional>
#include <exception>
#include <optional>
#include <stdexcept>
#include <string_view>
#include <utility>
#include <vector>
#include "video_core/engines/native_ampere_semaphore.h"
#include "core/hle/service/nvdrv/devices/native_gpu_channel_registry.h"
namespace Kernel { class KProcess {}; }
namespace Tegra::Control { struct ChannelState {}; }
template<class F> struct ScopeExit { F fn; ~ScopeExit(){fn();} };
struct ScopeTag {};
template<class F> ScopeExit<F> operator+(ScopeTag,F&& f){return {std::forward<F>(f)};}
#define JOIN2(a,b) a##b
#define JOIN(a,b) JOIN2(a,b)
#define SCOPE_EXIT auto JOIN(scope_,__LINE__) = ScopeTag{} + [&]()
using u32=std::uint32_t;
using u64=std::uint64_t;
using GPUVAddr=u64;
using namespace Tegra::Engines;
static void Check(bool ok,const char* why) {
    if(!ok){std::fprintf(stderr,"G10 host Vulkan: %s\n",why);std::exit(1);}
}
class VulkanGuestWord {
    VkInstance instance{};
    VkPhysicalDevice physical{};
    VkDevice device{};
    VkQueue queue{};
    VkBuffer buffer{};
    VkDeviceMemory memory{};
    VkCommandPool pool{};
    VkCommandBuffer command{};
    VkFence fence{};
    u32* mapped{};
public:
    VulkanGuestWord() {
        VkApplicationInfo ai{VK_STRUCTURE_TYPE_APPLICATION_INFO};
        ai.apiVersion=VK_API_VERSION_1_1;
        VkInstanceCreateInfo ici{VK_STRUCTURE_TYPE_INSTANCE_CREATE_INFO};
        ici.pApplicationInfo=&ai;
        VkResult instance_status = VK_ERROR_INITIALIZATION_FAILED;
        for (unsigned attempt = 0; attempt < 5; ++attempt) {
            instance_status = vkCreateInstance(&ici, nullptr, &instance);
            if (instance_status == VK_SUCCESS) break;
            std::fprintf(stderr,
                         "G10 Vulkan loader transient: vkCreateInstance=%d attempt=%u\n",
                         static_cast<int>(instance_status), attempt + 1);
            // A concurrent Vulkan host qualification may transiently exhaust
            // the runner's resources. An unsupported ICD is NOT retryable.
            if (instance_status != VK_ERROR_OUT_OF_HOST_MEMORY &&
                instance_status != VK_ERROR_INITIALIZATION_FAILED) break;
            std::this_thread::sleep_for(std::chrono::milliseconds(400 * (attempt + 1)));
        }
        Check(instance_status == VK_SUCCESS, "instance");
        u32 n{};
        Check(vkEnumeratePhysicalDevices(instance,&n,nullptr)==VK_SUCCESS&&n,"device count");
        std::vector<VkPhysicalDevice> devs(n);
        Check(vkEnumeratePhysicalDevices(instance,&n,devs.data())==VK_SUCCESS,"devices");
        u32 family=0;
        bool found=false;
        for(auto dev:devs) {
            u32 count{};
            vkGetPhysicalDeviceQueueFamilyProperties(dev,&count,nullptr);
            std::vector<VkQueueFamilyProperties> queues(count);
            vkGetPhysicalDeviceQueueFamilyProperties(dev,&count,queues.data());
            for(u32 i=0;i<count;++i)
                if(queues[i].queueCount &&
                    (queues[i].queueFlags & VK_QUEUE_TRANSFER_BIT)) {
                    physical=dev;family=i;found=true;break;
                }
            if(found)break;
        }
        Check(found,"no Vulkan transfer queue");
        float priority=1.f;
        VkDeviceQueueCreateInfo qci{VK_STRUCTURE_TYPE_DEVICE_QUEUE_CREATE_INFO};
        qci.queueFamilyIndex=family;qci.queueCount=1;qci.pQueuePriorities=&priority;
        VkDeviceCreateInfo dci{VK_STRUCTURE_TYPE_DEVICE_CREATE_INFO};
        dci.queueCreateInfoCount=1;dci.pQueueCreateInfos=&qci;
        Check(vkCreateDevice(physical,&dci,nullptr,&device)==VK_SUCCESS,"VkDevice");
        vkGetDeviceQueue(device,family,0,&queue);
        VkBufferCreateInfo bi{VK_STRUCTURE_TYPE_BUFFER_CREATE_INFO};
        bi.size=16;bi.usage=VK_BUFFER_USAGE_TRANSFER_DST_BIT;
        bi.sharingMode=VK_SHARING_MODE_EXCLUSIVE;
        Check(vkCreateBuffer(device,&bi,nullptr,&buffer)==VK_SUCCESS,"buffer");
        VkMemoryRequirements req{};
        vkGetBufferMemoryRequirements(device,buffer,&req);
        VkPhysicalDeviceMemoryProperties props{};
        vkGetPhysicalDeviceMemoryProperties(physical,&props);
        u32 type=props.memoryTypeCount;
        for(u32 i=0;i<props.memoryTypeCount;++i)
            if((req.memoryTypeBits&(1U<<i)) &&
               (props.memoryTypes[i].propertyFlags &
               (VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT|VK_MEMORY_PROPERTY_HOST_COHERENT_BIT)) ==
               (VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT|VK_MEMORY_PROPERTY_HOST_COHERENT_BIT)){
                type=i;break;
            }
        Check(type<props.memoryTypeCount,"coherent guest word not supported");
        VkMemoryAllocateInfo mai{VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_INFO};
        mai.allocationSize=req.size;mai.memoryTypeIndex=type;
        Check(vkAllocateMemory(device,&mai,nullptr,&memory)==VK_SUCCESS,"allocate");
        Check(vkBindBufferMemory(device,buffer,memory,0)==VK_SUCCESS,"bind");
        void* raw{};
        Check(vkMapMemory(device,memory,0,16,0,&raw)==VK_SUCCESS,"map");
        mapped=static_cast<u32*>(raw);
        for(unsigned i=0;i<4;++i) mapped[i]=0;
        mapped[0]=2;
        VkCommandPoolCreateInfo cpci{VK_STRUCTURE_TYPE_COMMAND_POOL_CREATE_INFO};
        cpci.queueFamilyIndex=family;
        cpci.flags=VK_COMMAND_POOL_CREATE_RESET_COMMAND_BUFFER_BIT;
        Check(vkCreateCommandPool(device,&cpci,nullptr,&pool)==VK_SUCCESS,"command pool");
        VkCommandBufferAllocateInfo cbai{VK_STRUCTURE_TYPE_COMMAND_BUFFER_ALLOCATE_INFO};
        cbai.commandPool=pool;cbai.level=VK_COMMAND_BUFFER_LEVEL_PRIMARY;
        cbai.commandBufferCount=1;
        Check(vkAllocateCommandBuffers(device,&cbai,&command)==VK_SUCCESS,"command");
        VkFenceCreateInfo fi{VK_STRUCTURE_TYPE_FENCE_CREATE_INFO};
        Check(vkCreateFence(device,&fi,nullptr,&fence)==VK_SUCCESS,"fence");
    }
    u32 Get() const{return mapped[0];}
    u32 GetWord(unsigned i) const{return mapped[i];}
    u32* Pointer() const{return mapped;}
    void Set(u32 value){mapped[0]=value;}
    void SetWord(unsigned i,u32 value){mapped[i]=value;}
    void FillAndRetire(u32 value) {
        Check(vkResetCommandBuffer(command,0)==VK_SUCCESS,"reset command");
        VkCommandBufferBeginInfo begin{VK_STRUCTURE_TYPE_COMMAND_BUFFER_BEGIN_INFO};
        begin.flags=VK_COMMAND_BUFFER_USAGE_ONE_TIME_SUBMIT_BIT;
        Check(vkBeginCommandBuffer(command,&begin)==VK_SUCCESS,"begin");
        vkCmdFillBuffer(command,buffer,0,4,value);
        VkBufferMemoryBarrier barrier{VK_STRUCTURE_TYPE_BUFFER_MEMORY_BARRIER};
        barrier.srcAccessMask=VK_ACCESS_TRANSFER_WRITE_BIT;
        barrier.dstAccessMask=VK_ACCESS_HOST_READ_BIT;
        barrier.srcQueueFamilyIndex=VK_QUEUE_FAMILY_IGNORED;
        barrier.dstQueueFamilyIndex=VK_QUEUE_FAMILY_IGNORED;
        barrier.buffer=buffer;barrier.offset=0;barrier.size=4;
        vkCmdPipelineBarrier(command,VK_PIPELINE_STAGE_TRANSFER_BIT,
                             VK_PIPELINE_STAGE_HOST_BIT,0,0,nullptr,1,&barrier,0,nullptr);
        Check(vkEndCommandBuffer(command)==VK_SUCCESS,"end");
        VkSubmitInfo si{VK_STRUCTURE_TYPE_SUBMIT_INFO};
        si.commandBufferCount=1;si.pCommandBuffers=&command;
        Check(vkQueueSubmit(queue,1,&si,fence)==VK_SUCCESS,"submit");
        Check(vkWaitForFences(device,1,&fence,VK_TRUE,10000000000ULL)==VK_SUCCESS,
              "real GPU fence retirement");
        Check(vkResetFences(device,1,&fence)==VK_SUCCESS,"reset fence");
    }
    ~VulkanGuestWord() {
        if(device)vkDeviceWaitIdle(device);
        if(fence)vkDestroyFence(device,fence,nullptr);
        if(pool)vkDestroyCommandPool(device,pool,nullptr);
        if(mapped)vkUnmapMemory(device,memory);
        if(buffer)vkDestroyBuffer(device,buffer,nullptr);
        if(memory)vkFreeMemory(device,memory,nullptr);
        if(device)vkDestroyDevice(device,nullptr);
        if(instance)vkDestroyInstance(instance,nullptr);
    }
};
namespace VideoCommon {
enum class QueryType {Payload};
enum class QueryPropertiesFlags {IsAFence};
enum class CacheType {BufferCache};
}
struct MemoryManager {
    VulkanGuestWord& guest;
    GPUVAddr shim_base{};
    u32 shim_stride{4096};
    GPUVAddr GetNativeSyncpointShim()const{return shim_base;}
    u32 GetNativeSyncpointShimStride()const{return shim_stride;}
    bool mapped{true};
    bool cpu_alias{true};
    bool fail_read{};
    mutable u64 cpu_address{0x9000};
    mutable bool remap_during_read{};
    bool IsFullyMappedRange(GPUVAddr address,std::size_t bytes) const {
        return mapped && address>=0x1000 && address-0x1000+bytes<=16;
    }
    std::optional<u64> GpuToCpuAddress(GPUVAddr address,std::size_t bytes) const {
        return cpu_alias && IsFullyMappedRange(address,bytes)
            ?std::optional<u64>{cpu_address+(address-0x1000)}:std::nullopt;
    }
    template<class T> T Read(GPUVAddr address) const {
        if(fail_read)throw std::runtime_error("injected coherent read failure");
        Check(IsFullyMappedRange(address,sizeof(T)),"guest semaphore read");
        if(remap_during_read) {
            cpu_address+=0x1000;
            remap_during_read=false;
        }
        return static_cast<T>(guest.GetWord((address-0x1000)/4));
    }
    u32* GetPointer(GPUVAddr address) const {
        return cpu_alias && IsFullyMappedRange(address,sizeof(u32))
            ?guest.Pointer()+(address-0x1000)/4:nullptr;
    }
    template<class T>void Write(GPUVAddr address,T value) {
        if(!(cpu_alias && IsFullyMappedRange(address,sizeof(T))))
            throw std::runtime_error("guest semaphore backing revoked");
        std::memcpy(guest.Pointer()+(address-0x1000)/4,&value,sizeof(T));
    }
};
namespace Eden {
inline std::exception_ptr fatal;
void RecordGpuFailure(std::exception_ptr why){fatal=why;}
}
struct Rasterizer {
    VulkanGuestWord& guest;
    std::function<void()> completion;
    bool dirty{}, strict_available{true};
    unsigned queries{},flushes{},release_fences{};
    bool SignalNativeFence(std::function<void()>&& callback) {
        if(!strict_available)return false;
        assert(!completion);
        completion=std::move(callback);++queries;return true;
    }
    void CompleteQueuedVulkanWork() {
        assert(completion);
        // The actual GPU queue finishes before the shipping fence callback
        // may write into the selected guest-owned mapped semaphore word.
        guest.FillAndRetire(guest.Get());
        auto callback=std::move(completion);
        completion={};
        callback();
        dirty=true;
    }
    bool MustFlushRegion(u64 addr,std::size_t size,VideoCommon::CacheType) {
        assert(addr==0x9000 && size==4);return dirty;
    }
    void FlushRegion(u64 addr,std::size_t size,VideoCommon::CacheType) {
        assert(addr==0x9000 && size==4);dirty=false;++flushes;
    }
    void ReleaseFences(){++release_fences;}
};
namespace Tegra::Host1x {
struct SyncpointManager {
    static constexpr u32 NativeSyncpointCount=288;
    std::array<u64,NativeSyncpointCount> epochs{};
    std::array<u32,NativeSyncpointCount> retired{};
    std::array<bool,NativeSyncpointCount> in_flight{};
    u64 GetNativeShimEpoch(u32 id)const{return epochs.at(id);}
    u32 GetNativeRetiredShimValue(u32 id)const{return retired.at(id);}
    bool HasPendingGpuRetirement(u32 id)const{return in_flight.at(id);}
};
}
struct FakeHost1x {
    Tegra::Host1x::SyncpointManager counters{};
    auto& GetSyncpointManager(){return counters;}
    const auto& GetSyncpointManager()const{return counters;}
};
struct FakeSystem {
    struct Gpu { u64 GetTicks()const{return 0x123456789abcdef0ULL;} };
    FakeHost1x host{};
    Gpu gpu{};
    auto& Host1x(){return host;}
    const auto& Host1x()const{return host;}
    auto& GPU(){return gpu;}
    const auto& GPU()const{return gpu;}
    bool powered{true}, shutting_down{};
    bool IsPoweredOn()const{return powered;}
    bool IsShuttingDown()const{return shutting_down;}
};
struct DmaPusher{
    MemoryManager& memory_manager;
    Rasterizer* rasterizer{};
    Tegra::Control::ChannelState channel_state{};
    FakeSystem system{};
    unsigned resolves{};
    bool gpu_resolved{};
    [[noreturn]] void FailNativeSubmission(const char* message) {
        const auto failure=std::make_exception_ptr(std::runtime_error(message));
        Eden::RecordGpuFailure(failure);
        Service::Nvidia::Devices::NativeGpuChannelRegistry::Instance().ReportFault(&channel_state);
        std::rethrow_exception(failure);
    }
    void NoteNativeAcquireResolved(bool gpu){++resolves;gpu_resolved=gpu;}
};
struct Puller{
    struct Regs{std::array<u32,64> reg_array{};} regs;
    struct PendingNativeAcquire{
        GPUVAddr address{};
        u32 value{},operation{};
        u64 cpu_address{};
        const void* process{};
        u64 process_generation{},channel_generation{};
        u64 shim_epoch{};
        u32 shim_id{};
    };
    std::optional<PendingNativeAcquire> pending_native_acquire{};
    bool ResumeNativeAcquire(DmaPusher&);
    bool PendingNativeAcquireHasGpuProducer(const DmaPusher&)const;
    void ProcessNativeSemaphoreExecute(DmaPusher&,u32,bool legacy_trigger=false);
};
__REAL_HELPER__
__REAL_OWNER__
int main(int argc,char** argv) {
    const std::string_view scenario=argc==2?argv[1]:"vulkan";
    assert(scenario=="vulkan" || scenario=="admission" || scenario=="linked");
    VulkanGuestWord guest;
    MemoryManager memory{guest};
    Rasterizer gpu{guest};
    DmaPusher a{memory,&gpu},b{memory,&gpu};
    Kernel::KProcess process;
    using Processes=Service::Nvidia::Devices::NativeGpuProcessRegistry;
    using Channels=Service::Nvidia::Devices::NativeGpuChannelRegistry;
    auto& processes=Processes::Instance();
    auto& channels=Channels::Instance();
    assert(processes.Register(&process));
    const auto ticket=processes.CaptureTicket(&process);
    assert(ticket && channels.Bind(&a.channel_state,&process) && channels.Bind(&b.channel_state,&process));
    unsigned faults_a{},faults_b{};
    const auto notify=[](void* context) noexcept {++*static_cast<unsigned*>(context);};
    assert(channels.AttachFaultNotifier(&a.channel_state,&faults_a,notify));
    assert(channels.AttachFaultNotifier(&b.channel_state,&faults_b,notify));
    Puller channel_a,channel_b;
    for(auto* p:{&channel_a,&channel_b}){
        p->regs.reg_array[0x17]=0x1000;
        p->regs.reg_array[0x18]=0;
        p->regs.reg_array[0x19]=17;
    }
    if(scenario=="admission" || scenario=="linked") {
        auto rejected=[&](Puller& puller,DmaPusher& pusher,u32 control,
                          std::string_view reason) {
            try { puller.ProcessNativeSemaphoreExecute(pusher,control); }
            catch(const std::runtime_error& error) {
                assert(std::string_view{error.what()}.find(reason)!=std::string_view::npos);
                return true;
            }
            return false;
        };
        auto cleanup=[&] {
            channels.Unbind(&a.channel_state);
            channels.Unbind(&b.channel_state);
            processes.Unregister(&process);
        };
        if(scenario=="admission") {
            memory.mapped=false;
            assert(rejected(channel_b,b,1,"invalid/unmapped GPU address"));
            assert(rejected(channel_b,b,0,"invalid/unmapped GPU address"));
            memory.mapped=true;
            channel_b.regs.reg_array[0x17]=0x2000;
            assert(rejected(channel_b,b,1,"invalid/unmapped GPU address"));
            channel_b.regs.reg_array[0x17]=0x1000;
            memory.cpu_alias=false;
            assert(rejected(channel_b,b,1,"release has no CPU backing"));
            memory.cpu_alias=true;
            assert(rejected(channel_b,b,6,"unknown acquire operation"));
            assert(rejected(channel_b,b,7,"unknown acquire operation"));
            assert(!gpu.completion && gpu.queries==0 && gpu.release_fences==0 &&
                   !channel_b.pending_native_acquire && guest.Get()==2);
            assert(!processes.HasPendingGpuSemaphoreRelease(*ticket,0x1000,0x9000));
            Eden::fatal={};

            channel_b.regs.reg_array[0x19]=7;
            channel_b.ProcessNativeSemaphoreExecute(b,1);
            assert(gpu.queries==1 && gpu.completion && guest.Get()==2);
            gpu.CompleteQueuedVulkanWork();
            assert(guest.Get()==7 && !Eden::fatal && !gpu.completion);
            channel_b.ProcessNativeSemaphoreExecute(b,0);
            assert(!channel_b.pending_native_acquire);
            guest.Set(6);
            channel_b.ProcessNativeSemaphoreExecute(b,2);
            assert(channel_b.pending_native_acquire &&
                   channel_b.pending_native_acquire->operation==2 &&
                   channel_b.pending_native_acquire->address==0x1000 &&
                   channel_b.pending_native_acquire->cpu_address==0x9000);
            guest.Set(7);
            assert(channel_b.ResumeNativeAcquire(b));
            assert(!channel_b.pending_native_acquire && gpu.release_fences==0);

            // Real C76F SEMAPHORED owner: use the independent 0x4..0x6
            // bank, preserve the modern bank, and wait for actual Vulkan
            // retirement before a second channel may consume the payload.
            channel_b.regs.reg_array[4]=0;
            channel_b.regs.reg_array[5]=0x1000;
            channel_b.regs.reg_array[6]=0x55;
            channel_a.regs.reg_array[4]=0;
            channel_a.regs.reg_array[5]=0x1000;
            channel_a.regs.reg_array[6]=0x55;
            channel_a.ProcessNativeSemaphoreExecute(a,1,true);
            assert(channel_a.pending_native_acquire && !channel_a.ResumeNativeAcquire(a));
            const auto prior_queries=gpu.queries;
            channel_b.ProcessNativeSemaphoreExecute(b,0x01000002,true);
            assert(gpu.queries==prior_queries+1 && gpu.completion && guest.Get()==7);
            assert(!channel_a.ResumeNativeAcquire(a));
            gpu.CompleteQueuedVulkanWork();
            assert(guest.Get()==0x55 && channel_a.ResumeNativeAcquire(a));
            assert(!channel_a.pending_native_acquire &&
                   channel_b.regs.reg_array[0x19]==7);
            channel_a.regs.reg_array[6]=0xffffffffU;
            guest.Set(0);
            channel_a.ProcessNativeSemaphoreExecute(a,4,true);
            assert(!channel_a.pending_native_acquire);
            channel_a.regs.reg_array[6]=4;
            channel_a.ProcessNativeSemaphoreExecute(a,8,true);
            assert(channel_a.pending_native_acquire && !channel_a.ResumeNativeAcquire(a));
            guest.Set(4);
            assert(channel_a.ResumeNativeAcquire(a));
            // C76F 16-byte release (RELEASE_SIZE=0): payload u64 at +0 and
            // timestamp u64 at +8, published only after real fence retirement.
            channel_b.regs.reg_array[4]=0;
            channel_b.regs.reg_array[5]=0x1008;
            channel_b.regs.reg_array[6]=9;
            bool span_refused=false;
            try { channel_b.ProcessNativeSemaphoreExecute(b,2,true); }
            catch(const std::runtime_error& error) {
                span_refused=std::string_view{error.what()}.find(
                    "invalid/unmapped GPU address")!=std::string_view::npos;
            }
            assert(span_refused);
            channel_b.regs.reg_array[5]=0x1000;
            channel_b.regs.reg_array[6]=0x12345678U;
            guest.Set(4);
            guest.SetWord(1,0xdeadbeefU);
            guest.SetWord(2,0x11111111U);
            guest.SetWord(3,0x22222222U);
            const auto before16=gpu.queries;
            channel_b.ProcessNativeSemaphoreExecute(b,2,true);
            assert(gpu.queries==before16+1 && gpu.completion &&
                   guest.Get()==4 && guest.GetWord(1)==0xdeadbeefU &&
                   guest.GetWord(2)==0x11111111U &&
                   guest.GetWord(3)==0x22222222U);
            gpu.CompleteQueuedVulkanWork();
            assert(guest.Get()==0x12345678U && guest.GetWord(1)==0);
            const u64 stamp=u64{guest.GetWord(2)} |
                            (u64{guest.GetWord(3)}<<32);
            assert(stamp==0x123456789abcdef0ULL);
            const auto after_queries=gpu.queries;
            for (const u32 control : {0x10U,0U,3U,0x80000002U}) {
                bool refused=false;
                try { channel_b.ProcessNativeSemaphoreExecute(b,control,true); }
                catch(const std::runtime_error& error) {
                    refused=std::string_view{error.what()}.find(
                        "unsupported control=")!=std::string_view::npos;
                }
                assert(refused);
            }
            assert(gpu.queries==after_queries && !gpu.completion &&
                   guest.Get()==0x12345678U && guest.GetWord(1)==0 &&
                   guest.GetWord(2)==0x9abcdef0U && guest.GetWord(3)==0x12345678U &&
                   !channel_b.pending_native_acquire);
            // Exact owner: the shim has NO RAM mapping. A pending wait must
            // observe retired values, never write or consume a recycled ID.
            Eden::fatal={};
            memory.shim_base=0xc000000000ULL;
            memory.mapped=false;
            auto& counters=a.system.Host1x().GetSyncpointManager();
            counters.epochs[192]=1;
            counters.retired[192]=2;
            channel_a.regs.reg_array[4]=0xc0;
            channel_a.regs.reg_array[5]=192*4096;
            channel_a.regs.reg_array[6]=3;
            channel_a.ProcessNativeSemaphoreExecute(a,4,true);
            assert(channel_a.pending_native_acquire &&
                   channel_a.pending_native_acquire->shim_id==192 &&
                   !channel_a.ResumeNativeAcquire(a));
            assert(!channel_a.PendingNativeAcquireHasGpuProducer(a));
            counters.retired[192]=3;
            assert(channel_a.ResumeNativeAcquire(a) && !channel_a.pending_native_acquire);
            channel_a.regs.reg_array[0x18]=0xc0;
            channel_a.regs.reg_array[0x17]=4096;
            channel_a.regs.reg_array[0x19]=10;
            counters.epochs[1]=1;
            counters.retired[1]=9;
            counters.in_flight[1]=true;
            channel_a.ProcessNativeSemaphoreExecute(a,2);
            assert(channel_a.pending_native_acquire && channel_a.PendingNativeAcquireHasGpuProducer(a));
            assert(!channel_a.ResumeNativeAcquire(a));
            counters.retired[1]=10;
            assert(channel_a.ResumeNativeAcquire(a));
            channel_a.regs.reg_array[0x19]=11;
            channel_a.ProcessNativeSemaphoreExecute(a,2);
            counters.epochs[1]=3;
            counters.retired[1]=11;
            bool stale=false;
            try { (void)channel_a.ResumeNativeAcquire(a); }
            catch(const std::runtime_error& error) {
                stale=std::string_view{error.what()}.find("parked shim reservation retired")!=std::string_view::npos;
            }
            assert(stale && channel_a.pending_native_acquire);
            channel_a.pending_native_acquire.reset();
            assert(rejected(channel_a,a,1,"invalid or writable shim access"));
            channel_a.regs.reg_array[0x17]=4096+4;
            assert(rejected(channel_a,a,2,"invalid or writable shim access"));
            channel_a.regs.reg_array[0x17]=2*4096;
            assert(rejected(channel_a,a,2,"shim counter not reserved"));
            assert(gpu.queries==after_queries && !gpu.completion &&
                   guest.Get()==0x12345678U && guest.GetWord(1)==0);
            cleanup();
            std::puts("G10_REAL_NATIVE_SHIM_ACQUIRE_PASS retired_only=1 recycle_refused=1 read_only=1");
            std::puts("G10_REAL_NATIVE_SEM_GMMU_ADMISSION_PASS"
                      " mapped_release=1 invalid_release=refused"
                      " missing_cpu_alias=refused invalid_control=refused"
                      " no_fake_fence=1 real_vk_retirement=1");
            return 0;
        }

        // Two real maintained owners and a real Vulkan fence: never consume
        // a queued release before the completion callback has retired.
        channel_a.ProcessNativeSemaphoreExecute(a,0);
        assert(channel_a.pending_native_acquire && !channel_a.ResumeNativeAcquire(a));
        channel_b.ProcessNativeSemaphoreExecute(b,1);
        assert(gpu.queries==1 && gpu.completion && guest.Get()==2);
        assert(!channel_a.ResumeNativeAcquire(a));
        gpu.CompleteQueuedVulkanWork();
        assert(guest.Get()==17 && channel_a.ResumeNativeAcquire(a));
        assert(!channel_a.pending_native_acquire && a.gpu_resolved);
        assert(channel_a.ResumeNativeAcquire(a));

        guest.Set(2);
        channel_a.regs.reg_array[0x19]=50;
        channel_a.ProcessNativeSemaphoreExecute(a,2);
        assert(channel_a.pending_native_acquire);
        const auto flushes_before=gpu.release_fences;
        memory.cpu_address=0xa000;
        guest.Set(50);
        bool refused=false;
        try {(void)channel_a.ResumeNativeAcquire(a);}
        catch(const std::runtime_error& error) {
            refused=std::string_view{error.what()}.find("parked acquire backing remapped")!=
                    std::string_view::npos;
        }
        assert(refused && channel_a.pending_native_acquire &&
               gpu.release_fences==flushes_before);
        memory.cpu_address=0x9000;
        Eden::fatal={};
        assert(channel_a.ResumeNativeAcquire(a) && !channel_a.pending_native_acquire);

        guest.Set(77);
        channel_a.regs.reg_array[0x19]=77;
        memory.remap_during_read=true;
        assert(rejected(channel_a,a,0,"acquire page remapped during read"));
        assert(!channel_a.pending_native_acquire);
        memory.cpu_address=0x9000;
        Eden::fatal={};

        const auto writes_before=gpu.queries;
        memory.cpu_alias=false;
        assert(rejected(channel_b,b,1,"release has no CPU backing"));
        memory.cpu_alias=true;
        assert(rejected(channel_b,b,6,"unknown acquire operation"));
        assert(rejected(channel_b,b,7,"unknown acquire operation"));
        memory.mapped=false;
        assert(rejected(channel_b,b,1,"invalid/unmapped GPU address"));
        assert(rejected(channel_b,b,0,"invalid/unmapped GPU address"));
        assert(gpu.queries==writes_before && gpu.release_fences==flushes_before &&
               !gpu.completion && !channel_b.pending_native_acquire);
        cleanup();
        std::puts("G10_REAL_PARKED_SEMAPHORE_OWNER_PASS channels=2"
                  " release_before_gpu_retire=not_completed resume_after_gpu_retire=1"
                  " page_rebind=refused mid_read_rebind=refused cpu_alias_missing=refused"
                  " invalid=refused real_vk_retirement=1 QMD3_dispatch=not_exercised");
        return 0;
    }
    channel_a.ProcessNativeSemaphoreExecute(a,0); // pending wait
    assert(channel_a.pending_native_acquire && guest.Get()==2);
    assert(!channel_a.ResumeNativeAcquire(a));
    channel_b.ProcessNativeSemaphoreExecute(b,1); // real native release owner
    assert(gpu.queries==1 && gpu.completion && guest.Get()==2);
    assert(channel_a.PendingNativeAcquireHasGpuProducer(a));
    assert(!channel_a.ResumeNativeAcquire(a)); // unsubmitted GPU work isn't complete
    gpu.CompleteQueuedVulkanWork(); // genuine vkCmdFillBuffer, vkQueueSubmit, VkFence
    assert(guest.Get()==17);
    assert(!processes.HasPendingGpuSemaphoreRelease(*ticket,0x1000,0x9000));
    // The real registry latches the satisfied wait even if a later CPU
    // write advances the word before this channel gets another turn.
    guest.Set(18);
    assert(channel_a.ResumeNativeAcquire(a));
    assert(!channel_a.pending_native_acquire && a.gpu_resolved && a.resolves==1);
    assert(gpu.flushes==0);
    // Valid host fence never permits a stale page alias to satisfy a new
    // parked wait; this second round refuses a revoked CPU backing.
    channel_a.regs.reg_array[0x19]=19;
    channel_a.ProcessNativeSemaphoreExecute(a,2);
    assert(channel_a.pending_native_acquire);
    memory.cpu_alias=false;
    bool rejected=false;
    try{(void)channel_a.ResumeNativeAcquire(a);}
    catch(const std::runtime_error&){rejected=true;}
    assert(rejected && channel_a.pending_native_acquire);
    memory.cpu_alias=true;
    assert(faults_a==1 && gpu.flushes==1);
    Eden::fatal={};
    // Even a completed Vulkan write must not wake a parked GPFIFO channel
    // when the process-owned channel has been unbound and rebound at the
    // same address. This previously had no epoch check at semaphore resume.
    channel_b.regs.reg_array[0x19]=19;
    channel_b.ProcessNativeSemaphoreExecute(b,1);
    gpu.CompleteQueuedVulkanWork();
    assert(guest.Get()==19);
    channels.Unbind(&a.channel_state);
    assert(channels.Bind(&a.channel_state,&process));
    assert(channels.AttachFaultNotifier(&a.channel_state,&faults_a,notify));
    bool stale_epoch_rejected=false;
    try{(void)channel_a.ResumeNativeAcquire(a);}
    catch(const std::runtime_error&){stale_epoch_rejected=true;}
    assert(stale_epoch_rejected && channel_a.pending_native_acquire && faults_a==2);
    Eden::fatal={};
    // A valid bound channel with a revoked backing cannot publish a late
    // release, even after its Vulkan commands have genuinely retired.
    channel_b.regs.reg_array[0x19]=23;
    channel_b.ProcessNativeSemaphoreExecute(b,1);
    assert(gpu.completion && guest.Get()==19);
    memory.cpu_alias=false;
    gpu.CompleteQueuedVulkanWork();
    assert(guest.Get()==19 && Eden::fatal && faults_b==1);
    assert(!processes.HasPendingGpuSemaphoreRelease(*ticket,0x1000,0x9000));
    memory.cpu_alias=true;
    Eden::fatal={};
    gpu.strict_available=false;
    bool strict_rejected=false;
    try{channel_b.ProcessNativeSemaphoreExecute(b,1);}
    catch(const std::runtime_error&){strict_rejected=true;}
    assert(strict_rejected && !gpu.completion && guest.Get()==19 && faults_b==2);
    assert(!processes.HasPendingGpuSemaphoreRelease(*ticket,0x1000,0x9000));
    // A read exception after waiter registration must not leave a phantom
    // latch for a command that never became a parked acquire.
    gpu.strict_available=true;
    Eden::fatal={};
    DmaPusher c{memory,&gpu};
    Puller fresh;
    assert(channels.Bind(&c.channel_state,&process));
    const auto c_ticket=channels.CaptureTicket(&c.channel_state);
    assert(c_ticket);
    fresh.regs.reg_array[0x17]=0x1000;
    fresh.regs.reg_array[0x19]=23;
    memory.fail_read=true;
    bool read_rejected=false;
    try{fresh.ProcessNativeSemaphoreExecute(c,0);}
    catch(const std::runtime_error&){read_rejected=true;}
    memory.fail_read=false;
    assert(read_rejected && !fresh.pending_native_acquire);
    channel_b.ProcessNativeSemaphoreExecute(b,1);
    gpu.CompleteQueuedVulkanWork();
    assert(guest.Get()==23 && !Eden::fatal);
    assert(!processes.ConsumeSemaphoreWaiterLatch(*ticket,&c.channel_state,
        c_ticket->channel_generation,0x1000,0x9000));
    channels.Unbind(&c.channel_state);
    channels.Unbind(&a.channel_state);channels.Unbind(&b.channel_state);
    processes.Unregister(&process);
    std::puts("G10_REAL_VULKAN_SEMAPHORE_OWNER_PASS"
              " channels=2 vkCmdFillBuffer=1 vkQueueSubmit=1"
              " VkFence_retired=1 guest_write_observed=17"
              " parked_replay=1 real_process_registry=1 real_channel_registry=1"
              " latched_wait_after_cpu_advance=1 strict_rejection_retires=1 stale_alias_refused=1"
              " failed_read_waiter_removed=1"
              " retired_channel_epoch=refused genuine_vk_fence_after_rebind=1"
              " revoked_release_backing=no_guest_write fatal_latched=1"
              " QMD3_dispatch=not_exercised PS5=not_exercised");
}
""".replace("__REAL_HELPER__",helper).replace("__REAL_OWNER__",owner)
def run(scenario="all"):
    assert scenario in ("all", "vulkan", "admission", "linked")
    modes=("vulkan","admission","linked") if scenario=="all" else (scenario,)
    compilers=list(dict.fromkeys(x for x in
       (shutil.which("clang++"),shutil.which("g++")) if x))
    assert compilers
    with tempfile.TemporaryDirectory(prefix="eden-g10-vulkan-semaphore-") as tmp:
        cpp=Path(tmp)/"owner.cpp";cpp.write_text(fixture)
        env=os.environ.copy()
        icd=Path("/usr/share/vulkan/icd.d/lvp_icd.x86_64.json")
        if icd.is_file():
            env["VK_ICD_FILENAMES"]=str(icd)
            env["LP_NUM_THREADS"]="2"
        # Preserve the old negative witnesses' Clang/GCC O0/O2 UBSan matrix.
        # The existing full Vulkan scenario keeps its original O1 matrix.
        opts=("-O1",) if scenario in ("all","vulkan") else ("-O0","-O2")
        for cc in compilers:
            for opt in opts:
                exe=Path(tmp)/(Path(cc).name.replace("+","p")+opt)
                cmd=[cc,"-std=c++20",opt,"-Wall","-Wextra","-Werror",
                     "-Wno-missing-field-initializers","-pthread",
                     "-I"+str(NATIVE),str(cpp),"-o",str(exe),"-lvulkan"]
                if scenario not in ("all","vulkan"):
                    cmd.extend(("-fsanitize=undefined","-fno-sanitize-recover=all"))
                result=subprocess.run(cmd,capture_output=True,text=True,
                                      timeout=80,env=env)
                assert result.returncode==0,(cc,result.stderr[-6500:])
                for mode in modes:
                    test=subprocess.run([str(exe),mode],capture_output=True,text=True,
                                       timeout=45,env=env)
                    assert test.returncode==0,(cc,mode,test.stderr[-6000:])
                    print(Path(cc).name,opt,mode,test.stdout.strip(),flush=True)


if __name__=="__main__":
    run()
