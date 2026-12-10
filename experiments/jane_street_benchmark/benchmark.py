"""Build and measure the Jane Street starter profiles with 50 MHz digital stimuli."""

import argparse
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
from zipfile import ZIP_DEFLATED, ZipFile

from experiments.control_isa.assembler import OPCODES, assemble, hex_image
from motif.protocols import i2c
from research.kill_or_redesign.tournament import buffer_netlist
from tools.synthesis import executable_identity, file_hash, yosys_path

from .vcd import measure, pulse_widths, rising_intervals


HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
OUT = ROOT / "build/jane_street_benchmark"
ISA = ROOT / "experiments/control_isa"
TYP = ROOT / "build/pdk/sg13cmos5l_stdcell_typ_1p20V_25C.lib"
SLOW = TYP.with_name(TYP.name.replace("typ_1p20V_25C", "slow_1p08V_125C"))
BLOG = "https://blog.janestreet.com/protocol-emulator-asic-competition/"
PERIOD_PS = 20_000
PROFILES = ("uart", "spi", "i2c_100k", "i2c_400k")
TOP = {"isa": "motif_control_isa", "integrated": "tt_um_wellitsabhinav_motif"}
SOURCES = {
    "isa": [ROOT / f"src/motif_{name}.sv" for name in ("event_frontend", "pad_guardian")]
    + [ISA / "motif_control_isa.sv"],
    "integrated": sorted((ROOT / "src").glob("*.sv")),
}
BENCH = {
    "isa": ("control_isa_tb", ISA / "control_isa_tb.sv"),
    "integrated": ("tb", ROOT / "test/host_tb.sv"),
}


def save(path, value):
    path.write_text(json.dumps(value, indent=2) + "\n", encoding="utf-8", newline="\n")


def source_hashes(paths):
    return {path.relative_to(ROOT).as_posix(): file_hash(path) for path in paths}


def run(command, cwd, log, timeout=180):
    with log.open("wb") as stream:
        subprocess.run(command, cwd=cwd, stdout=stream, stderr=subprocess.STDOUT, check=True, timeout=timeout)
    return log.read_text(encoding="utf-8", errors="replace")


def yosys(directory, name, commands):
    script = directory / f"{name}.ys"
    script.write_text("\n".join(commands) + "\n", encoding="utf-8", newline="\n")
    return run([os.environ.get("YOSYS", "yosys"), "-Q", "-T", "-s", script],
               ROOT, directory / f"{name}.log")


def retimed_i2c(low, high):
    # Pad the first bit to match the taken-LOOP path on the remaining seven.
    return f"""frame: pull
      count 8
      wait 0, 1
      wait 1, 1
      set 0, 0, {high - 1}
      set 1, 0
      nop 1
bits: out 0, msb, {low - 4}
      set 1, 1
      wait 1, 1
      nop {high - 5}
      set 1, 0
      loop bits
      release 0, {low - 3}
      set 1, 1
      wait 1, 1
      in 0, msb, {high - 5}
      set 1, 0
      set 0, 0, {low - 2}
      set 1, 1
      wait 1, 1
      nop {high - 5}
      set 0, 1, {low - 1}
      push
      jmp frame
"""


def firmware(kind, profile, directory):
    if kind == "integrated":
        if profile.startswith("i2c"):
            image = b"".join(word.to_bytes(8, "little") for word in i2c.target().program)
            (directory / "i2c_target.hex").write_text("".join(f"{byte:02x}\n" for byte in image), encoding="ascii")
        return None
    examples = {"uart": "uart_tx", "spi": "spi_mode0"}
    if profile in examples:
        source = (ISA / "examples" / f"{examples[profile]}.isa").read_text(encoding="ascii")
    else:
        phases = (250, 250) if profile == "i2c_100k" else (70, 55)
        source = retimed_i2c(*phases)
    program = assemble(source)
    source_path = directory / f"{profile}.isa"
    source_path.write_text(source, encoding="ascii", newline="\n")
    (directory / f"{profile}.hex").write_text(hex_image(program), encoding="ascii", newline="\n")
    histogram = Counter(word >> 20 for word in program if word)
    return {"words": sum(histogram.values()), "bits": 24 * sum(histogram.values()),
            "static_opcodes": {opcode: histogram[value] for opcode, value in OPCODES.items() if histogram[value]},
            "source_sha256": file_hash(source_path)}


