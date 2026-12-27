#!/usr/bin/env python3
"""Drive PLSQLWKS through a pseudo-terminal and optionally record an asciicast."""

from __future__ import annotations

import argparse
import codecs
import contextlib
import errno
import fcntl
import json
import math
import os
import pty
import re
import selectors
import shlex
import signal
import struct
import sys
import termios
import time
import tty
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import IO

ROOT = Path(__file__).resolve().parents[1]
VIDEOS_DIR = ROOT / "videos"
DEFAULT_ROWS = 24
DEFAULT_COLS = 120
DEFAULT_TIMEOUT = 20.0
DEFAULT_EXIT_TIMEOUT = 5.0
DEFAULT_TYPE_INTERVAL = 0.035
MAX_TYPE_INTERVAL = 1.0
RECORDING_REDRAW_DELAY = 0.35
RECORDING_STOP_SEQUENCE = "\x1b[0m"
MAX_SLEEP_SECONDS = 300.0
MAX_KEY_COUNT = 1_000
MAX_VISIBLE_TEXT = 1_048_576
READ_SIZE = 65_536
RECORDING_RE = re.compile(r"^(?P<date>\d{8})_plsqlwks_(?P<number>\d{3,})\.json$")
UNUSABLE_TERMINAL_TYPES = {"dumb", "unknown"}


class PlayKeysError(RuntimeError):
    """A concise user-facing playback failure."""


class ScenarioError(PlayKeysError):
    """A scenario syntax or validation failure."""


def effective_terminal_type(value: str | None) -> str:
    """Return a terminal type that can render deterministic curses frames."""
    normalized = (value or "").strip()
    if not normalized or normalized.casefold() in UNUSABLE_TERMINAL_TYPES:
        return "xterm-256color"
    return normalized


@dataclass(frozen=True)
class Action:
    line_number: int
    kind: str
    argument: str | float
    count: int = 1
    interval: float = 0.0


def _key_sequences() -> dict[str, bytes]:
    sequences: dict[str, bytes] = {
        "ENTER": b"\r",
        "CTRL_ENTER": b"\n",
        "CTRL_SHIFT_C": b"\x1b[99;6u",
        "CTRL_SHIFT_P": b"\x1b[112;6u",
        "ALT_SHIFT_C": b"\x1b[99;4u",
        "ALT_SHIFT_P": b"\x1b[112;4u",
        "CTRL_SHIFT_V": b"\x1b[118;6u",
        "TAB": b"\t",
        "SHIFT_TAB": b"\x1b[Z",
        "ESC": b"\x1b",
        "BACKSPACE": b"\x7f",
        "DELETE": b"\x1b[3~",
        "INSERT": b"\x1b[2~",
        "UP": b"\x1b[A",
        "DOWN": b"\x1b[B",
        "RIGHT": b"\x1b[C",
        "LEFT": b"\x1b[D",
        "HOME": b"\x1b[H",
        "END": b"\x1b[F",
        "PAGE_UP": b"\x1b[5~",
        "PAGE_DOWN": b"\x1b[6~",
        "SHIFT_UP": b"\x1b[1;2A",
        "SHIFT_DOWN": b"\x1b[1;2B",
        "SHIFT_RIGHT": b"\x1b[1;2C",
        "SHIFT_LEFT": b"\x1b[1;2D",
        "SHIFT_F9": b"\x1b[20;2~",
        "ALT_SHIFT_F9": b"\x1b[20;4~",
        "CTRL_UP": b"\x1b[1;5A",
        "CTRL_DOWN": b"\x1b[1;5B",
        "CTRL_RIGHT": b"\x1b[1;5C",
        "CTRL_LEFT": b"\x1b[1;5D",
        "CTRL_SHIFT_UP": b"\x1b[1;6A",
        "CTRL_SHIFT_DOWN": b"\x1b[1;6B",
        "CTRL_SHIFT_RIGHT": b"\x1b[1;6C",
        "CTRL_SHIFT_LEFT": b"\x1b[1;6D",
        "SHIFT_HOME": b"\x1b[1;2H",
        "SHIFT_END": b"\x1b[1;2F",
        "CTRL_HOME": b"\x1b[1;5H",
        "CTRL_END": b"\x1b[1;5F",
        "CTRL_SHIFT_HOME": b"\x1b[1;6H",
        "CTRL_SHIFT_END": b"\x1b[1;6F",
        "SHIFT_PAGE_UP": b"\x1b[5;2~",
        "SHIFT_PAGE_DOWN": b"\x1b[6;2~",
        "CTRL_PAGE_UP": b"\x1b[5;5~",
        "CTRL_PAGE_DOWN": b"\x1b[6;5~",
        "CTRL_DELETE": b"\x1b[3;5~",
        "CTRL_BACKSPACE": b"\x1b[127;5u",
        "ALT_X": b"\x1bx",
        "ALT_O": b"\x1bo",
        "ALT_R": b"\x1br",
        "ALT_G": b"\x1bg",
        "ALT_I": b"\x1bi",
        "ALT_PLUS": b"\x1b+",
        "CTRL_ALT_C": b"\x1b\x03",
        "CTRL_ALT_P": b"\x1b[112;7u",
        "CTRL_ALT_R": b"\x1b\x12",
        "CTRL_EQUALS": b"\x1b[61;5u",
    }
    function_sequences = {
        1: b"\x1bOP",
        2: b"\x1bOQ",
        3: b"\x1bOR",
        4: b"\x1bOS",
        5: b"\x1b[15~",
        6: b"\x1b[17~",
        7: b"\x1b[18~",
        8: b"\x1b[19~",
        9: b"\x1b[20~",
        10: b"\x1b[21~",
        11: b"\x1b[23~",
        12: b"\x1b[24~",
    }
    sequences.update({f"F{number}": value for number, value in function_sequences.items()})
    sequences.update({f"CTRL_{chr(code)}": bytes([code - 64]) for code in range(ord("A"), ord("Z") + 1)})
    sequences.update({f"ALT_{number}": b"\x1b" + str(number).encode("ascii") for number in range(10)})
    return sequences


