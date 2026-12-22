#!/usr/bin/env python3
"""Install maintained CPU I-cache and host service-wait sources unconditionally.

Production copies complete checked-in sources from vendor/encore-active.
The two historical patches are replayed only into a temporary comparison
tree to prove byte-for-byte parity. Any difference fails closed.
The quarantined dummy-thread workaround remains excluded (unsafe wait queue).
"""
from __future__ import annotations

import argparse
import hashlib
from pathlib import Path
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
ORIGINAL = ROOT / "vendor/sources/eden"
ACTIVE = ROOT / "vendor/encore-active/eden"
PATCHES = (
    ROOT / "headless/backports/eden-dynarmic-icache-coherence.patch",
    ROOT / "headless/backports/eden-sm-host-wait.patch",
)
PIN = "5f142c7926d0c7fcbbd0ce30794d72f638a43b2a"


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def git_blob_sha1(data: bytes) -> str:
    return hashlib.sha1(b"blob " + str(len(data)).encode() + b"\0" + data).hexdigest()


def affected() -> list[str]:
    names = set()
    for patch in PATCHES:
        data = patch.read_text(encoding="utf-8")
        for line in data.splitlines():
            if line.startswith("+++ b/"):
                rel = line[6:]
                if not rel.startswith("src/") or ".." in Path(rel).parts:
                    raise RuntimeError(f"Invalid target in {patch}: {rel}")
                names.add(rel)
    expected = {
        "src/core/arm/dynarmic/arm_dynarmic_32.cpp",
        "src/core/arm/dynarmic/arm_dynarmic_64.cpp",
        "src/core/hle/service/sm/sm.h",
    }
    if names != expected:
        raise RuntimeError(
            f"Unexpected historical core patch sources: got={sorted(names)} expected={sorted(expected)}"
        )
    return sorted(names)


def derive() -> dict[str, tuple[bytes, bytes]]:
    files = affected()
    with tempfile.TemporaryDirectory(prefix="encore-active-core-") as temp:
        stage = Path(temp)
        for relative in files:
            source = ORIGINAL / relative
            target = stage / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, target)
        for patch in PATCHES:
            result = subprocess.run(
                ["patch", "--batch", "--fuzz=0", "-p1", "-d", str(stage)],
                input=patch.read_bytes(), capture_output=True, timeout=20,
            )
            if result.returncode:
                raise RuntimeError(
                    f"{patch.name}: pinned source does not accept patch: "
                    f"{result.stderr.decode(errors='replace')[-1200:]} "
                    f"{result.stdout.decode(errors='replace')[-1200:]}"
                )
        result = {}
        for relative in files:
            old = (ORIGINAL / relative).read_bytes()
            new = (stage / relative).read_bytes()
            if old == new:
                raise RuntimeError(f"Unapplied active patch: {relative}")
            result[relative] = (old, new)
        return result


# CI 41258590941 identified one previous local A64 overlay in the disposable
# owned source cache. Recover only that exact SHA-256, never arbitrary bytes.
KNOWN_STALE_A64_SHA256 = "08ae577aa069b589faaa8cc6659baa66c80661d78abc15381907d63b343c17b0"
A32_OWNER = "src/core/arm/dynarmic/arm_dynarmic_32.cpp"
A64_OWNER = "src/core/arm/dynarmic/arm_dynarmic_64.cpp"
# Canonical CPU6/JIT successors merged on 2026-11-27. These are complete
# reviewed Git blobs, not loose marker allowlists. The historical I-cache
# patch remains replayed independently by derive().
A32_ICACHE_PREDECESSOR_GIT_BLOB = "8e3a224f19ecf1723c1036241787cb76761b117b"
A32_CPU6_GIT_BLOB = "16d5c80ad9dfcdaad32ceb4b4925af80a76c6b29"
A64_CPU6_GIT_BLOB = "90ef34cf1ce04ea2a199622beb4ac0a8c89cb128"
A64_STACK_GUARD_GIT_BLOB = "260ef359b23943087eaa8e2f3b2b39f9fadd572e"
A64_COMPILE_STALL_GATE_GIT_BLOB = "410f5a9bcdb6bcb87ebcc09949d5f4575c4e0938"
SM_SOURCE_OWNER = "src/core/hle/service/sm/sm.cpp"
SM_MAINTAINED_SOURCE = ACTIVE / SM_SOURCE_OWNER
# c75c5437 is the exact canonical predecessor with HOS23 session capacity
# but before the shutdown/wait owner was restored. 7dcef506 is the current
# maintained successor selected by CMake.
SM_SHIPPING_GIT_BLOB = "c75c5437dfae5176d25a9994ff8aa7164d8b6713"
SM_HOS23_GIT_BLOB = "7dcef506262120194a8c62caff7dcf289156fc03"
# fa174ebf adds the generic NS2 missing-service session on top of the reviewed
# HOS23/shutdown owner. Keep the exact predecessor independently sealed below.
SM_PRE_BOOT_DEFERRAL_GIT_BLOB = "673840cb128aa164cd75e00ae1ca8cc00ea69132"
SM_INITIAL_BOOT_DEFERRAL_GIT_BLOB = "6c2a94c7e09dbad41d87d2bea87d32295e49635d"
SM_RUNTIME_PRE_ACL_GIT_BLOB = "0c79b961215e61558dea10057fc4c8cf051457ae"
SM_RUNTIME_GIT_BLOB = "26635ac3f3d583d4dc6fd13712abf8ff72702874"
SM_SHUTDOWN_PREVIOUS_GIT_BLOB = "494ee50d2880a491b07c2b981193df1a686c696a"
SM_FACTORY_RETIREMENT_GIT_BLOB = "34c7c85f1476a3ba819ad20b8a4f8150cca86e16"
SM_SHUTDOWN_GIT_BLOB = "2ef914e3f1b24442e1fa0130d5f8175111e7d316"
SM_HEADER_OWNER = "src/core/hle/service/sm/sm.h"
SM_HEADER_PREVIOUS_GIT_BLOB = "afaad1b58658c9fe7807756410b7f1a82d0e3c7d"
SM_HEADER_GIT_BLOB = "7069439e66a6f28ffa56229e08906a21222e2801"


