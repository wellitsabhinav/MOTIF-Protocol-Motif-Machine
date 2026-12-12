"""Assemble MOTIF sequencer firmware and generate host SPI write frames."""

import argparse
import re
import sys
from dataclasses import dataclass
from pathlib import Path

from .protocols import i2c, spi, timed_stream, uart
from .transaction import host_bytes


OPCODES = {
    name: opcode for opcode, name in enumerate(
        ("halt", "set", "release", "in", "out", "wait", "nop", "count", "loop", "jmp", "pull", "push", "call", "ret")
    )
}
SLOTS = 32
LABEL = re.compile(r"[A-Za-z_][A-Za-z_0-9]*")
TARGET_PROFILES = {"spi": spi.target, "uart": uart.receiver, "i2c": i2c.target, "timed-stream": timed_stream.receiver}


@dataclass(frozen=True)
class Program:
    words: tuple[int, ...]
    ownership: int
    open_drain: int
    watchdog: int


def unsigned(token, bits, minimum=0):
    value = int(token, 0)
    if not minimum <= value < 1 << bits:
        raise ValueError(f"{token} is outside {minimum}..{(1 << bits) - 1}")
    return value


def address(token, labels):
    if LABEL.fullmatch(token):
        if token not in labels:
            raise ValueError(f"unknown label {token!r}")
        return labels[token]
    return unsigned(token, 5)


def encode(tokens, labels):
    mnemonic = tokens[0]
    mode = pin = operand = 0
    match tokens:
        case ["halt" | "pull" | "push" | "ret"]:
            pass
        case ["set" | "wait", pin_token, level, *cycles] if len(cycles) <= 1:
            pin = unsigned(pin_token, 4)
            mode = unsigned(level, 1)
            minimum = int(mnemonic == "wait")
            operand = unsigned(cycles[0], 16, minimum) if cycles else minimum
        case ["in" | "out", pin_token, "msb" | "lsb" as order, *pause] if len(pause) <= 1:
            pin = unsigned(pin_token, 4)
            mode = int(order == "lsb")
            operand = unsigned(pause[0], 16) if pause else 0
        case ["release", pin_token, *pause] if len(pause) <= 1:
            pin = unsigned(pin_token, 4)
            operand = unsigned(pause[0], 16) if pause else 0
        case ["nop", *pause] if len(pause) <= 1:
            operand = unsigned(pause[0], 16) if pause else 0
        case ["count", count]:
            operand = unsigned(count, 8, 1)
        case ["jmp" | "loop" | "call", target]:
            operand = address(target, labels)
        case ["jmp", target, pin_token, level]:
            pin = unsigned(pin_token, 4)
            mode = unsigned(level, 1)
            operand = 32 | address(target, labels)
        case _:
            raise ValueError(f"unknown instruction or operands: {' '.join(tokens)}")
    if pin == 15:
        raise ValueError("pin 15 is reserved")
    if pin >= 13 and (mnemonic in {"in", "wait"} or (mnemonic == "jmp" and len(tokens) == 4)):
        raise ValueError(f"pin {pin} has no input")
    return ((pin >> 3) << 24) | (OPCODES[mnemonic] << 20) | (mode << 19) | ((pin & 7) << 16) | operand


