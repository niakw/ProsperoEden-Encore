#!/usr/bin/env python3
"""P0 NS2: compile and execute the real Ampere ISA admission and AL2P/PHYS lowering."""
from pathlib import Path
import os, shutil, subprocess, tempfile

ROOT=Path(__file__).resolve().parents[2]
ACTIVE=ROOT/"vendor/encore-active/eden/src"
PINNED=ROOT/"vendor/sources/eden/src"
SRC=ROOT/"tools/ns2/test_ampere_physical_attributes.cpp"
LOWER=(ACTIVE/"shader_recompiler/frontend/ampere/lower_to_maxwell.h").read_text()
AST=(ACTIVE/"shader_recompiler/frontend/maxwell/translate/impl/load_store_attribute.cpp").read_text()
PROBE=(ACTIVE/"shader_recompiler/frontend/ampere/probe.cpp").read_text()
CMAKE=(ROOT/"headless/CMakeLists.txt").read_text()

assert LOWER.count("case 0x920: { // AL2P:")==1
assert "if (physical) return fail(index, \"native physical zero-vector store\");" in LOWER
assert 'void TranslatorVisitor::AST(u64 insn)' in AST
body=AST.split('void TranslatorVisitor::AST(u64 insn)',1)[1].split('void TranslatorVisitor::IPA(u64 insn)',1)[0]
assert 'throw NotImplementedException("Indexed store")' not in body
assert "HandleIndexed(*this, ast.index_reg, num_elements," in body
assert "ir.SetAttributeIndexed(final_offset" in body
assert "case 0x322: return &ReviewedPhysicalAst;" in PROBE
assert "EDEN_NS2_AMPERE_ROOT" in CMAKE and "lower_to_maxwell.h" in CMAKE
manifest=(ROOT/"vendor/encore-active/eden/tooling/active-tu-overrides.txt").read_text().splitlines()
assert "shader_recompiler/frontend/maxwell/translate/impl/load_store_attribute.cpp" in manifest
selected=(ACTIVE/"shader_recompiler/CMakeLists.txt").read_text()
assert selected.count("frontend/maxwell/translate/impl/load_store_attribute.cpp")==1

compilers=list(dict.fromkeys(x for x in (shutil.which("clang++"),shutil.which("g++")) if x))
assert compilers, "C++ host compiler missing"
with tempfile.TemporaryDirectory(prefix="encore-ampere-physical-") as directory:
    for compiler in compilers:
        exe=Path(directory)/Path(compiler).name.replace("+","p")
        command=[compiler,"-std=c++20","-O2","-Wall","-Wextra","-Werror",
                 "-fsanitize=undefined","-fno-sanitize-recover=all",
                 "-I"+str(ACTIVE),"-I"+str(PINNED),str(SRC),
                 str(ACTIVE/"shader_recompiler/frontend/ampere/probe.cpp"),
                 str(ACTIVE/"shader_recompiler/frontend/ampere/lower_bridge.cpp"),
                 "-o",str(exe)]
        build=subprocess.run(command,capture_output=True,text=True,timeout=140)
        assert build.returncode==0,(compiler,build.stderr[-4500:])
        env=os.environ.copy()
        run=subprocess.run([str(exe)],capture_output=True,text=True,timeout=30,env=env)
        assert run.returncode==0,(compiler,run.stdout[-800:],run.stderr[-3500:])
        assert "P0_AMPERE_PHYSICAL_ATTRIBUTE_PASS" in run.stdout
        print("P0_AMPERE_PHYSICAL_ATTRIBUTE_HOST_PASS",Path(compiler).name,flush=True)
