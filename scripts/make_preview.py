#!/usr/bin/env python3
"""Render a preview.rs frame dump as a PNG.

Usage:
    python3 scripts/make_preview.py <frame.txt> <out.png> [--scale 2] [--font-size 15]

The frame dump is produced by:
    cargo run --example preview -- demo /tmp/frame.txt 110 34 23
(a real binary path works too, e.g. -- my_program.bin)

Requires Pillow (`pip install pillow`). Renders the frame at 1:1 cell size
(crisp glyphs), then upscales with Lanczos when --scale > 1.

"""
import argparse
import sys
from PIL import Image, ImageDraw, ImageFont

FONT_REG = "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf"
FONT_BOLD = "/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf"


def parse_frame(path):
    with open(path) as f:
        lines = f.read().splitlines()
    if not lines:
        raise ValueError("empty frame file")
    head = lines[0].split()
    assert head[0] == "size", f"unexpected header: {lines[0]}"
    w, h = int(head[1]), int(head[2])
    cells = {}
    for line in lines[1:]:
        parts = line.split(" ", 3)
        if len(parts) < 4:
            continue
        x, y, sym = int(parts[0]), int(parts[1]), parts[2]
        meta = parts[3].split()
        if len(meta) != 3:
            continue
        fg, bg, bold = meta
        cells[(x, y)] = (sym, fg, bg, bold == "1")
    return w, h, cells


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("frame")
    ap.add_argument("out")
    ap.add_argument("--scale", type=int, default=2)
    ap.add_argument("--font-size", type=int, default=15)
    args = ap.parse_args()

    w, h, cells = parse_frame(args.frame)

    font_reg = ImageFont.truetype(FONT_REG, args.font_size)
    font_bold = ImageFont.truetype(FONT_BOLD, args.font_size)

    # Cell geometry: DejaVu Mono advance is ~0.602 em; measure it.
    cw = int(font_reg.getbbox("M")[2])  # advance of 'M'
    ch = int(round(args.font_size * 1.32))

    # Render at 1:1 (crisp 1-cell glyphs), then upscale the whole image with
    # a high-quality resample so the cells stay sharp at any size.
    scale = args.scale
    img = Image.new("RGB", (w * cw, h * ch), (13, 13, 18))
    draw = ImageDraw.Draw(img)

    for (x, y), (sym, fg, bg, bold) in cells.items():
        px, py = x * cw, y * ch
        if bg != "#000000":
            draw.rectangle(
                [px, py, px + cw - 1, py + ch - 1],
                fill=(int(bg[1:3], 16), int(bg[3:5], 16), int(bg[5:7], 16)),
            )
        if sym.strip():
            color = (int(fg[1:3], 16), int(fg[3:5], 16), int(fg[5:7], 16))
            font = font_bold if bold else font_reg
            draw.text(
                (px + cw / 2, py + ch / 2),
                sym,
                font=font,
                anchor="mm",
                fill=color,
            )

    if scale != 1:
        img = img.resize((w * cw * scale, h * ch * scale), Image.LANCZOS)

    img.save(args.out)
    print(f"wrote {args.out} ({img.width}x{img.height})")


if __name__ == "__main__":
    sys.exit(main())
