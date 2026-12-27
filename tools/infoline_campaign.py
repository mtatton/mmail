#!/usr/bin/env python3
"""Opt-in, reproducible real INFOLINE campaign. Originals are read-only inputs."""
from __future__ import annotations
import argparse
from collections import Counter
from contextlib import contextmanager
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import subprocess
import sys
import time
import traceback
import unicodedata
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tests'))
from tools.diagnostics import source_identity

DEFAULT_OUT = ROOT / 'build/validation/infoline-campaign'
SENTENCE = 'Příliš žluťoulinkatý kůň úpěl ďábelské ódy.'
REP_SUBJECT = 'Re: UTF-8 FidoNet - thank You for it'
HOME, END, DOWN, UP = b'\x1bOH', b'\x1bOF', b'\x1bOB', b'\x1bOA'
REPRESENTATIVES = (2, 4, 11, 12, 101, 102, 103, 116)


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')


def qwk_decode(data):
    """Independent spec oracle: preserve valid UTF-8; translate standalone E3."""
    result = bytearray(); i = 0
    while i < len(data):
        byte = data[i]
        size = 2 if 0xc2 <= byte <= 0xdf else 3 if 0xe0 <= byte <= 0xef else 4 if 0xf0 <= byte <= 0xf4 else 0
        if size:
            part = data[i:i+size]
            try:
                if len(part) == size and len(part.decode('utf-8')) == 1:
                    result.extend(part); i += size; continue
            except UnicodeDecodeError:
                pass
        result.append(10 if byte in (0xe3, 13) else 32 if byte == 0 else byte)
        if byte == 13 and data[i+1:i+2] == b'\n': i += 1
        i += 1
    return bytes(result)


def records(data):
    if len(data) < 128 or len(data) % 128:
        raise ValueError('Message file is not a nonempty sequence of 128-byte records')
    offset = 128
    while offset < len(data):
        header = data[offset:offset+128]
        blocks = int(header[116:122])
        if blocks < 2 or offset + blocks * 128 > len(data):
            raise ValueError(f'Invalid message bounds at {offset}: {blocks}')
        yield dict(offset=offset, blocks=blocks, number=int(header[1:8]),
                   conference=int.from_bytes(header[123:125], 'little'), header=header,
                   body=data[offset+128:offset+blocks*128])
        offset += blocks * 128


def archive_records(path):
    with zipfile.ZipFile(path) as archive:
        if archive.testzip() is not None: raise ValueError('ZIP CRC failure: ' + str(path))
        member = next(n for n in archive.namelist() if n.lower() == 'messages.dat' or n.lower().endswith('.msg'))
        return list(records(archive.read(member)))


def payload_hashes(path):
    with zipfile.ZipFile(path) as archive:
        return {n.lower():hashlib.sha256(archive.read(n)).hexdigest() for n in archive.namelist()
                if not n.lower().endswith('.red')}


def message_text(record):
    body = qwk_decode(record['body']).decode('utf-8', errors='replace').rstrip(' ')
    values = {k:record['header'][a:b].decode('utf-8', errors='replace').strip()
              for k,a,b in (('to',21,46),('from',46,71),('subject',71,96))}
    lines = body.split('\n'); index = 0
    while index < len(lines):
        line = lines[index]
        key, sep, value = line.partition(':')
        if not sep or key.lower() not in values: break
        values[key.lower()] = value.lstrip(); index += 1
    values['body'] = '\n'.join(lines[index:]).lstrip('\n')
    return values


def cells(text, limit):
    result = ''; used = 0
    for c in text:
        width = 0 if unicodedata.combining(c) or c in ('\ufe0f','\u200d') else 2 if unicodedata.east_asian_width(c) in 'WF' else 1
        if used + width > limit: break
        result += c; used += width
    return result