def library_cells(path):
    text = path.read_text(encoding="ascii")
    cells = {}
    matches = list(re.finditer(r"\bcell\s*\(\s*([\w]+)\s*\)\s*\{", text))
    for match, following in zip(matches, [*matches[1:], None], strict=True):
        body = text[match.end(): following.start() if following else len(text)]
        area = float(re.search(r"\barea\s*:\s*([\d.]+)", body)[1])
        cells[match[1]] = {"area_um2": area, "sequential": bool(re.search(r"\b(?:ff|latch)\s*\(", body))}
    return cells


def map_top(kind):
    directory = OUT / kind
    directory.mkdir(parents=True, exist_ok=True)
    top = TOP[kind]
    library = yosys_path(TYP)
    abc = os.environ.get("YOSYS_ABC") or shutil.which("yosys-abc")
    abc_option = f" -exe {yosys_path(abc)}" if abc else ""
    identity = source_hashes(SOURCES[kind])
    log = yosys(directory, "mapping", [
        "read_verilog -sv " + " ".join(map(yosys_path, SOURCES[kind])),
        f"synth -flatten -top {top} -noabc",
        f"dfflibmap -liberty {library}",
        f"abc{abc_option} -liberty {library}",
        "clean",
        f"stat -liberty {library} -json",
        f"read_liberty -lib {library}",
        f"write_json {yosys_path(directory / 'raw.json')}",
        f"write_verilog -noattr -noexpr -simple-lhs {yosys_path(directory / 'raw.v')}",
    ])
    if identity != source_hashes(SOURCES[kind]):
        raise RuntimeError(f"{kind} RTL changed during synthesis")
    stats = json.JSONDecoder().raw_decode(log[log.rindex('\n{\n   "creator"') + 1:])[0]
    data = json.loads((directory / "raw.json").read_text())
    info = stats["modules"]["\\" + top]
    technology = library_cells(TYP)
    count = Counter(cell["type"] for cell in data["modules"][top]["cells"].values())
    flops = sum(number for cell, number in count.items() if technology[cell]["sequential"])
    buffers = buffer_netlist(data, top=top)
    (directory / "buffered.json").write_text(json.dumps(data), encoding="utf-8")
    yosys(directory, "buffer_export", [f"read_json {yosys_path(directory / 'buffered.json')}",
                                      f"write_verilog -noattr -noexpr {yosys_path(directory / 'buffered.v')}"])
    report = {"top": top, "yosys": stats["creator"], "rtl_source_sha256": identity, "raw_cell_area_um2": info["area"],
              "raw_cells": info["num_cells"], "flip_flops": flops,
              "flop_area_um2": round(sum(number * technology[cell]["area_um2"] for cell, number in count.items()
                                        if technology[cell]["sequential"]), 6),
              "fanout_tree_buffers": buffers, "buffered_cells": info["num_cells"] + buffers,
              "buffered_cell_area_um2": round(info["area"] + buffers * technology["sg13cmos5l_buf_4"]["area_um2"], 6),
              "raw_netlist_sha256": file_hash(directory / "raw.v"),
              "buffered_netlist_sha256": file_hash(directory / "buffered.v")}
    save(directory / "area.json", report)
    print(kind, report["raw_cells"], "cells", report["raw_cell_area_um2"], "µm²", flush=True)


