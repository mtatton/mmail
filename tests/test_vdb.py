"""Behavioral checks for MultiMail source indexing and retrieval (stdlib only)."""

from __future__ import annotations

import hashlib
import json
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from tools import build_vdb
from tools.cpp_source import chunk_source, definition_spans, mask_code
from tools.search_vdb import search
from tools.vdb_common import DATABASE_NAME, embed_text, pack_vector, split_identifier, tokenize, unpack_vector

PROJECT = Path(__file__).resolve().parents[1]


class TokenTests(unittest.TestCase):
    def test_identifier_parts_and_acronyms(self):
        self.assertEqual(split_identifier("readQWKHeader"), ["readqwkheader", "read", "qwk", "header"])
        self.assertEqual(split_identifier("charconv_in"), ["charconv_in", "charconv", "in"])
        self.assertIn("ansiwindow::search", tokenize("AnsiWindow :: search"))

    def test_vectors_are_normalized_and_round_trip(self):
        vector = embed_text("QWKHeader packet reader")
        self.assertAlmostEqual(sum(v * v for v in vector), 1)
        decoded = unpack_vector(pack_vector(vector), 384)
        for actual, expected in zip(decoded, vector):
            self.assertAlmostEqual(actual, expected, places=7)
        with self.assertRaises(ValueError):
            unpack_vector(pack_vector(vector), 10)
        with self.assertRaises(ValueError):
            embed_text("QWK", 0)


class CppChunkTests(unittest.TestCase):
    def test_literals_comments_and_directives_preserve_positions(self):
        source = r'''#define MISLEADING { \
    }
// void fake() { } \
still a comment {
/* void also_fake() { } */
int real() {
    const char *s = "escaped \" } {";
    const char *raw = R"tag(unbalanced { and " quote)tag";
    char c = '}';
    return 1;
}
'''
        masked = mask_code(source)
        self.assertEqual(len(masked), len(source))
        self.assertEqual([i for i, c in enumerate(masked) if c == "\n"],
                         [i for i, c in enumerate(source) if c == "\n"])
        self.assertEqual(definition_spans(source), [("function", "real", 6, 11)])

    def test_cpp_definitions_and_multiline_signatures(self):
        source = '''namespace N {
class Box {
public:
    struct Child { int value; };
    Box() : value(0) {}
    ~Box() {}
    bool operator==(const Box &x) { return false; }
    Box &operator=(const Box &x) { return *this; }
    int operator()(int x) { return x; }
    int operator[](int x) { return x; }
    operator const char *() { return "}"; }
    int value;
};
Box::Box(int x)
    : value(x)
{
    if (x) { value = 1; }
}
int global(
    const char *name,
    int count)
{
    return count;
}
}
'''
        spans = definition_spans(source)
        names = [span[1] for span in spans]
        for name in ("N::Box", "N::Box::Child", "N::Box::Box", "N::Box::~Box",
                     "N::Box::operator==", "N::Box::operator=", "N::Box::operator()",
                     "N::Box::operator[]", "N::Box::operator const char *", "N::global"):
            self.assertIn(name, names)
        self.assertIn(("function", "N::Box::Box", 14, 18), spans)
        self.assertIn(("function", "N::global", 19, 24), spans)
        self.assertFalse(any("if" == name for name in names))

    def test_both_conditional_branches_and_extern_linkage(self):
        source = '''extern "C" {
#if WINDOWS
int windows() { return 1; }
#else
int unix_version() { return 0; }
#endif
}
int value = compute();
int table[] = { 1, 2, 3 };
'''
        self.assertEqual([span[1] for span in definition_spans(source)], ["windows", "unix_version"])

    def test_source_and_long_symbol_windows_cover_exact_lines(self):
        for length in (0, 1, 80, 81, 140, 141, 300):
            with self.subTest(length=length):
                lines = [f"// line {i}" for i in range(length)]
                chunks = chunk_source("\n".join(lines), "mmail/sample.cc")
                covered = set()
                previous = None
                for chunk in chunks:
                    self.assertLessEqual(chunk.end_line - chunk.start_line + 1, 80)
                    self.assertEqual(chunk.text, "\n".join(lines[chunk.start_line - 1:chunk.end_line]))
                    covered.update(range(chunk.start_line, chunk.end_line + 1))
                    if previous:
                        self.assertEqual(previous.end_line - chunk.start_line + 1, 20)
                    previous = chunk
                self.assertEqual(covered, set(range(1, length + 1)))
        source = "void lengthy() {\n" + "    action();\n" * 200 + "}\n"
        symbols = [c for c in chunk_source(source, "mmail/sample.cc") if c.collection == "symbols"]
        self.assertGreater(len(symbols), 1)
        self.assertTrue(all(c.symbol == "lengthy" and c.end_line - c.start_line < 80 for c in symbols))

    def test_unrecognized_definition_keeps_complete_source(self):
        source = "CUSTOM_SYNTAX unknown {\n    text\n"
        chunks = chunk_source(source, "mmail/unknown.cc")
        self.assertEqual(len(chunks), 1)
        self.assertEqual(chunks[0].text, source.rstrip("\n"))


class DatabaseTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="multimail-vdb-test-")
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name) / "source with spaces"
        (self.root / "mmail").mkdir(parents=True)
        (self.root / "interfac").mkdir()
        (self.root / "config.h").write_text('#define MM_NAME "MultiMail"\n', encoding="utf-8")
        (self.root / "mmail" / "qwk.cc").write_text(
            "class QWKPacket { public: int read(); };\n"
            "int QWKPacket::read() { return 0; }\n", encoding="utf-8")
        (self.root / "interfac" / "isoconv.cc").write_text(
            "// character conversion\nchar *charconv_in(char *value) { return value; }\n", encoding="utf-8")
        self.out = self.root / "vdb"
        self.db = self.out / DATABASE_NAME

    def build(self, dims=64):
        return build_vdb.build(self.root, self.out, dims)

    def snapshot(self):
        with closing(sqlite3.connect(self.db)) as connection:
            return (
                connection.execute("select * from source_files order by file_path").fetchall(),
                connection.execute("select * from chunks order by id").fetchall(),
                connection.execute("select * from vectors order by chunk_id").fetchall(),
            )

    def test_discovery_excludes_unrelated_generated_and_symlink_inputs(self):
        for name in ("tools/extra.cc", "tests/test.cc", "mmail/build/output.cc",
                     "mmail/vdb/output.cc", "interfac/.private/extra.cc",
                     "mmail/custom-output/copied.cc", "mmail/python.py"):
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("unrelated", encoding="utf-8")
        (self.root / "interfac" / "types.HPP").write_text("struct T {};", encoding="utf-8")
        (self.root / "mmail" / "link.cc").symlink_to(self.root / "config.h")
        (self.root / "mmail" / "linked-directory").symlink_to(self.root / "interfac", target_is_directory=True)
        self.assertEqual(
            [p.relative_to(self.root).as_posix() for p in build_vdb.find_source_files(self.root, self.root / "mmail/custom-output")],
            ["config.h", "interfac/isoconv.cc", "interfac/types.HPP", "mmail/qwk.cc"],
        )

    def test_directory_read_errors_fail_instead_of_silently_omitting_sources(self):
        def unreadable(*args, **kwargs):
            kwargs["onerror"](PermissionError("unreadable source directory"))
        with patch.object(build_vdb.os, "walk", side_effect=unreadable):
            with self.assertRaises(PermissionError):
                self.build()
        self.assertFalse(self.db.exists())
        self.assertFalse((self.out / ".build.lock").exists())

    def test_populated_database_manifest_vectors_and_source_ranges(self):
        manifest = self.build()
        self.assertEqual(manifest["files"], 3)
        self.assertEqual(manifest["dimensions"], 64)
        self.assertEqual(manifest, json.loads((self.out / "manifest.json").read_text()))
        self.assertEqual(manifest["database_sha256"], hashlib.sha256(self.db.read_bytes()).hexdigest())
        with closing(sqlite3.connect(self.db)) as connection:
            self.assertEqual(connection.execute("pragma integrity_check").fetchone(), ("ok",))
            self.assertEqual(connection.execute("pragma foreign_key_check").fetchall(), [])
            self.assertEqual(connection.execute("select count(*) from chunks").fetchone(), (manifest["chunks"],))
            self.assertEqual(connection.execute("select count(*) from vectors").fetchone(), (manifest["chunks"],))
            for file, sha, count in connection.execute("select * from source_files"):
                data = (self.root / file).read_bytes()
                self.assertEqual(sha, hashlib.sha256(data).hexdigest())
                self.assertEqual(count, len(data.decode("utf-8").splitlines()))
            for file, kind, symbol, start, end, text, blob in connection.execute(
                "select c.file_path, c.kind, c.symbol, c.start_line, c.end_line, c.text, v.embedding "
                "from chunks c join vectors v on v.chunk_id=c.id"
            ):
                lines = (self.root / file).read_text().splitlines()
                self.assertGreaterEqual(start, 1)
                self.assertLessEqual(end, len(lines))
                self.assertEqual(text, "\n".join(lines[start - 1:end]))
                self.assertEqual(blob, pack_vector(embed_text(f"{file} {kind} {symbol}\n{text}", 64)))
                self.assertAlmostEqual(sum(v * v for v in unpack_vector(blob, 64)), 1, places=6)
            if manifest["fts5"]:
                self.assertGreater(connection.execute(
                    "select count(*) from chunk_fts where chunk_fts match ?", ('"conversion"',)
                ).fetchone()[0], 0)

    def test_rebuild_is_deterministic_and_replaces_removed_sources(self):
        self.build()
        before = self.snapshot()
        self.build()
        self.assertEqual(before, self.snapshot())
        (self.root / "interfac" / "isoconv.cc").unlink()
        (self.root / "mmail" / "qwk.cc").write_text("int replacement() {}\n", encoding="utf-8")
        manifest = self.build()
        self.assertEqual(manifest["files"], 2)
        with closing(sqlite3.connect(self.db)) as connection:
            self.assertEqual(connection.execute("select symbol from chunks where collection='symbols'").fetchall(),
                             [("replacement",)])

    def test_failed_source_read_preserves_previous_build(self):
        self.build()
        previous = {name: (self.out / name).read_bytes() for name in build_vdb.OUTPUT_FILES}
        (self.root / "mmail" / "qwk.cc").write_bytes(b"\xff")
        with self.assertRaises(UnicodeDecodeError):
            self.build()
        for name, data in previous.items():
            self.assertEqual((self.out / name).read_bytes(), data)
        self.assertFalse((self.out / ".build.lock").exists())

    def test_failed_staged_write_preserves_previous_build(self):
        self.build()
        previous = {name: (self.out / name).read_bytes() for name in build_vdb.OUTPUT_FILES}
        def fail_write(path, *args):
            path.write_bytes(b"incomplete staged database")
            raise sqlite3.OperationalError("simulated write failure")
        with patch.object(build_vdb, "write_database", side_effect=fail_write):
            with self.assertRaises(sqlite3.OperationalError):
                self.build()
        for name, data in previous.items():
            self.assertEqual((self.out / name).read_bytes(), data)
        self.assertFalse((self.out / ".build.lock").exists())
        self.assertEqual(list(self.out.glob(".build-*")), [])

    def test_build_lock_does_not_disturb_existing_builder(self):
        self.build()
        lock = self.out / ".build.lock"
        lock.write_text("another builder", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "lock"):
            self.build()
        self.assertEqual(lock.read_text(), "another builder")

    def test_output_protection_and_empty_directory(self):
        with self.assertRaisesRegex(ValueError, "non-VDB"):
            build_vdb.build(self.root, self.root / "mmail")
        self.out.mkdir()
        self.build()
        self.db.unlink()
        self.db.symlink_to(self.root / "config.h")
        original = (self.root / "config.h").read_bytes()
        with self.assertRaisesRegex(ValueError, "symbolic links"):
            self.build()
        self.assertEqual((self.root / "config.h").read_bytes(), original)

    def test_output_directory_symlink_and_legacy_manifest_are_rejected(self):
        linked = self.root / "linked-output"
        linked.symlink_to(self.root / "interfac", target_is_directory=True)
        with self.assertRaisesRegex(ValueError, "symbolic links"):
            build_vdb.build(self.root, linked)
        self.out.mkdir()
        (self.out / "manifest.json").write_text('{"format":"plsqlwks-local-vdb-v1","scope":"source"}')
        with self.assertRaisesRegex(ValueError, "unrecognized"):
            self.build()

    def test_missing_sources_and_invalid_dimensions(self):
        empty = self.root / "empty"
        empty.mkdir()
        with self.assertRaisesRegex(ValueError, "No MultiMail"):
            build_vdb.build(empty, empty / "vdb")
        with self.assertRaisesRegex(ValueError, "positive"):
            self.build(0)

    def test_search_uses_stored_dimensions_and_is_read_only(self):
        self.build(96)
        before = self.db.read_bytes()
        results = search(self.db, "charconv_in", collection="symbols", limit=1)
        self.assertEqual(results[0]["symbol"], "charconv_in")
        self.assertEqual(search(self.db, "QWKPacket::read", collection="symbols")[0]["symbol"], "QWKPacket::read")
        self.assertEqual(search(self.db, "QWKPacket", collection="chunks")[0]["kind"], "source")
        self.assertEqual(self.db.read_bytes(), before)

    def test_search_rejects_empty_query_missing_and_incompatible_database(self):
        with self.assertRaisesRegex(ValueError, "does not exist"):
            search(self.db, "QWK")
        self.build()
        for query in ("", "  ", "::{}", "12345"):
            with self.subTest(query=query), self.assertRaisesRegex(ValueError, "Query"):
                search(self.db, query)
        with self.assertRaisesRegex(ValueError, "positive"):
            search(self.db, "QWK", limit=0)
        with closing(sqlite3.connect(self.db)) as connection:
            connection.execute("update metadata set value='plsqlwks-local-vdb-v1' where key='format'")
            connection.commit()
        with self.assertRaisesRegex(ValueError, "Incompatible"):
            search(self.db, "QWK")

    def test_exact_symbol_lookup_and_no_matches_from_hash_collisions(self):
        (self.root / "interfac" / "isoconv.cc").write_text(
            "int Test::search() {\n" + "    unrelated_function();\n" * 90 + "}\n"
            "int Test::other() { return 1; }\n", encoding="utf-8")
        self.build(1)  # Every token hashes to the same bucket.
        results = search(self.db, "Test :: search", collection="symbols")
        self.assertGreater(len(results), 1)
        self.assertEqual({row["symbol"] for row in results}, {"Test::search"})
        self.assertEqual(search(self.db, "nonexistent_identifier_xzy"), [])

    def test_invalid_database_and_dimension_mismatch(self):
        self.build()
        with closing(sqlite3.connect(self.db)) as connection:
            connection.execute("update metadata set value='32' where key='dimensions'")
            connection.commit()
        with self.assertRaisesRegex(ValueError, "dimensions differ"):
            search(self.db, "QWK")
        self.db.write_bytes(b"not a SQLite database")
        with self.assertRaisesRegex(ValueError, "Invalid source database"):
            search(self.db, "QWK")

    def test_fts5_unavailable_still_supports_vector_search(self):
        real_connect = sqlite3.connect
        class NoFTSConnection(sqlite3.Connection):
            def execute(self, sql, *args, **kwargs):
                if sql.startswith("create virtual table"):
                    raise sqlite3.OperationalError("no such module: fts5")
                return super().execute(sql, *args, **kwargs)
        def connect(*args, **kwargs):
            return real_connect(*args, **kwargs, factory=NoFTSConnection)
        with patch.object(build_vdb.sqlite3, "connect", side_effect=connect):
            manifest = self.build()
        self.assertFalse(manifest["fts5"])
        self.assertEqual(search(self.db, "charconv_in", limit=1)[0]["symbol"], "charconv_in")

    def test_cli_build_search_and_actionable_errors(self):
        def run(script, *args):
            return subprocess.run([sys.executable, str(PROJECT / "tools" / script), *args],
                                  cwd=self.root, capture_output=True, text=True)
        built = run("build_vdb.py")
        self.assertEqual(built.returncode, 0, built.stderr)
        self.assertIn("3 C/C++ files", built.stdout)
        found = run("search_vdb.py", "charconv_in", "--collection", "symbols", "--limit", "1")
        self.assertEqual(found.returncode, 0, found.stderr)
        self.assertIn("interfac/isoconv.cc:2-2", found.stdout)
        for script, args in (("build_vdb.py", ("--dims", "0")),
                             ("search_vdb.py", ("QWK", "--limit", "0")),
                             ("search_vdb.py", ("",))):
            failed = run(script, *args)
            self.assertNotEqual(failed.returncode, 0)
            self.assertNotIn("Traceback", failed.stderr)


