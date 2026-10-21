"""Technology mapping: turn ``.bench`` gates into instances of real library cells.

Two mapping modes are supported:

``exact``
    Every gate becomes the library cell with the same function and input count
    (``NAND3`` -> ``NAND3_X1``). Gates wider than the library offers are split
    into a tree: the inputs are reduced in groups with ``AND``/``OR``/``XOR``
    cells, and the last stage is a cell of the original type. A 9-input ``AND``
    becomes ``AND3(AND4(a..d), AND4(e..h), i)``.

``shortcut``
    The original course model: every gate uses the 2-input cell of its type and
    gates with n > 2 inputs scale its delay and slew by n/2. Input i drives pin
    ``min(i, 2)`` of the 2-input cell, so extra inputs reuse the second pin's
    arc and capacitance.

Both produce a :class:`MappedNetlist` that :mod:`vlsi_sta.liberty_timing` can
analyse and :func:`write_verilog` can export, e.g. for OpenSTA.
"""

from __future__ import annotations

import re
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path

from .bench import Netlist
from .liberty import LibertyLibrary

MODES = ("exact", "shortcut")

# gate type: (cell family, family used to reduce extra inputs, widest cell)
_FAMILIES = {
    "AND": ("AND", "AND", 4),
    "NAND": ("NAND", "AND", 4),
    "OR": ("OR", "OR", 4),
    "NOR": ("NOR", "OR", 4),
    "XOR": ("XOR", "XOR", 2),
    "XNOR": ("XNOR", "XOR", 2),
}
_SINGLE_INPUT = {"NOT": "INV", "INV": "INV", "BUF": "BUF", "BUFF": "BUF"}
_INVERTING = {"NAND", "NOR", "XNOR", "NOT", "INV"}
_IDENT_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*$")


@dataclass
class Instance:
    name: str
    cell: str
    inputs: list[tuple[str, str]]   # (net, cell pin), in fanin order
    output: str                     # net driven by the output pin
    output_pin: str
    gate: str                       # the .bench gate this instance implements
    scale: float = 1.0              # delay/slew multiplier (shortcut mode only)


@dataclass
class MappedNetlist:
    name: str
    inputs: list[str]
    outputs: list[str]
    instances: dict[str, Instance] = field(default_factory=dict)

    def driver(self) -> dict[str, Instance]:
        return {inst.output: inst for inst in self.instances.values()}

    def topological_order(self) -> list[Instance]:
        """Instances ordered so that each comes after the instances driving its inputs."""
        drivers = self.driver()
        successors: dict[str, list[str]] = {name: [] for name in self.instances}
        in_degree = dict.fromkeys(self.instances, 0)
        for inst in self.instances.values():
            for net, _ in inst.inputs:
                if net in drivers:
                    successors[drivers[net].name].append(inst.name)
                    in_degree[inst.name] += 1

        queue = deque(name for name, degree in in_degree.items() if degree == 0)
        order = []
        while queue:
            name = queue.popleft()
            order.append(self.instances[name])
            for succ in successors[name]:
                in_degree[succ] -= 1
                if in_degree[succ] == 0:
                    queue.append(succ)

        if len(order) != len(self.instances):
            stuck = sorted(name for name, degree in in_degree.items() if degree > 0)
            raise ValueError(f"mapped netlist contains a combinational loop through: {', '.join(stuck)}")
        return order


def map_netlist(
    netlist: Netlist,
    library: LibertyLibrary,
    mode: str = "exact",
    name: str = "top",
    drive: str = "X1",
) -> MappedNetlist:
    """Map every ``.bench`` gate onto ``library`` cells of drive strength ``drive``."""
    if mode not in MODES:
        raise ValueError(f"unknown mapping mode {mode!r}; expected one of {MODES}")
    mapped = MappedNetlist(name, list(netlist.inputs), list(netlist.outputs))
    for gate in netlist.gates.values():
        if mode == "shortcut":
            _map_shortcut(mapped, library, gate.name, gate.type, gate.fanin, drive)
        else:
            _map_exact(mapped, library, gate.name, gate.type, gate.fanin, drive)
    return mapped