def preserve_known_owned_cache_source(destination: Path, target: Path, digest: str) -> None:
    scratch = destination.parent
    owner = scratch / "owner"
    if (digest != KNOWN_STALE_A64_SHA256 or destination.is_symlink() or
            destination.name != "source" or scratch.is_symlink() or
            not scratch.name.startswith("ps5-eden-headless.") or
            not owner.is_file() or owner.is_symlink() or
            owner.read_text().strip() != str(ROOT.resolve()) or
            target.is_symlink() or
            not target.parent.resolve().is_relative_to(destination.resolve())):
        raise RuntimeError("Refusing repair outside the exact owner-stamped A64 cache")
    backup_dir = scratch / ".eden-known-stale-a64"
    if backup_dir.is_symlink():
        raise RuntimeError("Cached A64 backup path is a symlink")
    backup_dir.mkdir(exist_ok=True)
    backup = backup_dir / f"arm_dynarmic_64.cpp.{digest[:16]}"
    if backup.is_symlink():
        raise RuntimeError("Cached A64 backup file is a symlink")
    if not backup.exists():
        with tempfile.NamedTemporaryFile(dir=backup_dir, delete=False) as handle:
            staged = Path(handle.name)
        try:
            shutil.copyfile(target, staged)
            if sha(staged.read_bytes()) != digest:
                raise RuntimeError("Cached A64 bytes changed during backup")
            staged.replace(backup)
        finally:
            staged.unlink(missing_ok=True)
    elif sha(backup.read_bytes()) != digest:
        raise RuntimeError("Cached A64 backup has a different SHA-256")
    print(f"EDEN_KNOWN_STALE_A64_PRESERVED sha256={digest}", flush=True)