class ProjectSourceTests(unittest.TestCase):
    """Exercise the actual corpus so ranking changes cannot hide in tiny fixtures."""

    @classmethod
    def setUpClass(cls):
        cls.temporary = tempfile.TemporaryDirectory(prefix="multimail-source-test-")
        cls.addClassCleanup(cls.temporary.cleanup)
        cls.out = Path(cls.temporary.name) / "vdb"
        cls.manifest = build_vdb.build(PROJECT, cls.out)
        cls.db = cls.out / DATABASE_NAME

    def test_actual_source_integrity_complete_coverage_and_vectors(self):
        expected = {p.relative_to(PROJECT).as_posix() for p in build_vdb.find_source_files(PROJECT)}
        self.assertEqual({entry["file_path"] for entry in self.manifest["inputs"]}, expected)
        lines = {name: (PROJECT / name).read_text(encoding="utf-8").splitlines() for name in expected}
        coverage = {name: set() for name in expected}
        with closing(sqlite3.connect(self.db)) as connection:
            self.assertEqual(connection.execute("pragma integrity_check").fetchone(), ("ok",))
            self.assertEqual(connection.execute("pragma foreign_key_check").fetchall(), [])
            for name, sha in connection.execute("select file_path, sha256 from source_files"):
                self.assertEqual(sha, hashlib.sha256((PROJECT / name).read_bytes()).hexdigest())
            for name, collection, start, end, text in connection.execute(
                "select file_path, collection, start_line, end_line, text from chunks"
            ):
                self.assertTrue(1 <= start <= end <= len(lines[name]), (name, start, end))
                self.assertLessEqual(end - start + 1, 80)
                self.assertEqual(text, "\n".join(lines[name][start - 1:end]))
                if collection == "chunks":
                    coverage[name].update(range(start, end + 1))
            self.assertEqual(connection.execute("select count(*) from vectors").fetchone()[0], self.manifest["chunks"])
            for dims, blob in connection.execute("select dims, embedding from vectors"):
                self.assertEqual(dims, 384)
                self.assertAlmostEqual(sum(v * v for v in unpack_vector(blob, dims)), 1, places=6)
        for name in expected:
            self.assertEqual(coverage[name], set(range(1, len(lines[name]) + 1)), name)

    def test_real_query_retrieval_within_five_results(self):
        for query, collection, expected in (
            ("QWK packet", None, "mmail/qwk"),
            ("character conversion", None, "interfac/isoconv"),
            ("AnsiWindow::search", "symbols", "interfac/ansiview.cc"),
            ("charconv_in", "symbols", "interfac/isoconv.cc"),
        ):
            with self.subTest(query=query):
                rows = search(self.db, query, collection=collection)
                self.assertTrue(any(row["file_path"].startswith(expected) for row in rows))
                if collection == "symbols":
                    self.assertEqual(rows[0]["symbol"], query)

    def test_actual_cpp_operators_and_nested_classes_are_indexed(self):
        with closing(sqlite3.connect(self.db)) as connection:
            symbols = {row[0] for row in connection.execute("select symbol from chunks where collection='symbols'")}
        for name in ("net_address::operator==", "net_address::operator=",
                     "net_address::operator const char *", "AnsiWindow::AnsiLine",
                     "qwkpack::qwkpack", "qwkpack::~qwkpack", "qwkpack::readControlDat"):
            self.assertIn(name, symbols)


if __name__ == "__main__":
    unittest.main()
