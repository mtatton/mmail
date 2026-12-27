#!/usr/bin/env python3
"""Persistent implementation steps and verification evidence for this change."""
from __future__ import annotations

import argparse
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

STEPS = (
    ("tracking", "SQLite worklist and transition tests", ()),
    ("specification", "QWKE 1.02 specification index and retrieval", ("tracking",)),
    ("encoding", "Conference encoding defaults and session-only Ctrl+U", ("specification",)),
    ("display", "Unicode rendering, input and ANSI viewing", ("encoding",)),
    ("replies", "UTF-8 editor drafts and QWKE round trips", ("display",)),
    ("linux", "Linux tests, Vim and real INFOLINE packet", ("replies",)),
    ("windows", "Native Windows build and runtime verification", ("replies",)),
    ("documentation", "User documentation and refreshed source index", ("linux",)),
    ("review", "Final checks and remaining limitations", ("windows", "documentation", "ftsc", "terminal", "redraw", "cycles")),
    ("ftsc", "FTS-5003.001 index and UTF-8 CHRS identifier", ("specification",)),
    ("terminal", "Restore terminal settings across toggles, editors and exit", ("encoding",)),
    ("redraw", "Force complete repaint on both UTF-8 switch directions", ("display",)),
    ("cycles", "Repeated switches match fresh views without stale headers", ("redraw",)),
    ("identity", "Display MultiMail 0.51-utf-8 without changing protocol versions", ("cycles",)),
    ("reply_area_toggle", "Resolve REPLY destinations and choose conference for Ctrl+U", ("cycles",)),
    ("reply_followup_validation", "Verify REPLY switching on Linux and Windows, update docs and indexes", ("identity", "reply_area_toggle")),
    ("diagnostics_inventory", "SQLite warnings/errors inventory with evidence and repair links", ("reply_followup_validation",)),
    ("subject_reproducer", "First-overview and final-character subject regressions", ("diagnostics_inventory",)),
    ("qwk_header_refresh", "Load QWKE metadata before display and refresh after encoding changes", ("subject_reproducer",)),
    ("subject_cell_clipping", "Clip overview fields by cells with explicit ellipsis and intact borders", ("subject_reproducer",)),
    ("subject_platform_validation", "Verify INFOLINE.010 subjects and repeated switches on Linux/Windows", ("qwk_header_refresh", "subject_cell_clipping")),
    ("subject_followup_review", "Refresh documentation, indexes and diagnostics resolution evidence", ("subject_platform_validation",)),
    ("repair_allocation_bounds", "Review ANSI packed-line allocation bounds warning", ("subject_followup_review",)),
    ("repair_overlapping_copies", "Repair overlapping legacy editor buffer copies", ("subject_followup_review",)),
    ("repair_split_subject_bounds", "Repair split-reply subject buffer bounds", ("subject_followup_review",)),
    ("repair_text_termination", "Review tagline termination and reader status clipping warnings", ("subject_followup_review",)),
    ("audit_packet_field_bounds", "Audit fixed-width QWK, Blue Wave, OMEN and OPX field copies", ("subject_followup_review",)),
    ("repair_windows_mouse_macro", "Resolve Windows/PDCurses MOUSE_MOVED macro collision", ("subject_followup_review",)),
    ("repair_ui_state_initialization", "Initialize navigation state found by full-application sanitizers", ("subject_followup_review",)),
    ("repair_validation_fixtures", "Update moved specification path and variable real-packet message count", ("subject_followup_review",)),
    ("tearline_identity", "Identify UTF-8 build in generated message tearlines", ("identity", "repair_validation_fixtures")),
    ("infoline_inventory", "Inventory real INFOLINE QWK/REP records, indexes and encoding evidence", ("tearline_identity",)),
    ("infoline_linux", "Full real-packet Linux display, switching and endurance campaign", ("infoline_inventory",)),
    ("infoline_windows", "Full real-packet native Windows console campaign", ("infoline_inventory",)),
    ("infoline_roundtrip", "Validate actual REP editing and new UTF-8/legacy reply round trips", ("infoline_inventory",)),
    ("infoline_sanitizers", "Run real-packet cases with address and undefined-behavior sanitizers", ("infoline_inventory",)),
    ("infoline_report", "Publish campaign coverage, evidence and queued repair steps", ("infoline_linux", "infoline_windows", "infoline_roundtrip", "infoline_sanitizers")),
    ("repair_windows_unicode_tail", "Repair native reader clearing the final coffee glyph after variation selectors", ("infoline_windows",)),
    ("repair_narrow_reader_header", "Prevent Date field from overwriting message counters at 60 columns", ("infoline_linux", "infoline_windows")),
    ("review_sanitized_bw_filename", "Review instrumented O1 Blue Wave filename range warning", ("infoline_sanitizers",)),
    ("review_sanitized_command_buffer", "Review instrumented O1 external-command allocation warning", ("infoline_sanitizers",)),
    ("metadata_reproducer", "Reproduce hidden metadata gaps and verify terminal scroll interpretation", ("infoline_report",)),
    ("metadata_readers", "Shared metadata classification and X toggle in text/ANSI readers", ("metadata_reproducer",)),
    ("metadata_quotes", "Keep inspection metadata out of automatic reply quotes", ("metadata_readers",)),
    ("metadata_validation", "Verify metadata on Linux/Windows and publish docs/index/evidence", ("metadata_quotes",)),
    ("metadata_install", "Replace stale user-installed executable and verify X via the PATH binary", ("metadata_validation",)),
    ("metadata_alt_key", "Add H alias for detailed message display and verify installed Linux/Windows readers", ("metadata_install",)),
    ("metadata_feedback", "Show details toggle state and absent metadata, add F3, verify actual _files executable and packets", ("metadata_alt_key",)),
    ("ansi_samples", "Inventory BBS_ADS and preserve pyans reference/sample baselines", ("metadata_feedback",)),
    ("ansi_module", "Implement bounded, portable ANSI canvas based on pyans", ("ansi_samples",)),
    ("ansi_reader", "Automatic conference graphics, F4/plain view and shared ANSI viewer", ("ansi_module",)),
    ("ansi_linux", "BBS_ADS cell/color, switching and sanitizer acceptance on Linux", ("ansi_reader",)),
    ("ansi_windows", "Native Windows BBS_ADS graphics and terminal-state acceptance", ("ansi_reader",)),
    ("ansi_release", "Version 0.51.1-utf8, documentation, indexes, artifacts and installed launchers", ("ansi_linux", "ansi_windows")),
    ("navigation_dates", "Portable cached header date/time ordering", ("ansi_release",)),
    ("navigation_sorting", "Newest-first conference/message views and All defaults", ("navigation_dates",)),
    ("navigation_keys", "Recognize common Home/End terminal sequences", ("ansi_release",)),
    ("navigation_empty_replies", "Repair empty All-mode reply deletion and derived record cleanup", ("navigation_sorting",)),
    ("navigation_validation", "Linux/Windows navigation, ordering and identity regressions", ("navigation_sorting", "navigation_keys", "navigation_empty_replies")),
    ("navigation_delivery", "Documentation, source index, config and installed executables", ("navigation_validation",)),
    ("reader_keys", "Bounded previous/next arrows and Esc back in normal message reader", ("navigation_delivery",)),
    ("reader_keys_validation", "Linux/Windows UTF-8 and automatic ANSI reader key regressions", ("reader_keys",)),
    ("reader_keys_delivery", "Reader help, source index, verified builds and installed copies", ("reader_keys_validation",)),
    ("reader_boundary", "Return to the message list at either reader boundary", ("reader_keys_delivery",)),
    ("reader_boundary_validation", "Verify boundary returns, selection and filters on Linux/Windows", ("reader_boundary",)),
    ("reader_boundary_delivery", "Install verified boundary change and sync GitHub checkout", ("reader_boundary_validation",)),
)
STATUSES = ("pending", "in_progress", "blocked", "completed")