def normalize_sm_factory_retirement(data: bytes) -> bytes:
    """Replay exact NS2-missing-service, HOS23 and NVDRV-last successors for provenance."""
    current_blob = git_blob_sha1(data)
    if current_blob == SM_RUNTIME_GIT_BLOB:
        acl_result = b"constexpr Result ResultNotAllowed(ErrorModule::SM, 8);\n"
        acl_guard = (
            b"    // An application's access control lists bsd:u, not the system or admin socket services. The\n"
            b"    // Switch 2 socket client tries bsd:s first and, given it, opens one session by default, so a\n"
            b"    // Poll that waits holds up every other socket call of the game (Mario Kart World's gRPC).\n"
            b"    const auto* const requester = ctx.GetThread().GetOwnerProcess();\n"
            b"    if ((name == \"bsd:s\" || name == \"bsd:a\") && requester != nullptr &&\n"
            b"        requester->IsApplication()) {\n"
            b"        LOG_INFO(Service_SM, \"Refusing {} to the application, as its access control does\", name);\n"
            b"        return ResultNotAllowed;\n"
            b"    }\n\n"
        )
        if data.count(acl_result) != 1 or data.count(acl_guard) != 1:
            raise RuntimeError("SM application ACL successor shape drift")
        data = data.replace(acl_result, b"", 1).replace(acl_guard, b"", 1)
        if git_blob_sha1(data) != SM_RUNTIME_PRE_ACL_GIT_BLOB:
            raise RuntimeError("SM application ACL successor modified unrelated source")
        current_blob = SM_RUNTIME_PRE_ACL_GIT_BLOB
    if current_blob == SM_RUNTIME_PRE_ACL_GIT_BLOB:
        expanded = (
            b'        "acc:u0", "acc:u1", "appletOE", "appletAE", "fsp-srv", "hid",\n'
            b'        "apm", "apm:am", "apm:p", "apm:sys", "arp:r", "arp:w",\n'
        )
        initial = b'        "acc:u0", "acc:u1", "appletOE", "fsp-srv", "hid",\n'
        if data.count(expanded) != 1:
            raise RuntimeError("SM extended boot service deferral shape drift")
        data = data.replace(expanded, initial, 1)
        if git_blob_sha1(data) != SM_INITIAL_BOOT_DEFERRAL_GIT_BLOB:
            raise RuntimeError("SM extended boot service deferral modified unrelated source")
        current_blob = SM_INITIAL_BOOT_DEFERRAL_GIT_BLOB
    if current_blob == SM_INITIAL_BOOT_DEFERRAL_GIT_BLOB:
        boot_policy = b'''// The boot service threads register ports asynchronously. A missing port for
// these application-facing services is not evidence that the implementation is
// absent. Keep the existing SM deferral/retry path until its real owner registers.
// Only include names whose selected startup owners register unconditionally.
constexpr bool IsExpectedBootService(std::string_view name) {
    constexpr std::string_view services[] = {
        "acc:u0", "acc:u1", "appletOE", "fsp-srv", "hid",
        "dispdrv", "nvdrv", "nvdrv:a", "nvdrv:s", "vi:u", "vi:s", "vi:m",
        "set", "set:sys", "audin:u", "audout:u", "audren:u", "hwopus",
        "nifm:u", "ns:am2", "lm", "time:u", "bsd:u",
#if defined(EDEN_NATIVE_SHARED_NS2_STPL_OWNER)
        // The native audio and Friend owners publish these during startup.
        "aud:u", "auddmg:u", "audsmx:u", "stpl:u", "chat:u",
#endif
    };
    for (const auto service : services) {
        if (service == name) {
            return true;
        }
    }
    return false;
}

'''
        for successor, predecessor in (
            (b"#include <string_view>\n", b""),
            (boot_policy, b""),
            (b"        if (caller != nullptr && caller->IsSwitch2() && !IsExpectedBootService(name)) {\n", b"        if (caller != nullptr && caller->IsSwitch2()) {\n"),
        ):
            if data.count(successor) != 1:
                raise RuntimeError("SM real boot service deferral shape drift")
            data = data.replace(successor, predecessor, 1)
        if git_blob_sha1(data) != SM_PRE_BOOT_DEFERRAL_GIT_BLOB:
            raise RuntimeError("SM boot service deferral modified unrelated source")
        current_blob = SM_PRE_BOOT_DEFERRAL_GIT_BLOB
    if current_blob == SM_PRE_BOOT_DEFERRAL_GIT_BLOB:
        include_successor = (
            b'#include "core/hle/kernel/k_port.h"\n'
            b'#include "core/hle/kernel/kernel.h"\n'
            b'#include "core/hle/kernel/k_thread.h"\n'
            b'#include "core/hle/kernel/k_session.h"\n'
            b'#include "core/hle/kernel/k_resource_limit.h"\n'
            b'#include "core/hle/kernel/k_process.h"\n'
            b'#include "core/hle/kernel/k_scoped_resource_reservation.h"\n'
        )
        include_predecessor = (
            b'#include "core/hle/kernel/k_port.h"\n'
            b'#include "core/hle/kernel/k_scoped_resource_reservation.h"\n'
        )
        service_include_successor = (
            b'#include "core/hle/service/ipc_helpers.h"\n'
            b'#include "core/hle/service/nx2_stub_interface.h"\n'
            b'#include "core/hle/service/nx2_streamplay.h"\n'
            b'#include "core/hle/service/hle_ipc.h"\n'
            b'#include "core/hle/service/server_manager.h"\n'
        )
        service_include_predecessor = (
            b'#include "core/hle/service/ipc_helpers.h"\n'
            b'#include "core/hle/service/server_manager.h"\n'
        )
        helper = b'''namespace {

// A missing NS2-only service never becomes registered on an NS1-derived
// service set. Match Lichii: return a real kernel session backed by the
// generic NS2 stub interface instead of deferring the guest forever.
Kernel::KClientSession* CreateNx2StubSession(Core::System& system, HLERequestContext& ctx,
                                             const std::string& name) {
    auto& kernel = system.Kernel();
    ASSERT(Kernel::GetCurrentProcess(kernel).GetResourceLimit()->Reserve(
        kernel, Kernel::LimitableResource::SessionCountMax, 1));

    auto* session = Kernel::KSession::Create(kernel);
    session->Initialize(kernel, nullptr, 0);
    Kernel::KSession::Register(kernel, session);

    auto manager =
        std::make_shared<SessionRequestManager>(kernel, ctx.GetManager()->GetServerManager());
    if (name == "stpl:u") {
        manager->SetSessionHandler(std::make_shared<INx2StreamPlayService>(system));
    } else {
        manager->SetSessionHandler(std::make_shared<INx2StubInterface>(
            system, INx2StubInterface::InternName(fmt::format("{}{}", Nx2StubPrefix, name))));
    }
    ctx.GetManager()->GetServerManager().RegisterSession(&session->GetServerSession(), manager);
    return &session->GetClientSession();
}

} // namespace

'''
        expanded_missing = b'''    if (port_result != ResultSuccess) {
        // NS2 programs request services which do not exist in the inherited
        // NS1 service set. Nothing will register those later, so deferring
        // here is a permanent boot wait. Preserve the legacy wait for NS1.
        const auto* const caller = ctx.GetThread().GetOwnerProcess();
        if (caller != nullptr && caller->IsSwitch2()) {
            LOG_WARNING(Service_SM,
                        "(STUBBED) Switch 2 service {} does not exist, returning a stub", name);
            *out_client_session = CreateNx2StubSession(system, ctx, name);
            return ResultSuccess;
        }
        LOG_INFO(Service_SM, "Waiting for service {} to become available", name);
        ctx.SetIsDeferred();
        return Service::SM::ResultNotRegistered;
    }
'''
        legacy_missing = b'''    if (port_result != ResultSuccess) {
        LOG_INFO(Service_SM, "Waiting for service {} to become available", name);
        ctx.SetIsDeferred();
        return Service::SM::ResultNotRegistered;
    }
'''
        for successor, predecessor, label in (
            (include_successor, include_predecessor, "kernel includes"),
            (service_include_successor, service_include_predecessor, "service includes"),
            (helper, b"", "stub helper"),
            (expanded_missing, legacy_missing, "missing-service branch"),
        ):
            if data.count(successor) != 1:
                raise RuntimeError(f"SM NS2 missing-service {label} shape drift")
            data = data.replace(successor, predecessor, 1)
        if git_blob_sha1(data) != SM_HOS23_GIT_BLOB:
            raise RuntimeError("SM NS2 missing-service successor modified unrelated source")
        current_blob = SM_HOS23_GIT_BLOB
    if current_blob == SM_HOS23_GIT_BLOB:
        # 7fda6333 is a one-line successor: keep the 64-session runtime owner,
        # but reverse it only on this audit copy before replaying the older
        # shutdown receipt.
        current = b': ServiceFramework{system_, "sm:", 64}\n'
        previous = b': ServiceFramework{system_, "sm:", 4}\n'
        if data.count(current) != 1:
            raise RuntimeError("SM HOS23 session-capacity successor shape drift")
        data = data.replace(current, previous, 1)
        if git_blob_sha1(data) != SM_SHUTDOWN_GIT_BLOB:
            raise RuntimeError("SM HOS23 successor modified unrelated shutdown source")
        current_blob = SM_SHUTDOWN_GIT_BLOB
    if current_blob == SM_FACTORY_RETIREMENT_GIT_BLOB:
        return data
    if current_blob != SM_SHUTDOWN_GIT_BLOB:
        raise RuntimeError("Shutdown SM owner drift")
    header = b"#include <array>\n"
    successor = "void ServiceManager::ReleaseRegisteredHandlersForShutdown() {\n    // Closing/waking host service waiters and joining their work happens first.\n    // Keep SM itself and its kernel-owned ports alive until process shutdown,\n    // but retire factories (NVDRV included) while KProcess/Host1x still exist.\n    decltype(registered_services) retired;\n    {\n        std::unique_lock l{lock};\n        if (!closing || service_waiters != 0) {\n            LOG_ERROR(Service_SM, \"Refusing to retire service handlers before SM close\");\n            return;\n        }\n        retired.swap(registered_services);\n    }\n    // GPU supervisor / worker factories may hold an AS shared_ptr after its\n    // originating NVDRV FD closes. nvhost_as_gpu references Module::Container\n    // and NvMap: destroying NVDRV first leaves those references dangling, and\n    // later AS retirement tries to lock an already-destroyed mutex. Retire all\n    // other service factories before the three NVDRV aliases. Service loops\n    // are already joined and the kernel/Host1x remain alive. Moving the\n    // std::function owners costs no allocations and keeps this out of SM's lock.\n    std::array<SessionRequestHandlerFactory, 3> nvdrv_keepers{};\n    for (auto& [name, factory] : retired) {\n        if (name == \"nvdrv\") {\n            nvdrv_keepers[0] = std::move(factory);\n        } else if (name == \"nvdrv:a\") {\n            nvdrv_keepers[1] = std::move(factory);\n        } else if (name == \"nvdrv:s\") {\n            nvdrv_keepers[2] = std::move(factory);\n        }\n    }\n    retired.clear();\n    // Only now may NVDRV's module close its NvMap/Container and their mutexes.\n    for (auto& factory : nvdrv_keepers) {\n        factory = {};\n    }\n}\n\n"
    predecessor = "void ServiceManager::ReleaseRegisteredHandlersForShutdown() {\n    // Closing/waking host service waiters and joining their work happens first.\n    // Keep SM itself and its kernel-owned ports alive until process shutdown,\n    // but retire factories (NVDRV included) while KProcess/Host1x still exist.\n    decltype(registered_services) retired;\n    {\n        std::unique_lock l{lock};\n        if (!closing || service_waiters != 0) {\n            LOG_ERROR(Service_SM, \"Refusing to retire service handlers before SM close\");\n            return;\n        }\n        retired.swap(registered_services);\n    }\n    // A factory may own an NVDRV handler -> module -> nvhost_as_gpu. The latter\n    // calls KProcess::Close and must never run after ShutdownCores. Destroy\n    // OUTSIDE SM's lock because final release can re-enter service cleanup.\n    retired.clear();\n}\n\n"
    successor_bytes = successor.encode("utf-8")
    predecessor_bytes = predecessor.encode("utf-8")
    if data.count(header) != 1 or data.count(successor_bytes) != 1:
        raise RuntimeError("SM NVDRV-last successor shape drift")
    restored = data.replace(header, b"", 1).replace(successor_bytes, predecessor_bytes, 1)
    if git_blob_sha1(restored) != SM_FACTORY_RETIREMENT_GIT_BLOB:
        raise RuntimeError("SM NVDRV-last successor modified unrelated source")
    return restored


