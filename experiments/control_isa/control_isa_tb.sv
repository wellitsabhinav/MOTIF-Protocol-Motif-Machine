`timescale 1ns/1ps
`default_nettype none
module control_isa_tb;
    localparam integer UART_BIT_CYCLES = 434;
    reg clk = 0;
    always #10 clk = !clk;
    integer cycle = 0;
    always @(posedge clk) cycle <= cycle + 1;

    reg rst_n = 0, enable = 0, abort_run = 0;
    reg [7:0] external_pins, ownership, open_drain;
    reg i2c_bus;
    reg [1:0] peer_low;
    wire [7:0] pad_data, pad_oe;
    wire [6:0] unused_data, unused_oe;
    wire [1:0] bus_lines = ~(peer_low | (pad_oe[1:0] & ~pad_data[1:0]));
    wire [7:0] pins = i2c_bus ? {external_pins[7:2], bus_lines} : external_pins;
    reg program_write = 0;
    reg [4:0] program_address;
    reg [24:0] program_word, image [0:31];
    reg tx_valid = 0, rx_ready = 0;
    reg [7:0] tx_data;
    wire tx_ready, rx_valid, halted, fault;
    wire [7:0] rx_data;
    wire [4:0] pc;

    motif_control_isa dut (
        .clk(clk), .rst_n(rst_n), .enable_i(enable), .abort_i(abort_run), .pins_i({5'b0, pins}),
        .ownership_i({7'b0, ownership}), .open_drain_i(open_drain), .watchdog_i(16'b0), .program_write_i(program_write),
        .program_address_i(program_address), .program_word_i(program_word),
        .inspect_address_i(5'b0), .inspect_word_o(),
        .tx_valid_i(tx_valid), .tx_data_i(tx_data), .tx_ready_o(tx_ready),
        .rx_ready_i(rx_ready), .rx_valid_o(rx_valid), .rx_data_o(rx_data),
        .pad_data_o({unused_data, pad_data}), .pad_oe_o({unused_oe, pad_oe}),
        .pc_o(pc), .halted_o(halted), .fault_o(fault), .timeout_o()
    );

    task automatic tick;
        @(posedge clk);
        #1;
        if (i2c_bus && pad_data[1:0] !== 0)
            $fatal(1, "Open-drain output drove high at cycle %0d", cycle);
    endtask

    task automatic reset_engine(input [7:0] owned, drain, input bit connect_bus);
        @(negedge clk);
        rst_n = 0;
        enable = 0;
        abort_run = 0;
        program_write = 0;
        tx_valid = 0;
        rx_ready = 0;
        external_pins = 8'hff;
        ownership = owned;
        open_drain = drain;
        peer_low = 0;
        i2c_bus = connect_bus;
        tick();
        @(negedge clk);
        rst_n = 1;
        tick();
    endtask

    task automatic write_word(input [4:0] address, input [24:0] word);
        @(negedge clk);
        program_address = address;
        program_word = word;
        program_write = 1;
        tick();
        program_write = 0;
    endtask

    task automatic load_image(input string filename);
        $readmemh(filename, image);
        for (integer slot = 0; slot < 32; slot = slot + 1)
            write_word(slot[4:0], image[slot]);
    endtask

    task automatic start_engine;
        @(negedge clk);
        enable = 1;
    endtask

    task automatic send_byte(input [7:0] value);
        @(negedge clk);
        tx_data = value;
        tx_valid = 1;
        @(posedge clk);
        while (tx_ready !== 1'b1) @(posedge clk);
        @(negedge clk);
        tx_valid = 0;
    endtask

    task automatic receive_byte(input [7:0] value, input integer stall_clocks);
        wait (rx_valid);
        #1;
        if (rx_data !== value)
            $fatal(1, "Expected RX %02x, got %02x", value, rx_data);
        repeat (stall_clocks) begin
            tick();
            if (rx_valid !== 1 || rx_data !== value)
                $fatal(1, "PUSH changed under backpressure at cycle %0d", cycle);
        end
        @(negedge clk);
        rx_ready = 1;
        tick();
        if (rx_valid)
            $fatal(1, "PUSH did not retire on handshake");
        @(negedge clk);
        rx_ready = 0;
    endtask

    task automatic check_control;
        reset_engine(8'h02, 0, 0);
        external_pins[0] = 0;
        write_word(0, 24'h580003); // WAIT 0,1,3
        write_word(1, 24'h190003); // SET 1,1,3
        write_word(2, 24'h980024); // JMP 4 if pin 0 is high
        write_word(3, 24'he00000); // Fault if the branch falls through
        write_word(4, 24'h210000); // RELEASE 1
        write_word(5, 24'h900023); // JMP 3 if pin 0 is low
        start_engine();
        repeat (6) tick();

        @(negedge clk);
        external_pins[0] = 1;
        repeat (2) tick();
        @(negedge clk);
        external_pins[0] = 0;
        repeat (4) tick();
        if (pc !== 0 || pad_oe !== 0)
            $fatal(1, "A two-observation pulse passed a three-observation WAIT");

        @(negedge clk);
        external_pins[0] = 1;
        repeat (4) begin
            tick();
            if (pc !== 0) $fatal(1, "WAIT retired before the third synchronized observation");
        end
        tick();
        if (pc !== 1 || pad_oe !== 0) $fatal(1, "WAIT did not retire on the third observation");
        tick();
        if (pc !== 2 || pad_oe !== 8'h02 || pad_data !== 8'h02)
            $fatal(1, "SET did not commit on the next clock");
        repeat (3) begin
            tick();
            if (pc !== 2 || pad_data !== 8'h02) $fatal(1, "Inline delay expired early");
        end
        tick();
        if (pc !== 4 || pad_oe !== 8'h02) $fatal(1, "Conditional JMP did not take its target");
        tick();
        if (pc !== 4 || pad_oe !== 8'h02) $fatal(1, "Taken branch did not incur one fetch clock");
        tick();
        if (pc !== 5 || pad_oe !== 0) $fatal(1, "RELEASE did not retire after one fetch clock");
        tick();
        if (pc !== 6) $fatal(1, "False branch did not fall through");
        tick();
        if (!halted || fault) $fatal(1, "Unwritten slot did not halt cleanly");
    endtask

    task automatic check_fault(input [23:0] word);
        reset_engine(8'h01, 0, 0);
        write_word(0, 24'h180000); // SET 0,1
        write_word(1, word);
        start_engine();
        wait (pad_oe[0]);
        tick();
        if (!halted || !fault || pad_oe !== 0 || pc !== 1)
            $fatal(1, "Bad instruction %06x did not halt with pads released", word);
    endtask

    task automatic check_abort;
        reset_engine(8'h01, 0, 0);
        write_word(0, 24'h180000); // SET 0,1
        write_word(1, 24'h320000); // IN 2,msb
        write_word(2, 24'hb00000); // PUSH
        start_engine();
        wait (rx_valid);
        #1;
        if (rx_data !== 1 || pad_oe !== 1) $fatal(1, "Abort setup did not reach blocked PUSH");
        @(negedge clk);
        abort_run = 1;
        external_pins[2] = 0;
        #1;
        if (rx_valid || pad_oe !== 0) $fatal(1, "Abort failed to inhibit outputs before the next edge");
        repeat (3) tick();
        @(negedge clk);
        abort_run = 0;
        receive_byte(8'h00, 2);
        tick();
        if (!halted || fault || pad_oe !== 0) $fatal(1, "HALT failed to release after restarted PUSH");
    endtask

    task automatic uart_frame(input [7:0] value);
        reg [9:0] frame;
        frame = {1'b1, value, 1'b0};
        send_byte(value);
        @(negedge pad_data[0]);
        #1;
        for (integer bit_index = 0; bit_index < 10; bit_index = bit_index + 1) begin
            repeat (UART_BIT_CYCLES) begin
                if (pad_oe !== 8'h01 || pad_data[0] !== frame[bit_index])
                    $fatal(1, "UART %02x bit %0d differs at cycle %0d", value, bit_index, cycle);
                tick();
            end
        end
        wait (tx_ready);
        if (pad_data[0] !== 1'b1) $fatal(1, "UART stopped driving idle high");
    endtask

    task automatic spi_transfer(input [7:0] to_wire, from_wire);
        integer edge_cycle;
        external_pins[2] = from_wire[7];
        send_byte(to_wire);
        @(negedge pad_data[3]);
        #1;
        edge_cycle = cycle;
        for (integer bit_index = 7; bit_index >= 0; bit_index = bit_index - 1) begin
            @(posedge pad_data[1]);
            #1;
            if (cycle - edge_cycle != 8 || pad_oe !== 8'h0b || pad_data[3] !== 0 ||
                pad_data[0] !== to_wire[bit_index])
                $fatal(1, "SPI failed to present bit %0d at the rising edge", bit_index);
            edge_cycle = cycle;
            @(negedge pad_data[1]);
            #1;
            if (cycle - edge_cycle != 8) $fatal(1, "SPI high phase is not eight clocks");
            edge_cycle = cycle;
            if (bit_index > 0) external_pins[2] = from_wire[bit_index - 1];
        end
        @(posedge pad_data[3]);
        receive_byte(from_wire, 6);
    endtask

    task automatic i2c_transfer(input [7:0] value, input bit ack, stretch,
                                input integer wait_pc, stretch_clocks);
        send_byte(value);
        @(negedge bus_lines[0]);
        #1;
        if (bus_lines[1] !== 1) $fatal(1, "I2C START occurred while SCL was low");
        @(negedge bus_lines[1]);
        #1;
        for (integer bit_index = 7; bit_index >= 0; bit_index = bit_index - 1) begin
            if (stretch && bit_index == 7) begin
                peer_low[1] = 1;
                repeat (stretch_clocks) tick();
                if (bus_lines[1] !== 0 || pad_oe[1] !== 0 || pc !== wait_pc[4:0])
                    $fatal(1, "Controller did not wait for resolved SCL during clock stretch");
                @(negedge clk);
                peer_low[1] = 0;
            end else begin
                @(posedge bus_lines[1]);
            end
            #1;
            if (bus_lines[1] !== 1 || bus_lines[0] !== value[bit_index])
                $fatal(1, "Wrong I2C bit %0d", bit_index);
            @(negedge bus_lines[1]);
            #1;
        end
        peer_low[0] = ack;
        @(posedge bus_lines[1]);
        #1;
        if (pad_oe[0] !== 0 || bus_lines[0] !== !ack) $fatal(1, "Wrong I2C ACK phase");
        @(negedge bus_lines[1]);
        #1;
        peer_low[0] = 0;
        @(posedge bus_lines[1]);
        #1;
        if (bus_lines[0] !== 0) $fatal(1, "SDA was not low before STOP");
        @(posedge bus_lines[0]);
        #1;
        if (bus_lines[1] !== 1 || pad_oe !== 0) $fatal(1, "I2C STOP failed to release the bus");
        receive_byte({7'b0, !ack}, 2);
    endtask

`ifdef JANE_STREET_BENCHMARK
    `include "isa_profiles.svh"
`else
    initial begin
        check_control();
        check_fault(24'h190000); // Unauthorized output pin
        check_fault(24'h580000); // Invalid zero-count WAIT
        check_fault(24'he00000); // Reserved opcode
        check_fault(24'hd00000); // RET without an outstanding call
        check_abort();
        $display("PASS instruction timing, pin permission, illegal words and abort");

        reset_engine(8'h01, 0, 0);
        load_image("uart_tx.hex");
        start_engine();
        uart_frame(8'h55);
        uart_frame(8'h96);
        $display("PASS UART 8N1 two frames at 434 clocks per bit");

        reset_engine(8'h0b, 0, 0);
        load_image("spi_mode0.hex");
        start_engine();
        wait (tx_ready);
        write_word(5, 24'h000000); // Attempt to replace OUT while enabled
        ownership = 0; // Active ownership is latched
        spi_transfer(8'ha6, 8'h3d);
        spi_transfer(8'h19, 8'h82);
        $display("PASS SPI mode 0 two full-duplex bytes at eight clocks per half-period");

        reset_engine(8'h03, 8'h03, 1);
        load_image("i2c_write.hex");
        start_engine();
        i2c_transfer(8'ha4, 1, 1, 8, 30);
        i2c_transfer(8'h5a, 0, 0, 8, 30);
        $display("PASS I2C controller byte, ACK/NACK, target clock stretch and STOP");
        $finish;
    end
`endif

    initial begin
        #1000000;
        $fatal(1, "Simulation timeout at cycle %0d, PC %0d", cycle, pc);
    end
endmodule
`default_nettype wire
