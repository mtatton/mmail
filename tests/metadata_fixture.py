"""Shared native-console and PTY metadata acceptance packets."""
import zipfile
from terminal_fixture import prepare, record, SENTENCE

NAMES = ('MSGID', 'REPLY', 'PID', 'TID', 'TZUTC', 'CHRS', 'CHARSET',
         'INTL', 'FMPT', 'TOPT', 'FLAGS', 'PATH', 'VIA')
MARKERS = ('@MSGID: 2:423/81.44 84110f2b', '@TID: Mystic BBS 1.12 A47',
           '@TZUTC: 0200', '@CHRS: UTF-8 4', 'SEEN-BY: 423/81 99', '@PATH: 423/81')


def fixture(root, enabled=True, windows=False, editor='vim', body=None):
    packet = prepare(root, enabled=enabled, windows=windows, editor=editor,
                     subject='Metadata inspection', sender='Tester')
    if body is None:
        body = ('\x01MSGID: 2:423/81.44 84110f2b\n@TID: Mystic BBS 1.12 A47\n'
                '\x01TZUTC: 0200\n@CHRS: UTF-8 4\n' + SENTENCE + '\n'
                ' MP> @CHRS: quoted example\n@MSGIDish: ordinary text\n'
                '\x1b[31mRed body text\x1b[0m\nSEEN-BY: 423/81 99\n\x01PATH: 423/81\n')
    with zipfile.ZipFile(packet) as archive:
        members = {n: archive.read(n) for n in archive.namelist()}
    members['messages.dat'] = b' '*128 + record(1, 161, body.encode(), 'Metadata inspection')
    members['messages.dat'] += record(2, 161, body.encode(), 'Next metadata message')
    members['messages.dat'] += record(3, 161, b'Body without routing information.\n MP> @CHRS: quoted example\n', 'No metadata')
    members['messages.dat'] += record(4, 101, b'Legacy text\n', 'Legacy', encoding='cp437')
    with zipfile.ZipFile(packet, 'w', zipfile.ZIP_DEFLATED) as archive:
        for name, data in members.items(): archive.writestr(name, data)
    return packet
