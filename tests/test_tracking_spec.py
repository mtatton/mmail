from __future__ import annotations
import hashlib
import sqlite3
import tempfile
import unittest
from pathlib import Path
from contextlib import closing
from tools.worklist import initialize, update
from tools.spec_vdb import build_spec, SPEC_DATABASE, FTSC_DATABASE
from tools.search_vdb import search

ROOT = Path(__file__).resolve().parents[1]


class TrackingTests(unittest.TestCase):
    def test_transitions_dependencies_evidence_history_and_restart(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "worklist.sqlite"
            initialize(path)
            with self.assertRaises(ValueError):
                update(path, "specification", "in_progress", "start")
            with self.assertRaises(ValueError):
                update(path, "tracking", "completed", "test")
            with self.assertRaises(ValueError):
                update(path, "tracking", "in_progress", " ")
            update(path, "tracking", "in_progress", "Tests started")
            update(path, "tracking", "blocked", "Example blocker")
            update(path, "tracking", "in_progress", "Blocker resolved")
            update(path, "tracking", "completed", "Transition and evidence checks passed")
            initialize(path)
            update(path, "specification", "in_progress", "Dependencies complete")
            with closing(sqlite3.connect(path)) as conn:
                self.assertEqual(conn.execute("select status from steps where id='tracking'").fetchone()[0], "completed")
                self.assertEqual(conn.execute("select count(*) from events where step_id='tracking'").fetchone()[0], 5)
                with self.assertRaises(sqlite3.IntegrityError):
                    conn.execute("delete from events")


class SpecificationTests(unittest.TestCase):
    def test_ftsc_charset_specification(self):
        source = ROOT / "doc/fts-5003.001.txt"
        with tempfile.TemporaryDirectory() as folder:
            out = Path(folder) / "ftsc"
            manifest = build_spec(source, out)
            self.assertEqual(manifest["version"], "FTS-5003.001")
            self.assertEqual(manifest["inputs"][0]["sha256"], hashlib.sha256(source.read_bytes()).hexdigest())
            with closing(sqlite3.connect(out / FTSC_DATABASE)) as conn:
                self.assertEqual(conn.execute("pragma integrity_check").fetchone(), ("ok",))
                covered = set()
                for start, end in conn.execute("select start_line,end_line from chunks"):
                    covered.update(range(start, end+1))
                self.assertEqual(len(covered), len(source.read_text().splitlines()))
            for query, text in (("CHRS UTF-8 level", "UTF-8 4"), ("header tear line", "header information"),
                                ("manually selecting per-area", "per-area")):
                self.assertTrue(any(text in row["text"] for row in search(out / FTSC_DATABASE, query)), query)
            with self.assertRaisesRegex(ValueError, "separate"):
                build_spec(ROOT / "doc/qwke.txt", out)

    def test_actual_specification_coverage_queries_and_rebuild(self):
        source = ROOT / "doc/qwke.txt"
        original = source.read_bytes()
        lines = original.decode("cp437").splitlines()
        self.assertEqual(len(lines), 460)
        with tempfile.TemporaryDirectory() as folder:
            out = Path(folder) / "specs"
            manifest = build_spec(source, out)
            db = out / SPEC_DATABASE
            with closing(sqlite3.connect(db)) as conn:
                self.assertEqual(conn.execute("pragma integrity_check").fetchone(), ("ok",))
                covered = set()
                for start, end, text in conn.execute("select start_line,end_line,text from chunks"):
                    self.assertEqual(text, "\n".join(lines[start - 1:end]))
                    covered.update(range(start, end + 1))
                self.assertEqual(covered, set(range(1, 461)))
                before = conn.execute("select * from vectors order by chunk_id").fetchall()
            self.assertEqual(manifest["inputs"][0]["sha256"], hashlib.sha256(original).hexdigest())
            for query, evidence in (("TODOOR.EXT RESET", "RESET"), ("TOREADER.EXT AREA", "AREA"),
                                    ("message header kludge Subject", "Subject:")):
                rows = search(db, query)
                self.assertTrue(any(evidence in row["text"] for row in rows), query)
            build_spec(source, out)
            with closing(sqlite3.connect(db)) as conn:
                self.assertEqual(before, conn.execute("select * from vectors order by chunk_id").fetchall())
            self.assertEqual(source.read_bytes(), original)

    def test_html_is_rejected(self):
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / "qwke.txt"
            source.write_text("<!DOCTYPE html>QWKE Specifications 1.02")
            with self.assertRaisesRegex(ValueError, "HTML"):
                build_spec(source, Path(folder) / "out")
