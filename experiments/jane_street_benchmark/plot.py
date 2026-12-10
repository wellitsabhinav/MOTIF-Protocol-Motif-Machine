"""Render the routed protocol benchmark from its verification receipt."""

import argparse
import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
from matplotlib import pyplot as plt
from matplotlib.patches import Patch


ROOT = Path(__file__).resolve().parents[2]
EVIDENCE = ROOT / "docs" / "evidence"
INK = "#182a3a"
BLUE = "#256796"
TEAL = "#20786e"
GRID = "#dce5ec"

PROFILE_LABELS = (
    ("uart", "UART 8N1 · 115.207 kbaud"),
    ("spi", "SPI mode 0 · 3.125 MHz"),
    ("i2c_100k", "I²C · 100 kHz"),
    ("i2c_400k", "I²C · 400 kHz"),
)
CORNER_LABELS = (
    ("nom_slow_1p08V_125C", "Slow\n1.08 V · 125 °C"),
    ("nom_typ_1p20V_25C", "Typical\n1.20 V · 25 °C"),
    ("nom_fast_1p32V_m40C", "Fast\n1.32 V · −40 °C"),
)


def style_axis(axis, title, unit, values):
    axis.set_title(title, loc="left", fontsize=13, fontweight="bold", pad=8)
    axis.set_xlabel(unit, fontsize=9)
    axis.set_axisbelow(True)
    axis.grid(axis="x", color=GRID, linewidth=0.7)
    axis.axvline(0, color="#768b9c", linewidth=0.9, zorder=1)
    minimum = min(values)
    lower = min(0, minimum)
    upper = max(0, max(values))
    span = upper - lower or 1
    axis.set_xlim(lower - 0.18 * span if lower < 0 else 0, upper + 0.25 * span)
    axis.invert_yaxis()
    axis.tick_params(axis="both", length=0, pad=5)
    for spine in axis.spines.values():
        spine.set_visible(False)


def value_labels(axis, bars, values, decimals, signed=False):
    sign = "+" if signed else ""
    axis.bar_label(bars, labels=[f"{value:{sign}.{decimals}f}" for value in values],
                   padding=6, color=INK, fontsize=10, fontweight="bold")


def bar_panel(axis, title, labels, values, unit, decimals, color, signed=False):
    colors = [color if value >= 0 else "#a33e35" for value in values]
    bars = axis.barh(labels, values, height=0.49, color=colors, zorder=2)
    style_axis(axis, title, unit, values)
    value_labels(axis, bars, values, decimals, signed)


def save(fig, output):
    output.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(output, dpi=175, facecolor=fig.get_facecolor())
    plt.close(fig)


def plot_routed(receipt, output):
    power = receipt["typical_power_uw"]
    timing = receipt["worst_slack_ns"]
    x0, y0, x1, y1 = receipt["die_area_um"]
    area = [receipt["routed_standard_cell_area_um2"] / 1e6, (x1 - x0) * (y1 - y0) / 1e6]
    clock_mhz = 1000 / receipt["clock_period_ns"]

    size = receipt["footprint"].replace("x", "×")
    fig, axes = make_figure(f"Routed MOTIF at {clock_mhz:g} MHz",
                            f"IHP SG13CMOS5L  ·  {size} Tiny Tapeout tiles  ·  {receipt['clock_period_ns']:g} ns core period")
    bar_panel(axes[0, 0], "A   Mean power by wire workload", [label for _, label in PROFILE_LABELS],
              [power[key] / 1000 for key, _ in PROFILE_LABELS], "mW · 1.20 V, 25 °C", 2, TEAL)
    bar_panel(axes[0, 1], "B   Worst setup slack", [label for _, label in CORNER_LABELS],
              [timing[key]["setup"] for key, _ in CORNER_LABELS], "ns · positive meets timing", 2, BLUE, signed=True)
    bar_panel(axes[1, 0], "C   Physical area", ["Routed standard cells", "Macro outline"], area, "mm²", 3, TEAL)
    bar_panel(axes[1, 1], "D   Worst hold slack", [label for _, label in CORNER_LABELS],
              [timing[key]["hold"] for key, _ in CORNER_LABELS], "ns · positive meets timing", 3, BLUE, signed=True)
    fig.text(0.063, 0.034, "A estimates power from a nominal two-transfer VCD and extracted RC. B and D use the same layout with a 4 ns I/O budget.",
             fontsize=9, color="#42576a")
    save(fig, output)


