"""Tests for ADC/SBC carry and overflow (V) semantics.

Verified against the RTL: ADC sets V on signed overflow (0x7F+0x01 -> V=1)
and C on unsigned carry-out (0xFF+0x01); SBC clears C on borrow and sets V
on signed overflow. Costs: SEC/CLC 2, LDA/ADC/SBC imm 3, vector 2.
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


def test_adc_overflow_sets_v_and_n():
    # 0x7F + 0x01 = 0x80: positive + positive -> negative = signed overflow
    st = run("A9 7F 69 01 EA EA", 2 + 3 + 3).get_state()
    assert st.a == 0x80, f"A={st.a:#04x}"
    assert st.v_flag(), "V must be set on signed overflow"
    assert st.n_flag(), "N must be set ($80)"
    assert not st.c_flag(), "no unsigned carry-out"
    assert not st.z_flag()


def test_adc_no_overflow():
    st = run("A9 40 69 3F EA EA", 2 + 3 + 3).get_state()
    assert st.a == 0x7F, f"A={st.a:#04x}"
    assert not st.v_flag(), "V must stay clear"


def test_adc_carry_out_sets_c_and_z():
    st = run("A9 FF 69 01 EA EA", 2 + 3 + 3).get_state()
    assert st.a == 0x00, f"A={st.a:#04x}"
    assert st.c_flag(), "C must be set on carry-out"
    assert st.z_flag(), "Z must be set (result 0)"
    assert not st.v_flag(), "-1 + 1 = 0 is not a signed overflow"


def test_adc_negative_overflow():
    # -128 + -128 = -256 -> $00 with carry and V (neg + neg -> non-negative)
    st = run("A9 80 69 80 EA EA", 2 + 3 + 3).get_state()
    assert st.a == 0x00, f"A={st.a:#04x}"
    assert st.c_flag() and st.z_flag() and st.v_flag()


def test_adc_adds_carry_in():
    # SEC then ADC: 0x10 + 0x05 + 1 = 0x16
    st = run("38 A9 10 69 05 EA", 2 + 2 + 3 + 3).get_state()
    assert st.a == 0x16, f"A={st.a:#04x}"
    assert not st.c_flag(), "0x16 fits in a byte, no carry-out"
    assert not st.v_flag()


def test_sbc_borrow_clears_carry():
    # CLC then 0x10 - 0x11 - 1 = 0xFE with borrow (C=0)
    st = run("18 A9 10 E9 11 EA", 2 + 2 + 3 + 3).get_state()
    assert st.a == 0xFE, f"A={st.a:#04x}"
    assert not st.c_flag(), "C must be clear on borrow"
    assert st.n_flag()


def test_sbc_no_borrow_keeps_carry():
    # SEC then 0x10 - 0x05 - 0 = 0x0B, no borrow (C stays 1)
    st = run("38 A9 10 E9 05 EA", 2 + 2 + 3 + 3).get_state()
    assert st.a == 0x0B, f"A={st.a:#04x}"
    assert st.c_flag(), "C must stay set when there is no borrow"


def test_sbc_overflow_sets_v():
    # -128 - 1 = -129 -> $7F: negative - positive -> positive = overflow
    st = run("38 A9 80 E9 01 EA", 2 + 2 + 3 + 3).get_state()
    assert st.a == 0x7F, f"A={st.a:#04x}"
    assert st.v_flag(), "V must be set on signed overflow"
    assert st.c_flag(), "no borrow"
    assert not st.n_flag()