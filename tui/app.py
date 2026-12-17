"""Textual TUI for debugging the MOS 6502 (Verilated model).

Loads a raw binary, resets the machine, and gives a live view of:
  - registers and status flags
  - the instruction currently executing (decoded text + bytes)
  - a scrollable hex memory window
  - the UART output and an input line for injecting RX bytes

Usage:
    python -m tui [--bin PATH] [--addr 0x0200]
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Optional

from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Container, Horizontal, Vertical
from textual.screen import ModalScreen
from textual.widgets import Button, Input, Static

from rich.text import Text

from mos6502_sim import Mos6502Machine
from .disasm import Instruction
from .session import DEFAULT_LOAD_ADDR, DebugSession, parse_hex_addr, parse_hex_bytes

# ---------------------------------------------------------------------------
# widgets
# ---------------------------------------------------------------------------


class HeaderBar(Static):
    """Title / file / status line."""

    def render(self) -> Text:
        app = self.app  # type: ignore[assignment]
        s: DebugSession = app.session
        st = s.state
        pc = s.effective_pc
        title = Text()
        title.append(" 6502 DEBUG ", style="bold white on dark_blue")
        if s.file is not None:
            title.append(f"{s.file.name} @ ${s.load_addr:04X}", style="cyan")
            title.append(f" ({s.loaded_len} B)", style="dim")
        else:
            title.append(" [no program loaded]", style="dim")
        title.append("   ")
        if s.running:
            title.append("▶ RUNNING", style="bold black on lime")
        else:
            title.append("⏸ PAUSED", style="bold black on yellow")
        title.append("   cyc ", style="dim")
        title.append(f"{st.cycle_count:>10}", style="white")
        if s.loaded_len and not s.in_program_region(pc):
            title.append("   ! PC outside program", style="bold red")
        return title


class ProgramPanel(Static):
    """Loaded program info + region indicator."""

    def render(self) -> Text:
        s: DebugSession = self.app.session  # type: ignore[assignment]
        pc = s.effective_pc
        text = Text()
        head = Text()
        head.append(" PROGRAM", style="bold white on dark_blue")
        text.append_text(head)
        text.append("\n")
        if s.file is not None:
            text.append(f" {s.file.name}", style="cyan")
            text.append("\n")
            text.append(f" at ${s.load_addr:04X}", style="dim")
            text.append("\n")
            text.append(f" {s.loaded_len} B", style="dim")
            end = (s.load_addr + s.loaded_len - 1) & 0xFFFF
            text.append(f"  span ${s.load_addr:04X}-${end:04X}", style="dim")
            text.append("\n")
            in_region = s.in_program_region(pc)
            marker = "IN REGION" if in_region else "OUT OF REGION"
            style = "bold green" if in_region else "bold red"
            text.append(f" {marker}", style=style)
            text.append("\n")
        else:
            text.append(" none loaded", style="dim")
            text.append("\n")
        return text


class RegistersPanel(Static):
    """PC/A/X/Y/SP/cycles + flag chips."""

    def render(self) -> Text:
        s: DebugSession = self.app.session  # type: ignore[assignment]
        st = s.state
        pc = s.effective_pc

        def line(label: str, value: str, style=None) -> Text:
            t = Text()
            t.append(f"{label:<4}", style="dim")
            t.append(value, style=style or "bold white")
            return t

        text = Text()
        text.append_text(Text(" REGISTERS", style="bold white on dark_blue"))
        text.append("\n")
        text.append_text(line("PC", f"${pc:04X}", "bold yellow"))
        text.append("\n")
        text.append_text(line("A", f"${st.a:02X}", "bold cyan"))
        text.append("\n")
        text.append_text(line("X", f"${st.x:02X}", "bold cyan"))
        text.append("\n")
        text.append_text(line("Y", f"${st.y:02X}", "bold cyan"))
        text.append("\n")
        text.append_text(line("SP", f"${st.sp:02X}"))
        text.append("\n")
        text.append_text(line("CYC", f"{st.cycle_count}"))
        text.append("\n")
        text.append_text(line("P", f"${st.p:02X}"))
        text.append("\n\n")
        text.append_text(Text(" FLAGS", style="bold white on dark_blue"))
        text.append("\n")

        flags = [
            ("N", st.n),
            ("V", st.v),
            ("B", st.b),
            ("D", st.d),
            ("I", st.i),
            ("Z", st.z),
            ("C", st.c),
        ]
        for i, (name, value) in enumerate(flags):
            if i:
                text.append(" ")
            if value:
                text.append(name, style="bold black on yellow")
            else:
                text.append(name, style="dim grey50")
        return text


class InstructionsPanel(Static):
    """Decoded instruction + short listing."""

    def render(self) -> Text:
        s: DebugSession = self.app.session  # type: ignore[assignment]
        dbg = s.debug

        text = Text()
        head = Text()
        head.append(" INSTRUCTION ", style="bold white on dark_blue")
        head.append(f"FSM {dbg.state_name}", style="cyan")
        text.append_text(head)
        text.append("\n")

        inst = s.current_instruction()
        if inst is not None:
            t = Text()
            t.append("  bytes ", style="dim")
            t.append(" ".join(f"{b:02X}" for b in inst.bytes), style="bold white")
            text.append_text(t)
            text.append("    ")
            meta = Text()
            meta.append(f"len {inst.length}", style="dim")
            meta.append(f"  mode {inst.mode}", style="dim")
            text.append_text(meta)
            text.append("\n")
            t = Text()
            t.append("  ▶ ", style="bold green")
            t.append(f"{inst.text}", style="bold green")
            text.append_text(t)
            text.append("\n")
        else:
            text.append("  ")
            text.append("(reset/BRK vector fetch — no instruction in flight)", style="dim")
            text.append("\n\n")

        rows = s.listing_rows()
        for li in rows:
            cur = inst is not None and li.addr == inst.addr
            marker = "▶" if cur else " "
            text.append(f" {marker} ${li.addr:04X} ", style="bold yellow" if cur else "dim")
            text.append(f"{bytes(li.bytes).hex(' '):<18}", style="white" if cur else "dim")
            text.append(f"{li.text}", style="bold yellow" if cur else "white")
            text.append("\n")
        return text


class MemoryView(Static):
    """Hex memory dump (16 bytes/row or 8 on narrow layouts)."""

    can_focus = True

    def render(self) -> Text:
        s: DebugSession = self.app.session  # type: ignore[assignment]
        st = s.state
        pc = s.effective_pc

        width = self.size.width
        height = self.size.height
        bytes_per_row = 16 if width >= 78 else 8
        show_ascii = width >= 78

        cursor = pc if s.follow else s.cursor
        rows = max(1, height)
        cursor_row = cursor // bytes_per_row
        first_row = max(0, cursor_row - (rows - 1) // 2)
        last_row = min(first_row + rows, 0x10000 // bytes_per_row)

        text = Text()
        for row in range(first_row, last_row):
            addr = row * bytes_per_row
            text.append(f"{addr:04X} ", style="dim")
            for i in range(bytes_per_row):
                a = addr + i
                if a >= 0x10000:
                    break
                byte = s.get_byte(a)
                if a == pc:
                    text.append(f"{byte:02X}", style="bold black on yellow")
                elif a == cursor:
                    text.append(f"{byte:02X}", style="bold bright_cyan on #26262e")
                elif s.in_program_region(a):
                    text.append(f"{byte:02X}", style="green")
                else:
                    text.append(f"{byte:02X}", style="white")
                text.append(" ")
            if show_ascii:
                text.append(" |", style="dim")
                for i in range(bytes_per_row):
                    a = addr + i
                    if a >= 0x10000:
                        break
                    b = s.get_byte(a)
                    visible = 0x20 <= b < 0x7F
                    ch = chr(b) if visible else "·"
                    if a == pc:
                        style = "bold black on yellow"
                    elif a == cursor:
                        style = "bold bright_cyan on #26262e"
                    elif visible:
                        style = "dim"
                    else:
                        style = "grey50"
                    text.append(ch, style=style)
                text.append("|", style="dim")
            text.append("\n")
        return text


class OutputContent(Static):
    """TX bytes + recent log events."""

    def render(self) -> Text:
        s: DebugSession = self.app.session  # type: ignore[assignment]
        text = Text()
        tx = s.tx_history
        if tx:
            shown = tx[-96:]
            rendered = "".join(
                chr(b) if 0x20 <= b < 0x7F else f"\\x{b:02X}" for b in shown
            )
            head = Text()
            head.append(f" TX ({len(tx)} B) ", style="bold white on dark_blue")
            text.append_text(head)
            text.append("  ")
            text.append(rendered, style="green")
            text.append("\n")
        else:
            text.append(" TX (empty)", style="dim")
            text.append("\n")
        lines = s.log[-3:] if s.log else []
        for line in lines:
            text.append(line, style="dim")
            text.append("\n")
        return text


class OutputView(Container):
    """UART TX log + RX input."""

    def compose(self) -> ComposeResult:
        yield OutputContent(id="output-content")
        yield Input(placeholder="inject bytes (Enter to send)", id="rx-input")

    def on_input_submitted(self, event: Input.Submitted):
        app = self.app  # type: ignore[assignment]
        text = event.value.strip()
        if not text:
            return
        injected = app.session.inject_rx(text.encode("utf-8", errors="replace"))
        app.session.log_event(f"injected {injected} byte(s) to RX")
        event.input.clear()
        app._refresh_panels()


class FooterBar(Static):
    def render(self) -> Text:
        bindings = [
            ("SPACE", "step"), ("I", "insn"), ("F5", "run"), ("R", "reset"),
            ("←/→", "cursor"), ("L", "load"), ("E", "edit"), ("T", "follow"), ("Q", "quit"),
        ]
        text = Text()
        for i, (key, desc) in enumerate(bindings):
            if i:
                text.append("   ", style="dim")
            text.append(key, style="bold cyan")
            text.append(f" {desc}", style="dim")
        return text


# ---------------------------------------------------------------------------
# dialogs
# ---------------------------------------------------------------------------


class LoadDialog(ModalScreen):
    """Modal asking for a binary path + load address."""

    DEFAULT_CSS = """
    LoadDialog { align: center middle; }
    #dialog-box {
        width: 64;
        height: 13;
        padding: 1 2;
        background: #14141c;
        border: round #3a3a52;
        layout: vertical;
    }
    #dialog-title {
        color: #6ea8fe;
        text-style: bold;
        margin-bottom: 1;
    }
    Input {
        border: none;
        height: 1;
        background: #1a1a24;
        color: #d8d8d8;
        padding: 0 1;
        margin-bottom: 1;
    }
    Input:focus {
        border: none;
        background: #23232f;
    }
    #dialog-buttons { layout: horizontal; margin-top: 1; }
    """

    BINDINGS = [Binding("escape", "cancel", "Cancel")]

    def __init__(self, default_path: str = "", default_addr: int = DEFAULT_LOAD_ADDR):
        super().__init__()
        self.default_path = default_path
        self.default_addr = default_addr

    def compose(self) -> ComposeResult:
        with Container(id="dialog-box"):
            yield Static(" LOAD BINARY PROGRAM", id="dialog-title")
            yield Input(value=self.default_path, placeholder="path to .bin file", id="load-path")
            yield Input(value=f"${self.default_addr:04X}", placeholder="address, e.g. $0200", id="load-addr")
            with Horizontal(id="dialog-buttons"):
                yield Button("Load", id="load-ok", variant="primary")
                yield Button("Cancel", id="load-cancel")

    def on_mount(self):
        self.query_one("#load-path", Input).focus()

    def action_cancel(self):
        self.dismiss(None)

    def on_button_pressed(self, event: Button.Pressed):
        if event.button.id == "load-ok":
            self._load()
        elif event.button.id == "load-cancel":
            self.dismiss(None)

    def on_input_submitted(self, event: Input.Submitted):
        self._load()

    def _load(self):
        path = self.query_one("#load-path", Input).value.strip()
        addr_text = self.query_one("#load-addr", Input).value.strip()
        if not path:
            self.notify("path is required", severity="error")
            return
        try:
            addr = self._parse_addr(addr_text) if addr_text else DEFAULT_LOAD_ADDR
        except ValueError:
            self.notify(f"invalid address: {addr_text!r}", severity="error")
            return
        self.dismiss((path, addr))

    @staticmethod
    def _parse_addr(text: str) -> int:
        return parse_hex_addr(text)


class MemoryEditDialog(ModalScreen):
    """Modal to write one or more bytes of memory at an address.

    The address field defaults to the current cursor and stays editable;
    the bytes field accepts any hex bytes with any separators
    (e.g. "A9 48", "A9,48", "A948", "0xA9 0x48").
    """

    DEFAULT_CSS = """
    MemoryEditDialog { align: center middle; }
    #dialog-box {
        width: 76;
        height: 13;
        padding: 1 2;
        background: #14141c;
        border: round #3a3a52;
        layout: vertical;
    }
    #dialog-title {
        color: #6ea8fe;
        text-style: bold;
        margin-bottom: 1;
    }
    .dialog-row { layout: horizontal; margin-bottom: 1; }
    .dialog-label {
        width: 9;
        color: #8a8a98;
        text-style: bold;
    }
    Input {
        border: none;
        height: 1;
        background: #1a1a24;
        color: #d8d8d8;
        padding: 0 1;
    }
    Input:focus {
        border: none;
        background: #23232f;
    }
    #edit-addr { width: 14; }
    #edit-bytes { width: 56; }
    #dialog-buttons { layout: horizontal; margin-top: 1; }
    """

    BINDINGS = [Binding("escape", "cancel", "Cancel")]

    def __init__(self, addr: int, current: int):
        super().__init__()
        self.addr = addr
        self.current = current

    def compose(self) -> ComposeResult:
        with Container(id="dialog-box"):
            yield Static(" EDIT MEMORY", id="dialog-title")
            with Horizontal(classes="dialog-row"):
                yield Static("Address", classes="dialog-label")
                yield Input(value=f"${self.addr:04X}", placeholder="$0000", id="edit-addr")
            with Horizontal(classes="dialog-row"):
                yield Static("Bytes", classes="dialog-label")
                yield Input(
                    value=f"{self.current:02X}",
                    placeholder="hex bytes, e.g. A9 48 02",
                    id="edit-bytes",
                )
            with Horizontal(id="dialog-buttons"):
                yield Button("Write", id="edit-ok", variant="primary")
                yield Button("Cancel", id="edit-cancel")

    def on_mount(self):
        self.query_one("#edit-bytes", Input).focus()

    def action_cancel(self):
        self.dismiss(None)

    def _write_value(self):
        addr_text = self.query_one("#edit-addr", Input).value.strip()
        bytes_text = self.query_one("#edit-bytes", Input).value.strip()
        try:
            addr = parse_hex_addr(addr_text) if addr_text else self.addr
        except ValueError as exc:
            self.notify(f"invalid address: {exc}", severity="error")
            return
        try:
            data = parse_hex_bytes(bytes_text)
        except ValueError as exc:
            self.notify(f"invalid bytes: {exc}", severity="error")
            return
        if len(data) > 256:
            self.notify("too many bytes (max 256 per write)", severity="error")
            return
        self.dismiss((addr, data))

    def on_button_pressed(self, event: Button.Pressed):
        if event.button.id == "edit-ok":
            self._write_value()
        elif event.button.id == "edit-cancel":
            self.dismiss(None)

    def on_input_submitted(self, event: Input.Submitted):
        self._write_value()


# ---------------------------------------------------------------------------
# the application
# ---------------------------------------------------------------------------


class Mos6502DebuggerApp(App):
    TITLE = "6502 Debugger"
    SUB_TITLE = "Verilated MOS 6502 core"

    CSS = """
    Screen {
        background: #0d0d12;
        layout: vertical;
    }
    #header-bar {
        height: 2;
        background: #101018;
        border-bottom: solid #26262e;
        color: #d8d8d8;
    }
    #mid {
        height: 1fr;
        background: #0d0d12;
    }
    #mid-row {
        height: 100%;
        background: #0d0d12;
        layout: horizontal;
    }
    #left {
        width: 25;
        height: 100%;
        background: #101018;
        border-right: solid #26262e;
        padding: 0 1;
        layout: vertical;
    }
    #registers {
        height: auto;
        background: #101018;
        color: #d8d8d8;
    }
    #program {
        height: 1fr;
        color: #55555f;
        padding: 1 1 0 1;
        background: #101018;
    }
    #right {
        width: 1fr;
        height: 100%;
        background: #0d0d12;
        layout: vertical;
    }
    #instructions {
        height: 12;
        background: #101018;
        border-bottom: solid #26262e;
        padding: 0 1;
    }
    #memory {
        height: 1fr;
        background: #0d0d12;
        border-bottom: solid #26262e;
        padding: 0 1;
    }
    #memory:focus {
        background: #131320;
    }
    #output-view {
        height: 10;
        background: #101018;
        layout: vertical;
        padding: 0 1;
    }
    #output-content {
        height: 1fr;
        background: #101018;
        color: #d8d8d8;
    }
    #rx-input {
        height: 1;
        border: none;
        background: #0d0d12;
        color: #d8d8d8;
        padding: 0 1;
    }
    #rx-input:focus {
        background: #16162a;
    }
    #footer-bar {
        height: 2;
        background: #101018;
        border-top: solid #26262e;
        color: #d8d8d8;
    }
    LoadDialog Input { width: 50; }
    """

    BINDINGS = [
        Binding("space", "step_cycle", "Step cycle"),
        Binding("i", "step_instruction", "Step instruction"),
        Binding("f5", "toggle_run", "Run/Pause"),
        Binding("escape", "pause", "Pause"),
        Binding("r", "reset", "Reset"),
        Binding("l", "load", "Load binary"),
        Binding("e", "edit_byte", "Edit byte"),
        Binding("t", "toggle_follow", "Follow PC"),
        Binding("left", "memory_left", "Cursor left", priority=True),
        Binding("right", "memory_right", "Cursor right", priority=True),
        Binding("up", "memory_up", "Cursor up", priority=True),
        Binding("down", "memory_down", "Cursor down", priority=True),
        Binding("pageup", "page_up", "Page up", priority=True),
        Binding("pagedown", "page_down", "Page down", priority=True),
        Binding("home", "goto_program_start", "Program start", priority=True),
        Binding("end", "goto_program_end", "Program end", priority=True),
        Binding("q", "quit", "Quit"),
        Binding("plus", "speed_up", "Speed up", show=False),
        Binding("minus", "speed_down", "Speed down", show=False),
    ]

    def __init__(self, bin_path: Optional[str] = None, addr: int = DEFAULT_LOAD_ADDR, **kwargs):
        super().__init__(**kwargs)
        self.machine = Mos6502Machine()
        self.session = DebugSession(self.machine)
        self._bin_path = bin_path
        self._bin_addr = addr

    # -- layout ──────────────────────────────────────────────────────────────

    def compose(self) -> ComposeResult:
        yield HeaderBar(id="header-bar")
        yield Container(
            Horizontal(
                Vertical(
                    RegistersPanel(id="registers"),
                    ProgramPanel(id="program"),
                    id="left",
                ),
                Vertical(
                    InstructionsPanel(id="instructions"),
                    MemoryView(id="memory"),
                    id="right",
                ),
                id="mid-row",
            ),
            id="mid",
        )
        yield OutputView(id="output-view")
        yield FooterBar(id="footer-bar")

    # -- lifecycle ───────────────────────────────────────────────────────────

    def on_mount(self):
        if self._bin_path:
            try:
                self._load(self._bin_path, self._bin_addr)
            except Exception as exc:
                self.notify(str(exc), severity="error")

        self.set_interval(1 / 30, self._tick)
        try:
            self.query_one(MemoryView).focus()
        except Exception:
            pass
        if not self._bin_path:
            self.call_later(self.action_load)

    # -- run loop ────────────────────────────────────────────────────────────

    def _tick(self):
        s = self.session
        if s.running:
            cycles = max(1, int(s.speed / 30))
            s.step_cycles(cycles)
        s.drain_tx()
        if s.follow:
            s.cursor = s.effective_pc
        self._refresh_panels()

    def _refresh_panels(self):
        for widget in self.query(HeaderBar):
            widget.refresh()
        for widget in self.query(RegistersPanel):
            widget.refresh()
        for widget in self.query(ProgramPanel):
            widget.refresh()
        for widget in self.query(InstructionsPanel):
            widget.refresh()
        for widget in self.query(MemoryView):
            widget.refresh()
        for widget in self.query(OutputContent):
            widget.refresh()

    # -- actions ─────────────────────────────────────────────────────────────

    def action_step_cycle(self):
        s = self.session
        s.running = False
        s.step_cycle()
        self._after_step()

    def action_step_instruction(self):
        s = self.session
        s.running = False
        s.step_instruction()
        self._after_step()

    def _after_step(self):
        s = self.session
        s.drain_tx()
        if s.follow:
            s.cursor = s.effective_pc
        self._refresh_panels()

    def action_toggle_run(self):
        s = self.session
        s.running = not s.running
        s.log_event(f"run mode {'on' if s.running else 'off'} @ {s.speed} cyc/s")
        self._refresh_panels()

    def action_pause(self):
        self.session.running = False
        self._refresh_panels()

    def action_reset(self):
        self.session.reset()
        self._after_step()

    def action_load(self):
        s = self.session
        self.push_screen(
            LoadDialog(default_path=str(s.file or ""), default_addr=s.load_addr),
            self._load_result,
        )

    def action_edit_byte(self):
        s = self.session
        addr = s.effective_pc if s.follow else s.cursor
        self.push_screen(MemoryEditDialog(addr, s.get_byte(addr)), self._memory_write_result)

    def action_toggle_follow(self):
        s = self.session
        s.follow = not s.follow
        if not s.follow:
            s.cursor = s.effective_pc
        self._refresh_panels()

    def action_memory_left(self):
        self._move_cursor(-1)

    def action_memory_right(self):
        self._move_cursor(1)

    def action_memory_up(self):
        self._move_cursor(-16)

    def action_memory_down(self):
        self._move_cursor(16)

    def action_page_up(self):
        self._move_cursor(-256)

    def action_page_down(self):
        self._move_cursor(256)

    def action_goto_program_start(self):
        s = self.session
        s.follow = False
        s.cursor = s.load_addr if s.loaded_len else 0
        self._refresh_panels()

    def action_goto_program_end(self):
        s = self.session
        s.follow = False
        s.cursor = (s.load_addr + s.loaded_len - 1) if s.loaded_len else 0
        self._refresh_panels()

    def action_quit(self):
        self.exit()

    def action_speed_up(self):
        s = self.session
        s.speed = min(200_000, int(s.speed * 1.5))
        self._refresh_panels()

    def action_speed_down(self):
        s = self.session
        s.speed = max(10, int(s.speed / 1.5))
        self._refresh_panels()

    def _move_cursor(self, delta: int):
        s = self.session
        if s.follow:
            s.follow = False
        s.cursor = max(0, min(0xFFFF, s.cursor + delta))
        self._refresh_panels()

    # -- dialogs ────────────────────────────────────────────────────────────

    def _load_result(self, result):
        if result is None:
            return
        path, addr = result
        try:
            self._load(path, addr)
        except Exception as exc:
            self.notify(str(exc), severity="error")
        self._refresh_panels()

    def _memory_write_result(self, result):
        if result is None:
            return
        addr, data = result
        s = self.session
        s.write_bytes(addr, data)
        if not s.follow:
            s.cursor = (addr + len(data) - 1) & 0xFFFF
        if s.follow:
            s.cursor = s.effective_pc
        self._refresh_panels()

    def _load(self, path, addr):
        try:
            self.session.load_program(path, addr)
        except Exception as exc:
            self.notify(str(exc), severity="error")
            return
        try:
            self.query_one(MemoryView).focus()
        except Exception:
            pass
        self._refresh_panels()


# ---------------------------------------------------------------------------
# entry point
# ---------------------------------------------------------------------------


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="TUI debugger for the Verilated MOS 6502 SoC"
    )
    parser.add_argument("--bin", metavar="PATH", default=None,
                        help="binary program to load and debug")
    parser.add_argument("--addr", metavar="ADDR", default="0x0200",
                        help="load address (hex, default 0x0200)")
    return parser


def parse_addr(value: str) -> int:
    return parse_hex_addr(value)


def main(argv=None) -> int:
    parser = build_arg_parser()
    args = parser.parse_args(argv)
    try:
        addr = parse_addr(args.addr)
    except ValueError:
        parser.error(f"invalid --addr: {args.addr!r}")
    if not 0 <= addr <= 0xFFFF:
        parser.error("--addr out of range (0x0000-0xFFFF)")

    app = Mos6502DebuggerApp(bin_path=args.bin, addr=addr)
    app.run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
