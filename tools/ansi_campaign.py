#!/usr/bin/env python3
"""BBS_ADS ANSI acceptance, using isolated copies and actual cell/color captures."""
from pathlib import Path
import argparse
import ast
import collections
import hashlib
import html
import json
import os
import re
import subprocess
import sys
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT/'tests')]
from terminal_fixture import prepare
from terminal_driver import Terminal
from ansi_cells import capture, effective
from tools.infoline_campaign import records

OUT = ROOT/'build/validation/ansi-release'
CASES = (38102, 38106, 38122, 38248, 38298, 41734, 38103)
F4, CTRL_U, CTRL_X = b'\x1bOS', b'\x15', b'\x18'
COLORS = ('#000000','#aa0000','#00aa00','#aa5500','#0000aa','#aa00aa','#00aaaa','#aaaaaa',
          '#555555','#ff5555','#55ff55','#ffff55','#5555ff','#ff55ff','#55ffff','#ffffff')

def save(path, data): path.write_text(json.dumps(data, indent=2, ensure_ascii=False)+'\n')
def sha(path): return hashlib.sha256(path.read_bytes()).hexdigest()
def ads():
    with zipfile.ZipFile(ROOT/'INFOLINE.qwk') as z: data=z.read('messages.dat')
    return [r for r in records(data) if r['conference']==107]

def decoded(record):
    body=record['body'].replace(b'\r\n',b'\n').replace(b'\r',b'\n').replace(b'\xe3',b'\n').replace(b'\0',b' ').rstrip(b' \n\r\t')
    # QWKE extended headers belong to the reader header, not the art canvas.
    lines=body.split(b'\n');start=0
    while start<len(lines) and lines[start].partition(b':')[0].lower() in (b'subject',b'from',b'to'):
        start+=1
    if start:
        while start<len(lines) and not lines[start]:start+=1
    return b'\n'.join(lines[start:])

def inventory():
    folder=OUT/'samples';folder.mkdir(parents=True,exist_ok=True)
    entries=[];seen=set();ansi_count=0
    for r in ads():
        if b'\x1b' not in r['body']: continue
        ansi_count+=1;digest=hashlib.sha256(r['body']).hexdigest()
        if digest in seen:continue
        seen.add(digest);number=r['number'];body=decoded(r)
        (folder/f'{number}.ans').write_bytes(body)
        commands=collections.Counter(x[-1:].decode() for x in re.findall(rb'\x1b\[[0-?]*[ -/]*[@-~]',r['body']))
        entries.append(dict(number=number,subject=r['header'][71:96].decode('cp437').strip(),
                            sha256=digest,commands=dict(commands),bytes=len(body)))
    reference=Path('/home/unu/dev/pyans/ans.py')
    result=dict(packet_sha256=sha(ROOT/'INFOLINE.qwk'),conference=107,messages=len(ads()),
                ansi_messages=ansi_count,distinct=len(entries),entries=entries,
                pyans_sha256=sha(reference) if reference.exists() else None)
    save(OUT/'inventory.json',result)
    print('INVENTORY',result['messages'],ansi_count,len(entries),flush=True)
    return result

def document(number, binary=None):
    binary=binary or OUT/'ans-test'
    result=subprocess.run([str(binary),str(OUT/f'samples/{number}.ans')],capture_output=True,text=True,
                          env={**os.environ,'ASAN_OPTIONS':'detect_leaks=0','UBSAN_OPTIONS':'halt_on_error=1'})
    if result.returncode:raise AssertionError((number,result.returncode,result.stderr[:2000]))
    lines=result.stdout.splitlines();width,height,truncated=map(int,lines[0].split('\t'))
    grid=[[(' ',7,0,0) for _ in range(width)] for _ in range(height)]
    for line in lines[1:]:
        y,x,fg,bg,flags,glyph=line.split('\t');grid[int(y)][int(x)]=(bytes.fromhex(glyph).decode(),int(fg),int(bg),int(flags))
    return grid, result.stdout