def stage_selected_sm_source(destination: Path, *, check: bool) -> bool:
    """Keep the shutdown-aware SM header and implementation under one owner."""
    target = destination / SM_SOURCE_OWNER
    maintained = SM_MAINTAINED_SOURCE
    if not target.is_file() or target.is_symlink():
        raise RuntimeError("Missing staged SM source")
    if not maintained.is_file():
        raise RuntimeError("Missing reviewed SM source owner")
    maintained_bytes = maintained.read_bytes()
    if git_blob_sha1(maintained_bytes) != SM_RUNTIME_GIT_BLOB:
        raise RuntimeError("Maintained SM NS2/HOS23/shutdown owner drift")
    historical = normalize_sm_factory_retirement(maintained_bytes)
    # The current SM factory-retirement owner is an exact successor of the
    # reviewed close/wait implementation. Seal its unchanged predecessor too.
    begin = b"void ServiceManager::ReleaseRegisteredHandlersForShutdown() {\n"
    end = b"ServiceManager::~ServiceManager() {"
    if historical.count(begin) != 1 or historical.count(end) != 1:
        raise RuntimeError("SM handler retirement source shape drift")
    first = historical.index(begin)
    last = historical.index(end, first)
    if git_blob_sha1(historical[:first] + historical[last:]) != SM_SHUTDOWN_PREVIOUS_GIT_BLOB:
        raise RuntimeError("SM handler retirement changed unrelated source")
    current = target.read_bytes()
    if current == maintained_bytes:
        return False
    if check:
        raise RuntimeError(
            f"Active SM source check found predecessor: current={git_blob_sha1(current)} "
            f"active={SM_RUNTIME_GIT_BLOB}"
        )
    if git_blob_sha1(current) not in (
            SM_SHIPPING_GIT_BLOB, SM_SHUTDOWN_PREVIOUS_GIT_BLOB,
            SM_FACTORY_RETIREMENT_GIT_BLOB, SM_SHUTDOWN_GIT_BLOB,
            SM_HOS23_GIT_BLOB, SM_PRE_BOOT_DEFERRAL_GIT_BLOB,
            SM_RUNTIME_PRE_ACL_GIT_BLOB):
        raise RuntimeError(
            f"Refusing unknown staged SM source: current={git_blob_sha1(current)} "
            f"active={SM_HOS23_GIT_BLOB}"
        )
    with tempfile.NamedTemporaryFile(dir=target.parent, delete=False) as handle:
        tmp = Path(handle.name)
    try:
        shutil.copyfile(maintained, tmp)
        tmp.replace(target)
    finally:
        tmp.unlink(missing_ok=True)
    return True


