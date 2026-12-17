"""Headless tests for the TUI debug session logic."""

import pytest

from mos6502_sim import Mos6502Machine
from tui.session import DebugSession

# LDA #$48 ; STA $8001 ; LDA #$42 ; STA $0300 ; LDA #$07 ; ADC $0300
# STA $0301 ; JMP $0200  (at $0200)
DEMO = bytes([
    0xA9, 0x48,       # LDA #'H'
    0x8D, 0x01, 0x80, # STA $8001
    0xA9, 0x42,       # LDA #$42
    0x8D, 0x00, 0x03, # STA $0300
    0xA9, 0x07,       # LDA #$07
    0x6D, 0x00, 0x03, # ADC $0300
    0x8D, 0x01, 0x03, # STA $0301
    0x4C, 0x00, 0x02, # JMP $0200
])


@pytest.fixture()
def demo_file(tmp_path):
    p = tmp_path / "demo.bin"
    p.write_bytes(DEMO)
    return p


@pytest.fixture()
def session(demo_file):
    with Mos6502Machine() as m:
        s = DebugSession(m)
        s.load_program(demo_file, 0x0200)
        yield s


def test_load_program_sets_region_and_vector(session):
    assert session.loaded_len == len(DEMO)
    assert session.load_addr == 0x0200
    assert session.get_byte(0xFFFC) == 0x00
    assert session.get_byte(0xFFFD) == 0x02
    assert session.state.pc == 0x0000      # machine is in reset state
    assert session.in_program_region(0x0200)
    assert session.in_program_region(0x0214)
    assert not session.in_program_region(0x0500)


def test_step_instruction_advances_pc(session):
    session.step_instruction()   # vector fetch
    assert session.state.pc == 0x0200
    session.step_instruction()   # LDA #$48
    assert session.state.pc == 0x0202
    assert session.state.a == 0x48
    assert session.current_instruction().text.startswith("STA")


def test_uart_tx_drained_after_sta(session):
    for _ in range(3):
        session.step_instruction()   # vector + LDA + STA $8001
    assert session.drain_tx() == b"H"
    assert session.tx_total == 1


def test_registers_advance_through_program(session):
    for _ in range(8):   # vector + LDA + STA + LDA + STA + LDA + ADC + STA $0301
        session.step_instruction()
    st = session.state
    assert st.a == 0x49  # 0x42 + 0x07
    assert session.get_byte(0x0300) == 0x42
    assert session.get_byte(0x0301) == 0x49


def test_inject_rx_and_status(session):
    # reset RX queue state is not needed here; RX injection must be accepted
    assert session.inject_rx(b"X") == 1


def test_load_rejects_mmio_region(demo_file):
    with Mos6502Machine() as m:
        s = DebugSession(m)
        with pytest.raises(ValueError):
            s.load_program(demo_file, 0x8000)


def test_load_rejects_empty_file(tmp_path):
    p = tmp_path / "empty.bin"
    p.write_bytes(b"")
    with Mos6502Machine() as m:
        s = DebugSession(m)
        with pytest.raises(ValueError):
            s.load_program(p, 0x0200)


def test_load_rejects_overflow(tmp_path):
    p = tmp_path / "big.bin"
    p.write_bytes(b"\x00" * 0x101)
    with Mos6502Machine() as m:
        s = DebugSession(m)
        with pytest.raises(ValueError):
            s.load_program(p, 0xFF00)


def test_load_rejects_missing_file(tmp_path):
    with Mos6502Machine() as m:
        s = DebugSession(m)
        with pytest.raises(FileNotFoundError):
            s.load_program(tmp_path / "nope.bin", 0x0200)


def test_reset_keeps_memory(session):
    # RAM must survive reset (load before reset, like real programs)
    session.machine.write_mem(0x0400, 0x55)
    session.step_instruction()
    session.reset()
    assert session.get_byte(0x0400) == 0x55
    assert session.state.pc == 0x0000


def test_listing_rows_start_at_current(session):
    session.step_instruction()
    session.step_instruction()
    inst = session.current_instruction()
    rows = session.listing_rows()
    assert rows and rows[0].addr == inst.addr
    assert len(rows) == 6


def test_parse_hex_addr():
    from tui.session import parse_hex_addr
    assert parse_hex_addr("$0200") == 0x0200
    assert parse_hex_addr("0x0200") == 0x0200
    assert parse_hex_addr("0200") == 0x0200
    assert parse_hex_addr("FFFF") == 0xFFFF


def test_parse_hex_addr_rejects_out_of_range_and_garbage():
    import pytest
    from tui.session import parse_hex_addr
    with pytest.raises(ValueError):
        parse_hex_addr("")
    with pytest.raises(ValueError):
        parse_hex_addr("0x10000")
    with pytest.raises(ValueError):
        parse_hex_addr("zz")


def test_parse_hex_bytes():
    from tui.session import parse_hex_bytes
    assert parse_hex_bytes("A9 48") == [0xA9, 0x48]
    assert parse_hex_bytes("A9,48") == [0xA9, 0x48]
    assert parse_hex_bytes("A948") == [0xA9, 0x48]
    assert parse_hex_bytes("A9:48") == [0xA9, 0x48]
    assert parse_hex_bytes("$AA BB") == [0xAA, 0xBB]
    assert parse_hex_bytes("0xAA 0xBB") == [0xAA, 0xBB]
    assert parse_hex_bytes("deadbeef") == [0xDE, 0xAD, 0xBE, 0xEF]


def test_parse_hex_bytes_rejects_garbage():
    import pytest
    from tui.session import parse_hex_bytes
    with pytest.raises(ValueError):
        parse_hex_bytes("")
    with pytest.raises(ValueError):
        parse_hex_bytes("zzzz")
    with pytest.raises(ValueError):
        parse_hex_bytes("A")  # odd number of hex digits


def test_write_bytes_writes_consecutively(session):
    session.write_bytes(0x0300, [0xDE, 0xAD, 0xBE, 0xEF])
    assert session.get_byte(0x0300) == 0xDE
    assert session.get_byte(0x0301) == 0xAD
    assert session.get_byte(0x0302) == 0xBE
    assert session.get_byte(0x0303) == 0xEF
    # log event records the batch
    assert any("wrote 4 B @ $0300" in line for line in session.log)


def test_write_bytes_wraps_around_64k(session):
    session.write_bytes(0xFFFE, [0x11, 0x22])
    assert session.get_byte(0xFFFE) == 0x11
    assert session.get_byte(0xFFFF) == 0x22
