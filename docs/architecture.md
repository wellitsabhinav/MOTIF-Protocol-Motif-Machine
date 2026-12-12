# MOTIF architecture and instruction set

MOTIF has a programmable serial sequencer and a target engine. A dedicated SPI
host port loads programs and exchanges bytes with the selected engine. Each
engine has independent four-byte TX and RX FIFOs. The mode register selects
which engine runs and owns the protocol pads. Disable execution before switching
modes. This releases the pads and restarts execution at the next enable.
Programs and queued bytes survive disable and mode changes while powered.

```mermaid
flowchart LR
    host[Host SPI] --> select[Mode and register interface]
    select --> seq[Sequencer and byte FIFOs]
    select --> target[Target engine and byte FIFOs]
    pins[Synchronized protocol inputs] --> seq
    pins --> target
    seq --> guard[Pad guardians and mode selection]
    target --> guard
    guard --> outputs[Protocol outputs]
```

## Pins and electrical behavior

| Logical sequencer pin | Reads come from | Output goes to |
| --- | --- | --- |
| 0–7 | `uio[0]`–`uio[7]` | The same bidirectional pad |
| 8–12 | `ui[3]`–`ui[7]` | `uo[1]`–`uo[5]` |
| 13–14 | | `uo[6]`–`uo[7]` |

Each row of dedicated input/output pairs uses separate physical pins. Reading
pin 8, for example, samples `ui[3]` even while `uo[1]` drives. Input samples
pass through two synchronizer stages. Only `uio` supports open-drain operation.
The guardian converts an open-drain high to a released pad. Dedicated outputs
idle low on release, halt or disable. The host port uses the remaining four
data pins. Pin 15 is reserved. See the [Tiny Tapeout pinout](../info.yaml).

## Sequencer

The 32-word program store feeds a registered instruction. The datapath has
separate eight-bit RX and TX shifters, an eight-bit loop counter, one return
address, and a shared 16-bit timer. A straight-line instruction retires in one
core clock when ready. A taken branch, call or return uses an additional clock
to fetch its target. The PC wraps from 31 to 0. Reset invalidates every word,
and invalidated words read as `halt`. Enabling a program starts at word 0.

`set`, `release`, `in`, `out` and `nop` can add 0–65,535 clocks after retirement.
`wait` counts consecutive matching synchronized observations and retires on
the Nth match. A mismatch restarts the count. `pull` stalls on an empty TX FIFO,
and `push` stalls on a full RX FIFO. Committed outputs hold their levels during
delays and stalls. The optional watchdog counts consecutive stalled cycles on
an unmatched `wait` or a blocked FIFO operation. A timeout halts and releases
pads. Programmed pauses and matching observations do not age the watchdog.

The assembler accepts labels, decimal and `0x` hexadecimal operands, and `#`
comments. `[]` below marks an optional operand. The assembler derives output
permissions from `set` and `out`. `.open_drain pin[, pin ...]` selects
bidirectional pins that require external pull-ups. `.watchdog cycles` sets the
stall limit, with zero disabling it.

One instruction operates on one pin. Firmware must schedule each output change
and leave enough time to observe input pulses through the synchronizer. The
32-word store and byte shifters bound the amount of protocol state on-chip.

| Opcode | Assembly | Action |
| --- | --- | --- |
| `0` | `halt` | Stop and release outputs until the next enable |
| `1` | `set pin, level [, pause]` | Drive 0 or 1 on the selected pin |
| `2` | `release pin [, pause]` | Stop driving or return a dedicated output to low |
| `3` | `in pin, msb/lsb [, pause]` | Sample a pin and shift the bit into RX |
| `4` | `out pin, msb/lsb [, pause]` | Shift the next TX bit to the selected pin |
| `5` | `wait pin, level [, cycles]` | Wait for 1–65,535 consecutive matches. The default is 1 |
| `6` | `nop [pause]` | Delay the next instruction |
| `7` | `count n` | Load the loop counter with a value from 1 through 255 |
| `8` | `loop target` | Decrement a nonzero count and branch if its previous value exceeded 1 |
| `9` | `jmp target [, pin, level]` | Branch, optionally conditioned on a synchronized pin level |
| `A` | `pull` | Pop one byte into the TX shifter |
| `B` | `push` | Push the RX shifter as one byte, then clear it |
| `C` | `call target` | Save the following PC and branch. One outstanding call is allowed |
| `D` | `ret` | Branch to the saved PC and clear the return address |

