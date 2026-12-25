#!/usr/bin/env python3
"""G20/P2.7 maintained GPU source parity (single shipping owner + retained DEV reference)."""
from pathlib import Path
import hashlib

ROOT = Path(__file__).resolve().parents[1]
ACTIVE = ROOT / "vendor/encore-active/eden/src/video_core"
DMA_FROZEN = (ROOT / "vendor/sources/eden/src/video_core/dma_pusher.cpp").read_text()
PULLER = (ROOT / "vendor/sources/eden/src/video_core/engines/puller.cpp").read_text()
CMAKE = (ROOT / "headless/CMakeLists.txt").read_text()

def once(source, old, new):
    assert source.count(old) == 1, (old, source.count(old))
    return source.replace(old, new)

def git_blob(source):
    raw = source.encode("utf-8")
    return hashlib.sha1(b"blob " + str(len(raw)).encode() + bytes([0]) + raw).hexdigest()


# Exact archived transformations, not an exemption based on the file under test.
# The canonical migration removed the old eden-backports / ns2-runtime paths.
# Reconstruct the historical DMA backport from its frozen upstream input and
# reverse each independently retrieved shipping successor to its prior owner.
def replay_exact_hunks(source, hunks):
    lines = source.split("\n")
    rebuilt = []
    cursor = 0
    for hunk in hunks:
        start = hunk["at"]
        before = hunk["removed"]
        assert cursor <= start <= len(lines)
        assert lines[start:start+len(before)] == before, ("source hunk drift", start)
        rebuilt.extend(lines[cursor:start])
        rebuilt.extend(hunk["added"])
        cursor = start+len(before)
    rebuilt.extend(lines[cursor:])
    return "\n".join(rebuilt)

# 2417659f09fb0c0a0d7f5c1d95e1fa10e0e04138 -> 2c0ba007ef1fa45d5ffa3ced0a3e881c4ad433d1
DMA_ARCHIVED_BACKPORT_HUNKS = [
  {
    "at": 18,
    "removed": [
      "[[maybe_unused]] constexpr u32 ComputeInline = 0x6D;"
    ],
    "added": [
      "constexpr u32 ComputeInline = 0x6D;"
    ]
  },
  {
    "at": 75,
    "removed": [
      "    if (header.size > 0 && dma_state.method >= MacroRegistersStart && subchannels[dma_state.subchannel]) {",
      "        subchannels[dma_state.subchannel]->current_dirty = memory_manager.IsMemoryDirty(dma_state.dma_get, header.size * sizeof(u32));",
      "    }",
      ""
    ],
    "added": []
  },
  {
    "at": 80,
    "removed": [],
    "added": [
      "        if (subchannels[dma_state.subchannel] && dma_state.method_count) {",
      "            const auto engine = subchannel_type[dma_state.subchannel];",
      "            const bool kepler_payload = engine == Engines::EngineTypes::KeplerCompute && dma_state.method == ComputeInline && dma_state.non_incrementing;",
      "            const bool macro_payload = engine == Engines::EngineTypes::Maxwell3D && dma_state.method >= MacroRegistersStart;",
      "            if (kepler_payload || macro_payload) {",
      "                const size_t words = std::min<size_t>(dma_state.method_count, header.size);",
      "                subchannels[dma_state.subchannel]->current_dirty = memory_manager.IsMemoryDirty(dma_state.dma_get, words * sizeof(u32));",
      "            }",
      "        }"
    ]
  }
]

# d42fbfe0a91f0e0598641ad9ca49ec9cf2d6a04f -> 76eb30a7e58f17852069a05e2c12cd3c6521967f
DMA_SNAPSHOT_SUCCESSOR_REVERSE = [
  {
    "at": 85,
    "removed": [
      "    // NVDRV syncpoint waits do not carry semaphore-word provenance. Treat",
      "    // their producer as unknown: queued command snapshots are invalidated,",
      "    // never trusted across a dependency we cannot classify exactly.",
      "    NoteNativeAcquireResolved(false);"
    ],
    "added": []
  },
  {
    "at": 171,
    "removed": [
      "        native_snapshot_resume_safe = false;"
    ],
    "added": []
  },
  {
    "at": 192,
    "removed": [
      "        native_snapshot_resume_safe = false;"
    ],
    "added": []
  },
  {
    "at": 310,
    "removed": [
      "        // A submit-time snapshot is valid only for CPU-authored words that",
      "        // have not crossed an unclassified/CPU semaphore dependency.",
      "        use_safe |= native_channel;",
      "        bool use_snapshot = false;",
      "        std::span<const CommandHeader> submitted{};",
      "        if (native_channel &&",
      "            dma_pushbuffer_subindex < command_list.submitted_valid.size() &&",
      "            command_list.submitted_valid[dma_pushbuffer_subindex] != 0 &&",
      "            dma_pushbuffer_subindex < command_list.submitted_offsets.size() &&",
      "            command_list.snapshot_epoch ==",
      "                native_snapshot_epoch.load(std::memory_order_acquire) &&",
      "            (command_resume_offset == 0 || native_snapshot_resume_safe)) {",
      "            const std::size_t words = static_cast<std::size_t>(header.size);",
      "            const std::size_t offset =",
      "                command_list.submitted_offsets[dma_pushbuffer_subindex];",
      "            if (offset > command_list.submitted_words.size() ||",
      "                words > command_list.submitted_words.size() - offset) {",
      "                FailNativeSubmission(\"Native GPFIFO snapshot bounds invalid\");",
      "            }",
      "            // A GPU writer discovered after SubmitGPFIFO wins over the CPU",
      "            // snapshot. SafeRead remains the authoritative coherent path.",
      "            if (!memory_manager.IsMemoryDirty(",
      "                    dma_state.dma_get, words * sizeof(CommandHeader))) {",
      "                submitted = std::span<const CommandHeader>{",
      "                    command_list.submitted_words.data() + offset, words};",
      "                if (command_resume_offset > submitted.size()) {",
      "                    FailNativeSubmission(",
      "                        \"Native GPFIFO snapshot resume cursor invalid\");",
      "                }",
      "                use_snapshot = true;",
      "            }",
      "        }",
      "        if (use_snapshot) {",
      "            require_native_submission_lease();",
      "            native_using_snapshot = true;",
      "            ProcessCommands(submitted.subspan(command_resume_offset));",
      "            native_using_snapshot = false;",
      "            if (native_snapshot_restart) {",
      "                // An acquire inside this snapshot was satisfied by CPU or",
      "                // unknown provenance. Re-enter the same entry at the exact",
      "                // next word and fetch the remainder coherently from memory.",
      "                native_snapshot_restart = false;",
      "                return true;",
      "            }",
      "        } else"
    ],
    "added": [
      "        // SafeRead flushes the actual guest GPU region before consuming the",
      "        // live words, including the non-contiguous backing fallback.",
      "        use_safe |= Service::Nvidia::Devices::NativeGpuChannelRegistry::Instance().IsNative(&channel_state);"
    ]
  },
  {
    "at": 398,
    "removed": [
      "    native_snapshot_resume_safe = false;"
    ],
    "added": []
  },
  {
    "at": 552,
    "removed": [
      "        if (HasPendingNativeAcquire() || native_snapshot_restart) {"
    ],
    "added": [
      "        if (HasPendingNativeAcquire()) {"
    ]
  },
  {
    "at": 554,
    "removed": [
      "            // following it. A pending acquire parks the channel; an immediate",
      "            // CPU/unknown release simply restarts this entry from live memory."
    ],
    "added": [
      "            // following it; begin exactly at this word after release."
    ]
  }
]

# dbea902ae6a97875c4114d60492f71e93031857b -> 4698b1e657ee6a31ab889d1104282f4598bc91ff
PULLER_LEASE_SUCCESSOR_REVERSE = [
  {
    "at": 597,
    "removed": [
      "// One reservation per queued release, even if std::function is copied.",
      "// Claim transfers the cleanup to the existing retirement callback. Cancel",
      "// only consumes an unclaimed reservation; dropping the final callback copy",
      "// on shutdown also cancels it, without touching guest memory.",
      "struct NativeSemaphoreReleaseLease {",
      "    const NativeProcessTicket ticket;",
      "    const GPUVAddr address;",
      "    const u64 device;",
      "    std::atomic<bool> owned{true};",
      "",
      "    NativeSemaphoreReleaseLease(NativeProcessTicket t, GPUVAddr a, u64 d)",
      "        : ticket{t}, address{a}, device{d} {}",
      "    ~NativeSemaphoreReleaseLease() { Cancel(); }",
      "",
      "    [[nodiscard]] bool Claim() noexcept {",
      "        return owned.exchange(false, std::memory_order_acq_rel);",
      "    }",
      "",
      "    void Cancel() {",
      "        if (Claim()) {",
      "            Service::Nvidia::Devices::NativeGpuProcessRegistry::Instance()",
      "                .EndGpuSemaphoreRelease(ticket, address, device);",
      "        }",
      "    }",
      "};",
      "",
      "template <typename Completion>"
    ],
    "added": []
  },
  {
    "at": 625,
    "removed": [
      "    DmaPusher& pusher, NativeProcessTicket ticket, GPUVAddr address, u64 device,",
      "    Completion&& body) {",
      "    // The caller has already registered the producer. Cover allocation",
      "    // failure before ownership can be handed to the shared callback.",
      "    bool transferred = false;",
      "    SCOPE_EXIT {",
      "        if (!transferred) {",
      "            Service::Nvidia::Devices::NativeGpuProcessRegistry::Instance()",
      "                .EndGpuSemaphoreRelease(ticket, address, device);",
      "        }",
      "    };",
      "    auto lease = std::make_shared<NativeSemaphoreReleaseLease>(ticket, address, device);",
      "    transferred = true;",
      "    try {",
      "        std::function<void()> completion =",
      "            [lease, body = std::forward<Completion>(body)]() mutable {",
      "                if (lease->Claim()) {",
      "                    body();",
      "                }",
      "            };"
    ],
    "added": [
      "    DmaPusher& pusher, std::function<void()>&& completion) {"
    ]
  },
  {
    "at": 646,
    "removed": [
      "        const bool accepted = pusher.rasterizer &&",
      "            pusher.rasterizer->SignalNativeFence(std::move(completion));",
      "        if (!accepted) {",
      "            lease->Cancel();",
      "        }",
      "        return accepted;"
    ],
    "added": [
      "    return pusher.rasterizer &&",
      "           pusher.rasterizer->SignalNativeFence(std::move(completion));"
    ]
  },
  {
    "at": 653,
    "removed": [
      "        pusher.rasterizer->SignalFence(std::move(completion));",
      "        return true;"
    ],
    "added": [
      "    pusher.rasterizer->SignalFence(std::move(completion));",
      "    return true;"
    ]
  },
  {
    "at": 656,
    "removed": [
      "    } catch (...) {",
      "        // The backend may already own a callback copy. Cancel the shared",
      "        // lease, not an independent counter; a claimed callback retains its",
      "        // own cleanup and a cancelled callback cannot write guest memory.",
      "        lease->Cancel();",
      "        throw;",
      "    }"
    ],
    "added": []
  },
  {
    "at": 727,
    "removed": [
      "        if (!QueueNativeSemaphoreRelease(dma_pusher, process_ticket, address, *release_device,"
    ],
    "added": [
      "        if (!QueueNativeSemaphoreRelease(dma_pusher,"
    ]
  },
  {
    "at": 764,
    "removed": [],
    "added": [
      "            process_registry.EndGpuSemaphoreRelease(",
      "                process_ticket, address, *release_device);"
    ]
  },
  {
    "at": 813,
    "removed": [
      "    // A waiter is owned by this command until it is transferred to the",
      "    // parked acquire. Coherent reads/flushes may throw before that transfer.",
      "    bool keep_waiter = false;",
      "    SCOPE_EXIT {",
      "        if (!keep_waiter) {",
      "            acquire_registry.RemoveSemaphoreWaiter(",
      "                acquire_process_ticket, &dma_pusher.channel_state,",
      "                acquire_ticket->channel_generation);",
      "        }",
      "    };"
    ],
    "added": []
  },
  {
    "at": 827,
    "removed": [],
    "added": [
      "        acquire_registry.RemoveSemaphoreWaiter(",
      "            acquire_process_ticket, &dma_pusher.channel_state,",
      "            acquire_ticket->channel_generation);"
    ]
  },
  {
    "at": 834,
    "removed": [],
    "added": [
      "#ifdef PS5_NATIVE",
      "        acquire_registry.RemoveSemaphoreWaiter(",
      "            acquire_process_ticket, &dma_pusher.channel_state,",
      "            acquire_ticket->channel_generation);",
      "#endif"
    ]
  },
  {
    "at": 844,
    "removed": [
      "        keep_waiter = true;"
    ],
    "added": []
  },
  {
    "at": 851,
    "removed": [],
    "added": [
      "#ifdef PS5_NATIVE",
      "    acquire_registry.RemoveSemaphoreWaiter(",
      "        acquire_process_ticket, &dma_pusher.channel_state,",
      "        acquire_ticket->channel_generation);",
      "#endif"
    ]
  },
  {
    "at": 1415,
    "removed": [
      "        if (!QueueNativeSemaphoreRelease(pusher, process_ticket, address, *release_device,"
    ],
    "added": [
      "        if (!QueueNativeSemaphoreRelease(pusher,"
    ]
  },
  {
    "at": 1462,
    "removed": [],
    "added": [
      "            process_registry.EndGpuSemaphoreRelease(",
      "                process_ticket, address, *release_device);"
    ]
  },
  {
    "at": 1490,
    "removed": [
      "                pusher, process_ticket, address, *release_device,"
    ],
    "added": [
      "                pusher,"
    ]
  },
  {
    "at": 1533,
    "removed": [],
    "added": [
      "            process_registry.EndGpuSemaphoreRelease(",
      "                process_ticket, address, *release_device);"
    ]
  },
  {
    "at": 1612,
    "removed": [
      "        if (!QueueNativeSemaphoreRelease(pusher, process_ticket, addr, *release_device,"
    ],
    "added": [
      "        if (!QueueNativeSemaphoreRelease(pusher,"
    ]
  },
  {
    "at": 1669,
    "removed": [],
    "added": [
      "            process_registry.EndGpuSemaphoreRelease(",
      "                process_ticket, addr, *release_device);"
    ]
  }
]

# 4698b1e657ee6a31ab889d1104282f4598bc91ff -> 60bf69e1c81a5dc1464bc7413dce02b4e4d0b51f
PULLER_MAIN_SUCCESSOR_REVERSE = [
  {
    "at": 396,
    "removed": [
      "        // Ampere RELEASE_SIZE (bit 24) is a one-word SEMAPHORED release.",
      "        // The legacy HasTimeout report writes payload+timestamp (16 bytes)",
      "        // and clobbers adjacent tightly packed NVN2 semaphore words.",
      "        const bool native_one_word =",
      "            dma_pusher.memory_manager.UsesNativeTiling() &&",
      "            (regs.semaphore_trigger & (1U << 24)) != 0;",
      "        const auto properties =",
      "            native_one_word ? VideoCommon::QueryPropertiesFlags::IsAFence",
      "                            : VideoCommon::QueryPropertiesFlags::HasTimeout;",
      "        dma_pusher.rasterizer->Query(sequence_address, VideoCommon::QueryType::Payload,",
      "                                     properties, payload, 0);"
    ],
    "added": [
      "        dma_pusher.rasterizer->Query(sequence_address, VideoCommon::QueryType::Payload, VideoCommon::QueryPropertiesFlags::HasTimeout, payload, 0);"
    ]
  },
  {
    "at": 551,
    "removed": [
      "#ifdef PS5_NATIVE",
      "    auto& process_registry =",
      "        Service::Nvidia::Devices::NativeGpuProcessRegistry::Instance();",
      "    const auto process_ticket = ProcessTicket(*ticket);",
      "    if (process_registry.ConsumeSemaphoreWaiterLatch(",
      "            process_ticket, &dma_pusher.channel_state,",
      "            ticket->channel_generation, pending.address,",
      "            pending.cpu_address)) {",
      "        // A real GPU fence published the exact waited value even if another",
      "        // release advanced the guest word before this channel was rescheduled.",
      "        dma_pusher.NoteNativeAcquireResolved(true);",
      "        pending_native_acquire.reset();",
      "        return true;",
      "    }",
      "#endif"
    ],
    "added": []
  },
  {
    "at": 582,
    "removed": [
      "#ifdef PS5_NATIVE",
      "    process_registry.RemoveSemaphoreWaiter(",
      "        process_ticket, &dma_pusher.channel_state,",
      "        ticket->channel_generation);",
      "#endif"
    ],
    "added": []
  },
  {
    "at": 736,
    "removed": [
      "#ifdef PS5_NATIVE",
      "    const auto acquire_ticket =",
      "        Service::Nvidia::Devices::NativeGpuChannelRegistry::Instance()",
      "            .CaptureTicket(&dma_pusher.channel_state);",
      "    const auto acquire_device =",
      "        dma_pusher.memory_manager.GpuToCpuAddress(address, sizeof(u32));",
      "    if (!acquire_ticket || !acquire_ticket->process ||",
      "        !acquire_ticket->generation || !acquire_ticket->channel_generation ||",
      "        !acquire_device) {",
      "        dma_pusher.FailNativeSubmission(",
      "            \"Ampere SEM_EXECUTE: acquire waiter owner unavailable\");",
      "    }",
      "    auto& acquire_registry =",
      "        Service::Nvidia::Devices::NativeGpuProcessRegistry::Instance();",
      "    const auto acquire_process_ticket = ProcessTicket(*acquire_ticket);",
      "    if (!acquire_registry.RegisterSemaphoreWaiter(",
      "            acquire_process_ticket, &dma_pusher.channel_state,",
      "            acquire_ticket->channel_generation, address, *acquire_device,",
      "            value, operation)) {",
      "        dma_pusher.FailNativeSubmission(",
      "            \"Ampere SEM_EXECUTE: semaphore waiter table unavailable\");",
      "    }",
      "#endif"
    ],
    "added": []
  },
  {
    "at": 760,
    "removed": [
      "#ifdef PS5_NATIVE",
      "    if (observed.cpu_address != *acquire_device) {",
      "        acquire_registry.RemoveSemaphoreWaiter(",
      "            acquire_process_ticket, &dma_pusher.channel_state,",
      "            acquire_ticket->channel_generation);",
      "        dma_pusher.FailNativeSubmission(",
      "            \"Ampere SEM_EXECUTE: acquire backing changed during waiter registration\");",
      "    }",
      "#endif"
    ],
    "added": []
  },
  {
    "at": 772,
    "removed": [
      "#ifdef PS5_NATIVE",
      "        acquire_registry.RemoveSemaphoreWaiter(",
      "            acquire_process_ticket, &dma_pusher.channel_state,",
      "            acquire_ticket->channel_generation);",
      "#endif"
    ],
    "added": []
  },
  {
    "at": 783,
    "removed": [],
    "added": [
      "        const auto ticket =",
      "            Service::Nvidia::Devices::NativeGpuChannelRegistry::Instance()",
      "                .CaptureTicket(&dma_pusher.channel_state);",
      "        if (!ticket || !ticket->process || !ticket->generation ||",
      "            !ticket->channel_generation) {",
      "            dma_pusher.FailNativeSubmission(\"Ampere SEM_EXECUTE: pending acquire has no channel epoch\");",
      "        }"
    ]
  },
  {
    "at": 785,
    "removed": [
      "            acquire_ticket->process, acquire_ticket->generation,",
      "            acquire_ticket->channel_generation};"
    ],
    "added": [
      "            ticket->process, ticket->generation, ticket->channel_generation};"
    ]
  },
  {
    "at": 793,
    "removed": [
      "#ifdef PS5_NATIVE",
      "    acquire_registry.RemoveSemaphoreWaiter(",
      "        acquire_process_ticket, &dma_pusher.channel_state,",
      "        acquire_ticket->channel_generation);",
      "#endif"
    ],
    "added": []
  },
  {
    "at": 978,
    "removed": [
      "        if (method>=0x1000 || values.empty()) {"
    ],
    "added": [
      "        if (method>=0xf00 || values.empty()) {"
    ]
  },
  {
    "at": 1138,
    "removed": [
      "        if (method >= 0x1000 || values.empty()) {"
    ],
    "added": [
      "        if (method >= 0xf00 || values.empty()) {"
    ]
  },
  {
    "at": 1594,
    "removed": [
      "                    const bool reduction = (flags & (1u << 26)) != 0;"
    ],
    "added": []
  },
  {
    "at": 1596,
    "removed": [
      "                        reduction || (flags & (1u << 19)) != 0;"
    ],
    "added": [
      "                        (flags & ((1u << 26) | (1u << 19))) != 0;"
    ]
  },
  {
    "at": 1599,
    "removed": [
      "                            [payload, flags, reduction](u32 old_value) {",
      "                                if (reduction)",
      "                                    return Tegra::NativeComputeSemaphoreReduction(",
      "                                        old_value, payload, (flags >> 20) & 7U,",
      "                                        ((flags >> 24) & 3U) == 1U);"
    ],
    "added": [
      "                            [payload, flags](u32 old_value) {",
      "                                if (flags & (1u << 26))",
      "                                    return old_value + payload;"
    ]
  }
]

