"""Tests for Spoolman sort/vendor filtering, settings persistence, and timer cleanup."""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from ks_includes.afc_lite.settings import UiSettings, load_settings, save_settings
from ks_includes.afc_lite.spoolman_data import SpoolInfo, extract_vendors, select_spools
from tests.test_accessibility_and_panel import PanelFixture


class TestSpoolmanSortAndVendor(unittest.TestCase):
    def setUp(self) -> None:
        self.spools = (
            SpoolInfo(1, "Zebra PLA", vendor="Bambu", material="PLA", remaining_weight_g=300),
            SpoolInfo(2, "Alpha PETG", vendor="Prusament", material="PETG", remaining_weight_g=900),
            SpoolInfo(3, "Beta PLA", vendor="eSUN", material="PLA", remaining_weight_g=850),
            SpoolInfo(4, "Gamma PLA", vendor="Bambu", material="PLA", remaining_weight_g=None),
        )

    def test_extract_vendors_sorted_unique(self) -> None:
        self.assertEqual(extract_vendors(self.spools), ("Bambu", "eSUN", "Prusament"))

    def test_select_spools_sort_modes_and_vendor_filter(self) -> None:
        by_weight = select_spools(self.spools, sort_by="weight")
        self.assertEqual([s.spool_id for s in by_weight], [2, 3, 1, 4])

        by_name = select_spools(self.spools, sort_by="name")
        self.assertEqual([s.spool_id for s in by_name], [2, 3, 4, 1])

        bambu_only = select_spools(self.spools, vendor_filter="bambu", sort_by="weight")
        self.assertEqual([s.spool_id for s in bambu_only], [1, 4])

        # Lane material still groups first under weight sort.
        pla_first = select_spools(self.spools, lane_material="PLA", sort_by="weight")
        self.assertEqual([s.spool_id for s in pla_first], [3, 1, 4, 2])

    def test_spool_sort_persists_in_cfg_and_json(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            for ext in ("settings.cfg", "settings.json"):
                path = os.path.join(tmp, ext)
                self.assertTrue(save_settings(UiSettings(spool_sort="weight"), path))
                self.assertEqual(load_settings(path).spool_sort, "weight")
                self.assertTrue(save_settings(UiSettings(spool_sort="bogus"), path))
                self.assertEqual(load_settings(path).spool_sort, "id")


class TestCreationTimerCleanup(PanelFixture):
    def test_finish_creation_clears_timer_even_without_created_id(self) -> None:
        p = self.panel
        p._creation_timer = 42
        p._submission = None
        p._created_id = None
        with patch("ks_includes.afc_lite.spoolman_view.GLib.source_remove") as remove:
            p._finish_creation(allow_assignment=False)
            remove.assert_called_once_with(42)
            self.assertIsNone(p._creation_timer)


if __name__ == "__main__":
    unittest.main()
