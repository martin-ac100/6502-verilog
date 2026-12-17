"""Disassembler for the MOS 6502 instruction subset implemented by the RTL core.

The RTL (rtl/cpu_6502_core.v) implements a minimal instruction set; this module
is the canonical mapping of that subset onto human-readable 6502 text. Unknown
opcodes are reported as unsupported instead of guessing.

Conventions follow standard 6502 syntax:
    LDA #$42      immediate
    LDA $42       zero page (read operand)
    LDA $42,X     zero page,X
    LDA $1234     absolute
    LDA $1234,X   absolute,X
    BCC $0100     branch (target address)
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, List, Optional

# (mnemonic, addressing mode)
OPCODES = {
    # ---- accumulator loads ----
    0xA9: ('LDA', 'imm'),
    0xA2: ('LDX', 'imm'),
    0xA0: ('LDY', 'imm'),
    0xA5: ('LDA', 'zp'),
    0xA6: ('LDX', 'zp'),
    0xA4: ('LDY', 'zp'),
    0xB5: ('LDA', 'zp,X'),
    0xAD: ('LDA', 'abs'),
    0xAE: ('LDX', 'abs'),
    0xAC: ('LDY', 'abs'),
    0xBD: ('LDA', 'abs,X'),
    0xB9: ('LDA', 'abs,Y'),
    0xB6: ('LDX', 'zp,Y'),
    0xB4: ('LDY', 'zp,X'),
    0xBE: ('LDX', 'abs,Y'),
    0xBC: ('LDY', 'abs,X'),
    # ---- arithmetic / logic ----
    0x69: ('ADC', 'imm'),
    0x65: ('ADC', 'zp'),
    0x75: ('ADC', 'zp,X'),
    0x6D: ('ADC', 'abs'),
    0x7D: ('ADC', 'abs,X'),
    0xE9: ('SBC', 'imm'),
    0xE5: ('SBC', 'zp'),
    0xF5: ('SBC', 'zp,X'),
    0xED: ('SBC', 'abs'),
    0xFD: ('SBC', 'abs,X'),
    0x29: ('AND', 'imm'),
    0x25: ('AND', 'zp'),
    0x35: ('AND', 'zp,X'),
    0x2D: ('AND', 'abs'),
    0x3D: ('AND', 'abs,X'),
    0x09: ('ORA', 'imm'),
    0x05: ('ORA', 'zp'),
    0x15: ('ORA', 'zp,X'),
    0x0D: ('ORA', 'abs'),
    0x1D: ('ORA', 'abs,X'),
    0x49: ('EOR', 'imm'),
    0x45: ('EOR', 'zp'),
    0x55: ('EOR', 'zp,X'),
    0x4D: ('EOR', 'abs'),
    0x5D: ('EOR', 'abs,X'),
    0xC9: ('CMP', 'imm'),
    0xC5: ('CMP', 'zp'),
    0xCD: ('CMP', 'abs'),
    0xD5: ('CMP', 'zp,X'),
    0xDD: ('CMP', 'abs,X'),
    0xE0: ('CPX', 'imm'),
    0xE4: ('CPX', 'zp'),
    0xEC: ('CPX', 'abs'),
    0xC0: ('CPY', 'imm'),
    0xC4: ('CPY', 'zp'),
    0xCC: ('CPY', 'abs'),
    0x24: ('BIT', 'zp'),
    0x2C: ('BIT', 'abs'),
    0x34: ('BIT', 'zp,X'),
    0x3C: ('BIT', 'abs,X'),
    # ---- increment / decrement ----
    0xE6: ('INC', 'zp'),
    0xC6: ('DEC', 'zp'),
    0xF6: ('INC', 'zp,X'),
    0xD6: ('DEC', 'zp,X'),
    0xEE: ('INC', 'abs'),
    0xCE: ('DEC', 'abs'),
    0xFE: ('INC', 'abs,X'),
    0xDE: ('DEC', 'abs,X'),
    # ---- stores ----
    0x85: ('STA', 'zp'),
    0x86: ('STX', 'zp'),
    0x84: ('STY', 'zp'),
    0x95: ('STA', 'zp,X'),
    0x94: ('STY', 'zp,X'),
    0x8D: ('STA', 'abs'),
    0x8E: ('STX', 'abs'),
    0x8C: ('STY', 'abs'),
    0x9D: ('STA', 'abs,X'),
    0x99: ('STA', 'abs,Y'),
    0x96: ('STX', 'zp,Y'),
    0x9E: ('STX', 'abs,X'),
    0x9C: ('STY', 'abs,Y'),
    # ---- implied ----
    0xE8: ('INX', 'imp'),
    0xCA: ('DEX', 'imp'),
    0xC8: ('INY', 'imp'),
    0x88: ('DEY', 'imp'),
    0xEA: ('NOP', 'imp'),
    0x48: ('PHA', 'imp'),
    0x08: ('PHP', 'imp'),
    0x68: ('PLA', 'imp'),
    0x28: ('PLP', 'imp'),
    0x60: ('RTS', 'imp'),
    0x00: ('BRK', 'imp'),
    0x40: ('RTI', 'imp'),
    0x18: ('CLC', 'imp'),
    0x38: ('SEC', 'imp'),
    0x58: ('CLI', 'imp'),
    0x78: ('SEI', 'imp'),
    0xB8: ('CLV', 'imp'),
    0xD8: ('CLD', 'imp'),
    0xF8: ('SED', 'imp'),
    # ---- index transfers ----
    0xAA: ('TAX', 'imp'),
    0x8A: ('TXA', 'imp'),
    0xA8: ('TAY', 'imp'),
    0x98: ('TYA', 'imp'),
    0xBA: ('TSX', 'imp'),
    0x9A: ('TXS', 'imp'),
    # ---- jumps ----
    0x4C: ('JMP', 'abs'),
    0x20: ('JSR', 'abs'),
    # ---- branches ----
    0x90: ('BCC', 'rel'),
    0xB0: ('BCS', 'rel'),
    0xF0: ('BEQ', 'rel'),
    0xD0: ('BNE', 'rel'),
    0x30: ('BMI', 'rel'),
    0x10: ('BPL', 'rel'),
    0x50: ('BVC', 'rel'),
    0x70: ('BVS', 'rel'),
}

MODE_LENGTH = {
    'imp': 1,
    'imm': 2,
    'zp': 2,
    'zp,X': 2,
    'zp,Y': 2,
    'abs': 3,
    'abs,X': 3,
    'abs,Y': 3,
    'rel': 2,
}


def opcode_length(opcode: int) -> Optional[int]:
    """Byte length of the instruction with ``opcode``, or None if unsupported."""
    entry = OPCODES.get(opcode)
    if entry is None:
        return None
    return MODE_LENGTH[entry[1]]


@dataclass(frozen=True)
class Instruction:
    addr: int
    opcode: int
    length: int
    mnemonic: str
    mode: str
    text: str                 # full disassembly line without address, e.g. "LDA #$42"
    bytes: tuple

    @property
    def is_known(self) -> bool:
        return self.opcode in OPCODES


def _signed(value: int) -> int:
    return value - 256 if value >= 128 else value


def decode_at(get_byte: Callable[[int], int], addr: int) -> Optional[Instruction]:
    """Decode the instruction at ``addr``.

    ``get_byte`` is a callable returning the raw byte at an address.
    Returns None when the instruction cannot be decoded (e.g. out of range).
    """
    opcode = get_byte(addr)
    entry = OPCODES.get(opcode)
    if entry is None:
        length = 1
        raw = (opcode,)
        return Instruction(addr, opcode, length, '?', '?',
                           f'(unsupported) ${opcode:02X}', raw)

    mnemonic, mode = entry
    length = MODE_LENGTH[mode]
    try:
        raw = tuple(get_byte(addr + i) for i in range(length))
    except Exception:
        return None

    if mode == 'imp':
        text = mnemonic
    elif mode == 'imm':
        text = f'{mnemonic} #${raw[1]:02X}'
    elif mode == 'zp':
        text = f'{mnemonic} ${raw[1]:02X}'
    elif mode == 'zp,X':
        text = f'{mnemonic} ${raw[1]:02X},X'
    elif mode == 'abs':
        operand = raw[1] | (raw[2] << 8)
        text = f'{mnemonic} ${operand:04X}'
    elif mode == 'abs,X':
        operand = raw[1] | (raw[2] << 8)
        text = f'{mnemonic} ${operand:04X},X'
    elif mode == 'zp,Y':
        text = f'{mnemonic} ${raw[1]:02X},Y'
    elif mode == 'abs,Y':
        operand = raw[1] | (raw[2] << 8)
        text = f'{mnemonic} ${operand:04X},Y'
    elif mode == 'rel':
        offset = _signed(raw[1])
        target = (addr + length + offset) & 0xFFFF
        text = f'{mnemonic} ${target:04X}'
    else:
        text = mnemonic

    return Instruction(addr, opcode, length, mnemonic, mode, text, raw)


def instruction_listing(get_byte: Callable[[int], int], start: int,
                        count: int) -> List[Instruction]:
    """Decode ``count`` instructions starting at ``start``.

    Unsupported opcodes are included (length 1) so the listing stays dense;
    stop early only when the byte read fails.
    """
    listing: List[Instruction] = []
    addr = start
    for _ in range(count):
        try:
            inst = decode_at(get_byte, addr)
        except Exception:
            break
        if inst is None:
            break
        listing.append(inst)
        addr = (addr + inst.length) & 0xFFFF
    return listing
