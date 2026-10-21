"""Measure the error of the n/2 scaling shortcut against real 3- and 4-input cells.

The original timing model has only 2-input cells, so an n-input gate reuses
the 2-input cell with its delay and output slew multiplied by n/2. With the
Nangate 45nm library, which has real NAND3/4, NOR3/4, AND3/4 and OR3/4 cells,
the error of that shortcut can be measured at three levels:

1. **Cell level**: (n/2) x the 2-input arc vs the real n-input arc over the
   full 7x7 characterisation grid (input slew x output load).
2. **In circuit**: the same comparison at the slews and loads that each 3- and
   4-input gate actually sees in the ISCAS-85 circuits.
3. **Circuit level**: circuit delay and critical path with every gate mapped
   via the shortcut vs mapped onto real cells (the mapping validated against
   OpenSTA in compare_opensta.py). Gates wider than 4 inputs, which the library
   doesn't have, become trees of real cells in the exact mapping.

Usage::

    python benchmarks/shortcut_error.py
"""

from __future__ import annotations

import re
import statistics

from common import ISCAS85, bench_path, fetch_nangate, markdown_table, write_result

from vlsi_sta.bench import parse_bench
from vlsi_sta.liberty import LibertyLibrary, TimingArc, parse_liberty
from vlsi_sta.liberty_timing import FALL, RISE, analyze_mapped
from vlsi_sta.techmap import map_netlist

FAMILIES = ("NAND", "NOR", "AND", "OR")
WIDTHS = (3, 4)
# Below this, NLDM delays can be ~0 or negative (slow input, light load), and a
# percentage error is meaningless; such grid points are counted but not scored.
MIN_DELAY_NS = 0.005
_CELL_RE = re.compile(r"([A-Z]+?)(\d)_")
_TABLES = {
    "delay": {RISE: "cell_rise", FALL: "cell_fall"},
    "slew": {RISE: "rise_transition", FALL: "fall_transition"},
}


def family_and_width(cell: str) -> tuple[str, int]:
    """``NAND3_X1`` -> ``("NAND", 3)``; cells without an input count give ``("", 0)``."""
    match = _CELL_RE.match(cell)
    return (match.group(1), int(match.group(2))) if match else ("", 0)


def arc_for(library: LibertyLibrary, cell: str, pin: str) -> TimingArc:
    (arc,) = library.cell(cell).arcs_from(pin)
    return arc


def shortcut_pin(cell2: str, library: LibertyLibrary, k: int) -> str:
    """Pin of the 2-input cell that the shortcut uses for input k (0-based)."""
    pins = library.cell(cell2).input_pins
    return pins[min(k, len(pins) - 1)]


def error_pct(shortcut: float, actual: float) -> float:
    return 100.0 * (shortcut - actual) / actual


def summarize(errors: list[float]) -> list[str]:
    return [
        f"{statistics.mean(errors):+.1f}%",
        f"{min(errors):+.1f}%",
        f"{max(errors):+.1f}%",
    ]


def cell_level(library: LibertyLibrary) -> tuple[str, int]:
    rows, skipped = [], 0
    for family in FAMILIES:
        cell2 = f"{family}2_X1"
        for n in WIDTHS:
            cell_n = f"{family}{n}_X1"
            errors = {"delay": [], "slew": []}
            worst_ps = 0.0
            for k, pin in enumerate(library.cell(cell_n).input_pins):
                real = arc_for(library, cell_n, pin)
                base = arc_for(library, cell2, shortcut_pin(cell2, library, k))
                for kind, tables in _TABLES.items():
                    for rf in (RISE, FALL):
                        real_t = getattr(real, tables[rf])
                        base_t = getattr(base, tables[rf])
                        for slew in real_t.index_1:
                            for load in real_t.index_2:
                                actual = real_t.lookup(slew, load, True)
                                shortcut = n / 2 * base_t.lookup(slew, load, True)
                                if kind == "delay":
                                    worst_ps = max(worst_ps, abs(shortcut - actual) * 1000)
                                    if actual < MIN_DELAY_NS:
                                        skipped += 1
                                        continue
                                errors[kind].append(error_pct(shortcut, actual))
            cell = library.cell(cell_n)
            caps_n = [cell.pins[p].capacitance for p in cell.input_pins]
            caps_2 = [
                library.cell(cell2).pins[shortcut_pin(cell2, library, k)].capacitance
                for k in range(n)
            ]
            rows.append([
                cell_n,
                *summarize(errors["delay"]),
                f"{worst_ps:.1f}",
                *summarize(errors["slew"]),
                f"{error_pct(sum(caps_2), sum(caps_n)):+.1f}%",
            ])
    headers = [
        "Real cell", "Delay: mean", "min", "max", "max abs (ps)",
        "Slew: mean", "min", "max", "Total input cap",
    ]
    return markdown_table(headers, rows), skipped


