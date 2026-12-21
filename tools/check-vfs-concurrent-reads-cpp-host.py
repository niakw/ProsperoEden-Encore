#!/usr/bin/env python3
"""Compile and run the real concurrent real-VFS read sources on the host.

Covers Lichii #3166 / 617b3864, adapted via Eglantine #1280 patch 04:
- IOFile::ReadAt uses positional POSIX pread (or Windows overlapped I/O) and
  leaves the stdio file position unchanged.
- Read-only RealVfsFile::Read runs outside the VFS list lock with active-read
  and pending-close coordination.
- Delete/rename wait for active readers, eviction skips active references.

The fixture links the real file.cpp, vfs_real.cpp and vfs.cpp against
std::filesystem-backed Common::FS helpers. Host-only: no PS5 build, no console
result and no Windows overlapped-I/O execution.
"""
from pathlib import Path
import os
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "vendor/encore-active/eden/src"
FILE_CPP = SRC / "common/fs/file.cpp"
FILE_H = SRC / "common/fs/file.h"
VFS_CPP = SRC / "core/file_sys/vfs/vfs_real.cpp"
VFS_H = SRC / "core/file_sys/vfs/vfs_real.h"
BASE_CPP = SRC / "core/file_sys/vfs/vfs.cpp"
MANIFEST = ROOT / "vendor/encore-active/eden/tooling/active-tu-overrides.txt"
FIXTURE = ROOT / "tools/fixtures/vfs-concurrent-reads-host.cpp"

text_file_cpp = FILE_CPP.read_text()
text_file_h = FILE_H.read_text()
text_vfs_cpp = VFS_CPP.read_text()
text_vfs_h = VFS_H.read_text()

# Source contract for positional IOFile reads.
assert "size_t IOFile::ReadAt(u64 offset, std::span<u8> data) const {" in text_file_cpp
assert "const ssize_t n = ::pread(fd, data.data() + total_read, chunk," in text_file_cpp
assert "static_cast<off_t>(offset + total_read));" in text_file_cpp
assert "if (errno == EINTR)" in text_file_cpp
assert "#include <algorithm>" in text_file_cpp
assert "#include <limits>" in text_file_cpp
assert "size_t ReadAt(u64 offset, std::span<u8> data) const;" in text_file_h
assert "#ifdef _WIN32\n    void* overlapped_handle = nullptr;\n#endif" in text_file_h

# Source contract for concurrent real VFS reads and close coordination.
assert "size_t active_reads{};" in text_vfs_h
assert "size_t pending_closes{};" in text_vfs_h
assert "std::condition_variable reads_cv;" in text_vfs_h
assert "void RefreshReferenceLocked(" in text_vfs_h
assert "void CloseCachedReferenceLocked(" in text_vfs_h
assert "void CloseReferenceLocked(" in text_vfs_h
assert "std::unique_lock<std::mutex> RefreshReference" not in text_vfs_h
read_start = text_vfs_cpp.index("std::size_t RealVfsFile::Read(u8* data, std::size_t length, "
                                "std::size_t offset) const {")
read_body = text_vfs_cpp[read_start:text_vfs_cpp.index("\nstd::size_t RealVfsFile::Write(", read_start)]
assert "if (!IsWritable()) {" in read_body
assert "state->reads_cv.wait(lk, [this] { return reference->pending_closes == 0; });" in read_body
assert read_body.index("state->reads_cv.wait") < read_body.index("io_file = reference->file;")
assert "reference->active_reads++;" in read_body
assert read_body.index("io_file = reference->file;") < read_body.index("io_file->ReadAt(")
assert "if (--reference->active_reads == 0 && reference->pending_closes > 0)" in read_body
assert "state->reads_cv.notify_all();" in read_body
close_start = text_vfs_cpp.index("void RealVfsFilesystem::CloseCachedReferenceLocked(")
close_body = text_vfs_cpp[close_start:text_vfs_cpp.index("\nvoid RealVfsFilesystem::CloseReferenceLocked(",
                                                         close_start)]
assert "reference->pending_closes++;" in close_body
assert "reads_cv.wait(lock, [&] { return reference->active_reads == 0; });" in close_body
assert "lock.unlock();\n        keep_alive.reset();\n        lock.lock();" in close_body
assert "struct RealVfsSharedState {" in text_vfs_h
assert "std::atomic_bool alive{true};" in text_vfs_h
assert "state->alive.store(false);" in text_vfs_cpp
assert "RealVfsFilesystem::DropReference(*state, std::move(reference));" in text_vfs_cpp
assert "if (!state.alive.load())" in text_vfs_cpp
evict_start = text_vfs_cpp.index("void RealVfsFilesystem::EvictSingleReferenceLocked(RealVfsSharedState& state) {")
evict_body = text_vfs_cpp[evict_start:text_vfs_cpp.index("\nvoid RealVfsFilesystem::InsertReferenceIntoListLocked(",
                                                          evict_start)]
