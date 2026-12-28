import copy
import json
import tempfile
import unittest
import uuid
from unittest.mock import patch
from jsonschema.exceptions import ValidationError
from aiec.contracts import Contracts
from fastapi.testclient import TestClient
from aiec.api import create_app
from aiec.store import digest


def layout():
    return dict(format='aiec-template-v1',canvas=dict(width=1080,height=1080,background='#FFFFFF'),layers=[
        dict(id='product',kind='subject',x=80,y=100,width=500,height=780),
        dict(id='title',kind='text',role='headline',x=620,y=160,width=380,height=200,font_size=64,color='#163F46',align='left')])


class TemplateTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.app=create_app(self.temp.name);self.c=TestClient(self.app,base_url='http://127.0.0.1:8787',headers={'X-AIEC-Local':'1'});self.addCleanup(self.c.close)
        s=self.c.post('/local/session').json();self.w=s['workspaces'][0]['id'];self.other=s['workspaces'][1]['id'];self.c.headers['Authorization']='Bearer '+s['token'];self.base='/v1/workspaces/'+self.w;self.local='/local/workspaces/'+self.w+'/templates'

    def upload(self,content=None,status=200):
        data=json.dumps(layout(),ensure_ascii=False).encode() if content is None else content
        r=self.c.post(self.base+'/artifacts',data={'purpose':'template'},files={'file':('layout.json',data,'text/plain')},headers={'Idempotency-Key':str(uuid.uuid4())});self.assertEqual(r.status_code,status,r.text);return r.json().get('data')

    def save(self,identifier=None,expected=None,artifact=None,name='方形留白',tags=None,key=None,status=200):
        r=self.c.put(self.base+'/templates/'+(identifier or str(uuid.uuid4()))+'/versions',json=dict(name=name,dimensions=dict(width=1080,height=1080),style_tags=tags or ['简洁'],layout_artifact=artifact or self.upload(),expected_version=expected,calculation_mode='evaluation',purpose='analytics'),headers={'Idempotency-Key':key or str(uuid.uuid4())});self.assertEqual(r.status_code,status,r.text);return r.json().get('data',{}).get('data')

    def test_public_upload_save_list_and_exact_artifact(self):
        a=self.upload();identifier=str(uuid.uuid4());v=self.save(identifier=identifier,artifact=a)['template']
        self.assertEqual(v['layout_artifact'],a);self.assertEqual(self.c.get(self.base+'/artifacts/'+a['version']['id']+'/content').content,json.dumps(layout(),ensure_ascii=False).encode())
        page=self.c.get(self.base+'/templates?calculation_mode=evaluation&purpose=analytics&width=1080&height=1080&style='+__import__('urllib.parse',fromlist=['quote']).quote('简洁')).json()['data'];self.assertEqual(page['items'],[v])
        detail=self.c.get(self.local+'/'+identifier).json()['data'];self.assertEqual(detail['template'],v);self.assertEqual(detail['layout'],layout());self.assertFalse(detail['head']['archived'])
        self.assertEqual(self.c.get('/v1/workspaces/'+self.other+'/templates?calculation_mode=evaluation&purpose=analytics').json()['data']['items'],[])

    def test_invalid_uploads_keep_prior_versions_and_return_field_location(self):
        self.save();before=self.c.get(self.base+'/templates?calculation_mode=evaluation&purpose=analytics').json()['data']['items']
        cases=[b'<svg onload="x"/>',b'{"format":NaN}',b'{"format":"aiec-template-v1","format":"x"}',b'x'*65537]
        for value in cases:self.upload(value,status=413 if len(value)>65536 else 422)
        for transform in [lambda v:v['layers'][0].update(x=-1),lambda v:v['layers'][0].update(width=1001),lambda v:v['layers'][0].update(url='https://invalid.test'),lambda v:v['layers'][1].update(font_size=True),lambda v:v.update(script='evil')]:
            value=layout();transform(value);r=self.c.post(self.base+'/artifacts',data={'purpose':'template'},files={'file':('bad.json',json.dumps(value).encode(),'application/json')},headers={'Idempotency-Key':str(uuid.uuid4())});self.assertEqual(r.status_code,422,r.text);self.assertIn('模板',r.json()['detail'])
        wrong_slot=layout();wrong_slot['layers'][0].update(kind='text',role='subject',font_size=20,color='#163F46',align='left');self.upload(json.dumps(wrong_slot).encode(),status=422)
        self.assertEqual(self.c.get(self.base+'/templates?calculation_mode=evaluation&purpose=analytics').json()['data']['items'],before)

    def test_edit_CAS_idempotency_and_history_are_independent(self):
        identifier=str(uuid.uuid4());a=self.upload();v1=self.save(identifier=identifier,artifact=a,key='create')['template'];self.assertEqual(self.save(identifier=identifier,artifact=a,key='create')['template'],v1)
        v2=self.save(identifier=identifier,expected=v1['version'],artifact=a,name='改版')['template'];self.save(identifier=identifier,expected=v1['version'],artifact=a,name='旧并发稿',status=409)
        detail=self.c.get(self.local+'/'+identifier).json()['data'];self.assertEqual(detail['template'],v2);self.assertEqual(detail['head']['revision'],2)
        old=self.c.get(self.local+'/versions/'+v1['version']['id']).json()['data'];self.assertEqual(old['template'],v1);self.assertEqual(old['template_id'],identifier)
        history=self.c.get(self.local+'/'+identifier+'/history?limit=1').json()['data'];self.assertEqual(history['items'][0]['template'],v2);self.assertTrue(history['page']['has_more'])
        self.assertEqual(self.c.get(self.local+'/'+identifier+'/history?limit=1&cursor='+history['page']['next_cursor']).json()['data']['items'][0]['template'],v1)

    def test_filtered_pagination_freezes_versions_and_scope(self):
        ids=[str(uuid.uuid4()) for _ in range(3)];a=self.upload();vs=[self.save(identifier=i,artifact=a,name='模板'+str(n))['template'] for n,i in enumerate(ids)]
        page=self.c.get(self.base+'/templates?calculation_mode=evaluation&purpose=analytics&width=1080&limit=1').json()['data'];cursor=page['page']['next_cursor'];self.save(identifier=ids[0],artifact=a,expected=vs[0]['version'],name='后来的修改')
        tail=self.c.get(self.base+'/templates?calculation_mode=evaluation&purpose=analytics&width=1080&limit=1&cursor='+cursor).json()['data'];self.assertIn(tail['items'][0],vs)
        self.assertEqual(self.c.get(self.base+'/templates?calculation_mode=evaluation&purpose=analytics&width=999&limit=1&cursor='+cursor).status_code,409)
        self.assertEqual(self.c.get(self.base+'/templates?calculation_mode=evaluation&purpose=analytics&width=0').status_code,422);self.assertEqual(self.c.get(self.base+'/templates?calculation_mode=evaluation&purpose=analytics&style=x&style=y').status_code,422)

    def test_cross_space_wrong_ref_and_membership_revocation(self):
        identifier=str(uuid.uuid4());a=self.upload();v=self.save(identifier=identifier,artifact=a)['template'];self.assertEqual(self.c.get('/local/workspaces/'+self.other+'/templates/'+identifier).status_code,404)
        wrong=copy.deepcopy(a);wrong['byte_length']+=1;self.save(artifact=wrong,status=409)
        wrong=copy.deepcopy(a);wrong['version']['sha256']='0'*64;self.save(artifact=wrong,status=409)
        with self.app.state.store.connection() as db:db.execute('UPDATE objects SET content=? WHERE id=?',(b'changed',a['version']['id']))
        self.save(artifact=a,status=409)
        with self.app.state.store.connection() as db:actor=self.app.state.store.context(db)['actor'];db.execute('UPDATE members SET active=0 WHERE actor=? AND workspace=?',(actor,self.w))
        self.assertEqual(self.c.get(self.local+'/'+identifier).status_code,404)

    def test_invalid_output_rolls_back_head_objects_and_command_receipt(self):
        identifier=str(uuid.uuid4());a=self.upload();v=self.save(identifier=identifier,artifact=a)['template']
        original=Contracts.output
        def reject(self,operation,*args):
            if operation=='saveTemplate':raise ValidationError('injected invalid response')
            return original(self,operation,*args)
        with self.app.state.store.connection() as db:before=db.execute('SELECT count(*) FROM objects').fetchone()[0]
        with patch.object(Contracts,'output',reject):self.save(identifier=identifier,expected=v['version'],artifact=a,name='失败修改',status=500,key='failed-response')
        self.assertEqual(self.c.get(self.local+'/'+identifier).json()['data']['template'],v)
        with self.app.state.store.connection() as db:
            self.assertEqual(db.execute('SELECT count(*) FROM objects').fetchone()[0],before);self.assertFalse(db.execute("SELECT 1 FROM commands WHERE key='failed-response'").fetchone())

    def test_layout_dimension_mismatch_starters_and_wrong_artifact_kind(self):
        starters=self.c.get(self.local+'/setup').json()['data']['starters'];self.assertEqual(len(starters),3)
        for s in starters:self.upload(json.dumps(s['layout']).encode())
        a=self.upload();p=dict(name='错误尺寸',style_tags=[],dimensions=dict(width=600,height=628),layout_artifact=a,expected_version=None,calculation_mode='evaluation',purpose='analytics')
        r=self.c.put(self.base+'/templates/'+str(uuid.uuid4())+'/versions',json=p,headers={'Idempotency-Key':'wrong-size'});self.assertEqual(r.status_code,422,r.text)
        self.assertEqual(self.c.get(self.base+'/templates?calculation_mode=evaluation&purpose=analytics').json()['data']['items'],[])

    def test_business_purpose_never_silently_falls_back_to_local_layout_test(self):
        self.assertEqual(self.c.get(self.base+'/templates').status_code,403)
        for mode,purpose in [('business','advertising'),('evaluation','advertising'),('business','analytics')]:
            self.assertEqual(self.c.get(self.base+'/templates?calculation_mode='+mode+'&purpose='+purpose).status_code,403)
        a=self.upload();p=dict(name='测试',style_tags=[],dimensions=dict(width=1080,height=1080),layout_artifact=a,expected_version=None,calculation_mode='business',purpose='advertising')
        r=self.c.put(self.base+'/templates/'+str(uuid.uuid4())+'/versions',json=p,headers={'Idempotency-Key':'not-advertising'});self.assertEqual(r.status_code,403,r.text)

    def test_archive_restore_revision_and_fixed_history(self):
        identifier=str(uuid.uuid4());v=self.save(identifier=identifier)['template'];body=dict(expected_revision=1,archived=True)
        r=self.c.post(self.local+'/'+identifier+':archive',json=body,headers={'Idempotency-Key':'archive'});self.assertEqual(r.status_code,200,r.text)
        self.assertEqual(self.c.get(self.base+'/templates?calculation_mode=evaluation&purpose=analytics').json()['data']['items'],[])
        self.assertEqual(self.c.get(self.local+'?archived=true').json()['data']['items'][0]['template'],v)
        self.save(identifier=identifier,expected=v['version'],status=409)
        r=self.c.post(self.local+'/'+identifier+':archive',json=dict(expected_revision=2,archived=False),headers={'Idempotency-Key':'restore'});self.assertEqual(r.status_code,200,r.text)
        self.assertEqual(self.c.get(self.base+'/templates?calculation_mode=evaluation&purpose=analytics').json()['data']['items'],[v])
