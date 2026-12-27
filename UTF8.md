# Optional UTF-8 conferences

The screen border, welcome text and Windows console title identify this build
as **MultiMail 0.51.1-utf8**. Numeric mail protocol fields remain `0.51`;
configuration version parsing remains compatible with existing `0.51` files.

Generated message tearlines include the build's UTF-8 label, for example
`--- MultiMail/Linux v0.51.1 UTF-8` (or `MultiMail/Win` on Windows). This label
also appears in legacy replies; the conference setting still determines the
message encoding and whether a `CHRS: UTF-8 4` control line is written.

Build this version with wide curses, then open `INFOLINE.qwk`, select conference
161 (`UTF-8`), and press **Ctrl+U**. The key works in the conference list,
message list, message reader and message ANSI viewer. A message in this mode
shows `UTF-8` in its header. Press Ctrl+U again to restore its legacy encoding.
Plain `U` keeps its existing unread/unsubscribe functions.

The choice applies to reading, headers, quoting and replies for that conference.
It is remembered by BBS ID and external conference number for the current run,
including when reading personal collections or queued replies. It does not
change `.mmailrc` or `mmail.rc`, and resets when MultiMail exits. Other conferences
retain their previous encoding.

On **REPLY — Letters written by you**, Ctrl+U uses the destination conferences
of the queued replies. With one distinct destination it switches that conference
directly. With several destinations it opens a chooser sorted by external
conference number. Each row shows the number, description and current encoding.
Use Up/Down, Home/End or Page Up/Page Down to select a conference, then Enter to
toggle only that conference. Esc or Q cancels. A terminal resize also closes the
chooser and redraws the list. REPLY stays selected, with its filter and counters
preserved. Its Type field shows **UTF-8**, **Legacy** or **Mixed** for the eligible
destinations. Read-only QWK conferences support viewing too.

Inside the reply message list, reader or ANSI viewer, Ctrl+U switches the focused
message's destination directly. An empty REPLY displays a message asking you to
select a QWK conference or create a reply first. Switching does not rewrite an
existing REP archive or draft; it changes how the destination's text is viewed
and how subsequent replies are edited. Closing the chooser or switching in
either direction clears and repaints the full screen.

For an optional startup default, add this to your own configuration:

```text
Utf8Conferences: INFOLINE/161
```

Multiple defaults use commas, for example `INFOLINE/161, TESTBBS/42`. IDs are
case insensitive. The default setting is empty. Ctrl+U can temporarily override
either an enabled or disabled default. The existing `Charset`, `outCharset`
and `C` command keep their legacy meanings.

## Inspecting kludges and routing lines

After rebuilding, check `type -a mm`: running `mm` may select an older installed
copy instead of the project executable. Run `./mm` from the project directory
to use the build directly, or update your installed executable. Restart an
already-open MultiMail session after updating it. In the new build, F1 help
shows `F3,X,H - Kludges/SEEN-BY` in both message viewers.

Press **F3**, plain **X**, or plain **H** in the message reader or its **V** ANSI viewer to show or hide
technical lines. They start hidden; both viewers share the choice for the
current run, including REPLY and changes between legacy and UTF-8 encodings.
The bottom bar confirms `F3 Details:OFF`, `F3 Details:ON`, or
`F3 Details:ON(none)` when the packet contains no metadata for this message.
These letter keys do not use Ctrl: **Ctrl+X quits MultiMail**.
The lines use the configurable `Letter_Hidden` color. Ctrl+A prefixes appear
as printable `@` characters, and embedded control codes are shown literally.

X controls Ctrl+A kludges, `SEEN-BY:` lines, packet sections marked hidden,
and recognized unquoted `@MSGID`, `@REPLY`, `@PID`, `@TID`, `@TZUTC`, `@CHRS`,
`@CHARSET`, `@INTL`, `@FMPT`, `@TOPT`, `@FLAGS`, `@PATH`, and `@VIA` lines.
Quoted examples such as `MP> @CHRS: UTF-8 4` stay visible as message text.
Automatic reply quotes exclude technical lines regardless of X; existing
quoted examples remain part of the quote. Viewing does not change the packet.
The text reader's Save follows the displayed content; ANSI Save retains its
existing raw-message behavior.

Only metadata supplied in a packet can be displayed. INFOLINE message 117
contains the four quoted `MP> @...` lines, but its own hidden kludges are absent
from the supplied QWK. The supplied REP does include a hidden UTF-8 CHRS line.

## Message overview subjects

QWKE `Subject:`, `To:` and `From:` extensions are loaded before the first
overview is sorted or displayed. Opening a message is no longer needed to
obtain its complete subject. Ctrl+U refreshes the affected headers from the
packet metadata while retaining the focused message.

The overview retains its column proportions. Text that exceeds a column ends
with `…` in UTF-8 mode or `...` in legacy mode. Clipping uses complete characters
and terminal cells; an exact-fit final `ý` remains visible. The collection's
Area column and message flags retain their own space. Widen the terminal or
open the message to see a subject that needs more room.

