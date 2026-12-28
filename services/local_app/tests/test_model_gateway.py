"""Exercise real API routes with the provider transport replaced. Never spend live credits."""
import base64
import json
import os
import io
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx
import test_images
from fastapi.testclient import TestClient
from PIL import Image

from aiec.api import create_app
from aiec import model_gateway as gateway
from aiec.image_codec import png
from aiec.store import Failure


class ModelGatewayTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        env = patch.dict(os.environ, AIEC_GATEWAY_API_KEY='fake-unit-test-key')
        env.start()
        self.addCleanup(env.stop)
        transport = patch('aiec.model_gateway.httpx.stream')
        self.stream = transport.start()
        self.addCleanup(transport.stop)
        app = create_app(Path(folder.name)/'trial')
        self.client = TestClient(app, base_url='http://127.0.0.1:8787', headers={'X-AIEC-Local':'1'})
        self.addCleanup(self.client.close)
        session = self.client.post('/local/session').json()
        self.client.headers['Authorization']='Bearer '+session['token']
        self.root = '/local/workspaces/'+session['workspaces'][0]['id']
        self.path = self.root+'/guided-copy/'
        self.ad = dict(prompt='日常通勤卖点图',style='场景种草')
        self.frame = dict(prompt=self.ad['prompt'],title='通勤路上',text='从家到公司，一路好心情。',
                          cutoutId='',templateId='landscape',templateVersion='')

    def respond(self, result, status=200):
        self.stream.return_value.__enter__.return_value=httpx.Response(status,json=result)

    def test_prompt_only_is_independent_of_selling_points(self):
        self.respond({'choices':[{'message':{'content':'```json\n{"title":"通勤日常","text":"从家到公司，一路好心情。"}\n```'}}]})
        r=self.client.post(self.path+'creative',json=self.ad)
        self.assertEqual(r.status_code,200,r.text)
        self.assertEqual(r.json()['data']['title'],'通勤日常')
        self.assertNotIn('fake-unit-test-key',r.text)
        self.assertEqual(self.client.get(self.root+'/selling-points/products').json()['data']['items'],[])
        self.stream.assert_called_once()
        request=self.stream.call_args
        self.assertEqual(request.args,('POST','https://token.cii-group.com/v1/chat/completions'))
        self.assertIn(self.ad['prompt'],request.kwargs['json']['messages'][1]['content'])
        self.assertFalse(request.kwargs['follow_redirects'])

    def test_image_request_has_no_photo_or_session_and_is_bounded(self):
        image = png(Image.new('RGB',(512,512),'#ffcc00'))
        self.respond({'data':[{'b64_json':base64.b64encode(image).decode()}]})
        r=self.client.post(self.path+'visual',json=self.frame)
        self.assertEqual(r.status_code,200)
        self.assertEqual(r.headers['content-type'],'image/png')
        self.assertTrue(r.content.startswith(b'\x89PNG'))
        self.stream.assert_called_once()
        request = self.stream.call_args
        self.assertEqual(request.args,('POST','https://token.cii-group.com/api/v3/images/generations'))
        body=request.kwargs['json']
        self.assertNotIn('image',body)
        self.assertNotIn('Authorization',json.dumps(body))
        self.assertNotIn('n',body)
        self.assertNotIn('sequential_image_generation',body)
        self.assertEqual(body['response_format'],'b64_json')
        self.assertIn(self.frame['text'],body['prompt'])
        self.assertEqual(r.headers['X-AIEC-Image-Model'], gateway.IMAGE_MODEL)
        self.assertEqual(Image.open(io.BytesIO(r.content)).size,(1200,628))
        self.assertEqual(request.kwargs['headers']['Authorization'],'Bearer fake-unit-test-key')
        for w,h in [(1200,628),(1080,1350),(1,4096),(4096,1)]:
            a,b=map(int,gateway.image_size(w,h).split('x'))
            self.assertTrue(921600<=a*b<=4624220 and 1/16<=a/b<=16)

    def test_cutout_is_sent_each_click_and_returned_poster_is_model_pixels_only(self):
        with patch('aiec.api.ImageRunner.configured',return_value=True):
            f=test_images.NativeImageTests(methodName='runTest')
            f.setUp()
        self.addCleanup(f.doCleanups)
        f.authorize()
        job=f.run_job(f.queue())
        payload=dict(self.frame,cutoutId=job['output_version']['id'],templateId='square')
        path='/local/workspaces/'+f.w+'/guided-copy/visual'
        poster=png(Image.new('RGB',(1080,1080),'#009966'))
        self.respond({'data':[{'b64_json':base64.b64encode(poster).decode()}]})
        for i in range(2):
            r=f.c.post(path,json=payload)
            self.assertEqual(r.status_code,200,r.text[:100] if r.status_code!=200 else '')
            image=Image.open(io.BytesIO(r.content)).convert('RGB')
            self.assertEqual(image.getextrema(),((0,0),(153,153),(102,102)))
            self.assertEqual(self.stream.call_count,i+1)
            body=self.stream.call_args.kwargs['json']
            self.assertIn('参考图一',body['prompt'])
            self.assertIn('通勤路上',body['prompt'])
            self.assertTrue(body['image'].startswith('data:image/png;base64,'))
            ref=Image.open(io.BytesIO(base64.b64decode(body['image'].split(',',1)[1])))
            self.assertTrue(ref.getchannel('A').getextrema()==(0,255))
        self.assertEqual(f.c.post(path.replace(f.w,f.other),json=payload).status_code,404)
        self.assertEqual(f.c.post(path,json=dict(payload,cutoutId=f.source['version']['id'])).status_code,404)
        self.assertEqual(self.stream.call_count,2)

    def test_failed_image_never_becomes_a_template(self):
        for data,code in [({'error':{'message':'missing model'}},404),({'error':{'message':'error'}},200),
                          ({'data':[{'b64_json':'YWJj'}]},200)]:
            self.respond(data,code)
            r=self.client.post(self.path+'visual',json=self.frame)
            self.assertEqual(r.status_code,502)
            self.assertNotIn('X-AIEC-Image-Model',r.headers)
        self.assertEqual(self.stream.call_count,3)

    def test_only_declared_fields_authenticated_and_nonempty(self):
        for action, data in [('creative',dict(self.ad,prompt='  ')),('creative',dict(self.ad,api_key='x')),
                             ('visual',dict(self.frame,image='fake')),('visual',dict(self.frame,width='0'))]:
            self.assertEqual(self.client.post(self.path+action,json=data).status_code,422)
        del self.client.headers['Authorization']
        self.assertEqual(self.client.post(self.path+'creative',json=self.ad).status_code,401)
        self.stream.assert_not_called()

    def test_errors_redacted_no_retry_or_untrusted_url_fetch(self):
        self.respond({'error':'fake-unit-test-key'},401)
        r=self.client.post(self.path+'creative',json=self.ad)
        self.assertEqual(r.status_code,502)
        self.assertNotIn('fake-unit-test-key',r.text)
        self.stream.assert_called_once()
        self.respond({'data':[{'url':'https://127.0.0.1/secret'}]})
        self.assertEqual(self.client.post(self.path+'visual',json=self.frame).status_code,502)
        self.assertEqual(self.stream.call_count,2)
        self.stream.side_effect=httpx.ReadTimeout('timeout')
        self.assertEqual(self.client.post(self.path+'visual',json=self.frame).status_code,504)
        self.assertEqual(self.stream.call_count,3)

    def test_gateway_copy_keeps_source_checks_in_product_library(self):
        extract = {'商品名称':'杯子','功能':'防漏','材质':'','适用人群':'','使用场景':'','规格':''}
        self.respond({'choices':[{'message':{'content':json.dumps(extract)}}]})
        r=self.client.post(self.path+'extract',json={'source':'杯子，防漏。'})
        self.assertEqual(r.status_code,200,r.text)
        self.assertEqual(r.json()['data']['points'][0]['claim'],'防漏')
        self.assertEqual(self.client.post(self.path+'extract',json={'source':'随行杯'}).status_code,422)

    def test_server_key_file_and_missing_configuration(self):
        with tempfile.TemporaryDirectory() as d:
            f=Path(d)/'gateway.key'
            with patch.dict(os.environ,AIEC_GATEWAY_API_KEY='',AIEC_GATEWAY_KEY_FILE=str(f)):
                with self.assertRaises(Failure): gateway.credential()
                f.write_text('test-key\n')
                self.assertEqual(gateway.credential(),'test-key')
