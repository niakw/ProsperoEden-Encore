// Host fixture for concurrent real VFS reads (Lichii #3166 / 617b3864, via
// Eglantine #1280 patch 04). The real Common::FS::IOFile and
// FileSys::RealVfsFilesystem sources are compiled against std::filesystem
// mappings of the Common::FS helpers; the code under test is unchanged.
#include <algorithm>
#include <array>
#include <atomic>
#include <cassert>
#include <chrono>
#include <cstdio>
#include <cstdlib>
#include <filesystem>
#include <memory>
#include <string>
#include <string_view>
#include <thread>
#include <vector>

#include "common/fs/file.h"
#include "common/fs/fs.h"
#include "common/fs/path_util.h"
#include "common/logging.h"
#include "core/file_sys/vfs/vfs_real.h"

void AssertFailSoftImpl() { std::abort(); }
void AssertFatalImpl() { std::abort(); }

namespace Common::Log {
void FmtLogMessageImpl(Class, Level, const char*, unsigned int, const char*, fmt::string_view,
                       const fmt::format_args&) {}
} // namespace Common::Log

namespace Common::FS {

namespace fs = std::filesystem;

std::u8string ToU8String(std::string_view utf8_string) {
    return std::u8string(reinterpret_cast<const char8_t*>(utf8_string.data()), utf8_string.size());
}

std::string PathToUTF8String(const fs::path& path) {
    return path.string();
}

bool Exists(const fs::path& path) {
    std::error_code ec;
    return fs::exists(path, ec);
}

bool IsFile(const fs::path& path) {
    std::error_code ec;
    return fs::is_regular_file(path, ec);
}

bool IsDir(const fs::path& path) {
    std::error_code ec;
    return fs::is_directory(path, ec);
}

bool NewFile(const fs::path& path, u64 size) {
    IOFile io_file{path, FileAccessMode::Write, FileType::BinaryFile};
    if (!io_file.IsOpen()) {
        return false;
    }
    if (size > 0 && !io_file.SetSize(size)) {
        return false;
    }
    io_file.Close();
    return true;
}

bool RemoveFile(const fs::path& path) {
    std::error_code ec;
    return fs::remove(path, ec) && !ec;
}

bool RenameFile(const fs::path& old_path, const fs::path& new_path) {
    std::error_code ec;
    fs::rename(old_path, new_path, ec);
    return !ec;
}

std::shared_ptr<IOFile> FileOpen(const fs::path& path, FileAccessMode mode, FileType type,
                                 FileShareFlag flag) {
    auto file = std::make_shared<IOFile>(path, mode, type, flag);
    if (!file->IsOpen()) {
        return nullptr;
    }
    return file;
}

bool CreateDirs(const fs::path& path) {
    std::error_code ec;
    fs::create_directories(path, ec);
    return !ec;
}

bool CreateParentDirs(const fs::path& path) {
    return CreateDirs(path.parent_path());
}

bool RemoveDir(const fs::path& path) {
    std::error_code ec;
    return fs::remove(path, ec) && !ec;
}

bool RemoveDirRecursively(const fs::path& path) {
    std::error_code ec;
    fs::remove_all(path, ec);
    return !ec;
}

bool RenameDir(const fs::path& old_path, const fs::path& new_path) {
    return RenameFile(old_path, new_path);
}

void IterateDirEntries(const fs::path& path, const DirEntryCallable& callback,
                       DirEntryFilter filter) {
    std::error_code ec;
    for (const auto& entry : fs::directory_iterator(path, ec)) {
        std::error_code type_ec;
        const bool is_file = entry.is_regular_file(type_ec);
        const bool selected =
            is_file ? static_cast<bool>(filter & DirEntryFilter::File)
                    : static_cast<bool>(filter & DirEntryFilter::Directory);
        if (selected && !callback(entry)) {
            break;
        }
    }
}

std::string_view RemoveTrailingSlash(std::string_view path) {
    while (path.size() > 1 && (path.back() == '/' || path.back() == '\\')) {
        path.remove_suffix(1);
    }
    return path;
}

std::vector<std::string> SplitPathComponentsCopy(std::string_view filename) {
    std::vector<std::string> out;
    std::size_t begin = 0;
    while (begin < filename.size()) {
        while (begin < filename.size() && (filename[begin] == '/' || filename[begin] == '\\')) {
            ++begin;
        }
        std::size_t end = begin;
        while (end < filename.size() && filename[end] != '/' && filename[end] != '\\') {
            ++end;
        }
        if (end > begin) {
            out.emplace_back(filename.substr(begin, end - begin));
        }
        begin = end;
    }
    return out;
}

std::string SanitizePath(std::string_view path, DirectorySeparator) {
    std::string out;
    out.reserve(path.size());
    for (char ch : path) {
        const char normalized = ch == '\\' ? '/' : ch;
        if (normalized == '/' && !out.empty() && out.back() == '/') {
            continue;
        }
        out.push_back(normalized);
    }
    while (out.size() > 1 && out.back() == '/') {
        out.pop_back();
    }
    return out;
}

std::string GetParentPath(std::string_view path) {
    const auto pos = path.find_last_of("/\\");
    if (pos == std::string_view::npos) {
        return {};
    }
    return std::string{path.substr(0, pos)};
}

std::vector<std::string_view> SplitPathComponents(std::string_view filename) {
    std::vector<std::string_view> out;
    std::size_t begin = 0;
    while (begin < filename.size()) {
        while (begin < filename.size() && (filename[begin] == '/' || filename[begin] == '\\')) {
            ++begin;
        }
        std::size_t end = begin;
        while (end < filename.size() && filename[end] != '/' && filename[end] != '\\') {
            ++end;
        }
        if (end > begin) {
            out.emplace_back(filename.substr(begin, end - begin));
        }
        begin = end;
    }
    return out;
}

std::string_view GetPathWithoutTop(std::string_view path) {
    const auto pos = path.find_first_of("/\\");
    if (pos == std::string_view::npos) {
        return {};
    }
    return path.substr(pos + 1);
}

} // namespace Common::FS

