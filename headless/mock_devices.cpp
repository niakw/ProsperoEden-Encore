// SPDX-License-Identifier: GPL-3.0-or-later
#include "mock_devices.h"
#include <algorithm>
#include <chrono>
#include <cstdlib>
#include <cstdio>
#include <thread>
#include <stdexcept>
#include <string_view>
#include "native_audio.hpp"
#include "audio_core/renderer/command/resample/resample.h"
#include "audio_core/renderer/command/mix/mix_ramp.h"
namespace Eden::Mock {
State state;
std::array<std::int16_t, 960> HighRendererReference() {
    using namespace AudioCore::Renderer;
    std::array<s32, 480> left{}, right{};
    for (unsigned voice = 0; voice < 2; ++voice) {
        std::array<s16, 256> input{};
        for (unsigned i = 0; i < input.size(); ++i)
            input[i] = voice == 0 ? (i % 48 < 24 ? 1024 : -1024) : (i % 24 < 12 ? 512 : -512);
        std::array<s32, 480> output{};
        Common::FixedPoint<49, 15> fraction{0};
        Resample(output, input, Common::FixedPoint<49, 15>{0.5}, fraction, 480, AudioCore::SrcQuality::High);
        ApplyMixRamp<15>(left, output, voice == 0 ? 0.5f : 0.25f, 0, 480);
        ApplyMixRamp<15>(right, output, voice == 0 ? 0.25f : 0.5f, 0, 480);
    }
    std::array<std::int16_t, 960> result{};
    for (unsigned i = 0; i < 480; ++i) { result[2*i] = left[i]; result[2*i+1] = right[i]; }
    return result;
}
bool RendererPcmMatches(std::span<const std::int16_t> pcm, bool high) {
    if (pcm.size() % 2) return false;
    for (std::size_t i = 0; i < pcm.size(); i += 2) {
        if (std::abs(pcm[i]) > (high ? 1024 : 640) || std::abs(pcm[i + 1]) > (high ? 1024 : 512)) return false;
    }
    std::array<std::int16_t, 960> expected{};
    for (unsigned frame = 0; frame < 480; ++frame) {
        const auto sign = frame % 96 < 48 ? 1 : -1;
        const auto second = frame % 48 < 24 ? 1 : -1;
        expected[frame * 2] = sign * 512 + second * 128;
        expected[frame * 2 + 1] = sign * 256 + second * 256;
    }
    if (high) expected = HighRendererReference();
    const auto found = std::search(pcm.begin(), pcm.end(), expected.begin(), expected.end());
    return found != pcm.end() && (found - pcm.begin()) % 2 == 0;
}
void BeginGuestCycle() {
    std::scoped_lock lock(state.mutex);
    state.audio.clear();
    state.audio_opens = state.audio_closes = state.audio_drains = 0;
    state.guest_input = true;
    state.guest_start = std::chrono::steady_clock::now();
    state.host_pad_frame_ready = {};
    state.host_pad_stimulus_complete = false;
    state.host_pad_stimulus_completed_at = {};
}
void HostPadFrameReady() {
    std::scoped_lock lock(state.mutex);
    if (state.host_pad_frame_ready == std::chrono::steady_clock::time_point{}) {
        state.host_pad_frame_ready = std::chrono::steady_clock::now();
        std::fputs("EDEN_HOST_PAD_STIMULUS stage=composite_ready\n", stderr);
    }
}
bool HostPadStimulusCompleted() {
    std::scoped_lock lock(state.mutex);
    // Let the PadEngine/NPad shared-memory writer consume the final sample.
    // The fourth-menu-confirm probe needs time to leave the menu and draw the
    // newly entered game scene. The original three-step fixture is unchanged.
    const char* mode = std::getenv("EDEN_HOST_PAD_STIMULUS");
    // The forward-input witness has to finish its bounded D-pad hold before
    // requesting a new screenshot; a PadRead receipt is not a guest response.
    const std::string_view stimulus = mode ? std::string_view{mode} : std::string_view{};
    // A combat response must be sampled after ZR is released; leave the
    // earlier four-confirm and forward-only witnesses unchanged.
    const auto settle = stimulus == "confirm-four-move-fire"
        ? std::chrono::milliseconds{900}
        : stimulus == "confirm-four-move"
            ? std::chrono::milliseconds{1800}
        : stimulus == "confirm-four" ? std::chrono::milliseconds{1200}
        : std::chrono::milliseconds{300};
    return state.host_pad_stimulus_complete &&
        std::chrono::steady_clock::now() - state.host_pad_stimulus_completed_at >= settle;
}
void CheckGuestCycle() {
    std::scoped_lock lock(state.mutex);
    state.guest_input = false;
    if (!state.audio_opens || state.audio_opens != state.audio_closes || state.audio_drains != state.audio_closes)
        throw std::runtime_error("Guest audio ports were not balanced");
    unsigned matches = 0;
    unsigned renderer_matches = 0;
    for (const auto& [handle, blocks] : state.audio) {
        std::vector<std::int16_t> pcm;
        for (const auto& block : blocks) pcm.insert(pcm.end(), block.begin(), block.end());
        auto start = std::find_if(pcm.begin(), pcm.end(), [](auto value) { return value != 0; });
        if (start == pcm.end()) continue;
        if (*start != 1024) {
            if (!RendererPcmMatches(pcm, true)) throw std::runtime_error("Renderer PCM waveform or channel gains differ");
            ++renderer_matches;
            continue;
        }
        if (pcm.end() - start < 24000) throw std::runtime_error("Guest PCM tail missing");
        for (unsigned frame = 0; frame < 12000; ++frame) {
            const auto value = frame == 11999 ? 0 : frame % 96 < 48 ? 1024 : -1024;
            if (start[frame * 2] != value || start[frame * 2 + 1] != value)
                throw std::runtime_error("Guest PCM samples differ from AudioOut output");
        }
        if (!std::all_of(start + 24000, pcm.end(), [](auto value) { return value == 0; }))
            throw std::runtime_error("Unexpected PCM after guest tone");
        ++matches;
    }
    if (matches != 1) throw std::runtime_error("Expected one guest PCM output stream");
    if (renderer_matches != 1) throw std::runtime_error("Expected one rendered PCM voice stream");
    state.audio.clear();
}
}
using Eden::Mock::state;
// Host-only multi-user witness. Native PS5 discovers real signed-in users.
static bool HasSecondMockUser() {
    const char* count = std::getenv("EDEN_HOST_MOCK_SIGNED_IN_USERS");
    return count != nullptr && std::string_view{count} == "2";
}
extern "C" {
int sceUserServiceInitialize(void*) { return state.user_init_result; }
int sceUserServiceGetInitialUser(int* user) { *user = 42; return 0; }
int sceUserServiceGetForegroundUser(int* user) { *user = state.foreground_user; return state.user_result; }
int sceUserServiceTerminate() { ++state.user_terminations; return 0; }
// Default is the single-user PS5 host witness. A targeted two-player test
// may opt in to a second signed-in user and a distinct virtual pad handle.
int sceUserServiceGetLoginUserIdList(std::int32_t* users) {
    users[0] = state.foreground_user;
    users[1] = HasSecondMockUser() ? state.foreground_user + 1 : -1;
    users[2] = users[3] = -1;
    return state.user_result;
}
int scePadInit() { return 0; }
int scePadOpen(int user, int type, int index, const void*) {
    state.last_pad_user = user;
    const bool foreground = user == state.foreground_user;
    const bool second = HasSecondMockUser() && user == state.foreground_user + 1;
    if ((!foreground && !second) || type != 0 || index != 0) return -1;
    ++state.pad_opens;
    return state.pad_open_result < 0 ? state.pad_open_result
                                     : state.pad_open_result + (second ? 1 : 0);
}
int scePadGetHandle(int, int, int) { return -1; }
int scePadClose(int) { ++state.pad_closes; return 0; }
int scePadSetVibrationMode(int, int) { return 0; }
int scePadSetMotionSensorState(int, bool) { return 0; }
int scePadSetVibration(int, const ps5::pad::Vibration* vibration) {
    std::scoped_lock lock(state.mutex);
    state.vibrations.push_back(*vibration);
    return 0;
}
int scePadRead(int, ps5::pad::Data* data, int capacity) {
    std::scoped_lock lock(state.mutex);
    if (state.read_result) return state.read_result;
    if (state.guest_input && capacity > 0) {
        auto sample = ps5::pad::neutral_data(); sample.connected = 1;
        const auto phase = std::chrono::duration_cast<std::chrono::milliseconds>(
            std::chrono::steady_clock::now() - state.guest_start).count() % 1500;
        if (phase >= 500 && phase < 1000) {
            sample.buttons = ps5::pad::kButtonCircle;
            sample.triggers.l2 = 255;
            sample.left_stick.x = 255;
            sample.right_stick.y = 0;
        }
        data[0] = sample;
        return 1;
    }
    // Host-only, test-directed real controller event. The normal graphical
    // witness remains neutral; the TestBench can explicitly request ONE
    // universal Plus/A/A attempt to distinguish a menu awaiting input from
    // a guest stuck before it polls HID. No title ID, no PS5 branch, no
    // bypass of the actual PadEngine -> guest NPad publication path.
    static const std::string_view input_probe_mode = [] {
        const char* setting = std::getenv("EDEN_HOST_PAD_STIMULUS");
        return setting ? std::string_view{setting} : std::string_view{};
    }();
    // Some authentic NS1 homebrew (including 2048) exits on Plus. Only the
    // opt-in after-splash game-control witness replaces Plus with A/Up/Right;
    // all earlier first-frame and NS2 menu probes keep their exact schedule.
    static const std::string_view gameplay_mode = [] {
        const char* const value = std::getenv("EDEN_HOST_PAD_GAMEPLAY");
        return value ? std::string_view{value} : std::string_view{};
    }();
    const bool menu_gameplay = input_probe_mode == "confirm" && gameplay_mode == "menu";
    // A public menu-driven game may have four successive selection screens.
    // Keep Quake's existing A/A/A/Up and all other profiles untouched.
    const bool menu_four = input_probe_mode == "confirm" && gameplay_mode == "menu-four";
    const bool menu_five = input_probe_mode == "confirm" && gameplay_mode == "menu-five";
    const bool menu_sequence = menu_gameplay || menu_four || menu_five;
    const bool gameplay_probe = menu_sequence ||
        ((input_probe_mode == "confirm" || input_probe_mode == "confirm-late") &&
         gameplay_mode == "1");
    const bool fire_step = input_probe_mode == "confirm-four-move-fire";
    const bool move_step = fire_step || input_probe_mode == "confirm-four-move";
    const bool four_step = move_step || input_probe_mode == "confirm-four";
    if ((input_probe_mode == "confirm" || input_probe_mode == "confirm-late" ||
         four_step) && capacity > 0) {
        static const auto first_read = std::chrono::steady_clock::now();
        auto sample = ps5::pad::neutral_data();
        sample.connected = 1;
        unsigned step = 0;
        // The real NS2 witnesses can stop submitting before 26 s. Anchor
        // their existing gameplay-late plan to four compositor callbacks,
        // rather than spending the entire useful input window in neutral.
        // Keep all other fixture schedules and the post-input image oracle.
        const bool frame_relative = gameplay_probe && input_probe_mode == "confirm-late";
        if (frame_relative &&
            state.host_pad_frame_ready == std::chrono::steady_clock::time_point{}) {
            data[0] = sample;
            return 1;
        }
        const auto origin = frame_relative ? state.host_pad_frame_ready : first_read;
        const auto elapsed = std::chrono::duration_cast<std::chrono::milliseconds>(
            std::chrono::steady_clock::now() - origin).count();
        const auto begin = frame_relative ? 100LL :
                           input_probe_mode == "confirm-late" ? 26000LL : 14000LL;
        const auto gap = frame_relative ? 500LL : 2000LL;
        // Menu-driven games may require Solo -> New Game -> confirmation.
        // Leave the original A/Up/Right and NS2 timing unchanged.
        if (menu_sequence) {
            for (unsigned i = 0; i < (menu_five ? 5U : menu_four ? 4U : 3U); ++i) {
                if (elapsed >= begin + i * gap && elapsed < begin + i * gap + 250) {
                    sample.buttons = ps5::pad::kButtonCross;
                    step = i + 1;
                    break;
                }
            }
            if (menu_gameplay &&
                elapsed >= begin + 3 * gap && elapsed < begin + 3 * gap + 1200) {
                sample.buttons = ps5::pad::kButtonUp;
                step = 4;
            }
        } else if (gameplay_probe && elapsed >= begin && elapsed < begin + 250) {
            sample.buttons = ps5::pad::kButtonCross;
            step = 1;
        } else if (gameplay_probe && elapsed >= begin + gap &&
                   elapsed < begin + gap + 250) {
            sample.buttons = ps5::pad::kButtonUp;
            step = 2;
        } else if (gameplay_probe && elapsed >= begin + 2 * gap &&
                   elapsed < begin + 2 * gap + 250) {
            sample.buttons = ps5::pad::kButtonRight;
            step = 3;
        } else if (!gameplay_probe && elapsed >= begin && elapsed < begin + 250) {
            sample.buttons = ps5::pad::kButtonOptions;
            step = 1;
        } else if (!gameplay_probe && elapsed >= begin + 2000 &&
                   elapsed < begin + 2250) {
            sample.buttons = ps5::pad::kButtonCross;
            step = 2;
        } else if (!gameplay_probe && elapsed >= begin + 4000 &&
                   elapsed < begin + 4250) {
            sample.buttons = ps5::pad::kButtonCross;
            step = 3;
        } else if (four_step && elapsed >= begin + 6000 &&
                   elapsed < begin + 6250) {
            // One generic additional A tests the first missing post-menu
            // milestone; the actual game still owns the input consumption.
            sample.buttons = ps5::pad::kButtonCross;
            step = 4;
        } else if (move_step && elapsed >= begin + 7000 &&
                   elapsed < begin + 8200) {
            // Game-neutral D-pad up after the menu. The real PadEngine/NPad
            // publishes this held state; no guest position is fabricated.
            sample.buttons = ps5::pad::kButtonUp;
            step = 5;
        } else if (fire_step && elapsed >= begin + 9000 &&
                   elapsed < begin + 9500) {
            // The original IZDOOM v0.2.0 maps native ZR to FIRE. Send a
            // real host pad trigger through PadEngine/NPad, not a game-state
            // modification or a fabricated ammunition receipt.
            sample.buttons = ps5::pad::kButtonR2;
            sample.triggers.r2 = 255;
            step = 6;
        }
        // Bounded single-line receipts from the original mock PadRead only.
        // This confirms attempted delivery, not actual guest NPad consumption.
        static unsigned reported_steps = 0;
        if (step && (reported_steps & (1U << step)) == 0) {
            reported_steps |= 1U << step;
            std::fprintf(stderr,
                         "EDEN_HOST_PAD_STIMULUS stage=mock_read step=%u button=%s\n",
                         step, (menu_four || menu_five) ? "a" :
                               menu_gameplay ? (step == 4 ? "up" : "a") : gameplay_probe
                                   ? step == 1 ? "a" : step == 2 ? "up" : "right"
                                   : step == 1 ? "plus" : step == 5 ? "up" :
                                     step == 6 ? "zr" : "a");
        }
        data[0] = sample;
        const unsigned terminal = fire_step ? 6u : (move_step || menu_five) ? 5u :
                                  (four_step || menu_sequence) ? 4u : 3u;
        const unsigned required = fire_step ? 0x7eU : (move_step || menu_five) ? 0x3eU :
                                  (four_step || menu_sequence) ? 0x1eU : 0x0eU;
        if (step == terminal && (reported_steps & required) == required &&
            !state.host_pad_stimulus_complete) {
            state.host_pad_stimulus_complete = true;
            state.host_pad_stimulus_completed_at = std::chrono::steady_clock::now();
        }
        return 1;
    }
    const auto count = std::min<std::size_t>(capacity, state.pad_samples.size());
    for (std::size_t i = 0; i < count; ++i) {
        data[i] = state.pad_samples.front();
        state.pad_samples.pop_front();
    }
    return static_cast<int>(count);
}
int sceAudioOutInit() { return 0; }
int sceAudioOutOpen(int user, int type, int index, std::uint32_t grain,
                    std::uint32_t rate, std::uint32_t format) {
    std::scoped_lock lock(state.mutex);
    if (state.fail_audio_open || user != 0xff || type != 0 || index != 0 ||
        grain != 256 || rate != 48000 || format != 1) return -1;
    const auto handle = 100 + ++state.audio_opens;
    state.audio[handle];
    return handle;
}
int sceAudioOutSetVolume(int, int flags, const int* volume) {
    return state.fail_volume || flags != 3 || volume[0] != 0x8000 || volume[1] != 0x8000 ? -1 : 0;
}
int sceAudioOutOutput(int handle, const void* samples) {
    {
        std::scoped_lock lock(state.mutex);
        if (!samples) { ++state.audio_drains; return 0; }
        if (state.fail_output) return -1;
        // Bound capture memory during whole-core offline runs.
        auto& blocks = state.audio[handle];
        if (blocks.size() < 256) {
            auto& block = blocks.emplace_back();
            std::copy_n(static_cast<const std::int16_t*>(samples), block.size(), block.begin());
        }
        state.wake.notify_all();
    }
    std::this_thread::sleep_for(std::chrono::microseconds(5333));
    return 0;
}
int sceAudioOutClose(int) { std::scoped_lock lock(state.mutex); ++state.audio_closes; return 0; }
}
