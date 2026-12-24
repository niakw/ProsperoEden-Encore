#!/usr/bin/env python3
"""H04: execute real VI2 MaxResolution/Encoding owner bodies, both IPC verdicts.

This is a source-extracted, compiler-executed HOST test; it does not claim
a PS5 display, a real guest IPC transport, or a rendered NS2 frame.
"""
from pathlib import Path
import os
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / "vendor/encore-active/eden/src/core/hle/service/am/service/graphics_supervisor.cpp"
source = SOURCE.read_text()

def method(signature):
    assert source.count(signature) == 1, signature
    start = source.index(signature)
    brace = source.index("{", start)
    level = 0
    for i in range(brace, len(source)):
        if source[i] == "{":
            level += 1
        elif source[i] == "}":
            level -= 1
            if level == 0:
                return source[start:i + 1]
    raise AssertionError("Unterminated native VI2 method: " + signature)

members = {
    "W": method("    static u64 W(const u32* p,size_t i) {"),
    "Find": method("    Client* Find(u64 id) {"),
    "Validate": method("    Result ValidateDisplayStatus(HLERequestContext& ctx, u32 command) const {"),
    "Max": method("    void MaxResolution(HLERequestContext& ctx) {"),
    "Encoding": method("    void Encoding(HLERequestContext& ctx) {"),
    "Limit": method("    void Limit(HLERequestContext& ctx) {"),
    "Event": method("    void Event(HLERequestContext& ctx) {"),
    "Player": method("    static std::optional<size_t> PlayerDisplayIndex(u64 name) {"),
    "Open": method("    void Open(HLERequestContext& ctx) {"),
    "Close": method("    void Close(HLERequestContext& ctx) {"),
    "Signal": method("    void Signal(u32 bit) {"),
    "NotificationLimit": next(line for line in source.splitlines()
                              if "static constexpr u32 Vi2NotificationLimit =" in line),
}
assert source.count("{106,&IVi2Session::MaxResolution,\"GetBufferMaxResolution\"}") == 1
assert source.count("{351,&IVi2Session::Encoding,\"SetClientOutputEncoding\"}") == 1
assert 'GraphicsSupervisorProtocol::Vi2MaxResolutionMode(' in members["Max"]
assert 'W(p,4)==0x14' in members["Encoding"]
assert 'Find(W(p,2))' in members["Encoding"]
assert "IsDefaultVi2DisplayQuery(" in members["Validate"]

