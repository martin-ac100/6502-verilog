//! Application state: thin UI layer over the headless [`DebugSession`].
//!
//! Modes: `Normal` (commands), `Edit` / `Load` / `Rx` (single-line text
//! modals). All keyboard handling lives here so it is testable without a
//! terminal; rendering lives in `ui::render`.

use crate::disasm::Instruction;
use crate::ffi::{CpuStateC, CpuDebugC, Machine};
use crate::session::{parse_hex_addr, parse_hex_bytes, DebugSession};

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum Mode {
    Normal,
    /// Hex-byte editor (address comes from `session.cursor`).
    Edit { input: String },
    /// Load dialog: type `path [$addr]`.
    Load { input: String },
    /// RX injection: type printable bytes, Enter injects.
    Rx { input: String },
    /// Memory dump: type a hex address, Enter lists memory from there.
    Memory { input: String },
}

/// Information helper for the UI: what the FSM is doing.
pub struct App {
    pub session: DebugSession,
    pub mode: Mode,
    /// Keep the memory view centered on PC.
    pub follow: bool,
    /// Vertical scroll offset of the memory view (bytes).
    pub mem_scroll: u16,
    /// Last error message, shown in the events bar.
    pub last_error: Option<String>,
    /// Cycles per tick when running.
    pub run_cycles: u32,
}

impl App {
    pub fn new(machine: Machine) -> Self {
        App {
            session: DebugSession::new(machine),
            mode: Mode::Normal,
            follow: true,
            mem_scroll: 0,
            last_error: None,
            run_cycles: 2,
        }
    }

    // ---------------------------------------------------- state helpers

    pub fn state(&self) -> CpuStateC {
        self.session.state()
    }

    pub fn debug(&self) -> CpuDebugC {
        self.session.debug()
    }

    pub fn effective_pc(&self) -> u16 {
        self.session.effective_pc()
    }

    pub fn current_instruction(&self) -> Option<Instruction> {
        self.session.current_instruction()
    }

    pub fn listing(&self, count: usize) -> Vec<Instruction> {
        self.session.listing_rows(count)
    }

    pub fn running(&self) -> bool {
        self.session.running
    }

