#!/usr/bin/env python3
"""Exact G14 normal/native Core::System parity and maintained CMake selection."""
from pathlib import Path
import hashlib
import subprocess
import tempfile

def git_blob(text: str) -> str:
    raw = text.encode()
    return hashlib.sha1(b"blob " + str(len(raw)).encode() + b"\0" + raw).hexdigest()

EARLY_1952 = """        Settings::values.use_squashed_iterated_blend = false;

        // Lichii #1952: the cheat VM runs on CoreTiming. Stop it before
        // SyncPause(false), guest suspension, or service/process teardown.
        // Its destructor unschedules the timer event and joins an active run.
        cheat_engine.reset();
"""
OLD_FLAG = """        Settings::values.use_squashed_iterated_blend = false;
"""


# Lichii #1932 (merged upstream a3b4397): the three maintained Core owners
# contain four additional exact, already-qualified teardown/lifetime edits.
# Reconstruct the #1952 predecessors before comparing them to the retired G14
# oracle; neither historic snapshot nor production source is changed here.
loader_after = """            // The kernel was initialized before loader admission. Leaving it
            // alive retains lists into device memory already being destroyed,
            // and can crash during failed-launch teardown or next title.
            // Lichii #1932: the local KProcess must die while its kernel is alive.
            process.reset();
            ShutdownMainProcess();"""
loader_before = """            // The kernel was initialized before loader admission. Leaving it
            // alive retains lists into device memory already being destroyed,
            // and can crash during failed-launch teardown or next title.
            ShutdownMainProcess();"""
shutdown_after = """        debugger.reset();
        {
            // Lichii #1932: these are kernel-owned objects. Destroy them while
            // the kernel still exists; keep queued general-channel bytes for
            // the next kernel/session.
            std::scoped_lock lk{general_channel_mutex};
            general_channel_event.reset();
            general_channel_context.reset();
        }
        kernel.Shutdown();"""
shutdown_before = """        debugger.reset();
        kernel.Shutdown();"""
ensure_after = """            general_channel_context.emplace(system, "GeneralChannel");
            general_channel_event.emplace(*general_channel_context);
            if (!general_channel.empty()) {
                general_channel_event->Signal(kernel);
            }
        }"""
ensure_before = """            general_channel_context.emplace(system, "GeneralChannel");
            general_channel_event.emplace(*general_channel_context);
        }"""
pop_after = """bool System::TryPopGeneralChannel(std::vector<u8>& out_data) {
    std::scoped_lock lk{impl->general_channel_mutex};
    if (impl->general_channel.empty()) {
        return false;
    }
    // A queue can survive a kernel restart while its old Event cannot.
    impl->EnsureGeneralChannelInitialized(*this);
    out_data = std::move(impl->general_channel.back());"""
pop_before = """bool System::TryPopGeneralChannel(std::vector<u8>& out_data) {
    std::scoped_lock lk{impl->general_channel_mutex};
    if (!impl->general_channel_event || impl->general_channel.empty()) {
        return false;
    }
    out_data = std::move(impl->general_channel.back());"""

def reverse_1932(text: str) -> str:
    for after, before, label in (
        (loader_after, loader_before, "failed-loader"),
        (shutdown_after, shutdown_before, "teardown"),
        (ensure_after, ensure_before, "recreate"),
        (pop_after, pop_before, "pop"),
    ):
        assert text.count(after) == 1, ("#1932 source drift", label)
        text = text.replace(after, before, 1)
    return text


GPU_TEARDOWN_AFTER = """        // GPU::Impl owns the Vulkan worker, scheduler, channel states and
        // renderer; native NVDRV address spaces own the GMMU/NvMap backing
        // those channel states reference. Once guest CPU cores are suspended,
        // join and destroy the GPU BEFORE CloseServices can release the
        // channel's address space. The old order could let the GPU worker or
        // renderer touch already-unpinned guest memory during exit/relaunch.
        // Keep Host1x and the NVDRV containers alive throughout GPU teardown.
        gpu_core.reset();
        ::Eden::ReportStep("shutdown", "Completed gpu_core.reset()");
        kernel.CloseServices();"""
GPU_TEARDOWN_BEFORE = """        kernel.CloseServices();"""
GPU_TEARDOWN_LATE_AFTER = """        app_loader.reset();
        audio_core.reset();
        host1x_core.reset();"""
