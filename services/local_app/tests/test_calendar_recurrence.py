"""Independent civil-date oracles through the public save API and model consumer."""
import tempfile
import unittest
import uuid
from fastapi.testclient import TestClient
from aiec.api import create_app
from aiec.contracts import Contracts
from aiec.event_calendar import Calendar


def rule(**changes):
    return dict(frequency='monthly',interval=1,count=3,invalid_date='skip',gap='error',fold='earlier',exclude_dates=[])|changes


class CalendarRecurrenceTests(unittest.TestCase):
    def setUp(self):
        self.folder=tempfile.TemporaryDirectory();self.app=create_app(self.folder.name)
        self.client=TestClient(self.app,base_url='http://127.0.0.1:8787',headers={'X-AIEC-Local':'1'})
        session=self.client.post('/local/session').json();self.client.headers['Authorization']='Bearer '+session['token']
        self.workspace=session['workspaces'][0]['id'];self.other=session['workspaces'][1]['id']
        self.local='/local/workspaces/'+self.workspace+'/calendar';self.base='/v1/workspaces/'+self.workspace

    def tearDown(self):
        self.client.close();self.folder.cleanup()

    def payload(self,**changes):
        return dict(name='Explicit fictional month-end review',start='2027-01-31T09:00:00+08:00',end='2027-01-31T10:00:00+08:00',time_zone='Asia/Shanghai',market='LOCAL-TEST',expected_version=None,recurrence=rule())|changes

    def save(self,payload,identifier=None,key=None,status=200):
        identifier=identifier or str(uuid.uuid4());response=self.client.put(self.base+'/events/'+identifier+'/versions',json=payload,headers={'Idempotency-Key':key or str(uuid.uuid4())})
        self.assertEqual(response.status_code,status,response.text)
        return identifier,response.json()['data']['data']['event'] if status==200 else response.json()

    def preview(self,identifier,calendar=None,status=200):
        response=self.client.get(self.local+'/events/'+identifier+'/occurrences',params={'calendar_version':calendar} if calendar else {})
        self.assertEqual(response.status_code,status,response.text)
        return response.json().get('data',response.json())

    def test_month_end_skip_is_saved_and_previewed_as_fixed_occurrences(self):
        identifier,event=self.save(self.payload())
        value=self.preview(identifier)
        self.assertEqual([r['nominal_date'] for r in value['occurrences']],['2027-01-31','2027-03-31','2027-05-31'])
        self.assertEqual(value['occurrence_set_version'],event['occurrence_set_version'])

    def test_fixed_event_preview_preserves_existing_builtin_dates(self):
        calendar=self.client.get(self.local).json()['data'];entry=calendar['entries'][0]
        value=self.preview(entry['event_id'])
        self.assertEqual(value['occurrences'][0]['start'],entry['event']['start'])
        self.assertIsNone(value['occurrence_set_version'])

    def test_month_end_clamp_and_leap_year_do_not_drift(self):
        cases=[('2027-01-31',rule(invalid_date='clamp'),['2027-01-31','2027-02-28','2027-03-31']),
               ('2024-02-29',rule(frequency='yearly'),['2024-02-29','2028-02-29','2032-02-29']),
               ('2024-02-29',rule(frequency='yearly',invalid_date='clamp'),['2024-02-29','2025-02-28','2026-02-28'])]
        for day,recurrence,expected in cases:
            identifier,_=self.save(self.payload(start=day+'T09:00:00+08:00',end=day+'T10:00:00+08:00',recurrence=recurrence))
            self.assertEqual([o['nominal_date'] for o in self.preview(identifier)['occurrences']],expected)

    def test_weekly_multiple_days_interval_and_exclusion_count(self):
        identifier,_=self.save(self.payload(start='2026-11-02T09:00:00+08:00',end='2026-11-02T10:00:00+08:00',recurrence=rule(frequency='weekly',interval=2,count=4,weekdays=[0,2],exclude_dates=['2026-11-04'])))
        value=self.preview(identifier)
        self.assertEqual([o['nominal_date'] for o in value['occurrences']],['2026-11-02','2026-11-16','2026-11-18'])
        self.assertEqual(value['summary'],dict(valid_before_exclusions=4,excluded=1,skipped_invalid=0,stored=3))

    def test_nth_weekday_and_until_are_inclusive_and_bounded(self):
        recurrence=rule(frequency='yearly',month_weekday=dict(weekday=3,ordinal=4));recurrence.pop('count');recurrence['until_date']='2027-11-25'
        identifier,_=self.save(self.payload(start='2026-11-26T00:00:00-05:00',end='2026-11-27T00:00:00-05:00',time_zone='America/New_York',recurrence=recurrence))
        self.assertEqual([o['nominal_date'] for o in self.preview(identifier)['occurrences']],['2026-11-26','2027-11-25'])

    def test_dst_gap_policies_and_ambiguous_time_offsets(self):
        p=self.payload(start='2027-03-13T02:30:00-05:00',end='2027-03-13T03:30:00-05:00',time_zone='America/New_York',recurrence=rule(frequency='daily',gap='skip'))
        identifier,_=self.save(p);self.assertEqual([o['nominal_date'] for o in self.preview(identifier)['occurrences']],['2027-03-13','2027-03-15','2027-03-16'])
        p['recurrence']['gap']='shift_forward';identifier,_=self.save(p);value=self.preview(identifier)['occurrences'][1]
        self.assertEqual((value['start'],value['end']),('2027-03-14T03:30:00-04:00','2027-03-14T04:30:00-04:00'))
        p['recurrence']['gap']='error';self.save(p,status=422)
        for fold,offset in [('earlier','-04:00'),('later','-05:00')]:
            identifier,_=self.save(self.payload(start='2026-10-31T01:30:00-04:00',end='2026-10-31T02:30:00-04:00',time_zone='America/New_York',recurrence=rule(frequency='daily',fold=fold)))
            self.assertEqual(self.preview(identifier)['occurrences'][1]['start'],'2026-11-01T01:30:00'+offset)

    def test_omission_retains_rule_null_removes_toggle_reuses_and_history_survives_restart(self):
        p=self.payload();identifier,event=self.save(p,key='recurrence-original-key');before=self.client.get(self.local).json()['data']
        self.assertEqual(self.save(p,identifier,key='recurrence-original-key')[1],event)
        toggle=self.client.post(self.local+'/events/'+identifier+':set-enabled',json=dict(expected_version=event['version'],enabled=False),headers={'Idempotency-Key':str(uuid.uuid4())});self.assertEqual(toggle.status_code,200,toggle.text)
        changed=next(e for e in toggle.json()['data']['entries'] if e['event_id']==identifier)['event'];self.assertEqual(changed['occurrence_set_version'],event['occurrence_set_version'])
        edit=dict(p,expected_version=changed['version'],name='Renamed');edit.pop('recurrence');_,updated=self.save(edit,identifier);self.assertEqual(updated['recurrence'],p['recurrence'])
        edit.update(expected_version=updated['version'],recurrence=None);_,single=self.save(edit,identifier);self.assertNotIn('recurrence',single)
        historical=self.preview(identifier,before['version']['id']);self.assertEqual(len(historical['occurrences']),3)
        restored=TestClient(create_app(self.folder.name),base_url='http://127.0.0.1:8787',headers=dict(self.client.headers));response=restored.get(self.local+'/events/'+identifier+'/occurrences',params={'calendar_version':before['version']['id']});self.assertEqual(response.json()['data'],historical);restored.close()
        self.save(edit,identifier,status=409)

    def test_rejected_rules_are_atomic_and_query_scope_is_checked(self):
        before=self.client.get(self.local).json()['data'];store=self.app.state.store
        with store.connection() as db:count=db.execute('SELECT count(*) FROM objects').fetchone()[0]
        invalid=[rule(count=1001),rule(weekdays=[1]),rule(count=2,until_date='2027-04-01'),rule(exclude_dates=['2027-02-30']),rule(interval=0),rule(month_weekday=dict(weekday=0,ordinal=1))]
        for recurrence in invalid:self.save(self.payload(recurrence=recurrence),status=422)
        long=rule(frequency='daily');long.pop('count');long['until_date']='2031-01-31';self.save(self.payload(recurrence=long),status=413)
        self.assertEqual(self.client.get(self.local).json()['data'],before)
        with store.connection() as db:self.assertEqual(db.execute('SELECT count(*) FROM objects').fetchone()[0],count)
        identifier,_=self.save(self.payload());self.assertEqual(self.client.get(self.local+'/events/'+identifier+'/occurrences?calendar_version=x&calendar_version=y').status_code,422)
        self.assertEqual(self.client.get(self.local.replace(self.workspace,self.other)+'/events/'+identifier+'/occurrences').status_code,404)

    def test_model_input_uses_occurrences_and_never_invents_earlier_knowledge(self):
        identifier,event=self.save(self.payload());store=self.app.state.store;calendar=Calendar(store,Contracts())
        with store.connection() as db:
            snapshot=calendar.current(db,self.workspace)
            dates=['2027-01-30','2027-01-31','2027-02-28','2027-03-31']
            result=calendar.model_input(db,self.workspace,snapshot['version'],dates,['2027-05-31'],'2027-01-01T00:00:00Z','LOCAL-TEST')
            self.assertEqual(result['feature']['active_dates'],['2027-01-31','2027-03-31','2027-05-31'])
            entry=next(e for e in result['entries'] if e['event_id']==identifier);self.assertEqual(entry['occurrence_set_version'],event['occurrence_set_version'])
            earlier=calendar.model_input(db,self.workspace,snapshot['version'],dates,[],'2000-01-01T00:00:00Z','LOCAL-TEST')
            self.assertEqual(next(e for e in earlier['entries'] if e['event_id']==identifier)['disposition'],'known_after_cutoff');self.assertEqual(earlier['feature']['active_dates'],[])

    def test_withdrawn_occurrence_set_blocks_preview_history_model_and_cached_save(self):
        p=self.payload();identifier,event=self.save(p,key='recurrence-source-cache');snapshot=self.client.get(self.local).json()['data']
        with self.app.state.store.transaction() as db:db.execute('UPDATE origins SET origin=? WHERE id=?',('unverified_upload',event['occurrence_set_version']['id']))
        self.preview(identifier,status=409);self.assertEqual(self.client.get(self.local+'/versions/'+snapshot['version']['id']).status_code,409)
        self.save(p,identifier,key='recurrence-source-cache',status=409)
        with self.app.state.store.connection() as db:
            from aiec.store import Failure
            with self.assertRaises(Failure):Calendar(self.app.state.store,Contracts()).model_input(db,self.workspace,snapshot['version'],['2027-01-31'],[],'2027-01-01T00:00:00Z','LOCAL-TEST')

    def test_copy_inherits_rule_into_a_new_fixed_set_and_null_copies_only_anchor(self):
        identifier,event=self.save(self.payload());first=self.preview(identifier)
        for remove in [False,True]:
            draft=self.payload();draft.pop('recurrence')
            if remove:draft['recurrence']=None
            new_id=str(uuid.uuid4());response=self.client.post(self.local+'/events/'+new_id+':copy',json=dict(source_event_version=event['version'],event=draft),headers={'Idempotency-Key':str(uuid.uuid4())});self.assertEqual(response.status_code,200,response.text)
            value=self.preview(new_id);self.assertEqual(len(value['occurrences']),1 if remove else 3)
            if not remove:self.assertNotEqual(value['occurrence_set_version'],first['occurrence_set_version'])

    def test_empty_excluded_series_and_overflow_have_explicit_outcomes(self):
        identifier,_=self.save(self.payload(recurrence=rule(count=1,exclude_dates=['2027-01-31'])))
        value=self.preview(identifier);self.assertEqual(value['occurrences'],[]);self.assertEqual(value['summary']['excluded'],1)
        self.save(self.payload(start='9998-01-31T09:00:00+08:00',end='9998-01-31T10:00:00+08:00',recurrence=rule(frequency='yearly')),status=422)

    def test_forecast_result_and_artifact_recheck_fixed_occurrence_sources(self):
        from aiec.worker import Worker
        from test_forecast import FixtureRunner
        self.client.close();self.app=create_app(self.folder.name,forecast_python='explicit-unit-double');self.client=TestClient(self.app,base_url='http://127.0.0.1:8787',headers={'X-AIEC-Local':'1'})
        session=self.client.post('/local/session').json();self.client.headers['Authorization']='Bearer '+session['token']
        _,event=self.save(self.payload());payload=self.client.get('/local/workspaces/'+self.workspace+'/forecast/setup').json()['data']['input']
        response=self.client.post(self.base+'/forecasts',json=payload,headers={'Idempotency-Key':'recurrence-unit-forecast'});self.assertEqual(response.status_code,202,response.text);job=response.json()['data']
        Worker(self.app.state.store,forecast_runner=FixtureRunner()).run_once()
        result=self.client.get(self.base+'/jobs/'+job['id']+'/result');self.assertEqual(result.status_code,200,result.text)
        with self.app.state.store.connection() as db:artifact=db.execute("SELECT id FROM objects WHERE workspace=? AND kind='artifact' AND json_extract(body,'$.media_type')='application/json' ORDER BY rowid DESC LIMIT 1",(self.workspace,)).fetchone()[0]
        self.assertEqual(self.client.get(self.base+'/artifacts/'+artifact).status_code,200)
        with self.app.state.store.transaction() as db:db.execute('UPDATE origins SET origin=? WHERE id=?',('unverified_upload',event['occurrence_set_version']['id']))
        for path in [self.base+'/jobs/'+job['id']+'/result',self.local.replace('/calendar','/forecast/jobs'),self.base+'/artifacts/'+artifact+'/content']:
            self.assertEqual(self.client.get(path).status_code,409,path)
        response=self.client.post(self.base+'/forecasts',json=payload,headers={'Idempotency-Key':'recurrence-unit-forecast'});self.assertEqual(response.status_code,409)


if __name__=='__main__':unittest.main()