KEY_SEQUENCES = _key_sequences()


def _positive_float(value: str) -> float:
    try:
        parsed = float(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("must be a number") from exc
    if not math.isfinite(parsed) or parsed <= 0:
        raise argparse.ArgumentTypeError("must be a positive finite number")
    return parsed


def _positive_int(value: str) -> int:
    try:
        parsed = int(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("must be an integer") from exc
    if parsed <= 0:
        raise argparse.ArgumentTypeError("must be positive")
    return parsed


def create_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Play scripted keys into PLSQLWKS through a pseudo-terminal.",
    )
    parser.add_argument(
        "--timeout",
        type=_positive_float,
        default=DEFAULT_TIMEOUT,
        help=f"Seconds allowed for each wait action (default: {DEFAULT_TIMEOUT:g}).",
    )
    parser.add_argument(
        "--exit-timeout",
        type=_positive_float,
        default=DEFAULT_EXIT_TIMEOUT,
        help=f"Seconds allowed for automated child exit (default: {DEFAULT_EXIT_TIMEOUT:g}).",
    )
    parser.add_argument(
        "--expect-exit",
        type=int,
        default=0,
        metavar="CODE",
        help="Expected child exit status in automated mode (default: 0).",
    )
    parser.add_argument(
        "--rows",
        type=_positive_int,
        default=DEFAULT_ROWS,
        help=f"Pseudo-terminal rows (default: {DEFAULT_ROWS}).",
    )
    parser.add_argument(
        "--cols",
        type=_positive_int,
        default=DEFAULT_COLS,
        help=f"Pseudo-terminal columns (default: {DEFAULT_COLS}).",
    )
    terminal_mode = parser.add_mutually_exclusive_group()
    terminal_mode.add_argument(
        "--quiet",
        action="store_true",
        help="Do not mirror child terminal output.",
    )
    terminal_mode.add_argument(
        "--interact",
        action="store_true",
        help="Hand the terminal to the user after scripted playback.",
    )
    parser.add_argument(
        "--record",
        action="store_true",
        help="Write an asciicast v2 JSON recording under videos/.",
    )
    parser.add_argument("scenario", type=Path, help="UTF-8 .keys scenario file.")
    parser.add_argument(
        "command",
        nargs=argparse.REMAINDER,
        help="Optional child command after -- (default: current Python -m plsqlwks).",
    )
    return parser


def parse_scenario_text(text: str, *, source: str = "<scenario>") -> list[Action]:
    actions: list[Action] = []
    record_start_line: int | None = None
    record_stop_line: int | None = None
    for line_number, line in enumerate(text.splitlines(), 1):
        try:
            fields = shlex.split(line, comments=True, posix=True)
        except ValueError as exc:
            raise ScenarioError(f"{source}:{line_number}: {exc}") from exc
        if not fields:
            continue
        kind = fields[0].casefold()
        if kind in {"wait", "text"}:
            if len(fields) != 2:
                raise ScenarioError(f"{source}:{line_number}: {kind} requires exactly one quoted argument")
            if kind == "wait" and not normalize_visible_literal(fields[1]):
                raise ScenarioError(f"{source}:{line_number}: wait text must not be empty")
            actions.append(Action(line_number, kind, fields[1]))
            continue
        if kind == "type":
            if len(fields) not in {2, 3}:
                raise ScenarioError(
                    f"{source}:{line_number}: type requires TEXT and optional SECONDS_PER_CHARACTER"
                )
            interval = DEFAULT_TYPE_INTERVAL
            if len(fields) == 3:
                try:
                    interval = float(fields[2])
                except ValueError as exc:
                    raise ScenarioError(
                        f"{source}:{line_number}: type interval must be a number"
                    ) from exc
                if not math.isfinite(interval) or not 0 <= interval <= MAX_TYPE_INTERVAL:
                    raise ScenarioError(
                        f"{source}:{line_number}: type interval must be between 0 "
                        f"and {MAX_TYPE_INTERVAL:g} seconds"
                    )
            actions.append(Action(line_number, kind, fields[1], interval=interval))
            continue
        if kind == "record_start":
            if len(fields) != 1:
                raise ScenarioError(f"{source}:{line_number}: record_start takes no arguments")
            if record_start_line is not None:
                raise ScenarioError(
                    f"{source}:{line_number}: record_start may appear only once "
                    f"(first used on line {record_start_line})"
                )
            record_start_line = line_number
            actions.append(Action(line_number, kind, ""))
            continue
        if kind == "record_stop":
            if len(fields) != 1:
                raise ScenarioError(f"{source}:{line_number}: record_stop takes no arguments")
            if record_start_line is None:
                raise ScenarioError(
                    f"{source}:{line_number}: record_stop requires an earlier record_start"
                )
            if record_stop_line is not None:
                raise ScenarioError(
                    f"{source}:{line_number}: record_stop may appear only once "
                    f"(first used on line {record_stop_line})"
                )
            record_stop_line = line_number
            actions.append(Action(line_number, kind, ""))
            continue
        if kind == "sleep":
            if len(fields) != 2:
                raise ScenarioError(f"{source}:{line_number}: sleep requires one number of seconds")
            try:
                seconds = float(fields[1])
            except ValueError as exc:
                raise ScenarioError(f"{source}:{line_number}: sleep seconds must be a number") from exc
            if not math.isfinite(seconds) or seconds < 0 or seconds > MAX_SLEEP_SECONDS:
                raise ScenarioError(
                    f"{source}:{line_number}: sleep must be between 0 and {MAX_SLEEP_SECONDS:g} seconds"
                )
            actions.append(Action(line_number, kind, seconds))
            continue
        if kind == "key":
            if len(fields) not in {2, 3}:
                raise ScenarioError(f"{source}:{line_number}: key requires NAME and optional COUNT")
            name = normalize_key_name(fields[1])
            if name not in KEY_SEQUENCES:
                raise ScenarioError(f"{source}:{line_number}: unknown key {fields[1]!r}")
            count = 1
            if len(fields) == 3:
                try:
                    count = int(fields[2])
                except ValueError as exc:
                    raise ScenarioError(f"{source}:{line_number}: key count must be an integer") from exc
                if not 1 <= count <= MAX_KEY_COUNT:
                    raise ScenarioError(
                        f"{source}:{line_number}: key count must be between 1 and {MAX_KEY_COUNT}"
                    )
            actions.append(Action(line_number, kind, name, count))
            continue
        raise ScenarioError(f"{source}:{line_number}: unknown action {fields[0]!r}")
    if not actions:
        raise ScenarioError(f"{source}: scenario contains no actions")
    return actions


def read_scenario(path: Path) -> list[Action]:
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeError) as exc:
        raise ScenarioError(f"{path}: could not read UTF-8 scenario: {exc}") from exc
    return parse_scenario_text(text, source=str(path))


