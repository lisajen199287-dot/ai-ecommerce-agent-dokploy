import csv
import io
import unittest
import uuid
import json
from unittest.mock import patch
from datetime import datetime,timedelta,timezone
import test_tagging as tag_fixture
from test_tagging import tag,condition

CONSUMERS='consumer_id,region,age,interest\nSIM-A,华东,29,outdoor\nSIM-B,华东,40,outdoor\nSIM-C,欧洲,30,\nSIM-D,华东,,indoor\n'
EVENTS='event_id,consumer_id,event_type,category,at\neA,SIM-A,test_view,outdoor,2026-10-29T10:00:00Z\neB,SIM-B,test_view,outdoor,2026-10-29T10:00:00Z\neC,SIM-C,test_view,,2026-10-29T10:00:00Z\neD,SIM-D,test_view,indoor,2026-10-29T10:00:00Z\n'

class PackageTests(unittest.TestCase):
    def setUp(self):
        self.f=tag_fixture.TaggingTests(methodName='runTest');self.f.setUp();self.addCleanup(self.f.tearDown);self.c,self.app,self.w,self.base=self.f.c,self.f.app,self.f.w,self.f.base
        self.profile=self.make_profile();rules=dict(combine='and',groups=[dict(combine='and',conditions=[condition('region','eq','华东')])],missing='unknown')
        r=self.c.put(self.base+'/audiences/'+str(uuid.uuid4())+'/versions',json=dict(name='合成包候选',profile_version=self.profile,rules=rules,expected_version=None,calculation_mode='evaluation',purpose='analytics'),headers={'Idempotency-Key':'package-audience'});self.assertEqual(r.status_code,200,r.text);self.audience=r.json()['data']['audience_version']
    def policy(self,d):return self.f.post('/business-policies',dict(name='合成包明确规则',definition=d,purpose='analytics'))['definition']['version']
    def source(self,text,kind,ids,keys,transforms):
        m=self.policy(dict(kind='field_mapping',dataset_kind=kind,identity_fields=keys,fields=[dict(source_field=k,target=dict(id=k,label=k,type='identifier' if k.endswith('_id') else 'text',required=False)) for k in ids]))
        self.f.n+=1;r=self.c.post(self.base+'/artifacts',files={'file':('explicit-synthetic.csv',text,'text/csv')},data={'purpose':'source_data'},headers={'Idempotency-Key':'package-upload-'+str(self.f.n)});self.assertEqual(r.status_code,200,r.text)
        raw=self.f.result(self.f.post('/datasets',dict(name='明确合成包资料',dataset_kind=kind,source=dict(mode='artifact',artifact_version=r.json()['data']['version']),mapping_version=m,purpose='analytics',maximum_records=500),202))['snapshot']['version']
        st=self.policy(dict(kind='standardization',duplicate_keys=keys,duplicate_mode='merge_exact',transformations=transforms,imputations=[],unresolved_missing='retain_unknown'))
        return self.f.result(self.f.post('/datasets:standardize',dict(source_versions=[raw],rule_version=st,calculation_mode='evaluation',purpose='analytics'),202))['data']['dataset_version']
    def make_profile(self,text=CONSUMERS):
        consumer=self.source(text,'consumer',['consumer_id','region','age','interest'],['consumer_id'],[dict(field_id='age',operation='parse_decimal')]);tp=self.f.policy([tag('outdoor',condition('interest','eq','outdoor'))]);tags=self.f.result(self.f.calculate([consumer],tp))['data']['tag_snapshot']
        behavior=self.source(EVENTS,'behavior',['event_id','consumer_id','event_type','category','at'],['event_id'],[dict(field_id='at',operation='parse_timestamp')]);snap=lambda v:self.c.get(self.base+'/datasets/'+v['id']+'?purpose=analytics').json()['data']['snapshot'];start,end='2026-10-01T00:00:00Z','2026-10-30T12:00:00Z'
        pr=self.policy(dict(kind='profile',consumer_namespace='explicit-fictional-audience-spec-example',event_namespace='explicit-fictional-audience-spec-events',tag_fields=snap(tags)['fields'],tag_identity_fields=['consumer_id'],behavior_fields=snap(behavior)['fields'],behavior_identity_fields=['event_id'],behavior_consumer_fields=['consumer_id'],event_type_field='event_type',event_time_field='at',event_category_field='category',window=dict(start=start,end=end),data_as_of=end,coverage=dict(state='complete',start=start,end=end)))
        return self.f.result(self.f.post('/profiles:refresh',dict(tag_versions=[tags],behavior_versions=[behavior],profile_rule_version=pr,schedule=dict(frequency='manual',time_zone='UTC'),calculation_mode='evaluation',purpose='analytics'),202))['data']['profile_snapshot']
    def setup_info(self):
        r=self.c.get('/local/workspaces/'+self.w+'/audience-packages/setup?profile='+self.profile['id']);self.assertEqual(r.status_code,200,r.text);return r.json()['data']
    def grant(self,states=None,expected=None):
        setup=self.setup_info();states=states or {'SIM-A':'allow','SIM-B':'deny','SIM-C':'unknown','SIM-D':'allow'}
        return self.f.post('/audience-package-permissions',dict(profile_version=self.profile,basis_version=setup['basis_version'],expected_version=expected,expires_at=(datetime.now(timezone.utc)+timedelta(hours=1)).isoformat(),decisions=[dict(identity=[k],state=v) for k,v in states.items()]))['permission_version']
    def prepare(self,fmt='csv',key=None):
        payload=dict(audience_version=self.audience,profile_snapshot=self.profile,purpose='advertising',destination=None,format=fmt)
        if key:return self.c.post(self.base+'/audience-packages',json=payload,headers={'Idempotency-Key':key})
        return self.f.post('/audience-packages',payload,202)
    def test_original_async_csv_json_counts_fixed_versions_and_authenticated_reads(self):
        permission=self.grant();job=self.prepare();self.assertEqual(job['state'],'queued');data=self.f.result(job)['data'];self.assertEqual((data['eligible'],data['excluded']),(2,1));self.assertIn(permission,job['input_versions']);r=self.c.get(self.base+'/artifacts/'+data['artifact']['version']['id']+'/content');self.assertEqual(r.status_code,200,r.text)
        rows=list(csv.DictReader(io.StringIO(r.text)));self.assertEqual([x['consumer_id'] for x in rows],['SIM-A','SIM-D']);self.assertTrue(all(x['usage_scope']=='local_synthetic_fixture_only' for x in rows));self.assertIn('.csv',r.headers['content-disposition'])
        data2=self.f.result(self.prepare('json'))['data'];body=self.c.get(self.base+'/artifacts/'+data2['artifact']['version']['id']+'/content').json();self.assertTrue(body['fixture_only']);self.assertEqual(body['permission_version'],permission);self.assertEqual([x['consumer_id'] for x in body['members']],['SIM-A','SIM-D'])
    def test_unknown_matched_permission_blocks_without_artifacts_and_normal_profiles_never_gain_permission(self):
        self.grant({'SIM-A':'allow','SIM-B':'unknown','SIM-C':'deny','SIM-D':'allow'});r=self.prepare(key='unknown-block');self.assertEqual(r.status_code,403,r.text)
        other,_,_=self.f.source();self.assertEqual(self.c.get('/local/workspaces/'+self.w+'/audience-packages/setup?profile='+other['id']).status_code,422)
    def test_withdrawal_blocks_old_content_and_cached_submission_and_new_commands_use_current_permission(self):
        p=self.grant();first=self.prepare(key='stable-package');self.assertEqual(first.status_code,202,first.text);data=self.f.result(first.json()['data'])['data'];artifact=data['artifact']['version']['id'];self.grant({'SIM-A':'withdrawn','SIM-B':'deny','SIM-C':'unknown','SIM-D':'allow'},p)
        self.assertEqual(self.c.get(self.base+'/artifacts/'+artifact+'/content').status_code,403);self.assertEqual(self.prepare(key='stable-package').status_code,409)
        fresh=self.f.result(self.prepare())['data'];self.assertEqual((fresh['eligible'],fresh['excluded']),(1,2))

    def job(self,job):return self.c.get(self.base+'/jobs/'+job['id']).json()['data']
    def count(self,kind):
        with self.app.state.store.connection() as db:return db.execute('SELECT count(*) FROM objects WHERE workspace=? AND kind=?',(self.w,kind)).fetchone()[0]
    def save_rule(self,c):
        r=self.c.put(self.base+'/audiences/'+str(uuid.uuid4())+'/versions',json=dict(name='独立预期的合成规则',profile_version=self.profile,rules=dict(combine='and',groups=[dict(combine='and',conditions=[c])],missing='unknown'),expected_version=None,calculation_mode='evaluation',purpose='analytics'),headers={'Idempotency-Key':str(uuid.uuid4())});self.assertEqual(r.status_code,200,r.text);self.audience=r.json()['data']['audience_version']
    def test_expiry_and_current_operator_capabilities_guard_submission_metadata_and_bytes(self):
        self.grant();job=self.prepare();data=self.f.result(job)['data'];path=self.base+'/artifacts/'+data['artifact']['version']['id']
        for suffix in ['', '/content']:
            self.assertEqual(self.c.get(path+suffix,headers={'Authorization':''}).status_code,401)
            self.assertEqual(self.c.get(path.replace(self.w,self.f.other)+suffix).status_code,404)
        with self.app.state.store.connection() as db:actor=self.app.state.store.context(db)['actor']
        with self.app.state.store.transaction() as db:db.execute("UPDATE policy_permissions SET active=0 WHERE actor=? AND workspace=? AND capability='policy.execute'",(actor,self.w))
        self.assertEqual(self.prepare(key='execute-revoked').status_code,403)
        with self.app.state.store.transaction() as db:db.execute("UPDATE policy_permissions SET active=0 WHERE actor=? AND workspace=? AND capability='policy.read'",(actor,self.w))
        self.assertEqual(self.c.get(path+'/content').status_code,403)
        with self.app.state.store.transaction() as db:db.execute('UPDATE policy_permissions SET active=1 WHERE actor=? AND workspace=?',(actor,self.w))
        later=(datetime.now(timezone.utc)+timedelta(hours=2)).isoformat()
        with patch('aiec.packages.now',return_value=later):
            self.assertEqual(self.prepare(key='expired').status_code,403);self.assertEqual(self.c.get(path).status_code,403);self.assertEqual(self.c.get(path+'/content').status_code,403)
    def test_changed_literal_source_cannot_acquire_fixture_permission(self):
        self.profile=self.make_profile(CONSUMERS.replace('欧洲','美洲'))
        r=self.c.get('/local/workspaces/'+self.w+'/audience-packages/setup?profile='+self.profile['id']);self.assertEqual(r.status_code,403,r.text)
        self.assertEqual(self.count('package_permission'),0)
    def test_changed_permission_fences_queued_and_running_publication_atomically(self):
        grant=self.grant();before=self.count('audience_package');artifacts=self.count('artifact');queued=self.prepare()
        grant=self.grant({'SIM-A':'allow','SIM-B':'deny','SIM-C':'deny','SIM-D':'allow'},grant)
        self.f.worker.run_once();self.assertEqual(self.job(queued)['state'],'failed');self.assertEqual(self.count('audience_package'),before);self.assertEqual(self.count('artifact'),artifacts)
        running=self.prepare();calculate=self.f.worker.packages.calculate
        def change(context,check):
            prepared=calculate(context,check);self.grant({'SIM-A':'withdrawn','SIM-B':'deny','SIM-C':'deny','SIM-D':'allow'},grant);return prepared
        with patch.object(self.f.worker.packages,'calculate',side_effect=change):self.f.worker.run_once()
        self.assertEqual(self.job(running)['state'],'failed');self.assertEqual(self.count('audience_package'),before);self.assertEqual(self.count('artifact'),artifacts)
    def test_cancel_retry_and_cached_retry_preserve_frozen_permission(self):
        permission=self.grant();job=self.prepare();cancelled=self.f.post('/jobs/'+job['id']+':cancel',dict(expected_revision=job['revision']));self.assertEqual(cancelled['observed_state'],'cancelled')
        original=self.job(job);path=self.base+'/jobs/'+job['id']+':retry';payload=dict(expected_revision=original['revision'])
        first=self.c.post(path,json=payload,headers={'Idempotency-Key':'fixed-retry'});self.assertEqual(first.status_code,200,first.text);retry=first.json()['data'];self.assertEqual(retry['input_versions'],job['input_versions']);self.f.result(retry)
        self.grant({'SIM-A':'withdrawn','SIM-B':'deny','SIM-C':'unknown','SIM-D':'allow'},permission)
        self.assertEqual(self.c.post(path,json=payload,headers={'Idempotency-Key':'fixed-retry'}).status_code,409)
        self.assertEqual(self.c.post(path,json=payload,headers={'Idempotency-Key':'new-retry'}).status_code,409)
        self.assertEqual(self.job(job)['input_versions'],job['input_versions'])
    def test_condition_unknown_and_known_empty_are_not_permission_exclusions(self):
        self.grant({'SIM-A':'allow','SIM-B':'deny','SIM-C':'deny','SIM-D':'allow'});self.save_rule(condition('age','gte','25'))
        data=self.f.result(self.prepare())['data'];value=self.c.get(self.base+'/audience-packages/'+data['package_version']['id']).json()['data'];self.assertEqual((value['eligible'],value['excluded'],value['condition_unknown'],value['condition_unmatched']),(1,2,1,0))
        self.save_rule(condition('region','eq','不存在的合成地区'));data=self.f.result(self.prepare())['data'];self.assertEqual((data['eligible'],data['excluded']),(0,0));r=self.c.get(self.base+'/artifacts/'+data['artifact']['version']['id']+'/content');self.assertEqual(list(csv.DictReader(io.StringIO(r.text))),[]);self.assertTrue(r.text.startswith('consumer_id,'))
    def test_external_destination_channel_format_and_unfixed_versions_never_enqueue(self):
        self.grant();before=self.count('artifact');payload=dict(audience_version=self.audience,profile_snapshot=self.profile,purpose='advertising',destination=None,format='csv')
        for field,value,status in [('format','channel_specific',409),('purpose','analytics',422),('profile_snapshot',dict(self.profile,sha256='0'*64),409)]:
            r=self.c.post(self.base+'/audience-packages',json=dict(payload,**{field:value}),headers={'Idempotency-Key':str(uuid.uuid4())});self.assertEqual(r.status_code,status,r.text)
        # A syntactically valid external reference still has no authorized destination.
        external=dict(platform='google_ads',account_id='synthetic-only',resource_type='audience',external_id='synthetic-only')
        r=self.c.post(self.base+'/audience-packages',json=dict(payload,destination=external),headers={'Idempotency-Key':str(uuid.uuid4())});self.assertEqual(r.status_code,403,r.text);self.assertEqual(self.count('artifact'),before)
    def test_stale_duplicate_incomplete_permission_and_source_budget_rejected_without_head_change(self):
        permission=self.grant();setup=self.setup_info();payload=dict(profile_version=self.profile,basis_version=setup['basis_version'],expected_version=None,expires_at=(datetime.now(timezone.utc)+timedelta(hours=1)).isoformat(),decisions=[dict(identity=[k],state='allow') for k in ['SIM-A','SIM-B','SIM-C','SIM-D']])
        r=self.c.post(self.base+'/audience-package-permissions',json=payload,headers={'Idempotency-Key':'stale-permission'});self.assertEqual(r.status_code,409)
        payload['expected_version']=permission;payload['decisions'][-1]['identity']=['SIM-A'];r=self.c.post(self.base+'/audience-package-permissions',json=payload,headers={'Idempotency-Key':'duplicate-permission'});self.assertEqual(r.status_code,422,r.text)
        self.assertEqual(self.setup_info()['permission']['version'],permission)
        with patch('aiec.packages.MAX_BYTES',1):self.assertEqual(self.prepare(key='source-budget').status_code,413)

    def test_publish_failure_rolls_back_artifact_package_index_and_job_output_together(self):
        from aiec.store import Failure
        self.grant();job=self.prepare();before=(self.count('artifact'),self.count('audience_package'));publish=self.f.worker.packages.publish
        def fail_after_writes(*args):publish(*args);raise Failure(409,'独立注入的发布后失败','version_conflict')
        with patch.object(self.f.worker.packages,'publish',side_effect=fail_after_writes):self.f.worker.run_once()
        self.assertEqual(self.job(job)['state'],'failed');self.assertIsNone(self.job(job)['output_version']);self.assertEqual((self.count('artifact'),self.count('audience_package')),before)
        with self.app.state.store.connection() as db:self.assertEqual(db.execute('SELECT count(*) FROM package_artifacts WHERE workspace=?',(self.w,)).fetchone()[0],0)

    def test_corrupt_output_bytes_do_not_pass_authenticated_download(self):
        self.grant();data=self.f.result(self.prepare())['data'];ref=data['artifact']['version']
        with self.app.state.store.transaction() as db:db.execute('UPDATE objects SET content=? WHERE workspace=? AND id=?',(b'not the fixed bytes',self.w,ref['id']))
        self.assertEqual(self.c.get(self.base+'/artifacts/'+ref['id']+'/content').status_code,409)
