# 6502 Mini Computer — Verilator + Textual TUI

A minimal MOS 6502 mini computer in IEEE 1364-2005 Verilog, simulated with
Verilator and driven by a Python control/inspection API and a Textual TUI
debugger.

## Screenshots

Both TUI debuggers running the built-in "HELLO, 6502!" demo mid-execution —
registers/flags, disassembly listing, hex memory with ASCII column, and the
UART console:

**Rust TUI** (`rust-tui/`):

![Rust TUI debugger](docs/screenshots/rust-tui-demo.png)

**Textual TUI** (`tui/`):

![Textual TUI debugger](docs/screenshots/textual-tui.png)

Screenshots are generated headlessly: the Rust frame via
`cargo run --example preview -- demo frame.txt 110 34 23` +
`scripts/make_preview.py` (Pillow); the Textual frame via
`scripts/make_textual_preview.py` (Textual SVG export + cairosvg).

## Features

- **CPU core** (`rtl/cpu_6502_core.v`) — an explicit FSM
  (`VEC_LO/HI → FETCH → IMM/ZP/ABS_LO/ABS_HI/REL → EXEC → PUSH/POP/RTS/RTI_P → FETCH`)
  implementing the standard 6502 instruction subset:
  - loads/stores: LDA, LDX, LDY, STA, STX, STY (`imm/zp/abs/zp,X/abs,X/zp,Y/abs,Y`)
  - arithmetic: ADC, SBC, INC, DEC, INX, INY, DEX, DEY
  - logic: AND, ORA, EOR (`imm/zp/abs/zp,X/abs,X`)
  - compares: CMP, CPX, CPY, BIT (all standard modes, carry untouched by BIT)
  - branches: BCC, BCS, BEQ, BNE, BMI, BPL, BVC, BVS
  - index transfers: TAX, TXA, TAY, TYA, TSX, TXS
  - jumps/subroutines: JMP, JSR, RTS, RTI
  - flag ops: CLC, SEC, CLI, SEI, CLV, CLD, SED
  - NOP, BRK, stack (PHA, PLA, PHP, PLP)

  Every standard 6502 opcode is implemented — the only gaps are unofficial
  opcodes, which fall through to a fake-NOP path. See `docs/verilog.md` for
  the exact opcode list and the fidelity notes (cycle counts are approximate;
  `D` is present but unused by arithmetic).
- **SoC** (`rtl/soc_6502.v`) — CPU + 64 KB RAM (`rtl/ram_64k.v`) + memory-mapped UART
  (`rtl/mmio_uart.v`, `0x8000`–`0x80FF`: status/TX/RX queues)
- **Python API** (`python/mos6502_sim/machine.py`) — ctypes wrapper:
  `reset`, `step`, `run_cycles`, `run_until_pc`, `load_hex`/`load_bin`,
  `read_mem`/`write_mem`, `get_state`/`get_regs`, `get_debug`,
  `read_uart`/`write_uart`, context-manager support
- **TUI debugger** (`tui/`) — Textual app: registers/flags, decoded current
  instruction, scrollable hex memory window, UART TX/RX console,
  step-cycle/step-instruction controls, headless-testable (`tui/session.py`)
- **Tests** — 162 `pytest` tests (smoke, instructions, branches, control flow,
  stack/flags, disassembler, session, TUI, machine API)
- **Rust TUI** (`rust-tui/`) — ratatui-based modern TUI (registers/flags,
  decoded current instruction + listing, styled hex memory window with
  PC/cursor/program highlights, UART console, edit/load/RX modals, follow-PC,
  step-cycle/step-instruction/run, headless CLI mode) + `docs/verilog.md`
  documentation of the RTL design; 16 unit + 22 integration tests

Flags: N=bit7, V=bit6, B=bit4, D=bit3, I=bit2, Z=bit1, C=bit0; the model also
uses bit5 for U (set by interrupt-entry/RTI paths). Stack page is `$0100`–`$01FF`,
grows downward. BRK acts as a 2-byte instruction (padding byte): pushes
`PC+2`, jumps to the reset/BRK vector at `$FFFE`/`$FFFF`, sets the I flag,
and clears the B flag on RTI/PLP.

## Layout

```
rtl/cpu_6502_core.v   MOS 6502 CPU core (FSM, standard instruction subset)
rtl/ram_64k.v         64 KB RAM (synchronous write, combinational read)
rtl/mmio_uart.v       UART: status/TX/RX, 0x8000-0x80FF
rtl/soc_6502.v        Top-level integration (address decode + buses)
sim/sim_main.cpp      Verilator extern "C" harness (libmos6502.so)
sim/Makefile          Verilator build
python/mos6502_sim/   Python package (ctypes wrapper + dataclasses)
tui/                  Textual TUI debugger (Python)
tests/                pytest suite (smoke, instructions, disasm, session, TUI)
rust-tui/             Rust TUI debugger (ratatui) + integration tests
docs/verilog.md       RTL internals & behavior documentation
docs/simulator-diagram.txt   ASCII diagram: how the Verilog model connects
                        to the simulator (RTL -> Verilator -> C ABI ->
                        Python/Rust consumers)
6502.md               Project plan/spec (Phases 1-4)
```

