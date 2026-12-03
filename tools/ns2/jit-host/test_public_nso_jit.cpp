// SPDX-License-Identifier: GPL-3.0-or-later
// N3r: execute independently published AArch64 HOS SVC code from a real NSO0
// in the same maintained Dynarmic JIT already used by Encore's NS2 tests.
//
// The host test stages NSO segments and executes five active A64 ABI wrappers
// and four active SVC implementations, with explicit host kernel adapters.
// This is not a complete production HLE or PS5 execution.
#include <algorithm>
#include <array>
#include <cstdint>
#include <cstring>
#include <fstream>
#include <iostream>
#include <iterator>
#include <limits>
#include <memory>
#include <type_traits>
#include <span>
#include <stdexcept>
#include <string>
#include <vector>

#include "dynarmic/tests/A64/testenv.h"
#include "dynarmic/interface/A64/a64.h"
#include "dynarmic/interface/exclusive_monitor.h"
#include "core/loader/ns2_nso_preflight.h"

// Dynarmic's x64 BlockOfCode prelude commits 16 MiB before guest code
// generation. A 16-MiB total cache is insufficient for these host regressions.
// Keep ample headroom without modifying PS5's separately tuned sparse JIT.
static constexpr std::size_t HostJitCodeCacheBytes = 64ULL * 1024 * 1024;
static_assert(HostJitCodeCacheBytes > 16ULL * 1024 * 1024);

using Eden::NS2::ExeFS::NsoHeaderBytes;
using Eden::NS2::ExeFS::NsoWord;
using Eden::NS2::ExeFS::PreflightNso;

static void Require(bool condition, const char* message) {
    if (!condition) throw std::runtime_error(message);
}
struct SvcHost final : A64TestEnv {
    Dynarmic::ExclusiveMonitor monitor{6};
    std::uint32_t pending_svc{};
    unsigned callbacks{};
    void CallSVC(std::uint32_t swi) override {
        pending_svc = swi;
        ++callbacks;
    }
    void ExceptionRaised(u64, Dynarmic::A64::Exception) override {
        throw std::runtime_error("guest AArch64 exception in HOS hello");
    }
};
namespace Kernel {
using s64 = std::int64_t;
struct FixtureMemory {
    SvcHost& env;
    std::uint64_t guest_base;
    std::size_t text_bytes;
    unsigned reads{};
    std::string output;
    bool ReadBlock(std::uint64_t address, char* dest, std::uint64_t count) {
        Require(address >= guest_base && address - guest_base <= text_bytes &&
                    count <= text_bytes - (address - guest_base),
                "AArch64 guest debug string outside loaded NSO0 text");
        for (std::uint64_t i = 0; i < count; ++i)
            dest[i] = static_cast<char>(env.MemoryRead8(address + i));
        output.assign(dest, static_cast<std::size_t>(count));
        ++reads;
        return true;
    }
};
struct FixtureHardwareTimer {
    s64 tick{1234};
    s64 GetTick() const { return tick; }
};
struct FixtureKernel;
struct FixtureThread {
    unsigned sleeps{};
    s64 deadline{};
    int Sleep(FixtureKernel&, s64 until) { ++sleeps; deadline = until; return 0; }
};
struct KProcess {
    enum class State { Running, Exited };
    State state{State::Running};
    State GetState() const { return state; }
    std::uint64_t GetProcessId() const { return 1; }
};
struct FixtureKernel {
    FixtureMemory memory;
    FixtureHardwareTimer timer{};
    FixtureThread thread{};
    KProcess process{};
    std::array<unsigned, 3> yields{};
    FixtureHardwareTimer& HardwareTimer() { return timer; }
};
static FixtureMemory& GetCurrentMemory(FixtureKernel& k) { return k.memory; }
static FixtureThread& GetCurrentThread(FixtureKernel& k) { return k.thread; }
static KProcess* GetCurrentProcessPointer(FixtureKernel& k) { return &k.process; }
struct KScheduler {
    static void YieldWithoutCoreMigration(FixtureKernel& k) { ++k.yields[0]; }
    static void YieldWithCoreMigration(FixtureKernel& k) { ++k.yields[1]; }
    static void YieldToAnyThread(FixtureKernel& k) { ++k.yields[2]; }
};
}
namespace Core {
struct FixtureTiming {
    unsigned reads{};
    std::uint64_t GetClockTicks() { return 0x12340000ULL + ++reads * 1000ULL; }
};
struct System {
    Kernel::FixtureKernel kernel;
    FixtureTiming timing{};
    unsigned notified_breaks{};
    unsigned retired_callers{};
    bool exited{};
    System(SvcHost& env, std::uint64_t base, std::size_t size)
        : kernel{Kernel::FixtureMemory{env, base, size, 0, {}}} {}
    Kernel::FixtureKernel& Kernel() { return kernel; }
    FixtureTiming& CoreTiming() { return timing; }
    void Exit() { exited = true; kernel.process.state = ::Kernel::KProcess::State::Exited; }
};
}
namespace Kernel::Svc {
struct Result { std::uint32_t raw; };
enum class BreakReason : std::uint32_t {};
static_assert(sizeof(Result) == 4 && sizeof(BreakReason) == 4);
// The real ExitProcess body delegates to the existing thread-exit owner.
// This adapter verifies ordering only, not real scheduler retirement.
static void ExitThread(Core::System& system) {
    Require(system.exited, "ExitProcess did not notify frontend before retiring caller");
    ++system.retired_callers;
}
// Break's reporting/debugger dependencies are deliberately still simulated.
static void Break64(Core::System& system, BreakReason reason, std::uint64_t, std::uint64_t) {
    const auto raw = static_cast<std::uint32_t>(reason);
    Require((raw & 0x80000000U) != 0 && (raw & 0xffffU) == 2,
            "guest attempted panic: system tick did not advance");
    ++system.notified_breaks;
}
// These adapters provide only logging/assert/result conventions for the
// unmodified selected functions; the service logic is generated from vendor.
#define LOG_INFO(...) ((void)0)
#define LOG_TRACE(...) ((void)0)
#define ASSERT_MSG(cond, msg) Require((cond), msg)
#define R_RETURN(value) return (value)
#define R_SUCCEED() return Result{0}
#define R_SUCCEED_IF(cond) do { if (cond) return Result{0}; } while (false)
#include "fixture_svc64.inc"
#undef R_SUCCEED_IF
#undef R_SUCCEED
#undef R_RETURN
#undef ASSERT_MSG
#undef LOG_TRACE
#undef LOG_INFO
}