MSB-first `in` shifts RX left and inserts the sample at bit 0. LSB-first
shifts right and inserts it at bit 7. `out` removes the selected end of TX and
shifts in zero. `set` and `out` require permission for the selected pin. Invalid
instructions, illegal pin accesses, and call/return errors halt and release pads.

Each 25-bit instruction uses `[23:20]` for the opcode, `[19]` for mode,
`{[24], [18:16]}` for the pin, and `[15:0]` for the immediate. The mode is the
level for `set`, `wait` and conditioned `jmp`, or 1 for LSB-first `in` and `out`.
The immediate holds the pause, the wait threshold, the count in `[7:0]`, or
the target in `[4:0]`. `jmp` immediate bit 5 enables the condition. All other
fields and reserved bits must be zero. SPI uploads four bytes per instruction
in little-endian order. Bits `[31:25]` must be zero.

## Target engine

The target engine binds four roles on the bidirectional pads. They are frame,
clock, RX and TX. Shared actors can sample on an external clock edge or a timer,
shift data, validate boundaries and move bytes. The table holds sixteen 64-bit
entries. Each entry selects an operation, trigger, successor, alternate and
operands. A chain can execute up to four entries. The executor fetches and
predecodes the next entry, works on a sampled event, and commits pad and FIFO
effects once the chain completes. The pad guardian independently applies
ownership, raw deselection and open-drain rules.

| Opcode | Target table operation |
| --- | --- |
| 0 | Receive a 1- to 16-bit field |
| 1 | Decide what to do with a received field |
| 2 | Drive or release a boundary response |
| 3 | Hand off between receive and transmit |
| 4 | Wait for a condition, stable level or delay |
| 5 | Send the next bit or byte |
| 6 | Terminate the current exchange |
| 7 | Continue or choose an alternate entry |

The table word fields are opcode `[2:0]`, trigger `[4:3]`, next `[8:5]`,
alternate `[12:9]`, argument `[20:13]`, value `[36:21]`, mask `[52:37]`, and
flags `[63:53]`. Python builders provide packed target profiles and the field
definitions. [Table builders](../motif/transaction.py) · [Target profiles](../motif/protocols/)
[Target register and table details](host-interface.md)

## Host SPI registers

Use mode 0, MSB-first. One CS assertion covers exactly three bytes. Write with
`02 address value`. Read with `01 address 00` and sample MISO on the third
byte. Use a half-period of at least eight core clocks. A FIFO read snapshots
the byte and validity before the third byte and pops only when that byte
completes. An empty snapshot returns zero and preserves any late arrival.

| Address | Purpose |
| --- | --- |
| `00` | Control. Bit 0 enables either engine. Target bits 1–6 select falling-edge framing, timer sampling, transmit, LSB-first, start validation and stop validation |
| `01`–`02` | Target pin selectors. Register 1 holds frame in `[2:0]` and clock in `[5:3]`. Register 2 holds RX in `[2:0]` and TX in `[5:3]` |
| `03`–`04` | Target sample period in clocks, low byte first |
| `05` | Target TX fill byte |
| `06` | Open-drain mask for `uio[0]`–`uio[7]` |
| `07`–`08` | Watchdog limit in clocks, low byte first |
| `10`–`11` | Write TX and read/pop RX for the selected engine |
| `12` | Status. Bits 0–7 are configuration/guard rejection, empty RX read, TX overflow, target RX overflow, target TX fill, framing error, timeout, reference collision |
| `13` | FIFO levels. RX count in `[2:0]`, TX count in `[5:3]`, active in bit 6 |
| `14` | Target diagnostics for first-bit mismatch, own-pad timing, and composition fault in bits 0–2 |
| `15` | Host interface version, `05` |
| `16` | Target table control. Bits 0–4 enable the table, qualify data framing by clock level, select active-high frame, permit clock hold, and check own-pad timing |
| `17` | Mode. `00` selects target, `01` selects sequencer |
| `18`–`19` | Sequencer output permissions. Low eight bits authorize pins 0–7, high seven bits authorize pins 8–14 |
| `1a` | Sequencer diagnostics. PC in `[4:0]`, halted in bit 5, fault in bit 6, timeout in bit 7 |
| `80`–`ff` | Selected program store. 16 × 8 bytes in target mode, 32 × 4 bytes in sequencer mode |

Configuration and program writes require control bit 0 to be clear. FIFO
access remains available during execution. Sequencer writes commit a word when
all four bytes are written in address order. Out-of-order writes set rejection
status and leave that word intact. A replacement upload sends all 32 words,
including `halt` padding. Program readback in sequencer mode is available while
disabled. A power cycle or reset clears both FIFO banks, both program stores,
and all configuration.
