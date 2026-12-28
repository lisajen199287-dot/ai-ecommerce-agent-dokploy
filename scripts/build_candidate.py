#!/usr/bin/env python3
"""Build an immutable loopback candidate from a fixed Git revision and offline wheels."""
import argparse
import gzip
import hashlib
import io
import json
import os
from pathlib import Path
import platform
import re
import subprocess
import sys
import tarfile
import tempfile


def git(root,*args):
    return subprocess.check_output(['git','-C',str(root),*args])


def wheel_lock(requirements,wheelhouse):
    wheels=list(wheelhouse.glob('*.whl'));lines=[]
    for line in requirements.read_text().splitlines():
        if not line.strip() or line.startswith('#'):continue
        if line.count('==')!=1:raise ValueError('Only exact package versions can be bundled')
        name,version=line.strip().split('==');normalized=name.lower().replace('_','-')
        matched=[p for p in wheels if p.name.split('-')[0].lower().replace('_','-')==normalized and p.name.split('-')[1]==version]
        if len(matched)!=1:raise ValueError('Need one compatible offline wheel for '+name+'=='+version)
        digest=hashlib.sha256(matched[0].read_bytes()).hexdigest();lines.append(f'{name}=={version} --hash=sha256:{digest}')
    return '\n'.join(lines)+'\n'


def compatible_wheels(wheelhouse):
    # The supplied offline lock and optional runtime companions target 3.12.
    # Check before compiling or writing an archive, not at operator install time.
    if sys.version_info[:2] != (3,12):
        raise ValueError('Pinned offline candidate requires the controlled Python 3.12 builder')
    try:
        import pip
        from pip._vendor.packaging.tags import sys_tags
        from pip._vendor.packaging.utils import parse_wheel_filename
    except ImportError:
        raise ValueError('Controlled builder pip wheel-tag validator is unavailable') from None
    supported=set(sys_tags());checked=[]
    for path in sorted(wheelhouse.glob('*.whl')):
        tags=parse_wheel_filename(path.name)[3];matches=sorted(str(v) for v in tags & supported)
        if not matches:raise ValueError('Offline wheel is incompatible with this Python/ABI/platform: '+path.name)
        checked.append(dict(file=path.name,compatible_tags=matches))
    if not checked:raise ValueError('Offline wheelhouse is empty')
    return dict(validator='controlled pip vendored packaging',pip_version=pip.__version__,wheels=checked)


def frontend_dependencies(frontend,node_modules):
    package=json.loads((frontend/'package.json').read_text());declared=package['dependencies']|package['devDependencies'];lock=(frontend/'pnpm-lock.yaml').read_text();importer=lock.split('\npackages:\n',1)[0];dependencies={}
    for name,expected in declared.items():
        # Deliberately recognize the repository's exact pnpm v9 importer form.
        # A new format or non-exact specifier requires explicit build support.
        entry=re.search(r'^      [\'\"]?'+re.escape(name)+r'[\'\"]?:\n        specifier: ([^\n]+)\n        version: ([^\n]+)',importer,re.M)
        installed=json.loads((node_modules/name/'package.json').read_text())['version']
        if not entry or entry[1]!=expected or entry[2].split('(',1)[0]!=expected or installed!=expected or not re.fullmatch(r'\d+\.\d+\.\d+',expected):raise ValueError('Installed or locked build dependency differs: '+name)
        dependencies[name]=installed
    return dependencies


def archive(stage,manifest,output):
    # Files, tar metadata and gzip timestamp are fixed. This is reproducibility
    # for these exact source/build inputs, not a cross-platform signature.
    content=io.BytesIO()
    with gzip.GzipFile(fileobj=content,mode='wb',mtime=0,filename='') as compressed:
        with tarfile.open(fileobj=compressed,mode='w') as tar:
            for name in sorted([*manifest['files'],'candidate-manifest.json']):
                value=(stage/name).read_bytes();info=tarfile.TarInfo(name);info.size=len(value);info.mode=0o755 if name in ['deployment/local/run.py','scripts/build_candidate.py'] else 0o644;info.uid=info.gid=0;info.mtime=0;tar.addfile(info,io.BytesIO(value))
    data=content.getvalue()
    if output.exists():
        if output.read_bytes()!=data:raise ValueError('Existing candidate differs; choose another output and preserve the old artifact')
    else:
        with output.open('xb') as stream:stream.write(data)
    return dict(path=str(output.absolute()),bytes=len(data),sha256=hashlib.sha256(data).hexdigest())


