#!/usr/bin/env python3
"""Exercise the real maintained DmaPusher method paths with an unbound engine.

An invalid guest GPFIFO must not dereference a null subchannel in either the
shipping or DEV owner. The normal bound and puller paths must still dispatch.
This is source-executed host validation, NOT proof of GPU execution on PS5.
"""
from pathlib import Path
import os
import re
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[2]
OWNERS = ROOT / 'vendor/encore-active/eden/src/video_core'
START = 'void DmaPusher::CallMethod(u32 argument) {'
MULTI_START = 'void DmaPusher::CallMultiMethod('

cpp = r'''
#include <array>
#include <bitset>
#include <cassert>
#include <cstdint>
#include <cstdio>
#include <stdexcept>
#include <utility>
#include <vector>
using u32 = std::uint32_t;
using u64 = std::uint64_t;
static unsigned errors{};
#define HW_GPU 0
#define LOG_ERROR(...) (++errors)
namespace Core { struct System {}; }
namespace Service::Nvidia::Devices {
struct NativeGpuChannelRegistry {
    bool native{};
    static NativeGpuChannelRegistry& Instance() {
        static NativeGpuChannelRegistry registry;
        return registry;
    }
    bool IsNative(const void*) const { return native; }
};
}
// The shipping normal DMA owner additionally validates Kepler registers.
// Reject macro offsets in the legacy route, as the real Compute bound does.
inline bool IsKeplerRegisterMethodValid(u32, u32 method) { return method < 0xe00; }
class DmaPusher;
namespace Engines {
struct Puller {
    struct MethodCall {u32 method, argument, subchannel, count;};
    unsigned calls{}, multi_calls{}, ampere_singles{}, ampere_multiples{};
    bool ampere{};
    bool UsesAmpereEngine(u32 subchannel) const { return ampere && subchannel == 7; }
    void CallEngineMethod(DmaPusher&, MethodCall call) {
        assert(call.method == 0xe00 && call.argument == 0xab && call.subchannel == 7 && call.count == 2);
        ++ampere_singles;
    }
    void CallEngineMultiMethod(DmaPusher&, u32 method, u32 subchannel, const u32* words, u32 amount, u32 pending) {
        assert(method == 0xe01 && subchannel == 7 && words[0] == 0xab && amount == 2 && pending == 2);
        ++ampere_multiples;
    }
    void CallPullerMethod(DmaPusher&, MethodCall) { ++calls; }
    void CallMultiMethod(DmaPusher&, u32, u32, const u32*, u32, u32) { ++multi_calls; }
};
}
struct Engine {
    std::bitset<65536> execution_mask{};
    std::vector<std::pair<u32,u32>> method_sink{};
    u64 current_dma_segment{};
    unsigned consumed{}, singles{}, multiples{};
    void ConsumeSink(Core::System&) { ++consumed; method_sink.clear(); }
    void CallMethod(Core::System&, u32 method, u32 arg, bool last) {
        assert(method == 0x100 && arg == 0xab && last);
        ++singles;
    }
    void CallMultiMethod(Core::System&, u32 method, const u32* src, u32 count, u32 pending) {
        assert(method == 0x100 && src && count == 2 && pending == 2);
        ++multiples;
    }
};
class DmaPusher {
public:
    struct State {u32 method{}, subchannel{}, method_count{}; u64 dma_get{}, dma_word_offset{}; bool is_last_call{};};
    static constexpr u32 non_puller_methods = 0x40;
    State dma_state{};
    Core::System system{};
    Engines::Puller puller{};
    std::array<Engine*,8> subchannels{};
    std::array<u32,8> subchannel_type{};
    u32 channel_state{};
    unsigned native_faults{};
    // Host fixture for the shipping fatal path. The real runtime owner is
    // checked separately for registry fault reporting and rethrow.
    [[noreturn]] void FailNativeSubmission(const char* message) {
        ++native_faults;
        throw std::runtime_error(message);
    }
    void CallMethod(u32 argument);
    void CallMultiMethod(const u32* start, u32 num_methods);
};
__REAL_METHODS__
int main() {
    DmaPusher dma;
    dma.dma_state.method = 0x100;
    dma.dma_state.subchannel = 7;
    dma.dma_state.method_count = 2;
    dma.dma_state.is_last_call = true;
    dma.dma_state.dma_get = 100;
    dma.dma_state.dma_word_offset = 12;
    const u32 words[] = {0xab, 0xbb};
    dma.CallMethod(words[0]);
    dma.CallMultiMethod(words, 2);
    assert(errors == 2 && dma.puller.calls == 0 && dma.puller.multi_calls == 0);
#ifdef PS5_NATIVE
    // The ACTUAL native method owners must RETIRE the bad GPFIFO, not
    // merely log a missing bound engine and let a guest fence complete.
    auto& native=Service::Nvidia::Devices::NativeGpuChannelRegistry::Instance();
    native.native=true;
    unsigned retired{};
    try { dma.CallMethod(words[0]); }
    catch (const std::runtime_error&) { ++retired; }
    try { dma.CallMultiMethod(words,2); }
    catch (const std::runtime_error&) { ++retired; }
    assert(retired==2 && errors==4);
    // Shipping PS5 owner reports both faults; DEV-only source throws directly.
    assert(dma.native_faults == __EXPECTED_NATIVE_FAULTS__);
    native.native=false; // same source still preserves the Maxwell path.
#endif
    Engine engine;
    dma.subchannels[7] = &engine;
    dma.CallMethod(words[0]);
    assert(engine.method_sink.size() == 1 && engine.singles == 0);
    engine.execution_mask[0x100] = true;
    dma.CallMethod(words[0]);
    assert(engine.consumed == 1 && engine.singles == 1);
    assert(engine.current_dma_segment == 112);
    dma.CallMultiMethod(words, 2);
    assert(engine.multiples == 1 && engine.consumed == 2);
    dma.dma_state.method = 0x20;
    dma.CallMethod(words[0]);
    dma.CallMultiMethod(words, 2);
#ifdef PS5_NATIVE
    constexpr unsigned expected_errors=4;
#else
    constexpr unsigned expected_errors=2;
#endif
    assert(dma.puller.calls == 1 && dma.puller.multi_calls == 1 &&
           errors == expected_errors);
    if constexpr (__NATIVE_ROUTE__) {
        auto& registry = Service::Nvidia::Devices::NativeGpuChannelRegistry::Instance();
        registry.native = true;
        dma.puller.ampere = true;
        dma.dma_state.method = 0xe00;
        engine.method_sink.emplace_back(0x100, 0xab);
        dma.CallMethod(words[0]);
        assert(dma.puller.ampere_singles == 1 && engine.method_sink.empty());
        assert(engine.singles == 1 && engine.consumed == 3 && engine.current_dma_segment == 112);
        dma.dma_state.method = 0xe01;
        dma.CallMultiMethod(words, 2);
        assert(dma.puller.ampere_multiples == 1 && engine.multiples == 1);
        registry.native = false;
        unsigned stale{};
        try { dma.CallMethod(words[0]); } catch (const std::runtime_error&) { ++stale; }
        try { dma.CallMultiMethod(words, 2); } catch (const std::runtime_error&) { ++stale; }
        assert(stale == 2 && dma.puller.ampere_singles == 1 && dma.puller.ampere_multiples == 1);
    }
    std::puts("P2_7_DMA_UNBOUND_GUEST_METHOD_GUARD_PASS");
}
'''


