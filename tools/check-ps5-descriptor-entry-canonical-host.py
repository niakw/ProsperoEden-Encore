#!/usr/bin/env python3
"""Source-extracted PS5 descriptor-buffer semantic reuse witness, Clang ASan/UBSan."""
from pathlib import Path
import shutil
import subprocess
import tempfile

root = Path(__file__).resolve().parents[1]
header = (root / "vendor/encore-active/eden/src/video_core/renderer_vulkan/vk_update_descriptor.h").read_text()
generator = (root / "tools/prepare-vulkan-port.py").read_text()
workflow = (root / ".github/workflows/encore-core-preflight.yml").read_text()
pipeline = (root / "vendor/encore-active/eden/src/video_core/renderer_vulkan/vk_graphics_pipeline_cost.cpp").read_text()
assert "std::memcmp(last_descriptor_payload.data(), entries," in pipeline
assert "check-ps5-descriptor-entry-canonical-host.py" in workflow
assert '"#include <variant>"' in generator
# Generator text may contain both replay old/new string forms; assert the
# individual reviewed deltas rather than counting Python string literals.
for label in ("F07 zero native image descriptor payload bytes for legacy and buffer reuse",
              "F07 zero unused native texel descriptor payload bytes"):
    assert label in generator
assert header.count('std::memset(entry, 0, sizeof(*entry));') == 5
assert header.count('entry->texel_buffer = texel_buffer;') == 1
assert "#ifdef PS5_NATIVE\n#include <cstring>" in header

types = header[header.index("struct DescriptorAddress {"):header.index("class UpdateDescriptorQueue final")]
methods = header[header.index("    void AddSampledImage("):header.index("\nprivate:",header.index("    void AddSampledImage("))]
cpp = r"""
#include <array>
#include <cassert>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <limits>
#include <type_traits>
#include <variant>
#include <vector>
using VkDeviceAddress = std::uint64_t;
using VkDeviceSize = std::uint64_t;
using VkFormat = std::uint32_t;
using VkBufferView = std::uint64_t;
using VkImageView = std::uint64_t;
using VkSampler = std::uint64_t;
using VkBuffer = std::uint64_t;
using VkImageLayout = std::uint32_t;
constexpr VkDeviceSize VK_WHOLE_SIZE = UINT64_MAX;
constexpr VkFormat VK_FORMAT_UNDEFINED = 0;
constexpr VkImageLayout VK_IMAGE_LAYOUT_GENERAL = 1;
constexpr std::uint64_t VK_NULL_HANDLE = 0;
struct VkDescriptorImageInfo {VkSampler sampler;VkImageView imageView;VkImageLayout imageLayout;};
struct VkDescriptorBufferInfo {VkBuffer buffer;VkDeviceSize offset;VkDeviceSize range;};
__TYPES__
struct Queue {
  bool use_descriptor_buffer{true};
  DescriptorUpdateEntry* payload_cursor{};
__METHODS__
};
int main() {
  static_assert(std::is_trivially_copyable_v<DescriptorUpdateEntry>);
  static_assert(sizeof(DescriptorUpdateEntry)==24);
  std::array<DescriptorUpdateEntry,1> a{},b{};
  Queue first{true,a.data()},second{true,b.data()};
  auto test = [&](auto write) {
    // Emulate previously used ring slots with different inactive bytes.
    std::memset(a.data(),0x11,sizeof(a));
    std::memset(b.data(),0xEE,sizeof(b));
    first.payload_cursor=a.data();second.payload_cursor=b.data();
    write(first);write(second);
    assert(first.payload_cursor==a.data()+1);
    assert(second.payload_cursor==b.data()+1);
    // Bytes, including the inactive union portion and struct padding, must
    // be reproducible because production compares the entire union.
    assert(std::memcmp(a.data(),b.data(),sizeof(DescriptorUpdateEntry))==0);
    std::vector<DescriptorUpdateEntry> cache(a.begin(),a.end());
    assert(std::memcmp(cache.data(),b.data(),sizeof(DescriptorUpdateEntry))==0);
  };
  test([](Queue& q){q.AddSampledImage(17,23);});
  test([](Queue& q){q.AddImage(17);});
  test([](Queue& q){q.AddBuffer(7,42,8,16);});
  test([](Queue& q){q.AddTexelBuffer(9,42,8,16,31);});
  // The ordinary (non-descriptor-buffer) path retains the original Vulkan
  // update-template values; it must not be forced through the new writes.
  first.use_descriptor_buffer=false;
  first.payload_cursor=a.data();
  first.AddBuffer(7,8,16);
  assert(a[0].buffer.buffer==7 && a[0].buffer.offset==8 && a[0].buffer.range==16);
  first.payload_cursor=a.data();
  first.AddTexelBuffer(9);
  assert(a[0].texel_buffer==9);
}
"""
cpp = cpp.replace("__TYPES__",types).replace("__METHODS__",methods)
cc = shutil.which("clang++-18") or shutil.which("clang++")
assert cc, "Clang C++20 is required"
with tempfile.TemporaryDirectory(prefix="encore-descriptor-entry-canonical-") as tmp:
    source = Path(tmp) / "witness.cpp"
    source.write_text(cpp)
    for label,defines in (("native",["-DPS5_NATIVE"]),("upstream",[])):
        exe = Path(tmp) / label
        subprocess.run([cc,"-std=c++20","-O2","-Wall","-Wextra","-Werror",
                        "-fsanitize=address,undefined","-fno-sanitize-recover=all",
                        *defines,str(source),"-o",str(exe)],check=True,timeout=45)
        if label=="native":
            subprocess.run([str(exe)],check=True,timeout=30)
        else:
            # Compilation-only ABI check: raw padding comparison is intentionally
            # not enforced on the unchanged non-native path.
            pass