def normalize_key_name(name: str) -> str:
    return name.strip().replace("-", "_").casefold().upper()


def normalize_visible_literal(text: str) -> str:
    return " ".join(text.split())


class VisibleText:
    """Incrementally normalize terminal output for stable text matching."""

    def __init__(self, *, limit: int = MAX_VISIBLE_TEXT):
        self._decoder = codecs.getincrementaldecoder("utf-8")("replace")
        self._state = "text"
        self._last_was_space = False
        self._text = ""
        self._search_position = 0
        self._limit = limit

    @property
    def text(self) -> str:
        return self._text

    def feed(self, data: bytes, *, final: bool = False) -> None:
        decoded = self._decoder.decode(data, final=final)
        output: list[str] = []
        for char in decoded:
            if self._state == "text":
                if char == "\x1b":
                    self._state = "escape"
                elif char.isspace():
                    self._append_space(output)
                elif ord(char) < 32 or ord(char) == 127:
                    continue
                else:
                    output.append(char)
                    self._last_was_space = False
                continue
            if self._state == "escape":
                if char == "[":
                    self._state = "csi"
                elif char == "]":
                    self._state = "osc"
                elif " " <= char <= "/":
                    self._state = "escape_intermediate"
                else:
                    self._state = "text"
                continue
            if self._state == "escape_intermediate":
                if "0" <= char <= "~":
                    self._state = "text"
                continue
            if self._state == "csi":
                if "@" <= char <= "~":
                    self._state = "text"
                continue
            if self._state == "osc":
                if char == "\a":
                    self._state = "text"
                elif char == "\x1b":
                    self._state = "osc_escape"
                continue
            if self._state == "osc_escape":
                self._state = "text" if char == "\\" else "osc"
        if output:
            self._text += "".join(output)
            self._trim()

    def _append_space(self, output: list[str]) -> None:
        if not self._last_was_space and (self._text or output):
            output.append(" ")
            self._last_was_space = True

    def _trim(self) -> None:
        overflow = len(self._text) - self._limit
        if overflow <= 0:
            return
        self._text = self._text[overflow:]
        self._search_position = max(0, self._search_position - overflow)

    def consume_match(self, expected: str) -> bool:
        needle = normalize_visible_literal(expected)
        position = self._text.find(needle, self._search_position)
        if position < 0:
            return False
        self._search_position = position + len(needle)
        return True

    def recent(self, limit: int = 2_000) -> str:
        return self._text[-limit:].strip()


