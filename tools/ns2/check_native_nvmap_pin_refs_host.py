#!/usr/bin/env python3
"""P1: real NVMap pin-refcount release under malformed/double unpin."""
from pathlib import Path
import os
import shutil
import subprocess
import tempfile

root=Path(__file__).resolve().parents[2]
vroot=root/'vendor'
if not (vroot/'encore-active').exists(): vroot=root.parent/'vendor'
owner=(vroot/'encore-active/eden/src/core/hle/service/nvdrv/core/nvmap.cpp').read_text()
start='void NvMap::UnpinHandle(Handle::Id handle) {'
end='\nvoid NvMap::DuplicateHandle('
assert owner.count(start)==owner.count(end)==1
body=owner[owner.index(start):owner.index(end,owner.index(start))]
assert 'if (handle_description->pins <= 0)' in body
assert body.index('if (handle_description->pins <= 0)') < body.index('--handle_description->pins;')
assert 'if (!handle_description->unmap_queue_entry)' in body
assert 'if (--handle_description->pins < 0)' not in body
assert 'if (handle_description->internal_dupes <= 0)' in owner
assert 'if (handle_description->dupes <= 0)' in owner
assert 'return std::nullopt;' in owner
# The final external free may NOT unmap while a compositor retains an
# internal duplicate and pin. The last internal free must retire it instead.
# Check the actual selected FreeHandleImpl in addition to the real Unpin body.
release=owner.split('std::optional<NvMap::FreeInfo> NvMap::FreeHandleImpl(',1)[1].split(
    '\nstd::vector<std::shared_ptr<NvMap::Handle>> NvMap::UnmapAllHandles(',1)[0]
assert 'if (--handle_description->dupes == 0)' not in release
assert 'if (handle_description->dupes <= 0)' in release
assert 'if (handle_description->internal_dupes <= 0)' in release
assert 'if (handle_description->dupes == 0 &&' in release
assert 'handle_description->internal_dupes == 0 &&' in release
assert 'handle_description->pins == 0)' in release
assert release.index('--handle_description->dupes;') < release.index(
    'if (handle_description->dupes == 0 &&') < release.index(
    'handle_description->pins == 0)') < release.index(
    'UnmapHandle(*handle_description);') < release.index(
    'TryRemoveHandle(*handle_description)')
# A native AS-GPU mapping can own only a pin. Guest-last must retain the
# mapping, then final UnpinHandle must reclaim and remove that handle.
assert 'handle_description->dupes == 0 &&' in body
assert 'handle_description->internal_dupes == 0' in body
assert 'UnmapHandle(*handle_description)' in body
assert 'TryRemoveHandle(*handle_description)' in body
assert 'handle_description.pins == 0 && handle_description.d_address == 0' in owner

