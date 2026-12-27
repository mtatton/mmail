"""Source windows and best-effort C/C++ definition extraction, without a compiler."""

from __future__ import annotations

import bisect
import re
from dataclasses import dataclass

WINDOW_LINES = 80
OVERLAP_LINES = 20
IDENTIFIER = r"[A-Za-z_]\w*"
LITERALS_AND_COMMENTS = re.compile(
    r'//(?:\\\r?\n|[^\r\n])*|/\*[\s\S]*?(?:\*/|\Z)'
    r'|(?:u8|u|U|L)?R"(?P<delimiter>[^ ()\\\t\r\n]{0,16})\([\s\S]*?\)(?P=delimiter)"'
    r'|(?:u8|u|U|L)?"(?:\\[\s\S]|[^"\\])*"'
    r"|(?:u8|u|U|L)?'(?:\\[\s\S]|[^'\\\r\n])*'"
)
DIRECTIVES = re.compile(r"^[ \t]*#(?:\\\r?\n|[^\r\n])*", re.MULTILINE)
ACCESS_LABELS = re.compile(r"^[ \t]*(?:public|private|protected)[ \t]*:", re.MULTILINE)
CLASS_HEADER = re.compile(
    rf"\s*(?:typedef\s+)?(?P<kind>class|struct)\s+(?P<name>{IDENTIFIER})"
    r"\s*(?:final\s*)?(?::[\s\S]*)?\s*\Z"
)
NAMESPACE_HEADER = re.compile(
    rf"\s*(?:inline\s+)?namespace(?:\s+(?P<name>{IDENTIFIER}(?:\s*::\s*{IDENTIFIER})*))?\s*\Z"
)
OPERATOR = (
    r"operator\s*(?:\(\)|\[\]|(?:new|delete)(?:\s*\[\s*\])?"
    r"|[+\-*/%&|^~!=<>]+"
    rf"|{IDENTIFIER}(?:\s*::\s*{IDENTIFIER})*(?:\s+{IDENTIFIER})*(?:\s*[*&])*)"
)
FUNCTION_HEADER = re.compile(
    rf"(?P<name>(?:{IDENTIFIER}\s*::\s*)*(?:{OPERATOR}|~?{IDENTIFIER}))\s*\("
)
CONTROL_WORDS = {"if", "for", "while", "switch", "catch", "sizeof", "alignof", "decltype", "noexcept"}


@dataclass(frozen=True)
class SourceChunk:
    collection: str
    file_path: str
    kind: str
    symbol: str
    start_line: int
    end_line: int
    text: str


@dataclass
class Frame:
    kind: str
    name: str
    symbol: str
    start: int


def blank(match: re.Match[str]) -> str:
    return re.sub(r"[^\r\n]", " ", match.group())


def mask_code(text: str) -> str:
    """Mask syntax that may contain misleading braces, preserving offsets."""
    masked = LITERALS_AND_COMMENTS.sub(blank, text)
    masked = DIRECTIVES.sub(blank, masked)
    return ACCESS_LABELS.sub(blank, masked)


def definition_spans(text: str) -> list[tuple[str, str, int, int]]:
    """Return (kind, qualified name, first line, last line) for definitions.

    Both sides of preprocessor conditionals are scanned. This is a lexical
    convenience index, not a C++ parser; windows always retain the full source.
    """
    masked = mask_code(text)
    line_starts = [0, *(match.end() for match in re.finditer("\n", text))]
    frames: list[Frame] = []
    spans: list[tuple[str, str, int, int]] = []
    boundary = 0
    for token in re.finditer(r"[{};]", masked):
        marker = token.group()
        if marker == "{":
            header = masked[boundary:token.start()]
            start = boundary + len(header) - len(header.lstrip())
            scope = "::".join(frame.name for frame in frames if frame.name)
            kind, name = "body", ""
            if all(frame.kind in {"class", "struct", "namespace", "extern"} for frame in frames):
                class_match = CLASS_HEADER.fullmatch(header)
                namespace_match = NAMESPACE_HEADER.fullmatch(header)
                if class_match:
                    kind, name = class_match.group("kind", "name")
                elif namespace_match:
                    kind, name = "namespace", namespace_match.group("name") or ""
                elif header.strip() == "extern":
                    kind = "extern"
                else:
                    function = FUNCTION_HEADER.search(header)
                    if (function and function.group("name") not in CONTROL_WORDS
                            and "=" not in header[:function.start()]):
                        kind, name = "function", function.group("name")
            name = re.sub(r"\s*::\s*", "::", " ".join(name.split()))
            symbol = f"{scope}::{name}" if scope and name else name
            frames.append(Frame(kind, name if kind != "function" else "", symbol, start))
        elif marker == "}" and frames:
            frame = frames.pop()
            if frame.kind in {"class", "struct", "function"}:
                spans.append((
                    frame.kind,
                    frame.symbol,
                    bisect.bisect_right(line_starts, frame.start),
                    bisect.bisect_right(line_starts, token.start()),
                ))
        boundary = token.end()
    return sorted(spans, key=lambda span: (span[2], span[3], span[1]))


def windows(
    lines: list[str], file_path: str, collection: str, kind: str, symbol: str,
    start_line: int = 1, end_line: int | None = None,
) -> list[SourceChunk]:
    end_line = len(lines) if end_line is None else end_line
    chunks = []
    while start_line <= end_line:
        last = min(start_line + WINDOW_LINES - 1, end_line)
        chunks.append(SourceChunk(
            collection, file_path, kind, symbol, start_line, last,
            "\n".join(lines[start_line - 1:last]),
        ))
        if last == end_line:
            break
        start_line += WINDOW_LINES - OVERLAP_LINES
    return chunks


def chunk_source(text: str, file_path: str) -> list[SourceChunk]:
    lines = text.splitlines()
    chunks = windows(lines, file_path, "chunks", "source", file_path)
    for kind, symbol, start, end in definition_spans(text):
        chunks.extend(windows(lines, file_path, "symbols", kind, symbol, start, end))
    return chunks
