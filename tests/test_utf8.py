from __future__ import annotations
import hashlib
import os
import subprocess
import tempfile
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class TextCodecTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temporary = tempfile.TemporaryDirectory(prefix="multimail-codec-")
        cls.addClassCleanup(cls.temporary.cleanup)
        cls.binary = Path(cls.temporary.name) / "textcodec-test"
        subprocess.run(["g++", "-std=c++98", "-Wall", "-Wextra", "-pedantic", "-g",
                        str(ROOT / "tests/test_textcodec.cc"), str(ROOT / "mmail/textcodec.cc"),
                        "-o", str(cls.binary)], check=True, capture_output=True, text=True)

    def test_cpp_text_and_conference_modes(self):
        result = subprocess.run([str(self.binary)], env={**os.environ, "LC_ALL": "C.UTF-8"},
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_real_infoline_utf8_bodies_without_modifying_archive(self):
        packet = ROOT / "INFOLINE.qwk"
        before = hashlib.sha256(packet.read_bytes()).digest()
        with zipfile.ZipFile(packet) as archive:
            data = archive.read("messages.dat")
        offset = 128
        total = valid = malformed = 0
        while offset + 128 <= len(data):
            header = data[offset:offset + 128]
            blocks = int(header[116:122].strip())
            if int.from_bytes(header[123:125], "little") == 161:
                body = data[offset + 128:offset + blocks * 128]
                decoded = subprocess.run([str(self.binary), "decode"], input=body, capture_output=True, check=True).stdout
                total += 1
                try:
                    decoded.decode("utf-8")
                    valid += 1
                except UnicodeDecodeError:
                    malformed += 1
            offset += blocks * 128
        self.assertGreater(total, 0)
        self.assertEqual(valid + malformed, total)
        self.assertGreater(valid, malformed)
        self.assertGreater(malformed, 0)
        self.assertEqual(hashlib.sha256(packet.read_bytes()).digest(), before)
