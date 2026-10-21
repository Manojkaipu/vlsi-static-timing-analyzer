# Benchmarks and validation

| Script | What it does | Output |
|---|---|---|
| `run_iscas85.py` | Times parsing, mapping and STA on all 10 ISCAS-85 circuits | [`results/iscas85_runtime.md`](results/iscas85_runtime.md) |
| `compare_opensta.py` | Times the same mapped netlists with OpenSTA and compares every pin | [`results/opensta_validation.md`](results/opensta_validation.md), [`results/opensta_reference.json`](results/opensta_reference.json) |
| `shortcut_error.py` | Measures the error of the n/2 scaling shortcut against real 3/4-input cells | [`results/shortcut_error.md`](results/shortcut_error.md) |

All three download the Nangate 45nm Open Cell Library (typical corner) on first use into
`.cache/`, from a pinned OpenSTA commit with a SHA-256 check. The library is not committed
because it carries its own license header. To download it on its own, run
`python benchmarks/common.py`.

## Data sources

- `iscas85/*.bench`: the ISCAS-85 combinational benchmarks (Brglez and Fujiwara, 1985) in
  `.bench` format, from [pld.ttu.ee/~maksim/benchmarks](https://pld.ttu.ee/~maksim/benchmarks/iscas85/bench/),
  with line endings normalised to LF.
- Nangate 45nm: `examples/nangate45_typ.lib.gz` from
  [OpenSTA](https://github.com/The-OpenROAD-Project/OpenSTA) at commit `90e9816`.

## Reproducing the OpenSTA comparison

`compare_opensta.py` needs an OpenSTA binary. It runs `<--sta command> -no_splash -exit
<circuit>.tcl` from inside the work directory (`build/opensta/`). Any of these setups work:

```bash
# A local build on PATH
python benchmarks/compare_opensta.py --sta sta

# OpenSTA's own Dockerfile (at 90e9816 it needs unit tests turned off, as GTest isn't installed)
git clone https://github.com/The-OpenROAD-Project/OpenSTA && cd OpenSTA
git checkout 90e9816ed705782af45241dfac60649aac323154
sed -i 's/cmake -DCUDD_DIR=..\/cudd-3.0.0 ../& -DBUILD_TESTS=OFF/' Dockerfile.ubuntu24.04
docker build -f Dockerfile.ubuntu24.04 -t opensta .
cd -
python benchmarks/compare_opensta.py \
  --sta "docker run --rm -v $PWD/build/opensta:/w -w /w --entrypoint /OpenSTA/build/sta opensta"
```

The script writes one Verilog netlist, Tcl script and log per circuit to `build/opensta/`.
OpenSTA is constrained to match vlsi-sta's assumptions:

```tcl
set_input_transition 2 [all_inputs]          ;# ps
set_load -pin_load 6.80092 [all_outputs]     ;# 4 x INV_X1 input capacitance, fF
# virtual clock, zero input/output delay, period re-set to 1.1 x the circuit delay
```

Nangate's `default_wire_load` is not applied by OpenSTA (it only honours a
`default_wire_load_selection`), so both tools time a lumped pin-capacitance model.

Two details were needed to get a pin-exact match:

- **Slew merging.** OpenSTA propagates the worst slew over all arcs into a pin, not the
  slew of the arc that sets the latest arrival. `vlsi_sta.liberty_timing` does the same.
  With the original engine's latest-arc rule, circuit delays come out 0.1 to 0.8%
  optimistic, pin arrivals are off by up to 7.6 ps, and the critical path changes on
  c499 and c1355.
- **Ties.** OpenSTA compares slacks with a 1e-6 *relative* tolerance. Under a loose
  10 ns clock, two endpoints a few femtoseconds apart tie and OpenSTA reports either one
  (c499 and c1355 hit this). The script therefore re-times with the period set to
  1.1 x the circuit delay before reading the critical path.
