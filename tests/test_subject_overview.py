"""First-paint QWKE metadata and terminal-cell subject boundaries."""
import hashlib
import os
from pathlib import Path
import re
import shutil
import tempfile
import unittest
import zipfile

from terminal_driver import Terminal
from terminal_fixture import SENTENCE, prepare, record

ROOT = Path(__file__).resolve().parents[1]
REAL = ROOT / "INFOLINE.010.qwk"
REAL_SUBJECT = SENTENCE[:-1]  # The actual packet has no final period.
HOME, END = b"\x1bOH", b"\x1bOF"


class SubjectOverviewTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="multimail-subject-")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.serial = 0

    def start(self, width=120, enabled=True, real=True, subject=SENTENCE, records=None):
        self.serial += 1
        root = self.root / str(self.serial)
        packet = prepare(root,enabled=enabled,subject=subject)
        if records is not None:
            with zipfile.ZipFile(packet) as archive:
                content = {name:archive.read(name) for name in archive.namelist()}
            content["messages.dat"] = b" "*128 + b"".join(records)
            with zipfile.ZipFile(packet,"w") as archive:
                for name,data in content.items(): archive.writestr(name,data)
        if real:
            packet = root / "down" / "infoline.010.qwk"
            shutil.copyfile(REAL,packet)
            config = root / ".mmailrc"
            config.write_text(config.read_text()+f"\nUtf8Conferences: {'INFOLINE/161' if enabled else ''}\n")
        t = Terminal(ROOT / "mm",root,packet)
        self.addCleanup(t.close)
        t.read(.6)
        if "View bulletins" in t.screen(): t.send(b"n")
        if width != 100: t.resize(25,width)
        if real: t.send(END)
        if not enabled: t.send(b"\x15")
        t.send(b"\r")
        return t,root

    def snapshot(self, t, name):
        folder = os.environ.get("MM_SUBJECT_EVIDENCE")
        if folder:
            directory = Path(folder); directory.mkdir(parents=True,exist_ok=True)
            (directory / (name+".txt")).write_text(t.screen(),encoding="utf-8")
            (directory / (name+".pty")).write_bytes(t.output)

    def rows(self, t, numbers=(102,103)):
        return [next(line for line in t.screen().splitlines()[3:] if re.search(r"\b"+str(number)+r"\b",line)) for number in numbers]

    def test_real_packet_first_overview_both_messages(self):
        original = hashlib.sha256(REAL.read_bytes()).digest()
        for enabled in (True,False):
            t,root = self.start(enabled=enabled)
            self.snapshot(t,f"first-120-default-{enabled}")
            for row in self.rows(t):
                self.assertIn(REAL_SUBJECT,row)
                self.assertNotIn("�",row)
            self.assertIn("Příliš žluťoulinkatý",t.screen())
            self.assertEqual(hashlib.sha256(REAL.read_bytes()).digest(),original)
            t.close()

    def test_real_subject_widths_have_explicit_safe_truncation(self):
        for width in (60,80,100,120):
            t,root = self.start(width=width)
            field = (width-20)//2
            expected = REAL_SUBJECT if len(REAL_SUBJECT)<=field else REAL_SUBJECT[:field-1]+"…"
            self.snapshot(t,f"first-{width}")
            for row in self.rows(t):
                self.assertIn(expected,row)
                self.assertNotIn("�",row)
                self.assertTrue(row.endswith("x~x"),row)
                self.assertEqual(len(row),width)
            t.close()

    def test_reading_does_not_change_either_subject_and_cycles_match_fresh_views(self):
        t,root = self.start()
        before = self.rows(t)
        # Both messages in this packet are already read; opening must not alter either row.
        for move in (HOME,END):
            t.send(move); t.send(b"\r")
            self.assertIn(REAL_SUBJECT,t.screen())
            t.send(b"v"); t.send(b"q"); t.send(b"q")
            self.assertEqual(self.rows(t),before)
        t.send(HOME)
        utf8 = t.screen().splitlines()[1:]
        t.send(b"\x15")
        legacy = t.screen().splitlines()[1:]
        for _ in range(20):
            t.send(b"\x15",.04); self.assertEqual(t.screen().splitlines()[1:],utf8)
            t.send(b"\x15",.04); self.assertEqual(t.screen().splitlines()[1:],legacy)
        t.send(b"\x15")
        self.assertEqual(self.rows(t),before)
        self.snapshot(t,"after-reader-ansi-20-cycles")

    def test_exact_fit_final_multibyte_character_and_one_cell_overflow(self):
        for subject, expected in (("A"*39+"ý","A"*39+"ý"),("A"*39+"ýZ","A"*39+"…")):
            t,root = self.start(width=100,real=False,subject=subject)
            self.snapshot(t,"boundary-"+str(len(subject)))
            row = self.rows(t,(1,))[0]
            self.assertIn(expected,row)
            self.assertNotIn("�",row)
            t.send(b"\r"); t.send(b"q")
            self.assertIn(expected,self.rows(t,(1,))[0])
            t.close()

    def test_full_subject_is_available_to_filter_before_reading(self):
        t,root = self.start()
        t.send(b"^"); t.send(b"dy\r")
        self.assertIn(" | dy",t.screen())
        for row in self.rows(t): self.assertIn(REAL_SUBJECT,row)

    def test_personal_collection_retains_area_and_full_subject(self):
        t,root = self.start()
        t.send(b"q"); t.send(HOME); t.send(b"\x1bOB"); t.send(b"\r")
        self.snapshot(t,"personal-collection")
        for row in self.rows(t):
            self.assertIn(REAL_SUBJECT,row)
            self.assertIn("UTF-8",row[-18:])

    def test_header_prefix_crosses_records_and_accepts_spec_line_endings(self):
        subject = "Long " + SENTENCE*4
        sender = "Žluťoučký "*18
        for terminator in (b"\xe3",b"\r",b"\r\n"):
            body = terminator.join((b"From: "+sender.encode(),b"To: All",b"Subject: "+subject.encode(),b"",b"BODY_MARKER",b""))
            message = record(1,161,body,"Fallback",qwk_lines=False)
            t,root = self.start(real=False,records=[message])
            row = self.rows(t,(1,))[0]
            self.assertIn("Long Příliš",row)
            self.assertNotIn("Fallback",row)
            t.send(b"\r")
            self.assertIn("BODY_MARKER",t.screen())
            self.assertNotIn("Subject: Long",'\n'.join(t.screen().splitlines()[6:]))
            t.close()

    def test_metadata_sorting_and_toggle_preserve_message_identity(self):
        prefix = "A"*80
        records = [record(1,161,("Subject: "+prefix+"B\n\nBODY_FIRST\n").encode(),"A"*25),
                   record(2,161,("Subject: "+prefix+"A\n\nBODY_SECOND\n").encode(),"A"*25)]
        t,root = self.start(real=False,records=records)
        screen = t.screen()
        self.assertLess(screen.index("     2"),screen.index("     1"))
        # Legacy headers cap at 71 bytes, changing the tie/order; focus stays on #2.
        t.send(b"\x15"); t.send(b"\r")
        self.assertIn("BODY_SECOND",t.screen())
        t.send(b"\x15"); t.send(b"q"); t.send(b"\r")
        self.assertIn("BODY_SECOND",t.screen())

    def test_header_only_message_and_nonheader_prefix_remain_bounded(self):
        for body in (b"Subject: Header only\r\n\r\n",b"Subjectivity is ordinary body text\n"):
            message = record(1,161,body,"Fallback",qwk_lines=False)
            t,root = self.start(real=False,records=[message])
            t.send(b"\r")
            self.assertIsNone(t.process.poll())
            if body.startswith(b"Subjectivity"):
                self.assertIn("Subjectivity is ordinary body text",t.screen())
            else:
                self.assertIn("Header only",t.screen())
            t.close()
