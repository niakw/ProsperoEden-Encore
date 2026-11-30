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
required = '--require-active-source' in sys.argv or '--require-pinned-source' in sys.argv
if not cache_record.is_file():
    if required:
        raise SystemExit('Active Eden fixture unavailable; cannot verify staged owner')
    print('Active I-cache policy PASS (staged active source check deferred)')
    raise SystemExit(0)

cache=Path(cache_record.read_text().strip())
staged=cache/'source'
active=root/'vendor/encore-active/eden'
touched=[
    Path(match.group(1))
    for match in re.finditer(r'^\+\+\+ b/(.+)$', text, re.MULTILINE)
]
assert touched, 'I-cache patch has no source owners'
for relative in touched:
    source=active/relative
    target=staged/relative
    assert source.is_file() and target.is_file(), relative
    assert target.read_bytes()==source.read_bytes(), ('staged active owner drift', relative)

combined='\n'.join((staged/relative).read_text() for relative in touched)
for needle in (
    '#include "core/arm/debug.h"',
    'Core::InvalidateInstructionCacheRange',
    'InvalidateAllToPoUInnerSharable',
    'm_cb->last_code_addr = u64(-1);',
):
    assert needle in combined, needle
print(f'Dynarmic I-cache coherence active owners: PASS files={len(touched)}')
