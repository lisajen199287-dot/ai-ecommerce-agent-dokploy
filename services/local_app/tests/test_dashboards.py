"""Fixed source semantics, exact geometry, native layout CAS and access fencing."""
from collections import Counter
import copy,json,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4
from fastapi.testclient import TestClient
from aiec.api import create_app
from aiec.store import digest,encode

class DashboardTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name);self.app=create_app(self.root);self.store=self.app.state.store;self.lib=self.app.state.dashboards
        self.client=TestClient(self.app,base_url='http://127.0.0.1:8787',headers={'X-AIEC-Local':'1'});session=self.client.post('/local/session').json();self.client.headers['Authorization']='Bearer '+session['token'];self.w,self.other=[w['id'] for w in session['workspaces']];self.local='/local/workspaces/'+self.w+'/dashboards';self.base='/v1/workspaces/'+self.w;self.identifier=str(uuid4())
        self.source=self.make_source();self.input=dict(name='精确观察',source_version=self.source,label_field='at',value_field='amount',unit='USD',unit_field='currency',aggregation='sum',basis='虚构样例：按来源已观测金额，同币种，不补零。')
    def tearDown(self):self.client.close();self.temp.cleanup()
    def make_source(self,values=None,labels=None,units=None,label_type='timestamp'):
        values=values if values is not None else ['9007199254740993.12300',None,'-0.12300','0'];labels=labels if labels is not None else ['2026-11-01T00:00:00.000000001Z','2026-11-01T00:00:00.000000002Z','2026-11-01T00:00:00.000000003Z','2026-11-01T00:00:00.000000004Z'];units=units if units is not None else ['USD']*len(values)
        with self.store.transaction() as db:
            artifact=self.store.put(db,self.w,'artifact',dict(media_type='text/csv',byte_length=7,source_versions=[]),b'fixture',origin='fictional')
            quality=self.store.put(db,self.w,'artifact',dict(media_type='application/json',byte_length=2,source_versions=[artifact['version']]),b'{}',origin='fictional')
            fields=[dict(id='at',label='时刻',type=label_type,required=False),dict(id='amount',label='金额',type='decimal',required=False),dict(id='currency',label='币种',type='text',required=False)]
            rows=[]
            for i,(v,t,u) in enumerate(zip(values,labels,units)):
                def cell(kind,value):return dict(type=kind,state='known',value=value) if value is not None else dict(type=kind,state='unknown',value=None)
                rows.append(dict(record_id='000'+str(i),cells=[dict(field_id='at',cell=cell(label_type,t)),dict(field_id='amount',cell=cell('decimal',v)),dict(field_id='currency',cell=cell('text',u))]))
            source=self.store.put(db,self.w,'dataset',dict(snapshot=dict(name='明确虚构独立序列',fields=fields,state='available',input_versions=[artifact['version']],quality_artifact=dict(version=quality['version'])),records=rows),origin='fictional')
            return source['version']
    def metric(self,payload=None,status=200,key=None):
        r=self.client.post(self.local+'/metrics',json=payload or self.input,headers={'Idempotency-Key':key or str(uuid4())});self.assertEqual(r.status_code,status,r.text);return r.json()['data'] if status==200 else r.json()
    def widget(self,metric,kind='line',**kw):return dict(id=str(uuid4()),kind=kind,metric_version=metric,x=0,y=0,width=6,height=2,**kw)
    def save(self,payload,status=200,key=None,identifier=None):
        r=self.client.put(self.base+'/dashboards/'+(identifier or self.identifier)+'/versions',json=payload,headers={'Idempotency-Key':key or str(uuid4())});self.assertEqual(r.status_code,status,r.text);return r.json()['data'] if status==200 else r.json()
    def read(self):
        r=self.client.get(self.local+'/'+self.identifier);self.assertEqual(r.status_code,200,r.text);return r.json()['data']
    def test_exact_decimal_partial_sum_unknown_not_zero_and_nanosecond_geometry(self):
        ref=self.metric()['metric_version'];m=self.client.get(self.local+'/metrics').json()['data']['items'][0];self.assertEqual(m['known'],3);self.assertEqual(m['total'],4);self.assertIsNone(m['summary']);self.assertEqual(m['known_subtotal'],'9007199254740993.00000');self.assertEqual(m['points'][0]['value'],'9007199254740993.12300');self.assertIsNone(m['points'][1]['geometry']);self.assertEqual(m['points'][2]['geometry']['x'],2000/3);self.assertTrue(m['line_available']);self.assertEqual(m['points'][3]['value'],'0')
        one=self.save(dict(name='核心观察',widgets=[self.widget(ref)],expected_version=None));self.assertEqual(self.read()['dashboard']['version'],one['data']['dashboard_version'])
    def test_original_four_kinds_layout_history_restore_noop_and_stale_cas(self):
        ref=self.metric()['metric_version'];widgets=[]
        for i,kind in enumerate(['metric','line','bar','table']):
            w=self.widget(ref,kind);w.update(x=(i%2)*6,y=(i//2)*2);widgets.append(w)
        payload=dict(name='四种组件',widgets=widgets,expected_version=None);first=self.save(payload)['data']['dashboard_version'];before=self.read();second=self.save(dict(payload,name='新名称',expected_version=first))['data']['dashboard_version'];self.assertEqual(second['revision'],2)
        self.save(dict(payload,expected_version=first),409);old=self.client.get(self.local+'/versions/'+first['id']).json()['data'];self.assertEqual(old['dashboard'],before['dashboard']);self.assertFalse(old['is_current']);self.assertEqual(self.save(dict(payload,name='新名称',expected_version=second))['data']['dashboard_version'],second)
        again=create_app(self.root);self.assertEqual(self.read()['current_version'],second)
    def test_cache_replay_keeps_old_receipt_without_overwriting_current(self):
        ref=self.metric(key='metric')['metric_version'];self.assertEqual(self.metric(key='metric')['metric_version'],ref);p=dict(name='A',widgets=[self.widget(ref)],expected_version=None);one=self.save(p,key='board')['data']['dashboard_version'];two=self.save(dict(p,name='B',expected_version=one))['data']['dashboard_version'];self.assertEqual(self.save(p,key='board')['data']['dashboard_version'],one);self.assertEqual(self.read()['current_version'],two)
    def test_overlap_invalid_geometry_duplicate_ids_and_kind_rejected_without_writes(self):
        ref=self.metric()['metric_version'];good=self.widget(ref);bad=[dict(good,x=12),dict(good,width=13),dict(good,y=200),dict(good,height=9),dict(good,kind='pie')]
        with self.store.connection() as db:before=db.execute("SELECT count(*) FROM objects WHERE kind='dashboard'").fetchone()[0]
        for w in bad:self.save(dict(name='bad',widgets=[w],expected_version=None),422)
        self.save(dict(name='overlap',widgets=[good,dict(good,id=str(uuid4()))],expected_version=None),422)
        self.save(dict(name='sameid',widgets=[good,dict(good,x=6)],expected_version=None),422)
        with self.store.connection() as db:self.assertEqual(db.execute("SELECT count(*) FROM objects WHERE kind='dashboard'").fetchone()[0],before)
    def test_mixed_or_unknown_units_and_text_numeric_not_guessed(self):
        for units in [['USD','EUR','USD','USD'],['USD',None,'USD','USD']]:self.metric(dict(self.input,source_version=self.make_source(units=units)),422)
        self.metric(dict(self.input,value_field='currency'),422);self.metric(dict(self.input,name='  '),422);self.metric(dict(self.input,extra=True),422)
    def test_unknown_offset_duplicate_instants_and_category_labels_cannot_be_line(self):
        samples=[('timestamp',['2026-11-01T00:00:00-00:00']*4),('timestamp',['2026-11-01T00:00:00Z']*4),('text',['A','A','B','C'])]
        for kind,labels in samples:
            ref=self.metric(dict(self.input,source_version=self.make_source(labels=labels,label_type=kind)))['metric_version'];self.save(dict(name='not temporal',widgets=[self.widget(ref)],expected_version=None),422);self.save(dict(name='categories',widgets=[self.widget(ref,'bar')],expected_version=None),identifier=str(uuid4()))
    def test_fixed_trace_links_audit_targets_and_original_records(self):
        metric = self.metric(key='trace-metric')['metric_version']
        self.assertEqual(self.metric(key='trace-metric')['metric_version'], metric)
        payload = dict(name='可对账看板', widgets=[self.widget(metric)], expected_version=None)
        board = self.save(payload, key='trace-board')['data']['dashboard_version']
        self.assertEqual(self.save(payload, key='trace-board')['data']['dashboard_version'], board)
        path = self.local + '/versions/' + board['id'] + '/trace'
        response = self.client.get(path)
        self.assertEqual(response.status_code, 200, response.text)
        trace = response.json()['data']
        self.assertEqual(trace['dashboard_version'], board)
        self.assertEqual(
            [(event['event'], event['target']) for event in trace['events']],
            [('localCreateDashboardMetric', metric['id']), ('saveDashboard:' + self.identifier, board['id'])],
        )
        observed = trace['metrics'][0]
        self.assertEqual(observed['metric_version'], metric)
        self.assertEqual(observed['source_version'], self.source)
        self.assertEqual(observed['known_subtotal'], '9007199254740993.00000')
        self.assertIsNone(observed['summary'])
        self.assertIsNone(observed['records'][1]['value'])
        self.assertEqual(observed['records'][0]['upstream']['record_id'], '0000')
        self.assertEqual(observed['records'][0]['upstream']['dataset_version'], self.source)
        self.assertEqual(trace['missing_audit_targets'], [])
        self.assertEqual(self.client.get(path.replace(self.w, self.other)).status_code, 404)
        with self.store.transaction() as db:
            db.execute("UPDATE audit SET target='' WHERE target=?", (metric['id'],))
        legacy = self.client.get(path).json()['data']
        self.assertEqual(legacy['missing_audit_targets'], [metric['id']])
        with self.store.transaction() as db:
            db.execute("UPDATE origins SET origin='revoked' WHERE id=?", (self.source['id'],))
        self.assertEqual(self.client.get(path).status_code, 403)

    def test_source_withdrawal_denies_metrics_board_history_and_cached_write(self):
        ref=self.metric(key='metric')['metric_version'];p=dict(name='board',widgets=[self.widget(ref)],expected_version=None);v=self.save(p,key='board')['data']['dashboard_version']
        with self.store.transaction() as db:db.execute('UPDATE origins SET origin=? WHERE id=?',('revoked',self.source['id']))
        for path in [self.local+'/metrics',self.local+'/'+self.identifier,self.local+'/versions/'+v['id'],self.local+'/'+self.identifier+'/history']:self.assertEqual(self.client.get(path).status_code,403,path)
        self.metric(status=403,key='metric');self.save(p,403,key='board')
    def test_metric_and_source_tampering_fail_closed(self):
        ref=self.metric()['metric_version'];p=dict(name='x',widgets=[self.widget(ref)],expected_version=None);self.save(p)
        with self.store.transaction() as db:
            value=json.loads(db.execute('SELECT body FROM objects WHERE id=?',(self.source['id'],)).fetchone()[0]);value['records'][0]['cells'][1]['cell']['value']='99';db.execute('UPDATE objects SET body=? WHERE id=?',(encode(value),self.source['id']))
        self.assertEqual(self.client.get(self.local+'/'+self.identifier).status_code,409)
    def test_authorization_cross_workspace_and_actor_role_revocation(self):
        ref=self.metric()['metric_version'];p=dict(name='A',widgets=[self.widget(ref)],expected_version=None);v=self.save(p)['data']['dashboard_version'];other='/local/workspaces/'+self.other+'/dashboards/versions/'+v['id'];self.assertEqual(self.client.get(other).status_code,404)
        with self.store.transaction() as db:db.execute("UPDATE policy_permissions SET active=0 WHERE workspace=? AND capability='policy.read'",(self.w,))
        self.assertEqual(self.client.get(self.local+'/'+self.identifier).status_code,403)
    def test_database_publication_failure_rolls_back_new_version_and_head(self):
        ref=self.metric()['metric_version'];p=dict(name='A',widgets=[self.widget(ref)],expected_version=None);v=self.save(p)['data']['dashboard_version'];old=self.store.put
        def fail(db,w,kind,*a,**kw):
            value=old(db,w,kind,*a,**kw)
            if kind=='dashboard':raise RuntimeError('Injected failure after object insert')
            return value
        with patch.object(self.store,'put',side_effect=fail):
            with self.assertRaises(RuntimeError):self.save(dict(p,name='B',expected_version=v))
        self.assertEqual(self.read()['current_version'],v)
    def test_stable_snapshot_pagination_excludes_later_board(self):
        ref=self.metric()['metric_version'];p=dict(name='A',widgets=[self.widget(ref)],expected_version=None)
        ids=[]
        for _ in range(3):identifier=str(uuid4());self.save(p,identifier=identifier);ids.append(identifier)
        page=self.client.get(self.local+'?limit=1').json()['data'];first=page['items'][0]['dashboard']['dashboard_id'];new=str(uuid4());self.save(p,identifier=new);seen=[first]
        while page['page']['next_cursor']:
            page=self.client.get(self.local+'?limit=1&cursor='+page['page']['next_cursor']).json()['data'];seen.extend(r['dashboard']['dashboard_id'] for r in page['items'])
        self.assertEqual(set(seen),set(ids));self.assertNotIn(new,seen)

    def test_empty_source_and_500_501_record_limit_preserve_full_input(self):
        empty=self.make_source(values=[],labels=[],units=[]);ref=self.metric(dict(self.input,source_version=empty))['metric_version']
        with self.store.connection() as db:m=self.lib.metric(db,self.store.context(db)['actor'],self.w,ref)
        self.assertEqual(m['total'],0);self.assertIsNone(m['summary']);self.assertIsNone(m['known_subtotal']);self.assertFalse(m['unit_verified_from_source'])
        for n,status in [(500,200),(501,413)]:
            source=self.make_source(values=['1.00']*n,labels=['category']*n,label_type='text');self.metric(dict(self.input,source_version=source),status)
    def test_latest_requires_absolute_time_and_keeps_latest_unknown(self):
        ref=self.metric(dict(self.input,aggregation='latest'))['metric_version']
        with self.store.connection() as db:m=self.lib.metric(db,self.store.context(db)['actor'],self.w,ref)
        self.assertEqual(m['summary'],'0')
        source=self.make_source(values=['1',None],labels=['2026-11-01T00:00:00Z','2026-11-02T00:00:00Z'])
        ref=self.metric(dict(self.input,aggregation='latest',source_version=source))['metric_version']
        with self.store.connection() as db:self.assertIsNone(self.lib.metric(db,self.store.context(db)['actor'],self.w,ref)['summary'])
        source=self.make_source(labels=['A','B','C','D'],label_type='text');self.metric(dict(self.input,aggregation='latest',source_version=source),422)
    def test_concurrent_expected_version_saves_have_single_winner(self):
        from concurrent.futures import ThreadPoolExecutor
        ref=self.metric()['metric_version'];payload=dict(name='A',widgets=[self.widget(ref)],expected_version=None);first=self.save(payload)['data']['dashboard_version']
        def save(name):
            with self.store.transaction() as db:
                try:return self.lib.save(db,self.store.context(db)['actor'],self.w,self.identifier,dict(payload,name=name,expected_version=first))
                except Exception as e:return getattr(e,'status',500)
        with ThreadPoolExecutor(2) as pool:results=list(pool.map(save,['one','two']))
        self.assertEqual(sum(isinstance(r,dict) for r in results),1);self.assertIn(409,results);self.assertEqual(self.read()['current_version']['revision'],2)
