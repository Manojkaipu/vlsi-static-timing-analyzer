"""Parser for standard Liberty (``.lib``) cell libraries such as Nangate 45nm.

Unlike :mod:`vlsi_sta.nldm`, which reads the simplified one-table-per-cell
format used by the course examples, this module reads real Liberty:

* a generic group/attribute grammar (``name (args) { ... }``, ``name : value;``,
  ``name (args);``), so unknown groups are parsed and ignored safely;
* per-pin ``capacitance`` / ``rise_capacitance`` / ``fall_capacitance``;
* per-arc ``timing()`` groups with ``related_pin``, ``timing_sense``, ``when``
  and the ``cell_rise``, ``cell_fall``, ``rise_transition`` and
  ``fall_transition`` NLDM tables;
* ``lu_table_template`` axes, variable order and the library time and
  capacitance units.

All tables are normalised to (input slew in ns) x (output load in fF), whatever
the library's units or template variable order. ``.lib.gz`` files are read
transparently.
"""

from __future__ import annotations

import gzip
import re
from dataclasses import dataclass, field
from pathlib import Path

from .nldm import LookupTable

_COMMENT_RE = re.compile(r"/\*.*?\*/|\\\r?\n", re.S)
_TOKEN_RE = re.compile(r'"[^"]*"|[{}();:,]|[^\s{}();:,"]+')
_UNIT_RE = re.compile(r"([0-9.]+)\s*([a-zA-Z]+)")

_TIME_TO_NS = {"s": 1e9, "ms": 1e6, "us": 1e3, "ns": 1.0, "ps": 1e-3, "fs": 1e-6}
_CAP_TO_FF = {"f": 1e15, "pf": 1e3, "ff": 1.0, "nf": 1e6, "uf": 1e9}

_SLEW_VARIABLES = {"input_net_transition", "input_transition_time"}
_LOAD_VARIABLES = {"total_output_net_capacitance", "output_net_capacitance"}
_COMBINATIONAL = {"combinational", "combinational_rise", "combinational_fall"}


@dataclass
class TimingArc:
    from_pin: str
    to_pin: str
    sense: str                        # positive_unate | negative_unate | non_unate
    when: str                         # condition, "" if unconditional
    cell_rise: LookupTable | None
    cell_fall: LookupTable | None
    rise_transition: LookupTable | None
    fall_transition: LookupTable | None


@dataclass
class LibertyPin:
    name: str
    direction: str                    # input | output | inout | internal
    capacitance: float = 0.0          # fF
    rise_capacitance: float = 0.0     # fF
    fall_capacitance: float = 0.0     # fF
    function: str = ""


@dataclass
class LibertyCell:
    name: str
    pins: dict[str, LibertyPin] = field(default_factory=dict)  # in file order
    arcs: list[TimingArc] = field(default_factory=list)        # combinational arcs only

    @property
    def input_pins(self) -> list[str]:
        return [p.name for p in self.pins.values() if p.direction == "input"]

    @property
    def output_pins(self) -> list[str]:
        return [p.name for p in self.pins.values() if p.direction == "output"]

    def arcs_from(self, pin: str) -> list[TimingArc]:
        return [arc for arc in self.arcs if arc.from_pin == pin]


@dataclass
class LibertyLibrary:
    name: str
    cells: dict[str, LibertyCell]

    def cell(self, name: str) -> LibertyCell:
        try:
            return self.cells[name]
        except KeyError:
            raise ValueError(f"cell library {self.name!r} has no {name!r} cell") from None


@dataclass
class _Group:
    kind: str
    args: list[str]
    attrs: dict[str, str] = field(default_factory=dict)
    complex_attrs: dict[str, list[str]] = field(default_factory=dict)
    groups: list[_Group] = field(default_factory=list)

    def subgroups(self, kind: str) -> list[_Group]:
        return [g for g in self.groups if g.kind == kind]


def is_liberty_file(path: str | Path) -> bool:
    """True if ``path`` looks like standard Liberty (``pin`` and ``timing`` groups)."""
    text = _read_text(path)
    return bool(re.search(r"\btiming\s*\(", text)) and bool(re.search(r"\bpin\s*\(", text))


def parse_liberty(path: str | Path) -> LibertyLibrary:
    """Read a Liberty file and return its cells with pins and combinational timing arcs."""
    root = _parse_groups(_read_text(path), path)
    library = next((g for g in root if g.kind == "library"), None)
    if library is None:
        raise ValueError(f"{path}: no library group found")

    time_scale = _time_scale(library.attrs.get("time_unit", "1ns"))
    cap_scale = _cap_scale(library.complex_attrs.get("capacitive_load_unit", ["1", "ff"]))
    templates = {g.args[0]: g for g in library.subgroups("lu_table_template") if g.args}

    cells = {}
    for group in library.subgroups("cell"):
        cell = LibertyCell(group.args[0])
        for pin_group in group.subgroups("pin"):
            for pin_name in pin_group.args:
                cell.pins[pin_name] = _build_pin(pin_name, pin_group, cap_scale)
            for timing in pin_group.subgroups("timing"):
                if timing.attrs.get("timing_type", "combinational") not in _COMBINATIONAL:
                    continue
                for to_pin in pin_group.args:
                    for from_pin in timing.attrs.get("related_pin", "").split():
                        cell.arcs.append(
                            _build_arc(from_pin, to_pin, timing, templates, time_scale, cap_scale)
                        )
        cells[cell.name] = cell
    return LibertyLibrary(library.args[0] if library.args else "", cells)


