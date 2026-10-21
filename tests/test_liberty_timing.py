import json
import tempfile
import unittest
from pathlib import Path

from vlsi_sta.bench import parse_bench
from vlsi_sta.liberty import LibertyCell, LibertyLibrary, LibertyPin, TimingArc, parse_liberty
from vlsi_sta.liberty_timing import FALL, RISE, analyze_mapped
from vlsi_sta.techmap import map_netlist, write_verilog

from .helpers import EXAMPLES, linear_table, make_netlist

ROOT = Path(__file__).resolve().parent.parent
NANGATE_LIB = ROOT / ".cache" / "nangate45_typ.lib.gz"
OPENSTA_REFERENCE = ROOT / "benchmarks" / "results" / "opensta_reference.json"


def const(value):
    return linear_table(value, 0.0, 0.0)


def make_cell(name, inputs, sense="negative_unate", rise=None, fall=None, rise_slew=None,
              fall_slew=None, cap=1.0, rise_cap=None, fall_cap=None, arcs=None):
    """A cell whose every input has the same arc unless ``arcs`` gives one per pin."""
    pins = {
        p: LibertyPin(p, "input", cap, rise_cap if rise_cap is not None else cap,
                      fall_cap if fall_cap is not None else cap)
        for p in inputs
    }
    pins["Y"] = LibertyPin("Y", "output")
    if arcs is None:
        default = (rise or const(0.01), fall or const(0.01),
                   rise_slew or const(0.005), fall_slew or const(0.005))
        arcs = {p: default for p in inputs}
    timing = [TimingArc(p, "Y", sense, "", *arcs[p]) for p in inputs]
    return LibertyCell(name, pins, timing)


def library(*cells):
    return LibertyLibrary("test", {c.name: c for c in cells})


def standard_library():
    """INV/BUF plus every 2-4 input AND/NAND/OR/NOR and 2-input XOR/XNOR, all 10 ps."""
    cells = [make_cell("INV_X1", ["A"]), make_cell("BUF_X1", ["A"], "positive_unate")]
    for family, sense in (("AND", "positive_unate"), ("NAND", "negative_unate"),
                          ("OR", "positive_unate"), ("NOR", "negative_unate")):
        for n in (2, 3, 4):
            cells.append(make_cell(f"{family}{n}_X1", [f"A{k}" for k in range(1, n + 1)], sense))
    cells.append(make_cell("XOR2_X1", ["A", "B"], "non_unate"))
    cells.append(make_cell("XNOR2_X1", ["A", "B"], "non_unate"))
    return library(*cells)


class TechmapTest(unittest.TestCase):
    def setUp(self):
        self.lib = standard_library()

    def map_gate(self, gate_type, n, mode="exact"):
        inputs = [f"i{k}" for k in range(n)]
        return map_netlist(make_netlist(inputs, ["y"], [("y", gate_type, inputs)]), self.lib, mode)

    def structure(self, mapped):
        return {
            name: (inst.cell, [net for net, _ in inst.inputs])
            for name, inst in mapped.instances.items()
        }

    def test_nine_input_and_becomes_a_tree(self):
        self.assertEqual(self.structure(self.map_gate("AND", 9)), {
            "y__0_0": ("AND4_X1", ["i0", "i1", "i2", "i3"]),
            "y__0_1": ("AND4_X1", ["i4", "i5", "i6", "i7"]),
            "y": ("AND3_X1", ["y__0_0", "y__0_1", "i8"]),
        })

    def test_wide_nor_reduces_with_or_then_inverts(self):
        self.assertEqual(self.structure(self.map_gate("NOR", 8)), {
            "y__0_0": ("OR4_X1", ["i0", "i1", "i2", "i3"]),
            "y__0_1": ("OR4_X1", ["i4", "i5", "i6", "i7"]),
            "y": ("NOR2_X1", ["y__0_0", "y__0_1"]),
        })

    def test_wide_xnor_is_a_chain_of_xors(self):
        self.assertEqual(self.structure(self.map_gate("XNOR", 3)), {
            "y__0_0": ("XOR2_X1", ["i0", "i1"]),
            "y": ("XNOR2_X1", ["y__0_0", "i2"]),
        })

    def test_gates_that_fit_map_directly(self):
        for gate_type, n, cell in (("NAND", 4, "NAND4_X1"), ("OR", 3, "OR3_X1"),
                                   ("NOT", 1, "INV_X1"), ("BUFF", 1, "BUF_X1")):
            with self.subTest(gate=gate_type):
                mapped = self.map_gate(gate_type, n)
                self.assertEqual(list(mapped.instances), ["y"])
                inst = mapped.instances["y"]
                self.assertEqual(inst.cell, cell)
                self.assertEqual(inst.scale, 1.0)
                self.assertEqual([pin for _, pin in inst.inputs], self.lib.cell(cell).input_pins)

    def test_shortcut_uses_scaled_two_input_cell(self):
        inst = self.map_gate("NAND", 5, "shortcut").instances["y"]
        self.assertEqual(inst.cell, "NAND2_X1")
        self.assertEqual(inst.scale, 2.5)
        self.assertEqual([pin for _, pin in inst.inputs], ["A1", "A2", "A2", "A2", "A2"])
        self.assertEqual(self.map_gate("NAND", 2, "shortcut").instances["y"].scale, 1.0)

    def test_unknown_gate_type_is_reported(self):
        with self.assertRaisesRegex(ValueError, "MUX"):
            self.map_gate("MUX", 3)

    def test_topological_order(self):
        mapped = map_netlist(parse_bench(EXAMPLES / "rca4.bench"), self.lib)
        seen = set(mapped.inputs)
        for inst in mapped.topological_order():
            self.assertTrue(all(net in seen for net, _ in inst.inputs), inst.name)
            seen.add(inst.output)
        self.assertEqual(len(seen), len(mapped.inputs) + len(mapped.instances))

    def test_verilog_output(self):
        netlist = make_netlist(["1", "b"], ["5", "b"], [("5", "NAND", ["1", "b"])])
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "t.v"
            write_verilog(map_netlist(netlist, self.lib, name="t"), path)
            text = path.read_text(encoding="utf-8")
        self.assertIn("module t (N1, b, N5, b_po);", text)
        self.assertIn("assign b_po = b;", text)
        self.assertIn("NAND2_X1 U_N5 (.A1(N1), .A2(b), .Y(N5));", text)


