#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""SHA-pinned R2 rollback for comparing the shipping buffer cache to R437.

The five reviewed R2 insertions remain active in the production header.
Only the verifier reverses them; no runtime code is changed or bypassed.
"""
from pathlib import Path
import subprocess
import hashlib

_PRODUCTION_BUFFER_BLOB = "469eddd0ea9e0a3498446bf08ab473caac3b76f9"
_FC27_BUFFER_BLOB = "c4ed79a1fe6aec09da8040b7af3901f6184f910b"
_FC27_SIBLING_BUFFER_BLOB = "09e1578dec6dcbcb0b8f54d4bb819b71d0eed972"
_FC27_FAST_WRITE_BUFFER_BLOB = "505ee80a37d5991b7925019282e71926c1648e02"
_PS5_RANGE_API_BUFFER_BLOB = "c6bab56cbd4e58458d010e423d74df9f933a8f8d"
# Reviewed post-range-ABI production deltas: preservation of GPU-owned
# sibling bytes and page-aware DMA copy/clear. The reverse applies ONLY to
# the audit text, not the native PS5 source. Diff against the exact pinned
# predecessor and retain all nine source changes as a closed contract.
_NOV20_BUFFER_BLOB = "d40082a0c849790d25a4d1d28e003087eefd84a1"
_FC27_STAGE_FAST_GUARD_BUFFER_BLOB = "30e7c389851a5a0f2b6369c35a313f93a0fc6826"
_FC27_STAGE_FAST_GUARD_PREDECESSOR_BLOB = "4577de4f63bc0393a1e14e89534d6f8aedf50d67"
fc27_stage_fast_guard_reversal = [
    ("""    auto& current = channel_state->uniform_buffers[stage][index];
    if (current.device_addr == 0 && current.size == 0 && !current.buffer_id) [[likely]] {
        return;
    }
    current = NULL_BINDING;""",
     """    channel_state->uniform_buffers[stage][index] = NULL_BINDING;"""),
    ("""    BindHostGraphicsUniformBuffers(stage);
    if (channel_state->enabled_storage_buffers[stage] != 0) {
        BindHostGraphicsStorageBuffers(stage);
    }
    if (channel_state->enabled_texture_buffers[stage] != 0) {
        BindHostGraphicsTextureBuffers(stage);
    }""",
     """    BindHostGraphicsUniformBuffers(stage);
    BindHostGraphicsStorageBuffers(stage);
    BindHostGraphicsTextureBuffers(stage);"""),
    ("""    BindHostComputeUniformBuffers();
    if (channel_state->enabled_compute_storage_buffers != 0) {
        BindHostComputeStorageBuffers();
    }
    if (channel_state->enabled_compute_texture_buffers != 0) {
        BindHostComputeTextureBuffers();
    }""",
     """    BindHostComputeUniformBuffers();
    BindHostComputeStorageBuffers();
    BindHostComputeTextureBuffers();"""),
    ("""    if (channel_state->enabled_uniform_buffer_masks == mask &&
        channel_state->uniform_buffer_sizes == sizes) [[likely]] {
        return;
    }
""", ""),
    ("""    if (channel_state->enabled_storage_buffers[stage] == 0) {
        return;
    }
""", ""),
    ("""    if (channel_state->enabled_texture_buffers[stage] == 0) {
        return;
    }
""", ""),
    ("""    if (channel_state->enabled_uniform_buffer_masks[stage] == 0) [[likely]] {
        return;
    }
""", ""),
    ("""    if (channel_state->enabled_storage_buffers[stage] == 0) [[likely]] {
        return;
    }
""", ""),
    ("""    if (channel_state->enabled_texture_buffers[stage] == 0) [[likely]] {
        return;
    }
