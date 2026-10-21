"""Validate the analyzer against OpenSTA on ISCAS-85 mapped to Nangate 45nm.

For every circuit this script

1. maps the ``.bench`` netlist onto Nangate X1 cells and writes it as Verilog;
2. runs OpenSTA with the same constraints the analyzer assumes: inputs arrive
   at t = 0 with a 2 ps slew, every output drives four INV_X1 inputs, no wire
   load, and the required time at the outputs is 1.1 x the circuit delay;
3. reads back OpenSTA's arrival time, slew and slack on every cell output pin
   (rise and fall), plus its critical path;
4. compares them with :func:`vlsi_sta.liberty_timing.analyze_mapped`.

OpenSTA is run as ``<sta command> -no_splash -exit <circuit>.tcl`` from inside
the work directory, so ``--sta`` can be a local binary or a container::

    python benchmarks/compare_opensta.py --sta sta
    python benchmarks/compare_opensta.py --sta "docker run --rm -v $PWD/build/opensta:/w -w /w opensta"

The per-circuit OpenSTA results are saved to ``results/opensta_reference.json``,
which the unit tests use to check the engine without needing OpenSTA.
"""

from __future__ import annotations

import argparse
import json
import math
import re
import shlex
import shutil
import subprocess
import time
from pathlib import Path

from common import (
    ISCAS85, OPENSTA_COMMIT, ROOT, bench_path, fetch_nangate, markdown_table, write_result,
)

from vlsi_sta.bench import parse_bench
from vlsi_sta.liberty import parse_liberty
from vlsi_sta.liberty_timing import FALL, RISE, analyze_mapped, default_output_load
from vlsi_sta.techmap import map_netlist, verilog_name, write_verilog
from vlsi_sta.timing import INPUT_SLEW_NS

PERIOD_PS = 10000.0
_PATH_RE = re.compile(r"([\^v]) (\S+) \((\S+)\)$")

TCL = """\
read_liberty {lib}
read_verilog {circuit}.v
link_design {circuit}
# After read_liberty, which sets the default units from the library.
set_cmd_units -time ps -capacitance fF -digits 6

proc constrain {{period}} {{
  create_clock -name vclk -period $period
  set_input_delay 0 -clock vclk [all_inputs]
  set_output_delay 0 -clock vclk [all_outputs]
}}
constrain {period}
set_input_transition {input_slew} [all_inputs]
set_load -pin_load {output_load} [all_outputs]

proc worst_arrival {{}} {{
  set points [get_property [lindex [find_timing_paths -path_delay max] 0] points]
  return [get_property [lindex $points end] arrival]
}}

set t0 [clock microseconds]
set delay [worst_arrival]
puts "STA_US [expr [clock microseconds] - $t0]"

# Required time at the outputs = 1.1 x circuit delay, as in vlsi_sta. OpenSTA
# compares slacks with a 1e-6 relative tolerance, so endpoints that differ by
# less than that tie under the loose first constraint; re-time once with the
# tight constraint before taking the delay and the critical path.
constrain [expr 1.1 * $delay]
set delay [worst_arrival]
constrain [expr 1.1 * $delay]
puts "DELAY $delay"
report_checks -path_delay max -digits 6
foreach pin [get_pins -of_objects [get_cells *] -filter "direction == output"] {{
  puts "PIN [get_full_name $pin] [get_property $pin arrival_max_rise] [get_property $pin arrival_max_fall]\
 [get_property $pin slew_max_rise] [get_property $pin slew_max_fall] [get_property $pin slack_max]"
}}
"""


