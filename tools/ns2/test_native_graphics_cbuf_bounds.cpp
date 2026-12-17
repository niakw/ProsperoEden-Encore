// SPDX-License-Identifier: GPL-3.0-or-later
#include <array>
#include <cassert>
#include <initializer_list>
#include <cstdint>
#include "video_core/native_graphics_cbuf_bounds.h"
int main() {
    using VideoCommon::NativeGraphicsCbufWordAdmissible;
    using VideoCommon::NativeRootTableAlias;
    using VideoCommon::NativeRootTableSpan;
    using VideoCommon::NativeRootTableWord;
    struct RootTables {
        std::array<std::array<std::uint32_t,64>,8> tables{};
        bool loaded{};
    } roots;
    assert(!NativeRootTableWord(roots,0));
    roots.loaded=true;
    for (std::uint32_t table=0;table<8;++table) {
        for (std::uint32_t word=0;word<64;++word) {
            const auto offset=table*256+word*4;
            roots.tables[table][word]=0x12340000U+offset;
            assert(NativeRootTableWord(roots,offset)==0x12340000U+offset);
        }
    }
    assert(NativeRootTableSpan(roots,0,2044));
    assert(!NativeRootTableSpan(roots,0,2048));
    assert(!NativeRootTableSpan(roots,0,4,false));
    assert(!NativeRootTableWord(roots,2045));
    assert(!NativeRootTableWord(roots,0xffffffffU));
    assert(NativeRootTableAlias(17,false));
    assert(!NativeRootTableAlias(17,true));
    assert(!NativeRootTableAlias(16,false));
    assert(!NativeRootTableAlias(18,false));
    constexpr std::uint64_t limit = std::uint64_t{1} << 49;
    static_assert(NativeGraphicsCbufWordAdmissible(true, 0x1000,4,0));
    static_assert(NativeGraphicsCbufWordAdmissible(true, 0x1000,0x10000,0xfffc));
    static_assert(NativeGraphicsCbufWordAdmissible(true, limit-4,4,0));
    static_assert(!NativeGraphicsCbufWordAdmissible(true, limit-2,4,0));
    static_assert(!NativeGraphicsCbufWordAdmissible(true, limit,4,0));
    static_assert(!NativeGraphicsCbufWordAdmissible(true,0,0x10000,0));
    static_assert(!NativeGraphicsCbufWordAdmissible(true,0x1000,0x20000,0x10000));
    static_assert(!NativeGraphicsCbufWordAdmissible(true,0x1000,0x10000,0xffff));
    static_assert(!NativeGraphicsCbufWordAdmissible(true,0x1000,0x10000,1));
    static_assert(!NativeGraphicsCbufWordAdmissible(false,0x1000,0x10000,0));
    static_assert(!NativeGraphicsCbufWordAdmissible(true,0x1000,3,0));
    static_assert(!NativeGraphicsCbufWordAdmissible(true,0x1000,4,4));
    for (const std::uint64_t limit_size: {0U, 1U, 3U, 4U, 16U, 0x10000U, 0x20000U}) {
        for (std::uint32_t offset=0; offset<=0x10004; ++offset) {
            const bool permitted=NativeGraphicsCbufWordAdmissible(true,0x1000,limit_size,offset);
            const bool oracle=offset%4==0 && offset<=0xfffc &&
                limit_size>=4 && offset<=limit_size-4;
            assert(permitted==oracle);
        }
    }
}
