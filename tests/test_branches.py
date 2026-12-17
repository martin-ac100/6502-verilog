"""Tests for all eight relative branch instructions (BCC/BCS/BEQ/BNE/BMI/
BPL/BVC/BVS), taken and not-taken, plus a backward-branch loop.

Taken and not-taken relative branches both cost 3 cycles (FETCH -> REL ->
EXEC); vector fetch is 2. Every program puts LDA #$11 on the fall-through
path and LDA #$22 at the branch target (+2), so the final A value tells
exactly whether the branch was taken.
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


def test_beq_taken_when_zero():
    # LDA #$00 -> Z=1 ; BEQ +2 skips LDA #$11
    st = run("A9 00 F0 02 A9 11 A9 22", 2 + 3 + 3 + 3).get_state()
    assert st.a == 0x22, f"BEQ must be taken, A={st.a:#04x}"


def test_beq_not_taken_when_nonzero():
    st = run("A9 01 F0 02 A9 11 A9 22", 2 + 3 + 3 + 3).get_state()
    assert st.a == 0x11, f"BEQ must fall through, A={st.a:#04x}"


def test_bne_taken_when_nonzero():
    st = run("A9 01 D0 02 A9 11 A9 22", 2 + 3 + 3 + 3).get_state()
    assert st.a == 0x22, f"BNE must be taken, A={st.a:#04x}"


def test_bne_not_taken_when_zero():
    st = run("A9 00 D0 02 A9 11 A9 22", 2 + 3 + 3 + 3).get_state()
    assert st.a == 0x11, f"BNE must fall through, A={st.a:#04x}"


def test_bcs_taken_when_carry_set():
    # SEC ; BCS +2 (taken) ; LDA #$22 at the target
    st = run("38 B0 02 A9 11 A9 22", 2 + 2 + 3 + 3).get_state()
    assert st.a == 0x22, f"BCS must be taken, A={st.a:#04x}"


def test_bcc_not_taken_when_carry_set():
    st = run("38 90 02 A9 11 A9 22", 2 + 2 + 3 + 3).get_state()
    assert st.a == 0x11, f"BCC must fall through, A={st.a:#04x}"


def test_bmi_taken_when_negative():
    # LDA #$80 -> N=1 ; BMI +2 taken
    st = run("A9 80 30 02 A9 11 A9 22", 2 + 3 + 3 + 3).get_state()
    assert st.a == 0x22, f"BMI must be taken, A={st.a:#04x}"


def test_bpl_not_taken_when_negative():
    st = run("A9 80 10 02 A9 11 A9 22", 2 + 3 + 3 + 3).get_state()
    assert st.a == 0x11, f"BPL must fall through, A={st.a:#04x}"


def test_bvc_taken_when_no_overflow():
    # V=0 after reset and LDA #$00 ; BVC +2 taken
    st = run("A9 00 50 02 A9 11 A9 22", 2 + 3 + 3 + 3).get_state()
    assert st.a == 0x22, f"BVC must be taken, A={st.a:#04x}"


def test_bvs_taken_after_adc_overflow():
    # LDA #$7F ; ADC #$7F -> $FE with V=1 ; BVS +2 taken
    st = run("A9 7F 69 7F 70 02 A9 11 A9 22", 2 + 3 + 3 + 3 + 3).get_state()
    assert st.a == 0x22, f"BVS must be taken after overflow, A={st.a:#04x}"


def test_backward_branch_loop_runs_until_zero():
    # LDY #3 ; loop: DEY ; BNE -3 (back to DEY) ; exits with Y=0
    st = run("A0 03 88 D0 FD A9 22 EA EA", 2 + 3 + 3 * (2 + 3) + 3).get_state()
    assert st.y == 0x00, f"loop must run until Y=0, Y={st.y:#04x}"
    assert st.a == 0x22, f"loop must fall through to LDA #$22, A={st.a:#04x}"