""", ""),
]
nov20_buffer_reversal = [
    ("    // single-query clean CPU-write fast path and b13c4c1 sibling preservation.\n    // Only one page-wide GPU-ownership query is needed before the write.\n    // Keep its result for GPU-written sibling bytes: a second page query is\n    // necessary only after we actually removed an overlapping GPU-owned span.\n    const bool page_has_gpu_writes = keep_page_gpu_data && page_end > page_begin &&\n                                     IsRegionGpuModified(page_begin, page_end - page_begin);\n    if (keep_page_gpu_data && !page_has_gpu_writes) {", "    // single-query clean CPU-write fast path and b13c4c1 sibling preservation.\n    if (keep_page_gpu_data && page_end > page_begin &&\n        !IsRegionGpuModified(page_begin, page_end - page_begin)) {"),
    ("\n    const bool overlaps_cpu_write = IsRegionGpuModified(device_addr, size);\n    if (overlaps_cpu_write) {", "\n    if (IsRegionGpuModified(device_addr, size)) {"),
    ("    // upload can overwrite correct host-buffer data with the stale guest copy.\n    if (page_has_gpu_writes &&\n        (!overlaps_cpu_write || IsRegionGpuModified(page_begin, page_end - page_begin))) {", "    // upload can overwrite correct host-buffer data with the stale guest copy.\n    if (keep_page_gpu_data && page_end > page_begin &&\n        IsRegionGpuModified(page_begin, page_end - page_begin)) {"),
    ("template <class P>\nbool BufferCache<P>::DMACopy(GPUVAddr src_address, GPUVAddr dest_address, u64 amount,\n                             bool* gpu_written) {", "template <class P>\nbool BufferCache<P>::DMACopy(GPUVAddr src_address, GPUVAddr dest_address, u64 amount) {"),
    ("    }\n    // Both buffers are subsequently addressed as single CPU intervals.\n    // Sparse or aliased GMMU pages can map adjacent GPU addresses to\n    // disjoint physical memory: their DMA must use MaxwellDMA's page-aware\n    // guest-memory fallback instead of this contiguous Vulkan copy.\n    // The cheap one-page case avoids a full PTE walk in the common path.\n    const bool source_contiguous =\n        gpu_memory->IsGranularRange(src_address, amount) ||\n        gpu_memory->IsContinuousRange(src_address, amount);\n    const bool dest_contiguous =\n        gpu_memory->IsGranularRange(dest_address, amount) ||\n        gpu_memory->IsContinuousRange(dest_address, amount);\n    if (!source_contiguous || !dest_contiguous) {\n        return false;\n    }", "    }"),
    ("    const bool has_new_downloads = tmp_intervals.size() != 0;\n    if (gpu_written) {\n        *gpu_written = has_new_downloads;\n    }", "    const bool has_new_downloads = tmp_intervals.size() != 0;"),
    ("bool BufferCache<P>::DMAClear(GPUVAddr dst_address, u64 amount, u32 value) {", "bool BufferCache<P>::DMAClear(GPUVAddr dst_address, u64 amount, u32 value) {\n    const std::optional<DAddr> cpu_dst_address = gpu_memory->GpuToCpuAddress(dst_address);\n    if (!cpu_dst_address) {\n        return false;\n    }"),
    ("    const size_t size = amount * sizeof(u32);\n    // As with DMACopy, a GPU-virtual clear cannot be represented by one\n    // physically contiguous cached buffer across noncontiguous guest pages.\n    // MaxwellDMA always writes the CPU guest bytes after this acceleration.\n    if (!gpu_memory->IsGranularRange(dst_address, size) &&\n        !gpu_memory->IsContinuousRange(dst_address, size)) {\n        return false;\n    }\n    const std::optional<DAddr> cpu_dst_address = gpu_memory->GpuToCpuAddress(dst_address);\n    if (!cpu_dst_address) {\n        return false;\n    }", "    const size_t size = amount * sizeof(u32);"),
    ("    Buffer& dest_buffer = slot_buffers[buffer];\n    // Lichii maintained DMAClear: land any pending CPU data before a\n    // partial GPU fill, so its neighbouring bytes survive the next read.\n    SynchronizeBuffer(dest_buffer, *cpu_dst_address, static_cast<u32>(size));", "    Buffer& dest_buffer = slot_buffers[buffer];"),
]

# Vendor #189 ported the reviewed Lichii 44bf47d clean-write guard to
# Encore's pinned RangeSet API. Restore its exact predecessor ONLY in the
# historical verifier; the compiled vendor owner is never rewritten.
ps5_range_api_reversal = [
    (
        """    // Lichii 44bf47d: the written range is wholly inside these pages. If the
    // pages contain no GPU-written bytes, the exact range cannot contain any
    // either. Use the maintained IsRegionGpuModified/ForEachInRange API:
    // this pinned RangeSet has no upstream Intersects member. Keep the
    // single-query clean CPU-write fast path and b13c4c1 sibling preservation.""",
        """    // Lichii 44bf47d: the written range is wholly inside these pages. If the
    // pages contain no GPU-written bytes, the exact range cannot contain any
    // either, so avoid a second interval-tree walk on the overwhelmingly
    // common clean CPU-write path. This preserves b13c4c1 semantics.""",
    ),
    (
        "!IsRegionGpuModified(page_begin, page_end - page_begin)",
        "!gpu_modified_ranges.Intersects(page_begin, page_end - page_begin)",
    ),
]
fc27_fast_write_reversal = [
    ("const DAddr page_begin = Common::AlignDown(device_addr, DEVICE_PAGESIZE);\n    const DAddr page_end = Common::AlignUp(device_addr + size, DEVICE_PAGESIZE);\n\n    // Lichii 44bf47d: the written range is wholly inside these pages. If the\n    // pages contain no GPU-written bytes, the exact range cannot contain any\n    // either, so avoid a second interval-tree walk on the overwhelmingly\n    // common clean CPU-write path. This preserves b13c4c1 semantics.\n    if (keep_page_gpu_data && page_end > page_begin &&\n        !gpu_modified_ranges.Intersects(page_begin, page_end - page_begin)) {\n        memory_tracker.MarkRegionAsCpuModified(device_addr, size);\n        return;\n    }\n\n    if (IsRegionGpuModified(device_addr, size)) {\n        ClearDownload(device_addr, size);\n        gpu_modified_ranges.Subtract(device_addr, size);\n    }\n\n    // Upstream Lichii/Eglantine b13c4c1: the memory tracker owns whole pages.\n    // A small CPU write therefore clears the tracker's GPU state for its page,\n    // even when other bytes on that page are still newer on the GPU. Preserve\n    // those sibling bytes before the page becomes CPU-owned, otherwise a later\n    // upload can overwrite correct host-buffer data with the stale guest copy.", "if (IsRegionGpuModified(device_addr, size)) {\n        ClearDownload(device_addr, size);\n        gpu_modified_ranges.Subtract(device_addr, size);\n    }\n\n    // Upstream Lichii/Eglantine b13c4c1: the memory tracker owns whole pages.\n    // A small CPU write therefore clears the tracker's GPU state for its page,\n    // even when other bytes on that page are still newer on the GPU. Preserve\n    // those sibling bytes before the page becomes CPU-owned, otherwise a later\n    // upload can overwrite correct host-buffer data with the stale guest copy.\n    const DAddr page_begin = Common::AlignDown(device_addr, DEVICE_PAGESIZE);\n    const DAddr page_end = Common::AlignUp(device_addr + size, DEVICE_PAGESIZE);"),
]
fc27_sibling_page_reversal = [
    (
        "void BufferCache<P>::WriteMemory(DAddr device_addr, u64 size, bool keep_page_gpu_data) {",
        "void BufferCache<P>::WriteMemory(DAddr device_addr, u64 size) {",
    ),
    (
        """
    // Upstream Lichii/Eglantine b13c4c1: the memory tracker owns whole pages.
    // A small CPU write therefore clears the tracker's GPU state for its page,
    // even when other bytes on that page are still newer on the GPU. Preserve
    // those sibling bytes before the page becomes CPU-owned, otherwise a later
    // upload can overwrite correct host-buffer data with the stale guest copy.
    const DAddr page_begin = Common::AlignDown(device_addr, DEVICE_PAGESIZE);
    const DAddr page_end = Common::AlignUp(device_addr + size, DEVICE_PAGESIZE);
    if (keep_page_gpu_data && page_end > page_begin &&
        IsRegionGpuModified(page_begin, page_end - page_begin)) {
        DownloadMemory(page_begin, page_end - page_begin);
    }

""",
        "",
    ),
]

