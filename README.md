# MOTIF — Protocol Motif Machine

MOTIF is a reprogrammable serial protocol emulator for the Jane Street ASIC
competition. A host loads a program over SPI to change what the chip does on
its protocol pins. The same 8×4 Tiny Tapeout design transmits UART, controls
SPI and I²C buses, and reads a JTAG device ID by switching programs.
[Competition brief](https://blog.janestreet.com/protocol-emulator-asic-competition/) ·
[Download the verified 8×4 package](https://github.com/wellitsabhinav/MOTIF-Protocol-Motif-Machine/releases/download/motif-v5-50mhz/motif-v5-tt-submission.zip)

## Run a demo in simulation

Use a Linux shell with Python 3.11 or newer, GNU Make, Icarus Verilog and VVP.
From the repository root, run the JTAG example against the chip's RTL.

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r test/requirements.txt
make -C test COCOTB_TEST_FILTER=sequencer_jtag_idcode
```

The test assembles `jtag_idcode.isa`, uploads it through the RTL's host SPI pins,
and checks that it resets a simulated JTAG device and reads IDCODE `0x4BA00477`.
Look for `sequencer_jtag_idcode` to pass. Open `test/tb.fst` in GTKWave to inspect
TCK on `tb.uo_out[3]`, TMS on `tb.uo_out[2]`, and TDO on `tb.ui_in[7]`. To run
the UART, SPI and I²C examples through the same top module as well, use
`COCOTB_TEST_FILTER=sequencer_`.
[Wire-level tests](test/test.py)

## Load UART TX on a board

1. **Wire the host.** Connect SCLK to `ui[0]`, active-low CS to `ui[1]`, MOSI
   to `ui[2]`, and MISO to `uo[0]`. Connect a UART receiver or logic analyzer to
   `uio[0]` and share ground. Provide a 50 MHz core clock, set `ena` high, and
   hold reset low for at least four core clocks before releasing it.
2. **Set up SPI.** Use mode 0, MSB-first, at 3.125 MHz or slower at the example
   core clock. Give each three-byte command its own CS pulse. A write sends
   `02 address value`. A read sends `01 address 00` and returns the value in
   the third byte.
3. **Build the image.** The assembler emits SPI writes that load the pin
   permissions and program. Execution starts when the host enables it.

   ```sh
   python -m motif.assembler examples/uart_tx.isa -o uart.spi
   ```

4. **Upload and run.** Pass your board host's SPI transfer function to this
   example. Each call sends three bytes, returns the three bytes read on MISO,
   and pulses CS once.

   ```python
   from pathlib import Path

   def transmit_uart_example(transfer):
       assert transfer(bytes.fromhex("01 15 00"))[2] == 5  # Host interface version
       image = Path("uart.spi").read_bytes()
       for offset in range(0, len(image), 3):
           transfer(image[offset:offset + 3])
       transfer(bytes.fromhex("02 10 55"))  # Queue 0x55 in the TX FIFO
       transfer(bytes.fromhex("02 00 01"))  # Start execution at word 0
   ```

5. **Check the wire.** Set the decoder to 115,200 baud, eight data bits, no
   parity, and one stop bit. The line idles high, then sends a low start bit,
   `0x55` least-significant bit first, and a high stop bit. Each bit lasts
   434 core clocks.

The same assembler can load the target engine. The command below builds an I²C
target at seven-bit address `0x52`, with SCL on `uio[1]` and SDA on `uio[2]`.
Use external pull-ups. After upload, read control register `0x00` and write its
value back with bit 0 set to start it.

```sh
python -m motif.assembler --target i2c -o i2c-target.spi
```

Use a fresh reset between bench examples to clear both byte queues. The host
can also disable execution and load a new program while the chip stays powered.
[Board guide](docs/GETTING_STARTED.md) · [Host register map](docs/architecture.md#host-spi-registers)

## Try another protocol

| Firmware | Protocol-side wiring | Expected result |
| --- | --- | --- |
| [UART TX](examples/uart_tx.isa) | TX on `uio[0]` | One 8N1 frame per queued byte at about 115,200 baud |
| [SPI controller](examples/spi_mode0.isa) | MOSI, SCK, MISO, CS on `uio[0]`–`uio[3]` | Mode-0 full-duplex transfer at 3.125 MHz. One received byte per queued byte |
| [I²C write controller](examples/i2c_write.isa) | SDA on `uio[0]`, SCL on `uio[1]`, with external pull-ups | Seven-bit address and one data byte, with clock stretching. Each response is `0` for ACK or `1` for NACK |
| [JTAG IDCODE](examples/jtag_idcode.isa) | TMS, TCK and TDI on `uo[2]`–`uo[4]`, TDO on `ui[7]` | Reset one JTAG device that selects IDCODE on reset, then return the four ID bytes least-significant first |

Build these images by passing the corresponding `.isa` file to the assembler.
For the I²C controller, queue a write address byte such as `0xA4` for address
`0x52`, followed by the payload. For a program that returns data, read the RX
FIFO count in bits `[2:0]` of register `0x13`. Read `0x11` once per byte.
[Target modes, example scope and electrical requirements](docs/protocol-support.md)

## How the chip runs different protocols

The **sequencer** stores 32 instruction words. Firmware can sample 13 protocol
pins and drive 15, including eight bidirectional pins. Its instructions set wire
timing, wait for levels, shift bits, and exchange bytes with the host. The JTAG
program advances the test port through its states and shifts the captured ID
into the receive queue. The **target engine**
uses a 16-entry event table to combine sampling, shifting, and responses to
incoming wire events. It covers UART receive and SPI and I²C target operation.
The host selects one engine at a time. Pad ownership checks guard outputs, and
a programmable watchdog can release stalled transfers.
[Architecture and instruction set](docs/architecture.md)

## Inspect the routed design

Download and extract the package linked above. In KLayout, open
`tt_submission/tt_um_wellitsabhinav_motif.gds`. The `evidence/` directory
contains the timing, precheck, and routed-test reports. The archive is tied to
source commit `aa2e2cd` and lists hashes for its build inputs.

| Check | Result |
| --- | --- |
| Tiny Tapeout precheck | All nine checks passed |
| Routed functional tests | All ten passed, including the four firmware examples |
| Extracted 50 MHz timing | Setup and hold passed at all three corners. Tightest margins were +5.943 ns setup and +0.062 ns hold |
| Physical checks | Zero routing DRC, Magic DRC, LVS or antenna errors. Eight max-fanout warnings |
| Software and formal | 422 Python tests and six formal checks passed |

[Physical evidence](docs/status.md#routed-84-layout) ·
[Verification and AI use](docs/verification.md) ·
[Tiny Tapeout datasheet](docs/info.md) ·
[Research appendix](docs/appendix.md) · [Apache-2.0 license](LICENSE)
