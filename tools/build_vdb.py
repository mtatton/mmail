#!/usr/bin/env python3
"""Build MultiMail's local C/C++ source vector database using only Python."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sqlite3
import tempfile
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

if __package__:
    from .cpp_source import OVERLAP_LINES, WINDOW_LINES, SourceChunk, chunk_source
    from .vdb_common import (
        DATABASE_NAME, DEFAULT_DIMS, EMBEDDING_MODEL, FORMAT, TOKENIZER,
        embed_tokens, pack_vector, tokenize,
    )
else:
    from cpp_source import OVERLAP_LINES, WINDOW_LINES, SourceChunk, chunk_source
    from vdb_common import (
        DATABASE_NAME, DEFAULT_DIMS, EMBEDDING_MODEL, FORMAT, TOKENIZER,
        embed_tokens, pack_vector, tokenize,
    )

SOURCE_EXTENSIONS = {".c", ".cc", ".cpp", ".cxx", ".h", ".hh", ".hpp", ".hxx"}
SKIP_DIRS = {"build", "dist", "vdb", "__pycache__"}
OUTPUT_FILES = (DATABASE_NAME, "manifest.json", "README.md")


def raise_walk_error(error: OSError) -> None:
    raise error


def find_source_files(root: Path, excluded_root: Path | None = None) -> list[Path]:
    files = []
    config = root / "config.h"
    if config.is_file() and not config.is_symlink():
        files.append(config)
    for name in ("mmail", "interfac"):
        source_dir = root / name
        if source_dir.is_symlink() or not source_dir.is_dir() or source_dir == excluded_root:
            continue
        for directory, dirs, names in os.walk(source_dir, followlinks=False, onerror=raise_walk_error):
            parent = Path(directory)
            dirs[:] = sorted(
                name for name in dirs
                if not name.startswith(".") and name not in SKIP_DIRS
                and not (parent / name).is_symlink() and parent / name != excluded_root
            )
            files.extend(
                parent / name for name in names
                if Path(name).suffix.lower() in SOURCE_EXTENSIONS
                and not name.startswith(".") and not (parent / name).is_symlink()
                and (parent / name).is_file()
            )
    return sorted(files, key=lambda path: path.relative_to(root).as_posix())


def validate_output_directory(out_dir: Path, scope: str = "source", database_name: str = DATABASE_NAME) -> None:
    if any(path.is_symlink() for path in (out_dir, *out_dir.parents)):
        raise ValueError(f"Refusing symbolic links in VDB output path: {out_dir}")
    if not out_dir.exists():
        return
    if not out_dir.is_dir():
        raise ValueError(f"Vector database output must be a directory: {out_dir}")
    if any((out_dir / name).is_symlink() for name in (*OUTPUT_FILES, database_name, ".build.lock")):
        raise ValueError(f"Refusing symbolic links in VDB output: {out_dir}")
    if (out_dir / ".build.lock").exists():
        raise ValueError(f"Vector database build is active or left a stale lock: {out_dir / '.build.lock'}")
    if not any(out_dir.iterdir()):
        return
    try:
        manifest = json.loads((out_dir / "manifest.json").read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ValueError(f"Refusing to write into an existing non-VDB directory: {out_dir}") from exc
    if not isinstance(manifest, dict) or manifest.get("format") != FORMAT or manifest.get("scope") != scope:
        raise ValueError(f"Refusing to write into an unrecognized VDB directory: {out_dir}")


def chunk_tokens(chunk: SourceChunk) -> list[str]:
    return tokenize(f"{chunk.file_path} {chunk.kind} {chunk.symbol}\n{chunk.text}")


def write_database(
    path: Path, chunks: list[SourceChunk], files: list[dict], metadata: dict[str, str],
) -> bool:
    """Write a staged database. The caller publishes it only after completion."""
    dims = int(metadata["dimensions"])
    with closing(sqlite3.connect(path)) as connection:
        connection.execute("pragma foreign_keys=on")
        connection.executescript("""
            create table metadata (key text primary key, value text not null);
            create table source_files (
                file_path text primary key,
                sha256 text not null,
                line_count integer not null
            );
            create table chunks (
                id integer primary key,
                collection text not null check(collection in ('chunks', 'symbols')),
                file_path text not null references source_files(file_path),
                kind text not null,
                symbol text not null,
                start_line integer not null check(start_line >= 1),
                end_line integer not null check(end_line >= start_line),
                token_count integer not null,
                text text not null
            );
            create table vectors (
                chunk_id integer primary key references chunks(id) on delete cascade,
                dims integer not null check(dims > 0),
                embedding blob not null check(length(embedding) = 4 * dims)
            );
            create index idx_chunks_file on chunks(file_path, start_line);
            create index idx_chunks_symbol on chunks(symbol);
        """)
        try:
            connection.execute(
                "create virtual table chunk_fts using fts5("
                "file_path, symbol, kind, text, content='chunks', content_rowid='id')"
            )
            has_fts = True
        except sqlite3.OperationalError as exc:
            if "no such module: fts5" not in str(exc).lower():
                raise
            has_fts = False
        connection.executemany(
            "insert into metadata values (?, ?)",
            {**metadata, "fts5": "1" if has_fts else "0"}.items(),
        )
        connection.executemany(
            "insert into source_files values (:file_path, :sha256, :line_count)", files,
        )
        for chunk in chunks:
            tokens = chunk_tokens(chunk)
            cursor = connection.execute(
                "insert into chunks(collection, file_path, kind, symbol, start_line, end_line, token_count, text) "
                "values (?, ?, ?, ?, ?, ?, ?, ?)",
                (chunk.collection, chunk.file_path, chunk.kind, chunk.symbol,
                 chunk.start_line, chunk.end_line, len(tokens), chunk.text),
            )
            connection.execute(
                "insert into vectors values (?, ?, ?)",
                (cursor.lastrowid, dims, pack_vector(embed_tokens(tokens, dims))),
            )
            if has_fts:
                connection.execute(
                    "insert into chunk_fts(rowid, file_path, symbol, kind, text) values (?, ?, ?, ?, ?)",
                    (cursor.lastrowid, chunk.file_path, chunk.symbol, chunk.kind, chunk.text),
                )
        connection.commit()
        if connection.execute("pragma integrity_check").fetchone() != ("ok",):
            raise ValueError("Generated database failed SQLite integrity check")
        if connection.execute("pragma foreign_key_check").fetchall():
            raise ValueError("Generated database failed foreign key check")
    return has_fts


def generated_readme() -> str:
    return """# MultiMail source vector database

