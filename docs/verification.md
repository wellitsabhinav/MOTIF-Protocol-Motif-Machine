# Verification and AI use

## Check the wire behavior

The cocotb suite programs the Tiny Tapeout top through its host SPI pins. A
peer observes wire levels and drives input pins, while the test checks decoded
bytes, timing, and FIFO results. UART checks every clock of two frames. SPI
checks the clock spacing, chip select and both byte streams. An independent
I²C target resolves the open-drain bus and tests address and data ACK/NACK,
stretching, and STOP. A JTAG TAP model clocks a known IDCODE through TDO and
checks the four bytes read back from the chip.

The same suite checks all dedicated input and output pins, engine selection,
atomic program writes, reset, and watchdog release. It exercises the target
engine's UART, SPI, I²C, timed stream, Microwire, and 1-Wire configurations.
The target-engine acceptance runner adds 34 LIN cases, longer temporal tests,
and model comparisons. [Top-level tests](../test/test.py) ·
[Target acceptance runner](../research/kill_or_redesign/fec_acceptance.py)

## Check the implementation

`python -m pytest -q` runs the executable Python model and tooling tests.
`python -m tools.rtl_check` compares model and RTL observations at core-clock
resolution. `python -m experiments.control_isa.verify` exercises local
sequencer timing and FIFO backpressure. `python -m tools.formal_check` uses
Yosys to prove the pad guardian's output-enable and drive rules and check
bounded watchdog and temporal cases. The proof scopes are the individual
circuits and harnesses. The temporal harness checks consecutive observation
counting, acquisition and clearing, and the registered delay from qualification
to execution. [RTL and formal commands](rtl-verification.md)

The pinned LibreLane flow checks placement and routing, extracted timing at
three corners, design rules, LVS and antenna rules. Tiny Tapeout precheck
tests the packaged GDS. Zero-delay gate-level simulation runs the same
wire-level suite against the routed netlist. The timing and functional checks
answer different questions. [GDS workflow](../.github/workflows/gds.yml) ·
[Toolchain lock](../flow-lock.json) · [Current results](status.md)

## AI use

We used OpenAI Codex to help refactor the executor, implement the sequencer
host interface, write assembler and firmware code, generate test scaffolding,
triage routing runs, and edit this write-up. We checked the generated RTL and
software by running the same repeatable commands used for other changes. That
included comparing the target design against the Python model, testing host
uploads against independent wire peers, and checking I/O ownership and release
with directed tests and formal properties. Timing and manufacturability claims
come from the pinned flow reports. We kept failed protocol and routing results
with their source and evidence so they can be reproduced. [Research appendix](appendix.md)
