"""Reader arrows follow the visible list; Escape returns exactly one level."""
from pathlib import Path
import unittest
import test_navigation as navigation
from terminal_driver import Terminal
from tools.ansi_campaign import ads, fixture as ads_fixture

ROOT = Path(__file__).resolve().parents[1]
LEFT, RIGHT = b'\x1bOD', b'\x1bOC'
CSI_LEFT, CSI_RIGHT = b'\x1b[D', b'\x1b[C'


class ReaderKeyTests(unittest.TestCase):
    # Share the established PTY helpers without inheriting unrelated tests.
    setUp = navigation.NavigationTests.setUp
    start = navigation.NavigationTests.start
    wait = navigation.NavigationTests.wait
    choose = navigation.NavigationTests.choose
    selected = navigation.NavigationTests.selected

    def reader(self, t, title):
        self.wait(t, 'Subj: ' + title)

    def escape(self, t):
        t.send(b'\x1b', .04)
        self.wait(t, 'All in ')

    def finish(self, t):
        t.send(b'\x18', .08); t.process.wait(timeout=5)
        self.assertEqual(t.process.returncode, 0)
        self.assertEqual(t.attributes(), t.initial_attributes)
        self.assertNotIn(b'ERROR: AddressSanitizer', t.output)
        self.assertNotIn(b'runtime error:', t.output)
        t.close()

    def test_arrows_ignore_lynx_and_return_at_boundaries(self):
        for lynx in ('Yes', 'No'):
            t = self.start(options=f'UseLynxNav: {lynx}\n')
            self.choose(t, 'UTF-8'); t.send(b'\r', .08); self.reader(t, 'Newest')
            for key in (LEFT, CSI_LEFT):
                t.send(navigation.END, .06)
                t.send(key, .06); self.wait(t, 'All in UTF-8')
                self.assertIn('Newest', self.selected(t))
                t.send(b'\r', .06); self.reader(t, 'Newest')
            t.send(RIGHT, .06); self.reader(t, 'A equal date')
            self.assertIn('A equal date', t.screen().splitlines()[6])
            t.send(LEFT, .06); self.reader(t, 'Newest')
            self.assertIn('Příliš', t.screen().splitlines()[6])
            t.send(CSI_RIGHT, .06); self.reader(t, 'A equal date')
            t.send(CSI_LEFT, .06); self.reader(t, 'Newest')
            self.escape(t); self.assertIn('Newest', self.selected(t))
            t.send(navigation.END, .04); t.send(b'\r', .06); self.reader(t, 'Unknown date')
            for key in (RIGHT, CSI_RIGHT):
                t.send(key, .06); self.wait(t, 'All in UTF-8')
                self.assertIn('Unknown date', self.selected(t))
                t.send(b'\r', .06); self.reader(t, 'Unknown date')
            self.escape(t); self.assertIn('Unknown date', self.selected(t))
            self.finish(t)

    def test_subject_order_filters_and_single_message(self):
        t = self.start(options='UseLynxNav: Yes\nLetterSort: Subject\n')
        t.send(navigation.HOME, .04); t.send(b'\x1bOB', .04); t.send(b'\x1bOB', .04)
        t.send(b'\r', .06); self.wait(t, 'by subject')
        t.send(b'\r', .06); self.reader(t, 'A equal date')
        t.send(RIGHT, .06); self.reader(t, 'Middle')
        t.send(LEFT, .06); self.reader(t, 'A equal date')
        self.escape(t); self.assertIn('A equal date', self.selected(t))
        t.send(b'^', .04); self.wait(t, 'Filter on:'); t.send(b'date\r', .08)
        t.send(navigation.HOME, .04); t.send(b'\r', .06); self.reader(t, 'A equal date')
        t.send(CSI_LEFT, .06); self.wait(t, 'All in UTF-8')
        self.assertIn('A equal date', self.selected(t)); self.assertIn('| date', t.screen())
        t.send(b'\r', .06); self.reader(t, 'A equal date')
        t.send(CSI_RIGHT, .06); self.reader(t, 'Unknown date')
        t.send(CSI_RIGHT, .06); self.wait(t, 'All in UTF-8')
        self.assertIn('Unknown date', self.selected(t))
        self.assertIn('| date', t.screen()); self.assertNotIn('Middle', t.screen())
        t.send(b'^', .04); self.wait(t, 'Filter on:'); t.send(b'Oldest\r', .08)
        t.send(b'\r', .06); self.reader(t, 'Oldest')
        for key in (LEFT, RIGHT, CSI_LEFT, CSI_RIGHT):
            t.send(key, .06); self.wait(t, 'All in UTF-8')
            self.assertIn('Oldest', self.selected(t)); self.assertIn('| Oldest', t.screen())
            t.send(b'\r', .06); self.reader(t, 'Oldest')
        self.escape(t); self.assertIn('Oldest', self.selected(t))
        self.assertIn('| Oldest', t.screen())
        self.finish(t)

    def test_utf8_switches_and_dedicated_viewer_keep_their_behavior(self):
        t = self.start(options='UseLynxNav: Yes\n')
        self.choose(t, 'UTF-8'); t.send(b'\r', .06); self.reader(t, 'Newest')
        for _ in range(3):
            t.send(b'\x15', .06)
            t.send(CSI_RIGHT, .06); self.reader(t, 'A equal date')
            t.send(CSI_LEFT, .06); self.reader(t, 'Newest')
        t.send(b'\x15', .06)
        t.send(b'v', .08); self.wait(t, 'ANSI View')
        t.send(LEFT, .08); self.reader(t, 'Newest')
        t.send(b'v', .08); self.wait(t, 'ANSI View')
        t.send(b'\x1b', .04); self.reader(t, 'Newest')
        # A standalone Esc from V still returns to the reader, then a second
        # Esc returns to the overview, as before this reader-only change.
        self.assertNotIn('All in ', t.screen())
        self.escape(t); self.assertIn('Newest', self.selected(t))
        self.finish(t)

    def test_automatic_bbs_ads_ansi_messages(self):
        records = {r['number']: r for r in ads()}
        packet = ads_fixture(self.root, [records[n] for n in (38106, 38122)])
        with (self.root / '.mmailrc').open('a') as f: f.write('UseLynxNav: Yes\n')
        t = Terminal(self.binary, self.root, packet); self.addCleanup(t.close)
        t.read(.4); t.send(b'\r', .06); t.send(b'\r', .08); self.wait(t, 'F4 ANSI:ON')
        self.assertIn('38106', t.screen().splitlines()[1])
        t.send(LEFT, .06); self.wait(t, 'All in ')
        self.assertIn('38106', self.selected(t))
        t.send(b'\r', .08); self.wait(t, 'F4 ANSI:ON')
        t.send(CSI_RIGHT, .08); self.wait(t, '38122')
        self.assertIn('F4 ANSI:ON', t.screen())
        t.send(RIGHT, .06); self.wait(t, 'All in ')
        self.assertIn('38122', self.selected(t))
        t.send(b'\r', .08); self.wait(t, 'F4 ANSI:ON')
        t.send(CSI_LEFT, .08); self.wait(t, '38106')
        self.assertIn('F4 ANSI:ON', t.screen())
        self.escape(t); self.assertIn('38106', self.selected(t))
        self.finish(t)


if __name__ == '__main__': unittest.main()
