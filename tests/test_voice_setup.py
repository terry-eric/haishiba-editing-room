"""No network, GPU or installed voice data needed."""
import hashlib
from io import BytesIO
import os
import sys
import threading
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import voice_setup as setup
import voice_studio


class Response(BytesIO):
    def __init__(self, data, start=None):
        super().__init__(data)
        self.status = 200 if start is None else 206
        self.headers = {} if start is None else {"Content-Range": f"bytes {start}-{start+len(data)-1}/10"}


class SetupTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.dest = self.folder / setup.TORCH_FILE
        self.part = self.dest.with_suffix(".part")
        self.data = b"0123456789"
        self.job = {}
        for p in (patch.object(setup, "TORCH_BYTES", len(self.data)),
                  patch.object(setup, "TORCH_SHA256", hashlib.sha256(self.data).hexdigest()),
                  patch.object(setup.time, "sleep"),
                  patch.object(setup.urllib.request, "urlopen")):
            self.request = p.start()
            self.addCleanup(p.stop)

    def install(self):
        return setup.torch_wheel(self.folder, self.job)

    def test_resume_then_reuse_verified_download(self):
        self.request.side_effect = [Response(self.data[:3]), OSError("offline"), Response(self.data[3:], 3)]
        self.assertEqual(self.install().read_bytes(), self.data)
        self.assertEqual(self.request.call_args.args[0].get_header("Range"), "bytes=3-")
        self.assertFalse(self.part.exists())
        self.assertEqual(self.install(), self.dest)
        self.assertEqual(self.request.call_count, 3)

    def test_server_ignores_range(self):
        self.part.write_bytes(self.data[:6])
        self.request.return_value = Response(self.data)
        self.assertEqual(self.install().read_bytes(), self.data)

    def test_corrupt_download_never_installed(self):
        self.request.return_value = Response(b"x" * 10)
        with self.assertRaisesRegex(RuntimeError, "校驗"):
            self.install()
        self.assertFalse(self.part.exists())
        self.assertFalse(self.dest.exists())

    def test_bad_range_preserves_partial_file(self):
        self.part.write_bytes(self.data[:2])
        self.request.side_effect = [Response(self.data[5:], 5) for i in range(3)]
        with self.assertRaisesRegex(RuntimeError, "中斷"):
            self.install()
        self.assertEqual(self.part.read_bytes(), self.data[:2])

    def test_long_path_error_is_actionable(self):
        job = {"cancel": threading.Event()}
        command = [sys.executable, "-c", "import sys;sys.exit('Windows Long Path support')"]
        with self.assertRaisesRegex(RuntimeError, "安裝路徑過長"):
            voice_studio.worker(job, command, self.folder / "install.log", 10)

    @unittest.skipUnless(os.name == "nt", "Windows-only path handling")
    def test_extended_path(self):
        local = str(self.folder / "Scripts" / "python.exe")
        extended = setup.pip_executable(local)
        self.assertEqual(extended, "\\\\?\\" + local)
        self.assertEqual(setup.pip_executable(extended), extended)
        self.assertEqual(setup.pip_executable(r"\\host\share\python.exe"), r"\\?\UNC\host\share\python.exe")
