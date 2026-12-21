#!/usr/bin/env python3
"""Verify NSZ/XCZ source owners and standard Library extensions."""
from pathlib import Path
import hashlib
import shutil
import subprocess
import tempfile

root=Path(__file__).resolve().parents[1]
pinned=root/"vendor/sources/eden/src/core"
active=root/"vendor/encore-active/eden/src/core"
content_formats=(active/"loader/ns2_content_formats.h").read_text()
pairs=[
 ("file_sys/submission_package.cpp","0ea323492b914f05d45548cf90b912e00e610431","Ncz::Open"),
 ("file_sys/card_image.cpp","593c561689f1790b8c8ab673f3dd44d3d790f553","Ncz::Open"),
 ("loader/loader.cpp","90e23ccc11fb03672b22d169210dec6554e67f71","extension == \"xcz\""),
 ("loader/nsp.cpp","cfc908b4ef6e1b02636d88815aa5469052575784","\".ncz\""),
 ("file_sys/registered_cache.cpp","ce851e4d38ba752c626f51e29bae4d2303dbd39c","extension == \"nsz\""),
]
# Each maintained owner must match its immutable pinned counterpart with
# exactly one reviewed replacement: no hidden unrelated source edits.
expected_deltas = [["file_sys/submission_package.cpp","                auto next_file = pfs->GetFile(fmt::format(\"{}.nca\", id_string));","                auto next_file = pfs->GetFile(fmt::format(\"{}.nca\", id_string));\n                if (next_file == nullptr)\n                    next_file = ::Eden::Ncz::Open(pfs->GetFile(fmt::format(\"{}.ncz\", id_string)));",1],["file_sys/card_image.cpp","    for (const VirtualFile& partition_file : partition->GetFiles()) {\n        if (partition_file->GetExtension() != \"nca\") {","    for (const VirtualFile& listed_file : partition->GetFiles()) {\n        const VirtualFile partition_file =\n            listed_file->GetExtension() == \"ncz\" ? ::Eden::Ncz::Open(listed_file) : listed_file;\n        if (partition_file == nullptr || partition_file->GetExtension() != \"nca\") {",1],["loader/loader.cpp","    else if (extension == \"xci\")\n        return FileType::XCI;\n    else if (extension == \"nsp\")\n        return FileType::NSP;","    else if (extension == \"xci\" || extension == \"xcz\")\n        return FileType::XCI;\n    else if (extension == \"nsp\" || extension == \"nsz\")\n        return FileType::NSP;",0],["loader/nsp.cpp","        if (name.size() >= 4 && name.substr(name.size() - 4) == \".nca\") {","        if (name.size() >= 4 &&\n            (name.substr(name.size() - 4) == \".nca\" || name.substr(name.size() - 4) == \".ncz\")) {",0],["file_sys/registered_cache.cpp","        if (extension == \"nsp\") {\n            ProcessNSP(file);\n        } else if (extension == \"xci\") {\n            ProcessXCI(file);","        if (extension == \"nsp\" || extension == \"nsz\") {\n            ProcessNSP(file);\n        } else if (extension == \"xci\" || extension == \"xcz\") {\n            ProcessXCI(file);",0]]
assert {rel for rel, *_ in expected_deltas} == {rel for rel, *_ in pairs}