def run_opensta(sta: str, work: Path, circuit: str, mapped, lib_name: str, output_load: float) -> dict:
    write_verilog(mapped, work / f"{circuit}.v")
    tcl = TCL.format(
        lib=lib_name,
        circuit=circuit,
        period=PERIOD_PS,
        input_slew=INPUT_SLEW_NS * 1000,
        output_load=f"{output_load:.6f}",
    )
    (work / f"{circuit}.tcl").write_text(tcl, encoding="utf-8")
    start = time.perf_counter()
    proc = subprocess.run(
        [*shlex.split(sta), "-no_splash", "-exit", f"{circuit}.tcl"],
        cwd=work, capture_output=True, text=True,
    )
    wall = time.perf_counter() - start
    (work / f"{circuit}.log").write_text(proc.stdout + proc.stderr, encoding="utf-8")
    if proc.returncode != 0 or "DELAY" not in proc.stdout:
        raise RuntimeError(f"OpenSTA failed on {circuit}; see {work / (circuit + '.log')}")
    return parse_opensta(proc.stdout, mapped) | {"wall_s": wall}


def parse_opensta(log: str, mapped) -> dict:
    """Pull delay, per-net timing and the critical path out of an OpenSTA log."""
    inst_net = {f"U_{verilog_name(i.name)}": i.output for i in mapped.instances.values()}
    port_net = {verilog_name(n): n for n in [*mapped.inputs, *mapped.outputs]}
    result = {"pins": {}, "path": []}
    in_path = False
    for line in log.splitlines():
        fields = line.split()
        if not fields:
            continue
        if fields[0] == "STA_US":
            result["sta_us"] = int(fields[1])
        elif fields[0] == "DELAY":
            result["delay_ps"] = float(fields[1])
        elif fields[0] == "PIN":
            net = inst_net[fields[1].split("/")[0]]
            result["pins"][net] = [_float(f) for f in fields[2:7]]
        elif fields[0] == "Startpoint:":
            in_path = True
        elif in_path and "data arrival time" in line:
            in_path = False
        elif in_path:
            match = _PATH_RE.search(line.rstrip())
            if match:
                edge, pin, kind = match.groups()
                if kind == "out":
                    continue
                net = port_net[pin] if kind == "in" else inst_net[pin.split("/")[0]]
                if "/" not in pin or pin.split("/")[1] == mapped.instances[net].output_pin:
                    result["path"].append([net, "R" if edge == "^" else "F"])
    return result


def _float(text: str) -> float:
    return math.inf if text.upper() in ("INF", "1E+30") else float(text)


