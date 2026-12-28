#!/usr/bin/env python3
"""Build, verify and install the pinned public font resource without runtime dependencies."""
import argparse
import gzip
import hashlib
import io
import json
from pathlib import Path
import tarfile

ROOT=Path(__file__).resolve().parents[2]
LOCK_PATH=ROOT/'experiments/creative-runtime/font-lock.json'


def sha(value):return hashlib.sha256(value).hexdigest()


def expected():
    lock=json.loads(LOCK_PATH.read_text());result={'font-lock.json':dict(sha256=sha(LOCK_PATH.read_bytes()),bytes=LOCK_PATH.stat().st_size)}
    for entry in lock['fonts']:
        result[entry['filename']]=dict(sha256=entry['sha256'],bytes=entry['bytes'])
        result[entry['license_file']]=dict(sha256=entry['license_sha256'],bytes=None)
    return lock,result


def build(source_root,output):
    if output.exists():raise ValueError('Output exists; preserve the old resource and choose another path')
    lock,requirements=expected();files={'font-lock.json':LOCK_PATH.read_bytes()};source_root=source_root.resolve()
    for entry in lock['fonts']:
        for filename,key in [(entry['filename'],'source_relative'),(entry['license_file'],'license_source_relative')]:
            source=(source_root/entry[key]).resolve()
            if not source.is_relative_to(source_root) or not source.is_file():raise ValueError('Font source must stay inside the explicit source root')
            value=source.read_bytes();expected_value=requirements[filename]
            if sha(value)!=expected_value['sha256'] or expected_value['bytes'] is not None and len(value)!=expected_value['bytes']:raise ValueError('Installed font or copyright differs: '+filename)
            files[filename]=value
    manifest=dict(format='aiec-creative-font-bundle-v1',font_lock_sha256=sha(files['font-lock.json']),files={name:dict(bytes=len(value),sha256=sha(value)) for name,value in sorted(files.items())},models_database_credentials_included=False)
    files['font-bundle-manifest.json']=(json.dumps(manifest,sort_keys=True,indent=2)+'\n').encode();output.parent.mkdir(parents=True,exist_ok=True)
    with output.open('xb') as raw,gzip.GzipFile(filename='',mode='wb',fileobj=raw,mtime=0) as z,tarfile.open(fileobj=z,mode='w') as archive:
        for name,value in sorted(files.items()):
            info=tarfile.TarInfo(name);info.size=len(value);info.mode=0o644;info.mtime=0;archive.addfile(info,io.BytesIO(value))
    verify(output)
    return dict(archive=str(output),bytes=output.stat().st_size,sha256=sha(output.read_bytes()),font_lock_sha256=manifest['font_lock_sha256'],files=len(files))


def verified_files(archive):
    _,requirements=expected();limit=sum(item['bytes'] or 100_000 for item in requirements.values())+100_000;files={}
    with tarfile.open(archive) as tar:
        for item in tar:
            if not item.isfile() or item.name in files or item.name not in {*requirements,'font-bundle-manifest.json'} or item.size<0 or item.size>limit:raise ValueError('Unexpected font bundle member')
            limit-=item.size
            if limit<0:raise ValueError('Font bundle is larger than the fixed resource')
            files[item.name]=tar.extractfile(item).read()
    if set(files)!={*requirements,'font-bundle-manifest.json'}:raise ValueError('Incomplete font bundle')
    manifest=json.loads(files['font-bundle-manifest.json'])
    if manifest.get('format')!='aiec-creative-font-bundle-v1' or manifest.get('font_lock_sha256')!=requirements['font-lock.json']['sha256'] or set(manifest.get('files',{}))!=set(requirements):raise ValueError('Font bundle manifest differs')
    for name,entry in requirements.items():
        value=files[name]
        if sha(value)!=entry['sha256'] or entry['bytes'] is not None and len(value)!=entry['bytes'] or manifest['files'][name]!=dict(bytes=len(value),sha256=sha(value)):raise ValueError('Font bundle checksum differs: '+name)
    return files


def verify(archive):
    files=verified_files(archive);return dict(verified=True,files=len(files),font_lock_sha256=sha(files['font-lock.json']))


def install(archive,target):
    if target.exists():raise ValueError('Target exists; no font files were overwritten')
    if archive.resolve().is_relative_to(target.absolute()):raise ValueError('Keep the archive outside the new target')
    files=verified_files(archive);target.parent.mkdir(parents=True,exist_ok=True);target.mkdir(mode=0o700)
    for name,value in files.items():
        file=target/name
        with file.open('xb') as stream:stream.write(value)
        file.chmod(0o600)
    if any((target/name).read_bytes()!=value for name,value in files.items()):raise ValueError('Installed font readback differs')
    return dict(installed=True,target=str(target),files=len(files))


def main():
    parser=argparse.ArgumentParser(description=__doc__);sub=parser.add_subparsers(dest='command',required=True)
    p=sub.add_parser('build');p.add_argument('--source-root',type=Path,required=True);p.add_argument('--output',type=Path,required=True)
    p=sub.add_parser('verify');p.add_argument('--archive',type=Path,required=True)
    p=sub.add_parser('install');p.add_argument('--archive',type=Path,required=True);p.add_argument('--target',type=Path,required=True)
    args=parser.parse_args()
    try:result=build(args.source_root,args.output) if args.command=='build' else verify(args.archive) if args.command=='verify' else install(args.archive,args.target)
    except (ValueError,OSError,tarfile.TarError) as error:parser.exit(1,str(error)+'\n')
    print(json.dumps(result))


if __name__=='__main__':main()
