# MOTIF

MOTIF is a reprogrammable serial protocol emulator for the Jane Street ASIC
competition. The 8×4 Tiny Tapeout design loads programs over SPI. Load a new
program to transmit UART, run an SPI or I²C controller, or read a JTAG IDCODE
with the same RTL. The sequencer can sample 13 protocol pins and drive 15,
including eight bidirectional pins for shared buses. [Judging brief](https://blog.janestreet.com/protocol-emulator-asic-competition/#submission-and-judging)

The chip has two engines. The **sequencer** executes one instruction at a time
to control pin levels, timing, and byte movement. The **target engine** combines
sampling, shifting and response in short actions triggered by external wire
events. It retains the existing UART receiver and SPI and I²C target programs.
The host selects the engine while disabled. Both engines guard their pad drives
and can release a stalled transfer with a programmable watchdog.
[Architecture, instruction set and host registers](docs/architecture.md)

## Programs on the same chip

| Program | What the example checks at a 50 MHz core clock |
| --- | --- |
| [UART TX](examples/uart_tx.isa) | Two 8N1 frames at 434 clocks per bit, about 115,200 baud |
| [SPI controller](examples/spi_mode0.isa) | Two mode-0, full-duplex bytes at 3.125 MHz |
| [I²C controller](examples/i2c_write.isa) | A seven-bit write with one data byte, clock stretching, ACK/NACK and STOP |
| [JTAG IDCODE](examples/jtag_idcode.isa) | Reset one TAP, capture and shift a 32-bit IDCODE, then return to idle |

The I²C example uses one byte routine for both the address and data. The JTAG
example uses the same branch, subroutine, and shift instructions to drive a
different wire sequence. See the [protocol coverage](docs/protocol-support.md)
for the target modes and the scope of each example.

## Assemble and load

```sh
python -m motif.assembler examples/uart_tx.isa -o uart.spi
```

Send `uart.spi` as separate three-byte host SPI frames. Then write `0x55` to
TX register `0x10` and `0x01` to control register `0x00`. The UART frame appears
on `uio[0]`. Use the same command with `--target i2c` to generate an image for
the I²C target engine. [Board wiring and host commands](docs/GETTING_STARTED.md)

## Verification

The wire-level tests load the actual assembler output through the chip's SPI
port. Independent peer models check the pin transitions and returned bytes.
The existing Python model, RTL comparisons, and formal safety checks continue
to exercise the target engine. The routed 8×4 CMOS5L macro meets extracted
50 MHz timing and passed all nine Tiny Tapeout prechecks and ten gate-level
functional tests. [Verification and AI use](docs/verification.md) ·
[Physical results and release status](docs/status.md)

See the [research appendix](docs/appendix.md) for previous layouts, failed
experiments, and reproduction links. [Apache-2.0 license](LICENSE)
