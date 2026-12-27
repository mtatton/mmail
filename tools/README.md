# MultiMail development tools

The application is MultiMail 0.51: C++ code in `mmail/` and `interfac/`, plus
the root `config.h`. The source index uses Python 3.10+ and its standard-library
SQLite module. No Python packages, model download, API key, database server or
network access are required.

## Review of the supplied tools

| Tool | Assessment for this project |
| --- | --- |
| Root Makefile, G++, curses | The existing Linux application build. Run `make`; `make -n` previews commands. `INSTALL.md` describes the other supported platforms and build files. |
| `build_vdb.py` | Adapted for MultiMail C/C++ source. Builds the populated SQLite index described below. |
| `search_vdb.py` | Adapted to search that index locally by words and identifiers. |
| `cpp_source.py`, `vdb_common.py` | New shared helpers for source chunking, symbol extraction and consistent vector encoding. |
| `dev.py` | Copied from PLSQLWKS. Its installation, lint, test, CI and release commands assume absent Python package metadata, constraints, plugins and Oracle test configuration. Use MultiMail's Makefile and the index test command below. |
| `coverage_gate.py`, `coverage_baseline.json` | Evaluate Python coverage reports against PLSQLWKS file and interpreter baselines. They do not measure MultiMail's C++ coverage and are not part of index validation. |
| `plugin_catalog.py` | Queries a PLSQLWKS plugin catalog. MultiMail has no matching plugin packages or catalog; the source builder no longer generates one. |
| `playkeys.py` | Its pseudo-terminal playback engine accepts a child command after `--`, so it could drive `./mm` with suitable scenarios. Its default child, recording names and all supplied `.keys` scenarios target PLSQLWKS. No MultiMail UI scenarios are supplied. |
| `putty_keys.ps1`, `windows_keys.cmd` | Windows keyboard translation helpers configured for PLSQLWKS shortcuts. They are not required by MultiMail or the index and have not been adapted. |
| `chat_choices.py` | Independent reporter for choices in local Codex chat logs, with project filtering. It is optional and is not used to build or search the source index. |
| `scenarios/`, including CSV fixtures | SQL editor and plugin demonstrations for PLSQLWKS. They do not test MultiMail. |

The unrelated tools and scenarios remain in place. The optional UTF-8 application
change and its Linux/Windows build and test tools are described in
[UTF8.md](../UTF8.md).

## Build and search the source index

Run from the MultiMail project root:

```bash
python3 tools/build_vdb.py
python3 tools/search_vdb.py "QWK packet"
python3 tools/search_vdb.py "AnsiWindow::search" --collection symbols
python3 tools/search_vdb.py "character conversion" --limit 10
```

`--root PATH` selects the MultiMail source root. `--out PATH` changes the output
directory; relative paths are relative to the working directory. `--dims N`
changes vector dimensions from the default 384. For a different output directory,
pass its database to search with `--db PATH/source_chunks.sqlite`.

The builder reads `config.h` and `.c`, `.cc`, `.cpp`, `.cxx`, `.h`, `.hh`, `.hpp`
and `.hxx` files under `mmail/` and `interfac/`, including nested directories.
It skips hidden directories, symlinks, `build`, `dist`, `vdb`, Python caches and
the selected output directory. Python tools, documentation and tests are not
included. Inputs must decode as UTF-8; a decoding failure stops the build.

The output consists of:

- `vdb/source_chunks.sqlite`: the populated source index.
- `vdb/manifest.json`: input paths, SHA256 hashes, line counts, build settings,
  chunk counts and the database checksum.
- `vdb/README.md`: generated usage instructions.

Source windows are at most 80 lines with 20 lines of overlap, covering every
nonempty source file. Empty files are recorded in `source_files` and the manifest.
Symbol chunks cover class, struct and function definitions, including qualified
methods, constructors, destructors and operators. Long definitions are also
windowed. The lexical scanner masks comments, literals and preprocessor
directives to find boundaries; it does not expand macros, compile code or
resolve conditional branches. Both branches remain searchable. Unrecognized
syntax is still covered by source windows; symbol extraction is best effort.

Search selects an exact indexed symbol when the query names one, such as
`AnsiWindow::search`. Otherwise it requires at least one shared token and ranks
normalized BLAKE2 hashed token vectors by cosine similarity. It recognizes whole
and qualified identifiers and their snake-case, camel-case and acronym parts.
It measures vocabulary overlap rather than semantic meaning; queries without
matching tokens return no results. Each result includes its relative source
path, inclusive line range, kind, symbol, score and a short source excerpt.
`--collection chunks` selects source windows, `--collection symbols` selects
definitions, and omitting the option searches both. The default limit is five.

Search opens the database read-only and uses its stored vector dimensions.
Databases from the former PLSQLWKS tools are incompatible; rebuild the index
with the MultiMail builder instead of renaming an old database.

## Inspect and maintain the database

The schema is identified by `metadata.format = multimail-local-vdb-v1`:

| Table | Content |
| --- | --- |
| `source_files` | Relative input paths, SHA256 hashes and line counts |
| `chunks` | Collection, file, kind, symbol, line range, token count and source text |
| `vectors` | One normalized little-endian float32 vector per chunk, with dimensions |
| `metadata` | Format, project, model/tokenizer, dimensions, build time and settings |
| `chunk_fts` | Optional FTS5 index over paths, symbols, kinds and source text |

FTS5 is populated when available in Python's SQLite build; `metadata.fts5` is
`1` when present and `0` otherwise. Vector search works in either case. FTS5
can also be queried directly; for example:

```bash
sqlite3 vdb/source_chunks.sqlite "SELECT c.file_path, c.start_line, c.symbol FROM chunk_fts JOIN chunks c ON c.id = chunk_fts.rowid WHERE chunk_fts MATCH 'QWK' ORDER BY rank LIMIT 5;"
```

