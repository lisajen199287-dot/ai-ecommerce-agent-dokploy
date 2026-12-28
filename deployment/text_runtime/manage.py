#!/usr/bin/env python3
"""Export or install the fixed local text dependency closure without shared paths.

This exports installed distribution files, not vendor wheels or model weights.
The interpreter and compatible Linux system libraries remain operator supplied.
"""
import argparse
import base64
import gzip
import hashlib
import importlib.metadata
import io
import json
import os
from pathlib import Path
import platform
import re
import sysconfig
import shutil
import subprocess
import sys
import tarfile
import tempfile
import venv

ROOTS={'torch':'2.15.0+cpu','transformers':'4.57.6','tokenizers':'0.22.2','safetensors':'0.8.0'}
FORMAT='aiec-text-dependencies-v1'


def checksum(path):
    value=hashlib.sha256()
    with path.open('rb') as stream:
        while chunk:=stream.read(8*1024*1024):value.update(chunk)
    return value.hexdigest()


def safe_path(root,name):
    relative=Path(name)
    if relative.is_absolute() or not relative.parts or '..' in relative.parts or '\\' in name:raise ValueError('Invalid relative runtime path: '+name)
    value=root/relative
    if any(p.is_symlink() for p in [value,*value.parents] if p==root or p.is_relative_to(root)):raise ValueError('Runtime symbolic link is not allowed: '+name)
    if not value.resolve().is_relative_to(root.resolve()):raise ValueError('Runtime path escapes its root: '+name)
    return value


def compatible(target=None):
    actual=dict(python=f'{sys.version_info.major}.{sys.version_info.minor}',implementation=sys.implementation.name,abi=sysconfig.get_config_var('SOABI'),system=platform.system(),machine=platform.machine(),libc=platform.libc_ver())
    if actual['implementation']!='cpython' or actual['python']!='3.12' or actual['system']!='Linux' or actual['machine']!='x86_64':raise ValueError('Text dependencies require Linux x86_64 and CPython3.12')
    if target:
        if actual['abi']!=target['abi']:raise ValueError('Python ABI differs from the text dependency package')
        if actual['libc'][0]!=target['libc'][0] or tuple(map(int,actual['libc'][1].split('.')))<tuple(map(int,target['libc'][1].split('.'))):raise ValueError('System libc is older or different than the tested exporter baseline')
    return actual


def distributions():
    from packaging.markers import default_environment
    from packaging.requirements import Requirement
    from packaging.utils import canonicalize_name
    environment=dict(default_environment(),extra='');todo=list(ROOTS);seen={}
    while todo:
        name=todo.pop();key=canonicalize_name(name)
        if key in seen:continue
        try:value=importlib.metadata.distribution(name)
        except importlib.metadata.PackageNotFoundError:raise ValueError('Text dependency missing: '+name) from None
        requirements=[]
        for raw in value.requires or []:
            required=Requirement(raw)
            if required.marker and not required.marker.evaluate(environment):continue
            installed=importlib.metadata.version(required.name)
            if required.specifier and not required.specifier.contains(installed,prereleases=True):raise ValueError('Installed text dependency violates metadata: '+str(required))
            requirements.append(str(required));todo.append(required.name)
        seen[key]=dict(value=value,name=value.metadata['Name'],version=value.version,requires=sorted(requirements))
    for name,version in ROOTS.items():
        if seen[canonicalize_name(name)]['version']!=version:raise ValueError('Root text dependency differs: '+name)
    return [seen[k] for k in sorted(seen)]


def collect():
    files={};excluded=[];packages=[]
    for entry in distributions():
        distribution=entry['value'];base=Path(distribution.locate_file('')).absolute();packages.append({k:v for k,v in entry.items() if k!='value'})
        if not distribution.files:raise ValueError('Distribution has no file inventory: '+entry['name'])
        for recorded in distribution.files:
            name=str(recorded);source=base/recorded
            if name.endswith(('.pyc','.pyo')) or source.name=='direct_url.json':excluded.append(dict(distribution=entry['name'],file=name,reason='bytecode or host installation provenance'));continue
            if not source.resolve().is_relative_to(base.resolve()):
                if name.startswith(('../../../bin/','../../../share/man/')):excluded.append(dict(distribution=entry['name'],file=name,reason='console launcher or man page outside inference packages'));continue
                raise ValueError('Distribution file outside package directory: '+entry['name']+' '+name)
            safe_path(base,name)
            if not source.is_file():raise ValueError('Recorded package file unavailable: '+entry['name']+' '+name)
            if recorded.size is not None and source.stat().st_size!=recorded.size:raise ValueError('Recorded file size differs: '+name)
            if recorded.hash:
                value=hashlib.new(recorded.hash.mode)
                with source.open('rb') as stream:
                    while chunk:=stream.read(8*1024*1024):value.update(chunk)
                if base64.urlsafe_b64encode(value.digest()).rstrip(b'=').decode()!=recorded.hash.value:raise ValueError('Installed RECORD hash differs: '+entry['name']+' '+name)
            target='payload/'+name
            if target in files and checksum(files[target])!=checksum(source):raise ValueError('Distribution file collision: '+name)
            files[target]=source
    return files,packages,excluded


