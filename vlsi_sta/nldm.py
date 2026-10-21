"""Parser for the NLDM (non-linear delay model) subset of Liberty ``.lib`` files.

For every ``cell (...)`` group it reads the input pin ``capacitance`` and the
``cell_delay`` and ``output_slew`` tables, each indexed by input slew
(``index_1``, ns) and output load capacitance (``index_2``, fF).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from .interpolation import bilinear_interpolate

_CELL_RE = re.compile(r"\bcell\s*\(")
_QUOTED_RE = re.compile(r'"([^"]*)"')


@dataclass
class LookupTable:
    index_1: list[float]        # input slew (ns)
    index_2: list[float]        # load capacitance (fF)
    values: list[list[float]]   # values[i][j] at (index_1[i], index_2[j])

    def lookup(self, input_slew: float, load_cap: float, extrapolate: bool = False) -> float:
        return bilinear_interpolate(
            input_slew, load_cap, self.index_1, self.index_2, self.values, extrapolate
        )


@dataclass
class Cell:
    name: str
    capacitance: float   # input pin capacitance (fF)
    delay: LookupTable
    slew: LookupTable


def parse_nldm(path: str | Path) -> dict[str, Cell]:
    """Read a Liberty file and return its cells keyed by name, in file order."""
    with open(path, encoding="utf-8") as f:
        text = f.read()

    cells = {}
    for block in _CELL_RE.split(text)[1:]:
        end_paren = block.find(")")
        if end_paren == -1:
            continue
        name = block[:end_paren].strip().strip('"')
        cells[name] = Cell(
            name=name,
            capacitance=_parse_capacitance(block),
            delay=_parse_table(block, "cell_delay"),
            slew=_parse_table(block, "output_slew"),
        )
    return cells


def _parse_capacitance(block: str) -> float:
    pos = block.find("capacitance")
    if pos == -1:
        return 0.0
    colon = block.find(":", pos)
    semicolon = block.find(";", colon)
    if colon == -1 or semicolon == -1:
        return 0.0
    return float(block[colon + 1 : semicolon])


def _parse_table(block: str, keyword: str) -> LookupTable:
    table = LookupTable([], [], [])
    pos = block.find(keyword)
    if pos == -1:
        return table
    start = block.find("{", pos)
    end = block.find("}", start)
    if start == -1 or end == -1:
        return table

    body = block[start + 1 : end]
    table.index_1 = _parse_index(body, "index_1")
    table.index_2 = _parse_index(body, "index_2")

    values_pos = body.find("values")
    if values_pos != -1:
        paren_open = body.find("(", values_pos)
        paren_close = body.find(")", paren_open)
        if paren_open != -1 and paren_close != -1:
            rows = _QUOTED_RE.findall(body[paren_open + 1 : paren_close])
            table.values = [_parse_floats(row) for row in rows]
    return table


def _parse_index(body: str, keyword: str) -> list[float]:
    pos = body.find(keyword)
    if pos == -1:
        return []
    paren_open = body.find("(", pos)
    quote_start = body.find('"', paren_open)
    quote_end = body.find('"', quote_start + 1)
    if quote_start == -1 or quote_end == -1:
        return []
    return _parse_floats(body[quote_start + 1 : quote_end])


def _parse_floats(text: str) -> list[float]:
    return [float(x) for x in text.split(",") if x.strip()]