def make_figure(title, subtitle):
    fig, axes = plt.subplots(2, 2, figsize=(12.6, 7.45), facecolor="#f5f9fc")
    fig.subplots_adjust(left=0.194, right=0.964, bottom=0.127, top=0.757,
                        hspace=0.62, wspace=0.69)
    fig.text(0.063, 0.922, title, fontsize=24, fontweight="bold")
    fig.text(0.063, 0.870, subtitle, fontsize=11, color="#42576a")
    for axis in axes.flat:
        axis.set_facecolor("#f5f9fc")
    return fig, axes


def compare_panel(axis, title, labels, isa, integrated, unit, decimals, signed=False):
    width = 0.30
    for index, (values, color) in enumerate(((isa, TEAL), (integrated, BLUE))):
        rows = [row + (index - 0.5) * width for row in range(len(labels))]
        bars = axis.barh(rows, values, height=width * 0.89, color=color, zorder=2)
        value_labels(axis, bars, values, decimals, signed)
    axis.set_yticks(list(range(len(labels))), labels)
    style_axis(axis, title, unit, [*isa, *integrated])


def plot_mapped(receipt, output):
    isa, integrated = (receipt["designs"][name] for name in ("isa", "integrated"))
    fig, axes = make_figure("Matched CMOS5L mapping study", "50 MHz model  ·  Same Liberty and mapping flow  ·  Ideal interconnect")
    fig.legend(handles=[Patch(color=TEAL, label="Standalone control ISA"), Patch(color=BLUE, label="Integrated F/E/C top")],
               loc="upper left", bbox_to_anchor=(0.058, 0.852), ncols=2, frameon=False)

    power = [[design["profiles"][key]["power_uw"]["total"] / 1000 for key, _ in PROFILE_LABELS]
             for design in (isa, integrated)]
    compare_panel(axes[0, 0], "A   Mean power by wire workload", [label for _, label in PROFILE_LABELS],
                  *power, "mW · 1.20 V, 25 °C", 2)
    area = [[design["area"][key] / 1e6 for key in ("raw_cell_area_um2", "buffered_cell_area_um2")]
            for design in (isa, integrated)]
    compare_panel(axes[0, 1], "B   Mapped standard-cell area", ["Raw map", "Fixed fanout buffers"],
                  *area, "mm²", 3)
    slack = [[design["timing"][key]["worst_setup_slack_ns"] for key in ("raw_slow", "buffered_slow")]
             for design in (isa, integrated)]
    compare_panel(axes[1, 0], "C   Slow-corner setup slack", ["Raw map", "Fixed fanout buffers"],
                  *slack, "ns · 1.08 V, 125 °C", 2, signed=True)
    blocks = ("isa_guard", "motif_pad_guardian", "motif_watchdog")
    bar_panel(axes[1, 1], "D   Isolated recovery logic", ["ISA pad guardian", "Full pad guardian", "Watchdog"],
              [receipt["guardian"][key]["cell_area_um2"] for key in blocks], "µm² of mapped cells", 0, "#566f83")
    fig.text(0.063, 0.034, "A uses nominal VCD activity for the buffered maps. D costs individual blocks with their own ports exposed.",
             fontsize=9, color="#42576a")
    save(fig, output)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--receipt", type=Path, default=EVIDENCE / "motif-signoff.json")
    parser.add_argument("--output", type=Path, default=EVIDENCE / "motif-benchmark.png")
    parser.add_argument("--matched-receipt", type=Path)
    parser.add_argument("--matched-output", type=Path, default=EVIDENCE / "matched-mapping.png")
    args = parser.parse_args()
    with plt.rc_context({"font.family": "DejaVu Sans", "font.size": 10,
                         "text.color": INK, "axes.labelcolor": INK,
                         "xtick.color": INK, "ytick.color": INK}):
        plot_routed(json.loads(args.receipt.read_text(encoding="utf-8")), args.output)
        if args.matched_receipt:
            plot_mapped(json.loads(args.matched_receipt.read_text(encoding="utf-8")), args.matched_output)


if __name__ == "__main__":
    main()