`INFOLINE.010.qwk` contains two 42-character subjects ending in `ódy`, with no
period. Their 25-byte fallback fields end with an incomplete UTF-8 character;
the full QWKE extensions are intact. In UTF-8 view, both overview rows now use
those extensions immediately. The original archive is not changed.

## Vim and replies

`Utf8Editor` selects an editor command specifically for UTF-8 drafts. An empty
setting uses the existing `editor` command. This Vim example forces UTF-8 when
opening and saving, without a byte-order mark:

```text
Utf8Editor: vim --cmd "set encoding=utf-8 fileencodings=utf-8" -c "setlocal fileencoding=utf-8 nobomb"
```

UTF-8 signatures and taglines are preserved. Existing 8-bit assets are converted
using the console `Charset` setting when appended to a UTF-8 draft. The
editor receives a valid UTF-8 draft, including quoted text. A nonzero editor
exit status, invalid UTF-8 save, or text that cannot be represented in a legacy
destination stops the reply from being queued. The error displays the retained
draft path. That draft survives normal application exit in its `workXXXX`
directory; recover it before deleting that directory. Save the repaired draft
as UTF-8 before trying again. A leading UTF-8 BOM from an editor is removed.

Test sentence:

```text
Příliš žluťoulinkatý kůň úpěl ďábelské ódy.
```

Invalid incoming UTF-8 appears as `�` in the display and in quoted copies.
The original packet stays unchanged. QWK record sizes remain 128 bytes. The
reader and writer distinguish standalone QWK `0xE3` line separators from
valid UTF-8 sequences beginning with `0xE3`, such as Japanese text. QWKE 1.02
`To:`, `From:` and `Subject:` extensions preserve long headers; the 25-byte
fallback fields end at a complete UTF-8 character.

