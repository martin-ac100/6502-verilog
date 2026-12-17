//! MOS 6502 TUI debugger (Rust port of the Textual TUI).
//!
//! Usage:
//!   mos6502-tui [--bin PATH] [--addr 0x0200] [--lib PATH] [--headless] [--cycles N]
//!
//! `--bin demo` loads the built-in demo program (prints "HELLO, 6502!"
//! through the UART); omitting `--bin` in headless mode does the same.

use std::path::PathBuf;
use std::process::ExitCode;

use clap::Parser;
use crossterm::event::{self, Event, KeyCode, KeyEventKind, KeyModifiers};

use mos6502_tui::app::{self, Mode};
use mos6502_tui::demo;
use mos6502_tui::ffi;
use mos6502_tui::headless;
use mos6502_tui::session;
use mos6502_tui::ui;

#[derive(Parser)]
#[command(
    name = "mos6502-tui",
    version,
    about = "Modern TUI debugger for the Verilated MOS 6502 SoC",
    long_about = "Loads a raw binary into the Verilated MOS 6502 model, resets it, and gives a live\nview of registers, flags, memory, the current instruction, and the UART.\n\nKeys: space step cycle | i step instruction | f5 run/pause | +/- run speed |\n       j/k scroll memory | h/→ cursor left/right | e edit bytes | t RX type\n       (\\n \\r \\\\ escapes) | l load | r reset | q quit"
)]
struct Cli {
    /// Binary program to load and debug; "demo" selects the built-in
    /// HELLO, 6502! program
    #[arg(long, value_name = "PATH")]
    bin: Option<PathBuf>,

    /// Load address (hex, e.g. 0x0200)
    #[arg(long, default_value = "0x0200", value_name = "ADDR")]
    addr: String,

    /// Path to libmos6502.so (overrides MOSHZ_LIBRARY and the default location)
    #[arg(long, value_name = "PATH")]
    lib: Option<PathBuf>,

    /// Run headlessly: load, run N cycles, print state, and exit
    #[arg(long)]
    headless: bool,

    /// Number of cycles to run before printing state (headless mode)
    #[arg(long, default_value = "100", value_name = "N")]
    cycles: u32,
}

fn main() -> ExitCode {
    let cli = Cli::parse();

    let addr = match session::parse_hex_addr(&cli.addr) {
        Ok(a) => a,
        Err(e) => {
            eprintln!("error: invalid --addr: {e}");
            return ExitCode::FAILURE;
        }
    };

    if cli.headless {
        let cfg = headless::HeadlessConfig {
            bin: cli.bin,
            addr,
            cycles: cli.cycles,
            lib: cli.lib,
        };
        return match headless::run_headless(&cfg) {
            Ok(()) => ExitCode::SUCCESS,
            Err(e) => {
                eprintln!("error: {e}");
                ExitCode::FAILURE
            }
        };
    }

    match run_tui(cli.bin, addr, cli.lib) {
        Ok(()) => ExitCode::SUCCESS,
        Err(e) => {
            eprintln!("error: {e}");
            ExitCode::FAILURE
        }
    }
}

fn run_tui(bin: Option<PathBuf>, addr: u16, lib: Option<PathBuf>) -> Result<(), String> {
    use crossterm::execute;
    use crossterm::terminal::{
        disable_raw_mode, enable_raw_mode, EnterAlternateScreen, LeaveAlternateScreen,
    };

    let lib_path = ffi::resolve_library_path(lib.as_deref())?;
    let machine = ffi::Machine::load(&lib_path)?;

    let mut app = app::App::new(machine);

    // Load the program (if given); failures are surfaced in the UI instead
    // of aborting, so the user can fix the address or file from the TUI.
    if let Some(path) = &bin {
        let result = if demo::is_demo(path) {
            app.session.load_bytes_at(
                addr,
                &demo::demo_binary(),
                Some(PathBuf::from("demo")),
            )
        } else {
            app.session.load_program(path, addr)
        };
        if let Err(e) = result {
            app.last_error = Some(e);
        }
    }

    enable_raw_mode().map_err(|e| format!("failed to enable raw mode: {e}"))?;
    let mut stdout = std::io::stdout();
    execute!(stdout, EnterAlternateScreen).map_err(|e| format!("failed to enter alternate screen: {e}"))?;
    let mut terminal = ratatui::Terminal::new(ratatui::backend::CrosstermBackend::new(stdout))
        .map_err(|e| format!("failed to create terminal: {e}"))?;

    let result = tui_loop(&mut terminal, app);

    disable_raw_mode().ok();
    let mut stdout = std::io::stdout();
    execute!(stdout, LeaveAlternateScreen).ok();

    result
}