# 60bf69e1c81a5dc1464bc7413dce02b4e4d0b51f -> abd6757c20b4b7629f0d6e179999c2d6091a2825
PULLER_CANONICAL_MIGRATION_REVERSE = [
  {
    "at": 0,
    "removed": [
      "#include <chrono>"
    ],
    "added": []
  },
  {
    "at": 36,
    "removed": [
      "#include \"video_core/host1x/host1x.h\""
    ],
    "added": []
  },
  {
    "at": 123,
    "removed": [
      "        // Provenance is published only after the real backend fence callback",
      "        // has committed both guest-visible words successfully.",
      "        registry.RecordGpuSemaphoreValue(",
      "            ticket, address, *device, guest_after);",
      "        registry.RecordGpuSemaphoreValue(",
      "            ticket, *mirror, *mirror_device, logical_after);"
    ],
    "added": []
  },
  {
    "at": 142,
    "removed": [
      "    u32 logical_after = guest_after;"
    ],
    "added": []
  },
  {
    "at": 147,
    "removed": [
      "        logical_after = combine(*shadow);",
      "        if (!registry.SetSemaphoreShadow(",
      "                ticket, *device, logical_after, guest_after))",
      "            return false;"
    ],
    "added": [
      "        return registry.SetSemaphoreShadow(",
      "            ticket, *device, combine(*shadow), guest_after);"
    ]
  },
  {
    "at": 152,
    "removed": [
      "    registry.RecordGpuSemaphoreValue(",
      "        ticket, address, *device, logical_after);"
    ],
    "added": []
  },
  {
    "at": 347,
    "removed": [
      "        // A completed host syncpoint is an already-retired dependency.",
      "        // Draining every Vulkan fence again only serializes unrelated work.",
      "        // Keep the historical full drain for an unresolved Maxwell/NS1",
      "        // acquire; native NS2 was rejected above and retains its own parking",
      "        // contract.",
      "        {",
      "            auto& syncpoints = dma_pusher.system.Host1x().GetSyncpointManager();",
      "            const u32 syncpoint_id =",
      "                static_cast<u32>(regs.fence_action.syncpoint_id.Value());",
      "            if (!syncpoints.IsReadyHost(syncpoint_id, regs.fence_value)) {",
      "                dma_pusher.rasterizer->ReleaseFences();",
      "            }",
      "        }"
    ],
    "added": [
      "        // UNIMPLEMENTED_MSG(\"Channel Scheduling pending.\");",
      "        // WaitFence(regs.fence_action.syncpoint_id, regs.fence_value);",
      "        dma_pusher.rasterizer->ReleaseFences();"
    ]
  },
  {
    "at": 440,
    "removed": [
      "    bool gpu_produced{};"
    ],
    "added": []
  },
  {
    "at": 463,
    "removed": [
      "    bool gpu_produced = false;"
    ],
    "added": []
  },
  {
    "at": 472,
    "removed": [
      "    auto& process_registry =",
      "        Service::Nvidia::Devices::NativeGpuProcessRegistry::Instance();",
      "    const auto process_ticket = ProcessTicket(*channel_ticket);"
    ],
    "added": []
  },
  {
    "at": 476,
    "removed": [
      "            process_registry.ReadSemaphoreShadow(",
      "                process_ticket, *cpu_address, observed)) {"
    ],
    "added": [
      "            Service::Nvidia::Devices::NativeGpuProcessRegistry::Instance()",
      "                .ReadSemaphoreShadow(",
      "                    ProcessTicket(*channel_ticket), *cpu_address, observed)) {"
    ]
  },
  {
    "at": 480,
    "removed": [
      "    gpu_produced = process_registry.IsGpuProducedSemaphoreValue(",
      "        process_ticket, address, *cpu_address, observed);"
    ],
    "added": []
  },
  {
    "at": 483,
    "removed": [
      "    return {observed, *cpu_address, gpu_produced};",
      "}",
      "",
      "// A suspended Ampere acquire is CPU-blocked only when no real backend GPU",
      "// release for the same process/page/word is already in flight. This is the",
      "// generic distinction VI2 needs between \"Present must return so the CPU can",
      "// release it\" and GPU->GPU channel dependencies.",
      "bool Puller::PendingNativeAcquireHasGpuProducer(",
      "    const DmaPusher& dma_pusher) const {",
      "    if (!pending_native_acquire) return false;",
      "#ifdef PS5_NATIVE",
      "    const auto& pending = *pending_native_acquire;",
      "    const auto ticket =",
      "        Service::Nvidia::Devices::NativeGpuChannelRegistry::Instance()",
      "            .CaptureTicket(&dma_pusher.channel_state);",
      "    if (!ticket || ticket->process != pending.process ||",
      "        ticket->generation != pending.process_generation ||",
      "        ticket->channel_generation != pending.channel_generation)",
      "        return false;",
      "    return Service::Nvidia::Devices::NativeGpuProcessRegistry::Instance()",
      "        .HasPendingGpuSemaphoreRelease(",
      "            ProcessTicket(*ticket), pending.address, pending.cpu_address);",
      "#else",
      "    return false;",
      "#endif"
    ],
    "added": [
      "    return {observed, *cpu_address};"
    ]
  },
  {
    "at": 516,
    "removed": [
      "#ifdef PS5_NATIVE",
      "    // ShutdownMainProcess marks the system down before joining the GPU worker.",
      "    // A parked acquire must therefore stop polling before any Vulkan fence",
      "    // drain/readback can strand that join.",
      "    if (dma_pusher.system.IsShuttingDown() || !dma_pusher.system.IsPoweredOn()) {",
      "        return false;",
      "    }",
      "#endif"
    ],
    "added": []
  },
  {
    "at": 541,
    "removed": [
      "    // Native RELEASE callbacks already retire on the fence manager's GPU",
      "    // fence thread. Do not synchronously drain every outstanding fence while",
      "    // polling a parked acquire: the exact semaphore read below stays coherent,",
      "    // and an unfinished release simply leaves this channel parked."
    ],
    "added": [
      "    dma_pusher.rasterizer->ReleaseFences();"
    ]
  },
  {
    "at": 557,
    "removed": [
      "    // GPU-produced semaphore values preserve the submit-time command image.",
      "    // CPU/unknown releases invalidate it before this parked channel resumes.",
      "    dma_pusher.NoteNativeAcquireResolved(observed.gpu_produced);"
    ],
    "added": []
  },
  {
    "at": 630,
    "removed": [
      "        auto& process_registry =",
      "            Service::Nvidia::Devices::NativeGpuProcessRegistry::Instance();",
      "        const auto release_device =",
      "            dma_pusher.memory_manager.GpuToCpuAddress(address, sizeof(u32));",
      "        if (!release_device ||",
      "            !process_registry.BeginGpuSemaphoreRelease(",
      "                process_ticket, address, *release_device)) {",
      "            dma_pusher.FailNativeSubmission(",
      "                \"Ampere SEM_EXECUTE: GPU producer provenance unavailable\");",
      "        }"
    ],
    "added": []
  },
  {
    "at": 642,
    "removed": [
      "             value, backing, mirror, mirror_backing,",
      "             release_device = *release_device] {",
      "                auto& process_registry =",
      "                    Service::Nvidia::Devices::NativeGpuProcessRegistry::Instance();",
      "                SCOPE_EXIT {",
      "                    process_registry.EndGpuSemaphoreRelease(",
      "                        process_ticket, address, release_device);",
      "                };"
    ],
    "added": [
      "             value, backing, mirror, mirror_backing] {"
    ]
  },
  {
    "at": 677,
    "removed": [
      "            process_registry.EndGpuSemaphoreRelease(",
      "                process_ticket, address, *release_device);"
    ],
    "added": []
  },
  {
    "at": 700,
    "removed": [
      "    //",
      "    // Strict native RELEASE writes retire asynchronously on a real backend",
      "    // fence. Forcing ReleaseFences() here serialized the GPU worker on the",
      "    // entire fence queue and could leave ShutdownMainProcess blocked in",
      "    // gpu_thread.Stop(). Read only the exact coherent semaphore; if its",
      "    // producer has not retired yet, park this channel and run other queues."
    ],
    "added": [
      "    dma_pusher.rasterizer->ReleaseFences();"
    ]
  },
  {
    "at": 730,
    "removed": [
      "        return;"
    ],
    "added": []
  },
  {
    "at": 732,
    "removed": [
      "    // Even an acquire already satisfied when parsed can separate a command",
      "    // list submitted before the guest CPU filled its later words. If that",
      "    // value is not proven GPU-produced, invalidate/restart a snapshot read.",
      "    dma_pusher.NoteNativeAcquireResolved(observed.gpu_produced);"
    ],
    "added": []
  },
  {
    "at": 1286,
    "removed": [
      "        auto& process_registry =",
      "            Service::Nvidia::Devices::NativeGpuProcessRegistry::Instance();",
      "        const auto release_device =",
      "            memory->GpuToCpuAddress(address, sizeof(u32));",
      "        if (!release_device ||",
      "            !process_registry.BeginGpuSemaphoreRelease(",
      "                process_ticket, address, *release_device)) {",
      "            pusher.FailNativeSubmission(",
      "                \"Native Compute report GPU producer provenance unavailable\");",
      "        }"
    ],
    "added": []
  },
  {
    "at": 1299,
    "removed": [
      "             mirror_backing, release_device = *release_device] {",
      "                auto& process_registry =",
      "                    Service::Nvidia::Devices::NativeGpuProcessRegistry::Instance();",
      "                SCOPE_EXIT {",
      "                    process_registry.EndGpuSemaphoreRelease(",
      "                        process_ticket, address, release_device);",
      "                };"
    ],
    "added": [
      "             mirror_backing] {"
    ]
  },
  {
    "at": 1343,
    "removed": [
      "            process_registry.EndGpuSemaphoreRelease(",
      "                process_ticket, address, *release_device);"
    ],
    "added": []
  },
  {
    "at": 1361,
    "removed": [
      "        const auto process_ticket = ProcessTicket(*ticket);",
      "        auto& process_registry =",
      "            Service::Nvidia::Devices::NativeGpuProcessRegistry::Instance();",
      "        const auto release_device =",
      "            memory->GpuToCpuAddress(address, sizeof(u32));",
      "        if (!release_device ||",
      "            !process_registry.BeginGpuSemaphoreRelease(",
      "                process_ticket, address, *release_device)) {",
      "            pusher.FailNativeSubmission(",
      "                \"Native Compute timestamp GPU producer provenance unavailable\");",
      "        }"
    ],
    "added": []
  },
  {
    "at": 1374,
    "removed": [
      "                [channel, memory, ticket = *ticket, process_ticket, address, payload,",
      "                 value_backing, timestamp_backing, core = &pusher.system,",
      "                 release_device = *release_device] {",
      "                    auto& process_registry =",
      "                        Service::Nvidia::Devices::NativeGpuProcessRegistry::Instance();",
      "                    SCOPE_EXIT {",
      "                        process_registry.EndGpuSemaphoreRelease(",
      "                            process_ticket, address, release_device);",
      "                    };"
    ],
    "added": [
      "                [channel, memory, ticket = *ticket, address, payload,",
      "                 value_backing, timestamp_backing, core = &pusher.system] {"
    ]
  },
  {
    "at": 1398,
    "removed": [
      "                        const auto device =",
      "                            memory->GpuToCpuAddress(address, sizeof(u32));",
      "                        if (!device) {",
      "                            throw std::runtime_error(",
      "                                \"Native Compute timestamp report lost CPU alias\");",
      "                        }",
      "                        Service::Nvidia::Devices::NativeGpuProcessRegistry::",
      "                            Instance().RecordGpuSemaphoreValue(",
      "                                process_ticket, address, *device, payload);"
    ],
    "added": []
  },
  {
    "at": 1416,
    "removed": [
      "            process_registry.EndGpuSemaphoreRelease(",
      "                process_ticket, address, *release_device);"
    ],
    "added": []
  },
  {
    "at": 1489,
    "removed": [
      "        auto& process_registry =",
      "            Service::Nvidia::Devices::NativeGpuProcessRegistry::Instance();",
      "        const auto release_device =",
      "            pusher.memory_manager.GpuToCpuAddress(addr, sizeof(u32));",
      "        if (!release_device ||",
      "            !process_registry.BeginGpuSemaphoreRelease(",
      "                process_ticket, addr, *release_device))",
      "            return false;"
    ],
    "added": []
  },
  {
    "at": 1499,
    "removed": [
      "             flags, backing, mirror, mirror_backing,",
      "             release_device = *release_device] {",
      "                auto& process_registry =",
      "                    Service::Nvidia::Devices::NativeGpuProcessRegistry::Instance();",
      "                SCOPE_EXIT {",
      "                    process_registry.EndGpuSemaphoreRelease(",
      "                        process_ticket, addr, release_device);",
      "                };"
    ],
    "added": [
      "             flags, backing, mirror, mirror_backing] {"
    ]
  },
  {
    "at": 1550,
    "removed": [
      "            })) {",
      "            process_registry.EndGpuSemaphoreRelease(",
      "                process_ticket, addr, *release_device);",
      "            return false;",
      "        }"
    ],
    "added": [
      "            })) return false;"
    ]
  }
]

assert git_blob(DMA_FROZEN) == "2417659f09fb0c0a0d7f5c1d95e1fa10e0e04138"
DMA = replay_exact_hunks(DMA_FROZEN, DMA_ARCHIVED_BACKPORT_HUNKS)
assert git_blob(DMA) == "2c0ba007ef1fa45d5ffa3ced0a3e881c4ad433d1"

