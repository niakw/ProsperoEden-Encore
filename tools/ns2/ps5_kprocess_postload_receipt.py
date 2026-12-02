#!/usr/bin/env python3
"""Exact reversible receipt for selected NS2 failed-load KProcess registration.

Reverse the reviewed registration and NPDM-generation changes only on the
audit copy. Compiled vendor source is untouched.
"""
from __future__ import annotations
import hashlib

ORIGINAL_BLOB = "80d4186339ad6e48e86ec177a8946da67ea164ff"
REVIEWED_BLOB = "be6874e3f0f1ec74fc8f686408b97d9122dad561"
NPDM_BLOB = "e94b9979ca725273eede4e674691a8a375cb35f1"
RUN_ORIGINAL = "    // N52: only the real NS2 ExeFS process registered during loader handoff\n    // must treat a kernel scheduling failure as a failed launch. Keep Switch 1\n    // semantics byte-for-byte below, until generic behavior is independently audited.\n    if (m_process && m_process->GetProcessId() != 0 &&\n        Eden::NS2::SvcTrace::active_pid.load(std::memory_order_acquire) ==\n            m_process->GetProcessId()) {"
RUN_NPDM = "    // Use the effective NPDM generation, not the diagnostic trace owner.\n    // A trace may be absent or have moved to another process; neither\n    // changes the kernel scheduling failure contract for this NS2 process.\n    // Keep the historical NS1 branch below.\n    if (m_process && m_process->IsSwitch2()) {"
EARLY_ORIGINAL = """    Kernel::KProcess::Register(m_system.Kernel(), process);

"""
EARLY_CANDIDATE = """    // Register only after loader.Load has succeeded. If NPDM/NSO/firmware
    // loading fails before KProcess::Initialize, registering here leaves a
    // dangling intrusive list node when the slab object is destroyed.
    // Upstream Lichii #1574 / Eglantine eb579d2 found this exact failure.

"""
LATE_CANDIDATE = """    // This object is now fully loaded with valid NPDM parameters. A failed
    // load must never enter the global intrusive kernel object list.
    Kernel::KProcess::Register(m_system.Kernel(), process);

"""
LATE_ORIGINAL = ""

def git_blob(source: str) -> str:
    data=source.encode("utf-8")
    return hashlib.sha1(b"blob "+str(len(data)).encode()+bytes([0])+data).hexdigest()

def normalize_process_receipt(source: str) -> tuple[str,bool]:
    observed=git_blob(source)
    if observed == NPDM_BLOB:
        assert source.count(RUN_NPDM) == 1
        source = source.replace(RUN_NPDM, RUN_ORIGINAL, 1)
        observed = git_blob(source)
        assert observed == REVIEWED_BLOB, (
            "NPDM generation normalization changed unrelated owner code", observed)
    if observed == ORIGINAL_BLOB:
        return source, False
    assert observed == REVIEWED_BLOB, (
        "Unreviewed native KProcess source: no historical SHA exemption", observed)
    assert source.count(EARLY_CANDIDATE)==1
    assert source.count(LATE_CANDIDATE)==1
    assert source.count("Kernel::KProcess::Register(m_system.Kernel(), process);")==1
    original=source.replace(EARLY_CANDIDATE,EARLY_ORIGINAL,1)
    original=original.replace(LATE_CANDIDATE,LATE_ORIGINAL,1)
    assert git_blob(original)==ORIGINAL_BLOB, (
        "PS5 KProcess registration normalized source does not reconstruct original")
    return original, True