def in_circuit(library: LibertyLibrary, exact_runs: dict) -> str:
    """Shortcut vs real arc delay at the operating points seen in the circuits."""
    errors: dict[str, list[float]] = {}
    for mapped, report in exact_runs.values():
        for inst in mapped.instances.values():
            family, n = family_and_width(inst.cell)
            # Skip tree cells built for >4-input gates; they have no shortcut equivalent.
            if n not in WIDTHS or family not in FAMILIES or inst.name != inst.gate:
                continue
            cell2 = f"{family}2_X1"
            for k, (net, pin) in enumerate(inst.inputs):
                real = arc_for(library, inst.cell, pin)
                base = arc_for(library, cell2, shortcut_pin(cell2, library, k))
                for out_rf in (RISE, FALL):
                    in_rf = out_rf if real.sense == "positive_unate" else 1 - out_rf
                    point = (report.slew[net][in_rf], report.load[inst.output][out_rf], True)
                    table = _TABLES["delay"][out_rf]
                    errors.setdefault(inst.cell, []).append(error_pct(
                        n / 2 * getattr(base, table).lookup(*point),
                        getattr(real, table).lookup(*point),
                    ))
    rows = []
    for cell in sorted(errors, key=lambda c: (FAMILIES.index(family_and_width(c)[0]), c)):
        e = errors[cell]
        rows.append([cell, len(e), *summarize(e)])
    return markdown_table(["Real cell", "Arcs", "Delay: mean", "min", "max"], rows)


def bench_gates(mapped, path) -> list[str]:
    """Critical path as a list of .bench gate names (tree cells fold into their gate)."""
    drivers = mapped.driver()
    gates = []
    for point in path:
        name = drivers[point.net].gate if point.net in drivers else point.net
        if not gates or gates[-1] != name:
            gates.append(name)
    return gates


def circuit_level(library: LibertyLibrary) -> tuple[str, dict]:
    rows, exact_runs = [], {}
    for circuit in ISCAS85:
        netlist = parse_bench(bench_path(circuit))
        exact = map_netlist(netlist, library, "exact", circuit)
        short = map_netlist(netlist, library, "shortcut", circuit)
        exact_report = analyze_mapped(exact, library)
        short_report = analyze_mapped(short, library)
        exact_runs[circuit] = (exact, exact_report)

        widths = [len(g.fanin) for g in netlist.gates.values()]
        exact_path = bench_gates(exact, exact_report.critical_path)
        short_path = bench_gates(short, short_report.critical_path)
        overlap = len(set(exact_path) & set(short_path)) / len(set(exact_path) | set(short_path))
        err = error_pct(short_report.circuit_delay, exact_report.circuit_delay)
        rows.append([
            circuit,
            sum(w in WIDTHS for w in widths),
            sum(w > 4 for w in widths),
            f"{exact_report.circuit_delay * 1000:.1f}",
            f"{short_report.circuit_delay * 1000:.1f}",
            f"{err:+.1f}%",
            "yes" if exact_path == short_path else "no",
            f"{100 * overlap:.0f}%",
        ])
        print(f"{circuit:6} exact {exact_report.circuit_delay * 1000:8.1f} ps  shortcut "
              f"{short_report.circuit_delay * 1000:8.1f} ps  {err:+6.1f}%")
    headers = [
        "Circuit", "3-4 input gates", ">4 input gates", "Real cells (ps)", "n/2 shortcut (ps)",
        "Delay error", "Same critical path", "Path overlap",
    ]
    return markdown_table(headers, rows), exact_runs


def main() -> None:
    library = parse_liberty(fetch_nangate())
    circuit_table, exact_runs = circuit_level(library)
    cell_table, skipped = cell_level(library)
    in_circuit_table = in_circuit(library, exact_runs)

    text = "\n".join([
        "# Error of the n/2 scaling shortcut",
        "",
        "Generated by `python benchmarks/shortcut_error.py` with the Nangate 45nm typical library.",
        "The shortcut models an n-input gate as the 2-input cell of the same type with its delay",
        "and output slew multiplied by n/2. Input k drives pin `min(k, 2)` of the 2-input cell,",
        "so inputs 3 and 4 reuse pin A2's arc and capacitance. Errors are",
        "(shortcut - real) / real; positive means the shortcut is pessimistic.",
        "",
        "## 1. Cell level: full characterisation grid",
        "",
        "Every input pin, rise and fall, at all 49 (input slew, output load) points of the table.",
        f"Delay percentages leave out the {skipped} grid points where the real delay is below",
        f"{MIN_DELAY_NS * 1000:.0f} ps. At very slow input slews and light loads, NOR fall delays",
        "drop to near zero or below, which makes a relative error meaningless. Those points",
        "are still included in the absolute (ps) column.",
        "",
        cell_table,
        "",
        "## 2. In circuit: operating points seen in ISCAS-85",
        "",
        "Every arc of every 3- and 4-input gate in the 10 circuits, evaluated at the input slew",
        "and output load that the gate actually sees (from the exact mapping).",
        "",
        in_circuit_table,
        "",
        "## 3. Circuit level",
        "",
        "Delay of each circuit with every gate mapped via the shortcut vs onto real cells.",
        "Gates wider than 4 inputs are scaled by n/2 in the shortcut and become trees of",
        "real cells in the exact mapping. Path overlap is the Jaccard overlap of the `.bench`",
        "gates on the two critical paths.",
        "",
        circuit_table,
        "",
    ])
    print(f"wrote {write_result('shortcut_error.md', text)}")


if __name__ == "__main__":
    main()
