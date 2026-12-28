"""Original scenario seam: actual storage/worker/outbox, doubled model process only."""
import copy
import json
import unittest

from aiec.scenario_demand import definition, parse, parse_objects
from aiec.store import Failure, digest, encode
from aiec.selling_points import LOCK, VERSIONS
import test_scenarios as scenario_fixture


class Transport:
    def __init__(self, raw='[{"label":"possible"},{"label":"unknown"}]', hook=None):
        self.raw, self.hook, self.calls = raw, hook, []

    def run(self, text, model, check):
        self.calls.append(text)
        check()
        if self.hook:
            self.hook()
        check()
        return dict(raw=self.raw, source_sha256=digest(text.encode()), model_revision=LOCK['revision'],
            versions=VERSIONS, device='cpu', threads=8, input_tokens=200, output_tokens=10,
            load_seconds=.1, total_seconds=.2, ended=True)


class ScenarioDemandTests(unittest.TestCase):
    def setUp(self):
        self.f = scenario_fixture.ScenarioTests(methodName='runTest')
        self.f.setUp()
        self.addCleanup(self.f.doCleanups)
        self.f.inputs()
        self.c, self.w, self.base = self.f.c, self.f.w, self.f.base
        fixture = self.f.f.fixture
        csv = 'store,variant,title\nFICT,0007,Outdoor camping mug\n'
        upload = self.c.post(self.base+'/artifacts', files={'file': ('product.csv', csv, 'text/csv')},
            data={'purpose': 'source_data'}, headers={'Idempotency-Key': 'product-upload'})
        self.assertEqual(upload.status_code, 200, upload.text)
        mapping = fixture.post('/business-policies', dict(name='Explicit fictional product', purpose='analytics',
            definition=dict(kind='field_mapping', dataset_kind='product', identity_fields=['store','variant'],
                fields=[dict(source_field=k,target=dict(id=k,label=k,type='text' if k=='title' else 'identifier',required=False)) for k in ['store','variant','title']])) )['definition']['version']
        source = fixture.result(fixture.post('/datasets', dict(name='Fictional product source',dataset_kind='product',
            source=dict(mode='artifact',artifact_version=upload.json()['data']['version']),mapping_version=mapping,purpose='analytics',maximum_records=500),202))['snapshot']['version']
        row = self.c.get(self.base+'/datasets/'+source['id']+'/records?purpose=analytics').json()['data']['items'][0]
        r = self.c.post('/local/workspaces/'+self.w+'/selling-points/products', json=dict(source_version=source,
            record_id=row['record_id'],title_field='title',details_field=None,url_field=None),headers={'Idempotency-Key':'fixed-product'})
        self.assertEqual(r.status_code,200,r.text)
        self.product = r.json()['data']['product']['version']
        self.product_source = source
        with self.f.app.state.store.transaction() as db:
            db.execute("INSERT OR REPLACE INTO settings VALUES('text_runtime',?)", (encode(dict(enabled=True)),))
        self.config = dict(need='A portable drink container for outdoor use',product_version=self.product,
            profile_fields=['behavior:window_count'],model_sha256=digest(definition()))

    def rule(self, **patch):
        p=copy.deepcopy(self.f.rule_payload)
        p.update(scenario_id=self.f.rule['scenario_id'],expected_version=self.f.rule['version'])
        p['definition']['demand_prediction']=dict(self.config,**patch)
        rule=self.f.post('/rules',p)
        self.f.payload['rule_version']=rule['version']
        return rule

    def execute(self, transport):
        self.f.f.worker.copy_transport=transport
        self.f.f.fixture.worker=self.f.f.worker
        return self.f.evaluate()

    def test_model_candidates_gate_targets_without_claiming_facts_or_leaking_identity(self):
        self.rule();t=Transport();v=self.execute(t)
        report=self.c.get(self.base+'/artifacts/'+v['report']['version']['id']+'/content').json()
        self.assertEqual(v['matched_count'],1)
        self.assertEqual([r['demand_prediction']['state'] for r in report['rows']],['possible','unknown'])
        self.assertEqual(report['demand_prediction'],'local_model_candidate_only')
        self.assertTrue(all(not r['demand_prediction']['is_fact'] for r in report['rows']))
        self.assertEqual(len(t.calls),1)
        for identity in ['0001','900719925474099312345','consumer_identity','event_key']:
            self.assertNotIn(identity,t.calls[0])
        queued=self.f.dispatch();self.assertEqual(len(queued['items']),1)
        self.assertTrue(self.f.f.worker.run_once());self.assertEqual(self.f.receiver_count(),1)

    def test_prediction_protocol_rejects_bad_shape_and_preserves_raw_before_failure(self):
        self.rule();t=Transport('[{"label":"possible"}]');self.f.f.worker.copy_transport=t
        job=self.f.f.fixture.post('/scenarios:evaluate',self.f.payload,202)
        self.assertTrue(self.f.f.worker.run_once())
        done=self.c.get(self.base+'/jobs/'+job['id']).json()['data']
        self.assertEqual(done['state'],'failed');self.assertIsNone(done['output_version'])
        attempt=self.c.get(self.f.local+'/prediction-attempts/'+job['id'])
        self.assertEqual(attempt.status_code,200,attempt.text)
        self.assertEqual(attempt.json()['data']['response']['raw'],'[{"label":"possible"}]')
        self.assertEqual(self.f.receiver_count(),0)

    def test_unknown_and_unlikely_are_not_sent_and_cached_result_never_runs_the_model_again(self):
        self.rule();t=Transport('[{"label":"unknown"},{"label":"unlikely"}]');v=self.execute(t)
        self.assertEqual(v['matched_count'],0)
        self.f.dispatch(status=409)
        replay=self.c.post(self.base+'/scenarios:evaluate',json=self.f.payload,
            headers={'Idempotency-Key':'evaluate'})
        self.assertEqual(replay.status_code,202,replay.text)
        self.assertEqual(replay.json()['data']['id'],self.f.job['id'])
        self.assertEqual(len(t.calls),1)
        self.assertEqual(self.f.receiver_count(),0)

    def test_attempt_is_hidden_after_source_withdrawal_and_from_another_workspace(self):
        self.rule();self.execute(Transport())
        path='/scenarios/prediction-attempts/'+self.f.job['id']
        other=self.f.f.fixture.other
        self.assertEqual(self.c.get('/local/workspaces/'+other+path).status_code,404)
        with self.f.app.state.store.transaction() as db:
            db.execute("UPDATE origins SET origin='quarantined' WHERE id=?",(self.product_source['id'],))
        self.assertEqual(self.c.get('/local/workspaces/'+self.w+path).status_code,403)

    def test_prediction_disallows_identity_fields_and_changed_model_before_queue(self):
        rule=self.rule(profile_fields=['consumer_id'])
        self.f.f.fixture.post('/scenarios:evaluate',self.f.payload,422)
        p=copy.deepcopy(self.f.rule_payload);p.update(scenario_id=rule['scenario_id'],expected_version=rule['version'])
        p['definition']['demand_prediction']=dict(self.config,model_sha256='0'*64)
        self.f.post('/rules',p,409)

    def test_prediction_source_withdrawal_stops_publication_and_preserves_no_dispatch(self):
        self.rule()
        def revoke():
            with self.f.app.state.store.transaction() as db:
                db.execute("UPDATE origins SET origin='quarantined' WHERE id=?",(self.product['id'],))
        self.f.f.worker.copy_transport=Transport(hook=revoke)
        job=self.f.f.fixture.post('/scenarios:evaluate',self.f.payload,202)
        self.f.f.worker.run_once()
        self.assertEqual(self.c.get(self.base+'/jobs/'+job['id']).status_code,403)
        self.assertEqual(self.f.receiver_count(),0)


class PredictionProtocolTests(unittest.TestCase):
    def test_actual_object_response_has_explicit_v2_protocol_and_legacy_stays_strict(self):
        raw='[{"label":"possible"}]'
        self.assertEqual(parse_objects(raw,1),['possible'])
        with self.assertRaises(Failure):parse(raw,1)
        for bad in ['["possible"]','[{"label":"possible","score":1}]','[{"label":true}]','[{"label":"bought"}]','[{"label":"unknown"},{"label":"possible"}]','[{"label":"unlikely","label":"possible"}]']:
            with self.assertRaises(Failure):parse_objects(bad,1)

    def test_only_complete_ordered_enum_array_is_accepted(self):
        self.assertEqual(parse('["possible","unknown","unlikely"]',3),['possible','unknown','unlikely'])
        for value in ['null','{"0":"possible"}','[true]','["bought"]','["possible","unknown"]','["possible"] trailing']:
            with self.assertRaises(Failure):parse(value,1)
