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
    using VideoCommon::NativeRootTableStorageWords;
    using VideoCommon::NativeRootBankWord;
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
    for (std::uint32_t bank = 24; bank <= 31; ++bank) {
        for (std::uint32_t offset = 0; offset < 256; offset += 4) {
            assert(NativeRootBankWord(roots, bank, offset) ==
                   0x12340000U + (bank - 24U) * 256U + offset);
        }
        assert(!NativeRootBankWord(roots, bank, 256));
        assert(!NativeRootBankWord(roots, bank, 253));
    }
    for (const std::uint32_t bad_bank : {0U, 17U, 18U, 23U, 32U, 255U}) {
        assert(!NativeRootBankWord(roots, bad_bank, 0));
    }
    roots.loaded = false;
    assert(!NativeRootBankWord(roots, 24, 0));
    roots.loaded = true;
    assert(NativeRootTableSpan(roots,0,2044));
    assert(!NativeRootTableSpan(roots,0,2048));
    assert(!NativeRootTableSpan(roots,0,4,false));
    assert(!NativeRootTableWord(roots,2045));
    assert(!NativeRootTableWord(roots,0xffffffffU));
    // Real 128-bit register records may straddle adjacent 256-byte tables.
    // They never read a GMMU descriptor address.
    roots.tables[0][63] = 0xdeadbeefU;
    roots.tables[1][0] = 0x00000010U;
    roots.tables[1][1] = 0x200000U;
    roots.tables[1][2] = 0;
    const auto crossed = NativeRootTableStorageWords(roots, 252);
    assert(crossed && crossed->address == 0x10deadbeefULL &&
           crossed->size == 0x200000 && crossed->has_size_word);
    roots.tables[7][60] = 0x12345000;
    roots.tables[7][61] = 0x11;
    roots.tables[7][62] = 0x2000;
    roots.tables[7][63] = 0;
    auto last = NativeRootTableStorageWords(roots, 2032);
    assert(last && last->has_size_word &&
           last->address == 0x1100000000ULL + 0x12345000ULL &&
           last->size == 0x2000);
    last = NativeRootTableStorageWords(roots, 2040);
    assert(last && !last->has_size_word && last->address == 0x2000);
    assert(!NativeRootTableStorageWords(roots,2044));
    assert(!NativeRootTableStorageWords(roots,2033));
    assert(!NativeRootTableStorageWords(roots,0xffffffffU));
    roots.loaded = false;
    assert(!NativeRootTableStorageWords(roots,0));
    roots.loaded = true;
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
