#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-or-later
set -euo pipefail
mode=${1:-all}
if [[ $# -gt 1 || ( "$mode" != all && "$mode" != --configure-only && "$mode" != --runtime-only ) ]]; then
    echo "Usage: $0 [--configure-only | --runtime-only]" >&2
    exit 2
fi
root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P)
base_path=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin
darwin_zlib_include=
darwin_zlib_library=
darwin_icu_root=
if [[ $(uname -s) == Darwin && -d /opt/homebrew/opt/llvm@18/bin ]]; then
    shim="$root/.local/llvm18-bin"
    mkdir -p "$shim"
    for tool in clang++ ld.lld llvm-ar llvm-ranlib llvm-nm llvm-readobj llvm-objcopy; do
        [[ -x /opt/homebrew/opt/llvm@18/bin/$tool ]] || continue
        ln -sf "/opt/homebrew/opt/llvm@18/bin/$tool" "$shim/${tool}-18"
    done
    export PATH="$shim:/opt/homebrew/opt/llvm@18/bin:/opt/homebrew/bin:/opt/homebrew/sbin:$base_path"
    [[ -d /opt/homebrew/opt/zlib/include ]] && darwin_zlib_include=-DZLIB_INCLUDE_DIR=/opt/homebrew/opt/zlib/include
    [[ -f /opt/homebrew/opt/zlib/lib/libz.dylib ]] && darwin_zlib_library=-DZLIB_LIBRARY=/opt/homebrew/opt/zlib/lib/libz.dylib
    [[ -d /opt/homebrew/opt/icu4c@78 ]] && darwin_icu_root=-DICU_ROOT=/opt/homebrew/opt/icu4c@78
else
    export PATH="$base_path"
fi
cd "$root"
mkdir -p .local build/headless-host build/fixture
# Host staging must never modify the source cache used by the native PS5 build.
# A vendor change gets a new owned source tree; no deletion of an existing
# native or host cache, even when two development tasks run concurrently.
vendor_sha=$(git -C vendor rev-parse HEAD)
expected_vendor=$(git ls-tree HEAD vendor | awk '$1 == "160000" {print $3}')
[[ -n "$expected_vendor" && "$vendor_sha" == "$expected_vendor" ]] || {
    echo "Host vendor checkout differs from engine gitlink" >&2
    exit 1
}
[[ -z "$(git -C vendor status --porcelain --untracked-files=no)" ]] || {
    echo "Host vendor checkout has modified tracked files" >&2
    exit 1
}
engine_sha=$(git rev-parse HEAD)
cache_parent="${XDG_CACHE_HOME:-$HOME/.cache}"
mkdir -p "$cache_parent"
cache_parent=$(cd "$cache_parent" && pwd -P)
cache_key=$(printf '%s\n%s\n' "$root" "$vendor_sha" | sha256sum | cut -c1-24)
scratch="$cache_parent/encore-linux-headless.$cache_key"
mkdir -p "$scratch"
[[ ! -L "$scratch" ]] || exit 1
if ! mkdir "$scratch/.host-build-lock"; then
    echo "Host build cache already in use: $scratch" >&2
    exit 1
fi
trap 'rmdir "$scratch/.host-build-lock"' EXIT
if [[ ! -f "$scratch/owner" ]]; then
    printf '%s\n' "$root" > "$scratch/owner"
fi
[[ "$(cat "$scratch/owner")" == "$root" ]]
eden="$scratch/source"
active_eden="$root/vendor/encore-active/eden"
if [[ ! -e "$scratch/source-ready" ]]; then
    [[ ! -e "$eden" ]] || {
        echo "Incomplete host cache at $eden; refusing to overwrite" >&2
        exit 1
    }
    stage=$(mktemp -d "$scratch/staging.XXXXXX")
    cp -a "$active_eden/." "$stage/"
    printf '%s\n' '5f142c7926d0c7fcbbd0ce30794d72f638a43b2a' > "$stage/GIT-COMMIT"
    printf '%s\n' 'ps5-headless-encore-active-host' > "$stage/GIT-REFSPEC"
    python3 -B tools/check-encore-active-eden-source-closure.py --staged "$stage"
    python3 -B tools/vendor-eden-cpm.py --stage "$stage"
    python3 -B tools/stage-lz4-cmake-policy.py "$stage"
    mv "$stage" "$eden"
    printf '%s\n' "$vendor_sha" > "$scratch/source-ready"
fi
[[ "$(cat "$scratch/source-ready")" == "$vendor_sha" && ! -L "$eden" ]]
python3 -B tools/check-encore-active-eden-source-closure.py --staged "$eden"
# System FFmpeg on the host avoids rewriting the canonical Eden CMake owner.
# This is intentionally a host dependency, not the native PS5 FFmpeg.
build_label="$(python3 -B "$root/tools/ci/derive-encore-build-label.py")"
cmake -S "$eden" -B "$scratch/build" -G Ninja \
    -DPS5_NATIVE=OFF -DEDEN_LAUNCHER_BUILD_LABEL="$build_label" -DCMAKE_EXPORT_COMPILE_COMMANDS=ON \
    ${darwin_zlib_include:+"$darwin_zlib_include"} \
    ${darwin_zlib_library:+"$darwin_zlib_library"} \
    ${darwin_icu_root:+"$darwin_icu_root"} \
    -DCMAKE_C_COMPILER=clang-18 -DCMAKE_CXX_COMPILER=clang++-18 \
    -DCMAKE_BUILD_TYPE=Release -DENABLE_LTO=OFF -DCMAKE_EXE_LINKER_FLAGS= -DEDEN_HOST_ASAN=OFF \
    -DEDEN_SHARED_JIT=OFF -DEDEN_JIT_COMPILE_BATCH=OFF \
    -DCMAKE_PROJECT_yuzu_INCLUDE="$root/headless/inject.cmake" \
    -DENABLE_QT=OFF -DYUZU_CMD=OFF -DYUZU_ROOM=OFF -DYUZU_ROOM_STANDALONE=OFF \
    -DYUZU_TESTS=OFF -DBUILD_TESTING=OFF -DENABLE_OPENGL=OFF -DENABLE_CUBEB=OFF \
    -DENABLE_WEB_SERVICE=OFF -DENABLE_LIBUSB=OFF -DYUZU_CRASH_DUMPS=OFF \
    -DYUZU_USE_EXTERNAL_FFMPEG=OFF -DYUZU_USE_BUNDLED_FFMPEG=OFF -DENABLE_WERROR=OFF -Dzstd_FORCE_BUNDLED=ON \
    -DBoost_FORCE_BUNDLED=ON -Dfmt_FORCE_BUNDLED=ON \
    -DDYNARMIC_ENABLE_NO_EXECUTE_SUPPORT=ON -DDYNARMIC_IGNORE_ASSERTS=OFF \
    -DSDL_UNIX_CONSOLE_BUILD=ON -DSDL_X11=OFF -DSDL_WAYLAND=OFF \
    -DSDL_OPENGL=OFF -DSDL_OPENGLES=OFF -DSDL_RENDER=OFF -DSDL_GPU=OFF
python3 -B "$root/tools/check-encore-active-eden-source-closure.py" \
    --staged "$eden" --compile-commands "$scratch/build/compile_commands.json"
[[ "$(git rev-parse HEAD)" == "$engine_sha" && "$(git -C vendor rev-parse HEAD)" == "$vendor_sha" ]]
printf 'engine=%s\nvendor=%s\nprofile=host-not-ps5\n' "$engine_sha" "$vendor_sha" \
    > build/headless-host/configure-source-pair.txt
cp "$scratch/build/compile_commands.json" build/headless-host/compile_commands.json
echo "ENCORE_HOST_CANONICAL_CONFIGURE_PASS engine=$engine_sha vendor=$vendor_sha"
if [[ "$mode" == --configure-only ]]; then
    exit 0
fi
if [[ "$mode" == --runtime-only ]]; then
    cmake --build "$scratch/build" --target eden-headless --parallel "${EDEN_BUILD_JOBS:-2}"
    [[ "$(git rev-parse HEAD)" == "$engine_sha" && "$(git -C vendor rev-parse HEAD)" == "$vendor_sha" ]]
    cp "$scratch/build/bin/eden-headless" build/headless-host/eden-headless
    { cat build/headless-host/configure-source-pair.txt; sha256sum build/headless-host/eden-headless; } > build/headless-host/source-pair.txt
    echo "ENCORE_HOST_RUNTIME_LINK_PASS engine=$engine_sha vendor=$vendor_sha"
    exit 0
fi
bash tools/build-core-fixture.sh
python3 -B "$root/headless/check_slab_lifetime.py" \
    "$eden/src/core/hle/kernel/slab_helpers.h"
cmake --build "$scratch/build" --target eden-headless eden-romfs-check eden-devices-check eden-scalar-check eden-memory-check eden-ryujinx-check eden-shader-cache-check eden-mods-check eden-settings-check -j 6
python3 -B "$root/tools/check-sparse-header.py" "$scratch/build"
python3 -B "$root/tools/check-heap-growth.py"
python3 -B "$root/tools/check-crash-report.py"
python3 -B "$root/tools/check-encore-ncz-sources.py"
python3 -B "$root/tools/check-ncz.py"
"$scratch/build/bin/eden-scalar-check"
"$scratch/build/bin/eden-memory-check"
python3 -B "$root/headless/check_audio_shutdown.py" "$scratch/build/headless/core.cpp"
"$scratch/build/bin/eden-romfs-check"
"$scratch/build/bin/eden-ryujinx-check"
"$scratch/build/bin/eden-shader-cache-check"
"$scratch/build/bin/eden-mods-check"
"$scratch/build/bin/eden-settings-check"
bash tools/check-headless-devices.sh "$scratch"
[[ "$(git rev-parse HEAD)" == "$engine_sha" && "$(git -C vendor rev-parse HEAD)" == "$vendor_sha" ]]
cp "$scratch/build/bin/eden-headless" build/headless-host/eden-headless
cp "$scratch/build/compile_commands.json" build/headless-host/compile_commands.json
{ cat build/headless-host/configure-source-pair.txt; sha256sum build/headless-host/eden-headless; } > build/headless-host/source-pair.txt
