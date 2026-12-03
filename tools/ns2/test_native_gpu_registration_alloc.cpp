// SPDX-FileCopyrightText: Copyright 2026 Eden Encore Project
// SPDX-License-Identifier: GPL-3.0-or-later
// Host execution of real process/channel/graphics/compute GPU registry owners.
#include <atomic>
#include <cassert>
#include <cstddef>
#include <cstdint>
#include <cstdlib>
#include <new>

#include "core/hle/service/nvdrv/devices/native_gpu_channel_registry.h"

namespace Kernel { class KProcess {}; }
namespace Tegra::Control { struct ChannelState {}; }

namespace {
std::atomic<bool> fail_next_allocation{false};
void FailOnce() { fail_next_allocation.store(true, std::memory_order_relaxed); }
void ConfirmConsumed() { assert(!fail_next_allocation.load(std::memory_order_relaxed)); }
} // namespace
void* operator new(std::size_t size) {
    if (fail_next_allocation.exchange(false, std::memory_order_relaxed))
        throw std::bad_alloc{};
    if (void* ptr=std::malloc(size ? size : 1)) return ptr;
    throw std::bad_alloc{};
}
void operator delete(void* ptr) noexcept { std::free(ptr); }
void operator delete(void* ptr,std::size_t) noexcept { std::free(ptr); }

