import importlib.util
from io import BytesIO
from pathlib import Path
import shutil
import tarfile
import tempfile
import unittest
import test_creative_render

ROOT=Path(__file__).resolve().parents[3]
spec=importlib.util.spec_from_file_location('creative_font_package',ROOT/'deployment/creative_fonts/manage.py');package=importlib.util.module_from_spec(spec);spec.loader.exec_module(package)


class CreativeFontPackageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if test_creative_render.ASSETS is None:raise AssertionError('Explicit creative font resources required')
        cls.folder=tempfile.TemporaryDirectory();cls.root=Path(cls.folder.name);source=cls.root/'source';source.mkdir();lock,_=package.expected()
        for entry in lock['fonts']:
            for name,key in [(entry['filename'],'source_relative'),(entry['license_file'],'license_source_relative')]:
                target=source/entry[key];target.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(test_creative_render.ASSETS/name,target)
        cls.archive=cls.root/'fonts.tar.gz';cls.receipt=package.build(source,cls.archive)

    @classmethod
    def tearDownClass(cls):cls.folder.cleanup()

    def test_fixed_public_resource_installs_with_all_font_and_license_bytes(self):
        target=self.root/'installed';package.install(self.archive,target);files=package.verified_files(self.archive)
        self.assertEqual(len(files),6)
        for name,value in files.items():self.assertEqual((target/name).read_bytes(),value)
        self.assertEqual(package.verify(self.archive)['font_lock_sha256'],self.receipt['font_lock_sha256'])

    def test_existing_target_is_preserved(self):
        target=self.root/'existing';target.mkdir();(target/'keep').write_text('preserve')
        with self.assertRaises(ValueError):package.install(self.archive,target)
        self.assertEqual((target/'keep').read_text(),'preserve')

    def test_unexpected_traversal_member_is_rejected_before_creating_target(self):
        archive=self.root/'traversal.tar';target=self.root/'traversal-target'
        with tarfile.open(archive,'w') as tar:
            info=tarfile.TarInfo('../escape');info.size=1;tar.addfile(info,BytesIO(b'x'))
        with self.assertRaises(ValueError):package.install(archive,target)
        self.assertFalse(target.exists())

    def test_modified_known_font_fails_hash_check_before_creating_target(self):
        files=package.verified_files(self.archive);name=next(k for k in files if k.endswith('.ttc'));value=bytearray(files[name]);value[-1]^=1;files[name]=bytes(value);archive=self.root/'tampered.tar';target=self.root/'tampered-target'
        with tarfile.open(archive,'w') as tar:
            for name,value in files.items():
                info=tarfile.TarInfo(name);info.size=len(value);tar.addfile(info,BytesIO(value))
        with self.assertRaisesRegex(ValueError,'checksum'):package.install(archive,target)
        self.assertFalse(target.exists())
