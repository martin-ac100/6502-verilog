//! Headless debug mode: load a program, run N cycles, print the state.
//!
//! Useful for smoke tests and CI; also doubles as a minimal "run" for
//! programs without opening a terminal.

use std::path::PathBuf;

use crate::demo;
use crate::ffi::{resolve_library_path, Machine};
use crate::session::DebugSession;

fn load_demo(session: &mut DebugSession, addr: u16) -> Result<(), String> {
    session.load_bytes_at(addr, &demo::demo_binary(), Some(PathBuf::from("demo")))
}

pub struct HeadlessConfig {
    pub bin: Option<PathBuf>,
    pub addr: u16,
    pub cycles: u32,
    pub lib: Option<PathBuf>,
}

/// Run `cfg.cycles` cycles and print registers, flags and TX bytes.
pub fn run_headless(cfg: &HeadlessConfig) -> Result<(), String> {
    let lib_path = resolve_library_path(cfg.lib.as_deref())?;
    let machine = Machine::load(&lib_path)?;
    let mut session = DebugSession::new(machine);

    match &cfg.bin {
        Some(path) if demo::is_demo(path) => load_demo(&mut session, cfg.addr)?,
        Some(path) => session.load_program(path, cfg.addr)?,
        None => load_demo(&mut session, cfg.addr)?,
    }

    session.step_cycles(cfg.cycles);
    let drained = session.drain_tx(4096);

    let st = session.state();
    let dbg = session.debug();
    let pc = session.effective_pc();
    println!("=== MOS 6502 headless run ===");
    println!("lib     : {}", lib_path.display());
    println!("program : {}", session.file.as_ref().map(|p| p.display().to_string()).unwrap_or_else(|| "(built-in demo)".to_string()));
    println!("addr    : ${:04X}", session.load_addr);
    println!("cycles  : {}", cfg.cycles);
    println!();
    println!("--- registers ---");
    println!("  PC = ${pc:04X}");
    println!("  A  = ${:02X}  ({})", st.a, st.a);
    println!("  X  = ${:02X}  ({})", st.x, st.x);
    println!("  Y  = ${:02X}  ({})", st.y, st.y);
    println!("  SP = ${:02X}", st.sp);
    println!("  P  = ${:02X}", st.p);
    println!("  cycle_count = {}", st.cycle_count);
    println!("  FSM = {} ({})", dbg.fsm_state, crate::ffi::FSM_STATES.get(dbg.fsm_state as usize).copied().unwrap_or("?"));
    println!();
    println!("--- flags ---");
    let names = [("N", 0x80), ("V", 0x40), ("U", 0x20), ("B", 0x10), ("D", 0x08), ("I", 0x04), ("Z", 0x02), ("C", 0x01)];
    for (name, mask) in names {
        println!("  {name} = {}", if st.p & mask != 0 { "set" } else { "clear" });
    }
    println!();
    println!("--- UART ---");
    if drained.is_empty() {
        println!("  (no TX bytes)");
    } else {
        let shown: Vec<String> = drained.iter().map(|b| {
            if b.is_ascii_graphic() || *b == b' ' { (*b as char).to_string() } else { format!("\\x{b:02X}") }
        }).collect();
        println!("  TX: {}", shown.join(""));
        println!("  TX bytes ({}): {}", drained.len(), drained.iter().map(|b| format!("{b:02X}")).collect::<Vec<_>>().join(" "));
    }
    println!("  TX total: {} bytes", session.tx_total);
    Ok(())
}
