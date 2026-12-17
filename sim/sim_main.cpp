// sim_main.cpp - Verilator-based simulation harness for the MOS 6502 SoC.
//
// Builds a minimal extern "C" shared library (libmos6502.so) that exposes:
//   sim_create/sim_destroy   - lifecycle
//   sim_reset(ctx, cycles)  - hold reset low for `cycles` full clock cycles, then release
//   sim_step(ctx)           - advance exactly one full clock cycle
//   sim_load_bytes(ctx, addr, data, len)  - poke bytes into RAM (backdoor)
//   sim_read_mem/sim_write_mem              - RAM access (backdoor)
//   sim_push_rx/sim_pop_tx                  - RX injection / TX draining (backdoor)
//   sim_get_state(ctx, out)                 - pc/a/x/y/sp/p/cycle_count
//
// Internal RTL access uses Verilator's public_flat_rw flat signals, which are
// reachable through the generated root instance (`dut->rootp`). The mangled
// signal names are implementation details; nothing here is part of the C ABI.

#include "Vsoc_6502.h"
#include "Vsoc_6502___024root.h"
#include "verilated.h"

#include <cstdint>
#include <cstddef>

extern "C" {

// ---- C ABI ----------------------------------------------------------------

struct CpuState_t {
    uint16_t pc;
    uint8_t  a;
    uint8_t  x;
    uint8_t  y;
    uint8_t  sp;
    uint8_t  p;
    uint32_t cycle_count;
};

// FSM visibility for cycle-stepping debuggers.
struct CpuDebug_t {
    uint8_t fsm_state;   // value of cpu_6502_core ST_* states (0-13)
    uint8_t opcode;      // last opcode fetched
};

struct SimCtx {
    Vsoc_6502* dut;
};

// Returned as an opaque handle (NULL on allocation failure).
SimCtx* sim_create() {
    SimCtx* s = new SimCtx();
    try {
        s->dut = new Vsoc_6502();
    } catch (...) {
        delete s;
        return nullptr;
    }
    s->dut->clk  = 0;
    s->dut->rst_n = 0;
    s->dut->eval();
    return s;
}

void sim_destroy(SimCtx* s) {
    if (!s) return;
    if (s->dut) {
        s->dut->final();
        delete s->dut;
    }
    delete s;
}

void sim_reset(SimCtx* s, uint32_t cycles) {
    if (!s || !s->dut) return;
    s->dut->rst_n = 0;
    s->dut->eval();
    for (uint32_t i = 0; i < cycles; i++) {
        s->dut->clk = 1; s->dut->eval();
        s->dut->clk = 0; s->dut->eval();
    }
    s->dut->rst_n = 1;
    s->dut->eval();
}

void sim_step(SimCtx* s) {
    if (!s || !s->dut) return;
    s->dut->clk = 1; s->dut->eval();   // rising edge: FSM transitions
    s->dut->clk = 0; s->dut->eval();   // falling edge: settle
}

void sim_load_bytes(SimCtx* s, uint16_t addr, const uint8_t* data, uint32_t len) {
    if (!s || !s->dut || !data) return;
    auto& mem = s->dut->rootp->soc_6502__DOT__u_ram__DOT__mem;
    for (uint32_t i = 0; i < len; i++) {
        uint32_t a = (uint32_t)addr + i;
        if (a < mem.size())
            mem[a] = data[i];
    }
}

uint8_t sim_read_mem(SimCtx* s, uint16_t addr) {
    if (!s || !s->dut) return 0;
    return s->dut->rootp->soc_6502__DOT__u_ram__DOT__mem[addr];
}

void sim_write_mem(SimCtx* s, uint16_t addr, uint8_t val) {
    if (!s || !s->dut) return;
    s->dut->rootp->soc_6502__DOT__u_ram__DOT__mem[addr] = val;
}

// Inject a byte into the RX queue. Returns 1 on success, 0 if the queue is full.
int sim_push_rx(SimCtx* s, uint8_t byte) {
    if (!s || !s->dut) return 0;
    auto* root = s->dut->rootp;
    uint8_t count = root->soc_6502__DOT__u_uart__DOT__rx_count;
    if (count >= 64) return 0;
    uint8_t tail = root->soc_6502__DOT__u_uart__DOT__rx_tail;
    root->soc_6502__DOT__u_uart__DOT__rx_queue[tail] = byte;
    tail = (tail == 63) ? 0 : tail + 1;
    root->soc_6502__DOT__u_uart__DOT__rx_tail  = tail;
    root->soc_6502__DOT__u_uart__DOT__rx_count = count + 1;
    return 1;
}

// Drain a byte from the TX queue (out_byte is only written on success).
// Returns 1 on success, 0 if the queue is empty.
int sim_pop_tx(SimCtx* s, uint8_t* out_byte) {
    if (!s || !s->dut || !out_byte) return 0;
    auto* root = s->dut->rootp;
    uint8_t count = root->soc_6502__DOT__u_uart__DOT__tx_count;
    if (count == 0) return 0;
    uint8_t head = root->soc_6502__DOT__u_uart__DOT__tx_head;
    *out_byte = root->soc_6502__DOT__u_uart__DOT__tx_queue[head];
    head = (head == 63) ? 0 : head + 1;
    root->soc_6502__DOT__u_uart__DOT__tx_head  = head;
    root->soc_6502__DOT__u_uart__DOT__tx_count = count - 1;
    return 1;
}

void sim_get_state(SimCtx* s, struct CpuState_t* out) {
    if (!s || !s->dut || !out) return;
    out->pc         = s->dut->pc;
    out->a          = s->dut->reg_a;
    out->x          = s->dut->reg_x;
    out->y          = s->dut->reg_y;
    out->sp         = s->dut->reg_sp;
    out->p          = s->dut->reg_p;
    out->cycle_count = s->dut->cycle_count;
}

void sim_get_debug(SimCtx* s, struct CpuDebug_t* out) {
    if (!s || !s->dut || !out) return;
    out->fsm_state = s->dut->dbg_state;
    out->opcode    = s->dut->dbg_opcode;
}

} // extern "C"