def local_now() -> datetime:
    return datetime.now().astimezone()


def _recording_numbers(record_dir: Path, date_text: str) -> list[int]:
    numbers: list[int] = []
    try:
        entries = tuple(record_dir.iterdir())
    except FileNotFoundError:
        return numbers
    except OSError as exc:
        raise PlayKeysError(f"could not inspect recording directory {record_dir}: {exc}") from exc
    for entry in entries:
        match = RECORDING_RE.fullmatch(entry.name)
        if match is not None and match.group("date") == date_text:
            numbers.append(int(match.group("number")))
    return numbers


def reserve_recording(record_dir: Path, *, now: datetime | None = None) -> tuple[Path, IO[str]]:
    try:
        record_dir.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise PlayKeysError(f"could not create recording directory {record_dir}: {exc}") from exc
    date_text = (now or local_now()).strftime("%Y%m%d")
    number = max(_recording_numbers(record_dir, date_text), default=0) + 1
    while True:
        path = record_dir / f"{date_text}_plsqlwks_{number:03d}.json"
        try:
            descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError:
            number += 1
            continue
        except OSError as exc:
            raise PlayKeysError(f"could not reserve recording {path}: {exc}") from exc
        return path, os.fdopen(descriptor, "w", encoding="utf-8", buffering=1)


