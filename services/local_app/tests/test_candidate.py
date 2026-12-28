import hashlib
import http.client
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
import importlib.util
import json
from pathlib import Path
import tempfile
import threading
import unittest
import subprocess
import sys
import httpx

ROOT=Path(__file__).resolve().parents[3]
spec=importlib.util.spec_from_file_location('candidate_runtime',ROOT/'deployment/local/run.py');runtime=importlib.util.module_from_spec(spec);spec.loader.exec_module(runtime)
builder_spec=importlib.util.spec_from_file_location('candidate_builder',ROOT/'scripts/build_candidate.py');builder=importlib.util.module_from_spec(builder_spec);builder_spec.loader.exec_module(builder)


class CandidateGatewayTests(unittest.TestCase):
    def setUp(self):
        folder=tempfile.TemporaryDirectory();self.addCleanup(folder.cleanup);self.root=Path(folder.name);(self.root/'index.html').write_text('<!doctype html><title>Fixed candidate</title>')
        self.observed=[];observed=self.observed
        class Upstream(BaseHTTPRequestHandler):
            def do_POST(self):
                observed.append(dict(path=self.path,headers=dict(self.headers),body=self.rfile.read(int(self.headers.get('Content-Length',0))).decode()));content=b'{"data":{"fixed":true}}';self.send_response(200);self.send_header('Content-Type','application/json');self.send_header('Content-Length',str(len(content)));self.end_headers();self.wfile.write(content)
            def log_message(self,*args):pass
        self.api=ThreadingHTTPServer(('127.0.0.1',0),Upstream);self.gateway=runtime.Gateway(('127.0.0.1',0),self.root,self.api.server_port,'fixed-source')
        for server in [self.api,self.gateway]:threading.Thread(target=server.serve_forever,daemon=True).start();self.addCleanup(server.server_close);self.addCleanup(server.shutdown)
        self.client=httpx.Client(base_url='http://127.0.0.1:'+str(self.gateway.server_port),trust_env=False);self.addCleanup(self.client.close)

    def test_fixed_frontend_and_health_do_not_require_development_server(self):
        r=self.client.get('/');self.assertEqual(r.status_code,200);self.assertIn('Fixed candidate',r.text);self.assertEqual(r.headers['x-content-type-options'],'nosniff');self.assertEqual(self.client.head('/').content,b'');self.assertEqual(self.client.get('/_candidate/health').json()['source_commit'],'fixed-source')

    def test_foreign_origin_host_and_static_path_escape_are_rejected(self):
        for headers in [{'Origin':'https://foreign.invalid'},{'Host':'foreign.invalid'}]:self.assertEqual(self.client.get('/',headers=headers).status_code,403)
        self.assertEqual(self.client.get('/%2e%2e/private.txt').status_code,403)
        external=tempfile.TemporaryDirectory();self.addCleanup(external.cleanup);outside=Path(external.name)/'private.txt';outside.write_text('private');(self.root/'escape').symlink_to(outside)
        self.assertEqual(self.client.get('/escape').status_code,404)

    def test_api_proxy_checks_own_origin_and_only_calls_fixed_loopback(self):
        self.assertEqual(self.client.post('/__aiec/local/session').status_code,403)
        r=self.client.post('/__aiec/local/session',content='{}',headers={'X-AIEC-Local':'1','Origin':str(self.client.base_url).rstrip('/'),'Authorization':'Bearer explicit-fixture-token','Content-Type':'application/json'});self.assertEqual(r.status_code,200,r.text);self.assertEqual(r.json()['data'],{'fixed':True});self.assertEqual(self.observed[0]['path'],'/local/session');self.assertNotIn('Origin',self.observed[0]['headers']);self.assertEqual(self.observed[0]['headers']['Authorization'],'Bearer explicit-fixture-token')
        self.assertEqual(self.client.post('/__aiec/local/session',headers={'X-AIEC-Local':'1','Origin':'http://127.0.0.1:1'}).status_code,403);self.assertEqual(len(self.observed),1)

    def test_malformed_request_length_is_rejected_before_reaching_api(self):
        for value in ['+0','1_0','-1']:
            c=http.client.HTTPConnection('127.0.0.1',self.gateway.server_port,timeout=2)
            try:
                c.putrequest('POST','/__aiec/local/session');c.putheader('X-AIEC-Local','1');c.putheader('Content-Length',value);c.endheaders();response=c.getresponse();self.assertEqual(response.status,400);response.read()
            finally:c.close()
        self.assertEqual(self.observed,[])

    def test_manifest_detects_changed_bytes_and_external_paths(self):
        data=(self.root/'index.html').read_bytes();manifest=dict(files={'index.html':dict(bytes=len(data),sha256=hashlib.sha256(data).hexdigest())});(self.root/'candidate-manifest.json').write_text(json.dumps(manifest));runtime.verify(self.root);(self.root/'index.html').write_text('changed')
        with self.assertRaises(ValueError):runtime.verify(self.root)
        manifest['files']={'../outside':dict(bytes=0,sha256='a'*64)};(self.root/'candidate-manifest.json').write_text(json.dumps(manifest))
        with self.assertRaises(ValueError):runtime.verify(self.root)

    def test_builder_uses_committed_pnpm_lock_and_refuses_changed_installed_version(self):
        source=ROOT/'apps/design-workbench';frontend=self.root/'frontend';frontend.mkdir();modules=self.root/'modules';modules.mkdir()
        for name in ['package.json','pnpm-lock.yaml']:(frontend/name).write_bytes((source/name).read_bytes())
        package=json.loads((source/'package.json').read_text());declared=package['dependencies']|package['devDependencies']
        for name,version in declared.items():
            folder=modules/name;folder.mkdir(parents=True);(folder/'package.json').write_text(json.dumps(dict(version=version)))
        self.assertEqual(builder.frontend_dependencies(frontend,modules),declared)
        (modules/'react/package.json').write_text(json.dumps(dict(version='0.0.0')))
        with self.assertRaisesRegex(ValueError,'react'):builder.frontend_dependencies(frontend,modules)


class TestRunnerPreflightTests(unittest.TestCase):
    def test_missing_optional_resources_fail_explicitly_and_existing_evidence_is_preserved(self):
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder);record=path/'new-report.json';args=[sys.executable,str(ROOT/'scripts/run_local_tests.py'),'--image-python',sys.executable,'--image-assets-dir',str(path),'--creative-font-assets-dir',str(path),'--record',str(record)]
            missing=subprocess.run(args,capture_output=True,text=True,timeout=10);self.assertEqual(missing.returncode,2);self.assertIn('Optional image resource preflight failed',missing.stderr);self.assertFalse(record.exists())
            record.write_text('existing-evidence');existing=subprocess.run(args,capture_output=True,text=True,timeout=10);self.assertEqual(existing.returncode,2);self.assertIn('existing verification record was preserved',existing.stderr);self.assertEqual(record.read_text(),'existing-evidence')


class WheelCompatibilityTests(unittest.TestCase):
    def test_foreign_cpython_abi_is_rejected_even_if_filename_version_matches(self):
        with tempfile.TemporaryDirectory() as folder:
            wheel=Path(folder)/'aiecfixture-1.0.0-cp311-cp311-manylinux_2_17_x86_64.whl';wheel.write_bytes(b'not-installed')
            with self.assertRaisesRegex(ValueError,'incompatible'):
                builder.compatible_wheels(Path(folder))
