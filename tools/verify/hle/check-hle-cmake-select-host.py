#!/usr/bin/env python3
"""Exercise maintained HLE source selection through real CMake configure.

No executable or package is built; this tests the source list in four
combinations of native and blocking-thread options.
"""
from pathlib import Path
import shutil
import subprocess
import tempfile

root = Path(__file__).resolve().parents[3]
module = root / "vendor/encore-active/eden/native-hle-overrides.cmake"
assert module.is_file()
engine_cmake = (root / "headless/CMakeLists.txt").read_text()
assert "eden_finalize_same_path_overrides" not in engine_cmake
assert "encore_select_active_existing_sources" not in module.read_text()
cmake = shutil.which("cmake")
assert cmake, "CMake must be installed on the host CI runner"

pinned = (
    "hle/kernel/k_thread.cpp",
    "loader/nro.cpp",
    "hle/kernel/k_server_session.cpp",
    "hle/service/hle_ipc.cpp",
    "hle/kernel/k_scheduler.cpp",
    "hle/kernel/k_condition_variable.cpp",
    "hle/kernel/k_address_arbiter.cpp",
    "hle/kernel/svc/svc_condition_variable.cpp",
    "hle/kernel/svc/svc_address_arbiter.cpp",
    "hle/kernel/svc/svc_synchronization.cpp",
    "hle/kernel/svc/svc_thread.cpp",
    "hle/kernel/svc/svc_process.cpp",
    "hle/service/nvdrv/core/syncpoint_manager.cpp",
    "hle/service/nvdrv/devices/nvhost_nvdec.cpp",
    "hle/service/nvdrv/devices/nvhost_vic.cpp",
    "hle/service/nvdrv/devices/nvhost_ctrl.cpp",
    "hle/service/friend/friend.cpp",
    "hle/service/friend/friend_interface.cpp",
    "hle/service/btm/btm_system_core.cpp",
    "hle/service/filesystem/fsp/fs_i_file.cpp",
    "hle/service/filesystem/fsp/fs_i_filesystem.cpp",
    "hle/service/filesystem/fsp/fs_i_save_data_info_reader.cpp",
    "hle/service/glue/notif.cpp",
    "hle/service/hid/hid.cpp",
    "hle/service/hid/irs.cpp",
    "hle/service/ldn/system_local_communication_service.cpp",
    "hle/service/ns/content_management_interface.cpp",
    "hle/service/ns/query_service.cpp",
    "hle/service/psc/ovln/receiver_service.cpp",
    "hle/service/psc/ovln/receiver.cpp",
    "hle/service/psc/ovln/sender_service.cpp",
    "hle/service/psc/ovln/sender.cpp",
    "hle/service/psc/psc.cpp",
    "hle/service/ptm/psm.cpp",
    "hle/service/set/system_settings_server.cpp",
    "hle/service/vi/application_display_service.cpp",
    "hle/service/vi/service_creator.cpp",
)

video_pinned = (
    "host1x/codecs/h264.cpp",
)

