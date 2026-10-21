"""Command-line interface: ``python -m vlsi_sta {netlist,lut,analyze} ...``."""

from __future__ import annotations

import argparse
from pathlib import Path

from .bench import parse_bench
from .nldm import parse_nldm
from .reports import critical_path_labels, write_circuit_details, write_lut, write_timing_report
from .timing import analyze


def _cmd_netlist(args: argparse.Namespace) -> None:
    netlist = parse_bench(args.bench)
    write_circuit_details(netlist, args.output)
    print(f"{len(netlist.inputs)} inputs, {len(netlist.outputs)} outputs, {len(netlist.gates)} gates")
    print(f"Circuit details written to {args.output}")


def _cmd_lut(args: argparse.Namespace) -> None:
    library = parse_nldm(args.library)
    kinds = [k for k, wanted in (("delay", args.delays), ("slew", args.slews)) if wanted]
    for kind in kinds or ["delay", "slew"]:
        path = args.out_dir / f"{kind}_LUT.txt"
        write_lut(library, path, kind)
        print(f"{kind.capitalize()} LUT for {len(library)} cells written to {path}")


def _cmd_analyze(args: argparse.Namespace) -> None:
    netlist = parse_bench(args.bench)
    report = analyze(netlist, parse_nldm(args.library))
    write_timing_report(netlist, report, args.output)
    print(f"Circuit delay: {report.circuit_delay * 1000:.3f} ps")
    print("Critical path: " + " -> ".join(critical_path_labels(netlist, report)))
    print(f"Full report written to {args.output}")


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        prog="vlsi-sta",
        description="Static timing analysis for ISCAS .bench circuits using NLDM lookup tables.",
    )
    commands = parser.add_subparsers(dest="command", required=True)

    p = commands.add_parser("netlist", help="summarise a .bench netlist: gate counts, fanin, fanout")
    p.add_argument("bench", type=Path, help=".bench netlist file")
    p.add_argument("-o", "--output", type=Path, default=Path("ckt_details.txt"))
    p.set_defaults(func=_cmd_netlist)

    p = commands.add_parser("lut", help="dump the delay and/or slew tables of an NLDM library")
    p.add_argument("library", type=Path, help="Liberty (.lib) file with NLDM tables")
    p.add_argument("--delays", action="store_true", help="write delay_LUT.txt")
    p.add_argument("--slews", action="store_true", help="write slew_LUT.txt")
    p.add_argument("--out-dir", type=Path, default=Path("."), help="output directory (default: .)")
    p.set_defaults(func=_cmd_lut)

    p = commands.add_parser("analyze", help="run STA: circuit delay, gate slacks and critical path")
    p.add_argument("bench", type=Path, help=".bench netlist file")
    p.add_argument("library", type=Path, help="Liberty (.lib) file with NLDM tables")
    p.add_argument("-o", "--output", type=Path, default=Path("ckt_traversal.txt"))
    p.set_defaults(func=_cmd_analyze)

    args = parser.parse_args(argv)
    try:
        args.func(args)
    except (OSError, ValueError) as exc:
        parser.exit(1, f"error: {exc}\n")
