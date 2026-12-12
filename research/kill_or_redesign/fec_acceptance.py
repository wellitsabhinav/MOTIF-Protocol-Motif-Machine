"""Run the version 4 acceptance gate against the integrated F/E/C RTL."""
import argparse
from dataclasses import asdict
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from types import SimpleNamespace
from unittest.mock import patch

from motif import Config
from motif.transaction import (
    CHAIN, CONTINUE, DECIDE, FALLING, HALT, RESPOND, RISING, RX, Entry, configuration, delay_wait, program,
)
from tools import generalization, lin_unseen, temporal_campaign, temporal_vectors
from tools.v3_inventory import expected_repair_names, expected_temporal_names
from tools.v3_trace import bench


RTL = sorted(Path("src").glob("*.sv"))
PUBLIC = {
    "active": "active", "data": "pad_data", "oe": "pad_oe", "status": "status",
    "rx_fifo_count": "rx_count", "rx_head": "rx_head", "tx_fifo_count": "tx_count",
    "exchange_status": "ex_status",
}
PIPELINE = {"busy": "core.exchange.busy", "queued": "core.exchange.queued_valid"}
I2C_SIGNALS = {
    **PUBLIC, "pc": "core.exchange.pc_o", "busy": "core.exchange.busy", "field_count": "core.field_count",
    "second_rx": "core.rx_fifo.next_data_o",
    "third_rx": "rx_count > 2 ? core.rx_fifo.memory[core.rx_fifo.read_ptr + 2'd2] : 8'd0",
    "fourth_rx": "rx_count > 3 ? core.rx_fifo.memory[core.rx_fifo.read_ptr + 2'd3] : 8'd0",
}


def fingerprint(raw):
    return sha256(raw.replace(b"\r\n", b"\n")).hexdigest()


def encode(action):
    return " ".join(map(str, action)) + "\n"


def compile_bench(directory, cfg, cycles, signals, *, live=False, wire_feedback=False):
    directory.mkdir(parents=True, exist_ok=True)
    vectors = directory / "inputs.txt"
    source = bench(cfg, vectors, cycles)
    columns = " ".join(["%0d"] * len(signals))
    display = f'$display("ROW {columns}",{",".join(signals.values())});'
    source, count = re.subn(r'^\$display\("ROW .+$', lambda _: display, source, flags=re.MULTILINE)
    if count != 1:
        raise ValueError("The v3 bench observation interface changed")
    if wire_feedback:
        dq = cfg.rx_pin
        source = source.replace("pins=pins_in[7:0];", f"pins=pins_in[7:0];pins[{dq}]=pins[{dq}] && !pad_oe[{dq}];")
    if live:
        source = source.replace(f'fd=$fopen("{vectors.as_posix()}","r");', "fd=32'h80000000;")
        source = source.replace(r'%d\n"', '%d"')
        source = source.replace('if(scan!=7)', 'if(scan!=7 && (scan==-1 || $feof(fd))) $finish;\nif(scan!=7)')
        source = source.replace("clk=0;#1;", "$fflush();clk=0;#1;")
    tb, compiled = directory / "tb.sv", directory / "tb.vvp"
    tb.write_text(source, encoding="utf-8", newline="\n")
    command = [os.environ.get("IVERILOG", "iverilog")]
    base = os.environ.get("IVERILOG_BASE")
    if base:
        command.extend(["-B", base])
    subprocess.run([*command, "-g2012", "-s", "tb", "-o", compiled, *RTL, tb], check=True, timeout=30)
    return compiled


def observation(line, signals):
    if not line.startswith("ROW "):
        raise RuntimeError(f"Missing simulator observation {line!r}")
    return dict(zip(signals, map(int, line[4:].split()), strict=True))


