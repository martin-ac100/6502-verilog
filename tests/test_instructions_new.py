"""Tests for the newly implemented instructions (flag ops, compares, BIT,
missing indexed modes, and RTI).

Every program is hand-encoded and every test re-creates a fresh machine,
following the same fixed-cycle-budget discipline as test_smoke.py (the
machine must stop before falling into the BRK loop below the program).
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


def reg(m):
    return m.get_state()


# ---------------------------------------------------------------- flag ops

def test_sec_then_clc_clears_carry():
    st = run("38 18", 6).get_state()
    assert st.p == BASE, f"C must be cleared, p={st.p:#04x}"


def test_sec_sets_carry():
    st = run("38", 4).get_state()
    assert st.p == BASE | C, f"p={st.p:#04x}"


def test_cli_clears_inhibit():
    st = run("58", 4).get_state()
    assert st.p == U, f"I must be clear, p={st.p:#04x}"


def test_cli_then_sei_sets_inhibit():
    st = run("58 78", 6).get_state()
    assert st.p == BASE, f"p={st.p:#04x}"


def test_sed_then_cld_clears_decimal():
    st = run("F8 D8", 6).get_state()
    assert st.p == BASE, f"D must be cleared, p={st.p:#04x}"


def test_sed_sets_decimal():
    st = run("F8", 4).get_state()
    assert st.p == BASE | D, f"p={st.p:#04x}"


def test_clv_clears_overflow():
    st = run("B8", 4).get_state()
    assert st.p == BASE, f"V must be clear, p={st.p:#04x}"


# ---------------------------------------------------------------- CMP

def test_cmp_imm_equal():
    st = run("A9 0F C9 0F", 8).get_state()
    assert st.a == 0x0F
    assert st.p == BASE | Z | C, f"p={st.p:#04x}"


def test_cmp_imm_less():
    # 0x0F - 0x20 = 0xEF with borrow: N=1, Z=0, C=0 (flags from subtraction)
    st = run("A9 0F C9 20", 8).get_state()
    assert st.p == BASE | N, f"p={st.p:#04x}"


def test_cmp_imm_greater():
    st = run("A9 20 C9 0F", 8).get_state()
    assert st.p == BASE | C, f"p={st.p:#04x}"


def test_cmp_imm_negative_flag_from_subtraction():
    # LDA #$80 ; CMP #$01 -> 0x80 - 0x01 = 0x7F: N=0, Z=0, C=1.
    # (The old XOR-based flags gave 0x81 -> N=1; this pins subtraction.)
    st = run("A9 80 C9 01", 8).get_state()
    assert st.p == BASE | C, f"p={st.p:#04x}"


def test_cmp_zp_equal():
    st = run("A9 0F C5 30", 9, setup=lambda m: m.write_mem(0x30, 0x0F)).get_state()
    assert st.p == BASE | Z | C, f"p={st.p:#04x}"


def test_cmp_abs_equal():
    st = run("A9 0F CD 00 20", 9, setup=lambda m: m.write_mem(0x2000, 0x0F)).get_state()
    assert st.p == BASE | Z | C, f"p={st.p:#04x}"


def test_cmp_zp_indexed_equal():
    st = run("A9 0F A2 01 D5 30", 11,
             setup=lambda m: m.write_mem(0x31, 0x0F)).get_state()
    assert st.p == BASE | Z | C, f"p={st.p:#04x}"


def test_cmp_abs_indexed_equal():
    st = run("A9 0F A2 01 DD 00 20", 12,
             setup=lambda m: m.write_mem(0x2001, 0x0F)).get_state()
    assert st.p == BASE | Z | C, f"p={st.p:#04x}"


# ---------------------------------------------------------------- CPX / CPY

def test_cpx_imm_equal():
    st = run("A2 0F E0 0F", 8).get_state()
    assert st.x == 0x0F
    assert st.p == BASE | Z | C, f"p={st.p:#04x}"


def test_cpx_zp_equal():
    st = run("A2 0F E4 30", 9, setup=lambda m: m.write_mem(0x30, 0x0F)).get_state()
    assert st.p == BASE | Z | C, f"p={st.p:#04x}"


def test_cpx_abs_equal():
    st = run("A2 0F EC 00 20", 9, setup=lambda m: m.write_mem(0x2000, 0x0F)).get_state()
    assert st.p == BASE | Z | C, f"p={st.p:#04x}"


def test_cpy_imm_equal():
    st = run("A0 0F C0 0F", 8).get_state()
    assert st.y == 0x0F
    assert st.p == BASE | Z | C, f"p={st.p:#04x}"


def test_cpy_zp_equal():
    st = run("A0 0F C4 30", 9, setup=lambda m: m.write_mem(0x30, 0x0F)).get_state()
    assert st.p == BASE | Z | C, f"p={st.p:#04x}"


def test_cpy_abs_equal():
    st = run("A0 0F CC 00 20", 9, setup=lambda m: m.write_mem(0x2000, 0x0F)).get_state()
    assert st.p == BASE | Z | C, f"p={st.p:#04x}"


# ---------------------------------------------------------------- BIT

def test_bit_zp_no_carry_change():
    st = run("38 A9 0F 24 30", 11, setup=lambda m: m.write_mem(0x30, 0x3C)).get_state()
    assert st.p == BASE | C, f"p={st.p:#04x}"


def test_bit_zp_sets_n_v():
    st = run("A9 FF 24 30", 9, setup=lambda m: m.write_mem(0x30, 0xC0)).get_state()
    assert st.p == BASE | N | V, f"p={st.p:#04x}"


def test_bit_abs_sets_n_v():
    st = run("38 A9 FF 2C 00 20", 11,
             setup=lambda m: m.write_mem(0x2000, 0xC0)).get_state()
    assert st.p == BASE | N | V | C, f"p={st.p:#04x}"


def test_bit_zp_x_no_carry_change():
    st = run("38 A9 FF A2 02 34 30", 11,
             setup=lambda m: m.write_mem(0x32, 0x3C)).get_state()
    assert st.p == BASE | C, f"p={st.p:#04x}"


def test_bit_abs_x_no_carry_change():
    st = run("A9 FF A2 02 3C 00 20", 12,
             setup=lambda m: m.write_mem(0x2002, 0x3C)).get_state()
    assert st.p == BASE, f"p={st.p:#04x}"


# ------------------------------------------------------- AND / ORA / EOR

def test_and_zp():
    st = run("A9 0F 25 30", 9, setup=lambda m: m.write_mem(0x30, 0x0F)).get_state()
    assert st.a == 0x0F and st.p == BASE, f"a={st.a:#02x} p={st.p:#04x}"


def test_and_abs():
    st = run("A9 0F 2D 00 20", 9, setup=lambda m: m.write_mem(0x2000, 0x0F)).get_state()
    assert st.a == 0x0F and st.p == BASE, f"a={st.a:#02x} p={st.p:#04x}"


def test_and_zp_x():
    st = run("A9 0F A2 01 35 30", 11,
             setup=lambda m: m.write_mem(0x31, 0x0F)).get_state()
    assert st.a == 0x0F, f"a={st.a:#02x}"


def test_and_abs_x():
    st = run("A9 0F A2 01 3D 00 20", 12,
             setup=lambda m: m.write_mem(0x2001, 0x0F)).get_state()
    assert st.a == 0x0F and st.p == BASE, f"a={st.a:#02x} p={st.p:#04x}"


def test_ora_zp():
    st = run("A9 0F 05 30", 9, setup=lambda m: m.write_mem(0x30, 0x0F)).get_state()
    assert st.a == 0x0F and st.p == BASE, f"a={st.a:#02x}"


def test_ora_abs():
    st = run("A9 0F 0D 00 20", 9, setup=lambda m: m.write_mem(0x2000, 0x0F)).get_state()
    assert st.a == 0x0F, f"a={st.a:#02x}"


def test_ora_zp_x():
    st = run("A9 0F A2 01 15 30", 11,
             setup=lambda m: m.write_mem(0x31, 0x0F)).get_state()
    assert st.a == 0x0F, f"a={st.a:#02x}"


def test_ora_abs_x():
    st = run("A9 0F A2 01 1D 00 20", 12,
             setup=lambda m: m.write_mem(0x2001, 0x0F)).get_state()
    assert st.a == 0x0F, f"a={st.a:#02x}"


def test_eor_zp():
    st = run("A9 0F 45 30", 9, setup=lambda m: m.write_mem(0x30, 0x0F)).get_state()
    assert st.a == 0x00, f"a={st.a:#02x}"


def test_eor_abs():
    st = run("A9 0F 4D 00 20", 9, setup=lambda m: m.write_mem(0x2000, 0x0F)).get_state()
    assert st.a == 0x00, f"a={st.a:#02x}"


def test_eor_zp_x():
    st = run("A9 0F A2 01 55 30", 11,
             setup=lambda m: m.write_mem(0x31, 0x0F)).get_state()
    assert st.a == 0x00, f"a={st.a:#02x}"


def test_eor_abs_x():
    st = run("A9 0F A2 01 5D 00 20", 12,
             setup=lambda m: m.write_mem(0x2001, 0x0F)).get_state()
    assert st.a == 0x00, f"a={st.a:#02x}"


# ------------------------------------------------- LDX / LDY zp,Y / abs,Y

def test_ldx_zp_y():
    st = run("A0 03 B6 30", 8, setup=lambda m: m.write_mem(0x33, 0x7E)).get_state()
    assert st.x == 0x7E, f"x={st.x:#02x}"


def test_ldx_abs_y():
    st = run("A0 03 BE 00 20", 9, setup=lambda m: m.write_mem(0x2003, 0x7E)).get_state()
    assert st.x == 0x7E, f"x={st.x:#02x}"


def test_ldy_zp_x():
    st = run("A2 03 B4 30", 8, setup=lambda m: m.write_mem(0x33, 0x7E)).get_state()
    assert st.y == 0x7E, f"y={st.y:#02x}"


def test_ldy_abs_x():
    # 0xBC is LDY abs,X (indexed by X, not Y)
    st = run("A2 03 BC 00 20", 9, setup=lambda m: m.write_mem(0x2003, 0x7E)).get_state()
    assert st.y == 0x7E, f"y={st.y:#02x}"


def test_lda_abs_y():
    st = run("A0 03 B9 00 20", 9, setup=lambda m: m.write_mem(0x2003, 0x7E)).get_state()
    assert st.a == 0x7E, f"a={st.a:#02x}"


def test_lda_abs_y_flags():
    st = run("A0 00 B9 00 20", 9, setup=lambda m: m.write_mem(0x2000, 0xB2)).get_state()
    assert st.a == 0xB2, f"a={st.a:#02x}"
    assert st.p & N != 0, f"N must be set, p={st.p:#04x}"
    assert st.p & Z == 0, f"Z must be clear, p={st.p:#04x}"


def test_lda_abs_y_wrap():
    # $FFFF + $01 wraps 16-bit to $0000
    st = run("A0 01 B9 FF FF", 9, setup=lambda m: m.write_mem(0x0000, 0x55)).get_state()
    assert st.a == 0x55, f"a={st.a:#02x}"


# ------------------------------------------------- stores

def test_stx_zp_y():
    # 0x96 is STX zp,Y (indexed by Y, not X)
    m = run("A2 02 A0 02 96 30", 11)
    assert m.read_mem(0x32) == 0x02, f"mem={m.read_mem(0x32):#02x}"


def test_stx_abs_x():
    m = run("A2 02 9E 00 20", 9)
    assert m.read_mem(0x2002) == 0x02, f"mem={m.read_mem(0x2002):#02x}"


def test_sty_abs_y():
    m = run("A0 02 9C 00 20", 9)
    assert m.read_mem(0x2002) == 0x02, f"mem={m.read_mem(0x2002):#02x}"


def test_sta_zp_x():
    m = run("A2 02 A9 02 95 30", 11)
    assert m.read_mem(0x32) == 0x02, f"mem={m.read_mem(0x32):#02x}"


def test_sty_zp_x():
    m = run("A2 02 A0 02 94 30", 11)
    assert m.read_mem(0x32) == 0x02, f"mem={m.read_mem(0x32):#02x}"


def test_sta_abs_x():
    m = run("A2 02 A9 02 9D 00 20", 12)
    assert m.read_mem(0x2002) == 0x02, f"mem={m.read_mem(0x2002):#02x}"


def test_sta_abs_y():
    m = run("A9 42 A0 02 99 00 20", 12)
    assert m.read_mem(0x2002) == 0x42, f"mem={m.read_mem(0x2002):#02x}"


# ------------------------------------------------- RTI

def test_rti_restores_pc_and_status_after_brk():
    """BRK (2-byte instruction) -> handler at 0x0208; RTI must restore PC=0x0204.

    The model's BRK pushes PC+2 (padding byte convention: the BRK acts as a
    two-byte instruction), sets the B flag in the pushed status byte, and skips
    to the IRQ vector. The handler executes RTI, which restores the exact
    pushed PC (no +1) and the saved status with the B bit cleared.
    """
    with Mos6502Machine() as m:
        # IRQ vector -> $0208 (RTI handler). UART-free, purely internal state.
        m.write_mem(0xFFFE, 0x08)
        m.write_mem(0xFFFF, 0x02)
        m.write_mem(0x0208, 0x40)   # RTI
        m.load_hex(0x0200, "A2 05 00 A9 0F")   # LDX #$05 ; BRK ; LDA #$0F
        m.write_mem(0xFFFC, 0x00)
        m.write_mem(0xFFFD, 0x02)
        m.reset()
        pc_seen = None
        for _ in range(40):
            m.step()
            st = m.get_state()
            if st.pc == 0x0204:
                pc_seen = 0x0204
                break
        assert pc_seen == 0x0204, f"RTI must land at 0x0204, not 0x{pc_seen:04x}"
        # Status restored: B cleared, U set, prior U/I preserved (0x24).
        st = m.get_state()
        assert st.p == BASE, f"p={st.p:#04x}"
        # X preserved through the trap.
        assert st.x == 0x05, f"x={st.x:#02x}"
        # SP returned to the reset value.
        assert st.sp == 0xFD, f"sp={st.sp:#02x}"
