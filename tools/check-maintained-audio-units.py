#!/usr/bin/env python3
"""Validate maintained audio source parity with the pinned emulator snapshot.

The test does not claim audio timing, frame sync, or gameplay correctness.
"""
from pathlib import Path

root=Path(__file__).resolve().parents[1]
base=root/"vendor/sources/eden/src"
active=root/"vendor/encore-active/eden/src"
cmake=(root/"headless/CMakeLists.txt").read_text()

original=(base/"audio_core/sink/sink_details.cpp").read_text()
needle="    return GetOutputSinkDetails(sink_id).factory(device_id);"
updated='    if (device_id == "ps5") return std::make_unique<Eden::AudioSink>();\n'+needle
assert original.count(needle)==1
expected='#include "devices.h"\n'+original.replace(needle,updated)
assert (active/"audio_core/sink/sink_details.cpp").read_text()==expected

original=(base/"audio_core/renderer/voice/voice_info.cpp").read_text()
needle="flags |= u16(params.flags.IsVoicePitchAndSrcSkippedSupported);"
updated="flags |= u16(params.flags.IsVoicePitchAndSrcSkippedSupported) << 1;"
assert original.count(needle)==1
expected_voice=original.replace(needle,updated)
# Preserve byte-for-byte pinned parity except for the known native audio-flag
# adjustment and the bounded PCM offset arithmetic correction.
voice_namespace="namespace AudioCore::Renderer {\n"
helper="""\nnamespace {
// Guard offset products without signed multiplication or wrap-around.
// Positive sample strides are fixed by the format, and division here is a
// compile-time constant (2 or 4) in both PCM cases.
constexpr bool PcmOffsetsWithinBuffer(s32 start, s32 end, u64 bytes, u32 sample_bytes) noexcept {
    return sample_bytes != 0 && start >= 0 && end >= 0 &&
           static_cast<u64>(start) <= bytes / sample_bytes &&
           static_cast<u64>(end) <= bytes / sample_bytes;
}
} // namespace
"""
assert expected_voice.count(voice_namespace)==1
expected_voice=expected_voice.replace(voice_namespace,voice_namespace+helper)
for pcm in ("PCM16","PCMFloat"):
    before=( "        if (wave_buffer_internal.start_offset * byte_size > wave_buffer_internal.size ||\n"
             "            wave_buffer_internal.end_offset * byte_size > wave_buffer_internal.size) {\n"
             f'            LOG_ERROR(Service_Audio, "Invalid {pcm} start/end wavebuffer sizes!");' )
    after=( "        if (!PcmOffsetsWithinBuffer(wave_buffer_internal.start_offset, wave_buffer_internal.end_offset,\n"
            "                                    wave_buffer_internal.size, byte_size)) {\n"
            f'            LOG_ERROR(Service_Audio, "Invalid {pcm} start/end wavebuffer sizes!");' )
    assert expected_voice.count(before)==1,pcm
    expected_voice=expected_voice.replace(before,after)
voice_lot28_rewrites = (
    (
        """    if (ShouldUpdateParameters(params)) {
        data_unmapped = !pool_mapper.TryAttachBuffer(error_info, data_address,
                                                     params.src_data_address, params.src_data_size);
    } else {""",
        """    if (sample_format == SampleFormat::Adpcm && params.src_data_size != sizeof(AdpcmCoefficients)) {
        data_address.Setup(0, 0);
        data_unmapped = true;
        error_info.error_code = Service::Audio::ResultInvalidUpdateInfo;
        error_info.address = params.src_data_address;
    } else if (ShouldUpdateParameters(params)) {
        data_unmapped = !pool_mapper.TryAttachBuffer(error_info, data_address,
                                                     params.src_data_address, params.src_data_size);
    } else {""",
    ),
    (
        """    wave_buffer.start_offset = wave_buffer_internal.start_offset;""",
        """    const bool has_adpcm_context = sample_format_ == SampleFormat::Adpcm &&
                                   behavior.IsAdpcmLoopContextBugFixed() &&
                                   wave_buffer_internal.context_address != 0;
    if (has_adpcm_context && wave_buffer_internal.context_size != sizeof(VoiceState::AdpcmContext)) {
        error_info[1].error_code = Service::Audio::ResultInvalidUpdateInfo;
        error_info[1].address = wave_buffer_internal.context_address;
        return;
    }

    wave_buffer.start_offset = wave_buffer_internal.start_offset;""",
    ),
    (
        """    if (sample_format_ == SampleFormat::Adpcm && behavior.IsAdpcmLoopContextBugFixed() &&
        wave_buffer_internal.context_address != 0) {""",
        """    if (has_adpcm_context) {""",
    ),
)
for before, after in voice_lot28_rewrites:
    assert expected_voice.count(before)==1
    expected_voice=expected_voice.replace(before,after)
