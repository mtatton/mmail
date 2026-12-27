"""Fast checks for the campaign oracle; the real campaign is explicitly opt-in."""
import os
import unittest
from tools.infoline_campaign import records, qwk_decode, cells, inventory, run_linux, DEFAULT_OUT, ROOT


class CampaignOracleTests(unittest.TestCase):
    def test_terminal_delete_and_insert_characters_used_by_ncurses(self):
        from terminal_driver import Terminal
        terminal=Terminal.__new__(Terminal)
        terminal.rows=2;terminal.columns=20
        terminal.output=bytearray(b'Hello Michiel,\x1b[1;2Hi\x1b[3P')
        self.assertEqual(terminal.screen().splitlines()[0].rstrip(),'Hi Michiel,')
        terminal.output.extend(b'\x1b[1;2H\x1b[3@ello')
        self.assertEqual(terminal.screen().splitlines()[0].rstrip(),'Hello Michiel,')

    def test_utf8_e3_is_distinct_from_qwk_line_separator(self):
        self.assertEqual(qwk_decode('あいう'.encode()+b'\xe3end\r\n'), 'あいう\nend\n'.encode())

    def test_malformed_bytes_are_preserved_for_input_diagnostics(self):
        self.assertEqual(qwk_decode(b'a\xff\xe3b\x00'),b'a\xff\nb ')

    def test_invalid_record_bounds_are_rejected(self):
        with self.assertRaises(ValueError):list(records(bytes(127)))
        header=bytearray(b' '*128);header[116:122]=b'9     '
        with self.assertRaises(ValueError):list(records(bytes(128)+header))

    def test_cell_prefix_preserves_final_character_and_wide_cells(self):
        self.assertEqual(cells('Příliš',6),'Příliš')
        self.assertEqual(cells('A界ý',3),'A界')


@unittest.skipUnless(os.environ.get('MM_INFOLINE_EXTENSIVE')=='1','opt-in real-packet campaign')
class InfolineExtendedTests(unittest.TestCase):
    def test_extended_linux_campaign(self):
        inventory(DEFAULT_OUT)
        result=run_linux(DEFAULT_OUT,ROOT/'mm')
        self.assertEqual(result['failed'],0,DEFAULT_OUT/'linux/results.json')
