"""Batch ADC (0x69) tests."""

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


def test_adc_immediate():
    st = run("A9 10 69 05", 10).get_state()
    assert st.a == 0x15
    assert st.p & V == 0


def test_adc_zp():
    st = run("A9 10 65 30", 12, setup=lambda m: m.write_mem(0x30, 0x05)).get_state()
    assert st.a == 0x15


def test_adc_absolute():
    st = run("A9 10 6D 00 20", 14, setup=lambda m: m.write_mem(0x2000, 0x05)).get_state()
    assert st.a == 0x15


def test_adc_indexed_zp():
    st = run("A9 10 A2 02 75 30", 16, setup=lambda m: m.write_mem(0x32, 0x05)).get_state()
    assert st.a == 0x15
