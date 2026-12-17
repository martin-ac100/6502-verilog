//! Integration tests that drive the real Verilated model (`libmos6502.so`).
//!
//! The machine library is only available when the sim has been built
//! (`cd sim && make`); when it is absent, every test skips itself instead
//! of failing, so `cargo test` stays green on a fresh checkout.

use std::path::{Path, PathBuf};

use mos6502_tui::ffi::Machine;
use mos6502_tui::session::{DebugSession, DEFAULT_LOAD_ADDR};

/// Same program as the Python session tests:
/// LDA #$48 ; STA $8001 ; LDA #$42 ; STA $0300 ; LDA #$07 ; ADC $0300
/// STA $0301 ; JMP $0200
const DEMO: &[u8] = &[
    0xA9, 0x48,       // LDA #'H'
    0x8D, 0x01, 0x80, // STA $8001
    0xA9, 0x42,       // LDA #$42
    0x8D, 0x00, 0x03, // STA $0300
    0xA9, 0x07,       // LDA #$07
    0x6D, 0x00, 0x03, // ADC $0300
    0x8D, 0x01, 0x03, // STA $0301
    0x4C, 0x00, 0x02, // JMP $0200
];

fn machine_or_skip() -> Option<Machine> {
    let path = match mos6502_tui::ffi::resolve_library_path(None) {
        Ok(p) => p,
        Err(e) => {
            eprintln!("skipping: {e}");
            return None;
        }
    };
    match Machine::load(&path) {
        Ok(m) => Some(m),
        Err(e) => {
            eprintln!("skipping: {e}");
            None
        }
    }
}

fn temp_bin(dir_path: &Path, name: &str, bytes: &[u8]) -> PathBuf {
    let p = dir_path.join(name);
    std::fs::write(&p, bytes).unwrap();
    p
}

/// Load a demo session; None means "lib unavailable" (test skips).
fn demo_session(dir: &Path) -> Option<DebugSession> {
    let machine = machine_or_skip()?;
    let bin = temp_bin(dir, "demo.bin", DEMO);
    let mut s = DebugSession::new(machine);
    s.load_program(&bin, 0x0200).expect("demo program should load");
    Some(s)
}

#[test]
fn load_program_sets_region_and_vector() {
    let tmp = tempfile::tempdir().unwrap();
    let Some(s) = demo_session(tmp.path()) else { return };

    assert_eq!(s.loaded_len, DEMO.len());
    assert_eq!(s.load_addr, 0x0200);
    assert_eq!(s.get_byte(0xFFFC), 0x00);
    assert_eq!(s.get_byte(0xFFFD), 0x02);
    assert_eq!(s.state().pc, 0x0000); // machine is in reset state
    assert!(s.in_program_region(0x0200));
    assert!(s.in_program_region(0x0214));
    assert!(!s.in_program_region(0x0500));
}

#[test]
fn step_instruction_advances_pc() {
    let tmp = tempfile::tempdir().unwrap();
    let Some(mut s) = demo_session(tmp.path()) else { return };

    assert!(s.step_instruction(100)); // vector fetch
    assert_eq!(s.state().pc, 0x0200);
    s.step_instruction(100); // LDA #$48
    assert_eq!(s.state().pc, 0x0202);
    assert_eq!(s.state().a, 0x48);
    let inst = s.current_instruction().unwrap();
    assert!(inst.text.starts_with("STA"), "expected STA, got {}", inst.text);
}

#[test]
fn uart_tx_drained_after_sta() {
    let tmp = tempfile::tempdir().unwrap();
    let Some(mut s) = demo_session(tmp.path()) else { return };

    for _ in 0..3 {
        s.step_instruction(100); // vector + LDA + STA $8001
    }
    assert_eq!(s.drain_tx(512), b"H");
    assert_eq!(s.tx_total, 1);
}