def replay(directory, cfg, actions, *, controller=None, signals=PUBLIC):
    if controller is not None:
        actions = [[248 | (7 if level else 0), *action[1:]]
                   for level, action in zip(controller, actions, strict=True)]
    compiled = compile_bench(directory, cfg, len(actions), signals, wire_feedback=controller is not None)
    inputs = "".join(map(encode, actions)).encode()
    (directory / "inputs.txt").write_bytes(inputs)
    with (directory / "simulation.log").open("wb") as trace:
        subprocess.run([os.environ.get("VVP", "vvp"), compiled], stdout=trace, stderr=subprocess.STDOUT,
                       check=True, timeout=60)
    result = (directory / "simulation.log").read_bytes()
    rows = [observation(line, signals) for line in result.decode().splitlines() if line.startswith("ROW ")]
    if len(rows) != len(actions):
        raise ValueError(f"Incomplete simulator trace in {directory}")
    return rows, {"cycles": len(rows), "stimulus_sha256_lf": fingerprint(inputs),
                  "trace_sha256_lf": fingerprint(result)}


def temporal(directory):
    checked = []
    for name, engine, original in temporal_vectors.cases():
        # In v3 the marker appears on the completion-dispatch edge. F/E/C
        # captures on that edge, executes WAIT and RESPOND, then commits.
        # With a second qualification, the intervening ALWAYS entries each
        # cost one cycle and the second threshold is observed after its fetch.
        extra = 3
        if name.startswith("chained_qualifications_bridges"):
            extra = 4 + int(name.rsplit("bridges", 1)[1])
        expectation = {**original, "basis": "Original real-cycle observations plus F/E/C dispatch and commit",
                       "marker_intervals": [[start + extra, end] for start, end in original["marker_intervals"]]}
        rows, receipt = replay(directory / name, engine.config, engine.actions)
        check = temporal_vectors.verify_expected(rows, expectation)
        checked.append({"name": name, **receipt, **check, "v3_marker_intervals": original["marker_intervals"]})
    assert len(checked) == 55 and {row["name"] for row in checked} == expected_temporal_names()
    return checked


def one_wire(directory):
    workload, _ = temporal_campaign.repair_specification()
    checked = []
    for name, engine, _ in temporal_campaign.repair_cases():
        rows, receipt = replay(directory / name, engine.config, engine.actions, controller=engine.controller)
        result = temporal_campaign.evaluate_repair(engine, rows, workload, engine.controller_case)
        checked.append({"name": name, **receipt, **result})
    assert len(checked) == 18 and {row["name"] for row in checked} == expected_repair_names()
    return checked


def lin(directory):
    selection = lin_unseen.selected()
    cfg = configuration(json.loads((lin_unseen.DIRECTORY / "config.json").read_text()))
    checked = []
    for case in lin_unseen.cases(selection):
        name = case["name"]
        line, controls = lin_unseen.schedule(selection, case)
        tokens = len(case["expected_tokens"])
        traffic_end = len(line)
        reads = [traffic_end + 5001 + 8 * i for i in range(tokens)]
        idle = selection["host_and_oracle_inputs"]["posttraffic_high_cycles"]
        line.extend([1] * (idle + 8 * tokens + 16))
        actions = [[255 if level else 251, int(controls.get(i) == "reset"), int(controls.get(i) == "abort"),
                    int(8 <= i < 12), int(i in reads), 255, int(controls.get(i) != "disable")]
                   for i, level in enumerate(line)]
        rows, receipt = replay(directory / name, cfg, actions)
        result = lin_unseen.evaluate(rows, line, controls, traffic_end, reads, selection)
        assert [token.value for token in result.expected] == case["expected_tokens"], name
        checked.append({"name": name, **receipt, **asdict(result), "passed": not result.errors})
    assert len(checked) == 34
    return checked