def stage_source(destination: Path, expected: dict[str, tuple[bytes, bytes]], *, check: bool, repair_owned_cache: bool = False) -> None:
    if (destination / "GIT-COMMIT").read_text().strip() != PIN:
        raise RuntimeError("Wrong pinned core revision")
    changed = 0
    for relative, (old, new) in expected.items():
        target = destination / relative
        # The old patches are replayed to a temporary tree as a parity oracle.
        # The source installed into the native build comes only from Encore.
        maintained = ACTIVE / relative
        if not maintained.is_file():
            raise RuntimeError(f"Missing maintained active-core source: {relative}")
        maintained_bytes = maintained.read_bytes()
        if maintained_bytes != new:
            if relative == SM_HEADER_OWNER:
                # The shutdown-lifetime successor extends the already-reviewed
                # host-wait header only. Reverse those exact additive pieces
                # and require byte-for-byte parity with the patch oracle.
                if git_blob_sha1(maintained_bytes) != SM_HEADER_GIT_BLOB:
                    raise RuntimeError("SM handler retirement header drift")
                declaration = (
                    b"    // Drop service-owned guest/device references before guest KProcesses retire.\n"
                    b"    // Does not destroy SM ports or the SM object itself.\n"
                    b"    void ReleaseRegisteredHandlersForShutdown();\n"
                )
                if maintained_bytes.count(declaration) != 1:
                    raise RuntimeError("SM handler retirement declaration drift")
                shutdown = maintained_bytes.replace(declaration, b"", 1)
                if git_blob_sha1(shutdown) != SM_HEADER_PREVIOUS_GIT_BLOB:
                    raise RuntimeError("SM handler retirement header predecessor drift")
                additions = (
                    (b"#include <condition_variable>\n", b""),
                    (b"    bool WaitForService(const std::string& name);\n"
                     b"    void Close();\n\n", b""),
                    (b"    bool closing{};\n"
                     b"    u32 service_waiters{};\n"
                     b"    std::condition_variable waiters_changed;\n\n", b""),
                )
                for added, replacement in additions:
                    if shutdown.count(added) != 1:
                        raise RuntimeError("SM shutdown successor shape drift")
                    shutdown = shutdown.replace(added, replacement, 1)
                if shutdown != new:
                    raise RuntimeError("SM shutdown successor modified unrelated host-wait source")
            elif relative == A32_OWNER:
                # The canonical A32 owner is the reviewed I-cache source plus
                # the CPU6/JIT successor merged by vendor commit 277b1f25.
                # Seal both complete epochs so native preparation cannot
                # silently accept an unrelated A32 edit.
                if git_blob_sha1(new) != A32_ICACHE_PREDECESSOR_GIT_BLOB:
                    raise RuntimeError("A32 I-cache predecessor drift")
                if git_blob_sha1(maintained_bytes) != A32_CPU6_GIT_BLOB:
                    raise RuntimeError("A32 CPU6/JIT successor drift")
                for marker in (
                    b"Core::Hardware::NUM_LEGACY_CPU_CORES",
                    b"std::countl_zero(Common::PageTable::ATTRIBUTE_MASK)",
                    b"::Eden::JitMemory::A32CacheBytes(",
                    b"::Eden::JitStartup::ConstructWithCapacityFallback(",
                ):
                    if maintained_bytes.count(marker) != 1:
                        raise RuntimeError("A32 CPU6/JIT successor shape drift")
            elif relative == A64_OWNER:
                current_blob = git_blob_sha1(maintained_bytes)
                if current_blob in (A64_CPU6_GIT_BLOB, A64_STACK_GUARD_GIT_BLOB,
                                     A64_COMPILE_STALL_GATE_GIT_BLOB):
                    # Complete reviewed CPU6/JIT successor merged by vendor
                    # commit 5ddc3c41, plus the exact FC27 stack-guard
                    # successor. Exact blob identity is the admission
                    # authority; markers document the contracts they carry.
                    for marker in (
                        b"Core::Hardware::NUM_LEGACY_CPU_CORES",
                        b"std::countl_zero(Common::PageTable::ATTRIBUTE_MASK)",
                        b"::Eden::JitMemory::A64CacheBytes(",
                        b"::Eden::JitStartup::ConstructWithCapacityFallback(",
                        b"Eden::GuestCounter::Rate()",
                    ):
                        if maintained_bytes.count(marker) != 1:
                            raise RuntimeError("A64 CPU6/JIT successor shape drift")
                    if current_blob in (A64_STACK_GUARD_GIT_BLOB,
                                        A64_COMPILE_STALL_GATE_GIT_BLOB):
                        for marker in (
                            b'#include "core/arm/dynarmic/guest_stack_guard.h"',
                            b"bool DynarmicCallbacks64::HandleGuestStackGuard(",
                            b"Core::GuestStackGuard::MayTouchGuard(addr, size, sp)",
                            b"EDEN_GUEST_STACK_GUARD",
                            b"if (HandleGuestStackGuard(addr, size, type)) {",
                        ):
                            if maintained_bytes.count(marker) != 1:
                                raise RuntimeError("A64 FC27 stack-guard successor shape drift")
                    if current_blob == A64_COMPILE_STALL_GATE_GIT_BLOB:
                        for marker in (
                            b"void DynarmicCallbacks64::CompileBegin() {",
                            b"gate->stalls.fetch_add(1, std::memory_order_acq_rel);",
                            b"void ArmDynarmic64::RequestStallHalt() {",
                            b"m_gate = &process->GetStallGate();",
                            b"TranslateHaltReason(hr & ~StallHalt)",
                        ):
                            if maintained_bytes.count(marker) != 1:
                                raise RuntimeError("A64 compile stall-gate successor shape drift")
                else:
                    # N76 is a guarded, exact additive extension of the
                    # historical canonical A64 JIT source; keep accepting that
                    # immediately preceding reviewed epoch as well.
                    header = "#ifdef EDEN_NS2_GUEST_COUNTER\n#include \"encore/guest_counter_policy.h\"\n#endif\n".encode()
                    guest_counter = "#ifdef EDEN_NS2_GUEST_COUNTER\n    // Set before JIT is instantiated; never hardcode a game-specific name.\n    config.cntfrq_el0 = static_cast<u32>(Eden::GuestCounter::Rate());\n#else\n    config.cntfrq_el0 = Hardware::CNTFREQ;\n#endif".encode()
                    original_counter = b"    config.cntfrq_el0 = Hardware::CNTFREQ;"
                    if (maintained_bytes.count(header) != 1 or
                            maintained_bytes.count(guest_counter) != 1 or
                            maintained_bytes.replace(header, b"").replace(
                                guest_counter, original_counter) != new):
                        raise RuntimeError("N76 modified unrelated native A64 source")
            else:
                raise RuntimeError(f"Unreviewed active-core patch drift: {relative}")
        current = target.read_bytes()
        if current == maintained_bytes:
            continue
        # --check is a pure validator: never rewrite a staged source.
        if check:
            raise RuntimeError(
                f"Active source check found non-maintained revision: {relative} "
                f"current={sha(current)} active={sha(maintained_bytes)}"
            )
        if current not in (old, new) and not (
                relative == SM_HEADER_OWNER and
                git_blob_sha1(current) == SM_HEADER_PREVIOUS_GIT_BLOB):
            # Only the exact previously observed pre-N76 cached A64 bytes
            # may be repaired; keep a content-addressed copy for diagnosis.
            if (check or not repair_owned_cache or relative != A64_OWNER or
                    sha(current) != KNOWN_STALE_A64_SHA256):
                raise RuntimeError(
                    f"Active source missing/unknown revision: {relative} "
                    f"current={sha(current)} base={sha(old)} active={sha(maintained_bytes)}"
                )
            preserve_known_owned_cache_source(destination, target, sha(current))
        with tempfile.NamedTemporaryFile(dir=target.parent, delete=False) as handle:
            tmp = Path(handle.name)
        try:
            shutil.copyfile(maintained, tmp)
            tmp.replace(target)
        finally:
            tmp.unlink(missing_ok=True)
        changed += 1
    if stage_selected_sm_source(destination, check=check):
        changed += 1
    print(f"EDEN_ACTIVE_CORE_BACKPORTS files={len(expected) + 1} changed={changed} "
          "icache=on service_wait=on sm_shutdown=on dummy_wait=quarantined")