#[test]
fn registers_advance_through_program() {
    let tmp = tempfile::tempdir().unwrap();
    let Some(mut s) = demo_session(tmp.path()) else { return };

    for _ in 0..8 {
        s.step_instruction(100);
    }
    let st = s.state();
    assert_eq!(st.a, 0x49); // 0x42 + 0x07
    assert_eq!(s.get_byte(0x0300), 0x42);
    assert_eq!(s.get_byte(0x0301), 0x49);
}

#[test]
fn inject_rx_accepted() {
    let tmp = tempfile::tempdir().unwrap();
    let Some(mut s) = demo_session(tmp.path()) else { return };
    assert_eq!(s.inject_rx(b"X"), 1);
}

#[test]
fn load_rejects_mmio_region() {
    let Some(machine) = machine_or_skip() else { return };
    let tmp = tempfile::tempdir().unwrap();
    let bin = temp_bin(tmp.path(), "demo.bin", DEMO);
    let mut s = DebugSession::new(machine);
    assert!(s.load_program(&bin, 0x8000).is_err());
}

#[test]
fn load_rejects_empty_file() {
    let Some(machine) = machine_or_skip() else { return };
    let tmp = tempfile::tempdir().unwrap();
    let p = temp_bin(tmp.path(), "empty.bin", b"");
    let mut s = DebugSession::new(machine);
    assert!(s.load_program(&p, 0x0200).is_err());
}

#[test]
fn load_rejects_overflow() {
    let Some(machine) = machine_or_skip() else { return };
    let tmp = tempfile::tempdir().unwrap();
    let p = temp_bin(tmp.path(), "big.bin", &vec![0x00u8; 0x101]);
    let mut s = DebugSession::new(machine);
    assert!(s.load_program(&p, 0xFF00).is_err());
}

#[test]
fn load_rejects_missing_file() {
    let Some(machine) = machine_or_skip() else { return };
    let tmp = tempfile::tempdir().unwrap();
    let mut s = DebugSession::new(machine);
    assert!(s.load_program(tmp.path().join("nope.bin").as_path(), 0x0200).is_err());
}

#[test]
fn reset_keeps_memory() {
    let tmp = tempfile::tempdir().unwrap();
    let Some(mut s) = demo_session(tmp.path()) else { return };

    s.machine.write_mem(0x0400, 0x55);
    s.step_instruction(100);
    s.reset();
    assert_eq!(s.get_byte(0x0400), 0x55);
    assert_eq!(s.state().pc, 0x0000);
}

#[test]
fn listing_rows_start_at_current() {
    let tmp = tempfile::tempdir().unwrap();
    let Some(mut s) = demo_session(tmp.path()) else { return };

    s.step_instruction(100);
    s.step_instruction(100);
    let inst = s.current_instruction().unwrap();
    let rows = s.listing_rows(6);
    assert!(!rows.is_empty());
    assert_eq!(rows[0].addr, inst.addr);
    assert_eq!(rows.len(), 6);
}

#[test]
fn write_bytes_writes_consecutively() {
    let tmp = tempfile::tempdir().unwrap();
    let Some(mut s) = demo_session(tmp.path()) else { return };

    s.write_bytes(0x0300, &[0xDE, 0xAD, 0xBE, 0xEF]);
    assert_eq!(s.get_byte(0x0300), 0xDE);
    assert_eq!(s.get_byte(0x0301), 0xAD);
    assert_eq!(s.get_byte(0x0302), 0xBE);
    assert_eq!(s.get_byte(0x0303), 0xEF);
    assert!(s.log.iter().any(|line| line.contains("wrote 4 B @ $0300")));
}

#[test]
fn write_bytes_wraps_around_64k() {
    let tmp = tempfile::tempdir().unwrap();
    let Some(mut s) = demo_session(tmp.path()) else { return };

    s.write_bytes(0xFFFE, &[0x11, 0x22]);
    assert_eq!(s.get_byte(0xFFFE), 0x11);
    assert_eq!(s.get_byte(0xFFFF), 0x22);
}

