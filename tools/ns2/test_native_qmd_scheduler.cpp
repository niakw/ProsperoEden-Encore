// SPDX-FileCopyrightText: Copyright 2026 Eden Emulator Project
// SPDX-License-Identifier: GPL-3.0-or-later
// Host-only QMD 3.0 scheduler conformance against reviewed Eglantine NX2.
// Tests scheduling, per-title isolation, release slots, fail-closed decoding.
#include <array>
#include <cassert>
#include <cstdint>
#include <string_view>
#include <unordered_map>
#include <vector>
#include <tuple>
#include <stdexcept>
#include "video_core/native_qmd.h"

// Overflow and underflow must refuse malformed cross-channel PCAS counts
// before touching scheduler state. The ordinary QMD count path is exercised
// by the existing release/dependency integration fixtures below.
static_assert(!Tegra::NativeQmdDependencyAdd(
    std::numeric_limits<std::int32_t>::max(), 1));
static_assert(!Tegra::NativeQmdDependencyAdd(
    std::numeric_limits<std::int32_t>::min(), -1));
static_assert(Tegra::NativeQmdDependencyAdd(
    std::numeric_limits<std::int32_t>::max() - 1, 1) ==
    std::numeric_limits<std::int32_t>::max());
static_assert(Tegra::NativeQmdDependencyAdd(
    std::numeric_limits<std::int32_t>::min() + 1, -1) ==
    std::numeric_limits<std::int32_t>::min());

