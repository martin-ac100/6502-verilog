"""Tests for control-flow instructions: JMP abs, JSR, RTS.

Cycle budgets follow the FSM timing in docs/verilog.md section 3.11 (verified
empirically against the RTL): vector fetch = 2, JMP abs = 4, JSR = 6,
RTS = 4, LDA imm = 3. Programs load at 0x0200 with the reset vector pointing
there; NOP (0xEA) padding after the last instruction keeps any budget
overshoot harmless (the CPU must never fall into the 0x00 BRK loop).
"""

from mos6502_sim import Mos6502Machine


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


def test_jmp_abs_skips_intermediate_code():
    # 0200: JMP $0205 ; 0203: LDA #$11 (skipped) ; 0205: LDA #$22 (target)
    st = run("4C 05 02 A9 11 A9 22 EA EA", 2 + 4 + 3).get_state()
    assert st.a == 0x22, f"A must come from the JMP target, got {st.a:#04x}"
    assert st.pc == 0x0207, f"PC must sit after the target LDA, got {st.pc:#06x}"


def test_jsr_rts_roundtrip_returns_to_caller():
    # Main: JSR $0310 ; NOPs...   Sub: LDA #$77 ; RTS
    m = run("20 10 03 EA EA EA", 2 + 6 + 3 + 4,
            setup=lambda m: m.load_hex(0x0310, "A9 77 60"))
    st = m.get_state()
    assert st.a == 0x77, "the subroutine must have set A"
    assert st.pc == 0x0203, f"RTS must return to the byte after JSR, got {st.pc:#06x}"
    assert st.sp == 0xFD, f"stack pointer must be restored, got {st.sp:#04x}"


def test_jsr_pushes_two_byte_return_address():
    # JSR at $0200 pushes the return address $0202: low byte to $01FD,
    # high byte to $01FC, sp 0xFD -> 0xFB.
    m = run("20 10 03 EA EA", 2 + 6,
            setup=lambda m: m.load_hex(0x0310, "EA EA EA"))
    st = m.get_state()
    assert st.pc == 0x0310, "JSR must jump to the target"
    assert st.sp == 0xFB, f"JSR must push two bytes, sp={st.sp:#04x}"
    assert m.read_mem(0x01FD) == 0x02, "low byte of return address"
    assert m.read_mem(0x01FC) == 0x02, "high byte of return address"


def test_nested_jsr_rts_unwinds_correctly():
    # 0200: JSR $0300 ; LDA #$22   (outer caller)
    # 0300: JSR $0400 ; RTS        (middle frame)
    # 0400: RTS                    (inner frame)
    def setup(m):
        m.load_hex(0x0300, "20 00 04 60")
        m.load_hex(0x0400, "60")

    m = run("20 00 03 A9 22 EA EA", 2 + 6 + 6 + 4 + 4 + 3, setup=setup)
    st = m.get_state()
    assert st.a == 0x22, "outer caller must resume after both RTSs"
    assert st.pc == 0x0205, f"PC must sit after the outer LDA, got {st.pc:#06x}"
    assert st.sp == 0xFD, f"both stack frames must be popped, sp={st.sp:#04x}"