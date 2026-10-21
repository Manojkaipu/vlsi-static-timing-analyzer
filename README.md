# VLSI Static Timing Analyzer

[![tests](https://github.com/Manojkaipu/vlsi-static-timing-analyzer/actions/workflows/tests.yml/badge.svg)](https://github.com/Manojkaipu/vlsi-static-timing-analyzer/actions/workflows/tests.yml)
![python](https://img.shields.io/badge/python-3.9%2B-blue)
![dependencies](https://img.shields.io/badge/dependencies-none-brightgreen)
[![license](https://img.shields.io/badge/license-MIT-lightgrey)](LICENSE)

A static timing analysis (STA) engine for gate-level combinational circuits, written from
scratch in pure Python. It reads an **ISCAS-85 `.bench` netlist** and a **Liberty NLDM cell
library**, then reports the circuit delay, the slack at every node and the critical path.

```console
$ python -m vlsi_sta analyze examples/rca4.bench examples/sample.lib
Circuit delay: 380.697 ps
Critical path: INPUT-a0 -> XOR-p0 -> AND-t0 -> OR-c1 -> AND-t1 -> OR-c2 -> AND-t2 -> OR-c3 -> AND-t3 -> OR-c4 -> OUTPUT-c4
Full report written to ckt_traversal.txt
```

On the 4-bit ripple-carry adder the tool finds the expected worst path: the carry chain.

## Features

- **Netlist parser** for ISCAS `.bench` files. It builds the fanin/fanout graph and reports
  undriven nets, duplicate gates and combinational loops with file and line information.
- **NLDM parser** that reads input-pin capacitance plus the `cell_delay` and `output_slew`
  lookup tables (input slew × output load) from a Liberty `.lib` file.
- **Bilinear interpolation** over the 2-D lookup tables, clamped at the table edges.
- **Forward propagation** of arrival times and slews in topological order (Kahn's algorithm).
- **Backward propagation** of required times, per-node slack, and critical-path extraction.
- Runs in **O(V + E)** with no third-party dependencies, plus a unit-test suite and CI.

## How it works

```mermaid
flowchart LR
    B[".bench netlist"] --> P1["bench parser"] --> G["timing graph<br/>topological order"]
    L[".lib NLDM library"] --> P2["NLDM parser"] --> T["delay / slew LUTs"]
    G --> F["forward pass<br/>arrival time + slew"]
    T --> F
    F --> R["backward pass<br/>required time"] --> S["slack + critical path"]
```

For each gate, in topological order:

1. **Load capacitance.** Sum the input capacitance of every gate it drives. A primary output
   also carries four inverters' worth of load.
2. **Arc delays.** For each input pin, look up `delay(input_slew, load)` with bilinear
   interpolation. Gates with *n* > 2 inputs reuse the 2-input cell, scaled by *n*/2.
3. **Arrival time.** `max(arrival(fanin) + arc_delay)` over all inputs. The output slew comes
   from the input that sets this worst arrival.

Primary inputs arrive at t = 0 with a 2 ps slew. The required time at every primary output is
**1.1 × circuit delay**. Required times then propagate backwards as
`min(required(fanout) − arc_delay)`, and **slack = required − arrival**. The critical path is
traced back from the latest output along the worst-arrival arcs. Every node on it has the
minimum slack, 10% of the circuit delay.

## Quick start

Requires Python 3.9+ and nothing else.

```bash
git clone https://github.com/Manojkaipu/vlsi-static-timing-analyzer.git
cd vlsi-static-timing-analyzer

python -m vlsi_sta analyze examples/c17.bench examples/sample.lib   # STA report
python -m vlsi_sta netlist examples/c17.bench                        # gate counts, fanin, fanout
python -m vlsi_sta lut examples/sample.lib --delays --slews          # dump the lookup tables
```

Optionally, `pip install .` installs a `vlsi-sta` command. Run `python -m vlsi_sta <command> -h`
to see each command's options, such as `-o` for the output path.

| Command   | Output file                    | Contents                                         |
|-----------|--------------------------------|--------------------------------------------------|
| `analyze` | `ckt_traversal.txt`            | circuit delay, slack of every node, critical path |
| `netlist` | `ckt_details.txt`              | I/O and gate counts, fanin and fanout lists       |
| `lut`     | `delay_LUT.txt`, `slew_LUT.txt` | every cell's delay / slew table                  |

### Example report: ISCAS-85 c17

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

## Project layout

```text
vlsi_sta/
  bench.py           .bench parser, fanout map, topological sort
  nldm.py            Liberty NLDM parser (capacitance, cell_delay, output_slew)
  interpolation.py   bilinear lookup-table interpolation
  timing.py          forward/backward propagation, slack, critical path
  reports.py         text report writers
  cli.py             `netlist`, `lut` and `analyze` commands
examples/
  c17.bench          ISCAS-85 c17 benchmark
  rca4.bench         4-bit ripple-carry adder
  sample.lib         synthetic 7-cell NLDM library
  expected/          reference reports used by the regression tests
scripts/
  generate_sample_library.py
tests/               unit tests and regression tests against examples/expected
```

## Testing

```bash
python -m unittest discover -s tests -t . -v
```

The suite covers:

- interpolation against analytic surfaces
- parser edge cases and error reporting
- timing results worked out by hand for small circuits
- the slack invariant along the critical path
- byte-for-byte comparison of the example reports with `examples/expected/`

## Modelling assumptions and limitations

- Combinational circuits only. Sequential elements and clocks are not modelled.
- A single delay/slew table per cell is used for every input pin. There is no rise/fall
  distinction and no timing-sense (unate) handling.
- Wire delay and wire capacitance are ignored.
- `examples/sample.lib` is a **synthetic** library generated by
  `scripts/generate_sample_library.py`. Its values are illustrative and don't come from a real
  process. The parser handles the NLDM subset of Liberty used by course and academic
  libraries, not the full Liberty grammar.

## Background

Built as a project for **EEE 598: VLSI Design Automation** at Arizona State University.
