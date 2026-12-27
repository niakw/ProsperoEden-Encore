#!/usr/bin/env python3
"""Host guard for MKW Ampere VprsTableIndex (attribute 23) fallback."""
from pathlib import Path
import os
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[2]
EDEN = ROOT / 'vendor/encore-active/eden/src'
TEST = ROOT / 'tools/ns2/test_native_vprs_fallback.cpp'
FMT = ROOT / 'vendor/sources/eden-cpm/fmt/12.1.0/include'

attribute = (EDEN / 'shader_recompiler/frontend/ir/attribute.h').read_text()
assert attribute.count('SRIR_ATTRIBUTE_ELEM(VprsTableIndex, 23)') == 1
assert attribute.index('SRIR_ATTRIBUTE_ELEM(VprsTableIndex, 23)') < attribute.index(
    'SRIR_ATTRIBUTE_ELEM(PrimitiveId, 24)')

spirv = (EDEN / 'shader_recompiler/backend/spirv/emit_spirv_context_get_set.cpp').read_text()
output_attr = spirv.split('std::optional<OutAttr> OutputAttrPointer(', 1)[1].split(
    'Id GetCbuf(', 1)[0]
vprs_case = output_attr.split('case IR::Attribute::VprsTableIndex:', 1)[1].split(
    'default:', 1)[0]
assert 'return std::nullopt;' in vprs_case
set_attr = spirv.split('void EmitSetAttribute(', 1)[1].split(
    'Id EmitGetAttributeIndexed', 1)[0]
assert set_attr.index('attr == IR::Attribute::VprsTableIndex') < set_attr.index(
    'Native shader output attribute {} unavailable')
allow = set_attr.split('if (attr == IR::Attribute::VprsTableIndex)', 1)[1].split('}', 1)[0]
assert 'return;' in allow

assert (EDEN / 'video_core/native_vprs.h').is_file()
for name in ('vk_graphics_pipeline.cpp', 'vk_graphics_pipeline_cost.cpp'):
    source = (EDEN / 'video_core/renderer_vulkan' / name).read_text()
    assert '#include "video_core/native_vprs.h"' in source, name
    assert source.count('info.stores[Shader::IR::Attribute::VprsTableIndex]') == 1, name
    body = source.split('bool GraphicsPipeline::ConfigureImpl', 1)[1]
    boundary = (
        '    boost::container::small_vector<VideoCommon::ImageViewInOut, 64> views;'
        if name == 'vk_graphics_pipeline.cpp' else
        '    // Reuse storage even for common'
    )
    gate = body.split(boundary, 1)[0]
    for anchor in (
        'CaptureGraphicsTicket(maxwell3d)',
        'Tegra::ClassifyNativeVprs(controls, rates_a, rates_b)',
        'state.AllowsFullRate(writes)',
        'Native VPRS uses full pixel rate',
        'VPRS table-index output requires native graphics state',
        'unsafe native VPRS full-rate fallback',
    ):
        assert gate.count(anchor) == 1, (name, anchor)
    for guard in (
        'if (!native_graphics) {',
        'if (!state.AllowsFullRate(writes)) {',
    ):
        at = gate.index(guard)
        assert 'return false;' in gate[at:at + 600], (name, guard)
    assert gate.index('if (!native_graphics) {') < gate.index('0x2a00 / 4')
    assert gate.index('0x2a00 / 4') < gate.index('state.AllowsFullRate(writes)')

env = dict(os.environ)
with tempfile.TemporaryDirectory(prefix='encore-native-vprs-') as temp:
    compilers = list(dict.fromkeys(filter(None, (shutil.which('clang++'), shutil.which('g++')))))
    assert compilers
    for compiler in compilers:
        for opt in (0, 2):
            exe = Path(temp) / f'{Path(compiler).name}-{opt}'
            args = [
                compiler, '-std=c++20', f'-O{opt}', '-Wall', '-Wextra', '-Werror',
                '-pedantic', '-fsanitize=undefined', '-fno-sanitize-recover=all',
                '-DFMT_HEADER_ONLY', '-I' + str(FMT), '-I' + str(EDEN),
                str(TEST), '-o', str(exe),
            ]
            built = subprocess.run(args, capture_output=True, text=True, env=env, timeout=60)
            assert built.returncode == 0, (compiler, built.stderr[-3000:])
            run = subprocess.run([str(exe)], capture_output=True, text=True, env=env, timeout=15)
            assert run.returncode == 0, (compiler, run.stderr[-2000:])
            print('NATIVE_VPRS_FALLBACK_HOST_PASS', Path(compiler).name, f'O{opt}', flush=True)