def map_guardian():
    directory = OUT / "guardian"
    directory.mkdir(parents=True, exist_ok=True)
    library = yosys_path(TYP)
    abc = os.environ.get("YOSYS_ABC") or shutil.which("yosys-abc")
    abc_option = f" -exe {yosys_path(abc)}" if abc else ""
    protection = {}
    for top in ("isa_guard", "motif_pad_guardian", "motif_watchdog"):
        log = yosys(directory, top, [
            "read_verilog -sv " + " ".join(map(yosys_path, (ROOT / "src/motif_pad_guardian.sv",
                                                           ROOT / "src/motif_watchdog.sv", HERE / "isa_guard.sv"))),
            f"synth -flatten -top {top} -noabc", f"dfflibmap -liberty {library}",
            f"abc{abc_option} -liberty {library}", "clean", f"stat -liberty {library} -json",
        ])
        stats = json.JSONDecoder().raw_decode(log[log.rindex('\n{\n   "creator"') + 1:])[0]
        info = stats["modules"]["\\" + top]
        protection[top] = {"cells": info["num_cells"], "cell_area_um2": info["area"]}
    save(directory / "area.json", protection)


def map_designs():
    OUT.mkdir(parents=True, exist_ok=True)
    for kind in TOP:
        map_top(kind)
    map_guardian()
    yosys(OUT, "functional_cells", [f"read_liberty -ignore_miss_func -ignore_miss_dir -ignore_miss_data_latch {yosys_path(TYP)}",
                                   f"write_verilog -noattr {yosys_path(OUT / 'functional_cells.v')}"])


def compile_sim(kind, level):
    directory = OUT / kind
    directory.mkdir(parents=True, exist_ok=True)
    bench_top, bench = BENCH[kind]
    command = [os.environ.get("IVERILOG", "iverilog")]
    if base := os.environ.get("IVERILOG_BASE"):
        command.extend(["-B", base])
    compiled = directory / f"{level}.vvp"
    sources = SOURCES[kind] if level == "rtl" else [directory / "buffered.v", OUT / "functional_cells.v"]
    fixture = [bench, HERE / f"{kind}_profiles.svh"]
    identity = source_hashes([*fixture, *sources])
    run([*command, "-g2012", "-DJANE_STREET_BENCHMARK", "-I", HERE, "-s", bench_top,
         "-o", compiled, *sources, bench], ROOT, directory / f"{level}_compile.log")
    if identity != source_hashes([*fixture, *sources]):
        raise RuntimeError(f"{kind} inputs changed during {level} elaboration")
    return compiled, identity


def sim_profile(kind, level, compiled, identity, profile, *, timeout=420):
    directory = OUT / kind / level / profile
    directory.mkdir(parents=True, exist_ok=True)
    form = firmware(kind, profile, directory)
    log = run([os.environ.get("VVP", "vvp"), compiled, f"+profile={profile}"], directory,
              directory / "simulation.log", timeout=timeout)
    if not re.search(rf"^PASS {profile}$", log, flags=re.M):
        raise ValueError(f"Missing wire-level assertion result in {directory}")
    markers = {(group, marker): int(time) for group, marker, time in
               re.findall(r"^(WINDOW|ROGUE) (begin|end) (\d+)$", log, re.M)}
    start, stop = markers["WINDOW", "begin"], markers["WINDOW", "end"]
    dump = directory / "trace.vcd"
    bench_top, _ = BENCH[kind]
    scope = (bench_top, "dut")
    if profile.startswith("i2c"):
        watch = (bench_top, "bus_lines" if kind == "isa" else "protocol_pins"), 1
    elif kind == "isa":
        watch = (*scope, "pad_data_o"), int(profile == "spi")
    else:
        watch = (*scope, "uio_in"), 1 if profile == "spi" else 2
    aliases, signals, edges = measure(dump, start, stop, watched=[watch])
    net_ids = {ident for path, (ident, _) in aliases.items() if path[:-1] == scope}
    clock_id = aliases[(*scope, "clk")][0]
    transition_count = sum(sum(signals[ident].transitions) for ident in net_ids - {clock_id})
    observed_edges = edges[watch[0]]
    intervals = rising_intervals(observed_edges)
    expected_interval = {"spi": 320_000, "i2c_100k": 10_000_000, "i2c_400k": 2_500_000}
    if profile in expected_interval and max(intervals, key=intervals.get) != expected_interval[profile]:
        raise ValueError(f"Unexpected nominal SCL/SCK period in {directory}: {intervals}")
    report = {"level": level, "profile": profile, "passed": True, "clock_period_ps": PERIOD_PS,
              "elaborated_source_sha256": identity,
              "trace_sha256": file_hash(dump), "trace_bytes": dump.stat().st_size,
              "nominal_window_ps": [start, stop], "rogue_window_ps": [markers["ROGUE", "begin"], markers["ROGUE", "end"]],
              "nominal_window_cycles": (stop - start) / PERIOD_PS,
              "nominal_nonclock_top_scope_bit_transitions": transition_count,
              "nominal_clock_transitions": signals[clock_id].transitions[0],
              "wire_probe": ".".join(watch[0]) + f"[{watch[1]}]",
              "wire_rising_intervals_ps": intervals, "wire_high_widths_ps": pulse_widths(observed_edges, 1),
              "wire_low_widths_ps": pulse_widths(observed_edges, 0), "firmware": form}
    if level == "gate":
        report["power_annotation"] = write_activity(kind, aliases, signals, clock_id, stop - start,
                                                     directory / "activity.tcl")
    save(directory / "result.json", report)
    print(kind, level, profile, "PASS", flush=True)


