#!/usr/bin/env python3
"""Static security scan configuration invariants; no scanner impersonation."""
from pathlib import Path

root = Path(__file__).resolve().parents[1]
workflow = (root/'.github/workflows/codeql-advanced.yml').read_text()
config = (root/'.github/codeql/codeql-config.yml').read_text()
assert "workflow_dispatch:" in workflow and "schedule:" in workflow
assert "workflow_call:" in workflow and "full_scan:" in workflow
assert "cron: '37 4 * * *'" in workflow
assert "github.run_id" in workflow and "'release' || 'standalone'" in workflow
assert "cancel-in-progress: false" in workflow
assert "language: [actions, python, c-cpp]" in workflow
assert "github.event_name == 'push' && inputs.full_scan != true && !startsWith(github.event.head_commit.message || '', '[codeql]')" in workflow
assert "[{\"language\":\"c-cpp\"}]" in workflow
assert 'test "$(git -C vendor rev-parse HEAD)" = "$(git rev-parse HEAD:vendor)"' in workflow
release = (root/'.github/workflows/build-040-zbic.yml').read_text()
assert 'uses: ./.github/workflows/codeql-advanced.yml' in release
assert 'full_scan: true' in release
assert 'needs: [build, release-security]' in release
assert "needs.release-security.result == 'success'" in release
assert "security-events: write" in workflow and "contents: read" in workflow
assert "config-file: ./.github/codeql/codeql-config.yml" in workflow
for required in ("  - .github","  - headless","  - src","  - tools","  - vendor/encore-active"):
    assert required in config.split("paths-ignore:",1)[0],required
assert "  - 'vendor/encore-active/**'" not in config.split("paths-ignore:",1)[-1]
assert workflow.count("'docs/EDEN_OPTIMIZATION_COVERAGE_2026-10-20.json'")==1
assert workflow.count("'docs/EDEN_NATIVE_STARTUP_DIAGNOSTIC_REVIEW_2026-10-21.md'")==1
print("CODEQL_SCHEDULED_ANALYSIS_ISOLATED_AND_ACTIVE_SOURCE_SCANNED")
