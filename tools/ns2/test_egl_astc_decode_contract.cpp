// SPDX-License-Identifier: GPL-3.0-or-later
#include <array>
#include <cassert>
#include <span>
#include <cstdint>
#include <limits>
#include <vector>
#include "video_core/renderer_vulkan/ns2_astc_decode_preflight.h"
#include "video_core/renderer_vulkan/astc_layer_batches.h"
using Eden::NS2::Eglantine::AstcMipSlice;
using Eden::NS2::Eglantine::PreflightAstcLayerDecode;
// Dense admission and compact staging now execute the same sequence predicate.
static void CheckMipSequence() {
    using Vulkan::Astc::ValidMipSequence;
    struct Mip { std::uint64_t buffer_offset; std::int32_t level; };
    const std::array<Mip,3> mips{{{0,0},{256,1},{512,2}}};
    assert(ValidMipSequence(mips,3));
    assert(!ValidMipSequence(mips,2));
    assert(!ValidMipSequence(mips,0));
    assert(!ValidMipSequence(mips,17));
    auto bad=mips;
    bad[0].level=-1; assert(!ValidMipSequence(bad,3));
    bad=mips; bad[0].buffer_offset=16; assert(!ValidMipSequence(bad,3));
    bad=mips; bad[2].buffer_offset=256; assert(!ValidMipSequence(bad,3));
    bad=mips; bad[2].buffer_offset=128; assert(!ValidMipSequence(bad,3));
    bad=mips; bad[2].buffer_offset=513; assert(!ValidMipSequence(bad,3));
    bad=mips; bad[2].level=1; assert(!ValidMipSequence(bad,3));
    assert(!ValidMipSequence(std::span<const Mip>{},1));
    std::array<Mip,16> all{};
    for (unsigned i=0;i<16;++i) all[i]={16ull*i,static_cast<int>(i)};
    assert(ValidMipSequence(all,16));
    const std::array<std::uint32_t,2> layers{0,2};
    const std::array<AstcMipSlice,3> partial{{{0,0},{256,1},{512,2}}};
    assert(PreflightAstcLayerDecode(3,3,1024,2048,layers,partial));
    assert(!PreflightAstcLayerDecode(3,3,512,1024,layers,partial));
    assert(!PreflightAstcLayerDecode(3,3,1024,1024,layers,partial));
    auto invalid=partial; invalid[2].buffer_offset=256;
    assert(!PreflightAstcLayerDecode(3,3,1024,2048,layers,invalid));
}

// The tested owner is the same header used by both Vulkan compute TUs.
static void CheckBoundedAstcGroups() {
    using Vulkan::Astc::PlanLayers;
    auto p = PlanLayers(256, 5*1024, 8192, 1024, 256, 5, 2048, 256, 65535);
    assert(p && p->batch_layers == 2 && p->Count(4)==1 && p->Offset(2)==2560 && p->Range(4)==768);
    auto one = PlanLayers(0, 1024, 2048, 0, 256, 1, 768, 256, 1);
    assert(one && one->Range(0)==768);
    assert(!PlanLayers(0,1024,1024,0,0,1,512,256,1));
    assert(!PlanLayers(0,4096,4095,1024,0,4,4096,256,4));
    assert(!PlanLayers(0,4097,4097,1024,0,4,4096,256,4));
    assert(!PlanLayers(0,4096,4096,1024,0,4,4096,0,4));
    assert(!PlanLayers(UINT64_MAX-100,1024,1024,0,0,1,1024,1,1));
    assert(!PlanLayers(0,UINT64_C(1)<<32,UINT64_C(1)<<32,0,0,1,UINT64_MAX,256,1));
    assert(!PlanLayers(0,5*384,5*384,384,0,5,384,256,1));
    // Dirty-layer staging packs only the requested layers, with one dispatch per layer.
    auto partial = PlanLayers(256,12288,12288,4096,256,3,4096,256,1);
    assert(partial && partial->batch_layers==1 && partial->Count(2)==1);
    assert(partial->Offset(0)==512 && partial->Offset(2)==8704 && partial->Range(2)==3840);
    assert(!PlanLayers(257,12288,12288,4096,256,3,4096,256,1));
    assert(!PlanLayers(256,12288,12287,4096,256,3,4096,256,1));
    assert(!PlanLayers(256,12288,12288,4096,256,3,2048,256,1));
    auto align = PlanLayers(0,5*384,5*384,384,0,5,1024,256,5);
    assert(align && align->batch_layers==2 && align->Offset(4)==1536);
    for (unsigned stride=16;stride<=1024;stride+=16) for(unsigned layers=1;layers<=32;layers++)
      for(unsigned mip=0;mip<stride;mip+=16) for(unsigned lim=256;lim<=2048;lim+=256) {
        auto q=PlanLayers(256, stride*layers, stride*layers, stride, mip, layers, lim, 256, 7);
        if(!q) continue;
        unsigned n=0;
        while(n<layers) { auto c=q->Count(n); assert(c>0 && c<=7 && q->Offset(n)%256==0 && q->Range(n)<=lim && q->Offset(n)+q->Range(n)<=256+stride*layers); n+=c; }
        assert(n==layers);
      }
}