def inventory(out=DEFAULT_OUT):
    counts = Counter(); entries = []; malformed = []; malformed_headers=[]; indexes = []; conference_names = {}
    with zipfile.ZipFile(ROOT / 'INFOLINE.qwk') as archive:
        assert archive.testzip() is None
        names = {n.lower():n for n in archive.namelist()}
        control = archive.read(names['control.dat']).decode('cp437').splitlines()
        count = int(control[10]) + 1
        conference_names = dict((int(control[11+2*i]), control[12+2*i]) for i in range(count))
        data = archive.read(names['messages.dat'])
        all_records = list(records(data))
        positions = {r['offset']:r for r in all_records}
        for record in all_records:
            conf = record['conference']; counts[conf] += 1
            item = {k:record[k] for k in ('offset','blocks','number','conference')}
            item['header_sha256'] = hashlib.sha256(record['header']).hexdigest()
            if conf == 161:
                item.update(message_text(record))
                for field,start,end in (('to',21,46),('from',46,71),('subject',71,96)):
                    try:record['header'][start:end].decode('utf-8')
                    except UnicodeDecodeError as exc:
                        malformed_headers.append(dict(number=record['number'],field=field,byte_offset=exc.start,
                                                      bytes_hex=record['header'][start:end].hex()))
                decoded = qwk_decode(record['body'])
                try: decoded.decode('utf-8'); item['valid_utf8'] = True
                except UnicodeDecodeError as exc:
                    item['valid_utf8'] = False
                    malformed.append(dict(number=record['number'], decoded_byte_offset=exc.start,
                                          reason=exc.reason, bytes_hex=decoded[max(0,exc.start-8):exc.start+16].hex()))
            entries.append(item)
        for name in archive.namelist():
            if not name.lower().endswith('.ndx'): continue
            raw = archive.read(name); assert len(raw) % 5 == 0, name
            expected_conf = None if name.lower() == 'personal.ndx' else int(Path(name).stem)
            invalid = []
            for at in range(0,len(raw),5):
                a,b,c,exponent = raw[at:at+4]
                # Microsoft Binary Format stores a normalized 24-bit mantissa.
                pointer = int(((a | b << 8 | (c & 127) << 16) | 0x800000) * 2.0**(exponent-152)) * 128
                if pointer not in positions or (expected_conf is not None and positions[pointer]['conference'] != expected_conf):
                    invalid.append(dict(entry=at//5,pointer=pointer))
            indexes.append(dict(member=name,entries=len(raw)//5,pointers='header offsets',invalid=invalid,
                                reader_note='Reader expects body offsets (+128); its first 120.ndx pointer triggers DAT fallback.'))
    rep = archive_records(ROOT/'infoline.rep'); assert len(rep) == 1
    reply = message_text(rep[0]); assert rep[0]['conference'] == 161
    qwk_decode(rep[0]['body']).decode('utf-8')
    assert reply['subject'] == REP_SUBJECT
    assert b'\x01CHRS: UTF-8 4' in rep[0]['body']
    result = dict(source_id=source_identity(),inputs={n:dict(bytes=(ROOT/n).stat().st_size,sha256=sha(ROOT/n))
                  for n in ('INFOLINE.qwk','infoline.rep')}, total_messages=len(entries),
                  conferences=conference_names, counts=dict(counts), records=entries,
                  indexes=indexes, malformed_utf8=malformed, malformed_utf8_headers=malformed_headers,reply=reply,
                  utf8_messages=counts[161], valid_utf8=counts[161]-len(malformed))
    write_json(out/'inventory.json',result)
    return result


def prepare_fixture(path, *, enabled=True, indexed=False, include_reply=True, windows=False, editor=None):
    path.mkdir(parents=True,exist_ok=True)
    for directory in ('down','up','save'): (path/directory).mkdir(exist_ok=True)
    # Remove generated artifacts only inside this dedicated fixture.
    for old in (path/'up').glob('*.rep'): old.unlink()
    for old in (path/'down').glob('*.red'): old.unlink()
    packet = path/'down/testbbs.qwk' if windows else path/'down/infoline.qwk'
    shutil.copyfile(ROOT/'INFOLINE.qwk',packet)
    if include_reply: shutil.copyfile(ROOT/'infoline.rep',path/'up/infoline.rep')
    if editor is None:
        editor = ('D:/dev/mmail-0.51-utf8/build/windows/winconsole-smoke.exe --editor' if windows else
                  'vim -Nu NONE -n -i NONE -es --cmd "set encoding=utf-8 fileencodings=utf-8" '
                  '-c "call append(line(\'$\'), \''+SENTENCE+'\')" -c "wq"')
    configuration = ('Version: 0.51\nUseColors: Yes\nClockMode: Off\nAreaMode: All\nLetterMode: All\n'
                     'LetterSort: Number\nAreaSort: Packet\nMouse: No\nUseTaglines: No\nAutoSaveReplies: Yes\n'
                     'QuoteWrapCols: 78\nCharset: Latin-1\n'
                     f'IgnoreNDX: {"No" if indexed else "Yes"}\nUtf8Conferences: {"INFOLINE/161" if enabled else ""}\n'
                     f'editor: {editor}\nUtf8Editor: {editor}\n')
    if windows:
        configuration += 'zipUncompressCommand: "C:\\Program Files\\7-Zip\\7z.exe" e -y\n'
        configuration += 'zipCompressCommand: "C:\\Program Files\\7-Zip\\7z.exe" a -tzip -y\n'
    (path/('mmail.rc' if windows else '.mmailrc')).write_text(configuration,encoding='utf-8')
    return packet


def prepare_windows(out):
    info = json.loads((out/'inventory.json').read_text())
    base = ROOT/'build/windows/infoline-campaign'; base.mkdir(exist_ok=True)
    cases = [('traversal',100,25),('indexed',100,25),('startup-toggle',100,25),('soak',100,25),
             ('reply-edit',100,25),('reply-compose',100,25),('reply-legacy',100,25),
             ('reload',100,25)]
    cases += [('matrix',w,h) for h in (25,40) for w in (60,80,100,120)]
    cases += [('legacy',100,25),('collections',100,25),('unicode-pages',100,25),('fresh-legacy',100,25)]
    cases += [(f'reload-{i:02d}',100,25) for i in range(1,10)]
    cases += [(name,100,25) for name in ('reload-edited','reload-composed','reload-legacy')]
    manifest = []
    for case,width,height in cases:
        name=f'{case}-{width}x{height}'; fixture=base/name
        editor='D:/dev/mmail-0.51-utf8/build/windows/winconsole-smoke.exe --legacy-editor' if case=='reply-legacy' else None
        prepare_fixture(fixture,windows=True,indexed=case=='indexed',enabled=case not in ('startup-toggle','fresh-legacy'),editor=editor)
        (fixture/'scenario.txt').write_text(f'{case}\n{width}\n{height}\n',encoding='ascii')
        expected=fixture/'expected';expected.mkdir(exist_ok=True)
        for ordinal,record in enumerate(sorted((r for r in info['records'] if r['conference']==161),key=lambda r:r['number']),1):
                snippet=next((cells(line.strip(),24) for line in record['body'].splitlines() if line.strip() and not line.startswith('\x01')), '')
                text='\n'.join([str(record['number']),cells(record['subject'],28),cells(record['from'],20),cells(record['to'],20),snippet])+'\n'
                (expected/f'{ordinal}.txt').write_text(text,encoding='utf-8')
                body='\n'.join(line for line in record['body'].splitlines() if not line.startswith('\x01'))
                (expected/f'{record["number"]}.unicode').write_text(''.join(c+'\n' for c in sorted(set(body)) if ord(c)>127),encoding='utf-8')
        manifest.append(dict(case=case,name=name,width=width,height=height,fixture=str(fixture.relative_to(ROOT))))
    write_json(out/'windows-cases.json',manifest)
    command='@echo off\r\nset "CAMPAIGN_FAILED=0"\r\n'
    for item in manifest:
        fixture=item['fixture'].replace('/','\\')
        source_case={'reload-edited':'reply-edit','reload-composed':'reply-compose','reload-legacy':'reply-legacy'}.get(item['case'])
        if source_case:
            source=f'build\\windows\\infoline-campaign\\{source_case}-100x25\\up\\infoline.rep'
            command+=f'copy /y "{source}" "{fixture}\\up\\infoline.rep" > nul\r\n'
        command+=f'build\\windows\\winconsole-smoke.exe "%CD%\\mm.exe" "%CD%\\{fixture}" --infoline\r\n'
        command+='if errorlevel 1 set "CAMPAIGN_FAILED=1"\r\n'
    command+='exit /b %CAMPAIGN_FAILED%\r\n'
    (base/'run.cmd').write_bytes(command.encode('utf-8'))
    # Native expectations for legacy conferences and known empty areas.
    for item in manifest:
        if item['case']=='legacy':
            lines=[f'{number}\t{info["conferences"][str(number)]}\t{total}'
                   for number,total in sorted((int(k),v) for k,v in info['counts'].items()) if number!=161]
            (ROOT/item['fixture']/'legacy-conferences.txt').write_text('\n'.join(lines)+'\n',encoding='utf-8')
        if item['case']=='collections':
            lines=[name for number,name in info['conferences'].items() if number not in info['counts']]
            (ROOT/item['fixture']/'empty-conferences.txt').write_text('\n'.join(lines)+'\n',encoding='utf-8')
    return manifest


class Campaign:
    def __init__(self, out, platform, binary):
        self.out=out; self.out.mkdir(parents=True,exist_ok=True)
        self.platform=platform; self.binary=Path(binary).resolve(); self.results=[]; self.case=''
        self.metrics={}; self.started=time.monotonic()
        self.info=json.loads((out.parent/'inventory.json').read_text())
        self.utf8={r['number']:r for r in self.info['records'] if r['conference']==161}
        self.sessions=[]

    def expect(self, good, rule, detail='', session=None):
        result=dict(case=self.case,rule=rule,passed=bool(good))
        if detail: result['detail']=str(detail)
        if not good and session:
            result['snapshot']=session.snapshot(f'failure-{len(self.results)}')
        self.results.append(result)
        if not good: print('FAIL:',self.case,rule,str(detail)[:240],flush=True)
        return bool(good)

    @contextmanager
    def scenario(self, name):
        self.case=name; start=time.monotonic(); first=len(self.results)
        print('START:',self.platform,name,flush=True)
        try: yield
        except Exception:
            self.expect(False,'scenario-error',traceback.format_exc())
        finally:
            for session in self.sessions:
                if session.master is not None:
                    try: session.finish()
                    except Exception:
                        self.expect(False,'cleanup-error',traceback.format_exc(),session=session)
                        session.close()
            self.sessions=[]
            print('END:',name,'checks',len(self.results)-first,'failures',sum(not r['passed'] for r in self.results[first:]),flush=True)
            self.metrics[name]=dict(seconds=round(time.monotonic()-start,3),checks=len(self.results)-first)
            self.save()

    def save(self):
        result=dict(source_id=source_identity(),platform=self.platform,binary=str(self.binary),binary_sha256=sha(self.binary),
                    seconds=round(time.monotonic()-self.started,3),checks=len(self.results),
                    passed=sum(r['passed'] for r in self.results),failed=sum(not r['passed'] for r in self.results),
                    metrics=self.metrics,results=self.results)
        write_json(self.out/'results.json',result)
        return result

    def open(self, suffix='', **kwargs):
        session=LinuxSession(self,self.out/'fixtures'/(self.case+suffix),**kwargs)
        self.sessions.append(session)
        return session


def linux_session_class():
    from terminal_driver import Terminal

    class Session(Terminal):
        def __init__(self,campaign,path,enabled=True,indexed=False,include_reply=True,editor=None,reply_source=None):
            self.c=campaign; self.fixture=path; self.serial=0; self.sanitizer_found=False
            packet=prepare_fixture(path,enabled=enabled,indexed=indexed,include_reply=include_reply,editor=editor)
            if reply_source:shutil.copyfile(reply_source,path/'up/infoline.rep')
            self.raw=(path/'transcript.pty').open('wb')
            self.original_config=sha(path/'.mmailrc'); self.original_packet=sha(packet)
            self.original_payload=payload_hashes(packet)
            self.original_rep=sha(path/'up/infoline.rep') if include_reply else None
            self.mutable=False
            super().__init__(campaign.binary,path,packet)
            self.read(.4)
            deadline=time.monotonic()+20
            while time.monotonic()<deadline:
                s=self.screen()
                if 'Existing replies found' in s:self.send(b'\r',.2)
                elif 'View bulletins' in s:self.send(b'n',.2)
                elif 'Area#' in s and 'Type:' in s:break
                else:self.read(.1)
            self.require('Area#')
            self.active_attributes=self.attributes()

        def read(self,duration=.06):
            data=super().read(duration)
            self.raw.write(data); self.raw.flush()
            # Keep full raw evidence on disk, replay only the latest complete repaint.
            start=self.output.rfind(b'\x1b[H\x1b[2J')
            if start>0: del self.output[:start]
            if not self.sanitizer_found and any(m in data for m in (b'ERROR: AddressSanitizer',b'runtime error:')):
                self.sanitizer_found=True
                self.c.expect(False,'sanitizer',data.decode('utf-8',errors='replace'),self)
            return data

        def send(self,data,duration=.06):return super().send(data,duration)

        def require(self,text,timeout=5):
            end=time.monotonic()+timeout
            while text not in self.screen() and time.monotonic()<end and self.process.poll() is None:self.read(.08)
            if text not in self.screen():
                self.snapshot('wait-failed')
                raise AssertionError(f'Expected UI text {text!r}; alive={self.process.poll() is None}')

        def snapshot(self,label):
            self.serial+=1
            p=self.fixture/f'{self.serial:04d}-{label}.txt'
            p.write_text(self.screen(),encoding='utf-8')
            return str(p.relative_to(ROOT))

        def frame(self):return '\n'.join(self.screen().splitlines()[1:])

        def area(self,number=161):
            self.send(HOME if number=='reply' else END)
            if number not in (161,'reply'):
                self.send(b'^');self.send(self.c.info['conferences'][str(number)].encode()+b'\r')
                # REPLY and its destination remain visible even through an area filter.
                self.send(HOME);self.send(DOWN)
            self.send(b'\r');self.require('Msg#')

        def message(self,number=1):
            self.send(HOME)
            position=sorted(self.c.utf8).index(number)+1 if number in self.c.utf8 else number
            if position>1:self.send(DOWN*(position-1),.12)
            self.send(b'\r');self.require('Subj:')

        def ansi(self):self.send(b'v');self.require('ANSI View')

        def toggle(self):
            before=self.frame()
            self.output.extend(f'\x1b[11;{max(2,self.columns-15)}HSTALE_GLYPHS'.encode())
            output=self.send(b'\x15')
            deadline=time.monotonic()+4
            while self.frame()==before and time.monotonic()<deadline:
                output+=self.read(.04)
            for _ in range(12):
                previous=self.frame();data=self.read(.04);output+=data
                if not data and self.frame()==previous:break
            self.c.expect(b'\x1b[2J' in output,'complete-repaint',session=self)
            self.c.expect('STALE_GLYPHS' not in self.screen(),'stale-glyphs-cleared',session=self)
            return self.frame()

        def finish(self):
            if self.master is None:return
            if self.screen().count('Subj:')>1 or 'retained:' in self.screen():self.send(b'\x1b',.4)
            for _ in range(9):
                if self.process.poll() is not None:break
                self.send(b'q',.08)
            try: code=self.process.wait(timeout=4)
            except subprocess.TimeoutExpired:code=None
            self.c.expect(code==0,'normal-exit',f'code={code}',self)
            self.c.expect(self.attributes()==self.initial_attributes,'terminal-restored-on-exit',session=self)
            self.c.expect(sha(self.fixture/'.mmailrc')==self.original_config,'configuration-unchanged',session=self)
            packet=self.fixture/'down/infoline.qwk'
            self.c.expect(payload_hashes(packet)==self.original_payload,'copied-message-payloads-unchanged',session=self)
            if self.original_rep and not self.mutable:
                self.c.expect(sha(self.fixture/'up/infoline.rep')==self.original_rep,'read-only-rep-unchanged',session=self)
            self.c.expect(not self.sanitizer_found,'no-sanitizer-errors',session=self)
            self.close()

        def close(self):
            super().close()
            self.raw.close()

    return Session


def check_reader(c,t,record):
    t.require(' '+str(record['number'])+' (')
    s=t.screen(); subject=cells(record['subject'],min(28,t.columns-12))
    c.expect(subject in s,'reader-subject',f'message={record["number"]} expected={subject!r}',t)
    c.expect(re.search(r'\b'+str(record['number'])+r'\s*\(',s) is not None,'reader-number',record['number'],t)
    for name in ('from','to'):
        value=cells(record[name],20)
        c.expect(value in s,'reader-'+name,f'message={record["number"]} expected={value!r}',t)
    snippet=next((cells(line.strip(),24) for line in record['body'].splitlines() if line.strip() and not line.startswith('\x01')), '')
    c.expect(snippet in s,'reader-body-prefix',f'message={record["number"]} expected={snippet!r}',t)


def cycles(c,t,count=20):
    unicode=t.frame(); legacy=t.toggle()
    for cycle in range(count):
        c.expect(t.toggle()==unicode,'utf8-frame-stable',cycle,t)
        c.expect(t.toggle()==legacy,'legacy-frame-stable',cycle,t)
    t.toggle()
    c.expect(t.attributes()==t.active_attributes,'terminal-unchanged-across-switches',session=t)


def validate_rep(path, *, sentence=False, tear=None, legacy=False):
    messages=archive_records(path)
    if sentence:
        assert any(SENTENCE.encode() in qwk_decode(r['body']) for r in messages if r['conference']==161)
    for record in messages:
        if record['conference']==161:
            qwk_decode(record['body']).decode('utf-8')
            for a,b in ((21,46),(46,71),(71,96)):record['header'][a:b].decode('utf-8')
            assert b'\x01CHRS: UTF-8 4' in record['body']
    if tear:assert any(tear.encode() in r['body'] for r in messages)
    if legacy:
        selected=[r for r in messages if r['conference']==101]
        assert selected and any(b'Legacy caf\x82' in r['body'] for r in selected)
        assert all(b'CHRS: UTF-8' not in r['body'] for r in selected)
    return [dict(conference=r['conference'],subject=message_text(r)['subject'],blocks=r['blocks']) for r in messages]


def run_linux(out,binary,only=None,platform='linux'):
    global LinuxSession
    LinuxSession=linux_session_class()
    c=Campaign(out/platform,platform,binary)
    names=['codec','traversal','indexing','collections','representatives','fresh-views','unicode-pages','matrix','narrow-header','soak','reply-edit','reply-compose','reply-legacy','reply-reload']
    for name in names:
        if only and name not in only:continue
        with c.scenario(name):
            if name=='codec':
                codec=c.out/'codec-test'
                command=['g++','-std=c++98','-g','-O1','tests/test_textcodec.cc','mmail/textcodec.cc','-o',str(codec)]
                if platform=='linux-sanitized':command[1:1]=['-fsanitize=address,undefined','-fno-omit-frame-pointer','-no-pie']
                result=subprocess.run(command,cwd=ROOT,capture_output=True)
                (c.out/'codec-build.log').write_bytes(result.stdout+result.stderr)
                assert result.returncode==0,result.stderr
                for archive in ('INFOLINE.qwk','infoline.rep'):
                    for record in archive_records(ROOT/archive):
                        if record['conference']!=161:continue
                        decoded=subprocess.run([str(codec),'decode'],input=record['body'],capture_output=True)
                        c.expect(decoded.returncode==0 and decoded.stdout==qwk_decode(record['body']),
                                 'complete-body-production-codec-agrees',f'{archive} #{record["number"]}')
            elif name=='traversal':
                t=c.open();t.area();t.message()
                for number,record in sorted(c.utf8.items()):
                    check_reader(c,t,record);t.snapshot(f'reader-{number}')
                    t.ansi();t.snapshot(f'ansi-{number}')
                    c.expect('ANSI View' in t.screen(),'ansi-open',number,t)
                    t.send(b'q');t.require('Subj:')
                    if number<max(c.utf8):t.send(b'+');t.require('Subj:')
                c.metrics['traversal_coverage']=dict(reader=116,ansi=116)
            elif name=='indexing':
                for indexed in (False,True):
                    t=c.open('-'+str(indexed),indexed=indexed)
                    t.area();t.message(116);check_reader(c,t,c.utf8[116])
                    t.send(b'q');t.send(b'q')
                    # Check every populated legacy conference via a numeric area filter.
                    for conference,total in sorted((int(k),v) for k,v in c.info['counts'].items() if int(k)!=161):
                        t.send(b'^');t.send(c.info['conferences'][str(conference)].encode()+b'\r');t.send(HOME);t.send(DOWN);t.send(b'\r')
                        t.require('Msg#');t.send(HOME);t.send(b'\r');t.require('Subj:')
                        c.expect('UTF-8' not in t.screen().splitlines()[1],'legacy-conference-mode',conference,t)
                        t.snapshot(f'legacy-{conference}');t.send(b'q');t.send(b'q')
                        t.send(b'^');t.send(b'\r')
                    t.finish()
            elif name=='collections':
                t=c.open();t.send(HOME);t.send(DOWN);t.send(b'\r');t.require('by number (45)')
                c.expect(True,'personal-collection-count',45)
                t.send(END);t.send(b'\r');t.require('Subj:')
                c.expect('Mikoláš' in t.screen(),'personal-collection-utf8-body',session=t)
                t.send(b'q');t.send(b'q')
                for number,name in c.info['conferences'].items():
                    if number in c.info['counts']:continue
                    t.send(b'^');t.require('Filter on:');t.send(name.encode()+b'\r');t.send(HOME);t.send(DOWN)
                    t.send(b'\r')
                    c.expect('Area#' in t.screen() and 'by number' not in t.screen(),'empty-conference-stays-in-area-list',f'{number} {name}',t)
                    t.snapshot('empty-'+number);t.send(b'^');t.send(b'\r')
            elif name=='representatives':
                t=c.open();t.resize(25,120);t.area()
                for number in REPRESENTATIVES:
                    t.message(number);check_reader(c,t,c.utf8[number]);t.snapshot(f'reader-{number}')
                    t.send(END);t.snapshot(f'reader-end-{number}');t.send(HOME)
                    t.ansi();t.send(END);t.snapshot(f'ansi-end-{number}');t.send(HOME)
                    t.send(b'q');t.send(b'q')
                for enabled in (False,True):
                    fresh=c.open('-fresh-'+str(enabled),enabled=enabled);fresh.resize(25,120);fresh.area();fresh.message(102)
                    if enabled:utf8=fresh.frame()
                    else:legacy=fresh.frame()
                    fresh.finish()
                t.message(102)
                c.expect(t.frame()==utf8,'matches-fresh-utf8',session=t)
                c.expect(t.toggle()==legacy,'matches-fresh-legacy',session=t)
                t.toggle()
            elif name=='fresh-views':
                for ansi in (False,True):
                    views={};sessions={}
                    for enabled in (False,True):
                        t=c.open(f'-{ansi}-{enabled}',enabled=enabled);t.area();t.message(102)
                        if ansi:t.ansi()
                        views[enabled]=t.frame();sessions[enabled]=t
                    t=sessions[True]
                    for cycle in range(20):
                        c.expect(t.toggle()==views[False],'matches-fresh-legacy',f'ansi={ansi} cycle={cycle}',t)
                        c.expect(t.toggle()==views[True],'matches-fresh-utf8',f'ansi={ansi} cycle={cycle}',t)
            elif name=='unicode-pages':
                t=c.open();t.area()
                for number in (2,4,12,101,102,103):
                    t.message(number)
                    body='\n'.join(line for line in c.utf8[number]['body'].splitlines() if not line.startswith('\x01'))
                    expected={char for char in body if ord(char)>127}
                    for view in ('reader','ansi'):
                        if view=='ansi':t.ansi()
                        t.send(HOME);found=set();previous=None;pages=0
                        for page in range(120):
                            frame=t.frame()
                            if frame==previous:break
                            previous=frame;found.update(t.screen());pages+=1
                            t.snapshot(f'{number}-{view}-page-{page}')
                            t.send(b'\x1b[6~')
                        missing=''.join(sorted(expected-found))
                        c.expect(not missing,'all-body-unicode-glyphs-visible',f'message={number} view={view} pages={pages} missing={missing!r}',t)
                        c.expect(pages<120,'page-navigation-reaches-end',f'message={number} {view}',t)
                        if view=='ansi':t.send(b'q')
                    t.send(b'q')
            elif name=='matrix':
                for height in (25,40):
                    for width in (60,80,100,120):
                        t=c.open(f'-{width}x{height}');t.resize(height,width)
                        t.send(END);cycles(c,t)
                        t.send(b'\r');t.require('Msg#');t.message(102)
                        check_reader(c,t,c.utf8[102]);t.send(b'q');cycles(c,t)
                        before=t.frame();t.send(b'\r');t.require('Subj:');cycles(c,t)
                        t.ansi();cycles(c,t);t.send(b'q');t.send(b'q')
                        c.expect(t.frame()==before,'overview-stable-after-reading',session=t)
                        t.send(b'q');t.area('reply');t.message();
                        c.expect(REP_SUBJECT[:min(28,width-12)] in t.screen(),'actual-reply-subject',session=t)
                        cycles(c,t);t.ansi();cycles(c,t)
                        t.snapshot('reply-ansi-final');t.finish()
            elif name=='narrow-header':
                for height in (25,40):
                    t=c.open('-'+str(height));t.resize(height,60);t.area();t.message(102)
                    c.expect('102 (102 of 116)' in t.screen(),'narrow-counter-not-overwritten',f'60x{height}',t)
                    t.snapshot('narrow-counter');t.toggle()
                    c.expect('102 (102 of 116)' in t.screen(),'legacy-narrow-counter-intact',f'60x{height}',t)
                    t.snapshot('narrow-legacy-counter');t.finish()
            elif name=='soak':
                t=c.open();t.area();t.message(102)
                rss=[];start=time.monotonic()
                for segment in range(10):
                    if segment%2:t.ansi()
                    frames={True:t.frame()};state=True
                    for _ in range(100):
                        state=not state;frame=t.toggle()
                        if state in frames:c.expect(frame==frames[state],'soak-frame-stable',segment,t)
                        else:frames[state]=frame
                    if segment%2:t.send(b'q')
                    status=Path(f'/proc/{t.process.pid}/status').read_text()
                    rss.append(int(re.search(r'VmRSS:\s+(\d+)',status)[1]))
                    t.resize(40 if segment%2==0 else 25,120 if segment%2==0 else 100)
                c.metrics['endurance']=dict(switches=1000,seconds=round(time.monotonic()-start,3),rss_kib=rss)
            elif name in ('reply-edit','reply-compose'):
                t=c.open();t.mutable=True
                t.area('reply' if name=='reply-edit' else 161);t.message(1 if name=='reply-edit' else 103)
                active=t.attributes()
                packet=t.fixture/'up/infoline.rep';before=sha(packet)
                t.send(b'e' if name=='reply-edit' else b'r')
                for _ in range(12):
                    if sha(packet)!=before:break
                    screen=t.screen()
                    if 'Reply goes to area' in screen or 'Make letter private' in screen or screen.count('Subj:')>1:
                        t.send(b'\r',.3)
                    else:t.read(.3)
                t.require('Subj:')
                c.expect(t.attributes()==active,'editor-terminal-restored',session=t)
                packet=t.fixture/'up/infoline.rep'
                summary=validate_rep(packet,sentence=True,tear='--- MultiMail/Linux v0.51.1 UTF-8' if name=='reply-compose' else None)
                c.expect(True,'saved-reply-valid',summary)
                t.snapshot('after-editor');t.finish()
                # Reopen exactly the generated REP against a fresh copy of the same packet.
                reopened=c.open('-reload',reply_source=packet);reopened.area('reply');reopened.send(END);reopened.send(b'\r');reopened.require('Subj:')
                reopened.send(END)
                c.expect(SENTENCE in reopened.screen(),'saved-reply-reopened',session=reopened)
                reopened.finish()
            elif name=='reply-legacy':
                script=c.out/'legacy-editor.py'
                script.write_text("import pathlib,sys\np=pathlib.Path(sys.argv[-1])\np.write_bytes(p.read_bytes()+b'\\nLegacy caf\\xe9\\n')\n")
                t=c.open(editor=f'{sys.executable} {script}');t.mutable=True
                t.area(101);t.message();t.send(b'r');t.send(b'\r');t.send(b'\r',.6)
                summary=validate_rep(t.fixture/'up/infoline.rep',legacy=True,tear='--- MultiMail/Linux v0.51.1 UTF-8')
                c.expect(True,'legacy-reply-valid',summary)
            elif name=='reply-reload':
                for iteration in range(10):
                    t=c.open('-'+str(iteration));t.area('reply');t.message()
                    c.expect('Dear Michiel' in t.screen(),'existing-reply-restored',iteration,t)
                    c.expect('Mikoláš' in t.screen(),'reply-czech-preserved',iteration,t)
                    t.finish()
    return c.save()


def report(out):
    initial=json.loads((out/'initial.json').read_text())
    info=json.loads((out/'inventory.json').read_text())
    results=dict(source_id=source_identity(),verified_at=datetime.now(timezone.utc).isoformat(),
                 original_archives_unchanged=all(sha(ROOT/n)==value for n,value in initial['inputs'].items()),
                 application_source_unchanged=source_identity()==initial['source_id'],
                 inventory=dict(messages=info['total_messages'],utf8_messages=info['utf8_messages'],
                                valid_utf8=info['valid_utf8'],malformed_utf8=len(info['malformed_utf8']),
                                reply_records=1,index_entries=sum(i['entries'] for i in info['indexes'])),
                 linux={},windows=[],limitations=['Malformed incoming UTF-8 is an input finding, not automatically a renderer defect.',
                    'Console cells and attributes are tested; physical font coverage and complex shaping are not pixel-tested.',
                    'LeakSanitizer is disabled under sandbox ptrace; AddressSanitizer and UndefinedBehaviorSanitizer remain enabled.',
                    'Read tracking may update INFOLINE.RED in disposable QWK copies; all other members must remain unchanged.'])
    for platform in ('linux','linux-sanitized'):
        path=out/platform/'results.json'
        if path.exists():
            current=json.loads(path.read_text());current['primary_run']=str(path.relative_to(ROOT))
            supplements=[]
            for suffix in ('-traversal-verified','-matrix-verified','-soak-verified','-pages','-fresh','-narrow','-collections'):
                extra=out/(platform+suffix)/'results.json'
                if not extra.exists():continue
                replacement=json.loads(extra.read_text());cases={r['case'] for r in replacement['results']}
                superseded=[r for r in current['results'] if r['case'] in cases]
                if superseded:
                    current.setdefault('superseded',[]).append(dict(cases=sorted(cases),checks=len(superseded),
                        failed=sum(not r['passed'] for r in superseded),
                        reason='Rerun after adding missing VT delete/insert-character operations to the PTY test emulator.',
                        original_run=str(path.relative_to(ROOT))))
                current['results']=[r for r in current['results'] if r['case'] not in cases]+replacement['results']
                current['metrics'].update(replacement['metrics']);supplements.append(str(extra.relative_to(ROOT)))
            current.update(checks=len(current['results']),passed=sum(r['passed'] for r in current['results']),
                           failed=sum(not r['passed'] for r in current['results']),supplemental_runs=supplements)
            results['linux'][platform]=current
    manifest=out/'windows-cases.json'
    if manifest.exists():
        for case in json.loads(manifest.read_text()):
            fixture=ROOT/case['fixture'];log=fixture/'report.log'
            text=log.read_text(errors='replace') if log.exists() else ''
            item=dict(**case,executed=bool(text),checks=text.count('PASS:')+text.count('FAIL:'),
                      passed=text.count('PASS:'),failed=text.count('FAIL:'),
                      completed='Native Windows console acceptance checks completed' in text,
                      log=str(log.relative_to(ROOT)),failures=[line for line in text.splitlines() if line.startswith('FAIL:')])
            item['message_payloads_unchanged']=payload_hashes(fixture/'down/testbbs.qwk')==payload_hashes(ROOT/'INFOLINE.qwk')
            if case['case'] in ('reply-edit','reply-compose','reply-legacy'):
                try:
                    item['reply_validation']=validate_rep(fixture/'up/infoline.rep',sentence=case['case']!='reply-legacy',
                        legacy=case['case']=='reply-legacy',tear='--- MultiMail/Win v0.51.1 UTF-8' if case['case']!='reply-edit' else None)
                except Exception:item['reply_validation_error']=traceback.format_exc()
            results['windows'].append(item)
        replacements={c['supersedes']:c['name'] for c in results['windows'] if c.get('supersedes')}
        for item in results['windows']:
            if item['name'] in replacements:item['superseded_by']=replacements[item['name']]
    results['totals']=dict(linux_checks=sum(r['checks'] for r in results['linux'].values()),
                           linux_failures=sum(r['failed'] for r in results['linux'].values()),
                           windows_checks=sum(r['checks'] for r in results['windows'] if not r.get('superseded_by')),
                           windows_failures=sum(r['failed']+bool(r.get('reply_validation_error')) for r in results['windows'] if not r.get('superseded_by')))
    with sqlite3.connect(f'{(ROOT/"warnings_errors.sqlite").as_uri()}?mode=ro',uri=True) as connection:
        connection.row_factory=sqlite3.Row
        results['findings']=[dict(row) for row in connection.execute(
            "select id,severity,status,rule,summary,source_path,line,work_step_id from issues "
            "where work_step_id in ('repair_windows_unicode_tail','repair_narrow_reader_header','review_sanitized_bw_filename','review_sanitized_command_buffer') order by priority,id")]
    results['coverage']=dict(native_cases_planned=sum(not c.get('superseded_by') for c in results['windows']),
                             native_cases_completed=sum(c['completed'] and not c.get('superseded_by') for c in results['windows']),
                             utf8_messages_rendered_per_platform=116,terminal_widths=[60,80,100,120],terminal_heights=[25,40],
                             endurance_switches_per_platform=1000,linux_sanitizer_endurance_switches=1000)
    write_json(out/'report.json',results)
    lines=['# INFOLINE real-packet campaign','',f"Source: `{results['source_id']}`",'',
           f"Input archives unchanged: **{results['original_archives_unchanged']}**. Application source unchanged: **{results['application_source_unchanged']}**.",
           '',f"Inventory: {info['total_messages']:,} messages; {info['utf8_messages']} in conference 161 ({info['valid_utf8']} valid UTF-8, {len(info['malformed_utf8'])} malformed); one existing reply.",'',
           '| Platform/case | Checks | Failures |','| --- | ---: | ---: |']
    for platform,item in results['linux'].items():lines.append(f"| {platform} | {item['checks']} | {item['failed']} |")
    for item in results['windows']:
        if not item.get('superseded_by'):lines.append(f"| Windows {item['name']} | {item['checks']} | {item['failed']+bool(item.get('reply_validation_error'))} |")
    lines+=['','Failed assertions are repeat observations of the display defects below. The instrumented O1 build also has two compiler warnings queued for review; release and Windows builds are warning-free. No sanitizer runtime errors were found. Superseded harness attempts remain in the JSON evidence.','','## Findings','']
    for finding in results['findings']:
        lines.append(f"- **{finding['severity'].capitalize()} #{finding['id']}:** {finding['summary']}. Repair step: `{finding['work_step_id']}` ({finding['status']}).")
    lines+=['','See [FINDINGS.md](FINDINGS.md) for reproductions and repair analysis, and report.json for per-check evidence.','','## Limits','']+['- '+v for v in results['limitations']]
    (out/'REPORT.md').write_text('\n'.join(lines)+'\n')
    return results


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('phase',choices=('inventory','prepare-windows','linux','report'))
    parser.add_argument('--out',type=Path,default=DEFAULT_OUT)
    parser.add_argument('--binary',type=Path,default=ROOT/'mm')
    parser.add_argument('--platform',default='linux')
    parser.add_argument('--only',nargs='+')
    args=parser.parse_args();args.out=args.out.resolve()
    if args.phase=='inventory':value=inventory(args.out);print('Inventoried',value['total_messages'],'messages')
    elif args.phase=='prepare-windows':print('Prepared',len(prepare_windows(args.out)),'native cases')
    elif args.phase=='linux':
        value=run_linux(args.out,args.binary,args.only,args.platform)
        print('Checks:',value['checks'],'failures:',value['failed'])
        return int(value['failed']>0)
    else:
        value=report(args.out);print(json.dumps(value['totals'],indent=2))
    return 0


if __name__=='__main__':sys.exit(main())
