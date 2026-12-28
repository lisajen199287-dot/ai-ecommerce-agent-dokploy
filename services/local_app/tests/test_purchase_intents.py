"""Original054 API/worker; original upstream encoders are explicit unit doubles."""
import json,copy,uuid,unittest
import test_meanings
from aiec.store import encode,digest
class PurchaseIntentTests(unittest.TestCase):
 def setUp(self):
  self.g=test_meanings.MeaningTests('runTest');self.g.setUp();self.addCleanup(self.g.doCleanups);self.c,self.w,self.base,self.store,self.worker=self.g.c,self.g.w,self.g.base,self.g.store,self.g.worker;self.local='/local/workspaces/'+self.w+'/support/purchase-intents';_,meaning=self.g.complete();self.meaning=meaning['version'];self.get(self.local+'/setup')
  with self.store.transaction() as db:
   ctx=self.store.context(db);authority=self.g.f.app.state.purchase_intents.support.access.authority(db,self.w);service=self.g.f.app.state.purchase_intents.service;artifact=service.artifact(db,self.w,b'{"scope":"unit-double-profile"}','application/json',[]);provenance=service.provenance(db,self.w,[authority],authority);snapshot=dict(workspace_id=self.w,name='Explicit fictional profile unit input',kind='profile',base_kind='consumer',state='partial',mapping_version=authority,fields=[dict(id='consumer_id',label='Explicit identity',type='identifier',required=False,sensitivity='ordinary')],input_count=dict(state='known',value=1),accepted_count=dict(state='known',value=1),rejected_count=dict(state='known',value=0),quality_artifact=artifact,input_versions=[authority],provenance=provenance,created_for='analytics',evaluation_only=True);v=self.store.put(db,self.w,'dataset',dict(snapshot=snapshot,records=[dict(record_id='r1',external=None,source_position='explicit unit row1',cells=[dict(field_id='consumer_id',cell=dict(state='known',value='explicit-unmatched-fictional',type='identifier',derivation='observed',rule_version=None,model_version=None))])]),origin='fictional');v['snapshot']['version']=v['version'];db.execute('update objects set body=? where id=?',(encode(v),v['version']['id']));self.profile=v['version']
  self.definition=dict(name='Explicit local purchase policy',active=True,conversation_version=self.g.ctx,meaning_version=self.meaning,profile_version=self.profile,profile_identity_field='consumer_id',purchase_terms=['want to buy','购买','下单'],confirmed_local_processing=True,confirmed_profile_scope=True);self.policy_id=str(uuid.uuid4());self.policy=self.post(self.local+'/policies/'+self.policy_id,dict(self.definition,expected_version=None),method='put');self.payload=dict(conversation_version=self.g.ctx,meaning_version=self.meaning,profile_version=self.profile,policy_version=self.policy['version'],calculation_mode='evaluation',purpose='analytics')
 def get(self,path,status=200):
  r=self.c.get(path);self.assertEqual(r.status_code,status,r.text);return r.json().get('data')
 def post(self,path,p,status=200,key=None,method='post'):
  r=getattr(self.c,method)(path,json=p,headers={'Idempotency-Key':key or str(uuid.uuid4())});self.assertEqual(r.status_code,status,r.text);return r.json().get('data')
 def submit(self,p=None,status=202,key=None):return self.post(self.base+'/handoffs/purchase-intent:detect',p or self.payload,status,key)
 def complete(self):
  j=self.submit();self.assertTrue(self.worker.run_once());j=self.get(self.base+'/jobs/'+j['id']);self.assertEqual(j['state'],'succeeded',j['problems']);return j,self.get(self.local+'/results/'+j['output_version']['id'])
 def test_original_worker_result_fixed_ledger_unknown_profile_and_no_inference(self):
  calls=self.g.encoder.calls;j,v=self.complete();self.assertEqual(self.get(self.base+'/jobs/'+j['id']+'/result'),v['result']);self.assertEqual(self.g.encoder.calls,calls);self.assertEqual(v['analysis']['profile']['state'],'unknown');self.assertIsNone(v['result']['data']['intent']['confidence']['value']);self.assertFalse(v['actual_contact']);r=self.c.get(self.base+'/artifacts/'+v['artifact']['version']['id']+'/content');self.assertEqual(r.status_code,200,r.text);self.assertEqual(digest(r.content),v['artifact']['version']['sha256'])
 def test_source_and_permission_withdrawal_fence_result_bytes_and_replay(self):
  j=self.submit(key='same');self.assertEqual(j,self.submit(key='same'));self.worker.run_once();job=self.get(self.base+'/jobs/'+j['id']);v=self.get(self.local+'/results/'+job['output_version']['id'])
  with self.store.transaction() as db:db.execute("update origins set origin='revoked' where id=?",(self.profile['id'],))
  self.get(self.local+'/results/'+v['version']['id'],403);self.get(self.base+'/artifacts/'+v['artifact']['version']['id']+'/content',403);self.submit(status=403,key='same')
 def test_cancel_retry_and_unknown_inspection_no_duplicate(self):
  j=self.submit(key='retry-original');found=self.post(self.local+'/commands:inspect',dict(operation='detectPurchaseIntent',key='retry-original',payload=self.payload));self.assertEqual(found['value'],j);self.post(self.base+'/jobs/'+j['id']+':cancel',dict(expected_revision=j['revision']));old=self.get(self.base+'/jobs/'+j['id']);new=self.post(self.base+'/jobs/'+j['id']+':retry',dict(expected_revision=old['revision']));self.assertEqual(j['input_versions'],new['input_versions']);self.worker.run_once();self.assertEqual(self.get(self.base+'/jobs/'+new['id'])['state'],'succeeded')
 def test_new_message_fences_query_but_old_result_historical(self):
  _,v=self.complete();self.g.f.signed(dict(self.g.ingestion,expected_version=self.g.ctx,messages=[self.g.f.message('new','Actually I do not want to buy.')]),key='new');self.submit(status=409);self.assertEqual(self.get(self.local+'/results/'+v['version']['id'])['applicability'],'historical')
 def test_business_defaults_and_hash_mismatch_rejected(self):
  self.submit({k:v for k,v in self.payload.items() if k not in ['calculation_mode','purpose']},403);p=copy.deepcopy(self.payload);p['profile_version']['sha256']='0'*64;self.submit(p,409)
 def test_full_parent_model_ledger_and_own_ledger_tampering_rejected(self):
  _,v=self.complete()
  with self.store.transaction() as db:db.execute('update objects set content=? where id=?',(b'{}',v['artifact']['version']['id']))
  self.get(self.base+'/artifacts/'+v['artifact']['version']['id']+'/content',409);self.get(self.local+'/results/'+v['version']['id'],409)

 def test_current_permission_and_parent_model_full_ledger_rejected(self):
  _,v=self.complete()
  with self.store.transaction() as db:
   meaning=self.store.object(db,self.w,self.meaning['id'],'support_meaning_result')[0];db.execute('update objects set content=? where id=?',(b'{}',meaning['artifact']['version']['id']))
  self.submit(status=409);self.get(self.local+'/results/'+v['version']['id'],409)
 def test_policy_pause_marks_historical_and_rejects_new_job(self):
  _,v=self.complete();self.post(self.local+'/policies/'+self.policy_id,dict(self.definition,active=False,expected_version=self.policy['version']),method='put');self.submit(status=409);self.assertEqual(self.get(self.local+'/results/'+v['version']['id'])['applicability'],'historical')

 def test_current_read_permission_and_untrusted_policy_origin_fail_closed(self):
  _,v=self.complete()
  with self.store.transaction() as db:db.execute("update origins set origin='fictional' where id=?",(self.policy['version']['id'],))
  self.get(self.local+'/results/'+v['version']['id'],403)
  with self.store.transaction() as db:db.execute("update origins set origin='first_party' where id=?",(self.policy['version']['id'],));db.execute("update policy_permissions set active=0 where workspace=? and capability='policy.read'",(self.w,))
  self.get(self.local+'/results/'+v['version']['id'],403);self.get(self.local+'/results',403)