fn tui_loop(
    terminal: &mut ratatui::Terminal<ratatui::backend::CrosstermBackend<std::io::Stdout>>,
    mut app: app::App,
) -> Result<(), String> {
    loop {
        terminal.draw(|frame| ui::render(frame, &app))
            .map_err(|e| format!("draw failed: {e}"))?;

        if event::poll(std::time::Duration::from_millis(16))
            .map_err(|e| format!("event poll failed: {e}"))?
        {
            if let Event::Key(key) = event::read().map_err(|e| format!("event read failed: {e}"))? {
                if key.kind == KeyEventKind::Release {
                    continue;
                }
                let handled = match &app.mode {
                    Mode::Normal => handle_normal(&mut app, key.code, key.modifiers),
                    Mode::Edit { .. } | Mode::Load { .. } | Mode::Rx { .. }
                    | Mode::Memory { .. } => {
                        handle_modal(&mut app, key.code, key.modifiers)
                    }
                };
                if !handled {
                    return Ok(());
                }
            }
        }

        // Run loop: step cycles while running.
        if app.running() {
            app.run_once();
        }
    }
}

/// Normal-mode key handling. Returns false when the app should quit.
fn handle_normal(app: &mut app::App, code: KeyCode, mods: KeyModifiers) -> bool {
    if mods.contains(KeyModifiers::CONTROL) && matches!(code, KeyCode::Char('c')) {
        return false;
    }
    match code {
        KeyCode::Char('q') => return false,
        KeyCode::Char(' ') => app.step_cycle(),
        KeyCode::Char('i') => {
            app.step_instruction();
        }
        KeyCode::F(5) => app.toggle_run(),
        KeyCode::Esc => {
            app.pause();
        }
        KeyCode::Char('r') => app.reset(),
        KeyCode::Char('m') => app.open_memory(),
        KeyCode::Char('l') => app.open_load(),
        KeyCode::Char('e') => app.open_edit(),
        KeyCode::Char('t') => app.open_rx(),
        KeyCode::Char('f') => app.toggle_follow(),
        KeyCode::Char('+') | KeyCode::Char('=') => app.speed_up(),
        KeyCode::Char('-') => app.speed_down(),
        KeyCode::Char('j') | KeyCode::Down => app.scroll_memory(1),
        KeyCode::Char('k') | KeyCode::Up => app.scroll_memory(-1),
        KeyCode::Char('h') | KeyCode::Left => app.cursor_move(-1, 0),
        KeyCode::Right => app.cursor_move(1, 0),
        _ => {}
    }
    true
}

/// Modal-mode (Edit / Load / Rx) key handling. Returns false to quit.
fn handle_modal(app: &mut app::App, code: KeyCode, _mods: KeyModifiers) -> bool {
    match code {
        KeyCode::Esc => {
            app.close_modal();
        }
        KeyCode::Enter => match &app.mode {
            Mode::Edit { .. } => app.commit_edit(),
            Mode::Load { .. } => app.commit_load(),
            Mode::Rx { .. } => app.commit_rx(),
            Mode::Memory { .. } => app.commit_memory(),
            Mode::Normal => {}
        },
        KeyCode::Backspace | KeyCode::Delete => app.backspace(),
        KeyCode::Char(c) => match &app.mode {
            Mode::Edit { .. } => app.edit_input(c),
            Mode::Load { .. } => app.load_input(c),
            Mode::Rx { .. } => app.rx_input(c),
            Mode::Memory { .. } => app.memory_input(c),
            Mode::Normal => {}
        },
        _ => {}
    }
    true
}