def simulate(level, designs, profiles):
    for kind in designs:
        compiled, identity = compile_sim(kind, level)
        with ThreadPoolExecutor(max_workers=2) as pool:
            jobs = [pool.submit(sim_profile, kind, level, compiled, identity, profile) for profile in profiles]
            for job in jobs:
                job.result()


def write_activity(kind, aliases, signals, clock_id, duration, path):
    # OpenSTA 2.0.17 accepts explicit per-pin transitions per clock and duty.
    bench_top, _ = BENCH[kind]
    scope = (bench_top, "dut")
    data = json.loads((OUT / kind / "buffered.json").read_text())
    module = data["modules"][TOP[kind]]
    ports = module["ports"]
    verilog = (OUT / kind / "buffered.v").read_text(encoding="ascii")
    known_pins = {(instance.lstrip("\\"), pin) for cell, instance in
                  re.findall(r"^\s*(sg13cmos5l_\w+)\s+(\S+)\s+\(", verilog, re.M)
                  for pin in data["modules"][cell]["ports"]}
    groups = defaultdict(list)
    totals = Counter()
    for name, (ident, width) in aliases.items():
        if name[:2] != scope or ident == clock_id:
            continue
        if len(name) == 3 and name[2] in ports and ports[name[2]]["direction"] == "input":
            selector, base = "input_ports", name[2]
        elif len(name) == 4 and name[2:] in known_pins:
            selector, base = "pins", "/".join(name[2:])
        else:
            continue
        signal = signals[ident]
        for bit in range(width):
            totals[f"observed_{selector}"] += 1
            if signal.unknown_ps[bit]:
                totals[f"unknown_{selector}"] += 1
                continue
            label = f"{base}[{bit}]" if width > 1 else base
            groups[selector, signal.transitions[bit], signal.high_ps[bit]].append(label)
            totals[f"annotated_{selector}"] += 1
    with path.open("w", encoding="ascii", newline="\n") as stream:
        for (selector, transitions, high), names in sorted(groups.items()):
            lookup = "get_ports" if selector == "input_ports" else "get_pins"
            activity, duty = transitions * PERIOD_PS / duration, high / duration
            for index in range(0, len(names), 200):
                batch = names[index:index+200]
                joined = " ".join(batch)
                stream.write(f"set matched [{lookup} -quiet {{{joined}}}]\n"
                             f"if {{[llength $matched] != {len(batch)}}} {{error {{VCD annotation name mismatch}}}}\n")
                if selector == "input_ports":
                    stream.write(f"set_power_activity -input_ports $matched -activity {activity:.12g} -duty {duty:.12g}\n")
                else:
                    # 2.0.17's public -pins wrapper calls an undefined helper.
                    stream.write(f"foreach pin $matched {{sta::set_power_pin_activity $pin {activity:.12g} {duty:.12g}}}\n")
    return dict(totals)