fc27_cpu_write_reversal = [
    ("""template <class P>
void BufferCache<P>::ClaimCpuWrites(std::span<const std::pair<DAddr, u64>> ranges) {
    for (const auto& [device_addr, size] : ranges) {
        if (IsRegionGpuModified(device_addr, size)) {
            ClearDownload(device_addr, size);
            gpu_modified_ranges.Subtract(device_addr, size);
        }
    }
}

template <class P>
Common::RangeSet<DAddr> BufferCache<P>::PendingCpuWriteRanges() {
    Common::RangeSet<DAddr> ranges;
    if (pending_cpu_writes) {
        pending_cpu_writes([&ranges](DAddr address, size_t size) {
            ranges.Add(address, size);
        });
    }
    return ranges;
}

template <class P>
void BufferCache<P>::WriteDownloadedMemory(const Common::RangeSet<DAddr>& cpu_written,
                                           DAddr device_addr, const u8* data, u64 size) {
    Common::RangeSet<DAddr> writable;
    writable.Add(device_addr, size);
    cpu_written.ForEachInRange(device_addr, size, [&writable](DAddr start, DAddr end) {
        writable.Subtract(start, end - start);
    });
    writable.ForEach([&](DAddr start, DAddr end) {
        device_memory.WriteBlockUnsafe(start, data + (start - device_addr), end - start);
    });
}

template <class P>""", "template <class P>"),
    ("""    // The fencing thread may land an older GPU snapshot while the guest CPU
    // has already produced newer bytes. Preserve every pending CPU range.
    const Common::RangeSet<DAddr> cpu_written = PendingCpuWriteRanges();
""", ""),
    ("""            WriteDownloadedMemory(cpu_written, start,
                                  &read_mapped_memory[start - device_addr], end - start);""",
     """            device_memory.WriteBlockUnsafe(start, &read_mapped_memory[start - device_addr],
                                           end - start);"""),
    ("    const Common::RangeSet<DAddr> cpu_written = PendingCpuWriteRanges();\n", ""),
    ("            WriteDownloadedMemory(cpu_written, copy_device_addr, copy_mapped_memory, copy.size);",
     "            device_memory.WriteBlockUnsafe(copy_device_addr, copy_mapped_memory, copy.size);"),
    ("            WriteDownloadedMemory(cpu_written, copy_device_addr, immediate_buffer.data(), copy.size);",
     "            device_memory.WriteBlockUnsafe(copy_device_addr, immediate_buffer.data(), copy.size);"),
]
r437_r2_reversal = [
    ("#pragma once\n\n#include <algorithm>\n#if defined(PS5_NATIVE) && defined(EDEN_NS2_STAGE_BACKING)\n#include <exception>\n#endif\n#include <memory>\n#include <numeric>\n", "#pragma once\n\n#include <algorithm>\n#include <memory>\n#include <numeric>\n"),
    ("}\n\ntemplate <class P>\nBufferCache<P>::~BufferCache() {\n#if defined(PS5_NATIVE) && defined(EDEN_NS2_STAGE_BACKING)\n    if constexpr (!P::IS_OPENGL) {\n        // The deleted-buffer retirement queue only owns explicitly deleted\n        // buffers. Resident slot buffers (and the older frame-age ring) are\n        // still members destroyed immediately after this destructor body.\n        // Drain the real GPU before those Vulkan allocations are released.\n        // A failed GPU submit/device loss must never continue destructing\n        // potentially in-flight VkBuffers: fail closed at process shutdown.\n        try {\n            runtime.Finish();\n        } catch (...) {\n            std::terminate();\n        }\n    }\n#endif\n}\n\ntemplate <class P>\nvoid BufferCache<P>::RunGarbageCollector() {", "}\n\ntemplate <class P>\nBufferCache<P>::~BufferCache() = default;\n\ntemplate <class P>\nvoid BufferCache<P>::RunGarbageCollector() {"),
    ("            copy.src_offset += upload_staging.offset;\n        }\n        const bool can_reorder = runtime.CanReorderUpload(buffer, copies);\n#if defined(PS5_NATIVE) && defined(EDEN_NS2_STAGE_BACKING)\n        if constexpr (!P::IS_OPENGL) {\n            runtime.CopyStagingUpload(buffer, upload_staging, copies, true, can_reorder);\n        } else {\n            runtime.CopyBuffer(buffer, upload_staging.buffer, copies, true, can_reorder);\n        }\n#else\n        runtime.CopyBuffer(buffer, upload_staging.buffer, copies, true, can_reorder);\n#endif\n    }\n}\n", "            copy.src_offset += upload_staging.offset;\n        }\n        const bool can_reorder = runtime.CanReorderUpload(buffer, copies);\n        runtime.CopyBuffer(buffer, upload_staging.buffer, copies, true, can_reorder);\n    }\n}\n"),
    ("        u8* const src_pointer = upload_staging.mapped_span.data();\n        std::memcpy(src_pointer, inlined_buffer.data(), copy_size);\n        const bool can_reorder = runtime.CanReorderUpload(buffer, copies);\n#if defined(PS5_NATIVE) && defined(EDEN_NS2_STAGE_BACKING)\n        if constexpr (!P::IS_OPENGL) {\n            runtime.CopyStagingUpload(buffer, upload_staging, copies, true, can_reorder);\n        } else {\n            runtime.CopyBuffer(buffer, upload_staging.buffer, copies, true, can_reorder);\n        }\n#else\n        runtime.CopyBuffer(buffer, upload_staging.buffer, copies, true, can_reorder);\n#endif\n    } else {\n        buffer.ImmediateUpload(buffer.Offset(dest_address), inlined_buffer.first(copy_size));\n    }", "        u8* const src_pointer = upload_staging.mapped_span.data();\n        std::memcpy(src_pointer, inlined_buffer.data(), copy_size);\n        const bool can_reorder = runtime.CanReorderUpload(buffer, copies);\n        runtime.CopyBuffer(buffer, upload_staging.buffer, copies, true, can_reorder);\n    } else {\n        buffer.ImmediateUpload(buffer.Offset(dest_address), inlined_buffer.first(copy_size));\n    }"),
    ("    Unregister(buffer_id);\n\n#ifdef YUZU_LEGACY\n    if (!do_not_mark || !immediately_free) {\n#endif\n#if defined(PS5_NATIVE) && defined(EDEN_NS2_STAGE_BACKING)\n        // R2 only: do not reclaim a deleted Vulkan owner by frame age.\n        // The runtime owns the moved Buffer until real GPU completion.\n        if constexpr (!P::IS_OPENGL) {\n            runtime.RetainDeletedBuffer(slot_buffers[buffer_id]);\n        } else {\n            delayed_destruction_ring.Push(std::move(slot_buffers[buffer_id]));\n        }\n#else\n        delayed_destruction_ring.Push(std::move(slot_buffers[buffer_id]));\n#endif\n#ifdef YUZU_LEGACY\n    }\n#endif\n\n    slot_buffers.erase(buffer_id);\n", "    Unregister(buffer_id);\n\n#ifdef YUZU_LEGACY\n    if (!do_not_mark || !immediately_free)\n#endif\n        delayed_destruction_ring.Push(std::move(slot_buffers[buffer_id]));\n\n    slot_buffers.erase(buffer_id);\n"),
]

# Integrated NS1/NS2 native successor: reverse only the reviewed DMA
# destination/alias and stream-boundary additions on this historical audit copy.
_INTEGRATED_BUFFER_BLOB = "6bbbae48f3c45fa5fd68d82940f5c5c508cbfd7b"
_integrated_buffer_reversal = [
    ("bool BufferCache<P>::DMACopy(\n    GPUVAddr src_address, GPUVAddr dest_address, u64 amount, bool* gpu_written,\n    boost::container::small_vector<std::pair<DAddr, size_t>, 4>* gpu_written_dest) {\n    if (gpu_written_dest) {\n        gpu_written_dest->clear();\n    }\n", "bool BufferCache<P>::DMACopy(GPUVAddr src_address, GPUVAddr dest_address, u64 amount,\n                             bool* gpu_written) {\n"),
    ("    // vkCmdCopyBuffer forbids overlapping source and destination DEVICE\n    // memory (VUID-vkCmdCopyBuffer-pRegions-00117). Distinct GMMU virtual\n    // addresses can alias one physical allocation, and different VkBuffer\n    // handles do not make those overlapping memory accesses legal.\n    // Reject BEFORE dirty-range bookkeeping, ClearDownload, or GPU commands:\n    // MaxwellDMA will read the authoritative source and snapshot the alias.\n    // Compare distances rather than forming a potentially overflowing end.\n    const DAddr source = *cpu_src_address;\n    const DAddr destination = *cpu_dest_address;\n    if ((source <= destination && destination - source < amount) ||\n        (destination < source && source - destination < amount)) {\n        return false;\n    }\n", ""),
    ("    if (gpu_written_dest) {\n        *gpu_written_dest = tmp_intervals;\n    }\n", ""),
    ("        // A stream near the start of physical memory may begin before\n        // min_page. Subtraction in the original test then wraps around and\n        // turns an ordinary backward leap into a huge invalid GPU buffer.\n        // Never move begin forwards past the range we already own.\n        if (begin <= min_page || add_value > begin - min_page) {\n            begin = (std::min)(begin, min_page);\n", "        if (add_value > begin - min_page) {\n            begin = min_page;\n"),
]

