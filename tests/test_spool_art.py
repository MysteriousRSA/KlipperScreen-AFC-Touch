"""Tests for the AMS-style spool graphic geometry and spin animation."""

from __future__ import annotations

import math
import unittest

from ks_includes.afc_lite.spool_art import (
    DETAIL_MIN_SIZE,
    MIN_FILL,
    SPIN_DEG_PER_SEC,
    SPOKE_COUNT,
    advance_rotation,
    fill_fraction,
    spoke_angles,
    spool_geometry,
)


class TestFillFraction(unittest.TestCase):
    def test_unknown_weight_draws_full_spool(self) -> None:
        self.assertEqual(fill_fraction(None), 1.0)

    def test_one_kg_reference_when_initial_unknown(self) -> None:
        self.assertAlmostEqual(fill_fraction(500), 0.5)
        self.assertAlmostEqual(fill_fraction(1000), 1.0)
        self.assertAlmostEqual(fill_fraction(250), 0.25)

    def test_larger_spools_use_next_whole_kg(self) -> None:
        # A 2 kg spool reporting 1.5 kg should look 75 % full, not "over full".
        self.assertAlmostEqual(fill_fraction(1500), 0.75)
        self.assertAlmostEqual(fill_fraction(2000), 1.0)

    def test_spoolman_initial_weight_is_exact(self) -> None:
        self.assertAlmostEqual(fill_fraction(375, 750), 0.5)
        # Remaining above the stated initial weight never exceeds a full spool.
        self.assertEqual(fill_fraction(900, 750), 1.0)

    def test_nearly_empty_spool_stays_visible(self) -> None:
        self.assertEqual(fill_fraction(0), MIN_FILL)
        self.assertEqual(fill_fraction(5), MIN_FILL)


class TestSpoolGeometry(unittest.TestCase):
    def test_radii_are_ordered_for_every_fill(self) -> None:
        for size in (20, 26, 32, 40, 48):
            radius = size / 2.0 - 2.0
            for fill in (MIN_FILL, 0.25, 0.5, 0.75, 1.0):
                geo = spool_geometry(radius, fill, size=size)
                self.assertLess(geo.axle_r, geo.core_r)
                self.assertLess(geo.core_r, geo.wind_outer_r)
                self.assertLess(geo.wind_outer_r, geo.flange_r)
                self.assertLessEqual(geo.cutout_orbit_r + geo.cutout_r, geo.core_r)

    def test_windings_grow_with_fill(self) -> None:
        radii = [spool_geometry(18.0, f, size=40).wind_outer_r for f in (0.1, 0.4, 0.7, 1.0)]
        self.assertEqual(radii, sorted(radii))
        self.assertLess(radii[0], radii[-1])

    def test_empty_slot_has_no_filament(self) -> None:
        geo = spool_geometry(18.0, 1.0, empty=True, size=40)
        self.assertFalse(geo.has_filament)
        self.assertEqual(geo.wind_outer_r, geo.core_r)
        self.assertEqual(geo.winding_lines, ())

    def test_small_swatches_drop_fine_detail(self) -> None:
        small = spool_geometry(8.0, 1.0, size=20)
        self.assertFalse(small.detailed)
        self.assertEqual(small.winding_lines, ())
        big = spool_geometry(18.0, 1.0, size=DETAIL_MIN_SIZE + 10)
        self.assertTrue(big.detailed)
        self.assertGreater(len(big.winding_lines), 0)
        for line_r in big.winding_lines:
            self.assertGreater(line_r, big.core_r)
            self.assertLess(line_r, big.wind_outer_r)


class TestSpin(unittest.TestCase):
    def test_spokes_are_evenly_spaced(self) -> None:
        angles = spoke_angles(0.3)
        self.assertEqual(len(angles), SPOKE_COUNT)
        step = 2.0 * math.pi / SPOKE_COUNT
        for a, b in zip(angles, angles[1:]):
            self.assertAlmostEqual((b - a) % (2.0 * math.pi), step)

    def test_rotation_advances_at_configured_speed_and_wraps(self) -> None:
        one_sec = advance_rotation(0.0, 1000.0)
        self.assertAlmostEqual(one_sec, math.radians(SPIN_DEG_PER_SEC))
        wrapped = advance_rotation(2.0 * math.pi - 0.01, 1000.0)
        self.assertGreaterEqual(wrapped, 0.0)
        self.assertLess(wrapped, 2.0 * math.pi)

    def test_negative_elapsed_never_spins_backwards(self) -> None:
        self.assertEqual(advance_rotation(1.0, -50.0), 1.0)


if __name__ == "__main__":
    unittest.main()
