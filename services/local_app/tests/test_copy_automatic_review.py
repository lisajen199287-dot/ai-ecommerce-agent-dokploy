import copy
import json
import unittest
import uuid
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch
from fastapi.testclient import TestClient
import test_copy_generation as fixture
from aiec.api import create_app


class AutomaticCopyReviewTests(unittest.TestCase):
    def setUp(self):
        self.f=fixture.CopyGenerationTests(methodName='runTest');self.f.setUp();self.addCleanup(self.f.doCleanups)
        self.c,self.w,self.base,self.local=self.f.c,self.f.w,self.f.base,self.f.local

    def library(self):
        r=self.c.get(self.local+'/review-library');self.assertEqual(r.status_code,200,r.text);return r.json()['data']

    def generated(self,styles=None):
        payload=dict(self.f.payload,styles=styles or ['理性说明']);job=self.f.queue(payload)
        self.assertEqual(self.f.runjob(job)['state'],'succeeded');value=self.f.f.f.result(job)['data']['copies'][0]
        return self.c.get(self.local+'/copies/'+value['version']['id']).json()['data']

    def automatic(self,value,status=200):
        r=self.c.get(self.local+'/automatic-reviews/'+value['automatic_review']['id']);self.assertEqual(r.status_code,status,r.text)
        return r.json()['data'] if status==200 else r.json()

    def dictionary(self,term):
        p=dict(name='运营自定义词库',purpose='analytics',definition=dict(kind='review_dictionary',entries=[dict(term=term,language='*',level='blocked',case_sensitive=False,reason='业务方自定义测试规则')]))
        r=self.c.post(self.base+'/business-policies',json=p,headers={'Idempotency-Key':str(uuid.uuid4())});self.assertEqual(r.status_code,200,r.text);return r.json()['data']

    def select(self,dictionary,revision,key=None):
        return self.c.put(self.local+'/review-library',json=dict(expected_revision=revision,dictionary_version=dictionary['definition']['version']),headers={'Idempotency-Key':key or str(uuid.uuid4())})

    def test_builtin_library_has_sources_and_generation_checks_without_manual_action(self):
        library=self.library();self.assertEqual(len(library['dictionary']['definition']['definition']['entries']),7)
        self.assertEqual(len(library['builtin']['library']['sources']),3)
        value=self.generated(['最佳']);record=self.automatic(value);review=record['result']['data']['review']
        self.assertEqual(record['automatic']['trigger'],'model_generation');self.assertEqual(review['dictionary_version'],library['selection']['dictionary_version'])
        self.assertEqual(len(review['findings']),1);self.assertEqual(review['findings'][0]['evidence'][0]['position']['start'],6)
        self.assertTrue(record['review_required']);self.assertEqual(record['quality_state'],'unknown')
        self.assertEqual(self.c.get(self.local+'/reviews').json()['data']['items'],[])

    def test_zero_hits_also_has_immutable_automatic_evidence(self):
        value=self.generated();record=self.automatic(value)
        self.assertEqual(record['result']['data']['review']['findings'],[])
        self.assertEqual(record['result']['data']['review']['content_version'],value['copy']['version'])
        self.assertEqual(self.automatic(value),record)

    def test_edit_rechecks_new_saved_content_without_rewriting_parent(self):
        old=self.generated();original=self.automatic(old)
        payload=dict(parent_version=old['copy']['version'],headline='😀 最佳',body='risk-free',cta='cure-all')
        r=self.c.post(self.local+'/copies/versions',json=payload,headers={'Idempotency-Key':'edited-risk'});self.assertEqual(r.status_code,200,r.text);child=r.json()['data']
        record=self.automatic(child);findings=record['result']['data']['review']['findings']
        self.assertEqual(len(findings),3);self.assertEqual(findings[0]['evidence'][0]['position'],dict(start=3,end=5,offset_unit='utf16_code_unit'))
        self.assertEqual(record['automatic']['trigger'],'operator_edit');self.assertNotEqual(child['automatic_review'],old['automatic_review'])
        historical=self.automatic(old);self.assertEqual(historical['result'],original['result']);self.assertEqual(historical['applicability']['state'],'historical_inputs')
        replay=self.c.post(self.local+'/copies/versions',json=payload,headers={'Idempotency-Key':'edited-risk'});self.assertEqual(replay.json()['data'],child)

    def test_custom_dictionary_selection_is_explicit_fixed_and_idempotent(self):
        original=self.generated();old=self.library();custom=self.dictionary('Fixed')
        r=self.select(custom,old['selection']['revision'],'choose-custom');self.assertEqual(r.status_code,200,r.text);chosen=r.json()['data']
        self.assertEqual(self.select(custom,old['selection']['revision'],'choose-custom').json()['data'],chosen)
        stale=self.select(custom,old['selection']['revision']);self.assertEqual(stale.status_code,409)
        new=self.generated();record=self.automatic(new)
        self.assertEqual(record['result']['data']['review']['dictionary_version'],custom['definition']['version'])
        self.assertEqual(record['result']['data']['review']['findings'][0]['severity'],'blocking')
        historical=self.automatic(original);self.assertTrue(historical['applicability']['automatic_selection_changed'])
        self.assertEqual(historical['applicability']['state'],'historical_inputs')

    def test_concurrent_selection_changes_only_one_revision(self):
        library=self.library();custom=self.dictionary('Fixed')
        with ThreadPoolExecutor(max_workers=2) as pool:results=list(pool.map(lambda _:self.select(custom,library['selection']['revision']),range(2)))
        self.assertEqual(sorted(r.status_code for r in results),[200,409]);self.assertEqual(self.library()['selection']['revision'],library['selection']['revision']+1)

    def test_revoked_dictionary_blocks_generation_and_does_not_return_partial_copies(self):
        ref=self.library()['selection']['dictionary_version'];store=self.f.f.f.app.state.store
        with store.transaction() as db:db.execute("UPDATE origins SET origin='quarantined' WHERE id=?",(ref['id'],))
        job=self.f.queue();done=self.f.runjob(job);self.assertEqual(done['state'],'failed');self.assertEqual(self.f.count('copy'),0)
        self.assertTrue(self.f.attempt(job)['responses']);self.assertEqual(self.c.get(self.local+'/review-library').status_code,403)

    def test_review_publication_fault_rolls_back_all_copies_and_preserves_raw_attempt(self):
        store=self.f.f.f.app.state.store;original=store.put
        def fail(db,w,kind,*args,**kwargs):
            if kind=='copy_auto_review':raise RuntimeError('injected automatic review failure')
            return original(db,w,kind,*args,**kwargs)
        job=self.f.queue()
        with patch.object(store,'put',side_effect=fail):done=self.f.runjob(job)
        self.assertEqual(done['state'],'failed');self.assertEqual(self.f.count('copy'),0);self.assertEqual(self.f.count('copy_set'),0);self.assertEqual(self.f.count('copy_auto_review'),0)
        self.assertEqual(len(self.f.attempt(job)['responses']),3)

    def test_changed_dictionary_digest_or_other_workspace_is_rejected(self):
        library=self.library();custom=self.dictionary('Fixed');bad=copy.deepcopy(custom);bad['definition']['version']['sha256']='0'*64
        self.assertIn(self.select(bad,library['selection']['revision']).status_code,[409,422])
        other=self.f.f.f.other;r=self.c.get('/local/workspaces/'+other+'/copy/automatic-reviews/'+self.generated()['automatic_review']['id']);self.assertEqual(r.status_code,404)
        r=self.c.put(self.local+'/review-library',json=[],headers={'Idempotency-Key':'bad-selection'});self.assertEqual(r.status_code,422)

    def test_restart_keeps_selection_and_existing_automatic_result(self):
        custom=self.dictionary('Fixed');self.select(custom,self.library()['selection']['revision']);before=self.library();copy=self.generated();review=self.automatic(copy)
        app=create_app(self.f.f.f.folder.name);c=TestClient(app,base_url='http://127.0.0.1:8787',headers={'X-AIEC-Local':'1'});self.addCleanup(c.close)
        session=c.post('/local/session').json();c.headers['Authorization']='Bearer '+session['token']
        self.assertEqual(c.get(self.local+'/review-library').json()['data'],before)
        self.assertEqual(c.get(self.local+'/automatic-reviews/'+copy['automatic_review']['id']).json()['data'],review)


if __name__=='__main__':unittest.main()