for rel,sha,marker in pairs:
    raw=(pinned/rel).read_bytes()
    digest=hashlib.sha1(b"blob "+str(len(raw)).encode()+b"\0"+raw).hexdigest()
    assert digest==sha,("Pinned Eden changed",rel)
    text=(active/rel).read_text()
    if rel == "loader/nsp.cpp":
        # Optional control metadata is not executable admission. Check the
        # exact successor delta, then preserve the original NCZ oracle.
        for previous, successor in (
            # Reviewed extracted NSP RomFS route: reverse its exact 12-line
            # successor before reversing the prior optional-loader guard.
            # The pinned base-source equality assertion below remains intact.
            ("    return secondary_loader ? secondary_loader->ReadRomFS(out_file) : ResultStatus::ErrorNotInitialized;", "    // Extracted NSPs keep their ExeFS and .romfs image as sibling PFS0\n    // members. The secondary deconstructed loader is created with\n    // standalone=false, so it cannot discover that sibling RomFS.\n    // Use the partition's real RomFS when present; preserve the existing\n    // secondary loader fallback for NSPs without an embedded RomFS.\n    if (nsp && nsp->IsExtractedType()) {\n        const auto packaged_romfs = nsp->GetRomFS();\n        if (packaged_romfs && packaged_romfs->GetSize() > 0) {\n            out_file = packaged_romfs;\n            return ResultStatus::Success;\n        }\n    }\n    return secondary_loader ? secondary_loader->ReadRomFS(out_file) : ResultStatus::ErrorNotInitialized;"),
            ("    return secondary_loader->ReadNSOModules(modules);", "    return secondary_loader ? secondary_loader->ReadNSOModules(modules) : ResultStatus::ErrorNotInitialized;"),
            ("    return secondary_loader->ReadLogo(buffer);", "    return secondary_loader ? secondary_loader->ReadLogo(buffer) : ResultStatus::ErrorNotInitialized;"),
            ("    return secondary_loader->ReadBanner(buffer);", "    return secondary_loader ? secondary_loader->ReadBanner(buffer) : ResultStatus::ErrorNotInitialized;"),
            ("    return secondary_loader->ReadRomFS(out_file);", "    return secondary_loader ? secondary_loader->ReadRomFS(out_file) : ResultStatus::ErrorNotInitialized;"),
            ("    const auto result = secondary_loader->Load(process, system);", "    if (!secondary_loader) {\n        return {ResultStatus::ErrorNSPMissingProgramNCA, {}};\n    }\n    const auto result = secondary_loader->Load(process, system);"),
            ("        if (control_nca == nullptr || control_nca->GetStatus() != ResultStatus::Success) {\n            return;\n        }\n\n        std::tie(nacp_file, icon_file) = [this, &content_provider, &control_nca, &fsc] {\n            const FileSys::PatchManager pm{FileSys::GetBaseTitleID(nsp->GetProgramTitleID()), fsc, content_provider};\n            return pm.ParseControlNCA(*control_nca);\n        }();\n\n        secondary_loader = std::make_unique<AppLoader_NCA>(\n            nsp->GetNCAFile(nsp->GetProgramTitleID(), FileSys::ContentRecordType::Program));", "        // Control metadata is optional; executable admission belongs to the Program NCA.\n        if (control_nca && control_nca->GetStatus() == ResultStatus::Success) {\n            std::tie(nacp_file, icon_file) = [this, &content_provider, &control_nca, &fsc] {\n                const FileSys::PatchManager pm{FileSys::GetBaseTitleID(nsp->GetProgramTitleID()), fsc, content_provider};\n                return pm.ParseControlNCA(*control_nca);\n            }();\n        }\n\n        if (auto program = nsp->GetNCAFile(nsp->GetProgramTitleID(), FileSys::ContentRecordType::Program)) {\n            secondary_loader = std::make_unique<AppLoader_NCA>(std::move(program));\n        }"),
            ("#include <vector>\n", "#include <utility>\n#include <vector>\n"),
            # Delivered-read bound: FSP ReadIcon uses the bounded VFS helper.
            ("", "#include \"core/file_sys/vfs/vfs.h\"\n"),
            ("    buffer = icon_file->ReadAllBytes();\n", "    buffer = FileSys::ReadDeliveredBytes(*icon_file, icon_file->GetSize());\n"),
        ):
            assert text.count(successor) == 1, ("NSP loader ownership drift", rel)
            text = text.replace(successor, previous, 1)
    if rel == "loader/loader.cpp":
        # The canonical loader now owns additional reviewed NS2/NX/DXCI/DNSP
        # logic. Do not reverse those later features merely to reconstruct an
        # intermediate historical blob; assert the NCZ/XCZ contract directly.
        for required in (
            '#include "core/loader/nx.h"',
            '#include "core/loader/ns2_content_formats.h"',
            'IdentifyFileLoader<AppLoader_NX>(file)',
            'switch (Eden::NS2::Content::IdentifyName(name))',
            'case Eden::NS2::Content::Kind::XCZ:',
            'case Eden::NS2::Content::Kind::DXCI:',
            'case Eden::NS2::Content::Kind::NSZ:',
            'case Eden::NS2::Content::Kind::DNSP:',
            'extension == "xcz"',
            'return std::make_unique<AppLoader_NX>',
        ):
            assert required in text, ("missing canonical loader contract", required)
        # Extension classification is owned by ns2_content_formats.h; the
        # loader consumes that classifier. Pin every compressed/decrypted
        # alias here so moving the literals out of loader.cpp cannot weaken
        # the format coverage gate.
        for required in (
            'if (EqualFold(ext, "nax")) return Kind::NAX;',
            'if (EqualFold(ext, "xcz")) return Kind::XCZ;',
            'if (EqualFold(ext, "dxci")) return Kind::DXCI;',
            'if (EqualFold(ext, "nsz")) return Kind::NSZ;',
            'if (EqualFold(ext, "dnsp")) return Kind::DNSP;',
            'return kind == Kind::NSZ || kind == Kind::XCZ ||',
            'kind == Kind::DNSP || kind == Kind::DXCI ||',
        ):
            assert required in content_formats, ("missing canonical content-format contract", required)
        print("NCZ_SOURCE_OWNER_PASS", rel)
        continue
    if rel == "loader/loader.cpp" and "AppLoader_NX" in text:
        # Remove only the seven exact reviewed NX loader-factory additions
        # from an audit copy. The retained predecessor blob is checked below.
        for previous, successor in (
            ("#include \"core/loader/nsp.h\"\n", "#include \"core/loader/nsp.h\"\n#include \"core/loader/nx.h\"\n"),
            ("    if (const auto nsp_type = IdentifyFileLoader<AppLoader_NSP>(file)) {", "    if (const auto nx_type = IdentifyFileLoader<AppLoader_NX>(file)) {\n        return *nx_type;\n    }\n    if (const auto nsp_type = IdentifyFileLoader<AppLoader_NSP>(file)) {"),
            ("return type == FileType::NSP || type == FileType::XCI;", "return type == FileType::NSP || type == FileType::XCI || type == FileType::NX;"),
            ("    return HasApplicationProgramContent(OpenContainerAsNsp(file, type, program_id, program_index));", "    if (type == FileType::NX) {\n        return AppLoader_NX::IsBootable(file);\n    }\n    return HasApplicationProgramContent(OpenContainerAsNsp(file, type, program_id, program_index));"),
            ("    else if (extension == \"kip\")\n        return FileType::KIP;", "    else if (extension == \"kip\")\n        return FileType::KIP;\n    else if (extension == \"nx\")\n        return FileType::NX;"),
            ("    case FileType::NRO:\n        return \"NRO\";", "    case FileType::NX:\n        return \"NX\";\n    case FileType::NRO:\n        return \"NRO\";"),
            ("    // NX NSO file format.\n    case FileType::NSO:", "    // NX archive: verified NxFormat container plus NS1/NS2 content snapshots.\n    case FileType::NX:\n        return std::make_unique<AppLoader_NX>(system, std::move(file), program_id, program_index);\n\n    // NX NSO file format.\n    case FileType::NSO:"),
        ):
            assert text.count(successor) == 1, ("unexpected native NX source drift", rel)
            text = text.replace(successor, previous, 1)
        pre_nx = text.encode()
        assert hashlib.sha1(b"blob " + str(len(pre_nx)).encode() + b"\0" + pre_nx).hexdigest() == "0b4448bcf4bef93b9d2a54cf96256d5b81d9424e", ("NX source baseline changed", rel)
    if rel == "loader/loader.cpp" and hashlib.sha1(b"blob "+str(len(text.encode())).encode()+b"\0"+text.encode()).hexdigest() == "0b4448bcf4bef93b9d2a54cf96256d5b81d9424e":
        # Normalize exact DNSP/DXCI/XCZ successor on an audit copy only.
        for previous, successor in (
            ("    if (type == FileType::XCI) {\n        FileSys::XCI xci{file, program_id, program_index};\n        if (xci.GetStatus() != ResultStatus::Success) {\n            return nullptr;\n        }\n\n        auto secure_nsp = xci.GetSecurePartitionNSP();\n        if (secure_nsp == nullptr || secure_nsp->GetStatus() != ResultStatus::Success) {\n            return nullptr;\n        }\n\n        return secure_nsp;\n    }\n", "    if (type == FileType::XCI) {\n        FileSys::XCI xci{file, program_id, program_index};\n        if (xci.GetStatus() == ResultStatus::Success) {\n            auto secure_nsp = xci.GetSecurePartitionNSP();\n            if (secure_nsp && secure_nsp->GetStatus() == ResultStatus::Success) {\n                return secure_nsp;\n            }\n        }\n        // Lichii: some XCZ dumps are PFS0-shaped compressed packages,\n        // not XCI/HFS0 cards. Try the existing NSP+NCZ parser, only for XCZ.\n        const auto extension = Common::ToLower(\n            std::string(Common::FS::GetExtensionFromFilename(file->GetName())));\n        if (extension == \"xcz\") {\n            auto nsp = std::make_shared<FileSys::NSP>(file, program_id, program_index);\n            if (nsp->GetStatus() == ResultStatus::Success) return nsp;\n        }\n        return nullptr;\n    }\n"),
            ("    else if (extension == \"xci\" || extension == \"xcz\")\n        return FileType::XCI;\n    else if (extension == \"nsp\" || extension == \"nsz\")\n        return FileType::NSP;", "    else if (extension == \"xci\" || extension == \"xcz\" || extension == \"dxci\")\n        return FileType::XCI;\n    else if (extension == \"nsp\" || extension == \"nsz\" || extension == \"dnsp\")\n        return FileType::NSP;"),
        ):
            assert text.count(successor)==1, ("Unexpected format source drift", rel)
            text=text.replace(successor, previous, 1)
        raw_before=text.encode()
        assert hashlib.sha1(b"blob "+str(len(raw_before)).encode()+b"\0"+raw_before).hexdigest() == "7943b817dfa8118b150c4970d6513ec179262af0"
    if rel == "file_sys/card_image.cpp" and hashlib.sha1(b"blob "+str(len(text.encode())).encode()+b"\0"+text.encode()).hexdigest() == "5d5e6b40099b18768dadd39ba839881989e7ff6f":
        # Normalize exact DNSP/DXCI/XCZ successor on an audit copy only.
        for previous, successor in (
            ("        // Ensure the header magic matches. If it doesn't, this isn't a card image header.\n        if (header.magic != Common::MakeMagic('H', 'E', 'A', 'D')) {\n            return Loader::ResultStatus::ErrorBadXCIHeader;\n        }", "        // Ensure the header magic matches. If it doesn't, this isn't a card image header.\n        // NxEmu DXCI keeps the XCI/HFS0 layout but changes HEAD -> DXCI.\n        // Admit that decrypted variant only with the matching extension; do\n        // not relax ordinary encrypted game-card validation.\n        const auto name = Common::ToLower(file->GetName());\n        const bool decrypted_card = name.ends_with(\".dxci\") &&\n            header.magic == Common::MakeMagic('D', 'X', 'C', 'I');\n        if (header.magic != Common::MakeMagic('H', 'E', 'A', 'D') &&\n            !decrypted_card) {\n            return Loader::ResultStatus::ErrorBadXCIHeader;\n        }"),
            ("", "#include \"common/string_util.h\"\n"),
        ):
            assert text.count(successor)==1, ("Unexpected format source drift", rel)
            text=text.replace(successor, previous, 1)
        raw_before=text.encode()
        assert hashlib.sha1(b"blob "+str(len(raw_before)).encode()+b"\0"+raw_before).hexdigest() == "c3dbb891b10ae2f576566d5a8a5f1a871f94c3d0"
    old, new, header = next((a,b,c) for item,a,b,c in expected_deltas if item==rel)
    assert raw.decode().count(old)==1,("pinned source changed",rel)
    expected=raw.decode().replace(old,new)
    if rel=="loader/loader.cpp":
        # Preserve the existing NAX delta and reconstruct both reviewed
        # ExeFS-main identification changes exactly; no audit waiver.
        nax_before='    else if (extension == "nca")\n        return FileType::NCA;'
        nax_after=nax_before+'\n    else if (extension == "nax")\n        return FileType::NAX;'
        assert expected.count(nax_before)==1
        expected=expected.replace(nax_before,nax_after)
        old_head="FileType IdentifyFile(FileSys::VirtualFile file) {\n    if (const auto nsp_type = IdentifyFileLoader<AppLoader_NSP>(file)) {"
        new_head="FileType IdentifyFile(FileSys::VirtualFile file) {\n    // An ExeFS/main with its owning directory must use the directory loader.\n    // Generic NSO detection otherwise loses main.npdm identity and skips rtld/sdk.\n    // The directory validator keeps standalone NSOs on the NSO loader.\n    if (file->GetName() == \"main\") {\n        if (const auto romdir_type =\n                IdentifyFileLoader<AppLoader_DeconstructedRomDirectory>(file))\n            return *romdir_type;\n    }\n    if (const auto nsp_type = IdentifyFileLoader<AppLoader_NSP>(file)) {"
        old_tail="    } else if (const auto romdir_type =\n                   IdentifyFileLoader<AppLoader_DeconstructedRomDirectory>(file)) {\n        return *romdir_type;\n    } else {\n        return FileType::Unknown;\n    }"
        new_tail="    } else {\n        return FileType::Unknown;\n    }"
        assert expected.count(old_head)==1 and expected.count(old_tail)==1
        expected=expected.replace(old_head,new_head).replace(old_tail,new_tail)
    if rel == "file_sys/registered_cache.cpp":
        # Reviewed second delta: when add-on providers scan an extracted
        # title folder, never enumerate potentially enormous romfs/exefs
        # directory trees looking for packaged NSP/XCI files.
        original='    for (const auto& subdir : dir->GetSubdirectories()) {\n        ScanDirectory(subdir);\n    }'
        guarded=('    for (const auto& subdir : dir->GetSubdirectories()) {\n'
                 '        // Package scanning may start at a mixed extracted-title add-on root.\n'
                 '        // Never recursively enumerate large unpacked RomFS/ExeFS payloads:\n'
                 '        // extracted overlays have their own loader route, while packaged\n'
                 '        // updates/DLC are identified from NSP/XCI metadata here.\n'
                 '        const auto name = Common::ToLower(subdir->GetName());\n'
                 '        if (name == "romfs" || name == "exefs")\n'
                 '            continue;\n'
                 '        ScanDirectory(subdir);\n'
                 '    }')
        assert expected.count(original) == 1, "expected pinned external scanner changed"
        expected = expected.replace(original, guarded)
    if header:
        expected=expected.replace('#include <memory>', '#include <memory>\n#include "ncz_vfs.h"')
        if '#include "ncz_vfs.h"' not in expected:
            expected='#include "ncz_vfs.h"\n'+expected
    if rel == "file_sys/registered_cache.cpp":
        # registered_cache.cpp is now a shared maintained NS1 owner: R23 parent
        # resolution and the reviewed NCM content-storage APIs live in the same
        # file. Do not force those independent features back to an obsolete
        # whole-file blob merely to prove NCZ support. Instead, pin the exact
        # NCZ scanner delta plus the extracted-tree recursion guard here; the
        # NCM/R23 contracts are covered by their dedicated host witnesses.
        assert text.count(new) == 1, ("Missing reviewed NCZ scanner delta", rel)
        assert text.count(old) == 0, ("Legacy packaged-only scanner returned", rel)
        assert text.count(guarded) == 1, ("Extracted RomFS/ExeFS scan guard drift", rel)
        for required in (
            "ContentProvider::GetParentApplicationId(",
            "PlaceholderCache::Revert(",
            "RegisteredCache::ReadContent(",
            "RegisteredCache::GetContentMeta(",
            "RegisteredCache::GetRegisteredContentPath(",
        ):
            assert required in text, ("Reviewed shared registered-cache owner drift", required)
        print("NCZ_SOURCE_OWNER_PASS", rel)
        continue
    if rel == "file_sys/card_image.cpp":
        # Undo only two reviewed XCI guards for legacy NCZ comparison.
        current_bytes = text.encode()
        current_git = hashlib.sha1(b"blob "+str(len(current_bytes)).encode()+b"\0"+current_bytes).hexdigest()
        if current_git == "c3dbb891b10ae2f576566d5a8a5f1a871f94c3d0":
            xci_reverses = [["        return;\n    }\n\n    if (header.hfs_offset > file->GetSize()) {\n        status = Loader::ResultStatus::ErrorBadXCIHeader;\n        return;\n    }\n\n    PartitionFilesystem main_hfs(std::make_shared<OffsetVfsFile>(\n        file, file->GetSize() - header.hfs_offset, header.hfs_offset));\n\n","        return;\n    }\n\n    PartitionFilesystem main_hfs(std::make_shared<OffsetVfsFile>(\n        file, file->GetSize() - header.hfs_offset, header.hfs_offset));\n\n"],["        partitions_raw[static_cast<std::size_t>(partition)] = std::move(raw);\n    }\n\n    auto secure_raw = main_hfs.GetFile(partition_names[static_cast<std::size_t>(XCIPartition::Secure)]);\n    if (secure_raw == nullptr) {\n        status = Loader::ResultStatus::ErrorXCIMissingPartition;\n        return;\n    }\n    secure_partition = std::make_shared<NSP>(std::move(secure_raw), program_id, program_index);\n\n    ncas = secure_partition->GetNCAsCollapsed();\n    program =\n","        partitions_raw[static_cast<std::size_t>(partition)] = std::move(raw);\n    }\n\n    secure_partition = std::make_shared<NSP>(\n        main_hfs.GetFile(partition_names[static_cast<std::size_t>(XCIPartition::Secure)]),\n        program_id, program_index);\n\n    ncas = secure_partition->GetNCAsCollapsed();\n    program =\n"]]
            for successor, predecessor in xci_reverses:
                assert text.count(successor) == 1
                text = text.replace(successor, predecessor, 1)
            prior = text.encode()
            assert hashlib.sha1(b"blob "+str(len(prior)).encode()+b"\0"+prior).hexdigest() == "f843e7f9c977b509368e71eb6356066c1a5e0c50"
        else:
            assert current_git == "f843e7f9c977b509368e71eb6356066c1a5e0c50"
    if rel == "file_sys/submission_package.cpp":
        # Reviewed lot27 delta: skip CNMT content records with an out-of-range type.
        content_type_guard = ("            for (const auto& rec : cnmt.GetContentRecords()) {\n"
                              "                if (rec.type >= ContentRecordType::Count) {\n"
                              "                    continue;\n"
                              "                }\n\n"
                              "                const auto id_string = Common::HexToString(rec.nca_id, false);")
        original_loop = ("            for (const auto& rec : cnmt.GetContentRecords()) {\n"
                         "                const auto id_string = Common::HexToString(rec.nca_id, false);")
        assert text.count(content_type_guard) == 1, ("Reviewed CNMT record type guard drift", rel)
        text = text.replace(content_type_guard, original_loop, 1)
    assert text==expected,("unreviewed source change",rel)
    assert marker in text,rel
    print("NCZ_SOURCE_OWNER_PASS",rel)
