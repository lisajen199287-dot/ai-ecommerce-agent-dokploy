"""End-to-end analytics API tests. Only model inference is replaced."""
import unittest
from unittest.mock import patch

import test_product_pages
from aiec.guided_copy import STYLES
from aiec.store import Failure

SOURCE = '随行杯，采用不锈钢，双层防烫。适合通勤族。'
POINTS = {'商品名称':'随行杯','功能':'双层防烫','材质':'不锈钢','适用人群':'通勤族','使用场景':'户外运动','规格':''}


class GuidedCopyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        test_product_pages.ProductPageTests.setUpClass()

    @classmethod
    def tearDownClass(cls):
        test_product_pages.ProductPageTests.tearDownClass()

    def setUp(self):
        f = test_product_pages.ProductPageTests(methodName='runTest')
        f.setUp()
        self.addCleanup(f.tearDown)
        self.f, self.c = f, f.client
        self.base = '/local/workspaces/' + f.workspace + '/guided-copy'
        mock = patch('aiec.guided_copy.infer', return_value=POINTS)
        self.infer = mock.start()
        self.addCleanup(mock.stop)

    def extract(self, source=SOURCE):
        r = self.c.post(self.base+'/extract',json=dict(source=source))
        self.assertEqual(r.status_code,200,r.text)
        return r.json()['data']

    def test_text_saved_and_generation_uses_database_only(self):
        item = self.extract()
        self.assertEqual(self.extract(),item)
        self.assertEqual(len(item['points']),3)
        saved = self.c.get(self.f.local+'/products').json()['data']['items']
        self.assertEqual(len(saved),1)
        self.assertEqual(saved[0]['product']['selling_points_version']['revision'],1)
        self.infer.return_value=dict(zip(STYLES,['🔥最佳随行杯','通勤带上它','不锈钢材质']))
        payload=dict(id=item['id'],version=item['version']['id'])
        r = self.c.post(self.base+'/generate',json=payload)
        self.assertEqual(r.status_code,200,r.text)
        rows=r.json()['data']
        self.assertEqual([v['style'] for v in rows],STYLES)
        self.assertEqual(self.infer.call_args.args[1],{'商品名称':'随行杯','功能':['双层防烫'],'材质':['不锈钢'],'适用人群':['通勤族']})
        self.assertEqual(rows[0]['risks'][0]['term'],'最佳')
        self.assertEqual(rows[0]['risks'][0]['start'],2)
        self.assertFalse(rows[1]['risks'])
        self.assertEqual(self.c.post(self.base+'/generate',json=dict(**payload,points=['篡改'])).status_code,422)
        self.assertEqual(self.c.post(self.base+'/generate',json=dict(payload,version='other')).status_code,409)
        other=self.base.replace(self.f.workspace,self.f.other)
        self.assertEqual(self.c.post(other+'/generate',json=payload).status_code,404)

    def test_https_product_and_invalid_address(self):
        self.infer.return_value=dict(POINTS,材质='304 stainless steel')
        item=self.extract(self.f.url)
        self.assertEqual(item['points'],[dict(category='material',claim='304 stainless steel')])
        self.assertEqual(self.extract(self.f.url),item)
        self.assertEqual(self.c.get(self.f.local+'/products/'+item['id']).json()['data']['product']['source_url'],self.f.url)
        self.assertEqual(self.c.post(self.base+'/extract',json=dict(source='http://localhost/')).status_code,422)
        self.assertEqual(self.c.post(self.base+'/extract',json=dict(source='https://127.0.0.1/')).status_code,403)

    def test_no_unsubstantiated_facts_or_partial_results(self):
        self.infer.return_value=dict.fromkeys(POINTS,'凭空添加')
        before=self.f.count()
        self.assertEqual(self.c.post(self.base+'/extract',json=dict(source=SOURCE)).status_code,422)
        self.assertEqual(self.f.count(),before)
        self.infer.side_effect=Failure(503,'无法调用模型')
        self.assertEqual(self.c.post(self.base+'/extract',json=dict(source=SOURCE)).status_code,503)
        self.assertEqual(self.f.count(),before)

    def test_edit_rechecks_and_clears_all_hits(self):
        def check(text):
            result=self.c.post(self.base+'/check',json=dict(text=text))
            self.assertEqual(result.status_code,200,result.text)
            return [hit['term'] for hit in result.json()['data']]
        self.assertEqual(check('最佳选择，全网最低，最佳'),['最佳','全网最低','最佳'])
        self.assertEqual(check('6小时不掉温'),['不掉温'])
        self.assertEqual(check('6小时不凉'),['小时不凉'])
        self.assertEqual(check('双层防烫，适合通勤'),[])

    def test_no_fake_copy_when_model_returns_incomplete_styles(self):
        item=self.extract()
        self.infer.return_value=dict.fromkeys(STYLES,'内容重复')
        r=self.c.post(self.base+'/generate',json=dict(id=item['id'],version=item['version']['id']))
        self.assertEqual(r.status_code,502)
        self.assertNotIn('data',r.json())

