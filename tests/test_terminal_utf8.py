from __future__ import annotations
import hashlib
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from terminal_driver import Terminal
from terminal_fixture import FROM, SENTENCE, prepare

ROOT = Path(__file__).resolve().parents[1]


class TerminalUtf8Tests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="multimail-terminal-")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def start(self, enabled=False, editor="vim"):
        packet = prepare(self.root, editor, enabled)
        terminal = Terminal(ROOT / "mm", self.root, packet)
        self.addCleanup(terminal.close)
        terminal.read(.6)
        return terminal

    def open_message(self, terminal):
        terminal.send(b"\r"); terminal.send(b"\r")
        self.assertIsNone(terminal.process.poll(), bytes(terminal.output[-2000:]))

    def archive_message(self):
        packets = list((self.root / "up").glob("*.rep"))
        self.assertEqual(len(packets), 1)
        with zipfile.ZipFile(packets[0]) as archive:
            name = next(n for n in archive.namelist() if n.lower().endswith(".msg"))
            data = archive.read(name)
        self.assertEqual(len(data) % 128, 0)
        header = data[128:256]
        self.assertEqual(int.from_bytes(header[123:125], "little"), 161)
        for field in (header[21:46], header[46:71], header[71:96]): field.decode("utf-8")
        self.assertEqual(int(header[116:122]), (len(data)-128)//128)
        self.assertIn(SENTENCE.encode(), data)
        self.assertNotIn(b"\xef\xbb\xbf", data)
        return data

    def test_session_toggle_and_unicode_ansi_display(self):
        t = self.start()
        attributes = t.attributes()
        original = (self.root / ".mmailrc").read_bytes()
        # Select the focused conference rather than the final row painted.
        t.send(b"\x15")
        self.open_message(t)
        self.assertIn(SENTENCE, t.screen())
        self.assertIn("あいうえお", t.screen())
        self.assertIn("Malformed: �", t.screen())
        t.send(b"v")
        self.assertIn(SENTENCE, t.screen())
        self.assertIn("Červená řádka", t.screen())
        self.assertIn("あいうえお", t.screen())
        t.send(b"q"); t.send(b"\x15")
        self.assertNotIn(SENTENCE, t.screen())
        t.send(b"\x15")
        self.assertIn(SENTENCE, t.screen())
        self.assertEqual((self.root / ".mmailrc").read_bytes(), original)
        self.assertEqual(t.attributes(), attributes)
        t.send(b"q"); t.send(b"q"); t.send(b"q")
        self.assertEqual(t.process.wait(timeout=3), 0)
        self.assertEqual(t.attributes(), t.initial_attributes)

    def test_encoding_switch_forces_complete_repaint(self):
        t = self.start()
        self.open_message(t)
        # Model physical glyph debris which curses believes is already blank.
        def switch():
            t.output.extend(b"\x1b[11;82HSTALE_GLYPHS")
            changed = t.send(b"\x15")
            self.assertIn(b"\x1b[2J", changed)
            self.assertNotIn("STALE_GLYPHS", t.screen())
        switch()
        self.assertIn(SENTENCE, t.screen())
        expected = t.screen().splitlines()[6:23]
        switch()
        self.assertNotIn(SENTENCE, t.screen())
        switch()
        self.assertEqual(t.screen().splitlines()[6:23], expected)
        t.send(b"v")
        switch()
        switch()
        self.assertIn(SENTENCE, t.screen())
        self.assertIn("あいうえお", t.screen())

    def test_repeated_switches_match_fresh_encoding_views(self):
        for long_headers in (False, True):
            for ansi in (False, True):
                views = {}
                sessions = []
                for enabled in (False, True):
                    root = self.root / f"{long_headers}-{ansi}-{enabled}"
                    packet = prepare(root, enabled=enabled,
                                     subject=SENTENCE * (5 if long_headers else 1),
                                     sender=FROM * (5 if long_headers else 1))
                    t = Terminal(ROOT / "mm", root, packet)
                    self.addCleanup(t.close); t.read(.5); self.open_message(t)
                    if ansi: t.send(b"v")
                    views[enabled] = t.screen().splitlines()[1:]
                    sessions.append(t)
                t = sessions[0]
                for cycle in range(20):
                    for enabled in (True, False):
                        t.send(b"\x15", .06)
                        self.assertEqual(t.screen().splitlines()[1:], views[enabled],
                                         (long_headers, ansi, cycle, enabled))

    def test_switching_scrolled_ansi_never_leaves_view_past_end(self):
        packet = prepare(self.root, lines=40)
        t = Terminal(ROOT / "mm", self.root, packet)
        self.addCleanup(t.close); t.read(.5); self.open_message(t); t.send(b"v")
        for cycle in range(12):
            t.send(b"\x1bOF", .05)
            t.send(b"\x15", .06)
            self.assertIn(SENTENCE, t.screen(), cycle)
            self.assertIn("あいうえお", t.screen(), cycle)
            if cycle == 0: expected = t.screen().splitlines()[1:]
            self.assertEqual(t.screen().splitlines()[1:], expected, cycle)
            t.send(b"\x15", .06)

    def test_vim_reply_packet_and_reopened_reply(self):
        editor = ('vim -Nu NONE -n -i NONE -es --cmd "set encoding=utf-8 fileencodings=utf-8" '
                  '-c "call append(line(\'$\'), \'' + SENTENCE + '\')" -c "wq"')
        t = self.start(True, editor)
        self.open_message(t)
        t.send(b"r"); t.send(b"\r"); t.send(b"\r",.8)
        self.assertNotIn("CONVERSION ERROR", bytes(t.output).decode("utf-8",errors="replace"))
        data = self.archive_message()
        self.assertIn(b"Subject: Re: " + SENTENCE.encode(), data)
        self.assertIn(b"To: " + FROM.encode(), data)
        self.assertIn(b"\x01CHRS: UTF-8 4\xe3", data)
        self.assertIn(b"\xe3--- MultiMail/Linux v0.51.1 UTF-8\xe3", data)
        drafts = list(self.root.glob("work*/tmp*.txt"))
        self.assertTrue(drafts)
        for draft in drafts:
            self.assertIn(SENTENCE, draft.read_bytes().decode("utf-8"))
        t.send(b"q"); t.send(b"q"); t.send(b"\x1bOH"); t.send(b"\r"); t.send(b"\r")
        self.assertIn(SENTENCE, t.screen())
        self.assertIn(FROM, t.screen())
        t.send(b"q"); t.send(b"q"); t.send(b"q")
        self.assertEqual(t.process.wait(timeout=3), 0)
        t.close()
        restarted = Terminal(ROOT / "mm", self.root, self.root / "down" / "testbbs.qwk")
        self.addCleanup(restarted.close)
        restarted.read(.6)
        self.assertIn("Existing replies found", restarted.screen())
        restarted.send(b"\r"); restarted.send(b"\x1bOH")
        self.open_message(restarted)
        self.assertIn(SENTENCE, restarted.screen())
        self.assertIn(FROM, restarted.screen())

    def test_editor_terminal_changes_are_restored(self):
        script = self.root / "terminal-editor.py"
        script.write_text("import pathlib,subprocess,sys\n"
                          "subprocess.run(['stty','echo','icanon','opost'],check=True)\n"
                          "p=pathlib.Path(sys.argv[-1])\n"
                          "p.write_bytes(p.read_bytes()+b'\\nChanged by editor\\n')\n")
        t = self.start(True, f"{sys.executable} {script}")
        self.open_message(t)
        attributes = t.attributes()
        t.send(b"r"); t.send(b"\r"); t.send(b"\r", .5)
        self.archive_message()
        self.assertEqual(t.attributes(), attributes)
        t.send(b"\x15"); t.send(b"q"); t.send(b"q"); t.send(b"q")
        self.assertEqual(t.process.wait(timeout=3), 0)
        self.assertEqual(t.attributes(), t.initial_attributes)

    def test_unicode_header_keyboard_and_backspace(self):
        editor = ('vim -Nu NONE -n -i NONE -es --cmd "set encoding=utf-8 fileencodings=utf-8" '
                  '-c "call setline(1, \'' + SENTENCE + '\')" -c "wq"')
        t = self.start(True, editor)
        self.open_message(t)
        t.send(b"e"); t.send(b"\r")
        t.send("ď".encode()+b"\x7f"+SENTENCE.encode()+b"\r",.8)
        self.assertIn(b"Subject: " + SENTENCE.encode(), self.archive_message())

    def test_utf8_reply_to_legacy_conference_is_not_lossy(self):
        editor = ('vim -Nu NONE -n -i NONE -es --cmd "set encoding=utf-8 fileencodings=utf-8" '
                  '-c "call append(line(\'$\'), \'Changed\')" -c "wq"')
        t = self.start(True, editor)
        self.open_message(t)
        t.send(b"r"); t.send(b"\x1bOF"); t.send(b"\r"); t.send(b"\r", .6)
        self.assertIn("cannot represent", t.screen())
        self.assertFalse(list((self.root / "up").glob("*.rep")))
        drafts = list(self.root.glob("work*/tmp*.txt"))
        self.assertTrue(any(SENTENCE in p.read_text(encoding="utf-8") for p in drafts))

    def test_editor_bom_is_removed_from_saved_utf8_reply(self):
        script = self.root / "bom-editor.py"
        script.write_text("import pathlib,sys\n"
                          "p=pathlib.Path(sys.argv[-1])\n"
                          "p.write_bytes(bytes([239,187,191])+p.read_bytes()+b'\\nChanged\\n')\n")
        t = self.start(True, f"{sys.executable} {script}")
        self.open_message(t)
        t.send(b"r"); t.send(b"\r"); t.send(b"\r", .5)
        self.archive_message()

    def test_legacy_signature_is_converted_in_utf8_reply(self):
        signature = self.root / "signature.txt"
        signature.write_bytes(b"Signature caf\xe9\n")
        script = self.root / "signature-editor.py"
        script.write_text("import pathlib,sys\n"
                          "p=pathlib.Path(sys.argv[-1])\n"
                          "p.write_bytes(p.read_bytes()+b'\\nChanged\\n')\n")
        packet = prepare(self.root, f"{sys.executable} {script}", True)
        configuration = self.root / ".mmailrc"
        configuration.write_text(configuration.read_text()+f"\nsignature: {signature}\n")
        t = Terminal(ROOT / "mm", self.root, packet)
        self.addCleanup(t.close)
        t.read(.6); self.open_message(t)
        t.send(b"r"); t.send(b"\r"); t.send(b"\r", .5)
        self.assertIn("Signature café".encode(), self.archive_message())

    def test_legacy_conference_remains_readable_after_utf8_view(self):
        t = self.start(True)
        self.open_message(t)
        self.assertIn(SENTENCE, t.screen())
        t.send(b"q"); t.send(b"q"); t.send(b"\x1bOF")
        self.open_message(t)
        self.assertIn("Legacy café", t.screen())
        self.assertNotIn("UTF-8", t.screen().splitlines()[1])

    def test_cp437_console_in_wide_build_and_mixed_color_ansi(self):
        t = self.start()
        t.send(b"c")
        t.send(b"\x1bOF"); self.open_message(t)
        self.assertIn("Legacy café", t.screen())
        t.send(b"v")
        self.assertIn("Legacy café", t.screen())
        self.assertIn("Red café", t.screen())

    def test_legacy_reply_still_uses_cp437_bytes(self):
        script = self.root / "legacy-editor.py"
        script.write_text("import pathlib,sys\n"
                          "p=pathlib.Path(sys.argv[-1])\n"
                          "p.write_bytes(p.read_bytes()+b'\\nLegacy caf\\xe9\\n')\n")
        t = self.start(False, f"{sys.executable} {script}")
        t.send(b"\x1bOF"); self.open_message(t)
        t.send(b"r"); t.send(b"\r"); t.send(b"\r", .5)
        packets = list((self.root / "up").glob("*.rep"))
        self.assertEqual(len(packets), 1)
        with zipfile.ZipFile(packets[0]) as archive:
            data = archive.read(next(n for n in archive.namelist() if n.lower().endswith(".msg")))
        self.assertEqual(len(data) % 128, 0)
        self.assertEqual(int.from_bytes(data[251:253], "little"), 101)
        self.assertIn(b"Legacy caf\x82", data)
        self.assertNotIn(b"CHRS: UTF-8", data)
        self.assertIn(b"\xe3--- MultiMail/Linux v0.51.1 UTF-8\xe3", data)

    def test_failed_editor_retains_unqueued_draft(self):
        t = self.start(True, "false")
        self.open_message(t)
        t.send(b"r"); t.send(b"\r"); t.send(b"\r",2.5)
        self.assertIn("Editor failed", t.screen())
        self.assertFalse(list((self.root / "up").glob("*.rep")))
        self.assertTrue(list(self.root.glob("work*/tmp*.txt")))

    def test_invalid_editor_output_retains_unqueued_draft(self):
        script = self.root / "bad-editor.py"
        script.write_text("import pathlib,sys\npathlib.Path(sys.argv[-1]).write_bytes(bytes([255]))\n")
        t = self.start(True, f"{sys.executable} {script}")
        self.open_message(t)
        t.send(b"r"); t.send(b"\r"); t.send(b"\r",.6)
        self.assertIn("invalid UTF-8", t.screen())
        self.assertFalse(list((self.root / "up").glob("*.rep")))
        self.assertTrue(any(p.read_bytes().startswith(b"\xff") for p in self.root.glob("work*/tmp*.txt")))
        t.send(b"\r"); t.send(b"q"); t.send(b"q"); t.send(b"q")
        self.assertEqual(t.process.wait(timeout=3), 0)
        self.assertTrue(any(p.read_bytes().startswith(b"\xff") for p in self.root.glob("work*/tmp*.txt")))

    def test_real_infoline_reading_preserves_original_archive(self):
        source = ROOT / "INFOLINE.qwk"
        checksum = hashlib.sha256(source.read_bytes()).digest()
        prepare(self.root)
        packet = self.root / "down" / "infoline.qwk"
        shutil.copyfile(source, packet)
        config = self.root / ".mmailrc"
        config.write_text(config.read_text()+"\nUtf8Conferences: INFOLINE/161\n",encoding="utf-8")
        t = Terminal(ROOT / "mm", self.root, packet)
        self.addCleanup(t.close)
        t.read(1.5)
        t.send(b"n"); t.send(b"\x1bOF"); self.open_message(t)
        self.assertIn("UTF-8", t.screen().splitlines()[1])
        self.assertIsNone(t.process.poll())
        unicode_frame = t.screen().splitlines()[1:]
        legacy_root = self.root / "fresh-legacy"
        legacy_packet = prepare(legacy_root)
        legacy_packet = legacy_root / "down" / "infoline.qwk"
        shutil.copyfile(source, legacy_packet)
        legacy = Terminal(ROOT / "mm", legacy_root, legacy_packet)
        self.addCleanup(legacy.close); legacy.read(1.5)
        legacy.send(b"n"); legacy.send(b"\x1bOF"); self.open_message(legacy)
        legacy_frame = legacy.screen().splitlines()[1:]
        for cycle in range(12):
            t.send(b"\x15", .06)
            self.assertEqual(t.screen().splitlines()[1:], legacy_frame, ("reader", cycle, False))
            t.send(b"\x15", .06)
            self.assertEqual(t.screen().splitlines()[1:], unicode_frame, ("reader", cycle, True))
        t.send(b"v"); legacy.send(b"v")
        unicode_frame = t.screen().splitlines()[1:]
        legacy_frame = legacy.screen().splitlines()[1:]
        for cycle in range(12):
            t.send(b"\x15", .06)
            self.assertEqual(t.screen().splitlines()[1:], legacy_frame, ("ANSI", cycle, False))
            t.send(b"\x15", .06)
            self.assertEqual(t.screen().splitlines()[1:], unicode_frame, ("ANSI", cycle, True))
        self.assertEqual(hashlib.sha256(source.read_bytes()).digest(), checksum)
