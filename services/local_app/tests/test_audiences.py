import unittest
import uuid
import copy
from unittest.mock import patch
from aiec.contracts import Contracts
from aiec.store import Failure
from concurrent.futures import ThreadPoolExecutor
import test_profiles as profile_fixture


class AudienceTests(unittest.TestCase):
    def setUp(self):
        self.fixture=profile_fixture.ProfilesTests(methodName='runTest');self.fixture.setUp();self.addCleanup(self.fixture.doCleanups)
        self.c,self.base,self.w=self.fixture.c,self.fixture.base,self.fixture.w
        payload=self.fixture.setup_payload();self.profile=self.fixture.fixture.result(self.fixture.post('/profiles:refresh',payload,202))['data']['profile_snapshot']
        self.identifier=str(uuid.uuid4());self.rules=dict(combine='and',groups=[dict(combine='and',conditions=[dict(field='tag:repeat',operator='eq',value=True,negated=False)])],missing='unknown')

    def save(self,rules=None,expected=None,identifier=None,status=200,patch_payload=None):
        payload=dict(name='明确条件圈选',profile_version=self.profile,rules=rules or self.rules,expected_version=expected,calculation_mode='evaluation',purpose='analytics')|(patch_payload or {})
        r=self.c.put(self.base+'/audiences/'+(identifier or self.identifier)+'/versions',json=payload,headers={'Idempotency-Key':str(uuid.uuid4())});self.assertEqual(r.status_code,status,r.text)
        return r.json().get('data',r.json())

    def preview(self,ref,status=200,key=None,**kwargs):
        r=self.c.post(self.base+'/audiences:preview',json=dict(audience_version=ref,calculation_mode='evaluation',purpose='analytics')|kwargs,headers={'Idempotency-Key':key or str(uuid.uuid4())});self.assertEqual(r.status_code,status,r.text)
        return r.json()['data']['data'] if status==200 else r.json()

    def quality(self,result):
        snapshot=self.c.get(self.base+'/datasets/'+result['preview_snapshot']['id']+'?purpose=analytics').json()['data']['snapshot']
        q=self.c.get(self.base+'/artifacts/'+snapshot['quality_artifact']['version']['id']+'/content').json()
        rows=self.c.get(self.base+'/datasets/'+result['preview_snapshot']['id']+'/records?purpose=analytics').json()['data']['items']
        return q,rows

    def count_objects(self):
        with self.fixture.app.state.store.connection() as db:return db.execute('SELECT count(*) FROM objects').fetchone()[0]

    def test_persist_reusable_rules_and_preview_typed_matches_without_inventing_ad_permission(self):
        payload=dict(name='明确重复付款条件',profile_version=self.profile,rules=self.rules,expected_version=None,calculation_mode='evaluation',purpose='analytics')
        r=self.c.put(self.base+'/audiences/'+self.identifier+'/versions',json=payload,headers={'Idempotency-Key':'save-first'});self.assertEqual(r.status_code,200,r.text)
        ref=r.json()['data']['audience_version']
        r=self.c.post(self.base+'/audiences:preview',json=dict(audience_version=ref,calculation_mode='evaluation',purpose='analytics'),headers={'Idempotency-Key':'preview-first'});self.assertEqual(r.status_code,200,r.text)
        data=r.json()['data']['data'];self.assertEqual(data['matched'],dict(state='known',value=1));self.assertEqual(data['unknown'],dict(state='known',value=1));self.assertEqual(data['eligible']['state'],'unknown');self.assertEqual(data['consent_excluded']['state'],'unknown')

    def test_fixed_legacy_and_current_profile_versions_work_but_unknown_producers_are_rejected(self):
        current=self.profile
        with patch('aiec.profile_compute.ALGORITHM','typed-observed-profile-v1'):
            legacy=self.fixture.fixture.result(self.fixture.post('/profiles:refresh',self.fixture.setup_payload(),202))['data']['profile_snapshot']
        for version in [legacy,current]:
            with self.subTest(version=version):
                self.profile=version
                ref=self.save(identifier=str(uuid.uuid4()))['audience_version']
                self.assertEqual(self.preview(ref)['matched']['value'],1)
        with patch('aiec.profile_compute.ALGORITHM','unrecognized-profile-producer'):
            self.profile=self.fixture.fixture.result(self.fixture.post('/profiles:refresh',self.fixture.setup_payload(),202))['data']['profile_snapshot']
        self.save(identifier=str(uuid.uuid4()),status=422)

    def test_all_any_and_negation_preserve_three_values_and_zero_has_no_ad_grant(self):
        negative=copy.deepcopy(self.rules);negative['groups'][0]['conditions'][0]['negated']=True
        r=self.preview(self.save(negative)['audience_version']);q,rows=self.quality(r);self.assertEqual([x['cells'][0]['cell']['value'] for x in rows],['900719925474099312345']);self.assertEqual(r['unknown']['value'],1)
        mixed=copy.deepcopy(self.rules);mixed['combine']='or';mixed['groups'].append(dict(combine='and',conditions=[dict(field='country',operator='eq',value='US',negated=False)]))
        old=self.c.get('/local/workspaces/'+self.w+'/audiences/definitions?purpose=analytics').json()['data']['items'][0]['version']
        r=self.preview(self.save(mixed,expected=old)['audience_version']);self.assertEqual((r['matched']['value'],r['unknown']['value']),(2,0))
        impossible=copy.deepcopy(mixed);impossible['combine']='and';impossible['groups'][1]['conditions'][0]['value']='DE'
        latest=self.c.get('/local/workspaces/'+self.w+'/audiences/definitions?purpose=analytics').json()['data']['items'][0]['version'];r=self.preview(self.save(impossible,expected=latest)['audience_version'])
        self.assertEqual((r['matched']['value'],r['unknown']['value']),(0,0));self.assertEqual(r['eligible']['state'],'unknown');self.assertEqual(self.quality(r)[0]['unmatched'],3)

    def test_numeric_nanosecond_and_exact_identifier_comparisons_use_source_types(self):
        for field,op,value in [('orders','gte','1.999999999999999999999999999999'),('at','gte','2026-10-30T10:00:00.123456789Z')]:
            rules=copy.deepcopy(self.rules);rules['groups'][0]['conditions'][0].update(field=field,operator=op,value=value)
            ref=self.save(rules,identifier=str(uuid.uuid4()))['audience_version'];result=self.preview(ref);self.assertEqual((result['matched']['value'],result['unknown']['value']),(1,1));self.assertEqual(self.quality(result)[1][0]['cells'][0]['cell']['value'],'0001')
        rules=copy.deepcopy(self.rules);rules['groups'][0]['conditions'][0].update(field='consumer_id',operator='eq',value='900719925474099312345')
        result=self.preview(self.save(rules)['audience_version']);self.assertEqual(result['matched']['value'],1);self.assertEqual(self.quality(result)[1][0]['cells'][0]['cell']['value'],'900719925474099312345')

    def test_business_mode_and_mismatched_purpose_fail_without_creating_a_rule_or_result(self):
        before=self.count_objects()
        for mode,purpose in [('business','advertising'),('business','analytics'),('evaluation','advertising')]:
            self.save(status=403,patch_payload=dict(calculation_mode=mode,purpose=purpose))
        self.assertEqual(before,self.count_objects());ref=self.save()['audience_version'];before=self.count_objects()
        for mode,purpose in [('business','advertising'),('business','analytics'),('evaluation','advertising')]:self.preview(ref,403,calculation_mode=mode,purpose=purpose)
        self.assertEqual(before,self.count_objects())

    def test_save_cas_history_pagination_and_old_preview_replay_are_fixed(self):
        first=self.save()['audience_version'];data=self.preview(first,key='known-preview');again=self.preview(first,key='known-preview');self.assertEqual(data['preview_snapshot'],again['preview_snapshot'])
        self.save(status=409);second=self.save(expected=first)['audience_version'];self.save(expected=first,status=409);self.preview(first,409,key='known-preview')
        self.assertEqual(self.c.get('/local/workspaces/'+self.w+'/audiences/versions/'+first['id']+'?purpose=analytics').json()['data']['current'],False)
        page=self.c.get('/local/workspaces/'+self.w+'/audiences/definitions/'+self.identifier+'/versions?purpose=analytics&limit=1').json()['data'];self.assertEqual(page['items'][0]['version'],second);self.assertTrue(page['page']['has_more'])
        tail=self.c.get('/local/workspaces/'+self.w+'/audiences/definitions/'+self.identifier+'/versions?purpose=analytics&limit=1&cursor='+page['page']['next_cursor']).json()['data'];self.assertEqual(tail['items'][0]['version'],first)
        other=self.c.get('/local/workspaces/'+self.fixture.fixture.other+'/audiences/definitions/'+self.identifier+'/versions?purpose=analytics&limit=1&cursor='+page['page']['next_cursor']);self.assertEqual(other.status_code,404)

    def test_wrong_kind_unknown_field_type_and_reference_hash_fail_before_write(self):
        before=self.count_objects()
        for profile in [self.fixture.tags,self.fixture.source,dict(self.profile,sha256='0'*64)]:self.save(status=409 if profile.get('sha256')=='0'*64 else 422,patch_payload=dict(profile_version=profile))
        for field,operator,value in [('missing','eq','x'),('country','gte','1'),('orders','gte',1.1),('orders','contains','2')]:
            rules=copy.deepcopy(self.rules);rules['groups'][0]['conditions'][0].update(field=field,operator=operator,value=value);self.save(rules,status=422)
        self.assertEqual(before,self.count_objects())

    def test_cross_space_and_member_revocation_reject_cached_preview_and_preserve_history(self):
        ref=self.save()['audience_version'];preview=self.preview(ref,key='same');other='/local/workspaces/'+self.fixture.fixture.other+'/audiences'
        self.assertEqual(self.c.get(other+'/definitions?purpose=analytics').json()['data']['items'],[]);self.assertEqual(self.c.get(other+'/versions/'+ref['id']+'?purpose=analytics').status_code,404)
        self.assertEqual(self.c.get(other+'/sources?purpose=analytics').json()['data']['items'],[])
        with self.fixture.app.state.store.transaction() as db:db.execute('UPDATE members SET active=0 WHERE workspace=?',(self.w,))
        self.preview(ref,404,key='same');self.assertEqual(self.c.get(self.base+'/datasets/'+preview['preview_snapshot']['id']+'?purpose=analytics').status_code,404)

    def test_publication_contract_failure_and_evidence_budget_roll_back_all_artifacts(self):
        ref=self.save()['audience_version'];before=self.count_objects();original=Contracts.definition
        def fail(instance,file,name,value):
            if name=='previewAudienceResult':raise Failure(500,'故障注入：输出契约失败。','internal_error')
            return original(instance,file,name,value)
        with patch.object(Contracts,'definition',new=fail):self.preview(ref,500)
        self.assertEqual(before,self.count_objects())
        with patch('aiec.audiences.MAX_EVIDENCE_BYTES',10):self.preview(ref,422)
        self.assertEqual(before,self.count_objects());self.assertEqual(self.preview(ref)['matched']['value'],1)

    def test_concurrent_revisions_have_one_winner_and_invalid_stable_id_cannot_write(self):
        self.save(identifier='not-a-uuid',status=422);ref=self.save()['audience_version']
        payload=dict(name='并行修订',profile_version=self.profile,rules=self.rules,expected_version=ref,calculation_mode='evaluation',purpose='analytics')
        def revise(_):return self.c.put(self.base+'/audiences/'+self.identifier+'/versions',json=payload,headers={'Idempotency-Key':str(uuid.uuid4())}).status_code
        with ThreadPoolExecutor(max_workers=2) as pool:statuses=list(pool.map(revise,range(2)))
        self.assertEqual(sorted(statuses),[200,409])
