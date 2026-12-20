#!/usr/bin/env python3
"""P2.7 real VI2 release polling creation before publication of a queued frame.

Runs real extracted owner code on Clang/GCC under OOM injection. A successful
host fixture does not prove that a PS5 driver returned any guest framebuffer.
"""
from pathlib import Path
import os
import shutil
import subprocess
import tempfile

ROOT=Path(__file__).resolve().parents[2]
OWNER=ROOT/'vendor/encore-active/eden/src/core/hle/service/am/service/graphics_supervisor.cpp'
source=OWNER.read_text()
present=source.split('    void Present(HLERequestContext& ctx) {',1)[1].split(
    '    void Cancel(HLERequestContext& ctx) {',1)[0]
start='                                if(result.IsSuccess() && !m_poll){'
stop='                                // Both host allocations must finish before the GraphicBuffer'
assert present.count(start)==present.count(stop)==1
arm=present[present.index(start):present.index(stop)]
assert arm.count('Core::Timing::CreateEvent(')==1
assert arm.count('ScheduleLoopingEvent(')==1
assert 'catch (const std::bad_alloc&)' in arm
assert arm.index('ScheduleLoopingEvent(')<arm.index('m_poll=std::move(timer);')
assert present.index(start)<present.index('native=std::make_shared<android::NvGraphicBuffer>();')<present.index('storage->emplace(nv.GetNvMapFile(),native)')<present.index('c->producer->QueueBuffer(')
assert present.count('c->producer->QueueBuffer(')==1
# Successful QueueBuffer is the only ownership transition permitted to
# publish the frame as a future GPU-fence dependency. A failed attach or
# queue cannot introduce a wait on an image that was never submitted.
assert present.count('c->previous_present_fence_id = fence;')==1
assert (present.index('if(c->producer->QueueBuffer(idx,input,&output)==') <
        present.index('c->available&=~(u64{1}<<slot);result=ResultSuccess;') <
        present.index('c->previous_present_fence_id = fence;') <
        present.index('c->producer->CancelBuffer(idx,input.fence);'))
assert 'fence == ~u32{0} ? 0 : p[24];' in present

assert present.count('if(!m_poll)')==0
assert 'std::try_to_lock' in arm and 'guard.owns_lock()' in arm
assert 'self->Release(true);' in arm
assert 'self->LockService()' not in arm

# The same nonblocking release contract must apply on TIPC threads. Unlike
# the timing poll, these callers hold IVi2Session::lock_service; a blocking
# DetachNextBuffer waits for core allocation while that lock is held and can
# prevent the 1 ms CoreTiming release pump from retiring earlier guest frames.
vi2=source.split('class IVi2Session final :',1)[1]
release=vi2.split('    void Release(bool nonblocking) {',1)[1].split(
    '    void Present(HLERequestContext& ctx) {',1)[0]
assert 'DetachNextBuffer(&buffer,&release_fence,nonblocking)' in release
assert vi2.count('    void Release(bool nonblocking) {')==1
assert '                Release(true);\n                result=Kernel::ResultBusy;' in vi2
assert '    void Availability(HLERequestContext& ctx) {\n        Release(true);' in vi2
assert '        if(p[0]==0xf5&&p[1]==24){\n            Release(true);' in vi2
assert vi2.count('self->Release(true);')==1
producer=(ROOT/'vendor/encore-active/eden/src/core/hle/service/nvnflinger/buffer_queue_producer.cpp').read_text()
detach=producer.split('Status BufferQueueProducer::DetachNextBuffer(',1)[1].split(
    'Status BufferQueueProducer::AttachBuffer(',1)[0]
