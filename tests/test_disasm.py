"""Unit tests for the 6502 disassembler."""

from tui.disasm import (
    Instruction,
    decode_at,
    instruction_listing,
    opcode_length,
)


def mem(bytes_, base=0x10):
    values = bytes(bytes_)
    def get(addr):
        idx = addr - base
        return values[idx] if 0 <= idx < len(values) else 0x00
    return get


def test_opcode_length_known_and_unknown():
    assert opcode_length(0xA9) == 2      # LDA imm
    assert opcode_length(0xE8) == 1      # INX
    assert opcode_length(0xAD) == 3      # LDA abs
    assert opcode_length(0xF0) == 2      # BEQ rel
    assert opcode_length(0xFF) is None
    assert opcode_length(0x4C) == 3      # JMP abs


def test_decode_imm_text():
    inst = decode_at(mem([0xA9, 0x42]), 0x10)
    assert inst.text == "LDA #$42"
    assert inst.mnemonic == "LDA"
    assert inst.mode == "imm"
    assert inst.length == 2
    assert inst.bytes == (0xA9, 0x42)


def test_decode_zp_abs_and_rel():
    assert decode_at(mem([0xA5, 0x42]), 0x10).text == "LDA $42"
    assert decode_at(mem([0xAD, 0x34, 0x12]), 0x10).text == "LDA $1234"

    # BEQ +4 from $0012: target = $0012 + 2 + 4 = $0018
    inst = decode_at(mem([0xF0, 0x04], base=0x12), 0x12)
    assert inst.text == "BEQ $0018"


def test_decode_rel_negative_offset():
    # BNE -2 from $0012: target = $0014 - 2 = $0012
    inst = decode_at(mem([0xD0, 0xFE], base=0x12), 0x12)
    assert inst.text == "BNE $0012"


def test_decode_zp_and_abs_indexed():
    assert decode_at(mem([0xB5, 0x42]), 0x10).text == "LDA $42,X"
    assert decode_at(mem([0xBD, 0x34, 0x12]), 0x10).text == "LDA $1234,X"


def test_decode_unsupported_opcode():
    inst = decode_at(mem([0xFF]), 0x10)
    assert inst.is_known is False
    assert "unsupported" in inst.text
    assert inst.length == 1


def test_instruction_listing_walks():
    # LDA #$01 ; NOP ; LDA #$02
    inst_list = instruction_listing(
        mem([0xA9, 0x01, 0xEA, 0xA9, 0x02], base=0x10), 0x10, 3
    )
    assert [i.text for i in inst_list] == ["LDA #$01", "NOP", "LDA #$02"]
    assert [i.addr for i in inst_list] == [0x10, 0x12, 0x13]


def test_instruction_listing_handles_unknown():
    inst_list = instruction_listing(mem([0xFF, 0xEA], base=0x10), 0x10, 2)
    assert inst_list[0].is_known is False
    assert inst_list[1].text == "NOP"


def test_decode_new_opcodes():
    assert decode_at(mem([0xC9, 0x0F]), 0x10).text == "CMP #$0F"
    assert decode_at(mem([0xC5, 0x30]), 0x10).text == "CMP $30"
    assert decode_at(mem([0xCD, 0x00, 0x20]), 0x10).text == "CMP $2000"
    assert decode_at(mem([0xD5, 0x30]), 0x10).text == "CMP $30,X"
    assert decode_at(mem([0xDD, 0x01, 0x20]), 0x10).text == "CMP $2001,X"

    assert decode_at(mem([0xE0, 0x0F]), 0x10).text == "CPX #$0F"
    assert decode_at(mem([0xE4, 0x30]), 0x10).text == "CPX $30"
    assert decode_at(mem([0xEC, 0x00, 0x20]), 0x10).text == "CPX $2000"

    assert decode_at(mem([0xC0, 0x0F]), 0x10).text == "CPY #$0F"
    assert decode_at(mem([0xC4, 0x30]), 0x10).text == "CPY $30"
    assert decode_at(mem([0xCC, 0x00, 0x20]), 0x10).text == "CPY $2000"

    assert decode_at(mem([0x24, 0x30]), 0x10).text == "BIT $30"
    assert decode_at(mem([0x2C, 0x00, 0x20]), 0x10).text == "BIT $2000"
    assert decode_at(mem([0x34, 0x30]), 0x10).text == "BIT $30,X"
    assert decode_at(mem([0x3C, 0x00, 0x20]), 0x10).text == "BIT $2000,X"


def test_decode_zp_y_and_abs_y_modes():
    assert decode_at(mem([0xB6, 0x30]), 0x10).text == "LDX $30,Y"
    assert decode_at(mem([0xBE, 0x00, 0x20]), 0x10).text == "LDX $2000,Y"
    assert decode_at(mem([0xB4, 0x30]), 0x10).text == "LDY $30,X"
    assert decode_at(mem([0xBC, 0x00, 0x20]), 0x10).text == "LDY $2000,X"
    assert decode_at(mem([0x9C, 0x00, 0x20]), 0x10).text == "STY $2000,Y"
    assert decode_at(mem([0x96, 0x30]), 0x10).text == "STX $30,Y"
    assert decode_at(mem([0x9E, 0x00, 0x20]), 0x10).text == "STX $2000,X"
    assert decode_at(mem([0x9D, 0x00, 0x20]), 0x10).text == "STA $2000,X"


def test_decode_sta_abs_y_and_transfers():
    assert decode_at(mem([0x99, 0x34, 0x20]), 0x10).text == "STA $2034,Y"
    assert opcode_length(0x99) == 3
    assert opcode_length(0x96) == 2
    assert decode_at(mem([0xAA]), 0x10).text == "TAX"
    assert decode_at(mem([0x8A]), 0x10).text == "TXA"
    assert decode_at(mem([0xA8]), 0x10).text == "TAY"
    assert decode_at(mem([0x98]), 0x10).text == "TYA"
    assert decode_at(mem([0xBA]), 0x10).text == "TSX"
    assert decode_at(mem([0x9A]), 0x10).text == "TXS"
    assert opcode_length(0xAA) == 1


def test_decode_flag_and_misc_implied():
    assert decode_at(mem([0x18]), 0x10).text == "CLC"
    assert decode_at(mem([0x38]), 0x10).text == "SEC"
    assert decode_at(mem([0x58]), 0x10).text == "CLI"
    assert decode_at(mem([0x78]), 0x10).text == "SEI"
    assert decode_at(mem([0xB8]), 0x10).text == "CLV"
    assert decode_at(mem([0xD8]), 0x10).text == "CLD"
    assert decode_at(mem([0xF8]), 0x10).text == "SED"
    assert decode_at(mem([0x40]), 0x10).text == "RTI"


def test_opcode_length_new_opcodes():
    assert opcode_length(0xC9) == 2
    assert opcode_length(0xDD) == 3
    assert opcode_length(0xD5) == 2
    assert opcode_length(0xC0) == 2
    assert opcode_length(0xCC) == 3
    assert opcode_length(0x24) == 2
    assert opcode_length(0x3C) == 3
    assert opcode_length(0xB6) == 2
    assert opcode_length(0xBE) == 3
    assert opcode_length(0x96) == 2
    assert opcode_length(0x9E) == 3
    assert opcode_length(0x9C) == 3
    assert opcode_length(0x18) == 1
    assert opcode_length(0x40) == 1
