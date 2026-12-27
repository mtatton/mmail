"""Section-aware SQLite indexes for QWKE 1.02 and FTS-5003.001."""
from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
from datetime import datetime, timezone
from pathlib import Path

if __package__:
    from .build_vdb import validate_output_directory, write_database
    from .cpp_source import windows
    from .vdb_common import DEFAULT_DIMS, EMBEDDING_MODEL, FORMAT, TOKENIZER
else:
    from build_vdb import validate_output_directory, write_database
    from cpp_source import windows
    from vdb_common import DEFAULT_DIMS, EMBEDDING_MODEL, FORMAT, TOKENIZER

SPEC_DATABASE = "qwke_1_02.sqlite"
FTSC_DATABASE = "fts_5003_001.sqlite"


def specification_profile(data: bytes) -> dict:
    text = data.decode("cp437")
    if text.splitlines() and text.splitlines()[0].strip() == "QWKE Specifications 1.02":
        return {"document": "QWKE Specifications", "version": "1.02", "source_encoding": "cp437",
                "database": SPEC_DATABASE, "label": "QWKE 1.02"}
    if re.search(r"^Publication:\s+FTS-5003\s*$", text, re.M) and re.search(r"^Revision:\s+1\s*$", text, re.M):
        data.decode("ascii")
        return {"document": "Character set definition in Fidonet messages", "version": "FTS-5003.001",
                "source_encoding": "ascii", "source_url": "http://ftsc.org/docs/fts-5003.001",
                "database": FTSC_DATABASE, "label": "FTS-5003.001"}
    raise ValueError("Expected QWKE Specifications 1.02 or FTS-5003.001 text, not an HTML page or another version")


def default_spec_directory(source: Path) -> Path:
    profile = specification_profile(source.read_bytes())
    return Path("vdb/specs") if profile["database"] == SPEC_DATABASE else Path("vdb/specs/fts5003")


def ftsc_chunks(text: str, file_path: str):
    lines = text.splitlines()
    chunks = windows(lines, file_path, "chunks", "text", "FTS-5003.001")
    headings = [(1, "FTS-5003.001 / Introduction")]
    for number, line in enumerate(lines, 1):
        if re.match(r"^\s*(?:\d+(?:\.\d+)?\.?|[A-C]\.)\s+\S", line):
            # A following underline distinguishes the body from the contents.
            if number < len(lines) and re.match(r"^\s*-{3,}\s*$", lines[number]):
                headings.append((number, "FTS-5003.001 / " + line.strip()))
    for index, (start, title) in enumerate(headings):
        end = headings[index + 1][0] - 1 if index + 1 < len(headings) else len(lines)
        chunks.extend(windows(lines, file_path, "chunks", "section", title, start, end))
    return chunks


def specification_chunks(text: str, file_path: str):
    lines = text.splitlines()
    chunks = windows(lines, file_path, "chunks", "text", "QWKE 1.02")
    headings = [(1, "QWKE 1.02 / Introduction")]
    parent = "QWKE 1.02"
    for number, line in enumerate(lines, 1):
        stripped = line.strip()
        if stripped.startswith("File:"):
            parent = stripped[5:].strip()
            headings.append((number, parent))
        elif stripped.startswith("Identifier:"):
            label = stripped[11:].strip()
            # Adjacent identifiers share their explanatory text.
            if headings and headings[-1][0] == number - 1 and lines[number - 2].strip().startswith("Identifier:"):
                previous, title = headings.pop()
                headings.append((previous, title + " / " + label))
            else:
                headings.append((number, parent + " / " + label))
        elif stripped == "QWKE Specifications":
            headings.append((number, "QWKE 1.02 / Message header extensions"))
        elif stripped.startswith("Additional CONTROLTYPE="):
            headings.append((number, "DOOR.ID / CONTROLTYPE"))
        elif stripped == "History":
            headings.append((number, "QWKE 1.02 / History"))
    for index, (start, title) in enumerate(headings):
        end = headings[index + 1][0] - 1 if index + 1 < len(headings) else len(lines)
        chunks.extend(windows(lines, file_path, "chunks", "section", title, start, end))
    return chunks


def build_spec(source: Path, out_dir: Path, dims: int = DEFAULT_DIMS) -> dict:
    if dims <= 0:
        raise ValueError("--dims must be positive")
    source = source.expanduser().absolute()
    if source.is_symlink():
        raise ValueError("Specification input must not be a symbolic link")
    data = source.read_bytes()
    profile = specification_profile(data)
    database = profile["database"]
    text = data.decode(profile["source_encoding"])
    out_dir = Path(os.path.abspath(out_dir.expanduser()))
    validate_output_directory(out_dir, "specification", database)
    if (out_dir / "manifest.json").exists():
        previous = json.loads((out_dir / "manifest.json").read_text(encoding="utf-8"))
        if previous.get("document") != profile["document"]:
            raise ValueError("Use a separate output directory for each specification")
    out_dir.mkdir(parents=True, exist_ok=True)
    lock_path = out_dir / ".build.lock"
    lock_fd = os.open(lock_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    try:
        chunks = (specification_chunks if database == SPEC_DATABASE else ftsc_chunks)(text, source.name)
        files = [{"file_path": source.name, "sha256": hashlib.sha256(data).hexdigest(), "line_count": len(text.splitlines())}]
        metadata = {
            "format": FORMAT, "scope": "specification", "project": "MultiMail",
            **{key: value for key, value in profile.items() if key not in ("database", "label")},
            "embedding_model": EMBEDDING_MODEL, "tokenizer": TOKENIZER,
            "dimensions": str(dims), "vector_encoding": "float32-le",
            "created_at": datetime.now(timezone.utc).isoformat(),
            "root": str(source.parent),
        }
        manifest = {**metadata, "dimensions": dims, "files": 1, "chunks": len(chunks), "inputs": files,
                    "databases": {"chunks": database}}
        with tempfile.TemporaryDirectory(prefix=".build-", dir=out_dir) as temporary:
            stage = Path(temporary)
            manifest["fts5"] = write_database(stage / database, chunks, files, metadata)
            manifest["database_sha256"] = hashlib.sha256((stage / database).read_bytes()).hexdigest()
            (stage / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
            (stage / "README.md").write_text(
                f'# {profile["label"]} vector database\n\n'
                f'Source: `{source.name}`, decoded from {profile["source_encoding"]}; original line numbers and file hash are recorded.\n'
                f'Offline {dims}D token vectors, plus optional SQLite FTS5.\n\n'
                f'Build: `python3 tools/build_vdb.py --spec {source.name} --out {out_dir}`\n\n'
                f'Search: `python3 tools/search_vdb.py "CHRS UTF-8" --db {out_dir / database}`\n',
                encoding="utf-8")
            for name in ("README.md", "manifest.json", database):
                os.replace(stage / name, out_dir / name)
        return manifest
    finally:
        os.close(lock_fd)
        lock_path.unlink(missing_ok=True)
