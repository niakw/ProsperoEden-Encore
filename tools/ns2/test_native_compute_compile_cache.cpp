// SPDX-License-Identifier: GPL-3.0-or-later
// Host-only conformance for the native Compute compilation cache.
// Synthetic QMD/TIC metadata and instruction image only; no PS5 SDK,
// Vulkan device or real shader.
#include <array>
#include <cstddef>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <memory>
#include <optional>
#include <utility>
#include <vector>

#include "shader_recompiler/frontend/ampere/maxwell_environment.h"
#include "shader_recompiler/frontend/ampere/native_qmd_compute_environment.h"
#include "video_core/renderer_vulkan/native_compute_compile_cache.h"

namespace {

using NativeSpirvResult = Shader::Ampere::NativeSpirvResult;
using NativeSpirvStatus = Shader::Ampere::NativeSpirvStatus;
using NativeQmdComputeEnvironment = Shader::Ampere::NativeQmdComputeEnvironment;
using NativeMaxwellEnvironment = Shader::Ampere::NativeMaxwellEnvironment;
using NativeComputeSettings = Vulkan::NativeComputeCompileSettings;
using NativeComputeCompileCache = Vulkan::NativeComputeCompileCache;
using NativeComputeCacheLookup = Vulkan::NativeComputeCacheLookup;
using NativeComputeCacheStore = Vulkan::NativeComputeCacheStore;

void Check(bool ok, const char* why) {
    if (!ok) {
        std::fprintf(stderr, "NS2 native compute compile cache: FAIL %s\n", why);
        std::exit(1);
    }
}

struct TextureMetadata final : Shader::Environment {
    Shader::TextureType type{Shader::TextureType::Color2D};
    Shader::TexturePixelFormat format{Shader::TexturePixelFormat::A8B8G8R8_UNORM};
    bool integer{};
    std::optional<Shader::ReplaceConstant> replacement{};
    u32 texture_bound_buffer{2};
    bool hle_macro_state{};
    TextureMetadata() { stage = Shader::Stage::Compute; }
    u64 ReadInstruction(u32) override { return 0; }
    u32 ReadCbufValue(u32, u32) override { return 0; }
    Shader::TextureType ReadTextureType(u32) override { return type; }
    Shader::TexturePixelFormat ReadTexturePixelFormat(u32) override { return format; }
    bool IsTexturePixelFormatInteger(u32) override { return integer; }
    u32 ReadViewportTransformState() override { return 0; }
    u32 TextureBoundBuffer() const override { return texture_bound_buffer; }
    u32 LocalMemorySize() const override { return 0; }
    u32 SharedMemorySize() const override { return 0; }
    std::array<u32, 3> WorkgroupSize() const override { return {1, 1, 1}; }
    bool HasHLEMacroState() const override { return hle_macro_state; }
    std::optional<Shader::ReplaceConstant> GetReplaceConstBuffer(u32, u32) override {
        return replacement;
    }
    void Dump(u64, u64) override {}
};

constexpr u64 kCbufAddress = 0x200000;

struct MockMemory {
    u64 address{kCbufAddress};
    u32 value{0xabcdef01U};
    bool mapped{true};
    unsigned reads{};
};

bool ReadWord(void* context, u64 address, void* destination, std::size_t bytes) {
    auto& memory = *static_cast<MockMemory*>(context);
    ++memory.reads;
    if (!memory.mapped || !destination || bytes != sizeof(u32) || address != memory.address)
        return false;
    std::memcpy(destination, &memory.value, sizeof(memory.value));
    return true;
}

NativeSpirvResult MakeResult(u32 id) {
    NativeSpirvResult result{};
    result.status = NativeSpirvStatus::Ready;
    result.words = {0x07230203U, 0x00010500U, 0U, id + 1U, 0U, id};
    result.info.emplace();
    result.stage = Shader::Stage::Compute;
    return result;
}

Tegra::NativeComputeLaunch MakeLaunch() {
    Tegra::NativeComputeLaunch launch{};
    launch.program_address = 0x1000;
    launch.block = {4, 2, 1};
    launch.grid = {3, 1, 1};
    launch.shared_bytes = 0x100;
    launch.local_pos_bytes = 0x200;
    launch.local_crs_bytes = 0x40;
    launch.constant_buffers[0] = {kCbufAddress, 0x100, true};
    return launch;
}

Shader::Ampere::MaxwellShaderImage MakeComputeImage(u32 required_texture_buffer = ~0U) {
    std::array<u8, 0x50> header{};
    std::vector<u8> native;
    const auto emit = [&](u32 w0, u32 w1 = 0, u32 w2 = 0, u32 w3 = 0) {
        for (const u32 word : {w0, w1, w2, w3})
            for (u32 k = 0; k != 4; ++k)
                native.push_back(static_cast<u8>(word >> (k * 8)));
    };
    constexpr u32 true_pred = 7U << 12;
    constexpr u32 exit_true = 7U << 23;
    emit(true_pred | 0x918U);
    emit(true_pred | 0x94dU, 0, exit_true);
    auto image = Shader::Ampere::BuildMaxwellShaderImage(
        header, native, static_cast<u32>(Shader::Stage::Compute));
    Check(image.ValidForCompiler(), "synthetic native Compute image must lower");
    if (required_texture_buffer != ~0U) {
        image.required_texture_buffer = required_texture_buffer;
        Check(image.ValidForCompiler(), "image texture buffer bank must stay valid");
    }
    return image;
}

struct Harness final {
    MockMemory memory{};
    NativeComputeSettings settings{};
    u32 mask{0x01U};
    TextureMetadata* texture{};
    NativeQmdComputeEnvironment* qmd{};
    std::unique_ptr<NativeMaxwellEnvironment> env{};

