#!/usr/bin/env python3
"""Inspect the generated public-plugin SQLite catalog without loading plugins."""
from __future__ import annotations

import argparse
import contextlib
import json
import sqlite3
from pathlib import Path


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", default="vdb/plugins/catalog.sqlite", help="Plugin catalog database.")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("list", help="List public plugins and their package paths.")
    show = commands.add_parser("show", help="Show plugin metadata and hashed inputs as JSON.")
    show.add_argument("plugin_id")
    args = parser.parse_args()
    path = Path(args.db)
    if not path.is_file():
        parser.error(f"Catalog does not exist: {path}; run python3 tools/build_vdb.py")
    with contextlib.closing(sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro&immutable=1", uri=True)) as connection:
        connection.row_factory = sqlite3.Row
        metadata = dict(connection.execute("select key, value from metadata"))
        if metadata.get("catalog_format") != "plsqlwks-plugin-catalog-v1":
            parser.error(f"Not a plugin catalog: {path}")
        if args.command == "list":
            for row in connection.execute("select id, version, name, archive_path from plugins order by id"):
                print(f"{row['id']}\t{row['version']}\t{row['name']}\t{row['archive_path']}")
        else:
            row = connection.execute("select * from plugins where id = ?", (args.plugin_id,)).fetchone()
            if row is None:
                parser.error(f"Unknown plugin ID: {args.plugin_id}")
            result = dict(row)
            result["files"] = [dict(item) for item in connection.execute(
                "select file_path, role, sha256 from plugin_files where plugin_id = ? order by file_path",
                (args.plugin_id,),
            )]
            print(json.dumps(result, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
