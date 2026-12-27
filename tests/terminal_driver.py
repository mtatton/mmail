"""Small stdlib-only PTY driver for the real Linux application."""
import fcntl
import os
import pty
import select
import signal
import struct
import subprocess
import termios
import time
import re
import unicodedata

CSI = re.compile(r"\x1b\[([0-9;?]*)([ -/]*)([@-~])")


class Terminal:
    def __init__(self, binary, root, packet):
        self.master, slave = pty.openpty()
        self.rows, self.columns = 25, 100
        fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", 25, 100, 0, 0))
        self.initial_attributes = termios.tcgetattr(slave)
        self.process = subprocess.Popen([str(binary), str(packet)], stdin=slave, stdout=slave, stderr=slave,
                                        cwd=root, env={**os.environ, "MMAIL": str(root), "TERM": "xterm-256color", "LC_ALL": "C.UTF-8"})
        os.close(slave)
        self.output = bytearray()

    def resize(self, rows, columns):
        self.rows, self.columns = rows, columns
        fcntl.ioctl(self.master, termios.TIOCSWINSZ, struct.pack("HHHH", rows, columns, 0, 0))
        os.kill(self.process.pid, signal.SIGWINCH)
        return self.read(.4)

    def attributes(self):
        return termios.tcgetattr(self.master)

    def read(self, duration=0.25):
        end = time.monotonic() + duration
        data = bytearray()
        while time.monotonic() < end:
            if select.select([self.master], [], [], max(0, end-time.monotonic()))[0]:
                try:
                    chunk = os.read(self.master, 65536)
                except OSError:
                    break
                if not chunk:
                    break
                data.extend(chunk)
        self.output.extend(data)
        return bytes(data)

    def send(self, data, duration=0.25):
        os.write(self.master, data)
        return self.read(duration)

    def close(self):
        if self.master is None:
            return
        if self.process.poll() is None:
            self.process.terminate()
            try:
                self.process.wait(timeout=3)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait()
        os.close(self.master)
        self.master = None

    def screen(self):
        """Interpret the VT cursor/erase operations used by ncurses for assertions."""
        rows, cols = self.rows, self.columns
        grid = [[" "] * cols for _ in range(rows)]
        y = x = 0
        top, bottom = 0, rows-1
        data = bytes(self.output).decode("utf-8", errors="replace")
        i = 0
        while i < len(data):
            c = data[i]
            if c == "\x1b":
                match = CSI.match(data, i)
                if match:
                    raw, _, command = match.groups()
                    values = [int(v) if v else 0 for v in raw.lstrip("?").split(";")]
                    n = values[0] or 1
                    if command in "Hf":
                        y = min(rows-1, n-1); x = min(cols-1, (values[1] or 1)-1 if len(values)>1 else 0)
                    elif command == "G": x = min(cols-1,n-1)
                    elif command == "d": y = min(rows-1,n-1)
                    elif command == "A": y = max(0,y-n)
                    elif command == "B": y = min(rows-1,y+n)
                    elif command == "C": x = min(cols-1,x+n)
                    elif command == "D": x = max(0,x-n)
                    elif command == "J":
                        if values[0] in (2,3): grid = [[" "]*cols for _ in range(rows)]
                        else:
                            grid[y][x:] = [" "]*(cols-x)
                            for line in range(y+1,rows): grid[line] = [" "]*cols
                    elif command == "K":
                        a,b = (0,cols) if values[0]==2 else (0,x+1) if values[0]==1 else (x,cols)
                        grid[y][a:b] = [" "]*(b-a)
                    elif command == "X": grid[y][x:min(cols,x+n)] = [" "]*min(n,cols-x)
                    elif command == "P":
                        count=min(n,cols-x)
                        del grid[y][x:x+count]; grid[y].extend([" "]*count)
                    elif command == "@":
                        count=min(n,cols-x)
                        grid[y][x:x]=[" "]*count; del grid[y][cols:]
                    elif command in "LM" and top <= y <= bottom:
                        for _ in range(min(n,bottom-y+1)):
                            if command == "L":
                                del grid[bottom]; grid.insert(y,[" "]*cols)
                            else:
                                del grid[y]; grid.insert(bottom,[" "]*cols)
                    elif command == "r":
                        top=n-1; bottom=(values[1] or rows)-1 if len(values)>1 else rows-1
                        y=x=0
                    elif command in "ST":
                        for _ in range(min(n,bottom-top+1)):
                            if command == "S":
                                del grid[top]; grid.insert(bottom,[" "]*cols)
                            else:
                                del grid[bottom]; grid.insert(top,[" "]*cols)
                    elif command == "h" and raw == "?1049":
                        grid = [[" "]*cols for _ in range(rows)]; y=x=0
                    i += len(match.group()); continue
                if i+1<len(data) and data[i+1]=="]":
                    end=data.find("\x07",i+2); i=len(data) if end<0 else end+1; continue
                if i+1<len(data) and data[i+1]=="M":
                    if y == top:
                        del grid[bottom]; grid.insert(top,[" "]*cols)
                    else: y=max(0,y-1)
                    i += 2; continue
                i += 3 if i+1<len(data) and data[i+1] in "()" else 2
                continue
            i += 1
            if c == "\r": x=0
            elif c == "\n":
                if y == bottom:
                    del grid[top]; grid.insert(bottom,[" "]*cols)
                else: y=min(rows-1,y+1)
            elif c == "\b": x=max(0,x-1)
            elif c >= " ":
                if unicodedata.combining(c):
                    if x: grid[y][x-1] += c
                    continue
                size = 2 if unicodedata.east_asian_width(c) in "WF" else 1
                if x+size>cols: x=0; y=min(rows-1,y+1)
                grid[y][x]=c
                if size==2: grid[y][x+1]=""
                x += size
                if x==cols: x=0; y=min(rows-1,y+1)
        return "\n".join("".join(line) for line in grid)