class LibertyTimingTest(unittest.TestCase):
    # INV: rise = 10 ps + 0.5 * slew + 1 ps/fF * load, fall = 20 ps + same terms;
    # rise slew 4 ps, fall slew 6 ps; input cap 1 fF rising, 2 fF falling.
    INV = make_cell(
        "INV_X1", ["A"], rise=linear_table(0.010, 0.5, 0.001), fall=linear_table(0.020, 0.5, 0.001),
        rise_slew=const(0.004), fall_slew=const(0.006), cap=1.5, rise_cap=1.0, fall_cap=2.0,
    )

    def test_negative_unate_chain_alternates_edges(self):
        lib = library(self.INV)
        mapped = map_netlist(
            make_netlist(["a"], ["y"], [("n1", "NOT", ["a"]), ("y", "NOT", ["n1"])]), lib
        )
        report = analyze_mapped(mapped, lib, input_slew=0.002, output_load=6.0)

        self.assertEqual(report.load["n1"], [1.0, 2.0])
        # n1 rises when a falls: 10 + 0.5 * 2 + 1 * 1.0 ps; n1 falls: 20 + 1 + 2 ps.
        self.assertAlmostEqual(report.arrival["n1"][RISE], 0.012)
        self.assertAlmostEqual(report.arrival["n1"][FALL], 0.023)
        self.assertEqual(report.slew["n1"], [0.004, 0.006])
        # y rises when n1 falls (slew 6 ps): 23 + 10 + 3 + 6 ps; y falls: 12 + 20 + 2 + 6 ps.
        self.assertAlmostEqual(report.arrival["y"][RISE], 0.042)
        self.assertAlmostEqual(report.arrival["y"][FALL], 0.040)
        self.assertAlmostEqual(report.circuit_delay, 0.042)
        self.assertEqual(
            [(p.net, p.transition) for p in report.critical_path],
            [("a", RISE), ("n1", FALL), ("y", RISE)],
        )
        for net in ("a", "n1", "y"):
            self.assertAlmostEqual(report.slack[net], 0.1 * 0.042)

    def test_non_unate_arc_takes_both_input_edges(self):
        xor = make_cell("XOR2_X1", ["A", "B"], "non_unate", rise=const(0.010), fall=const(0.015))
        lib = library(self.INV, xor)
        mapped = map_netlist(
            make_netlist(["a"], ["y"], [("n1", "NOT", ["a"]), ("y", "XOR", ["a", "n1"])]), lib
        )
        report = analyze_mapped(mapped, lib, input_slew=0.002, output_load=6.0)
        n1_latest = max(report.arrival["n1"])
        self.assertAlmostEqual(report.arrival["y"][RISE], n1_latest + 0.010)
        self.assertAlmostEqual(report.arrival["y"][FALL], n1_latest + 0.015)

    def test_slew_is_worst_over_arcs_not_from_latest_arc(self):
        # Pin A is fast but has a slow output slew; pin B sets the arrival.
        nand = make_cell("NAND2_X1", ["A1", "A2"], arcs={
            "A1": (const(0.001), const(0.001), const(0.050), const(0.050)),
            "A2": (const(0.010), const(0.010), const(0.005), const(0.005)),
        })
        lib = library(self.INV, nand)
        mapped = map_netlist(make_netlist(["a", "b"], ["y"], [("y", "NAND", ["a", "b"])]), lib)
        report = analyze_mapped(mapped, lib)
        self.assertAlmostEqual(report.arrival["y"][RISE], 0.010)
        self.assertAlmostEqual(report.slew["y"][RISE], 0.050)
        self.assertEqual(report.critical_path[0].net, "b")

    def test_shortcut_scales_delay_and_slew(self):
        lib = standard_library()
        netlist = make_netlist(["a", "b", "c"], ["y"], [("y", "AND", ["a", "b", "c"])])
        report = analyze_mapped(map_netlist(netlist, lib, "shortcut"), lib)
        self.assertAlmostEqual(report.circuit_delay, 1.5 * 0.010)
        self.assertAlmostEqual(report.slew["y"][RISE], 1.5 * 0.005)


@unittest.skipUnless(NANGATE_LIB.exists(), "run `python benchmarks/common.py` to download Nangate 45nm")
class OpenStaReferenceTest(unittest.TestCase):
    """Delay and critical path must still match the committed OpenSTA results."""

    def test_iscas85_matches_opensta(self):
        lib = parse_liberty(NANGATE_LIB)
        reference = json.loads(OPENSTA_REFERENCE.read_text(encoding="utf-8"))["circuits"]
        for circuit, expected in reference.items():
            with self.subTest(circuit=circuit):
                netlist = parse_bench(ROOT / "benchmarks" / "iscas85" / f"{circuit}.bench")
                report = analyze_mapped(map_netlist(netlist, lib, name=circuit), lib)
                self.assertAlmostEqual(report.circuit_delay * 1000, expected["delay_ps"], delta=0.01)
                path = [[p.net, "RF"[p.transition]] for p in report.critical_path]
                self.assertEqual(path, expected["critical_path"])


if __name__ == "__main__":
    unittest.main()
