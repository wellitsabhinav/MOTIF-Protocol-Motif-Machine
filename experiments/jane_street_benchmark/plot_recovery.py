"""Extract and plot the two SPI recovery selections in a routed VCD."""

import argparse
from hashlib import file_digest
import json
from pathlib import Path
from shutil import copyfileobj
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from .plot import BLUE, EVIDENCE, GRID, INK, TEAL, plt, save
from .vcd import measure


PINS = {
    "CSₙ": (("tb", "dut", "uio_in"), 0),
    "SCLK": (("tb", "dut", "uio_in"), 1),
    "MOSI": (("tb", "dut", "uio_in"), 2),
    "MISO data": (("tb", "dut", "uio_out"), 3),
    "MISO enable": (("tb", "dut", "uio_oe"), 3),
}


def level_at(edges, time):
    value = 1 - edges[0][1]
    for edge_time, edge_value in edges:
        if edge_time > time:
            break
        value = edge_value
    return value


def extract(archive_path):
    profile = "integrated/routed/spi"
    with TemporaryDirectory() as temp, ZipFile(archive_path) as archive:
        simulation = json.loads(archive.read(f"{profile}/result.json"))
        assert simulation["passed"] and simulation["profile"] == "spi"
        trace = Path(temp) / "spi.vcd"
        with archive.open(f"{profile}/trace.vcd") as stream, trace.open("wb") as output:
            copyfileobj(stream, output)
        with trace.open("rb") as stream:
            assert file_digest(stream, "sha256").hexdigest() == simulation["trace_sha256"]
        _, _, pins = measure(trace, *simulation["rogue_window_ps"], watched=PINS.values(), separate_bits=True)

    cs = pins[PINS["CSₙ"]]
    starts = [time for time, value in cs if value == 0]
    ends = [time for time, value in cs if value == 1]
    assert len(starts) == len(ends) == 2
    frames = list(zip(starts, ends, strict=True))
    stop = max(end - start for start, end in frames) + 240_000
    left = -120_000
    selections = []
    wire_periods = set()
    for (start, end), cycles, status in zip(frames, (3, 8), ("Empty", "Received 0xC5"), strict=True):
        assert start < end
        rising = [time for time, value in pins[PINS["SCLK"]] if value == 1 and start < time < end]
        assert len(rising) == cycles
        wire_periods.update(later - earlier for earlier, later in zip(rising, rising[1:]))
        enable = pins[PINS["MISO enable"]]
        assert level_at(enable, end - 1) == 1 and level_at(enable, end) == 0
        waveforms = {}
        for label, key in PINS.items():
            edges = pins[key]
            values = [[left, level_at(edges, start + left)]]
            values.extend([time - start, value] for time, value in edges if start + left < time < start + stop)
            values.append([stop, values[-1][1]])
            waveforms[label] = values
        selections.append({"clock_count": cycles, "release_ps": end - start,
                           "fifo_outcome": status, "signals": waveforms})
    assert len(wire_periods) == 1
    return {"source_trace_sha256": simulation["trace_sha256"], "time_unit": "ps",
            "clock_period_ps": simulation["clock_period_ps"], "wire_period_ps": wire_periods.pop(),
            "selections": selections}


def plot(receipt, output):
    fig, axes = plt.subplots(1, 2, figsize=(12.1, 4.8), facecolor="#f5f9fc")
    fig.subplots_adjust(left=0.130, right=0.966, bottom=0.235, top=0.709, wspace=0.18)
    core_mhz = 1e6 / receipt["clock_period_ps"]
    wire_mhz = 1e6 / receipt["wire_period_ps"]
    fig.text(0.065, 0.916, "SPI mode-0 recovery in the routed netlist", fontsize=22, color=INK, fontweight="bold")
    fig.text(0.065, 0.842, f"{wire_mhz:g} MHz wire clock  ·  {core_mhz:g} MHz core clock  ·  zero-delay gate simulation",
             fontsize=11, color="#42576a")
    for index, (axis, selection) in enumerate(zip(axes, receipt["selections"], strict=True)):
        axis.set_facecolor("#f5f9fc")
        release = selection["release_ps"] / 1e6
        axis.axvspan(0, release, color="#dcece8", zorder=0)
        axis.axvline(release, linestyle="--", linewidth=1, color=TEAL)
        for row, label in enumerate(reversed(PINS)):
            times, levels = zip(*selection["signals"][label], strict=True)
            axis.step([time / 1e6 for time in times], [row + 0.55 * level for level in levels],
                      where="post", color=BLUE if label == "MISO enable" else INK, linewidth=1.6)
        title = "A   Interrupted transfer" if index == 0 else "B   Fresh transfer"
        axis.set_title(f"{title} · {selection['clock_count']} clocks", loc="left", fontweight="bold", color=INK)
        axis.set_xlabel("Time from CS assertion (µs)", color=INK)
        axis.set_xlim(times[0] / 1e6, times[-1] / 1e6)
        axis.set_ylim(-0.22, len(PINS) - 0.12)
        axis.set_yticks([row + 0.25 for row in range(len(PINS))], list(reversed(PINS)) if index == 0 else [])
        axis.grid(axis="x", color=GRID, linewidth=0.7)
        axis.tick_params(length=0, color=INK, labelcolor=INK)
        for spine in axis.spines.values():
            spine.set_visible(False)
        axis.text(0, -0.28, f"RX FIFO · {selection['fifo_outcome']}", transform=axis.transAxes,
                  color=INK, fontsize=10, fontweight="bold")
    fig.text(0.065, 0.036, "Shading marks CS low. The dashed line marks deselection. MISO enable goes low and releases the output.",
             color="#42576a", fontsize=9)
    save(fig, output)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--waveforms", type=Path, help="Read and hash-check a routed waveform ZIP")
    parser.add_argument("--receipt", type=Path, default=EVIDENCE / "spi-recovery.json")
    parser.add_argument("--output", type=Path, default=EVIDENCE / "spi-recovery.png")
    args = parser.parse_args()
    if args.waveforms:
        data = extract(args.waveforms)
        args.receipt.parent.mkdir(parents=True, exist_ok=True)
        args.receipt.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n",
                                encoding="utf-8", newline="\n")
    else:
        data = json.loads(args.receipt.read_text(encoding="utf-8"))
    plot(data, args.output)


if __name__ == "__main__":
    main()
