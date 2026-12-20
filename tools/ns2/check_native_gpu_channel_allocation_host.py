#!/usr/bin/env python3
"""Exercise the real NVDRV H:0x18/0x1a/ctx owner guard under host UBSan.

The method body is extracted byte-for-byte from the maintained nvhost_gpu
source; only Core, KProcess and FD interfaces are supplied as host mocks.
The original native/legacy identity registry and exact source structure are
checked without a PS5 build or enabling the experimental native driver.
"""
from pathlib import Path
import os
import shutil
import subprocess
import sys
import tempfile

ROOT=Path(__file__).resolve().parents[2]
CPP=ROOT/'vendor/encore-active/eden/src/core/hle/service/nvdrv/devices/nvhost_gpu.cpp'
HEADER=ROOT/'vendor/encore-active/eden/src/core/hle/service/nvdrv/devices/nvhost_gpu.h'
code=CPP.read_text()
name='NvResult nvhost_gpu::ValidateChannelOwner(DeviceFD fd, u64& program_id)'
assert code.count(name)==1
start=code.index(name)
brace=code.index('{',start)
depth=1
end=brace+1
while depth:
    if code[end]=='{':depth+=1
    elif code[end]=='}':depth-=1
    end+=1
body=code[start:end]
assert 'sessions.find(fd)' in body
assert 'sessions[fd]' not in body
assert 'program_id = process->GetProgramId();' in body
assert 'const bool native =' in body
assert 'const bool native = UsesNativeAbi(fd);' in body
assert 'if (native && !NativeEpochCurrent(fd))' in body
assert '!UsesNativeAbi(opened_fd.first)' in body
assert '!NativeEpochCurrent(opened_fd.first)' in body
assert 'else if (UsesNativeAbi(opened_fd.first))' in body
def extract_method(signature):
    assert code.count(signature) == 1
    begin = code.index(signature)
    end = code.index('\n}', begin) + 2
    return code[begin:end]
abi = extract_method('bool nvhost_gpu::UsesNativeAbi(DeviceFD fd)')
epoch = extract_method('bool nvhost_gpu::NativeEpochCurrent(DeviceFD fd) const')
assert 'const auto session_it = sessions.find(fd);' in abi
assert 'native_generations.contains(fd)' in abi
assert 'NativeGpuProcessRegistry::Instance().CaptureTicket(session->process)' in abi
assert 'native_generations.emplace(fd, ticket->generation);' in abi
assert 'NativeGpuProcessRegistry::Instance().IsCurrent(' in epoch
assert body.index('sessions.find(fd)') < body.index('program_id = process->GetProgramId();')
assert '[[nodiscard]] NvResult ValidateChannelOwner(DeviceFD fd, u64& program_id);' in HEADER.read_text()
assert 'mutable std::mutex native_identity_mutex;' in HEADER.read_text()
assert 'mutable ::Common::unordered_map<DeviceFD, u64> native_generations;' not in HEADER.read_text()
assert 'std::scoped_lock identity_lock{native_identity_mutex};' in abi
assert 'std::scoped_lock identity_lock{native_identity_mutex};' in epoch
for method in ('AllocGPFIFOEx','AllocGPFIFOEx2'):
    segment=code.split(f'NvResult nvhost_gpu::{method}(',1)[1].split('return NvResult::Success;\n}',1)[0]
    assert 'sessions[fd]' not in segment
    assert 'std::scoped_lock lk(channel_mutex);' in segment
    assert segment.count('ValidateChannelOwner(fd, program_id)')==1
    assert segment.index('ValidateChannelOwner(fd, program_id)') < segment.index('channel_state->initialized')
    assert segment.index('ValidateChannelOwner(fd, program_id)') < segment.index('channel_state->program_id = program_id;')
    assert segment.index('ValidateChannelOwner(fd, program_id)') < segment.index('InitChannel(')