def pyans_reference():
    reference=Path('/home/unu/dev/pyans/ans.py')
    if not reference.exists():raise RuntimeError('pyans reference required for this campaign')
    tree=ast.parse(reference.read_text())
    names={'cmatu','clrs','max_colors','curs_col','get_col','init_cur_clr','render_ans'}
    nodes=[n for n in tree.body if (isinstance(n,ast.FunctionDef) and n.name in names) or
           (isinstance(n,ast.Assign) and any(isinstance(t,ast.Name) and t.id in names for t in n.targets))]
    class Curses:
        COLOR_BLACK=0;COLOR_RED=1;COLOR_GREEN=2;COLOR_YELLOW=3;COLOR_BLUE=4;COLOR_MAGENTA=5;COLOR_CYAN=6;COLOR_WHITE=7
        A_BOLD=1<<20;A_DIM=1<<21
        def __init__(self):self.pairs={}
        def init_pair(self,n,fg,bg):self.pairs[n]=(fg,bg)
        def color_pair(self,n):return n
    ns={'curses':Curses()};exec(compile(ast.Module(body=nodes,type_ignores=[]),str(reference),'exec'),ns)
    return ns

def module():
    info=json.loads((OUT/'inventory.json').read_text());reference=pyans_reference();results=[]
    class Pad:
        def __init__(self):self.cells={}
        def addstr(self,y,x,glyph,style):
            if not(0<=x<80 and 0<=y<10000):raise AssertionError((y,x))
            self.cells[y,x]=(glyph,style)
    comparisons=0;compared_cells=0
    for entry in info['entries']:
        number=entry['number'];grid,dump=document(number)
        # Pyans has no default cursor parameters or vertical movement. Compare
        # its regular 8-color SGR/right-move subset, correcting its wrap-at-LF
        # bug by excluding records with full-width printed lines.
        if set(entry['commands']) <= {'m','C'}:
            body=(OUT/f'samples/{number}.ans').read_bytes()
            pad=Pad();reference['render_ans'](pad,body,80,10000)
            def expand(match):
                return b' '*int(match[1] or b'1') if match[2]==b'C' else b''
            plain=re.sub(rb'\x1b\[([0-9;]*)([mC])',expand,body)
            reasons=[]
            if any(len(line)>=80 for line in plain.split(b'\n')):reasons.append('pyans immediate-wrap/right-margin behavior')
            if re.search(rb'\x1b\[(?:[0-9]*;)*10[0-7](?:;[0-9]*)*m',body):reasons.append('pyans loses bright background colors')
            if any(c in body for c in (b'\t',b'\x1a')):reasons.append('pyans prints terminal control bytes as glyphs')
            if re.search(rb'\x1b\[[0-?]*[ -/]*(?:\n|$)',body):reasons.append('pyans retains incomplete parameters across broken physical lines')
            if re.search(rb'\x1b\[(?:[0-9]*;)*5(?:;[0-9]*)*m',body):reasons.append('pyans does not implement SGR blink')
            # Exact cell positions, printable glyphs and common palette styles.
            common=True;observed=[]
            for (y,x),(glyph,style) in pad.cells.items():
                if ord(glyph)<32 or ord(glyph)==127: continue
                if y>=len(grid):common=False;break
                fg,bg=reference['curses'].pairs[style & ((1<<20)-1)]
                flags=(1 if style&reference['curses'].A_BOLD else 0)|(2 if style&reference['curses'].A_DIM else 0)
                expected=effective((glyph,fg,bg,flags));actual=effective(grid[y][x])
                if expected!=actual:common=False;break
                observed.append((y,x))
            # Some pyans-supported records also rely on corrected bright
            # background semantics or exact-column wrap behavior. Report these
            # explicitly rather than blessing pyans's output for those cases.
            if not reasons:assert common,(number,'unexplained pyans difference',y,x,expected,actual)
            results.append(dict(number=number,rows=len(grid),pyans_equal=common,common_cells=len(observed),pyans_exclusions=reasons,
                                cell_sha256=hashlib.sha256(dump.encode()).hexdigest()))
            if common:comparisons+=1;compared_cells+=len(observed)
        else:results.append(dict(number=number,rows=len(grid),cell_sha256=hashlib.sha256(dump.encode()).hexdigest()))
        if number in CASES:(OUT/f'samples/{number}.cells').write_text(dump)
    assert comparisons>0
    result=dict(rendered=len(results),pyans_equal=comparisons,pyans_compared_cells=compared_cells,results=results)
    save(OUT/'module.json',result);print('MODULE',result['rendered'],'PYANS_EQUAL',comparisons,'CELLS',compared_cells,flush=True)

