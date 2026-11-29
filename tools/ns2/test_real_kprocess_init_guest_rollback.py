#!/usr/bin/env python3
"""H01: execute actual maintained KProcess::LoadFromMetadata -> Initialize
on public NPDM/NSO attributes, with page-table map/rollback failure injection.
Guest page backing and kernel scheduler are host-controlled fakes, NOT P5 boot.
"""
from __future__ import annotations
import argparse
from pathlib import Path
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[2]
# Exercise both the canonical source and the actual linked shipping owner:
# a green test against sources/ alone previously missed the KProcess OOM bug.
OWNERS = (
    ("canonical", ROOT / "vendor/sources/eden/src/core/hle/kernel/k_process.cpp"),
    ("shipping", ROOT / "vendor/encore-active/eden/src/core/hle/kernel/k_process.cpp"),
)
START = "Result KProcess::LoadFromMetadata("
STOP = "\nvoid KProcess::LoadModule("
INIT_START = ("Result KProcess::Initialize(KernelCore& kernel, "
              "const Svc::CreateProcessParameter& params,\n"
              "                            std::span<const u32> user_caps")
INIT_STOP = "\nvoid KProcess::DoWorkerTaskImpl("
MODULE_START = "void KProcess::LoadModule("
MODULE_END = "\nvoid KProcess::InitializeInterfaces("