# Restore the reviewed shared host/native Puller and combined draw successor
# only on the historical audit copy. Both complete blobs remain sealed.
# Authenticated complete Puller successor: split GPFIFO FIFO, Turing failure
# cause and 3D/Compute shared-bank/high-register routing. Reverse only this
# exact current C++ blob before comparing the frozen historic G20 oracle.
PULLER_20261211_MME_SUCCESSOR_REVERSE = [
  {
    "at": 22,
    "removed": [
      "#include <string_view>"
    ],
    "added": []
  },
  {
    "at": 1034,
    "removed": [
      "        } else if (method != native_macro_method && method != native_macro_method + 1u) {",
      "            // A non-incrementing GPFIFO packet can be split across DMA entries.",
      "            // Its next chunk repeats the trigger method, not MME_DATA (+1).",
      "            // Both are continuations of this already-started invocation.",
      "            fail(\"macro FIFO continuation method mismatch\");"
    ],
    "added": [
      "        } else if (method!=native_macro_method+1u) {",
      "            fail(\"macro FIFO must continue on next method\");"
    ]
  },
  {
    "at": 1122,
    "removed": [],
    "added": [
      "        native_macro_method=0;",
      "        native_parameters.clear();"
    ]
  },
  {
    "at": 1123,
    "removed": [
      "            // The PS5 crash path must retain the FIRST interpreter rejection.",
      "            // A generic error loses whether the failure was a FIFO underflow,",
      "            // MME register read, invalid opcode, or unsupported method. This",
      "            // message is bounded, emitted only on the already-fatal path and",
      "            // contains no guest instructions, addresses or parameter values.",
      "            const std::string_view cause =",
      "                bad_read ? std::string_view{\"invalid guest MME register read\"}",
      "                         : outcome.error.empty()",
      "                               ? std::string_view{\"unspecified MME rejection\"}",
      "                               : outcome.error;",
      "            std::array<char, 256> detail{};",
      "            std::snprintf(detail.data(), detail.size(),",
      "                          \"native MME interpreter or register access failure: \"",
      "                          \"cause=%.*s macro=0x%x pc=0x%x consumed=%zu/%zu\",",
      "                          static_cast<int>((std::min)(cause.size(), std::size_t{96})),",
      "                          cause.data(), native_macro_method, outcome.pc,",
      "                          outcome.consumed, native_parameters.size());",
      "            fail(detail.data());"
    ],
    "added": [
      "            fail(\"native MME interpreter or register access failure\");"
    ]
  },
  {
    "at": 1143,
    "removed": [
      "        native_macro_method=0;",
      "        native_parameters.clear();"
    ],
    "added": []
  },
  {
    "at": 1169,
    "removed": [
      "    // NX2 uses the graphics MME code/position RAM for Compute until the",
      "    // guest explicitly selects a Compute upload via 0x45/0x47. Do not",
      "    // manufacture an empty Compute macro bank for a 3D-shared invocation.",
      "    // The chosen bank remains channel-local and both share the same DRAM.",
      "    if ((method == 0x45 || method == 0x47) && !native_compute)"
    ],
    "added": [
      "    if (!native_compute)"
    ]
  },
  {
    "at": 1175,
    "removed": [
      "    if (!native_compute && !native_3d)",
      "        native_3d = std::make_unique<Tegra::NativeAmpereMacroState>(&native_mme_dram);",
      "    auto* const compute_macro = native_compute ? native_compute.get() : native_3d.get();"
    ],
    "added": []
  },
  {
    "at": 1190,
    "removed": [
      "            if (values.size() != 1 || !compute_macro->SetCodePointer(values[0]))"
    ],
    "added": [
      "            if (values.size() != 1 || !native_compute->SetCodePointer(values[0]))"
    ]
  },
  {
    "at": 1194,
    "removed": [
      "                if (!compute_macro->PushCode(value)) {"
    ],
    "added": [
      "                if (!native_compute->PushCode(value)) {"
    ]
  },
  {
    "at": 1199,
    "removed": [
      "            if (values.size() != 1 || !compute_macro->SetPositionPointer(values[0]))"
    ],
    "added": [
      "            if (values.size() != 1 || !native_compute->SetPositionPointer(values[0]))"
    ]
  },
  {
    "at": 1203,
    "removed": [
      "                if (!compute_macro->BindPosition(value)) {"
    ],
    "added": [
      "                if (!native_compute->BindPosition(value)) {"
    ]
  },
  {
    "at": 1221,
    "removed": [
      "        } else if (method != native_compute_macro_method &&",
      "                   method != native_compute_macro_method + 1u) {",
      "            // Non-incrementing split GPFIFO payloads retain the same method;",
      "            // incremental parameter packets use the following MME_DATA method.",
      "            fail(\"compute MME FIFO continuation method mismatch\");"
    ],
    "added": [
      "        } else if (method != native_compute_macro_method + 1u) {",
      "            fail(\"compute MME FIFO did not continue on argument method\");"
    ]
  },
  {
    "at": 1241,
    "removed": [
      "        static_assert(Tegra::Engines::KeplerCompute::Regs::NUM_REGS ==",
      "                          NativeComputeLegacyEnd,",
      "                      \"Native Compute upper method window must not alter NS1 Kepler ABI\");"
    ],
    "added": []
  },
  {
    "at": 1245,
    "removed": [
      "            if (index >= NativeComputeRegisterEnd) {"
    ],
    "added": [
      "            if (index >= Tegra::Engines::KeplerCompute::Regs::NUM_REGS) {"
    ]
  },
  {
    "at": 1249,
    "removed": [
      "            if (index >= NativeComputeLegacyEnd)",
      "                return native_compute_upper_registers[index - NativeComputeLegacyEnd];"
    ],
    "added": []
  },
  {
    "at": 1254,
    "removed": [
      "            return !invalid_compute_register_read && reg < NativeComputeRegisterEnd;"
    ],
    "added": [
      "            return !invalid_compute_register_read &&",
      "                   reg < 0xe00 &&",
      "                   reg < Tegra::Engines::KeplerCompute::Regs::NUM_REGS;"
    ]
  },
  {
    "at": 1261,
    "removed": [
      "                if (reg >= NativeComputeLegacyEnd)",
      "                    native_compute_upper_registers[reg - NativeComputeLegacyEnd] = value;",
      "                else",
      "                    engine.regs.reg_array[reg] = value;"
    ],
    "added": [
      "                engine.regs.reg_array[reg] = value;"
    ]
  },
  {
    "at": 1275,
    "removed": [
      "            result = compute_macro->ExecuteStaged("
    ],
    "added": [
      "            result = native_compute->ExecuteStaged("
    ]
  },
  {
    "at": 1295,
    "removed": [
      "    if (method >= NativeComputeRegisterEnd) {"
    ],
    "added": [
      "    if (method >= Tegra::Engines::KeplerCompute::Regs::NUM_REGS) {"
    ]
  },
  {
    "at": 1304,
    "removed": [
      "        if (!values.empty()) {",
      "            if (method >= NativeComputeLegacyEnd)",
      "                native_compute_upper_registers[method - NativeComputeLegacyEnd] = values.back();",
      "            else",
      "                engine.regs.reg_array[method] = values.back();",
      "        }"
    ],
    "added": [
      "        if (!values.empty())",
      "            engine.regs.reg_array[method] = values.back();"
    ]
  }
]

PULLER_SHARED_COMBINED_REVERSE = [
  {
    "at": 7,
    "removed": [
      "#include \"gpu_failure.h\""
    ],
    "added": [
      "#ifdef PS5_NATIVE",
      "#include \"gpu_failure.h\"",
      "#endif"
    ]
  },
  {
    "at": 38,
    "removed": [
      "#include \"video_core/native_combined_draw.h\""
    ],
    "added": []
  },
  {
    "at": 337,
    "removed": [],
    "added": [
      "#ifdef PS5_NATIVE"
    ]
  },
  {
    "at": 344,
    "removed": [],
    "added": [
      "#endif"
    ]
  },
  {
    "at": 359,
    "removed": [],
    "added": [
      "#ifdef PS5_NATIVE"
    ]
  },
  {
    "at": 371,
    "removed": [],
    "added": [
      "#endif"
    ]
  },
  {
    "at": 374,
    "removed": [],
    "added": [
      "#ifdef PS5_NATIVE"
    ]
  },
  {
    "at": 378,
    "removed": [],
    "added": [
      "#endif"
    ]
  },
  {
    "at": 467,
    "removed": [],
    "added": [
      "#ifdef PS5_NATIVE"
    ]
  },
  {
    "at": 484,
    "removed": [],
    "added": [
      "#endif"
    ]
  },
  {
    "at": 494,
    "removed": [],
    "added": [
      "#ifdef PS5_NATIVE"
    ]
  },
  {
    "at": 505,
    "removed": [],
    "added": [
      "#else",
      "    return false;",
      "#endif"
    ]
  },
  {
    "at": 513,
    "removed": [],
    "added": [
      "#ifdef PS5_NATIVE"
    ]
  },
  {
    "at": 519,
    "removed": [
      "    const auto& pending = *pending_native_acquire;"
    ],
    "added": [
      "#endif",
      "    const auto& pending = *pending_native_acquire;",
      "#ifdef PS5_NATIVE"
    ]
  },
  {
    "at": 529,
    "removed": [],
    "added": [
      "#endif"
    ]
  },
  {
    "at": 534,
    "removed": [],
    "added": [
      "#ifdef PS5_NATIVE"
    ]
  },
  {
    "at": 547,
    "removed": [],
    "added": [
      "#endif"
    ]
  },
  {
    "at": 563,
    "removed": [],
    "added": [
      "#ifdef PS5_NATIVE"
    ]
  },
  {
    "at": 566,
    "removed": [],
    "added": [
      "#endif"
    ]
  },
  {
    "at": 574,
    "removed": [
      "// QMD3 completion. Every native write requires a real backend fence."
    ],
    "added": [
      "// QMD3 completion. On PS5 native, every write requires a real backend fence;",
      "// the non-PS5 host fallback retains the pre-existing generic policy."
    ]
  },
  {
    "at": 623,
    "removed": [],
    "added": [
      "#ifdef PS5_NATIVE"
    ]
  },
  {
    "at": 629,
    "removed": [],
    "added": [
      "#else",
      "        pusher.rasterizer->SignalFence(std::move(completion));",
      "        return true;",
      "#endif"
    ]
  },
  {
    "at": 662,
    "removed": [],
    "added": [
      "#ifdef PS5_NATIVE"
    ]
  },
  {
    "at": 739,
    "removed": [],
    "added": [
      "#else",
      "        // Desktop/NS1 legacy QueryCache semantics remain unchanged.",
      "        dma_pusher.rasterizer->Query(",
      "            address, VideoCommon::QueryType::Payload,",
      "            VideoCommon::QueryPropertiesFlags::IsAFence, value, 0);",
      "#endif"
    ]
  },
  {
    "at": 757,
    "removed": [],
    "added": [
      "#ifdef PS5_NATIVE"
    ]
  },
  {
    "at": 788,
    "removed": [
      "    const auto observed = ReadCoherentNativeSemaphore(dma_pusher, address);"
    ],
    "added": [
      "#endif",
      "    const auto observed = ReadCoherentNativeSemaphore(dma_pusher, address);",
      "#ifdef PS5_NATIVE"
    ]
  },
  {
    "at": 793,
    "removed": [],
    "added": [
      "#endif"
    ]
  },
  {
    "at": 801,
    "removed": [],
    "added": [
      "#ifdef PS5_NATIVE"
    ]
  },
  {
    "at": 806,
    "removed": [],
    "added": [
      "#else",
      "        pending_native_acquire = PendingNativeAcquire{",
      "            address, value, operation, observed.cpu_address};",
      "#endif"
    ]
  },
  {
    "at": 959,
    "removed": [
      "    // All authenticated C797 register writes, including the MME commit",
      "    // stream, share the same final draw trigger. These six registers are",
      "    // padding in the legacy Maxwell register layout; only the B/count",
      "    // method executes a draw. Ordinary NS1 never reaches this owner.",
      "    const auto write_native_register = [&](u32 addr, u32 value, bool final) {",
      "        engine.CallMethod(pusher.system, addr, value, final);",
      "        using Combined = Tegra::NativeCombinedDraw;",
      "        if (!Combined::IsTrigger(addr)) return;",
      "        const auto& regs = engine.regs;",
      "        const auto& words = regs.reg_array;",
      "        const auto draw = Combined::Decode(",
      "            addr, words[Combined::ControlA], words[Combined::ControlB],",
      "            words[addr - 1], words[addr],",
      "            regs.global_base_vertex_index, regs.global_base_instance_index);",
      "        if (!draw.valid) {",
      "            fail(\"unsupported native combined draw control\");",
      "            return;",
      "        }",
      "        auto& manager = engine.draw_manager;",
      "        manager.DrawDeferred(engine);",
      "        auto& state = manager.draw_state;",
      "        state.draw_mode = Tegra::Engines::Maxwell3D::DrawManager::DrawMode::General;",
      "        state.instance_count = 0;",
      "        state.draw_indexed = false;",
      "        if (!draw.count || !draw.instances) return;",
      "        const auto topology =",
      "            static_cast<Tegra::Engines::Maxwell3D::Regs::PrimitiveTopology>(draw.topology);",
      "        if (draw.indexed) {",
      "            manager.DrawIndex(engine, topology, draw.first, draw.count,",
      "                              draw.base_vertex, draw.base_instance, draw.instances);",
      "        } else {",
      "            manager.DrawArray(engine, topology, draw.first, draw.count,",
      "                              draw.base_instance, draw.instances);",
      "        }",
      "    };"
    ],
    "added": []
  },
  {
    "at": 1057,
    "removed": [
      "            write_native_register(addr, value, true);"
    ],
    "added": [
      "            engine.CallMethod(pusher.system, addr, value, true);"
    ]
  },
  {
    "at": 1136,
    "removed": [
      "        write_native_register(method,values[i],last && i+1==values.size());"
    ],
    "added": [
      "        engine.CallMethod(pusher.system,method,values[i],last && i+1==values.size());"
    ]
  }
]

