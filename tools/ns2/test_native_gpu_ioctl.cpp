// SPDX-License-Identifier: GPL-3.0-or-later
// Strict synthetic NVDRV reply fixtures. Tests the exact helper used by
// the experimental nvhost_ctrl_gpu.cpp owner; no physical host GPU needed.
#include <array>
#include <cassert>
#include <cstring>
#include <cstdint>
#include <limits>
#include <span>
#include <iostream>
#include "core/hle/service/nvdrv/devices/native_characteristics_ioctl.h"

using namespace Service::Nvidia::Devices;
static u32 le32(const u8* p) {
    return u32{p[0]} | (u32{p[1]}<<8) | (u32{p[2]}<<16) | (u32{p[3]}<<24);
}
static u64 le64(const u8* p) {
    return u64{le32(p)} | (u64{le32(p+4)}<<32);
}
int main() {
    std::array<u8, 0xa0> legacy{};
    legacy[0x28]=0x00; legacy[0x29]=0x10;
    legacy[0x34]=0x00; legacy[0x35]=0x00; legacy[0x36]=0x03;
    legacy[0x08]=0xa1; legacy[0x0c]=1; legacy[0x38]=1;
    legacy[0x44]=0x80; legacy[0x48]=40; legacy[0x50]=0x55;
    for (const auto [raw,size,sm,channel] :
         {std::array<u32,4>{0xc0e04705,0xd0,0x808,0x20},
          std::array<u32,4>{0xc0e84705,0xd8,0x808,0x20}}) {
        std::array<u8, 0x110> input{},output{},inline_output{};
        input.fill(0xab);output.fill(0xcd);inline_output.fill(0xef);
        const auto packet_size=size+0x10;
        auto st=WriteNativeCharacteristicsIoctlReply(raw,
            std::span<const u8>(input.data(),packet_size),
            std::span<u8>(output.data(),packet_size+2),
            std::span<u8>(inline_output.data(),size+2),legacy);
        assert(st==NativeCharacteristicsIoctlStatus::Success);
        assert(le64(output.data())==size);
        assert(le32(output.data()+0x10)==0x170);
        assert(le32(output.data()+0x14)==0xe);
        assert(le32(output.data()+0x10+0x3c)==sm);
        const bool extended = size == 0xd8;
        assert(le32(output.data()+0x10+0x40)==(extended ? 0x806U : sm));
        assert(le32(output.data()+0x10+0x44)==(extended ? 0x60U : 0x80U));
        assert(le32(output.data()+0x10+0x0c)==1);
        assert(le32(output.data()+0x10+0x98)==(extended ? 1U : 0U));
        // OunceVK requires consistent topology and independent Q3c/Q40.
        assert(le32(inline_output.data()+0x0c)==1);
        assert(le32(inline_output.data()+0x98)==(extended ? 1U : 0U));
        assert(le32(inline_output.data()+0x20)==6);
        assert(le32(inline_output.data()+0x38)==1);
        assert(le32(inline_output.data()+0x08)==0xa1);
        assert(inline_output[0x48]==40);
        // OunceVK import_as rejects nonzero legacy big-page capability words.
        assert(le32(output.data()+0x10+0x28)==0);
        assert(le32(output.data()+0x10+0x34)==0);
        assert(le32(inline_output.data()+0x28)==0);
        assert(le32(inline_output.data()+0x34)==0);
        // Never publish NS1 Maxwell engine classes in native GPU replies.
        assert(le32(output.data()+0x10+0x5c)==0xc797);
        assert(le32(output.data()+0x10+0x60)==0xc7c0);
        assert(le32(output.data()+0x10+0x64)==(extended ? 0xc76fU : 0xc56fU));
        assert(le32(output.data()+0x10+0x6c)==0xc7b5);
        assert((le64(output.data()+0x10+0x50)&((1ULL<<8)|(1ULL<<22)))==
               ((1ULL<<8)|(1ULL<<22)));
        // SDK 0x84f390b0 copies reply+0x50 to adapter+0x168 and the bind
        // gate 0x84f39c80 tests adapter+0x169 bit 0 = flags bit 8.
        assert((inline_output[0x51]&1U)==1U);
        assert(le32(output.data()+0x10+0xb4)==64);
        // GA10F preemption modes: graphics WFI|GFXP at 0xb8, compute
        // WFI|CTA|CILP at 0xbc; the rest of the tail stays zero.
        assert(le32(output.data()+0x10+0xb8)==3);
        assert(le32(output.data()+0x10+0xbc)==7);
        assert(le32(inline_output.data()+0xb8)==3);
        assert(le32(inline_output.data()+0xbc)==7);
        for (size_t off=0xc0; off<size; ++off) {
            assert(output[0x10+off]==0);
            assert(inline_output[off]==0);
        }
        // SDK 0x84f39da0 (after 0x84f390b0 maps reply+0x70 -> adapter+0x14c
        // and reply+0x76 -> adapter+0x140) requires the GPU level >= 0x1f and
        // the channel level >= 0x20 for the 0xD0 and 0xD8 replies alike.
        assert((le32(output.data()+0x10+0x70)&0xffffU)==0x1fU);
        assert((le32(output.data()+0x10+0x72)&0xffffU)==0xbU);
        assert((le32(output.data()+0x10+0x76)&0xffffU)==channel);
        assert(channel==0x20);
        // OunceVK f5afcd27 native_channel_open and the MKW SDK bind gate
        // both check these interface floors before allocation ioctls.
        const auto channel_admitted = [](const u8* q) {
            return (le32(q+0x70)&0xffffU)>=0x1f &&
                   (le32(q+0x72)&0xffffU)>=0xb &&
                   (le32(q+0x76)&0xffffU)>=0x20 &&
                   (le64(q+0x50)&(1ULL<<8))!=0;
        };
        assert(channel_admitted(inline_output.data()));
        {
            auto old = inline_output;
            old[0x70]=0x1e;
            assert(!channel_admitted(old.data()));
            old[0x70]=0x1f;
            assert(channel_admitted(old.data()));
            old[0x76]=0x1f;
            assert(!channel_admitted(old.data()));
            old[0x76]=0x20;
            assert(channel_admitted(old.data()));
        }
        assert(std::memcmp(output.data()+0x10,inline_output.data(),size)==0);
        assert(output[packet_size]==0xcd && output[packet_size+1]==0xcd);
        assert(inline_output[size]==0xef && inline_output[size+1]==0xef);
        // Explicit model-808 selection must preserve the extended Q40 ABI.
        assert(ApplyNativeGpuProfile(std::span<u8>(inline_output.data(),size),0x808));
        assert(le32(inline_output.data()+0x3c)==0x808);
        assert(le32(inline_output.data()+0x40)==(extended ? 0x806U : 0x808U));
        assert(channel_admitted(inline_output.data()));
        assert((le32(inline_output.data()+0x76)&0xffffU)==0x20U);
        auto profile_807 = inline_output;
        assert(ApplyNativeGpuProfile(std::span<u8>(profile_807.data(),size),0x807));
        assert((le32(profile_807.data()+0x76)&0xffffU)==0x1dU);
        assert(!channel_admitted(profile_807.data()));
        // Truncated in/out/inline buffers: reject WITHOUT mutating outputs.
        for(int which=0;which<3;++which){
            output.fill(0xcd);inline_output.fill(0xef);
            const auto ib=which==0?packet_size-1:packet_size;
            const auto ob=which==1?packet_size-1:packet_size;
            const auto il=which==2?size-1:size;
            st=WriteNativeCharacteristicsIoctlReply(raw,
                std::span<const u8>(input.data(),ib),
                std::span<u8>(output.data(),ob),
                std::span<u8>(inline_output.data(),il),legacy);
            assert(st==NativeCharacteristicsIoctlStatus::BadParameter);
            assert(output[0]==0xcd && inline_output[0]==0xef);
        }
        output.fill(0xcd);inline_output.fill(0xef);
        st=WriteNativeCharacteristicsIoctlReply(0xc0a04705,
            input,output,inline_output,legacy);
        assert(st==NativeCharacteristicsIoctlStatus::NotNative);
        assert(output[0]==0xcd && inline_output[0]==0xef);
    }
    std::cout<<"NS2 native GPU ioctl packet validation: PASS\n";
}