code = r"""
#include <algorithm>
#include <array>
#include <cassert>
#include <cstddef>
#include <cstdint>
#include <cstdio>
#include <memory>
#include <new>
#include <optional>
#include <ranges>
#include <vector>
#include "core/hle/service/am/service/graphics_supervisor_protocol.h"
// Types come from the real shared protocol header (no ABI redefinition).

struct Result {
    u32 raw;
    [[nodiscard]] constexpr bool IsSuccess() const { return raw == 0; }
    constexpr bool operator==(const Result&) const = default;
};
inline constexpr Result ResultSuccess{0};
namespace Kernel {
inline constexpr Result ResultInvalidCombination{11};
inline constexpr Result ResultNotImplemented{12};
inline constexpr Result ResultNotFound{13};
inline constexpr Result ResultInvalidState{14};
inline constexpr Result ResultOutOfResource{15};
}
struct FakeReadable {
    unsigned refs{1};
    bool Open(int&) { if (!refs) return false; ++refs; return true; }
    void Close(int&) { assert(refs); --refs; }
};
struct FakeEvent {
    FakeReadable readable{};
    bool signaled{};
    FakeReadable& GetReadableEvent() { return readable; }
    void Signal(int&) { signaled = true; }
};
struct FakeContext {
    FakeEvent event{};
    bool fail{};
    FakeEvent* CreateEvent(const char*) { return fail ? nullptr : &event; }
};
struct HLERequestContext {
    std::array<u32,16> words{};
    std::vector<u32> reply{};
    size_t response_words{}, copy_handles{}, move_handles{};
    bool fail_move{};
    u32 GetCommand() const { return words[0] - 16; }
    const u32* CommandBuffer() const { return words.data(); }
};
namespace IPC {
struct ResponseBuilder {
    HLERequestContext& ctx;
    ResponseBuilder(HLERequestContext& c, size_t words, size_t copies=0,
                    size_t moves=0): ctx{c} {
        ctx.reply.clear();
        ctx.response_words=words;
        ctx.copy_handles=copies;
        ctx.move_handles=moves;
    }
    void PushCopyObjects(HLERequestContext&, FakeReadable& object) {
        assert(ctx.copy_handles==1 && ctx.move_handles==0 && object.refs);
    }
    void PushMoveObjects(HLERequestContext&, FakeReadable& object) {
        assert(ctx.copy_handles==0 && ctx.move_handles==1 && object.refs>=2);
        if (ctx.fail_move) throw std::bad_alloc{};
    }
    template<typename T> void Push(T v) {
        if constexpr(sizeof(T) == 8) {
            ctx.reply.push_back(static_cast<u32>(v));
            ctx.reply.push_back(static_cast<u32>(u64{v} >> 32));
        } else {
            ctx.reply.push_back(static_cast<u32>(v));
        }
    }
};
}
namespace Settings {
inline bool docked = true;
inline bool IsDockedMode() { return docked; }
}
namespace Service::AM {
struct FakeVi {
    s64 width{2560}, height{1440};
    Result status{ResultSuccess};
    Result open_status{ResultSuccess}, close_status{ResultSuccess};
    unsigned opens{}, closes{};
    Result OpenDefaultDisplay(u64* id) {
        ++opens;
        if (open_status.IsSuccess()) *id=7;
        return open_status;
    }
    Result CloseDisplay(u64 id) {
        assert(id==7); ++closes; return close_status;
    }
    Result GetDisplayResolution(s64* w, s64* h, u64) const {
        if (!status.IsSuccess()) return status;
        *w=width; *h=height;
        return ResultSuccess;
    }
};
namespace VI {
enum class Policy { Compositor };
struct IManagerRootService {
    FakeVi* vi{};
    Result GetDisplayService(FakeVi** out, Policy) {
        *out=vi; return ResultSuccess;
    }
};
}
struct FakeServiceManager {
    VI::IManagerRootService root{};
    template <typename T> T* GetService(const char*, bool) { return &root; }
};
struct FakeSystem {
    FakeServiceManager manager{};
    FakeServiceManager& ServiceManager() { return manager; }
};
struct Client { u64 token; };
class IVi2Session {
public:
    static constexpr u64 Default=GraphicsSupervisorProtocol::Vi2DefaultDisplayName;
    FakeSystem system{};
    FakeVi* m_vi{};
    std::optional<u64> m_display{};
    std::optional<u32> m_display_notification{};
    u32 m_slots{}, m_refs{};
    std::array<u32,3> m_player_refs{};
    std::array<u32,3> m_player_notes{};
    std::vector<Client> m_clients{};
    int kernel{};
    FakeContext m_context{};
    FakeEvent* m_event{};
    bool m_move_event_reply{};
    std::array<u32,32> m_notes{};
    std::array<FakeEvent*,GraphicsSupervisorProtocol::RequestGroupCount> m_native_events{};
__NOTIFICATIONLIMIT__
__LIMIT__
__EVENT__
__PLAYER__
__OPEN__
__CLOSE__
__SIGNAL__

__W__
__FIND__
__VALIDATE__
__MAX__
__ENCODING__
};
}
static void SetQuery(HLERequestContext& ctx, u32 command) {
    ctx.words.fill(0);
    ctx.words[0]=command+16; ctx.words[1]=2;
    const u64 display=Service::AM::GraphicsSupervisorProtocol::Vi2DefaultDisplayName;
    ctx.words[2]=static_cast<u32>(display);
    ctx.words[3]=static_cast<u32>(display >> 32);
}
int main() {
    using namespace Service::AM;
    FakeVi real_vi{};
    IVi2Session service{};
    service.m_vi=&real_vi;
    service.m_display=7;
    service.m_clients.push_back(Client{0x1122334455667788ULL});
    HLERequestContext ctx{};

    SetQuery(ctx,106);
    Settings::docked=true;
    service.MaxResolution(ctx);
    assert(ctx.response_words==4 && ctx.reply.size()==3 &&
           ctx.reply[0]==0 && ctx.reply[1]==4 && ctx.reply[2]==0);
    Settings::docked=false;
    service.MaxResolution(ctx);
    assert(ctx.reply[0]==0 && ctx.reply[1]==2 && ctx.reply[2]==0);

    ctx.words[2]=0; // wrong display, cannot advertise a real mode
    service.MaxResolution(ctx);
    assert(ctx.reply[0]==Kernel::ResultInvalidCombination.raw &&
           ctx.reply[1]==0 && ctx.reply[2]==0);
    SetQuery(ctx,106);
    ctx.words[1]=1; // malformed count
    service.MaxResolution(ctx);
    assert(ctx.reply[0]==Kernel::ResultInvalidCombination.raw && ctx.reply[1]==0);
    SetQuery(ctx,106);
    service.m_display.reset(); // no active guest display
    service.MaxResolution(ctx);
    assert(ctx.reply[0]==Kernel::ResultInvalidState.raw && ctx.reply[1]==0);
    service.m_display=7;
    real_vi.width=0; // reject fake display resolution
    service.MaxResolution(ctx);
    assert(ctx.reply[0]==Kernel::ResultNotImplemented.raw && ctx.reply[1]==0);
    real_vi.width=2560;
    real_vi.status=Kernel::ResultNotFound;
    service.MaxResolution(ctx);
    assert(ctx.reply[0]==Kernel::ResultNotFound.raw && ctx.reply[1]==0);
    real_vi.status=ResultSuccess;

    ctx.words.fill(0);
    ctx.words[0]=0x16f; ctx.words[1]=4;
    ctx.words[2]=0x55667788; ctx.words[3]=0x11223344;
    ctx.words[4]=0x14; // the one admitted SDK output encoding
    service.Encoding(ctx);
    assert(ctx.response_words==2 && ctx.reply.size()==1 && ctx.reply[0]==0);
    ctx.words[4]=0x15;
    service.Encoding(ctx);
    assert(ctx.reply[0]==Kernel::ResultNotImplemented.raw);
    ctx.words[4]=0x14;ctx.words[2]=42; // no owned client
    service.Encoding(ctx);
    assert(ctx.reply[0]==Kernel::ResultNotFound.raw);
    ctx.words[2]=0x55667788;ctx.words[0]=0;
    service.Encoding(ctx);
    assert(ctx.reply[0]==Kernel::ResultInvalidCombination.raw);
    ctx.words[0]=0x16f;ctx.words[1]=2;
    service.Encoding(ctx);
    assert(ctx.reply[0]==Kernel::ResultInvalidCombination.raw);
    ctx.words.fill(0);
    ctx.words[0]=17; service.Limit(ctx);
    const auto notification_limit=ctx.reply.at(1);
    assert(ctx.reply[0]==0 && notification_limit==31);
    // libounce reserves zero; one display and a layer require three indices.
    assert(notification_limit>=3 && notification_limit<32);
    ctx.words[0]=19; service.Limit(ctx);
    const auto max_event_slot=ctx.reply.at(1);
    assert(ctx.reply[0]==0 && max_event_slot==7);
    for (u32 slot=0;slot<=max_event_slot;++slot) {
        const std::array<u32,3> request{47,1,slot};
        assert(GraphicsSupervisorProtocol::DecodeVi2NativeEventSlot(request,31)==slot);
    }
    const std::array<u32,3> overflow{47,1,max_event_slot+1};
    assert(!GraphicsSupervisorProtocol::DecodeVi2NativeEventSlot(overflow,31));
    ctx.words[0]=20; service.Limit(ctx);
    assert(ctx.reply[0]==Kernel::ResultInvalidCombination.raw && ctx.reply[1]==0);
    ctx.words[0]=21; service.Limit(ctx); assert(ctx.reply[0]==0 && ctx.reply[1]==7);
    ctx.words[1]=1; service.Limit(ctx);
    assert(ctx.reply[0]==Kernel::ResultInvalidCombination.raw && ctx.reply[1]==0);
    ctx.words.fill(0);
    ctx.words[0]=27; ctx.words[1]=1; ctx.words[2]=notification_limit;
    service.m_context.fail=true; service.Event(ctx);
    assert(ctx.reply[0]==Kernel::ResultOutOfResource.raw && !service.m_event);
    service.m_context.fail=false; service.Event(ctx);
    assert(ctx.reply[0]==0 && ctx.move_handles==1 && ctx.copy_handles==0);
    assert(service.m_move_event_reply && service.m_event->readable.refs==2 && !service.m_event->signaled);
    service.m_event->readable.Close(service.kernel); // response releases its reference
    ctx.fail_move=true; service.Event(ctx);
    assert(ctx.reply[0]==Kernel::ResultOutOfResource.raw &&
           ctx.move_handles==0 && ctx.copy_handles==0 && service.m_event->readable.refs==1);
    ctx.fail_move=false;
    ctx.words[1]=2; ctx.words[2]=1; ctx.words[3]=1; // legacy SDK COPY
    service.m_notes[0]=4; service.Event(ctx);
    assert(ctx.reply[0]==0 && ctx.copy_handles==1 && ctx.move_handles==0 &&
           service.m_event->readable.refs==1 && service.m_event->signaled);
    assert(!service.m_move_event_reply);
    // Real command 101/102 bodies, with the display boundary mocked.
    // The guest supplies an index, not a constant 1. Failed closes must
    // neither release ownership nor wake the guest.
    IVi2Session display{};
    display.system.manager.root.vi=&real_vi;
    display.m_event=&display.m_context.event;
    SetQuery(ctx,101); ctx.words[1]=3; ctx.words[4]=7;
    display.m_slots=1U<<7; // already used by a layer
    display.Open(ctx);
    assert(ctx.reply[0]==Kernel::ResultInvalidState.raw && !display.m_display);
    display.m_slots=0;
    ctx.words[4]=32; display.Open(ctx);
    assert(ctx.reply[0]==Kernel::ResultInvalidCombination.raw);
    ctx.words[4]=0; display.Open(ctx);
    assert(ctx.reply[0]==Kernel::ResultInvalidCombination.raw);
    ctx.words[4]=7; real_vi.open_status=Kernel::ResultInvalidState;
    display.Open(ctx);
    assert(!display.m_display && !display.m_display_notification && !display.m_slots);
    real_vi.open_status=ResultSuccess;
    display.Open(ctx);
    assert(ctx.reply[0]==0 && display.m_display==7 && display.m_display_notification==7 &&
           display.m_slots==(1U<<7) && display.m_refs==1);
    ctx.words[4]=8; display.Open(ctx);
    assert(ctx.reply[0]==Kernel::ResultInvalidState.raw && display.m_refs==1);
    ctx.words[4]=7; display.Open(ctx);
    assert(ctx.reply[0]==0 && display.m_refs==2);
    SetQuery(ctx,102); display.Close(ctx);
    assert(ctx.reply[0]==0 && display.m_refs==1 && display.m_display==7 &&
           display.m_notes[0]==(1U<<7) && display.m_event->signaled);
    display.m_notes.fill(0); display.m_event->signaled=false;
    real_vi.close_status=Kernel::ResultInvalidState; display.Close(ctx);
    assert(ctx.reply[0]==Kernel::ResultInvalidState.raw && display.m_refs==1 &&
           display.m_slots==(1U<<7) && !display.m_notes[0] && !display.m_event->signaled);
    real_vi.close_status=ResultSuccess; display.Close(ctx);
    assert(ctx.reply[0]==0 && !display.m_display && !display.m_display_notification &&
           !display.m_refs && !display.m_slots && display.m_notes[0]==(1U<<7) &&
           display.m_event->signaled);
    display.m_notes.fill(0); display.m_event->signaled=false;
    display.Close(ctx);
    assert(ctx.reply[0]==Kernel::ResultNotFound.raw && !display.m_notes[0] &&
           !display.m_event->signaled);
    // player1..player3 open detached GameShare displays: no VI default
    // display is opened, and each player has its own reference count and
    // notification index. The no-flags 101 request (flags word absent = 0)
    // is accepted as upstream ns2_gsv.cpp does.
    const u32 opens_before=real_vi.opens;
    ctx.words.fill(0);
    ctx.words[0]=0x75; ctx.words[1]=3;
    ctx.words[2]=0x79616c70; ctx.words[3]=0x00317265; // "player1"
    display.Open(ctx);
    assert(ctx.reply[0]==0 && display.m_player_refs[0]==1 &&
           display.m_player_notes[0]==0 && display.m_player_refs[1]==0 &&
           !display.m_display && real_vi.opens==opens_before);
    ctx.words[4]=1024; display.Open(ctx);
    assert(ctx.reply[0]==Kernel::ResultInvalidCombination.raw &&
           display.m_player_refs[0]==1);
    ctx.words[4]=0; display.Open(ctx);
    assert(ctx.reply[0]==0 && display.m_player_refs[0]==2);
    ctx.words[4]=5;
    ctx.words[2]=0x79616c70; ctx.words[3]=0x00327265; // "player2"
    display.Open(ctx);
    assert(ctx.reply[0]==0 && display.m_player_refs[1]==1 &&
           display.m_player_notes[1]==5 && display.m_player_refs[0]==2);
    ctx.words[2]=0x79616c70; ctx.words[3]=0x00347265; // "player4"
    display.Open(ctx);
    assert(ctx.reply[0]==Kernel::ResultInvalidCombination.raw);
    ctx.words[2]=0x79616c70; ctx.words[3]=0x00317265; // "player1"
    ctx.words[0]=0x76; ctx.words[1]=2;
    display.Close(ctx);
    assert(ctx.reply[0]==0 && display.m_player_refs[0]==1 &&
           !display.m_notes[0] && !display.m_event->signaled);
    display.Close(ctx);
    assert(ctx.reply[0]==0 && display.m_player_refs[0]==0 &&
           display.m_notes[0]==(1U<<0) && display.m_event->signaled);
    display.m_notes.fill(0); display.m_event->signaled=false;
    display.Close(ctx);
    assert(ctx.reply[0]==Kernel::ResultNotFound.raw && !display.m_notes[0] &&
           !display.m_event->signaled);
    std::puts("H04_REAL_VI2_IPC_OWNER_PASS maxres=2 encoding=0x14 notification_limit=31 event_slot_max=7 move=1 copy=1 move_oom_rollback=1 player_display=1");
}
"""
for key, value in members.items():
    code=code.replace("__" + key.upper() + "__",value)