    /// Short label for the events/footer line.
    pub fn mode_name(&self) -> &'static str {
        match self.mode {
            Mode::Normal => "NORMAL",
            Mode::Edit { .. } => "EDIT",
            Mode::Load { .. } => "LOAD",
            Mode::Rx { .. } => "RX",
            Mode::Memory { .. } => "MEM",
        }
    }

    // ---------------------------------------------------- commands

    pub fn toggle_run(&mut self) {
        self.session.running = !self.session.running;
        self.session.log_event(if self.session.running { "run" } else { "pause" });
    }

    pub fn pause(&mut self) {
        if self.session.running {
            self.session.running = false;
            self.session.log_event("pause");
        }
    }

    pub fn reset(&mut self) {
        self.session.reset();
        self.mode = Mode::Normal;
    }

    pub fn step_cycle(&mut self) {
        self.pause();
        self.session.step_cycle();
        self.after_step();
    }

    pub fn step_instruction(&mut self) -> bool {
        self.pause();
        let ok = self.session.step_instruction(crate::session::MAX_INSTRUCTION_CYCLES);
        self.after_step();
        ok
    }

    pub fn run_once(&mut self) {
        self.session.step_cycles(self.run_cycles);
        self.after_step();
    }

    /// Cycles-per-tick ladder cycled by the +/- speed keys.
    const SPEED_STEPS: [u32; 7] = [1, 2, 8, 32, 128, 512, 2048];

    /// Increase the cycles-per-tick speed (wraps at the top of the ladder).
    pub fn speed_up(&mut self) {
        let ladder = Self::SPEED_STEPS;
        self.run_cycles = ladder
            .iter()
            .position(|&s| s == self.run_cycles)
            .map(|i| ladder[(i + 1) % ladder.len()])
            .unwrap_or_else(|| {
                ladder
                    .iter()
                    .find(|&&s| s > self.run_cycles)
                    .copied()
                    .unwrap_or(ladder[0])
            });
        self.session
            .log_event(&format!("speed: {} cycles/tick", self.run_cycles));
    }

    /// Decrease the cycles-per-tick speed (wraps at the bottom of the ladder).
    pub fn speed_down(&mut self) {
        let ladder = Self::SPEED_STEPS;
        self.run_cycles = ladder
            .iter()
            .position(|&s| s == self.run_cycles)
            .map(|i| ladder[(i + ladder.len() - 1) % ladder.len()])
            .unwrap_or_else(|| {
                ladder
                    .iter()
                    .rev()
                    .find(|&&s| s < self.run_cycles)
                    .copied()
                    .unwrap_or(ladder[ladder.len() - 1])
            });
        self.session
            .log_event(&format!("speed: {} cycles/tick", self.run_cycles));
    }

    fn after_step(&mut self) {
        self.session.drain_tx(512);
        self.last_error = None;
    }

    pub fn toggle_follow(&mut self) {
        self.follow = !self.follow;
        if self.follow {
            self.session.cursor = self.effective_pc();
        }
    }

    /// Scroll the memory view by `rows` rows (16 bytes per row).
    pub fn scroll_memory(&mut self, rows: i16) {
        self.follow = false;
        let delta = rows as i32 * 16;
        // Clamp at $FFF0 (not $FFEF) so the last row ($FFF0-$FFFF, which
        // holds the reset/NMI/IRQ vectors) stays fully inspectable.
        let new = (self.mem_scroll as i32 + delta).clamp(0, 0xFFF0) as u16;
        self.mem_scroll = new & !0x0F;
        self.session.cursor = self.mem_scroll;
    }

    /// Move the cursor one byte left/right or one row up/down.
    pub fn cursor_move(&mut self, d_bytes: i16, d_rows: i16) {
        let new = self.session.cursor as i32
            + d_rows as i32 * 16
            + d_bytes as i32;
        self.follow = false;
        self.session.cursor = new.clamp(0, 0xFFFF) as u16;
        self.mem_scroll = (self.session.cursor as i32 - 8).clamp(0, 0xFFF0) as u16;
        self.mem_scroll &= !0x0F;
    }

    // ---------------------------------------------------- modals

    pub fn open_edit(&mut self) {
        self.mode = Mode::Edit { input: String::new() };
    }

    pub fn open_load(&mut self) {
        self.mode = Mode::Load { input: String::new() };
    }

    pub fn open_rx(&mut self) {
        self.mode = Mode::Rx { input: String::new() };
    }

    pub fn open_memory(&mut self) {
        self.mode = Mode::Memory { input: String::new() };
    }

    pub fn close_modal(&mut self) {
        self.mode = Mode::Normal;
    }

    /// Edit modal: insert a character. Returns nothing.
    pub fn edit_input(&mut self, c: char) {
        if let Mode::Edit { input } = &mut self.mode {
            if input.len() < 128 {
                input.push(c);
            }
        }
    }

    pub fn load_input(&mut self, c: char) {
        if let Mode::Load { input } = &mut self.mode {
            if input.len() < 256 {
                input.push(c);
            }
        }
    }

    pub fn rx_input(&mut self, c: char) {
        if let Mode::Rx { input } = &mut self.mode {
            if input.len() < 256 {
                input.push(c);
            }
        }
    }

    pub fn memory_input(&mut self, c: char) {
        if let Mode::Memory { input } = &mut self.mode {
            if input.len() < 32 {
                input.push(c);
            }
        }
    }

    pub fn backspace(&mut self) {
        if let Mode::Edit { input } = &mut self.mode {
            input.pop();
        } else if let Mode::Load { input } = &mut self.mode {
            input.pop();
        } else if let Mode::Rx { input } = &mut self.mode {
            input.pop();
        } else if let Mode::Memory { input } = &mut self.mode {
            input.pop();
        } else {
            self.session.cursor = self.session.cursor.wrapping_sub(1);
        }
    }

    /// Apply the edit modal: parse hex string, write bytes at cursor.
    pub fn commit_edit(&mut self) {
        if let Mode::Edit { input } = &self.mode {
            let input = input.clone();
            match parse_hex_bytes(&input) {
                Ok(bytes) => {
                    if bytes.is_empty() {
                        self.last_error = Some("no bytes to write".to_string());
                    } else {
                        let written = self.session.write_bytes(self.session.cursor, &bytes);
                        self.session.cursor = self.session.cursor.wrapping_add(written as u16);
                    }
                }
                Err(e) => self.last_error = Some(e),
            }
        }
        self.close_modal();
    }

    /// Apply the load modal: type `path $addr` (or `path`).
    pub fn commit_load(&mut self) {
        if let Mode::Load { input } = &self.mode {
            let input = input.clone();
            match parse_load_input(&input) {
                Ok((path, addr)) => {
                    match self.session.load_program(&path, addr) {
                        Ok(()) => {
                            self.follow = true;
                            self.mem_scroll = self.session.cursor;
                            self.last_error = None;
                        }
                        Err(e) => self.last_error = Some(e),
                    }
                }
                Err(e) => self.last_error = Some(e),
            }
        }
        self.close_modal();
    }

    /// Apply the RX modal: inject the typed bytes.
    ///
    /// Two-character escapes are interpreted before injection: `\n` -> 0x0A
    /// (LF), `\r` -> 0x0D (CR), `\\` -> 0x5C (backslash). Every other byte
    /// (including UTF-8 sequences) passes through unchanged.
    pub fn commit_rx(&mut self) {
        if let Mode::Rx { input } = &self.mode {
            let input = input.clone();
            let src = input.as_bytes();
            let mut data = Vec::with_capacity(src.len());
            let mut i = 0;
            while i < src.len() {
                if src[i] == b'\\' && i + 1 < src.len() {
                    match src[i + 1] {
                        b'n' => { data.push(0x0A); i += 2; }
                        b'r' => { data.push(0x0D); i += 2; }
                        b'\\' => { data.push(0x5C); i += 2; }
                        _ => { data.push(b'\\'); i += 1; }
                    }
                } else {
                    data.push(src[i]);
                    i += 1;
                }
            }
            let ok = self.session.inject_rx(&data);
            if data.len() != ok {
                self.last_error = Some(format!("RX queue full: only {ok}/{} injected", data.len()));
            }
        }
        self.close_modal();
    }

    /// Apply the memory modal: type an address, Enter lists memory from it.
    pub fn commit_memory(&mut self) {
        if let Mode::Memory { input } = &self.mode {
            let input = input.clone();
            match parse_hex_addr(&input) {
                Ok(addr) => {
                    self.follow = false;
                    self.mem_scroll = addr & !0x0F;
                    self.session.cursor = addr;
                    self.session.log_event(&format!("memory dump from ${addr:04X}"));
                    self.last_error = None;
                }
                Err(e) => self.last_error = Some(e),
            }
        }
        self.close_modal();
    }

    /// Rows of the memory view: `(address, 16 bytes)` pairs.
    pub fn memory_view(&self, rows: usize) -> Vec<(u16, Vec<u8>)> {
        let top = if self.follow {
            // center the view on the effective PC
            let pc = self.effective_pc() as i32;
            let half = (rows as i32) / 2;
            (pc - half * 16).max(0) as u16 & !0x0F
        } else {
            self.mem_scroll & !0x0F
        };
        let mut out = Vec::new();
        // u32 arithmetic: with the old u16 `wrapping_add`, a view starting
        // near the top of memory wrapped back to $0000 instead of stopping.
        let mut addr = top as u32;
        for _ in 0..rows {
            if addr > 0xFFFF { break; }
            let bytes = self.session.bytes_of(addr as u16, 16);
            out.push((addr as u16, bytes));
            addr += 16;
        }
        out
    }
}

