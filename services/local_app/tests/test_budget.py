import copy,csv,io,json,tempfile,unittest,uuid
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch
from fastapi.testclient import TestClient
from aiec.api import create_app
from aiec.worker import Worker
from aiec.store import digest
import test_budget_compute as fixture


class BudgetTests(unittest.TestCase):
 def setUp(self):
  self.folder=tempfile.TemporaryDirectory();self.addCleanup(self.folder.cleanup);self.app=create_app(self.folder.name);self.store=self.app.state.store;self.c=self.client(self.app);context=self.c.post('/local/session').json();self.c.headers['Authorization']='Bearer '+context['token'];self.w,self.other=[x['id'] for x in context['workspaces']];self.actor=None;self.base='/v1/workspaces/'+self.w;self.local='/local/workspaces/'+self.w+'/budgets';self.constraints_definition=fixture.constraints();self.policy_definition=fixture.policy()
  with self.store.connection() as db:self.actor=self.store.context(db)['actor']
  f=io.StringIO(newline='');writer=csv.writer(f,lineterminator='\n');writer.writerow(fixture.FIELDS)
  for row in fixture.source()['records']:
   cells={c['field_id']:c['cell']['value'] for c in row['cells']};writer.writerow([cells[k] for k in fixture.FIELDS])
  mapping=self.policy(dict(kind='field_mapping',dataset_kind='ad_performance',identity_fields=['platform','account_id','ad_group_id','date'],fields=[dict(source_field=k,target=dict(id=k,label=k,type='identifier' if k in ['platform','account_id','ad_group_id','date'] else 'text',required=False)) for k in fixture.FIELDS]))
  r=self.c.post(self.base+'/artifacts',files={'file':('explicit-fictional-adgroups.csv',f.getvalue().encode(),'text/csv')},data={'purpose':'source_data'},headers={'Idempotency-Key':str(uuid.uuid4())});self.assertEqual(r.status_code,200,r.text);self.upload=r.json()['data']
  job=self.post('/datasets',dict(name='明确虚构广告组表现',dataset_kind='ad_performance',source=dict(mode='artifact',artifact_version=self.upload['version']),mapping_version=mapping['definition']['version'],purpose='analytics',maximum_records=500),202);self.assertTrue(Worker(self.store).run_once());self.source=self.c.get(self.base+'/jobs/'+job['id']+'/result').json()['data']['snapshot']['version']
  self.constraints=self.policy(self.constraints_definition);self.allocation=self.policy(self.policy_definition);self.payload=dict(performance_snapshot=self.source,objective='conversion_value',total_budget=dict(amount='150.00',currency='CNY'),constraints_version=self.constraints['definition']['version'],allocation_policy_version=self.allocation['definition']['version'],calculation_mode='evaluation',purpose='analytics',confirmed_assumptions=True)
 def client(self,app):
  c=TestClient(app,base_url='http://127.0.0.1:8787',headers={'X-AIEC-Local':'1'});self.addCleanup(c.close);return c
 def post(self,path,payload,status=200,key=None):
  r=self.c.post(self.base+path,json=payload,headers={'Idempotency-Key':key or str(uuid.uuid4())});self.assertEqual(r.status_code,status,r.text);return r.json().get('data',r.json())
 def policy(self,definition):return self.post('/business-policies',dict(name='明确虚构预算规则',purpose='analytics',definition=definition))
 def queue(self,payload=None,status=202,key=None):return self.post('/budgets:allocate',payload or self.payload,status,key)
 def job(self,job):return self.c.get(self.base+'/jobs/'+job['id']).json()['data']
 def runjob(self,job,worker=None):self.assertTrue((worker or Worker(self.store)).run_once());return self.job(job)
 def result(self,job):
  r=self.c.get(self.base+'/jobs/'+job['id']+'/result');self.assertEqual(r.status_code,200,r.text);return r.json()['data']
 def detail(self,job):
  r=self.c.get(self.local+'/results/'+self.job(job)['output_version']['id']);self.assertEqual(r.status_code,200,r.text);return r.json()['data']
 def count(self,kind):
  with self.store.connection() as db:return db.execute('SELECT COUNT(*) FROM objects WHERE kind=?',(kind,)).fetchone()[0]

 def test_native_fixed_budget_job_returns_exact_total_and_traceable_persisted_report(self):
  key=str(uuid.uuid4());job=self.queue(key=key);self.assertEqual(self.queue(key=key)['id'],job['id']);done=self.runjob(job);self.assertEqual(done['state'],'succeeded',done);result=self.result(job);self.assertEqual(result['operation_id'],'allocateBudget');self.assertEqual(fixture.amounts(result['data']),{'A':'30.00','B':'10.00','C':'100.00','D':'10.00'});self.assertEqual(result['data']['unallocated'],dict(amount='0.00',currency='CNY'));read=self.detail(job);self.assertTrue(read['review_required']);self.assertEqual(read['quality_state'],'unknown');self.assertEqual(read['payload']['performance_snapshot'],self.source);self.assertEqual(read['applicability']['state'],'fixed_inputs_unchanged');self.assertEqual(len(job['input_versions']),4)
  r=self.c.get(self.base+'/artifacts/'+read['artifact']['version']['id']+'/content');self.assertEqual(r.status_code,200,r.text);self.assertEqual(digest(r.content),read['artifact']['version']['sha256']);self.assertEqual(r.json()['result'],result);self.assertEqual(self.count('budget_plan'),1)

 def test_default_business_unconfirmed_or_mismatched_objective_and_infeasible_budget_do_not_queue(self):
  self.queue({k:v for k,v in self.payload.items() if k not in ['purpose','calculation_mode','confirmed_assumptions']},403)
  for patch0 in [dict(calculation_mode='business'),dict(purpose='advertising'),dict(confirmed_assumptions=False)]:self.queue(dict(self.payload,**patch0),403)
  self.queue(dict(self.payload,objective='make money'),422);self.queue(dict(self.payload,total_budget=dict(amount='1.00',currency='CNY')),422);self.queue(dict(self.payload,total_budget=dict(amount='150.001',currency='CNY')),422);self.queue(dict(self.payload,total_budget=dict(amount='150',currency='USD')),422)
  self.assertEqual(self.c.post(self.base+'/budgets:allocate',json=self.payload).status_code,422);self.queue(status=422,key='short')

 def test_wrong_ref_kind_hash_space_and_rule_read_permission_are_checked_before_replay(self):
  self.queue(dict(self.payload,performance_snapshot=self.constraints['definition']['version']),404);p=copy.deepcopy(self.payload);p['constraints_version']['sha256']='0'*64;self.queue(p,409)
  r=self.c.post('/v1/workspaces/'+self.other+'/budgets:allocate',json=self.payload,headers={'Idempotency-Key':str(uuid.uuid4())});self.assertEqual(r.status_code,404)
  key=str(uuid.uuid4());job=self.queue(key=key)
  with self.store.transaction() as db:db.execute("UPDATE policy_permissions SET active=0 WHERE actor=? AND workspace=? AND capability='policy.read'",(self.actor,self.w))
  self.queue(status=403,key=key);self.assertEqual(self.c.get(self.base+'/jobs/'+job['id']).status_code,403);self.assertEqual(self.c.get(self.local+'/setup').status_code,403)

 def test_rule_revision_prevents_old_queued_publication_and_replay_cannot_select_new_rule(self):
  job=self.queue();p=dict(name='新约束',purpose='analytics',definition=self.constraints_definition,expected_version=self.constraints['definition']['version']);p['definition']=copy.deepcopy(p['definition']);p['definition']['groups'][0]['maximum']['amount']='99.00';self.post('/business-policies/'+self.constraints['head']['policy_id']+'/versions',p);done=self.runjob(job);self.assertEqual(done['state'],'failed');self.assertEqual(self.count('budget_plan'),0)

 def test_source_withdrawal_and_current_org_membership_protect_history_and_artifact(self):
  job=self.queue();self.assertEqual(self.runjob(job)['state'],'succeeded');read=self.detail(job)
  with self.store.transaction() as db:db.execute("UPDATE origins SET origin='quarantined' WHERE id=?",(self.upload['version']['id'],))
  for path in [self.local+'/results',self.local+'/results/'+read['version']['id'],self.base+'/jobs/'+job['id'],self.base+'/jobs/'+job['id']+'/result',self.base+'/artifacts/'+read['artifact']['version']['id']+'/content']:
   self.assertEqual(self.c.get(path).status_code,403,path)
  self.queue(status=403)

 def test_policy_edits_keep_history_but_old_report_cannot_export_as_current(self):
  job=self.queue();self.runjob(job);read=self.detail(job);p=dict(name='约束修订',purpose='analytics',definition=self.constraints_definition,expected_version=self.constraints['definition']['version']);self.post('/business-policies/'+self.constraints['head']['policy_id']+'/versions',p)
  self.assertEqual(self.detail(job)['applicability']['state'],'historical_inputs');self.assertEqual(self.c.get(self.base+'/artifacts/'+read['artifact']['version']['id']+'/content').status_code,409);self.assertEqual(self.result(job)['operation_id'],'allocateBudget')

 def test_cancel_retry_and_running_cancellation_do_not_publish_partial_allocations(self):
  job=self.queue();cancel=self.post('/jobs/'+job['id']+':cancel',dict(expected_revision=job['revision']));self.assertEqual(cancel['observed_state'],'cancelled');retry=self.post('/jobs/'+job['id']+':retry',dict(expected_revision=self.job(job)['revision']));self.assertEqual(retry['input_versions'],job['input_versions']);self.assertEqual(self.runjob(retry)['state'],'succeeded')
  job=self.queue();worker=Worker(self.store);original=worker.budget.calculate;seen=[]
  def interrupt(context,check):
   def stop():
    if not seen:
     current=self.job(job);self.post('/jobs/'+job['id']+':cancel',dict(expected_revision=current['revision']));seen.append(True)
    check()
   return original(context,stop)
  with patch.object(worker.budget,'calculate',side_effect=interrupt):done=self.runjob(job,worker)
  self.assertEqual(done['state'],'cancelled');self.assertEqual(self.count('budget_plan'),1)

 def test_concurrent_workers_publish_once_and_failure_rolls_back_report_and_plan(self):
  job=self.queue()
  with ThreadPoolExecutor(max_workers=2) as p:observed=list(p.map(lambda w:w.run_once(),[Worker(self.store),Worker(self.store)]))
  self.assertEqual(sorted(observed),[False,True]);self.assertEqual(self.count('budget_plan'),1);job=self.queue();artifacts=self.count('artifact');put=self.store.put
  def fail(db,w,kind,*args,**kw):
   value=put(db,w,kind,*args,**kw)
   if kind=='budget_plan':raise RuntimeError('injected budget publication failure')
   return value
  with patch.object(self.store,'put',side_effect=fail):self.assertEqual(self.runjob(job)['state'],'failed')
  self.assertEqual(self.count('budget_plan'),1);self.assertEqual(self.count('artifact'),artifacts)

 def test_restart_keeps_result_and_report_bytes_while_tampered_inputs_are_rejected(self):
  job=self.queue();self.runjob(job);before=self.detail(job);app=create_app(self.folder.name);c=self.client(app);ctx=c.post('/local/session').json();c.headers['Authorization']='Bearer '+ctx['token'];self.assertEqual(c.get(self.local+'/results/'+before['version']['id']).json()['data'],before)
  with self.store.transaction() as db:db.execute('UPDATE objects SET content=? WHERE id=?',(b'changed',before['artifact']['version']['id']))
  self.assertEqual(c.get(self.base+'/artifacts/'+before['artifact']['version']['id']+'/content').status_code,409)

 def test_structurally_valid_but_impossible_processor_output_is_never_published(self):
  job=self.queue();worker=Worker(self.store);original=worker.budget.calculate;count=self.count('artifact')
  def faulty(context,check):
   result=original(context,check);result['allocations'][0]['proposed']['amount']='999.00';return result
  with patch.object(worker.budget,'calculate',side_effect=faulty):done=self.runjob(job,worker)
  self.assertEqual(done['state'],'failed');self.assertEqual(self.count('budget_plan'),0);self.assertEqual(self.count('artifact'),count);self.assertIn('固定总额',done['problems'][0]['detail'])

 def test_cached_pagination_and_retry_recheck_current_source_and_organization(self):
  for _ in range(2):job=self.queue();done=self.runjob(job)
  page=self.c.get(self.local+'/results?limit=1').json()['data'];cursor=page['page']['next_cursor'];self.assertIsNotNone(cursor)
  with self.store.transaction() as db:db.execute("UPDATE origins SET origin='quarantined' WHERE id=?",(self.upload['version']['id'],))
  self.assertEqual(self.c.get(self.local+'/results?limit=1&cursor='+cursor).status_code,403)
  # Cancellation remains available after source withdrawal; it returns control metadata only.
  cancelled=self.post('/jobs/'+job['id']+':cancel',dict(expected_revision=done['revision']));self.assertEqual(cancelled['request_state'],'already_terminal')
  with self.store.transaction() as db:db.execute('UPDATE organization_members SET active=0 WHERE actor=?',(self.actor,))
  self.assertEqual(self.c.get(self.local+'/setup').status_code,404)



if __name__=='__main__':unittest.main()