#[test]
fn reset_vector_reset_and_step_from_scratch() {
    let tmp = tempfile::tempdir().unwrap();
    let Some(mut s) = demo_session(tmp.path()) else { return };

    // The machine is already in reset state; after one instruction step
    // the reset vector fetch completes and PC lands on the load address.
    // reset vector $FFFC/$FFFD = $0200 (lo, hi)
    assert_eq!(s.get_byte(0xFFFC), 0x00);
    assert_eq!(s.get_byte(0xFFFD), 0x02);
    assert!(s.step_instruction(100));
    assert_eq!(s.state().pc, 0x0200);
    assert!(s.current_instruction().is_some());
}

#[test]
fn interactive_step_drains_and_renders_demo_tx() {
    let Some(machine) = machine_or_skip() else { return };
    let mut app = mos6502_tui::app::App::new(machine);
    assert!(app
        .session
        .load_bytes_at(0x0200, &mos6502_tui::demo::demo_binary(), Some(PathBuf::from("demo")))
        .is_ok());

    // Press "i" — the same call the TUI's Normal-mode key handler makes.
    // Walk until the full message has drained through the UART (12 bytes).
    for _ in 0..200 {
        assert!(app.step_instruction());
        if app.session.tx_history.len() >= 12 {
            break;
        }
    }
    assert_eq!(
        String::from_utf8(app.session.tx_history.clone()).unwrap(),
        "HELLO, 6502!",
        "interactive stepping should drain the whole message"
    );
    assert_eq!(app.session.tx_total, 12);

    // Render the frame the live TUI would show and check the message is visible.
    let backend = ratatui::backend::TestBackend::new(110, 34);
    let mut terminal = ratatui::Terminal::new(backend).unwrap();
    terminal
        .draw(|frame| mos6502_tui::ui::render(frame, &app))
        .unwrap();
    let buffer = terminal.backend().buffer();
    let mut text = String::new();
    for y in 0..34 {
        for x in 0..110 {
            text.push_str(buffer.cell((x, y)).unwrap().symbol());
        }
    }
    assert!(text.contains("HELLO, 6502!"), "rendered frame should show the message, got: {text:?}");
    assert!(text.contains("demo"), "rendered frame should show the demo file name, got: {text:?}");
}

#[test]
fn memory_modal_jumps_view_to_address() {
    let Some(machine) = machine_or_skip() else { return };
    let mut app = mos6502_tui::app::App::new(machine);
    assert!(app
        .session
        .load_bytes_at(0x0200, &mos6502_tui::demo::demo_binary(), Some(PathBuf::from("demo")))
        .is_ok());
    assert!(app.follow, "fresh load should follow the PC");

    // Press "m", type an address, Enter — the same calls the TUI makes.
    app.open_memory();
    for c in "$0300".chars() {
        app.memory_input(c);
    }
    assert!(matches!(app.mode, mos6502_tui::app::Mode::Memory { .. }));
    app.commit_memory();

    assert!(!app.follow, "jumping to an address must disable follow-PC");
    assert_eq!(app.mem_scroll, 0x0300);
    assert_eq!(app.session.cursor, 0x0300);
    assert_eq!(app.last_error, None);

    // The view lists memory starting at the given address.
    let rows = app.memory_view(4);
    assert_eq!(rows.first().map(|(a, _)| *a), Some(0x0300));
    // Bytes from $0300 are fetched, not from the reset address.
    let msg: Vec<u8> = rows.first().expect("row").1.clone();
    assert_eq!(&msg[0..4], b"HELL");

    // The events bar records the dump action.
    let last = app.session.log.back().cloned().unwrap_or_default();
    assert!(last.contains("memory dump from $0300"), "got: {last:?}");

    // Render the frame the live TUI would show: title says where the view starts.
    let backend = ratatui::backend::TestBackend::new(110, 34);
    let mut terminal = ratatui::Terminal::new(backend).unwrap();
    terminal
        .draw(|frame| mos6502_tui::ui::render(frame, &app))
        .unwrap();
    let mut text = String::new();
    for y in 0..34 {
        for x in 0..110 {
            text.push_str(terminal.backend().buffer().cell((x, y)).unwrap().symbol());
        }
    }
    assert!(text.contains("MEMORY (from $0300"), "got: {text:?}");

    // Frame shows the modal line while the dialog is open.
    app.open_memory();
    app.memory_input('$');
    app.memory_input('0');
    terminal
        .draw(|frame| mos6502_tui::ui::render(frame, &app))
        .unwrap();
    let mut modal_text = String::new();
    for y in 0..34 {
        for x in 0..110 {
            modal_text.push_str(terminal.backend().buffer().cell((x, y)).unwrap().symbol());
        }
    }
    assert!(modal_text.contains("MEM"), "got: {modal_text:?}");
    app.close_modal();

    // Invalid addresses surface an error instead of yanking the view.
    app.open_memory();
    for c in "xyz".chars() {
        app.memory_input(c);
    }
    app.commit_memory();
    assert!(app.last_error.is_some());

    // Scrolling (j/k) keeps the view where the user asked for it.
    app.open_memory();
    for c in "$0400".chars() {
        app.memory_input(c);
    }
    app.commit_memory();
    assert_eq!(app.mem_scroll, 0x0400);
    app.scroll_memory(1);
    assert_eq!(app.mem_scroll, 0x0410);
}