# The immutable Eden archive predates the reviewed AM lifetime fixes.
# These eight full, paired sources are already maintained in the vendor
# snapshot; native preparation must select those exact bytes, not stale
# archive headers or a different layout in another translation unit.
AM_SOURCE_ROOT = Path("src/core/hle/service/am")
AM_SOURCE_BLOBS = {
    "applet.h": ("571fa65219ca27e56c27abc21ad2e0f4aef5d299", "a8309188928c796d439cd828b756e481f3f6fa2c"),
    "applet_manager.cpp": ("05bcf6cc05810f46dece33292b8f9411ca026dd9", "f16d7c2585595d91e89ff34f3223e0b8fe905220"),
    "applet_manager.h": ("2b0714adf74a6ce70fe1485e55c2c2ffd51591ef", "9724a70f172cbb48130f5c1bfa8703cac119a3cb"),
    "event_observer.cpp": ("520000b64f224c1ca0de4e23910e94b84e524929", "4a132abde4b6e70407b3267ea2298e8a6f0ce239"),
    "event_observer.h": ("c66eb711c8c898241cabc1e0b401c9a272948ddd", "2213d4bac622dc1476a4f1821e2e4fdfe6096acd"),
    "process_holder.cpp": ("21ef5bf838ea6661d7eb3cf1ce0019cfb21a8201", "deb72de87cbb46c158a88e84eb2ef5c692079dd7"),
    "process_holder.h": ("3a9b81dfb4d98087bbd06884a7c2097afb4d95b1", "a2df53cbd7c25ed43cdf9cd97f453e65816c7202"),
    "window_system.h": ("824ae14a1d4bde11aad7e4151059ef5577d011d8", "d29e37adff7b62e790b26c4b5eba0d9ac667ad92"),
}


