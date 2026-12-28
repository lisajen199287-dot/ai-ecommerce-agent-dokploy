import copy
import json
import unittest
import uuid
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch
from fastapi.testclient import TestClient
import test_copy_generation as fixture
from aiec.api import create_app


class CopyReviewTests(unittest.TestCase):
    def setUp(self):
        self.f=fixture.CopyGenerationTests(methodName='runTest');self.f.setUp();self.addCleanup(self.f.doCleanups)
        self.c,self.w,self.base,self.local=self.f.c,self.f.w,self.f.base,self.f.local
        job=self.f.queue();self.f.runjob(job)
        self.original=self.f.f.f.result(job)['data']['copies'][0]
        self.copy=self.edit('😀 BEST best', 'Straße guaranteed delivery. aaA waterproof')
        self.definition=dict(kind='review_dictionary',entries=[
            dict(term='best',language='en',level='caution',case_sensitive=False,reason='虚构比较规则'),
            dict(term='STRASSE',language='en',level='blocked',case_sensitive=False,reason='模拟词条'),
            dict(term='guaranteed delivery',language='en',level='blocked',case_sensitive=False,reason='缺少承诺依据'),
            dict(term='aa',language='en',level='caution',case_sensitive=False,reason='测试重叠'),
            dict(term='waterproof',language='zh',level='blocked',case_sensitive=False,reason='语言不同不匹配')])
        self.dictionary=self.policy(self.definition)
        self.payload=dict(copy_version=self.copy['copy']['version'],dictionary_version=self.dictionary['definition']['version'],calculation_mode='evaluation',purpose='analytics')

    def edit(self,headline,body,parent=None):
        r=self.c.post(self.local+'/copies/versions',json=dict(parent_version=(parent or self.original)['version'],headline=headline,body=body),headers={'Idempotency-Key':str(uuid.uuid4())});self.assertEqual(r.status_code,200,r.text);return r.json()['data']

    def policy(self,definition,status=200):
        r=self.c.post(self.base+'/business-policies',content=json.dumps(dict(name='虚构词库',definition=definition,purpose='analytics')),headers={'Idempotency-Key':str(uuid.uuid4()),'Content-Type':'application/json'});self.assertEqual(r.status_code,status,r.text);return r.json()['data'] if status==200 else r.json()

    def review(self,payload=None,status=200,key=None):
        r=self.c.post(self.base+'/copy:review',json=payload or self.payload,headers={'Idempotency-Key':key or str(uuid.uuid4())});self.assertEqual(r.status_code,status,r.text);return r.json()['data'] if status==200 else r.json()

    def history(self):
        r=self.c.get(self.local+'/reviews?copy_id='+self.copy['copy']['version']['id']);self.assertEqual(r.status_code,200,r.text);return r.json()['data']

    def test_native_review_persists_exact_utf16_hits_risks_and_provenance(self):
        result=self.review();review=result['data']['review'];self.assertEqual(review['scope'],'dictionary_check_not_platform_approval');self.assertEqual(review['content_version'],self.payload['copy_version']);self.assertEqual(review['dictionary_version'],self.payload['dictionary_version'])
        spans=[(f['evidence'][0]['field'],f['evidence'][0]['position']['start'],f['evidence'][0]['position']['end'],f['severity']) for f in review['findings']]
        self.assertEqual(spans,[('headline',3,7,'review'),('headline',8,12,'review'),('body',0,6,'blocking'),('body',7,26,'blocking'),('body',28,30,'review'),('body',29,31,'review')])
        for f in review['findings']:
            evidence=f['evidence'][0];self.assertEqual(evidence['source']['version'],self.payload['copy_version']);self.assertEqual(evidence['position']['offset_unit'],'utf16_code_unit')
        record=self.history()['items'][0];self.assertEqual(record['result'],result);self.assertEqual(record['applicability']['state'],'fixed_inputs_unchanged');self.assertTrue(record['review_required']);self.assertEqual(record['quality_state'],'unknown')
        self.assertEqual(result['data']['provenance']['rule_version'],self.payload['dictionary_version'])

    def test_zero_hits_also_persists_and_never_sets_quality_or_approval(self):
        self.copy=self.edit('Fictional cup','304 stainless steel');self.payload['copy_version']=self.copy['copy']['version'];result=self.review();self.assertEqual(result['data']['review']['findings'],[]);self.assertEqual(self.history()['items'][0]['result'],result)
        read=self.c.get(self.local+'/copies/'+self.copy['copy']['version']['id']).json()['data'];self.assertEqual(read['quality_state'],'unknown');self.assertTrue(read['review_required'])

    def test_explicit_action_text_is_versioned_reviewed_and_preserved_by_legacy_edits(self):
        parent=self.copy['copy'];payload=dict(parent_version=parent['version'],headline='Fictional cup',body='304 stainless steel.',cta='GUARANTEED delivery')
        r=self.c.post(self.local+'/copies/versions',json=payload,headers={'Idempotency-Key':'action-text'});self.assertEqual(r.status_code,200,r.text);child=r.json()['data']['copy'];self.assertEqual(child['cta'],'GUARANTEED delivery')
        self.payload['copy_version']=child['version'];findings=self.review()['data']['review']['findings'];self.assertEqual(len(findings),1);self.assertEqual(findings[0]['evidence'][0]['field'],'cta');self.assertEqual(findings[0]['evidence'][0]['position'],dict(start=0,end=19,offset_unit='utf16_code_unit'))
        legacy=self.edit('Another title','304 stainless steel.',child);self.assertEqual(legacy['copy']['cta'],child['cta']);self.assertNotIn('cta',self.c.get(self.local+'/copies/'+parent['version']['id']).json()['data']['copy'])
        for text in ['x'*301,'bad\0text']:
            r=self.c.post(self.local+'/copies/versions',json=dict(payload,cta=text),headers={'Idempotency-Key':str(uuid.uuid4())});self.assertEqual(r.status_code,422,r.text)

    def test_literal_case_sensitive_language_and_casefold_expansion_boundaries(self):
        self.copy=self.edit('😀 ß s S a.b aXb BEST Best','');self.payload['copy_version']=self.copy['copy']['version']
        definition=dict(kind='review_dictionary',entries=[dict(term=t,language=l,case_sensitive=s,level='caution',reason=t) for t,l,s in [('s','en',False),('a.b','en',True),('BEST','en',True),('Best','en-US',True),('ß','*',True)]])
        d=self.policy(definition);self.payload['dictionary_version']=d['definition']['version'];r=self.review();hits=[(f['message'],f['evidence'][0]['position']['start'],f['evidence'][0]['position']['end']) for f in r['data']['review']['findings']]
        self.assertEqual(hits,[('ß',3,4),('s',5,6),('s',7,8),('a.b',9,12),('BEST',17,21),('s',19,20),('s',24,25)])

    def test_dictionary_revisions_and_copy_edits_make_old_result_historical(self):
        result=self.review();old=self.history()['items'][0];self.edit('New','',self.copy['copy'])
        p=dict(name='新词库',definition=dict(self.definition,entries=self.definition['entries'][:1]),purpose='analytics',expected_version=self.payload['dictionary_version'])
        r=self.c.post(self.base+'/business-policies/'+self.dictionary['head']['policy_id']+'/versions',json=p,headers={'Idempotency-Key':'dictionary-edit'});self.assertEqual(r.status_code,200,r.text)
        current=self.c.get(self.local+'/reviews/'+old['version']['id']).json()['data'];self.assertEqual(current['result'],result);self.assertEqual(current['applicability']['state'],'historical_inputs');self.assertTrue(current['applicability']['copy_has_later_edits']);self.assertTrue(current['applicability']['dictionary_has_later_version'])
        self.assertEqual(self.c.get(self.local+'/copies/'+self.copy['copy']['version']['id']).json()['data'],self.copy)

    def test_default_business_mixed_context_wrong_kind_hash_and_space_rejected(self):
        old={k:v for k,v in self.payload.items() if k not in ['purpose','calculation_mode']};self.review(old,403)
        for m,p in [('business','advertising'),('business','analytics'),('evaluation','advertising')]:self.review(dict(self.payload,calculation_mode=m,purpose=p),403)
        self.review(dict(old,purpose='analytics'),422);self.review(dict(self.payload,dictionary_version=self.payload['copy_version']),404)
        bad=copy.deepcopy(self.payload);bad['copy_version']['sha256']='0'*64;self.review(bad,409)
        self.review(dict(self.payload,copy_version=self.dictionary['definition']['version']),404)
        r=self.c.post('/v1/workspaces/'+self.f.f.f.other+'/copy:review',json=self.payload,headers={'Idempotency-Key':'other'});self.assertEqual(r.status_code,404)
        self.assertEqual(self.c.post(self.base+'/copy:review?extra=1',json=self.payload).status_code,422)

    def test_invalid_dictionary_entries_are_rejected_without_silent_cleanup(self):
        e=self.definition['entries'][0]
        for changes in [dict(term=' '),dict(term='bad\0x'),dict(language=' '),dict(language='not_a_tag'),dict(reason=' '),dict(term='\ud800')]:
            self.policy(dict(kind='review_dictionary',entries=[dict(e,**changes)]),422)
        self.policy(dict(kind='review_dictionary',entries=[e,dict(e,term='BEST')]),422)

    def test_current_source_or_dictionary_revocation_blocks_cached_and_history_read(self):
        result=self.review(key='saved-review');identifier=self.history()['items'][0]['version']['id']
        for ref in [self.f.f.source['version'],self.payload['dictionary_version'],dict(id=identifier)]:
            with self.f.f.f.app.state.store.transaction() as db:
                old=db.execute('SELECT origin FROM origins WHERE id=?',(ref['id'],)).fetchone()[0];db.execute("UPDATE origins SET origin='quarantined' WHERE id=?",(ref['id'],))
            self.review(status=403,key='saved-review');self.assertEqual(self.c.get(self.local+'/reviews/'+identifier).status_code,403);self.assertEqual(self.c.get(self.local+'/reviews').status_code,403)
            with self.f.f.f.app.state.store.transaction() as db:db.execute('UPDATE origins SET origin=? WHERE id=?',(old,ref['id']))
        self.assertEqual(self.review(key='saved-review'),result)

    def test_current_org_membership_is_checked_before_cached_response(self):
        self.review(key='org-check')
        with self.f.f.f.app.state.store.transaction() as db:db.execute('UPDATE organization_members SET active=0')
        self.review(status=404,key='org-check');self.assertEqual(self.c.get(self.local+'/reviews').status_code,404)

    def test_changed_content_cannot_keep_the_old_input_or_review_digest(self):
        self.review(key='digest-check');identifier=self.history()['items'][0]['version']['id'];store=self.f.f.f.app.state.store
        for ref in [self.payload['copy_version'],self.payload['dictionary_version'],dict(id=identifier)]:
            with store.transaction() as db:
                old=db.execute('SELECT body FROM objects WHERE id=?',(ref['id'],)).fetchone()[0];value=json.loads(old)
                if 'headline' in value:value['headline']='Changed without a new version'
                elif 'definition' in value:value['definition']['entries'][0]['reason']='Changed without a new version'
                else:value['result']['data']['review']['findings']=[]
                db.execute('UPDATE objects SET body=? WHERE id=?',(json.dumps(value),ref['id']))
            self.review(status=409,key='digest-check');self.assertEqual(self.c.get(self.local+'/reviews/'+identifier).status_code,409)
            with store.transaction() as db:db.execute('UPDATE objects SET body=? WHERE id=?',(old,ref['id']))

    def test_concurrent_replay_is_one_durable_record_and_key_reuse_conflicts(self):
        with ThreadPoolExecutor(max_workers=2) as pool:results=list(pool.map(lambda _:self.review(key='same-review'),range(2)))
        self.assertEqual(results[0],results[1]);self.assertEqual(len(self.history()['items']),1)
        other=self.edit('Another','');self.review(dict(self.payload,copy_version=other['copy']['version']),409,key='same-review')

    def test_output_validation_fault_rolls_back_review_and_command(self):
        contracts=self.f.f.f.app.state.store
        original=contracts.put
        def fail(db,w,kind,*args,**kwargs):
            value=original(db,w,kind,*args,**kwargs)
            if kind=='copy_review':raise RuntimeError('injected review save fault')
            return value
        with patch.object(contracts,'put',side_effect=fail),self.assertRaises(RuntimeError):self.review(key='rollback')
        self.assertEqual(self.history()['items'],[]);self.review(key='rollback');self.assertEqual(len(self.history()['items']),1)

    def test_too_many_hits_fail_atomically_without_truncation(self):
        self.copy=self.edit('a'*1000,'aa');self.payload['copy_version']=self.copy['copy']['version'];d=self.policy(dict(kind='review_dictionary',entries=[dict(term='a',language='en',case_sensitive=True,level='blocked',reason='测试上限')]))
        self.payload['dictionary_version']=d['definition']['version'];self.review(status=422);self.assertEqual(self.history()['items'],[])

    def test_restart_and_pagination_preserve_saved_results(self):
        result=self.review();record=self.history()['items'][0]
        app=create_app(self.f.f.f.folder.name);client=TestClient(app,base_url='http://127.0.0.1:8787',headers={'X-AIEC-Local':'1'});ctx=client.post('/local/session').json();client.headers['Authorization']='Bearer '+ctx['token'];self.addCleanup(client.close)
        self.assertEqual(client.get(self.local+'/reviews/'+record['version']['id']).json()['data']['result'],result)
        self.review();r=self.c.get(self.local+'/reviews?limit=1').json()['data'];self.assertEqual(len(r['items']),1);cursor=r['page']['next_cursor'];self.assertTrue(cursor);r2=self.c.get(self.local+'/reviews?limit=1&cursor='+cursor).json()['data'];self.assertEqual(len(r2['items']),1);self.assertNotEqual(r['items'][0]['version'],r2['items'][0]['version'])
        self.assertEqual(self.c.get(self.local+'/reviews?limit=1&limit=2').status_code,422)


if __name__=='__main__':unittest.main()