class AsciicastWriter:
    """Write the asciicast v2 JSON Lines format without an external dependency."""

    def __init__(
        self,
        path: Path,
        stream: IO[str],
        *,
        rows: int,
        cols: int,
        title: str,
        term: str,
        shell: str,
        active: bool = True,
        wall_time: float | None = None,
        monotonic_time: float | None = None,
    ):
        self.path = path
        self._stream = stream
        self._decoder = codecs.getincrementaldecoder("utf-8")("replace")
        self._started = time.monotonic() if monotonic_time is None else monotonic_time
        self._active = active
        self._stopped = False
        self._closed = False
        header = {
            "version": 2,
            "width": cols,
            "height": rows,
            "timestamp": int(time.time() if wall_time is None else wall_time),
            "env": {"SHELL": shell, "TERM": term},
            "title": title,
        }
        self._write_line(header)

    @classmethod
    def create(
        cls,
        record_dir: Path,
        *,
        rows: int,
        cols: int,
        scenario: Path,
        term: str,
        shell: str,
        active: bool = True,
    ) -> AsciicastWriter:
        path, stream = reserve_recording(record_dir)
        return cls(
            path,
            stream,
            rows=rows,
            cols=cols,
            title=f"PLSQLWKS: {scenario.stem}",
            term=term,
            shell=shell,
            active=active,
        )

    @property
    def active(self) -> bool:
        return self._active

    def start(self) -> None:
        if self._active:
            raise PlayKeysError("recording is already active")
        if self._stopped:
            raise PlayKeysError("recording has already stopped")
        self._started = time.monotonic()
        self._active = True

    def stop(self) -> None:
        if not self._active:
            raise PlayKeysError("recording is not active")
        remaining = self._decoder.decode(b"", final=True)
        if remaining:
            self._write_line([self._elapsed(), "o", remaining])
        self._write_line([self._elapsed(), "o", RECORDING_STOP_SEQUENCE])
        self._active = False
        self._stopped = True

    def _elapsed(self) -> float:
        return round(max(0.0, time.monotonic() - self._started), 6)

    def _write_line(self, value: object) -> None:
        self._stream.write(json.dumps(value, ensure_ascii=False, separators=(", ", ": ")) + "\n")
        self._stream.flush()

    def write_output(self, data: bytes) -> None:
        if not self._active:
            return
        text = self._decoder.decode(data)
        if text:
            self._write_line([self._elapsed(), "o", text])

    def write_resize(self, cols: int, rows: int) -> None:
        if not self._active:
            return
        self._write_line([self._elapsed(), "r", f"{cols}x{rows}"])

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        if not self._stopped:
            remaining = self._decoder.decode(b"", final=True)
            if remaining:
                self._write_line([self._elapsed(), "o", remaining])
        self._stream.close()


def _window_size(rows: int, cols: int) -> bytes:
    return struct.pack("HHHH", rows, cols, 0, 0)


