#!/usr/bin/env python3
"""Host witness for the FC27 fatal-path stack margin helper.

Compiles the real vendor guest_fault_dump.h with minimal kernel stand-ins that
model the console page table: SP exactly at the bottom of a 512 KiB
KMemoryState::Stack region. No PS5 build, console run or game binary needed.
"""
from pathlib import Path
import os
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parent.parent
VENDOR = Path(os.environ.get("EDEN_VENDOR_SRC",
                             str(ROOT / "vendor/encore-active/eden/src")))
HEADER = VENDOR / "core/hle/kernel/guest_fault_dump.h"
SOURCE = ROOT / "tools/ns2/test_guest_stack_margin.cpp"

STUBS = {
    "common/common_types.h": """#pragma once
#include <cstddef>
#include <cstdint>
using u8 = std::uint8_t;
using u16 = std::uint16_t;
using u32 = std::uint32_t;
using u64 = std::uint64_t;
using s64 = std::int64_t;
""",
    "core/hle/kernel/k_memory_block.h": """#pragma once
#include "common/common_types.h"
namespace Kernel {
enum class KMemoryState : u32 {
    Normal = 0x077EBD05U,
    Stack = 0x045C3C0BU,
};
struct KMemoryInfo {
    u64 m_address{};
    u64 m_size{};
    KMemoryState m_state{};
};
} // namespace Kernel
""",
    "core/hle/kernel/svc.h": """#pragma once
namespace Kernel::Svc {
struct PageInfo {};
} // namespace Kernel::Svc
""",
    "core/hle/kernel/svc_types.h": """#pragma once
#include "core/hle/kernel/svc.h"
""",
    "core/hle/kernel/k_process.h": """#pragma once
#include <cstring>
#include <vector>
#include "common/common_types.h"
#include "core/hle/kernel/k_memory_block.h"
#include "core/hle/kernel/svc.h"
namespace Kernel {
struct FakeResult {
    bool error{};
    bool IsError() const { return error; }
};
struct FakeRegion {
    u64 start{};
    u64 size{};
    KMemoryState state{};
};
struct KProcessPageTable {
    std::vector<FakeRegion> regions;
    FakeResult QueryInfo(KMemoryInfo* out_info, Svc::PageInfo*, u64 address) const {
        for (const auto& region : regions) {
            if (address >= region.start && address - region.start < region.size) {
                out_info->m_address = region.start;
                out_info->m_size = region.size;
                out_info->m_state = region.state;
                return {};
            }
        }
        return {true};
    }
};
struct FakeMemory {
    std::vector<u8> bytes;
    u64 base{};
    bool ReadBlock(u64 address, void* out, std::size_t size) const {
        if (address < base) {
            return false;
        }
        const u64 offset = address - base;
        if (offset > bytes.size() || size > bytes.size() - offset) {
            return false;
        }
        std::memcpy(out, bytes.data() + offset, size);
        return true;
    }
};
class KProcess {
public:
    KProcessPageTable& GetPageTable() { return page_table; }
    const KProcessPageTable& GetPageTable() const { return page_table; }
    FakeMemory& GetMemory() { return memory; }
    const FakeMemory& GetMemory() const { return memory; }
    KProcessPageTable page_table;
    FakeMemory memory;
};
} // namespace Kernel
""",
}


def main() -> int:
    if not HEADER.is_file():
        print(f"Missing vendor fatal helper: {HEADER}", file=sys.stderr)
        return 2
    header = HEADER.read_text()
    required = (
        "inline void DumpStackMargin(",
        "EDEN_GUEST_FAULT_STACK_MARGIN",
        "margin_bytes=%lld exhausted=%d found=%d",
        "Kernel::KMemoryState::Stack",
    )
    missing = [token for token in required if token not in header]
    if missing:
        print("Vendor helper drift: " + ", ".join(missing), file=sys.stderr)
        return 2
    cc = shutil.which("clang++") or shutil.which("g++")
    if not cc:
        print("Missing C++20 compiler", file=sys.stderr)
        return 2
    with tempfile.TemporaryDirectory(prefix="encore-fc27-stack-margin-") as tmp:
        stubs = Path(tmp) / "stubs"
        for rel, text in STUBS.items():
            path = stubs / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)
        for opt in ("-O0", "-O2"):
            executable = Path(tmp) / ("witness" + opt)
            subprocess.run(
                [cc, "-std=c++20", opt, "-Wall", "-Wextra", "-Werror", "-pedantic",
                 "-fsanitize=undefined", "-fno-sanitize-recover=all",
                 "-D__PROSPERO__", "-I", str(stubs), "-I", str(VENDOR),
                 str(SOURCE), "-o", str(executable)],
                check=True)
            subprocess.run([str(executable)], check=True)
            print("FC27 stack margin witness " + opt + ": PASS")
    print("Host witness only; PS5 fatal-path compilation and console FC27 stay unverified.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