def connect(path: Path) -> sqlite3.Connection:
    connection = sqlite3.connect(path)
    connection.execute("pragma foreign_keys=on")
    return connection


def initialize(path: Path) -> None:
    with closing(connect(path)) as connection, connection:
        connection.executescript("""
            create table if not exists metadata(key text primary key, value text not null);
            create table if not exists steps(
                id text primary key, position integer not null, title text not null,
                status text not null check(status in ('pending','in_progress','blocked','completed')),
                updated_at text not null);
            create table if not exists dependencies(
                step_id text references steps(id), depends_on text references steps(id),
                primary key(step_id, depends_on), check(step_id != depends_on));
            create table if not exists events(
                id integer primary key, step_id text not null references steps(id),
                previous_status text, status text not null, recorded_at text not null,
                evidence text not null);
            create trigger if not exists immutable_events_update before update on events
                begin select raise(abort,'Events are append-only'); end;
            create trigger if not exists immutable_events_delete before delete on events
                begin select raise(abort,'Events are append-only'); end;
            create view if not exists unfinished_steps as select * from steps where status != 'completed';
            create view if not exists completed_steps as select * from steps where status = 'completed';
        """)
        existing = dict(connection.execute("select key,value from metadata"))
        if existing and existing.get("format") != "multimail-worklist-v1":
            raise ValueError("Unrecognized worklist format")
        connection.execute("insert or ignore into metadata values('format','multimail-worklist-v1')")
        connection.execute("insert or ignore into metadata values('change','Optional UTF-8 QWKE conferences')")
        now = datetime.now(timezone.utc).isoformat()
        for position, (step, title, _) in enumerate(STEPS, 1):
            cursor = connection.execute("insert or ignore into steps values(?,?,?,'pending',?)", (step, position, title, now))
            if cursor.rowcount:
                connection.execute("insert into events(step_id,previous_status,status,recorded_at,evidence) values(?,null,'pending',?,?)",
                                   (step, now, "Seeded from the accepted implementation plan"))
        for step, _, dependencies in STEPS:
            connection.executemany("insert or ignore into dependencies values(?,?)", ((step, dep) for dep in dependencies))


