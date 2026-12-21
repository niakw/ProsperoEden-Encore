#!/usr/bin/env python3
"""P2.7: test real GPU worker destructor drain for every live GPU resource.

The drain is required for ordinary 211 mappings, 111 NVMap handles and
214 dense backing; it is not itself proof of GPU driver completion on PS5.
"""
from pathlib import Path
import os
import shutil
import subprocess
import tempfile

ROOT=Path(__file__).resolve().parents[2]
OWNER=ROOT/'vendor/encore-active/eden/src/core/hle/service/am/service/gpu_worker.cpp'
source=OWNER.read_text()
method=source.split('IGpuWorker::~IGpuWorker() {',1)[1].split(
    'Result IGpuWorker::HandleSyncRequest(',1)[0]
start='    if (system.IsPoweredOn() && !system.IsShuttingDown() &&'
end='    // A failed native 215/216'
assert method.count(start)==method.count(end)==1
policy=method[method.index(start):method.index(end)]
assert 'catch (...)' in policy and 'm_quarantined_nv_session = true;' in policy
assert 'm_dense_regions.empty()' in policy
assert 'm_mappings.Mappings().empty()' in policy
assert 'm_memory.empty()' in policy
assert 'system.GPU().WaitForIdle();' in policy
assert 'if (!system.GPU().TryRetireNativeMappings())' in policy
identity=method.split('// Identity maps are deliberately outside MappingLedger.',1)[1].split('// The sparse reservations are gone:',1)[0]
assert identity.index('const std::scoped_lock lock{m_shared->mutex};') < identity.index('identity_gpu_mappings.begin()') < identity.index('identity_gpu_mappings.erase(identity)')
poison=method.split('// A failed native 215/216',1)[1].split('// 211 overlays',1)[0]
assert poison.index('const std::scoped_lock lock{m_shared->mutex};') < poison.index('address_spaces.OwnedIds()')
assert method.index('WaitForIdle();') < method.index('as->ReleaseNativeSparse4K(')
assert method.index('WaitForIdle();') < method.index('as->UnmapNative4K(')
assert method.index('WaitForIdle();') < method.index('nvmap.FreeHandleIfUnpinned(id)')
# The actual worker destructor must let the final shared GPU AS / process
# registry owner release its resources before closing the worker's last
# KProcess reference. Member destruction after ~IGpuWorker's body is too late.
destructor = source.split('IGpuWorker::~IGpuWorker() {',1)[1].split(
    '\nResult IGpuWorker::BackGpuOnlyRegion(',1)[0]