def fixture(folder, messages, windows=False):
    packet=prepare(folder,windows=windows,conferences=(107,))
    with zipfile.ZipFile(packet) as z:members={n:z.read(n) for n in z.namelist()}
    members['control.dat']=members['control.dat'].replace(b'Conference 107',b'BBS_ADS')
    members['messages.dat']=b' '*128+b''.join(r['header']+r['body'] for r in messages)
    with zipfile.ZipFile(packet,'w',zipfile.ZIP_DEFLATED) as z:
        for n,b in members.items():z.writestr(n,b)
    config=folder/('mmail.rc' if windows else '.mmailrc')
    config.write_text(config.read_text().replace('Charset: Latin-1','Charset: CP437')+
                      'ClockMode: Off\nUseLynxNav: No\nLetterSort: Number\n')
    return packet

def svg(path,grid):
    out=[f'<svg xmlns="http://www.w3.org/2000/svg" width="{len(grid[0])*9}" height="{len(grid)*18}" viewBox="0 0 {len(grid[0])*9} {len(grid)*18}">',
         '<style>text{font:15px monospace;white-space:pre}</style>']
    for y,row in enumerate(grid):
        for x,cell in enumerate(row):
            g,f,b,_=effective(cell)
            out.append(f'<rect x="{x*9}" y="{y*18}" width="9" height="18" fill="{COLORS[b%16]}"/>')
            if g.strip():out.append(f'<text x="{x*9}" y="{y*18+14}" fill="{COLORS[f%16]}">{html.escape(g)}</text>')
    path.write_text('\n'.join(out+['</svg>']))

