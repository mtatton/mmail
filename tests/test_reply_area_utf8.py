"""Drive the real application through REPLY destination selection and switching."""
import hashlib
import tempfile
import unittest
import zipfile
from pathlib import Path

from terminal_driver import Terminal
from terminal_fixture import SENTENCE, prepare, replies

ROOT = Path(__file__).resolve().parents[1]
HOME, END, DOWN = b"\x1bOH", b"\x1bOF", b"\x1bOB"


class ReplyAreaUtf8Tests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="multimail-reply-")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def launch(self, packet):
        t = Terminal(ROOT / "mm", self.root, packet)
        self.addCleanup(t.close)
        t.read(.6)
        if "Existing replies found" in t.screen():
            t.send(b"\r")
        t.send(HOME)
        return t

    def start(self, conferences=(161,), enabled=False, readonly=False):
        packet = prepare(self.root, enabled=enabled)
        if readonly:
            with zipfile.ZipFile(packet) as archive:
                contents = {name: archive.read(name) for name in archive.namelist()}
            contents["toreader.ext"] = contents["toreader.ext"].replace(b"161 aOE", b"161 aOER")
            with zipfile.ZipFile(packet, "w") as archive:
                for name, data in contents.items(): archive.writestr(name, data)
        if conferences:
            replies(self.root, conferences)
        return self.launch(packet)

    def files(self):
        paths = [self.root / ".mmailrc", *self.root.glob("up/*.rep"), *self.root.glob("work*/tmp*.txt")]
        return {str(path.relative_to(self.root)): hashlib.sha256(path.read_bytes()).hexdigest() for path in paths}

    def mode(self, t, expected):
        line = next(line for line in t.screen().splitlines() if "Type:" in line)
        self.assertIn("[" + expected + "]", line)
        self.assertIn("QWKE replies", line)

    def switch(self, t, data=b"\x15"):
        t.output.extend(b"\x1b[11;82HSTALE_GLYPHS")
        output = t.send(data)
        self.assertIn(b"\x1b[2J", output)
        self.assertNotIn("STALE_GLYPHS", t.screen())

    def test_empty_reply_and_build_identity(self):
        t = self.start(())
        self.assertIn("MultiMail 0.51.1-utf8", t.screen().splitlines()[0])
        t.send(b"\x15")
        self.assertIn("REPLY is empty. Select a QWK conference or create a reply first.", t.screen())
        t.send(b"\r")
        t.send(DOWN); t.send(b"\x15"); t.send(b"\r"); t.send(b"\r")
        self.assertIn(SENTENCE, t.screen())
        self.assertIn("MultiMail 0.51.1-utf8", t.screen().splitlines()[0])
        t.send(b"v")
        self.assertIn("MultiMail 0.51.1-utf8", t.screen().splitlines()[0])
        self.assertIn(b"Version: 0.51\n", (self.root / ".mmailrc").read_bytes())

    def test_one_distinct_destination_repeats_without_changing_files(self):
        t = self.start((161, 161))
        original, attributes = self.files(), t.attributes()
        self.mode(t, "Legacy")
        legacy = t.screen().splitlines()[1:]
        self.switch(t)
        self.mode(t, "UTF-8")
        unicode = t.screen().splitlines()[1:]
        for _ in range(8):
            self.switch(t); self.assertEqual(t.screen().splitlines()[1:], legacy)
            self.switch(t); self.assertEqual(t.screen().splitlines()[1:], unicode)
        self.assertEqual(self.files(), original)
        self.assertEqual(t.attributes(), attributes)
        t.send(b"\r"); t.send(b"\r")
        self.assertIn(SENTENCE, t.screen())
        self.switch(t); self.assertNotIn(SENTENCE, t.screen())
        self.switch(t); self.assertIn(SENTENCE, t.screen())
        t.send(b"v")
        self.switch(t); self.assertNotIn(SENTENCE, t.screen())
        self.switch(t); self.assertIn(SENTENCE, t.screen())
        self.assertEqual(self.files(), original)

    def test_multiple_destinations_sorted_and_only_chosen_target_changes(self):
        t = self.start((161, 101), enabled=True)
        original = self.files()
        self.mode(t, "Mixed")
        t.send(b"\x15")
        popup = t.screen()
        self.assertLess(popup.index("[Legacy] 101"), popup.index("[UTF-8]  161"))
        self.switch(t, b"\r")  # sorted first target is 101
        self.mode(t, "UTF-8")
        t.send(b"\x15"); t.send(END); self.switch(t, b"\r")
        self.mode(t, "Mixed")  # only 161 was disabled
        t.send(b"\x15")
        popup = t.screen()
        self.assertIn("[UTF-8]  101", popup)
        self.assertIn("[Legacy] 161", popup)
        self.switch(t, b"\r")
        self.mode(t, "Legacy")
        self.assertEqual(self.files(), original)

    def test_cancel_preserves_area_filter_focus_counters_and_files(self):
        t = self.start((161, 101), enabled=True)
        t.send(b"^"); t.send(b"Legacy\r")
        self.assertIn(" | Legacy", t.screen())
        self.mode(t, "Mixed")
        expected, original = t.screen().splitlines()[1:], self.files()
        for cancel in (b"q", b"\x1b"):
            t.send(b"\x15"); t.send(END)
            t.output.extend(b"\x1b[11;82HSTALE_GLYPHS")
            output = t.send(cancel, 1.1 if cancel == b"\x1b" else .25)
            self.assertIn(b"\x1b[2J", output)
            self.assertEqual(t.screen().splitlines()[1:], expected)
        self.assertEqual(self.files(), original)
        t.send(b"\r")  # REPLY remains focused
        self.assertIn("Reply 161", t.screen())
        self.assertIn("Reply 101", t.screen())

    def test_focused_reply_uses_only_visible_destination(self):
        t = self.start((161, 101))
        t.send(b"\r"); t.send(b"^"); t.send(b"Reply 161\r")
        self.switch(t)
        self.assertNotIn("REPLY conference encoding", t.screen())
        t.send(b"\r"); self.assertIn(SENTENCE, t.screen())
        t.send(b"q")
        original = self.files()
        self.switch(t)
        self.assertIn(" | Reply 161", t.screen())
        self.assertIsNone(t.process.poll())
        self.assertEqual(self.files(), original)
        t.send(b"q"); t.send(HOME)
        self.mode(t, "Legacy")  # hidden 101 retains its original encoding

    def test_deleting_replies_updates_targets_until_empty(self):
        t = self.start((161, 101))
        t.send(b"\r"); t.send(HOME); t.send(b"k"); t.send(b"\r", .5)
        self.assertNotIn("Reply 161", t.screen())
        t.send(b"q"); t.send(HOME)
        self.switch(t); self.mode(t, "UTF-8")  # remaining target 101, no chooser
        t.send(b"\r"); t.send(b"k"); t.send(b"\r", .5)
        t.send(HOME); t.send(b"\x15")
        self.assertIn("REPLY is empty.", t.screen())

    def test_many_destinations_scroll_and_page_without_losing_selection(self):
        conferences = (161, 101, *range(200, 222))
        packet = prepare(self.root, conferences=conferences)
        replies(self.root, conferences)
        t = self.launch(packet)
        original = self.files()
        t.send(b"\x15")
        self.assertNotIn("221  Conference 221", t.screen())
        t.send(END)
        self.assertIn("221  Conference 221", t.screen())
        t.send(b"\x1b[5~")  # Page Up
        t.send(b"\x1b[5~")
        self.assertIn("101  Legacy", t.screen())
        t.send(b"\x1b[6~"); t.send(END)
        self.switch(t, b"\r")
        self.mode(t, "Mixed")
        t.send(b"\x15"); t.send(END)
        self.assertIn("[UTF-8]  221", t.screen())
        self.switch(t, b"q")
        self.assertEqual(self.files(), original)

    def test_readonly_destination_is_eligible_for_viewing(self):
        t = self.start(readonly=True)
        self.switch(t); self.mode(t, "UTF-8")
        t.send(b"\r"); t.send(b"\r")
        self.assertIn(SENTENCE, t.screen())

    def test_resize_closes_chooser_and_keeps_encoding_visible_at_minimum_width(self):
        t = self.start((161, 101), enabled=True)
        original = self.files()
        t.send(b"\x15"); t.resize(25, 60)
        screen = t.screen()
        self.assertNotIn("REPLY conference encoding", screen)
        self.assertIn("MultiMail 0.51.1-utf8", screen.splitlines()[0])
        self.assertIn("[Mixed]", next(line for line in screen.splitlines() if "Type:" in line))
        t.send(b"\x15")
        self.assertIn("[Legacy] 101", t.screen())
        self.assertIn("[UTF-8]  161", t.screen())
        self.switch(t, b"q")
        self.assertEqual(self.files(), original)

    def test_reply_toggle_resets_to_default_when_reloaded(self):
        t = self.start(enabled=True)
        self.mode(t, "UTF-8")
        self.switch(t); self.mode(t, "Legacy")
        t.send(b"q"); t.send(b"q")
        self.assertEqual(t.process.wait(timeout=3), 0)
        t.close()
        restarted = self.launch(self.root / "down" / "testbbs.qwk")
        self.mode(restarted, "UTF-8")
        restarted.send(b"\r"); restarted.send(b"\r")
        self.assertIn(SENTENCE, restarted.screen())