GPU_TEARDOWN_LATE_BEFORE = """        app_loader.reset();
        audio_core.reset();
        gpu_core.reset();
        ::Eden::ReportStep("shutdown", "Completed gpu_core.reset()");
        host1x_core.reset();"""


# FC27 PS5 shutdown: NVDRV retains KProcess references. Release AS/service
# owners before ShutdownCores so the kernel's scheduler is still valid.
# Strip exactly this qualified runtime delta before replaying old source SHAs.
NVDRV_EXIT_LIFETIME_NEW = "        kernel.CloseServices();\n        ::Eden::ReportStep(\"shutdown\", \"Completed kernel.CloseServices()\");\n        // NVDRV's nvhost_as_gpu destructor can unpin NVMap pages and release\n        // its retained KProcess reference. Release those service owners while\n        // the process and scheduler are still alive; ShutdownCores terminates\n        // the guest processes and must come AFTER this cleanup. The GPU worker\n        // was joined above, so no GPU task can reuse the retired mappings.\n        services.reset();\n        ::Eden::ReportStep(\"shutdown\", \"Completed services.reset()\");\n        service_manager.reset();\n        kernel.ShutdownCores();\n        ::Eden::ReportStep(\"shutdown\", \"Completed kernel.ShutdownCores()\");"
NVDRV_EXIT_LIFETIME_PREVIOUS = "        kernel.CloseServices();\n        ::Eden::ReportStep(\"shutdown\", \"Completed kernel.CloseServices()\");\n        kernel.ShutdownCores();\n        ::Eden::ReportStep(\"shutdown\", \"Completed kernel.ShutdownCores()\");\n        services.reset();\n        ::Eden::ReportStep(\"shutdown\", \"Completed services.reset()\");\n        service_manager.reset();"

def reverse_nvdrv_exit_lifetime(text: str) -> str:
    assert text.count(NVDRV_EXIT_LIFETIME_NEW) == 1
    shutdown = text.split("    void ShutdownMainProcess() {", 1)[1].split(
        "\n    bool IsShuttingDown()", 1)[0]
    order = ("gpu_core.reset();", "kernel.CloseServices();", "services.reset();",
             "service_manager.reset();", "kernel.ShutdownCores();")
    positions = [shutdown.index(needle) for needle in order]
    assert positions == sorted(positions), ("NVDRV/KProcess exit order", positions)
    return text.replace(NVDRV_EXIT_LIFETIME_NEW, NVDRV_EXIT_LIFETIME_PREVIOUS, 1)


def reverse_gpu_teardown(text: str) -> str:
    assert text.count(GPU_TEARDOWN_AFTER) == 1
    assert text.count(GPU_TEARDOWN_LATE_AFTER) == 1
    text = text.replace(GPU_TEARDOWN_AFTER, GPU_TEARDOWN_BEFORE, 1)
    return text.replace(GPU_TEARDOWN_LATE_AFTER, GPU_TEARDOWN_LATE_BEFORE, 1)


def reverse_1952(text: str, native: bool) -> str:
    assert text.count(EARLY_1952) == 1
    text = text.replace(EARLY_1952, OLD_FLAG, 1)
    if native:
        anchor = (
            '        ::Eden::ReportStep("shutdown", '
            '"Completed kernel.SuspendEmulation(true)");\n'
            "        kernel.CloseServices();"
        )
        assert text.count(anchor) == 1
        text = text.replace(
            anchor,
            '        ::Eden::ReportStep("shutdown", '
            '"Completed kernel.SuspendEmulation(true)");\n'
            "        cheat_engine.reset();\n"
            "        kernel.CloseServices();", 1)
    else:
        anchor = "        kernel.SuspendEmulation(true);\n        kernel.CloseServices();"
        assert text.count(anchor) == 1
        text = text.replace(
            anchor,
            "        kernel.SuspendEmulation(true);\n"
            "        cheat_engine.reset();\n"
            "        kernel.CloseServices();", 1)
    late = "        fs_controller.Reset();\n        core_timing.ClearPendingEvents();"
    assert text.count(late) == 1
    return text.replace(
        late,
        "        fs_controller.Reset();\n"
        "        cheat_engine.reset();\n"
        "        core_timing.ClearPendingEvents();", 1)