def linux(binary):
    original=sha(ROOT/'INFOLINE.qwk');by_number={r['number']:r for r in ads()};checks=0;results=[]
    screenshots=OUT/'screens';screenshots.mkdir(exist_ok=True)
    for number in CASES:
        for width in (60,80,100,120):
            root=OUT/f'linux-{number}-{width}';packet=fixture(root,[by_number[number]])
            t=Terminal(binary,root,packet)
            try:
                t.read(.5);t.resize(25,width);t.send(b'\r',.07);t.send(b'\r',.12)
                screen=t.screen();assert 'Subj:' in screen,(number,width,screen)
                if number!=38103:
                    assert 'F4 ANSI:ON' in screen,(number,width,screen)
                    expected,_=document(number);actual=capture(t.output,25,width)
                    differences=[]
                    for y,row in enumerate(expected[:18]):
                        for x,cell in enumerate(row[:width]):
                            if effective(actual[y+6][x])!=effective(cell):differences.append((y,x,cell,actual[y+6][x]))
                    (root/'initial.pty').write_bytes(t.output)
                    save(root/'differences.json',differences)
                    assert not differences,(number,width,differences[:8])
                    checks+=min(18,len(expected))*min(width,80)
                    if width==100:svg(screenshots/f'{number}.svg',actual)
                    if number==38248:
                        t.send(b'\x1bOF',.1)
                        end=capture(t.output,25,width)
                        start=max(0,len(expected)-18)
                        for y,row in enumerate(expected[start:]):
                            for x,cell in enumerate(row[:width]):
                                assert effective(end[y+6][x])==effective(cell),(number,width,'last-page',y,x,cell,end[y+6][x])
                        t.send(b'\x1bOH',.1)
                    t.send(F4,.1);assert 'F4 ANSI:OFF' in t.screen()
                    plain=t.screen().splitlines()[1:]
                    t.send(F4,.1);rendered=t.screen().splitlines()[1:]
                    for cycle in range(20 if number==38102 else 2):
                        t.output.extend(b'\x1b[11;52HSTALE_GLYPHS')
                        t.send(F4,.06);assert t.screen().splitlines()[1:]==plain,(number,width,'plain',cycle)
                        t.send(F4,.06);assert t.screen().splitlines()[1:]==rendered,(number,width,'rendered',cycle)
                    if width==60:
                        for _ in range(20):t.send(b']',.01)
                        t.send(b'['*20,.07);assert t.screen().splitlines()[1:]==rendered
                    t.send(CTRL_U,.08);unicode_frame=t.screen().splitlines()[1:]
                    for _ in range(20 if number==38102 else 2):
                        t.send(CTRL_U,.04);assert t.screen().splitlines()[1:]==rendered
                        t.send(CTRL_U,.04);assert t.screen().splitlines()[1:]==unicode_frame
                    t.send(CTRL_U,.06);t.send(b'v',.1);assert 'ANSI View' in t.screen()
                    viewer=capture(t.output,25,width)
                    for y,row in enumerate(expected[:23]):
                        for x,cell in enumerate(row[:width]):
                            assert effective(viewer[y+1][x])==effective(cell),(number,width,'V',y,x,viewer[y+1][x],cell)
                    t.send(b'q',.1)
                else:assert 'F4 ANSI:ON' not in screen
                active=t.attributes();t.send(CTRL_X,.1);t.process.wait(timeout=8)
                assert t.process.returncode==0 and t.attributes()==t.initial_attributes,(number,width,'terminal')
                assert sha(ROOT/'INFOLINE.qwk')==original
                results.append(dict(number=number,width=width,passed=True))
                print('PASS: BBS_ADS',number,width,flush=True)
            finally:t.close()
    result=dict(binary=str(binary),binary_sha256=sha(binary),cases=results,cell_assertions=checks,original_packet_unchanged=True)
    save(OUT/'linux.json',result)

def windows_prepare():
    by_number={r['number']:r for r in ads()}
    root=ROOT/'build/windows/ansi-release';root.mkdir(parents=True,exist_ok=True)
    # Preserve this order, matching next-message traversal by message number.
    cases=sorted(CASES)
    fixture(root,[by_number[n] for n in cases],windows=True)
    for n in cases:
        if n!=38103:
            if not (OUT/f'samples/{n}.ans').exists():(OUT/f'samples/{n}.ans').write_bytes(decoded(by_number[n]))
            _,dump=document(n);(root/f'{n}.cells').write_text(dump)
            utf8=subprocess.run([str(OUT/'ans-test'),str(OUT/f'samples/{n}.ans'),'utf8','80','1'],check=True,capture_output=True,text=True,
                                env={**os.environ,'ASAN_OPTIONS':'detect_leaks=0'})
            (root/f'{n}.utf8.cells').write_text(utf8.stdout)
    (root/'cases.txt').write_text('\n'.join(map(str,cases))+'\n')
    print('WINDOWS_FIXTURE',root)

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('phase',choices=('inventory','module','linux','windows-prepare'))
    parser.add_argument('--binary',type=Path,default=ROOT/'mm');args=parser.parse_args()
    OUT.mkdir(parents=True,exist_ok=True)
    if args.phase=='inventory':inventory()
    elif args.phase=='module':module()
    elif args.phase=='linux':linux(args.binary.resolve())
    else:windows_prepare()
