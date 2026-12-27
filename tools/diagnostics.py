#!/usr/bin/env python3
"""Track compiler, test and display findings with SQLite evidence and repair links."""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FORMAT = "multimail-diagnostics-v1"
STATUSES = ("open", "in_progress", "resolved", "deferred")
GCC = re.compile(r"^(.*?):(\d+)(?::(\d+))?:\s*(warning|error|fatal error):\s*(.*)$")
MSVC = re.compile(r"^(.*?)\((\d+)(?:,(\d+))?\)\s*:\s*(warning|error|fatal error)\s+([A-Z]+\d+):\s*(.*)$")
MSVC_TOOL = re.compile(r"^(.*?)\s*:\s*(warning|error|fatal error)\s+([A-Z]+\d+):\s*(.*)$")
TEST = re.compile(r"^(FAIL|ERROR):\s+(.+)$")


def now():
    return datetime.now(timezone.utc).isoformat()


def source_identity(root=ROOT):
    digest = hashlib.sha256()
    paths = [root / "config.h"]
    for directory in ("mmail", "interfac"):
        paths.extend(p for p in (root / directory).rglob("*") if p.suffix in (".cc", ".h"))
    for path in sorted(paths):
        digest.update(path.relative_to(root).as_posix().encode() + b"\0" + path.read_bytes())
    return digest.hexdigest()


def connect(path):
    connection = sqlite3.connect(path)
    connection.row_factory = sqlite3.Row
    connection.execute("pragma foreign_keys=on")
    return connection


def initialize(path):
    with closing(connect(path)) as c, c:
        tables = {r[0] for r in c.execute("select name from sqlite_master where type='table'")}
        if tables:
            if "metadata" not in tables or dict(c.execute("select key,value from metadata")).get("format") != FORMAT:
                raise ValueError("Unrecognized diagnostics database; refusing to modify it")
        c.executescript("""
            create table if not exists metadata(key text primary key, value text not null);
            create table if not exists runs(
                id integer primary key, fingerprint text not null unique,
                category text not null, platform text not null, command text not null,
                source_id text not null, recorded_at text not null, exit_code integer not null,
                log_path text not null, log_sha256 text not null);
            create table if not exists issues(
                id integer primary key, fingerprint text not null unique,
                severity text not null check(severity in ('warning','error')),
                category text not null, rule text not null, summary text not null,
                source_path text not null, line integer, column_no integer,
                priority integer not null check(priority between 0 and 3),
                status text not null check(status in ('open','in_progress','resolved','deferred')),
                first_seen text not null, last_seen text not null, work_step_id text);
            create table if not exists occurrences(
                id integer primary key, issue_id integer not null references issues(id),
                run_id integer not null references runs(id), ordinal integer not null,
                message text not null, source_path text not null, line integer, column_no integer,
                evidence text not null, unique(run_id,ordinal));
            create table if not exists issue_events(
                id integer primary key, issue_id integer not null references issues(id),
                previous_status text, status text not null, recorded_at text not null,
                evidence text not null check(length(trim(evidence))>0));
            create trigger if not exists immutable_issue_events_update before update on issue_events
                begin select raise(abort,'Events are append-only'); end;
            create trigger if not exists immutable_issue_events_delete before delete on issue_events
                begin select raise(abort,'Events are append-only'); end;
            create view if not exists open_issues as select * from issues where status!='resolved';
        """)
        c.execute("insert or ignore into metadata values('format',?)", (FORMAT,))


def normalize(message):
    # Numeric bounds and inlining contexts vary between compilers/builds.
    text = message.replace("‘", "'").replace("’", "'").replace("`", "'")
    return re.sub(r"\s+", " ", re.sub(r"\b\d+\b", "#", text)).strip()


