# NS2 host guard coverage restored on 2026-12-27

This note records the behavior that the repaired host guards now check. It
covers the work on branch `freebuff/7a2bc7308ece49d1ae9e644d` at
`4bf418f78323e168266fc2bb2cd5935c113fc139`. It does not claim a PS5 console
run or a full native game render.

## Coverage restored

| Guard | Behavior now checked |
| --- | --- |
| `tools/ns2/test_process_run_source.py` | An NS2 launch error with an active trace PID removes both handles (`removals==2`), removes both file-system objects (`filesystem.removed==2`) and keeps `active_pid==100`. |
| `tools/ns2/check_native_gpu_pte_remap_host.py` | `MappingCallbackLease::allowed` is togglable. The fixture tests small and big page out-of-bounds mappings and a mapping without a lease. |
| `tools/ns2/check_native_gpu_create_as_host.py` | The check extracts the real `EnsureNativeEpochCurrent` body and tests generation 0, a missing ticket and a null process. |
| `tools/ns2/check_native_gpu_worker_mapping_ipc_host.py` | `PromoteNativeIdentity4K` is separated and tested for ledger rollback, success and unmap cleanup (`unmap_calls==4`). |
| `tools/ns2/check_native_vi2_oom_host.py` | `PresentMap.valid` accepts an invalid NVMap backing (`ResultInvalidState`, `owners==0`, `attaches==0`). A partial handle duplication (`count=2`, `fail_after=1`) returns `ResultOutOfResource` and frees the one duplicate. |
| `tools/check-deferred-native-bridge-contract.py` | M07 checks `OnCPUWrite`, the try-lock/enqueue fallback, shipping deferred page caching, `UnmapMemory`, `OnCacheInvalidation`/`OnCacheInvalidations`, and their call order for both shipping and deferred selections. |
| `tools/ns2/check_astc_scratch_owner.py` | The ASTC scratch trim anchor is limited to `TextureCache<P>::TickFrame`. |
| `tools/ns2/check_egl_astc_texture_cache.py` | The legacy source hash is pinned to `d2103ef85222147addc32eed659bc00a42b21530`. |
| `tools/ns2/check_native_nvdrv_allocation_range_host.py` | The number of `NativeGpuAllocation::FindContaining` call sites is exact (`== 9`). |
| `tools/ns2/check_native_ampere_semaphore_host.py` | `native_acquire` allows only the two exact `LogNativeAcquirePark` guards. |
| `tools/ns2/check_native_ampere_sem_real_vulkan_host.py` | The owner contains exactly three complete `PS5_NATIVE` blocks: the helper and its two calls. |
| `tools/ns2/check_retired_am_graphics_scale.py` | The retired path is built without writing the forbidden literal, so the check does not trip itself. |
| `tools/ns2/check_native_video_real_ffmpeg_frame_host.py` | `AssertFailSoftImpl()` aborts instead of returning silently, and the check uses pinned fmt 12.1.0 headers. |
| `tools/check-vulkan-deferred-copy-ownership-host.py` | The unused `probes` binding is gone. |
| `tools/ns2/native_astc_vendor_parity.py` | The file keeps only the current helpers (`git_blob`, `once`, full-clear and active-image-page reversal, checked ASTC reversal, gated-block removal, `normalized`) and semantic assertions for the `.inc`, headers and guarded blocks. About 669 lines of dead historical normalization were removed. |

## Limits

- These are host checks. They do not run the PS5 console or a full native game.
- Real Clang and GCC coverage is provided by the Linux CI runs. A real
  Ubuntu Clang 18.1.3 was used for local spot checks in untracked
  `.build-local`; it is not committed.
- The restored coverage does not prove every historical oracle path. Old
  whole-file hashes remain intentional fail-closed checks on their pinned
  inputs.
