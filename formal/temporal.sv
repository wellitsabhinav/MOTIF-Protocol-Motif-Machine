`default_nettype none
module temporal_properties #(parameter THRESHOLD = 3) (input wire clk);
    (* anyseq *) reg rst_n, clear, acquire, matching;
    localparam [15:0] LIMIT = 16'(THRESHOLD);
    localparam [63:0] QUALIFIER = (64'(THRESHOLD) << 37) | (64'd4 << 53) |
        (64'd3 << 13) | (64'd1 << 5) | (64'd15 << 9) | 64'd4;
    localparam [1:0] OBSERVING = 0, DISPATCHING = 1, EXECUTING = 2, FINISHED = 3;
    wire [15:0] count;
    wire started, done, fault;
    wire [3:0] pc;
    wire seed = rst_n && !clear && acquire && matching;

    motif_transaction dut (
        .clk(clk), .rst_n(rst_n), .clear_i(clear || acquire),
        .acquire_i(acquire && !clear), .run_i(1'b1),
        .rising_i(1'b0), .falling_i(1'b0), .bit_i(!matching),
        .lsb_i(1'b0), .transmit_i(1'b0), .program_i({{15{64'd6}}, QUALIFIER}),
        .rx_value_i(16'd0), .rx_count_i(4'd0), .rx_full_i(1'b0), .rx_last_slot_i(1'b0),
        .tx_value_i(8'd0), .tx_head_i(8'd0), .tx_next_head_i(8'd0),
        .tx_remaining_i(4'd0), .tx_empty_i(1'b1), .tx_single_i(1'b0),
        .settled_i(1'b0), .settled_bit_i(1'b0), .pc_o(pc), .fault_o(fault),
        .temporal_count_o(count), .temporal_started_o(started), .temporal_done_o(done)
    );

    reg past_valid = 0;
    reg [15:0] expected_count;
    reg [1:0] phase;
    always @* if ($initstate) assume(!rst_n);

    // Qualification stays visible through event capture and is consumed by
    // the registered executor on the next edge. Clear or acquisition can
    // replace the frame at any of these boundaries.
    always @(posedge clk) begin
        past_valid <= 1;
        if (!rst_n || clear || acquire) begin
            expected_count <= seed ? 16'd1 : 16'd0;
            phase <= seed && LIMIT == 1 ? DISPATCHING : OBSERVING;
        end else begin
            case (phase)
                OBSERVING: begin
                    expected_count <= matching ? expected_count + 1'b1 : 16'd0;
                    if (matching && expected_count == LIMIT - 1'b1)
                        phase <= DISPATCHING;
                end
                DISPATCHING: phase <= EXECUTING;
                EXECUTING: begin
                    expected_count <= 0;
                    phase <= FINISHED;
                end
                default: begin end
            endcase
        end
        if (past_valid) begin
            assert(pc == (phase == FINISHED ? 4'd1 : 4'd0));
            assert(count == expected_count && count <= LIMIT);
            assert(started == (expected_count != 0));
            assert(done == (phase == DISPATCHING || phase == EXECUTING));
            assert(!fault);
        end
    end
endmodule
`default_nettype wire
