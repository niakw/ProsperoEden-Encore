#!/usr/bin/env python3
"""N50 exact vendor owner and PS5 device-memory continuity guard baseline."""
from pathlib import Path
import hashlib

ROOT = Path(__file__).resolve().parents[2]
OWNER = ROOT / "vendor/encore-active/eden/src/core/device_memory_manager.inc"
HELPER = ROOT / "vendor/encore-active/eden/src/core/ns2_egl_continuity_guard.h"
CMAKE = (ROOT / "headless/CMakeLists.txt").read_text()

def blob(t):
    b = t.encode()
    return hashlib.sha1(b"blob "+str(len(b)).encode()+b"\0"+b).hexdigest()

def once(t, old, new):
    assert t.count(old) == 1, ("N50 maintained source drift", old[:70])
    return t.replace(old, new)

t = OWNER.read_text()
assert HELPER.is_file() and "CutContinuityAt(" in HELPER.read_text()
assert blob(t) == "9a23d9c5b86794880130ce29ae505226e4abd6ad", (
    "N50 maintained native device-memory owner drift")
t = once(t,
    '#include "core/device_memory_manager.h"\n'
    '#ifdef EDEN_NS2_DEVICE_CONTINUITY\n'
    '#include "core/ns2_egl_continuity_guard.h"\n#endif',
    '#include "core/device_memory_manager.h"')
call = (
    "#ifdef EDEN_NS2_DEVICE_CONTINUITY\n"
    "    Eden::NS2::GpuMemory::CutContinuityAt(start_page_d,\n"
    "        [&](size_t index) { return AtomicLoadContinuity(tracked_entries[index]); },\n"
    "        [&](size_t index, u32 new_count) {\n"
    "            AtomicStoreContinuity(tracked_entries.GetUnchecked(index), new_count);\n"
    "        });\n"
    "#endif\n"
)
call_with_comment = call.replace(
    "#ifdef EDEN_NS2_DEVICE_CONTINUITY\n",
    "#ifdef EDEN_NS2_DEVICE_CONTINUITY\n"
    "    // End a previously tracked physical run before mapping state changes.\n",
    1)
assert t.count(call_with_comment) == 1 and t.count(call) == 1
t = t.replace(call_with_comment, "", 1).replace(call, "", 1)
# Preserve the current canonical PS5 memory-manager owner after removing the
# exact N50 continuity hooks; this remains a strict whole-owner drift pin.
assert blob(t) == "a49b7204de9c2cf3c532ec0840f3f7805e5467ce", (
    "N50 changed unrelated PS5 atomic/reverse-map code")
for token in ("AtomicLoadPhysical(", "AtomicStorePhysical(",
              "AtomicLoadReverse(", "AtomicStoreReverse(",
              "deferred_cached_updates.load(", "Contains("):
    assert token in t, ("N50 PS5 memory safety token lost", token)
assert "option(EDEN_NS2_CONTINUITY_EXPERIMENTAL" not in CMAKE
assert "# N50: shared native PS5 device-memory contiguous page-run safety." in CMAKE
assert "if(PS5_NATIVE)" in CMAKE
assert "EDEN_NS2_DEVICE_CONTINUITY=1" in CMAKE
assert "headless/ns2/eglantine/core/device_memory_manager.inc" not in CMAKE
print("N50_NATIVE_DEVICE_MEMORY_SINGLE_VENDOR_OWNER_AND_BASELINE_PASS")
