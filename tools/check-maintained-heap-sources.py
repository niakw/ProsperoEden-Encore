#!/usr/bin/env python3
"""Verify exact maintained allocator sources and the legacy heap injection.

The source identities and four host C syntax variants are tested; hardware is not.
"""
from pathlib import Path
import hashlib
import platform
import shutil
import subprocess

root = Path(__file__).resolve().parents[1]
active = root / "vendor/encore-active/eden/tooling/native"
pinned = (root / "third_party/app_heap.c").read_text()
flat = (active / "app_heap_flat.c").read_text()
arenas = (active / "app_heap_arenas.c").read_text()
guard = (active / "heap_guard.h").read_bytes()
cmake = (root / "headless/CMakeLists.txt").read_text()
aligned = (root / "src/aligned_alloc.c").read_text()

# aligned_alloc is a separate final-link wrapper.  It must preserve the
# original caller before delegating to posix_memalign; otherwise the nested
# wrapper sees this application's shim as its caller and foreign libc/pthread
# allocations can re-enter Eden's private mspaces.
assert "EDEN_ALIGNED_ALLOC_APPLICATION_CALLER()" in aligned
assert "int __real_posix_memalign(" in aligned
assert "int __wrap_posix_memalign(" in aligned
assert "? __wrap_posix_memalign(&address, effective_alignment, size)" in aligned
assert ": __real_posix_memalign(&address, effective_alignment, size)" in aligned
assert not (root / "headless/heap_arenas.inc").exists()
assert not (root / "headless/heap_guard.h").exists()

def git_blob(content: bytes) -> str:
    return hashlib.sha1(b"blob " + str(len(content)).encode() + b"\0" + content).hexdigest()

assert git_blob(guard) == "56e4b920c93878d15c05a920f0119c1a23934a80"
for old, new in (
    ("128 MiB", "3072 MiB"),
    ("(128u * 1024u * 1024u)", "(3072u * 1024u * 1024u)"),
    ("#include <sys/mman.h>", "#include <sys/mman.h>\nvoid *eden_heap_pages(size_t);\nvoid eden_heap_pages_free(void *, size_t);\nsize_t eden_heap_pages_physical_size(void *);"),
    ("mmap(NULL, PS5_OPENGL_HEAP_SIZE, PROT_READ | PROT_WRITE,\n                    MAP_PRIVATE | MAP_ANON, -1, 0)", "eden_heap_pages(PS5_OPENGL_HEAP_SIZE)"),
    ("if (base == MAP_FAILED)", "if (base == NULL)"),
    ("munmap(base, PS5_OPENGL_HEAP_SIZE)", "eden_heap_pages_free(base, PS5_OPENGL_HEAP_SIZE)"),
    ('"PS5-OpenGL"', '"Eden-headless"'),
):
    assert old in pinned, ("pinned app heap drift", old)
    pinned = pinned.replace(old, new)
assert pinned.count("static atomic_int ps5_heap_state;") == 1
pinned = pinned.replace(
    "static atomic_int ps5_heap_state;",
    '#ifdef EDEN_HEAP_GUARD\n#include "heap_guard.h"\n#endif\nstatic atomic_int ps5_heap_state;',
)
assert flat == pinned, "flat source differs from former CMake output"

# The shipping arenas allocator has one PS5-only caller-origin fence before
# the former arena fragment. It is intentionally absent from the inactive
# flat oracle: validate the fence itself by exact blob, remove exactly that
# block, then keep the historical prefix/suffix and arena-fragment checks.
fence_start = arenas.index("#ifdef PS5_NATIVE\n/* libpthread/libc may allocate")
fence_end = arenas.index("void *sceLibcMspaceCreate", fence_start)
caller_fence = arenas[fence_start:fence_end]
assert git_blob(caller_fence.encode()) == "63a7ec44838637b26543ce7fcee7ba6793f5910b", "system allocator caller fence drift"
arena_baseline = arenas[:fence_start] + arenas[fence_end:]
start = pinned.index("static int ps5_heap_ready(void) {")
end = pinned.index("void ps5_opengl_heap_stats_print(unsigned iteration) {", start)
assert arena_baseline.startswith(pinned[:start]) and arena_baseline.endswith(pinned[end:])
historical = arena_baseline[len(pinned[:start]):len(arena_baseline)-len(pinned[end:])]
assert git_blob(historical.encode()) == "86b2fa464382d365908039a4613de8a2d204cab7", "arena fragment drift"
assert arenas.count("EDEN_HEAP_APPLICATION_CALLER()") >= 4
assert "if (!EDEN_HEAP_APPLICATION_CALLER() || !ps5_heap_ready())" in arenas
assert "return EDEN_HEAP_APPLICATION_CALLER() ? __wrap_malloc(size)" in arenas
assert 'write_derived("${PORT_BUILD_DIR}/app_heap.c"' not in cmake
assert 'set(EDEN_ACTIVE_HEAP_DIR "${PORT_ROOT}/vendor/encore-active/eden/tooling/native")' in cmake
assert 'set(EDEN_HEAP_UNIT "app_heap_arenas.c")' in cmake
assert 'set(EDEN_HEAP_UNIT "app_heap_flat.c")' in cmake
assert '"${EDEN_HEAP_SOURCE}")' in cmake
# EDEN_HEAP_GUARD is a costly development quarantine, not a required
# production-mode compiler define. The unified app ships the maintained
# arenas allocator without creating a separate debug/DEV binary. Both
# source variants and both macro states still receive syntax validation.
assert 'APPEND PROPERTY COMPILE_DEFINITIONS EDEN_HEAP_GUARD=1' not in cmake
assert 'set(EDEN_HEAP_UNIT "app_heap_arenas.c")' in cmake
assert 'set(EDEN_HEAP_UNIT "app_heap_flat.c")' in cmake
assert 'target_compile_definitions(eden-headless PRIVATE PS5_NATIVE=1)' in cmake
assert '#ifdef EDEN_HEAP_GUARD\n#include "heap_guard.h"' in arenas
assert '#ifdef EDEN_HEAP_GUARD\n#include "heap_guard.h"' in flat
assert 'file(READ "${EDEN_PORT_DIR}/heap_arenas.inc"' not in cmake
compiler = next((c for c in ("clang-18", "clang", "cc") if shutil.which(c)), None)
if compiler is None:
    raise RuntimeError("C compiler unavailable for maintained native heap syntax")
if platform.machine().lower() not in ("x86_64", "amd64"):
    # PS5 mspace guard uses x86-only pauses. The exact source/blob and
    # production CMake owner checks above ran, but Apple Silicon cannot
    # certify the x86-only syntax branches. Linux CI compiles all four.
    print("ENCORE_HEAP_SOURCE_OWNER_PASS x86_64_syntax=NOT_RUN_ON_THIS_HOST")
    raise SystemExit(0)
for path in (active / "app_heap_flat.c", active / "app_heap_arenas.c"):
    for guarded in (False, True):
        args = [compiler, "-std=gnu11", "-fsyntax-only", "-I", str(active)]
        if guarded:
            args.append("-DEDEN_HEAP_GUARD=1")
        subprocess.run([*args, str(path)], check=True, timeout=45)
print("ENCORE_HEAP_SINGLE_SOURCE_PASS variants=2 guard_macro_tested=both selected=arenas default=unguarded historic_blob=exact")
