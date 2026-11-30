#!/usr/bin/env python3
from pathlib import Path
import re
import sys

root=Path(__file__).resolve().parents[1]
patch=root/'headless/backports/eden-dynarmic-icache-coherence.patch'
text=patch.read_text()
for needle in (
    '#include "core/arm/debug.h"',
    'Core::InvalidateInstructionCacheRange(m_process, cache_line_start, ICACHE_LINE_SIZE);',
    'InvalidateAllToPoUInnerSharable',
    'm_cb->last_code_addr = u64(-1);',
):
    assert needle in text, needle

cache_record = root / '.local/headless-cache'
active=root/'vendor/encore-active/eden'
touched=[
    Path(match.group(1))
    for match in re.finditer(r'^\+\+\+ b/(.+)for needle in (
    '#include "core/arm/debug.h"',
    'Core::InvalidateInstructionCacheRange',
    'InvalidateAllToPoUInnerSharable',
    'm_cb->last_code_addr = u64(-1);',
):
    assert needle in combined, needle
print(f'Dynarmic I-cache coherence active owners: PASS files={len(touched)}')
, text, re.MULTILINE)
]
assert touched, 'I-cache patch has no source owners'
for relative in touched:
    assert (active/relative).is_file(), ('active I-cache owner missing', relative)

# The canonical active tree is always testable.  Native staging adds a second
# byte-for-byte assertion instead of postponing the source check until a full
# build has already paid the dependency preparation cost.
owner_root=active
if cache_record.is_file():
    cache=Path(cache_record.read_text().strip())
    staged=cache/'source'
    for relative in touched:
        source=active/relative
        target=staged/relative
        assert target.is_file(), ('staged I-cache owner missing', relative)
        assert target.read_bytes()==source.read_bytes(), ('staged active owner drift', relative)
    owner_root=staged

combined='\n'.join((owner_root/relative).read_text() for relative in touched)
for needle in (
    '#include "core/arm/debug.h"',
    'Core::InvalidateInstructionCacheRange',
    'InvalidateAllToPoUInnerSharable',
    'm_cb->last_code_addr = u64(-1);',
):
    assert needle in combined, needle
print(f'Dynarmic I-cache coherence active owners: PASS files={len(touched)}')
