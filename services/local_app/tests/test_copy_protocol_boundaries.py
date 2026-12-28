"""Malformed authoring responses must not become a successful copy set."""
import json
import unittest
import test_copy_generation as fixture
from aiec.copy_codec import parse_copy
from aiec.store import Failure


class CopyProtocolBoundaryTests(unittest.TestCase):
    def test_duplicate_fields_cannot_silently_shadow_a_model_statement(self):
        pair=dict(language='en',style='rational')
        with self.assertRaises(Failure) as error:
            parse_copy('{"language":"en","style":"rational","headline":"Source","body":"unsupported first statement","body":"second statement"}',pair)
        self.assertEqual(error.exception.status,502)

    def test_nontext_nonfinite_invalid_unicode_and_oversized_raw_are_protocol_failures(self):
        pair=dict(language='en',style='rational')
        for raw in [None,b'{}','{"language":"en","style":"rational","headline":"h","body":NaN}',json.dumps(dict(**pair,headline='h',body='\ud800')),json.dumps(dict(**pair,headline='h',body=' '*70000))]:
            with self.subTest(type=type(raw).__name__,size=len(raw) if raw is not None else 0):
                with self.assertRaises(Failure) as error:parse_copy(raw,pair)
                self.assertEqual(error.exception.status,502)

    def test_shadowed_response_is_saved_raw_but_whole_group_fails_and_retry_is_explicit(self):
        f=fixture.CopyGenerationTests('runTest');f.setUp();self.addCleanup(f.doCleanups)
        class Shadowed(fixture.CopyProcessDouble):
            def run(self,*args):
                response=super().run(*args)
                if self.calls==2:response['raw']=response['raw'].replace('"body":','"body":"untrusted shadow", "body":',1)
                return response
        job=f.queue(key='duplicate-output');done=f.runjob(job,Shadowed())
        self.assertEqual(done['state'],'failed');self.assertIsNone(done['output_version']);self.assertEqual(f.count('copy'),0)
        attempt=f.attempt(job);self.assertEqual(len(attempt['responses']),2)
        raw=f.c.get(f.base+'/artifacts/'+attempt['responses'][1]['raw_response']['version']['id']+'/content').json()
        self.assertIn('"body":"untrusted shadow", "body":',raw['raw'])
        self.assertEqual(f.queue(key='duplicate-output')['id'],job['id'])
        retry=f.f.f.post('/jobs/'+job['id']+':retry',dict(expected_revision=done['revision']))
        self.assertEqual(f.runjob(retry)['state'],'succeeded');self.assertEqual(f.attempt(job),attempt)
