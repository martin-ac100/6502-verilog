//! Disassembler for the MOS 6502 instruction set implemented by the RTL core.
//!
//! Mirrors `tui/disasm.py` — the canonical mapping of the RTL subset onto
//! human-readable 6502 text. Unknown opcodes are reported as unsupported
//! instead of guessing. Conventions follow standard 6502 syntax:
//!   LDA #$42      immediate
//!   LDA $42       zero page (read operand)
//!   LDA $42,X     zero page,X
//!   LDA $1234     absolute
//!   LDA $1234,X   absolute,X
//!   BCC $0100     branch (target address)

/// A decoded instruction (frozen snapshot).
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Instruction {
    pub addr: u16,
    pub opcode: u8,
    pub length: usize,
    pub mnemonic: &'static str,
    pub mode: &'static str,
    pub text: String,
    pub bytes: Vec<u8>,
}

impl Instruction {
    pub fn is_known(&self) -> bool {
        known_mnemonic(self.opcode).is_some()
    }
}

fn known_mnemonic(opcode: u8) -> Option<(&'static str, &'static str)> {
    use std::sync::OnceLock;
    static TABLE: OnceLock<Vec<Option<(&'static str, &'static str)>>> = OnceLock::new();
    let table = TABLE.get_or_init(|| {
        let mut t: Vec<Option<(&'static str, &'static str)>> = vec![None; 256];
        let entries: [(u8, &str, &str); _] = [
            // ---- accumulator loads ----
            (0xA9, "LDA", "imm"),  (0xA2, "LDX", "imm"),  (0xA0, "LDY", "imm"),
            (0xA5, "LDA", "zp"),   (0xA6, "LDX", "zp"),   (0xA4, "LDY", "zp"),
            (0xB5, "LDA", "zp,X"), (0xAD, "LDA", "abs"),
            (0xAE, "LDX", "abs"),  (0xAC, "LDY", "abs"),
            (0xBD, "LDA", "abs,X"), (0xB9, "LDA", "abs,Y"), (0xB6, "LDX", "zp,Y"), (0xB4, "LDY", "zp,X"),
            (0xBE, "LDX", "abs,Y"), (0xBC, "LDY", "abs,X"),
            // ---- arithmetic / logic ----
            (0x69, "ADC", "imm"),  (0x65, "ADC", "zp"),   (0x75, "ADC", "zp,X"),
            (0x6D, "ADC", "abs"),  (0x7D, "ADC", "abs,X"),
            (0xE9, "SBC", "imm"),  (0xE5, "SBC", "zp"),   (0xF5, "SBC", "zp,X"),
            (0xED, "SBC", "abs"),  (0xFD, "SBC", "abs,X"),
            (0x29, "AND", "imm"),  (0x25, "AND", "zp"),   (0x35, "AND", "zp,X"),
            (0x2D, "AND", "abs"),  (0x3D, "AND", "abs,X"),
            (0x09, "ORA", "imm"),  (0x05, "ORA", "zp"),   (0x15, "ORA", "zp,X"),
            (0x0D, "ORA", "abs"),  (0x1D, "ORA", "abs,X"),
            (0x49, "EOR", "imm"),  (0x45, "EOR", "zp"),   (0x55, "EOR", "zp,X"),
            (0x4D, "EOR", "abs"),  (0x5D, "EOR", "abs,X"),
            (0xC9, "CMP", "imm"),  (0xC5, "CMP", "zp"),   (0xCD, "CMP", "abs"),
            (0xD5, "CMP", "zp,X"), (0xDD, "CMP", "abs,X"),
            (0xE0, "CPX", "imm"),  (0xE4, "CPX", "zp"),   (0xEC, "CPX", "abs"),
            (0xC0, "CPY", "imm"),  (0xC4, "CPY", "zp"),   (0xCC, "CPY", "abs"),
            (0x24, "BIT", "zp"),   (0x2C, "BIT", "abs"),
            (0x34, "BIT", "zp,X"), (0x3C, "BIT", "abs,X"),
            // ---- increment / decrement ----
            (0xE6, "INC", "zp"),   (0xC6, "DEC", "zp"),
            (0xF6, "INC", "zp,X"), (0xD6, "DEC", "zp,X"),
            (0xEE, "INC", "abs"),  (0xCE, "DEC", "abs"),
            (0xFE, "INC", "abs,X"), (0xDE, "DEC", "abs,X"),
            // ---- stores ----
            (0x85, "STA", "zp"),   (0x86, "STX", "zp"),   (0x84, "STY", "zp"),
            (0x95, "STA", "zp,X"), (0x94, "STY", "zp,X"), (0x8D, "STA", "abs"),
            (0x8E, "STX", "abs"),  (0x8C, "STY", "abs"),
            (0x9D, "STA", "abs,X"), (0x99, "STA", "abs,Y"),
            (0x96, "STX", "zp,Y"), (0x9E, "STX", "abs,X"),
            (0x9C, "STY", "abs,Y"),
            // ---- implied ----
            (0xE8, "INX", "imp"),  (0xCA, "DEX", "imp"),
            (0xC8, "INY", "imp"),  (0x88, "DEY", "imp"),
            (0xEA, "NOP", "imp"),  (0x48, "PHA", "imp"),
            (0x08, "PHP", "imp"),  (0x68, "PLA", "imp"),
            (0x28, "PLP", "imp"),  (0x60, "RTS", "imp"),
            (0x00, "BRK", "imp"),  (0x40, "RTI", "imp"),
            (0x18, "CLC", "imp"),  (0x38, "SEC", "imp"),
            (0x58, "CLI", "imp"),  (0x78, "SEI", "imp"),
            (0xB8, "CLV", "imp"),  (0xD8, "CLD", "imp"),
            (0xF8, "SED", "imp"),
            // ---- index transfers ----
            (0xAA, "TAX", "imp"),  (0x8A, "TXA", "imp"),
            (0xA8, "TAY", "imp"),  (0x98, "TYA", "imp"),
            (0xBA, "TSX", "imp"),  (0x9A, "TXS", "imp"),
            // ---- jumps ----
            (0x4C, "JMP", "abs"),  (0x20, "JSR", "abs"),
            // ---- branches ----
            (0x90, "BCC", "rel"),  (0xB0, "BCS", "rel"),
            (0xF0, "BEQ", "rel"),  (0xD0, "BNE", "rel"),
            (0x30, "BMI", "rel"),  (0x10, "BPL", "rel"),
            (0x50, "BVC", "rel"),  (0x70, "BVS", "rel"),
        ];
        for (op, m, mode) in entries {
            t[op as usize] = Some((m, mode));
        }
        t
    });
    table[opcode as usize]
}

