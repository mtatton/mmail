"""Compiler-warning safety boundaries and actual terminal regressions."""
import os
import hashlib
from pathlib import Path
import subprocess
import tempfile
import unittest
import zipfile

from terminal_driver import Terminal
from terminal_fixture import SENTENCE, prepare, record

ROOT = Path(__file__).resolve().parents[1]


class WarningBufferTests(unittest.TestCase):
    def test_production_buffer_methods_with_address_and_undefined_sanitizers(self):
        sources = ["tests/test_warning_repairs.cc", "interfac/tagline.cc", "interfac/ansiview.cc", "interfac/basic.cc",
                   "mmail/qwk.cc", "mmail/opx.cc", "mmail/omen.cc", "mmail/pktbase.cc",
                   "mmail/mmail.cc", "mmail/misc.cc", "mmail/textcodec.cc"]
        with tempfile.TemporaryDirectory(prefix="multimail-warning-bounds-") as folder:
            binary = Path(folder) / "bounds"
            command = ["g++", "-std=c++98", "-Wall", "-pedantic", "-Wno-char-subscripts", "-g", "-O1",
                       "-DMM_WIDE", "-D_XOPEN_SOURCE_EXTENDED", "-fno-access-control",
                       # No UI vtables are linked into this value-method harness.
                       "-fsanitize=address,undefined", "-fno-sanitize=vptr", "-fno-omit-frame-pointer", "-no-pie",
                       "-ffunction-sections", "-fdata-sections", "-Wl,--gc-sections", "-o", str(binary)]
            result = subprocess.run(command + sources + ["-lncursesw"], cwd=ROOT, capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            result = subprocess.run([str(binary)], capture_output=True, text=True,
                                    # LeakSanitizer cannot run under the sandbox's ptrace.
                                    env={**os.environ, "ASAN_OPTIONS": "detect_leaks=0", "UBSAN_OPTIONS": "halt_on_error=1"})
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertNotIn("runtime error:", result.stderr)


class WarningTerminalTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="multimail-warning-terminal-")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.binary = Path(os.environ.get("MM_WARNING_BINARY", str(ROOT / "mm")))
        self.terminals = []

    def tearDown(self):
        for terminal in self.terminals:
            output = bytes(terminal.output)
            for marker in (b"ERROR: AddressSanitizer", b"runtime error:"):
                if marker in output:
                    start = output.index(marker)
                    self.fail(output[start:start+6000].decode(errors="replace"))

    def launch(self, packet, root=None):
        t = Terminal(self.binary, root or self.root, packet)
        self.terminals.append(t)
        self.addCleanup(t.close)
        t.read(.6)
        if "Existing replies found" in t.screen(): t.send(b"\r")
        return t

    def seed_reply(self, subject, lines=45, enabled=True):
        packet = prepare(self.root, enabled=enabled)
        body = ("Subject: " + subject + "\n\n" + "body line\n" * lines).encode()
        data = b"TESTBBS".ljust(128) + record(161, 161, body, subject)
        with zipfile.ZipFile(self.root / "up/testbbs.rep", "w") as archive:
            archive.writestr("testbbs.msg", data)
        return packet

    def test_legacy_delete_backspace_at_start_middle_end_and_capacity(self):
        cases = [("ABCDE", b"\x1bOH\x1b[3~\x1bOF\x08", "BCD"),
                 ("ABCDE", b"\x1bOH\x08\x1bOC\x1bOC\x1b[3~", "ABDE"),
                 ("X" * 72, b"\x1bOF\x1b[3~Z\x08Q", "X" * 71 + "Q"),
                 ("", b"\x1bOH\x08\x1b[3~Q", "Q")]
        for number, (subject, keys, expected) in enumerate(cases):
            root = self.root / str(number)
            packet = prepare(root, subject=subject)
            with (root / ".mmailrc").open("a") as file: file.write("ReOnReplies: No\n")
            t = self.launch(packet, root)
            t.send(b"\r"); t.send(b"\r"); t.send(b"r"); t.send(b"\r")
            t.send(keys)
            rows = [row for row in t.screen().splitlines() if "x Subj:" in row]
            values = [row.split("Subj:",1)[1].split("▒",1)[0].strip(" x") for row in rows]
            self.assertIn(expected, values, (subject, expected, rows))
            self.assertIsNone(t.process.poll())
            t.close()

    def test_opx_lengths_rejected_and_valid_packet_keeps_fdx_signature(self):
        def pascal(size, value=b""):
            return bytes([len(value)]) + value.ljust(size, b"\0")

        header = (bytes(15) + pascal(20,b"Door") + pascal(8,b"TESTBBS") + pascal(60,b"OPX Safety") +
                  pascal(50,b"Sysop") + bytes(81) + pascal(6)*3 + bytes(252) + pascal(10,b"1.0") +
                  bytes(2) + pascal(26) + bytes(4) + pascal(123,b"BBS") + pascal(35,b"Tester") +
                  bytes(21) + (1).to_bytes(2,"little") + bytes(4) + b"\0")
        board = bytes(3) + pascal(70,b"OPX Area") + (1).to_bytes(2,"little") + bytes(3+2+2+1) + b"\1\0"
        self.assertEqual((len(header),len(board)),(743,86))
        fido = b"Tester\0".ljust(36,b"\0") + b"All\0".ljust(36,b"\0") + b"OPX Subject\0".ljust(72,b"\0") + b"16 Oct 26  12:34:00\0".ljust(20,b"\0") + bytes(26)
        body = b"OPX message body\r\n"
        mail = (1).to_bytes(2,"little")*2 + (190+len(body)).to_bytes(2,"little") + bytes(8) + fido + body
        for mode in ("valid","bbsid","area","bulletin"):
            root = self.root / mode; prepare(root)
            packet = root / "down/opx.qwk"
            brdinfo = bytearray(header + b"\0" + board)
            if mode == "bbsid": brdinfo[36] = 9
            if mode == "area": brdinfo[747] = 71
            if mode == "bulletin":
                brdinfo = bytearray(header[:-1] + b"\1" + bytes([13]) + b"X"*12 + b"\0" + board)
            with zipfile.ZipFile(packet,"w") as archive:
                archive.writestr("brdinfo.dat",brdinfo); archive.writestr("mail.dat",mail)
            original = hashlib.sha256(packet.read_bytes()).digest()
            t = self.launch(packet,root)
            if mode == "valid":
                t.send(b"\r"); t.send(b"\r")
                self.assertIn("OPX Subject",t.screen())
                self.assertIn("OPX message body",t.screen())
                t.send(b"q"); t.send(b"q"); t.send(b"q"); t.send(b"q")
                self.assertEqual(t.process.wait(timeout=3),0)
                with zipfile.ZipFile(packet) as archive:
                    markers = archive.read(next(name for name in archive.namelist() if name.lower()=="mail.fdx"))
                    self.assertIn(b"\x06VARRAY",markers)
                    self.assertEqual(archive.read("mail.dat"),mail)
                    self.assertEqual(archive.read("brdinfo.dat"),brdinfo)
            else:
                self.assertEqual(t.process.wait(timeout=3),1)
                self.assertIn("Invalid OPX Pascal-string length",bytes(t.output).decode(errors="replace"))
            if mode != "valid": self.assertEqual(hashlib.sha256(packet.read_bytes()).digest(),original)
            t.close()

    def test_omen_reply_preflight_rejects_bad_later_record_without_changing_archives(self):
        root = self.root; prepare(root)
        packet = root / "down/omen.qwk"
        system = bytes([8]) + b"OMEN BBS".ljust(40,b"\0") + bytes([1,73,0,9]) + b"OMEN Area".ljust(16,b"\0")
        with zipfile.ZipFile(packet,"w") as archive:
            archive.writestr("systemab.bbs",system)
            archive.writestr("newmsgab.txt",b"")
        valid = bytearray(150); valid[0] = 1; valid[1] = 1
        invalid = bytearray(valid); invalid[41] = 73
        # OMEN replies use the detected archive format's extension (ZIP).
        reply = root / "up/returnab.zip"
        with zipfile.ZipFile(reply,"w") as archive:
            archive.writestr("HEADERAB.BBS",valid+invalid)
            archive.writestr("MSGAB00.TXT",b"Original first reply\r\n")
            archive.writestr("MSGAB01.TXT",b"Original second reply\r\n")
        before = {p:p.read_bytes() for p in (packet,reply)}
        t = self.launch(packet)
        self.assertEqual(t.process.wait(timeout=3),1, t.screen())
        self.assertIn("Invalid OMEN reply subject length",bytes(t.output).decode(errors="replace"))
        for path,data in before.items(): self.assertEqual(path.read_bytes(),data)

    def test_split_reply_subject_is_bounded_utf8_and_preserves_part_numbers(self):
        subject = "ý" * 255
        t = self.launch(self.seed_reply(subject))
        t.send(b"\x1bOH"); t.send(b"\r"); t.send(b"\r")
        t.send(b"\x02"); t.send(b"20\r")
        t.send(b"q"); t.send(b"q"); t.send(b"q"); t.send(b"q")
        self.assertEqual(t.process.wait(timeout=3), 0)
        with zipfile.ZipFile(self.root / "up/testbbs.rep") as archive:
            data = archive.read(next(name for name in archive.namelist() if name.lower().endswith(".msg")))
        subjects = []
        offset = 128
        while offset + 128 <= len(data):
            header = data[offset:offset+128]
            blocks = int(header[116:122])
            body = data[offset+128:offset+blocks*128].replace(b"\xe3", b"\n")
            subjects.append(body.split(b"\n", 1)[0].removeprefix(b"Subject: ").decode())
            offset += blocks * 128
        self.assertEqual(len(subjects), 3, subjects)
        for number, subject in enumerate(subjects, 1):
            self.assertTrue(subject.endswith(f" ({number}/3)"), subject)
            self.assertLessEqual(len(subject.encode()), 513)
            self.assertNotIn("�", subject)

    def test_ansi_attribute_boundaries_resize_and_encoding_cycles(self):
        packet = prepare(self.root, enabled=True, lines=8)
        t = self.launch(packet)
        t.send(b"\r"); t.send(b"\r"); t.send(b"v")
        for width in (60,120,80):
            t.resize(25,width)
            expected = t.screen().splitlines()[1:]
            for _ in range(3):
                t.send(b"\x15"); t.send(b"\x15")
                self.assertEqual(t.screen().splitlines()[1:],expected)
            self.assertIsNone(t.process.poll())

    def test_split_reply_empty_and_negative_limit_leave_original_intact(self):
        t = self.launch(self.seed_reply("Empty",lines=0))
        original = (self.root / "up/testbbs.rep").read_bytes()
        t.send(b"\x1bOH"); t.send(b"\r"); t.send(b"\r")
        t.send(b"\x02"); t.send(b"-1\r")
        self.assertIn("Split at less than 20 lines not allowed",t.screen())
        t.send(b"\r"); t.send(b"\x02"); t.send(b"20\r")
        self.assertEqual((self.root / "up/testbbs.rep").read_bytes(),original)
        self.assertIsNone(t.process.poll())

    def test_split_reply_two_digit_part_numbers(self):
        t = self.launch(self.seed_reply("Parts",lines=225))
        t.send(b"\x1bOH"); t.send(b"\r"); t.send(b"\r")
        t.send(b"\x02"); t.send(b"20\r")
        t.send(b"q"); t.send(b"q"); t.send(b"q"); t.send(b"q")
        self.assertEqual(t.process.wait(timeout=3),0)
        with zipfile.ZipFile(self.root / "up/testbbs.rep") as archive:
            data = archive.read(next(name for name in archive.namelist() if name.lower().endswith(".msg")))
        offset, subjects = 128, []
        while offset + 128 <= len(data):
            header = data[offset:offset+128]
            subjects.append(header[71:96].strip().decode())
            offset += int(header[116:122]) * 128
        self.assertEqual(subjects,[f"Parts ({number:02}/12)" for number in range(1,13)])

    def test_long_and_unrelated_qwk_index_filenames_fall_back_to_message_data(self):
        for name in ("9"*120+".ndx", "unrelated-index-file-with-a-long-name.ndx"):
            root = self.root / name[:5]; packet = prepare(root,enabled=True)
            with zipfile.ZipFile(packet,"a") as archive: archive.writestr(name,b"\0"*5)
            with (root / ".mmailrc").open("a") as file: file.write("IgnoreNDX: No\n")
            t = self.launch(packet,root)
            t.send(b"\r"); t.send(b"\r")
            self.assertIn(SENTENCE,t.screen())
            self.assertIsNone(t.process.poll())
            t.close()

    def test_split_file_failure_retains_original_reply(self):
        t = self.launch(self.seed_reply(SENTENCE))
        original = (self.root / "up/testbbs.rep").read_bytes()
        t.send(b"\x1bOH"); t.send(b"\r"); t.send(b"\r")
        # Force the next temporary-file open to fail, without changing the
        # existing reply body: every unused tmpNNNNN.txt name is a directory.
        work = next(path for path in self.root.glob("work*") if path.is_dir())
        for number in range(1, 20):
            path = work / f"tmp{number:05d}.txt"
            if not path.exists(): path.mkdir()
        t.send(b"\x02"); t.send(b"20\r")
        self.assertIn("original reply retained", t.screen())
        self.assertEqual((self.root / "up/testbbs.rep").read_bytes(), original)
        t.send(b"\r")
        self.assertIn(SENTENCE, t.screen())

    def test_status_bar_fits_utf8_and_legacy_collections_at_all_widths(self):
        for expert in (False, True):
            root = self.root / str(expert)
            packet = prepare(root, enabled=True)
            description = SENTENCE * 3
            with zipfile.ZipFile(packet) as archive:
                contents = {name: archive.read(name) for name in archive.namelist()}
            contents["control.dat"] = contents["control.dat"].replace(b"\r\nUTF-8\r\n", b"\r\n" + description.encode() + b"\r\n")
            # Address the first incoming message to the local user for PERSONAL.
            messages = bytearray(contents["messages.dat"])
            messages[149:174] = b"Tester".ljust(25)
            contents["messages.dat"] = messages
            with zipfile.ZipFile(packet, "w") as archive:
                for name, data in contents.items(): archive.writestr(name, data)
            body = ("Subject: Reply\n\n" + SENTENCE + "\n").encode()
            with zipfile.ZipFile(root / "up/testbbs.rep", "w") as archive:
                archive.writestr("testbbs.msg", b"TESTBBS".ljust(128) + record(161,161,body,"Reply"))
            with (root / ".mmailrc").open("a") as file: file.write(f"ExpertMode: {'Yes' if expert else 'No'}\n")
            t = self.launch(packet, root)
            for collection, movement in (("REPLY in:", b"\x1bOH"), ("PERSONAL in:", b"\x1bOH\x1bOB"), ("", b"\x1bOF\x1bOA")):
                t.send(movement); t.send(b"\r"); t.send(b"\r")
                for width in (60,80,100,120):
                    t.resize(25,width)
                    footer = t.screen().splitlines()[-1]
                    self.assertIn(collection, footer)
                    self.assertNotIn("�", footer)
                    self.assertIn("F3 Details:OFF", footer)
                    if not expert and width > 60: self.assertIn("F1 or ? - Help", footer)
                    if width == 60: self.assertIn("...", footer)
                t.send(b"\x15"); t.send(b"\x15")
                self.assertNotIn("�",t.screen().splitlines()[-1])
                t.send(b"q"); t.send(b"q")
            t.close()
