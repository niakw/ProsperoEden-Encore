option(EDEN_PS5_VULKAN "Build the native Vulkan renderer alongside OpenGL" OFF)
set(EDEN_VULKAN_DRIVER "CUSTOM" CACHE STRING "Native Vulkan driver: CUSTOM or RADV")
set_property(CACHE EDEN_VULKAN_DRIVER PROPERTY STRINGS CUSTOM RADV)
if(NOT EDEN_VULKAN_DRIVER MATCHES "^(CUSTOM|RADV)$")
    message(FATAL_ERROR "EDEN_VULKAN_DRIVER must be CUSTOM or RADV")
endif()
set(PORT_ROOT "${CMAKE_CURRENT_LIST_DIR}/..")
set(PORT_BUILD_DIR "${CMAKE_BINARY_DIR}/headless")

# N1: one reviewed NPDM owner is shared by ALL native PS5 configurations.
# 2048-bit (NS1) and 3072-bit (NS2) ACID detection is based on guest input,
# not a user-visible emulator mode; never activate GPU/HOS research branches
# merely because the dual parser is selected.
set(EDEN_REVIEWED_DUAL_NPDM OFF)
if(PS5_NATIVE)
    set(EDEN_REVIEWED_DUAL_NPDM ON)
endif()
if(EDEN_REVIEWED_DUAL_NPDM)
    set(EDEN_NS2_METADATA_OVERLAY "${PORT_ROOT}/vendor/encore-active/eden/src")
    set(EDEN_NS2_CORE_HELPERS "${PORT_ROOT}/vendor/encore-active/eden/src")
    if(NOT EXISTS "${EDEN_NS2_METADATA_OVERLAY}/core/file_sys/program_metadata.cpp"
       OR NOT EXISTS "${EDEN_NS2_CORE_HELPERS}/core/file_sys/program_metadata.h")
        message(FATAL_ERROR "Missing unified NS1/NS2 NPDM source/header")
    endif()
    get_target_property(eden_ns2_metadata_core_sources core SOURCES)
    list(FIND eden_ns2_metadata_core_sources
         "file_sys/program_metadata.cpp" eden_ns2_metadata_idx)
    if(eden_ns2_metadata_idx EQUAL -1)
        message(FATAL_ERROR "Eden NPDM owner changed: re-audit NS2 overlay selection")
    endif()
    list(REMOVE_ITEM eden_ns2_metadata_core_sources "file_sys/program_metadata.cpp")
    list(APPEND eden_ns2_metadata_core_sources
         "${EDEN_NS2_METADATA_OVERLAY}/core/file_sys/program_metadata.cpp")
    set_property(TARGET core PROPERTY SOURCES "${eden_ns2_metadata_core_sources}")
    target_include_directories(core BEFORE PUBLIC
        "${EDEN_NS2_CORE_HELPERS}" "${EDEN_NS2_METADATA_OVERLAY}")
endif()


# Scalar-memory source fragments still consumed by modules trigger configure.
set(EDEN_SCALAR_INPUT_DIR
    "${PORT_ROOT}/vendor/encore-active/eden/src/dynarmic/src/dynarmic/backend/x64")
set(EDEN_SCALAR_INPUTS
    "${EDEN_SCALAR_INPUT_DIR}/scalar-memory-read.inc"
    "${EDEN_SCALAR_INPUT_DIR}/scalar-memory-write.inc")
foreach(EDEN_SCALAR_SOURCE IN LISTS EDEN_SCALAR_INPUTS)
    if(NOT EXISTS "${EDEN_SCALAR_SOURCE}")
        message(FATAL_ERROR "Missing Encore-maintained scalar source ${EDEN_SCALAR_SOURCE}")
    endif()
endforeach()
set_property(DIRECTORY APPEND PROPERTY CMAKE_CONFIGURE_DEPENDS ${EDEN_SCALAR_INPUTS})
# Stability defaults: use Dynarmic's ordinary per-core JIT in production. The cross-core
# JitGroup and bounded successor compile batching are Encore experiments and stay compile-time
# off unless a development build explicitly opts in.
# Exactly one native PS5 JIT profile: the code-address contract and sparse
# backing are selected by PS5_NATIVE, never by a dev/release toggle.
# Register-allocator bookkeeping visits only the host locations in use (compile time).
include("${CMAKE_CURRENT_LIST_DIR}/dynarmic/reg_alloc.cmake")
file(MAKE_DIRECTORY "${PORT_BUILD_DIR}")
# SlotVector's throwing-constructor repair has one tracked implementation.
# Use a narrow header-only root to avoid shadowing unrelated pinned includes.
set(EDEN_MAINTAINED_SLOT_VECTOR_ROOT
    "${PORT_ROOT}/vendor/encore-active/eden/src")
if(NOT EXISTS "${EDEN_MAINTAINED_SLOT_VECTOR_ROOT}/common/slot_vector.h")
    message(FATAL_ERROR "Missing maintained native SlotVector header")
endif()
if(PS5_NATIVE)
    file(REMOVE "${PORT_BUILD_DIR}/include/common/slot_vector.h")
    target_include_directories(common BEFORE PUBLIC "${EDEN_MAINTAINED_SLOT_VECTOR_ROOT}")
    target_include_directories(video_core BEFORE PRIVATE "${EDEN_MAINTAINED_SLOT_VECTOR_ROOT}")
else()
    # Host uses the same maintained header without importing unrelated native ABIs.
    configure_file("${EDEN_MAINTAINED_SLOT_VECTOR_ROOT}/common/slot_vector.h"
        "${PORT_BUILD_DIR}/include/common/slot_vector.h" COPYONLY)
    target_include_directories(common BEFORE PUBLIC "${PORT_BUILD_DIR}/include")
    target_include_directories(video_core BEFORE PRIVATE "${PORT_BUILD_DIR}/include")
endif()

# Lichii #290 / PS5 patch 0081: publish StatefulThreadWorker termination under
# the same mutex used by WaitForRequests' condition predicate. Keep pinned Eden
# pristine and select one narrow maintained header for every native consumer.
if(PS5_NATIVE)
    set(EDEN_MAINTAINED_THREAD_WORKER_ROOT
        "${PORT_ROOT}/vendor/encore-active/eden/src")
    set(EDEN_MAINTAINED_THREAD_WORKER_HEADER
        "${EDEN_MAINTAINED_THREAD_WORKER_ROOT}/common/thread_worker.h")
    if(NOT EXISTS "${EDEN_MAINTAINED_THREAD_WORKER_HEADER}")
        message(FATAL_ERROR "Missing maintained PS5 ThreadWorker lost-wake fix")
    endif()
    target_include_directories(common BEFORE PUBLIC "${EDEN_MAINTAINED_THREAD_WORKER_ROOT}")
    target_include_directories(core BEFORE PUBLIC "${EDEN_MAINTAINED_THREAD_WORKER_ROOT}")
    target_include_directories(video_core BEFORE PRIVATE "${EDEN_MAINTAINED_THREAD_WORKER_ROOT}")
    set_property(DIRECTORY APPEND PROPERTY CMAKE_CONFIGURE_DEPENDS
        "${EDEN_MAINTAINED_THREAD_WORKER_HEADER}")
    message(STATUS "PS5 ThreadWorker: reviewed lost-wake override selected")
endif()
file(GLOB overlay_inputs CONFIGURE_DEPENDS "${CMAKE_CURRENT_LIST_DIR}/*.inc")
set_property(DIRECTORY APPEND PROPERTY CMAKE_CONFIGURE_DEPENDS ${overlay_inputs})
function(write_derived path content)
    # Preserve timestamps when an overlay is unchanged; otherwise every
    # configure needlessly recompiles hundreds of dependent source files.
    file(WRITE "${path}.in" "${content}")
    configure_file("${path}.in" "${path}" COPYONLY)
endfunction()
# R437: the shipping BufferCache backport is adapted in a single maintained header.
# This only copies tracked bytes into the native include overlay.
if(PS5_NATIVE)
    set(EDEN_MAINTAINED_BUFFER_PAGES
        "${PORT_ROOT}/vendor/encore-active/eden/src/video_core/buffer_cache/buffer_cache.h")
    if(NOT EXISTS "${EDEN_MAINTAINED_BUFFER_PAGES}")
        message(FATAL_ERROR "Missing maintained R437 BufferCache header")
    endif()
    file(MAKE_DIRECTORY "${PORT_BUILD_DIR}/buffer-pages/video_core/buffer_cache")
    configure_file("${EDEN_MAINTAINED_BUFFER_PAGES}"
        "${PORT_BUILD_DIR}/buffer-pages/video_core/buffer_cache/buffer_cache.h" COPYONLY)
    # The reviewed R437 body adds an explicit GPU-write tick policy. Select
    # its matching template declarations, not the pinned pre-R437 ABI.
    set(EDEN_MAINTAINED_BUFFER_BASE
        "${PORT_ROOT}/vendor/encore-active/eden/src/video_core/buffer_cache/buffer_cache_base.h")
    if(NOT EXISTS "${EDEN_MAINTAINED_BUFFER_BASE}")
        message(FATAL_ERROR "Missing matching native R437 BufferCache base declarations")
    endif()
    configure_file("${EDEN_MAINTAINED_BUFFER_BASE}"
        "${PORT_BUILD_DIR}/buffer-pages/video_core/buffer_cache/buffer_cache_base.h" COPYONLY)
    target_include_directories(video_core BEFORE PRIVATE "${PORT_BUILD_DIR}/buffer-pages" "${EDEN_PORT_DIR}")
    # Shared native RangeSet and WordManager definitions for every consumer.
    set(EDEN_MAINTAINED_BUFFER_HOTPATH
        "${PORT_ROOT}/vendor/encore-active/eden/src")
    foreach(relative IN ITEMS common/range_sets.h common/range_sets.inc
            video_core/buffer_cache/word_manager.h)
        if(NOT EXISTS "${EDEN_MAINTAINED_BUFFER_HOTPATH}/${relative}")
            message(FATAL_ERROR "Missing native BufferCache hotpath header: ${relative}")
        endif()
    endforeach()
    target_include_directories(common BEFORE PUBLIC "${EDEN_MAINTAINED_BUFFER_HOTPATH}")
    target_include_directories(core BEFORE PRIVATE "${EDEN_MAINTAINED_BUFFER_HOTPATH}")
    target_include_directories(video_core BEFORE PRIVATE "${EDEN_MAINTAINED_BUFFER_HOTPATH}")
    # The PS5 BufferCache must resolve the maintained GMMU virtual-range
    # owner from this same header root, not the pinned baseline.
    if(NOT EXISTS "${EDEN_MAINTAINED_BUFFER_HOTPATH}/video_core/buffer_cache/virtual_range_cache.h")
        message(FATAL_ERROR "Missing native GMMU VirtualRangeCache owner")
    endif()
    set_property(DIRECTORY APPEND PROPERTY CMAKE_CONFIGURE_DEPENDS
        "${EDEN_MAINTAINED_BUFFER_HOTPATH}/video_core/buffer_cache/virtual_range_cache.h")
endif()
# Eglantine #462: PS5 Vulkan BufferCache::CanReorderUpload must see
# every 64-byte bucket touched by a guest upload, even for sub-64-byte spans.
# Keep pinned vendor/sources/eden untouched; select the reviewed header only
# when the paired vendor commit supplies it. The original pinned gitlink
# intentionally has no such file and must continue to build identically.
if(PS5_NATIVE)
    set(EDEN_PS5_USAGE_TRACKER_ROOT
        "${PORT_ROOT}/vendor/encore-active/eden/src")
    set(EDEN_PS5_USAGE_TRACKER_HEADER
        "${EDEN_PS5_USAGE_TRACKER_ROOT}/video_core/buffer_cache/usage_tracker.h")
    if(EXISTS "${EDEN_PS5_USAGE_TRACKER_HEADER}")
        target_include_directories(video_core BEFORE PRIVATE
            "${EDEN_PS5_USAGE_TRACKER_ROOT}")
        set_property(DIRECTORY APPEND PROPERTY CMAKE_CONFIGURE_DEPENDS
            "${EDEN_PS5_USAGE_TRACKER_HEADER}")
        message(STATUS "PS5 Vulkan: reviewed 64-byte UsageTracker header selected")
    else()
        message(STATUS "PS5 Vulkan: pinned baseline UsageTracker header selected")
    endif()
endif()
# NS1 NVDEC/FFmpeg EAGAIN: when the reviewed vendor supplies BOTH
# maintained owners, replace the pinned ffmpeg.cpp translation unit and
# select its matching public API header for all video_core dependents.
# Never edit vendor/sources/eden, nor allow half-selected old/new ABI.
if(PS5_NATIVE)
    set(EDEN_NVDEC_OWNER_ROOT "${PORT_ROOT}/vendor/encore-active/eden")
    set(EDEN_NVDEC_MAINTAINED_SOURCE
        "${EDEN_NVDEC_OWNER_ROOT}/src/video_core/host1x/ffmpeg.cpp")
    set(EDEN_NVDEC_MAINTAINED_HEADER
        "${EDEN_NVDEC_OWNER_ROOT}/src/video_core/host1x/ffmpeg.h")
    if(EXISTS "${EDEN_NVDEC_MAINTAINED_SOURCE}" AND
       EXISTS "${EDEN_NVDEC_MAINTAINED_HEADER}")
        get_target_property(eden_nvdec_video_sources video_core SOURCES)
        list(FIND eden_nvdec_video_sources "host1x/ffmpeg.cpp" eden_nvdec_old_source)
        if(eden_nvdec_old_source EQUAL -1)
            message(FATAL_ERROR "Original NVDEC translation unit moved; requalify ABI")
        endif()
        list(REMOVE_ITEM eden_nvdec_video_sources "host1x/ffmpeg.cpp")
        list(APPEND eden_nvdec_video_sources "${EDEN_NVDEC_MAINTAINED_SOURCE}")
        set_property(TARGET video_core PROPERTY SOURCES "${eden_nvdec_video_sources}")
        # Do not put the broad Encore overrides root into PUBLIC include
        # paths: that could shadow unrelated core/memory.h and ABI owners.
        # Copy just this reviewed public header to a narrow build include.
        set(EDEN_NVDEC_HEADER_DIR "${PORT_BUILD_DIR}/nvdec-eagain")
        file(MAKE_DIRECTORY "${EDEN_NVDEC_HEADER_DIR}/video_core/host1x")
        configure_file("${EDEN_NVDEC_MAINTAINED_HEADER}"
            "${EDEN_NVDEC_HEADER_DIR}/video_core/host1x/ffmpeg.h" COPYONLY)
        target_include_directories(video_core BEFORE PUBLIC
            "${EDEN_NVDEC_HEADER_DIR}")
        # configure_file already registers its input with CMake. Adding
        # that header again to CMAKE_CONFIGURE_DEPENDS produces duplicate
        # regeneration outputs with Ninja on the native source graph.
        # The tracked C++ translation unit is a normal compile dependency.
        message(STATUS "NVDEC: maintained FFmpeg packet-EAGAIN owners selected")
    elseif(EXISTS "${EDEN_NVDEC_MAINTAINED_SOURCE}" OR
           EXISTS "${EDEN_NVDEC_MAINTAINED_HEADER}")
        message(FATAL_ERROR "NVDEC maintained FFmpeg source/header pair incomplete")
    else()
        message(STATUS "NVDEC: historical pinned FFmpeg owners selected")
    endif()
endif()
# NS1 VIC bounded surface witness: use the maintained translation unit only
# when its matching FFmpeg pair is available. The historical vendor graph
# remains valid; do not compile two independent VIC implementations.
if(PS5_NATIVE)
    set(EDEN_VIC_MAINTAINED_SOURCE
        "${PORT_ROOT}/vendor/encore-active/eden/src/video_core/host1x/vic.cpp")
    if(EXISTS "${EDEN_VIC_MAINTAINED_SOURCE}")
        if(NOT EXISTS "${EDEN_NVDEC_MAINTAINED_SOURCE}" OR
           NOT EXISTS "${EDEN_NVDEC_MAINTAINED_HEADER}")
            message(FATAL_ERROR "VIC maintained witness requires the FFmpeg source/header pair")
        endif()
        get_target_property(eden_vic_video_sources video_core SOURCES)
        set(eden_vic_original_count 0)
        foreach(eden_vic_source IN LISTS eden_vic_video_sources)
            if(eden_vic_source STREQUAL "host1x/vic.cpp")
                math(EXPR eden_vic_original_count "${eden_vic_original_count} + 1")
            endif()
            if(eden_vic_source STREQUAL "${EDEN_VIC_MAINTAINED_SOURCE}")
                message(FATAL_ERROR "VIC maintained translation unit already selected")
            endif()
        endforeach()
        if(NOT eden_vic_original_count EQUAL 1)
            message(FATAL_ERROR "Expected exactly one original VIC translation unit; requalify source graph")
        endif()
        list(REMOVE_ITEM eden_vic_video_sources "host1x/vic.cpp")
        list(APPEND eden_vic_video_sources "${EDEN_VIC_MAINTAINED_SOURCE}")
        set_property(TARGET video_core PROPERTY SOURCES "${eden_vic_video_sources}")
        message(STATUS "NVDEC: maintained VIC surface witness selected")
    endif()
endif()
# The texture-cache small-vector Boost version dependency is a complete
# tracked header under vendor/encore-active, not a configure-time replacement.
# Its only modification to the original is #include <boost/version.hpp>.
set(EDEN_SMALL_VECTOR_ROOT "${PORT_ROOT}/vendor/encore-active/eden/src")
if(NOT EXISTS "${EDEN_SMALL_VECTOR_ROOT}/video_core/texture_cache/util.h")
    message(FATAL_ERROR "Missing maintained texture-cache type header")
endif()
if(PS5_NATIVE)
    target_include_directories(video_core BEFORE PRIVATE "${EDEN_SMALL_VECTOR_ROOT}")
else()
    configure_file("${EDEN_SMALL_VECTOR_ROOT}/video_core/texture_cache/util.h"
        "${PORT_BUILD_DIR}/host-texture-types/video_core/texture_cache/util.h" COPYONLY)
    target_include_directories(video_core BEFORE PRIVATE "${PORT_BUILD_DIR}/host-texture-types")
endif()
# R428: upstream d7f2764 — repeated guest faults must not force a
# synchronous PS5 storage flush for every error line. Keep regular buffer
# flushes and the explicit Flush() API; only coalesce bursts to 100 ms.
# Never edit the immutable Eden logging.cpp source.
set(EDEN_MAINTAINED_LOGGING "${PORT_ROOT}/vendor/encore-active/eden/src/common/logging.cpp")
if(NOT EXISTS "${EDEN_MAINTAINED_LOGGING}")
    message(FATAL_ERROR "Missing maintained bounded logging source")
endif()
get_target_property(eden_common_sources common SOURCES)
list(FIND eden_common_sources "logging.cpp" eden_pinned_logging_idx)
if(eden_pinned_logging_idx EQUAL -1)
    message(FATAL_ERROR "Pinned logging source moved; requalify maintained overlay")
endif()
list(REMOVE_ITEM eden_common_sources "logging.cpp")
list(APPEND eden_common_sources "${EDEN_MAINTAINED_LOGGING}")
set_property(TARGET common PROPERTY SOURCES "${eden_common_sources}")
# Lichii #957: one maintained common TU, exact last-byte page-table bound.
# All builds share this fix; do not compile both explicit instantiations.
set(EDEN_MAINTAINED_GPU_PAGE_TABLE "${PORT_ROOT}/vendor/encore-active/eden/src/common/multi_level_page_table.cpp")
if(NOT EXISTS "${EDEN_MAINTAINED_GPU_PAGE_TABLE}")
    message(FATAL_ERROR "Missing maintained GPU multi-level page table")
endif()
get_target_property(eden_page_table_sources common SOURCES)
list(FIND eden_page_table_sources "multi_level_page_table.cpp" eden_pinned_page_table_idx)
if(eden_pinned_page_table_idx EQUAL -1)
    message(FATAL_ERROR "Pinned GPU page table moved; requalify source selection")
endif()
list(REMOVE_ITEM eden_page_table_sources "multi_level_page_table.cpp")
list(APPEND eden_page_table_sources "${EDEN_MAINTAINED_GPU_PAGE_TABLE}")
set_property(TARGET common PROPERTY SOURCES "${eden_page_table_sources}")
# The maintained multi-level GPU page table has a PS5-specific sparse
# allocator and recoverable bad_alloc path. CMake's PS5_NATIVE option is not
# a compile definition on the upstream common target: without this source-
# scoped definition the PS5 build takes the generic mmap/ASSERT(base) path
# and may publish a null GPU PTE table after reservation failure.
if(PS5_NATIVE)
    set_property(SOURCE "${EDEN_MAINTAINED_GPU_PAGE_TABLE}"
        TARGET_DIRECTORY common APPEND PROPERTY COMPILE_DEFINITIONS "PS5_NATIVE=1")
endif()
# Maintained HLE source selection lives with its code, not in this launcher.
option(EDEN_BLOCKING_GUEST_CONTEXT_LOCKS
    "Use the paired upstream guest scheduler lock fixes" ON)
include("${PORT_ROOT}/vendor/encore-active/eden/native-hle-overrides.cmake")

# The full JIT assertion header is versioned under vendor/encore-active.
# It is byte-equivalent to the previous pinned header + guarded override;
# only the Dynarmic target sees these exceptional-path assertion semantics.
set(EDEN_JIT_ASSERT_ROOT "${PORT_ROOT}/vendor/encore-active/eden/src")
if(NOT EXISTS "${EDEN_JIT_ASSERT_ROOT}/common/assert.h")
    message(FATAL_ERROR "Missing maintained JIT assertions")
endif()
if(PS5_NATIVE)
    target_include_directories(dynarmic BEFORE PRIVATE "${EDEN_JIT_ASSERT_ROOT}")
else()
    configure_file("${EDEN_JIT_ASSERT_ROOT}/common/assert.h"
        "${PORT_BUILD_DIR}/host-jit-assert/common/assert.h" COPYONLY)
    target_include_directories(dynarmic BEFORE PRIVATE "${PORT_BUILD_DIR}/host-jit-assert")
endif()
# Let the existing compiler inline across the JIT's translation units. Keep the
# rest of the native application on its qualified non-LTO build path.
target_compile_options(dynarmic PRIVATE -flto=thin)
if(PS5_NATIVE)
    # The PS5 CPU is Zen2. Keep the established GPU ThinLTO policy, and tune
    # host scheduling without widening the core/common/fiber instruction set.
    target_compile_options(video_core PRIVATE -flto=thin -march=znver2)
    foreach(eden_cpu_target common core dynarmic)
        target_compile_options(${eden_cpu_target} PRIVATE -mtune=znver2)
    endforeach()
    # DSP and shader translation contain substantial vector/integer work.
    # Enable the CPU's native ISA here while keeping separate multiply/add
    # rounding; this does not enable fast-math or change guest JIT features.
    foreach(eden_simd_target audio_core shader_recompiler)
        target_compile_options(${eden_simd_target} PRIVATE -march=znver2 -ffp-contract=off)
    endforeach()
endif()
if(NOT PS5_NATIVE)
    target_link_options(dynarmic INTERFACE -fuse-ld=lld-18)
endif()

# Clang 18 does not accept the upstream GCC TLS-dialect flag. Use the same
# compiler-rt emulated TLS configuration already qualified by G6 on PS5.
# Linux must match its system libstdc++'s native TLS ABI.
foreach(eden_target common core audio_core video_core hid_core network input_common frontend_common shader_recompiler gpu_logging dynarmic)
    if(TARGET ${eden_target})
        get_target_property(options ${eden_target} COMPILE_OPTIONS)
        if(options)
            list(FILTER options EXCLUDE REGEX "mtls-dialect")
            set_property(TARGET ${eden_target} PROPERTY COMPILE_OPTIONS "${options}")
        endif()
        if(PS5_NATIVE)
            target_compile_options(${eden_target} PRIVATE -femulated-tls)
        endif()
    endif()
endforeach()
if(PS5_NATIVE)
    set(COMPILER_RT "${PORT_ROOT}/.deps/compiler-rt-18.1.8")
    # Versioned compiler-rt native TLS runtime; no CMake source mutation.
    set(EDEN_MAINTAINED_EMUTLS
        "${PORT_ROOT}/vendor/encore-active/compiler-rt/emutls.c")
    if(NOT EXISTS "${EDEN_MAINTAINED_EMUTLS}")
        message(FATAL_ERROR "Missing maintained emulated TLS implementation")
    endif()
    target_sources(common PRIVATE "${EDEN_MAINTAINED_EMUTLS}" "${COMPILER_RT}/cpu_model_x86.c")
    target_include_directories(common PRIVATE "${COMPILER_RT}")
    # RADV's AMD addrlib uses __builtin_cpu_supports(), whose x86 runtime
    # state (__cpu_model/__cpu_features2) lives in compiler-rt. Linux CI gets
    # that from Clang's builtins archive; macOS cross-builds provide the same
    # pinned LLVM 18.1.8 implementation directly so the PS5 binary is identical
    # in semantics and does not depend on a host-Linux runtime archive.
    set_source_files_properties("${COMPILER_RT}/cpu_model_x86.c" PROPERTIES
        COMPILE_OPTIONS "-Wno-unused-function;-Wno-missing-declarations")

    # Switch 22.0+ may store compressed NSO segments as ZBIC, a Nintendo
    # zstd variant. The pinned Eden source predates upstream #4482.
    set(ZBIC_DIR "${PORT_ROOT}/.deps/zbic-11b08f27/src")
    if(NOT EXISTS "${ZBIC_DIR}/zstd.c")
        message(FATAL_ERROR "ZBIC source is missing (${ZBIC_DIR}); run make deps")
    endif()
    target_sources(common PRIVATE "${EDEN_PORT_DIR}/zbic_compression.cpp")
    target_include_directories(common PRIVATE "${ZBIC_DIR}")
    set_source_files_properties("${EDEN_PORT_DIR}/zbic_compression.cpp" PROPERTIES
        COMPILE_OPTIONS "-Wno-unused-function;-Wno-missing-declarations;-Wno-shadow")
    target_include_directories(core PRIVATE "${EDEN_PORT_DIR}")
    target_include_directories(video_core PRIVATE "${EDEN_PORT_DIR}")
else()
    # Canonical host uses the same pinned ZBIC decoder, directly from the
    # immutable vendor source tree; no native dependency bootstrap is needed.
    set(EDEN_HOST_ZBIC_DIR "${PORT_ROOT}/vendor/sources/zbic/src")
    foreach(eden_host_zbic_file IN ITEMS zstd.c zstd.h zstd_errors.h)
        if(NOT EXISTS "${EDEN_HOST_ZBIC_DIR}/${eden_host_zbic_file}")
            message(FATAL_ERROR "Missing pinned host ZBIC input ${eden_host_zbic_file}")
        endif()
    endforeach()
    target_sources(common PRIVATE "${EDEN_PORT_DIR}/zbic_compression.cpp")
    set_property(SOURCE "${EDEN_PORT_DIR}/zbic_compression.cpp" TARGET_DIRECTORY common
        APPEND PROPERTY INCLUDE_DIRECTORIES "${EDEN_HOST_ZBIC_DIR}")
    set_property(SOURCE "${EDEN_PORT_DIR}/zbic_compression.cpp" TARGET_DIRECTORY common
        APPEND PROPERTY COMPILE_OPTIONS -Wno-unused-function -Wno-missing-declarations -Wno-shadow)
endif()

# C++26 removes the deprecated codecvt conversion machinery used by the
# pinned Eden string utility. Select Eden upstream's maintained manual UTF
# conversions as a complete source owner for the PS5 build; do not suppress
# the deprecation diagnostics or mutate the pinned source cache.
if(PS5_NATIVE)
    set(EDEN_NATIVE_STRING_UTIL
        "${PORT_ROOT}/vendor/encore-active/eden/src/common/string_util.cpp")
    if(NOT EXISTS "${EDEN_NATIVE_STRING_UTIL}")
        message(FATAL_ERROR "Maintained native string_util.cpp is missing")
    endif()
    get_target_property(eden_native_common_sources common SOURCES)
    list(FIND eden_native_common_sources "string_util.cpp" eden_native_string_util_index)
    if(eden_native_string_util_index EQUAL -1)
        message(FATAL_ERROR "Pinned string_util.cpp source owner changed")
    endif()
    list(REMOVE_ITEM eden_native_common_sources "string_util.cpp")
    list(APPEND eden_native_common_sources "${EDEN_NATIVE_STRING_UTIL}")
    set_property(TARGET common PROPERTY SOURCES "${eden_native_common_sources}")
    message(STATUS "PS5 native: codecvt-free maintained Eden UTF conversion owner selected")
endif()

# Use the already-qualified no-arena allocation contract in the full core.
get_target_property(common_sources common SOURCES)
list(REMOVE_ITEM common_sources host_memory.cpp sparse_large_vector.cpp)
set_property(TARGET common PROPERTY SOURCES "${common_sources}")
target_sources(common PRIVATE "${PORT_ROOT}/src/host_memory.cpp" "${PORT_ROOT}/src/memory_pages.cpp")
# One PS5 stb implementation must decode both JPEG and PNG: the original
# Eden common/stb.h implements JPEG only, while GamesDB and avatars deliver
# genuine PNG scans. Do not link two stb implementations.
if(PS5_NATIVE)
    set(EDEN_NATIVE_STB_CODECS
        "${PORT_ROOT}/vendor/encore-active/eden/src/common/stb_image_png.cpp")
    if(NOT EXISTS "${EDEN_NATIVE_STB_CODECS}")
        message(FATAL_ERROR "Missing maintained PS5 JPEG+PNG decoder")
    endif()
    get_target_property(eden_stb_common_sources common SOURCES)
    list(FIND eden_stb_common_sources "stb.cpp" eden_stb_pinned_owner)
    if(eden_stb_pinned_owner EQUAL -1)
        message(FATAL_ERROR "Pinned common stb owner changed")
    endif()
    list(REMOVE_ITEM eden_stb_common_sources "stb.cpp")
    list(APPEND eden_stb_common_sources "${EDEN_NATIVE_STB_CODECS}")
    set_property(TARGET common PROPERTY SOURCES "${eden_stb_common_sources}")
    # Preserve only upstream stb's implementation-specific warning settings.
    set_source_files_properties("${EDEN_NATIVE_STB_CODECS}" PROPERTIES
        COMPILE_OPTIONS "-Wno-implicit-fallthrough;-Wno-missing-declarations;-Wno-missing-field-initializers")
endif()

# R457 PS5 demand-zero owner shared by NS1/NS2 guest layouts
# (4/6/8/10/12 GiB), with bounded 2 MiB physical residency.
# The historical EDEN_NS2_SPARSE_BACKING option name is retained for source
# compatibility; PS5 dual-NPDM production enables the generation-neutral owner.
set(EDEN_NS2_SPARSE_BACKING OFF)
if(PS5_NATIVE AND EDEN_REVIEWED_DUAL_NPDM)
    set(EDEN_NS2_SPARSE_BACKING ON)
endif()
if(EDEN_NS2_SPARSE_BACKING)
    if(NOT PS5_NATIVE)
        message(FATAL_ERROR "NS2 sparse PS5 direct-memory owner requires PS5_NATIVE")
    endif()
    target_sources(common PRIVATE "${PORT_ROOT}/src/ns2_sparse_guest.cpp")
    # Native CMake option is not automatically a C++ preprocessor define.
    # Keep the complete guest allocation path compiled as sparse, never
    # accidentally fall through to a 12 GiB dense direct-memory allocation.
    set_property(SOURCE "${PORT_ROOT}/src/host_memory.cpp"
        TARGET_DIRECTORY common APPEND PROPERTY COMPILE_DEFINITIONS "PS5_NATIVE=1")
    set_property(SOURCE "${PORT_ROOT}/src/ns2_sparse_guest.cpp"
        TARGET_DIRECTORY common APPEND PROPERTY COMPILE_DEFINITIONS "PS5_NATIVE=1")
    target_include_directories(common PRIVATE "${PORT_ROOT}/headless")
    target_compile_definitions(common PRIVATE EDEN_NS2_SPARSE_BACKING=1)
    target_compile_definitions(core PRIVATE EDEN_NS2_SPARSE_BACKING=1)
    # Kernel-owned shared pages are cleared before process PTEs exist.
    # Compile a maintained sparse-aware shared-memory implementation instead
    # of the uncommitted upstream zero-fill (first NS2 boot SIGSEGV).
    set(EDEN_NS2_SHARED_MEMORY_SOURCE
        "${PORT_ROOT}/vendor/encore-active/eden/src/core/hle/kernel/k_shared_memory.cpp")
    if(NOT EXISTS "${EDEN_NS2_SHARED_MEMORY_SOURCE}")
        message(FATAL_ERROR "Missing NS2 sparse shared-memory owner")
    endif()
    get_target_property(eden_sparse_core_sources core SOURCES)
    list(FIND eden_sparse_core_sources "hle/kernel/k_shared_memory.cpp" eden_sparse_shared_index)
    if(eden_sparse_shared_index EQUAL -1)
        message(FATAL_ERROR "NS2 sparse shared-memory original owner moved")
    endif()
    list(REMOVE_ITEM eden_sparse_core_sources "hle/kernel/k_shared_memory.cpp")
    list(APPEND eden_sparse_core_sources "${EDEN_NS2_SHARED_MEMORY_SOURCE}")
    set_property(TARGET core PROPERTY SOURCES "${eden_sparse_core_sources}")
    # PS5_NATIVE is not a transitive definition on the upstream static core
    # target. The maintained TU has two-key guards (PS5_NATIVE && sparse):
    # without THIS per-source define, its committed clear is compiled out
    # and the 17 MiB KSharedMemory::Initialize zero-fill faults in libc.
    # Keep the define limited to this reviewed native TU, not every core TU.
    set_property(SOURCE "${EDEN_NS2_SHARED_MEMORY_SOURCE}"
        TARGET_DIRECTORY core APPEND PROPERTY COMPILE_DEFINITIONS "PS5_NATIVE=1")
endif()
# Sparse JIT trim helpers are shared with Dynarmic. The native release
# uses the one sparse JIT allocator path; these are compile-time helpers.
target_include_directories(common PRIVATE "${EDEN_PORT_DIR}")

# Complete native sparse vector header is owned by Encore, not constructed
# at configure time. Preserve the prior include-overlay selection order.
set(EDEN_MAINTAINED_SPARSE_VECTOR
    "${PORT_ROOT}/vendor/encore-active/eden/src/common/sparse_large_vector.h")
if(NOT EXISTS "${EDEN_MAINTAINED_SPARSE_VECTOR}")
    message(FATAL_ERROR "Missing maintained sparse vector header")
endif()
file(MAKE_DIRECTORY "${PORT_BUILD_DIR}/sparse/common")
configure_file("${EDEN_MAINTAINED_SPARSE_VECTOR}"
    "${PORT_BUILD_DIR}/sparse/common/sparse_large_vector.h" COPYONLY)

# The fiber transition fix is a complete, versioned C++ translation unit.
# It was previously regenerated by CMake string(REPLACE) at each configure.
# The pinned original stays immutable in vendor/sources for audit/provenance.
set(EDEN_FIBER_ACTIVE "${PORT_ROOT}/vendor/encore-active/eden/src/common/fiber.cpp")
if(NOT EXISTS "${EDEN_FIBER_ACTIVE}")
    message(FATAL_ERROR "Missing tracked Encore fiber source")
endif()
get_target_property(common_sources common SOURCES)
list(REMOVE_ITEM common_sources fiber.cpp)
list(APPEND common_sources "${EDEN_FIBER_ACTIVE}")
set_property(TARGET common PROPERTY SOURCES "${common_sources}")

get_target_property(jit_sources dynarmic SOURCES)
list(FILTER jit_sources EXCLUDE REGEX "exception_handler_posix\\.cpp$")
set_property(TARGET dynarmic PROPERTY SOURCES "${jit_sources}")
# A32 fastmem: src/host_memory.cpp aliases 32-bit guest memory into a 4 GiB window at
# the PS5's 16 KiB page size; this handler sends faulting JIT accesses to their
# page-table fallback. Without it the generic handler keeps fastmem off.
option(EDEN_A32_FASTMEM "A32 fastmem window with JIT fault recovery" ON)
if(EDEN_A32_FASTMEM AND (PS5_NATIVE OR CMAKE_SYSTEM_NAME STREQUAL "Linux"))
    target_sources(dynarmic PRIVATE "${EDEN_PORT_DIR}/fastmem_handler.cpp")
else()
    target_sources(dynarmic PRIVATE "${PROJECT_SOURCE_DIR}/src/dynarmic/src/dynarmic/backend/exception_handler_generic.cpp")
endif()

  # Page-local W^X: constants stay RW/NX; old code stays RX unless patched.
  # Apply the same derivative to Linux host correctness/pressure tests.
if(PS5_NATIVE OR CMAKE_SYSTEM_NAME STREQUAL "Linux")
# Complete BlockOfCode sources are maintained in Encore, staged as byte-exact copies.
include("${EDEN_PORT_DIR}/jit-alias.cmake")
set(EDEN_MAINTAINED_BOC_ROOT "${PORT_ROOT}/vendor/encore-active/eden/src/dynarmic/src/dynarmic/backend/x64")
set(EDEN_BOC_HEADER "${EDEN_MAINTAINED_BOC_ROOT}/block_of_code.h")
if(PS5_NATIVE)
    set(EDEN_BOC_UNIT "${EDEN_MAINTAINED_BOC_ROOT}/block_of_code_native.cpp")
else()
    set(EDEN_BOC_UNIT "${EDEN_MAINTAINED_BOC_ROOT}/block_of_code_host.cpp")
endif()
foreach(EDEN_BOC_INPUT IN ITEMS "${EDEN_BOC_HEADER}" "${EDEN_BOC_UNIT}")
    if(NOT EXISTS "${EDEN_BOC_INPUT}")
        message(FATAL_ERROR "Missing maintained BlockOfCode input ${EDEN_BOC_INPUT}")
    endif()
endforeach()
configure_file("${EDEN_BOC_HEADER}"
    "${PORT_BUILD_DIR}/include/dynarmic/backend/x64/block_of_code.h" COPYONLY)
configure_file("${EDEN_BOC_UNIT}" "${PORT_BUILD_DIR}/block_of_code.cpp" COPYONLY)
target_include_directories(dynarmic BEFORE PUBLIC "${PORT_BUILD_DIR}/include")
target_include_directories(dynarmic PRIVATE "${EDEN_PORT_DIR}")
get_target_property(jit_sources dynarmic SOURCES)
list(FILTER jit_sources EXCLUDE REGEX "(^|/)block_of_code\\.cpp$")
set_property(TARGET dynarmic PROPERTY SOURCES "${jit_sources}")
target_sources(dynarmic PRIVATE "${PORT_BUILD_DIR}/block_of_code.cpp")
if(PS5_NATIVE)
    set_property(SOURCE "${PORT_BUILD_DIR}/block_of_code.cpp"
        TARGET_DIRECTORY dynarmic APPEND PROPERTY COMPILE_DEFINITIONS "PS5_NATIVE=1")
endif()
# Complete A32/A64 emitters and matched headers are maintained under encore-active.
# CMake only selects/copies the source, preserving the exact test build paths.
set(EDEN_MAINTAINED_EMIT_ROOT "${PORT_ROOT}/vendor/encore-active/eden/src/dynarmic/src/dynarmic/backend/x64")
set(EDEN_A64_EMITTER_UNIT "${EDEN_MAINTAINED_EMIT_ROOT}/a64_emit_x64_standard.cpp")
set(EDEN_A64_EMITTER_HEADER "${EDEN_MAINTAINED_EMIT_ROOT}/a64_emit_x64_standard.h")
foreach(EDEN_EMITTER_SOURCE IN ITEMS
        "${EDEN_MAINTAINED_EMIT_ROOT}/a32_emit_x64.cpp"
        "${EDEN_A64_EMITTER_UNIT}" "${EDEN_A64_EMITTER_HEADER}")
    if(NOT EXISTS "${EDEN_EMITTER_SOURCE}")
        message(FATAL_ERROR "Missing Encore-maintained emitter ${EDEN_EMITTER_SOURCE}")
    endif()
endforeach()
configure_file("${EDEN_A64_EMITTER_HEADER}"
    "${PORT_BUILD_DIR}/include/dynarmic/backend/x64/a64_emit_x64.h" COPYONLY)
foreach(bits 32 64)
    if(bits EQUAL 64)
        set(EDEN_EMITTER_UNIT "${EDEN_A64_EMITTER_UNIT}")
    else()
        set(EDEN_EMITTER_UNIT "${EDEN_MAINTAINED_EMIT_ROOT}/a32_emit_x64.cpp")
    endif()
    configure_file("${EDEN_EMITTER_UNIT}" "${PORT_BUILD_DIR}/a${bits}_emit_x64.cpp" COPYONLY)
    get_target_property(jit_sources dynarmic SOURCES)
    list(FILTER jit_sources EXCLUDE REGEX "(^|/)a${bits}_emit_x64\\.cpp$")
    set_property(TARGET dynarmic PROPERTY SOURCES "${jit_sources}")
    target_sources(dynarmic PRIVATE "${PORT_BUILD_DIR}/a${bits}_emit_x64.cpp")
endforeach()

endif()

# Compiled guest block ranges by 4 KiB page. Both the header and its
# translation unit have exactly one maintained owner in encore-active.
# This remains selected regardless of EDEN_SHARED_JIT.
set(EDEN_MAINTAINED_BLOCK_RANGE_DIR
    "${PORT_ROOT}/vendor/encore-active/eden/src/dynarmic/src/dynarmic/backend")
foreach(EDEN_BLOCK_RANGE_FILE IN ITEMS block_range_information.cpp block_range_information.h)
    if(NOT EXISTS "${EDEN_MAINTAINED_BLOCK_RANGE_DIR}/${EDEN_BLOCK_RANGE_FILE}")
        message(FATAL_ERROR "Missing maintained Dynarmic block-range ${EDEN_BLOCK_RANGE_FILE}")
    endif()
endforeach()
configure_file(
    "${EDEN_MAINTAINED_BLOCK_RANGE_DIR}/block_range_information.h"
    "${PORT_BUILD_DIR}/include/dynarmic/backend/block_range_information.h" COPYONLY)
get_target_property(range_sources dynarmic SOURCES)
list(FILTER range_sources EXCLUDE REGEX "(^|/)block_range_information\\.cpp$")
set_property(TARGET dynarmic PROPERTY SOURCES "${range_sources}")
target_sources(dynarmic PRIVATE
    "${EDEN_MAINTAINED_BLOCK_RANGE_DIR}/block_range_information.cpp")
# Keep the native header's original include shadowing and target-wide layout ABI.
target_compile_definitions(dynarmic PRIVATE EDEN_BLOCK_RANGE_PAGES=1)
if(PS5_NATIVE OR CMAKE_SYSTEM_NAME STREQUAL "Linux")
    eden_reg_alloc_sources()
endif()

# Complete x64 patch-lookup units; native omits perf-map formatting entirely.
set(EDEN_MAINTAINED_EMIT_X64_ROOT "${PORT_ROOT}/vendor/encore-active/eden/src/dynarmic/src/dynarmic/backend/x64")
if(PS5_NATIVE)
    set(EDEN_EMIT_X64_SOURCE "${EDEN_MAINTAINED_EMIT_X64_ROOT}/emit_x64_native.cpp")
else()
    set(EDEN_EMIT_X64_SOURCE "${EDEN_MAINTAINED_EMIT_X64_ROOT}/emit_x64_host.cpp")
endif()
if(NOT EXISTS "${EDEN_EMIT_X64_SOURCE}")
    message(FATAL_ERROR "Missing maintained common x64 emitter ${EDEN_EMIT_X64_SOURCE}")
endif()
configure_file("${EDEN_EMIT_X64_SOURCE}" "${PORT_BUILD_DIR}/emit_x64.cpp" COPYONLY)
get_target_property(jit_sources dynarmic SOURCES)
list(FILTER jit_sources EXCLUDE REGEX "(^|/)emit_x64\\.cpp$")
set_property(TARGET dynarmic PROPERTY SOURCES "${jit_sources}")
target_sources(dynarmic PRIVATE "${PORT_BUILD_DIR}/emit_x64.cpp")

# Dynarmic scalar translation and optimizer are tracked complete sources.
# impl/impl.cpp is included once by its adjacent translator.
set(EDEN_MAINTAINED_SCALAR_IMPL
    "${PORT_ROOT}/vendor/encore-active/eden/src/dynarmic/src/dynarmic/frontend/A64/translate/impl/impl.cpp")
set(EDEN_MAINTAINED_SCALAR_TRANSLATOR
    "${PORT_ROOT}/vendor/encore-active/eden/src/dynarmic/src/dynarmic/frontend/A64/translate/a64_translate.cpp")
set(EDEN_MAINTAINED_SCALAR_OPT
    "${PORT_ROOT}/vendor/encore-active/eden/src/dynarmic/src/dynarmic/ir/opt_passes.cpp")
foreach(EDEN_MAINTAINED_SCALAR_SOURCE IN ITEMS
        "${EDEN_MAINTAINED_SCALAR_IMPL}"
        "${EDEN_MAINTAINED_SCALAR_TRANSLATOR}"
        "${EDEN_MAINTAINED_SCALAR_OPT}")
    if(NOT EXISTS "${EDEN_MAINTAINED_SCALAR_SOURCE}")
        message(FATAL_ERROR "Missing maintained Dynarmic scalar file ${EDEN_MAINTAINED_SCALAR_SOURCE}")
    endif()
endforeach()
get_target_property(jit_sources dynarmic SOURCES)
list(FILTER jit_sources EXCLUDE REGEX "(^|/)a64_translate\\.cpp$")
list(FILTER jit_sources EXCLUDE REGEX "(^|/)opt_passes\\.cpp$")
set_property(TARGET dynarmic PROPERTY SOURCES "${jit_sources}")
target_sources(dynarmic PRIVATE
    "${EDEN_MAINTAINED_SCALAR_TRANSLATOR}"
    "${EDEN_MAINTAINED_SCALAR_OPT}")

# G07: single Encore-owned address decoder header, with C++ guards for
# checked A32 and the process-wide shared-JIT reservation policy.
set(EDEN_MAINTAINED_MEMORY_HEADER
    "${PORT_ROOT}/vendor/encore-active/eden/src/dynarmic/src/dynarmic/backend/x64/emit_x64_memory.h")
if(NOT EXISTS "${EDEN_MAINTAINED_MEMORY_HEADER}")
    message(FATAL_ERROR "Missing maintained Dynarmic memory decoder header")
endif()
configure_file("${EDEN_MAINTAINED_MEMORY_HEADER}"
    "${PORT_BUILD_DIR}/include/dynarmic/backend/x64/emit_x64_memory.h" COPYONLY)
if(EDEN_A32_FASTMEM)
    target_compile_definitions(dynarmic PRIVATE EDEN_A32_CHECKED_FASTMEM=1)
endif()

# G06: complete C++ include bodies; checked A32 and standard mode are
# explicit Encore-owned variants. Shared JIT uses compile-time guards.
set(EDEN_MAINTAINED_MEMORY_IMPL_ROOT
    "${PORT_ROOT}/vendor/encore-active/eden/src/dynarmic/src/dynarmic/backend/x64")
if(EDEN_A32_FASTMEM)
    set(EDEN_MAINTAINED_MEMORY_IMPL
        "${EDEN_MAINTAINED_MEMORY_IMPL_ROOT}/emit_x64_memory_checked.cpp.inc")
else()
    set(EDEN_MAINTAINED_MEMORY_IMPL
        "${EDEN_MAINTAINED_MEMORY_IMPL_ROOT}/emit_x64_memory_standard.cpp.inc")
endif()
if(NOT EXISTS "${EDEN_MAINTAINED_MEMORY_IMPL}")
    message(FATAL_ERROR "Missing maintained Dynarmic memory method unit ${EDEN_MAINTAINED_MEMORY_IMPL}")
endif()
configure_file("${EDEN_MAINTAINED_MEMORY_IMPL}"
    "${PORT_BUILD_DIR}/include/dynarmic/backend/x64/emit_x64_memory.cpp.inc" COPYONLY)
# New include overlays do not invalidate objects whose depfile still names
# upstream headers. Derive both translation units so the first build cannot
# silently keep old objects; subsequent depfiles track the overlay normally.
# Memory emitter units are complete Encore sources. Shared mode uses the
# existing target-wide EDEN_SHARED_JIT_LAYOUT compile definition, so
# its three monitor/configuration macros live in the source units.
set(EDEN_MAINTAINED_MEMORY_UNIT_DIR
    "${PORT_ROOT}/vendor/encore-active/eden/src/dynarmic/src/dynarmic/backend/x64")
get_target_property(jit_sources dynarmic SOURCES)
foreach(bits 32 64)
    set(memory_unit "a${bits}_emit_x64_memory.cpp")
    set(EDEN_MAINTAINED_MEMORY_UNIT
        "${EDEN_MAINTAINED_MEMORY_UNIT_DIR}/${memory_unit}")
    if(NOT EXISTS "${EDEN_MAINTAINED_MEMORY_UNIT}")
        message(FATAL_ERROR "Missing maintained memory emitter ${memory_unit}")
    endif()
    configure_file("${EDEN_MAINTAINED_MEMORY_UNIT}"
        "${PORT_BUILD_DIR}/${memory_unit}" COPYONLY)
    list(FILTER jit_sources EXCLUDE REGEX "(^|/)a${bits}_emit_x64_memory\\.cpp$")
    list(APPEND jit_sources "${PORT_BUILD_DIR}/${memory_unit}")
endforeach()
set_property(TARGET dynarmic PROPERTY SOURCES "${jit_sources}")

if(PS5_NATIVE)
    # The native spin-lock adjustment is a complete Encore source.
    set(EDEN_MAINTAINED_SPIN_LOCK
        "${PORT_ROOT}/vendor/encore-active/eden/src/dynarmic/src/dynarmic/common/spin_lock_x64.cpp")
    if(NOT EXISTS "${EDEN_MAINTAINED_SPIN_LOCK}")
        message(FATAL_ERROR "Missing maintained native Dynarmic spin lock")
    endif()
    get_target_property(jit_sources dynarmic SOURCES)
    list(FILTER jit_sources EXCLUDE REGEX "(^|/)spin_lock_x64\\.cpp$")
    set_property(TARGET dynarmic PROPERTY SOURCES "${jit_sources}")
    target_sources(dynarmic PRIVATE "${EDEN_MAINTAINED_SPIN_LOCK}")
    set_property(SOURCE "${EDEN_MAINTAINED_SPIN_LOCK}"
        TARGET_DIRECTORY dynarmic APPEND PROPERTY COMPILE_DEFINITIONS "PS5_NATIVE=1")
endif()

# A64 runtime variants are complete maintained C++ units.
# Compile-batch and DEV are source-defined gates rather than textual CMake rewrites.
set(EDEN_A64_INTERFACE_ROOT "${PORT_ROOT}/vendor/encore-active/eden/src/dynarmic/src/dynarmic/backend/x64")
set(EDEN_A64_INTERFACE_UNIT "${EDEN_A64_INTERFACE_ROOT}/a64_interface_standard.cpp")
if(NOT EXISTS "${EDEN_A64_INTERFACE_UNIT}")
    message(FATAL_ERROR "Missing maintained A64 interface ${EDEN_A64_INTERFACE_UNIT}")
endif()
configure_file("${EDEN_A64_INTERFACE_UNIT}" "${PORT_BUILD_DIR}/a64_interface.cpp" COPYONLY)
get_target_property(jit_sources dynarmic SOURCES)
list(FILTER jit_sources EXCLUDE REGEX "(^|/)a64_interface\\.cpp$")
set_property(TARGET dynarmic PROPERTY SOURCES "${jit_sources}")
target_sources(dynarmic PRIVATE "${PORT_BUILD_DIR}/a64_interface.cpp")
if(PS5_NATIVE)
    set_property(SOURCE "${PORT_BUILD_DIR}/a64_interface.cpp"
        TARGET_DIRECTORY dynarmic APPEND PROPERTY COMPILE_DEFINITIONS "PS5_NATIVE=1")
endif()

# Complete A32 native interface is Encore-owned; host uses the pinned original.
if(PS5_NATIVE)
    set(EDEN_MAINTAINED_A32_INTERFACE
        "${PORT_ROOT}/vendor/encore-active/eden/src/dynarmic/src/dynarmic/backend/x64/a32_interface_native.cpp")
    if(NOT EXISTS "${EDEN_MAINTAINED_A32_INTERFACE}")
        message(FATAL_ERROR "Missing Encore-maintained native A32 JIT interface")
    endif()
    configure_file("${EDEN_MAINTAINED_A32_INTERFACE}"
        "${PORT_BUILD_DIR}/a32_interface.cpp" COPYONLY)
    get_target_property(jit_sources dynarmic SOURCES)
    list(FILTER jit_sources EXCLUDE REGEX "(^|/)a32_interface\\.cpp$")
    set_property(TARGET dynarmic PROPERTY SOURCES "${jit_sources}")
    target_sources(dynarmic PRIVATE "${PORT_BUILD_DIR}/a32_interface.cpp")
endif()

# Dynarmic keeps its Xbyak dependency PRIVATE; the PS5-specific core
# wrapper also needs Xbyak::Error for typed allocator-only startup retries.
# Expose the imported header-only target to core without changing Dynarmic's
# public dependency surface or pulling a new Xbyak version.
if(PS5_NATIVE)
    target_link_libraries(core PRIVATE xbyak::xbyak)
endif()
# Carry both qualified JIT configurations into the maintained core wrappers.
# Select complete Encore source owners; never generate JIT C++ at configure time.
get_target_property(core_sources core SOURCES)
# G11 + X06: one complete Encore JIT translation unit per guest ISA.
# G11's historical C++ transformations are retained as host-test fixtures only.
set(EDEN_G11_INLINE_VALUE 0)
set(EDEN_G11_ROOT "${PORT_ROOT}/vendor/encore-active/eden/src/core/arm/dynarmic/g11")
if(PS5_NATIVE)
    set(EDEN_G11_PLATFORM native)
else()
    set(EDEN_G11_PLATFORM host)
endif()
set(EDEN_G11_PROFILE normal)
get_target_property(core_sources core SOURCES)
foreach(bits 32 64)
    set(relative "arm/dynarmic/arm_dynarmic_${bits}.cpp")
    set(EDEN_G11_SOURCE
        "${EDEN_G11_ROOT}/arm_dynarmic_${bits}_${EDEN_G11_PLATFORM}_${EDEN_G11_PROFILE}.cpp")
    if(NOT EXISTS "${EDEN_G11_SOURCE}")
        message(FATAL_ERROR "Missing maintained G11 A${bits} guest JIT unit")
    endif()
    list(FIND core_sources "${relative}" eden_g11_original_owner)
    if(eden_g11_original_owner EQUAL -1)
        message(FATAL_ERROR "G11 original A${bits} source moved; requalify selector")
    endif()
    list(REMOVE_ITEM core_sources "${relative}")
    list(APPEND core_sources "${EDEN_G11_SOURCE}")
    # The experimental opt-in is scoped to this translation unit only.
    set_source_files_properties("${EDEN_G11_SOURCE}" TARGET_DIRECTORY core PROPERTIES
        COMPILE_DEFINITIONS "EDEN_INLINE_EXCLUSIVES=${EDEN_G11_INLINE_VALUE}")
endforeach()
# G12: complete maintained PhysicalCore sources. No build-time C++ patches.
set(EDEN_PHYSICAL_CORE_DIR "${PORT_ROOT}/vendor/encore-active/eden/src/core/hle/kernel")
set(EDEN_PHYSICAL_CORE_SOURCE "${EDEN_PHYSICAL_CORE_DIR}/physical_core_standard.cpp")
if(NOT EXISTS "${EDEN_PHYSICAL_CORE_SOURCE}")
    message(FATAL_ERROR "Missing maintained PhysicalCore source ${EDEN_PHYSICAL_CORE_SOURCE}")
endif()
configure_file("${EDEN_PHYSICAL_CORE_SOURCE}" "${PORT_BUILD_DIR}/physical_core.cpp" COPYONLY)
list(REMOVE_ITEM core_sources "hle/kernel/physical_core.cpp")
list(APPEND core_sources "${PORT_BUILD_DIR}/physical_core.cpp")
# Guest scheduler spin lock is maintained as a complete qualified source, not a CMake rewrite.
set(eden_kernel_spin "${PORT_ROOT}/vendor/encore-active/eden/src/core/hle/kernel/k_spin_lock.cpp")
if(NOT EXISTS "${eden_kernel_spin}")
    message(FATAL_ERROR "Missing maintained guest scheduler lock source")
endif()
target_include_directories(core PRIVATE "${EDEN_PORT_DIR}")
list(REMOVE_ITEM core_sources "hle/kernel/k_spin_lock.cpp")
list(APPEND core_sources "${eden_kernel_spin}")
# One source owns queue correctness and tracing in the native application.
# Its profiling counters do not change the selected source graph.
set(EDEN_MAINTAINED_PROFILE_DEQUEUE
    "${PORT_ROOT}/vendor/encore-active/eden/src/core/hle/service/nvnflinger/buffer_queue_producer.cpp")
if(NOT EXISTS "${EDEN_MAINTAINED_PROFILE_DEQUEUE}")
    message(FATAL_ERROR "Missing maintained buffer queue producer source")
endif()
list(REMOVE_ITEM core_sources "hle/service/nvnflinger/buffer_queue_producer.cpp")
list(APPEND core_sources "${EDEN_MAINTAINED_PROFILE_DEQUEUE}")
# Consumer queue teardown must notify both host dequeue waiters and the
# guest Binder handle. Keep pinned Eden unmodified and select one source owner.
set(EDEN_MAINTAINED_NVNF_CONSUMER
    "${PORT_ROOT}/vendor/encore-active/eden/src/core/hle/service/nvnflinger/buffer_queue_consumer.cpp")
if(NOT EXISTS "${EDEN_MAINTAINED_NVNF_CONSUMER}")
    message(FATAL_ERROR "Missing maintained buffer queue consumer source")
endif()
list(REMOVE_ITEM core_sources "hle/service/nvnflinger/buffer_queue_consumer.cpp")
list(APPEND core_sources "${EDEN_MAINTAINED_NVNF_CONSUMER}")
# The native app selects one maintained standard guest IPC unit.
# The old development request-profiler source remains unselected.
set(EDEN_MAINTAINED_SVC_IPC_STANDARD
    "${PORT_ROOT}/vendor/encore-active/eden/src/core/hle/kernel/svc/svc_ipc_standard.cpp")
if(NOT EXISTS "${EDEN_MAINTAINED_SVC_IPC_STANDARD}")
    message(FATAL_ERROR "Missing maintained normal IPC SVC source")
endif()
list(REMOVE_ITEM core_sources "hle/kernel/svc/svc_ipc.cpp")
list(APPEND core_sources "${EDEN_MAINTAINED_SVC_IPC_STANDARD}")
# NS1 cache SVC: operate on the validated guest process memory, not a
# success-only stub or the caller's memory when targeting another process.
# Preserve the original Eden source for parity and select exactly one TU.
if(PS5_NATIVE)
    set(EDEN_NS1_SVC_CACHE
        "${PORT_ROOT}/vendor/encore-active/eden/src/core/hle/kernel/svc/svc_cache.cpp")
    if(NOT EXISTS "${EDEN_NS1_SVC_CACHE}")
        message(FATAL_ERROR "Missing maintained NS1 SVC cache implementation")
    endif()
    list(FIND core_sources "hle/kernel/svc/svc_cache.cpp" eden_ns1_svc_cache_index)
    if(eden_ns1_svc_cache_index LESS 0)
        message(FATAL_ERROR "Pinned NS1 SVC cache source selection changed")
    endif()
    list(REMOVE_ITEM core_sources "hle/kernel/svc/svc_cache.cpp")
    list(APPEND core_sources "${EDEN_NS1_SVC_CACHE}")
endif()
if(EDEN_A32_FASTMEM)
    # The window spans 4 GiB: only 32-bit applications get it as their fastmem arena.
    # The production backport materializes core/memory.cpp before configure.
    # Maintain the native A32-only fastmem guard as versioned C++, not a
    # configure-time rewrite of that materialized source.
    set(EDEN_MAINTAINED_A32_MEMORY
        "${PORT_ROOT}/vendor/encore-active/eden/src/core/memory.cpp")
    if(NOT EXISTS "${EDEN_MAINTAINED_A32_MEMORY}")
        message(FATAL_ERROR "Missing maintained A32 fastmem memory source")
    endif()
    list(REMOVE_ITEM core_sources "memory.cpp")
    list(APPEND core_sources "${EDEN_MAINTAINED_A32_MEMORY}")
    # Upstream places code at any 4 KiB offset below 16 MiB, which leaves three of four
    # layouts with every module page out of 16 KiB phase with its backing. Keep the same
    # range with 16 KiB steps so module chunks can alias.
    set(EDEN_MAINTAINED_CODE_LOADER
        "${PORT_ROOT}/vendor/encore-active/eden/src/core/loader/deconstructed_rom_directory.cpp")
    if(NOT EXISTS "${EDEN_MAINTAINED_CODE_LOADER}")
        message(FATAL_ERROR "Missing maintained aligned code loader")
    endif()
    list(REMOVE_ITEM core_sources "loader/deconstructed_rom_directory.cpp")
    list(APPEND core_sources "${EDEN_MAINTAINED_CODE_LOADER}")
endif()
# Lichii #947: preserve pinned archive, select one maintained VFS/PFS/NCA/RomFS TU each.
foreach(eden_vfs_relative IN ITEMS
        "file_sys/vfs/vfs.cpp"
        "file_sys/vfs/vfs_real.cpp"
        "file_sys/vfs/vfs_vector.cpp"
        "file_sys/partition_filesystem.cpp"
        "file_sys/fssystem/fssystem_integrity_verification_storage.cpp"
        "file_sys/fssystem/fssystem_nca_file_system_driver.cpp"
        "file_sys/romfs.cpp")
    set(eden_vfs_maintained
        "${PORT_ROOT}/vendor/encore-active/eden/src/core/${eden_vfs_relative}")
    if(NOT EXISTS "${eden_vfs_maintained}")
        message(FATAL_ERROR "Missing maintained VFS bounds owner: ${eden_vfs_relative}")
    endif()
    list(FIND core_sources "${eden_vfs_relative}" eden_vfs_pinned_index)
    if(eden_vfs_pinned_index LESS 0)
        message(FATAL_ERROR "Pinned VFS owner moved: ${eden_vfs_relative}")
    endif()
    list(REMOVE_ITEM core_sources "${eden_vfs_relative}")
    list(APPEND core_sources "${eden_vfs_maintained}")
endforeach()
# NSZ/XCZ: select reviewed full C++ source owners instead of generating C++
# with CMake string replacements. Preserve pinned Eden source unchanged.
foreach(eden_ncz_relative IN ITEMS
        "file_sys/submission_package.cpp"
        "file_sys/card_image.cpp"
        "loader/loader.cpp"
        "loader/nsp.cpp"
        "file_sys/registered_cache.cpp")
    set(eden_ncz_maintained
        "${PORT_ROOT}/vendor/encore-active/eden/src/core/${eden_ncz_relative}")
    if(NOT EXISTS "${eden_ncz_maintained}")
        message(FATAL_ERROR "Missing maintained NCZ integration: ${eden_ncz_relative}")
    endif()
    list(FIND core_sources "${eden_ncz_relative}" eden_ncz_pinned_index)
    if(eden_ncz_pinned_index LESS 0)
        message(FATAL_ERROR "Pinned NCZ source selection changed: ${eden_ncz_relative}")
    endif()
    list(REMOVE_ITEM core_sources "${eden_ncz_relative}")
    list(APPEND core_sources "${eden_ncz_maintained}")
endforeach()
# Extracted AOC: use the shared vendor source owners for both NS1 and
# experimental NS2, not duplicated frontend implementations. These are
# complete maintained units selected in place of pristine upstream sources.
foreach(eden_aoc_relative IN ITEMS
        "file_sys/romfs_factory.cpp"
        "hle/service/aoc/addon_content_manager.cpp")
    set(eden_aoc_maintained
        "${PORT_ROOT}/vendor/encore-active/eden/src/core/${eden_aoc_relative}")
    if(NOT EXISTS "${eden_aoc_maintained}")
        message(FATAL_ERROR "Missing maintained extracted AOC source: ${eden_aoc_relative}")
    endif()
    list(FIND core_sources "${eden_aoc_relative}" eden_aoc_index)
    if(eden_aoc_index LESS 0)
        message(FATAL_ERROR "Pristine AOC owner missing from core sources: ${eden_aoc_relative}")
    endif()
    list(REMOVE_ITEM core_sources "${eden_aoc_relative}")
    list(APPEND core_sources "${eden_aoc_maintained}")
endforeach()
list(APPEND core_sources "${EDEN_PORT_DIR}/ncz.cpp")
# DNSP/DXCI reuse the same NSP/XCI/NCA source graph. The decrypted
# headers and plaintext sections differ; never add a second loader.
foreach(eden_plaintext_content_relative IN ITEMS
        "file_sys/content_archive.cpp"
        "file_sys/fssystem/fssystem_nca_reader.cpp")
    set(eden_plaintext_content_owner
        "${PORT_ROOT}/vendor/encore-active/eden/src/core/${eden_plaintext_content_relative}")
    if(NOT EXISTS "${eden_plaintext_content_owner}")
        message(FATAL_ERROR "Missing maintained plaintext NCA source: ${eden_plaintext_content_owner}")
    endif()
    list(FIND core_sources "${eden_plaintext_content_relative}"
        eden_plaintext_content_pinned)
    if(eden_plaintext_content_pinned LESS 0)
        message(FATAL_ERROR "Pinned NCA source moved: ${eden_plaintext_content_relative}")
    endif()
    list(REMOVE_ITEM core_sources "${eden_plaintext_content_relative}")
    list(APPEND core_sources "${eden_plaintext_content_owner}")
endforeach()
# Both the adapter and the two NCZ-aware full source owners use this header.
target_include_directories(core PRIVATE "${EDEN_PORT_DIR}")
# The decompressor is the same pinned zstd library as the existing native NSO
# ZBIC support; do not download or build an unrelated copy.
if(TARGET libzstd_static)
    target_link_libraries(core PRIVATE libzstd_static)
endif()
set_property(TARGET core PROPERTY SOURCES "${core_sources}")
# The guest title is the owner of a zero-ID cache storage request.
set(EDEN_MAINTAINED_SAVEDATA
    "${PORT_ROOT}/vendor/encore-active/eden/src/core/file_sys/savedata_factory.cpp")
if(NOT EXISTS "${EDEN_MAINTAINED_SAVEDATA}")
    message(FATAL_ERROR "Missing maintained per-title cache storage source")
endif()
get_target_property(eden_savedata_sources core SOURCES)
list(REMOVE_ITEM eden_savedata_sources "file_sys/savedata_factory.cpp")
list(APPEND eden_savedata_sources "${EDEN_MAINTAINED_SAVEDATA}")
set_property(TARGET core PROPERTY SOURCES "${eden_savedata_sources}")
# Use a maintained bounded shader local-memory translator, keeping the pinned source untouched.
set(EDEN_MAINTAINED_SHADER_LOCAL
    "${PORT_ROOT}/vendor/encore-active/eden/src/shader_recompiler/frontend/maxwell/translate/impl/load_store_local_shared.cpp")
if(NOT EXISTS "${EDEN_MAINTAINED_SHADER_LOCAL}")
    message(FATAL_ERROR "Missing maintained shader local scratch translator")
endif()
get_target_property(eden_shader_sources shader_recompiler SOURCES)
list(FIND eden_shader_sources "frontend/maxwell/translate/impl/load_store_local_shared.cpp" eden_shader_local_position)
if(eden_shader_local_position LESS 0)
    message(FATAL_ERROR "Pinned shader local translator target changed")
endif()
list(REMOVE_ITEM eden_shader_sources "frontend/maxwell/translate/impl/load_store_local_shared.cpp")
list(APPEND eden_shader_sources "${EDEN_MAINTAINED_SHADER_LOCAL}")
set_property(TARGET shader_recompiler PROPERTY SOURCES "${eden_shader_sources}")

# NS1 Maxwell ATOM.CAS: select the maintained translator that rejects R254 as
# the first register of the compare/replacement pair. Keep the pinned Eden
# source immutable and replace exactly one TU in the native PS5 target.
if(PS5_NATIVE)
    set(EDEN_NS1_MAXWELL_ATOMIC_SOURCE
        "${PORT_ROOT}/vendor/encore-active/eden/src/shader_recompiler/frontend/maxwell/translate/impl/atomic_operations_global_memory.cpp")
    if(NOT EXISTS "${EDEN_NS1_MAXWELL_ATOMIC_SOURCE}")
        message(FATAL_ERROR "Missing maintained NS1 Maxwell atomic translator")
    endif()
    get_target_property(eden_ns1_atomic_sources shader_recompiler SOURCES)
    list(FIND eden_ns1_atomic_sources
         "frontend/maxwell/translate/impl/atomic_operations_global_memory.cpp"
         eden_ns1_atomic_pinned)
    if(eden_ns1_atomic_pinned LESS 0)
        message(FATAL_ERROR "Pinned Maxwell atomic translator owner changed")
    endif()
    list(REMOVE_ITEM eden_ns1_atomic_sources
         "frontend/maxwell/translate/impl/atomic_operations_global_memory.cpp")
    list(APPEND eden_ns1_atomic_sources "${EDEN_NS1_MAXWELL_ATOMIC_SOURCE}")
    set_property(TARGET shader_recompiler PROPERTY SOURCES "${eden_ns1_atomic_sources}")
endif()

# NS1 Maxwell FP64 condition codes: select the reviewed DADD/DMUL translators.
# The maintained sources update only Z/N for .CC and preserve C/O, matching
# the measured Maxwell/Tesla floating condition-code relation to zero.
if(PS5_NATIVE)
    set(EDEN_NS1_FP64_CC_ROOT
        "${PORT_ROOT}/vendor/encore-active/eden/src/shader_recompiler/frontend/maxwell/translate/impl")
    foreach(eden_ns1_fp64_cc_unit IN ITEMS double_add.cpp double_multiply.cpp)
        set(eden_ns1_fp64_cc_source "${EDEN_NS1_FP64_CC_ROOT}/${eden_ns1_fp64_cc_unit}")
        if(NOT EXISTS "${eden_ns1_fp64_cc_source}")
            message(FATAL_ERROR "Missing maintained NS1 FP64 CC translator: ${eden_ns1_fp64_cc_unit}")
        endif()
        get_target_property(eden_ns1_fp64_cc_sources shader_recompiler SOURCES)
        list(FIND eden_ns1_fp64_cc_sources
             "frontend/maxwell/translate/impl/${eden_ns1_fp64_cc_unit}"
             eden_ns1_fp64_cc_pinned)
        if(eden_ns1_fp64_cc_pinned LESS 0)
            message(FATAL_ERROR "Pinned FP64 CC translator owner changed: ${eden_ns1_fp64_cc_unit}")
        endif()
        list(REMOVE_ITEM eden_ns1_fp64_cc_sources
             "frontend/maxwell/translate/impl/${eden_ns1_fp64_cc_unit}")
        list(APPEND eden_ns1_fp64_cc_sources "${eden_ns1_fp64_cc_source}")
        set_property(TARGET shader_recompiler PROPERTY SOURCES "${eden_ns1_fp64_cc_sources}")
    endforeach()
endif()

# NS1 Maxwell FP32 condition codes: select the reviewed FADD/FMUL translators.
# These sources set Z/N from the final post-SAT/FMZ value and preserve C/O.
if(PS5_NATIVE)
    set(EDEN_NS1_FP32_CC_ROOT
        "${PORT_ROOT}/vendor/encore-active/eden/src/shader_recompiler/frontend/maxwell/translate/impl")
    foreach(eden_ns1_fp32_cc_unit IN ITEMS floating_point_add.cpp floating_point_multiply.cpp)
        set(eden_ns1_fp32_cc_source "${EDEN_NS1_FP32_CC_ROOT}/${eden_ns1_fp32_cc_unit}")
        if(NOT EXISTS "${eden_ns1_fp32_cc_source}")
            message(FATAL_ERROR "Missing maintained NS1 FP32 CC translator: ${eden_ns1_fp32_cc_unit}")
        endif()
        get_target_property(eden_ns1_fp32_cc_sources shader_recompiler SOURCES)
        list(FIND eden_ns1_fp32_cc_sources
             "frontend/maxwell/translate/impl/${eden_ns1_fp32_cc_unit}"
             eden_ns1_fp32_cc_pinned)
        if(eden_ns1_fp32_cc_pinned LESS 0)
            message(FATAL_ERROR "Pinned FP32 CC translator owner changed: ${eden_ns1_fp32_cc_unit}")
        endif()
        list(REMOVE_ITEM eden_ns1_fp32_cc_sources
             "frontend/maxwell/translate/impl/${eden_ns1_fp32_cc_unit}")
        list(APPEND eden_ns1_fp32_cc_sources "${eden_ns1_fp32_cc_source}")
        set_property(TARGET shader_recompiler PROPERTY SOURCES "${eden_ns1_fp32_cc_sources}")
    endforeach()
endif()

# NS1 Maxwell fused/min-max condition codes: select the reviewed FFMA,
# DFMA and FMNMX translators. DMNMX.CC intentionally remains fail-closed:
# current hardware evidence only covers a bounded set of exact words/cubes.
if(PS5_NATIVE)
    set(EDEN_NS1_FLOAT_CC_EXTRA_ROOT
        "${PORT_ROOT}/vendor/encore-active/eden/src/shader_recompiler/frontend/maxwell/translate/impl")
    foreach(eden_ns1_float_cc_unit IN ITEMS
            floating_point_fused_multiply_add.cpp
            double_fused_multiply_add.cpp
            floating_point_min_max.cpp)
        set(eden_ns1_float_cc_source "${EDEN_NS1_FLOAT_CC_EXTRA_ROOT}/${eden_ns1_float_cc_unit}")
        if(NOT EXISTS "${eden_ns1_float_cc_source}")
            message(FATAL_ERROR "Missing maintained NS1 floating CC translator: ${eden_ns1_float_cc_unit}")
        endif()
        get_target_property(eden_ns1_float_cc_sources shader_recompiler SOURCES)
        list(FIND eden_ns1_float_cc_sources
             "frontend/maxwell/translate/impl/${eden_ns1_float_cc_unit}"
             eden_ns1_float_cc_pinned)
        if(eden_ns1_float_cc_pinned LESS 0)
            message(FATAL_ERROR "Pinned floating CC translator owner changed: ${eden_ns1_float_cc_unit}")
        endif()
        list(REMOVE_ITEM eden_ns1_float_cc_sources
             "frontend/maxwell/translate/impl/${eden_ns1_float_cc_unit}")
        list(APPEND eden_ns1_float_cc_sources "${eden_ns1_float_cc_source}")
        set_property(TARGET shader_recompiler PROPERTY SOURCES "${eden_ns1_float_cc_sources}")
    endforeach()
endif()

# NS1 PIXLD.CovMask: select the complete maintained SampleMask chain.
# SPIR-V is the production guest backend; GLSL is implemented as well.
# GLASM remains explicit fail-closed, matching the reviewed upstream state.
if(PS5_NATIVE)
    set(EDEN_NS1_SAMPLE_MASK_ROOT
        "${PORT_ROOT}/vendor/encore-active/eden/src/shader_recompiler")
    set(eden_ns1_sample_mask_units
        backend/spirv/emit_spirv_context_get_set.cpp
        backend/spirv/spirv_emit_context.cpp
        frontend/maxwell/translate/impl/pixel_load.cpp)
    if(ENABLE_OPENGL)
        list(APPEND eden_ns1_sample_mask_units
            backend/glasm/emit_glasm_context_get_set.cpp
            backend/glsl/emit_glsl_context_get_set.cpp)
    endif()
    foreach(eden_ns1_sample_mask_unit IN LISTS eden_ns1_sample_mask_units)
        set(eden_ns1_sample_mask_source
            "${EDEN_NS1_SAMPLE_MASK_ROOT}/${eden_ns1_sample_mask_unit}")
        if(NOT EXISTS "${eden_ns1_sample_mask_source}")
            message(FATAL_ERROR "Missing maintained NS1 SampleMask source: ${eden_ns1_sample_mask_unit}")
        endif()
        get_target_property(eden_ns1_sample_mask_sources shader_recompiler SOURCES)
        list(FIND eden_ns1_sample_mask_sources
             "${eden_ns1_sample_mask_unit}"
             eden_ns1_sample_mask_pinned)
        if(eden_ns1_sample_mask_pinned LESS 0)
            message(FATAL_ERROR "Pinned SampleMask owner changed: ${eden_ns1_sample_mask_unit}")
        endif()
        list(REMOVE_ITEM eden_ns1_sample_mask_sources "${eden_ns1_sample_mask_unit}")
        list(APPEND eden_ns1_sample_mask_sources "${eden_ns1_sample_mask_source}")
        set_property(TARGET shader_recompiler PROPERTY SOURCES "${eden_ns1_sample_mask_sources}")
    endforeach()
endif()

# NS1 image atomic Inc32/Dec32: select the maintained SPIR-V emitter with
# an inline image-pointer CAS loop. Descriptor-array indexing remains a
# separate fail-closed concern and is not silently folded into this fix.
if(PS5_NATIVE)
    set(EDEN_NS1_IMAGE_ATOMIC_SOURCE
        "${PORT_ROOT}/vendor/encore-active/eden/src/shader_recompiler/backend/spirv/emit_spirv_image_atomic.cpp")
    if(NOT EXISTS "${EDEN_NS1_IMAGE_ATOMIC_SOURCE}")
        message(FATAL_ERROR "Missing maintained NS1 SPIR-V image atomic emitter")
    endif()
    get_target_property(eden_ns1_image_atomic_sources shader_recompiler SOURCES)
    list(FIND eden_ns1_image_atomic_sources
         "backend/spirv/emit_spirv_image_atomic.cpp"
         eden_ns1_image_atomic_pinned)
    if(eden_ns1_image_atomic_pinned LESS 0)
        message(FATAL_ERROR "Pinned SPIR-V image atomic owner changed")
    endif()
    list(REMOVE_ITEM eden_ns1_image_atomic_sources
         "backend/spirv/emit_spirv_image_atomic.cpp")
    list(APPEND eden_ns1_image_atomic_sources "${EDEN_NS1_IMAGE_ATOMIC_SOURCE}")
    set_property(TARGET shader_recompiler PROPERTY SOURCES "${eden_ns1_image_atomic_sources}")
endif()

# NS1 storage image descriptor arrays: the maintained context declares
# OpTypeArray descriptors and the maintained image emitter enforces bounded
# constant indices plus feature-gated non-uniform dynamic indexing.
if(PS5_NATIVE)
    set(EDEN_NS1_IMAGE_DESCRIPTOR_SOURCE
        "${PORT_ROOT}/vendor/encore-active/eden/src/shader_recompiler/backend/spirv/emit_spirv_image.cpp")
    if(NOT EXISTS "${EDEN_NS1_IMAGE_DESCRIPTOR_SOURCE}")
        message(FATAL_ERROR "Missing maintained NS1 SPIR-V image descriptor emitter")
    endif()
    get_target_property(eden_ns1_image_descriptor_sources shader_recompiler SOURCES)
    list(FIND eden_ns1_image_descriptor_sources
         "backend/spirv/emit_spirv_image.cpp"
         eden_ns1_image_descriptor_pinned)
    if(eden_ns1_image_descriptor_pinned LESS 0)
        message(FATAL_ERROR "Pinned SPIR-V image descriptor owner changed")
    endif()
    list(REMOVE_ITEM eden_ns1_image_descriptor_sources
         "backend/spirv/emit_spirv_image.cpp")
    list(APPEND eden_ns1_image_descriptor_sources "${EDEN_NS1_IMAGE_DESCRIPTOR_SOURCE}")
    set_property(TARGET shader_recompiler PROPERTY SOURCES "${eden_ns1_image_descriptor_sources}")
endif()

# NS1 Maxwell numeric FP min/max: select the single maintained SPIR-V emitter.
# FMin/FMax leave a NaN operand undefined; the NVIDIA guest selects the
# numeric operand.  The reviewed NMin/NMax translation is also understood by
# the PS5 RADV SPIR-V front end. No Title ID or shader-key special casing.
if(PS5_NATIVE)
    set(EDEN_NS1_NAN_MINMAX_SOURCE
        "${PORT_ROOT}/vendor/encore-active/eden/src/shader_recompiler/backend/spirv/emit_spirv_floating_point.cpp")
    if(NOT EXISTS "${EDEN_NS1_NAN_MINMAX_SOURCE}")
        message(FATAL_ERROR "Missing NS1 numeric min/max SPIR-V emitter")
    endif()
    get_target_property(eden_ns1_fp_sources shader_recompiler SOURCES)
    list(FIND eden_ns1_fp_sources
         "backend/spirv/emit_spirv_floating_point.cpp" eden_ns1_fp_pinned)
    if(eden_ns1_fp_pinned LESS 0)
        message(FATAL_ERROR "Pinned SPIR-V floating-point emitter owner changed")
    endif()
    list(REMOVE_ITEM eden_ns1_fp_sources "backend/spirv/emit_spirv_floating_point.cpp")
    list(APPEND eden_ns1_fp_sources "${EDEN_NS1_NAN_MINMAX_SOURCE}")
    set_property(TARGET shader_recompiler PROPERTY SOURCES "${eden_ns1_fp_sources}")
endif()
# PS5_NATIVE is a CMake option, not a transitive preprocessor definition for
# core or video_core. Only these two pinned TUs own the address guards below.
# Do NOT enable it broadly for every upstream C++ source.
if(PS5_NATIVE)
    # Keep the pinned collector source immutable. The maintained header fixes
    # an atomic page-transition race only for the native target. Make this
    # sole-header override PUBLIC so consumers share one inline definition.
    set(EDEN_NATIVE_DIRTY_HEADER_ROOT
        "${PORT_ROOT}/vendor/encore-active/eden/src")
    if(NOT EXISTS "${EDEN_NATIVE_DIRTY_HEADER_ROOT}/core/gpu_dirty_memory_manager.h")
        message(FATAL_ERROR "Missing maintained native GPU dirty collector")
    endif()
    # Override the immutable shipping guest policy on native builds without
    # changing the backport manifest or the host launcher's network clients.
    if(NOT EXISTS "${EDEN_NATIVE_DIRTY_HEADER_ROOT}/core/hle/service/sockets/encore_guest_network_policy.h")
        message(FATAL_ERROR "Missing maintained native guest offline policy")
    endif()
    target_include_directories(core BEFORE PUBLIC "${EDEN_NATIVE_DIRTY_HEADER_ROOT}")
    # The native guest-memory header is shared by core and video_core.
    # The latter instantiates GPU write-back templates in its own TUs.
    if(NOT EXISTS "${EDEN_NATIVE_DIRTY_HEADER_ROOT}/core/guest_memory.h")
        message(FATAL_ERROR "Missing maintained native guest memory bounds")
    endif()
    # The native device-memory instantiation must discard stale contiguous
    # mapping metadata on Unmap and default (untracked) Map. Source-only
    # consumers keep the pinned upstream implementation.
    if(NOT EXISTS "${EDEN_NATIVE_DIRTY_HEADER_ROOT}/core/device_memory_manager.inc")
        message(FATAL_ERROR "Missing maintained native device memory continuity")
    endif()
    target_include_directories(video_core BEFORE PRIVATE "${EDEN_NATIVE_DIRTY_HEADER_ROOT}")
    # G13/X05 consolidated: source-complete native memory units, no
    # source string manipulation and no generator under headless CMake.
    set(EDEN_NATIVE_MEMORY_ROOT "${PORT_ROOT}/vendor/encore-active/eden/src/core")
    if(EDEN_A32_FASTMEM)
        set(EDEN_NATIVE_GUEST_SOURCE "${EDEN_NATIVE_MEMORY_ROOT}/memory_native_a32.cpp")
        set(eden_native_memory_owner "${EDEN_MAINTAINED_A32_MEMORY}")
    else()
        set(EDEN_NATIVE_GUEST_SOURCE "${EDEN_NATIVE_MEMORY_ROOT}/memory_native_standard.cpp")
        set(eden_native_memory_owner "memory.cpp")
    endif()
    if(NOT EXISTS "${EDEN_NATIVE_GUEST_SOURCE}")
        message(FATAL_ERROR "Missing maintained native guest memory source")
    endif()
    get_target_property(core_sources core SOURCES)
    list(FIND core_sources "${eden_native_memory_owner}" eden_native_memory_owner_index)
    if(eden_native_memory_owner_index EQUAL -1)
        message(FATAL_ERROR "G13 native memory owner missing from core target")
    endif()
    list(REMOVE_ITEM core_sources "${eden_native_memory_owner}")
    list(APPEND core_sources "${EDEN_NATIVE_GUEST_SOURCE}")
    set_property(TARGET core PROPERTY SOURCES "${core_sources}")
    # This native-only define MUST follow the selected complete translation
    # unit. core's target-level definitions do not transitively imply it.
    set_property(SOURCE "${EDEN_NATIVE_GUEST_SOURCE}" TARGET_DIRECTORY core
        APPEND PROPERTY COMPILE_DEFINITIONS "PS5_NATIVE=1")
    set_property(SOURCE "${PROJECT_SOURCE_DIR}/src/video_core/host1x/gpu_device_memory_manager.cpp"
        TARGET_DIRECTORY video_core APPEND PROPERTY COMPILE_DEFINITIONS "PS5_NATIVE=1")
    # Upstream core is a distinct static target: PS5_NATIVE on eden-headless
    # does NOT propagate here. Disable Switch HOME/Capture applet behavior
    # only in the pinned AM poller, leaving desktop behavior unchanged.
    set_property(SOURCE "${PROJECT_SOURCE_DIR}/src/core/hle/service/am/button_poller.cpp"
        TARGET_DIRECTORY core APPEND PROPERTY COMPILE_DEFINITIONS "PS5_NATIVE=1")
endif()
# R457 NS1 AudioOut: the frozen vendor sources remain immutable.
# The selected PS5 AudioOut TU must share the same canonical maintained memory.h
# readiness declaration as BOTH PS5 memory implementations. No duplicate audio
# TU, shadow include tree or memory owner.
if(PS5_NATIVE)
    set(EDEN_NS1_AUDIO_ROOT
        "${PORT_ROOT}/vendor/encore-active/eden")
    set(EDEN_NS1_AUDIO_INCLUDE_ROOT
        "${EDEN_NS1_AUDIO_ROOT}/src")
    set(EDEN_NS1_AUDIO_HEADER
        "${EDEN_NS1_AUDIO_INCLUDE_ROOT}/core/memory.h")
    set(EDEN_NS1_AUDIO_SOURCE
        "${EDEN_NS1_AUDIO_INCLUDE_ROOT}/audio_core/device/device_session.cpp")
    foreach(eden_ns1_audio_owned IN ITEMS
            "${EDEN_NS1_AUDIO_HEADER}" "${EDEN_NS1_AUDIO_SOURCE}"
            "${EDEN_NS1_AUDIO_ROOT}/src/core/memory_native_a32.cpp"
            "${EDEN_NS1_AUDIO_ROOT}/src/core/memory_native_standard.cpp")
        if(NOT EXISTS "${eden_ns1_audio_owned}")
            message(FATAL_ERROR "R457 native audio memory owner missing: ${eden_ns1_audio_owned}")
        endif()
    endforeach()
    # The existing selected native memory source above compiles with PS5_NATIVE
    # and implements ReadyForAudioRead for its selected A32/standard profile.
    target_include_directories(core BEFORE PUBLIC
        "${EDEN_NS1_AUDIO_INCLUDE_ROOT}")
    get_target_property(eden_ns1_audio_units audio_core SOURCES)
    list(FIND eden_ns1_audio_units "device/device_session.cpp"
         eden_ns1_audio_orig)
    if(eden_ns1_audio_orig LESS 0)
        message(FATAL_ERROR "R457 pinned native AudioOut source owner changed")
    endif()
    list(REMOVE_ITEM eden_ns1_audio_units "device/device_session.cpp")
    list(APPEND eden_ns1_audio_units "${EDEN_NS1_AUDIO_SOURCE}")
    set_property(TARGET audio_core PROPERTY SOURCES "${eden_ns1_audio_units}")
    if(NOT EXISTS "${PORT_ROOT}/headless/audio_in_silence.h")
        message(FATAL_ERROR "C00 native AudioIn bounded PCM contract missing")
    endif()
    target_include_directories(audio_core BEFORE PRIVATE
        "${EDEN_NS1_AUDIO_INCLUDE_ROOT}"
        "${PORT_ROOT}/headless")
    set_property(SOURCE "${EDEN_NS1_AUDIO_SOURCE}" TARGET_DIRECTORY audio_core
        APPEND PROPERTY COMPILE_DEFINITIONS "PS5_NATIVE=1")
    message(STATUS "R457: native AudioOut and both memory profiles share readiness overlay")
endif()

# Maintained service source: title metadata null handling plus a dev-only
# witness of the version resolved from guest update content.
set(EDEN_APP_FUNCTION_SOURCE "${PORT_ROOT}/vendor/encore-active/eden/src/core/hle/service/am/service/application_functions.cpp")
if(NOT EXISTS "${EDEN_APP_FUNCTION_SOURCE}")
    message(FATAL_ERROR "Missing maintained guest application metadata service")
endif()
list(FIND core_sources "hle/service/am/service/application_functions.cpp" eden_app_old)
if(eden_app_old EQUAL -1)
    message(FATAL_ERROR "Pinned application metadata service source moved")
endif()
list(REMOVE_ITEM core_sources "hle/service/am/service/application_functions.cpp")
list(APPEND core_sources "${EDEN_APP_FUNCTION_SOURCE}")
set_property(TARGET core PROPERTY SOURCES "${core_sources}")
# Core's NS query service owns this implementation from frontend_common.
target_sources(core PRIVATE "${PROJECT_SOURCE_DIR}/src/frontend_common/play_time_manager.cpp")

# The Core::System overlay is a fully maintained Encore source in both profiles.
# CMake only chooses and copies the exact variant; no configure-time C++ patches.
set(EDEN_MAINTAINED_CORE_SYSTEM_ROOT
    "${PORT_ROOT}/vendor/encore-active/eden/src/core")
if(PS5_NATIVE)
    set(EDEN_MAINTAINED_CORE_SYSTEM "${EDEN_MAINTAINED_CORE_SYSTEM_ROOT}/core_native.cpp")
else()
    set(EDEN_MAINTAINED_CORE_SYSTEM "${EDEN_MAINTAINED_CORE_SYSTEM_ROOT}/core_standard.cpp")
endif()
# After selecting Encore's native Core::System owner, replace it with the
# reviewed derivative for extracted NS2 games in the SINGLE final PS5 binary.
# NS1 keeps its configured memory layout; the native diagnostics and all
# existing fastmem/synchronization behavior are retained in this derivative.
if(PS5_NATIVE AND EDEN_REVIEWED_DUAL_NPDM)
    set(EDEN_MAINTAINED_CORE_SYSTEM
        "${PORT_ROOT}/vendor/encore-active/eden/src/core/core.cpp")
endif()
if(NOT EXISTS "${EDEN_MAINTAINED_CORE_SYSTEM}")
    message(FATAL_ERROR "Missing maintained Core::System source")
endif()
configure_file("${EDEN_MAINTAINED_CORE_SYSTEM}" "${PORT_BUILD_DIR}/core.cpp" COPYONLY)
get_target_property(core_sources core SOURCES)
# Native-only complete NSO loader is maintained in encore-active. The
# existing build-tree path is preserved for its runtime and host consumers.
if(PS5_NATIVE)
    set(EDEN_MAINTAINED_NATIVE_NSO
        "${PORT_ROOT}/vendor/encore-active/eden/src/core/loader/nso.cpp")
    if(NOT EXISTS "${EDEN_MAINTAINED_NATIVE_NSO}")
        message(FATAL_ERROR "Missing maintained native NSO loader")
    endif()
    configure_file("${EDEN_MAINTAINED_NATIVE_NSO}" "${PORT_BUILD_DIR}/nso.cpp" COPYONLY)
    list(REMOVE_ITEM core_sources loader/nso.cpp)
    list(APPEND core_sources "${PORT_BUILD_DIR}/nso.cpp")
endif()
list(REMOVE_ITEM core_sources core.cpp)
list(APPEND core_sources "${PORT_BUILD_DIR}/core.cpp")
set_property(TARGET core PROPERTY SOURCES "${core_sources}")

# RomFS builder parents are non-owning: the tracked source retains both
# original shared_ptr-to-pointer replacements without CMake rewriting.
set(EDEN_MAINTAINED_ROMFS_BUILDER
    "${PORT_ROOT}/vendor/encore-active/eden/src/core/file_sys/fsmitm_romfsbuild.cpp")
if(NOT EXISTS "${EDEN_MAINTAINED_ROMFS_BUILDER}")
    message(FATAL_ERROR "Missing maintained RomFS builder source")
endif()
get_target_property(core_sources core SOURCES)
list(REMOVE_ITEM core_sources file_sys/fsmitm_romfsbuild.cpp)
list(APPEND core_sources "${EDEN_MAINTAINED_ROMFS_BUILDER}")
set_property(TARGET core PROPERTY SOURCES "${core_sources}")

# Pinned source fixes below are direct Encore file selections only.
# Mods (headless/mods.h). The pinned patch code cannot apply an .ips patch (it looks for the
# patch's magic in the game's code, and its end marker test never passes) and writes zeros for
# the text of a .pchtxt string patch, whose record also had a fixed size that a long line
# overran. Eden fixed these after this pin; the same fixes are made here. Its .pchtxt reader also
# takes every line as a record or a flag: the credits at the end of a real patch file then wrote
# over the start of the game's code. Only records and known flags are read here
# (headless/mods_check.cpp checks all of it).
# This IPS/pchtxt parser is a complete, audited Encore source; CMake only
# selects it and must never mutate its functions during configuration.
set(EDEN_MAINTAINED_IPS_LAYER
    "${PORT_ROOT}/vendor/encore-active/eden/src/core/file_sys/ips_layer.cpp")
if(NOT EXISTS "${EDEN_MAINTAINED_IPS_LAYER}")
    message(FATAL_ERROR "Missing maintained native IPS layer")
endif()
# The patch manager: a missing mod root must never enter its sorting and dereference loops, and an
# .ips patch is named after the build ID in either case.
# Native patch manager: select a complete Encore-maintained source, never mutate upstream C++ here.
set(EDEN_MAINTAINED_PATCH_MANAGER
    "${PORT_ROOT}/vendor/encore-active/eden/src/core/file_sys/patch_manager.cpp")
if(NOT EXISTS "${EDEN_MAINTAINED_PATCH_MANAGER}")
    message(FATAL_ERROR "Missing maintained native patch manager")
endif()
get_target_property(core_sources core SOURCES)
list(REMOVE_ITEM core_sources file_sys/ips_layer.cpp file_sys/patch_manager.cpp)
list(APPEND core_sources "${EDEN_MAINTAINED_IPS_LAYER}" "${EDEN_MAINTAINED_PATCH_MANAGER}")
set_property(TARGET core PROPERTY SOURCES "${core_sources}")

# Native NS2 GPU worker and maintained NVMap implementation must compile against
# the SAME handle lifetime ABI. The pinned include cache lacks native_retired
# and FreeHandleIfUnpinned; install the reviewed vendor header before other
# Eden include roots rather than modifying the immutable upstream SDK cache.
if(PS5_NATIVE)
    set(EDEN_NATIVE_NVMAP_HEADER
        "${PORT_ROOT}/vendor/encore-active/eden/src/core/hle/service/nvdrv/core/nvmap.h")
    if(NOT EXISTS "${EDEN_NATIVE_NVMAP_HEADER}")
        message(FATAL_ERROR "NS2 native NVMap lifetime header missing")
    endif()
    set(EDEN_NATIVE_NVMAP_INCLUDE "${PORT_BUILD_DIR}/ns2-nvmap/include")
    configure_file("${EDEN_NATIVE_NVMAP_HEADER}"
        "${EDEN_NATIVE_NVMAP_INCLUDE}/core/hle/service/nvdrv/core/nvmap.h" COPYONLY)
    target_include_directories(core BEFORE PUBLIC "${EDEN_NATIVE_NVMAP_INCLUDE}")
    message(STATUS "NS2: selected NVMap lifetime header matches maintained native implementation")
endif()

# R23 #80 — vendor workaround IR and VkPipelineCache need the SAME
# HasBrokenPattern ABI. Compile the maintained shader TU exactly once and
# stage the public IR declaration before video_core/shader_recompiler.
if(PS5_NATIVE)
    set(EDEN_R23_FRAG_IR
        "${PORT_ROOT}/vendor/encore-active/eden/src/shader_recompiler/ir_opt")
    set(EDEN_R23_FRAG_VK
        "${PORT_ROOT}/vendor/encore-active/eden/src/video_core/renderer_vulkan/vk_pipeline_cache_cost.cpp")
    if(NOT EXISTS "${EDEN_R23_FRAG_IR}/passes.h"
       OR NOT EXISTS "${EDEN_R23_FRAG_IR}/vendor_workaround_pass.cpp"
       OR NOT EXISTS "${EDEN_R23_FRAG_VK}")
        message(FATAL_ERROR "R23 #80 missing matched IR predicate and Vulkan caller")
    endif()
    set(EDEN_R23_FRAG_HEADERS "${PORT_BUILD_DIR}/r23-fragpattern/include")
    configure_file("${EDEN_R23_FRAG_IR}/passes.h"
        "${EDEN_R23_FRAG_HEADERS}/shader_recompiler/ir_opt/passes.h" COPYONLY)
    get_target_property(eden_r23_frag_units shader_recompiler SOURCES)
    list(FIND eden_r23_frag_units "ir_opt/vendor_workaround_pass.cpp" eden_r23_frag_old)
    if(eden_r23_frag_old LESS 0)
        message(FATAL_ERROR "R23 #80 original shader workaround owner changed")
    endif()
    list(REMOVE_ITEM eden_r23_frag_units "ir_opt/vendor_workaround_pass.cpp")
    list(APPEND eden_r23_frag_units "${EDEN_R23_FRAG_IR}/vendor_workaround_pass.cpp")
    set_property(TARGET shader_recompiler PROPERTY SOURCES "${eden_r23_frag_units}")
    target_include_directories(shader_recompiler BEFORE PUBLIC "${EDEN_R23_FRAG_HEADERS}")
    target_include_directories(video_core BEFORE PRIVATE "${EDEN_R23_FRAG_HEADERS}")
    message(STATUS "R23 #80: one shader IR predicate and matched native Vulkan caller")
endif()


# R23 #35: one native shader texture-pass TU with matched host texture
# metadata, while the maintained Vulkan source fork is materialized by
# headless/vulkan.cmake from this same branch's vendor commit.
if(PS5_NATIVE)
    set(EDEN_R23_ATTRIBUTE_SOURCE
        "${PORT_ROOT}/vendor/encore-active/eden/src/shader_recompiler")
    set(EDEN_R23_ATTRIBUTE_HEADERS
        "${PORT_BUILD_DIR}/r23-attribute-handle/include")
    foreach(eden_r23_attr_header IN ITEMS
            "host_translate_info.h" "shader_info.h")
        if(NOT EXISTS "${EDEN_R23_ATTRIBUTE_SOURCE}/${eden_r23_attr_header}")
            message(FATAL_ERROR "R23 #35 maintained shader header missing: ${eden_r23_attr_header}")
        endif()
        configure_file("${EDEN_R23_ATTRIBUTE_SOURCE}/${eden_r23_attr_header}"
            "${EDEN_R23_ATTRIBUTE_HEADERS}/shader_recompiler/${eden_r23_attr_header}" COPYONLY)
    endforeach()
    set(EDEN_R23_ATTRIBUTE_TEXTURE_PASS
        "${EDEN_R23_ATTRIBUTE_SOURCE}/ir_opt/texture_pass.cpp")
    if(NOT EXISTS "${EDEN_R23_ATTRIBUTE_TEXTURE_PASS}")
        message(FATAL_ERROR "R23 #35 maintained shader texture pass missing")
    endif()
    get_target_property(eden_r23_attr_units shader_recompiler SOURCES)
    list(FIND eden_r23_attr_units "ir_opt/texture_pass.cpp" eden_r23_attr_original)
    if(eden_r23_attr_original LESS 0)
        message(FATAL_ERROR "R23 #35 source owner changed; refuse duplicate texture pass")
    endif()
    list(REMOVE_ITEM eden_r23_attr_units "ir_opt/texture_pass.cpp")
    list(APPEND eden_r23_attr_units "${EDEN_R23_ATTRIBUTE_TEXTURE_PASS}")
    set_property(TARGET shader_recompiler PROPERTY SOURCES "${eden_r23_attr_units}")
    target_include_directories(shader_recompiler BEFORE PUBLIC "${EDEN_R23_ATTRIBUTE_HEADERS}")
    target_include_directories(video_core BEFORE PRIVATE "${EDEN_R23_ATTRIBUTE_HEADERS}")
    foreach(eden_r23_vulkan_file IN ITEMS
            "vk_graphics_pipeline_cost.cpp" "vk_pipeline_cache_cost.cpp"
            "vulkan_rasterizer.cpp"
            "vk_graphics_pipeline.h"
            "vk_rasterizer.h")
        if(NOT EXISTS
           "${PORT_ROOT}/vendor/encore-active/eden/src/video_core/renderer_vulkan/${eden_r23_vulkan_file}")
            message(FATAL_ERROR "R23 #35 missing maintained Vulkan owner: ${eden_r23_vulkan_file}")
        endif()
    endforeach()
    message(STATUS "R23 #35: selected one bindless attribute texture-pass TU and five Vulkan owners")
endif()


# R23 #126: shared RFC4122 UUIDv5 16-byte signature must compile in
# both common and the ACTUAL PS5-selected ns2-runtime/AM service source.
# The earlier Eden-core AM unit is shadowed by EDEN_SHARED_NS2_AM; do not
# report a changed but unselected source as a console fix.
if(PS5_NATIVE)
    set(EDEN_R23_UUID_ROOT
        "${PORT_ROOT}/vendor/encore-active/eden")
    set(EDEN_R23_UUID_INCLUDE "${PORT_BUILD_DIR}/r23-uuid16/include")
    foreach(p IN ITEMS
            "${EDEN_R23_UUID_ROOT}/src/common/uuid.cpp"
            "${EDEN_R23_UUID_ROOT}/include/common/uuid.h"
            "${PORT_ROOT}/vendor/encore-active/eden/src/core/hle/service/am/service/application_functions.cpp")
        if(NOT EXISTS "${p}")
            message(FATAL_ERROR "R23 #126 native UUID16 source/selected AM owner missing: ${p}")
        endif()
    endforeach()
    configure_file("${EDEN_R23_UUID_ROOT}/include/common/uuid.h"
        "${EDEN_R23_UUID_INCLUDE}/common/uuid.h" COPYONLY)
    get_target_property(eden_r23_uuid_sources common SOURCES)
    list(FIND eden_r23_uuid_sources "uuid.cpp" eden_r23_uuid_orig)
    if(eden_r23_uuid_orig LESS 0)
        message(FATAL_ERROR "R23 #126 original UUID.cpp source owner changed")
    endif()
    list(REMOVE_ITEM eden_r23_uuid_sources "uuid.cpp")
    list(APPEND eden_r23_uuid_sources "${EDEN_R23_UUID_ROOT}/src/common/uuid.cpp")
    set_property(TARGET common PROPERTY SOURCES "${eden_r23_uuid_sources}")
    target_include_directories(common BEFORE PUBLIC "${EDEN_R23_UUID_INCLUDE}")
    target_include_directories(core BEFORE PUBLIC "${EDEN_R23_UUID_INCLUDE}")
    message(STATUS "R23 #126 UUID 16-byte ABI and PS5-selected AM source staged")
endif()


# NS1 R23 #64: visible HWC composition must preserve waited buffer
# retirement. Select exactly one full maintained native HWC source owner.
if(PS5_NATIVE)
    set(EDEN_R23_HWC_SOURCE
        "${PORT_ROOT}/vendor/encore-active/eden/src/core/hle/service/nvnflinger/hardware_composer.cpp")
    if(NOT EXISTS "${EDEN_R23_HWC_SOURCE}")
        message(FATAL_ERROR "R23 #64 native HWC visibility source missing")
    endif()
    get_target_property(eden_r23_hwc_units core SOURCES)
    list(FIND eden_r23_hwc_units
         "hle/service/nvnflinger/hardware_composer.cpp" eden_r23_hwc_old)
    if(eden_r23_hwc_old LESS 0)
        message(FATAL_ERROR "R23 #64 expected HWC source owner was replaced")
    endif()
    list(REMOVE_ITEM eden_r23_hwc_units "hle/service/nvnflinger/hardware_composer.cpp")
    list(APPEND eden_r23_hwc_units "${EDEN_R23_HWC_SOURCE}")
    set_property(TARGET core PROPERTY SOURCES "${eden_r23_hwc_units}")
endif()



# NS1 #19 guest HID ABI: matched atomic orientation and reload mutex must be
# compiled for ALL consumers of HIDCore, not just NPad. The currently
# selected maintained rumble and NPad TUs are preserved intact.
if(PS5_NATIVE)
    set(EDEN_R23_HIDCORE_ROOT
        "${PORT_ROOT}/vendor/encore-active/eden")
    set(EDEN_R23_HIDCORE_CPP
        "${EDEN_R23_HIDCORE_ROOT}/src/hid_core/hid_core.cpp")
    set(EDEN_R23_HIDCORE_HEADER
        "${EDEN_R23_HIDCORE_ROOT}/include/hid_core/hid_core.h")
    if(NOT EXISTS "${EDEN_R23_HIDCORE_CPP}" OR NOT EXISTS "${EDEN_R23_HIDCORE_HEADER}")
        message(FATAL_ERROR "R23 #19 native HIDCore ABI pair is missing")
    endif()
    set(EDEN_R23_HIDCORE_INCLUDE "${PORT_BUILD_DIR}/r23-hidcore/include")
    configure_file("${EDEN_R23_HIDCORE_HEADER}"
        "${EDEN_R23_HIDCORE_INCLUDE}/hid_core/hid_core.h" COPYONLY)
    get_target_property(eden_r23_hidcore_units hid_core SOURCES)
    list(FIND eden_r23_hidcore_units "hid_core.cpp" eden_r23_hidcore_old)
    if(eden_r23_hidcore_old EQUAL -1)
        message(FATAL_ERROR "R23 #19 native HIDCore original source owner changed")
    endif()
    list(REMOVE_ITEM eden_r23_hidcore_units "hid_core.cpp")
    list(APPEND eden_r23_hidcore_units "${EDEN_R23_HIDCORE_CPP}")
    set_property(TARGET hid_core PROPERTY SOURCES "${eden_r23_hidcore_units}")
    foreach(eden_r23_hid_consumer IN ITEMS hid_core core video_core input_common eden-headless)
        if(TARGET ${eden_r23_hid_consumer})
            target_include_directories(${eden_r23_hid_consumer}
                BEFORE PRIVATE "${EDEN_R23_HIDCORE_INCLUDE}")
        endif()
    endforeach()
    message(STATUS "R23 #19: one native HIDCore ABI and retained maintained NPad owner")
endif()


# R23 #97: match applet overlay compositor to the selected native SGSR bypass.
if(PS5_NATIVE)
    set(EDEN_R23_APPLET_WINDOW_SOURCE
        "${PORT_ROOT}/vendor/encore-active/eden/src/core/hle/service/am/window_system.cpp")
    if(NOT EXISTS "${EDEN_R23_APPLET_WINDOW_SOURCE}")
        message(FATAL_ERROR "R23 #97 matched applet WindowSystem source missing")
    endif()
    get_target_property(eden_r23_applet_window_units core SOURCES)
    list(FIND eden_r23_applet_window_units
         "hle/service/am/window_system.cpp" eden_r23_applet_old)
    if(eden_r23_applet_old EQUAL -1)
        message(FATAL_ERROR "R23 #97 selected native applet window owner changed")
    endif()
    list(REMOVE_ITEM eden_r23_applet_window_units
         "hle/service/am/window_system.cpp")
    list(APPEND eden_r23_applet_window_units "${EDEN_R23_APPLET_WINDOW_SOURCE}")
    set_property(TARGET core PROPERTY SOURCES "${eden_r23_applet_window_units}")
    message(STATUS "R23 #97: one applet z-order TU and selected SGSR bypass")
endif()


# R23 #54: a per-instance paced IStorage + matching service dispatcher
# replaces the old 600us generic IPC sleep; never replace the native
# process-refcounted NVDEC registry with an upstream global bool.
if(PS5_NATIVE)
    set(EDEN_R23_STORAGE_ROOT
        "${PORT_ROOT}/vendor/encore-active/eden")
    set(EDEN_R23_STORAGE_HEADERS "${PORT_BUILD_DIR}/r23-storage/include")
    foreach(eden_r23_storage_header IN ITEMS
            "core/hle/service/service.h"
            "core/hle/service/filesystem/fsp/fs_i_storage.h")
        if(NOT EXISTS "${EDEN_R23_STORAGE_ROOT}/include/${eden_r23_storage_header}")
            message(FATAL_ERROR "R23 #54 missing matched native storage header")
        endif()
        configure_file("${EDEN_R23_STORAGE_ROOT}/include/${eden_r23_storage_header}"
            "${EDEN_R23_STORAGE_HEADERS}/${eden_r23_storage_header}" COPYONLY)
    endforeach()
    get_target_property(eden_r23_storage_units core SOURCES)
    foreach(eden_r23_storage_source IN ITEMS
            "hle/service/service.cpp"
            "hle/service/filesystem/fsp/fs_i_storage.cpp")
        list(FIND eden_r23_storage_units
            "${eden_r23_storage_source}" eden_r23_storage_old)
        if(eden_r23_storage_old EQUAL -1)
            message(FATAL_ERROR "R23 #54 native core source owner changed: ${eden_r23_storage_source}")
        endif()
        if(NOT EXISTS "${EDEN_R23_STORAGE_ROOT}/src/core/${eden_r23_storage_source}")
            message(FATAL_ERROR "R23 #54 missing reviewed storage source: ${eden_r23_storage_source}")
        endif()
        list(REMOVE_ITEM eden_r23_storage_units "${eden_r23_storage_source}")
        list(APPEND eden_r23_storage_units
            "${EDEN_R23_STORAGE_ROOT}/src/core/${eden_r23_storage_source}")
    endforeach()
    set_property(TARGET core PROPERTY SOURCES "${eden_r23_storage_units}")
    target_include_directories(core BEFORE PUBLIC "${EDEN_R23_STORAGE_HEADERS}")
    message(STATUS "R23 #54: one paced storage source and one normal service dispatcher")
endif()

# R23 #95 - the native maintained EmulatedController C++ source above
# removes the stale 48-state controller_connected member. Its original header
# must be replaced in exactly the same native source build graph.
if(PS5_NATIVE)
    set(EDEN_R23_HID_HEADER
        "${PORT_ROOT}/vendor/encore-active/eden/include/hid_core/frontend/emulated_controller.h")
    if(NOT EXISTS "${EDEN_R23_HID_HEADER}")
        message(FATAL_ERROR "R23 #95 missing matched HID controller header")
    endif()
    set(EDEN_R23_HID_ROOT "${PORT_BUILD_DIR}/r23-hid/include")
    configure_file("${EDEN_R23_HID_HEADER}"
        "${EDEN_R23_HID_ROOT}/hid_core/frontend/emulated_controller.h" COPYONLY)
    target_include_directories(hid_core BEFORE PUBLIC "${EDEN_R23_HID_ROOT}")
    message(STATUS "R23 #95: selected controller implementation/header in one HID native graph")
endif()


# R23 #33 — ConstantPool C++ and header must agree on mapped slot type.
# Keep the code cache W^X writableAddress semantics from maintained PS5.
if(PS5_NATIVE)
    set(EDEN_R23_POOL_ROOT
        "${PORT_ROOT}/vendor/encore-active/eden")
    set(EDEN_R23_POOL_UNIT
        "${EDEN_R23_POOL_ROOT}/src/dynarmic/src/dynarmic/backend/x64/constant_pool.cpp")
    set(EDEN_R23_POOL_HEADER
        "${EDEN_R23_POOL_ROOT}/src/dynarmic/src/dynarmic/backend/x64/constant_pool.h")
    if(NOT EXISTS "${EDEN_R23_POOL_UNIT}" OR NOT EXISTS "${EDEN_R23_POOL_HEADER}")
        message(FATAL_ERROR "Missing coherent R23 #33 native W^X constant pool pair")
    endif()
    configure_file("${EDEN_R23_POOL_HEADER}"
        "${PORT_BUILD_DIR}/include/dynarmic/backend/x64/constant_pool.h" COPYONLY)
    get_target_property(eden_r23_pool_units dynarmic SOURCES)
    # Dynarmic's MULTIARCH_BUILD can wrap a source as an absolute
    # arch_gen/<original-path> rather than the relative CMake input.
    # Match the preserved original path suffix and reject duplicates.
    set(eden_r23_pool_owners "")
    foreach(eden_r23_source IN LISTS eden_r23_pool_units)
        if(eden_r23_source MATCHES "(^|/)backend/x64/constant_pool\\.cpp$")
            list(APPEND eden_r23_pool_owners "${eden_r23_source}")
        endif()
    endforeach()
    list(LENGTH eden_r23_pool_owners eden_r23_pool_count)
    if(NOT eden_r23_pool_count EQUAL 1)
        message(FATAL_ERROR "R23 #33 native ConstantPool source owner count: ${eden_r23_pool_count}")
    endif()
    list(REMOVE_ITEM eden_r23_pool_units ${eden_r23_pool_owners})
    list(APPEND eden_r23_pool_units "${EDEN_R23_POOL_UNIT}")
    set_property(TARGET dynarmic PROPERTY SOURCES "${eden_r23_pool_units}")
    target_include_directories(dynarmic BEFORE PUBLIC "${PORT_BUILD_DIR}/include")
    message(STATUS "R23 #33: one maintained indexed W^X ConstantPool C++ and header")
endif()


# R23 #114: WallClock nanoseconds-to-host ticks must use the matching
# maintained header: the old Q0.64 factor overflows at >1 GHz. Compile
# exactly one replacement common/cpu_features.cpp and stage its header.
if(PS5_NATIVE)
    set(EDEN_R23_CLOCK
        "${PORT_ROOT}/vendor/encore-active/eden/src/common/cpu_features.cpp")
    set(EDEN_R23_CLOCK_HEADER
        "${PORT_ROOT}/vendor/encore-active/eden/include/common/cpu_features.h")
    set(EDEN_R23_CLOCK_INCLUDE "${PORT_BUILD_DIR}/r23-clock/include")
    if(NOT EXISTS "${EDEN_R23_CLOCK}" OR NOT EXISTS "${EDEN_R23_CLOCK_HEADER}")
        message(FATAL_ERROR "R23 #114 maintained WallClock pair unavailable")
    endif()
    configure_file("${EDEN_R23_CLOCK_HEADER}"
        "${EDEN_R23_CLOCK_INCLUDE}/common/cpu_features.h" COPYONLY)
    get_target_property(eden_r23_clock_tus common SOURCES)
    list(FIND eden_r23_clock_tus "cpu_features.cpp" eden_r23_clock_original)
    if(eden_r23_clock_original LESS 0)
        message(FATAL_ERROR "R23 #114 pinned common/cpu_features.cpp owner drift")
    endif()
    list(REMOVE_ITEM eden_r23_clock_tus "cpu_features.cpp")
    list(APPEND eden_r23_clock_tus "${EDEN_R23_CLOCK}")
    set_property(TARGET common PROPERTY SOURCES "${eden_r23_clock_tus}")
    target_include_directories(common BEFORE PUBLIC "${EDEN_R23_CLOCK_INCLUDE}")
    message(STATUS "R23 #114: source/headers match 2–4 GHz WallClock conversion")
endif()


# R23 #49: the Vulkan buffer cache's descriptor-buffer and legacy
# paths are inline in its public header. The correct vendor header must
# precede the pinned original for all three consumers, without another TU.
if(PS5_NATIVE)
    set(EDEN_R23_TEXEL_HEADER
        "${PORT_ROOT}/vendor/encore-active/eden/src/video_core/renderer_vulkan/vk_buffer_cache.h")
    set(EDEN_R23_TEXEL_INCLUDE "${PORT_BUILD_DIR}/r23-texel/include")
    if(NOT EXISTS "${EDEN_R23_TEXEL_HEADER}")
        message(FATAL_ERROR "R23 #49 maintained Vulkan texel buffer header missing")
    endif()
    configure_file("${EDEN_R23_TEXEL_HEADER}"
        "${EDEN_R23_TEXEL_INCLUDE}/video_core/renderer_vulkan/vk_buffer_cache.h" COPYONLY)
    foreach(eden_r23_texel_target IN ITEMS video_core core)
        target_include_directories(${eden_r23_texel_target} BEFORE PRIVATE
            "${EDEN_R23_TEXEL_INCLUDE}")
    endforeach()
    message(STATUS "R23 #49: one reviewed Vulkan texel buffer header for native consumers")
endif()


# R23 #119 HOS23: two HLE backport TUs and two new guest IPC
# headers must have the same versioned owner; no extra service target.
if(PS5_NATIVE)
    set(EDEN_R23_STPL_BACKPORT
        "${PORT_ROOT}/vendor/encore-active/eden/src/core/hle/service")
    set(EDEN_R23_STPL_HEADER
        "${PORT_ROOT}/vendor/encore-active/eden/include/core/hle/service")
    set(EDEN_R23_STPL_INCLUDE "${PORT_BUILD_DIR}/r23-stpl/include")
    foreach(eden_r23_stpl_name IN ITEMS
            "ngc/ngc.cpp" "filesystem/fsp/fsp_srv.cpp")
        if(NOT EXISTS "${EDEN_R23_STPL_BACKPORT}/${eden_r23_stpl_name}")
            message(FATAL_ERROR "R23 #119 missing maintained HOS23 service ${eden_r23_stpl_name}")
        endif()
    endforeach()
    foreach(eden_r23_stpl_header IN ITEMS
            "acc/profile_manager.h" "ipc_helpers.h")
        if(NOT EXISTS "${EDEN_R23_STPL_HEADER}/${eden_r23_stpl_header}")
            message(FATAL_ERROR "R23 #119 missing service header ${eden_r23_stpl_header}")
        endif()
        configure_file("${EDEN_R23_STPL_HEADER}/${eden_r23_stpl_header}"
            "${EDEN_R23_STPL_INCLUDE}/core/hle/service/${eden_r23_stpl_header}" COPYONLY)
    endforeach()
    get_target_property(eden_r23_stpl_units core SOURCES)
    foreach(eden_r23_stpl_source IN ITEMS
            "ngc/ngc.cpp" "filesystem/fsp/fsp_srv.cpp")
        list(FIND eden_r23_stpl_units
             "hle/service/${eden_r23_stpl_source}" eden_r23_stpl_old)
        if(eden_r23_stpl_old LESS 0)
            message(FATAL_ERROR "R23 #119 original stpl source owner drift")
        endif()
        list(REMOVE_ITEM eden_r23_stpl_units
             "hle/service/${eden_r23_stpl_source}")
        list(APPEND eden_r23_stpl_units
             "${EDEN_R23_STPL_BACKPORT}/${eden_r23_stpl_source}")
    endforeach()
    set_property(TARGET core PROPERTY SOURCES "${eden_r23_stpl_units}")
    target_include_directories(core BEFORE PUBLIC "${EDEN_R23_STPL_INCLUDE}")
    message(STATUS "R23 #119: two supported HOS23 service TUs and coherent IPC headers")
endif()


# R23 #1: the 23.5.0 NS qlaunch event/IPC dispatch needs the exact
# prepared current backport and matching header. Never add a second NS TU.
if(PS5_NATIVE)
    set(EDEN_R23_FW235_NS_SOURCE
        "${PORT_ROOT}/vendor/encore-active/eden/src/core/hle/service/ns")
    set(EDEN_R23_FW235_NS_INCLUDE "${PORT_BUILD_DIR}/r23-fw235-ns/include")
    if(NOT EXISTS "${EDEN_R23_FW235_NS_SOURCE}/application_manager_interface.cpp"
       OR NOT EXISTS "${EDEN_R23_FW235_NS_SOURCE}/application_manager_interface.h")
        message(FATAL_ERROR "R23 #1 maintained FW23.5 NS source/header mismatch")
    endif()
    configure_file("${EDEN_R23_FW235_NS_SOURCE}/application_manager_interface.h"
        "${EDEN_R23_FW235_NS_INCLUDE}/core/hle/service/ns/application_manager_interface.h" COPYONLY)
    get_target_property(eden_r23_fw235_ns_units core SOURCES)
    list(FIND eden_r23_fw235_ns_units
         "hle/service/ns/application_manager_interface.cpp" eden_r23_fw235_ns_old)
    if(eden_r23_fw235_ns_old LESS 0)
        message(FATAL_ERROR "R23 #1 original NS application manager owner changed")
    endif()
    list(REMOVE_ITEM eden_r23_fw235_ns_units "hle/service/ns/application_manager_interface.cpp")
    list(APPEND eden_r23_fw235_ns_units
         "${EDEN_R23_FW235_NS_SOURCE}/application_manager_interface.cpp")
    set_property(TARGET core PROPERTY SOURCES "${eden_r23_fw235_ns_units}")
    target_include_directories(core BEFORE PRIVATE "${EDEN_R23_FW235_NS_INCLUDE}")
    message(STATUS "R23 #1: one native qlaunch NS interface + matched 23.5 header")
endif()


# R23 #120: SSL IPC API and OpenSSL implementation are inseparable.
# One native source owner per original TU and one matching shared header.
if(PS5_NATIVE)
    set(EDEN_R23_SSL_ROOT
        "${PORT_ROOT}/vendor/encore-active/eden/src/core/hle/service/ssl")
    set(EDEN_R23_SSL_OVERLAY "${PORT_BUILD_DIR}/r23-ssl/include")
    foreach(eden_r23_ssl_file IN ITEMS ssl.cpp ssl_backend.h ssl_backend_openssl.cpp)
        if(NOT EXISTS "${EDEN_R23_SSL_ROOT}/${eden_r23_ssl_file}")
            message(FATAL_ERROR "R23 #120 missing native SSL ${eden_r23_ssl_file}")
        endif()
    endforeach()
    configure_file("${EDEN_R23_SSL_ROOT}/ssl_backend.h"
        "${EDEN_R23_SSL_OVERLAY}/core/hle/service/ssl/ssl_backend.h" COPYONLY)
    get_target_property(eden_r23_ssl_units core SOURCES)
    foreach(eden_r23_ssl_unit IN ITEMS ssl.cpp ssl_backend_openssl.cpp)
        list(FIND eden_r23_ssl_units
            "hle/service/ssl/${eden_r23_ssl_unit}" eden_r23_ssl_pinned)
        if(eden_r23_ssl_pinned LESS 0)
            message(FATAL_ERROR "R23 #120 SSL source graph changed: ${eden_r23_ssl_unit}")
        endif()
        list(REMOVE_ITEM eden_r23_ssl_units "hle/service/ssl/${eden_r23_ssl_unit}")
        list(APPEND eden_r23_ssl_units "${EDEN_R23_SSL_ROOT}/${eden_r23_ssl_unit}")
    endforeach()
    set_property(TARGET core PROPERTY SOURCES "${eden_r23_ssl_units}")
    target_include_directories(core BEFORE PRIVATE "${EDEN_R23_SSL_OVERLAY}")
    message(STATUS "R23 #120: exactly two SSL translation units and matched backend header")
endif()


# R23 #48 VP9: this source pair must be selected together. The header
# extends the native Vp9PictureInfo ABI and the .cpp consumes those fields.
if(PS5_NATIVE)
    set(EDEN_R23_VP9_ROOT
        "${PORT_ROOT}/vendor/encore-active/eden/src/video_core/host1x")
    set(EDEN_R23_VP9_INCLUDE "${PORT_BUILD_DIR}/r23-vp9/include")
    if(NOT EXISTS "${EDEN_R23_VP9_ROOT}/codec_types.h"
       OR NOT EXISTS "${EDEN_R23_VP9_ROOT}/codecs/vp9.cpp")
        message(FATAL_ERROR "R23 #48 reviewed VP9 source/header pair is incomplete")
    endif()
    configure_file("${EDEN_R23_VP9_ROOT}/codec_types.h"
        "${EDEN_R23_VP9_INCLUDE}/video_core/host1x/codec_types.h" COPYONLY)
    get_target_property(eden_r23_vp9_units video_core SOURCES)
    list(FIND eden_r23_vp9_units "host1x/codecs/vp9.cpp" eden_r23_vp9_old)
    if(eden_r23_vp9_old LESS 0)
        message(FATAL_ERROR "R23 #48 pinned VP9 decoder source owner changed")
    endif()
    list(REMOVE_ITEM eden_r23_vp9_units "host1x/codecs/vp9.cpp")
    list(APPEND eden_r23_vp9_units "${EDEN_R23_VP9_ROOT}/codecs/vp9.cpp")
    set_property(TARGET video_core PROPERTY SOURCES "${eden_r23_vp9_units}")
    target_include_directories(video_core BEFORE PUBLIC "${EDEN_R23_VP9_INCLUDE}")
    target_include_directories(core BEFORE PUBLIC "${EDEN_R23_VP9_INCLUDE}")
    message(STATUS "R23 #48: coherent VP9 frame metadata and single maintained decoder")
endif()


# NS1 R23 #113: one coherent FS parent-sharing header API for the three
# already selected maintained compiler units. Keep all current NCZ, IPS,
# mod-root-null, and save owner selections above: no duplicate TU compilation.
if(PS5_NATIVE)
    set(EDEN_R23_PARENT_FS_SOURCE
        "${PORT_ROOT}/vendor/encore-active/eden")
    set(EDEN_R23_PARENT_FS_INCLUDES
        "${PORT_BUILD_DIR}/r23-parent-fs/include")
    foreach(eden_r23_fs_name IN ITEMS
            "patch_manager"
            "registered_cache"
            "savedata_factory")
        set(eden_r23_fs_header
            "${EDEN_R23_PARENT_FS_SOURCE}/include/core/file_sys/${eden_r23_fs_name}.h")
        set(eden_r23_fs_cpp
            "${EDEN_R23_PARENT_FS_SOURCE}/src/core/file_sys/${eden_r23_fs_name}.cpp")
        if(NOT EXISTS "${eden_r23_fs_header}" OR NOT EXISTS "${eden_r23_fs_cpp}")
            message(FATAL_ERROR
                "R23 #113 full maintained FS owner missing: ${eden_r23_fs_name}")
        endif()
        configure_file("${eden_r23_fs_header}"
            "${EDEN_R23_PARENT_FS_INCLUDES}/core/file_sys/${eden_r23_fs_name}.h"
            COPYONLY)
        get_target_property(eden_r23_fs_units core SOURCES)
        list(FIND eden_r23_fs_units "${eden_r23_fs_cpp}" eden_r23_fs_existing)
        if(eden_r23_fs_existing LESS 0)
            message(FATAL_ERROR
                "R23 #113 native FS TU source owner drift: ${eden_r23_fs_name}")
        endif()
    endforeach()
    target_include_directories(core BEFORE PUBLIC "${EDEN_R23_PARENT_FS_INCLUDES}")
    message(STATUS "R23 #113: three native FS TUs selected once with matched maintained headers")
endif()


# R23 #11 A32 crypto: six opcodes need a coherent four-fragment graph.
# A32 translation includes .cpp fragments; asimd.h includes "./asimd.inc"
# relative to its own file. Shadow both ASIMD neighbors and the translator
# headers/fragments in a private native build include tree, not vendor originals.
if(PS5_NATIVE)
    set(EDEN_R23_A32_SOURCE
        "${PORT_ROOT}/vendor/encore-active/eden/src/dynarmic/src/dynarmic")
    set(EDEN_R23_A32_OVERLAY "${PORT_BUILD_DIR}/r23-a32-sha1")
    foreach(a32_path IN ITEMS
            "frontend/A32/decoder/asimd.inc"
            "frontend/A32/translate/impl/a32_translate_impl.h"
            "frontend/A32/translate/impl/asimd_three_regs.cpp"
            "frontend/A32/translate/impl/asimd_two_regs_misc.cpp")
        if(NOT EXISTS "${EDEN_R23_A32_SOURCE}/${a32_path}")
            message(FATAL_ERROR "R23 #11 missing maintained A32 crypto ${a32_path}")
        endif()
        configure_file("${EDEN_R23_A32_SOURCE}/${a32_path}"
             "${EDEN_R23_A32_OVERLAY}/dynarmic/${a32_path}" COPYONLY)
    endforeach()
    set(EDEN_R23_A32_DECODER_HEADER
        "${PORT_ROOT}/vendor/encore-active/eden/src/dynarmic/src/dynarmic/frontend/A32/decoder/asimd.h")
    if(NOT EXISTS "${EDEN_R23_A32_DECODER_HEADER}")
        message(FATAL_ERROR "R23 #11 pinned A32 decoder header moved")
    endif()
    configure_file("${EDEN_R23_A32_DECODER_HEADER}"
        "${EDEN_R23_A32_OVERLAY}/dynarmic/frontend/A32/decoder/asimd.h" COPYONLY)
    get_target_property(eden_r23_a32_units dynarmic SOURCES)
    list(FIND eden_r23_a32_units
         "frontend/A32/translate/a32_translate.cpp" eden_r23_a32_owner)
    if(eden_r23_a32_owner EQUAL -1)
        message(FATAL_ERROR "R23 #11 native A32 amalgamating TU changed")
    endif()
    target_include_directories(dynarmic BEFORE PRIVATE "${EDEN_R23_A32_OVERLAY}")
    message(STATUS "R23 #11: selected A32 decoder, visitor and SHA1 .cpp fragment quartet")
endif()


# R23 #11 — four complete maintained x64 emitter units. Explicitly
# replace original CMake source owners, never append duplicate symbols.
if(PS5_NATIVE)
    set(EDEN_R23_X64_EMIT_ROOT
        "${PORT_ROOT}/vendor/encore-active/eden/src/dynarmic/src/dynarmic/backend/x64")
    get_target_property(eden_r23_jit_units dynarmic SOURCES)
    foreach(eden_r23_jit_name IN ITEMS
            emit_x64_floating_point.cpp
            emit_x64_sm4.cpp
            emit_x64_vector.cpp
            emit_x64_vector_floating_point.cpp)
        if(NOT EXISTS "${EDEN_R23_X64_EMIT_ROOT}/${eden_r23_jit_name}")
            message(FATAL_ERROR "Missing maintained R23 x64 emitter ${eden_r23_jit_name}")
        endif()
        set(eden_r23_jit_owners "")
        foreach(eden_r23_source IN LISTS eden_r23_jit_units)
            if(eden_r23_source MATCHES "(^|/)backend/x64/${eden_r23_jit_name}$")
                list(APPEND eden_r23_jit_owners "${eden_r23_source}")
            endif()
        endforeach()
        list(LENGTH eden_r23_jit_owners eden_r23_jit_count)
        if(NOT eden_r23_jit_count EQUAL 1)
            message(FATAL_ERROR
                "R23 x64 emitter owner count ${eden_r23_jit_name}: ${eden_r23_jit_count}")
        endif()
        list(REMOVE_ITEM eden_r23_jit_units ${eden_r23_jit_owners})
        list(APPEND eden_r23_jit_units
             "${EDEN_R23_X64_EMIT_ROOT}/${eden_r23_jit_name}")
    endforeach()
    set_property(TARGET dynarmic PROPERTY SOURCES "${eden_r23_jit_units}")
    message(STATUS "R23 #11: exactly four reviewed maintained x64 emitter owners")
endif()


# R23 #46 — compile the bounded cheat parser from exactly one maintained
# full TU, never modify the immutable checked-out Eden source during CMake.
if(PS5_NATIVE)
    set(EDEN_R23_CHEATS
        "${PORT_ROOT}/vendor/encore-active/eden/src/core/memory/cheat_engine.cpp")
    if(NOT EXISTS "${EDEN_R23_CHEATS}")
        message(FATAL_ERROR "R23 #46 maintained cheat_engine.cpp source absent")
    endif()
    get_target_property(eden_r23_cheat_sources core SOURCES)
    list(FIND eden_r23_cheat_sources "memory/cheat_engine.cpp" eden_r23_old_cheats)
    if(eden_r23_old_cheats EQUAL -1)
        message(FATAL_ERROR "R23 #46 original cheat TU owner changed")
    endif()
    list(REMOVE_ITEM eden_r23_cheat_sources "memory/cheat_engine.cpp")
    list(APPEND eden_r23_cheat_sources "${EDEN_R23_CHEATS}")
    set_property(TARGET core PROPERTY SOURCES "${eden_r23_cheat_sources}")
    # The runtime cheat API adds a mutex/DTO to the actual CheatEngine class.
    # Compile the selected TU with its matching header, never the pristine ABI.
    set(EDEN_R23_CHEATS_HEADER
        "${PORT_ROOT}/vendor/encore-active/eden/include/core/memory/cheat_engine.h")
    if(NOT EXISTS "${EDEN_R23_CHEATS_HEADER}")
        message(FATAL_ERROR "R23 #46 selected synchronized cheat_engine.h missing")
    endif()
    set(EDEN_R23_CHEATS_INCLUDE "${PORT_BUILD_DIR}/r23-cheats/include")
    configure_file("${EDEN_R23_CHEATS_HEADER}"
                   "${EDEN_R23_CHEATS_INCLUDE}/core/memory/cheat_engine.h" COPYONLY)
    target_include_directories(core BEFORE PRIVATE "${EDEN_R23_CHEATS_INCLUDE}")
    message(STATUS "R23 #46 selected bounded cheat parser, runtime toggle and matching header")
endif()



# R23 #58: preserve conditional-Phi resolution while #35 selects the
# combined attribute/texture pass once. The native shared header is staged
# without a second replacement of ir_opt/texture_pass.cpp.
if(PS5_NATIVE)
    set(EDEN_R23_PHI_HEADER
        "${PORT_ROOT}/vendor/encore-active/eden/src/shader_recompiler/frontend/ir/breadth_first_search.h")
    if(NOT EXISTS "${EDEN_R23_PHI_HEADER}")
        message(FATAL_ERROR "R23 #58 native resolver header missing")
    endif()
    set(EDEN_R23_PHI_INCLUDE "${PORT_BUILD_DIR}/r23-shader-phi/include")
    configure_file("${EDEN_R23_PHI_HEADER}"
        "${EDEN_R23_PHI_INCLUDE}/shader_recompiler/frontend/ir/breadth_first_search.h" COPYONLY)
    target_include_directories(shader_recompiler BEFORE PUBLIC "${EDEN_R23_PHI_INCLUDE}")
    target_include_directories(video_core BEFORE PRIVATE "${EDEN_R23_PHI_INCLUDE}")
endif()

# FC27 P1 / Lichii #1320 / Eglantine #825: select the separately
# qualified block-local SSA storage owners. The immutable Eden source remains
# untouched; only the native PS5 shader target sees this reviewed pair.
if(PS5_NATIVE)
    set(EDEN_FC27_SSA_ROOT
        "${PORT_ROOT}/vendor/encore-active/eden/src/shader_recompiler")
    set(EDEN_FC27_SSA_HEADER
        "${EDEN_FC27_SSA_ROOT}/frontend/ir/basic_block.h")
    set(EDEN_FC27_SSA_SOURCE
        "${EDEN_FC27_SSA_ROOT}/ir_opt/ssa_rewrite_pass.cpp")
    if(NOT EXISTS "${EDEN_FC27_SSA_HEADER}" OR NOT EXISTS "${EDEN_FC27_SSA_SOURCE}")
        message(FATAL_ERROR "FC27 SSA maintained owners missing")
    endif()
    set(EDEN_FC27_SSA_INCLUDE "${PORT_BUILD_DIR}/fc27-ssa/include")
    configure_file("${EDEN_FC27_SSA_HEADER}"
        "${EDEN_FC27_SSA_INCLUDE}/shader_recompiler/frontend/ir/basic_block.h" COPYONLY)
    get_target_property(eden_fc27_ssa_sources shader_recompiler SOURCES)
    list(FIND eden_fc27_ssa_sources "ir_opt/ssa_rewrite_pass.cpp" eden_fc27_ssa_index)
    if(eden_fc27_ssa_index LESS 0)
        message(FATAL_ERROR "Pinned SSA rewrite owner changed")
    endif()
    list(REMOVE_ITEM eden_fc27_ssa_sources "ir_opt/ssa_rewrite_pass.cpp")
    list(APPEND eden_fc27_ssa_sources "${EDEN_FC27_SSA_SOURCE}")
    set_property(TARGET shader_recompiler PROPERTY SOURCES "${eden_fc27_ssa_sources}")
    target_include_directories(shader_recompiler BEFORE PUBLIC "${EDEN_FC27_SSA_INCLUDE}")
    target_include_directories(video_core BEFORE PRIVATE "${EDEN_FC27_SSA_INCLUDE}")
    message(STATUS "FC27 SSA: selected reviewed block-local definition storage")
endif()

# FC27 P1 / Lichii #1320 / Eglantine #825: select only the reviewed
# global-memory-to-SSBO pass that uses the already-selected R23 BFS header.
# Do not switch the whole shader tree and do not modify the immutable source.
if(PS5_NATIVE)
    set(EDEN_FC27_SSBO_SOURCE
        "${PORT_ROOT}/vendor/encore-active/eden/src/shader_recompiler/ir_opt/global_memory_to_storage_buffer_pass.cpp")
    if(NOT EXISTS "${EDEN_FC27_SSBO_SOURCE}")
        message(FATAL_ERROR "FC27 SSBO maintained owner missing")
    endif()
    get_target_property(eden_fc27_ssbo_sources shader_recompiler SOURCES)
    list(FIND eden_fc27_ssbo_sources "ir_opt/global_memory_to_storage_buffer_pass.cpp"
         eden_fc27_ssbo_index)
    if(eden_fc27_ssbo_index LESS 0)
        message(FATAL_ERROR "Pinned global-memory-to-SSBO owner changed")
    endif()
    list(REMOVE_ITEM eden_fc27_ssbo_sources "ir_opt/global_memory_to_storage_buffer_pass.cpp")
    list(APPEND eden_fc27_ssbo_sources "${EDEN_FC27_SSBO_SOURCE}")
    set_property(TARGET shader_recompiler PROPERTY SOURCES "${eden_fc27_ssbo_sources}")
    message(STATUS "FC27 SSBO: selected reviewed failed-search pruning pass")
endif()

# NS1 GPU-53 / Lichii #295: large SSBO accesses must not use a vector
# view when minStorageBufferOffsetAlignment is smaller than the access.
# Keep vendor/sources/eden immutable and select one reviewed maintained TU.
if(PS5_NATIVE)
    set(EDEN_NS1_SSBO_ALIGNMENT_SOURCE
        "${PORT_ROOT}/vendor/encore-active/eden/src/shader_recompiler/backend/spirv/emit_spirv_memory.cpp")
    if(NOT EXISTS "${EDEN_NS1_SSBO_ALIGNMENT_SOURCE}")
        message(FATAL_ERROR "NS1 SSBO alignment emitter missing")
    endif()
    get_target_property(eden_ns1_ssbo_emit_sources shader_recompiler SOURCES)
    list(FIND eden_ns1_ssbo_emit_sources
         "backend/spirv/emit_spirv_memory.cpp" eden_ns1_ssbo_emit_index)
    if(eden_ns1_ssbo_emit_index LESS 0)
        message(FATAL_ERROR "Pinned SPIR-V memory emitter owner changed")
    endif()
    list(REMOVE_ITEM eden_ns1_ssbo_emit_sources "backend/spirv/emit_spirv_memory.cpp")
    list(APPEND eden_ns1_ssbo_emit_sources "${EDEN_NS1_SSBO_ALIGNMENT_SOURCE}")
    set_property(TARGET shader_recompiler PROPERTY SOURCES "${eden_ns1_ssbo_emit_sources}")
    message(STATUS "NS1 GPU-53: selected aligned SSBO SPIR-V emitter")
endif()

# R23 #131 and #109 are ALREADY shipped by versioned Eden backports.
# Never override those real prepared sources with old headless copies:
# the latter also concealed the FW23 dynamic library-applet version cap.
if(PS5_NATIVE)
    # Read only relevant prepared-source lines; no new CMake source rewrite.
    file(STRINGS "${PROJECT_SOURCE_DIR}/src/core/frontend/applets/controller.cpp"
         eden_controller_prepared REGEX "keep_connected")
    string(FIND "${eden_controller_prepared}" "if (keep_connected[index]) continue"
           eden_controller_keep)
    if(eden_controller_keep LESS 0)
        message(FATAL_ERROR "R23 #131 selected prepared controller lacks retention fix")
    endif()
    file(STRINGS "${PROJECT_SOURCE_DIR}/src/core/hle/service/am/service/library_applet_creator.cpp"
         eden_am_creator_prepared REGEX "CreateProcess")
    string(FIND "${eden_am_creator_prepared}"
        "CreateProcess(system, program_id, 1, HLE::ApiVersion::HOS_VERSION_MAJOR)"
        eden_creator_fw23)
    if(eden_creator_fw23 LESS 0)
        message(FATAL_ERROR "R23 #109 selected AM creator lost dynamic FW23 version bound")
    endif()
endif()

# R23 #84 is the ONLY still-needed AM frontend candidate.
# #109 applet Exit lifecycle is already in the installed backport; this
# full-source candidate differs from shipping frontend only by None behavior.
if(PS5_NATIVE)
    get_target_property(eden_am_sources core SOURCES)
    list(FIND eden_am_sources "hle/service/am/frontend/applets.cpp" eden_am_index)
    if(eden_am_index LESS 0)
        message(FATAL_ERROR "R23 #84 frontend core owner moved")
    endif()
    if(NOT EXISTS "${EDEN_PORT_DIR}/r23_am_frontend_applets_ps5.cpp")
        message(FATAL_ERROR "R23 #84 frontend candidate missing")
    endif()
    list(REMOVE_ITEM eden_am_sources "hle/service/am/frontend/applets.cpp")
    list(APPEND eden_am_sources "${EDEN_PORT_DIR}/r23_am_frontend_applets_ps5.cpp")
    set_property(TARGET core PROPERTY SOURCES "${eden_am_sources}")
    message(STATUS "R23 #84: only None frontend candidate; FW23 creator and controller backports preserved")
endif()


# The rate of the vsync clock a game runs on (60 Hz, or what an FPS patch asks for: 120, 240) is
# published for the renderer: frames a display has no refresh for are not presented
# (headless/display_refresh.h).
# Encore's native VSync/compose correction is a complete maintained unit.
set(EDEN_MAINTAINED_VI_CONDUCTOR
    "${PORT_ROOT}/vendor/encore-active/eden/src/core/hle/service/vi/conductor.cpp")
if(NOT EXISTS "${EDEN_MAINTAINED_VI_CONDUCTOR}")
    message(FATAL_ERROR "Missing maintained VI conductor")
endif()
target_include_directories(core PRIVATE "${EDEN_PORT_DIR}")
get_target_property(core_sources core SOURCES)
list(REMOVE_ITEM core_sources hle/service/vi/conductor.cpp)
list(APPEND core_sources "${EDEN_MAINTAINED_VI_CONDUCTOR}")
set_property(TARGET core PROPERTY SOURCES "${core_sources}")

# Nvdrv sessions borrow process memory until their final handles are unmapped.
# Retain the process across that interval, including service shutdown ordering.
set(EDEN_MAINTAINED_NVDRV_CONTAINER
    "${PORT_ROOT}/vendor/encore-active/eden/src/core/hle/service/nvdrv/core/container.cpp")
if(NOT EXISTS "${EDEN_MAINTAINED_NVDRV_CONTAINER}")
    message(FATAL_ERROR "Missing maintained nvdrv session container")
endif()
get_target_property(core_sources core SOURCES)
list(REMOVE_ITEM core_sources hle/service/nvdrv/core/container.cpp)
list(APPEND core_sources "${EDEN_MAINTAINED_NVDRV_CONTAINER}")
set_property(TARGET core PROPERTY SOURCES "${core_sources}")
# A valid NVDRV FD and a live session are prerequisites for Map/Free/Pin.
# Select complete maintained owners, preserving the PS5 NVMap rollback.
set(EDEN_MAINTAINED_NVDRV_NVMAP_CORE
    "${PORT_ROOT}/vendor/encore-active/eden/src/core/hle/service/nvdrv/core/nvmap.cpp")
set(EDEN_MAINTAINED_NVDRV_NVMAP_DEVICE
    "${PORT_ROOT}/vendor/encore-active/eden/src/core/hle/service/nvdrv/devices/nvmap.cpp")
if(NOT EXISTS "${EDEN_MAINTAINED_NVDRV_NVMAP_CORE}" OR
   NOT EXISTS "${EDEN_MAINTAINED_NVDRV_NVMAP_DEVICE}")
    message(FATAL_ERROR "Missing maintained NVDRV NVMap session owners")
endif()
get_target_property(core_sources core SOURCES)
list(REMOVE_ITEM core_sources
    hle/service/nvdrv/core/nvmap.cpp
    hle/service/nvdrv/devices/nvmap.cpp)
list(APPEND core_sources
    "${EDEN_MAINTAINED_NVDRV_NVMAP_CORE}"
    "${EDEN_MAINTAINED_NVDRV_NVMAP_DEVICE}")
set_property(TARGET core PROPERTY SOURCES "${core_sources}")
# The shared NVDEC IOCTL must roll back earlier pins if a later handle fails.
set(EDEN_MAINTAINED_NVDRV_NVDEC
    "${PORT_ROOT}/vendor/encore-active/eden/src/core/hle/service/nvdrv/devices/nvhost_nvdec_common.cpp")
if(NOT EXISTS "${EDEN_MAINTAINED_NVDRV_NVDEC}")
    message(FATAL_ERROR "Missing maintained NVDEC pin-rollback owner")
endif()
get_target_property(core_sources core SOURCES)
list(FIND core_sources "hle/service/nvdrv/devices/nvhost_nvdec_common.cpp" eden_nvdec_index)
if(eden_nvdec_index EQUAL -1)
    message(FATAL_ERROR "Pinned NVDEC owner changed; re-audit source selection")
endif()
list(REMOVE_ITEM core_sources "hle/service/nvdrv/devices/nvhost_nvdec_common.cpp")
list(APPEND core_sources "${EDEN_MAINTAINED_NVDRV_NVDEC}")
set_property(TARGET core PROPERTY SOURCES "${core_sources}")
# Finalize alone leaves both event references and its owner process open.
# Use the same paired close as the other HID event owners.
# Maintained full-source HID event lifetime correction; immutable upstream preserved.
set(EDEN_HID_RESOURCE "${PORT_ROOT}/vendor/encore-active/eden/src/hid_core/resource_manager.cpp")
if(NOT EXISTS "${EDEN_HID_RESOURCE}")
    message(FATAL_ERROR "Missing maintained HID resource manager")
endif()
get_target_property(hid_sources hid_core SOURCES)
list(FIND hid_sources resource_manager.cpp hid_resource_original)
if(hid_resource_original EQUAL -1)
    message(FATAL_ERROR "Pinned HID resource source moved; requalify")
endif()
list(REMOVE_ITEM hid_sources resource_manager.cpp)
list(APPEND hid_sources "${EDEN_HID_RESOURCE}")
set_property(TARGET hid_core PROPERTY SOURCES "${hid_sources}")


# R435 DEV Fullkey LIFO witness is maintained as complete C++ in encore-active.
# hid_core selects one variant in the NPad source selector below.

# Clang 18 trips over libstdc++ range constraints for implicit vector-to-span
# conversions inside these generic lambdas. Use the equivalent pointer/count
# constructor for every variable-argument wrapper.
# Native nvdrv span conversion has one maintained, complete header.
# Keep the existing staged include priority, but never rewrite the header in CMake.
set(ioctl_header "core/hle/service/nvdrv/devices/ioctl_serialization.h")
set(EDEN_MAINTAINED_IOCTL
    "${PORT_ROOT}/vendor/encore-active/eden/src/${ioctl_header}")
if(NOT EXISTS "${EDEN_MAINTAINED_IOCTL}")
    message(FATAL_ERROR "Missing maintained nvdrv ioctl serialization header")
endif()
file(MAKE_DIRECTORY "${PORT_BUILD_DIR}/include/core/hle/service/nvdrv/devices")
configure_file("${EDEN_MAINTAINED_IOCTL}"
    "${PORT_BUILD_DIR}/include/${ioctl_header}" COPYONLY)
target_include_directories(core BEFORE PRIVATE "${PORT_BUILD_DIR}/include")

# Cached build trees may still hold the old generated slab header even after
# its CMake rewrite was removed. A stale include would hide the maintained
# mutex and object destructor. Purge only the derived build-tree copy.
file(REMOVE "${PORT_BUILD_DIR}/include/core/hle/kernel/k_slab_heap.h")

# Thread finalization helpers are complete tracked headers in encore-active.
# native-hle-overrides.cmake stages those headers without text replacements.

# Complete kernel page-table finalizer is maintained under encore-active.
# No configure-time C++ lambda rewrites.
set(EDEN_MAINTAINED_PAGE_TABLE
    "${PORT_ROOT}/vendor/encore-active/eden/src/core/hle/kernel/k_page_table_base.cpp")
if(NOT EXISTS "${EDEN_MAINTAINED_PAGE_TABLE}")
    message(FATAL_ERROR "Missing maintained page-table finalization source")
endif()
get_target_property(page_table_core_sources core SOURCES)
list(FIND page_table_core_sources hle/kernel/k_page_table_base.cpp eden_original_page_table)
if(eden_original_page_table EQUAL -1)
    message(FATAL_ERROR "Pinned page-table source not present in core SOURCES")
endif()
list(REMOVE_ITEM page_table_core_sources hle/kernel/k_page_table_base.cpp)
list(APPEND page_table_core_sources "${EDEN_MAINTAINED_PAGE_TABLE}")
set_property(TARGET core PROPERTY SOURCES "${page_table_core_sources}")

# A server's stopped flag only covers its inner request loop; stopping the CPU
# immediately after it fires can abandon the applet destructor mid-cleanup.
# G19: full maintained kernel units; legacy source rewrite is test-only.
# ServerManager is maintained as exact full C++ sources, with explicit
# normal/DEV selection. Kernel shutdown calls RequestStop on both variants.
set(server_header "core/hle/service/server_manager.h")
set(EDEN_MAINTAINED_SERVER_ROOT
    "${PORT_ROOT}/vendor/encore-active/eden/src/core/hle/service")
set(EDEN_MAINTAINED_SERVER_HEADER "${EDEN_MAINTAINED_SERVER_ROOT}/server_manager.h")
set(EDEN_MAINTAINED_SERVER_SOURCE "${EDEN_MAINTAINED_SERVER_ROOT}/server_manager.cpp")
if(NOT EXISTS "${EDEN_MAINTAINED_SERVER_HEADER}" OR
   NOT EXISTS "${EDEN_MAINTAINED_SERVER_SOURCE}")
    message(FATAL_ERROR "Missing maintained server-manager source/header pair")
endif()
file(MAKE_DIRECTORY "${PORT_BUILD_DIR}/include/core/hle/service")
file(REMOVE "${PORT_BUILD_DIR}/include/${server_header}.in")
configure_file("${EDEN_MAINTAINED_SERVER_HEADER}"
    "${PORT_BUILD_DIR}/include/${server_header}" COPYONLY)
get_target_property(core_sources core SOURCES)
list(FIND core_sources hle/service/server_manager.cpp eden_server_original)
if(eden_server_original EQUAL -1)
    message(FATAL_ERROR "Pinned server-manager source moved; requalify Encore selector")
endif()
list(REMOVE_ITEM core_sources hle/service/server_manager.cpp)
list(APPEND core_sources "${EDEN_MAINTAINED_SERVER_SOURCE}")
set_property(TARGET core PROPERTY SOURCES "${core_sources}")
if(PS5_NATIVE)
    # The standard server manager is shared by the generic host and PS5.
    # Only the native session owner exports the extended reply transport.
    set_property(SOURCE "${EDEN_MAINTAINED_SERVER_SOURCE}" TARGET_DIRECTORY core
        APPEND PROPERTY COMPILE_DEFINITIONS "PS5_NATIVE=1")
endif()
# G19: compile exactly one complete kernel source from Encore.
set(EDEN_MAINTAINED_KERNEL_ROOT "${PORT_ROOT}/vendor/encore-active/eden/src/core/hle/kernel")
set(EDEN_MAINTAINED_KERNEL_SOURCE "${EDEN_MAINTAINED_KERNEL_ROOT}/kernel_standard.cpp")
if(NOT EXISTS "${EDEN_MAINTAINED_KERNEL_SOURCE}")
    message(FATAL_ERROR "Missing maintained G19 kernel source")
endif()
get_target_property(core_sources core SOURCES)
list(FIND core_sources hle/kernel/kernel.cpp eden_g19_pinned_owner)
if(eden_g19_pinned_owner EQUAL -1)
    message(FATAL_ERROR "G19 pinned kernel source moved; requalify owner selection")
endif()
list(REMOVE_ITEM core_sources hle/kernel/kernel.cpp)
list(APPEND core_sources "${EDEN_MAINTAINED_KERNEL_SOURCE}")
set_property(TARGET core PROPERTY SOURCES "${core_sources}")

# R23 #153 — exactly two maintained Opus decoder compiler units on PS5.
# Don't replace the vendor source tree or compile both old/new units.
# Overlay only the two changed public headers, not the whole maintained root.
if(PS5_NATIVE)
    set(EDEN_OPUS_ACTIVE "${PORT_ROOT}/vendor/encore-active/eden/src")
    set(EDEN_OPUS_HEADER_ROOT "${PORT_BUILD_DIR}/r23-opus/include")
    foreach(eden_opus_header IN ITEMS
            "audio_core/opus/hardware_opus.h"
            "core/hle/service/audio/errors.h")
        if(NOT EXISTS "${EDEN_OPUS_ACTIVE}/${eden_opus_header}")
            message(FATAL_ERROR "R23 #153 maintained Opus header missing: ${eden_opus_header}")
        endif()
        configure_file("${EDEN_OPUS_ACTIVE}/${eden_opus_header}"
                       "${EDEN_OPUS_HEADER_ROOT}/${eden_opus_header}" COPYONLY)
    endforeach()
    get_target_property(eden_opus_sources audio_core SOURCES)
    foreach(eden_opus_relative IN ITEMS
            "opus/hardware_opus.cpp" "opus/decoder.cpp")
        list(FIND eden_opus_sources "${eden_opus_relative}" eden_opus_original)
        if(eden_opus_original LESS 0)
            message(FATAL_ERROR "R23 #153 pinned Opus TU absent: ${eden_opus_relative}")
        endif()
        if(NOT EXISTS "${EDEN_OPUS_ACTIVE}/audio_core/${eden_opus_relative}")
            message(FATAL_ERROR "R23 #153 maintained Opus TU absent: ${eden_opus_relative}")
        endif()
        list(REMOVE_ITEM eden_opus_sources "${eden_opus_relative}")
        list(APPEND eden_opus_sources
             "${EDEN_OPUS_ACTIVE}/audio_core/${eden_opus_relative}")
    endforeach()
    set_property(TARGET audio_core PROPERTY SOURCES "${eden_opus_sources}")
    target_include_directories(audio_core BEFORE PRIVATE "${EDEN_OPUS_HEADER_ROOT}")
    target_include_directories(core BEFORE PRIVATE "${EDEN_OPUS_HEADER_ROOT}")
    message(STATUS "R23 #153: one PS5-maintained Opus owner per TU and two exact headers")
endif()


# Replace SDL audio with the optional native sink; the renderer stays null.
get_target_property(audio_sources audio_core SOURCES)
list(FILTER audio_sources EXCLUDE REGEX "sink/sdl3_sink\\.")
set_property(TARGET audio_core PROPERTY SOURCES "${audio_sources}")
get_target_property(audio_definitions audio_core COMPILE_DEFINITIONS)
list(REMOVE_ITEM audio_definitions HAVE_SDL3)
set_property(TARGET audio_core PROPERTY COMPILE_DEFINITIONS "${audio_definitions}")
get_target_property(audio_libraries audio_core LINK_LIBRARIES)
list(REMOVE_ITEM audio_libraries SDL3::SDL3)
set_property(TARGET audio_core PROPERTY LINK_LIBRARIES "${audio_libraries}")
get_target_property(audio_interface audio_core INTERFACE_LINK_LIBRARIES)
list(REMOVE_ITEM audio_interface SDL3::SDL3 "$<LINK_ONLY:SDL3::SDL3>")
set_property(TARGET audio_core PROPERTY INTERFACE_LINK_LIBRARIES "${audio_interface}")

# Reuse the independently authored native ABI contracts from the research.
set(pad_contract "${PORT_ROOT}/third_party")
set(audio_contract "${PORT_ROOT}/third_party")
file(SHA256 "${pad_contract}/ps5_pad.hpp" pad_hash)
file(SHA256 "${audio_contract}/native_audio.hpp" audio_hash)
if(NOT pad_hash STREQUAL "6a9708fe7ab59afa69899e1981e84decf1492a97e8ebd08194f8e27841a00ee0" OR
   NOT audio_hash STREQUAL "5274633c4f7cd4598fc4cdbfe5b044cbfca908845eb22157e73a80dca8faa0f6")
    message(FATAL_ERROR "Native device contracts changed; review the adapter ABI first.")
endif()
# Guest rumble: with no mapped buttons (this frontend binds the virtual_gamepad engine), send each
# player's left and right vibration to the PS5 controller engine (headless/pad.cpp).
# Rumble fallback is a tracked, versioned C++ source rather than a
# configure-time copy with substitutions. Preserve the hid_core source list.
set(EDEN_MAINTAINED_RUMBLE_CONTROLLER
    "${PORT_ROOT}/vendor/encore-active/eden/src/hid_core/frontend/emulated_controller.cpp")
if(NOT EXISTS "${EDEN_MAINTAINED_RUMBLE_CONTROLLER}")
    message(FATAL_ERROR "Missing maintained native rumble controller")
endif()
get_target_property(controller_sources hid_core SOURCES)
list(FILTER controller_sources EXCLUDE REGEX "(^|/)emulated_controller\\.cpp$")
list(APPEND controller_sources "${EDEN_MAINTAINED_RUMBLE_CONTROLLER}")
set_property(TARGET hid_core PROPERTY SOURCES "${controller_sources}")
# A controller update reaches every applet resource that is assigned. One that is assigned but not
# activated yet has no controllers set up (NPad::Activate fills them in), and upstream calls
# through its null device. Buttons rarely changed in that window; the motion sensors change with
# every sample, so a game that registers a second applet resource crashed a few seconds after it
# started (seen on the console: page fault in NPad::ControllerUpdate from the pad thread).
# The active shipping NPad implementation plus the two original native
# null-pointer guards are maintained directly; no CMake source mutation.
set(EDEN_MAINTAINED_NPAD
    "${PORT_ROOT}/vendor/encore-active/eden/src/hid_core/resources/npad/npad.cpp")
if(NOT EXISTS "${EDEN_MAINTAINED_NPAD}")
    message(FATAL_ERROR "Missing maintained native NPad controller")
endif()
# Only one NPad implementation is compiled. The DEV instrumentation includes
# the same two null guards as the normal maintained unit.
set(EDEN_NPAD_SELECTED "${EDEN_MAINTAINED_NPAD}")
get_target_property(npad_sources hid_core SOURCES)
list(FILTER npad_sources EXCLUDE REGEX "(^|/)npad\\.cpp$")
list(APPEND npad_sources "${EDEN_NPAD_SELECTED}")
set_property(TARGET hid_core PROPERTY SOURCES "${npad_sources}")
add_library(eden-pad STATIC "${EDEN_PORT_DIR}/pad.cpp"
    "${PROJECT_SOURCE_DIR}/src/input_common/input_engine.cpp"
    "${PROJECT_SOURCE_DIR}/src/input_common/input_poller.cpp"
    "${PROJECT_SOURCE_DIR}/src/input_common/drivers/virtual_gamepad.cpp")
target_include_directories(eden-pad PUBLIC "${EDEN_PORT_DIR}" "${pad_contract}" "${audio_contract}" "${PROJECT_SOURCE_DIR}/src")
target_link_libraries(eden-pad PUBLIC common)
target_compile_options(eden-pad PRIVATE -fno-rtti $<$<BOOL:${PS5_NATIVE}>:-femulated-tls>)
target_sources(audio_core PRIVATE "${EDEN_PORT_DIR}/audio.cpp")
target_include_directories(audio_core PRIVATE "${EDEN_PORT_DIR}" "${pad_contract}" "${audio_contract}")
# The native audio sink's exact pinned-source transform is maintained as C++.
set(EDEN_MAINTAINED_SINK_DETAILS
    "${PORT_ROOT}/vendor/encore-active/eden/src/audio_core/sink/sink_details.cpp")
if(NOT EXISTS "${EDEN_MAINTAINED_SINK_DETAILS}")
    message(FATAL_ERROR "Missing maintained native audio sink")
endif()
# Keep native PCM queue/upmix/held-frame behavior in a tracked C++ source.
set(EDEN_MAINTAINED_SINK_STREAM
    "${PORT_ROOT}/vendor/encore-active/eden/src/audio_core/sink/sink_stream.cpp")
if(NOT EXISTS "${EDEN_MAINTAINED_SINK_STREAM}")
    message(FATAL_ERROR "Missing maintained native audio stream")
endif()
# A bitfield expression yields 0/1, so explicitly restore the SRC flag's bit position.
# Preserve the source bitfield-position fix without regenerating this TU.
set(EDEN_MAINTAINED_VOICE_INFO
    "${PORT_ROOT}/vendor/encore-active/eden/src/audio_core/renderer/voice/voice_info.cpp")
if(NOT EXISTS "${EDEN_MAINTAINED_VOICE_INFO}")
    message(FATAL_ERROR "Missing maintained voice source")
endif()
# Switch 2 renderer creation uses REV? while update buffers can use REv?
# for the same numeric revision. Select the maintained upstream-relative TU
# that normalizes only this comparison; sources/eden remains immutable.
set(EDEN_MAINTAINED_AUDIO_INFO_UPDATER
    "${PORT_ROOT}/vendor/encore-active/eden/src/audio_core/renderer/behavior/info_updater.cpp")
if(NOT EXISTS "${EDEN_MAINTAINED_AUDIO_INFO_UPDATER}")
    message(FATAL_ERROR "Missing maintained NS2 audio revision source")
endif()
get_target_property(audio_sources audio_core SOURCES)
list(REMOVE_ITEM audio_sources
    sink/sink_details.cpp
    sink/sink_stream.cpp
    renderer/voice/voice_info.cpp
    renderer/behavior/info_updater.cpp)
list(APPEND audio_sources
    "${EDEN_MAINTAINED_SINK_DETAILS}"
    "${EDEN_MAINTAINED_SINK_STREAM}"
    "${EDEN_MAINTAINED_VOICE_INFO}"
    "${EDEN_MAINTAINED_AUDIO_INFO_UPDATER}")
set_property(TARGET audio_core PROPERTY SOURCES "${audio_sources}")
if(PS5_NATIVE)
    target_link_libraries(eden-pad PUBLIC "${sdk}/target/lib/libScePad.so" "${sdk}/target/lib/libSceUserService.so")
    target_link_libraries(audio_core PUBLIC "${sdk}/target/lib/libSceAudioOut.so")
else()
    add_library(eden-device-mock STATIC "${EDEN_PORT_DIR}/mock_devices.cpp")
    target_include_directories(eden-device-mock PUBLIC "${EDEN_PORT_DIR}" "${pad_contract}" "${audio_contract}")
    target_include_directories(eden-device-mock PRIVATE "${PROJECT_SOURCE_DIR}/src")
    target_link_libraries(eden-device-mock PRIVATE common)
    target_link_libraries(audio_core PUBLIC eden-device-mock)
endif()

# The Vulkan factory is byte-identical to the pinned source; only the
# OpenGL-only build requires a distinct maintained unit without Vulkan symbols.
set(EDEN_MAINTAINED_GL_VIDEO_FACTORY
    "${PORT_ROOT}/vendor/encore-active/eden/src/video_core/video_core_opengl.cpp")
if(NOT EXISTS "${EDEN_MAINTAINED_GL_VIDEO_FACTORY}")
    message(FATAL_ERROR "Missing maintained OpenGL-only video core factory")
endif()
get_target_property(video_sources video_core SOURCES)
# Runtime-selected index-buffer dirty flags must follow macro draw arguments
# (first/count), not only Maxwell register writes. Keep the single maintained
# override in encore-active, and never build the pinned source alongside it.
if(PS5_NATIVE)
    set(EDEN_MAINTAINED_DRAW_MANAGER
        "${PORT_ROOT}/vendor/encore-active/eden/src/video_core/engines/draw_manager.cpp")
    if(NOT EXISTS "${EDEN_MAINTAINED_DRAW_MANAGER}")
        message(FATAL_ERROR "Missing maintained indexed draw manager")
    endif()
    list(REMOVE_ITEM video_sources engines/draw_manager.cpp)
    list(APPEND video_sources "${EDEN_MAINTAINED_DRAW_MANAGER}")
endif()
# A guest span must be rejected BEFORE IsContinuousRange walks GPU page tables.
# An out-of-space or wrapping address would otherwise index the page vectors.
# Preserve the normal range walk and all GPU cache operations for valid spans.
if(PS5_NATIVE)
    # One maintained native source: address-span and granular-page bounds.
    # No C++ replacement string or helper module is evaluated at configure.
    set(EDEN_NATIVE_GPU_MEMORY_MANAGER
        "${PORT_ROOT}/vendor/encore-active/eden/src/video_core/memory_manager.cpp")
    if(NOT EXISTS "${EDEN_NATIVE_GPU_MEMORY_MANAGER}")
        message(FATAL_ERROR "Missing Encore-maintained GPU memory manager")
    endif()
    list(REMOVE_ITEM video_sources "memory_manager.cpp")
    list(APPEND video_sources "${EDEN_NATIVE_GPU_MEMORY_MANAGER}")
endif()

# The maintained NS1/NS2 surface formatter adds non-fallback format
# decoding and guest RGBA1010102/FP16 mappings. Select its C++ owner in the
# one PS5 video_core graph, with the corresponding active surface.h ABI.
# An unselected source file is not a real native syntax or runtime witness.
if(PS5_NATIVE)
    set(EDEN_NATIVE_SURFACE_SOURCE
        "${PORT_ROOT}/vendor/encore-active/eden/src/video_core/surface.cpp")
    set(EDEN_NATIVE_SURFACE_HEADER
        "${PORT_ROOT}/vendor/encore-active/eden/src/video_core/surface.h")
    if(NOT EXISTS "${EDEN_NATIVE_SURFACE_SOURCE}" OR
       NOT EXISTS "${EDEN_NATIVE_SURFACE_HEADER}")
        message(FATAL_ERROR "Missing canonical NS1/NS2 surface-format owner")
    endif()
    list(FIND video_sources "surface.cpp" eden_original_surface_index)
    if(eden_original_surface_index LESS 0)
        message(FATAL_ERROR "Native video_core surface.cpp source admission drift")
    endif()
    list(REMOVE_ITEM video_sources "surface.cpp")
    list(APPEND video_sources "${EDEN_NATIVE_SURFACE_SOURCE}")
    # Public-format ABI is consumed by both native Vulkan and OpenGL.
    target_include_directories(video_core BEFORE PRIVATE
        "${PORT_ROOT}/vendor/encore-active/eden/src")
endif()

# N51: the same PS5 GPU MemoryManager accumulates adjacent changed PTE
# cache invalidations for both guests. A physically remapped but still-Mapped
# PTE triggers the same notification (P1.2); unchanged pages never do.
if(PS5_NATIVE)
    if(NOT EXISTS "${EDEN_NATIVE_GPU_MEMORY_MANAGER}")
        message(FATAL_ERROR "Maintained PS5 GPU memory manager owner missing")
    endif()
    if(NOT EXISTS "${PORT_ROOT}/vendor/encore-active/eden/src/video_core/ns2_egl_gpu_range_batch.h")
        message(FATAL_ERROR "Missing N51 vendor range-batching helper")
    endif()
    target_include_directories(video_core BEFORE PRIVATE
        "${PORT_ROOT}/vendor/encore-active/eden/src")
    target_compile_definitions(video_core PRIVATE EDEN_NS2_GPU_RANGE_BATCH=1)
elseif(CMAKE_SYSTEM_NAME STREQUAL "Linux")
    # The canonical host staging already contains the same maintained C++
    # and headers. Match its portable changed-PTE invalidation behavior,
    # without enabling PS5_NATIVE or adding a second source owner.
    target_compile_definitions(video_core PRIVATE EDEN_NS2_GPU_RANGE_BATCH=1)
endif()
# R411: Eden #4473/#4477 are already applied once by the audited
# version-locked shipping backports to PROJECT_SOURCE_DIR before CMake.
if(PS5_NATIVE)
    foreach(gpu4473_item
        "buffer_cache/buffer_cache.h|gpu_modified_ranges.ForEachInRange(device_addr_out, range_size"
        "buffer_cache/buffer_cache.h|if (IsRegionGpuModified(device_addr, size))"
        "engines/kepler_compute.h|bool upload_dirty{};"
        "engines/kepler_compute.h|bool was_dirty;"
        "engines/kepler_compute.cpp|data.was_dirty || source_dirty"
        "dma_pusher.cpp|dma_state.method == ComputeInline && dma_state.non_incrementing")
        string(REPLACE "|" ";" gpu4473_pair "${gpu4473_item}")
        list(GET gpu4473_pair 0 gpu4473_path)
        list(GET gpu4473_pair 1 gpu4473_anchor)
        file(READ "${PROJECT_SOURCE_DIR}/src/video_core/${gpu4473_path}" gpu4473_source)
        string(FIND "${gpu4473_source}" "${gpu4473_anchor}" gpu4473_at)
        if(gpu4473_at LESS 0)
            message(FATAL_ERROR "Prepared Eden source lacks #4473/#4477: ${gpu4473_path}: ${gpu4473_anchor}")
        endif()
    endforeach()
endif()
# Linux uses the canonical portable Vulkan sources, never the PS5 WSI
# and scheduler overlays. Keep the existing Null renderer for CPU fixtures.
set(EDEN_HOST_VULKAN OFF)
if(NOT PS5_NATIVE AND CMAKE_SYSTEM_NAME STREQUAL "Linux")
    set(EDEN_HOST_VULKAN ON)
    find_package(X11 REQUIRED)
    find_package(Vulkan REQUIRED)
    # The upstream desktop frontends own VMA; headless must supply exactly
    # one real implementation to all consumers of the portable video_core.
    list(APPEND video_sources "${EDEN_PORT_DIR}/vulkan_allocator.cpp")
    target_link_libraries(video_core PRIVATE Vulkan::Vulkan)
    # Reuse the same graphics policy headers as the native Vulkan target.
    # This is an include dependency only; no native WSI or driver is selected.
    target_include_directories(video_core PRIVATE "${PORT_ROOT}/extras/graphics")
    # The canonical BlitImageHelper consumes the same two X8D24 shaders as
    # the native renderer. Generate them here without loading PS5 overlays.
    find_program(EDEN_HOST_X8D24_GLSLANG NAMES glslangValidator REQUIRED)
    set(EDEN_HOST_X8D24_DIR "${PORT_BUILD_DIR}/include/video_core/host_shaders")
    set(EDEN_HOST_X8D24_HEADERS)
    foreach(shader IN ITEMS convert_abgr8_to_x8d24 convert_x8d24_to_abgr8)
        string(TOUPPER "${shader}_frag_spv" variable_name)
        set(header "${EDEN_HOST_X8D24_DIR}/${shader}_frag_spv.h")
        add_custom_command(
            OUTPUT "${header}"
            COMMAND "${CMAKE_COMMAND}" -E make_directory "${EDEN_HOST_X8D24_DIR}"
            COMMAND "${EDEN_HOST_X8D24_GLSLANG}" -V --target-env spirv1.3
                    "-I${EDEN_PORT_DIR}" -DUseUniformBlock=1
                    --variable-name "${variable_name}" -o "${header}"
                    "${EDEN_PORT_DIR}/${shader}.frag"
            DEPENDS "${EDEN_PORT_DIR}/${shader}.frag"
                    "${EDEN_PORT_DIR}/x8d24_conversion.glsl"
            VERBATIM)
        list(APPEND EDEN_HOST_X8D24_HEADERS "${header}")
    endforeach()
    add_custom_target(eden-host-x8d24-spv DEPENDS ${EDEN_HOST_X8D24_HEADERS})
    add_dependencies(video_core eden-host-x8d24-spv)
    target_include_directories(video_core PRIVATE "${PORT_BUILD_DIR}/include")
endif()
if(NOT EDEN_PS5_VULKAN)
    if(NOT EDEN_HOST_VULKAN)
        list(FILTER video_sources EXCLUDE REGEX "^(renderer_vulkan|vulkan_common)/")
    endif()
else()
    include("${EDEN_PORT_DIR}/vulkan.cmake")
endif()
# R2 production staging provenance. This selects real maintained source
# owner/header together; OFF leaves the pinned legacy staging owner intact.
# Upload scheduling retains the verified fail-closed lifetime controls.
set(EDEN_R2_STAGE_HEADER
    "${PORT_BUILD_DIR}/include/video_core/renderer_vulkan/vk_staging_buffer_pool.h")
set(EDEN_R2_BOUNDS_HEADER
    "${PORT_BUILD_DIR}/include/video_core/renderer_vulkan/ns2_staging_upload_bounds.h")
set(EDEN_R2_RETIREMENT_HEADER
    "${PORT_BUILD_DIR}/include/video_core/renderer_vulkan/ns2_gpu_retirement_hold.h")
if(PS5_NATIVE AND EDEN_PS5_VULKAN AND EDEN_REVIEWED_DUAL_NPDM)
    if(NOT PS5_NATIVE OR NOT EDEN_PS5_VULKAN)
        message(FATAL_ERROR "R2 staging backing needs explicit PS5 native Vulkan")
    endif()
    set(EDEN_R2_STAGING_CPP "${PORT_BUILD_DIR}/vk_staging_buffer_pool.cpp")
    if(NOT EXISTS "${EDEN_R2_STAGE_HEADER}" OR
       NOT EXISTS "${EDEN_R2_BOUNDS_HEADER}" OR
       NOT EXISTS "${EDEN_R2_RETIREMENT_HEADER}" OR
       NOT EXISTS "${EDEN_R2_STAGING_CPP}")
        message(FATAL_ERROR "R2 source/header pair missing from maintained vendor")
    endif()
    list(FIND video_sources "renderer_vulkan/vk_staging_buffer_pool.cpp"
         EDEN_R2_ORIGINAL_STAGING_INDEX)
    if(EDEN_R2_ORIGINAL_STAGING_INDEX LESS 0)
        message(FATAL_ERROR "R2 original staging owner moved; re-audit CMake")
    endif()
    list(REMOVE_ITEM video_sources "renderer_vulkan/vk_staging_buffer_pool.cpp")
    list(APPEND video_sources "${EDEN_R2_STAGING_CPP}")
    target_compile_definitions(video_core PRIVATE EDEN_NS2_STAGE_BACKING=1)
    set_property(DIRECTORY APPEND PROPERTY CMAKE_CONFIGURE_DEPENDS
                 "${EDEN_R2_STAGE_HEADER}" "${EDEN_R2_BOUNDS_HEADER}"
                 "${EDEN_R2_RETIREMENT_HEADER}" "${EDEN_R2_STAGING_CPP}")
else()
    # Vulkan's shared overlay-copy step copies this optional header too.
    # Explicitly remove it when OFF so the old public staging ABI wins.
    file(REMOVE "${EDEN_R2_STAGE_HEADER}" "${EDEN_R2_BOUNDS_HEADER}"
                "${EDEN_R2_RETIREMENT_HEADER}")
endif()

list(REMOVE_ITEM video_sources video_core.cpp gpu.cpp)
if(EDEN_PS5_VULKAN OR EDEN_HOST_VULKAN)
    list(APPEND video_sources video_core.cpp)
else()
    list(APPEND video_sources "${EDEN_MAINTAINED_GL_VIDEO_FACTORY}")
endif()
# Remove a derived header left by the isolated classic-uniform experiment.
file(REMOVE "${PORT_BUILD_DIR}/include/video_core/buffer_cache/buffer_cache_base.h")
# Join the worker before its renderer/context and scheduler are destroyed.
# C++ members are destroyed in reverse declaration order.
# G21: compile a single full C++ source from vendor/encore-active.
# Legacy text transformations are retained only in tools/fixtures.
if(EDEN_PS5_OPENGL)
    set(EDEN_MAINTAINED_GL_BUFFER_CACHE
        "${PORT_ROOT}/vendor/encore-active/eden/src/video_core/renderer_opengl/gl_buffer_cache.cpp")
    if(NOT EXISTS "${EDEN_MAINTAINED_GL_BUFFER_CACHE}")
        message(FATAL_ERROR "Missing maintained OpenGL buffer cache source")
    endif()
    list(REMOVE_ITEM video_sources renderer_opengl/gl_buffer_cache.cpp)
    list(APPEND video_sources "${EDEN_MAINTAINED_GL_BUFFER_CACHE}")
    if(PS5_NATIVE)
        # PS5 permits reading an ended query while another query is active.
        # Retain the upstream driver-specific workaround on all other builds.
        set(EDEN_MAINTAINED_GL_QUERY_CACHE
            "${PORT_ROOT}/vendor/encore-active/eden/src/video_core/renderer_opengl/gl_query_cache.cpp")
        if(NOT EXISTS "${EDEN_MAINTAINED_GL_QUERY_CACHE}")
            message(FATAL_ERROR "Missing maintained native OpenGL query cache")
        endif()
        list(REMOVE_ITEM video_sources renderer_opengl/gl_query_cache.cpp)
        list(APPEND video_sources "${EDEN_MAINTAINED_GL_QUERY_CACHE}")
    endif()
        # Guest draw instrumentation is selected from complete Encore sources.
    # Each profile selects one full translation unit; never splice C++ in CMake.
    set(EDEN_MAINTAINED_GL_RASTERIZER_ROOT
        "${PORT_ROOT}/vendor/encore-active/eden/src/video_core/renderer_opengl")
    set(EDEN_MAINTAINED_GL_RASTERIZER
        "${EDEN_MAINTAINED_GL_RASTERIZER_ROOT}/gl_rasterizer.cpp")
    if(NOT EXISTS "${EDEN_MAINTAINED_GL_RASTERIZER}")
        message(FATAL_ERROR "Missing maintained OpenGL rasterizer variant")
    endif()
    list(REMOVE_ITEM video_sources renderer_opengl/gl_rasterizer.cpp)
    list(APPEND video_sources "${EDEN_MAINTAINED_GL_RASTERIZER}")
    # renderer_opengl.cpp is byte-identical to the pinned source. Keep the
    # original in video_sources: copying it into a derived TU adds no behavior.
    # Join the GPU worker before transferring its context to the teardown thread.
    if(PS5_NATIVE)
        # Native MacroJIT exception recovery is selected from Encore, not generated.
        set(EDEN_MAINTAINED_MACRO
            "${PORT_ROOT}/vendor/encore-active/eden/src/video_core/macro.cpp")
        if(NOT EXISTS "${EDEN_MAINTAINED_MACRO}")
            message(FATAL_ERROR "Missing maintained native macro unit")
        endif()
        list(REMOVE_ITEM video_sources macro.cpp)
        list(APPEND video_sources "${EDEN_MAINTAINED_MACRO}")
    endif()
endif() # EDEN_PS5_OPENGL renderer-specific owners
# R345 GPU worker ownership is platform-specific, not renderer-specific.
    # R345: PS5 compiles our versioned, complete GPU worker and queue sources.
    # No source-code string rewrites execute during native configuration.
    if(PS5_NATIVE)
        # Canonical override contract: sources/eden is immutable; every local
        # GPU-worker change lives at the same relative path under encore-active/eden.
        set(EDEN_ACTIVE_EDEN "${PORT_ROOT}/vendor/encore-active/eden")
        set(EDEN_GPU_WORKER "${EDEN_ACTIVE_EDEN}/src/video_core/gpu_thread.cpp")
        set(EDEN_GPU_WORKER_HEADER "${EDEN_ACTIVE_EDEN}/src/video_core/gpu_thread.h")
        set(EDEN_GPU_QUEUE_HEADER "${EDEN_ACTIVE_EDEN}/src/common/bounded_threadsafe_queue.h")
        foreach(eden_gpu_owner IN ITEMS
                "${EDEN_GPU_WORKER}" "${EDEN_GPU_WORKER_HEADER}" "${EDEN_GPU_QUEUE_HEADER}")
            if(NOT EXISTS "${eden_gpu_owner}")
                message(FATAL_ERROR "Missing canonical maintained GPU owner: ${eden_gpu_owner}")
            endif()
        endforeach()
        file(MAKE_DIRECTORY "${PORT_BUILD_DIR}/include/common" "${PORT_BUILD_DIR}/include/video_core")
        configure_file("${EDEN_GPU_QUEUE_HEADER}"
            "${PORT_BUILD_DIR}/include/common/bounded_threadsafe_queue.h" COPYONLY)
        configure_file("${EDEN_GPU_WORKER_HEADER}"
            "${PORT_BUILD_DIR}/include/video_core/gpu_thread.h" COPYONLY)
        list(REMOVE_ITEM video_sources gpu_thread.cpp)
        list(APPEND video_sources "${EDEN_GPU_WORKER}")
    else()
    # PS5 GPU queue/header are staged from the canonical encore-active/eden owner above.
    # Host-specific GPU header is a tracked source, not generated C++.
    set(EDEN_MAINTAINED_HOST_GPU_HEADER
        "${PORT_ROOT}/vendor/encore-active/eden/src/video_core/gpu_thread.h")
    if(NOT EXISTS "${EDEN_MAINTAINED_HOST_GPU_HEADER}")
        message(FATAL_ERROR "Missing maintained host GPU header")
    endif()
    file(MAKE_DIRECTORY "${PORT_BUILD_DIR}/include/video_core")
    configure_file("${EDEN_MAINTAINED_HOST_GPU_HEADER}"
        "${PORT_BUILD_DIR}/include/video_core/gpu_thread.h" COPYONLY)
    # The canonical staged worker uses the same portable failure latch,
    # completion breadcrumbs and diagnostics as the native worker.
    target_include_directories(video_core PRIVATE "${EDEN_PORT_DIR}")
    endif()
    target_include_directories(video_core BEFORE PRIVATE "${PORT_BUILD_DIR}/include")
if(PS5_NATIVE)
    list(FIND video_sources "${EDEN_GPU_WORKER}" eden_native_worker_selected)
    list(FIND video_sources "gpu_thread.cpp" eden_pinned_worker_selected)
    if(eden_native_worker_selected LESS 0 OR NOT eden_pinned_worker_selected LESS 0)
        message(FATAL_ERROR "Native GPU worker must be selected exactly from maintained source")
    endif()
endif()
if(EDEN_PS5_OPENGL)
    # G20: select maintained normal/DEV guest GPU command processor units.
    # The DMA input already contains the shipping #4473/#4477 backport.
    set(EDEN_MAINTAINED_GUEST_GPU_ROOT
        "${PORT_ROOT}/vendor/encore-active/eden/src/video_core")
    set(EDEN_MAINTAINED_GPU_DMA "${EDEN_MAINTAINED_GUEST_GPU_ROOT}/dma_pusher.cpp")
    set(EDEN_MAINTAINED_GPU_PULLER "${EDEN_MAINTAINED_GUEST_GPU_ROOT}/engines/puller.cpp")
    if(NOT EXISTS "${EDEN_MAINTAINED_GPU_DMA}" OR
       NOT EXISTS "${EDEN_MAINTAINED_GPU_PULLER}")
        message(FATAL_ERROR "Missing maintained GPU command processor variants")
    endif()
    list(REMOVE_ITEM video_sources dma_pusher.cpp engines/puller.cpp)
    list(APPEND video_sources "${EDEN_MAINTAINED_GPU_DMA}" "${EDEN_MAINTAINED_GPU_PULLER}")
endif()
# Native/host KeplerCompute must use one maintained source and its matching
# header. The pinned owner never retires upload bookkeeping on C7C0 QMD3;
# linking only the maintained Puller would leave that history growing.
set(EDEN_MAINTAINED_KEPLER_ROOT
    "${PORT_ROOT}/vendor/encore-active/eden/src/video_core/engines")
set(EDEN_MAINTAINED_KEPLER_CPP "${EDEN_MAINTAINED_KEPLER_ROOT}/kepler_compute.cpp")
set(EDEN_MAINTAINED_KEPLER_HEADER "${EDEN_MAINTAINED_KEPLER_ROOT}/kepler_compute.h")
if(NOT EXISTS "${EDEN_MAINTAINED_KEPLER_CPP}" OR
   NOT EXISTS "${EDEN_MAINTAINED_KEPLER_HEADER}")
    message(FATAL_ERROR "Missing maintained KeplerCompute source/header pair")
endif()
list(FIND video_sources "engines/kepler_compute.cpp" eden_original_kepler)
if(eden_original_kepler EQUAL -1)
    message(FATAL_ERROR "Pinned KeplerCompute source moved; requalify owner")
endif()
list(REMOVE_ITEM video_sources "engines/kepler_compute.cpp")
list(APPEND video_sources "${EDEN_MAINTAINED_KEPLER_CPP}")
set(EDEN_MAINTAINED_KEPLER_INCLUDE "${PORT_BUILD_DIR}/kepler-include")
file(MAKE_DIRECTORY "${EDEN_MAINTAINED_KEPLER_INCLUDE}/video_core/engines")
configure_file("${EDEN_MAINTAINED_KEPLER_HEADER}"
    "${EDEN_MAINTAINED_KEPLER_INCLUDE}/video_core/engines/kepler_compute.h" COPYONLY)
target_include_directories(video_core BEFORE PRIVATE "${EDEN_MAINTAINED_KEPLER_INCLUDE}")
set(EDEN_G21_GPU_ROOT "${PORT_ROOT}/vendor/encore-active/eden/src/video_core")
if(EDEN_PS5_OPENGL)
    if(PS5_NATIVE)
        set(EDEN_MAINTAINED_G21_GPU "${EDEN_G21_GPU_ROOT}/gpu_gl_native.cpp")
    else()
        set(EDEN_MAINTAINED_G21_GPU "${EDEN_G21_GPU_ROOT}/gpu_gl_host.cpp")
    endif()
    # The complete GPU source includes portable private headless headers.
    target_include_directories(video_core PRIVATE "${EDEN_PORT_DIR}")
else()
    set(EDEN_MAINTAINED_G21_GPU "${EDEN_G21_GPU_ROOT}/gpu_vulkan.cpp")
endif()
if(NOT EXISTS "${EDEN_MAINTAINED_G21_GPU}")
    message(FATAL_ERROR "Missing maintained G21 GPU translation unit")
endif()
list(APPEND video_sources "${EDEN_MAINTAINED_G21_GPU}")
# Upstream ProsperoEden 673f675 (#72), adapted to pinned Eden 5f142c79:
# salvage complete shader pipeline entries after a damaged tail.
# Shader cache tail recovery is maintained directly in Encore C++.
# CMake selects the source; the adjacent .inc is a tracked, sole-owner header.
set(EDEN_MAINTAINED_SHADER_ENVIRONMENT
    "${PORT_ROOT}/vendor/encore-active/eden/src/video_core/shader_environment.cpp")
set(EDEN_MAINTAINED_SHADER_READER
    "${PORT_ROOT}/vendor/encore-active/eden/src/video_core/shader_cache_reader.inc")
if(NOT EXISTS "${EDEN_MAINTAINED_SHADER_ENVIRONMENT}" OR
   NOT EXISTS "${EDEN_MAINTAINED_SHADER_READER}")
    message(FATAL_ERROR "Missing maintained shader cache recovery source")
endif()
# R428: port upstream d7f2764 ASTC per-layer scratch without modifying
# the immutable Eden source package. Keep the converted pixel order and BC
# output offsets; only the temporary decode batch width changes.
# The one-layer ASTC scratch optimization is a complete Encore source.
# Keep the original pinned package immutable; CMake only selects this TU.
set(EDEN_MAINTAINED_TEXTURE_UTIL
    "${PORT_ROOT}/vendor/encore-active/eden/src/video_core/texture_cache/util.cpp")
if(NOT EXISTS "${EDEN_MAINTAINED_TEXTURE_UTIL}")
    message(FATAL_ERROR "Missing maintained ASTC texture utility")
endif()
list(REMOVE_ITEM video_sources texture_cache/util.cpp)
list(APPEND video_sources "${EDEN_MAINTAINED_TEXTURE_UTIL}")
# GPU-48: keep the pinned Eden format table immutable and select the
# maintained NS1 successor with Lichii #7's X8Z24 component tuple.
set(EDEN_MAINTAINED_FORMAT_LOOKUP
    "${PORT_ROOT}/vendor/encore-active/eden/src/video_core/texture_cache/format_lookup_table.cpp")
if(NOT EXISTS "${EDEN_MAINTAINED_FORMAT_LOOKUP}")
    message(FATAL_ERROR "Missing maintained texture format lookup")
endif()
list(REMOVE_ITEM video_sources texture_cache/format_lookup_table.cpp)
list(APPEND video_sources "${EDEN_MAINTAINED_FORMAT_LOOKUP}")
list(REMOVE_ITEM video_sources shader_environment.cpp)
list(APPEND video_sources "${EDEN_MAINTAINED_SHADER_ENVIRONMENT}")
# Eden #4473/#4477 are already applied once to the pinned source by
# tools/apply-eden-backports.sh and validated there; never shadow headers twice.
# Complete native Maxwell DMA owner; the pinned source remains for host.
if(PS5_NATIVE)
    set(EDEN_MAINTAINED_MAXWELL_DMA
        "${PORT_ROOT}/vendor/encore-active/eden/src/video_core/engines/maxwell_dma.cpp")
    if(NOT EXISTS "${EDEN_MAINTAINED_MAXWELL_DMA}")
        message(FATAL_ERROR "Missing maintained native Maxwell DMA")
    endif()
    # B0B5 register decoding must come from the same maintained GPU owner.
    # Leave immutable vendor/sources/eden headers untouched. Make the full
    # reviewed header visible to this target and its native consumers.
    set(EDEN_MAINTAINED_MAXWELL_DMA_INCLUDE
        "${PORT_ROOT}/vendor/encore-active/eden/include")
    if(NOT EXISTS "${EDEN_MAINTAINED_MAXWELL_DMA_INCLUDE}/video_core/engines/maxwell_dma.h")
        message(FATAL_ERROR "Missing maintained B0B5 Maxwell DMA ABI header")
    endif()
    target_include_directories(video_core BEFORE PUBLIC "${EDEN_MAINTAINED_MAXWELL_DMA_INCLUDE}")
    list(REMOVE_ITEM video_sources engines/maxwell_dma.cpp)
    list(APPEND video_sources "${EDEN_MAINTAINED_MAXWELL_DMA}")
endif()
# Native NS1 Host1x GPU-37/38: one CDMA worker and NVDEC method owner.
# A base-class jthread must finish before NVDEC/VIC derived state dies.
# Keep immutable Eden inputs and select exact source/header peers for PS5.
if(PS5_NATIVE)
    set(EDEN_HOST1X_CDMA_SOURCE
        "${PORT_ROOT}/vendor/encore-active/eden/src/video_core/cdma_pusher.cpp")
    set(EDEN_HOST1X_CDMA_HEADER
        "${PORT_ROOT}/vendor/encore-active/eden/src/video_core/cdma_pusher.h")
    set(EDEN_HOST1X_NVDEC_SOURCE
        "${PORT_ROOT}/vendor/encore-active/eden/src/video_core/host1x/nvdec.cpp")
    set(EDEN_HOST1X_CONTROL_SOURCE
        "${PORT_ROOT}/vendor/encore-active/eden/src/video_core/host1x/control.cpp")
    set(EDEN_HOST1X_CONTROL_HEADER
        "${PORT_ROOT}/vendor/encore-active/eden/src/video_core/host1x/control.h")
    foreach(eden_host1x_required IN ITEMS
        "${EDEN_HOST1X_CDMA_SOURCE}"
        "${EDEN_HOST1X_CDMA_HEADER}"
        "${EDEN_HOST1X_NVDEC_SOURCE}"
        "${EDEN_HOST1X_CONTROL_SOURCE}"
        "${EDEN_HOST1X_CONTROL_HEADER}")
        if(NOT EXISTS "${eden_host1x_required}")
            message(FATAL_ERROR "Missing maintained Host1x CDMA worker owner: ${eden_host1x_required}")
        endif()
    endforeach()
    set(EDEN_HOST1X_CDMA_ABI_ROOT "${PORT_BUILD_DIR}/host1x-cdma-abi")
    file(MAKE_DIRECTORY "${EDEN_HOST1X_CDMA_ABI_ROOT}/video_core/host1x")
    configure_file("${EDEN_HOST1X_CDMA_HEADER}"
        "${EDEN_HOST1X_CDMA_ABI_ROOT}/video_core/cdma_pusher.h" COPYONLY)
    configure_file("${EDEN_HOST1X_CONTROL_HEADER}"
        "${EDEN_HOST1X_CDMA_ABI_ROOT}/video_core/host1x/control.h" COPYONLY)
    target_include_directories(video_core BEFORE PUBLIC "${EDEN_HOST1X_CDMA_ABI_ROOT}")
    target_include_directories(core BEFORE PUBLIC "${EDEN_HOST1X_CDMA_ABI_ROOT}")
    foreach(eden_host1x_original IN ITEMS cdma_pusher.cpp host1x/nvdec.cpp host1x/control.cpp)
        list(FIND video_sources "${eden_host1x_original}" eden_host1x_original_index)
        if(eden_host1x_original_index EQUAL -1)
            message(FATAL_ERROR "Original Host1x source moved: ${eden_host1x_original}")
        endif()
        list(REMOVE_ITEM video_sources "${eden_host1x_original}")
    endforeach()
    list(APPEND video_sources
        "${EDEN_HOST1X_CDMA_SOURCE}" "${EDEN_HOST1X_NVDEC_SOURCE}"
        "${EDEN_HOST1X_CONTROL_SOURCE}")
    message(STATUS "Host1x: quiescent CDMA worker and bounded NVDEC owner selected")
endif()
# Native N04: avoid invoking an already-ready Host1x callback under guard.
# Select a complete maintained TU; never edit the pinned vendor checkout.
set(EDEN_MAINTAINED_HOST1X_SYNCPOINT
    "${PORT_ROOT}/vendor/encore-active/eden/src/video_core/host1x/syncpoint_manager.cpp")
if(NOT EXISTS "${EDEN_MAINTAINED_HOST1X_SYNCPOINT}")
    message(FATAL_ERROR "Missing maintained Host1x syncpoint source")
endif()
# The native build may materialize an older Eden dependency header which
# still exposes iterator-based ActionHandle. The maintained source above and
# the NS2 graphics supervisor require the reviewed numeric-handle/guest-mirror
# ABI. Select its matching pinned vendor header for ALL native consumers.
# Keep this root narrow: only the Host1x syncpoint manager header is copied.
set(EDEN_MAINTAINED_HOST1X_HEADER
    "${PORT_ROOT}/vendor/encore-active/eden/src/video_core/host1x/syncpoint_manager.h")
if(NOT EXISTS "${EDEN_MAINTAINED_HOST1X_HEADER}")
    message(FATAL_ERROR "Missing reviewed native Host1x syncpoint ABI header")
endif()
set(EDEN_HOST1X_SYNCPOINT_ABI_ROOT "${PORT_BUILD_DIR}/host1x-syncpoint-abi")
file(MAKE_DIRECTORY "${EDEN_HOST1X_SYNCPOINT_ABI_ROOT}/video_core/host1x")
configure_file("${EDEN_MAINTAINED_HOST1X_HEADER}"
    "${EDEN_HOST1X_SYNCPOINT_ABI_ROOT}/video_core/host1x/syncpoint_manager.h" COPYONLY)
target_include_directories(video_core BEFORE PUBLIC "${EDEN_HOST1X_SYNCPOINT_ABI_ROOT}")
target_include_directories(core BEFORE PUBLIC "${EDEN_HOST1X_SYNCPOINT_ABI_ROOT}")
list(REMOVE_ITEM video_sources host1x/syncpoint_manager.cpp)
list(APPEND video_sources "${EDEN_MAINTAINED_HOST1X_SYNCPOINT}")
# Native Host1x FD safety: the guest-facing signed fd indexes a fixed
# 1024-entry device array. Select exactly one maintained TU and matching
# ABI-compatible public header; the pristine Eden sources are untouched.
if(PS5_NATIVE)
    set(EDEN_HOST1X_FD_SOURCE
        "${PORT_ROOT}/vendor/encore-active/eden/src/video_core/host1x/host1x.cpp")
    set(EDEN_HOST1X_FD_HEADER
        "${PORT_ROOT}/vendor/encore-active/eden/src/video_core/host1x/host1x.h")
    if(NOT EXISTS "${EDEN_HOST1X_FD_SOURCE}" OR
       NOT EXISTS "${EDEN_HOST1X_FD_HEADER}")
        message(FATAL_ERROR "Missing maintained Host1x DeviceFD source/header pair")
    endif()
    set(EDEN_HOST1X_FD_ABI_ROOT "${PORT_BUILD_DIR}/host1x-device-abi")
    file(MAKE_DIRECTORY "${EDEN_HOST1X_FD_ABI_ROOT}/video_core/host1x")
    configure_file("${EDEN_HOST1X_FD_HEADER}"
        "${EDEN_HOST1X_FD_ABI_ROOT}/video_core/host1x/host1x.h" COPYONLY)
    target_include_directories(video_core BEFORE PUBLIC "${EDEN_HOST1X_FD_ABI_ROOT}")
    target_include_directories(core BEFORE PUBLIC "${EDEN_HOST1X_FD_ABI_ROOT}")
    list(FIND video_sources "host1x/host1x.cpp" eden_host1x_fd_old_source)
    if(eden_host1x_fd_old_source EQUAL -1)
        message(FATAL_ERROR "Original Host1x TU moved; requalify native source graph")
    endif()
    list(REMOVE_ITEM video_sources host1x/host1x.cpp)
    list(APPEND video_sources "${EDEN_HOST1X_FD_SOURCE}")
    message(STATUS "Host1x: bounded DeviceFD owner selected")
endif()
# N54: shared PS5 texture-cache scratch ownership, both guests. Only
# transient CPU buffers over 64 MiB are retired on a completed TickFrame;
# smaller NS1 scratch and resident GPU images retain their previous lifetime.
if(PS5_NATIVE)
    set(EDEN_NS2_ASTC_OWNER_ROOT
        "${PORT_ROOT}/vendor/encore-active/eden/src")
    foreach(eden_ns2_astc_owner IN ITEMS
            "common/scratch_buffer.h"
            "video_core/texture_cache/texture_cache.h")
        if(NOT EXISTS "${EDEN_NS2_ASTC_OWNER_ROOT}/${eden_ns2_astc_owner}")
            message(FATAL_ERROR "N54 maintained vendor ASTC owner missing: ${eden_ns2_astc_owner}")
        endif()
    endforeach()
    # One header identity for all consumers; no generated copies.
    target_include_directories(common BEFORE PUBLIC "${EDEN_NS2_ASTC_OWNER_ROOT}")
    target_include_directories(video_core BEFORE PUBLIC "${EDEN_NS2_ASTC_OWNER_ROOT}")
    target_compile_definitions(video_core PRIVATE EDEN_NS2_ASTC_SCRATCH_TRIM=1)
endif()

# N56: shared production PS5 Vulkan cache admission, NS1 and NS2 alike.
# The maintained vendor owner rejects truncated driver cache files without
# modifying the successful cache read/write path or requiring a research flag.
if(PS5_NATIVE AND EDEN_PS5_VULKAN)
    if(NOT EXISTS "${PORT_ROOT}/vendor/encore-active/eden/src/video_core/renderer_vulkan/vk_pipeline_cache_cost.cpp")
        message(FATAL_ERROR "N56 native Vulkan vendor owner missing")
    endif()
    target_compile_definitions(video_core PRIVATE EDEN_NS2_PIPELINE_CACHE_GUARD=1)
endif()

# N57: shared PS5 Vulkan ASTC layer decode; same maintained cache/compute
# translation units as NS1. Additive views/entrypoint and fail-closed layer
# preflight; no alternate renderer, title exception or research dependency.
if(PS5_NATIVE AND EDEN_PS5_VULKAN)
    set(EDEN_NS2_ASTC_OWNER_ROOT
        "${PORT_ROOT}/vendor/encore-active/eden/src")
    set(EDEN_NS2_HELPERS_ROOT
        "${PORT_ROOT}/vendor/encore-active/eden/src")
    foreach(eden_ns2_astc_file IN ITEMS
            "video_core/renderer_vulkan/vk_texture_cache.h"
            "video_core/renderer_vulkan/vk_compute_pass.h"
            "video_core/renderer_vulkan/ns2_astc_assemble_layers.inc")
        if(NOT EXISTS "${EDEN_NS2_ASTC_OWNER_ROOT}/${eden_ns2_astc_file}")
            message(FATAL_ERROR "Missing N57 vendor ASTC owner: ${eden_ns2_astc_file}")
        endif()
    endforeach()
    if(NOT EXISTS "${EDEN_NS2_HELPERS_ROOT}/video_core/renderer_vulkan/ns2_astc_decode_preflight.h")
        message(FATAL_ERROR "N57 ASTC mip/layer preflight vendor owner missing")
    endif()
    foreach(eden_ns2_native IN ITEMS vk_texture_cache_cost.cpp vk_compute_pass_cost.cpp)
        if(NOT EXISTS "${PORT_BUILD_DIR}/${eden_ns2_native}")
            message(FATAL_ERROR "N57 native Vulkan source owner missing: ${eden_ns2_native}")
        endif()
        list(FIND video_sources "${PORT_BUILD_DIR}/${eden_ns2_native}" eden_ns2_astc_native_idx)
        if(eden_ns2_astc_native_idx EQUAL -1)
            message(FATAL_ERROR "N57 PS5 Vulkan source selection changed")
        endif()
    endforeach()
    target_include_directories(video_core BEFORE PUBLIC
        "${EDEN_NS2_ASTC_OWNER_ROOT}" "${EDEN_NS2_HELPERS_ROOT}")
    target_compile_definitions(video_core PRIVATE EDEN_NS2_ASTC_LAYER_DECODE=1)
endif()

# R4 native production: compile the actual N60 ASTC TextureCache
# implementation (the source used by the PS5 renderer), NOT the retired historical
# Vulkan-cache shadow copy. Explicit opt-in, default OFF on all builds.
if(PS5_NATIVE AND EDEN_PS5_VULKAN AND EDEN_REVIEWED_DUAL_NPDM)
    if(NOT PS5_NATIVE OR NOT EDEN_PS5_VULKAN)
        message(FATAL_ERROR "R4 volume-slice research requires PS5 native Vulkan")
    endif()
    set(EDEN_R4_ACTIVE_TEXTURE_CACHE
        "${PORT_ROOT}/vendor/encore-active/eden/src/video_core/texture_cache/texture_cache.h")
    if(NOT EXISTS "${EDEN_R4_ACTIVE_TEXTURE_CACHE}")
        message(FATAL_ERROR "R4 N60 maintained TextureCache owner missing")
    endif()
    file(STRINGS "${EDEN_R4_ACTIVE_TEXTURE_CACHE}" EDEN_R4_ACTIVE_OWNER_SOURCE
         REGEX "copy_native_volume_slice")
    if(NOT EDEN_R4_ACTIVE_OWNER_SOURCE MATCHES
           "copy_native_volume_slice")
        message(FATAL_ERROR "R4 wrong active TextureCache owner selected")
    endif()
    list(FIND video_sources "${PORT_BUILD_DIR}/vk_texture_cache_cost.cpp"
         EDEN_R4_CONSUMER_INDEX)
    if(EDEN_R4_CONSUMER_INDEX LESS 0)
        message(FATAL_ERROR "R4 active Vulkan cache consumer missing from native graph")
    endif()
    target_compile_definitions(video_core PRIVATE EDEN_NS2_VOLUME_COPY=1)
    set_property(DIRECTORY APPEND PROPERTY CMAKE_CONFIGURE_DEPENDS
                 "${EDEN_R4_ACTIVE_TEXTURE_CACHE}")
endif()

# Sparse native GPU probes were diagnostic paths without a production
# consumer. Keep the supported dense Vulkan texture cache until sparse
# mapping integrates with the same normal scheduler and memory ownership.
# N60: one shared PS5 Vulkan texture-cache/ImageBase ABI for both guests.
# Partial ASTC layer upload is admitted by generic image properties only;
# unqualified images retain the original whole-image upload. N57 is selected
# by the same PS5/Vulkan condition and completes before this block.
if(PS5_NATIVE AND EDEN_PS5_VULKAN)
    set(EDEN_NS2_ASTC_OWNER_ROOT
        "${PORT_ROOT}/vendor/encore-active/eden/src")
    set(EDEN_NS2_HELPERS_ROOT
        "${PORT_ROOT}/vendor/encore-active/eden/src")
    foreach(eden_ns2_astc_file IN ITEMS
            "video_core/texture_cache/image_base.h"
            "video_core/texture_cache/texture_cache_base.h"
            "video_core/texture_cache/texture_cache.h"
            "video_core/texture_cache/ns2_astc_texture_cache_bridge.inc")
        if(NOT EXISTS "${EDEN_NS2_ASTC_OWNER_ROOT}/${eden_ns2_astc_file}")
            message(FATAL_ERROR "Missing N60 vendor source: ${eden_ns2_astc_file}")
        endif()
    endforeach()
    if(NOT EXISTS "${EDEN_NS2_HELPERS_ROOT}/video_core/texture_cache/ns2_astc_staging_bridge.h")
        message(FATAL_ERROR "Missing maintained N59 ASTC staging coordinator")
    endif()
    # C++ ImageBase layout must match across consumers; never shadow the
    # primary CMake-generated Vulkan TUs with obsolete snapshot copies.
    target_include_directories(video_core BEFORE PUBLIC
        "${EDEN_NS2_ASTC_OWNER_ROOT}" "${EDEN_NS2_HELPERS_ROOT}")
    target_include_directories(core BEFORE PUBLIC
        "${EDEN_NS2_ASTC_OWNER_ROOT}" "${EDEN_NS2_HELPERS_ROOT}")
    target_compile_definitions(video_core PUBLIC EDEN_NS2_ASTC_CACHE_BRIDGE=1)
    target_compile_definitions(core PUBLIC EDEN_NS2_ASTC_CACHE_BRIDGE=1)
endif()

# Sparse VMA, VkImage factory and requirements are in the shared vendor fork.

# N49: shared production PS5 Vulkan image-view dimensionality guard.
# A 3D shader must not force an incompatible 2D image into an invalid VkImageView.
# The same maintained texture cache owner serves NS1 and NS2.
if(PS5_NATIVE AND EDEN_PS5_VULKAN)
    set(EDEN_NS2_N49_HELPER
        "${PORT_ROOT}/vendor/encore-active/eden/src/video_core/renderer_vulkan/ns2_view_type_guard.h")
    if(NOT EXISTS "${EDEN_NS2_N49_HELPER}")
        message(FATAL_ERROR "N49 maintained view-dimension guard missing")
    endif()
    list(FIND video_sources "${PORT_BUILD_DIR}/vk_texture_cache_cost.cpp" eden_ns2_view_owner)
    if(eden_ns2_view_owner EQUAL -1)
        message(FATAL_ERROR "N49 native Vulkan source selection changed")
    endif()
    target_include_directories(video_core BEFORE PRIVATE
        "${PORT_ROOT}/vendor/encore-active/eden/src")
    target_compile_definitions(video_core PRIVATE EDEN_NS2_VIEW_DIMENSION_GUARD=1)
endif()
# Lichii #2085 / build 341 + #2121: Switch 2 block-linear uploads and
# software 2D blits must use the native GOB bit 5/6 layout. Keep immutable
# Eden headers/sources pristine. The unified binary shares ONE MemoryManager
# ABI across core/video_core; its native_tiling flag defaults false and is
# enabled only after NativeGpuChannelRegistry authenticates an NS2 channel.
if(PS5_NATIVE AND EDEN_PS5_VULKAN AND EDEN_REVIEWED_DUAL_NPDM)
    set(EDEN_NS2_NATIVE_TILING_ROOT
        "${PORT_ROOT}/vendor/encore-active/eden/src")
    set(EDEN_NS2_NATIVE_TILING_HEADER
        "${EDEN_NS2_NATIVE_TILING_ROOT}/video_core/textures/decoders.h")
    set(EDEN_NS2_MEMORY_MANAGER_HEADER
        "${EDEN_NS2_NATIVE_TILING_ROOT}/video_core/memory_manager.h")
    set(EDEN_NS2_I2M_UPLOAD
        "${PORT_ROOT}/vendor/encore-active/eden/src/video_core/engines/engine_upload.cpp")
    set(EDEN_NS2_SW_BLITTER
        "${PORT_ROOT}/vendor/encore-active/eden/src/video_core/engines/sw_blitter/blitter.cpp")
    foreach(eden_ns2_tiling_owner IN ITEMS
        "${EDEN_NS2_NATIVE_TILING_HEADER}"
        "${EDEN_NS2_MEMORY_MANAGER_HEADER}"
        "${EDEN_NS2_I2M_UPLOAD}"
        "${EDEN_NS2_SW_BLITTER}")
        if(NOT EXISTS "${eden_ns2_tiling_owner}")
            message(FATAL_ERROR "Lichii native tiling owner missing: ${eden_ns2_tiling_owner}")
        endif()
    endforeach()

    # nvhost_gpu.cpp is a core source and flips the per-address-space flag
    # only after authenticated native-channel admission. Every TU that sees
    # MemoryManager must therefore consume the same class definition.
    target_include_directories(video_core BEFORE PRIVATE "${EDEN_NS2_NATIVE_TILING_ROOT}")
    target_include_directories(core BEFORE PRIVATE "${EDEN_NS2_NATIVE_TILING_ROOT}")

    list(FIND video_sources "engines/engine_upload.cpp" eden_ns2_i2m_pinned)
    if(eden_ns2_i2m_pinned EQUAL -1)
        message(FATAL_ERROR "Pinned I2M upload owner changed; re-audit native tiling")
    endif()
    list(FIND video_sources "${EDEN_NS2_I2M_UPLOAD}" eden_ns2_i2m_duplicate)
    if(NOT eden_ns2_i2m_duplicate EQUAL -1)
        message(FATAL_ERROR "Maintained I2M upload already selected; refusing duplicate TU")
    endif()
    list(REMOVE_ITEM video_sources "engines/engine_upload.cpp")
    list(APPEND video_sources "${EDEN_NS2_I2M_UPLOAD}")

    list(FIND video_sources "engines/sw_blitter/blitter.cpp" eden_ns2_blitter_pinned)
    if(eden_ns2_blitter_pinned EQUAL -1)
        message(FATAL_ERROR "Pinned software blitter owner changed; re-audit native tiling")
    endif()
    list(FIND video_sources "${EDEN_NS2_SW_BLITTER}" eden_ns2_blitter_duplicate)
    if(NOT eden_ns2_blitter_duplicate EQUAL -1)
        message(FATAL_ERROR "Maintained software blitter already selected; refusing duplicate TU")
    endif()
    list(REMOVE_ITEM video_sources "engines/sw_blitter/blitter.cpp")
    list(APPEND video_sources "${EDEN_NS2_SW_BLITTER}")

    set_property(DIRECTORY APPEND PROPERTY CMAKE_CONFIGURE_DEPENDS
        "${EDEN_NS2_NATIVE_TILING_HEADER}" "${EDEN_NS2_MEMORY_MANAGER_HEADER}"
        "${EDEN_NS2_I2M_UPLOAD}" "${EDEN_NS2_SW_BLITTER}")
endif()
# R3: production selection of the maintained GOB16 decoder TU. Never
# mutate the pinned Eden source tree or include TWO definitions of the public
# SwizzleTexture/UnswizzleTexture/SwizzleSubrect API in a single binary.
# Disabled and select the maintained decoder for normal native PS5 operation.
if(PS5_NATIVE AND EDEN_PS5_VULKAN AND EDEN_REVIEWED_DUAL_NPDM)
    if(NOT PS5_NATIVE OR NOT EDEN_PS5_VULKAN)
        message(FATAL_ERROR
            "R3 GOB16 requires an explicit native PS5 Vulkan research configuration")
    endif()
    set(EDEN_NS2_GOB16_DECODER
        "${PORT_ROOT}/vendor/encore-active/eden/src/video_core/textures/decoders.cpp")
    if(NOT EXISTS "${EDEN_NS2_GOB16_DECODER}")
        message(FATAL_ERROR
            "R3 GOB16 maintained decoder missing at the checked out vendor pin")
    endif()
    list(FIND video_sources "textures/decoders.cpp" EDEN_NS2_GOB16_PINNED_INDEX)
    if(EDEN_NS2_GOB16_PINNED_INDEX LESS 0)
        message(FATAL_ERROR
            "R3 GOB16 original translation unit changed; re-audit source selection")
    endif()
    list(FIND video_sources "${EDEN_NS2_GOB16_DECODER}" EDEN_NS2_GOB16_DUPLICATE_INDEX)
    if(NOT EDEN_NS2_GOB16_DUPLICATE_INDEX EQUAL -1)
        message(FATAL_ERROR
            "R3 GOB16 maintained decoder already selected; refusing duplicate TU")
    endif()
    list(REMOVE_ITEM video_sources "textures/decoders.cpp")
    list(APPEND video_sources "${EDEN_NS2_GOB16_DECODER}")
    set_property(DIRECTORY APPEND PROPERTY CMAKE_CONFIGURE_DEPENDS
                 "${EDEN_NS2_GOB16_DECODER}")
endif()
set_property(TARGET video_core PROPERTY SOURCES "${video_sources}")

if(PS5_NATIVE)
    target_compile_definitions(libzstd_static PRIVATE ZSTD_TRACE=0)
    # The native title cannot chdir. Set the shared path manager's data root
    # directly so every core/log/cache path remains inside its writable mount.
    # The native data/config/cache roots are a tracked C++ override.
    set(EDEN_MAINTAINED_NATIVE_PATHS
        "${PORT_ROOT}/vendor/encore-active/eden/src/common/fs/path_util.cpp")
    if(NOT EXISTS "${EDEN_MAINTAINED_NATIVE_PATHS}")
        message(FATAL_ERROR "Missing maintained native filesystem path source")
    endif()
    get_target_property(common_sources common SOURCES)
    # Compile the native common thread-name diagnostic from maintained C++.
    set(EDEN_MAINTAINED_NATIVE_THREAD
        "${PORT_ROOT}/vendor/encore-active/eden/src/common/thread.cpp")
    if(NOT EXISTS "${EDEN_MAINTAINED_NATIVE_THREAD}")
        message(FATAL_ERROR "Missing maintained common thread source")
    endif()
    list(REMOVE_ITEM common_sources thread.cpp)
    list(APPEND common_sources "${EDEN_MAINTAINED_NATIVE_THREAD}")
    # PS5 advertises invariant TSC but no CPUID leaf0x15. The original fallback
    # was inside that leaf's branch, leaving frequency zero on this hardware.
    # Native invariant TSC fallback is maintained C++, not configure-time surgery.
    set(EDEN_MAINTAINED_NATIVE_CPU_FEATURES
        "${PORT_ROOT}/vendor/encore-active/eden/src/common/cpu_features.cpp")
    if(NOT EXISTS "${EDEN_MAINTAINED_NATIVE_CPU_FEATURES}")
        message(FATAL_ERROR "Missing maintained native CPU frequency source")
    endif()
    # R23 #114 may already have selected this exact canonical owner.
    # Remove both possible identities so this later native block is idempotent
    # and the target contains the maintained TU exactly once.
    list(REMOVE_ITEM common_sources
        cpu_features.cpp "${EDEN_MAINTAINED_NATIVE_CPU_FEATURES}")
    list(APPEND common_sources "${EDEN_MAINTAINED_NATIVE_CPU_FEATURES}")
    # Native directory enumeration retains the prior helper verbatim.
    set(EDEN_MAINTAINED_NATIVE_FS
        "${PORT_ROOT}/vendor/encore-active/eden/src/common/fs/fs.cpp")
    if(NOT EXISTS "${EDEN_MAINTAINED_NATIVE_FS}")
        message(FATAL_ERROR "Missing maintained common filesystem source")
    endif()
    list(REMOVE_ITEM common_sources fs/fs.cpp)
    list(APPEND common_sources "${EDEN_MAINTAINED_NATIVE_FS}")
    list(REMOVE_ITEM common_sources fs/path_util.cpp)
    list(APPEND common_sources "${EDEN_MAINTAINED_NATIVE_PATHS}")
    target_include_directories(common PRIVATE "${EDEN_PORT_DIR}")
    set_property(TARGET common PROPERTY SOURCES "${common_sources}")
    # Prefer this build's matching decoder headers over the C dependency
    # bundle's older FFmpeg headers exposed through OpenSSL's include root.
    target_include_directories(video_core BEFORE PRIVATE "${FFmpeg_INCLUDE_DIR}")
    # The older SDK omits DCCP's IP protocol name (wire value 33, also used by
    # Service::Sockets::Protocol). socket() still decides runtime support.
    get_target_property(core_sources core SOURCES)
    # Observe permitted *guest* DNS/traffic at its own HLE IPC/socket boundary,
    # after the cached R295 domain filter patch is applied to pinned Eden.
    # No packets are edited, no host resolver setting is changed, and these
    # wrappers are completely silent when Detailed Logging is disabled.
    # The audited resolver is owned by Encore; no C++ substitutions in CMake.
    set(EDEN_MAINTAINED_GUEST_DNS
        "${PORT_ROOT}/vendor/encore-active/eden/src/core/hle/service/sockets/sfdnsres.cpp")
    if(NOT EXISTS "${EDEN_MAINTAINED_GUEST_DNS}")
        message(FATAL_ERROR "Missing maintained guest DNS resolver")
    endif()
    list(REMOVE_ITEM core_sources hle/service/sockets/sfdnsres.cpp)
    list(APPEND core_sources "${EDEN_MAINTAINED_GUEST_DNS}")

    # Guest socket audit instrumentation is a complete Encore-maintained source.
    # Preserve shipping BSD backports; do not rewrite C++ during configure.
    set(EDEN_MAINTAINED_GUEST_BSD
        "${PORT_ROOT}/vendor/encore-active/eden/src/core/hle/service/sockets/bsd.cpp")
    if(NOT EXISTS "${EDEN_MAINTAINED_GUEST_BSD}")
        message(FATAL_ERROR "Missing maintained audited guest BSD source")
    endif()
    list(REMOVE_ITEM core_sources hle/service/sockets/bsd.cpp)
    list(APPEND core_sources "${EDEN_MAINTAINED_GUEST_BSD}")

    # Keep immutable firmware outside the small writable title-data quota.
    # Native BISFactory declaration is kept in a narrowly scoped include root.
    # Do not expose the whole encore-core/src tree as an include override.
    set(EDEN_MAINTAINED_BIS_INCLUDE_ROOT
        "${PORT_ROOT}/vendor/encore-active/eden/include")
    set(EDEN_MAINTAINED_BIS_HEADER
        "${EDEN_MAINTAINED_BIS_INCLUDE_ROOT}/core/file_sys/bis_factory.h")
    set(EDEN_MAINTAINED_BIS_SOURCE
        "${PORT_ROOT}/vendor/encore-active/eden/src/core/file_sys/bis_factory.cpp")
    if(NOT EXISTS "${EDEN_MAINTAINED_BIS_HEADER}" OR NOT EXISTS "${EDEN_MAINTAINED_BIS_SOURCE}")
        message(FATAL_ERROR "Missing maintained native BISFactory pair")
    endif()
    # Prevent an older configure's derived header shadowing the tracked ABI.
    file(REMOVE "${PORT_BUILD_DIR}/include/core/file_sys/bis_factory.h")
    target_include_directories(core BEFORE PUBLIC "${EDEN_MAINTAINED_BIS_INCLUDE_ROOT}")
    list(REMOVE_ITEM core_sources file_sys/bis_factory.cpp)
    list(APPEND core_sources "${EDEN_MAINTAINED_BIS_SOURCE}")
    # Use the tracked source for native firmware lookup.
    set(EDEN_MAINTAINED_NATIVE_FILESYSTEM
        "${PORT_ROOT}/vendor/encore-active/eden/src/core/hle/service/filesystem/filesystem.cpp")
    if(NOT EXISTS "${EDEN_MAINTAINED_NATIVE_FILESYSTEM}")
        message(FATAL_ERROR "Missing maintained native filesystem source")
    endif()
    list(REMOVE_ITEM core_sources hle/service/filesystem/filesystem.cpp)
    list(APPEND core_sources "${EDEN_MAINTAINED_NATIVE_FILESYSTEM}")
    # A single checked-in native socket-wakeup implementation; no CMake C++ rewrites.
    set(EDEN_NATIVE_NETWORK_SOURCE
        "${PORT_ROOT}/vendor/encore-active/eden/src/core/internal_network/network.cpp")
    if(NOT EXISTS "${EDEN_NATIVE_NETWORK_SOURCE}")
        message(FATAL_ERROR "Missing maintained native network source")
    endif()
    list(REMOVE_ITEM core_sources internal_network/network.cpp)
    list(APPEND core_sources "${EDEN_NATIVE_NETWORK_SOURCE}")
    # Reuse the getifaddrs path instead of newer BSD route-format helpers.
    # Keep its existing zero-gateway fallback; PS5 route discovery is unqualified.
    list(REMOVE_ITEM core_sources internal_network/network_interface.cpp)
    # Native interface enumeration selects the maintained FreeBSD branch.
    set(EDEN_MAINTAINED_NATIVE_NET_INTERFACES
        "${PORT_ROOT}/vendor/encore-active/eden/src/core/internal_network/network_interface.cpp")
    if(NOT EXISTS "${EDEN_MAINTAINED_NATIVE_NET_INTERFACES}")
        message(FATAL_ERROR "Missing maintained native network interface source")
    endif()
    list(APPEND core_sources "${EDEN_MAINTAINED_NATIVE_NET_INTERFACES}")
    set_property(TARGET core PROPERTY SOURCES "${core_sources}")
    # Eden only uses Boost.Process v1's header-only async_pipe. Its unused v2
    # library assumes newer FreeBSD process APIs than the PS5 SDK supplies.
    foreach(property LINK_LIBRARIES INTERFACE_LINK_LIBRARIES)
        get_target_property(libraries core ${property})
        list(REMOVE_ITEM libraries Boost::process)
        set_property(TARGET core PROPERTY ${property} "${libraries}")
    endforeach()
    target_include_directories(core PRIVATE "$<TARGET_PROPERTY:boost_process,INTERFACE_INCLUDE_DIRECTORIES>")
    target_link_libraries(core PRIVATE "$<TARGET_PROPERTY:boost_process,INTERFACE_LINK_LIBRARIES>")
    set(native_template "${PORT_ROOT}/../ps5-native-app-boilerplate")
    # Compile one complete maintained allocator variant; never synthesize C here.
    option(EDEN_HEAP_ARENAS "Per-thread arenas inside the owned heap" ON)
        set(EDEN_ACTIVE_HEAP_DIR "${PORT_ROOT}/vendor/encore-active/eden/tooling/native")
    if(EDEN_HEAP_ARENAS)
        set(EDEN_HEAP_UNIT "app_heap_arenas.c")
    else()
        set(EDEN_HEAP_UNIT "app_heap_flat.c")
    endif()
    set(EDEN_HEAP_SOURCE "${EDEN_ACTIVE_HEAP_DIR}/${EDEN_HEAP_UNIT}")
    if(NOT EXISTS "${EDEN_HEAP_SOURCE}" OR NOT EXISTS "${EDEN_ACTIVE_HEAP_DIR}/heap_guard.h")
        message(FATAL_ERROR "Missing maintained Encore heap source or guard header")
    endif()
    set(eden_app_crt "${native_template}/tooling/native/app_crt.cpp")
    if(EDEN_PS5_VULKAN AND EDEN_VULKAN_DRIVER STREQUAL "RADV")
        # The native RADV startup is a complete, reviewed boilerplate override.
        # CMake selects it directly; no inline source rewriting.
        set(EDEN_MAINTAINED_RADV_CRT
            "${PORT_ROOT}/vendor/encore-active/eden/tooling/native/app_crt_radv.cpp")
        if(NOT EXISTS "${EDEN_MAINTAINED_RADV_CRT}")
            message(FATAL_ERROR "Missing maintained native RADV CRT")
        endif()
        set(eden_app_crt "${EDEN_MAINTAINED_RADV_CRT}")
    endif()
    add_executable(eden-headless "${EDEN_PORT_DIR}/main.cpp" "${PORT_ROOT}/src/aligned_alloc.c"
        "${EDEN_PORT_DIR}/heap_pages.cpp" "${EDEN_PORT_DIR}/performance.cpp"
        "${EDEN_PORT_DIR}/crash_report.cpp" "${EDEN_PORT_DIR}/diagnostics_native_client.cpp"
        "${EDEN_PORT_DIR}/ns2_fault_receipt.cpp"
        "${EDEN_PORT_DIR}/stop_limit.cpp"
        "${EDEN_PORT_DIR}/elevation/elevation.cpp" "${EDEN_PORT_DIR}/ps5_net_compat.c"
        "${EDEN_PORT_DIR}/network_domain_rules.c"
        "${EDEN_PORT_DIR}/network_audit.c"
        "${EDEN_PORT_DIR}/network_audit_sockets.c"
        "${eden_app_crt}" "${PORT_ROOT}/src/lifecycle.c"
        "${EDEN_HEAP_SOURCE}")
    # Guest DNS IPC and native launcher both call eden_network_host_blocked(),
    # supplied once by eden-headless's native network_domain_rules.c.
    # The guest derived DNS source includes the matching policy prototype.
    target_include_directories(core PRIVATE "${EDEN_PORT_DIR}")
target_compile_definitions(eden-headless PRIVATE PS5_NATIVE=1)
    # Only main.cpp and the tiny native NS2-fault receipt owner need to
    # recompile when the SHA changes. Keep all vendor/video objects cached.
    if(NOT DEFINED EDEN_ENCORE_SOURCE_COMMIT)
        set(EDEN_ENCORE_SOURCE_COMMIT "unknown")
    endif()
    if(NOT EDEN_ENCORE_SOURCE_COMMIT STREQUAL "unknown")
        string(LENGTH "${EDEN_ENCORE_SOURCE_COMMIT}" encore_commit_len)
        if(NOT encore_commit_len EQUAL 40 OR
           NOT EDEN_ENCORE_SOURCE_COMMIT MATCHES "^[0-9a-f]+$")
            message(FATAL_ERROR "EDEN_ENCORE_SOURCE_COMMIT must be a 40-char lowercase Git SHA")
        endif()
    endif()
    set_property(SOURCE "${EDEN_PORT_DIR}/main.cpp" APPEND PROPERTY
        COMPILE_DEFINITIONS "EDEN_NATIVE_SOURCE_COMMIT=\"${EDEN_ENCORE_SOURCE_COMMIT}\"")
    set_property(SOURCE "${EDEN_PORT_DIR}/ns2_fault_receipt.cpp" APPEND PROPERTY
        COMPILE_DEFINITIONS "EDEN_NATIVE_SOURCE_COMMIT=\"${EDEN_ENCORE_SOURCE_COMMIT}\"")
    # Native-title libc rejects socket fcntl and its resolver may depend on an
    # unloaded WebKit module. ps5_net_compat.c supplies sceNetResolver DNS and
    # translates only refused socket flags to native SO_NBIO.
    target_link_options(eden-headless PRIVATE -Wl,--wrap=fcntl
        -Wl,--wrap=connect -Wl,--wrap=send -Wl,--wrap=sendto
        -Wl,--wrap=recv -Wl,--wrap=recvfrom)
    set_property(TARGET eden-headless APPEND PROPERTY LINK_DEPENDS
        "${PORT_ROOT}/tools/link-headless-native.sh" "${PORT_ROOT}/tools/unwind.ld"
        "${PORT_ROOT}/tools/app-symbols.map")
    if(EDEN_PS5_VULKAN AND EDEN_VULKAN_DRIVER STREQUAL "RADV")
        set_property(TARGET eden-headless APPEND PROPERTY LINK_DEPENDS
            "${PORT_ROOT}/tools/radv-link-eden.sh"
            "${PORT_ROOT}/../mihawk-vulkan-review/tools/radv-link.sh")
    endif()
    target_compile_definitions(common PRIVATE PS5_NATIVE=1 YUZU_BUNDLED_OPENSSL=1)
else()
    # Canonical guest DNS/BSD sources also call the real policy and audit
    # on the host. Keep fail-closed policy until an explicit policy is loaded.
    # Link through core so its other host executables resolve the same owners.
    add_library(eden-host-network-policy STATIC
        "${EDEN_PORT_DIR}/network_domain_rules.c"
        "${EDEN_PORT_DIR}/network_audit.c")
    target_link_libraries(core PRIVATE eden-host-network-policy)
    add_executable(eden-headless "${EDEN_PORT_DIR}/main.cpp" "${PORT_ROOT}/src/aligned_alloc.c")
    target_link_options(eden-headless PRIVATE -Wl,--wrap=aligned_alloc)
    if(EDEN_HOST_VULKAN)
        target_compile_definitions(eden-headless PRIVATE EDEN_HOST_VULKAN=1)
        target_link_libraries(eden-headless PRIVATE X11::X11)
    endif()
    add_executable(eden-romfs-check "${EDEN_PORT_DIR}/romfs_check.cpp")
    target_include_directories(eden-romfs-check PRIVATE "${PROJECT_SOURCE_DIR}/src")
    target_link_libraries(eden-romfs-check PRIVATE core)
    target_compile_options(eden-romfs-check PRIVATE -fno-rtti)
    add_executable(eden-scalar-check "${EDEN_PORT_DIR}/scalar_check.cpp")
    target_include_directories(eden-scalar-check PRIVATE "${PROJECT_SOURCE_DIR}/src")
    target_link_libraries(eden-scalar-check PRIVATE dynarmic)
    add_executable(eden-memory-check "${EDEN_PORT_DIR}/memory_check.cpp")
    target_include_directories(eden-memory-check PRIVATE "${PROJECT_SOURCE_DIR}/src")
    target_link_libraries(eden-memory-check PRIVATE dynarmic common)
    target_compile_definitions(eden-memory-check PRIVATE EDEN_SHARED_JIT_AVAILABLE=0)
    target_compile_options(eden-scalar-check PRIVATE -fno-rtti)
    add_executable(eden-ryujinx-check "${EDEN_PORT_DIR}/ryujinx_check.cpp")
    # Run on the host: whole shader cache entries survive a damaged tail.
    add_executable(eden-shader-cache-check "${EDEN_PORT_DIR}/shader_cache_check.cpp")
    target_include_directories(eden-shader-cache-check PRIVATE "${PROJECT_SOURCE_DIR}/src")
    target_link_libraries(eden-shader-cache-check PRIVATE video_core)
    target_compile_options(eden-shader-cache-check PRIVATE -fno-rtti)
    add_executable(eden-mods-check "${EDEN_PORT_DIR}/mods_check.cpp")
    target_include_directories(eden-mods-check PRIVATE "${PROJECT_SOURCE_DIR}/src")
    target_link_libraries(eden-mods-check PRIVATE core)
    target_compile_options(eden-mods-check PRIVATE -fno-rtti)
    # The settings store's check is written with assert(): they stay in a release build.
    add_executable(eden-settings-check "${EDEN_PORT_DIR}/preferences_check.cpp")
    target_link_libraries(eden-settings-check PRIVATE core)
    target_compile_options(eden-settings-check PRIVATE -UNDEBUG)
    add_executable(eden-devices-check "${EDEN_PORT_DIR}/devices_check.cpp")
    target_link_libraries(eden-devices-check PRIVATE core eden-pad eden-device-mock)
    target_compile_options(eden-devices-check PRIVATE -fno-rtti)
endif()
target_include_directories(eden-headless PRIVATE "${PROJECT_SOURCE_DIR}/src")
# The R-label is injected by the native compiler, independently of sce_sys.
set(EDEN_LAUNCHER_BUILD_LABEL "" CACHE STRING "Exact Eden Encore compiled R revision (required for native builds)")
if(NOT EDEN_LAUNCHER_BUILD_LABEL MATCHES "^R[0-9]+$")
    message(FATAL_ERROR "Missing/invalid Eden R revision: provide -DEDEN_LAUNCHER_BUILD_LABEL=R<number> via the native build tool; no default R1")
endif()
set(EDEN_LAUNCHER_PACKAGE_VERSION "" CACHE STRING "Numeric PS5 contentVersion derived from R revision")
if(PS5_NATIVE AND NOT EDEN_LAUNCHER_PACKAGE_VERSION MATCHES "^[0-9][0-9][.][0-9][0-9][0-9][.][0-9][0-9][0-9]$")
    message(FATAL_ERROR "Missing or invalid compiled native PS5 contentVersion")
endif()
target_compile_definitions(eden-headless PRIVATE
    EDEN_LAUNCHER_BUILD_LABEL=\"${EDEN_LAUNCHER_BUILD_LABEL}\"
    EDEN_LAUNCHER_PACKAGE_VERSION=\"${EDEN_LAUNCHER_PACKAGE_VERSION}\"
    EDEN_SHARED_JIT_AVAILABLE=0
    EDEN_JIT_COMPILE_BATCH_AVAILABLE=0)
target_link_libraries(eden-headless PRIVATE core eden-pad)
if(PS5_NATIVE)
    target_link_libraries(eden-headless PRIVATE "${sdk}/target/lib/libSceRandom.so")
endif()
add_library(eden-metadata STATIC "${EDEN_PORT_DIR}/metadata_bridge.cpp")
target_include_directories(eden-metadata PUBLIC "${EDEN_PORT_DIR}" PRIVATE "${PROJECT_SOURCE_DIR}/src")
target_link_libraries(eden-metadata PUBLIC core stb PRIVATE ZLIB::ZLIB)
target_compile_options(eden-metadata PRIVATE -fno-rtti -Wall -Wextra -Werror -Wno-unused-parameter)
if(PS5_NATIVE)
    target_compile_options(eden-metadata PRIVATE -femulated-tls)
endif()
add_dependencies(eden-headless eden-metadata)

# N76 -- NS2 guest CNTPCT calibration through Encore's shared CPU/JIT.
# Upstream-compatible guest tick semantics selected by the reviewed NPDM; NS1 unchanged.
# N76 now follows the reviewed dual-NPDM loader automatically on PS5.
# A single PS5 release can select the real NS2 31.25 MHz timer per program
# while preserving 19.2 MHz for every first-generation title. The shared
# optimized G11 JIT and common clock are already maintained and host-tested.
# This is NOT the six-core scheduler or experimental A64 decoder.
set(EDEN_SHARED_NS2_GUEST_COUNTER OFF)
if(PS5_NATIVE AND EDEN_REVIEWED_DUAL_NPDM)
    set(EDEN_SHARED_NS2_GUEST_COUNTER ON)
endif()
if(EDEN_SHARED_NS2_GUEST_COUNTER)
    if(NOT PS5_NATIVE OR NOT EDEN_REVIEWED_DUAL_NPDM)
        message(FATAL_ERROR "N76 requires native PS5 with the reviewed dual-NPDM loader")
    endif()
    set(EDEN_N76_CLOCK_ROOT
        "${PORT_ROOT}/vendor/encore-active/eden")
    set(EDEN_N76_GUEST_COUNTER_HEADER
        "${EDEN_N76_CLOCK_ROOT}/include/encore/guest_counter_policy.h")
    set(EDEN_N76_NATIVE_CPU_SOURCE
        "${EDEN_N76_CLOCK_ROOT}/src/common/cpu_features.cpp")
    # G11 has already replaced the upstream A64 translation unit.
    # Keep its fully optimized native owner and graft the opt-in counter
    # contract into it; never silently replace it with a legacy source.
    set(EDEN_N76_G11_PROFILE normal)
    set(EDEN_N76_NATIVE_JIT_SOURCE
        "${EDEN_N76_CLOCK_ROOT}/src/core/arm/dynarmic/g11/arm_dynarmic_64_native_${EDEN_N76_G11_PROFILE}.cpp")
    foreach(n76_file IN ITEMS
        "${EDEN_N76_GUEST_COUNTER_HEADER}"
        "${EDEN_N76_CLOCK_ROOT}/include/common/cpu_features.h"
        "${EDEN_N76_NATIVE_CPU_SOURCE}"
        "${EDEN_N76_NATIVE_JIT_SOURCE}")
        if(NOT EXISTS "${n76_file}")
            message(FATAL_ERROR "N76 missing maintained vendor clock owner: ${n76_file}")
        endif()
    endforeach()
    get_target_property(n76_common_sources common SOURCES)
    list(FIND n76_common_sources
        "${EDEN_N76_NATIVE_CPU_SOURCE}" n76_clock_owner_idx)
    if(n76_clock_owner_idx EQUAL -1)
        message(FATAL_ERROR "N76 real native common clock owner is not compiled")
    endif()
    get_target_property(n76_core_sources core SOURCES)
    list(FIND n76_core_sources "${EDEN_N76_NATIVE_JIT_SOURCE}"
         n76_selected_g11_owner_idx)
    if(n76_selected_g11_owner_idx EQUAL -1)
        message(FATAL_ERROR "N76 requires the existing, optimized G11 native A64 owner")
    endif()
    list(FIND n76_core_sources "arm/dynarmic/arm_dynarmic_64.cpp"
         n76_legacy_owner_idx)
    if(NOT n76_legacy_owner_idx EQUAL -1)
        message(FATAL_ERROR "N76 must not compile the unqualified legacy A64 owner")
    endif()
    # Switch 1 selects 19.2 MHz at its original ExeFS handoff, while NS2
    # selects 31.25 MHz only AFTER the full patched-NSO bounds preflight.
    # This keeps malformed NS2 titles from changing the next title's clock;
    # G11 retains the optimized native owner.
    # The dedicated host selector guard verifies the opt-in G11 source bytes.
    # The GPU report-timestamp owner must see the SAME metadata-selected
    # guest generation as the A64/JIT and loader. No global NS2 GPU mode
    # and no compile-time change to NS1's GPU-tick clock domain.
    foreach(n76_target IN ITEMS core common eden-headless video_core)
        target_compile_definitions(${n76_target} PRIVATE EDEN_NS2_GUEST_COUNTER=1)
        target_include_directories(${n76_target} BEFORE PRIVATE
            "${EDEN_N76_CLOCK_ROOT}/include")
    endforeach()
elseif(CMAKE_SYSTEM_NAME STREQUAL "Linux")
    # The canonical Linux runtime executes the same guest architecture.
    # Publish the clock definition through common: inline WallClock methods
    # must have one definition in every linked consumer, not just core.
    set(EDEN_N76_CLOCK_ROOT "${PORT_ROOT}/vendor/encore-active/eden")
    set(EDEN_N76_GUEST_COUNTER_HEADER
        "${EDEN_N76_CLOCK_ROOT}/include/encore/guest_counter_policy.h")
    if(NOT EXISTS "${EDEN_N76_GUEST_COUNTER_HEADER}")
        message(FATAL_ERROR "Missing portable N76 guest counter policy")
    endif()
    configure_file("${EDEN_N76_GUEST_COUNTER_HEADER}"
        "${PORT_BUILD_DIR}/include/encore/guest_counter_policy.h" COPYONLY)
    target_include_directories(common BEFORE PUBLIC "${PORT_BUILD_DIR}/include")
    target_compile_definitions(common PUBLIC EDEN_NS2_GUEST_COUNTER=1)
    foreach(n76_host_target IN ITEMS core eden-headless video_core)
        target_compile_definitions(${n76_host_target} PRIVATE EDEN_NS2_GUEST_COUNTER=1)
        target_include_directories(${n76_host_target} BEFORE PRIVATE "${PORT_BUILD_DIR}/include")
    endforeach()
endif()

option(EDEN_HOST_ASAN "Instrument host emulator code for memory diagnostics" OFF)
if(EDEN_HOST_ASAN)
    if(PS5_NATIVE)
        message(FATAL_ERROR "EDEN_HOST_ASAN is a Linux host diagnostic only")
    endif()
    # Generated guest instructions and custom fiber stacks are not covered.
    foreach(asan_target common core audio_core video_core hid_core eden-pad eden-device-mock eden-headless)
        target_compile_options(${asan_target} PRIVATE -fsanitize=address -g1 -fno-omit-frame-pointer
            -fno-sanitize-address-use-after-scope -fsanitize-address-use-after-return=never)
    endforeach()
    target_link_options(eden-headless PRIVATE -fsanitize=address)
endif()
target_compile_options(eden-headless PRIVATE -Wall -Wextra -Werror -Wno-unused-parameter -fwrapv $<$<COMPILE_LANGUAGE:CXX>:-fno-rtti>)
if(PS5_NATIVE)
    target_compile_options(eden-headless PRIVATE -femulated-tls)
    # One maintained native controller/audio frontend source graph.
    target_compile_definitions(eden-headless PRIVATE EDEN_DEVICE_FRONTEND=0)
endif()

# Consume the frozen, relocatable 4.6 SDK as one complete profile.
option(EDEN_PS5_OPENGL "Use the PS5 EGL/OpenGL frontend" OFF)
if(EDEN_PS5_OPENGL)
    if(NOT PS5_NATIVE OR NOT ENABLE_OPENGL)
        message(FATAL_ERROR "PS5 graphics requires the native OpenGL build")
    endif()
    # Audited PS5 OpenGL source snapshot. It includes SDK 1.0.1 plus the reviewed post-release
    # constant-buffer/alignment and scanout-flush fixes; tools/build-opengl-sdk.sh verifies its
    # source commit and installed manifest before CMake sees it.
    set(gl46 "${PORT_ROOT}/.local/ps5-opengl-sdk-ad2807d")
    set(gl46_commit "ad2807d41cef2681882a9ee0d20808779f74b7cd")
    if(NOT EXISTS "${gl46}/lib/libps5_opengl_core33.a" OR NOT EXISTS "${gl46}/manifest.sha256" OR
       NOT EXISTS "${gl46}/ENCORE_SOURCE_COMMIT")
        message(FATAL_ERROR "Missing audited PS5 OpenGL SDK in ${gl46}; run make prepare")
    endif()
    file(READ "${gl46}/ENCORE_SOURCE_COMMIT" gl46_built_commit)
    string(STRIP "${gl46_built_commit}" gl46_built_commit)
    if(NOT gl46_built_commit STREQUAL gl46_commit)
        message(FATAL_ERROR "Frozen OpenGL source commit changed: ${gl46_built_commit}")
    endif()
    file(SHA256 "${gl46}/manifest.sha256" gl46_manifest_hash)
    set(PS5OpenGL_DIR "${gl46}/lib/cmake/PS5OpenGL" CACHE PATH "Frozen Eden graphics SDK" FORCE)
    find_package(PS5OpenGL CONFIG REQUIRED PATHS "${gl46}/lib/cmake/PS5OpenGL" NO_DEFAULT_PATH NO_CMAKE_FIND_ROOT_PATH)
    target_sources(eden-headless PRIVATE "${EDEN_PORT_DIR}/graphics.cpp")
    # The loading screen's shader as a string for the OpenGL window; the Vulkan HUD pass includes
    # the same two files (vulkan_hud.frag).
    file(READ "${EDEN_PORT_DIR}/loading_wordmark.glsl" loading_wordmark)
    file(READ "${EDEN_PORT_DIR}/loading_scene.glsl" loading_scene)
    set_property(DIRECTORY APPEND PROPERTY CMAKE_CONFIGURE_DEPENDS
        "${EDEN_PORT_DIR}/loading_wordmark.glsl" "${EDEN_PORT_DIR}/loading_scene.glsl")
    write_derived("${PORT_BUILD_DIR}/include/loading_scene_glsl.h"
        "// Generated from loading_wordmark.glsl and loading_scene.glsl.\n#pragma once\ninline constexpr const char* kLoadingSceneGlsl = R\"glsl(\n${loading_wordmark}${loading_scene})glsl\";\n")
    target_compile_definitions(eden-headless PRIVATE EDEN_PS5_OPENGL=1)
    target_link_libraries(eden-headless PRIVATE PS5OpenGL::OpenGL glad)
endif()
    # Launcher UI: its own small OpenGL renderer, mixer and screens (headless/prosperoeden/pe),
    # all gone before a game starts.
    if(PS5_NATIVE)
        set(launcher_dir "${EDEN_PORT_DIR}/prosperoeden")
        # Pinned BSD-licensed libwebp: background one-time encoding and decode.
        # inject.cmake registers the pinned WebP target before the deferred
        # add_eden_headless callback. No subdirectories may be created here.
        if(NOT TARGET webp OR NOT EXISTS "${EDEN_WEBP_ROOT}/CMakeLists.txt")
            message(FATAL_ERROR "Pinned libwebp target was not registered in project(yuzu)")
        endif()
        # The PS5 SDK is x86-64 (Zen 2), where SSE2 is baseline ABI.
        # Our default conservative -mno-sse2 flag breaks libwebp C scalar
        # routines returning doubles: clang reports "SSE2 register return
        # with SSE2 disabled". Restore only SSE2 for the pinned WebP object
        # libraries; keep globally disabled SIMD extensions and the
        # WEBP_ENABLE_SIMD=OFF policy unchanged. These CMake targets own
        # every WebP object linked into eden-headless (including SharpYUV).
        foreach(eden_webp_c_target IN ITEMS
                sharpyuv webpdecode webpdspdecode webputilsdecode
                webpencode webpdsp webputils webp webpdecoder)
            if(NOT TARGET ${eden_webp_c_target})
                message(FATAL_ERROR
                    "Missing pinned WebP ABI target: ${eden_webp_c_target}")
            endif()
            target_compile_options(${eden_webp_c_target} PRIVATE
                $<$<COMPILE_LANGUAGE:C>:-msse2>)
        endforeach()
        target_link_libraries(eden-headless PRIVATE webp)
        target_include_directories(eden-headless PRIVATE "${EDEN_WEBP_ROOT}/src")
        # HDR JXR screenshots use the BSD JPEG XR codec isolated from the
        # maintained, GPL source adapter. NOTHING scans/decodes all images:
        # only EdenServices::wallpaper_path on the selected worker can call it.
        set(EDEN_JXR_ROOT "${PORT_ROOT}/vendor/sources/jxrlib")
        set(EDEN_JXR_ADAPTER "${PORT_ROOT}/vendor/encore-active/jxrlib")
        if(NOT EXISTS "${EDEN_JXR_ROOT}/LICENSE" OR
           NOT EXISTS "${EDEN_JXR_ADAPTER}/jxr_decoder.c" OR
           NOT EXISTS "${EDEN_JXR_ADAPTER}/jxr_decoder.h")
            message(FATAL_ERROR "Reviewed PS5 JPEG XR decoder/adapter missing in pinned vendor")
        endif()
        file(GLOB eden_jxr_library_sources
            "${EDEN_JXR_ROOT}/image/sys/*.c"
            "${EDEN_JXR_ROOT}/image/decode/*.c"
            "${EDEN_JXR_ROOT}/image/encode/*.c"
            "${EDEN_JXR_ROOT}/jxrgluelib/*.c")
        if(eden_jxr_library_sources STREQUAL "")
            message(FATAL_ERROR "JPEG XR vendor codec source selection is empty")
        endif()
        add_library(eden-ps5-jxr STATIC ${eden_jxr_library_sources}
            "${EDEN_JXR_ADAPTER}/jxr_decoder.c")
        target_compile_definitions(eden-ps5-jxr PRIVATE
            __ANSI__ DISABLE_PERF_MEASUREMENT)
        target_include_directories(eden-ps5-jxr
            PUBLIC "${EDEN_JXR_ADAPTER}"
            PRIVATE "${EDEN_JXR_ROOT}"
                    "${EDEN_JXR_ROOT}/common/include"
                    "${EDEN_JXR_ROOT}/image/sys"
                    "${EDEN_JXR_ROOT}/jxrgluelib"
                    "${EDEN_WEBP_ROOT}/src")
        target_compile_options(eden-ps5-jxr PRIVATE
            -include "${EDEN_JXR_ROOT}/jxr_compat.h"
            -femulated-tls -msse2)
        # A static jpeg-xr archive needs the WebP encoder AFTER its own
        # objects on the native linker command; preserve the transitive edge.
        target_link_libraries(eden-ps5-jxr PUBLIC webp)
        target_link_libraries(eden-headless PRIVATE eden-ps5-jxr)
        target_include_directories(eden-headless PRIVATE "${EDEN_JXR_ADAPTER}")
        target_sources(eden-headless PRIVATE
            "${launcher_dir}/runtime_shims.cpp"
            "${launcher_dir}/radio_input.c")
        target_include_directories(eden-headless PRIVATE "${launcher_dir}" "${PORT_ROOT}/third_party")
        # native_app_update.cpp consumes the pinned CA bundle generated by
        # tools/build-headless-native.sh at the configured OpenSSL include root.
        target_include_directories(eden-headless PRIVATE "${OPENSSL_INCLUDE_DIR}")
        if(EDEN_PS5_OPENGL)
            set(launcher_sources
                "${launcher_dir}/frontend.cpp"
                "${launcher_dir}/eden_services.cpp"
                "${launcher_dir}/native_app_update.cpp"
                "${EDEN_PORT_DIR}/update_check/self_update_sha256.c"
                "${launcher_dir}/pe/audio/mixer.cpp"
                "${launcher_dir}/pe/audio/sounds.cpp"
                "${launcher_dir}/pe/audio/wav.cpp"
                "${launcher_dir}/pe/core/strings.cpp"
                "${launcher_dir}/pe/gfx/bidi.cpp"
                "${launcher_dir}/pe/gfx/draw_list.cpp"
                "${launcher_dir}/pe/gfx/font.cpp"
                "${launcher_dir}/pe/gfx/gl_batch.cpp"
                "${launcher_dir}/pe/gfx/gl_program.cpp"
                "${launcher_dir}/pe/gfx/harfbuzz.cpp"
                "${launcher_dir}/pe/gfx/image.cpp"
                "${launcher_dir}/pe/gfx/system_fonts.cpp"
                "${launcher_dir}/pe/platform/audio_out.cpp"
                "${launcher_dir}/pe/platform/display_egl.cpp"
                "${launcher_dir}/pe/ui/browse.cpp"
                "${launcher_dir}/pe/ui/home.cpp"
                "${launcher_dir}/room_directory.cpp"
                "${launcher_dir}/pe/ui/multiplayer.cpp"
                "${launcher_dir}/pe/ui/launcher.cpp"
                "${launcher_dir}/pe/ui/library.cpp"
                "${launcher_dir}/pe/ui/mapping.cpp"
                "${launcher_dir}/pe/ui/settings.cpp"
                "${launcher_dir}/pe/ui/switch_theme.cpp"
                "${launcher_dir}/pe/ui/textures.cpp"
                "${launcher_dir}/pe/ui/widgets.cpp"
                "${EDEN_PORT_DIR}/quick_overlay_font.cpp")
            target_sources(eden-headless PRIVATE ${launcher_sources})
            if(TARGET eden-vulkan-hud-shaders)
                target_include_directories(eden-headless BEFORE PRIVATE "${EDEN_HUD_GENERATED_DIR}")
                add_dependencies(eden-headless eden-vulkan-hud-shaders)
                set_property(SOURCE "${EDEN_PORT_DIR}/quick_overlay_font.cpp"
                    TARGET_DIRECTORY eden-headless APPEND PROPERTY OBJECT_DEPENDS
                    "${EDEN_HUD_MENU_MAP}")
            endif()
            # The launcher calls OpenGL by name (the SDK's headers), not through glad.
            set(launcher_definitions "GL_GLEXT_PROTOTYPES=1")
            if(EXISTS "${EDEN_PORT_DIR}/ryujinx_saves.h")
                list(APPEND launcher_definitions "EDEN_SAVE_IMPORT=1")
            endif()
            set_source_files_properties(${launcher_sources}
                PROPERTIES COMPILE_DEFINITIONS "${launcher_definitions}")
            # Text in the scripts the baked font lacks: the console's own fonts, shaped by HarfBuzz
            # (a pinned source release, tools/deps.json) and drawn through stb_truetype.
            set(harfbuzz_dir "${PORT_ROOT}/.deps/harfbuzz-12.3.2/src")
            if(NOT EXISTS "${harfbuzz_dir}/harfbuzz.cc")
                message(FATAL_ERROR "HarfBuzz is missing (${harfbuzz_dir}): run make deps")
            endif()
            set_source_files_properties(
                "${launcher_dir}/pe/gfx/system_fonts.cpp" "${launcher_dir}/pe/gfx/harfbuzz.cpp"
                PROPERTIES INCLUDE_DIRECTORIES "${harfbuzz_dir};${PORT_ROOT}/tools/launcher/stb")
            # QuickOverlay reuses SystemFonts::shape; the generated slot map is
            # supplied by vulkan.cmake and contains no font bytes.
            set_source_files_properties("${EDEN_PORT_DIR}/quick_overlay_font.cpp"
                PROPERTIES INCLUDE_DIRECTORIES "${harfbuzz_dir};${PORT_ROOT}/tools/launcher/stb")
            # HarfBuzz is not ours to tidy: its warnings are off.
            set_source_files_properties("${launcher_dir}/pe/gfx/harfbuzz.cpp" PROPERTIES COMPILE_OPTIONS "-w")
        else()
            target_sources(eden-headless PRIVATE "${launcher_dir}/frontend_stub.cpp")
        endif()
        target_link_libraries(eden-headless PRIVATE eden-metadata)
    endif()

if(EDEN_PS5_VULKAN)
    # Both backends import the same system module; use the superset facade.
    get_target_property(gl_imports PS5OpenGL::OpenGL INTERFACE_LINK_LIBRARIES)
    list(FILTER gl_imports EXCLUDE REGEX "/libSceAgcDriver[.]so$")
    list(APPEND gl_imports "${PORT_ROOT}/build/stubs/libSceAgcDriver.so")
    set_property(TARGET PS5OpenGL::OpenGL PROPERTY INTERFACE_LINK_LIBRARIES "${gl_imports}")
    target_compile_definitions(eden-headless PRIVATE EDEN_PS5_VULKAN=1)
    if(EDEN_VULKAN_DRIVER STREQUAL "RADV")
        target_compile_definitions(eden-headless PRIVATE EDEN_PS5_RADV=1)
    endif()
    target_include_directories(eden-headless BEFORE PRIVATE "${PORT_BUILD_DIR}/include")
endif()


# Capture reproducible GPU compatibility evidence without changing any
# Maxwell/Fermi instructions or swallowing unsupported feature failures.
include("${CMAKE_CURRENT_LIST_DIR}/gpu_native_observability.cmake")
# No inactive developer-only guest-write bridge is included in the
# single PS5 test/production source graph. Its original source-only tests
# remain as historical evidence until post-store/read ordering is proven.

# Experimental ExeFS bridge must be selected AFTER all Encore-owned source
# substitutions (NCZ/XCZ and the PS5 16-KiB aligned NSO loader).
# The same maintained loader owns ordinary NS1 ExeFS and NS2 extracted
# programs in the ONE PS5 shipping binary. Preserve the audited PS5 NSO
# implementation and baseline kernel dispatcher in release; research-only
# NSO/SVC source replacements are not silently shipped.
set(EDEN_SHARED_NS2_EXEFS OFF)
if(PS5_NATIVE AND EDEN_REVIEWED_DUAL_NPDM)
    set(EDEN_SHARED_NS2_EXEFS ON)
endif()
if(EDEN_SHARED_NS2_EXEFS)
    if(NOT EDEN_REVIEWED_DUAL_NPDM)
        message(FATAL_ERROR "NS2 ExeFS requires the reviewed dual-generation NPDM reader")
    endif()
    set(eden_ns2_loader_origin
        "${PORT_ROOT}/vendor/encore-active/eden/src/core/loader/loader.cpp")
    if(PS5_NATIVE)
        set(eden_ns2_romdir_origin
            "${PORT_ROOT}/vendor/encore-active/eden/src/core/loader/deconstructed_rom_directory.cpp")
    else()
        set(eden_ns2_romdir_origin "loader/deconstructed_rom_directory.cpp")
    endif()
    get_target_property(eden_ns2_exefs_sources core SOURCES)
    foreach(eden_ns2_pair IN ITEMS
            "loader.cpp|${eden_ns2_loader_origin}"
            "deconstructed_rom_directory.cpp|${eden_ns2_romdir_origin}")
        string(REPLACE "|" ";" eden_ns2_parts "${eden_ns2_pair}")
        list(GET eden_ns2_parts 0 eden_ns2_basename)
        list(GET eden_ns2_parts 1 eden_ns2_original)
        list(FIND eden_ns2_exefs_sources "${eden_ns2_original}" eden_ns2_original_idx)
        if(eden_ns2_original_idx EQUAL -1)
            message(FATAL_ERROR "NS2 ExeFS owner changed: ${eden_ns2_original}")
        endif()
        set(eden_ns2_replacement
            "${EDEN_NS2_METADATA_OVERLAY}/core/loader/${eden_ns2_basename}")
        if(NOT EXISTS "${eden_ns2_replacement}")
            message(FATAL_ERROR "Missing NS2 ExeFS source: ${eden_ns2_replacement}")
        endif()
        list(REMOVE_ITEM eden_ns2_exefs_sources "${eden_ns2_original}")
        list(APPEND eden_ns2_exefs_sources "${eden_ns2_replacement}")
    endforeach()
    if(NOT EXISTS "${EDEN_NS2_CORE_HELPERS}/core/loader/deconstructed_rom_directory.h")
        message(FATAL_ERROR "Missing NS2 ExeFS maintained loader header")
    endif()
    # Select a complete maintained native PS5 NSO source, preserving sparse
    # BSS and ZBIC support. Do not accidentally fall back to pinned NSO.
    set_property(TARGET core PROPERTY SOURCES "${eden_ns2_exefs_sources}")
    if(EDEN_SHARED_NS2_EXEFS)
        message(STATUS "Encore unified PS5 ExeFS: NS1/NS2 loader + reviewed NPDM; retain native optimized NSO/SVC")
    endif()

endif()

# The Switch 2 GPU-access memory SVC is a validated kernel admission,
# not a simulated GPU mapping or a successful native submission. A separate
# exact NS2 process PID and memory-profile guard preserves NS1's SVC table.
set(EDEN_SHARED_NS2_GPU_ACCESS_SVC OFF)
if(PS5_NATIVE AND EDEN_REVIEWED_DUAL_NPDM)
    set(EDEN_SHARED_NS2_GPU_ACCESS_SVC ON)
endif()
if(EDEN_SHARED_NS2_GPU_ACCESS_SVC)
    set(EDEN_NS2_GPU_ACCESS_ROOT "${PORT_ROOT}/vendor/encore-active/eden/src")
    set(EDEN_NS2_GPU_ACCESS_SOURCE "${EDEN_NS2_GPU_ACCESS_ROOT}/core/hle/kernel/svc.cpp")
    if(NOT EXISTS "${EDEN_NS2_GPU_ACCESS_SOURCE}" OR
       NOT EXISTS "${EDEN_NS2_GPU_ACCESS_ROOT}/core/hle/kernel/svc_types.h" OR
       NOT EXISTS "${EDEN_NS2_GPU_ACCESS_ROOT}/core/hle/kernel/k_memory_block.h" OR
       NOT EXISTS "${EDEN_NS2_GPU_ACCESS_ROOT}/core/hle/kernel/ns2_gpu_memory_attribute.h" OR
       NOT EXISTS "${EDEN_NS2_CORE_HELPERS}/core/loader/ns2_svc_trace.h")
        message(FATAL_ERROR "Missing validated NS2 GPU-access SVC owner")
    endif()
    get_target_property(eden_ns2_gpu_access_sources core SOURCES)
    list(FIND eden_ns2_gpu_access_sources "hle/kernel/svc.cpp" eden_ns2_gpu_access_index)
    if(eden_ns2_gpu_access_index EQUAL -1)
        message(FATAL_ERROR "NS1 kernel SVC ownership changed: review NS2 GPU-access selector")
    endif()
    list(REMOVE_ITEM eden_ns2_gpu_access_sources "hle/kernel/svc.cpp")
    list(APPEND eden_ns2_gpu_access_sources "${EDEN_NS2_GPU_ACCESS_SOURCE}")
    set_property(TARGET core PROPERTY SOURCES "${eden_ns2_gpu_access_sources}")
    # core is a distinct static target: the launcher's PS5_NATIVE definition
    # does not propagate here. Scope both macros to the one reviewed SVC TU so
    # the shipping witness is compiled, while ns2_svc_trace.h still consults
    # the user's Detailed Logging preference before admitting any sample.
    set_property(SOURCE "${EDEN_NS2_GPU_ACCESS_SOURCE}"
        TARGET_DIRECTORY core APPEND PROPERTY COMPILE_DEFINITIONS
        "PS5_NATIVE=1" "EDEN_NS2_SVC_TRACE=1")
    # All consumers of the kernel's u8 memory attributes must agree on the
    # same 0x20 enum value; otherwise QueryMemory may hide the stored bit.
    # The two maintained headers keep the complete pinned NS1 structures.
    target_include_directories(core BEFORE PUBLIC "${EDEN_NS2_GPU_ACCESS_ROOT}")
    target_include_directories(video_core BEFORE PRIVATE "${EDEN_NS2_GPU_ACCESS_ROOT}")
endif()

# P1.3: Switch 2 uses SVC arbitration type 3 (WaitIfEqual64), including
# the high 32 bits. Select one reviewed kernel owner for both guests when
# native dual-NPDM release is configured. Types 0/1/2 retain the original
# 32-bit compare and alignment semantics; no alternate kernel/worker exists.
set(EDEN_SHARED_NS2_WAIT64 OFF)
if(EDEN_SHARED_NS2_GPU_ACCESS_SVC)
    set(EDEN_SHARED_NS2_WAIT64 ON)
    set(EDEN_NS2_WAIT64_ROOT
        "${PORT_ROOT}/vendor/encore-active/eden/src")
    foreach(eden_ns2_wait_header IN ITEMS
            "core/hle/kernel/k_address_arbiter.h"
            "core/hle/kernel/k_process.h"
            "core/hle/kernel/svc.h")
        if(NOT EXISTS "${EDEN_NS2_WAIT64_ROOT}/${eden_ns2_wait_header}")
            message(FATAL_ERROR "Missing common NS2 64-bit arbiter header: ${eden_ns2_wait_header}")
        endif()
    endforeach()
    get_target_property(eden_wait64_sources core SOURCES)
    foreach(eden_wait64_owner IN ITEMS
            "hle/kernel/k_address_arbiter.cpp"
            "hle/kernel/svc/svc_address_arbiter.cpp")
        # The PS5 guest-threading CMake module has already promoted its
        # reviewed 32-bit HLE source. Replace THAT exact source with the
        # combined Wait64 + validity/overflow owner, never add two owners.
        set(eden_wait64_selected_source "${eden_wait64_owner}")
        list(FIND eden_wait64_sources "${eden_wait64_selected_source}" eden_wait64_index)
        if(eden_wait64_index LESS 0 AND PS5_NATIVE)
            # The maintained threading module has already replaced pinned HLE
            # sources with absolute paths. PORT_ROOT may still contain /headless/..
            # while CMAKE_CURRENT_LIST_DIR in the module is canonical: compare
            # existing source files by real path, never by their spelling.
            get_filename_component(eden_wait64_reviewed_real
                "${PORT_ROOT}/vendor/encore-active/eden/src/core/${eden_wait64_owner}"
                REALPATH)
            foreach(eden_wait64_candidate IN LISTS eden_wait64_sources)
                if(IS_ABSOLUTE "${eden_wait64_candidate}" AND
                   EXISTS "${eden_wait64_candidate}")
                    get_filename_component(eden_wait64_candidate_real
                        "${eden_wait64_candidate}" REALPATH)
                    if(eden_wait64_candidate_real STREQUAL eden_wait64_reviewed_real)
                        set(eden_wait64_selected_source "${eden_wait64_candidate}")
                        list(FIND eden_wait64_sources
                            "${eden_wait64_selected_source}" eden_wait64_index)
                        break()
                    endif()
                endif()
            endforeach()
        endif()
        if(eden_wait64_index LESS 0)
            message(FATAL_ERROR "Missing unified address arbiter owner: ${eden_wait64_owner}")
        endif()
        set(eden_wait64_replacement
            "${EDEN_NS2_WAIT64_ROOT}/core/${eden_wait64_owner}")
        if(NOT EXISTS "${eden_wait64_replacement}")
            message(FATAL_ERROR "Reviewed address arbiter source missing: ${eden_wait64_replacement}")
        endif()
        list(REMOVE_ITEM eden_wait64_sources "${eden_wait64_selected_source}")
        list(APPEND eden_wait64_sources "${eden_wait64_replacement}")
    endforeach()
    set_property(TARGET core PROPERTY SOURCES "${eden_wait64_sources}")
    # Keep class layouts and inline method signatures identical in every
    # consumer; the GPU service may include KProcess through its core ABI.
    target_include_directories(core BEFORE PUBLIC "${EDEN_NS2_WAIT64_ROOT}")
    target_include_directories(video_core BEFORE PRIVATE "${EDEN_NS2_WAIT64_ROOT}")
    message(STATUS "Encore common kernel arbitration: 32-bit legacy + native WaitIfEqual64")
endif()

# N52: the shared PS5 ExeFS loader registers the actual NS2 KProcess PID.
# Admit a guest only if its native kernel Run succeeds; preserve the original
# NS1 Process::Run path when no NS2 PID is registered, without title hacks.
if(PS5_NATIVE AND EDEN_REVIEWED_DUAL_NPDM AND
   EDEN_SHARED_NS2_EXEFS)
    set(EDEN_NS2_NATIVE_PROCESS_SOURCE
        "${PORT_ROOT}/vendor/encore-active/eden/src/core/hle/service/os/process.cpp")
    if(NOT EXISTS "${EDEN_NS2_NATIVE_PROCESS_SOURCE}")
        message(FATAL_ERROR "N52 maintained native Process::Run owner missing")
    endif()
    get_target_property(eden_ns2_process_sources core SOURCES)
    list(FIND eden_ns2_process_sources "hle/service/os/process.cpp" eden_ns2_process_source_idx)
    if(eden_ns2_process_source_idx EQUAL -1)
        message(FATAL_ERROR "N52 original Process::Run owner is not selected")
    endif()
    list(REMOVE_ITEM eden_ns2_process_sources "hle/service/os/process.cpp")
    list(APPEND eden_ns2_process_sources "${EDEN_NS2_NATIVE_PROCESS_SOURCE}")

    # Upstream Eglantine/Lichii dce3adbc: once metadata proves Switch 2,
    # KProcess must count the alias region in its process memory budget.
    # Select a complete source successor rather than mutating the pinned Eden TU.
    set(EDEN_NS2_KPROCESS_SOURCE
        "${PORT_ROOT}/vendor/encore-active/eden/src/core/hle/kernel/k_process.cpp")
    if(NOT EXISTS "${EDEN_NS2_KPROCESS_SOURCE}")
        message(FATAL_ERROR "N52 maintained NS2 KProcess memory-budget owner missing")
    endif()
    list(FIND eden_ns2_process_sources "hle/kernel/k_process.cpp" eden_ns2_kprocess_source_idx)
    if(eden_ns2_kprocess_source_idx EQUAL -1)
        message(FATAL_ERROR "N52 original KProcess owner is not selected")
    endif()
    list(REMOVE_ITEM eden_ns2_process_sources "hle/kernel/k_process.cpp")
    list(APPEND eden_ns2_process_sources "${EDEN_NS2_KPROCESS_SOURCE}")
    # This selected KProcess unit is in the core static target, which does not
    # inherit PS5_NATIVE from eden-headless. Without the source-scoped define,
    # the stack-map and initial-thread receipts compiled under #if PS5_NATIVE
    # disappear from PS5 builds although the source graph check still passes.
    # Keep NS1 and unrelated core units unchanged.
    set_property(SOURCE "${EDEN_NS2_KPROCESS_SOURCE}"
        TARGET_DIRECTORY core APPEND PROPERTY COMPILE_DEFINITIONS "PS5_NATIVE=1")

    set_property(TARGET core PROPERTY SOURCES "${eden_ns2_process_sources}")
    target_compile_definitions(core PRIVATE EDEN_NS2_PROCESS_RUN_GUARD=1)
    target_include_directories(core BEFORE PRIVATE
        "${PORT_ROOT}/vendor/encore-active/eden/src")
elseif(CMAKE_SYSTEM_NAME STREQUAL "Linux")
    # The canonical staged host already owns Process, KProcess and the
    # filesystem controller. Propagate actual NS2 startup rejection and
    # roll back only the failed process, just as on native PS5.
    target_compile_definitions(core PRIVATE EDEN_NS2_PROCESS_RUN_GUARD=1)
endif()

# P0.2: production A64 v8.1-v8.5 promotion for the unified PS5 JIT.
# Vendor #192 is the reviewed Lichii 11aac324 backport on the exact pinned
# Dynarmic parent: LDAPR, LSE/CAS/CASP, PAC/AUT/XPAC/PACGA, authenticated
# branches/loads and the Switch 2 MTE subset. Keep it coupled to the reviewed
# dual-NPDM PS5 product; the old broad experimental A64 build mode stays forbidden.
set(EDEN_SHARED_NS2_A64_V81_V85 OFF)
if(PS5_NATIVE AND EDEN_REVIEWED_DUAL_NPDM)
    set(EDEN_SHARED_NS2_A64_V81_V85 ON)
    # Final owner: the canonical Dynarmic subtree in encore-active. Do not
    # manufacture a second C++/header overlay in the build directory.
    set(EDEN_A64_V81_V85_ACTIVE_ROOT
        "${PORT_ROOT}/vendor/encore-active/eden/src/dynarmic/src")
    include("${CMAKE_CURRENT_LIST_DIR}/shared_a64_ldapr.cmake")
    target_include_directories(dynarmic BEFORE PRIVATE
        "${EDEN_A64_V81_V85_ACTIVE_ROOT}")
    target_compile_definitions(dynarmic PRIVATE EDEN_NS2_A64_V81_V85=1)
    message(STATUS "Encore shared A64: canonical ARMv8.1-v8.5 owners selected directly")
elseif(NOT PS5_NATIVE)
    # The canonical decoder includes the reviewed opcodes on the host as well.
    # Compile their matching implementations, not a second decoder or stub.
    target_compile_definitions(dynarmic PRIVATE EDEN_NS2_A64_V81_V85=1)
endif()

# Unified NS2 six-core kernel owner; each process retains its physical
# affinity and NS1 tick cadence. No DEV or roadmap profile selection.
if(PS5_NATIVE AND EDEN_REVIEWED_DUAL_NPDM)
    set(EDEN_NS2_CPU6_ROOT "${PORT_ROOT}/vendor/encore-active/eden/src")
    foreach(eden_ns2_cpu6_header IN ITEMS
            "core/hardware_properties.h"
            "dynarmic/interface/exclusive_monitor.h")
        if(NOT EXISTS "${EDEN_NS2_CPU6_ROOT}/${eden_ns2_cpu6_header}")
            message(FATAL_ERROR "Missing maintained NS2 6-core header ${eden_ns2_cpu6_header}")
        endif()
    endforeach()
    target_include_directories(core BEFORE PUBLIC "${EDEN_NS2_CPU6_ROOT}")
    target_include_directories(dynarmic BEFORE PUBLIC "${EDEN_NS2_CPU6_ROOT}")
    target_include_directories(eden-headless BEFORE PRIVATE "${EDEN_NS2_CPU6_ROOT}")
    # The R457 unstripped ELF proves an ODR layout mismatch: core constructs
    # KProcess::m_memory at +0x1b0 (6 cores), while AudioOut accesses +0x160
    # (4 cores). Five per-core arrays × two extra 8-byte entries = 0x50.
    # PUBLIC on core is NOT sufficient if another target's own includes put
    # pristine source/eden/src (4-core hardware_properties.h) first.
    # Force the same 6-core definition before each independent consumer's
    # include root, and compile the real header probe in every independent KProcess consumer.
    target_include_directories(audio_core BEFORE PRIVATE "${EDEN_NS2_CPU6_ROOT}")
    target_include_directories(video_core BEFORE PRIVATE "${EDEN_NS2_CPU6_ROOT}")
    # hid_core has independent build units that also call KProcess::GetMemory.
    # It must see the same member offsets as the constructing core target.
    target_include_directories(hid_core BEFORE PRIVATE "${EDEN_NS2_CPU6_ROOT}")
    foreach(eden_cpu6_abi_consumer IN ITEMS core audio_core video_core hid_core)
        target_sources(${eden_cpu6_abi_consumer} PRIVATE
            "${EDEN_PORT_DIR}/ps5_cpu6_abi_probe.cpp")
    endforeach()
    # The original 4-core scheduler table defaults the two added preemption
    # priorities to zero; the original Dynarmic AddTicks divides even NS1
    # cycles by six. Both defects must be fixed before CPU6 can be exercised.
    # Derive three narrow sources from the pinned baseline without forking
    # unrelated scheduler, kernel or JIT code into the native release.
    # N76 must already have selected the current optimized G11 normal/dev
    # JIT. NEVER replace that TU with the legacy Eden arm_dynarmic_64.cpp.
    if(NOT EDEN_SHARED_NS2_GUEST_COUNTER OR
       NOT DEFINED EDEN_N76_NATIVE_JIT_SOURCE OR
       NOT EXISTS "${EDEN_N76_NATIVE_JIT_SOURCE}")
        message(FATAL_ERROR "CPU6 needs the existing N76/G11 native A64 owner")
    endif()
    set(EDEN_CPU6_SOURCE_ROOT "${PORT_ROOT}/vendor/encore-active/eden/src")
    set(EDEN_CPU6_A64_SOURCE "${EDEN_N76_NATIVE_JIT_SOURCE}")
    set(EDEN_CPU6_OUTPUT_ROOT "${PORT_BUILD_DIR}/ns2-cpu6")
    include("${CMAKE_CURRENT_LIST_DIR}/ns2_cpu6_source_bridge.cmake")
    get_target_property(eden_cpu6_core_sources core SOURCES)
    foreach(eden_cpu6_file IN ITEMS
            "hle/kernel/global_scheduler_context.cpp"
            "arm/dynarmic/arm_dynarmic_32.cpp")
        # G11 has already replaced the original A32 translation unit.
        # Consume that exact selected native profile, not the removed relative
        # upstream file. The CPU6 A32 static owner is based on this G11 profile
        # and changes only the per-process six-core tick denominator.
        set(eden_cpu6_selected_source "${eden_cpu6_file}")
        if(eden_cpu6_file STREQUAL "arm/dynarmic/arm_dynarmic_32.cpp")
            set(eden_cpu6_selected_source
                "${EDEN_G11_ROOT}/arm_dynarmic_32_${EDEN_G11_PLATFORM}_${EDEN_G11_PROFILE}.cpp")
            if(NOT PS5_NATIVE OR NOT EXISTS "${eden_cpu6_selected_source}")
                message(FATAL_ERROR "CPU6 requires maintained native G11 A32 source")
            endif()
        endif()
        list(FIND eden_cpu6_core_sources "${eden_cpu6_selected_source}" eden_cpu6_owner_idx)
        if(eden_cpu6_owner_idx EQUAL -1)
            message(FATAL_ERROR "Selected CPU6 scheduler/tick owner changed: ${eden_cpu6_selected_source}")
        endif()
        list(REMOVE_ITEM eden_cpu6_core_sources "${eden_cpu6_selected_source}")
        list(APPEND eden_cpu6_core_sources
            "${EDEN_CPU6_OUTPUT_ROOT}/core/${eden_cpu6_file}")
    endforeach()
    list(FIND eden_cpu6_core_sources
         "${EDEN_N76_NATIVE_JIT_SOURCE}" eden_cpu6_g11_owner_idx)
    if(eden_cpu6_g11_owner_idx EQUAL -1)
        message(FATAL_ERROR "CPU6 must retain selected N76/G11 JIT source")
    endif()
    list(REMOVE_ITEM eden_cpu6_core_sources "${EDEN_N76_NATIVE_JIT_SOURCE}")
    list(APPEND eden_cpu6_core_sources
        "${EDEN_CPU6_OUTPUT_ROOT}/core/arm/dynarmic/arm_dynarmic_64.cpp")
    set_property(TARGET core PROPERTY SOURCES "${eden_cpu6_core_sources}")
endif()

# Shared kernel heap admission for Switch 2: the 39-bit guest virtual heap
# may span 16 GiB, but physical pages stay bounded by the selected guest memory
# layout and the existing sparse PS5 allocator. This does NOT allocate 16 GiB.
# Preserve all other Switch 1 kernel/SVC owners and behavior.
set(EDEN_SHARED_NS2_KERNEL_HEAP OFF)
if(PS5_NATIVE AND EDEN_REVIEWED_DUAL_NPDM)
    set(EDEN_SHARED_NS2_KERNEL_HEAP ON)
endif()
if(EDEN_SHARED_NS2_KERNEL_HEAP)
    set(EDEN_NS2_KERNEL_ROOT "${PORT_ROOT}/vendor/encore-active/eden/src")
    get_target_property(eden_ns2_kernel_sources core SOURCES)
    foreach(eden_ns2_kernel_owner IN ITEMS
            "hle/kernel/k_address_space_info.cpp"
            "hle/kernel/svc/svc_physical_memory.cpp")
        list(FIND eden_ns2_kernel_sources "${eden_ns2_kernel_owner}" eden_ns2_kernel_index)
        if(eden_ns2_kernel_index EQUAL -1)
            message(FATAL_ERROR "NS2 shared kernel owner changed: ${eden_ns2_kernel_owner}")
        endif()
        set(eden_ns2_kernel_overlay
            "${EDEN_NS2_KERNEL_ROOT}/core/${eden_ns2_kernel_owner}")
        if(NOT EXISTS "${eden_ns2_kernel_overlay}")
            message(FATAL_ERROR "Missing reviewed NS2 kernel owner: ${eden_ns2_kernel_overlay}")
        endif()
        list(REMOVE_ITEM eden_ns2_kernel_sources "${eden_ns2_kernel_owner}")
        list(APPEND eden_ns2_kernel_sources "${eden_ns2_kernel_overlay}")
    endforeach()
    set_property(TARGET core PROPERTY SOURCES "${eden_ns2_kernel_sources}")
    message(STATUS "Encore shared NS1/NS2 kernel: extended virtual heap and per-layout heap admission")
endif()

# Shared Switch 2 audio user + virtual device + real Sysmix stream service.
# Select the maintained NS1/NS2 audio sink, retaining all Switch 1 managers.
set(EDEN_SHARED_NS2_AUDIO OFF)
if(PS5_NATIVE AND EDEN_REVIEWED_DUAL_NPDM)
    set(EDEN_SHARED_NS2_AUDIO ON)
endif()
if(EDEN_SHARED_NS2_AUDIO)
    set(EDEN_NS2_AUDIO_ROOT "${PORT_ROOT}/vendor/encore-active/eden/src")
    set(EDEN_NS2_AUDIO_SOURCE "${EDEN_NS2_AUDIO_ROOT}/core/hle/service/audio/audio.cpp")
    if(NOT EXISTS "${EDEN_NS2_AUDIO_SOURCE}" OR
       NOT EXISTS "${EDEN_NS2_AUDIO_ROOT}/core/hle/service/audio/nx2_audio_user_client.h")
        message(FATAL_ERROR "Missing maintained NS2 aud:u owners")
    endif()
    get_target_property(eden_ns2_audio_sources core SOURCES)
    list(FIND eden_ns2_audio_sources "hle/service/audio/audio.cpp" eden_ns2_audio_idx)
    if(eden_ns2_audio_idx EQUAL -1)
        message(FATAL_ERROR "Pinned audio HLE owner changed: review NS2 aud:u selection")
    endif()
    list(REMOVE_ITEM eden_ns2_audio_sources "hle/service/audio/audio.cpp")
    if(NOT EXISTS "${EDEN_NS2_AUDIO_ROOT}/core/hle/service/audio/nx2_sysmix.cpp"
       OR NOT EXISTS "${EDEN_NS2_AUDIO_ROOT}/core/hle/service/audio/nx2_sysmix_user_service.h")
        message(FATAL_ERROR "Missing maintained NS2 Sysmix ring/IPC owners")
    endif()
    list(APPEND eden_ns2_audio_sources
        "${EDEN_NS2_AUDIO_SOURCE}"
        "${EDEN_NS2_AUDIO_ROOT}/core/hle/service/audio/nx2_sysmix.cpp")
    set_property(TARGET core PROPERTY SOURCES "${eden_ns2_audio_sources}")
    target_include_directories(core BEFORE PRIVATE "${EDEN_NS2_AUDIO_ROOT}")
    # The HOS23 NGC backport also advertises stpl:u. Only the selected
    # native NS1/NS2 audio owner may register it in this unified build.
    target_compile_definitions(core PRIVATE EDEN_NATIVE_SHARED_NS2_STPL_OWNER=1)
endif()

# The canonical host audio.cpp also owns Sysmix and stpl:u registration.
# Link the real ring/IPC implementation rather than a host success stub.
# The same exclusive owner contract must apply to the host: HOS 23 NGC
# would otherwise register stpl:u a second time and create a null wait port.
if(NOT PS5_NATIVE)
    target_sources(core PRIVATE
        "${PORT_ROOT}/vendor/encore-active/eden/src/core/hle/service/audio/nx2_sysmix.cpp")
    target_compile_definitions(core PRIVATE EDEN_NATIVE_SHARED_NS2_STPL_OWNER=1)
endif()

# N3b: shared native PS5 applet compatibility, selected by reviewed NPDM.
# Command 320 reads the existing locked screenshot and recording state; it
# does not advertise synthetic success or change the legacy NS1 command IDs.
# Keep the original Encore AM owner as ancestor and the advanced GPU proxy/
# graphics scaling path separate until real IPC/event semantics are proven.
set(EDEN_SHARED_NS2_AM OFF)
if(PS5_NATIVE AND EDEN_REVIEWED_DUAL_NPDM)
    set(EDEN_SHARED_NS2_AM ON)
endif()
if(EDEN_SHARED_NS2_AM)
    if(NOT EDEN_REVIEWED_DUAL_NPDM)
        message(FATAL_ERROR "NS2 AM shared command 320 requires reviewed metadata")
    endif()
    set(EDEN_NS2_AM_ROOT "${PORT_ROOT}/vendor/encore-active/eden/src")
    if(NOT EXISTS "${EDEN_NS2_AM_ROOT}/core/hle/service/am/service/application_functions.cpp"
       OR NOT EXISTS "${PORT_ROOT}/vendor/encore-active/eden/src/core/hle/service/am/service/application_functions.h")
        message(FATAL_ERROR "Missing experimental NS2 AM implementation/header")
    endif()
    get_target_property(eden_ns2_am_sources core SOURCES)
    list(FIND eden_ns2_am_sources "${EDEN_APP_FUNCTION_SOURCE}" eden_ns2_am_idx)
    if(eden_ns2_am_idx EQUAL -1)
        message(FATAL_ERROR "Encore maintained AM owner changed: re-audit NS2 port")
    endif()
    list(REMOVE_ITEM eden_ns2_am_sources "${EDEN_APP_FUNCTION_SOURCE}")
    list(APPEND eden_ns2_am_sources "${EDEN_NS2_AM_ROOT}/core/hle/service/am/service/application_functions.cpp")
    set_property(TARGET core PROPERTY SOURCES "${eden_ns2_am_sources}")
    target_include_directories(core BEFORE PRIVATE "${EDEN_NS2_AM_ROOT}")
endif()

# Switch 2 early SDK services: upstream Eglantine/Lichii and nxnative now
# corroborate the reply contract that the old prototype lacked. Select the
# bounded AM graphics-scale and HID JCMS owners together; do not enable the
# global auto-stub fallback for unrelated NS2 commands.
if(EDEN_SHARED_NS2_AM)
    set(EDEN_NS2_EARLY_HLE_ROOT
        "${PORT_ROOT}/vendor/encore-active/eden/src")
    foreach(eden_ns2_early_hle_relative IN ITEMS
            "hle/service/am/service/application_proxy.cpp"
            "hle/service/am/service/application_proxy_service.cpp"
            "hle/service/hid/hid_server.cpp")
        set(eden_ns2_early_hle_owner
            "${EDEN_NS2_EARLY_HLE_ROOT}/core/${eden_ns2_early_hle_relative}")
        if(NOT EXISTS "${eden_ns2_early_hle_owner}")
            message(FATAL_ERROR "Missing bounded NS2 early-HLE owner: ${eden_ns2_early_hle_relative}")
        endif()
        get_target_property(eden_ns2_early_hle_sources core SOURCES)
        list(FIND eden_ns2_early_hle_sources
            "${eden_ns2_early_hle_relative}" eden_ns2_early_hle_index)
        if(eden_ns2_early_hle_index EQUAL -1)
            message(FATAL_ERROR "Pinned early-HLE owner moved: ${eden_ns2_early_hle_relative}")
        endif()
        list(REMOVE_ITEM eden_ns2_early_hle_sources
            "${eden_ns2_early_hle_relative}")
        list(APPEND eden_ns2_early_hle_sources
            "${eden_ns2_early_hle_owner}")
        set_property(TARGET core PROPERTY SOURCES
            "${eden_ns2_early_hle_sources}")
    endforeach()
    target_include_directories(core BEFORE PRIVATE
        "${EDEN_NS2_EARLY_HLE_ROOT}")
endif()

# Native Switch 2 GPU capabilities IOCTLs, experimental only; original
# Maxwell IOCTL path remains active for all other request IDs.
# The native GPU-characteristics IOCTL owner is additive: it recognizes only
# the new, exact NS2 request IDs and falls back to existing NS1 handlers.
# Keep 4K GMMU/GPFIFO source replacements research-only until per-process
# dispatch is validated on PS5; mixing page sizes would regress FC 27.
set(EDEN_SHARED_NS2_NVDRV_CAPS OFF)
if(PS5_NATIVE AND EDEN_REVIEWED_DUAL_NPDM)
    set(EDEN_SHARED_NS2_NVDRV_CAPS ON)
endif()
if(EDEN_SHARED_NS2_NVDRV_CAPS)
    if(NOT EDEN_REVIEWED_DUAL_NPDM)
        message(FATAL_ERROR "Shared NS2 GPU capabilities need reviewed metadata")
    endif()
    set(EDEN_NS2_NVDRV_ROOT "${PORT_ROOT}/vendor/encore-active/eden/src")
    set(EDEN_NS2_NVDRV_SOURCE
        "${EDEN_NS2_NVDRV_ROOT}/core/hle/service/nvdrv/devices/nvhost_ctrl_gpu.cpp")
    if(NOT EXISTS "${EDEN_NS2_NVDRV_SOURCE}" OR
       NOT EXISTS "${EDEN_NS2_NVDRV_ROOT}/core/hle/service/nvdrv/devices/native_gpu_characteristics.h" OR
       NOT EXISTS "${EDEN_NS2_NVDRV_ROOT}/core/hle/service/nvdrv/devices/native_characteristics_ioctl.h")
        message(FATAL_ERROR "Missing NS2 native NVDRV research sources")
    endif()
    get_target_property(eden_ns2_nvdrv_sources core SOURCES)
    list(FIND eden_ns2_nvdrv_sources
        "hle/service/nvdrv/devices/nvhost_ctrl_gpu.cpp" eden_ns2_nvdrv_idx)
    if(eden_ns2_nvdrv_idx EQUAL -1)
        message(FATAL_ERROR "Pinned NVDRV source owner changed: re-audit NS2 overlay")
    endif()
    list(REMOVE_ITEM eden_ns2_nvdrv_sources
        "hle/service/nvdrv/devices/nvhost_ctrl_gpu.cpp")
    list(APPEND eden_ns2_nvdrv_sources "${EDEN_NS2_NVDRV_SOURCE}")
    set_property(TARGET core PROPERTY SOURCES "${eden_ns2_nvdrv_sources}")
    target_include_directories(core BEFORE PRIVATE "${EDEN_NS2_NVDRV_ROOT}")
    # The one native NVDRV owner handles NS1 Maxwell and NS2 Ampere channels.
    set(EDEN_NS2_NVDRV_AS_ROOT "${PORT_ROOT}/vendor/encore-active/eden/src")
    set(EDEN_NS2_NVDRV_AS_SOURCE
        "${EDEN_NS2_NVDRV_AS_ROOT}/core/hle/service/nvdrv/devices/nvhost_as_gpu.cpp")
    if(NOT EXISTS "${EDEN_NS2_NVDRV_AS_SOURCE}" OR
       NOT EXISTS "${EDEN_NS2_NVDRV_AS_ROOT}/core/hle/service/nvdrv/devices/nvhost_as_gpu.h")
        message(FATAL_ERROR "Missing NS2 native 4K GPU address-space overlay")
    endif()
    list(FIND eden_ns2_nvdrv_sources
        "hle/service/nvdrv/devices/nvhost_as_gpu.cpp" eden_ns2_as_idx)
    if(eden_ns2_as_idx EQUAL -1)
        message(FATAL_ERROR "Pinned NVDRV AS owner changed: re-audit NS2 overlay")
    endif()
    list(REMOVE_ITEM eden_ns2_nvdrv_sources
        "hle/service/nvdrv/devices/nvhost_as_gpu.cpp")
    list(APPEND eden_ns2_nvdrv_sources "${EDEN_NS2_NVDRV_AS_SOURCE}")
    # Native GPFIFO/CMDDMA adapter: never replace the shipping source owner.
    set(EDEN_NS2_NVDRV_GPU_ROOT "${PORT_ROOT}/vendor/encore-active/eden/src")
    set(EDEN_NS2_NVDRV_GPU_SOURCE
        "${EDEN_NS2_NVDRV_GPU_ROOT}/core/hle/service/nvdrv/devices/nvhost_gpu.cpp")
    if(NOT EXISTS "${EDEN_NS2_NVDRV_GPU_SOURCE}" OR
       NOT EXISTS "${EDEN_NS2_NVDRV_GPU_ROOT}/core/hle/service/nvdrv/devices/nvhost_gpu.h")
        message(FATAL_ERROR "Missing NS2 native GPU channel adapter")
    endif()
    list(FIND eden_ns2_nvdrv_sources
        "hle/service/nvdrv/devices/nvhost_gpu.cpp" eden_ns2_gpu_idx)
    if(eden_ns2_gpu_idx EQUAL -1)
        message(FATAL_ERROR "Pinned NVDRV GPU channel source changed: re-audit overlay")
    endif()
    list(REMOVE_ITEM eden_ns2_nvdrv_sources
        "hle/service/nvdrv/devices/nvhost_gpu.cpp")
    list(APPEND eden_ns2_nvdrv_sources "${EDEN_NS2_NVDRV_GPU_SOURCE}")
    set_property(TARGET core PROPERTY SOURCES "${eden_ns2_nvdrv_sources}")
    target_include_directories(core BEFORE PRIVATE "${EDEN_NS2_NVDRV_GPU_ROOT}" "${EDEN_NS2_NVDRV_ROOT}" "${EDEN_NS2_NVDRV_AS_ROOT}")
    # Native DMA dispatch: upstream Ampere class 0xc7b5 uses
    # the same DMA engine methods, authenticated by live process generation.
    # Do not replace the shipping NS1 puller or alias Ampere 3D/compute.
    set(EDEN_NS2_NATIVE_GPU_PULLER
        "${PORT_ROOT}/vendor/encore-active/eden/src/video_core/engines/puller.cpp")
    if(NOT EXISTS "${EDEN_NS2_NATIVE_GPU_PULLER}" OR
       NOT EXISTS "${EDEN_NS2_NVDRV_GPU_ROOT}/core/hle/service/nvdrv/devices/native_gpu_channel_registry.h")
        message(FATAL_ERROR "Missing native NS2 DMA channel ownership or puller")
    endif()
    get_target_property(eden_ns2_dispatch_sources video_core SOURCES)
    # G20 already replaced Eden's relative engines/puller.cpp with the
    # versioned Encore normal/dev GPU command processor. The research NS2
    # overlay must replace THAT exact owner, never append a second Puller.
    if(NOT DEFINED EDEN_MAINTAINED_GPU_PULLER OR
       NOT EXISTS "${EDEN_MAINTAINED_GPU_PULLER}")
        message(FATAL_ERROR "Missing G20 maintained GPU puller selected before NS2")
    endif()
    list(FIND eden_ns2_dispatch_sources "${EDEN_MAINTAINED_GPU_PULLER}" eden_ns2_puller_idx)
    if(eden_ns2_puller_idx EQUAL -1)
        message(FATAL_ERROR "Pinned G20 GPU puller changed; re-audit native Ampere dispatch")
    endif()
    list(REMOVE_ITEM eden_ns2_dispatch_sources "${EDEN_MAINTAINED_GPU_PULLER}")
    list(APPEND eden_ns2_dispatch_sources "${EDEN_NS2_NATIVE_GPU_PULLER}")
    set_property(TARGET video_core PROPERTY SOURCES "${eden_ns2_dispatch_sources}")
    # P2.7: native semaphore parking must use exactly one scheduler implementation
    # and one set of ABI-matched Puller/DmaPusher/Scheduler declarations.
    set(EDEN_NS2_GPFIFO_ROOT
        "${PORT_ROOT}/vendor/encore-active/eden/src")
    set(EDEN_NS2_GPFIFO_SCHEDULER
        "${EDEN_NS2_GPFIFO_ROOT}/video_core/control/scheduler.cpp")
    set(EDEN_NS2_GPFIFO_CHANNEL_STATE
        "${EDEN_NS2_GPFIFO_ROOT}/video_core/control/channel_state.cpp")
    foreach(EDEN_NS2_GPFIFO_OWNER IN ITEMS
        "${EDEN_NS2_GPFIFO_ROOT}/video_core/dma_pusher.h"
        "${EDEN_NS2_GPFIFO_ROOT}/video_core/control/scheduler.h"
        "${EDEN_NS2_GPFIFO_SCHEDULER}"
        "${EDEN_NS2_GPFIFO_CHANNEL_STATE}")
        if(NOT EXISTS "${EDEN_NS2_GPFIFO_OWNER}")
            message(FATAL_ERROR "Missing maintained native GPFIFO suspend/resume owner")
        endif()
    endforeach()
    get_target_property(eden_ns2_sched_sources video_core SOURCES)
    list(FIND eden_ns2_sched_sources "control/scheduler.cpp" eden_ns2_sched_idx)
    if(eden_ns2_sched_idx EQUAL -1)
        message(FATAL_ERROR "Pinned GPFIFO scheduler owner moved; requalify")
    endif()
    list(REMOVE_ITEM eden_ns2_sched_sources "control/scheduler.cpp")
    list(APPEND eden_ns2_sched_sources "${EDEN_NS2_GPFIFO_SCHEDULER}")
    list(FIND eden_ns2_sched_sources "control/channel_state.cpp" eden_ns2_channel_state_idx)
    if(eden_ns2_channel_state_idx EQUAL -1)
        message(FATAL_ERROR "Pinned GPFIFO channel_state owner moved; requalify NVK default bindings")
    endif()
    list(REMOVE_ITEM eden_ns2_sched_sources "control/channel_state.cpp")
    list(APPEND eden_ns2_sched_sources "${EDEN_NS2_GPFIFO_CHANNEL_STATE}")
    set_property(TARGET video_core PROPERTY SOURCES "${eden_ns2_sched_sources}")
    # PS5_NATIVE is not a transitive preprocessor definition. Ensure the
    # selected DMA TU actually compiles its native resume/GPFIFO cursor
    # code, including the non-Vulkan PS5 path; do not define it for core.
    set_property(SOURCE "${EDEN_MAINTAINED_GPU_DMA}"
        TARGET_DIRECTORY video_core APPEND PROPERTY COMPILE_DEFINITIONS "PS5_NATIVE=1")
    # Research-only header and .cpp must be the SAME Puller class to keep
    # DmaPusher ABI consistent in every video_core translation unit.
    set(EDEN_NS2_GPU_DISPATCH_ROOT
        "${PORT_ROOT}/vendor/encore-active/eden/src")
    if(NOT EXISTS "${EDEN_NS2_GPU_DISPATCH_ROOT}/video_core/engines/puller.h" OR
       NOT EXISTS "${EDEN_NS2_GPU_DISPATCH_ROOT}/video_core/native_ampere_macro_state.h" OR
       NOT EXISTS "${EDEN_NS2_GPU_DISPATCH_ROOT}/video_core/macro_turing.h")
        message(FATAL_ERROR "Missing isolated Ampere MME/puller dispatch headers")
    endif()
    target_include_directories(video_core BEFORE PRIVATE
        "${EDEN_NS2_GPU_DISPATCH_ROOT}"
        "${EDEN_NS2_NVDRV_GPU_ROOT}" "${EDEN_NS2_NVDRV_ROOT}")
    # Core stores ChannelState payloads containing DmaPusher by value.
    # Do not permit a split Puller/DmaPusher ABI between core and video_core.
    target_include_directories(core BEFORE PRIVATE
        "${EDEN_NS2_GPU_DISPATCH_ROOT}")
    # Native admission follows the actual channel/process registration.
    # Unregistered NS1 Maxwell commands retain the original DMA path.
endif()

# Native GPU session HLE and bounded worker transport: one process-scoped
# runtime for both console generations, selected by actual guest identity.
# Use the already selected real GPU-access SVC kernel owner (SVC 0x80), not
# the old trace-only duplicate SVC source.
if(PS5_NATIVE AND EDEN_REVIEWED_DUAL_NPDM)
    if(NOT DEFINED EDEN_NS2_NVDRV_GPU_SOURCE OR
       NOT EXISTS "${EDEN_NS2_NVDRV_GPU_SOURCE}" OR
       NOT EDEN_SHARED_NS2_GPU_ACCESS_SVC)
        message(FATAL_ERROR "Native GPU session requires unified NVDRV and SVC 0x80 owners")
    endif()
    set(EDEN_NS2_GPU_SESSION_ROOT "${PORT_ROOT}/vendor/encore-active/eden/src")
    set(EDEN_NS2_GPU_SESSION_SOURCE
        "${EDEN_NS2_GPU_SESSION_ROOT}/core/hle/service/am/service/gpu_session.cpp")
    set(EDEN_NS2_GPU_WORKER_SOURCE
        "${EDEN_NS2_GPU_SESSION_ROOT}/core/hle/service/am/service/gpu_worker.cpp")
    set(EDEN_NS2_GPU_SHARED_SOURCE
        "${EDEN_NS2_GPU_SESSION_ROOT}/core/hle/service/am/service/gpu_worker_shared.cpp")
    if(NOT EXISTS "${EDEN_NS2_GPU_SESSION_SOURCE}" OR
       NOT EXISTS "${EDEN_NS2_GPU_WORKER_SOURCE}" OR
       NOT EXISTS "${EDEN_NS2_GPU_SHARED_SOURCE}" OR
       NOT EXISTS "${EDEN_NS2_GPU_SESSION_ROOT}/core/hle/service/am/service/gpu_worker.h" OR
       NOT EXISTS "${EDEN_NS2_GPU_SESSION_ROOT}/core/hle/service/am/service/gpu_session.h" OR
       NOT EXISTS "${PORT_ROOT}/vendor/encore-active/eden/src/core/hle/service/am/service/gpu_session_protocol.h")
        message(FATAL_ERROR "Missing maintained NS2 GPU session source/protocol")
    endif()
    target_sources(core PRIVATE "${EDEN_NS2_GPU_SESSION_SOURCE}"
        "${EDEN_NS2_GPU_WORKER_SOURCE}" "${EDEN_NS2_GPU_SHARED_SOURCE}")
    # gpu_session.cpp owns the bounded parent TIPC command admission receipt.
    # Core is not globally PS5_NATIVE, so without this source-local definition
    # a native package cannot distinguish GPU-session progress from a generic
    # SVC 0x21 SendSyncRequest. This changes observability only, not handlers.
    set_property(SOURCE "${EDEN_NS2_GPU_SESSION_SOURCE}"
        TARGET_DIRECTORY core APPEND PROPERTY COMPILE_DEFINITIONS "PS5_NATIVE=1")
    # The selected worker owns native-only, bounded GPU command/failure
    # receipts. Core is not globally PS5_NATIVE: without a TU-local flag
    # these blocks disappear from the actual PS5 binary (R457 2b0975f7).
    set_property(SOURCE "${EDEN_NS2_GPU_WORKER_SOURCE}"
        TARGET_DIRECTORY core APPEND PROPERTY COMPILE_DEFINITIONS "PS5_NATIVE=1")
    target_include_directories(core BEFORE PRIVATE
        "${EDEN_NS2_GPU_SESSION_ROOT}"
        "${PORT_ROOT}/vendor/encore-active/eden/src")
endif()

# The canonical host NVDRV AS owner shares the real GSV VM lifetime code,
# including its destructor/unbind path. Share real GSV session owners on Linux.
if(NOT PS5_NATIVE)
    set(EDEN_HOST_GPU_SHARED_SOURCE
        "${PORT_ROOT}/vendor/encore-active/eden/src/core/hle/service/am/service/gpu_worker_shared.cpp")
    if(NOT EXISTS "${EDEN_HOST_GPU_SHARED_SOURCE}")
        message(FATAL_ERROR "Missing maintained host GPU shared lifetime owner")
    endif()
    target_sources(core PRIVATE "${EDEN_HOST_GPU_SHARED_SOURCE}")
    # Linux qualification uses the maintained NS2 graphics IPC owners.
    # Keep console-specific retirement and device code behind PS5_NATIVE;
    # only the SelfController session entry needs a host capability define.
    set(EDEN_HOST_GSV_ROOT "${PORT_ROOT}/vendor/encore-active/eden/src")
    set(eden_host_gsv_sources
        "${EDEN_HOST_GSV_ROOT}/core/hle/service/am/service/graphics_supervisor.cpp"
        "${EDEN_HOST_GSV_ROOT}/core/hle/service/am/service/gpu_session.cpp"
        "${EDEN_HOST_GSV_ROOT}/core/hle/service/am/service/gpu_worker.cpp"
        "${EDEN_HOST_GSV_ROOT}/core/hle/service/am/service/graphics_video_decoder_session.cpp")
    set(eden_host_gsv_video_source
        "${EDEN_HOST_GSV_ROOT}/video_core/host1x/nx2_video_decoder.cpp")
    foreach(eden_host_gsv_source IN LISTS eden_host_gsv_sources eden_host_gsv_video_source)
        if(NOT EXISTS "${eden_host_gsv_source}")
            message(FATAL_ERROR "Missing maintained Linux GSV owner: ${eden_host_gsv_source}")
        endif()
    endforeach()
    get_target_property(eden_host_core_sources core SOURCES)
    if(NOT "hle/service/am/service/self_controller.cpp" IN_LIST eden_host_core_sources)
        message(FATAL_ERROR "Canonical Linux SelfController owner changed")
    endif()
    get_target_property(eden_host_core_dir core SOURCE_DIR)
    if(NOT "hle/service/service.cpp" IN_LIST eden_host_core_sources)
        message(FATAL_ERROR "Canonical Linux IPC reply owner changed")
    endif()
    set_property(SOURCE
        "${eden_host_core_dir}/hle/service/am/service/self_controller.cpp"
        "${eden_host_core_dir}/hle/service/service.cpp"
        TARGET_DIRECTORY core APPEND PROPERTY COMPILE_DEFINITIONS "EDEN_HOST_GSV=1")
    target_sources(core PRIVATE ${eden_host_gsv_sources})
    target_sources(video_core PRIVATE "${eden_host_gsv_video_source}")
    # Canonical platform_service_manager.cpp uses the real shared font merger.
    set(EDEN_HOST_FONT_MERGE_SOURCE
        "${PORT_ROOT}/vendor/encore-active/eden/src/core/hle/service/ns/font_merge.cpp")
    if(NOT EXISTS "${EDEN_HOST_FONT_MERGE_SOURCE}")
        message(FATAL_ERROR "Missing canonical host font merger")
    endif()
    target_sources(core PRIVATE "${EDEN_HOST_FONT_MERGE_SOURCE}")
endif()

# Shared NS1/NS2 host video decoder: the native NS2 codec path reuses the
# already linked Eden FFmpeg video_core owner. No per-title backend selection.
# Unsupported elementary streams fail at codec construction, never acknowledge
# a decoded image when no decoder exists.
if(PS5_NATIVE AND EDEN_REVIEWED_DUAL_NPDM)
    set(EDEN_SHARED_NATIVE_VIDEO_CODEC_ROOT
        "${PORT_ROOT}/vendor/encore-active/eden/src")
    foreach(eden_native_video_codec_file
        "${EDEN_SHARED_NATIVE_VIDEO_CODEC_ROOT}/video_core/host1x/h264_packet.h"
        "${EDEN_SHARED_NATIVE_VIDEO_CODEC_ROOT}/video_core/host1x/nx2_video_decoder.h"
        "${EDEN_SHARED_NATIVE_VIDEO_CODEC_ROOT}/video_core/host1x/nx2_video_decoder.cpp")
        if(NOT EXISTS "${eden_native_video_codec_file}")
            message(FATAL_ERROR "Missing maintained NS2 video decoder owner: ${eden_native_video_codec_file}")
        endif()
    endforeach()
    target_sources(video_core PRIVATE
        "${EDEN_SHARED_NATIVE_VIDEO_CODEC_ROOT}/video_core/host1x/nx2_video_decoder.cpp")
    target_include_directories(video_core BEFORE PRIVATE
        "${EDEN_SHARED_NATIVE_VIDEO_CODEC_ROOT}")
    target_include_directories(core BEFORE PRIVATE
        "${EDEN_SHARED_NATIVE_VIDEO_CODEC_ROOT}")
    set(EDEN_SHARED_NATIVE_VIDEO_SESSION_SOURCE
        "${EDEN_SHARED_NATIVE_VIDEO_CODEC_ROOT}/core/hle/service/am/service/graphics_video_decoder_session.cpp")
    if(NOT EXISTS "${EDEN_SHARED_NATIVE_VIDEO_SESSION_SOURCE}" OR
       NOT EXISTS "${EDEN_SHARED_NATIVE_VIDEO_CODEC_ROOT}/core/hle/service/am/service/graphics_video_decoder_session.h" OR
       NOT EXISTS "${EDEN_SHARED_NATIVE_VIDEO_CODEC_ROOT}/core/hle/service/am/service/native_video_eos.h" OR
       NOT EXISTS "${EDEN_SHARED_NATIVE_VIDEO_CODEC_ROOT}/core/hle/service/am/service/native_video_work_buffer.h" OR
       NOT EXISTS "${EDEN_SHARED_NATIVE_VIDEO_CODEC_ROOT}/core/hle/service/am/service/native_video_ready_state.h" OR
       NOT EXISTS "${EDEN_SHARED_NATIVE_VIDEO_CODEC_ROOT}/core/hle/service/am/service/native_video_completion.h")
        message(FATAL_ERROR "Missing maintained NS2 video IPC session owner")
    endif()
    target_sources(core PRIVATE "${EDEN_SHARED_NATIVE_VIDEO_SESSION_SOURCE}")
endif()

# Unified native GraphicsSupervisor / SelfController IPC and VI2 cadence.
# NS1 service behaviour remains selected by the guest's registered process.
if(PS5_NATIVE AND EDEN_REVIEWED_DUAL_NPDM)
    if(NOT EDEN_SHARED_NS2_AM)
        message(FATAL_ERROR "Native GraphicsSupervisor requires the shared AM owner")
    endif()
    set(EDEN_NS2_SUPERVISOR_ROOT "${PORT_ROOT}/vendor/encore-active/eden/src")
    set(EDEN_NS2_SELF_ROOT "${PORT_ROOT}/vendor/encore-active/eden/src")
    foreach(eden_ns2_supervisor_file
        "${EDEN_NS2_SUPERVISOR_ROOT}/core/hle/service/am/service/graphics_supervisor.h"
        "${EDEN_NS2_SUPERVISOR_ROOT}/core/hle/service/am/service/graphics_supervisor.cpp"
        "${EDEN_NS2_SELF_ROOT}/core/hle/service/am/service/self_controller.h"
        "${EDEN_NS2_SELF_ROOT}/core/hle/service/am/service/self_controller.cpp")
        if(NOT EXISTS "${eden_ns2_supervisor_file}")
            message(FATAL_ERROR "Missing NS2 supervisor owner: ${eden_ns2_supervisor_file}")
        endif()
    endforeach()
    get_target_property(eden_ns2_supervisor_sources core SOURCES)
    list(FIND eden_ns2_supervisor_sources
        "hle/service/am/service/self_controller.cpp" eden_ns2_self_idx)
    if(eden_ns2_self_idx EQUAL -1)
        message(FATAL_ERROR "Pinned SelfController owner changed: re-audit NS2 bridge")
    endif()
    list(REMOVE_ITEM eden_ns2_supervisor_sources
        "hle/service/am/service/self_controller.cpp")
    list(APPEND eden_ns2_supervisor_sources
        "${EDEN_NS2_SELF_ROOT}/core/hle/service/am/service/self_controller.cpp"
        "${EDEN_NS2_SUPERVISOR_ROOT}/core/hle/service/am/service/graphics_supervisor.cpp")
    set_property(TARGET core PROPERTY SOURCES "${eden_ns2_supervisor_sources}")
    # The native core target does not define PS5_NATIVE for every source.
    # This exact compiled GSV/VI2/syncpoint TU already contains bounded
    # PS5-only IPC command/rejection witnesses; without this local define
    # they are silently absent even when Detailed Logging is enabled.
    # No handler, session, GPU queue or reply semantics are changed.
    set_property(SOURCE
        "${EDEN_NS2_SUPERVISOR_ROOT}/core/hle/service/am/service/graphics_supervisor.cpp"
        TARGET_DIRECTORY core APPEND PROPERTY COMPILE_DEFINITIONS "PS5_NATIVE=1")
    target_include_directories(core BEFORE PRIVATE
        "${EDEN_NS2_SELF_ROOT}" "${EDEN_NS2_SUPERVISOR_ROOT}")

    # GSV 1402 creates an initialized process-bound NVDRV child. The pinned
    # Eden snapshot predates NVDRV::InitializeForProcess; the tested vendor
    # source/header pair adds exactly this method without changing class layout
    # or the NS1 NVDRV initialization path. Select BOTH owners in the single
    # native PS5 binary, never just the GSV caller.
    set(EDEN_NS2_NVDRV_SESSION_ROOT
        "${PORT_ROOT}/vendor/encore-active/eden/src/core/hle/service/nvdrv")
    set(EDEN_NS2_NVDRV_SESSION_HEADER
        "${EDEN_NS2_NVDRV_SESSION_ROOT}/nvdrv_interface.h")
    set(EDEN_NS2_NVDRV_SESSION_SOURCE
        "${EDEN_NS2_NVDRV_SESSION_ROOT}/nvdrv_interface.cpp")
    if(NOT EXISTS "${EDEN_NS2_NVDRV_SESSION_HEADER}" OR
       NOT EXISTS "${EDEN_NS2_NVDRV_SESSION_SOURCE}")
        message(FATAL_ERROR "Missing matching NS2 NVDRV process-session owners")
    endif()
    set(EDEN_NS2_NVDRV_SESSION_INCLUDE
        "${PORT_BUILD_DIR}/nvdrv-session/include")
    configure_file("${EDEN_NS2_NVDRV_SESSION_HEADER}"
        "${EDEN_NS2_NVDRV_SESSION_INCLUDE}/core/hle/service/nvdrv/nvdrv_interface.h" COPYONLY)
    get_target_property(eden_ns2_nvdrv_session_sources core SOURCES)
    list(FIND eden_ns2_nvdrv_session_sources
        "hle/service/nvdrv/nvdrv_interface.cpp" eden_ns2_nvdrv_session_original)
    if(eden_ns2_nvdrv_session_original EQUAL -1)
        message(FATAL_ERROR "Pinned NVDRV process-session source changed: re-audit GSV 1402")
    endif()
    list(REMOVE_ITEM eden_ns2_nvdrv_session_sources
        "hle/service/nvdrv/nvdrv_interface.cpp")
    list(APPEND eden_ns2_nvdrv_session_sources
        "${EDEN_NS2_NVDRV_SESSION_SOURCE}")
    # The unified Module owner is tracked in the exact selected vendor tree.
    # A restored upstream scratch archive may retain its old empty destructor.
    # Select the complete matching source/header directly, like NVDRV above.
    set(EDEN_NATIVE_NVDRV_MODULE_SOURCE "${EDEN_NS2_NVDRV_SESSION_ROOT}/nvdrv.cpp")
    set(EDEN_NATIVE_NVDRV_MODULE_HEADER "${EDEN_NS2_NVDRV_SESSION_ROOT}/nvdrv.h")
    if(NOT EXISTS "${EDEN_NATIVE_NVDRV_MODULE_SOURCE}" OR
       NOT EXISTS "${EDEN_NATIVE_NVDRV_MODULE_HEADER}")
        message(FATAL_ERROR "Missing native NVDRV Module lifetime owner")
    endif()
    list(FIND eden_ns2_nvdrv_session_sources
        "hle/service/nvdrv/nvdrv.cpp" eden_native_nvdrv_module_index)
    if(eden_native_nvdrv_module_index EQUAL -1)
        message(FATAL_ERROR "Pinned NVDRV Module owner changed")
    endif()
    list(REMOVE_ITEM eden_ns2_nvdrv_session_sources "hle/service/nvdrv/nvdrv.cpp")
    list(APPEND eden_ns2_nvdrv_session_sources "${EDEN_NATIVE_NVDRV_MODULE_SOURCE}")
    configure_file("${EDEN_NATIVE_NVDRV_MODULE_HEADER}"
        "${EDEN_NS2_NVDRV_SESSION_INCLUDE}/core/hle/service/nvdrv/nvdrv.h" COPYONLY)
    set_property(TARGET core PROPERTY SOURCES "${eden_ns2_nvdrv_session_sources}")
    target_include_directories(core BEFORE PRIVATE "${EDEN_NS2_NVDRV_SESSION_INCLUDE}")
    # configure_file() already registers its input header for CMake reruns;
    # core SOURCES tracks the paired .cpp. Do not also append these same
    # paths to CMAKE_CONFIGURE_DEPENDS: the native Ninja regeneration edge
    # otherwise declares nvdrv_interface.h twice as one phony output.
endif()

# Native NS2 built-in font protocol (Lichii NX2 blocker #36).
# The maintained owner preserves legacy pl:u commands 0..6 and adds the
# Switch 2 2000/2010/2020/2100 contract. Replace the one Eden owner; never
# append a second IPlatformServiceManager implementation.
if(PS5_NATIVE AND EDEN_REVIEWED_DUAL_NPDM)
    set(EDEN_NS2_FONT_SERVICE_ROOT
        "${PORT_ROOT}/vendor/encore-active/eden/src")
    foreach(eden_ns2_font_file
        "${EDEN_NS2_FONT_SERVICE_ROOT}/core/hle/service/ns/platform_service_manager.cpp"
        "${EDEN_NS2_FONT_SERVICE_ROOT}/core/hle/service/ns/platform_service_manager.h"
        "${EDEN_NS2_FONT_SERVICE_ROOT}/core/hle/service/ns/font_merge.cpp"
        "${EDEN_NS2_FONT_SERVICE_ROOT}/core/hle/service/ns/font_merge.h")
        if(NOT EXISTS "${eden_ns2_font_file}")
            message(FATAL_ERROR "Missing maintained NS2 font-service owner: ${eden_ns2_font_file}")
        endif()
    endforeach()
    get_target_property(eden_ns2_font_sources core SOURCES)
    list(FIND eden_ns2_font_sources
        "hle/service/ns/platform_service_manager.cpp" eden_ns2_font_idx)
    if(eden_ns2_font_idx EQUAL -1)
        message(FATAL_ERROR "Pinned pl:u owner changed: re-audit NS2 font bridge")
    endif()
    list(REMOVE_ITEM eden_ns2_font_sources
        "hle/service/ns/platform_service_manager.cpp")
    list(APPEND eden_ns2_font_sources
        "${EDEN_NS2_FONT_SERVICE_ROOT}/core/hle/service/ns/platform_service_manager.cpp"
        "${EDEN_NS2_FONT_SERVICE_ROOT}/core/hle/service/ns/font_merge.cpp")
    set_property(TARGET core PROPERTY SOURCES "${eden_ns2_font_sources}")
    target_include_directories(core BEFORE PRIVATE "${EDEN_NS2_FONT_SERVICE_ROOT}")
endif()

# P0.2: Compile the same native Ampere-to-Maxwell frontend in the ONE
# qualified native release source graph. Shader execution is still routed
# exclusively by the separate GPU session/renderer owner: compiling these
# units does not make a Switch 1 shader enter the Ampere translator.
# Guest process and channel identity selects Maxwell or Ampere at runtime.
set(EDEN_SHARED_NS2_AMPERE_CORE OFF)
if(PS5_NATIVE AND
   EDEN_REVIEWED_DUAL_NPDM AND EDEN_PS5_VULKAN)
    set(EDEN_SHARED_NS2_AMPERE_CORE ON)
endif()
if(EDEN_SHARED_NS2_AMPERE_CORE)
    if(NOT EDEN_REVIEWED_DUAL_NPDM)
        message(FATAL_ERROR "NS2 Ampere ISA requires reviewed native NPDM")
    endif()
    # The alternative shader-resource BufferCache header is still a divergent
    # class definition and is NOT ABI-safe as a header-only override. The PS5
    # build above already selects one maintained shared BufferCache ABI; Lichii
    # 15dd980 widens that selected ABI to 32 storage slots uniformly. Keep only
    # the reviewed Generic31 shader header from this alternate include tree.
    set(EDEN_NS2_SHADER_RESOURCE_ROOT
        "${PORT_ROOT}/vendor/encore-active/eden/src")
    if(NOT EXISTS "${EDEN_NS2_SHADER_RESOURCE_ROOT}/shader_recompiler/frontend/ir/attribute.h" OR
       NOT EXISTS "${EDEN_NS2_SHADER_RESOURCE_ROOT}/video_core/buffer_cache/buffer_cache_base.h")
        message(FATAL_ERROR "Missing native NS2 shader/texture resource headers")
    endif()
    # The generic31 Y/Z/W classifier is a pure, shared IR fix. Copy
    # only this reviewed header into the common build include tree;
    # do not silently replace the BufferCache layout or methods.
    file(MAKE_DIRECTORY "${PORT_BUILD_DIR}/include/shader_recompiler/frontend/ir")
    configure_file(
        "${EDEN_NS2_SHADER_RESOURCE_ROOT}/shader_recompiler/frontend/ir/attribute.h"
        "${PORT_BUILD_DIR}/include/shader_recompiler/frontend/ir/attribute.h" COPYONLY)
    target_include_directories(shader_recompiler BEFORE PRIVATE "${PORT_BUILD_DIR}/include")
    target_include_directories(video_core BEFORE PRIVATE "${PORT_BUILD_DIR}/include")
    target_include_directories(core BEFORE PRIVATE "${PORT_BUILD_DIR}/include")
    set(EDEN_NS2_AMPERE_ROOT "${PORT_ROOT}/vendor/encore-active/eden/src")

    # P0 first-frame root-table owner: keep the maintained Maxwell3D header
    # and translation unit as one ABI. The active BufferCache reads
    # Maxwell3D::root_tables, so compiling the frozen TU beside the active
    # header would silently leave 0x504/0x508 unhandled.
    set(EDEN_NS2_MAXWELL3D_SOURCE
        "${EDEN_NS2_AMPERE_ROOT}/video_core/engines/maxwell_3d.cpp")
    set(EDEN_NS2_MAXWELL3D_HEADER
        "${EDEN_NS2_AMPERE_ROOT}/video_core/engines/maxwell_3d.h")
    set(EDEN_NS2_POSITION_PASS_SOURCE
        "${EDEN_NS2_AMPERE_ROOT}/shader_recompiler/ir_opt/position_pass.cpp")
    foreach(eden_ns2_root_owner IN ITEMS
            "${EDEN_NS2_MAXWELL3D_SOURCE}"
            "${EDEN_NS2_MAXWELL3D_HEADER}"
            "${EDEN_NS2_POSITION_PASS_SOURCE}")
        if(NOT EXISTS "${eden_ns2_root_owner}")
            message(FATAL_ERROR "Missing maintained NS2 root-table owner: ${eden_ns2_root_owner}")
        endif()
    endforeach()

    set(EDEN_NS2_MAXWELL3D_INCLUDE
        "${PORT_BUILD_DIR}/ns2-maxwell3d/include")
    configure_file("${EDEN_NS2_MAXWELL3D_HEADER}"
        "${EDEN_NS2_MAXWELL3D_INCLUDE}/video_core/engines/maxwell_3d.h" COPYONLY)
    target_include_directories(video_core BEFORE PRIVATE
        "${EDEN_NS2_MAXWELL3D_INCLUDE}")

    get_target_property(eden_ns2_maxwell_sources video_core SOURCES)
    list(FIND eden_ns2_maxwell_sources
        "engines/maxwell_3d.cpp" eden_ns2_maxwell_index)
    if(eden_ns2_maxwell_index EQUAL -1)
        message(FATAL_ERROR "Pinned Maxwell3D owner changed: re-audit NS2 root tables")
    endif()
    list(REMOVE_ITEM eden_ns2_maxwell_sources "engines/maxwell_3d.cpp")
    list(APPEND eden_ns2_maxwell_sources "${EDEN_NS2_MAXWELL3D_SOURCE}")
    set_property(TARGET video_core PROPERTY SOURCES "${eden_ns2_maxwell_sources}")

    get_target_property(eden_ns2_position_sources shader_recompiler SOURCES)
    list(FIND eden_ns2_position_sources
        "ir_opt/position_pass.cpp" eden_ns2_position_index)
    if(eden_ns2_position_index EQUAL -1)
        message(FATAL_ERROR "Pinned position pass owner changed: re-audit NS2 blit constants")
    endif()
    list(REMOVE_ITEM eden_ns2_position_sources "ir_opt/position_pass.cpp")
    list(APPEND eden_ns2_position_sources "${EDEN_NS2_POSITION_PASS_SOURCE}")
    set_property(TARGET shader_recompiler PROPERTY SOURCES "${eden_ns2_position_sources}")

    set(EDEN_NS2_AMPERE_PROBE
        "${EDEN_NS2_AMPERE_ROOT}/shader_recompiler/frontend/ampere/probe.cpp")
    foreach(eden_ampere_header IN ITEMS ampere_isa_table.h classify.h instruction.h probe.h
            lower_to_maxwell.h lower_bridge.h register_pressure.h maxwell_image.h
            native_stage_buffer.h
            program_address_map.h capture.h program_capture.h translation_cache.h
            maxwell_environment.h ir_bridge.h)
        if(NOT EXISTS
           "${EDEN_NS2_AMPERE_ROOT}/shader_recompiler/frontend/ampere/${eden_ampere_header}")
            message(FATAL_ERROR "Missing NS2 Ampere ISA header: ${eden_ampere_header}")
        endif()
    endforeach()
    if(NOT EXISTS "${EDEN_NS2_AMPERE_PROBE}")
        message(FATAL_ERROR "Missing NS2 Ampere shader instruction decoder")
    endif()
    set(EDEN_NS2_AMPERE_LOWER_BRIDGE
        "${EDEN_NS2_AMPERE_ROOT}/shader_recompiler/frontend/ampere/lower_bridge.cpp")
    if(NOT EXISTS "${EDEN_NS2_AMPERE_LOWER_BRIDGE}")
        message(FATAL_ERROR "Missing NS2 bounded native-to-Maxwell translation bridge")
    endif()
    set(EDEN_NS2_MAXWELL_IMAGE_BRIDGE
        "${EDEN_NS2_AMPERE_ROOT}/shader_recompiler/frontend/ampere/maxwell_image.cpp")
    if(NOT EXISTS "${EDEN_NS2_MAXWELL_IMAGE_BRIDGE}")
        message(FATAL_ERROR "Missing NS2 native-to-Maxwell shader-environment image adapter")
    endif()
    set(EDEN_NS2_NATIVE_SHADER_CAPTURE
        "${EDEN_NS2_AMPERE_ROOT}/shader_recompiler/frontend/ampere/capture.cpp")
    set(EDEN_NS2_NATIVE_GMMU_CAPTURE
        "${EDEN_NS2_AMPERE_ROOT}/video_core/native_shader_capture.cpp")
    if(NOT EXISTS "${EDEN_NS2_NATIVE_SHADER_CAPTURE}" OR
       NOT EXISTS "${EDEN_NS2_NATIVE_GMMU_CAPTURE}" OR
       NOT EXISTS "${EDEN_NS2_AMPERE_ROOT}/video_core/native_shader_capture.h")
        message(FATAL_ERROR "Missing NS2 real GMMU-backed native shader capture owner")
    endif()
    set(EDEN_NS2_NATIVE_TRANSLATION_CACHE
        "${EDEN_NS2_AMPERE_ROOT}/shader_recompiler/frontend/ampere/translation_cache.cpp")
    if(NOT EXISTS "${EDEN_NS2_NATIVE_TRANSLATION_CACHE}")
        message(FATAL_ERROR "Missing bounded, process-owned NS2 translation cache")
    endif()
    set(EDEN_NS2_MAXWELL_ENVIRONMENT_ADAPTER
        "${EDEN_NS2_AMPERE_ROOT}/shader_recompiler/frontend/ampere/maxwell_environment.cpp")
    if(NOT EXISTS "${EDEN_NS2_MAXWELL_ENVIRONMENT_ADAPTER}")
        message(FATAL_ERROR "Missing NS2 Shader::Environment Maxwell frontend adapter")
    endif()
    set(EDEN_NS2_MAXWELL_IR_BRIDGE
        "${EDEN_NS2_AMPERE_ROOT}/shader_recompiler/frontend/ampere/ir_bridge.cpp")
    if(NOT EXISTS "${EDEN_NS2_MAXWELL_IR_BRIDGE}")
        message(FATAL_ERROR "Missing native Ampere Maxwell CFG/IR handoff")
    endif()
    target_sources(shader_recompiler PRIVATE
        "${EDEN_NS2_MAXWELL_IR_BRIDGE}"
        "${EDEN_NS2_AMPERE_PROBE}"
        "${EDEN_NS2_AMPERE_LOWER_BRIDGE}"
        "${EDEN_NS2_MAXWELL_IMAGE_BRIDGE}"
        "${EDEN_NS2_NATIVE_SHADER_CAPTURE}"
        "${EDEN_NS2_NATIVE_TRANSLATION_CACHE}"
        "${EDEN_NS2_MAXWELL_ENVIRONMENT_ADAPTER}")
    target_include_directories(shader_recompiler BEFORE PRIVATE "${EDEN_NS2_AMPERE_ROOT}")
    target_sources(video_core PRIVATE "${EDEN_NS2_NATIVE_GMMU_CAPTURE}")
    target_include_directories(video_core BEFORE PRIVATE "${EDEN_NS2_AMPERE_ROOT}")
endif()

# N3m: compile a renderer-callable, explicitly scoped NS2 VertexB IR -> SPIR-V
# adapter. The active PS5 Vulkan pipeline owner is NOT replaced or modified:
# only a session-verified NS2 caller may invoke this isolated API.
# P0.2: the native SPIR-V compiler and QMD3 bounds emitter are complete
# maintained C++ source owners. Compile them in the PS5 release library,
# while keeping the actual Vulkan dispatch, GPU session and 4K NVDRV
# through the same GPU-owner/process chain. The SPIR-V
# overrides use a thread-local Ampere scope: Maxwell takes its original
# indirect-bank switch, byte-for-byte (see the host source parity test).
set(EDEN_SHARED_NS2_SPIRV_COMPILER OFF)
if(EDEN_SHARED_NS2_AMPERE_CORE)
    set(EDEN_SHARED_NS2_SPIRV_COMPILER ON)
endif()
if(EDEN_SHARED_NS2_SPIRV_COMPILER)
    set(EDEN_NS2_VULKAN_SHADER_BRIDGE
        "${PORT_ROOT}/vendor/encore-active/eden/src/shader_recompiler/frontend/ampere/renderer_spirv_bridge.cpp")
    if(NOT EXISTS "${EDEN_NS2_VULKAN_SHADER_BRIDGE}")
        message(FATAL_ERROR "Missing NS2 renderer-side SPIR-V compiler")
    endif()
    set(EDEN_NS2_NATIVE_GPU_SPIRV_CAPTURE
        "${PORT_ROOT}/vendor/encore-active/eden/src/video_core/ns2_shader_spirv_compile.cpp")
    if(NOT EXISTS "${EDEN_NS2_NATIVE_GPU_SPIRV_CAPTURE}" OR
       NOT EXISTS "${PORT_ROOT}/vendor/encore-active/eden/src/video_core/ns2_shader_spirv_compile.h")
        message(FATAL_ERROR "Missing verified NS2 GMMU-to-SPIR-V pipeline entrypoint")
    endif()
    # P2.3: SPIR-V indirect CBUF dispatch uses exactly the reflected native
    # QMD3 banks, never the generic 14-bank Maxwell switch. Select the
    # complete tracked source with the shared native Ampere compiler.
    set(EDEN_NS2_QMD_CBUF_SPIRV
        "${EDEN_NS2_AMPERE_ROOT}/shader_recompiler/backend/spirv/spirv_emit_context.cpp")
    set(EDEN_NS2_QMD_CBUF_DIRECT_SPIRV
        "${EDEN_NS2_AMPERE_ROOT}/shader_recompiler/backend/spirv/emit_spirv_context_get_set.cpp")
    # Real SPIR-V descriptor arrays must have the same variable type that
    # the shared image emitter indexes, including storage texel buffers.
    set(EDEN_NS2_SPIRV_IMAGE_ARRAY
        "${EDEN_NS2_AMPERE_ROOT}/shader_recompiler/backend/spirv/emit_spirv_image.cpp")
    if(NOT EXISTS "${EDEN_NS2_SPIRV_IMAGE_ARRAY}" OR
       NOT EXISTS "${EDEN_NS2_QMD_CBUF_SPIRV}" OR
       NOT EXISTS "${EDEN_NS2_QMD_CBUF_DIRECT_SPIRV}" OR
       NOT EXISTS "${EDEN_NS2_AMPERE_ROOT}/shader_recompiler/frontend/ampere/native_indirect_cbuf.h" OR
       NOT EXISTS "${EDEN_NS2_AMPERE_ROOT}/shader_recompiler/frontend/ampere/native_global_atomic_binding.h")
        message(FATAL_ERROR "Missing reviewed native QMD3 indirect CBUF compiler")
    endif()
    get_target_property(eden_ns2_shader_sources shader_recompiler SOURCES)
    # NS1 has already selected the reviewed maintained shader owner above.
    # Replace that exact owner (not the now-retired pinned relative path),
    # retaining one compiled SPIR-V translation unit in the shared PS5 build.
    set(eden_ns2_prior_eden_ns2_spirv_source_idx "${EDEN_NS1_SAMPLE_MASK_ROOT}/backend/spirv/spirv_emit_context.cpp")
    list(FIND eden_ns2_shader_sources
        "${eden_ns2_prior_eden_ns2_spirv_source_idx}" eden_ns2_spirv_source_idx)
    if(eden_ns2_spirv_source_idx LESS 0)
        message(FATAL_ERROR "Pinned SPIR-V emitter owner changed: audit QMD3 CBUF selection")
    endif()
    list(REMOVE_ITEM eden_ns2_shader_sources "${eden_ns2_prior_eden_ns2_spirv_source_idx}")
    list(APPEND eden_ns2_shader_sources "${EDEN_NS2_QMD_CBUF_SPIRV}")
    # Native direct-bank LDC also requires a pre-access bounds check. Replace
    # this FULL companion translation unit for both authenticated guest modes.
    # NS1 has already selected the reviewed maintained shader owner above.
    # Replace that exact owner (not the now-retired pinned relative path),
    # retaining one compiled SPIR-V translation unit in the shared PS5 build.
    set(eden_ns2_prior_eden_ns2_cbuf_direct_source_idx "${EDEN_NS1_SAMPLE_MASK_ROOT}/backend/spirv/emit_spirv_context_get_set.cpp")
    list(FIND eden_ns2_shader_sources
        "${eden_ns2_prior_eden_ns2_cbuf_direct_source_idx}" eden_ns2_cbuf_direct_source_idx)
    if(eden_ns2_cbuf_direct_source_idx LESS 0)
        message(FATAL_ERROR "Pinned direct CBUF emitter owner changed: audit QMD3 selection")
    endif()
    list(REMOVE_ITEM eden_ns2_shader_sources "${eden_ns2_prior_eden_ns2_cbuf_direct_source_idx}")
    list(APPEND eden_ns2_shader_sources "${EDEN_NS2_QMD_CBUF_DIRECT_SPIRV}")
    # Exactly one shared SPIR-V image emitter; remove the pinned owner
    # rather than adding a second translation unit or per-title shader.
    # NS1 has already selected the reviewed maintained shader owner above.
    # Replace that exact owner (not the now-retired pinned relative path),
    # retaining one compiled SPIR-V translation unit in the shared PS5 build.
    set(eden_ns2_prior_eden_ns2_image_source_idx "${EDEN_NS1_IMAGE_DESCRIPTOR_SOURCE}")
    list(FIND eden_ns2_shader_sources
        "${eden_ns2_prior_eden_ns2_image_source_idx}" eden_ns2_image_source_idx)
    if(eden_ns2_image_source_idx LESS 0)
        message(FATAL_ERROR "Pinned SPIR-V image emitter owner changed")
    endif()
    list(REMOVE_ITEM eden_ns2_shader_sources "${eden_ns2_prior_eden_ns2_image_source_idx}")
    list(APPEND eden_ns2_shader_sources "${EDEN_NS2_SPIRV_IMAGE_ARRAY}")
    set_property(TARGET shader_recompiler PROPERTY SOURCES "${eden_ns2_shader_sources}")
    target_sources(video_core PRIVATE "${EDEN_NS2_VULKAN_SHADER_BRIDGE}")
    target_sources(video_core PRIVATE "${EDEN_NS2_NATIVE_GPU_SPIRV_CAPTURE}")
    target_include_directories(video_core BEFORE PRIVATE "${PORT_ROOT}/vendor/encore-active/eden/src")
    # The single native PS5 runtime exposes the same Vulkan rasterizer
    # virtual methods. The real channel owner selects native QMD3 dispatch,
    # while legacy NS1 commands keep the maintained Maxwell dispatch.
    # Native Vulkan's RasterizerVulkan::DispatchNativeCompute overrides a
    # RasterizerInterface virtual method. The pinned build-source archive
    # otherwise provides the pre-NS2 interface, causing an 'override' error
    # when unrelated Vulkan consumers compile. Select the REVIEWED vendor
    # interface for every native PS5 compilation target.
    set(EDEN_NS2_RASTERIZER_INTERFACE
        "${PORT_ROOT}/vendor/encore-active/eden/src/video_core/rasterizer_interface.h")
    if(NOT EXISTS "${EDEN_NS2_RASTERIZER_INTERFACE}")
        message(FATAL_ERROR "Missing reviewed native QMD3 RasterizerInterface ABI")
    endif()
    file(STRINGS "${EDEN_NS2_RASTERIZER_INTERFACE}" eden_ns2_rasterizer_interface_text
        REGEX "virtual bool DispatchNativeCompute" LIMIT_COUNT 1)
    if(NOT eden_ns2_rasterizer_interface_text MATCHES
           "virtual bool DispatchNativeCompute\\(const Tegra::NativeComputeLaunch&\\)")
        message(FATAL_ERROR "Reviewed native QMD3 RasterizerInterface ABI changed")
    endif()
    file(MAKE_DIRECTORY "${PORT_BUILD_DIR}/include/video_core")
    configure_file("${EDEN_NS2_RASTERIZER_INTERFACE}"
        "${PORT_BUILD_DIR}/include/video_core/rasterizer_interface.h" COPYONLY)
    # The virtual table is shared by core, video_core and their consumers.
    # Do not give video_core a private, incompatible interpretation.
    # Native compute belongs to the PS5 RasterizerInterface for both guests.
    # Channel/process ownership determines whether QMD3 can execute.
endif()

# N50: shared native PS5 device-memory contiguous page-run safety.
# End stale physical continuity before a GPU Map/Unmap, for both generations.
# Reuse the one reviewed PS5 device-memory owner; no extra translation unit.
if(PS5_NATIVE)
    if(NOT EXISTS "${PORT_ROOT}/vendor/encore-active/eden/src/core/device_memory_manager.inc")
        message(FATAL_ERROR "N50 maintained PS5 device-memory source missing")
    endif()
    if(NOT EXISTS "${PORT_ROOT}/vendor/encore-active/eden/src/core/ns2_egl_continuity_guard.h")
        message(FATAL_ERROR "Missing N50 vendor continuity helper")
    endif()
    target_include_directories(core BEFORE PRIVATE
        "${PORT_ROOT}/vendor/encore-active/eden/src")
    target_include_directories(video_core BEFORE PRIVATE
        "${PORT_ROOT}/vendor/encore-active/eden/src")
    target_compile_definitions(core PRIVATE EDEN_NS2_DEVICE_CONTINUITY=1)
    target_compile_definitions(video_core PRIVATE EDEN_NS2_DEVICE_CONTINUITY=1)
endif()

# The native app always contains the same gameplay renderer and launcher.
# Platform dependencies remain build requirements, never release/DEV gates.
if(PS5_NATIVE AND (NOT EDEN_PS5_VULKAN OR NOT EDEN_PS5_OPENGL OR
                   NOT EDEN_VULKAN_DRIVER STREQUAL "RADV"))
    message(FATAL_ERROR "Native Encore requires Vulkan/RADV and its OpenGL launcher")
endif()

# Shared NUP content loader, metadata and AoC owners for the regular build.
include("${CMAKE_CURRENT_LIST_DIR}/nup_v1_runtime.cmake")

# P2.4 Native Task/Mesh shaders: maintained compiler units and ABI headers.
# Shared shader ABI for NS1/NS2: no alternate emulator mode and no runtime
# patch generation. Existing Maxwell paths retain their legacy behavior.
if(EDEN_HOST_VULKAN AND NOT EDEN_SHARED_NS2_SPIRV_COMPILER)
    # The canonical SPIR-V emitter already calls these real Mesh/ISBE owners.
    target_sources(shader_recompiler PRIVATE
        "${PORT_ROOT}/vendor/encore-active/eden/src/shader_recompiler/backend/spirv/emit_spirv_mesh.cpp")
endif()
if(EDEN_SHARED_NS2_SPIRV_COMPILER)
    set(EDEN_NATIVE_TASK_MESH_ROOT
        "${PORT_ROOT}/vendor/encore-active/eden/src")
    set(EDEN_NATIVE_TASK_MESH_VULKAN_HEADERS
        "${PORT_ROOT}/vendor/encore-active/eden/src")
    foreach(eden_mesh_header IN ITEMS
        shader_recompiler/backend/glasm/emit_glasm_instructions.h
        shader_recompiler/backend/glsl/emit_glsl_instructions.h
        shader_recompiler/backend/spirv/emit_spirv_instructions.h
        shader_recompiler/backend/spirv/spirv_emit_context.h
        shader_recompiler/byte_addressed_image.h
        shader_recompiler/environment.h
        shader_recompiler/frontend/ir/modifiers.h
        shader_recompiler/frontend/ir/ir_emitter.h
        shader_recompiler/frontend/ir/opcodes.h
        shader_recompiler/frontend/ir/opcodes.inc
        shader_recompiler/frontend/ir/program.h
        shader_recompiler/frontend/maxwell/maxwell.inc
        shader_recompiler/frontend/maxwell/opcodes.h
        shader_recompiler/runtime_info.h
        shader_recompiler/shader_info.h
        shader_recompiler/stage.h
        )
        if(NOT EXISTS "${EDEN_NATIVE_TASK_MESH_ROOT}/${eden_mesh_header}")
            message(FATAL_ERROR "Missing maintained Task/Mesh shader header: ${eden_mesh_header}")
        endif()
    endforeach()
    if(NOT EXISTS "${EDEN_NATIVE_TASK_MESH_VULKAN_HEADERS}/video_core/vulkan_common/vulkan_device.h")
        message(FATAL_ERROR "Missing native Task/Mesh Vulkan feature ABI header")
    endif()
    set(eden_mesh_source_paths
        backend/spirv/emit_spirv.cpp
        # The maintained surface translator and coherent image barrier must
        # share the native Ampere/Maxwell compiler, not a dormant vendor copy.
        backend/spirv/emit_spirv_barriers.cpp
        frontend/maxwell/translate/impl/surface_load_store.cpp
        backend/spirv/emit_spirv_special.cpp
        frontend/ir/ir_emitter.cpp
        frontend/ir/microinstruction.cpp
        frontend/ir/opcodes.cpp
        # ISBE_nx2 adds a reviewed pseudo-opcode. The enum, decoder and
        # name table MUST be built against the same maintained maxwell.inc.
        frontend/maxwell/decode.cpp
        frontend/maxwell/opcodes.cpp
        frontend/maxwell/structured_control_flow.cpp
        frontend/maxwell/translate/impl/internal_stage_buffer_entry_read.cpp
        frontend/maxwell/translate_program.cpp
        ir_opt/collect_shader_info_pass.cpp
    )
    if(ENABLE_OPENGL)
        list(APPEND eden_mesh_source_paths
            backend/glasm/emit_glasm.cpp
            backend/glasm/emit_glasm_not_implemented.cpp
            backend/glasm/glasm_emit_context.cpp
            backend/glsl/emit_glsl_not_implemented.cpp
            backend/glsl/glsl_emit_context.cpp
        )
    endif()
    get_target_property(eden_mesh_shader_target_sources shader_recompiler SOURCES)
    foreach(eden_mesh_relative IN LISTS eden_mesh_source_paths)
        list(FIND eden_mesh_shader_target_sources "${eden_mesh_relative}" eden_mesh_source_idx)
        if(eden_mesh_source_idx LESS 0)
            message(FATAL_ERROR "Pinned Task/Mesh shader owner changed: ${eden_mesh_relative}")
        endif()
        list(REMOVE_ITEM eden_mesh_shader_target_sources "${eden_mesh_relative}")
        list(APPEND eden_mesh_shader_target_sources
            "${EDEN_NATIVE_TASK_MESH_ROOT}/shader_recompiler/${eden_mesh_relative}")
    endforeach()
    list(APPEND eden_mesh_shader_target_sources
        "${EDEN_NATIVE_TASK_MESH_ROOT}/shader_recompiler/backend/spirv/emit_spirv_mesh.cpp")
    set_property(TARGET shader_recompiler PROPERTY SOURCES "${eden_mesh_shader_target_sources}")
    target_include_directories(shader_recompiler BEFORE PRIVATE "${EDEN_NATIVE_TASK_MESH_ROOT}")
    # P5: native Task/Mesh also contributes the original maintained Vulkan
    # include directory. Place the CMake-selected ABI header overlay FIRST:
    # renderer_vulkan_r08, vk_blit_screen_r08 and window_adapt_pass_r08 must
    # be seen by their matching C++ implementations. Otherwise the older
    # vendor headers shadow the selected release headers and compilation
    # breaks on missing HUD/framegen members.
    target_include_directories(video_core BEFORE PRIVATE
        "${PORT_BUILD_DIR}/include"
        "${EDEN_NATIVE_TASK_MESH_ROOT}" "${EDEN_NATIVE_TASK_MESH_VULKAN_HEADERS}")
    target_include_directories(core BEFORE PRIVATE "${EDEN_NATIVE_TASK_MESH_ROOT}")
endif()

# R23 #72 subgroup/geometry: Task/Mesh already owns emit_spirv.cpp and
# translate_program.cpp. NEVER select those twice. Complete only the two
# original remaining shader TUs and one additional geometry compaction unit.
if(PS5_NATIVE)
    set(EDEN_R23_SUBGROUP_ROOT
        "${PORT_ROOT}/vendor/encore-active/eden/src/shader_recompiler")
    foreach(eden_r23_subgroup_header IN ITEMS
            "backend/spirv/spirv_emit_context.h"
            "host_translate_info.h"
            "ir_opt/passes.h"
            "profile.h")
        if(NOT EXISTS "${EDEN_R23_SUBGROUP_ROOT}/${eden_r23_subgroup_header}")
            message(FATAL_ERROR "R23 #72 matched shader header missing: ${eden_r23_subgroup_header}")
        endif()
    endforeach()
    get_target_property(eden_r23_subgroup_units shader_recompiler SOURCES)
    # Verify both preselected Task/Mesh shader TUs: no second owner allowed.
    foreach(eden_r23_preselected IN ITEMS
            "backend/spirv/emit_spirv.cpp"
            "frontend/maxwell/translate_program.cpp")
        set(eden_r23_taskmesh_owner
            "${EDEN_R23_SUBGROUP_ROOT}/${eden_r23_preselected}")
        list(FIND eden_r23_subgroup_units "${eden_r23_taskmesh_owner}"
             eden_r23_taskmesh_selected)
        if(eden_r23_taskmesh_selected LESS 0)
            message(FATAL_ERROR "R23 subgroup missing preselected Task/Mesh owner: ${eden_r23_preselected}")
        endif()
        list(FIND eden_r23_subgroup_units "${eden_r23_preselected}"
             eden_r23_old_duplicate)
        if(NOT eden_r23_old_duplicate LESS 0)
            message(FATAL_ERROR "R23 subgroup duplicate original Task/Mesh TU: ${eden_r23_preselected}")
        endif()
    endforeach()
    foreach(eden_r23_subgroup_relative IN ITEMS
            "backend/spirv/emit_spirv_warp.cpp"
            "ir_opt/constant_propagation_pass.cpp")
        set(eden_r23_subgroup_full
            "${EDEN_R23_SUBGROUP_ROOT}/${eden_r23_subgroup_relative}")
        if(NOT EXISTS "${eden_r23_subgroup_full}")
            message(FATAL_ERROR "R23 #72 maintained shader source missing: ${eden_r23_subgroup_relative}")
        endif()
        list(FIND eden_r23_subgroup_units "${eden_r23_subgroup_relative}"
             eden_r23_original_subgroup)
        if(eden_r23_original_subgroup LESS 0)
            message(FATAL_ERROR "R23 #72 pinned subgroup source owner drift: ${eden_r23_subgroup_relative}")
        endif()
        list(REMOVE_ITEM eden_r23_subgroup_units "${eden_r23_subgroup_relative}")
        list(APPEND eden_r23_subgroup_units "${eden_r23_subgroup_full}")
    endforeach()
    # Source-complete encore-active already lists GeometryCompactionPass in
    # shader_recompiler/CMakeLists.txt.  The historical PS5 selector used to
    # append the same TU as an absolute vendor path; retaining that append
    # after the source-complete migration would compile one logical owner twice.
    set(eden_r23_geometry_relative "ir_opt/geometry_compaction_pass.cpp")
    set(eden_r23_geometry_source
        "${EDEN_R23_SUBGROUP_ROOT}/${eden_r23_geometry_relative}")
    if(NOT EXISTS "${eden_r23_geometry_source}")
        message(FATAL_ERROR "R23 #72 geometry compaction implementation missing")
    endif()
    set(eden_r23_geometry_owner_count 0)
    foreach(eden_r23_geometry_candidate IN LISTS eden_r23_subgroup_units)
        if(eden_r23_geometry_candidate STREQUAL "${eden_r23_geometry_relative}" OR
           eden_r23_geometry_candidate STREQUAL "${eden_r23_geometry_source}")
            math(EXPR eden_r23_geometry_owner_count
                "${eden_r23_geometry_owner_count} + 1")
        endif()
    endforeach()
    if(NOT eden_r23_geometry_owner_count EQUAL 1)
        message(FATAL_ERROR
            "R23 #72 geometry compaction owner count: ${eden_r23_geometry_owner_count}")
    endif()
    list(FIND eden_r23_subgroup_units "${eden_r23_geometry_relative}"
         eden_r23_geometry_relative_selected)
    if(eden_r23_geometry_relative_selected LESS 0)
        message(FATAL_ERROR
            "R23 #72 source-complete geometry owner not selected by canonical CMake")
    endif()
    list(FIND eden_r23_subgroup_units "${eden_r23_geometry_source}"
         eden_r23_geometry_absolute_selected)
    if(NOT eden_r23_geometry_absolute_selected LESS 0)
        message(FATAL_ERROR "R23 #72 duplicate absolute geometry owner selected")
    endif()
    set_property(TARGET shader_recompiler PROPERTY SOURCES "${eden_r23_subgroup_units}")
    target_include_directories(video_core BEFORE PRIVATE
        "${EDEN_NATIVE_TASK_MESH_ROOT}")
    message(STATUS "R23 #72: five coherent shader TUs (2 existing Task/Mesh + 3 unique subgroup)")
endif()

# PS5 native NS2 self-controller #240: source TU is already selected
# from ns2-runtime, but its vendor header predates its out-of-line method.
# Stage an exact full-header overlay with one declaration and use it first.
# Do NOT add a second self_controller.cpp or replace the shared feature TU.
if(PS5_NATIVE)
    set(EDEN_R23_SELF_CONTROLLER_HEADER
        "${PORT_ROOT}/headless/r23_self_controller_240_ps5.h")
    set(EDEN_R23_SELF_CONTROLLER_BASE
        "${PORT_ROOT}/vendor/encore-active/eden/src/core/hle/service/am/service/self_controller.h")
    if(NOT EXISTS "${EDEN_R23_SELF_CONTROLLER_HEADER}" OR
       NOT EXISTS "${EDEN_R23_SELF_CONTROLLER_BASE}")
        message(FATAL_ERROR "R23 NS2 self-controller header ABI input missing")
    endif()
    set(EDEN_R23_SELF_CONTROLLER_INCLUDE
        "${PORT_BUILD_DIR}/r23-self-controller/include")
    file(MAKE_DIRECTORY
        "${EDEN_R23_SELF_CONTROLLER_INCLUDE}/core/hle/service/am/service")
    configure_file("${EDEN_R23_SELF_CONTROLLER_HEADER}"
        "${EDEN_R23_SELF_CONTROLLER_INCLUDE}/core/hle/service/am/service/self_controller.h"
        COPYONLY)
    target_include_directories(core BEFORE PRIVATE
        "${EDEN_R23_SELF_CONTROLLER_INCLUDE}")
    message(STATUS "NS2 SelfController #240 complete matched header, one selected implementation")
endif()

# R23 BCAT/F2I/AUDREN/#4406 — select only the exact corrected native
# translation units; original Eden sources stay immutable. Keep one compiler
# owner per TU and preserve the active R457 audio service registrations.
if(PS5_NATIVE)
    set(EDEN_R23_MAIN_NATIVE_ROOT "${PORT_ROOT}/headless")
    foreach(eden_r23_fix_file IN ITEMS
            "r23_bcat_delivery_cache_file_ps5.cpp"
            "r23_f2i_conversion_ps5.cpp"
            "r23_audren_debug_ps5.cpp"
            "r23_audren_debug_ns1_ps5.cpp"
            "r23_channel_state_cache_ps5.h")
        if(NOT EXISTS "${EDEN_R23_MAIN_NATIVE_ROOT}/${eden_r23_fix_file}")
            message(FATAL_ERROR "R23 maintained source absent: ${eden_r23_fix_file}")
        endif()
    endforeach()
    get_target_property(eden_r23_service_tus core SOURCES)
    foreach(eden_r23_service_kind IN ITEMS bcat audio)
        if(eden_r23_service_kind STREQUAL "bcat")
            set(eden_r23_original_service "hle/service/bcat/delivery_cache_file_service.cpp")
            set(eden_r23_active_service "r23_bcat_delivery_cache_file_ps5.cpp")
        else()
            # Shared NS2 audio already replaces the original Eden audio.cpp.
            # Retain that complete selected feature graph when correcting
            # the audren:d service class. Do not restore the obsolete TU.
            if(EDEN_SHARED_NS2_AUDIO)
                set(eden_r23_original_service "${EDEN_NS2_AUDIO_SOURCE}")
                set(eden_r23_active_service "r23_audren_debug_ps5.cpp")
            else()
                set(eden_r23_original_service "hle/service/audio/audio.cpp")
                set(eden_r23_active_service "r23_audren_debug_ns1_ps5.cpp")
            endif()
        endif()
        list(FIND eden_r23_service_tus "${eden_r23_original_service}" eden_r23_old_owner)
        if(eden_r23_old_owner LESS 0)
            message(FATAL_ERROR "R23 original native service owner drift: ${eden_r23_original_service}")
        endif()
        list(REMOVE_ITEM eden_r23_service_tus "${eden_r23_original_service}")
        list(APPEND eden_r23_service_tus
            "${EDEN_R23_MAIN_NATIVE_ROOT}/${eden_r23_active_service}")
    endforeach()
    set_property(TARGET core PROPERTY SOURCES "${eden_r23_service_tus}")
    get_target_property(eden_r23_f2i_tus shader_recompiler SOURCES)
    set(eden_r23_old_f2i
        "frontend/maxwell/translate/impl/floating_point_conversion_integer.cpp")
    list(FIND eden_r23_f2i_tus "${eden_r23_old_f2i}" eden_r23_f2i_index)
    if(eden_r23_f2i_index LESS 0)
        message(FATAL_ERROR "R23 F2I native opcode source owner drift")
    endif()
    list(REMOVE_ITEM eden_r23_f2i_tus "${eden_r23_old_f2i}")
    list(APPEND eden_r23_f2i_tus
        "${EDEN_R23_MAIN_NATIVE_ROOT}/r23_f2i_conversion_ps5.cpp")
    set_property(TARGET shader_recompiler PROPERTY SOURCES "${eden_r23_f2i_tus}")

    # The old vendor channel_state pointer had no initializer. Install the
    # reviewed complete header once, before any SDK/upstream include tree.
    set(EDEN_R23_CHANNEL_OVERLAY "${PORT_BUILD_DIR}/r23-channel-abi/include")
    configure_file("${EDEN_R23_MAIN_NATIVE_ROOT}/r23_channel_state_cache_ps5.h"
        "${EDEN_R23_CHANNEL_OVERLAY}/video_core/control/channel_state_cache.h"
        COPYONLY)
    target_include_directories(video_core BEFORE PRIVATE
        "${EDEN_R23_CHANNEL_OVERLAY}")
    target_include_directories(core BEFORE PRIVATE
        "${EDEN_R23_CHANNEL_OVERLAY}")
    message(STATUS "R23 native BCAT, F2I, audren:d and initialized channel-state selected once")
endif()

# P5 link parity: native shader atomic CAS owners.
# Earlier NS1 selection already replaces the original global-memory translator
# with the reviewed owner. Preserve it here (including its bounded CAS modes);
# do not silently restore the pinned version or fail to recognize the absolute
# maintained source. Other atomics and optional OpenGL owners are maintained too.
# The PS5 production path uses the maintained SPIR-V OpAtomicCompareExchange.
if(PS5_NATIVE)
    set(EDEN_PINNED_SHADER_CAS_ROOT
        "${PORT_ROOT}/vendor/encore-active/eden/src/shader_recompiler")
    set(EDEN_MAINTAINED_SHADER_CAS_ROOT
        "${PORT_ROOT}/vendor/encore-active/eden/src/shader_recompiler")
    set(eden_native_cas_paths
        backend/spirv/emit_spirv_atomic.cpp
        frontend/maxwell/translate/impl/atomic_operations_shared_memory.cpp
        frontend/maxwell/translate/impl/atomic_operations_global_memory.cpp)
    if(ENABLE_OPENGL)
        list(APPEND eden_native_cas_paths
            backend/glasm/emit_glasm_memory.cpp
            backend/glsl/emit_glsl_atomic.cpp)
    endif()
    get_target_property(eden_native_cas_sources shader_recompiler SOURCES)
    foreach(eden_cas_path IN LISTS eden_native_cas_paths)
        set(eden_cas_impl "${EDEN_MAINTAINED_SHADER_CAS_ROOT}/${eden_cas_path}")
        if(NOT EXISTS "${eden_cas_impl}")
            message(FATAL_ERROR "Missing selected shader CAS owner: ${eden_cas_path}")
        endif()
        list(FIND eden_native_cas_sources "${eden_cas_path}" eden_cas_relative)
        set(eden_cas_pinned "${EDEN_PINNED_SHADER_CAS_ROOT}/${eden_cas_path}")
        list(FIND eden_native_cas_sources "${eden_cas_pinned}" eden_cas_absolute)
        list(FIND eden_native_cas_sources "${eden_cas_impl}" eden_cas_maintained)
        if(eden_cas_relative LESS 0 AND eden_cas_absolute LESS 0 AND eden_cas_maintained LESS 0)
            message(FATAL_ERROR "Missing native shader CAS source: ${eden_cas_path}")
        endif()
        # The earlier Maxwell replacement already owns this TU. Accept either
        # original form, but retain exactly one reviewed owner in the final list.
        list(REMOVE_ITEM eden_native_cas_sources
            "${eden_cas_path}" "${eden_cas_pinned}" "${eden_cas_impl}")
        list(APPEND eden_native_cas_sources "${eden_cas_impl}")
    endforeach()
    set_property(TARGET shader_recompiler PROPERTY SOURCES
        "${eden_native_cas_sources}")
endif()

# R457 NS2 sparse residency: the guest kernel directly writes optimized
# management metadata and page-fill spans BEFORE any process PTE exists.
# The original compiled kernel source would dereference uncommitted 12GiB
# virtual holes. Select one reviewed research-only source with precommit guards.
if(PS5_NATIVE AND EDEN_NS2_SPARSE_BACKING)
    set(EDEN_R457_SPARSE_KERNEL_SRC
        "${PORT_ROOT}/vendor/encore-active/eden/src/core/hle/kernel/k_memory_manager.cpp")
    if(NOT EXISTS "${EDEN_R457_SPARSE_KERNEL_SRC}")
        message(FATAL_ERROR "R457 sparse physical native kernel owner missing")
    endif()
    get_target_property(eden_r457_sparse_kernel_units core SOURCES)
    list(FIND eden_r457_sparse_kernel_units
         "hle/kernel/k_memory_manager.cpp" eden_r457_sparse_kernel_original)
    if(eden_r457_sparse_kernel_original EQUAL -1)
        message(FATAL_ERROR "R457 sparse kernel must replace exactly the active KMemoryManager TU")
    endif()
    list(REMOVE_ITEM eden_r457_sparse_kernel_units
         "hle/kernel/k_memory_manager.cpp")
    list(APPEND eden_r457_sparse_kernel_units
         "${EDEN_R457_SPARSE_KERNEL_SRC}")
    set_property(TARGET core PROPERTY SOURCES
        "${eden_r457_sparse_kernel_units}")
    # The shared core target does not inherit the launcher PS5_NATIVE
    # macro. Without this, direct metadata writes skip sparse precommit
    # and dereference reserved, uncommitted 12 GiB guest VA.
    set_property(SOURCE "${EDEN_R457_SPARSE_KERNEL_SRC}"
        TARGET_DIRECTORY core APPEND PROPERTY COMPILE_DEFINITIONS "PS5_NATIVE=1")
    # Return private 2 MiB guest backing only after the guest page heap has
    # merged a complete free buddy block. Compile exactly one page-heap owner.
    set(EDEN_R457_SPARSE_PAGE_HEAP_SRC
        "${PORT_ROOT}/vendor/encore-active/eden/src/core/hle/kernel/k_page_heap.cpp")
    if(NOT EXISTS "${EDEN_R457_SPARSE_PAGE_HEAP_SRC}")
        message(FATAL_ERROR "R457 sparse page-heap free-return owner missing")
    endif()
    list(FIND eden_r457_sparse_kernel_units
         "hle/kernel/k_page_heap.cpp" eden_r457_sparse_page_heap_original)
    if(eden_r457_sparse_page_heap_original EQUAL -1)
        message(FATAL_ERROR "R457 sparse page heap must replace exactly the active TU")
    endif()
    list(REMOVE_ITEM eden_r457_sparse_kernel_units
         "hle/kernel/k_page_heap.cpp")
    list(APPEND eden_r457_sparse_kernel_units
         "${EDEN_R457_SPARSE_PAGE_HEAP_SRC}")
    set_property(TARGET core PROPERTY SOURCES
        "${eden_r457_sparse_kernel_units}")
    set_property(SOURCE "${EDEN_R457_SPARSE_PAGE_HEAP_SRC}"
        TARGET_DIRECTORY core APPEND PROPERTY COMPILE_DEFINITIONS "PS5_NATIVE=1")
    # MKW native crash at eboot+0x55a9af: KPort slab freelist attempts
    # to write to reserved-but-uncommitted virtual DRAM before guest PTEs.
    # Use the reviewed NS2-only kernel-slab precommit source, not the
    # original relative init_slab_setup.cpp and never compile two owners.
    set(EDEN_R457_SPARSE_SLAB_SRC
        "${PORT_ROOT}/vendor/encore-active/eden/src/core/hle/kernel/init/init_slab_setup.cpp")
    if(NOT EXISTS "${EDEN_R457_SPARSE_SLAB_SRC}")
        message(FATAL_ERROR "R457 NS2 sparse slab physical precommit owner missing")
    endif()
    list(FIND eden_r457_sparse_kernel_units
         "hle/kernel/init/init_slab_setup.cpp" eden_r457_sparse_slab_original)
    if(eden_r457_sparse_slab_original EQUAL -1)
        message(FATAL_ERROR "R457 sparse slab must replace the one active init_slab_setup TU")
    endif()
    list(REMOVE_ITEM eden_r457_sparse_kernel_units
         "hle/kernel/init/init_slab_setup.cpp")
    list(APPEND eden_r457_sparse_kernel_units
         "${EDEN_R457_SPARSE_SLAB_SRC}")
    set_property(TARGET core PROPERTY SOURCES
        "${eden_r457_sparse_kernel_units}")
    set_property(SOURCE "${EDEN_R457_SPARSE_SLAB_SRC}"
        TARGET_DIRECTORY core APPEND PROPERTY COMPILE_DEFINITIONS "PS5_NATIVE=1")
endif()

# PS5 shared NS1/NS2 GPU/NVDRV ABI: the source archive used by Ninja can be
# older than the maintained vendor headers. The shared ABI definitions and
# the header-only NS2 TSG device must resolve from the same pinned owner tree.
# Copy tracked complete headers into the existing common include overlay,
# which already precedes the cached Eden source tree in both native targets.
# Never patch the pinned tree, split ChannelState layouts or duplicate TUs.
if(PS5_NATIVE)
    set(EDEN_NATIVE_GPU_ABI_ROOT "${PORT_ROOT}/vendor/encore-active/eden/src")
    foreach(eden_native_gpu_header IN ITEMS
            video_core/control/channel_state.h
            video_core/framebuffer_config.h
            core/hle/service/nvdrv/core/container.h
            core/hle/service/nvdrv/devices/nvdevice.h
            core/hle/service/nvdrv/devices/nvhost_ctrl_gpu.h
            core/hle/service/nvdrv/devices/nx2_stub_device.h)
        if(NOT EXISTS "${EDEN_NATIVE_GPU_ABI_ROOT}/${eden_native_gpu_header}")
            message(FATAL_ERROR "Missing common native GPU ABI: ${eden_native_gpu_header}")
        endif()
        configure_file(
            "${EDEN_NATIVE_GPU_ABI_ROOT}/${eden_native_gpu_header}"
            "${PORT_BUILD_DIR}/include/${eden_native_gpu_header}" COPYONLY)
    endforeach()
    # Both core and video_core already select PORT_BUILD_DIR/include BEFORE
    # their cached source roots. Keep the same header identity everywhere.
    target_include_directories(core BEFORE PRIVATE "${PORT_BUILD_DIR}/include")
    target_include_directories(video_core BEFORE PRIVATE "${PORT_BUILD_DIR}/include")

    # Native VI2 buffers travel through the common BufferQueue/NvDisp path.
    # Select the maintained owner that derives FramebufferConfig.native_tiling
    # from the NvMap session's authenticated KProcess. Exactly one nvdisp TU.
    set(EDEN_NATIVE_NVDISP_SOURCE
        "${EDEN_NATIVE_GPU_ABI_ROOT}/core/hle/service/nvdrv/devices/nvdisp_disp0.cpp")
    if(NOT EXISTS "${EDEN_NATIVE_NVDISP_SOURCE}")
        message(FATAL_ERROR "Missing native VI2/NvDisp presentation owner")
    endif()
    get_target_property(eden_native_nvdisp_units core SOURCES)
    set(eden_native_nvdisp_owners "")
    foreach(eden_native_nvdisp_unit IN LISTS eden_native_nvdisp_units)
        if(eden_native_nvdisp_unit MATCHES
                "(^|/)hle/service/nvdrv/devices/nvdisp_disp0[.]cpp$")
            list(APPEND eden_native_nvdisp_owners "${eden_native_nvdisp_unit}")
        endif()
    endforeach()
    list(LENGTH eden_native_nvdisp_owners eden_native_nvdisp_count)
    if(NOT eden_native_nvdisp_count EQUAL 1)
        message(FATAL_ERROR "Expected exactly one pinned NvDisp owner before native replacement")
    endif()
    list(REMOVE_ITEM eden_native_nvdisp_units ${eden_native_nvdisp_owners})
    list(APPEND eden_native_nvdisp_units "${EDEN_NATIVE_NVDISP_SOURCE}")
    set_property(TARGET core PROPERTY SOURCES "${eden_native_nvdisp_units}")
endif()

# The native rasterizer is the reviewed layered-clear implementation and calls
# Vulkan::Framebuffer::Layers(). Its companion header lives in the NS2 ASTC
# maintained overlay; the otherwise-selected Eden Vulkan header lacks it.
# Retain the complete shared header without changing texture cache semantics.
if(PS5_NATIVE AND EDEN_PS5_VULKAN)
    set(EDEN_NATIVE_LAYERED_FRAMEBUFFER_HEADER
        "${PORT_ROOT}/vendor/encore-active/eden/src/video_core/renderer_vulkan/vk_texture_cache.h")
    if(NOT EXISTS "${EDEN_NATIVE_LAYERED_FRAMEBUFFER_HEADER}")
        message(FATAL_ERROR "Missing native layered Vulkan Framebuffer ABI")
    endif()
    file(STRINGS "${EDEN_NATIVE_LAYERED_FRAMEBUFFER_HEADER}"
        eden_native_framebuffer_layers
        REGEX "u32 Layers\\(\\) const noexcept" LIMIT_COUNT 1)
    if(NOT eden_native_framebuffer_layers)
        message(FATAL_ERROR "Native layered Vulkan Framebuffer accessor changed")
    endif()
    configure_file("${EDEN_NATIVE_LAYERED_FRAMEBUFFER_HEADER}"
        "${PORT_BUILD_DIR}/include/video_core/renderer_vulkan/vk_texture_cache.h" COPYONLY)
    target_include_directories(video_core BEFORE PRIVATE "${PORT_BUILD_DIR}/include")
endif()

# NS2 AM structural parity with the reviewed Lichii service tables.
# Select exactly one maintained C++ owner per service (never append a second
# translation unit) and its matching ApplicationAccessor ABI header.
# The upstream Eden source tree remains immutable. This is the ONE existing
# native PS5 core build, not an experimental alternative runtime.
if(PS5_NATIVE)
    set(EDEN_NS2_AM_STRUCTURE_ROOT
        "${PORT_ROOT}/vendor/encore-active/eden/src")
    get_target_property(eden_ns2_am_structure_sources core SOURCES)
    foreach(eden_ns2_am_name IN ITEMS
            application_accessor
            audio_controller
            common_state_getter
            display_controller
            library_applet_accessor
            library_applet_creator
            window_controller)
        set(eden_ns2_am_replacement
            "${EDEN_NS2_AM_STRUCTURE_ROOT}/core/hle/service/am/service/${eden_ns2_am_name}.cpp")
        if(NOT EXISTS "${eden_ns2_am_replacement}")
            message(FATAL_ERROR "Missing reviewed NS2 AM source ${eden_ns2_am_name}")
        endif()
        set(eden_ns2_am_owners "")
        foreach(eden_ns2_am_unit IN LISTS eden_ns2_am_structure_sources)
            if(eden_ns2_am_unit MATCHES
                    "(^|/)hle/service/am/service/${eden_ns2_am_name}\\.cpp$")
                list(APPEND eden_ns2_am_owners "${eden_ns2_am_unit}")
            endif()
        endforeach()
        list(LENGTH eden_ns2_am_owners eden_ns2_am_count)
        if(NOT eden_ns2_am_count EQUAL 1)
            message(FATAL_ERROR
                "NS2 AM source owner ${eden_ns2_am_name} count=${eden_ns2_am_count}")
        endif()
        list(REMOVE_ITEM eden_ns2_am_structure_sources ${eden_ns2_am_owners})
        list(APPEND eden_ns2_am_structure_sources "${eden_ns2_am_replacement}")
    endforeach()
    set_property(TARGET core PROPERTY SOURCES "${eden_ns2_am_structure_sources}")
    set(eden_ns2_am_header
        "${EDEN_NS2_AM_STRUCTURE_ROOT}/core/hle/service/am/service/application_accessor.h")
    if(NOT EXISTS "${eden_ns2_am_header}")
        message(FATAL_ERROR "NS2 AM ApplicationAccessor ABI header missing")
    endif()
    target_include_directories(core BEFORE PRIVATE "${EDEN_NS2_AM_STRUCTURE_ROOT}")
endif()


# Lichii NX2 service tables outside AM: select real shared PS5 C++ units.
# NS1 handlers stay functional; typed placeholders are guarded by the
# reviewed NS2 caller predicate in ServiceFrameworkBase::StubAllowed.
if(PS5_NATIVE AND EDEN_SHARED_NS2_AM)
    set(EDEN_NS2_SERVICE_PARITY_ROOT
        "${PORT_ROOT}/vendor/encore-active/eden/src")
    get_target_property(eden_ns2_service_parity_sources core SOURCES)
    foreach(eden_ns2_service_relative IN ITEMS
            "caps/caps_manager.cpp"
            "caps/caps_u.cpp"
            "caps/caps_su.cpp"
            "set/settings_server.cpp"
            "mii/mii.cpp"
            "lm/lm.cpp"
            "audio/audio_device.cpp"
            "audio/audio_renderer_manager.cpp"
            "nifm/nifm.cpp"
            "acc/acc.cpp")
        set(eden_ns2_service_rel "hle/service/${eden_ns2_service_relative}")
        set(eden_ns2_service_full
            "${EDEN_NS2_SERVICE_PARITY_ROOT}/core/${eden_ns2_service_rel}")
        if(NOT EXISTS "${eden_ns2_service_full}")
            message(FATAL_ERROR "Missing NS2 service owner ${eden_ns2_service_relative}")
        endif()
        set(eden_ns2_service_owner "")
        foreach(eden_ns2_service_unit IN LISTS eden_ns2_service_parity_sources)
            if(eden_ns2_service_unit MATCHES
                    "(^|/)${eden_ns2_service_rel}$")
                list(APPEND eden_ns2_service_owner "${eden_ns2_service_unit}")
            endif()
        endforeach()
        list(LENGTH eden_ns2_service_owner eden_ns2_service_count)
        if(NOT eden_ns2_service_count EQUAL 1)
            message(FATAL_ERROR
                "NS2 service ${eden_ns2_service_relative} has ${eden_ns2_service_count} selected owners")
        endif()
        list(REMOVE_ITEM eden_ns2_service_parity_sources ${eden_ns2_service_owner})
        list(APPEND eden_ns2_service_parity_sources "${eden_ns2_service_full}")
    endforeach()
    set_property(TARGET core PROPERTY SOURCES "${eden_ns2_service_parity_sources}")
    target_include_directories(core BEFORE PRIVATE "${EDEN_NS2_SERVICE_PARITY_ROOT}")
endif()

# Native BCAT: same functional service for NS1 and NS2. Keep upstream
# vendor/sources/eden immutable, select exactly the two maintained C++ units.
# A missing delivery-cache root yields a valid empty IPC cache object, not a
# nullable VFS object. Directory enumeration reflects real BCAT contents.
if(PS5_NATIVE)
    set(EDEN_NATIVE_BCAT_ROOT
        "${PORT_ROOT}/vendor/encore-active/eden/src/core/hle/service/bcat")
    get_target_property(eden_native_bcat_sources core SOURCES)
    foreach(eden_bcat_name IN ITEMS service_creator delivery_cache_storage_service)
        set(eden_bcat_original "hle/service/bcat/${eden_bcat_name}.cpp")
        set(eden_bcat_active "${EDEN_NATIVE_BCAT_ROOT}/${eden_bcat_name}.cpp")
        if(NOT EXISTS "${eden_bcat_active}")
            message(FATAL_ERROR "Maintained native BCAT source missing: ${eden_bcat_active}")
        endif()
        list(FIND eden_native_bcat_sources "${eden_bcat_original}" eden_bcat_index)
        if(eden_bcat_index LESS 0)
            message(FATAL_ERROR "Native BCAT original source selection changed: ${eden_bcat_original}")
        endif()
        list(REMOVE_ITEM eden_native_bcat_sources "${eden_bcat_original}")
        list(APPEND eden_native_bcat_sources "${eden_bcat_active}")
    endforeach()
    set_property(TARGET core PROPERTY SOURCES "${eden_native_bcat_sources}")
    # Keep the service creator's ProgressServiceBackend object and the
    # private friend-access ABI consistent for every BCAT compilation unit.
    # The two maintained headers only add the legacy progress IPC member
    # and its friendship; the original vendor SDK remains immutable.
    set(EDEN_NATIVE_BCAT_HEADER_ROOT
        "${PORT_ROOT}/vendor/encore-active/eden/src")
    foreach(eden_bcat_header IN ITEMS
            "core/hle/service/bcat/service_creator.h"
            "core/hle/service/bcat/backend/backend.h")
        if(NOT EXISTS "${EDEN_NATIVE_BCAT_HEADER_ROOT}/${eden_bcat_header}")
            message(FATAL_ERROR "Native BCAT progress ABI header absent: ${eden_bcat_header}")
        endif()
    endforeach()
    target_include_directories(core BEFORE PRIVATE "${EDEN_NATIVE_BCAT_HEADER_ROOT}")
endif()

# NX is an ordinary production NS1/NS2 game container, with Lichii's
# verified NxFormat reader, real snapshot loader and read-only VFS.
# Both the canonical host and native core use the same NX loader owner.
# Keep the native ABI staging unchanged; the host uses its canonical headers.
set(EDEN_NS2_NX_ARCHIVE_ROOT
    "${PORT_ROOT}/vendor/encore-active/eden/src")
set(EDEN_NS2_NX_FORMAT_ROOT
    "${PORT_ROOT}/vendor/encore-active/eden/externals/nxformat")
foreach(eden_nx_required IN ITEMS
        "core/loader/nx.cpp"
        "core/loader/nx.h"
        "core/loader/loader.h"
        "core/file_sys/nx_content.cpp"
        "core/file_sys/decrypted_nca.h")
    if(NOT EXISTS "${EDEN_NS2_NX_ARCHIVE_ROOT}/${eden_nx_required}")
        message(FATAL_ERROR "Missing real NX runtime source ${eden_nx_required}")
    endif()
endforeach()
foreach(eden_nxformat_required IN ITEMS "nx_reader.hpp" "nx_session.hpp" "LICENSE")
    if(NOT EXISTS "${EDEN_NS2_NX_FORMAT_ROOT}/${eden_nxformat_required}")
        message(FATAL_ERROR "Missing real NxFormat source ${eden_nxformat_required}")
    endif()
endforeach()
if(PS5_NATIVE)
    if(NOT DEFINED EDEN_R23_STORAGE_HEADERS OR
       NOT EXISTS "${EDEN_R23_STORAGE_HEADERS}/core/hle/service/service.h")
        message(FATAL_ERROR "NX needs selected shared PS5 core ABI header root")
    endif()
    configure_file(
        "${EDEN_NS2_NX_ARCHIVE_ROOT}/core/loader/loader.h"
        "${EDEN_R23_STORAGE_HEADERS}/core/loader/loader.h" COPYONLY)
    target_include_directories(core BEFORE PUBLIC "${EDEN_R23_STORAGE_HEADERS}")
    target_include_directories(core BEFORE PRIVATE "${EDEN_NS2_NX_ARCHIVE_ROOT}")
endif()
target_include_directories(core SYSTEM BEFORE PRIVATE
    "${EDEN_NS2_NX_FORMAT_ROOT}")
target_sources(core PRIVATE
    "${EDEN_NS2_NX_ARCHIVE_ROOT}/core/loader/nx.cpp"
    "${EDEN_NS2_NX_ARCHIVE_ROOT}/core/file_sys/nx_content.cpp")
if(PS5_NATIVE)
    if(NOT TARGET libzstd_static)
        message(FATAL_ERROR "Native NX archive requires pinned shared zstd")
    endif()
    target_link_libraries(core PRIVATE libzstd_static)
else()
    # The canonical core already uses zstd::zstd and OpenSSL::Crypto.
    if(NOT TARGET zstd::zstd OR NOT TARGET OpenSSL::Crypto)
        message(FATAL_ERROR "Host NX archive requires canonical zstd and OpenSSL")
    endif()
endif()

# Same-path Encore files are NOT activated by presence alone.
# Native HLE/core overrides are selected explicitly by
# vendor/encore-active/eden/native-hle-overrides.cmake and the reviewed
# specialized selectors above. This preserves the canonical active tree while
# avoiding the broad source sweep removed by vendor 9e30408d after FC27
# regression. The configuration-only HLE owner gate proves native/non-native
# ownership for the declaration/definition mismatches exposed by run
# 46329077745.

# Select the complete reviewed shared compiler chains (integer bounds,
# numeric FP/TANH and coherent native LDG), not an unrestricted source sweep.
# Both native and portable targets must compile exactly one owner per unit.
set(eden_reviewed_shader_root "${PORT_ROOT}/vendor/encore-active/eden/src/shader_recompiler")
set(eden_reviewed_shader_units
    frontend/maxwell/translate/impl/bitfield_extract
    frontend/maxwell/translate/impl/bitfield_insert
    frontend/maxwell/translate/impl/integer_shift_left
    frontend/maxwell/translate/impl/integer_shift_right
    frontend/maxwell/translate/impl/floating_point_multi_function
    frontend/maxwell/translate/impl/load_store_memory
    frontend/ir/ir_emitter
    ir_opt/collect_shader_info_pass
    ir_opt/global_memory_to_storage_buffer_pass
    backend/spirv/emit_spirv_barriers
    backend/spirv/emit_spirv_floating_point
    backend/spirv/spirv_emit_context)
if(ENABLE_OPENGL)
    list(APPEND eden_reviewed_shader_units
        backend/glasm/emit_glasm_floating_point
        backend/glsl/emit_glsl_floating_point)
endif()
get_target_property(eden_reviewed_shader_sources shader_recompiler SOURCES)
foreach(eden_reviewed_unit IN LISTS eden_reviewed_shader_units)
    set(eden_reviewed_maintained "${eden_reviewed_shader_root}/${eden_reviewed_unit}.cpp")
    if(NOT EXISTS "${eden_reviewed_maintained}")
        message(FATAL_ERROR "Missing reviewed shader owner: ${eden_reviewed_unit}")
    endif()
    set(eden_reviewed_matches "${eden_reviewed_shader_sources}")
    list(FILTER eden_reviewed_matches INCLUDE REGEX "(^|/)${eden_reviewed_unit}[.]cpp$")
    list(LENGTH eden_reviewed_matches eden_reviewed_count)
    if(NOT eden_reviewed_count EQUAL 1)
        message(FATAL_ERROR "Expected one shader owner for ${eden_reviewed_unit}: ${eden_reviewed_matches}")
    endif()
    list(REMOVE_ITEM eden_reviewed_shader_sources "${eden_reviewed_matches}")
    list(APPEND eden_reviewed_shader_sources "${eden_reviewed_maintained}")
endforeach()
set_property(TARGET shader_recompiler PROPERTY SOURCES "${eden_reviewed_shader_sources}")

# Final shipping owner check: run AFTER every encore-active replacement.
# The launcher uses GL even when the guest uses RADV; G21 is a shared owner.
# Checking an earlier video_sources list cannot detect a later shadow/re-add.
if(PS5_NATIVE)
    function(eden_require_native_owner target expected owner_pattern)
        get_target_property(owners "${target}" SOURCES)
        list(FILTER owners INCLUDE REGEX "${owner_pattern}")
        list(LENGTH owners owner_count)
        if(NOT owner_count EQUAL 1 OR NOT "${owners}" STREQUAL "${expected}")
            message(FATAL_ERROR
                "Native ${target} owner mismatch: expected ${expected}; found ${owners}")
        endif()
    endfunction()
    set(eden_native_video_root "${PORT_ROOT}/vendor/encore-active/eden/src/video_core")
    set(eden_native_dispatch_root "${PORT_ROOT}/vendor/encore-active/eden/src/video_core")
    eden_require_native_owner(video_core "${eden_native_video_root}/gpu_gl_native.cpp"
        "(^|/)(gpu|gpu_gl_native|gpu_gl_native_dev|gpu_gl_host|gpu_gl_host_dev|gpu_vulkan)[.]cpp$")
    eden_require_native_owner(video_core "${eden_native_video_root}/gpu_thread.cpp"
        "(^|/)gpu_thread(_quiet|_dev)?[.]cpp$")
    eden_require_native_owner(video_core "${eden_native_dispatch_root}/control/scheduler.cpp"
        "(^|/)control/scheduler[.]cpp$")
    eden_require_native_owner(video_core "${eden_native_dispatch_root}/engines/puller.cpp"
        "(^|/)engines/puller[.]cpp$")
    eden_require_native_owner(video_core "${eden_native_video_root}/dma_pusher.cpp"
        "(^|/)dma_pusher[.]cpp$")
    foreach(unit IN ITEMS vulkan_rasterizer vk_graphics_pipeline_cost
            vk_compute_pipeline_cost vk_pipeline_cache_cost vk_texture_cache_cost
            vk_compute_pass_cost vulkan_swapchain)
        # These maintained fork files are not superseded by headless owners.
        # headless/vulkan.cmake stages the sole maintained owner directly; source
        # admission is structural and contains no per-file hash receipt.
        if(NOT EXISTS "${EDEN_ACTIVE_VULKAN}/${unit}.cpp"
           OR NOT EXISTS "${PORT_BUILD_DIR}/${unit}.cpp")
            message(FATAL_ERROR "Missing native Vulkan fork unit: ${unit}")
        endif()
        if(unit MATCHES "^vk_(.*)_cost$")
            set(upstream_name "vk_${CMAKE_MATCH_1}")
        elseif(unit STREQUAL "vulkan_rasterizer")
            set(upstream_name "vk_rasterizer")
        else()
            set(upstream_name "vk_swapchain")
        endif()
        eden_require_native_owner(video_core "${PORT_BUILD_DIR}/${unit}.cpp"
            "(^|/)(${unit}|${upstream_name})[.]cpp$")
    endforeach()
    foreach(unit IN ITEMS service_creator delivery_cache_storage_service)
        eden_require_native_owner(core "${EDEN_NATIVE_BCAT_ROOT}/${unit}.cpp"
            "(^|/)bcat/${unit}[.]cpp$")
    endforeach()
    message(STATUS "Encore final native GPU/BCAT source owners verified")
endif()

# The Linux qualification renderer uses the same maintained native Ampere
# capture/lowering units as the PS5 build, not a Maxwell-only shader reader.
# Keep the portable Vulkan builder/WSI and the native PS5 ABI independent.
if(EDEN_HOST_VULKAN AND NOT PS5_NATIVE)
    set(eden_host_ampere_root "${PORT_ROOT}/vendor/encore-active/eden/src")
    get_target_property(eden_host_shader_units shader_recompiler SOURCES)
    foreach(eden_host_ampere_unit IN ITEMS probe lower_bridge maxwell_image
            capture translation_cache maxwell_environment ir_bridge)
        set(eden_host_ampere_relative "frontend/ampere/${eden_host_ampere_unit}.cpp")
        set(eden_host_ampere_source
            "${eden_host_ampere_root}/shader_recompiler/${eden_host_ampere_relative}")
        if(NOT EXISTS "${eden_host_ampere_source}")
            message(FATAL_ERROR "Missing portable native shader owner: ${eden_host_ampere_relative}")
        endif()
        foreach(eden_host_existing IN LISTS eden_host_shader_units)
            if(eden_host_existing MATCHES "(^|/)${eden_host_ampere_relative}$")
                message(FATAL_ERROR "Duplicate portable native shader owner: ${eden_host_existing}")
            endif()
        endforeach()
        target_sources(shader_recompiler PRIVATE "${eden_host_ampere_source}")
    endforeach()
    get_target_property(eden_host_video_units video_core SOURCES)
    set(eden_host_pipeline_relative "renderer_vulkan/vk_pipeline_cache.cpp")
    if(NOT eden_host_pipeline_relative IN_LIST eden_host_video_units)
        message(FATAL_ERROR "Portable Vulkan pipeline owner changed")
    endif()
    set(eden_host_pipeline_source
        "${eden_host_ampere_root}/video_core/${eden_host_pipeline_relative}")
    set(eden_host_capture_source
        "${eden_host_ampere_root}/video_core/native_shader_capture.cpp")
    if(NOT EXISTS "${eden_host_pipeline_source}" OR NOT EXISTS "${eden_host_capture_source}")
        message(FATAL_ERROR "Missing maintained portable graphics shader owners")
    endif()
    foreach(eden_host_existing IN LISTS eden_host_video_units)
        if(eden_host_existing MATCHES "(^|/)native_shader_capture[.]cpp$")
            message(FATAL_ERROR "Duplicate portable native GMMU capture")
        endif()
    endforeach()
    list(REMOVE_ITEM eden_host_video_units "${eden_host_pipeline_relative}")
    list(APPEND eden_host_video_units "${eden_host_pipeline_source}" "${eden_host_capture_source}")
    set_property(TARGET video_core PROPERTY SOURCES "${eden_host_video_units}")
    set_property(SOURCE "${eden_host_pipeline_source}" "${eden_host_capture_source}"
        TARGET_DIRECTORY video_core APPEND PROPERTY COMPILE_DEFINITIONS EDEN_HOST_VULKAN=1)
endif()

# TestBench graphical stage receipts are enabled only on the canonical Linux
# runtime. Select the actual translation units rather than instrumenting the
# native PS5 renderer or enabling a second runtime path.
if(EDEN_HOST_VULKAN AND NOT PS5_NATIVE)
    function(eden_host_frame_trace_owner target suffix)
        get_target_property(units ${target} SOURCES)
        get_target_property(source_dir ${target} SOURCE_DIR)
        set(matches)
        foreach(unit IN LISTS units)
            if(unit MATCHES "(^|/)${suffix}$")
                list(APPEND matches "${unit}")
            endif()
        endforeach()
        list(LENGTH matches count)
        if(NOT count EQUAL 1)
            message(FATAL_ERROR "Host graphics trace owner ${target}/${suffix}: ${count} selected")
        endif()
        list(GET matches 0 unit)
        if(NOT IS_ABSOLUTE "${unit}")
            set(unit "${source_dir}/${unit}")
        endif()
        set_property(SOURCE "${unit}" TARGET_DIRECTORY ${target}
            APPEND PROPERTY COMPILE_DEFINITIONS EDEN_HOST_FRAME_TRACE=1)
    endfunction()
    # The canonical host copies the complete active source tree. Enable the
    # two existing wait/event owners, not a second kernel or native profile.
    eden_host_frame_trace_owner(core "hle/kernel/svc/svc_synchronization[.]cpp")
    eden_host_frame_trace_owner(core "hle/service/kernel_helpers[.]cpp")
    eden_host_frame_trace_owner(core "hle/service/am/service/graphics_supervisor[.]cpp")
    eden_host_frame_trace_owner(core "hle/service/vi/conductor[.]cpp")
    eden_host_frame_trace_owner(core "hle/service/nvnflinger/surface_flinger[.]cpp")
    eden_host_frame_trace_owner(core "hle/service/nvnflinger/hardware_composer[.]cpp")
    eden_host_frame_trace_owner(core "hle/service/nvnflinger/buffer_queue_consumer[.]cpp")
    eden_host_frame_trace_owner(core "hle/service/nvdrv/devices/nvdisp_disp0[.]cpp")
    eden_host_frame_trace_owner(video_core "gpu_vulkan[.]cpp")
    eden_host_frame_trace_owner(video_core "renderer_vulkan/renderer_vulkan[.]cpp")
    eden_host_frame_trace_owner(video_core "renderer_vulkan/vk_rasterizer[.]cpp")
    # Report the resolved native TIC image, not just its shader declaration.
    # This real active translation unit is host-only, leaving PS5 untouched.
    eden_host_frame_trace_owner(video_core "renderer_vulkan/vk_graphics_pipeline[.]cpp")
    # The native Ampere pipeline-cache owner is an absolute maintained source,
    # not a sibling of the portable relative VK units. Trace its real compiled
    # translation unit to diagnose absent shader stages; never select PS5.
    eden_host_frame_trace_owner(video_core "renderer_vulkan/vk_pipeline_cache[.]cpp")
    eden_host_frame_trace_owner(video_core "renderer_vulkan/present/layer[.]cpp")
    eden_host_frame_trace_owner(video_core "renderer_vulkan/vk_present_manager[.]cpp")
endif()