namespace {

namespace fs = std::filesystem;

struct TempDir {
    fs::path path = fs::temp_directory_path() /
                    ("vfs-read-at-" +
                     std::to_string(std::chrono::steady_clock::now().time_since_epoch().count()));
    TempDir() { fs::create_directories(path); }
    ~TempDir() {
        std::error_code ec;
        fs::remove_all(path, ec);
    }
};

std::vector<u8> Pattern(std::size_t size) {
    std::vector<u8> bytes(size);
    for (std::size_t i = 0; i < size; ++i) {
        bytes[i] = static_cast<u8>((i * 37 + (i >> 8) * 11) & 0xff);
    }
    return bytes;
}

void WriteFile(const fs::path& path, const std::vector<u8>& bytes) {
    Common::FS::IOFile file{path, Common::FS::FileAccessMode::Write,
                            Common::FS::FileType::BinaryFile};
    assert(file.IsOpen());
    assert(file.WriteSpan<u8>(bytes) == bytes.size());
    file.Close();
}

void TestReadAt() {
    TempDir dir;
    const auto path = dir.path / "data.bin";
    const auto bytes = Pattern(256 * 1024);
    WriteFile(path, bytes);

    Common::FS::IOFile file{path, Common::FS::FileAccessMode::Read,
                            Common::FS::FileType::BinaryFile};
    assert(file.IsOpen());
    assert(file.Tell() == 0);

    std::array<u8, 37> first{};
    assert(file.ReadAt(1234, first) == first.size());
    assert(std::equal(first.begin(), first.end(), bytes.begin() + 1234));
    assert(file.Tell() == 0);

    std::array<u8, 16> tail{};
    assert(file.ReadAt(bytes.size() - 5, tail) == 5);
    assert(std::equal(tail.begin(), tail.begin() + 5, bytes.end() - 5));
    assert(file.ReadAt(bytes.size() + 100, tail) == 0);

    std::atomic<bool> ok{true};
    std::vector<std::thread> readers;
    for (u32 t = 0; t < 8; ++t) {
        readers.emplace_back([&, t] {
            std::array<u8, 96> chunk{};
            for (u32 i = 0; i < 4000; ++i) {
                const std::size_t offset = (t * 4099 + i * 131) % (bytes.size() - chunk.size());
                if (file.ReadAt(offset, chunk) != chunk.size() ||
                    !std::equal(chunk.begin(), chunk.end(), bytes.begin() + offset)) {
                    ok = false;
                    return;
                }
            }
        });
    }
    for (auto& reader : readers) {
        reader.join();
    }
    assert(ok);

    assert(file.Seek(0));
    std::array<u8, 32> prefix{};
    assert(file.ReadSpan<u8>(prefix) == prefix.size());
    assert(std::equal(prefix.begin(), prefix.end(), bytes.begin()));
    std::puts("VFS_READ_AT_HOST_PASS");
}

void TestConcurrentDelete() {
    TempDir dir;
    const auto path = dir.path / "concurrent.bin";
    const auto bytes = Pattern(128 * 1024);
    WriteFile(path, bytes);

    FileSys::RealVfsFilesystem vfs;
    auto file = vfs.OpenFile(path.string(), FileSys::OpenMode::Read);
    assert(file != nullptr);
    assert(file->GetSize() == bytes.size());

    std::atomic<bool> ok{true};
    std::atomic<u32> ready{};
    std::atomic<bool> go{};
    std::vector<std::thread> readers;
    for (u32 t = 0; t < 6; ++t) {
        readers.emplace_back([&, t] {
            ready.fetch_add(1);
            while (!go.load()) {
                std::this_thread::yield();
            }
            std::array<u8, 64> chunk{};
            for (u32 i = 0; i < 3000; ++i) {
                const std::size_t offset = (t * 7919 + i * 257) % (bytes.size() - chunk.size());
                if (file->Read(chunk.data(), chunk.size(), offset) != chunk.size() ||
                    !std::equal(chunk.begin(), chunk.end(), bytes.begin() + offset)) {
                    ok = false;
                    return;
                }
            }
        });
    }
    while (ready.load() != readers.size()) {
        std::this_thread::yield();
    }
    go.store(true);
    assert(vfs.DeleteFile(path.string()));
    for (auto& reader : readers) {
        reader.join();
    }
    assert(ok);
    assert(file->Read(nullptr, 0, 0) == 0);
    std::puts("VFS_CONCURRENT_DELETE_HOST_PASS");
}

void TestConcurrentRenameDelete() {
    TempDir dir;
    FileSys::RealVfsFilesystem vfs;
    const auto source = dir.path / "source.bin";
    const auto destination = dir.path / "destination.bin";
    const auto bytes = Pattern(64 * 1024);

    for (u32 round = 0; round < 40; ++round) {
        WriteFile(source, bytes);
        auto file = vfs.OpenFile(source.string(), FileSys::OpenMode::Read);
        assert(file != nullptr);
        std::atomic<bool> stop{};
        std::atomic<bool> ok{true};
        std::thread reader{[&] {
            std::array<u8, 128> chunk{};
            while (!stop.load()) {
                const std::size_t offset =
                    (round * 97 + chunk[0]) % (bytes.size() - chunk.size());
                const auto read = file->Read(chunk.data(), chunk.size(), offset);
                if (read != 0 &&
                    (read != chunk.size() ||
                     !std::equal(chunk.begin(), chunk.end(), bytes.begin() + offset))) {
                    ok = false;
                    return;
                }
            }
        }};
        if (round % 2 == 0) {
            auto moved = vfs.MoveFile(source.string(), destination.string());
            assert(moved != nullptr);
            stop.store(true);
            reader.join();
            assert(vfs.DeleteFile(destination.string()));
        } else {
            assert(vfs.DeleteFile(source.string()));
            stop.store(true);
            reader.join();
        }
        file.reset();
        assert(ok);
    }
    std::puts("VFS_CONCURRENT_RENAME_DELETE_HOST_PASS");
}

} // namespace

int main() {
    TestReadAt();
    TestConcurrentDelete();
    TestConcurrentRenameDelete();
    return 0;
}
