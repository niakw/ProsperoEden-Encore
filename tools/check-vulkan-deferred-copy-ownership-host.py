#!/usr/bin/env python3
"""Real GPU copy captures + scheduler chunks: allocation cost and delayed ownership."""
from pathlib import Path
import ast
import hashlib
import re
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
active = ROOT / 'vendor/encore-active/eden/src/video_core/renderer_vulkan'
tree = ast.parse((ROOT / 'tools/prepare-vulkan-port.py').read_text())
edits = next(ast.literal_eval(n.value) for n in tree.body
             if isinstance(n, ast.Assign) and any(isinstance(t, ast.Name) and
             t.id == 'deferred_copy_edits' for t in n.targets))
# The canonical owner migration merged the selected Vulkan translation units.
# Pin the exact current reviewed blobs and reconstruct the pre-deferred-copy
# source only by reversing the reviewed generator transforms. Unrelated drift
# is rejected by both the whole-file blob pins and the per-edit counts.
current_blobs = {
    'vk_buffer_cache': '2a797ab01680ae9dbcd778511809444914782510',
    'vk_texture_cache': 'bd0afaafb40afcb0030b8800e1187050cd0878d2',
}
# The F07 upload-record rollback guard also checks that this oracle pins the
# accepted-record initialization delta in the generator and active source.
f07_upload_label = 'F07 native image initialized only after accepted upload record'
f07_upload_deltas = []
for statement in tree.body:
    if not isinstance(statement, ast.Expr) or not isinstance(statement.value, ast.Call):
        continue
    call = statement.value
    if not isinstance(call.func, ast.Name) or call.func.id != 'apply_reviewed_delta':
        continue
    if len(call.args) != 4:
        continue
    try:
        path, old, new, label = (ast.literal_eval(arg) for arg in call.args)
    except (ValueError, TypeError, SyntaxError):
        continue
    if label == f07_upload_label:
        f07_upload_deltas.append((path, old, new))
assert len(f07_upload_deltas) == 1
f07_path, f07_old, f07_new = f07_upload_deltas[0]
assert f07_path == 'vk_texture_cache_cost.cpp'
assert f07_old and f07_new and f07_old != f07_new
f07_active = (active / 'vk_texture_cache_cost.cpp').read_text()
assert f07_active.count(f07_new) == 1
assert 'const bool was_initialized = initialized;' in f07_new
assert f07_new.index('scheduler->Record') < f07_new.rindex('initialized = true;')
captures = []
for module, changes in edits.items():
    current = (active / (module + '_cost.cpp')).read_text()
    blob = hashlib.sha1(
        b'blob ' + str(len(current.encode())).encode() + b'\0' + current.encode()
    ).hexdigest()
    assert blob == current_blobs[module], (
        "deferred-copy active Vulkan source drift", module, blob)
    previous = current
    for old, new, count in reversed(changes):
        assert previous.count(new) == count, (module, new)
        previous = previous.replace(new, old)
    pattern = r'\[([^\[\]]*\bvk_copies\b[^\[\]]*)\]\('
    old_captures = list(re.finditer(pattern, previous))
    new_captures = list(re.finditer(pattern, current))
    assert len(old_captures) == len(new_captures) == (2 if module == 'vk_buffer_cache' else 5)
    for index, (old, new) in enumerate(zip(old_captures, new_captures)):
        nested = 'buffers =' in new.group(1)
        kind = 'VkBufferCopy' if module == 'vk_buffer_cache' else 'VkBufferImageCopy' if nested or index else 'VkImageCopy'
        captures.append((old.group(1), new.group(1), kind, nested, module == 'vk_buffer_cache' and index == 0))