def verify(root):
    root=root.absolute();manifest=json.loads(safe_path(root,'text-environment-manifest.json').read_text())
    if manifest.get('format')!=FORMAT or manifest.get('roots')!=ROOTS:raise ValueError('Unknown text dependency package')
    compatible(manifest['target'])
    for name,item in manifest['files'].items():
        path=safe_path(root,name)
        if not path.is_file() or path.stat().st_size!=item['bytes'] or checksum(path)!=item['sha256']:raise ValueError('Text dependency package file differs: '+name)
    return manifest


def build(output,record,revision):
    target=compatible();source=Path(__file__).resolve();root=source.parents[2]
    if not re.fullmatch('[0-9a-f]{40}',revision):raise ValueError('Use a full fixed source commit hash')
    committed=subprocess.check_output(['git','show',revision+':deployment/text_runtime/manage.py'],cwd=root)
    if committed!=source.read_bytes():raise ValueError('Builder must match its fixed source revision')
    files,packages,excluded=collect();files['install.py']=source
    manifest=dict(format=FORMAT,source_commit=revision,target=target,roots=ROOTS,packages=packages,excluded=excluded,provenance='Installed distribution export; declared RECORD hashes checked where available; unrecorded metadata hashed in this manifest. Not reconstructed vendor wheels or a vendor signature.',interpreter_bundled=False,model_weights_bundled=False,console_launchers_bundled=False,files={name:dict(bytes=path.stat().st_size,sha256=checksum(path)) for name,path in sorted(files.items())})
    body=(json.dumps(manifest,ensure_ascii=False,indent=2)+'\n').encode();output.parent.mkdir(parents=True,exist_ok=True)
    if output.exists() or record.exists():raise ValueError('Preserve existing artifact/receipt; choose fresh output paths')
    temporary=output.with_suffix(output.suffix+'.part')
    if temporary.exists():raise ValueError('Preserve partial build; inspect the original process')
    with temporary.open('xb') as raw,gzip.GzipFile(fileobj=raw,mode='wb',mtime=0,filename='') as compressed,tarfile.open(fileobj=compressed,mode='w|') as archive:
        for name in sorted([*files,'text-environment-manifest.json']):
            data=body if name=='text-environment-manifest.json' else None;info=tarfile.TarInfo(name);info.uid=info.gid=info.mtime=0;info.mode=0o755 if name in files and os.access(files[name],os.X_OK) else 0o644;info.size=len(data) if data is not None else files[name].stat().st_size
            if data is not None:archive.addfile(info,io.BytesIO(data))
            else:
                with files[name].open('rb') as stream:archive.addfile(info,stream)
    temporary.rename(output);output.chmod(0o600)
    result=dict(path=str(output.absolute()),source_commit=revision,sha256=checksum(output),bytes=output.stat().st_size,manifest_sha256=hashlib.sha256(body).hexdigest(),packages=len(packages),files=len(files),target=target,provenance=manifest['provenance'],models_credentials_interpreter_bundled=False)
    record.write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n');print(json.dumps(result,ensure_ascii=False))


def install(root,destination):
    manifest=verify(root);destination=destination.absolute()
    if destination.exists() or destination.is_relative_to(root.absolute()) or root.absolute().is_relative_to(destination):raise ValueError('Install into a new directory outside the artifact')
    venv.EnvBuilder(with_pip=False,symlinks=True).create(destination);site=destination/'lib/python3.12/site-packages'
    for name,item in manifest['files'].items():
        if not name.startswith('payload/'):continue
        target=safe_path(site,name[len('payload/'):]);target.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(root/name,target)
        if checksum(target)!=item['sha256']:raise ValueError('Installed text dependency differs: '+name)
    probe='import importlib.metadata,json,sys;print(json.dumps(dict(versions={n:importlib.metadata.version(n) for n in '+repr(list(ROOTS))+'},paths=sys.path)))'
    value=json.loads(subprocess.check_output([str(destination/'bin/python'),'-I','-c',probe],text=True))
    if value['versions']!=ROOTS:raise ValueError('Installed root text versions differ')
    print(json.dumps(dict(python=str(destination/'bin/python'),root_versions=value['versions'],source_commit=manifest['source_commit'],shared_path_bootstrap=False),ensure_ascii=False))


def main():
    parser=argparse.ArgumentParser(description=__doc__);sub=parser.add_subparsers(dest='command',required=True);p=sub.add_parser('build');p.add_argument('--output',type=Path,required=True);p.add_argument('--record',type=Path,required=True);p.add_argument('--revision',required=True);p.add_argument('--overlay',type=Path);p=sub.add_parser('inspect');p.add_argument('--overlay',type=Path);p=sub.add_parser('verify');p.add_argument('--root',type=Path,default=Path(__file__).resolve().parent);p=sub.add_parser('install');p.add_argument('--root',type=Path,default=Path(__file__).resolve().parent);p.add_argument('--venv',type=Path,required=True);args=parser.parse_args()
    if getattr(args,'overlay',None):sys.path.insert(0,str(args.overlay.absolute()))
    if args.command=='build':build(args.output,args.record,args.revision)
    elif args.command=='inspect':
        compatible();files,packages,excluded=collect();print(json.dumps(dict(packages=len(packages),files=len(files),bytes=sum(p.stat().st_size for p in files.values()),excluded_files=len(excluded))))
    elif args.command=='verify':print(json.dumps(dict(verified=True,packages=len(verify(args.root)['packages']))))
    else:install(args.root,args.venv)


if __name__=='__main__':main()
