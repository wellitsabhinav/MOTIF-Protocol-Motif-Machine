`default_nettype none
module motif_sequencer_host (
    input wire clk, rst_n, selected_i, running_i, enable_i,
    input wire host_write_i, host_pop_i,
    input wire [7:0] host_address_i, host_data_i,
    input wire [12:0] pins_i,
    input wire [7:0] open_drain_i,
    input wire [15:0] watchdog_i,
    output wire [7:0] rx_data_o, status_o, diagnostics_o, program_byte_o,
    output wire [14:0] ownership_o,
    output wire [2:0] rx_count_o, tx_count_o,
    output wire [14:0] pad_data_o, pad_oe_o,
    output wire active_o
);
    localparam [7:0] TX_DATA = 8'h10, OWN_LOW = 8'h18, OWN_HIGH = 8'h19;

    reg [14:0] ownership;
    reg rejected;
    reg [23:0] staged_word;
    reg [4:0] staged_address;
    reg [1:0] load_phase;
    wire write_program = host_write_i && selected_i && host_address_i[7];
    wire [4:0] word_address = host_address_i[6:2];
    wire [1:0] byte_offset = host_address_i[1:0];
    wire in_sequence = word_address == staged_address && byte_offset == load_phase;
    // The last byte commits the whole word. A partial SPI upload leaves the old word intact.
    wire commit_word = write_program && !running_i && byte_offset == 3 && in_sequence &&
                       host_data_i[7:1] == 0;

    always @(posedge clk) begin
        if (!rst_n) begin
            ownership <= 0;
            rejected <= 0;
            staged_word <= 0;
            staged_address <= 0;
            load_phase <= 0;
        end else begin
            if (!selected_i || running_i) load_phase <= 0;
            if (host_write_i && host_address_i == OWN_LOW) begin
                if (running_i) rejected <= 1;
                else ownership[7:0] <= host_data_i;
            end
            if (host_write_i && host_address_i == OWN_HIGH) begin
                if (running_i || host_data_i[7]) rejected <= 1;
                else ownership[14:8] <= host_data_i[6:0];
            end
            if (write_program) begin
                if (running_i) rejected <= 1;
                else if (byte_offset == 0) begin
                    staged_address <= word_address;
                    staged_word[7:0] <= host_data_i;
                    load_phase <= 1;
                end else if (!in_sequence || (byte_offset == 3 && !commit_word)) begin
                    load_phase <= 0;
                    rejected <= 1;
                end else begin
                    case (byte_offset)
                        1: staged_word[15:8] <= host_data_i;
                        2: staged_word[23:16] <= host_data_i;
                        default: ;
                    endcase
                    load_phase <= load_phase + 1'b1;
                end
            end
        end
    end

    wire tx_valid, tx_ready, tx_empty, tx_overflow;
    wire [7:0] tx_data, rx_data;
    wire rx_valid, rx_ready, rx_full;
    wire _unused_tx_full, _unused_tx_underflow, _unused_rx_empty;
    wire _unused_rx_overflow, _unused_rx_underflow;
    assign tx_valid = !tx_empty;
    assign rx_ready = !rx_full;
    motif_fifo tx_fifo (
        .clk(clk), .rst_n(rst_n),
        .push_i(host_write_i && selected_i && host_address_i == TX_DATA),
        .pop_i(tx_ready && tx_valid), .data_i(host_data_i), .data_o(tx_data),
        .count_o(tx_count_o), .full_o(_unused_tx_full), .empty_o(tx_empty),
        .overflow_o(tx_overflow), .underflow_o(_unused_tx_underflow)
    );
    motif_fifo rx_fifo (
        .clk(clk), .rst_n(rst_n), .push_i(rx_valid && rx_ready), .pop_i(host_pop_i && selected_i),
        .data_i(rx_data), .data_o(rx_data_o), .count_o(rx_count_o), .full_o(rx_full),
        .empty_o(_unused_rx_empty), .overflow_o(_unused_rx_overflow), .underflow_o(_unused_rx_underflow)
    );

    wire [24:0] inspect_word;
    wire [4:0] pc;
    wire halted, fault, timeout;
    motif_control_isa engine (
        .clk(clk), .rst_n(rst_n), .enable_i(enable_i), .abort_i(1'b0), .pins_i(pins_i),
        .ownership_i(ownership), .open_drain_i(open_drain_i), .watchdog_i(watchdog_i),
        .program_write_i(commit_word), .program_address_i(word_address),
        .program_word_i({host_data_i[0], staged_word}), .inspect_address_i(word_address),
        .inspect_word_o(inspect_word), .tx_valid_i(tx_valid), .tx_data_i(tx_data), .tx_ready_o(tx_ready),
        .rx_ready_i(rx_ready), .rx_valid_o(rx_valid), .rx_data_o(rx_data),
        .pad_data_o(pad_data_o), .pad_oe_o(pad_oe_o),
        .pc_o(pc), .halted_o(halted), .fault_o(fault), .timeout_o(timeout)
    );

    wire [31:0] read_word = {7'b0, inspect_word};
    assign program_byte_o = running_i ? 8'b0 : read_word[byte_offset*8 +: 8];
    assign ownership_o = ownership;
    assign diagnostics_o = {timeout, fault, halted, pc};
    assign status_o = {1'b0, timeout, 3'b0, tx_overflow, 1'b0, rejected};
    assign active_o = enable_i && !halted;
endmodule
`default_nettype wire