PREFIX = r"""
#include <algorithm>
#include <array>
#include <cassert>
#include <cstddef>
#include <cstdint>
#include <cstring>
#include <fstream>
#include <iostream>
#include <iterator>
#include <limits>
#include <span>
#include <stdexcept>
#include <string>
#include <type_traits>
#include <utility>
#include <vector>

using u8 = std::uint8_t;
using u32 = std::uint32_t;
using u64 = std::uint64_t;
using s32 = std::int32_t;
namespace Svc {
enum class MemoryPermission : u8 {ReadExecute,Read,ReadWrite};
enum class CreateProcessFlag : u32 {
    IsApplication = 1U << 0,
    Is64Bit = 1U << 1,
    AddressSpace64Bit = 1U << 2,
    AddressSpace64BitDeprecated = 1U << 3,
    AddressSpace32Bit = 1U << 4,
    AddressSpace32BitWithoutAlias = 1U << 5,
    AddressSpaceMask = 0x3c,
    EnableAslr = 1U << 6,
    DisableDeviceAddressSpaceMerge = 1U << 7,
    OptimizeMemoryAllocation = 1U << 8
};
constexpr CreateProcessFlag operator|(CreateProcessFlag a, CreateProcessFlag b) {
    return static_cast<CreateProcessFlag>(static_cast<u32>(a) | static_cast<u32>(b));
}
inline CreateProcessFlag& operator|=(CreateProcessFlag& a, CreateProcessFlag b) {
    return a = a | b;
}
constexpr CreateProcessFlag operator&(CreateProcessFlag a, CreateProcessFlag b) {
    return static_cast<CreateProcessFlag>(static_cast<u32>(a) & static_cast<u32>(b));
}
enum class LimitableResource {PhysicalMemoryMax};
inline constexpr u32 InvalidHandle = 0xFFFFFFFFU;
struct CreateProcessParameter {
    std::array<u8, 12> name{};
    std::array<u8, 4> version{};
    u64 program_id = 0;
    u64 code_address = 0;
    s32 code_num_pages = 0;
    CreateProcessFlag flags{};
    u32 reslimit = InvalidHandle;
    s32 system_resource_num_pages = 0;
};
}
namespace FileSys {
enum class ProgramAddressSpaceType : u8 {
    Is39Bit, Is36Bit, Is32Bit, Is32BitNoMap
};
struct ProgramMetadata {
    std::array<u8, 16> name{};
    std::vector<u32> kac;
    u64 title = 0;
    u64 system_resource_size = 0;
    unsigned core = 0;
    int pool = 0;
    bool arm64 = true;
    bool switch2 = false;
    ProgramAddressSpaceType address_type = ProgramAddressSpaceType::Is39Bit;
    bool IsSwitch2() const { return switch2; }
    int GetPoolPartition() const { return pool; }
    bool Is64BitProgram() const { return arm64; }
    ProgramAddressSpaceType GetAddressSpaceType() const { return address_type; }
    u64 GetTitleID() const { return title; }
    std::size_t GetSystemResourceSize() const { return system_resource_size; }
    const std::array<u8,16>& GetName() const { return name; }
    const std::vector<u32>& GetKernelCapabilities() const { return kac; }
    unsigned GetMainThreadCore() const { return core; }
};
}
struct Result {
    int code = 0;
    bool IsError() const { return code != 0; }
    bool IsSuccess() const { return code == 0; }
};
template<class F> struct HostScopeExit {
    F fn;
    ~HostScopeExit() { fn(); }
};
struct HostScopeMaker {};
template<class F> HostScopeExit<F> operator+(HostScopeMaker, F fn) {
    return {std::move(fn)};
}
#define SCOPE_EXIT auto ns2_scope_exit_guard_ = HostScopeMaker{} + [&]()
#define R_UNLESS(condition, result) do { if (!(condition)) return (result); } while (false)
#define R_TRY(expression) do { auto ns2_result_ = (expression); \
    if (ns2_result_.IsError()) return ns2_result_; } while (false)
#define R_SUCCEED() do { Kernel::h01_init_succeeded=true; return Result{}; } while(false)
#define ASSERT(expr) assert(expr)

namespace Kernel {
inline bool h01_init_succeeded=false;
inline constexpr u64 ProcessIdMin=100, ProcessIdMax=10000;
inline constexpr Result ResultOutOfResource{21};
inline constexpr Result ResultLimitReached{22};
inline constexpr Result ResultInvalidMemoryRegion{23};
enum class KMemoryState {Code};
struct CodeSet {
    struct Segment{u64 addr{};u32 size{};};
    std::vector<u8> memory;
    std::array<Segment,3> segments{};
    const Segment& CodeSegment()const{return segments[0];}
    const Segment& RODataSegment()const{return segments[1];}
    const Segment& DataSegment()const{return segments[2];}
};
enum class KMemoryPermission : u32 {KernelRead=1,NotMapped=2};
constexpr KMemoryPermission operator|(KMemoryPermission a,KMemoryPermission b) {
    return static_cast<KMemoryPermission>(static_cast<u32>(a)|static_cast<u32>(b));
}
constexpr bool True(Svc::CreateProcessFlag v){return static_cast<u32>(v)!=0;}
constexpr bool False(Svc::CreateProcessFlag v){return !True(v);}
using KProcessAddress = u64;
inline constexpr std::size_t PageSize = 0x1000;
inline u64 GetInteger(KProcessAddress p) { return p; }
struct KMemoryManager {
    enum class Pool : int { Application=0, System=1 };
};
struct DummySystem {
    bool fail_resource_limit=false;
    int GetGPUDirtyMemoryManager()const{return 0;}
};
struct FakeMemoryManager {
    unsigned calls = 0;
    bool fail_optimized{};
    Result InitializeOptimizedMemory(u64,KMemoryManager::Pool) {
        return fail_optimized ? Result{77}:Result{};
    }
    std::size_t GetSize(KMemoryManager::Pool pool) {
        ++calls;
        return pool == KMemoryManager::Pool::Application
             ? std::size_t{0x10000000} : std::size_t{0x8000000};
    }
};
struct KernelCore;
struct KSystemResource {
    bool secure{};
    unsigned opens{},closes{};
    void Open(KernelCore&){++opens;}
    void Close(KernelCore&){++closes;}
    bool IsSecureResource()const{return secure;}
};
struct KernelCore {
    DummySystem sys;
    FakeMemoryManager memory_manager;
    KSystemResource app{},sysres{};
    bool fail_reservation{};
    u64 next_pid{200};
    DummySystem& System(){return sys;}
    FakeMemoryManager& MemoryManager(){return memory_manager;}
    KSystemResource& GetAppSystemResource(){return app;}
    KSystemResource& GetSystemSystemResource(){return sysres;}
    u64 CreateNewUserProcessID(){return next_pid++;}
};
struct KResourceLimit;
struct KSecureSystemResource:KSystemResource {
    KSecureSystemResource(){secure=true;}
    static KSecureSystemResource* Create(KernelCore&) {
        static KSecureSystemResource singleton;
        return &singleton;
    }
    Result Initialize(KernelCore&,std::size_t,KResourceLimit*,KMemoryManager::Pool){
        return Result{};
    }
};
struct KResourceLimit {
    inline static unsigned created = 0;
    inline static unsigned closed = 0;
    void Close(KernelCore&) { ++closed; }
};
inline KResourceLimit* CreateResourceLimitForProcess(DummySystem& system,
                                                      std::size_t bytes) {
    if (system.fail_resource_limit) return nullptr;
    if (bytes != 0x10000000 && bytes != 0x8000000)
        throw std::runtime_error("wrong physical memory pool size");
    ++KResourceLimit::created;
    static KResourceLimit limit;
    return &limit;
}
struct KScopedResourceReservation {
    inline static unsigned committed{},rolled_back{};
    bool accepted{},is_committed{};
    KScopedResourceReservation(KernelCore& k,KResourceLimit*,
                               Svc::LimitableResource,std::size_t size)
      :accepted(!k.fail_reservation && size!=0) {}
    bool Succeeded()const{return accepted;}
    void Commit(){is_committed=true;++committed;}
    ~KScopedResourceReservation(){if(accepted&&!is_committed)++rolled_back;}
};
struct GuestMemory {
    bool attached{},gpu_dirty{};
    u64 address{};
    std::vector<u8> image;
    unsigned writes{};
    template<class T>void SetCurrentPageTable(T&){attached=true;}
    void SetGPUDirtyManagers(int){gpu_dirty=true;}
    void WriteBlock(u64 addr,const u8* data,std::size_t size) {
        if(!attached || !gpu_dirty || !data || size>0x100000)
            throw std::runtime_error("invalid guest code mapping");
        image.assign(data,data+size);address=addr;++writes;
    }
};
struct KPageTable {
    struct Record{u64 address{};u32 size{};Svc::MemoryPermission permission{};};
    std::vector<Record> permissions;
    bool fail_initialize{},fail_containment{},fail_map{};
    unsigned mapped_pages{},finalizations{},mapping_calls{};
    KProcessAddress captured_start{};
    Result Initialize(Svc::CreateProcessFlag,bool,bool,bool,KMemoryManager::Pool,
                      u64,u64,KSystemResource*,KResourceLimit*,GuestMemory&,
                      KProcessAddress start) {
        captured_start=start;
        return fail_initialize ? Result{31}:Result{};
    }
    bool CanContain(u64,std::size_t,KMemoryState)const{return !fail_containment;}
    Result MapPages(u64,std::size_t pages,KMemoryState,KMemoryPermission) {
        ++mapping_calls;
        mapped_pages=static_cast<unsigned>(pages);
        return fail_map ? Result{32}:Result{};
    }
    void Finalize(){mapped_pages=0;++finalizations;}
    void SetProcessMemoryPermission(u64 addr,u32 size,Svc::MemoryPermission kind) {
        permissions.push_back({addr,size,kind});
    }
    u64 GetHeapRegionSize() const { return 16ULL << 30; }
    u64 GetAliasRegionSize() const { return 64ULL << 30; }
    void AllowDeviceMappingOfExecPages(){}
};
struct KCapabilities {
    bool fail{};
    std::vector<u32> observed;
    Result InitializeForUser(std::span<const u32> caps,KPageTable*) {
        observed.assign(caps.begin(),caps.end());
        return fail ? Result{33}:Result{};
    }
    unsigned GetIntendedKernelMajorVersion()const{return 26;}
};
template<class F> struct OnResultFail {
    F fn;
    ~OnResultFail(){if(!h01_init_succeeded)fn();}
};
struct OnResultFailMaker{};
template<class F> OnResultFail<F> operator+(OnResultFailMaker,F f) {
    return OnResultFail<F>{std::move(f)};
}
#define ON_RESULT_FAILURE auto h01_guard_1 = OnResultFailMaker{} + [&]()
#define ON_RESULT_FAILURE_2 auto h01_guard_2 = OnResultFailMaker{} + [&]()

struct KProcess {
    bool m_is_application=false;
    bool m_is_switch2=false;
    unsigned m_ideal_core_id=999;
    bool fail_initialize=false;
    bool initialized=false;
    bool interfaces_initialized=false;
    bool m_is_default_application_system_resource{},m_is_immortal{};
    u64 m_process_id{};
    u64 m_max_process_memory{};
    KMemoryManager::Pool m_memory_pool=KMemoryManager::Pool::System;
    KSystemResource* m_system_resource{};
    KPageTable m_page_table;
    GuestMemory m_memory;
    GuestMemory& GetMemory(){return m_memory;}
    KCapabilities m_capabilities;
    Svc::CreateProcessParameter captured{};
    std::vector<u32> captured_caps;
    KMemoryManager::Pool captured_pool=KMemoryManager::Pool::System;
    KProcessAddress captured_aslr_start=0;
    Result Initialize(KernelCore&,const Svc::CreateProcessParameter&,
                      std::span<const u32>,KResourceLimit*,
                      KMemoryManager::Pool,KProcessAddress);
    Result Initialize(KernelCore&,const Svc::CreateProcessParameter& params,
                      KResourceLimit* resource,bool) {
        if(!resource)throw std::runtime_error("null kernel resource limit");
        initialized=true;
        captured=params;
        captured_caps=m_capabilities.observed;
        captured_pool=m_memory_pool;
        captured_aslr_start=m_page_table.captured_start;
        return Result{fail_initialize?123:0};
    }
    void InitializeInterfaces(KernelCore&){interfaces_initialized=true;}
    Result LoadFromMetadata(KernelCore&,const FileSys::ProgramMetadata&,
                            std::size_t,KProcessAddress,std::size_t);
    void LoadModule(KernelCore&,CodeSet,KProcessAddress);
};
"""

