"""Exercise the real installer scripts with an isolated Linux home and no services."""

import hashlib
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

    def test_shared_installer_script_syntax(self):
        # bash -n on the entry points does not parse sourced files.
        subprocess.run(["bash", "-n", str(SCRIPTS / "common.sh")], env=self.env, check=True)

    def run_script(self, name="install", *args, failure=False):
        result = subprocess.run(["bash", str(SCRIPTS / (name + ".sh")), *args],
                                stdin=subprocess.DEVNULL, cwd=self.home, env=self.env,
                                text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                timeout=20)
        self.assertEqual(result.returncode != 0, failure, result.stdout)
        self.assertFalse((self.home / "unexpected-sudo").exists())
        return result.stdout

    def test_restrictive_config_modes_survive_backup_reinstall_and_restore(self):
        originals = {self.conf: ("[main]\n", 0o600), self.moon: ("[server]\n", 0o640)}
        for path, (content, mode) in originals.items():
            path.write_text(content)
            path.chmod(mode)
        self.run_script()
        self.run_script()
        snapshots = self.cfg / "AFC_Touch/unmodified_backups"
        self.assertEqual(snapshots.stat().st_mode & 0o077, 0)
        for path, (_, mode) in originals.items():
            self.assertEqual(path.stat().st_mode & 0o777, mode)
            backup = next((snapshots / "files").glob("*_" + path.name))
            self.assertEqual(backup.stat().st_mode & 0o777, mode)
        self.run_script("uninstall")
        saved = next(self.cfg.glob("AFC_Touch_backup_*"))
        self.assertEqual(saved.stat().st_mode & 0o077, 0)
        for path, (content, mode) in originals.items():
            self.assertEqual(path.read_text(), content)
            self.assertEqual(path.stat().st_mode & 0o777, mode)

    def test_legacy_backup_cannot_widen_private_config_on_restore(self):
        self.conf.write_text("[include afc_lite_menu.conf]\n\n[main]\n")
        self.conf.chmod(0o600)
        self.run_script()
        files = self.cfg / "AFC_Touch/unmodified_backups/files"
        backup = next(files.glob("*_KlipperScreen.conf"))
        self.assertEqual(backup.stat().st_mode & 0o777, 0o600)
        backup.chmod(0o644)
        self.run_script("uninstall")
        self.assertEqual(self.conf.read_text(), "[main]\n")
        self.assertEqual(self.conf.stat().st_mode & 0o777, 0o600)

    def test_failed_service_restart_is_reported_without_killing_screen(self):
        self.fake("systemctl", '[[ "${!#}" == KlipperScreen.service ]] && echo KlipperScreen.service')
        self.fake("sudo", 'echo "$*" >> "$HOME/calls"; exit 1')
        for script in ("install", "uninstall"):
            with self.subTest(script=script):
                log = self.run_script(script, failure=True)
                self.assertIn("Failed to restart KlipperScreen.service", log)
                self.assertNotIn("Done!", log)
                self.assertNotIn("uninstalled cleanly", log)
                self.assertNotIn("restarted KlipperScreen.service", log)
        self.assertEqual((self.home / "calls").read_text().splitlines(),
                         ["systemctl restart KlipperScreen.service"] * 2)

    def test_service_detection_and_successful_restart(self):
        self.assertIn("restart KlipperScreen manually", self.run_script())
        self.fake("systemctl", '[[ "${!#}" == klipperscreen.service ]] && echo klipperscreen.service')
        self.fake("sudo", 'echo "$*" >> "$HOME/calls"')
        self.assertIn("Restarted klipperscreen.service", self.run_script())
        self.assertEqual((self.home / "calls").read_text().splitlines(), ["systemctl restart klipperscreen.service"])

    def test_failed_moonraker_restart_leaves_a_restorable_backup(self):
        self.moon.write_text("[server]\n")
        self.fake("systemctl", '[[ "${!#}" == moonraker.service ]] && echo moonraker.service')
        self.fake("sudo", "exit 1")
        self.assertIn("Failed to restart moonraker.service", self.run_script(failure=True))
        self.assertIn("Failed to restart moonraker.service", self.run_script("uninstall", failure=True))
        self.assertEqual(self.moon.read_text(), "[server]\n")

    def runtime_paths(self, **env):
        # A fresh KlipperScreen process does not inherit inline installer variables.
        clean = {k: v for k, v in self.env.items() if not k.endswith("_DIR")}
        code = ("from ks_includes.afc_lite.config_csv import brands_csv_path; "
                "from ks_includes.afc_lite.settings import default_settings_path; "
                "print(brands_csv_path()); print(default_settings_path())")
        paths = subprocess.check_output([sys.executable, "-c", code], cwd=self.ks,
                                        env={**clean, **env}, text=True)
        return [Path(path) for path in paths.splitlines()]

    def test_installed_runtime_finds_custom_config_without_installer_environment(self):
        custom = self.home / "second printer/config"
        self.env["PRINTER_CONFIG_DIR"] = str(custom)
        self.run_script()
        self.run_script()
        folder = custom / "AFC_Touch"
        self.assertEqual(self.runtime_paths(), [folder / "brands.csv", folder / "settings.cfg"])
        self.assertTrue(all(p.is_file() for p in self.runtime_paths()))
        other = self.home / "alternate"
        self.assertEqual(self.runtime_paths(AFC_TOUCH_CONFIG_DIR=str(other)),
                         [other / "brands.csv", other / "settings.cfg"])
        self.run_script("uninstall")
        self.assertEqual(list(self.helpers.parent.iterdir()), [])
        self.assertFalse(self.exclude.exists())

    def test_independent_preset_directory_and_runtime_environment(self):
        folder = self.home / "custom presets"
        self.env["AFC_TOUCH_CONFIG_DIR"] = str(folder)
        self.run_script()
        self.assertEqual(self.runtime_paths(), [folder / "brands.csv", folder / "settings.cfg"])
        self.run_script("uninstall")
        self.env.pop("AFC_TOUCH_CONFIG_DIR")
        self.run_script()
        self.assertEqual(self.runtime_paths()[1], self.cfg / "AFC_Touch/settings.cfg")
        self.assertEqual(self.runtime_paths(PRINTER_CONFIG_DIR=str(folder))[1], folder / "AFC_Touch/settings.cfg")

    def test_upgrading_old_exclude_rules_preserves_user_edits(self):
        self.env["PRINTER_CONFIG_DIR"] = str(self.home / "custom")
        for extra in ("", "custom.rule\n"):
            with self.subTest(extra=extra):
                self.run_script()
                # v0.1.0 only excluded panel, helpers and icon.
                old = "panels/afc_lite.py\nks_includes/afc_lite\nstyles/*/images/afc-lite.svg\n"
                manifest = self.home / "custom/AFC_Touch/unmodified_backups/manifest.tsv"
                digest = hashlib.sha256(self.exclude.read_bytes()).hexdigest()
                manifest.write_text(manifest.read_text().replace(digest, hashlib.sha256(old.encode()).hexdigest()))
                self.exclude.write_text(old + extra)
                self.run_script()
                self.run_script("uninstall")
                if extra:
                    self.assertEqual(self.exclude.read_text(), extra)
                else:
                    self.assertFalse(self.exclude.exists())

    def test_uninstall_with_wrong_config_dir_preserves_custom_installation(self):
        folder = self.home / "first printer"
        self.env["PRINTER_CONFIG_DIR"] = str(folder)
        self.run_script()
        self.env.pop("PRINTER_CONFIG_DIR")
        self.run_script("uninstall", failure=True)
        self.assertTrue(self.panel.is_symlink())
        self.assertEqual(self.runtime_paths()[1], folder / "AFC_Touch/settings.cfg")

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
        icons = self.ks / "afc_icons"
        icons.mkdir()
        (icons / "logo.svg").write_text("icon")
        menu = self.cfg / "AFC_menu.conf"
        menu.write_text("menu")
        icon_src = self.home / "AFC-Klipper-Screen-Add-On/icons/afc.svg"
        icon_src.parent.mkdir(parents=True)
        icon_src.write_text("official-svg")
        icon_link = self.ks / "styles/test/images/afc.svg"
        icon_link.symlink_to(icon_src)
        self.exclude.write_text("panels/AFC.py\n**/afc_icons\n")
        self.conf.write_text("[include AFC_menu.conf]\n[main]\n")
        self.run_script("install", "--disable-official")
        backup = next((self.cfg / "AFC_Touch").glob("official_addon_backup_*/AFC.py"))
        self.assertEqual(backup.read_text(), "panel")
        # Originals (including symlinks) remain intact in place; only [include AFC_menu.conf] is disabled.
        self.assertEqual(original.read_text(), "panel")
        self.assertEqual((icons / "logo.svg").read_text(), "icon")
        self.assertEqual(menu.read_text(), "menu")
        self.assertTrue(icon_link.is_symlink())
        self.assertEqual(os.readlink(icon_link), str(icon_src))
        self.assertIn("panels/AFC.py", self.exclude.read_text())
        self.assertIn("# [include AFC_menu.conf] # disabled by AFC Touch", self.conf.read_text())
        self.assertIn("[include afc_lite_menu.conf]", self.conf.read_text())
        self.assertNotIn("\n[include AFC_menu.conf]\n", "\n" + self.conf.read_text())
        # Reinstall is idempotent (no active include, no re-prompt, preserves backup & originals).
        self.assertIn("already backed up and disabled", self.run_script("install"))
        # User edits KlipperScreen.conf while AFC Touch is active; official file and symlink get removed.
        self.conf.write_text(self.conf.read_text() + "theme: custom\n")
        original.unlink()
        icon_link.unlink()
        self.run_script("uninstall")
        # Uninstall restores missing official files/symlinks, re-enables [include AFC_menu.conf],
        # preserves later user edits, and removes AFC Touch.
        self.assertEqual(original.read_text(), "panel")
        self.assertEqual((icons / "logo.svg").read_text(), "icon")
        self.assertEqual(menu.read_text(), "menu")
        self.assertTrue(icon_link.is_symlink())
        self.assertEqual(os.readlink(icon_link), str(icon_src))
        self.assertFalse(self.panel.is_symlink())
        self.assertEqual(self.conf.read_text(), "[include AFC_menu.conf]\n[main]\ntheme: custom\n")
        # Second uninstall leaves the restored official addon untouched.
        self.run_script("uninstall")
        self.assertEqual(self.conf.read_text(), "[include AFC_menu.conf]\n[main]\ntheme: custom\n")
        self.assertEqual(original.read_text(), "panel")

    def test_legacy_official_backup_restores_files_and_reenables_include(self):
        self.conf.write_text("[main]\n")
        self.run_script("install")
        # Simulate backup created by the previous installer (removed files + official_backup.log).
        off = self.cfg / "AFC_Touch/official_addon_backup_20260101_000000_abc123"
        off.mkdir()
        (off / "AFC.py").write_text("legacy panel")
        (off / "AFC_menu.conf").write_text("legacy menu")
        (off / "git_info_exclude").write_text("panels/AFC.py\n**/afc_icons\n")
        (off / "official_backup.log").write_text("Removed [include AFC_menu.conf] from " + str(self.conf) + "\n")
        self.run_script("uninstall")
        self.assertEqual((self.ks / "panels/AFC.py").read_text(), "legacy panel")
        self.assertEqual((self.cfg / "AFC_menu.conf").read_text(), "legacy menu")
        self.assertIn("[include AFC_menu.conf]", self.conf.read_text())
        self.assertIn("panels/AFC.py", self.exclude.read_text())