assert (active/"audio_core/renderer/voice/voice_info.cpp").read_text()==expected_voice

# Historical native sink-stream translation-unit parity. Do not use CMake
# string rewriting or alter the release audio semantics while consolidating.
original=(base/"audio_core/sink/sink_stream.cpp").read_text()
rewrite_cases=(
    ('        std::vector<s16> new_samples(samples.size() / system_channels * device_channels);', "        // AppendBuffer does not call back into producers. Reuse this thread's\n        // expansion storage across streams while preserving one PCM publication.\n        thread_local std::vector<s16> new_samples;\n        new_samples.assign(samples.size() / system_channels * device_channels, 0);"),
    ("    if (type == StreamType::In)\n        return;", "    if (type == StreamType::In)\n        return;\n    static_assert(std::is_same_v<decltype(samples_buffer), Common::RingBuffer<s16, 0x10000>>);\n    if (buffer.frames * device_channels > 0x10000 - samples_buffer.Size())\n        throw std::overflow_error(\"Audio PCM queue capacity exceeded\");"),
    ("        samples_buffer.Push(new_samples);", "        if (system_channels == 1 && device_channels == 2) {\n            for (std::size_t i = 0; i < new_samples.size(); i += 2) new_samples[i + 1] = new_samples[i];\n        }\n        samples_buffer.Push(new_samples);"),
    ("    std::memcpy(last_frame.data(), &output_buffer[(frames_written - 1) * frame_size], frame_size_bytes);", ""),
    ("        samples_buffer.Pop(&output_buffer[frames_written * frame_size], frames_available * frame_size);", "        samples_buffer.Pop(&output_buffer[frames_written * frame_size], frames_available * frame_size);\n        if (frames_available) std::memcpy(last_frame.data(), &output_buffer[(frames_written + frames_available - 1) * frame_size], frame_size_bytes);"),
    # Eglantine #1302: observe render callback demand and size the playback queue to it.
    ("        return;\n    }\n\n    while (frames_written < num_frames) {", "        return;\n    }\n\n    if (type == StreamType::Render) {\n        render_callback_demand.Observe(num_frames);\n    }\n\n    while (frames_written < num_frames) {"),
    ("u64 SinkStream::GetExpectedPlayedSampleCount() {\n", "u32 SinkStream::GetQueueLimit() const {\n    return PlaybackQueueLimit(max_queue_size, QueueWaitExtraBlocks);\n}\n\nu32 SinkStream::PlaybackQueueLimit(u32 minimum_blocks, u32 extra_blocks) const {\n    return ComputePlaybackQueueLimit(render_callback_demand.RequestFrames(), TargetSampleCount,\n                                     device_channels, SampleBufferCapacity, minimum_blocks,\n                                     extra_blocks);\n}\n\nu64 SinkStream::GetExpectedPlayedSampleCount() {\n"),
    ("void SinkStream::WaitFreeSpace(std::stop_token stop_token) {\n    std::unique_lock lk{release_mutex};\n\n    auto can_continue = [this]() {\n        return paused || queued_buffers < max_queue_size;\n    };\n\n    release_cv.wait_for(lk, std::chrono::milliseconds(7), can_continue);\n\n    if (queued_buffers > max_queue_size + 3) {\n        release_cv.wait(lk, stop_token, can_continue);\n    }\n}", "void SinkStream::WaitFreeSpace(std::stop_token stop_token) {\n    const u32 limit = PlaybackQueueLimit(max_queue_size, QueueWaitExtraBlocks);\n    std::unique_lock lk{release_mutex};\n\n    auto can_continue = [this, limit]() {\n        return paused || queued_buffers < limit;\n    };\n\n    release_cv.wait_for(lk, std::chrono::milliseconds(7), can_continue);\n\n    if (queued_buffers >= limit + QueueWaitExtraBlocks) {\n        if (!can_continue()) {\n            WaitingForSpace();\n        }\n        release_cv.wait(lk, stop_token, can_continue);\n    }\n}"),
)
for old,new in rewrite_cases:
    assert original.count(old)==1, ("pinned sink stream drift",old)
    original=original.replace(old,new)
