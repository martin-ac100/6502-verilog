//! MOS 6502 debugger library.
//!
//! `ffi` wraps the raw C ABI of the Verilator simulation harness;
//! `session` holds the headless debug logic; `app`/`ui` are the TUI;
//! `disasm` is the opcode decoder; `headless` runs a CLI-style headless loop.

pub mod app;
pub mod demo;
pub mod disasm;
pub mod ffi;
pub mod headless;
pub mod session;
pub mod ui;