def _map_exact(mapped, library, name, gate_type, fanin, drive):
    if len(fanin) == 1 or gate_type in _SINGLE_INPUT:
        _add(mapped, library, name, _single_input_cell(gate_type, drive), fanin, name, name)
        return
    family, reducer, widest = _family(gate_type)
    signals = list(fanin)
    stage = 0
    while len(signals) > widest:
        reduced = []
        for k in range(0, len(signals), widest):
            group = signals[k : k + widest]
            if len(group) == 1:
                reduced.extend(group)
                continue
            net = f"{name}__{stage}_{k // widest}"
            _add(mapped, library, net, f"{reducer}{len(group)}_{drive}", group, net, name)
            reduced.append(net)
        signals = reduced
        stage += 1
    _add(mapped, library, name, f"{family}{len(signals)}_{drive}", signals, name, name)


def _map_shortcut(mapped, library, name, gate_type, fanin, drive):
    if len(fanin) == 1 or gate_type in _SINGLE_INPUT:
        _add(mapped, library, name, _single_input_cell(gate_type, drive), fanin, name, name)
        return
    family = _family(gate_type)[0]
    scale = len(fanin) / 2.0 if len(fanin) > 2 else 1.0
    _add(mapped, library, name, f"{family}2_{drive}", fanin, name, name, scale)


def _add(mapped, library, inst_name, cell_name, fanin, output, gate, scale=1.0):
    cell = library.cell(cell_name)
    pins = cell.input_pins
    if len(pins) < min(len(fanin), 2) or len(cell.output_pins) != 1:
        raise ValueError(f"cell {cell_name!r} does not fit a {len(fanin)}-input gate")
    if scale == 1.0 and len(pins) != len(fanin):
        raise ValueError(f"cell {cell_name!r} has {len(pins)} inputs, gate {gate!r} has {len(fanin)}")
    inputs = [(net, pins[min(k, len(pins) - 1)]) for k, net in enumerate(fanin)]
    mapped.instances[inst_name] = Instance(
        inst_name, cell_name, inputs, output, cell.output_pins[0], gate, scale
    )


def _family(gate_type: str) -> tuple[str, str, int]:
    try:
        return _FAMILIES[gate_type]
    except KeyError:
        raise ValueError(f"no library mapping for gate type {gate_type!r}") from None


def _single_input_cell(gate_type: str, drive: str) -> str:
    # A 1-input AND/OR is a buffer and a 1-input NAND/NOR an inverter.
    base = _SINGLE_INPUT.get(gate_type) or ("INV" if gate_type in _INVERTING else "BUF")
    return f"{base}_{drive}"


def verilog_name(net: str) -> str:
    """A plain Verilog identifier for a ``.bench`` net name (``22`` -> ``N22``)."""
    return net if _IDENT_RE.match(net) else "N" + re.sub(r"\W", "_", net)


def write_verilog(mapped: MappedNetlist, path: str | Path) -> None:
    """Write ``mapped`` as a structural Verilog module, e.g. for OpenSTA."""
    nets = [*mapped.inputs, *(inst.output for inst in mapped.instances.values())]
    names = {net: verilog_name(net) for net in dict.fromkeys([*nets, *mapped.outputs])}
    if len(set(names.values())) != len(names):
        raise ValueError("net names collide after conversion to Verilog identifiers")

    # A primary output that is also a primary input needs its own port name.
    inputs = set(mapped.inputs)
    out_ports = {net: names[net] + ("_po" if net in inputs else "") for net in mapped.outputs}
    ports = [names[n] for n in mapped.inputs] + list(dict.fromkeys(out_ports.values()))
    wires = [names[i.output] for i in mapped.instances.values() if i.output not in out_ports]

    lines = [f"module {mapped.name} ({', '.join(ports)});"]
    lines += [f"  input {names[n]};" for n in mapped.inputs]
    lines += [f"  output {p};" for p in dict.fromkeys(out_ports.values())]
    lines += [f"  wire {w};" for w in wires]
    lines += [
        f"  assign {out_ports[net]} = {names[net]};" for net in dict.fromkeys(mapped.outputs) if net in inputs
    ]
    for inst in mapped.instances.values():
        conns = [f".{pin}({names[net]})" for net, pin in inst.inputs]
        conns.append(f".{inst.output_pin}({names[inst.output]})")
        lines.append(f"  {inst.cell} U_{verilog_name(inst.name)} ({', '.join(conns)});")
    lines.append("endmodule")

    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text("\n".join(lines) + "\n", encoding="utf-8")
