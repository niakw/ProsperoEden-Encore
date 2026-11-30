#!/usr/bin/env python3
from pathlib import Path
import sys

root=Path(__file__).resolve().parents[1]
patch=root/'headless/backports/eden-dummy-thread-waits.patch'
text=patch.read_text()
for needle in (
    'RequestDummyThreadWait(m_kernel)',
    'GetState() != ThreadState::Waiting || cur_thread->IsDummyThread()',
    'ClearWaitQueue()',
    'SetWaitResult(wait_result)',
    'SetState(kernel, ThreadState::Runnable)',
):
    assert needle in text, needle

cache_record = root / '.local/headless-cache'
required = '--require-active-source' in sys.argv or '--require-pinned-source' in sys.argv
if not cache_record.is_file():
    if required:
        raise SystemExit('Active Eden fixture unavailable; cannot verify staged owner')
    print('Dummy host-thread wait policy PASS (active source check deferred)')
    raise SystemExit(0)

cache=Path(cache_record.read_text().strip())
staged=cache/'source'
active=root/'vendor/encore-active/eden'
for relative in (
    Path('src/core/hle/kernel/k_light_lock.cpp'),
    Path('src/core/hle/kernel/k_thread.cpp'),
):
    source=active/relative
    target=staged/relative
    assert source.is_file() and target.is_file(), relative
    assert target.read_bytes()==source.read_bytes(), ('staged active owner drift', relative)

light=(staged/'src/core/hle/kernel/k_light_lock.cpp').read_text()
thread=(staged/'src/core/hle/kernel/k_thread.cpp').read_text()

# The historical dummy-thread KLightLock workaround is deliberately quarantined:
# install-active-core-backports.py never installs it into production.  The active
# source may retain the independently reviewed null-wait-queue recovery in
# KThread::EndWait, but it must not request/clear a stack-local dummy wait queue
# from KLightLock.
assert 'cur_thread->RequestDummyThreadWait(m_kernel);' not in light
assert 'cur_thread->ClearWaitQueue();' not in light
for method, end in (
    ('void KThread::EndWait(', 'void KThread::CancelWait('),
    ('void KThread::CancelWait(', 'void KThread::SetState('),
):
    assert thread.count(method) == 1 and thread.count(end) == 1, method
    body = thread.split(method, 1)[1].split(end, 1)[0]
    assert 'if (m_wait_queue == nullptr)' in body
    assert 'ASSERT_MSG(false, "wait_queue is nullptr!");' in body
    assert body.index('return;') < body.index('m_wait_queue->')
assert 'this->SetState(kernel, ThreadState::Runnable);' in thread
print('Dummy host-thread wait quarantine: PASS active_owner=1 null_guard=2 unsafe_k_light_lock=absent')
