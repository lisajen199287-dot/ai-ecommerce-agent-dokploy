"""Deployment boundary checks, without substituting for actual relocated inference."""
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest

SOURCE=Path(__file__).resolve().parents[3]/'deployment/text_runtime/manage.py'
spec=importlib.util.spec_from_file_location('aiec_text_environment',SOURCE);runtime=importlib.util.module_from_spec(spec);spec.loader.exec_module(runtime)


class TextEnvironmentTests(unittest.TestCase):
    def setUp(self):
        self.temporary=tempfile.TemporaryDirectory();self.addCleanup(self.temporary.cleanup);self.root=Path(self.temporary.name)/'artifact';self.root.mkdir();(self.root/'payload').mkdir();(self.root/'payload/module.py').write_text('VALUE=1\n');self.manifest=dict(format=runtime.FORMAT,roots=runtime.ROOTS,target=runtime.compatible(),files={'payload/module.py':dict(bytes=8,sha256=runtime.checksum(self.root/'payload/module.py'))});self.save()
    def save(self):(self.root/'text-environment-manifest.json').write_text(json.dumps(self.manifest))
    def test_fixed_package_rejects_tampering_before_install(self):
        self.assertEqual(runtime.verify(self.root)['files'],self.manifest['files']);(self.root/'payload/module.py').write_text('VALUE=2\n')
        destination=self.root.parent/'new-env'
        with self.assertRaisesRegex(ValueError,'differs'):runtime.install(self.root,destination)
        self.assertFalse(destination.exists())
    def test_rejects_parent_traversal_absolute_path_and_symlink_ancestors(self):
        for name in ['../outside','/etc/passwd','payload/../../outside','payload\\outside']:
            with self.assertRaises(ValueError):runtime.safe_path(self.root,name)
        outside=self.root.parent/'outside';outside.mkdir();(outside/'module.py').write_text('VALUE=1\n');(self.root/'linked').symlink_to(outside,target_is_directory=True)
        with self.assertRaises(ValueError):runtime.safe_path(self.root,'linked/module.py')
    def test_preserves_existing_destination_and_refuses_install_under_artifact(self):
        existing=self.root.parent/'existing';existing.mkdir();(existing/'owned.txt').write_text('keep')
        with self.assertRaisesRegex(ValueError,'new directory'):runtime.install(self.root,existing)
        self.assertEqual((existing/'owned.txt').read_text(),'keep')
        with self.assertRaisesRegex(ValueError,'new directory'):runtime.install(self.root,self.root/'env')
    def test_wrong_abi_or_root_profile_is_not_silently_accepted(self):
        self.manifest['target']['abi']='different';self.save()
        with self.assertRaisesRegex(ValueError,'ABI'):runtime.verify(self.root)
        self.manifest['target']=runtime.compatible();self.manifest['roots']={};self.save()
        with self.assertRaisesRegex(ValueError,'Unknown'):runtime.verify(self.root)


if __name__=='__main__':unittest.main()
