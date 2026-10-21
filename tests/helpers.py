from pathlib import Path

from vlsi_sta.bench import Gate, Netlist
from vlsi_sta.nldm import Cell, LookupTable

EXAMPLES = Path(__file__).resolve().parent.parent / "examples"
SAMPLE_LIB = EXAMPLES / "sample.lib"


def linear_table(intrinsic, per_slew, per_load):
    """2x2 table for value = intrinsic + per_slew * slew + per_load * load (exact under bilinear)."""
    slews, loads = [0.0, 1.0], [0.0, 10.0]
    values = [[intrinsic + per_slew * s + per_load * c for c in loads] for s in slews]
    return LookupTable(slews, loads, values)


def make_library(**cells):
    """``make_library(INV_X1=(cap, delay_table, slew_table), ...)``."""
    return {name: Cell(name, cap, delay, slew) for name, (cap, delay, slew) in cells.items()}


def make_netlist(inputs, outputs, gates):
    """``gates`` is a list of ``(name, type, [fanin...])``."""
    return Netlist(list(inputs), list(outputs), {n: Gate(n, t, list(f)) for n, t, f in gates})