Generated from `config.h` and C/C++ files under `mmail/` and `interfac/`.

- `source_chunks.sqlite`: source windows, symbol chunks, token vectors, source
  hashes and metadata; queryable with Python or the SQLite CLI.
- `manifest.json`: input hashes, counts, dimensions and database checksum.

Run these commands from the MultiMail project root:

```bash
python3 tools/build_vdb.py
python3 tools/search_vdb.py "QWK packet"
python3 tools/search_vdb.py "AnsiWindow::search" --collection symbols
python3 tools/search_vdb.py "character conversion" --limit 10
```

Requires Python 3.10+ with SQLite, without third-party packages. Token vectors
measure shared words and identifiers, not semantic meaning. Dimensions default
to 384; rebuild with `--dims N` to change them. Search reads the stored dimension.

Source windows have at most 80 lines and overlap by 20 lines. Symbol extraction
uses a best-effort lexical scanner; long definitions are also windowed. Both
preprocessor branches are indexed without compiling or expanding macros. Exact
source windows remain available when a definition cannot be recognized.

Each result has a relative path, inclusive line range, kind, name and cosine
score. Collections are `chunks` (source windows) and `symbols` (definitions).
An exact symbol query selects that definition; other queries require shared
tokens and rank by cosine similarity. Queries with no matching tokens return
no results, avoiding matches caused solely by hash collisions.
SQLite FTS5 is populated when available; `metadata.fts5` records availability.
The search command ranks vectors and does not require FTS5.

