import tempfile
import unittest
from pathlib import Path

from vlsi_sta.bench import parse_bench
from vlsi_sta.nldm import parse_nldm

from .helpers import EXAMPLES, SAMPLE_LIB, make_netlist


class TempFileMixin:
    def write_temp(self, text, suffix):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = Path(tmp.name) / f"input{suffix}"
        path.write_text(text, encoding="utf-8")
        return path


class BenchParserTest(TempFileMixin, unittest.TestCase):
    def test_c17(self):
        netlist = parse_bench(EXAMPLES / "c17.bench")
        self.assertEqual(netlist.inputs, ["1", "2", "3", "6", "7"])
        self.assertEqual(netlist.outputs, ["22", "23"])
        self.assertEqual(len(netlist.gates), 6)
        self.assertEqual(netlist.gates["16"].type, "NAND")
        self.assertEqual(netlist.gates["16"].fanin, ["2", "11"])
        self.assertEqual(netlist.fanout_map()["11"], ["16", "19"])

    def test_topological_order_respects_dependencies(self):
        netlist = parse_bench(EXAMPLES / "rca4.bench")
        position = {name: i for i, name in enumerate(netlist.topological_order())}
        for gate in netlist.gates.values():
            for net in gate.fanin:
                if net in netlist.gates:
                    self.assertLess(position[net], position[gate.name])

    def test_comments_whitespace_and_lowercase_types(self):
        path = self.write_temp("INPUT( a )\nOUTPUT(y)  # out\n\ny = nand(a, a)  # comment\n", ".bench")
        netlist = parse_bench(path)
        self.assertEqual(netlist.inputs, ["a"])
        self.assertEqual(netlist.gates["y"].type, "NAND")

    def test_undriven_net_is_reported(self):
        path = self.write_temp("INPUT(a)\nOUTPUT(y)\ny = AND(a, b)\n", ".bench")
        with self.assertRaisesRegex(ValueError, "undriven net 'b'"):
            parse_bench(path)

    def test_malformed_line_is_reported_with_line_number(self):
        path = self.write_temp("INPUT(a)\nthis is not bench\n", ".bench")
        with self.assertRaisesRegex(ValueError, ":2:"):
            parse_bench(path)

    def test_combinational_loop_is_rejected(self):
        netlist = make_netlist(["a"], ["x"], [("x", "AND", ["a", "y"]), ("y", "NOT", ["x"])])
        with self.assertRaisesRegex(ValueError, "combinational loop"):
            netlist.topological_order()


class NldmParserTest(TempFileMixin, unittest.TestCase):
    def test_sample_library(self):
        library = parse_nldm(SAMPLE_LIB)
        self.assertEqual(
            list(library),
            ["INV_X1", "BUF_X1", "NAND2_X1", "NOR2_X1", "AND2_X1", "OR2_X1", "XOR2_X1"],
        )
        inv = library["INV_X1"]
        self.assertEqual(inv.capacitance, 1.7)
        for table in (inv.delay, inv.slew):
            self.assertEqual(len(table.index_1), 7)
            self.assertEqual(len(table.index_2), 7)
            self.assertEqual([len(row) for row in table.values], [7] * 7)
        self.assertEqual(inv.delay.values[0][0], 0.010030)

    def test_minimal_cell_without_space_before_paren(self):
        lib = self.write_temp(
            'library(x) { cell("INV_X1") { capacitance : 2.5;\n'
            '  cell_delay(t) { index_1 ("0.1, 0.2"); index_2 ("1, 2"); values ("1, 2", "3, 4"); }\n'
            '  output_slew(t) { index_1 ("0.1"); index_2 ("1"); values ("9"); } } }\n',
            ".lib",
        )
        cell = parse_nldm(lib)["INV_X1"]
        self.assertEqual(cell.capacitance, 2.5)
        self.assertEqual(cell.delay.values, [[1.0, 2.0], [3.0, 4.0]])
        self.assertEqual(cell.slew.values, [[9.0]])


if __name__ == "__main__":
    unittest.main()
