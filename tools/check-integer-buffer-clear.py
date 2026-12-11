#!/usr/bin/env python3
"""Check integer buffer-clear source formats, including the original regression."""
from pathlib import Path
import re
import sys

root = Path(__file__).resolve().parents[1]
assert sys.argv[1:] in ([], ['--source-only']), 'usage: check-integer-buffer-clear.py [--source-only]'

def check(source):
    calls = re.findall(r'glClear(?:Named)?Buffer(?:Sub)?Data\s*\([^;]+;', source)
    for call in calls:
        formats = re.findall(r'\bGL_[A-Z0-9_]+\b', call)
        internal = [f for f in formats if re.fullmatch(r'GL_R(?:G(?:B(?:A)?)?)?(?:8|16|32)UI?', f)]
        if internal:
            assert any(f in formats for f in ('GL_RED_INTEGER', 'GL_RG_INTEGER',
                       'GL_RGB_INTEGER', 'GL_RGBA_INTEGER')), call
    return len(calls)

original = (root / 'vendor/sources/eden/src/video_core/renderer_opengl/gl_buffer_cache.cpp').read_text()
fixed = (root / 'vendor/encore-active/eden/src' / 'video_core/renderer_opengl/gl_buffer_cache.cpp').read_text()
# The active OpenGL buffer cache also contains independent 64-bit offset and
# bounds fixes. Compare only the actual ClearBuffer method to its pinned owner:
# no legitimate adjacent runtime changes may be rolled back to appease a test.
def clear_method(source):
    signature = 'void BufferCacheRuntime::ClearBuffer('
    assert source.count(signature) == 1
    begin = source.index(signature)
    end = source.index('\n}\n', begin) + len('\n}')
    return source[begin:end]

old_args = 'static_cast<GLsizeiptr>(size), GL_RED, GL_UNSIGNED_INT, &value);'
new_args = 'static_cast<GLsizeiptr>(size), GL_RED_INTEGER, GL_UNSIGNED_INT, &value);'
original_method = clear_method(original)
fixed_method = clear_method(fixed)
assert original_method.count(old_args) == 1
assert fixed_method == original_method.replace(old_args, new_args, 1)

assert check(fixed) == 1
for bad in (original, fixed.replace('GL_RED_INTEGER', 'GL_RED')):
    try:
        check(bad)
    except AssertionError:
        pass
    else:
        raise AssertionError('Accepted integer clear with non-integer source format')
# The source preflight has no generated native cache. It scans pinned Eden;
# the native build additionally scans its configured source snapshot.
sibling_root = (root / 'vendor/sources/eden/src/video_core')
if sys.argv[1:] == []:
    cache = Path((root / '.local/headless-cache').read_text().strip())
    sibling_root = cache / 'source/src/video_core'
assert sibling_root.is_dir(), sibling_root
for path in sibling_root.rglob('*.cpp'):
    if path.name != 'gl_buffer_cache.cpp':
        check(path.read_text())
print('Integer buffer clear format, source method parity, sibling call sites and rejection controls PASS')
