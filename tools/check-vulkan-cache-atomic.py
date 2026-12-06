#!/usr/bin/env python3
"""Qualify the two maintained Vulkan cache owners, not a historical generator.

The vendor witness extracts the actual native and portable serializer C++
and the native reader, uses a mocked Vulkan driver with real filesystem
writes, and compiles/runs both at O0/O2 under UBSan. It checks bad headers,
driver results, staging failures, concurrent writers and cache receipts.
No PS5 driver/firmware qualification is implied.
"""
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
witness = ROOT / "vendor/tests/ps5_driver_cache_header_host.py"
assert witness.is_file(), "Missing maintained driver-cache witness"
subprocess.check_call([sys.executable, "-B", str(witness)], cwd=ROOT / "vendor")
print("PASS maintained Vulkan serializers: atomic save, read/write failures, concurrent flush")
print("Real PS5 Vulkan driver and firmware persistence: NOT TESTED")
