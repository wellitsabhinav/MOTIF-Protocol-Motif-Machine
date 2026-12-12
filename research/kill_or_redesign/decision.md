MOTIF_REDESIGN

## 2026-12-10 — V4 passed routed signoff

- V4 met timing at 50 MHz in a 6×4 Tiny Tapeout tile. Slow-corner setup slack improved from −26.75 ns in v3 attempt 2 to +4.84 ns in v4. [V3 timing](evidence/post_nom_slow_1p08V_125C_paths.json) · [V4 signoff](../../docs/physical.md#v4-routed-signoff)
- V3 had to finish four dependent table lookups and their actions in one clock cycle. Timing failed before routing with ideal wiring and limited fanout, even with the temporal feature removed. [Root cause](#2-root-cause) · [Controls](#4-hypotheses-falsified)
- V4 spreads the work across fetch, execute and commit stages. The repaired design passed LIN 34/34, temporal 55/55, 1-Wire 18/18 and I²C 48/48. [Acceptance receipt](evidence/fec_acceptance.json)
- All nine Tiny Tapeout prechecks passed, with zero DRC, LVS or antenna violations. The smallest passing timing margin was +0.071 ns for fast-corner hold. [Signoff receipt](../../docs/evidence/motif-signoff.json)
- The repaired design cut mapped cell area by 21.91%. The final routed layout used 263,943 µm² of standard cells, including clock-tree and repair cells. [Area measurements](../../docs/physical.md#cell-area)

## 1. Executive decision

Replace MOTIF's direct four-action table-to-side-effect execution with registered
predecode, one generic operation per clock and atomic side-effect commit. Keep
the programmable vocabulary; stop trying to close the current execution path by
changing flow settings.

The failure precedes routing. Attempt 2's typical pre-layout arrival is
48.400967 ns; its final typical/slow WNS is −9.764565/−26.751381 ns. Under a
common optimistic fanout-eight tree and zero-wire model, even the continuing
v3 PC path still violates slow timing by 4.285170 ns. Frozen v2 has essentially
the same problem; temporal elision does not rescue it.

The P2 registered-predecode/serial-execution kernel retains the table and generic
opcodes, reduces raw mapped area by 25.956979%, and reaches +9.824954 ns slow
full-top WNS. It passes selected independent Microwire, 1-Wire and LIN checks and
a closed-loop nominal I²C transaction. This is substantial evidence for a bounded
architectural escape, sufficient to reject killing the programmable concept now.

P2 also fails a generic atomic-termination counterexample. The recommended
replacement therefore includes explicit event snapshots, bounded chain tracking,
deferred FIFO/pad commit and a continuously clocked temporal observer; it is not
the measured P2 cut shipped unchanged. Its allocated additional state is 160
bits, with no new configuration bits.

At the end of the original study, frozen v3 still lacked physical qualification.
The study recommended a redesign based on a measured kernel and an implementation
contract. The integrated F/E/C design and routed signoff followed that decision.

## 2. Root cause

Four dependent indirect table reads, operand/predicate decisions and action/fault
reconvergence occur between the same pair of register edges. Global validity,
lifecycle and watchdog control are distributed through this execution before
distant FIFO capture. The final paths have 63/62 non-buffer gates, and
89.0%/94.5% cell-arc delay at typical/slow PVT. Fanout, mapping and congestion
amplify the structure; they are not sufficient explanations for its origin.
See [critical paths](critical_path_analysis.md), [depth](logic_depth_analysis.md)
and [bottlenecks](architecture_bottlenecks.md).

## 3. Evidence

- Authenticated raw attempt-2 archive; 120 selected pre/post setup paths and
  twenty ranked high-fanout nets at each stage, with source/measurement hashes.
- Exact reproduced frozen mapped areas: v2 194,376.3318 and v3 210,241.9746 µm².
  The official +8.1623327% temporal cost result remains valid.
- Slow common-buffer WNS: v2 −5.527946, v3 −5.721711, temporal elision
  −6.857043, state clamp −6.528680 ns. No temporal-removal rescue.
- P2 raw area 155,669.5098 µm²; 9,086 cells / 1,468 FFs; buffered ideal-wire
  area 178,051.9482 µm²; slow register-launched worst slack +10.680643 ns.
  Graph maximum depth falls 81 → 41; mapped mux maximum 21 → 8.
- Closed-loop P2 I²C: 4,154 cycles, four ACKs, RX 55 AA, TX A5 5A, repeated
  START, controller NACK and final release. Selected Microwire A55A, three
  1-Wire wire cases and nominal LIN pass. SPI/UART/timed-stream fixed actor
  traces remain equal. This is a bounded plausibility check, not full regression.
- Atomic negative: two generic entries leave RX occupancy 1 in P2 versus 0
  in frozen v3. P4's complete transition relation is proved equivalent, but
  P3/P4 have no timing/area result after 180-second mapping limits.

Receipts: [tournament](evidence/tournament.json), [semantic checks](evidence/p2_semantic_sanity.json),
[live I²C](evidence/p2_i2c_live.json), [P4 proof](evidence/p4_equivalence.json),
[input identity](evidence/input_identity.json).

## 4. Hypotheses falsified

H6 as the dominant cause is rejected: v2 and both temporal-removal controls fail.
H5 as a routing-only origin is rejected by raw ideal-wire pre-PNR failure.
H4 as a fanout-only explanation is rejected by fixed-load PC-path failure.
H1 cannot justify KEEP: known flow revisions did not qualify the design, and
ideal bounded fanout still fails. This does **not** prove that every possible
synthesis recipe/constraint formulation is incapable of improving it.
H2/H3 are strongly supported by P2's timing and localized transaction-area
reduction. H7, that generic programmability necessarily costs too much, is not
supported: P2 keeps the vocabulary/table and is smaller. [Full dispositions](hypotheses.md).

## 5. Frozen v3 architecture assessment

The fixed programmable responsibilities have demonstrated bounded logical
generalization. The implementation's single-cycle chaining/control arrangement
is structurally poor for the chosen physical target. The evidence distinguishes
that arrangement from the temporal abstraction and from table storage itself.
Neither universal protocol coverage nor universal physical impossibility is
claimed. Existing formal/oracle results remain research assets, not an ASIC pass.

## 6. Rescue experiment results

See the complete [comparison table](tournament.md). Raw mapped area is compared
on one recipe; typical/slow timing is compared both raw and with identical fixed
buffers. No favorable variant is substituted into the official frozen results.
P1 changes little; P2 removes the dependent execution repetitions; P3/P4 are
incomplete measurements. No combinations were run.

| Variant | Area µm² | Δ area vs v3 | Worst delay ns | WNS ns | Logic depth | Max fanout | Critical path type | Extra state | Latency change |
|---|---:|---:|---:|---:|---:|---:|---|---:|---|
| v2 | 194376.3318 | -7.5464% | 21.101425 | -5.527946 | 60 | 8 | ena → core.rx_fifo.memory[1][0] | -18 | historical |
| v3 | 210241.9746 | +0.0000% | 21.295191 | -5.721711 | 65 | 8 | ena → core.rx_fifo.memory[1][0] | +0 | 0 |
| elided | 200468.4444 | -4.6487% | 22.430523 | -6.857043 | 63 | 8 | ena → core.rx_fifo.memory[1][0] | -18 | temporal absent |
| state_clamp | 203209.8516 | -3.3448% | 22.102160 | -6.528680 | 60 | 8 | ena → core.rx_fifo.memory[1][0] | -18 | temporal absent |
| p1 | 217871.1486 | +3.6288% | 20.699827 | -5.126348 | 65 | 8 | ena → core.rx_fifo.memory[1][0] | +64 | cache alignment pending |
| p2 | 155669.5098 | -25.9570% | 5.748525 | +9.824954 | 27 | 8 | ena → core.tx_fifo.memory[1][0] | +66 | chains spread across cycles |
| p3 | unavailable | unavailable | unavailable | unavailable | unavailable | unavailable | mapping timeout | 9 | FIFO +1 cycle |
| p4 | unavailable | unavailable | unavailable | unavailable | unavailable | unavailable | mapping timeout | 0 | 0; exact relation proved |

Area comes from matched synthesis before buffers were added. Each timing result
uses the setup path with the least slack at the slow corner, after applying the
same fanout-eight buffering rule. The reported data delay excludes the 4 ns
external input budget. A path that starts at a register can take longer and still
have more slack. The checks include input, configuration and reset paths. The
logic-depth and mux maxima cover the whole design. P3 and P4 timed out during
synthesis, before timing could be measured.

## 7. Physical plausibility

P2 has meaningful slow-corner margin without wire RC, and much less execution
logic and buffering demand. Its buffered area is already 15.310942% below frozen
raw v3. The remaining specified registers have an estimated 4,604.9472 µm²
cell cost, leaving substantial room for shallow commit/control logic under the
10% preferred cap of 231,266.1721 µm² (15% hard cap 241,778.2708).
This is an inference; clock tree, real wire/slew, placement and congestion are
unmeasured for the replacement. Arbitrary buffer grouping is optimistic.

No defective probe was routed. Attempt 3 shows why a timing-driven netlist can
become congested even at low nominal utilization. The next separate redesign
must keep these numerical caps and terminate physical work by global route if
placement/CTS timing or overflow is unhealthy. [Physical analysis](congestion_analysis.md).

## 8. Competition value

If starting today, **we would not choose the current four-action architecture**.
We would choose a small registered programmable serial engine, retaining useful
compound field, handoff, response and temporal operations only behind bounded
execution/commit stages. This offers a clear demonstration and verification
story while preserving post-fabrication configuration for UART, SPI, I²C and
bounded stretch responsibilities. Separate protocol-specific RTL is rejected.

The [official competition announcement](https://blog.janestreet.com/protocol-emulator-asic-competition/)
requires a programmable open-source emulator, starts with UART/SPI/I²C, and uses
the current 6×4 CMOS5L allocation. It does not mandate MOTIF's 50 MHz target.
We retain 20 ns as the fixed study gate. Novelty matters only alongside physical
implementation and demonstrable verification. Commit count, past effort and
attachment to the project play no role in this choice.

[RP2040's primary datasheet, section 3.2.2](https://datasheets.raspberrypi.com/rp2040/rp2040-datasheet.pdf)
describes deterministic sequential PIO instruction execution and explicit stalls.
It supports the structural idea of bounded per-instruction work; it supplies no
CMOS5L timing or area guarantee for MOTIF. No competing project's README is used
as physical evidence.

## 9. Recommended action

Adopt the **F/E/C microarchitecture with a resident temporal observer** specified
in [candidate_redesigns.md](candidate_redesigns.md). Keep 16×64 external table
semantics and the eight protocol-neutral operations. Add the 66-bit µop register,
event snapshots, four-entry visited/action accounting and deferred atomic
FIFO/pad/timer commit. Keep the guardian independent. Version the changed
latency/arrival contract; do not claim binary cycle compatibility.

Permit one separately scoped implementation of this exact replacement, with
<=160 added allocated state bits, zero configuration growth, <=10% preferred /
<=15% hard mapped-area growth, clean or demonstrably small slow-corner synthesis
violation, and all original temporal/1-Wire/LIN/I²C/Microwire/SPI/UART acceptance
cases. A naked P2 cut cannot satisfy that gate. If the integrated design breaches
those caps or still routes pathologically, stop MOTIF as a competition entry;
do not reopen a flow-knob campaign.

## 10. Initial integrated F/E/C gate review

**Initial result. Semantic acceptance failed.** This review covers
the first integrated snapshot over `77fe9d8`, with file hashes and measurements
in the [F/E/C gate receipt](evidence/fec_gate_review.json).

### Mapped area

**Pass.** Full-top typical CMOS5L mapping gives **163,280.5020 µm²** and 9,444
cells, versus 210,241.9746 µm² and 13,332 cells for the reproduced frozen v3.
The 22.34% reduction meets both the +10% preferred and +15% hard area limits.

### Slow-corner timing

**Pass with the study's fixed buffering.** The matched OpenSTA setup reproduced
v3's archived WNS at 20 ns, slow 1.08 V / 125 °C, with ideal clock and zero
wire RC. F/E/C uses 1,632 fanout-tree buffers, and its buffered TNS is 0 ns.
[Archived v3 timing](evidence/v3_timing.json)

| Constrained setup measurement | Frozen v3 WNS (ns) | F/E/C WNS (ns) | F/E/C worst path |
|---|---:|---:|---|
| Raw mapping | −62.173683 | −9.076828 | `address[2]` → `core.program_i[104]` |
| Fixed fanout-eight buffering | −5.721711 | +7.374848 | `uio_in[7]` → `uio_out[3]` |
| Buffered, register-launched | −4.835862 | +8.797575 | `watchdog[1]` → `uio_out[3]` |

### State and configuration

**Pass.** The RTL adds 157 declared clocked bits and removes two v3 registers
(`temporal_done_o` and `pending_timer_start`), for **+155 bits** against the
160-bit cap. Mapping grows from 1,403 to 1,541 flip-flops (**+138**).
Host configuration remains **1,096 bits**, including the 16×64 table.
Address `0x15` returns interface version 4.
[Sequencer state](../../src/motif_transaction.sv#L39)
[Host map](../../src/tt_um_wellitsabhinav_motif.sv#L97)

### Semantic acceptance

| Check | Result on the integrated RTL |
|---|---|
| LIN wire oracle | **17/34 passed** with the committed configuration. The nominal case lost its `0x55` token. |
| Temporal markers | **17/55** matched the original cycle intervals. Marker presence agreed in 54/55. The threshold-four marker moved from `[14,20)` to `[17,20)`, and the watchdog case lost its marker. |
| 1-Wire | **18/18 passed** the original wire oracle with live target-drive feedback. |
| I²C | **4/4** closed-loop probes passed, including repeated START, ACK/NACK and starvation stretch. Only 1/48 fixed v3 resolved-pin replays was cycle-identical on public signals. Full closed-loop acceptance remains open. |
| Microwire, SPI, UART, timed stream | Microwire returned **`0xA55A`** at the controller sample points with correct ownership. All three fixed-actor model/RTL traces passed. |
| Atomic commit and latency | Same-packet termination cancelled the pending RX push (peak occupancy 0). An earlier committed packet survived termination (final occupancy 1). A four-action chain published its RX push and pad request together five clocks after capture. |

In nominal LIN, PC 0 captures the completed 27,500-observation break at cycle
47,502. At 47,503, a sample from the running timer raises `pressure` during
execution of the ALWAYS temporal WAIT. The composition fault releases the
frame before the sync byte. On identical inputs, v3 queues `0x55` at cycle
79,256. F/E/C's RX FIFO is empty at the cycle-85,501 host read.
[LIN oracle](../../tools/lin_oracle.py)

The unchanged Python suite finished with 421 passes and one frozen-v3 source
identity failure. The unchanged RTL regression stops at the FIFO bench, which
supplies 11 ports to the 13-port module. The live wire checks and source-matched
counterexample above determine the implementation's acceptance result.
[Frozen receipt check](../../tests/tooling/test_unseen_receipt.py)
[FIFO bench](../../tools/rtl_check.py#L206)

## 11. Repaired F/E/C gate

**Version 4 semantic acceptance passes.** Only arrivals eligible for the
resident instruction count as pressure. An RX field carries its full-at-capture
state into an immediate unchained decision, so a host pop during serialization
cannot turn that byte into an ACK. One queued arrival commits correctly, and
overflow releases the frame while preserving the earlier FIFO entry.
[Sequencer](../../src/motif_transaction.sv)
[Passing source and measurement receipt](evidence/fec_acceptance.json)

| Semantic check | Repaired result |
|---|---|
| LIN | **34/34**, using the committed configuration and independent oracle. The nominal `0x55` token arrived at cycle 79,269 within the original acceptance window. The one-cycle high interruption produced no token. |
| Temporal | **55/55** original stimuli with exact version-4 marker timing. A single WAIT/RESPOND adds three dispatch clocks. Deferred second qualifications add four clocks plus their intervening ALWAYS operations. Release boundaries retain their original timing. |
| 1-Wire | **18/18** with live DQ feedback and the original wire oracle. |
| I²C | **48/48** live wired-AND scenarios, including stretch, recovery and the simultaneous full-FIFO host pop. The three historical 3-, 4- and 5-cycle rate probes ran at the documented eight-cycle minimum. |
| Microwire and fixed actors | Continuous Microwire returned `0xA55A` with correct ownership. The SPI, UART, timed-stream, FIFO, guardian and host RTL checks passed. |
| Sequencer | **9/9**, covering atomic cancellation, release and reacquisition, action limits, five-clock commit, queue replay and overflow. |

The matched mapping uses **164,183.9220 µm²** and 9,497 cells, 21.91% below
frozen v3. Declared state grew by **156 bits**, mapped flip-flops grew by 139,
and configuration stayed at **1,096 bits**. Slow setup at 20 ns has
**+7.462268 ns WNS** and 0 ns TNS with the study's fixed fanout-eight buffering,
ideal clock and zero wire RC. The raw mapping has **−40.544109 ns WNS** on
`rst_n` to `core.exchange.uop[58]`.

Run `python -m research.kill_or_redesign.fec_acceptance` for the version-4
checks. Pytest recorded **422 passes**, lint passed, and all five pin-level
cocotb cases passed with the interface-version assertions set to 4.
[Acceptance runner](fec_acceptance.py)
