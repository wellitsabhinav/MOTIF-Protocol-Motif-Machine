# Motif control ISA experiment

One programmable sequencer drives a UART transmitter, a full-duplex SPI
controller, and an I²C controller address transaction. It uses a pair of byte
shifters, an eight-bit loop counter, a shared 16-bit timer, and Motif's input
synchronizer and pad guardian. Jane Street's competition brief calls for
cycle-aware pin and timing instructions and cites the RP2040 PIO as inspiration.
[Jane Street competition announcement](https://blog.janestreet.com/protocol-emulator-asic-competition/)

## Execution

The instruction register holds the operation at the current PC. A fallthrough
prefetches the sequential word as the current instruction retires. A taken
branch updates the PC, then spends one clock fetching the target. The registered
PC supplies the program address, keeping the branch predicate out of the
address selection path. Sequential instructions can retire on consecutive
clocks. Each retirement is one commit boundary for its shift, pad, or stream
effects.

`WAIT` retires on the Nth consecutive matching synchronized observation while
it is executing. A mismatch restarts the count. `SET`, `RELEASE`, `IN`, `OUT`,
and `NOP` can pause the successor for N additional clocks after retirement.
Both forms share one counter. A stalled instruction retains its PC and the last
committed pad requests. Firmware observes live synchronized levels, so a pulse
that comes and goes while the sequencer runs other instructions can be missed.

```mermaid
flowchart LR
    load[Word loader] --> code[32 × 24 program store]
    pc[Registered PC] --> code
    code --> ir[Instruction register]
    ir --> execute[Execute and retire]
    pins[Wire levels] --> sync[Motif synchronizer] --> execute
    execute --> pc
    streams[Byte streams] <--> execute
    execute --> req[Registered pad requests] --> guard[Motif pad guardian] --> pads[Pad data and enables]
```

## Instruction encoding

Each 24-bit word has an opcode in `[23:20]`, a mode bit in `[19]`, a pin index
in `[18:16]`, and an immediate in `[15:0]`. Bracketed operands are optional.
Unused fields are zero. Numeric operands accept decimal and `0x` hexadecimal.
Labels name word addresses and `#` starts a comment.

| Opcode | Assembly | Effect on retirement |
|---|---|---|
| `0` | `halt` | Release pads and stop at this PC until a new execution epoch |
| `1` | `set pin, level [, pause]` | Drive the selected pin. Mode is the logical level |
| `2` | `release pin [, pause]` | Release the selected pin |
| `3` | `in pin, msb/lsb [, pause]` | Sample into the RX shifter. Mode is 1 for LSB-first |
| `4` | `out pin, msb/lsb [, pause]` | Shift the next TX bit to the pin. Mode is 1 for LSB-first |
| `5` | `wait pin, level [, cycles]` | Wait for 1–65,535 consecutive matches. The default is 1 |
| `6` | `nop [pause]` | Retire with a delay of 0–65,535 additional clocks |
| `7` | `count n` | Load a loop count of 1–255 into immediate bits `[7:0]` |
| `8` | `loop target` | Decrement a nonzero count and branch if its old value exceeded 1 |
| `9` | `jmp target [, pin, level]` | Branch unconditionally, or if the synchronized pin equals the mode bit |
| `A` | `pull` | Wait for a TX byte and load it into the TX shifter |
| `B` | `push` | Wait for the receiver to take the RX byte, then clear the RX shifter |

Both branch opcodes use immediate bits `[4:0]` for the target. `jmp` sets bit 5
when a pin condition is present. Sequential PC advancement wraps at word 31.
Unwritten locations execute `halt`. Malformed words and drive instructions for
unowned pins halt with `fault_o` set and all outputs released.

## Hardware interface

Write full instruction words while disabled. Set ownership and open-drain masks
on a disabled clock before enabling. Reset invalidates program words, while
disable retains them for reuse or partial updates. Load the assembler's full
32-word image when replacing a program to clear leftover slots.

Connect the TX and RX byte ports to a ready/valid producer and consumer. A byte
transfers on a rising edge when both valid and ready are high. `push` holds its
data through backpressure. A logical high releases an open-drain pin. Reset,
disable, and abort suppress pad enables and byte handshakes immediately and
clear execution state at a rising edge. Hold them through that edge to restart
from PC zero. A `push` that already retired belongs to the receiver.

## Reproduce and evaluate

From the repository root, assemble a program or run the Icarus/VVP checks.
The checks assemble all example images into `build/control_isa/` before compiling.

```sh
python -m experiments.control_isa.assembler experiments/control_isa/examples/spi_mode0.isa
python -m experiments.control_isa.verify
```

For a standalone simulator executable such as a Verilator `--binary --timing`
build, use `python -m experiments.control_isa.verify --bench PATH`. The testbench
top is `control_isa_tb` and uses the three RTL sources listed in the mapping
commands below.

| Program | Words used | Wire-level verification |
|---|---:|---|
| [UART TX](examples/uart_tx.isa) | 9 | Two 8N1 frames with exactly 434 core clocks per bit |
| [SPI mode 0](examples/spi_mode0.isa) | 13 | Two full-duplex transfers with eight core clocks per half-period |
| [I²C address](examples/i2c_write.isa) | 24 | Eight data clocks, ACK and NACK, target clock stretching, and STOP on resolved open-drain lines |

The directed checks also cover interrupted waits, conditional branch timing,
malformed instructions, pin permissions, disabled-only program writes, RX
backpressure, and abort during a blocked transfer.

The program holds 768 bits across 32 words, 25% below the 1,024 instruction bits
in the 16 × 64 table. The validity bitmap adds 32 bits.
[Motif architecture](../../docs/architecture.md)

With the program implemented in flops, Yosys 0.30+48 mapped the standalone
block to **3,011 cells, 923 flip-flops, and 77,276.43 µm²** using the local typical
CMOS5L Liberty file. The mapped boundary includes the parallel word loader,
byte ports, synchronizer, and guardian. Physical timing, host SPI/FIFO integration,
and the full frozen protocol workloads remain unverified for this ISA.

To reproduce cell area, run these commands in the Yosys prompt from the repo
root with the typical library staged by the repository flow.
[Library setup](../../tools/synthesis.py)

```text
read_verilog -sv src/motif_event_frontend.sv src/motif_pad_guardian.sv experiments/control_isa/motif_control_isa.sv
synth -flatten -top motif_control_isa -noabc
dfflibmap -liberty build/pdk/sg13cmos5l_stdcell_typ_1p20V_25C.lib
abc -liberty build/pdk/sg13cmos5l_stdcell_typ_1p20V_25C.lib
clean
stat -liberty build/pdk/sg13cmos5l_stdcell_typ_1p20V_25C.lib
```

The registered Motif redesign keeps compound protocol operations and defers
their effects across a bounded chain. This ISA makes individual instructions
the commit boundary and expresses the wire phases in firmware. That yields an
explicit schedule for each example. The I²C address program consumes 24 of the
32 words to express the pin changes, clock waits, and byte movement.
[Registered Motif redesign](../../research/kill_or_redesign/decision.md)
