"""Bilinear interpolation over 2-D NLDM lookup tables."""

from __future__ import annotations

_EPS = 1e-15


def bilinear_interpolate(
    x: float,
    y: float,
    x_vals: list[float],
    y_vals: list[float],
    table: list[list[float]],
    extrapolate: bool = False,
) -> float:
    """Interpolate ``table`` (indexed ``table[i][j]`` by ``x_vals[i]``, ``y_vals[j]``) at (x, y).

    Points outside the table are clamped to its edge by default. With
    ``extrapolate=True`` the edge segments are extended linearly instead, which
    is what OpenSTA and commercial timers do.
    """
    if not x_vals or not y_vals or not table:
        raise ValueError("cannot interpolate an empty lookup table")

    if extrapolate:
        i = _outer_segment(x, x_vals)
        j = _outer_segment(y, y_vals)
    else:
        x = min(max(x, x_vals[0]), x_vals[-1])
        y = min(max(y, y_vals[0]), y_vals[-1])
        i = _segment(x, x_vals)
        j = _segment(y, y_vals)
    i2 = min(i + 1, len(x_vals) - 1)
    j2 = min(j + 1, len(y_vals) - 1)

    x1, x2 = x_vals[i], x_vals[i2]
    y1, y2 = y_vals[j], y_vals[j2]
    q11, q12 = table[i][j], table[i][j2]
    q21, q22 = table[i2][j], table[i2][j2]

    if abs(x2 - x1) < _EPS and abs(y2 - y1) < _EPS:
        return q11
    if abs(x2 - x1) < _EPS:
        return q11 + (q12 - q11) * ((y - y1) / (y2 - y1))
    if abs(y2 - y1) < _EPS:
        return q11 + (q21 - q11) * ((x - x1) / (x2 - x1))

    fxy1 = q11 + (q21 - q11) * ((x - x1) / (x2 - x1))
    fxy2 = q12 + (q22 - q12) * ((x - x1) / (x2 - x1))
    return fxy1 + (fxy2 - fxy1) * ((y - y1) / (y2 - y1))


def _segment(value: float, axis: list[float]) -> int:
    """Index of the first axis interval [axis[i], axis[i+1]] that contains ``value``."""
    i = 0
    while i < len(axis) - 1 and not (axis[i] <= value <= axis[i + 1]):
        i += 1
    return i


def _outer_segment(value: float, axis: list[float]) -> int:
    """Like ``_segment``, but values beyond either end map to the edge interval."""
    if len(axis) < 2 or value <= axis[0]:
        return 0
    if value >= axis[-1]:
        return len(axis) - 2
    return _segment(value, axis)
