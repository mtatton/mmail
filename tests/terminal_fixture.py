"""Synthetic QWKE 1.02 packet and isolated test configuration."""
from pathlib import Path
import math
import zipfile

SENTENCE = "Příliš žluťoulinkatý kůň úpěl ďábelské ódy."
FROM = "Žluťoučký kůň abcdefghijklmnop"


def fixed(value, limit=25, encoding="utf-8"):
    data = value.encode(encoding)[:limit]
    if encoding == "utf-8":
        data = data.decode("utf-8", errors="ignore").encode("utf-8")
    return data.ljust(limit, b" ")


def record(number, conference, body, subject, sender="Tester", encoding="utf-8", qwk_lines=True):
    if qwk_lines:
        body = body.replace(b"\n", b"\xe3")
    blocks = math.ceil(len(body) / 128)
    header = bytearray(b" " * 128)
    header[1:8] = str(number).encode().ljust(7)
    header[8:16] = b"10-15-26"
    header[16:21] = b"20:00"
    header[21:46] = fixed("All", encoding=encoding)
    header[46:71] = fixed(sender, encoding=encoding)
    header[71:96] = fixed(subject, encoding=encoding)
    header[108:116] = b"0       "
    header[116:122] = str(blocks + 1).encode().ljust(6)
    header[122] = 0xe1
    header[123:125] = conference.to_bytes(2, "little")
    return bytes(header) + body.ljust(blocks * 128, b" ")


def replies(root: Path, conferences=(161,)):
    """Seed real QWK reply records; conference order deliberately follows input."""
    data = b"TESTBBS".ljust(128)
    for conference in conferences:
        unicode = conference == 161
        encoding = "utf-8" if unicode else "cp437"
        text = SENTENCE if unicode else "Legacy café"
        data += record(conference, conference, (text + "\n").encode(encoding),
                       "Reply " + str(conference), encoding=encoding)
    with zipfile.ZipFile(root / "up" / "testbbs.rep", "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("testbbs.msg", data)


def prepare(root: Path, editor: str = "vim", enabled: bool = False, windows: bool = False,
            subject: str = SENTENCE, sender: str = FROM, lines: int = 1, conferences=(161, 101)):
    root.mkdir(parents=True, exist_ok=True)
    for directory in ("down", "up", "save"):
        (root / directory).mkdir(exist_ok=True)
    for artifact in (root / "up" / "testbbs.rep", root / "down" / "testbbs.red"):
        artifact.unlink(missing_ok=True)
    packet = root / "down" / "testbbs.qwk"
    controls = ["UTF8 Test BBS", "Test", "Test", "Sysop", "0,TESTBBS", "10-15-2026,20:00:00",
                "Tester", "", "0", "2", str(len(conferences)-1)]
    for conference in conferences:
        controls.extend((str(conference), {161: "UTF-8", 101: "Legacy"}.get(conference, f"Conference {conference}")))
    controls.extend(("", "", ""))
    body = ("Subject: " + subject + "\nFrom: " + sender + "\n\n" +
            (SENTENCE + "\n\n\x1b[31mČervená řádka\x1b[0m\nあいうえお\n") * lines).encode("utf-8") + b"Malformed: \xff\n"
    with zipfile.ZipFile(packet, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("control.dat", "\r\n".join(controls) + "\r\n")
        archive.writestr("door.id", "DOOR = Test\r\nVERSION = 1.02\r\nMIXEDCASE = YES\r\n")
        archive.writestr("toreader.ext", "ALIAS Tester\r\n" + "".join(f"AREA {n} aOE\r\n" for n in conferences))
        archive.writestr("messages.dat", b" " * 128 + record(1, 161, body, subject, sender) +
                         record(2, 101, "Legacy café\n\x1b[31mRed café\x1b[0m end\n".encode("cp437"), "Legacy", encoding="cp437"))
    # Existing display/editor campaigns use their original subject/packet
    # ordering explicitly. navigation_fixture removes these to test defaults.
    configuration = ("Version: 0.51\nUseColors: Yes\nAreaMode: All\nLetterMode: All\n"
                     "AreaSort: Packet\nLetterSort: Subject\n"
                     "IgnoreNDX: Yes\nMouse: No\nUseTaglines: No\nAutoSaveReplies: Yes\n"
                     "QuoteWrapCols: 78\nCharset: Latin-1\n"
                     f"editor: {editor}\nUtf8Editor: {editor}\n"
                     f"Utf8Conferences: {'TESTBBS/161' if enabled else ''}\n")
    if windows:
        configuration += 'zipUncompressCommand: "C:\\Program Files\\7-Zip\\7z.exe" e -y\n'
        configuration += 'zipCompressCommand: "C:\\Program Files\\7-Zip\\7z.exe" a -tzip -y\n'
    (root / ("mmail.rc" if windows else ".mmailrc")).write_text(configuration, encoding="utf-8")
    return packet
