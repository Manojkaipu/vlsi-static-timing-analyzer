import unittest

from vlsi_sta.interpolation import bilinear_interpolate

X = [0.0, 1.0, 3.0]
Y = [0.0, 2.0]
# f(x, y) = 1 + 2x + 3y, which bilinear interpolation reproduces exactly
TABLE = [[1 + 2 * x + 3 * y for y in Y] for x in X]


def f(x, y):
    return bilinear_interpolate(x, y, X, Y, TABLE)


class BilinearInterpolationTest(unittest.TestCase):
    def test_grid_points_return_table_values(self):
        for i, x in enumerate(X):
            for j, y in enumerate(Y):
                self.assertAlmostEqual(f(x, y), TABLE[i][j])

    def test_interior_point_of_linear_surface(self):
        self.assertAlmostEqual(f(0.5, 1.0), 1 + 2 * 0.5 + 3 * 1.0)
        self.assertAlmostEqual(f(2.0, 0.5), 1 + 2 * 2.0 + 3 * 0.5)

    def test_out_of_range_is_clamped_to_table_edge(self):
        self.assertAlmostEqual(f(-5.0, 1.0), f(0.0, 1.0))
        self.assertAlmostEqual(f(10.0, 99.0), f(3.0, 2.0))

    def test_non_linear_cell_is_mean_of_corners_at_centre(self):
        table = [[0.0, 1.0], [1.0, 4.0]]
        self.assertAlmostEqual(bilinear_interpolate(0.5, 0.5, [0, 1], [0, 1], table), 1.5)

    def test_single_row_and_column_tables(self):
        self.assertEqual(bilinear_interpolate(0.3, 0.7, [1.0], [2.0], [[5.0]]), 5.0)
        self.assertAlmostEqual(bilinear_interpolate(9, 0.5, [1.0], [0, 1], [[2.0, 4.0]]), 3.0)

    def test_empty_table_raises(self):
        with self.assertRaises(ValueError):
            bilinear_interpolate(0, 0, [], [], [])


if __name__ == "__main__":
    unittest.main()
