import copy
import json
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch
from fastapi.testclient import TestClient
from aiec.api import create_app
import test_application as fixture


class PolicyVersionsTests(unittest.TestCase):
    def setUp(self):
        self.f=fixture.WorkflowTests(methodName='runTest');self.f.setUp();self.addCleanup(self.f.tearDown)
        self.c,self.base=self.f.client,self.f.base

    def create(self,name='可复用标准化',key=None):
        return self.f.post('/business-policies',dict(name=name,purpose='analytics',definition=dict(kind='standardization',duplicate_keys=['store','variant'],duplicate_mode='merge_exact',transformations=[],imputations=[],unresolved_missing='retain_unknown')),key=key)

    def get(self,identifier,sequence=None,status=200):
        r=self.c.get(self.base+'/business-policies/'+identifier+'?purpose=analytics'+('' if sequence is None else '&version='+str(sequence)));self.assertEqual(r.status_code,status,r.text);return r.json().get('data',r.json())

    def revise(self,read,name='第二草稿',status=200,key=None):
        return self.f.post('/business-policies/'+read['head']['policy_id']+'/versions',dict(expected_version=read['definition']['version'],name=name,definition=read['definition']['definition'],purpose='analytics'),status,key)

    def test_saved_head_and_historical_definition_survive_restart_and_are_not_active(self):
        first=self.create();identifier=first['head']['policy_id'];self.assertEqual(self.get(identifier),first)
        second=self.revise(first);self.assertEqual(second['definition']['version']['revision'],2);self.assertEqual(second['head']['version']['id'],first['head']['version']['id']);self.assertEqual(second['head']['version']['revision'],2);self.assertNotEqual(second['definition']['version']['id'],first['definition']['version']['id']);self.assertIsNone(second['head']['active_definition_version'])
        historical=self.get(identifier,1);self.assertEqual(historical['definition'],first['definition']);self.assertEqual(historical['head'],second['head']);self.assertEqual(self.get(identifier,2),second);self.get(identifier,3,404)
        with TestClient(create_app(self.f.path),base_url='http://127.0.0.1:8787',headers=dict(self.c.headers)) as restarted:
            self.assertEqual(restarted.get(self.base+'/business-policies/'+identifier+'?purpose=analytics&version=1').json()['data'],historical)

    def test_concurrent_expected_version_has_one_winner_and_idempotency_preserves_response(self):
        first=self.create();path=self.base+'/business-policies/'+first['head']['policy_id']+'/versions';body=dict(expected_version=first['definition']['version'],name='并发草稿',definition=first['definition']['definition'],purpose='analytics')
        with ThreadPoolExecutor(max_workers=4) as pool:responses=list(pool.map(lambda n:self.c.post(path,json=body,headers={'Idempotency-Key':'parallel-'+str(n)}),range(6)))
        self.assertEqual(sorted(r.status_code for r in responses),[200,409,409,409,409,409]);winner=next(r.json()['data'] for r in responses if r.status_code==200)
        current=self.get(first['head']['policy_id']);self.assertEqual(current,winner)
        saved=self.revise(current,key='stable');self.assertEqual(self.revise(current,key='stable'),saved);self.revise(current,name='changed',status=409,key='stable')
        self.assertEqual(self.get(first['head']['policy_id'])['definition']['version']['revision'],3)

    def test_invalid_expected_hash_kind_space_and_purpose_do_not_create_versions(self):
        first=self.create();bad=copy.deepcopy(first);bad['definition']['version']['sha256']='0'*64;self.revise(bad,status=409)
        body=dict(expected_version=first['definition']['version'],name='wrong kind',definition=dict(kind='field_mapping',dataset_kind='product',fields=[dict(source_field='id',target=dict(id='id',label='ID',type='identifier',required=True))],identity_fields=['id']),purpose='analytics')
        self.f.post('/business-policies/'+first['head']['policy_id']+'/versions',body,422)
        path='/business-policies/'+first['head']['policy_id'];self.assertEqual(self.c.get('/v1/workspaces/'+self.f.other+path+'?purpose=analytics').status_code,404)
        self.assertEqual(self.c.get(self.base+path+'?purpose=advertising').status_code,403)
        for query in ['purpose=analytics&purpose=analytics','purpose=analytics&version=0','purpose=analytics&extra=1']:
            self.assertEqual(self.c.get(self.base+path+'?'+query).status_code,422)
        self.assertEqual(self.get(first['head']['policy_id']),first)

    def test_rule_list_is_frozen_by_kind_space_and_query_not_latest_heads(self):
        old=self.create('old');self.create('new');self.f.standard_policy()
        url=self.base+'/business-policies?purpose=analytics&kind=standardization&limit=1';r=self.c.get(url);self.assertEqual(r.status_code,200,r.text);page=r.json()['data'];self.assertTrue(page['page']['has_more']);cursor=page['page']['next_cursor']
        updated=self.revise(old);self.create('after-page')
        tail=self.c.get(url+'&cursor='+cursor);self.assertEqual(tail.status_code,200,tail.text);items=tail.json()['data']['items'];next_cursor=tail.json()['data']['page']['next_cursor']
        if next_cursor:items+=self.c.get(url+'&cursor='+next_cursor).json()['data']['items']
        self.assertEqual(len(page['items']+items),3);found=next(i for i in items if i['policy_id']==old['head']['policy_id']);self.assertEqual(found['latest_definition_version'],old['definition']['version']);self.assertNotEqual(found['latest_definition_version'],updated['definition']['version'])
        for suffix in ['&kind=tagging','&limit=2','&purpose=advertising']:
            response=self.c.get(url+'&cursor='+cursor+suffix);self.assertIn(response.status_code,[409,422,403])
        self.assertEqual(self.c.get('/v1/workspaces/'+self.f.other+'/business-policies?purpose=analytics&kind=standardization&limit=1&cursor='+cursor).status_code,409)

    def test_legacy_migration_reuses_returned_head_without_changing_old_objects(self):
        first=self.create(key='legacy-receipt');identifier=first['head']['policy_id']
        with self.f.app.state.store.transaction() as db:
            before=[tuple(r) for r in db.execute('SELECT id,body,content FROM objects ORDER BY id')];db.execute('DELETE FROM policy_versions');db.execute('DELETE FROM policy_heads')
        create_app(self.f.path);create_app(self.f.path)
        self.assertEqual(self.get(identifier),first);self.assertEqual(self.create(key='legacy-receipt'),first)
        with self.f.app.state.store.connection() as db:self.assertEqual([tuple(r) for r in db.execute('SELECT id,body,content FROM objects ORDER BY id')],before)

    def test_revised_draft_never_changes_queued_fixed_rule_or_previous_quality(self):
        source=self.f.imported();ref=self.f.standard_policy();first=self.get(ref['id']);job=self.f.post('/datasets:standardize',dict(source_versions=[source['version']],rule_version=ref,calculation_mode='evaluation',purpose='analytics'),202)
        changed=copy.deepcopy(first);changed['definition']['definition']['imputations'][0]['value']['value']='7';self.revise(changed)
        self.assertTrue(self.f.worker.run_once());result=self.f.result(job)['data'];self.assertEqual(result['provenance']['rule_version'],ref)
        q=self.c.get(self.base+'/artifacts/'+result['changes_artifact']['version']['id']+'/content').json();self.assertTrue(any(c['cell'].get('value')=='0' for r in q['rows'] for c in r['after'] if c['field_id']=='quantity'))

    def test_failed_head_write_rolls_back_definition_and_can_retry_same_command(self):
        first=self.create()
        with self.f.app.state.store.connection() as db:count=db.execute('SELECT count(*) FROM objects').fetchone()[0]
        with patch('aiec.policies.Policies.save_head',side_effect=RuntimeError('simulated interrupted write')):
            with TestClient(self.f.app,base_url='http://127.0.0.1:8787',headers=dict(self.c.headers),raise_server_exceptions=False) as client:
                body=dict(expected_version=first['definition']['version'],name='write failure',definition=first['definition']['definition'],purpose='analytics');r=client.post(self.base+'/business-policies/'+first['head']['policy_id']+'/versions',json=body,headers={'Idempotency-Key':'after-failure'});self.assertEqual(r.status_code,500)
        self.assertEqual(self.get(first['head']['policy_id']),first)
        with self.f.app.state.store.connection() as db:self.assertEqual(db.execute('SELECT count(*) FROM objects').fetchone()[0],count)
        self.assertEqual(self.revise(first,name='write failure',key='after-failure')['definition']['version']['revision'],2)

    def test_seed_without_receipt_migrates_once_and_membership_revocation_blocks_reads(self):
        original=self.create()
        with self.f.app.state.store.transaction() as db:
            value=copy.deepcopy(original['definition']);value.pop('version');seed=self.f.app.state.store.put(db,self.f.workspace,'policy',value)
        create_app(self.f.path);first=self.get(seed['version']['id']);create_app(self.f.path);self.assertEqual(self.get(seed['version']['id']),first)
        fixed='/local/workspaces/'+self.f.workspace+'/business-policy-versions/'+first['definition']['version']['id']+'?purpose=analytics';self.assertEqual(self.c.get(fixed).json()['data'],first)
        with self.f.app.state.store.transaction() as db:db.execute('UPDATE members SET active=0 WHERE workspace=?',(self.f.workspace,))
        self.assertEqual(self.c.get(fixed).status_code,404);self.get(first['head']['policy_id'],status=404)

    def test_foreign_reference_is_rejected_on_save_and_large_version_is_explicit_input_error(self):
        source=self.f.imported();first=self.create();body=dict(name='foreign reference',purpose='analytics',definition=dict(first['definition']['definition'],imputations=[dict(method='median',field_id='amount',reference_snapshot=source['version'])]))
        response=self.c.post('/v1/workspaces/'+self.f.other+'/business-policies',json=body,headers={'Idempotency-Key':'foreign-rule'});self.assertEqual(response.status_code,404)
        self.get(first['head']['policy_id'],10**30,status=422)