/// Parse the load dialog input: `path` or `path [$addr]`.
pub fn parse_load_input(input: &str) -> Result<(std::path::PathBuf, u16), String> {
    let input = input.trim();
    if input.is_empty() {
        return Err("no load path given".to_string());
    }
    let (path, addr) = if let Some(idx) = input.rfind(' ') {
        let (p, tail) = input.split_at(idx);
        let tail = tail.trim();
        if tail.is_empty() {
            (p, None)
        } else {
            (p, Some(tail.to_string()))
        }
    } else {
        (input, None)
    };
    let path = std::path::PathBuf::from(path.trim());
    if path.as_os_str().is_empty() {
        return Err("empty path".to_string());
    }
    let addr = match addr {
        Some(a) => parse_hex_addr(&a)?,
        None => crate::session::DEFAULT_LOAD_ADDR,
    };
    Ok((path, addr))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn parse_load_input_variants() {
        let (p, a) = parse_load_input("demo.bin").unwrap();
        assert_eq!(p, std::path::PathBuf::from("demo.bin"));
        assert_eq!(a, 0x0200);

        let (p, a) = parse_load_input("demo.bin $0300").unwrap();
        assert_eq!(p, std::path::PathBuf::from("demo.bin"));
        assert_eq!(a, 0x0300);

        let (_p, a) = parse_load_input("/abs/path demo.bin $0200").unwrap();
        assert_eq!(a, 0x0200);

        assert!(parse_load_input("").is_err());
    }
}
