"""Run vlsi_sta on a netlist + library and turn the result into JSON for the UI.

Two engines exist in vlsi_sta, chosen by the library format (as the CLI does):

* standard Liberty (pin/timing groups, e.g. Nangate 45nm): the netlist is mapped
  onto library cells and timed with separate rise/fall arrivals and slews;
* the simplified NLDM format of ``examples/sample.lib``: one cell per gate type,
  single arrival/slew per net.

Both produce the same JSON shape. All times are in picoseconds.
"""

from __future__ import annotations

import math
from pathlib import Path

from vlsi_sta.bench import parse_bench
from vlsi_sta.liberty import is_liberty_file, parse_liberty
from vlsi_sta.liberty_timing import FALL, RISE, analyze_mapped
from vlsi_sta.nldm import parse_nldm
from vlsi_sta.reports import (
    mapped_path_labels,
    critical_path_labels,
    write_mapped_timing_report,
    write_timing_report,
)
from vlsi_sta.techmap import MODES, map_netlist
from vlsi_sta.timing import REQUIRED_TIME_MARGIN, analyze, cell_for_gate, input_count_scale

PS = 1000.0  # vlsi_sta works in ns
NEAR_CRITICAL_COUNT = 10


def _ps(value: float) -> float | None:
    """ns -> ps, rounded; inf (net reaches no output) becomes None for JSON."""
    if value is None or math.isinf(value) or math.isnan(value):
        return None
    return round(value * PS, 4)


def _edge(rf: int) -> str:
    return "rise" if rf == RISE else "fall"


def run_analysis(bench_path: Path, library_path: Path, mapping: str = "exact") -> dict:
    if mapping not in MODES:
        raise ValueError(f"unknown mapping {mapping!r}; expected one of {', '.join(MODES)}")
    netlist = parse_bench(bench_path)
    if is_liberty_file(library_path):
        result = _run_liberty(netlist, bench_path, library_path, mapping)
    else:
        result = _run_nldm(netlist, library_path)
    result["circuit"] = bench_path.stem
    result["summary"]["inputs"] = len(netlist.inputs)
    result["summary"]["outputs"] = len(netlist.outputs)
    result["summary"]["gates"] = len(netlist.gates)
    _add_levels(result)
    return result


def _run_liberty(netlist, bench_path: Path, library_path: Path, mapping: str) -> dict:
    library = parse_liberty(library_path)
    mapped = map_netlist(netlist, library, mapping, name=bench_path.stem)
    report = analyze_mapped(mapped, library)
    drivers = mapped.driver()
    outputs = set(mapped.outputs)

    fanout: dict[str, int] = {net: 0 for net in report.arrival}
    edges = []
    for inst in mapped.instances.values():
        for net, pin in inst.inputs:
            fanout[net] += 1
            edges.append({"source": net, "target": inst.output, "pin": pin})

    nodes = []
    for net in report.arrival:
        inst = drivers.get(net)
        arr, slew, load = report.arrival[net], report.slew[net], report.load[net]
        nodes.append({
            "id": net,
            "cell": inst.cell if inst else "INPUT",
            "gate": inst.gate if inst else None,
            "kind": "input" if inst is None else "gate",
            "is_output": net in outputs,
            "arrival_ps": _ps(max(arr)),
            "arrival_rise_ps": _ps(arr[RISE]),
            "arrival_fall_ps": _ps(arr[FALL]),
            "slew_rise_ps": _ps(slew[RISE]),
            "slew_fall_ps": _ps(slew[FALL]),
            "load_rise_ff": round(load[RISE], 4),
            "load_fall_ff": round(load[FALL], 4),
            "slack_ps": _ps(report.slack[net]),
            "fanout": fanout[net],
        })

    path = []
    prev = None
    for point in report.critical_path:
        inst = drivers.get(point.net)
        arrival = report.arrival[point.net][point.transition]
        in_pin = None
        if inst and prev is not None:
            in_pin = next((pin for net, pin in inst.inputs if net == prev.net), None)
        path.append({
            "net": point.net,
            "cell": inst.cell if inst else "INPUT",
            "gate": inst.gate if inst else None,
            "input_pin": in_pin,
            "output_pin": inst.output_pin if inst else None,
            "transition": _edge(point.transition),
            "arrival_ps": _ps(arrival),
            "incr_ps": _ps(arrival - report.arrival[prev.net][prev.transition]) if prev else 0.0,
            "slew_ps": _ps(report.slew[point.net][point.transition]),
            "load_ff": round(report.load[point.net][point.transition], 4),
            "fanout": fanout[point.net],
            "slack_ps": _ps(report.slack[point.net]),
        })
        prev = point

    text = _report_text(write_mapped_timing_report, mapped, report)
    return {
        "engine": "liberty",
        "library": library.name or library_path.stem,
        "mapping": mapping,
        "summary": {
            "cells": len(mapped.instances),
            "circuit_delay_ps": _ps(report.circuit_delay),
            "required_ps": _ps(REQUIRED_TIME_MARGIN * report.circuit_delay),
            "worst_slack_ps": _min_slack(nodes),
            "critical_path_labels": mapped_path_labels(mapped, report),
        },
        "nodes": nodes,
        "edges": edges,
        "critical_path": path,
        "drive_options": _drive_options(library.cells, path),
        "report_text": text,
    }


