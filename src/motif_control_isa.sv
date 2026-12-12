`default_nettype none
module motif_control_isa (
    input wire clk, rst_n, enable_i, abort_i,
    input wire [12:0] pins_i,
    input wire [14:0] ownership_i,
    input wire [7:0] open_drain_i,
    input wire [15:0] watchdog_i,
    input wire program_write_i,
    input wire [4:0] program_address_i,
    input wire [24:0] program_word_i,
    input wire [4:0] inspect_address_i,
    output wire [24:0] inspect_word_o,
    input wire tx_valid_i,
    input wire [7:0] tx_data_i,
    output wire tx_ready_o,
    input wire rx_ready_i,
    output wire rx_valid_o,
    output wire [7:0] rx_data_o,
    output wire [14:0] pad_data_o, pad_oe_o,
    output reg [4:0] pc_o,
    output reg halted_o, fault_o, timeout_o
);
    localparam [3:0] HALT = 0, SET = 1, RELEASE = 2, SHIFT_IN = 3, SHIFT_OUT = 4,
                     WAIT = 5, NOP = 6, COUNT = 7, LOOP = 8, JMP = 9,
                     PULL = 10, PUSH = 11, CALL = 12, RET = 13;

    reg [24:0] code [0:31];
    reg [31:0] loaded;
    reg [14:0] ownership;
    reg [7:0] open_drain;
    always @(posedge clk) begin
        if (!rst_n) begin
            loaded <= 0;
            ownership <= 0;
            open_drain <= 0;
        end else if (!enable_i) begin
            ownership <= ownership_i;
            open_drain <= open_drain_i;
            if (program_write_i) begin
                code[program_address_i] <= program_word_i;
                loaded[program_address_i] <= 1'b1;
            end
        end
    end

    wire [12:0] levels;
    wire [12:0] _unused_rising, _unused_falling;
    wire frontend_ready;
    motif_event_frontend #(.WIDTH(13)) frontend (
        .clk(clk), .rst_n(rst_n), .pins_i(pins_i), .levels_o(levels),
        .rising_o(_unused_rising), .falling_o(_unused_falling), .valid_o(frontend_ready)
    );

    reg [24:0] instruction;
    reg fetched;
    reg [7:0] rx_shift, tx_shift, loop_count;
    reg [4:0] return_pc;
    reg has_return;
    reg [14:0] request_data, request_oe;
    reg [15:0] timer;
    reg delaying;

    wire [3:0] opcode = instruction[23:20];
    wire mode = instruction[19];
    wire [3:0] pin = {instruction[24], instruction[18:16]};
    wire [15:0] input_levels = {3'b0, levels};
    wire [15:0] drive_allowed = {1'b0, ownership};
    wire [15:0] immediate = instruction[15:0];
    wire [4:0] target = instruction[4:0];
    wire [4:0] fallthrough = pc_o + 5'd1;
    // Fetch on a separate edge after a taken branch. Its predicate never feeds the read address.
    wire [4:0] fetch_address = enable_i ? (fetched ? fallthrough : pc_o) : inspect_address_i;
    wire [24:0] read_word = loaded[fetch_address] ? code[fetch_address] : 25'b0;
    assign inspect_word_o = enable_i ? 25'b0 : read_word;

    wire kill = !rst_n || !enable_i || abort_i;
    wire live = !kill && !halted_o && frontend_ready;
    wire execute = live && fetched && !delaying;
    wire pin_matches = input_levels[pin] == mode;
    wire drives_pin = opcode == SET || opcode == SHIFT_OUT;
    wire drive_bit = opcode == SHIFT_OUT ? (mode ? tx_shift[0] : tx_shift[7]) : mode;
    wire [15:0] pause = (drives_pin || opcode == RELEASE || opcode == SHIFT_IN || opcode == NOP)
                         ? immediate : 16'b0;
    wire [15:0] wait_remaining = timer == 0 ? immediate : timer;
    wire taken = (opcode == JMP && (!instruction[5] || pin_matches)) ||
                 (opcode == LOOP && loop_count > 1) || opcode == CALL || opcode == RET;

    reg valid_encoding;
    always @* begin
        case (opcode)
            HALT, PULL, PUSH, RET: valid_encoding = !instruction[24] && instruction[19:0] == 0;
            SET, SHIFT_IN, SHIFT_OUT: valid_encoding = 1'b1;
            RELEASE: valid_encoding = !mode;
            WAIT: valid_encoding = immediate != 0;
            NOP: valid_encoding = !mode && pin == 0;
            COUNT: valid_encoding = !instruction[24] && instruction[19:8] == 0 && instruction[7:0] != 0;
            LOOP, CALL: valid_encoding = !instruction[24] && instruction[19:5] == 0;
            JMP: valid_encoding = instruction[15:6] == 0 &&
                                  (instruction[5] || (!mode && pin == 0));
            default: valid_encoding = 1'b0;
        endcase
    end

    wire samples_pin = opcode == SHIFT_IN || opcode == WAIT || (opcode == JMP && instruction[5]);
    wire legal = valid_encoding && (!drives_pin || drive_allowed[pin]) &&
                 (!samples_pin || pin < 13) && (opcode != RELEASE || pin < 15) &&
                 (opcode != CALL || !has_return) && (opcode != RET || has_return);
    wire issue = execute && legal;
    wire retire = issue && (opcode != WAIT || (pin_matches && wait_remaining == 1)) &&
                  (opcode != PULL || tx_valid_i) && (opcode != PUSH || rx_ready_i);
    assign tx_ready_o = issue && opcode == PULL;
    assign rx_valid_o = issue && opcode == PUSH;
    assign rx_data_o = rx_shift;

    // The watchdog counts stalls on external conditions. Programmed pauses
    // and cycles already matching a WAIT threshold are deliberate timing.
    wire waiting = issue && ((opcode == WAIT && !pin_matches) ||
                             (opcode == PULL && !tx_valid_i) || (opcode == PUSH && !rx_ready_i));
    wire expired, _unused_tripped;
    motif_watchdog watchdog (
        .clk(clk), .rst_n(!kill), .active_i(waiting), .acquire_i(1'b0),
        .progress_i(1'b0), .abort_i(1'b0), .limit_i(watchdog_i),
        .tripped_o(_unused_tripped), .expire_o(expired)
    );

    wire [14:0] drain_mask = {7'b0, open_drain};
    wire [15:0] drain_bits = {1'b0, drain_mask};
    wire [2:0] _unused_violation;
    motif_pad_guardian #(.WIDTH(15)) guardian (
        .request_data_i(request_data), .request_oe_i(request_oe), .ownership_i(ownership),
        .open_drain_i(drain_mask), .conflict_i(15'b0), .kill_i(kill), .fatal_i(halted_o),
        .data_o(pad_data_o), .oe_o(pad_oe_o), .violation_o(_unused_violation)
    );

    always @(posedge clk) begin
        if (kill) begin
            pc_o <= 0;
            fetched <= 0;
            instruction <= 0;
            halted_o <= 0;
            fault_o <= 0;
            timeout_o <= 0;
            rx_shift <= 0;
            tx_shift <= 0;
            loop_count <= 0;
            return_pc <= 0;
            has_return <= 0;
            timer <= 0;
            delaying <= 0;
            request_data <= 0;
            request_oe <= 0;
        end else if (execute && (!legal || opcode == HALT || expired)) begin
            halted_o <= 1;
            fault_o <= !legal || expired;
            timeout_o <= expired;
            request_data <= 0;
            request_oe <= 0;
        end else if (live) begin
            if (!fetched) begin
                instruction <= read_word;
                fetched <= 1;
            end else if (delaying) begin
                timer <= timer - 1'b1;
                delaying <= timer != 1;
            end else if (retire) begin
                if (opcode == RET) pc_o <= return_pc;
                else pc_o <= taken ? target : fallthrough;
                fetched <= !taken;
                if (!taken)
                    instruction <= read_word;
                timer <= pause;
                delaying <= pause != 0;

                if (drives_pin) begin
                    request_data[pin] <= drive_bit && !drain_bits[pin];
                    request_oe[pin] <= !drive_bit || !drain_bits[pin];
                end else if (opcode == RELEASE) begin
                    request_data[pin] <= 0;
                    request_oe[pin] <= 0;
                end

                case (opcode)
                    SHIFT_IN: rx_shift <= mode ? {input_levels[pin], rx_shift[7:1]} :
                                                {rx_shift[6:0], input_levels[pin]};
                    SHIFT_OUT: tx_shift <= mode ? {1'b0, tx_shift[7:1]} : {tx_shift[6:0], 1'b0};
                    COUNT: loop_count <= immediate[7:0];
                    LOOP: if (loop_count != 0) loop_count <= loop_count - 1'b1;
                    CALL: begin
                        return_pc <= fallthrough;
                        has_return <= 1;
                    end
                    RET: has_return <= 0;
                    PULL: tx_shift <= tx_data_i;
                    PUSH: rx_shift <= 0;
                    default: begin end
                endcase
            end else if (opcode == WAIT) begin
                timer <= pin_matches ? wait_remaining - 1'b1 : 16'b0;
            end
        end
    end
endmodule
`default_nettype wire
