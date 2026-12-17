// mmio_uart.v - simple memory-mapped UART.
//
// The SoC address decoder feeds this device a `sel` register offset
// (address bits 1:0 of the bus) and chip-select (ce) for the range
// 0x8000-0x80FF. Registers:
//   0x8000  Status (read)      bit0 = TX ready (TX queue not full)
//                               bit1 = RX available (RX queue not empty)
//   0x8001  TX data (write)    pushes a byte onto the TX queue
//                               (read returns 0x00)
//   0x8002  RX data (read)     pops a byte off the RX queue; returns 0x00 when empty
//                               (write is ignored)
//   0x8003  reserved, returns 0x00
//
// The RX queue is filled by the simulation harness (backdoor access to
// rx_queue/rx_tail/rx_count via /* verilator public_flat_rw */). The TX
// queue is drained the same way. The CPU only reads/writes the documented
// registers above.

module mmio_uart (
    input  wire        clk,
    input  wire        rst_n,
    input  wire        ce,
    input  wire        we,
    input  wire [1:0]  sel,        // address bits [1:0] of the bus
    input  wire [7:0]  din,
    output reg  [7:0]  dout
);

    localparam TX_DEPTH = 64;
    localparam RX_DEPTH = 64;

    // ---- TX queue (bytes the CPU writes, drained by the harness) ----
    // Exposed to the simulation harness via backdoor (public_flat_rw).
    reg [7:0]  tx_queue [0:TX_DEPTH-1] /* verilator public_flat_rw */;
    reg [5:0]  tx_head /* verilator public_flat_rw */, tx_tail /* verilator public_flat_rw */;
    reg [6:0]  tx_count /* verilator public_flat_rw */;

    // ---- RX queue (bytes injected by the harness, drained by the CPU) ----
    // The harness writes rx_queue/rx_tail/rx_count (backdoor); the RTL consumes
    // bytes from rx_head (updated on every read of 0x8002).
    reg [5:0]  rx_head;
    reg [7:0]  rx_queue [0:RX_DEPTH-1] /* verilator public_flat_rw */;
    reg [5:0]  rx_tail /* verilator public_flat_rw */;
    reg [6:0]  rx_count /* verilator public_flat_rw */;

    // ---- reset + synchronous writes/pops ----
    always @(posedge clk) begin
        if (!rst_n) begin
            tx_head  <= 6'd0;
            tx_tail  <= 6'd0;
            tx_count <= 7'd0;
            rx_head  <= 6'd0;
            rx_tail  <= 6'd0;
            rx_count <= 7'd0;
        end else if (ce) begin
            if (we) begin
                if (sel == 2'd1 && tx_count < 7'd64) begin
                    tx_queue[tx_tail] <= din;
                    tx_tail            <= (tx_tail == 6'd63) ? 6'd0 : tx_tail + 1'b1;
                    tx_count           <= tx_count + 1'b1;
                end
            end else if (sel == 2'd2 && rx_count > 0) begin
                rx_head  <= (rx_head == 6'd63) ? 6'd0 : rx_head + 1'b1;
                rx_count <= rx_count - 1'b1;
            end
        end
    end

    // ---- combinational read ----
    always @(*) begin
        case (sel)
            2'd0: begin
                dout = 8'b00000000;
                if (tx_count < 7'd64) dout[0] = 1'b1;  // TX ready
                if (rx_count > 0)    dout[1] = 1'b1;  // RX available
            end
            2'd1: dout = 8'h00;
            2'd2: dout = (rx_count > 0) ? rx_queue[rx_head] : 8'h00;
            default: dout = 8'h00;
        endcase
        if (!rst_n || !ce) dout = 8'h00;
    end

endmodule
