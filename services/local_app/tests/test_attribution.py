import copy,json,tempfile,unittest,uuid
from fastapi.testclient import TestClient
from aiec.api import create_app
from aiec.store import digest
from aiec.worker import Worker
from aiec.attribution_inputs import TOUCH,PURCHASE,COLUMNS

class AttributionTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.app=create_app(self.tmp.name);self.store=self.app.state.store;self.c=TestClient(self.app,base_url='http://127.0.0.1:8787',headers={'X-AIEC-Local':'1'});self.addCleanup(self.c.close);ctx=self.c.post('/local/session').json();self.c.headers['Authorization']='Bearer '+ctx['token'];self.w=ctx['workspaces'][0]['id'];self.base='/v1/workspaces/'+self.w;self.local='/local/workspaces/'+self.w+'/attribution';self.setup=self.get(self.local+'/setup')
  self.rule=self.post(self.local+'/rules',dict(name='Explicit fictional hand calculated source',currency='USD',lookback_days=30,time_zone='UTC',as_of='2026-10-31T00:00:00Z',confirmed_fictional_data=True))
  touches=[dict(id='T1',instance='demo-a',personId='P1',at='2026-10-20T10:00:00Z',channel='google_ads',campaignId=None,analysisConsent=True),dict(id='T2',instance='demo-a',personId='P1',at='2026-10-21T10:00:00Z',channel='email',campaignId=None,analysisConsent=True),dict(id='T3',instance='demo-a',personId='P1',at='2026-10-22T10:00:00Z',channel='direct',campaignId=None,analysisConsent=True)]
  purchases=[dict(id='C1',instance='demo-a',personId='P1',at='2026-10-23T10:00:00Z',orderId='O1',amountMinor=100,currency='USD',kind='purchase',confirmed=True,analysisConsent=True)]
  self.click=self.dataset('click',touches,TOUCH);self.purchase=self.dataset('conversion',purchases,PURCHASE);self.payload=dict(click_snapshot=self.click,conversion_snapshot=self.purchase,models=[x['version'] for x in self.setup['models']],window=dict(start='2026-10-01T00:00:00Z',end='2026-10-30T00:00:00Z',time_zone='UTC',market='declared-fictional'),dedup_rule_version=self.rule['version'],calculation_mode='evaluation',purpose='analytics')
 def get(self,p,status=200):
  r=self.c.get(p);self.assertEqual(r.status_code,status,r.text);return r.json().get('data')
 def post(self,p,v,status=200,key=None):
  r=self.c.post(p,json=v,headers={'Idempotency-Key':key or str(uuid.uuid4())});self.assertEqual(r.status_code,status,r.text);return r.json().get('data')
 def dataset(self,kind,rows,fields):
  with self.store.transaction() as db:
   return self.store.put(db,self.w,'dataset',dict(snapshot=dict(name='Declared fictional '+kind,kind=kind,base_kind=kind,created_for='analytics',state='ready',fields=[dict(id=COLUMNS[k]) for k in fields],input_versions=[]),records=[dict(record_id=str(i),cells=[dict(field_id=COLUMNS[k],cell=dict(state='known',value=v) if v is not None else dict(state='unknown',value=None,reason='unknown')) for k,v in row.items()]) for i,row in enumerate(rows)]),origin='fictional')['version']
 def submit(self,p=None,status=202,key=None):return self.post(self.base+'/attribution:compare',p or self.payload,status,key)
 def complete(self):
  j=self.submit();self.assertTrue(Worker(self.store).run_once());job=self.get(self.base+'/jobs/'+j['id']);self.assertEqual(job['state'],'succeeded',job['problems']);return job,self.get(self.local+'/results/'+job['output_version']['id'])
 def test_original_async_five_rules_same_input_and_integer_conservation(self):
  j,v=self.complete();a=v['analysis'];self.assertEqual((a['baseCount'],a['baseMinor']),(1,100));models={x['method']:x for x in a['models']};self.assertEqual([x['amountMinor'] for x in models['linear']['allocations'][0]['credits']],[34,33,33]);self.assertEqual(models['any_channel']['attributedMinor'],300);self.assertFalse(models['any_channel']['conserves']);self.assertEqual(len(self.get(self.base+'/jobs/'+j['id']+'/result')['data']['model_reports']),5);r=self.c.get(self.base+'/artifacts/'+v['artifact']['version']['id']+'/content');self.assertEqual(r.status_code,200,r.text);self.assertEqual(digest(r.content),v['artifact']['version']['sha256']);self.assertFalse(r.json()['analysis']['real_consumer_verified'])
 def test_idempotent_queue_cancel_retry_original_input(self):
  j=self.submit(key='014-original-queue');self.assertEqual(j,self.submit(key='014-original-queue'));self.post(self.base+'/jobs/'+j['id']+':cancel',dict(expected_revision=j['revision']));old=self.get(self.base+'/jobs/'+j['id']);retry=self.post(self.base+'/jobs/'+j['id']+':retry',dict(expected_revision=old['revision']));self.assertEqual(retry['input_versions'],j['input_versions']);Worker(self.store).run_once();self.assertEqual(self.get(self.base+'/jobs/'+retry['id'])['state'],'succeeded')
 def test_source_revocation_guards_result_bytes_job_and_cached_command(self):
  j=self.submit(key='014-withdrawal');Worker(self.store).run_once();j=self.get(self.base+'/jobs/'+j['id']);v=self.get(self.local+'/results/'+j['output_version']['id'])
  with self.store.transaction() as db:db.execute("update origins set origin='revoked' where id=?",(self.click['id'],))
  self.get(self.local+'/results/'+v['version']['id'],403);self.get(self.base+'/artifacts/'+v['artifact']['version']['id']+'/content',403);self.get(self.base+'/jobs/'+j['id'],403);self.submit(status=403,key='014-withdrawal')
 def test_hash_cross_space_and_business_defaults(self):
  p=copy.deepcopy(self.payload);p['click_snapshot']['sha256']='0'*64;self.submit(p,409);self.submit({k:v for k,v in self.payload.items() if k not in ['calculation_mode','purpose']},403)
  other=self.c.post('/local/session').json()['workspaces'][1]['id'];self.post('/v1/workspaces/'+other+'/attribution:compare',self.payload,404)
 def test_current_permission_revocation_blocks_cached_rule_and_report(self):
  _,v=self.complete()
  with self.store.transaction() as db:db.execute("update policy_permissions set active=0 where workspace=? and capability='policy.read'",(self.w,))
  self.get(self.local+'/results/'+v['version']['id'],403);self.get(self.base+'/artifacts/'+v['artifact']['version']['id']+'/content',403)
 def test_invalid_utf16_unicode_date_and_currency_minor_values_rejected(self):
  for field,value in [('personId','😀'*51),('at','٢٠٢٦-10-22T10:00:00Z'),('amountMinor',10**22),('amountMinor',True)]:
   p=copy.deepcopy(self.payload);row=dict(id='BAD',instance='demo-a',personId='P1',at='2026-10-23T10:00:00Z',orderId='BAD',amountMinor=100,currency='USD',kind='purchase',confirmed=True,analysisConsent=True);row[field]=value;p['conversion_snapshot']=self.dataset('conversion',[row],PURCHASE);self.submit(p,422)
 def test_actual_csv_registration_mapping_feeds_original_operation(self):
  import csv,io
  refs={}
  for kind,ref,columns in [('click',self.click,TOUCH),('conversion',self.purchase,PURCHASE)]:
   with self.store.connection() as db:data=self.store.object(db,self.w,ref['id'],'dataset')[0]
   mapping=self.post(self.base+'/business-policies',dict(name='014 explicit CSV mapping',purpose='analytics',definition=dict(kind='field_mapping',dataset_kind=kind,identity_fields=['id'],fields=[dict(source_field=k,target=dict(id=COLUMNS[k],label=k,type='identifier' if k=='id' else 'text',required=False)) for k in columns])))
   stream=io.StringIO(newline='');wr=csv.writer(stream,lineterminator='\n');wr.writerow(columns)
   for row in data['records']:
    cells={c['field_id']:c['cell'].get('value') for c in row['cells']};wr.writerow([str(cells[COLUMNS[k]]).lower() if isinstance(cells[COLUMNS[k]],bool) else cells[COLUMNS[k]] if cells[COLUMNS[k]] is not None else '' for k in columns])
   r=self.c.post(self.base+'/artifacts',files={'file':('014-explicit-fictional.csv',stream.getvalue().encode(),'text/csv')},data={'purpose':'source_data'},headers={'Idempotency-Key':str(uuid.uuid4())});self.assertEqual(r.status_code,200,r.text)
   job=self.post(self.base+'/datasets',dict(name='014 explicit fictional '+kind,dataset_kind=kind,source=dict(mode='artifact',artifact_version=r.json()['data']['version']),mapping_version=mapping['definition']['version'],purpose='analytics',maximum_records=500),202);self.assertTrue(Worker(self.store).run_once());refs[kind]=self.get(self.base+'/jobs/'+job['id']+'/result')['snapshot']['version']
  self.payload.update(click_snapshot=refs['click'],conversion_snapshot=refs['conversion']);_,value=self.complete();self.assertEqual(value['analysis']['baseMinor'],100)
