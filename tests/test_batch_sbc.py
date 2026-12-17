"""Batch SBC (0xE9) tests."""

from mos6502_sim import Mos6502Machine

N, V, U, B, D, I, Z, C = 0x80, 0x40, 0x20, 0x10, 0x08, 0x04, 0x02, 0x01
BASE = U | I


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


def test_sbc_immediate():
    st = run("A9 10 E9 05", 10).get_state()
    assert st.a == 0x0A
    assert st.p & C  # no borrow -> carry set (datasheet)


def test_sbc_zp():
    st = run("A9 10 E5 30", 12, setup=lambda m: m.write_mem(0x30, 0x05)).get_state()
    assert st.a == 0x0A


def test_sbc_absolute():
    st = run("A9 10 ED 00 20", 14, setup=lambda m: m.write_mem(0x2000, 0x05)).get_state()
    assert st.a == 0x0A


def test_sbc_indexed_zp():
    st = run("A9 10 A2 02 F5 30", 16, setup=lambda m: m.write_mem(0x32, 0x05)).get_state()
    assert st.a == 0x0A
