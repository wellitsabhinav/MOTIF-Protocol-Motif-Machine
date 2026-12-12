# Demonstrated protocols

Examples use the same Tiny Tapeout top and are selected over the host SPI port.
Rates assume a 50 MHz core clock and describe the digital test schedules.

| Protocol | Sequencer program | Target engine |
| --- | --- | --- |
| UART | [8N1 TX](../examples/uart_tx.isa), 434 clocks/bit on `uio[0]`. Queue bytes to transmit | 8N1 RX on `uio[2]`, with stop-bit validation and recovery |
| SPI | [Mode-0 controller](../examples/spi_mode0.isa), 3.125 MHz. `uio[0:3]` are MOSI, SCK, MISO and CS respectively. Queue one TX byte per received byte | Mode-0 full-duplex target. Default `uio[0:3]` are CS, SCK, MOSI and MISO |
| I²C | [Seven-bit write controller](../examples/i2c_write.isa), standard-mode timings with SDA/SCL on `uio[0:1]`. Queue the write address byte and one payload byte. Each ninth bit is returned as ACK = 0 or NACK = 1 | Seven-bit target with programmable address, ACK/NACK, repeated START and stretching. Default SCL/SDA on `uio[1:2]` |
| JTAG | [Single-TAP IDCODE read](../examples/jtag_idcode.isa). TMS, TCK and TDI on `uo[2:4]`, TDO on `ui[7]`. Four returned bytes, least significant first | |
| Microwire | | Bounded 93LC46 x16 READ at address zero, including dummy zero and two queued bytes |
| 1-Wire | | Reset/presence response and silence after interrupted short pulses |
| LIN | | Digital break/sync at 20 kbit/s, returning a token |
| Externally framed stream | | Timed byte receive after a frame edge |

The I²C firmware stops after one write and follows an address NACK directly to
STOP. Queue a payload after the address ACK if you need to avoid retaining an
unused payload in the TX FIFO after NACK. The program can hold SCL low awaiting
that byte. The tested scope is a single controller and one addressed write.
The JTAG program assumes reset selects the target's 32-bit IDCODE register.

1-Wire covers initialization only. LIN coverage ends at the sync byte.
Microwire uses a preloaded response to one command. The examples run with
digital peer models. Board operation requires appropriate voltage levels,
pull-ups for open-drain buses, and any protocol-specific transceiver.
[Verification scope](verification.md) · [Earlier experiments](appendix.md)