    explicit Harness(const Shader::Ampere::MaxwellShaderImage& image = MakeComputeImage(),
                     const Tegra::NativeComputeLaunch& launch = MakeLaunch()) {
        auto owned_texture = std::make_unique<TextureMetadata>();
        texture = owned_texture.get();
        auto owned_qmd = std::make_unique<NativeQmdComputeEnvironment>(
            launch, ReadWord, &memory, std::move(owned_texture));
        qmd = owned_qmd.get();
        env = NativeMaxwellEnvironment::CreateComputeOwned(
            std::move(owned_qmd), image);
        Check(env != nullptr,
              "real NativeMaxwellEnvironment must accept Compute image");
    }
};

void TestHitAndMisses() {
    Harness h{};
    NativeComputeCompileCache cache{};
    u32 compile_count{};
    u32 hit_count{};

    auto compile = [&]() -> NativeSpirvResult {
        ++compile_count;
        h.qmd->BeginCompileInputTrace();
        const u32 cbuf = h.env->ReadCbufValue(0, 0);
        const auto type = h.env->ReadTextureType(7);
        const auto format = h.env->ReadTexturePixelFormat(7);
        const bool integer = h.env->IsTexturePixelFormatInteger(7);
        const auto replacement = h.env->GetReplaceConstBuffer(0, 4);
        auto trace = h.qmd->EndCompileInputTrace();
        auto result = MakeResult(compile_count);
        result.words.push_back(cbuf);
        result.words.push_back(static_cast<u32>(type));
        result.words.push_back(static_cast<u32>(format));
        result.words.push_back(integer ? 1U : 0U);
        result.words.push_back(
            replacement ? static_cast<u32>(*replacement) + 1U : 0U);
        (void)cache.Insert(*h.env, h.mask, h.settings, std::move(trace), result);
        return result;
    };
    auto run = [&]() -> NativeSpirvResult {
        if (auto hit = cache.Find(*h.env, *h.qmd, h.mask, h.settings)) {
            ++hit_count;
            return *hit;
        }
        return compile();
    };
    auto expect_miss_then_hit = [&](const char* why) -> NativeSpirvResult {
        const u32 before_compiles = compile_count;
        const u32 before_hits = hit_count;
        auto missed = run();
        Check(compile_count == before_compiles + 1 && hit_count == before_hits, why);
        auto hit = run();
        Check(compile_count == before_compiles + 1 && hit_count == before_hits + 1 &&
                  hit.words == missed.words && hit.info.has_value() &&
                  hit.stage == Shader::Stage::Compute,
              "unchanged environment must hit the new entry");
        return missed;
    };

    const auto first = run();
    Check(compile_count == 1 && hit_count == 0 && first.words.size() == 11,
          "first dispatch compiles and inserts");
    const auto second = run();
    Check(compile_count == 1 && hit_count == 1 && second.words == first.words,
          "unchanged environment must hit");
    Check(h.memory.reads == 2, "hit replays the live CBUF read");

    h.memory.mapped = false;
    Check(cache.Find(*h.env, *h.qmd, h.mask, h.settings) == nullptr,
          "unmapped CBUF must fail replay");
    h.memory.mapped = true;
    const auto restored = run();
    Check(compile_count == 1 && hit_count == 2 && restored.words == first.words,
          "restored CBUF must hit the retained entry");

    h.memory.value = 0xdeadbeefU;
    const auto changed_cbuf = expect_miss_then_hit("changed CBUF must miss");
    Check(changed_cbuf.words[6] == h.memory.value, "CBUF result reflects new value");

    h.texture->type = Shader::TextureType::Color3D;
    const auto changed_type = expect_miss_then_hit("changed TIC type must miss");
    Check(changed_type.words[7] == static_cast<u32>(h.texture->type),
          "TIC type result reflects new value");

    h.texture->format = Shader::TexturePixelFormat::R32_FLOAT;
    const auto changed_format = expect_miss_then_hit("changed TIC format must miss");
    Check(changed_format.words[8] == static_cast<u32>(h.texture->format),
          "TIC format result reflects new value");

    h.texture->integer = true;
    const auto changed_integer = expect_miss_then_hit("changed TIC integer flag must miss");
    Check(changed_integer.words[9] == 1U, "TIC integer result reflects new value");

    h.texture->replacement = Shader::ReplaceConstant::BaseVertex;
    const auto changed_replacement =
        expect_miss_then_hit("changed ReplaceConstBuffer must miss");
    Check(changed_replacement.words[10] ==
              static_cast<u32>(*h.texture->replacement) + 1U,
          "ReplaceConstBuffer result reflects new value");

    h.settings.disable_loop_safety_checks = true;
    expect_miss_then_hit("changed loop safety setting must miss");
    h.settings.renderer_debug = true;
    expect_miss_then_hit("changed renderer debug setting must miss");
    h.settings.rescale_hack = true;
    expect_miss_then_hit("changed rescale hack setting must miss");
    h.settings.resolution_up_scale = 2;
    expect_miss_then_hit("changed resolution up scale must miss");
    h.settings.resolution_down_shift = 1;
    expect_miss_then_hit("changed resolution down shift must miss");
    h.settings.resolution_up_factor_bits = 0x40000000U;
    expect_miss_then_hit("changed resolution up factor must miss");
    h.settings.resolution_down_factor_bits = 0x3f800000U;
    expect_miss_then_hit("changed resolution down factor must miss");
    h.settings.resolution_active = true;
    expect_miss_then_hit("changed resolution active setting must miss");
}

void TestRealMaxwellEnvironment() {
    const auto image = MakeComputeImage();
    Harness h{image};
    Check(h.env->ShaderStage() == Shader::Stage::Compute &&
              h.env->StartAddress() == 0x50 &&
              h.env->TextureBoundBuffer() == 2 &&
              h.env->LocalMemorySize() == 0x240 &&
              h.env->LocalMemoryHighSize() == 0x40 &&
              h.env->SharedMemorySize() == 0x100 &&
              h.env->WorkgroupSize() == std::array<u32, 3>{4, 2, 1} &&
              !h.env->HasHLEMacroState(),
          "real NativeMaxwellEnvironment exposes production Compute scalars");

    NativeComputeCompileCache cache{};
    h.qmd->BeginCompileInputTrace();
    const u32 cbuf = h.env->ReadCbufValue(0, 0);
    const auto type = h.env->ReadTextureType(7);
    auto trace = h.qmd->EndCompileInputTrace();
    auto compiled = MakeResult(1);
    compiled.words.push_back(cbuf);
    compiled.words.push_back(static_cast<u32>(type));
    (void)cache.Insert(*h.env, h.mask, h.settings, std::move(trace), compiled);
    auto hit = cache.Find(*h.env, *h.qmd, h.mask, h.settings);
    Check(hit && hit->words == compiled.words,
          "real environment unchanged must hit");

    h.texture->texture_bound_buffer = 5;
    Check(cache.Find(*h.env, *h.qmd, h.mask, h.settings) == nullptr,
          "real environment texture bound buffer change must miss");
    h.texture->texture_bound_buffer = 2;
    Check(cache.Find(*h.env, *h.qmd, h.mask, h.settings) != nullptr,
          "real environment restored scalar must hit");
    h.texture->hle_macro_state = true;
    Check(cache.Find(*h.env, *h.qmd, h.mask, h.settings) == nullptr,
          "real environment HLE macro state change must miss");
    h.texture->hle_macro_state = false;
    Check(cache.Find(*h.env, *h.qmd, h.mask, h.settings) != nullptr,
          "real environment restored HLE macro state must hit");

    const auto expect_launch_miss = [&](Tegra::NativeComputeLaunch launch,
                                        const char* why) {
        Harness changed{image, launch};
        Check(cache.Find(*changed.env, *changed.qmd, changed.mask,
                         changed.settings) == nullptr,
              why);
    };
    {
        auto launch = MakeLaunch();
        launch.shared_bytes = 0x200;
        expect_launch_miss(launch, "real environment shared memory change must miss");
    }
    {
        auto launch = MakeLaunch();
        launch.block = {8, 2, 1};
        expect_launch_miss(launch, "real environment workgroup change must miss");
    }
    {
        auto launch = MakeLaunch();
        launch.local_pos_bytes = 0x240;
        expect_launch_miss(launch,
                           "real environment local memory size change must miss");
    }
    {
        auto launch = MakeLaunch();
        launch.local_crs_bytes = 0x80;
        expect_launch_miss(launch,
                           "real environment local memory high size change must miss");
    }

    {
        const auto bank_image = MakeComputeImage(4);
        Harness bank{bank_image};
        Check(bank.env->TextureBoundBuffer() == 4,
              "real environment resolves the image texture buffer bank");
        NativeComputeCompileCache bank_cache{};
        bank.qmd->BeginCompileInputTrace();
        (void)bank.env->ReadCbufValue(0, 0);
        auto bank_trace = bank.qmd->EndCompileInputTrace();
        (void)bank_cache.Insert(*bank.env, bank.mask, bank.settings,
                                std::move(bank_trace), MakeResult(1));
        Check(bank_cache.Find(*bank.env, *bank.qmd, bank.mask, bank.settings),
              "image texture buffer bank entry must hit");
        bank.texture->texture_bound_buffer = 9;
        Check(bank_cache.Find(*bank.env, *bank.qmd, bank.mask, bank.settings),
              "image texture buffer bank hides the underlying scalar");
    }
}

void TestInvalidTrace() {
    Harness h{};
    NativeComputeCompileCache cache{};
    h.qmd->BeginCompileInputTrace();
    (void)h.qmd->ReadCbufValue(0, 0);
    (void)h.qmd->ReadTextureType(7);
    auto valid = h.qmd->EndCompileInputTrace();
    Check(valid.valid && valid.events.size() == 2,
          "synthetic compile records its environment reads");

    auto invalid = valid;
    invalid.valid = false;
    Check(cache.Insert(*h.env, h.mask, h.settings, std::move(invalid), MakeResult(10)) ==
              NativeComputeCacheStore::TraceInvalid,
          "invalid trace must not be inserted");
    Check(cache.Find(*h.env, *h.qmd, h.mask, h.settings) == nullptr,
          "invalid trace leaves the cache empty");

    auto malformed = valid;
    malformed.events.push_back({
        static_cast<Shader::Ampere::NativeQmdCompileInputEvent::Kind>(0xff), 0, 0, 0});
    Check(cache.Insert(*h.env, h.mask, h.settings, std::move(malformed), MakeResult(11)) ==
              NativeComputeCacheStore::Stored,
          "malformed trace is stored for replay rejection");
    Check(cache.Find(*h.env, *h.qmd, h.mask, h.settings) == nullptr,
          "malformed trace must fail replay");

    Check(cache.Insert(*h.env, h.mask, h.settings, valid, MakeResult(12)) ==
              NativeComputeCacheStore::Stored,
          "valid trace is stored");
    auto hit = cache.Find(*h.env, *h.qmd, h.mask, h.settings);
    Check(hit && hit->words.back() == 12,
          "valid trace remains usable after rejected traces");

    auto invalid_again = valid;
    invalid_again.valid = false;
    Check(cache.Insert(*h.env, h.mask, h.settings, std::move(invalid_again),
                       MakeResult(13)) == NativeComputeCacheStore::TraceInvalid,
          "invalid trace is refused after a valid entry");
    auto hit_after_invalid = cache.Find(*h.env, *h.qmd, h.mask, h.settings);
    Check(hit_after_invalid && hit_after_invalid->words.back() == 12,
          "invalid insert must not replace or evict a valid entry");
}

void TestCircularEviction() {
    Harness h{};
    NativeComputeCompileCache cache{};
    h.qmd->BeginCompileInputTrace();
    (void)h.qmd->ReadCbufValue(0, 0);
    auto trace = h.qmd->EndCompileInputTrace();
    Check(trace.valid && !trace.events.empty(), "eviction trace must be valid");

    auto insert = [&](u32 slot, u32 id) {
        (void)cache.Insert(*h.env, 1U << slot, h.settings, trace, MakeResult(id));
    };
    for (u32 i = 0; i < NativeComputeCompileCache::kCacheSlots; ++i) {
        insert(i, i + 1);
    }
    for (u32 i = 0; i < NativeComputeCompileCache::kCacheSlots; ++i) {
        auto hit = cache.Find(*h.env, *h.qmd, 1U << i, h.settings);
        Check(hit && hit->words.back() == i + 1, "all four slots must hit");
    }
    auto refreshed = cache.Find(*h.env, *h.qmd, 1U, h.settings);
    Check(refreshed && refreshed->words.back() == 1, "slot zero hits before eviction");

    insert(4, 5);
    Check(cache.Find(*h.env, *h.qmd, 1U, h.settings) == nullptr,
          "fifth insert evicts slot zero despite a recent hit");
    for (u32 i = 1; i <= 4; ++i) {
        auto hit = cache.Find(*h.env, *h.qmd, 1U << i, h.settings);
        Check(hit && hit->words.back() == i + 1,
              "remaining slots survive circular eviction");
    }

    insert(5, 6);
    Check(cache.Find(*h.env, *h.qmd, 1U, h.settings) == nullptr &&
              cache.Find(*h.env, *h.qmd, 2U, h.settings) == nullptr,
          "sixth insert evicts the next slot");
    for (u32 i = 2; i <= 5; ++i) {
        auto hit = cache.Find(*h.env, *h.qmd, 1U << i, h.settings);
        Check(hit && hit->words.back() == i + 1,
              "new slots survive after the second eviction");
    }
}

void TestLookupAndStoreOutcomes() {
    Harness h{};
    NativeComputeCompileCache cache{};
    auto lookup = NativeComputeCacheLookup::Hit;
    Check(cache.Find(*h.env, *h.qmd, h.mask, h.settings, &lookup) == nullptr &&
              lookup == NativeComputeCacheLookup::KeyMismatch,
          "empty cache reports a key mismatch");

    h.qmd->BeginCompileInputTrace();
    (void)h.env->ReadCbufValue(0, 0);
    auto trace = h.qmd->EndCompileInputTrace();
    Check(cache.Insert(*h.env, h.mask, h.settings, trace, MakeResult(1)) ==
              NativeComputeCacheStore::Stored,
          "valid insert reports stored");
    Check(cache.Find(*h.env, *h.qmd, h.mask, h.settings, &lookup) != nullptr &&
              lookup == NativeComputeCacheLookup::Hit,
          "unchanged lookup reports a hit");

    Check(cache.Find(*h.env, *h.qmd, h.mask | 2U, h.settings, &lookup) == nullptr &&
              lookup == NativeComputeCacheLookup::KeyMismatch,
          "changed CBUF mask reports a key mismatch");

    h.memory.value = 0x12345678U;
    Check(cache.Find(*h.env, *h.qmd, h.mask, h.settings, &lookup) == nullptr &&
              lookup == NativeComputeCacheLookup::ReplayMismatch,
          "changed replayed CBUF reports a replay mismatch");
    h.memory.value = 0xabcdef01U;
    Check(cache.Find(*h.env, *h.qmd, h.mask, h.settings, &lookup) != nullptr &&
              lookup == NativeComputeCacheLookup::Hit,
          "restored CBUF reports a hit");

    h.settings.renderer_debug = true;
    Check(cache.Find(*h.env, *h.qmd, h.mask, h.settings, &lookup) == nullptr &&
              lookup == NativeComputeCacheLookup::KeyMismatch,
          "changed setting reports a key mismatch");
}

void TestTracedReadCoverage() {
    Harness h{};
    h.texture->type = Shader::TextureType::Color2D;
    h.texture->format = Shader::TexturePixelFormat::R32_FLOAT;
    h.texture->integer = true;
    h.texture->replacement = Shader::ReplaceConstant::BaseInstance;
    h.qmd->BeginCompileInputTrace();
    const u32 cbuf = h.qmd->ReadCbufValue(0, 0);
    const auto type = h.qmd->ReadTextureType(3);
    const auto format = h.qmd->ReadTexturePixelFormat(3);
    const bool integer = h.qmd->IsTexturePixelFormatInteger(3);
    const auto replacement = h.qmd->GetReplaceConstBuffer(1, 8);
    (void)h.qmd->ReadViewportTransformState();
    (void)h.qmd->TextureBoundBuffer();
    (void)h.qmd->LocalMemorySize();
    (void)h.qmd->LocalMemoryHighSize();
    (void)h.qmd->SharedMemorySize();
    (void)h.qmd->WorkgroupSize();
    (void)h.qmd->HasHLEMacroState();
    h.qmd->Dump(0, 0);
    auto trace = h.qmd->EndCompileInputTrace();
    using Kind = Shader::Ampere::NativeQmdCompileInputEvent::Kind;
    Check(integer && replacement.has_value(),
          "synthetic TIC integer flag and replacement must be observable");
    Check(trace.valid && trace.events.size() == 5,
          "only the five compiler-visible reads are traced");
    Check(trace.events[0].kind == Kind::CbufValue && trace.events[0].a == 0 &&
              trace.events[0].b == 0 && trace.events[0].value == cbuf,
          "CBUF read records its value");
    Check(trace.events[1].kind == Kind::TextureType && trace.events[1].a == 3 &&
              trace.events[1].value == static_cast<u32>(type),
          "TIC type read records its value");
    Check(trace.events[2].kind == Kind::TexturePixelFormat &&
              trace.events[2].a == 3 &&
              trace.events[2].value == static_cast<u32>(format),
          "TIC format read records its value");
    Check(trace.events[3].kind == Kind::TextureFormatInteger &&
              trace.events[3].a == 3 && trace.events[3].value == 1,
          "TIC integer flag read records its value");
    Check(trace.events[4].kind == Kind::ReplaceConstBuffer &&
              trace.events[4].a == 1 && trace.events[4].b == 8 &&
              trace.events[4].value ==
                  ((u64{1} << 32) | static_cast<u32>(*replacement)),
          "ReplaceConstBuffer read records bank, offset and replacement");

    NativeComputeCompileCache cache{};
    Check(cache.Insert(*h.env, h.mask, h.settings, trace, MakeResult(1)) ==
              NativeComputeCacheStore::Stored,
          "full read trace is stored");
    auto lookup = NativeComputeCacheLookup::KeyMismatch;
    auto hit = cache.Find(*h.env, *h.qmd, h.mask, h.settings, &lookup);
    Check(hit && lookup == NativeComputeCacheLookup::Hit,
          "full read trace replays as a hit");

    h.texture->replacement.reset();
    lookup = NativeComputeCacheLookup::Hit;
    Check(cache.Find(*h.env, *h.qmd, h.mask, h.settings, &lookup) == nullptr &&
              lookup == NativeComputeCacheLookup::ReplayMismatch,
          "cleared ReplaceConstBuffer reports a replay mismatch");
}

void TestTraceLimit() {
    Harness h{};
    h.qmd->BeginCompileInputTrace();
    for (u32 i = 0; i <= 16 * 1024; ++i)
        (void)h.qmd->ReadCbufValue(0, 0);
    auto overflow = h.qmd->EndCompileInputTrace();
    Check(!overflow.valid && overflow.events.empty(),
          "trace over the event limit is invalidated and cleared");

    NativeComputeCompileCache cache{};
    Check(cache.Insert(*h.env, h.mask, h.settings, std::move(overflow),
                       MakeResult(1)) == NativeComputeCacheStore::TraceInvalid,
          "overflowed trace is refused");
    Check(cache.Find(*h.env, *h.qmd, h.mask, h.settings) == nullptr,
          "overflowed trace leaves the cache empty");
}

void TestBoundsAndIndependence() {
    Harness h{};
    NativeComputeCompileCache cache{};
    h.qmd->BeginCompileInputTrace();
    (void)h.env->ReadCbufValue(0, 0);
    auto trace = h.qmd->EndCompileInputTrace();
    Check(trace.valid && !trace.events.empty(), "bounds trace must be valid");

    auto oversized = MakeResult(1);
    oversized.words.resize(256 * 1024 + 1);
    Check(cache.Insert(*h.env, h.mask, h.settings, trace, oversized) ==
              NativeComputeCacheStore::TooLarge,
          "oversized SPIR-V module is refused");
    Check(cache.Find(*h.env, *h.qmd, h.mask, h.settings) == nullptr,
          "oversized module leaves the cache empty");

    auto at_limit = MakeResult(2);
    at_limit.words.resize(256 * 1024);
    at_limit.words.back() = 42;
    Check(cache.Insert(*h.env, h.mask, h.settings, trace, at_limit) ==
              NativeComputeCacheStore::Stored,
          "module at the SPIR-V word limit is stored");
    auto hit = cache.Find(*h.env, *h.qmd, h.mask, h.settings);
    Check(hit && hit->words.size() == 256 * 1024 && hit->words.back() == 42,
          "module at the SPIR-V word limit hits");

    NativeComputeCompileCache other{};
    Check(other.Find(*h.env, *h.qmd, h.mask, h.settings) == nullptr,
          "a second cache instance keeps its own entries");
}

} // namespace

int main() {
    TestHitAndMisses();
    TestRealMaxwellEnvironment();
    TestInvalidTrace();
    TestCircularEviction();
    TestLookupAndStoreOutcomes();
    TestTracedReadCoverage();
    TestTraceLimit();
    TestBoundsAndIndependence();
    std::puts("NS2 native compute compile cache: PASS "
              "(unchanged/CBUF/TIC/settings/real-env/invalid-trace/"
              "circular-eviction/lookup-store/traced-reads/limits)");
    return 0;
}
