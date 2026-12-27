# ANSI graphics in MultiMail 0.51.1-utf8

Opening a conference message containing ANSI commands now displays its colors
and graphics in the normal message reader. Ordinary messages retain their text
layout. The header and existing reply/navigation commands remain available.

- **F4** switches automatic ANSI rendering on/off for the current conference
  during this run. The footer confirms ON, OFF or ON(none). In REPLY and PERSONAL
  it applies to the message's actual destination conference. Restarting resets
  the choice; it does not write your configuration.
- **[** and **]** pan one column left/right when artwork is wider than the
  viewport. The default canvas is 80 columns, independent of terminal width.
  A valid terminal SAUCE00 record can specify a width up to 512 columns.
- **V** opens the dedicated viewer, including when F4 has selected plain text.
  Its ANSI parsing shares the new module. Animation replays the rendered rows;
  the existing AVATAR, BSAVE and at-code modes remain available there.
- **Ctrl+U** still controls the conference encoding. CP437 graphics are mapped
  to Unicode for display; UTF-8 conferences use UTF-8 decoding. ANSI rendering
  does not select or change the message encoding.
- **F3**, **X** and **H** still show/hide technical metadata. Inspection lines
  are literal text, not commands. Automatic quotes exclude technical metadata.

Automatic ANSI is enabled by default. To start in plain text, add:

```text
AnsiGraphics: No
```

F4 overrides that setting for the current session. Quoting and the reader's
text save continue to use the existing source-text path. The dedicated viewer's
save preserves the original control sequences. Reading does not rewrite bodies.

The module understands SGR colors and attributes, cursor movement/positioning,
saved positions, line/screen erasure, autowrap, tabs and CP437 graphic symbols.
Bright backgrounds use additional curses pairs without repurposing the UI
palette. Extended RGB colors, including the BBS-advertisement `CSI ... t` form,
are approximated to the 16-color palette; terminals with fewer colors use their
available palette. Unsupported terminal commands are consumed without executing
them on the user's terminal. Allocation is limited to 1,000,000 cells and 10,000
rows. Invalid dimensions do not allocate an unbounded canvas.

## Algorithm reference

`mmail/ans.cc` is a new C++98 implementation based on the canvas, CP437 mapping,
cursor and SGR approach in PYANS by nobody (2022). The reference is
`/home/unu/dev/pyans/ans.py`, SHA256
`89e90ddb37a0d65928c25d44c8f56b20cdb5622460fa7851ba66ded9062a4639`.
It adds MultiMail's cursor operations, UTF-8 and input bounds; it does not
copy pyans's terminal setup, global color allocation or key bindings. Python
and pyans are not runtime requirements for MultiMail.

## Reproducing BBS_ADS acceptance

`INFOLINE.qwk` conference 107 contains 6,567 BBS_ADS messages, 3,521 with ANSI
escapes and 248 distinct ANSI bodies. The original archive is a read-only input;
tests build isolated packets. Run from the project root:

```sh
mkdir -p build/validation/ansi-release
g++ -std=c++98 -Wall -Wextra -pedantic -O1 -g \
  -fsanitize=address,undefined -fno-omit-frame-pointer -no-pie \
  tests/test_ans.cc mmail/ans.cc mmail/textcodec.cc \
  -o build/validation/ansi-release/ans-test
ASAN_OPTIONS=detect_leaks=0 build/validation/ansi-release/ans-test
PYTHONDONTWRITEBYTECODE=1 python3 tools/ansi_campaign.py inventory
PYTHONDONTWRITEBYTECODE=1 python3 tools/ansi_campaign.py module
PYTHONDONTWRITEBYTECODE=1 python3 tools/ansi_campaign.py linux
PYTHONDONTWRITEBYTECODE=1 python3 tools/ansi_campaign.py windows-prepare
```

The module phase reads the original pyans reference for differential checks.
It records reference limitations separately: full-width wrapping, bright
backgrounds, blink, terminal controls and broken escape sequences. Independent
C++ expectations cover corrected behavior, malformed input and Unicode.

The native console driver accepts `--ansi` with the prepared Windows fixture.
Both platform campaigns check actual glyphs and background/foreground colors at
60/80/100/120 columns, F4 and Ctrl+U cycles, panning, the V viewer and terminal
restoration. Blink phase is normalized only for blink-marked cells in Windows
frame comparisons. Linux screen captures are saved as SVG for visual review.
Results and hashes are under `build/validation/ansi-release`; the worklist and
warnings/errors databases link the completed checks to the release source.
