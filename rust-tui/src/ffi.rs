//! Safe wrapper around the Verilator simulation harness (`libmos6502.so`).
//!
//! The C ABI (sim/sim_main.cpp) is a small, stable set of `extern "C"`
//! functions; this module mirrors it with a safe Rust surface and keeps
//! the loaded library alive for as long as a [`Machine`] exists.

use std::path::{Path, PathBuf};
use std::os::raw::c_void;
use libloading::Library;

/// `struct CpuState_t` from sim_main.cpp (repr(C), size 12).
#[repr(C)]
#[derive(Debug, Clone, Copy, Default)]
pub struct CpuStateC {
    pub pc: u16,
    pub a: u8,
    pub x: u8,
    pub y: u8,
    pub sp: u8,
    pub p: u8,
    pub cycle_count: u32,
}

/// `struct CpuDebug_t` from sim_main.cpp (repr(C), size 2).
#[repr(C)]
#[derive(Debug, Clone, Copy, Default)]
pub struct CpuDebugC {
    pub fsm_state: u8,
    pub opcode: u8,
}

/// FSM states of the Verilator core (rtl/cpu_6502_core.v).
pub const FSM_STATES: [&str; 14] = [
    "VEC_LO", "VEC_HI", "FETCH", "IMM", "ZP", "ABS_LO",
    "ABS_HI", "REL", "EXEC", "PUSH", "POP_SGL",
    "RTS_LO", "RTS_HI", "RTI_P",
];

pub const FSM_FETCH: u8 = 2;
pub const FSM_VEC_LO: u8 = 0;
pub const FSM_VEC_HI: u8 = 1;

/// Location of `libmos6502.so`.
///
/// Resolution order (first hit wins):
/// 1. explicit `--lib` / `lib` argument
/// 2. `MOSHZ_LIBRARY` (or `MOSHZ_LIB_PATH`) environment variable
/// 3. `<repo root>/sim/obj_dir/libmos6502.so` (two levels above the crate)
pub fn default_library_path() -> PathBuf {
    let manifest_dir = PathBuf::from(env!("CARGO_MANIFEST_DIR"));
    manifest_dir.join("..").join("sim").join("obj_dir").join("libmos6502.so")
}

/// Resolve the library path from an optional explicit argument and the env.
pub fn resolve_library_path(explicit: Option<&Path>) -> Result<PathBuf, String> {
    if let Some(p) = explicit {
        if p.exists() {
            return Ok(p.to_path_buf());
        }
        return Err(format!("library not found: {}", p.display()));
    }
    if let Ok(env) = std::env::var("MOSHZ_LIBRARY").or_else(|_| std::env::var("MOSHZ_LIB_PATH")) {
        let p = PathBuf::from(env);
        if p.exists() {
            return Ok(p);
        }
        return Err(format!("MOSHZ_LIBRARY points at a missing file: {}", p.display()));
    }
    let candidate = default_library_path();
    if candidate.exists() {
        return Ok(candidate);
    }
    Err(format!(
        "libmos6502.so not found at {:?}\n\
         Build it first with:  cd sim && make",
        candidate
    ))
}

/// The loaded library plus the copy of its function pointers.
///
/// Symbols are resolved once at load time and the raw pointers are kept
/// here; the `Library` is stored only to keep the .so mapped for the
/// lifetime of the process.
pub struct SimLib {
    _lib: Library,
    pub sim_create: unsafe extern "C" fn() -> *mut c_void,
    pub sim_destroy: unsafe extern "C" fn(*mut c_void),
    pub sim_reset: unsafe extern "C" fn(*mut c_void, u32),
    pub sim_step: unsafe extern "C" fn(*mut c_void),
    pub sim_load_bytes: unsafe extern "C" fn(*mut c_void, u16, *const u8, u32),
    pub sim_read_mem: unsafe extern "C" fn(*mut c_void, u16) -> u8,
    pub sim_write_mem: unsafe extern "C" fn(*mut c_void, u16, u8),
    pub sim_push_rx: unsafe extern "C" fn(*mut c_void, u8) -> i32,
    pub sim_pop_tx: unsafe extern "C" fn(*mut c_void, *mut u8) -> i32,
    pub sim_get_state: unsafe extern "C" fn(*mut c_void, *mut CpuStateC),
    pub sim_get_debug: unsafe extern "C" fn(*mut c_void, *mut CpuDebugC),
}