def parse_log(text, kind):
    findings = []
    lines = text.splitlines()
    for index, line in enumerate(lines):
        gcc, msvc, tool, test = GCC.match(line), MSVC.match(line), MSVC_TOOL.match(line), TEST.match(line)
        if gcc or msvc or tool:
            if gcc:
                path, row, column, severity, message = gcc.groups()
                flag = re.search(r"\[(-W[^\]]+)\]$", message)
                rule = flag[1] if flag else severity
            elif msvc:
                path, row, column, severity, rule, message = msvc.groups()
            else:
                path, severity, rule, message = tool.groups()
                row = column = None
            findings.append(dict(category="compiler", severity="warning" if severity == "warning" else "error",
                                 rule=rule, summary=message, source_path=path.replace("\\", "/"),
                                 line=int(row) if row else None, column_no=int(column) if column else None,
                                 evidence="\n".join(lines[max(0,index-1):index+4])))
        elif kind == "test" and test:
            end = next((n for n in range(index+1,len(lines)) if lines[n].startswith("======")), len(lines))
            findings.append(dict(category="test", severity="error", rule=test[2], summary=line,
                                 source_path="", line=None, column_no=None,
                                 evidence="\n".join(lines[index:end])))
    return findings


def repair_step(finding):
    path = finding["source_path"].replace("\\", "/")
    if path.endswith("ansiview.cc"): return "repair_allocation_bounds"
    if path.endswith("basic.cc"): return "repair_overlapping_copies"
    if path.endswith("lettpost.cc"): return "repair_split_subject_bounds"
    if path.endswith("letterl.cc"): return "subject_cell_clipping"
    if path.endswith(("letterw.cc", "tagline.cc")): return "repair_text_termination"
    if path.endswith(("bw.cc", "omen.cc", "opx.cc", "qwk.cc")): return "audit_packet_field_bounds"
    return None


def check_steps(worklist, steps):
    steps = {s for s in steps if s}
    if not steps: return
    with closing(sqlite3.connect(f"{worklist.resolve().as_uri()}?mode=ro", uri=True)) as c:
        existing = {r[0] for r in c.execute("select id from steps")}
    if steps - existing:
        raise ValueError("Unknown worklist steps: " + ", ".join(sorted(steps-existing)))


