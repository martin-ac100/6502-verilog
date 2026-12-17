"""Mos6502Machine - Pythonic ctypes wrapper around libmos6502.so.

Loads the Verilator-generated simulation engine from ``sim/obj_dir/`` and
exposes a small, test-friendly API:

    with Mos6502Machine() as m:
        m.reset()
        m.load_hex(0x100, "A9 42 8D 00 03")
        m.run_cycles(100)
        state = m.get_state()
        print(f"pc=0x{state.pc:04x} a=0x{state.a:02x}")
"""

from __future__ import annotations

import ctypes
import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Optional, Union

# ---------- library location ----------

def _default_lib_path() -> Path:
    """Locate libmos6502.so (overridable via MOSHZ_LIBRARY env var)."""
    env = os.environ.get("MOSHZ_LIBRARY") or os.environ.get("MOSHZ_LIB_PATH")
    if env:
        return Path(env)
    # The compiled library lives in the sibling sim/obj_dir/ of this package.
    here = Path(__file__).resolve()
    candidate = here.parents[2] / "sim" / "obj_dir" / "libmos6502.so"
    if candidate.exists():
        return candidate
    # Fall back to the repository root (two levels up from the package).
    alt = here.parents[1].parent / "sim" / "obj_dir" / "libmos6502.so"
    return alt


class _CpuStateC(ctypes.Structure):
    _fields_ = [
        ("pc", ctypes.c_uint16),
        ("a", ctypes.c_uint8),
        ("x", ctypes.c_uint8),
        ("y", ctypes.c_uint8),
        ("sp", ctypes.c_uint8),
        ("p", ctypes.c_uint8),
        ("cycle_count", ctypes.c_uint32),
    ]


class _CpuDebugC(ctypes.Structure):
    _fields_ = [
        ("fsm_state", ctypes.c_uint8),
        ("opcode", ctypes.c_uint8),
    ]


# FSM states of the Verilator core (see rtl/cpu_6502_core.v)
DEBUG_FSM_STATES = {
    0: "VEC_LO",
    1: "VEC_HI",
    2: "FETCH",
    3: "IMM",
    4: "ZP",
    5: "ABS_LO",
    6: "ABS_HI",
    7: "REL",
    8: "EXEC",
    9: "PUSH",
    10: "POP_SGL",
    11: "RTS_LO",
    12: "RTS_HI",
    13: "RTI_P",
}


@dataclass(frozen=True)
class DebugInfo:
    """FSM visibility of the Verilator core."""

    fsm_state: int
    opcode: int

    @property
    def state_name(self) -> str:
        return DEBUG_FSM_STATES.get(self.fsm_state, f"?({self.fsm_state})")


@dataclass(frozen=True)
class CpuState:
    """Snapshot of the architectural state (a plain dataclass)."""

    pc: int
    a: int
    x: int
    y: int
    sp: int
    p: int
    cycle_count: int

    # 6502 status flag accessors (non-U bits).
    @property
    def n(self) -> int:  # negative
        return self.p & 0x80

    @property
    def v(self) -> int:  # overflow
        return self.p & 0x40

    @property
    def d(self) -> int:  # decimal (always 0)
        return self.p & 0x08

    @property
    def i(self) -> int:  # interrupt disable
        return self.p & 0x04

    @property
    def z(self) -> int:  # zero
        return self.p & 0x02

    @property
    def c(self) -> int:  # carry
        return self.p & 0x01

    @property
    def b(self) -> int:  # break
        return self.p & 0x10

    def n_flag(self) -> bool:
        return self.n != 0

    def v_flag(self) -> bool:
        return self.v != 0

    def z_flag(self) -> bool:
        return self.z != 0

    def c_flag(self) -> bool:
        return self.c != 0

    def i_flag(self) -> bool:
        return self.i != 0


def _as_bytes(data: Union[str, bytes, bytearray, Iterable[int]]) -> bytes:
    if isinstance(data, str):
        return data.encode("utf-8")
    if isinstance(data, (bytes, bytearray)):
        return bytes(data)
    return bytes(int(b) & 0xFF for b in data)