def build(root,revision,node,node_modules,wheelhouse,output):
    compatibility=compatible_wheels(wheelhouse)
    revision=git(root,'rev-parse',revision+'^{commit}').decode().strip()
    modes=git(root,'ls-tree','-r',revision).decode().splitlines()
    if any(not line.startswith(('100644 ','100755 ')) for line in modes):raise ValueError('Candidate source may not contain symlinks or submodule placeholders')
    with tempfile.TemporaryDirectory(prefix='aiec-candidate-build-') as temp:
        stage=Path(temp)
        with tarfile.open(fileobj=io.BytesIO(git(root,'archive','--format=tar',revision))) as tar:tar.extractall(stage,filter='data')
        for path in stage.rglob('*'):
            if path.is_file() and (path.suffix in ['.sqlite3','.db','.pem','.key'] or path.name=='.env' or any(part in ['.scratch','.git','node_modules'] for part in path.relative_to(stage).parts)):raise ValueError('Runtime/private file in Git candidate: '+str(path.relative_to(stage)))
        frontend=stage/'apps/design-workbench';dependencies=frontend_dependencies(frontend,node_modules)
        link=frontend/'node_modules';link.symlink_to(node_modules,target_is_directory=True)
        try:
            subprocess.run([str(node),str(node_modules/'typescript/bin/tsc'),'--noEmit'],cwd=frontend,check=True)
            subprocess.run([str(node),str(node_modules/'vite/bin/vite.js'),'build'],cwd=frontend,check=True)
        finally:link.unlink(missing_ok=True)
        offline=stage/'wheelhouse';offline.mkdir();wheel_files=list(wheelhouse.glob('*.whl'))
        lock=wheel_lock(stage/'services/local_app/requirements.lock',wheelhouse)
        for wheel in wheel_files:
            if wheel.is_symlink():raise ValueError('Offline wheel is a symbolic link')
            (offline/wheel.name).write_bytes(wheel.read_bytes())
        (stage/'requirements.offline.lock').write_text(lock)
        manifest=dict(format='aiec-local-candidate-v1',source_commit=revision,target=dict(python=f'{sys.version_info.major}.{sys.version_info.minor}',system=platform.system(),machine=platform.machine()),frontend_build=dict(node=subprocess.check_output([str(node),'--version'],text=True).strip(),direct_locked_dependencies=dependencies),runtime_mode='loopback_local_test',wheel_compatibility=compatibility,optional_resources='Shopify credentials and forecast/image/text/content/review/entity/intent/meaning/emotion runtimes, model weights, pinned creative fonts and assets are operator-supplied and are not bundled',files={})
        for file in sorted(p for p in stage.rglob('*') if p.is_file()):
            name=str(file.relative_to(stage));value=file.read_bytes();manifest['files'][name]=dict(bytes=len(value),sha256=hashlib.sha256(value).hexdigest())
        (stage/'candidate-manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+'\n')
        output.parent.mkdir(parents=True,exist_ok=True);result=archive(stage,manifest,output);result.update(source_commit=revision,manifest_sha256=hashlib.sha256((stage/'candidate-manifest.json').read_bytes()).hexdigest(),files=len(manifest['files']),offline_wheels=len(wheel_files),target=manifest['target']);return result


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--revision',default='HEAD');p.add_argument('--node',type=Path,required=True);p.add_argument('--node-modules',type=Path,required=True);p.add_argument('--wheelhouse',type=Path,required=True);p.add_argument('--output',type=Path,required=True);p.add_argument('--record',type=Path,required=True);args=p.parse_args()
    root=Path(__file__).resolve().parents[1];record=build(root,args.revision,args.node.absolute(),args.node_modules.absolute(),args.wheelhouse.absolute(),args.output);args.record.write_text(json.dumps(record,ensure_ascii=False,indent=2)+'\n');print(json.dumps(record,ensure_ascii=False))


if __name__=='__main__':main()
