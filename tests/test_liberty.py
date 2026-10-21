import gzip
import tempfile
import unittest
from pathlib import Path

from vlsi_sta.interpolation import bilinear_interpolate
from vlsi_sta.liberty import is_liberty_file, parse_liberty

from .helpers import SAMPLE_LIB

# Units in ps and pF, a template with load as variable_1, a two-pin related_pin,
# a conditional arc, a setup arc that must be skipped, comments and continuations.
MINI_LIB = r"""
/* header comment */
library (mini) {
  time_unit : "1ps";
  capacitive_load_unit (1, pf);
  lu_table_template (load_by_slew) {
    variable_1 : total_output_net_capacitance;
    variable_2 : input_net_transition;
    index_1 ("0.001, 0.002");
    index_2 ("10, 20");
  }
  cell (NAND2_T) {
    pin (A) { direction : input; capacitance : 0.002; rise_capacitance : 0.0025; }
    pin (B) { direction : input; capacitance : 0.003; }
    pin (Y) {
      direction : output;
      function : "!(A & B)";
      timing () {
        related_pin : "A B";
        timing_sense : negative_unate;
        cell_rise (load_by_slew) {
          values ("10, 20", \
                  "30, 40");
        }
        cell_fall (scalar) { values ("7"); }
      }
    }
  }
  cell (XOR2_T) {
    pin (A) { direction : input; capacitance : 0.001; }
    pin (B) { direction : input; capacitance : 0.001; }
    pin (Y) {
      direction : output;
      timing () { related_pin : "A"; when : "!B"; timing_sense : positive_unate;
                  cell_rise (scalar) { values ("1"); } }
      timing () { related_pin : "A"; when : "B"; timing_sense : negative_unate;
                  cell_rise (scalar) { values ("2"); } }
    }
  }
  cell (DFF_T) {
    pin (D) {
      direction : input;
      timing () { related_pin : "CK"; timing_type : setup_rising;
                  rise_constraint (scalar) { values ("5"); } }
    }
  }
}
"""


class LibertyParserTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.path = Path(cls.tmp.name) / "mini.lib"
        cls.path.write_text(MINI_LIB, encoding="utf-8")
        cls.lib = parse_liberty(cls.path)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_pins_and_capacitance_units(self):
        cell = self.lib.cell("NAND2_T")
        self.assertEqual(cell.input_pins, ["A", "B"])
        self.assertEqual(cell.output_pins, ["Y"])
        a, b = cell.pins["A"], cell.pins["B"]
        self.assertAlmostEqual(a.capacitance, 2.0)        # pF -> fF
        self.assertAlmostEqual(a.rise_capacitance, 2.5)
        self.assertAlmostEqual(a.fall_capacitance, 2.0)   # defaults to capacitance
        self.assertAlmostEqual(b.rise_capacitance, 3.0)
        self.assertEqual(cell.pins["Y"].function, "!(A & B)")

    def test_related_pin_list_gives_one_arc_per_pin(self):
        arcs = self.lib.cell("NAND2_T").arcs
        self.assertEqual([(a.from_pin, a.to_pin) for a in arcs], [("A", "Y"), ("B", "Y")])
        self.assertEqual(arcs[0].sense, "negative_unate")

    def test_table_is_transposed_to_slew_by_load_and_converted_to_ns(self):
        table = self.lib.cell("NAND2_T").arcs[0].cell_rise
        expected = {
            "index_1": [0.01, 0.02],                       # input slew, ps -> ns
            "index_2": [1.0, 2.0],                         # load, pF -> fF
            "values": [0.010, 0.030, 0.020, 0.040],        # [slew][load], ps -> ns
        }
        actual = {
            "index_1": table.index_1,
            "index_2": table.index_2,
            "values": [v for row in table.values for v in row],
        }
        for key, values in expected.items():
            self.assertEqual(len(actual[key]), len(values), key)
            for got, want in zip(actual[key], values):
                self.assertAlmostEqual(got, want, msg=key)

    def test_scalar_table(self):
        arc = self.lib.cell("NAND2_T").arcs[0]
        self.assertAlmostEqual(arc.cell_fall.lookup(0.5, 50.0), 0.007)
        self.assertIsNone(arc.rise_transition)

    def test_conditional_arcs_are_all_kept(self):
        arcs = self.lib.cell("XOR2_T").arcs
        self.assertEqual([(a.sense, a.when) for a in arcs], [("positive_unate", "!B"), ("negative_unate", "B")])

    def test_non_combinational_arcs_are_skipped(self):
        self.assertEqual(self.lib.cell("DFF_T").arcs, [])

    def test_gzip_and_format_detection(self):
        gz = Path(self.tmp.name) / "mini.lib.gz"
        with gzip.open(gz, "wt", encoding="utf-8") as f:
            f.write(MINI_LIB)
        self.assertEqual(list(parse_liberty(gz).cells), ["NAND2_T", "XOR2_T", "DFF_T"])
        self.assertTrue(is_liberty_file(gz))
        self.assertFalse(is_liberty_file(SAMPLE_LIB))

    def test_missing_cell_is_reported(self):
        with self.assertRaisesRegex(ValueError, "INV_X1"):
            self.lib.cell("INV_X1")

    def test_unbalanced_braces_are_reported(self):
        bad = Path(self.tmp.name) / "bad.lib"
        bad.write_text("library (x) { cell (a) { }", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "unterminated"):
            parse_liberty(bad)


class ExtrapolationTest(unittest.TestCase):
    def test_linear_surface_is_extrapolated_exactly(self):
        xs, ys = [1.0, 2.0, 4.0], [10.0, 20.0]
        table = [[3 * x + 0.5 * y for y in ys] for x in xs]
        for x, y in [(0.0, 5.0), (6.0, 30.0), (3.0, 40.0), (-1.0, 15.0)]:
            with self.subTest(x=x, y=y):
                self.assertAlmostEqual(bilinear_interpolate(x, y, xs, ys, table, extrapolate=True), 3 * x + 0.5 * y)

    def test_clamping_remains_the_default(self):
        self.assertAlmostEqual(bilinear_interpolate(9.0, 9.0, [0.0, 1.0], [0.0, 1.0], [[0, 1], [1, 2]]), 2.0)


if __name__ == "__main__":
    unittest.main()
