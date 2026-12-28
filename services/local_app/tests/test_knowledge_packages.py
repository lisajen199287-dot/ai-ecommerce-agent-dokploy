import csv
import io
import json
import unittest
import uuid
from unittest.mock import patch
import test_packages as fixture
from test_tagging import condition


class KnowledgePackageTests(unittest.TestCase):
    def setUp(self):
        self.f=fixture.PackageTests(methodName='runTest');self.f.setUp();self.addCleanup(self.f.doCleanups)
        self.c,self.w,self.base,self.store=self.f.c,self.f.w,self.f.base,self.f.app.state.store
        self.local='/local/workspaces/'+self.w+'/tag-knowledge';self.identifier=str(uuid.uuid4())
        self.bind_profile(self.f.profile)

    def bind_profile(self,profile,expected=None):
        with self.store.connection() as db:
            payload=json.loads(db.execute("SELECT input FROM jobs WHERE workspace=? AND json_extract(body,'$.output_version.id')=?",(self.w,profile['id'])).fetchone()[0])
        self.payload=dict(name='Fixed synthetic package knowledge',description='Only exact existing fixture lineage',snapshot_version=payload['tag_versions'][0],expected_version=expected,calculation_mode='evaluation',purpose='analytics',confirmed_public_or_fictional=True)
        r=self.c.put(self.local+'/'+self.identifier+'/versions',json=self.payload,headers={'Idempotency-Key':str(uuid.uuid4())});self.assertEqual(r.status_code,200,r.text);self.knowledge=r.json()['data']
        job=self.f.f.post('/profiles:refresh',dict(payload,tag_knowledge_version=self.knowledge['knowledge']['version']),202)
        self.f.profile=self.f.f.result(job)['data']['profile_snapshot'];self.f.save_rule(condition('tag:outdoor','eq',True))

    def test_knowledge_tag_preview_and_exact_synthetic_package_bytes(self):
        preview=self.f.f.post('/audiences:preview',dict(audience_version=self.f.audience,calculation_mode='evaluation',purpose='analytics'))['data']
        self.assertEqual((preview['matched']['value'],preview['unknown']['value']),(2,1))
        self.f.grant();job=self.f.prepare();data=self.f.f.result(job)['data'];self.assertEqual((data['eligible'],data['excluded']),(1,1))
        r=self.c.get(self.base+'/artifacts/'+data['artifact']['version']['id']+'/content');self.assertEqual(r.status_code,200,r.text)
        rows=list(csv.DictReader(io.StringIO(r.text)));self.assertEqual([row['consumer_id'] for row in rows],['SIM-A']);self.assertTrue(all(row['usage_scope']=='local_synthetic_fixture_only' for row in rows))

    def archive(self):
        r=self.c.post(self.local+'/'+self.identifier+'/maintain',json=dict(expected_head=self.knowledge['head']['version'],archived=True),headers={'Idempotency-Key':str(uuid.uuid4())});self.assertEqual(r.status_code,200,r.text)

    def test_unknown_matched_permission_still_blocks_the_entire_package(self):
        self.f.grant({'SIM-A':'allow','SIM-B':'unknown','SIM-C':'deny','SIM-D':'allow'})
        r=self.f.prepare(key='knowledge-unknown');self.assertEqual(r.status_code,403,r.text);self.assertEqual(self.f.count('audience_package'),0)

    def test_archiving_knowledge_fences_queued_package_and_cached_submission(self):
        self.f.grant();r=self.f.prepare(key='knowledge-queued');self.assertEqual(r.status_code,202,r.text);job=r.json()['data'];self.archive()
        self.assertEqual(self.f.prepare(key='knowledge-queued').status_code,409);self.f.f.worker.run_once();self.assertEqual(self.f.job(job)['state'],'failed');self.assertEqual(self.f.count('audience_package'),0)

    def test_knowledge_revision_during_calculation_does_not_publish_partial_file(self):
        self.f.grant();job=self.f.prepare();before=self.f.count('artifact');calculate=self.f.f.worker.packages.calculate
        def revise(context,check):
            result=calculate(context,check);payload=dict(self.payload,expected_version=self.knowledge['knowledge']['version'],description='Revised while package runs');r=self.c.put(self.local+'/'+self.identifier+'/versions',json=payload,headers={'Idempotency-Key':str(uuid.uuid4())});self.assertEqual(r.status_code,200,r.text);return result
        with patch.object(self.f.f.worker.packages,'calculate',side_effect=revise):self.f.f.worker.run_once()
        self.assertEqual(self.f.job(job)['state'],'failed');self.assertEqual(self.f.count('audience_package'),0);self.assertEqual(self.f.count('artifact'),before)

    def test_source_revocation_blocks_prepared_file_and_new_package(self):
        self.f.grant();data=self.f.f.result(self.f.prepare())['data'];path=self.base+'/artifacts/'+data['artifact']['version']['id']
        with self.store.transaction() as db:db.execute("UPDATE origins SET origin='quarantined' WHERE id=?",(self.payload['snapshot_version']['id'],))
        self.assertEqual(self.c.get(path+'/content').status_code,403);self.assertEqual(self.f.prepare(key='knowledge-revoked').status_code,403)

    def test_knowledge_cannot_promote_nonexact_csv_into_synthetic_permission(self):
        other=self.f.make_profile(fixture.CONSUMERS.replace('欧洲','美洲'));self.bind_profile(other,self.knowledge['knowledge']['version'])
        r=self.c.get('/local/workspaces/'+self.w+'/audience-packages/setup?profile='+self.f.profile['id']);self.assertEqual(r.status_code,403,r.text);self.assertEqual(self.f.count('package_permission'),0)


if __name__=='__main__':unittest.main()
