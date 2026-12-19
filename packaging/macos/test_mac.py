"""Exercise the installer transaction without touching a real OBS profile."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import mac_setup as mac


class MacInstallTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name).resolve()
        self.base = root / "OBS Control Toolkit"
        self.app = self.base / "App"
        self.config = root / "obs-studio"
        self.scene = self.config / "basic/scenes/Test.json"
        self.scene.parent.mkdir(parents=True)
        self.original = {"sources": [{"name": "Guest"}], "modules": {"scripts-tool": [{"path": "other.lua"}]}}
        self.scene.write_text(json.dumps(self.original))
        self.ini = self.config / "user.ini"
        self.ini.write_text('[BasicWindow]\nExtraBrowserDocks=[{"title":"Original","url":"https://example.org"}]\n')
        self.ws = self.config / "plugin_config/obs-websocket/config.json"
        self.ws.parent.mkdir(parents=True)
        self.ws.write_text('{"server_enabled":true,"server_password":"existing"}')
        self.saved = self.base / "Rundown/graphics.json"
        self.saved.parent.mkdir(parents=True)
        self.saved.write_text("keep")
        self.payload = root / "payload"
        self.payload.mkdir()
        (self.payload / mac.MARKER).write_text("1.7.0")
        self.enterContext(patch.object(mac, "PAYLOAD", self.payload))
        self.enterContext(patch.object(mac.setup, "ROOT", self.app))
        self.closed = self.enterContext(patch.object(mac.setup, "require_obs_closed"))
        self.runtime = self.enterContext(patch.object(mac, "check_runtime"))
        self.enterContext(patch.dict(sys.modules, {"send2trash": None}))

    def run_setup(self, remove=False):
        changes, _, _, _ = mac.setup.plan(self.config, uninstall=remove, rundown_data=self.saved.parent)
        mac.apply(self.base, self.config, changes, remove)

    def test_install_update_uninstall(self):
        self.run_setup()
        self.run_setup()
        self.assertEqual(len(mac.setup.read_docks(self.ini.read_bytes())[1]), 6)
        scene = json.loads(self.scene.read_bytes())
        scripts = scene["modules"]["scripts-tool"]
        self.assertEqual(len(scripts), 2)
        self.assertEqual(scripts[1]["settings"]["toolkit_rundown_data"], str(self.saved.parent))
        self.assertTrue(list((self.config / "toolkit-setup-backups").glob("*/user.ini")))
        self.run_setup(True)
        self.assertEqual(json.loads(self.scene.read_bytes()), self.original)
        self.assertEqual(len(mac.setup.read_docks(self.ini.read_bytes())[1]), 1)
        self.assertEqual(json.loads(self.ws.read_bytes())["server_password"], "existing")
        self.assertEqual(self.saved.read_text(), "keep")
        self.assertFalse(self.app.exists())

    def test_rollback(self):
        self.run_setup()
        (self.payload / mac.MARKER).write_text("next")
        with patch.object(mac.setup, "apply_changes", side_effect=ValueError("changed")), self.assertRaises(ValueError):
            self.run_setup()
        self.assertEqual((self.app / mac.MARKER).read_text(), "1.7.0")

    def test_preflight(self):
        before = self.ini.read_bytes()
        self.runtime.side_effect = RuntimeError("missing library")
        with self.assertRaises(RuntimeError):
            self.run_setup()
        self.runtime.side_effect = None
        self.closed.side_effect = ValueError("OBS is open")
        with self.assertRaises(ValueError):
            self.run_setup()
        self.assertFalse(self.app.exists())
        self.assertEqual(self.ini.read_bytes(), before)

    def test_unrelated_folder(self):
        self.app.mkdir()
        with self.assertRaisesRegex(ValueError, "unrecognized"):
            self.run_setup()
        self.assertTrue(self.app.exists())


if __name__ == "__main__":
    unittest.main()
