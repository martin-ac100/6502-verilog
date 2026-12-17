"""Tests for PHA/PLA/PHP/PLP stack operations.

The stack page is $0100-$01FF growing downward; after reset sp=0xFD so the
first push lands at $01FD. Costs (docs/verilog.md section 3.11, verified):
vector 2, PHA/PHP/PLA/PLP 3, LDA imm 3, SEC/CLC 2. PHP pushes the status
byte with the B flag forced set; PLP restores it and clears B.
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


def test_pha_pushes_accumulator_to_stack_page():
    m = run("A9 3E 48 EA EA", 2 + 3 + 3)
    assert m.read_mem(0x01FD) == 0x3E, f"mem[0x01FD]={m.read_mem(0x01FD):#04x}"
    assert m.get_state().sp == 0xFC, f"sp={m.get_state().sp:#04x}"


def test_pla_restores_accumulator_and_stack_pointer():
    m = run("A9 3E 48 A9 00 68 EA EA", 2 + 3 + 3 + 3 + 3)
    st = m.get_state()
    assert st.a == 0x3E, f"A={st.a:#04x}"
    assert st.sp == 0xFD, f"sp={st.sp:#04x}"
    # the popped byte stays in stack memory (pop does not erase)
    assert m.read_mem(0x01FD) == 0x3E


def test_php_pushes_status_with_b_flag_set():
    # SEC -> p = U|I|C = 0x25 ; PHP pushes p | B = 0x35
    m = run("38 08 EA EA", 2 + 2 + 3)
    pushed = m.read_mem(0x01FD)
    assert pushed == BASE | C | B, f"pushed={pushed:#04x}, want {BASE | C | B:#04x}"
    assert m.get_state().sp == 0xFC


def test_plp_restores_status_and_clears_b():
    # SEC ; PHP (push 0x35) ; CLC ; PLP -> p = pushed & ~B = U|I|C
    st = run("38 08 18 28 EA EA", 2 + 2 + 3 + 2 + 3).get_state()
    assert st.p == BASE | C, f"p={st.p:#04x}, want {BASE | C:#04x}"
    assert st.c_flag(), "C must be restored from the pushed status"
    assert not (st.p & B), "PLP must clear the B flag"