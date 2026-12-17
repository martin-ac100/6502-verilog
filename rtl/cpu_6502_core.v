// cpu_6502_core.v - minimal MOS 6502 CPU core (subset instruction set).
//
// Implemented instructions (little-endian operands, flags: N V - B D I Z C):
//   Load/store : LDA (imm/zp/abs/zp,X/abs,X/abs,Y) LDX (imm/zp/abs/zp,Y/abs,Y)
//                LDY (imm/zp/abs/zp,X/abs,X) STA (zp/abs/zp,X/abs,X/abs,Y)
//                STX (zp/zp,Y/abs/abs,X)      STY (zp/abs/zp,X/abs,Y)
//   Index xfer : TAX TXA TAY TYA TSX TXS (implied; N/Z set except TXS)
//   Logic/arith: ADC SBC AND ORA EOR (imm/zp/abs/zp,X/abs,X)
//                CMP (imm/zp/abs/zp,X/abs,X) CPX (imm/zp/abs) CPY (imm/zp/abs)
//                BIT (zp/abs/zp,X/abs,X)
//   Inc/Dec    : INC DEC (zp / zp,X / abs / abs,X)
//   Index ops  : INX DEX INY DEY
//   Branches   : BCC BCS BEQ BNE BMI BPL BVC BVS (relative)
//   Flag ops   : CLC SEC CLI SEI CLV CLD SED
//   Misc       : NOP BRK RTI JMP JSR RTS PHA PLA PHP PLP
//
// Architecture: FSM with combinational bus outputs, transitions on the
// rising clock edge. States are held while rdy=0. Only the reset vector
// ($FFFC/$FFFD) and the BRK IRQ vector ($FFFE/$FFFF) are implemented;
// irq_n/nmi_n are accepted for interface compatibility only.
//
// Stack : hardwired page 1 ($0100-$01FF), grows downward.
//   push: mem[$0100+SP] = data; SP = SP-1
//   pop : SP = SP+1; data = mem[$0100+SP]
//   JSR  : pushes (PC-1) hi then lo (address of the last byte of JSR);
//          RTS loads PC = top(stack) + 1.
//   BRK  : pushes (PC+1) hi, lo, P|0x30; jumps to $FFFE/$FFFF; I is set.

