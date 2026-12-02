// SPDX-License-Identifier: GPL-3.0-or-later
// Executes the actual Dynarmic JIT with the maintained A64 translators.
#include <atomic>
#include <thread>
#include <vector>
#include <cstdint>
#include <cstdlib>
#include <iostream>
#include <string_view>
#include "dynarmic/tests/A64/testenv.h"
#include "dynarmic/interface/A64/a64.h"
#include "dynarmic/interface/exclusive_monitor.h"

// Dynarmic's x64 BlockOfCode prelude commits 16 MiB before guest code
// generation. A 16-MiB total cache is insufficient for these host regressions.
// Keep ample headroom without modifying PS5's separately tuned sparse JIT.
static constexpr std::size_t HostJitCodeCacheBytes = 64ULL * 1024 * 1024;
static_assert(HostJitCodeCacheBytes > 16ULL * 1024 * 1024);

// Independent AArch64 instruction words, assembled with armv8.3-a.
// All atomic operations use x2, x3, [x1]; LDAPR uses x3, [x1].
// Do not derive these words from the decoder under test: a broken decoder
// must not silently change the instructions that this witness executes.
static constexpr std::uint32_t CasX = 0xc8a27c23;
static constexpr std::uint32_t SwpX = 0xf8228023;
static constexpr std::uint32_t LdaddX = 0xf8220023;
static constexpr std::uint32_t LdclrX = 0xf8221023;
static constexpr std::uint32_t LdsetX = 0xf8223023;
static constexpr std::uint32_t LdeorX = 0xf8222023;
static constexpr std::uint32_t LdaprX = 0xf8bfc023;
static constexpr std::uint32_t Retaa = 0xd65f0bff;

struct Env: A64TestEnv {
    Dynarmic::ExclusiveMonitor monitor{6};
    unsigned fail=0,writes=0;
    bool MemoryWriteExclusive64(u64 addr,u64 value,u64 expected) override {
        ++writes;
        if(fail){--fail;return false;}
        if(MemoryRead64(addr)!=expected)return false;
        MemoryWrite64(addr,value);
        return true;
    }
};
static void check(bool ok,const char* msg) {
    if(!ok){std::cerr<<"FAIL "<<msg<<"\n";std::exit(1);}
}
static void atomic(std::string_view op,std::uint32_t instruction,u64 before,u64 src,
                   u64 after,bool cas,unsigned fails=0,u64 desired=99){
    std::cerr << "RUN " << op << " before=" << before << " src=" << src << " after=" << after << " fails=" << fails << std::endl;
    Env env;Dynarmic::A64::UserConfig conf{}; conf.callbacks=&env;
    conf.global_monitor=&env.monitor;
    conf.code_cache_size=HostJitCodeCacheBytes;
    Dynarmic::A64::Jit jit{conf};
    env.code_mem={instruction,0x14000000};
    env.MemoryWrite64(0x200,before);
    env.fail=fails;
    jit.SetPC(0);jit.SetRegister(1,0x200);jit.SetRegister(2,src);
    jit.SetRegister(3,cas?desired:0xdeadbeef);
    for(int i=0;i<8&&jit.GetPC()==0;++i){env.ticks_left=2;jit.Step();}
    check(jit.GetPC()==4,"atomic completes / retries");
    check(env.MemoryRead64(0x200)==after,"atomic memory");
    check(jit.GetRegister(cas?2:3)==before,"atomic observed register");
    check(env.writes>=fails+1,"exclusive retry observed");
}
int main(){
    atomic("CAS",CasX,17,17,99,true);
    atomic("CAS",CasX,17,17,99,true,2);
    // Mismatched comparison: desired value differs from old memory, so
    // an unconditional store cannot accidentally satisfy the test.
    atomic("CAS mismatch",CasX,17,77,17,true,0,99);
    atomic("SWP",SwpX,18,25,25,false);
    atomic("LDADD",LdaddX,18,7,25,false);
    atomic("LDCLR",LdclrX,255,0x55,0xaa,false);
    atomic("LDSET",LdsetX,16,0x81,0x91,false);
    atomic("LDEOR",LdeorX,48,0x14,0x24,false);
    {
        std::cerr << "RUN RETAA" << std::endl;
        Env env; Dynarmic::A64::UserConfig cfg{};cfg.callbacks=&env;cfg.global_monitor=&env.monitor;
        cfg.code_cache_size=HostJitCodeCacheBytes;
        Dynarmic::A64::Jit jit{cfg};
        env.code_mem={Retaa,0x14000000};
        jit.SetRegister(30,4);jit.SetPC(0);jit.Step();
        check(jit.GetPC()==4,"RETAA return");
    }
    {
        std::cerr << "RUN LDAPR" << std::endl;
        Env env;Dynarmic::A64::UserConfig cfg{};cfg.callbacks=&env;cfg.global_monitor=&env.monitor;
        cfg.code_cache_size=HostJitCodeCacheBytes;
        Dynarmic::A64::Jit jit{cfg};
        env.code_mem={LdaprX,0x14000000};
        env.MemoryWrite64(0x200,0x12345678);
        jit.SetRegister(1,0x200);jit.SetPC(0);jit.Step();
        check(jit.GetRegister(3)==0x12345678,"LDAPR acquire");
    }

    // Six independent guest processors, shared reservation granule, concurrent
    // retry. Validate exclusive monitor capacity and cross-core invalidation.
    {
        Dynarmic::ExclusiveMonitor shared{6};
        check(shared.GetProcessorCount()==6,"six exclusive monitor slots");
        std::atomic<std::uint64_t> counter{0};
        std::atomic<bool> timed_out{false};
        std::vector<std::thread> workers;
        for (unsigned core=0;core<6;++core) {
            workers.emplace_back([&,core] {
                for (unsigned n=0;n<64;++n) {
                    bool success=false;
                    for (unsigned retries=0;retries<100000 && !success;++retries) {
                        const auto observed=shared.ReadAndMark<std::uint64_t>(
                            core,0x1000,[&] {return counter.load(std::memory_order_relaxed);});
                        success=shared.DoExclusiveOperation<std::uint64_t>(
                            core,0x1000,[&](std::uint64_t expected) {
                                return counter.compare_exchange_strong(
                                    expected,observed+1,std::memory_order_relaxed);
                            });
                    }
                    if(!success){timed_out.store(true);return;}
                }
            });
        }
        for (auto& worker:workers)worker.join();
        check(!timed_out.load(),"six-core contention terminated");
        check(counter.load()==384,"six-core exclusive operation counted exactly");
    }
    std::cout<<"Actual Dynarmic NS2 LSE/RETA/LDAPR JIT PASS\n";
}
