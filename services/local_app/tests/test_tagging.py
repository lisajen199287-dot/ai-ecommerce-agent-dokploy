import json
import tempfile
import unittest
from fastapi.testclient import TestClient
from aiec.api import create_app
from aiec.worker import Worker


def condition(field,operator,value,negated=False):
    return dict(field=field,operator=operator,value=value,negated=negated)


def tag(key,*conditions,combine='and'):
    return dict(key=key,label=key,conditions=dict(combine='and',groups=[dict(combine=combine,conditions=list(conditions))],missing='unknown'))


class TaggingTests(unittest.TestCase):
    def setUp(self):
        self.folder=tempfile.TemporaryDirectory();self.app=create_app(self.folder.name)
        self.c=TestClient(self.app,base_url='http://127.0.0.1:8787',headers={'X-AIEC-Local':'1'})
        session=self.c.post('/local/session').json();self.c.headers['Authorization']='Bearer '+session['token']
        self.w,self.other=[w['id'] for w in session['workspaces']];self.base='/v1/workspaces/'+self.w
        self.worker=Worker(self.app.state.store);self.n=0

    def tearDown(self):
        self.c.close();self.folder.cleanup()

    def post(self,path,value,status=200):
        self.n+=1;r=self.c.post(self.base+path,json=value,headers={'Idempotency-Key':'tagging-'+str(self.n)})
        self.assertEqual(r.status_code,status,r.text);return r.json().get('data',r.json())

    def result(self,job):
        self.worker.run_once();r=self.c.get(self.base+'/jobs/'+job['id']+'/result');self.assertEqual(r.status_code,200,r.text);return r.json()['data']

    def source(self,text='consumer_id,orders,country,at\n0001,2,US,2026-10-30T10:00:00.123456789Z\n900719925474099312345,0,DE,2026-10-30T10:00:00.123456788Z\n0003,,US,2026-10-30T10:00:00-00:00\n',mapping=None):
        self.n+=1;r=self.c.post(self.base+'/artifacts',files={'file':('fictional.csv',text,'text/csv')},data={'purpose':'source_data'},headers={'Idempotency-Key':'tag-upload-'+str(self.n)});self.assertEqual(r.status_code,200,r.text)
        mapping=mapping or self.post('/business-policies',dict(name='消费者映射',purpose='analytics',definition=dict(kind='field_mapping',dataset_kind='consumer',fields=[dict(source_field=k,target=dict(id=k,label=k,type='identifier' if k=='consumer_id' else 'text',required=False)) for k in ['consumer_id','orders','country','at']],identity_fields=['consumer_id'])))['definition']['version']
        source=self.result(self.post('/datasets',dict(name='虚构消费者输入',dataset_kind='consumer',source=dict(mode='artifact',artifact_version=r.json()['data']['version']),mapping_version=mapping,purpose='analytics',maximum_records=500),202))['snapshot']
        rule=self.post('/business-policies',dict(name='明确转换',purpose='analytics',definition=dict(kind='standardization',duplicate_keys=['consumer_id'],duplicate_mode='merge_exact',transformations=[dict(field_id='orders',operation='parse_decimal'),dict(field_id='at',operation='parse_timestamp')],imputations=[],unresolved_missing='retain_unknown')))['definition']['version']
        value=self.result(self.post('/datasets:standardize',dict(source_versions=[source['version']],rule_version=rule,calculation_mode='evaluation',purpose='analytics'),202))['data']['dataset_version']
        return value,mapping,source['version']

    def policy(self,tags):
        return self.post('/business-policies',dict(name='虚构标签规则',purpose='analytics',definition=dict(kind='tagging',tags=tags,unknown_behavior='retain_unknown')))['definition']['version']

    def calculate(self,sources,policy):
        return self.post('/profiles/tags:calculate',dict(profile_input_versions=sources,tag_rule_version=policy,calculation_mode='evaluation',purpose='analytics'),202)

    def records(self,ref):
        return self.c.get(self.base+'/datasets/'+ref['id']+'/records?purpose=analytics').json()['data']['items']

    def test_calculation_persists_per_consumer_tags_and_unknown_with_input_and_rule_versions(self):
        source,_,_=self.source();policy=self.policy([tag('repeat',condition('orders','gte','2')),tag('outside_us',condition('country','eq','US',True))])
        result=self.result(self.calculate([source],policy));data=result['data'];self.assertEqual((data['processed'],data['unknown']),(3,1))
        snapshot=self.c.get(self.base+'/datasets/'+data['tag_snapshot']['id']+'?purpose=analytics').json()['data']['snapshot']
        self.assertEqual((snapshot['kind'],snapshot['base_kind']),('tagged_consumer','consumer'));self.assertTrue(snapshot['evaluation_only']);self.assertEqual(snapshot['provenance']['rule_version'],policy)
        rows=self.records(data['tag_snapshot']);values={r['cells'][0]['cell']['value']:{c['field_id']:c['cell'] for c in r['cells']} for r in rows}
        self.assertIs(values['0001']['tag:repeat']['value'],True);self.assertIs(values['900719925474099312345']['tag:repeat']['value'],False)
        self.assertEqual(values['0003']['tag:repeat']['state'],'unknown');self.assertIs(values['0003']['tag:outside_us']['value'],False)
        evidence=self.c.get(self.base+'/artifacts/'+snapshot['quality_artifact']['version']['id']+'/content').json()
        self.assertEqual(evidence['algorithm'],'typed-cell-tag-rules-v2');self.assertEqual(evidence['input_versions'],[source]);self.assertEqual(evidence['rule_version'],policy)
        self.assertEqual(self.c.get('/local/workspaces/'+self.other+'/tags/jobs').json()['data']['items'],[])

    def test_three_value_groups_negation_all_operators_and_nanosecond_instants(self):
        source,_,_=self.source()
        mixed=tag('mixed',condition('orders','gte','2'));mixed['conditions']['combine']='or';mixed['conditions']['groups'].append(dict(combine='and',conditions=[condition('country','in',['DE','FR'])]))
        policy=self.policy([mixed,tag('absent_negated',condition('orders','eq','0',True)),tag('prefix',condition('consumer_id','contains','9007199254740993')),tag('at_boundary',condition('at','gte','2026-10-30T18:00:00.123456789+08:00')),tag('zero',condition('orders','lte','0'))])
        data=self.result(self.calculate([source],policy))['data'];rows=self.records(data['tag_snapshot']);v={r['cells'][0]['cell']['value']:{c['field_id']:c['cell'] for c in r['cells']} for r in rows}
        self.assertIs(v['0001']['tag:mixed']['value'],True);self.assertIs(v['900719925474099312345']['tag:mixed']['value'],True);self.assertIsNone(v['0003']['tag:mixed']['value'])
        self.assertIsNone(v['0003']['tag:absent_negated']['value']);self.assertIs(v['900719925474099312345']['tag:prefix']['value'],True)
        self.assertIs(v['0001']['tag:at_boundary']['value'],True);self.assertIs(v['900719925474099312345']['tag:at_boundary']['value'],False);self.assertIsNone(v['0003']['tag:at_boundary']['value'])
        self.assertIs(v['900719925474099312345']['tag:zero']['value'],True)

    def test_conflicting_identity_is_quarantined_and_exact_facts_merge_across_versions(self):
        a,mapping,_=self.source('consumer_id,orders,country,at\n0001,2,US,2026-10-30T10:00:00Z\n0002,0,DE,2026-10-30T10:00:00Z\n')
        b,_,_=self.source('consumer_id,orders,country,at\n0001,2,US,2026-10-30T10:00:00Z\n0002,3,DE,2026-10-30T10:00:00Z\n',mapping)
        p=self.policy([tag('repeat',condition('orders','gte','2'))]);data=self.result(self.calculate([a,b],p))['data'];self.assertEqual((data['processed'],data['unknown']),(1,0))
        snapshot=self.c.get(self.base+'/datasets/'+data['tag_snapshot']['id']+'?purpose=analytics').json()['data']['snapshot'];quality=self.c.get(self.base+'/artifacts/'+snapshot['quality_artifact']['version']['id']+'/content').json()
        self.assertEqual((quality['duplicates_ignored'],quality['rejected_record_count']),(1,2));self.assertEqual(len(quality['rejected'][0]['original_records']),2);self.assertEqual(len(quality['rows'][0]['sources']),2)
        self.assertEqual(self.records(data['tag_snapshot'])[0]['cells'][0]['cell']['value'],'0001')

    def test_equal_typed_facts_merge_without_losing_original_values_or_input_references(self):
        a,mapping,raw_a=self.source('consumer_id,orders,country,at\n0001,4,US,2026-10-30T00:00:00.123456789123Z\n0003,,DE,2026-10-30T00:00:00Z\n')
        b,_,raw_b=self.source('consumer_id,orders,country,at\n0001,4.000,US,2026-10-30T08:00:00.123456789123+08:00\n0003,,DE,2026-10-30T08:00:00+08:00\n',mapping)
        before=[self.records(ref) for ref in [a,b,raw_a,raw_b]]
        p=self.policy([tag('repeat',condition('orders','gte','4'))])
        data=self.result(self.calculate([a,b],p))['data']
        self.assertEqual((data['processed'],data['unknown']),(2,1))
        snapshot=self.c.get(self.base+'/datasets/'+data['tag_snapshot']['id']+'?purpose=analytics').json()['data']['snapshot']
        quality=self.c.get(self.base+'/artifacts/'+snapshot['quality_artifact']['version']['id']+'/content').json()
        self.assertEqual((quality['duplicates_ignored'],quality['rejected_record_count']),(2,0))
        self.assertEqual(quality['input_versions'],[a,b]);self.assertEqual(quality['rule_version'],p)
        self.assertTrue(all([s['source_version'] for s in row['sources']]==[a,b] for row in quality['rows']))
        values={r['cells'][0]['cell']['value']:{c['field_id']:c['cell'] for c in r['cells']} for r in self.records(data['tag_snapshot'])}
        self.assertIs(values['0001']['tag:repeat']['value'],True)
        self.assertEqual(values['0001']['orders']['value'],'4')
        self.assertEqual(values['0003']['tag:repeat']['state'],'unknown')
        self.assertEqual([self.records(ref) for ref in [a,b,raw_a,raw_b]],before)

    def test_semantic_merge_preserves_precision_unknown_offsets_text_and_identifier_scope(self):
        a,mapping,_=self.source('consumer_id,orders,country,at\n0001,4,US,2026-10-30T00:00:00Z\n1,4,US,2026-10-30T00:00:00Z\nprecise,4.000000000000000000001,US,2026-10-30T00:00:00Z\ninstant,4,US,2026-10-30T00:00:00.123456789123Z\noffset,4,US,2026-10-30T00:00:00-00:00\ntext,4,US,2026-10-30T00:00:00Z\n')
        b,_,_=self.source('consumer_id,orders,country,at\n0001,4.0,US,2026-10-30T08:00:00+08:00\n1,4.0,US,2026-10-30T08:00:00+08:00\nprecise,4.000000000000000000002,US,2026-10-30T00:00:00Z\ninstant,4,US,2026-10-30T00:00:00.123456789124Z\noffset,4,US,2026-10-30T00:00:00Z\ntext,4,us,2026-10-30T00:00:00Z\n',mapping)
        p=self.policy([tag('repeat',condition('orders','gte','4'))]);data=self.result(self.calculate([a,b],p))['data']
        self.assertEqual((data['processed'],data['unknown']),(2,0))
        self.assertEqual([r['cells'][0]['cell']['value'] for r in self.records(data['tag_snapshot'])],['0001','1'])
        snapshot=self.c.get(self.base+'/datasets/'+data['tag_snapshot']['id']+'?purpose=analytics').json()['data']['snapshot']
        quality=self.c.get(self.base+'/artifacts/'+snapshot['quality_artifact']['version']['id']+'/content').json()
        self.assertEqual((quality['duplicates_ignored'],quality['rejected_record_count']),(2,8))
        self.assertEqual([r['identity'] for r in quality['rejected']],[['precise'],['instant'],['offset'],['text']])

    def test_bad_rule_type_missing_field_raw_input_mismatch_and_permissions_fail_before_job(self):
        source,_,raw=self.source();p=self.policy([tag('repeat',condition('orders','gte','2'))]);payload=dict(profile_input_versions=[source],tag_rule_version=p,calculation_mode='evaluation',purpose='analytics')
        for patch in [dict(profile_input_versions=[raw]),dict(profile_input_versions=[source,source]),dict(purpose='advertising'),dict(calculation_mode='business')]:
            status=403 if 'purpose' in patch or 'calculation_mode' in patch else 422;self.post('/profiles/tags:calculate',dict(payload,**patch),status)
        other_mapping,_,_=self.source()
        self.post('/profiles/tags:calculate',dict(payload,profile_input_versions=[source,other_mapping]),422)
        bad=self.policy([tag('bad',condition('country','gte','10'))]);self.post('/profiles/tags:calculate',dict(payload,tag_rule_version=bad),422)
        bad=self.policy([tag('bad',condition('absent','eq','1'))]);self.post('/profiles/tags:calculate',dict(payload,tag_rule_version=bad),422)
        r=self.c.post('/v1/workspaces/'+self.other+'/profiles/tags:calculate',json=payload,headers={'Idempotency-Key':'cross-space-tag'});self.assertEqual(r.status_code,404)
        changed=dict(source,sha256='0'*64);self.post('/profiles/tags:calculate',dict(payload,profile_input_versions=[changed]),409)

    def test_empty_and_upstream_partial_are_not_reported_as_full_consumer_coverage(self):
        empty,_,_=self.source('consumer_id,orders,country,at\n0001,2,US,invalid\n');p=self.policy([tag('repeat',condition('orders','gte','2'))])
        data=self.result(self.calculate([empty],p))['data'];self.assertEqual((data['processed'],data['unknown']),(0,0))
        snapshot=self.c.get(self.base+'/datasets/'+data['tag_snapshot']['id']+'?purpose=analytics').json()['data']['snapshot'];self.assertEqual(snapshot['state'],'partial')
        quality=self.c.get(self.base+'/artifacts/'+snapshot['quality_artifact']['version']['id']+'/content').json();self.assertEqual(quality['input_snapshots'][0]['rejected_count']['value'],1)

    def test_idempotency_cancel_retry_member_withdrawal_and_history_cursor_scope(self):
        source,_,_=self.source();p=self.policy([tag('repeat',condition('orders','gte','2'))]);payload=dict(profile_input_versions=[source],tag_rule_version=p,calculation_mode='evaluation',purpose='analytics')
        header={'Idempotency-Key':'stable-tag-command'};first=self.c.post(self.base+'/profiles/tags:calculate',json=payload,headers=header);again=self.c.post(self.base+'/profiles/tags:calculate',json=payload,headers=header);self.assertEqual(first.json()['data'],again.json()['data']);job=first.json()['data']
        r=self.post('/jobs/'+job['id']+':cancel',dict(expected_revision=job['revision']));self.assertEqual(r['observed_state'],'cancelled')
        saved=self.c.get(self.base+'/jobs/'+job['id']).json()['data'];retry=self.post('/jobs/'+job['id']+':retry',dict(expected_revision=saved['revision']),200);self.assertEqual(retry['retry_of'],job['id']);self.result(retry)
        page=self.c.get('/local/workspaces/'+self.w+'/tags/jobs?limit=1').json()['data'];self.assertTrue(page['page']['has_more']);cursor=page['page']['next_cursor']
        self.assertEqual(self.c.get('/local/workspaces/'+self.w+'/data/jobs?limit=1&cursor='+cursor).status_code,409)
        self.assertTrue(all(j['operation_id']=='calculateTags' for j in page['items']))
        pending=self.calculate([source],p)
        with self.app.state.store.transaction() as db:
            actor=self.app.state.store.context(db)['actor'];db.execute('UPDATE members SET active=0 WHERE actor=? AND workspace=?',(actor,self.w))
        self.worker.run_once()
        with self.app.state.store.connection() as db:
            row,saved=self.app.state.store.job(db,self.w,pending['id']);self.assertEqual(saved['state'],'failed');self.assertIsNone(saved['output_version']);self.assertIsNone(row['result'])

    def test_saved_rules_sources_and_filtered_histories_remain_workspace_scoped(self):
        source,_,raw=self.source();p=self.policy([tag('repeat',condition('orders','gte','2'))])
        local='/local/workspaces/'+self.w+'/tags';sources=self.c.get(local+'/sources?purpose=analytics').json()['data']['items'];self.assertEqual([s['version'] for s in sources],[source])
        rules=self.c.get(local+'/rules?purpose=analytics').json()['data']['items'];self.assertEqual([r['version'] for r in rules],[p]);self.assertEqual(rules[0]['tag_count'],1)
        self.assertEqual(self.c.get(local+'/rules/'+p['id']+'?purpose=analytics').json()['data']['definition']['kind'],'tagging')
        self.assertEqual(self.c.get(local+'/rules?purpose=analytics&purpose=advertising').status_code,422)
        self.assertEqual(self.c.get('/local/workspaces/'+self.other+'/tags/rules/'+p['id']+'?purpose=analytics').status_code,404)
        self.assertEqual(self.c.get(local+'/jobs?ids='+self.c.get('/local/workspaces/'+self.w+'/data/jobs').json()['data']['items'][0]['id']).status_code,404)

    def test_running_cancel_and_publication_validation_failure_leave_no_partial_artifacts(self):
        from unittest.mock import patch
        from aiec.store import Failure
        source,_,_=self.source();p=self.policy([tag('repeat',condition('orders','gte','2'))]);pending=self.calculate([source],p)
        original=self.worker.tagging.calculate
        def cancelled(execution,check):
            result=original(execution,check);current=self.c.get(self.base+'/jobs/'+pending['id']).json()['data'];self.post('/jobs/'+pending['id']+':cancel',dict(expected_revision=current['revision']));return result
        with self.app.state.store.connection() as db:before=db.execute('SELECT count(*) FROM objects').fetchone()[0]
        with patch.object(self.worker.tagging,'calculate',side_effect=cancelled):self.worker.run_once()
        current=self.c.get(self.base+'/jobs/'+pending['id']).json()['data'];self.assertEqual(current['state'],'cancelled');self.assertIsNone(current['output_version'])
        pending=self.calculate([source],p);validate=self.worker.tagging.contracts.definition
        def rejected(file,name,value):
            if name=='calculateTagsResult':raise Failure(422,'injected publication validator rejection')
            return validate(file,name,value)
        with patch.object(self.worker.tagging.contracts,'definition',side_effect=rejected):self.worker.run_once()
        current=self.c.get(self.base+'/jobs/'+pending['id']).json()['data'];self.assertEqual(current['state'],'failed');self.assertIsNone(current['output_version'])
        with self.app.state.store.connection() as db:self.assertEqual(db.execute('SELECT count(*) FROM objects').fetchone()[0],before)

    def test_work_limits_fail_whole_job_and_do_not_truncate_evidence(self):
        from unittest.mock import patch
        source,_,_=self.source();p=self.policy([tag('repeat',condition('orders','gte','2'))]);payload=dict(profile_input_versions=[source],tag_rule_version=p,calculation_mode='evaluation',purpose='analytics')
        with patch('aiec.tagging.MAX_INPUT_BYTES',1):self.post('/profiles/tags:calculate',payload,422)
        with patch('aiec.tagging.MAX_EVALUATIONS',1):self.post('/profiles/tags:calculate',payload,422)
        job=self.calculate([source],p)
        with self.app.state.store.connection() as db:before=db.execute('SELECT count(*) FROM objects').fetchone()[0]
        with patch('aiec.tagging.MAX_EVIDENCE_BYTES',1):self.worker.run_once()
        current=self.c.get(self.base+'/jobs/'+job['id']).json()['data'];self.assertEqual(current['state'],'failed');self.assertIsNone(current['output_version'])
        with self.app.state.store.connection() as db:self.assertEqual(db.execute('SELECT count(*) FROM objects').fetchone()[0],before)
