#!/usr/bin/env python3
"""Package the local MultiMail release without including personal mail packets."""
from pathlib import Path
import hashlib
import json
import re
import tarfile
import zipfile

ROOT = Path(__file__).resolve().parents[1]


def portable_mode(info):
    info.mode=0o755 if info.isdir() or info.name.endswith('/mm') else 0o644
    info.uid=info.gid=0;info.uname=info.gname=''
    return info


def package():
    config=(ROOT/'config.h').read_text()
    parts=[re.search(r'^#define MM_'+name+r' (\d+)$',config,re.M)[1] for name in ('MAJOR','MINOR','PATCH')]
    identity='mmail-'+'.'.join(parts)+'-utf8'
    out=ROOT/'build/releases';out.mkdir(parents=True,exist_ok=True)
    documents=['README.md','ANSI.md','UTF8.md','COPYING.md','INSTALL.md','mm.1']
    extras=[p.relative_to(ROOT) for p in (ROOT/'colors').rglob('*') if p.is_file()]
    linux=out/(identity+'-linux-x86_64.tar.gz')
    with tarfile.open(linux,'w:gz') as archive:
        for name in ['mm']+documents+extras:archive.add(ROOT/name,arcname=identity+'/'+str(name),filter=portable_mode)
    windows=out/(identity+'-windows-x64.zip')
    with zipfile.ZipFile(windows,'w',zipfile.ZIP_DEFLATED) as archive:
        for name in ['mm.exe']+documents+extras:archive.write(ROOT/name,arcname=identity+'/'+str(name))
    source=out/(identity+'-source.tar.gz')
    root_files=['config.h','Makefile','Makefile.bcc','Makefile.msv','Makefile.wat','depend','tclist',
                'HISTORY.md','qwke.txt']+documents
    with tarfile.open(source,'w:gz') as archive:
        for name in root_files:archive.add(ROOT/name,arcname=identity+'/'+name,filter=portable_mode)
        for directory in ('mmail','interfac','colors','doc','tests','tools'):
            for p in sorted((ROOT/directory).rglob('*')):
                if p.is_file() and '__pycache__' not in p.parts and p.suffix not in ('.pyc','.o','.obj','.exe'):
                    archive.add(p,arcname=identity+'/'+str(p.relative_to(ROOT)),filter=portable_mode)
    artifacts={p.name:dict(sha256=hashlib.sha256(p.read_bytes()).hexdigest(),bytes=p.stat().st_size)
               for p in (linux,windows,source)}
    (out/'SHA256SUMS').write_text(''.join(v['sha256']+'  '+k+'\n' for k,v in artifacts.items()))
    (out/'manifest.json').write_text(json.dumps(dict(release=identity,artifacts=artifacts),indent=2)+'\n')
    # Reopen packages and verify that their executables match the tested files.
    with tarfile.open(linux) as archive:assert archive.extractfile(identity+'/mm').read()==(ROOT/'mm').read_bytes()
    with zipfile.ZipFile(windows) as archive:assert archive.read(identity+'/mm.exe')==(ROOT/'mm.exe').read_bytes()
    with tarfile.open(source) as archive:
        assert archive.extractfile(identity+'/mmail/ans.cc').read()==(ROOT/'mmail/ans.cc').read_bytes()
        assert not any(n.endswith(('.qwk','.rep')) for n in archive.getnames())
    print(json.dumps(artifacts,indent=2))


if __name__=='__main__':package()
