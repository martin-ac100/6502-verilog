//! Pure debug-session logic over a `Machine` (no terminal present).
//!
//! Mirrors `tui/session.py`: the TUI app is a thin renderer over this
//! struct, so the whole debug loop is testable without a terminal.

use std::collections::VecDeque;
use std::path::{Path, PathBuf};

use crate::disasm::{self, Instruction};
use crate::ffi::{Machine, FSM_FETCH, FSM_VEC_LO, FSM_VEC_HI};

/// Default load address for binaries (0x8000-0x80FF is MMIO).
pub const DEFAULT_LOAD_ADDR: u16 = 0x0200;

pub const TX_HISTORY_LIMIT: usize = 1024;
pub const MAX_INSTRUCTION_CYCLES: u32 = 100;
pub const LOG_LIMIT: usize = 200;

/// Parse a hex string into bytes (any separators, odd length is an error).
///
/// `$` and `0x` prefixes are removed before the digit filter, matching the
/// Python reference (`parse_hex_bytes("0xAA 0xBB")` -> `[0xAA, 0xBB]`).
pub fn hex_string_to_bytes(s: &str) -> Result<Vec<u8>, String> {
    let stripped: String = s
        .to_ascii_uppercase()
        .replace("0X", "")
        .replace('$', "")
        .chars()
        .filter(|c| c.is_ascii_hexdigit())
        .collect();
    if stripped.is_empty() {
        return Err("no hex bytes given".to_string());
    }
    if stripped.len() % 2 != 0 {
        return Err(format!("odd number of hex digits in: {s:?}"));
    }
    let mut out = Vec::with_capacity(stripped.len() / 2);
    for pair in stripped.as_bytes().chunks(2) {
        // unreachable: filtered to hex digits
        let b = std::str::from_utf8(pair).map_err(|e| e.to_string())?;
        out.push(u8::from_str_radix(b, 16).map_err(|e| e.to_string())?);
    }
    Ok(out)
}

/// Parse a 16-bit address from user text (e.g. "$0200", "0x0200", "0200").
pub fn parse_hex_addr(text: &str) -> Result<u16, String> {
    let mut t = text.trim();
    if t.is_empty() {
        return Err("empty address".to_string());
    }
    let lower = t.to_ascii_lowercase();
    if lower.starts_with('$') {
        t = t[1..].trim();
    } else if lower.starts_with("0x") {
        t = t[2..].trim();
    }
    if t.is_empty() {
        return Err("empty address".to_string());
    }
    u16::from_str_radix(t, 16).map_err(|e| format!("invalid address {text:?}: {e}"))
}

/// Parse hex bytes from user text ("A9 48", "A9,48", "A948", "A9:48").
/// Any non-hex characters are ignored; the remainder must be pairs.
pub fn parse_hex_bytes(text: &str) -> Result<Vec<u8>, String> {
    hex_string_to_bytes(text)
}

/// Headless debug session: owns the machine and program metadata.
pub struct DebugSession {
    /// The simulation context (moved here; drop releases it).
    pub machine: Machine,
    /// Log of recent events (capped).
    pub log: VecDeque<String>,
    pub file: Option<PathBuf>,
    pub load_addr: u16,
    pub loaded_len: usize,
    pub tx_history: Vec<u8>,
    pub tx_total: usize,
    pub cursor: u16,
    pub running: bool,
}

impl DebugSession {
    pub fn new(machine: Machine) -> Self {
        DebugSession {
            machine,
            log: VecDeque::new(),
            file: None,
            load_addr: DEFAULT_LOAD_ADDR,
            loaded_len: 0,
            tx_history: Vec::new(),
            tx_total: 0,
            cursor: DEFAULT_LOAD_ADDR,
            running: false,
        }
    }

    // ------------------------------------------------ accessors

    pub fn get_byte(&self, addr: u16) -> u8 {
        self.machine.read_mem(addr)
    }

    pub fn bytes_of(&self, addr: u16, count: usize) -> Vec<u8> {
        (0..count).map(|i| self.machine.read_mem(addr.wrapping_add(i as u16))).collect()
    }

    pub fn state(&self) -> crate::ffi::CpuStateC {
        self.machine.get_state()
    }

