"""Exercise the real installer scripts with an isolated Linux home and no services."""

import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"


@unittest.skipUnless(sys.platform.startswith("linux") and os.geteuid() != 0, "requires non-root Linux")
class TestInstallation(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.ks = self.home / "KlipperScreen"
        self.cfg = self.home / "printer_data/config"
        self.conf = self.cfg / "KlipperScreen.conf"
        self.moon = self.cfg / "moonraker.conf"
        self.panel = self.ks / "panels/afc_lite.py"
        self.helpers = self.ks / "ks_includes/afc_lite"
        self.icon = self.ks / "styles/test/images/afc-lite.svg"
        self.exclude = self.ks / ".git/info/exclude"
        self.bin = self.home / "bin"
        for folder in (self.bin, self.cfg, self.panel.parent, self.helpers.parent,
                       self.icon.parent, self.exclude.parent):
            folder.mkdir(parents=True)
        self.fake("systemctl", "exit 1")
        self.fake("sudo", "touch \"$HOME/unexpected-sudo\"; exit 1")
        self.env = dict(HOME=str(self.home), PATH=f"{self.bin}:/usr/bin:/bin",
                        PYTHONDONTWRITEBYTECODE="1", LC_ALL="C.UTF-8")

    def fake(self, name, body):
        script = self.bin / name
        script.write_text("#!/bin/bash\n" + body + "\n")
        script.chmod(0o755)

    def run_script(self, name="install", *args, failure=False):
        result = subprocess.run(["bash", str(SCRIPTS / (name + ".sh")), *args],
                                stdin=subprocess.DEVNULL, cwd=self.home, env=self.env,
                                text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                timeout=20)
        self.assertEqual(result.returncode != 0, failure, result.stdout)
        self.assertFalse((self.home / "unexpected-sudo").exists())

    def test_new_config_with_later_edits_survives_reinstall_and_uninstall(self):
        self.run_script()
        self.assertTrue(self.panel.is_symlink())
        self.conf.write_text(self.conf.read_text() + "[printer Workshop]\nmoonraker_port: 7126\n")
        self.exclude.write_text(self.exclude.read_text() + "mine.py\n")
        self.run_script()
        self.run_script("uninstall")
        self.assertEqual(self.conf.read_text(), "[printer Workshop]\nmoonraker_port: 7126\n")
        self.assertEqual(self.exclude.read_text(), "mine.py\n")
        self.assertFalse(self.panel.is_symlink())
        self.assertFalse(self.helpers.is_symlink())

    def test_restored_originals_and_later_edits_survive_two_uninstalls(self):
        self.panel.write_text("original")
        self.helpers.mkdir()
        (self.helpers / "saved").write_text("original")
        self.icon.symlink_to("../../old-icon")
        self.conf.write_text("[main]\n")
        self.moon.write_text("[server]\n")
        menu = self.cfg / "afc_lite_menu.conf"
        menu.write_text("original")
        self.run_script()
        self.conf.write_text(self.conf.read_text() + "theme: custom\n")
        self.moon.write_text(self.moon.read_text() + "[history]\n")
        self.run_script()
        for _ in range(2):
            self.run_script("uninstall")
            self.assertEqual(self.panel.read_text(), "original")
            self.assertEqual((self.helpers / "saved").read_text(), "original")
            self.assertEqual(os.readlink(self.icon), "../../old-icon")
            self.assertEqual(menu.read_text(), "original")
            self.assertIn("theme: custom", self.conf.read_text())
            self.assertIn("[history]", self.moon.read_text())
            self.assertNotIn("[include afc_lite_menu.conf]", self.conf.read_text())
            self.assertNotIn("[include moonraker_afc_touch.conf]", self.moon.read_text())

    def test_clean_round_trip_and_replacement_owned_by_user(self):
        self.conf.write_text("[main]\n")
        self.moon.write_text("[server]\n")
        self.run_script()
        self.panel.unlink()
        self.panel.write_text("user replacement")
        self.run_script("uninstall")
        self.assertEqual(self.conf.read_text(), "[main]\n")
        self.assertEqual(self.moon.read_text(), "[server]\n")
        self.assertEqual(self.panel.read_text(), "user replacement")
        self.assertFalse(self.exclude.exists())

    def test_official_backup_failure_preserves_all_originals(self):
        original = self.ks / "panels/AFC.py"
        original.write_text("panel")
        menu = self.cfg / "AFC_menu.conf"
        menu.write_text("menu")
        self.conf.write_text("[include AFC_menu.conf]\n")
        self.exclude.write_text("panels/AFC.py\n")
        self.fake("cp", 'case "$*" in *AFC_menu.conf*) exit 1;; esac\nexec /bin/cp "$@"')
        self.run_script("install", "--remove-official", failure=True)
        self.assertEqual(original.read_text(), "panel")
        self.assertEqual(menu.read_text(), "menu")
        self.assertEqual(self.conf.read_text(), "[include AFC_menu.conf]\n")
        self.assertEqual(self.exclude.read_text(), "panels/AFC.py\n")
        self.assertFalse(self.panel.is_symlink())

    def test_reinstall_does_not_overwrite_replacement(self):
        self.run_script()
        self.panel.unlink()
        self.panel.write_text("manual replacement")
        self.run_script("install", failure=True)
        self.assertEqual(self.panel.read_text(), "manual replacement")

    def test_legacy_created_record_preserves_edits_after_upgrade(self):
        self.run_script()
        manifest = self.cfg / "AFC_Touch/unmodified_backups/manifest.tsv"
        records = [line.split("\t") for line in manifest.read_text().splitlines()]
        for row in records:
            if row[0] == "CREATED":
                row[4] = "-"
        manifest.write_text("".join("\t".join(row) + "\n" for row in records))
        self.conf.write_text(self.conf.read_text() + "[printer Original]\n")
        self.run_script()
        self.run_script("uninstall")
        self.assertEqual(self.conf.read_text(), "[printer Original]\n")

    def test_bad_backup_content_is_detected_even_when_copy_reports_success(self):
        old = self.ks / "panels/AFC.py"
        old.write_text("original")
        self.fake("cp", 'echo truncated > "${!#}"')
        self.run_script("install", "--remove-official", failure=True)
        self.assertEqual(old.read_text(), "original")

    def test_symlinked_config_preserved(self):
        actual = self.home / "my-config"
        actual.write_text("[main]\n")
        self.conf.symlink_to(actual)
        self.run_script()
        self.assertTrue(self.conf.is_symlink())
        self.assertIn("[include afc_lite_menu.conf]", actual.read_text())
        self.run_script("uninstall")
        self.assertTrue(self.conf.is_symlink())
        self.assertEqual(actual.read_text(), "[main]\n")

    def test_verified_migration_and_clean_removal(self):
        original = self.ks / "panels/AFC.py"
        original.write_text("panel")
        self.conf.write_text("[include AFC_menu.conf]\n[main]\n")
        self.run_script("install", "--remove-official")
        backup = next((self.cfg / "AFC_Touch").glob("official_addon_backup_*/AFC.py"))
        self.assertEqual(backup.read_text(), "panel")
        self.assertFalse(original.exists())
        self.run_script("uninstall")
        self.assertEqual(self.conf.read_text(), "[main]\n")