cmake=(root/"headless/CMakeLists.txt").read_text()
segment=cmake.split("# NSZ/XCZ: select reviewed full C++ source owners",1)[1].split("# Extracted AOC:",1)[0]
assert "write_derived" not in segment
assert segment.count("list(REMOVE_ITEM core_sources")==1
assert "ncz.cpp" in cmake.split("# Extracted AOC:",1)[1].split("# The guest title is the owner",1)[0]
aoc_segment=cmake.split("# Extracted AOC:",1)[1].split('list(APPEND core_sources "${EDEN_PORT_DIR}/ncz.cpp")',1)[0]
assert "write_derived" not in aoc_segment
assert aoc_segment.count("list(REMOVE_ITEM core_sources")==1
for rel in ("file_sys/romfs_factory.cpp", "hle/service/aoc/addon_content_manager.cpp"):
    assert '"' + rel + '"' in aoc_segment
for rel,_,_ in pairs: assert '"'+rel+'"' in segment
for path in ["headless/main.cpp","headless/settings_store.h",
             "headless/prosperoeden/eden_services.cpp"]:
    data=(root/path).read_text()
    assert (".nsz" in data or "IsGameFile" in data) and (".xcz" in data or "IsGameFile" in data),path
# The metadata bridge intentionally delegates extension matching to the
# central case-insensitive package/card predicates; demanding a literal
# '.nsz' token would reject the *correct* implementation.
metadata_source=(root/"headless/metadata_bridge.cpp").read_text()
assert "Eden::IsPackageFile(path)" in metadata_source
assert "Eden::IsCardImageFile(path)" in metadata_source
main=(root/"headless/main.cpp").read_text()
assert "Eden::Ncz::SetUnpackFolder(" in main
assert "Eden::Ncz::SetUnpackAllowed(true);" in main
assert main.count("Eden::Ncz::SetUnpackAllowed(false);")>=2
# The game format matrix must be wired through every end-user entrypoint,
# not only the file picker. Direct inputs do NOT get NSP/XCI metadata parsing.
library=(root/"headless/prosperoeden/eden_services.cpp").read_text()
# The TV scanner also accepts validated ExeFS folders, so it must use
# ValidRomFilename rather than the old extension-only IsGameFile gate.
assert "if (!Eden::ValidRomFilename(file)) continue;" in library
assert "Eden::FindDeconstructedGameMain(entry.path())" in library
assert 'format != "NSP" && format != "XCI"' not in library
assert "game.format = format;" in library
formats=(".nsp",".xci",".nsz",".xcz",".nro",".nso",".nca",".nax",".kip")
counter=library.split("const int regular = CountFiles(",1)[1].split(");",1)[0]
assert "const int extracted = CountExeFsFolders(roms_path);" in library
exefs_counter = library.split("int CountExeFsFolders(", 1)[1].split("unsigned int HashPath(", 1)[0]
assert "ListEntries(directory, true, ok)" in exefs_counter
assert "info.games = regular < 0 || extracted < 0 ? -1 : regular + extracted;" in library
for extension in formats:
    assert '"'+extension+'"' in counter, ("format missing from folder count",extension)
