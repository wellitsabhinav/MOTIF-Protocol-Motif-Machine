"""Assemble the firmware and run the control ISA's wire-level checks."""

import argparse
import os
import subprocess
from pathlib import Path

from motif.assembler import assemble, hex_image


HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bench", type=Path, help="use a prebuilt standalone testbench executable")
    args = parser.parse_args()

    build = ROOT / "build/control_isa"
    build.mkdir(parents=True, exist_ok=True)
    examples = [ROOT / "examples" / name for name in ("uart_tx.isa", "spi_mode0.isa")]
    examples.append(HERE / "examples/i2c_write.isa")
    for source in examples:
        program = assemble(source.read_text(encoding="utf-8"))
        (build / source.with_suffix(".hex").name).write_text(hex_image(program.words), encoding="ascii")

    if args.bench:
        subprocess.run([str(args.bench.resolve())], cwd=build, check=True, timeout=60)
        return

    # Use the same Icarus overrides as the baseline RTL checks.
    command = [os.environ.get("IVERILOG", "iverilog")]
    if base := os.environ.get("IVERILOG_BASE"):
        command.extend(["-B", base])
    command.extend(["-g2012", "-s", "control_isa_tb", "-o", "build/control_isa/check.vvp",
                    "src/motif_event_frontend.sv", "src/motif_pad_guardian.sv",
                    "src/motif_watchdog.sv", "src/motif_control_isa.sv", "experiments/control_isa/control_isa_tb.sv"])
    subprocess.run(command, cwd=ROOT, check=True, timeout=60)
    subprocess.run([os.environ.get("VVP", "vvp"), "check.vvp"], cwd=build, check=True, timeout=60)


if __name__ == "__main__":
    main()
