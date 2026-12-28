"""Original056 transitions over genuine producer ledgers with explicit unit model doubles."""
import copy,json,unittest,uuid
from unittest.mock import patch
import test_handoff_timings,test_support_context
from aiec.store import digest,Failure
class HandoffTests(unittest.TestCase):
 def setUp(self):
  self.f=test_handoff_timings.HandoffTimingTests('runTest');original=test_support_context.SupportContextTests.message
  def human(source,identifier='m1',text='unit source',sender='consumer'):
   return original(source,identifier,text+(' Please speak to a human immediately.' if identifier=='m2' else ''),sender)
  with patch.object(test_support_context.SupportContextTests,'message',human):self.f.setUp()
  self.addCleanup(self.f.doCleanups);self.c,self.w,self.base,self.store=self.f.c,self.f.w,self.f.base,self.f.store;self.local='/local/workspaces/'+self.w+'/support/handoffs';self.lib=self.f.f.g.f.app.state.handoffs;_,self.decision=self.f.complete();self.assertEqual(self.decision['analysis']['decision'],'now');self.conversation=self.f.f.g.f.conversation;self.payload=dict(expected_conversation_version=self.f.f.g.ctx,decision_version=self.decision['version'],recipient_ref=None,reason='Explicit fictional source-bound handoff');self.route=self.base+'/conversations/'+self.conversation+'/handoffs'
 def get(self,path,status=200):
  r=self.c.get(path);self.assertEqual(r.status_code,status,r.text);return r.json().get('data')
 def post(self,path,p,status=200,key=None):
  r=self.c.post(path,json=p,headers={'Idempotency-Key':key or str(uuid.uuid4())});self.assertEqual(r.status_code,status,r.text);return r.json().get('data')
 def request(self,key='request-original',p=None,status=200):return self.post(self.route,p or self.payload,status,key)
 def view(self,result):return self.get(self.local+'/versions/'+result['data']['handoff']['version']['id'])
 def control(self,v,command,**kw):return self.post(self.local+'/records/'+v['id']+':control',dict(expected_version=v['version'],expected_conversation_version=v['current_conversation']['version'],command=command,reason='Explicit unit '+command,confirmed_owned_local=True),**kw)
 def test_original_request_complete_bundle_frozen_accept_and_human_continuation(self):
  with self.store.transaction() as db:self.lib.support.create_draft(db,self.store.context(db)['actor'],self.w,dict(conversation_id=self.conversation,context_version=self.payload['expected_conversation_version'],body='Historical unit operator draft',confirmed=True))
  r=self.request();self.assertIsNone(r['data']['transfer_proposal']);v=self.view(r);self.assertEqual(v['handoff']['state'],'requested');self.assertTrue(v['current_conversation']['assistant_frozen']);self.assertEqual(v['current_conversation']['ownership'],'transfer_requested');self.assertEqual(len(v['bundle']['conversation']['messages']),2);self.assertEqual(len(v['bundle']['drafts']),1);self.assertIn('analysis',v['bundle']['entities']);self.assertEqual(v['bundle']['reason'],self.payload['reason']);a=v['bundle']['artifact'];raw=self.c.get(self.base+'/artifacts/'+a['version']['id']+'/content');self.assertEqual(raw.status_code,200,raw.text);self.assertEqual(digest(raw.content),a['version']['sha256']);self.assertFalse(v['vendor_verified']);v=self.control(v,'accept');self.assertEqual(v['handoff']['state'],'human_owned');self.assertEqual(v['handoff']['receipt']['status'],'confirmed');self.assertEqual(v['current_conversation']['ownership'],'human');self.assertTrue(v['current_conversation']['assistant_frozen']);self.post(self.local+'/records/'+v['id']+'/drafts',dict(expected_version=v['version'],context_version=v['current_conversation']['version'],body='Explicit fictional human continues the case.',confirmed_owned_local=True));self.assertEqual(len(self.get(self.local+'/records/'+v['id'])['drafts']),1)
 def test_failure_compensation_freezes_until_explicit_retry_and_accept(self):
  v=self.control(self.view(self.request()),'reject');self.assertEqual(v['handoff']['state'],'failed');self.assertEqual(v['handoff']['receipt']['status'],'rejected');self.assertEqual(v['current_conversation']['ownership'],'transfer_failed');self.assertTrue(v['current_conversation']['assistant_frozen']);self.control(v,'accept',status=409);v=self.control(v,'retry');self.assertEqual(v['handoff']['state'],'requested');self.assertTrue(v['current_conversation']['assistant_frozen']);self.assertEqual(self.control(v,'accept')['handoff']['state'],'human_owned');self.assertEqual(len(v['history']),3)
 def test_replay_and_unknown_inspection_do_not_duplicate_or_revalidate_own_freeze_as_stale(self):
  r=self.request();self.assertEqual(self.request(),r);v=self.control(self.view(r),'accept');self.assertEqual(self.request(),r);found=self.post(self.local+'/commands:inspect',dict(operation='requestHandoff:'+self.conversation,key='request-original',payload=self.payload));self.assertEqual(found['state'],'recorded');self.assertEqual(found['value'],r);self.request(key='different',status=409);self.assertEqual(len(self.get(self.local+'/records')['items']),1)
 def test_new_message_requires_explicit_full_bundle_refresh_and_old_bundle_unchanged(self):
  v=self.view(self.request());bundle=v['bundle'];old=v['version'];f=self.f.f.g.f;f.signed(dict(self.f.f.g.ingestion,expected_version=v['current_conversation']['version'],messages=[f.message('new-public','New detail after the handoff request.')]),key='new-public');v=self.get(self.local+'/records/'+v['id']);self.assertTrue(v['needs_context_refresh']);self.assertTrue(v['current_conversation']['assistant_frozen']);self.control(v,'accept',status=409);v=self.control(v,'refresh');self.assertFalse(v['needs_context_refresh']);self.assertEqual(len(v['bundle']['conversation']['messages']),3);self.assertTrue(v['bundle']['model_context_applicability'].startswith('historical'));self.assertEqual(self.get(self.local+'/versions/'+old['id'])['bundle'],bundle);self.assertEqual(self.control(v,'accept')['handoff']['state'],'human_owned')
 def test_stale_versions_and_unrecognized_recipient_are_not_assigned(self):
  p=copy.deepcopy(self.payload);p['recipient_ref']=str(uuid.uuid4());self.request(p=p,status=403);v=self.view(self.request());self.control(v,'refresh');self.control(v,'accept',status=409)
 def test_source_or_role_revocation_and_complete_ledger_tampering_fence_replay_and_download(self):
  r=self.request();v=self.view(r);a=v['bundle']['artifact']['version'];path=self.base+'/artifacts/'+a['id']+'/content'
  with self.store.transaction() as db:db.execute("update origins set origin='revoked' where id=?",(self.decision['version']['id'],))
  self.get(self.local+'/records/'+v['id'],403);self.get(path,403);self.request(status=403)
  with self.store.transaction() as db:db.execute("update origins set origin='first_party' where id=?",(self.decision['version']['id'],));db.execute('update objects set content=? where id=?',(b'{}',a['id']))
  self.get(path,409);self.get(self.local+'/records/'+v['id'],409);self.assertGreaterEqual(self.get(self.local+'/records')['unavailable_count'],1)
 def test_atomic_bundle_failure_rolls_back_freeze_and_no_false_handoff(self):
  original=self.store.put
  def fail(db,w,kind,*a,**kw):
   if kind=='support_handoff_context':raise Failure(500,'Explicit unit bundle publication failure')
   return original(db,w,kind,*a,**kw)
  with patch.object(self.store,'put',side_effect=fail):self.request(status=500)
  with self.store.transaction() as db:
   current,_=self.lib.support.read(db,self.store.context(db)['actor'],self.w,self.conversation);self.assertEqual(current['version'],self.payload['expected_conversation_version']);self.assertFalse(current['assistant_frozen']);self.assertEqual(db.execute('select count(*) from support_handoff_heads').fetchone()[0],0)
 def test_current_read_and_review_roles_session_and_space_are_rechecked(self):
  r=self.request();v=self.view(r);path=self.local+'/records/'+v['id'];self.assertEqual(self.c.get(path,headers={'Authorization':''}).status_code,401)
  with self.store.transaction() as db:
   other=next(x['id'] for x in self.store.context(db)['workspaces'] if x['id']!=self.w);roles=db.execute("select rowid,active from policy_permissions where workspace=? and capability='policy.read'",(self.w,)).fetchall();db.execute("update policy_permissions set active=0 where workspace=? and capability='policy.read'",(self.w,))
  self.get(path,403);self.get(self.local+'/records',403);self.request(status=403)
  with self.store.transaction() as db:db.executemany('update policy_permissions set active=? where rowid=?',[(v,i) for i,v in roles]);db.execute("update policy_permissions set active=0 where workspace=? and capability='policy.review'",(self.w,))
  self.request(status=403);self.get(path.replace(self.w,other),404)
 def test_lost_control_reply_inspection_recovers_original_without_double_accept(self):
  v=self.view(self.request());p=dict(expected_version=v['version'],expected_conversation_version=v['current_conversation']['version'],command='accept',reason='Explicit acceptance',confirmed_owned_local=True);path=self.local+'/records/'+v['id']+':control';result=self.post(path,p,key='accept-once');self.assertEqual(self.post(path,p,key='accept-once'),result);found=self.post(self.local+'/commands:inspect',dict(operation='controlHandoff:'+v['id'],key='accept-once',payload=p));self.assertEqual(found['value'],result);self.post(path,p,409,key='racing-accept');self.assertEqual(len(self.get(self.local+'/records/'+v['id'])['history']),2)
 def test_long_original_reason_not_truncated_and_draft_before_accept_is_blocked(self):
  p=dict(self.payload,reason='界'*4000);v=self.view(self.request(p=p));self.assertEqual(v['bundle']['reason'],p['reason']);self.assertEqual(v['handoff']['reason'],p['reason']);self.post(self.local+'/records/'+v['id']+'/drafts',dict(expected_version=v['version'],context_version=v['current_conversation']['version'],body='Not accepted yet',confirmed_owned_local=True),409);self.request(p=dict(self.payload,reason='界'*4001),status=422,key='too-long')
 def test_stale_pre_request_conversation_is_not_frozen_or_overwritten(self):
  f=self.f.f.g.f;current=f.signed(dict(self.f.f.g.ingestion,expected_version=self.payload['expected_conversation_version'],messages=[f.message('new-head','New question before handoff.')]),key='new-head')['conversation'];self.request(status=409)
  with self.store.transaction() as db:v,_=self.lib.support.read(db,self.store.context(db)['actor'],self.w,self.conversation);self.assertEqual(v['version'],current['version']);self.assertFalse(v['assistant_frozen']);self.assertEqual(db.execute('select count(*) from support_handoff_heads').fetchone()[0],0)
 def test_accept_publication_failure_preserves_requested_freeze_without_orphan_receipt(self):
  v=self.view(self.request());original=self.store.put
  with self.store.connection() as db:before=db.execute("select count(*) from objects where kind='support_handoff_receipt'").fetchone()[0]
  def fail(db,w,kind,*a,**kw):
   if kind=='support_handoff':raise Failure(500,'Explicit acceptance publication failure')
   return original(db,w,kind,*a,**kw)
  with patch.object(self.store,'put',side_effect=fail):self.control(v,'accept',status=500)
  current=self.get(self.local+'/records/'+v['id']);self.assertEqual(current['version'],v['version']);self.assertEqual(current['handoff']['state'],'requested');self.assertEqual(current['current_conversation']['ownership'],'transfer_requested');self.assertTrue(current['current_conversation']['assistant_frozen'])
  with self.store.connection() as db:self.assertEqual(db.execute("select count(*) from objects where kind='support_handoff_receipt'").fetchone()[0],before)
 def test_new_message_after_human_acceptance_preserves_package_and_allows_current_human_draft(self):
  v=self.control(self.view(self.request()),'accept');bundle=v['bundle'];f=self.f.f.g.f;current=f.signed(dict(self.f.f.g.ingestion,expected_version=v['current_conversation']['version'],messages=[f.message('after-human','Explicit new question during human handling.')]),key='after-human')['conversation'];v=self.get(self.local+'/records/'+v['id']);self.assertEqual(v['handoff']['state'],'human_owned');self.assertEqual(v['current_conversation']['ownership'],'human');self.assertTrue(v['current_conversation']['assistant_frozen']);self.assertTrue(v['needs_context_refresh']);self.assertEqual(v['bundle'],bundle);self.post(self.local+'/records/'+v['id']+'/drafts',dict(expected_version=v['version'],context_version=current['version'],body='Human handles the newly arrived message.',confirmed_owned_local=True));v=self.get(self.local+'/records/'+v['id']);self.assertEqual(len(v['drafts']),1);self.assertEqual(v['drafts'][0]['context_version'],current['version'])
 def test_read_and_recovery_surfaces_work_under_another_writer_without_audit_writes(self):
  r=self.request();v=self.view(r);artifact=v['bundle']['artifact']['version'];paths=[self.local+'/setup',self.local+'/records/'+v['id'],self.local+'/versions/'+v['version']['id'],self.local+'/records',self.local+'/decisions',self.base+'/artifacts/'+artifact['id']+'/content']
  with self.store.connection() as db:
   db.execute('BEGIN IMMEDIATE');before=db.execute('select count(*) from audit').fetchone()[0]
   try:
    for path in paths:self.get(path)
    value=self.post(self.local+'/commands:inspect',dict(operation='requestHandoff:'+self.conversation,key='request-original',payload=self.payload));self.assertEqual(value['state'],'recorded');self.assertEqual(db.execute('select count(*) from audit').fetchone()[0],before)
   finally:db.execute('ROLLBACK')
