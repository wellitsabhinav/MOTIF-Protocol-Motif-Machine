## How it works

MOTIF is a serial protocol emulator for Tiny Tapeout. The host loads a program
over SPI after power-up. The sequencer has 32 instructions, two byte shifters,
a timer, a loop counter, and a return address for short subroutines. A program
can read pins, drive pins, wait for a stable level, and exchange bytes through
four-byte RX and TX queues. Example programs transmit UART, drive an SPI bus,
address and write an I²C target, and read an IDCODE from a single JTAG TAP.

A second engine uses a table of compound operations to respond to external
wire events. Its examples include UART 8N1 reception, SPI mode-0 target, I²C
seven-bit target, bounded Microwire READ, 1-Wire reset/presence, and LIN break/sync.
The host selects one engine at a time. Both enforce pad ownership. The
sequencer watchdog can release the pads and halt a stalled program.

## How to test

Use a 50 MHz core clock for the published example timings. Hold reset low for
four or more core clocks, then release it with `ena` high. Host SPI mode 0 uses
`ui[0]` SCLK, `ui[1]` active-low CS, `ui[2]` MOSI, and `uo[0]` MISO. Each
command is three MSB-first bytes with its own CS assertion. Send `02 address
data` to write and `01 address 00` to read. Read data appears during the third
byte. Allow at least eight core clocks per SPI half-period. Register `0x15`
returns interface version `0x05`.

For a UART transmit smoke test, assemble `examples/uart_tx.isa` with
`python -m motif.assembler examples/uart_tx.isa -o uart.spi`. Send each three-byte
frame in `uart.spi` as a separate host command. Write `0x55` to TX register
`0x10`, then write `0x01` to control register `0x00`. Observe the 8N1 frame on
`uio[0]` at about 115,200 baud. To use the default SPI target after reset,
write `0x09` to control, use `uio[0]` through `uio[3]` for CS, SCLK, MOSI and
MISO, and read bytes received from the protocol controller at register `0x11`.

The reset state selects the target engine and disables execution. Disable
before loading a program, changing pin permissions, or switching engines.
Sequencer pins 0–7 use `uio[0:7]`. Pins 8–12 sample `ui[3:7]` and independently
drive `uo[1:5]`. Pins 13–14 drive `uo[6:7]`. Dedicated outputs idle low when
released. The repository's architecture guide specifies the register and
instruction formats.

## External hardware

Supply a core clock and a digital SPI host. Match protocol signal levels to the
board. I²C and 1-Wire use external pull-ups on the bidirectional pins. The JTAG
example needs a target that selects a 32-bit IDCODE register on TAP reset.
Program memory and FIFOs are volatile. Reload after the chip loses power.