def _read_text(path: str | Path) -> str:
    opener = gzip.open if str(path).endswith(".gz") else open
    with opener(path, "rt", encoding="utf-8") as f:
        return f.read()


def _parse_groups(text: str, path: str | Path) -> list[_Group]:
    tokens = _TOKEN_RE.findall(_COMMENT_RE.sub(" ", text))
    top = _Group("", [])
    stack = [top]
    i, n = 0, len(tokens)
    while i < n:
        tok = tokens[i]
        if tok == "}":
            if len(stack) == 1:
                raise ValueError(f"{path}: unbalanced '}}'")
            stack.pop()
            i += 1
        elif tok == ";":
            i += 1
        elif i + 1 < n and tokens[i + 1] == ":":
            j = i + 2
            while j < n and tokens[j] not in (";", "}"):
                j += 1
            stack[-1].attrs[tok] = " ".join(_unquote(t) for t in tokens[i + 2 : j])
            i = j
        elif i + 1 < n and tokens[i + 1] == "(":
            j = tokens.index(")", i + 2)
            args = [_unquote(t) for t in tokens[i + 2 : j] if t != ","]
            if j + 1 < n and tokens[j + 1] == "{":
                group = _Group(tok, args)
                stack[-1].groups.append(group)
                stack.append(group)
                i = j + 2
            else:
                stack[-1].complex_attrs[tok] = args
                i = j + 1
        else:
            raise ValueError(f"{path}: unexpected token {tok!r} in Liberty file")
    if len(stack) != 1:
        raise ValueError(f"{path}: unterminated group {stack[-1].kind!r}")
    return top.groups


def _unquote(token: str) -> str:
    return token[1:-1] if token.startswith('"') else token


def _time_scale(unit: str) -> float:
    match = _UNIT_RE.fullmatch(unit.strip())
    if not match or match.group(2).lower() not in _TIME_TO_NS:
        raise ValueError(f"unsupported Liberty time_unit {unit!r}")
    return float(match.group(1)) * _TIME_TO_NS[match.group(2).lower()]


def _cap_scale(args: list[str]) -> float:
    if len(args) != 2 or args[1].lower() not in _CAP_TO_FF:
        raise ValueError(f"unsupported Liberty capacitive_load_unit {args!r}")
    return float(args[0]) * _CAP_TO_FF[args[1].lower()]


def _build_pin(name: str, group: _Group, cap_scale: float) -> LibertyPin:
    cap = group.attrs.get("capacitance", "0")
    return LibertyPin(
        name=name,
        direction=group.attrs.get("direction", ""),
        capacitance=float(cap) * cap_scale,
        rise_capacitance=float(group.attrs.get("rise_capacitance", cap)) * cap_scale,
        fall_capacitance=float(group.attrs.get("fall_capacitance", cap)) * cap_scale,
        function=group.attrs.get("function", ""),
    )


def _build_arc(from_pin, to_pin, timing, templates, time_scale, cap_scale) -> TimingArc:
    tables = {}
    for kind in ("cell_rise", "cell_fall", "rise_transition", "fall_transition"):
        groups = timing.subgroups(kind)
        tables[kind] = (
            _build_table(groups[0], templates, time_scale, cap_scale) if groups else None
        )
    return TimingArc(
        from_pin=from_pin,
        to_pin=to_pin,
        sense=timing.attrs.get("timing_sense", "non_unate"),
        when=timing.attrs.get("when", ""),
        **tables,
    )


def _build_table(group: _Group, templates, time_scale, cap_scale) -> LookupTable:
    values = [_floats(row) for row in group.complex_attrs.get("values", [])]
    template = templates.get(group.args[0]) if group.args else None
    if template is None:
        # "scalar" or an unknown template: a constant table.
        return LookupTable([0.0], [0.0], [[values[0][0] * time_scale]])

    variables = [template.attrs.get(f"variable_{k}", "") for k in (1, 2)]
    axes = []
    for k in (1, 2):
        key = f"index_{k}"
        raw = group.complex_attrs.get(key) or template.complex_attrs.get(key)
        axes.append(_floats(raw[0]) if raw else [])

    if not variables[1]:
        # 1-D table: expand to 2-D with a single point on the missing axis.
        if variables[0] in _LOAD_VARIABLES:
            variables = ["input_net_transition", variables[0]]
            axes = [[0.0], axes[0]]
        else:
            variables = [variables[0], "total_output_net_capacitance"]
            axes = [axes[0], [0.0]]
            values = [[v] for v in values[0]]
    if variables[0] in _LOAD_VARIABLES and variables[1] in _SLEW_VARIABLES:
        axes.reverse()
        values = [list(col) for col in zip(*values)]
    elif not (variables[0] in _SLEW_VARIABLES and variables[1] in _LOAD_VARIABLES):
        raise ValueError(f"unsupported lu_table_template variables {variables}")

    return LookupTable(
        [x * time_scale for x in axes[0]],
        [x * cap_scale for x in axes[1]],
        [[v * time_scale for v in row] for row in values],
    )


def _floats(text: str) -> list[float]:
    return [float(x) for x in text.replace(",", " ").split()]