    pub fn debug(&self) -> crate::ffi::CpuDebugC {
        self.machine.get_debug()
    }

    /// PC to display: the vector target while the machine is in the vector
    /// fetch (PC is 0 until the reset vector is read).
    pub fn effective_pc(&self) -> u16 {
        let dbg = self.debug();
        if dbg.fsm_state == FSM_VEC_LO || dbg.fsm_state == FSM_VEC_HI {
            if self.loaded_len > 0 {
                return self.load_addr;
            }
        }
        self.state().pc
    }

    pub fn in_program_region(&self, addr: u16) -> bool {
        if self.loaded_len == 0 {
            return false;
        }
        let end = (self.load_addr as usize) + self.loaded_len;
        (addr as usize) >= self.load_addr as usize && (addr as usize) < end
    }

    // ------------------------------------------------ program IO

    /// Load a raw binary at `addr` and point the reset vector at it, then reset.
    pub fn load_program(&mut self, path: &Path, addr: u16) -> Result<(), String> {
        let data = std::fs::read(path)
            .map_err(|e| format!("program not found: {}: {e}", path.display()))?;
        self.load_bytes_at(addr, &data, Some(path.to_path_buf()))
    }

    /// Shared loader: validates, pokes RAM + reset vector, and resets.
    pub fn load_bytes_at(&mut self, addr: u16, data: &[u8], file: Option<PathBuf>) -> Result<(), String> {
        if data.is_empty() {
            return Err("program file is empty".to_string());
        }
        if (0x8000..=0x80FF).contains(&addr) {
            return Err(format!(
                "load address ${addr:04X} collides with the UART MMIO range (0x8000-0x80FF); choose another address"
            ));
        }
        if (addr as usize) + data.len() > 0x10000 {
            return Err(format!("program would overflow 64 KB RAM at ${addr:04X}"));
        }
        self.machine.load_bytes(addr, data);
        self.machine.write_mem(0xFFFC, addr as u8);
        self.machine.write_mem(0xFFFD, (addr >> 8) as u8);
        self.file = file;
        self.load_addr = addr;
        self.loaded_len = data.len();
        self.cursor = addr;
        self.tx_history.clear();
        self.tx_total = 0;
        self.reset();
        let label = self.file.as_ref().map(|p| p.display().to_string())
            .unwrap_or_else(|| "(demo)".to_string());
        self.log_event(&format!("loaded {label} ({} B) at ${addr:04X}", data.len()));
        Ok(())
    }

    pub fn reset(&mut self) {
        self.machine.reset(8);
        self.running = false;
        self.cursor = self.load_addr;
        self.log_event("reset");
    }

    // ------------------------------------------------ stepping

    pub fn step_cycles(&mut self, n: u32) {
        self.machine.run_cycles(n);
    }

    /// Run until the next instruction boundary (FSM back in FETCH).
    /// Returns true when the boundary was reached, false on the safety bound.
    pub fn step_instruction(&mut self, max_cycles: u32) -> bool {
        for _ in 0..max_cycles {
            self.machine.step();
            if self.debug().fsm_state == FSM_FETCH {
                return true;
            }
        }
        false
    }

    pub fn step_cycle(&mut self) {
        self.machine.step();
    }

    // ------------------------------------------------ decoding

    /// Decode the instruction the machine is executing right now.
    pub fn current_instruction(&self) -> Option<Instruction> {
        let st = self.state();
        let dbg = self.debug();
        let state = dbg.fsm_state;
        if state == FSM_VEC_LO || state == FSM_VEC_HI {
            return None;
        }
        if state == FSM_FETCH {
            return Some(disasm::decode_at(&|a| self.get_byte(a), st.pc));
        }
        // operand being fetched (1-byte operand)
        if matches!(state, 3 | 4 | 5 | 7) {
            return Some(disasm::decode_at(&|a| self.get_byte(a), st.pc.wrapping_sub(1)));
        }
        // absolute HI operand fetched
        if state == 6 {
            return Some(disasm::decode_at(&|a| self.get_byte(a), st.pc.wrapping_sub(2)));
        }
        // EXEC / PUSH / POP / RTS: pc = start + length
        let opcode = dbg.opcode;
        let length = disasm::opcode_length(opcode);
        match length {
            Some(len) => {
                let start = st.pc.wrapping_sub(len as u16);
                Some(disasm::decode_at(&|a| self.get_byte(a), start))
            }
            None => Some(disasm::decode_at(&|a| self.get_byte(a), st.pc.wrapping_sub(1))),
        }
    }

