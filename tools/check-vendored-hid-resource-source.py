#!/usr/bin/env python3
"""Require exact equivalence of the maintained HID resource source to its pinned base."""
from pathlib import Path
root=Path(__file__).resolve().parents[1]
original=(root/"vendor/sources/eden/src/hid_core/resource_manager.cpp").read_text()
maintained=(root/"vendor/encore-active/eden/src/hid_core/resource_manager.cpp").read_text()
old="input_event->Finalize(system.Kernel());"
new="service_context.CloseEvent(input_event);"
assert original.count(old)==1
# Keep exact pinned parity except for the audited event lifetime and HID period.
old_period="// Correct npad_update_ns is 4ms this is overclocked to lower input lag\nconstexpr auto npad_update_ns = std::chrono::nanoseconds{1 * 1000 * 1000};    // (1ms, 1000Hz)"
new_period="// Use the baseline 4 ms HID period rather than 1 ms overclocking.\n// Fewer input polling wakeups limit pressure on the guest event scheduler.\nconstexpr auto npad_update_ns = std::chrono::nanoseconds{4 * 1000 * 1000}; // 250 Hz"
assert original.count(old_period)==1
expected=original.replace(old,new).replace(old_period,new_period)
# The selected Eden six-axis resource APIs expose neither StopSampling on
# ConsoleSixAxis nor FinalizeTransferMemory on SevenSixAxis. The canonical
# active service graph therefore must not carry dormant calls to APIs that
# do not exist in the compiled headers.
console_header=(root/"vendor/sources/eden/src/hid_core/resources/six_axis/console_six_axis.h").read_text()
seven_header=(root/"vendor/sources/eden/src/hid_core/resources/six_axis/seven_six_axis.h").read_text()
assert "StopSampling(" not in console_header
assert "FinalizeTransferMemory(" not in seven_header
assert maintained==expected
assert maintained.count(new)==1
assert "console_six_axis->StopSampling(aruid);" not in maintained
assert "seven_six_axis->FinalizeTransferMemory(aruid);" not in maintained
cmake=(root/"headless/CMakeLists.txt").read_text()
assert "set(EDEN_HID_RESOURCE " in cmake
assert 'list(FIND hid_sources resource_manager.cpp hid_resource_original)' in cmake
assert 'list(APPEND hid_sources "__DOLLAR__{EDEN_HID_RESOURCE}")'.replace("__DOLLAR__","$") in cmake
assert 'write_derived("__DOLLAR__{PORT_BUILD_DIR}/resource_manager.cpp"'.replace("__DOLLAR__","$") not in cmake
print("VENDORED_HID_RESOURCE_EQUIVALENT source=maintained")