assert (active/"audio_core/sink/sink_stream.cpp").read_text() == '#include <stdexcept>\n'+original
queue_limit = (active/"audio_core/sink/playback_queue_limit.h").read_text()
assert "class RenderCallbackDemand {" in queue_limit
assert "ComputePlaybackQueueLimit(" in queue_limit
assert "common/common_types.h" in (active/"audio_core/sink/sink_stream.h").read_text()
assert 'set(EDEN_MAINTAINED_SINK_STREAM' in cmake
assert 'if(NOT EXISTS "${EDEN_MAINTAINED_SINK_STREAM}")' in cmake

# NS2 audio REV?/REv? normalization is one maintained translation-unit
# override. Authenticate it against the frozen source and require CMake to
# remove the pinned owner before appending the active one.
info_original=(base/"audio_core/renderer/behavior/info_updater.cpp").read_text()
info_old="""    if (in_params->revision != behaviour_.GetUserRevision()) {
        return Service::Audio::ResultInvalidUpdateInfo;
    }"""
info_new="""    // Switch 2 opens the renderer with an uppercase REV? tag but can
    // submit update buffers tagged REv? for the same numeric revision.
    // Compare the decoded revision number exactly as Lichii/Eglantine do;
    // Switch 1 tags decode to the same value and keep their existing ABI.
    if (GetRevisionNum(in_params->revision) !=
        GetRevisionNum(behaviour_.GetUserRevision())) {
        return Service::Audio::ResultInvalidUpdateInfo;
    }"""
