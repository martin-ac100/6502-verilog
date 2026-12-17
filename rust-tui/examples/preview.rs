//! Renders the TUI headlessly with ratatui's TestBackend and dumps the
//! frame to a simple text file (one line per cell). Pair it with
//! `scripts/make_preview.py` to get a PNG preview of the debugger:
//!
//!   cargo run --example preview -- demo /tmp/frame.txt 110 34 23
//!   python3 scripts/make_preview.py /tmp/frame.txt /tmp/preview.png
//!
//! Usage:
//!   cargo run --example preview -- <bin|demo> <out.txt> [W=110] [H=34] [steps=14]
//!
//! `<bin>` is loaded at 0x0200 and the machine runs `steps` instructions
//! before the frame is rendered, so the picture shows mid-execution state.
//! Pass `demo` instead of a path to run the built-in demo program (a little
//! loop that prints "HELLO, 6502!" one byte at a time) — nothing is loaded
//! from the filesystem.

use std::process::ExitCode;

use mos6502_tui::app::App;
use mos6502_tui::demo;
use mos6502_tui::ffi;
use mos6502_tui::ui;
use ratatui::backend::TestBackend;
use ratatui::Terminal;

fn main() -> ExitCode {
    let mut args = std::env::args().skip(1);
    let bin = match args.next() {
        Some(b) => b,
        None => {
            eprintln!("usage: preview <bin|demo> <out.txt> [W=110] [H=34] [steps=14]");
            return ExitCode::FAILURE;
        }
    };
    let out = match args.next() {
        Some(o) => o,
        None => {
            eprintln!("usage: preview <bin|demo> <out.txt> [W=110] [H=34] [steps=14]");
            return ExitCode::FAILURE;
        }
    };
    let w: u16 = args.next().as_deref().unwrap_or("110").parse().unwrap_or_else(|_| {
        eprintln!("bad width");
        std::process::exit(1)
    });
    let h: u16 = args.next().as_deref().unwrap_or("34").parse().unwrap_or_else(|_| {
        eprintln!("bad height");
        std::process::exit(1)
    });
    let steps: usize = args.next().as_deref().unwrap_or("14").parse().unwrap_or_else(|_| {
        eprintln!("bad steps");
        std::process::exit(1)
    });

    let lib = match ffi::resolve_library_path(None) {
        Ok(p) => p,
        Err(e) => {
            eprintln!("error: {e}");
            return ExitCode::FAILURE;
        }
    };
    let machine = match ffi::Machine::load(&lib) {
        Ok(m) => m,
        Err(e) => {
            eprintln!("error: {e}");
            return ExitCode::FAILURE;
        }
    };

    let mut app = App::new(machine);
    if demo::is_demo(std::path::Path::new(&bin)) {
        if let Err(e) = app.session.load_bytes_at(
            0x0200,
            &demo::demo_binary(),
            Some(std::path::PathBuf::from("demo")),
        ) {
            eprintln!("error: {e}");
            return ExitCode::FAILURE;
        }
    } else if let Err(e) = app.session.load_program(std::path::Path::new(&bin), 0x0200) {
        eprintln!("error: {e}");
        return ExitCode::FAILURE;
    }

    for _ in 0..steps {
        app.step_instruction();
    }

    let backend = TestBackend::new(w, h);
    let mut terminal = match Terminal::new(backend) {
        Ok(t) => t,
        Err(e) => {
            eprintln!("error: {e}");
            return ExitCode::FAILURE;
        }
    };
    if let Err(e) = terminal.draw(|frame| ui::render(frame, &app)) {
        eprintln!("error: {e}");
        return ExitCode::FAILURE;
    }

    // Dump the buffer as text: one line per cell, whitespace-separated.
    let buffer = terminal.backend().buffer();
    let mut out_buf = String::from("size ");
    use std::fmt::Write;
    let _ = write!(out_buf, "{w} {h}\n");
    for y in 0..h {
        for x in 0..w {
            let cell = buffer.cell((x, y)).unwrap();
            let fg = color_hex(&cell.fg);
            let bg = color_hex(&cell.bg);
            let bold = if cell.modifier.intersects(ratatui::style::Modifier::BOLD) { 1 } else { 0 };
            let sym = cell.symbol();
            // one space per symbol; no tabs in output
            let _ = writeln!(out_buf, "{x} {y} {} {fg} {bg} {bold}", sym.replace(' ', ""));
        }
    }

    if let Err(e) = std::fs::write(&out, out_buf) {
        eprintln!("error: {e}");
        return ExitCode::FAILURE;
    }
    ExitCode::SUCCESS
}

fn color_hex(color: &ratatui::style::Color) -> String {
    use ratatui::style::Color;
    match color {
        Color::Rgb(r, g, b) => format!("#{r:02X}{g:02X}{b:02X}"),
        Color::Black => "#000000".into(),
        Color::Red => "#FF5555".into(),
        Color::Green => "#55FF55".into(),
        Color::Yellow => "#FFFF55".into(),
        Color::Blue => "#5555FF".into(),
        Color::Magenta => "#FF55FF".into(),
        Color::Cyan => "#55FFFF".into(),
        Color::Gray => "#FFFFFF".into(),
        Color::DarkGray => "#555555".into(),
        Color::LightRed => "#FF8080".into(),
        Color::LightGreen => "#80FF80".into(),
        Color::LightYellow => "#FFFF80".into(),
        Color::LightBlue => "#8080FF".into(),
        Color::LightMagenta => "#FF80FF".into(),
        Color::LightCyan => "#80FFFF".into(),
        Color::White => "#FFFFFF".into(),
        Color::Reset => "#000000".into(),
        Color::Indexed(_) => "#000000".into(),
    }
}
