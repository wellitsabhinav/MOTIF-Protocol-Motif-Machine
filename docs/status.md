# Current status

The v5 Tiny Tapeout configuration uses 8×4 tiles and targets a 50 MHz core clock
on IHP SG13CMOS5L. The chip contains the runtime-loadable sequencer and the
target engine. The sequencer programs cover UART TX, SPI controller, I²C write
controller, and JTAG IDCODE. [Architecture](architecture.md) · [Test scope](verification.md)

## Digital verification

The current suite passes 422 Python tests, six formal checks, and ten RTL
tests driven through the board-level pins. The RTL tests cover the four
sequencer programs, all dedicated protocol pins, and the original target
configurations. The target acceptance runner passed 167 cases, including 34
LIN break/sync cases and 18 1-Wire reset/presence cases.
[Reproduction commands](GETTING_STARTED.md#reproduce-the-digital-tests) ·
[Target acceptance runner](../research/kill_or_redesign/fec_acceptance.py)

## Routed 8×4 layout

The local layout occupies 1,724.16 × 710.64 µm and uses 388,000 µm² of
standard cells. Extracted timing passes at 50 MHz in all three corners.

| Corner | Worst setup slack (ns) | Worst hold slack (ns) |
| --- | ---: | ---: |
| Fast, 1.32 V, −40 °C | +9.640 | +0.062 |
| Typical, 1.20 V, 25 °C | +8.584 | +0.222 |
| Slow, 1.08 V, 125 °C | +5.943 | +0.508 |

The routed netlist passes all ten host and wire-level tests. Detailed routing
and Magic report zero DRC errors, LVS matches, and both the OpenROAD and IHP
antenna checks report zero violations. The extracted reports flag eight
max-fanout violations and zero slew or capacitance violations. The package's
GDS, LEF, and netlist match the checked files byte-for-byte. All nine Tiny
Tapeout prechecks passed, including the full KLayout CMOS5L DRC deck.
[Source and layout hashes](evidence/motif-v5-physical.json)

The signoff receipt for the earlier 6×4 package is in the research appendix.
[Earlier layouts and reproduction](appendix.md)
