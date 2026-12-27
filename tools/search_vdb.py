#!/usr/bin/env python3
"""Search MultiMail's local C/C++ source vector database."""

from __future__ import annotations

import argparse
import re
import sqlite3
import textwrap
from contextlib import closing
from pathlib import Path

if __package__:
    from .vdb_common import (
        DATABASE_NAME, EMBEDDING_MODEL, FORMAT, TOKENIZER,
        dot, embed_text, tokenize, unpack_vector,
    )
else:
    from vdb_common import (
        DATABASE_NAME, EMBEDDING_MODEL, FORMAT, TOKENIZER,
        dot, embed_text, tokenize, unpack_vector,
    )


def search(db_path: Path, query: str, *, limit: int = 5, collection: str | None = None) -> list[dict]:
    if limit <= 0:
        raise ValueError("--limit must be positive")
    if collection not in (None, "chunks", "symbols"):
        raise ValueError("--collection must be chunks or symbols")
    query_tokens = set(tokenize(query))
    if not query_tokens:
        raise ValueError("Query must contain a word or identifier with at least two characters")
    if not db_path.is_file():
        raise ValueError(f"Database does not exist: {db_path}; run python3 tools/build_vdb.py")
    uri = f"{db_path.resolve().as_uri()}?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as connection:
        connection.row_factory = sqlite3.Row
        try:
            metadata = dict(connection.execute("select key, value from metadata"))
            if (metadata.get("format") != FORMAT or metadata.get("scope") not in ("source", "specification")
                    or metadata.get("embedding_model") != EMBEDDING_MODEL
                    or metadata.get("tokenizer") != TOKENIZER
                    or metadata.get("vector_encoding") != "float32-le"):
                raise ValueError("Incompatible database; rebuild with python3 tools/build_vdb.py")
            dims = int(metadata.get("dimensions", "0"))
            if dims <= 0:
                raise ValueError("Invalid database dimensions; rebuild the database")
            query_vector = embed_text(query, dims)
            sql = (
                "select c.id, c.file_path, c.kind, c.symbol, c.start_line, c.end_line, c.text, v.dims, v.embedding "
                "from chunks c join vectors v on v.chunk_id = c.id"
            )
            parameters = ()
            symbol_query = re.sub(r"\s*::\s*", "::", " ".join(query.split()))
            exact_symbol = collection != "chunks" and connection.execute(
                "select 1 from chunks where collection='symbols' and symbol=? limit 1", (symbol_query,)
            ).fetchone() is not None
            if exact_symbol:
                sql += " where c.collection = 'symbols' and c.symbol = ?"
                parameters = (symbol_query,)
            elif collection is not None:
                sql += " where c.collection = ?"
                parameters = (collection,)
            scored = []
            for row in connection.execute(sql, parameters):
                # Hash collisions alone must not create search matches.
                if not exact_symbol and not query_tokens.intersection(tokenize(
                    f"{row['file_path']} {row['kind']} {row['symbol']}\n{row['text']}"
                )):
                    continue
                if row["dims"] != dims:
                    raise ValueError("Vector dimensions differ from database metadata")
                vector = unpack_vector(row["embedding"], dims)
                result = {key: row[key] for key in ("id", "file_path", "kind", "symbol", "start_line", "end_line", "text")}
                result["score"] = dot(query_vector, vector)
                scored.append(result)
        except sqlite3.Error as exc:
            raise ValueError(f"Invalid source database: {exc}; rebuild with python3 tools/build_vdb.py") from exc
    scored.sort(key=lambda row: (-row["score"], row["file_path"], row["start_line"], row["symbol"], row["id"]))
    return scored[:limit]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("query", help="Words or C++ identifiers to find.")
    parser.add_argument("--db", type=Path, default=Path("vdb") / DATABASE_NAME, help="SQLite source database path.")
    parser.add_argument("--collection", choices=("chunks", "symbols"), help="Restrict the chunk collection.")
    parser.add_argument("--limit", type=int, default=5, help="Number of results (default: 5).")
    args = parser.parse_args()
    try:
        results = search(args.db, args.query, limit=args.limit, collection=args.collection)
    except (OSError, ValueError, sqlite3.Error) as exc:
        parser.exit(1, f"Search failed: {exc}\n")
    if not results:
        print("No matching chunks.")
    for result in results:
        print(f"{result['score']:.3f}  {result['file_path']}:{result['start_line']}-{result['end_line']}  "
              f"{result['kind']}  {result['symbol']}")
        compact = " ".join(line.strip() for line in result["text"].splitlines() if line.strip())
        print("  " + textwrap.shorten(compact, width=220, placeholder="..."))
        print()


if __name__ == "__main__":
    main()
