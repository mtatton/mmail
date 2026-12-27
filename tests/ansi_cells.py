"""VT screen capture retaining background colors, including painted spaces."""
import re
import unicodedata

CSI = re.compile(r'\x1b\[([0-9;?]*)([ -/]*)([@-~])')


def capture(data, rows, columns):
    fg, bg, flags = 7, 0, 0
    x = y = top = 0
    bottom = rows-1
    def blank(): return [(' ', fg, bg, flags)] * columns
    grid = [blank() for _ in range(rows)]
    def scroll(up=True):
        if up: del grid[top]; grid.insert(bottom, blank())
        else: del grid[bottom]; grid.insert(top, blank())
    text = bytes(data).decode('utf-8', errors='replace')
    p = 0
    while p < len(text):
        c = text[p]
        if c == '\x1b':
            match = CSI.match(text, p)
            if match:
                raw, _, cmd = match.groups()
                v = [int(n) if n else 0 for n in raw.lstrip('?').split(';')]
                n = v[0] or 1
                if cmd in 'Hf': y = min(rows-1, n-1); x = min(columns-1, (v[1] or 1)-1 if len(v)>1 else 0)
                elif cmd == 'G': x = min(columns-1, n-1)
                elif cmd == 'd': y = min(rows-1, n-1)
                elif cmd == 'A': y = max(0, y-n)
                elif cmd == 'B': y = min(rows-1, y+n)
                elif cmd == 'C': x = min(columns-1, x+n)
                elif cmd == 'D': x = max(0, x-n)
                elif cmd == 'm':
                    i = 0
                    while i < len(v):
                        a = v[i]
                        if a == 0: fg, bg, flags = 7, 0, 0
                        elif a == 1: flags |= 1
                        elif a == 2: flags |= 2
                        elif a == 5: flags |= 4
                        elif a == 7: flags |= 8
                        elif a == 22: flags &= ~3
                        elif a == 25: flags &= ~4
                        elif a == 27: flags &= ~8
                        elif 30 <= a <= 37: fg = a-30
                        elif 40 <= a <= 47: bg = a-40
                        elif 90 <= a <= 97: fg = a-90+8
                        elif 100 <= a <= 107: bg = a-100+8
                        elif a == 39: fg = 7
                        elif a == 49: bg = 0
                        elif a in (38, 48) and i+2 < len(v) and v[i+1] == 5:
                            if a == 38: fg = v[i+2]
                            else: bg = v[i+2]
                            i += 2
                        i += 1
                elif cmd == 'J':
                    if v[0] in (2, 3): grid = [blank() for _ in range(rows)]
                    else:
                        grid[y][x:] = blank()[x:]
                        for j in range(y+1, rows): grid[j] = blank()
                elif cmd == 'K':
                    a, b = (0, columns) if v[0]==2 else (0, x+1) if v[0]==1 else (x, columns)
                    grid[y][a:b] = blank()[a:b]
                elif cmd == 'X': grid[y][x:min(columns, x+n)] = blank()[x:min(columns, x+n)]
                elif cmd in 'P@':
                    count = min(n, columns-x)
                    if cmd == 'P': del grid[y][x:x+count]; grid[y].extend(blank()[:count])
                    else: grid[y][x:x] = blank()[:count]; del grid[y][columns:]
                elif cmd in 'LM' and top <= y <= bottom:
                    for _ in range(min(n, bottom-y+1)):
                        if cmd == 'L': del grid[bottom]; grid.insert(y, blank())
                        else: del grid[y]; grid.insert(bottom, blank())
                elif cmd == 'r': top = n-1; bottom = (v[1] or rows)-1 if len(v)>1 else rows-1; x = y = 0
                elif cmd in 'ST':
                    for _ in range(min(n, bottom-top+1)): scroll(cmd == 'S')
                elif cmd == 'h' and raw == '?1049': grid = [blank() for _ in range(rows)]; x = y = 0
                p = match.end(); continue
            if p+1 < len(text) and text[p+1] == ']':
                end = text.find('\a', p+2); p = len(text) if end<0 else end+1; continue
            if p+1 < len(text) and text[p+1] == 'M':
                if y == top: scroll(False)
                else: y = max(0, y-1)
                p += 2; continue
            p += 3 if p+1<len(text) and text[p+1] in '()' else 2
            continue
        p += 1
        if c == '\r': x = 0
        elif c == '\n':
            if y == bottom: scroll()
            else: y = min(rows-1, y+1)
        elif c == '\b': x = max(0, x-1)
        elif c >= ' ':
            if unicodedata.combining(c) or c in ('\ufe0f', '\u200d'):
                if x: g, f, b, a = grid[y][x-1]; grid[y][x-1] = (g+c, f, b, a)
                continue
            width = 2 if unicodedata.east_asian_width(c) in 'WF' else 1
            if x+width > columns: x = 0; y = min(rows-1, y+1)
            grid[y][x] = (c, fg, bg, flags)
            if width == 2: grid[y][x+1] = ('', fg, bg, flags)
            x += width
            # Ncurses avoids the lower-right terminal cell; pending wrap does
            # not advance a row until another printable character arrives.
    return grid


def effective(cell):
    glyph, fg, bg, flags = cell
    if flags & 1 and fg < 8: fg += 8
    if flags & 8: fg, bg = bg, fg
    return glyph, fg, bg, flags & 6
