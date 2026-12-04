#include "core/file_sys/romfs_factory.h"
// SPDX-License-Identifier: GPL-3.0-or-later
// Exercise native adapter WITHOUT linking a PS5 renderer/loader.
#include "nup_v1_native_vfs.h"
#include "nup_v1_native_content.h"
#include "nup_v1_native_aoc.h"
#include "nup_v1_native_loader.h"
#include "common/settings.h"
#include "core/loader/loader.h"
#include "core/file_sys/romfs.h"
#include "core/file_sys/control_metadata.h"
#include "core/file_sys/vfs/vfs.h"
#include "core/file_sys/vfs/vfs_layered.h"

#include <algorithm>
#include <atomic>
#include <cassert>
#include <cstdint>
#include <fstream>
#include <iostream>
#include <iterator>
#include <span>
#include <string>
#include <string_view>
#include <thread>
#include <vector>

class MemoryFile final : public FileSys::VfsFile {
public:
    explicit MemoryFile(std::vector<u8> bytes) : bytes_(std::move(bytes)) {}
    std::string GetName() const override { return "fixture.nup"; }
    std::size_t GetSize() const override { return bytes_.size(); }
    bool Resize(std::size_t) override { return false; }
    FileSys::VirtualDir GetContainingDirectory() const override { return {}; }
    bool IsWritable() const override { return false; }
    bool IsReadable() const override { return true; }
    std::size_t Read(u8* dst, std::size_t count, std::size_t pos) const override {
        if (pos > bytes_.size()) return 0;
        const auto n = (std::min)(count, bytes_.size() - pos);
        if (n) std::copy_n(bytes_.data() + pos, n, dst);
        bytes_read_.fetch_add(n, std::memory_order_relaxed);
        return n;
    }
    std::size_t Write(const u8*, std::size_t, std::size_t) override { return 0; }
    bool Rename(std::string_view) override { return false; }
    std::uint64_t BytesRead() const {
        return bytes_read_.load(std::memory_order_relaxed);
    }
    void ResetReadCount() const {
        bytes_read_.store(0, std::memory_order_relaxed);
    }
    // Read-only API does not imply externally immutable backing bytes.
    void Corrupt(std::string_view old) {
        auto it = std::search(bytes_.begin(), bytes_.end(), old.begin(), old.end());
        assert(it != bytes_.end());
        *it ^= 1;
    }
private:
    std::vector<u8> bytes_;
    mutable std::atomic<std::uint64_t> bytes_read_{};
};

// Host-only stub: checks that the bridge forwards the correct VFS tree.
// This is intentionally NOT the real RomFS serializer. Native-header syntax
// compilation checks the actual CreateRomFS API separately.
namespace FileSys {
VirtualFile CreateRomFS(VirtualDir directory, VirtualDir extension) {
    if (!directory || extension) return {};
    std::string serialized;
    for (const auto& f : directory->GetFiles()) {
        std::string data(f->GetSize(), '\0');
        if (!data.empty() &&
            f->Read(reinterpret_cast<u8*>(data.data()), data.size(), 0) != data.size())
            return {};
        serialized += f->GetName() + "=" + data + "\n";
    }
    return std::make_shared<MemoryFile>(
        std::vector<u8>(serialized.begin(), serialized.end()));
}
} // namespace FileSys

std::vector<u8> Load(const char* path) {
    std::ifstream input(path, std::ios::binary);
    assert(input);
    return {std::istreambuf_iterator<char>(input), std::istreambuf_iterator<char>()};
}

std::string Read(const FileSys::VirtualFile& file) {
    assert(file && file->IsReadable() && !file->IsWritable());
    std::string bytes(file->GetSize(), '\0');
    if (!bytes.empty())
        assert(file->Read(reinterpret_cast<u8*>(bytes.data()), bytes.size(), 0) == bytes.size());
    return bytes;
}

// P5-only factory test: never instrument or modify the vendor loader.
// This stand-in records whether non-NUP inputs kept the original route.
static int original_loader_calls = 0;
namespace Loader {
std::unique_ptr<AppLoader> EdenOriginalGetLoader(
    Core::System&, FileSys::VirtualFile, u64, std::size_t) {
    ++original_loader_calls;
    return {};
}
std::unique_ptr<AppLoader> GetLoader(
    Core::System&, FileSys::VirtualFile, u64, std::size_t);
} // namespace Loader