def _run_nldm(netlist, library_path: Path) -> dict:
    library = parse_nldm(library_path)
    report = analyze(netlist, library)
    outputs = set(netlist.outputs)

    edges = []
    for gate in netlist.gates.values():
        for net in dict.fromkeys(gate.fanin):
            edges.append({"source": net, "target": gate.name, "pin": None})

    fanout = {net: 0 for net in [*netlist.inputs, *netlist.gates]}
    for edge in edges:
        fanout[edge["source"]] += 1

    nodes = []
    for net in [*netlist.inputs, *netlist.topological_order()]:  # _add_levels needs topo order
        gate = netlist.gates.get(net)
        nodes.append({
            "id": net,
            "cell": cell_for_gate(gate.type) if gate else "INPUT",
            "gate": f"{gate.type}{len(gate.fanin)}" if gate else None,
            "kind": "gate" if gate else "input",
            "is_output": net in outputs,
            "arrival_ps": _ps(report.arrival[net]),
            "slew_ps": _ps(report.slew[net]),
            "slack_ps": _ps(report.slack[net]),
            "fanout": fanout[net],
        })

    path = []
    prev = None
    for net in report.critical_path:
        gate = netlist.gates.get(net)
        path.append({
            "net": net,
            "cell": cell_for_gate(gate.type) if gate else "INPUT",
            "gate": f"{gate.type}{len(gate.fanin)}" if gate else None,
            "scale": input_count_scale(len(gate.fanin)) if gate else None,
            "transition": None,
            "arrival_ps": _ps(report.arrival[net]),
            "incr_ps": _ps(report.arrival[net] - report.arrival[prev]) if prev else 0.0,
            "slew_ps": _ps(report.slew[net]),
            "fanout": fanout[net],
            "slack_ps": _ps(report.slack[net]),
        })
        prev = net

    text = _report_text(write_timing_report, netlist, report)
    return {
        "engine": "nldm",
        "library": library_path.stem,
        "mapping": None,
        "summary": {
            "cells": len(netlist.gates),
            "circuit_delay_ps": _ps(report.circuit_delay),
            "required_ps": _ps(REQUIRED_TIME_MARGIN * report.circuit_delay),
            "worst_slack_ps": _min_slack(nodes),
            "critical_path_labels": critical_path_labels(netlist, report),
        },
        "nodes": nodes,
        "edges": edges,
        "critical_path": path,
        "drive_options": _drive_options(library, path),
        "report_text": text,
    }


def _drive_options(cell_names, path: list[dict]) -> dict[str, list[str]]:
    """For each cell family on the path (e.g. NAND2), the drive strengths the library
    offers (e.g. X1, X2, X4), so the LLM only suggests sizes that exist."""
    families = {st["cell"].rsplit("_", 1)[0] for st in path if st["cell"] != "INPUT"}
    options: dict[str, list[str]] = {}
    for name in cell_names:
        family, _, drive = name.rpartition("_")
        if family in families:
            options.setdefault(family, []).append(drive)
    key = lambda d: (int(d[1:]) if d[1:].isdigit() else 0, d)
    return {f: sorted(ds, key=key) for f, ds in sorted(options.items())}


def _min_slack(nodes: list[dict]) -> float | None:
    slacks = [n["slack_ps"] for n in nodes if n["slack_ps"] is not None]
    return min(slacks) if slacks else None


