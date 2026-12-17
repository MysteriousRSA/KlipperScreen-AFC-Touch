"""Tests for the Bambu-AMS-style 3D spool graphic geometry and animation phase."""

from __future__ import annotations

import unittest

from ks_includes.afc_lite.spool_art import (
    DETAIL_MIN_SIZE,
    MIN_FILL,
    SCROLL_CYCLES_PER_SEC,
    advance_phase,
    ams_spool_geometry,
    fill_fraction,
    mix_rgb,
)


class TestFillFraction(unittest.TestCase):
    def test_unknown_weight_draws_full_spool(self) -> None:
        self.assertEqual(fill_fraction(None), 1.0)

    def test_one_kg_reference_when_initial_unknown(self) -> None:
        self.assertAlmostEqual(fill_fraction(500), 0.5)
        self.assertAlmostEqual(fill_fraction(1000), 1.0)
        self.assertAlmostEqual(fill_fraction(250), 0.25)

    def test_larger_spools_use_next_whole_kg(self) -> None:
        self.assertAlmostEqual(fill_fraction(1500), 0.75)
        self.assertAlmostEqual(fill_fraction(2000), 1.0)

    def test_spoolman_initial_weight_is_exact(self) -> None:
        self.assertAlmostEqual(fill_fraction(375, 750), 0.5)
        self.assertEqual(fill_fraction(900, 750), 1.0)

    def test_nearly_empty_spool_stays_visible(self) -> None:
        self.assertEqual(fill_fraction(0), MIN_FILL)
        self.assertEqual(fill_fraction(5), MIN_FILL)


class TestAmsSpoolGeometry(unittest.TestCase):
    def test_bounds_and_order_for_all_sizes_and_fills(self) -> None:
        for size in (20, 30, 44, 92, 120):
            for fill in (MIN_FILL, 0.25, 0.5, 0.75, 1.0):
                geo = ams_spool_geometry(size, size * 1.18, fill, show_feed=True)
                self.assertGreater(geo.flange_w, 0.0)
                self.assertGreater(geo.body_w, 0.0)
                self.assertAlmostEqual(geo.spool_w, geo.flange_w * 2 + geo.body_w)
                self.assertGreater(geo.filament_h, 0.0)
                self.assertLessEqual(geo.filament_h, geo.spool_h)
                self.assertGreaterEqual(geo.filament_y, geo.spool_y)

    def test_filament_height_grows_with_fill(self) -> None:
        heights = [ams_spool_geometry(90, 110, f).filament_h for f in (0.12, 0.4, 0.7, 1.0)]
        self.assertEqual(heights, sorted(heights))
        self.assertLess(heights[0], heights[-1])

    def test_empty_slot_has_no_filament(self) -> None:
        geo = ams_spool_geometry(90, 110, 1.0, empty=True, show_feed=True)
        self.assertFalse(geo.has_filament)
        self.assertEqual(geo.filament_h, 0.0)
        self.assertEqual(geo.winding_ys, ())

    def test_small_swatches_drop_feed_tube_and_fine_windings(self) -> None:
        small = ams_spool_geometry(20, 20, 1.0, show_feed=True)
        self.assertFalse(small.detailed)
        self.assertFalse(small.show_feed)
        self.assertEqual(small.winding_ys, ())

        big = ams_spool_geometry(DETAIL_MIN_SIZE + 50, DETAIL_MIN_SIZE + 70, 1.0, show_feed=True)
        self.assertTrue(big.detailed)
        self.assertTrue(big.show_feed)
        self.assertGreater(len(big.winding_ys), 0)
        for wy in big.winding_ys:
            self.assertGreater(wy, big.filament_y)
            self.assertLess(wy, big.filament_y + big.filament_h)

    def test_mix_rgb_clamps_endpoints(self) -> None:
        self.assertEqual(mix_rgb((0.2, 0.4, 0.6), (1.0, 1.0, 1.0), 0.0), (0.2, 0.4, 0.6))
        self.assertEqual(mix_rgb((0.2, 0.4, 0.6), (1.0, 1.0, 1.0), 1.0), (1.0, 1.0, 1.0))


class TestAnimationPhase(unittest.TestCase):
    def test_phase_advances_and_wraps_in_unit_interval(self) -> None:
        quarter = advance_phase(0.0, 250.0 / SCROLL_CYCLES_PER_SEC)
        self.assertAlmostEqual(quarter, 0.25)
        wrapped = advance_phase(0.95, 250.0)
        self.assertGreaterEqual(wrapped, 0.0)
        self.assertLess(wrapped, 1.0)

    def test_negative_elapsed_never_rewinds(self) -> None:
        self.assertEqual(advance_phase(0.4, -50.0), 0.4)


if __name__ == "__main__":
    unittest.main()
