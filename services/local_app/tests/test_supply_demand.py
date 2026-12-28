"""Observed supply/demand public operation; explicit forecast protocol double only."""
import copy,json,unittest,uuid
from datetime import datetime,timezone,timedelta
from unittest.mock import patch
from aiec.worker import Worker
from aiec.store import Failure,encode
from aiec.supply_demand_compute import FIELDS,calculate
import test_forecast

class SupplyDemandTests(unittest.TestCase):
    def setUp(self):
        self.f=test_forecast.ForecastTests(methodName='runTest');self.f.setUp();self.addCleanup(self.f.tearDown)
        self.c=self.f.client;self.store=self.f.app.state.store;self.w=self.f.workspace;self.other=self.f.other;self.base=self.f.base;self.local='/local/workspaces/'+self.w+'/supply-demand';self.lib=self.f.app.state.supply_demand
        job=self.f.submit();self.f.run_job();self.forecast_result=self.f.result(job);self.forecast=self.forecast_result['data']['report']['version'];self.window=copy.deepcopy(self.forecast_result['data']['report']['window'])
        self.identifier=str(uuid.uuid4());self.mapping={k:k for k in FIELDS};self.worker=Worker(self.store)
        self.demand=self.source('searches',[('a','1000'),('b','10'),('c','2000'),('d','1000')]);self.supply=self.source('listings',[('a','0'),('b','10'),('c','200')])
        self.rule_payload=dict(name='虚构供需模型',category='fictional-niches',demand_fields=self.mapping,supply_fields=self.mapping,minimum_searches='1000',maximum_listings='100',maximum_age_seconds=86400,active=True,confirmed_assumptions=True,expected_version=None)
        self.algorithm=self.save(self.rule_payload);self.payload=dict(demand_snapshot=self.demand,supply_snapshot=self.supply,forecast_version=self.forecast,window=self.window,algorithm_version=self.algorithm['version'])
    def source(self,unit,values,changes=None):
        at=(datetime.now(timezone.utc)-timedelta(seconds=30)).isoformat();rows=[]
        for i,(key,value) in enumerate(values):
            row=dict(segment=key,label='细分 '+key,category='fictional-niches',market=self.window['market'],time_zone=self.window['time_zone'],window_start=self.window['start'],window_end=self.window['end'],observed_at=at,count=value,unit=unit,coverage='complete')
            if changes:row.update(changes.get(key,{}))
            rows.append(dict(record_id='row-'+str(i),cells=[dict(field_id=k,cell=dict(type='integer' if k=='count' else 'timestamp' if k in ['window_start','window_end','observed_at'] else 'identifier' if k=='segment' else 'text',state='known' if v is not None else 'unknown',value=v)) for k,v in row.items()]))
        with self.store.transaction() as db:
            a=self.store.put(db,self.w,'artifact',dict(media_type='text/csv',byte_length=7,download_state='ready',expires_at=None,source_versions=[]),b'fixture',origin='fictional')
            v=self.store.put(db,self.w,'dataset',dict(snapshot=dict(name='明确虚构 '+unit,base_kind='source_document',kind='metric',state='ready',created_for='analytics',fields=[dict(id=k,label=k,type='integer' if k=='count' else 'timestamp' if k in ['window_start','window_end','observed_at'] else 'identifier' if k=='segment' else 'text') for k in FIELDS],input_versions=[a['version']]),records=rows,supply_demand_role='demand' if unit=='searches' else 'supply'),origin='fictional')
            return v['version']
    def save(self,p,status=200,key=None):
        r=self.c.put(self.local+'/algorithms/'+self.identifier,json=p,headers={'Idempotency-Key':key or str(uuid.uuid4())});self.assertEqual(r.status_code,status,r.text);return r.json().get('data')
    def submit(self,p=None,status=202,key=None):
        r=self.c.post(self.base+'/supply-demand:analyze',json=p or self.payload,headers={'Idempotency-Key':key or str(uuid.uuid4())});self.assertEqual(r.status_code,status,r.text);return r.json().get('data')
    def job(self,j,status=200,result=False):
        r=self.c.get(self.base+'/jobs/'+j['id']+('/result' if result else ''));self.assertEqual(r.status_code,status,r.text);return r.json().get('data')
    def complete(self,p=None):
        j=self.submit(p);self.assertTrue(self.worker.run_once());self.assertEqual(self.job(j)['state'],'succeeded');return j,self.job(j,result=True)
    def record(self,j,status=200):
        ref=self.job(j)['output_version'];r=self.c.get(self.local+'/results/'+ref['id']);self.assertEqual(r.status_code,status,r.text);return r.json().get('data')
    def test_native_job_result_report_ledger_and_zero_supply_not_missing(self):
        j=self.submit(key='same-original');self.assertEqual(self.submit(key='same-original'),j);self.job(j,409,result=True);self.worker.run_once()
        result=self.job(j,result=True);self.assertEqual(result['operation_id'],'analyzeSupplyDemand');self.assertEqual(len(result['data']['opportunities']),1)
        v=self.record(j);rows={r['segment']:r for r in v['analysis']['rows']};self.assertEqual(rows['a']['score'],100);self.assertTrue(rows['a']['qualifies']);self.assertEqual(rows['d']['state'],'unscorable');self.assertIn('missing_supply_segment',rows['d']['reasons']);self.assertFalse(rows['c']['qualifies'])
        self.assertEqual(rows['a']['supply']['count'],'0');self.assertFalse(v['forecast_context']['unit_conversion_applied'])
        r=self.c.get(self.base+'/artifacts/'+v['artifact']['version']['id']+'/content');self.assertEqual(r.status_code,200,r.text);ledger=r.json();self.assertEqual(ledger['analysis'],v['analysis']);self.assertEqual(ledger['input']['_analysis_as_of'],v['payload']['_analysis_as_of'])
    def test_complete_duplicate_or_unknown_and_mixed_unit_are_held_not_summed(self):
        demand=self.source('searches',[('a','1000'),('a','1000'),('b',None),('c','3000')]);supply=self.source('listings',[('a','0'),('b','1'),('c','2')],changes={'c':{'unit':'sales'}})
        j,result=self.complete(dict(self.payload,demand_snapshot=demand,supply_snapshot=supply));self.assertEqual(result['data']['opportunities'],[])
        rows={r['segment']:r for r in self.record(j)['analysis']['rows']};self.assertIn('demand:duplicate_whole_window_segment_records',rows['a']['reasons']);self.assertIn('demand:unknown_or_invalid_count',rows['b']['reasons']);self.assertIn('supply:unknown_or_incompatible_unit',rows['c']['reasons'])
    def test_unknown_coverage_wrong_label_scope_and_whole_window_not_combined(self):
        demand=self.source('searches',[('a','1000'),('b','1000'),('c','1000')],changes={'a':{'coverage':'partial'},'b':{'market':'different'},'c':{'window_end':'2011-11-30T00:00:00Z'}})
        j,_=self.complete(dict(self.payload,demand_snapshot=demand));v=self.record(j);self.assertFalse(any(r['qualifies'] for r in v['analysis']['rows']));self.assertEqual(len(v['analysis']['excluded']['demand']),2)
    def test_nanosecond_age_window_offsets_and_exact_big_integer_ranking(self):
        n='900719925474099300000000000001';d=self.source('searches',[('a',n),('b',n)],changes={'a':{'window_start':self.window['start'].replace('+00:00','Z')}});s=self.source('listings',[('a','100'),('b','99')])
        j,_=self.complete(dict(self.payload,demand_snapshot=d,supply_snapshot=s));v=self.record(j);self.assertEqual([r['segment'] for r in v['analysis']['rows']],['b','a']);self.assertEqual(v['analysis']['rows'][0]['demand']['count'],n)
        with self.store.connection() as db:
            actor=self.store.actor(db,self.c.headers['Authorization'].split(' ',1)[1]);ctx=self.lib.prepare(db,actor,self.w,dict(self.payload,_analysis_as_of='2026-11-01T12:00:00.000000001Z'))
        for source in [ctx['demand'],ctx['supply']]:
            for row in source['records']:
                for c in row['cells']:
                    if c['field_id']=='observed_at':c['cell']['value']='2026-10-31T12:00:00.000000001Z'
        value=calculate(ctx,lambda:None);self.assertTrue(any(r['qualifies'] for r in value['rows']))
        for row in ctx['supply']['records']:
            for c in row['cells']:
                if c['field_id']=='observed_at':c['cell']['value']='2026-10-31T12:00:00.000000000Z'
        value=calculate(ctx,lambda:None);self.assertFalse(any(r['qualifies'] for r in value['rows']))
    def test_algorithm_pause_fences_queued_job_old_result_remains_history_and_retry_denied(self):
        completed,_=self.complete();old=self.record(completed);j=self.submit()
        changed=self.save(dict(self.rule_payload,active=False,expected_version=self.algorithm['version']))
        self.worker.run_once();self.assertEqual(self.job(j)['state'],'failed');self.assertEqual(self.record(completed)['result'],old['result']);self.assertEqual(self.record(completed)['applicability'],'historical_algorithm')
        r=self.c.post(self.base+'/jobs/'+j['id']+':retry',json=dict(expected_revision=self.job(j)['revision']),headers={'Idempotency-Key':'retry-paused'});self.assertEqual(r.status_code,409,r.text)
        self.submit(status=409)
    def test_source_revocation_blocks_job_cached_submit_result_list_and_ledger(self):
        j,_=self.complete();v=self.record(j);queued=self.submit(key='queued-original')
        with self.store.transaction() as db:db.execute("UPDATE origins SET origin='quarantined' WHERE id=?",(self.demand['id'],))
        for path in [self.base+'/jobs/'+j['id'],self.base+'/jobs/'+j['id']+'/result',self.local+'/results/'+v['version']['id'],self.base+'/artifacts/'+v['artifact']['version']['id']+'/content','/local/workspaces/'+self.w+'/jobs',self.local+'/jobs']:
            self.assertEqual(self.c.get(path).status_code,403,path)
        self.submit(status=403,key='queued-original');self.worker.run_once()
        with self.store.connection() as db:self.assertEqual(json.loads(self.store.job(db,self.w,queued['id'])[0]['body'])['state'],'failed')
    def test_role_withdrawal_during_compute_prevents_publication(self):
        j=self.submit();original=self.worker.supply_demand.calculate
        def compute(ctx,check):
            result=original(ctx,check)
            with self.store.transaction() as db:db.execute("UPDATE policy_permissions SET active=0 WHERE workspace=? AND capability='policy.read'",(self.w,))
            return result
        with patch.object(self.worker.supply_demand,'calculate',side_effect=compute):self.worker.run_once()
        with self.store.connection() as db:
            self.assertEqual(json.loads(self.store.job(db,self.w,j['id'])[0]['body'])['state'],'failed');self.assertEqual(db.execute("SELECT count(*) FROM objects WHERE kind='supply_demand_result'").fetchone()[0],0)
    def test_atomic_rollback_after_result_insert_retains_no_orphan_artifact_report(self):
        j=self.submit();original=self.store.put
        with self.store.connection() as db:before=db.execute('SELECT count(*) FROM objects').fetchone()[0]
        def put(db,w,kind,body,*args,**kw):
            v=original(db,w,kind,body,*args,**kw)
            if kind=='supply_demand_result':raise RuntimeError('injected-after-result')
            return v
        with patch.object(self.store,'put',side_effect=put):self.worker.run_once()
        self.assertEqual(self.job(j)['state'],'failed')
        with self.store.connection() as db:self.assertEqual(db.execute('SELECT count(*) FROM objects').fetchone()[0],before)
    def test_cancel_and_retry_keep_original_fixed_asof_and_versions(self):
        j=self.submit();r=self.c.post(self.base+'/jobs/'+j['id']+':cancel',json=dict(expected_revision=j['revision']),headers={'Idempotency-Key':'cancel-original'});self.assertEqual(r.status_code,200,r.text)
        self.worker.run_once();self.assertEqual(self.job(j)['state'],'cancelled')
        # Original retry only supplies the observed revision, never replacement input.
        r=self.c.post(self.base+'/jobs/'+j['id']+':retry',json=dict(expected_revision=self.job(j)['revision']),headers={'Idempotency-Key':'retry-original'});self.assertEqual(r.status_code,200,r.text)
        new=r.json()['data']
        with self.store.connection() as db:self.assertEqual(self.store.job(db,self.w,new['id'])[0]['input'],self.store.job(db,self.w,j['id'])[0]['input'])
        self.worker.run_once();self.assertEqual(self.job(new)['state'],'succeeded')
    def test_cross_workspace_and_bad_mapping_or_unconfirmed_rule_fail_explicitly(self):
        r=self.c.post('/v1/workspaces/'+self.other+'/supply-demand:analyze',json=self.payload,headers={'Idempotency-Key':'other'});self.assertEqual(r.status_code,404,r.text)
        self.save(dict(self.rule_payload,confirmed_assumptions=False),422)
        p=copy.deepcopy(self.rule_payload);p['demand_fields']['count']=[];self.save(p,422)
        self.submit(dict(self.payload,window=dict(self.window,time_zone='Invalid/Zone')),422)

    def test_original_command_reconciliation_distinguishes_committed_and_fenced_absence(self):
        j=self.submit(key='unknown-committed');self.save(dict(self.rule_payload,active=False,expected_version=self.algorithm['version']))
        self.submit(status=409,key='unknown-committed')
        query=dict(operation='analyzeSupplyDemand',key='unknown-committed',payload=self.payload)
        r=self.c.post(self.local+'/commands:inspect',json=query);self.assertEqual(r.status_code,200,r.text);self.assertEqual(r.json()['data']['state'],'recorded');self.assertEqual(r.json()['data']['value']['id'],j['id'])
        r=self.c.post(self.local+'/commands:inspect',json=dict(query,key='never-created'));self.assertEqual(r.status_code,200,r.text);self.assertEqual(r.json()['data']['state'],'not_recorded_stale_algorithm')
        r=self.c.post(self.local+'/commands:inspect',json=dict(query,payload=dict(self.payload,window=dict(self.window,market='changed'))));self.assertEqual(r.status_code,409,r.text)
    def test_actual_csv_typed_ingress_reaches_original_model_without_direct_dataset_injection(self):
        import csv,io
        refs=[]
        for unit in ['searches','listings']:
            out=io.StringIO();writer=csv.writer(out);writer.writerow(['record_id',*FIELDS]);writer.writerow(['row-0001','A','明确虚构细分','fictional-niches',self.window['market'],self.window['time_zone'],self.window['start'],self.window['end'],(datetime.now(timezone.utc)-timedelta(seconds=5)).isoformat(),'1000' if unit=='searches' else '0',unit,'complete']);raw=out.getvalue().encode()
            r=self.c.post(self.base+'/artifacts',data={'purpose':'source_data'},files={'file':(unit+'.csv',raw,'text/csv')},headers={'Idempotency-Key':unit+'-file'});self.assertEqual(r.status_code,200,r.text);artifact=r.json()['data']['version']
            names=['record_id',*FIELDS];definition=dict(kind='field_mapping',dataset_kind='source_document',identity_fields=['record_id'],fields=[dict(source_field=k,target=dict(id=k,label=k,type='identifier' if k in ['record_id','segment'] else 'text',required=False)) for k in names])
            r=self.c.post(self.base+'/business-policies',json=dict(name='typed CSV',purpose='analytics',definition=definition),headers={'Idempotency-Key':'map-'+unit});self.assertEqual(r.status_code,200,r.text);mapping=r.json()['data']['definition']['version']
            r=self.c.post(self.base+'/datasets',json=dict(name=unit,dataset_kind='source_document',source=dict(mode='artifact',artifact_version=artifact),mapping_version=mapping,purpose='analytics',maximum_records=500),headers={'Idempotency-Key':'dataset-'+unit});self.assertEqual(r.status_code,202,r.text);job=r.json()['data'];self.worker.run_once();receipt=self.job(job,result=True)
            r=self.c.post(self.local+'/snapshots',json=dict(source_version=receipt['snapshot']['version'],role='demand' if unit=='searches' else 'supply',confirmed_semantics=True),headers={'Idempotency-Key':'derive-'+unit});self.assertEqual(r.status_code,200,r.text);refs.append(r.json()['data']['snapshot']['version'])
        j,result=self.complete(dict(self.payload,demand_snapshot=refs[0],supply_snapshot=refs[1]));self.assertEqual(len(result['data']['opportunities']),1);v=self.record(j);self.assertEqual(v['analysis']['rows'][0]['score'],100)
    def test_forecast_model_withdrawal_or_changed_output_body_cannot_reuse_prior_success(self):
        j,_=self.complete();model=self.forecast_result['data']['forecasts'][0]['model_version']
        with self.store.transaction() as db:db.execute("UPDATE origins SET origin='quarantined' WHERE id=?",(model['id'],))
        self.job(j,403);self.submit(status=403)

    def test_stolen_worker_lease_publishes_once_and_old_owner_is_fenced(self):
        j=self.submit();other=Worker(self.store);original=self.worker.supply_demand.calculate
        def steal(ctx,check):
            value=original(ctx,check)
            with self.store.transaction() as db:db.execute('UPDATE jobs SET lease=0 WHERE id=?',(j['id'],))
            self.assertTrue(other.run_once())
            return value
        with patch.object(self.worker.supply_demand,'calculate',side_effect=steal):self.worker.run_once()
        self.assertEqual(self.job(j)['state'],'succeeded')
        with self.store.connection() as db:self.assertEqual(db.execute("SELECT count(*) FROM objects WHERE kind='supply_demand_result'").fetchone()[0],1)
    def test_queue_capacity_keeps_original_key_recovery_but_rejects_new_job(self):
        first=self.submit(key='bounded-original')
        for _ in range(4):self.submit()
        self.assertEqual(self.submit(key='bounded-original')['id'],first['id'])
        self.submit(status=409)
        with self.store.connection() as db:self.assertEqual(db.execute("SELECT count(*) FROM jobs WHERE json_extract(body,'$.operation_id')='analyzeSupplyDemand'").fetchone()[0],5)
