#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Host-only proof for keyed F07 shader miss accounting (no PS5 execution)."""
from __future__ import annotations
import importlib.util
from pathlib import Path
import sys

root = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location(
    "eden_shader_miss_analysis", root / "tools/analyze-ps5-cold-shader-misses.py"
)
assert spec and spec.loader
module = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = module
spec.loader.exec_module(module)

logs = [
    "2026-10-29T08:00:00Z [PS5] EDEN_VULKAN_SHADER_MISS kind=graphics key=0123456789abcdef retry=0 success=0 cpu_ns=5000000",
    "EDEN_VULKAN_SHADER_MISS kind=graphics key=0123456789ABCDEF retry=1 success=1 cpu_ns=2000000",
    "EDEN_VULKAN_SHADER_MISS kind=graphics key=0000000000000001 retry=0 success=1 cpu_ns=12000000",
    "EDEN_VULKAN_SHADER_MISS kind=compute key=0000000000000002 retry=0 success=1 cpu_ns=1000000",
    "EDEN_VULKAN_SHADER_MISS kind=compute key=0000000000000003 retry=0 success=0 cpu_ns=500000",
    "EDEN_VULKAN_SHADER_MISS kind=compute key=invalid retry=0 success=0 cpu_ns=500000",
    "EDEN_GPU_CACHE_PHASE frame=100 phase=shader_cfg window_samples=1 window_ns=100",
]
records, malformed = module.parse(logs)
assert len(records) == 5 and malformed == 1
assert records[0].key == records[1].key
assert module.nearest_rank_95([100, 200, 300, 400, 500]) == 500
output = module.report(records, malformed)
assert "shader_miss_records=5 malformed=1" in output
assert "graphics: attempts=3 unique_keys=2 cold=2 retry=1 failures=1" in output
assert "cpu_sum_ms=19.000 cold_cpu_ms=17.000 retry_cpu_ms=2.000" in output
assert "compute: attempts=2 unique_keys=2 cold=2 retry=0 failures=1" in output
assert "cpu_sum_ms=1.500" in output
assert "slow_key=0000000000000001 retry=0 success=1 cpu_ms=12.000" in output
assert "No frame IDs" in output
assert "NO_VALID_SHADER_MISSES malformed=1" == module.report([], 1)
assert module.parse(["EDEN_VULKAN_SHADER_MISS kind=graphics key=0123456789abcdef retry=2 success=1 cpu_ns=1"]) == ([], 1)
assert module.parse(["EDEN_VULKAN_SHADER_MISS kind=graphics key=0123456789abcdef retry=0 success=1 cpu_ns=-1"]) == ([], 1)
# Pin the parser's contract to the actual native emitter. The marker has
# no frame ID, and the four callsites are cold/retry graphics/compute only.
source = (root / "vendor/encore-active/eden/src/video_core/renderer_vulkan/vk_pipeline_cache_cost.cpp").read_text(
    encoding="utf-8"
)
assert "EDEN_VULKAN_SHADER_MISS kind=%s key=%016llx retry=%u " in source
assert "success=%u cpu_ns=%llu env_ns=%llu pool_ns=%llu " in source
assert r"cfg_ns=%llu ir_ns=%llu spirv_ns=%llu module_ns=%llu\n" in source
assert source.count("ColdShaderMissTrace cold_") == 4
# Exact diagnostics emitted by the selected C++ owners.
diagnostic_lines = [
    "2026-12-12T21:00:00Z EDEN_VULKAN_SHADER_REJECT kind=graphics key=0123456789ABCDEF what=Cyclic bindless handle expression is not implemented",
    "EDEN_VULKAN_SHADER_REJECT kind=compute key=0000000000000003 what=Other translator failure",
    "EDEN_VULKAN_PIPELINE_WAIT kind=graphics key=0123456789abcdef wait_ns=116867784 usable=1 mutex_ns=1604 post_mutex_ns=116866180",
    "EDEN_VULKAN_PIPELINE_WAIT kind=graphics key=bad wait_ns=1 usable=1 mutex_ns=0 post_mutex_ns=1",
    "EDEN_VULKAN_PIPELINE_WAIT kind=graphics key=0123456789abcdef wait_ns=200 usable=0 mutex_ns=30 post_mutex_ns=169",
]
rejects, waits, receipt_errors = module.parse_receipts(diagnostic_lines)
assert len(rejects) == 2 and len(waits) == 1 and receipt_errors == 2
assert waits[0].mutex_ns + waits[0].post_mutex_ns == waits[0].wait_ns
summary = module.receipt_report(records, rejects, waits, receipt_errors)
assert "graphics_rejections: failed_attempts=1 failed_keys=1 classified_keys=1" in summary
assert "compute_rejections: failed_attempts=1 failed_keys=1 classified_keys=1" in summary
assert "graphics_waits: events=1 usable=1 total_wall_ms=116.868" in summary
assert "unknown_reason_keys=0" in summary
assert "malformed_receipts=2" in summary
assert "Inline GPU-thread builds are not included in WAIT" in summary

# FC27-shaped partial logging: 80 failure ATTEMPTS, 60 distinct failed keys,
# with reasons for only 19 of them (24 receipts including duplicates).
failing = [
    module.Miss("graphics" if i < 55 else "compute",
                f"{i:016x}", False, False, 1000)
    for i in range(60)
]
failing.extend([
    module.Miss("graphics", f"{i:016x}", True, False, 1000)
    for i in range(20)
])
limited_rejects = [
    module.Reject("graphics", f"{i:016x}",
                  "Cyclic bindless handle expression is not implemented")
    for i in range(19)
]
limited_rejects.extend(limited_rejects[:5])
limited_report = module.receipt_report(failing, limited_rejects, [])
assert "graphics_rejections: failed_attempts=75 failed_keys=55 classified_keys=19" in limited_report
assert "unknown_reason_keys=36" in limited_report
assert "compute_rejections: failed_attempts=5 failed_keys=5 classified_keys=0" in limited_report
assert "unknown_reason_keys=5" in limited_report
assert "reason_keys=19 what=Cyclic bindless handle expression is not implemented" in limited_report
ambiguous = module.receipt_report(
    failing,
    limited_rejects + [module.Reject("graphics", "0000000000000000", "Other reason")],
    [])
assert "ambiguous_keys=1" in ambiguous
assert "classified_keys=18" in ambiguous
orphan = module.receipt_report([], limited_rejects[:1], [])
assert "orphan_reject_keys=1" in orphan

# Tie both parsers to actual selected emission sites; no guest bytes stored.
performance = (root / "headless/performance.h").read_text(encoding="utf-8")
assert "EDEN_VULKAN_SHADER_REJECT kind=%s key=%016llx what=%s" in source
assert "EDEN_VULKAN_PIPELINE_WAIT kind=%s key=%016llx wait_ns=%llu usable=%u mutex_ns=%llu post_mutex_ns=%llu" in performance
print("PASS F07: keyed misses, capped rejection receipts, separate worker waits and uncertainty")
print("No PS5 runtime measurement or FPS gain claimed")
