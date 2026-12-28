"""Native producer→seed→Lookalike API/worker tests; all records fictional."""
import unittest
import test_profiles

class LookalikeTests(unittest.TestCase):
    def setUp(self):
        self.f=test_profiles.ProfilesTests(methodName='runTest');self.f.setUp();self.addCleanup(self.f.doCleanups)
        self.c,self.app,self.w,self.base=self.f.c,self.f.app,self.f.w,self.f.base
        self.local='/local/workspaces/'+self.w+'/lookalikes'

    def test_native_setup_requires_real_registered_local_authority(self):
        r=self.c.get(self.local+'/setup');self.assertEqual(r.status_code,200,r.text)
        self.assertTrue(r.json()['data']['evaluation_only'])

    def setup_inputs(self,seed_csv='consumer_id\n0001\n',namespace='explicit-fictional-consumers'):
        payload=self.f.setup_payload();self.profile=self.f.fixture.result(self.f.post('/profiles:refresh',payload,202))['data']['profile_snapshot']
        seed_local='/local/workspaces/'+self.w+'/seeds';setup=self.c.get(seed_local+'/setup').json()['data'];self.authority=setup['usage_policy_ref']
        r=self.c.post(seed_local+'/knowledge-bases',json=dict(name='Fictional similarity seeds',consumer_namespace=namespace,identity_fields=['consumer_id'],usage_policy_ref=self.authority),headers={'Idempotency-Key':'look-seed-kb'});self.assertEqual(r.status_code,200,r.text);kb=r.json()['data']
        r=self.c.post(self.base+'/artifacts',files={'file':('fictional-seeds.csv',seed_csv,'text/csv')},data={'purpose':'seed'},headers={'Idempotency-Key':'look-seed-file'});self.assertEqual(r.status_code,200,r.text)
        seed=self.f.fixture.result(self.f.post('/seed-imports',dict(file=r.json()['data'],knowledge_base_version=kb['version'],mapping_version=self.f.mapping,usage_policy_ref=self.authority,calculation_mode='evaluation',purpose='analytics'),202))['data']['seed_version']
        self.seed=seed
        self.feature_payload=dict(name='Observed order feature',seed_profile_version=self.profile,candidate_pool=self.profile,features=[dict(field_id='orders',weight='1',range_min='0',range_max='10')])
        self.feature=self.local_post('/features',self.feature_payload)
        self.algorithm=self.local_post('/algorithms',dict(name='Fixed nearest seed',minimum_similarity='0.7',minimum_coverage='1'))
        self.payload=dict(seed_version=seed,candidate_pool=self.profile,feature_version=self.feature['version'],algorithm_version=self.algorithm['version'],maximum_count=10,exclude_seed=True,usage_policy_ref=self.authority,calculation_mode='evaluation',purpose='analytics')
        return self.payload

    def local_post(self,path,payload,status=200,key=None):
        import uuid
        import json
        if path=='/algorithms' and 'processing_version' not in payload:payload=dict(payload,processing_version=self.c.get(self.local+'/setup').json()['data']['processing_version'])
        r=self.c.post(self.local+path,content=json.dumps(payload,ensure_ascii=True),headers={'Content-Type':'application/json','Idempotency-Key':key or str(uuid.uuid4())});self.assertEqual(r.status_code,status,r.text);return r.json().get('data',r.json())

    def test_actual_profiles_and_seed_knowledge_base_expand_to_a_fixed_downloadable_package(self):
        p=self.setup_inputs();job=self.f.post('/lookalikes:expand',p,202);done=self.f.fixture.result(job);data=done['data']
        r=self.c.get(self.local+'/results/'+data['expansion_version']['id']);self.assertEqual(r.status_code,200,r.text);saved=r.json()['data'];self.assertEqual(saved['job_id'],job['id']);self.assertEqual(saved['selected_count'],1)
        package=self.c.get(self.base+'/artifacts/'+data['artifact']['version']['id']+'/content').json()
        self.assertEqual([m['identity'] for m in package['members']],[['900719925474099312345']]);self.assertEqual(package['members'][0]['similarity']['decimal'],'0.800000000000');self.assertEqual(package['members'][0]['similarity']['numerator'],'4');self.assertEqual(package['members'][0]['similarity']['denominator'],'5')
        self.assertEqual(package['members'][0]['closest_seed'],['0001']);self.assertTrue(package['evaluation_only']);self.assertEqual(package['advertising_eligibility'],'unverified')
        report=self.c.get(self.base+'/artifacts/'+saved['validation_artifact']['version']['id']+'/content').json();self.assertEqual((report['usable_seed_count'],report['excluded_seed_count'],report['selected_count'],report['unknown_count']),(1,1,1,1))
        quality=next(m for m in data['evaluations'] if m['key']=='business_effectiveness');self.assertEqual(quality['value']['state'],'unknown');self.assertIsNone(quality['value']['value']);self.assertEqual(quality['window']['state'],'unknown');self.assertIsNone(quality['denominator'])

    def run_expansion(self,key=None,payload=None):
        import uuid
        r=self.c.post(self.base+'/lookalikes:expand',json=payload or self.payload,headers={'Idempotency-Key':key or str(uuid.uuid4())});self.assertEqual(r.status_code,202,r.text);job=r.json()['data'];self.assertTrue(self.f.worker.run_once());done=self.c.get(self.base+'/jobs/'+job['id']);self.assertEqual(done.status_code,200,done.text);return job,done.json()['data']

    def test_default_or_advertising_context_is_denied_before_queue_or_cached_response(self):
        p=self.setup_inputs();job,_=self.run_expansion('same')
        for change in [dict(calculation_mode='business'),dict(purpose='advertising')]:
            r=self.c.post(self.base+'/lookalikes:expand',json=dict(p,**change),headers={'Idempotency-Key':'same'});self.assertEqual(r.status_code,403,r.text)
        p=dict(p);p.pop('calculation_mode');p.pop('purpose');r=self.c.post(self.base+'/lookalikes:expand',json=p,headers={'Idempotency-Key':'default'});self.assertEqual(r.status_code,403,r.text)
        r=self.c.post(self.base+'/lookalikes:expand',json=self.payload,headers={'Idempotency-Key':'same'});self.assertEqual(r.status_code,202,r.text);self.assertEqual(r.json()['data']['id'],job['id'])

    def test_fixed_feature_type_identity_namespace_and_reference_guards(self):
        import copy
        self.setup_inputs()
        for field in ['consumer_id','missing']:
            p=copy.deepcopy(self.feature_payload);p['features'][0]['field_id']=field;self.local_post('/features',p,422)
        p=copy.deepcopy(self.feature_payload);p['features'][0]['range_max']='0';self.local_post('/features',p,422)
        for patch in [dict(seed_profile_version=self.f.source),dict(candidate_pool=self.f.tags)]:self.local_post('/features',dict(self.feature_payload,**patch),422)
        bad=dict(self.payload,feature_version=dict(self.feature['version'],sha256='0'*64));self.f.post('/lookalikes:expand',bad,409)
        p=dict(self.payload,seed_version=self.profile);self.f.post('/lookalikes:expand',p,404)
        other='/v1/workspaces/'+self.f.fixture.other
        self.assertEqual(self.c.post(other+'/lookalikes:expand',json=self.payload,headers={'Idempotency-Key':'foreign'}).status_code,404)

    def test_names_and_algorithm_boundaries_reject_invalid_metadata(self):
        self.setup_inputs()
        for name in [' ','bad\0name','bad\ud800name']:
            self.local_post('/algorithms',dict(name=name,minimum_similarity='0.7',minimum_coverage='1'),422)
            self.local_post('/features',dict(self.feature_payload,name=name),422)
        for threshold,coverage in [('1.1','1'),('0.7','0'),('NaN','1'),('0.7','2')]:self.local_post('/algorithms',dict(name='invalid',minimum_similarity=threshold,minimum_coverage=coverage),422)

    def test_transitive_source_withdrawal_blocks_data_and_cached_create_submit_but_keeps_safe_control_metadata(self):
        self.setup_inputs();feature=self.local_post('/features',self.feature_payload,key='fixed-features');job,done=self.run_expansion('fixed-expand');saved=self.c.get(self.local+'/results/'+done['output_version']['id']).json()['data']
        with self.app.state.store.transaction() as db:db.execute("UPDATE origins SET origin='quarantined' WHERE id=?",(self.f.source['id'],))
        self.local_post('/features',self.feature_payload,403,'fixed-features');self.f.post('/lookalikes:expand',self.payload,403)
        for path in [self.local+'/results/'+saved['version']['id'],self.local+'/attempts/'+job['id'],self.base+'/jobs/'+job['id'],self.base+'/jobs/'+job['id']+'/result','/local/workspaces/'+self.w+'/jobs?ids='+job['id'],self.base+'/artifacts/'+saved['artifact']['version']['id']+'/content',self.base+'/artifacts/'+saved['validation_artifact']['version']['id']+'/content']:
            r=self.c.get(path);self.assertEqual(r.status_code,403,(path,r.text))
        page=self.c.get(self.local+'/results').json()['data'];self.assertEqual(page['items'],[]);self.assertTrue(page['unavailable_history'])
        control=self.c.get(self.local+'/jobs?ids='+job['id']);self.assertEqual(control.status_code,200,control.text);summary=control.json()['data']['items'][0];self.assertFalse({'input_versions','output_version','artifact','selected_count'}&set(summary))

    def test_output_artifact_withdrawal_is_not_bypassed_by_job_or_result_metadata(self):
        self.setup_inputs();job,done=self.run_expansion();saved=self.c.get(self.local+'/results/'+done['output_version']['id']).json()['data']
        with self.app.state.store.transaction() as db:db.execute("UPDATE origins SET origin='quarantined' WHERE id=?",(saved['artifact']['version']['id'],))
        self.assertEqual(self.c.get(self.base+'/jobs/'+job['id']).status_code,403)
        self.assertEqual(self.c.get(self.base+'/jobs/'+job['id']+'/result').status_code,403)
        self.assertEqual(self.c.get(self.local+'/results/'+saved['version']['id']).status_code,403)

    def test_org_permission_withdrawal_persists_after_reinitialization(self):
        from aiec.api import create_app
        self.setup_inputs();job,done=self.run_expansion()
        with self.app.state.store.transaction() as db:db.execute('UPDATE policy_permissions SET active=0 WHERE workspace=?',(self.w,))
        self.assertEqual(self.c.get(self.local+'/setup').status_code,403);self.assertEqual(self.c.get(self.base+'/jobs/'+job['id']).status_code,403)
        create_app(self.f.fixture.folder.name)
        self.assertEqual(self.c.get(self.local+'/setup').status_code,403)

    def test_cancel_then_retry_creates_a_real_new_job_with_the_same_fixed_inputs(self):
        self.setup_inputs();job=self.f.post('/lookalikes:expand',self.payload,202)
        cancelled=self.f.post('/jobs/'+job['id']+':cancel',dict(expected_revision=job['revision']))
        old=self.c.get(self.base+'/jobs/'+job['id']).json()['data'];self.assertEqual(old['state'],'cancelled')
        retry=self.f.post('/jobs/'+job['id']+':retry',dict(expected_revision=old['revision']));self.assertEqual(retry['retry_of'],job['id']);self.assertEqual(retry['input_versions'],job['input_versions']);result=self.f.fixture.result(retry);self.assertIn('expansion_version',result['data'])

    def test_transient_failure_retry_and_corrupt_intermediate_never_publish_a_package(self):
        from unittest.mock import patch
        self.setup_inputs();before=0
        with patch.object(self.f.worker.lookalike,'calculate',side_effect=RuntimeError('transient')):
            job,done=self.run_expansion()
        self.assertEqual(done['state'],'failed');retry=self.f.post('/jobs/'+job['id']+':retry',dict(expected_revision=done['revision']));self.f.fixture.result(retry)
        calculate=self.f.worker.lookalike.calculate
        def corrupt(context,check):
            prepared=calculate(context,check);prepared['selected'][0]['identity']=['INVENTED'];return prepared
        with patch.object(self.f.worker.lookalike,'calculate',side_effect=corrupt):bad,failed=self.run_expansion()
        self.assertEqual(failed['state'],'failed');self.assertEqual(failed['problems'][0]['status'],502);self.assertIsNone(failed['output_version'])
        with self.app.state.store.connection() as db:self.assertEqual(db.execute("SELECT count(*) FROM objects WHERE kind='lookalike_result'").fetchone()[0],1)

    def test_zero_matched_seed_profiles_fail_with_a_complete_ledger_and_no_result(self):
        self.setup_inputs(seed_csv='consumer_id\nNOT-IN-PROFILES\n');job,done=self.run_expansion();self.assertEqual(done['state'],'failed');self.assertIsNone(done['output_version']);attempt=self.c.get(self.local+'/attempts/'+job['id']).json()['data'];self.assertEqual(attempt['state'],'failed');self.assertIsNotNone(attempt['report']);report=self.c.get(self.base+'/artifacts/'+attempt['report']['version']['id']+'/content').json();self.assertEqual(report['usable_seed_count'],0);self.assertEqual(report['missing_seeds'][0]['identity'],['NOT-IN-PROFILES'])

    def test_distinct_actual_profile_producers_do_not_require_seed_to_occur_in_candidate_pool(self):
        self.setup_inputs();seed_profile=self.profile
        original_tags=self.c.get(self.base+'/datasets/'+self.f.tags['id']+'?purpose=analytics').json()['data']['snapshot']
        candidate_source,_,_=self.f.fixture.source('consumer_id,orders,country,at\n900719925474099312345,1,DE,2026-10-30T10:00:00Z\n',self.f.mapping)
        self.f.tags=self.f.fixture.result(self.f.fixture.calculate([candidate_source],original_tags['provenance']['rule_version']))['data']['tag_snapshot']
        candidate_profile=self.f.fixture.result(self.f.post('/profiles:refresh',self.f.setup_payload(),202))['data']['profile_snapshot']
        feature=self.local_post('/features',dict(self.feature_payload,seed_profile_version=seed_profile,candidate_pool=candidate_profile))
        p=dict(self.payload,feature_version=feature['version'],candidate_pool=candidate_profile)
        job,done=self.run_expansion(payload=p);self.assertEqual(done['state'],'succeeded')
        saved=self.c.get(self.local+'/results/'+done['output_version']['id']).json()['data'];package=self.c.get(self.base+'/artifacts/'+saved['artifact']['version']['id']+'/content').json()
        self.assertEqual([(m['identity'],m['closest_seed'],m['similarity']['numerator'],m['similarity']['denominator']) for m in package['members']],[(['900719925474099312345'],['0001'],'9','10')])
        self.assertFalse(package['members'][0]['is_seed'])

    def test_seed_namespace_mismatch_and_stale_algorithm_environment_are_rejected_before_queue(self):
        self.setup_inputs(namespace='another-explicit-namespace');self.f.post('/lookalikes:expand',self.payload,422)
        old=dict(self.algorithm['processing_version'],sha256='0'*64)
        self.local_post('/algorithms',dict(name='Stale implementation',minimum_similarity='0.7',minimum_coverage='1',processing_version=old),409)

    def test_expired_and_byte_corrupted_transitive_input_artifacts_are_never_replayed(self):
        import json
        self.setup_inputs();job,done=self.run_expansion('immutable-input')
        seed=self.c.get('/local/workspaces/'+self.w+'/seeds/versions/'+self.seed['id']).json()['data'];identifier=seed['file']['version']['id']
        with self.app.state.store.transaction() as db:
            row=db.execute('SELECT body,content FROM objects WHERE id=?',(identifier,)).fetchone();original=json.loads(row[0]);changed=dict(original,expires_at='2000-01-01T00:00:00Z');db.execute('UPDATE objects SET body=? WHERE id=?',(json.dumps(changed),identifier))
        self.assertEqual(self.c.get(self.base+'/jobs/'+job['id']).status_code,409)
        with self.app.state.store.transaction() as db:db.execute('UPDATE objects SET body=?,content=? WHERE id=?',(row[0],b'X'+bytes(row[1])[1:],identifier))
        self.assertEqual(self.c.get(self.base+'/jobs/'+job['id']+'/result').status_code,409)
        self.f.post('/lookalikes:expand',self.payload,409)

    def test_real_cancel_during_pairwise_work_fences_publication_without_holding_a_write_lock(self):
        from unittest.mock import patch
        self.setup_inputs();job=self.f.post('/lookalikes:expand',self.payload,202);calculate=self.f.worker.lookalike.calculate;checks=[0]
        def interrupted(context,check):
            def current():
                checks[0]+=1
                if checks[0]==3:
                    j=self.c.get(self.base+'/jobs/'+job['id']).json()['data'];self.f.post('/jobs/'+job['id']+':cancel',dict(expected_revision=j['revision']))
                check()
            return calculate(context,current)
        with patch.object(self.f.worker.lookalike,'calculate',side_effect=interrupted):self.assertTrue(self.f.worker.run_once())
        done=self.c.get(self.base+'/jobs/'+job['id']).json()['data'];self.assertEqual(done['state'],'cancelled');self.assertIsNone(done['output_version']);self.assertGreaterEqual(checks[0],3)
        self.assertEqual(self.c.get(self.local+'/attempts/'+job['id']).json()['data']['state'],'cancelled')