# Linux headless compiles core_standard.cpp; PS5 dual NS1/NS2 compiles core.cpp.
# Undo the *exact* reviewed P0 port only on the audit copy before comparing
# the predecessor to the unchanged G14/#1932/#1952 source oracle.
def reverse_portable_teardown(current: str) -> str:
    # Preserve the exact predecessor oracle after checking the new live
    # ordering against the active native VI/NVDRV lifetime contract.
    old = """        // Keep SM's NVDRV factories (and their Module/Container) alive while
        // the GPU still holds address-space leases. Stop service producers
        // first, but release GPU channels before the NVMap owner or KProcess.
        if (service_manager) service_manager->Close();
        kernel.CloseServices();
        services.reset();
        gpu_core.reset();
        if (service_manager) service_manager->ReleaseRegisteredHandlersForShutdown();
        kernel.ShutdownCores();"""
    new = """        // Match the native Core::System lifetime contract: VI's final
        // Container destructor may release acquired buffers only after GPU
        // retirement. The stop token above already quiesces composition.
        // Keep NVDRV/Host1x alive while the GPU drains its channel leases.
        gpu_core.reset();
        if (service_manager) service_manager->Close();
        kernel.CloseServices();
        applet_manager.DropPendingProcess();
        if (service_manager) service_manager->ReleaseRegisteredHandlersForShutdown();
        services.reset();
        kernel.ShutdownCores();"""
    assert current.count(new) == 1, "portable teardown contract drift"
    shutdown = current.split("    void ShutdownMainProcess() {", 1)[1].split(
        "\n    bool IsShuttingDown()", 1)[0]
    order = ("stop_event.request_stop();", "kernel.SuspendEmulation(true);",
             "gpu_core.reset();", "service_manager->Close();", "kernel.CloseServices();",
             "applet_manager.DropPendingProcess();",
             "service_manager->ReleaseRegisteredHandlersForShutdown();",
             "services.reset();", "kernel.ShutdownCores();", "host1x_core.reset();")
    positions = [shutdown.index(marker) for marker in order]
    assert positions == sorted(positions), "portable VI/GPU/SM lifetime order"
    return current.replace(new, old, 1)


def reverse_ns2_host_prekernel_port(current: str, ps5_owner: str) -> str:
    assert git_blob(current) == "2a2ed2d3dc674130e12f363da07d9656b322d12f", (
        "unreviewed active Linux Core::System source drift"
    )

    def undo(successor: str, predecessor: str, label: str) -> None:
        nonlocal current
        assert current.count(successor) == 1, ("NS2 host prekernel port drift", label)
        current = current.replace(successor, predecessor, 1)

    extra_includes = """#include <cstdio>
#include <functional>
#include "core/file_sys/card_image.h"
#include "core/file_sys/content_archive.h"
#include "core/file_sys/submission_package.h"
#include "core/file_sys/xts_archive.h"
#include "core/file_sys/program_metadata.h"
#include "core/loader/nca.h"
#include "core/loader/nro.h"
#include "core/loader/nx.h"
#include "core/loader/ns2_svc_trace.h"
#include "nup_v1_native_vfs.h"
#include "nup_v1_native_content.h"
"""
    undo(extra_includes, "", "reviewed includes")

    helper_begin = ps5_owner.index("[[nodiscard]] bool IsSwitch2LaunchProgram(")
    helper_end = ps5_owner.index("\n} // namespace", helper_begin)
    helper = ps5_owner[helper_begin:helper_end]
    assert len(helper) > 7000
    undo("\nnamespace {\n" + helper + "\n} // namespace\n\nstruct System::Impl {\n",
         "\nstruct System::Impl {\n", "full NPDM/XCI/NSP/NUP/NX classifier")

    load_signature = (
        "    SystemResultStatus Load(System& system, Frontend::EmuWindow& emu_window, "
        "const std::string& filepath, Service::AM::FrontendAppletParameters& params) {"
    )
    assert ps5_owner.count(load_signature) == 1
    load_begin = ps5_owner.index(load_signature)
    init = "        InitializeKernel(system);"
    load_end = ps5_owner.index(init, load_begin) + len(init)
    prologue = ps5_owner[load_begin:load_end]
    assert len(prologue) > 3000
    undo(prologue, load_signature + "\n" + init,
         "full pre-kernel generation/memory admission")

    restore_begin = ps5_owner.index("    void RestoreNs2MemoryLayout() {")
    restore_end = ps5_owner.index("    void ShutdownMainProcess() {", restore_begin)
    assert 400 < restore_end - restore_begin < 1200
    undo(ps5_owner[restore_begin:restore_end], "", "NS1 layout restoration method")
    undo("        kernel.Shutdown();\n"
         "        Eden::NS2::SvcTrace::ResetForTitle();\n"
         "        RestoreNs2MemoryLayout();\n"
         "        stop_event = {};",
         "        kernel.Shutdown();\n"
         "        stop_event = {};",
         "kernel teardown and restore")
    undo("    Settings::MemoryLayout ns2_previous_layout{Settings::MemoryLayout::Memory_4Gb};\n"
         "    bool ns2_previous_layout_global{true};\n"
         "    bool ns2_memory_layout_override{};\n",
         "", "previous layout state")

    assert git_blob(current) == "66044906df9d92e6152031478a2d8b4e52c23203", (
        "NS2 port did not reconstruct prior exact maintained Core::System"
    )
    return current