def assemble(source):
    labels = {}
    instructions = []
    open_drain = 0
    watchdog = 0
    directives = set()
    for number, raw in enumerate(source.splitlines(), 1):
        line = raw.split("#", 1)[0].strip()
        if line.startswith("."):
            directive, *operands = line.replace(",", " ").split()
            try:
                if directive in directives:
                    raise ValueError(f"duplicate {directive} directive")
                if directive == ".open_drain" and operands:
                    for pin in operands:
                        open_drain |= 1 << unsigned(pin, 3)
                elif directive == ".watchdog" and len(operands) == 1:
                    watchdog = unsigned(operands[0], 16)
                else:
                    raise ValueError(f"unknown directive or operands: {line}")
            except ValueError as error:
                raise ValueError(f"line {number}: {error}") from error
            directives.add(directive)
            continue
        label, separator, rest = line.partition(":")
        if separator:
            label = label.strip()
            if not LABEL.fullmatch(label) or label in labels:
                raise ValueError(f"line {number}: invalid or duplicate label {label!r}")
            if len(instructions) == SLOTS:
                raise ValueError(f"line {number}: label outside program memory")
            labels[label] = len(instructions)
            line = rest.strip()
        if line:
            if len(instructions) == SLOTS:
                raise ValueError(f"line {number}: program exceeds {SLOTS} instructions")
            tokens = line.replace(",", " ").split()
            if not tokens:
                raise ValueError(f"line {number}: expected an instruction")
            instructions.append((number, tokens))

    words = []
    ownership = 0
    for number, tokens in instructions:
        try:
            word = encode(tokens, labels)
            words.append(word)
            if tokens[0] in {"set", "out"}:
                ownership |= 1 << unsigned(tokens[1], 4)
        except ValueError as error:
            raise ValueError(f"line {number}: {error}") from error
    if open_drain & ~ownership:
        raise ValueError(".open_drain must name pins driven by the program")
    words.extend([0] * (SLOTS - len(words)))
    return Program(tuple(words), ownership, open_drain, watchdog)


def hex_image(words):
    return "".join(f"{word:07x}\n" for word in words)


def _spi_writes(registers):
    return bytes(byte for register, value in registers for byte in (2, register, value))


def spi_image(program):
    """Return 3-byte write frames. Leave the sequencer disabled for readback or FIFO priming."""
    registers = [
        (0x00, 0), (0x17, 1), (0x18, program.ownership & 0xff), (0x19, program.ownership >> 8),
        (0x06, program.open_drain), (0x07, program.watchdog & 0xff), (0x08, program.watchdog >> 8),
    ]
    code = b"".join(word.to_bytes(4, "little") for word in program.words)
    registers.extend(enumerate(code, 0x80))
    return _spi_writes(registers)


def _flags(*bits):
    return sum(bit << index for index, bit in enumerate(bits))


def target_spi_image(config):
    """Compile an existing target profile for the same SPI uploader."""
    control = _flags(False, config.frame == "falling", config.sample == "timer", config.transmit,
                     config.lsb_first, config.validate_start, config.validate_stop)
    table_control = _flags(config.exchange, config.frame == "two_wire", config.frame_active_high,
                           config.hold_clock, config.pad_timing_check)
    registers = [
        (0, 0), (0x17, 0), (1, config.frame_pin | (config.clock_pin << 3)),
        (2, config.rx_pin | (config.tx_pin << 3)), (3, config.period & 0xff), (4, config.period >> 8),
        (5, config.fill), (6, config.open_drain), (7, config.watchdog & 0xff), (8, config.watchdog >> 8),
    ]
    if config.exchange:
        registers.extend(enumerate(host_bytes(config.program), 0x80))
    registers.extend(((0x16, table_control), (0, control)))
    return _spi_writes(registers)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    choice = parser.add_mutually_exclusive_group(required=True)
    choice.add_argument("source", type=Path, nargs="?")
    choice.add_argument("--target", choices=TARGET_PROFILES, help="build a target-engine profile")
    parser.add_argument("-o", "--output", type=Path)
    parser.add_argument("--format", choices=("spi", "hex"), default="spi",
                        help="SPI write frames (default) or one hexadecimal word per line")
    args = parser.parse_args()
    try:
        if args.target:
            if args.format != "spi":
                parser.error("Use --format spi for target profiles")
            content = target_spi_image(TARGET_PROFILES[args.target]())
        else:
            program = assemble(args.source.read_text(encoding="utf-8"))
            content = hex_image(program.words).encode("ascii") if args.format == "hex" else spi_image(program)
        if args.output:
            args.output.write_bytes(content)
        else:
            sys.stdout.buffer.write(content)
    except (OSError, ValueError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
