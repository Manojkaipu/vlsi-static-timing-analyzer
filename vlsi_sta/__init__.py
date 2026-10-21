"""Static timing analysis for ISCAS .bench circuits using NLDM lookup tables."""

from .bench import Gate, Netlist, parse_bench
from .nldm import Cell, LookupTable, parse_nldm
from .timing import TimingReport, analyze

__all__ = [
    "Cell",
    "Gate",
    "LookupTable",
    "Netlist",
    "TimingReport",
    "analyze",
    "parse_bench",
    "parse_nldm",
]

__version__ = "0.1.0"
