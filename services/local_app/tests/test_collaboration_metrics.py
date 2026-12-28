"""Original057 public seam over actual producer records; model doubles remain explicit."""
import copy,json,unittest,uuid
from unittest.mock import patch
import test_service_metrics,test_handoffs
from aiec.store import digest,Failure

class CollaborationMetricTests(unittest.TestCase):
 def setUp(self):
  self.f=test_service_metrics.ServiceMetricTests('runTest');self.f.setUp();self.addCleanup(self.f.doCleanups);self.c,self.w,self.base,self.store=self.f.c,self.f.w,self.f.base,self.f.store;self.local='/local/workspaces/'+self.w+'/support/collaboration-metrics'
 def get(self,*a,**kw):return self.f.get(*a,**kw)
 def post(self,*a,**kw):return self.f.post(*a,**kw)
 def definition(self,base=None,review=None,basis='requested'):
  return self.post(self.local+'/definitions',dict(name='Explicit unit collaboration definition',service_definition_version=(base or self.f.definition())['version'],review_snapshot=review,accuracy_basis=basis,confirmed_evaluation=True))
 def query(self,d,status=200,key=None,**kw):
  p=self.f.payload(d);p.update(kw);return self.post(self.base+'/metrics/collaboration:query',p,status,key)
 def labels(self,expected=False,**patches):
  base=self.f.definition();ctx=base['context_versions'][0];review=dict(context_version=ctx,expected_need_human=expected,observed_at='2026-10-30T13:00:00Z',note='Independent explicitly fictional label, authored separately from timing output.');review.update(patches)
  with self.store.transaction() as db:
   v=self.store.put(db,self.w,'dataset',dict(snapshot=dict(name='Independent synthetic handoff labels',base_kind='feedback',kind='feedback',created_for='analytics',state='ready',fields=[dict(id=k) for k in ['connection_id','conversation_id','handoff_review']],input_versions=[]),records=[dict(record_id='review1',cells=[dict(field_id=k,cell=dict(state='known',value=v,type='text')) for k,v in dict(connection_id=self.f.connection,conversation_id=self.f.f.conversation,handoff_review=json.dumps(review)).items()])]),origin='fictional')
  return v['version']
 def report(self,v):return self.get(self.local+'/results/'+v['data']['report_version']['id'])
 def test_sync_native_unknown_labels_outcomes_and_unsent_reply_never_counted(self):
  d=self.definition();v=self.query(d);self.assertEqual(v['operation_id'],'queryCollaborationMetrics');m={x['key']:x for x in v['data']['metrics']};self.assertEqual(m['conversation_volume']['value']['value'],1)
  for k in ['handoff_accuracy','resolution_rate','satisfaction_rate','first_response_mean_seconds','handoff_accept_mean_seconds']:self.assertEqual(m[k]['value']['state'],'unknown')
  r=self.report(v);self.assertFalse(r['real_consumer_effect_verified']);self.assertEqual(r['analysis']['collaboration']['unknown'],1);self.assertEqual(len(r['analysis']['normalized_records'][0]['messages']),2)
 def test_declared_outcomes_and_independent_label_have_separate_denominators_and_exact_ledger(self):
  d=self.definition(self.f.definition(self.f.observation()),self.labels());v=self.query(d,key='once');self.assertEqual(v,self.query(d,key='once'));m={x['key']:x for x in v['data']['metrics']}
  for k in ['handoff_accuracy','resolution_rate','satisfaction_rate']:self.assertEqual((m[k]['numerator'],m[k]['denominator'],m[k]['value']['value']),(1,1,1))
  self.assertEqual(m['first_response_mean_seconds']['value']['value'],120);r=self.report(v);a=r['artifact'];raw=self.c.get(self.base+'/artifacts/'+a['version']['id']+'/content');self.assertEqual(raw.status_code,200,raw.text);self.assertEqual(digest(raw.content),a['version']['sha256']);self.assertEqual(json.loads(raw.content)['analysis'],r['analysis']);self.assertFalse(r['real_consumer_effect_verified'])
 def test_closed_local_lifecycle_is_not_evidence_of_resolution(self):
  state=self.get('/local/workspaces/'+self.w+'/support/setup')['state_tracking'];conv=self.f.conversation
  for cmd in ['start','resolve','close']:conv=self.post(self.base+'/conversations/'+self.f.f.conversation+':transition',dict(expected_version=conv['version'],command=cmd,trigger_message_ids=[conv['messages'][0]['id']],rule_version=state['rule_version'],reason='Explicit local lifecycle '+cmd))['data']['conversation']
  v=self.query(self.definition());m=next(x for x in v['data']['metrics'] if x['key']=='resolution_rate');self.assertEqual(m['value']['state'],'unknown');self.assertEqual(self.report(v)['analysis']['normalized_records'][0]['statuses'],[])
 def test_missing_or_future_labels_keep_unknown_not_zero(self):
  for ref in [self.labels(None),self.labels(False,observed_at='2099-01-01T00:00:00Z')]:
   m=next(x for x in self.query(self.definition(review=ref))['data']['metrics'] if x['key']=='handoff_accuracy');self.assertEqual(m['value']['state'],'unknown');self.assertIsNone(m['numerator']);self.assertEqual(m['denominator'],1)
 def test_explicit_disagreement_is_zero_while_empty_queue_remains_unknown(self):
  d=self.definition(review=self.labels(True));v=self.query(d);m=next(x for x in v['data']['metrics'] if x['key']=='handoff_accuracy');self.assertEqual((m['numerator'],m['denominator'],m['value']['value']),(0,1,0));window=dict(self.f.window,start='2026-10-30T10:00:00.001Z');v=self.query(d,window=window);m=next(x for x in v['data']['metrics'] if x['key']=='handoff_accuracy');self.assertEqual(m['value']['state'],'unknown');self.assertEqual(m['denominator'],0)
 def test_stale_context_and_duplicate_review_rows_are_rejected(self):
  bad=dict(self.f.definition()['context_versions'][0],sha256='0'*64)
  ref=self.labels(False,context_version=bad);self.post(self.local+'/definitions',dict(name='Stale label',service_definition_version=self.f.definition()['version'],review_snapshot=ref,accuracy_basis='confirmed',confirmed_evaluation=True),409)
  ref=self.labels();v=self.f.store_read(ref);v.pop('version');v['snapshot'].pop('version',None);v['records']*=2
  with self.store.transaction() as db:ref=self.store.put(db,self.w,'dataset',v,origin='fictional')['version']
  self.post(self.local+'/definitions',dict(name='Duplicate label',service_definition_version=self.f.definition()['version'],review_snapshot=ref,accuracy_basis='confirmed',confirmed_evaluation=True),422)
 def test_new_source_fences_query_but_history_remains_immutable(self):
  d=self.definition();v=self.query(d);r=self.report(v);self.f.f.signed(dict(self.f.ingest,expected_version=self.f.conversation['version'],messages=[self.f.f.message('new-collaboration','New original consumer question.')]),key='new-collaboration');self.query(d,409);after=self.report(v);self.assertEqual(after['applicability'],'historical');self.assertEqual(after['analysis'],r['analysis'])
 def test_source_revocation_blocks_report_bytes_and_original_key_replay(self):
  ref=self.labels();d=self.definition(review=ref);v=self.query(d,key='revoke')
  with self.store.transaction() as db:db.execute("update origins set origin='revoked' where id=?",(ref['id'],))
  self.get(self.local+'/results/'+v['data']['report_version']['id'],403);self.get(self.base+'/artifacts/'+v['data']['ledger_artifact']['version']['id']+'/content',403);self.query(d,403,key='revoke')
 def test_business_defaults_roles_and_unknown_inspection(self):
  d=self.definition();p=self.f.payload(d);raw={k:v for k,v in p.items() if k not in ['purpose','calculation_mode']};self.post(self.base+'/metrics/collaboration:query',raw,403);v=self.query(d,key='inspect-query');q=self.post(self.local+'/commands:inspect',dict(operation='queryCollaborationMetrics',key='inspect-query',payload=p));self.assertEqual(q['value'],v);self.post(self.local+'/commands:inspect',dict(operation='queryCollaborationMetrics',key='inspect-query',payload=dict(p,connection_ids=[])),409)
  with self.store.transaction() as db:db.execute("update policy_permissions set active=0 where workspace=? and capability='policy.read'",(self.w,))
  self.get(self.local+'/results/'+v['data']['report_version']['id'],403)
 def test_read_surfaces_and_inspection_work_while_independent_writer_holds_lock(self):
  d=self.definition();v=self.query(d,key='reader');p=self.f.payload(d)
  with self.store.connection() as db:
   db.execute('BEGIN IMMEDIATE')
   for path in ['/setup','/definitions','/base-definitions','/reviews','/results','/results/'+v['data']['report_version']['id']]:self.get(self.local+path)
   self.post(self.local+'/commands:inspect',dict(operation='queryCollaborationMetrics',key='reader',payload=p));db.rollback()
 def test_readonly_signed_pagination_survives_writer_and_denies_tamper_or_changed_scope(self):
  d=self.definition();body={k:v for k,v in d.items() if k!='version'}
  with self.store.transaction() as db:
   for i in range(24):self.store.put(db,self.w,'support_collaboration_metric_definition',dict(body,name='Explicit pagination fixture '+str(i)))
  with self.store.connection() as db:
   before=db.execute('select count(*) from pages').fetchone()[0];db.execute('BEGIN IMMEDIATE');p=self.get(self.local+'/definitions?limit=20');cursor=p['page']['next_cursor'];self.assertTrue(cursor);q=self.get(self.local+'/definitions?limit=20&cursor='+cursor);self.assertEqual(len(q['items']),5);self.assertEqual(len({v['version']['id'] for v in p['items']+q['items']}),25);self.assertEqual(db.execute('select count(*) from pages').fetchone()[0],before);db.rollback()
  self.get(self.local+'/definitions?limit=19&cursor='+cursor,409);self.get(self.local+'/definitions?limit=20&cursor='+cursor+'bad',409);self.definition();self.get(self.local+'/definitions?limit=20&cursor='+cursor,409)
 def test_changed_connection_version_requires_explicit_new_definition(self):
  d=self.definition();v=self.query(d)
  with self.store.transaction() as db:
   row=db.execute('select ref from support_connections where id=?',(self.f.connection,)).fetchone();ref=json.loads(row[0]);old=self.store.object(db,self.w,ref['id'])[0];body={k:x for k,x in old.items() if k!='version'};new=self.store.put(db,self.w,'support_connection',dict(body,fixture_revision_note='Explicit independent version fixture'),revision=ref['revision']+1);db.execute('update support_connections set ref=? where id=?',(json.dumps(new['version']),self.f.connection))
  self.query(d,409);self.assertEqual(self.report(v)['applicability'],'historical')
 def test_atomic_report_failure_does_not_publish_orphan_ledger_or_replay(self):
  d=self.definition();original=self.store.put
  with self.store.connection() as db:before=db.execute('select count(*) from objects').fetchone()[0]
  def fail(db,w,kind,*a,**kw):
   if kind=='support_collaboration_metric_report':raise Failure(500,'Explicit unit report publication failure')
   return original(db,w,kind,*a,**kw)
  with patch.object(self.store,'put',side_effect=fail):self.query(d,500,key='rollback')
  with self.store.connection() as db:self.assertEqual(db.execute('select count(*) from objects').fetchone()[0],before);self.assertFalse(db.execute("select 1 from commands where operation='queryCollaborationMetrics' and key='rollback'").fetchone())

