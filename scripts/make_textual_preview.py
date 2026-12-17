#!/usr/bin/env python3
"""Render the Textual TUI headlessly as a PNG screenshot.

Usage:
    python3 scripts/make_textual_preview.py <out.png> [--steps 23] [--scale 2]

Boots `Mos6502DebuggerApp` with the built-in demo program (the same
"HELLO, 6502!" UART loop as rust-tui's demo.rs), steps `--steps`
instructions so the frame shows mid-execution state, exports the app via
Textual's `save_screenshot` (SVG), and rasterizes the SVG to PNG with
cairosvg.

Requires the project venv (textual) plus `pip install cairosvg` for the
rasterization step.
"""

import argparse
import asyncio
import sys
import tempfile
from pathlib import Path

# Allow running from anywhere: make the repo root importable (for `tui`).
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

# Same image as rust-tui/src/demo.rs::demo_binary — program + NOP padding
# up to file offset 0x0100 (absolute $0300) + the message.
DEMO_PROGRAM = bytes([
    0xA0, 0x00,       # LDY #$00
    0xB9, 0x00, 0x03, # LDA $0300,Y
    0x8D, 0x01, 0x80, # STA $8001  (UART TX data)
    0xC8,             # INY
    0xC0, 0x0C,       # CPY #$0C   (message length)
    0xD0, 0xF5,       # BNE $0202
    0x4C, 0x0D, 0x02, # JMP $020D  (spin once the message is out)
])
DEMO_MESSAGE = b"HELLO, 6502!"


def demo_image() -> bytes:
    image = bytearray(DEMO_PROGRAM)
    image.extend(b"\xEA" * (0x0100 - len(image)))  # NOP padding up to the message
    image.extend(DEMO_MESSAGE)
    return bytes(image)


async def render_svg(steps: int, svg_path: Path) -> None:
    from tui.app import Mos6502DebuggerApp

    with tempfile.TemporaryDirectory() as td:
        bin_path = str(Path(td) / "demo.bin")
        Path(bin_path).write_bytes(demo_image())
        app = Mos6502DebuggerApp(bin_path=bin_path, addr=0x0200)
        async with app.run_test(size=(110, 34)) as pilot:
            await pilot.pause()
            for _ in range(steps):
                await pilot.press("i")
                await pilot.pause()
            app.save_screenshot(filename=svg_path.name, path=str(svg_path.parent))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("out", help="output PNG path")
    ap.add_argument("--steps", type=int, default=23,
                    help="instruction steps before the frame is captured")
    ap.add_argument("--scale", type=float, default=2.0,
                    help="PNG rasterization scale")
    args = ap.parse_args()

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    svg_path = out.with_suffix(".svg")

    asyncio.run(render_svg(args.steps, svg_path))

    import cairosvg
    cairosvg.svg2png(url=str(svg_path), write_to=str(out), scale=args.scale)
    svg_path.unlink()  # intermediate artifact; the PNG is what we keep
    print(f"wrote {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