[FTS-5003.001](http://ftsc.org/docs/fts-5003.001) defines the charset control
line. UTF-8 replies include a hidden `^ACHRS: UTF-8 4` line, where `^A` means
the byte `0x01`. Input UTF-8 selection uses the conference setting described
above. This change adds UTF-8 alongside the existing CP437/Latin-1 support;
the other character sets listed in FTS-5003 are not implemented here.

## Extended real-packet testing

The opt-in INFOLINE campaign uses isolated copies of `INFOLINE.qwk` and
`infoline.rep`. It inventories every message and index pointer, visits all
116 UTF-8 messages, pages through multilingual and long messages, tests
60/80/100/120 columns at 25/40 rows, repeats encoding switches and validates
actual reply editing, saving and reloading. It records malformed incoming text
separately from application defects. Reading can update `INFOLINE.RED` in a
disposable copy; all other packet payloads and both original archives are checked.

```bash
python3 tools/infoline_campaign.py inventory
python3 tools/infoline_campaign.py linux
python3 tools/infoline_campaign.py prepare-windows
```

After building the native console helper, run the prepared Windows cases:

```bat
build\windows\infoline-campaign\run.cmd
```

The native helper also supports a `unicode-pages` scenario through `--infoline`.
Results, raw PTY transcripts, console snapshots and generated reply copies are
under `build/validation/infoline-campaign` and `build/windows/infoline-campaign`.
Generate the combined JSON and Markdown report with:

```bash
python3 tools/infoline_campaign.py report
```

For a separately built sanitizer executable, pass `--binary PATH --platform
linux-sanitized`, with `ASAN_OPTIONS=detect_leaks=0` and
`UBSAN_OPTIONS=halt_on_error=1`. The regular unit suite skips the long campaign;
`MM_INFOLINE_EXTENSIVE=1` enables it when explicitly requested. Findings and
follow-up repair steps are recorded in the existing SQLite databases.

## Terminal settings

Ctrl+U changes text interpretation inside MultiMail. It does not send a terminal
encoding-switch escape sequence or change the console code page. Switching
in either direction clears and repaints the complete screen, including the
message ANSI viewer. Switching back reconstructs the display from the original
message bytes, including the original header fields. Long QWKE header lines are
consumed in full before body parsing, and the ANSI title has its own storage.
Scrolled views are clamped to the new layout's valid range. Window rendering
returns to the applicable mode when moving to another conference.

Terminal settings are saved before the application starts curses and before
external commands run. POSIX terminal attributes are restored after an external
editor and on normal application exit. Windows additionally restores console
input/output modes, input/output code pages, cursor settings, text attributes
and window title. Forced process termination cannot run application cleanup.

Linux requires a UTF-8 locale and a terminal font containing the characters.
Native Windows uses wide PDCurses console calls; it does not require `chcp
65001`. Glyph coverage and complex-script shaping depend on the terminal and
font. PDCurses 3.9 wincon stores BMP characters in individual console cells;
its layout can differ from a Linux terminal for wide and combining characters.
Unicode ANSI mode supports basic text, cursor and color sequences; animation
shows the completed frame.

## Build and verification

Linux/WSL needs G++, make, wide ncurses development headers, `zip`, `unzip`,
Python 3.10+ and Vim for the integration tests. From the source directory:

```bash
make -j4
python3 -m unittest discover -s tests -v
./mm INFOLINE.qwk
```

The default GNU build links `ncursesw`. A legacy narrow build is available with
`make clean` followed by `make WIDE=N`; Ctrl+U reports that a wide build is
required. Clean the objects before switching back to a wide build.

For native Windows, install Visual Studio 2022 C++ build tools and extract
[PDCurses 3.9](https://github.com/wmcbrine/PDCurses/releases/tag/3.9) into
`build/windows/PDCurses-3.9`. The upstream tag archive used for verification has
SHA256 `590dbe0f5835f66992df096d3602d0271103f90cf8557a5d124f693c2b40d7ec`
(`https://codeload.github.com/wmcbrine/PDCurses/tar.gz/refs/tags/3.9`). Run:

```bat
tools\build_windows.cmd
```

The script builds PDCurses with `WIDE=Y UTF8=Y`, builds `mm.exe`, and compiles
and runs the codec tests. It also compiles `build/windows/winconsole-smoke.exe`.
Pass a different PDCurses directory as the script's first argument if needed.
Add `--rebuild` as the second argument to force all project source files to be
compiled, for example `tools\build_windows.cmd build\windows\PDCurses-3.9 --rebuild`.
The native console test requires Python and 7-Zip in its default Windows
installation location. Prepare a fresh isolated fixture from the project root:

```bat
py -3 -c "import sys; from pathlib import Path; sys.path.insert(0,'tests'); from terminal_fixture import prepare; p=Path.cwd(); prepare(p/'build/windows/smoke',str(p/'build/windows/winconsole-smoke.exe')+' --editor',windows=True)"
build\windows\winconsole-smoke.exe "%CD%\mm.exe" "%CD%\build\windows\smoke"
```

For the additional native test with two queued reply destinations:

```bat
py -3 -c "import sys; from pathlib import Path; sys.path.insert(0,'tests'); from terminal_fixture import prepare,replies; p=Path('build/windows/replies'); prepare(p,enabled=True,windows=True); replies(p,(161,101))"
build\windows\winconsole-smoke.exe "%CD%\mm.exe" "%CD%\build\windows\replies" --replies
```

The test drives an isolated hidden Windows console and writes
`build/windows/console-smoke.log`. It verifies actual console cells and Unicode
keyboard input, reply editing, session-only toggling and terminal restoration.
The second test writes `build/windows/console-replies.log` and verifies the REPLY
chooser, cancellation, aggregate status, focused-message switching and unchanged
REP bytes. Linux PTY tests also cover scrolling a chooser with 24 destinations,
duplicate destinations, filters, deletion, read-only areas and session reset.
Linux PTY tests also exercise Vim, failed saves, recovery after exit, REP reload
and a copied real INFOLINE packet. The original `INFOLINE.qwk` is hash checked.

The subject tests also hash-check `INFOLINE.010.qwk`, capture first-overview
cells at 60/80/100/120 columns and compare 20 switch cycles. Set
`MM_SUBJECT_EVIDENCE=build/validation/subject-screens` when running the Python
suite to save its cell snapshots and raw PTY transcripts. The native console
harness accepts `--subjects` (startup UTF-8) and `--subjects-toggle` (Ctrl+U)
with isolated fixtures containing a copy of the packet as `down/testbbs.qwk`
and `Utf8Conferences: INFOLINE/161` enabled only for the first case. It writes
`console-subjects*.log` and UTF-16LE console snapshots under `build/windows`.

## SQLite indexes and implementation worklist

See [tools/README.md](tools/README.md) for rebuilding and querying the source and
specification indexes. `worklist.sqlite` records implementation steps, their
dependencies, status and append-only evidence:

```bash
python3 tools/worklist.py list
python3 tools/worklist.py list --unfinished
python3 tools/worklist.py history terminal
```

`warnings_errors.sqlite` records build, test and display diagnostics with
evidence and worklist links. The compiler repair groups cover ANSI buffer bounds,
legacy editing, split subjects, string termination, packet fields and the Windows
mouse macro. Sanitizer discoveries and fixture corrections have separate steps.
See [tools/README.md](tools/README.md) for diagnostic commands and status rules.

Split replies reserve the complete part-number suffix within the existing
513-byte subject limit and keep UTF-8 characters intact. Part files are prepared
before removing the original reply; an open/write/close failure retains it.
Corrupt OPX Pascal-string lengths and oversized OMEN reply string lengths now
produce an error. All OMEN reply records are checked before importing the set.

`tests/test_warning_repairs.py` exercises buffer limits with AddressSanitizer and
UndefinedBehaviorSanitizer and drives real terminal editing, status bars, ANSI
switches, split failures and malformed packets. Its isolated value-method
harness omits vptr checks because UI vtables are not linked; the full application
sanitizer build includes them. Leak checking is disabled under the sandbox's
ptrace. The native console harness also accepts `--mouse` with `Mouse: Yes` and
`Mouse subject` as the fixture subject, checking actual console mouse events.
