import unittest
import uuid
from PIL import Image
from aiec.image_codec import png
import test_templates


class CreativeLibraryTests(unittest.TestCase):
    def setUp(self):
        f = test_templates.TemplateTests(methodName='runTest')
        f.setUp()
        self.addCleanup(f.doCleanups)
        self.f, self.client = f, f.c
        self.route = '/local/workspaces/'+f.w+'/creative-library'
        self.id = str(uuid.uuid4())
        self.path = self.route + '/' + self.id
        self.payload = dict(layout=test_templates.layout(), name='清新方形', tags=['清新'],
                            background=None, expected=None)

    def put(self, status=200, path=None):
        r = self.client.put(path or self.path,json=self.payload,headers={'Idempotency-Key':str(uuid.uuid4())})
        self.assertEqual(r.status_code,status,r.text)
        return r.json().get('data')

    def upload(self, size):
        r = self.client.post(self.f.base+'/artifacts', data={'purpose':'image'},
            files={'file':('template.png',png(Image.new('RGB',size,'#deedf8')),'image/png')},
            headers={'Idempotency-Key':str(uuid.uuid4())})
        self.assertEqual(r.status_code,200,r.text)
        return r.json()['data']['version']

    def test_background_and_edit_with_conflict_and_archive(self):
        ref = self.upload((1080,1080))
        self.payload['background']=ref
        original = self.put()
        self.assertEqual(original['background']['version'],ref)
        self.assertTrue(original['preview'])
        self.assertEqual(self.client.get(self.route).json()['data']['items'],[original])
        self.payload.update(expected=original['version'], name='夏日',tags=['清爽'])
        current = self.put()
        self.assertNotEqual(original['version'], current['version'])
        self.assertEqual(self.client.get(self.path).json()['data']['name'],'夏日')
        self.put(409)
        for archived in [True,False]:
            r=self.client.post(self.f.local+'/'+self.id+':archive',json=dict(archived=archived,expected_revision=current['revision']),
                               headers={'Idempotency-Key':str(uuid.uuid4())})
            self.assertEqual(r.status_code,200,r.text)
            current=self.client.get(self.path).json()['data']
            self.assertEqual(current['archived'],archived)
            self.assertEqual(len(self.client.get(self.route).json()['data']['items']),int(not archived))

    def test_bad_layout_size_cross_workspace_and_foreign_object(self):
        self.payload['background']=self.upload((1080,1080))
        self.put(404,self.path.replace(self.f.w,self.f.other))
        self.payload['background']=self.upload((90,80))
        self.put(422)
        self.payload['background']=self.f.upload()['version']
        self.put(422)
        self.payload['background']=None
        self.payload['layout']['layers'][0]['width']=1200
        self.put(422)
        self.assertFalse(self.client.get(self.route).json()['data']['items'])

    def test_reads_existing_and_plain_layouts(self):
        self.f.save(identifier=str(uuid.uuid4()),artifact=self.f.upload())
        plain=self.put()
        entries=self.client.get(self.route).json()['data']['items']
        self.assertEqual(len(entries),2)
        self.assertIsNone(plain['background'])
        self.assertEqual(plain['layout'],test_templates.layout())