class PtySession:
    def __init__(
        self,
        command: Sequence[str],
        *,
        rows: int,
        cols: int,
        quiet: bool,
        recorder: AsciicastWriter | None,
        visible: VisibleText | None = None,
    ):
        if not command:
            raise PlayKeysError("child command must not be empty")
        self.command = tuple(command)
        self.rows = rows
        self.cols = cols
        self.quiet = quiet
        self.recorder = recorder
        self.visible = visible or VisibleText()
        self.pid: int | None = None
        self.master_fd: int | None = None
        self.returncode: int | None = None
        self._selector = selectors.DefaultSelector()
        self._master_open = False

    def start(self) -> None:
        try:
            pid, master_fd = pty.fork()
        except OSError as exc:
            raise PlayKeysError(f"could not allocate a pseudo-terminal: {exc}") from exc
        if pid == 0:
            environment = os.environ.copy()
            environment["TERM"] = effective_terminal_type(environment.get("TERM"))
            environment["LINES"] = str(self.rows)
            environment["COLUMNS"] = str(self.cols)
            try:
                os.execvpe(self.command[0], list(self.command), environment)
            except BaseException as exc:
                message = f"playkeys child exec failed: {exc}\n".encode("utf-8", "replace")
                with contextlib.suppress(OSError):
                    os.write(2, message)
                os._exit(127)
        self.pid = pid
        self.master_fd = master_fd
        self._master_open = True
        try:
            fcntl.ioctl(master_fd, termios.TIOCSWINSZ, _window_size(self.rows, self.cols))
            self._selector.register(master_fd, selectors.EVENT_READ)
        except BaseException:
            self.terminate()
            self.close()
            raise

    def _check_child(self) -> int | None:
        if self.returncode is not None or self.pid is None:
            return self.returncode
        try:
            waited_pid, status = os.waitpid(self.pid, os.WNOHANG)
        except ChildProcessError:
            return self.returncode
        if waited_pid:
            self.returncode = os.waitstatus_to_exitcode(status)
        return self.returncode

    def _close_master(self) -> None:
        if not self._master_open or self.master_fd is None:
            return
        self._master_open = False
        with contextlib.suppress(Exception):
            self._selector.unregister(self.master_fd)
        with contextlib.suppress(OSError):
            os.close(self.master_fd)

    def _handle_output(self, data: bytes) -> None:
        self.visible.feed(data)
        if self.recorder is not None:
            self.recorder.write_output(data)
        if not self.quiet:
            try:
                os.write(sys.stdout.fileno(), data)
            except (AttributeError, OSError):
                sys.stdout.buffer.write(data)
                sys.stdout.buffer.flush()

    def pump(self, timeout: float) -> bool:
        if not self._master_open or self.master_fd is None:
            self._check_child()
            return False
        events = self._selector.select(max(0.0, timeout))
        if not events:
            self._check_child()
            return False
        read_any = False
        for key, _mask in events:
            try:
                data = os.read(key.fd, READ_SIZE)
            except OSError as exc:
                if exc.errno == errno.EIO:
                    data = b""
                else:
                    raise PlayKeysError(f"could not read child terminal: {exc}") from exc
            if not data:
                self._close_master()
                self.visible.feed(b"", final=True)
                self._check_child()
                continue
            read_any = True
            self._handle_output(data)
        self._check_child()
        return read_any

    def pump_until(self, deadline: float) -> None:
        while time.monotonic() < deadline:
            self.pump(min(0.1, max(0.0, deadline - time.monotonic())))
            if self.returncode is not None and not self._master_open:
                return

    def wait_for_text(self, expected: str, timeout: float, *, line_number: int) -> None:
        if self.visible.consume_match(expected):
            return
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            self.pump(min(0.1, max(0.0, deadline - time.monotonic())))
            if self.visible.consume_match(expected):
                return
            if self.returncode is not None and not self._master_open:
                break
        recent = self.visible.recent() or "<no visible output>"
        child = "" if self.returncode is None else f"; child exited {self.returncode}"
        raise PlayKeysError(
            f"scenario line {line_number}: timed out waiting for {expected!r}{child}\n"
            f"recent visible output:\n{recent}"
        )

    def send(self, data: bytes, *, line_number: int) -> None:
        if not data:
            return
        if self.returncode is not None or not self._master_open or self.master_fd is None:
            status = "unknown" if self.returncode is None else str(self.returncode)
            raise PlayKeysError(f"scenario line {line_number}: child exited before input (status {status})")
        view = memoryview(data)
        while view:
            try:
                written = os.write(self.master_fd, view)
            except OSError as exc:
                raise PlayKeysError(f"scenario line {line_number}: could not send input: {exc}") from exc
            view = view[written:]

    def wait_for_exit(self, timeout: float) -> int:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            self.pump(min(0.1, max(0.0, deadline - time.monotonic())))
            if self.returncode is not None:
                self._drain()
                return self.returncode
        raise PlayKeysError(f"child did not exit within {timeout:g} seconds after playback")

    def _drain(self) -> None:
        while self._master_open and self.pump(0):
            pass

    def resize_from_parent(self) -> None:
        if self.master_fd is None or not self._master_open:
            return
        try:
            size = os.get_terminal_size(sys.stdout.fileno())
            fcntl.ioctl(self.master_fd, termios.TIOCSWINSZ, _window_size(size.lines, size.columns))
        except OSError:
            return
        if self.recorder is not None:
            self.recorder.write_resize(size.columns, size.lines)

    def start_recording(self, *, line_number: int) -> None:
        recorder = self.recorder
        if recorder is None:
            return
        if recorder.active:
            raise PlayKeysError(f"scenario line {line_number}: recording is already active")
        if self.master_fd is None or not self._master_open or self.pid is None:
            raise PlayKeysError(f"scenario line {line_number}: child exited before recording started")
        try:
            fcntl.ioctl(
                self.master_fd,
                termios.TIOCSWINSZ,
                _window_size(self.rows + 1, self.cols),
            )
            os.killpg(self.pid, signal.SIGWINCH)
        except OSError as exc:
            raise PlayKeysError(
                f"scenario line {line_number}: could not prepare recording redraw: {exc}"
            ) from exc
        self.pump_until(time.monotonic() + RECORDING_REDRAW_DELAY)
        if self.returncode is not None or not self._master_open:
            raise PlayKeysError(f"scenario line {line_number}: child exited before recording started")
        recorder.start()
        recorder.write_output(b"\x1b[2J\x1b[H")
        try:
            fcntl.ioctl(
                self.master_fd,
                termios.TIOCSWINSZ,
                _window_size(self.rows, self.cols),
            )
            os.killpg(self.pid, signal.SIGWINCH)
        except OSError as exc:
            raise PlayKeysError(
                f"scenario line {line_number}: could not request recording redraw: {exc}"
            ) from exc
        self.pump_until(time.monotonic() + RECORDING_REDRAW_DELAY)

    def stop_recording(self, *, line_number: int) -> None:
        recorder = self.recorder
        if recorder is None:
            return
        if not recorder.active:
            raise PlayKeysError(f"scenario line {line_number}: recording is not active")
        recorder.stop()

    def interact(self) -> int:
        if not sys.stdin.isatty() or not sys.stdout.isatty():
            raise PlayKeysError("--interact requires terminal stdin and stdout")
        if self.returncode is not None:
            return self.returncode
        stdin_fd = sys.stdin.fileno()
        saved_attributes = termios.tcgetattr(stdin_fd)
        previous_resize_handler = signal.getsignal(signal.SIGWINCH)
        selector = selectors.DefaultSelector()

        def resize_handler(_signum: int, _frame: object) -> None:
            self.resize_from_parent()

        try:
            tty.setraw(stdin_fd)
            signal.signal(signal.SIGWINCH, resize_handler)
            selector.register(stdin_fd, selectors.EVENT_READ)
            if self.master_fd is not None and self._master_open:
                selector.register(self.master_fd, selectors.EVENT_READ)
            self.resize_from_parent()
            while self.returncode is None:
                for key, _mask in selector.select(0.1):
                    if key.fd == stdin_fd:
                        data = os.read(stdin_fd, READ_SIZE)
                        if data and self.master_fd is not None and self._master_open:
                            os.write(self.master_fd, data)
                    else:
                        self.pump(0)
                self._check_child()
            self._drain()
            return self.returncode
        finally:
            selector.close()
            signal.signal(signal.SIGWINCH, previous_resize_handler)
            termios.tcsetattr(stdin_fd, termios.TCSADRAIN, saved_attributes)

    def terminate(self) -> None:
        if self.pid is None or self._check_child() is not None:
            return
        with contextlib.suppress(ProcessLookupError):
            os.killpg(self.pid, signal.SIGTERM)
        deadline = time.monotonic() + 1.0
        while time.monotonic() < deadline and self._check_child() is None:
            self.pump(0.05)
        if self._check_child() is None:
            with contextlib.suppress(ProcessLookupError):
                os.killpg(self.pid, signal.SIGKILL)
            with contextlib.suppress(ChildProcessError):
                _pid, status = os.waitpid(self.pid, 0)
                self.returncode = os.waitstatus_to_exitcode(status)

    def close(self) -> None:
        self._close_master()
        self._selector.close()


