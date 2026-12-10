# MOTIF — Protocol Motif Machine

MOTIF is an open-source, reprogrammable serial-I/O emulator for Tiny Tapeout.
A host configures the pins and timing and can upload a 128-byte transaction
program over SPI. The engine observes the external pins and responds on its
own clock. [Run MOTIF](docs/GETTING_STARTED.md) ·
[Verified Tiny Tapeout package](#verified-tiny-tapeout-submission) ·
[Host interface](docs/host-interface.md)

## Why Jane Street asked for a protocol emulator

A designer debugging a serial link may need to impersonate a peripheral,
change the timing of a response, or reproduce an interrupted transfer. A
fixed peripheral implements a predetermined role and set of frame rules.
Jane Street's challenge asks for an open-source ASIC whose protocol behavior
can be programmed after fabrication. The brief starts with UART, SPI and I²C
and specifies a maximum of 8×4 Tiny Tapeout tiles on IHP CMOS5L.
[Jane Street competition brief and rules](https://blog.janestreet.com/protocol-emulator-asic-competition/)

### How we interpreted the challenge

Serial protocols share operations such as detecting a frame boundary, waiting
for a level or edge, shifting bits, and deciding how to respond to a field.
MOTIF exposes those operations through configuration registers and a table of
sixteen 64-bit entries. The entries select triggers, actions, and successors.
The datapath reuses its sampler, timers, shifters, and FIFOs across workloads.
A transaction stages its pad and FIFO effects until its action chain succeeds.
The pad guardian checks output ownership, and a configured watchdog can release
a stalled transaction. [Execution model](docs/execution-model.md) ·
[Architecture](docs/architecture.md)

### What designers can do with MOTIF

- **Iterate on an interface.** Change an address, pin assignment, timing
  parameter, or ACK policy through the host port. A configuration within the
  available operations, timing, and I/O uses the same hardware.
- **Reproduce failure cases.** Drive a wrong address, partial frame, or full
  FIFO in simulation. Inspect whether MOTIF releases the bus and whether
  complete bytes reach the host.
- **Check the design at each stage.** Start with the Python model, exercise
  the real host interface in RTL simulation, then inspect the routed macro
  and its reports. [Emulator-to-GDSII walkthrough](docs/GETTING_STARTED.md)

## Run the I²C example

From a checkout with Python, GNU Make, Icarus Verilog, and VVP available, run
the test that programs the RTL over the dedicated host SPI port.

```sh
python -m pip install -r test/requirements.txt
make -C test COCOTB_TEST_FILTER=runtime_i2c_qualification
```

![Measured RTL simulation traces showing 0x55 ACKed and then NACKed after an SPI table update](docs/evidence/i2c-reprogramming.png)

Both captures show the I²C controller sending `0x55`. At the shaded ninth
clock, MOTIF first pulls SDA low to acknowledge the byte. After the host
loads the data-NACK entry, MOTIF releases SDA and the pulled-up line stays
high. [Reproduce the test and load both programs](docs/GETTING_STARTED.md#run-the-rtl-emulator)

## Verified Tiny Tapeout submission

GitHub Actions built and verified the 6×4 IHP SG13CMOS5L submission from
commit `0541ed6`. The release ZIP is the submission artifact from that run.
[Download the verified submission ZIP](https://github.com/wellitsabhinav/MOTIF-Protocol-Motif-Machine/releases/download/motif-0541ed6-50mhz/motif-0541ed6-tt_submission.zip) ·
[Release notes](https://github.com/wellitsabhinav/MOTIF-Protocol-Motif-Machine/releases/tag/motif-0541ed6-50mhz) ·
[GitHub Actions run](https://github.com/wellitsabhinav/MOTIF-Protocol-Motif-Machine/actions/runs/48573955756)

ZIP SHA-256 `c5d5815bd655727d8b08e9a2b5eeac817856358f86babcf5a0ecf7ff21a11b7d`

![Full 6 by 4 MOTIF macro and routing zoom rendered from the verified GDSII](docs/evidence/routed-motif-gds.png)

The outline is the macro boundary. The dashed box maps to the routing detail,
which includes the Metal1–Metal4 drawing layers. [Open the layout in KLayout](docs/GETTING_STARTED.md#inspect-the-routed-gdsii)

### 50 MHz post-route timing

The hardened top used a 20 ns clock period. Worst slack is the smallest
margin across timing paths at each corner. Setup and hold both had zero
violations at all three corners.

| Process corner | Voltage (V) | Temperature (°C) | Worst setup slack (ns) | Worst hold slack (ns) |
| --- | ---: | ---: | ---: | ---: |
| Fast | 1.32 | −40 | +9.314 | +0.071 |
| Typical | 1.20 | 25 | +8.061 | +0.235 |
| Slow | 1.08 | 125 | +4.838 | +0.531 |

### Tiny Tapeout prechecks

All nine prechecks passed on the submitted GDS. [GitHub precheck report](https://github.com/wellitsabhinav/MOTIF-Protocol-Motif-Machine/actions/runs/48573955756/job/149323108354)

| Precheck | Result |
| --- | --- |
| KLayout pin label overlapping drawing | Pass |
| KLayout SG13CMOS5L DRC | Pass |
| KLayout zero area | Pass |
| KLayout Checks | Pass |
| Pin check | Pass |
| Boundary check | Pass |
| Layer check | Pass |
| Cell name check | Pass |
| Analog pin check | Pass |

OpenROAD reported zero antenna violations. Detailed-route DRC, Magic DRC,
and LVS reported zero errors. All five routed gate-level tests passed.
[GitHub gate-level test results](https://github.com/wellitsabhinav/MOTIF-Protocol-Motif-Machine/actions/runs/48573955756/job/149323108106)

## Demonstrated protocol workloads

| Starter protocol | Demonstrated on the integrated top | Recovery exercised |
| --- | --- | --- |
| UART | 8N1 receive at 115.207 kbaud through the shared timed sampler | Discard a frame with a bad stop bit and receive the next good byte |
| SPI | Mode-0 full-duplex target at 3.125 MHz using the shared shifters | Release MISO at deselection, discard a partial byte, and receive the next selection |
| I²C | Programmable 7-bit target receiving a data byte at 100 and 400 kHz | NACK a wrong address, discard a partial byte at STOP, and accept the next addressed write |

The transaction table also runs a bounded Microwire x16 READ, a 1-Wire
reset/presence exchange, and a LIN break/sync receiver. Those workloads exercise
different framing, level qualification and response timing on the uploaded
table. The measured coverage here comprises those six protocol families.
[Protocol fixtures and stretch goals](experiments/jane_street_benchmark/README.md) ·
[v4 acceptance suite](research/kill_or_redesign/fec_acceptance.py)

### Load a program

The host disables execution, sets the pin and timing registers, writes the
128-byte table image, and enables the engine. The Python configuration builders
produce the little-endian table for the integrated top. For example, this
generates the default I²C target image.

```python
from pathlib import Path

from motif.protocols.i2c import target
from motif.transaction import host_bytes

Path("i2c-target.bin").write_bytes(host_bytes(target().program))
```

An entry selects an opcode, trigger, two successors and operands. The executor
fetches and predecodes the entry, executes into working state, and commits pad
changes and FIFO effects when the chain succeeds. The pad guardian independently
suppresses unauthorized drive. A programmable inactivity watchdog releases a
stalled transaction when enabled. I²C uses external pull-ups on the selected
open-drain lines. [Entry encoding and register writes](docs/host-interface.md) ·
[Executor RTL](src/motif_transaction.sv) · [Pad guardian RTL](src/motif_pad_guardian.sv)

The separate control-ISA experiment supplies an assembler and runnable UART,
SPI and I²C programs. Its byte-stream and program-loader boundary provides a
smaller comparison point for the integrated host and FIFO interface.
[Control ISA and example assembly](experiments/control_isa/README.md)

## Routed benchmark and verification

![Routed MOTIF benchmark showing typical power by protocol, setup and hold slack by corner, and cell and die area](docs/evidence/motif-benchmark.png)

**Figure 1.** Panel A shows average power during two successful transfers per
profile. OpenSTA uses the pin transitions in the routed VCD and the extracted
wire resistance and capacitance at 1.20 V and 25 °C. The 50 MHz clock tree
contributes about 2.70 mW in each profile. Panels B and D show the
smallest setup and hold margin across paths at each process, voltage, and
temperature corner. Positive slack meets the timing constraint. Panel C shows
the sum of standard-cell areas and the area inside the macro boundary. All four
protocol profiles reuse the same macro. [Timing, power, check results, and artifact hashes](docs/evidence/motif-signoff.json)

![Routed SPI waveform showing a three-clock selection followed by an eight-clock selection and MISO output enable](docs/evidence/spi-recovery.png)

**Figure 2.** Each panel aligns time to its own chip-select assertion and uses
the same microsecond scale. The shaded interval shows active-low `CSₙ`. Panel A
shows an interrupted three-clock selection. The dashed edge releases MISO, and
the host reads an empty RX FIFO. Panel B shows a fresh eight-clock selection that
delivers `0xC5`. The traces use zero-delay routed logic to check behavior. Figure
1 reports the extracted timing margins. [Waveform samples and VCD hash](docs/evidence/spi-recovery.json) ·
[Matched design comparison and recovery costs](experiments/jane_street_benchmark/README.md#matched-mapping-comparison)

The Tiny Tapeout workflow builds the CMOS5L macro and runs its precheck and
gate-level simulation. Local acceptance also checks the v4 temporal, 1-Wire,
LIN, I²C, Microwire, sequencer, and fixed actor cases. Codex assisted with RTL
refactoring, routing experiments, benchmark automation, and documentation.
[Pinned build workflow](.github/workflows/gds.yml) · [Toolchain lock](flow-lock.json)

The local benchmark package passed all nine Tiny Tapeout prechecks and five routed
functional tests. The routing configuration uses a 35% antenna-repair margin
and allows six detailed-route repair passes. The final OpenROAD check reports
zero antenna violations. The dedicated IHP antenna check also reports zero
violations on the packaged GDS. Routing DRC, Magic DRC and LVS report zero errors.
[Routing configuration](src/config.json) · [Verification receipt](docs/evidence/motif-signoff.json)

```sh
python -m pip install -e '.[test]'
python -m pytest -q
python -m tools.rtl_check
python -m research.kill_or_redesign.fec_acceptance
```

The wire-level checks require Icarus Verilog and VVP. The benchmark guide covers
waveform generation, Yosys mapping, and figure reproduction. Full waveforms and
physical packages are generated build artifacts. The model lives in `motif/`
and the synthesizable top in `src/`. [Getting started](docs/GETTING_STARTED.md) ·
[Verification notes](docs/verification.md)

## Research history

The archived v2 and v3 campaigns retain their identified results. V3 introduced
temporal WAIT, qualified the 1-Wire reset/presence workload, and later passed
34 independently selected LIN break/sync cases. Its physical diagnosis records
the setup failure and six-hour routing timeout at the campaign's fixed target.
[V2 decomposition](experiments/exchange_decomposition/report.md) ·
[V3 freeze and campaign report](docs/research/v3_temporal_qualification/final_report.md) ·
[V3 physical diagnosis](docs/research/v3_temporal_qualification/physical_attempt_3_diagnosis.md) ·
[Verified HTML demonstrations](https://github.com/wellitsabhinav/MOTIF-Protocol-Motif-Machine/actions/runs/38507387085/artifacts/11868951515)

MOTIF is licensed under Apache-2.0. [License](LICENSE)