# The 12 Dec 2026 TU104/MME shipping successor is authenticated by its WHOLE
# vendor blob before replaying these exact reverse hunks. The output must match
# the reviewed 11 Dec precursor byte-for-byte, then pass every existing G20
# historical reconstruction. Unknown successors fail closed.
PULLER_20261212_SOURCE_REVERSE = [
  {
    "at": 32,
    "removed": [
      "#include <unordered_map>"
    ],
    "added": []
  },
  {
    "at": 1026,
    "removed": [
      "    // One C797 code/position RAM owner for BOTH GPFIFO uploads and method",
      "    // writes emitted by a guest MME macro. Upstream Maxwell3D::ProcessMethodCall",
      "    // dispatches those writes through its native macro owner, not the NS1",
      "    // Maxwell uploader. Keep shadow replay and visible cursor increments.",
      "    const auto upload_native = [&](u32 address, u32 raw) {",
      "        using Shadow = Tegra::Engines::Maxwell3D::Regs::ShadowRamControl;",
      "        const auto mode = engine.shadow_state.shadow_ram_control;",
      "        u32 value = raw;",
      "        if (mode == Shadow::Track || mode == Shadow::TrackWithFilter)",
      "            engine.shadow_state.reg_array[address] = raw;",
      "        else if (mode == Shadow::Replay)",
      "            value = engine.shadow_state.reg_array[address];",
      "        engine.regs.reg_array[address] = value;",
      "",
      "        if (address == MAXWELL3D_REG_INDEX(load_mme.instruction_ptr)) {",
      "            if (!native_3d->SetCodePointer(value))"
    ],
    "added": [
      "    if (!native_macro_method) {",
      "        if (method==MAXWELL3D_REG_INDEX(load_mme.instruction_ptr)) {",
      "            if (values.size()!=1 || !native_3d->SetCodePointer(values[0]))"
    ]
  },
  {
    "at": 1043,
    "removed": [
      "        } else if (address == MAXWELL3D_REG_INDEX(load_mme.instruction)) {",
      "            if (!native_3d->PushCode(value))",
      "                fail(\"native MME upload outside code RAM\");",
      "            // The TU104 uploader advances its private code-word cursor, not",
      "            // LOAD_MME_INSTRUCTION_PTR. Lichii/Eglantine Maxwell3D::ProcessMethodCall",
      "            // leaves the register at the last guest-supplied instruction index.",
      "            // An MME_READ of this register must see that same indexed value.",
      "        } else if (address == MAXWELL3D_REG_INDEX(load_mme.start_address_ptr)) {",
      "            if (!native_3d->SetPositionPointer(value))"
    ],
    "added": [
      "            return;",
      "        }",
      "        if (method==MAXWELL3D_REG_INDEX(load_mme.instruction)) {",
      "            for (u32 value:values)",
      "                if (!native_3d->PushCode(value)) {",
      "                    fail(\"native MME upload outside code RAM\");",
      "                    return;",
      "                }",
      "            return;",
      "        }",
      "        if (method==MAXWELL3D_REG_INDEX(load_mme.start_address_ptr)) {",
      "            if (values.size()!=1 || !native_3d->SetPositionPointer(values[0]))"
    ]
  },
  {
    "at": 1053,
    "removed": [
      "        } else if (address == MAXWELL3D_REG_INDEX(load_mme.start_address)) {",
      "            if (!native_3d->BindPosition(value))",
      "                fail(\"invalid 96-bit macro entry\");",
      "            ++engine.regs.reg_array[MAXWELL3D_REG_INDEX(load_mme.start_address_ptr)];"
    ],
    "added": [
      "            return;",
      "        }",
      "        if (method==MAXWELL3D_REG_INDEX(load_mme.start_address)) {",
      "            for (u32 value:values)",
      "                if (!native_3d->BindPosition(value)) {",
      "                    fail(\"invalid 96-bit macro entry\");",
      "                    return;",
      "                }",
      "            return;"
    ]
  },
  {
    "at": 1058,
    "removed": [
      "    };",
      "    if (!native_macro_method &&",
      "        method >= MAXWELL3D_REG_INDEX(load_mme.instruction_ptr) &&",
      "        method <= MAXWELL3D_REG_INDEX(load_mme.start_address)) {",
      "        // GPFIFO non-incrementing packets may repeat a pointer register.",
      "        // Lichii Maxwell3D::CallMultiMethod forwards every argument through",
      "        // CallMethod, so each guest-selected upload cursor takes effect in",
      "        // sequence; the final register readback is the last written value.",
      "        for (u32 raw : values)",
      "            upload_native(method, raw);",
      "        return;"
    ],
    "added": []
  },
  {
    "at": 1081,
    "removed": [],
    "added": [
      "        } else if (method != native_macro_method && method != native_macro_method + 1u) {",
      "            // A non-incrementing GPFIFO packet can be split across DMA entries.",
      "            // Its next chunk repeats the trigger method, not MME_DATA (+1).",
      "            // Both are continuations of this already-started invocation.",
      "            fail(\"macro FIFO continuation method mismatch\");",
      "            return;"
    ]
  },
  {
    "at": 1082,
    "removed": [
      "        // Maxwell3D::ProcessMacro upstream keeps the first trigger as the",
      "        // active program while ALL later 0xe00..0xfff writes are its FIFO,",
      "        // including packets addressed to another macro pair. The last-call",
      "        // boundary, not the continuation method number, ends that invocation."
    ],
    "added": []
  },
  {
    "at": 1096,
    "removed": [
      "            // Native C797 exposes 0xe00..0xfff as macro invocation",
      "            // methods, not ordinary readable registers. As in Lichii",
      "            // and Eglantine, MME_READ of that window yields zero rather",
      "            // than aborting the current guest macro. Keep the explicit",
      "            // out-of-range fault beyond the 0x1000 native method space.",
      "            if (addr >= 0x1000) {"
    ],
    "added": [
      "            if (addr>=Tegra::Engines::Maxwell3D::Regs::NUM_REGS) {"
    ]
  },
  {
    "at": 1105,
    "removed": [
      "            if (addr >= Tegra::Engines::Maxwell3D::Regs::NUM_REGS)",
      "                return 0;"
    ],
    "added": []
  },
  {
    "at": 1109,
    "removed": [
      "        u32 rejected_emitted_method = ~u32{0};",
      "        const auto allowed = [&](u32 addr, u32) {"
    ],
    "added": [
      "        const auto allowed = [](u32 addr, u32) {"
    ]
  },
  {
    "at": 1115,
    "removed": [
      "            const bool valid = addr < Tegra::Engines::Maxwell3D::Regs::NUM_REGS;",
      "            if (!valid) rejected_emitted_method = addr;",
      "            return valid;"
    ],
    "added": [
      "            return addr < Tegra::Engines::Maxwell3D::Regs::NUM_REGS;"
    ]
  },
  {
    "at": 1120,
    "removed": [
      "            if (addr >= MAXWELL3D_REG_INDEX(load_mme.instruction_ptr) &&",
      "                addr <= MAXWELL3D_REG_INDEX(load_mme.start_address)) {",
      "                // Commit validated MME-generated uploads to the same TU104",
      "                // code/position RAM as direct GPFIFO uploads. The legacy",
      "                // Maxwell3D::CallMethod would update only NS1 macro state.",
      "                upload_native(addr, value);",
      "            } else {",
      "                write_native_register(addr, value, true);",
      "            }"
    ],
    "added": [
      "            write_native_register(addr, value, true);"
    ]
  },
  {
    "at": 1130,
    "removed": [
      "        // The TU104 interpreter reports any failed emit callback as",
      "        // \"unsupported emitted method\", whether the rejected operation",
      "        // was a method address or a guest DMA transfer. Preserve its",
      "        // already-fatal one-line receipt but identify the first DMA fault",
      "        // without exposing guest addresses or dumping macro code.",
      "        const char* native_dma_rejection = nullptr;"
    ],
    "added": []
  },
  {
    "at": 1139,
    "removed": [
      "                const auto& staged_read, const auto& before_dram_write) -> bool {"
    ],
    "added": [
      "                const auto& staged_read) -> bool {"
    ]
  },
  {
    "at": 1154,
    "removed": [
      "                // Lichii/Eglantine cap TU104 MME_DMA_READ transfer size",
      "                // at 0x1000 words even when the guest writes a larger count.",
      "                // The native macro's initial parameters and DMA-loaded",
      "                // words share a vector but not the *input argument* limit.",
      "                // Lichii/Eglantine cap EACH DMA at 0x1000 words; a caller",
      "                // with even one original parameter must still be able to",
      "                // append all 0x1000 words. Bound only aggregate memory.",
      ""
    ],
    "added": [
      "                if (count > Tegra::NativeAmpereMacroState::MaxFifo)",
      "                    return false;"
    ]
  },
  {
    "at": 1165,
    "removed": [
      "                const std::size_t words =",
      "                    (std::min)(std::size_t{count},",
      "                               Tegra::NativeAmpereMacroState::MaxFifo);"
    ],
    "added": [
      "                const std::size_t words = count;"
    ]
  },
  {
    "at": 1170,
    "removed": [
      "                if (address == DmaReadFifoed &&",
      "                    (fifo.size() > Tegra::NativeAmpereMacroState::MaxDynamicFifo ||",
      "                     words > Tegra::NativeAmpereMacroState::MaxDynamicFifo - fifo.size())) {",
      "                    native_dma_rejection = \"MME DMA load FIFO exhausted\";"
    ],
    "added": [
      "                if (address == DmaReadFifoed) {",
      "                    if (words > Tegra::NativeAmpereMacroState::MaxFifo - fifo.size())",
      "                        return false;",
      "                } else if (ram > dram.size() || words > dram.size() - ram) {"
    ]
  },
  {
    "at": 1176,
    "removed": [
      "                // TU104 MME_DMA_READ writes only in-range DRAM words. Lichii",
      "                // and Eglantine ignore the tail past 0xc00 instead of",
      "                // terminating the macro; the FIFOED variant still has its",
      "                // independent, strict bounded FIFO admission above."
    ],
    "added": []
  },
  {
    "at": 1182,
    "removed": [
      "                if (!pusher.memory_manager.IsFullyMappedRange(source, bytes)) {",
      "                    native_dma_rejection = \"MME DMA guest range unmapped\";"
    ],
    "added": [
      "                if (!pusher.memory_manager.IsFullyMappedRange(source, bytes))"
    ]
  },
  {
    "at": 1185,
    "removed": [
      "                }"
    ],
    "added": []
  },
  {
    "at": 1191,
    "removed": [
      "                if (!pusher.memory_manager.IsFullyMappedRange(source, bytes)) {",
      "                    native_dma_rejection = \"MME DMA guest mapping changed\";"
    ],
    "added": [
      "                if (!pusher.memory_manager.IsFullyMappedRange(source, bytes))"
    ]
  },
  {
    "at": 1194,
    "removed": [
      "                }"
    ],
    "added": []
  },
  {
    "at": 1197,
    "removed": [
      "                } else if (ram < dram.size()) {",
      "                    // DMA_READ changes DRAM; FIFOED modifies only the load FIFO.",
      "                    // Snapshot after the guest span is authenticated but before",
      "                    // the first RAM write, preserving rollback on late failure.",
      "                    before_dram_write();",
      "                    // Clip at the DRAM boundary without ever forming an",
      "                    // out-of-range iterator or wrapping a guest u32 cursor.",
      "                    // ReadBlock above still authenticates the full GPU span",
      "                    // and flushes its cache-backed contents before copying.",
      "                    std::copy_n(data.begin(), (std::min)(words, dram.size() - ram),",
      "                                dram.begin() + ram);"
    ],
    "added": [
      "                } else {",
      "                    std::copy_n(data.begin(), words, dram.begin() + ram);"
    ]
  },
  {
    "at": 1211,
    "removed": [
      "        // MME register reads must observe the value that Maxwell3D will",
      "        // actually publish. Shadow RAM Replay replaces an emitted argument",
      "        // with the previously tracked register, including the DMA address,",
      "        // word count, and any register read later in the same macro.",
      "        // Reconstruct tracked shadow writes lazily only if Replay is used:",
      "        // the normal Track/Passthrough hot path allocates no second map.",
      "        using ShadowMode = Tegra::Engines::Maxwell3D::Regs::ShadowRamControl;",
      "        constexpr u32 ShadowControlMethod = MAXWELL3D_REG_INDEX(shadow_ram_control);",
      "        const ShadowMode initial_shadow_mode = engine.shadow_state.shadow_ram_control;",
      "        ShadowMode staged_shadow_mode = initial_shadow_mode;",
      "        std::unordered_map<u32, u32> staged_shadow_ram;",
      "        bool shadow_replay_materialized = false;",
      "        const auto project_shadow_value =",
      "            [&](u32 address, u32 value,",
      "                std::span<const std::pair<u32, u32>> preceding) -> u32 {",
      "                if (staged_shadow_mode == ShadowMode::Replay &&",
      "                    !shadow_replay_materialized) {",
      "                    ShadowMode earlier_mode = initial_shadow_mode;",
      "                    for (const auto& [reg, raw] : preceding) {",
      "                        if (earlier_mode == ShadowMode::Track ||",
      "                            earlier_mode == ShadowMode::TrackWithFilter)",
      "                            staged_shadow_ram[reg] = raw;",
      "                        if (reg == ShadowControlMethod)",
      "                            earlier_mode = static_cast<ShadowMode>(raw);",
      "                    }",
      "                    shadow_replay_materialized = true;",
      "                }",
      "                u32 applied = value;",
      "                if (staged_shadow_mode == ShadowMode::Replay) {",
      "                    const auto found = staged_shadow_ram.find(address);",
      "                    applied = found == staged_shadow_ram.end()",
      "                                  ? engine.shadow_state.reg_array[address]",
      "                                  : found->second;",
      "                } else if (shadow_replay_materialized &&",
      "                           (staged_shadow_mode == ShadowMode::Track ||",
      "                            staged_shadow_mode == ShadowMode::TrackWithFilter)) {",
      "                    staged_shadow_ram[address] = value;",
      "                }",
      "                // ProcessMethodCall uses the non-shadow argument here, even",
      "                // if the old mode replayed this control register's value.",
      "                if (address == ShadowControlMethod)",
      "                    staged_shadow_mode = static_cast<ShadowMode>(value);",
      "                return applied;",
      "            };"
    ],
    "added": []
  },
  {
    "at": 1260,
    "removed": [
      "                [&] { return !bad_read; }, project_shadow_value);"
    ],
    "added": [
      "                [&] { return !bad_read; });"
    ]
  },
  {
    "at": 1275,
    "removed": [
      "                         : native_dma_rejection",
      "                               ? std::string_view{native_dma_rejection}"
    ],
    "added": []
  },
  {
    "at": 1281,
    "removed": [
      "            const int written = std::snprintf(",
      "                detail.data(), detail.size(),",
      "                \"native MME interpreter or register access failure: \"",
      "                \"cause=%.*s macro=0x%x pc=0x%x consumed=%zu/%zu\",",
      "                static_cast<int>((std::min)(cause.size(), std::size_t{96})),",
      "                cause.data(), native_macro_method, outcome.pc,",
      "                outcome.consumed, native_parameters.size());",
      "            // Only on a rejected GPU-method output: report its register",
      "            // index once in the existing fatal message. The invoked macro",
      "            // number (e.g. 0xe18) is NOT necessarily the emitted method.",
      "            // No instruction words or guest memory contents are logged.",
      "            if (rejected_emitted_method != ~u32{0} && written >= 0 &&",
      "                static_cast<std::size_t>(written) < detail.size()) {",
      "                std::snprintf(detail.data() + written, detail.size() - written,",
      "                              \" emitted=0x%x\", rejected_emitted_method);",
      "            }"
    ],
    "added": [
      "            std::snprintf(detail.data(), detail.size(),",
      "                          \"native MME interpreter or register access failure: \"",
      "                          \"cause=%.*s macro=0x%x pc=0x%x consumed=%zu/%zu\",",
      "                          static_cast<int>((std::min)(cause.size(), std::size_t{96})),",
      "                          cause.data(), native_macro_method, outcome.pc,",
      "                          outcome.consumed, native_parameters.size());"
    ]
  },
  {
    "at": 1330,
    "removed": [
      "    // Uploads issued by the Compute MME itself can first select the",
      "    // Compute-only TU104 bank, just like direct GPFIFO writes. Lichii's",
      "    // ProcessNativeMethod switches the active macro owner on 0x45/0x47.",
      "    const auto select_compute_upload_bank = [&]() -> Tegra::NativeAmpereMacroState* {",
      "        if (!native_compute) {",
      "            const auto banks = Service::Nvidia::Devices::NativeGpuChannelRegistry::Instance()",
      "                                   .AcquireNativeMacroBanks(&pusher.channel_state);",
      "            if (!banks)",
      "                pusher.FailNativeSubmission(\"Native Compute process code bank unavailable\");",
      "            native_compute = std::make_unique<Tegra::NativeAmpereMacroState>(",
      "                &native_mme_dram, banks->compute);",
      "        }",
      "        return native_compute.get();",
      "    };",
      "    if (method == 0x45 || method == 0x47)",
      "        select_compute_upload_bank();"
    ],
    "added": [
      "    if ((method == 0x45 || method == 0x47) && !native_compute) {",
      "        const auto banks = Service::Nvidia::Devices::NativeGpuChannelRegistry::Instance()",
      "                               .AcquireNativeMacroBanks(&pusher.channel_state);",
      "        if (!banks)",
      "            pusher.FailNativeSubmission(\"Native Compute process code bank unavailable\");",
      "        native_compute = std::make_unique<Tegra::NativeAmpereMacroState>(",
      "            &native_mme_dram, banks->compute);",
      "    }"
    ]
  },
  {
    "at": 1365,
    "removed": [
      "    // Publish native Compute uploads through the SAME owner whether",
      "    // they arrive from the GPFIFO or from a staged MME-generated method.",
      "    // The Kepler NS1 CallMethod must never receive TU104 code words.",
      "    const auto upload_native = [&](u32 reg, u32 value) {",
      "        auto* const bank = (reg == 0x45 || reg == 0x47)",
      "                               ? select_compute_upload_bank()",
      "                               : (native_compute ? native_compute.get() : native_3d.get());",
      "        if (reg == 0x45) {",
      "            if (!bank->SetCodePointer(value))"
    ],
    "added": [
      "    if (!native_compute_macro_method && method >= 0x45 && method <= 0x48) {",
      "        if (method == 0x45) {",
      "            if (values.size() != 1 || !compute_macro->SetCodePointer(values[0]))"
    ]
  },
  {
    "at": 1375,
    "removed": [
      "        } else if (reg == 0x46) {",
      "            if (!bank->PushCode(value))",
      "                fail(\"compute MME upload exceeded code RAM\");",
      "        } else if (reg == 0x47) {",
      "            if (!bank->SetPositionPointer(value))"
    ],
    "added": [
      "        } else if (method == 0x46) {",
      "            for (u32 value : values)",
      "                if (!compute_macro->PushCode(value)) {",
      "                    fail(\"compute MME upload exceeded code RAM\");",
      "                    break;",
      "                }",
      "        } else if (method == 0x47) {",
      "            if (values.size() != 1 || !compute_macro->SetPositionPointer(values[0]))"
    ]
  },
  {
    "at": 1381,
    "removed": [
      "        } else if (reg == 0x48) {",
      "            if (!bank->BindPosition(value, false))",
      "                fail(\"compute MME entry not uploaded\");"
    ],
    "added": [
      "        } else {",
      "            for (u32 value : values)",
      "                if (!compute_macro->BindPosition(value)) {",
      "                    fail(\"compute MME entry not uploaded\");",
      "                    break;",
      "                }"
    ]
  },
  {
    "at": 1385,
    "removed": [
      "        pusher.channel_state.payload->kepler_compute.regs.reg_array[reg] = value;",
      "    };",
      "    if (!native_compute_macro_method && method >= 0x45 && method <= 0x48) {",
      "        // As in Lichii KeplerCompute::CallMultiMethod, a non-incrementing",
      "        // GPFIFO packet can write the same MME upload pointer repeatedly.",
      "        // Replay each guest word rather than retiring a valid GPU channel.",
      "        for (u32 value : values)",
      "            upload_native(method, value);"
    ],
    "added": []
  },
  {
    "at": 1406,
    "removed": [],
    "added": [
      "        } else if (method != native_compute_macro_method &&",
      "                   method != native_compute_macro_method + 1u) {",
      "            // Non-incrementing split GPFIFO payloads retain the same method;",
      "            // incremental parameter packets use the following MME_DATA method.",
      "            fail(\"compute MME FIFO continuation method mismatch\");",
      "            return;"
    ]
  },
  {
    "at": 1407,
    "removed": [
      "        // As for C797, C7C0 macro FIFO continuations may target any",
      "        // 0xe00..0xfff method. Preserve the initial program/position until",
      "        // the final packet; do not reinterpret a continuation as a new call."
    ],
    "added": []
  },
  {
    "at": 1426,
    "removed": [
      "        // C7C0's native register array in Lichii/Eglantine has 0x1000",
      "        // entries. Macro invocation methods 0xe00..0xfff are handled",
      "        // before any register publication and therefore read as zero;",
      "        // they are NOT ordinary writable methods. Reject only an actual",
      "        // out-of-range MME_READ (>= 0x1000), keeping emitted methods",
      "        // constrained to the separate 0x000..0xdff window below.",
      "        constexpr u32 NativeComputeReadRegisterEnd = 0x1000;"
    ],
    "added": []
  },
  {
    "at": 1434,
    "removed": [
      "            if (index >= NativeComputeReadRegisterEnd) {"
    ],
    "added": [
      "            if (index >= NativeComputeRegisterEnd) {"
    ]
  },
  {
    "at": 1438,
    "removed": [
      "            if (index >= NativeComputeRegisterEnd)",
      "                return 0;"
    ],
    "added": []
  },
  {
    "at": 1449,
    "removed": [
      "                // The native PCAS/launch trigger is also a readable 3D/Compute",
      "                // register. Lichii and Eglantine publish the argument before",
      "                // executing the trigger; a later MME_READ must see that value.",
      "                // Do not call legacy KeplerCompute::CallMethod here: the",
      "                // specialized native QMD owner already dispatches it.",
      "                engine.regs.reg_array[reg] = value;"
    ],
    "added": []
  },
  {
    "at": 1456,
    "removed": [
      "            } else if (reg >= 0x45 && reg <= 0x48) {",
      "                // Native MME uploads can be generated by another macro.",
      "                // Direct and emitted writes must share the same TU104",
      "                // code/position owner, not the legacy Kepler uploader.",
      "                upload_native(reg, value);"
    ],
    "added": []
  },
  {
    "at": 1487,
    "removed": [
      "        if (!result.success || invalid_compute_register_read) {",
      "            // Retain the FIRST C7C0 interpreter failure before fail() clears",
      "            // this invocation. This is emitted only on the fatal guest path:",
      "            // no per-method logging and no guest memory/instruction dump.",
      "            const std::string_view cause =",
      "                invalid_compute_register_read",
      "                    ? std::string_view{\"invalid guest MME register read\"}",
      "                    : result.error.empty()",
      "                          ? std::string_view{\"unspecified MME rejection\"}",
      "                          : result.error;",
      "            std::array<char, 256> detail{};",
      "            std::snprintf(detail.data(), detail.size(),",
      "                          \"compute MME interpreter or register access rejected: \"",
      "                          \"cause=%.*s macro=0x%x pc=0x%x consumed=%zu/%zu\",",
      "                          static_cast<int>((std::min)(cause.size(), std::size_t{96})),",
      "                          cause.data(), native_compute_macro_method, result.pc,",
      "                          result.consumed, native_compute_parameters.size());",
      "            fail(detail.data());",
      "            return;",
      "        }"
    ],
    "added": []
  },
  {
    "at": 1509,
    "removed": [],
    "added": [
      "        if (!result.success || invalid_compute_register_read)",
      "            fail(\"compute MME interpreter or register access rejected\");"
    ]
  },
  {
    "at": 1534,
    "removed": [
      "            // Mirror the same register publication on direct GPFIFO writes.",
      "            engine.regs.reg_array[method] = value;"
    ],
    "added": []
  },
  {
    "at": 1821,
    "removed": [
      "    // Both PCAS and inline QMD3 reach this authenticated native launch.",
      "    // Neither calls KeplerCompute's legacy launch; drop its upload history",
      "    // without touching the actual DMA upload state or NS1 dispatch.",
      "    pusher.channel_state.payload->kepler_compute.RetireNativeUploads();"
    ],
    "added": []
  },
  {
    "at": 2103,
    "removed": [
      "        // GPFIFO CommandHeader::arg_count is 13 bits (up to 0x1fff words).",
      "        // A 4096-word cap rejected legal larger C7C0 MME code uploads before",
      "        // PushCode could validate their actual code-RAM bounds. Keep a hard",
      "        // packet-size/null-data stop here; the separate macro execution FIFO",
      "        // and 96-bit code RAM retain their own stricter bounds.",
      "        constexpr u32 MaxNativeGpMethodWords = (1u << 13) - 1u;",
      "        if ((amount && !base_start) || amount > MaxNativeGpMethodWords) {",
      "            // Malformed native submissions must never publish a guest fence."
    ],
    "added": [
      "        if ((amount && !base_start) || amount > 4096) {",
      "            // The GPFIFO worker must never acknowledge a malformed native",
      "            // multiword command as executed. ASSERT_MSG/UNIMPLEMENTED_MSG",
      "            // may be compiled out in release builds, and returning here",
      "            // would advance the guest completion fence without a dispatch."
    ]
  }
]

