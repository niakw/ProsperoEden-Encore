// SPDX-License-Identifier: GPL-3.0-or-later
// Host witness for the FC27 fatal-path stack margin helper. It compiles the
// real vendor header guest_fault_dump.h with minimal kernel stand-ins that
// model the page table observed on console: SP at the exact bottom of a
// 512 KiB KMemoryState::Stack region.
#include <cassert>
#include <cstdio>
#include <cstring>
#include <iostream>
#include <string>
#include <unistd.h>
#include "core/hle/kernel/k_process.h"
#include "core/hle/kernel/guest_fault_dump.h"

namespace {

constexpr u64 kBottom = 0x10fc8ab000ULL;
constexpr u64 kSize = 0x80000ULL;
constexpr u64 kTop = kBottom + kSize;
constexpr u64 kNeighbourSize = 0x20000ULL;
constexpr u64 kNeighbourStart = kBottom - kNeighbourSize;
constexpr u64 kBase = kNeighbourStart;

class StderrCapture {
public:
    StderrCapture() {
        std::fflush(stderr);
        file_ = std::tmpfile();
        assert(file_ != nullptr);
        saved_ = dup(fileno(stderr));
        assert(saved_ >= 0);
        assert(dup2(fileno(file_), fileno(stderr)) >= 0);
    }
    ~StderrCapture() {
        Restore();
        if (file_ != nullptr) {
            std::fclose(file_);
        }
    }
    std::string Take() {
        std::fflush(stderr);
        std::rewind(file_);
        std::string text;
        char buffer[4096];
        std::size_t n = 0;
        while ((n = std::fread(buffer, 1, sizeof(buffer), file_)) > 0) {
            text.append(buffer, n);
        }
        std::clearerr(file_);
        return text;
    }
    void Restore() {
        if (saved_ >= 0) {
            std::fflush(stderr);
            dup2(saved_, fileno(stderr));
            close(saved_);
            saved_ = -1;
        }
    }

private:
    FILE* file_{};
    int saved_{-1};
};

Kernel::KProcess MakeFc27Process(bool neighbour_mapped) {
    Kernel::KProcess process;
    if (neighbour_mapped) {
        process.page_table.regions.push_back(
            {kNeighbourStart, kNeighbourSize, Kernel::KMemoryState::Normal});
    }
    process.page_table.regions.push_back({kBottom, kSize, Kernel::KMemoryState::Stack});
    process.memory.base = kBase;
    process.memory.bytes.assign(static_cast<std::size_t>(kTop - kBase), 0);
    return process;
}

void StoreWord(Kernel::KProcess& process, u64 address, u64 value) {
    assert(address >= kBase);
    const u64 offset = address - kBase;
    assert(offset + sizeof(value) <= process.memory.bytes.size());
    std::memcpy(process.memory.bytes.data() + offset, &value, sizeof(value));
}

std::string MarginLine(Kernel::KProcess& process, u64 stack_top, u64 sp) {
    Kernel::KMemoryInfo sp_info{};
    Kernel::Svc::PageInfo sp_page{};
    const bool sp_query =
        !process.GetPageTable().QueryInfo(&sp_info, &sp_page, sp).IsError();
    StderrCapture capture;
    Eden::GuestFaultDump::DumpStackMargin(
        &process, stack_top, sp, sp_query,
        sp_query ? static_cast<u64>(sp_info.m_address) : 0,
        sp_query ? static_cast<u64>(sp_info.m_size) : 0,
        sp_query ? static_cast<u32>(sp_info.m_state) : 0);
    return capture.Take();
}

void RequireLine(const std::string& actual, const std::string& expected) {
    if (actual != expected + "\n") {
        std::cerr << "Unexpected stack margin line:\nACTUAL  : [" << actual
                  << "]\nEXPECTED: [" << expected << "]\n";
        assert(false);
    }
}

} // namespace

