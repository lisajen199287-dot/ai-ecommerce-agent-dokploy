"""Generic source-bound export tests use explicitly fictional records, never real consent."""
import csv
import io
import json
from pathlib import Path
from datetime import datetime,timedelta,timezone
import unittest
import uuid
from unittest.mock import patch
from fastapi.testclient import TestClient
from aiec.api import create_app
from aiec.worker import Worker
from aiec.store import encode
import test_packages as fixture
from test_tagging import tag,condition


class PackageSourcesTests(unittest.TestCase):
    def setUp(self):
        self.g=fixture.PackageTests('runTest');self.g.setUp();self.addCleanup(self.g.doCleanups)
        self.f,self.c,self.w,self.base=self.g.f,self.g.c,self.g.w,self.g.base
        self.local='/local/workspaces/'+self.w+'/audience-packages'
        self.profile=self.generic_profile()
        self.audience=self.rule(self.profile)
        self.private=Path(self.f.folder.name)/'source-approval-private';self.private.mkdir(mode=0o700)
        self.path=self.private/'profile.json'

    def generic_profile(self,composite=False,unsafe=False):
        keys=['tenant_id','consumer_id'] if composite else ['consumer_id']
        names=keys+['region','age','interest'];events=['event_id']+keys+['event_type','category','at']
        consumers=[','.join(names)];behaviors=[','.join(events)]
        for n in range(6):
            identity=(['test-tenant-'+str(n//3),'SYN-'+str(n%3)] if composite else [('\x01=1+1' if unsafe=='control' else '=1+1') if unsafe and n==0 else 'SYN-'+str(n)])
            consumers.append(','.join(identity+['华东','29','outdoor']))
            behaviors.append(','.join(['synthetic-event-'+str(n)]+identity+['test_view','outdoor','2026-10-29T10:00:00Z']))
        source=self.g.source('\n'.join(consumers)+'\n','consumer',names,keys,[dict(field_id='age',operation='parse_decimal')])
        tp=self.f.policy([tag('outdoor',condition('interest','eq','outdoor'))]);tags=self.f.result(self.f.calculate([source],tp))['data']['tag_snapshot']
        behavior=self.g.source('\n'.join(behaviors)+'\n','behavior',events,['event_id'],[dict(field_id='at',operation='parse_timestamp')])
        snapshot=lambda ref:self.c.get(self.base+'/datasets/'+ref['id']+'?purpose=analytics').json()['data']['snapshot']
        start,end='2026-10-01T00:00:00Z','2026-10-30T12:00:00Z'
        rule=self.g.policy(dict(kind='profile',consumer_namespace='explicit-fictional-generic-source-'+('composite' if composite else 'single'),event_namespace='explicit-fictional-generic-events',tag_fields=snapshot(tags)['fields'],tag_identity_fields=keys,behavior_fields=snapshot(behavior)['fields'],behavior_identity_fields=['event_id'],behavior_consumer_fields=keys,event_type_field='event_type',event_time_field='at',event_category_field='category',window=dict(start=start,end=end),data_as_of=end,coverage=dict(state='complete',start=start,end=end)))
        return self.f.result(self.f.post('/profiles:refresh',dict(tag_versions=[tags],behavior_versions=[behavior],profile_rule_version=rule,schedule=dict(frequency='manual',time_zone='UTC'),calculation_mode='evaluation',purpose='analytics'),202))['data']['profile_snapshot']

    def rule(self,profile,value='华东'):
        r=self.c.put(self.base+'/audiences/'+str(uuid.uuid4())+'/versions',json=dict(name='Generic fictional source export test',profile_version=profile,rules=dict(combine='and',groups=[dict(combine='and',conditions=[condition('region','eq',value)])],missing='unknown'),expected_version=None,calculation_mode='evaluation',purpose='analytics'),headers={'Idempotency-Key':str(uuid.uuid4())});self.assertEqual(r.status_code,200,r.text);return r.json()['data']['audience_version']

    def context(self,profile=None):
        r=self.c.get(self.local+'/source-context?profile='+(profile or self.profile)['id']);self.assertEqual(r.status_code,200,r.text);return r.json()['data']

    def install(self,profile=None,states=None):
        self.profile=profile or self.profile;ctx=self.context(self.profile);states=states or {}
        grant=dict(id=str(uuid.uuid4()),workspace=self.w,profile_version=self.profile,lineage_sha256=ctx['lineage_sha256'],consumer_namespace=ctx['consumer_namespace'],identity_fields=ctx['identity_fields'],purpose='advertising',export_scope='local_file_and_authenticated_api_only',active=True,evidence_class='non_personal_test_source',reviewed_by='Explicit fictional engineering fixture reviewer',reviewed_at=datetime.now(timezone.utc).isoformat(),evidence_ref='Fictional six-person source;not real customer consent',expires_at=(datetime.now(timezone.utc)+timedelta(days=2)).isoformat(),upstream_decisions=[dict(identity=i,state=states.get(tuple(i),'allow'),evidence='Explicit non-personal test identifier in controlled test source') for i in ctx['identities']])
        self.configuration=dict(profile='aiec-approved-package-sources-v1',grants=[grant]);self.write_profile()
        app=create_app(self.f.folder.name,package_authority_profile=self.path);client=TestClient(app,base_url='http://127.0.0.1:8787',headers=dict(self.c.headers));self.addCleanup(client.close)
        self.c=client;self.app=app;self.worker=Worker(app.state.store,package_authority_profile=self.path);return grant

    def write_profile(self):self.path.write_text(encode(self.configuration));self.path.chmod(0o600)

    def setup(self):
        r=self.c.get(self.local+'/setup?profile='+self.profile['id']);self.assertEqual(r.status_code,200,r.text);return r.json()['data']

    def permission(self,states=None,status=200):
        setup=self.setup();states=states or {};payload=dict(profile_version=self.profile,basis_version=setup['basis_version'],expected_version=setup['permission']['version'] if setup['permission'] else None,expires_at=(datetime.now(timezone.utc)+timedelta(hours=1)).isoformat(),decisions=[dict(identity=i,state=states.get(tuple(i),'allow')) for i in setup['identities']]);r=self.c.post(self.base+'/audience-package-permissions',json=payload,headers={'Idempotency-Key':str(uuid.uuid4())});self.assertEqual(r.status_code,status,r.text);return r.json().get('data')

    def prepare(self,format='csv',status=202,key=None):
        payload=dict(audience_version=self.audience,profile_snapshot=self.profile,purpose='advertising',destination=None,format=format);r=self.c.post(self.base+'/audience-packages',json=payload,headers={'Idempotency-Key':key or str(uuid.uuid4())});self.assertEqual(r.status_code,status,r.text);return r.json().get('data')

    def result(self,job):
        self.assertTrue(self.worker.run_once());r=self.c.get(self.base+'/jobs/'+job['id']+'/result');self.assertEqual(r.status_code,200,r.text);value=r.json()['data']['data'];r=self.c.get(self.base+'/audience-packages/'+value['package_version']['id']);self.assertEqual(r.status_code,200,r.text);return r.json()['data']

    def test_context_is_inspectable_but_unregistered_generic_source_cannot_export(self):
        ctx=self.context();self.assertEqual(len(ctx['identities']),6);self.assertFalse(ctx['advertising_permission_granted']);self.assertEqual(ctx['profile_version'],self.profile)
        r=self.c.get(self.local+'/setup?profile='+self.profile['id']);self.assertEqual(r.status_code,403,r.text)

    def test_controlled_source_six_consumers_csv_json_and_authenticated_read(self):
        self.install();setup=self.setup();self.assertEqual(len(setup['identities']),6);self.assertEqual(setup['consumer_namespace'],'explicit-fictional-generic-source-single');self.permission()
        first=self.prepare(key='six-source-export');value=self.result(first);self.assertEqual((value['eligible'],value['excluded']),(6,0));self.assertTrue(value['fixture_only']);self.assertEqual(value['identity_fields'],['consumer_id'])
        r=self.c.get(self.base+'/artifacts/'+value['artifact']['version']['id']+'/content');self.assertEqual(r.status_code,200,r.text);self.assertEqual({v['consumer_id'] for v in csv.DictReader(io.StringIO(r.text))},{'SYN-'+str(i) for i in range(6)})
        self.assertEqual(self.prepare(key='six-source-export')['id'],first['id']);second=self.result(self.prepare('json'));r=self.c.get(self.base+'/artifacts/'+second['artifact']['version']['id']+'/content');self.assertEqual(len(r.json()['members']),6)
        self.assertEqual(self.c.get(self.base+'/artifacts/'+value['artifact']['version']['id']+'/content',headers={'Authorization':''}).status_code,401)

    def test_upstream_unknown_or_denied_cannot_be_widened_and_file_revocation_fences_reads(self):
        self.install(states={('SYN-0',):'unknown',('SYN-1',):'deny'});self.permission(status=403);self.permission({('SYN-0',):'unknown',('SYN-1',):'deny'});self.prepare(status=403)
        self.permission({('SYN-0',):'deny',('SYN-1',):'deny'});job=self.prepare(key='before-upstream-revoke');value=self.result(job);self.assertEqual((value['eligible'],value['excluded']),(4,2))
        self.configuration['grants'][0]['active']=False;self.write_profile();self.prepare(status=403,key='before-upstream-revoke');self.assertEqual(self.c.get(self.base+'/artifacts/'+value['artifact']['version']['id']+'/content').status_code,403)

    def test_composite_identities_preserve_tenant_boundary_and_source_fields(self):
        profile=self.generic_profile(composite=True);self.audience=self.rule(profile);self.install(profile);self.permission();value=self.result(self.prepare('json'));self.assertEqual(value['eligible'],6);self.assertEqual(value['identity_fields'],['tenant_id','consumer_id']);self.assertEqual(len({tuple(x['identity']) for x in value['members']}),6)

    def test_csv_formula_identifiers_fail_without_rewriting_json_identity(self):
        profile=self.generic_profile(unsafe=True);self.audience=self.rule(profile);self.install(profile);self.permission();job=self.prepare();self.worker.run_once();r=self.c.get(self.base+'/jobs/'+job['id']);self.assertEqual(r.json()['data']['state'],'failed')
        value=self.result(self.prepare('json'));r=self.c.get(self.base+'/artifacts/'+value['artifact']['version']['id']+'/content');self.assertIn('=1+1',[v['consumer_id'] for v in r.json()['members']])

    def test_source_or_permission_changes_fence_worker_publication_and_old_downloads(self):
        self.install();self.permission();job=self.prepare();calculate=self.worker.packages.calculate
        def withdraw(context,check):
            prepared=calculate(context,check);self.configuration['grants'][0]['active']=False;self.write_profile();return prepared
        with self.app.state.store.connection() as db:before=db.execute("select count(*) from objects where kind='audience_package'").fetchone()[0]
        with patch.object(self.worker.packages,'calculate',side_effect=withdraw):self.worker.run_once()
        self.assertEqual(self.c.get(self.base+'/jobs/'+job['id']).json()['data']['state'],'failed')
        with self.app.state.store.connection() as db:self.assertEqual(db.execute("select count(*) from objects where kind='audience_package'").fetchone()[0],before)
        self.configuration['grants'][0]['active']=True;self.write_profile();self.permission();value=self.result(self.prepare());self.permission({('SYN-0',):'withdrawn'})
        self.assertEqual(self.c.get(self.base+'/artifacts/'+value['artifact']['version']['id']+'/content').status_code,403)

    def test_source_body_metadata_bytes_and_origin_are_rechecked(self):
        self.install();self.permission();value=self.result(self.prepare());path=self.base+'/artifacts/'+value['artifact']['version']['id']+'/content';store=self.app.state.store
        with store.transaction() as db:
            old=db.execute('select body from objects where id=?',(self.profile['id'],)).fetchone()[0];body=json.loads(old);body['records'][0]['cells'][0]['cell']['value']='forged';db.execute('update objects set body=? where id=?',(encode(body),self.profile['id']))
        self.assertEqual(self.c.get(path).status_code,409)
        with store.transaction() as db:
            db.execute('update objects set body=? where id=?',(old,self.profile['id']))
        with store.connection() as db:
            raw=next((node['version'],db.execute('select body,content from objects where id=?',(node['version']['id'],)).fetchone()) for node in self.context()['lineage'] if node['kind']=='artifact' and json.loads(db.execute('select body from objects where id=?',(node['version']['id'],)).fetchone()[0])['media_type']=='text/csv')
        ref,row=raw;original_body,original_content=row
        with store.transaction() as db:db.execute('update objects set content=? where id=?',(original_content+b' ',ref['id']))
        self.assertEqual(self.c.get(path).status_code,409)
        with store.transaction() as db:
            metadata=json.loads(original_body);metadata['media_type']='application/octet-stream';db.execute('update objects set content=?,body=? where id=?',(original_content,encode(metadata),ref['id']))
        self.assertEqual(self.c.get(path).status_code,409)
        with store.transaction() as db:db.execute('update objects set body=? where id=?',(original_body,ref['id']))
        # Revoke the profile's current origin rather than silently changing provenance.
        with store.transaction() as db:db.execute("update origins set origin='revoked' where id=?",(self.profile['id'],))
        self.assertEqual(self.c.get(path).status_code,403)

    def test_missing_or_changed_protected_approval_file_is_not_a_persisted_grant(self):
        self.install();self.permission();value=self.result(self.prepare());path=self.base+'/artifacts/'+value['artifact']['version']['id']+'/content'
        self.configuration['grants'][0]['evidence_ref']='Changed source review';self.write_profile();self.assertEqual(self.c.get(path).status_code,409)
        self.configuration['grants'][0]['evidence_ref']='Fictional six-person source;not real customer consent';self.write_profile();self.path.chmod(0o644);self.assertEqual(self.c.get(path).status_code,503);self.path.chmod(0o600)
        app=create_app(self.f.folder.name);client=TestClient(app,base_url='http://127.0.0.1:8787',headers=dict(self.c.headers));self.addCleanup(client.close);self.assertEqual(client.get(path).status_code,403)

    def test_source_approval_expiry_and_zero_selected_are_explicit(self):
        self.install();self.permission();self.audience=self.rule(self.profile,'not-an-observed-region');value=self.result(self.prepare('json'));self.assertEqual((value['eligible'],value['excluded'],value['condition_unknown']),(0,0,0))
        self.configuration['grants'][0]['expires_at']=(datetime.now(timezone.utc)-timedelta(seconds=1)).isoformat();self.write_profile();self.prepare(status=403)

    def test_cancel_retry_generic_source_and_cached_retry_recheck_permission(self):
        self.install();self.permission();job=self.prepare()
        r=self.c.post(self.base+'/jobs/'+job['id']+':cancel',json=dict(expected_revision=job['revision']),headers={'Idempotency-Key':'generic-cancel'});self.assertEqual(r.status_code,200,r.text)
        old=self.c.get(self.base+'/jobs/'+job['id']).json()['data'];path=self.base+'/jobs/'+job['id']+':retry';payload=dict(expected_revision=old['revision'])
        r=self.c.post(path,json=payload,headers={'Idempotency-Key':'generic-retry'});self.assertEqual(r.status_code,200,r.text);retry=r.json()['data'];self.assertEqual(retry['input_versions'],job['input_versions']);self.result(retry)
        self.permission({('SYN-0',):'withdrawn'})
        for key in ['generic-retry','generic-retry-new']:
            self.assertEqual(self.c.post(path,json=payload,headers={'Idempotency-Key':key}).status_code,409)

    def test_invalid_private_source_json_fails_closed_without_changing_old_basis(self):
        self.install();self.permission();value=self.result(self.prepare());path=self.base+'/artifacts/'+value['artifact']['version']['id']+'/content'
        original=self.path.read_text()
        invalid=['{"profile":"aiec-approved-package-sources-v1","grants":[],"grants":[]}',original.replace('"active":true','"active":NaN'),original.replace('Explicit fictional engineering fixture reviewer','\\ud800')]
        for text in invalid:
            with self.subTest(text=text[:80]):
                self.path.write_text(text);self.assertEqual(self.c.get(path).status_code,503)
        self.path.write_text(original);self.assertEqual(self.c.get(path).status_code,200)

    def test_csv_control_prefix_is_rejected_and_json_keeps_exact_identity(self):
        profile=self.generic_profile(unsafe='control');self.audience=self.rule(profile);self.install(profile);self.permission();job=self.prepare();self.worker.run_once();self.assertEqual(self.c.get(self.base+'/jobs/'+job['id']).json()['data']['state'],'failed')
        value=self.result(self.prepare('json'));r=self.c.get(self.base+'/artifacts/'+value['artifact']['version']['id']+'/content');self.assertIn('\x01=1+1',[v['consumer_id'] for v in r.json()['members']])