assert info_original.count(info_old)==1
info_expected = info_original.replace(info_old, info_new)
info_expected_rewrites = (
    (
        'Result InfoUpdater::UpdateVoiceChannelResources(VoiceContext& voice_context) {\n    const auto voice_count{voice_context.GetCount()};\n    std::span<const VoiceChannelResource::InParameter> in_params{\n        reinterpret_cast<const VoiceChannelResource::InParameter*>(input), voice_count};\n',
        'Result InfoUpdater::UpdateVoiceChannelResources(VoiceContext& voice_context) {\n    const auto voice_count{voice_context.GetCount()};\n    if (!Fits(u64{voice_count} * sizeof(VoiceChannelResource::InParameter), 0)) {\n        return Service::Audio::ResultInvalidUpdateInfo;\n    }\n    std::span<const VoiceChannelResource::InParameter> in_params{\n        reinterpret_cast<const VoiceChannelResource::InParameter*>(input), voice_count};\n',
    ),
    (
        '                                 behaviour.IsMemoryForceMappingEnabled());\n    const auto voice_count{voice_context.GetCount()};\n    std::span<VoiceInfo::OutStatus> out_params{reinterpret_cast<VoiceInfo::OutStatus*>(output),\n                                               voice_count};\n',
        '                                 behaviour.IsMemoryForceMappingEnabled());\n    const auto voice_count{voice_context.GetCount()};\n    const u32 voice_in_stride =\n        behaviour.IsVoiceInParameterV2Supported() ? 0x188u\n                                                  : static_cast<u32>(sizeof(VoiceInfo::InParameter));\n    if (!Fits(u64{voice_count} * voice_in_stride,\n              u64{voice_count} * sizeof(VoiceInfo::OutStatus))) {\n        return Service::Audio::ResultInvalidUpdateInfo;\n    }\n    std::span<VoiceInfo::OutStatus> out_params{reinterpret_cast<VoiceInfo::OutStatus*>(output),\n                                               voice_count};\n',
    ),
    (
        '        }\n\n        auto& voice_info{voice_context.GetInfo(in_param.id)};\n\n        for (u32 channel = 0; channel < in_param.channel_count; channel++) {\n            voice_states[channel] = &voice_context.GetState(in_param.channel_resource_ids[channel]);\n        }\n',
        '        }\n\n        // The guest supplies the voice id, the channel count and the channel resource ids,\n        // and each one indexes a renderer array: the context holds its own voices and states,\n        // and voice_states above holds only MaxChannels entries. Reject an update that steps\n        // outside them instead of reading or writing out of bounds.\n        if (in_param.id >= voice_count || in_param.channel_count == 0 ||\n            in_param.channel_count > MaxChannels ||\n            in_param.wave_buffer_index >= MaxWaveBuffers ||\n            in_param.wave_buffer_count > MaxWaveBuffers) {\n            LOG_ERROR(Service_Audio,\n                      "Invalid voice update: voice id={}, channel count={}, wave_buffer_index={}, "\n                      "wave_buffer_count={}",\n                      in_param.id, in_param.channel_count, in_param.wave_buffer_index,\n                      in_param.wave_buffer_count);\n            return Service::Audio::ResultInvalidUpdateInfo;\n        }\n\n        auto& voice_info{voice_context.GetInfo(in_param.id)};\n\n        for (u32 channel = 0; channel < in_param.channel_count; channel++) {\n            if (in_param.channel_resource_ids[channel] >= voice_context.GetStateCount()) {\n                LOG_ERROR(Service_Audio, "Invalid voice update: channel resource id={}",\n                          in_param.channel_resource_ids[channel]);\n                return Service::Audio::ResultInvalidUpdateInfo;\n            }\n            voice_states[channel] = &voice_context.GetState(in_param.channel_resource_ids[channel]);\n        }\n',
    ),
    (
        '\n    const auto effect_count{effect_context.GetCount()};\n\n    std::span<const EffectInfoBase::InParameterVersion1> in_params{\n',
        '\n    const auto effect_count{effect_context.GetCount()};\n    if (!Fits(u64{effect_count} * sizeof(EffectInfoBase::InParameterVersion1),\n              u64{effect_count} * sizeof(EffectInfoBase::OutStatusVersion1))) {\n        return Service::Audio::ResultInvalidUpdateInfo;\n    }\n\n    std::span<const EffectInfoBase::InParameterVersion1> in_params{\n',
    ),
    (
        '\n    const auto effect_count{effect_context.GetCount()};\n\n    std::span<const EffectInfoBase::InParameterVersion2> in_params{\n',
        '\n    const auto effect_count{effect_context.GetCount()};\n    if (!Fits(u64{effect_count} * sizeof(EffectInfoBase::InParameterVersion2),\n              u64{effect_count} * sizeof(EffectInfoBase::OutStatusVersion2))) {\n        return Service::Audio::ResultInvalidUpdateInfo;\n    }\n\n    std::span<const EffectInfoBase::InParameterVersion2> in_params{\n',
    ),
    (
        '\n    if (behaviour.IsMixInParameterDirtyOnlyUpdateSupported()) {\n        auto in_dirty_params{reinterpret_cast<const MixInfo::InDirtyParameter*>(input)};\n        mix_count = in_dirty_params->count;\n',
        '\n    if (behaviour.IsMixInParameterDirtyOnlyUpdateSupported()) {\n        if (!Fits(sizeof(MixInfo::InDirtyParameter), 0)) {\n            return Service::Audio::ResultInvalidUpdateInfo;\n        }\n        auto in_dirty_params{reinterpret_cast<const MixInfo::InDirtyParameter*>(input)};\n        mix_count = in_dirty_params->count;\n',
    ),
    (
        '        return Service::Audio::ResultInvalidUpdateInfo;\n    }\n\n    std::span<const MixInfo::InParameter> in_params{\n        reinterpret_cast<const MixInfo::InParameter*>(input), static_cast<size_t>(mix_count)};\n\n    u32 total_buffer_count{0};\n    for (s32 i = 0; i < mix_count; i++) {\n        const auto& params{in_params[i]};\n\n        if (params.in_use) {\n            total_buffer_count += params.buffer_count;\n            if (params.dest_mix_id > static_cast<s32>(mix_context.GetCount()) &&\n                params.dest_mix_id != UnusedMixId && params.mix_id != FinalMixId) {\n                return Service::Audio::ResultInvalidUpdateInfo;\n            }\n',
        '        return Service::Audio::ResultInvalidUpdateInfo;\n    }\n    if (!Fits(u64{static_cast<u32>(mix_count)} * sizeof(MixInfo::InParameter), 0)) {\n        return Service::Audio::ResultInvalidUpdateInfo;\n    }\n\n    std::span<const MixInfo::InParameter> in_params{\n        reinterpret_cast<const MixInfo::InParameter*>(input), static_cast<size_t>(mix_count)};\n\n    u64 total_buffer_count{0};\n    for (s32 i = 0; i < mix_count; i++) {\n        const auto& params{in_params[i]};\n\n        // A dirty record\'s mix_id comes from the guest and is used to index the mix\n        // context below; keep it inside the context\'s array.\n        if (behaviour.IsMixInParameterDirtyOnlyUpdateSupported() &&\n            (params.mix_id < 0 || params.mix_id >= mix_context.GetCount())) {\n            LOG_ERROR(Service_Audio, "Invalid mix id in dirty mix update: id={}, count={}",\n                      params.mix_id, mix_context.GetCount());\n            return Service::Audio::ResultInvalidUpdateInfo;\n        }\n\n        if (params.in_use) {\n            if (params.buffer_count > MaxMixBuffers) {\n                LOG_ERROR(Service_Audio, "Invalid mix buffer_count in mix update: count={}",\n                          params.buffer_count);\n                return Service::Audio::ResultInvalidUpdateInfo;\n            }\n            total_buffer_count += params.buffer_count;\n\n            // A non-dirty record\'s mix_id is stored on the mix and later indexes the mix\n            // array (UpdateDistancesFromFinalMix) and the edge matrix, so keep it in range.\n            if (!behaviour.IsMixInParameterDirtyOnlyUpdateSupported() &&\n                (params.mix_id < 0 ||\n                 params.mix_id >= static_cast<s32>(mix_context.GetCount()))) {\n                LOG_ERROR(Service_Audio, "Invalid mix id in mix update: id={}, count={}",\n                          params.mix_id, mix_context.GetCount());\n                return Service::Audio::ResultInvalidUpdateInfo;\n            }\n\n            // dest_mix_id is stored on the mix and later indexes the mix array and the\n            // edge matrix; UnusedMixId is the only out-of-range value allowed. This must\n            // hold for the final mix too.\n            if (params.dest_mix_id != UnusedMixId &&\n                (params.dest_mix_id < 0 ||\n                 params.dest_mix_id >= static_cast<s32>(mix_context.GetCount()))) {\n                LOG_ERROR(Service_Audio,\n                          "Invalid destination mix id in mix update: id={}, count={}",\n                          params.dest_mix_id, mix_context.GetCount());\n                return Service::Audio::ResultInvalidUpdateInfo;\n            }\n\n            // dest_splitter_id indexes the splitter context in UpdateConnection; keep it\n            // in range where splitters are supported.\n            if (behaviour.IsSplitterSupported() &&\n                params.dest_splitter_id != UnusedSplitterId &&\n                (params.dest_splitter_id < 0 ||\n                 params.dest_splitter_id >= static_cast<s32>(splitter_context.GetInfoCount()))) {\n                LOG_ERROR(Service_Audio,\n                          "Invalid destination splitter id in mix update: id={}, count={}",\n                          params.dest_splitter_id, splitter_context.GetInfoCount());\n                return Service::Audio::ResultInvalidUpdateInfo;\n            }\n',
    ),
    (
        '    PoolMapper pool_mapper(process_handle, memory_pools, memory_pool_count,\n                           behaviour.IsMemoryForceMappingEnabled());\n\n    std::span<const SinkInfoBase::InParameter> in_params{\n',
        '    PoolMapper pool_mapper(process_handle, memory_pools, memory_pool_count,\n                           behaviour.IsMemoryForceMappingEnabled());\n\n    if (!Fits(u64{sink_context.GetCount()} * sizeof(SinkInfoBase::InParameter),\n              u64{sink_context.GetCount()} * sizeof(SinkInfoBase::OutStatus))) {\n        return Service::Audio::ResultInvalidUpdateInfo;\n    }\n\n    std::span<const SinkInfoBase::InParameter> in_params{\n',
    ),
    (
        '    PoolMapper pool_mapper(process_handle, memory_pools, memory_pool_count,\n                           behaviour.IsMemoryForceMappingEnabled());\n    std::span<const MemoryPoolInfo::InParameter> in_params{\n        reinterpret_cast<const MemoryPoolInfo::InParameter*>(input), memory_pool_count};\n',
        '    PoolMapper pool_mapper(process_handle, memory_pools, memory_pool_count,\n                           behaviour.IsMemoryForceMappingEnabled());\n    if (!Fits(u64{memory_pool_count} * sizeof(MemoryPoolInfo::InParameter),\n              u64{memory_pool_count} * sizeof(MemoryPoolInfo::OutStatus))) {\n        return Service::Audio::ResultInvalidUpdateInfo;\n    }\n    std::span<const MemoryPoolInfo::InParameter> in_params{\n        reinterpret_cast<const MemoryPoolInfo::InParameter*>(input), memory_pool_count};\n',
    ),
    (
        '                                            const u64 performance_output_size,\n                                            PerformanceManager* performance_manager) {\n    auto in_params{reinterpret_cast<const PerformanceManager::InParameter*>(input)};\n    auto out_params{reinterpret_cast<PerformanceManager::OutStatus*>(output)};\n',
        '                                            const u64 performance_output_size,\n                                            PerformanceManager* performance_manager) {\n    if (!Fits(sizeof(PerformanceManager::InParameter), sizeof(PerformanceManager::OutStatus))) {\n        return Service::Audio::ResultInvalidUpdateInfo;\n    }\n    auto in_params{reinterpret_cast<const PerformanceManager::InParameter*>(input)};\n    auto out_params{reinterpret_cast<PerformanceManager::OutStatus*>(output)};\n',
    ),
    (
        '\nResult InfoUpdater::UpdateBehaviorInfo(BehaviorInfo& behaviour_) {\n    const auto in_params{reinterpret_cast<const BehaviorInfo::InParameter*>(input)};\n\n',
        '\nResult InfoUpdater::UpdateBehaviorInfo(BehaviorInfo& behaviour_) {\n    if (!Fits(sizeof(BehaviorInfo::InParameter), 0)) {\n        return Service::Audio::ResultInvalidUpdateInfo;\n    }\n    const auto in_params{reinterpret_cast<const BehaviorInfo::InParameter*>(input)};\n\n',
    ),
    (
        '\nResult InfoUpdater::UpdateErrorInfo(const BehaviorInfo& behaviour_) {\n    auto out_params{reinterpret_cast<BehaviorInfo::OutStatus*>(output)};\n    behaviour_.CopyErrorInfo(out_params->errors, out_params->error_count);\n',
        '\nResult InfoUpdater::UpdateErrorInfo(const BehaviorInfo& behaviour_) {\n    if (!Fits(0, sizeof(BehaviorInfo::OutStatus))) {\n        return Service::Audio::ResultInvalidUpdateInfo;\n    }\n    auto out_params{reinterpret_cast<BehaviorInfo::OutStatus*>(output)};\n    behaviour_.CopyErrorInfo(out_params->errors, out_params->error_count);\n',
    ),
    (
        '\nResult InfoUpdater::UpdateSplitterInfo(SplitterContext& splitter_context) {\n    if (!splitter_context.Update(input)) {\n        return Service::Audio::ResultInvalidUpdateInfo;\n    }\n',
        '\nResult InfoUpdater::UpdateSplitterInfo(SplitterContext& splitter_context) {\n    if (!Fits(in_header->splitter_size, 0)) {\n        return Service::Audio::ResultInvalidUpdateInfo;\n    }\n    if (!splitter_context.Update(input, in_header->splitter_size)) {\n        return Service::Audio::ResultInvalidUpdateInfo;\n    }\n\n    // The splitter section advances the input cursor by the guest-supplied header\n    // size rather than a computed one; reject a size past the end of the buffer\n    // instead of parsing the remaining sections out of bounds.\n    const auto consumed{static_cast<u64>(input - input_origin.data())};\n    if (in_header->splitter_size > expected_input_size - consumed) {\n        LOG_ERROR(Service_Audio, "Invalid splitter size {:X}", in_header->splitter_size);\n        return Service::Audio::ResultInvalidUpdateInfo;\n    }\n',
    ),
    (
        '    static_assert(sizeof(RenderInfo) == 0x10, "RenderInfo has the wrong size!");\n\n    auto out_params{reinterpret_cast<RenderInfo*>(output)};\n    out_params->frames_elapsed = elapsed_frames;\n',
        '    static_assert(sizeof(RenderInfo) == 0x10, "RenderInfo has the wrong size!");\n\n    if (!Fits(0, sizeof(RenderInfo))) {\n        return Service::Audio::ResultInvalidUpdateInfo;\n    }\n    auto out_params{reinterpret_cast<RenderInfo*>(output)};\n    out_params->frames_elapsed = elapsed_frames;\n',
    ),
    (
        '}\n\nResult InfoUpdater::CheckConsumedSize() {\n    if (CpuAddr(input) - CpuAddr(input_origin.data()) != expected_input_size) {\n',
        "}\n\nbool InfoUpdater::Fits(const u64 input_bytes, const u64 output_bytes) const {\n    // Section sizes come from guest counts and the guest's header, and are only compared with the\n    // header after the section is parsed. Make sure the section is inside both buffers first.\n    const u64 input_used = static_cast<u64>(input - input_origin.data());\n    const u64 output_used = static_cast<u64>(output - output_origin.data());\n    return input_used <= input_origin.size() && input_bytes <= input_origin.size() - input_used &&\n           output_used <= output_origin.size() && output_bytes <= output_origin.size() - output_used;\n}\n\nResult InfoUpdater::CheckConsumedSize() {\n    if (CpuAddr(input) - CpuAddr(input_origin.data()) != expected_input_size) {\n",
    ),
)
for info_rewrite_old, info_rewrite_new in info_expected_rewrites:
    assert info_expected.count(info_rewrite_old) == 1
    info_expected = info_expected.replace(info_rewrite_old, info_rewrite_new)