print("DESCRIPTOR_ENTRY_CANONICAL_HOST_PASS byte_stable=4 copy_stable=4 native_writers=5 nonbuffer_semantics=1")


# Compile the actual queue count accessor and all three maintained admission
# guards. Check that the guard precedes descriptor consumption in each owner.
count_start = header.index("    [[nodiscard]] size_t UpdateCount()")
count_end = header.index("\n    }", count_start) + len("\n    }")
count_method = header[count_start:count_end]
owner_dir = root / "vendor/encore-active/eden/src/video_core/renderer_vulkan"
guards = {}
for filename, expected in (
    ("vk_graphics_pipeline.cpp", 1), ("vk_graphics_pipeline_cost.cpp", 1),
    ("vk_compute_pipeline.cpp", 1), ("vk_compute_pipeline_cost.cpp", 2),
):
    text = (owner_dir / filename).read_text()
    anchor = "    if (guest_descriptor_queue.UpdateCount() != num_descriptor_entries) {"
    assert text.count(anchor) == expected, filename
    start = 0
    for _ in range(expected):
        start = text.index(anchor, start)
        end = text.index("\n    }", start) + len("\n    }")
        block = text[start:end]
        label = block.split('LOG_CRITICAL(Render_Vulkan, "', 1)[1].split(" descriptor count mismatch", 1)[0]
        if label in guards:
            assert block == guards[label], filename
        guards[label] = block
        assert end < text.index("guest_descriptor_queue.UpdateData()", end)
        start = end
assert set(guards) == {"Graphics", "Compute", "Native compute"}
count_cpp = r"""
#include <cassert>
#include <cstddef>
#include <cstdint>
#include <cstring>
using std::size_t;
using DescriptorUpdateEntry=std::uint64_t;
struct Queue {
    DescriptorUpdateEntry storage[32]{};
    DescriptorUpdateEntry* payload_cursor{storage};
    const DescriptorUpdateEntry* upload_start{storage};
__COUNT__
    void Acquire(size_t offset) { payload_cursor=storage+offset; upload_start=payload_cursor; }
    void Append(size_t count) { payload_cursor+=count; }
};
#define LOG_CRITICAL(...) (++errors)
struct Probe {
    Queue guest_descriptor_queue;
    size_t num_descriptor_entries{};
    unsigned errors{}, consumed{}, configure_rejects{};
    bool configure_reject(const char* reason) {
        assert(reason && std::strcmp(reason, "descriptor_count") == 0);
        ++configure_rejects;
        return false;
    }
    bool Graphics() {
__GRAPHICS__
        ++consumed; return true;
    }
    bool Compute() {
__COMPUTE__
        ++consumed; return true;
    }
    bool NativeCompute() {
__NATIVE__
        ++consumed; return true;
    }
};
int main(){
    using Method=bool (Probe::*)();
    for (Method method : {&Probe::Graphics,&Probe::Compute,&Probe::NativeCompute}) {
        Probe p;
        p.guest_descriptor_queue.Acquire(5);
        assert((p.*method)());
        p.num_descriptor_entries=3;
        assert(!(p.*method)());
        p.guest_descriptor_queue.Append(2);
        assert(!(p.*method)());
        p.guest_descriptor_queue.Append(1);
        assert((p.*method)());
        p.guest_descriptor_queue.Append(1);
        assert(!(p.*method)());
        p.guest_descriptor_queue.Acquire(12);
        p.guest_descriptor_queue.Append(3);
        assert((p.*method)());
        assert(p.errors==3 && p.consumed==3);
        assert(p.configure_rejects==(method==&Probe::NativeCompute ? 3u : 0u));
    }
}
""".replace("__COUNT__",count_method).replace("__GRAPHICS__",guards["Graphics"]).replace("__COMPUTE__",guards["Compute"]).replace("__NATIVE__",guards["Native compute"])
count_cpp = count_cpp.replace("#include <cstdint>", "#include <cstdint>\n#include <initializer_list>")
with tempfile.TemporaryDirectory(prefix="encore-descriptor-count-") as tmp:
    source=Path(tmp)/"count.cpp"
    source.write_text(count_cpp)
    for opt in ("-O0","-O2"):
        exe=Path(tmp)/("count"+opt[1:])
        subprocess.run([cc,"-std=c++20",opt,"-Wall","-Wextra","-Werror",
                        "-fsanitize=address,undefined","-fno-sanitize-recover=all",
                        str(source),"-o",str(exe)],check=True,timeout=45)
        subprocess.run([str(exe)],check=True,timeout=20)
print("DESCRIPTOR_COUNT_CONTRACT_PASS owners=4 consumers=5 scenarios=18 O0_O2=1 gpu_execution=0")
