"""Explicit child-process protocol doubles; real inference is verified separately."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from aiec.store import Failure,digest
from aiec.text_runner import TextRunner
from aiec.selling_points import runtime_definition,VERSIONS,LOCK


class TextRunnerProtocolTests(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory();self.addCleanup(t.cleanup);self.assets=Path(t.name);self.runner=TextRunner('operator-python',self.assets,timeout=.2);self.value=dict(text='Explicit fictional product',model=dict(definition=runtime_definition()))
    def run_child(self,mode,check=lambda:None,clock=None):
        def child(argv,**kwargs):
            folder=Path(argv[-1])
            class Process:
                pid=1073741823
                returncode=2 if mode in ['tokens','bad_error'] else 0
                def poll(self):return None if mode in ['timeout','cancel'] else self.returncode
                def wait(self,timeout=None):return self.returncode
            if mode=='bad_error':(folder/'error.json').write_text('[]')
            elif mode=='tokens':(folder/'error.json').write_text(json.dumps(dict(code='input_tokens_exceeded',input_tokens=5000,limit=4096)))
            elif mode=='malformed':(folder/'response.json').write_text('{broken')
            elif mode not in ['timeout','cancel']:
                response=dict(raw='[]',source_sha256=digest(self.value['text'].encode()),model_revision=LOCK['revision'],versions=VERSIONS,device='cpu',threads=8,input_tokens=10,output_tokens=3,load_seconds=.1,total_seconds=.2,ended=mode!='truncated')
                if mode=='wrong_source':response['source_sha256']='0'*64
                (folder/'response.json').write_text(json.dumps(response))
            return Process()
        with patch.object(self.runner,'configured',return_value=True),patch('aiec.text_transport.subprocess.Popen',side_effect=child),patch('aiec.text_transport.os.killpg') as stop:
            if clock:
                with patch('aiec.text_transport.time.monotonic',side_effect=clock):return self.runner.run(self.value,check)
            return self.runner.run(self.value,check)
    def test_invalid_json_wrong_source_and_truncation_are_upstream_failures(self):
        for mode in ['malformed','wrong_source','truncated']:
            with self.subTest(mode=mode),self.assertRaises(Failure) as e:self.run_child(mode)
            self.assertEqual(e.exception.status,502)
    def test_token_limit_is_an_input_failure_without_silent_truncation(self):
        with self.assertRaises(Failure) as e:self.run_child('tokens')
        self.assertEqual(e.exception.status,422);self.assertIn('4096',e.exception.detail)
    def test_explicit_execution_budget_terminates_only_the_invocation_child(self):
        with self.assertRaises(Failure) as e:self.run_child('timeout',clock=[0,0,1000])
        self.assertEqual(e.exception.status,504)
    def test_cancellation_during_child_run_is_not_a_successful_response(self):
        calls=[]
        def check():
            calls.append(1)
            if len(calls)>1:raise Failure(409,'cancelled','version_conflict')
        with self.assertRaises(Failure) as e:self.run_child('cancel',check=check)
        self.assertEqual(e.exception.status,409)

    def test_shared_process_accepts_complete_receipt_and_rejects_malformed_error_record(self):
        self.assertEqual(self.run_child('complete')['raw'],'[]')
        with self.assertRaises(Failure) as error:self.run_child('bad_error')
        self.assertEqual(error.exception.status,502)
