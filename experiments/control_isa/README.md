# Standalone sequencer study

The first control ISA ran UART TX, full-duplex SPI controller and an I²C
address byte through the same shifters, pin operations, timer and loop counter.
It used 32 words of 24 bits and a parallel loader. Its matched CMOS5L synthesis
used 77,276 µm², including the synchronizer and pad guardian. The standalone
controller tests exercised interrupted waits, branches, ownership faults,
open-drain stretching and abort during a blocked FIFO transfer.
[V4 benchmark and measurement boundary](../jane_street_benchmark/README.md)

The sequencer is now part of the main Tiny Tapeout RTL. The host-accessible
version adds pin expansion, subroutines, a stall watchdog and SPI program
loading. The design has one assembler, `motif-asm`, shared by the board examples
and this block-level test. [Current architecture and ISA](../../docs/architecture.md)

Run `python -m experiments.control_isa.verify` with Icarus Verilog and VVP to
check the local sequencer interface. The runner uses the current UART and SPI
examples and the [archived I²C address-only fixture](examples/i2c_write.isa).
The [top-level tests](../../docs/verification.md) cover the full I²C write and
JTAG IDCODE through the host port.
