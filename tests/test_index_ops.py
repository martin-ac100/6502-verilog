"""Tests for index register ops (INX/DEX/INY/DEY) and INC/DEC flag effects.

Costs (docs/verilog.md section 3.11, verified): vector 2, LDX/LDY imm 3,
implied index ops 2, INC/DEC zp 3. Index ops update N/Z and leave V/C
untouched; INC/DEC wrap within their byte width and set the same flags.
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


def test_inx_increments_and_leaves_other_flags_alone():
    st = run("A2 00 E8 E8 E8 EA EA", 2 + 3 + 2 + 2 + 2).get_state()
    assert st.x == 0x03, f"X={st.x:#04x}"
    assert st.p == BASE, f"flags must be untouched, p={st.p:#04x}"


def test_inx_wrap_around_sets_zero():
    st = run("A2 FF E8 EA EA", 2 + 3 + 2).get_state()
    assert st.x == 0x00, f"X must wrap to 0, X={st.x:#04x}"
    assert st.z_flag(), "Z must be set on wrap"
    assert not st.n_flag(), "N must be clear"


def test_dex_wrap_around_sets_negative():
    st = run("A2 00 CA EA EA", 2 + 3 + 2).get_state()
    assert st.x == 0xFF, f"X must wrap to $FF, X={st.x:#04x}"
    assert st.n_flag(), "N must be set on wrap"
    assert not st.z_flag(), "Z must be clear"


def test_dex_decrements_twice():
    st = run("A2 05 CA CA EA EA", 2 + 3 + 2 + 2).get_state()
    assert st.x == 0x03, f"X={st.x:#04x}"


def test_iny_wrap_around_sets_zero():
    st = run("A0 FF C8 EA EA", 2 + 3 + 2).get_state()
    assert st.y == 0x00, f"Y must wrap to 0, Y={st.y:#04x}"
    assert st.z_flag()


def test_dey_wrap_around_sets_negative():
    st = run("A0 00 88 EA EA", 2 + 3 + 2).get_state()
    assert st.y == 0xFF, f"Y must wrap to $FF, Y={st.y:#04x}"
    assert st.n_flag()


def test_inc_zp_wrap_around_sets_zero():
    m = run("A9 00 E6 30 EA EA", 2 + 3 + 3,
            setup=lambda m: m.write_mem(0x30, 0xFF))
    assert m.read_mem(0x30) == 0x00, f"mem={m.read_mem(0x30):#04x}"
    st = m.get_state()
    assert st.z_flag(), "Z must be set on INC wrap"
    assert not st.n_flag()


def test_dec_zp_wrap_around_sets_negative():
    m = run("A9 00 C6 30 EA EA", 2 + 3 + 3,
            setup=lambda m: m.write_mem(0x30, 0x00))
    assert m.read_mem(0x30) == 0xFF, f"mem={m.read_mem(0x30):#04x}"
    st = m.get_state()
    assert st.n_flag(), "N must be set on DEC wrap"
    assert not st.z_flag()


# ------------------------------------------------- register transfers

def test_tax_copies_x_to_a():
    st = run("A2 21 AA EA EA", 2 + 3 + 2).get_state()
    assert st.a == 0x21 and st.x == 0x21
    assert not st.n_flag() and not st.z_flag()


def test_txa_copies_x_to_a_and_sets_flags():
    # LDX #$80 -> X=$80 ; LDA #$42 ; TXA -> A=$80 with N=1, Z=0
    st = run("A2 80 A9 42 8A EA EA", 2 + 3 + 3 + 2).get_state()
    assert st.a == 0x80
    assert st.n_flag() and not st.z_flag()


def test_tay_copies_x_to_y():
    st = run("A2 21 A8 EA EA", 2 + 3 + 2).get_state()
    assert st.y == 0x21


def test_tya_copies_y_to_a():
    st = run("A0 21 A9 42 98 EA EA", 2 + 3 + 3 + 2).get_state()
    assert st.a == 0x21


def test_tsx_copies_sp_to_x():
    # LDA #0 ; PHA (SP: 0xFD -> 0xFC) ; TSX -> X = 0xFC (N=1)
    st = run("A9 00 48 BA EA EA", 2 + 3 + 3 + 2).get_state()
    assert st.x == 0xFC
    assert st.n_flag() and not st.z_flag()


def test_txs_copies_x_to_sp_without_touching_flags():
    # LDX #2 ; LDA #$80 (N=1, Z=0) ; TXS -> SP=2, flags must stay untouched
    st = run("A2 02 A9 80 9A EA EA", 2 + 3 + 3 + 2).get_state()
    assert st.sp == 0x02
    assert st.n_flag() and not st.z_flag()