def play_actions(session: PtySession, actions: Sequence[Action], *, timeout: float) -> None:
    for action in actions:
        if action.kind == "wait":
            assert isinstance(action.argument, str)
            session.wait_for_text(action.argument, timeout, line_number=action.line_number)
        elif action.kind == "text":
            assert isinstance(action.argument, str)
            session.send(action.argument.encode("utf-8"), line_number=action.line_number)
        elif action.kind == "type":
            assert isinstance(action.argument, str)
            for character in action.argument:
                session.send(character.encode("utf-8"), line_number=action.line_number)
                session.pump_until(time.monotonic() + action.interval)
        elif action.kind == "record_start":
            session.start_recording(line_number=action.line_number)
        elif action.kind == "record_stop":
            session.stop_recording(line_number=action.line_number)
        elif action.kind == "key":
            assert isinstance(action.argument, str)
            session.send(KEY_SEQUENCES[action.argument] * action.count, line_number=action.line_number)
        elif action.kind == "sleep":
            assert isinstance(action.argument, float)
            session.pump_until(time.monotonic() + action.argument)
        else:
            raise AssertionError(f"unsupported parsed action: {action.kind}")


def _child_command(command: Sequence[str]) -> list[str]:
    result = list(command)
    if result and result[0] == "--":
        result.pop(0)
    return result or [sys.executable, "-m", "plsqlwks"]