fn mode_length(mode: &str) -> usize {
    match mode {
        "imp" => 1,
        "imm" | "zp" | "zp,X" | "zp,Y" | "rel" => 2,
        "abs" | "abs,X" | "abs,Y" => 3,
        _ => 1,
    }
}

/// Byte length of the instruction with `opcode`, or None if unsupported.
pub fn opcode_length(opcode: u8) -> Option<usize> {
    let (_m, mode) = known_mnemonic(opcode)?;
    Some(mode_length(mode))
}

fn signed(offset: u8) -> i8 {
    offset as i8
}

/// Decode the instruction at `addr`. `get_byte` returns the raw byte at an
/// address. Returns the instruction even for unsupported opcodes (reported
/// as `?`) so disassembly stays dense.
pub fn decode_at(get_byte: &dyn Fn(u16) -> u8, addr: u16) -> Instruction {
    let opcode = get_byte(addr);
    let Some((mnemonic, mode)) = known_mnemonic(opcode) else {
        return Instruction {
            addr,
            opcode,
            length: 1,
            mnemonic: "?",
            mode: "?",
            text: format!("(unsupported) ${:02X}", opcode),
            bytes: vec![opcode],
        };
    };
    let length = mode_length(mode);
    let bytes: Vec<u8> = (0..length).map(|i| get_byte(addr.wrapping_add(i as u16))).collect();

    let text = match mode {
        "imp" => mnemonic.to_string(),
        "imm" => format!("{} #${:02X}", mnemonic, bytes[1]),
        "zp" => format!("{} ${:02X}", mnemonic, bytes[1]),
        "zp,X" => format!("{} ${:02X},X", mnemonic, bytes[1]),
        "zp,Y" => format!("{} ${:02X},Y", mnemonic, bytes[1]),
        "abs" => format!("{} ${:04X}", mnemonic, u16::from_le_bytes([bytes[1], bytes[2]])),
        "abs,X" => format!("{} ${:04X},X", mnemonic, u16::from_le_bytes([bytes[1], bytes[2]])),
        "abs,Y" => format!("{} ${:04X},Y", mnemonic, u16::from_le_bytes([bytes[1], bytes[2]])),
        "rel" => {
            let offset = signed(bytes[1]);
            let target = addr.wrapping_add(length as u16).wrapping_add(offset as i16 as u16);
            format!("{} ${:04X}", mnemonic, target)
        }
        _ => mnemonic.to_string(),
    };

    Instruction {
        addr,
        opcode,
        length,
        mnemonic,
        mode,
        text,
        bytes,
    }
}