class I2cDut:
    def __init__(self, config, directory):
        compiled = compile_bench(directory, config, 100_000, I2C_SIGNALS, live=True)
        self.process = subprocess.Popen([os.environ.get("VVP", "vvp"), compiled], stdin=subprocess.PIPE,
                                        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1)
        self.directory = directory
        self.actions = []
        self.trace = []
        self.rx_fifo = []
        self.current = {}
        self.active = False
        self.host_push = self.host_pop = False
        self.host_data = 0
        self.allowed_pads = (1 << config.clock_pin) | (1 << config.tx_pin)

    @property
    def exchange(self):
        # The legacy controller schedules the host pop at the ninth-bit
        # decision boundary. Before E advances, that boundary is a captured
        # final RX bit. Afterwards the decision itself occupies PC 8.
        row = self.current
        deciding = row["pc"] == 8 or (row["pc"] == 7 and row["busy"] and row["field_count"] == 7)
        return SimpleNamespace(phase="decide" if deciding else "other")

    def step(self, pins, reset=False, abort=False):
        action = encode((pins, int(reset), int(abort), int(self.host_push), int(self.host_pop), self.host_data, 1))
        self.actions.append(action)
        self.process.stdin.write(action)
        self.process.stdin.flush()
        self.host_push = self.host_pop = False
        line = self.process.stdout.readline()
        self.trace.append(line)
        row = observation(line, I2C_SIGNALS)
        if row["oe"] & ~self.allowed_pads or row["oe"] & row["data"]:
            raise AssertionError("I2C target drove high or acquired an unrelated pad")
        self.current = row
        self.active = bool(row["active"])
        self.rx_fifo = [row[k] for k in ("rx_head", "second_rx", "third_rx", "fourth_rx")][:row["rx_fifo_count"]]
        faults = [name for bit, name in enumerate(("data_mismatch", "pad_timing", "composition"))
                  if row["exchange_status"] & (1 << bit)]
        if row["status"] & 64:
            faults.append("timeout")
        return {**row, "faults": faults}

    def close(self):
        if self.process.stdin.closed:
            return
        self.process.stdin.close()
        self.process.wait(timeout=10)
        remaining = self.process.stdout.read()
        self.process.stdout.close()
        stimulus, trace = "".join(self.actions).encode(), "".join(self.trace).encode()
        (self.directory / "inputs.txt").write_bytes(stimulus)
        (self.directory / "simulation.log").write_bytes(trace + remaining.encode())
        self.receipt = {"cycles": len(self.actions), "stimulus_sha256_lf": fingerprint(stimulus),
                        "trace_sha256_lf": fingerprint(trace)}
        if self.process.returncode:
            raise RuntimeError(f"Live I2C simulation did not finish cleanly in {self.directory}: {remaining}")


def i2c(directory):
    sessions = []

    def recorder(config):
        if sessions:
            sessions[-1].close()
        dut = I2cDut(config, directory / f"case_{len(sessions):02d}")
        sessions.append(dut)
        return dut

    class Controller(generalization.RecordedBus):
        def __init__(self, engine, spacing=8):
            engine.spacings = {"original_spacing": spacing, "v4_spacing": max(8, spacing)}
            super().__init__(engine, engine.spacings["v4_spacing"])

    # Reuse all controller expectations and host FIFO checks against the RTL.
    # Rate probes below the v4 contract repeat at its eight-cycle lower bound.
    try:
        with patch.multiple(generalization, Recorder=recorder, RecordedBus=Controller):
            outcomes = generalization.cases()
    finally:
        if sessions:
            sessions[-1].close()
    assert len(outcomes) == len({name for name, _ in outcomes}) == 48
    return [{"name": name, **dut.receipt, **dut.spacings, "passed": True} for name, dut in outcomes]


def microwire(directory):
    engine, oracle = temporal_campaign.microwire_case()
    rows, receipt = replay(directory / "continuous_read", engine.config, engine.actions)
    samples = [rows[i] for i in oracle["sample_indices"]]
    word = 0
    for row in samples:
        word = (word << 1) | int(bool(row["data"] & 8) if row["oe"] & 8 else True)
    ownership = all(not row["oe"] & 7 for row in rows)
    return [{"name": "continuous_read", **receipt, "word": word, "ownership_ok": ownership,
             "passed": word == 0xa55a and ownership}]