int main() {
    using namespace Service::Nvidia::Devices;
    auto& processes=NativeGpuProcessRegistry::Instance();
    auto& channels=NativeGpuChannelRegistry::Instance();
    Kernel::KProcess process{}, other_process{};
    Tegra::Control::ChannelState channel{}, other_channel{};
    int graphics{}, compute{}, second_graphics{}, second_compute{};
    assert(processes.Count()==0);
    // 1. Process registration does not publish an empty epoch after failure.
    FailOnce();
    assert(!processes.Register(&process));
    ConfirmConsumed();
    assert(processes.Count()==0 && !processes.CaptureTicket(&process));
    assert(processes.Register(&process));
    const auto process_ticket=processes.CaptureTicket(&process);
    assert(process_ticket && process_ticket->generation==1);
    // 2. Failed channel map insertion must not consume a new generation.
    FailOnce();
    assert(!channels.Bind(&channel,&process));
    ConfirmConsumed();
    assert(!channels.IsNative(&channel));
    assert(channels.Bind(&channel,&process));
    const auto ticket=channels.CaptureTicket(&channel);
    assert(ticket && ticket->generation==process_ticket->generation &&
           ticket->channel_generation==1);
    // 3. Engine binds reject guest-controlled map allocation failures,
    // without publishing the engine or poisoning an existing channel.
    FailOnce();
    assert(!channels.BindGraphicsEngine(&channel,&graphics,2));
    ConfirmConsumed();
    assert(!channels.CaptureGraphicsTicket(&graphics));
    assert(channels.IsCurrent(&channel,*ticket));
    assert(channels.BindGraphicsEngine(&channel,&graphics,2));
    const auto graphics_ticket=channels.CaptureGraphicsTicket(&graphics);
    assert(graphics_ticket && graphics_ticket->channel_generation==1);
    FailOnce();
    assert(!channels.BindComputeEngine(&channel,&compute,4));
    ConfirmConsumed();
    assert(!channels.CaptureComputeTicket(&compute));
    assert(channels.BindComputeEngine(&channel,&compute,4));
    const auto compute_ticket=channels.CaptureComputeTicket(&compute);
    assert(compute_ticket && channels.IsComputeCurrent(&compute,*compute_ticket));
    assert(channels.IsGraphicsCurrent(&graphics,*graphics_ticket));
    // 4. A distinct process registration can fail without invalidating
    // existing channel/engine process epochs.
    FailOnce();
    assert(!processes.Register(&other_process));
    ConfirmConsumed();
    assert(processes.Count()==1 && channels.IsCurrent(&channel,*ticket) &&
           channels.IsComputeCurrent(&compute,*compute_ticket) &&
           channels.IsGraphicsCurrent(&graphics,*graphics_ticket));
    // Same-channel rebind is an existing map node and must not allocate.
    assert(channels.Bind(&channel,&process));
    // 5. Once unbound, all captured shader tickets stay invalid even if the
    // same pointer/guest process is reintroduced with a new channel epoch.
    channels.Unbind(&channel);
    assert(!channels.IsNative(&channel));
    assert(!channels.IsGraphicsCurrent(&graphics,*graphics_ticket));
    assert(!channels.IsComputeCurrent(&compute,*compute_ticket));
    assert(channels.Bind(&channel,&process));
    const auto reopened=channels.CaptureTicket(&channel);
    assert(reopened && reopened->channel_generation==2);
    assert(!channels.IsCurrent(&channel,*ticket));
    assert(!channels.CaptureGraphicsTicket(&graphics));
    assert(!channels.CaptureComputeTicket(&compute));
    // 6. A failed second channel cannot corrupt first channel’s bindings.
    FailOnce();
    assert(!channels.Bind(&other_channel,&process));
    ConfirmConsumed();
    assert(channels.IsCurrent(&channel,*reopened) && !channels.IsNative(&other_channel));
    assert(channels.Bind(&other_channel,&process));
    const auto sibling=channels.CaptureTicket(&other_channel);
    assert(sibling && sibling->channel_generation==3);
    assert(channels.BindGraphicsEngine(&channel,&second_graphics,1));
    assert(channels.BindComputeEngine(&other_channel,&second_compute,1));
    channels.Unbind(&other_channel);
    assert(channels.IsCurrent(&channel,*reopened));
    assert(!channels.CaptureComputeTicket(&second_compute));
    // A reserved producer starts invalid. Its real completion must publish
    // into the same slot, even when every slot has a pending release.
    constexpr std::uint64_t gpu_base=0x10000, device_base=0x20000;
    constexpr auto capacity=NativeGpuProcessRegistry::MaxGpuSemaphoreValues;
    for (std::size_t i=0; i<capacity; ++i)
        assert(processes.BeginGpuSemaphoreRelease(*process_ticket,gpu_base+i*4,device_base+i*4));
    assert(!processes.BeginGpuSemaphoreRelease(*process_ticket,gpu_base+capacity*4,device_base+capacity*4));
    processes.RecordGpuSemaphoreValue(*process_ticket,gpu_base,device_base,7);
    assert(processes.IsGpuProducedSemaphoreValue(*process_ticket,gpu_base,device_base,7));
    assert(processes.HasPendingGpuSemaphoreRelease(*process_ticket,gpu_base,device_base));
    assert(processes.BeginGpuSemaphoreRelease(*process_ticket,gpu_base,device_base));
    processes.EndGpuSemaphoreRelease(*process_ticket,gpu_base,device_base);
    assert(processes.HasPendingGpuSemaphoreRelease(*process_ticket,gpu_base,device_base));
    processes.EndGpuSemaphoreRelease(*process_ticket,gpu_base,device_base);
    assert(!processes.HasPendingGpuSemaphoreRelease(*process_ticket,gpu_base,device_base));
    assert(processes.IsGpuProducedSemaphoreValue(*process_ticket,gpu_base,device_base,7));
    // CPU overwrite invalidates provenance; the next real GPU release restores it.
    assert(!processes.IsGpuProducedSemaphoreValue(*process_ticket,gpu_base,device_base,8));
    assert(!processes.IsGpuProducedSemaphoreValue(*process_ticket,gpu_base,device_base,7));
    assert(processes.BeginGpuSemaphoreRelease(*process_ticket,gpu_base,device_base));
    processes.RecordGpuSemaphoreValue(*process_ticket,gpu_base,device_base,9);
    assert(processes.IsGpuProducedSemaphoreValue(*process_ticket,gpu_base,device_base,9));
    processes.EndGpuSemaphoreRelease(*process_ticket,gpu_base,device_base);
    assert(!processes.IsGpuProducedSemaphoreValue(*process_ticket,gpu_base+0x1000,device_base,9));
    assert(!processes.IsGpuProducedSemaphoreValue(*process_ticket,gpu_base,device_base+4,9));
    for (std::size_t i=1; i<capacity; ++i)
        processes.EndGpuSemaphoreRelease(*process_ticket,gpu_base+i*4,device_base+i*4);
    // Two distinct GPU virtual addresses can alias the same physical word.
    // The value can pass through an exact acquire between scheduler turns.
    constexpr std::uint64_t wait_va=0x50000, release_va=0x60000, word=0x70000;
    const auto channel_generation=reopened->channel_generation;
    assert(processes.RegisterSemaphoreWaiter(*process_ticket,&channel,channel_generation,
                                             wait_va,word,5,0));
    assert(processes.Register(&other_process));
    const auto other_ticket=processes.CaptureTicket(&other_process);
    assert(other_ticket);
    processes.RecordGpuSemaphoreValue(*other_ticket,release_va,word,5);
    processes.RecordGpuSemaphoreValue({&process,0},release_va,word,5);
    processes.RecordGpuSemaphoreValue(*process_ticket,release_va+4,word+4,5);
    processes.RecordGpuSemaphoreValue(*process_ticket,release_va,word,4);
    assert(!processes.ConsumeSemaphoreWaiterLatch(*process_ticket,&channel,channel_generation,
                                                  wait_va,word));
    processes.RecordGpuSemaphoreValue(*process_ticket,release_va,word,5);
    processes.RecordGpuSemaphoreValue(*process_ticket,release_va,word,6);
    assert(!processes.ConsumeSemaphoreWaiterLatch(*process_ticket,&other_channel,channel_generation,
                                                  wait_va,word));
    assert(!processes.ConsumeSemaphoreWaiterLatch(*process_ticket,&channel,channel_generation+1,
                                                  wait_va,word));
    assert(!processes.ConsumeSemaphoreWaiterLatch(*process_ticket,&channel,channel_generation,
                                                  release_va,word));
    assert(!processes.ConsumeSemaphoreWaiterLatch(*process_ticket,&channel,channel_generation,
                                                  wait_va,word+4));
    assert(processes.ConsumeSemaphoreWaiterLatch(*process_ticket,&channel,channel_generation,
                                                 wait_va,word));
    assert(!processes.ConsumeSemaphoreWaiterLatch(*process_ticket,&channel,channel_generation,
                                                  wait_va,word));
    // VI2's advisory producer classification follows the same backing word
    // as the latch, but exact-VA accounting and retired provenance stay separate.
    constexpr std::uint64_t idle_va=0x81000, alias_va=0x83000, shared_word=0x91000;
    assert(!processes.HasPendingGpuSemaphoreRelease(*process_ticket,idle_va,shared_word));
    assert(processes.BeginGpuSemaphoreRelease(*process_ticket,idle_va,shared_word));
    processes.EndGpuSemaphoreRelease(*process_ticket,idle_va,shared_word);
    assert(processes.BeginGpuSemaphoreRelease(*process_ticket,alias_va,shared_word));
    assert(processes.HasPendingGpuSemaphoreRelease(*process_ticket,alias_va,shared_word));
    assert(processes.HasPendingGpuSemaphoreRelease(*process_ticket,idle_va,shared_word));
    assert(!processes.HasPendingGpuSemaphoreRelease(*process_ticket,idle_va,shared_word+4));
    assert(!processes.HasPendingGpuSemaphoreRelease(*other_ticket,idle_va,shared_word));
    assert(!processes.HasPendingGpuSemaphoreRelease({&process,other_ticket->generation},idle_va,shared_word));
    assert(!processes.IsGpuProducedSemaphoreValue(*process_ticket,idle_va,shared_word,0));
    assert(processes.BeginGpuSemaphoreRelease(*process_ticket,idle_va,shared_word));
    processes.EndGpuSemaphoreRelease(*process_ticket,idle_va,shared_word);
    assert(processes.HasPendingGpuSemaphoreRelease(*process_ticket,idle_va,shared_word));
    processes.EndGpuSemaphoreRelease(*process_ticket,alias_va,shared_word);
    assert(!processes.HasPendingGpuSemaphoreRelease(*process_ticket,idle_va,shared_word));
    assert(!processes.HasPendingGpuSemaphoreRelease(*process_ticket,alias_va,shared_word));
    assert(processes.BeginGpuSemaphoreRelease(*other_ticket,alias_va,shared_word));
    assert(!processes.HasPendingGpuSemaphoreRelease(*process_ticket,idle_va,shared_word));
    processes.EndGpuSemaphoreRelease(*other_ticket,alias_va,shared_word);
    processes.Unregister(&other_process);
    channels.Unbind(&channel);
    processes.Unregister(&process);
    assert(processes.Count()==0 && !processes.IsCurrent(*process_ticket));
    assert(!channels.IsCurrent(&channel,*reopened));
    return 0;
}