impl SimLib {
    /// Load `path` and resolve the C ABI symbols.
    pub fn load(path: &Path) -> Result<SimLib, String> {
        let lib = unsafe { Library::new(path) }
            .map_err(|e| format!("failed to load {}: {e}", path.display()))?;
        // Load the symbols one by one with a generic helper.
        fn load_fn<T: Copy>(lib: &Library, name: &[u8]) -> Result<T, String> {
            let s: libloading::Symbol<T> = unsafe { lib.get(name) }
                .map_err(|e| format!("missing symbol {}: {e}", String::from_utf8_lossy(name)))?;
            Ok(*s)
        }
        let sim_create: unsafe extern "C" fn() -> *mut c_void = load_fn(&lib, b"sim_create")?;
        let sim_destroy: unsafe extern "C" fn(*mut c_void) = load_fn(&lib, b"sim_destroy")?;
        let sim_reset: unsafe extern "C" fn(*mut c_void, u32) = load_fn(&lib, b"sim_reset")?;
        let sim_step: unsafe extern "C" fn(*mut c_void) = load_fn(&lib, b"sim_step")?;
        let sim_load_bytes: unsafe extern "C" fn(*mut c_void, u16, *const u8, u32) = load_fn(&lib, b"sim_load_bytes")?;
        let sim_read_mem: unsafe extern "C" fn(*mut c_void, u16) -> u8 = load_fn(&lib, b"sim_read_mem")?;
        let sim_write_mem: unsafe extern "C" fn(*mut c_void, u16, u8) = load_fn(&lib, b"sim_write_mem")?;
        let sim_push_rx: unsafe extern "C" fn(*mut c_void, u8) -> i32 = load_fn(&lib, b"sim_push_rx")?;
        let sim_pop_tx: unsafe extern "C" fn(*mut c_void, *mut u8) -> i32 = load_fn(&lib, b"sim_pop_tx")?;
        let sim_get_state: unsafe extern "C" fn(*mut c_void, *mut CpuStateC) = load_fn(&lib, b"sim_get_state")?;
        let sim_get_debug: unsafe extern "C" fn(*mut c_void, *mut CpuDebugC) = load_fn(&lib, b"sim_get_debug")?;
        Ok(SimLib {
            _lib: lib,
            sim_create,
            sim_destroy,
            sim_reset,
            sim_step,
            sim_load_bytes,
            sim_read_mem,
            sim_write_mem,
            sim_push_rx,
            sim_pop_tx,
            sim_get_state,
            sim_get_debug,
        })
    }
}

/// Owns a simulation context and the library backing it.
pub struct Machine {
    _lib: SimLib,
    handle: *mut c_void,
}

impl Machine {
    /// Load the library, create a context and run one reset cycle.
    pub fn load(path: &Path) -> Result<Machine, String> {
        let lib = SimLib::load(path)?;
        unsafe {
            let handle = (lib.sim_create)();
            if handle.is_null() {
                return Err("sim_create() failed to allocate a simulation context".into());
            }
            Ok(Machine { _lib: lib, handle })
        }
    }

    pub fn reset(&mut self, cycles: u32) {
        unsafe { (self._lib.sim_reset)(self.handle, cycles) }
    }

    pub fn step(&mut self) {
        unsafe { (self._lib.sim_step)(self.handle) }
    }

    pub fn run_cycles(&mut self, n: u32) {
        for _ in 0..n {
            self.step();
        }
    }

    pub fn load_bytes(&mut self, addr: u16, data: &[u8]) {
        if data.is_empty() {
            return;
        }
        unsafe {
            (self._lib.sim_load_bytes)(self.handle, addr, data.as_ptr(), data.len() as u32);
        }
    }

    pub fn read_mem(&self, addr: u16) -> u8 {
        unsafe { (self._lib.sim_read_mem)(self.handle, addr) }
    }

    pub fn write_mem(&mut self, addr: u16, value: u8) {
        unsafe { (self._lib.sim_write_mem)(self.handle, addr, value) }
    }

    pub fn push_rx(&mut self, byte: u8) -> bool {
        unsafe { (self._lib.sim_push_rx)(self.handle, byte) != 0 }
    }

    pub fn pop_tx(&mut self) -> Option<u8> {
        let mut byte: u8 = 0;
        let ok = unsafe { (self._lib.sim_pop_tx)(self.handle, &mut byte as *mut u8) };
        if ok != 0 { Some(byte) } else { None }
    }

    /// Drain up to `max_bytes` TX bytes.
    pub fn read_uart(&mut self, max_bytes: usize) -> Vec<u8> {
        let mut out = Vec::new();
        for _ in 0..max_bytes {
            match self.pop_tx() {
                Some(b) => out.push(b),
                None => break,
            }
        }
        out
    }

    pub fn get_state(&self) -> CpuStateC {
        let mut raw = CpuStateC::default();
        unsafe { (self._lib.sim_get_state)(self.handle, &mut raw as *mut CpuStateC) };
        raw
    }

    pub fn get_debug(&self) -> CpuDebugC {
        let mut raw = CpuDebugC::default();
        unsafe { (self._lib.sim_get_debug)(self.handle, &mut raw as *mut CpuDebugC) };
        raw
    }
}

impl Drop for Machine {
    fn drop(&mut self) {
        if !self.handle.is_null() {
            unsafe { (self._lib.sim_destroy)(self.handle) };
            self.handle = std::ptr::null_mut();
        }
    }
}