def reverse_shipping_puller(source):
    if git_blob(source) == "9e8a6201c7ee68ed9f8e59afecb5802bc5a21ae0":
        source = replay_exact_hunks(source, PULLER_20261212_SOURCE_REVERSE)
        assert git_blob(source) == "86c9033baec612eda6ef89e5d2aee95149dd9921"
    if git_blob(source) == "86c9033baec612eda6ef89e5d2aee95149dd9921":
        # Strict process-shared TU104 macro owner inverse. Only the exact
        # reviewed active C++ blob may take this predecessor path; keep all
        # G20 historical semantic checks and frozen hashes live.
        source = replay_exact_hunks(source, [{"at":73,"removed":["std::shared_ptr<Tegra::NativeAmpereMacroBanks>","NativeGpuChannelRegistry::AcquireNativeMacroBanks(","    const Tegra::Control::ChannelState* channel) {","    if (!channel) return {};","    const std::scoped_lock lock{mutex};","    const auto owner = channels.find(channel);","    if (owner == channels.end()) return {};","    const auto ticket = owner->second;","    if (!NativeGpuProcessRegistry::Instance().IsCurrent(","            {ticket.process, ticket.generation})) return {};","    const auto existing = macro_banks.find(ticket.process);","    if (existing != macro_banks.end() &&","        existing->second.generation == ticket.generation)","        return existing->second.banks;","    if (existing == macro_banks.end() && macro_banks.size() >= 256)","        return {};","    try {","        auto banks = std::make_shared<Tegra::NativeAmpereMacroBanks>();","        macro_banks[ticket.process] = {ticket.generation, banks};","        return banks;","    } catch (const std::bad_alloc&) {","        return {};","    }","}"],"added":[]},{"at":240,"removed":["        if (!native_3d) {","            const auto banks = Service::Nvidia::Devices::NativeGpuChannelRegistry::Instance()","                                   .AcquireNativeMacroBanks(&dma_pusher.channel_state);","            if (!banks)","                dma_pusher.FailNativeSubmission(\"Native MME process code bank unavailable\");","            native_3d = std::make_unique<Tegra::NativeAmpereMacroState>(","                &native_mme_dram, banks->graphics);","        }"],"added":["        if (!native_3d)","            native_3d = std::make_unique<Tegra::NativeAmpereMacroState>(&native_mme_dram);"]},{"at":1210,"removed":["    if ((method == 0x45 || method == 0x47) && !native_compute) {","        const auto banks = Service::Nvidia::Devices::NativeGpuChannelRegistry::Instance()","                               .AcquireNativeMacroBanks(&pusher.channel_state);","        if (!banks)","            pusher.FailNativeSubmission(\"Native Compute process code bank unavailable\");","        native_compute = std::make_unique<Tegra::NativeAmpereMacroState>(","            &native_mme_dram, banks->compute);","    }","    if (!native_compute && !native_3d) {","        const auto banks = Service::Nvidia::Devices::NativeGpuChannelRegistry::Instance()","                               .AcquireNativeMacroBanks(&pusher.channel_state);","        if (!banks)","            pusher.FailNativeSubmission(\"Native graphics process code bank unavailable\");","        native_3d = std::make_unique<Tegra::NativeAmpereMacroState>(","            &native_mme_dram, banks->graphics);","    }"],"added":["    if ((method == 0x45 || method == 0x47) && !native_compute)","        native_compute = std::make_unique<Tegra::NativeAmpereMacroState>(&native_mme_dram);","    if (!native_compute && !native_3d)","        native_3d = std::make_unique<Tegra::NativeAmpereMacroState>(&native_mme_dram);"]}])
        assert git_blob(source) == "b4c20081a88742737dff2fc823c5ad45537e2dee"
    if git_blob(source) == "b4c20081a88742737dff2fc823c5ad45537e2dee":
        # Reroute the reviewed native TU104 3D low-register emission
        # through the exact previous owner; historical parity remains strict.
        source = once(source, "        const auto allowed = [](u32 addr, u32) {\n            // TU104 MME outputs target the bound 3D engine, NOT GPFIFO\n            // puller methods. The engine's 0x00..0x3f registers are part\n            // of that address space (Lichii native MacroEngine::Execute).\n            // Preserve the hard stop before recursive 0xe00+ macro calls.\n            return addr < Tegra::Engines::Maxwell3D::Regs::NUM_REGS;\n        };", "        const auto allowed = [](u32 addr, u32) {\n            return addr >= 0x40 && addr < Tegra::Engines::Maxwell3D::Regs::NUM_REGS;\n        };")
        assert git_blob(source) == "c020ed48229f2b2e4bfdd20e477cc894ebac48e6"
    if git_blob(source) == "c020ed48229f2b2e4bfdd20e477cc894ebac48e6":
        # Reroute only the reviewed full 25-bit native MME DMA address
        # through GMMU admission; reconstruct the exact old owner so
        # every existing G20 historical reverse and invariant remains live.
        source = once(source, "                // TU104 MME_MEM_ADDRESS_A encodes the high GPU VA bits\n                // through bit 24 (Lichii/Mesa). Do not truncate to the\n                // 49-bit GMMU width HERE: a noncanonical guest address must\n                // fail the fully-mapped-range check below, never alias into\n                // a valid low GPU page and read unrelated guest memory.\n                // ReadBlock flushes GPU-dirty buffers before CPU access.\n                if (count > Tegra::NativeAmpereMacroState::MaxFifo)\n                    return false;\n                const GPUVAddr source =\n                    (GPUVAddr{staged_read(MemAddressA) & 0x1ffffffU} << 32) |\n                    staged_read(MemAddressB);", "                // C7xx Ampere MME uses a 17-bit upper address field. Bound the\n                // transfer to the interpreter's FIFO limit and reject holes;\n                // ReadBlock performs the required cache flush before CPU reads.\n                if (count > Tegra::NativeAmpereMacroState::MaxFifo)\n                    return false;\n                const GPUVAddr source =\n                    (GPUVAddr{staged_read(MemAddressA) & 0x1ffffU} << 32) |\n                    staged_read(MemAddressB);")
        assert git_blob(source) == "5802ddfb5f7915f29963b9b2536011c14e298ccf"
    if git_blob(source) == "5802ddfb5f7915f29963b9b2536011c14e298ccf":
        for marker in ("native MME interpreter or register access failure: ",
                       "NativeComputeRegisterEnd",
                       "native_compute_upper_registers[index - NativeComputeLegacyEnd]",
                       "method != native_macro_method && method != native_macro_method + 1u"):
            assert marker in source, marker
        source = replay_exact_hunks(source, PULLER_20261211_MME_SUCCESSOR_REVERSE)
        assert git_blob(source) == "e800fa9038c285c8bd5f925322b15cf5a51eda86"
    if git_blob(source) == "e800fa9038c285c8bd5f925322b15cf5a51eda86":
        source = replay_exact_hunks(source, PULLER_SHARED_COMBINED_REVERSE)
        assert git_blob(source) == "dbea902ae6a97875c4114d60492f71e93031857b"
    if git_blob(source) == "dbea902ae6a97875c4114d60492f71e93031857b":
        source = replay_exact_hunks(source, PULLER_LEASE_SUCCESSOR_REVERSE)
        assert git_blob(source) == "4698b1e657ee6a31ab889d1104282f4598bc91ff"
    if git_blob(source) == "4698b1e657ee6a31ab889d1104282f4598bc91ff":
        source = replay_exact_hunks(source, PULLER_MAIN_SUCCESSOR_REVERSE)
        assert git_blob(source) == "60bf69e1c81a5dc1464bc7413dce02b4e4d0b51f"
    assert git_blob(source) == "60bf69e1c81a5dc1464bc7413dce02b4e4d0b51f"
    source = replay_exact_hunks(source, PULLER_CANONICAL_MIGRATION_REVERSE)
    assert git_blob(source) == "abd6757c20b4b7629f0d6e179999c2d6091a2825"
    return source

OLD_WAIT = "        sync_cv.wait(lk, [this]() { return synced; });"
WAIT = ("        while (!synced && !system.IsShuttingDown())\n"
        "            sync_cv.wait_for(lk, std::chrono::milliseconds(10));")
DMA_FAULT_INC = '#ifdef PS5_NATIVE\n#include "gpu_failure.h"\n#endif\n#include "common/settings.h"'
DMA_FAULT_WAIT = "        while (!synced && !system.IsShuttingDown()) {\n#ifdef PS5_NATIVE\n            // A failed GPU worker cannot deliver this pending fence.\n            if (auto failure = ::Eden::PeekGpuFailure())\n                std::rethrow_exception(failure);\n#endif\n            sync_cv.wait_for(lk, std::chrono::milliseconds(10));\n        }\n#ifdef PS5_NATIVE\n        // A failure published together with the final notification must not\n        // be mistaken for a successful DMA fence acknowledgement.\n        if (auto failure = ::Eden::PeekGpuFailure())\n            std::rethrow_exception(failure);\n#endif"
OLD_SEM = "    while (word != value) {"
SEM = "    while (word != value && !dma_pusher.system.IsShuttingDown()) {"
GPU_FAULT_INC = '#ifdef PS5_NATIVE\n#include "gpu_failure.h"\n#endif\n#include "common/assert.h"'
GPU_FAULT_INIT = """    const auto value = regs.semaphore_acquire;
#ifdef PS5_NATIVE
    // On a failed graphics worker, a stale GPU semaphore can never progress.
    // Sample failure once per 64 unsuccessful polls, starting with the first.
    unsigned acquire_polls = 0;
#endif
"""
GPU_FAULT_LOOP = """    while (word != value && !dma_pusher.system.IsShuttingDown()) {
#ifdef PS5_NATIVE
        if ((acquire_polls++ & 63u) == 0u) {
            if (auto failure = ::Eden::PeekGpuFailure())
                std::rethrow_exception(failure);
        }
#endif
"""

def expected(kind, dev):
    if kind == "dma":
        source = once(DMA, OLD_WAIT, WAIT + "\n        if (system.IsShuttingDown()) return false;")
        source = once(source, '#include "common/settings.h"', DMA_FAULT_INC)
        if dev:
            timer = ("        { ::Eden::Performance::DiagnosticActiveTimer dma_fence_timer(\n"
                     "            ::Eden::Performance::gpu_dma_sync_wait, ::Eden::Performance::gpu_dma_sync_active_since_ns,\n"
                     "            !synced && !system.IsShuttingDown());\n" + WAIT + "\n        }")
            source = once(source, WAIT, timer)
        source = once(source, WAIT, DMA_FAULT_WAIT)
    else:
        source = once(PULLER, OLD_SEM, SEM)
        source = once(source, '#include "common/assert.h"', GPU_FAULT_INC)
        source = once(source, '    const auto value = regs.semaphore_acquire;\n', GPU_FAULT_INIT)
        source = once(source, SEM + '\n', GPU_FAULT_LOOP)
        if dev:
            timer = ("    ::Eden::Performance::DiagnosticActiveTimer semaphore_timer(\n"
                     "        ::Eden::Performance::gpu_puller_semaphore_wait,\n"
                     "        ::Eden::Performance::gpu_puller_semaphore_active_since_ns,\n"
                     "        word != value && !dma_pusher.system.IsShuttingDown());\n" + SEM)
            source = once(source, SEM, timer)
    if kind == "dma":
        inc = '#include "video_core/guest_memory.h"\n'
        source = once(source, inc, inc +
            '#ifdef EDEN_NS2_NATIVE_GPU_DISPATCH\n'
            '#include "core/hle/service/nvdrv/devices/native_gpu_channel_registry.h"\n'
            '#endif\n')
        policy = ('        const bool use_safe = Settings::IsDMALevelDefault() ? '
                  'Settings::IsGPULevelHigh() : Settings::IsDMALevelSafe();')
        native = '''        bool use_safe = Settings::IsDMALevelDefault() ? Settings::IsGPULevelHigh() : Settings::IsDMALevelSafe();
#ifdef EDEN_NS2_NATIVE_GPU_DISPATCH
        // P2.7: C7x0 native GPFIFO command words can have been produced by
        // an earlier GPU dispatch. A guest setting for UNSAFE DMA must never
        // bypass GPU cache coherency for an authenticated NS2 channel.
        // SafeRead flushes the actual guest GPU region before consuming the
        // live words, including the non-contiguous backing fallback.
        use_safe |= Service::Nvidia::Devices::NativeGpuChannelRegistry::Instance().IsNative(&channel_state);
#endif'''
        source = once(source, policy, native)
    if dev:
        source = '#include "performance.h"\n' + source
    return "#include <chrono>\n" + source

# G20 pinned full-source parity is retained after P2.7's reviewed native
# GPFIFO fetch, explicit fence policy and null-subchannel protections.
# These three literals are an exact snapshot of the pinned maintained
# PS5 owner, not dynamically copied from the file under test.
P27_NATIVE_FETCH = "#ifdef PS5_NATIVE\n        // Command headers are validated by NVDRV at submission, but the\n        // address space can change before the GPU worker consumes the live\n        // command words. Revalidate after the inter-list fence wait and\n        // before dirty-memory probes, SafeRead, or ProcessCommands. Never\n        // acknowledge a revoked native GPFIFO as an all-zero pushbuffer.\n        if (Service::Nvidia::Devices::NativeGpuChannelRegistry::Instance().IsNative(\n                &channel_state) &&\n            !Service::Nvidia::Devices::NativeGpfifoFetchMapped(\n                dma_state.dma_get, static_cast<u64>(header.size),\n                [this](u64 addr, u64 bytes) {\n                    return memory_manager.IsFullyMappedRange(addr, bytes);\n                })) {\n            LOG_ERROR(HW_GPU, \"Native GPFIFO command unmapped at fetch: address={:#x} words={}\",\n                      dma_state.dma_get, static_cast<u64>(header.size));\n#ifdef PS5_NATIVE\n            // Returning false silently finishes DispatchCalls; its caller\n            // would then publish a completed GPU queue fence and process\n            // later syncpoint increments for work that was never executed.\n            // The maintained PS5 GPU pthread entry catches this exception,\n            // records its fatal cause and requests worker stop before any\n            // queue fence is signaled. No exception leaves the OS thread.\n            throw std::runtime_error(\"Native GPFIFO command unmapped at GPU fetch\");\n#else\n            return false;\n#endif\n        }\n#endif\n"
P27_NATIVE_FENCE = "        const bool explicit_sync = command_list.command_lists[dma_pushbuffer_subindex].sync;\n        const bool user_sync = Settings::values.sync_memory_operations.GetValue();\n#ifdef PS5_NATIVE\n        // A native NS2 GPFIFO fence is part of the guest-visible ordering\n        // contract, not an optional host quality preset. Its previous\n        // Compute/3D writes must retire BEFORE the next live command list\n        // is read, even if the user's NS1 sync optimization is disabled.\n        signal_sync = explicit_sync &&\n            (user_sync || Service::Nvidia::Devices::NativeGpuChannelRegistry::\n                              Instance().IsNative(&channel_state));\n#else\n        signal_sync = explicit_sync && user_sync;\n#endif"
# P2 G10: pin the exact live owner body including native queue-retirement.
# The old snapshot expected a silent return; that is unsafe for native queues.
# Retain exact byte parity and verify two native guarded sites.
P27_UNBOUND = "        if (!subchannel) {\n            // A guest may submit methods before binding an engine. Never\n            // dereference a missing subchannel or replay it as a valid method.\n            LOG_ERROR(HW_GPU, \"GPFIFO method {:#x} on unbound subchannel {}\",\n                      dma_state.method, dma_state.subchannel);\n#ifdef PS5_NATIVE\n            // Ignoring an unbound engine on an authenticated native queue\n            // would let GPFIFO publish completion for commands never run.\n            // An invalid SET_OBJECT already unbinds this channel: retire its\n            // queue instead of manufacturing a successful guest fence.\n            if (Service::Nvidia::Devices::NativeGpuChannelRegistry::Instance().IsNative(\n                    &channel_state)) {\n                throw std::runtime_error(\"Native GPFIFO method on unbound subchannel\");\n            }\n#endif\n            return;\n        }\n"


def expected_dma_unified(source):
    old_macro = '#ifdef EDEN_NS2_NATIVE_GPU_DISPATCH'
    assert source.count(old_macro) == 2
    source = source.replace(old_macro, '#ifdef PS5_NATIVE')
    source = once(source,
        '#ifdef PS5_NATIVE\n#include "gpu_failure.h"\n#endif\n#include "common/settings.h"',
        '#ifdef PS5_NATIVE\n#include "gpu_failure.h"\n#include <stdexcept>\n#endif\n#include "common/logging.h"\n#include "common/settings.h"')
    source = once(source,
        '#include "core/hle/service/nvdrv/devices/native_gpu_channel_registry.h"\n',
        '#include "core/hle/service/nvdrv/devices/native_gpu_channel_registry.h"\n'
        '#include "core/hle/service/nvdrv/devices/native_gpu_fetch_admission.h"\n')
    source = once(source,
        '    if (header.size > 0) {\n'
        '        if (subchannels[dma_state.subchannel] && dma_state.method_count) {',
        '    if (header.size > 0) {\n' + P27_NATIVE_FETCH +
        '        if (subchannels[dma_state.subchannel] && dma_state.method_count) {')
    source = once(source,
        '        signal_sync = command_list.command_lists[dma_pushbuffer_subindex].sync && Settings::values.sync_memory_operations.GetValue();',
        P27_NATIVE_FENCE)
    subchannel = '        auto subchannel = subchannels[dma_state.subchannel];\n'
    assert source.count(subchannel) == 2
    source = source.replace(subchannel, subchannel + P27_UNBOUND)
    assert source.count('throw std::runtime_error("Native GPFIFO method on unbound subchannel")') == 2
    assert source.count('#ifdef PS5_NATIVE\n            // Ignoring an unbound engine') == 2
    return source


