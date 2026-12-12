    reg [63:0] profile;
    reg [7:0] profile_byte;
    reg [7:0] i2c_image[0:127];
    integer low_cycles, high_cycles;

    task automatic begin_trace;
        $dumpfile("trace.vcd");
        $dumpvars(0, dut);
        $dumpvars(1, protocol_pins, pins);
        $display("WINDOW begin %0t", $time);
    endtask

    task automatic expect_host(input [7:0] addr, value);
        reg [7:0] observed;
        host_read(addr, observed);
        if (observed !== value)
            $fatal(1, "Host %02x expected %02x, observed %02x", addr, value, observed);
    endtask

    task automatic uart_receive(input [7:0] data, input bit stop);
        pins[2] = 0; tick(434);
        for (integer i=0; i<8; i=i+1) begin
            pins[2] = data[i]; tick(434);
        end
        pins[2] = stop; tick(434);
        pins[2] = 1; tick(434);
        if (pad_oe !== 0) $fatal(1, "UART RX drove a pad");
    endtask

    task automatic spi_bits(input [7:0] data, expected, input integer count);
        for (integer i=7; i>7-count; i=i-1) begin
            pins[2] = data[i]; tick(8);
            if (pad_oe !== 8'h08 || pad_data[3] !== expected[i])
                $fatal(1, "SPI bit %0d differs", i);
            pins[1] = 1; tick(8);
            pins[1] = 0;
        end
    endtask

    task automatic spi_frame(input [7:0] data, expected, input integer count);
        pins[0] = 0; tick(8);
        spi_bits(data, expected, count);
        pins[0] = 1;
        tick(8);
        if (pad_oe !== 0) $fatal(1, "SPI target did not release CS");
    endtask

    task automatic i2c_high;
        pins[1] = 1;
        tick(high_cycles);
        if (protocol_pins[1] !== 1 || pad_data !== 0 || (pad_oe & ~8'h06) !== 0)
            $fatal(1, "I2C did not release SCL or violated open-drain ownership");
    endtask

    task automatic i2c_start;
        pins[2:1] = 2'b11; tick(low_cycles);
        pins[2] = 0; tick(high_cycles);
        pins[1] = 0;
    endtask

    task automatic i2c_stop;
        pins[2:1] = 2'b00; tick(low_cycles);
        i2c_high();
        pins[2] = 1; tick(low_cycles);
        if (protocol_pins[2:1] !== 2'b11 || pad_oe !== 0)
            $fatal(1, "I2C target did not release at STOP");
    endtask

    task automatic i2c_write(input [7:0] data, input integer count, input bit ack);
        for (integer i=7; i>7-count; i=i-1) begin
            pins[2] = data[i]; tick(low_cycles);
            i2c_high();
            pins[1] = 0;
        end
        if (count == 8) begin
            pins[2] = 1; tick(low_cycles);
            i2c_high();
            if (protocol_pins[2] !== !ack) $fatal(1, "I2C ACK differs for %02x", data);
            pins[1] = 0;
            tick(8);
        end
    endtask

    initial begin
        if (!$value$plusargs("profile=%s", profile)) $fatal(1, "Missing profile");
        tick(4); rst_n = 1; tick(8);
        host_read(8'h15, profile_byte);
        if (profile_byte !== 4 && profile_byte !== 5) $fatal(1, "Unexpected host interface version");
        case (profile)
            "uart": begin
                host_write(1, 10); host_write(0, 8'h77);
                tick(16);
                begin_trace();
                uart_receive(8'h55, 1);
                uart_receive(8'h96, 1);
                $display("WINDOW end %0t", $time);
                expect_host(8'h13, 2);
                expect_host(8'h11, 8'h55);
                expect_host(8'h11, 8'h96);
                $display("ROGUE begin %0t", $time);
                uart_receive(8'had, 0);
                expect_host(8'h13, 0);
                expect_host(8'h12, 8'h20);
                uart_receive(8'h3c, 1);
                expect_host(8'h11, 8'h3c);
            end
            "spi": begin
                pins[1] = 0;
                host_write(0, 9);
                host_write(8'h10, 8'ha6);
                host_write(8'h10, 8'h19);
                tick(16);
                begin_trace();
                spi_frame(8'h3d, 8'ha6, 8);
                spi_frame(8'h82, 8'h19, 8);
                $display("WINDOW end %0t", $time);
                expect_host(8'h13, 2);
                expect_host(8'h11, 8'h3d);
                expect_host(8'h11, 8'h82);
                $display("ROGUE begin %0t", $time);
                host_write(8'h10, 8'hff);
                spi_frame(8'had, 8'hff, 3);
                expect_host(8'h13, 0);
                host_write(8'h10, 8'h72);
                spi_frame(8'hc5, 8'h72, 8);
                expect_host(8'h11, 8'hc5);
            end
            "i2c_100k", "i2c_400k": begin
                low_cycles = profile == "i2c_100k" ? 250 : 70;
                high_cycles = profile == "i2c_100k" ? 250 : 55;
                resolve_bus = 1;
                $readmemh("i2c_target.hex", i2c_image);
                // Reset clears the whole table. Only program its nonzero bytes.
                for (integer i=0; i<128; i=i+1)
                    if (i2c_image[i] != 0) host_write(8'd128 + i[7:0], i2c_image[i]);
                host_write(2, 18); host_write(6, 6);
                host_write(3, 63); host_write(22, 27); host_write(0, 9);
                tick(16);
                begin_trace();
                i2c_start(); i2c_write(8'ha4, 8, 1); i2c_write(8'h55, 8, 1); i2c_stop();
                i2c_start(); i2c_write(8'ha4, 8, 1); i2c_write(8'h96, 8, 1); i2c_stop();
                $display("WINDOW end %0t", $time);
                expect_host(8'h13, 2);
                expect_host(8'h11, 8'h55);
                expect_host(8'h11, 8'h96);
                $display("ROGUE begin %0t", $time);
                i2c_start(); i2c_write(8'ha6, 8, 0); i2c_stop();
                i2c_start(); i2c_write(8'ha4, 8, 1); i2c_write(8'hf0, 3, 0); i2c_stop();
                expect_host(8'h13, 0);
                i2c_start(); i2c_write(8'ha4, 8, 1); i2c_write(8'h3c, 8, 1); i2c_stop();
                expect_host(8'h11, 8'h3c);
            end
            default: $fatal(1, "Unknown profile %0s", profile);
        endcase
        $display("ROGUE end %0t", $time);
        $display("PASS %0s", profile);
        $finish;
    end
