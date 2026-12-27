"""Date order deliberately differs from packet, subject and message-number order."""
import zipfile
from terminal_fixture import prepare, record


def dated(number, conference, subject, date, body=None):
    data = bytearray(record(number, conference, body or (subject + '\n').encode(), subject))
    data[8:16] = date[:8].encode().ljust(8)
    data[16:21] = date[9:14].encode().ljust(5)
    return bytes(data)


def fixture(root, windows=False, many=False, replies=False):
    conferences = (161, 101, 110, 111) if not many else tuple(range(101, 132)) + (161,)
    packet = prepare(root, windows=windows, enabled=True, conferences=conferences)
    messages = [dated(1, 161, 'Oldest', '12-31-24 23:59'),
                dated(99, 161, 'Middle', '01-01-25 00:00'),
                dated(2, 161, 'Newest Příliš', '12-01-26 20:00',
                      ('Příliš žluťoulinkatý kůň úpěl ďábelské ódy.\n' + 'Long body\n' * 40).encode()),
                dated(4, 161, 'A equal date', '12-01-26 20:00'),
                dated(3, 161, 'Unknown date', 'bad-date xx:xx'),
                dated(7, 101, 'Latest activity', '12-15-26 10:00'),
                dated(8, 110, 'Only unknown', 'bad-date xx:xx')]
    if many:
        messages.extend(dated(n, 161, f'History {n:03}', f'01-{n-9:02}-24 12:00') for n in range(10, 40))
    with zipfile.ZipFile(packet) as z:
        members = {n: z.read(n) for n in z.namelist()}
    members['messages.dat'] = b' ' * 128 + b''.join(messages)
    with zipfile.ZipFile(packet, 'w', zipfile.ZIP_DEFLATED) as z:
        for n, data in members.items(): z.writestr(n, data)
    config = root / ('mmail.rc' if windows else '.mmailrc')
    # Omit these keys so tests exercise actual application defaults.
    config.write_text('\n'.join(line for line in config.read_text().splitlines()
                                if not line.startswith(('AreaMode:', 'LetterMode:', 'LetterSort:', 'AreaSort:')))
                      + '\nClockMode: Off\nUseLynxNav: No\n')
    if replies:
        with zipfile.ZipFile(root / 'up/testbbs.rep', 'w', zipfile.ZIP_DEFLATED) as z:
            z.writestr('testbbs.msg', b'TESTBBS'.ljust(128) + dated(1, 161, 'Old reply', '01-01-24 12:00')
                       + dated(2, 161, 'New reply', '12-01-26 12:00'))
    return packet