headers = [
    "-I" + str(ROOT/"vendor/encore-active/eden/src"),
    "-I" + str(ROOT/"vendor/sources/eden/src"),
]
compilers=list(dict.fromkeys(filter(None,(shutil.which("clang++"),shutil.which("g++")))))
assert compilers, "C++20 compiler required"
with tempfile.TemporaryDirectory(prefix="eden-h04-real-vi2-ipc-") as temp:
    src=Path(temp)/"vi2.cpp"
    src.write_text(code)
    for compiler in compilers:
        for opt in ("-O0","-O2"):
            exe=Path(temp)/(Path(compiler).name+opt)
            build=[compiler,"-std=c++20",opt,"-Wall","-Wextra","-Werror",
                   "-Wno-unused-variable","-fsanitize=undefined",
                   "-fno-sanitize-recover=all",*headers,str(src),"-o",str(exe)]
            result=subprocess.run(build,env=os.environ.copy(),capture_output=True,
                                  text=True,timeout=60)
            assert result.returncode==0,(compiler,opt,result.stderr[-5000:])
            run=subprocess.run([str(exe)],capture_output=True,text=True,timeout=20)
            assert run.returncode==0,(compiler,opt,run.stderr[-3000:])
            assert "H04_REAL_VI2_IPC_OWNER_PASS" in run.stdout
            print("H04_REAL_VI2_IPC_OWNER_PASS",Path(compiler).name,opt,flush=True)