def source_methods(name: str) -> str:
    source = (OWNERS / name).read_text()
    # Extract the two exact definitions, not every function before
    # BindRasterizer. The native resnapshot helper now lives between them
    # and BindRasterizer and has its own dedicated host fixture.
    def extract(start: str) -> str:
        assert source.count(start) == 1, (name, start)
        begin = source.index(start)
        return source[begin:source.index('\n}', begin) + 2]

    methods = '\n\n'.join(extract(start) for start in (START, MULTI_START))
    assert methods.count('if (!subchannel) {') == 2, name
    assert methods.count('LOG_ERROR(HW_GPU, "GPFIFO method {:#x} on unbound subchannel {}"') == 2, name
    fatal = ('FailNativeSubmission("Native GPFIFO method on unbound subchannel")'
             if name == 'dma_pusher.cpp'
             else 'throw std::runtime_error("Native GPFIFO method on unbound subchannel")')
    assert methods.count(fatal) == 2, name
    if name == 'dma_pusher.cpp':
        helper = source.split(
            '[[noreturn]] void DmaPusher::FailNativeSubmission(const char* message) {', 1
        )[1].split('\n}', 1)[0]
        assert 'NativeGpuChannelRegistry::Instance().ReportFault(&channel_state);' in helper
        assert 'std::rethrow_exception(error);' in helper
        assert 'throw std::runtime_error(message);' in helper
    assert methods.count('subchannel->ConsumeSink(system);') == (4 if name == 'dma_pusher.cpp' else 2), name
    return methods