assert destructor.index('m_shared.reset();') < destructor.index('m_process->Close(kernel);')
assert destructor.index('nvmap.FreeHandleIfUnpinned(id)') < destructor.index('m_shared.reset();')
cpp=r'''
#include <cassert>
#include <map>
#include <vector>
#include <stdexcept>
#include <exception>
namespace Eden { void RecordGpuFailure(std::exception_ptr) {} }
struct Graphics {
    unsigned waits{};
    bool fail{}, busy{};
    void WaitForIdle() {++waits; if (fail) throw std::runtime_error("GPU drain failure");}
    bool TryRetireNativeMappings() {WaitForIdle();return !busy;}
};
struct System {
    Graphics graphics;
    bool powered_on{true};
    bool shutting_down{};
    Graphics& GPU() {return graphics;}
    bool IsPoweredOn() const {return powered_on;}
    bool IsShuttingDown() const {return shutting_down;}
};
struct Ledger {
    std::map<unsigned,unsigned> mappings;
    const auto& Mappings() const {return mappings;}
};
struct Worker {
    System system;
    std::map<unsigned,unsigned> m_dense_regions;
    Ledger m_mappings;
    Ledger m_sparse_overlays;
    bool m_quarantined_nv_session{};
    std::vector<unsigned> m_memory;
    void Destroy() {
__POLICY__
    }
};
int main() {
    for (unsigned powered=0;powered<2;++powered)
    for (unsigned stopping=0;stopping<2;++stopping)
    for (unsigned dense=0;dense<2;++dense)
    for (unsigned mapped=0;mapped<2;++mapped)
    for (unsigned memory=0;memory<2;++memory)
    for (unsigned overlay=0;overlay<2;++overlay)
    for (unsigned fail=0;fail<2;++fail)
    for (unsigned busy=0;busy<2;++busy) {
        Worker worker;
        worker.system.graphics.fail=fail!=0;
        worker.system.graphics.busy=busy!=0;
        worker.system.powered_on=powered != 0;
        worker.system.shutting_down=stopping != 0;
        if(dense)worker.m_dense_regions.emplace(2,1);
        if(mapped)worker.m_mappings.mappings.emplace(3,1);
        if(memory)worker.m_memory.push_back(4);
        if(overlay)worker.m_sparse_overlays.mappings.emplace(5,1);
        worker.Destroy();
        const bool should_drain=powered && !stopping && (dense||mapped||memory||overlay);
        assert(worker.system.graphics.waits==(should_drain ? 1U:0U));
        assert(worker.m_quarantined_nv_session==(should_drain && (fail||busy)));
    }
}
'''.replace('__POLICY__',policy)
env=dict(os.environ)
sdk=Path('/Library/Developer/CommandLineTools/SDKs/MacOSX15.4.sdk')
if sdk.exists():env['SDKROOT']=str(sdk)
compilers=list(dict.fromkeys(filter(None,(shutil.which('clang++'),shutil.which('g++')))))
assert compilers
with tempfile.TemporaryDirectory(prefix='encore-worker-drain-') as temp:
    fixture=Path(temp)/'actual-destructor.cpp';fixture.write_text(cpp)
    for compiler in compilers:
        for opt in (0,2):
            exe=Path(temp)/f'{Path(compiler).name}-{opt}'
            cmd=[compiler,'-DPS5_NATIVE=1','-std=c++20',f'-O{opt}','-Wall','-Wextra','-Werror',
                 '-pedantic','-fsanitize=undefined','-fno-sanitize-recover=all',
                 str(fixture),'-o',str(exe)]
            built=subprocess.run(cmd,env=env,capture_output=True,text=True,timeout=45)
            assert built.returncode==0,(compiler,built.stderr[-2500:])
            test=subprocess.run([str(exe)],env=env,capture_output=True,text=True,timeout=20)
            assert test.returncode==0,(compiler,test.stderr[-2000:])
            print('P2_7_GPU_WORKER_DRAIN_ALL_OWNERS_PASS',Path(compiler).name,
                  f'O{opt}', 'cases=256','powered_shutdown_guard=1','failed_or_busy_drain_quarantine=1','NS1=untouched',flush=True)


# The native build must pair this maintained implementation with the one header
# that declares its retirement ABI. This source-level ownership check prevents
# the exact PS5 compiler failure where cached Eden's older nvmap.h hid
# native_retired / FreeHandleIfUnpinned.
nvmap_header=ROOT/'vendor/encore-active/eden/src/core/hle/service/nvdrv/core/nvmap.h'
header_text=nvmap_header.read_text()
for token in ('bool native_retired{};', 'FreeHandleIfUnpinned(Handle::Id handle);',
              'FreeHandleImpl(Handle::Id handle, bool internal_session,'):
    assert token in header_text, token
cmake=(ROOT/'headless/CMakeLists.txt').read_text()
assert 'set(EDEN_NATIVE_NVMAP_HEADER' in cmake
assert 'vendor/encore-active/eden/src/core/hle/service/nvdrv/core/nvmap.h' in cmake
assert 'target_include_directories(core BEFORE PUBLIC "${EDEN_NATIVE_NVMAP_INCLUDE}")' in cmake
frozen_nvmap=(ROOT/'vendor/sources/eden/src/core/hle/service/nvdrv/core/nvmap.h').read_text()
assert 'native_retired' not in frozen_nvmap

