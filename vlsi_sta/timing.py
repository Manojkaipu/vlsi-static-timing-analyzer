"""Static timing analysis: arrival times, required times, slacks and the critical path.

Timing model:

* Every ``.bench`` gate is mapped to a 2-input (or 1-input) library cell. Gates
  with n > 2 inputs reuse the 2-input cell with delay and slew scaled by n/2.
* A gate's load is the input capacitance of every gate it drives, plus four
  inverters' worth of capacitance if it is a primary output.
* Primary inputs arrive at t = 0 with a 2 ps slew. Each gate's arrival time is
  the worst (latest) over its input arcs, and its output slew is taken from the
  arc that produced that worst arrival.
* The required time at every primary output is 1.1 x the circuit delay, and
  slack = required time - arrival time.
"""

from __future__ import annotations

from dataclasses import dataclass

from .bench import Netlist
from .nldm import Cell

INPUT_SLEW_NS = 0.002
PRIMARY_OUTPUT_LOAD_INVERTERS = 4
REQUIRED_TIME_MARGIN = 1.1

# Matched by prefix, so NAND/NOR must come before AND/OR. Anything else
# (e.g. NOT) is modelled as an inverter.
_CELL_BY_PREFIX = (
    ("NAND", "NAND2_X1"),
    ("NOR", "NOR2_X1"),
    ("AND", "AND2_X1"),
    ("OR", "OR2_X1"),
    ("XOR", "XOR2_X1"),
    ("BUF", "BUF_X1"),
    ("INV", "INV_X1"),
)
_DEFAULT_CELL = "INV_X1"


@dataclass
class TimingReport:
    circuit_delay: float              # ns
    arrival: dict[str, float]         # ns, per net
    slew: dict[str, float]            # ns, per net
    required: dict[str, float]        # ns, per net (inf if it reaches no output)
    slack: dict[str, float]           # ns, per net
    critical_path: list[str]          # nets from a primary input to the latest primary output


def cell_for_gate(gate_type: str) -> str:
    """Library cell name used to model a ``.bench`` gate type."""
    for prefix, cell in _CELL_BY_PREFIX:
        if gate_type.startswith(prefix):
            return cell
    return _DEFAULT_CELL


def input_count_scale(n_inputs: int) -> float:
    """Delay/slew multiplier for gates with more inputs than the 2-input library cell."""
    return n_inputs / 2.0 if n_inputs > 2 else 1.0


def analyze(netlist: Netlist, library: dict[str, Cell]) -> TimingReport:
    order = netlist.topological_order()
    fanout = netlist.fanout_map()
    outputs = set(netlist.outputs)
    inverter_cap = _library_cell(library, _DEFAULT_CELL).capacitance

    # Forward pass: arrival times and slews in topological order.
    arrival = dict.fromkeys(netlist.inputs, 0.0)
    slew = dict.fromkeys(netlist.inputs, INPUT_SLEW_NS)
    arc_delay: dict[str, dict[str, float]] = {}
    worst_fanin: dict[str, str] = {}

    for name in order:
        gate = netlist.gates[name]
        load_cap = 0.0
        if name in outputs:
            load_cap += PRIMARY_OUTPUT_LOAD_INVERTERS * inverter_cap
        for driven in fanout[name]:
            load_cap += _library_cell(library, cell_for_gate(netlist.gates[driven].type)).capacitance

        cell = _library_cell(library, cell_for_gate(gate.type))
        scale = input_count_scale(len(gate.fanin))
        delays = {}
        candidates = {}
        for net in gate.fanin:
            delays[net] = cell.delay.lookup(slew[net], load_cap) * scale
            candidates[net] = arrival[net] + delays[net]

        worst = max(candidates, key=candidates.get)
        arrival[name] = candidates[worst]
        slew[name] = cell.slew.lookup(slew[worst], load_cap) * scale
        arc_delay[name] = delays
        worst_fanin[name] = worst

    # Backward pass: required times from the outputs back to the inputs.
    circuit_delay = max((arrival[net] for net in netlist.outputs), default=0.0)
    required = dict.fromkeys([*netlist.inputs, *netlist.gates, *netlist.outputs], float("inf"))
    for net in netlist.outputs:
        required[net] = REQUIRED_TIME_MARGIN * circuit_delay
    for name in reversed(order):
        for net, delay in arc_delay[name].items():
            required[net] = min(required[net], required[name] - delay)
    slack = {net: required[net] - arrival[net] for net in required}

    # Critical path: walk back from the latest output along the worst arcs.
    critical_path = []
    if netlist.outputs:
        net = max(netlist.outputs, key=arrival.__getitem__)
        critical_path.append(net)
        while net in worst_fanin:
            net = worst_fanin[net]
            critical_path.append(net)
        critical_path.reverse()

    return TimingReport(circuit_delay, arrival, slew, required, slack, critical_path)


def _library_cell(library: dict[str, Cell], name: str) -> Cell:
    try:
        return library[name]
    except KeyError:
        raise ValueError(f"cell library has no {name!r} cell") from None