using Q=Tegra::NativeQmdScheduler;
using Address=Q::Address;
using Descriptor=Q::Descriptor;
using Word=Q::Word;
struct Fixture {
    Q qmd;
    std::unordered_map<Address, Descriptor> descriptors;
    std::vector<std::tuple<Address,std::uint32_t,std::uint32_t>> released;
    unsigned dispatched{};
    bool allow_dispatch{true};
    bool throw_read_once{};
    unsigned throw_read_on_call{};
    unsigned read_calls{};
    bool throw_dispatch_after_submit_once{};
    unsigned throw_release_after_count{};
    // Fail one release callback before it queues any guest-visible write.
    std::unordered_map<Address, unsigned> transient_release_failures;
    bool read(Address address, Descriptor& out) {
        ++read_calls;
        if (throw_read_on_call == read_calls) {
            throw_read_on_call = 0;
            throw std::runtime_error("GPU QMD second snapshot fault");
        }
        if (throw_read_once) {
            throw_read_once = false;
            throw std::runtime_error("GPU QMD snapshot fault");
        }
        const auto it=descriptors.find(address);
        if(it==descriptors.end())return false;
        out=it->second;
        return true;
    }
    bool release(Address address, std::uint32_t value, std::uint32_t flags) {
        if (auto it=transient_release_failures.find(address);
            it!=transient_release_failures.end() && it->second>0) {
            --it->second;
            return false;
        }
        released.emplace_back(address,value,flags);
        if (throw_release_after_count &&
            released.size() == throw_release_after_count) {
            throw_release_after_count = 0;
            throw std::runtime_error("GPU fence queued then callback failed");
        }
        return true;
    }
    bool dispatch(const Descriptor&) {
        ++dispatched;
        if (throw_dispatch_after_submit_once) {
            throw_dispatch_after_submit_once = false;
            throw std::runtime_error("Vulkan dispatch queued then callback failed");
        }
        return allow_dispatch;
    }
    std::string_view signal(Address address,std::uint32_t action) {
        return qmd.Signal(address,action,
            [this](Address p,Descriptor& d){return read(p,d);},
            [this](Address p,std::uint32_t v,std::uint32_t f){return release(p,v,f);},
            [this](const Descriptor& d){return dispatch(d);});
    }
};
static Descriptor EmptyGrid(unsigned dependencies=0) {
    Descriptor d{};
    d[18]=0x30; // native QMD 3.0 signature
    d[4]=dependencies<<14;
    return d;
}
static void SetRelease(Descriptor& d,unsigned slot,Address address,unsigned payload,
                       bool add=false) {
    d[slot]=static_cast<std::uint32_t>(address);
    d[slot+1]=static_cast<std::uint32_t>((address>>32)&0xff)
              |(1u<<30)|(1u<<23)|(add?(1u<<26):0);
    d[slot+2]=payload;
}
int main() {
    // Trace instrumentation must never cause a GPU callback to unwind
    // after submission but before publishing its accepted-state bit.
    {
        Fixture f;const Address addr=0xae000;
        auto qmd=EmptyGrid();qmd[12]=qmd[13]=qmd[14]=1;
        SetRelease(qmd,24,0x2000,17);
        f.descriptors[addr]=qmd;
        unsigned trace_calls{};
        f.qmd.trace=[&](std::string_view,Address,std::int32_t) {
            ++trace_calls;
            throw std::runtime_error("diagnostic sink unavailable");
        };
        assert(f.signal(addr,3).empty());
        assert(f.dispatched==1 && f.released.size()==1 && trace_calls>=2);
        assert(f.signal(addr,2).empty());
        assert(f.dispatched==1 && f.released.size()==1);
    }
    // P4.2: invalid memory callbacks must fail as typed errors, not escape
    // into a partially mutated GPU worker. A read exception is retryable
    // because no Vulkan work or semaphore was accepted yet.
    {
        Fixture f;const Address addr=0xaf000;
        f.descriptors[addr]=EmptyGrid();
        f.throw_read_once=true;
        assert(f.signal(addr,3)=="QMD read exception");
        assert(f.dispatched==0 && f.released.empty());
        assert(f.signal(addr,3).empty());
    }
    // Dispatch and semaphore callbacks are different: an exception can be
    // thrown AFTER recording irreversible GPU work. Poison this QMD until a
    // new process epoch instead of retrying its shader or atomic reduction.
    {
        Fixture f;const Address addr=0xaf100;
        auto qmd=EmptyGrid();qmd[12]=qmd[13]=qmd[14]=1;
        SetRelease(qmd,24,0x2100,7,true);
        f.descriptors[addr]=qmd;
        f.throw_dispatch_after_submit_once=true;
        assert(f.signal(addr,3)=="QMD dispatch exception");
        assert(f.dispatched==1 && f.released.empty());
        assert(f.signal(addr,2)=="QMD transaction poisoned");
        assert(f.signal(addr,3)=="QMD transaction poisoned");
        assert(f.dispatched==1 && f.released.empty());
    }
    {
        Fixture f;const Address addr=0xaf200;
        auto qmd=EmptyGrid();qmd[12]=qmd[13]=qmd[14]=1;
        SetRelease(qmd,24,0x2300,13,true);
        f.descriptors[addr]=qmd;
        SetRelease(qmd,28,0x2400,14);
        f.descriptors[addr]=qmd;
        // First release already queued successfully, second release may
        // enqueue a fence then throw. Neither may be published twice.
        f.throw_release_after_count=2;
        assert(f.signal(addr,3)=="QMD release exception");
        assert(f.dispatched==1 && f.released.size()==2);
        assert(f.signal(addr,2)=="QMD transaction poisoned");
        assert(f.signal(addr,3)=="QMD transaction poisoned");
        assert(f.dispatched==1 && f.released.size()==2);
    }
    {
        Fixture f;const Address addr=0xaf300;
        f.descriptors[addr]=EmptyGrid();
        f.throw_read_on_call=2;
        assert(f.signal(addr,3)=="QMD read exception");
        assert(f.read_calls==2 && f.dispatched==0 && f.released.empty());
        // The uncommitted second snapshot can be retried without poisoning.
        assert(f.signal(addr,2).empty());
        assert(f.read_calls==3 && f.released.empty());
    }
    // P2.7: before native shader submission, all enabled QMD release
    // targets must be mapped and aligned. The target index is entirely
    // guest-controlled; one invalid slot must reject the whole dispatch.
    {
        Descriptor qmd = EmptyGrid();
        unsigned checks{};
        const auto mapped = [&](Address address, std::size_t bytes) {
            ++checks;
            return (address == 0x1000 || address == 0x3000) &&
                   bytes == sizeof(std::uint32_t);
        };
        assert(Tegra::NativeQmdReleaseTargetsMapped(qmd, mapped) && checks == 0);
        SetRelease(qmd, 24, 0x1000, 7);
        assert(Tegra::NativeQmdReleaseTargetsMapped(qmd, mapped) && checks == 1);
        SetRelease(qmd, 28, 0x2000, 8);
        assert(!Tegra::NativeQmdReleaseTargetsMapped(qmd, mapped) && checks == 3);
        SetRelease(qmd, 28, 0x3000, 8);
        assert(Tegra::NativeQmdReleaseTargetsMapped(qmd, mapped) && checks == 5);
        SetRelease(qmd, 52, 0x1001, 9);
        assert(!Tegra::NativeQmdReleaseTargetsMapped(qmd, mapped) && checks == 7);
        SetRelease(qmd, 52, 0, 9);
        assert(!Tegra::NativeQmdReleaseTargetsMapped(qmd, mapped) && checks == 9);
        SetRelease(qmd, 52, 0x3000, 9);
        assert(Tegra::NativeQmdReleaseTargetsMapped(qmd, mapped) && checks == 12);
        // A sparse GMMU unmap may invalidate the mapping during preflight.
        // The rejected callback must not tear down the GPU thread or let a
        // shader launch whose completion queue has no valid destination.
        unsigned probes{};
        const auto throwing = [&](Address, std::size_t) -> bool {
            ++probes;
            throw 7;
        };
        assert(!Tegra::NativeQmdReleaseTargetsMapped(qmd, throwing));
        assert(probes == 1);
    }
    // A four-word timestamped release requires the full 16-byte span; an
    // undecodable slot is skipped instead of rejecting the whole dispatch.
    {
        Descriptor qmd = EmptyGrid();
        qmd[24] = 0x4000;
        qmd[25] = 1U << 23; // size 0 = four words with timestamp
        SetRelease(qmd, 28, 0x5000, 8);
        qmd[29] |= 1U << 29; // 64-bit payload: skipped, not preflighted
        SetRelease(qmd, 52, 0x6000, 9);
        unsigned checks{};
        const auto mapped = [&](Address address, std::size_t bytes) {
            ++checks;
            if (address == 0x4000) return bytes == 16;
            if (address == 0x6000) return bytes == 4;
            return false;
        };
        assert(Tegra::NativeQmdReleaseTargetsMapped(qmd, mapped) && checks == 2);
        qmd[25] = 1U << 23;
        qmd[52] = 0x6001; // misaligned valid slot still rejects
        checks = 0;
        assert(!Tegra::NativeQmdReleaseTargetsMapped(qmd, mapped));
    }
    // Release format decoding matches upstream Eglantine: one-word unsigned
    // or signed reductions, plus one-word and four-word releases; everything
    // else is skipped at release time.
    {
        assert(Q::IsDecodableRelease((1U << 23) | (1U << 30)));
        assert(Q::IsDecodableRelease((1U << 23)));
        assert(Q::IsDecodableRelease((1U << 23) | (1U << 30) | (1U << 26)));
        assert(Q::IsDecodableRelease((1U << 23) | (1U << 30) | (1U << 26) | (1U << 24)));
        assert(Q::IsDecodableRelease((1U << 23) | (1U << 30) | (1U << 26) |
                                     (2U << 20) | (1U << 27) | (1U << 28)));
        assert(!Q::IsDecodableRelease((1U << 23) | (1U << 30) | (1U << 29)));
        assert(!Q::IsDecodableRelease((1U << 23) | (2U << 30)));
        assert(!Q::IsDecodableRelease((1U << 23) | (3U << 30)));
        assert(!Q::IsDecodableRelease((1U << 23) | (1U << 26)));
        assert(!Q::IsDecodableRelease((1U << 23) | (1U << 30) | (1U << 26) | (2U << 24)));
        assert(!Q::IsDecodableRelease((1U << 23) | (1U << 30) | (1U << 26) | (3U << 24)));
    }
    // MKW native Compute hot path: side-effect-free register writes avoid
    // KeplerCompute::CallMethod. The special methods MUST still execute
    // their original upload, semaphore, QMD and legacy side effects.
    for (const unsigned reg : {0x00U, 0x60U, 0x6bU, 0x6eU, 0xadU,
                               0xb1U, 0x106U, 0x108U, 0x557U,
                               0x55dU, 0x582U, 0x6c0U, 0x6c2U,
                               0x982U, 0xcffU})
        assert(Tegra::NativeComputePlainRegister(reg));
    for (const unsigned reg : {0x45U, 0x46U, 0x47U, 0x48U,
                               0x6cU, 0x6dU, 0xaeU, 0xafU, 0xb0U,
                               0x107U, 0x6c3U, 0xe00U, 0xffffU})
        assert(!Tegra::NativeComputePlainRegister(reg));
    // A native burst to one plain register has last-value-wins semantics
    // for its entire span. No method trigger may be coalesced this way.
    std::array<unsigned, 4> burst{10, 11, 12, 13};
    unsigned sequential{};
    for (const auto word : burst) sequential=word;
    const unsigned collapsed=burst.back();
    assert(sequential==collapsed);
    assert(!Tegra::NativeComputePlainRegister(0x107U));
    // GPU semaphore report addresses use the original 57-bit register
    // composition, but the native GMMU maps at most 49 bits. A forged
    // high address must NEVER alias a lower mapped page via truncation.
    // The 16-byte timeout record is validated in full, not only its
    // first word. All failures happen before any memory-manager call.
    {
        constexpr std::uint64_t va_limit=std::uint64_t{1}<<49;
        using Tegra::NativeComputeSemaphoreSpanValid;
        static_assert(NativeComputeSemaphoreSpanValid(va_limit-4,4));
        static_assert(NativeComputeSemaphoreSpanValid(va_limit-16,16));
        static_assert(!NativeComputeSemaphoreSpanValid(va_limit-12,16));
        static_assert(!NativeComputeSemaphoreSpanValid(va_limit-3,4));
        static_assert(!NativeComputeSemaphoreSpanValid(va_limit,4));
        static_assert(!NativeComputeSemaphoreSpanValid(va_limit+0x1000,4));
        static_assert(!NativeComputeSemaphoreSpanValid(
            std::uint64_t{1}<<56,4));
        static_assert(!NativeComputeSemaphoreSpanValid(0,4));
        static_assert(!NativeComputeSemaphoreSpanValid(0x1001,4));
        static_assert(!NativeComputeSemaphoreSpanValid(0x1000,0));
        static_assert(!NativeComputeSemaphoreSpanValid(0x1000,8));
        static_assert(!NativeComputeSemaphoreSpanValid(0x1000,20));
        assert(NativeComputeSemaphoreSpanValid(0x1000,4));
        assert(NativeComputeSemaphoreSpanValid(0x1000,16));
    }
    // Native 0xC7C0 SET_REPORT_SEMAPHORE_D reductions are performed after
    // a real GPU fence, not by reusing the Switch 1 semaphore decoder.
    assert(Tegra::NativeComputeSemaphoreReduction(6,4,0)==10);
    assert(Tegra::NativeComputeSemaphoreReduction(6,4,1)==4);
    assert(Tegra::NativeComputeSemaphoreReduction(6,4,2)==6);
    assert(Tegra::NativeComputeSemaphoreReduction(6,4,3)==0);
    assert(Tegra::NativeComputeSemaphoreReduction(2,4,3)==3);
    assert(Tegra::NativeComputeSemaphoreReduction(6,4,4)==4);
    assert(Tegra::NativeComputeSemaphoreReduction(2,4,4)==1);
    assert(Tegra::NativeComputeSemaphoreReduction(0,4,4)==4);
    assert(Tegra::NativeComputeSemaphoreReduction(6,4,5)==4);
    assert(Tegra::NativeComputeSemaphoreReduction(6,4,6)==6);
    assert(Tegra::NativeComputeSemaphoreReduction(6,4,7)==2);
    // Decode the exact QMD3 compute resource description before hooking
    // an authenticated native pipeline. This does NOT run a shader.
    {
        auto d=EmptyGrid();
        d[8]=0x120;
        d[11]=1U<<30;
        d[12]=3;d[13]=4;d[14]=5;
        d[17]=0x200;
        d[18]=(8U<<16)|0x30U;
        d[19]=(2U<<16)|16U;
        d[20]=1;
        d[23]=0x80;
        d[48]=0x34567000;
        d[49]=1;
        d[50]=0x40;
        d[32]=0x12340000;
        d[33]=5|(4U<<19);
        const auto launch=Tegra::DecodeNativeComputeLaunch(d);
        assert(launch.has_value());
        assert(launch->code_base==0x134567000ULL);
        assert(launch->program_address==0x134567120ULL);
        assert((launch->grid==std::array<std::uint32_t,3>{3,4,5}));
        assert((launch->block==std::array<std::uint32_t,3>{8,16,2}));
        assert(launch->shared_bytes==0x200 && launch->local_pos_bytes==0x80);
        assert(launch->local_crs_bytes==0x40 && launch->linked_tsc);
        assert(launch->constant_buffers[0].enabled);
        assert(launch->constant_buffers[0].gpu_address==0x512340000ULL);
        assert(launch->constant_buffers[0].size==64);
        assert(!launch->constant_buffers[1].enabled);
        // Real QMD3 inactive banks may retain stale control/address words.
        // Those banks never enter descriptor binding, but enabling one must
        // restore the strict high-bit validation before any GPU access.
        d[35] |= 1U << 17;
        const auto dormant = Tegra::DecodeNativeComputeLaunch(d);
        assert(dormant && !dormant->constant_buffers[1].enabled);
        d[20] |= 1U << 1;
        assert(!Tegra::DecodeNativeComputeLaunch(d));
        d[20] &= ~(1U << 1);
        d[35] &= ~(1U << 17);
        // Native shader and only enabled constant-buffer ranges must be
        // mapped BEFORE any future Vulkan pipeline/resource submission.
        unsigned mapped_queries=0;
        auto all_mapped=[&](std::uint64_t address,std::size_t bytes) {
            ++mapped_queries;
            return (address==launch->program_address && bytes==16) ||
                   (address==launch->constant_buffers[0].gpu_address &&
                    bytes==launch->constant_buffers[0].size);
        };
        assert(Tegra::NativeComputeLaunchMapped(*launch,all_mapped));
        assert(mapped_queries==2);
        // A guest-provided QMD may put the first Ampere instruction on
        // the final 49-bit page boundary. A 16-byte fetch spanning the end
        // must reject without touching the live GPU page-table walker.
        auto invalid_launch=*launch;
        constexpr std::uint64_t limit = std::uint64_t{1} << 49;
        invalid_launch.program_address=limit-15;
        mapped_queries=0;
        assert(!Tegra::NativeComputeLaunchMapped(invalid_launch,
            [&](std::uint64_t,std::size_t) {
                ++mapped_queries; return true;
            }));
        assert(mapped_queries==0);
        // The exact final 16 bytes are a valid half-open mapped range.
        invalid_launch.program_address=limit-16;
        mapped_queries=0;
        assert(Tegra::NativeComputeLaunchMapped(invalid_launch,
            [&](std::uint64_t addr,std::size_t bytes) {
                ++mapped_queries;
                return addr==limit-16 ||
                    (addr==launch->constant_buffers[0].gpu_address &&
                     bytes==launch->constant_buffers[0].size);
            }));
        assert(mapped_queries==2);
        // Reject a forged CBUF range at the boundary before any lookup
        // of that CBUF, even if the memory callback would accept it.
        invalid_launch=*launch;
        invalid_launch.constant_buffers[0].gpu_address=limit-32;
        invalid_launch.constant_buffers[0].size=64;
        mapped_queries=0;
        assert(!Tegra::NativeComputeLaunchMapped(invalid_launch,
            [&](std::uint64_t,std::size_t) {
                ++mapped_queries; return true;
            }));
        assert(mapped_queries==0);
        // A forged null shader PC is never a valid guest program and must
        // reject before any GMMU page-table or Vulkan owner work.
        invalid_launch=*launch;
        invalid_launch.program_address=0;
        mapped_queries=0;
        assert(!Tegra::NativeComputeLaunchMapped(invalid_launch,
            [&](std::uint64_t,std::size_t) {
                ++mapped_queries; return true;
            }));
        assert(mapped_queries==0);
        // Enabled zero-length CBANK is mandatory metadata, not an absent
        // optional binding. Reject even when the mapper blindly says yes.
        invalid_launch=*launch;
        invalid_launch.constant_buffers[0].size=0;
        mapped_queries=0;
        assert(!Tegra::NativeComputeLaunchMapped(invalid_launch,
            [&](std::uint64_t,std::size_t) {
                ++mapped_queries; return true;
            }));
        assert(mapped_queries==0);
        // A null GPU backing for an enabled CBUF must never alias mapped
        // guest address zero or leak into the Vulkan uniform descriptor.
        invalid_launch=*launch;
        invalid_launch.constant_buffers[0].gpu_address=0;
        mapped_queries=0;
        assert(!Tegra::NativeComputeLaunchMapped(invalid_launch,
            [&](std::uint64_t,std::size_t) {
                ++mapped_queries; return true;
            }));
        assert(mapped_queries==0);
        // Disabled banks are deliberately ignored, irrespective of stale
        // metadata, while real enabled banks retain exact-span admission.
        invalid_launch=*launch;
        invalid_launch.constant_buffers[1].gpu_address=0;
        invalid_launch.constant_buffers[1].size=0;
        mapped_queries=0;
        assert(Tegra::NativeComputeLaunchMapped(invalid_launch,all_mapped));
        assert(mapped_queries==2);
        // Exceptions from a sparse GMMU reader happen before GPU submission.
        // Reject the launch as unmapped, without propagating into QMD
        // transaction poisoning or publishing any guest completion.
        mapped_queries=0;
        assert(!Tegra::NativeComputeLaunchMapped(*launch,
            [&](std::uint64_t,std::size_t) -> bool {
                ++mapped_queries;
                throw std::runtime_error("GMMU mapping snapshot invalidated");
            }));
        assert(mapped_queries==1);
        mapped_queries=0;
        assert(!Tegra::NativeComputeLaunchMapped(*launch,
            [&](std::uint64_t addr,std::size_t) -> bool {
                ++mapped_queries;
                if (addr==launch->constant_buffers[0].gpu_address)
                    throw std::runtime_error("CBUF sparse remap");
                return true;
            }));
        assert(mapped_queries==2);
        mapped_queries=0;
        assert(!Tegra::NativeComputeLaunchMapped(
            *launch,[&](std::uint64_t address,std::size_t) {
                ++mapped_queries;
                return address!=launch->program_address;
            }));
        assert(mapped_queries==1);
        mapped_queries=0;
        assert(!Tegra::NativeComputeLaunchMapped(
            *launch,[&](std::uint64_t address,std::size_t) {
                ++mapped_queries;
                return address!=launch->constant_buffers[0].gpu_address;
            }));
        assert(mapped_queries==2);
        // Native Ampere uses 49-bit QMD GPU VAs, including high CBUF
        // address bits beyond the Switch 1/Maxwell 40-bit allocation.
        d[33]|=1U<<8;
        const auto wide_cbuf=Tegra::DecodeNativeComputeLaunch(d);
        assert(wide_cbuf &&
               wide_cbuf->constant_buffers[0].gpu_address==
                   ((std::uint64_t{0x105}<<32)|0x12340000ULL));
        d[33]|=1U<<17;
        assert(!Tegra::DecodeNativeComputeLaunch(d));
        d[33]&=~((1U<<8)|(1U<<17));
        // Half-open QMD CBUF ranges may end at exactly 2^49. The
        // final byte is still mapped; one 16-byte unit beyond must fail.
        d[32]=0xffffffc0U;
        d[33]=0x1ffffU|(4U<<19);
        const auto exact_end=Tegra::DecodeNativeComputeLaunch(d);
        assert(exact_end && exact_end->constant_buffers[0].enabled);
        assert(exact_end->constant_buffers[0].gpu_address==
               ((std::uint64_t{1}<<49)-64));
        assert(exact_end->constant_buffers[0].size==64);
        d[32]=0xffffffd0U;
        assert(!Tegra::DecodeNativeComputeLaunch(d));
        // An enabled CBUF near the 49-bit limit may never wrap its size.
        d[32]=0xfffffff0U;
        assert(!Tegra::DecodeNativeComputeLaunch(d));
        d[32]=0x12340000U;
        d[33]=5U|(4U<<19);
        // Local memory allocations have 24 significant bits, unlike
        // the older 20-bit mask that truncated native Ampere QMD3.
        d[23]=0x100080;
        d[50]=0x100040;
        const auto widened=Tegra::DecodeNativeComputeLaunch(d);
        assert(widened && widened->local_pos_bytes==0x100080 &&
               widened->local_crs_bytes==0x100040);
        d[12]=0;
        assert(!Tegra::DecodeNativeComputeLaunch(d));
        d[12]=3;d[18]=0x30;
        assert(!Tegra::DecodeNativeComputeLaunch(d));
    }
    // The three Ampere completion slots must all be delivered, not only
    // the two legacy slots. They are validated before any side effect.
    {
        Fixture f;auto d=EmptyGrid();
        SetRelease(d,24,0x1000,7);
        SetRelease(d,28,0x2000,9);
        SetRelease(d,52,0x3000,11,true);
        f.descriptors[0x20000]=d;
        assert(f.signal(0x20000,3).empty());
        assert(f.released.size()==3);
        assert(std::get<0>(f.released[2])==0x3000);
        assert(std::get<1>(f.released[2])==11);
        assert((std::get<2>(f.released[2])&(1u<<26))!=0);
        assert(f.dispatched==0); // zero grid; no fake compute shader launch
    }
    // Native PCAS action 0/1 is a protocol no-op, not a QMD registration.
    // More than 4096 unique no-op addresses must not exhaust the
    // process-scoped scheduler and block a valid first Compute QMD.
    {
        Fixture f;
        for (Address i = 0; i < 5000; ++i) {
            const Address address = 0x100000ULL + (i << 8);
            assert(f.signal(address, 0).empty());
            assert(f.signal(address, 1).empty());
            // Invalid method codes are rejected before they can insert
            // an empty per-address state or consume the cache quota.
            assert(f.signal(address, 4) == "unsupported PCAS action");
            assert(f.signal(address, 15) == "unsupported PCAS action");
        }
        auto valid = EmptyGrid();
        SetRelease(valid, 24, 0x8000, 7);
        f.descriptors[0x80000] = valid;
        assert(f.signal(0x80000, 3).empty());
        assert(f.dispatched == 0 && f.released.size() == 1);
        assert(std::get<0>(f.released[0]) == 0x8000);
        // A valid dependency update must still create and retain state.
        auto waiting = EmptyGrid(1);
        SetRelease(waiting, 24, 0x8100, 9);
        f.descriptors[0x81000] = waiting;
        assert(f.signal(0x81000, 3).empty());
        assert(f.released.size() == 1);
        assert(f.signal(0x81000, 7).empty());
        assert(f.released.size() == 2);
    }
    // Invalid guest QMD addresses/headers must not consume the 4096-entry
    // quota. A real QMD arriving afterwards must still launch normally.
    {
        Fixture f;
        auto invalid = EmptyGrid();
        invalid[18] = 0x20;
        for (Address i = 0; i < 4200; ++i) {
            const Address address = 0x2000000ULL + (i << 8);
            assert(f.signal(address, 3) == "unmapped QMD");
            f.descriptors[address] = invalid;
            assert(f.signal(address, 3) == "unsupported QMD version or queue");
            // Later structural failures also must not leave a brand-new
            // entry in the process map after a rejected first dispatch.
            auto dependent = EmptyGrid();
            dependent[16] = 1U << 5;
            f.descriptors[address] = dependent;
            assert(f.signal(address, 3) == "second dependent QMD unsupported");
            auto release = EmptyGrid();
            SetRelease(release, 24, 0x8900, 1);
            release[25] |= 1U << 29; // 64-bit payload slot skipped, no release
            f.descriptors[address] = release;
            assert(f.signal(address, 3) == "unsupported QMD release format");
            f.descriptors.erase(address);
        }
        auto valid = EmptyGrid();
        SetRelease(valid, 24, 0x8300, 17);
        f.descriptors[0x90000] = valid;
        assert(f.signal(0x90000, 3).empty());
        assert(f.released.size() == 1 && std::get<0>(f.released[0]) == 0x8300);
    }
    // P2.3: a rejected over-decrement must not become a persistent negative
    // count. A later positive PCAS update cannot authorize an early release.
    {
        Fixture f;
        constexpr Address address = 0x40500;
        auto qmd = EmptyGrid(1);
        SetRelease(qmd, 24, 0x4500, 23);
        f.descriptors[address] = qmd;
        assert(f.signal(address, 3).empty());
        assert(f.released.empty());
        assert(f.signal(address, 7U | (1U << 14)) == "QMD dependency underflow");
        assert(f.released.empty());
        assert(f.signal(address, 12).empty());
        assert(f.released.empty()); // still waiting for TWO real decrements
        assert(f.signal(address, 7).empty());
        assert(f.released.empty());
        assert(f.signal(address, 7).empty());
        assert(f.released.size() == 1 &&
               std::get<0>(f.released[0]) == 0x4500);
    }
    // Cross-channel decrements may arrive before the descriptor is loaded.
    // If the initial declared count is too small, preserve those deferred
    // signals for a corrected/reloaded descriptor instead of silently
    // consuming them on the rejected load.
    {
        Fixture f;
        constexpr Address address = 0x40600;
        auto qmd = EmptyGrid(1);
        SetRelease(qmd, 24, 0x4600, 24);
        f.descriptors[address] = qmd;
        assert(f.signal(address, 7).empty());
        assert(f.signal(address, 7).empty());
        assert(f.signal(address, 3) == "QMD dependency underflow");
        assert(f.released.empty());
        f.descriptors[address] = EmptyGrid(2);
        SetRelease(f.descriptors[address], 24, 0x4600, 24);
        assert(f.signal(address, 3).empty());
        assert(f.released.size() == 1 &&
               std::get<0>(f.released[0]) == 0x4600);
    }
    // A compute queue may decrement another channel's QMD after its launch
    // record arrives. An early decrement must be retained for the same title.
    {
        Fixture f;auto d=EmptyGrid(2);SetRelease(d,52,0x4040,3);
        f.descriptors[0x40000]=d;
        assert(f.signal(0x40000,3).empty());
        assert(f.released.empty());
        assert(f.signal(0x40000,7).empty());
        assert(f.released.empty());
        assert(f.signal(0x40000,7).empty());
        assert(f.released.size()==1);
        assert(f.signal(0x40000,7).empty());
        assert(f.released.size()==1); // no duplicate completion
    }
    {
        Fixture f;auto d=EmptyGrid(1);SetRelease(d,24,0x9000,2);
        f.descriptors[0x10000]=d;
        assert(f.signal(0x10000,7).empty()); // arrives on another channel first
        assert(f.released.empty());
        assert(f.signal(0x10000,3).empty());
        assert(f.released.size()==1);
        // An independent GPU process must never observe the other title's
        // prior cached descriptor or deferred dependency.
        Fixture next;
        assert(next.signal(0x10000,2)=="unmapped QMD");
        assert(next.released.empty());
    }
    // A nonempty grid is never marked successful without native dispatch.
    {
        Fixture f;auto d=EmptyGrid();
        d[12]=1;d[13]=1;d[14]=1;
        SetRelease(d,52,0x7000,17);
        f.descriptors[0x70000]=d;
        f.allow_dispatch=false;
        assert(f.signal(0x70000,3)=="native shader dispatch required");
        assert(f.dispatched==1);
        assert(f.released.empty()); // rejected shader must not fake GPU fence
        f.allow_dispatch=true;
        assert(f.signal(0x70000,2).empty()); // retry genuine dispatch
        assert(f.dispatched==2);
        assert(f.released.size()==1);
    }
    // If a later semaphore cannot be queued, the previously queued slots
    // must not be repeated; the compute program must not run twice either.
    {
        Fixture f;auto d=EmptyGrid();
        d[12]=1;d[13]=1;d[14]=1;
        SetRelease(d,24,0x1111,5,true);
        SetRelease(d,28,0x2222,7);
        SetRelease(d,52,0x3333,11);
        f.descriptors[0x88800]=d;
        f.transient_release_failures[0x2222]=1;
        assert(f.signal(0x88800,3)=="unmapped QMD release");
        assert(f.dispatched==1);
        assert(f.released.size()==1);
        assert(std::get<0>(f.released[0])==0x1111);
        assert(f.signal(0x88800,2).empty());
        assert(f.dispatched==1);
        assert(f.released.size()==3);
        assert(std::get<0>(f.released[1])==0x2222);
        assert(std::get<0>(f.released[2])==0x3333);
        assert(f.signal(0x88800,2).empty());
        assert(f.dispatched==1 && f.released.size()==3);
    }
    // An already accepted compute dispatch must retain its original
    // descriptor if the guest mutates or unmaps the QMD before a failed
    // release is retried. Re-reading would complete the wrong transaction.
    {
        Fixture f;auto d=EmptyGrid();
        d[12]=1;d[13]=1;d[14]=1;
        SetRelease(d,24,0x1100,10,true);
        SetRelease(d,28,0x2200,20);
        f.descriptors[0x88000]=d;
        f.transient_release_failures[0x2200]=1;
        assert(f.signal(0x88000,3)=="unmapped QMD release");
        assert(f.dispatched==1 && f.released.size()==1);
        // The same QMD address now holds another program and semaphores.
        auto replacement=d;
        replacement[48]=0x9000;
        SetRelease(replacement,24,0x3300,30,true);
        SetRelease(replacement,28,0x4400,40);
        f.descriptors[0x88000]=replacement;
        assert(f.signal(0x88000,2).empty());
        assert(f.dispatched==1 && f.released.size()==2);
        assert(std::get<0>(f.released[0])==0x1100);
        assert(std::get<0>(f.released[1])==0x2200);
        assert(std::get<1>(f.released[1])==20);
        // A fresh, distinct action 3 may legitimately consume the replacement.
        assert(f.signal(0x88000,3).empty());
        assert(f.dispatched==2 && f.released.size()==4);
        assert(std::get<0>(f.released[2])==0x3300);
        assert(std::get<0>(f.released[3])==0x4400);
    }
    // Descriptor backing may be unmapped after dispatch; a retry still
    // finalizes from the admitted snapshot rather than reading freed pages.
    {
        Fixture f;auto d=EmptyGrid();
        d[12]=1;d[13]=1;d[14]=1;
        SetRelease(d,24,0x5100,1);
        SetRelease(d,28,0x5200,2);
        f.descriptors[0x89000]=d;
        f.transient_release_failures[0x5200]=1;
        assert(f.signal(0x89000,3)=="unmapped QMD release");
        f.descriptors.erase(0x89000);
        assert(f.signal(0x89000,2).empty());
        assert(f.released.size()==2 && f.dispatched==1);
    }
    // Empty grids need the same retry protection without a shader dispatch.
    {
        Fixture f;auto d=EmptyGrid();
        SetRelease(d,24,0x5555,5);
        f.descriptors[0x99900]=d;
        f.transient_release_failures[0x5555]=1;
        assert(f.signal(0x99900,3)=="unmapped QMD release");
        assert(f.released.empty() && f.dispatched==0);
        assert(f.signal(0x99900,2).empty());
        assert(f.released.size()==1 && f.dispatched==0);
    }
    // A reloaded launch cannot reset already accepted semaphores while a
    // completion transaction still needs a retry.
    {
        Fixture f;auto d=EmptyGrid();
        d[12]=1;d[13]=1;d[14]=1;
        SetRelease(d,24,0x1111,1,true);
        SetRelease(d,28,0x2222,2);
        f.descriptors[0xa2000]=d;
        f.transient_release_failures[0x2222]=1;
        assert(f.signal(0xa2000,3)=="unmapped QMD release");
        assert(f.released.size()==1 && f.dispatched==1);
        assert(f.signal(0xa2000,3)=="QMD reload during pending release");
        assert(f.released.size()==1 && f.dispatched==1);
        assert(f.signal(0xa2000,2).empty());
        assert(f.released.size()==2 && f.dispatched==1);
        // Once finished, a new, genuine action 3 may reuse the QMD VA.
        assert(f.signal(0xa2000,3).empty());
        assert(f.released.size()==4 && f.dispatched==2);
    }
    // Bad dependent actions are rejected BEFORE submitting a shader or
    // publishing a release, rather than after irreversible guest writes.
    {
        Fixture f;auto d=EmptyGrid();
        d[12]=1;d[13]=1;d[14]=1;
        d[16]=1|(7u<<1); // unsupported primary dependent action
        SetRelease(d,24,0xabc0,9);
        f.descriptors[0xb2000]=d;
        assert(f.signal(0xb2000,3)=="unsupported dependent QMD action");
        assert(f.released.empty() && f.dispatched==0);
        d[16]=1|(4u<<1)|(1u<<5); // second dependent is unsupported
        f.descriptors[0xb3000]=d;
        assert(f.signal(0xb3000,3)=="second dependent QMD unsupported");
        assert(f.released.empty() && f.dispatched==0);
    }
    // Malformed QMDs fail before any guest semaphore is released.
    {
        Fixture f;auto d=EmptyGrid();d[18]=0x20;
        f.descriptors[0xa0000]=d;
        assert(f.signal(0xa0000,3)=="unsupported QMD version or queue");
        assert(f.released.empty());
    }
    {
        Fixture f;auto d=EmptyGrid();SetRelease(d,24,0x1234,2);
        d[25]|=1u<<29; // 64-bit payload slot skipped, no release
        f.descriptors[0xb0000]=d;
        assert(f.signal(0xb0000,3)=="unsupported QMD release format");
        assert(f.released.empty());
    }
    // P2.3: filling the real process scheduler with unresolved QMDs must
    // refuse the LAST dependent-state reservation before dispatching the
    // parent or publishing any of its release semaphores. The old scheduler
    // accepted the parent, then failed to allocate the dependent and lost
    // the wakeup forever.
    {
        Fixture f;
        for (Address i = 0; i < 4095; ++i) {
            const Address blocked = 0x10000000ULL + (i << 8);
            assert(f.signal(blocked, 7).empty());
        }
        constexpr Address parent = 0x70000000ULL;
        constexpr Address child = 0x71000000ULL;
        auto qmd = EmptyGrid();
        qmd[12] = qmd[13] = qmd[14] = 1;
        qmd[15] = static_cast<std::uint32_t>(child >> 8);
        qmd[16] = 1 | (4U << 1);
        SetRelease(qmd, 24, 0x7200, 31);
        f.descriptors[parent] = qmd;
        assert(f.signal(parent, 3) == "QMD cache limit");
        assert(f.dispatched == 0 && f.released.empty());
        // A second attempt cannot complete the parent with a lost child.
        assert(f.signal(parent, 2) == "QMD cache limit");
        assert(f.dispatched == 0 && f.released.empty());
    }
    // A dependent QMD decremented from a preceding completion is scheduled
    // only on receipt of the matching second-channel launch.
    {
        Fixture f;auto first=EmptyGrid(),second=EmptyGrid(1);
        first[15]=0xd0000>>8;first[16]=1|(4u<<1);
        SetRelease(second,52,0xdead,5);
        f.descriptors[0xc0000]=first;f.descriptors[0xd0000]=second;
        assert(f.signal(0xd0000,3).empty());
        assert(f.released.empty());
        assert(f.signal(0xc0000,3).empty());
        assert(f.released.size()==1);
        assert(std::get<0>(f.released[0])==0xdead);
    }
    // Native inline QMDs use the full 49-bit GPU VA space. A QMD above
    // the 32-bit PCAS-word range must remain address-distinct, and its
    // completed semaphore cannot be confused with a low-40-bit alias.
    {
        Fixture f;
        constexpr Address upper = 0x10100020000ULL;
        constexpr Address lower = 0x100020000ULL;
        auto high = EmptyGrid();
        high[12]=1; high[13]=1; high[14]=1;
        SetRelease(high,24,0x2000,14);
        auto low = EmptyGrid();
        SetRelease(low,24,0x3000,15);
        f.descriptors[upper] = high;
        f.descriptors[lower] = low;
        assert(f.signal(upper,3).empty());
        assert(f.dispatched==1 && f.released.size()==1 &&
               std::get<0>(f.released[0])==0x2000);
        assert(f.signal(lower,3).empty());
        assert(f.dispatched==1 && f.released.size()==2 &&
               std::get<0>(f.released[1])==0x3000);
    }
    // EglantinePS5 current main (Orbitals #400): an undecodable release slot
    // is skipped; the shader, the other release slots and the dependent QMD
    // still run.
    {
        Fixture f;
        constexpr Address first = 0x1b19635400ULL;
        constexpr Address second = 0x1b19635500ULL;
        auto qmd = EmptyGrid();
        qmd[12] = qmd[13] = qmd[14] = 1;
        SetRelease(qmd, 24, 0x1b18871010ULL, 6);
        SetRelease(qmd, 52, 0x1b18871020ULL, 7);
        qmd[53] |= 1U << 29; // 64-bit payload: undecodable release slot
        qmd[15] = static_cast<Word>(second >> 8);
        qmd[16] = 1 | (1U << 1); // increment child once
        auto child = EmptyGrid();
        SetRelease(child, 24, 0x1b18871030ULL, 8);
        f.descriptors[first] = qmd;
        f.descriptors[second] = child;
        unsigned skipped_calls{};
        Address skipped_address{};
        std::size_t skipped_slot{};
        Word skipped_word{};
        f.qmd.skipped_release = [&](Address address, std::size_t slot,
                                    std::span<const Word, 4> words) {
            ++skipped_calls;
            skipped_address = address;
            skipped_slot = slot;
            skipped_word = words[1];
        };
        assert(f.signal(first, 3) == "unsupported QMD release format");
        assert(f.dispatched == 1);
        assert(f.released.size() == 2);
        assert(std::get<0>(f.released[0]) == 0x1b18871010ULL);
        assert(std::get<1>(f.released[0]) == 6);
        assert(std::get<0>(f.released[1]) == 0x1b18871030ULL);
        assert(std::get<1>(f.released[1]) == 8);
        assert(skipped_calls == 1 && skipped_address == first &&
               skipped_slot == 2 && skipped_word == qmd[53]);
        // Retrying a completed QMD does not dispatch or skip-release again.
        assert(f.signal(first, 2).empty());
        assert(skipped_calls == 1 && f.released.size() == 2 && f.dispatched == 1);
    }
    // Timestamped four-word release plus signed MAX reduction with the
    // non-blocking interrupt bit and an ordinary one-word release.
    {
        Fixture f;
        constexpr Address address = 0x1d0000;
        auto d = EmptyGrid();
        d[24] = 0x1000;
        d[25] = 1U << 23; // four-word release: payload + timestamp
        d[26] = 1;
        SetRelease(d, 28, 0x1010, 2);
        d[29] = (1U << 30) | (1U << 27) | (1U << 26) | (1U << 24) |
                (1U << 23) | (2U << 20); // signed MAX reduction, interrupt
        d[30] = 2;
        SetRelease(d, 52, 0x1020, 3);
        f.descriptors[address] = d;
        assert(f.signal(address, 3).empty());
        assert(f.released.size() == 3);
        assert(std::get<0>(f.released[0]) == 0x1000 &&
               std::get<2>(f.released[0]) == d[25]);
        assert(std::get<0>(f.released[1]) == 0x1010 &&
               std::get<2>(f.released[1]) == d[29]);
        assert(std::get<0>(f.released[2]) == 0x1020 &&
               std::get<2>(f.released[2]) == d[53]);
    }
    return 0;
}
