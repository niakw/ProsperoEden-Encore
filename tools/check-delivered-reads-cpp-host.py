#!/usr/bin/env python3
"""Compile and run FileSys::ReadDeliveredBytes and check its active callers.

Covers Eglantine #1308 (delivered-byte reads for loaders and NS services):
- ReadDeliveredBytes bounds by GetSize, clamps offsets, grows the read step and
  keeps only bytes actually returned by VfsFile::Read.
- IPS patch input, NS logo/icon/control/ListApplicationIcon paths and NCA/NSP/XCI
  loaders use delivered-byte reads instead of trusting a claimed size.
- ListApplicationIcon checks the transfer-memory table budget and caps icon
  bytes to the remaining transfer memory.

The host fixture compiles the real function body extracted from active vfs.cpp.
Host-only: no PS5 build, no console result and no full loader/service run.
"""
from pathlib import Path
import os
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "vendor/encore-active/eden/src"
VFS_H = SRC / "core/file_sys/vfs/vfs.h"
VFS_CPP = SRC / "core/file_sys/vfs/vfs.cpp"
IPS_CPP = SRC / "core/file_sys/ips_layer.cpp"
APP_MGR = SRC / "core/hle/service/ns/application_manager_interface.cpp"
RO_CONTROL = SRC / "core/hle/service/ns/read_only_application_control_data_interface.cpp"
NCA_CPP = SRC / "core/loader/nca.cpp"
NSP_CPP = SRC / "core/loader/nsp.cpp"
XCI_CPP = SRC / "core/loader/xci.cpp"
FIXTURE = ROOT / "tools/fixtures/delivered-reads-host.cpp"

vfs_h = VFS_H.read_text()
vfs_cpp = VFS_CPP.read_text()
ips_cpp = IPS_CPP.read_text()
app_mgr = APP_MGR.read_text()
ro_control = RO_CONTROL.read_text()
nca_cpp = NCA_CPP.read_text()
nsp_cpp = NSP_CPP.read_text()
xci_cpp = XCI_CPP.read_text()

# Source contract: declaration and implementation.
assert ("std::vector<u8> ReadDeliveredBytes(const VfsFile& file, std::size_t size,\n"
        "                                   std::size_t offset = 0);") in vfs_h
func_start = vfs_cpp.index(
    "std::vector<u8> ReadDeliveredBytes(const VfsFile& file, std::size_t size, "
    "std::size_t offset) {")
func_end = vfs_cpp.index("\n}\n", func_start) + 3
delivered_fn = vfs_cpp[func_start:func_end]
assert "const std::size_t got = file.Read(out.data() + at, want, offset + at);" in delivered_fn
assert "if (got < want) {" in delivered_fn
assert "step *= 2;" in delivered_fn

# Source contract: IPS patch input.
patch_start = ips_cpp.index("VirtualFile PatchIPS(")
patch_end = ips_cpp.index("\nstruct IPSwitchCompiler::IPSwitchPatch", patch_start)
patch_body = ips_cpp[patch_start:patch_end]
assert "auto in_data = ReadDeliveredBytes(*in, in->GetSize());" in patch_body
assert "ReadAllBytes" not in patch_body

# Source contract: NS logo/control paths.
assert ("const auto data = FileSys::ReadDeliveredBytes(\n"
        "        *file, (std::min)(file->GetSize(), static_cast<size_t>(out_buffer.size()) + 1));") in app_mgr
assert "file->ReadAllBytes()" not in app_mgr
assert ro_control.count("final_icon_data = FileSys::ReadDeliveredBytes(*control.second, full_size);") == 2
assert "final_icon_data.resize(full_size);" not in ro_control
assert "control.second->Read(final_icon_data.data(), full_size);" not in ro_control
assert "t_mem->GetSize() / sizeof(u64) > app_count" in ro_control
assert "std::memcpy(&app_id, app_ids_buffer.data() + i * sizeof(app_id), sizeof(app_id));" in ro_control
assert "if (size > 0 && size <= t_mem->GetSize() - out_length) {" in ro_control
assert "const auto icon = FileSys::ReadDeliveredBytes(*control.second, size);" in ro_control
assert "icon_size = icon.size();" in ro_control
assert "memory.WriteBlock(t_mem_address + (i + 1) * sizeof(u64), &icon_size, sizeof(icon_size));" in ro_control
assert "control.second->Read(full_icon_data.data(), full_size, 0);" not in ro_control

# Source contract: NCA/NSP/XCI loaders.
assert "const auto npdm_data = FileSys::ReadDeliveredBytes(*npdm_file, 0x30);" in nca_cpp
assert nca_cpp.count("buffer = FileSys::ReadDeliveredBytes(*asset, asset->GetSize());") == 2
assert "ReadAllBytes()" not in nca_cpp
assert "buffer = FileSys::ReadDeliveredBytes(*icon_file, icon_file->GetSize());" in nsp_cpp
assert "ReadAllBytes()" not in nsp_cpp
assert "buffer = FileSys::ReadDeliveredBytes(*icon_file, icon_file->GetSize());" in xci_cpp
assert "ReadAllBytes()" not in xci_cpp

compiler = (shutil.which("clang++-18") or shutil.which("clang++") or
            shutil.which("g++") or shutil.which("c++"))
assert compiler, "a C++20 host compiler is required"

fixture = FIXTURE.read_text().replace("//__DELIVERED_FUNCTION__", delivered_fn)
with tempfile.TemporaryDirectory(prefix="encore-delivered-reads-") as scratch:
    scratch_path = Path(scratch)
    source = scratch_path / "delivered-reads.cpp"
    source.write_text(fixture)
    for opt in ("-O0", "-O2"):
        exe = scratch_path / f"delivered-reads-{opt[1:]}"
        command = [
            compiler, "-std=c++20", opt, "-g", "-Wall", "-Wextra",
            "-fsanitize=address,undefined", "-fno-sanitize-recover=all",
            str(source), "-o", str(exe),
        ]
        built = subprocess.run(command, capture_output=True, text=True, timeout=180)
        assert built.returncode == 0, (opt, built.stderr[-6000:])
        env = dict(os.environ)
        env.setdefault("ASAN_OPTIONS", "detect_leaks=0")
        run = subprocess.run([str(exe)], capture_output=True, text=True, timeout=180, env=env)
        assert run.returncode == 0, (opt, run.stdout, run.stderr[-4000:])
        assert "DELIVERED_READS_HOST_PASS" in run.stdout, (opt, run.stdout)

print("DELIVERED_READS_HOST_PASS helper=1 ips=1 ns=1 loaders=1 "
      "sanitizers=address,undefined opt=O0,O2 ps5=unverified")