# Compile the exact maintained NvMap final-free methods. Only the device
# mapping backend is simulated; the exclusive ownership check, mutex,
# destructive count, native retirement and weak lifetime are production C++.
nvmap_source=(ROOT/'vendor/encore-active/eden/src/core/hle/service/nvdrv/core/nvmap.cpp').read_text()
start='std::optional<NvMap::FreeInfo> NvMap::FreeHandle('
end='std::vector<std::shared_ptr<NvMap::Handle>> NvMap::UnmapAllHandles('
stop=nvmap_source.index(end)
assert nvmap_source[stop-1]=='\n'
actual=nvmap_source[nvmap_source.index(start):stop]
assert 'if (handle_description->native_retired) return 0;' in nvmap_source
# Run the actual maintained Duplicate method in this same native C++ fixture:
# a stale external shared_ptr must never revive a fully retired handle.
duplicate_begin='NvResult NvMap::Handle::Duplicate(bool internal_session) {'
duplicate_end='\nNvMap::NvMap('
assert nvmap_source.count(duplicate_begin)==1
actual_duplicate=nvmap_source[nvmap_source.index(duplicate_begin):
                              nvmap_source.index(duplicate_end,nvmap_source.index(duplicate_begin))]
assert '(dupes <= 0 && internal_dupes <= 0 && pins <= 0)' in actual_duplicate
exclusive=r"""
#include <cassert>
#include <cstdint>
#include <memory>
#include <mutex>
#include <optional>
#include <unordered_map>
#include <stdexcept>
#define LOG_WARNING(...) ((void)0)
#define LOG_DEBUG(...) ((void)0)
enum class NvResult { Success, BadValue };
struct NvMap {
    struct Handle {
        using Id=unsigned;
        Id id{};
        std::mutex mutex;
        int dupes{1}, internal_dupes{}, pins{};
        bool native_retired{}, device_locked{}, allocated{true};
        std::uint64_t d_address{0x1000}, address{0x2000}, size{0x1000};
        struct { struct { bool Value() const {return false;} } map_uncached; } flags;
        NvResult Duplicate(bool internal_session);
    };
    struct FreeInfo {std::uint64_t address,size; bool was_uncached,was_device_locked,can_unlock;};
    std::unordered_map<unsigned,std::shared_ptr<Handle>> handles;
    std::mutex unmap_queue_lock;
    unsigned unmapped{};
    bool fail_unmap{};
    std::shared_ptr<Handle> GetHandle(unsigned id) {
        auto it=handles.find(id);return it==handles.end()?nullptr:it->second;
    }
    void UnmapHandle(Handle& h) {
        if(fail_unmap)throw std::bad_alloc{};
        ++unmapped; h.d_address=0;
    }
    bool TryRemoveHandle(const Handle& h){
        if(h.dupes || h.internal_dupes || h.pins)return false;
        handles.erase(h.id);return true;
    }
    void Add(unsigned id){
        auto h=std::make_shared<Handle>();h->id=id;handles.emplace(id,std::move(h));
    }
    std::optional<FreeInfo> FreeHandle(Handle::Id handle,bool internal_session);
    std::optional<FreeInfo> FreeHandleIfUnpinned(Handle::Id handle);
    std::optional<FreeInfo> FreeHandleImpl(Handle::Id handle,bool internal_session,bool exclusive_native);
};
__DUPLICATE__
__ACTUAL__
int main(){
    NvMap n;
    for(unsigned i=1;i<=3;++i){
        n.Add(i); auto h=n.GetHandle(i);
        if(i==1)h->pins=1;
        if(i==2)h->dupes=2;
        if(i==3)h->internal_dupes=1;
        assert(!n.FreeHandleIfUnpinned(i));
        assert(!h->native_retired&&h->d_address&&n.unmapped==0&&n.GetHandle(i));
    }
    n.Add(4);
    auto f=n.FreeHandleIfUnpinned(4);
    assert(f&&f->can_unlock&&!f->was_device_locked&&n.unmapped==1&&!n.GetHandle(4));
    assert(!n.FreeHandleIfUnpinned(4));
    n.Add(5);auto stale=n.GetHandle(5);stale->device_locked=true;
    f=n.FreeHandleIfUnpinned(5);
    assert(f&&!f->can_unlock&&f->was_device_locked&&stale->native_retired&&stale->dupes==0&&n.unmapped==2);
    n.Add(6);n.GetHandle(6)->pins=1;
    f=n.FreeHandle(6,false);
    assert(f&&!f->can_unlock&&n.unmapped==2&&n.GetHandle(6)->pins==1);
    // The guest ref is gone, but the live GPU pin keeps the handle resident.
    // Model the later pin retirement explicitly, without forcing a guest free.
    assert(n.GetHandle(6)->dupes==0);
    n.Add(7);n.fail_unmap=true;auto bad=n.GetHandle(7);
    try{n.FreeHandleIfUnpinned(7);assert(false);}catch(const std::bad_alloc&){}
    assert(bad->native_retired&&bad->dupes==0&&bad->d_address&&n.GetHandle(7));
    assert(!n.FreeHandleIfUnpinned(7));
    // The global table may erase the last reference while a caller still
    // owns a shared_ptr. Duplicate must refuse to resurrect that orphan.
    n.Add(8);auto orphan=n.GetHandle(8);n.handles.erase(8);
    orphan->dupes=0;orphan->pins=0;orphan->internal_dupes=0;
    assert(orphan->Duplicate(true)==NvResult::BadValue);
    assert(orphan->internal_dupes==0);
    // A real remaining pin is a live owner, even after the guest FD closes.
    n.Add(9);auto pinned=n.GetHandle(9);pinned->dupes=0;pinned->pins=1;
    assert(pinned->Duplicate(true)==NvResult::Success);
    assert(pinned->internal_dupes==1);
    // Exclusive native retirement and unallocated handles are never revived.
    n.Add(10);auto retired=n.GetHandle(10);retired->native_retired=true;
    assert(retired->Duplicate(true)==NvResult::BadValue);
    n.Add(11);auto empty=n.GetHandle(11);empty->allocated=false;
    assert(empty->Duplicate(true)==NvResult::BadValue);
}
""".replace('__ACTUAL__',actual).replace('__DUPLICATE__',actual_duplicate)
with tempfile.TemporaryDirectory(prefix='encore-exclusive-nvmap-free-') as temp:
    fixture=Path(temp)/'actual-nvmap-free.cpp';fixture.write_text(exclusive)
    for compiler in compilers:
        for opt in (0,2):
            exe=Path(temp)/f'{Path(compiler).name}-{opt}'
            cmd=[compiler,'-std=c++20',f'-O{opt}','-Wall','-Wextra','-Werror',
                 '-pedantic','-fsanitize=undefined','-fno-sanitize-recover=all',
                 str(fixture),'-o',str(exe)]
            built=subprocess.run(cmd,env=env,capture_output=True,text=True,timeout=45)
            assert built.returncode==0,(compiler,built.stderr[-2500:])
            test=subprocess.run([str(exe)],env=env,capture_output=True,text=True,timeout=20)
            assert test.returncode==0,(compiler,test.stderr[-2000:])
            print('NS2_EXCLUSIVE_NVMAP_FINAL_FREE_PASS',Path(compiler).name,
                  f'O{opt}','external_pins=refused','dupes=refused','stale=retired',
                  'legacy=unchanged','destructive_failure=no_retry',flush=True)

