"""Pure debug-session logic over a Mos6502Machine (no UI).

The TUI app is a thin renderer over this class, so the whole debug loop
(loading, resetting, stepping, TX draining, instruction decoding) is
testable without a terminal.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import List, Optional

from .disasm import (
    Instruction,
    decode_at,
    instruction_listing,
    opcode_length,
)

# Default load address for binaries (0x8000-0x80FF is MMIO; anything in
# that range would be executed through the UART decoder instead of RAM).
DEFAULT_LOAD_ADDR = 0x0200

REG_TX_HISTORY_LIMIT = 1024  # keep the last N bytes of debug output
MAX_INSTRUCTION_CYCLES = 100  # safety bound for instruction stepping


def parse_hex_addr(text: str) -> int:
    """Parse a 16-bit address from user text (e.g. '$0200', '0x0200', '0200')."""
    text = text.strip()
    if not text:
        raise ValueError("empty address")
    lower = text.lower()
    if lower.startswith("$"):
        text = text[1:].strip()
    elif lower.startswith("0x"):
        text = text[2:].strip()
    if not text:
        raise ValueError("empty address")
    value = int(text, 16)  # raises ValueError on non-hex
    if value < 0 or value > 0xFFFF:
        raise ValueError(f"address out of range: ${value:04X}")
    return value


def parse_hex_bytes(text: str) -> List[int]:
    """Parse hex bytes from user text (e.g. 'A9 48', 'A9,48', 'A948', 'A9:48').

    Any separators are ignored, so a plain hex string works too. The
    remainder must be an even number of hex digits. Raises ValueError
    with a human-readable message otherwise.
    """
    stripped = text.strip()
    if not stripped:
        raise ValueError("no bytes given")
    stripped = re.sub(r"(0x|\$)", "", stripped, flags=re.IGNORECASE)
    hex_only = "".join(c for c in stripped if c in "0123456789abcdefABCDEF")
    if not hex_only:
        raise ValueError(f"no hex bytes in: {text!r}")
    if len(hex_only) % 2:
        raise ValueError(f"odd number of hex digits in: {text!r}")
    return [int(hex_only[i:i + 2], 16) for i in range(0, len(hex_only), 2)]


class DebugSession:
    def __init__(self, machine):
        self.machine = machine
        self.follow = True            # keep the memory view centered on PC
        self.running = False          # continuous run mode
        self.speed = 120              # cycles per second
        self.cursor = DEFAULT_LOAD_ADDR
        self.log: List[str] = []
        self.file: Optional[Path] = None
        self.load_addr = DEFAULT_LOAD_ADDR
        self.loaded_len = 0
        self.tx_history = b""
        self.tx_total = 0
        self.region_warning: Optional[str] = None

    # ---------------------------------------------------------- accessors

    def get_byte(self, addr: int) -> int:
        return self.machine.read_mem(addr & 0xFFFF)

    def bytes_of(self, addr: int, count: int) -> bytes:
        return bytes(self.machine.read_mem((addr + i) & 0xFFFF) for i in range(count))

    @property
    def state(self):
        return self.machine.get_state()

    @property
    def debug(self):
        return self.machine.get_debug()

    @property
    def effective_pc(self) -> int:
        """PC to display: the vector target while the machine is in the vector fetch.

        The RTL starts in VEC_LO with pc still 0 until the reset vector is
        fetched, so showing the raw pc before start would mislead the user.
        """
        dbg = self.machine.get_debug()
        if dbg.fsm_state in (0, 1):
            if self.loaded_len:
                return self.load_addr
        return self.state.pc

    def in_program_region(self, addr: int) -> bool:
        if self.loaded_len <= 0:
            return False
        return self.load_addr <= addr < (self.load_addr + self.loaded_len)

    # ---------------------------------------------------------- program IO

    def load_program(self, path: str | Path, addr: int = DEFAULT_LOAD_ADDR) -> None:
        """Load a raw binary file at ``addr`` and point the reset vector at it."""
        p = Path(path)
        if not p.exists():
            raise FileNotFoundError(f"program not found: {p}")
        data = p.read_bytes()
        if not data:
            raise ValueError(f"program file is empty: {p}")
        if 0x8000 <= addr < 0x8100:
            raise ValueError(
                f"load address ${addr:04X} collides with the UART MMIO range "
                "(0x8000-0x80FF); choose another address"
            )
        if addr + len(data) > 0x10000:
            raise ValueError(
                f"program would overflow 64 KB RAM at ${addr:04X}"
            )
        self.machine.load_bytes(addr, data)
        self.machine.write_mem(0xFFFC, addr & 0xFF)
        self.machine.write_mem(0xFFFD, (addr >> 8) & 0xFF)
        self.file = p
        self.load_addr = addr
        self.loaded_len = len(data)
        self.cursor = addr
        self.tx_history = b""
        self.tx_total = 0
        self.region_warning = None
        self.reset()
        self.log_event(f"loaded {p.name} ({len(data)} B) at ${addr:04X}")

    def reset(self) -> None:
        self.machine.reset()
        self.running = False
        self.cursor = self.load_addr
        self.log_event("reset")

    # ---------------------------------------------------------- stepping

    def step_cycles(self, n: int = 1) -> None:
        self.machine.run_cycles(n)

    def step_instruction(self, max_cycles: int = MAX_INSTRUCTION_CYCLES) -> bool:
        """Run until the next instruction boundary (FSM back in FETCH).

        Returns True when the boundary was reached, False on the safety bound.
        """
        for _ in range(max_cycles):
            self.machine.step()
            dbg = self.machine.get_debug()
            if dbg.fsm_state == 2:  # FETCH
                return True
        return False

    def step_cycle(self) -> None:
        self.machine.step()

    # ---------------------------------------------------------- decoding

    def current_instruction(self) -> Optional[Instruction]:
        """Decode the instruction the machine is executing right now."""
        st = self.machine.get_state()
        dbg = self.machine.get_debug()
        state = dbg.fsm_state
        if state in (0, 1):                   # reset / BRK vector fetch
            return None
        if state == 2:                        # FETCH: pc = next opcode
            return decode_at(self.get_byte, st.pc)
        if state in (3, 4, 5, 7):             # operand being fetched (1-byte operand)
            return decode_at(self.get_byte, st.pc - 1)
        if state == 6:                        # absolute HI operand fetched
            return decode_at(self.get_byte, st.pc - 2)
        # EXEC / PUSH / POP / RTS: pc = start + length (implied or via fetch)
        opcode = dbg.opcode
        length = opcode_length(opcode)
        if length is None:
            return decode_at(self.get_byte, st.pc - 1)
        start = (st.pc - length) & 0xFFFF
        return decode_at(self.get_byte, start)

    def next_instruction(self) -> Optional[Instruction]:
        """Decode the instruction at the next fetch boundary (FETCH state)."""
        st = self.machine.get_state()
        dbg = self.machine.get_debug()
        if dbg.fsm_state != 2:
            return None
        return decode_at(self.get_byte, st.pc)

    def listing_rows(self, count: int = 6) -> List[Instruction]:
        """A small listing starting at the current instruction."""
        inst = self.current_instruction()
        start = inst.addr if inst is not None else self.effective_pc
        return instruction_listing(self.get_byte, start, count)

    # ---------------------------------------------------------- memory IO

    def write_bytes(self, addr: int, data) -> None:
        """Write ``data`` bytes consecutively starting at ``addr``."""
        written = 0
        for i, byte in enumerate(data):
            self.machine.write_mem((addr + i) & 0xFFFF, int(byte) & 0xFF)
            written += 1
        if written:
            self.log_event(f"wrote {written} B @ ${addr:04X}")

    # ---------------------------------------------------------- UART

    def drain_tx(self, max_bytes: int = 512) -> bytes:
        """Drain the TX queue, append to the history, return drained bytes."""
        data = self.machine.read_uart(max_bytes)
        if data:
            self.tx_history = (self.tx_history + data)[-REG_TX_HISTORY_LIMIT:]
            self.tx_total += len(data)
        return data

    def inject_rx(self, data: bytes) -> int:
        return self.machine.write_uart(data)

    # ---------------------------------------------------------- logging

    def log_event(self, message: str) -> None:
        ts = f"cyc {self.machine.get_state().cycle_count:>8}"
        self.log.append(f"[{ts}] {message}")
        if len(self.log) > 200:
            self.log = self.log[-200:]

    # ---------------------------------------------------------- helpers

    def in_loaded_region(self, addr: int) -> bool:
        return self.in_program_region(addr)
