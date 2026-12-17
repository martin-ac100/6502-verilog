//! Built-in demo program: prints "HELLO, 6502!" through the UART.
//!
//! One source of truth shared by the TUI (`--bin demo`), the headless
//! mode (the default when no `--bin` is given), and the `preview` example.
//!
//! Assembled at 0x0200 in the loaded image:
//!
//! ```text
//!   LDY #$00          A0 00
//!   LDA $0300,Y       B9 00 03
//!   STA $8001         8D 01 80     (UART TX data register)
//!   INY               C8
//!   CPY #$0C          C0 0C         (message length)
//!   BNE back          D0 F5         (offset -11 -> $0202)
//!   JMP $020D         4C 0D 02     (spin forever once the message is out)
//! ```
//!
//! The message "HELLO, 6502!" lives at file offset 0x0100 (absolute $0300).

/// The demo image as a flat binary (program + NOP padding + message).
///
/// 268 bytes, loaded at 0x0200 — the program lands at $0200 and the message
/// at $0300, so the image fits with plenty of headroom in the 64 KB RAM.
pub fn demo_binary() -> Vec<u8> {
    let program = [
        0xA0, 0x00, // LDY #$00
        0xB9, 0x00, 0x03, // LDA $0300,Y
        0x8D, 0x01, 0x80, // STA $8001
        0xC8, // INY
        0xC0, 0x0C, // CPY #$0C (message length)
        0xD0, 0xF5, // BNE $0202
        0x4C, 0x0D, 0x02, // JMP $020D
    ];
    let message = b"HELLO, 6502!";
    let mut image = program.to_vec();
    image.resize(0x0100, 0xEA); // NOP padding up to the message
    image.extend_from_slice(message);
    image
}

/// Whether a `--bin` argument selects the built-in demo.
pub fn is_demo(path: &std::path::Path) -> bool {
    path == std::path::Path::new("demo")
}
