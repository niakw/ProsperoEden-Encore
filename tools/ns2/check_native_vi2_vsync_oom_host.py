#!/usr/bin/env python3
"""P1.3/P4.2: compile actual VI2 vblank registration and exercise OOM rollback."""
from pathlib import Path
import os
import shutil
import subprocess
import tempfile

ROOT=Path(__file__).resolve().parents[2]
OWNER=ROOT/'vendor/encore-active/eden/src/core/hle/service/am/service/graphics_supervisor.cpp'
source=OWNER.read_text()
begin='    void VsyncEvent(HLERequestContext& ctx) {'
end='    void ConfigureNativeDisplayEvent(HLERequestContext& ctx) {'
assert source.count(begin)==source.count(end)==1
method=source[source.index(begin):source.index(end)]
assert method.index('m_vsync_events.reserve(GraphicsSupervisorProtocol::RequestGroupCount);') < method.index('m_context.CreateEvent("NativeVi2Vsync")')
assert method.index('m_vsync->events.reserve(GraphicsSupervisorProtocol::RequestGroupCount);') < method.index('m_context.CreateEvent("NativeVi2Vsync")')
assert method.index('m_vsync->events.pop_back();') < method.index('m_context.CloseEvent(event);')
assert 'm_vsync_timer = std::move(new_timer);' in method
assert 'catch (const std::bad_alloc&)' in method

