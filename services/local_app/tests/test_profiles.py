import unittest
import copy
import json
from datetime import datetime, timedelta, timezone
from aiec.profiles import Profiles
from aiec.profile_plans import ProfilePlans
from aiec.contracts import Contracts
from aiec.store import Failure
from aiec.worker import Worker
from unittest.mock import patch
from concurrent.futures import ThreadPoolExecutor
import test_tagging as tags_fixture
from test_tagging import tag,condition


class ProfilesTests(unittest.TestCase):
    def setUp(self):
        self.fixture=tags_fixture.TaggingTests(methodName='runTest');self.fixture.setUp();self.addCleanup(self.fixture.tearDown)
        self.c,self.app,self.base,self.w,self.worker=self.fixture.c,self.fixture.app,self.fixture.base,self.fixture.w,self.fixture.worker
        self.source,self.mapping,_=self.fixture.source();rule=self.fixture.policy([tag('repeat',condition('orders','gte','2'))])
        self.tags=self.fixture.result(self.fixture.calculate([self.source],rule))['data']['tag_snapshot']

    def post(self,*args):return self.fixture.post(*args)

    def behavior(self,csv=None,mapping=None):
        csv=csv or 'event_id,consumer_id,event_type,category,at\ne1,0001,product_view,outdoor,2026-10-29T10:00:00Z\ne2,0001,product_view,outdoor,2026-10-30T12:00:00Z\ne3,0003,offer_question,,\n'
        self.fixture.n+=1;r=self.c.post(self.base+'/artifacts',files={'file':('behavior.csv',csv,'text/csv')},data={'purpose':'source_data'},headers={'Idempotency-Key':'profile-events-'+str(self.fixture.n)});self.assertEqual(r.status_code,200,r.text)
        mapping=mapping or self.post('/business-policies',dict(name='明确虚构行为映射',purpose='analytics',definition=dict(kind='field_mapping',dataset_kind='behavior',identity_fields=['event_id'],fields=[dict(source_field=k,target=dict(id=k,label=k,type='identifier' if k.endswith('_id') else 'text',required=False)) for k in ['event_id','consumer_id','event_type','category','at']])))['definition']['version']
        raw=self.fixture.result(self.post('/datasets',dict(name='明确虚构行为',dataset_kind='behavior',source=dict(mode='artifact',artifact_version=r.json()['data']['version']),mapping_version=mapping,purpose='analytics',maximum_records=500),202))['snapshot']['version']
        standard=self.post('/business-policies',dict(name='明确行为时间',purpose='analytics',definition=dict(kind='standardization',duplicate_keys=['event_id'],duplicate_mode='merge_exact',transformations=[dict(field_id='at',operation='parse_timestamp')],imputations=[],unresolved_missing='retain_unknown')))['definition']['version']
        return self.fixture.result(self.post('/datasets:standardize',dict(source_versions=[raw],rule_version=standard,calculation_mode='evaluation',purpose='analytics'),202))['data']['dataset_version']

    def rule(self,behavior,*,data_as_of=None):
        snapshot=lambda ref:self.c.get(self.base+'/datasets/'+ref['id']+'?purpose=analytics').json()['data']['snapshot']
        start,end='2026-10-01T00:00:00Z','2026-10-30T12:00:00Z'
        definition=dict(kind='profile',consumer_namespace='explicit-fictional-consumers',event_namespace='explicit-fictional-events',tag_fields=snapshot(self.tags)['fields'],tag_identity_fields=['consumer_id'],behavior_fields=snapshot(behavior)['fields'],behavior_identity_fields=['event_id'],behavior_consumer_fields=['consumer_id'],event_type_field='event_type',event_time_field='at',event_category_field='category',window=dict(start=start,end=end),data_as_of=data_as_of or end,coverage=dict(state='complete',start=start,end=end))
        return self.post('/business-policies',dict(name='明确关联与覆盖规则',purpose='analytics',definition=definition))['definition']['version']

    def setup_payload(self,frequency='manual',*,data_as_of=None):
        behavior=self.behavior();rule=self.rule(behavior,data_as_of=data_as_of)
        return dict(tag_versions=[self.tags],behavior_versions=[behavior],profile_rule_version=rule,schedule=dict(frequency=frequency,time_zone='UTC',**({} if frequency=='manual' else dict(local_time='00:15'))),calculation_mode='evaluation',purpose='analytics')

    def evidence(self,job):
        data=self.fixture.result(job)['data'];snapshot=self.c.get(self.base+'/datasets/'+data['profile_snapshot']['id']+'?purpose=analytics').json()['data']['snapshot']
        return self.c.get(self.base+'/artifacts/'+snapshot['quality_artifact']['version']['id']+'/content').json()

    def setup_plan(self):
        self.payload=self.setup_payload('hourly');self.clock=[datetime(2026,10,30,12,10,tzinfo=timezone.utc)]
        self.profiles=Profiles(self.app.state.store,Contracts(),lambda:self.clock[0]);self.plans=ProfilePlans(self.profiles)
        with self.app.state.store.transaction() as db:
            actor=self.app.state.store.context(db)['actor'];refs=self.profiles.prepare(db,self.w,self.payload)
            job=self.profiles.submit(db,actor,self.w,self.payload,refs)
        self.worker=Worker(self.app.state.store,profile_clock=lambda:self.clock[0]);self.fixture.worker=self.worker
        self.plan_id=self.c.get('/local/workspaces/'+self.w+'/profiles/plans?purpose=analytics').json()['data']['items'][0]['id']
        return job

    def read_plan(self):
        return self.c.get('/local/workspaces/'+self.w+'/profiles/plans/'+self.plan_id+'?purpose=analytics').json()['data']

    def action(self,action,plan=None,extra=None,status=200):
        self.fixture.n+=1;r=self.c.post('/local/workspaces/'+self.w+'/profiles/plans/'+self.plan_id+':'+action,json=dict(expected_version=(plan or self.read_plan())['control_version'],**(extra or {})),headers={'Idempotency-Key':'profile-action-'+str(self.fixture.n)})
        self.assertEqual(r.status_code,status,r.text);return r.json().get('data',r.json())

    def test_profile_generation_keeps_tags_and_uses_known_complete_or_unknown_behavior(self):
        behavior=self.behavior();rule=self.rule(behavior)
        job=self.post('/profiles:refresh',dict(tag_versions=[self.tags],behavior_versions=[behavior],profile_rule_version=rule,schedule=dict(frequency='manual',time_zone='UTC'),calculation_mode='evaluation',purpose='analytics'),202)
        data=self.fixture.result(job)['data'];self.assertEqual((data['updated_count'],data['failed_count']),(3,0))
        snapshot=self.c.get(self.base+'/datasets/'+data['profile_snapshot']['id']+'?purpose=analytics').json()['data']['snapshot'];self.assertEqual((snapshot['kind'],snapshot['base_kind']),('profile','consumer'))
        rows=self.c.get(self.base+'/datasets/'+data['profile_snapshot']['id']+'/records?purpose=analytics').json()['data']['items']
        values={r['cells'][0]['cell']['value']:{c['field_id']:c['cell'] for c in r['cells']} for r in rows}
        self.assertEqual(values['0001']['behavior:window_count']['value'],'1');self.assertEqual(values['900719925474099312345']['behavior:window_count']['value'],'0')
        self.assertEqual(values['0003']['behavior:window_count']['state'],'unknown');self.assertEqual(values['0003']['behavior:observed_count']['value'],'0')
        self.assertIs(values['0001']['tag:repeat']['value'],True)

    def test_profile_accepts_fixed_legacy_and_current_tag_versions_but_not_unknown_producers(self):
        original=self.tags
        source=self.c.get(self.base+'/datasets/'+original['id']+'?purpose=analytics').json()['data']['snapshot']
        rule=source['provenance']['rule_version']
        with patch('aiec.tagging.ALGORITHM','typed-cell-tag-rules-v1'):
            legacy=self.fixture.result(self.fixture.calculate([self.source],rule))['data']['tag_snapshot']
        for version in [legacy,original]:
            with self.subTest(version=version):
                self.tags=version;payload=self.setup_payload()
                data=self.fixture.result(self.post('/profiles:refresh',payload,202))['data']
                self.assertEqual((data['updated_count'],data['failed_count']),(3,0))
        with patch('aiec.tagging.ALGORITHM','unrecognized-tag-producer'):
            self.tags=self.fixture.result(self.fixture.calculate([self.source],rule))['data']['tag_snapshot']
        self.post('/profiles:refresh',self.setup_payload(),422)

    def test_equal_typed_facts_across_tag_versions_merge_with_all_source_references(self):
        second,_,_=self.fixture.source('consumer_id,orders,country,at\n0001,2.000,US,2026-10-30T18:00:00.123456789+08:00\n900719925474099312345,0.0,DE,2026-10-30T18:00:00.123456788+08:00\n0003,,US,2026-10-30T10:00:00-00:00\n',self.mapping)
        first=self.c.get(self.base+'/datasets/'+self.tags['id']+'?purpose=analytics').json()['data']['snapshot']
        other=self.fixture.result(self.fixture.calculate([second],first['provenance']['rule_version']))['data']['tag_snapshot']
        before=[self.fixture.records(ref) for ref in [self.tags,other]]
        payload=self.setup_payload();payload['tag_versions']=[self.tags,other]
        q=self.evidence(self.post('/profiles:refresh',payload,202))
        self.assertEqual((q['updated_count'],q['failed_count'],q['duplicates_ignored']),(3,0,3))
        self.assertEqual(q['algorithm'],'typed-observed-profile-v2')
        self.assertEqual(q['input_versions'][:2],[self.tags,other])
        self.assertTrue(all([s['source_version'] for s in row['tag_sources']]==[self.tags,other] for row in q['rows']))
        self.assertEqual([self.fixture.records(ref) for ref in [self.tags,other]],before)

    def test_duplicate_events_compare_exact_instants_and_keep_true_or_unknown_conflicts(self):
        a=self.behavior('event_id,consumer_id,event_type,category,at\ne1,0001,view,outdoor,2026-10-29T10:00:00.123456789123Z\n')
        mapping=self.c.get(self.base+'/datasets/'+a['id']+'?purpose=analytics').json()['data']['snapshot']['mapping_version']
        rule=self.rule(a)
        for stamp,category,equal in [('2026-10-29T18:00:00.123456789123+08:00','outdoor',True),('2026-10-29T10:00:00.123456789124Z','outdoor',False),('2026-10-29T10:00:00.123456789123-00:00','outdoor',False),('2026-10-29T10:00:00.123456789123Z','OUTDOOR',False)]:
            with self.subTest(stamp=stamp,category=category):
                b=self.behavior('event_id,consumer_id,event_type,category,at\ne1,0001,view,'+category+','+stamp+'\n',mapping)
                q=self.evidence(self.post('/profiles:refresh',dict(tag_versions=[self.tags],behavior_versions=[a,b],profile_rule_version=rule,schedule=dict(frequency='manual',time_zone='UTC'),calculation_mode='evaluation',purpose='analytics'),202))
                person=next(row for row in q['rows'] if row['identity']==['0001'])
                self.assertEqual((q['duplicate_events_ignored'],person['observed_count'],person['complete']),(1,1,True) if equal else (0,0,False))
                if equal:self.assertEqual([s['source_version'] for s in person['events'][0]['sources']],[a,b])
                else:self.assertTrue(person['issues'])

    def test_real_consumer_fact_conflicts_remain_isolated_and_raw_identifiers_stay_distinct(self):
        second,_,_=self.fixture.source('consumer_id,orders,country,at\n0001,2.000000000000000000001,US,2026-10-30T10:00:00.123456789Z\n1,2,US,2026-10-30T10:00:00.123456789Z\n',self.mapping)
        first=self.c.get(self.base+'/datasets/'+self.tags['id']+'?purpose=analytics').json()['data']['snapshot']
        other=self.fixture.result(self.fixture.calculate([second],first['provenance']['rule_version']))['data']['tag_snapshot']
        payload=self.setup_payload();payload['tag_versions']=[self.tags,other]
        q=self.evidence(self.post('/profiles:refresh',payload,202))
        self.assertEqual((q['updated_count'],q['failed_count'],q['rejected_record_count']),(3,1,2))
        self.assertEqual(q['failed_consumers'][0]['identity'],['0001'])
        self.assertEqual({row['identity'][0] for row in q['rows']},{'1','0003','900719925474099312345'})

    def test_partial_coverage_never_infers_zero_and_rejected_time_is_attributed(self):
        behavior=self.behavior('event_id,consumer_id,event_type,category,at\ne1,0001,view,,bad\ne2,0003,,,2026-10-29T10:00:00Z\n')
        ref=self.rule(behavior);value=self.c.get('/local/workspaces/'+self.w+'/profiles/rules/'+ref['id']+'?purpose=analytics').json()['data'];definition=value['definition']
        payload=dict(tag_versions=[self.tags],behavior_versions=[behavior],profile_rule_version=ref,schedule=dict(frequency='manual',time_zone='UTC'),calculation_mode='evaluation',purpose='analytics')
        q=self.evidence(self.post('/profiles:refresh',payload,202));people={r['identity'][0]:r for r in q['rows']}
        self.assertFalse(people['0001']['complete']);self.assertTrue(people['900719925474099312345']['complete']);self.assertTrue(people['0003']['complete']);self.assertTrue(people['0003']['type_issues']);self.assertEqual(len(q['source_issues']),1)
        definition['coverage']['state']='partial';partial=self.post('/business-policies',dict(name='部分覆盖',purpose='analytics',definition=definition))['definition']['version']
        q=self.evidence(self.post('/profiles:refresh',dict(payload,profile_rule_version=partial),202));self.assertTrue(all(not r['complete'] for r in q['rows']))

    def test_input_contract_permissions_mismatches_and_cross_space_rejected(self):
        payload=self.setup_payload()
        for patch,status in [(dict(tag_versions=[self.tags,self.tags]),422),(dict(behavior_versions=[self.tags]),422),(dict(purpose='advertising'),403),(dict(calculation_mode='business'),403),(dict(schedule=dict(frequency='daily',time_zone='bad/zone',local_time='10:00')),422)]:
            self.post('/profiles:refresh',dict(payload,**patch),status)
        self.assertEqual(self.c.post('/v1/workspaces/'+self.fixture.other+'/profiles:refresh',json=payload,headers={'Idempotency-Key':'wrong-space'}).status_code,404)
        self.assertEqual(self.c.get('/local/workspaces/'+self.w+'/profiles/sources?purpose=analytics&kind=tags').json()['data']['items'][0]['version'],self.tags)
        self.assertEqual(self.c.get('/local/workspaces/'+self.fixture.other+'/profiles/plans?purpose=analytics').json()['data']['items'],[])

    def test_real_worker_bootstrap_due_once_restart_and_backwards_clock(self):
        job=self.setup_plan();self.fixture.result(job);first=self.read_plan();self.assertEqual(first['status'],'waiting');self.assertEqual(first['next_due_at'],'2026-10-30T12:15:00+00:00')
        self.clock[0]+=timedelta(minutes=5);self.assertEqual(self.profiles.tick(),1);self.assertEqual(self.profiles.tick(),0)
        self.worker=Worker(self.app.state.store,profile_clock=lambda:self.clock[0]);self.worker.run_once();second=self.read_plan();self.assertNotEqual(second['latest_profile'],first['latest_profile']);self.assertEqual(second['control_version'],first['control_version'])
        self.clock[0]-=timedelta(hours=2);self.assertEqual(self.profiles.tick(),0);self.assertEqual(self.read_plan()['latest_profile'],second['latest_profile'])

    def test_pause_fences_claimed_job_resume_waits_and_stale_control_conflicts(self):
        job=self.setup_plan();claim=self.worker.claim();self.assertEqual(claim[1]['id'],job['id']);before=self.read_plan();paused=self.action('pause',before)
        self.assertEqual(paused['status'],'paused');self.assertEqual(self.c.get(self.base+'/jobs/'+job['id']).json()['data']['state'],'cancelled')
        with self.app.state.store.connection() as db:
            with self.assertRaises(Failure):self.profiles.assert_current(db,self.w,job['id'])
        self.action('resume',before,status=409);resumed=self.action('resume');self.assertEqual(resumed['status'],'waiting');self.assertIsNone(resumed['active_job_id']);self.assertEqual(self.profiles.tick(),0)
        self.clock[0]=datetime.fromisoformat(resumed['next_due_at']);self.assertEqual(self.profiles.tick(),1);self.worker.run_once();self.assertEqual(self.read_plan()['status'],'waiting')

    def test_cancel_holds_attention_and_retry_is_single_and_old_retry_rejected(self):
        job=self.setup_plan();self.post('/jobs/'+job['id']+':cancel',dict(expected_revision=job['revision']));self.assertEqual(self.read_plan()['status'],'needs_attention')
        self.clock[0]+=timedelta(hours=2);self.assertEqual(self.profiles.tick(),0)
        cancelled=self.c.get(self.base+'/jobs/'+job['id']).json()['data'];retry=self.post('/jobs/'+job['id']+':retry',dict(expected_revision=cancelled['revision']));self.post('/jobs/'+job['id']+':retry',dict(expected_revision=cancelled['revision']),409)
        # A missed retry can be coalesced to the latest due slot and remains visible in history.
        self.worker.run_once();plan=self.read_plan();self.assertEqual(plan['status'],'waiting');self.assertNotEqual(plan['last_job_id'],retry['id'])
        self.post('/jobs/'+job['id']+':retry',dict(expected_revision=cancelled['revision']),409)

    def test_catchup_coalesces_queued_and_expired_but_live_lease_does_not_overlap(self):
        job=self.setup_plan();self.clock[0]+=timedelta(hours=3,minutes=7);claim=self.worker.claim();self.assertEqual(self.profiles.tick(),0)
        with self.app.state.store.transaction() as db:db.execute('UPDATE jobs SET lease=0 WHERE id=?',(job['id'],))
        self.assertEqual(self.profiles.tick(),1);plan=self.read_plan();self.assertNotEqual(plan['active_job_id'],job['id']);self.assertEqual(self.profiles.tick(),0)
        history=self.c.get('/local/workspaces/'+self.w+'/profiles/plans/'+self.plan_id+'/history?purpose=analytics').json()['data'];current=next(o for o in history['occurrences'] if o['job_id']==plan['active_job_id'])
        self.assertEqual(current['skipped_slots'],3);self.assertEqual(current['slot'],'2026-10-30T15:15:00+00:00');self.worker.run_once();self.assertEqual(self.read_plan()['next_due_at'],'2026-10-30T16:15:00+00:00')

    def test_revise_preserves_history_pins_new_inputs_and_member_revocation_holds(self):
        job=self.setup_plan();self.fixture.result(job);before=self.read_plan();changed=copy.deepcopy(self.payload);changed['schedule']['local_time']='00:20'
        revised=self.action('revise',extra=dict(input=changed));self.assertEqual(revised['latest_profile'],before['latest_profile']);self.assertEqual(revised['generation'],2);self.assertEqual(revised['payload'],changed)
        self.clock[0]=datetime.fromisoformat(revised['next_due_at'])
        with self.app.state.store.transaction() as db:db.execute('UPDATE members SET active=0 WHERE workspace=?',(self.w,))
        self.assertEqual(self.profiles.tick(),0)
        with self.app.state.store.connection() as db:plan=self.plans.read(db,self.w,self.plan_id)
        self.assertEqual(plan['status'],'needs_attention');self.assertEqual(plan['latest_profile'],before['latest_profile']);self.assertEqual(plan['last_error']['problem']['code'],'not_found')

    def test_nanosecond_window_boundary_unknown_offset_and_unmatched_consumer(self):
        behavior=self.behavior('event_id,consumer_id,event_type,category,at\ne1,0001,view,,2026-10-30T11:59:59.999999999Z\ne2,0001,view,,2026-10-30T12:00:00Z\ne3,0003,view,,2026-10-29T10:00:00-00:00\ne4,not-selected,view,,2026-10-29T10:00:00Z\n')
        rule=self.rule(behavior);payload=dict(tag_versions=[self.tags],behavior_versions=[behavior],profile_rule_version=rule,schedule=dict(frequency='manual',time_zone='UTC'),calculation_mode='evaluation',purpose='analytics')
        q=self.evidence(self.post('/profiles:refresh',payload,202));people={r['identity'][0]:r for r in q['rows']}
        self.assertEqual(people['0001']['observed_count'],1);self.assertTrue(people['0001']['complete']);self.assertFalse(people['0003']['complete']);self.assertEqual(len(q['excluded_events']),1);self.assertEqual(q['unmatched_events'][0]['consumer_identity'],['not-selected']);self.assertEqual(q['updated_count'],3)

    def test_missing_event_consumer_marks_global_count_gap_without_creating_identity(self):
        behavior=self.behavior('event_id,consumer_id,event_type,category,at\ne1,,view,,2026-10-29T10:00:00Z\ne2,not-selected,view,,2026-10-29T10:00:00Z\n');rule=self.rule(behavior)
        q=self.evidence(self.post('/profiles:refresh',dict(tag_versions=[self.tags],behavior_versions=[behavior],profile_rule_version=rule,schedule=dict(frequency='manual',time_zone='UTC'),calculation_mode='evaluation',purpose='analytics'),202))
        self.assertEqual(q['updated_count'],3);self.assertEqual(len(q['global_gaps']),1);self.assertTrue(all(not r['complete'] for r in q['rows']));self.assertEqual(sum(r['observed_count'] for r in q['rows']),0)

    def test_publication_rolls_back_all_artifacts_and_retry_preserves_failure(self):
        job=self.post('/profiles:refresh',self.setup_payload(),202)
        with self.app.state.store.connection() as db:before=db.execute('SELECT count(*) FROM objects').fetchone()[0]
        original=self.fixture.worker.profiles.contracts.definition
        def fail(file,name,value):
            if name=='refreshProfilesResult':raise Failure(500,'故障注入：结果契约失败。','internal_error')
            return original(file,name,value)
        with patch.object(self.fixture.worker.profiles.contracts,'definition',side_effect=fail):self.fixture.worker.run_once()
        failed=self.c.get(self.base+'/jobs/'+job['id']).json()['data'];self.assertEqual(failed['state'],'failed');self.assertIsNone(failed['output_version'])
        with self.app.state.store.connection() as db:self.assertEqual(db.execute('SELECT count(*) FROM objects').fetchone()[0],before)
        retry=self.post('/jobs/'+job['id']+':retry',dict(expected_revision=failed['revision']));self.fixture.result(retry);self.assertEqual(self.c.get(self.base+'/jobs/'+job['id']).json()['data']['state'],'failed')

    def test_concurrent_scheduler_ticks_enqueue_once_and_same_slot_lease_recovers(self):
        job=self.setup_plan();self.fixture.result(job);self.clock[0]+=timedelta(minutes=5)
        with ThreadPoolExecutor(max_workers=2) as pool:self.assertEqual(sum(pool.map(lambda _:self.profiles.tick(),range(2))),1)
        plan=self.read_plan();claimed=self.worker.claim();self.assertEqual(claimed[1]['id'],plan['active_job_id'])
        with self.app.state.store.transaction() as db:db.execute('UPDATE jobs SET lease=0 WHERE id=?',(claimed[1]['id'],))
        self.assertEqual(self.profiles.tick(),0);replacement=Worker(self.app.state.store,profile_clock=lambda:self.clock[0]);replacement.run_once();self.assertEqual(self.read_plan()['last_success_job_id'],claimed[1]['id'])

    def test_large_missed_interval_requires_attention_and_keeps_last_success(self):
        job=self.setup_plan();self.fixture.result(job);before=self.read_plan();self.clock[0]+=timedelta(days=3662)
        self.assertEqual(self.profiles.tick(),0);after=self.read_plan();self.assertEqual(after['status'],'needs_attention');self.assertEqual(after['latest_profile'],before['latest_profile']);self.assertIn('10年',after['last_error']['problem']['detail'])