TEST = r"""
} // namespace Kernel
static void Require(bool v, const char* why) {
    if (!v) throw std::runtime_error(why);
}
static std::vector<u8> Bytes(const char* name) {
    std::ifstream f(name, std::ios::binary);
    Require(f.is_open(), "missing source fixture");
    return {std::istreambuf_iterator<char>{f}, std::istreambuf_iterator<char>{}};
}
static u32 Read32(const std::vector<u8>& b, std::size_t p) {
    Require(p <= b.size() && b.size()-p >= 4, "unreadable source integer");
    return static_cast<u32>(b[p]) | static_cast<u32>(b[p+1])<<8 |
           static_cast<u32>(b[p+2])<<16 | static_cast<u32>(b[p+3])<<24;
}
static u64 Read64(const std::vector<u8>& b, std::size_t p) {
    return static_cast<u64>(Read32(b,p)) |
           (static_cast<u64>(Read32(b,p+4))<<32);
}
static FileSys::ProgramMetadata ParseKnownPublicFixture(const std::vector<u8>& npdm) {
    Require(npdm.size()==0x600 && std::memcmp(npdm.data(),"META",4)==0,
            "not known public NPDM");
    Require(npdm[0x0C]==0x07 && npdm[0x0E]==44 && npdm[0x0F]==0,
            "unexpected public AArch64/priority/core");
    Require(Read32(npdm,0x70)==0x80 && Read32(npdm,0x74)==0xC0 &&
            Read32(npdm,0x78)==0x140 && Read32(npdm,0x7C)==0x400 &&
            std::memcmp(npdm.data()+0x80,"ACI0",4)==0,
            "unexpected public ACI/ACID position");
    Require(Read32(npdm,0xB0)==0x80 && Read32(npdm,0xB4)==12,
            "unexpected public kernel capabilities layout");
    FileSys::ProgramMetadata result;
    std::copy_n(npdm.begin()+0x20, result.name.size(), result.name.begin());
    result.title = Read64(npdm,0x90);
    Require(result.title==0x0100000000000420ULL,
            "unexpected public HOS homebrew title");
    const std::array<u8,11> expected{'N','S','2','-','H','O','S','T','-','H','B'};
    Require(std::equal(expected.begin(),expected.end(),result.name.begin()) &&
            std::all_of(result.name.begin()+expected.size(),
                        result.name.end(),[](u8 b){return b==0;}),
            "unexpected public HOS process name");
    result.kac={Read32(npdm,0x100),Read32(npdm,0x104),Read32(npdm,0x108)};
    Require(result.kac == std::vector<u32>{0x000043F7,0x0001100F,0x2018080F},
            "unexpected public HOS KAC");
    result.pool=0;
    result.core=npdm[0x0F];
    result.system_resource_size=0;
    result.arm64=true;
    return result;
}
static std::size_t CodeBytesFromKnownNso(const std::vector<u8>& nso) {
    Require(nso.size()>=0x100 && std::memcmp(nso.data(),"NSO0",4)==0 &&
            Read32(nso,0x0C)==0, "bad public NSO");
    const std::size_t last=Read32(nso,0x34);
    const std::size_t len=Read32(nso,0x38);
    const std::size_t bss=Read32(nso,0x3C);
    Require(last==0x2000 && bss==0x1000 && len>0 && len<0x1000,
            "unexpected public NSO memory layout");
    const auto total=last+len+bss;
    return (total+0xFFF)&~std::size_t{0xFFF};
}
static Kernel::CodeSet PrepareGuestImage(const std::vector<u8>& nso,std::size_t size) {
    Kernel::CodeSet code;code.memory.assign(size,0);
    for(unsigned i=0;i<3;++i) {
        const auto h=0x10+0x10*i;
        const u32 file=Read32(nso,h),offset=Read32(nso,h+4),len=Read32(nso,h+8);
        Require(file>=0x100 && file<=nso.size() && len<=nso.size()-file &&
                offset<size && len<=size-offset,"bad public NSO section bounds");
        std::copy_n(nso.begin()+file,len,code.memory.begin()+offset);
        const u32 bss=i==2?Read32(nso,0x3c):0;
        code.segments[i]={offset,static_cast<u32>((u64{len}+bss+0xfff)&~u64{0xfff})};
    }
    return code;
}
static void VerifyCase(const FileSys::ProgramMetadata& metadata,
                       std::size_t code_bytes,
                       FileSys::ProgramAddressSpaceType address_type,
                       u64 expected_address,
                       Svc::CreateProcessFlag expected_address_flag,
                       bool app) {
    auto m=metadata;
    m.address_type=address_type;
    m.pool=app?0:1;
    Kernel::KResourceLimit::created=0;
    Kernel::KResourceLimit::closed=0;
    Kernel::KProcess process;
    Kernel::KernelCore kernel;
    Kernel::h01_init_succeeded=false;
    constexpr u64 start=0x200000;
    constexpr std::size_t offset=0x4000;
    const auto result=process.LoadFromMetadata(kernel,m,code_bytes,start,offset);
    Require(result.IsSuccess() && process.initialized && process.interfaces_initialized,
            "real KProcess metadata path did not initialize");
    Require(process.captured.code_address==expected_address &&
            process.captured.code_num_pages ==
                static_cast<s32>(code_bytes/Kernel::PageSize) &&
            process.captured.system_resource_num_pages==0,
            "real KProcess code address/page fields incorrect");
    const auto expected_flags = expected_address_flag |
             Svc::CreateProcessFlag::Is64Bit |
             (app ? Svc::CreateProcessFlag::IsApplication :
                    static_cast<Svc::CreateProcessFlag>(0));
    Require(process.captured.flags==expected_flags &&
            process.m_is_application==app && !process.m_is_switch2 &&
            process.m_ideal_core_id==0,
            "real KProcess CPU/ASLR/application flags incorrect");
    Require(process.captured.program_id==0x0100000000000420ULL &&
            std::equal(process.captured.name.begin(),process.captured.name.end(),
                       m.name.begin()) &&
            process.captured.reslimit==Svc::InvalidHandle,
            "real KProcess header identity/handle incorrect");
    Require(process.captured_caps==m.kac &&
            process.captured_aslr_start==start &&
            process.captured_pool==(app?Kernel::KMemoryManager::Pool::Application:
                                        Kernel::KMemoryManager::Pool::System),
            "real KProcess did not pass original kernel capabilities/pool");
    Require(kernel.memory_manager.calls==1 &&
            Kernel::KResourceLimit::created==1 &&
            Kernel::KResourceLimit::closed==1,
            "real KProcess resource-limit scope/closure incorrect");
    Require(process.m_page_table.mapped_pages==code_bytes/Kernel::PageSize &&
            process.m_page_table.finalizations==0 &&
            process.m_memory.attached && process.m_memory.gpu_dirty,
            "real KProcess Initialize did not map the guest code pages");
}
int main(int argc, char** argv) {
    try {
        Require(argc==3, "usage: test_real_kprocess_metadata main.npdm main");
        const auto npdm=Bytes(argv[1]);
        const auto nso=Bytes(argv[2]);
        const auto metadata=ParseKnownPublicFixture(npdm);
        const auto code_bytes=CodeBytesFromKnownNso(nso);
        Require(code_bytes==0x4000, "unexpected source NSO image page count");
        constexpr u64 start=0x200000, offset=0x4000;
        using A=FileSys::ProgramAddressSpaceType;
        using F=Svc::CreateProcessFlag;
        VerifyCase(metadata,code_bytes,A::Is39Bit,0x80000000ULL+start+offset,
                   F::AddressSpace64Bit,true);
        VerifyCase(metadata,code_bytes,A::Is36Bit,0x8000000ULL+start+offset,
                   F::AddressSpace64BitDeprecated,true);
        VerifyCase(metadata,code_bytes,A::Is32Bit,0x200000ULL+start+offset,
                   F::AddressSpace32Bit,true);
        VerifyCase(metadata,code_bytes,A::Is32BitNoMap,0x200000ULL+start+offset,
                   F::AddressSpace32BitWithoutAlias,true);
        VerifyCase(metadata,code_bytes,A::Is39Bit,0x80000000ULL+start+offset,
                   F::AddressSpace64Bit,false);

        // Single actual KProcess: metadata -> page-map Init -> guest NSO write.
        // Only the guest page backing and final teardown are host stand-ins.
        Kernel::h01_init_succeeded=false;
        Kernel::KernelCore linked_kernel;
        Kernel::KProcess linked;
        Require(linked.LoadFromMetadata(linked_kernel,metadata,code_bytes,start,offset)
                .IsSuccess() && linked.m_page_table.mapped_pages==4,
                "actual metadata to guest page mapping failed");
        const auto guest=PrepareGuestImage(nso,code_bytes);
        const u64 base=linked.captured.code_address;
        linked.LoadModule(linked_kernel,guest,base);
        Require(linked.m_memory.writes==1 && linked.m_memory.address==base &&
                linked.m_memory.image==guest.memory &&
                linked.m_page_table.permissions.size()==3,
                "actual NSO guest image/permissions not published");
        for(unsigned i=0;i<3;++i) {
            const auto& seen=linked.m_page_table.permissions[i];
            Require(seen.address==base+guest.segments[i].addr &&
                    seen.size==guest.segments[i].size &&
                    seen.permission==static_cast<Svc::MemoryPermission>(i),
                    "actual NSO segment protection incorrect");
        }
        linked.m_page_table.Finalize();
        Require(linked.m_page_table.mapped_pages==0,
                "host teardown left guest code pages published");

        Kernel::KResourceLimit::created=0;
        Kernel::KResourceLimit::closed=0;
        Kernel::KernelCore kernel;
        Kernel::KProcess denied;
        Kernel::h01_init_succeeded=false;
        denied.fail_initialize=true;
        const auto error=denied.LoadFromMetadata(kernel,metadata,code_bytes,
                                                  start,offset);
        Require(error.IsError() && error.code==123 && denied.initialized &&
                !denied.interfaces_initialized &&
                denied.m_page_table.mapped_pages==0 &&
                denied.m_page_table.finalizations==1 &&
                Kernel::KResourceLimit::created==1 &&
                Kernel::KResourceLimit::closed==1,
                "real KProcess late base failure did not roll back mapped pages");
        // Negative owner executions: reject early and late allocation/map/
        // user-capability failures. Pages must not leak into a failed PID.
        for(unsigned mode=0;mode<5;++mode) {
            Kernel::KProcess rejected;
            Kernel::KernelCore failing_kernel;
            Kernel::h01_init_succeeded=false;
            if(mode==0)failing_kernel.fail_reservation=true;
            if(mode==1)rejected.m_page_table.fail_initialize=true;
            if(mode==2)rejected.m_page_table.fail_containment=true;
            if(mode==3)rejected.m_page_table.fail_map=true;
            if(mode==4)rejected.m_capabilities.fail=true;
            const auto invalid=rejected.LoadFromMetadata(
                failing_kernel,metadata,code_bytes,start,offset);
            Require(invalid.IsError() && !rejected.initialized &&
                    !rejected.interfaces_initialized &&
                    rejected.m_page_table.mapped_pages==0 &&
                    failing_kernel.app.opens==failing_kernel.app.closes,
                    "real KProcess Initialize guest code pages leaked");
            if(mode>=2)Require(rejected.m_page_table.finalizations==1,
                               "real KProcess late failure skipped page table finalize");
            if(mode==0)Require(rejected.m_page_table.mapping_calls==0,
                               "resource failure mapped guest pages");
        }
        // An OOM in the resource-limit allocator must return before
        // scope registration and before guest page/handle publication.
        // Independent late-failure cases above legitimately allocate and
        // close resource-limit fixtures. Reset counters for this original
        // null-allocation baseline, which must perform NO new allocation.
        Kernel::KResourceLimit::created=1;
        Kernel::KResourceLimit::closed=1;
        kernel.sys.fail_resource_limit = true;
        Kernel::h01_init_succeeded=false;
        Kernel::KProcess oom;
        const auto no_resource = oom.LoadFromMetadata(kernel, metadata, code_bytes,
                                                        start, offset);
        Require(no_resource.IsError() &&
                no_resource.code == Kernel::ResultOutOfResource.code &&
                !oom.initialized && !oom.interfaces_initialized &&
                Kernel::KResourceLimit::created == 1 &&
                Kernel::KResourceLimit::closed == 1,
                "real KProcess null resource limit must fail before process handoff");
        std::cout << "H01_KPROCESS_METADATA_TO_INIT_PAGE_ROLLBACK_HOST_PASS"
                  << " actual_owner_method=1 public_npdm_and_nso=1"
                  << " all_address_space_flags=1 code_pages=4"
                  << " core_and_kac_forwarding=1 resource_scope_exit=1"
                  << " failing_Initialize_short_circuit=1"
                  << " null_resource_limit_rejected=1"
                  << " actual_kernel_Initialize_executed=1"
                   << " LoadModule_joined=1 guest_nso_bytes=exact permissions=3"
                  << " failing_page_and_caps=rolled_back"
                  << " PS5_runtime_not_executed=1\n";
        return 0;
    } catch (const std::exception& e) {
        std::cerr << "NS2_REAL_KPROCESS_LOADFROMMETADATA_HOST_FAIL: "
                  << e.what() << '\n';
        return 1;
    }
}
"""