def restore_r437_without_production_r2(path: Path) -> str:
    actual = subprocess.check_output(
        ["git", "hash-object", str(path)], text=True).strip()
    source = path.read_text()
    # A new production-only NVN2 root SSBO reader is checked against its
    # COMPLETE successor blob before the five exact structural hunks are
    # reversed. This operates on the audit text, never on live BufferCache.
    if actual == "c3ffb1a195167e42a1c6cb575d60b26179591e82":
        for revised, historical in (
            ("#include \"video_core/native_graphics_cbuf_bounds.h\"\n", ""),
            ("    // Native banks 24..31 are lowered into unbound bank 17. Their SSBO\n    // pointer/size words live in the 2-KiB register tables, not at a guest\n    // GMMU address. Keep real bank-17 CBUF ownership authoritative.\n    const bool root_alias = NativeRootTableAlias(cbuf_index, cbuf.enabled);\n    auto& binding = channel_state->storage_buffers[stage][ssbo_index];\n    if (!cbuf.enabled && !root_alias) {\n        binding = NULL_BINDING;\n        channel_state->written_storage_buffers[stage] &= ~(u64{1} << ssbo_index);\n        return false;\n    }\n    if (root_alias) {\n        const auto descriptor =\n            NativeRootTableStorageWords(maxwell3d->root_tables, cbuf_offset);\n        if (!descriptor) {\n            binding = NULL_BINDING;\n            channel_state->written_storage_buffers[stage] &= ~(u64{1} << ssbo_index);\n            return false;\n        }\n        // A root-table pointer is native/bare: a neighboring size can extend\n        // its safe mapping reach, never truncate it to an unrelated small\n        // value. StorageBufferBinding still validates VA, mapping and writability.\n        binding = StorageBufferBinding(0, cbuf_index, is_written,\n            descriptor->has_size_word, true,\n            std::optional<u64>{descriptor->address},\n            descriptor->has_size_word ? std::optional<u64>{descriptor->size}\n                                      : std::nullopt);\n    } else {\n        const u32 available = cbuf_offset <= cbuf.size ? cbuf.size - cbuf_offset : 0;\n        const bool has_size_word = available >= 2 * sizeof(u64);\n        if (available < sizeof(u64) ||\n            !IsValidSsboDescriptorAddress(cbuf.address, cbuf_offset,\n                                          has_size_word ? 16 : 8) ||\n            !gpu_memory->IsFullyMappedRange(cbuf.address + cbuf_offset,\n                                            has_size_word ? 16 : 8)) {\n            binding = NULL_BINDING;\n            channel_state->written_storage_buffers[stage] &= ~(u64{1} << ssbo_index);\n            return false;\n        }\n        const GPUVAddr ssbo_addr = cbuf.address + cbuf_offset;\n        binding = StorageBufferBinding(ssbo_addr, cbuf_index, is_written, has_size_word,\n                                       nvn_sized);\n    }\n", "    // Match compute: a disabled CBUF retains its register address, but\n    // must not source an SSBO. Preserve the reflected descriptor position\n    // and discard guest write tracking for the absent storage buffer.\n    if (!cbuf.enabled) {\n        channel_state->storage_buffers[stage][ssbo_index] = NULL_BINDING;\n        channel_state->written_storage_buffers[stage] &= ~(u64{1} << ssbo_index);\n        return false;\n    }\n    auto& binding = channel_state->storage_buffers[stage][ssbo_index];\n    const u32 available = cbuf_offset <= cbuf.size ? cbuf.size - cbuf_offset : 0;\n    const bool has_size_word = available >= 2 * sizeof(u64);\n    if (available < sizeof(u64) ||\n        !IsValidSsboDescriptorAddress(cbuf.address, cbuf_offset,\n                                      has_size_word ? 16 : 8) ||\n        !gpu_memory->IsFullyMappedRange(cbuf.address + cbuf_offset,\n                                        has_size_word ? 16 : 8)) {\n        binding = NULL_BINDING;\n        channel_state->written_storage_buffers[stage] &= ~(u64{1} << ssbo_index);\n        return false;\n    }\n    const GPUVAddr ssbo_addr = cbuf.address + cbuf_offset;\n    binding = StorageBufferBinding(ssbo_addr, cbuf_index, is_written, has_size_word,\n                                   nvn_sized);\n"),
            ("Binding BufferCache<P>::StorageBufferBinding(GPUVAddr ssbo_addr, u32 cbuf_index,\n                                             bool is_written, bool has_size_word,\n                                             bool nvn_sized,\n                                             std::optional<u64> resolved_addr,\n                                             std::optional<u64> resolved_size) const {\n    const GPUVAddr gpu_addr = resolved_addr ? *resolved_addr\n                                            : gpu_memory->Read<u64>(ssbo_addr);\n\n", "Binding BufferCache<P>::StorageBufferBinding(GPUVAddr ssbo_addr, u32 cbuf_index,\n                                             bool is_written, bool has_size_word,\n                                             bool nvn_sized) const {\n    const GPUVAddr gpu_addr = gpu_memory->Read<u64>(ssbo_addr);\n\n"),
            ("        const u64 next_qword = has_size_word\n            ? (resolved_addr ? resolved_size.value_or(0)\n                             : gpu_memory->Read<u64>(ssbo_addr + 8))\n            : 0;", "        const u64 next_qword = has_size_word ? gpu_memory->Read<u64>(ssbo_addr + 8) : 0;"),
        ):
            assert source.count(revised) == 1, "NVN2 root SSBO reverse hunk drift"
            source = source.replace(revised, historical, 1)
        raw = source.encode("utf-8")
        actual = hashlib.sha1(b"blob " + str(len(raw)).encode() + bytes([0]) + raw).hexdigest()
        assert actual == "618172e51925b7f1849bd080270321cec0a0c0cb", "NVN2 root SSBO predecessor differs from complete pinned BufferCache"
    if actual == "f2cab1fe3faedbba5dd0463e7cd5828058f5a532":
        # Reverse only the six reviewed shared SSBO mask changes on the
        # historical verifier copy. The compiled owner remains 64-bit.
        for revised, historical in [["Reject excess shader slots before shifting a u64 mask","Reject excess shader slots before shifting a u32 mask"],["enabled_storage_buffers[stage] |= u64{1} << ssbo_index","enabled_storage_buffers[stage] |= 1U << ssbo_index"],["written_storage_buffers[stage] |= u64{is_written ? 1U : 0U} << ssbo_index","written_storage_buffers[stage] |= (is_written ? 1U : 0U) << ssbo_index"],["enabled_compute_storage_buffers |= u64{1} << ssbo_index","enabled_compute_storage_buffers |= 1U << ssbo_index"],["written_compute_storage_buffers |= u64{is_written ? 1U : 0U} << ssbo_index","written_compute_storage_buffers |= (is_written ? 1U : 0U) << ssbo_index"],["written_compute_storage_buffers &= ~(u64{1} << ssbo_index)","written_compute_storage_buffers &= ~(1U << ssbo_index)"]]:
            assert source.count(revised) == 1, "Shared SSBO width hunk drift"
            source = source.replace(revised, historical, 1)
        raw = source.encode("utf-8")
        actual = hashlib.sha1(b"blob " + str(len(raw)).encode() + bytes([0]) + raw).hexdigest()
        assert actual == "a9dd4cd0ec26bab535b262a17ec396a432bcd007", actual
    if actual == _FC27_STAGE_FAST_GUARD_BUFFER_BLOB:
        # 27 Nov FC27 P1: reverse only the nine reviewed idempotent stage
        # fast-guards on the audit copy. Runtime source remains untouched.
        assert len(fc27_stage_fast_guard_reversal) == 9
        for revised, historical in fc27_stage_fast_guard_reversal:
            assert source.count(revised) == 1, "FC27 stage fast-guard hunk drift"
            source = source.replace(revised, historical, 1)
        raw = source.encode("utf-8")
        actual = hashlib.sha1(b"blob " + str(len(raw)).encode() + bytes([0]) + raw).hexdigest()
        assert actual == _FC27_STAGE_FAST_GUARD_PREDECESSOR_BLOB, (
            "FC27 stage fast-guard reversal changed unrelated BufferCache bytes")
    if actual == "4577de4f63bc0393a1e14e89534d6f8aedf50d67":
        # Replay only the reviewed GC batch delta on this historical audit copy.
        successor = "void BufferCache<P>::RunGarbageCollector() {\n    const bool aggressive_gc = total_used_memory >= critical_memory;\n    const u64 ticks_to_destroy = aggressive_gc ? 60 : 120;\n#ifdef PS5_NATIVE\n    // Before a buffer reaches the GC age, subtracting from this unsigned\n    // frame tick wraps to a huge LRU threshold. On startup/pressure bursts\n    // that wrongly evicts young buffers and can force guest downloads.\n    if (frame_tick < ticks_to_destroy) {\n        return;\n    }\n#endif\n#ifdef PS5_NATIVE\n    if constexpr (USE_MEMORY_MAPS && !IS_OPENGL) {\n        // Lichii batches GC readbacks rather than finishing the GPU once\n        // per dirty eviction. Keep the existing LRU age and eviction count.\n        constexpr u64 staging_budget = 16ULL * 1024 * 1024;\n        constexpr size_t max_regions = 4096;\n        std::array<BufferId, 64> candidates{};\n        size_t candidate_count = 0;\n        const size_t limit = aggressive_gc ? 64 : 32;\n        lru_cache.ForEachItemBelow(frame_tick - ticks_to_destroy, [&](BufferId id) {\n            if (candidate_count == limit) return true;\n            candidates[candidate_count++] = id;\n            return false;\n        });\n        struct Download {\n            BufferId id;\n            BufferCopy copy;\n        };\n        const auto download_batch = [&](std::span<const BufferId> ids) {\n            boost::container::small_vector<Download, 16> downloads;\n            u64 total = 0;\n            bool oversized = false;\n            for (const BufferId id : ids) {\n                const auto& buffer = slot_buffers[id];\n                // Plan without clearing GPU ownership. A staging allocation\n                // failure must leave the original buffers readable.\n                memory_tracker.ForEachDownloadRange(\n                    buffer.CpuAddr(), buffer.SizeBytes(), false,\n                    [&](u64 start, u64 bytes) {\n                        if (oversized) return;\n                        gpu_modified_ranges.ForEachInRange(start, bytes,\n                            [&](DAddr first, DAddr end) {\n                                if (oversized) return;\n                                const u64 size = end - first;\n                                if (size > staging_budget ||\n                                    downloads.size() == max_regions) {\n                                    oversized = true;\n                                    return;\n                                }\n                                const u64 aligned = (size + 63) & ~u64{63};\n                                if (aligned > staging_budget - total) {\n                                    oversized = true;\n                                    return;\n                                }\n                                downloads.push_back({id, BufferCopy{\n                                    .src_offset = first - buffer.CpuAddr(),\n                                    .dst_offset = total,\n                                    .size = size,\n                                }});\n                                total += aligned;\n                            });\n                    });\n                if (oversized) break;\n            }\n            if (oversized) {\n                // Do not grow the new batch's staging or metadata without\n                // bound. The existing single-buffer path handles rare large\n                // or highly fragmented evictions with its original contract.\n                for (const BufferId id : ids) {\n                    DownloadBufferMemory(slot_buffers[id]);\n                    DeleteBuffer(id);\n                }\n                return;\n            }\n            if (total) {\n                // Catch only allocation failure, before recording GPU copies.\n                // A failed retirement is not a recoverable allocation error.\n                std::optional<decltype(runtime.DownloadStagingBuffer(total))> staging;\n                try {\n                    staging.emplace(runtime.DownloadStagingBuffer(total));\n                } catch (const std::bad_alloc&) {\n                    return;\n                }\n                runtime.PreCopyBarrier();\n                for (size_t first = 0; first < downloads.size();) {\n                    const BufferId id = downloads[first].id;\n                    auto& buffer = slot_buffers[id];\n                    std::array<BufferCopy, 8> copies{};\n                    size_t count = 0;\n                    do {\n                        auto copy = downloads[first++].copy;\n                        copy.dst_offset += staging->offset;\n                        buffer.MarkUsage(copy.src_offset, copy.size);\n                        copies[count++] = copy;\n                    } while (first < downloads.size() && count < copies.size() &&\n                             downloads[first].id == id);\n                    runtime.CopyBuffer(staging->buffer, buffer,\n                        std::span<const BufferCopy>{copies.data(), count}, false);\n                }\n                runtime.PostCopyBarrier();\n                runtime.Finish();\n                // Keep the established pending CPU-write protection. Sample\n                // after retirement so writes queued during the wait are visible.\n                const auto cpu_written = PendingCpuWriteRanges();\n                for (const auto& download : downloads) {\n                    const auto& copy = download.copy;\n                    const auto& buffer = slot_buffers[download.id];\n                    WriteDownloadedMemory(cpu_written, buffer.CpuAddr() + copy.src_offset,\n                        staging->mapped_span.data() + copy.dst_offset, copy.size);\n                }\n            }\n            // Publish ownership only after every readback in this batch\n            // completed. Buffer allocations are page-aligned and disjoint.\n            for (const BufferId id : ids) {\n                auto& buffer = slot_buffers[id];\n                memory_tracker.ForEachDownloadRangeAndClear(\n                    buffer.CpuAddr(), buffer.SizeBytes(), [&](u64 start, u64 bytes) {\n                        ClearDownload(start, bytes);\n                        gpu_modified_ranges.Subtract(start, bytes);\n                    });\n                DeleteBuffer(id);\n            }\n        };\n        // Bound the nominal batch by the owners' sizes; the planner above\n        // independently caps the actual aligned readback size and region count.\n        for (size_t first = 0; first < candidate_count;) {\n            size_t end = first;\n            u64 bytes = 0;\n            do {\n                const u64 size = slot_buffers[candidates[end]].SizeBytes();\n                if (end != first && (bytes >= staging_budget ||\n                                     size > staging_budget - bytes)) break;\n                bytes += size;\n                ++end;\n            } while (end < candidate_count);\n            download_batch(std::span<const BufferId>{candidates.data() + first, end - first});\n            first = end;\n        }\n        return;\n    }\n#endif\n    int num_iterations = aggressive_gc ? 64 : 32;\n    const auto clean_up = [this, &num_iterations](BufferId buffer_id) {\n        if (num_iterations == 0) {\n            return true;\n        }\n        --num_iterations;\n        auto& buffer = slot_buffers[buffer_id];\n        DownloadBufferMemory(buffer);\n        DeleteBuffer(buffer_id);\n        return false;\n    };\n    lru_cache.ForEachItemBelow(frame_tick - ticks_to_destroy, clean_up);\n}"
        predecessor = "void BufferCache<P>::RunGarbageCollector() {\n    const bool aggressive_gc = total_used_memory >= critical_memory;\n    const u64 ticks_to_destroy = aggressive_gc ? 60 : 120;\n#ifdef PS5_NATIVE\n    // Before a buffer reaches the GC age, subtracting from this unsigned\n    // frame tick wraps to a huge LRU threshold. On startup/pressure bursts\n    // that wrongly evicts young buffers and can force guest downloads.\n    if (frame_tick < ticks_to_destroy) {\n        return;\n    }\n#endif\n    int num_iterations = aggressive_gc ? 64 : 32;\n    const auto clean_up = [this, &num_iterations](BufferId buffer_id) {\n        if (num_iterations == 0) {\n            return true;\n        }\n        --num_iterations;\n        auto& buffer = slot_buffers[buffer_id];\n        DownloadBufferMemory(buffer);\n        DeleteBuffer(buffer_id);\n        return false;\n    };\n    lru_cache.ForEachItemBelow(frame_tick - ticks_to_destroy, clean_up);\n}"
        assert source.count(successor) == 1
        source = source.replace(successor, predecessor, 1)
        raw = source.encode("utf-8")
        actual = hashlib.sha1(b"blob " + str(len(raw)).encode() + bytes([0]) + raw).hexdigest()
        assert actual == "0ecca19b38d4d40ce03e4f9392c5b6ef042e1e86", actual
    if actual == "0ecca19b38d4d40ce03e4f9392c5b6ef042e1e86":
        # Review the precise multi-owner synchronous readback delta on the audit copy.
        successor = "void BufferCache<P>::DownloadMemory(DAddr device_addr, u64 size) {\n    // The cache page table covers 16 GiB of guest physical memory.\n    constexpr DAddr address_limit = DAddr{1} << 34;\n    if (!size || device_addr >= address_limit || size > address_limit - device_addr) {\n        return;\n    }\n    const DAddr end_addr = device_addr + size;\n    ForEachBufferInRange(device_addr, size, [&](BufferId, Buffer& buffer) {\n        // The memory tracker is shared across buffers. Never clear or copy\n        // another buffer's GPU-written pages using this buffer's offsets.\n        // Match Lichii's per-owner intersection before the destructive readback.\n        const DAddr start = (std::max)(device_addr, buffer.CpuAddr());\n        const DAddr end = (std::min)(end_addr, buffer.CpuAddr() + buffer.SizeBytes());\n        if (start < end) {\n            DownloadBufferMemory(buffer, start, end - start);\n        }\n    });\n}"
        predecessor = "void BufferCache<P>::DownloadMemory(DAddr device_addr, u64 size) {\n    ForEachBufferInRange(device_addr, size, [&](BufferId, Buffer& buffer) {\n        DownloadBufferMemory(buffer, device_addr, size);\n    });\n}"
        assert source.count(successor) == 1
        source = source.replace(successor, predecessor, 1)
        raw = source.encode("utf-8")
        actual = hashlib.sha1(b"blob " + str(len(raw)).encode() + bytes([0]) + raw).hexdigest()
        assert actual == "24323ea00c4088d45d5357a6df5382a7447669ab", actual
    if actual == "24323ea00c4088d45d5357a6df5382a7447669ab":
        # Reviewed vendor 637edccb: consecutive same-buffer readbacks, capped at eight.
        # Reverse the exact transfer hunk only in the historical audit copy.
        successor = "    auto download_staging = runtime.DownloadStagingBuffer(total_size_bytes, true);\n    boost::container::small_vector<BufferCopy, 4> normalized_copies;\n    runtime.PreCopyBarrier();\n    // Adjacent download regions from the same source buffer share the\n    // already-established transfer barriers. Their staging offsets are\n    // distinct, and no guest draw or fence is recorded between these copies.\n    // Bound each batch to the Vulkan runtime's inline copy-vector capacity:\n    // this removes repeated scheduler callbacks without adding heap work\n    // under BufferCache::mutex or changing normalized readback ownership.\n    for (size_t first = 0; first < downloads.size();) {\n        const BufferId buffer_id = downloads[first].second;\n        Buffer& buffer = slot_buffers[buffer_id];\n        std::array<BufferCopy, 8> copies{};\n        size_t count = 0;\n        do {\n            auto& copy = downloads[first].first;\n            copy.dst_offset += download_staging.offset;\n            BufferCopy second_copy{copy};\n            second_copy.src_offset = static_cast<size_t>(buffer.CpuAddr()) + copy.src_offset;\n            const DAddr orig_device_addr = static_cast<DAddr>(second_copy.src_offset);\n            async_downloads.Add(orig_device_addr, copy.size);\n            buffer.MarkUsage(copy.src_offset, copy.size);\n            copies[count++] = copy;\n            normalized_copies.push_back(second_copy);\n            ++first;\n        } while (first < downloads.size() && count < copies.size() &&\n                 downloads[first].second == buffer_id);\n        runtime.CopyBuffer(download_staging.buffer, buffer,\n                           std::span<const BufferCopy>{copies.data(), count}, false);\n    }\n    runtime.PostCopyBarrier();\n    pending_downloads.emplace_back(std::move(normalized_copies));\n"
        predecessor = "    auto download_staging = runtime.DownloadStagingBuffer(total_size_bytes, true);\n    boost::container::small_vector<BufferCopy, 4> normalized_copies;\n    runtime.PreCopyBarrier();\n    for (auto& [copy, buffer_id] : downloads) {\n        copy.dst_offset += download_staging.offset;\n        const std::array copies{copy};\n        BufferCopy second_copy{copy};\n        Buffer& buffer = slot_buffers[buffer_id];\n        second_copy.src_offset = static_cast<size_t>(buffer.CpuAddr()) + copy.src_offset;\n        const DAddr orig_device_addr = static_cast<DAddr>(second_copy.src_offset);\n        async_downloads.Add(orig_device_addr, copy.size);\n        buffer.MarkUsage(copy.src_offset, copy.size);\n        runtime.CopyBuffer(download_staging.buffer, buffer, copies, false);\n        normalized_copies.push_back(second_copy);\n    }\n    runtime.PostCopyBarrier();\n    pending_downloads.emplace_back(std::move(normalized_copies));\n"
        assert source.count(successor) == 1, "FC27 batched readback source drift"
        source = source.replace(successor, predecessor, 1)
        raw = source.encode("utf-8")
        actual = hashlib.sha1(b"blob " + str(len(raw)).encode() + bytes([0]) + raw).hexdigest()
        assert actual == "fce19742529b21bca0f92f3f67c4e420dcd493c7", actual
    if actual == "fce19742529b21bca0f92f3f67c4e420dcd493c7":
        # Historical receipt: remove only the new PS5 readback fast path
        # from the audit copy, retaining the real runtime unchanged.
        successor = "    if (size == 0) {\n        return;\n    }\n#ifdef PS5_NATIVE\n    // Lichii: completed GPU readback may land directly when no newer CPU\n    // write overlaps. Avoid a temporary RangeSet/subtractions for every\n    // uncontended download while the BufferCache mutex is held.\n    // Intersects fails closed on invalid or overflowing spans.\n    if (!cpu_written.Intersects(device_addr, size)) {\n        device_memory.WriteBlockUnsafe(device_addr, data, size);\n        return;\n    }\n#endif\n"
        assert source.count(successor) == 1, "FC27 readback fast-path source drift"
        source = source.replace(successor, "", 1)
        raw = source.encode("utf-8")
        actual = __import__("hashlib").sha1(b"blob " + str(len(raw)).encode() + bytes([0]) + raw).hexdigest()
        assert actual == "4ce33d21debc33c9625129cbd545bf9b1c084272", actual
    if actual == "4ce33d21debc33c9625129cbd545bf9b1c084272":
        successor = "#ifdef PS5_NATIVE\n    // Native RangeSet owner is selected together with this BufferCache.\n    // Avoid walking every fragmented GPU-written interval under the cache mutex.\n    return gpu_modified_ranges.Intersects(addr, size);\n#else\n    bool is_dirty = false;\n    gpu_modified_ranges.ForEachInRange(addr, size, [&](DAddr, DAddr) { is_dirty = true; });\n    return is_dirty;\n#endif"
        predecessor = "    bool is_dirty = false;\n    gpu_modified_ranges.ForEachInRange(addr, size, [&](DAddr, DAddr) { is_dirty = true; });\n    return is_dirty;"
        assert source.count(successor) == 1
        source = source.replace(successor, predecessor, 1)
        raw = source.encode("utf-8")
        actual = __import__("hashlib").sha1(b"blob " + str(len(raw)).encode() + bytes([0]) + raw).hexdigest()
        assert actual == "7f07e392ea0cc828d862da29d32ada1ebc3966aa"
    restore_current_overlap_guard = False
    if actual == "7f07e392ea0cc828d862da29d32ada1ebc3966aa":
        # Replay only the reviewed multi-channel deletion successor on the audit copy.
        reviewed = "void BufferCache<P>::DeleteBuffer(BufferId buffer_id, bool do_not_mark) {\n    if constexpr (requires { runtime.OnBufferDeleted(slot_buffers[buffer_id]); }) {\n        runtime.OnBufferDeleted(slot_buffers[buffer_id]);\n    }\n    const auto scalar_replace = [buffer_id](Binding& binding) {\n        if (binding.buffer_id == buffer_id) {\n            binding.buffer_id = BufferId{};\n        }\n    };\n    const auto replace = [scalar_replace](auto& bindings) {\n        std::ranges::for_each(bindings, scalar_replace);\n    };\n\n    // Bindings are channel-owned. A deleted slot left in an inactive channel\n    // can be reused by a new buffer while the old address/offset survives,\n    // causing stale uniforms, texture buffers or indirect data after a switch.\n    const auto scrub_channel = [&](BufferCacheChannelInfo& channel) {\n        auto& flags = channel.maxwell3d.dirty.flags;\n        if (channel.index_buffer.buffer_id == buffer_id) {\n            channel.index_buffer.buffer_id = BufferId{};\n            flags[Dirty::IndexBuffer] = true;\n        }\n        for (u32 index = 0; index < channel.vertex_buffers.size(); ++index) {\n            auto& binding = channel.vertex_buffers[index];\n            if (binding.buffer_id != buffer_id) {\n                continue;\n            }\n            binding.buffer_id = BufferId{};\n            if (&channel == channel_state) {\n                UpdateVertexBufferSlot(index, binding);\n            }\n            flags[Dirty::VertexBuffers] = true;\n            flags[Dirty::VertexBuffer0 + index] = true;\n        }\n        std::ranges::for_each(channel.uniform_buffers, replace);\n        std::ranges::for_each(channel.storage_buffers, replace);\n        std::ranges::for_each(channel.texture_buffers, replace);\n        replace(channel.transform_feedback_buffers);\n        scalar_replace(channel.count_buffer_binding);\n        scalar_replace(channel.indirect_buffer_binding);\n        replace(channel.compute_uniform_buffers);\n        replace(channel.compute_storage_buffers);\n        replace(channel.compute_texture_buffers);\n        if constexpr (HAS_PERSISTENT_UNIFORM_BUFFER_BINDINGS) {\n            channel.dirty_uniform_buffers.fill(~u32{0});\n            channel.uniform_buffer_binding_sizes.fill({});\n        }\n        channel.has_deleted_buffers = true;\n    };\n\n    scrub_channel(*channel_state);\n    for (const size_t channel_id : active_channel_ids) {\n        auto& channel = channel_storage[channel_id];\n        if (&channel != channel_state) {\n            scrub_channel(channel);\n        }\n    }\n\n    // Mark the whole buffer as CPU written to stop tracking CPU writes\n    if (!do_not_mark) {\n        Buffer& buffer = slot_buffers[buffer_id];\n        memory_tracker.MarkRegionAsCpuModified(buffer.CpuAddr(), buffer.SizeBytes());\n    }\n\n    Unregister(buffer_id);\n\n#ifdef YUZU_LEGACY\n    if (!do_not_mark || !immediately_free) {\n#endif\n#if defined(PS5_NATIVE) && defined(EDEN_NS2_STAGE_BACKING)\n        // R2 only: do not reclaim a deleted Vulkan owner by frame age.\n        // The runtime owns the moved Buffer until real GPU completion.\n        if constexpr (!P::IS_OPENGL) {\n            runtime.RetainDeletedBuffer(slot_buffers[buffer_id]);\n        } else {\n            delayed_destruction_ring.Push(std::move(slot_buffers[buffer_id]));\n        }\n#else\n        delayed_destruction_ring.Push(std::move(slot_buffers[buffer_id]));\n#endif\n#ifdef YUZU_LEGACY\n    }\n#endif\n\n    slot_buffers.erase(buffer_id);\n}"
        prior = "void BufferCache<P>::DeleteBuffer(BufferId buffer_id, bool do_not_mark) {\n    if constexpr (requires { runtime.OnBufferDeleted(slot_buffers[buffer_id]); }) {\n        runtime.OnBufferDeleted(slot_buffers[buffer_id]);\n    }\n    bool dirty_index{false};\n    boost::container::small_vector<u64, NUM_VERTEX_BUFFERS> dirty_vertex_buffers;\n    const auto scalar_replace = [buffer_id](Binding& binding) {\n        if (binding.buffer_id == buffer_id) {\n            binding.buffer_id = BufferId{};\n        }\n    };\n    const auto replace = [scalar_replace](std::span<Binding> bindings) {\n        std::ranges::for_each(bindings, scalar_replace);\n    };\n\n    if (channel_state->index_buffer.buffer_id == buffer_id) {\n        channel_state->index_buffer.buffer_id = BufferId{};\n        dirty_index = true;\n    }\n\n    for (u32 index = 0; index < channel_state->vertex_buffers.size(); index++) {\n        auto& binding = channel_state->vertex_buffers[index];\n        if (binding.buffer_id == buffer_id) {\n            binding.buffer_id = BufferId{};\n            UpdateVertexBufferSlot(index, binding);\n            dirty_vertex_buffers.push_back(index);\n        }\n    }\n    std::ranges::for_each(channel_state->uniform_buffers, replace);\n    std::ranges::for_each(channel_state->storage_buffers, replace);\n    replace(channel_state->transform_feedback_buffers);\n    replace(channel_state->compute_uniform_buffers);\n    replace(channel_state->compute_storage_buffers);\n\n    // Mark the whole buffer as CPU written to stop tracking CPU writes\n    if (!do_not_mark) {\n        Buffer& buffer = slot_buffers[buffer_id];\n        memory_tracker.MarkRegionAsCpuModified(buffer.CpuAddr(), buffer.SizeBytes());\n    }\n\n    Unregister(buffer_id);\n\n#ifdef YUZU_LEGACY\n    if (!do_not_mark || !immediately_free) {\n#endif\n#if defined(PS5_NATIVE) && defined(EDEN_NS2_STAGE_BACKING)\n        // R2 only: do not reclaim a deleted Vulkan owner by frame age.\n        // The runtime owns the moved Buffer until real GPU completion.\n        if constexpr (!P::IS_OPENGL) {\n            runtime.RetainDeletedBuffer(slot_buffers[buffer_id]);\n        } else {\n            delayed_destruction_ring.Push(std::move(slot_buffers[buffer_id]));\n        }\n#else\n        delayed_destruction_ring.Push(std::move(slot_buffers[buffer_id]));\n#endif\n#ifdef YUZU_LEGACY\n    }\n#endif\n\n    slot_buffers.erase(buffer_id);\n\n    if constexpr (HAS_PERSISTENT_UNIFORM_BUFFER_BINDINGS) {\n        channel_state->dirty_uniform_buffers.fill(~u32{0});\n        channel_state->uniform_buffer_binding_sizes.fill({});\n    }\n\n    auto& flags = maxwell3d->dirty.flags;\n    if (dirty_index) {\n        flags[Dirty::IndexBuffer] = true;\n    }\n\n    if (dirty_vertex_buffers.size() > 0) {\n        flags[Dirty::VertexBuffers] = true;\n        for (auto index : dirty_vertex_buffers) {\n            flags[Dirty::VertexBuffer0 + index] = true;\n        }\n    }\n    channel_state->has_deleted_buffers = true;\n}"
        assert source.count(reviewed) == 1, "Channel-binding lifetime successor drift"
        source = source.replace(reviewed, prior, 1)
        raw = source.encode("utf-8")
        actual = hashlib.sha1(b"blob " + str(len(raw)).encode() + bytes([0]) + raw).hexdigest()
        assert actual == "6aa9754506ee82b4d25a4e36d4f3be646a62456b", actual
    if actual == "6aa9754506ee82b4d25a4e36d4f3be646a62456b":
        # One bounded clean CPU-write fast-path change; normalize on this
        # historical audit copy before replaying the existing GPU-50 proof.
        successor = "    if (!IsRegionGpuModified(aligned_start, aligned_end - aligned_start)) {\n        // WriteMemory's clean-page branch does exactly this mark. Re-entering\n        // it would scan the same GPU-modified ranges again under the buffer\n        // cache mutex, even though this full-page query already proved that\n        // no GPU-owned sibling bytes need a download.\n        memory_tracker.MarkRegionAsCpuModified(device_addr, size);\n        return;\n    }"
        predecessor = "    if (!IsRegionGpuModified(aligned_start, aligned_end - aligned_start)) {\n        WriteMemory(device_addr, size);\n        return;\n    }"
        assert source.count(successor) == 1, "Unexpected clean-page BufferCache delta"
        source = source.replace(successor, predecessor, 1)
        raw = source.encode("utf-8")
        actual = hashlib.sha1(b"blob " + str(len(raw)).encode() + bytes([0]) + raw).hexdigest()
        assert actual == _INTEGRATED_BUFFER_BLOB, ("Clean-page predecessor drift", actual)
    if actual == _INTEGRATED_BUFFER_BLOB:
        restore_current_overlap_guard = True
        assert len(_integrated_buffer_reversal) == 4
        for revised, historical in _integrated_buffer_reversal:
            assert source.count(revised) == 1, "Integrated native BufferCache hunk drift"
            source = source.replace(revised, historical, 1)
        raw = source.encode("utf-8")
        actual = hashlib.sha1(b"blob " + str(len(raw)).encode() + bytes([0]) + raw).hexdigest()
        assert actual == "41239f19b9e16741d49e31145c504e0086b1095e", (
            "Integrated BufferCache failed exact FC27 predecessor replay")
    # FC27 P1: reverse ONLY reviewed PS5 budget sampling / typed CPU write
    # declarations on the audit copy. Do not alter shipping C++ or defer
    # GPU-page protection. Exact two-sided blob identity is mandatory.
    if actual == "41239f19b9e16741d49e31145c504e0086b1095e":
        reviewed_p1 = [["\n\ntemplate <class P>\n#ifdef PS5_NATIVE\nvoid BufferCache<P>::TickFrame(std::optional<u64> externally_sampled_usage) {\n#else\nvoid BufferCache<P>::TickFrame() {\n#endif","\ntemplate <class P>\nvoid BufferCache<P>::TickFrame() {"],["            // The native Vulkan caller already sampled outside the cache\n            // mutex. Other backends and changed frame conditions retain the\n            // original in-lock fallback, so eviction thresholds stay exact.\n            if (externally_sampled_usage) {\n                total_used_memory = *externally_sampled_usage;\n            } else {\n                total_used_memory = runtime.GetDeviceMemoryUsage();\n            }","            total_used_memory = runtime.GetDeviceMemoryUsage();"],["template <class P>\ntemplate <typename RangeSize>\nvoid BufferCache<P>::ClaimCpuWrites(std::span<const std::pair<DAddr, RangeSize>> ranges) {","template <class P>\nvoid BufferCache<P>::ClaimCpuWrites(std::span<const std::pair<DAddr, u64>> ranges) {"]]
        assert len(reviewed_p1) == 3
        for revised, historical in reviewed_p1:
            assert source.count(revised) == 1, "FC27 P1 native BufferCache source hunk drift"
            source = source.replace(revised, historical, 1)
        data = source.encode("utf-8")
        actual = hashlib.sha1(b"blob " + str(len(data)).encode() + bytes([0]) + data).hexdigest()
        assert actual == _NOV20_BUFFER_BLOB, "FC27 P1 BufferCache exact predecessor drift"
    if actual == _NOV20_BUFFER_BLOB:
        # Restore the complete previous R2+FC27 RangeSet owner byte-for-byte.
        # Reverse in source order from the end, preserving adjacent anchors.
        assert len(nov20_buffer_reversal) == 9
        for revised, historical in reversed(nov20_buffer_reversal):
            assert source.count(revised) == 1, "Nov20 BufferCache successor hunk drift"
            source = source.replace(revised, historical, 1)
        data = source.encode("utf-8")
        actual = hashlib.sha1(b"blob " + str(len(data)).encode() + bytes([0]) + data).hexdigest()
        assert actual == _PS5_RANGE_API_BUFFER_BLOB, (
            "Nov20 BufferCache exact predecessor reconstruction drift")
    if actual == _PS5_RANGE_API_BUFFER_BLOB:
        for revised, historical in ps5_range_api_reversal:
            assert source.count(revised) == 1, "Reviewed RangeSet ABI adaptation drift"
            source = source.replace(revised, historical, 1)
        data = source.encode("utf-8")
        actual = hashlib.sha1(b"blob " + str(len(data)).encode() + bytes([0]) + data).hexdigest()
        assert actual == _FC27_FAST_WRITE_BUFFER_BLOB, (
            "RangeSet ABI reversal modified unrelated historical BufferCache bytes")
    if actual == _FC27_FAST_WRITE_BUFFER_BLOB:
        for inserted, baseline in fc27_fast_write_reversal:
            assert source.count(inserted) == 1, "FC27 clean-page fastpath hunk drift"
            source = source.replace(inserted, baseline, 1)
        raw = source.encode("utf-8")
        restored = hashlib.sha1(b"blob " + str(len(raw)).encode() + bytes([0]) + raw).hexdigest()
        assert restored == _FC27_SIBLING_BUFFER_BLOB, "FC27 fastpath reversal changed unrelated bytes"
        actual = restored
    if actual == _FC27_SIBLING_BUFFER_BLOB:
        for inserted, baseline in fc27_sibling_page_reversal:
            assert source.count(inserted) == 1, "FC27 sibling-page hunk drift"
            source = source.replace(inserted, baseline, 1)
        raw = source.encode("utf-8")
        restored = hashlib.sha1(b"blob " + str(len(raw)).encode() + bytes([0]) + raw).hexdigest()
        assert restored == _FC27_BUFFER_BLOB, "FC27 sibling-page reversal changed unrelated bytes"
        actual = restored
    if actual == _FC27_BUFFER_BLOB:
        for inserted, baseline in fc27_cpu_write_reversal:
            assert source.count(inserted) == 1, "FC27 CPU-write hunk drift"
            source = source.replace(inserted, baseline, 1)
        raw = source.encode("utf-8")
        restored = hashlib.sha1(b"blob " + str(len(raw)).encode() + bytes([0]) + raw).hexdigest()
        assert restored == _PRODUCTION_BUFFER_BLOB, "FC27 BufferCache reversal changed unrelated bytes"
    else:
        assert actual == _PRODUCTION_BUFFER_BLOB, "Production R2 buffer-cache owner drift"
    assert len(r437_r2_reversal) == 5
    for inserted, baseline in reversed(r437_r2_reversal):
        assert source.count(inserted) == 1, "Production R2 hunk drift"
        source = source.replace(inserted, baseline, 1)
    if restore_current_overlap_guard:
        overlap_guard = _integrated_buffer_reversal[1][0]
        overlap_anchor = "    const bool source_dirty = IsRegionRegistered(*cpu_src_address, amount);"
        assert source.count(overlap_guard) == 0
        assert source.count(overlap_anchor) == 1
        source = source.replace(overlap_anchor, overlap_guard + overlap_anchor, 1)
    return source
