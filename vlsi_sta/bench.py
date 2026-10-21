"""Parser for ISCAS-85 style ``.bench`` gate-level netlists.

A ``.bench`` file declares primary inputs/outputs and one gate per line::

    INPUT(1)
    OUTPUT(22)
    10 = NAND(1, 3)
"""

from __future__ import annotations

import re
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path

_PORT_RE = re.compile(r"(INPUT|OUTPUT)\s*\(\s*([^()\s]+)\s*\)$", re.IGNORECASE)
_GATE_RE = re.compile(r"([^=\s]+)\s*=\s*(\w+)\s*\((.*)\)$")


@dataclass
class Gate:
    name: str
    type: str          # upper-cased, e.g. "NAND"
    fanin: list[str]   # driving nets, in the order written


@dataclass
class Netlist:
    inputs: list[str] = field(default_factory=list)
    outputs: list[str] = field(default_factory=list)
    gates: dict[str, Gate] = field(default_factory=dict)  # in file order

    def label(self, net: str) -> str:
        """Name used in reports, e.g. ``NAND-10`` for a gate or ``INPUT-1``."""
        gate = self.gates.get(net)
        return f"{gate.type}-{net}" if gate else f"INPUT-{net}"

    def fanout_map(self) -> dict[str, list[str]]:
        """Gates driven by each gate, without duplicates, in netlist order."""
        fanout: dict[str, list[str]] = {name: [] for name in self.gates}
        for gate in self.gates.values():
            for net in dict.fromkeys(gate.fanin):
                if net in fanout:
                    fanout[net].append(gate.name)
        return fanout

    def topological_order(self) -> list[str]:
        """Gate names ordered so that every gate comes after the gates driving it."""
        successors: dict[str, list[str]] = {name: [] for name in self.gates}
        in_degree = dict.fromkeys(self.gates, 0)
        for gate in self.gates.values():
            for net in gate.fanin:
                if net in self.gates:
                    successors[net].append(gate.name)
                    in_degree[gate.name] += 1

        queue = deque(name for name, degree in in_degree.items() if degree == 0)
        order = []
        while queue:
            name = queue.popleft()
            order.append(name)
            for succ in successors[name]:
                in_degree[succ] -= 1
                if in_degree[succ] == 0:
                    queue.append(succ)

        if len(order) != len(self.gates):
            stuck = sorted(name for name, degree in in_degree.items() if degree > 0)
            raise ValueError(f"netlist contains a combinational loop through: {', '.join(stuck)}")
        return order


def parse_bench(path: str | Path) -> Netlist:
    """Read a ``.bench`` file and check that every net it uses is driven."""
    netlist = Netlist()
    with open(path, encoding="utf-8") as f:
        for lineno, raw in enumerate(f, 1):
            line = raw.split("#", 1)[0].strip()
            if not line:
                continue

            port = _PORT_RE.match(line)
            if port:
                kind, net = port.groups()
                (netlist.inputs if kind.upper() == "INPUT" else netlist.outputs).append(net)
                continue

            gate = _GATE_RE.match(line)
            if not gate:
                raise ValueError(f"{path}:{lineno}: cannot parse line: {line!r}")
            name, gate_type, fanin = gate.groups()
            if name in netlist.gates:
                raise ValueError(f"{path}:{lineno}: gate {name!r} is defined twice")
            netlist.gates[name] = Gate(name, gate_type.upper(), [n.strip() for n in fanin.split(",")])

    _check_connectivity(netlist, path)
    return netlist


def _check_connectivity(netlist: Netlist, path: str | Path) -> None:
    driven = set(netlist.inputs) | set(netlist.gates)
    for gate in netlist.gates.values():
        for net in gate.fanin:
            if net not in driven:
                raise ValueError(f"{path}: gate {gate.name!r} reads undriven net {net!r}")
    for net in netlist.outputs:
        if net not in driven:
            raise ValueError(f"{path}: primary output {net!r} is not driven")