context=code.split('NvResult nvhost_gpu::AllocateObjectContext(',1)[1].split('return NvResult::Success;\n}',1)[0]
assert 'ValidateChannelOwner(fd, verified_program_id)' in context
assert context.index('ValidateChannelOwner(') < context.index('params.flags = allowed_mask;')
assert context.index('ValidateChannelOwner(') < context.index('ctxObjs[ctx_class_number_index] = params;')
# SubmitGPFIFOImpl's original per-native-owner gate remains in place.
submission=code.split('NvResult nvhost_gpu::SubmitGPFIFOImpl(',1)[1].split('Core::Memory::Memory& nvhost_gpu::GetSessionMemory(',1)[0]
assert 'for (const auto& [other_fd, session_id] : sessions)' in submission
assert submission.index('if (native && !native_plan)') < submission.index('gpu.PushGPUEntries(bind_id, std::move(list));')
assert submission.count('gpu.PushGPUEntries(') == 1
assert submission.index('list.native_submission_lease = native_submission_lease;') < submission.index('gpu.PushGPUEntries(bind_id, std::move(list));')
assert 'push_gpu_entries(std::move(entries));' in submission

fixture=r'''
#include <cassert>
#include <cstddef>
#include <cstdint>
#include <unordered_map>
#include <unordered_set>
#include <optional>
#include <mutex>
#include <cstdio>
namespace Service::Nvidia::Devices {
using u64=std::uint64_t;
using DeviceFD=int;
enum class NvResult { Success, InvalidState };
struct FakeProcess {
    u64 id{};
    u64 GetProgramId() const {return id;}
};
struct FakeSession { FakeProcess* process{}; };
struct FakeCore {
    std::unordered_map<int,FakeSession> pool;
    const FakeSession* GetSession(int id) const {
        auto it=pool.find(id);
        return it==pool.end()?nullptr:&it->second;
    }
};
class NativeGpuProcessRegistry {
    std::unordered_map<const FakeProcess*,u64> owners;
    u64 next_generation{};
public:
    struct Ticket { const FakeProcess* process; u64 generation; };
    static NativeGpuProcessRegistry& Instance() {static NativeGpuProcessRegistry one;return one;}
    std::optional<Ticket> CaptureTicket(const FakeProcess* process) const {
        auto it=owners.find(process);
        if (it==owners.end()) return std::nullopt;
        return Ticket{process,it->second};
    }
    bool IsCurrent(Ticket ticket) const {
        auto it=owners.find(ticket.process);
        return it!=owners.end() && it->second==ticket.generation;
    }
    u64 Register(const FakeProcess* process) {
        return owners[process]=++next_generation;
    }
    void Unregister(const FakeProcess* process) {owners.erase(process);}
};
class nvhost_gpu {
public:
    explicit nvhost_gpu(FakeCore& core_):core(core_){}
    NvResult ValidateChannelOwner(DeviceFD fd,u64& program_id);
    bool UsesNativeAbi(DeviceFD fd);
    bool NativeEpochCurrent(DeviceFD fd) const;
    FakeCore& core;
    std::unordered_map<DeviceFD,int> sessions;
    mutable std::mutex native_identity_mutex;
    std::unordered_map<DeviceFD,u64> native_generations;
};
__OWNER_BODY__
}
int main() {
    using namespace Service::Nvidia::Devices;
    FakeCore core;
    FakeProcess legacy{1001},legacy2{1002}, native{2001},native2{2002};
    core.pool.emplace(10,FakeSession{&legacy});
    core.pool.emplace(11,FakeSession{&legacy2});
    core.pool.emplace(20,FakeSession{&native});
    core.pool.emplace(21,FakeSession{&native});
    core.pool.emplace(22,FakeSession{&native2});
    core.pool.emplace(30,FakeSession{nullptr});
    nvhost_gpu gpu(core);
    auto& native_registry=NativeGpuProcessRegistry::Instance();
    constexpr u64 sentinel=0xdeadbeef;
    u64 program=sentinel;
    // Missing FD must not insert ghost key or modify program identity.
    assert(gpu.ValidateChannelOwner(9,program)==NvResult::InvalidState);
    assert(gpu.sessions.empty() && program==sentinel);
    // Stale session ID and null process fail without modifying caller output.
    gpu.sessions.emplace(3,777);
    assert(gpu.ValidateChannelOwner(3,program)==NvResult::InvalidState);
    assert(program==sentinel && gpu.sessions.size()==1);
    gpu.sessions.clear();
    gpu.sessions.emplace(4,30);
    assert(gpu.ValidateChannelOwner(4,program)==NvResult::InvalidState);
    assert(program==sentinel);
    gpu.sessions.clear();
    // Two unrelated LEGACY FDs preserve historical Maxwell compatibility.
    gpu.sessions.emplace(5,10);
    gpu.sessions.emplace(6,11);
    assert(gpu.ValidateChannelOwner(5,program)==NvResult::Success && program==1001);
    assert(gpu.ValidateChannelOwner(6,program)==NvResult::Success && program==1002);
    // A native FD may never initialise a shared channel from a foreign
    // legacy session, and a legacy FD must refuse the same native channel.
    gpu.sessions.emplace(7,20);
    assert(!gpu.UsesNativeAbi(7));
    const auto generation=native_registry.Register(&native);
    assert(gpu.UsesNativeAbi(7));
    assert(gpu.native_generations.at(7)==generation);
    assert(gpu.NativeEpochCurrent(7));
    program=sentinel;
    assert(gpu.ValidateChannelOwner(7,program)==NvResult::InvalidState);
    assert(program==sentinel);
    assert(gpu.ValidateChannelOwner(5,program)==NvResult::InvalidState);
    assert(program==sentinel);
    gpu.sessions.clear();
    gpu.sessions.emplace(7,20);
    gpu.sessions.emplace(8,21);
    gpu.native_generations.emplace(8,generation);
    assert(gpu.ValidateChannelOwner(7,program)==NvResult::Success && program==2001);
    assert(gpu.ValidateChannelOwner(8,program)==NvResult::Success && program==2001);
    gpu.sessions.emplace(9,22);
    program=sentinel;
    assert(gpu.ValidateChannelOwner(7,program)==NvResult::InvalidState && program==sentinel);
    gpu.native_generations.emplace(9,native_registry.Register(&native2));
    assert(gpu.ValidateChannelOwner(9,program)==NvResult::InvalidState && program==sentinel);
    native_registry.Unregister(&native2);
    gpu.sessions.erase(9);
    gpu.native_generations.erase(9);
    // Even a stale non-owner session blocks authentic native allocation.
    gpu.sessions.emplace(9,999);
    assert(gpu.ValidateChannelOwner(7,program)==NvResult::InvalidState && program==sentinel);
    gpu.sessions.erase(9);
    assert(gpu.ValidateChannelOwner(7,program)==NvResult::Success && program==2001);
    // After native teardown a remaining pair of legacy sessions works.
    native_registry.Unregister(&native);
    program=sentinel;
    assert(gpu.UsesNativeAbi(7) && !gpu.NativeEpochCurrent(7));
    assert(gpu.ValidateChannelOwner(7,program)==NvResult::InvalidState && program==sentinel);
    const auto new_generation=native_registry.Register(&native);
    assert(new_generation!=generation && !gpu.NativeEpochCurrent(7));
    assert(gpu.ValidateChannelOwner(7,program)==NvResult::InvalidState && program==sentinel);
    gpu.native_generations[7]=new_generation;
    assert(gpu.ValidateChannelOwner(7,program)==NvResult::InvalidState && program==sentinel);
    gpu.native_generations[8]=new_generation;
    assert(gpu.ValidateChannelOwner(7,program)==NvResult::Success && program==2001);
    native_registry.Unregister(&native);
    gpu.sessions.clear();
    gpu.native_generations.clear();
    gpu.sessions.emplace(5,10);
    gpu.sessions.emplace(6,11);
    assert(gpu.ValidateChannelOwner(5,program)==NvResult::Success && program==1001);
    assert(gpu.sessions.size()==2);
    std::puts("P0_2_NATIVE_GPU_ALLOC_FD_OWNER_RECOVERY_PASS");
}
'''.replace('__OWNER_BODY__',body+'\n'+abi+'\n'+epoch)
compiler=shutil.which('clang++') or shutil.which('g++')
assert compiler
sdk=Path('/Library/Developer/CommandLineTools/SDKs/MacOSX15.4.sdk')
env=os.environ.copy()
if sdk.is_dir():env['SDKROOT']=str(sdk)
with tempfile.TemporaryDirectory(prefix='encore-gpu-alloc-owner-') as temp:
    path=Path(temp)/'real-alloc-owner.cpp'
    path.write_text(fixture)
    for opt in (0,2):
        exe=Path(temp)/f'alloc-owner-O{opt}'
        cc=[compiler,'-std=c++20',f'-O{opt}','-Wall','-Wextra',
            '-Werror','-fsanitize=undefined','-fno-sanitize-recover=all',
            str(path),'-o',str(exe)]
        compiled=subprocess.run(cc,capture_output=True,text=True,env=env,timeout=65)
        assert compiled.returncode==0,compiled.stderr[-4400:]
        ran=subprocess.run([str(exe)],capture_output=True,text=True,env=env,timeout=20)
        assert ran.returncode==0,ran.stderr[-4400:]
        assert 'P0_2_NATIVE_GPU_ALLOC_FD_OWNER_RECOVERY_PASS' in ran.stdout
        print('P0_2_NATIVE_GPU_ALLOC_FD_UBSAN_PASS',f'O{opt}',flush=True)


