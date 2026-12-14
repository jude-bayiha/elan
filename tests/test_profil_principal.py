import contextlib
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import zipfile

from elan_dl import profil_principal as integration

SOURCE = Path(__file__).resolve().parents[1] / "firefox"


class ProfileTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.profile = self.root / "abc.default-release"
        self.profile.mkdir()
        self.prefs = self.profile / "prefs.js"
        self.prefs.write_bytes(b'user_pref("custom", true);\n')
        self.user = self.profile / "user.js"
        self.menu = self.root / "io.elan.Activer.desktop"
        self.state = self.root / "profil-principal.json"
        self.archive = self.root / "Elan-Firefox.zip"
        paths = patch.multiple(integration, MENU=self.menu, STATE=self.state)
        paths.start()
        self.addCleanup(paths.stop)
        silent = contextlib.redirect_stdout(io.StringIO())
        self.output = silent.__enter__()
        self.addCleanup(silent.__exit__, None, None, None)

    def test_choose_install_default_and_refuse_ambiguity(self):
        (self.root / "other").mkdir()
        (self.root / "other/prefs.js").touch()
        ini = self.root / "profiles.ini"
        ini.write_text("[Profile0]\nPath=other\nDefault=1\n[Profile1]\nPath=abc.default-release\n"
                       "[InstallABC]\nDefault=abc.default-release\nLocked=1\n")
        self.assertEqual(integration.default_profile([self.root]), self.profile)
        ini.write_text(ini.read_text() + "[InstallDEF]\nDefault=other\n")
        with self.assertRaises(ValueError):
            integration.default_profile([self.root])

    def test_package_and_remove(self):
        integration.prepare(self.profile, SOURCE, self.root)
        self.assertEqual(self.user.read_bytes(), integration.USER_JS)
        self.assertEqual(self.user.stat().st_mode & 0o777, 0o600)
        self.assertEqual(self.user.read_text().count('user_pref('), 1)
        self.assertNotIn("devtools", self.user.read_text())
        self.assertIn(integration.PAGE, self.menu.read_text())
        with zipfile.ZipFile(self.archive) as z:
            self.assertEqual(set(z.namelist()), set(integration.FILES))
            manifest = json.loads(z.read("manifest.json"))
            self.assertEqual(manifest["browser_specific_settings"]["gecko"]["id"], integration.ADDON_ID)
            self.assertEqual(manifest["incognito"], "not_allowed")
        with self.assertRaises(ValueError):
            integration.prepare(self.profile, SOURCE, self.root)
        integration.remove()
        self.assertFalse(any(p.exists() for p in (self.user, self.archive, self.menu, self.state)))
        self.assertEqual(self.prefs.read_bytes(), b'user_pref("custom", true);\n')

    def test_existing_user_settings_and_links_survive(self):
        for kind in ("file", "link"):
            if kind == "file":
                self.user.write_text("// personnel")
            else:
                self.user.symlink_to(self.prefs)
            before = self.user.read_bytes()
            integration.prepare(self.profile, SOURCE, self.root)
            integration.remove()
            self.assertEqual(self.user.read_bytes(), before)
            self.user.unlink()
        self.prefs.write_text(f'user_pref("{integration.PREF}", 5);\n')
        integration.prepare(self.profile, SOURCE, self.root)
        self.assertFalse(self.user.exists())
        integration.remove()
        self.assertEqual(self.prefs.read_text(), f'user_pref("{integration.PREF}", 5);\n')

    def test_refresh_managed_archive_only(self):
        integration.prepare(self.profile, SOURCE, self.root)
        prefs = self.user.stat()
        with patch.object(integration, "extension_zip", return_value=b"nouveau"):
            integration.refresh(SOURCE)
        self.assertEqual(self.archive.read_bytes(), b"nouveau")
        self.assertEqual(self.archive.stat().st_mode & 0o777, 0o600)
        self.assertEqual(self.user.stat(), prefs)
        integration.remove()
        self.assertFalse(self.archive.exists())
        integration.prepare(self.profile, SOURCE, self.root)
        self.archive.write_bytes(b"personnel")
        with self.assertRaises(ValueError):
            integration.refresh(SOURCE)
        self.assertEqual(self.archive.read_bytes(), b"personnel")

    def test_no_replacement_and_preserve_edits(self):
        self.archive.write_bytes(b"archive locale")
        with self.assertRaises(ValueError):
            integration.prepare(self.profile, SOURCE, self.root)
        self.assertFalse(self.user.exists())
        self.assertEqual(self.archive.read_bytes(), b"archive locale")
        self.archive.unlink()
        integration.prepare(self.profile, SOURCE, self.root)
        self.archive.write_bytes(b"autre fichier")
        self.prefs.write_text(f'user_pref("{integration.PREF}", 8);\n')
        integration.remove()
        self.assertEqual(self.archive.read_bytes(), b"autre fichier")
        self.assertIn("about:config", self.output.getvalue())
