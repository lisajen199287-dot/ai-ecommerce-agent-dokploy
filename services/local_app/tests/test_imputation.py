import copy
import json
import unittest
import uuid
import test_application as fixtures


class ImputationTests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.WorkflowTests(methodName='runTest');self.f.setUp();self.addCleanup(self.f.tearDown)
        self.c,self.base=self.f.client,self.f.base
        self.mapping=self.f.policy(dict(kind='field_mapping',dataset_kind='product',identity_fields=['row_id'],fields=[dict(source_field=k,target=dict(id=k,label=k,type='identifier' if k in ['row_id','group_id'] else 'text',required=False)) for k in ['row_id','group_id','at','amount']]))

    def source(self,rows):
        data=('row_id,group_id,at,amount\n'+rows).encode();r=self.c.post(self.base+'/artifacts',data={'purpose':'source_data'},files={'file':('explicit-test.csv',data,'text/csv')},headers={'Idempotency-Key':str(uuid.uuid4())});self.assertEqual(r.status_code,200,r.text)
        job=self.f.post('/datasets',dict(name='明确虚构填补场景',dataset_kind='product',source=dict(mode='artifact',artifact_version=r.json()['data']['version']),mapping_version=self.mapping,purpose='analytics',maximum_records=500),202);self.assertTrue(self.f.worker.run_once());return self.f.result(job)['snapshot']

    def rule(self,imputations=None,**kwargs):
        d=dict(kind='standardization',duplicate_keys=['row_id'],duplicate_mode='merge_exact',transformations=[dict(field_id='at',operation='parse_timestamp'),dict(field_id='amount',operation='parse_decimal')],imputations=imputations or [],unresolved_missing='retain_unknown')|kwargs
        return self.f.policy(d)

    def standard(self,source,rule,status=202):
        return self.f.post('/datasets:standardize',dict(source_versions=[source['version']],rule_version=rule,calculation_mode='evaluation',purpose='analytics'),status)

    def output(self,job):
        self.assertTrue(self.f.worker.run_once())
        result=self.f.result(job)['data'];snap=self.c.get(self.base+'/datasets/'+result['dataset_version']['id']+'?purpose=analytics').json()['data']['snapshot'];rows=self.c.get(self.base+'/datasets/'+snap['version']['id']+'/records?purpose=analytics').json()['data']['items'];quality=self.c.get(self.base+'/artifacts/'+snap['quality_artifact']['version']['id']+'/content').json();return snap,{r['cells'][0]['cell']['value']:{x['field_id']:x['cell'] for x in r['cells']} for r in rows},quality

    def reference(self,rows):
        return self.output(self.standard(self.source(rows),self.rule()))[0]

    def test_exact_median_uses_fixed_reference_and_tracks_transitive_lineage(self):
        ref=self.reference('r1,A,2026-10-29T00:00:00Z,100000000000000000000000000001.01\nr2,A,2026-10-29T00:01:00Z,100000000000000000000000000001.03\n')
        source=self.source('x,A,2026-10-30T00:00:00Z,\ny,A,2026-10-30T00:01:00Z,9.5\n');rule=self.rule([dict(method='median',field_id='amount',reference_snapshot=ref['version'])]);job=self.standard(source,rule)
        self.assertIn(ref['version'],job['input_versions']);snapshot,rows,q=self.output(job)
        self.assertEqual(rows['x']['amount']['value'],'100000000000000000000000000001.02');self.assertEqual(rows['y']['amount']['value'],'9.5');self.assertEqual(rows['x']['amount']['rule_version'],rule)
        self.assertIn(ref['version'],snapshot['input_versions']);self.assertEqual(q['rows'][0]['imputations'][0]['reference_snapshot'],ref['version']);self.assertEqual(q['rows'][0]['imputations'][0]['known_count'],2)

    def test_forward_fill_is_partitioned_ordered_and_does_not_extend_gap_from_imputed_rows(self):
        source=self.source('a3,A,2026-10-30T00:00:31Z,\na2,A,2026-10-30T00:00:20Z,\nb1,B,2026-10-30T00:00:10Z,\na1,A,2026-10-30T00:00:00Z,7\na0,A,2026-10-29T23:59:59Z,\n')
        rule=self.rule([dict(method='forward_fill',field_id='amount',partition_fields=['group_id'],order_field='at',maximum_gap_seconds=30)])
        _,rows,q=self.output(self.standard(source,rule));self.assertEqual(rows['a2']['amount']['value'],'7')
        for key in ['a3','a0','b1']:self.assertEqual(rows[key]['amount']['state'],'unknown')
        evidence=next(r for r in q['rows'] if r['record_id']=='2')['imputations'][0];self.assertEqual(evidence['donor_record_ids'],['4']);self.assertEqual(evidence['maximum_gap_seconds'],30)

    def test_equal_time_conflicting_anchors_unknown_offsets_and_missing_partitions_do_not_invent_values(self):
        source=self.source('a,A,2026-10-30T00:00:00Z,1\nb,A,2026-10-30T00:00:00Z,2\nc,A,2026-10-30T00:00:01Z,\nd,,2026-10-30T00:00:02Z,\ne,B,2026-10-30T00:00:00-00:00,8\nf,B,2026-10-30T00:00:01Z,\n')
        rule=self.rule([dict(method='forward_fill',field_id='amount',partition_fields=['group_id'],order_field='at',maximum_gap_seconds=60)]);_,rows,q=self.output(self.standard(source,rule))
        for key in ['c','d','f']:self.assertEqual(rows[key]['amount']['state'],'unknown')
        self.assertTrue(any('同刻' in str(r.get('imputations')) for r in q['rows']))

    def test_reference_without_known_numbers_preserves_unknown_and_partial_reference_propagates(self):
        empty=self.reference('r1,A,2026-10-29T00:00:00Z,\n');source=self.source('x,A,2026-10-30T00:00:00Z,\n');rule=self.rule([dict(method='median',field_id='amount',reference_snapshot=empty['version'])]);_,rows,_=self.output(self.standard(source,rule));self.assertEqual(rows['x']['amount']['state'],'unknown')
        partial=self.reference('r1,A,2026-10-29T00:00:00Z,5\nr2,A,2026-10-29T00:00:01Z,bad\n');self.assertEqual(partial['state'],'partial');rule=self.rule([dict(method='median',field_id='amount',reference_snapshot=partial['version'])]);snapshot,rows,_=self.output(self.standard(source,rule));self.assertEqual(snapshot['state'],'partial');self.assertEqual(rows['x']['amount']['value'],'5')

    def test_reference_permissions_hash_and_incompatible_mapping_fail_before_queue(self):
        ref=self.reference('r1,A,2026-10-29T00:00:00Z,2\n');source=self.source('x,A,2026-10-30T00:00:00Z,\n')
        valid=self.rule([dict(method='median',field_id='amount',reference_snapshot=ref['version'])])
        with self.f.app.state.store.connection() as db:value,_=self.f.app.state.store.object(db,self.f.workspace,valid['id'],'policy',valid)
        bad=copy.deepcopy(value);bad.pop('version');bad['definition']['imputations'][0]['reference_snapshot']['sha256']='0'*64
        self.f.post('/business-policies',dict(name='错误参考应在保存前拒绝',purpose='analytics',definition=bad['definition']),409)
        # Pre-existing malformed drafts are also rejected by the computation boundary.
        with self.f.app.state.store.transaction() as db:legacy=self.f.app.state.store.put(db,self.f.workspace,'policy',bad)
        self.standard(source,legacy['version'],409)
        other='/v1/workspaces/'+self.f.other;payload=dict(source_versions=[source['version']],rule_version=self.rule([dict(method='median',field_id='amount',reference_snapshot=ref['version'])]),calculation_mode='evaluation',purpose='analytics');r=self.c.post(other+'/datasets:standardize',json=payload,headers={'Idempotency-Key':'cross'});self.assertEqual(r.status_code,404)
        self.mapping=self.f.policy(dict(kind='field_mapping',dataset_kind='product',identity_fields=['row_id'],fields=[dict(source_field=k,target=dict(id=k,label='different-unit-'+k,type='identifier' if k in ['row_id','group_id'] else 'text',required=False)) for k in ['row_id','group_id','at','amount']]))
        different=self.source('y,A,2026-10-30T00:00:00Z,\n');self.standard(different,payload['rule_version'],422)

    def test_failed_conversion_never_donates_and_nanosecond_gap_is_exact(self):
        source=self.source('bad,A,bad-time,99\na,A,2026-10-30T00:00:00.000000001Z,4\nb,A,2026-10-30T00:00:01.000000001Z,\nc,A,2026-10-30T00:00:01.000000002Z,\n');rule=self.rule([dict(method='forward_fill',field_id='amount',partition_fields=['group_id'],order_field='at',maximum_gap_seconds=1)]);snapshot,rows,_=self.output(self.standard(source,rule));self.assertNotIn('bad',rows);self.assertEqual(rows['b']['amount']['value'],'4');self.assertEqual(rows['c']['amount']['state'],'unknown')

    def test_conflicting_duplicate_rows_and_missing_identity_cannot_donate(self):
        source=self.source('same,A,2026-10-30T00:00:00Z,3\nsame,A,2026-10-30T00:00:02Z,9\n,A,2026-10-30T00:00:03Z,8\ntarget,A,2026-10-30T00:00:04Z,\n');rule=self.rule([dict(method='forward_fill',field_id='amount',partition_fields=['group_id'],order_field='at',maximum_gap_seconds=30)]);snapshot,rows,_=self.output(self.standard(source,rule));self.assertEqual(rows['target']['amount']['state'],'unknown');self.assertEqual(snapshot['rejected_count']['value'],3)

    def test_cancel_retry_retains_median_reference(self):
        ref=self.reference('r1,A,2026-10-29T00:00:00Z,4\n');source=self.source('x,A,2026-10-30T00:00:00Z,\n');rule=self.rule([dict(method='median',field_id='amount',reference_snapshot=ref['version'])]);job=self.standard(source,rule);r=self.f.post('/jobs/'+job['id']+':cancel',dict(expected_revision=1));retry=self.f.post('/jobs/'+job['id']+':retry',dict(expected_revision=r['revision']));self.assertIn(ref['version'],retry['input_versions']);self.assertEqual(self.output(retry)[1]['x']['amount']['value'],'4')

    def test_excess_precision_fails_without_rounding_or_publishing_partial_result(self):
        left='1'+'0'*99;right='1'+'0'*98+'1';ref=self.reference(f'r1,A,2026-10-29T00:00:00Z,{left}\nr2,A,2026-10-29T00:00:01Z,{right}\n');source=self.source('x,A,2026-10-30T00:00:00Z,\n');rule=self.rule([dict(method='median',field_id='amount',reference_snapshot=ref['version'])]);job=self.standard(source,rule)
        with self.f.app.state.store.connection() as db:before=db.execute('SELECT count(*) FROM objects').fetchone()[0]
        self.assertTrue(self.f.worker.run_once());done=self.c.get(self.base+'/jobs/'+job['id']).json()['data'];self.assertEqual(done['state'],'failed');self.assertIn('100字符',done['problems'][0]['detail'])
        with self.f.app.state.store.connection() as db:self.assertEqual(db.execute('SELECT count(*) FROM objects').fetchone()[0],before)