class CollaborationHandoffTests(unittest.TestCase):
 def test_actual_request_and_accept_records_are_distinct_and_version_fenced(self):
  f=test_handoffs.HandoffTests('runTest');f.setUp();self.addCleanup(f.doCleanups);local='/local/workspaces/'+f.w+'/support/collaboration-metrics';base='/local/workspaces/'+f.w+'/support/service-metrics';connection=f.f.f.g.f.binding['connection_id']
  def definition(basis):
   sd=f.post(base+'/definitions',dict(name='Actual unit source',mode='native',connection_ids=[connection],observation_snapshot=None,confirmed_evaluation=True));return f.post(local+'/definitions',dict(name='Actual unit handoff',service_definition_version=sd['version'],review_snapshot=None,accuracy_basis=basis,confirmed_evaluation=True))
  def query(d,status=200):return f.post(f.base+'/metrics/collaboration:query',dict(window=dict(start='2026-10-30T00:00:00Z',end='2026-10-31T00:00:00Z',time_zone='UTC',market='unit'),connection_ids=[connection],definition_version=d['version'],calculation_mode='evaluation',purpose='analytics'),status)
  view=f.view(f.request());d=definition('requested');v=query(d);m={x['key']:x for x in v['data']['metrics']};self.assertEqual(m['handoff_requested_count']['value']['value'],1);self.assertEqual(m['handoff_confirmed_count']['value']['value'],0);self.assertEqual(m['handoff_accuracy']['value']['state'],'unknown');f.control(view,'accept');query(d,409);self.assertEqual(f.get(local+'/results/'+v['data']['report_version']['id'])['applicability'],'historical');d=definition('confirmed');v=query(d);m={x['key']:x for x in v['data']['metrics']};self.assertEqual(m['handoff_confirmed_count']['value']['value'],1);self.assertGreaterEqual(m['handoff_accept_mean_seconds']['value']['value'],0);r=f.get(local+'/results/'+v['data']['report_version']['id']);self.assertEqual(len(r['analysis']['collaboration']['rows'][0]['history']),2);self.assertEqual(r['analysis']['collaboration']['rows'][0]['receipt']['status'],'confirmed')