#[test]
fn headless_runs_and_prints() {
    let tmp = tempfile::tempdir().unwrap();
    let bin = temp_bin(tmp.path(), "demo.bin", DEMO);
    let cfg = mos6502_tui::headless::HeadlessConfig {
        bin: Some(bin.clone()),
        addr: DEFAULT_LOAD_ADDR,
        cycles: 30,
        lib: None,
    };
    if resolve_or_skip_headless(&cfg).is_none() {
        return; // lib missing; nothing to run
    }
    mos6502_tui::headless::run_headless(&cfg).unwrap();
}

fn resolve_or_skip_headless(cfg: &mos6502_tui::headless::HeadlessConfig) -> Option<()> {
    match mos6502_tui::ffi::resolve_library_path(cfg.lib.as_deref()) {
        Ok(_) => Some(()),
        Err(e) => {
            eprintln!("skipping: {e}");
            None
        }
    }
}

#[test]
fn lda_abs_y_loads_indexed_byte_and_sets_flags() {
    let Some(mut machine) = machine_or_skip() else { return };

    // LDY #$03 ; LDA $2000,Y ; mem[$2003] = 0x7E → A = 0x7E
    machine.write_mem(0x2003, 0x7E);
    let prog = [0xA0, 0x03, 0xB9, 0x00, 0x20];
    machine.load_bytes(0x0200, &prog);
    machine.write_mem(0xFFFC, 0x00);
    machine.write_mem(0xFFFD, 0x02);
    machine.reset(8);
    machine.run_cycles(10);
    let st = machine.get_state();
    assert_eq!(st.a, 0x7E, "LDA abs,Y must load mem[$2000+Y]");
    assert_eq!(st.y, 0x03);

    // flags: 0xB2 sets N, clears Z
    let Some(mut machine) = machine_or_skip() else { return };
    machine.write_mem(0x2000, 0xB2);
    machine.load_bytes(0x0200, &[0xA0, 0x00, 0xB9, 0x00, 0x20]);
    machine.write_mem(0xFFFC, 0x00);
    machine.write_mem(0xFFFD, 0x02);
    machine.reset(8);
    machine.run_cycles(10);
    let st = machine.get_state();
    assert_eq!(st.a, 0xB2);
    assert!(st.p & 0x80 != 0, "N must be set for 0xB2");
    assert!(st.p & 0x02 == 0, "Z must be clear");

    // 16-bit wrap: $FFFF + $01 wraps to $0000
    let Some(mut machine) = machine_or_skip() else { return };
    machine.write_mem(0x0000, 0x55);
    machine.load_bytes(0x0200, &[0xA0, 0x01, 0xB9, 0xFF, 0xFF]);
    machine.write_mem(0xFFFC, 0x00);
    machine.write_mem(0xFFFD, 0x02);
    machine.reset(8);
    machine.run_cycles(10);
    assert_eq!(machine.get_state().a, 0x55, "16-bit wrap must work");
}