int main() {
    // FC27 console fault: SP = 0x10fc8ab000 = 0x10fc8ab000..+0x80000 region
    // bottom. The page-table query at SP returns the Stack region, margin 0.
    {
        auto process = MakeFc27Process(true);
        StoreWord(process, kBottom + 0x00, kBottom + 0x40);
        StoreWord(process, kBottom + 0x08, 0x8232daa8ULL);
        StoreWord(process, kBottom + 0x40, kBottom + 0x90);
        StoreWord(process, kBottom + 0x48, 0x827d8f94ULL);
        StoreWord(process, kBottom + 0x90, kBottom + 0x1a0);
        StoreWord(process, kBottom + 0x98, 0x82a84c1cULL);
        StoreWord(process, kBottom + 0x1a0, 0);
        RequireLine(
            MarginLine(process, kTop, kBottom),
            "EDEN_GUEST_FAULT_STACK_MARGIN sp=0x10fc8ab000 top=0x10fc92b000 source=sp "
            "region_start=0x10fc8ab000 region_end=0x10fc92b000 region_size=0x80000 "
            "state=0x45c3c0b margin_bytes=0 exhausted=1 found=1");
        StderrCapture capture;
        Eden::GuestFaultDump::DumpStackScan(&process, kTop, kBottom, kBottom, kSize);
        const std::string scan = capture.Take();
        assert(scan.find("EDEN_GUEST_FAULT_STACK_SCAN status=ok chunks=128 "
                         "failed_chunks=0 words=65536 code_like=3 unique=3") !=
               std::string::npos);
        assert(scan.find("EDEN_GUEST_FAULT_FRAME idx=0 at=0x10fc8ab000 off=0x0 "
                         "fp=0x10fc8ab040 lr=0x8232daa8") != std::string::npos);
        assert(scan.find("EDEN_GUEST_FAULT_FRAME idx=1 at=0x10fc8ab040 off=0x40 "
                         "fp=0x10fc8ab090 lr=0x827d8f94") != std::string::npos);
        assert(scan.find("EDEN_GUEST_FAULT_FRAME idx=2 at=0x10fc8ab090 off=0x90 "
                         "fp=0x10fc8ab1a0 lr=0x82a84c1c") != std::string::npos);
    }
    // SP below the Stack bottom with a neighbouring mapping: the SP query
    // points at the neighbour, but the stack scan must still use the declared
    // thread stack top and scan the real Stack region.
    {
        auto process = MakeFc27Process(true);
        StoreWord(process, kBottom + 0x08, 0x8232daa8ULL);
        StderrCapture capture;
        Eden::GuestFaultDump::DumpStackScan(&process, kTop, kBottom - 0x10,
                                            kNeighbourStart, kNeighbourSize);
        const std::string scan = capture.Take();
        assert(scan.find("EDEN_GUEST_FAULT_THREAD_STACK top=0x10fc92b000 "
                         "sp=0x10fc8aaff0 sp_below_top=0x80010 "
                         "region_start=0x10fc8ab000 region_size=0x80000") !=
               std::string::npos);
        assert(scan.find("EDEN_GUEST_FAULT_STACK_SCAN status=ok chunks=128 "
                         "failed_chunks=0 words=65536 code_like=1 unique=1") !=
               std::string::npos);
        assert(scan.find("EDEN_GUEST_FAULT_STACK_TOP idx=0 value=0x8232daa8 count=1") !=
               std::string::npos);
    }
    // SP below the Stack bottom and no neighbouring mapping: the SP query
    // fails (caller passes zeroes), while the stack top still locates the
    // Stack region for the scan.
    {
        auto process = MakeFc27Process(false);
        StoreWord(process, kBottom + 0x08, 0x8232daa8ULL);
        StderrCapture capture;
        Eden::GuestFaultDump::DumpStackScan(&process, kTop, kBottom - 0x10, 0, 0);
        const std::string scan = capture.Take();
        assert(scan.find("EDEN_GUEST_FAULT_THREAD_STACK top=0x10fc92b000 "
                         "sp=0x10fc8aaff0 sp_below_top=0x80010 "
                         "region_start=0x10fc8ab000 region_size=0x80000") !=
               std::string::npos);
        assert(scan.find("EDEN_GUEST_FAULT_STACK_SCAN status=ok chunks=128 "
                         "failed_chunks=0 words=65536 code_like=1 unique=1") !=
               std::string::npos);
    }
    // Negative control: SP inside the same Stack region keeps a positive
    // margin and is not reported as exhausted.
    {
        auto process = MakeFc27Process(true);
        RequireLine(
            MarginLine(process, kTop, kBottom + 0x1000),
            "EDEN_GUEST_FAULT_STACK_MARGIN sp=0x10fc8ac000 top=0x10fc92b000 source=sp "
            "region_start=0x10fc8ab000 region_end=0x10fc92b000 region_size=0x80000 "
            "state=0x45c3c0b margin_bytes=4096 exhausted=0 found=1");
    }
    // SP below the Stack bottom: the SP query returns the neighbouring Normal
    // mapping; the declared thread stack top finds the Stack region and the
    // margin is negative.
    {
        auto process = MakeFc27Process(true);
        RequireLine(
            MarginLine(process, kTop, kBottom - 0x10),
            "EDEN_GUEST_FAULT_STACK_MARGIN sp=0x10fc8aaff0 top=0x10fc92b000 source=top "
            "region_start=0x10fc8ab000 region_end=0x10fc92b000 region_size=0x80000 "
            "state=0x45c3c0b margin_bytes=-16 exhausted=1 found=1");
    }
    // SP below the Stack bottom with no neighbouring mapping: the SP query
    // fails, the top probe still finds the Stack region.
    {
        auto process = MakeFc27Process(false);
        RequireLine(
            MarginLine(process, kTop, kBottom - 0x10),
            "EDEN_GUEST_FAULT_STACK_MARGIN sp=0x10fc8aaff0 top=0x10fc92b000 source=top "
            "region_start=0x10fc8ab000 region_end=0x10fc92b000 region_size=0x80000 "
            "state=0x45c3c0b margin_bytes=-16 exhausted=1 found=1");
    }
    // No locatable Stack region: report found=0 without crashing or inventing
    // a margin.
    {
        auto process = MakeFc27Process(true);
        process.page_table.regions.pop_back();
        RequireLine(
            MarginLine(process, 0, kBottom - 0x10),
            "EDEN_GUEST_FAULT_STACK_MARGIN sp=0x10fc8aaff0 top=0x0 source=none "
            "region_start=0x0 region_end=0x0 region_size=0x0 state=0x0 "
            "margin_bytes=0 exhausted=0 found=0");
    }
    std::cout << "FC27 fatal stack margin witness: PASS "
                 "(sp at Stack bottom -> margin_bytes=0 exhausted=1)\n";
}
