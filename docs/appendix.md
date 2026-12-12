# Research appendix

## From protocol actors to a sequencer

The early engine shared sampling, shifting, framing and byte movement between
SPI and UART. A first I²C exchange circuit coupled those operations with a
mandatory byte acknowledgment. It produced `A5FF` where the independent
Microwire test expected `A55A`. Splitting receive, decisions, responses, and
direction changes allowed the table to reproduce the continuous 16-bit
Microwire read. [Early model and measurements](generalization.md) ·
[I²C/Microwire decomposition](../experiments/exchange_decomposition/report.md)

Frozen v2 passed the original regressions but answered an interrupted short
1-Wire pulse with a false presence signal. V3 added a duration-qualified wait
and passed the 1-Wire repair cases. With the instruction format fixed, a later
LIN break/sync configuration passed 34 cases against an independent oracle.
Frozen v3 missed timing during physical qualification and the final routing
attempt reached its runtime limit. The frozen model and test suite can be
rechecked at `638c2ee4e7c9f53c64e6f660331747e5a79b570d`.
[V3 report](research/v3_temporal_qualification/final_report.md) ·
[Historical reproduction](v3_physical_reproduction.md)

V4 pipelined table fetch, execution, and commit. The 6×4 v4 package passed the
50 MHz checks, all nine Tiny Tapeout prechecks, and five routed functional
tests. Its compact signoff receipt names the build snapshot and hashes; the
repository commit `0541ed6d56582a3ecb4803225a10feec0c82b37a` supplies the matching
source bytes. [Redesign evidence](../research/kill_or_redesign/decision.md) ·
[V4 physical results and provenance](physical.md) · [V4 release package](https://github.com/wellitsabhinav/MOTIF-Protocol-Motif-Machine/releases/tag/motif-0541ed6-50mhz)

The v4 walkthrough shows how to reproduce the I²C ACK/NACK trace and inspect
the earlier macro in KLayout.
[V4 emulator-to-GDSII walkthrough](https://github.com/wellitsabhinav/MOTIF-Protocol-Motif-Machine/blob/cc7ebd83a8692104767b8b5d7459c75fbe60477a/docs/GETTING_STARTED.md)

The following v4 waveform shows MISO being released after a three-clock partial
selection. The next selection delivers `0xC5` through the RX FIFO. It comes
from the zero-delay routed simulation. [Waveform samples](evidence/spi-recovery.json)

![V4 routed SPI abort and recovery waveform](evidence/spi-recovery.png)

The parallel control-ISA study tested whether firmware could implement UART TX,
SPI controller and clock-stretched I²C using individual pin instructions. Its
standalone byte interface and program store became the sequencer in the 8×4
design. The current host port adds SPI upload, FIFO streaming, pin expansion,
subroutines and a watchdog. [Standalone checks](../experiments/control_isa/README.md) ·
[Matched historical benchmarks](../experiments/jane_street_benchmark/README.md)