#[test]
fn memory_scroll_reaches_top_vectors() {
    let Some(machine) = machine_or_skip() else { return };
    let mut app = mos6502_tui::app::App::new(machine);
    // Scroll far past the end: the view must clamp at $FFF0 (the last full
    // row, $FFF0-$FFFF, holds the reset/NMI/IRQ vectors) — not $FFEF.
    for _ in 0..5000 {
        app.scroll_memory(1);
    }
    assert_eq!(app.mem_scroll, 0xFFF0);
    assert_eq!(app.session.cursor, 0xFFF0);

    // The view stops at $FFFF instead of wrapping around to $0000: only
    // one row ($FFF0) fits between the clamp and the end of memory.
    let rows = app.memory_view(3);
    assert_eq!(rows.len(), 1);
    assert_eq!(rows[0].0, 0xFFF0);
    assert_eq!(rows[0].1.len(), 16);
}

#[test]
fn cursor_at_top_keeps_scroll_within_bounds() {
    let Some(machine) = machine_or_skip() else { return };
    let mut app = mos6502_tui::app::App::new(machine);
    app.session.cursor = 0xFFFF;
    app.cursor_move(0, 0);
    assert_eq!(app.session.cursor, 0xFFFF, "cursor may sit on the last byte");
    assert_eq!(app.mem_scroll, 0xFFF0, "scroll clamps so the top row stays visible");
    app.cursor_move(-1, 0);
    assert_eq!(app.session.cursor, 0xFFFE);
}

#[test]
fn speed_up_and_down_cycle_the_ladder() {
    let Some(machine) = machine_or_skip() else { return };
    let mut app = mos6502_tui::app::App::new(machine);
    assert_eq!(app.run_cycles, 2, "initial speed is on the ladder");
    for expected in [8u32, 32, 128, 512, 2048, 1] {
        app.speed_up();
        assert_eq!(app.run_cycles, expected);
    }
    app.speed_down();
    assert_eq!(app.run_cycles, 2048, "down from the bottom wraps to the top");
    app.speed_down();
    assert_eq!(app.run_cycles, 512);
}

#[test]
fn commit_rx_escapes_reach_the_cpu() {
    let Some(machine) = machine_or_skip() else { return };
    let mut app = mos6502_tui::app::App::new(machine);
    // LDA $8002 (pop RX) ; STA $0301 ; LDA $8002 ; STA $0302 ; NOP NOP NOP
    // ($8000 is the UART status register, $8002 pops the RX queue.)
    let prog: &[u8] = &[
        0xAD, 0x02, 0x80,
        0x8D, 0x01, 0x03,
        0xAD, 0x02, 0x80,
        0x8D, 0x02, 0x03,
        0xEA, 0xEA, 0xEA,
    ];
    assert!(app
        .session
        .load_bytes_at(0x0200, prog, Some(PathBuf::from("rx")))
        .is_ok());

    // Type \r and Enter: the RX modal must inject CR (0x0D), not the two
    // literal characters.
    app.open_rx();
    app.rx_input('\\');
    app.rx_input('r');
    app.commit_rx();
    assert!(matches!(app.mode, mos6502_tui::app::Mode::Normal));
    assert_eq!(app.last_error, None);

    // Type \\ and Enter: injects a single literal backslash (0x5C).
    app.open_rx();
    app.rx_input('\\');
    app.rx_input('\\');
    app.commit_rx();

    // Vector fetch + four instructions: the first LDA pops 0x0D, the
    // second pops 0x5C, and the STA pair stores them.
    for _ in 0..5 {
        assert!(app.step_instruction());
    }
    assert_eq!(app.session.get_byte(0x0301), 0x0D, "\\r must inject CR");
    assert_eq!(app.session.get_byte(0x0302), 0x5C, "\\\\ must inject a backslash");
}
