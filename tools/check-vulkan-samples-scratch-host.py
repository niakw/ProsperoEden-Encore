#!/usr/bin/env python3
"""Real samples staging/clear fragments and full SyncWrites; reusable vector ownership."""
from pathlib import Path
import shutil
import subprocess
import tempfile
from ns2.native_vulkan_occlusion_review import query_blob, strip_reviewed_samples_ranges

ROOT=Path(__file__).resolve().parents[1]
source_path=ROOT/'vendor/encore-active/eden/src/video_core/renderer_vulkan/vulkan_query_cache.cpp'
source_bytes=source_path.read_bytes()
source=source_bytes.decode()
# Seal the active multi-window owner and its exact reviewed predecessor.
# fb549a58 changes only ordered guest copy normalization, outside SamplesStreamer.
# Its exact two-hunk inverse and historical blob remain checked by the shared helper.
assert query_blob(source) in {
    '4bccce533165922e51d1eb3acf178cf83ab47c70',
    '90856963b896cd9d20bf8a30f5efee8bc51c2c90',
    'e315a4c95b3d2fa3b935eba623ca7ec9ec52f048',
    # The only added bytes are the reviewed RangeSet template-instantiation include;
    # strip_reviewed_samples_ranges still requires the exact historical blob.
    'acce29e100e17cbfc54fd12ef8e5516af659196d',
    # Reviewed flush-list reuse and scheduled host query-pool reset delta;
    # strip_reviewed_samples_ranges reverses it to the same historical oracle.
    'b9c0956ee26aaeb4122fbba853dbb14c4d7baebe',
}
assert query_blob(strip_reviewed_samples_ranges(source))=='d6774e83bcbc75b67d296c31ac291d16cfe0c147'
# Compare the current range resolver and current metadata producer with
# and without the reviewed scratch-vector reuse, not obsolete offsets.
sample=source[source.index('class SamplesStreamer :'):source.index('class TFBQueryBank :')]
previous=sample
for newer, earlier, count in (
    ("RecycleSyncValues();", "sync_values_stash.clear();", 3),
    ("sync_values_stash.emplace_back().swap(sync_values_cache[0]);",
     "sync_values_stash.emplace_back();", 1),
    ("sync_values_stash.emplace_back().swap(sync_values_cache[1]);",
     "sync_values_stash.emplace_back();", 1),
):
    assert previous.count(newer)==count, newer
    previous=previous.replace(newer,earlier)

def fixture(text,current):
    start=text.index('    void SyncWrites() override {')
    methods=text[start:text.index('    size_t WriteCounter(',start)]
    fields='    std::deque<std::vector<HostSyncValues>> sync_values_stash;\n'
    helper=''
    if current:
        fields+='    std::array<std::vector<HostSyncValues>, 2> sync_values_cache;\n'
        start=text.index('    void RecycleSyncValues() {')
        helper=text[start:text.index('    template <typename Func>',start)]
    return fields+helper+methods
