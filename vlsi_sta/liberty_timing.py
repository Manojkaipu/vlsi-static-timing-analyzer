"""Rise/fall static timing analysis of a mapped netlist against a Liberty library.

This is the engine used with real libraries such as Nangate 45nm. Compared with
:mod:`vlsi_sta.timing` it models:

* separate rise and fall arrival times and slews on every net;
* the ``timing_sense`` of every arc: a negative-unate arc turns a falling input
  into a rising output, a non-unate arc (e.g. XOR) propagates both; conditional
  arcs (``when``) are all considered, as no case analysis is done;
* per-pin input capacitance, using ``rise_capacitance`` for rising loads and
  ``fall_capacitance`` for falling ones;
* linear extrapolation outside the lookup tables.

Slews are merged the way OpenSTA does it: the slew on a net is the worst
(largest) slew over all arcs driving it, not only the slew of the arc that sets
the latest arrival. Primary inputs, primary output loads and required times use
the same conventions as :mod:`vlsi_sta.timing`.
"""

from __future__ import annotations

from dataclasses import dataclass

from .liberty import LibertyLibrary
from .techmap import MappedNetlist
from .timing import INPUT_SLEW_NS, PRIMARY_OUTPUT_LOAD_INVERTERS, REQUIRED_TIME_MARGIN

RISE, FALL = 0, 1
TRANSITIONS = (RISE, FALL)
_NEG_INF = float("-inf")


@dataclass
class TimingPoint:
    net: str
    transition: int   # RISE or FALL


@dataclass
class LibertyTimingReport:
    circuit_delay: float                      # ns
    arrival: dict[str, list[float]]           # ns, per net, [rise, fall]
    slew: dict[str, list[float]]              # ns, per net, [rise, fall]
    load: dict[str, list[float]]              # fF, per net, [rise, fall]
    required: dict[str, list[float]]          # ns, per net, [rise, fall]
    slack: dict[str, float]                   # ns, per net, worst of rise/fall
    critical_path: list[TimingPoint]          # primary input -> latest primary output


def default_output_load(library: LibertyLibrary, inverter: str = "INV_X1") -> float:
    """Load at each primary output: four inverter inputs, as in the original model."""
    cell = library.cell(inverter)
    return PRIMARY_OUTPUT_LOAD_INVERTERS * cell.pins[cell.input_pins[0]].capacitance


def analyze_mapped(
    mapped: MappedNetlist,
    library: LibertyLibrary,
    input_slew: float = INPUT_SLEW_NS,
    output_load: float | None = None,
) -> LibertyTimingReport:
    if output_load is None:
        output_load = default_output_load(library)
    order = mapped.topological_order()

    # Rise/fall load on every net: the input pins it drives plus the output port load.
    load = {net: [0.0, 0.0] for net in [*mapped.inputs, *(i.output for i in order)]}
    for net in mapped.outputs:
        load[net][RISE] += output_load
        load[net][FALL] += output_load
    for inst in order:
        cell = library.cell(inst.cell)
        for net, pin in inst.inputs:
            load[net][RISE] += cell.pins[pin].rise_capacitance
            load[net][FALL] += cell.pins[pin].fall_capacitance

    # Forward pass: arrival times and merged (worst) slews in topological order.
    arrival = {net: [0.0, 0.0] for net in mapped.inputs}
    slew = {net: [input_slew, input_slew] for net in mapped.inputs}
    worst_pred: dict[tuple[str, int], tuple[str, int]] = {}
    arc_delays = []  # (from net, from transition, to net, to transition, delay)

    for inst in order:
        cell = library.cell(inst.cell)
        out = inst.output
        arrival[out] = [_NEG_INF, _NEG_INF]
        slew[out] = [0.0, 0.0]
        for net, pin in inst.inputs:
            for arc in cell.arcs_from(pin):
                if arc.to_pin != inst.output_pin:
                    continue
                for out_rf, delay_table, slew_table in (
                    (RISE, arc.cell_rise, arc.rise_transition),
                    (FALL, arc.cell_fall, arc.fall_transition),
                ):
                    if delay_table is None:
                        continue
                    for in_rf in _input_transitions(arc.sense, out_rf):
                        args = (slew[net][in_rf], load[out][out_rf], True)
                        delay = delay_table.lookup(*args) * inst.scale
                        arc_delays.append((net, in_rf, out, out_rf, delay))
                        if slew_table is not None:
                            slew[out][out_rf] = max(slew[out][out_rf], slew_table.lookup(*args) * inst.scale)
                        if arrival[net][in_rf] + delay > arrival[out][out_rf]:
                            arrival[out][out_rf] = arrival[net][in_rf] + delay
                            worst_pred[(out, out_rf)] = (net, in_rf)

    # Backward pass: required times from the outputs back to the inputs.
    circuit_delay = max((max(arrival[net]) for net in mapped.outputs), default=0.0)
    required = {net: [float("inf"), float("inf")] for net in arrival}
    for net in mapped.outputs:
        required[net] = [REQUIRED_TIME_MARGIN * circuit_delay] * 2
    for src, src_rf, dst, dst_rf, delay in reversed(arc_delays):
        required[src][src_rf] = min(required[src][src_rf], required[dst][dst_rf] - delay)
    slack = {
        net: min(required[net][rf] - arrival[net][rf] for rf in TRANSITIONS) for net in arrival
    }

    # Critical path: walk back from the latest output transition along the worst arcs.
    critical_path = []
    if mapped.outputs:
        point = max(
            ((net, rf) for net in mapped.outputs for rf in TRANSITIONS),
            key=lambda p: arrival[p[0]][p[1]],
        )
        critical_path.append(TimingPoint(*point))
        while point in worst_pred:
            point = worst_pred[point]
            critical_path.append(TimingPoint(*point))
        critical_path.reverse()

    return LibertyTimingReport(circuit_delay, arrival, slew, load, required, slack, critical_path)


def _input_transitions(sense: str, out_rf: int) -> tuple[int, ...]:
    if sense == "positive_unate":
        return (out_rf,)
    if sense == "negative_unate":
        return (1 - out_rf,)
    return TRANSITIONS
