#!/usr/bin/env python3
"""Extract A64 ABI wrappers and four selected SVC implementations verbatim."""
import re
import sys
from pathlib import Path

owner, header, output = map(Path, sys.argv[1:])
src = owner.read_text()
hdr = header.read_text()
names = ("OutputDebugString", "SleepThread", "GetSystemTick", "Break", "ExitProcess")

def function(signature, source=src):
    marker = signature + " {"
    if source.count(marker) != 1:
        raise ValueError("SVC owner drift: " + signature)
    start = source.index(marker)
    brace = start + len(signature) + 1
    depth = 0
    for pos in range(brace, len(source)):
        if source[pos] == "{":
            depth += 1
        elif source[pos] == "}":
            depth -= 1
            if depth == 0:
                return source[start:pos + 1]
    raise ValueError("unbalanced SVC owner: " + signature)

start = "template <typename To, typename From>\n"
end = "\nstatic_assert(sizeof(ArbitrationType)"
if src.count(start) != 1 or src.count(end) != 1:
    raise ValueError("SVC conversion owner drift")
convert = start + src.split(start, 1)[1].split(end, 1)[0]
enums = []
cases = []
for name in names:
    enum = re.findall(r"^    " + name + r" = 0x[0-9a-fA-F]+,$", hdr, re.M)
    case = "    case SvcId::" + name + ": return SvcWrap_" + name + "64(system, args);"
    if len(enum) != 1 or src.count(case) != 1:
        raise ValueError("SVC dispatch owner drift: " + name)
    enums.extend(enum)
    cases.append(case)
# Select exact active implementations from the same vendor tree as svc.cpp.
leaf_signatures = {
    "svc_debug_string.cpp": ("Result OutputDebugString(Core::System& system, u64 address, u64 len)",
                             "Result OutputDebugString64(Core::System& system, uint64_t debug_str, uint64_t len)"),
    "svc_thread.cpp": ("void SleepThread(Core::System& system, s64 ns)",
                       "void SleepThread64(Core::System& system, int64_t ns)"),
    "svc_tick.cpp": ("int64_t GetSystemTick(Core::System& system)",
                     "int64_t GetSystemTick64(Core::System& system)"),
    "svc_process.cpp": ("void ExitProcess(Core::System& system)",
                        "void ExitProcess64(Core::System& system)"),
}
types = (owner.parent / "svc_types.h").read_text()
leaves = [function("enum class YieldType : s64", types) + ";"]
for path, signatures in leaf_signatures.items():
    leaf = (owner.parent / "svc" / path).read_text()
    for sig in signatures:
        body = function(sig, leaf)
        if path == "svc_process.cpp" and sig == "void ExitProcess(Core::System& system)":
            # The host JIT fixture checks the real ExitProcess state/teardown ordering.
            # The NS1-only register/backtrace diagnostic needs a complete live
            # KProcess, ARM interface and physical core, which the fixture does
            # not model. Omit only this diagnostics block from the generated
            # fixture; the native and Linux runtime vendor sources stay intact.
            begin_marker = "#ifndef PS5_NATIVE\\n"
            end_marker = "#endif\\n"
            if body.count(begin_marker) != 1:
                raise ValueError("ExitProcess NS1 diagnostic guard drift")
            begin = body.index(begin_marker)
            end = body.find(end_marker, begin)
            if end < 0:
                raise ValueError("ExitProcess NS1 diagnostic end drift")
            diagnostic = body[begin:end + len(end_marker)]
            if ("GetBacktraceFromContext" not in diagnostic or
                    "GetArmInterface" not in diagnostic):
                raise ValueError("ExitProcess NS1 diagnostic owner drift")
            body = body[:begin] + body[end + len(end_marker):]
            if ("ASSERT_MSG(current_process->GetState()" not in body or
                    "system.Exit();" not in body or "ExitThread(system);" not in body):
                raise ValueError("ExitProcess core termination contract drift")
        leaves.append(body)

parts = [
    "// Generated active ABI and selected SVC implementations; kernel dependencies are host adapters.",
    "enum class SvcId : std::uint32_t {\n" + "\n".join(enums) + "\n};",
    function("static uint64_t GetArg64(std::span<uint64_t, 8> args, int n)"),
    function("static void SetArg64(std::span<uint64_t, 8> args, int n, uint64_t result)"),
    convert,
]
parts.extend(leaves)
for name in names:
    parts.append(function("static void SvcWrap_" + name + "64(Core::System& system, std::span<uint64_t, 8> args)"))
parts.append("static void DispatchFixture64(Core::System& system, std::uint32_t imm, std::span<uint64_t, 8> args) {\n"
             "    switch (SvcId(imm)) {\n" + "\n".join(cases) +
             "\n    default: throw std::runtime_error(\"unexpected fixture SVC\");\n    }\n}")
output.write_text("\n\n".join(parts) + "\n")