fixture = r"""
cmake_minimum_required(VERSION 3.20)
project(HleSelection LANGUAGES CXX)
set(PORT_ROOT "@ROOT@")
set(PORT_BUILD_DIR "${CMAKE_BINARY_DIR}/headless")
add_library(core STATIC
@PINNED@
)
add_library(video_core STATIC
@VIDEO_PINNED@
)
include("${PORT_ROOT}/vendor/encore-active/eden/native-hle-overrides.cmake")
get_target_property(selected core SOURCES)
get_target_property(video_selected video_core SOURCES)
# The shared NRO loader must have exactly the maintained source on both graphs.
list(FILTER selected INCLUDE REGEX "(^|/)loader/nro[.]cpp$")
if(NOT "${selected}" STREQUAL "${PORT_ROOT}/vendor/encore-active/eden/src/core/loader/nro.cpp")
    message(FATAL_ERROR "Shared NRO loader owner wrong: ${selected}")
endif()
get_target_property(selected core SOURCES)
# A native-only NVDRV pool replaces the pinned owner when PS5_NATIVE is ON.
set(sync_pinned "hle/service/nvdrv/core/syncpoint_manager.cpp")
set(sync_native "${PORT_ROOT}/vendor/encore-active/eden/src/core/hle/service/nvdrv/core/syncpoint_manager.cpp")
list(FIND selected "${sync_pinned}" sync_pinned_pos)
list(FIND selected "${sync_native}" sync_native_pos)
if(PS5_NATIVE)
    if(NOT sync_pinned_pos EQUAL -1 OR sync_native_pos EQUAL -1)
        message(FATAL_ERROR "H05 native NVDRV owner selector failed")
    endif()
else()
    if(sync_pinned_pos EQUAL -1 OR NOT sync_native_pos EQUAL -1)
        message(FATAL_ERROR "NS1 pinned NVDRV owner selector regressed")
    endif()
endif()

foreach(file IN ITEMS k_thread.cpp k_server_session.cpp k_scheduler.cpp k_condition_variable.cpp
                     k_address_arbiter.cpp svc_condition_variable.cpp
                     svc_address_arbiter.cpp svc_synchronization.cpp svc_thread.cpp svc_process.cpp)
    if(file STREQUAL "k_thread.cpp")
        set(rel "hle/kernel/${file}")
        set(relative "core/hle/kernel/${file}")
        set(native_file ON)
    elseif(file STREQUAL "k_server_session.cpp")
        set(rel "hle/kernel/${file}")
        set(relative "core/hle/kernel/${file}")
        set(native_file ${PS5_NATIVE})
    elseif(file STREQUAL "k_scheduler.cpp")
        set(rel "hle/kernel/${file}")
        set(relative "core/hle/kernel/${file}")
        set(native_file ${EDEN_BLOCKING_GUEST_CONTEXT_LOCKS})
    elseif(file STREQUAL "svc_process.cpp")
        set(rel "hle/kernel/svc/${file}")
        set(relative "core/hle/kernel/svc/${file}")
        set(native_file ON)
    elseif(file STREQUAL "svc_thread.cpp")
        set(rel "hle/kernel/svc/${file}")
        set(relative "core/hle/kernel/svc/${file}")
        # The worker-thread TLS+0x110 alias must have the guarded owner
        # on both runnable graphs, including the Linux TestBench witness.
        # Keep the older blocking-OFF Linux source unchanged.
        if(PS5_NATIVE OR EDEN_BLOCKING_GUEST_CONTEXT_LOCKS)
            set(native_file ON)
        else()
            set(native_file OFF)
        endif()
    elseif(file STREQUAL "k_condition_variable.cpp" OR
           file STREQUAL "svc_condition_variable.cpp")
        if(file STREQUAL "k_condition_variable.cpp")
            set(rel "hle/kernel/${file}")
            set(relative "core/hle/kernel/${file}")
        else()
            set(rel "hle/kernel/svc/${file}")
            set(relative "core/hle/kernel/svc/${file}")
        endif()
        # Shared blocking scheduler must use the same lost-wake-safe CV
        # handoff and bounded timeout conversion on Linux and PS5.
        if(PS5_NATIVE OR EDEN_BLOCKING_GUEST_CONTEXT_LOCKS)
            set(native_file ON)
        else()
            set(native_file OFF)
        endif()
    elseif(file MATCHES "^svc_")
        set(rel "hle/kernel/svc/${file}")
        set(relative "core/hle/kernel/svc/${file}")
        set(native_file ${PS5_NATIVE})
    else()
        set(rel "hle/kernel/${file}")
        set(relative "core/hle/kernel/${file}")
        set(native_file ${PS5_NATIVE})
    endif()
    list(FIND selected "${rel}" pinned_pos)
    list(FIND selected "${PORT_ROOT}/vendor/encore-active/eden/src/${relative}" active_pos)
    if(native_file)
        if(NOT pinned_pos EQUAL -1 OR active_pos EQUAL -1)
            message(FATAL_ERROR "Native source wrong: ${file} pinned=${pinned_pos} active=${active_pos}")
        endif()
    else()
        if(pinned_pos EQUAL -1 OR NOT active_pos EQUAL -1)
            message(FATAL_ERROR "Pinned source wrong: ${file} pinned=${pinned_pos} active=${active_pos}")
        endif()
    endif()
endforeach()

# The native HLE publication owner must be selected together with the kernel reply owner.
set(ipc_pinned "hle/service/hle_ipc.cpp")
set(ipc_active "${PORT_ROOT}/vendor/encore-active/eden/src/core/hle/service/hle_ipc.cpp")
list(FIND selected "${ipc_pinned}" ipc_pinned_pos)
list(FIND selected "${ipc_active}" ipc_active_pos)
if(PS5_NATIVE)
    if(NOT ipc_pinned_pos EQUAL -1 OR ipc_active_pos EQUAL -1)
        message(FATAL_ERROR "Native IPC publication owner wrong")
    endif()
else()
    if(ipc_pinned_pos EQUAL -1 OR NOT ipc_active_pos EQUAL -1)
        message(FATAL_ERROR "Generic IPC publication owner wrong")
    endif()
endif()

# NVDEC/VIC retirement owners are native-only. Keep the synthetic pinned
# core list aligned with the explicit production selectors and verify both
# directions so this fixture cannot fail merely because a reviewed owner was
# added to native-hle-overrides.cmake.
foreach(device_file IN ITEMS nvhost_nvdec.cpp nvhost_vic.cpp nvhost_ctrl.cpp)
    set(device_pinned "hle/service/nvdrv/devices/${device_file}")
    set(device_native "${PORT_ROOT}/vendor/encore-active/eden/src/core/hle/service/nvdrv/devices/${device_file}")
    list(FIND selected "${device_pinned}" device_pinned_pos)
    list(FIND selected "${device_native}" device_native_pos)
    # nvhost_ctrl is shared: it validates unreserved guest event fences
    # before SyncpointManager assertions in BOTH Linux and PS5. The
    # NVDEC/VIC close owners retain their native-only source selection.
    if(PS5_NATIVE OR device_file STREQUAL "nvhost_ctrl.cpp")
        if(NOT device_pinned_pos EQUAL -1 OR device_native_pos EQUAL -1)
            message(FATAL_ERROR "Active NVDRV owner wrong: ${device_file} pinned=${device_pinned_pos} active=${device_native_pos}")
        endif()
    else()
        if(device_pinned_pos EQUAL -1 OR NOT device_native_pos EQUAL -1)
            message(FATAL_ERROR "Pinned NVDEC/VIC owner wrong: ${device_file} pinned=${device_pinned_pos} active=${device_native_pos}")
        endif()
    endif()
endforeach()

# H264 is a video_core native-only safety owner. Exercise the exact logical
# path so a renamed/retired codec source fails instead of being silently skipped.
set(h264_pinned "host1x/codecs/h264.cpp")
set(h264_native "${PORT_ROOT}/vendor/encore-active/eden/src/video_core/host1x/codecs/h264.cpp")
list(FIND video_selected "${h264_pinned}" h264_pinned_pos)
list(FIND video_selected "${h264_native}" h264_native_pos)
if(PS5_NATIVE)
    if(NOT h264_pinned_pos EQUAL -1 OR h264_native_pos EQUAL -1)
        message(FATAL_ERROR "Native H264 owner wrong: pinned=${h264_pinned_pos} active=${h264_native_pos}")
    endif()
else()
    if(h264_pinned_pos EQUAL -1 OR NOT h264_native_pos EQUAL -1)
        message(FATAL_ERROR "Non-native H264 owner wrong: pinned=${h264_pinned_pos} active=${h264_native_pos}")
    endif()
endif()

# The unified Friend/GameChat owner is native-only as well. Exercise both
# complete translation units so native-hle-overrides.cmake cannot silently
# select a source that the fixture omitted from the pinned core list.
foreach(friend_file IN ITEMS friend.cpp friend_interface.cpp)
    set(friend_pinned "hle/service/friend/${friend_file}")
    set(friend_native "${PORT_ROOT}/vendor/encore-active/eden/src/core/hle/service/friend/${friend_file}")
    list(FIND selected "${friend_pinned}" friend_pinned_pos)
    list(FIND selected "${friend_native}" friend_native_pos)
    if(PS5_NATIVE)
        if(NOT friend_pinned_pos EQUAL -1 OR friend_native_pos EQUAL -1)
            message(FATAL_ERROR "Native Friend owner wrong: ${friend_file} pinned=${friend_pinned_pos} active=${friend_native_pos}")
        endif()
    else()
        if(friend_pinned_pos EQUAL -1 OR NOT friend_native_pos EQUAL -1)
            message(FATAL_ERROR "Non-native Friend owner wrong: ${friend_file} pinned=${friend_pinned_pos} active=${friend_native_pos}")
        endif()
    endif()
endforeach()

# These 19 declaration/definition pairs failed the real native compile when
# active headers were paired with upstream translation units (run 46329077745).
# They are explicit native overrides only; non-native keeps the pinned source.
set(proven_native_hle
    "hle/service/btm/btm_system_core.cpp"
    "hle/service/filesystem/fsp/fs_i_file.cpp"
    "hle/service/filesystem/fsp/fs_i_filesystem.cpp"
    "hle/service/filesystem/fsp/fs_i_save_data_info_reader.cpp"
    "hle/service/glue/notif.cpp"
    "hle/service/hid/hid.cpp"
    "hle/service/hid/irs.cpp"
    "hle/service/ldn/system_local_communication_service.cpp"
    "hle/service/ns/content_management_interface.cpp"
    "hle/service/ns/query_service.cpp"
    "hle/service/psc/ovln/receiver_service.cpp"
    "hle/service/psc/ovln/receiver.cpp"
    "hle/service/psc/ovln/sender_service.cpp"
    "hle/service/psc/ovln/sender.cpp"
    "hle/service/psc/psc.cpp"
    "hle/service/ptm/psm.cpp"
    "hle/service/set/system_settings_server.cpp"
    "hle/service/vi/application_display_service.cpp"
    "hle/service/vi/service_creator.cpp"
)
foreach(proven IN LISTS proven_native_hle)
    set(proven_active "${PORT_ROOT}/vendor/encore-active/eden/src/core/${proven}")
    list(FIND selected "${proven}" proven_pinned_pos)
    list(FIND selected "${proven_active}" proven_active_pos)
    if(PS5_NATIVE)
        if(NOT proven_pinned_pos EQUAL -1 OR proven_active_pos EQUAL -1)
            message(FATAL_ERROR "Proven native HLE owner wrong: ${proven} pinned=${proven_pinned_pos} active=${proven_active_pos}")
        endif()
    else()
        if(proven_pinned_pos EQUAL -1 OR NOT proven_active_pos EQUAL -1)
            message(FATAL_ERROR "Non-native proven HLE owner wrong: ${proven} pinned=${proven_pinned_pos} active=${proven_active_pos}")
        endif()
    endif()
endforeach()

# H05 is native-only: exercise the real pinned core source list, including
# its syncpoint manager, before checking the selected maintained override.
list(FIND selected "hle/service/nvdrv/core/syncpoint_manager.cpp" pinned_syncpoint_pos)
list(FIND selected
    "${PORT_ROOT}/vendor/encore-active/eden/src/core/hle/service/nvdrv/core/syncpoint_manager.cpp"
    active_syncpoint_pos)
if(PS5_NATIVE)
    if(NOT pinned_syncpoint_pos EQUAL -1 OR active_syncpoint_pos EQUAL -1)
        message(FATAL_ERROR "Native H05 syncpoint source wrong: pinned=${pinned_syncpoint_pos} active=${active_syncpoint_pos}")
    endif()
else()
    if(pinned_syncpoint_pos EQUAL -1 OR NOT active_syncpoint_pos EQUAL -1)
        message(FATAL_ERROR "Non-native H05 syncpoint source wrong: pinned=${pinned_syncpoint_pos} active=${active_syncpoint_pos}")
    endif()
endif()

get_target_property(include_dirs core INCLUDE_DIRECTORIES)
if(PS5_NATIVE)
    list(FIND include_dirs
       "${PORT_ROOT}/vendor/encore-active/eden/src" sync_pos)
    if(sync_pos EQUAL -1)
        message(FATAL_ERROR "Native synchronization header root missing")
    endif()
endif()
message(STATUS "ENCORE_HLE_CMAKE_SELECTION_PASS native=${PS5_NATIVE} blocking=${EDEN_BLOCKING_GUEST_CONTEXT_LOCKS}")
"""