def stage_selected_am_sources(destination: Path, *, check: bool,
                              repair_owned_cache: bool = False) -> int:
    if (destination / "GIT-COMMIT").read_text().strip() != PIN:
        raise RuntimeError("Wrong pinned AM source revision")
    scratch = destination.parent
    owner = scratch / "owner"
    owned = (repair_owned_cache and not destination.is_symlink() and
             destination.name == "source" and not scratch.is_symlink() and
             scratch.name.startswith("ps5-eden-headless.") and
             owner.is_file() and not owner.is_symlink() and
             owner.read_text().strip() == str(ROOT.resolve()))
    pending = []
    for name, (previous, expected) in AM_SOURCE_BLOBS.items():
        relative = AM_SOURCE_ROOT / name
        maintained = ORIGINAL / relative
        target = destination / relative
        if (not target.is_file() or target.is_symlink() or
                not target.parent.resolve().is_relative_to(destination.resolve())):
            raise RuntimeError(f"Missing or unsafe staged AM source: {relative}")
        data = maintained.read_bytes()
        if git_blob_sha1(data) != expected:
            raise RuntimeError(f"Unreviewed maintained AM source drift: {relative}")
        current = target.read_bytes()
        if current == data:
            continue
        if check:
            raise RuntimeError(f"Staged AM source mismatch: {relative}")
        # Exact reviewed predecessor is safe to replace anywhere. An older
        # archive/cache version can ONLY be replaced in our owned scratch,
        # after retaining its original bytes. Never compile unknown bytes.
        if git_blob_sha1(current) != previous and not owned:
            raise RuntimeError(f"Refusing unknown staged AM source: {relative}")
        pending.append((relative, target, current, data))

    # Validate the whole ABI family before writing any member.
    for relative, target, current, data in pending:
        if target.read_bytes() != current:
            raise RuntimeError(f"Concurrent AM cache modification: {relative}")
        if owned:
            backup_root = scratch / ".eden-stale-am-backup"
            if backup_root.is_symlink():
                raise RuntimeError("Unsafe AM backup directory")
            backup_root.mkdir(exist_ok=True)
            backup = backup_root / (relative.name + "." + sha(current))
            if backup.is_symlink():
                raise RuntimeError("Unsafe AM backup file")
            if not backup.exists():
                with tempfile.NamedTemporaryFile(dir=backup_root, delete=False) as out:
                    saved = Path(out.name)
                    out.write(current)
                try:
                    saved.replace(backup)
                finally:
                    saved.unlink(missing_ok=True)
            if backup.read_bytes() != current:
                raise RuntimeError(f"AM backup mismatch: {relative}")
        with tempfile.NamedTemporaryFile(dir=target.parent, delete=False) as out:
            staged = Path(out.name)
            out.write(data)
        try:
            staged.replace(target)
        finally:
            staged.unlink(missing_ok=True)
    print(f"EDEN_ACTIVE_AM_SOURCES files={len(AM_SOURCE_BLOBS)} changed={len(pending)} check={check}")
    return len(pending)