fixture=r'''
#include <cassert>
#include <cstdint>
#include <list>
#include <memory>
#include <mutex>
#include <optional>
#include <unordered_map>
#define LOG_WARNING(...) ((void)0)
struct NvMap {
 struct Handle {
  using Id=std::uint32_t;
  Id id{};
  std::mutex mutex;
  std::int64_t pins{};
  std::int32_t dupes{1}, internal_dupes{};
  std::uint64_t d_address{};
  std::optional<std::list<std::shared_ptr<Handle>>::iterator> unmap_queue_entry{};
 };
 std::unordered_map<Handle::Id,std::shared_ptr<Handle>> handles;
 std::list<std::shared_ptr<Handle>> unmap_queue;
 std::mutex unmap_queue_lock;
 int unmaps{};
 std::shared_ptr<Handle> GetHandle(Handle::Id id) {
  auto it=handles.find(id);
  return it!=handles.end()?it->second:nullptr;
 }
 void UnmapHandle(Handle& h) {
  assert(h.d_address && "double unmap");
  ++unmaps;
  h.d_address=0;
 }
 bool TryRemoveHandle(const Handle& h) {
  if (h.dupes || h.internal_dupes || h.pins || h.d_address) return false;
  handles.erase(h.id);
  return true;
 }
 void UnpinHandle(Handle::Id id);
};
__REAL_UNPIN__
int main(){
 NvMap n;
 n.UnpinHandle(44);
 auto h=std::make_shared<NvMap::Handle>();h->id=1;n.handles.emplace(1,h);
 n.UnpinHandle(1);
 assert(h->pins==0 && n.unmap_queue.empty());
 h->pins=2;
 n.UnpinHandle(1);
 assert(h->pins==1 && n.unmap_queue.empty());
 n.UnpinHandle(1);
 assert(h->pins==0 && n.unmap_queue.size()==1 && h->unmap_queue_entry);
 auto iter=*h->unmap_queue_entry;
 n.UnpinHandle(1);
 assert(h->pins==0 && n.unmap_queue.size()==1 && *h->unmap_queue_entry==iter);
 n.unmap_queue.erase(iter);h->unmap_queue_entry.reset();
 h->pins=1;n.UnpinHandle(1);
 assert(h->pins==0 && n.unmap_queue.size()==1);
 n.UnpinHandle(1);
 assert(h->pins==0 && n.unmap_queue.size()==1);
 // A native GMMU pin remains after the guest's last NvMap FD is gone.
 // Only its final UnpinHandle can unmap and remove the orphaned handle.
 auto native=std::make_shared<NvMap::Handle>();
 native->id=2;native->dupes=0;native->pins=1;native->d_address=0x2000;
 n.handles.emplace(2,native);
 n.UnpinHandle(2);
 assert(native->pins==0 && native->d_address==0 && n.unmaps==1);
 assert(n.GetHandle(2)==nullptr);
 n.UnpinHandle(2);
 assert(n.unmaps==1);
 // An internal VI2 owner still prevents native retirement.
 auto vi2=std::make_shared<NvMap::Handle>();
 vi2->id=3;vi2->dupes=0;vi2->internal_dupes=1;
 vi2->pins=1;vi2->d_address=0x3000;
 n.handles.emplace(3,vi2);
 n.UnpinHandle(3);
 assert(vi2->pins==0 && vi2->d_address==0x3000 && n.unmaps==1);
 assert(n.GetHandle(3));
}
'''.replace('__REAL_UNPIN__',body)
compilers=list(dict.fromkeys(filter(None,(shutil.which('clang++'),shutil.which('g++')))))
assert compilers
env=os.environ.copy()
sdk=Path('/Library/Developer/CommandLineTools/SDKs/MacOSX15.4.sdk')
if sdk.is_dir():env['SDKROOT']=str(sdk)
with tempfile.TemporaryDirectory(prefix='eden-nvmap-refs-') as folder:
    source=Path(folder)/'refs.cpp';source.write_text(fixture)
    for compiler in compilers:
        for optimization in ('-O0','-O2'):
            exe=Path(folder)/(Path(compiler).name+optimization)
            cmd=[compiler,'-std=c++20',optimization,'-Wall','-Wextra','-Werror',
                 '-fsanitize=undefined','-fno-sanitize-recover=all',str(source),'-o',str(exe)]
            run=subprocess.run(cmd,env=env,text=True,capture_output=True,timeout=80)
            assert run.returncode==0,(cmd,run.stderr[-2000:])
            check=subprocess.run([str(exe)],env=env,text=True,capture_output=True,timeout=15)
            assert check.returncode==0,(cmd,check.stderr[-2000:])
            print(Path(compiler).name,optimization,'P1_NVDRV_REAL_UNPIN_REFS_PASS',flush=True)
print('P1_NVDRV_PIN_REFCOUNT_OWNER_PASS unknown=refused double_unpin=preserved queue_once=1 native_final_pin=retired vi2_internal=preserved free_refs_guarded=1')
