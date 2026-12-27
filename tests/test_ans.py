"""ANSI module and automatic-reader regression checks."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
import zipfile

from terminal_fixture import prepare, record
from terminal_driver import Terminal
from ansi_cells import capture, effective

ROOT = Path(__file__).resolve().parents[1]
F4 = b'\x1bOS'


class AnsiTests(unittest.TestCase):
    def test_renderer_independent_expectations_under_sanitizers(self):
        with tempfile.TemporaryDirectory(prefix='mmail-ans-unit-') as folder:
            binary=Path(folder)/'ans-test'
            subprocess.run(['g++','-std=c++98','-Wall','-Wextra','-pedantic','-O1','-g',
                            '-fsanitize=address,undefined','-fno-omit-frame-pointer','-no-pie',
                            'tests/test_ans.cc','mmail/ans.cc','mmail/textcodec.cc','-o',str(binary)],cwd=ROOT,check=True,capture_output=True)
            result=subprocess.run([str(binary)],capture_output=True,text=True,
                                  env={**os.environ,'ASAN_OPTIONS':'detect_leaks=0','UBSAN_OPTIONS':'halt_on_error=1'})
            self.assertEqual(result.returncode,0,result.stdout+result.stderr)

    def test_f4_configuration_colored_spaces_and_source_independence(self):
        for enabled in (True,False):
            with self.subTest(enabled=enabled),tempfile.TemporaryDirectory(prefix='mmail-ans-reader-') as folder:
                root=Path(folder);packet=prepare(root,subject='ANSI regression',sender='Tester',conferences=(161,101))
                with zipfile.ZipFile(packet) as z: members={n:z.read(n) for n in z.namelist()}
                body=b'\x1b[31;44m  \x1b[0mArt\n\x1b[30;41mR\x1b[30;44mB\x1b[0m\n\x01CHRS: CP437 2\n'
                members['messages.dat']=b' '*128+record(1,161,body,'ANSI regression')+record(2,101,b'Other conference\n','Legacy')
                with zipfile.ZipFile(packet,'w',zipfile.ZIP_DEFLATED) as z:
                    for n,b in members.items():z.writestr(n,b)
                config=root/'.mmailrc';config.write_text(config.read_text()+f'AnsiGraphics: {"Yes" if enabled else "No"}\nClockMode: Off\n')
                before=config.read_bytes();t=Terminal(Path(os.environ.get('MM_TEST_BINARY',str(ROOT/'mm'))),root,packet)
                try:
                    t.read(.5);t.send(b'\r',.08);t.send(b'\r',.12)
                    if not enabled:t.send(F4,.1)
                    self.assertIn('F4 ANSI:ON',t.screen())
                    self.assertEqual(effective(capture(t.output,25,100)[6][0]),(' ',1,4,0))
                    self.assertEqual(effective(capture(t.output,25,100)[7][0]),('R',0,1,0))
                    self.assertEqual(effective(capture(t.output,25,100)[7][1]),('B',0,4,0))
                    self.assertIn('Art',t.screen());t.send(b'd',.1);self.assertIn('Neg',t.screen());t.send(b'd',.1)
                    t.send(b'x',.1);self.assertIn('@CHRS: CP437 2',t.screen())
                    t.send(F4,.1);self.assertIn('F4 ANSI:OFF',t.screen())
                    t.send(b'v',.1);self.assertIn('ANSI View',t.screen());self.assertIn('Art',t.screen())
                    self.assertEqual(effective(capture(t.output,25,100)[2][0]),('R',0,1,0))
                    self.assertEqual(effective(capture(t.output,25,100)[2][1]),('B',0,4,0))
                    t.send(b'q',.1)
                    self.assertIn('F4 ANSI:OFF',t.screen());self.assertEqual(config.read_bytes(),before)
                    t.send(b'\x18',.1);self.assertEqual(t.process.wait(timeout=5),0)
                    self.assertEqual(t.attributes(),t.initial_attributes)
                finally:t.close()

    def test_capture_retains_background_color_on_spaces(self):
        grid=capture(b'\x1b[2J\x1b[31;44m  \x1b[0mX',2,10)
        self.assertEqual(effective(grid[0][0]),(' ',1,4,0))
        self.assertEqual(effective(grid[0][2]),('X',7,0,0))


if __name__=='__main__':unittest.main()