# G10 reviewed native GPFIFO acquire/replay delta on the *shipping* normal
# owner only. DEV is a retained exact backport + diagnostics and MUST NOT
# inherit the experimental native scheduler. This table contains exact source
# hunks relative to expected_dma_unified() and rejects every unreviewed
# source change. It is NOT a synthetic execution witness.
G10_NATIVE_GPFIFO_REPLAY_HUNKS = [
  {
    "at": 41,
    "removed": [],
    "added": [
      "#ifdef PS5_NATIVE",
      "    if (!Service::Nvidia::Devices::NativeGpuChannelRegistry::Instance().IsNative(",
      "            &channel_state)) {",
      "        dma_pushbuffer_subindex = 0; // Preserve exact NS1 submission behavior.",
      "    }",
      "#else"
    ]
  },
  {
    "at": 42,
    "removed": [],
    "added": [
      "#endif"
    ]
  },
  {
    "at": 56,
    "removed": [],
    "added": [
      "#ifdef PS5_NATIVE",
      "    // The unresolved comparison stops this GPU channel without blocking the",
      "    // worker, which can process releases from other channels in the meantime.",
      "    if (!ResumeNativeAcquire()) {",
      "        return false;",
      "    }",
      "#endif"
    ]
  },
  {
    "at": 65,
    "removed": [],
    "added": [
      "#ifdef PS5_NATIVE",
      "        command_resume_offset = 0;",
      "#endif"
    ]
  },
  {
    "at": 69,
    "removed": [],
    "added": [
      "#ifdef PS5_NATIVE",
      "        if (command_resume_offset > prefetch_size) {",
      "            throw std::runtime_error(\"Native GPFIFO prefetch resume cursor invalid\");",
      "        }",
      "        const auto commands = std::span<const CommandHeader>{",
      "            command_list.prefetch_command_list.data(), prefetch_size};",
      "        ProcessCommands(commands.subspan(command_resume_offset));",
      "        if (HasPendingNativeAcquire()) {",
      "            return false;",
      "        }",
      "        command_resume_offset = 0;",
      "#else"
    ]
  },
  {
    "at": 70,
    "removed": [],
    "added": [
      "#endif"
    ]
  },
  {
    "at": 148,
    "removed": [],
    "added": [
      "#ifdef PS5_NATIVE",
      "            if (command_resume_offset > headers.size()) {",
      "                throw std::runtime_error(\"Native GPFIFO entry shortened during acquire\");",
      "            }",
      "            ProcessCommands(std::span<const CommandHeader>{",
      "                headers.data(), headers.size()}.subspan(command_resume_offset));",
      "#else"
    ]
  },
  {
    "at": 149,
    "removed": [],
    "added": [
      "#endif"
    ]
  },
  {
    "at": 151,
    "removed": [],
    "added": [
      "#ifdef PS5_NATIVE",
      "            if (command_resume_offset > headers.size()) {",
      "                throw std::runtime_error(\"Native GPFIFO entry shortened during acquire\");",
      "            }",
      "            ProcessCommands(std::span<const CommandHeader>{",
      "                headers.data(), headers.size()}.subspan(command_resume_offset));",
      "#else"
    ]
  },
  {
    "at": 152,
    "removed": [],
    "added": [
      "#endif"
    ]
  },
  {
    "at": 155,
    "removed": [],
    "added": [
      "#ifdef PS5_NATIVE",
      "    if (HasPendingNativeAcquire()) {",
      "        // Keep both the queue entry and its method state; completing the",
      "        // entry now would wrongly acknowledge unexecuted guest commands.",
      "        return false;",
      "    }",
      "    command_resume_offset = 0;",
      "#endif"
    ]
  },
  {
    "at": 186,
    "removed": [],
    "added": [
      "#ifdef PS5_NATIVE",
      "    const size_t offset_before = command_resume_offset;",
      "#endif"
    ]
  },
  {
    "at": 190,
    "removed": [
      "            dma_state.dma_word_offset = u32(index * sizeof(u32));",
      "            const u32 max_write = u32(std::min<std::size_t>(index + dma_state.method_count, commands.size()) - index);"
    ],
    "added": [
      "            dma_state.dma_word_offset = u32(",
      "#ifdef PS5_NATIVE",
      "                offset_before +",
      "#endif",
      "                index) * sizeof(u32);",
      "            u32 max_write = u32(std::min<std::size_t>(",
      "                index + dma_state.method_count, commands.size()) - index);",
      "#ifdef PS5_NATIVE",
      "            // No puller batching across a native SEM_EXECUTE: it may park",
      "            // the channel after its first word.",
      "            if (dma_state.method < non_puller_methods &&",
      "                Service::Nvidia::Devices::NativeGpuChannelRegistry::Instance().IsNative(",
      "                    &channel_state)) {",
      "                max_write = 1;",
      "            }",
      "#endif"
    ]
  },
  {
    "at": 198,
    "removed": [
      "            dma_state.dma_word_offset = u32(index * sizeof(u32));"
    ],
    "added": [
      "            dma_state.dma_word_offset = u32(",
      "#ifdef PS5_NATIVE",
      "                offset_before +",
      "#endif",
      "                index) * sizeof(u32);"
    ]
  },
  {
    "at": 237,
    "removed": [],
    "added": [
      "#ifdef PS5_NATIVE",
      "        if (HasPendingNativeAcquire()) {",
      "            // All words through the semaphore were consumed, but nothing",
      "            // following it; begin exactly at this word after release.",
      "            command_resume_offset = offset_before + index;",
      "            return;",
      "        }",
      "#endif"
    ]
  }
]

def apply_reviewed_native_gpfifo_replay(source):
    lines = source.split("\n")
    rebuilt = []
    cursor = 0
    for hunk in G10_NATIVE_GPFIFO_REPLAY_HUNKS:
        start = hunk["at"]
        before = hunk["removed"]
        after = hunk["added"]
        assert cursor <= start <= len(lines), ("non-monotonic G10 source hunk", start)
        assert lines[start:start+len(before)] == before, (
            "reviewed native DMA source hunk drift", start)
        rebuilt.extend(lines[cursor:start])
        rebuilt.extend(after)
        cursor = start+len(before)
    rebuilt.extend(lines[cursor:])
    owner = "\n".join(rebuilt)
    assert owner.count("HasPendingNativeAcquire()") >= 2
    assert "ResumeNativeAcquire()" in owner
    assert "Native GPFIFO prefetch resume cursor invalid" in owner
    assert "Native GPFIFO entry shortened during acquire" in owner
    assert owner.count('throw std::runtime_error("Native GPFIFO method on unbound subchannel")') == 2
    return owner


# The selected NS1/NS2 normal DMA owner now bounds KeplerCompute and
# KeplerMemory method indices before either sink insertion or dispatch. Keep
# this reviewed P0 safety delta in the byte-for-byte source oracle rather than
# reverting it or accepting arbitrary changes to the real C++ owner.
KEPLER_BOUNDS = """// Kepler registers are smaller than the GPU method field. Reject malformed
// writes BEFORE enqueueing them into EngineInterface::method_sink, whose
// ConsumeSinkImpl would otherwise index regs.reg_array out of bounds.
[[nodiscard]] constexpr bool IsKeplerRegisterMethodValid(Engines::EngineTypes engine, u32 method) {
    switch (engine) {
    case Engines::EngineTypes::KeplerCompute:
        return method < Engines::KeplerCompute::Regs::NUM_REGS;
    case Engines::EngineTypes::KeplerMemory:
        return method < Engines::KeplerMemory::Regs::NUM_REGS;
    default:
        return true;
    }
}

"""
KEPLER_SINGLE = """        if (!IsKeplerRegisterMethodValid(subchannel_type[dma_state.subchannel], dma_state.method)) {
            LOG_ERROR(HW_GPU, "Invalid Kepler GPU method {:#x} on subchannel {}",
                      dma_state.method, dma_state.subchannel);
            return;
        }
"""
KEPLER_MULTI = """        if (!IsKeplerRegisterMethodValid(subchannel_type[dma_state.subchannel], dma_state.method)) {
            LOG_ERROR(HW_GPU, "Invalid Kepler multi-method {:#x} on subchannel {}",
                      dma_state.method, dma_state.subchannel);
            return;
        }
"""

def apply_reviewed_kepler_bounds(source):
    source = once(source, '#include "video_core/engines/maxwell_3d.h"\n',
                  '#include "video_core/engines/kepler_compute.h"\n'
                  '#include "video_core/engines/kepler_memory.h"\n'
                  '#include "video_core/engines/maxwell_3d.h"\n')
    source = once(source, "constexpr u32 ComputeInline = 0x6D;\n\n",
                  "constexpr u32 ComputeInline = 0x6D;\n\n" + KEPLER_BOUNDS)
    assert source.count(P27_UNBOUND) == 2
    source = once(source, P27_UNBOUND + "        if (!subchannel->execution_mask",
                  P27_UNBOUND + KEPLER_SINGLE + "        if (!subchannel->execution_mask")
    source = once(source, P27_UNBOUND + "        subchannel->ConsumeSink(system);",
                  P27_UNBOUND + KEPLER_MULTI + "        subchannel->ConsumeSink(system);")
    assert source.count("if (!IsKeplerRegisterMethodValid(") == 2
    return source