root = Path(__file__).resolve().parents[1]
base = root / "vendor/sources/eden/src/core/core.cpp"
active = root / "vendor/encore-active/eden/src/core"
oracle = root / "tools/fixtures/retired-g14-core.cmake"
cmake = (root / "headless/CMakeLists.txt").read_text()
assert base.is_file() and oracle.is_file()
assert 'file(READ "${PROJECT_SOURCE_DIR}/src/core/core.cpp" system_source)' not in cmake
assert 'write_derived("${PORT_BUILD_DIR}/core.cpp"' not in cmake
assert cmake.count('configure_file("${EDEN_MAINTAINED_CORE_SYSTEM}" "${PORT_BUILD_DIR}/core.cpp" COPYONLY)') == 1
assert 'target_include_directories(core PRIVATE "${EDEN_PORT_DIR}")' in cmake
assert 'set(EDEN_MAINTAINED_CORE_SYSTEM "${EDEN_MAINTAINED_CORE_SYSTEM_ROOT}/core_standard.cpp")' in cmake
assert 'set(EDEN_MAINTAINED_CORE_SYSTEM "${EDEN_MAINTAINED_CORE_SYSTEM_ROOT}/core_native.cpp")' in cmake
for native in (False, True):
    with tempfile.TemporaryDirectory(prefix="encore-core-g14-") as tmp:
        subprocess.run([
            "cmake", f"-DPS5_NATIVE={'ON' if native else 'OFF'}",
            f"-DPROJECT_SOURCE_DIR={root / 'vendor/sources/eden'}",
            f"-DPORT_BUILD_DIR={tmp}",
            f"-DEDEN_PORT_DIR={root / 'headless'}",
            "-P", str(oracle),
        ], check=True, capture_output=True, text=True)
        generated = (Path(tmp) / "core.cpp").read_text()
        if native:
            generated = generated.replace(
                '#include "' + (root / "headless/diagnostics.h").as_posix() + '"',
                '#include "diagnostics.h"')
        filename = "core_native.cpp" if native else "core_standard.cpp"
        actual = (active / filename).read_text()
        expected_current = {
            False: "5fbd4b90de30d20bff7a9fe07be85e4fc187fa93",
            True: "ba5b2cf06c5885bafc2e16c424bc146e24455b00",
        }[native]
        current_1932 = {
            False: "024e35e6e4274c0c8fc8fcb4450176c8c97bd984",
            True: "9a62448fa07ce437da719b8a08e6a241541cbb29",
        }[native]
        historical = actual
        if not native:
            historical = reverse_ns2_host_prekernel_port(
                reverse_portable_teardown(actual), (active / "core.cpp").read_text())
            assert git_blob(historical) == "66044906df9d92e6152031478a2d8b4e52c23203"
            old_order = "        kernel.SuspendEmulation(true);\n        kernel.CloseServices();\n        kernel.ShutdownCores();\n        services.reset();\n        service_manager.reset();\n        fs_controller.Reset();\n        core_timing.ClearPendingEvents();\n        app_loader.reset();\n        audio_core.reset();\n        gpu_core.reset();"
            new_order = "        kernel.SuspendEmulation(true);\n        // Keep SM's NVDRV factories (and their Module/Container) alive while\n        // the GPU still holds address-space leases. Stop service producers\n        // first, but release GPU channels before the NVMap owner or KProcess.\n        if (service_manager) service_manager->Close();\n        kernel.CloseServices();\n        services.reset();\n        gpu_core.reset();\n        if (service_manager) service_manager->ReleaseRegisteredHandlersForShutdown();\n        kernel.ShutdownCores();\n        service_manager.reset();\n        fs_controller.Reset();\n        core_timing.ClearPendingEvents();\n        app_loader.reset();\n        audio_core.reset();"
            assert historical.count(new_order) == 1
            shutdown_order = ("kernel.SuspendEmulation(true);", "service_manager->Close();",
                              "kernel.CloseServices();", "services.reset();", "gpu_core.reset();",
                              "service_manager->ReleaseRegisteredHandlersForShutdown();",
                              "kernel.ShutdownCores();", "service_manager.reset();")
            shutdown = historical.split("    void ShutdownMainProcess() {", 1)[1].split(
                "\n    bool IsShuttingDown()", 1)[0]
            positions = [shutdown.index(marker) for marker in shutdown_order]
            assert positions == sorted(positions), "portable GPU/NVDRV lifetime order"
            historical = historical.replace(new_order, old_order, 1)
        assert git_blob(historical) == current_1932, ("reviewed #1932 source drift", filename)
        before_1932 = reverse_1932(historical)
        assert git_blob(before_1932) == expected_current, ("reviewed #1932 reverse drift", filename)
        predecessor = reverse_1952(before_1932, native)
        assert generated == predecessor, ("G14 byte parity after #1952 reverse", filename)
        shutdown = actual.split("    void ShutdownMainProcess() {", 1)[1].split(
            "\n    bool IsShuttingDown()", 1)[0]
        assert shutdown.count("cheat_engine.reset();") == 1
        assert shutdown.index("cheat_engine.reset();") < shutdown.index(
            "core_timing.SyncPause(false);")
        assert actual.count("process.reset();\n            ShutdownMainProcess()") == 3
        assert 'GameSettings::LoadOverrides(params.program_id,' in actual
        assert ("::Eden::ReportStep" in actual) == native

