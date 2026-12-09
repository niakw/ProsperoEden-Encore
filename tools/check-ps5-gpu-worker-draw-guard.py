#!/usr/bin/env python3
"""R381: source-backed Vulkan draw guard after async pipeline failure."""
from pathlib import Path
import os, subprocess, sys, tempfile

root=Path(__file__).resolve().parents[1]
header=(root/'vendor/encore-active/eden/src/video_core/renderer_vulkan/vk_graphics_pipeline.h').read_text()
raster=(root/'vendor/encore-active/eden/src/video_core/renderer_vulkan/vulkan_rasterizer.cpp').read_text()
generator=(root/'tools/prepare-vulkan-port.py').read_text()
pipeline_cpp=(root/'vendor/encore-active/eden/src/video_core/renderer_vulkan/vk_graphics_pipeline_cost.cpp').read_text()
start=header.index('    [[nodiscard]] bool CanExecuteDraw() const noexcept {')
end=header.index('\n    }',start)+len('\n    }')
general_method=header[start:end]
recorded_start=header.index('    [[nodiscard]] bool CanExecuteRecordedDraw() const noexcept {')
recorded_end=header.index('\n    }',recorded_start)+len('\n    }')
recorded_method=header[recorded_start:recorded_end]
method=general_method+'\n'+recorded_method
assert 'is_built.load(std::memory_order::acquire)' in method
assert 'static_cast<bool>(pipeline)' in method
assert "CanExecuteDraw()" in generator
assert 'build_condvar.wait(lock' in pipeline_cpp
assert 'scheduler.Record([this](vk::CommandBuffer)' in pipeline_cpp
# Three classic variants and the R23 #35 split-attribute direct draw.
assert raster.count("pipeline = prepared_pipeline](vk::CommandBuffer cmdbuf)")==3
assert raster.count(
    "const auto record_draw = [this, pipeline = prepared_pipeline](DrawParams params) {")==1
assert raster.count(
    "scheduler.Record([params, pipeline](vk::CommandBuffer cmdbuf) {")==1
direct_begin=raster.index(
    "const auto record_draw = [this, pipeline = prepared_pipeline](DrawParams params) {")
direct_end=raster.index("        if (attribute_handle_pipeline &&", direct_begin)
direct=raster[direct_begin:direct_end]
assert direct.count("pipeline->CanExecuteRecordedDraw()")==1
assert direct.count("cmdbuf.Draw(")==direct.count("cmdbuf.DrawIndexed(")==1
assert direct.index("CanExecuteRecordedDraw()") < direct.index("cmdbuf.DrawIndexed(")
assert "record_draw(params);" in raster
assert "record_draw(draw_params);" in raster
assert raster.count("if (!pipeline || !pipeline->CanExecuteRecordedDraw()) {")==4
assert "return worker_draw_bind_valid;" in recorded_method
assert "return CanExecuteDraw();" in recorded_method
assert "CanExecuteRecordedDraw()" in generator
assert raster.count("::Eden::Performance::GraphicsDrawDrop::WorkerPipelineFailed);") >= 4
# Guard must precede the first Vulkan draw command of each queue record.
for name in ("Draw(", "DrawIndirectByteCountEXT(", "DrawIndexedIndirectCount(", "DrawIndexedIndirect("):
    # Each variant is constructed from its own scheduler.Record capture.
    index=raster.index("cmdbuf."+name)
    preceding=raster[:index].rfind("scheduler.Record([")
    relevant=raster[preceding:index]
    if name=="Draw(":
        assert "scheduler.Record([params, pipeline]" in relevant
        assert "const auto record_draw" in raster[:preceding]
    else:
        assert "pipeline = prepared_pipeline" in relevant, name
    assert "pipeline->CanExecuteRecordedDraw()" in relevant, name
    assert relevant.index("pipeline->CanExecuteRecordedDraw()") < relevant.index("return;"), name
guard='''            if (!pipeline || !pipeline->CanExecuteRecordedDraw()) {
                ::Eden::Performance::RecordGraphicsDrawDrop(
                    ::Eden::Performance::GraphicsDrawDrop::WorkerPipelineFailed);
                return;
            }'''
assert guard in raster

# The portable owner also records asynchronous draws. Check every consumer,
# not just the native callbacks covered by the executable fixture below.
portable_raster=(root/'vendor/encore-active/eden/src/video_core/renderer_vulkan/vk_rasterizer.cpp').read_text()
portable_pipeline=(root/'vendor/encore-active/eden/src/video_core/renderer_vulkan/vk_graphics_pipeline.cpp').read_text()
# The direct draw publishes the same recorded guard via a local bool so
# EDEN_HOST_FRAME_TRACE can report its value. The three indirect paths use
# the inline guard. Check each concrete callback before its FIRST draw:
# accepting only a source-wide token would miss a dropped guard.
assert portable_raster.count("if (!pipeline->CanExecuteRecordedDraw()) return;")==3
assert portable_raster.count("const bool can_execute = pipeline->CanExecuteRecordedDraw();")==1
assert portable_raster.count("if (!can_execute) return;")==1
for name in ("Draw(", "DrawIndirectByteCountEXT(", "DrawIndexedIndirectCount(", "DrawIndexedIndirect("):
    index=portable_raster.index("cmdbuf."+name)
    relevant=portable_raster[portable_raster[:index].rfind("scheduler.Record(["):index]
    assert "pipeline" in relevant
    if name == "Draw(":
        assert "const bool can_execute = pipeline->CanExecuteRecordedDraw();" in relevant
        assert "if (!can_execute) return;" in relevant
        assert (relevant.index("const bool can_execute = pipeline->CanExecuteRecordedDraw();") <
                relevant.index("if (!can_execute) return;")), name
    else:
        assert "if (!pipeline->CanExecuteRecordedDraw()) return;" in relevant, name