module cpu_6502_core (
    input  wire        clk,
    input  wire        rst_n,
/* verilator lint_off UNUSEDSIGNAL */
    input  wire        irq_n,
    input  wire        nmi_n,
/* verilator lint_on UNUSEDSIGNAL */
    input  wire        rdy,
    output reg  [15:0] addr,
    input  wire [7:0]  data_in,
    output reg  [7:0]  data_out,
    output reg         rw,             // 1 = read, 0 = write
    // debug / inspection ports
    output reg  [15:0] pc,
    output reg  [7:0]  reg_a,
    output reg  [7:0]  reg_x,
    output reg  [7:0]  reg_y,
    output reg  [7:0]  reg_sp,
    output reg  [7:0]  reg_p,
    // debug / inspection ports (FSM visibility for cycle-stepping debuggers)
    output wire [3:0] dbg_state,
    output wire [7:0] dbg_opcode
);

    // ---- FSM states ----
    localparam ST_VEC_LO    = 4'd0;
    localparam ST_VEC_HI    = 4'd1;
    localparam ST_FETCH   = 4'd2;
    localparam ST_IMM     = 4'd3;
    localparam ST_ZP      = 4'd4;
    localparam ST_ABS_LO  = 4'd5;
    localparam ST_ABS_HI  = 4'd6;
    localparam ST_REL     = 4'd7;
    localparam ST_EXEC    = 4'd8;
    localparam ST_PUSH    = 4'd9;
    localparam ST_POP_SGL = 4'd10;
    localparam ST_RTS_LO  = 4'd11;
    localparam ST_RTS_HI  = 4'd12;
    localparam ST_RTI_P   = 4'd13;

    // exec_mode values for ST_EXEC
    localparam XM_IMM    = 3'd0;
    localparam XM_READ   = 3'd1;
    localparam XM_WRITE  = 3'd2;
    localparam XM_IMPLIED= 3'd3;
    localparam XM_BRANCH = 3'd4;

    reg [3:0]  st;

    reg [7:0]  opcode_reg;

    // FSM temporaries
    reg [15:0] tmp_addr;
    reg [7:0]  tmp_lo;
    reg [7:0]  tmp_byte;   // immediate byte
    reg [7:0]  tmp_offset; // branch offset
    reg [7:0]  vec_lo;
    reg [15:0] vector_addr;
    reg [2:0]  exec_mode;
    reg [7:0]  store_val;   // store data (stores)
    reg        is_store;
    reg        is_inc;      // INC (vs DEC)
    reg [1:0]  pop_kind;    // 0 = PLA, 1 = PLP
    reg [1:0]  push_kind;   // 0 = PHA, 1 = PHP, 2 = JSR, 3 = BRK
    reg [2:0]  push_stage;
    reg [7:0]  stack_byte;
    reg [7:0]  return_addr;

    wire carry_in = reg_p[0];

    // Expose the FSM state and the most recently fetched opcode so that
    // external debuggers can identify the instruction currently executing.
    assign dbg_state  = st;
    assign dbg_opcode = opcode_reg;
    wire zero_set = reg_p[1];
    wire neg_set  = reg_p[7];
    wire ovf_set  = reg_p[6];

    // ---- bus drive (combinational) ----
    always @(*) begin
        addr     = pc;
        data_out = 8'h00;
        rw       = 1'b1;
        case (st)
            ST_VEC_LO:             addr = vector_addr;
            ST_VEC_HI:             addr = vector_addr + 1'b1;
            ST_IMM, ST_ZP, ST_ABS_LO, ST_ABS_HI, ST_REL: addr = pc;
            ST_EXEC: begin
                case (exec_mode)
                    XM_IMM:    addr = pc;
                    XM_READ, XM_WRITE: addr = tmp_addr;
                    default:   addr = pc;
                endcase
            end
            ST_PUSH:           addr = {8'h01, reg_sp};
            ST_POP_SGL, ST_RTI_P: addr = {8'h01, reg_sp + 1'b1};
            ST_RTS_LO, ST_RTS_HI: addr = {8'h01, reg_sp + 1'b1};
            default:           addr = pc;
        endcase

        if (st == ST_PUSH) begin
            rw       = 1'b0;
            data_out = stack_byte;
        end else if (st == ST_EXEC && exec_mode == XM_WRITE) begin
            rw       = 1'b0;
            data_out = is_store ? store_val
                                 : (is_inc ? (data_in + 8'd1) : (data_in - 8'd1));
        end
    end

    // ---- FSM ----
    always @(posedge clk) begin
        if (!rst_n) begin
            pc          <= 16'h0000;
            reg_a       <= 8'h00;
            reg_x       <= 8'h00;
            reg_y       <= 8'h00;
            reg_sp      <= 8'hFD;
            reg_p       <= 8'h24;
            opcode_reg  <= 8'h00;
            tmp_addr    <= 16'h0000;
            tmp_lo      <= 8'h00;
            tmp_byte    <= 8'h00;
            tmp_offset  <= 8'h00;
            vec_lo      <= 8'h00;
            vector_addr <= 16'hFFFC;
            exec_mode   <= XM_IMPLIED;
            store_val   <= 8'h00;
            is_store    <= 1'b0;
            is_inc      <= 1'b0;
            pop_kind    <= 2'd0;
            push_kind   <= 2'd0;
            push_stage  <= 3'd0;
            stack_byte  <= 8'h00;
            return_addr <= 8'h00;
            st          <= ST_VEC_LO;
        end else if (rdy) begin
            case (st)
                // ===== vector fetch (reset vector or BRK IRQ vector) =====
                ST_VEC_LO: begin
                    vec_lo <= data_in;
                    st     <= ST_VEC_HI;
                end
                ST_VEC_HI: begin
                    pc <= {data_in, vec_lo};
                    st <= ST_FETCH;
                end

                // ===== opcode fetch / decode =====
                ST_FETCH: begin
                    opcode_reg <= data_in;
                    pc         <= pc + 16'd1;

                    // ---- store-info dispatch ----
                    case (data_in)
                        8'h85, 8'h84, 8'h86, 8'h8D, 8'h8E, 8'h8C,
                        8'h95, 8'h94, 8'h9D, 8'h96, 8'h9E, 8'h9C,
                        8'h99: begin
                            is_store <= 1'b1;
                            is_inc   <= 1'b0;
                            store_val <= (data_in == 8'h84 || data_in == 8'h8C ||
                                          data_in == 8'h94 || data_in == 8'h9C) ? reg_y :
                                        (data_in == 8'h86 || data_in == 8'h8E ||
                                          data_in == 8'h96 || data_in == 8'h9E) ? reg_x :
                                        reg_a;
                        end
                        8'hE6, 8'hEE, 8'hF6, 8'hFE: begin
                            is_store <= 1'b0;
                            is_inc   <= 1'b1;
                        end
                        8'hC6, 8'hCE, 8'hD6, 8'hDE: begin
                            is_store <= 1'b0;
                            is_inc   <= 1'b0;
                        end
                        default: begin
                            is_store  <= 1'b0;
                            is_inc    <= 1'b0;
                            store_val <= 8'h00;
                        end
                    endcase

                    // ---- operand dispatch ----
                    case (data_in)
                        // ---- implied ----
                        8'hE8, 8'hCA, 8'hC8, 8'h88, 8'hEA, 8'h48, 8'h08,
                        8'h68, 8'h28, 8'h60, 8'h00, 8'h40,
                        8'h18, 8'h38, 8'h58, 8'h78, 8'hB8, 8'hD8, 8'hF8,
                        8'hAA, 8'h8A, 8'hA8, 8'h98, 8'hBA, 8'h9A: begin
                            exec_mode <= XM_IMPLIED;
                            st        <= ST_EXEC;
                        end
                        // ---- jumps ----
                        8'h4C, 8'h20: begin
                            exec_mode <= XM_IMPLIED;
                            st        <= ST_ABS_LO;
                        end
                        // ---- immediate ----
                        8'hA9, 8'hA2, 8'hA0, 8'h69, 8'hE9, 8'h29, 8'h09, 8'h49,
                        8'hC9, 8'hE0, 8'hC0: begin
                            exec_mode <= XM_IMM;
                            st        <= ST_IMM;
                        end
                        // ---- zero-page reads ----
                        8'hA5, 8'hA6, 8'hA4, 8'h65, 8'h25, 8'h05, 8'h45, 8'hE5,
                        8'h24, 8'hC5, 8'hE4, 8'hC4,
                        8'hB5, 8'h75, 8'h35, 8'h15, 8'h55, 8'hF5, 8'hD5, 8'h34,
                        8'hB4, 8'hB6: begin
                            exec_mode <= XM_READ;
                            st        <= ST_ZP;
                        end
                        // ---- zero-page writes (stores, inc/dec) ----
                        8'hE6, 8'hC6, 8'hF6, 8'hD6,
                        8'h85, 8'h84, 8'h86, 8'h95, 8'h94, 8'h96: begin
                            exec_mode <= XM_WRITE;
                            st        <= ST_ZP;
                        end
                        // ---- absolute reads ----
                        8'hAD, 8'hAE, 8'hAC, 8'h6D, 8'h2D, 8'h0D, 8'h4D, 8'hED,
                        8'hCD, 8'hEC, 8'hCC, 8'h2C, 8'hBE, 8'hBC, 8'hB9,
                        8'hBD, 8'h7D, 8'hFD, 8'h3D, 8'h1D, 8'h5D, 8'h3C, 8'hDD: begin
                            exec_mode <= XM_READ;
                            st        <= ST_ABS_LO;
                        end
                        // ---- absolute writes (stores, inc/dec) ----
                        8'hEE, 8'hCE, 8'h8D, 8'h8E, 8'h8C, 8'h9C,
                        8'hFE, 8'hDE, 8'h9D, 8'h9E, 8'h99: begin
                            exec_mode <= XM_WRITE;
                            st        <= ST_ABS_LO;
                        end
                        // ---- branches ----
                        8'h90, 8'hB0, 8'hF0, 8'hD0, 8'h30, 8'h10, 8'h50, 8'h70: begin
                            exec_mode <= XM_BRANCH;
                            st        <= ST_REL;
                        end
                        default: begin
                            exec_mode <= XM_IMPLIED;
                            st        <= ST_EXEC;
                        end
                    endcase
                end

                // ===== immediate byte fetch =====
                ST_IMM: begin
                    tmp_byte <= data_in;
                    pc       <= pc + 16'd1;
                    st       <= ST_EXEC;
                end

                // ===== zero-page operand fetch =====
                ST_ZP: begin
                    case (opcode_reg)
                        8'hB5, 8'h75, 8'h35, 8'h15, 8'h55, 8'hF5, 8'hF6,
                        8'hD6, 8'h95, 8'h94, 8'hD5, 8'h34, 8'hB4: begin
                            tmp_addr <= {8'h00, (data_in + reg_x) & 8'hFF};
                        end
                        8'hB6, 8'h96: begin
                            tmp_addr <= {8'h00, (data_in + reg_y) & 8'hFF};
                        end
                        default: begin
                            tmp_addr <= {8'h00, data_in};
                        end
                    endcase
                    pc <= pc + 16'd1;
                    st <= ST_EXEC;
                end

                // ===== absolute operand fetch =====
                ST_ABS_LO: begin
                    tmp_lo <= data_in;
                    pc     <= pc + 16'd1;
                    st     <= ST_ABS_HI;
                end
                ST_ABS_HI: begin
                    case (opcode_reg)
                        8'hBD, 8'h7D, 8'hFD, 8'hFE, 8'hDE, 8'h9D, 8'h9E,
                        8'h3D, 8'h1D, 8'h5D, 8'h3C, 8'hDD, 8'hBC: begin
                            tmp_addr <= {data_in, tmp_lo} + {8'h00, reg_x};
                        end
                        8'hBE, 8'hB9, 8'h9C, 8'h99: begin
                            tmp_addr <= {data_in, tmp_lo} + {8'h00, reg_y};
                        end
                        default: begin
                            tmp_addr <= {data_in, tmp_lo};
                        end
                    endcase
                    pc <= pc + 16'd1;
                    st <= ST_EXEC;
                end

                // ===== relative offset fetch =====
                ST_REL: begin
                    tmp_offset <= data_in;
                    pc         <= pc + 16'd1;
                    st         <= ST_EXEC;
                end

                // ===== execution =====
                ST_EXEC: begin
                    case (exec_mode)
                        XM_IMM, XM_READ: begin
                            reg [7:0]  opval;
                            reg [8:0]  new_sum;
                            reg [7:0]  new_val;
                            opval = (exec_mode == XM_IMM) ? tmp_byte : data_in;
                            case (opcode_reg)
                                8'hA9, 8'hA5, 8'hAD, 8'hB5, 8'hBD, 8'hB9: begin // LDA
                                    reg_a   <= opval;
                                    reg_p[7] <= opval[7];
                                    reg_p[1] <= (opval == 8'h00);
                                end
                                8'hA2, 8'hA6, 8'hAE, 8'hB6, 8'hBE: begin // LDX
                                    reg_x   <= opval;
                                    reg_p[7] <= opval[7];
                                    reg_p[1] <= (opval == 8'h00);
                                end
                                8'hA0, 8'hA4, 8'hAC, 8'hB4, 8'hBC: begin // LDY
                                    reg_y   <= opval;
                                    reg_p[7] <= opval[7];
                                    reg_p[1] <= (opval == 8'h00);
                                end
                                8'h69, 8'h65, 8'h6D, 8'h75, 8'h7D: begin // ADC
                                    new_sum = {1'b0, reg_a} + {1'b0, opval} + {8'b00000000, carry_in};
                                    new_val = new_sum[7:0];
                                    reg_a   <= new_val;
                                    reg_p[7] <= new_val[7];
                                    reg_p[1] <= (new_val == 8'h00);
                                    reg_p[0] <= new_sum[8];
                                    reg_p[6] <= (reg_a[7] ^ new_val[7]) & (opval[7] ^ new_val[7]);
                                end
                                8'hE9, 8'hE5, 8'hED, 8'hF5, 8'hFD: begin // SBC = ADC(~opval)
                                    new_sum = {1'b0, reg_a} + {1'b0, ~opval} + {8'b00000000, carry_in};
                                    new_val = new_sum[7:0];
                                    reg_a   <= new_val;
                                    reg_p[7] <= new_val[7];
                                    reg_p[1] <= (new_val == 8'h00);
                                    reg_p[0] <= new_sum[8];
                                    reg_p[6] <= (reg_a[7] ^ new_val[7]) & (~opval[7] ^ new_val[7]);
                                end
                                8'h29, 8'h25, 8'h35, 8'h2D, 8'h3D: begin // AND
                                    new_val = reg_a & opval;
                                    reg_a   <= new_val;
                                    reg_p[7] <= new_val[7];
                                    reg_p[1] <= (new_val == 8'h00);
                                end
                                8'h09, 8'h05, 8'h15, 8'h0D, 8'h1D: begin // ORA
                                    new_val = reg_a | opval;
                                    reg_a   <= new_val;
                                    reg_p[7] <= new_val[7];
                                    reg_p[1] <= (new_val == 8'h00);
                                end
                                8'h49, 8'h45, 8'h55, 8'h4D, 8'h5D: begin // EOR
                                    new_val = reg_a ^ opval;
                                    reg_a   <= new_val;
                                    reg_p[7] <= new_val[7];
                                    reg_p[1] <= (new_val == 8'h00);
                                end
                                8'hC9, 8'hC5, 8'hCD, 8'hD5, 8'hDD: begin // CMP
                                    new_val = reg_a - opval;
                                    reg_p[7] <= new_val[7];
                                    reg_p[1] <= (new_val == 8'h00);
                                    reg_p[0] <= (reg_a >= opval);
                                end
                                8'hE0, 8'hE4, 8'hEC: begin // CPX
                                    new_val = reg_x - opval;
                                    reg_p[7] <= new_val[7];
                                    reg_p[1] <= (new_val == 8'h00);
                                    reg_p[0] <= (reg_x >= opval);
                                end
                                8'hC0, 8'hC4, 8'hCC: begin // CPY
                                    new_val = reg_y - opval;
                                    reg_p[7] <= new_val[7];
                                    reg_p[1] <= (new_val == 8'h00);
                                    reg_p[0] <= (reg_y >= opval);
                                end
                                8'h24, 8'h34, 8'h2C, 8'h3C: begin // BIT
                                    reg_p[7] <= opval[7];
                                    reg_p[6] <= opval[6];
                                    reg_p[1] <= ((reg_a & opval) == 8'h00);
                                end
                                default: st <= ST_FETCH;
                            endcase
                            st <= ST_FETCH;
                        end

                        XM_WRITE: begin
                            reg [7:0] new_val;
                            if (is_store) begin
                                // plain store: RAM update is combinational
                                st <= ST_FETCH;
                            end else begin
                                // INC / DEC — flags from the new value
                                new_val = is_inc ? (data_in + 8'd1) : (data_in - 8'd1);
                                reg_p[7] <= new_val[7];
                                reg_p[1] <= (new_val == 8'h00);
                                st <= ST_FETCH;
                            end
                        end

                        XM_IMPLIED: begin
                            reg [7:0] new_val;
                            case (opcode_reg)
                                8'hE8: begin // INX
                                    new_val = reg_x + 8'd1;
                                    reg_x   <= new_val;
                                    reg_p[7] <= new_val[7];
                                    reg_p[1] <= (new_val == 8'h00);
                                    st      <= ST_FETCH;
                                end
                                8'hCA: begin // DEX
                                    new_val = reg_x - 8'd1;
                                    reg_x   <= new_val;
                                    reg_p[7] <= new_val[7];
                                    reg_p[1] <= (new_val == 8'h00);
                                    st      <= ST_FETCH;
                                end
                                8'hC8: begin // INY
                                    new_val = reg_y + 8'd1;
                                    reg_y   <= new_val;
                                    reg_p[7] <= new_val[7];
                                    reg_p[1] <= (new_val == 8'h00);
                                    st      <= ST_FETCH;
                                end
                                8'h88: begin // DEY
                                    new_val = reg_y - 8'd1;
                                    reg_y   <= new_val;
                                    reg_p[7] <= new_val[7];
                                    reg_p[1] <= (new_val == 8'h00);
                                    st      <= ST_FETCH;
                                end
                                8'hAA, 8'h8A: begin // TAX / TXA
                                    new_val = reg_x;
                                    reg_a   <= new_val;
                                    reg_p[7] <= new_val[7];
                                    reg_p[1] <= (new_val == 8'h00);
                                    st      <= ST_FETCH;
                                end
                                8'hA8: begin // TAY
                                    new_val = reg_x;
                                    reg_y   <= new_val;
                                    reg_p[7] <= new_val[7];
                                    reg_p[1] <= (new_val == 8'h00);
                                    st      <= ST_FETCH;
                                end
                                8'h98: begin // TYA
                                    new_val = reg_y;
                                    reg_a   <= new_val;
                                    reg_p[7] <= new_val[7];
                                    reg_p[1] <= (new_val == 8'h00);
                                    st      <= ST_FETCH;
                                end
                                8'hBA: begin // TSX
                                    new_val = reg_sp;
                                    reg_x   <= new_val;
                                    reg_p[7] <= new_val[7];
                                    reg_p[1] <= (new_val == 8'h00);
                                    st      <= ST_FETCH;
                                end
                                8'h9A: begin // TXS (leaves flags untouched)
                                    reg_sp <= reg_x;
                                    st     <= ST_FETCH;
                                end
                                8'hEA: begin // NOP
                                    st <= ST_FETCH;
                                end
                                8'h48: begin // PHA
                                    stack_byte <= reg_a;
                                    push_kind  <= 2'd0;
                                    push_stage <= 3'd0;
                                    st         <= ST_PUSH;
                                end
                                8'h08: begin // PHP
                                    stack_byte <= reg_p | 8'h30;
                                    push_kind  <= 2'd1;
                                    push_stage <= 3'd0;
                                    st         <= ST_PUSH;
                                end
                                8'h68: begin // PLA
                                    pop_kind <= 2'd0;
                                    st      <= ST_POP_SGL;
                                end
                                8'h28: begin // PLP
                                    pop_kind <= 2'd1;
                                    st      <= ST_POP_SGL;
                                end
                                8'h60: begin // RTS
                                    st <= ST_RTS_LO;
                                end
                                8'h00: begin // BRK
                                    reg [15:0] ret_addr;
                                    ret_addr   = pc + 16'd1;
                                    return_addr <= ret_addr[7:0];
                                    stack_byte  <= ret_addr[15:8];
                                    push_kind   <= 2'd3;
                                    push_stage  <= 3'd0;
                                    st          <= ST_PUSH;
                                end
                                8'h18: begin // CLC
                                    reg_p[0] <= 1'b0;
                                    st       <= ST_FETCH;
                                end
                                8'h38: begin // SEC
                                    reg_p[0] <= 1'b1;
                                    st       <= ST_FETCH;
                                end
                                8'h58: begin // CLI
                                    reg_p[2] <= 1'b0;
                                    st       <= ST_FETCH;
                                end
                                8'h78: begin // SEI
                                    reg_p[2] <= 1'b1;
                                    st       <= ST_FETCH;
                                end
                                8'hB8: begin // CLV
                                    reg_p[6] <= 1'b0;
                                    st       <= ST_FETCH;
                                end
                                8'hD8: begin // CLD
                                    reg_p[3] <= 1'b0;
                                    st       <= ST_FETCH;
                                end
                                8'hF8: begin // SED
                                    reg_p[3] <= 1'b1;
                                    st       <= ST_FETCH;
                                end
                                8'h40: begin // RTI
                                    st <= ST_RTI_P;
                                end
                                8'h4C: begin // JMP abs
                                    pc <= tmp_addr;
                                    st <= ST_FETCH;
                                end
                                8'h20: begin // JSR abs
                                    reg [15:0] ret_addr;
                                    ret_addr   = pc - 16'd1;
                                    return_addr <= ret_addr[7:0];
                                    stack_byte <= ret_addr[15:8];
                                    push_kind  <= 2'd2;
                                    push_stage <= 3'd0;
                                    st         <= ST_PUSH;
                                end
                                default: st <= ST_FETCH; // unsupported: NOP behavior
                            endcase
                        end

                        XM_BRANCH: begin
                            reg [15:0] off16;
                            reg        taken;
                            off16 = tmp_offset[7] ? {8'hFF, tmp_offset}
                                               : {8'h00, tmp_offset};
                            taken = (opcode_reg == 8'h90 && !carry_in) || // BCC
                                    (opcode_reg == 8'hB0 &&  carry_in) || // BCS
                                    (opcode_reg == 8'hF0 &&  zero_set) || // BEQ
                                    (opcode_reg == 8'hD0 && !zero_set) || // BNE
                                    (opcode_reg == 8'h30 &&  neg_set)  || // BMI
                                    (opcode_reg == 8'h10 && !neg_set)  || // BPL
                                    (opcode_reg == 8'h50 && !ovf_set)  || // BVC
                                    (opcode_reg == 8'h70 &&  ovf_set);     // BVS
                            if (taken) begin
                                pc <= pc + off16;
                            end
                            st <= ST_FETCH;
                        end

                        default: st <= ST_FETCH;
                    endcase
                end

                // ===== stack push =====
                ST_PUSH: begin
                    reg_sp     <= reg_sp - 8'd1;
                    push_stage <= push_stage + 3'd1;
                    case (push_kind)
                        2'd0, 2'd1: begin // PHA / PHP: single push
                            st <= ST_FETCH;
                        end
                        2'd2: begin // JSR: push hi then lo
                            if (push_stage == 3'd0) begin
                                stack_byte <= return_addr;
                                st         <= ST_PUSH;
                            end else begin
                                pc <= tmp_addr; // target
                                st <= ST_FETCH;
                            end
                        end
                        2'd3: begin // BRK: push hi, lo, status, then jump
                            if (push_stage == 3'd0) begin
                                stack_byte <= return_addr;
                                st         <= ST_PUSH;
                            end else if (push_stage == 3'd1) begin
                                stack_byte <= reg_p | 8'h30;
                                st         <= ST_PUSH;
                            end else begin
                                vector_addr <= 16'hFFFE;
                                reg_p       <= reg_p | 8'h04; // set I flag
                                st          <= ST_VEC_LO;
                            end
                        end
                        default: st <= ST_FETCH;
                    endcase
                end

                // ===== single-byte stack pop =====
                ST_POP_SGL: begin
                    reg_sp <= reg_sp + 8'd1;
                    case (pop_kind)
                        2'd0: begin // PLA
                            reg_a   <= data_in;
                            reg_p[7] <= data_in[7];
                            reg_p[1] <= (data_in == 8'h00);
                        end
                        2'd1: begin // PLP
                            reg_p <= (data_in & ~8'h10) | 8'h20;
                        end
                        default: ;
                    endcase
                    st <= ST_FETCH;
                end

                // ===== RTI pops the status byte =====
                ST_RTI_P: begin
                    reg_sp <= reg_sp + 8'd1;
                    reg_p   <= (data_in & ~8'h10) | 8'h20;
                    st      <= ST_RTS_LO;
                end

                // ===== RTS / RTI pops =====
                ST_RTS_LO: begin
                    tmp_lo <= data_in;
                    reg_sp <= reg_sp + 8'd1;
                    st     <= ST_RTS_HI;
                end
                ST_RTS_HI: begin
                    reg_sp <= reg_sp + 8'd1;
                    // RTI restores the exact vector (no +1); RTS adds 1.
                    pc     <= {data_in, tmp_lo} +
                              (opcode_reg == 8'h40 ? 16'd0 : 16'd1);
                    st     <= ST_FETCH;
                end

                default: st <= ST_FETCH;
            endcase
        end
    end

endmodule
