# Run a MOTIF program

Use Python 3.11 or newer. The assembler only needs the standard library.
From the repository root, build the UART example.

```sh
python -m motif.assembler examples/uart_tx.isa -o uart.spi
```

After `python -m pip install -e .`, the same assembler is available as
`motif-asm`. Use `--format hex` to inspect the 32 words or build a simulator
memory image.

The same command produces target-engine images from the Python profile
builders. For example, `python -m motif.assembler --target i2c -o i2c-target.spi`
loads the default seven-bit target at address `0x52`. The available profiles are
`spi`, `uart`, `i2c`, and `timed-stream`. To start a target profile after upload,
read register `0x00` and write its value with bit 0 set.

## Wire the board

Connect the host's SCLK, CS, MOSI and MISO to `ui[0]`, `ui[1]`, `ui[2]` and
`uo[0]`. Supply the example core clock of 50 MHz and hold reset low for at
least four core clocks. Set `ena` high and release reset. Use SPI mode 0 with
at least eight core clocks in each host half-period. At 50 MHz this allows up
to 3.125 MHz on the host SPI link.

Connect the UART receiver or logic analyzer to `uio[0]` and ground. Adapt the
other example connections from the protocol table. Bidirectional open-drain
buses require external pull-ups. [Protocol pin assignments](protocol-support.md)

## Send the image

Each example image contains register writes and leaves execution disabled. Send
each three-byte triplet with a fresh CS assertion. In this Python example,
`spi.transfer` denotes the board host's full-duplex SPI call with one CS pulse.

```python
from pathlib import Path

image = Path("uart.spi").read_bytes()
for offset in range(0, len(image), 3):
    spi.transfer(image[offset:offset + 3])

assert spi.transfer(bytes([1, 0x15, 0]))[2] == 5
spi.transfer(bytes([2, 0x10, 0x55]))  # TX byte
spi.transfer(bytes([2, 0x00, 0x01]))  # Start at word 0
```

The UART waveform idles high, drives a low start bit, sends `0x55` LSB-first,
and ends with a high stop bit. For the other programs, read `0x13` for FIFO
counts and `0x11` to pop each RX byte. Write zero to `0x00` before reloading or
switching mode. Reset clears volatile programs and FIFOs. [Register reference](architecture.md#host-spi-registers)

## Reproduce the digital tests

Install Icarus Verilog and VVP, then run the model, RTL, and top-level host tests.

```sh
python -m pip install -e '.[test]' -r test/requirements.txt
python -m pytest -q
python -m tools.rtl_check
python -m tools.host_check --output build/v5/rtl-host.json --build-dir build/v5/rtl-host
```

On Windows, use `".[test]"` for the editable install argument. If Icarus's
backend lives outside its standard location, pass it in `IVERILOG_BASE`.
The [verification guide](verification.md) covers the formal checks and the
routed functional tests.
