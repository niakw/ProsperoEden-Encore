#!/usr/bin/env python3
"""Fail-closed contract for the source-complete encore-active Eden tree."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re
import shlex
import sys

ROOT = Path(__file__).resolve().parents[1]
FROZEN = ROOT / "vendor/sources/eden"
ACTIVE = ROOT / "vendor/encore-active/eden"

def digest(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()

def relative_files(root: Path) -> set[Path]:
    return {p.relative_to(root) for p in root.rglob("*") if p.is_file()}

def source_complete() -> tuple[set[Path], set[Path]]:
    assert FROZEN.is_dir() and ACTIVE.is_dir(), "Eden vendor roots missing"
    frozen = relative_files(FROZEN)
    active = relative_files(ACTIVE)
    missing = sorted(frozen - active)
    assert not missing, ("encore-active Eden mirror incomplete", missing[:50])
    for required in (Path("CMakeLists.txt"), Path("src/CMakeLists.txt"), Path("cpmfile.json")):
        assert required in active, ("required active Eden path missing", str(required))

    # A logical Eden header must have one ABI even when historical native
    # selectors expose both src/ and include/ roots. Divergent duplicate
    # headers are order-dependent and the real PS5 compiler can select the
    # stale side despite a narrower BEFORE include overlay.
    duplicate_headers = []
    src_root = ACTIVE / "src"
    include_root = ACTIVE / "include"
    if include_root.is_dir():
        for include_path in sorted(p for p in include_root.rglob("*") if p.is_file()):
            relative = include_path.relative_to(include_root)
            src_path = src_root / relative
            if src_path.is_file() and (
                src_path.stat().st_size != include_path.stat().st_size
                or digest(src_path) != digest(include_path)
            ):
                duplicate_headers.append(str(relative))
    assert not duplicate_headers, (
        "encore-active duplicate header ABI drift", duplicate_headers[:50]
    )
    return frozen, active

def executable_build_lines(path: Path) -> list[tuple[int, str]]:
    result = []
    for line_no, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        stripped = line.lstrip()
        if not stripped or stripped.startswith("#"):
            continue
        result.append((line_no, line))
    return result

def assert_no_frozen_build_paths() -> None:
    build_owners = (
        ROOT / "headless/CMakeLists.txt",
        ROOT / "headless/vulkan.cmake",
        ROOT / "headless/gpu_native_observability.cmake",
        ROOT / "headless/ns2_cpu6_source_bridge.cmake",
        ROOT / "tools/prepare-build.sh",
        ROOT / "tools/build-headless-native.sh",
    )
    violations = []
    # Build retired roots from segments so repository-wide stale-path scanners
    # do not mistake this guard's own literals for live consumers.
    retired_roots = (
        "vendor/" + "sources/" + "eden/",
        "vendor/" + "encore-active/" + "ns2-" + "runtime/",
        "vendor/" + "encore-active/" + "eden-" + "core/",
    )
    for path in build_owners:
        for line_no, line in executable_build_lines(path):
            for retired in retired_roots:
                if retired in line:
                    violations.append(
                        (str(path.relative_to(ROOT)), line_no, retired, line.strip())
                    )
                    break
    assert not violations, (
        "retired Eden owner path used by build orchestration", violations[:50]
    )

def assert_staged(staged: Path, active_files: set[Path]) -> None:
    staged = staged.resolve()
    assert staged.is_dir(), ("staged Eden source missing", str(staged))
    mismatches = []
    for relative in sorted(active_files):
        source = ACTIVE / relative
        target = staged / relative
        if not target.is_file():
            mismatches.append((str(relative), "missing"))
            continue
        if source.stat().st_size != target.stat().st_size or digest(source) != digest(target):
            mismatches.append((str(relative), "content"))
        if len(mismatches) >= 50:
            break
    assert not mismatches, ("staged Eden differs from encore-active", mismatches)

def inside(path: Path, root: Path) -> bool:
    try:
        path.resolve().relative_to(root.resolve())
        return True
    except ValueError:
        return False

def is_external_staged_dependency(relative: Path) -> bool:
    """Return true only for build-fetched dependencies, never Eden source owners."""
    parts = relative.parts
    return len(parts) >= 2 and parts[0] == ".cache" and parts[1] == "cpm"

# Keep the exception narrower than the staged tree itself: CPM dependencies are
# external build inputs, while every logical Eden source remains fail-closed.
assert is_external_staged_dependency(Path(".cache/cpm/fmt/12.1.0/src/format.cc"))
assert not is_external_staged_dependency(Path("src/core/core.cpp"))
assert not is_external_staged_dependency(Path(".cache/eden/core.cpp"))

def assert_compile_graph(compile_commands: Path, staged: Path) -> None:
    rows = json.loads(compile_commands.read_text(encoding="utf-8"))
    frozen_real = FROZEN.resolve()
    active_real = ACTIVE.resolve()
    staged_real = staged.resolve()
    bad = []
    staged_sources = 0
    verified = {}
    # A logical Eden TU may be selected either from the staged source-complete
    # tree or directly from vendor/encore-active, but never from both.  The
    # latter is still used by a few specialized PS5 selectors.  Mixing the two
    # roots for one relative path compiles the same logical owner twice and can
    # survive source-only checks until link/runtime.
    logical_owner_roots: dict[Path, set[str]] = {}
    forbidden_pattern = re.compile(r"(?:^|[/=])vendor/sources/eden/")
    for row in rows:
        directory = Path(row.get("directory") or compile_commands.parent)
        argv = row.get("arguments") or shlex.split(row["command"])
        for arg in argv:
            normalized = str(arg).replace("\\", "/")
            if forbidden_pattern.search(normalized):
                bad.append(("argument", normalized))
                break
        raw_file = Path(row["file"])
        source = raw_file if raw_file.is_absolute() else directory / raw_file
        source = source.resolve()
        if inside(source, frozen_real):
            bad.append(("compiled-frozen", str(source)))
            continue
        if inside(source, staged_real):
            relative = source.relative_to(staged_real)
            if is_external_staged_dependency(relative):
                # CPM sources are third-party dependencies materialized under
                # the staged checkout after encore-active is copied. They are
                # not logical Eden owners and therefore have no counterpart
                # under vendor/encore-active/eden.
                continue
            staged_sources += 1
            logical_owner_roots.setdefault(relative, set()).add("staged")
            canonical = active_real / relative
            if not canonical.is_file():
                bad.append(("staged-path-not-active", str(relative)))
                continue
            key = (source, canonical)
            if key not in verified:
                verified[key] = (
                    source.stat().st_size == canonical.stat().st_size
                    and digest(source) == digest(canonical)
                )
            if not verified[key]:
                bad.append(("staged-byte-drift", str(relative)))
        elif inside(source, active_real):
            # Direct maintained owners are valid only when the same logical TU
            # is not also compiled from the source-complete staged tree.
            relative = source.relative_to(active_real)
            logical_owner_roots.setdefault(relative, set()).add("direct-active")
        if len(bad) >= 50:
            break
    duplicate_logical_owners = sorted(
        (str(relative), sorted(roots))
        for relative, roots in logical_owner_roots.items()
        if len(roots) > 1
    )
    if duplicate_logical_owners:
        bad.extend(
            ("logical-owner-multi-root", f"{relative}: {','.join(roots)}")
            for relative, roots in duplicate_logical_owners[:50]
        )
    assert staged_sources > 0, "compile_commands contains no staged Eden sources"
    assert not bad, ("native compile graph escaped encore-active Eden", bad)
    print(
        f"ENCORE_ACTIVE_EDEN_COMPILE_GRAPH_PASS rows={len(rows)} "
        f"staged_sources={staged_sources} direct_active_allowed=1 "
        f"logical_multi_root=0 frozen=0"
    )

def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--staged", type=Path)
    parser.add_argument("--compile-commands", type=Path)
    args = parser.parse_args()
    frozen, active = source_complete()
    assert_no_frozen_build_paths()
    if args.staged:
        assert_staged(args.staged, active)
    if args.compile_commands:
        assert args.staged, "--compile-commands requires --staged"
        assert_compile_graph(args.compile_commands, args.staged)
    print(
        f"ENCORE_ACTIVE_EDEN_SOURCE_CLOSURE_PASS frozen_files={len(frozen)} "
        f"active_files={len(active)} missing=0"
    )
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
