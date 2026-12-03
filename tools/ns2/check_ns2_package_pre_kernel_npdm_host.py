#!/usr/bin/env python3
"""P1.1: real pre-kernel NPDM reader, for extracted, NSP, XCI and NCA.

Extract the shipping C++ owner intact; use synthetic stand-in content objects
(no actual game, keys or console); cover malformed/absent metadata and NS1.
"""
from pathlib import Path
import os, shutil, subprocess, tempfile

ROOT=Path(__file__).resolve().parents[2]
source=(ROOT/"vendor/encore-active/eden/src/core/core.cpp").read_text()
begin="[[nodiscard]] bool IsSwitch2LaunchProgram("
end="\n} // namespace"
assert source.count(begin)==1
helper=begin+source.split(begin,1)[1].split(end,1)[0]
nro_source=(ROOT/"vendor/encore-active/eden/src/core/loader/nro.cpp").read_text()
nro_begin="static bool NroTargetsSwitch2("
nro_end="bool AppLoader_NRO::IsSwitch2Nro("
assert nro_source.count(nro_begin)==1 and nro_source.count(nro_end)==1
nro_parser=nro_begin+nro_source.split(nro_begin,1)[1].split(nro_end,1)[0]
assert "Loader::AppLoader_NRO::IsSwitch2Nro(file)" in helper
assert "patch_manager.PatchExeFS(std::move(exefs), false)" in source
nca_source=(ROOT/"vendor/encore-active/eden/src/core/loader/nca.cpp").read_text()
resolver_begin="FileSys::VirtualDir AppLoader_NCA::ResolveProgramExeFS("
assert nca_source.count(resolver_begin)==1
resolver=resolver_begin+nca_source.split(resolver_begin,1)[1].split("\n}",1)[0]+"\n}"
assert "ResolveProgramExeFS(*nca, system.GetContentProvider())" in nca_source
assert "ResolveProgramExeFS(*program, *content_provider)" in helper
# PS5 library launches loose ExeFS by ".../exefs/main". Generation detection
# must resolve main.npdm from that launched file's VFS parent before the kernel.
assert 'Common::SplitPath(filepath, &launch_dir, &launch_filename, nullptr);' in source
assert 'launch_filename == "main" ? launch_dir' in source
assert 'virtual_filesystem->OpenDirectory(npdm_dir, FileSys::OpenMode::Read)' in source
assert source.index('exefs_dir->GetFile("main.npdm")') < source.index("InitializeKernel(system)")
for required in ("Loader::FileType::NSP","Loader::FileType::XCI",
                 "Loader::FileType::NCA","metadata.Load(npdm)",
                 "metadata.IsSwitch2()", "EDEN_NS2_PREKERNEL_NPDM",
                 "GetSecurePartitionNSP()","GetExeFS()", "direct_extracted_npdm"):
    assert required in helper

