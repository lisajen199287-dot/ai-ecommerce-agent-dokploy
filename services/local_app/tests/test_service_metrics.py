import copy,json,unittest,uuid
import test_support_context
from aiec.store import digest

class ServiceMetricTests(unittest.TestCase):
 def setUp(self):
  self.f=test_support_context.SupportContextTests('runTest');self.f.setUp();self.addCleanup(self.f.doCleanups);self.f.configured();self.c,self.w,self.base,self.store=self.f.c,self.f.w,self.f.base,self.f.app.state.store;self.local='/local/workspaces/'+self.w+'/support/service-metrics';self.connection=self.f.binding['connection_id'];q=self.f.message('metrics-q','Explicit fictional question.');a=self.f.message('metrics-a','Explicit fictional reply.',sender='assistant');a['occurred_at']='2026-10-30T10:02:00Z';self.ingest=dict(connection_id=self.connection,messages=[q,a],expected_version=None);self.conversation=self.f.signed(self.ingest)['conversation'];self.setup=self.get(self.local+'/setup');self.window=dict(start='2026-10-30T00:00:00Z',end='2026-10-31T00:00:00Z',time_zone='UTC',market='declared-engineering')
 def get(self,path,status=200):
  r=self.c.get(path);self.assertEqual(r.status_code,status,r.text);return r.json().get('data')
 def post(self,path,p,status=200,key=None):
  r=self.c.post(path,json=p,headers={'Idempotency-Key':key or str(uuid.uuid4())});self.assertEqual(r.status_code,status,r.text);return r.json().get('data')
 def definition(self,source=None):return self.post(self.local+'/definitions',dict(name='Explicit local metric definition',mode='declared_fixture' if source else 'native',connection_ids=[self.connection],observation_snapshot=source,confirmed_evaluation=True))
 def payload(self,definition):return dict(window=self.window,connection_ids=[self.connection],definition_version=definition['version'],calculation_mode='evaluation',purpose='analytics')
 def query(self,p,status=200,key=None):return self.post(self.base+'/metrics/conversations:query',p,status,key)
 def observation(self,**patch):
  record=dict(id=self.f.conversation,channel=self.connection,subject='Declared synthetic service record',conversationId=self.f.conversation,source='fictional_fixture',initialStatus='open',messages=[dict(id=m['id'],actor=m['sender'] if m['sender'] in ['consumer','assistant','human'] else 'unknown_agent',visibility=m['visibility'],delivery='confirmed',at=m['occurred_at'],text=m['text']) for m in self.conversation['messages']],statuses=[dict(id='s1',version=1,at='2026-10-30T11:00:00Z',status='resolved',note='Declared fixture resolution')],ratings=[dict(id='r1',version=1,at='2026-10-30T12:00:00Z',respondent='consumer',value='positive',note='Declared synthetic survey')]);record.update(patch)
  with self.store.transaction() as db:
   return self.store.put(db,self.w,'dataset',dict(snapshot=dict(name='Declared fixture observations',kind='feedback',base_kind='feedback',created_for='analytics',state='ready',fields=[dict(id=k) for k in ['connection_id','conversation_id','service_record']],input_versions=[]),records=[dict(record_id='row1',cells=[dict(field_id=k,cell=dict(state='known',value=v,type='text')) for k,v in dict(connection_id=self.connection,conversation_id=self.f.conversation,service_record=json.dumps(record)).items()])]),origin='fictional')['version']
 def test_original_sync_native_query_never_invents_delivery_resolution_or_csat(self):
  d=self.definition();v=self.query(self.payload(d));self.assertEqual(v['operation_id'],'queryConversationMetrics');metrics={m['key']:m for m in v['data']['metrics']};self.assertEqual(metrics['conversation_volume']['value'],dict(state='known',value=1))
  for k in ['resolution_rate','first_response_mean_seconds','satisfaction_rate']:self.assertEqual(metrics[k]['value']['state'],'unknown');self.assertIsNone(metrics[k]['value']['value'])
  report=self.get(self.local+'/results/'+v['data']['report_version']['id']);self.assertFalse(report['real_consumer_effect_verified']);self.assertEqual(report['analysis']['snapshot']['metrics']['responseSamples'],0)
 def test_declared_observations_bind_original_messages_and_fixed_ledger(self):
  d=self.definition(self.observation());p=self.payload(d);v=self.query(p,key='metrics-original');self.assertEqual(v,self.query(p,key='metrics-original'));m={x['key']:x for x in v['data']['metrics']};self.assertEqual((m['resolution_rate']['numerator'],m['resolution_rate']['denominator']),(1,1));self.assertEqual(m['first_response_mean_seconds']['value']['value'],120);self.assertEqual(m['satisfaction_rate']['value']['value'],1);report=self.get(self.local+'/results/'+v['data']['report_version']['id']);r=self.c.get(self.base+'/artifacts/'+report['artifact']['version']['id']+'/content');self.assertEqual(r.status_code,200,r.text);self.assertEqual(digest(r.content),report['artifact']['version']['sha256']);self.assertTrue(report['analysis']['declared_observations']);self.assertEqual(report['result'],v)
 def test_observation_cannot_change_original_message_or_connection(self):
  record=json.loads(self.store_read(self.observation())['records'][0]['cells'][2]['cell']['value']);record['messages'][1]['text']='Not the original reply';source=self.observation(messages=record['messages']);self.post(self.local+'/definitions',dict(name='Invalid source',mode='declared_fixture',connection_ids=[self.connection],observation_snapshot=source,confirmed_evaluation=True),409)
 def store_read(self,ref):
  with self.store.connection() as db:return self.store.object(db,self.w,ref['id'],'dataset')[0]
 def test_source_revocation_blocks_result_bytes_and_cached_query(self):
  source=self.observation();d=self.definition(source);p=self.payload(d);v=self.query(p,key='metrics-revoke')
  with self.store.transaction() as db:db.execute("update origins set origin='revoked' where id=?",(source['id'],))
  self.get(self.local+'/results/'+v['data']['report_version']['id'],403);self.get(self.base+'/artifacts/'+v['data']['ledger_artifact']['version']['id']+'/content',403);self.query(p,403,key='metrics-revoke')
 def test_new_messages_fence_new_query_keep_historical_snapshot(self):
  d=self.definition();p=self.payload(d);v=self.query(p);self.f.signed(dict(self.ingest,expected_version=self.conversation['version'],messages=[self.f.message('metrics-new','New source message.')]),key='metrics-new-source');self.query(p,409);old=self.get(self.local+'/results/'+v['data']['report_version']['id']);self.assertEqual(old['applicability'],'historical')
 def test_business_defaults_unsupported_fields_and_current_roles_are_denied(self):
  d=self.definition();p=self.payload(d);self.query({k:v for k,v in p.items() if k not in ['calculation_mode','purpose']},403);v=self.query(p)
  with self.store.transaction() as db:db.execute("update policy_permissions set active=0 where workspace=? and capability='policy.read'",(self.w,))
  self.get(self.local+'/results/'+v['data']['report_version']['id'],403);self.get(self.base+'/artifacts/'+v['data']['ledger_artifact']['version']['id']+'/content',403)
 def test_unknown_latest_rating_keeps_both_ratio_parts_unknown(self):
  ratings=[dict(id='r1',version=1,at='2026-10-30T12:00:00Z',respondent='consumer',value='positive',note='Synthetic one'),dict(id='r2',version=1,at='2026-10-30T12:00:00Z',respondent='consumer',value='negative',note='Conflicting same version')];d=self.definition(self.observation(ratings=ratings));v=self.query(self.payload(d));m=next(m for m in v['data']['metrics'] if m['key']=='satisfaction_rate');self.assertEqual(m['value']['state'],'unknown');self.assertIsNone(m['numerator']);self.assertIsNone(m['denominator'])
 def test_native_operator_lifecycle_marks_local_resolution_without_claiming_customer_effect(self):
  state=self.get('/local/workspaces/'+self.w+'/support/setup')['state_tracking'];conversation=self.conversation
  for command,expected in [('start',0),('resolve',1),('close',1),('reopen',0)]:
   p=dict(expected_version=conversation['version'],command=command,trigger_message_ids=[conversation['messages'][0]['id']],rule_version=state['rule_version'],reason='Explicit local engineering state '+command);conversation=self.post(self.base+'/conversations/'+self.f.conversation+':transition',p)['data']['conversation'];d=self.definition();v=self.query(self.payload(d));m=next(x for x in v['data']['metrics'] if x['key']=='resolution_rate');self.assertEqual(m['value'],dict(state='known',value=expected));report=self.get(self.local+'/results/'+v['data']['report_version']['id']);self.assertFalse(report['real_consumer_effect_verified'])
 def test_partial_observation_file_never_hides_uncovered_native_conversations(self):
  source=self.observation();original=self.f.conversation;self.f.conversation=str(uuid.uuid4())
  try:self.f.signed(dict(connection_id=self.connection,messages=[self.f.message('metrics-uncovered','Another explicit fictional conversation.')],expected_version=None),key='metrics-uncovered')
  finally:self.f.conversation=original
  d=self.definition(source);v=self.query(self.payload(d));metrics={x['key']:x for x in v['data']['metrics']};self.assertEqual(metrics['conversation_volume']['value'],dict(state='known',value=2));self.assertEqual(metrics['resolution_rate']['value']['state'],'unknown');report=self.get(self.local+'/results/'+v['data']['report_version']['id']);self.assertEqual(len(report['analysis']['snapshot']['rows']),2)
