`default_nettype none
module tt_um_wellitsabhinav_motif #(parameter REFERENCE=0) (
    input wire [7:0] ui_in, uio_in,
    output wire [7:0] uo_out, uio_out, uio_oe,
    input wire ena, clk, rst_n
);
    localparam [7:0] TX_DATA = 8'h10, RX_DATA = 8'h11, MODE = 8'h17,
                     SEQ_OWN_LOW = 8'h18, SEQ_OWN_HIGH = 8'h19, SEQ_DIAGNOSTICS = 8'h1a;
    wire write, read, host_miso, read_valid;
    wire [2:0] rx_count, tx_count;
    wire [7:0] address, write_data, rx_data, status;
    reg [7:0] read_data;
    motif_host_spi host(clk, rst_n, ui_in[0], ui_in[1], ui_in[2], read_data,
                         address != RX_DATA || rx_count != 0,
                         host_miso, write, read, address, read_valid, write_data);
    reg [6:0] control;
    reg [5:0] pins_low, pins_high;
    reg [15:0] period, watchdog;
    reg [7:0] fill, open_drain;
    reg [4:0] transaction_control;
    reg sequencer_mode;
    wire [1023:0] transaction_program;
    reg config_rejected, empty_read;
    reg exchange_config_valid;
    reg invalid_program;
    function automatic invalid_entry(input [54:0] fields, input hold_allowed);
        localparam [2:0] TABLE_RX = 0, TABLE_WAIT = 4, TABLE_CONT = 7;
        reg [2:0] opcode;
        reg [1:0] trigger;
        reg [7:0] argument;
        reg [15:0] value, mask;
        reg [9:0] flags;
        begin
            {flags, mask, value, argument, trigger, opcode} = fields;
            case (opcode)
                TABLE_RX: invalid_entry = argument[4:0] == 0 || argument[4:0] > 16;
                TABLE_WAIT: invalid_entry = (flags[0] && !hold_allowed) ||
                    (flags[2] && (trigger != 0 || argument[7:2] != 0 || argument[1:0] < 2 ||
                     mask == 0 || value[15:1] != 0 || flags[1:0] != 0 || flags[9:4] != 0 ||
                     (argument[1:0] == 2 && (value[0] || flags[3]))));
                TABLE_CONT: invalid_entry = argument[2:0] > 5;
                default: invalid_entry = 0;
            endcase
        end
    endfunction
    always @* begin
        invalid_program = 0;
        for (integer slot = 0; slot < 16; slot = slot + 1)
            invalid_program = invalid_program ||
                invalid_entry({transaction_program[slot*64+13 +: 50], transaction_program[slot*64 +: 5]},
                              transaction_control[3]);
    end
    wire invalid_exchange = (transaction_control[1] && !transaction_control[0]) ||
        (transaction_control[0] && (invalid_program ||
          pins_low[5:3] == pins_high[2:0] || pins_high[5:3] == pins_low[5:3] ||
          pins_high[5:3] == pins_low[2:0] ||
          (pins_high[2:0] == pins_high[5:3] && !open_drain[pins_high[2:0]]) ||
          (transaction_control[3] && !open_drain[pins_low[5:3]])));
    always @(posedge clk) begin
        if (!rst_n) begin
            control <= 7'h08; pins_low <= 6'h08; pins_high <= 6'h1a;
            period <= 434; watchdog <= 0; fill <= 255; open_drain <= 0; config_rejected <= 0; empty_read <= 0;
            transaction_control<=0; exchange_config_valid<=0;
            sequencer_mode <= 0;
        end else begin
          // An enable write still checks the live configuration. The engine uses
          // the registered check so table validation cannot delay execution.
          exchange_config_valid <= !invalid_exchange;
          if (read && address == RX_DATA && !read_valid) empty_read <= 1;
          if (write) begin
            if (address == 0) begin
                if ((!control[0] || !write_data[0]) &&
                    !(write_data[0] && !sequencer_mode && invalid_exchange)) control <= write_data[6:0];
                else config_rejected <= 1;
            end else if (address == MODE) begin
                if (control[0] || write_data[7:1] != 0) config_rejected <= 1;
                else sequencer_mode <= write_data[0];
            end else if (address==9 || address==10)config_rejected<=1;
            else if (address < 9 || address==22 || address[7]) begin
                if (control[0]) config_rejected <= 1;
                else case (address)
                    1: pins_low <= write_data[5:0];
                    2: pins_high <= write_data[5:0];
                    3: period[7:0] <= write_data;
                    4: period[15:8] <= write_data;
                    5: fill <= write_data;
                    6: open_drain <= write_data;
                    7: watchdog[7:0] <= write_data;
                    8: watchdog[15:8] <= write_data;
                    22: transaction_control <= write_data[4:0];
                    default: ;
                endcase
            end
          end
        end
    end

    // Reset invalidates each word. Reads see zero until the first write,
    // which fills the selected byte and clears the other seven bytes.
    wire program_write = write && address[7] && !control[0] && !sequencer_mode;
    for (genvar word_index = 0; word_index < 16; word_index = word_index + 1) begin : program_word
        localparam [3:0] ADDRESS = word_index;
        wire selected = program_write && address[6:3] == ADDRESS;
        reg valid;
        reg [63:0] contents;
        always @(posedge clk) begin
            if (!rst_n) valid <= 0;
            else if (selected) valid <= 1;
        end
        assign transaction_program[word_index*64 +: 64] = valid ? contents : 64'd0;
        for (genvar byte_index = 0; byte_index < 8; byte_index = byte_index + 1) begin : program_byte
            localparam [2:0] BYTE_OFFSET = byte_index;
            always @(posedge clk) begin
                if (selected) begin
                    if (address[2:0] == BYTE_OFFSET) contents[byte_index*8 +: 8] <= write_data;
                    else if (!valid) contents[byte_index*8 +: 8] <= 0;
                end
            end
        end
    end

    wire actor_active, sequencer_active;
    wire [7:0] _unused_rx_value;
    wire [2:0] _unused_bit_count;
    wire [2:0] exchange_status;
    wire [7:0] actor_rx_data, actor_status, actor_pad_data, actor_pad_oe;
    wire [2:0] actor_rx_count, actor_tx_count, sequencer_rx_count, sequencer_tx_count;
    wire [7:0] sequencer_rx_data, sequencer_status, sequencer_diagnostics, sequencer_program_byte;
    wire [14:0] sequencer_pad_data, sequencer_pad_oe, sequencer_ownership;
    wire host_pop = read && address == RX_DATA && read_valid;
    wire enable = control[0] && ena;
    motif_core #(.REFERENCE(REFERENCE)) core (
        .clk(clk), .rst_n(rst_n), .enable_i(enable && !sequencer_mode && period >= 2 && exchange_config_valid),
        .abort_i(1'b0), .pins_i(uio_in), .frame_falling_i(control[1]), .timer_mode_i(control[2]),
        .transmit_i(control[3]), .lsb_i(control[4]), .validate_start_i(control[5]), .validate_stop_i(control[6]),
        .frame_pin_i(pins_low[2:0]), .clock_pin_i(pins_low[5:3]), .rx_pin_i(pins_high[2:0]), .tx_pin_i(pins_high[5:3]),
        .period_i(period), .watchdog_i(watchdog), .fill_i(fill), .open_drain_i(open_drain),
        .host_tx_push_i(write && address == TX_DATA && !sequencer_mode),
        .host_rx_pop_i(host_pop && !sequencer_mode), .host_tx_data_i(write_data),
        .host_rx_data_o(actor_rx_data), .pad_data_o(actor_pad_data), .pad_oe_o(actor_pad_oe),
        .rx_fifo_count_o(actor_rx_count), .tx_fifo_count_o(actor_tx_count), .status_o(actor_status),
        .active_o(actor_active), .rx_value_o(_unused_rx_value), .rx_count_o(_unused_bit_count),
        .exchange_i(transaction_control[0]), .two_wire_i(transaction_control[1]),
        .frame_active_high_i(transaction_control[2]), .hold_clock_i(transaction_control[3]),
        .pad_timing_check_i(transaction_control[4]), .program_i(transaction_program), .exchange_status_o(exchange_status)
    );
    motif_sequencer_host sequencer (
        .clk(clk), .rst_n(rst_n), .selected_i(sequencer_mode), .running_i(control[0]),
        .enable_i(enable && sequencer_mode), .host_write_i(write), .host_pop_i(host_pop),
        .host_address_i(address), .host_data_i(write_data), .pins_i({ui_in[7:3], uio_in}),
        .open_drain_i(open_drain), .watchdog_i(watchdog), .rx_data_o(sequencer_rx_data),
        .status_o(sequencer_status), .diagnostics_o(sequencer_diagnostics), .program_byte_o(sequencer_program_byte),
        .ownership_o(sequencer_ownership), .rx_count_o(sequencer_rx_count), .tx_count_o(sequencer_tx_count),
        .pad_data_o(sequencer_pad_data), .pad_oe_o(sequencer_pad_oe), .active_o(sequencer_active)
    );
    assign rx_count = sequencer_mode ? sequencer_rx_count : actor_rx_count;
    assign tx_count = sequencer_mode ? sequencer_tx_count : actor_tx_count;
    assign rx_data = sequencer_mode ? sequencer_rx_data : actor_rx_data;
    assign status = sequencer_mode ? sequencer_status : actor_status;
    wire active = sequencer_mode ? sequencer_active : actor_active;
    assign uio_out = sequencer_mode ? sequencer_pad_data[7:0] : actor_pad_data;
    assign uio_oe = sequencer_mode ? sequencer_pad_oe[7:0] : actor_pad_oe;
    always @* begin
        read_data = 0;
        case (address)
            0: read_data = {1'b0, control};
            1: read_data = {2'b0, pins_low};
            2: read_data = {2'b0, pins_high};
            3: read_data = period[7:0];
            4: read_data = period[15:8];
            5: read_data = fill;
            6: read_data = open_drain;
            7: read_data = watchdog[7:0];
            8: read_data = watchdog[15:8];
            RX_DATA: read_data = rx_data;
            8'h12: read_data = status | {6'b0, empty_read, config_rejected};
            8'h13: read_data = {1'b0, active, tx_count, rx_count};
            8'h14: read_data = {5'b0,exchange_status};
            8'h15: read_data = 5;
            8'h16: read_data = {3'b0,transaction_control};
            MODE: read_data = {7'b0, sequencer_mode};
            SEQ_OWN_LOW: read_data = sequencer_ownership[7:0];
            SEQ_OWN_HIGH: read_data = {1'b0, sequencer_ownership[14:8]};
            SEQ_DIAGNOSTICS: read_data = sequencer_diagnostics;
            default: if (address[7])
                read_data = sequencer_mode ? sequencer_program_byte : transaction_program[address[6:0]*8 +: 8];
        endcase
    end
    assign uo_out = {sequencer_pad_data[14:8] & sequencer_pad_oe[14:8], host_miso};
endmodule
