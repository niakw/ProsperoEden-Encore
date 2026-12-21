#!/usr/bin/env python3
"""Verify exact original texture-cache helper plus Boost include and R428 wide sizes.

Byte-equivalence guards migrating one former derived header to the tracked
active source tree. The reviewed R428 transform widens sizes to u64 and adds
IsImageSizeSupported; nothing else may change.
"""
from pathlib import Path

root = Path(__file__).resolve().parents[1]
original = (root/"vendor/sources/eden/src/video_core/texture_cache/util.h").read_text()
active = (root/"vendor/encore-active/eden/src/video_core/texture_cache/util.h").read_text()
cmake = (root/"headless/CMakeLists.txt").read_text()
anchor = "#include <boost/container/small_vector.hpp>"
assert original.count(anchor) == 1
assert "#include <boost/version.hpp>" not in original
expected = original.replace(anchor, anchor + "\n#include <boost/version.hpp>")
for old, new in (
    ("using LevelArray = std::array<u32, MAX_MIP_LEVELS>;",
     "using LevelArray = std::array<u64, MAX_MIP_LEVELS>;"),
    ("[[nodiscard]] u32 CalculateGuestSizeInBytes(const ImageInfo& info) noexcept;",
     "[[nodiscard]] bool IsImageSizeSupported(const ImageInfo& info) noexcept;\n\n"
     "[[nodiscard]] u64 CalculateGuestSizeInBytes(const ImageInfo& info) noexcept;"),
    ("[[nodiscard]] u32 CalculateUnswizzledSizeBytes(const ImageInfo& info) noexcept;",
     "[[nodiscard]] u64 CalculateUnswizzledSizeBytes(const ImageInfo& info) noexcept;"),
    ("[[nodiscard]] u32 CalculateConvertedSizeBytes(const ImageInfo& info) noexcept;",
     "[[nodiscard]] u64 CalculateConvertedSizeBytes(const ImageInfo& info) noexcept;"),
    ("[[nodiscard]] u32 CalculateLayerStride(const ImageInfo& info) noexcept;",
     "[[nodiscard]] u64 CalculateLayerStride(const ImageInfo& info) noexcept;"),
    ("[[nodiscard]] u32 CalculateLayerSize(const ImageInfo& info) noexcept;",
     "[[nodiscard]] u64 CalculateLayerSize(const ImageInfo& info) noexcept;"),
    ("[[nodiscard]] boost::container::small_vector<u32, 16> CalculateSliceOffsets(const ImageInfo& info);",
     "[[nodiscard]] boost::container::small_vector<u64, 16> CalculateSliceOffsets(const ImageInfo& info);"),
    ("[[nodiscard]] u32 MapSizeBytes(const ImageBase& image);",
     "[[nodiscard]] u64 MapSizeBytes(const ImageBase& image);"),
):
    assert expected.count(old) == 1, old
    expected = expected.replace(old, new, 1)
assert active == expected
assert 'set(EDEN_SMALL_VECTOR_ROOT "${PORT_ROOT}/vendor/encore-active/eden/src")' in cmake
assert 'target_include_directories(video_core BEFORE PRIVATE "${EDEN_SMALL_VECTOR_ROOT}")' in cmake
assert 'write_derived("${PORT_BUILD_DIR}/small-vector/video_core/texture_cache/util.h"' not in cmake
assert "#include <boost/version.hpp>" in active
print("PASS: tracked GPU texture-cache header matches exact historic derived header")
