"""Measure known binary activity inside an explicit 1 ps VCD window."""

from collections import Counter, defaultdict
from dataclasses import dataclass, field


@dataclass
class Signal:
    width: int
    last: int
    value: str = field(init=False)
    transitions: list[int] = field(init=False)
    high_ps: list[int] = field(init=False)
    unknown_ps: list[int] = field(init=False)

    def __post_init__(self):
        self.value = "x" * self.width
        self.transitions = [0] * self.width
        self.high_ps = [0] * self.width
        self.unknown_ps = [0] * self.width

    def advance(self, time, value):
        elapsed = time - self.last
        for bit, (old, new) in enumerate(zip(reversed(self.value), reversed(value), strict=True)):
            if old == "1":
                self.high_ps[bit] += elapsed
            elif old != "0":
                self.unknown_ps[bit] += elapsed
            if old != new and old in "01" and new in "01":
                self.transitions[bit] += 1
        self.last = time
        self.value = value


def measure(path, begin, end, watched=(), *, separate_bits=False):
    """Return aliases, activity and selected edges, optionally keyed by pin and bit."""
    aliases, signals = {}, {}
    watches = defaultdict(list)
    edges = {}
    with path.open(encoding="ascii") as stream:
        scopes = []
        timescale = []
        for line in stream:
            tokens = line.split()
            if not tokens:
                continue
            if tokens[0] == "$timescale":
                timescale = tokens[1:]
                while "$end" not in timescale:
                    timescale.extend(next(stream).split())
            elif tokens[0] == "$scope":
                scopes.append(tokens[2])
            elif tokens[0] == "$upscope":
                scopes.pop()
            elif tokens[0] == "$var" and tokens[1] in {"wire", "reg", "tri", "logic"}:
                width, ident, name = tokens[2:5]
                key = (*scopes, name.lstrip("\\"))
                aliases[key] = (ident, int(width))
                if ident not in signals:
                    signals[ident] = Signal(int(width), begin)
            elif tokens[0] == "$enddefinitions":
                break
        if "".join(timescale[:-1]) != "1ps" or not begin < end:
            raise ValueError(f"Expected an ordered 1 ps activity window in {path}")
        for name, bit in watched:
            ident = aliases[name][0]
            key = (name, bit) if separate_bits else name
            edges[key] = []
            watches[ident].append((key, bit))

        time = 0
        for line in stream:
            line = line.strip()
            if not line or line[0] == "$":
                continue
            if line[0] == "#":
                time = int(line[1:])
                if time >= end:
                    break
                continue
            if line[0] in "bB":
                value, ident = line[1:].split()
            elif line[0] in "01xXzZ":
                value, ident = line[0], line[1:]
            else:
                continue
            signal = signals.get(ident)
            if signal is None:
                continue
            value = value.lower()
            value = value.rjust(signal.width, value[0] if value[0] in "xz" else "0")
            if signal.value == value:
                continue
            if time < begin:
                signal.value = value
                continue
            for key, bit in watches.get(ident, ()):
                old, new = signal.value[-1 - bit], value[-1 - bit]
                if old in "01" and new in "01" and old != new:
                    edges[key].append((time, int(new)))
            signal.advance(time, value)
    for signal in signals.values():
        signal.advance(end, signal.value)
    return aliases, signals, edges


def rising_intervals(edges):
    rising = [time for time, value in edges if value]
    return dict(sorted(Counter(second - first for first, second in zip(rising, rising[1:])).items()))


def pulse_widths(edges, level):
    return dict(sorted(Counter(end - begin for (begin, value), (end, _) in zip(edges, edges[1:])
                               if value == level).items()))