# Admission of a GPU FD must fail before creating events or a channel if
# every syncpoint is reserved or retained by a renderer callback.
ctor=extract_method('nvhost_gpu::nvhost_gpu(')
dtor=extract_method('nvhost_gpu::~nvhost_gpu()')
onopen=extract_method('void nvhost_gpu::OnOpen(')
module=(ROOT/'vendor/encore-active/eden/src/core/hle/service/nvdrv/nvdrv.cpp').read_text()
builder_start=module.index('    builders["/dev/nvhost-gpu"]')
builder_end=module.index('\n    };',builder_start)+len('\n    };')
builder=module[builder_start:builder_end]
open_start=module.index('    auto& builder = it->second;',module.index('DeviceFD Module::Open('))
open_end=module.index('\n    return fd;',open_start)
admit=module[open_start:open_end]
assert 'if (channel_syncpoint == 0) return;' in dtor
assert ctor.index('TryAllocateSyncpoint(false)') < ctor.index('if (channel_syncpoint == 0) return;') < ctor.index('events_interface.CreateEvent(')
assert 'system.GPU().AllocateChannel()' not in ctor
assert onopen.index('sessions[fd] = session_id;') < onopen.index('native_generations.emplace(fd, ticket->generation)') < onopen.index('system.GPU().AllocateChannel()')
assert 'if (!channel_state)' in onopen
assert 'if (!device->HasChannelSyncpoint()) return open_files.end();' in builder
assert 'if (device_it == open_files.end()) return INVALID_NVDRV_FD;' in admit
assert 'bool HasChannelSyncpoint() const noexcept { return channel_syncpoint != 0; }' in HEADER.read_text()
open_fixture=r'''
#include <cassert>
#include <cstdint>
#include <map>
#include <memory>
#include <new>
#include <stdexcept>
#include <string>
#include <functional>
#include <vector>
#include <exception>
#include <mutex>
#include <optional>
using u32=std::uint32_t;
using DeviceFD=int;
constexpr DeviceFD INVALID_NVDRV_FD=-1;
namespace Kernel { struct KEvent {}; }
namespace Eden {void RecordGpuFailure(std::exception_ptr){}}
struct SyncpointManager {
    u32 available=0; unsigned reservations=0, releases=0;
    u32 TryAllocateSyncpoint(bool) {if(!available)return 0;auto id=available;available=0;++reservations;return id;}
    void FreeSyncpoint(u32 id){assert(id!=0 && available==0);available=id;++releases;}
};
struct Process {};
namespace NvCore {using SessionId=int;struct Session {Process* process;};struct Container {SyncpointManager sync;int map{};Process proc;Session session{&proc};auto& GetSyncpointManager(){return sync;}auto& GetNvMapFile(){return map;}const Session* GetSession(SessionId){return &session;}};}
struct EventInterface {
    int fail_at=-1,calls=0,live=0;
    bool return_null=false;
    Kernel::KEvent* CreateEvent(const char*){if(++calls==fail_at){if(return_null)return nullptr;throw std::bad_alloc{};}++live;return new Kernel::KEvent;}
    void FreeEvent(Kernel::KEvent* e){assert(e && live>0);delete e;--live;}
};
struct ChannelState {};
struct FakeGPU {
    unsigned calls{},retired{},live{};bool fail{};
    std::shared_ptr<ChannelState> AllocateChannel(){++calls;if(fail)throw std::bad_alloc{};auto p=std::make_shared<ChannelState>();++live;return p;}
    void ReleaseChannel(ChannelState&){assert(live);--live;++retired;}
};
namespace Core {struct System {FakeGPU gpu;auto& GPU(){return gpu;}bool IsPoweredOn(){return true;}bool IsShuttingDown(){return false;}};}
struct nvdevice {Core::System& system;explicit nvdevice(Core::System& sys):system(sys){}virtual ~nvdevice()=default;};
namespace Devices {
struct NativeGpuChannelRegistry {
    static NativeGpuChannelRegistry& Instance(){static NativeGpuChannelRegistry r;return r;}
    void Unbind(ChannelState*){}
};
struct NativeGpuProcessRegistry {
    struct Ticket {unsigned generation;};
    static NativeGpuProcessRegistry& Instance(){static NativeGpuProcessRegistry r;return r;}
    std::optional<Ticket> CaptureTicket(Process*){return Ticket{1};}
};
struct FailMap {
    bool fail{};std::map<int,int> values;
    int& operator[](int k){if(fail)throw std::bad_alloc{};return values[k];}
    void emplace(int k,unsigned v){if(fail)throw std::bad_alloc{};values.emplace(k,v);}
    bool empty(){return values.empty();}
};
struct nvhost_gpu: nvdevice {
    EventInterface& events_interface; NvCore::Container& core; SyncpointManager& syncpoint_manager; int& nvmap;
    std::shared_ptr<ChannelState> channel_state;
    FailMap sessions,native_generations;
    std::mutex channel_mutex,native_identity_mutex;
    u32 channel_syncpoint{};
    Kernel::KEvent *sm_exception_breakpoint_int_report_event{}, *sm_exception_breakpoint_pause_report_event{}, *error_notifier_event{};
    nvhost_gpu(Core::System&,EventInterface&,NvCore::Container&);
    bool HasChannelSyncpoint() const noexcept {return channel_syncpoint != 0;}
    ~nvhost_gpu() override;
    void OnOpen(NvCore::SessionId,DeviceFD);
};
__CTOR__
__DTOR__
__ONOPEN__
}
struct Module {
    NvCore::Container container;EventInterface events_interface;Core::System system;
    std::map<DeviceFD,std::shared_ptr<Devices::nvhost_gpu>> open_files;
    using It=decltype(open_files)::iterator;
    std::map<std::string,std::function<It(DeviceFD)>> builders;
    DeviceFD next_fd=1;
    Module(){auto& system=this->system;
__BUILDER__
    }
    DeviceFD Open(){auto it=builders.find("/dev/nvhost-gpu");
    const std::string device_name="/dev/nvhost-gpu";
    NvCore::SessionId session_id=1;
    const bool is_switch2_session=false;
    std::map<DeviceFD,std::string> trace_names;
    const auto trace_open=[](DeviceFD){};
    const DeviceFD fd = next_fd++;
__ADMIT__
    return fd;
    }
};
int main(){
    {Module m;assert(m.Open()==INVALID_NVDRV_FD);assert(m.open_files.empty() && m.system.gpu.calls==0 && m.events_interface.calls==0 && m.container.sync.releases==0);
     m.container.sync.available=77;auto fd=m.Open();assert(fd>0 && m.open_files.size()==1 && m.open_files.at(fd)->sessions.values.count(fd)==1);
     assert(m.system.gpu.calls==1 && m.events_interface.live==3 && m.container.sync.reservations==1);
     assert(m.Open()==INVALID_NVDRV_FD && m.open_files.size()==1 && m.system.gpu.calls==1);
     m.open_files.erase(fd);assert(m.container.sync.available==77 && m.events_interface.live==0 && m.container.sync.releases==1 && m.system.gpu.live==0);
     fd=m.Open();assert(fd>0 && m.open_files.at(fd)->channel_syncpoint==77);m.open_files.clear();assert(m.events_interface.live==0);}
    for(bool null_failure:{false,true})for(int fail=1;fail<=3;++fail){
        Module m;m.container.sync.available=17;m.events_interface.fail_at=fail;m.events_interface.return_null=null_failure;
        bool threw=false;try{m.Open();}catch(const std::bad_alloc&){threw=true;}
        assert(threw && m.open_files.empty() && m.container.sync.available==17 && m.container.sync.releases==1 && m.events_interface.live==0 && m.system.gpu.calls==0);
        m.events_interface.fail_at=-1;assert(m.Open()>0);m.open_files.clear();assert(m.system.gpu.live==0);}
    {Module m;m.container.sync.available=13;m.system.gpu.fail=true;bool threw=false;try{m.Open();}catch(const std::bad_alloc&){threw=true;}
     assert(threw && m.open_files.empty() && m.container.sync.available==13 && m.container.sync.releases==1 && m.events_interface.live==0 && m.system.gpu.calls==1);
     m.system.gpu.fail=false;assert(m.Open()>0);m.open_files.clear();assert(m.system.gpu.live==0);}
    // Destroy the device before FD publication (e.g. map insertion OOM),
    // and inject allocation failures into both OnOpen identity maps.
    for(int fail=0;fail<3;++fail){
        Module m;m.container.sync.available=31;
        {auto d=std::make_shared<Devices::nvhost_gpu>(m.system,m.events_interface,m.container);
         assert(m.system.gpu.calls==0 && !d->channel_state);
         if(fail!=0){d->sessions.fail=fail==1;d->native_generations.fail=fail==2;
             bool threw=false;try{d->OnOpen(1,1);}catch(const std::bad_alloc&){threw=true;}
             assert(threw && m.system.gpu.calls==0 && !d->channel_state);}}
        assert(m.system.gpu.live==0 && m.events_interface.live==0 && m.container.sync.available==31);
    }
    {Module m;m.container.sync.available=32;auto fd=m.Open();auto d=m.open_files.at(fd);
     auto channel=d->channel_state;d->OnOpen(1,99);assert(d->channel_state==channel && m.system.gpu.calls==1);
     m.open_files.clear();d.reset();assert(m.system.gpu.live==0 && m.system.gpu.retired==1);}
}
'''.replace('__CTOR__',ctor).replace('__DTOR__',dtor).replace('__ONOPEN__',onopen).replace('__BUILDER__',builder).replace('__ADMIT__',admit)
with tempfile.TemporaryDirectory(prefix='encore-gpu-syncpoint-admission-') as temp:
    path=Path(temp)/'channel-open.cpp'
    path.write_text(open_fixture)
    for cc in (shutil.which('g++'),shutil.which('clang++')):
        if not cc: continue
        for opt in ('-O0','-O2'):
            exe=Path(temp)/'channel-open'
            subprocess.run([cc,'-std=c++20',opt,'-DPS5_NATIVE','-Wall','-Wextra','-Werror',
                            '-fsanitize=undefined','-fno-sanitize-recover=all',str(path),'-o',str(exe)],
                           check=True,env=env,timeout=60)
            subprocess.run([str(exe)],check=True,env=env,timeout=20)
            print('P0_GPU_CHANNEL_SYNCPOINT_ADMISSION_PASS',cc,opt,flush=True)