def sequencer(directory):
    push = Entry(DECIDE, next=1, flags=1 | 2 | CHAIN)
    stop = Entry(HALT, flags=1)
    rx = Entry(RX, RISING, next=1, argument=1, flags=CHAIN)
    report = []
    for name, entries, peak, fault in [
        ("terminate_cancels_push", [push, stop], 0, False),
        ("earlier_packet_survives", [Entry(DECIDE, next=1, flags=1 | 2), stop], 1, False),
        ("visited_pc_cancels_push", [push, Entry(CONTINUE, next=0, flags=CHAIN)], 0, True),
        ("duplicate_push_cancels_packet", [push, Entry(DECIDE, next=2, flags=1 | 2), stop], 0, True),
        ("fifth_action_cancels_push", [push, *[Entry(CONTINUE, next=i+1, flags=CHAIN) for i in range(1, 4)], stop], 0, True),
    ]:
        cfg = Config(program=program(entries), frame_active_high=True)
        actions = [[pins, 0, 0, 0, 0, 0, 1] for pins in [254] * 8 + [255] * 16]
        rows, receipt = replay(directory / name, cfg, actions)
        maximum = max(row["rx_fifo_count"] for row in rows)
        observed_fault = bool(rows[-1]["exchange_status"] & 4)
        final = rows[-1]
        report.append({"name": name, **receipt, "peak_rx_count": maximum, "final_rx_count": final["rx_fifo_count"],
                       "composition_fault": observed_fault,
                       "passed": maximum == final["rx_fifo_count"] == peak and observed_fault == fault and not final["active"]})
    name = "four_action_commit"
    entries = [rx, Entry(DECIDE, next=2, flags=1 | 2 | CHAIN), Entry(RESPOND, next=3, flags=CHAIN), Entry(HALT, flags=2)]
    cfg = Config(program=program(entries), frame_active_high=True)
    actions = [[pins, 0, 0, 0, 0, 0, 1] for pins in [252] * 8 + [253] * 16 + [255] * 16]
    rows, receipt = replay(directory / name, cfg, actions, signals={**PUBLIC, **PIPELINE})
    capture = next(i for i, row in enumerate(rows) if row["busy"])
    publish = next(i for i, row in enumerate(rows) if row["rx_fifo_count"] or row["oe"])
    published = rows[publish]
    report.append({"name": name, **receipt, "capture": capture, "commit": publish,
                   "passed": publish - capture == 5 and published["rx_fifo_count"] == published["rx_head"] == 1
                   and published["oe"] == 8})

    name = "release_cancels_in_flight_packet"
    pins = [252] * 8 + [253] * 16 + [255] * 5 + [254] * 8 + [255] * 16 + [253] * 8 + [255] * 16
    actions = [[value, 0, 0, 0, 0, 0, 1] for value in pins]
    rows, receipt = replay(directory / name, cfg, actions)
    stale = any(row["rx_fifo_count"] or row["oe"] for row in rows[:61])
    report.append({"name": name, **receipt, "stale_packet": stale,
                   "passed": not stale and rows[-1]["rx_fifo_count"] == 1 and rows[-1]["oe"] == 8})

    name = "timer_sample_during_temporal_wait"
    entries = [delay_wait(2, next=1, chain=True), Entry(RESPOND, next=2), Entry(HALT, flags=2)]
    cfg = Config(sample="timer", period=2, transmit=False, program=program(entries))
    pins = [255] * 8 + [254] * 16 + [255] * 8
    actions = [[value, 0, 0, 0, 0, 0, 1] for value in pins]
    rows, receipt = replay(directory / name, cfg, actions, signals={
        **PUBLIC, **PIPELINE, "pc": "core.exchange.pc_o", "timer_event": "core.timer_event",
    })
    # Acquisition at 10 seeds the delay. Capture at 12 coincides with the
    # sampler registering its first pulse, visible to E on the next edge.
    collision = rows[12]
    collision_seen = collision["busy"] == 1 and collision["pc"] == 0 and collision["timer_event"] == 3
    check = temporal_vectors.verify_expected(rows, {"marker_intervals": [[15, 24]], "marker_pin": 3})
    fault = any(row["exchange_status"] & 4 for row in rows)
    report.append({"name": name, **receipt, **check, "timer_collision_cycle": 12 if collision_seen else None,
                   "composition_fault": fault,
                   "passed": collision_seen and check["passed"] and not fault and not any(row["queued"] for row in rows)})

    name = "arrival_during_commit"
    entries = [rx, Entry(DECIDE, next=2, flags=1 | 2 | CHAIN), Entry(CONTINUE, next=3, flags=CHAIN),
               Entry(CONTINUE, next=4, flags=CHAIN), Entry(RX, FALLING, next=5, argument=1, flags=CHAIN),
               Entry(DECIDE, next=6, flags=1 | 2), Entry(HALT, flags=2)]
    cfg = Config(program=program(entries), frame_active_high=True)
    actions = [[pins, 0, 0, 0, 0, 0, 1] for pins in [252] * 8 + [253] * 16 + [255] * 5 + [249] * 16]
    rows, receipt = replay(directory / name, cfg, actions, signals={
        **PUBLIC, **PIPELINE, "second_rx": I2C_SIGNALS["second_rx"],
    })
    queue_cycles = [i for i, row in enumerate(rows) if row["queued"]]
    final = rows[-1]
    received = [final["rx_head"], final["second_rx"]][:final["rx_fifo_count"]]
    report.append({"name": name, **receipt, "queue_cycles": queue_cycles, "final_rx_count": final["rx_fifo_count"],
                   "received": received,
                   "passed": queue_cycles == [31] and received == [1, 0] and not final["exchange_status"]})

    name = "queue_overflow_preserves_earlier_packet"
    entries[0] = Entry(RX, FALLING, next=1, argument=1, flags=CHAIN)
    entries[4] = Entry(RESPOND, RISING, next=6, alternate=6, argument=2, value=FALLING)
    cfg = Config(program=program(entries), frame_active_high=True)
    pins = [254] * 8 + [255] * 16 + [253] * 5 + [255] + [253] * 16
    rows, receipt = replay(directory / name, cfg, [[value, 0, 0, 0, 0, 0, 1] for value in pins],
                           signals={**PUBLIC, **PIPELINE})
    final = rows[-1]
    report.append({"name": name, **receipt, "queued_at_first_commit": bool(rows[31]["queued"]),
                   "composition_fault": bool(final["exchange_status"] & 4), "final_rx_count": final["rx_fifo_count"],
                   "passed": bool(rows[31]["queued"] and final["exchange_status"] & 4
                                  and final["rx_fifo_count"] == 1 and not final["active"] and not final["oe"])})
    return report


