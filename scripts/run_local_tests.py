#!/usr/bin/env python3
"""Run every local regression test with explicit, verified optional image resources."""
import argparse
import datetime
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import sys
import unittest


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--image-python',type=Path,required=True);p.add_argument('--image-assets-dir',type=Path,required=True);p.add_argument('--record',type=Path,required=True);p.add_argument('--creative-font-assets-dir',type=Path,required=True);args=p.parse_args()
    root=Path(__file__).resolve().parents[1];tests=root/'services/local_app/tests';record=args.record.resolve()
    if record.exists():p.error('Choose a new report path; the existing verification record was preserved')
    if (root/'candidate-manifest.json').exists() and record.is_relative_to(root):p.error('Keep test reports outside the fixed candidate directory')
    sys.path[:0]=[str(root/'services/local_app'),str(tests)]
    from aiec.image_runner import ImageRunner
    try:ImageRunner(args.image_python.absolute(),args.image_assets_dir.absolute()).configured()
    except RuntimeError as error:p.error('Optional image resource preflight failed: '+str(error))
    from aiec.font_resources import FontResources
    try:FontResources(args.creative_font_assets_dir.absolute()).configured()
    except RuntimeError as error:p.error('Required composition font preflight failed: '+str(error))
    import test_creative_render
    test_creative_render.ASSETS=args.creative_font_assets_dir.absolute()
    manifest=None;verify=None
    if (root/'candidate-manifest.json').exists():
        spec=importlib.util.spec_from_file_location('aiec_candidate_verify',root/'deployment/local/run.py');module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module);verify=module.verify;manifest=verify(root)
    suite=unittest.defaultTestLoader.discover(str(tests))
    import test_images
    test_images.PYTHON=args.image_python.absolute();test_images.ASSETS=args.image_assets_dir.absolute()
    started=datetime.datetime.now(datetime.timezone.utc).isoformat();result=unittest.TextTestRunner(verbosity=2).run(suite)
    if verify:verify(root)
    passed=result.wasSuccessful() and not result.skipped
    report=dict(started_at=started,completed_at=datetime.datetime.now(datetime.timezone.utc).isoformat(),source_commit=manifest['source_commit'] if manifest else None,candidate_verified_before_after=bool(manifest),tests=result.testsRun,failures=[t.id() for t,_ in result.failures],errors=[t.id() for t,_ in result.errors],skipped=[t.id() for t,_ in result.skipped],passed=passed,operator_image_resources_verified=True,operator_creative_fonts_verified=True,models_bundled=False,image_transport_tests_use_explicit_double=True,scope='All local regression tests; not full60 business/NFR acceptance or new real model inference',test_source_sha256={str(f.relative_to(root)):hashlib.sha256(f.read_bytes()).hexdigest() for f in sorted(tests.glob('test_*.py'))})
    record.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
    with os.fdopen(os.open(record,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600),'w') as stream:json.dump(report,stream,ensure_ascii=False,indent=2);stream.write('\n')
    print(json.dumps(dict(tests=report['tests'],passed=passed,skipped=len(result.skipped),record=str(record))))
    return 0 if passed else 1


if __name__=='__main__':sys.exit(main())
