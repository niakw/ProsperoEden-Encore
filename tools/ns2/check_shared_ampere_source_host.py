#!/usr/bin/env python3
"""Verify P0.2 Ampere selection while preserving one shared PS5 BufferCache class ABI."""
from pathlib import Path
import os
import platform
import re
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[2]
cmake = (ROOT / "headless/CMakeLists.txt").read_text()
section = cmake.split("# P0.2: Compile the same native Ampere-to-Maxwell frontend", 1)[1].split("# N3m: compile a renderer-callable", 1)[0]
assert "set(EDEN_SHARED_NS2_AMPERE_CORE OFF)" in section
assert "if(PS5_NATIVE AND" in section
assert "EDEN_REVIEWED_DUAL_NPDM AND EDEN_PS5_VULKAN)" in section
assert "if(EDEN_SHARED_NS2_AMPERE_CORE)" in section
assert 'EDEN_NS2_AMPERE_PROBE_EXPERIMENTAL' not in section
shared=section.split('if(EDEN_SHARED_NS2_AMPERE_CORE)',1)[1]
assert "EDEN_NS2_SHADER_RESOURCE_ROOT" in shared
assert "PORT_BUILD_DIR" in shared
assert shared.count("target_include_directories(")>=3
assert not re.search(r"target_include_directories\([^)]*EDEN_NS2_SHADER_RESOURCE_ROOT",shared)
assert 'configure_file(' in shared
# The shared ISA adapter never selects the stale alternate BufferCache class.
# The maintained PS5 BufferCache selected earlier in CMake owns the 32-slot ABI.
assert 'target_include_directories(shader_recompiler BEFORE PRIVATE "${EDEN_NS2_SHADER_RESOURCE_ROOT}")' not in shared
assert "EDEN_MAINTAINED_BUFFER_BASE" in cmake

pinned=(ROOT/"vendor/sources/eden/src/shader_recompiler/frontend/ir/attribute.h").read_text()
reviewed=(ROOT/"vendor/encore-active/eden/src/shader_recompiler/frontend/ir/attribute.h").read_text()
assert pinned.count("attribute <= Attribute::Generic31X") == 1
assert reviewed.count("attribute <= Attribute::Generic31W") == 1
assert reviewed.count("SRIR_ATTRIBUTE_ELEM(VprsTableIndex, 23)") == 1
assert reviewed.replace(
    "    SRIR_ATTRIBUTE_ELEM(VprsTableIndex, 23) \\\n", "").replace(
    "    // Generic31 is a complete vec4, not X only. Y/Z/W carry the final\n"
    "    // vertex/geometry varying and must be classified like slots 0..30.\n"
    "    return attribute >= Attribute::Generic0X && attribute <= Attribute::Generic31W;",
    "    return attribute >= Attribute::Generic0X && attribute <= Attribute::Generic31X;") == pinned
pinned_buffer=(ROOT/"vendor/sources/eden/src/video_core/buffer_cache/buffer_cache_base.h").read_text()
selected_buffer=(ROOT/"vendor/encore-active/eden/src/video_core/buffer_cache/buffer_cache_base.h").read_text()
alternate_buffer=(ROOT/"vendor/encore-active/eden/src/video_core/buffer_cache/buffer_cache_base.h").read_text()
assert "NUM_STORAGE_BUFFERS = 16" in pinned_buffer
assert "NUM_STORAGE_BUFFERS = static_cast<u32>(Shader::Info::MAX_SSBOS)" in selected_buffer
assert 'static_assert(NUM_STORAGE_BUFFERS <= 64, "storage-buffer bitmasks must fit u64");' in selected_buffer
assert "NUM_STORAGE_BUFFERS = static_cast<u32>(Shader::Info::MAX_SSBOS)" in alternate_buffer

selector=section[section.index('set(EDEN_SHARED_NS2_AMPERE_CORE OFF)'):section.index(
    'if(EDEN_SHARED_NS2_AMPERE_CORE)')]
with tempfile.TemporaryDirectory(prefix='encore-ampere-selector-') as tmp:
    script=Path(tmp)/'select.cmake'
    for native,npdm,vulkan,expected in (
        (True,True,True,'ON'),
        (False,True,True,'OFF'),
        (True,False,True,'OFF'),
        (True,True,False,'OFF'),
    ):
        variables=(('PS5_NATIVE',native),('EDEN_REVIEWED_DUAL_NPDM',npdm),
                   ('EDEN_PS5_VULKAN',vulkan))
        script.write_text('\n'.join(
            f"set({name} {'ON' if val else 'OFF'})" for name,val in variables)
            +'\n'+selector+'\nmessage(STATUS "SHARED_AMPERE=${EDEN_SHARED_NS2_AMPERE_CORE}")\n')
        result=subprocess.run(['cmake','-P',str(script)],capture_output=True,text=True,timeout=15)
        assert result.returncode==0 and 'SHARED_AMPERE='+expected in result.stdout,(result.stdout,result.stderr)
print('P0_2_UNIFIED_AMPERE_SELECTOR_PASS ps5_npdm_vulkan=ON host=OFF')

ampere=ROOT/"vendor/encore-active/eden/src"
files=(
    "shader_recompiler/frontend/ampere/probe.cpp",
    "shader_recompiler/frontend/ampere/lower_bridge.cpp",
    "shader_recompiler/frontend/ampere/maxwell_image.cpp",
    "shader_recompiler/frontend/ampere/capture.cpp",
    "shader_recompiler/frontend/ampere/translation_cache.cpp",
    "shader_recompiler/frontend/ampere/maxwell_environment.cpp",
    "shader_recompiler/frontend/ampere/ir_bridge.cpp",
    "video_core/native_shader_capture.cpp",
)
compiler=shutil.which("clang++")
assert compiler
deps=ROOT/"vendor/sources/eden-cpm"
# Real shipping shared shader headers define Task/Mesh and mesh-stage
# metadata. The pinned Eden headers are deliberately retained for NS1,
# but may not shadow the selected NS2 shader graph for these native TUs.
includes=[ROOT/"vendor/encore-active/eden/src",
          ROOT/"vendor/sources/eden/src",ampere,deps/"fmt/12.1.0/include",
          ROOT/"vendor/encore-active/eden/src",
          ROOT/"vendor/encore-active/eden/src",
          ROOT/"vendor/encore-active/eden/src",
          ROOT/"vendor/encore-active/eden/src"]
includes+=sorted((deps/"boost/boost-1.90.0/libs").glob("*/include"))
assert len(includes)>100
cmd=[compiler,"-std=c++20","-O0","-fsyntax-only","-DPS5_NATIVE=1",
     *["-I"+str(path) for path in includes]]
env=os.environ.copy()
if platform.system()=="Darwin":
    sdk=Path("/Library/Developer/CommandLineTools/SDKs/MacOSX26.5.sdk")
    assert (sdk/"usr/include/c++/v1/__thread/jthread.h").is_file()
    env["SDKROOT"]=str(sdk)
    cmd+=["-target","arm64-apple-macos15","-nostdinc++","-isystem",
          str(sdk/"usr/include/c++/v1")]
for name in files:
    assert (ampere/name).is_file()
    result=subprocess.run(cmd+[str(ampere/name)],capture_output=True,text=True,env=env,timeout=90)
    assert result.returncode==0,(name,result.stderr[-5000:])
    print("P0_2_REAL_AMPERE_OWNER_PASS",name)
print("P0_2_SHARED_AMPERE_COMPILE_ONLY_PASS units=8 selected_shared_cache=32 pinned_snapshot=16 ps5=NOT_TESTED")
