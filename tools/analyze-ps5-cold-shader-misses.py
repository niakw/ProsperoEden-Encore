#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Aggregate exact keyed F07 cold shader CPU miss/retry diagnostics.

These samples measure the GPU-owner CPU work in CreateGraphicsPipeline /
CreateComputePipeline. They exclude the Vulkan worker wait and GPU execution.
There is no frame ID in this marker: never attribute a miss to a late frame.
"""
from __future__ import annotations

import argparse
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
import re

MARKER = "EDEN_VULKAN_SHADER_MISS "
REJECT_MARKER = "EDEN_VULKAN_SHADER_REJECT "
WAIT_MARKER = "EDEN_VULKAN_PIPELINE_WAIT "
REJECT = re.compile(
    r"\bEDEN_VULKAN_SHADER_REJECT kind=(graphics|compute) "
    r"key=([0-9a-fA-F]{16}) what=(.+?)\s*$"
)
WAIT = re.compile(
    r"\bEDEN_VULKAN_PIPELINE_WAIT kind=(graphics|compute) "
    r"key=([0-9a-fA-F]{16}) wait_ns=([0-9]+) usable=([01]) "
    r"mutex_ns=([0-9]+) post_mutex_ns=([0-9]+)(?=\s|$)"
)

RECORD = re.compile(
    r"\bEDEN_VULKAN_SHADER_MISS kind=(graphics|compute) "
    r"key=([0-9a-fA-F]{16}) retry=([01]) success=([01]) cpu_ns=([0-9]+)"
    r"(?: env_ns=([0-9]+) pool_ns=([0-9]+) cfg_ns=([0-9]+) "
    r"ir_ns=([0-9]+) spirv_ns=([0-9]+) module_ns=([0-9]+))?(?=\s|$)"
)


@dataclass(frozen=True)
class Miss:
    kind: str
    key: str
    retry: bool
    success: bool
    cpu_ns: int
    stages: tuple[int, int, int, int, int, int] | None = None


def parse(lines: list[str]) -> tuple[list[Miss], int]:
    records: list[Miss] = []
    malformed = 0
    for line in lines:
        if MARKER not in line:
            continue
        match = RECORD.search(line)
        if match is None:
            malformed += 1
            continue
        kind, key, retry, success, ns, *stage_fields = match.groups()
        if "env_ns=" in line and stage_fields[0] is None:
            malformed += 1
            continue
        stages = tuple(int(v) for v in stage_fields) if stage_fields[0] is not None else None
        records.append(Miss(kind, key.lower(), retry == "1", success == "1", int(ns), stages))
    return records, malformed


@dataclass(frozen=True)
class Reject:
    kind: str
    key: str
    reason: str


@dataclass(frozen=True)
class Wait:
    kind: str
    key: str
    wait_ns: int
    usable: bool
    mutex_ns: int
    post_mutex_ns: int


def parse_receipts(lines: list[str]) -> tuple[list[Reject], list[Wait], int]:
    """Parse independently; quota-limited REJECT records cannot corrupt MISS counts."""
    rejects: list[Reject] = []
    waits: list[Wait] = []
    malformed = 0
    for line in lines:
        if REJECT_MARKER in line:
            match = REJECT.search(line)
            if match is None or len(match.group(3).strip()) > 160:
                malformed += 1
            else:
                kind, key, reason = match.groups()
                rejects.append(Reject(kind, key.lower(), reason.strip()))
        if WAIT_MARKER in line:
            match = WAIT.search(line)
            if match is None:
                malformed += 1
                continue
            kind, key, elapsed, usable, mutex, post = match.groups()
            elapsed_ns, mutex_ns, post_ns = int(elapsed), int(mutex), int(post)
            if mutex_ns + post_ns != elapsed_ns:
                malformed += 1
                continue
            waits.append(Wait(kind, key.lower(), elapsed_ns, usable == "1",
                              mutex_ns, post_ns))
    return rejects, waits, malformed


def receipt_report(misses: list[Miss], rejects: list[Reject],
                   waits: list[Wait], malformed: int = 0) -> str:
    """Key-level coverage only: never invent per-attempt or per-frame attribution."""
    from collections import Counter

    out = [f"shader_reject_receipts={len(rejects)} pipeline_wait_receipts={len(waits)}"
           f" malformed_receipts={malformed}"]
    for kind in ("graphics", "compute"):
        failed = [m for m in misses if m.kind == kind and not m.success]
        failed_keys = {m.key for m in failed}
        reasons: dict[str, set[str]] = defaultdict(set)
        for receipt in rejects:
            if receipt.kind == kind:
                reasons[receipt.key].add(receipt.reason)
        classified = {key for key in failed_keys
                      if len(reasons.get(key, set())) == 1}
        ambiguous = {key for key in failed_keys
                     if len(reasons.get(key, set())) > 1}
        unknown = failed_keys - classified - ambiguous
        orphan = set(reasons) - failed_keys
        out.append(
            f"{kind}_rejections: failed_attempts={len(failed)} "
            f"failed_keys={len(failed_keys)} classified_keys={len(classified)} "
            f"ambiguous_keys={len(ambiguous)} unknown_reason_keys={len(unknown)} "
            f"orphan_reject_keys={len(orphan)}"
        )
        counts = Counter(next(iter(reasons[key])) for key in classified)
        for reason, count in sorted(counts.items(), key=lambda item: (-item[1], item[0])):
            out.append(f"  reason_keys={count} what={reason}")
        selected_waits = [w for w in waits if w.kind == kind]
        if selected_waits:
            maximum = max(selected_waits, key=lambda w: w.wait_ns)
            out.append(
                f"{kind}_waits: events={len(selected_waits)} "
                f"usable={sum(w.usable for w in selected_waits)} "
                f"total_wall_ms={sum(w.wait_ns for w in selected_waits) / 1_000_000:.3f} "
                f"mutex_wall_ms={sum(w.mutex_ns for w in selected_waits) / 1_000_000:.3f} "
                f"post_mutex_wall_ms={sum(w.post_mutex_ns for w in selected_waits) / 1_000_000:.3f} "
                f"p95_wall_ms={nearest_rank_95([w.wait_ns for w in selected_waits]) / 1_000_000:.3f} "
                f"worst_key={maximum.key} worst_wall_ms={maximum.wait_ns / 1_000_000:.3f}"
            )
        else:
            out.append(f"{kind}_waits: events=0")
    out.append(
        "NOTE: REJECT quotas conceal reasons; UNKNOWN means not reported, "
        "not a proven bindless cycle. Repeated attempts can share a key."
    )
    out.append(
        "NOTE: worker WAIT wall time can overlap shader compilation and is "
        "not GPU execution or a per-frame stall. Inline GPU-thread builds "
        "are not included in WAIT."
    )
    return "\n".join(out)


def nearest_rank_95(values: list[int]) -> int:
    if not values:
        return 0
    ordered = sorted(values)
    return ordered[(95 * len(ordered) + 99) // 100 - 1]


def report(records: list[Miss], malformed: int = 0) -> str:
    if not records:
        return f"NO_VALID_SHADER_MISSES malformed={malformed}"
    out = [f"shader_miss_records={len(records)} malformed={malformed}"]
    by_kind: dict[str, list[Miss]] = defaultdict(list)
    for record in records:
        by_kind[record.kind].append(record)
    for kind in ("graphics", "compute"):
        items = by_kind[kind]
        if not items:
            out.append(f"{kind}: attempts=0")
            continue
        first = [item for item in items if not item.retry]
        retry = [item for item in items if item.retry]
        failures = sum(not item.success for item in items)
        total_ns = sum(item.cpu_ns for item in items)
        out.append(
            f"{kind}: attempts={len(items)} unique_keys={len({item.key for item in items})} "
            f"cold={len(first)} retry={len(retry)} failures={failures} "
            f"cpu_sum_ms={total_ns / 1_000_000:.3f} "
            f"cold_cpu_ms={sum(item.cpu_ns for item in first) / 1_000_000:.3f} "
            f"retry_cpu_ms={sum(item.cpu_ns for item in retry) / 1_000_000:.3f} "
            f"p95_attempt_ms={nearest_rank_95([item.cpu_ns for item in items]) / 1_000_000:.3f} "
            f"max_attempt_ms={max(item.cpu_ns for item in items) / 1_000_000:.3f}"
        )
        staged = [item for item in items if item.stages is not None]
        if staged:
            stage_totals = tuple(sum(item.stages[i] for item in staged) for i in range(6))
            out.append(
                f"  staged_attempts={len(staged)}/{len(items)} "
                + " ".join(
                    f"{name}_sum_ms={value / 1_000_000:.3f}"
                    for name, value in zip(
                        ("env", "pool", "cfg", "ir", "spirv", "module"), stage_totals
                    )
                )
            )
        slowest = sorted(items, key=lambda item: item.cpu_ns, reverse=True)[:5]
        for item in slowest:
            out.append(
                f"  slow_key={item.key} retry={int(item.retry)} "
                f"success={int(item.success)} cpu_ms={item.cpu_ns / 1_000_000:.3f}"
                + (
                    " " + " ".join(
                        f"{name}_ms={value / 1_000_000:.3f}"
                        for name, value in zip(
                            ("env", "pool", "cfg", "ir", "spirv", "module"), item.stages
                        )
                    ) if item.stages is not None else " stages=not_recorded"
                )
            )
    out.append(
        "NOTE: CPU miss costs include synchronous translation/admission, not "
        "Vulkan worker waits or GPU completion. No frame IDs: this is not "
        "per-frame causality or proof of an FPS gain."
    )
    out.append(
        "NOTE: repeated log capture may duplicate records; counts are "
        "observed log events, not guaranteed distinct pipeline creations."
    )
    return "\n".join(out)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("logs", type=Path, nargs="+")
    args = parser.parse_args()
    for path in args.logs:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        records, malformed = parse(lines)
        rejects, waits, receipt_errors = parse_receipts(lines)
        print(path)
        print(report(records, malformed))
        print(receipt_report(records, rejects, waits, receipt_errors))


if __name__ == "__main__":
    main()