cpp=r'''
#include <array>
#include <cassert>
#include <chrono>
#include <span>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <functional>
#include <memory>
#include <mutex>
#include <new>
#include <optional>
#include <string>
#include <utility>
#include <vector>
using u32=std::uint32_t;
using s64=std::int64_t;
static int fail_new{};
void* operator new(std::size_t bytes) {
    if (fail_new && --fail_new==0) throw std::bad_alloc{};
    if (void* p=std::malloc(bytes)) return p;
    throw std::bad_alloc{};
}
void operator delete(void* p) noexcept {std::free(p);}
void operator delete(void* p,std::size_t) noexcept {std::free(p);}
namespace Kernel {
struct Result {
    u32 raw;
    bool IsError() const {return raw!=0;}
};
constexpr Result ResultOutOfResource{0xfeed};
constexpr Result ResultInvalidCombination{0xf001};
constexpr Result ResultInvalidHandle{0xf002};
constexpr Result ResultInvalidState{0xf003};

struct Kernel {};
struct KEvent {
    bool closed{};
    unsigned signals{};
    unsigned refs{1};
    bool Open(Kernel&) {if (!refs) return false; ++refs; return true;}
    void Close(Kernel&) {assert(refs); --refs;}
    KEvent& GetReadableEvent() {return *this;}
    void Signal(Kernel&) {assert(!closed);++signals;}
};
}
using Result=Kernel::Result;
constexpr Result ResultSuccess{0};
struct HLERequestContext {
    std::array<u32,8> words{47,1,0,0,0,0,0,0};
    u32 command{31};
    u32 status{0xffffffff};
    unsigned copies{},moves{};
    bool fail_move{};
    u32 GetCommand() const {return command;}
    const u32* CommandBuffer() const {return words.data();}
    u32 GetCopyHandle(int) const {return words[3];}
};
namespace GraphicsSupervisorProtocol {
constexpr std::size_t RequestGroupCount=8;
std::optional<u32> DecodeVi2NativeEventSlot(std::span<const u32> p,u32 cmd) {
    if (cmd==31 && p.size()>=3 && p[0]==47 && p[1]==1 &&
        p[2]<RequestGroupCount) return p[2];
    if (cmd==32 && p.size()>=5 && p[0]==48 &&
        p[1]==0x80000001U && p[2]==2 && p[3] &&
        p[4]<RequestGroupCount) return p[4];
    return {};
}
}
namespace IPC { constexpr std::size_t COMMAND_BUFFER_LENGTH=8; }
namespace IPC {
struct ResponseBuilder {
    HLERequestContext& ctx;
    ResponseBuilder(HLERequestContext& request, int, int=0, int=0):ctx{request} {
        ctx.copies=ctx.moves=0;
    }
    void Push(u32 result) {ctx.status=result;}
    void PushCopyObjects(HLERequestContext&, Kernel::KEvent&) {++ctx.copies;}
    void PushMoveObjects(HLERequestContext&, Kernel::KEvent& object) {
        assert(object.refs>=2);
        if(ctx.fail_move) throw std::bad_alloc{};
        ++ctx.moves;
    }
};
}
namespace Core::Timing {
struct EventType {
    std::function<std::optional<std::chrono::nanoseconds>(s64,std::chrono::nanoseconds)> callback;
};
static bool fail_timer{};
template<class Callback>
std::shared_ptr<EventType> CreateEvent(const char*,Callback&& cb) {
    if (fail_timer) throw std::bad_alloc{};
    return std::make_shared<EventType>(EventType{std::forward<Callback>(cb)});
}
}
struct Timing {
    bool fail_schedule{};
    unsigned count{};
    std::shared_ptr<Core::Timing::EventType> scheduled;
    void ScheduleLoopingEvent(std::chrono::nanoseconds,std::chrono::nanoseconds,
                              const std::shared_ptr<Core::Timing::EventType>& timer) {
        if(fail_schedule) throw std::bad_alloc{};
        ++count;scheduled=timer;
    }
    void Tick() {assert(scheduled);(void)scheduled->callback(0,std::chrono::nanoseconds{0});}
};
struct System {
    Timing timing;
    Kernel::Kernel owner;
    Timing& CoreTiming(){return timing;}
    Kernel::Kernel& Kernel(){return owner;}
};
struct Context {
    std::array<Kernel::KEvent,64> pool{};
    unsigned created{},closed{};
    bool fail_create{};
    Kernel::KEvent* CreateEvent(const char*) {
        if(fail_create)return nullptr;
        assert(created<pool.size());
        return &pool[created++];
    }
    void CloseEvent(Kernel::KEvent* event) {
        assert(event && !event->closed);
        event->closed=true;
        ++closed;
    }
};
struct IVi2Session {
    struct VsyncState {
        std::mutex mutex;
        std::vector<Kernel::KEvent*> events;
    };
    System system;
    Kernel::Kernel& kernel=system.Kernel();
    Context m_context;
    bool m_move_event_reply{};
    std::shared_ptr<VsyncState> m_vsync=std::make_shared<VsyncState>();
    std::vector<Kernel::KEvent*> m_vsync_events;
    std::array<Kernel::KEvent*,GraphicsSupervisorProtocol::RequestGroupCount>
        m_native_events{};
    std::shared_ptr<Core::Timing::EventType> m_vsync_timer;
__METHOD__
};
int main() {
    {
        IVi2Session s;
        HLERequestContext request;
        fail_new=1;
        s.VsyncEvent(request);
        assert(request.status==Kernel::ResultOutOfResource.raw);
        assert(s.m_context.created==0 && s.m_vsync_events.empty());
        fail_new=0;
        request={};
        s.VsyncEvent(request);
        assert(request.status==0 && request.copies==1 && s.m_context.created==1);
    }
    {
        IVi2Session s;
        HLERequestContext request;
        fail_new=2;
        s.VsyncEvent(request);
        assert(request.status==Kernel::ResultOutOfResource.raw);
        assert(s.m_context.created==0 && s.m_vsync->events.empty());
        fail_new=0;
        request={};
        s.VsyncEvent(request);
        assert(request.status==0 && request.copies==1);
    }
    {
        IVi2Session s;
        HLERequestContext request;
        s.m_context.fail_create=true;
        s.VsyncEvent(request);
        assert(request.status==Kernel::ResultOutOfResource.raw);
        assert(s.m_vsync_events.empty() && s.m_context.created==0);
    }
    {
        IVi2Session s;
        HLERequestContext request;
        Core::Timing::fail_timer=true;
        s.VsyncEvent(request);
        assert(request.status==Kernel::ResultOutOfResource.raw);
        assert(s.m_context.created==s.m_context.closed);
        assert(s.m_vsync_events.empty() && s.m_vsync->events.empty());
        Core::Timing::fail_timer=false;
        request={};
        s.VsyncEvent(request);
        assert(request.status==0 && request.copies==1 && s.m_vsync_timer);
    }
    {
        IVi2Session s;
        HLERequestContext request;
        s.system.timing.fail_schedule=true;
        s.VsyncEvent(request);
        assert(request.status==Kernel::ResultOutOfResource.raw);
        assert(s.m_context.created==s.m_context.closed);
        assert(s.m_vsync_events.empty() && s.m_vsync->events.empty());
        s.system.timing.fail_schedule=false;
        request={};
        s.VsyncEvent(request);
        assert(request.status==0 && s.system.timing.count==1);
    }
    {
        IVi2Session s;
        for (unsigned i=0;i<8;++i) {
            HLERequestContext request;
            request.words[2]=i;
            s.VsyncEvent(request);
            assert(request.status==0 && request.copies==1);
        }
        assert(s.m_context.created==8 && s.system.timing.count==1);
        assert(s.m_vsync_events.size()==8 && s.m_vsync->events.size()==8);
        HLERequestContext duplicate;
        duplicate.command=32;
        duplicate.words={48,0x80000001U,2,0x4455,3,0,0,0};
        s.VsyncEvent(duplicate);
        assert(duplicate.status==0 && duplicate.copies==1);
        assert(s.m_context.created==8 && s.m_native_events[3]==s.m_vsync_events[3]);
        s.system.timing.Tick();
        for(auto* event:s.m_vsync_events) assert(event->signals==1 && !event->closed);
        HLERequestContext extra;
        extra.words[2]=8;
        s.VsyncEvent(extra);
        assert(extra.status==Kernel::ResultInvalidCombination.raw);
        assert(s.m_context.created==8 && s.m_vsync_events.size()==8);
    }
    {
        IVi2Session s;
        s.m_move_event_reply=true;
        HLERequestContext request;
        s.VsyncEvent(request);
        auto* event=s.m_native_events[0];
        assert(event && request.status==0 && request.moves==1 && request.copies==0);
        assert(event->refs==2);
        event->Close(s.kernel);
        request={}; request.fail_move=true;
        s.VsyncEvent(request);
        assert(request.status==Kernel::ResultOutOfResource.raw);
        assert(request.moves==0 && request.copies==0 && event->refs==1);
        request={};
        s.VsyncEvent(request);
        assert(request.status==0 && request.moves==1 && event->refs==2);
        event->Close(s.kernel);
        HLERequestContext duplicate;
        duplicate.command=32;
        duplicate.words={48,0x80000001U,2,0x4455,0,0,0,0};
        s.VsyncEvent(duplicate);
        assert(duplicate.status==0 && duplicate.copies==1 && duplicate.moves==0);
        assert(s.m_context.created==1 && event->refs==1);
    }
    std::puts("P1_3_VI2_VSYNC_OOM_PASS reserves timer_retry 8_slots stable_duplicate move_copy_rollback");
}
'''.replace('__METHOD__',method)
env=dict(os.environ)
sdk=Path('/Library/Developer/CommandLineTools/SDKs/MacOSX15.4.sdk')
if sdk.exists():env['SDKROOT']=str(sdk)
compilers=list(dict.fromkeys(filter(None,(shutil.which('clang++'),shutil.which('g++')))))
assert compilers
with tempfile.TemporaryDirectory(prefix='encore-vi2-vsync-') as temp:
    fixture=Path(temp)/'real-vsync.cpp';fixture.write_text(cpp)
    for compiler in compilers:
        for opt in (0,2):
            exe=Path(temp)/f'{Path(compiler).name}-{opt}'
            cmd=[compiler,'-std=c++20',f'-O{opt}','-Wall','-Wextra','-Werror',
                 '-Wno-unused-parameter','-pedantic','-fsanitize=undefined',
                 '-fno-sanitize-recover=all',str(fixture),'-o',str(exe)]
            built=subprocess.run(cmd,env=env,capture_output=True,text=True,timeout=45)
            assert built.returncode==0,(compiler,built.stderr[-3500:])
            result=subprocess.run([str(exe)],env=env,capture_output=True,text=True,timeout=15)
            assert result.returncode==0,(compiler,result.stderr[-3000:])
            print(Path(compiler).name,'O'+str(opt),result.stdout.strip(),flush=True)