for kind, name in (("dma", "dma_pusher"), ("puller", "engines/puller")):
    for dev in (False, True):
        path = name + ("_dev" if dev else "") + ".cpp"
        base = expected(kind, dev)
        expected_owner = (apply_reviewed_kepler_bounds(apply_reviewed_native_gpfifo_replay(expected_dma_unified(base))) if not dev else expected_dma_unified(base)) if kind == "dma" else base
        actual_owner = (ACTIVE / path).read_text()
        if path == "dma_pusher.cpp" and git_blob(actual_owner) == "ba35e7540e831c53eca0dd5f65d03765da2f91c1":
            # Restore only shared explicit native fence selection before historical receipt.
            actual_owner = once(actual_owner, "        const bool explicit_sync = command_list.command_lists[dma_pushbuffer_subindex].sync;\n        const bool user_sync = Settings::values.sync_memory_operations.GetValue();\n        // A native NS2 GPFIFO fence is part of the guest-visible ordering\n        // contract, not an optional host quality preset. Its previous\n        // Compute/3D writes must retire BEFORE the next live command list\n        // is read, even if the user's NS1 sync optimization is disabled.\n        signal_sync = explicit_sync &&\n            (user_sync || Service::Nvidia::Devices::NativeGpuChannelRegistry::\n                              Instance().IsNative(&channel_state));\n    }\n\n    if (signal_sync) {\n        // An NS2 explicit inter-list dependency needs actual GPU retirement,\n        // not the renderer's configurable immediate/cache-only fence.\n        // The next Step used to block on the callback anyway; wait once here\n        // and never publish a false acknowledgement under Fast fence policy.\n        if (Service::Nvidia::Devices::NativeGpuChannelRegistry::Instance().IsNative(\n                &channel_state)) {\n            // Queue one strict backend fence and park this channel until\n            // its callback retires. Other channels and worker commands can\n            // make progress in the meantime, without weakening ordering.\n            auto state = std::make_shared<NativeInterlistFenceState>();\n            native_interlist_fence = state;\n            if (!rasterizer->SignalNativeFence([state]() {\n                    state->complete.store(true, std::memory_order_release);\n                })) {\n                native_interlist_fence.reset();\n                FailNativeSubmission(\"Native GPFIFO inter-list fence unavailable\");\n            }\n            return true;\n        }\n", "        const bool explicit_sync = command_list.command_lists[dma_pushbuffer_subindex].sync;\n        const bool user_sync = Settings::values.sync_memory_operations.GetValue();\n#ifdef PS5_NATIVE\n        // A native NS2 GPFIFO fence is part of the guest-visible ordering\n        // contract, not an optional host quality preset. Its previous\n        // Compute/3D writes must retire BEFORE the next live command list\n        // is read, even if the user's NS1 sync optimization is disabled.\n        signal_sync = explicit_sync &&\n            (user_sync || Service::Nvidia::Devices::NativeGpuChannelRegistry::\n                              Instance().IsNative(&channel_state));\n#else\n        signal_sync = explicit_sync && user_sync;\n#endif\n    }\n\n    if (signal_sync) {\n#ifdef PS5_NATIVE\n        // An NS2 explicit inter-list dependency needs actual GPU retirement,\n        // not the renderer's configurable immediate/cache-only fence.\n        // The next Step used to block on the callback anyway; wait once here\n        // and never publish a false acknowledgement under Fast fence policy.\n        if (Service::Nvidia::Devices::NativeGpuChannelRegistry::Instance().IsNative(\n                &channel_state)) {\n            // Queue one strict backend fence and park this channel until\n            // its callback retires. Other channels and worker commands can\n            // make progress in the meantime, without weakening ordering.\n            auto state = std::make_shared<NativeInterlistFenceState>();\n            native_interlist_fence = state;\n            if (!rasterizer->SignalNativeFence([state]() {\n                    state->complete.store(true, std::memory_order_release);\n                })) {\n                native_interlist_fence.reset();\n                FailNativeSubmission(\"Native GPFIFO inter-list fence unavailable\");\n            }\n            return true;\n        }\n#endif\n")
            assert git_blob(actual_owner) == "0949d1fbd9c28de83c075a4e397a9bf96d2091ce"
        if path == "engines/puller.cpp" and git_blob(actual_owner) == "37dbb7fb1487c1143e1f1cc6eec61a894d7e96fe":
            # Reverse only the reviewed common native semaphore owner migration.
            # Exact hunks plus the predecessor hash preserve the historical G20 oracle.
            actual_owner = replay_exact_hunks(actual_owner, [{"at":7,"removed":[],"added":["#ifdef PS5_NATIVE"]},{"at":8,"removed":[],"added":["#endif"]},{"at":466,"removed":[],"added":["#ifdef PS5_NATIVE"]},{"at":483,"removed":[],"added":["#endif"]},{"at":493,"removed":[],"added":["#ifdef PS5_NATIVE"]},{"at":504,"removed":[],"added":["#else","    return false;","#endif"]},{"at":512,"removed":[],"added":["#ifdef PS5_NATIVE"]},{"at":518,"removed":[],"added":["#endif"]},{"at":519,"removed":[],"added":["#ifdef PS5_NATIVE"]},{"at":528,"removed":[],"added":["#endif"]},{"at":533,"removed":[],"added":["#ifdef PS5_NATIVE"]},{"at":546,"removed":[],"added":["#endif"]},{"at":562,"removed":[],"added":["#ifdef PS5_NATIVE"]},{"at":565,"removed":[],"added":["#endif"]},{"at":573,"removed":["// QMD3 completion. Every native write requires a real backend fence."],"added":["// QMD3 completion. On PS5 native, every write requires a real backend fence;","// the non-PS5 host fallback retains the pre-existing generic policy."]},{"at":622,"removed":[],"added":["#ifdef PS5_NATIVE"]},{"at":628,"removed":[],"added":["#else","        pusher.rasterizer->SignalFence(std::move(completion));","        return true;","#endif"]},{"at":661,"removed":[],"added":["#ifdef PS5_NATIVE"]},{"at":738,"removed":[],"added":["#else","        // Desktop/NS1 legacy QueryCache semantics remain unchanged.","        dma_pusher.rasterizer->Query(","            address, VideoCommon::QueryType::Payload,","            VideoCommon::QueryPropertiesFlags::IsAFence, value, 0);","#endif"]},{"at":756,"removed":[],"added":["#ifdef PS5_NATIVE"]},{"at":787,"removed":[],"added":["#endif"]},{"at":788,"removed":[],"added":["#ifdef PS5_NATIVE"]},{"at":792,"removed":[],"added":["#endif"]},{"at":800,"removed":[],"added":["#ifdef PS5_NATIVE"]},{"at":805,"removed":[],"added":["#else","        pending_native_acquire = PendingNativeAcquire{","            address, value, operation, observed.cpu_address};","#endif"]}])
            assert git_blob(actual_owner) == "929e5b82385749a79e70851f757c625e84bd9dc5"
        if path == "engines/puller.cpp" and git_blob(actual_owner) == "929e5b82385749a79e70851f757c625e84bd9dc5":
            actual_owner = once(actual_owner, "void Puller::ProcessFenceActionMethod(DmaPusher& dma_pusher) {\n    switch (regs.fence_action.op) {\n    case Puller::FenceOperation::Acquire:\n        // No native syncpoint wait is scheduled here. Releasing rasterizer\n        // fences is not equivalent to an ACQUIRE, and returning would\n        // acknowledge guest GPU work that is still blocked.\n        if (Service::Nvidia::Devices::NativeGpuChannelRegistry::Instance().IsNative(\n                &dma_pusher.channel_state)) {\n            dma_pusher.FailNativeSubmission(\"Native GPFIFO FENCE_ACTION acquire unsupported\");\n        }\n        // A completed host syncpoint is an already-retired dependency.\n        // Draining every Vulkan fence again only serializes unrelated work.\n        // Keep the historical full drain for an unresolved Maxwell/NS1\n        // acquire; native NS2 was rejected above and retains its own parking\n        // contract.\n        {\n            auto& syncpoints = dma_pusher.system.Host1x().GetSyncpointManager();\n            const u32 syncpoint_id =\n                static_cast<u32>(regs.fence_action.syncpoint_id.Value());\n            if (!syncpoints.IsReadyHost(syncpoint_id, regs.fence_value)) {\n                dma_pusher.rasterizer->ReleaseFences();\n            }\n        }\n        break;\n    case Puller::FenceOperation::Increment:\n        if (Service::Nvidia::Devices::NativeGpuChannelRegistry::Instance().IsNative(\n                &dma_pusher.channel_state)) {\n            // OunceVK treats \"producer target reached, GPU marker stale\" as a\n            // fatal completion mismatch. Require the Vulkan backend's strict\n            // non-stubbed retirement fence for every Ampere increment.\n            if (!dma_pusher.rasterizer->SignalNativeSyncPoint(\n                    regs.fence_action.syncpoint_id)) {\n                dma_pusher.FailNativeSubmission(\n                    \"Native GPFIFO syncpoint has no strict renderer fence\");\n            }\n            break;\n        }\n        dma_pusher.rasterizer->SignalSyncPoint(regs.fence_action.syncpoint_id);\n        break;\n    default:\n        if (Service::Nvidia::Devices::NativeGpuChannelRegistry::Instance().IsNative(\n                &dma_pusher.channel_state)) {\n            dma_pusher.FailNativeSubmission(\"Native GPFIFO FENCE_ACTION operation unsupported\");\n        }\n        UNIMPLEMENTED_MSG(\"Unimplemented operation {}\", regs.fence_action.op.Value());\n        break;\n    }\n}\n", "void Puller::ProcessFenceActionMethod(DmaPusher& dma_pusher) {\n    switch (regs.fence_action.op) {\n    case Puller::FenceOperation::Acquire:\n#ifdef PS5_NATIVE\n        // No native syncpoint wait is scheduled here. Releasing rasterizer\n        // fences is not equivalent to an ACQUIRE, and returning would\n        // acknowledge guest GPU work that is still blocked.\n        if (Service::Nvidia::Devices::NativeGpuChannelRegistry::Instance().IsNative(\n                &dma_pusher.channel_state)) {\n            dma_pusher.FailNativeSubmission(\"Native GPFIFO FENCE_ACTION acquire unsupported\");\n        }\n#endif\n        // A completed host syncpoint is an already-retired dependency.\n        // Draining every Vulkan fence again only serializes unrelated work.\n        // Keep the historical full drain for an unresolved Maxwell/NS1\n        // acquire; native NS2 was rejected above and retains its own parking\n        // contract.\n        {\n            auto& syncpoints = dma_pusher.system.Host1x().GetSyncpointManager();\n            const u32 syncpoint_id =\n                static_cast<u32>(regs.fence_action.syncpoint_id.Value());\n            if (!syncpoints.IsReadyHost(syncpoint_id, regs.fence_value)) {\n                dma_pusher.rasterizer->ReleaseFences();\n            }\n        }\n        break;\n    case Puller::FenceOperation::Increment:\n#ifdef PS5_NATIVE\n        if (Service::Nvidia::Devices::NativeGpuChannelRegistry::Instance().IsNative(\n                &dma_pusher.channel_state)) {\n            // OunceVK treats \"producer target reached, GPU marker stale\" as a\n            // fatal completion mismatch. Require the Vulkan backend's strict\n            // non-stubbed retirement fence for every Ampere increment.\n            if (!dma_pusher.rasterizer->SignalNativeSyncPoint(\n                    regs.fence_action.syncpoint_id)) {\n                dma_pusher.FailNativeSubmission(\n                    \"Native GPFIFO syncpoint has no strict renderer fence\");\n            }\n            break;\n        }\n#endif\n        dma_pusher.rasterizer->SignalSyncPoint(regs.fence_action.syncpoint_id);\n        break;\n    default:\n#ifdef PS5_NATIVE\n        if (Service::Nvidia::Devices::NativeGpuChannelRegistry::Instance().IsNative(\n                &dma_pusher.channel_state)) {\n            dma_pusher.FailNativeSubmission(\"Native GPFIFO FENCE_ACTION operation unsupported\");\n        }\n#endif\n        UNIMPLEMENTED_MSG(\"Unimplemented operation {}\", regs.fence_action.op.Value());\n        break;\n    }\n}\n")
            assert git_blob(actual_owner) == "dbea902ae6a97875c4114d60492f71e93031857b"
        if path == "dma_pusher.cpp" and git_blob(actual_owner) == "0949d1fbd9c28de83c075a4e397a9bf96d2091ce":
            # Restore only the removed platform guards and legacy host fallbacks.
            actual_owner = replay_exact_hunks(actual_owner, [{"at":9,"removed":[],"added":["#ifdef PS5_NATIVE"]},{"at":10,"removed":[],"added":["#endif"]},{"at":20,"removed":[],"added":["#ifdef PS5_NATIVE"]},{"at":22,"removed":[],"added":["#endif"]},{"at":54,"removed":[],"added":["#ifdef PS5_NATIVE"]},{"at":119,"removed":[],"added":["#else","bool DmaPusher::ResumeNativeAcquire() {","    // Host dispatch cannot retire a native-only GPU dependency. Never","    // report completion if a native wait reaches the host scheduler.","    if (HasPendingNativeAcquire())","        throw std::runtime_error(\"Native GPU acquire unavailable on host\");","    return true;","}","#endif"]},{"at":121,"removed":[],"added":["#ifdef PS5_NATIVE"]},{"at":125,"removed":[],"added":["#else","    dma_pushbuffer_subindex = 0;","#endif"]},{"at":127,"removed":[],"added":["#ifdef PS5_NATIVE"]},{"at":130,"removed":[],"added":["#endif"]},{"at":134,"removed":[],"added":["#ifdef PS5_NATIVE"]},{"at":140,"removed":[],"added":["#endif"]},{"at":159,"removed":[],"added":["#ifdef PS5_NATIVE"]},{"at":181,"removed":[],"added":["#endif"]},{"at":190,"removed":[],"added":["#ifdef PS5_NATIVE"]},{"at":192,"removed":[],"added":["#endif"]},{"at":196,"removed":[],"added":["#ifdef PS5_NATIVE"]},{"at":211,"removed":[],"added":["#else","        ProcessCommands(command_list.prefetch_command_list);","#endif"]},{"at":222,"removed":[],"added":["#ifdef PS5_NATIVE"]},{"at":225,"removed":[],"added":["#endif"]},{"at":227,"removed":[],"added":["#ifdef PS5_NATIVE"]},{"at":231,"removed":[],"added":["#endif"]},{"at":234,"removed":[],"added":["#ifdef PS5_NATIVE"]},{"at":235,"removed":[],"added":["#endif"]},{"at":238,"removed":[],"added":["#ifdef PS5_NATIVE"]},{"at":252,"removed":[],"added":["#ifdef PS5_NATIVE"]},{"at":259,"removed":[],"added":["#else","            return false;","#endif"]},{"at":279,"removed":[],"added":["#endif"]},{"at":289,"removed":[],"added":["#ifdef PS5_NATIVE"]},{"at":337,"removed":[],"added":["#endif"]},{"at":339,"removed":[],"added":["#ifdef PS5_NATIVE"]},{"at":355,"removed":[],"added":["#else","            ProcessCommands(headers);","#endif"]},{"at":357,"removed":[],"added":["#ifdef PS5_NATIVE"]},{"at":363,"removed":[],"added":["#else","            ProcessCommands(headers);","#endif"]},{"at":366,"removed":[],"added":["#ifdef PS5_NATIVE"]},{"at":381,"removed":[],"added":["#endif"]},{"at":382,"removed":[],"added":["#ifdef PS5_NATIVE"]},{"at":389,"removed":[],"added":["#endif"]},{"at":440,"removed":[],"added":["#ifdef PS5_NATIVE"]},{"at":441,"removed":[],"added":["#endif"]},{"at":442,"removed":[],"added":["#ifdef PS5_NATIVE"]},{"at":454,"removed":[],"added":["#endif"]},{"at":458,"removed":[],"added":["#ifdef PS5_NATIVE"]},{"at":459,"removed":[],"added":["#endif"]},{"at":462,"removed":[],"added":["#ifdef PS5_NATIVE"]},{"at":469,"removed":[],"added":["#endif"]},{"at":476,"removed":[],"added":["#ifdef PS5_NATIVE"]},{"at":477,"removed":[],"added":["#endif"]},{"at":516,"removed":[],"added":["#ifdef PS5_NATIVE"]},{"at":523,"removed":[],"added":["#endif"]},{"at":696,"removed":[],"added":["#ifdef PS5_NATIVE"]},{"at":749,"removed":[],"added":["#endif"]}])
            assert git_blob(actual_owner) == "265fc9298e4c9b8bef7bd6aaf84632af969e210b"
        if path == "dma_pusher.cpp" and git_blob(actual_owner) == "265fc9298e4c9b8bef7bd6aaf84632af969e210b":
            # Reverse only the shared Ampere MME/QMD routing repair; keep the historical oracle.
            actual_owner = once(actual_owner, "#include \"core/hle/service/nvdrv/devices/native_gpu_channel_registry.h\"\n#ifdef PS5_NATIVE\n", "#ifdef PS5_NATIVE\n#include \"core/hle/service/nvdrv/devices/native_gpu_channel_registry.h\"\n")
            actual_owner = once(actual_owner, "        // Native Ampere MME and QMD use the Puller-owned decoder, not the\n        // Maxwell/Kepler execution mask or register bounds. Preserve the\n        // legacy NS1 path below and never dispatch a retired Ampere bind.\n        if (puller.UsesAmpereEngine(dma_state.subchannel)) {\n            if (!Service::Nvidia::Devices::NativeGpuChannelRegistry::Instance().IsNative(\n                    &channel_state)) {\n                FailNativeSubmission(\"Native Ampere engine owner retired\");\n            }\n            if (!subchannel->method_sink.empty()) {\n                subchannel->ConsumeSink(system);\n            }\n            subchannel->current_dma_segment = dma_state.dma_get + dma_state.dma_word_offset;\n            puller.CallEngineMethod(*this, Engines::Puller::MethodCall{\n                dma_state.method, argument, dma_state.subchannel, dma_state.method_count,\n            });\n            return;\n        }\n", "")
            actual_owner = once(actual_owner, "        // Native Ampere MME and QMD use the Puller-owned decoder, not the\n        // Maxwell/Kepler execution mask or register bounds. Preserve the\n        // legacy NS1 path below and never dispatch a retired Ampere bind.\n        if (puller.UsesAmpereEngine(dma_state.subchannel)) {\n            if (!Service::Nvidia::Devices::NativeGpuChannelRegistry::Instance().IsNative(\n                    &channel_state)) {\n                FailNativeSubmission(\"Native Ampere engine owner retired\");\n            }\n            if (!subchannel->method_sink.empty()) {\n                subchannel->ConsumeSink(system);\n            }\n            subchannel->current_dma_segment = dma_state.dma_get + dma_state.dma_word_offset;\n            puller.CallEngineMultiMethod(*this, dma_state.method, dma_state.subchannel,\n                                         base_start, num_methods, dma_state.method_count);\n            return;\n        }\n", "")
            assert git_blob(actual_owner) == "3691612111408d8081a20470bcc264ff73bfba8d"
        if path == "dma_pusher.cpp" and git_blob(actual_owner) == "3691612111408d8081a20470bcc264ff73bfba8d":
            # Reverse only the reviewed coherent live-read restart.
            actual_owner = once(actual_owner, "            require_native_submission_lease();\n            // SafeRead can materialize a discontiguous guest range in scratch\n            // storage before an inline CPU acquire observes its release.\n            // Treat that command image like a submit-time snapshot: stop at\n            // the acquire and fetch the unconsumed suffix again coherently.\n            native_using_snapshot = native_channel;\n            ProcessCommands(std::span<const CommandHeader>{\n                headers.data(), headers.size()}.subspan(command_resume_offset));\n            native_using_snapshot = false;\n            if (native_snapshot_restart) {\n                native_snapshot_restart = false;\n                return true;\n            }\n#else\n            ProcessCommands(headers);\n#endif", "            require_native_submission_lease();\n            ProcessCommands(std::span<const CommandHeader>{\n                headers.data(), headers.size()}.subspan(command_resume_offset));\n#else\n            ProcessCommands(headers);\n#endif")
            assert git_blob(actual_owner) == "b36ea9bc379a0c24ec5a52dd0cdcab4456309f48"
        if path == "dma_pusher.cpp" and git_blob(actual_owner) == "b36ea9bc379a0c24ec5a52dd0cdcab4456309f48":
            # Reverse only the reviewed post-acquire snapshot refresh.
            start = actual_owner.index("#ifdef PS5_NATIVE\nvoid DmaPusher::RefreshQueuedNativeSnapshots()")
            end = actual_owner.index("void DmaPusher::BindRasterizer(", start)
            actual_owner = actual_owner[:start] + actual_owner[end:]
            actual_owner = once(actual_owner, "    if (native_snapshot_refresh_pending) {\n        RefreshQueuedNativeSnapshots();\n        if (system.IsShuttingDown() || !system.IsPoweredOn()) return false;\n        require_native_submission_lease();\n    }\n", "")
            assert git_blob(actual_owner) == "446b19d9ce5eb8668c4f20fec059bddc4a15c723"
        if path == "dma_pusher.cpp" and git_blob(actual_owner) == "446b19d9ce5eb8668c4f20fec059bddc4a15c723":
            # Reverse only the reviewed acquire admission change on the audit copy.
            actual_owner = once(actual_owner, "    // Scheduler::ResumePendingNative calls this directly, before Step's\n    // submission guard. Check the queued AS lease before polling any parked\n    // inter-list fence, semaphore or NVDRV counter.\n    const auto submission_current = [this] {\n        if (system.IsShuttingDown() || !system.IsPoweredOn()) return false;\n        if (!dma_pushbuffer.empty()) {\n            const auto& lease = dma_pushbuffer.front().native_submission_lease;\n            if (lease && !lease->load(std::memory_order_acquire))\n                FailNativeSubmission(\"Native GPFIFO address-space lease retired during acquire\");\n        }\n        return true;\n    };\n    if (!submission_current()) return false;\n", "")
            assert actual_owner.count("    if (!submission_current()) return false;\n") == 3
            actual_owner = actual_owner.replace("    if (!submission_current()) return false;\n", "")
            assert git_blob(actual_owner) == "a41c03acf59cddad73d80d660c254f3a0cbdcf79"
        if path == "dma_pusher.cpp" and git_blob(actual_owner) == "a41c03acf59cddad73d80d660c254f3a0cbdcf79":
            # Reverse only the reviewed Linux fallback; PS5 bytes must
            # reconstruct the previous exact owner before the G20 oracle.
            actual_owner = once(actual_owner, "#else\nbool DmaPusher::ResumeNativeAcquire() {\n    // Host dispatch cannot retire a native-only GPU dependency. Never\n    // report completion if a native wait reaches the host scheduler.\n    if (HasPendingNativeAcquire())\n        throw std::runtime_error(\"Native GPU acquire unavailable on host\");\n    return true;\n}\n", "")
            assert git_blob(actual_owner) == "5fde3d41796a391f420d3f198ae57c23ae767323"
        if path == "dma_pusher.cpp" and git_blob(actual_owner) == "5fde3d41796a391f420d3f198ae57c23ae767323":
            # Reverse only the reviewed inter-list scheduler delta; then
            # apply the unchanged historical G20 source reconstruction.
            actual_owner = once(actual_owner, "bool DmaPusher::ResumeNativeInterlistFence() {\n    if (!native_interlist_fence) return true;\n    // The strict Vulkan fence retires on its independent fence thread.\n    // Park only this channel; never block the shared GPU command worker\n    // or hold the scheduler's execution lease while waiting for retirement.\n    if (system.IsShuttingDown() || !system.IsPoweredOn()) return false;\n    if (auto failure = ::Eden::PeekGpuFailure())\n        std::rethrow_exception(failure);\n    if (!native_interlist_fence->complete.load(std::memory_order_acquire))\n        return false;\n    native_interlist_fence.reset();\n    signal_sync = false;\n    return true;\n}\n\nbool DmaPusher::ResumeNativeAcquire() {\n    if (!ResumeNativeInterlistFence()) return false;\n    if (!puller.ResumeNativeAcquire(*this)) return false;", "bool DmaPusher::ResumeNativeAcquire() {\n    if (!puller.ResumeNativeAcquire(*this)) return false;")
            actual_owner = once(actual_owner, "    if (signal_sync && !synced)", "#ifdef PS5_NATIVE\n    if (signal_sync && native_interlist_fence) {\n        // Copy the shared state locally: shutdown/channel retirement may\n        // destroy this DmaPusher while the backend still owns its callback.\n        auto state = native_interlist_fence;\n        std::unique_lock lk(state->mutex);\n        while (!state->complete && !system.IsShuttingDown()) {\n            if (auto failure = ::Eden::PeekGpuFailure())\n                std::rethrow_exception(failure);\n            state->cv.wait_for(lk, std::chrono::milliseconds(10));\n        }\n        if (auto failure = ::Eden::PeekGpuFailure())\n            std::rethrow_exception(failure);\n        if (system.IsShuttingDown()) return false;\n        native_interlist_fence.reset();\n        signal_sync = false;\n        require_native_submission_lease();\n    }\n#endif\n\n    if (signal_sync && !synced)")
            actual_owner = once(actual_owner, "            // Queue one strict backend fence and park this channel until\n            // its callback retires. Other channels and worker commands can\n            // make progress in the meantime, without weakening ordering.\n", "            // Queue one strict backend fence and let the existing next-Step\n            // wait observe it. That wait checks IsShuttingDown every 10 ms,\n            // unlike ReleaseFences(true), whose async-fence callback wait is\n            // intentionally unbounded. This preserves real GPU retirement\n            // without making pthread_join depend on a hung guest fence.\n")
            actual_owner = once(actual_owner, "                    state->complete.store(true, std::memory_order_release);", "                    std::scoped_lock lk(state->mutex);\n                    state->complete = true;\n                    state->cv.notify_all();")
            assert git_blob(actual_owner) == "d42fbfe0a91f0e0598641ad9ca49ec9cf2d6a04f"
        if path == "dma_pusher.cpp" and git_blob(actual_owner) == "d42fbfe0a91f0e0598641ad9ca49ec9cf2d6a04f":
            actual_owner = replay_exact_hunks(actual_owner, DMA_SNAPSHOT_SUCCESSOR_REVERSE)
            assert git_blob(actual_owner) == "76eb30a7e58f17852069a05e2c12cd3c6521967f"
        if path == "engines/puller.cpp" and git_blob(actual_owner) in {
            "9e8a6201c7ee68ed9f8e59afecb5802bc5a21ae0",
            "86c9033baec612eda6ef89e5d2aee95149dd9921",
            "b4c20081a88742737dff2fc823c5ad45537e2dee",
            "c020ed48229f2b2e4bfdd20e477cc894ebac48e6",
            "5802ddfb5f7915f29963b9b2536011c14e298ccf",
            "e800fa9038c285c8bd5f925322b15cf5a51eda86",
            "dbea902ae6a97875c4114d60492f71e93031857b", "4698b1e657ee6a31ab889d1104282f4598bc91ff", "60bf69e1c81a5dc1464bc7413dce02b4e4d0b51f",
        }:
            reverse_shipping_puller(actual_owner)
        elif path == "dma_pusher.cpp" and git_blob(actual_owner) == "a8c95c51445ddafc2b8f42a92099359aae33e836":
            assert git_blob(expected_owner) == "bf6d179292a749e9be1e89c619803c4700407f90"
            restored = once(actual_owner, '#include "video_core/host1x/host1x.h"\n', '')
            begin = restored.index("#ifdef PS5_NATIVE\nbool DmaPusher::ResumeNativeAcquire() {")
            end = restored.index("void DmaPusher::DispatchCalls()", begin)
            assert git_blob(restored[:begin] + restored[end:]) == "c24623f5c2aaf1660f818004ff418354c36aacd9"
        elif path == "dma_pusher.cpp" and git_blob(actual_owner) == "c24623f5c2aaf1660f818004ff418354c36aacd9":
            # fab5ebbf is a reviewed successor after this G20 oracle: pin BOTH
            # complete versions. Exact hashes reject any unrelated source drift.
            assert git_blob(expected_owner) == "bf6d179292a749e9be1e89c619803c4700407f90"
            for marker in (
                "void DmaPusher::ResolveSplitMethod(GPUVAddr entry_address, bool park)",
                "bool DmaPusher::SplitResumesLater(const CommandList& list, std::size_t from) const",
                "parked_methods.clear();",
            ):
                assert marker in actual_owner, marker
        elif path == "dma_pusher.cpp" and git_blob(actual_owner) == "ac85a416ae9dd8cbe7cc641316bba2f6dc7979cf":
            # Current shipping owner successor of the original frozen G20
            # receipt. Approve only this immutable *complete* source blob:
            # native epoch leases, strict inter-list fences, CPU/GPU snapshot
            # invalidation and live suffix fetch supersede the old checksum.
            # Do NOT relax the historical byte-for-byte oracle for dev and
            # unmodified owners, or let a future unreviewed blob through.
            assert git_blob(expected_owner) == "bf6d179292a749e9be1e89c619803c4700407f90"
            for marker in (
                "bool DmaPusher::ResumeNativeAcquire() {",
                "void DmaPusher::RefreshQueuedNativeSnapshots() {",
                "NativeGpfifoFetchMapped(",
                "native_submission_lease->load(std::memory_order_acquire)",
                "const u64 epoch = NativeSnapshotEpoch();",
                "ProcessCommands(submitted.subspan(command_resume_offset));",
                "ProcessCommands(std::span<const CommandHeader>{",
                "native_snapshot_restart = false;",
                "SignalNativeFence([state]()",
                'FailNativeSubmission("Native GPFIFO command unmapped at GPU fetch");',
                'FailNativeSubmission("Native GPFIFO entry shortened during acquire");',
                "const bool native_channel =",
                "parked_methods.clear();",
            ):
                assert marker in actual_owner, marker
            assert actual_owner.count(
                'FailNativeSubmission("Native GPFIFO method on unbound subchannel")'
            ) == 2
            assert actual_owner.index("NativeGpfifoFetchMapped(") < actual_owner.index(
                "ProcessCommands(std::span<const CommandHeader>{"
            )
            assert 'throw std::runtime_error("Native GPFIFO command unmapped at GPU fetch")' not in actual_owner
        elif path == "dma_pusher.cpp" and git_blob(actual_owner) in {"5cf42158c7cc4462bc9a12a18b482cbd6de20bf8", "861e85c5edf0fe0f1a15f2a5ad47a84d4eb0452c", "76eb30a7e58f17852069a05e2c12cd3c6521967f", "5844017fe15693a7cb70dc9f187378454545872b"}:
            if git_blob(actual_owner) == "5844017fe15693a7cb70dc9f187378454545872b":
                # Reviewed successor carried by the Fermi2D/voice/RomFS lots:
                # keep the live native GPFIFO resume cursor and parked-method
                # replay guards without relaxing the historical oracle.
                for token in (
                    "bool DmaPusher::ResumeNativeAcquire() {",
                    "if (HasPendingNativeAcquire())",
                    "ProcessCommands(commands.subspan(command_resume_offset));",
                    "command_resume_offset = offset_before + index;",
                    "parked_methods.clear();",
                    "NativeGpfifoFetchMapped(",
                    'FailNativeSubmission("Native GPFIFO prefetch resume cursor invalid");',
                    'FailNativeSubmission("Native GPFIFO entry shortened during acquire");',
                    "const bool native_channel =",
                ):
                    assert token in actual_owner, token
                assert actual_owner.count(
                    'FailNativeSubmission("Native GPFIFO method on unbound subchannel")'
                ) == 2
            if git_blob(actual_owner) == "861e85c5edf0fe0f1a15f2a5ad47a84d4eb0452c":
                assert "rasterizer->ReleaseFences(true);" in actual_owner
            if git_blob(actual_owner) == "76eb30a7e58f17852069a05e2c12cd3c6521967f":
                # The reviewed shutdown successor replaced the blocking
                # ReleaseFences(true) call with a cancellable strict fence.
                assert "rasterizer->ReleaseFences(true);" not in actual_owner
            if git_blob(actual_owner) == "76eb30a7e58f17852069a05e2c12cd3c6521967f":
                assert "std::make_shared<NativeInterlistFenceState>()" in actual_owner
                assert "SignalNativeFence([state]()" in actual_owner
                assert "if (signal_sync && native_interlist_fence)" in actual_owner
                assert "SignalNativeFence([this]()" not in actual_owner
            # Reviewed shipping NS2 successor: queue revocation leases,
            # deferred SEM acquire, live GPFIFO mapping and GPU-fault
            # publication have extended the historical G20 snapshot.
            # Accept ONLY this complete vendor blob; older DEV and Puller
            # owners still require byte-for-byte parity with the oracle.
            assert git_blob(expected_owner) == "bf6d179292a749e9be1e89c619803c4700407f90"
            for marker in (
                "bool DmaPusher::ResumeNativeAcquire() {",
                "bool DmaPusher::SplitResumesLater(const CommandList& list, std::size_t from) const",
                "NativeGpfifoFetchMapped(",
                "Service::Nvidia::Devices::NativeGpuChannelRegistry::Instance().ReportFault(&channel_state);",
                "std::rethrow_exception(error);",
                'FailNativeSubmission("Native GPFIFO command unmapped at GPU fetch");',
                'FailNativeSubmission("Native GPFIFO prefetch resume cursor invalid");',
                'FailNativeSubmission("Native GPFIFO entry shortened during acquire");',
                "signal_sync = explicit_sync &&",
                "const bool native_channel =",
                "parked_methods.clear();",
            ):
                assert marker in actual_owner, marker
            assert actual_owner.count(
                'FailNativeSubmission("Native GPFIFO method on unbound subchannel")'
            ) == 2
            if git_blob(actual_owner) == "5844017fe15693a7cb70dc9f187378454545872b":
                assert actual_owner.index("NativeGpfifoFetchMapped(") < actual_owner.index(
                    "ProcessCommands(submitted.subspan(command_resume_offset));"
                )
            else:
                assert actual_owner.index("NativeGpfifoFetchMapped(") < actual_owner.index(
                    "ProcessCommands(headers);"
                )
            assert 'throw std::runtime_error("Native GPFIFO command unmapped at GPU fetch")' not in actual_owner
        elif path == "engines/puller.cpp" and git_blob(actual_owner) in {
            "17ba34e29be0db060ff7315e9eaae119cd181773",
            "fc3de28f326c971ccce388a49051a7cb5ff53385",
            "0bc6030e8fc8e2d92ea12085bbd24d9c854929f8",
            "0c8d079f93107b2ce1655ad4ce6350b236050413",
            "290cdb77f0c965e529b11845faa27c3cba289c51",
            "bf20b64ecfb7f729db04afc39d276594d01b74b6",
            "3888c01f16cd3cbcffa4dc43422d7fe3b9522e03",
            "fd99f6c6a5ab946f43df2555956869ec9d24e565",
                        "87e1fbbf799a9429688fb79004e72aabd7962d15",
            "3b57b2eabf48706d18bf3440275da307713609e5",
            "c7590569abefc66529db63b4d8738d7e2627c25e",
            "2f186df66763ef0b0a1c2d296c27ad8cf632a7a2",
        }:
            if git_blob(actual_owner) in {
                "bf20b64ecfb7f729db04afc39d276594d01b74b6",
                "3888c01f16cd3cbcffa4dc43422d7fe3b9522e03",
                "fd99f6c6a5ab946f43df2555956869ec9d24e565",
            }:
                # QMD V03_00 release formats: skip only an undecodable slot
                # and retire four-word payload fences instead of failing the
                # whole native worker (EglantinePS5 Orbitals #400).
                for token in ("const bool four_words = (flags >> 30) == 0;",
                              "VideoCommon::QueryPropertiesFlags::HasTimeout",
                              'if (error == "unsupported QMD release format")'):
                    assert token in actual_owner, token
            if git_blob(actual_owner) == "87e1fbbf799a9429688fb79004e72aabd7962d15":
                # Lot67 native QMD3 diagnostics: sample the first 32 prepare
                # attempts instead of 4; dispatch and rejection policy are
                # unchanged and stay covered by the generic markers below.
                for token in (
                    "const bool sample = n <= 32 || (n & (n - 1)) == 0;",
                    "EDEN_NS2_COMPUTE_PREPARE",
                ):
                    assert token in actual_owner, token
            if git_blob(actual_owner) == "3b57b2eabf48706d18bf3440275da307713609e5":
                # Lot68 diagnostics: report prepare and dispatch rejections
                # to stderr under PS5_NATIVE with separate bounded counts.
                for token in (
                    "const bool sample = n <= 32 || (n & (n - 1)) == 0;",
                    "EDEN_NS2_COMPUTE_PREPARE_REJECTED count=%u attempt=%u",
                    "EDEN_NS2_COMPUTE_DISPATCH count=%u accepted=%u reject=%u",
                ):
                    assert token in actual_owner, token
            if git_blob(actual_owner) == "2f186df66763ef0b0a1c2d296c27ad8cf632a7a2":
                # Reviewed successor: the four-word QMD V03_00 release now
                # queues its real GPU producer reservation through the strict
                # Query retirement and records provenance only when the
                # retired payload matches the guest request. This keeps
                # channel parking from being mistaken for CPU blocking.
                assert actual_owner.count("if (four_words) {") == 1
                four_word_branch = actual_owner.split("if (four_words) {", 1)[1].split(
                    "        const auto mirror =", 1)[0]
                for token in (
                    "BeginGpuSemaphoreRelease(",
                    "pusher.rasterizer->Query(",
                    "QueueNativeSemaphoreRelease(pusher, process_ticket, addr, *release_device,",
                    "Native QMD3 four-word release backing revoked after GPU submission",
                    "const u32 observed = memory->Read<u32>(addr);",
                    "if (observed == payload) {",
                    "RecordGpuSemaphoreValue(",
                    "EndGpuSemaphoreRelease(",
                ):
                    assert token in four_word_branch, token
                assert four_word_branch.index("BeginGpuSemaphoreRelease(") < (
                    four_word_branch.index("pusher.rasterizer->Query(")
                )
                assert four_word_branch.index("pusher.rasterizer->Query(") < (
                    four_word_branch.index("QueueNativeSemaphoreRelease(pusher, process_ticket, addr, *release_device,")
                )
            if git_blob(actual_owner) == "c7590569abefc66529db63b4d8738d7e2627c25e":
                # Lot71 diagnostics: include block and shared memory bytes
                # on native compute dispatch rejections.
                for token in (
                    "EDEN_NS2_COMPUTE_DISPATCH count=%u accepted=%u reject=%u program=%llx grid=%u,%u,%u block=%u,%u,%u shared=%u",
                    "launch->block[0], launch->block[1], launch->block[2],",
                ):
                    assert token in actual_owner, token
            if git_blob(actual_owner) == "fd99f6c6a5ab946f43df2555956869ec9d24e565":
                # Ampere MME DMA write/reduction/sync (0x159/0x15a/0x15c) on
                # the native 3D MME path. Guest writes and DRAM stay staged
                # until the whole macro validates; unknown DMA spans fail
                # closed before any guest memory is touched.
                for token in (
                    "constexpr u32 DmaWrite = 0x159;",
                    "constexpr u32 DmaReduction = 0x15a;",
                    "constexpr u32 DmaSync = 0x15c;",
                    "MME DMA write guest range unmapped",
                    "MME DMA reduction guest range unmapped",
                    "MME DMA write guest mapping changed",
                    "Tegra::TuringMacroInterpreter::ApplyDmaReduction<u64, s64>",
                    "Tegra::TuringMacroInterpreter::ApplyDmaReduction<u32, s32>",
                    "pusher.memory_manager.WriteBlock(",
                ):
                    assert token in actual_owner, token
            if git_blob(actual_owner) == "3888c01f16cd3cbcffa4dc43422d7fe3b9522e03":
                # C76F SEMAPHORED RELEASE_SIZE=0: full 16-byte payload u64 at
                # +0 and timestamp u64 at +8 under strict Vulkan retirement;
                # unknown controls keep their exact control diagnostic.
                for token in (
                    "NativeSemaphore::IsLegacyRelease16Byte(control)",
                    "const size_t access_size = legacy_16byte ? 16U : sizeof(u32);",
                    "IsFullyMappedRange(address, access_size)",
                    "memory->GetPointer(address + sizeof(u64))",
                    "memory->Write<u64>(address + sizeof(u64), timestamp)",
                    "memory->Write<u64>(address, static_cast<u64>(value))",
                    "Ampere SEMAPHORED: unsupported control=0x%x",
                    "outcome.failure_x, outcome.failure_y",
                ):
                    assert token in actual_owner, token
            if git_blob(actual_owner) == "290cdb77f0c965e529b11845faa27c3cba289c51":
                # Diagnostic-only successor: the unreserved shim failure text
                # now carries address/id/epoch/operation/control/shim/stride
                # and still fails the channel on the same guards.
                for token in ("Ampere SEM_EXECUTE: shim counter not reserved ",
                              "address=0x%llx id=0x%x epoch=0x%llx operation=0x%x control=0x%x ",
                              "shim=0x%llx stride=0x%x",
                              "counters.GetNativeShimEpoch(*id) != epoch",
                              "invalid or writable shim access"):
                    assert token in actual_owner, token
            if git_blob(actual_owner) in {"0bc6030e8fc8e2d92ea12085bbd24d9c854929f8",
                                          "0c8d079f93107b2ce1655ad4ce6350b236050413"}:
                for token in ("NativeShimContains(dma_pusher, address)",
                              "GetNativeRetiredShimValue(*id)",
                              "counters.GetNativeShimEpoch(*id) != pending.shim_epoch",
                              "invalid or writable shim access"):
                    assert token in actual_owner, token
            if git_blob(actual_owner) in {"fc3de28f326c971ccce388a49051a7cb5ff53385",
                                          "0bc6030e8fc8e2d92ea12085bbd24d9c854929f8"}:
                # Exact C76F successor after the real Ring Racers 0x7 fault.
                # Preserve the frozen owner and all existing invariants.
                for token in (
                    "NativeSemaphore::DecodeLegacyControl(control)",
                    "NativeSemaphore::LegacyAddress(regs.reg_array[4], regs.reg_array[5])",
                    "regs.reg_array[legacy_trigger ? 6 : 0x19]",
                    "ProcessNativeSemaphoreExecute(dma_pusher, method_call.argument, true);",
                ):
                    assert token in actual_owner, token
                dispatch = actual_owner.split("void Puller::CallPullerMethod(", 1)[1].split(
                    "// Research-only native Ampere 3D MME.", 1)[0]
                assert "#ifdef PS5_NATIVE" not in dispatch
                assert dispatch.count("reject_unsupported_native();") == 5
            if git_blob(actual_owner) == "0c8d079f93107b2ce1655ad4ce6350b236050413":
                # Exact C76F successor after the real NS2 DKB/Pokopia MEM_OP_D
                # (method 0xd sub 6) fault. Native MEM_OP_A/C only store
                # controls; MEM_OP_D maps each documented L2/TLB operation to
                # one host cache flush plus fence retirement. Unknown
                # operations stay refused with the exact argument, and NS1
                # keeps its historical policy.
                for token in (
                    "NativeSemaphore::DecodeLegacyControl(control)",
                    "NativeSemaphore::LegacyAddress(regs.reg_array[4], regs.reg_array[5])",
                    "regs.reg_array[legacy_trigger ? 6 : 0x19]",
                    "ProcessNativeSemaphoreExecute(dma_pusher, method_call.argument, true);",
                    "const u32 operation = method_call.argument >> 27;",
                    "arg=0x%08x",
                ):
                    assert token in actual_owner, token
                dispatch = actual_owner.split("void Puller::CallPullerMethod(", 1)[1].split(
                    "// Research-only native Ampere 3D MME.", 1)[0]
                assert "#ifdef PS5_NATIVE" not in dispatch
                assert dispatch.count("reject_unsupported_native();") == 4
                memop = dispatch.split("case BufferMethods::MemOpC:", 1)[1].split(
                    "case BufferMethods::SemaphoreAcquire:", 1)[0]
                assert memop.index("if (!known_operation)") < memop.index(
                    "InvalidateGPUCache();")
                assert memop.index("InvalidateGPUCache();") < memop.index("ReleaseFences();")
            # The shipping P0/P1 Puller has added native C797/C7C0,
            # transactional TU104 MME/CBUF reads, and async semaphore
            # retirement since the frozen G20 NS1/NS2 snapshot.
            # Recognize ONLY its exact reviewed complete blob, with
            # executable owner, native-channel and rollback protections.
            # Keep all old G20 reverse transforms and DEV byte parity as-is.
            for marker in (
                "void Puller::ProcessBindMethod(DmaPusher& dma_pusher",
                "void Puller::CallNative3D(DmaPusher& pusher, u32 method,",
                "native_3d->ExecuteStagedWithEffects(",
                "Tegra::NativeMmeCbufWriteOverlay staged_cbuf_writes;",
                "staged_cbuf_writes.StageIfCbufData(",
                "staged_cbuf_writes.Apply(source,",
                "if (!Service::Nvidia::Devices::NativeGpuChannelRegistry::Instance().IsNative(",
                'FailNativeSubmission("Native Ampere 3D macro channel unavailable")',
                'fail("native macro interrupted by ordinary GPU register write");',
                "void Puller::CallNativeCompute(DmaPusher& pusher,",
                "bool Puller::ResumeNativeAcquire(",
                "void Puller::ProcessNativeSemaphoreExecute",
                "void Puller::ProcessFenceActionMethod(DmaPusher& dma_pusher)",
            ):
                assert marker in actual_owner, marker
            assert actual_owner.index("staged_cbuf_writes.StageIfCbufData(") < (
                actual_owner.index("NativeMME::ProjectNative3DRegisterEffects(")
            )
            assert actual_owner.index("pusher.memory_manager.ReadBlock(source, data.data(), bytes);") < (
                actual_owner.index("staged_cbuf_writes.Apply(source,")
            )
            assert actual_owner.index("native_3d->ExecuteStagedWithEffects(") < (
                actual_owner.index("if (!outcome.success || bad_read)")
            )
            assert "void Puller::ProcessSemaphoreAcquire" in expected_owner
        else:
            assert actual_owner == expected_owner, path
assert "foreach(unit dma_pusher engines/puller)" not in CMAKE
assert 'write_derived("${PORT_BUILD_DIR}/${unit_name}.cpp" "${command_source}")' not in CMAKE
for marker in ('list(REMOVE_ITEM video_sources dma_pusher.cpp engines/puller.cpp)',
               'list(APPEND video_sources "${EDEN_MAINTAINED_GPU_DMA}" "${EDEN_MAINTAINED_GPU_PULLER}")',
               'target_include_directories(video_core PRIVATE "${EDEN_PORT_DIR}")',
               ):
    assert marker in CMAKE, marker
assert 'dma_pusher_dev.cpp' not in CMAKE
assert 'engines/puller_dev.cpp' not in CMAKE
print("ENCORE_G20_GUEST_GPU_PARITY_PASS normal=2 dev=2")
