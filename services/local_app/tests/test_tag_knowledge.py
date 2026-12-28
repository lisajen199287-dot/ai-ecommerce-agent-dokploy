import copy
import json
import unittest
import uuid
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch
from datetime import datetime, timezone
from fastapi.testclient import TestClient
from aiec.api import create_app
from aiec.contracts import Contracts
from aiec.profiles import Profiles
from aiec.worker import Worker
import test_profiles as fixture


class TagKnowledgeTests(unittest.TestCase):
    def setUp(self):
        self.f=fixture.ProfilesTests(methodName='runTest');self.f.setUp();self.addCleanup(self.f.doCleanups)
        self.c,self.w,self.base,self.store=self.f.c,self.f.w,self.f.base,self.f.app.state.store
        self.local='/local/workspaces/'+self.w+'/tag-knowledge';self.identifier=str(uuid.uuid4())
        self.payload=dict(name='Fictional repeat consumers',description='Explicit computed facts, not advertising eligibility',snapshot_version=self.f.tags,expected_version=None,calculation_mode='evaluation',purpose='analytics',confirmed_public_or_fictional=True)

    def save(self,payload=None,key=None,status=200):
        r=self.c.put(self.local+'/'+self.identifier+'/versions',json=payload or self.payload,headers={'Idempotency-Key':key or str(uuid.uuid4())});self.assertEqual(r.status_code,status,r.text)
        return r.json()['data'] if status==200 else r.json()

    def retrieve(self,value,query='',limit=20,cursor=None,status=200):
        r=self.c.get(self.local+'/versions/'+value['knowledge']['version']['id']+'/retrieve',params=dict(q=query,limit=limit,**({'cursor':cursor} if cursor else {})));self.assertEqual(r.status_code,status,r.text)
        return r.json()['data'] if status==200 else r.json()

    def maintain(self,value,archived,status=200):
        r=self.c.post(self.local+'/'+self.identifier+'/maintain',json=dict(expected_head=value['head']['version'],archived=archived),headers={'Idempotency-Key':str(uuid.uuid4())});self.assertEqual(r.status_code,status,r.text)
        return r.json()['data'] if status==200 else r.json()

    def test_import_and_retrieve_keep_structured_identity_true_false_and_unknown(self):
        value=self.save();data=self.retrieve(value,'REPeat');self.assertEqual(value['knowledge']['consumer_count'],3)
        self.assertEqual(data['catalogue'][0]['counts'],dict(matched=1,unmatched=1,unknown=1));self.assertEqual(data['knowledge_version'],value['knowledge']['version'])
        records=data['items'];identities=[r['record']['cells'][0]['cell']['value'] for r in records];self.assertEqual(identities,['0001','900719925474099312345','0003'])
        self.assertEqual([r['tags'][0]['cell']['value'] for r in records],[True,False,None]);self.assertEqual(self.retrieve(value,'absent')['items'],[])
        self.assertEqual(self.c.get(self.local).json()['data']['items'][0],value)

    def test_fixed_import_receipt_replays_and_revisions_keep_history(self):
        old=self.save(key='fixed-import');self.assertEqual(self.save(key='fixed-import'),old)
        new=self.save(dict(self.payload,name='Maintained name',expected_version=old['knowledge']['version']));self.assertEqual(new['knowledge']['version']['revision'],2)
        self.retrieve(old,status=409);saved=self.c.get(self.local+'/versions/'+old['knowledge']['version']['id']).json()['data'];self.assertEqual(saved['knowledge'],old['knowledge']);self.assertEqual(saved['head'],new['head'])
        self.save(status=409)

    def test_concurrent_maintenance_uses_expected_version(self):
        old=self.save();payload=dict(self.payload,name='Next',expected_version=old['knowledge']['version'])
        def save(_):return self.c.put(self.local+'/'+self.identifier+'/versions',json=payload,headers={'Idempotency-Key':str(uuid.uuid4())}).status_code
        with ThreadPoolExecutor(max_workers=2) as pool:self.assertEqual(sorted(pool.map(save,range(2))),[200,409])

    def test_archive_unarchive_and_stale_control_preserve_fixed_content(self):
        old=self.save();archived=self.maintain(old,True);self.retrieve(old,status=409);self.maintain(old,False,409)
        restored=self.maintain(archived,False);self.assertEqual(restored['knowledge'],old['knowledge']);self.assertEqual(len(self.retrieve(restored)['items']),3)

    def test_pagination_binds_query_version_identity_and_maintenance(self):
        old=self.save();first=self.retrieve(old,'repeat',1);cursor=first['page']['next_cursor'];self.assertEqual(len(self.retrieve(old,'repeat',1,cursor)['items']),1)
        self.retrieve(old,'',1,cursor,409)
        self.save(dict(self.payload,expected_version=old['knowledge']['version']));self.retrieve(old,'repeat',1,cursor,409)

    def test_wrong_type_hash_context_and_workspace_are_rejected(self):
        self.save(dict(self.payload,snapshot_version=self.f.source),status=422)
        bad=copy.deepcopy(self.payload);bad['snapshot_version']['sha256']='0'*64;self.save(bad,status=409)
        self.save(dict(self.payload,purpose='advertising'),status=422)
        self.save(dict(self.payload,confirmed_public_or_fictional=False),status=422)
        value=self.save();other='/local/workspaces/'+self.f.fixture.other+'/tag-knowledge/versions/'+value['knowledge']['version']['id'];self.assertEqual(self.c.get(other).status_code,404)
        r=self.c.get(self.local,headers={'Authorization':'Bearer absent'});self.assertEqual(r.status_code,401)

    def test_revoked_source_blocks_history_query_and_cached_write(self):
        value=self.save(key='source-import')
        with self.store.transaction() as db:db.execute("UPDATE origins SET origin='quarantined' WHERE id=?",(self.f.source['id'],))
        self.retrieve(value,status=403);self.assertEqual(self.c.get(self.local+'/versions/'+value['knowledge']['version']['id']).status_code,403);self.save(key='source-import',status=403)

    def test_import_failure_rolls_back_object_and_head(self):
        original=self.store.put
        def fail(db,w,kind,*args,**kwargs):
            result=original(db,w,kind,*args,**kwargs)
            if kind=='tag_knowledge':raise RuntimeError('injected failure after knowledge save')
            return result
        with patch.object(self.store,'put',side_effect=fail):
            client=TestClient(self.f.app,base_url='http://127.0.0.1:8787',headers=dict(self.c.headers),raise_server_exceptions=False);self.addCleanup(client.close)
            self.assertEqual(client.put(self.local+'/'+self.identifier+'/versions',json=self.payload,headers={'Idempotency-Key':'atomic-import'}).status_code,500)
        with self.store.connection() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM objects WHERE kind='tag_knowledge'").fetchone()[0],0);self.assertEqual(db.execute('SELECT count(*) FROM tag_knowledge_heads').fetchone()[0],0)
        self.save(key='atomic-import')

    def member_input(self):
        knowledge = self.save()['knowledge']
        snapshot = self.c.get(self.base+'/datasets/'+self.f.tags['id']+'?purpose=analytics').json()['data']['snapshot']
        definition = dict(kind='profile', profile_mode='members', consumer_namespace='test-members',
                          tag_fields=snapshot['fields'], tag_identity_fields=knowledge['identity_fields'])
        rule = self.f.post('/business-policies', dict(name='会员资料画像', purpose='analytics', definition=definition))
        return dict(tag_versions=[self.f.tags], behavior_versions=[], profile_rule_version=rule['definition']['version'],
                    tag_knowledge_version=knowledge['version'], purpose='analytics', calculation_mode='evaluation',
                    schedule=dict(frequency='manual', time_zone='Asia/Shanghai'))

    def test_member_profiles_keep_user_ids_and_tag_evidence_without_inventing_behavior(self):
        payload = self.member_input()
        job = self.f.post('/profiles:refresh', payload, 202)
        quality = self.f.evidence(job)
        self.assertEqual(quality['updated_count'], 3)
        self.assertEqual(quality['tag_knowledge_version'], payload['tag_knowledge_version'])
        self.assertIsNone(quality['window'])
        self.assertTrue(all(r['observed_count'] is None for r in quality['rows']))
        self.assertIn(['0001'], [r['identity'] for r in quality['rows']])
        self.assertEqual(sum(len(r['matched_tags']) for r in quality['rows']), 1)
        self.assertEqual(sum(len(r['unknown_tags']) for r in quality['rows']), 1)

    def test_member_profile_requires_knowledge_and_rejects_unrelated_behavior(self):
        payload = self.member_input()
        self.f.post('/profiles:refresh', dict(payload,behavior_versions=[self.f.tags]), 422)
        del payload['tag_knowledge_version']
        self.f.post('/profiles:refresh', payload, 422)

    def test_member_profile_passes_business_tags_to_audience_preview(self):
        payload = self.member_input()
        result = self.f.fixture.result(self.f.post('/profiles:refresh', payload, 202))
        rules = dict(combine='and', missing='unknown', groups=[dict(combine='and', conditions=[
            dict(field='tag:repeat', operator='eq', value=True, negated=False)])])
        body = dict(name='重复下单用户', profile_version=result['data']['profile_snapshot'], rules=rules,
                    expected_version=None, calculation_mode='evaluation', purpose='analytics')
        save = self.c.put(self.base+'/audiences/'+str(uuid.uuid4())+'/versions', json=body,
                          headers={'Idempotency-Key':str(uuid.uuid4())})
        self.assertEqual(save.status_code, 200, save.text)
        query = dict(audience_version=save.json()['data']['audience_version'],
                     calculation_mode='evaluation', purpose='analytics')
        response = self.c.post(self.base+'/audiences:preview', json=query, headers={'Idempotency-Key':str(uuid.uuid4())})
        self.assertEqual(response.status_code, 200, response.text)
        counts = response.json()['data']['data']
        self.assertEqual(counts['matched']['value'], 1)
        self.assertEqual(counts['unknown']['value'], 1)
        self.assertEqual(counts['eligible']['state'], 'unknown')

    def test_member_profile_plan_can_run_and_pause(self):
        payload = self.member_input()
        payload['schedule'].update(frequency='daily',local_time='09:00')
        job = self.f.post('/profiles:refresh',payload,202)
        profile = self.f.fixture.result(job)['data']['profile_snapshot']
        path = '/local/workspaces/'+self.w+'/profiles/plans'
        plan = self.c.get(path+'?purpose=analytics').json()['data']['items'][0]
        self.assertEqual(plan['latest_profile'],profile)
        self.assertTrue(plan['next_due_at'])
        paused = self.c.post(path+'/'+plan['id']+':pause',json=dict(expected_version=plan['control_version']),
                             headers={'Idempotency-Key':str(uuid.uuid4())})
        self.assertFalse(paused.json()['data']['enabled'])

    def test_profile_worker_consumes_fixed_knowledge_and_tracks_it_in_result(self):
        value=self.save();payload=dict(self.f.setup_payload(),tag_knowledge_version=value['knowledge']['version'])
        job=self.f.post('/profiles:refresh',payload,202);self.assertIn(value['knowledge']['version'],job['input_versions']);data=self.f.fixture.result(job)['data']
        self.assertIn(value['knowledge']['version'],[s['version'] for s in data['provenance']['inputs']]);self.assertEqual(data['updated_count'],3)

    def test_knowledge_change_blocks_queued_profile_without_changing_input(self):
        value=self.save();payload=dict(self.f.setup_payload(),tag_knowledge_version=value['knowledge']['version']);job=self.f.post('/profiles:refresh',payload,202)
        self.save(dict(self.payload,expected_version=value['knowledge']['version'],description='Maintained description'))
        self.f.worker.run_once();r=self.c.get(self.base+'/jobs/'+job['id']).json()['data'];self.assertEqual(r['state'],'failed');self.assertIsNone(r['output_version']);self.assertEqual(r['input_versions'],job['input_versions'])

    def test_archive_during_profile_calculation_rolls_back_publication(self):
        value=self.save();payload=dict(self.f.setup_payload(),tag_knowledge_version=value['knowledge']['version']);job=self.f.post('/profiles:refresh',payload,202);calculate=self.f.worker.profiles.calculate
        def archive(execution,check):
            prepared=calculate(execution,check);self.maintain(value,True);return prepared
        with patch.object(self.f.worker.profiles,'calculate',side_effect=archive):self.f.worker.run_once()
        result=self.c.get(self.base+'/jobs/'+job['id']).json()['data'];self.assertEqual(result['state'],'failed');self.assertIsNone(result['output_version'])
        with self.store.connection() as db:self.assertEqual(db.execute("SELECT count(*) FROM objects WHERE kind='dataset' AND json_extract(body,'$.snapshot.kind')='profile'").fetchone()[0],0)

    def test_scheduled_profile_holds_when_imported_knowledge_is_archived(self):
        value=self.save();payload=dict(self.f.setup_payload('hourly'),tag_knowledge_version=value['knowledge']['version']);clock=[datetime(2026,10,30,12,10,tzinfo=timezone.utc)]
        profiles=Profiles(self.store,Contracts(),lambda:clock[0])
        with self.store.transaction() as db:
            actor=self.store.context(db)['actor'];job=profiles.submit(db,actor,self.w,payload,profiles.prepare(db,self.w,payload,actor))
        worker=Worker(self.store,profile_clock=lambda:clock[0]);self.assertTrue(worker.run_once())
        current=self.c.get('/local/workspaces/'+self.w+'/profiles/plans?purpose=analytics').json()['data']['items'][0];self.assertEqual(current['status'],'waiting');previous=current['latest_profile']
        self.maintain(value,True);clock[0]=datetime.fromisoformat(current['next_due_at']);worker.run_once()
        current=self.c.get('/local/workspaces/'+self.w+'/profiles/plans?purpose=analytics').json()['data']['items'][0];self.assertEqual(current['status'],'needs_attention');self.assertEqual(current['latest_profile'],previous)

    def test_source_revocation_blocks_derived_profile_results_rows_and_artifact(self):
        value=self.save();payload=dict(self.f.setup_payload(),tag_knowledge_version=value['knowledge']['version']);job=self.f.post('/profiles:refresh',payload,202);data=self.f.fixture.result(job)['data']
        dataset=self.c.get(self.base+'/datasets/'+data['profile_snapshot']['id']+'?purpose=analytics').json()['data']['snapshot'];artifact=dataset['quality_artifact']['version']['id']
        with self.store.transaction() as db:db.execute("UPDATE origins SET origin='quarantined' WHERE id=?",(self.f.source['id'],))
        for path in [self.base+'/jobs/'+job['id']+'/result',self.base+'/datasets/'+data['profile_snapshot']['id']+'?purpose=analytics',self.base+'/datasets/'+data['profile_snapshot']['id']+'/records?purpose=analytics',self.base+'/artifacts/'+artifact+'/content']:
            self.assertEqual(self.c.get(path).status_code,403,path)

    def test_wrong_profile_dataset_and_revoked_read_capability_cannot_use_library(self):
        value=self.save();payload=dict(self.f.setup_payload(),tag_knowledge_version=value['knowledge']['version'],tag_versions=[self.f.source]);self.f.post('/profiles:refresh',payload,422)
        with self.store.transaction() as db:db.execute("UPDATE policy_permissions SET active=0 WHERE workspace=? AND capability='policy.read'",(self.w,))
        self.retrieve(value,status=403);payload['tag_versions']=[self.f.tags];self.f.post('/profiles:refresh',payload,403)

    def test_restart_keeps_knowledge_and_does_not_restore_revoked_permissions(self):
        value=self.save();app=create_app(self.f.fixture.folder.name);client=TestClient(app,base_url='http://127.0.0.1:8787',headers={'X-AIEC-Local':'1'});self.addCleanup(client.close);session=client.post('/local/session').json();client.headers['Authorization']='Bearer '+session['token'];r=client.get(self.local+'/versions/'+value['knowledge']['version']['id']);self.assertEqual(r.status_code,200,r.text);self.assertEqual(r.json()['data'],value)
        with self.store.transaction() as db:db.execute("UPDATE policy_permissions SET active=0 WHERE workspace=? AND capability='policy.read'",(self.w,))
        again=TestClient(create_app(self.f.fixture.folder.name),base_url='http://127.0.0.1:8787',headers=dict(client.headers));self.addCleanup(again.close);self.assertEqual(again.get(self.local).status_code,403)


if __name__=='__main__':unittest.main()
