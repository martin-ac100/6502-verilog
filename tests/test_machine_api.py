"""Tests for the Mos6502Machine Python API surface not covered elsewhere:
run_until_pc, load_bin/load_bytes/hex parsing, get_debug FSM visibility,
CpuState/DebugInfo helpers, UART queue limits, and close() idempotency.
"""

import pytest

from mos6502_sim import CpuState, DebugInfo, Mos6502Machine


def test_run_until_pc_reports_arrival():
    with Mos6502Machine() as m:
        # JMP $0206 over LDA #$11
        m.load_hex(0x0200, "4C 06 02 A9 11 A9 22 EA EA")
        m.write_mem(0xFFFC, 0x00)
        m.write_mem(0xFFFD, 0x02)
        m.reset()
        cycles, arrived = m.run_until_pc(0x0206, max_cycles=50)
        assert arrived, "must arrive at the JMP target"
        assert m.get_state().pc == 0x0206
        assert cycles == 6, f"2 vector + 4 JMP cycles, got {cycles}"


def test_run_until_pc_unreachable_respects_max_cycles():
    with Mos6502Machine() as m:
        m.reset()
        cycles, arrived = m.run_until_pc(0x9999, max_cycles=20)
        assert not arrived
        assert cycles == 20, f"must stop at max_cycles, got {cycles}"


def test_load_bin_reads_whole_file(tmp_path):
    p = tmp_path / "prog.bin"
    p.write_bytes(bytes([0xA9, 0x42, 0x8D, 0x00, 0x03]))
    with Mos6502Machine() as m:
        m.load_bin(0x0200, p)
        assert m.read_mem(0x0200) == 0xA9
        assert m.read_mem(0x0201) == 0x42
        assert m.read_mem(0x0204) == 0x03


def test_load_bytes_accepts_iterables_and_buffers():
    with Mos6502Machine() as m:
        m.load_bytes(0x0300, [0xDE, 0xAD, 0xBE, 0xEF])
        assert [m.read_mem(0x0300 + i) for i in range(4)] == [0xDE, 0xAD, 0xBE, 0xEF]
        m.load_bytes(0x0400, b"\x01\x02")
        assert m.read_mem(0x0400) == 0x01
        assert m.read_mem(0x0401) == 0x02


def test_load_hex_ignores_separators_and_case():
    with Mos6502Machine() as m:
        m.load_hex(0x0200, "a9,42 8D;00 03")
        assert m.read_mem(0x0200) == 0xA9
        assert m.read_mem(0x0201) == 0x42
        assert m.read_mem(0x0204) == 0x03


def test_load_hex_rejects_odd_length():
    with Mos6502Machine() as m:
        with pytest.raises(ValueError):
            m.load_hex(0x0200, "A9 4")


def test_get_debug_exposes_fsm_state_and_opcode():
    with Mos6502Machine() as m:
        m.load_hex(0x0200, "A9 42 EA EA")
        m.write_mem(0xFFFC, 0x00)
        m.write_mem(0xFFFD, 0x02)
        m.reset()
        d = m.get_debug()
        assert d.state_name == "VEC_LO", "fresh reset starts at the first FSM state"
        for _ in range(20):
            m.step()
            if m.get_state().pc == 0x0202:
                break
        d = m.get_debug()
        assert d.opcode == 0xA9, f"last fetched opcode, got {d.opcode:#04x}"
        assert d.state_name in {"VEC_LO", "VEC_HI", "FETCH", "IMM", "EXEC"}


def test_cpu_state_flag_accessors():
    st = CpuState(pc=0x0200, a=0x00, x=0x00, y=0x00, sp=0xFD,
                  p=0x27, cycle_count=0)  # U|I|Z|C
    assert st.n == 0x00 and st.v == 0x00 and st.d == 0x00
    assert st.i == 0x04 and st.z == 0x02 and st.c == 0x01 and st.b == 0x00
    assert st.n_flag() is False
    assert st.z_flag() is True
    assert st.c_flag() is True
    assert st.i_flag() is True


def test_debug_info_unknown_state_name():
    d = DebugInfo(fsm_state=99, opcode=0x00)
    assert d.state_name == "?(99)"


def test_write_uart_reports_rejected_bytes_when_queue_full():
    with Mos6502Machine() as m:
        accepted = m.write_uart(bytes(range(70)))
        assert accepted == 64, f"RX queue is 64 deep, accepted {accepted}"


def test_read_uart_partial_drain_keeps_remainder():
    with Mos6502Machine() as m:
        # LDA #$41/42/43 ; STA $8001  (three TX bytes)
        m.load_hex(0x0200, "A9 41 8D 01 80 A9 42 8D 01 80 A9 43 8D 01 80")
        m.write_mem(0xFFFC, 0x00)
        m.write_mem(0xFFFD, 0x02)
        m.reset()
        m.run_cycles(2 + 3 * (3 + 4))
        assert m.read_uart(max_bytes=2) == b"AB"
        assert m.read_uart() == b"C", "the third byte must still be queued"


def test_read_uart_empty_queue_returns_empty():
    with Mos6502Machine() as m:
        assert m.read_uart() == b""


def test_close_is_idempotent():
    m = Mos6502Machine()
    m.reset()
    m.close()
    m.close()  # second close must be a harmless no-op


def test_closed_machine_rejects_all_operations():
    m = Mos6502Machine()
    m.close()
    calls = [
        lambda: m.reset(),
        lambda: m.step(),
        lambda: m.run_cycles(1),
        lambda: m.run_until_pc(0x0200, 1),
        lambda: m.load_bytes(0x0200, b"\xEA"),
        lambda: m.load_hex(0x0200, "EA"),
        lambda: m.read_mem(0x0200),
        lambda: m.write_mem(0x0200, 0xEA),
        m.get_state,
        m.get_regs,
        m.get_debug,
        m.read_uart,
        lambda: m.write_uart(b"X"),
    ]
    for call in calls:
        with pytest.raises(RuntimeError, match="Machine is closed"):
            call()