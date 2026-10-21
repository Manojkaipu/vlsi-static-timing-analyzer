"""Plain-text report writers."""

from __future__ import annotations

from collections import Counter
from pathlib import Path

from .bench import Netlist
from .nldm import Cell
from .timing import TimingReport

_RULE = "------------------------------------------------"


def write_circuit_details(netlist: Netlist, path: str | Path) -> None:
    """Gate counts plus the fanin and fanout of every gate."""
    outputs = set(netlist.outputs)
    fanout = netlist.fanout_map()
    lines = [
        f"{len(netlist.inputs)} primary inputs",
        f"{len(netlist.outputs)} primary outputs",
    ]
    for gate_type, count in Counter(g.type for g in netlist.gates.values()).items():
        lines.append(f"{count} {gate_type} gates")

    lines += ["", "Fanin..."]
    for name, gate in netlist.gates.items():
        lines.append(f"{netlist.label(name)}: " + ", ".join(netlist.label(n) for n in gate.fanin))

    lines += ["", "Fanout..."]
    for name in netlist.gates:
        targets = [netlist.label(n) for n in fanout[name]]
        if name in outputs:
            targets.append(f"OUTPUT-{name}")
        lines.append(f"{netlist.label(name)}: " + ", ".join(targets))

    _write(path, "\n".join(lines) + "\n")


def write_lut(library: dict[str, Cell], path: str | Path, kind: str) -> None:
    """Dump every cell's ``"delay"`` or ``"slew"`` table."""
    lines = [_RULE]
    for cell in library.values():
        table = cell.delay if kind == "delay" else cell.slew
        lines += [
            f"cell: {cell.name}",
            "input slews: " + ",".join(str(x) for x in table.index_1),
            "load cap: " + ",".join(str(x) for x in table.index_2),
            "",
            f"{kind}s: ",
            ";\n".join(" ".join(str(v) for v in row) for row in table.values) + ";",
            "",
        ]
    _write(path, "\n".join(lines) + "\n" + _RULE)


def critical_path_labels(netlist: Netlist, report: TimingReport) -> list[str]:
    labels = [netlist.label(net) for net in report.critical_path]
    if report.critical_path:
        labels.append(f"OUTPUT-{report.critical_path[-1]}")
    return labels


def write_timing_report(netlist: Netlist, report: TimingReport, path: str | Path) -> None:
    """Circuit delay, per-node slack and the critical path, all in ps."""
    lines = [f"Circuit delay: {report.circuit_delay * 1000:.5f}ps", "", "Gate slacks:"]
    for net in netlist.inputs:
        lines.append(f"INPUT-{net}: {report.slack[net] * 1000:.5f} ps")
    for net in netlist.outputs:
        lines.append(f"OUTPUT-{net}: {report.slack[net] * 1000:.5f} ps")
    for name in netlist.gates:
        lines.append(f"{netlist.label(name)}: {report.slack[name] * 1000:.5f} ps")
    lines += ["", "Critical path:", ", ".join(critical_path_labels(netlist, report))]
    _write(path, "\n".join(lines) + "\n")


def _write(path: str | Path, text: str) -> None:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)