start=source.index('struct HostSyncValues {');value=source[start:source.index('\n};',start)+3]
cpp=r'''
#include <algorithm>
#include <array>
#include <cassert>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <deque>
#include <new>
#include <optional>
#include <functional>
#include <span>
#include "video_core/query_cache/samples_query_resolve.h"
#include <utility>
#include <vector>
using DAddr=std::uint64_t;using size_t=std::size_t;using u32=std::uint32_t;
#define ASSERT(x) assert(x)
unsigned allocations;
void* operator new(std::size_t n){++allocations;if(void* p=std::malloc(n))return p;throw std::bad_alloc{};}
void operator delete(void* p)noexcept{std::free(p);}
void operator delete(void* p,std::size_t)noexcept{std::free(p);}
HOSTVALUE
namespace VideoCommon {enum QueryFlagBits:unsigned{IsRewritten=1,IsInvalidated=2,IsHostSynced=4};
struct HostQueryBase{size_t size_slots,start_bank_id,start_slot;DAddr guest_address;unsigned flags;};}
bool True(unsigned value){return value!=0;}
constexpr unsigned VK_DRIVER_ID_QUALCOMM_PROPRIETARY=1,VK_DRIVER_ID_ARM_PROPRIETARY=2,VK_DRIVER_ID_MESA_TURNIP=3;
struct Device{unsigned id{};unsigned GetDriverID()const{return id;}};
using VkBuffer=DAddr;using VkQueryPool=DAddr;
constexpr unsigned VK_STRUCTURE_TYPE_BUFFER_MEMORY_BARRIER=1,VK_ACCESS_TRANSFER_WRITE_BIT=2,VK_ACCESS_TRANSFER_READ_BIT=4,VK_QUEUE_FAMILY_IGNORED=~0u,VK_QUERY_RESULT_WAIT_BIT=8,VK_QUERY_RESULT_64_BIT=16,VK_PIPELINE_STAGE_TRANSFER_BIT=32;
struct VkBufferMemoryBarrier{unsigned sType;const void* pNext;unsigned srcAccessMask,dstAccessMask,srcQueueFamilyIndex,dstQueueFamilyIndex;VkBuffer buffer;size_t offset,size;};
struct CopyRecord { VkQueryPool pool;u32 start,count;VkBuffer buffer;size_t offset,stride;unsigned flags; };
struct CopyTrace { std::array<CopyRecord,1024> copies{};size_t count{},barriers{}; };
namespace vk {struct CommandBuffer{
    CopyTrace* trace;
    void CopyQueryPoolResults(VkQueryPool pool,u32 start,u32 count,VkBuffer buffer,size_t offset,size_t stride,unsigned flags){
        assert(trace->count<trace->copies.size());trace->copies[trace->count++]={pool,start,count,buffer,offset,stride,flags};
    }
    void PipelineBarrier(unsigned src,unsigned dst,unsigned,const VkBufferMemoryBarrier& barrier){
        assert(src==VK_PIPELINE_STAGE_TRANSFER_BIT && dst==VK_PIPELINE_STAGE_TRANSFER_BIT);
        const auto& copy=trace->copies.at(trace->barriers++);
        assert(barrier.buffer==copy.buffer && barrier.offset==copy.offset && barrier.size==copy.count*copy.stride);
        assert(barrier.srcAccessMask==VK_ACCESS_TRANSFER_WRITE_BIT && barrier.dstAccessMask==VK_ACCESS_TRANSFER_READ_BIT);
    }
};}
struct Scheduler{CopyTrace trace;void RequestOutsideRenderPassOperationContext(){} template<class F> void Record(F&& f){f(vk::CommandBuffer{&trace});}};
struct SamplesQueryBank{static constexpr size_t QUERY_SIZE=8;VkQueryPool GetInnerPool()const{return 100;}};
struct ScanPass{void Run(DAddr,DAddr,DAddr,size_t,size_t,bool){}};
struct Rasterizer{void SyncOperation(std::function<void()> f){f();}};
using Query=VideoCommon::HostQueryBase;
struct Output{DAddr buffer{};std::vector<HostSyncValues> values;};
struct Runtime{
    std::array<Output,2> outputs;size_t count{};
    Runtime(){for(auto& o:outputs)o.values.reserve(1024);}
    template<class T>void SyncValues(const std::vector<T>& values,DAddr buffer){auto& o=outputs.at(count++);o.buffer=buffer;o.values.assign(values.begin(),values.end());}
};
struct State{
    virtual ~State()=default;virtual void SyncWrites()=0;virtual void PresyncWrites()=0;
    Device device;Runtime runtime;unsigned pauses{};
    size_t num_slots_used{};bool has_gpu_carry{};
    std::array<DAddr,2> handles{400,800};std::array<DAddr*,2> buffers{&handles[0],&handles[1]};
    std::vector<size_t> resolve_buffers,reset_boundaries,pending_sync;
    struct ScanRange{size_t start,count;bool read_carry;};std::vector<ScanRange> scan_ranges;
    std::vector<Query> queries;Query* current_query{};
    DAddr accumulation_handle{900};DAddr* accumulation_buffer{&accumulation_handle};
    DAddr accumulation_value{},amend_value{};Scheduler scheduler;ScanPass scan_pass;ScanPass* queries_prefix_scan_pass{&scan_pass};
    Rasterizer raster;Rasterizer* rasterizer{&raster};SamplesQueryBank bank;
    State(){resolve_buffers.reserve(2);reset_boundaries.reserve(1024);scan_ranges.reserve(1024);}
    Query* GetQuery(size_t i){return &queries.at(i);}
    void PauseCounter(){++pauses;}
    template<bool Raw>size_t ObtainBuffer(size_t){return Raw?0:1;}
    template<class F>void ApplyBankOp(const Query* q,F&& f){f(&bank,q->start_slot,q->size_slots);}
    void ReplicateCurrentQueryIfNeeded(){} void AbandonCurrentQuery(){current_query=nullptr;}
    void StageMetadata(){PresyncWrites();}
    void Fill(size_t n,bool multi){
        queries.clear();pending_sync.clear();reset_boundaries.clear();num_slots_used=n;has_gpu_carry=false;current_query=nullptr;
        for(size_t at=0;at<n;){
            const size_t width=multi && at%9!=8?std::min<size_t>(8,n-at):1;
            for(size_t j=0;j<width;++j){const size_t i=at+j;queries.push_back({j+1,at%8,at%64,0x10000+i*8,unsigned(i%11==0?VideoCommon::IsInvalidated:i%13==0?VideoCommon::IsRewritten:0)});pending_sync.push_back(i);}
            at+=width;if(at<n)reset_boundaries.push_back(at);
        }
        runtime.count=0;scheduler.trace.count=0;scheduler.trace.barriers=0;
    }
};
struct Before:State{ BEFORE };
struct After:State{ AFTER };
void Equal(const Before& a,const After& b){
    assert(a.pauses==b.pauses && a.pending_sync==b.pending_sync && a.runtime.count==b.runtime.count);
    for(size_t i=0;i<a.runtime.count;++i){const auto& x=a.runtime.outputs[i];const auto& y=b.runtime.outputs[i];assert(x.buffer==y.buffer && x.values.size()==y.values.size());for(size_t j=0;j<x.values.size();++j){assert(x.values[j].address==y.values[j].address && x.values[j].size==y.values[j].size && x.values[j].offset==y.values[j].offset);}}
    assert(a.queries.size()==b.queries.size());for(size_t i=0;i<a.queries.size();++i)assert(a.queries[i].flags==b.queries[i].flags);
}
void Expected(const After& a){
    std::array<size_t,2> cursors{};bool scanned=false;
    for(size_t at=0;at<a.queries.size();){
        size_t end=at+1;while(end<a.queries.size()&&a.queries[end].size_slots!=1)++end;
        const size_t bucket=end-at>1?1:0;scanned|=bucket!=0;
        for(size_t i=at;i<end;++i){const auto& q=a.queries[i];
            const bool valid=!(q.flags&(VideoCommon::IsInvalidated|VideoCommon::IsRewritten));
            assert(bool(q.flags&VideoCommon::IsHostSynced)==valid);if(!valid)continue;
            const auto& value=a.runtime.outputs[bucket].values.at(cursors[bucket]++);
            assert(value.address==q.guest_address&&value.size==8&&value.offset==i*8);
        }
        at=end;
    }
    const auto& trace=a.scheduler.trace;
    assert(trace.count==trace.barriers);
    size_t cursor=0;
    for(size_t c=0;c<trace.count;++c){
        const auto& copy=trace.copies[c];
        assert(copy.offset==cursor*8 && copy.stride==8 && copy.count>0);
        assert(copy.flags==(VK_QUERY_RESULT_WAIT_BIT|VK_QUERY_RESULT_64_BIT));
        for(size_t i=0;i<copy.count;++i){
            size_t first=cursor;
            while(a.queries[first].size_slots!=1)--first;
            assert(copy.start+i==a.queries[first].start_slot+cursor-first);
            ++cursor;
        }
        if(c){
            const auto& prev=trace.copies[c-1];
            assert(prev.pool!=copy.pool || prev.start+prev.count!=copy.start ||
                   prev.offset+prev.count*prev.stride!=copy.offset);
        }
    }
    assert(cursor==a.queries.size());
    assert(a.runtime.count==(scanned?2u:1u));
    for(size_t i=0;i<a.runtime.count;++i)assert(cursors[i]==a.runtime.outputs[i].values.size());
}
int main(){
    Before old;After now;
    old.Fill(512,true);now.Fill(512,true);old.StageMetadata();now.StageMetadata();old.SyncWrites();now.SyncWrites();Equal(old,now);Expected(now);
    unsigned old_alloc{},new_alloc{};
    for(unsigned cycle=0;cycle<128;++cycle){
        const size_t size=64*(1+cycle%8);const bool multi=cycle%3!=0;
        old.Fill(size,multi);now.Fill(size,multi);
        allocations=0;old.StageMetadata();old.SyncWrites();old_alloc+=allocations;
        allocations=0;now.StageMetadata();now.SyncWrites();new_alloc+=allocations;
        Equal(old,now);Expected(now);
        old.runtime.count=now.runtime.count=0;old.SyncWrites();now.SyncWrites();Equal(old,now);assert(now.runtime.count==0);
    }
    assert(old_alloc>128 && new_alloc==0);
    // Replacing an unconsumed batch discards the first metadata, as before.
    old.Fill(512,true);now.Fill(512,true);old.StageMetadata();now.StageMetadata();
    old.Fill(64,false);now.Fill(64,false);old.StageMetadata();now.StageMetadata();old.SyncWrites();now.SyncWrites();Equal(old,now);Expected(now);
    // Empty Presync leaves the staged batch for SyncWrites.
    old.Fill(256,true);now.Fill(256,true);old.StageMetadata();now.StageMetadata();old.StageMetadata();now.StageMetadata();old.SyncWrites();now.SyncWrites();Equal(old,now);Expected(now);
    for(unsigned driver:{1u,2u,3u}){
        old.Fill(128,true);now.Fill(128,true);old.StageMetadata();now.StageMetadata();
        old.Fill(64,false);now.Fill(64,false);old.device.id=now.device.id=driver;old.StageMetadata();now.StageMetadata();old.SyncWrites();now.SyncWrites();Equal(old,now);assert(now.runtime.count==0);
        old.device.id=now.device.id=0;
    }
    now.Fill(32,false);now.StageMetadata();now.SyncWrites();Expected(now);
    assert(now.scheduler.trace.count==1 && now.scheduler.trace.copies[0].count==32);
    now.Fill(512,true);allocations=0;now.StageMetadata();now.SyncWrites();assert(allocations==0);Expected(now);
    std::printf("SAMPLES_SCRATCH_PASS batches=128 allocations=%u->%u metadata_order_flags=identical empty_repeat_overwrite_excluded_drivers=preserved ASan_UBSan=1\n",old_alloc,new_alloc);
}
'''.replace('HOSTVALUE',value).replace('BEFORE',fixture(previous,False)).replace('AFTER',fixture(sample,True))
compiler=shutil.which('clang++-18') or shutil.which('clang++') or shutil.which('g++');assert compiler
with tempfile.TemporaryDirectory(prefix='encore-samples-scratch-') as temp:
    unit,binary=Path(temp)/'main.cpp',Path(temp)/'samples';unit.write_text(cpp)
    result=subprocess.run([compiler,'-std=c++20','-O1','-g','-Wall','-Wextra','-Werror','-fsanitize=address,undefined','-fno-sanitize-recover=all','-I'+str(ROOT/'vendor/encore-active/eden/src'),str(unit),'-o',str(binary)],capture_output=True,text=True,timeout=60)
    if result.returncode:raise SystemExit(result.stdout+result.stderr)
    subprocess.run([str(binary)],check=True,timeout=30)
print('SAMPLES_SCRATCH_HOST_ONLY active_range_resolver_full_PresyncWrites_and_SyncWrites; real_GPU_progress_and_PS5_frame_times=unverified')
