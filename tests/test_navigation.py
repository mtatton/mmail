"""Real application regression checks for newest-first views and terminal keys."""
import os
from pathlib import Path
import subprocess
import tempfile
import time
import unittest
from ansi_cells import capture, effective
from navigation_fixture import fixture
from terminal_driver import Terminal

ROOT = Path(__file__).resolve().parents[1]
HOME, END = b'\x1bOH', b'\x1bOF'


class DateTests(unittest.TestCase):
    def test_portable_date_keys(self):
        with tempfile.TemporaryDirectory() as name:
            binary = Path(name) / 'dates'
            subprocess.run(['g++', '-std=c++98', '-Wall', '-Wextra', '-pedantic',
                            '-ffunction-sections', '-fdata-sections', '-Wl,--gc-sections',
                            'tests/test_message_dates.cc', 'mmail/misc.cc', '-o', str(binary)],
                           cwd=ROOT, check=True, capture_output=True)
            result = subprocess.run([str(binary)], capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


class NavigationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='mmail-navigation-')
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.binary = Path(os.environ.get('MM_NAV_BINARY', ROOT / 'mm'))

    def start(self, many=False, replies=False, options='', width=100):
        packet = fixture(self.root, many=many, replies=replies)
        with (self.root / '.mmailrc').open('a') as f: f.write(options)
        t = Terminal(self.binary, self.root, packet)
        self.addCleanup(t.close)
        t.read(.25)
        if replies:
            self.wait(t, 'Existing replies found'); t.send(b'\r', .08)
        self.wait(t, 'All Areas' if 'AreaMode:' not in options else 'Areas')
        if width != 100: t.resize(25, width)
        return t

    def wait(self, t, text):
        deadline = time.monotonic() + 5
        while text not in t.screen() and time.monotonic() < deadline:
            t.read(.03)
        self.assertIn(text, t.screen())

    def selected(self, t):
        rows = []
        for row in capture(t.output, t.rows, t.columns):
            chosen = [c[0] for c in row if effective(c)[1:3] == (0, 7)]
            if any(g.strip() for g in chosen): rows.append(''.join(chosen).strip())
        return '\n'.join(rows)

    def choose(self, t, text):
        t.send(b'^', .04); self.wait(t, 'Filter on:')
        t.send(text.encode() + b'\r', .08)
        t.send(HOME, .04); t.send(b'\x1bOB', .04)
        self.assertIn(text, self.selected(t))
        t.send(b'\r', .08); self.wait(t, 'by date (newest first)')

    def test_default_conferences_dates_all_and_end(self):
        t = self.start()
        screen = t.screen()
        self.assertLess(screen.index('Legacy'), screen.index('  UTF-8 '))
        self.assertLess(screen.index('  UTF-8 '), screen.index('Conference 110'))
        self.assertLess(screen.index('Conference 110'), screen.index('Conference 111'))
        self.assertIn('Legacy', self.selected(t))
        t.send(END, .08); self.assertIn('Conference 111', self.selected(t))
        t.send(HOME, .08); self.assertIn('REPLY', self.selected(t))
        self.choose(t, 'UTF-8')
        positions = [t.screen().index(s) for s in ('Newest Příliš', 'A equal date', 'Middle', 'Oldest', 'Unknown date')]
        self.assertEqual(positions, sorted(positions))
        self.assertIn('Newest Příliš', self.selected(t))
        t.send(END, .08); self.assertIn('Unknown date', self.selected(t))

    def test_all_home_end_sequences_scroll_filter_and_single_row(self):
        for width in (80, 100, 120):
            t = self.start(many=True, width=width)
            for home, end in zip((HOME,b'\x1b[H',b'\x1b[1~',b'\x1b[7~'),
                                 (END,b'\x1b[F',b'\x1b[4~',b'\x1b[8~')):
                t.send(end,.06); self.assertIn('Conference 131',self.selected(t))
                t.send(home,.06); self.assertIn('REPLY',self.selected(t))
            self.choose(t,'UTF-8')
            for end in (END,b'\x1b[F',b'\x1b[4~',b'\x1b[8~'):
                t.send(end,.06); self.assertIn('Unknown date',self.selected(t))
                t.send(HOME,.06); self.assertIn('Newest',self.selected(t))
            t.send(b'^',.04);t.send(b'Middle\r',.08)
            for keys in (END,HOME,b'\x1b[8~',b'\x1b[7~'):
                t.send(keys,.06);self.assertIn('Middle',self.selected(t))
            t.send(b'\x18',.1);t.process.wait(timeout=5)
            self.assertEqual(t.attributes(),t.initial_attributes)
            t.close()

    def test_identity_read_mark_modes_sort_cycles_and_reload(self):
        t = self.start();self.choose(t,'UTF-8')
        t.send(b'\r',.08);self.wait(t,'Subj: Newest')
        self.assertIn('(1 of 5)',t.screen())
        t.send(END,.06);self.assertIn('Long body',t.screen())
        self.assertIn('Subj: Newest',t.screen())
        t.send(b'q',.06);self.assertIn('Newest',self.selected(t))
        for _ in range(3):
            t.send(b'\x15',.06);t.send(b'\x15',.06)
            self.assertIn('Newest',self.selected(t))
        t.send(b'M',.06)  # marks newest, then advances to equal-date record
        t.send(HOME,.04)
        for _ in range(5):
            t.send(b'$',.08)
            self.assertIn('Newest',self.selected(t))
        self.wait(t,'by date (newest first)')
        t.send(b'L',.06);self.assertNotIn('Newest Příliš',t.screen())
        t.send(b'L',.06);self.assertIn('Newest Příliš',t.screen())
        t.send(b'L',.06);self.wait(t,'All in UTF-8')
        t.send(b'\x18',.1);t.process.wait(timeout=5);t.close()
        t = Terminal(self.binary,self.root,self.root/'down/testbbs.qwk');self.addCleanup(t.close)
        t.read(.3);self.wait(t,'All Areas');self.choose(t,'UTF-8')
        line=next(s for s in t.screen().splitlines() if 'Newest Příliš' in s)
        self.assertIn('M',line);self.assertIn('*',line)

    def test_reply_collection_newest_and_unknown_filter_remains_usable(self):
        t=self.start(replies=True)
        t.send(HOME,.05);t.send(b'\r',.08);self.wait(t,'by date (newest first)')
        self.assertLess(t.screen().index('New reply'),t.screen().index('Old reply'))
        t.send(END,.06);self.assertIn('Old reply',self.selected(t))
        t.send(b'\r',.08);self.wait(t,'Subj: Old reply')
        t.send(b'q',.06);self.assertIn('Old reply',self.selected(t))
        t.send(b'^',.04);t.send(b'NO_SUCH_MESSAGE\r',.08)
        self.assertIsNone(t.process.poll());self.assertIn('New reply',t.screen())

    def test_explicit_legacy_options_still_work(self):
        t=self.start(options='AreaSort: Packet\nAreaMode: All\nLetterSort: Subject\nLetterMode: All\n')
        self.assertLess(t.screen().index('  UTF-8 '),t.screen().index('Legacy'))
        t.send(HOME,.04);t.send(b'\x1bOB',.04);t.send(b'\r',.08)
        self.wait(t,'by subject');self.assertIn('A equal date',self.selected(t))

    def test_deleting_final_reply_keeps_empty_all_view_valid(self):
        t=self.start(replies=True)
        t.send(HOME,.04);t.send(b'\r',.08)
        for _ in range(2):
            t.send(b'k',.04);self.wait(t,'Are you sure')
            t.send(b'\r',.15)
        self.wait(t,'All Areas')
        self.assertIsNone(t.process.poll())
        t.send(HOME,.04);t.send(b'\x15',.06)
        self.wait(t,'REPLY is empty.')


if __name__ == '__main__': unittest.main()
