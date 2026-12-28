"""Original055 API and worker; upstream neural encoders are explicit unit doubles."""
import copy,json,uuid,unittest
import test_purchase_intents
from test_emotions import EmotionDouble
from aiec.store import digest
class HandoffTimingTests(unittest.TestCase):
 def setUp(self):
  self.f=test_purchase_intents.PurchaseIntentTests('runTest');self.f.setUp();self.addCleanup(self.f.doCleanups);self.c,self.w,self.base,self.store,self.worker=self.f.c,self.f.w,self.f.base,self.f.store,self.f.worker;self.local='/local/workspaces/'+self.w+'/support/handoff-timings';_,purchase=self.f.complete();self.purchase=purchase['version'];app=self.f.g.f.app;app.state.emotions.initialize(True);app.state.emotion_trajectories.initialize(True);self.worker.emotion_encoder=EmotionDouble();eroot='/local/workspaces/'+self.w+'/support/emotions';model=self.get(eroot+'/setup')['model']['version'];ep=self.get(eroot+'/detection-policies')['items'][0]['version'];job=self.post(self.base+'/conversations/emotion:detect',dict(conversation_version=self.f.g.ctx,model_version=model,evaluation_policy_version=ep,calculation_mode='evaluation',purpose='analytics'),202);self.worker.run_once();self.emotion=self.get(self.base+'/jobs/'+job['id'])['output_version'];tp=self.get(eroot+'/trajectory-policies')['items'][0]['version'];job=self.post(self.base+'/conversations/emotion:track',dict(conversation_version=self.f.g.ctx,emotion_versions=[self.emotion],policy_version=tp,calculation_mode='evaluation',purpose='analytics'),202);self.worker.run_once();j=self.get(self.base+'/jobs/'+job['id']);self.assertEqual(j['state'],'succeeded',j['problems']);self.trajectory=j['output_version'];croot='/local/workspaces/'+self.w+'/support/complex-issues';cp=self.post(croot+'/policies/'+str(uuid.uuid4()),dict(expected_version=None,name='Explicit unit complexity',active=True,conversation_version=self.f.g.ctx,meaning_version=self.f.meaning,emotion_version=self.emotion,history_snapshot=None,confirmed_local_processing=True,confirmed_history_scope=True),method='put');job=self.post(self.base+'/handoffs/complexity:detect',dict(conversation_version=self.f.g.ctx,meaning_version=self.f.meaning,emotion_version=self.emotion,policy_version=cp['version'],calculation_mode='evaluation',purpose='analytics'),202);self.worker.run_once();j=self.get(self.base+'/jobs/'+job['id']);self.assertEqual(j['state'],'succeeded',j['problems']);self.complexity=j['output_version'];self.definition=dict(name='Explicit timing unit policy',active=True,conversation_version=self.f.g.ctx,complexity_version=self.complexity,purchase_intent_version=self.purchase,emotion_trajectory_version=self.trajectory,minimum_consumer_turns=2,escalate_negative_review=True,confirmed_local_processing=True);self.policy_id=str(uuid.uuid4());self.policy=self.post(self.local+'/policies/'+self.policy_id,dict(self.definition,expected_version=None),method='put');self.payload={k:self.definition[k] for k in ['conversation_version','complexity_version','purchase_intent_version','emotion_trajectory_version']};self.payload.update(policy_version=self.policy['version'],calculation_mode='evaluation',purpose='analytics')
 def get(self,path,status=200):
  r=self.c.get(path);self.assertEqual(r.status_code,status,r.text);return r.json().get('data')
 def post(self,path,p,status=200,key=None,method='post'):
  r=getattr(self.c,method)(path,json=p,headers={'Idempotency-Key':key or str(uuid.uuid4())});self.assertEqual(r.status_code,status,r.text);return r.json().get('data')
 def submit(self,p=None,status=202,key=None):return self.post(self.base+'/handoffs/timing:decide',p or self.payload,status,key)
 def complete(self):
  j=self.submit();self.worker.run_once();j=self.get(self.base+'/jobs/'+j['id']);self.assertEqual(j['state'],'succeeded',j['problems']);return j,self.get(self.local+'/results/'+j['output_version']['id'])
 def test_original_async_result_three_producers_and_full_ledger_without_new_nn(self):
  before=(self.f.g.encoder.calls,self.worker.emotion_encoder.calls);j,v=self.complete();self.assertEqual(self.get(self.base+'/jobs/'+j['id']+'/result'),v['result']);self.assertIn(v['result']['data']['decision'],['now','later','not_required','unknown']);self.assertEqual(v['result']['data']['decision'],v['analysis']['decision']);self.assertEqual(before,(self.f.g.encoder.calls,self.worker.emotion_encoder.calls));self.assertFalse(v['actual_handoff']);r=self.c.get(self.base+'/artifacts/'+v['artifact']['version']['id']+'/content');self.assertEqual(r.status_code,200,r.text);self.assertEqual(digest(r.content),v['artifact']['version']['sha256']);self.assertEqual(set(r.json()['upstream_ledgers']),{'complexity','purchase','trajectory'})
 def test_current_source_revocation_fences_result_bytes_and_original_key(self):
  j=self.submit(key='same');self.assertEqual(j,self.submit(key='same'));self.worker.run_once();v=self.get(self.local+'/results/'+self.get(self.base+'/jobs/'+j['id'])['output_version']['id'])
  with self.store.transaction() as db:db.execute("update origins set origin='revoked' where id=?",(self.purchase['id'],))
  self.get(self.local+'/results/'+v['version']['id'],403);self.get(self.base+'/artifacts/'+v['artifact']['version']['id']+'/content',403);self.submit(status=403,key='same')
 def test_cancel_retry_and_unknown_submission_keep_exact_original_inputs(self):
  j=self.submit(key='retry');found=self.post(self.local+'/commands:inspect',dict(operation='decideHandoffTiming',key='retry',payload=self.payload));self.assertEqual(found['value'],j);self.post(self.base+'/jobs/'+j['id']+':cancel',dict(expected_revision=j['revision']));old=self.get(self.base+'/jobs/'+j['id']);new=self.post(self.base+'/jobs/'+j['id']+':retry',dict(expected_revision=old['revision']));self.assertEqual(j['input_versions'],new['input_versions']);self.worker.run_once();self.assertEqual(self.get(self.base+'/jobs/'+new['id'])['state'],'succeeded')
 def test_changed_source_fences_new_decision_and_keeps_old_historical(self):
  _,v=self.complete();self.f.g.f.signed(dict(self.f.g.ingestion,expected_version=self.f.g.ctx,messages=[self.f.g.f.message('changed','Please speak to a human now.')]),key='changed');self.submit(status=409);self.assertEqual(self.get(self.local+'/results/'+v['version']['id'])['applicability'],'historical')
 def test_model_and_policy_defaults_cannot_be_used_as_business_authorization(self):
  self.submit({k:v for k,v in self.payload.items() if k not in ['calculation_mode','purpose']},403);p=copy.deepcopy(self.payload);p['emotion_trajectory_version']['sha256']='0'*64;self.submit(p,409)
 def test_full_producer_and_own_ledger_are_verified(self):
  _,v=self.complete()
  with self.store.transaction() as db:parent=self.store.object(db,self.w,self.complexity['id'],'support_complex_issue_result')[0];db.execute('update objects set content=? where id=?',(b'{}',parent['artifact']['version']['id']))
  self.submit(status=409);self.get(self.local+'/results/'+v['version']['id'],409)
 def test_atomic_result_publication_failure_leaves_no_partial_ledger(self):
  from unittest.mock import patch
  from aiec.store import Failure
  j=self.submit();put=self.store.put
  with self.store.connection() as db:before=db.execute('select count(*) from objects').fetchone()[0]
  def fail(db,w,kind,*a,**kw):
   if kind=='support_handoff_timing_result':raise Failure(500,'Explicit unit publication failure')
   return put(db,w,kind,*a,**kw)
  with patch.object(self.store,'put',side_effect=fail):self.worker.run_once()
  self.assertEqual(self.get(self.base+'/jobs/'+j['id'])['state'],'failed');self.assertEqual(self.get(self.local+'/results')['items'],[])
  with self.store.connection() as db:self.assertEqual(db.execute('select count(*) from objects').fetchone()[0],before)