def actual_initializer(source: str) -> str:
    if source.count(INIT_START) != 1 or source.count(INIT_STOP) != 1:
        raise AssertionError("Maintained KProcess::Initialize anchor changed")
    method = INIT_START + source.split(INIT_START, 1)[1].split(INIT_STOP, 1)[0]
    for marker in ("m_page_table.MapPages(", "m_capabilities.InitializeForUser(",
                   "ON_RESULT_FAILURE_2", "m_page_table.Finalize()",
                   "memory_reservation.Commit()"):
        if marker not in method:
            raise AssertionError("Missing page-map rollback owner: "+marker)
    return method

def actual_module(source: str) -> str:
    assert source.count(MODULE_START)==1 and MODULE_END in source.split(MODULE_START,1)[1]
    body=MODULE_START+source.split(MODULE_START,1)[1].split(MODULE_END,1)[0]
    assert "GetMemory().WriteBlock" in body and "SetProcessMemoryPermission" in body
    return body

def unchanged_member(source: str) -> str:
    if source.count(START) != 1 or STOP not in source.split(START,1)[1]:
        raise AssertionError("Maintained KProcess metadata function anchors changed")
    method = START + source.split(START,1)[1].split(STOP,1)[0]
    for anchor in ("CreateResourceLimitForProcess", "SCOPE_EXIT",
                   "R_UNLESS(res_limit != nullptr, ResultOutOfResource)",
                   "CreateProcessParameter", "GetKernelCapabilities",
                   "this->Initialize(", "InitializeInterfaces("):
        if anchor not in method:
            raise AssertionError(f"Maintained KProcess owner changed: {anchor}")
    return method

