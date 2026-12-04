#!/usr/bin/env python3
"""H06: execute actual GPU TIPC 22 MOVE-handle owner and OOM reply.

A returned client-session handle must preserve the correct worker lifetime.
Reuses the qualified TestBench v2/v4 method scenarios; kernel objects are simulated.
"""
from pathlib import Path
import os
import shutil
import subprocess
import tempfile

ROOT=Path(__file__).resolve().parents[2]
vendor=ROOT/"vendor"
source=(vendor/"encore-active/eden/src/core/hle/service/am/service/gpu_session.cpp").read_text()
begin="void IGpuSession::AcquireWorker("
end="void IGpuSession::GetNotificationRange("
assert source.count(begin)==source.count(end)==1
owner=begin+source.split(begin,1)[1].split(end,1)[0]
assert "ctx.AddMoveObject(" in owner
assert "IPC::ResponseBuilder rb{ctx, 2, 0, 1};" in owner

harness=r"""
#include <array>
#include <cassert>
#include <cstdint>
#include <iostream>
#include <memory>
#include <mutex>
#include <new>
#include "core/hle/service/am/service/gpu_session_protocol.h"
using u32 = std::uint32_t;
struct Result { u32 raw; bool IsSuccess() const { return raw == 0; } };
constexpr Result ResultSuccess{0};
namespace Kernel {
constexpr Result ResultInvalidCombination{1}, ResultInvalidArgument{2},
                 ResultOutOfResource{3}, ResultInvalidState{4};
struct Ref {
    unsigned refs{1};
    bool fail_open{};
    bool Open(int&) {
        if (fail_open || !refs) return false;
        ++refs;
        return true;
    }
    void Close(int&) { assert(refs); --refs; }
};
struct KReadableEvent : Ref {};
struct KClientSession : Ref {};
struct KEvent {
    KReadableEvent readable;
    KReadableEvent& GetReadableEvent() { return readable; }
};
}
struct HLERequestContext {
    explicit HLERequestContext(std::array<u32,3> p) : packet(p) {}
    std::array<u32,3> packet;
    bool fail_queue{};
    unsigned words{}, copies{}, moves{};
    u32 result{999};
    Kernel::Ref* queued{};
    const u32* CommandBuffer() const { return packet.data(); }
    void AddMoveObject(Kernel::Ref* p) {
        assert(p && p->refs && !queued);
        if (fail_queue) throw std::bad_alloc{};
        queued = p;
    }
    void AddCopyObject(Kernel::Ref* p) {
        assert(p && p->refs && !queued);
        if (fail_queue) throw std::bad_alloc{};
        queued = p;
    }
    Kernel::Ref* Take() {
        assert(result == 0 && words == 2 && moves == 1 && copies == 0 && queued);
        auto* p = queued;
        queued = nullptr;
        return p;
    }
    void Error(Result r) const {
        assert(result == r.raw && words == 2 && !copies && !moves && !queued);
    }
};
namespace IPC {
struct ResponseBuilder {
    HLERequestContext& ctx;
    ResponseBuilder(HLERequestContext& c, unsigned w, unsigned cp=0, unsigned mv=0)
        : ctx(c) { ctx.words=w; ctx.copies=cp; ctx.moves=mv; }
    void Push(u32 value) { ctx.result=value; }
};
}
struct MockSystem {
    int k{};
    bool fail_create{};
    unsigned created{};
    std::array<Kernel::KClientSession,8> pool{};
    int& Kernel() { return k; }
};
namespace Service::AM {
namespace GP=GpuSessionProtocol;
Result CreateWorkerKernelSession(MockSystem& system, HLERequestContext&,
                                 const std::shared_ptr<int>& handler,
                                 Kernel::KClientSession** out) {
    assert(handler);
    if (system.fail_create) return Kernel::ResultOutOfResource;
    *out = &system.pool.at(system.created++);
    assert((*out)->refs==1);
    return ResultSuccess;
}
struct IGpuSession {
    MockSystem system;
    int kernel{};
    std::mutex m_lock;
    unsigned m_protocol_version{2};
    Kernel::KClientSession* m_legacy_worker{};
    std::shared_ptr<int> m_worker;
    void AcquireWorker(HLERequestContext&);
};
__OWNER__
}
int main() {
    using Service::AM::IGpuSession;
    {
        IGpuSession s;
        Kernel::KClientSession legacy;
        HLERequestContext wrong_command({0x25,0,0});
        s.AcquireWorker(wrong_command);
        wrong_command.Error(Kernel::ResultInvalidCombination);
        HLERequestContext bad({0x26,1,0});
        s.AcquireWorker(bad);
        bad.Error(Kernel::ResultInvalidCombination);
        HLERequestContext req({0x26,0,0});
        s.AcquireWorker(req);
        req.Error(Kernel::ResultInvalidState);
        s.m_legacy_worker=&legacy;
        legacy.fail_open=true;
        s.AcquireWorker(req);
        req.Error(Kernel::ResultInvalidState);
        assert(legacy.refs==1);
        legacy.fail_open=false;
        req.fail_queue=true;
        s.AcquireWorker(req);
        req.Error(Kernel::ResultOutOfResource);
        assert(legacy.refs==1);
        req.fail_queue=false;
        s.AcquireWorker(req);
        auto* a=req.Take();
        s.AcquireWorker(req);
        auto* b=req.Take();
        assert(a==&legacy && a==b && legacy.refs==3);
        a->Close(s.kernel); b->Close(s.kernel);
        assert(legacy.refs==1);
        std::cout << "GPU22_V2_METHOD_PASS repeated_transfer owner_retained open_failure queue_rollback\n";
        s.m_protocol_version=4;
        s.AcquireWorker(req);
        req.Error(Kernel::ResultInvalidState);
        s.m_worker=std::make_shared<int>(1);
        s.system.fail_create=true;
        s.AcquireWorker(req);
        req.Error(Kernel::ResultOutOfResource);
        assert(s.system.created==0);
        s.system.fail_create=false;
        req.fail_queue=true;
        s.AcquireWorker(req);
        req.Error(Kernel::ResultOutOfResource);
        assert(s.system.created==1 && s.system.pool[0].refs==0);
        req.fail_queue=false;
        s.AcquireWorker(req);
        auto* c=req.Take();
        s.AcquireWorker(req);
        auto* d=req.Take();
        assert(c!=d && c->refs==1 && d->refs==1);
        c->Close(s.kernel); d->Close(s.kernel);
        assert(c->refs==0 && d->refs==0 && s.m_worker && legacy.refs==1);
        std::cout << "GPU22_V4_METHOD_PASS separate_session creation_failure queue_rollback transfer_release\n";
    }
}
""".replace("__OWNER__",owner)
compilers=list(dict.fromkeys(x for x in (shutil.which("clang++"),shutil.which("g++")) if x))
assert compilers,"C++20 compiler required"
with tempfile.TemporaryDirectory(prefix="eden-h06-acquire-worker-") as d:
    src=Path(d)/"real_owner.cpp";src.write_text(harness)
    for cc in compilers:
        for opt in ("-O0","-O2"):
            exe=Path(d)/(Path(cc).name+opt)
            argv=[cc,"-std=c++20",opt,"-Wall","-Wextra","-Werror",
                  "-fsanitize=undefined","-fno-sanitize-recover=all",
                  "-I"+str(vendor/"encore-active/eden/src"),
                  str(src),"-o",str(exe)]
            built=subprocess.run(argv,text=True,capture_output=True,timeout=55,env=os.environ.copy())
            assert built.returncode==0,built.stderr[-5500:]
            done=subprocess.run([str(exe)],text=True,capture_output=True,timeout=20)
            assert done.returncode==0,done.stderr[-5500:]
            print("H06_GPU_ACQUIRE_WORKER_MOVE_OOM_PASS",Path(cc).name,opt,
                  "protocol_v2_v4=qualified",flush=True)
