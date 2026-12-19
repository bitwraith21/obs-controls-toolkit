"""Exercise the same local HTTP routes as the Video Rundown dock."""
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
import io
import json
from pathlib import Path
import sys
import threading
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "video-rundown"))
import video_rundown as rundown


class DockActions(unittest.TestCase):
    def setUp(self):
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), rundown.Handler)
        self.addCleanup(self.server.server_close)
        thread = threading.Thread(target=self.server.serve_forever, args=(0.02,), daemon=True)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(self.server.shutdown)
        host = f"127.0.0.1:{self.server.server_port}"
        for key, value in (("HOST", host), ("ORIGIN", "http://" + host), ("state", rundown.state.copy())):
            original = patch.object(rundown, key, value)
            original.start()
            self.addCleanup(original.stop)

    def post(self, path, action, **fields):
        connection = HTTPConnection(rundown.HOST, timeout=3)
        self.addCleanup(connection.close)
        connection.request("POST", path, json.dumps(dict(action=action, **fields)),
                           {"Origin": rundown.ORIGIN, "X-Rundown": rundown.TOKEN})
        response = connection.getresponse()
        return response.status, json.loads(response.read())

    def test_setup_and_adoption_reach_obs_handler(self):
        with patch.object(rundown, "setup") as setup:
            for adopt in (False, True):
                self.assertEqual(self.post("/action", "setup", adopt_existing=adopt), (200, {}))
                setup.assert_called_with(adopt_existing=adopt)

    def test_update_check_and_rundown_are_independent(self):
        with patch.object(rundown, "toolkit_updates") as updates:
            updates.check.return_value = {"available": False}
            self.assertEqual(self.post("/toolkit-updates", "check"), (200, {"available": False}))
            updates.check.assert_called_once_with()
        with patch.object(rundown, "save_json") as save:
            self.assertEqual(self.post("/action", "auto", value=True), (200, {}))
            save.assert_called_once()
            self.assertTrue(rundown.state["auto"])
        with patch.object(rundown, "QUEUE", []):
            self.assertEqual(self.post("/action", "play"), (400, {"error": "Select a video clip first."}))

    def test_setup_reports_the_failure_without_logging_payloads(self):
        rejected = rundown.obsws_python.error.OBSSDKRequestError("CreateInput", 605, "private details")
        for exc, status, expected in (
            (rejected, 503, "CreateInput (code 605)"),
            (ConnectionRefusedError(), 503, "WebSocket Server Settings"),
            (PermissionError(), 503, "local storage"),
            (RuntimeError("private details"), 500, "toolkit.log"),
        ):
            with self.subTest(error=exc), patch.object(rundown, "setup", side_effect=exc), \
                    patch("sys.stderr", new_callable=io.StringIO) as log:
                code, result = self.post("/action", "setup", extra="private details")
                self.assertEqual(code, status)
                self.assertIn(expected, result["error"])
                self.assertNotIn("private details", result["error"] + log.getvalue())
                if code == 500:
                    self.assertIn("RuntimeError", log.getvalue())


if __name__ == "__main__":
    unittest.main()