header = (active / 'vk_scheduler.h').read_text()
chunk = header[header.index('    class Command {'):header.index('    struct State {')]
# Fixture access sets the tail offset to force a failed Record before retry;
# the actual allocation, move, execution and destruction bodies stay intact.
chunk = chunk.replace('private:', 'public:')
record_start = '    template <typename T>\n        requires std::is_invocable_v<T, vk::CommandBuffer, vk::CommandBuffer>'
record = header[header.index(record_start):header.index('    /// Returns the current command buffer tick.')]
scheduler = (active / 'vulkan_scheduler.cpp').read_text()
begin = scheduler.index('void Scheduler::CommandChunk::ExecuteAll(')
execute = scheduler[begin:scheduler.index('\n}\n', begin) + 3]
cpp = r'''
#include <vulkan/vulkan_core.h>
#include <boost/container/small_vector.hpp>
#include <array>
#include <cassert>
#include <cstddef>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <functional>
#include <new>
#include <type_traits>
#include <utility>
using u8 = std::uint8_t; using u64 = std::uint64_t;
static unsigned allocations;
void* operator new(std::size_t n) {
    ++allocations;
    if (void* p = std::malloc(n)) return p;
    throw std::bad_alloc{};
}
void operator delete(void* p) noexcept { std::free(p); }
void operator delete(void* p, std::size_t) noexcept { std::free(p); }
namespace Common { std::size_t AlignUp(std::size_t n, std::size_t a) { return (n + a - 1) & ~(a - 1); } }
template<class Range> u64 Digest(const Range& values) {
    u64 hash = 0;
    for (const auto& value : values) {
        if constexpr (requires { value.begin(); }) hash = hash * 131 + Digest(value);
        else {
            const auto* bytes = reinterpret_cast<const u8*>(&value);
            for (std::size_t i = 0; i < sizeof(value); ++i) hash = hash * 131 + bytes[i];
        }
    }
    return hash;
}
namespace vk { struct CommandBuffer {
    u64* observed;
    template<class R> void Check(const R& values) const { *observed = Digest(values); }
}; }
namespace Vulkan {
class Scheduler {
public:
CHUNK
RECORD
    std::array<CommandChunk, 2> chunks;
    CommandChunk* chunk = &chunks[0];
    unsigned switches = 0;
    unsigned invalidations = 0;
    // The maintained native scheduler increments its command epoch before
    // each FIFO recording attempt, including one rejected at rollover.
    // This fixture includes the actual extracted RecordWithUploadBuffer.
    u64 recorded_command_serial = 0;
    // The extracted RecordWithUploadBuffer calls the real scheduler's
    // InvalidateState on rejected enqueue; expose the observable reset here.
    void InvalidateState() { ++invalidations; }
    void DispatchWork() { assert(++switches == 1); chunk = &chunks[1]; }
    void ForceRollover() { chunks[0].command_offset = 0x8000 - 1; }
    void Drain(u64& observed) {
        for (auto& c : chunks) c.ExecuteAll({&observed}, {&observed});
        assert(chunks[0].Empty() && chunks[1].Empty());
    }
};
EXECUTE
}
template<class T> void Fill(T& value, unsigned seed) {
    auto* bytes = reinterpret_cast<u8*>(&value);
    for (std::size_t i = 0; i < sizeof(T); ++i) bytes[i] = static_cast<u8>(seed + i);
}
// Exercise the native two-chunk rejection path as well as the normal
// successful rollover. A rejected upload must invalidate cached bindings
// and a subsequent accepted draw must remain executable.
void RejectedSecondRecord() {
    Vulkan::Scheduler scheduler;
    scheduler.ForceRollover();
    scheduler.chunks[1].command_offset = 0x8000 - 1;
    bool rejected = false;
    try {
        scheduler.Record([](vk::CommandBuffer) {});
    } catch (const std::bad_alloc&) {
        rejected = true;
    }
    assert(rejected && scheduler.invalidations == 1 && scheduler.switches == 1);
    assert(scheduler.recorded_command_serial == 1);
    // Neither rejected command was constructed: reset the synthetic test
    // offsets, then prove the next real record is successfully executed.
    scheduler.chunks[0].command_offset = 0;
    scheduler.chunks[1].command_offset = 0;
    u64 observed = 0;
    scheduler.Record([](vk::CommandBuffer cmdbuf) {
        const std::array<u64, 1> payload{73};
        cmdbuf.Check(payload);
    });
    scheduler.Drain(observed);
    assert(observed == Digest(std::array<u64, 1>{73}));
    assert(scheduler.invalidations == 1);
    assert(scheduler.recorded_command_serial == 2);
}
CASES
int main() {
    RejectedSecondRecord();
CALLS
    std::puts("DEFERRED_COPY_OWNERSHIP_PASS sites=7 delayed=1 chunk_rollover=1 chunk_reuse=1 sanitizers=ASan,UBSan");
}
'''
cases, calls = [], []
for index, (old, new, kind, nested, upload) in enumerate(captures):
    for label, capture in (('previous', old), ('active', new)):
        payload = f'boost::container::small_vector<{kind}, {8 if kind == "VkBufferCopy" else 16}>'
        container = f'boost::container::small_vector<{payload}, 8>' if nested else payload
        fill = 'for (unsigned i = 0; i < 32; ++i) { auto& v = vk_copies.emplace_back(); for (unsigned j = 0; j < 64; ++j) { auto& p = v.emplace_back(); Fill(p, i + j); } }' if nested else 'for (unsigned i = 0; i < 128; ++i) { auto& p = vk_copies.emplace_back(); Fill(p, i); }'
        names = [part.strip().split('=', 1)[0].strip() for part in capture.split(',')]
        use = ' '.join('(void)' + n + ';' for n in names if n != 'vk_copies')
        method = 'RecordWithUploadBuffer' if upload else 'Record'
        signature = 'vk::CommandBuffer cmdbuf, vk::CommandBuffer' if upload else 'vk::CommandBuffer cmdbuf'
        cases.append(f'''
void {label}_{index}() {{
    Vulkan::Scheduler scheduler;
    scheduler.ForceRollover();
    u64 expected = 0, observed = 0;
    unsigned copies_allocated = 0;
    {{
        {container} vk_copies;
        {fill}
        expected = Digest(vk_copies);
        [[maybe_unused]] VkBuffer src_buffer{{}}, dst_buffer{{}};
        [[maybe_unused]] VkImage dst_image{{}}, src_image{{}}, vk_image{{}}, temp_vk_image{{}};
        [[maybe_unused]] const VkImage* original_image = &vk_image;
        [[maybe_unused]] VkImageAspectFlags aspect_mask{{}}, vk_aspect_mask{{}};
        [[maybe_unused]] bool barrier = true, was_initialized = true;
        [[maybe_unused]] boost::container::small_vector<VkBuffer, 8> buffers_vector(32);
        const auto before = allocations;
        scheduler.{method}([{capture}]({signature}) {{ {use} cmdbuf.Check(vk_copies); }});
        copies_allocated = allocations - before;
        vk_copies.clear(); // caller storage is gone before deferred execution
    }}
    assert(scheduler.switches == 1);
    scheduler.Drain(observed);
    assert(observed == expected);
    assert(copies_allocated {'>' if label == 'previous' else '=='} 0);
    scheduler.Record([](vk::CommandBuffer cmdbuf) {{ const std::array<u64, 1> value{{91}}; cmdbuf.Check(value); }});
    scheduler.Drain(observed);
    assert(observed == Digest(std::array<u64, 1>{{91}}));
    assert(scheduler.recorded_command_serial == 2);
    std::printf("DEFERRED_COPY site={index} mode={label} capture_allocations=%u\\n", copies_allocated);
}}
''')
        calls.append(f'    {label}_{index}();')
