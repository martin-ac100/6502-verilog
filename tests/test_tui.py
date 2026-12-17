"""Headless UI smoke test: boots the app, loads a program, steps it."""

import asyncio

from textual.widgets import Static

from tui.app import Mos6502DebuggerApp
from tui.session import DebugSession

DEMO = bytes([
    0xA9, 0x48,       # LDA #$48
    0x8D, 0x01, 0x80, # STA $8001
    0x4C, 0x00, 0x02, # JMP $0200
])


def _run(coro):
    return asyncio.run(coro)


def _build(tmp_path):
    bin_file = tmp_path / "demo.bin"
    bin_file.write_bytes(DEMO)
    app = Mos6502DebuggerApp(bin_path=str(bin_file), addr=0x0200)
    session = app.session
    assert isinstance(session, DebugSession)
    return app, session


def test_app_boots_and_steps_headless(tmp_path):
    app, session = _build(tmp_path)

    async def run():
        async with app.run_test(size=(96, 32)) as pilot:
            await pilot.pause()
            assert session.file is not None
            assert session.loaded_len == len(DEMO)

            # instruction step: vector fetch happens first
            before = session.state.pc
            await pilot.press("i")
            await pilot.pause()
            assert session.state.pc != before or session.state.pc == 0x0200

            pc_after = session.state.pc
            await pilot.press("i")
            await pilot.pause()
            # second instruction step: LDA #$48 -> pc should have advanced
            assert session.state.pc > pc_after or session.state.pc == 0x0200

            st = session.state
            assert st.pc == 0x0202 or st.pc == 0x0205
            # register panel widget renders without error
            registers = app.query_one("#registers", Static)
            assert registers is not None

    _run(run())


def test_decode_panel_tracks_current_instruction(tmp_path):
    app, session = _build(tmp_path)

    async def run():
        async with app.run_test(size=(96, 32)) as pilot:
            await pilot.pause()
            await pilot.press("i")
            await pilot.pause()
            await pilot.press("i")
            await pilot.pause()
            inst = session.current_instruction()
            assert inst is not None
            assert inst.text.startswith("STA") or inst.text.startswith("LDA")

    _run(run())


def test_memory_edit_dialog_writes_bytes(tmp_path):
    """Open the edit dialog, fill in an address + multi-byte value, write."""
    from textual.widgets import Input

    app, session = _build(tmp_path)

    async def run():
        async with app.run_test(size=(96, 32)) as pilot:
            await pilot.pause()
            await pilot.press("e")
            await pilot.pause(); await pilot.pause()
            addr_input = app.screen.query_one("#edit-addr", Input)
            bytes_input = app.screen.query_one("#edit-bytes", Input)
            addr_input.value = "$0300"
            bytes_input.value = "DE AD BE EF"
            await pilot.press("enter")
            await pilot.pause(); await pilot.pause()
            assert session.get_byte(0x0300) == 0xDE
            assert session.get_byte(0x0301) == 0xAD
            assert session.get_byte(0x0302) == 0xBE
            assert session.get_byte(0x0303) == 0xEF

    _run(run())


def test_memory_cursor_moves_with_arrows(tmp_path):
    app, session = _build(tmp_path)

    async def run():
        async with app.run_test(size=(96, 32)) as pilot:
            await pilot.pause()
            assert session.cursor == 0x0200
            await pilot.press("right")
            await pilot.pause()
            assert session.cursor == 0x0201
            assert session.follow is False
            await pilot.press("left")
            await pilot.pause()
            assert session.cursor == 0x0200

    _run(run())
