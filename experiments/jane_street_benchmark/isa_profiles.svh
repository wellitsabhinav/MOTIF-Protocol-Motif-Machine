    task automatic begin_trace;
        $dumpfile("trace.vcd");
        $dumpvars(0, dut);
        $dumpvars(1, bus_lines, peer_low);
        $display("WINDOW begin %0t", $time);
    endtask

    task automatic restart_after_abort;
        #1;
        abort_run = 1;
        #1;
        if (pad_oe !== 0 || rx_valid !== 0 || tx_ready !== 0)
            $fatal(1, "Abort did not clamp pads and handshakes before the next clock");
        tick();
        if (pc !== 0 || halted !== 0 || fault !== 0)
            $fatal(1, "Abort did not restart execution state on the next clock");
        @(negedge clk);
        abort_run = 0;
    endtask

    reg [63:0] profile;
    integer limits;
    initial begin
        if (!$value$plusargs("profile=%s", profile)) $fatal(1, "Missing profile");
        case (profile)
            "uart": begin
                reset_engine(8'h01, 0, 0);
                load_image("uart.hex");
                begin_trace();
                start_engine();
                uart_frame(8'h55);
                uart_frame(8'h96);
                $display("WINDOW end %0t", $time);

                send_byte(8'had);
                @(negedge pad_data[0]);
                repeat (520) tick();
                if (!pad_oe[0]) $fatal(1, "UART has no in-flight TX to abort");
                $display("ROGUE begin %0t", $time);
                restart_after_abort();
                uart_frame(8'h3c);
            end
            "spi": begin
                reset_engine(8'h0b, 0, 0);
                load_image("spi.hex");
                begin_trace();
                start_engine();
                spi_transfer(8'ha6, 8'h3d);
                spi_transfer(8'h19, 8'h82);
                $display("WINDOW end %0t", $time);

                send_byte(8'hff);
                @(negedge pad_data[3]);
                repeat (3) @(posedge pad_data[1]);
                #1;
                if (pad_oe !== 8'h0b || pad_data[3] !== 0)
                    $fatal(1, "SPI has no selected transfer to abort");
                $display("ROGUE begin %0t", $time);
                restart_after_abort();
                spi_transfer(8'h72, 8'hc5);
            end
            "i2c_100k", "i2c_400k": begin
                limits = profile == "i2c_100k" ? 500 : 125;
                reset_engine(8'h03, 8'h03, 1);
                if (profile == "i2c_100k") load_image("i2c_100k.hex");
                else load_image("i2c_400k.hex");
                begin_trace();
                start_engine();
                i2c_transfer(8'ha4, 1, 0, 9, 0);
                i2c_transfer(8'h5a, 0, 0, 9, 0);
                $display("WINDOW end %0t", $time);

                send_byte(8'ha4);
                @(negedge bus_lines[0]);
                @(negedge bus_lines[1]);
                peer_low[1] = 1;
                wait (pc == 9 && !pad_oe[1]);
                $display("ROGUE begin %0t", $time);
                repeat (512) begin
                    tick();
                    if (bus_lines[1] !== 0 || pad_oe[1] !== 0 || pc !== 9 || fault || rx_valid)
                        $fatal(1, "I2C changed phase while the peer held SCL low");
                end
                restart_after_abort();
                if (bus_lines[1] !== 0) $fatal(1, "Peer released SCL before stimulus");
                peer_low = 0;
                repeat (limits / 2) tick();
                i2c_transfer(8'ha4, 1, 1, 9, limits);
            end
            default: $fatal(1, "Unknown profile %0s", profile);
        endcase
        $display("ROGUE end %0t", $time);
        $display("PASS %0s", profile);
        $finish;
    end
