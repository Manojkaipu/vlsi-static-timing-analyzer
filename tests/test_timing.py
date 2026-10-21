import contextlib
import io
import math
import tempfile
import unittest
from pathlib import Path

from vlsi_sta.bench import parse_bench
from vlsi_sta.cli import main
from vlsi_sta.nldm import parse_nldm
from vlsi_sta.timing import INPUT_SLEW_NS, analyze, cell_for_gate

from .helpers import EXAMPLES, SAMPLE_LIB, linear_table, make_library, make_netlist

CONSTANT_10PS = linear_table(0.010, 0.0, 0.0)


class HandCalculatedTimingTest(unittest.TestCase):
    def test_single_inverter(self):
        # delay = 10 ps + 0.1 * input slew + 1 ps/fF * load; load = 4 inverters of 1 fF
        library = make_library(INV_X1=(1.0, linear_table(0.010, 0.1, 0.001), CONSTANT_10PS))
        netlist = make_netlist(["a"], ["y"], [("y", "NOT", ["a"])])
        report = analyze(netlist, library)

        expected_delay = 0.010 + 0.1 * INPUT_SLEW_NS + 0.001 * 4.0
        self.assertAlmostEqual(report.circuit_delay, expected_delay)
        self.assertAlmostEqual(report.slack["y"], 0.1 * expected_delay)
        self.assertAlmostEqual(report.slack["a"], 0.1 * expected_delay)
        self.assertEqual(report.critical_path, ["a", "y"])

    def test_wide_gate_is_scaled_from_two_input_cell(self):
        library = make_library(
            INV_X1=(1.0, CONSTANT_10PS, CONSTANT_10PS),
            AND2_X1=(1.0, CONSTANT_10PS, CONSTANT_10PS),
        )
        netlist = make_netlist(["a", "b", "c"], ["y"], [("y", "AND", ["a", "b", "c"])])
        self.assertAlmostEqual(analyze(netlist, library).circuit_delay, 0.010 * 3 / 2)

    def test_critical_path_follows_latest_input(self):
        library = make_library(
            INV_X1=(1.0, CONSTANT_10PS, CONSTANT_10PS),
            NAND2_X1=(1.0, CONSTANT_10PS, CONSTANT_10PS),
        )
        # b passes through two inverters before reaching y, a reaches y directly
        netlist = make_netlist(
            ["a", "b"],
            ["y"],
            [("n1", "NOT", ["b"]), ("n2", "NOT", ["n1"]), ("y", "NAND", ["a", "n2"])],
        )
        report = analyze(netlist, library)
        self.assertAlmostEqual(report.circuit_delay, 0.030)
        self.assertEqual(report.critical_path, ["b", "n1", "n2", "y"])
        self.assertAlmostEqual(report.slack["a"], 0.033 - 0.010)

    def test_gate_reaching_no_output_has_infinite_slack(self):
        library = make_library(INV_X1=(1.0, CONSTANT_10PS, CONSTANT_10PS))
        netlist = make_netlist(["a"], ["y"], [("y", "NOT", ["a"]), ("dangling", "NOT", ["a"])])
        self.assertTrue(math.isinf(analyze(netlist, library).slack["dangling"]))

    def test_missing_library_cell_is_reported(self):
        library = make_library(INV_X1=(1.0, CONSTANT_10PS, CONSTANT_10PS))
        netlist = make_netlist(["a", "b"], ["y"], [("y", "XOR", ["a", "b"])])
        with self.assertRaisesRegex(ValueError, "XOR2_X1"):
            analyze(netlist, library)

    def test_gate_type_mapping(self):
        self.assertEqual(cell_for_gate("NAND"), "NAND2_X1")
        self.assertEqual(cell_for_gate("AND"), "AND2_X1")
        self.assertEqual(cell_for_gate("NOR"), "NOR2_X1")
        self.assertEqual(cell_for_gate("BUFF"), "BUF_X1")
        self.assertEqual(cell_for_gate("NOT"), "INV_X1")


class ExampleCircuitTest(unittest.TestCase):
    def test_critical_path_has_worst_slack(self):
        library = parse_nldm(SAMPLE_LIB)
        for name in ("c17", "rca4"):
            with self.subTest(circuit=name):
                netlist = parse_bench(EXAMPLES / f"{name}.bench")
                report = analyze(netlist, library)
                path = report.critical_path
                self.assertIn(path[0], netlist.inputs)
                self.assertIn(path[-1], netlist.outputs)
                worst = min(report.slack.values())
                self.assertAlmostEqual(worst, 0.1 * report.circuit_delay)
                for net in path:
                    self.assertAlmostEqual(report.slack[net], worst)

    def test_reports_match_expected_output(self):
        for name in ("c17", "rca4"):
            expected = EXAMPLES / "expected" / name
            with self.subTest(circuit=name), tempfile.TemporaryDirectory() as tmp:
                out = Path(tmp)
                bench = str(EXAMPLES / f"{name}.bench")
                with contextlib.redirect_stdout(io.StringIO()):
                    main(["netlist", bench, "-o", str(out / "ckt_details.txt")])
                    main(["analyze", bench, str(SAMPLE_LIB), "-o", str(out / "ckt_traversal.txt")])
                for report in ("ckt_details.txt", "ckt_traversal.txt"):
                    self.assertEqual(
                        (out / report).read_text(encoding="utf-8"),
                        (expected / report).read_text(encoding="utf-8"),
                        f"{name}/{report} differs from the expected output",
                    )


if __name__ == "__main__":
    unittest.main()
