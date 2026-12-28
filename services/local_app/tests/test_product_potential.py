"""Original new-product workflow with real CSV ingestion and independent score ledger."""
import copy,csv,io,json,unittest,uuid
from datetime import datetime,timezone,timedelta
from fractions import Fraction
from unittest.mock import patch
import test_profit
from aiec.worker import Worker
from aiec.product_potential_compute import COLUMNS,calculate
from aiec.store import encode

class ProductPotentialTest(unittest.TestCase):
    def setUp(self):
        self.f=test_profit.ProfitTest(methodName='runTest');self.f.setUp();self.addCleanup(self.f.tearDown)
        self.c=self.f.client;self.w=self.f.workspace;self.other=self.f.other;self.base=self.f.base
        self.store=self.f.app.state.store;self.lib=self.f.app.state.product_potential;self.worker=Worker(self.store);self.local='/local/workspaces/'+self.w+'/product-potential'
        self.cost=self.f.save();self.window=dict(start='2026-10-24T00:00:00Z',end='2026-10-31T00:00:00Z',market='LOCAL-TEST',time_zone='UTC')
        self.product_id=str(uuid.uuid4());self.policy_id=str(uuid.uuid4())
        self.product_payload=dict(title='明确虚构新品😀',sku='FICTIONAL-A',category='outdoor',segment='A',currency='USD',window=self.window,cost_scenario_version=self.cost['version'],cost_scenario_index=0,expected_version=None,confirmed_scope=True)
        self.product=self.save('products',self.product_id,self.product_payload)
        self.policy_payload=dict(name='虚构四维评分',weights=dict(trend=25,competition=25,supply=25,cost=25),listing_cap='100',lead_days_cap='28',margin_target_percent='25',maximum_age_seconds=86400,active=True,expected_version=None,confirmed_assumptions=True)
        self.policy=self.save('policies',self.policy_id,self.policy_payload)
        self.sources={role:self.source(role) for role in ['trend','competition','supply']}
        self.payload=dict(product_version=self.product['version'],trend_version=self.sources['trend'],competitor_version=self.sources['competition'],supply_chain_version=self.sources['supply'],cost_scenario_version=self.cost['version'],scoring_policy_version=self.policy['version'])
    def request(self,path,p,status=200,method='post',key=None):
        r=getattr(self.c,method)(path,json=p,headers={'Idempotency-Key':key or str(uuid.uuid4())})
        self.assertEqual(r.status_code,status,r.text);return r.json().get('data')
    def save(self,kind,identifier,p,status=200,key=None):return self.request(self.local+'/'+kind+'/'+identifier,p,status,'put',key)
    def source(self,role,changes=None,duplicate=False):
        row=dict(record_id='raw-0001',segment='A',label='明确虚构细分',category='outdoor',market=self.window['market'],time_zone=self.window['time_zone'],window_start=self.window['start'],window_end=self.window['end'],observed_at=(datetime.now(timezone.utc)-timedelta(seconds=30)).isoformat(),coverage='complete',unit={'trend':'searches','competition':'listings','supply':'days'}[role],value={'trend':'150','competition':'20','supply':'7'}[role],previous_value='100',previous_start='2026-10-17T00:00:00Z',previous_end='2026-10-24T00:00:00Z')
        row.update(changes or {});out=io.StringIO();writer=csv.writer(out);writer.writerow(COLUMNS);writer.writerow([row[k] for k in COLUMNS])
        if duplicate:row['record_id']='raw-0002';writer.writerow([row[k] for k in COLUMNS])
        r=self.c.post(self.base+'/artifacts',data={'purpose':'source_data'},files={'file':(role+'.csv',out.getvalue().encode(),'text/csv')},headers={'Idempotency-Key':str(uuid.uuid4())});self.assertEqual(r.status_code,200,r.text);artifact=r.json()['data']['version']
        definition=dict(kind='field_mapping',dataset_kind='source_document',identity_fields=['record_id'],fields=[dict(source_field=k,target=dict(id=k,label=k,type='identifier' if k in ['record_id','segment'] else 'text',required=False)) for k in COLUMNS])
        mapping=self.request(self.base+'/business-policies',dict(name='明确原始列',purpose='analytics',definition=definition))['definition']['version']
        job=self.request(self.base+'/datasets',dict(name='明确虚构 '+role,dataset_kind='source_document',source=dict(mode='artifact',artifact_version=artifact),mapping_version=mapping,purpose='analytics',maximum_records=500),202);self.assertTrue(self.worker.run_once());raw=self.get(self.base+'/jobs/'+job['id']+'/result')['snapshot']['version']
        return self.request(self.local+'/sources',dict(source_version=raw,role=role,confirmed_semantics=True))['version']
    def get(self,path,status=200):
        r=self.c.get(path);self.assertEqual(r.status_code,status,r.text);return r.json().get('data')
    def submit(self,p=None,status=202,key=None):return self.request(self.base+'/product-potential:score',p or self.payload,status,key=key)
    def complete(self,p=None):
        job=self.submit(p);self.assertTrue(self.worker.run_once());j=self.get(self.base+'/jobs/'+job['id']);self.assertEqual(j['state'],'succeeded',j['problems'])
        return j,self.get(self.local+'/results/'+j['output_version']['id'])
    def test_actual_csv_original_workflow_score_report_and_exact_independent_ledger(self):
        job,v=self.complete();self.assertEqual(v['analysis']['score'],83.75);self.assertEqual(v['analysis']['score_exact'],dict(numerator='335',denominator='4'))
        self.assertEqual([d['score'] for d in v['analysis']['dimensions']],[100,80,75,80])
        result=self.get(self.base+'/jobs/'+job['id']+'/result');self.assertEqual(result['data']['score']['subject_id'],self.product_id)
        for ref in result['data']['provenance']['inputs'][1:4]:self.assertEqual(ref['evidence_type'],'file_read');self.assertEqual(ref['external']['platform'],'csv')
        r=self.c.get(self.base+'/artifacts/'+v['artifact']['version']['id']+'/content');self.assertEqual(r.status_code,200,r.text);self.assertEqual(r.json()['analysis'],v['analysis'])
    def test_missing_values_or_zero_previous_baseline_retains_known_contributions_without_total(self):
        for changes in [dict(previous_value='0'),dict(value='')]:
            ref=self.source('trend',changes);_,v=self.complete(dict(self.payload,trend_version=ref));self.assertIsNone(v['analysis']['score']);self.assertFalse(v['analysis']['missing_weights_redistributed']);self.assertIsNotNone(v['analysis']['dimensions'][1]['score'])
    def test_duplicate_observations_not_summed_and_wrong_scope_excluded(self):
        ref=self.source('competition',duplicate=True);_,v=self.complete(dict(self.payload,competitor_version=ref));self.assertIsNone(v['analysis']['score']);self.assertIn('competition:duplicate_whole_window_observations',v['analysis']['gaps'])
        ref=self.source('supply',dict(market='OTHER'));_,v=self.complete(dict(self.payload,supply_chain_version=ref));self.assertEqual(len(v['analysis']['dimensions'][2]['excluded']),1);self.assertIsNone(v['analysis']['score'])
    def test_previous_window_units_coverage_and_future_age_are_not_guessed(self):
        cases=[dict(previous_end='2026-10-23T00:00:00Z'),dict(unit='sales'),dict(coverage='partial'),dict(observed_at='2099-01-01T00:00:00Z'),dict(observed_at='2026-10-31T00:00:00Z')]
        for changes in cases:
            ref=self.source('trend',changes);_,v=self.complete(dict(self.payload,trend_version=ref));self.assertIsNone(v['analysis']['score'])
    def test_exact_big_integer_and_fractional_lead_time_and_clamped_loss(self):
        ref=self.source('competition',dict(value='900719925474099300000000000001'));lead=self.source('supply',dict(value='0.000001'));_,v=self.complete(dict(self.payload,competitor_version=ref,supply_chain_version=lead))
        self.assertEqual(v['analysis']['dimensions'][1]['score'],0)
        f=v['analysis']['dimensions'][2]['score_exact'];self.assertEqual(Fraction(int(f['numerator']),int(f['denominator'])),100*(1-Fraction(1,28000000)))
    def test_stale_product_policy_pause_old_history_and_original_key_inspection(self):
        first,v=self.complete();queued=self.submit(key='unknown-original')
        self.save('policies',self.policy_id,dict(self.policy_payload,expected_version=self.policy['version'],active=False))
        self.submit(status=409,key='unknown-original');self.worker.run_once();self.assertEqual(self.get(self.base+'/jobs/'+queued['id'])['state'],'failed')
        old=self.get(self.local+'/results/'+first['output_version']['id']);self.assertEqual(old['analysis'],v['analysis']);self.assertEqual(old['applicability'],'historical')
        q=dict(operation='scoreProductPotential',key='unknown-original',payload=self.payload);self.assertEqual(self.request(self.local+'/commands:inspect',q)['value']['id'],queued['id']);self.assertEqual(self.request(self.local+'/commands:inspect',dict(q,key='absent'))['state'],'not_recorded_stale_input')
    def test_source_revoked_result_job_lists_and_artifact_denied(self):
        job,v=self.complete()
        with self.store.transaction() as db:db.execute("UPDATE origins SET origin='quarantined' WHERE id=?",(self.sources['trend']['id'],))
        for path in [self.base+'/jobs/'+job['id'],self.base+'/jobs/'+job['id']+'/result',self.local+'/jobs','/local/workspaces/'+self.w+'/jobs',self.local+'/results/'+v['version']['id'],self.base+'/artifacts/'+v['artifact']['version']['id']+'/content']:self.get(path,403)
        self.submit(status=403)
    def test_role_withdrawal_during_compute_prevents_publication(self):
        job=self.submit();original=self.worker.potential.calculate
        def calculate(ctx,check):
            v=original(ctx,check)
            with self.store.transaction() as db:db.execute("UPDATE policy_permissions SET active=0 WHERE workspace=? AND capability='policy.read'",(self.w,))
            return v
        with patch.object(self.worker.potential,'calculate',side_effect=calculate):self.worker.run_once()
        with self.store.connection() as db:self.assertEqual(json.loads(self.store.job(db,self.w,job['id'])[0]['body'])['state'],'failed');self.assertEqual(db.execute("SELECT count(*) FROM objects WHERE kind='potential_result'").fetchone()[0],0)
    def test_rollback_after_result_insert_leaves_no_orphan_report_artifact(self):
        job=self.submit();original=self.store.put
        with self.store.connection() as db:before=db.execute('SELECT count(*) FROM objects').fetchone()[0]
        def put(db,w,kind,body,*a,**kw):
            v=original(db,w,kind,body,*a,**kw)
            if kind=='potential_result':raise RuntimeError('injected-after-result')
            return v
        with patch.object(self.store,'put',side_effect=put):self.worker.run_once()
        self.assertEqual(self.get(self.base+'/jobs/'+job['id'])['state'],'failed')
        with self.store.connection() as db:self.assertEqual(db.execute('SELECT count(*) FROM objects').fetchone()[0],before)
    def test_cancel_retry_keeps_fixed_asof_and_cas_rejects_changed_product(self):
        job=self.submit();self.request(self.base+'/jobs/'+job['id']+':cancel',dict(expected_revision=job['revision']));self.worker.run_once();j=self.get(self.base+'/jobs/'+job['id'])
        new=self.request(self.base+'/jobs/'+job['id']+':retry',dict(expected_revision=j['revision']))
        with self.store.connection() as db:self.assertEqual(self.store.job(db,self.w,job['id'])[0]['input'],self.store.job(db,self.w,new['id'])[0]['input'])
        self.worker.run_once();self.assertEqual(self.get(self.base+'/jobs/'+new['id'])['state'],'succeeded')
        self.save('products',self.product_id,dict(self.product_payload,expected_version=self.product['version'],title='明确改版'))
        self.submit(status=409)
    def test_bad_weights_cross_space_source_role_and_cost_currency_fail_explicitly(self):
        self.save('policies',self.policy_id,dict(self.policy_payload,weights=dict(trend=25,competition=25,supply=25,cost=26)),422)
        self.save('products',self.product_id,dict(self.product_payload,currency='CNY'),422)
        self.submit(dict(self.payload,trend_version=self.sources['competition']),422)
        self.request('/v1/workspaces/'+self.other+'/product-potential:score',self.payload,404)
    def test_queue_capacity_and_original_key_replay_do_not_duplicate(self):
        first=self.submit(key='fixed-key')
        for _ in range(4):self.submit()
        self.assertEqual(self.submit(key='fixed-key')['id'],first['id']);self.submit(status=409)
        with self.store.connection() as db:self.assertEqual(db.execute("SELECT count(*) FROM jobs WHERE json_extract(body,'$.operation_id')='scoreProductPotential'").fetchone()[0],5)
    def test_nanosecond_observation_ttl_boundary_and_comparable_absolute_windows(self):
        with self.store.connection() as db:
            actor=self.store.actor(db,self.c.headers['Authorization'].split(' ',1)[1]);ctx=self.lib.prepare(db,actor,self.w,dict(self.payload,_analysis_as_of='2026-11-02T01:00:00.000000001Z'))
        for role in ['trend','competition','supply']:
            for row in ctx[role]['records']:
                for c in row['cells']:
                    if c['field_id']=='observed_at':c['cell']['value']='2026-11-01T01:00:00.000000001Z'
        self.assertIsNotNone(calculate(ctx,lambda:None)['score'])
        for c in ctx['supply']['records'][0]['cells']:
            if c['field_id']=='observed_at':c['cell']['value']='2026-11-01T01:00:00.000000000Z'
        self.assertIsNone(calculate(ctx,lambda:None)['score'])
    def test_stolen_lease_fences_first_worker_and_publishes_once(self):
        job=self.submit();other=Worker(self.store);original=self.worker.potential.calculate
        def compute(ctx,check):
            v=original(ctx,check)
            with self.store.transaction() as db:db.execute('UPDATE jobs SET lease=0 WHERE id=?',(job['id'],))
            self.assertTrue(other.run_once());return v
        with patch.object(self.worker.potential,'calculate',side_effect=compute):self.worker.run_once()
        self.assertEqual(self.get(self.base+'/jobs/'+job['id'])['state'],'succeeded')
        with self.store.connection() as db:self.assertEqual(db.execute("SELECT count(*) FROM objects WHERE kind='potential_result'").fetchone()[0],1)

    def test_withdrawn_write_role_blocks_cancel_retry_and_new_submit(self):
        job=self.submit()
        with self.store.transaction() as db:db.execute("UPDATE policy_permissions SET active=0 WHERE workspace=? AND capability='policy.prepare'",(self.w,))
        self.request(self.base+'/jobs/'+job['id']+':cancel',dict(expected_revision=job['revision']),403)
        self.submit(status=403)
        self.worker.run_once()
        self.assertEqual(self.get(self.base+'/jobs/'+job['id'])['state'],'succeeded')
        # A previous failed job can still be read; initiating another attempt needs write permission.
        with self.store.transaction() as db:
            row,current=self.store.job(db,self.w,job['id']);current.update(state='failed',output_version=None,revision=current['revision']+1)
            db.execute('UPDATE jobs SET body=?,result=NULL WHERE id=?',(encode(current),job['id']))
        self.request(self.base+'/jobs/'+job['id']+':retry',dict(expected_revision=current['revision']),403)