class Mos6502Machine:
    """High-level wrapper around the Verilator-generated 6502 harness."""

    def __init__(self, lib_path: Optional[Union[str, os.PathLike]] = None):
        self._lib_path = Path(lib_path) if lib_path is not None else _default_lib_path()
        if not self._lib_path.exists():
            raise FileNotFoundError(
                f"libmos6502.so not found at {self._lib_path}. "
                "Build it first with: cd sim && make"
            )
        self._lib = ctypes.CDLL(str(self._lib_path))
        self._lib.sim_create.restype = ctypes.c_void_p
        self._lib.sim_destroy.argtypes = [ctypes.c_void_p]
        self._lib.sim_reset.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
        self._lib.sim_step.argtypes = [ctypes.c_void_p]
        self._lib.sim_load_bytes.argtypes = [
            ctypes.c_void_p, ctypes.c_uint16, ctypes.c_void_p, ctypes.c_uint32
        ]
        self._lib.sim_load_bytes.restype = None
        self._lib.sim_read_mem.argtypes = [ctypes.c_void_p, ctypes.c_uint16]
        self._lib.sim_read_mem.restype = ctypes.c_uint8
        self._lib.sim_write_mem.argtypes = [
            ctypes.c_void_p, ctypes.c_uint16, ctypes.c_uint8
        ]
        self._lib.sim_write_mem.restype = None
        self._lib.sim_push_rx.argtypes = [ctypes.c_void_p, ctypes.c_uint8]
        self._lib.sim_push_rx.restype = ctypes.c_int
        self._lib.sim_pop_tx.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_uint8)]
        self._lib.sim_pop_tx.restype = ctypes.c_int
        self._lib.sim_get_state.argtypes = [ctypes.c_void_p, ctypes.POINTER(_CpuStateC)]
        self._lib.sim_get_state.restype = None
        self._lib.sim_get_debug.argtypes = [ctypes.c_void_p, ctypes.POINTER(_CpuDebugC)]
        self._lib.sim_get_debug.restype = None

        self._handle = self._lib.sim_create()
        if not self._handle:
            raise RuntimeError("sim_create() failed to allocate a simulation context")

    # ---------- context management ----------

    def __enter__(self) -> "Mos6502Machine":
        return self

    def __exit__(self, *exc) -> None:
        self.close()
        return None

    def close(self) -> None:
        if self._handle:
            self._lib.sim_destroy(self._handle)
            self._handle = None

    def __del__(self):  # best effort cleanup
        try:
            self.close()
        except Exception:
            pass

    def _check_open(self) -> None:
        """Raise RuntimeError if the simulation context has been closed."""
        if self._handle is None:
            raise RuntimeError("Machine is closed")

    # ---------- simulation control ----------

    def reset(self, cycles: int = 8) -> None:
        """Hold reset low for ``cycles`` clocks, then release."""
        self._check_open()
        self._lib.sim_reset(self._handle, int(cycles) & 0xFFFFFFFF)

    def step(self) -> None:
        """Advance the machine one full clock cycle."""
        self._check_open()
        self._lib.sim_step(self._handle)

    def run_cycles(self, cycles: int) -> None:
        self._check_open()
        for _ in range(int(cycles)):
            self._lib.sim_step(self._handle)

    def run_until_pc(self, target: int, max_cycles: int = 10000) -> tuple[int, bool]:
        """Step until the PC reaches ``target`` or ``max_cycles`` elapse.

        Returns the number of cycles elapsed and True/False via the
        ``arrived`` flag: this method returns ``(cycles_elapsed, arrived)``.
        """
        self._check_open()
        for i in range(int(max_cycles)):
            self._lib.sim_step(self._handle)
            if self.get_state().pc == target:
                return i + 1, True
        return max_cycles, False

    # ---------- data loading ----------

    @staticmethod
    def _hex_to_bytes(hex_str: str) -> bytes:
        cleaned = re.sub(r"[^0-9a-fA-F]", "", hex_str)
        if len(cleaned) % 2:
            raise ValueError("hex string with odd length")
        return bytes(int(cleaned[i:i + 2], 16) for i in range(0, len(cleaned), 2))

    def load_bytes(self, addr: int, data: Union[str, bytes, bytearray, Iterable[int]]) -> None:
        self._check_open()
        raw = _as_bytes(data)
        # The C ABI takes a raw byte pointer (const uint8_t*): pass a buffer
        # cast to c_void_p so embedded NUL bytes are preserved.
        buf = ctypes.create_string_buffer(raw, max(len(raw), 1))
        self._lib.sim_load_bytes(
            self._handle, int(addr) & 0xFFFF,
            ctypes.cast(buf, ctypes.c_void_p), len(raw)
        )

    def load_hex(self, addr: int, hex_str: str) -> None:
        self.load_bytes(addr, self._hex_to_bytes(hex_str))

    def load_bin(self, addr: int, path: Union[str, os.PathLike]) -> None:
        with open(path, "rb") as fh:
            self.load_bytes(addr, fh.read())

    # ---------- memory access ----------

    def read_mem(self, addr: int) -> int:
        self._check_open()
        return int(self._lib.sim_read_mem(self._handle, int(addr) & 0xFFFF))

    def write_mem(self, addr: int, value: int) -> None:
        self._check_open()
        self._lib.sim_write_mem(self._handle, int(addr) & 0xFFFF, int(value) & 0xFF)

    # ---------- register inspection ----------

    def get_state(self) -> CpuState:
        self._check_open()
        raw = _CpuStateC()
        self._lib.sim_get_state(self._handle, ctypes.byref(raw))
        return CpuState(
            pc=raw.pc, a=raw.a, x=raw.x, y=raw.y, sp=raw.sp, p=raw.p,
            cycle_count=raw.cycle_count,
        )

    # convenience aliases matching the phase-spec wording
    def get_regs(self) -> CpuState:
        return self.get_state()

    # ---- FSM visibility (for cycle-stepping debuggers) ----

    def get_debug(self) -> DebugInfo:
        """Return FSM state + last fetched opcode of the core."""
        self._check_open()
        raw = _CpuDebugC()
        self._lib.sim_get_debug(self._handle, ctypes.byref(raw))
        return DebugInfo(fsm_state=raw.fsm_state, opcode=raw.opcode)

    # ---------- UART ----------

    def read_uart(self, max_bytes: int = 256) -> bytes:
        """Drain up to ``max_bytes`` TX bytes the CPU has written."""
        self._check_open()
        out = bytearray()
        byte = ctypes.c_uint8()
        while len(out) < max_bytes:
            if not self._lib.sim_pop_tx(self._handle, ctypes.byref(byte)):
                break
            out.append(byte.value)
        return bytes(out)

    def write_uart(self, data: Union[str, bytes, bytearray, Iterable[int]]) -> int:
        """Inject bytes into the RX queue for the CPU to read.

        Returns the number of bytes injected (fewer than requested if the
        RX queue was full).
        """
        self._check_open()
        raw = _as_bytes(data)
        ok = 0
        for b in raw:
            if self._lib.sim_push_rx(self._handle, b):
                ok += 1
            else:
                break
        return ok
