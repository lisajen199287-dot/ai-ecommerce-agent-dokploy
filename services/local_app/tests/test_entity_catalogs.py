"""Literal reference resolution over HTTP, source Unicode and immutable access."""
import copy
import unittest
import uuid
from unittest.mock import patch
import test_application

class EntityCatalogTests(unittest.TestCase):
    def setUp(self):
        self.f=test_application.WorkflowTests(methodName='runTest');self.f.setUp();self.addCleanup(self.f.tearDown)
        self.c=self.f.client;self.w=self.f.workspace;self.store=self.f.app.state.store
        self.base='/local/workspaces/'+self.w+'/support/entities'
        self.identifier=str(uuid.uuid4());self.path=self.base+'/catalogs/'+self.identifier
    def entry(self,kind,name,*aliases):
        return dict(id=str(uuid.uuid4()),kind=kind,canonical_name=name,aliases=list(aliases or [name]))
    def payload(self,entries=None,**changes):
        p=dict(name='明确虚构参考词表🙂',entries=entries or [self.entry('brand','Cedar')],active=True,confirmed_reference_content=True,expected_version=None);p.update(changes);return p
    def save(self,p=None,status=200,key=None,path=None):
        r=self.c.put(path or self.path,json=p or self.payload(),headers={'Idempotency-Key':key or str(uuid.uuid4())})
        self.assertEqual(r.status_code,status,r.text);return r.json().get('data')
    def preview(self,v,text,status=200,path=None):
        r=self.c.post((path or self.path)+'/preview',json=dict(catalog_version=v['version'],text=text))
        self.assertEqual(r.status_code,status,r.text);return r.json().get('data')
    def test_utf16_exact_unicode_ascii_boundaries_and_no_business_verification(self):
        p=self.payload([self.entry('brand','青禾','青禾'),self.entry('product','Cedar Cup','Cedar Cup'),self.entry('variant','蓝色','蓝色')]);v=self.save(p)
        text='😀青禾的 Cedar Cup 蓝色；XCedar Cup不匹配。'
        result=self.preview(v,text);self.assertEqual([m['alias'] for m in result['matches']],['青禾','Cedar Cup','蓝色'])
        for m in result['matches']:
            position=m['position'];raw=text.encode('utf-16-le')[position['start']*2:position['end']*2].decode('utf-16-le')
            self.assertEqual(raw,m['alias']);self.assertEqual(position['offset_unit'],'utf16_code_unit')
        self.assertFalse(result['identity_or_business_claim_verified'])
        self.assertEqual(self.preview(v,'cedar cup')['matches'],[])
    def test_brand_and_product_nesting_longest_same_kind_and_unknown_not_guessed(self):
        entries=[self.entry('brand','Cedar'),self.entry('product','Cedar Cup'),self.entry('product','Cup')]
        v=self.save(self.payload(entries));result=self.preview(v,'Cedar Cup and Unknown Thing')
        self.assertEqual({(x['kind'],x['alias']) for x in result['matches']},{('brand','Cedar'),('product','Cedar Cup')})
        self.assertEqual(result['ambiguous'],[])
    def test_same_alias_same_kind_or_cross_kind_and_crossing_are_ambiguous(self):
        for entries,text in [
            ([self.entry('brand','A','Summit'),self.entry('brand','B','Summit')],'Summit'),
            ([self.entry('brand','A','Summit'),self.entry('product','B','Summit')],'Summit'),
            ([self.entry('product','A','青禾蓝'),self.entry('product','B','蓝杯')],'青禾蓝杯')]:
            v=self.save(self.payload(entries),path=self.base+'/catalogs/'+str(uuid.uuid4()))
            result=self.preview(v,text,path=self.base+'/catalogs/'+v['catalog_id'])
            self.assertEqual(result['matches'],[]);self.assertEqual(len(result['ambiguous']),1)
            self.assertEqual(len(result['ambiguous'][0]['candidates']),2)
    def test_ambiguous_longer_alias_does_not_silently_select_shorter_reference(self):
        entries=[self.entry('product','A','Cedar Cup'),self.entry('product','B','Cedar Cup'),self.entry('product','Cup')]
        v=self.save(self.payload(entries));self.assertEqual(self.preview(v,'Cedar Cup')['matches'],[])
    def test_version_cas_pause_and_exact_key_preserve_history(self):
        p=self.payload();v1=self.save(p,key='once');self.assertEqual(self.save(p,key='once'),v1)
        self.save(dict(p,name='different'),409,key='once')
        v2=self.save(dict(p,name='第二版',active=False,expected_version=v1['version']))
        self.assertEqual(v2['version']['revision'],2);self.preview(v1,'Cedar',409);self.preview(v2,'Cedar',409)
        self.save(p,409)
        history=self.c.get(self.path+'/versions').json()['data']['items'];self.assertEqual(history,[v2,v1])
        self.assertEqual(self.save(p,key='once'),v1)
    def test_fixed_cursor_does_not_include_new_head_and_binds_resource_limit(self):
        for i in range(3):self.save(path=self.base+'/catalogs/'+str(uuid.uuid4()))
        page=self.c.get(self.base+'/catalogs?limit=1').json()['data'];seen=list(page['items']);cursor=page['page']['next_cursor']
        self.save(path=self.base+'/catalogs/'+str(uuid.uuid4()))
        first_cursor=cursor
        while cursor:
            following=self.c.get(self.base+'/catalogs',params=dict(limit=1,cursor=cursor)).json()['data']
            self.assertEqual(following['page']['snapshot_version'],page['page']['snapshot_version']);seen+=following['items'];cursor=following['page']['next_cursor']
        self.assertEqual(len(seen),3)
        self.assertEqual(self.c.get(self.base+'/catalogs',params=dict(limit=2,cursor=first_cursor)).status_code,409)
    def test_role_source_org_workspace_and_cached_results_rechecked(self):
        p=self.payload();v=self.save(p,key='same')
        other='/local/workspaces/'+self.f.other+'/support/entities/catalogs/'+self.identifier
        self.assertEqual(self.c.get(other).status_code,404);self.preview(v,'Cedar',404,path=other)
        with self.store.transaction() as db:db.execute("UPDATE origins SET origin='quarantined' WHERE id=?",(v['version']['id'],))
        self.save(p,403,key='same');self.assertEqual(self.c.get(self.path).status_code,403);self.preview(v,'Cedar',403)
    def test_write_and_read_capabilities_remain_separate(self):
        p=self.payload();v=self.save(p)
        with self.store.transaction() as db:db.execute("UPDATE support_permissions SET active=0 WHERE workspace=? AND capability='support.draft'",(self.w,))
        self.assertEqual(self.c.get(self.path).status_code,200);self.save(p,403);self.preview(v,'Cedar')
        with self.store.transaction() as db:db.execute("UPDATE policy_permissions SET active=0 WHERE workspace=? AND capability='policy.read'",(self.w,))
        self.assertEqual(self.c.get(self.path).status_code,403);self.preview(v,'Cedar',403)
    def test_invalid_reference_input_fails_without_partial_write(self):
        p=self.payload();bad=[]
        bad.append(dict(p,confirmed_reference_content=False));bad.append(dict(p,name='bad\x00name'));bad.append(dict(p,entries=p['entries']*2))
        e=p['entries'][0];bad.append(dict(p,entries=[dict(e,aliases=['Cedar','Cedar'])]));bad.append(dict(p,entries=[dict(e,kind='guess')]))
        bad.append(dict(p,entries=[dict(e,aliases=['\ud800'])]));bad.append(dict(p,unexpected=True))
        for value in bad:
            # ensure_ascii preserves deliberately malformed Unicode for server validation.
            import json
            r=self.c.put(self.path,content=json.dumps(value,ensure_ascii=True),headers={'Idempotency-Key':str(uuid.uuid4()),'Content-Type':'application/json'})
            self.assertEqual(r.status_code,422,r.text)
        with self.store.connection() as db:self.assertEqual(db.execute('SELECT count(*) FROM entity_catalog_heads').fetchone()[0],0)
    def test_transaction_failure_rolls_back_object_and_head_and_command(self):
        original=self.store.put
        def fail(db,w,kind,body,**kwargs):
            value=original(db,w,kind,body,**kwargs)
            if kind=='entity_reference_catalog':raise RuntimeError('injected-after-insert')
            return value
        with patch.object(self.store,'put',side_effect=fail),self.assertRaisesRegex(RuntimeError,'injected-after-insert'):self.save()
        with self.store.connection() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM objects WHERE kind='entity_reference_catalog'").fetchone()[0],0)
            self.assertEqual(db.execute('SELECT count(*) FROM entity_catalog_heads').fetchone()[0],0)
    def test_operator_setup_does_not_claim_neural_extraction(self):
        value=self.c.get(self.base+'/setup').json()['data'];self.assertTrue(value['can_write']);self.assertEqual(value['neural_extraction'],'not_configured')