static std::vector<std::uint8_t> ReadFile(const char* path) {
    std::ifstream input(path, std::ios::binary);
    Require(bool(input), "missing independently built NSO0");
    return {std::istreambuf_iterator<char>{input},
            std::istreambuf_iterator<char>{}};
}
// Full uncompressed NSO0 image layout, independent host-only staging.
// Production ExeFS still uses the maintained AppLoader_NSO::LoadModule.
struct StagedNso {
    std::vector<std::uint8_t> bytes;
    std::array<std::size_t, 3> positions{};
    std::array<std::size_t, 3> sizes{};
};
static StagedNso StageNso(std::span<const std::uint8_t> file) {
    Require(file.size() >= NsoHeaderBytes, "truncated NSO0 fixture");
    const auto header = file.first(NsoHeaderBytes);
    const auto result = PreflightNso(header, file.size());
    Require(result.Ready() && result.image_bytes <= 0x100000 && result.image_bytes != 0,
            "NSO0 fixture failed bounded header validation");
    Require((NsoWord(header, 0x0c) & 7U) == 0,
            "compressed NSO0 segments require actual decompression");
    StagedNso staged;
    staged.bytes.resize(static_cast<std::size_t>(result.image_bytes), 0);
    for (std::size_t i = 0; i < 3; ++i) {
        const auto offset = static_cast<std::size_t>(NsoWord(header, 0x10 + 16 * i));
        const auto location = static_cast<std::size_t>(NsoWord(header, 0x14 + 16 * i));
        const auto length = static_cast<std::size_t>(NsoWord(header, 0x18 + 16 * i));
        const auto stored = static_cast<std::size_t>(NsoWord(header, 0x60 + 4 * i));
        Require(stored == length && offset <= file.size() &&
                    length <= file.size() - offset &&
                    location <= staged.bytes.size() &&
                    length <= staged.bytes.size() - location,
                "NSO0 uncompressed segment did not fit its image");
        if (length)
            std::memcpy(staged.bytes.data() + location, file.data() + offset, length);
        staged.positions[i] = location;
        staged.sizes[i] = length;
    }
    const auto& p = staged.positions;
    const auto& s = staged.sizes;
    Require(p[0] == 0 && s[0] >= 64 && s[0] <= 0x10000,
            "invalid NSO0 text segment");
    constexpr char rodata[] = "open-source-loader-test";
    constexpr char data[] = "NS2-DATA-SEGMENT";
    Require(s[1] == sizeof(rodata) &&
                std::memcmp(staged.bytes.data() + p[1], rodata, sizeof(rodata)) == 0,
            "NSO0 rodata virtual mapping mismatch");
    Require(s[2] == sizeof(data) - 1 &&
                std::memcmp(staged.bytes.data() + p[2], data, sizeof(data) - 1) == 0,
            "NSO0 data virtual mapping mismatch");
    const auto zero = [&](std::size_t first, std::size_t last) {
        return std::all_of(staged.bytes.begin() + first, staged.bytes.begin() + last,
                           [](std::uint8_t b) { return b == 0; });
    };
    Require(zero(p[0] + s[0], p[1]) && zero(p[1] + s[1], p[2]) &&
                zero(p[2] + s[2], staged.bytes.size()),
            "NSO0 virtual gaps or BSS not initialized to zero");
    return staged;
}
int main(int argc, char** argv) {
    try {
        Require(argc == 2, "usage: ns2_public_nso_jit_test hello.nso");
        const auto image = ReadFile(argv[1]);
        const auto staged = StageNso(image);
        const std::size_t text_bytes = staged.sizes[0];
        constexpr std::uint64_t guest_base = 0x08000000;
        SvcHost env;
        env.code_mem_start_address = guest_base;
        env.code_mem.resize((staged.bytes.size() + 3) / 4, 0);
        std::memcpy(env.code_mem.data(), staged.bytes.data(), staged.bytes.size());
        Dynarmic::A64::UserConfig cfg{};
        cfg.callbacks = &env;
        cfg.global_monitor = &env.monitor;
        cfg.code_cache_size = HostJitCodeCacheBytes;
        Dynarmic::A64::Jit cpu{cfg};
        cpu.SetPC(guest_base);
        cpu.SetSP(0x90000000);
        std::vector<std::uint32_t> calls;
        Core::System system{env, guest_base, text_bytes};
        for (unsigned instruction = 0; instruction < 128 && !system.exited; ++instruction) {
            Require(cpu.GetPC() >= guest_base &&
                        cpu.GetPC() - guest_base < text_bytes &&
                        (cpu.GetPC() - guest_base) % 4 == 0,
                    "guest attempted instruction execution outside NSO0 text");
            const unsigned prior = env.callbacks;
            env.ticks_left = 1;
            cpu.Step(); // Real maintained x86-64 Dynarmic A64 JIT, one guest instruction
            Require(env.callbacks == prior || env.callbacks == prior + 1,
                    "unexpected number of HOS SVC callbacks per step");
            if (env.callbacks == prior) continue;
            const auto svc = env.pending_svc;
            calls.push_back(svc);
            std::array<std::uint64_t, 8> args{};
            for (std::size_t i = 0; i < args.size(); ++i)
                args[i] = cpu.GetRegister(i);
            Kernel::Svc::DispatchFixture64(system, svc, args);
            for (std::size_t i = 0; i < args.size(); ++i)
                cpu.SetRegister(i, args[i]);
        }
        const std::vector<std::uint32_t> expected{0x27, 0x0B, 0x1E, 0x26, 0x1E, 0x07};
        Require(system.exited && calls == expected && system.timing.reads == 2 && system.notified_breaks == 1,
                "real guest did not complete the expected HOS execution flow");
        Require(system.kernel.memory.reads == 1 &&
                    system.kernel.memory.output == "hello from HOS\n",
                "active OutputDebugString did not read expected guest bytes");
        Require(system.kernel.thread.sleeps == 1 &&
                    system.kernel.thread.deadline == 1'001'236,
                "active SleepThread did not calculate expected deadline");
        Require(system.kernel.process.GetState() == Kernel::KProcess::State::Exited &&
                    system.retired_callers == 1,
                "active ExitProcess did not notify and retire exactly one caller");

        // Exercise the same selected implementations at their ABI boundary.
        // Zero-length output must not touch the guest memory adapter; sleep's
        // three signed yield values and saturating deadline must be preserved.
        Core::System edge{env, guest_base, text_bytes};
        std::array<std::uint64_t, 8> args{};
        Kernel::Svc::DispatchFixture64(edge, 0x27, args);
        Require(args[0] == 0 && edge.kernel.memory.reads == 0,
                "empty debug output touched memory");
        for (std::int64_t value : {0, -1, -2, -3}) {
            args[0] = static_cast<std::uint64_t>(value);
            Kernel::Svc::DispatchFixture64(edge, 0x0b, args);
        }
        Require(edge.kernel.yields == std::array<unsigned, 3>{1,1,1} &&
                    edge.kernel.thread.sleeps == 0, "sleep yield dispatch mismatch");
        args[0] = static_cast<std::uint64_t>((std::numeric_limits<std::int64_t>::max)());
        Kernel::Svc::DispatchFixture64(edge, 0x0b, args);
        Require(edge.kernel.thread.sleeps == 1 &&
                    edge.kernel.thread.deadline == (std::numeric_limits<std::int64_t>::max)(),
                "sleep deadline saturation mismatch");
        std::cout << "NS2 A64 real NSO0 text -> maintained Dynarmic JIT -> HOS SVC"
                  << " callbacks: PASS (" << calls.size() << " calls, three NSO segments + BSS, no panic)\n"
                  << "Active SVC A64 ABI wrappers: PASS; selected kernel implementations tested with host adapters.\n"
                  << "Active SVC implementations: PASS (OutputDebugString, SleepThread, GetSystemTick, ExitProcess; Break simulated).\n"
                  << "No production AppLoader/NPDM/full HLE or native PS5 execution tested.\n";
        return 0;
    } catch (const std::exception& error) {
        std::cerr << "NS2 real NSO0 CPU JIT: FAILED: " << error.what() << '\n';
        return 1;
    }
}