# The release PS5 graph replaces core_native with the NS2-capable derivative.
# The current successor has accumulated reviewed NUP/process tracing and the
# FC27 shutdown lifetime fixes after the original GPU-teardown snapshot. Seal
# the exact shipping blob here (also independently sealed by active-source,
# R457 sparse and final FC27/P0 provenance gates) and verify the live lifetime
# order directly rather than replaying an incomplete historical reverse chain.
ns2 = (root / "vendor/encore-active/eden/src/core/core.cpp").read_text()
# 20d278d9: release SM GPU factories before Services while kernel lives.
# NRO target declaration and extracted NSP/NAX pre-kernel selection;
# the complete shutdown and following source are byte-identical to the prior owner.
ns2_pre_effective_exefs = ns2
for previous, current in (
        ("                                          return patch_manager.PatchExeFS(std::move(exefs), false);\n                                      });", "                                          return patch_manager.PatchExeFS(std::move(exefs), false);\n                                      }, content_provider.get());"),
        ("        const auto exefs = program->GetExeFS();", "        const auto exefs = content_provider\n            ? Loader::AppLoader_NCA::ResolveProgramExeFS(*program, *content_provider)\n            : program->GetExeFS();"),
        ("                                              patch_exefs = {}) {", "                                              patch_exefs = {},\n                                          const FileSys::ContentProvider* content_provider = nullptr) {"),
        ("#include \"core/loader/loader.h\"\n", "#include \"core/loader/loader.h\"\n#include \"core/loader/nca.h\"\n"),
):
    assert ns2_pre_effective_exefs.count(current) == 1, "NCA ExeFS resolver drift"
    ns2_pre_effective_exefs = ns2_pre_effective_exefs.replace(current, previous, 1)
