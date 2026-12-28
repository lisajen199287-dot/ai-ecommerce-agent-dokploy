"""End-to-end checks for the built-in, non-personal five member sample."""
from datetime import datetime, timedelta, timezone
from pathlib import Path
import unittest
import uuid
import test_tagging
from test_tagging import condition, tag

SAMPLE=(Path(__file__).parents[1]/'fixtures/member-audience.csv').read_text().rstrip('\n')


class MemberTargetingTests(unittest.TestCase):
    def setUp(self):
        self.f=test_tagging.TaggingTests(methodName='runTest')
        self.f.setUp()
        self.addCleanup(self.f.tearDown)
        self.c,self.base,self.local=self.f.c,self.f.base,'/local/workspaces/'+self.f.w
        self.evaluation=dict(calculation_mode='evaluation', purpose='analytics')

    def policy(self,definition):
        return self.f.post('/business-policies',dict(name='会员测试',purpose='analytics',definition=definition))['definition']['version']

    def put(self,path,body):
        response=self.c.put(path,json=body,headers={'Idempotency-Key':str(uuid.uuid4())})
        self.assertEqual(response.status_code,200,response.text)
        return response.json()['data']

    def build(self,text=SAMPLE):
        names=text.splitlines()[0].split(',')
        fields=[dict(source_field=k,target=dict(id='field_'+str(i),label=k,type='text' if i else 'identifier',required=False)) for i,k in enumerate(names)]
        mapping=self.policy(dict(kind='field_mapping',dataset_kind='consumer',fields=fields,identity_fields=['field_0']))
        up=self.c.post(self.base+'/artifacts',files={'file':('members.csv',text,'text/csv')},data={'purpose':'source_data'},headers={'Idempotency-Key':str(uuid.uuid4())})
        raw=self.f.result(self.f.post('/datasets',dict(name='示例会员',dataset_kind='consumer',source=dict(mode='artifact',artifact_version=up.json()['data']['version']),mapping_version=mapping,purpose='analytics',maximum_records=500),202))['snapshot']['version']
        standard=self.policy(dict(kind='standardization',duplicate_keys=['field_0'],duplicate_mode='merge_exact',
            transformations=[dict(field_id='field_3',operation='parse_decimal')],imputations=[],unresolved_missing='retain_unknown'))
        source=self.f.result(self.f.post('/datasets:standardize',dict(source_versions=[raw],rule_version=standard,**self.evaluation),202))['data']['dataset_version']
        policy=self.f.policy([tag('gold',condition('field_2','eq','黄金会员')),tag('spent',condition('field_3','gte','200'))])
        tags=self.f.result(self.f.calculate([source],policy))['data']['tag_snapshot']
        k=self.put(self.local+'/tag-knowledge/'+str(uuid.uuid4())+'/versions',dict(name='测试标签',description='仅虚构会员',snapshot_version=tags,expected_version=None,confirmed_public_or_fictional=True,**self.evaluation))
        snapshot=self.c.get(self.base+'/datasets/'+tags['id']+'?purpose=analytics').json()['data']['snapshot']
        rule=self.policy(dict(kind='profile',profile_mode='members',consumer_namespace='members-'+source['id'],tag_fields=snapshot['fields'],tag_identity_fields=['field_0']))
        return self.f.result(self.f.post('/profiles:refresh',dict(tag_versions=[tags],behavior_versions=[],profile_rule_version=rule,tag_knowledge_version=k['knowledge']['version'],schedule=dict(frequency='manual',time_zone='Asia/Shanghai'),**self.evaluation),202))['data']['profile_snapshot']

    def test_member_demo_exact_source_and_grouped_exclusions(self):
        profile=self.build()
        setup=self.c.get(self.local+'/audience-packages/setup?profile='+profile['id'])
        self.assertEqual(setup.status_code,200,setup.text)
        setup=setup.json()['data']
        self.assertTrue(setup['fixture_only'])
        rules=dict(combine='and',missing='unknown',groups=[
            dict(combine='or',conditions=[condition('tag:gold','eq',True),condition('tag:spent','eq',True)]),
            dict(combine='and',conditions=[condition('tag:gold','eq',True,True)])])
        saved=self.put(self.base+'/audiences/'+str(uuid.uuid4())+'/versions',dict(name='消费满200且非黄金',profile_version=profile,rules=rules,expected_version=None,**self.evaluation))['audience_version']
        counts=self.f.post('/audiences:preview',dict(audience_version=saved,**self.evaluation))['data']
        self.assertEqual(counts['matched']['value'],1)
        payload=dict(profile_snapshot=profile,audience_version=saved,purpose='advertising',destination=None,format='csv')
        self.f.post('/audience-packages',payload,403)
        self.f.post('/audience-package-permissions',dict(profile_version=profile,basis_version=setup['basis_version'],expected_version=None,expires_at=(datetime.now(timezone.utc)+timedelta(hours=1)).isoformat(),decisions=[dict(identity=i,state='allow') for i in setup['identities']]))
        for fmt in ('csv','json'):
            result=self.f.result(self.f.post('/audience-packages',dict(payload,format=fmt),202))['data']
            pkg=self.c.get(self.base+'/audience-packages/'+result['package_version']['id']).json()['data']
            self.assertEqual([m['identity'] for m in pkg['members']],[['U003']])
            self.assertTrue(pkg['fixture_only'])
            content=self.c.get(self.base+'/artifacts/'+result['artifact']['version']['id']+'/content')
            self.assertEqual(content.status_code,200)
            self.assertIn('U003',content.text)
            self.assertNotIn('U001',content.text)
        item=self.c.get(self.local+'/audience-packages/saved').json()['data']['items'][0]
        self.assertEqual(item['matched'],1)
        self.assertEqual(set(item['outputs']),{'csv','json'})
        self.assertNotIn('members',item)

    def test_same_ids_in_another_file_cannot_inherit_test_export(self):
        profile=self.build(SAMPLE.replace('358.00','359.00'))
        response=self.c.get(self.local+'/audience-packages/setup?profile='+profile['id'])
        self.assertEqual(response.status_code,403,response.text)