def ingest(path, log, *, category, platform, command, exit_code, source_id,
           findings=None, worklist=ROOT / "worklist.sqlite", work_step=None, run_key="", log_encoding="utf-8"):
    if not command.strip() or not source_id.strip():
        raise ValueError("Command and source identity are required")
    data = log.read_bytes()
    text = data.decode(log_encoding)
    findings = parse_log(text, category) if findings is None else findings
    if exit_code and not any(f["severity"] == "error" for f in findings):
        findings.append(dict(category=category, severity="error", rule="command-failed", summary="Command exited unsuccessfully: " + command,
                             source_path="", line=None, column_no=None, evidence=text[-6000:]))
    for finding in findings:
        finding["step"] = work_step or finding.get("work_step") or (repair_step(finding) if finding["category"] == "compiler" else None)
        if finding["severity"] not in ("warning", "error") or not finding["summary"].strip() or not finding["evidence"].strip():
            raise ValueError("Findings require severity, summary and evidence")
    check_steps(worklist, [work_step, *[f["step"] for f in findings]])
    checksum = hashlib.sha256(data).hexdigest()
    identity = [category,platform,command,source_id,exit_code,checksum,findings]
    if run_key: identity.insert(0,run_key)
    key = hashlib.sha256(json.dumps(identity,sort_keys=True).encode()).hexdigest()
    initialize(path)
    with closing(connect(path)) as c, c:
        c.execute("begin immediate")
        old = c.execute("select id from runs where fingerprint=?", (key,)).fetchone()
        if old: return old[0], 0
        timestamp = now()
        run = c.execute("insert into runs(fingerprint,category,platform,command,source_id,recorded_at,exit_code,log_path,log_sha256) values(?,?,?,?,?,?,?,?,?)",
                        (key,category,platform,command,source_id,timestamp,exit_code,str(log),checksum)).lastrowid
        for ordinal, f in enumerate(findings, 1):
            fingerprint = hashlib.sha256(json.dumps([f["category"],f["severity"],f["rule"],f["source_path"],normalize(f["summary"])],ensure_ascii=False).encode()).hexdigest()
            old = c.execute("select id,status,work_step_id from issues where fingerprint=?", (fingerprint,)).fetchone()
            if old:
                issue = old["id"]
                c.execute("update issues set last_seen=?,source_path=?,line=?,column_no=?,work_step_id=coalesce(?,work_step_id) where id=?",
                          (timestamp,f["source_path"],f.get("line"),f.get("column_no"),f["step"],issue))
                if old["status"] == "resolved":
                    c.execute("update issues set status='open' where id=?", (issue,))
                    c.execute("insert into issue_events(issue_id,previous_status,status,recorded_at,evidence) values(?,'resolved','open',?,?)",
                              (issue,timestamp,f"Observed again in run {run}; completed worklist steps remain historical."))
            else:
                issue = c.execute("insert into issues(fingerprint,severity,category,rule,summary,source_path,line,column_no,priority,status,first_seen,last_seen,work_step_id) values(?,?,?,?,?,?,?,?,?,'open',?,?,?)",
                                  (fingerprint,f["severity"],f["category"],f["rule"],f["summary"],f["source_path"],f.get("line"),f.get("column_no"),
                                   f.get("priority", 1 if f["severity"] == "error" else 2),timestamp,timestamp,f["step"])).lastrowid
                c.execute("insert into issue_events(issue_id,status,recorded_at,evidence) values(?,'open',?,?)", (issue,timestamp,f"First observed in run {run}"))
            c.execute("insert into occurrences(issue_id,run_id,ordinal,message,source_path,line,column_no,evidence) values(?,?,?,?,?,?,?,?)",
                      (issue,run,ordinal,f["summary"],f["source_path"],f.get("line"),f.get("column_no"),f["evidence"]))
    return run, len(findings)


def set_status(path, issue, status, evidence):
    if status not in STATUSES or not evidence.strip(): raise ValueError("Status and nonempty evidence are required")
    if not path.is_file(): raise ValueError("Diagnostics database does not exist; run init first")
    with closing(connect(path)) as c, c:
        c.execute("begin immediate")
        previous = c.execute("select status from issues where id=?", (issue,)).fetchone()
        if previous is None: raise ValueError(f"Unknown issue: {issue}")
        c.execute("update issues set status=? where id=?", (status,issue))
        c.execute("insert into issue_events(issue_id,previous_status,status,recorded_at,evidence) values(?,?,?,?,?)",
                  (issue,previous[0],status,now(),evidence.strip()))


