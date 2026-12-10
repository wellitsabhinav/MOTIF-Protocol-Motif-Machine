# Motif protocol benchmark

The benchmark covers Jane Street’s three starting protocols at a 50 MHz core clock. It exercises the standalone control ISA and the integrated Fetch/Execute/Commit (F/E/C) Tiny Tapeout top. The ISA boundary has a parallel loader and ready/valid byte ports. The integrated boundary includes host SPI, two four-byte FIFOs and the 16-entry transaction table. Both were mapped flat using the same CMOS5L Liberty and Yosys/ABC recipe. [Jane Street competition brief](https://blog.janestreet.com/protocol-emulator-asic-competition/)

## Routed Tiny Tapeout top

The [current routed benchmark](../../README.md#routed-benchmark-and-verification)
uses the routed standard-cell netlist, extracted interconnect and clock tree.
Each wire profile checks its own stimulus and matches RTL wire cadence. OpenSTA
estimates nominal-window power at 1.20 V and 25 °C from the routed VCD pin
activity. The receipt binds the timing corners, routed cell area, prechecks and
package hashes to the tested revision. [Routed verification receipt](../../docs/evidence/motif-signoff.json)

Regenerate the routed, matched-mapping and SPI recovery figures with Matplotlib
3.9.2. The small JSON receipts contain the measurements and waveform samples
used by the renderers.

```sh
python -m experiments.jane_street_benchmark.plot --matched-receipt docs/evidence/matched-mapping.json
python -m experiments.jane_street_benchmark.plot_recovery
```

Pass `--waveforms /path/to/waveforms.zip` to `plot_recovery` to extract the
samples again and verify the routed SPI trace hash.

## Matched-mapping comparison

![Matched CMOS5L mapping comparison of the standalone ISA and integrated top across power, area, timing and recovery logic](../../docs/evidence/matched-mapping.png)

Panel A compares nominal-window power for the two hardware boundaries. The ISA
drives UART TX and acts as SPI and I²C controller. The integrated top receives
UART and acts as SPI and I²C target with host SPI and FIFOs inside the measured
boundary. Panel B measures the mapped cell area with and without a fixed
fanout-eight buffer tree. Panel C measures the effect of that same buffer tree
on the slow-corner setup margin. Panel D shows isolated cell areas for the
guardian and watchdog logic used in recovery. The maps use the same CMOS5L
libraries and ideal interconnect for both designs. [Mapped measurements and source hashes](../../docs/evidence/matched-mapping.json)

## Protocol coverage

| Jane Street protocol | Tier | Benchmarked profile | Additional state or timing for broader coverage |
|---|---|---|---|
| UART | Start | ISA TX and integrated RX, 8N1 at 115.207 kbaud | Receive-side start and stop validation, partial-byte discard and resynchronization are direction-specific. Other formats remain unmeasured. |
| SPI | Start | Mode 0 full duplex, ISA controller and integrated target at 3.125 MHz | Each additional mode needs its own idle polarity, sample/shift edges and first/last-bit checks. Modes 1–3 remain unmeasured. |
| I²C | Start | ISA controller address byte and ACK/NACK. Integrated seven-bit target receives one data byte. Both run at 100 and 400 kHz nominal SCL cadence. | Open-drain line ownership, ACK phases, repeated START, arbitration and stuck-line recovery matter for broader coverage. The digital fixtures exercise the listed subsets. |
| Low-speed USB | Stretch | Unmeasured | At 1.5 Mbit/s there are 33⅓ core clocks per bit. NRZI, bit stuffing, CRC, reset and end-of-packet decoding all need state and a suitable electrical interface. |
| 10 Mbit Ethernet | Stretch | Unmeasured | There are five core clocks per bit at 10 Mbit/s. Raw Manchester signaling needs a half-bit timebase, preamble and frame detection, and CRC. The PHY boundary controls which responsibilities land in the emulator. |
| JTAG | Other | Unmeasured | TAP state, TMS-controlled reset, IR/DR shift boundaries, and TDO timing relative to TCK. |
| SWD | Other | Unmeasured | SWDIO turnaround, command and data parity, ACK/WAIT/FAULT, and line-reset recovery. |
| PS/2 | Other | Unmeasured | Bidirectional open-drain clock/data, start/stop, odd parity, host inhibit and timeout recovery. |
| CAN bus | Other | Unmeasured | Sample timing, dominant/recessive arbitration, stuffing, CRC, ACK, and error confinement including bus-off. |

The I²C fixtures use a nominal 5.0 µs low and 5.0 µs high at 100 kHz, and 1.4 µs low and 1.1 µs high at 400 kHz. Byte and transaction boundaries can add gaps. The benches resolve pull-ups as ideal digital levels. [NXP I²C bus specification](https://www.nxp.com/docs/en/user-guide/UM10204.pdf)

Protocol references for the unmeasured responsibilities. [USB-IF USB 2.0 specification](https://www.usb.org/document-library/usb-20-specification) · [IEEE 802.3 Ethernet](https://standards.ieee.org/ieee/802.3/10422/) · [Arm Debug Interface architecture](https://documentation-service.arm.com/static/622222b2e6f58973271ebc21) · [University of Toronto PS/2 protocol reference](https://www-ug.eecg.toronto.edu/msl/nios_devices/datasheets/PS2%20Protocol.htm) · [Bosch M_CAN manual](https://www.bosch-semiconductors.com/media/ip_modules/pdf_2/m_can/mcan_users_manual_v331.pdf)

## Matched-mapping performance

| RTL boundary | Raw typical setup slack | Raw slow setup slack | Buffered typical setup slack | Buffered slow setup slack |
|---|---:|---:|---:|---:|
| Standalone control ISA | +8.870 ns | +2.979 ns | +10.450 ns | +9.705 ns |
| Integrated F/E/C top | −15.722 ns | −34.468 ns | +9.227 ns | +7.799 ns |

OpenSTA uses a 20 ns target, 4 ns input and output delays, 0.25 ns clock uncertainty, and an ideal clock and wires. Typical is 1.20 V at 25 °C and slow is 1.08 V at 125 °C. Both mapped designs use the same deterministic fanout-eight tree. The raw integrated slow path begins at reset.

## Matched-mapping power

| Nominal workload | ISA total | Integrated total |
|---|---:|---:|
| UART 8N1, 115.207 kbaud | 5.088 mW | 8.434 mW |
| SPI mode 0, 3.125 MHz | 5.528 mW | 8.421 mW |
| I²C, 100 kHz | 5.181 mW | 8.605 mW |
| I²C, 400 kHz | 5.194 mW | 8.613 mW |

The estimates use nominal-window pin activity and duty cycles from zero-delay simulations of the buffered CMOS5L netlists. OpenSTA computes cell-internal, net-switching and leakage components at the typical corner. The measured windows contain two wire transfers with each design’s respective role, and exclude table programming and the later recovery cases. Annotations cover more than 98% of the observed non-clock standard-cell pins in every profile. Unknown pins use OpenSTA’s activity handling. Board I/O, routed interconnect and physical clock-tree power are outside the estimate.

## Matched-mapping area

| RTL boundary | Mapped cells | Flip-flops | Raw mapped cell area | Cell area with fixed buffers |
|---|---:|---:|---:|---:|
| Standalone control ISA | 3,011 | 923 | 77,276.43 µm² | 84,272.76 µm² |
| Integrated F/E/C top | 9,309 | 1,540 | 158,462.02 µm² | 183,123.35 µm² |

Switching profiles reuses each design’s hardware area. The ISA stores 768 instruction bits and 32 validity bits. The integrated top allocates 1,096 host configuration bits including its 1,024-bit transaction table. The standalone ISA occupies 51.2% less mapped cell area, with a smaller hardware boundary and different roles. Jane Street allows up to 8×4 Tiny Tapeout tiles. `info.yaml` still configures this repository for 6×4 tiles. [Jane Street competition area rules](https://blog.janestreet.com/protocol-emulator-asic-competition/#the-rules)

## Rogue state and recovery

| Protocol | ISA observation | Integrated observation | ISA program |
|---|---|---|---:|
| UART | Abort cuts output enable during a frame. The next core edge resets the execution epoch, and a fresh `0x3C` frame passes the bit checker. A peer can have already sampled the partial frame. | A low stop bit sets the framing flag and leaves the RX FIFO empty. The next valid `0x3C` arrives through the host. | 9 / 32 words |
| SPI | Abort during the third SCK pulse releases all owned pads and cancels the partial byte. A fresh transfer returns `0xC5`. An external pull-up is needed if released CS must resolve high. | Ending a three-bit selection releases MISO and makes no partial RX byte available. The next selection receives `0xC5`. | 13 / 32 words |
| I²C | The sequencer stays in SCL `WAIT` for 512 clocks (10.24 µs) while the peer holds SCL low. Abort releases local outputs while the peer still holds the line. A fresh transfer passes after peer release, including a finite stretch. | A wrong address is NACKed and a STOP after three data bits discards the partial byte. The next addressed write returns `0x3C` through host SPI. | 25 / 32 words at each rate |

The ISA checks that the pad enables and byte handshakes are suppressed before the next rising edge of an abort. PC, halted and fault are checked on that edge. The original control regression also exercises malformed encodings, unauthorized drive, interrupted waits, and abort while a `PUSH` is blocked. Firmware validity uses a 32-bit loaded bitmap. Ownership and open-drain policy use 16 bits, outgoing requests another 16 bits, and halt/fault two bits. Pad requests and policy also serve ordinary transfers. [ISA execution contract](../control_isa/README.md)

The integrated engine has a programmable 16-bit watchdog age plus a trip bit, separate pad authority, and an executor that owns pending FIFO actions and pad changes until commit. This benchmark exercises framing and partial-byte recovery over the wire. Its I²C profiles leave the programmable watchdog disabled. [Integrated executor](../../src/motif_transaction.sv) · [Watchdog RTL](../../src/motif_watchdog.sv)

| Isolated CMOS5L mapping | Cells | Cell area |
|---|---:|---:|
| ISA pad guardian with the ISA’s pin bindings | 41 | 342.92 µm² |
| Full pad guardian with conflict and diagnostics exposed | 54 | 540.39 µm² |
| Integrated watchdog | 229 | 2,890.07 µm² |

ISA validity and halt/fault storage occupy 34 mapped flip-flops, about 1,665.62 µm² at the mapped cell’s 48.9888 µm² per bit. The standalone logic estimates give block costs. Integrated area can shift when synthesis shares logic across block boundaries. Arbitrary internal state corruption and single-event upset recovery remain unmeasured.

## VCD evidence

All eight design/profile pairs pass the self-checking benches at RTL and mapped gate level. The clock and data pulse histograms match between the two simulations for each profile. `summarize` writes 16 VCDs with picosecond timestamps, simulation logs, per-run window boundaries and the benchmark receipt to `build/jane_street_benchmark/waveforms.zip`. It also writes `build/jane_street_benchmark/benchmark.json`.

## Reproduce

Run from the repository root with Python 3.12, Icarus/VVP, Yosys/ABC, and OpenSTA 2.0.17. Stage the typical and slow pinned CMOS5L Liberty files under `build/pdk`, as named in `benchmark.py`. The I²C controller fixture retimes the example to the blog’s suggested frequencies and adds one instruction to equalize the first data-clock period. The integrated target programs through its normal host SPI port.

```sh
python -m experiments.jane_street_benchmark.benchmark map
python -m experiments.jane_street_benchmark.benchmark rtl
python -m experiments.jane_street_benchmark.benchmark gate
python -m experiments.jane_street_benchmark.benchmark sta-scripts
STA=/path/to/sta sh experiments/jane_street_benchmark/run_sta.sh
python -m experiments.jane_street_benchmark.benchmark summarize
```

The RTL and gate stages accept `--design` and `--profile` for individual replays. When the Windows Icarus launcher needs it, set `IVERILOG_BASE` to its `ivl` directory on a path without spaces. ABC also needs a writable temporary directory with a simple path on Windows. `refresh-activity` regenerates OpenSTA inputs from existing gate VCDs and checks their hashes first.