for previous, current in (
        ("                                      params.program_id, params.program_index);\n        if (is_ns2_program) {", "                                      params.program_id, params.program_index,\n                                      [&](u64 title_id, FileSys::VirtualDir exefs) {\n                                          if (!content_provider) return exefs;\n                                          const FileSys::PatchManager patch_manager(\n                                              title_id, fs_controller, *content_provider);\n                                          return patch_manager.PatchExeFS(std::move(exefs), false);\n                                      });\n        if (is_ns2_program) {"),
        ("        return check_npdm(exefs ? exefs->GetFile(\"main.npdm\") : nullptr);\n    };", "        return check_npdm(exefs ? exefs->GetFile(\"main.npdm\") : nullptr, exefs);\n    };"),
        ("        const bool switch2 = metadata.IsSwitch2();", "        bool switch2 = metadata.IsSwitch2();\n        // Only NCA-backed launches use PatchExeFS in their actual loader.\n        // Classify their effective metadata before selecting guest memory.\n        if (status == Loader::ResultStatus::Success && exefs && patch_exefs) {\n            const auto effective = patch_exefs(metadata.GetTitleID(), exefs);\n            const auto effective_npdm = effective ? effective->GetFile(\"main.npdm\") : nullptr;\n            if (effective_npdm && effective_npdm != npdm) {\n                status = metadata.Reload(effective_npdm);\n                switch2 = status == Loader::ResultStatus::Success\n                    ? metadata.IsSwitch2() : switch2 || metadata.IsSwitch2();\n            }\n        }"),
        ("        const auto status = metadata.Load(npdm);", "        auto status = metadata.Load(npdm);"),
        ("    const auto check_npdm = [](const FileSys::VirtualFile& npdm) {", "    const auto check_npdm = [&](const FileSys::VirtualFile& npdm,\n                                const FileSys::VirtualDir& exefs = {}) {"),
        ("                                          u64 program_id, std::size_t program_index) {\n    if (!file) {", "                                          u64 program_id, std::size_t program_index,\n                                          const std::function<FileSys::VirtualDir(u64, FileSys::VirtualDir)>&\n                                              patch_exefs = {}) {\n    if (!file) {"),
        ("#include <cstdio>\n", "#include <cstdio>\n#include <functional>\n"),
):
    assert ns2_pre_effective_exefs.count(current) == 1, "effective ExeFS delta drift"
    ns2_pre_effective_exefs = ns2_pre_effective_exefs.replace(current, previous, 1)
# Lichii #3039: shutdown stop token, stalled-wait release and Host1x StopDevices.
# Reverse these reviewed deltas before replaying the prior NS2 Core source seal.
for previous, current in (
    ("        std::unique_lock<std::mutex> lk(suspend_guard);\n        kernel.SuspendEmulation(true);\n", "        std::unique_lock<std::mutex> lk(suspend_guard);\n        // Under the lock, as the un-stall decides: once shutdown has requested its stop, a stall\n        // neither suspends nor pauses. Shutdown has suspended the guest and resumed core timing\n        // already, or will once it gets the lock, and a pause made after that would never be\n        // undone (core timing would stay paused through the teardown).\n        if (stop_event.stop_requested()) {\n            return lk;\n        }\n        kernel.SuspendEmulation(true);\n"),
    ("    void UnstallApplication() {\n        if (!IsPaused()) {\n", "    void UnstallApplication() {\n        // Under suspend_guard (the stall's lock, still held). Once shutdown has requested its\n        // stop, the guest stays suspended: shutdown suspends it itself and must find it so.\n        // IsShuttingDown would be too early: Qt sets it seconds before the teardown starts.\n        if (Core::ResumesAfterStall(IsPaused(), stop_event.stop_requested())) {\n"),
    ("        stop_event.request_stop();\n        core_timing.SyncPause(false);\n", "        stop_event.request_stop();\n        // An escalated nvdrv wait (IocCtrlEventWait) holds suspend_guard while it waits with the\n        // guest stalled, and the stop just requested ends it. Taking the lock waits until its\n        // UnstallApplication has run: that one saw the stop and left the guest suspended, or\n        // resumed it before the stop, and SuspendEmulation below suspends it again. A stall\n        // starting from now on sees the stop and does not wait. So no un-stall resumes the guest\n        // after this point.\n        {\n            std::scoped_lock lk{suspend_guard};\n        }\n        core_timing.SyncPause(false);\n"),
    ("        ::Eden::ReportStep(\"shutdown\", \"Completed kernel.SuspendEmulation(true)\");\n        // GPU::Impl owns the Vulkan worker, scheduler, channel states and\n", "        ::Eden::ReportStep(\"shutdown\", \"Completed kernel.SuspendEmulation(true)\");\n        // Host1x's devices run the lists nvdrv gave them on threads of their own, using what the\n        // services own (their sessions' memory mappings, which closing a session unmaps, and their\n        // syncpoint actions) and Host1x's memory managers, bound to the GPU's rasterizer. Stop\n        // them before CloseServices destroys the per-session nvdrv handlers (nvdrv:a's), and\n        // before the services and the GPU go away. The guest no longer runs; a request a service\n        // thread is still serving finds the devices stopped (StartDevice starts nothing now).\n        if (host1x_core) {\n            host1x_core->StopDevices();\n        }\n        // GPU::Impl owns the Vulkan worker, scheduler, channel states and\n"),
    ("void System::UnstallApplication() {\n    impl->UnstallApplication();\n}\n\nvoid System::NotifyNVDECChannelOpen(u64 process_id) {\n", "void System::UnstallApplication() {\n    impl->UnstallApplication();\n}\n\nstd::stop_token System::StopToken() const {\n    return impl->stop_event.get_token();\n}\n\nvoid System::NotifyNVDECChannelOpen(u64 process_id) {\n"),
):
    assert ns2_pre_effective_exefs.count(current) == 1, "#3039 Core source delta drift"
    ns2_pre_effective_exefs = ns2_pre_effective_exefs.replace(current, previous, 1)
