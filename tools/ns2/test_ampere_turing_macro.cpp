// SPDX-License-Identifier: GPL-3.0-or-later
// Actual native Ampere/Turing TU104 96-bit MME interpreter host probes.
#include <array>
#include <cassert>
#include <cstddef>
#include <cstdint>
#include <memory>
#include <stdexcept>
#include <string_view>
#include <utility>
#include <vector>
#include "video_core/macro_turing.h"
#include "video_core/native_ampere_macro_state.h"
#include "video_core/native_combined_draw.h"

using I=Tegra::TuringMacroInterpreter;
using W=std::uint32_t;

static std::array<W,3> Insn(W method, W value, bool fifo, bool end, bool emit=true) {
    std::array<W,3> bits{};
    const auto set=[&](unsigned low,unsigned width,W data){
        for(unsigned bit=0;bit<width;++bit)
            if(data & (1u<<bit))
                bits[(low+bit)/32] |= W{1}<<((low+bit)%32);
    };
    // Zero-input operands: lane 0 may instead read register 28 (FIFO).
    set(15,5,24);set(20,5,fifo?28:24);set(25,5,24);
    set(51,5,24);set(56,5,24);set(61,5,24);
    set(30,16,method);set(66,16,value);
    if(emit) {
        set(82,3,5); // output method address from immediate 0
        set(85,4,fifo?1:6); // output value from ALU 0 or immediate 1
    }
    if(end)set(0,1,1);
    // Native upload words are reverse of the decoded 96-bit order.
    return {bits[2],bits[1],bits[0]};
}
static void Append(std::vector<W>& dst,const std::array<W,3>& insn){
    dst.insert(dst.end(),insn.begin(),insn.end());
}
// TU104 DRAM opcodes: ALU0 reads/writes the channel-owned 0xc00-word
// scratch bank. MME_DWRITE then a failing output must roll back that bank.
static std::array<W,3> DataRamInsn(W opcode,W address,W payload,
                                    bool end,bool emit) {
    std::array<W,3> bits{};
    const auto set=[&](unsigned low,unsigned width,W data) {
        for(unsigned bit=0;bit<width;++bit)
            if(data & (1u<<bit))
                bits[(low+bit)/32] |= W{1}<<((low+bit)%32);
    };
    set(10,5,opcode);
    set(15,5,24); set(20,5,25); set(25,5,26);
    set(30,16,address); set(66,16,payload);
    set(51,5,24); set(56,5,24); set(61,5,24);
    if(emit) {set(82,3,6);set(85,4,1);}
    if(end) set(0,1,1);
    return {bits[2],bits[1],bits[0]};
}
static std::array<W,3> LoadRegInsn(W reg,W value) {
    std::array<W,3> bits{};
    const auto set=[&](unsigned low,unsigned width,W data){
        for(unsigned bit=0;bit<width;++bit)
            if(data & (1u<<bit))
                bits[(low+bit)/32] |= W{1}<<((low+bit)%32);
    };
    set(10,5,0); // ADD reg, imm0, 0
    set(15,5,reg); set(20,5,25); set(25,5,24);
    set(30,16,value);
    set(46,5,0); set(51,5,24); set(56,5,24); set(61,5,24);
    return {bits[2],bits[1],bits[0]};
}
static std::array<W,3> DataRamWideInsn(W opcode,W address,W src_b,bool end,bool emit) {
    std::array<W,3> bits{};
    const auto set=[&](unsigned low,unsigned width,W data){
        for(unsigned bit=0;bit<width;++bit)
            if(data & (1u<<bit))
                bits[(low+bit)/32] |= W{1}<<((low+bit)%32);
    };
    set(10,5,opcode);
    set(15,5,24); set(20,5,27); set(25,5,src_b);
    set(30,16,address >> 16); set(66,16,address & 0xffff);
    set(46,5,0); set(51,5,24); set(56,5,24); set(61,5,24);
    if(emit) {set(82,3,6);set(85,4,1);}
    if(end) set(0,1,1);
    return {bits[2],bits[1],bits[0]};
}
static std::array<W,3> RegisterReadInsn(W index) {
    std::array<W,3> bits{};
    const auto set=[&](unsigned low,unsigned width,W data){
        for(unsigned bit=0;bit<width;++bit)
            if(data & (1u<<bit))
                bits[(low+bit)/32] |= W{1}<<((low+bit)%32);
    };
    set(0,1,1); // end after the next (nonemitting) instruction
    set(10,5,22); // TU104 MME_READ
    set(15,5,0); set(20,5,25); set(25,5,24);
    set(30,16,index); // first ALU operand = sign-extended immediate
    set(51,5,24); set(56,5,24); set(61,5,24);
    set(66,16,0x250);
    set(82,3,6); set(85,4,1); // method from imm1, emitted ALU read
    return {bits[2],bits[1],bits[0]};
}
int main(){
    // Actual C797 method offsets from NVIDIA clc797.h and NVK's
    // nvk_mme_build_draw[_indexed]_loop (OunceVK f5afcd2).
    {
        using D=Tegra::NativeCombinedDraw;
        static_assert(D::ControlA==0x98 && D::ControlB==0x99);
        static_assert(D::IndexFirst==0x9a && D::IndexCount==0x9b);
        static_assert(D::VertexFirst==0x9c && D::VertexCount==0x9d);
        assert(!D::IsTrigger(D::ControlA) && !D::IsTrigger(D::ControlB));
        assert(!D::IsTrigger(D::VertexFirst) && !D::IsTrigger(D::IndexFirst));
        const auto array=D::Decode(D::VertexCount,0x204,3,7,9,0,11);
        assert(array.valid && !array.indexed && array.topology==4);
        assert(array.first==7 && array.count==9 && array.instances==3);
        assert(array.base_vertex==0 && array.base_instance==11);
        const auto index=D::Decode(D::IndexCount,0x204,2,6,12,0xfffffffc,13);
        assert(index.valid && index.indexed && index.topology==4);
        assert(index.first==6 && index.count==12 && index.instances==2);
        assert(index.base_vertex==0xfffffffc && index.base_instance==13);
        const auto ignored=D::Decode(D::IndexCount,0xe04,5,1,2,3,4);
        assert(ignored.valid && ignored.base_vertex==0 && ignored.base_instance==0);
        const auto one=D::Decode(D::VertexCount,4,0,1,2,0,3);
        assert(one.valid && one.instances==1);
        assert(D::Decode(D::VertexCount,0x204,0,0,5,0,0).instances==0);
        assert(D::Decode(D::IndexCount,0x204,1,0,0,0,0).count==0);
        for(W flag:{0x10U,0x20U,0x40U,0x80U,0x100U})
            assert(!D::Decode(D::IndexCount,0x204|flag,1,0,1,0,0).valid);
        assert(!D::Decode(D::VertexCount,0x20f,1,0,1,0,0).valid);
        assert(!D::Decode(D::VertexCount,0x204,1,0,1,5,0).valid);
        assert(!D::Decode(D::VertexFirst,0x204,1,0,1,0,0).valid);
    }
    std::vector<W> code;
    Append(code,Insn(0x230,0x9876,false,true));
    Append(code,Insn(0,0,false,false,false));
    std::vector<W> fifo;
    std::vector<std::pair<W,W>> emitted;
    I macro;
    const auto read=[](W)->W{return 0;};
    const auto emit=[&](W addr,W value){emitted.emplace_back(addr,value);return true;};
    auto result=macro.Execute(std::span<const W>(code),0,fifo,read,emit);
    assert(result.success && result.consumed==0 && emitted.size()==1);
    assert(emitted[0].first==0x230 && emitted[0].second==0x9876);
    // FIFO paths use the real interpreter: one fetched parameter becomes
    // the ALU result and is emitted as a GPU method write.
    code.clear();emitted.clear();
    Append(code,Insn(0x270,0,true,true));
    Append(code,Insn(0,0,false,false,false));
    fifo={0xC0DEC0DE};
    result=macro.Execute(std::span<const W>(code),0,fifo,read,emit);
    assert(result.success && result.consumed==1 && emitted.size()==1);
    assert((emitted[0]==std::pair<W,W>(0x270,0xC0DEC0DE)));
    fifo.clear();emitted.clear();
    result=macro.Execute(std::span<const W>(code),0,fifo,read,emit);
    assert(!result.success && result.error=="parameter FIFO underflow");
    // Guest MME emit target must be checked by the engine owner.
    fifo={17};
    const auto refuse=[](W,W){return false;};
    result=macro.Execute(std::span<const W>(code),0,fifo,read,refuse);
    assert(!result.success && result.error=="unsupported emitted method");
    // The actual guest upload protocol writes 3 consecutive 32-bit words
    // for each native 96-bit instruction. Each channel owns its macro DRAM.
    Tegra::NativeAmpereMacroState state;
    // Turing code RAM supports entry points beyond 0x1000. An upload
    // pointer outside the 0x8000-word bank must saturate, ignore code
    // words and never overflow/wrap back into a valid entry (Lichii).
    // Invalid position uploads are ignored when outside the table;
    // only EXECUTING an invalid bound entry must fail closed.
    assert(state.SetCodePointer(0x1010));
    const auto uploaded_before_invalid = state.UploadedWords();
    // Exactly floor(0x8000/3) points at the final two writable code
    // words. The third write must be ignored, not wrap into RAM[0].
    auto edge_bank = std::make_shared<Tegra::NativeAmpereMacroState::CodeBank>();
    Tegra::NativeAmpereMacroState edge{nullptr, edge_bank};
    assert(edge.SetCodePointer(Tegra::NativeAmpereMacroState::MaxCodeWords / 3));
    assert(edge.PushCode(0x1234abcd));
    assert(edge.PushCode(0x5678ef90));
    assert(edge.PushCode(0xdeadbeef));
    assert(edge.UploadedWords() == Tegra::NativeAmpereMacroState::MaxCodeWords);
    assert(edge_bank->code[Tegra::NativeAmpereMacroState::MaxCodeWords - 2] == 0x1234abcd);
    assert(edge_bank->code[Tegra::NativeAmpereMacroState::MaxCodeWords - 1] == 0x5678ef90);
    assert(edge_bank->code[0] == 0);
    for (W pointer : {W(Tegra::NativeAmpereMacroState::MaxCodeWords / 3 + 1),
                      W(0x2aab), W(0x55555556)}) {
        assert(state.SetCodePointer(pointer));
        assert(state.PushCode(0xdeadbeef));
    }
    assert(state.UploadedWords() == uploaded_before_invalid);
    assert(state.SetCodePointer(0));
    for (auto w : code) assert(state.PushCode(w));
    // Out-of-table positions are legal upload traffic in native NVN.
    assert(state.SetPositionPointer(0x80));
    assert(state.BindPosition(0xffffffff));
    assert(state.SetPositionPointer(0));
    assert(state.BindPosition(0));
    emitted.clear();fifo={23};
    result=state.Execute(0xe00,std::span<const W>{fifo},read,emit);
    assert(result.success && result.consumed==1);
    assert(emitted.size()==1 && emitted.front().first==0x270 &&
           emitted.front().second==23);
    assert(!state.Execute(0xe01,std::span<const W>{fifo},read,emit).success);
    // TU104 resets the position table to PC 0. An unbound EVEN method
    // executes already-uploaded code at PC 0; validate the real output,
    // not the old artificial "unbound entry" rejection. Unwritten
    // high-bank holes and incomplete instructions are rejected below.
    result=state.Execute(0xe02,std::span<const W>{fifo},read,emit);
    assert(result.success && result.consumed==1 && emitted.size()==2);
    assert((emitted.back()==std::pair<W,W>(0x270,23)));
    Tegra::NativeAmpereMacroState high_bank;
    assert(high_bank.SetCodePointer(0x1010));
    for (auto w : code) assert(high_bank.PushCode(w));
    assert(high_bank.SetPositionPointer(0) && high_bank.BindPosition(0x1010));
    emitted.clear(); fifo = {37};
    result = high_bank.Execute(0xe00, std::span<const W>{fifo}, read, emit);
    assert(result.success && result.consumed == 1 && emitted.size() == 1);
    assert((emitted.front() == std::pair<W,W>(0x270,37)));
    // The guest may bind an unused out-of-RAM PC. The bind succeeds,
    // but trying to execute that entry is still rejected.
    assert(high_bank.BindPosition(Tegra::NativeAmpereMacroState::MaxCodeWords / 3));
    emitted.clear();
    result=high_bank.Execute(0xe02,std::span<const W>{fifo},read,emit);
    assert(!result.success && result.error=="instruction outside uploaded RAM" &&
           emitted.empty());
    // Native 3D increments the u32 position pointer across an ignored
    // out-of-table bind, including u32 wrap. Compute does not advance its
    // private cursor when the target slot is outside the 0x80-word table.
    auto position_bank=std::make_shared<Tegra::NativeAmpereMacroState::CodeBank>();
    Tegra::NativeAmpereMacroState position_3d{nullptr,position_bank};
    assert(position_3d.SetPositionPointer(0x7f));
    assert(position_3d.BindPosition(0xffffffff));
    assert(position_bank->positions[0x7f]==0xffffffff);
    assert(position_3d.BindPosition(0xabcd1234));
    assert(position_bank->positions[0]==0);
    assert(position_3d.SetPositionPointer(0xffffffff));
    assert(position_3d.BindPosition(0xfeedface));
    assert(position_3d.BindPosition(0x1010));
    assert(position_bank->positions[0]==0x1010);
    auto position_compute_code_bank=std::make_shared<Tegra::NativeAmpereMacroState::CodeBank>();
    Tegra::NativeAmpereMacroState position_compute{nullptr,position_compute_code_bank};
    assert(position_compute.SetPositionPointer(0x7f));
    assert(position_compute.BindPosition(0xffffffff,false));
    assert(position_compute.BindPosition(0x1010,false));
    assert(position_compute_code_bank->positions[0x7f]==0xffffffff &&
           position_compute_code_bank->positions[0]==0);
    // Hardware resets MME position RAM to zero. Lichii's real native
    // Maxwell3D::CallMacroMethod executes that default PC, not an
    // artificial "unbound entry" error. First prove an incomplete
    // 96-bit instruction still fails before any method can be committed.
    std::vector<W> default_program;
    Append(default_program,Insn(0x230,0x1357,false,true));
    Append(default_program,Insn(0,0,false,false,false));
    Tegra::NativeAmpereMacroState reset_entry;
    assert(reset_entry.SetCodePointer(0));
    assert(reset_entry.PushCode(default_program[0]));
    assert(reset_entry.PushCode(default_program[1]));
    emitted.clear();fifo.clear();
    result=reset_entry.Execute(0xe00,std::span<const W>{},read,emit);
    assert(!result.success && result.error=="unbound macro entry" &&
           emitted.empty());
    for (std::size_t k=2;k<default_program.size();++k)
        assert(reset_entry.PushCode(default_program[k]));
    result=reset_entry.Execute(0xe00,std::span<const W>{},read,emit);
    assert(result.success && emitted.size()==1 &&
           (emitted.front()==std::pair<W,W>(0x230,0x1357)));
    // A high-bank write (PC 0x1010) raises the uploaded-word watermark,
    // but never initializes the implicit PC=0 entry. Reject unwritten
    // code rather than interpreting the zero-filled hole.
    Tegra::NativeAmpereMacroState hole;
    assert(hole.SetCodePointer(0x1010));
    for (W word:default_program)assert(hole.PushCode(word));
    emitted.clear();
    result=hole.Execute(0xe00,std::span<const W>{},read,emit);
    assert(!result.success && result.error=="unbound macro entry" &&
           emitted.empty());
    assert(hole.SetPositionPointer(0) && hole.BindPosition(0x1010));
    result=hole.Execute(0xe00,std::span<const W>{},read,emit);
    assert(result.success && emitted.size()==1 &&
           (emitted.front()==std::pair<W,W>(0x230,0x1357)));
    // A channel without any local upload executes the same process
    // code bank's reset entry. The bank lock protects that upload,
    // while the per-channel register callback and DRAM stay isolated.
    auto shared_zero=std::make_shared<Tegra::NativeAmpereMacroState::CodeBank>();
    Tegra::NativeAmpereMacroState writer_zero{nullptr,shared_zero};
    Tegra::NativeAmpereMacroState reader_zero{nullptr,shared_zero};
    assert(writer_zero.SetCodePointer(0));
    for(W word:default_program)assert(writer_zero.PushCode(word));
    emitted.clear();
    result=reader_zero.Execute(0xe10,std::span<const W>{},read,emit);
    assert(result.success && emitted.size()==1 &&
           (emitted.front()==std::pair<W,W>(0x230,0x1357)));

    // Lichii NativeMacroContext::engine has one code upload cursor even when
    // different GPU channels write the shared TU104 code bank. A per-channel
    // cursor would overwrite instruction 0 with subsequent words.
    auto shared_upload = std::make_shared<Tegra::NativeAmpereMacroState::CodeBank>();
    Tegra::NativeAmpereMacroState upload_a{nullptr,shared_upload};
    Tegra::NativeAmpereMacroState upload_b{nullptr,shared_upload};
    assert(upload_a.SetCodePointer(0));
    for(std::size_t k=0;k<default_program.size();++k) {
        if((k & 1u)==0)
            assert(upload_a.PushCode(default_program[k]));
        else
            assert(upload_b.PushCode(default_program[k]));
    }
    assert(upload_a.UploadedWords()==default_program.size());
    assert(upload_b.UploadedWords()==default_program.size());
    for(std::size_t k=0;k<default_program.size();++k)
        assert(shared_upload->code[k]==default_program[k]);
    emitted.clear();
    // Position-bind cursors remain independent per-channel, although
    // their position-table entries and code contents are shared.
    assert(upload_b.SetPositionPointer(0) && upload_b.BindPosition(0));
    result=upload_a.Execute(0xe00,std::span<const W>{},read,emit);
    assert(result.success && emitted.size()==1 &&
           (emitted.front()==std::pair<W,W>(0x230,0x1357)));
    // A code-pointer update by B redirects subsequent code words from A.
    // Code bank isolation between processes is covered by process_banks below.
    assert(upload_b.SetCodePointer(2));
    assert(upload_a.PushCode(0x125535ab));
    assert(shared_upload->code[6]==0x125535ab);
    assert(shared_upload->code[0]==default_program[0]);

    // P2.4: macro writes must be atomic at the GPU-method boundary.
    // A later invalid output cannot dispatch an earlier valid PCAS/draw.
    Tegra::NativeAmpereMacroState atomic;
    code.clear();
    Append(code,Insn(0x230,0xAAAA,false,false));
    Append(code,Insn(0x10,0xBBBB,false,true)); // invalid 3D method after valid emit
    Append(code,Insn(0,0,false,false,false));
    assert(atomic.SetCodePointer(0));
    for(W w:code) assert(atomic.PushCode(w));
    assert(atomic.SetPositionPointer(0) && atomic.BindPosition(0));
    std::vector<std::pair<W,W>> committed;
    const auto allowed=[](W addr,W){return addr>=0x40 && addr<0xe00;};
    const auto commit=[&](W addr,W val){committed.emplace_back(addr,val);};
    const auto valid=[](){return true;};
    result=atomic.ExecuteStaged(0xe00,std::span<const W>{},read,allowed,commit,valid);
    assert(!result.success && committed.empty());
    // With BOTH outputs admissible, preserve the exact emission order.
    const auto allow_all=[](W addr,W){return addr<0xe00;};
    result=atomic.ExecuteStaged(0xe00,std::span<const W>{},read,allow_all,commit,valid);
    assert(result.success && committed.size()==2);
    assert((committed[0]==std::pair<W,W>(0x230,0xAAAA)));
    assert((committed[1]==std::pair<W,W>(0x10,0xBBBB)));
    committed.clear();
    // A late invalid native register read must not publish an earlier
    // perfectly valid method, even if the interpreter itself returns true.
    Tegra::NativeAmpereMacroState late_read;
    code.clear();
    Append(code,Insn(0x230,0x1234,false,false));
    Append(code,RegisterReadInsn(0x4000));
    Append(code,Insn(0,0,false,false,false));
    assert(late_read.SetCodePointer(0));
    for(W w:code) assert(late_read.PushCode(w));
    assert(late_read.SetPositionPointer(0) && late_read.BindPosition(0));
    bool bad_native_read=false;
    const auto read_checked=[&](W index)->W {
        if(index>=0x1000){bad_native_read=true;return 0;}
        return index;
    };
    result=late_read.ExecuteStaged(
        0xe00,std::span<const W>{},read_checked,allow_all,commit,
        [&]{return !bad_native_read;});
    assert(!result.success && bad_native_read && committed.empty());

    // The native 0xc00-word MME data RAM is also a transaction: an error
    // after DWRITE must not corrupt a later, valid macro from this channel.
    Tegra::NativeAmpereMacroState ram_state;
    code.clear(); committed.clear();
    Append(code,DataRamInsn(31,0x27,0x42,false,false));
    Append(code,Insn(0x10,0,false,true));
    Append(code,Insn(0,0,false,false,false));
    assert(ram_state.SetCodePointer(0));
    for(W w:code) assert(ram_state.PushCode(w));
    assert(ram_state.SetPositionPointer(0) && ram_state.BindPosition(0));
    result=ram_state.ExecuteStaged(
        0xe00,std::span<const W>{},read,allowed,commit,valid);
    assert(!result.success && committed.empty());
    code.clear();
    Append(code,DataRamInsn(30,0x27,0x230,true,true));
    Append(code,Insn(0,0,false,false,false));
    assert(ram_state.SetCodePointer(3));
    for(W w:code) assert(ram_state.PushCode(w));
    assert(ram_state.SetPositionPointer(1) && ram_state.BindPosition(3));
    result=ram_state.ExecuteStaged(
        0xe02,std::span<const W>{},read,allowed,commit,valid);
    assert(result.success && committed.size()==1 &&
           (committed[0]==std::pair<W,W>(0x230,0)));
    committed.clear();
    // A validator may throw after a successful TU104 DWRITE. Validation
    // still precedes GPU-method commit, so the channel's DRAM must be
    // restored before unwinding and the next macro must read the old zero.
    code.clear();
    Append(code,DataRamInsn(31,0x27,0x42,false,false));
    Append(code,Insn(0x230,0xA55A,false,true));
    Append(code,Insn(0,0,false,false,false));
    assert(ram_state.SetCodePointer(5));
    for(W w:code) assert(ram_state.PushCode(w));
    assert(ram_state.SetPositionPointer(2) && ram_state.BindPosition(5));
    bool validator_threw{};
    try {
        (void)ram_state.ExecuteStaged(
            0xe04,std::span<const W>{},read,allowed,commit,
            []() -> bool { throw std::runtime_error("channel epoch changed"); });
    } catch (const std::runtime_error&) {
        validator_threw = true;
    }
    assert(validator_threw && committed.empty());
    result=ram_state.ExecuteStaged(
        0xe02,std::span<const W>{},read,allowed,commit,valid);
    assert(result.success && committed.size()==1 &&
           (committed[0]==std::pair<W,W>(0x230,0)));
    committed.clear();
    // Commit callbacks can also fail after a successful interpreter run.
    // External GPU effects cannot be undone, so the Puller poisons its
    // native channel; the reusable MME DRAM must not retain the write.
    bool commit_threw{};
    try {
        (void)ram_state.ExecuteStaged(
            0xe04,std::span<const W>{},read,allowed,
            [](W,W) { throw std::runtime_error("GPU method commit failed"); },
            valid);
    } catch (const std::runtime_error&) {
        commit_threw = true;
    }
    assert(commit_threw && committed.empty());
    result=ram_state.ExecuteStaged(
        0xe02,std::span<const W>{},read,allowed,commit,valid);
    assert(result.success && committed.size()==1 &&
           (committed[0]==std::pair<W,W>(0x230,0)));
    committed.clear();

    // MKW / Lichii d0c0cb8: one GPU channel exposes one MME data RAM to
    // both native 3D and Compute. Their code/position RAM remains separate,
    // and a second channel must never see the first channel's word 0x27.
    Tegra::NativeAmpereMacroState::DataRam shared_channel_ram{};
    Tegra::NativeAmpereMacroState::DataRam other_channel_ram{};
    Tegra::NativeAmpereMacroState channel_3d{&shared_channel_ram};
    Tegra::NativeAmpereMacroState channel_compute{&shared_channel_ram};
    Tegra::NativeAmpereMacroState other_compute{&other_channel_ram};
    const auto load_single = [&](Tegra::NativeAmpereMacroState& target,
                                 const std::array<W,3>& first) {
        std::vector<W> local;
        Append(local, first);
        Append(local, Insn(0,0,false,false,false));
        assert(target.SetCodePointer(0));
        for (W word : local) assert(target.PushCode(word));
        assert(target.SetPositionPointer(0) && target.BindPosition(0));
    };
    load_single(channel_3d, DataRamInsn(31,0x27,0x3579,true,false));
    result=channel_3d.ExecuteStaged(
        0xe00,std::span<const W>{},read,allow_all,
        [](W,W){},valid);
    assert(result.success);

    load_single(channel_compute, DataRamInsn(30,0x27,0x230,true,true));
    committed.clear();
    result=channel_compute.ExecuteStaged(
        0xe00,std::span<const W>{},read,allow_all,commit,valid);
    assert(result.success && committed.size()==1 &&
           (committed[0]==std::pair<W,W>(0x230,0x3579)));

    load_single(other_compute, DataRamInsn(30,0x27,0x230,true,true));
    committed.clear();
    result=other_compute.ExecuteStaged(
        0xe00,std::span<const W>{},read,allow_all,commit,valid);
    assert(result.success && committed.size()==1 &&
           (committed[0]==std::pair<W,W>(0x230,0)));

    // A rejected 3D macro transaction restores the shared channel RAM, so
    // Compute still reads the last committed QMD ring base.
    Tegra::NativeAmpereMacroState rejected_3d{&shared_channel_ram};
    load_single(rejected_3d, DataRamInsn(31,0x27,0x468a,true,false));
    result=rejected_3d.ExecuteStaged(
        0xe00,std::span<const W>{},read,allow_all,
        [](W,W){},[](){return false;});
    assert(!result.success);
    committed.clear();
    result=channel_compute.ExecuteStaged(
        0xe00,std::span<const W>{},read,allow_all,commit,valid);
    assert(result.success && committed.size()==1 &&
           (committed[0]==std::pair<W,W>(0x230,0x3579)));
    committed.clear();

    // Upstream Lichii NativeMacroContext: code/positions belong to the
    // process generation, while each GPU channel retains its own 0xc00-word
    // DRAM. Exercise the active bank object through the real interpreter,
    // not a copied C++ model. Compute has a distinct code bank.
    auto process_banks=std::make_shared<Tegra::NativeAmpereMacroBanks>();
    auto new_process_banks=std::make_shared<Tegra::NativeAmpereMacroBanks>();
    Tegra::NativeAmpereMacroState::DataRam dram_a{},dram_b{},dram_compute{};
    Tegra::NativeAmpereMacroState a_channel{&dram_a,process_banks->graphics};
    Tegra::NativeAmpereMacroState b_channel{&dram_b,process_banks->graphics};
    Tegra::NativeAmpereMacroState compute_bank{&dram_compute,process_banks->compute};
    Tegra::NativeAmpereMacroState unrelated_process{&dram_compute,new_process_banks->graphics};
    load_single(a_channel,DataRamInsn(31,0x27,0x3579,true,false));
    assert(!compute_bank.Execute(0xe00,std::span<const W>{},read,emit).success);
    assert(!unrelated_process.Execute(0xe00,std::span<const W>{},read,emit).success);
    result=a_channel.ExecuteStaged(0xe00,std::span<const W>{},read,allow_all,
                                  [](W,W){},valid);
    assert(result.success && dram_a[0x27]==0x3579 && dram_b[0x27]==0);
    // The second channel did not upload a single code word or position.
    result=b_channel.ExecuteStaged(0xe00,std::span<const W>{},read,allow_all,
                                  [](W,W){},valid);
    assert(result.success && dram_b[0x27]==0x3579 && dram_compute[0x27]==0);
    // A code/entry upload on channel A remains visible to B, never to a
    // different process generation or the independent compute code bank.
    assert(a_channel.UploadedWords()==b_channel.UploadedWords());
    assert(compute_bank.UploadedWords()==0);
    assert(unrelated_process.UploadedWords()==0);

    // Lichii row 58 / TU104 DMA_READ_FIFOED: a staged MME method may
    // append GPU-read words to the current load FIFO before the following
    // instruction consumes them. The injected FIFO is transaction-local.
    Tegra::NativeAmpereMacroState fifoed_state;
    code.clear(); committed.clear();
    Append(code,Insn(0x158,1,false,false));
    Append(code,Insn(0x270,0,true,true));
    Append(code,Insn(0,0,false,false,false));
    assert(fifoed_state.SetCodePointer(0));
    for(W w:code) assert(fifoed_state.PushCode(w));
    assert(fifoed_state.SetPositionPointer(0) && fifoed_state.BindPosition(0));
    // The production effects owner passes a staged-register-write callback.
    // FIFOED changes only the load FIFO, not readable GPU registers.
    const auto fifoed_effect=[](W address,W count,std::vector<W>& load_fifo,
                                Tegra::NativeAmpereMacroState::DataRam&,
                                const auto&, const auto&, const auto&) {
        if(address==0x158) {
            if(count!=1) return false;
            load_fifo.push_back(0xD00DFEED);
        }
        return true;
    };
    result=fifoed_state.ExecuteStagedWithEffects(
        0xe00,std::span<const W>{},read,allow_all,fifoed_effect,commit,valid);
    assert(result.success && result.consumed==1 && committed.size()==2);
    assert((committed[0]==std::pair<W,W>(0x158,1)));
    assert((committed[1]==std::pair<W,W>(0x270,0xD00DFEED)));
    committed.clear();

    // The per-channel FIFO is reused, but must never retain words across
    // calls, including a failed FIFO underflow.
    emitted.clear();
    const std::array<W,1> first_parameter{12};
    result=state.Execute(0xe00,std::span<const W>{first_parameter},read,emit);
    assert(result.success && result.consumed==1 && emitted.size()==1 &&
           emitted.back().second==12);
    emitted.clear();
    const std::array<W,1> second_parameter{41};
    result=state.Execute(0xe00,std::span<const W>{second_parameter},read,emit);
    assert(result.success && result.consumed==1 && emitted.size()==1 &&
           emitted.back().second==41);
    emitted.clear();
    result=state.Execute(0xe00,std::span<const W>{},read,emit);
    assert(!result.success && result.error=="parameter FIFO underflow" && emitted.empty());

    // Read-only MME programs do not request the 12 KiB backup. The
    // callback is invoked before each valid DWRITE, not on DREAD.
    Tegra::TuringMacroInterpreter callback_macro;
    Tegra::TuringMacroInterpreter::DataRam callback_ram{};
    callback_macro.active_dram = &callback_ram;
    code.clear(); fifo.clear();
    Append(code,DataRamInsn(30,0x27,0x230,true,true));
    Append(code,Insn(0,0,false,false,false));
    unsigned snapshots_requested = 0;
    result=callback_macro.Execute(std::span<const W>{code},0,fifo,read,
                                  [](W,W){return true;},
                                  [&]{++snapshots_requested;});
    assert(result.success && snapshots_requested==0);
    code.clear();
    Append(code,DataRamInsn(31,0x27,0x42,false,false));
    Append(code,DataRamInsn(31,0x27,0x43,true,false));
    Append(code,Insn(0,0,false,false,false));
    result=callback_macro.Execute(std::span<const W>{code},0,fifo,read,
                                  [](W,W){return true;},
                                  [&]{++snapshots_requested;});
    assert(result.success && snapshots_requested==2 && callback_ram[0x27]==0x43);

    // Ampere MME decodes only the low 12 address bits of the data RAM.
    // DKB (x=0x01000809) and Pokopia (x=0x0100060d) carry tag bits above
    // the index; the old full-32-bit check rejected both macros.
    {
        Tegra::TuringMacroInterpreter wide_macro;
        Tegra::TuringMacroInterpreter::DataRam wide_ram{};
        wide_macro.active_dram = &wide_ram;
        wide_ram[0x60d] = 0x1234;
        code.clear(); emitted.clear(); fifo.clear();
        Append(code,DataRamWideInsn(30,0x0100060dU,24,true,true));
        Append(code,Insn(0,0,false,false,false));
        result=wide_macro.Execute(std::span<const W>{code},0,fifo,read,emit);
        assert(result.success && emitted.size()==1 &&
               emitted[0].first==0x60d && emitted[0].second==0x1234);
        // A tagged DWRITE writes the masked index using a loaded payload.
        code.clear(); emitted.clear();
        Append(code,LoadRegInsn(0,0x99));
        Append(code,DataRamWideInsn(31,0x0100060dU,0,false,false));
        Append(code,DataRamInsn(30,0x60d,0x230,true,true));
        Append(code,Insn(0,0,false,false,false));
        result=wide_macro.Execute(std::span<const W>{code},0,fifo,read,emit);
        assert(result.success && wide_ram[0x60d]==0x99 &&
               emitted.size()==1 && emitted[0].first==0x230 && emitted[0].second==0x99);
        // A real out-of-range 12-bit index still fails with the raw address.
        code.clear(); emitted.clear();
        Append(code,DataRamWideInsn(30,0x01000c00U,24,true,false));
        result=wide_macro.Execute(std::span<const W>{code},0,fifo,read,emit);
        assert(!result.success && result.error=="data RAM read out of bounds" &&
               result.failure_x==0x01000c00U);
    }

    // A native DMA_READ mutates channel DRAM, so it must snapshot before
    // a later unsupported method rejects the entire staged macro.
    Tegra::NativeAmpereMacroState::DataRam dma_ram{};
    Tegra::NativeAmpereMacroState dma_state{&dma_ram};
    code.clear();
    Append(code,Insn(0x157,1,false,false));
    Append(code,Insn(0xe18,0,false,true));
    Append(code,Insn(0,0,false,false,false));
    assert(dma_state.SetCodePointer(0));
    for(W w:code) assert(dma_state.PushCode(w));
    assert(dma_state.SetPositionPointer(0) && dma_state.BindPosition(0));
    // DMA_READ changes DRAM and snapshots it, but this synthetic instruction
    // has no additional GPU register side effect to project.
    const auto dma_effect=[](W address,W count,std::vector<W>&,
                             Tegra::NativeAmpereMacroState::DataRam& ram,
                             const auto&, const auto& before_write, const auto&) {
        if(address==0x157) {
            assert(count==1);
            before_write();
            ram[0x27]=0x12345678;
        }
        return true;
    };
    committed.clear();
    result=dma_state.ExecuteStagedWithEffects(
        0xe00,std::span<const W>{},read,allow_all,dma_effect,commit,valid);
    assert(!result.success && committed.empty() && dma_ram[0x27]==0);

    std::vector<W> oversized(Tegra::NativeAmpereMacroState::MaxFifo+1,3);
    auto too_many=state.Execute(0xe00,std::span<const W>{oversized},read,emit);
    assert(!too_many.success &&
           too_many.error=="native macro FIFO limit exceeded");
    // A truncated 96-bit program must not execute or read outside RAM.
    code={1};
    result=macro.Execute(std::span<const W>(code),0,fifo,read,emit);
    assert(!result.success && result.error=="instruction outside uploaded RAM");
    // A nonterminated MME sequence never falls through into unknown memory.
    code.clear();fifo.clear();
    Append(code,Insn(0,0,false,false,false));Append(code,Insn(0,0,false,false,false));
    result=macro.Execute(std::span<const W>(code),0,fifo,read,emit);
    assert(!result.success && result.error=="instruction outside uploaded RAM");

    // P2.4: a guest MME_READ may request a register beyond its native
    // class's declared bank. The engine must reject that read before an
    // emitted QMD/PCAS method can use a fabricated zero register value.
    code.clear(); fifo.clear(); emitted.clear();
    Append(code,RegisterReadInsn(0x120));
    Append(code,Insn(0,0,false,false,false));
    bool out_of_range=false;
    const auto checked_read=[&](W index)->W {
        if(index >= 0x1000) {out_of_range=true; return 0;}
        assert(index == 0x120);
        return 0xFEEDBEEF;
    };
    const auto checked_emit=[&](W address,W value)->bool {
        if(out_of_range) return false;
        emitted.emplace_back(address,value);
        return true;
    };
    result=macro.Execute(std::span<const W>(code),0,fifo,checked_read,checked_emit);
    assert(result.success && !out_of_range && emitted.size()==1);
    assert(emitted.front().first==0x250 && emitted.front().second==0xFEEDBEEF);
    code.clear(); emitted.clear();
    Append(code,RegisterReadInsn(0x4000));
    Append(code,Insn(0,0,false,false,false));
    out_of_range=false;
    result=macro.Execute(std::span<const W>(code),0,fifo,checked_read,checked_emit);
    assert(out_of_range && !result.success && emitted.empty());

    // Ampere MME_DMA_REDUCTION (method 0x15a): bits 2:0 select the op, bits
    // 5:4 select signed format (1=signed), bit 8 selects a 64-bit scalar.
    {
        using U32 = std::uint32_t;
        using S32 = std::int32_t;
        using U64 = std::uint64_t;
        using S64 = std::int64_t;
        // ADD unsigned / signed use wrapping two's complement.
        assert((I::ApplyDmaReduction<U32, S32>(0, 0xfffffff0u, 0x20u) == 0x10u));
        assert((I::ApplyDmaReduction<U32, S32>(0, U32(-5), U32(3)) == U32(-2)));
        // MIN and MAX: unsigned vs signed operand ordering differs.
        assert((I::ApplyDmaReduction<U32, S32>(1, 10u, 20u) == 10u));
        assert((I::ApplyDmaReduction<U32, S32>(2, 10u, 20u) == 20u));
        assert((I::ApplyDmaReduction<U32, S32>(1 | (1u << 4), U32(-1), 5u) == U32(-1)));
        assert((I::ApplyDmaReduction<U32, S32>(2 | (1u << 4), U32(-1), 5u) == 5u));
        // INC/DEC wrap at the operand bound (saturating counter).
        assert((I::ApplyDmaReduction<U32, S32>(3, 4u, 5u) == 5u));
        assert((I::ApplyDmaReduction<U32, S32>(3, 5u, 5u) == 0u));
        assert((I::ApplyDmaReduction<U32, S32>(4, 0u, 5u) == 5u));
        assert((I::ApplyDmaReduction<U32, S32>(4, 5u, 5u) == 4u));
        assert((I::ApplyDmaReduction<U32, S32>(4, 6u, 5u) == 5u));
        // Bitwise ops and the 64-bit path.
        assert((I::ApplyDmaReduction<U32, S32>(5, 0xf0u, 0x3cu) == 0x30u));
        assert((I::ApplyDmaReduction<U32, S32>(6, 0xf0u, 0x0fu) == 0xffu));
        assert((I::ApplyDmaReduction<U32, S32>(7, 0xf0u, 0xffu) == 0x0fu));
        assert((I::ApplyDmaReduction<U64, S64>(0 | (1u << 8),
                                               U64(0xfffffffffffffffeULL), U64(4)) == 2ULL));
        assert((I::ApplyDmaReduction<U64, S64>(2 | (1u << 4) | (1u << 8),
                                               U64(-7), U64(2)) == 2ULL));
    }
}