Rebuild after source changes. The builder prepares and checks a complete
replacement in a temporary directory before publishing it. Database replacement
is atomic, while the README and manifest are published individually. Repeating
a build produces the same chunks and vectors; timestamps and database checksums
can change. A `.build.lock` rejects concurrent builds. If a process was killed,
check that no builder is running before removing a stale lock. Existing output
directories must be empty or have a recognized MultiMail VDB manifest; output
symlinks and source-directory destinations are rejected.

Run the index tests without installing anything:

```bash
python3 -m unittest discover -s tests -v
```

The index tests cover C++ extraction, window coverage, input filtering, vector/query
compatibility, rebuilds, failed builds, output protection, optional FTS5 and CLI
errors. They also check complete coverage and representative queries against a
temporary index of the actual source. They do not rebuild the delivered index.
The complete suite also compiles the codec harness and launches the Linux
application in isolated PTYs; build `mm` first and have Vim, zip and unzip on PATH.

## Specification indexes

QWKE 1.02 and FTS-5003.001 use separate SQLite databases with the same vector
schema and search CLI. These indexes contain specification text only; they
record original line numbers, input encoding and SHA256 hashes.

```bash
python3 tools/build_vdb.py --spec qwke.txt
python3 tools/search_vdb.py "message header Subject" --db vdb/specs/qwke_1_02.sqlite
python3 tools/build_vdb.py --spec doc/fts-5003.001.txt --out vdb/specs/fts5003
python3 tools/search_vdb.py "CHRS UTF-8 level" --db vdb/specs/fts5003/fts_5003_001.sqlite
```

`qwke.txt` is the supplied CP437 QWKE Specification 1.02. `doc/fts-5003.001.txt`
is the ASCII document downloaded from http://ftsc.org/docs/fts-5003.001.
The builder rejects unrelated versions and HTML. `--out` and `--dims` are
available for either specification. Each specification needs its own directory.

## Worklist

`worklist.sqlite` is independent of the vector indexes. `steps`, `dependencies`
and append-only `events` track progress and verification evidence. Views
`completed_steps` and `unfinished_steps` expose the two lists directly.

```bash
python3 tools/worklist.py list
python3 tools/worklist.py list --unfinished
python3 tools/worklist.py history
python3 tools/worklist.py set STEP in_progress --evidence "Concrete work or verification evidence"
```

`init` seeds missing plan steps without resetting existing history. Starting or
completing a step requires completed dependencies; status changes require evidence.

## Warnings and errors

`warnings_errors.sqlite` is maintained by `diagnostics.py`, using Python's
standard library. It is separate from the source/specification vector indexes
and is not opened by the mail reader.

`runs` records the command, platform, source identity, exit status and log
checksum. `issues` groups findings by a stable fingerprint and links them to
`worklist.sqlite` step IDs. `occurrences` preserves the original messages,
locations and evidence for each run; `issue_events` is append-only status
history. Repeated imports of the same run add nothing. Use `--run-key` to
distinguish actual runs with identical commands, source and output.

```bash
python3 tools/diagnostics.py init
python3 tools/diagnostics.py import-log build/validation/subject-linux-tests.log --kind test --platform linux --command "python3 -m unittest discover -s tests -v"
python3 tools/diagnostics.py import-log build/windows/warnings-build-and-console.log --kind build --platform windows --log-encoding cp852 --command "tools\\build_windows.cmd PDCURSES_PATH --rebuild"
python3 tools/diagnostics.py list --open
python3 tools/diagnostics.py show 16
python3 tools/diagnostics.py resolve 16 --evidence "Passing first-overview regression and native console checks; see validation logs"
```

The importer recognizes GCC/MSVC compiler diagnostics and unittest/native
console failures. Failed commands without a recognized diagnostic receive a
command-failure issue with the log excerpt. Supply `--exit-code` for failures;
its default is zero. `--source-id` can identify a historical build; otherwise
the current C/C++ inputs are hashed. Preserve the original logs, including their
source hashes, when importing evidence later. Imported source locations are
recorded even when the same issue moves to another line.
Logs default to UTF-8 and are decoded strictly. Use `--log-encoding` for another
encoding; Czech MSVC diagnostics in this environment use `cp852`. Original log
checksums always cover the original bytes.

For a display or input finding, use `record LOG --category display|input
--severity warning|error --rule STABLE_CODE --message "Description"
--platform PLATFORM --command "Reproduction" --work-step STEP`.
Each record retains the UTF-8 evidence file's contents and checksum. Worklist
links are checked against existing step IDs before import.

Issue statuses are `open`, `in_progress`, `resolved` and `deferred`; use
`set ISSUE STATUS --evidence "Reason"` to change them. Resolution requires
evidence. An issue observed in a new run after resolution reopens; importing
an old run again does not reopen it. Missing warnings in an incremental build
do not resolve issues. A recurrence never rewrites completed worklist history;
add a corrective worklist step and use `link ISSUE STEP --evidence "Reason"`
to record its repair assignment, or import new evidence with `--work-step`.

The subject repair seeds the original display defects and all compiler
warnings from a complete 31-unit audit. Compiler repairs are linked to groups
for allocation bounds, overlapping copies, split subjects, text termination,
fixed-width packet fields and the Windows/PDCurses `MOUSE_MOVED` macro collision.
Full-application sanitizer findings and stale validation fixtures have their
own corrective worklist entries. Historical imports retain the original log
bytes; the incorrectly decoded Windows finding is superseded by its CP852 import.
The malformed
fallback in `INFOLINE.010.qwk` is an input finding; its original bytes are kept.