assert git_blob(ns2_pre_effective_exefs) == "602f7740940bb38e44020691e753be1b9dbd814b", (
    "reviewed current NS2 Core source drift")
assert "if (stop_event.stop_requested()) {" in ns2
assert "Core::ResumesAfterStall(IsPaused(), stop_event.stop_requested())" in ns2
assert "std::stop_token System::StopToken() const" in ns2
ns2_shutdown = ns2.split("    void ShutdownMainProcess() {", 1)[1].split(
    "\n    bool IsShuttingDown()", 1)[0]
assert ns2_shutdown.count("cheat_engine.reset();") == 1
assert ns2_shutdown.index("cheat_engine.reset();") < ns2_shutdown.index(
    "core_timing.SyncPause(false);")
assert ns2_shutdown.count("host1x_core->StopDevices();") == 1
assert ns2_shutdown.index("stop_event.request_stop();") < ns2_shutdown.index(
    "host1x_core->StopDevices();")
shutdown_order = (
    "host1x_core->StopDevices();",
    "gpu_core.reset();",
    "service_manager->Close();",
    "kernel.CloseServices();",
    "service_manager->ReleaseRegisteredHandlersForShutdown();",
    "services.reset();",
    "kernel.ShutdownCores();",
    "service_manager.reset();",
    "fs_controller.Reset();",
    "kernel.Shutdown();",
)
shutdown_positions = [ns2_shutdown.index(needle) for needle in shutdown_order]
assert shutdown_positions == sorted(shutdown_positions), (
    "current NS2 GPU/NVDRV/SM/kernel teardown order drift", shutdown_positions)
# Native dual-NPDM uses this maintained NS2 Core owner intentionally.
# Verify the exact conditional selection, not the pre-NS2 G14 exclusion.
ns2_selected_core = """if(PS5_NATIVE AND EDEN_REVIEWED_DUAL_NPDM)
    set(EDEN_MAINTAINED_CORE_SYSTEM
        "${PORT_ROOT}/vendor/encore-active/eden/src/core/core.cpp")
endif()"""
assert cmake.count(ns2_selected_core) == 1, "NS2 Core owner or admission guard changed"
assert "ns2-runtime/process/core/core.cpp" not in cmake, (
    "retired NS2 process root reintroduced")
print("ENCORE_MAINTAINED_CORE_SYSTEM_PARITY_PASS G14=retired variants=2"
      " lichii1952=3 lichii1932=3 exact_reverse=3 ns2_release=1")