cpp=r"""
#include <algorithm>
#include <cassert>
#include <cstddef>
#include <cstdint>
#include <cstdio>
#include <functional>
#include <memory>
#include <optional>
#include <stdexcept>
#include <span>
#include <string>
#include <utility>
#include <vector>
using u64=std::uint64_t;
using u8=std::uint8_t;
using u32=std::uint32_t;
namespace Common {
constexpr u32 MakeMagic(char a,char b,char c,char d) {
    return u32(u8(a)) | (u32(u8(b)) << 8) | (u32(u8(c)) << 16) | (u32(u8(d)) << 24);
}
}
__NRO_PARSER__
namespace Loader {
enum class ResultStatus { Success, Error };
enum class FileType { Error, Unknown, NSP, XCI, NCA, NX, NRO, NAX, DeconstructedRomDirectory };
}
namespace FileSys {
struct Dir; struct File;
using VirtualFile=std::shared_ptr<File>;
using VirtualDir=std::shared_ptr<Dir>;
enum class ContentRecordType { Program };
enum class NCAContentType { Program, Control };
u64 GetUpdateTitleID(u64 id) { return id+1; }
struct File {
    Loader::FileType kind{Loader::FileType::Unknown};
    VirtualDir directory{},exefs{};
    VirtualFile program{},secure{};
    bool valid{true},is_second{},throwing{},late_error{},nup{},nup_mounted{true},nx{};
    u8 nx_platform{};
    bool extracted{}, non_program{};
    std::string name{"test"};
    std::string GetName() const { return name; }
    std::vector<u8> nro_bytes;
    std::size_t GetSize() const { return 256; }
    u64 title{0x100};
    VirtualDir GetContainingDirectory() const { return directory; }
};
struct Dir {
    VirtualFile npdm;
    VirtualFile GetFile(const std::string& key) const {
        return key=="main.npdm" ? npdm : nullptr;
    }
};
struct ProgramMetadata {
    bool second{};
    Loader::ResultStatus Load(const VirtualFile& npdm) {
        if (!npdm || !npdm->valid) return Loader::ResultStatus::Error;
        second=npdm->is_second;
        return npdm->late_error ? Loader::ResultStatus::Error : Loader::ResultStatus::Success;
    }
    bool IsSwitch2() const { return second; }
    u64 GetTitleID() const { return 0x100; }
    Loader::ResultStatus Reload(const VirtualFile& npdm) { return Load(npdm); }
};
struct NCA {
    VirtualFile file;
    explicit NCA(VirtualFile f) : file(std::move(f)) {}
    Loader::ResultStatus GetStatus() const {
        return file && file->valid ? Loader::ResultStatus::Success : Loader::ResultStatus::Error;
    }
    VirtualDir GetExeFS() const { return file ? file->exefs : nullptr; }
    u64 GetTitleId() const { return file->title; }
    NCAContentType GetType() const { return file->non_program ? NCAContentType::Control : NCAContentType::Program; }
};
struct ContentProvider {
    VirtualFile update;
    mutable unsigned calls{};
    std::unique_ptr<NCA> GetEntry(u64 id, ContentRecordType type) const {
        assert(id==GetUpdateTitleID(0x100) && type==ContentRecordType::Program);
        ++calls;
        return update ? std::make_unique<NCA>(update) : nullptr;
    }
};
struct NSP {
    VirtualFile file;
    NSP(VirtualFile f,u64,std::size_t) : file(std::move(f)) {}
    Loader::ResultStatus GetStatus() const {
        return file && file->valid ? Loader::ResultStatus::Success : Loader::ResultStatus::Error;
    }
    bool IsExtractedType() const { return file && file->extracted; }
    VirtualDir GetExeFS() const { return file ? file->exefs : nullptr; }
    u64 GetProgramTitleID() const { return file->title; }
    std::shared_ptr<NCA> GetNCA(u64 id,ContentRecordType type) const {
        assert(type==ContentRecordType::Program);
        if (!file->program || id!=file->title) return {};
        return std::make_shared<NCA>(file->program);
    }
};
struct NAX {
    VirtualFile file;
    explicit NAX(VirtualFile f):file(std::move(f)){}
    Loader::ResultStatus GetStatus() const {
        return file && file->valid ? Loader::ResultStatus::Success : Loader::ResultStatus::Error;
    }
    std::unique_ptr<NCA> AsNCA() const {
        return file && file->program ? std::make_unique<NCA>(file->program) : nullptr;
    }
};
struct XCI {
    VirtualFile file;
    u64 id{};
    std::size_t index{};
    XCI(VirtualFile f,u64 program,std::size_t i):file(std::move(f)),id(program),index(i){}
    Loader::ResultStatus GetStatus() const {
        return file && file->valid ? Loader::ResultStatus::Success : Loader::ResultStatus::Error;
    }
    std::shared_ptr<NSP> GetSecurePartitionNSP() const {
        return file->secure ? std::make_shared<NSP>(file->secure,id,index) : nullptr;
    }
    u64 GetProgramTitleID() const { return file->secure?file->secure->title:0; }
};
}
namespace Loader {
struct AppLoader_NCA {
    static FileSys::VirtualDir ResolveProgramExeFS(const FileSys::NCA& program,
                                                   const FileSys::ContentProvider& installed);
};
__RESOLVER__
FileType IdentifyFile(const FileSys::VirtualFile& file) {
    if (file->throwing) throw std::runtime_error("bad container");
    return file->kind;
}
struct AppLoader_NRO {
    static FileType IdentifyType(const FileSys::VirtualFile& file) {
        return file && file->kind == FileType::NRO ? FileType::NRO : FileType::Error;
    }
    static bool IsSwitch2Nro(const FileSys::VirtualFile& file) {
        return file && NroTargetsSwitch2(file->nro_bytes, file->nro_bytes.size());
    }
};
struct AppLoader_NX {
    struct ProgramPlatform { u64 program_id; u8 platform; };
    static FileType IdentifyType(const FileSys::VirtualFile& file) {
        return file && file->nx ? FileType::NX : FileType::Error;
    }
    static std::optional<ProgramPlatform> ReadProgramPlatform(
        const FileSys::VirtualFile& file, u64 program_id) {
        if (!file || !file->nx || (file->nx_platform != 1 && file->nx_platform != 2))
            return std::nullopt;
        return ProgramPlatform{program_id, file->nx_platform};
    }
};
}
// NUP follows the source-selected native bridge, not an extension heuristic.
namespace Eden::NupV1::Native {
bool HasNupV1Header(const FileSys::VirtualFile& file) {
    return file && file->nup;
}
struct Mount {
    FileSys::VirtualFile file;
    static std::shared_ptr<Mount> Open(const FileSys::VirtualFile& source) {
        return source && source->nup_mounted
            ? std::make_shared<Mount>(Mount{source}) : nullptr;
    }
};
struct ContentSet {
    explicit ContentSet(std::shared_ptr<Mount> mount_) : mount(std::move(mount_)) {}
    FileSys::VirtualDir ExeFS() const { return mount ? mount->file->exefs : nullptr; }
    std::shared_ptr<Mount> mount;
};
}
// The production logger is tested in the SDK syntax gate. This isolated
// source-extracted fixture must evaluate the real arguments, without needing
// the full Core logging category implementation.
template<typename... Args> void CheckLogArgs(Args&&...) {}
#define LOG_INFO(category, ...) CheckLogArgs(__VA_ARGS__)
__HELPER__
int main() {
    using namespace FileSys;
    auto npdm2=std::make_shared<File>(); npdm2->is_second=true;
    auto npdm1=std::make_shared<File>();
    auto dir2=std::make_shared<Dir>();dir2->npdm=npdm2;
    auto dir1=std::make_shared<Dir>();dir1->npdm=npdm1;
    auto prog=std::make_shared<File>();prog->kind=Loader::FileType::NCA;prog->exefs=dir2;
    auto pkg=std::make_shared<File>();pkg->kind=Loader::FileType::NSP;pkg->title=0x200;pkg->program=prog;
    auto card=std::make_shared<File>();card->kind=Loader::FileType::XCI;card->secure=pkg;
    auto extracted=std::make_shared<File>();
    // Reproduce the PS5 extracted-ExeFS boundary: a bootable main file can
    // arrive without a preserved containing-directory owner. The direct NPDM
    // resolved from the launch directory must still select Switch 2.
    assert(IsSwitch2LaunchProgram(extracted,npdm2,0,0));
    assert(IsSwitch2LaunchProgram(prog,{},0,0));
    assert(IsSwitch2LaunchProgram(pkg,{},0x200,0));
    assert(IsSwitch2LaunchProgram(card,{},0x200,0));
    auto nup=std::make_shared<File>();nup->nup=true;nup->exefs=dir2;
    assert(IsSwitch2LaunchProgram(nup,{},0,0));
    nup->nup_mounted=false;
    assert(!IsSwitch2LaunchProgram(nup,{},0,0));
    nup->nup_mounted=true;
    nup->exefs=dir1;
    assert(!IsSwitch2LaunchProgram(nup,{},0,0));
    nup->exefs=dir2;
    auto nx=std::make_shared<File>();nx->nx=true;nx->nx_platform=2;
    assert(IsSwitch2LaunchProgram(nx,{},0x400,0));
    nx->nx_platform=1;
    assert(!IsSwitch2LaunchProgram(nx,{},0x100,0));
    nx->nx_platform=0;
    assert(!IsSwitch2LaunchProgram(nx,{},0x400,0));
    nx->nx=false;
    assert(!IsSwitch2LaunchProgram(nx,{},0x400,0));
    // Real NRO parser over synthetic startup records. An adjacent NS2
    // NPDM must not override a legacy NRO's own declared target.
    auto nro=std::make_shared<File>();nro->kind=Loader::FileType::NRO;
    nro->directory=dir2;
    nro->nro_bytes.resize(0x1000);
    const auto put=[&](size_t at,u32 word) {
        for (unsigned i=0;i<4;++i) nro->nro_bytes.at(at+i)=u8(word>>(8*i));
    };
    put(4,0x100);
    put(0x10,Common::MakeMagic('N','R','O','0'));
    put(0x18,0x1000);
    put(0x24,0x1000);
    put(0x100,Common::MakeMagic('M','O','D','0'));
    put(0x11c,Common::MakeMagic('L','N','Y','0'));
    put(0x128,Common::MakeMagic('L','N','Y','1'));
    put(0x134,Common::MakeMagic('L','N','Y','2'));
    put(0x140,Common::MakeMagic('O','U','N','0'));
    put(0x144,2);put(0x148,1);
    assert(IsSwitch2LaunchProgram(nro,{},0,0));
    put(0x144,1);
    assert(!IsSwitch2LaunchProgram(nro,{},0,0));
    put(0x144,2);put(0x148,2);
    assert(!IsSwitch2LaunchProgram(nro,{},0,0));
    put(0x148,1);
    put(0x140,0);
    assert(!IsSwitch2LaunchProgram(nro,{},0,0));
    // The generation must come from the selected content, not a sibling NPDM.
    auto loose=std::make_shared<File>();loose->kind=Loader::FileType::NSP;
    loose->extracted=true;loose->exefs=dir2;
    assert(IsSwitch2LaunchProgram(loose,{},0,0));
    loose->exefs=dir1;assert(!IsSwitch2LaunchProgram(loose,{},0,0));
    loose->exefs={};assert(!IsSwitch2LaunchProgram(loose,{},0,0));
    loose->exefs=dir2;loose->valid=false;assert(!IsSwitch2LaunchProgram(loose,{},0,0));
    loose->valid=true;
    auto nax=std::make_shared<File>();nax->kind=Loader::FileType::NAX;nax->program=prog;
    assert(IsSwitch2LaunchProgram(nax,{},0,0));
    nax->valid=false;assert(!IsSwitch2LaunchProgram(nax,{},0,0));
    nax->valid=true;nax->program={};assert(!IsSwitch2LaunchProgram(nax,{},0,0));
    nax->program=prog;prog->valid=false;assert(!IsSwitch2LaunchProgram(nax,{},0,0));
    prog->valid=true;prog->exefs=dir1;assert(!IsSwitch2LaunchProgram(nax,{},0,0));
    pkg->directory=dir2;assert(!IsSwitch2LaunchProgram(pkg,{},0x200,0));
    prog->exefs=dir2;pkg->directory=dir1;
    assert(IsSwitch2LaunchProgram(pkg,{},0x200,0));pkg->directory={};
    extracted->name="main";extracted->kind=Loader::FileType::DeconstructedRomDirectory;
    extracted->directory=dir2;assert(IsSwitch2LaunchProgram(extracted,{},0,0));
    extracted->directory=dir1;assert(!IsSwitch2LaunchProgram(extracted,{},0,0));
    auto unrelated=std::make_shared<File>();unrelated->name="main";unrelated->directory=dir2;
    assert(!IsSwitch2LaunchProgram(unrelated,{},0,0));
    auto old=std::make_shared<File>();old->directory=dir1;
    assert(!IsSwitch2LaunchProgram(old,{},0,0));
    prog->exefs=dir1;
    assert(!IsSwitch2LaunchProgram(pkg,{},0x200,0));
    assert(!IsSwitch2LaunchProgram(card,{},0x200,0));
    prog->exefs=dir2;
    npdm2->valid=false;
    assert(!IsSwitch2LaunchProgram(pkg,{},0x200,0));
    npdm2->valid=true;
    // The extended ACID already establishes generation. A later NPDM
    // validation failure must not silently switch to a 4 GiB NS1 layout.
    npdm2->late_error=true;
    assert(IsSwitch2LaunchProgram(extracted,npdm2,0,0));
    assert(IsSwitch2LaunchProgram(pkg,{},0x200,0));
    assert(IsSwitch2LaunchProgram(card,{},0x200,0));
    npdm2->late_error=false;
    npdm1->late_error=true;
    assert(!IsSwitch2LaunchProgram(old,{},0,0));
    npdm1->late_error=false;
    pkg->valid=false;
    assert(!IsSwitch2LaunchProgram(card,{},0x200,0));
    pkg->valid=true;
    pkg->throwing=true;
    assert(!IsSwitch2LaunchProgram(pkg,{},0x200,0));
    pkg->throwing=false;
    auto missing=std::make_shared<File>(*pkg);missing->program.reset();
    assert(!IsSwitch2LaunchProgram(missing,{},0x200,0));
    assert(!IsSwitch2LaunchProgram({}, {},0,0));
    assert(IsSwitch2LaunchProgram(card,{},0x200,0));
    // The real pre-kernel owner must use the selected update for NCA-backed
    // routes and leave extracted/NRO/NUP/NX selection independent.
    prog->exefs=dir1;unsigned patched_calls=0;
    auto effective_dir=dir2;
    const auto resolve=[&](u64 id,VirtualDir base) {
        assert(id==0x100 && base==prog->exefs);
        ++patched_calls;
        return effective_dir;
    };
    assert(IsSwitch2LaunchProgram(prog,{},0,0,resolve));
    assert(IsSwitch2LaunchProgram(pkg,{},0x200,0,resolve));
    assert(IsSwitch2LaunchProgram(card,{},0x200,0,resolve));
    assert(IsSwitch2LaunchProgram(nax,{},0,0,resolve));
    assert(patched_calls==4);
    prog->exefs=dir2;effective_dir=dir1;
    assert(!IsSwitch2LaunchProgram(prog,{},0,0,resolve));
    effective_dir=dir2;assert(IsSwitch2LaunchProgram(prog,{},0,0,resolve));
    effective_dir={};assert(IsSwitch2LaunchProgram(prog,{},0,0,resolve));
    prog->exefs=dir1;effective_dir=dir2;npdm2->late_error=true;
    assert(IsSwitch2LaunchProgram(prog,{},0,0,resolve));
    npdm2->late_error=false;
    const auto before=patched_calls;
    loose->exefs=dir1;
    assert(!IsSwitch2LaunchProgram(loose,{},0,0,resolve));
    assert(!IsSwitch2LaunchProgram(extracted,{},0,0,resolve));
    assert(patched_calls==before);
    // The identical resolver now runs before the kernel and during NCA loading.
    ContentProvider provider;
    provider.update=std::make_shared<File>();provider.update->exefs=dir2;
    prog->exefs=dir1;
    assert(!IsSwitch2LaunchProgram(prog,{},0,0,{},&provider));
    assert(provider.calls==0);
    prog->exefs={};
    assert(IsSwitch2LaunchProgram(prog,{},0,0,{},&provider));
    assert(IsSwitch2LaunchProgram(pkg,{},0x200,0,{},&provider));
    assert(IsSwitch2LaunchProgram(card,{},0x200,0,{},&provider));
    assert(IsSwitch2LaunchProgram(nax,{},0,0,{},&provider));
    assert(provider.calls==4);
    provider.update->exefs=dir1;
    assert(!IsSwitch2LaunchProgram(prog,{},0,0,{},&provider));
    provider.update->exefs={};
    assert(!IsSwitch2LaunchProgram(prog,{},0,0,{},&provider));
    provider.update={};
    assert(!IsSwitch2LaunchProgram(prog,{},0,0,{},&provider));
    const auto reads=provider.calls;
    prog->valid=false;
    assert(!IsSwitch2LaunchProgram(prog,{},0,0,{},&provider));
    prog->valid=true;prog->non_program=true;
    assert(!IsSwitch2LaunchProgram(prog,{},0,0,{},&provider));
    assert(provider.calls==reads);
    std::puts("P1_1_NS2_PREKERNEL_CONTAINER_NPDM_PASS");
}
""".replace("__HELPER__",helper).replace("__NRO_PARSER__",nro_parser).replace("__RESOLVER__",resolver)
env=os.environ.copy()
sdk=Path("/Library/Developer/CommandLineTools/SDKs/MacOSX15.4.sdk")
if sdk.is_dir():env["SDKROOT"]=str(sdk)
compilers=list(dict.fromkeys(filter(None,(shutil.which("clang++"),shutil.which("g++")))))
assert compilers
with tempfile.TemporaryDirectory(prefix="eden-ns2-npdm-") as temp:
    src=Path(temp)/"fixture.cpp";src.write_text(cpp)
    for compiler in compilers:
        for opt in ("-O0","-O2"):
            exe=Path(temp)/(Path(compiler).name.replace("+","p")+opt)
            build=subprocess.run([compiler,"-std=c++20",opt,"-Wall","-Wextra","-Werror",
                "-fsanitize=undefined","-fno-sanitize-recover=all",
                str(src),"-o",str(exe)],capture_output=True,text=True,env=env,timeout=50)
            assert build.returncode==0,(compiler,build.stderr[-2800:])
            run=subprocess.run([str(exe)],capture_output=True,text=True,env=env,timeout=15)
            assert run.returncode==0,(compiler,run.stderr[-2500:])
            assert "P1_1_NS2_PREKERNEL_CONTAINER_NPDM_PASS" in run.stdout
            print("P1_1_PREKERNEL_NPDM_SOURCE_PASS",Path(compiler).name,opt,flush=True)