def refresh_activity(designs, profiles):
    for kind in designs:
        for profile in profiles:
            directory = OUT / kind / "gate" / profile
            receipt = directory / "result.json"
            report = json.loads(receipt.read_text())
            start, stop = report["nominal_window_ps"]
            dump = directory / "trace.vcd"
            if file_hash(dump) != report["trace_sha256"]:
                raise ValueError(f"Gate VCD changed since simulation in {directory}")
            aliases, signals, _ = measure(dump, start, stop)
            clock_id = aliases[(BENCH[kind][0], "dut", "clk")][0]
            report["power_annotation"] = write_activity(kind, aliases, signals, clock_id, stop - start,
                                                         directory / "activity.tcl")
            save(receipt, report)


def constraints(kind):
    inputs = {"isa": "rst_n enable_i abort_i pins_i[*] ownership_i[*] open_drain_i[*] program_write_i "
              "program_address_i[*] program_word_i[*] tx_valid_i tx_data_i[*] rx_ready_i",
              "integrated": "ena rst_n ui_in[*] uio_in[*]"}[kind]
    return f"""create_clock -name clk -period 20 [get_ports clk]
set_clock_uncertainty 0.25 [get_clocks clk]
set_clock_transition 0.15 [get_clocks clk]
set timed_inputs [get_ports {{{inputs}}}]
set_input_delay -clock [get_clocks clk] 4 $timed_inputs
set_output_delay -clock [get_clocks clk] 4 [all_outputs]
set_driving_cell -lib_cell sg13cmos5l_buf_4 -pin X $timed_inputs
set_load 0.006 [all_outputs]
set_timing_derate -late 1.05
set_timing_derate -early 0.95
set_wire_load_model -name Zero
"""


def sta_script(kind, library, mode, body):
    return f"""read_liberty {{{library}}}
read_verilog {{{kind}/{mode}.v}}
link_design {TOP[kind]}
{constraints(kind)}
{body}
exit
"""


def timing_report(kind, library, corner, mode):
    path = OUT / kind / f"{mode}_{corner}.tcl"
    report = (path.with_suffix(".rpt")).relative_to(OUT).as_posix()
    body = (f"report_checks -path_delay max -group_count 1 -sort_by_slack -digits 6 > {{{report}}}\n"
            "report_worst_slack -digits 6\nreport_tns -digits 6")
    path.write_text(sta_script(kind, library, mode, body), encoding="ascii", newline="\n")
    return path


def sta_scripts():
    scripts = []
    for library in (TYP, SLOW):
        shutil.copyfile(library, OUT / library.name)
    for kind in TOP:
        for library, corner in ((TYP, "typ"), (SLOW, "slow")):
            for mode in ("raw", "buffered"):
                scripts.append(timing_report(kind, library.name, corner, mode))
        for profile in PROFILES:
            directory = OUT / kind / "gate" / profile
            directory.mkdir(parents=True, exist_ok=True)
            activity = (directory / "activity.tcl").relative_to(OUT).as_posix()
            body = f"if {{[catch {{source {{{activity}}}}} problem]}} {{puts stderr $problem; exit 1}}\nreport_power -digits 8"
            path = directory / "power.tcl"
            path.write_text(sta_script(kind, TYP.name, "buffered", body), encoding="ascii", newline="\n")
            scripts.append(path)
    (OUT / "sta_jobs.txt").write_text("".join(f"{path.relative_to(OUT).as_posix()}\n" for path in scripts),
                                     encoding="ascii", newline="\n")


def parse_sta(path, pattern):
    log = path.read_text()
    if re.search(r"^Error:", log, re.M):
        raise ValueError(f"OpenSTA reported an error in {path}")
    match = re.search(pattern, log, re.M)
    if not match:
        raise ValueError(f"Missing OpenSTA measure in {path}")
    return match