Rebuild after source changes. Rebuilds replace the database atomically; readers
already using an index may finish with the previous snapshot. Other generated
files are published individually. A concurrent build is rejected. After an
interrupted process, remove `.build.lock` only after verifying no build is active.
"""


def build(root: Path, out_dir: Path, dims: int = DEFAULT_DIMS) -> dict:
    if dims <= 0:
        raise ValueError("--dims must be positive")
    root = root.expanduser().resolve()
    out_dir = Path(os.path.abspath(out_dir.expanduser()))
    if not root.is_dir():
        raise ValueError(f"Source root does not exist: {root}")
    validate_output_directory(out_dir)
    if out_dir == root or any(out_dir == root / name for name in ("mmail", "interfac")):
        raise ValueError("VDB output must be separate from the source directories")
    out_dir.mkdir(parents=True, exist_ok=True)
    lock_path = out_dir / ".build.lock"
    try:
        lock_fd = os.open(lock_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError as exc:
        raise ValueError(f"Vector database build is active or left a stale lock: {lock_path}") from exc
    try:
        os.write(lock_fd, f"{os.getpid()}\n".encode("ascii"))
        files = []
        chunks = []
        for path in find_source_files(root, out_dir):
            data = path.read_bytes()
            text = data.decode("utf-8")
            name = path.relative_to(root).as_posix()
            files.append({"file_path": name, "sha256": hashlib.sha256(data).hexdigest(),
                          "line_count": len(text.splitlines())})
            chunks.extend(chunk_source(text, name))
        if not files:
            raise ValueError(f"No MultiMail C/C++ source files found under: {root}")
        symbols = sum(chunk.collection == "symbols" for chunk in chunks)
        created_at = datetime.now(timezone.utc).isoformat()
        metadata = {
            "format": FORMAT, "scope": "source", "project": "MultiMail",
            "version": "0.51", "embedding_model": EMBEDDING_MODEL,
            "tokenizer": TOKENIZER, "dimensions": str(dims), "root": str(root),
            "created_at": created_at, "window_lines": str(WINDOW_LINES),
            "overlap_lines": str(OVERLAP_LINES), "vector_encoding": "float32-le",
        }
        manifest = {
            **metadata, "dimensions": dims, "window_lines": WINDOW_LINES,
            "overlap_lines": OVERLAP_LINES, "files": len(files), "chunks": len(chunks),
            "symbols": symbols, "inputs": files, "databases": {"chunks": DATABASE_NAME},
        }
        with tempfile.TemporaryDirectory(prefix=".build-", dir=out_dir) as temporary:
            stage = Path(temporary)
            manifest["fts5"] = write_database(stage / DATABASE_NAME, chunks, files, metadata)
            manifest["database_sha256"] = hashlib.sha256((stage / DATABASE_NAME).read_bytes()).hexdigest()
            (stage / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
            (stage / "README.md").write_text(generated_readme(), encoding="utf-8")
            # Publish the database last, after all reads and writes have succeeded.
            for name in ("README.md", "manifest.json", DATABASE_NAME):
                os.replace(stage / name, out_dir / name)
        return manifest
    finally:
        os.close(lock_fd)
        lock_path.unlink(missing_ok=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path("."), help="MultiMail source root.")
    parser.add_argument("--out", type=Path, help="Output directory (default: vdb, or vdb/specs for --spec).")
    parser.add_argument("--spec", type=Path, help="Index QWKE 1.02 (CP437) or FTS-5003.001 (ASCII).")
    parser.add_argument("--dims", type=int, default=DEFAULT_DIMS, help="Embedding dimensions (default: 384).")
    args = parser.parse_args()
    try:
        if args.spec:
            if __package__:
                from .spec_vdb import build_spec, default_spec_directory
            else:
                from spec_vdb import build_spec, default_spec_directory
            output = args.out or default_spec_directory(args.spec)
            manifest = build_spec(args.spec, output, args.dims)
        else:
            output = args.out or Path("vdb")
            manifest = build(args.root, output, args.dims)
    except (OSError, ValueError, sqlite3.Error) as exc:
        parser.exit(1, f"Build failed: {exc}\n")
    print(f"Indexed {manifest['files']} {'specification' if args.spec else 'C/C++'} files")
    print(f"Wrote {manifest['chunks']} chunks to {output / manifest['databases']['chunks']}")


if __name__ == "__main__":
    main()