## Build

Requires Verilator (>=5) and a C++17 toolchain.

```sh
cd sim
make            # generates sim/obj_dir/libmos6502.so
```

The Python package loads `sim/obj_dir/libmos6502.so` automatically
(override with the `MOSHZ_LIBRARY` env var).

## Test

```sh
.venv/bin/python -m pytest -q
```

Lint the RTL:

```sh
verilator --lint-only -Wall --top-module soc_6502 rtl/*.v
```

## Python API

```python
from mos6502_sim import Mos6502Machine

with Mos6502Machine() as m:          # loads sim/obj_dir/libmos6502.so
    m.load_hex(0x0200, "A9 42 8D 00 03")   # LDA #$42 ; STA $0300
    m.write_mem(0xFFFC, 0x00)             # reset vector -> $0200
    m.write_mem(0xFFFD, 0x02)
    m.reset()
    m.run_cycles(30)
    st = m.get_state()                    # pc, a, x, y, sp, p, cycle_count
    assert m.read_mem(0x0300) == 0x42
```

## TUI debugger (Python)

Requires the Textual package (installed in `.venv`).

```sh
.venv/bin/python -m tui [--bin PATH] [--addr 0x0200]
```

Loads a raw binary, resets, and gives live registers/flags, the current
instruction being executed (decoded from the opcode table), a hex memory
window, and the UART TX/RX console. Press `i` for step-instruction,
`q`/Ctrl-C to quit.

## TUI debugger (Rust)

A from-scratch Rust port using [ratatui](https://ratatui.rs) +
[crossterm](https://crates.io/crates/crossterm) — same simulator, modern UI.
Headless-testable, with the whole debug loop (`DebugSession` in
`rust-tui/src/session.rs`) mirroring `tui/session.py` 1:1.

```sh
cd rust-tui
cargo build --release
./target/release/mos6502-tui [--bin PATH] [--addr 0x0200] [--lib PATH]
```

Pass `--bin demo` to run the built-in demo program instead of a file: a loop
that prints `HELLO, 6502!` through the UART one byte at a time (a built-in,
self-contained binary embedded in the crate — no file needed). Keys:
`space` step cycle · `i` step instruction · `f5` run/pause · `Esc` pause ·
`r` reset · `l` load · `e` edit bytes · `t` RX type · `f` follow-PC toggle ·
`j`/`k` scroll memory · `h`/`Left`-`Right` cursor · `q`/Ctrl-C quit.

Memory window: `f` follows the PC; `j`/`k` scroll it (unpins follow). Press
`m` to open the memory-dump dialog — type an address (`$0300`, `0300`, …)
and Enter: the memory window lists bytes starting at that address, unpinned
from the PC, with the window's start address shown in its title
(`MEMORY (from $0300, j/k scrolls)`). `j`/`k` then scroll the dump, `r`
resets (back to the program), and `f` re-pins to the PC.

Headless mode (no terminal, for scripts and CI):

```sh
./target/release/mos6502-tui --headless --cycles 200 [--bin PATH | demo] [--addr 0x0200]
```

prints state, flags and drained TX bytes and exits; omitting `--bin` (or
passing `--bin demo`) selects the built-in demo. For the demo the 12
bytes `HELLO, 6502!` print exactly once and the machine then spins in a
self-loop, so any `--cycles` large enough to finish the message shows the
full text under `TX:`. Integration tests
(`rust-tui/tests/integration.rs`) drive the real simulator; when the library
is absent they skip themselves. Dependencies: `ratatui` 0.29, `crossterm`
0.28, `clap` 4, `libloading` 0.8 (no build-time RPATH — the `.so` is resolved
at runtime via `--lib` / `MOSHZ_LIBRARY` / the default `sim/obj_dir/` path).

### Screenshots

Render a headless frame of the TUI (no terminal, no raw-mode) and convert
it to PNG with [Pillow](https://python-pillow.org):

```sh
cd rust-tui
cargo run --example preview -- demo /tmp/frame.txt 110 34 23
python3 ../scripts/make_preview.py /tmp/frame.txt /tmp/preview.png
```

The `demo` argument runs the same built-in demo program as
`--bin demo` (a loop that prints `HELLO, 6502!` through the UART, one byte at
a time); pass a binary path instead to preview a real program. `W`, `H` and
`steps` (instructions to run before the frame is captured) are optional
arguments.

## Documentation

`docs/simulator-diagram.txt` is a one-page ASCII diagram of how the Verilog
model connects to the simulator end-to-end (RTL -> Verilator C++ model ->
`sim_main.cpp` C ABI -> `libmos6502.so` -> Python ctypes / Rust libloading
wrappers -> Textual/ratatui consumers).

`docs/verilog.md` documents the RTL in depth: the FSM states, execution modes,
flag/stack semantics, BRK/IRQ semantics, the implemented instruction subset,
approximate cycle counts, the UART register map, the C ABI of the sim harness,
and the known fidelity gaps (no IRQ/NMI, branch timing,
non-implemented opcodes, …). Read it before touching `rtl/` or extending the
decoders.
# 6502-verilog