cpp = cpp.replace('CHUNK', chunk).replace('RECORD', record).replace('EXECUTE', execute)
cpp = cpp.replace('CASES', '\n'.join(cases)).replace('CALLS', '\n'.join(calls))
compiler = shutil.which('clang++-18') or shutil.which('clang++') or shutil.which('g++')
assert compiler
boost = ROOT / 'vendor/sources/eden-cpm/boost/boost-1.90.0'
includes = ['-I' + str(p) for p in sorted(boost.glob('libs/*/include'))]
includes.append('-I' + str(ROOT / 'vendor/sources/eden-cpm/vulkanheaders/v1.4.345/include'))
with tempfile.TemporaryDirectory(prefix='encore-deferred-copy-') as temp:
    unit, binary = Path(temp) / 'main.cpp', Path(temp) / 'copy'
    unit.write_text(cpp)
    subprocess.run([compiler, '-std=c++20', '-O1', '-g', '-Wall', '-Wextra', '-Werror',
                    '-DPS5_NATIVE=1', '-fsanitize=address,undefined', '-fno-sanitize-recover=all',
                    *includes, str(unit), '-o', str(binary)], check=True, timeout=90)
    subprocess.run([str(binary)], check=True, timeout=30)
print('DEFERRED_COPY_HOST_ONLY GPU_completion_and_PS5_FPS=unverified')
