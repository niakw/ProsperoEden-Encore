#!/usr/bin/env python3
"""Test the inactive FileSys VFS adapter using a minimal host VFS ABI substitute."""
from __future__ import annotations
from pathlib import Path
import importlib.util
import os
import subprocess
import tempfile
import sys

ROOT = Path(__file__).resolve().parent.parent

def load_fixture_module():
    path = ROOT / "tools/check-nup-v1-vfs-host.py"
    spec = importlib.util.spec_from_file_location("nup_vfs_fixtures", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module

def main():
    fixtures = load_fixture_module()
    with tempfile.TemporaryDirectory() as directory:
        temp = Path(directory)
        binary = temp / "nup-native-host"
        command = [
            os.environ.get("CXX", "g++"), "-std=c++20", "-O1",
            "-Wall", "-Wextra", "-Werror", "-pedantic",
            "-I", str(ROOT / "tools/nup-native-host-stub"),
            "-I", str(ROOT / "headless"),
            str(ROOT / "headless/nup_v1_vfs.cpp"),
            str(ROOT / "headless/nup_v1_native_vfs.cpp"),
            str(ROOT / "headless/nup_v1_native_content.cpp"),
            str(ROOT / "headless/nup_v1_native_aoc.cpp"),
            str(ROOT / "headless/nup_v1_native_loader.cpp"),
            str(ROOT / "headless/nup_v1_loader_route.cpp"),
            str(ROOT / "tools/nup-v1-native-host.cpp"),
            "-lcrypto", "-lzstd", "-lz", "-pthread", "-o", str(binary)
        ]
        if sys.platform == "darwin":
            for package in ("openssl@3", "zstd"):
                prefix = Path("/opt/homebrew/opt") / package
                if (prefix / "include").is_dir():
                    command += ["-I", str(prefix / "include")]
                if (prefix / "lib").is_dir():
                    command += ["-L", str(prefix / "lib"),
                                "-Wl,-rpath," + str(prefix / "lib")]
        subprocess.run(command, check=True)
        addon = temp / "addon.nup"
        addon.write_bytes(fixtures.layered_fixture(addon=True))
        standalone = temp / "standalone.nup"
        standalone.write_bytes(fixtures.layered_fixture(standalone=True))
        # A second, independently generated fixture has two addons, real
        # ExeFS/main + main.npdm and merged nested RomFS directories.
        path = ROOT / "tools/nup-v1-content-fixture.py"
        spec = importlib.util.spec_from_file_location("nup_content_fixture", path)
        assert spec and spec.loader
        content_module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(content_module)
        executable = temp / "executable.nup"
        executable.write_bytes(content_module.executable_fixture())
        foreign_update = temp / "foreign-update.nup"
        foreign_update.write_bytes(content_module.foreign_update_fixture())
        foreign_npdm = temp / "foreign-npdm.nup"
        foreign_npdm.write_bytes(content_module.mismatched_npdm_fixture())
        sibling_npdm = temp / "sibling-npdm.nup"
        sibling_npdm.write_bytes(content_module.sibling_npdm_fixture())
        malformed_meta = temp / "malformed-meta.nup"
        malformed_meta.write_bytes(content_module.bad_metadata_fixture())
        duplicate_locale = temp / "duplicate-locale.nup"
        duplicate_locale.write_bytes(content_module.duplicate_locale_fixture())
        addon_only = temp / "addon-only.nup"
        addon_only.write_bytes(content_module.add_on_only_fixture())
        oversized_npdm = temp / "oversized-npdm.nup"
        oversized_npdm.write_bytes(content_module.oversized_npdm_fixture())
        nacp_aoc = temp / "nacp-aoc.nup"
        nacp_aoc.write_bytes(content_module.nacp_aoc_fixture())
        nacp_extracted = temp / "nacp-extracted.nup"
        nacp_extracted.write_bytes(content_module.nacp_aoc_fixture(extracted=True))
        update_nacp = temp / "nacp-update-precedence.nup"
        update_nacp.write_bytes(content_module.update_nacp_precedence_fixture())
        corrupt_nacp = temp / "nacp-corrupt.nup"
        corrupt_nacp.write_bytes(content_module.corrupt_extracted_nacp_fixture())
        short_nacp = temp / "nacp-short.nup"
        short_nacp.write_bytes(content_module.short_extracted_nacp_fixture())
        valid_compressed = temp / "nacp-compressed-valid.nup"
        valid_compressed.write_bytes(content_module.compressed_nacp_fixture(variant="valid"))
        overlong_compressed = temp / "nacp-compressed-overlong.nup"
        overlong_compressed.write_bytes(content_module.compressed_nacp_fixture(variant="overlong"))
        partial_compressed = temp / "nacp-compressed-partial.nup"
        partial_compressed.write_bytes(content_module.compressed_nacp_fixture(variant="partial-entry"))
        oversized_icon = temp / "oversized-exefs-icon.nup"
        oversized_icon.write_bytes(content_module.oversized_icon_fixture())
        large_raw = temp / "large-raw.nup"
        large_raw.write_bytes(content_module.large_raw_fixture())
        edition = temp / "embedded-edition.nup"
        edition.write_bytes(content_module.embedded_edition_fixture())
        wrapped_edition = temp / "wrapped-embedded-edition.nup"
        wrapped_edition.write_bytes(content_module.embedded_edition_fixture(wrapped=True))
        paired_edition = temp / "paired-edition.nup"
        paired_edition.write_bytes(content_module.build([
            {"title_id": 0x0100123400000000, "version": 0, "kind": 0,
             "files": {"exefs/main": b"legacy-main",
                       "exefs/main.npdm": b"latest-npdm",
                       "romfs/state.bin": b"legacy-state"}},
            {"title_id": 0x0400123400000800, "version": 7, "kind": 1,
             "files": {"exefs/main": b"native-main",
                       "exefs/main.npdm": b"switch2-npdm",
                       "romfs/state.bin": b"native-state"}},
            {"title_id": 0x0100123400001000, "version": 2, "kind": 2,
             "files": {"romfs/bonus.bin": b"edition-addon",
                       "romfs/System/AoCUpgradeVersion.txt": b"7"}},
        ]))
        mixed_edition = temp / "mixed-edition.nup"
        mixed_edition.write_bytes(content_module.build([
            {"title_id": 0x0100123400000000, "version": 0, "kind": 0,
             "files": {"exefs/main": b"base-main",
                       "exefs/main.npdm": b"latest-npdm",
                       "romfs/state.bin": b"base-state"}},
            {"title_id": 0x0100123400000800, "version": 7, "kind": 1,
             "files": {"exefs/main": b"legacy-update-main",
                       "exefs/main.npdm": b"latest-npdm",
                       "program1/exefs/main": b"native-main",
                       "program1/exefs/main.npdm": b"switch2-npdm",
                       "program1/romfs/state.bin": b"native-state"}},
            {"title_id": 0x0100123400001000, "version": 2, "kind": 2,
             "files": {"romfs/bonus.bin": b"edition-addon",
                       "romfs/System/AoCUpgradeVersion.txt": b"7"}},
        ]))
        native_base_legacy_update = temp / "native-base-legacy-update.nup"
        native_base_legacy_update.write_bytes(content_module.build([
            {"title_id": 0x0100123400000000, "version": 0, "kind": 0,
             "files": {"exefs/main": b"native-base-main",
                       "exefs/main.npdm": b"switch2-npdm",
                       "romfs/state.bin": b"native-base-state"}},
            {"title_id": 0x0100123400000800, "version": 7, "kind": 1,
             "files": {"exefs/main": b"legacy-update-main",
                       "exefs/main.npdm": b"latest-npdm",
                       "romfs/state.bin": b"legacy-update-state"}},
        ]))
        # Exercise the actual inverse package-ID relation, not only a
        # native NPDM inside a 01-platform package declaration.
        def inverse_edition(base_id, update_id):
            return content_module.build([
                {"title_id": base_id, "version": 0, "kind": 0,
                 "files": {"exefs/main": b"native-base-main",
                           "exefs/main.npdm": b"switch2-npdm",
                           "romfs/state.bin": b"native-base-state"}},
                {"title_id": update_id, "version": 7, "kind": 1,
                 "files": {"exefs/main": b"legacy-update-main",
                           "exefs/main.npdm": b"latest-npdm",
                           "romfs/state.bin": b"legacy-update-state"}},
                {"title_id": 0x0100123400001000, "version": 2, "kind": 2,
                 "files": {"romfs/bonus.bin": b"inverse-upgrade",
                           "romfs/System/AoCUpgradeVersion.txt": b"7"}},
                {"title_id": 0x0100123400003000, "version": 99, "kind": 2,
                 "files": {"romfs/foreign.bin": b"foreign-upgrade",
                           "romfs/System/AoCUpgradeVersion.txt": b"99"}},
            ])
        inverse = temp / "inverse-edition.nup"
        inverse.write_bytes(inverse_edition(0x0400123400000001, 0x0100123400000800))
        inverse_foreign = temp / "inverse-foreign.nup"
        inverse_foreign.write_bytes(inverse_edition(0x0400123400000001, 0x0100123400002800))
        inverse_wrong_index = temp / "inverse-wrong-index.nup"
        inverse_wrong_index.write_bytes(inverse_edition(0x0400123400000000, 0x0100123400000800))
        native_only_edition = temp / "native-only-edition.nup"
        native_only_edition.write_bytes(content_module.build([
            {"title_id": 0x0100123400000800, "version": 7, "kind": 1,
             "files": {"program1/exefs/main": b"native-main",
                       "program1/exefs/main.npdm": b"switch2-npdm",
                       "program1/romfs/state.bin": b"native-state"}},
            {"title_id": 0x0100123400001000, "version": 1, "kind": 2,
             "files": {"romfs/bonus.bin": b"old-upgrade",
                       "romfs/System/AoCUpgradeVersion.txt": b"1"}},
            {"title_id": 0x0100123400001000, "version": 2, "kind": 2,
             "files": {"romfs/bonus.bin": b"marked-upgrade",
                       "romfs/state.bin": b"upgrade-state",
                       "romfs/System/Resource/table.Nin_Ounce.rsizetable": b"2"}},
            {"title_id": 0x0100123400001001, "version": 9, "kind": 2,
             "files": {"romfs/ordinary.bin": b"ordinary-addon"}},
            {"title_id": 0x0100123400003000, "version": 99, "kind": 2,
             "files": {"romfs/foreign.bin": b"foreign-addon",
                       "romfs/System/AoCUpgradeVersion.txt": b"99"}},
        ]))
        alternate_control = temp / "alternate-control.nup"
        alternate_control.write_bytes(content_module.build([
            {"title_id": 0x0100123400000000, "version": 1, "kind": 0,
             "files": {"exefs/main": b"synthetic-main",
                       "exefs/main.npdm": b"latest-npdm",
                       "exefs/application.nacp": bytes(0x4000)}},
        ]))
        embedded_control = temp / "embedded-control.nup"
        embedded_control.write_bytes(content_module.build([
            {"title_id": 0x0100123400000800, "version": 7, "kind": 1,
             "files": {"exefs/main": b"legacy-main",
                       "exefs/main.npdm": b"latest-npdm",
                       "program1/exefs/main": b"native-main",
                       "program1/exefs/main.npdm": b"switch2-npdm",
                       "program1/exefs/control.nacp": bytes(0x4000)}},
        ]))
        completed = subprocess.run(
            [str(binary), str(addon), str(standalone),
             str(executable), str(foreign_update), str(foreign_npdm),
             str(sibling_npdm), str(malformed_meta), str(duplicate_locale),
             str(addon_only), str(oversized_npdm), str(nacp_aoc),
             str(nacp_extracted), str(corrupt_nacp),
             str(short_nacp), str(valid_compressed),
             str(overlong_compressed), str(partial_compressed),
             str(oversized_icon), str(large_raw), str(edition), str(paired_edition), str(native_only_edition), str(mixed_edition),
             str(native_base_legacy_update), str(update_nacp),
             str(wrapped_edition), str(inverse), str(inverse_foreign),
             str(inverse_wrong_index), str(alternate_control), str(embedded_control)],
            check=False, capture_output=True, text=True)
        # Preserve the fail-closed exit but expose the C++ assertion that
        # selected the aborting fixture; CalledProcessError previously hid it.
        print(completed.stdout, end="")
        print(completed.stderr, end="", file=sys.stderr)
        completed.check_returncode()
        expected_identity = (
            "EDEN_NUP_CONTENT_ID npdm=0100123400000000 "
            "package=0100123400000800 kind=1 version=3 "
            "packages=7 addons=2 standalone=0"
        )
        assert expected_identity in completed.stderr, completed.stderr
        print("NUP_CONTENT_IDENTITY_DIAGNOSTIC_PASS")

if __name__ == "__main__":
    main()
