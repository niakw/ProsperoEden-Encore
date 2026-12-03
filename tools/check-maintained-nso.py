#!/usr/bin/env python3
"""G15: exact historical generator equivalence and native-only source selection."""
from pathlib import Path
import subprocess
import tempfile

root = Path(__file__).resolve().parents[1]
original = root / "vendor/sources/eden/src/core/loader/nso.cpp"
maintained = root / "vendor/encore-active/eden/src/core/loader/nso.cpp"
cmake = (root / "headless/CMakeLists.txt").read_text()
oracle = root / "tools/fixtures/retired-g15-nso.cmake"
assert original.is_file() and maintained.is_file() and oracle.is_file()
assert original.read_bytes() != maintained.read_bytes()
assert 'set(EDEN_MAINTAINED_NATIVE_NSO' in cmake
assert cmake.count('configure_file("${EDEN_MAINTAINED_NATIVE_NSO}" "${PORT_BUILD_DIR}/nso.cpp" COPYONLY)') == 1
assert 'list(REMOVE_ITEM core_sources loader/nso.cpp)' in cmake
assert 'list(APPEND core_sources "${PORT_BUILD_DIR}/nso.cpp")' in cmake
assert 'write_derived("${PORT_BUILD_DIR}/nso.cpp"' not in cmake
assert 'file(READ "${PROJECT_SOURCE_DIR}/src/core/loader/nso.cpp"' not in cmake
assert cmake.index('if(PS5_NATIVE)\n    set(EDEN_MAINTAINED_NATIVE_NSO') < cmake.index('list(REMOVE_ITEM core_sources core.cpp)')
assert 'DecompressDataZBIC' in maintained.read_text()
assert 'ZeroBlock(load_base + codeset.memory.size()' in maintained.read_text()
with tempfile.TemporaryDirectory(prefix="encore-nso-oracle-") as tmp:
    subprocess.run([
        "cmake", "-DPS5_NATIVE=ON",
        f"-DPROJECT_SOURCE_DIR={root / 'vendor/sources/eden'}",
        f"-DPORT_BUILD_DIR={tmp}", "-P", str(oracle),
    ], check=True, capture_output=True, text=True)
    derived = Path(tmp) / "nso.cpp"
    # Keep the retired generator immutable. Reconstruct only the reviewed
    # native safety additions and compressed-only staging on the audit copy.
    expected = derived.read_text()
    reviewed = (
        ("#include \"core/loader/nso.h\"\n",
         "#include \"core/loader/nso.h\"\n#include \"core/loader/ns2_nso_preflight.h\"\n"),
        ("    // Allocate some space at the beginning if we are patching in PreText mode.\n",
         "    // Both NS1 and NS2 use this fixed guest argument allocation. A hostile\n    // program_args value must not overrun it or truncate the actual_size\n    // header when LoadModule copies the arguments into codeset.memory.\n    // Reject before BOTH the layout-only and materialized NSO passes.\n    if (should_pass_arguments &&\n        Settings::values.program_args.GetValue().size() >\n            NSO_ARGUMENT_DATA_ALLOCATION_SIZE - sizeof(NSOArgumentHeader)) {\n        return std::nullopt;\n    }\n\n    // The native NSO owner is shared by NS1 and NS2. Validate before\n    // computing the first-pass guest image layout or allocating host buffers.\n    static_assert(sizeof(NSOHeader) == Eden::NS2::ExeFS::NsoHeaderBytes);\n    std::array<std::uint8_t, Eden::NS2::ExeFS::NsoHeaderBytes> header_bytes{};\n    std::memcpy(header_bytes.data(), &nso_header, header_bytes.size());\n    if (!Eden::NS2::ExeFS::PreflightNso(header_bytes, nso_file.GetSize()).Ready()) {\n        LOG_ERROR(Loader, \"NS2 NSO0 {} rejected by native LoadModule\", nso_file.GetName());\n        return std::nullopt;\n    }\n\n    // Allocate some space at the beginning if we are patching in PreText mode.\n"),
        ("        std::span<u8> patchable_section(codeset.memory.data() + module_start, codeset.memory.size() - module_start);\n",
         "        // Untrusted or empty NSO layouts must not form an out-of-range\n        // pointer, nor pass a null data pointer to the header memcpy even\n        // when the apparent patchable payload has length zero.\n        if (module_start >= codeset.memory.size())\n            return std::nullopt;\n        std::span<u8> patchable_section(codeset.memory.data() + module_start, codeset.memory.size() - module_start);\n"),
        ("        std::copy(pi_header.begin() + sizeof(NSOHeader), pi_header.end(), patchable_section.data());\n",
         "        // IPS/IPSwitch mods can resize a patched NSO. The guest CodeSet was\n        // allocated from the authenticated original segment layout, so a\n        // longer result would overrun patchable_section and a shorter one\n        // would leave a partially patched executable. Reject either before\n        // copying a single byte of the guest image.\n        if (pi_header.size() != sizeof(NSOHeader) + patchable_section.size())\n            return std::nullopt;\n        std::copy(pi_header.begin() + sizeof(NSOHeader), pi_header.end(), patchable_section.data());\n"),
        ("        std::vector<u8> compressed_data(*std::ranges::max_element(nso_header.segments_compressed_size));",
         "        // Uncompressed segments are read directly into codeset.memory. Do\n        // not reserve a second image-sized host buffer for their stored sizes.\n        std::size_t compressed_capacity = 0;\n        for (std::size_t i = 0; i < nso_header.segments.size(); ++i) {\n            if (nso_header.IsSegmentCompressed(i)) {\n                compressed_capacity = std::max(\n                    compressed_capacity, std::size_t(nso_header.segments_compressed_size[i]));\n            }\n        }\n        std::vector<u8> compressed_data(compressed_capacity);"),
    )
    # Standalone NSO requires an initialized code layout; preserve the exact
    # historical generator and review only the explicit runtime delta.
    reviewed += (
        ("#include \"common/logging.h\"\n", "#include \"common/logging.h\"\n#include \"common/random.h\"\n"),
        ("#include \"core/file_sys/patch_manager.h\"\n", "#include \"core/file_sys/patch_manager.h\"\n#include \"core/file_sys/program_metadata.h\"\n"),
        ("    // Load module\n    const VAddr base_address = GetInteger(process.GetEntryPoint());", "    // Standalone NSO has no NPDM. Use the existing default NS1 profile,\n    // but allocate its code layout before the materialized module pass.\n    // NS2 applications must use their authoritative ExeFS/NPDM route.\n    if (!file) {\n        return {ResultStatus::ErrorNullFile, {}};\n    }\n    const auto code_size = LoadModule(process, system, *file, 0, true, false);\n    if (!code_size || !*code_size || (*code_size & Core::Memory::YUZU_PAGEMASK)) {\n        return {ResultStatus::ErrorLoadingNSO, {}};\n    }\n    const auto metadata = FileSys::ProgramMetadata::GetDefault();\n    const std::uintptr_t aslr_offset = ((::Settings::values.rng_seed_enabled.GetValue()\n        ? ::Settings::values.rng_seed.GetValue() : Common::Random::Random64(0)) << 14) & 0xffc000;\n    if (process.LoadFromMetadata(system.Kernel(), metadata, *code_size, 0, aslr_offset).IsError()) {\n        return {ResultStatus::ErrorUnableToParseKernelMetadata, {}};\n    }\n\n    // Load module\n    const VAddr base_address = GetInteger(process.GetEntryPoint());"),
    )
    for before, after in reviewed:
        assert expected.count(before) == 1, ("G15: reviewed anchor changed", before[:80])
        expected = expected.replace(before, after, 1)
    assert expected.encode("utf-8") == maintained.read_bytes(), "G15: unreviewed byte drift"
print("ENCORE_MAINTAINED_NSO_PARITY_PASS G15=retired native=copy-only")