assert 'if (nonblocking) {' in detach
assert 'if (!lock.try_lock() || core->is_allocating) {' in detach
assert 'return Status::WouldBlock;' in detach
assert detach.index('if (nonblocking) {')<detach.index('core->WaitWhileAllocatingLocked();')
assert 'if (fence_count > fence.fences.size()) break;' in release
assert 'if (!done) break;' in release
assert release.index('if (!done) break;')<release.index('IncrementNativeDisplayRelease(')
teardown=source.split('~IVi2Session() override {',1)[1].split(
    'Result HandleSyncRequest(',1)[0]
assert teardown.count('Core::Timing::UnscheduleEventType::NoWait')==2
assert teardown.index('CancelPresentFenceWait();')<teardown.index('m_context.CloseEvent(m_present_wait_event)')
assert teardown.index('m_vsync->events.clear();')<teardown.index('m_context.CloseEvent(event);')

timing=(ROOT/'vendor/encore-active/eden/src/core/core_timing.cpp').read_text()
scope_start='struct AdvancingClockScope {'
scope_end='thread_local const AdvancingClockScope* AdvancingClockScope::current = nullptr;'
assert timing.count(scope_start)==timing.count(scope_end)==1
scope=timing[timing.index(scope_start):timing.index(scope_end)+len(scope_end)]
firing_start='struct FiringOneShotScope {'
assert timing.count(firing_start)==1
firing=timing[timing.index(firing_start):timing.index('};',timing.index(firing_start))+2]
assert 'firing_one_shot = event_type_;' in firing
assert 'firing_one_shot = previous;' in firing
assert 'thread_local const EventType* firing_one_shot{};' in timing
unschedule=timing.split('void CoreTiming::UnscheduleEvent(',1)[1].split(
    '\nstatic u64 GetNextTickCount(',1)[0]
unschedule='void CoreTiming::UnscheduleEvent('+unschedule
advance='std::optional<s64> CoreTiming::Advance() {'+timing.split(
    'std::optional<s64> CoreTiming::Advance() {',1)[1].split('void CoreTiming::Reset()',1)[0]
assert 'const AdvancingClockScope advancing{this};' in advance
assert advance.count('const FiringOneShotScope firing{event_type.get()};')==1
assert (advance.index('const FiringOneShotScope firing{event_type.get()};') <
        advance.index('event_type->callback('))

