// SPDX-License-Identifier: GPL-3.0-or-later
#include "nup_v1_native_loader.h"
#include "nup_v1_native_aoc.h"

#include <algorithm>
#include <array>
#include <cstddef>
#include <cstdio>
#include <optional>
#include <span>
#include <utility>
#include <zlib.h>

#include "common/settings.h"
#include "core/core.h"
#include "core/file_sys/romfs_factory.h"
#include "core/hle/kernel/k_process.h"
#include "core/hle/service/filesystem/filesystem.h"
#include "core/file_sys/control_metadata.h"
#include "core/file_sys/common_funcs.h"
#include "core/file_sys/program_metadata.h"
#include "core/file_sys/vfs/vfs.h"
#include "core/file_sys/vfs/vfs_vector.h"
#include "core/loader/deconstructed_rom_directory.h"

namespace Eden::NupV1::Native {
namespace {

// Vendor NACP may contain raw-deflate language records. Its constructor
// assumes their input length is safe and then copies inflated data to
// LanguageEntry slots. Validate bounds and the complete frame BEFORE calling
// that constructor, including through the extracted ExeFS loader.
bool SafeNacpLanguageData(std::span<const u8> bytes) {
    if (bytes.size() != sizeof(FileSys::RawNACP)) return false;
    constexpr auto type_offset = offsetof(FileSys::RawNACP, titles_data_format);
    static_assert(type_offset < sizeof(FileSys::RawNACP));
    const auto format = bytes[type_offset];
    if (format == static_cast<u8>(FileSys::TitleDataFormat::Uncompressed))
        return true;
    if (format != static_cast<u8>(FileSys::TitleDataFormat::Compressed))
        return false;

    constexpr std::size_t MaxCompressedBytes = 0x2ffe;
    constexpr std::size_t RecordBytes = sizeof(FileSys::LanguageEntry);
    static_assert(RecordBytes == 0x300);
    static_assert(sizeof(FileSys::LanguageEntryData) == 0x3000);
    const std::size_t compressed_size =
        std::size_t(bytes[0]) | (std::size_t(bytes[1]) << 8);
    if (!compressed_size || compressed_size > MaxCompressedBytes) return false;
    std::array<u8, RecordBytes * 32> expanded{};
    z_stream stream{};
    stream.next_in = const_cast<Bytef*>(bytes.data() + 2);
    stream.avail_in = static_cast<uInt>(compressed_size);
    stream.next_out = expanded.data();
    stream.avail_out = static_cast<uInt>(expanded.size());
    if (inflateInit2(&stream, -MAX_WBITS) != Z_OK) return false;
    const auto status = inflate(&stream, Z_FINISH);
    inflateEnd(&stream);
    return status == Z_STREAM_END &&
           stream.total_in == compressed_size &&
           stream.total_out > 0 &&
           stream.total_out % RecordBytes == 0 &&
           stream.total_out <= expanded.size();
}
// Match the extracted loader's sidecar selection, including its legacy
// extension fallback, without changing application-wide control precedence.
FileSys::VirtualFile FindExecutableControl(const FileSys::VirtualDir& exefs) {
    if (!exefs) return {};
    if (auto control = exefs->GetFile("control.nacp")) return control;
    for (const auto& member : exefs->GetFiles()) {
        if (member && member->GetName().ends_with(".nacp")) return member;
    }
    return {};
}

const char* ReadValidatedControl(const FileSys::VirtualFile& control,
                                 std::vector<u8>& bytes) {
    if (control->GetSize() != sizeof(FileSys::RawNACP))
        return "NUP control.nacp has invalid size";
    bytes.resize(sizeof(FileSys::RawNACP));
    if (control->Read(bytes.data(), bytes.size(), 0) != bytes.size())
        return "NUP control.nacp integrity failure";
    if (!SafeNacpLanguageData(bytes))
        return "NUP unsafe control.nacp language metadata";
    return nullptr;
}
} // namespace

NupAppLoader::NupAppLoader(FileSys::VirtualFile source)
    : Loader::AppLoader(std::move(source)) {}
NupAppLoader::~NupAppLoader() {
    ForgetActiveAddOns(this);
}

const PackageMetadata* NupAppLoader::SelectControlMetadata(u64 program_id) const {
    if (!mount_) return nullptr;

    // Lichii #2329: same-ID Switch 2 Editions can keep the base ApplicationId
    // while the booted update carries the authored Ounce NACP. Do not replace
    // title/icon metadata globally: only the control blob follows the newest
    // exact-program update. Cross-platform 01/04 selection remains NPDM-owned.
    const auto& packages = mount_->Packages();
    std::optional<std::size_t> newest_update;
    for (std::size_t i = 0; i < packages.size(); ++i) {
        const auto& package = packages[i];
        if (package.kind == 1 && package.title_id == program_id &&
            (!newest_update || package.version > packages[*newest_update].version)) {
            newest_update = i;
        }
    }
    if (newest_update) {
        if (const auto* metadata = mount_->MetadataOf(*newest_update);
            metadata && metadata->control_nacp.size() == sizeof(FileSys::RawNACP)) {
            return metadata;
        }
    }
    return mount_->ApplicationMetadata();
}

std::unique_ptr<NupAppLoader> NupAppLoader::Open(FileSys::VirtualFile source,
                                                 std::string* error) {
    if (error) error->clear();
    if (!source) {
        if (error) *error = "NUP source is null";
        return {};
    }

    auto loader = std::unique_ptr<NupAppLoader>(new NupAppLoader(std::move(source)));
    loader->mount_ = Mount::Open(loader->file, error);
    if (!loader->mount_) return {};
    loader->content_ = std::make_unique<ContentSet>(loader->mount_);
    if (!loader->content_->HasExecutableMain()) {
        if (error) *error = "NUP effective ExeFS lacks main or main.npdm";
        return {};
    }

    // The real extracted loader reads main.npdm *in its constructor*.
    // Reject an invalid title and oversized untrusted NPDM BEFORE reaching
    // that constructor (or its metadata, title and icon handling).
    u64 validated_program_id{};
    if (loader->ValidateProgramIdentity(validated_program_id) !=
        Loader::ResultStatus::Success) {
        if (error) *error = "NUP invalid NPDM program identity";
        return {};
    }

    const auto selected_exefs = loader->content_->ExeFS();
    const auto main_file = selected_exefs ? selected_exefs->GetFile("main") : nullptr;
    const auto metadata_dir = main_file ? main_file->GetContainingDirectory() : nullptr;
    if (!main_file || !metadata_dir) {
        if (error) *error = "NUP selected ExeFS is unavailable";
        return {};
    }

    std::optional<std::uint64_t> aoc_base;
    constexpr auto aoc_offset = offsetof(FileSys::RawNACP, dlc_base_title_id);
    static_assert(sizeof(FileSys::RawNACP) == 0x4000);
    static_assert(aoc_offset == 0x3070, "vendor RawNACP AoC base field ABI drift");
    static_assert(aoc_offset + sizeof(std::uint64_t) <= sizeof(FileSys::RawNACP));

    const std::vector<std::uint8_t>* nacp_data = nullptr;
    if (const auto* metadata = loader->SelectControlMetadata(validated_program_id);
        metadata && metadata->control_nacp.size() == sizeof(FileSys::RawNACP)) {
        // The newest exact-program update control wins over base control.
        // Title/icon display metadata remains independently base-preferred.
        nacp_data = &metadata->control_nacp;
    }
    std::vector<std::uint8_t> extracted_nacp;
    // Validate the ExeFS NACP even when a TLV overrides it. The *vendor*
    // extracted-loader constructor also reads that file automatically.
    // Control metadata is application-wide, not owned by whichever ExeFS
    // provides the executable. Prefer the update member when present, then
    // fall back to the base package through the verified effective view.
    const auto control_exefs = loader->mount_->Effective(ContentView::ExeFS);
    const auto control =
        control_exefs ? control_exefs->GetFile("control.nacp") : nullptr;
    if (control) {
        if (const auto reason = ReadValidatedControl(control, extracted_nacp)) {
            if (error) *error = reason;
            return {};
        }
        if (!nacp_data) nacp_data = &extracted_nacp;
    }
    // The main-file delegate may select an alternate sidecar or the
    // embedded program1 ExeFS, neither of which is the effective root view.
    std::vector<u8> executable_nacp;
    if (const auto sidecar = FindExecutableControl(metadata_dir)) {
        if (const auto reason = ReadValidatedControl(sidecar, executable_nacp)) {
            if (error) *error = reason;
            return {};
        }
        if (!nacp_data) nacp_data = &executable_nacp;
    }
    if (nacp_data && !SafeNacpLanguageData(*nacp_data)) {
        if (error) *error = "NUP unsafe control.nacp language metadata";
        return {};
    }
    if (nacp_data) {
        std::uint64_t raw_id{};
        for (std::size_t i = 0; i < sizeof(std::uint64_t); ++i)
            raw_id |= std::uint64_t((*nacp_data)[aoc_offset + i]) << (8 * i);
        if (raw_id != 0) aoc_base = raw_id;
    }
    // Recreate the selection only after the actual NPDM establishes the
    // caller's application identity; an untrusted NACP does not bypass it.
    loader->nacp_aoc_base_id_ = aoc_base;
    loader->content_ = std::make_unique<ContentSet>(
        loader->mount_, validated_program_id, aoc_base);

    // The extracted loader eagerly reads the selected icon into memory in
    // its constructor. Refuse oversized image candidates before invoking it;
    // TLV icons are already limited by the package metadata parser.
    constexpr std::size_t MaxExtractedIconBytes = 4U * 1024U * 1024U;
    {
        for (const auto& candidate : metadata_dir->GetFiles()) {
            if (!candidate) continue;
            const auto name = candidate->GetName();
            const bool named_icon = name.starts_with("icon_") && name.ends_with(".dat");
            const bool image_file = name.ends_with(".jpg") ||
                                    name.ends_with(".jpeg") ||
                                    name.ends_with(".png") ||
                                    name.ends_with(".bmp");
            if ((named_icon || image_file) &&
                candidate->GetSize() > MaxExtractedIconBytes) {
                if (error) *error = "NUP ExeFS icon too large";
                return {};
            }
        }
    }

    // No double patching of the NUP effective ExeFS directory: explicitly
    // disable the deconstructed loader's own update-overlay flag.
    // The main-file constructor initializes title/icon/control metadata,
    // unlike the directory-only overload in the pinned extracted loader.
    // Our NativeFile retains its containing ExeFS directory across reads.
    // Preserve the main-file metadata parser, but boot through the directory
    // overload: the package, not a standalone loose ExeFS, owns RomFS.
    loader->metadata_loader_ =
        std::make_unique<Loader::AppLoader_DeconstructedRomDirectory>(
            main_file, false);
    loader->extracted_loader_ =
        std::make_unique<Loader::AppLoader_DeconstructedRomDirectory>(
            selected_exefs, false);
    // Merely inspecting NUP metadata for the game catalogue must NOT expose
    // add-ons to a running game's services. Publish only after Load succeeds.
    return loader;
}

Loader::ResultStatus NupAppLoader::ValidateProgramIdentity(u64& program_id) const {
    if (!content_ || !mount_) return Loader::ResultStatus::ErrorNoExeFS;
    const auto exefs = content_->ExeFS();
    if (!exefs) return Loader::ResultStatus::ErrorNoExeFS;
    const auto npdm = exefs->GetFile("main.npdm");
    if (!npdm) return Loader::ResultStatus::ErrorMissingNPDM;
    // The real ProgramMetadata reader allocates arrays based on NPDM fields.
    // This is an app description, not a full game image: cap its total size
    // before any vendor parser or extracted-loader constructor touches it.
    constexpr std::size_t MaxNPDMBytes = 4U * 1024U * 1024U;
    if (npdm->GetSize() == 0 || npdm->GetSize() > MaxNPDMBytes)
        return Loader::ResultStatus::ErrorBadNPDMHeader;

    FileSys::ProgramMetadata metadata;
    const auto status = metadata.Load(npdm);
    if (status != Loader::ResultStatus::Success) return status;

    // Both the NUP record and the actual executable's NPDM must identify
    // the same base program. Without this check an otherwise valid archive
    // can misassociate a dumped executable with another application's ID.
    const auto& packages = mount_->Packages();
    const Package* declared = nullptr;
    for (const auto& package : packages) {
        if (package.kind == 0) {
            declared = &package;
            break;
        }
        if (package.kind == 1 && (!declared || package.version > declared->version))
            declared = &package;
    }
    if (!declared) return Loader::ResultStatus::ErrorNoExeFS;
    program_id = metadata.GetTitleID();
    // A base package identifies the exact program, including its program
    // index. An update carries the package title ID, while program1/exefs may
    // contain its authenticated Switch 2 Edition counterpart, so compare the
    // common base-program family with the loaded NPDM.
    // Lichii Switch 2 Edition: an NS1 base (01xxxxxxxxxxxxxx) may ship
    // a verified NS2 update executable (04xxxxxxxxxxxxxx, program index 1).
    // The low 56 bits must match the exact preceding NS1 program ID; never
    // accept an unrelated NPDM or infer NS2 from filename alone.
    constexpr u64 PlatformMask = 0xFF00000000000000ULL;
    constexpr u64 LowTitleMask = ~PlatformMask;
    const bool matching_ns2_edition =
        declared->kind == 0 && metadata.IsSwitch2() &&
        (declared->title_id & PlatformMask) == 0x0100000000000000ULL &&
        (program_id & PlatformMask) == 0x0400000000000000ULL &&
        (program_id & LowTitleMask) == ((declared->title_id + 1) & LowTitleMask);
    const bool matching_embedded_edition =
        declared->kind == 1 && metadata.IsSwitch2() &&
        (declared->title_id & PlatformMask) == 0x0100000000000000ULL &&
        (program_id & PlatformMask) == 0x0400000000000000ULL &&
        (program_id & LowTitleMask) ==
            ((FileSys::GetBaseTitleID(declared->title_id) + 1) & LowTitleMask);
    if ((declared->kind == 0 && program_id != declared->title_id &&
         !matching_ns2_edition) ||
        (declared->kind == 1 &&
         FileSys::GetBaseTitleID(program_id) !=
             FileSys::GetBaseTitleID(declared->title_id) &&
         !matching_embedded_edition)) {
        return Loader::ResultStatus::ErrorBadNPDMHeader;
    }
    return Loader::ResultStatus::Success;
}

NupAppLoader::LoadResult NupAppLoader::Load(Kernel::KProcess& process,
                                             Core::System& system) {
    if (!extracted_loader_)
        return {Loader::ResultStatus::ErrorNoExeFS, {}};
    u64 program_id{};
    const auto status = ValidateProgramIdentity(program_id);
    if (status != Loader::ResultStatus::Success) return {status, {}};

    // Record the exact package identity selected for guest execution. This is
    // diagnostic only: selection already happened in ContentSet and the NPDM
    // remains authoritative. It lets console reports distinguish an emulator
    // fault from an old/mismatched dump without logging paths or user data.
    const Package* base_package = nullptr;
    const Package* update_package = nullptr;
    for (const auto& package : mount_->Packages()) {
        if (package.kind == 0 && package.title_id == program_id) {
            base_package = &package;
        } else if (package.kind == 1 &&
                   FileSys::GetBaseTitleID(package.title_id) ==
                       FileSys::GetBaseTitleID(program_id) &&
                   (!update_package || package.version > update_package->version)) {
            update_package = &package;
        }
    }
    const Package* effective_package = update_package ? update_package : base_package;
    if (effective_package) {
        std::fprintf(stderr,
            "EDEN_NUP_CONTENT_ID npdm=%016llX package=%016llX kind=%u version=%u"
            " packages=%zu addons=%zu standalone=%u\n",
            static_cast<unsigned long long>(program_id),
            static_cast<unsigned long long>(effective_package->title_id),
            static_cast<unsigned>(effective_package->kind),
            static_cast<unsigned>(effective_package->version),
            mount_->Packages().size(), content_->AddOns().size(),
            static_cast<unsigned>(effective_package->standalone_update));
    }
    auto result = extracted_loader_->Load(process, system);
    if (result.first == Loader::ResultStatus::Success) {
        // The directory delegate only maps ExeFS. Register the outer NUP
        // loader so RomFSFactory reads its validated effective overlay and
        // the filesystem/save-data controller receives the real NPDM ID.
        auto& filesystem = system.GetFileSystemController();
        const auto registered = filesystem.RegisterProcess(
            process.GetProcessId(), program_id,
            std::make_shared<FileSys::RomFSFactory>(*this, system.GetContentProvider(),
                                                    filesystem));
        if (registered.IsError())
            return {Loader::ResultStatus::ErrorNoRomFS, {}};
        PublishActiveAddOns(this, std::make_shared<AddOnIndex>(
            mount_, program_id, nacp_aoc_base_id_));
    }
    return result;
}

Loader::ResultStatus NupAppLoader::ReadRomFS(FileSys::VirtualFile& out_file) {
    out_file.reset();
    if (!content_) return Loader::ResultStatus::ErrorNoRomFS;
    u64 program_id{};
    const auto status = ValidateProgramIdentity(program_id);
    if (status != Loader::ResultStatus::Success) return status;
    std::scoped_lock guard(romfs_mutex_);
    if (!effective_romfs_) {
        const auto dlc_disabled = [](u64 id) {
            const auto& disabled = Settings::values.disabled_addons;
            const auto it = disabled.find(id);
            return it != disabled.end() &&
                std::find(it->second.begin(), it->second.end(), "DLC") != it->second.end();
        };
        const auto native_base = FileSys::GetBaseTitleID(program_id);
        const auto legacy_base = (native_base & 0x00FFFFFFFFFFFFFFULL) |
                                 0x0100000000000000ULL;
        effective_romfs_ = content_->CreateRomFS(
            !dlc_disabled(program_id) && !dlc_disabled(native_base) &&
            !dlc_disabled(legacy_base));
    }
    if (!effective_romfs_) return Loader::ResultStatus::ErrorNoRomFS;
    out_file = effective_romfs_;
    return Loader::ResultStatus::Success;
}

Loader::ResultStatus NupAppLoader::ReadIcon(std::vector<u8>& out_buffer) {
    u64 program_id{};
    const auto status = ValidateProgramIdentity(program_id);
    if (status != Loader::ResultStatus::Success) return status;
    if (const auto* metadata = mount_->ApplicationMetadata();
        metadata && !metadata->default_icon.empty()) {
        out_buffer = metadata->default_icon;
        return Loader::ResultStatus::Success;
    }
    return metadata_loader_ ? metadata_loader_->ReadIcon(out_buffer)
                             : Loader::ResultStatus::ErrorNoIcon;
}

Loader::ResultStatus NupAppLoader::ReadControlData(FileSys::NACP& out_control) {
    // Use the real vendor NACP constructor, not a parallel, incomplete NACP
    // decoder. This path is inert until the NUP AppLoader is registered.
    u64 program_id{};
    const auto status = ValidateProgramIdentity(program_id);
    if (status != Loader::ResultStatus::Success) return status;
    std::vector<u8> bytes;
    if (const auto* metadata = SelectControlMetadata(program_id);
        metadata && metadata->control_nacp.size() == sizeof(FileSys::RawNACP)) {
        bytes = metadata->control_nacp;
    } else {
        // The selected executable may come from an update that carries no
        // control.nacp. NUP control remains base-owned unless an update
        // explicitly replaces it, so use the verified update->base view.
        const auto control_exefs = mount_->Effective(ContentView::ExeFS);
        auto nacp =
            control_exefs ? control_exefs->GetFile("control.nacp") : nullptr;
        if (!nacp) nacp = FindExecutableControl(content_->ExeFS());
        if (!nacp) return Loader::ResultStatus::ErrorNoControl;
        if (nacp->GetSize() != sizeof(FileSys::RawNACP))
            return Loader::ResultStatus::ErrorNoControl;
        bytes.resize(sizeof(FileSys::RawNACP));
        if (nacp->Read(bytes.data(), bytes.size(), 0) != bytes.size())
            return Loader::ResultStatus::ErrorIntegrityVerificationFailed;
    }
    if (!SafeNacpLanguageData(bytes))
        return Loader::ResultStatus::ErrorNoControl;
    // The native NACP constructor fills compressed or plain language tables
    // as well as raw fields. Do not assign only RawNACP and leave it partial.
    out_control = FileSys::NACP(
        std::make_shared<FileSys::VectorVfsFile>(std::move(bytes)));
    return Loader::ResultStatus::Success;
}

Loader::ResultStatus NupAppLoader::ReadProgramId(u64& out_program_id) {
    u64 validated{};
    const auto status = ValidateProgramIdentity(validated);
    if (status == Loader::ResultStatus::Success) out_program_id = validated;
    return status;
}

Loader::ResultStatus NupAppLoader::ReadTitle(std::string& out_title) {
    u64 program_id{};
    const auto status = ValidateProgramIdentity(program_id);
    if (status != Loader::ResultStatus::Success) return status;
    if (const auto* metadata = mount_->ApplicationMetadata();
        metadata && !metadata->title.empty()) {
        out_title = metadata->title;
        return Loader::ResultStatus::Success;
    }
    return metadata_loader_ ? metadata_loader_->ReadTitle(out_title)
                             : Loader::ResultStatus::ErrorNoControl;
}

Loader::ResultStatus NupAppLoader::ReadLocalizedTitle(
    std::string& out_title, std::string_view language) {
    u64 program_id{};
    const auto status = ValidateProgramIdentity(program_id);
    if (status != Loader::ResultStatus::Success) return status;
    if (const auto* metadata = mount_->ApplicationMetadata()) {
        const auto translated = metadata->TitleFor(language);
        if (!translated.empty()) {
            out_title = std::string(translated);
            return Loader::ResultStatus::Success;
        }
    }
    return ReadTitle(out_title);
}

Loader::ResultStatus NupAppLoader::ReadLocalizedIcon(
    std::vector<u8>& out_icon, std::string_view language) {
    u64 program_id{};
    const auto status = ValidateProgramIdentity(program_id);
    if (status != Loader::ResultStatus::Success) return status;
    if (const auto* metadata = mount_->ApplicationMetadata()) {
        if (const auto* cover = metadata->IconFor(language);
            cover && !cover->empty()) {
            out_icon = *cover;
            return Loader::ResultStatus::Success;
        }
    }
    return ReadIcon(out_icon);
}

Loader::ResultStatus NupAppLoader::ReadNSOModules(Modules& out_modules) {
    u64 program_id{};
    const auto status = ValidateProgramIdentity(program_id);
    if (status != Loader::ResultStatus::Success) return status;
    return extracted_loader_ ? extracted_loader_->ReadNSOModules(out_modules)
                             : Loader::ResultStatus::ErrorNotInitialized;
}

const std::vector<AddOnDirectory>& NupAppLoader::SelectedAddOns() const {
    return content_->AddOns();
}

std::unique_ptr<AddOnIndex> NupAppLoader::MakeAddOnIndex() const {
    // Do not expose a cached DLC snapshot if underlying VFS bytes were
    // modified after opening. Resolve the NPDM identity again first.
    u64 program_id{};
    if (ValidateProgramIdentity(program_id) !=
        Loader::ResultStatus::Success)
        return {};
    return std::make_unique<AddOnIndex>(
        mount_, program_id, nacp_aoc_base_id_);
}

} // namespace Eden::NupV1::Native