def summarize():
    result = {"benchmark_source": BLOG, "timing_model": "20 ns, ideal clock/wires, 4 ns I/O budgets",
              "power_model": "zero-delay buffered gate VCD pin activity with typical CMOS5L Liberty",
              "opensta": (OUT / "isa/raw_typ.log").read_text().splitlines()[0],
              "source_commit": subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip(),
              "liberty_sha256": {lib.name: file_hash(lib) for lib in (TYP, SLOW)},
              "tool_hashes": {key: executable_identity(os.environ.get(key, key.lower()))
                              for key in ("YOSYS", "IVERILOG", "VVP")},
              "guardian": json.loads((OUT / "guardian/area.json").read_text()), "designs": {}}
    for kind in TOP:
        area = json.loads((OUT / kind / "area.json").read_text())
        sources = [*SOURCES[kind], BENCH[kind][1], HERE / f"{kind}_profiles.svh", HERE / "benchmark.py", HERE / "vcd.py"]
        design = {"area": area, "source_sha256": {str(path.relative_to(ROOT)).replace("\\", "/"): file_hash(path)
                                                 for path in sources}, "timing": {}, "profiles": {}}
        for mode in ("raw", "buffered"):
            for corner in ("typ", "slow"):
                log = OUT / kind / f"{mode}_{corner}.log"
                slack = float(parse_sta(log, r"^worst slack\s+(-?[\d.]+)")[1])
                tns = float(parse_sta(log, r"^tns\s+(-?[\d.]+)")[1])
                design["timing"][f"{mode}_{corner}"] = {"worst_setup_slack_ns": slack, "setup_tns_ns": tns}
        for profile in PROFILES:
            runs = {}
            for level in ("rtl", "gate"):
                directory = OUT / kind / level / profile
                runs[level] = json.loads((directory / "result.json").read_text())
                if not runs[level]["passed"] or file_hash(directory / "trace.vcd") != runs[level]["trace_sha256"]:
                    raise ValueError(f"Missing or changed simulation evidence in {directory}")
                test_hashes = runs[level]["elaborated_source_sha256"]
                expected = area["rtl_source_sha256"] if level == "rtl" else {
                    (OUT / kind / "buffered.v").relative_to(ROOT).as_posix(): area["buffered_netlist_sha256"]}
                if any(test_hashes[name] != digest for name, digest in expected.items()):
                    raise ValueError(f"Synthesis and simulation used different inputs for {kind}/{profile}")
            directory = OUT / kind / "gate" / profile
            watts = parse_sta(directory / "power.log", r"^Total\s+([\deE.+-]+)\s+([\deE.+-]+)\s+([\deE.+-]+)\s+([\deE.+-]+)")
            micro_watts = {part: float(value) * 1e6 for part, value in zip(
                ("internal", "switching", "leakage", "total"), watts.groups(), strict=True)}
            timing_fields = ("wire_rising_intervals_ps", "wire_high_widths_ps", "wire_low_widths_ps")
            if any(runs["rtl"][field] != runs["gate"][field] for field in timing_fields):
                raise ValueError(f"Wire cadence differs at gate level in {kind}/{profile}")
            design["profiles"][profile] = {"runs": runs, "power_uw": micro_watts}
        result["designs"][kind] = design
    save(OUT / "benchmark.json", result)
    with ZipFile(OUT / "waveforms.zip", "w", compression=ZIP_DEFLATED, compresslevel=5) as archive:
        for kind in TOP:
            for level in ("rtl", "gate"):
                for profile in PROFILES:
                    directory = OUT / kind / level / profile
                    paths = [directory / name for name in ("trace.vcd", "result.json", "simulation.log")]
                    for suffix in ("*.hex", "*.isa"):
                        paths.extend(sorted(directory.glob(suffix)))
                    for path in paths:
                        archive.write(path, path.relative_to(OUT).as_posix())
        archive.write(OUT / "benchmark.json", "benchmark.json")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage", choices=("map", "rtl", "gate", "refresh-activity", "sta-scripts", "summarize"))
    parser.add_argument("--design", choices=TOP)
    parser.add_argument("--profile", choices=PROFILES)
    args = parser.parse_args()
    designs = (args.design,) if args.design else TOP
    profiles = (args.profile,) if args.profile else PROFILES
    actions = {"map": map_designs, "rtl": lambda: simulate("rtl", designs, profiles),
               "gate": lambda: simulate("gate", designs, profiles),
               "refresh-activity": lambda: refresh_activity(designs, profiles),
               "sta-scripts": sta_scripts, "summarize": summarize}
    actions[args.stage]()


if __name__ == "__main__":
    main()
