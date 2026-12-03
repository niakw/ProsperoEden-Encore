// SPDX-License-Identifier: GPL-3.0-or-later
// Host qualification: compile the real Encore wrapper with its pinned ZBIC
// amalgamation, not a system libzstd substitute. The same TU exposes the
// upstream encoder solely to construct deterministic test inputs.
#include <algorithm>
#include <array>
#include <cstdio>
#include <cstdlib>
#include <vector>

#include "zbic_compression.cpp"

namespace {
void Require(bool ok, const char* message) {
    if (!ok) {
        std::fprintf(stderr, "ZBIC roundtrip: %s\n", message);
        std::exit(EXIT_FAILURE);
    }
}
} // namespace

int main() {
    using Common::Compression::DecompressDataZBIC;
    using Common::Compression::IsZBIC;
    constexpr std::array<u8, 4> magic{0x5a, 0x42, 0x49, 0x43};
    constexpr std::array<u8, 4> zstd_magic{0x28, 0xb5, 0x2f, 0xfd};
    Require(!IsZBIC({}), "empty input classified as ZBIC");
    Require(!IsZBIC(zstd_magic), "standard Zstd classified as ZBIC");
    Require(!IsZBIC(std::span<const u8>(magic).first(3)), "short magic accepted");
    Require(DecompressDataZBIC({}, {}) == -1, "empty decode accepted");

    std::size_t cycles = 0;
    for (const std::size_t size : {1u, 127u, 4096u, 65536u, 1048576u}) {
        for (unsigned pattern = 0; pattern < 3; ++pattern) {
            std::vector<u8> input(size);
            u32 state = 0x12345678;
            for (std::size_t i = 0; i < size; ++i) {
                state = state * 1664525u + 1013904223u;
                input[i] = pattern == 0 ? 0 : pattern == 1
                    ? static_cast<u8>(i % 19) : static_cast<u8>(state >> 24);
            }
            for (int level : {1, 3, 9}) {
                std::vector<u8> compressed(ZSTD_compressBound(input.size()));
                const auto n = ZSTD_compress(compressed.data(), compressed.size(),
                                             input.data(), input.size(), level);
                Require(!ZSTD_isError(n), "pinned upstream encoder failed");
                compressed.resize(n);
                Require(compressed.size() >= magic.size() &&
                        std::equal(magic.begin(), magic.end(), compressed.begin()),
                        "encoder did not generate actual ZBIC magic");
                Require(IsZBIC(compressed), "Encore rejected valid ZBIC magic");

                std::vector<u8> output(size, 0xA5);
                Require(DecompressDataZBIC(output, compressed) == static_cast<int>(size),
                        "decoded byte count differs");
                Require(output == input, "decoded contents differ");
                Require(DecompressDataZBIC(output, {}) == -1, "empty source accepted");
                Require(DecompressDataZBIC({}, compressed) == -1, "empty destination accepted");
                Require(DecompressDataZBIC(output, std::span<const u8>(compressed).first(3)) == -1,
                        "incomplete frame header accepted");
                if (size > 1) {
                    Require(DecompressDataZBIC(std::span<u8>(output).first(size - 1), compressed) == -1,
                            "insufficient output capacity accepted");
                }
                ++cycles;
            }
        }
    }
    Require(cycles == 45, "incomplete test matrix");
    std::printf("ENCORE_ZBIC_ROUNDTRIP_PASS cycles=%zu\n", cycles);
}