    /// A small listing starting at the current instruction.
    pub fn listing_rows(&self, count: usize) -> Vec<Instruction> {
        let inst = self.current_instruction();
        let start = inst.as_ref().map(|i| i.addr).unwrap_or(self.effective_pc());
        disasm::instruction_listing(&|a| self.get_byte(a), start, count)
    }

    // ------------------------------------------------ memory IO

    /// Write `data` bytes consecutively starting at `addr`.
    pub fn write_bytes(&mut self, addr: u16, data: &[u8]) -> usize {
        let written = data.len();
        for (i, byte) in data.iter().enumerate() {
            self.machine.write_mem(addr.wrapping_add(i as u16), *byte);
        }
        if written > 0 {
            self.log_event(&format!("wrote {written} B @ ${addr:04X}"));
        }
        written
    }

    // ------------------------------------------------ UART

    /// Drain the TX queue, append to history, return drained bytes.
    pub fn drain_tx(&mut self, max_bytes: usize) -> Vec<u8> {
        let data = self.machine.read_uart(max_bytes);
        if !data.is_empty() {
            self.tx_history.extend(&data);
            let len = self.tx_history.len();
            if len > TX_HISTORY_LIMIT {
                let excess = len - TX_HISTORY_LIMIT;
                self.tx_history.drain(0..excess);
            }
            self.tx_total += data.len();
        }
        data
    }

    pub fn inject_rx(&mut self, data: &[u8]) -> usize {
        let mut ok = 0;
        for b in data {
            if self.machine.push_rx(*b) {
                ok += 1;
            } else {
                break;
            }
        }
        ok
    }

    // ------------------------------------------------ logging

    pub fn log_event(&mut self, message: &str) {
        let ts = format!("cyc {:>8}", self.state().cycle_count);
        self.log.push_back(format!("[{ts}] {message}"));
        if self.log.len() > LOG_LIMIT {
            self.log.pop_front();
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn parse_addr_formats() {
        assert_eq!(parse_hex_addr("$0200").unwrap(), 0x0200);
        assert_eq!(parse_hex_addr("0x0200").unwrap(), 0x0200);
        assert_eq!(parse_hex_addr("0200").unwrap(), 0x0200);
        assert_eq!(parse_hex_addr(" 20 ").unwrap(), 0x20);
        assert!(parse_hex_addr("").is_err());
        assert!(parse_hex_addr("zzz").is_err());
    }

    #[test]
    fn parse_hex_bytes_formats() {
        assert_eq!(parse_hex_bytes("A9 48").unwrap(), vec![0xA9, 0x48]);
        assert_eq!(parse_hex_bytes("A9,48").unwrap(), vec![0xA9, 0x48]);
        assert_eq!(parse_hex_bytes("A948").unwrap(), vec![0xA9, 0x48]);
        assert_eq!(parse_hex_bytes("A9:48").unwrap(), vec![0xA9, 0x48]);
        assert_eq!(parse_hex_bytes("$AA BB").unwrap(), vec![0xAA, 0xBB]);
        assert_eq!(parse_hex_bytes("0xAA 0xBB").unwrap(), vec![0xAA, 0xBB]);
        assert_eq!(parse_hex_bytes("deadbeef").unwrap(), vec![0xDE, 0xAD, 0xBE, 0xEF]);
        assert_eq!(parse_hex_bytes("A9").unwrap(), vec![0xA9]);
        assert!(parse_hex_bytes("").is_err());
        assert!(parse_hex_bytes("zzzz").is_err());
        assert!(parse_hex_bytes("A").is_err());
    }

    #[test]
    fn hex_string_to_bytes_empty_is_error() {
        assert!(hex_string_to_bytes("").is_err());
        assert!(hex_string_to_bytes("GG").is_err());
    }
}