# The selected Vulkan owner must retire outside the draw/dispatch lease.
# Execute the actual method with a minimal queue, scheduler and backend.
gpu=(ROOT/'vendor/encore-active/eden/src/video_core/gpu_vulkan.cpp').read_text()
begin='    bool TryRetireNativeMappings() {'
finish='\n#endif'
assert gpu.count(begin)==1
retire=begin+gpu.split(begin,1)[1].split(finish,1)[0]
gsv=(ROOT/'vendor/encore-active/eden/src/core/hle/service/am/service/graphics_supervisor.cpp').read_text()
unmap=gsv.split('void IGraphicsSupervisor::UnmapVideoGpuImage(',1)[1].split('\nvoid IGraphicsSupervisor::',1)[0]
assert 'retired = system.GPU().TryRetireNativeMappings();' in unmap
assert unmap.index('retired = system.GPU().TryRetireNativeMappings();') < unmap.index('const std::scoped_lock lock{m_native_memory_mutex};')
assert 'if (!retired || !system.IsPoweredOn() || system.IsShuttingDown())' in unmap
assert unmap.index('result = Kernel::ResultBusy;') < unmap.index('UnmapNative4K(')
fixture_code=r"""
#include <atomic>
#include <cassert>
#include <functional>
#include <memory>
#include <stdexcept>
namespace VideoCommon::GPUThread {
    bool worker=false;
    bool IsWorkerThread(){return worker;}
}
struct Scheduler {
    bool pending{};
    bool HasPendingNativeChannels() const {return pending;}
};
struct Rasterizer {
    unsigned drained{};
    bool fail{};
    void ReleaseFences(bool force) {
        assert(force && VideoCommon::GPUThread::worker);
        if(fail)throw std::runtime_error("backend failure");
        ++drained;
    }
};
struct Renderer {
    Rasterizer raster;
    Rasterizer* ReadRasterizer(){return &raster;}
};
struct Worker {
    bool abandon{};
    unsigned boundaries{};
    void RetireChannelAtBoundary(std::function<void()> action,bool) {
        ++boundaries;
        if(abandon)return;
        VideoCommon::GPUThread::worker=true;
        try {action();}
        catch(...) {VideoCommon::GPUThread::worker=false;throw;}
        VideoCommon::GPUThread::worker=false;
    }
};
struct Impl {
    std::atomic_bool shutting_down{};
    Worker gpu_thread;
    Scheduler scheduler;
    std::unique_ptr<Renderer> renderer=std::make_unique<Renderer>();
    bool is_async{true};
__RETIRE__
};
int main(){
    Impl impl;
    auto& raster=impl.renderer->raster;
    impl.scheduler.pending=true;
    assert(!impl.TryRetireNativeMappings() && raster.drained==0);
    impl.scheduler.pending=false;
    assert(impl.TryRetireNativeMappings() && raster.drained==1);
    impl.gpu_thread.abandon=true;
    assert(!impl.TryRetireNativeMappings() && raster.drained==1);
    impl.gpu_thread.abandon=false;
    raster.fail=true;
    try{(void)impl.TryRetireNativeMappings();assert(false);}
    catch(const std::runtime_error&){}
    assert(raster.drained==1);
    raster.fail=false;
    const auto count=impl.gpu_thread.boundaries;
    impl.shutting_down=true;
    assert(!impl.TryRetireNativeMappings() && impl.gpu_thread.boundaries==count);
    impl.shutting_down=false;
    VideoCommon::GPUThread::worker=true;
    assert(!impl.TryRetireNativeMappings() && impl.gpu_thread.boundaries==count);
    VideoCommon::GPUThread::worker=false;
}
""".replace('__RETIRE__',retire)
with tempfile.TemporaryDirectory(prefix='encore-gsv-retirement-') as temp:
    fixture=Path(temp)/'retirement.cpp';fixture.write_text(fixture_code)
    for compiler in compilers:
        for opt in (0,2):
            exe=Path(temp)/f'{Path(compiler).name}-{opt}'
            cmd=[compiler,'-std=c++20',f'-O{opt}','-Wall','-Wextra','-Werror',
                 '-pedantic','-fsanitize=undefined','-fno-sanitize-recover=all',
                 str(fixture),'-o',str(exe)]
            built=subprocess.run(cmd,env=env,capture_output=True,text=True,timeout=45)
            assert built.returncode==0,(compiler,built.stderr[-2500:])
            test=subprocess.run([str(exe)],env=env,capture_output=True,text=True,timeout=20)
            assert test.returncode==0,(compiler,test.stderr[-2000:])
            print('NS2_GSV_STRICT_RETIREMENT_PASS',Path(compiler).name,f'O{opt}',
                  'parked=refused','abandoned=refused','worker=refused','shutdown=refused','backend_failure=propagated',flush=True)