def main() -> None:
    # Both the normal and DEV owners must implement the same dispatch safety.
    normal = source_methods('dma_pusher.cpp')
    dev = source_methods('dma_pusher_dev.cpp')
    # Only the unbound-subchannel branches have an identical safety contract:
    # the shipping normal owner also rejects invalid Kepler register methods.
    # Compare the exact fail-closed branches, not unrelated bound dispatch.
    def guards(methods: str) -> tuple[str, str]:
        portions = methods.split('if (!subchannel) {')
        assert len(portions) == 3
        return tuple(port.split('            return;\n        }', 1)[0] for port in portions[1:])
    # Both variants share the precise branch and reject the same guest input;
    # the shipping owner additionally reports the fault to the native channel
    # registry before throwing. Normalize ONLY this reviewed fatal call.
    assert tuple(
        guard.replace('FailNativeSubmission("Native GPFIFO method on unbound subchannel")',
                      'throw std::runtime_error("Native GPFIFO method on unbound subchannel")')
        for guard in guards(normal)
    ) == guards(dev), 'Normal and DEV unbound DMA guards diverged'
    assert normal.count('IsKeplerRegisterMethodValid(') == 2
    assert 'IsKeplerRegisterMethodValid(' not in dev
    compilers = [p for p in (shutil.which('clang++'), shutil.which('g++')) if p]
    assert compilers, 'host C++20 compiler missing'
    env = os.environ.copy()
    sdk = Path('/Library/Developer/CommandLineTools/SDKs/MacOSX15.4.sdk')
    if sdk.is_dir():
        env['SDKROOT'] = str(sdk)
    with tempfile.TemporaryDirectory(prefix='encore-native-unbound-') as temp:
        test_src = Path(temp) / 'test.cpp'
        for owner_name, methods in (('normal', normal), ('dev', dev)):
            expected_faults = '2' if owner_name == 'normal' else '0'
            test_src.write_text(cpp.replace('__REAL_METHODS__', methods).replace(
                '__EXPECTED_NATIVE_FAULTS__', expected_faults).replace(
                '__NATIVE_ROUTE__', 'true' if owner_name == 'normal' else 'false'))
            for compiler in dict.fromkeys(compilers):
                for opt in (0, 2):
                    for ps5 in (False, True):
                        exe = Path(temp) / f'test-{owner_name}-{Path(compiler).name}-{opt}-{int(ps5)}'
                        cmd = [compiler, '-std=c++20', f'-O{opt}', '-Wall', '-Wextra',
                               '-Werror', '-fsanitize=undefined', '-fno-sanitize-recover=all']
                        if ps5:
                            cmd.append('-DPS5_NATIVE=1')
                        cmd.extend((str(test_src), '-o', str(exe)))
                        build = subprocess.run(cmd, capture_output=True, text=True,
                                               env=env, timeout=45)
                        assert build.returncode == 0, build.stderr[-2800:]
                        run = subprocess.run([str(exe)], capture_output=True,
                                             text=True, env=env, timeout=15)
                        assert run.returncode == 0, run.stderr[-2800:]
                        assert 'P2_7_DMA_UNBOUND_GUEST_METHOD_GUARD_PASS' in run.stdout
                        print('P2_7_DMA_UNBOUND_GUARD_HOST_PASS', owner_name, Path(compiler).name,
                              'O'+str(opt), 'PS5_NATIVE' if ps5 else 'NS1',
                              'real_methods=2 variants=2', flush=True)


if __name__ == '__main__':
    main()
