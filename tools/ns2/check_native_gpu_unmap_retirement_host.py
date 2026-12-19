#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Execute selected NS2 GPU worker 212/213 and the 102 destructive boundary.

This qualifies actual C++ handler/gate under host and PS5_NATIVE preprocessor
paths, with mock NVDRV operations and real MappingLedger. It does NOT run the
PS5 Vulkan driver or prove physical GPU retirement.
"""
from pathlib import Path
import os
import shutil
import subprocess
import tempfile

ROOT=Path(__file__).resolve().parents[2]
vendor=ROOT/"vendor"
source=(vendor/"encore-active/eden/src/core/hle/service/am/service/gpu_worker.cpp").read_text()
a="void IGpuWorker::NormalUnmapGpuMemory4K("
b="void IGpuWorker::CreateSparseRegion("
assert source.count(a)==source.count(b)==1
unmap=a+source.split(a,1)[1].split(b,1)[0]
ma="void IGpuWorker::NormalModifyGpuMemory4K("
assert source.count(ma)==1
modify=ma+source.split(ma,1)[1].split(a,1)[0]
assert modify.count("TryRetireNativeMappings()")==2
assert modify.count("ModifyNativeKind(")==2
assert 'm_quarantined_nv_session' in unmap
assert unmap.count("TryRetireNativeMappings()")==2
assert unmap.count("UnmapNative4K(")==2
release=source.split("Result IGpuWorker::ReleaseMemory(",1)[1].split(
    "void IGpuWorker::CreateGpuAccessibleMemory(",1)[0]
# Extract the exact new producer of the raw-NVDRV-alias decision as well
# as the fence gate. Starting at the old `if` omitted its C++ owner and let
# an obsolete witness compile without exercising 102's true admission.
start="    bool has_native_aliases{};"
end="    // All allocations completed before this point."
assert release.count(start)==1 and release.count(end)==1
gate=start+release.split(start,1)[1].split(end,1)[0]
assert gate.index("HasNativeMappingsOfHandle(id)") < gate.index(
    "TryRetireNativeMappings()")
assert gate.index("has_native_aliases ||") < gate.index("TryRetireNativeMappings()")
assert gate.index("TryRetireNativeMappings()") < len(gate)
assert gate.index("return Kernel::ResultBusy;") > gate.index("TryRetireNativeMappings()")
cpp=r"""
#include <algorithm>
#include <array>
#include <cassert>
#include <chrono>
#include <cstdint>
#include <memory>
#include <thread>
#include <mutex>
#include <optional>
#include <set>
#include <vector>
#include "core/hle/service/am/service/gpu_worker_protocol.h"
using u32=std::uint32_t;
using u64=std::uint64_t;
struct Result { u32 raw{}; constexpr bool IsSuccess() const {return raw==0;} };
inline constexpr Result ResultSuccess{};
namespace Kernel {
inline constexpr Result ResultInvalidCombination{1}, ResultNotFound{2},
    ResultInvalidState{3}, ResultBusy{4};
struct KernelCore {};
struct KEvent {
    unsigned signals{};
    void Signal(KernelCore&) {++signals;}
};
}
namespace Service::Nvidia {
using DeviceFD=int;
enum class NvResult {Success,InvalidState};
namespace Devices {
struct NativeAS {
    unsigned unmaps{}, modifies{}, alias_scans{};
    bool modify_ok{true}, has_aliases{false};
    bool HasNativeMappingsOfHandle(u32 handle) {
        assert(handle==27);
        ++alias_scans;
        return has_aliases;
    }
    NvResult ModifyNativeKind(u64 address,u64 size,std::uint8_t) {
        assert(address==0x20000 && size==0x2000);
        ++modifies;
        return modify_ok ? NvResult::Success : NvResult::InvalidState;
    }
    NvResult UnmapNative4K(u64 address,u64 size) {
        assert(address==0x20000 && size==0x2000);
        ++unmaps;
        return NvResult::Success;
    }
};
}
}
struct HLERequestContext {
    std::array<u32,11> packet{0xe5,7,7,0x20000,0,0x21fff,0,0,3};
    u32 command{213};
    std::vector<u64> reply{};
    const u32* CommandBuffer() const {return packet.data();}
    u32 GetCommand() const {return command;}
};
namespace IPC {
struct ResponseBuilder {
    HLERequestContext& ctx;
    ResponseBuilder(HLERequestContext& c,unsigned):ctx(c){ctx.reply.clear();}
    template<class T> void Push(T value){ctx.reply.push_back(u64(value));}
};
}
namespace Service::AM {
namespace GW=GpuWorkerProtocol;
inline void TraceNs2WorkerResult(unsigned,u32) {}
struct BlockingBoundaryTrace {BlockingBoundaryTrace(const char*,u32,u64,u64){}};
Result TranslateMappingStatus(GW::LedgerStatus s) {
    return s==GW::LedgerStatus::Success ? ResultSuccess :
           s==GW::LedgerStatus::NotFound ? Kernel::ResultNotFound :
           Kernel::ResultInvalidState;
}
struct IdentityGpuMapping {
    u32 handle{27};
    u64 address{0x20000},size{0x2000};
    std::vector<u32> spaces{7};
    unsigned mapped_count{1};
    bool HasSpace(u32 as) const {
        return std::find(spaces.begin(),spaces.end(),as)!=spaces.end();
    }
    void RemoveSpace(u32 as) {
        auto it=std::find(spaces.begin(),spaces.end(),as);
        if(it!=spaces.end()){spaces.erase(it);--mapped_count;}
    }
};
struct FakeGPU {
    bool retire_ok{true};
    unsigned calls{},idles{};
    bool TryRetireNativeMappings(){++calls;return retire_ok;}
    void WaitForIdle(){++idles;}
};
struct System {FakeGPU gpu{};FakeGPU& GPU(){return gpu;}};
struct SharedState {
    std::mutex mutex{};
    struct Spaces {
        bool Owns(u32 as) const{return as==7;}
        std::array<std::optional<u32>,1> OwnedIds() const {
            return {std::optional<u32>{7}};
        }
    } address_spaces{};
    std::array<Kernel::KEvent*,GW::MaxNotifications> events{};
    std::vector<IdentityGpuMapping> identity_gpu_mappings{};
    std::shared_ptr<Nvidia::Devices::NativeAS> owner=
        std::make_shared<Nvidia::Devices::NativeAS>();
    std::shared_ptr<Nvidia::Devices::NativeAS> FindOwnedAddressSpace(Nvidia::DeviceFD id){
        return id==7 ? owner : nullptr;
    }
    bool SuppressIdentityBeforeImport(IdentityGpuMapping&,u32){return false;}
    bool UnmapBeforeImport(const GW::Unmap4K&){return false;}
    bool ModifyBeforeImport(const GW::Modify4K&){return false;}
    bool ModifyIdentityBeforeImport(IdentityGpuMapping&,const GW::Modify4K&){return false;}
};
struct IGpuWorker {
    std::mutex m_mutex{};
    std::shared_ptr<SharedState> m_shared=std::make_shared<SharedState>();
    GW::MappingLedger m_mappings{},m_sparse_overlays{};
    std::set<u32> m_pending_device_unlocks{};
    std::vector<u32> m_memory{27};
    bool m_quarantined_nv_session{};
    System system{};
    Kernel::KernelCore kernel{};
    void NormalUnmapGpuMemory4K(HLERequestContext&);
    void NormalModifyGpuMemory4K(HLERequestContext&);
    Result Probe102(bool with_sparse=false);
};
__UNMAP__
__MODIFY__
Result IGpuWorker::Probe102(bool with_sparse) {
    // The full shipping ReleaseMemory receives this handle as its argument.
    // The extracted subpath needs the same identifier, not a bypass of its
    // newly added alias-owner check.
    const u32 id=27;
    std::vector<int> sparse_restore{};
    if (with_sparse) sparse_restore.push_back(1);
    std::vector<int> mapped_memory{};
    auto identity_it=m_shared->identity_gpu_mappings.end();
__GATE__
    return ResultSuccess;
}
}
static HLERequestContext valid_modify() {
    HLERequestContext ctx{};
    ctx.command=212;
    ctx.packet={0xe4,9,7,0x20000,0,0x21fff,0,0,0,1,3};
    return ctx;
}
int main() {
    using namespace Service::AM;
    IGpuWorker ledger;
    Kernel::KEvent event{};
    ledger.m_shared->events[3]=&event;
    const GW::Map4K mapping{7,27,1,3,0x20000,0x2000,0,0,0,0,0};
    assert(ledger.m_mappings.RecordMapped(mapping)==GW::LedgerStatus::Success);
    ledger.m_quarantined_nv_session=true;
    HLERequestContext quarantined{};
    ledger.NormalUnmapGpuMemory4K(quarantined);
    assert(quarantined.reply[0]==Kernel::ResultInvalidState.raw);
    assert(ledger.m_mappings.Count()==1 && ledger.m_shared->owner->unmaps==0 &&
           event.signals==0);
    ledger.m_quarantined_nv_session=false;
#ifdef PS5_NATIVE
    ledger.system.gpu.retire_ok=false;
    HLERequestContext parked{};
    ledger.NormalUnmapGpuMemory4K(parked);
    assert(parked.reply[0]==Kernel::ResultBusy.raw);
    // Bounded wait: the unmap handler retries retirement up to 20 times
    // before reporting Busy to the guest.
    assert(ledger.m_mappings.Count()==1 && ledger.m_shared->owner->unmaps==0 &&
           event.signals==0 && ledger.system.gpu.calls==20);
    ledger.system.gpu.retire_ok=true;
#endif
    HLERequestContext accepted{};
    ledger.NormalUnmapGpuMemory4K(accepted);
    assert(accepted.reply[0]==0 && ledger.m_mappings.Count()==0 &&
           ledger.m_shared->owner->unmaps==1 && event.signals==1);
    HLERequestContext duplicate{};
    ledger.NormalUnmapGpuMemory4K(duplicate);
    assert(duplicate.reply[0]==Kernel::ResultNotFound.raw &&
           ledger.m_shared->owner->unmaps==1 && event.signals==1);

    // Real GSV 212: a successful retirement is required before changing a PTE kind.
    IGpuWorker modifier;
    Kernel::KEvent modification_event{};
    modifier.m_shared->events[3]=&modification_event;
    assert(modifier.m_mappings.RecordMapped(mapping)==GW::LedgerStatus::Success);
    modifier.m_quarantined_nv_session=true;
    auto forbidden_modify=valid_modify();
    modifier.NormalModifyGpuMemory4K(forbidden_modify);
    assert(forbidden_modify.reply[0]==Kernel::ResultInvalidState.raw &&
           forbidden_modify.reply[1]==0 && modifier.m_shared->owner->modifies==0 &&
           modification_event.signals==0);
    modifier.m_quarantined_nv_session=false;
#ifdef PS5_NATIVE
    modifier.system.gpu.retire_ok=false;
    auto busy_modify=valid_modify();
    modifier.NormalModifyGpuMemory4K(busy_modify);
    assert(busy_modify.reply[0]==Kernel::ResultBusy.raw &&
           busy_modify.reply[1]==0 && modifier.m_shared->owner->modifies==0 &&
           modifier.m_mappings.Count()==1 && modification_event.signals==0);
    modifier.system.gpu.retire_ok=true;
#endif
    auto good_modify=valid_modify();
    modifier.NormalModifyGpuMemory4K(good_modify);
    assert(good_modify.reply[0]==0 && modifier.m_shared->owner->modifies==1 &&
           modifier.m_mappings.Count()==1 && modification_event.signals==1);

    // Independent 101 identity mapping: no explicit 211 ledger exists.
    IGpuWorker identity;
    Kernel::KEvent identity_event{};
    identity.m_shared->events[3]=&identity_event;
    identity.m_shared->identity_gpu_mappings.emplace_back();
#ifdef PS5_NATIVE
    identity.system.gpu.retire_ok=false;
    HLERequestContext refused_identity{};
    identity.NormalUnmapGpuMemory4K(refused_identity);
    assert(refused_identity.reply[0]==Kernel::ResultBusy.raw &&
           identity.m_shared->owner->unmaps==0 &&
           identity.m_shared->identity_gpu_mappings.front().HasSpace(7) &&
           identity_event.signals==0);
    identity.system.gpu.retire_ok=true;
#endif
    HLERequestContext accepted_identity{};
    identity.NormalUnmapGpuMemory4K(accepted_identity);
    assert(accepted_identity.reply[0]==0 &&
           identity.m_shared->owner->unmaps==1 &&
           !identity.m_shared->identity_gpu_mappings.front().HasSpace(7) &&
           identity_event.signals==1);

    IGpuWorker identity_modifier;
    Kernel::KEvent identity_modifier_event{};
    identity_modifier.m_shared->events[3]=&identity_modifier_event;
    identity_modifier.m_shared->identity_gpu_mappings.emplace_back();
#ifdef PS5_NATIVE
    identity_modifier.system.gpu.retire_ok=false;
    auto busy_identity_modify=valid_modify();
    identity_modifier.NormalModifyGpuMemory4K(busy_identity_modify);
    assert(busy_identity_modify.reply[0]==Kernel::ResultBusy.raw &&
           identity_modifier.m_shared->owner->modifies==0 &&
           identity_modifier.m_shared->identity_gpu_mappings.front().HasSpace(7) &&
           identity_modifier_event.signals==0);
    identity_modifier.system.gpu.retire_ok=true;
#endif
    auto good_identity_modify=valid_modify();
    identity_modifier.NormalModifyGpuMemory4K(good_identity_modify);
    assert(good_identity_modify.reply[0]==0 &&
           identity_modifier.m_shared->owner->modifies==1 &&
           identity_modifier.m_shared->identity_gpu_mappings.front().HasSpace(7) &&
           identity_modifier_event.signals==1);

    // Preserve the original sparse 102 barrier test, independent of aliases.
    IGpuWorker destroy;
#ifdef PS5_NATIVE
    destroy.system.gpu.retire_ok=false;
    assert(destroy.Probe102(true).raw==Kernel::ResultBusy.raw &&
           destroy.system.gpu.calls==1);
    destroy.system.gpu.retire_ok=true;
#endif
    assert(destroy.Probe102(true).raw==0);
    // New contract: a raw NVDRV alias ALONE requires the same genuine fence.
    IGpuWorker raw_alias;
    raw_alias.m_shared->owner->has_aliases=true;
#ifdef PS5_NATIVE
    raw_alias.system.gpu.retire_ok=false;
    assert(raw_alias.Probe102().raw==Kernel::ResultBusy.raw &&
           raw_alias.system.gpu.calls==1 &&
           raw_alias.m_shared->owner->alias_scans==1);
    raw_alias.system.gpu.retire_ok=true;
#endif
    assert(raw_alias.Probe102().raw==0 &&
           raw_alias.m_shared->owner->has_aliases &&
           raw_alias.m_shared->owner->alias_scans>=1);
    // No owned mapping/alias: do not fabricate GPU work or an unnecessary
    // fence. A raw alias from a different handle cannot trigger 102's gate.
    IGpuWorker empty;
    empty.system.gpu.retire_ok=false;
    assert(empty.Probe102().raw==0 && empty.system.gpu.calls==0 &&
           empty.m_shared->owner->alias_scans==1);
}
""".replace("__UNMAP__",unmap).replace("__MODIFY__",modify).replace("__GATE__",gate)
compilers=list(dict.fromkeys(x for x in (shutil.which("clang++"),shutil.which("g++")) if x))
assert compilers,"At least one C++20 compiler required"
with tempfile.TemporaryDirectory(prefix="encore-native-102-213-") as directory:
    src=Path(directory)/"native_retirement.cpp"
    src.write_text(cpp)
    for cc in compilers:
        for native in (False,True):
            for opt in ("-O0","-O2"):
                exe=Path(directory)/(Path(cc).name+str(int(native))+opt)
                args=[cc,"-std=c++20",opt,"-Wall","-Wextra","-Werror",
                      "-fsanitize=undefined","-fno-sanitize-recover=all",
                      "-I"+str(vendor/"encore-active/eden/src")]
                if native: args.append("-DPS5_NATIVE=1")
                args += [str(src),"-o",str(exe)]
                built=subprocess.run(args,capture_output=True,text=True,timeout=60)
                assert built.returncode==0,built.stderr[-6500:]
                run=subprocess.run([str(exe)],capture_output=True,text=True,timeout=25)
                assert run.returncode==0,run.stderr[-6500:]
                print("NS2_NATIVE_102_212_213_RETIREMENT_PASS",Path(cc).name,opt,
                      "ps5_native="+str(int(native)),
                      "guest_213=real_C++ identity=real_C++ 102=exact_gate",
                      flush=True)