def run(args: argparse.Namespace) -> int:
    actions = read_scenario(args.scenario)
    gated_recording = any(action.kind == "record_start" for action in actions)
    if args.interact and (not sys.stdin.isatty() or not sys.stdout.isatty()):
        raise PlayKeysError("--interact requires terminal stdin and stdout")
    command = _child_command(args.command)
    term = effective_terminal_type(os.environ.get("TERM"))
    shell = os.environ.get("SHELL") or ""
    recorder = (
        AsciicastWriter.create(
            VIDEOS_DIR,
            rows=args.rows,
            cols=args.cols,
            scenario=args.scenario,
            term=term,
            shell=shell,
            active=not gated_recording,
        )
        if args.record
        else None
    )
    if recorder is not None:
        print(f"playkeys: recording {recorder.path}", file=sys.stderr)
    session = PtySession(
        command,
        rows=args.rows,
        cols=args.cols,
        quiet=args.quiet,
        recorder=recorder,
    )
    try:
        session.start()
        play_actions(session, actions, timeout=args.timeout)
        if args.interact:
            return session.interact()
        returncode = session.wait_for_exit(args.exit_timeout)
        if returncode != args.expect_exit:
            raise PlayKeysError(f"child exited {returncode}; expected {args.expect_exit}")
        return 0
    except BaseException:
        session.terminate()
        raise
    finally:
        session.close()
        if recorder is not None:
            recorder.close()
            print(f"playkeys: saved recording {recorder.path}", file=sys.stderr)


def main(argv: Sequence[str] | None = None) -> int:
    args = create_parser().parse_args(argv)
    try:
        return run(args)
    except KeyboardInterrupt:
        print("playkeys: interrupted", file=sys.stderr)
        return 130
    except PlayKeysError as exc:
        print(f"playkeys: {exc}", file=sys.stderr)
        return 1 if not isinstance(exc, ScenarioError) else 2
    except OSError as exc:
        print(f"playkeys: operating-system error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
