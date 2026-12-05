# VLSI Static Timing Analyzer

[![tests](https://github.com/Manojkaipu/vlsi-static-timing-analyzer/actions/workflows/tests.yml/badge.svg)](https://github.com/Manojkaipu/vlsi-static-timing-analyzer/actions/workflows/tests.yml)
![python](https://img.shields.io/badge/python-3.10%2B-blue)
![dependencies](https://img.shields.io/badge/dependencies-none-brightgreen)
[![license](https://img.shields.io/badge/license-MIT-lightgrey)](LICENSE)

A static timing analysis (STA) engine for gate-level combinational circuits, written from
scratch in pure Python. It reads an **ISCAS-85 `.bench` netlist** and a **Liberty NLDM cell
library**, maps the gates onto library cells, and reports the circuit delay, the slack at
every node and the critical path.

With the **Nangate 45nm** open cell library it times the full ISCAS-85 suite and
**matches [OpenSTA](https://github.com/The-OpenROAD-Project/OpenSTA)**, the open-source
industry timer, **to within 0.002 ps on every pin, with an identical critical path on all
10 circuits**.

```console
$ python -m vlsi_sta analyze benchmarks/iscas85/c432.bench .cache/nangate45_typ.lib.gz
Mapped 160 gates onto 168 NangateOpenCellLibrary cells (exact)
Circuit delay: 783.352 ps
Critical path: INPUT-89^ -> INV_X1-146v -> NAND2_X1-177^ -> AND4_X1-199__0_1^ -> AND3_X1-199^ -> ... -> NOR2_X1-421^ -> OUTPUT-421^
Full report written to ckt_traversal.txt
```

## Results

All numbers below are reproducible with the scripts in [`benchmarks/`](benchmarks/).

### 1. Validated against OpenSTA

Each circuit is mapped onto Nangate 45nm X1 cells, written as Verilog, and timed by both
tools under identical constraints. Every rise and fall arrival time, slew and slack on every
cell output pin (13,466 pins in total) is compared.

| Circuit | Cells | OpenSTA delay (ps) | vlsi-sta delay (ps) | Max pin arrival error (ps) | Critical path |
|:---|---:|---:|---:|---:|:---|
| c432  |  168 |  783.352 |  783.352 | 0.0001 | identical (20 cells) |
| c499  |  210 |  635.075 |  635.075 | 0.0001 | identical (11 cells) |
| c880  |  383 |  588.039 |  588.039 | 0.0001 | identical (23 cells) |
| c1355 |  554 |  618.992 |  618.992 | 0.0001 | identical (24 cells) |
| c1908 |  932 |  821.967 |  821.967 | 0.0002 | identical (42 cells) |
| c2670 | 1202 | 1105.628 | 1105.628 | 0.0002 | identical (30 cells) |
| c3540 | 1703 | 1387.898 | 1387.898 | 0.0002 | identical (38 cells) |
| c5315 | 2330 | 1138.660 | 1138.660 | 0.0001 | identical (47 cells) |
| c6288 | 2416 | 3188.077 | 3188.078 | 0.0020 | identical (124 cells) |
| c7552 | 3568 |  926.959 |  926.959 | 0.0001 | identical (23 cells) |

What's left is float rounding: OpenSTA stores times as 32-bit floats. Matching OpenSTA
pin for pin took per-arc rise/fall tables, timing sense (including XOR's conditional arcs),
separate rise/fall pin capacitance, table extrapolation and OpenSTA's worst-slew merging.
The slew-merging rule alone moves pin arrivals by up to 7.6 ps. Full table and method:
[`results/opensta_validation.md`](benchmarks/results/opensta_validation.md) and
[`benchmarks/README.md`](benchmarks/README.md).

### 2. Full ISCAS-85 suite

Runtime of `.bench` parsing, technology mapping and rise/fall STA with Nangate 45nm
(fastest of 5 runs, Python 3.11 on a Windows laptop). The Liberty file takes about 0.2 s to
parse, once.

| Circuit | Gates | Cells | Critical path (cells) | Delay (ps) | Runtime (ms) |
|:---|---:|---:|---:|---:|---:|
| c432  |  160 |  168 |  20 |  783.4 |  2.8 |
| c499  |  202 |  210 |  11 |  635.1 |  4.4 |
| c880  |  383 |  383 |  23 |  588.0 |  5.8 |
| c1355 |  546 |  554 |  24 |  619.0 |  8.7 |
| c1908 |  880 |  932 |  42 |  822.0 | 13.2 |
| c2670 | 1193 | 1202 |  30 | 1105.6 | 18.9 |
| c3540 | 1669 | 1703 |  38 | 1387.9 | 25.9 |
| c5315 | 2307 | 2330 |  47 | 1138.7 | 38.8 |
| c6288 | 2416 | 2416 | 124 | 3188.1 | 43.8 |
| c7552 | 3512 | 3568 |  23 |  927.0 | 56.2 |

Runtime grows linearly with circuit size. The STA step itself processes about 55-90k cells
per second. On the same netlists, OpenSTA's C++ timing update is about 1.4-3.3x faster than
this pure-Python engine.
Full table: [`results/iscas85_runtime.md`](benchmarks/results/iscas85_runtime.md).

### 3. Cost of the n/2 shortcut

The original model only has 2-input cells, so an n-input gate reuses the 2-input cell with
delay and slew scaled by n/2. With real NAND3/4, NOR3/4, AND3/4 and OR3/4 cells to compare
against, the shortcut turns out to be consistently pessimistic:

- **Per gate**, at the slews and loads seen in the circuits, the shortcut overestimates
  3-input gate delay by 18-25% on average and 4-input gate delay by 31-44%, with individual
  arcs off by as much as +89% or -25%.
- **Per circuit**, the delay comes out up to 50% too high (c432, where 9-input ANDs get a
  4.5x multiplier instead of becoming a 2-level tree), and the **critical path is wrong in
  9 of 10 circuits**. In c7552 only 13% of the gates on the two paths are shared. c6288,
  which has only 2-input gates, is the control: 0% error.

| Circuit | Real cells (ps) | n/2 shortcut (ps) | Delay error | Same critical path |
|:---|---:|---:|---:|:---:|
| c432  |  783.4 | 1177.7 | +50.3% | no |
| c499  |  635.1 |  719.3 | +13.3% | no |
| c880  |  588.0 |  650.7 | +10.7% | no |
| c1355 |  619.0 |  703.0 | +13.6% | no |
| c1908 |  822.0 |  961.4 | +17.0% | no |
| c2670 | 1105.6 | 1157.2 |  +4.7% | no |
| c3540 | 1387.9 | 1417.0 |  +2.1% | no |
| c5315 | 1138.7 | 1153.1 |  +1.3% | no |
| c6288 | 3188.1 | 3188.1 |  +0.0% | yes |
| c7552 |  927.0 |  981.2 |  +5.9% | no |

Cell-level errors over the whole characterisation grid, per-cell in-circuit errors and
path overlap: [`results/shortcut_error.md`](benchmarks/results/shortcut_error.md).

## Features

- **Netlist parser** for ISCAS `.bench` files. It builds the fanin/fanout graph and reports
  undriven nets, duplicate gates and combinational loops with file and line information.
- **Liberty parser** for real libraries such as Nangate 45nm (`.lib` or `.lib.gz`): a
  generic group/attribute grammar, per-pin rise/fall capacitance, per-arc `cell_rise`,
  `cell_fall`, `rise_transition` and `fall_transition` tables, `timing_sense`, `when`
  conditions, `lu_table_template` axes and library units.
- **Technology mapping** of `.bench` gates onto library cells. Gates wider than the library
  supports become trees (`AND9` → `AND3(AND4, AND4, x)`). The original n/2 shortcut is
  kept as an alternative mode for comparison. Mapped netlists export as structural
  **Verilog** for other tools.
- **Rise/fall STA**: unate-aware propagation of arrival times and slews, worst-slew merging,
  bilinear interpolation with linear extrapolation, required times, per-node slack and
  critical-path extraction with edges.
- The **original single-table engine** and simplified NLDM format of the course project
  still work unchanged, with byte-for-byte regression tests.
- Runs in **O(V + E)** with no third-party dependencies, plus a unit-test suite and CI.

## How it works

```mermaid
flowchart LR
    B[".bench netlist"] --> P1["bench parser"] --> M["technology mapping<br/>exact or n/2 shortcut"]
    L[".lib Liberty library"] --> P2["Liberty parser"] --> T["per-arc rise/fall LUTs<br/>pin caps, timing sense"]
    T --> M
    M --> F["forward pass<br/>rise/fall arrival + slew"]
    T --> F
    F --> R["backward pass<br/>required time"] --> S["slack + critical path"]
    M --> V["Verilog netlist<br/>(for OpenSTA)"]
```

With a standard Liberty library, for each cell in topological order:

1. **Load capacitance.** Sum the input capacitance of every pin the net drives:
   `rise_capacitance` for the rising load, `fall_capacitance` for the falling one. A primary
   output also carries four INV_X1 inputs' worth of load.
2. **Arc delays.** For each input pin and each output edge, pick the input edge from the
   arc's timing sense: a negative-unate arc turns a falling input into a rising output, and
   a non-unate arc (XOR) tries both. Then look up `cell_rise`/`cell_fall` at
   (input slew, load) with bilinear interpolation, extrapolating linearly outside the table.
3. **Arrival and slew.** The arrival is `max(arrival(input) + arc_delay)` per output edge.
   As in OpenSTA, the slew is the worst over all arcs into the pin.

Primary inputs arrive at t = 0 with a 2 ps slew. The required time at every primary output is
**1.1 × circuit delay**. Required times propagate backwards as
`min(required(fanout) − arc_delay)` per edge, and **slack = required − arrival**. The critical
path is traced back from the latest output edge along the worst-arrival arcs.

The simplified course format (`examples/sample.lib`, one `cell_delay`/`output_slew` table and
one capacitance per cell) runs on the original engine. That engine has no rise/fall split, and
it takes the slew from the latest-arriving input and scales n-input gates by n/2.

## Quick start

Requires Python 3.10+ and nothing else.

```bash
git clone https://github.com/Manojkaipu/vlsi-static-timing-analyzer.git
cd vlsi-static-timing-analyzer

# Original model with the synthetic course library
python -m vlsi_sta analyze examples/c17.bench examples/sample.lib   # STA report
python -m vlsi_sta netlist examples/c17.bench                        # gate counts, fanin, fanout
python -m vlsi_sta lut examples/sample.lib --delays --slews          # dump the lookup tables

# Real Nangate 45nm cells (downloaded once into .cache/)
python benchmarks/common.py
python -m vlsi_sta analyze benchmarks/iscas85/c7552.bench .cache/nangate45_typ.lib.gz --verilog c7552.v
python -m vlsi_sta analyze benchmarks/iscas85/c432.bench .cache/nangate45_typ.lib.gz --mapping shortcut

# Reproduce the results
python benchmarks/run_iscas85.py
python benchmarks/shortcut_error.py
python benchmarks/compare_opensta.py --sta sta     # needs OpenSTA; see benchmarks/README.md
```

Optionally, `pip install .` installs a `vlsi-sta` command. Run `python -m vlsi_sta <command> -h`
to see each command's options.

| Command   | Output file                    | Contents                                         |
|-----------|--------------------------------|--------------------------------------------------|
| `analyze` | `ckt_traversal.txt`            | circuit delay, slack of every node (plus rise/fall arrival and slew with Liberty), critical path |
| `netlist` | `ckt_details.txt`              | I/O and gate counts, fanin and fanout lists       |
| `lut`     | `delay_LUT.txt`, `slew_LUT.txt` | every cell's delay / slew table (course format)  |

### Example report: ISCAS-85 c17 with the course library

```text
Circuit delay: 120.58279ps

Gate slacks:
INPUT-1: 60.59518 ps
INPUT-2: 47.62527 ps
INPUT-3: 12.05828 ps
INPUT-6: 12.05828 ps
INPUT-7: 59.81022 ps
OUTPUT-22: 12.05828 ps
OUTPUT-23: 12.05828 ps
NAND-10: 60.59518 ps
NAND-11: 12.05828 ps
NAND-16: 12.05828 ps
NAND-19: 24.54572 ps
NAND-22: 12.05828 ps
NAND-23: 12.05828 ps

Critical path:
INPUT-3, NAND-11, NAND-16, NAND-22, OUTPUT-22
```

### Web UI

[`web/`](web/) has a browser front end: upload a netlist and a library, explore slack on an
interactive timing graph with the critical path highlighted, and get an LLM explanation of the
path. It uses a Django REST backend and a React/Redux frontend; see [`web/README.md`](web/README.md).

## Project layout

```text
vlsi_sta/
  bench.py           .bench parser, fanout map, topological sort
  liberty.py         standard Liberty parser (pins, rise/fall arcs, templates, units)
  techmap.py         mapping onto library cells (exact or n/2 shortcut), Verilog writer
  liberty_timing.py  rise/fall, unate-aware STA on a mapped netlist
  nldm.py            parser for the simplified course NLDM format
  timing.py          original single-table STA engine
  interpolation.py   bilinear lookup-table interpolation and extrapolation
  reports.py         text report writers
  cli.py             `netlist`, `lut` and `analyze` commands
benchmarks/
  iscas85/           the 10 ISCAS-85 circuits, c432 to c7552
  run_iscas85.py     runtime on the full suite
  compare_opensta.py validation against OpenSTA
  shortcut_error.py  n/2 shortcut vs real 3/4-input cells
  results/           generated tables and the OpenSTA reference data
examples/
  c17.bench, rca4.bench, sample.lib (synthetic 7-cell library), expected/ reports
tests/               unit tests, regression tests, OpenSTA reference test
web/                 Django REST API + React/Redux UI (see web/README.md)
```

## Testing

```bash
python benchmarks/common.py                        # optional: enables the OpenSTA reference test
python -m unittest discover -s tests -t . -v
```

The suite covers:

- interpolation and extrapolation against analytic surfaces
- Liberty parsing: units, template variable order, conditional and non-combinational arcs,
  gzip, error reporting
- technology mapping: wide-gate trees, shortcut scaling, Verilog output
- rise/fall timing worked out by hand: unate edge swapping, non-unate arcs, slew merging
- the slack invariant along the critical path and byte-for-byte example reports
- **delay and critical path of all 10 ISCAS-85 circuits against the committed OpenSTA
  results** (runs in CI, which downloads the Nangate library)

## Modelling assumptions and limitations

- Combinational circuits only. Sequential elements and clocks are not modelled.
- Wire delay and wire capacitance are ignored (lumped pin-capacitance loads). The OpenSTA
  comparison uses the same model, so it validates the cell-delay engine. It isn't a
  comparison against SPICE or silicon.
- Every gate is mapped to an X1 cell. There is no gate sizing or logic optimisation.
- Conditional (`when`) arcs are all considered, with no case analysis, as in OpenSTA's
  default.
- The Liberty parser handles the attribute and group grammar and the NLDM timing subset.
  CCS/ECSM current-source models, power and noise data are read but ignored.
- `examples/sample.lib` is a **synthetic** library generated by
  `scripts/generate_sample_library.py`. Its values are illustrative and don't come from a
  real process.

## Background

Built as a project for **EEE 598: VLSI Design Automation** at Arizona State University, then
extended with real-library support, technology mapping and validation against OpenSTA.
