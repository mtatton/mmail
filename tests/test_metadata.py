from pathlib import Path
import hashlib
import os
import subprocess
import tempfile
import time
import unittest
import zipfile
from terminal_driver import Terminal
from metadata_fixture import fixture, MARKERS, NAMES
from terminal_fixture import SENTENCE

ROOT = Path(__file__).resolve().parents[1]
BINARY = Path(os.environ.get('MM_TEST_BINARY', ROOT/'mm'))


class MetadataTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='multimail-metadata-')
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.terminals = []

    def tearDown(self):
        for t in self.terminals:
            for marker in (b'ERROR: AddressSanitizer', b'runtime error:'):
                self.assertNotIn(marker, bytes(t.output))

    def start(self, enabled=True, body=None, editor='vim'):
        packet = fixture(self.root, enabled, editor=editor, body=body)
        t = Terminal(BINARY, self.root, packet)
        self.terminals.append(t)
        self.addCleanup(t.close)
        t.read(.5); t.send(b'\r', .1); t.send(b'\r', .1)
        self.assertIn('Subj:', t.screen())
        return t

    def shown(self, t, enabled):
        screen = t.screen()
        for marker in MARKERS:
            self.assertEqual(marker in screen, enabled, (marker, screen))
        self.assertIn('MP> @CHRS: quoted example', screen)
        self.assertIn('@MSGIDish: ordinary text', screen)

    def test_shared_toggle_repeated_redraw_encodings_navigation(self):
        for enabled in (False, True):
            with self.subTest(enabled=enabled):
                t = self.start(enabled)
                attributes = t.attributes()
                config = (self.root/'.mmailrc').read_bytes()
                self.shown(t, False)
                for cycle in range(12):
                    t.send(b'x', .04); self.shown(t, True)
                    t.send(b'x', .04); self.shown(t, False)
                t.send(b'x', .06); t.send(b'v', .06); self.shown(t, True)
                for cycle in range(12):
                    t.send(b'x', .04); self.shown(t, False)
                    t.send(b'x', .04); self.shown(t, True)
                t.send(b'q', .06); self.shown(t, True)
                t.send(b'+', .06); self.shown(t, True)
                for _ in range(4):
                    t.send(b'\x15', .06); self.shown(t, True)
                t.send(b'x', .06); self.shown(t, False)
                self.assertEqual(t.attributes(), attributes)
                self.assertEqual((self.root/'.mmailrc').read_bytes(), config)
                t.send(b'q', .06);t.send(b'q', .06);t.send(b'q', .06)
                self.assertEqual(t.process.wait(timeout=3), 0)
                self.assertEqual(t.attributes(), t.initial_attributes)
                t.close()

    def test_all_printable_names_and_unknown_soh(self):
        body = '\n'.join('@'+name.lower()+': test' for name in NAMES)+'\n\x01UNKNOWN: test\nBody tail\n'
        t = self.start(body=body)
        self.assertNotIn(': test', t.screen())
        t.send(b'x', .1)
        for name in NAMES: self.assertIn('@'+name.lower()+': test', t.screen())
        self.assertIn('@UNKNOWN: test', t.screen())
        t.send(b'v', .1)
        for name in NAMES: self.assertIn('@'+name.lower()+': test', t.screen())

    def test_h_and_x_share_the_same_details_setting_and_help(self):
        for enabled in (False, True):
            t = self.start(enabled)
            self.shown(t, False)
            for ansi in (False, True):
                if ansi: t.send(b'v', .08)
                t.send(b'?', .08)
                self.assertIn('F3,X,H - Kludges/SEEN-BY', t.screen())
                t.send(b'\r', .08)
                t.send(b'h', .08); self.shown(t, True)
                shown = t.screen().splitlines()[1:]
                t.send(b'X', .08); self.shown(t, False)
                t.send(b'H', .08); self.shown(t, True)
                self.assertEqual(shown, t.screen().splitlines()[1:])
                t.send(b'x', .08); self.shown(t, False)
            t.close()

    def test_f3_and_letter_keys_show_state_with_and_without_metadata(self):
        for enabled in (False, True):
            t = self.start(enabled)
            self.assertIn('F3 Details:OFF', t.screen())
            t.send(b'\x1bOR', .1)
            self.shown(t, True)
            self.assertIn('F3 Details:ON', t.screen())
            self.assertNotIn('ON(none)', t.screen())
            t.send(b'x', .1)
            self.assertIn('F3 Details:OFF', t.screen())
            t.send(b'+', .1); t.send(b'+', .1)
            for ansi in (False, True):
                if ansi: t.send(b'v', .1)
                for width in (60, 80, 100, 120):
                    t.resize(25, width)
                    keys = (b'x', b'h', b'X', b'H', b'\x1bOR') if width == 100 else (b'\x1bOR',)
                    for key in keys:
                        t.send(key, .06)
                        self.assertIn('F3 Details:ON(none)', t.screen().splitlines()[-1])
                        self.assertIn('MP> @CHRS: quoted example', t.screen())
                        t.send(b'\x1bOR', .06)
                        self.assertIn('F3 Details:OFF', t.screen().splitlines()[-1])
            self.assertIsNone(t.process.poll())
            t.close()

    def test_scrolled_resize_long_lines_and_empty_hidden_message(self):
        for enabled in (False, True):
            body = ('Body row\n'*25 + '@TID: '+SENTENCE*5+'\nSEEN-BY: 423/81 99\n')
            t = self.start(enabled, body)
            for ansi in (False, True):
                if ansi: t.send(b'v', .08)
                for width in (60, 80, 100, 120):
                    t.resize(25, width)
                    t.send(b'x', .06); t.send(b'\x1bOF', .06)
                    self.assertIn('SEEN-BY:', t.screen())
                    t.send(b'x', .06)
                    self.assertNotIn('SEEN-BY:', t.screen())
                    self.assertIn('Body row', t.screen())
            t.close()
        for enabled in (False, True):
            t = self.start(enabled, '\x01CHRS: UTF-8 4\n')
            t.send(b'x', .06); self.assertIn('@CHRS: UTF-8 4', t.screen())
            t.send(b'x', .06); self.assertNotIn('CHRS:', t.screen())
            t.send(b'v', .06); t.send(b'x', .06)
            self.assertIn('@CHRS: UTF-8 4', t.screen()); t.close()

    def test_metadata_is_literal_in_ansi_and_controls_are_printable(self):
        t = self.start(body='\x01TID: @X0C literal\x1b[2J text\nBody stays\n')
        t.send(b'x', .08);t.send(b'v', .08)
        self.assertIn('@TID: @X0C literal^[[2J text', t.screen())
        self.assertIn('Body stays', t.screen())

    def test_reply_quotes_independent_of_toggle(self):
        drafts = []
        for extra in (False, True):
            editor = 'vim -Nu NONE -n -i NONE -es -c "call append(line(\'$\'), \'Reply body\')" -c wq'
            t = self.start(True, editor=editor)
            if extra: t.send(b'x', .1)
            t.send(b'r', .1);t.send(b'\r', .1);t.send(b'\r', .1)
            # Wait for the actual editor/archiver result, including under load.
            deadline = time.monotonic() + 10
            packets = []
            while time.monotonic() < deadline:
                packets = [p for p in (self.root/'up').iterdir()
                           if p.suffix.lower() == '.rep' and zipfile.is_zipfile(p)]
                if packets: break
                t.read(.1)
            self.assertTrue(packets, t.screen())
            draft = next(self.root.glob('work*/tmp*.txt')).read_bytes()
            drafts.append(draft)
            self.assertIn(b'MP> @CHRS: quoted example', draft)
            for marker in MARKERS: self.assertNotIn(marker.encode(), draft)
            packet = packets[0]
            with zipfile.ZipFile(packet) as archive:
                data = archive.read(next(n for n in archive.namelist() if n.lower().endswith('.msg')))
            self.assertEqual(data.count(b'\x01CHRS: UTF-8 4'), 1)
            t.close()
            import shutil
            for work in self.root.glob('work*'): shutil.rmtree(work)
        self.assertEqual(drafts[0], drafts[1])

    def test_real_packet_quoted_example_and_reply_hidden_chrs(self):
        from tools.infoline_campaign import archive_records, message_text
        original = {n:hashlib.sha256((ROOT/n).read_bytes()).hexdigest()
                    for n in ('INFOLINE.qwk', 'infoline.rep')}
        record = next(r for r in archive_records(ROOT/'INFOLINE.qwk')
                      if r['conference']==161 and r['number']==117)
        text = message_text(record)['body']
        t = self.start(body=text)
        for view in (False, True):
            if view:t.send(b'v', .08)
            for key in (b'x', b'x'):
                t.send(key, .08)
                for line in ('MP> @MSGID: 2:423/81.44 84110f2b',
                             'MP> @TID: Mystic BBS 1.12 A47', 'MP> @TZUTC: 0200', 'MP> @CHRS: UTF-8 4'):
                    self.assertIn(line, t.screen())
        t.close()
        reply = message_text(archive_records(ROOT/'infoline.rep')[0])['body']
        t = self.start(body=reply)
        self.assertFalse(any(line.startswith('@CHRS: UTF-8 4') for line in t.screen().splitlines()))
        t.send(b'x', .08); self.assertIn('@CHRS: UTF-8 4', t.screen())
        t.send(b'v', .08); self.assertIn('@CHRS: UTF-8 4', t.screen())
        self.assertEqual(original, {n:hashlib.sha256((ROOT/n).read_bytes()).hexdigest() for n in original})

    def test_actual_qwk_and_reply_collection(self):
        from tools.infoline_campaign import prepare_fixture
        packet = prepare_fixture(self.root)
        t = Terminal(BINARY, self.root, packet)
        self.terminals.append(t)
        self.addCleanup(t.close)
        t.read(1.5)
        self.assertIn('Existing replies found', t.screen())
        t.send(b'\r', .5)
        if 'bulletin' in t.screen().lower(): t.send(b'n', .5)
        t.send(b'\x1bOF', .1);t.send(b'\r', .1)
        t.send(b'\x1bOF', .1);t.send(b'\r', .1)
        for _ in range(2):
            t.send(b'x', .1)
            self.assertIn('MP> @MSGID: 2:423/81.44 84110f2b', t.screen())
            self.assertIn('MP> @CHRS: UTF-8 4', t.screen())
        t.send(b'q', .1);t.send(b'q', .1);t.send(b'\x1bOH', .1)
        t.send(b'\r', .1);t.send(b'\r', .1)
        self.assertFalse(any(line.startswith('@CHRS:') for line in t.screen().splitlines()))
        t.send(b'h', .1)
        self.assertTrue(any(line.startswith('@CHRS: UTF-8 4') for line in t.screen().splitlines()))
        t.send(b'v', .1)
        self.assertTrue(any(line.startswith('@CHRS: UTF-8 4') for line in t.screen().splitlines()))
        t.send(b'H', .1)
        self.assertFalse(any(line.startswith('@CHRS:') for line in t.screen().splitlines()))

    def test_splitting_reply_excludes_visible_metadata(self):
        from terminal_fixture import record
        from tools.infoline_campaign import archive_records, message_text
        for enabled in (False, True):
            root = self.root / str(enabled)
            packet = fixture(root, enabled)
            body = b'\x01CHRS: UTF-8 4\n@TID: source metadata\n' + b'Body row\n'*35 + b'SEEN-BY: 423/81\n'
            with zipfile.ZipFile(root/'up/testbbs.rep', 'w') as archive:
                archive.writestr('testbbs.msg', b'TESTBBS'.ljust(128)+record(161,161,body,'Split metadata'))
            t = Terminal(BINARY, root, packet)
            self.addCleanup(t.close); self.terminals.append(t)
            t.read(.5);t.send(b'\r', .1);t.send(b'\x1bOH', .1)
            t.send(b'\r', .1);t.send(b'\r', .1);t.send(b'x', .1)
            self.assertIn('@TID: source metadata', t.screen())
            t.send(b'\x02', .1);t.send(b'20\r', .2)
            for _ in range(4): t.send(b'q', .1)
            self.assertEqual(t.process.wait(timeout=3), 0)
            records = archive_records(root/'up/testbbs.rep')
            self.assertEqual(len(records), 2)
            for message in records:
                body = message_text(message)['body']
                self.assertNotIn('@TID:', body)
                self.assertNotIn('SEEN-BY:', body)
                self.assertEqual(body.count('\x01CHRS:'), int(enabled))
class TerminalScrollTests(unittest.TestCase):
    def test_reverse_index_and_region_linefeed(self):
        t = Terminal.__new__(Terminal)
        t.rows, t.columns = 5, 8
        t.output = bytearray(b'\x1b[1;1HHeader\x1b[2;1HFirst\x1b[3;1HSecond\x1b[5;1HFooter'
                             b'\x1b[2;4r\x1b[2;1H\x1bM')
        self.assertEqual(t.screen().splitlines(), ['Header  ', '        ', 'First   ', 'Second  ', 'Footer  '])
        t.output.extend(b'\x1b[4;1H\n')
        self.assertEqual(t.screen().splitlines(), ['Header  ', 'First   ', 'Second  ', '        ', 'Footer  '])
        t.output.extend(b'\x1b[2T')
        self.assertEqual(t.screen().splitlines(), ['Header  ', '        ', '        ', 'First   ', 'Footer  '])
