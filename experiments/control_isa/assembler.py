"""Assemble a 32-word control ISA image from labeled instructions."""

import argparse
import re
from pathlib import Path


OPCODES = {
    name: opcode for opcode, name in enumerate(
        ("halt", "set", "release", "in", "out", "wait", "nop", "count", "loop", "jmp", "pull", "push")
    )
}
SLOTS = 32
LABEL = re.compile(r"[A-Za-z_][A-Za-z_0-9]*")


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
        case ["halt" | "pull" | "push"]:
            pass
        case ["set" | "wait", pin_token, level, *cycles] if len(cycles) <= 1:
            pin = unsigned(pin_token, 3)
            mode = unsigned(level, 1)
            minimum = int(mnemonic == "wait")
            operand = unsigned(cycles[0], 16, minimum) if cycles else minimum
        case ["in" | "out", pin_token, "msb" | "lsb" as order, *pause] if len(pause) <= 1:
            pin = unsigned(pin_token, 3)
            mode = int(order == "lsb")
            operand = unsigned(pause[0], 16) if pause else 0
        case ["release", pin_token, *pause] if len(pause) <= 1:
            pin = unsigned(pin_token, 3)
            operand = unsigned(pause[0], 16) if pause else 0
        case ["nop", *pause] if len(pause) <= 1:
            operand = unsigned(pause[0], 16) if pause else 0
        case ["count", count]:
            operand = unsigned(count, 8, 1)
        case ["jmp" | "loop", target]:
            operand = address(target, labels)
        case ["jmp", target, pin_token, level]:
            pin = unsigned(pin_token, 3)
            mode = unsigned(level, 1)
            operand = 32 | address(target, labels)
        case _:
            raise ValueError(f"unknown instruction or operands: {' '.join(tokens)}")
    return (OPCODES[mnemonic] << 20) | (mode << 19) | (pin << 16) | operand


def assemble(source):
    labels = {}
    instructions = []
    for number, raw in enumerate(source.splitlines(), 1):
        line = raw.split("#", 1)[0].strip()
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
    for number, tokens in instructions:
        try:
            words.append(encode(tokens, labels))
        except ValueError as error:
            raise ValueError(f"line {number}: {error}") from error
    return tuple(words) + (0,) * (SLOTS - len(words))


def hex_image(words):
    return "".join(f"{word:06x}\n" for word in words)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    args = parser.parse_args()
    try:
        print(hex_image(assemble(args.source.read_text(encoding="utf-8"))), end="")
    except (OSError, ValueError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