int main(int argc, char** argv) {
    assert(argc >= 21 && argc <= 32);
    auto input = std::make_shared<MemoryFile>(Load(argv[1]));
    // File recognition must be based on the superblock, not .nup extension.
    // This cheap probe does not replace the full archive validation.
    assert(Eden::NupV1::Native::HasNupV1Header(input));
    // The prepared, OFF-by-default factory is tested on host for strict
    // dispatch and no regressions in the ordinary vendor loader route.
    Core::System factory_system;
    auto normal_selection = std::make_shared<MemoryFile>(std::vector<u8>(0x80));
    assert(!Loader::GetLoader(factory_system, normal_selection, 0, 0));
    assert(original_loader_calls == 1);
    auto valid_nup_routed = Loader::GetLoader(
        factory_system, std::make_shared<MemoryFile>(Load(argv[3])), 0, 0);
    assert(valid_nup_routed);
    assert(original_loader_calls == 1);
    u64 routed_title{};
    assert(valid_nup_routed->ReadProgramId(routed_title) ==
           Loader::ResultStatus::Success);
    assert(routed_title == 0x0100123400000000ULL);
    assert(!Loader::GetLoader(factory_system,
        std::make_shared<MemoryFile>(Load(argv[3])),
        0x0100123400002000ULL, 0));
    assert(!Loader::GetLoader(factory_system,
        std::make_shared<MemoryFile>(Load(argv[3])), 0, 1));
    assert(!Loader::GetLoader(factory_system,
        std::make_shared<MemoryFile>(Load(argv[5])), 0, 0));
    assert(original_loader_calls == 1);

    assert(!Eden::NupV1::Native::HasNupV1Header(
        std::make_shared<MemoryFile>(std::vector<u8>(0x80, 0))));
    auto bad_magic = Load(argv[1]);
    bad_magic[0] = 'X';
    assert(!Eden::NupV1::Native::HasNupV1Header(
        std::make_shared<MemoryFile>(std::move(bad_magic))));
    auto bad_size = Load(argv[1]);
    bad_size[0x40] ^= 1;
    assert(!Eden::NupV1::Native::HasNupV1Header(
        std::make_shared<MemoryFile>(std::move(bad_size))));
    // A valid superblock with packages from incompatible applications
    // passes this probe, but its full Mount::Open will reject it.
    assert(Eden::NupV1::Native::HasNupV1Header(
        std::make_shared<MemoryFile>(Load(argv[4]))));
    std::string error;
    auto mount = Eden::NupV1::Native::Mount::Open(input, &error);
    assert(mount && error.empty());
    assert(mount->Packages().size() == 3);
    // ContentSet is a common NS1/NS2 handoff, not an installed loader.
    Eden::NupV1::Native::ContentSet content{mount};
    assert(!content.HasExecutableMain()); // synthetic fixture lacks ExeFS
    assert(!content.ExeFS());
    assert(content.AddOns().size() == 1);
    assert(content.AddOns().front().package_index == 2);
    assert(content.AddOns().front().romfs);
    assert(content.AddOns().front().romfs->GetFile("state.bin"));
    // Test serializer is a sentinel: verifies selected VFS contents only.
    assert(Read(content.CreateRomFS()) == "state.bin=latest-v3\n");
    assert(Read(content.CreateAddOnRomFS(2)) == "state.bin=addon-aoc\n");
    assert(!content.CreateAddOnRomFS(0));
    using Eden::NupV1::ContentView;
    assert(!mount->Effective(ContentView::ExeFS));
    assert(!mount->PackageView(100, ContentView::RomFS));


    if (argc >= 24) {
        // A real NS1 base may coexist with a legacy update ExeFS AND an
        // authenticated Switch 2 Edition program1. Select the NS2 owner,
        // not the valid but wrong NS1 base/update executable.
        auto mixed_mount = Eden::NupV1::Native::Mount::Open(
            std::make_shared<MemoryFile>(Load(argv[23])), &error);
        assert(mixed_mount && error.empty());
        Eden::NupV1::Native::ContentSet mixed{
            mixed_mount, 0x0400123400000001ULL};
        assert(mixed.HasExecutableMain());
        const auto selected = mixed.ExeFS();
        assert(selected);
        assert(Read(selected->GetFile("main")) == "native-main");
        assert(Read(selected->GetFile("main.npdm")) == "switch2-npdm");
        assert(Read(mixed.CreateRomFS()).find("state.bin=native-state\n") !=
               std::string::npos);
        assert(mixed.AddOns().size() == 1);
        auto selected_loader = Eden::NupV1::Native::NupAppLoader::Open(
            std::make_shared<MemoryFile>(Load(argv[23])), &error);
        assert(selected_loader && error.empty());
        u64 selected_id{};
        assert(selected_loader->ReadProgramId(selected_id) ==
               Loader::ResultStatus::Success);
        assert(selected_id == 0x0400123400000001ULL);
    }

    if (argc >= 25) {
        // Lichii SelectProgram keeps a verified native base when a newer
        // package contains the matching legacy NS1 executable. This models
        // Switch 2 Edition archives whose update metadata remains 01-platform.
        auto native_base_mount = Eden::NupV1::Native::Mount::Open(
            std::make_shared<MemoryFile>(Load(argv[24])), &error);
        assert(native_base_mount && error.empty());
        Eden::NupV1::Native::ContentSet native_base{native_base_mount};
        assert(native_base.HasExecutableMain());
        const auto selected = native_base.ExeFS();
        assert(selected);
        assert(Read(selected->GetFile("main")) == "native-base-main");
        assert(Read(selected->GetFile("main.npdm")) == "switch2-npdm");
        auto selected_loader = Eden::NupV1::Native::NupAppLoader::Open(
            std::make_shared<MemoryFile>(Load(argv[24])), &error);
        assert(selected_loader && error.empty());
        u64 selected_id{};
        assert(selected_loader->ReadProgramId(selected_id) ==
               Loader::ResultStatus::Success);
        assert(selected_id == 0x0400123400000001ULL);
    }

    if (argc >= 26) {
        // Same-ID Switch 2 Editions can ship authored Ounce control in the
        // update while retaining the legacy/base ApplicationId. The update
        // NACP must win without changing NPDM program identity or display art.
        auto update_control_loader = Eden::NupV1::Native::NupAppLoader::Open(
            std::make_shared<MemoryFile>(Load(argv[25])), &error);
        assert(update_control_loader && error.empty());
        u64 update_control_id{};
        assert(update_control_loader->ReadProgramId(update_control_id) ==
               Loader::ResultStatus::Success);
        assert(update_control_id == 0x0100123400000000ULL);
        FileSys::NACP update_control;
        assert(update_control_loader->ReadControlData(update_control) ==
               Loader::ResultStatus::Success);
        assert(update_control.IsValidForHostTest());
        assert(update_control.GetDLCBaseTitleId() == 0x0100123400003000ULL);
    }

    if (argc >= 27) {
        // Wrapped Edition topology is accepted only after the same NPDM proof.
        auto wrapped_loader = Eden::NupV1::Native::NupAppLoader::Open(
            std::make_shared<MemoryFile>(Load(argv[26])), &error);
        assert(wrapped_loader && error.empty());
        u64 wrapped_id{};
        assert(wrapped_loader->ReadProgramId(wrapped_id) == Loader::ResultStatus::Success);
        assert(wrapped_id == 0x0400123400000001ULL);
        FileSys::VirtualFile wrapped_romfs;
        assert(wrapped_loader->ReadRomFS(wrapped_romfs) == Loader::ResultStatus::Success);
        assert(wrapped_romfs);
    }

    if (argc >= 30) {
        auto inverse_mount = Eden::NupV1::Native::Mount::Open(
            std::make_shared<MemoryFile>(Load(argv[27])), &error);
        assert(inverse_mount && error.empty());
        auto inverse_loader = Eden::NupV1::Native::NupAppLoader::Open(
            std::make_shared<MemoryFile>(Load(argv[27])), &error);
        assert(inverse_loader && error.empty());
        u64 inverse_id{};
        assert(inverse_loader->ReadProgramId(inverse_id) == Loader::ResultStatus::Success);
        assert(inverse_id == 0x0400123400000001ULL);
        Eden::NupV1::Native::ContentSet inverse{inverse_mount};
        assert(Read(inverse.ExeFS()->GetFile("main")) == "native-base-main");
        Eden::NupV1::Native::ContentSet scoped_inverse{inverse_mount, inverse_id};
        assert(Read(scoped_inverse.CreateRomFS(true)).find("bonus.bin=inverse-upgrade\n") !=
               std::string::npos);
        assert(Read(scoped_inverse.CreateRomFS(false)).find("bonus.bin=") == std::string::npos);
        assert(Read(scoped_inverse.CreateRomFS(true)).find("foreign.bin=") == std::string::npos);
        assert(Read(inverse.CreateRomFS(true)).find("bonus.bin=") == std::string::npos);
        FileSys::VirtualFile inverse_romfs;
        assert(inverse_loader->ReadRomFS(inverse_romfs) == Loader::ResultStatus::Success);
        assert(Read(inverse_romfs).find("bonus.bin=inverse-upgrade\n") != std::string::npos);
        for (int i = 28; i <= 29; ++i) {
            error.clear();
            assert(!Eden::NupV1::Native::Mount::Open(
                std::make_shared<MemoryFile>(Load(argv[i])), &error));
            assert(error == "unrelated base/update title ID");
        }
        error.clear();
    }

    // A standalone NS1 update can contain an ordinary, valid NS1 ExeFS and
    // a separate NPDM-verified Switch 2 program1. Prefer the latter, then
    // overlay program1 resources without losing shared update assets.
    auto edition_mount = Eden::NupV1::Native::Mount::Open(
        std::make_shared<MemoryFile>(Load(argv[20])), &error);
    assert(edition_mount && error.empty());
    Eden::NupV1::Native::ContentSet edition{edition_mount};
    assert(edition.HasExecutableMain());
    const auto edition_exefs = edition.ExeFS();
    assert(edition_exefs);
    assert(Read(edition_exefs->GetFile("main")) == "native-main");
    assert(Read(edition_exefs->GetFile("main.npdm")) == "switch2-npdm");
    assert(Read(edition.CreateRomFS()) == "state.bin=native-state\n");
    // The selected 04-platform NPDM must retain the 01-platform
    // standalone-update AoC family, but only with the verified program ID.
    Eden::NupV1::Native::ContentSet scoped_edition{
        edition_mount, 0x0400123400000001ULL};
    assert(scoped_edition.AddOns().size() == 1);
    assert(Read(scoped_edition.CreateAddOnRomFS(1)) == "bonus.bin=edition-addon\n");
    Eden::NupV1::Native::ContentSet foreign_edition{
        edition_mount, 0x0400123400002001ULL};
    assert(foreign_edition.AddOns().empty());
    Eden::NupV1::Native::AddOnIndex embedded_service{
        edition_mount, 0x0400123400000001ULL};
    assert(embedded_service.BaseId(0x0400123400000001ULL) ==
           0x0100123400001000ULL);
    assert(embedded_service.Count(0x0400123400000001ULL) == 1);
    assert(Read(embedded_service.OpenRomFS(0x0400123400000001ULL, 0)) ==
           "bonus.bin=edition-addon\n");
    const auto native_package_root = edition_mount->PackageRoot(0);
    const auto native_program = native_package_root->GetSubdirectory("program1");
    const auto native_romfs = native_program->GetSubdirectory("romfs");
    const auto normal_romfs = edition_mount->Effective(ContentView::RomFS);
    assert(native_romfs && normal_romfs);
    const auto layered_romfs = FileSys::LayeredVfsDirectory::MakeLayeredDirectory(
        {native_romfs, normal_romfs}, "romfs");
    const auto shared_assets = layered_romfs->GetSubdirectory("assets");
    assert(shared_assets);
    assert(Read(shared_assets->GetFile("shared.bin")) == "shared-assets");
    assert(Read(shared_assets->GetFile("native.bin")) == "native-assets");

    if (argc >= 22) {
        // A regular NS1 base + matching NS2 update must expose the same
        // verified NS1 AoC family as a standalone embedded edition.
        auto paired_mount = Eden::NupV1::Native::Mount::Open(
            std::make_shared<MemoryFile>(Load(argv[21])), &error);
        assert(paired_mount && error.empty());
        Eden::NupV1::Native::ContentSet paired{
            paired_mount, 0x0400123400000001ULL};
        assert(paired.HasExecutableMain());
        assert(Read(paired.ExeFS()->GetFile("main.npdm")) == "switch2-npdm");
        assert(Read(paired.CreateRomFS(false)).find("bonus.bin=") == std::string::npos);
        assert(Read(paired.CreateRomFS(true)).find("bonus.bin=edition-addon\n") !=
               std::string::npos);
        assert(Read(paired.CreateRomFS(true)).find("state.bin=native-state\n") !=
               std::string::npos);
        // Unscoped metadata and legacy callers do not get an Edition overlay.
        Eden::NupV1::Native::ContentSet unscoped_paired{paired_mount};
        assert(Read(unscoped_paired.CreateRomFS(true)).find("bonus.bin=") ==
               std::string::npos);

        assert(paired.AddOns().size() == 1);
        assert(Read(paired.CreateAddOnRomFS(2)) == "bonus.bin=edition-addon\n");
        Eden::NupV1::Native::ContentSet foreign_paired{
            paired_mount, 0x0400123400002001ULL};
        assert(foreign_paired.AddOns().empty());
        Eden::NupV1::Native::ContentSet wrong_index{
            paired_mount, 0x0400123400000002ULL};
        assert(wrong_index.AddOns().empty());
        Eden::NupV1::Native::AddOnIndex paired_service{
            paired_mount, 0x0400123400000001ULL};
        assert(paired_service.BaseId(0x0400123400000001ULL) ==
               0x0100123400001000ULL);
        assert(paired_service.Count(0x0400123400000001ULL) == 1);
        assert(Read(paired_service.OpenRomFS(0x0400123400000001ULL, 0)) ==
               "bonus.bin=edition-addon\n");
        assert(!paired_service.OpenRomFS(0x0400123400002001ULL, 0));
        assert(!paired_service.OpenRomFS(0x0100123400000000ULL, 0));
        Eden::NupV1::Native::AddOnIndex foreign_service{
            paired_mount, 0x0400123400002001ULL};
        assert(!foreign_service.BaseId(0x0400123400002001ULL));
        // Exercise the real outer loader policy, not only ContentSet.
        auto open_paired = [&] {
            return Eden::NupV1::Native::NupAppLoader::Open(
                std::make_shared<MemoryFile>(Load(argv[21])), &error);
        };
        auto upgraded_loader = open_paired();
        assert(upgraded_loader && error.empty());
        FileSys::VirtualFile upgraded_romfs;
        assert(upgraded_loader->ReadRomFS(upgraded_romfs) ==
               Loader::ResultStatus::Success);
        assert(Read(upgraded_romfs).find("bonus.bin=edition-addon\n") !=
               std::string::npos);
        Settings::values.disabled_addons[0x0100123400000000ULL] = {"DLC"};
        auto disabled_loader = open_paired();
        assert(disabled_loader && error.empty());
        FileSys::VirtualFile disabled_romfs;
        assert(disabled_loader->ReadRomFS(disabled_romfs) ==
               Loader::ResultStatus::Success);
        assert(Read(disabled_romfs).find("bonus.bin=") == std::string::npos);
        Settings::values.disabled_addons.clear();
    }

    if (argc >= 23) {
        // A program1-only edition has no ordinary RomFS. A marked upgrade
        // still supplies shared resources; the native file wins conflicts.
        auto native_only_mount = Eden::NupV1::Native::Mount::Open(
            std::make_shared<MemoryFile>(Load(argv[22])), &error);
        assert(native_only_mount && error.empty());
        assert(!native_only_mount->Effective(ContentView::RomFS));
        Eden::NupV1::Native::ContentSet native_only{
            native_only_mount, 0x0400123400000001ULL};
        assert(native_only.HasExecutableMain());
        const auto native_only_disabled = Read(native_only.CreateRomFS(false));
        assert(native_only_disabled == "state.bin=native-state\n");
        const auto native_only_enabled = Read(native_only.CreateRomFS(true));
        assert(native_only_enabled.find("state.bin=native-state\n") != std::string::npos);
        assert(native_only_enabled.find("bonus.bin=marked-upgrade\n") != std::string::npos);
        assert(native_only_enabled.find("foreign.bin=") == std::string::npos);
        assert(native_only_enabled.find("ordinary.bin=") == std::string::npos);
        // A trusted custom NACP base changes AoC enumeration, not the
        // separate conventional-family upgrade search.
        Eden::NupV1::Native::ContentSet custom_base{
            native_only_mount, 0x0400123400000001ULL, 0x0400123400001000ULL};
        assert(custom_base.AddOns().empty());
        assert(Read(custom_base.CreateRomFS(true)) == native_only_enabled);
        auto loader = Eden::NupV1::Native::NupAppLoader::Open(
            std::make_shared<MemoryFile>(Load(argv[22])), &error);
        assert(loader && error.empty());
        FileSys::VirtualFile romfs;
        assert(loader->ReadRomFS(romfs) == Loader::ResultStatus::Success);
        assert(Read(romfs) == native_only_enabled);
    }

    auto effective = mount->Effective(ContentView::RomFS);
    assert(effective && effective->IsReadable() && !effective->IsWritable());
    assert(effective->GetName() == "romfs");
    assert(effective->GetFiles().size() == 1);
    assert(effective->GetSubdirectories().empty());
    // The VFS directory metadata is immutable after mount: GetFiles and
    // GetSubdirectories reuse one lazily published snapshot, including when
    // concurrent service threads enumerate the same directory.
    std::atomic<bool> directory_snapshot_ok{true};
    std::vector<std::thread> directory_workers;
    for (int worker = 0; worker < 6; ++worker) {
        directory_workers.emplace_back([&] {
            for (int iteration = 0; iteration < 64; ++iteration) {
                const auto files = effective->GetFiles();
                const auto subdirs = effective->GetSubdirectories();
                if (files.size() != 1 || files[0]->GetName() != "state.bin" ||
                    !subdirs.empty())
                    directory_snapshot_ok.store(false, std::memory_order_relaxed);
            }
        });
    }
    for (auto& worker : directory_workers) worker.join();
    assert(directory_snapshot_ok.load(std::memory_order_relaxed));
    auto newest = effective->GetFile("state.bin");
    assert(newest && newest->GetContainingDirectory() == effective);
    assert(Read(newest) == "latest-v3");
    // The native FileSys API can issue concurrent reads on the same member.
    // The source adapter must serialize raw file access and preserve checksums.
    std::atomic<bool> concurrent_ok{true};
    std::vector<std::thread> workers;
    for (int worker = 0; worker < 8; ++worker) {
        workers.emplace_back([&] {
            for (int iteration = 0; iteration < 100; ++iteration) {
                u8 buffer[9]{};
                if (newest->Read(buffer, sizeof(buffer), 0) != sizeof(buffer) ||
                    std::string_view(reinterpret_cast<const char*>(buffer), sizeof(buffer))
                        != "latest-v3") {
                    concurrent_ok.store(false, std::memory_order_relaxed);
                }
            }
        });
    }
    for (auto& worker : workers) worker.join();
    assert(concurrent_ok.load());
    assert(!newest->Resize(1) && !newest->Rename("changed"));
    assert(newest->Write(reinterpret_cast<const u8*>("bad"), 3, 0) == 0);
    u8 out{};
    assert(newest->Read(&out, 1, newest->GetSize()) == 0);

    auto base = mount->PackageView(0, ContentView::RomFS);
    assert(base && Read(base->GetFile("state.bin")) == "base-v1");
    auto addon = mount->PackageView(2, ContentView::RomFS);
    assert(addon && Read(addon->GetFile("state.bin")) == "addon-aoc");
    // NativeFile pins State even if both Mount and directory handles disappear.
    mount.reset();
    effective.reset();
    base.reset();
    addon.reset();
    // AppLoader_DeconstructedRomDirectory(main) dereferences this directory.
    // The file must pin its containing directory even after Mount is gone.
    const auto held_parent = newest->GetContainingDirectory();
    assert(held_parent && held_parent->GetFile("state.bin"));
    assert(Read(newest) == "latest-v3");
    // First successful read MUST NOT memoize integrity on mutable VfsFile.
    input->Corrupt("latest-v3");
    u8 scratch[16]{};
    std::fill(std::begin(scratch), std::end(scratch), u8{0xA5});
    assert(newest->Read(scratch, 9, 0) == 0);
    assert(std::all_of(std::begin(scratch), std::begin(scratch) + 9,
                       [](u8 byte) { return byte == 0; }));
    assert(std::all_of(std::begin(scratch) + 9, std::end(scratch),
                       [](u8 byte) { return byte == 0xA5; }));

    auto standalone_input = std::make_shared<MemoryFile>(Load(argv[2]));
    auto standalone = Eden::NupV1::Native::Mount::Open(standalone_input, &error);
    assert(standalone);
    assert(Read(standalone->Effective(ContentView::RomFS)->GetFile("state.bin")) == "latest-v3");

    auto invalid = Load(argv[2]);
    invalid[0] ^= 1;
    auto rejected = Eden::NupV1::Native::Mount::Open(
        std::make_shared<MemoryFile>(std::move(invalid)), &error);
    assert(!rejected && !error.empty());
    // Full synthetic content: effective ExeFS, nested RomFS overlay and
    // multiple separately addressed addons (never registered in AoC).
    auto executable_input = std::make_shared<MemoryFile>(Load(argv[3]));
    auto playable_mount = Eden::NupV1::Native::Mount::Open(executable_input, &error);
    assert(playable_mount && playable_mount->Packages().size() == 7);
    Eden::NupV1::Native::ContentSet exec_content(playable_mount);
    const auto* metadata = playable_mount->ApplicationMetadata();
    assert(metadata);
    assert(metadata->title == "Demo / Game");
    assert(metadata->publisher == "Example Publisher");
    assert(metadata->display_version == "3.0.0");
    assert(metadata->TitleFor("fr-FR") == "Démo / Jeu");
    assert(metadata->TitleFor("en-US") == "Demo Game (US)");
    assert(metadata->TitleFor("de-DE") == "Demo / Game");
    const auto* fr_icon = metadata->IconFor("fr-FR");
    assert(fr_icon && fr_icon->size() > 8);
    assert((*fr_icon)[0] == 0x89 && (*fr_icon)[1] == 0x50);
    const auto* fallback_icon = metadata->IconFor("de-DE");
    assert(fallback_icon && (*fallback_icon)[0] == 0xff);
    assert(metadata->default_icon.size() >= 3);
    assert(metadata->default_icon[0] == 0xff);
    assert(metadata->default_icon[1] == 0xd8);
    assert(metadata->default_icon[2] == 0xff);
    assert(exec_content.HasExecutableMain());
    auto exefs = exec_content.ExeFS();
    assert(exefs && Read(exefs->GetFile("main")) == "latest-main");
    assert(Read(exefs->GetFile("main.npdm")) == "latest-npdm");
    // The selected update program must not inherit base-only ExeFS members.
    assert(!exefs->GetFile("base-only-marker.txt"));
    assert(exefs->GetFile("main")->GetContainingDirectory() == exefs);
    assert(Read(exec_content.CreateRomFS()) == "state.bin=latest-v3\n");
    auto effective_tree = playable_mount->Effective(ContentView::RomFS);
    assert(effective_tree);
    auto sub = effective_tree->GetSubdirectory("sub");
    assert(sub);
    assert(Read(sub->GetFile("base.dat")) == "base-only");
    assert(Read(sub->GetFile("update.dat")) == "update-only");
    assert(exec_content.AddOns().size() == 2);
    assert(exec_content.AddOns()[0].package_index == 5);
    assert(exec_content.AddOns()[1].package_index == 4);
    assert(exec_content.AddOns()[0].title_id != exec_content.AddOns()[1].title_id);
    assert(exec_content.AddOns()[0].version == 2);
    assert(exec_content.AddOns()[1].version == 0);
    assert(Read(exec_content.AddOns()[0].romfs->GetFile("addon.dat")) == "addon-one-v2");
    assert(Read(exec_content.AddOns()[1].romfs->GetFile("addon.dat")) == "addon-two");
    assert(Read(exec_content.CreateAddOnRomFS(5)) == "addon.dat=addon-one-v2\n");
    assert(Read(exec_content.CreateAddOnRomFS(4)) == "addon.dat=addon-two\n");
    assert(!exec_content.CreateAddOnRomFS(0)); // base
    assert(!exec_content.CreateAddOnRomFS(1)); // update
    assert(!exec_content.CreateAddOnRomFS(3)); // replaced older addon
    assert(!exec_content.CreateAddOnRomFS(6)); // unrelated game addon
    assert(!exec_content.CreateAddOnRomFS(500));
    assert(!effective_tree->GetFile("addon.dat"));
    // ExeFS handles remain valid after dropping the owning ContentSet/Mount.
    auto still_readable = exefs->GetFile("main");
    exefs.reset();
    playable_mount.reset();
    assert(Read(still_readable) == "latest-main");
    // Explicit-only NUP AppLoader adapter: reuse the extracted ExeFS loader
    // while overriding ReadRomFS with the NUP effective tree. No FileType,
    // catalogue or frontend registration is performed by this test.
    error.clear();
    auto app = Eden::NupV1::Native::NupAppLoader::Open(executable_input, &error);
    assert(app && error.empty());
    assert(app->GetFileType() == Loader::FileType::Unknown);
    assert(!app->IsRomFSUpdatable()); // already overlaid highest NCM version
    FileSys::NACP no_control;
    assert(app->ReadControlData(no_control) == Loader::ResultStatus::ErrorNoControl);
    FileSys::VirtualFile romfs_result;
    assert(app->ReadRomFS(romfs_result) == Loader::ResultStatus::Success);
    assert(Read(romfs_result) == "state.bin=latest-v3\n");
    FileSys::VirtualFile second_romfs;
    assert(app->ReadRomFS(second_romfs) == Loader::ResultStatus::Success);
    assert(romfs_result == second_romfs); // lazily built once per app
    std::atomic<bool> romfs_stable{true};
    std::vector<std::thread> romfs_workers;
    for (int i = 0; i < 6; ++i) {
        romfs_workers.emplace_back([&] {
            FileSys::VirtualFile concurrent_romfs;
            if (app->ReadRomFS(concurrent_romfs) != Loader::ResultStatus::Success ||
                concurrent_romfs != romfs_result) {
                romfs_stable.store(false, std::memory_order_relaxed);
            }
        });
    }
    for (auto& worker : romfs_workers) worker.join();
    assert(romfs_stable.load());
    std::uint64_t program_id{};
    std::string app_title;
    assert(app->ReadProgramId(program_id) == Loader::ResultStatus::Success);
    assert(program_id == 0x0100123400000000ULL);
    assert(app->ReadTitle(app_title) == Loader::ResultStatus::Success);
    assert(app_title == "Demo / Game");
    std::string localized_title;
    assert(app->ReadLocalizedTitle(localized_title, "fr-FR") ==
           Loader::ResultStatus::Success);
    assert(localized_title == "Démo / Jeu");
    assert(app->ReadLocalizedTitle(localized_title, "en-US") ==
           Loader::ResultStatus::Success);
    assert(localized_title == "Demo Game (US)");
    assert(app->ReadLocalizedTitle(localized_title, "de-DE") ==
           Loader::ResultStatus::Success);
    assert(localized_title == "Demo / Game");
    std::vector<u8> localized_icon;
    assert(app->ReadLocalizedIcon(localized_icon, "fr-FR") ==
           Loader::ResultStatus::Success);
    assert(localized_icon[0] == 0x89 && localized_icon[1] == 0x50);
    assert(app->ReadLocalizedIcon(localized_icon, "de-DE") ==
           Loader::ResultStatus::Success);
    assert(localized_icon[0] == 0xff);
    std::vector<u8> app_icon;
    assert(app->ReadIcon(app_icon) == Loader::ResultStatus::Success);
    assert(app_icon.size() == metadata->default_icon.size());
    assert(app_icon[0] == 0xff && app_icon[1] == 0xd8);

    Loader::AppLoader::Modules modules;
    assert(app->ReadNSOModules(modules) == Loader::ResultStatus::ErrorNotInitialized);
    Kernel::KProcess process;
    Core::System system;
    assert(app->Load(process, system).first == Loader::ResultStatus::Success);
    const auto& fs_registration = system.GetFileSystemController();
    assert(fs_registration.registrations == 1);
    assert(fs_registration.process_id == process.GetProcessId());
    assert(fs_registration.program_id == 0x0100123400000000ULL);
    assert(fs_registration.romfs && fs_registration.romfs->file == romfs_result);
    assert(app->ReadNSOModules(modules) == Loader::ResultStatus::Success);
    assert(modules.at(0) == "main");
    assert(app->Load(process, system).first == Loader::ResultStatus::ErrorAlreadyLoaded);
    assert(fs_registration.registrations == 1);
    app.reset();
    assert(Read(romfs_result) == "state.bin=latest-v3\n");

    auto missing_exefs_source = std::make_shared<MemoryFile>(Load(argv[1]));
    error.clear();
    auto missing_exefs = Eden::NupV1::Native::NupAppLoader::Open(
        missing_exefs_source, &error);
    assert(!missing_exefs && error == "NUP effective ExeFS lacks main or main.npdm");
    auto cross_title_input = std::make_shared<MemoryFile>(Load(argv[4]));
    error.clear();
    auto cross_title = Eden::NupV1::Native::Mount::Open(cross_title_input, &error);
    assert(!cross_title && error == "unrelated base/update title ID");
    // Invalid identity must fail at Open(), before constructing the real
    // extracted-loader (which eagerly parses NPDM in its constructor).
    auto forged_input = std::make_shared<MemoryFile>(Load(argv[5]));
    error.clear();
    auto forged = Eden::NupV1::Native::NupAppLoader::Open(forged_input, &error);
    assert(!forged && error == "NUP invalid NPDM program identity");
    auto sibling_input = std::make_shared<MemoryFile>(Load(argv[6]));
    error.clear();
    auto sibling = Eden::NupV1::Native::NupAppLoader::Open(sibling_input, &error);
    assert(!sibling && error == "NUP invalid NPDM program identity");

    // Source immutability is NOT promised even by a read-only VfsFile.
    // Revalidate NPDM before every post-open loader API exposure.
    auto mutable_app_input = std::make_shared<MemoryFile>(Load(argv[3]));
    error.clear();
    auto mutable_app = Eden::NupV1::Native::NupAppLoader::Open(
        mutable_app_input, &error);
    assert(mutable_app && error.empty());
    mutable_app_input->Corrupt("latest-npdm");
    u64 preserved_program_id = 0x123456ULL;
    assert(mutable_app->ReadProgramId(preserved_program_id) ==
           Loader::ResultStatus::ErrorBadNPDMHeader);
    assert(preserved_program_id == 0x123456ULL);
    FileSys::VirtualFile denied_romfs;
    assert(mutable_app->ReadRomFS(denied_romfs) ==
           Loader::ResultStatus::ErrorBadNPDMHeader);
    assert(!denied_romfs);
    std::string denied_title = "preserve";
    assert(mutable_app->ReadTitle(denied_title) ==
           Loader::ResultStatus::ErrorBadNPDMHeader);
    assert(denied_title == "preserve");
    std::vector<u8> denied_icon{1, 2, 3};
    assert(mutable_app->ReadIcon(denied_icon) ==
           Loader::ResultStatus::ErrorBadNPDMHeader);
    assert(denied_icon == std::vector<u8>({1, 2, 3}));
    Loader::AppLoader::Modules denied_modules;
    assert(mutable_app->ReadNSOModules(denied_modules) ==
           Loader::ResultStatus::ErrorBadNPDMHeader);
    assert(denied_modules.empty());
    FileSys::NACP denied_control;
    assert(mutable_app->ReadControlData(denied_control) ==
           Loader::ResultStatus::ErrorBadNPDMHeader);
    assert(!mutable_app->MakeAddOnIndex());
    Kernel::KProcess blocked_process;
    Core::System blocked_system;
    assert(mutable_app->Load(blocked_process, blocked_system).first ==
           Loader::ResultStatus::ErrorBadNPDMHeader);
    // A checksummed archive with an invalid UTF-8 metadata TLV is rejected
    // before exposing any title, icon or VFS view to an application.
    error.clear();
    auto invalid_meta = Eden::NupV1::Native::Mount::Open(
        std::make_shared<MemoryFile>(Load(argv[7])), &error);
    assert(!invalid_meta && error == "invalid NUP UTF-8 metadata");
    error.clear();
    auto duplicate_locale = Eden::NupV1::Native::Mount::Open(
        std::make_shared<MemoryFile>(Load(argv[8])), &error);
    assert(!duplicate_locale && error == "duplicate or excessive NUP localized entries");
    // A container without an executable cannot be automatically attributed
    // to a running game. Explicit caller program ID selects exactly its DLC.
    auto addons_input = std::make_shared<MemoryFile>(Load(argv[9]));
    error.clear();
    auto addon_mount = Eden::NupV1::Native::Mount::Open(addons_input, &error);
    assert(addon_mount && addon_mount->Packages().size() == 2);
    Eden::NupV1::Native::ContentSet unscoped(addon_mount);
    assert(unscoped.AddOns().empty());
    Eden::NupV1::Native::ContentSet first_scoped(
        addon_mount, 0x0100123400000000ULL);
    assert(first_scoped.AddOns().size() == 1);
    assert(first_scoped.AddOns().front().package_index == 0);
    assert(Read(first_scoped.CreateAddOnRomFS(0)) == "addon.dat=family-one\n");
    assert(!first_scoped.CreateAddOnRomFS(1));
    Eden::NupV1::Native::ContentSet second_scoped(
        addon_mount, 0x0100123400002000ULL);
    assert(second_scoped.AddOns().size() == 1);
    assert(second_scoped.AddOns().front().package_index == 1);
    assert(Read(second_scoped.CreateAddOnRomFS(1)) == "addon.dat=family-two\n");
    assert(!second_scoped.CreateAddOnRomFS(0));
    // AoC interface never mixes callers, supports stable pagination and
    // resolves an add-on index only into its own independently built RomFS.
    Eden::NupV1::Native::AddOnIndex aoc_first(
        addon_mount, 0x0100123400000000ULL);
    assert(aoc_first.Count(0x0100123400000000ULL) == 1);
    assert(aoc_first.BaseId(0x0100123400000000ULL) ==
           std::optional<u64>{0x0100123400001000ULL});
    assert(aoc_first.ListIds(0x0100123400000000ULL, 0, 2) ==
           std::vector<std::uint32_t>{0});
    assert(aoc_first.ListIds(0x0100123400000000ULL, 1, 2).empty());
    assert(aoc_first.ListIds(0x0100123400002000ULL, 0, 2).empty());
    assert(!aoc_first.OpenRomFS(0x0100123400002000ULL, 0));
    assert(!aoc_first.OpenRomFS(0x0100123400000000ULL, 1));
    assert(Read(aoc_first.OpenRomFS(0x0100123400000000ULL, 0)) ==
           "addon.dat=family-one\n");
    // A trusted NACP can specify a distinct AoC base (e.g., an upgrade
    // pack). Never guess it from the Switch-generation prefix or game ID.
    Eden::NupV1::Native::ContentSet explicit_nacp_base(
        addon_mount, 0x0100123400000000ULL, 0x0100123400003000ULL);
    assert(explicit_nacp_base.AddOns().size() == 1);
    assert(explicit_nacp_base.AddOns().front().package_index == 1);
    assert(Read(explicit_nacp_base.CreateAddOnRomFS(1)) ==
           "addon.dat=family-two\n");
    assert(!explicit_nacp_base.CreateAddOnRomFS(0));
    // Custom AoC family without a caller is never an authority to expose DLC.
    Eden::NupV1::Native::ContentSet unscoped_nacp(
        addon_mount, std::nullopt, 0x0100123400003000ULL);
    assert(unscoped_nacp.AddOns().empty());
    // Misaligned NACP AoC base (not an 0x800-title boundary) is rejected
    // rather than shifted onto adjacent add-on IDs.
    Eden::NupV1::Native::ContentSet misaligned_nacp(
        addon_mount, 0x0100123400000000ULL, 0x0100123400003001ULL);
    assert(misaligned_nacp.AddOns().empty());
    auto base_mounted_again = Eden::NupV1::Native::Mount::Open(
        executable_input, &error);
    assert(base_mounted_again);
    Eden::NupV1::Native::ContentSet wrong_program(
        base_mounted_again, 0x0100123400002000ULL);
    assert(wrong_program.AddOns().empty());
    // An oversized NPDM is rejected before any extracted-loader
    // constructor can allocate from attacker-controlled NPDM fields.
    error.clear();
    auto oversized_input = std::make_shared<MemoryFile>(Load(argv[10]));
    auto oversized = Eden::NupV1::Native::NupAppLoader::Open(
        oversized_input, &error);
    assert(!oversized && error == "NUP invalid NPDM program identity");
    // Auto-derive the real AoC base ID from the base package's 0x4000-byte
    // NACP only *after* NPDM program identity is validated. DLC at the
    // traditional +0x1000 offset must not silently join the declared family.
    error.clear();
    auto nacp_source = std::make_shared<MemoryFile>(Load(argv[11]));
    auto nacp_loader = Eden::NupV1::Native::NupAppLoader::Open(
        nacp_source, &error);
    assert(nacp_loader && error.empty());
    assert(nacp_loader->SelectedAddOns().size() == 1);
    FileSys::NACP nacp_from_tlv;
    assert(nacp_loader->ReadControlData(nacp_from_tlv) ==
           Loader::ResultStatus::Success);
    assert(nacp_from_tlv.IsValidForHostTest());
    assert(nacp_from_tlv.GetDLCBaseTitleId() == 0x0100123400003000ULL);
    assert(nacp_loader->SelectedAddOns()[0].package_index == 1);
    assert(nacp_loader->SelectedAddOns()[0].title_id ==
           0x0100123400003001ULL);
    const auto* registered_nacp_loader = nacp_loader.get();
    // Metadata browsing must not publish DLC before guest Load succeeds.
    assert(!Eden::NupV1::Native::ActiveAddOnsForLoader(registered_nacp_loader));
    Kernel::KProcess active_process;
    Core::System active_system;
    assert(nacp_loader->Load(active_process, active_system).first ==
           Loader::ResultStatus::Success);
    auto published_nacp =
        Eden::NupV1::Native::ActiveAddOnsForLoader(registered_nacp_loader);
    assert(published_nacp);
    assert(published_nacp->Count(0x0100123400000000ULL) == 1);
    assert(!Eden::NupV1::Native::ActiveAddOnsForLoader(nullptr));
    auto aoc_from_nacp = nacp_loader->MakeAddOnIndex();
    assert(aoc_from_nacp);
    assert(aoc_from_nacp->BaseId(0x0100123400000000ULL) ==
           std::optional<u64>{0x0100123400003000ULL});
    assert(aoc_from_nacp->ListIds(0x0100123400000000ULL, 0, 8) ==
           std::vector<std::uint32_t>{1});
    assert(Read(aoc_from_nacp->OpenRomFS(0x0100123400000000ULL, 1)) ==
           "addon.dat=nacp-declared\n");
    assert(!aoc_from_nacp->OpenRomFS(0x0100123400002000ULL, 1));
    // Snapshot ownership survives teardown of its loader, but the registry
    // must revoke the old key immediately so a later title can't reuse it.
    error.clear();
    auto temporary = Eden::NupV1::Native::NupAppLoader::Open(
        std::make_shared<MemoryFile>(Load(argv[11])), &error);
    assert(temporary && error.empty());
    const auto* old_loader_address = temporary.get();
    assert(!Eden::NupV1::Native::ActiveAddOnsForLoader(old_loader_address));
    Kernel::KProcess temp_process;
    Core::System temp_system;
    assert(temporary->Load(temp_process, temp_system).first ==
           Loader::ResultStatus::Success);
    auto keep_alive = Eden::NupV1::Native::ActiveAddOnsForLoader(
        old_loader_address);
    assert(keep_alive);
    temporary.reset();
    assert(!Eden::NupV1::Native::ActiveAddOnsForLoader(old_loader_address));
    assert(keep_alive->Count(0x0100123400000000ULL) == 1);

    assert(Read(nacp_loader->SelectedAddOns()[0].romfs->GetFile("addon.dat")) ==
           "nacp-declared");
    // The same declared AoC family must be recovered from extracted
    // control.nacp when the NUP TLV is absent.
    error.clear();
    auto extracted_nacp_source = std::make_shared<MemoryFile>(Load(argv[12]));
    auto extracted_nacp_loader = Eden::NupV1::Native::NupAppLoader::Open(
        extracted_nacp_source, &error);
    assert(extracted_nacp_loader && error.empty());
    assert(extracted_nacp_loader->SelectedAddOns().size() == 1);
    FileSys::NACP nacp_from_exefs;
    assert(extracted_nacp_loader->ReadControlData(nacp_from_exefs) ==
           Loader::ResultStatus::Success);
    assert(nacp_from_exefs.IsValidForHostTest());
    assert(nacp_from_exefs.GetDLCBaseTitleId() ==
           nacp_from_tlv.GetDLCBaseTitleId());
    assert(extracted_nacp_loader->SelectedAddOns()[0].package_index == 1);
    assert(Read(extracted_nacp_loader->SelectedAddOns()[0].romfs->GetFile("addon.dat")) ==
           "nacp-declared");
    // The TOC can remain valid after corruption of a NACP member's data.
    // The archive may mount, but its app loader must fail closed, not
    // silently select unrelated DLC through the conventional AoC offset.
    error.clear();
    auto corrupted_nacp_source = std::make_shared<MemoryFile>(Load(argv[13]));
    auto corrupted_nacp_loader = Eden::NupV1::Native::NupAppLoader::Open(
        corrupted_nacp_source, &error);
    assert(!corrupted_nacp_loader && error == "NUP control.nacp integrity failure");
    error.clear();
    auto short_nacp_source = std::make_shared<MemoryFile>(Load(argv[14]));
    auto short_nacp_loader = Eden::NupV1::Native::NupAppLoader::Open(
        short_nacp_source, &error);
    assert(!short_nacp_loader && error == "NUP control.nacp has invalid size");
    // Compressed language tables are preflighted before the real vendor NACP
    // constructor reads them. A valid raw-deflate LanguageEntry is accepted.
    error.clear();
    auto compressed_ok = Eden::NupV1::Native::NupAppLoader::Open(
        std::make_shared<MemoryFile>(Load(argv[15])), &error);
    assert(compressed_ok && error.empty());
    FileSys::NACP compressed_control;
    assert(compressed_ok->ReadControlData(compressed_control) ==
           Loader::ResultStatus::Success);
    assert(compressed_control.IsValidForHostTest());
    // Beyond the NACP inline compressed buffer is always rejected.
    error.clear();
    auto compressed_oversize = Eden::NupV1::Native::NupAppLoader::Open(
        std::make_shared<MemoryFile>(Load(argv[16])), &error);
    assert(!compressed_oversize &&
           error == "NUP unsafe control.nacp language metadata");
    // The vendor copies decompressed content into LanguageEntry slots;
    // incomplete records are not safe to pass to that constructor.
    error.clear();
    auto compressed_partial = Eden::NupV1::Native::NupAppLoader::Open(
        std::make_shared<MemoryFile>(Load(argv[17])), &error);
    assert(!compressed_partial &&
           error == "NUP unsafe control.nacp language metadata");
    // Eager icon extraction must never allocate from an unbounded ExeFS file.
    error.clear();
    auto huge_icon = Eden::NupV1::Native::NupAppLoader::Open(
        std::make_shared<MemoryFile>(Load(argv[18])), &error);
    assert(!huge_icon && error == "NUP ExeFS icon too large");
    // A source without an immutability contract must never return bytes
    // changed after the first full SHA. The raw block index also avoids
    // rereading an entire 6-MiB member for a tiny later random access.
    constexpr std::uint64_t MiB = 1ULL << 20;
    error.clear();
    auto large_source = std::make_shared<MemoryFile>(Load(argv[19]));
    const auto large_mount = Eden::NupV1::Native::Mount::Open(
        large_source, &error);
    assert(large_mount && error.empty());
    const auto large_romfs = large_mount->Effective(ContentView::RomFS);
    assert(large_romfs);
    const auto large_file = large_romfs->GetFile("large.bin");
    assert(large_file && large_file->GetSize() == 6 * MiB);
    large_source->ResetReadCount();
    std::array<u8, 16> small{};
    assert(large_file->Read(small.data(), small.size(), 0) == small.size());
    assert(small[0] == 'A');
    assert(large_source->BytesRead() >= 6 * MiB); // first full SHA
    large_source->ResetReadCount();
    assert(large_file->Read(small.data(), small.size(),
                            2 * MiB + 128) == small.size());
    assert(small[0] == 'C');
    assert(large_source->BytesRead() <= MiB + 1024); // one verified block
    large_source->ResetReadCount();
    assert(large_file->Read(small.data(), small.size(),
                            3 * MiB - 8) == small.size());
    assert(small[0] == 'C' && small[8] == 'D');
    assert(large_source->BytesRead() <= 2 * MiB + 1024);
    large_source->Corrupt("BLOCK-MUTATION-MARKER");
    small.fill(0x7f);
    // Corruption is at 4.5 MiB. A read in the preceding independent
    // 256-KiB block must remain valid; only the touched block is rejected.
    assert(large_file->Read(small.data(), small.size(),
                            4 * MiB + 128) == small.size());
    assert(small[0] == 'E');
    small.fill(0x7f);
    assert(large_file->Read(small.data(), small.size(),
                            4 * MiB + MiB / 2 + 128) == 0);
    assert(std::all_of(small.begin(), small.end(),
                       [](u8 byte) { return byte == 0; }));
    assert(large_file->Read(small.data(), small.size(), 0) == small.size());
    assert(small[0] == 'A'); // unaffected, independently hashed block
    std::cout << "NUP raw cache: 6 MiB full verification, bounded block reads and post-mount mutation rejection OK\n";
    if (argc >= 32) {
        for (int i = 30; i < 32; ++i) {
            error.clear();
            auto selected = Eden::NupV1::Native::NupAppLoader::Open(
                std::make_shared<MemoryFile>(Load(argv[i])), &error);
            assert(selected && error.empty());
            FileSys::NACP selected_control;
            assert(selected->ReadControlData(selected_control) ==
                   Loader::ResultStatus::Success);
            assert(selected_control.IsValidForHostTest());
        }
    }
    std::cout << "NUP native VFS adapter: lifetime, overlay, AoC isolation, mutable hash checks OK\n";
}
