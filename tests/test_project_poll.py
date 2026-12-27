"""Exercise the actual project GET route with synthetic, in-memory data."""
import json
import statistics
import threading
import time
import unittest
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from unittest.mock import patch

import backend


class ProjectPollTests(unittest.TestCase):
    def setUp(self):
        self.project = backend.fresh()
        self.project["media"] = [
            {"id": str(i), "type": "video", "analysis": {"note": "x" * 12000}}
            for i in range(100)
        ]
        self.project_patch = patch.object(backend, "PROJECT", self.project)
        self.project_patch.start()
        self.addCleanup(self.project_patch.stop)
        self.server = backend.ThreadingHTTPServer(("127.0.0.1", 0), backend.Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.url = f"http://127.0.0.1:{self.server.server_port}/api/project"
        self.params = dict(if_project=backend.MANAGER.current_id,
                           if_revision=backend.MANAGER.revision,
                           if_instance=backend.EDITOR_INSTANCE)

    def read(self, params=None):
        url = self.url + ("?" + urlencode(params) if params else "")
        request = Request(url)
        with urlopen(request, timeout=5) as response:
            return response.read()

    def test_plain_and_legacy_clients_still_receive_full_project(self):
        expected = json.loads(self.read())
        for params in ({}, {"if_revision": self.params["if_revision"]}):
            self.assertEqual(json.loads(self.read(params)), expected)
        self.assertEqual(len(expected["media"]), 100)

    def test_unchanged_does_not_compute_full_view(self):
        with patch.object(backend, "view", side_effect=AssertionError("unneeded view")):
            result = json.loads(self.read(self.params))
        self.assertTrue(result["_unchanged"])
        self.assertEqual(result["_revision"], self.params["if_revision"])
        self.assertNotIn("media", result)

    def test_changed_id_revision_instance_or_duplicates_returns_full(self):
        for key in self.params:
            with self.subTest(key=key):
                result = json.loads(self.read(dict(self.params, **{key:"stale"})))
                self.assertNotIn("_unchanged", result)
                self.assertEqual(len(result["media"]), 100)
        pairs = list(self.params.items()) + [("if_revision", self.params["if_revision"])]
        self.assertIn("media", json.loads(self.read(pairs)))

    def test_payload_and_timing(self):
        def measure(params):
            lengths, times = [], []
            for _ in range(12):
                t = time.perf_counter()
                body = self.read(params)
                times.append(time.perf_counter() - t)
                lengths.append(len(body))
            return lengths[0], statistics.median(times) * 1000
        self.read()
        self.read(self.params)
        baseline = measure(None)
        conditional = measure(self.params)
        self.assertLess(conditional[0], baseline[0] / 100)
        print(f"GET synthetic fixture: full={baseline[0]} bytes "
              f"median={baseline[1]:.3f} ms; unchanged={conditional[0]} bytes "
              f"median={conditional[1]:.3f} ms; 12 trials each")


if __name__ == "__main__":
    unittest.main()