assert "it->active_reads == 0 && it->pending_closes == 0" in evict_body
move_start = text_vfs_cpp.index("bool RealVfsFilesystem::MoveFileLocked(")
move_body = text_vfs_cpp[move_start:text_vfs_cpp.index("\nvoid RealVfsFilesystem::RefreshReferenceLocked(", move_start)]
assert "if (!FS::RenameFile(old_path, new_path)) {" in move_body
assert move_body.index("if (!FS::RenameFile(old_path, new_path))") < move_body.index(
    "CloseCachedReferenceLocked(state, lk, old_path);", move_body.index("#ifndef _WIN32"))
delete_start = text_vfs_cpp.index("bool RealVfsFilesystem::DeleteFile(std::string_view path_) {")
delete_body = text_vfs_cpp[delete_start:text_vfs_cpp.index("\nVirtualDir RealVfsFilesystem::OpenDirectory(",
                                                           delete_start)]
assert "std::unique_lock lk{state->list_lock};" in delete_body
assert delete_body.index("#ifdef _WIN32") < delete_body.index("state->cache.erase(path);")
assert "common/fs/file.cpp" in MANIFEST.read_text().splitlines()

compiler = (shutil.which("clang++-18") or shutil.which("clang++") or
            shutil.which("g++") or shutil.which("c++"))
assert compiler, "a C++20 host compiler is required"

fmt_stub = r'''#pragma once
#include <cstddef>
#include <string_view>
#include <type_traits>
#define FMT_VERSION 100000
namespace fmt {
using string_view = std::string_view;
struct format_args {};
struct format_parse_context {
    const char* begin() const { return nullptr; }
};
struct format_string_base {
    const char* s{};
    constexpr format_string_base(const char* value) : s{value} {}
    constexpr const char* get() const { return s; }
};
template <typename... Args> using format_string = format_string_base;
template <typename... Args> format_args make_format_args(const Args&...) { return {}; }
template <typename T, typename Enable = void> struct formatter {
    constexpr auto parse(format_parse_context& ctx) { return ctx.begin(); }
    template <typename FormatContext> auto format(const T&, FormatContext& ctx) const {
        return ctx.out();
    }
};
template <typename Out, typename... Args>
Out format_to(Out out, const char*, const Args&...) { return out; }
template <typename... Args> std::string format(const char*, const Args&...) { return {}; }
} // namespace fmt
'''

with tempfile.TemporaryDirectory(prefix="encore-vfs-concurrent-") as scratch:
    scratch_path = Path(scratch)
    stub = scratch_path / "stub/fmt/ranges.h"
    stub.parent.mkdir(parents=True)
    stub.write_text(fmt_stub)
    for opt in ("-O0", "-O2"):
        exe = scratch_path / f"vfs-concurrent-{opt[1:]}"
        command = [
            compiler, "-std=c++20", opt, "-g", "-Wall", "-Wextra",
            "-fsanitize=address,undefined", "-fno-sanitize-recover=all",
            "-I", str(scratch_path / "stub"), "-I", str(SRC),
            str(FIXTURE), str(FILE_CPP), str(VFS_CPP), str(BASE_CPP),
            "-o", str(exe), "-pthread",
        ]
        built = subprocess.run(command, capture_output=True, text=True, timeout=180)
        assert built.returncode == 0, (opt, built.stderr[-6000:])
        env = dict(os.environ)
        env.setdefault("ASAN_OPTIONS", "detect_leaks=0")
        run = subprocess.run([str(exe)], capture_output=True, text=True, timeout=180, env=env)
        assert run.returncode == 0, (opt, run.stdout, run.stderr[-4000:])
        for marker in ("VFS_READ_AT_HOST_PASS", "VFS_CONCURRENT_DELETE_HOST_PASS",
                       "VFS_CONCURRENT_RENAME_DELETE_HOST_PASS"):
            assert marker in run.stdout, (opt, marker, run.stdout)

print("VFS_CONCURRENT_READS_HOST_PASS read_at=1 concurrent_reads=1 delete_wait=1 "
      "rename_delete=1 manifest=1 sanitizers=address,undefined opt=O0,O2 ps5=unverified windows=unverified")
