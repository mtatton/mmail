"""Diagnostic provenance, recurrence, imports and worklist integration."""
from contextlib import closing
from pathlib import Path
import hashlib
import sqlite3
import tempfile
import unittest

from tools.diagnostics import initialize, ingest, parse_log, set_status, link_step
from tools.worklist import initialize as initialize_worklist


class DiagnosticsTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.db = self.root / "warnings_errors.sqlite"
        self.worklist = self.root / "worklist.sqlite"
        initialize_worklist(self.worklist)
        self.log = self.root / "build.log"
        self.log.write_text("interfac/basic.cc:441:20: warning: overlapping copies [-Wrestrict]\n"
                            "interfac/basic.cc:446:24: warning: overlapping copies [-Wrestrict]\n")

    def ingest(self, **kwargs):
        return ingest(self.db,self.log,category="build",platform="linux",command="g++ baseline",
                      exit_code=kwargs.pop("exit_code",0),source_id=kwargs.pop("source_id","source-a"),
                      worklist=self.worklist,**kwargs)

    def rows(self, table):
        with closing(sqlite3.connect(self.db)) as c:
            c.row_factory = sqlite3.Row
            return [dict(r) for r in c.execute("select * from " + table + " order by id")]

    def test_repeated_import_is_idempotent_and_keeps_each_occurrence(self):
        self.assertEqual(self.ingest(),(1,2))
        self.assertEqual(self.ingest(),(1,0))
        self.assertEqual(len(self.rows("runs")),1)
        self.assertEqual(len(self.rows("issues")),1)
        self.assertEqual(len(self.rows("occurrences")),2)
        self.assertEqual([r["line"] for r in self.rows("occurrences")],[441,446])
        self.assertEqual(self.rows("issues")[0]["work_step_id"],"repair_overlapping_copies")
        self.assertEqual(self.rows("runs")[0]["log_sha256"],hashlib.sha256(self.log.read_bytes()).hexdigest())

    def test_resolution_needs_evidence_and_recurrence_reopens(self):
        self.ingest()
        with self.assertRaises(ValueError): set_status(self.db,1,"resolved"," ")
        set_status(self.db,1,"resolved","Regression and full build passed")
        self.ingest()  # Importing the historical run again is not a recurrence.
        self.assertEqual(self.rows("issues")[0]["status"],"resolved")
        self.ingest(source_id="source-b")
        self.assertEqual(self.rows("issues")[0]["status"],"open")
        self.assertEqual([r["status"] for r in self.rows("issue_events")],["open","resolved","open"])
        self.assertEqual(len(self.rows("occurrences")),4)

    def test_incremental_log_absence_does_not_resolve(self):
        self.ingest()
        self.log.write_text("make: Nothing to be done\n")
        self.ingest(source_id="source-b")
        self.assertEqual(self.rows("issues")[0]["status"],"open")

    def test_events_are_append_only_and_database_is_integral(self):
        self.ingest()
        initialize(self.db)
        with closing(sqlite3.connect(self.db)) as c:
            for sql in ("delete from issue_events", "update issue_events set evidence='changed'"):
                with self.assertRaises(sqlite3.IntegrityError): c.execute(sql)
            self.assertEqual(c.execute("pragma integrity_check").fetchone(),("ok",))
            self.assertEqual(c.execute("pragma foreign_key_check").fetchall(),[])

    def test_gcc_msvc_and_unittest_diagnostics(self):
        text = ("mmail/qwk.cc:285:20: warning: field copied [-Wstringop-truncation]\n"
                "D:\\dev\\source.cc(42,7): error C1234: invalid declaration\n"
                "FAIL: test_subject (tests.DisplayTests.test_subject)\n"
                "Traceback: expected final ý, got �\n")
        rows = parse_log(text,"test")
        self.assertEqual(len(rows),3)
        self.assertEqual((rows[0]["line"],rows[0]["column_no"],rows[0]["rule"]),(285,20,"-Wstringop-truncation"))
        self.assertEqual(rows[1]["source_path"],"D:/dev/source.cc")
        self.assertEqual((rows[1]["severity"],rows[1]["rule"]),("error","C1234"))
        self.assertIn("expected final ý",rows[2]["evidence"])

    def test_msvc_linker_error_without_source_line(self):
        rows = parse_log("LINK : fatal error LNK1104: cannot open file 'mm.exe'\n","build")
        self.assertEqual((rows[0]["severity"],rows[0]["rule"],rows[0]["line"]),("error","LNK1104",None))

    def test_localized_msvc_log_preserves_czech_diagnostic(self):
        self.log.write_bytes("sdk.h(103): warning C4005: MOUSE_MOVED: předefinování makra\n".encode("cp1250"))
        with self.assertRaises(UnicodeDecodeError): self.ingest()
        self.ingest(log_encoding="cp1250")
        self.assertIn("předefinování makra",self.rows("issues")[0]["summary"])

    def test_native_cp852_msvc_log_preserves_czech_diagnostic_and_raw_checksum(self):
        original = "sdk.h(103): warning C4005: MOUSE_MOVED: předefinování makra\n".encode("cp852")
        self.log.write_bytes(original)
        self.ingest(log_encoding="cp852")
        self.assertIn("předefinování makra",self.rows("issues")[0]["summary"])
        self.assertEqual(self.rows("runs")[0]["log_sha256"],hashlib.sha256(original).hexdigest())

    def test_explicit_run_key_retains_identical_output_from_different_runs(self):
        self.ingest(run_key="attempt-1")
        self.assertEqual(self.ingest(run_key="attempt-1"),(1,0))
        self.assertEqual(self.ingest(run_key="attempt-2"),(2,2))
        self.assertEqual(len(self.rows("runs")),2)

    def test_unparsed_failed_command_is_recorded_with_log_evidence(self):
        self.log.write_text("Unexpected compiler process failure\n")
        self.ingest(exit_code=2)
        self.assertEqual(self.rows("issues")[0]["rule"],"command-failed")
        self.assertIn("Unexpected compiler",self.rows("occurrences")[0]["evidence"])

    def test_invalid_worklist_link_prevents_import(self):
        with self.assertRaisesRegex(ValueError,"Unknown worklist"):
            self.ingest(work_step="missing-step")
        self.assertFalse(self.db.exists())

    def test_relink_validates_worklist_and_preserves_status_history(self):
        self.ingest()
        with self.assertRaises(ValueError): link_step(self.db,1,"missing-step","reason",self.worklist)
        link_step(self.db,1,"subject_cell_clipping","Reviewed source ownership",self.worklist)
        self.assertEqual(self.rows("issues")[0]["work_step_id"],"subject_cell_clipping")
        self.assertEqual(self.rows("issues")[0]["status"],"open")
        self.assertIn("Reviewed source ownership",self.rows("issue_events")[-1]["evidence"])

    def test_unrelated_sqlite_database_is_untouched(self):
        with closing(sqlite3.connect(self.db)) as c:
            c.execute("create table unrelated(value text)"); c.commit()
        before = self.db.read_bytes()
        with self.assertRaisesRegex(ValueError,"Unrecognized"):
            initialize(self.db)
        self.assertEqual(self.db.read_bytes(),before)

    def test_manual_display_issue_preserves_exact_utf8_evidence(self):
        self.log.write_text("Expected: Příliš žluťoulinkatý\nObserved: Příliš žluťoulinkat�\n")
        finding = dict(category="display",severity="error",rule="qwke-first-overview",summary="Full subject missing before reader visit",
                       source_path="INFOLINE.010.qwk",line=None,column_no=None,evidence=self.log.read_text())
        self.ingest(findings=[finding],work_step="qwk_header_refresh")
        self.assertIn("Příliš žluťoulinkatý",self.rows("occurrences")[0]["evidence"])
        self.assertEqual(self.rows("issues")[0]["work_step_id"],"qwk_header_refresh")
