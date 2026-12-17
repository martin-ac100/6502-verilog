// soc_6502.v - top-level MOS 6502 mini computer.
//
// Integrates the CPU core, 64 KB RAM ($0000-$7FFF / $8000-$80FF MMIO) and
// the memory-mapped UART. Address decoding (16-bit bus):
//   0x8000-0x80FF -> mmio_uart (sel = address bits [1:0])
//   everything else -> ram_64k
//
// The CPU drives the 16-bit address bus; data is read combinationally from
// the selected device and written synchronously on the rising clock edge.
// The CPU is always ready (rdy = 1); irq_n/nmi_n are accepted for interface
// compatibility and are not implemented (reset and BRK are the only vector
// sources).
//
// Debug/inspection ports (pc, a, x, y, sp, p) are wired straight from the
// core. cycle_count increments on every enabled clock edge.
//
module soc_6502 (
    input  wire        clk,
    input  wire        rst_n,
    // bus signals (driven by the CPU; exposed for inspection)
    output wire [15:0] addr,
    output wire [7:0]  data_out,
    output wire        rw,             // 1 = read, 0 = write
    output wire [7:0]  data_in,        // bus read data returned to the CPU
    // debug / inspection ports
    output wire [15:0] pc,
    output wire [7:0]  reg_a,
    output wire [7:0]  reg_x,
    output wire [7:0]  reg_y,
    output wire [7:0]  reg_sp,
    output wire [7:0]  reg_p,
    output wire [31:0] cycle_count,
    output wire [3:0]  dbg_state,
    output wire [7:0]  dbg_opcode
);

    wire        cpu_rw;
    wire [15:0] cpu_addr;
    wire [7:0]  cpu_data_out;
    wire [7:0]  cpu_data_in;

    cpu_6502_core u_cpu (
        .clk        (clk),
        .rst_n      (rst_n),
        .irq_n      (1'b1),          // not implemented
        .nmi_n      (1'b1),          // not implemented
        .rdy        (1'b1),          // always ready
        .addr       (cpu_addr),
        .data_in    (cpu_data_in),
        .data_out   (cpu_data_out),
        .rw         (cpu_rw),
        .pc         (pc),
        .reg_a      (reg_a),
        .reg_x      (reg_x),
        .reg_y      (reg_y),
        .reg_sp     (reg_sp),
        .reg_p      (reg_p),
        .dbg_state  (dbg_state),
        .dbg_opcode (dbg_opcode)
    );

    // ---- address decode ----
    wire mmio_sel = (cpu_addr[15:8] == 8'h80);
    wire ram_ce   = !mmio_sel;
    wire mmio_ce  =  mmio_sel;

    wire [7:0] ram_dout;
    wire [7:0] mmio_dout;

    ram_64k u_ram (
        .clk   (clk),
        .rst_n (rst_n),
        .ce    (ram_ce),
        .we    (!cpu_rw && ram_ce),
        .addr  (cpu_addr),
        .din   (cpu_data_out),
        .dout  (ram_dout)
    );

    mmio_uart u_uart (
        .clk   (clk),
        .rst_n (rst_n),
        .ce    (mmio_ce),
        .we    (!cpu_rw && mmio_ce),
        .sel   (cpu_addr[1:0]),
        .din   (cpu_data_out),
        .dout  (mmio_dout)
    );

    assign cpu_data_in = mmio_ce ? mmio_dout : ram_dout;

    assign addr     = cpu_addr;
    assign data_out = cpu_data_out;
    assign rw       = cpu_rw;
    assign data_in  = cpu_data_in;

    // ---- cycle counter ----
    reg [31:0] cycle_count_reg;
    always @(posedge clk) begin
        if (rst_n)
            cycle_count_reg <= cycle_count_reg + 32'd1;
        else
            cycle_count_reg <= 32'd0;
    end
    assign cycle_count = cycle_count_reg;

endmodule

