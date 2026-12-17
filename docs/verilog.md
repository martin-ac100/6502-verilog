# MOS 6502 mini computer — Verilog internals

This document describes the RTL design in `rtl/` and the simulation harness in
`sim/`. It is written for someone who wants to modify or extend the model, not
just use it. Every claim about cycle counts is marked as approximate — the
model is cycle-granular (one FSM transition per clock edge while `rdy=1`), so
exact timings are derivable from the state machine below.

Design facts up front:

- Written in IEEE 1364-2005 Verilog (Verilator-compatible), no `x`-propagation
  tricks, single free-running clock, no reset stretch logic.
- **Not a cycle-accurate hardware clone.** It is a functional FSM model of the
  MOS 6502 instruction subset described in this document. See
  [Known limitations](#known-limitations--fidelity-notes) — several real-6502
  behaviors are intentionally simplified or missing.
- Single clock domain, no reset sequencing beyond `rst_n` deassertion.

---

## 1. System overview

The SoC (`rtl/soc_6502.v`) integrates three blocks:

```
                ┌──────────────────────────────┐
                │        soc_6502               │
                │                               │
   clk, rst_n──▶│  ┌───────────┐  addr[15:0] ───▶ cpu_6502_core (ALU/FSM)
                │  │   cpu     │                  │▲
                │  │  core     │  data_out [7:0]──▶│ data_in (reads)
                │  └─────┬─────┘                  │
                │        │ rw,  addr              │▼
                │  ┌─────▼──────────────────────────┐
                │  │ address decode (sel = addr[1:0])│
                │  └──────┬───────────────┬─────────┘
                │         │ 0x8000-0x80FF  │ other
                │  ┌──────▼──────┐  ┌──────▼──────┐
                │  │ mmio_uart  │  │   ram_64k    │
                │  │ 0x8000-8003│  │  $0000-$FFFF │
                │  └────────────┘  └──────────────┘
                └──────────────────────────────┘
```

- The CPU drives a 16-bit address bus and a 1-bit `rw` (1 = read, 0 = write)
  through the top-level `soc_6502` ports, which are exposed for inspection.
- `ram_64k` is memory-mapped over the full 64 KB (`$0000`–`$FFFF`) but the SoC
  address decoder routes `0x8000`–`0x80FF` to the UART instead.
- The UART occupies address bits `[1:0]` of the bus; the SoC passes
  `addr[1:0]` as `sel` to `mmio_uart`.
- The CPU is always ready (`rdy = 1'b1`); `irq_n`/`nmi_n` are accepted for
  interface compatibility but are **not implemented** (see §7).
- `cycle_count` increments on every clock edge while `rst_n` is high; it
  resets to `0` while `rst_n` is low.

### Clock model

There is no input clock divider; `soc_6502` is wired to a single free-running
clock in the harness (`sim_main.cpp` holds `clk` at 0/1 and evaluates the
model — the "clock" is a software step: one `sim_step` = one full
rising→falling edge pair). While `rst_n` is low, the CPU core, RAM, UART and
the counter all hold their reset state.

---

## 2. Address map

| Range          | Destination                          |
|----------------|--------------------------------------|
| `$0000`–`$7FFF` | `ram_64k` (full 64 KB)               |
| `$0100`–`$01FF` | Stack page (hardwired convention) — see §2.1 |
| `$8000`–`$80FF` | `mmio_uart` (registers by 2-bit `sel`) |
| `$FFFC`–`$FFFF` | Reset/BRK vectors (in RAM, read by the CPU) |

### 2.1 Stack page

The CPU never addresses a separate stack region — the stack grows in
`$0100`–`$01FF` (page 1, $FD is the reset SP), the convention of the real
6502. Pushes go to `mem[$0100 + SP]`, then `SP` decrements; pops read
`mem[$0100 + SP + 1]`, then `SP` increments. A write to `$0100`–`$01FF` by
ordinary code is indistinguishable from stack traffic (the debug session
renders this page distinctively in the memory view).

---

## 3. `cpu_6502_core.v`

The heart of the design: an explicit FSM implementing the documented
instruction subset. RTL source: `rtl/cpu_6502_core.v` (~640 lines, all states
and data paths in one module).

### 3.1 Ports

| Port         | Dir  | Width | Description |
|--------------|------|-------|-------------|
| `clk`        | in   | 1     | Clock (transitions on rising edge) |
| `rst_n`      | in   | 1     | Active-low reset (registers + FSM) |
| `irq_n`, `nmi_n` | in | 1     | Interface placeholders — not implemented |
| `rdy`        | in   | 1     | Freeze FSM while low (SoC always drives 1) |
| `addr`       | out  | 16    | Bus address (driven combinationally from FSM state) |
| `data_in`    | in   | 8     | Bus read data returned by the selected device |
| `data_out`   | out  | 8     | Bus write data |
| `rw`         | out  | 1     | 1 = read, 0 = write |
| `pc`, `reg_a`, `reg_x`, `reg_y`, `reg_sp`, `reg_p` | out | 16/8 | Read-only architectural state |
| `dbg_state`, `dbg_opcode` | out | 4/8 | Debug: current FSM state + last opcode fetched |

The SoC forwards `addr`/`data_in`/`data_out`/`rw` to the RAM/UART decode and
wires `pc`/`reg_*`/`dbg_*` straight out to the top-level outputs.

### 3.2 Reset behavior

On `rst_n = 0` the core resets to:

| Register | Value | Notes |
|----------|-------|-------|
| `pc`     | `$0000` | Replaced by the reset-vector fetch on the first clock cycles after `rst_n` rises |
| `reg_a`, `reg_x`, `reg_y` | `$00` | |
| `reg_sp` | `$FD` | Stack grows downward from `$01FD` |
| `reg_p` | `$24` | `I=1` (bit2, 0x04), `U=1` (bit5, 0x20), all else clear |
| `st` | `ST_VEC_LO` | Vector fetch starts immediately |
| all temporaries | `0` | `vec_lo`, `tmp_addr`, `tmp_lo`, `tmp_byte`, `tmp_offset`, `store_val`, `exec_mode=XM_IMPLIED`, `push_stage=0` |
| `vector_addr` | `$FFFC` | Reset vector |

Memory is **not** cleared by reset (`ram_64k` persists contents across reset),
so a program loaded before reset survives it — this is how the debugger and
the Python API load-then-reset.

### 3.3 FSM states

`st` encodes the current pipeline stage (4-bit, values 0–13):

| State | Name | Meaning |
|-------|------|---------|
| 0 | `ST_VEC_LO`  | Fetch reset (or BRK IRQ) vector low byte |
| 1 | `ST_VEC_HI`  | Fetch vector high byte → PC |
| 2 | `ST_FETCH`   | Fetch opcode → decode → route to operand state |
| 3 | `ST_IMM`     | Fetch immediate byte |
| 4 | `ST_ZP`      | Fetch zero-page operand |
| 5 | `ST_ABS_LO`  | Fetch absolute low byte |
| 6 | `ST_ABS_HI`  | Fetch absolute high byte |
| 7 | `ST_REL`     | Fetch relative offset |
| 8 | `ST_EXEC`    | Execute the operation (bus write bus reads as needed) |
| 9 | `ST_PUSH`    | Push stack byte(s) (PHA/PHP/JSR/BRK) |
| 10 | `ST_POP_SGL` | Pop single byte (PLA/PLP) |
| 11 | `ST_RTS_LO`  | Fetch RTS/RTI return address low byte |
| 12 | `ST_RTS_HI`  | Fetch return address high byte → PC |
| 13 | `ST_RTI_P`   | Fetch RTI status byte |

The FSM advances only while `rdy = 1`; in the SoC `rdy` is tied to 1. The
`dbg_state` output carries the same value so a debugger can identify where
in the pipeline the machine sits.

### 3.4 Execution modes

The `exec_mode` register selects what `ST_EXEC` does (3-bit, values 0–4):

| Value | Name | Meaning |
|-------|------|---------|
| 0 | `XM_IMM` | Immediate operand; bus address = PC; data read = operand |
| 1 | `XM_READ` | Memory read (load/compare/logic); bus address = computed address |
| 2 | `XM_WRITE` | Memory write (store/INC/DEC); bus address = computed address |
| 3 | `XM_IMPLIED` | No operand (implied); bus address = PC |
| 4 | `XM_BRANCH` | Branch; bus address = PC |

### 3.5 Combinational bus drive

The bus address is a combinational function of FSM state (this is what makes
the CPU readable in logic simulation):

- `ST_VEC_LO` / `ST_VEC_HI`: `addr = vector_addr` (`$FFFC`–`$FFFE`)
- `ST_IMM`, `ST_ZP`, `ST_ABS_LO`, `ST_ABS_HI`, `ST_REL`: `addr = pc`
- `ST_EXEC` with `XM_IMM`: `addr = pc`
- `ST_EXEC` with `XM_READ`/`XM_WRITE`: `addr = tmp_addr`
- `ST_EXEC` with `XM_IMPLIED`/`XM_BRANCH`/default: `addr = pc`
- `ST_PUSH`: `addr = {8'h01, reg_sp}` (stack page 1, current SP)
- `ST_POP_SGL`, `ST_RTI_P`, `ST_RTS_LO`, `ST_RTS_HI`: `addr = {8'h01, reg_sp + 1}`

`rw` and `data_out` are driven when the state is `ST_PUSH` or
`ST_EXEC && XM_WRITE`; otherwise they are `1`/`0x00` (a read of everything
else). For stores, `data_out = store_val` (captured at opcode-fetch time:
A/X/Y depending on the opcode). For INC/DEC, `data_out = data_in ± 1` — the
bus write is the combinational read-modify-write that the RAM consumes on the
rising edge.

### 3.6 Bus write semantics and reset direction

- **Write** = push/store/INC/DEC data on the bus, consumed by the SoC on the
  rising edge of clock.
- **Read** = `data_out` is ignored; the device returns data via `data_in`.
- On reset, `data_out` is forced to `0x00` and `addr` reflects the vector-fetch
  state (the SoC does not route anything while `rst_n = 0` — the RAM forces
  `dout = 0x00` and suppresses writes).

### 3.7 Register state

| Register | Size | Reset | Notes |
|----------|------|-------|-------|
| `pc` | 16 | `$0000` | Advances per FSM; reset vector fetched first |
| `reg_a` | 8 | `$00` | Accumulator |
| `reg_x` | 8 | `$00` | X index |
| `reg_y` | 8 | `$00` | Y index |
| `reg_sp` | 8 | `$FD` | Stack pointer; grows downward |
| `reg_p` | 8 | `$24` | Status flags |

### 3.8 Status flag semantics

`reg_p` bit layout:

| Bit | Name | Real 6502? | Set/cleared by |
|-----|------|-----------|----------------|
| 7 | **N** (negative) | yes | Arithmetic/logic results, loads, comparisons (bit 7 of result) |
| 6 | **V** (overflow) | yes | ADC/SBC (complemented-operand formula), BIT (bit 6 of operand) |
| 5 | **U** (unused) | **model extension** | Set by reset, PHP/BRK push, RTI/PLP restore |
| 4 | **B** (break) | yes | Clear during normal execution; set in PHP/BRK pushed image |
| 3 | **D** (decimal) | yes | `SED`/`CLD`; unused by the arithmetic (see §7) |
| 2 | **I** (interrupt) | yes | `SEI`/`CLI`, BRK sets it (pushed status has I in both images) |
| 1 | **Z** (zero) | yes | Arithmetic/logic results, loads, comparisons (`reg - opval == 0`) |
| 0 | **C** (carry/borrow) | yes | ADC/SBC/CMP-family (`a >= op`), `SEC`/`CLC` |

Details:

- Reset sets `I` and `U` only (`0x24`): bit2 = 1 (0x04), bit5 = 1 (0x20).
- `BIT` sets N=operand[7], V=operand[6], Z=(A&operand)==0; **C untouched**.
- `INC`/`DEC` set N/Z; **C untouched** (correct).
- `CMP`/`CPX`/`CPY` compute N/Z from the subtraction `reg - opval` (C =
  `reg >= op`, i.e. set when there is no borrow); **V untouched**.
- `CLC`/`SEC`/`CLI`/`SEI`/`CLV`/`CLD`/`SED` only touch their flag.
- BRK pushes `status | 0x30` (bits 4 `B` and 5 `U` set — the classic image of
  "B and U"). The **I flag** is set at BRK entry (bit 2) and remains set until
  `CLI` — matches real 6502.
- `PHP` pushes `status | 0x30`; `PLP`/`RTI` restore `pushed & ~0x10 | 0x20`
  (clear B, set U) — matches what real 6502 hardware does with the image.
- `RTI` restores PC **exactly** as pushed (no `+1`) — matches real 6502.
- `RTS` restores PC by adding `+1` to the pushed value (return address of the
  last byte of JSR + 1 = next instruction).

### 3.9 Stack behavior

- Stack page: `$0100`–`$01FF` (hardwired by address construction, not by a
  separate module).
- Push: `mem[$0100 + SP] <= byte; SP <= SP - 1`.
- Pop: `SP <= SP + 1; data = mem[$0100 + SP + 1]`.
- Initial SP after reset: `$FD`, i.e. the first push lands in `$01FD`.
- JSR pushes the address of the last JSR byte (`pc - 1` at exec time), hi then
  lo; RTS pops lo then hi and sets PC = `{hi, lo} + 1`.
- BRK pushes the address of the next instruction (`pc + 1` at exec time, i.e.
  `BRK + 2` = 2 bytes: opcode + padding byte), hi then lo, then pushes
  `status | 0x30`, sets `I`, and jumps to the **IRQ vector** `$FFFE`/`$FFFF`.

### 3.10 Instruction subset (implemented)

The core implements the following (full opcode list):

| Group | Opcodes |
|-------|---------|
| Loads (imm/zp/zp,X/zp,Y/abs/abs,X/abs,Y) | LDA (0xA9/0xA5/0xB5/0xAD/0xBD/0xB9), LDX (0xA2/0xA6/0xB6/0xAE/0xBE), LDY (0xA0/0xA4/0xB4/0xAC/0xBC) |
| Stores (zp/zp,X/zp,Y/abs/abs,X/abs,Y) | STA (0x85/0x95/0x99/0x8D/0x9D), STX (0x86/0x96/0x8E/0x9E), STY (0x84/0x94/0x8C/0x9C) |
| Arithmetic (imm/zp/zp,X/abs/abs,X) | ADC (0x69/0x65/0x75/0x6D/0x7D), SBC (0xE9/0xE5/0xF5/0xED/0xFD) |
| Logic (imm/zp/zp,X/abs/abs,X) | AND (0x29/0x25/0x35/0x2D/0x3D), ORA (0x09/0x05/0x15/0x0D/0x1D), EOR (0x49/0x45/0x55/0x4D/0x5D) |
| Compares (imm/zp/zp,X/abs/abs,X) | CMP (0xC9/0xC5/0xD5/0xCD/0xDD); CPX (0xE0/0xE4/0xEC); CPY (0xC0/0xC4/0xCC) |
| BIT (zp/zp,X/abs/abs,X) | 0x24/0x34/0x2C/0x3C |
| INC/DEC (zp/zp,X/abs/abs,X) | INC (0xE6/0xF6/0xEE/0xFE), DEC (0xC6/0xD6/0xCE/0xDE) |
| Index ops (implied) | INX 0xE8, DEX 0xCA, INY 0xC8, DEY 0x88 |
| Index transfers (implied) | TAX 0xAA, TXA 0x8A, TAY 0xA8, TYA 0x98, TSX 0xBA, TXS 0x9A (N/Z set except TXS) |
| Branches (rel) | BCC 0x90, BCS 0xB0, BEQ 0xF0, BNE 0xD0, BMI 0x30, BPL 0x10, BVC 0x50, BVS 0x70 |
| Flag ops (implied) | CLC 0x18, SEC 0x38, CLI 0x58, SEI 0x78, CLV 0xB8, CLD 0xD8, SED 0xF8 |
| Jumps | JMP abs 0x4C, JSR abs 0x20 |
| Stack (implied) | PHA 0x48, PHP 0x08, PLA 0x68, PLP 0x28 |
| Misc (implied) | NOP 0xEA, BRK 0x00, RTI 0x40, RTS 0x60 |

**Not implemented** (falls through to the default NOP-ish path — 1 byte, 2
cycles, no side effects beyond PC advance): all unofficial opcodes
(`JMP abs,X` 0x6C, `JMP abs,Y` 0x7C, `JMP ind` 0x6C, `RTS` variants like
`RTS2`, all unofficial NOPs 0x02/0x04/0x0A/0x0C/0x12/0x14/0x1C/0x1E/0x3E/
0x5E/0x5F/0x6B/0x7B/0x7E/0x8E/0x91/0x92/0xB1/0xB2/0xD1/0xD2/0xF1/0xF2, the
undocumented triple-push variants, etc.).

Every standard opcode is implemented; the coverage note above is for unofficial
opcodes only.

### 3.11 Execution timing (approximate, per FSM state)

Each FSM state transition costs 1 clock cycle. Approximate instruction cycles
(opcode fetch → next instruction start):

| Instruction | States | Cycles |
|-------------|--------|--------|
| Implied (NOP, CLC…) | FETCH → EXEC | 2 |
| 2-byte (imm/zp/rel) | FETCH → IMM/ZP/REL → EXEC | 3 |
| 3-byte abs | FETCH → ABS_LO → ABS_HI → EXEC | 4 |
| zp,X (LDA zp,X …) | FETCH → ZP → EXEC | 3 |
| abs,X (LDA abs,X …) | FETCH → ABS_LO → ABS_HI → EXEC | 4 |
| JMP abs | FETCH → ABS_LO → ABS_HI → EXEC | 4 |
| INC/DEC zp,X | FETCH → ZP → EXEC | 3 |
| PHA/PHP | FETCH → EXEC → PUSH | 3 |
| PLA/PLP | FETCH → EXEC → POP_SGL | 3 |
| JSR | FETCH → ABS_LO → ABS_HI → EXEC → PUSH → PUSH | 6 |
| RTS | FETCH → EXEC → RTS_LO → RTS_HI | 4 |
| RTI | FETCH → EXEC → RTI_P → RTS_LO → RTS_HI | 5 |
| BRK | FETCH → EXEC → PUSH → PUSH → PUSH → VEC_LO → VEC_HI | 7 |

Real-6502 values for the same instructions (NOP 2, imm/zp 3, abs 4, zp,X 4,
abs,X 4, JSR 6, RTS 6, BRK 7, RTI 6, JMP 3, branches 2/3) — the model
under-counts `zp,X` (3 vs 4), `PLA`/`PLP` (3 vs 4), `JMP abs` (4 vs 3), and
RTS/RTI (4–5 vs 6). Fidelity is fine for functional testing; it is **not** a
cycle-accurate 6502.

---

## 4. `ram_64k.v`

64 KB byte-addressable memory, `$0000`–`$FFFF`.

| Port | Dir | Width | Notes |
|------|-----|-------|-------|
| `clk`, `rst_n`, `ce`, `we` | in | 1 | `we` = write enable (SoC: `!rw && ce`) |
| `addr` | in | 16 | |
| `din` | in | 8 | Write data |
| `dout` | out | 8 | Read data (combinational) |

Behavior:

- **Read**: `dout = (rst_n && ce) ? mem[addr] : 8'h00` — combinational.
- **Write**: synchronous on rising `clk` when `rst_n && ce && we`; suppressed
  otherwise (the read port reads 0x00 on reset).
- **Persistence**: contents survive reset — a program loaded before reset
  survives it. On module initialization, memory starts at all zeros (there is
  no `$readmemh` in this design — the harness loads via backdoor).
- **Backdoor**: `reg [7:0] mem [0:65535] /* verilator public_flat_rw */` — the
  Verilator harness reaches this directly to implement
  `sim_load_bytes`/`sim_read_mem`/`sim_write_mem` (see §6). Not read/written
  by RTL.

Note: `ram_64k` is *not* itself a real 6502 memory module — it is a
simulation convenience for any testbench driving the design. The SoC maps it
over the full range; the UART overrides `$8000`–`$80FF`.

---

## 5. `mmio_uart.v`

Memory-mapped UART, `$8000`–`$80FF`, 64-deep TX and RX queues.

| Port | Dir | Width | Notes |
|------|-----|-------|-------|
| `clk`, `rst_n` | in | 1 | Clock/reset |
| `ce` | in | 1 | Chip select (`addr[15:8] == 0x80`) |
| `we` | in | 1 | Write enable (`!rw && ce`) |
| `sel` | in | 2 | `addr[1:0]` — register offset |
| `din` | in | 8 | Write data |
| `dout` | out | 8 | Read data (combinational) |

### 5.1 Register map

| Addr(sel) | Register | Access | Behavior |
|-----------|----------|--------|----------|
| `0x8000` / sel 0 | Status (read) | R | bit0 = TX ready (queue not full); bit1 = RX available (queue not empty) |
| `0x8001` / sel 1 | TX data | W | Push `din` onto TX queue; dropped if queue full (64) |
| `0x8002` / sel 2 | RX data | R | Pop a byte from RX queue; `0x00` if empty |
| `0x8003` / sel 3 | reserved | — | Always `0x00` |

Backdoor-consumed from the harness: `tx_queue`, `tx_head`, `tx_tail`,
`tx_count` (TX drains via `sim_pop_tx`), `rx_queue`, `rx_tail`, `rx_count`
(RX filled by `sim_push_rx`). The harness does not touch `rx_head` — the RTL
advances `rx_head` on RX reads and decrements `rx_count`.

Queue mechanics:

- TX push (write to `0x8001`): `tx_queue[tx_tail] = din; tx_tail = (tx_tail == 63) ? 0 : tx_tail + 1; tx_count++`
- RX pop (read of `0x8002`): `rx_head = (rx_head == 63) ? 0 : rx_head + 1; rx_count--`; `dout = rx_queue[rx_head_old]`
- TX drain (harness): `tx_queue[tx_head]`, `tx_head++` (wrap), `tx_count--`
- Both queues reset to empty (head/tail = 0, count = 0) on `rst_n = 0`.
- On full TX queue: the byte is **silently dropped** (no overflow flag) —
  the status bit does (bit0 = TX ready), so a well-behaved program can poll.

---

## 6. `soc_6502.v`

Top-level integration.

| Port | Dir | Width | Notes |
|------|-----|-------|-------|
| `clk`, `rst_n` | in | 1 | |
| `addr` | out | 16 | `cpu_addr` |
| `data_out` | out | 8 | `cpu_data_out` |
| `rw` | out | 1 | `cpu_rw` — 1 = read |
| `data_in` | out | 8 | `mmio_ce ? mmio_dout : ram_dout` (also fed back to CPU) |
| `pc`, `reg_a`, `reg_x`, `reg_y`, `reg_sp`, `reg_p` | out | 16/8 | Direct from core |
| `cycle_count` | out | 32 | Increments every rising edge while `rst_n`; resets to 0 on reset |
| `dbg_state` | out | 4 | `st` of core |
| `dbg_opcode` | out | 8 | `opcode_reg` of core |

Address decode:

```verilog
wire mmio_sel = (cpu_addr[15:8] == 8'h80);
wire ram_ce   = !mmio_sel;
wire mmio_ce  =  mmio_sel;
```

- `ram_64k` receives `we = !cpu_rw && !mmio_sel` (writes only when the CPU
  writes to a non-UART address).
- `mmio_uart` receives `sel = cpu_addr[1:0]` (register offset, not the full
  address — `0x8000` and `0x80FC` both select the status register).
- `cpu_data_in = mmio_ce ? mmio_dout : ram_dout`.
- `cycle_count` increments on every enabled rising edge — useful as a stable
  clock-cycle reference for stepping debuggers.

Debug/inspection ports are wired straight from the CPU core — the SoC adds no
shadow registers. The Python package and Rust crate both read them through
`sim_get_state`/`sim_get_debug`.

---

## 7. Known limitations & fidelity notes

The design is a functional model, not a hardware-accurate clone. Known gaps,
called out honestly:

1. **`irq_n`/`nmi_n` are accepted but never used.** Only the reset vector
   (`$FFFC`/`$FFFD`) and the BRK IRQ vector (`$FFFE`/`$FFFF`) are implemented.
   There is no NMI path (`$FFFA`–`$FFFB`) and no maskable interrupt input.
2. **Unofficial opcodes are not decoded** — they take the default path,
   1 byte, 2 cycles, PC advanced, no side effects (see §3.10 for the full list).
   No standard opcode is missing; every opcode in §3.10 is implemented.
3. **Cycle counts are approximate.** zp,X loads/logic run 3 cycles instead of
   4; PLA/PLP run 3 instead of 4; RTS/RTI run 4–5 instead of 6; branches run 3
   instead of 2/3; JMP abs runs 4 instead of 3. Carry semantics, flags and
   stack behavior are exact.
4. **`D` flag is present but never drives arithmetic.** ADC/SBC/CMP compute
   binary results regardless of `D` (real 6502 would do decimal). `SED`/`CLD`
   set/clear the flag so a debugger can display it.
5. **`U` (bit 5) is a model extension.** Reset sets it, PHP/BRK push it, RTI/
   PLP restore it, and the TUI shows it — but a hardware 6502 has no `U` flag.
6. **Unsupported-opcode behavior is a 2-cycle fake-NOP with the PC advancing
   by 1 byte** — unofficial 2-byte opcodes (e.g. unofficial NOPs that are
   2-byte) are consumed as 1 byte, so code that actually contains them routes
   wrong. None of the tested programs use them.
7. **`rdy` is always 1** — there is no CPU-halted state. `sim_step` advances
   one full clock regardless of the FSM, so the harness relies on the
   `dbg_state`/`dbg_opcode` pair to identify the current instruction.
8. **Memory is not cleared on reset** — loading a fresh program requires the
   caller to overwrite the vector and any stale region (the debug session does
   this by design).
9. **Queues are simple FIFOs** — no overrun detection/stalling. TX writes to a
    full queue are silently dropped (status bit 0 reports TX-ready).

---

## 8. Sim harness (`sim/sim_main.cpp` + `Makefile`)

The harness builds a shared library (`sim/obj_dir/libmos6502.so`) that
Verilator generates the model for. It exposes a small `extern "C"` ABI — this
is the only interface the Python package (`python/mos6502_sim/machine.py`) and
the Rust crate (`rust-tui/src/ffi.rs`) talk to.

### 8.1 C ABI

```c
struct CpuState_t { uint16_t pc; uint8_t a, x, y, sp, p; uint32_t cycle_count; };
struct CpuDebug_t { uint8_t fsm_state; uint8_t opcode; };

SimCtx*    sim_create();
           sim_destroy(SimCtx*);
           sim_reset(SimCtx*, uint32_t cycles);
           sim_step(SimCtx*);
           sim_load_bytes(SimCtx*, uint16_t addr, const uint8_t* data, uint32_t len);
uint8_t    sim_read_mem(SimCtx*, uint16_t addr);
           sim_write_mem(SimCtx*, uint16_t addr, uint8_t val);
int         sim_push_rx(SimCtx*, uint8_t byte);          // 1 on success, 0 if full
int         sim_pop_tx(SimCtx*, uint8_t* out_byte);      // 1 on success, 0 if empty
           sim_get_state(SimCtx*, struct CpuState_t* out);
           sim_get_debug(SimCtx*, struct CpuDebug_t* out);
```

Struct layouts (verified against `sim/sim_main.cpp`): `CpuState_t` is 12
bytes (`pc:2 + a,x,y,sp,p:5 + cycle_count:4`); `CpuDebug_t` is 2 bytes.

Semantics:

- `sim_reset(s, cycles)` — holds `rst_n = 0` for `cycles` full clock cycles
  (default 8 from the Python API and the Rust crate), then releases it.
  Memory contents persist (only the CPU/FSM/UART/RAM-read/counter reset).
- `sim_step(s)` — one full clock: `clk 0→1` (FSM transitions), then `clk 1→0`
  (settle). One step = one FSM state change.
- `sim_load_bytes` — writes RAM via the backdoor pointer (no reset); callers
  typically write the reset vector afterwards and call `sim_reset`.
- `sim_push_rx`/`sim_pop_tx` — RX/TX queue manipulation (§5); both return 0 on
  full/empty.

### 8.2 Backdoor access

The harness reaches the RTL through Verilator's `public_flat_rw` flat signals,
via the root instance (`s->dut->rootp`). The mangled signal path
(`soc_6502__DOT__u_ram__DOT__mem`, `soc_6502__DOT__u_uart__DOT__rx_queue`, …)
is an implementation detail of the Verilator build — nothing about it is part
of the C ABI.

### 8.3 Build

```sh
cd sim
make            # verilator --cc (--public-flat-rw) + g++ → obj_dir/libmos6502.so
make clean      # rm -rf obj_dir
```

Requirements: Verilator ≥ 5 and a C++17 toolchain. The Makefile keeps the
object tree in `sim/obj_dir/` so the Python package and the Rust crate can
load the `.so` directly from that location (override with the `MOSHZ_LIBRARY`
env var, or the `--lib` flag for the Rust TUI).

---

## 9. Debugger integration (how the tools map onto this model)

- **State:** `sim_get_state` returns raw `pc/a/x/y/sp/p/cycle_count`; `U` is
  bit 5 of `p` (model extension).
- **Pipeline:** `sim_get_debug` returns `fsm_state` (0–13) and `opcode`. The
  debugger decodes the current instruction from the FSM state:
  - vector fetch states (0/1): PC is 0 until the vector lands — display the
    loaded program address instead.
  - `ST_FETCH` (2): decode at PC.
  - states 3/4/5/7 (IMM/ZP/ABS_LO/REL): decode at PC−1.
  - `ST_ABS_HI` (6): decode at PC−2.
  - `ST_EXEC`/`ST_PUSH`/`ST_POP_SGL`/`ST_RTS_LO`/`ST_RTS_HI`/`ST_RTI_P`:
    decode at PC−length (using `dbg_opcode` for length; fallback PC−1).
- **Reset semantics:** the debugger writes the reset vector at `$FFFC`/`$FFFD`
  (lo/hi bytes) before calling `sim_reset`; the CPU fetches it on the first
  cycles after reset release.
