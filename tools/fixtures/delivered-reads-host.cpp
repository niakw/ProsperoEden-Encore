// Host fixture for FileSys::ReadDeliveredBytes (Eglantine #1308).
// The real function body is extracted from the active vfs.cpp and compiled
// against a minimal VfsFile double. Host-only: no PS5 build, no console result.
#include <algorithm>
#include <cassert>
#include <cstddef>
#include <cstdint>
#include <cstdio>
#include <vector>

using u8 = std::uint8_t;

class VfsFile {
public:
    virtual ~VfsFile() = default;
    virtual std::size_t GetSize() const = 0;
    virtual std::size_t Read(u8* data, std::size_t length, std::size_t offset = 0) const = 0;
};

//__DELIVERED_FUNCTION__

inline std::vector<u8> ReadDeliveredBytes(const VfsFile& file, std::size_t size) {
    return ReadDeliveredBytes(file, size, 0);
}

class PatternFile final : public VfsFile {
public:
    PatternFile(std::size_t claimed, std::size_t delivered)
        : claimed_size(claimed), delivered_size(delivered) {}

    std::size_t GetSize() const override {
        return claimed_size;
    }

    std::size_t Read(u8* data, std::size_t length, std::size_t offset) const override {
        ++reads;
        total_requested += length;
        if (offset >= delivered_size) {
            return 0;
        }
        const std::size_t n = (std::min)(length, delivered_size - offset);
        for (std::size_t i = 0; i < n; ++i) {
            data[i] = static_cast<u8>((offset + i) * 7 + 1);
        }
        return n;
    }

    mutable std::size_t reads{};
    mutable std::size_t total_requested{};

private:
    std::size_t claimed_size;
    std::size_t delivered_size;
};

int main() {
    // A huge claimed size never allocates or reads past delivered data.
    PatternFile truncated(1ULL << 40, 5);
    const auto small = ReadDeliveredBytes(truncated, truncated.GetSize());
    assert(small.size() == 5);
    assert(small[0] == 1 && small[4] == static_cast<u8>(4 * 7 + 1));
    assert(truncated.reads == 1);
    assert(truncated.total_requested == 0x10000);

    // Empty range, past-end offset and zero length do not read.
    PatternFile empty_range(10, 10);
    assert(ReadDeliveredBytes(empty_range, 10, 10).empty());
    assert(ReadDeliveredBytes(empty_range, 10, 11).empty());
    assert(ReadDeliveredBytes(empty_range, 0).empty());
    assert(empty_range.reads == 0);

    // Size is clamped to the remaining bytes and starts at the offset.
    PatternFile clamped(10, 10);
    const auto tail = ReadDeliveredBytes(clamped, 100, 4);
    assert(tail.size() == 6);
    assert(tail[0] == static_cast<u8>(4 * 7 + 1));
    assert(tail[5] == static_cast<u8>(9 * 7 + 1));
    assert(clamped.reads == 1);
    assert(clamped.total_requested == 6);

    // Request steps 0x10000, 0x20000, 0x40000.
    PatternFile growing(0x30005, 0x30005);
    const auto full = ReadDeliveredBytes(growing, growing.GetSize());
    assert(full.size() == 0x30005);
    assert(full.back() == static_cast<u8>((0x30004 * 7 + 1) & 0xFF));
    assert(growing.reads == 3);
    assert(growing.total_requested == 0x10000 + 0x20000 + 5);

    // A short second read stops with only delivered bytes kept.
    PatternFile short_second(0x30000, 0x10000 + 10);
    const auto partial = ReadDeliveredBytes(short_second, short_second.GetSize());
    assert(partial.size() == 0x10000 + 10);
    assert(partial[0x10000] == 1);
    assert(partial.back() == static_cast<u8>(9 * 7 + 1));
    assert(short_second.reads == 2);
    assert(short_second.total_requested == 0x10000 + 0x20000);

    // Zero delivered bytes in the first chunk returns an empty vector.
    PatternFile none(0x30000, 0);
    assert(ReadDeliveredBytes(none, none.GetSize()).empty());
    assert(none.reads == 1);

    std::puts("DELIVERED_READS_HOST_PASS");
    return 0;
}
