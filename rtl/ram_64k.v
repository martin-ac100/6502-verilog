// ram_64k.v - 64 KB byte-addressable memory ($0000-$FFFF).
//
// The model is synchronous: writes apply on the rising clock edge,
// reads are combinational. rst_n is accepted for interface consistency;
// on reset the read port is forced to 0x00 and writes are suppressed.
// Memory contents persist across reset (a program loaded before reset
// survives it).

module ram_64k (
    input  wire        clk,
    input  wire        rst_n,
    input  wire        ce,
    input  wire        we,
    input  wire [15:0] addr,
    input  wire [7:0]  din,
    output wire [7:0]  dout
);

    // Exposed to the simulation harness (backdoor). Not read/written by RTL.
    reg  [7:0] mem [0:65535] /* verilator public_flat_rw */;

    // Initialize memory to 0x00. $readmemh can be used by any testbench
    // that drives this module (it is copied from the design as-is and is
    // accessible here unchanged).
    integer i;
    initial begin
        for (i = 0; i < 65536; i = i + 1)
            mem[i] = 8'h00;
    end

    // Combinational read.
    assign dout = (rst_n && ce) ? mem[addr] : 8'h00;

    // Synchronous write.
    always @(posedge clk) begin
        if (rst_n && ce && we)
            mem[addr] <= din;
    end

endmodule
