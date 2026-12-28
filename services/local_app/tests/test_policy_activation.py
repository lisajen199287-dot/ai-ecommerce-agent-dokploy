import copy
import json
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch
from fastapi.testclient import TestClient
import test_application as fixture


class PolicyActivationTests(unittest.TestCase):
    def setUp(self):
        self.f=fixture.WorkflowTests(methodName='runTest');self.f.setUp();self.addCleanup(self.f.tearDown)
        self.c,self.base=self.f.client,self.f.base
        self.source=self.f.imported();self.rule=self.f.standard_policy();self.sample(self.rule)

    def sample(self,ref):
        job=self.f.post('/datasets:standardize',dict(source_versions=[self.source['version']],rule_version=ref,calculation_mode='evaluation',purpose='analytics'),202);self.assertTrue(self.f.worker.run_once());return self.f.result(job)['data']['dataset_version']

    def policy(self,ref=None):
        r=self.c.get(self.base+'/business-policies/'+self.rule['id']+'?purpose=analytics'+('&version='+str(ref['revision']) if ref else ''));self.assertEqual(r.status_code,200,r.text);return r.json()['data']

    def prepare(self,ref=None,status=200,key=None):
        read=self.policy(ref);return self.f.post('/business-policies/'+self.rule['id']+':prepare-activation',dict(candidate_version=read['definition']['version'],expected_head_version=read['head']['version'],reason='明确虚构本机样例，核对旧值与新规则后启用',purpose='analytics'),status,key)

    def review(self,p,decision='approved',status=200,key=None):
        return self.f.post('/actions/'+p['version']['id']+'/reviews',dict(proposal_version=p['version'],payload_sha256=p['payload_sha256'],decision=decision),status,key)

    def execute(self,p,r,status=200,key=None):
        return self.f.post('/actions/'+p['version']['id']+'/executions',dict(proposal_version=p['version'],payload_sha256=p['payload_sha256'],review_id=r['id']),status,key)

    def test_prepare_review_execute_switches_head_with_actual_readable_first_party_evidence(self):
        before=self.policy();p=self.prepare();self.assertEqual(p['kind'],'activate_policy');self.assertEqual(p['target']['platform'],'first_party');self.assertEqual(p['before_version'],before['head']['version']);self.assertIsNone(p['payload']['previous_version']);self.assertIsNone(self.policy()['head']['active_definition_version'])
        r=self.review(p)
        with self.f.app.state.store.connection() as db:self.assertEqual(r['reviewer_id'],self.f.app.state.store.context(db)['actor'])
        execution=self.execute(p,r);self.assertEqual(execution['state'],'confirmed');head=self.policy()['head'];self.assertEqual(head['active_definition_version'],self.rule);self.assertEqual(head['latest_definition_version'],self.rule);self.assertEqual(head['version']['revision'],before['head']['version']['revision']+1);self.assertEqual(head['last_activation_execution_id'],execution['id'])
        receipt=execution['receipts'][0];self.assertEqual(receipt['evidence']['origin'],'first_party');self.assertEqual(receipt['external_object'],p['target']);self.assertIsNone(receipt['external_request_id'])
        evidence=self.c.get('/local/workspaces/'+self.f.workspace+'/policy-actions/evidence/'+receipt['evidence']['id']);self.assertEqual(evidence.status_code,200,evidence.text);self.assertEqual(evidence.json()['data']['head_after'],head)
        self.assertEqual(self.c.get(self.base+'/executions/'+execution['id']).json()['data'],execution)

    def test_rejection_and_newest_decision_prevent_execution_of_old_approval(self):
        p=self.prepare();approved=self.review(p);self.review(p,'rejected');self.execute(p,approved,409);self.assertIsNone(self.policy()['head']['active_definition_version'])
        latest=self.review(p);self.assertEqual(self.execute(p,latest)['state'],'confirmed')

    def test_bad_hash_foreign_target_version_and_missing_test_sample_are_rejected(self):
        read=self.policy();new=self.f.post('/business-policies/'+self.rule['id']+'/versions',dict(name='尚未试算的候选',expected_version=self.rule,definition=read['definition']['definition'],purpose='analytics'))
        self.prepare(new['definition']['version'],412)
        self.sample(new['definition']['version']);p=self.prepare(new['definition']['version']);bad=copy.deepcopy(p);bad['payload_sha256']='0'*64;self.review(bad,status=409)
        payload=dict(candidate_version=new['definition']['version'],expected_head_version=dict(new['head']['version'],sha256='0'*64),reason='bad head',purpose='analytics');self.f.post('/business-policies/'+self.rule['id']+':prepare-activation',payload,409)
        self.f.post('/business-policies/'+self.rule['id']+':prepare-activation',dict(payload,expected_head_version=new['head']['version'],purpose='advertising'),403)
        path='/actions/'+p['version']['id'];self.assertEqual(self.c.get('/v1/workspaces/'+self.f.other+path).status_code,404)

    def test_concurrent_execution_and_replay_switch_once_without_reapproving_after_expiry(self):
        p=self.prepare();r=self.review(p);body=dict(proposal_version=p['version'],payload_sha256=p['payload_sha256'],review_id=r['id']);path=self.base+'/actions/'+p['version']['id']+'/executions'
        with ThreadPoolExecutor(max_workers=4) as pool:responses=list(pool.map(lambda n:self.c.post(path,json=body,headers={'Idempotency-Key':'execute-'+str(n)}),range(6)))
        self.assertTrue(all(x.status_code==200 for x in responses),[(x.status_code,x.text) for x in responses]);self.assertEqual(len({x.json()['data']['id'] for x in responses}),1);head=self.policy()['head'];self.assertEqual(head['version']['revision'],2)
        self.assertEqual(self.execute(p,r,key='execute-0'),responses[0].json()['data'])

    def actor(self,capabilities=(),organization=True):
        import secrets
        from aiec.store import uid,digest
        actor=uid();token=secrets.token_urlsafe(32)
        with self.f.app.state.store.transaction() as db:
            org=db.execute('SELECT org FROM workspaces WHERE id=?',(self.f.workspace,)).fetchone()[0]
            db.execute('INSERT INTO members VALUES(?,?,1)',(actor,self.f.workspace))
            if organization:db.execute('INSERT INTO organization_members VALUES(?,?,1)',(actor,org))
            for cap in capabilities:db.execute('INSERT INTO policy_permissions VALUES(?,?,?,1)',(actor,self.f.workspace,cap))
            import time
            db.execute('INSERT INTO sessions VALUES(?,?,?)',(digest(token.encode()),actor,time.time()+3600))
        return actor,dict(self.c.headers,authorization='Bearer '+token)

    def test_roles_are_separate_and_forged_headers_or_space_membership_do_not_grant_review(self):
        p=self.prepare();root_review=self.review(p);actor,headers=self.actor(['policy.read'])
        body=dict(proposal_version=p['version'],payload_sha256=p['payload_sha256'],decision='approved')
        self.assertEqual(self.c.post(self.base+'/actions/'+p['version']['id']+'/reviews',json=body,headers=dict(headers,**{'Idempotency-Key':'denied','X-Role':'admin','X-Reviewer':actor})).status_code,403)
        self.assertEqual(self.c.get(self.base+'/actions/'+p['version']['id'],headers=headers).status_code,200)
        missing_org,missing_headers=self.actor(['policy.read','policy.review'],organization=False)
        self.assertEqual(self.c.get(self.base+'/actions/'+p['version']['id'],headers=missing_headers).status_code,404)
        with self.f.app.state.store.transaction() as db:db.execute('INSERT INTO policy_permissions VALUES(?,?,?,1)',(actor,self.f.workspace,'policy.review'))
        review=self.c.post(self.base+'/actions/'+p['version']['id']+'/reviews',json=body,headers=dict(headers,**{'Idempotency-Key':'allowed'}));self.assertEqual(review.status_code,200,review.text);self.assertEqual(review.json()['data']['reviewer_id'],actor)
        execution=dict(proposal_version=p['version'],payload_sha256=p['payload_sha256'],review_id=review.json()['data']['id'])
        self.assertEqual(self.c.post(self.base+'/actions/'+p['version']['id']+'/executions',json=execution,headers=dict(headers,**{'Idempotency-Key':'cannot-execute'})).status_code,403)
        self.assertEqual(self.execute(p,review.json()['data'])['state'],'confirmed')

    def test_revoked_cached_review_and_restored_access_do_not_revive_old_approval(self):
        p=self.prepare();review=self.review(p,key='cached-review')
        with self.f.app.state.store.transaction() as db:db.execute("UPDATE policy_permissions SET active=0 WHERE workspace=? AND capability='policy.review'",(self.f.workspace,))
        self.review(p,status=403,key='cached-review')
        with self.f.app.state.store.transaction() as db:db.execute("UPDATE policy_permissions SET active=1 WHERE workspace=? AND capability='policy.review'",(self.f.workspace,))
        self.assertEqual(self.review(p,key='cached-review'),review);self.execute(p,review,409);self.assertIsNone(self.policy()['head']['active_definition_version'])
        new=self.prepare();self.assertEqual(self.execute(new,self.review(new))['state'],'confirmed')

    def test_review_expiration_requires_fresh_decision_but_completed_execution_replay_is_a_fact(self):
        import time
        p=self.prepare();review=self.review(p);future=time.time()+601
        with patch('aiec.policy_actions.time.time',return_value=future):self.execute(p,review,409)
        fresh=self.review(p);self.assertNotEqual(fresh['id'],review['id']);execution=self.execute(p,fresh,key='confirmed');head=self.policy()['head']
        with patch('aiec.policy_actions.time.time',return_value=future):self.assertEqual(self.execute(p,fresh,key='confirmed'),execution)
        self.assertEqual(self.policy()['head'],head)

    def test_head_aba_does_not_allow_a_stale_proposal_and_drafts_preserve_active_pointer(self):
        first=self.prepare();self.execute(first,self.review(first));read=self.policy();definition=copy.deepcopy(read['definition']['definition']);definition['imputations'][0]['value']['value']='7'
        second=self.f.post('/business-policies/'+self.rule['id']+'/versions',dict(name='第二定义',definition=definition,expected_version=self.rule,purpose='analytics'));self.assertEqual(second['head']['active_definition_version'],self.rule);v2=second['definition']['version'];self.sample(v2)
        stale=self.prepare(v2);old_review=self.review(stale);valid=self.prepare(v2);self.execute(valid,self.review(valid));back=self.prepare(self.rule);self.execute(back,self.review(back));current=self.policy()['head'];self.assertEqual(current['active_definition_version'],self.rule);self.assertEqual(current['latest_definition_version'],v2)
        self.execute(stale,old_review,409);self.assertEqual(self.policy()['head'],current);self.assertGreater(current['version']['revision'],stale['before_version']['revision'])

    def test_organization_revocation_blocks_existing_cache_and_restart_does_not_regrant_deleted_rights(self):
        from aiec.api import create_app
        p=self.prepare();review=self.review(p,key='org-cache')
        with self.f.app.state.store.transaction() as db:db.execute('UPDATE organization_members SET active=0')
        self.assertEqual(self.c.get(self.base+'/actions/'+p['version']['id']).status_code,404);self.review(p,status=404,key='org-cache');create_app(self.f.path)
        self.assertEqual(self.c.get(self.base+'/datasets/'+self.source['version']['id']+'?purpose=analytics').status_code,404)
        with self.f.app.state.store.transaction() as db:db.execute('UPDATE organization_members SET active=1');db.execute("DELETE FROM policy_permissions WHERE workspace=? AND capability='policy.review'",(self.f.workspace,))
        create_app(self.f.path);self.review(p,status=403,key='org-cache')

    def test_failed_receipt_transaction_preserves_head_and_retry_applies_once(self):
        p=self.prepare();review=self.review(p);before=self.policy()['head'];store=self.f.app.state.store;put=store.put
        def fail(*args,**kwargs):
            if args[2]=='policy_execution_evidence':raise RuntimeError('simulated interruption after head write')
            return put(*args,**kwargs)
        body=dict(proposal_version=p['version'],payload_sha256=p['payload_sha256'],review_id=review['id'])
        with patch.object(store,'put',side_effect=fail):
            with TestClient(self.f.app,base_url='http://127.0.0.1:8787',headers=dict(self.c.headers),raise_server_exceptions=False) as client:
                response=client.post(self.base+'/actions/'+p['version']['id']+'/executions',json=body,headers={'Idempotency-Key':'retry-failure'});self.assertEqual(response.status_code,500)
        self.assertEqual(self.policy()['head'],before)
        with store.connection() as db:self.assertEqual(db.execute('SELECT count(*) FROM activation_executions').fetchone()[0],0)
        result=self.execute(p,review,key='retry-failure');self.assertEqual(result['state'],'confirmed');self.assertEqual(self.execute(p,review,key='retry-failure'),result)

    def test_evidence_cannot_bypass_action_read_capability_and_activation_does_not_grant_business_use(self):
        p=self.prepare();execution=self.execute(p,self.review(p));evidence=execution['receipts'][0]['evidence']['id']
        self.assertEqual(self.c.get(self.base+'/artifacts/'+evidence+'/content').status_code,404)
        self.f.post('/datasets:standardize',dict(source_versions=[self.source['version']],rule_version=self.rule,calculation_mode='business',purpose='analytics'),403)
        with self.f.app.state.store.transaction() as db:db.execute("UPDATE policy_permissions SET active=0 WHERE workspace=? AND capability='policy.read'",(self.f.workspace,))
        self.assertEqual(self.c.get('/local/workspaces/'+self.f.workspace+'/policy-actions/evidence/'+evidence).status_code,403)
        self.assertEqual(self.c.get(self.base+'/executions/'+execution['id']).status_code,403)

    def test_duplicate_authorization_is_rejected_instead_of_choosing_a_role(self):
        p=self.prepare();_,other=self.actor(['policy.read'])
        headers=[('Authorization',self.c.headers['authorization']),('Authorization',other['authorization'])]
        self.assertEqual(self.c.get(self.base+'/actions/'+p['version']['id'],headers=headers).status_code,401)

    def test_all_rejected_trial_is_not_a_valid_activation_sample_and_client_cannot_supply_reviewer(self):
        read=self.policy();definition=copy.deepcopy(read['definition']['definition']);definition['transformations']=[dict(field_id='title',operation='parse_decimal')]
        bad=self.f.post('/business-policies/'+self.rule['id']+'/versions',dict(name='全部失败的试算规则',definition=definition,expected_version=self.rule,purpose='analytics'))['definition']['version'];self.sample(bad);self.prepare(bad,412)
        p=self.prepare(self.rule);body=dict(proposal_version=p['version'],payload_sha256=p['payload_sha256'],decision='approved',reviewer_id='00000000-0000-4000-8000-000000000000');self.f.post('/actions/'+p['version']['id']+'/reviews',body,422)

    def test_different_proposals_compete_for_same_head_and_cursor_does_not_survive_access_aba(self):
        read=self.policy();definition=copy.deepcopy(read['definition']['definition']);definition['imputations'][0]['value']['value']='7';v2=self.f.post('/business-policies/'+self.rule['id']+'/versions',dict(name='竞态定义2',definition=definition,expected_version=self.rule,purpose='analytics'))['definition']['version'];self.sample(v2)
        a,b=self.prepare(self.rule),self.prepare(v2);ra,rb=self.review(a),self.review(b)
        def run(pair):
            p,r=pair;return self.c.post(self.base+'/actions/'+p['version']['id']+'/executions',json=dict(proposal_version=p['version'],payload_sha256=p['payload_sha256'],review_id=r['id']),headers={'Idempotency-Key':p['version']['id']})
        with ThreadPoolExecutor(max_workers=2) as pool:responses=list(pool.map(run,[(a,ra),(b,rb)]))
        self.assertEqual(sorted(r.status_code for r in responses),[200,409]);self.assertEqual(self.policy()['head']['version']['revision'],3)
        url='/local/workspaces/'+self.f.workspace+'/policy-actions?policy_id='+self.rule['id']+'&limit=1';page=self.c.get(url);self.assertEqual(page.status_code,200,page.text);cursor=page.json()['data']['page']['next_cursor'];self.assertTrue(cursor)
        with self.f.app.state.store.transaction() as db:db.execute("UPDATE policy_permissions SET active=0 WHERE workspace=? AND capability='policy.read'",(self.f.workspace,))
        self.assertEqual(self.c.get(url+'&cursor='+cursor).status_code,403)
        with self.f.app.state.store.transaction() as db:db.execute("UPDATE policy_permissions SET active=1 WHERE workspace=? AND capability='policy.read'",(self.f.workspace,))
        self.assertEqual(self.c.get(url+'&cursor='+cursor).status_code,409)

    def test_dataset_cursor_is_invalid_after_organization_withdrawal_and_restore(self):
        url=self.base+'/datasets?purpose=analytics&limit=1';page=self.c.get(url);self.assertEqual(page.status_code,200);cursor=page.json()['data']['page']['next_cursor'];self.assertTrue(cursor)
        with self.f.app.state.store.transaction() as db:db.execute('UPDATE organization_members SET active=0')
        self.assertEqual(self.c.get(url+'&cursor='+cursor).status_code,404)
        with self.f.app.state.store.transaction() as db:db.execute('UPDATE organization_members SET active=1')
        self.assertEqual(self.c.get(url+'&cursor='+cursor).status_code,409)
