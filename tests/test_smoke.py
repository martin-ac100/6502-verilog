"""Smoke tests for the MOS 6502 mini computer (Phase 4 - spec 6502.md).

Covers, with hand-encoded programs (no assembler):
  - reset vector fetch from 0xFFFC/0xFFFD
  - arithmetic/logic + RAM writes (LDA/ADC/STA)
  - a taken branch (BEQ)
  - stack push/pop round-trip (PHA/PLA)
  - MMIO UART: CPU -> TX (0x8001) and RX (0x8002) + status read (0x8000)
  - Python-side RAM/register access

Each test creates a fresh Mos6502Machine, so tests are independent.
Note: the CPU advances one micro-op per full clock cycle; each instruction
takes multiple cycles, so programs are given a generous fixed cycle budget
and the real assertions are on architectural state afterwards.
"""

from mos6502_sim import Mos6502Machine, CpuState


def run_program(m, prog_hex, vector_addr, pc_expected_cycles=40):
    """Load ``prog_hex`` at ``vector_addr`` and a reset vector pointing there."""
    m.load_hex(vector_addr, prog_hex)
    m.write_mem(0xFFFC, vector_addr & 0xFF)
    m.write_mem(0xFFFD, (vector_addr >> 8) & 0xFF)
    m.reset()
    m.run_cycles(pc_expected_cycles)


def test_reset_vector_fetch():
    """PC is loaded from the reset vector (low byte at 0xFFFC, high at 0xFFFD)."""
    with Mos6502Machine() as m:
        # Program begins at 0x0500: LDA #0x42 (A9 42), then NOPs.
        m.load_hex(0x0500, "A9 42")
        m.write_mem(0xFFFC, 0x00)   # low byte
        m.write_mem(0xFFFD, 0x05)   # high byte -> vector = 0x0500
        m.reset()
        pc_seen = None
        for _ in range(10):
            m.step()
            if m.get_state().pc == 0x0500:
                pc_seen = 0x0500
                break
        assert pc_seen == 0x0500, "PC must land on the reset vector target"


def test_arithmetic_and_ram_write():
    """LDA #val ; STA RAM ; LDA #off ; ADC RAM ; STA RAM — expect computed byte."""
    with Mos6502Machine() as m:
        # LDA #0x42 ; STA $0300 ; LDA #0x07 ; ADC $0300 ; STA $0301
        run_program(m, "A9 42 8D 00 03 A9 07 6D 00 03 8D 01 03", 0x0200)
        assert m.read_mem(0x0300) == 0x42
        assert m.read_mem(0x0301) == 0x49, "0x42 + 0x07 = 0x49"


def test_branch_taken_beq():
    """Branch over a skipped load when zero is set."""
    with Mos6502Machine() as m:
        # LDA #0x00 -> Z=1
        # BEQ +2   -> skip LDA #0x11, land at LDA #0x22
        # LDA #0x11
        # LDA #0x22  (target)
        run_program(m, "A9 00 F0 02 A9 11 A9 22", 0x0100)
        assert m.get_state().a == 0x22, "BEQ must have been taken"


def test_stack_push_pop_roundtrip():
    """PHA then PLA restores the accumulator; the pushed byte stays in memory.

    Note: the machine must not run long enough to fall into the BRK loop
    below the program (the BRK's stack pushes would overwrite $01FD), so
    only 14 full cycles are run — enough for the whole 6-byte program
    (2 vector cycles + 3 cycles per instruction) to complete.
    """
    with Mos6502Machine() as m:
        # LDA #0x3E ; PHA ; LDA #0x00 ; PLA
        run_program(m, "A9 3E 48 A9 00 68", 0x0100, pc_expected_cycles=14)
        assert m.get_state().a == 0x3E
        # the push wrote the byte to the stack page: $0100 + 0xFD
        assert m.read_mem(0x01FD) == 0x3E


def test_cpu_writes_to_uart():
    """CPU store to 0x8001 pushes a byte onto the TX queue for Python to drain."""
    with Mos6502Machine() as m:
        # LDA #0x41 ; STA $8001   -> sends 'A'
        run_program(m, "A9 41 8D 01 80", 0x0100)
        assert m.read_uart() == b"A", "TX queue must contain the written byte"


def test_cpu_reads_from_uart():
    """Byte injected into the RX queue is returned by the CPU's read of 0x8002."""
    with Mos6502Machine() as m:
        # LDA $8002 (LD from RX data register)  — after injection this is 'X'
        m.load_hex(0x0100, "AD 02 80")
        m.write_mem(0xFFFC, 0x00)
        m.write_mem(0xFFFD, 0x01)
        m.reset()
        m.write_uart(b"X")
        m.run_cycles(20)
        assert m.get_state().a == 0x58, "LDA $8002 must load the injected byte"


def test_uart_status_register():
    """0x8000 status: bit0 TX ready (queue not full), bit1 RX available (queue empty)."""
    with Mos6502Machine() as m:
        # LDA $8000 ; STA $0400 (save status byte to RAM)
        m.load_hex(0x0100, "AD 00 80 8D 00 04")
        m.write_mem(0xFFFC, 0x00)
        m.write_mem(0xFFFD, 0x01)
        m.reset()
        m.run_cycles(20)
        status = m.read_mem(0x0400)
        assert status & 0x01, "TX ready bit must be set (queue not full)"
        assert status & 0x02 == 0x00, "RX available bit must be clear (empty queue)"


def test_ram_and_register_access():
    """Python-side RAM read/write and state inspection."""
    with Mos6502Machine() as m:
        m.reset()
        m.write_mem(0x0400, 0x99)
        assert m.read_mem(0x0400) == 0x99
        m.write_mem(0x0400, 0x55)
        assert m.read_mem(0x0400) == 0x55
        st = m.get_state()
        assert isinstance(st, CpuState)
        assert 0 <= st.cycle_count
        assert st.pc == 0x0000        # vector memory not loaded -> PC stays at 0
        assert st.sp == 0xFD
        assert st.a == 0x00