def check_am_materializer() -> None:
    with tempfile.TemporaryDirectory(prefix="ps5-eden-headless.am-test-") as temp:
        scratch = Path(temp)
        destination = scratch / "source"
        destination.mkdir()
        (scratch / "owner").write_text(str(ROOT.resolve()) + "\n")
        (destination / "GIT-COMMIT").write_text(PIN + "\n")
        stale = b"disposable archive-era AM fixture\n"
        for name in AM_SOURCE_BLOBS:
            target = destination / AM_SOURCE_ROOT / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(stale + name.encode())
        # Unowned/unknown source must fail before any replacement.
        try:
            stage_selected_am_sources(destination, check=False)
        except RuntimeError as error:
            assert "Refusing unknown staged AM source" in str(error)
        else:
            raise AssertionError("Unknown AM source was accepted")
        assert all((destination / AM_SOURCE_ROOT / name).read_bytes() ==
                   stale + name.encode() for name in AM_SOURCE_BLOBS)
        assert stage_selected_am_sources(destination, check=False,
                                         repair_owned_cache=True) == len(AM_SOURCE_BLOBS)
        assert stage_selected_am_sources(destination, check=True) == 0
        assert stage_selected_am_sources(destination, check=False) == 0
        for name in AM_SOURCE_BLOBS:
            old = stale + name.encode()
            assert (scratch / ".eden-stale-am-backup" /
                    (name + "." + sha(old))).read_bytes() == old
        print("EDEN_ACTIVE_AM_STAGE_REPLAY_PASS files=8 owned_cache=1 unknown_rejected=1 idempotent=1")

def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("destination", nargs="?", type=Path)
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--repair-owned-cache", action="store_true")
    args = parser.parse_args()
    expected = derive()
    if args.destination:
        stage_source(args.destination, expected, check=args.check,
                     repair_owned_cache=args.repair_owned_cache)
        stage_selected_am_sources(args.destination, check=args.check,
                                  repair_owned_cache=args.repair_owned_cache)
    else:
        check_am_materializer()
        # Exercise the production materializer as well as the historical
        # patch replay. Use only disposable exact pinned inputs, no SDK/build.
        with tempfile.TemporaryDirectory(prefix="encore-active-core-stage-") as temp:
            destination = Path(temp)
            (destination / "GIT-COMMIT").write_text(PIN + "\n")
            for relative, (old, _) in expected.items():
                target = destination / relative
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(old)
            sm_target = destination / SM_SOURCE_OWNER
            sm_target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(SM_MAINTAINED_SOURCE, sm_target)
            stage_source(destination, expected, check=False)
            stage_source(destination, expected, check=True)
            stage_source(destination, expected, check=False)
            # Reproduce the exact previous shutdown owner in a restored cache.
            header_target = destination / SM_HEADER_OWNER
            header = header_target.read_bytes()
            declaration = (
                b"    // Drop service-owned guest/device references before guest KProcesses retire.\n"
                b"    // Does not destroy SM ports or the SM object itself.\n"
                b"    void ReleaseRegisteredHandlersForShutdown();\n"
            )
            previous_header = header.replace(declaration, b"", 1)
            assert git_blob_sha1(previous_header) == SM_HEADER_PREVIOUS_GIT_BLOB
            header_target.write_bytes(previous_header)
            body = sm_target.read_bytes()
            factory_body = normalize_sm_factory_retirement(body)
            first = factory_body.index(b"void ServiceManager::ReleaseRegisteredHandlersForShutdown() {\n")
            last = factory_body.index(b"ServiceManager::~ServiceManager() {", first)
            previous_body = factory_body[:first] + factory_body[last:]
            assert git_blob_sha1(previous_body) == SM_SHUTDOWN_PREVIOUS_GIT_BLOB
            sm_target.write_bytes(previous_body)
            stage_source(destination, expected, check=False)
            stage_source(destination, expected, check=True)
            assert header_target.read_bytes() == header
            assert sm_target.read_bytes() == body
            # A cache from the immediately preceding factory-retirement revision
            # is also admissible; --check must reject it without rewriting it.
            if factory_body != body:
                sm_target.write_bytes(factory_body)
                try:
                    stage_source(destination, expected, check=True)
                except RuntimeError as error:
                    assert "Active SM source check found predecessor" in str(error)
                else:
                    raise AssertionError("Stale SM factory owner passed --check")
                assert sm_target.read_bytes() == factory_body
                stage_source(destination, expected, check=False)
                stage_source(destination, expected, check=True)
                assert sm_target.read_bytes() == body
            # Unknown source bytes must still fail closed.
            sm_target.write_bytes(body + b"\n// unreviewed staging drift\n")
            try:
                stage_source(destination, expected, check=False)
            except RuntimeError as error:
                assert "Refusing unknown staged SM source" in str(error)
            else:
                raise AssertionError("Unknown SM source was accepted")
        print("EDEN_ACTIVE_CORE_STAGE_REPLAY_PASS clean=1 previous=1 idempotent=1 unknown_rejected=1")
        print(f"EDEN_ACTIVE_CORE_PATCH_REPLAY_OK files={len(expected)} "
              "icache=on service_wait=on")
if __name__ == "__main__":
    main()