def fixed(directory):
    directory.mkdir(parents=True, exist_ok=True)
    log = directory / "rtl_check.log"
    with log.open("wb") as stream:
        run = subprocess.run([sys.executable, "-m", "tools.rtl_check"], stdout=stream, stderr=subprocess.STDOUT,
                             timeout=120)
    return [{"name": "legacy_fixed_actor_and_host_regression", "passed": run.returncode == 0,
             "log_sha256_lf": fingerprint(log.read_bytes())}]


GROUPS = {check.__name__: check for check in (temporal, one_wire, lin, i2c, microwire, sequencer, fixed)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--group", choices=GROUPS, action="append")
    parser.add_argument("--output-dir", type=Path, default=Path("build/fec/acceptance"))
    options = parser.parse_args()
    if not __debug__:
        parser.error("The legacy controller checks require Python assertions")
    options.output_dir.mkdir(parents=True, exist_ok=True)
    source = {rtl.as_posix(): fingerprint(rtl.read_bytes()) for rtl in RTL}
    successful = True
    for group in options.group or GROUPS:
        report = {"group": group, "rtl_sha256_lf": source, "passed": False}
        try:
            cases = GROUPS[group](options.output_dir / group)
            current = {rtl.as_posix(): fingerprint(rtl.read_bytes()) for rtl in RTL}
            if source != current:
                raise RuntimeError("RTL changed during acceptance")
            report["cases"] = cases
            report["passed"] = bool(cases) and all(case["passed"] for case in cases)
            print(f'{group} {sum(case["passed"] for case in cases)}/{len(cases)} passed', flush=True)
        except Exception as error:
            report["error"] = str(error)
            raise
        finally:
            (options.output_dir / f"{group}.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        successful &= report["passed"]
    return 0 if successful else 1


if __name__ == "__main__":
    raise SystemExit(main())