int main() {
    CheckMipSequence();
    CheckBoundedAstcGroups();
    const std::vector<std::uint32_t> layers{0,3,20,42,67};
    const std::vector<AstcMipSlice> mips{{0,0},{4096,1},{8192,2}};
    assert(PreflightAstcLayerDecode(68,3,21ULL<<20,5ULL*(21ULL<<20),layers,mips));
    assert(!PreflightAstcLayerDecode(68,3,21ULL<<20,4ULL*(21ULL<<20),layers,mips));
    assert(!PreflightAstcLayerDecode(68,3,0,5ULL*(21ULL<<20),layers,mips));
    assert(!PreflightAstcLayerDecode(68,0,21ULL<<20,5ULL*(21ULL<<20),layers,mips));
    assert(!PreflightAstcLayerDecode(68,3,21ULL<<20,5ULL*(21ULL<<20),
                                   std::vector<std::uint32_t>{0,0},mips));
    assert(!PreflightAstcLayerDecode(68,3,21ULL<<20,5ULL*(21ULL<<20),
                                   std::vector<std::uint32_t>{68},mips));
    assert(!PreflightAstcLayerDecode(68,3,21ULL<<20,5ULL*(21ULL<<20),layers,
                                   std::vector<AstcMipSlice>{{21ULL<<20,0}}));
    assert(!PreflightAstcLayerDecode(68,3,21ULL<<20,5ULL*(21ULL<<20),layers,
                                   std::vector<AstcMipSlice>{{0,0},{1,0}}));
    assert(!PreflightAstcLayerDecode(68,3,21ULL<<20,5ULL*(21ULL<<20),layers,
                                   std::vector<AstcMipSlice>{{4096,1}}));
    assert(!PreflightAstcLayerDecode(68,3,21ULL<<20,5ULL*(21ULL<<20),layers,
                                   std::vector<AstcMipSlice>{{1024,0}}));
    // Dirty layer completion is whole-chain: missing or misordered mips
    // must not reach the Vulkan decoder.
    for (const auto& invalid : std::vector<std::vector<AstcMipSlice>>{
             {{0,0},{4096,1}},
             {{0,0},{8192,2},{4096,1}},
             {{0,0},{8192,1},{4096,2}},
             {{0,0},{4096,1},{4096,2}},
             {{0,0},{4097,1},{8192,2}}}) {
        assert(!PreflightAstcLayerDecode(68,3,21ULL<<20,5ULL*(21ULL<<20),layers,invalid));
    }
    assert(!PreflightAstcLayerDecode(68,3,8193,5ULL*8193,layers,mips));
    assert(PreflightAstcLayerDecode(68,3,8208,5ULL*8208,layers,mips));
    assert(PreflightAstcLayerDecode(68,1,16,5ULL*16,layers,
                                  std::vector<AstcMipSlice>{{0,0}}));
    assert(!PreflightAstcLayerDecode(68,3,
        (std::numeric_limits<std::uint32_t>::max)()+1ULL,
        (std::numeric_limits<std::uint64_t>::max)(),layers,mips));
}
