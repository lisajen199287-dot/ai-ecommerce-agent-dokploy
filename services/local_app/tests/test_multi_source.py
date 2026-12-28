import copy
from decimal import Decimal
import json
import unittest
import uuid
import test_imputation as fixture


class MultiSourceTests(unittest.TestCase):
    def setUp(self):
        self.f=fixture.ImputationTests(methodName='runTest');self.f.setUp();self.addCleanup(self.f.doCleanups)
        self.client,self.base=self.f.c,self.f.base

    def submit(self,sources,rule=None,status=202):
        return self.f.f.post('/datasets:standardize',dict(source_versions=[s['version'] for s in sources],rule_version=rule or self.f.rule(),calculation_mode='evaluation',purpose='analytics'),status)

    def aliased_source(self,rows,change=None):
        with self.f.f.app.state.store.connection() as db:
            definition=copy.deepcopy(self.f.f.app.state.store.object(db,self.f.f.workspace,self.f.mapping['id'],'policy')[0]['definition'])
        for field in definition['fields']:field['source_field']='alias_'+field['source_field']
        if change:change(definition)
        mapping=self.f.f.policy(definition);data=('alias_row_id,alias_group_id,alias_at,alias_amount\n'+rows).encode()
        response=self.client.post(self.base+'/artifacts',data={'purpose':'source_data'},files={'file':('explicit-aliased-test.csv',data,'text/csv')},headers={'Idempotency-Key':str(uuid.uuid4())});self.assertEqual(response.status_code,200,response.text)
        job=self.f.f.post('/datasets',dict(name='明确虚构的不同原列名来源',dataset_kind='product',source=dict(mode='artifact',artifact_version=response.json()['data']['version']),mapping_version=mapping,purpose='analytics',maximum_records=500),202);self.assertTrue(self.f.f.worker.run_once());return self.f.f.result(job)['snapshot']

    def test_explicit_same_targets_with_renamed_source_columns_merge_and_keep_raw_lineage(self):
        a=self.f.source('a,A,2026-10-30T00:00:00Z,2\ndup,A,2026-10-30T00:00:01Z,4\n');b=self.aliased_source('dup,A,2026-10-30T08:00:01+08:00,4.0\nb,B,2026-10-30T00:00:02Z,\n')
        catalog=self.client.get('/local/workspaces/'+self.f.f.workspace+'/datasets/'+a['version']['id']+'/compatible-sources?purpose=analytics').json()['data']['items'];self.assertIn(b['version'],[v['version'] for v in catalog])
        reference=self.f.output(self.f.standard(a,self.f.rule()))[0];rule=self.f.rule([dict(method='median',field_id='amount',reference_snapshot=reference['version'])]);snapshot,rows,quality=self.f.output(self.submit([a,b],rule))
        self.assertEqual((quality['input_count'],quality['output_count'],quality['merged_count'],quality['rejected_count']),(4,3,1,0));self.assertEqual(rows['b']['amount']['value'],'3')
        self.assertEqual([(row['source_version'],row['source_record_id']) for row in quality['rows']],[(a['version'],'1'),(a['version'],'2'),(b['version'],'1'),(b['version'],'2')]);self.assertEqual(snapshot['input_versions'][:2],[a['version'],b['version']])
        original=self.client.get(self.base+'/datasets/'+b['version']['id']+'/records?purpose=analytics').json()['data']['items'];self.assertEqual(original[1]['cells'][-1]['cell']['state'],'unknown')

    def test_renamed_source_can_use_fixed_median_reference_with_same_declared_targets(self):
        reference=self.f.reference('ref,A,2026-10-29T00:00:00Z,8\n');source=self.aliased_source('a,A,2026-10-30T00:00:00Z,\n');rule=self.f.rule([dict(method='median',field_id='amount',reference_snapshot=reference['version'])]);snapshot,rows,quality=self.f.output(self.submit([source],rule))
        self.assertEqual(rows['a']['amount']['value'],'8');self.assertIn(reference['version'],snapshot['input_versions']);self.assertEqual(quality['rows'][0]['imputations'][0]['reference_snapshot'],reference['version'])

    def test_column_aliases_do_not_erase_identity_or_required_target_constraints(self):
        a=self.f.source('a,A,2026-10-30T00:00:00Z,1\n')
        for name,change in [('identity',lambda d:d.update(identity_fields=['group_id'])),('required',lambda d:d['fields'][3]['target'].update(required=True))]:
            with self.subTest(name=name):
                b=self.aliased_source('b,B,2026-10-30T00:00:00Z,2\n',change);self.submit([a,b],status=422)
                catalog=self.client.get('/local/workspaces/'+self.f.f.workspace+'/datasets/'+a['version']['id']+'/compatible-sources?purpose=analytics').json()['data']['items'];self.assertNotIn(b['version'],[v['version'] for v in catalog])

    def test_cross_source_exact_duplicates_merge_and_each_input_row_remains_traceable(self):
        a=self.f.source('a,A,2026-10-30T00:00:00Z,1\ndup,A,2026-10-30T00:00:01Z,2\n');b=self.f.source('b,B,2026-10-30T00:00:02Z,3\ndup,A,2026-10-30T00:00:01Z,2.0\n');original=copy.deepcopy([a,b]);job=self.submit([a,b]);snapshot,rows,q=self.f.output(job)
        self.assertEqual([a,b],original);self.assertEqual(set(rows),{'a','b','dup'});self.assertEqual((q['input_count'],q['output_count'],q['merged_count'],q['rejected_count']),(4,3,1,0));self.assertEqual(len({r['record_id'] for r in q['rows']}),4)
        self.assertEqual([(r['source_version'],r['source_record_id']) for r in q['rows']],[(a['version'],'1'),(a['version'],'2'),(b['version'],'1'),(b['version'],'2')]);self.assertEqual(snapshot['input_versions'][:2],[a['version'],b['version']]);self.assertEqual(len(q['source_snapshots']),2)

    def test_cross_source_conflicts_reject_whole_group_without_record_id_collision(self):
        a=self.f.source('dup,A,2026-10-30T00:00:00Z,1\n');b=self.f.source('dup,A,2026-10-30T00:00:00Z,2\n');snapshot,rows,q=self.f.output(self.submit([a,b]));self.assertEqual(rows,{});self.assertEqual(q['rejected_count'],2);self.assertEqual(len({r['record_id'] for r in q['rows']}),2);self.assertEqual(snapshot['state'],'partial')

    def test_forward_fill_uses_fixed_cross_source_donor_and_keeps_partition_boundary(self):
        a=self.f.source('donor,A,2026-10-30T00:00:00Z,9\n');b=self.f.source('target,A,2026-10-30T00:00:01Z,\nother,B,2026-10-30T00:00:01Z,\n');rule=self.f.rule([dict(method='forward_fill',field_id='amount',partition_fields=['group_id'],order_field='at',maximum_gap_seconds=1)]);_,rows,q=self.f.output(self.submit([a,b],rule));self.assertEqual(rows['target']['amount']['value'],'9');self.assertEqual(rows['other']['amount']['state'],'unknown');donor=next(r for r in q['rows'] if r['source_version']==a['version']);target=next(r for r in q['rows'] if r['source_version']==b['version'] and r['source_record_id']=='1');self.assertEqual(target['imputations'][0]['donor_record_ids'],[donor['record_id']])

    def test_repeated_version_wrong_hash_and_different_field_mapping_fail_before_queue(self):
        a=self.f.source('a,A,2026-10-30T00:00:00Z,1\n');self.submit([a,a],status=422)
        forged=copy.deepcopy(a);forged['version']['sha256']='0'*64;self.submit([a,forged],status=409)
        self.f.mapping=self.f.f.policy(dict(kind='field_mapping',dataset_kind='product',identity_fields=['row_id'],fields=[dict(source_field=k,target=dict(id=k,label='different-'+k,type='identifier' if k in ['row_id','group_id'] else 'text',required=False)) for k in ['row_id','group_id','at','amount']]))
        b=self.f.source('b,A,2026-10-30T00:00:00Z,1\n');self.submit([a,b],status=422)

    def test_equivalent_mapping_versions_can_combine_and_reference_median_is_fixed(self):
        a=self.f.source('a,A,2026-10-30T00:00:00Z,\n');mapping=self.client.get('/local/workspaces/'+self.f.f.workspace+'/datasets/'+a['version']['id']+'/identity?purpose=analytics');self.assertEqual(mapping.status_code,200)
        with self.f.f.app.state.store.connection() as db:definition=self.f.f.app.state.store.object(db,self.f.f.workspace,self.f.mapping['id'],'policy')[0]['definition']
        self.f.mapping=self.f.f.policy(copy.deepcopy(definition));b=self.f.source('b,B,2026-10-30T00:00:00Z,\n');reference=self.f.reference('r,A,2026-10-29T00:00:00Z,8\n');rule=self.f.rule([dict(method='median',field_id='amount',reference_snapshot=reference['version'])]);job=self.submit([a,b],rule);self.assertIn(reference['version'],job['input_versions']);_,rows,_=self.f.output(job);self.assertEqual([r['amount']['value'] for r in rows.values()],['8','8'])

    def test_partial_secondary_input_is_preserved_without_recounting_omitted_rows(self):
        a=self.f.source('a,A,2026-10-30T00:00:00Z,1\n');bad=self.f.source('b,B,2026-10-30T00:00:00Z,bad\ngood,B,2026-10-30T00:00:00Z,2\n');partial,_,_=self.f.output(self.f.standard(bad,self.f.rule()));self.assertEqual(partial['state'],'partial')
        # Both already standardized inputs have identical field definitions.
        primary,_,_=self.f.output(self.f.standard(a,self.f.rule()));no_transform=self.f.rule(transformations=[]);snapshot,rows,q=self.f.output(self.submit([primary,partial],no_transform));self.assertEqual(len(rows),2);self.assertEqual(q['input_count'],2);self.assertTrue(q['upstream_partial']);self.assertEqual(snapshot['state'],'partial');self.assertEqual(q['source_snapshots'][1]['rejected_count']['value'],1)

    def test_equivalent_decimal_and_offset_forms_are_not_conflicting_donors(self):
        a=self.f.source('donor,A,2026-10-30T00:00:00.000Z,9\n');b=self.f.source('donor,A,2026-10-30T08:00:00+08:00,9.0\ntarget,A,2026-10-30T00:00:01Z,\n');rule=self.f.rule([dict(method='forward_fill',field_id='amount',partition_fields=['group_id'],order_field='at',maximum_gap_seconds=1)]);_,rows,q=self.f.output(self.submit([a,b],rule));self.assertEqual(Decimal(rows['target']['amount']['value']),Decimal('9'));self.assertEqual(q['merged_count'],1);self.assertEqual(q['rejected_count'],0)
        a=self.f.source('same,A,2026-10-30T00:00:00Z,100000000000000000000000000001.01\n');b=self.f.source('same,A,2026-10-30T00:00:00Z,100000000000000000000000000001.02\n');_,rows,q=self.f.output(self.submit([a,b]));self.assertEqual(rows,{});self.assertEqual(q['rejected_count'],2)

    def test_mixed_sources_do_not_copy_first_api_observation_to_combined_data(self):
        a=self.f.source('a,A,2026-10-30T00:00:00Z,1\n');b=self.f.source('b,B,2026-10-30T00:00:00Z,2\n')
        with self.f.f.app.state.store.transaction() as db:
            db.execute('UPDATE origins SET origin=? WHERE id=?',('vendor_test_api',a['version']['id']))
            db.execute('INSERT INTO source_observations VALUES(?,?)',(a['version']['id'],json.dumps(dict(evidence_type='api_response',external=None,observed_at='2026-10-30T00:00:00Z',retention='unconfirmed',policy_ref=None))))
        snapshot,_,_=self.f.output(self.submit([a,b]))
        with self.f.f.app.state.store.connection() as db:
            self.assertEqual(self.f.f.app.state.store.origin(db,self.f.f.workspace,snapshot['version']['id']),'unverified_upload');self.assertIsNone(db.execute('SELECT body FROM source_observations WHERE id=?',(snapshot['version']['id'],)).fetchone())
        self.assertEqual([r['origin'] for r in snapshot['provenance']['inputs'][:2]],['vendor_test_api','unverified_upload']);self.assertEqual(snapshot['provenance']['inputs'][0]['evidence_type'],'api_response')

    def test_large_valid_batch_is_rejected_before_queue_without_truncation(self):
        sources=[];size=0
        text=''.join(f'r{i},A,2026-10-30T00:00:00Z,'+'1'*1700+'\n' for i in range(500))
        while size<=8*1024*1024:
            sources.append(self.f.source(text))
            with self.f.f.app.state.store.connection() as db:size=sum(db.execute('SELECT length(CAST(body AS BLOB)) FROM objects WHERE id=?',(s['version']['id'],)).fetchone()[0] for s in sources)
        self.assertLess(len(sources),100);self.submit(sources,status=413)

    def test_compatible_source_catalog_freezes_pages_and_checks_workspace_and_purpose(self):
        a=self.f.source('a,A,2026-10-30T00:00:00Z,1\n');b=self.f.source('b,B,2026-10-30T00:00:00Z,2\n');c=self.f.source('c,C,2026-10-30T00:00:00Z,3\n');path='/local/workspaces/'+self.f.f.workspace+'/datasets/'+a['version']['id']+'/compatible-sources?purpose=analytics&limit=1'
        first=self.client.get(path);self.assertEqual(first.status_code,200,first.text);page=first.json()['data'];self.assertEqual(page['items'][0]['version'],c['version']);cursor=page['page']['next_cursor'];self.assertTrue(cursor)
        self.f.source('later,D,2026-10-30T00:00:00Z,4\n');tail=self.client.get(path+'&cursor='+cursor).json()['data'];self.assertEqual([r['version'] for r in tail['items']],[b['version']]);self.assertFalse(tail['page']['has_more'])
        self.assertEqual(self.client.get(path.replace(self.f.f.workspace,self.f.f.other)).status_code,404);self.assertEqual(self.client.get(path.replace('purpose=analytics','purpose=advertising')).status_code,403);self.assertEqual(self.client.get(path.replace('limit=1','limit=2')+'&cursor='+cursor).status_code,409)

    def test_cancel_retry_keeps_all_input_versions_and_namespaced_records(self):
        a=self.f.source('a,A,2026-10-30T00:00:00Z,1\n');b=self.f.source('b,B,2026-10-30T00:00:00Z,2\n');job=self.submit([a,b]);cancel=self.f.f.post('/jobs/'+job['id']+':cancel',dict(expected_revision=job['revision']));retry=self.f.f.post('/jobs/'+job['id']+':retry',dict(expected_revision=cancel['revision']));self.assertEqual(retry['input_versions'],job['input_versions']);snapshot,rows,q=self.f.output(retry);self.assertEqual(set(rows),{'a','b'});self.assertEqual([r['source_version'] for r in q['rows']],[a['version'],b['version']]);self.assertEqual(self.client.get(self.base+'/jobs/'+job['id']).json()['data']['state'],'cancelled')

    def test_quarantined_version_remains_readable_but_cannot_be_submitted_or_combined(self):
        a=self.f.source('a,A,2026-10-30T00:00:00Z,1\n');store=self.f.f.app.state.store
        # Fixture of an existing quarantine decision: create a distinct fixed
        # version rather than mutating the original immutable source.
        with store.transaction() as db:
            value=copy.deepcopy(store.object(db,self.f.f.workspace,a['version']['id'],'dataset')[0]);value.pop('version');value['snapshot'].pop('version');value['snapshot']['state']='quarantined';q=store.put(db,self.f.f.workspace,'dataset',value,origin='unverified_upload');q['snapshot']['version']=q['version'];db.execute('UPDATE objects SET body=? WHERE id=?',(json.dumps(q,ensure_ascii=False),q['version']['id']))
        self.assertEqual(self.client.get(self.base+'/datasets/'+q['version']['id']+'?purpose=analytics').status_code,200)
        catalog=self.client.get('/local/workspaces/'+self.f.f.workspace+'/datasets/'+q['version']['id']+'/compatible-sources?purpose=analytics');self.assertEqual(catalog.status_code,200);self.assertEqual(catalog.json()['data']['items'],[]);self.submit([q['snapshot']],status=403);self.submit([a,q['snapshot']],status=403)

    def test_explicit_decimal_deduplication_key_uses_numeric_equality_without_merging_distinct_identifiers(self):
        a=self.f.source('a,A,2026-10-30T00:00:00Z,2\n');b=self.f.source('b,A,2026-10-30T00:00:00Z,2.0\n');snapshot,rows,q=self.f.output(self.submit([a,b],self.f.rule(duplicate_keys=['amount'])));self.assertEqual(rows,{});self.assertEqual(q['rejected_count'],2)
