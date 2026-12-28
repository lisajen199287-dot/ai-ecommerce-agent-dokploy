"""Original monitor command, version isolation, recovery and configuration-only effects."""
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from uuid import uuid4
from fastapi.testclient import TestClient
from aiec.api import create_app
from aiec.store import Failure


class CompetitorMonitorTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name)
        self.app=create_app(self.root/'data');self.store=self.app.state.store
        self.client=TestClient(self.app,base_url='http://127.0.0.1:8787',headers={'X-AIEC-Local':'1'})
        session=self.client.post('/local/session').json();self.client.headers['Authorization']='Bearer '+session['token']
        self.w,self.other=[v['id'] for v in session['workspaces']]
        self.identifier=str(uuid4());self.local='/local/workspaces/'+self.w+'/competitor-monitors';self.base='/v1/workspaces/'+self.w+'/competitor-monitors'
        self.payload=dict(target_url='https://fixture.example/products/0001?variant=900719925474099312345',external_store=None,metrics=['price','sales','rank'],
            schedule=dict(frequency='daily',time_zone='Asia/Shanghai',local_time='09:00'),enabled=False,expected_version=None)

    def tearDown(self):self.client.close();self.temp.cleanup()
    def save(self,payload=None,status=200,key=None,identifier=None,base=None):
        response=self.client.put((base or self.base)+'/'+(identifier or self.identifier),json=payload or self.payload,headers={'Idempotency-Key':key or str(uuid4())})
        self.assertEqual(response.status_code,status,response.text);return response.json().get('data',response.json())
    def current(self):
        response=self.client.get(self.local+'/'+self.identifier);self.assertEqual(response.status_code,200,response.text);return response.json()['data']
    def counts(self):
        with self.store.connection() as db:return {name:db.execute('SELECT count(*) FROM '+name).fetchone()[0] for name in ['objects','competitor_monitor_heads','jobs','source_observations']}

    def test_native_url_and_store_targets_preserve_ids_metrics_schedule_and_no_collection(self):
        with patch('socket.getaddrinfo',side_effect=AssertionError('Configuration must not resolve or fetch')):
            result=self.save();value=self.current();ref=result['data']['configuration_version'];self.assertEqual(value['configuration']['version'],ref)
        c=value['configuration'];self.assertEqual(c['target_url'],self.payload['target_url']);self.assertFalse(c['enabled']);self.assertEqual(c['metrics'],['price','sales','rank'])
        self.assertEqual(c['schedule'],self.payload['schedule']);self.assertEqual(len(c['metric_definitions']),3)
        self.assertEqual(value['collection_runtime'],'requires_explicit_activation');self.assertFalse(value['collection_authorization_granted']);self.assertFalse(c['collection_authorization_granted'])
        self.app.state.competitor_monitors.contracts.definition('common.schema.json','VersionRef',c['usage_policy_ref'])
        external=dict(platform='shopify',account_id='fixture.example',resource_type='shop',external_id='000100000000000000012345')
        second=dict(self.payload,target_url=None,external_store=external,schedule=dict(frequency='weekly',time_zone='America/New_York',local_time='01:30',weekdays=[1,7]),enabled=True)
        self.save(second,identifier=str(uuid4()));items=self.client.get(self.local).json()['data']['items'];stored=next(x['configuration'] for x in items if x['configuration']['external_store'])
        self.assertEqual(stored['external_store'],external);self.assertEqual(stored['schedule'],second['schedule']);self.assertEqual(self.counts()['jobs'],0);self.assertEqual(self.counts()['source_observations'],0)

    def test_cas_enable_disable_and_immutable_history(self):
        first=self.save()['data']['configuration_version'];old=self.current()['configuration']
        second=self.save(dict(self.payload,expected_version=first,enabled=True))['data']['configuration_version'];self.assertEqual(second['revision'],2)
        self.save(dict(self.payload,expected_version=first,metrics=['reviews']),409)
        fixed=self.client.get(self.local+'/versions/'+first['id']).json()['data'];self.assertEqual(fixed['configuration'],old);self.assertFalse(fixed['is_current']);self.assertEqual(fixed['current_version'],second)
        third=self.save(dict(self.payload,expected_version=second))['data']['configuration_version'];self.assertEqual(third['revision'],3);self.assertFalse(self.current()['configuration']['enabled'])
        history=self.client.get(self.local+'/'+self.identifier+'/history').json()['data']['items'];self.assertEqual([v['configuration']['version']['revision'] for v in history],[3,2,1])

    def test_original_idempotency_replay_never_overwrites_newer_version(self):
        first=self.save(key='original');ref=first['data']['configuration_version'];second=self.save(dict(self.payload,expected_version=ref,enabled=True))
        self.assertEqual(self.save(key='original'),first);self.assertEqual(self.current()['configuration']['version'],second['data']['configuration_version'])
        self.save(dict(self.payload,enabled=True),409,key='original')

    def test_noop_save_keeps_version_and_stale_version_still_conflicts(self):
        ref=self.save()['data']['configuration_version'];count=self.counts();again=self.save(dict(self.payload,expected_version=ref))
        self.assertEqual(again['data']['configuration_version'],ref);self.assertEqual(self.counts(),count)
        self.save(self.payload,409)

    def test_invalid_target_metrics_boolean_and_store_scope_leave_no_objects(self):
        external=dict(platform='http',account_id='fixture',resource_type='store',external_id='0001');before=self.counts()
        for changes in [dict(target_url=None),dict(external_store=external),dict(target_url='file:///etc/passwd'),dict(target_url='https://name:password@fixture.example/'),
                dict(target_url='https://fixture.example:invalid/'),dict(metrics=[]),dict(metrics=['price','price']),dict(metrics=['unsupported']),dict(enabled='true'),
                dict(target_url=None,external_store=dict(external,resource_type='message')),dict(target_url=None,external_store=dict(external,account_id=' '))]:
            self.save(dict(self.payload,**changes),422);self.assertEqual(self.counts(),before)

    def test_schedule_rejects_ambiguous_or_ignored_fields_and_unknown_zones(self):
        before=self.counts()
        for schedule in [dict(frequency='daily',time_zone='Missing/Zone',local_time='09:00'),dict(frequency='daily',time_zone='UTC'),
                dict(frequency='weekly',time_zone='UTC',local_time='09:00',weekdays=[]),dict(frequency='weekly',time_zone='UTC',local_time='09:00',weekdays=[1,1]),
                dict(frequency='hourly',time_zone='UTC',local_time='10:15'),dict(frequency='manual',time_zone='UTC',local_time='09:00'),
                dict(frequency='daily',time_zone='UTC',local_time='09:00',weekdays=[1])]:
            self.save(dict(self.payload,schedule=schedule),422);self.assertEqual(self.counts(),before)
        self.save(dict(self.payload,schedule=dict(frequency='hourly',time_zone='UTC',local_time='00:15')))

    def test_workspace_read_and_fixed_version_isolation(self):
        ref=self.save()['data']['configuration_version'];other=self.local.replace(self.w,self.other)
        self.assertEqual(self.client.get(other+'/'+self.identifier).status_code,404);self.assertEqual(self.client.get(other+'/versions/'+ref['id']).status_code,404)
        self.assertEqual(self.client.get(other).json()['data']['items'],[])

    def test_write_revocation_blocks_cached_command_and_read_role_remains_explicit(self):
        self.save(key='fixed')
        with self.store.transaction() as db:db.execute("UPDATE policy_permissions SET active=0 WHERE workspace=? AND capability='policy.prepare'",(self.w,))
        self.save(status=403,key='fixed');self.assertFalse(self.client.get(self.local+'/setup').json()['data']['can_write']);self.current()
        with self.store.transaction() as db:db.execute("UPDATE policy_permissions SET active=0 WHERE workspace=? AND capability='policy.read'",(self.w,))
        self.assertEqual(self.client.get(self.local).status_code,403)

    def test_source_revocation_and_body_tampering_hide_history_and_cache(self):
        ref=self.save(key='fixed')['data']['configuration_version']
        with self.store.transaction() as db:db.execute('UPDATE origins SET origin=? WHERE id=?',('production_api',ref['id']))
        self.save(status=403,key='fixed');self.assertEqual(self.client.get(self.local+'/versions/'+ref['id']).status_code,403)
        with self.store.transaction() as db:
            db.execute('UPDATE origins SET origin=? WHERE id=?',('first_party',ref['id']));body=json.loads(db.execute('SELECT body FROM objects WHERE id=?',(ref['id'],)).fetchone()[0]);body['enabled']=True;db.execute('UPDATE objects SET body=? WHERE id=?',(json.dumps(body),ref['id']))
        self.assertEqual(self.client.get(self.local+'/'+self.identifier).status_code,409)

    def test_stable_pagination_and_filter_change_or_revocation(self):
        ids=[]
        for _ in range(3):
            i=str(uuid4());ids.append(i);self.save(identifier=i)
        page=self.client.get(self.local+'?limit=1').json()['data'];seen=[page['items'][0]['configuration']['monitor_id']]
        newer=str(uuid4());self.save(identifier=newer);cursor=page['page']['next_cursor'];self.assertIsNotNone(cursor)
        self.assertEqual(self.client.get(self.local+'?limit=2&cursor='+cursor).status_code,409)
        while cursor:
            page=self.client.get(self.local+'?limit=1&cursor='+cursor).json()['data'];seen.extend(v['configuration']['monitor_id'] for v in page['items']);cursor=page['page']['next_cursor']
        self.assertEqual(set(seen),set(ids));self.assertNotIn(newer,seen)

    def test_concurrent_writers_have_one_winner_and_failure_rolls_back_inserted_version(self):
        ref=self.save()['data']['configuration_version'];payload=dict(self.payload,expected_version=ref,enabled=True)
        def update(_):
            with self.store.transaction() as db:return self.app.state.competitor_monitors.save(db,self.store.context(db)['actor'],self.w,self.identifier,payload)
        with ThreadPoolExecutor(max_workers=2) as pool:
            futures=[pool.submit(update,i) for i in range(2)];results=[]
            for f in futures:
                try:results.append(f.result())
                except Failure as e:self.assertEqual(e.status,409)
        self.assertEqual(len(results),1);before=self.counts();original=self.app.state.competitor_monitors.contracts.definition
        def fail_result(file,name,value):
            if name=='configureCompetitorMonitorResult':raise Failure(413,'Explicit failure after configuration insert')
            return original(file,name,value)
        with patch.object(self.app.state.competitor_monitors.contracts,'definition',side_effect=fail_result):
            self.save(identifier=str(uuid4()),status=413)
        self.assertEqual(self.counts(),before)

    def test_restart_preserves_configurations_history_and_revoked_roles(self):
        self.save();before=self.current()
        with self.store.transaction() as db:db.execute("UPDATE policy_permissions SET active=0 WHERE workspace=? AND capability='policy.prepare'",(self.w,))
        restored=create_app(self.root/'data')
        with TestClient(restored,base_url='http://127.0.0.1:8787',headers=dict(self.client.headers)) as client:
            self.assertEqual(client.get(self.local+'/'+self.identifier).json()['data'],before);self.assertFalse(client.get(self.local+'/setup').json()['data']['can_write'])

    def test_capacity_rejects_new_items_without_deleting_versions_and_allows_noop(self):
        ref=self.save()['data']['configuration_version'];before=self.counts()
        with patch('aiec.competitor_monitors.MAX_MONITORS',1):self.save(identifier=str(uuid4()),status=413)
        self.assertEqual(self.counts(),before)
        with patch('aiec.competitor_monitors.MAX_VERSIONS',1):
            self.assertEqual(self.save(dict(self.payload,expected_version=ref))['data']['configuration_version'],ref)
            self.save(dict(self.payload,expected_version=ref,enabled=True),413)
        self.assertEqual(self.counts(),before);self.assertEqual(self.current()['configuration']['version'],ref)
