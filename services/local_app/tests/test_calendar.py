import tempfile
import unittest
import uuid
import json
from datetime import date,timedelta
from unittest.mock import patch
from fastapi.testclient import TestClient
from aiec.api import create_app
from aiec.event_calendar import Calendar
from aiec.contracts import Contracts
from aiec.store import Failure,encode


class CalendarTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.app = create_app(self.folder.name)
        self.client = TestClient(self.app, base_url='http://127.0.0.1:8787', headers={'X-AIEC-Local':'1'})
        session = self.client.post('/local/session').json()
        self.client.headers['Authorization'] = 'Bearer ' + session['token']
        self.workspace, self.other = [w['id'] for w in session['workspaces']]
        self.base = '/v1/workspaces/' + self.workspace
        self.local = '/local/workspaces/' + self.workspace + '/calendar'

    def tearDown(self):
        self.client.close()
        self.folder.cleanup()

    def test_current_calendar_has_an_immutable_version_and_publicly_attributed_builtins(self):
        response = self.client.get(self.local)
        self.assertEqual(response.status_code,200,response.text)
        value = response.json()['data']
        self.assertTrue(value['evaluation_only'])
        self.assertTrue(value['entries'])
        self.assertTrue(all(e['event']['origin']=='built_in' and e['source']['url'].startswith('https://') for e in value['entries']))
        self.assertTrue(all(e['known_at']==value['created_at'] for e in value['entries']))

    def current(self):
        r=self.client.get(self.local);self.assertEqual(r.status_code,200,r.text);return r.json()['data']

    def payload(self,**changes):
        return dict(name='Explicit fictional test event',start='2026-11-01T00:00:00+08:00',end='2026-11-03T00:00:00+08:00',time_zone='Asia/Shanghai',market='LOCAL-TEST',expected_version=None,**changes)

    def save(self,payload=None,identifier=None,status=200,key=None):
        identifier=identifier or str(uuid.uuid4());r=self.client.put(self.base+'/events/'+identifier+'/versions',json=payload or self.payload(),headers={'Idempotency-Key':key or str(uuid.uuid4())})
        self.assertEqual(r.status_code,status,r.text)
        return identifier,r.json().get('data',r.json())

    def toggle(self,entry,enabled,status=200):
        r=self.client.post(self.local+'/events/'+entry['event_id']+':set-enabled',json=dict(expected_version=entry['event']['version'],enabled=enabled),headers={'Idempotency-Key':str(uuid.uuid4())});self.assertEqual(r.status_code,status,r.text);return r.json().get('data',r.json())

    def test_save_update_old_calendar_and_event_versions_are_preserved_and_idempotent(self):
        before=self.current();identifier=str(uuid.uuid4());payload=self.payload();_,first=self.save(payload,identifier,key='calendar-initial-save');ref=first['data']['event']['version']
        self.assertEqual(self.save(payload,identifier,key='calendar-initial-save')[1],first)
        middle=self.current();changed=dict(payload,name='Changed fictional event',expected_version=ref)
        _,second=self.save(changed,identifier);self.assertNotEqual(ref,second['data']['event']['version']);self.assertEqual(len(self.current()['entries']),len(before['entries'])+1)
        historical=self.client.get(self.local+'/versions/'+middle['version']['id']).json()['data'];self.assertEqual(historical,middle)
        self.save(changed,identifier,status=409)
        self.save(dict(payload,name='Different retry'),identifier,key='calendar-initial-save',status=409)
        restored=TestClient(create_app(self.folder.name),base_url='http://127.0.0.1:8787',headers=dict(self.client.headers));self.assertEqual(restored.get(self.local+'/versions/'+middle['version']['id']).json()['data'],middle);restored.close()

    def test_builtin_edit_is_forbidden_and_toggle_produces_a_new_event_and_calendar_version(self):
        before=self.current();entry=before['entries'][0];event=entry['event']
        payload={k:event[k] for k in ['name','start','end','time_zone','market']};payload['expected_version']=event['version']
        self.save(payload,entry['event_id'],status=403)
        changed=self.toggle(entry,False);new=next(e for e in changed['entries'] if e['event_id']==entry['event_id'])
        self.assertFalse(new['enabled']);self.assertNotEqual(new['event']['version'],event['version']);self.assertEqual(new['event']['name'],event['name'])
        self.toggle(entry,True,status=409)
        payload['expected_version']=None;_,copy=self.save(payload);self.assertEqual(copy['data']['event']['origin'],'custom')
        self.assertEqual(self.client.get(self.local+'/versions/'+before['version']['id']).json()['data'],before)

    def test_timezones_offsets_gaps_and_folds_are_checked_on_the_server(self):
        invalid=[dict(time_zone='Invalid/Zone'),dict(start='2026-11-01T00:00:00'),dict(start='2026-11-01T00:00:00+00:00'),dict(end='2026-10-01T00:00:00+08:00'),dict(start='2026-03-08T02:30:00-05:00',end='2026-03-08T04:30:00-04:00',time_zone='America/New_York'),dict(start='2026-11-01T01:30:00-06:00',end='2026-11-01T02:30:00-05:00',time_zone='America/New_York')]
        for changes in invalid:
            p=self.payload();p.update(changes);self.save(p,status=422)
        p=self.payload();p.update(start='2026-11-01T01:30:00-04:00',end='2026-11-01T01:30:00-05:00',time_zone='America/New_York');self.save(p)

    def test_copy_retains_original_fixed_source_without_claiming_edits_are_official(self):
        entry=self.current()['entries'][0];identifier=str(uuid.uuid4());payload=dict(source_event_version=entry['event']['version'],event=self.payload())
        r=self.client.post(self.local+'/events/'+identifier+':copy',json=payload,headers={'Idempotency-Key':'calendar-attributed-copy'});self.assertEqual(r.status_code,200,r.text)
        new=next(e for e in self.current()['entries'] if e['event_id']==identifier)
        self.assertEqual(new['source']['parent_event_version'],entry['event']['version']);self.assertEqual(new['source']['kind'],'local_test_copy');self.assertEqual(new['event']['origin'],'custom')
        payload['source_event_version']=self.client.get(self.local.replace(self.workspace,self.other)).json()['data']['entries'][0]['event']['version']
        r=self.client.post(self.local+'/events/'+str(uuid.uuid4())+':copy',json=payload,headers={'Idempotency-Key':'calendar-cross-space-copy'});self.assertEqual(r.status_code,404)

    def test_scope_and_server_recorded_known_time_cannot_be_forged(self):
        p=self.payload();p['known_at']='2011-01-01T00:00:00Z';self.save(p,status=422)
        p=self.payload();p['origin']='built_in';self.save(p,status=422)
        self.save(key='short',status=422)
        entry=self.current()['entries'][0];p=self.payload();p['expected_version']=entry['event']['version'];other=self.local.replace(self.workspace,self.other)
        r=self.client.post(other+'/events/'+entry['event_id']+':set-enabled',json=dict(expected_version=entry['event']['version'],enabled=False),headers={'Idempotency-Key':str(uuid.uuid4())});self.assertEqual(r.status_code,409)
        historical=self.current()['version']['id'];self.assertEqual(self.client.get(other+'/versions/'+historical).status_code,404)
        with self.app.state.store.transaction() as db:db.execute('UPDATE members SET active=0 WHERE workspace=?',(self.workspace,))
        self.assertEqual(self.client.get(self.local).status_code,404)

    def test_feature_input_uses_fixed_versions_overlap_and_only_events_known_by_the_cutoff(self):
        with patch('aiec.event_calendar.now',return_value='2011-09-01T00:00:00+00:00'):
            # Separate isolated store avoids moving the real current clock backwards.
            folder=tempfile.TemporaryDirectory();app=create_app(folder.name);store=app.state.store;cal=Calendar(store,Contracts(),clock=lambda:'2011-09-02T00:00:00+00:00')
            with store.transaction() as db:
                w=store.context(db)['workspaces'][0]['id'];p=self.payload();p.update(start='2011-10-01T23:30:00+00:00',end='2011-10-03T00:00:00+00:00',time_zone='UTC',market='offline_public_date_index')
                event,snapshot=cal.save(db,w,str(uuid.uuid4()),p)
            with store.connection() as db:
                result=cal.model_input(db,w,snapshot['version'],['2011-10-01','2011-10-02','2011-10-03'],['2011-10-04'],'2011-10-04T00:00:00+00:00','offline_public_date_index')
                self.assertTrue(result['feature']['enabled']);self.assertEqual(result['feature']['active_dates'],['2011-10-01','2011-10-02']);self.assertEqual(result['feature']['training_active_days'],2)
                self.assertEqual(next(e for e in result['entries'] if e['event_version']==event['version'])['disposition'],'eligible')
            folder.cleanup()

    def test_late_entries_do_not_enter_historical_training_or_become_a_perfect_zero_effect(self):
        p=self.payload();p.update(start='2011-10-01T00:00:00+00:00',end='2011-10-03T00:00:00+00:00',time_zone='UTC',market='offline_public_date_index');identifier,value=self.save(p)
        with self.app.state.store.connection() as db:
            c=Calendar(self.app.state.store,Contracts());snapshot=c.current(db,self.workspace);result=c.model_input(db,self.workspace,snapshot['version'],['2011-10-01','2011-10-02','2011-10-03'],['2011-10-04'],'2011-10-04T00:00:00+00:00','offline_public_date_index')
        self.assertFalse(result['feature']['enabled']);self.assertEqual(result['feature']['reason'],'insufficient_historical_variation');self.assertEqual(next(e for e in result['entries'] if e['event_id']==identifier)['disposition'],'known_after_cutoff')

    def test_inflight_forecast_does_not_publish_after_calendar_head_changes(self):
        from aiec.worker import Worker
        from test_forecast import FixtureRunner
        self.app=create_app(self.folder.name,forecast_python='configured-test-runtime');self.client.close();self.client=TestClient(self.app,base_url='http://127.0.0.1:8787',headers={'X-AIEC-Local':'1'});s=self.client.post('/local/session').json();self.client.headers['Authorization']='Bearer '+s['token']
        payload=self.client.get(self.local.replace('/calendar','/forecast/setup')).json()['data']['input']
        r=self.client.post(self.base+'/forecasts',json=payload,headers={'Idempotency-Key':'calendar-changing-forecast'});self.assertEqual(r.status_code,202,r.text);job=r.json()['data']
        Worker(self.app.state.store,forecast_runner=FixtureRunner(lambda:self.save())).run_once()
        r=self.client.get(self.base+'/jobs/'+job['id']);self.assertEqual(r.json()['data']['state'],'failed')
        self.assertEqual(r.json()['data']['problems'][0]['code'],'source_stale')

    def test_history_pagination_is_a_fixed_collection(self):
        for _ in range(21):self.save()
        first=self.client.get(self.local+'/versions').json()['data'];self.assertEqual(len(first['items']),20)
        self.save();tail=self.client.get(self.local+'/versions?cursor='+first['page']['next_cursor']).json()['data'];self.assertEqual(len(tail['items']),2)
        self.assertEqual(self.client.get(self.local+'/versions?cursor=x&cursor=y').status_code,422)

    def test_parallel_updates_of_one_event_have_only_one_winner(self):
        import concurrent.futures
        identifier,value=self.save();version=value['data']['event']['version']
        def update(name):
            p=self.payload();p.update(name=name,expected_version=version)
            return self.client.put(self.base+'/events/'+identifier+'/versions',json=p,headers={'Idempotency-Key':str(uuid.uuid4())}).status_code
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:codes=list(pool.map(update,['Parallel A','Parallel B']))
        self.assertEqual(sorted(codes),[200,409]);self.assertEqual(len(self.current()['entries']),6)

    def test_calendar_training_permission_is_checked_separately_from_analytics(self):
        from aiec.forecast import Forecast
        with self.app.state.store.transaction() as db:
            original=Calendar(self.app.state.store,Contracts()).current(db,self.workspace)
            body={k:v for k,v in original.items() if k!='version'};body['permission']=dict(scope='local_test_only',purposes=['analytics'])
            restricted=self.app.state.store.put(db,self.workspace,'event_calendar',body)
            db.execute('UPDATE settings SET value=? WHERE key=?',(encode(restricted['version']),'calendar_head:'+self.workspace))
            forecast=Forecast(self.app.state.store,Contracts());payload=forecast.setup(db,self.workspace)['input']
            with self.assertRaises(Failure) as caught:forecast.prepare(db,self.workspace,payload)
            self.assertEqual(caught.exception.status,403)


if __name__ == '__main__':
    unittest.main()