/// Decode `count` instructions starting at `start` (unsupported opcodes are
/// included with length 1 so the listing stays dense).
pub fn instruction_listing(get_byte: &dyn Fn(u16) -> u8, start: u16, count: usize) -> Vec<Instruction> {
    let mut listing = Vec::new();
    let mut addr = start;
    for _ in 0..count {
        let inst = decode_at(get_byte, addr);
        let len = inst.length;
        listing.push(inst);
        addr = addr.wrapping_add(len as u16);
    }
    listing
}

#[cfg(test)]
mod tests {
    use super::*;

    fn mem(bytes: &[u8], base: u16) -> impl Fn(u16) -> u8 + '_ {
        let values = bytes.to_vec();
        move |addr| {
            let idx = (addr as i32) - (base as i32);
            if idx >= 0 && (idx as usize) < values.len() {
                values[idx as usize]
            } else {
                0x00
            }
        }
    }

    #[test]
    fn opcode_length_known_and_unknown() {
        assert_eq!(opcode_length(0xA9), Some(2));  // LDA imm
        assert_eq!(opcode_length(0xE8), Some(1));  // INX
        assert_eq!(opcode_length(0xAD), Some(3));  // LDA abs
        assert_eq!(opcode_length(0xF0), Some(2));  // BEQ rel
        assert_eq!(opcode_length(0xFF), None);
        assert_eq!(opcode_length(0x4C), Some(3));  // JMP abs
    }

    #[test]
    fn decode_imm_text() {
        let inst = decode_at(&mem(&[0xA9, 0x42], 0x10), 0x10);
        assert_eq!(inst.text, "LDA #$42");
        assert_eq!(inst.mnemonic, "LDA");
        assert_eq!(inst.mode, "imm");
        assert_eq!(inst.length, 2);
        assert_eq!(inst.bytes, vec![0xA9, 0x42]);
    }

    #[test]
    fn decode_zp_abs_and_rel() {
        assert_eq!(decode_at(&mem(&[0xA5, 0x42], 0x10), 0x10).text, "LDA $42");
        assert_eq!(decode_at(&mem(&[0xAD, 0x34, 0x12], 0x10), 0x10).text, "LDA $1234");
        // BEQ +4 from $0012: target = $0012 + 2 + 4 = $0018
        assert_eq!(decode_at(&mem(&[0xF0, 0x04], 0x12), 0x12).text, "BEQ $0018");
    }

    #[test]
    fn decode_rel_negative_offset() {
        // BNE -2 from $0012: target = $0014 - 2 = $0012
        assert_eq!(decode_at(&mem(&[0xD0, 0xFE], 0x12), 0x12).text, "BNE $0012");
    }

    #[test]
    fn decode_zp_and_abs_indexed() {
        assert_eq!(decode_at(&mem(&[0xB5, 0x42], 0x10), 0x10).text, "LDA $42,X");
        assert_eq!(decode_at(&mem(&[0xBD, 0x34, 0x12], 0x10), 0x10).text, "LDA $1234,X");
    }

    #[test]
    fn decode_abs_y() {
        // LDA abs,Y (0xB9): 3-byte, text shows the base address
        let inst = decode_at(&mem(&[0xB9, 0x34, 0x20], 0x10), 0x10);
        assert_eq!(inst.text, "LDA $2034,Y");
        assert_eq!(inst.mnemonic, "LDA");
        assert_eq!(inst.mode, "abs,Y");
        assert_eq!(inst.length, 3);
        assert!(inst.is_known());
        // 0xBC is LDY abs,X; 0xBE is LDX abs,Y
        assert_eq!(decode_at(&mem(&[0xBC, 0x34, 0x20], 0x10), 0x10).text, "LDY $2034,X");
        assert_eq!(decode_at(&mem(&[0xBE, 0x34, 0x20], 0x10), 0x10).text, "LDX $2034,Y");
    }

    #[test]
    fn decode_sta_abs_y_and_transfers() {
        assert_eq!(decode_at(&mem(&[0x99, 0x34, 0x20], 0x10), 0x10).text, "STA $2034,Y");
        assert_eq!(opcode_length(0x99), Some(3));
        assert_eq!(decode_at(&mem(&[0x96, 0x30], 0x10), 0x10).text, "STX $30,Y");
        assert_eq!(opcode_length(0x96), Some(2));
        assert_eq!(decode_at(&mem(&[0xAA], 0x10), 0x10).text, "TAX");
        assert_eq!(decode_at(&mem(&[0x8A], 0x10), 0x10).text, "TXA");
        assert_eq!(decode_at(&mem(&[0xA8], 0x10), 0x10).text, "TAY");
        assert_eq!(decode_at(&mem(&[0x98], 0x10), 0x10).text, "TYA");
        assert_eq!(decode_at(&mem(&[0xBA], 0x10), 0x10).text, "TSX");
        assert_eq!(decode_at(&mem(&[0x9A], 0x10), 0x10).text, "TXS");
        assert_eq!(opcode_length(0xAA), Some(1));
    }

    #[test]
    fn decode_unsupported_opcode() {
        let inst = decode_at(&mem(&[0xFF], 0x10), 0x10);
        assert!(!inst.is_known());
        assert!(inst.text.contains("unsupported"));
    }

    #[test]
    fn decode_flag_ops_and_misc() {
        assert_eq!(decode_at(&mem(&[0x18], 0x10), 0x10).text, "CLC");
        assert_eq!(decode_at(&mem(&[0x00], 0x10), 0x10).text, "BRK");
        assert_eq!(decode_at(&mem(&[0x4C, 0x00, 0x03], 0x10), 0x10).text, "JMP $0300");
    }

    #[test]
    fn listing_walks_bytes() {
        // LDA #$42 ; STA $0300
        let m = mem(&[0xA9, 0x42, 0x8D, 0x00, 0x03], 0x10);
        let listing = instruction_listing(&m, 0x10, 2);
        assert_eq!(listing.len(), 2);
        assert_eq!(listing[0].text, "LDA #$42");
        assert_eq!(listing[0].addr, 0x10);
        assert_eq!(listing[1].text, "STA $0300");
        assert_eq!(listing[1].addr, 0x12);
    }
}