assert "if (IsBuilt() && !CanExecuteDraw())" in portable_pipeline
portable_record=portable_pipeline.split("render_area_data = render_area.words](vk::CommandBuffer cmdbuf) {",1)[1]
assert portable_record.index("cmdbuf.BindDescriptorBuffersEXT") < portable_record.index("if (!CanExecuteDraw())") < portable_record.index("cmdbuf.BindPipeline")
assert "if (update_rescaling || bind_pipeline)" in portable_record
# A late optimized success must publish state that a previous failed callback
# could have skipped, even when the owner-side key did not change.
assert "if (update_rescaling || bind_pipeline || (use_optimized != optimized_at_record))" in pipeline_cpp
assert "else if (update_descriptors || (use_optimized != optimized_at_record))" in pipeline_cpp
program = r"""
#include <atomic>
#include <cassert>
#include <cstdint>
#include <mutex>
#include <condition_variable>
#include <thread>
namespace Eden::Performance {
enum class GraphicsDrawDrop { WorkerPipelineFailed };
inline std::atomic<int> dropped{0};
void RecordGraphicsDrawDrop(GraphicsDrawDrop) { dropped.fetch_add(1); }
}
struct Pipeline {
    std::atomic<bool> is_built{false};
    bool pipeline{};
    std::atomic_bool optimized_ready{false};
#ifdef PS5_NATIVE
    bool worker_draw_bind_valid{};
#endif
__REAL_READY_METHOD__
};
using GraphicsPipeline = Pipeline;
void worker_record(GraphicsPipeline* pipeline, int& count) {
__REAL_FAIL_GUARD__
    ++count;
}
int main() {
    int draws=0;
    Pipeline failed;
    // Four queued call sites: draw, indirect byte-count, indirect count,
    // and indirect direct (indexed or nonindexed).
    for(int i=0;i<4;++i)worker_record(nullptr,draws);
    for(int i=0;i<4;++i)worker_record(&failed,draws);
    failed.is_built.store(true,std::memory_order_release);
    for(int i=0;i<4;++i)worker_record(&failed,draws);
    assert(draws==0 && Eden::Performance::dropped.load()==12);
    Pipeline ok;
    std::mutex m;
    std::condition_variable cv;
    std::thread waiter([&]{
        std::unique_lock lock(m);
        cv.wait(lock,[&]{return ok.is_built.load(std::memory_order::acquire);});
        for(int i=0;i<4;++i)worker_record(&ok,draws);
    });
    std::thread creator([&]{
        // Publish under the same mutex as cv.wait. Without this lock,
        // notify_all() may precede the waiter's actual sleep even though
        // its predicate is atomic, causing an intermittent host-test hang.
        {
            std::lock_guard lock(m);
            ok.pipeline=true;
#ifdef PS5_NATIVE
            ok.worker_draw_bind_valid=true;
#endif
            ok.is_built.store(true,std::memory_order_release);
        }
        cv.notify_all();
    });
    waiter.join();creator.join();
    assert(draws==4 && Eden::Performance::dropped.load()==12);
}
""".replace('__REAL_READY_METHOD__',method).replace('__REAL_FAIL_GUARD__',guard)
env=os.environ.copy()
if sys.platform=='darwin' and not env.get('SDKROOT'):
    sdk=Path('/Library/Developer/CommandLineTools/SDKs/MacOSX15.4.sdk')
    if sdk.is_dir():env['SDKROOT']=str(sdk)
with tempfile.TemporaryDirectory(prefix='eden-r381-guard-') as d:
    cpp=Path(d)/'guard.cpp';exe=Path(d)/'guard'
    cpp.write_text(program)
    for mode in ('native', 'desktop'):
        target=Path(d)/('guard-'+mode)
        flags=['-DPS5_NATIVE=1'] if mode=='native' else []
        subprocess.run(['c++','-std=c++20','-O1','-pthread','-Wall','-Wextra','-Werror',
                        '-fsanitize=address,undefined',*flags,str(cpp),'-o',str(target)],
                       check=True,env=env,timeout=35)
        subprocess.run([str(target)],check=True,env=env,timeout=15)
print('PASS R381: 4 queued draw variants reject failed pipeline; success paths execute; release/acquire validated')