def _report_text(writer, design, report) -> str:
    """Render vlsi_sta's own plain-text report into a string."""
    import tempfile

    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "report.txt"
        writer(design, report, out)
        return out.read_text(encoding="utf-8")


def _add_levels(result: dict) -> None:
    """Logic depth of every node (inputs at 0) and critical flags, for the graph layout."""
    preds: dict[str, list[str]] = {n["id"]: [] for n in result["nodes"]}
    for edge in result["edges"]:
        preds[edge["target"]].append(edge["source"])
    level: dict[str, int] = {}
    # nodes are already in topological order (inputs first, then gates/instances)
    for node in result["nodes"]:
        level[node["id"]] = 1 + max((level[p] for p in preds[node["id"]]), default=-1)
        node["level"] = level[node["id"]]

    on_path = [stage["net"] for stage in result["critical_path"]]
    path_nets = set(on_path)
    path_pairs = set(zip(on_path, on_path[1:]))
    for node in result["nodes"]:
        node["critical"] = node["id"] in path_nets
    for edge in result["edges"]:
        edge["critical"] = (edge["source"], edge["target"]) in path_pairs
    result["summary"]["depth"] = max(level.values(), default=0)


def explain_report(result: dict) -> str:
    """Compact, LLM-friendly timing report: summary, the critical path stage by
    stage, and the nets closest to critical that are not on it."""
    s = result["summary"]
    liberty = result["engine"] == "liberty"
    lines = [
        f"Design: {result['circuit']}",
        f"Library: {result['library']} ({'standard Liberty, rise/fall NLDM' if liberty else 'simplified NLDM, single-edge'})",
    ]
    if liberty:
        lines.append(f"Technology mapping: {result['mapping']}")
    lines += [
        f"Primary inputs: {s['inputs']}, primary outputs: {s['outputs']}, "
        f".bench gates: {s['gates']}, mapped cells: {s['cells']}, logic depth: {s['depth']}",
        f"Circuit delay (latest primary output arrival): {s['circuit_delay_ps']:.3f} ps",
        f"Required time at every output: {s['required_ps']:.3f} ps (fixed at 1.1 x circuit delay)",
        f"Worst slack: {s['worst_slack_ps']:.3f} ps",
        "",
        "Timing conventions: primary inputs arrive at 0 ps with a 2 ps slew; each primary "
        "output drives a load of four INV_X1 inputs; combinational only, no clocks or wires.",
        "",
        "Critical path, launch to capture:",
    ]
    header = f"{'#':>3} {'net':<18}{'cell':<12}{'pin':<6}{'edge':<6}{'incr ps':>10}{'arrival ps':>12}{'slew ps':>10}"
    header += f"{'load fF':>10}" if liberty else f"{'n/2 scale':>10}"
    header += f"{'fanout':>8}"
    lines.append(header)
    for k, st in enumerate(result["critical_path"]):
        extra = f"{st['load_ff']:>10.3f}" if liberty else f"{(st.get('scale') or 1.0):>10.2f}"
        lines.append(
            f"{k:>3} {st['net']:<18}{st['cell']:<12}{(st.get('input_pin') or '-'):<6}"
            f"{(st['transition'] or '-'):<6}{st['incr_ps']:>10.3f}{st['arrival_ps']:>12.3f}"
            f"{st['slew_ps']:>10.3f}{extra}{st['fanout']:>8}"
        )
    lines.append(f"Path summary: {' -> '.join(s['critical_path_labels'])}")
    if result.get("drive_options"):
        lines += ["", "Drive strengths available in this library for the cell types on the path:"]
        lines += [f"  {family}: {', '.join(drives)}" for family, drives in result["drive_options"].items()]

    path_nets = {st["net"] for st in result["critical_path"]}
    near = sorted(
        (n for n in result["nodes"] if n["id"] not in path_nets and n["slack_ps"] is not None),
        key=lambda n: n["slack_ps"],
    )[:NEAR_CRITICAL_COUNT]
    if near:
        lines += ["", f"Nearest-to-critical nets off the path (lowest slack first, top {len(near)}):"]
        for n in near:
            lines.append(
                f"  {n['id']:<18}{n['cell']:<12} arrival {n['arrival_ps']:.3f} ps, "
                f"slack {n['slack_ps']:.3f} ps, fanout {n['fanout']}"
            )
    return "\n".join(lines)