def update(path: Path, step: str, status: str, evidence: str) -> None:
    if status not in STATUSES or not evidence.strip():
        raise ValueError("A valid status and nonempty evidence are required")
    if not path.is_file():
        raise ValueError("Worklist does not exist; run init first")
    with closing(connect(path)) as connection, connection:
        connection.execute("begin immediate")
        row = connection.execute("select status from steps where id=?", (step,)).fetchone()
        if row is None:
            raise ValueError(f"Unknown step: {step}")
        previous = row[0]
        if status in ("in_progress", "completed"):
            unfinished = connection.execute(
                "select s.id from dependencies d join steps s on s.id=d.depends_on "
                "where d.step_id=? and s.status!='completed'", (step,)).fetchall()
            if unfinished:
                raise ValueError("Unfinished dependencies: " + ", ".join(r[0] for r in unfinished))
        if status == "completed" and previous not in ("in_progress", "completed"):
            raise ValueError("Start a step before completing it")
        if previous == "completed" and status != "completed":
            raise ValueError("Completed steps cannot be reopened; add corrective evidence instead")
        now = datetime.now(timezone.utc).isoformat()
        connection.execute("update steps set status=?,updated_at=? where id=?", (status, now, step))
        connection.execute("insert into events(step_id,previous_status,status,recorded_at,evidence) values(?,?,?,?,?)",
                           (step, previous, status, now, evidence.strip()))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=Path("worklist.sqlite"))
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("init")
    listing = commands.add_parser("list")
    listing.add_argument("--status", choices=STATUSES)
    listing.add_argument("--unfinished", action="store_true")
    change = commands.add_parser("set")
    change.add_argument("step")
    change.add_argument("status", choices=STATUSES)
    change.add_argument("--evidence", required=True)
    history = commands.add_parser("history")
    history.add_argument("step", nargs="?")
    args = parser.parse_args()
    try:
        if args.command == "init":
            initialize(args.db)
        elif args.command == "set":
            update(args.db, args.step, args.status, args.evidence)
        else:
            if not args.db.is_file():
                raise ValueError("Worklist does not exist; run init first")
            with closing(sqlite3.connect(f"{args.db.resolve().as_uri()}?mode=ro", uri=True)) as connection:
                if args.command == "history":
                    sql = "select step_id,status,recorded_at,evidence from events"
                    parameters = (args.step,) if args.step else ()
                    if args.step:
                        sql += " where step_id=?"
                    rows = connection.execute(sql + " order by id", parameters)
                else:
                    sql = "select id,status,title from steps"
                    parameters = ()
                    if args.status:
                        sql += " where status=?"
                        parameters = (args.status,)
                    elif args.unfinished:
                        sql += " where status!='completed'"
                    rows = connection.execute(sql + " order by position", parameters)
                for row in rows:
                    print("\t".join(str(item) for item in row))
    except (OSError, ValueError, sqlite3.Error) as exc:
        parser.exit(1, f"Worklist error: {exc}\n")


if __name__ == "__main__":
    main()
