"""Small focused tests: INC/DEC (zero-page and absolute) — byte-memory assertions only.

Each test re-creates a fresh machine, following the same fixed-cycle-budget
discipline as tests/test_instructions_new.py. Programs are hand-encoded and
loaded at 0x0200 with the reset vector pointing there.
"""

from mos6502_sim import Mos6502Machine

N, V, U, B, D, I, Z, C = 0x80, 0x40, 0x20, 0x10, 0x08, 0x04, 0x02, 0x01
BASE = U | I  # flags after reset: U=1, I=1


def run(prog, cycles, setup=None):
    m = Mos6502Machine()
    if setup:
        setup(m)
    m.load_hex(0x0200, prog)
    m.write_mem(0xFFFC, 0x00)
    m.write_mem(0xFFFD, 0x02)
    m.reset()
    m.run_cycles(cycles)
    return m


# ---------------------------------------------------------------- INC

def test_inc_zp():
    m = run("E6 30", 8, setup=lambda m: m.write_mem(0x30, 0x2F))
    assert m.read_mem(0x30) == 0x30, f"mem[0x30]={m.read_mem(0x30):#04x}"


def test_inc_abs():
    m = run("EE 00 20", 10, setup=lambda m: m.write_mem(0x2000, 0x2F))
    assert m.read_mem(0x2000) == 0x30, f"mem[0x2000]={m.read_mem(0x2000):#04x}"


# ---------------------------------------------------------------- DEC

def test_dec_zp():
    m = run("C6 30", 8, setup=lambda m: m.write_mem(0x30, 0x01))
    assert m.read_mem(0x30) == 0x00, f"mem[0x30]={m.read_mem(0x30):#04x}"


def test_dec_abs():
    m = run("CE 00 20", 10, setup=lambda m: m.write_mem(0x2000, 0x01))
    assert m.read_mem(0x2000) == 0x00, f"mem[0x2000]={m.read_mem(0x2000):#04x}"