def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--npdm", type=Path, required=True)
    parser.add_argument("--nso", type=Path, required=True)
    args = parser.parse_args()
    if not args.npdm.is_file() or not args.nso.is_file():
        raise FileNotFoundError("Missing paired public ExeFS homebrew")
    with tempfile.TemporaryDirectory(prefix="ns2-kprocess-metadata-host-") as d:
        for owner_name, owner_path in OWNERS:
            src = owner_path.read_text(encoding="utf-8")
            method = unchanged_member(src)
            initializer = actual_initializer(src)
            cpp = Path(d) / f"kprocess_metadata_{owner_name}.cpp"
            module=actual_module(src)
            cpp.write_text(PREFIX + "\n" + initializer + "\n" + method +
                           "\n" + module + "\n" + TEST,
                           encoding="utf-8")
            for cxx in ("clang++","g++"):
                if not shutil.which(cxx):
                    raise RuntimeError("Host compiler unavailable: "+cxx)
                exe = Path(d) / f"{owner_name}_{cxx.replace('+','p')}"
                subprocess.run([cxx,"-std=c++20","-O1","-g","-Wall","-Wextra",
                                "-Werror","-Wno-unused-parameter",
                                "-fsanitize=address,undefined",
                                "-fno-sanitize-recover=all",
                                "-fno-omit-frame-pointer",str(cpp),"-o",str(exe)],
                               timeout=120,check=True)
                subprocess.run([str(exe),str(args.npdm.resolve()),str(args.nso.resolve())],
                               timeout=30,check=True)
            print(f"H01_REAL_KPROCESS_{owner_name.upper()}_OWNER_PASS", flush=True)

if __name__ == "__main__":
    main()