def link_step(path, issue, step, evidence, worklist=ROOT / "worklist.sqlite"):
    if not evidence.strip(): raise ValueError("Link changes require evidence")
    check_steps(worklist,[step])
    if not path.is_file(): raise ValueError("Diagnostics database does not exist; run init first")
    with closing(connect(path)) as c, c:
        c.execute("begin immediate")
        previous = c.execute("select status,work_step_id from issues where id=?",(issue,)).fetchone()
        if previous is None: raise ValueError(f"Unknown issue: {issue}")
        c.execute("update issues set work_step_id=? where id=?",(step,issue))
        c.execute("insert into issue_events(issue_id,previous_status,status,recorded_at,evidence) values(?,?,?,?,?)",
                  (issue,previous[0],previous[0],now(),f"Worklist link {previous[1]} -> {step}: {evidence.strip()}"))


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--db", type=Path, default=ROOT / "warnings_errors.sqlite")
    p.add_argument("--worklist", type=Path, default=ROOT / "worklist.sqlite")
    commands = p.add_subparsers(dest="command", required=True)
    commands.add_parser("init")
    listing = commands.add_parser("list")
    listing.add_argument("--open", action="store_true")
    listing.add_argument("--status", choices=STATUSES)
    show = commands.add_parser("show"); show.add_argument("issue", type=int)
    status = commands.add_parser("set"); status.add_argument("issue", type=int); status.add_argument("status", choices=STATUSES); status.add_argument("--evidence", required=True)
    resolve = commands.add_parser("resolve"); resolve.add_argument("issue", type=int); resolve.add_argument("--evidence", required=True)
    link = commands.add_parser("link"); link.add_argument("issue",type=int); link.add_argument("step"); link.add_argument("--evidence",required=True)
    imported = commands.add_parser("import-log")
    imported.add_argument("log", type=Path); imported.add_argument("--kind", choices=("build","test"), required=True)
    record = commands.add_parser("record")
    record.add_argument("log", type=Path); record.add_argument("--category", choices=("display","input"), required=True)
    record.add_argument("--severity", choices=("warning","error"), required=True); record.add_argument("--rule", required=True)
    record.add_argument("--message", required=True); record.add_argument("--source", default=""); record.add_argument("--priority", type=int, choices=range(4), default=1)
    for parser in (imported, record):
        parser.add_argument("--platform", required=True); parser.add_argument("--command", dest="run_command", required=True)
        parser.add_argument("--source-id"); parser.add_argument("--exit-code", type=int, default=0); parser.add_argument("--work-step")
        parser.add_argument("--run-key", default="", help="Optional label distinguishing actual runs with identical output")
        parser.add_argument("--log-encoding", default="utf-8", help="Encoding of the original log, e.g. cp1250 for Czech MSVC output")
    args = p.parse_args()
    try:
        if args.command == "init": initialize(args.db)
        elif args.command in ("set", "resolve"):
            set_status(args.db,args.issue,"resolved" if args.command == "resolve" else args.status,args.evidence)
        elif args.command == "link":
            link_step(args.db,args.issue,args.step,args.evidence,args.worklist)
        elif args.command in ("import-log", "record"):
            findings = None
            if args.command == "record":
                findings = [dict(category=args.category,severity=args.severity,rule=args.rule,summary=args.message,
                                 source_path=args.source,line=None,column_no=None,priority=args.priority,evidence=args.log.read_text(encoding=args.log_encoding))]
            run, count = ingest(args.db,args.log,category=args.category if findings is not None else args.kind,
                                platform=args.platform,command=args.run_command,exit_code=args.exit_code,
                                source_id=args.source_id or source_identity(),findings=findings,worklist=args.worklist,work_step=args.work_step,run_key=args.run_key,log_encoding=args.log_encoding)
            print(f"Run {run}: imported {count} occurrences")
        else:
            with closing(sqlite3.connect(f"{args.db.resolve().as_uri()}?mode=ro",uri=True)) as c:
                c.row_factory = sqlite3.Row
                if args.command == "list":
                    where, params = (" where status=?", (args.status,)) if args.status else (" where status!='resolved'", ()) if args.open else ("", ())
                    for row in c.execute("select id,severity,status,category,summary,work_step_id from issues"+where+" order by priority,id",params):
                        print("\t".join(str(v) if v is not None else "" for v in row))
                else:
                    row = c.execute("select * from issues where id=?",(args.issue,)).fetchone()
                    if row is None: raise ValueError(f"Unknown issue: {args.issue}")
                    result = dict(row)
                    for table in ("occurrences", "issue_events"):
                        result[table] = [dict(r) for r in c.execute(f"select * from {table} where issue_id=? order by id",(args.issue,))]
                    print(json.dumps(result,ensure_ascii=False,indent=2))
    except (OSError, ValueError, LookupError, sqlite3.Error) as exc:
        p.exit(1,f"Diagnostics error: {exc}\n")


if __name__ == "__main__": main()