cpp=r'''
#include <algorithm>
#include <cassert>
#include <chrono>
#include <cstdint>
#include <functional>
#include <memory>
#include <mutex>
#include <new>
#include <optional>
#include <utility>
#include <thread>
#include <future>
#include <list>
#include <vector>
using s64=std::int64_t;
using u64=std::uint64_t;
struct Result {
    int raw{};
    [[nodiscard]] bool IsSuccess() const {return raw==0;}
};
constexpr Result ResultSuccess{0};
namespace Kernel {constexpr Result ResultOutOfResource{42};}
namespace Core::Timing {
struct EventType {
    std::function<std::optional<std::chrono::nanoseconds>(s64,std::chrono::nanoseconds)> callback;
};
static bool fail_timer{};
template<class Fn>
std::shared_ptr<EventType> CreateEvent(const char*,Fn&& fn) {
    if(fail_timer)throw std::bad_alloc{};
    return std::make_shared<EventType>(EventType{std::forward<Fn>(fn)});
}
}
struct Clock {
    bool fail_schedule{};
    unsigned count{};
    std::shared_ptr<Core::Timing::EventType> scheduled;
    void ScheduleLoopingEvent(std::chrono::nanoseconds,std::chrono::nanoseconds,
                              const std::shared_ptr<Core::Timing::EventType>& poll) {
        if(fail_schedule)throw std::bad_alloc{};
        ++count;scheduled=poll;
    }
    void Tick(){assert(scheduled);(void)scheduled->callback(0,std::chrono::nanoseconds{});}
};
struct System {
    Clock clock;
    Clock& CoreTiming(){return clock;}
};
struct IVi2Session:std::enable_shared_from_this<IVi2Session> {
    System system;
    std::shared_ptr<Core::Timing::EventType> m_poll;
    std::mutex lock_service;
    unsigned published{},released{};
    void Release(bool nonblocking = false) {assert(nonblocking); ++released;}
    Result QueueOne() {
        Result result=ResultSuccess;
__ARM__
        if (result.IsSuccess()) {
            // Actual QueueBuffer is below this point in the source owner.
            assert(m_poll && system.clock.scheduled==m_poll);
            ++published;
        }
        return result;
    }
};
namespace TimingRegression {
enum class UnscheduleEventType {Wait,NoWait};
struct EventType {
    unsigned sequence_number{};
    std::function<std::optional<std::chrono::nanoseconds>(s64,std::chrono::nanoseconds)> callback;
};
thread_local const EventType* firing_one_shot{};
__FIRING_SCOPE__
struct Event {s64 time;u64 fifo_order;std::weak_ptr<EventType> type;s64 reschedule_time;int handle;};
struct Heap {
    using handle_type=int;
    std::list<Event> items;
    auto begin(){return items.begin();}
    auto end(){return items.end();}
    void erase(int h){items.remove_if([h](const Event& e){return e.handle==h;});}
    bool empty() const {return items.empty();}
    const Event& top() const {
        return *std::min_element(items.begin(),items.end(),[](const Event& a,const Event& b){
            return a.time<b.time || (a.time==b.time && a.fifo_order<b.fifo_order);
        });
    }
    void pop(){erase(top().handle);}
    void update(int h,Event e){for(auto& x:items)if(x.handle==h){x=e;return;}assert(false);}
};
class CoreTiming {
public:
    using heap_t=Heap;
    Heap event_queue;
    std::mutex basic_lock,advance_lock;
    s64 global_timer{},pause_end_time{},now{10};
    u64 event_fifo_id{};
    std::chrono::nanoseconds GetGlobalTimeNs() const {return std::chrono::nanoseconds{now};}
    std::optional<s64> Advance();
    void UnscheduleEvent(const std::shared_ptr<EventType>&,UnscheduleEventType);
};
__SCOPE__
__UNSCHEDULE__
__ADVANCE__
void TestExpired() {
    CoreTiming clock;
    unsigned called=0;
    auto live=std::make_shared<EventType>();
    auto* live_ptr=live.get();
    assert(firing_one_shot==nullptr);
    live->callback=[&](s64,std::chrono::nanoseconds)->std::optional<std::chrono::nanoseconds>{
        assert(firing_one_shot==live_ptr);
        ++called;return std::nullopt;
    };
    auto gone=std::make_shared<EventType>();
    clock.event_queue.items={{1,1,gone,0,1},{2,2,gone,20,2},{3,3,live,0,3},{20,4,live,0,4}};
    gone.reset();
    assert(clock.Advance()==20 && called==1 && clock.event_queue.items.size()==1);
    assert(firing_one_shot==nullptr);
    clock.now=20;
    assert(!clock.Advance() && called==2);
    assert(firing_one_shot==nullptr);
}
void Test() {
    CoreTiming clock,other;
    auto event=std::make_shared<EventType>();
    auto unrelated=std::make_shared<EventType>();
    clock.event_queue.items={{1,1,event,0,1},{2,2,unrelated,0,2},{3,3,event,0,3}};
    {
        std::scoped_lock held{clock.advance_lock};
        const AdvancingClockScope active{&clock};
        {
            const AdvancingClockScope nested{&other};
            assert(AdvancingClockScope::Contains(&clock));
            assert(AdvancingClockScope::Contains(&other));
        }
        assert(!AdvancingClockScope::Contains(&other));
        clock.UnscheduleEvent(event,UnscheduleEventType::Wait);
        assert(clock.event_queue.items.size()==1 && event->sequence_number==1);
    }
    assert(!AdvancingClockScope::Contains(&clock));
    // A caller on another thread must still join the active clock. The
    // real cancellation body removes the entries before waiting.
    std::promise<void> started,finished;
    auto done=finished.get_future();
    std::unique_lock held{clock.advance_lock};
    std::thread waiter([&]{
        started.set_value();
        clock.UnscheduleEvent(unrelated,UnscheduleEventType::Wait);
        finished.set_value();
    });
    started.get_future().wait();
    assert(done.wait_for(std::chrono::milliseconds{20})==std::future_status::timeout);
    held.unlock();
    waiter.join();
    assert(done.wait_for(std::chrono::milliseconds{0})==std::future_status::ready);
    assert(clock.event_queue.items.empty() && unrelated->sequence_number==1);
    {
        std::scoped_lock locked{clock.advance_lock};
        clock.UnscheduleEvent(event,UnscheduleEventType::NoWait);
        assert(event->sequence_number==2);
    }
}
}
int main() {
    TimingRegression::Test();
    TimingRegression::TestExpired();
    {
        auto session=std::make_shared<IVi2Session>();
        Core::Timing::fail_timer=true;
        assert(session->QueueOne().raw==42);
        assert(session->published==0 && !session->m_poll);
        Core::Timing::fail_timer=false;
        assert(session->QueueOne().raw==0);
        assert(session->published==1 && session->system.clock.count==1);
        // The real callback must return when a separate service thread
        // owns the mutex. Joining before unlocking detects the old cycle.
        {
            std::unique_lock held{session->lock_service};
            std::thread clock([&]{session->system.clock.Tick();});
            clock.join();
            assert(session->released==0);
        }
        session->system.clock.Tick();
        assert(session->released==1);
        assert(session->QueueOne().raw==0);
        assert(session->published==2 && session->system.clock.count==1);
    }
    {
        auto session=std::make_shared<IVi2Session>();
        session->system.clock.fail_schedule=true;
        assert(session->QueueOne().raw==42);
        assert(session->published==0 && !session->m_poll &&
               session->system.clock.count==0);
        session->system.clock.fail_schedule=false;
        assert(session->QueueOne().raw==0);
        assert(session->published==1 && session->system.clock.count==1);
        session->system.clock.Tick();
        assert(session->released==1);
    }
}
'''.replace('__ARM__',arm).replace('__SCOPE__',scope).replace('__FIRING_SCOPE__',firing).replace('__UNSCHEDULE__',unschedule).replace('__ADVANCE__',advance)
env=dict(os.environ)
sdk=Path('/Library/Developer/CommandLineTools/SDKs/MacOSX15.4.sdk')
if sdk.exists():env['SDKROOT']=str(sdk)
compilers=list(dict.fromkeys(filter(None,(shutil.which('clang++'),shutil.which('g++')))))
assert compilers
with tempfile.TemporaryDirectory(prefix='encore-vi2-present-') as temp:
    fixture=Path(temp)/'real-present-timer.cpp';fixture.write_text(cpp)
    for compiler in compilers:
        for opt in (0,2):
            exe=Path(temp)/f'{Path(compiler).name}-{opt}'
            args=[compiler,'-std=c++20',f'-O{opt}','-Wall','-Wextra','-Werror',
                  '-pedantic','-Wno-unused-parameter','-fsanitize=undefined',
                  '-fno-sanitize-recover=all','-pthread',str(fixture),'-o',str(exe)]
            built=subprocess.run(args,env=env,capture_output=True,text=True,timeout=45)
            assert built.returncode==0,(compiler,built.stderr[-3300:])
            test=subprocess.run([str(exe)],env=env,capture_output=True,text=True,timeout=15)
            assert test.returncode==0,(compiler,test.stderr[-2100:])
            print('P2_7_VI2_PRESENT_RELEASE_TIMER_PASS',Path(compiler).name,
                  f'O{opt}', 'publication_after_timer=proved',
                  'no_phantom_queued_frame=1', 'busy_service_poll_returns=1', 'clock_self_cancel=1', 'external_wait_preserved=1', 'expired_event_progress=1',flush=True)
