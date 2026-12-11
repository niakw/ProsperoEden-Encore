#!/usr/bin/env python3
"""Host source receipt guard for five exact PS5 G21 shutdown owners.

Baseline and reviewed candidate must each have consistent 5-owner source
provenance. Mutations may not be admitted as historic source equivalence.
"""
from __future__ import annotations

from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from ci.ps5_g21_gpu_recent_successors import CURRENT as GL_RECENT_CURRENT
from ci.ps5_g21_gpu_shutdown_receipt import (
    OLD, REVIEWED, POST_FC27_CPU_WRITE, POST_GPU_DIRTY_COMPLETE_TYPE,
    git_blob, normalize_g21_shutdown_source, VULKAN_COMPOSITE_CURRENT,
)

assert len(OLD) == len(REVIEWED) == 5
base = ROOT / "vendor/encore-active/eden/src/video_core"
candidates = []
for filename in sorted(OLD):
    source = (base / filename).read_text()
    historic, reviewed = normalize_g21_shutdown_source(filename, source)
    assert git_blob(historic) == OLD[filename]
    live_blob = git_blob(source)
    if reviewed:
        # Both exact reviewed graphs are intentional: vendor #112 itself and
        # its FC27 CPU-write successor. normalize_g21_shutdown_source() must
        # still reconstruct the same immutable OLD owner byte-for-byte.
        expected_live = {REVIEWED[filename]}
        if filename in GL_RECENT_CURRENT:
            expected_live.add(GL_RECENT_CURRENT[filename])
        if filename == "gpu_vulkan.cpp":
            # The exact pinned renderer/compositor successor is verified and
            # reverted in memory before the immutable historical G21 oracle.
            expected_live.add(VULKAN_COMPOSITE_CURRENT)
        if filename in POST_FC27_CPU_WRITE:
            expected_live.add(POST_FC27_CPU_WRITE[filename])
        if filename in POST_GPU_DIRTY_COMPLETE_TYPE:
            expected_live.add(POST_GPU_DIRTY_COMPLETE_TYPE[filename])
        assert live_blob in expected_live, (filename, live_blob, sorted(expected_live))
    else:
        assert live_blob == OLD[filename], (filename, live_blob, OLD[filename])
    candidates.append(reviewed)
    for mutation in (
        source + "\n// unknown vendor source\n",
        source.replace("NotifyShutdown();", "NotifyShutdown(1);", 1)
          if reviewed else source.replace("~Impl()", "~Impl(int)", 1),
        source.replace("renderer.reset();", "renderer.release();", 1)
          if reviewed else source.replace("renderer;", "renderer_dummy;", 1),
    ):
        try:
            normalize_g21_shutdown_source(filename, mutation)
        except AssertionError:
            pass
        else:
            raise AssertionError(("Unreviewed G21 source drift accepted", filename))
assert all(candidates) or not any(candidates), (
    "Mixed historical and candidate GPU shutdown owners", candidates)
# Ensure the matrix consumes the strict receipt *before* N76/old G21 compare.
matrix = (ROOT / "tools/check-g21-gpu-profile-matrix-host.py").read_text()
assert matrix.count("normalize_g21_shutdown_source(") == 1
assert matrix.index("normalize_g21_shutdown_source(") < matrix.index(
    'if profile == "vulkan_native":')
assert 'assert maintained == expected, "G21 maintained source parity drift: " + profile' in matrix
assert 'assert results["vulkan_native"] == results["vulkan_native_dev"]' in matrix
print("G21_GPU_SHUTDOWN_SOURCE_RECEIPT_HOST_PASS five_owners=5 "
      f"candidate={int(all(candidates))} negative_mutations=15 "
      "G21_frozen_oracle=retained console_exit=unverified")