def compare(circuit: str, mapped, library, sta_result: dict) -> dict:
    start = time.perf_counter()
    report = analyze_mapped(mapped, library)
    ours_s = time.perf_counter() - start

    errors = {"arrival": 0.0, "slew": 0.0, "slack": 0.0}
    for net, (arr_r, arr_f, slew_r, slew_f, slack) in sta_result["pins"].items():
        errors["arrival"] = max(
            errors["arrival"],
            abs(report.arrival[net][RISE] * 1000 - arr_r),
            abs(report.arrival[net][FALL] * 1000 - arr_f),
        )
        errors["slew"] = max(
            errors["slew"],
            abs(report.slew[net][RISE] * 1000 - slew_r),
            abs(report.slew[net][FALL] * 1000 - slew_f),
        )
        if math.isfinite(slack):
            errors["slack"] = max(errors["slack"], abs(report.slack[net] * 1000 - slack))

    ours_path = [[p.net, "RF"[p.transition]] for p in report.critical_path]
    delay_ps = report.circuit_delay * 1000
    return {
        "circuit": circuit,
        "cells": len(mapped.instances),
        "pins": len(sta_result["pins"]),
        "opensta_delay_ps": sta_result["delay_ps"],
        "delay_ps": delay_ps,
        "delay_error_pct": 100 * abs(delay_ps - sta_result["delay_ps"]) / sta_result["delay_ps"],
        "max_arrival_error_ps": errors["arrival"],
        "max_slew_error_ps": errors["slew"],
        "max_slack_error_ps": errors["slack"],
        "same_path": ours_path == sta_result["path"],
        "path_length": len(ours_path) - 1,
        "opensta_path": sta_result["path"],
        "opensta_sta_ms": sta_result["sta_us"] / 1000,
        "ours_sta_ms": ours_s * 1000,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--sta", default="sta", help="command that runs OpenSTA (default: sta)")
    parser.add_argument("--work", type=Path, default=ROOT / "build" / "opensta", help="work directory")
    parser.add_argument("circuits", nargs="*", default=ISCAS85, help="circuits (default: all ISCAS-85)")
    args = parser.parse_args()

    lib_path = fetch_nangate()
    library = parse_liberty(lib_path)
    output_load = default_output_load(library)
    args.work.mkdir(parents=True, exist_ok=True)
    shutil.copy(lib_path, args.work / lib_path.name)

    results = []
    for circuit in args.circuits:
        mapped = map_netlist(parse_bench(bench_path(circuit)), library, name=circuit)
        sta_result = run_opensta(args.sta, args.work, circuit, mapped, lib_path.name, output_load)
        res = compare(circuit, mapped, library, sta_result)
        results.append(res)
        print(
            f"{circuit:6} OpenSTA {res['opensta_delay_ps']:9.3f} ps  ours {res['delay_ps']:9.3f} ps  "
            f"max |d arrival| {res['max_arrival_error_ps']:.4f} ps  same path: {res['same_path']}"
        )

    reference = {
        "opensta_commit": OPENSTA_COMMIT,
        "circuits": {
            r["circuit"]: {"delay_ps": r["opensta_delay_ps"], "critical_path": r["opensta_path"]}
            for r in results
        },
    }
    write_result("opensta_reference.json", json.dumps(reference, indent=1) + "\n")
    print(f"wrote {write_result('opensta_validation.md', render(results))}")


def render(results: list[dict]) -> str:
    rows = [
        [
            r["circuit"],
            r["cells"],
            f"{r['opensta_delay_ps']:.3f}",
            f"{r['delay_ps']:.3f}",
            f"{r['delay_error_pct']:.5f}%",
            f"{r['max_arrival_error_ps']:.4f}",
            f"{r['max_slew_error_ps']:.4f}",
            f"{r['max_slack_error_ps']:.4f}",
            f"{'identical' if r['same_path'] else 'differs'} ({r['path_length']} cells)",
            f"{r['opensta_sta_ms']:.1f} / {r['ours_sta_ms']:.1f}",
        ]
        for r in results
    ]
    headers = [
        "Circuit", "Cells", "OpenSTA delay (ps)", "vlsi-sta delay (ps)", "Delay error",
        "Max arrival error (ps)", "Max slew error (ps)", "Max slack error (ps)", "Critical path",
        "STA time (ms), OpenSTA / vlsi-sta",
    ]
    pins = sum(r["pins"] for r in results)
    worst = max(r["max_arrival_error_ps"] for r in results)
    same = sum(r["same_path"] for r in results)
    return "\n".join([
        "# Validation against OpenSTA",
        "",
        "Generated by `python benchmarks/compare_opensta.py`. Each ISCAS-85 circuit is mapped onto",
        "Nangate 45nm X1 cells (typical corner) and timed by both vlsi-sta and",
        f"[OpenSTA](https://github.com/The-OpenROAD-Project/OpenSTA) (commit `{OPENSTA_COMMIT[:7]}`)",
        "under identical constraints: 2 ps input slew, 4 x INV_X1 load on each output, no wire load,",
        "required time = 1.1 x circuit delay.",
        "",
        markdown_table(headers, rows),
        "",
        f"Across {pins:,} cell output pins, every rise and fall arrival time agrees with OpenSTA",
        f"to within {worst:.4f} ps, and the critical path is identical, pin for pin and edge for edge,",
        f"on {same} of {len(results)} circuits. The remaining differences are rounding: OpenSTA",
        "stores times as 32-bit floats and prints them to 6 decimals.",
        "",
        "Errors are maxima over all cell output pins, rise and fall. Slack is compared on pins",
        "that reach an output. STA time is delay calculation plus arrival and required-time",
        "propagation (OpenSTA: the first full timing update, timed inside OpenSTA; vlsi-sta: one",
        "`analyze_mapped` call). OpenSTA is C++; vlsi-sta is pure Python.",
        "",
    ])


if __name__ == "__main__":
    main()