assert (active/"audio_core/renderer/behavior/info_updater.cpp").read_text()==info_expected
assert 'set(EDEN_MAINTAINED_AUDIO_INFO_UPDATER' in cmake
assert 'if(NOT EXISTS "${EDEN_MAINTAINED_AUDIO_INFO_UPDATER}")' in cmake
assert cmake.count('renderer/behavior/info_updater.cpp') == 2  # set path + pinned removal
assert cmake.count('list(APPEND audio_sources') == 1
audio_append=cmake.split('list(APPEND audio_sources',1)[1].split(')',1)[0]
assert audio_append.count('"${EDEN_MAINTAINED_AUDIO_INFO_UPDATER}"') == 1
audio_remove=cmake.split('list(REMOVE_ITEM audio_sources',1)[1].split(')',1)[0]
assert audio_remove.count('renderer/behavior/info_updater.cpp') == 1
assert 'write_derived("${PORT_BUILD_DIR}/sink_stream.cpp"' not in cmake
assert 'file(READ "${PROJECT_SOURCE_DIR}/src/audio_core/sink/sink_stream.cpp"' not in cmake
print("MAINTAINED_AUDIO_STREAM_PARITY_PASS: historical rewrites, reusable scratch and selected source")


assert 'write_derived("${PORT_BUILD_DIR}/sink_details.cpp"' not in cmake
assert 'write_derived("${PORT_BUILD_DIR}/voice_info.cpp"' not in cmake
assert 'file(READ "${PROJECT_SOURCE_DIR}/src/audio_core/sink/sink_details.cpp"' not in cmake
assert 'file(READ "${PROJECT_SOURCE_DIR}/src/audio_core/renderer/voice/voice_info.cpp"' not in cmake
assert 'target_include_directories(audio_core PRIVATE "${EDEN_PORT_DIR}"' in cmake
# Full checked source for the native guest scheduler lock: no CMake-derived override.
spin_original=(base/"core/hle/kernel/k_spin_lock.cpp").read_text()
spin_old="void KSpinLock::Lock() {\n    m_lock.lock();\n}"
assert spin_original.count(spin_old)==1
spin_expected=spin_original.replace(
    '#include "core/hle/kernel/k_spin_lock.h"',
    '#include "performance.h"\n#include "core/hle/kernel/k_spin_lock.h"'
).replace(spin_old,"void KSpinLock::Lock() {\n    ::Eden::Performance::SpinAcquire(m_lock);\n}")
assert (active/"core/hle/kernel/k_spin_lock.cpp").read_text()==spin_expected
assert 'list(APPEND core_sources "${eden_kernel_spin}")' in cmake
assert 'write_derived("${PORT_BUILD_DIR}/k_spin_lock.cpp"' not in cmake
# Native NPad no longer has a CMake generator. Its byte-exact guards
# and selected hid_core translation unit are checked by the consolidation oracle.
assert 'list(APPEND npad_sources "${EDEN_NPAD_SELECTED}")' in cmake
assert 'list(FILTER npad_sources EXCLUDE REGEX "(^|/)npad\\\\.cpp$")' in cmake
assert 'write_derived("${PORT_BUILD_DIR}/npad.cpp"' not in cmake
# VSync/compose is a maintained native unit now, not a CMake string patch.
assert 'list(APPEND core_sources "${EDEN_MAINTAINED_VI_CONDUCTOR}")' in cmake
assert 'set(EDEN_MAINTAINED_VI_CONDUCTOR' in cmake
assert 'set(compose_new [=[' not in cmake
# The GPU/JIT generator ceilings and canonical GPU source contracts belong
# to check-vendor-consolidation-debt.py, invoked independently by preflight.
# This audio test deliberately does not assert retired CMake rewrite internals.
print("MAINTAINED_AUDIO_UNITS_PARITY_PASS sink_details=1 sink_stream=1 voice=1")
