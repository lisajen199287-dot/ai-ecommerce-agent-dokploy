import json
import tempfile
import unittest
from pathlib import Path
from fastapi.testclient import TestClient
from aiec.api import create_app


class ProfitTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.root = Path(self.temp.name)
        self.app = create_app(self.root)
        self.client = TestClient(self.app, base_url='http://127.0.0.1:8787', headers={'X-AIEC-Local': '1'})
        session = self.client.post('/local/session').json()
        self.client.headers['Authorization'] = 'Bearer ' + session['token']
        self.workspace, self.other = [w['id'] for w in session['workspaces']]
        self.base = '/v1/workspaces/' + self.workspace
        self.local = '/local/workspaces/' + self.workspace + '/profit'

    def tearDown(self):
        self.client.close(); self.temp.cleanup()

    def rules(self):
        response = self.client.get(self.local + '/rules')
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()['data']

    def request(self, currency='USD', **values):
        inputs = dict(price='100', purchase='40', logistics='10', advertising='15', tax='5')
        inputs.update(values)
        return dict(**{k: dict(amount=v, currency=currency) for k,v in inputs.items()},
                    platform_fee_ratio=0.1, rounding_rule_version=self.rules()['rounding_rule_version'], other_costs=[])

    def calculate(self, payload, expected=200):
        response = self.client.post(self.base + '/profit:calculate', json=payload)
        self.assertEqual(response.status_code, expected, response.text)
        return response.json().get('data', response.json())

    def test_public_calculation_matches_independent_usd_ledger(self):
        self.assertGreater(len(self.rules()['currencies']),100)
        result = self.calculate(self.request())['data']
        self.assertEqual(result['fee'], dict(amount='10.00', currency='USD'))
        self.assertEqual(result['profit'], dict(amount='20.00', currency='USD'))
        self.assertEqual(result['margin'], dict(state='known', value=0.2))
        self.assertEqual(result['break_even_advertising']['amount'], '35.00')

    def test_zero_price_is_a_valid_loss_scenario_with_undefined_margin(self):
        result = self.calculate(self.request(price='0'))['data']
        self.assertEqual(result['profit']['amount'], '-70.00')
        self.assertEqual(result['margin']['state'], 'not_applicable')
        self.assertEqual(result['break_even_advertising']['amount'], '-55.00')

    def test_independent_rounding_and_loss_ledgers(self):
        cases = [
            ('USD', dict(price='0.05', purchase='0', logistics='0', advertising='0', tax='0'), .1, '0.01', '0.04', '0.04'),
            ('JPY', dict(price='101', purchase='40', logistics='10', advertising='15', tax='5'), .025, '3', '28', '43'),
            ('BHD', dict(price='1.005', purchase='0.100', logistics='0.200', advertising='0.100', tax='0'), .1, '0.101', '0.504', '0.604'),
            ('CLF', dict(price='1.2345', purchase='0.1000', logistics='0.2000', advertising='0.1000', tax='0'), .1, '0.1235', '0.7110', '0.8110'),
            ('USD', dict(price='10', purchase='8', logistics='3', advertising='2', tax='1'), .1, '1.00', '-5.00', '-3.00'),
        ]
        for currency, values, rate, fee, net, cap in cases:
            with self.subTest(currency=currency, values=values):
                payload=self.request(currency, **values);payload['platform_fee_ratio']=rate
                result=self.calculate(payload)['data']
                self.assertEqual((result['fee']['amount'],result['profit']['amount'],result['break_even_advertising']['amount']),(fee,net,cap))

    def test_currency_precision_missing_cost_and_policy_refs_are_not_guessed(self):
        p=self.request();p['purchase']['currency']='CNY';self.calculate(p,422)
        for currency, amount in [('USD','1.001'),('JPY','1.1'),('BHD','1.0001')]:
            self.calculate(self.request(currency,price=amount),422)
        self.calculate(self.request('XXX'),422)
        p=self.request();del p['tax'];self.calculate(p,422)
        p=self.request();p['purchase']['amount']='';self.calculate(p,422)
        p=self.request();p['rounding_rule_version']['sha256']='0'*64;self.calculate(p,409)
        p=self.request();p['rounding_rule_version']=self.client.get(self.local.replace(self.workspace,self.other)+'/rules').json()['data']['rounding_rule_version'];self.calculate(p,404)
        self.calculate(self.request(price='9'*40),422)

    def test_other_costs_have_versions_and_repeated_labels_are_counted_separately(self):
        payload=self.request();payload['other_costs']=[dict(name='Packing',amount=dict(amount='1.25',currency='USD'),policy_version=self.rules()['other_cost_policy_version'])]
        result=self.calculate(payload)['data'];self.assertEqual(result['profit']['amount'],'18.75');self.assertEqual(result['break_even_advertising']['amount'],'33.75')
        payload['other_costs'].append(dict(payload['other_costs'][0],name=' packing '));self.assertEqual(self.calculate(payload)['data']['profit']['amount'],'17.50')
        payload['other_costs']=payload['other_costs'][:1];payload['other_costs'][0]['policy_version']=self.rules()['formula_version'];self.calculate(payload,404)

    def save(self, name='Manual test plan', basis=None, inputs=None, key='profit-test-stable-save', expected=200):
        payload=dict(name=name,basis=basis,scenarios=[dict(name='Current price',input=inputs or self.request())],costs_confirmed=True)
        response=self.client.post(self.local+'/scenarios',json=payload,headers={'Idempotency-Key':key})
        self.assertEqual(response.status_code,expected,response.text)
        return response.json().get('data',response.json())

    def test_saved_scenario_is_recomputed_immutable_idempotent_and_survives_restart(self):
        first=self.save();self.assertEqual(first['scenarios'][0]['result']['data']['profit']['amount'],'20.00')
        self.assertEqual(self.save(),first)
        response=self.client.get(self.local+'/scenarios/'+first['version']['id']+'?purpose=analytics');self.assertEqual(response.status_code,200)
        historic=response.json()['data']
        restored=create_app(self.root);client=TestClient(restored,base_url='http://127.0.0.1:8787',headers=dict(self.client.headers))
        self.assertEqual(client.get(self.local+'/scenarios/'+first['version']['id']+'?purpose=analytics').json()['data']['scenarios'],historic['scenarios']);client.close()
        self.save(name='Changed',expected=409)
        payload=dict(name='Forged',basis=None,scenarios=[dict(name='Forged',input=self.request(),result={'profit':999})],costs_confirmed=True)
        self.assertEqual(self.client.post(self.local+'/scenarios',json=payload,headers={'Idempotency-Key':'different-test-save'}).status_code,422)

    def dataset(self):
        from aiec.worker import Worker
        payload=dict(name='Product mapping',purpose='analytics',definition=dict(kind='field_mapping',dataset_kind='product',identity_fields=['variant_id'],fields=[dict(source_field=k,target=dict(id=k,label=k,type='identifier' if k=='variant_id' else 'text',required=k=='variant_id')) for k in ['variant_id','title','variant_title','unit_price','currency']]))
        mapping=self.client.post(self.base+'/business-policies',json=payload,headers={'Idempotency-Key':'fixture-product-mapping'}).json()['data']['definition']['version']
        artifact=self.client.post(self.base+'/artifacts',data={'purpose':'source_data'},files={'file':('profit.csv',b'variant_id,title,variant_title,unit_price,currency\n90071992547409931,Example,Snow,100,USD\n2,Missing price,Black,,USD\n3,Wrong decimals,White,1.001,USD\n','text/csv')},headers={'Idempotency-Key':'fixture-profit-artifact'}).json()['data']['version']
        request=dict(name='Explicit synthetic profit products',dataset_kind='product',source=dict(mode='artifact',artifact_version=artifact),mapping_version=mapping,purpose='analytics',maximum_records=500)
        job=self.client.post(self.base+'/datasets',json=request,headers={'Idempotency-Key':'fixture-profit-dataset'}).json()['data'];Worker(self.app.state.store).run_once()
        return self.client.get(self.base+'/jobs/'+job['id']+'/result').json()['data']['snapshot']['version']

    def test_fixed_product_basis_and_price_scenario_are_traceable_without_assumed_inventory(self):
        version=self.dataset();products=self.client.get(self.local+'/products?dataset='+version['id']+'&purpose=analytics').json()['data']
        self.assertEqual([v['available'] for v in products['items']],[True,False,False])
        basis=products['items'][0]['basis'];self.assertEqual(basis['record_id'],'1');self.assertEqual(basis['variant_id'],'90071992547409931');self.assertIsNone(basis['inventory_quantity']);self.assertEqual(basis['origin'],'unverified_upload');self.assertIsNone(basis['observed_at'])
        ref=dict(dataset_version=version,record_id='1');saved=self.save(basis=ref)
        self.assertFalse(saved['scenarios'][0]['price_is_scenario'])
        altered=self.save(name='Changed price',basis=ref,inputs=self.request(price='120'),key='another-profit-scenario')
        self.assertTrue(altered['scenarios'][0]['price_is_scenario']);self.assertEqual(altered['basis']['observed_price']['amount'],'100')
        self.save(basis=ref,inputs=self.request('CNY'),key='wrong-currency-scenario',expected=422)
        self.save(basis=dict(dataset_version=version,record_id='2'),key='unknown-price-scenario',expected=422)
        version['sha256']='0'*64;self.save(basis=dict(dataset_version=version,record_id='1'),key='wrong-source-version',expected=409)

    def test_history_and_rule_data_are_scoped_and_membership_is_rechecked(self):
        saved=self.save();identifier=saved['version']['id']
        url=self.local+'/scenarios/'+identifier+'?purpose=analytics'
        self.assertEqual(self.client.get(url.replace(self.workspace,self.other)).status_code,404)
        self.assertEqual(self.client.get(url.replace('analytics','advertising')).status_code,403)
        self.assertEqual(self.client.get(self.local.replace(self.workspace,self.other)+'/scenarios?purpose=analytics').json()['data']['items'],[])
        with self.app.state.store.transaction() as db:db.execute('UPDATE members SET active=0 WHERE workspace=?',(self.workspace,))
        self.assertEqual(self.client.get(url).status_code,404);self.assertEqual(self.client.post(self.base+'/profit:calculate',json=saved['scenarios'][0]['input']).status_code,404)

    def test_history_pagination_keeps_fixed_collection_and_rejects_changed_scope(self):
        self.save(name='First',key='profit-history-first');second=self.save(name='Second',key='profit-history-second')
        first=self.client.get(self.local+'/scenarios?purpose=analytics&limit=1').json()['data'];self.assertEqual(first['items'][0]['version'],second['version'])
        self.save(name='New third',key='profit-history-third')
        cursor=first['page']['next_cursor'];tail=self.client.get(self.local+'/scenarios?purpose=analytics&limit=1&cursor='+cursor).json()['data']
        self.assertEqual([v['name'] for v in tail['items']],['First'])
        self.assertEqual(self.client.get(self.local+'/scenarios?purpose=analytics&limit=2&cursor='+cursor).status_code,409)

    def test_compare_requires_same_costs_and_does_not_accept_client_results(self):
        p=self.request();q=self.request(price='120');q['purchase']['amount']='41'
        payload=dict(name='Inconsistent costs',basis=None,scenarios=[dict(name='A',input=p),dict(name='B',input=q)],costs_confirmed=True)
        self.assertEqual(self.client.post(self.local+'/scenarios',json=payload,headers={'Idempotency-Key':'inconsistent-compare'}).status_code,422)
        q['purchase']['amount']='40';response=self.client.post(self.local+'/scenarios',json=payload,headers={'Idempotency-Key':'consistent-compare'})
        self.assertEqual(response.status_code,200,response.text);self.assertEqual([s['result']['data']['profit']['amount'] for s in response.json()['data']['scenarios']],['20.00','38.00'])

    def test_nonfinite_json_and_duplicate_query_parameters_are_rejected(self):
        payload=self.request();payload['platform_fee_ratio']=float('nan')
        raw=json.dumps(payload)
        self.assertEqual(self.client.post(self.base+'/profit:calculate',content=raw,headers={'Content-Type':'application/json'}).status_code,422)
        saved=dict(name='Bad JSON',basis=None,scenarios=[dict(name='A',input=payload)],costs_confirmed=True)
        self.assertEqual(self.client.post(self.local+'/scenarios',content=json.dumps(saved),headers={'Content-Type':'application/json','Idempotency-Key':'bad-nonfinite-payload'}).status_code,422)
        overflow=json.dumps(saved).replace('NaN','1e400')
        self.assertEqual(self.client.post(self.local+'/scenarios',content=overflow,headers={'Content-Type':'application/json','Idempotency-Key':'bad-overflow-payload'}).status_code,422)
        self.assertEqual(self.client.get(self.local+'/scenarios?purpose=analytics&purpose=advertising').status_code,422)

    def test_changed_rounding_version_requires_refresh_without_rewriting_saved_history(self):
        from aiec.profit import ROUNDING
        from aiec.store import encode
        saved=self.save();old_input=saved['scenarios'][0]['input']
        with self.app.state.store.transaction() as db:
            updated=self.app.state.store.put(db,self.workspace,'profit_rounding',dict(definition=ROUNDING,environment='local_test',business_confirmed=False))
            rules=json.loads(db.execute('SELECT value FROM settings WHERE key=?',('profit_rules:'+self.workspace,)).fetchone()[0])
            rules['rounding_rule_version']=updated['version']
            db.execute('UPDATE settings SET value=? WHERE key=?',(encode(rules),'profit_rules:'+self.workspace))
        self.calculate(old_input,409)
        self.assertEqual(self.calculate(self.request())['data']['profit']['amount'],'20.00')
        current=self.client.get(self.local+'/scenarios/'+saved['version']['id']+'?purpose=analytics').json()['data']
        self.assertEqual(current['scenarios'],saved['scenarios'])


if __name__ == '__main__':
    unittest.main()