with tempfile.TemporaryDirectory(prefix="encore-hle-cmake-") as td:
    project = Path(td)
    for file in (*pinned, *video_pinned):
        dest = project / file
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text("int encore_stub() { return 0; }\n")
    members = "\n".join(f"    {relative}" for relative in pinned)
    video_members = "\n".join(f"    {relative}" for relative in video_pinned)
    (project / "CMakeLists.txt").write_text(
        fixture.replace("@ROOT@", root.as_posix())
               .replace("@PINNED@", members)
               .replace("@VIDEO_PINNED@", video_members)
    )
    for native in ("OFF", "ON"):
        for blocking in ("OFF", "ON"):
            out = project / ("build-" + native + "-" + blocking)
            args = [cmake, "-S", str(project), "-B", str(out),
                    "-DPS5_NATIVE=" + native,
                    "-DEDEN_BLOCKING_GUEST_CONTEXT_LOCKS=" + blocking]
            check = subprocess.run(args, capture_output=True, text=True, timeout=45)
            assert check.returncode == 0, (native, blocking, check.stdout, check.stderr)
            assert "ENCORE_HLE_CMAKE_SELECTION_PASS" in check.stdout, check.stdout
            for helper in ("slab_helpers.h", "k_worker_task_manager.h"):
                generated = out / "headless/include/core/hle/kernel" / helper
                source = root / "vendor/encore-active/eden/src/core/hle/kernel" / helper
                assert generated.is_file(), ("missing copied helper", native, blocking, helper)
                assert generated.read_bytes() == source.read_bytes(), (
                    "staged helper differs from maintained source", helper)
            print("ENCORE_HLE_CMAKE_SELECTION_PASS native=" + native + " blocking=" + blocking)
print("ENCORE_HLE_CMAKE_CONFIGURATION_ONLY_NO_NATIVE_BINARY_BUILT")