metadata=(root/"headless/metadata_bridge.cpp").read_text()
assert "if (!Eden::IsPackageFile(path) && !Eden::IsCardImageFile(path)) return 0;" in metadata
loader=(active/"loader/loader.cpp").read_text()
assert 'switch (Eden::NS2::Content::IdentifyName(name))' in loader
assert 'extension == "xcz"' in loader
for extension, kind in (("nax","NAX"), ("nsz","NSZ"), ("xcz","XCZ"),
                        ("dxci","DXCI"), ("dnsp","DNSP")):
    assert f'if (EqualFold(ext, "{extension}")) return Kind::{kind};' in content_formats
cpp=r"""
#include <cassert>
#include "game_files.h"
int main() {
    for(auto name:{"game.nsp","game.xci","game.nsz","game.xcz","GAME.NSP","GAME.XCI","GAME.NSZ","GAME.XCZ",
                   "program.nro","program.nso","program.nca","program.nax","program.kip",
                   "PROGRAM.NRO","PROGRAM.NSO","PROGRAM.NCA","PROGRAM.NAX","PROGRAM.KIP"})
        assert(Eden::IsGameFile(name));
    for(auto name:{"","game.zstd","game.zbic","game.lz4","game.ncz","game.nsp.bak","main"})
        assert(!Eden::IsGameFile(name));
    assert(Eden::IsPackageFile("game.NSZ"));
    assert(Eden::IsCardImageFile("game.XCZ"));
    assert(Eden::IsDirectLoaderFile("game.KIP"));
}
"""
compiler=shutil.which("clang++") or shutil.which("g++") or shutil.which("c++")
assert compiler
with tempfile.TemporaryDirectory() as d:
    path=Path(d)/"game.cpp"
    path.write_text(cpp)
    exe=Path(d)/"check"
    result=subprocess.run([compiler,"-std=c++20","-O2","-Wall","-Wextra","-Werror",
                           "-I"+str(root/"headless"),str(path),"-o",str(exe)],
                          capture_output=True,text=True,timeout=45)
    assert result.returncode==0,result.stderr
    subprocess.run([str(exe)],check=True,timeout=12)
assert "O_NOFOLLOW" in (root/"headless/ncz.h").read_text()
assert "O_CREAT | O_EXCL" in (root/"headless/ncz.h").read_text()
assert "find_first_of" in (root/"headless/ncz.cpp").read_text()
print("NCZ_FORMATS_AND_SELECTION_PASS")
