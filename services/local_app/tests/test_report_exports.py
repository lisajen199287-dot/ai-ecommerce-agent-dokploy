"""Same immutable report, real two-format renderer and source/access/atomicity guards."""
import json,unittest
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4
from fastapi.testclient import TestClient
import test_reports
import test_creative_render
from aiec.api import create_app
from aiec.worker import Worker
from aiec.report_exports import definition
from aiec.report_pdf import Pages,svg_image
from aiec.font_resources import FontResources
from aiec.store import Failure,digest,encode
ASSETS=test_creative_render.ASSETS

class ExportTests(unittest.TestCase):
    make_source=test_reports.ReportTests.make_source
    metric=test_reports.ReportTests.metric
    widget=test_reports.ReportTests.widget
    save=test_reports.ReportTests.save
    mutate=test_reports.ReportTests.mutate
    pub_source=test_reports.ReportTests.pub_source
    submit=test_reports.ReportTests.submit
    finish=test_reports.ReportTests.finish
    tearDown=test_reports.ReportTests.tearDown
    def setUp(self):
        if ASSETS is None:raise RuntimeError('Use scripts/run_local_tests.py with fixed font assets,or set test_report_exports.ASSETS explicitly')
        test_reports.ReportTests.setUp(self);self.client.close();self.app=create_app(self.root,creative_font_assets_dir=ASSETS);self.store=self.app.state.store
        self.client=TestClient(self.app,base_url='http://127.0.0.1:8787',headers={'X-AIEC-Local':'1'});s=self.client.post('/local/session').json();self.client.headers['Authorization']='Bearer '+s['token'];test_reports.ReportTests.ready(self)
        self.worker=Worker(self.store,creative_font_assets_dir=ASSETS,report_clock=lambda:self.time);self.exports=self.app.state.report_exports
        self.report=self.finish(self.submit())['data']['report'];self.payload=dict(report_version=self.report['version'],formats=['pdf','markdown'])
    def export(self,payload=None,status=202,key=None):
        r=self.client.post(self.base+'/report-exports',json=payload or self.payload,headers={'Idempotency-Key':key or str(uuid4())});self.assertEqual(r.status_code,status,r.text);return r.json()['data'] if status==202 else r.json()
    def bytes(self,ref,status=200):
        r=self.client.get(self.base+'/artifacts/'+ref['id']+'/content');self.assertEqual(r.status_code,status,r.text[:200] if status!=200 else '');return r.content
    def artifact_count(self):
        with self.store.connection() as db:return db.execute("SELECT count(*) FROM objects WHERE kind='artifact'").fetchone()[0]
    def test_original_native_two_formats_exact_report_cached_job_and_restart(self):
        j=self.export(key='export');result=self.finish(j);self.assertEqual(result['data']['report_version'],self.report['version']);artifacts=result['data']['artifacts'];self.assertEqual(len(artifacts),2);self.assertEqual([a['media_type'] for a in artifacts],['application/pdf','text/markdown; charset=utf-8'])
        pdf,md=[self.bytes(a['version']) for a in artifacts];self.assertTrue(pdf.startswith(b'%PDF-'));self.assertTrue(pdf.rstrip().endswith(b'%%EOF'));self.assertIn('9007199254740993.12300',md.decode());self.assertIn('完整总量未知',md.decode());self.assertIn(self.report['version']['sha256'],md.decode());self.assertIn('| 未知',md.decode());self.assertIn('<svg',md.decode());self.assertNotIn('<script',md.decode())
        for a,content in zip(artifacts,[pdf,md]):self.assertEqual(digest(content),a['version']['sha256']);self.assertIn(self.report['version'],a['source_versions'])
        self.assertEqual(self.export(key='export')['id'],j['id']);create_app(self.root,creative_font_assets_dir=ASSETS)
        listing=self.client.get('/local/workspaces/'+self.w+'/report-exports').json()['data']['items'];self.assertEqual(listing[0]['result'],result)
    def test_input_formats_wrong_report_version_and_cross_workspace(self):
        self.export(dict(self.payload,formats=['pdf']),422);self.export(dict(self.payload,formats=['pdf','pdf']),422);self.export(dict(self.payload,formats=['pdf','html']),422)
        self.export(dict(self.payload,report_version=dict(self.report['version'],sha256='0'*64)),409)
        r=self.client.post('/v1/workspaces/'+self.other+'/report-exports',json=self.payload,headers={'Idempotency-Key':'other'});self.assertEqual(r.status_code,404)
    def test_missing_font_resources_503_before_job_and_keeps_existing_report(self):
        self.exports.fonts=FontResources(None)
        with self.store.connection() as db:before=db.execute('SELECT count(*) FROM jobs').fetchone()[0]
        self.export(status=503)
        with self.store.connection() as db:self.assertEqual(db.execute('SELECT count(*) FROM jobs').fetchone()[0],before)
        self.assertEqual(self.client.get(self.report_base+'/versions/'+self.report['version']['id']).status_code,200)
    def test_source_withdrawal_denies_cached_submit_history_and_exported_bytes(self):
        result=self.finish(self.export(key='cached'));artifact=result['data']['artifacts'][0]['version']
        with self.store.transaction() as db:db.execute("UPDATE origins SET origin='revoked' WHERE id=?",(self.source['id'],))
        self.bytes(artifact,403);self.export(status=403,key='cached');self.assertEqual(self.client.get('/local/workspaces/'+self.w+'/report-exports').status_code,403)
    def test_renderer_update_fences_queued_job_and_retry_does_not_migrate(self):
        job=self.export();changed=dict(definition(),method='changed-review-required')
        with patch('aiec.report_exports.definition',return_value=changed):
            failed=self.finish(job,False);self.assertEqual(failed['problems'][0]['status'],409)
            r=self.client.post(self.base+'/jobs/'+job['id']+':retry',json=dict(expected_revision=failed['revision']),headers={'Idempotency-Key':'retry'});self.assertEqual(r.status_code,409)
    def test_atomic_failure_rolls_back_both_files_and_explicit_retry_succeeds(self):
        job=self.export();before=self.artifact_count();original=self.store.put
        def fail(db,w,kind,*a,**kw):
            value=original(db,w,kind,*a,**kw)
            if kind=='report_export':raise RuntimeError('failure after wrapper insert')
            return value
        with patch.object(self.store,'put',side_effect=fail):failed=self.finish(job,False)
        self.assertEqual(self.artifact_count(),before)
        with self.store.connection() as db:self.assertEqual(db.execute('SELECT count(*) FROM report_export_artifacts').fetchone()[0],0)
        r=self.client.post(self.base+'/jobs/'+job['id']+':retry',json=dict(expected_revision=failed['revision']),headers={'Idempotency-Key':'retry'});self.assertEqual(r.status_code,200,r.text);self.finish(r.json()['data']);self.assertEqual(self.artifact_count(),before+2)
    def test_cancel_mid_calculation_preserves_no_partial_files(self):
        job=self.export();before=self.artifact_count();calculate=self.worker.report_exports.calculate
        def cancel(context,check):
            with self.store.transaction() as db:
                _,current=self.store.job(db,self.w,job['id']);self.worker.service.cancel(db,self.w,job['id'],dict(expected_revision=current['revision']))
            return calculate(context,check)
        with patch.object(self.worker.report_exports,'calculate',side_effect=cancel):self.worker.run_once()
        current=self.client.get(self.base+'/jobs/'+job['id']).json()['data'];self.assertEqual(current['state'],'cancelled');self.assertEqual(self.artifact_count(),before)
    def test_current_execute_role_is_required_at_publication(self):
        job=self.export();calculate=self.worker.report_exports.calculate
        def revoke(context,check):
            prepared=calculate(context,check)
            with self.store.transaction() as db:db.execute("UPDATE policy_permissions SET active=0 WHERE workspace=? AND capability='policy.execute'",(self.w,))
            return prepared
        with patch.object(self.worker.report_exports,'calculate',side_effect=revoke):self.finish(job,False)
        self.assertEqual(self.client.get('/local/workspaces/'+self.w+'/report-exports').json()['data']['items'],[])
    def test_renderer_rejects_external_svg_and_text_capacity_without_truncation(self):
        with self.assertRaises(Failure):svg_image(b'<svg viewBox="0 0 1000 300"><image href="https://invalid.example"/></svg>',1000,lambda:None)
        pages=Pages(FontResources(ASSETS).load(),lambda:None)
        with self.assertRaises(Failure) as error:pages.paragraph('A'*250001)
        self.assertEqual(error.exception.status,413)

    def test_exported_file_metadata_tampering_is_not_treated_as_valid_download(self):
        result=self.finish(self.export());ref=result['data']['artifacts'][0]['version']
        with self.store.transaction() as db:
            row=db.execute('SELECT body FROM objects WHERE id=?',(ref['id'],)).fetchone();body=json.loads(row[0]);body['media_type']='application/javascript';db.execute('UPDATE objects SET body=? WHERE id=?',(encode(body),ref['id']))
        self.bytes(ref,409)
    def test_missing_glyph_fails_with_codepoint_without_box_substitution(self):
        pages=Pages(FontResources(ASSETS).load(),lambda:None)
        with self.assertRaises(Failure) as error:pages.paragraph(chr(0x10ffff))
        self.assertEqual(error.exception.status,422);self.assertIn('U+10FFFF',error.exception.detail)

    def test_body_keeps_absolute_timestamp_word_and_all_graphemes(self):
        pages=Pages(FontResources(ASSETS).load(),lambda:None);stamp='2026-11-01T08:08:37.559173+00:00';value='中文说明'*15+stamp+'。'
        pages.paragraph(value)
        lines=[i['text'] for page in pages.pages for i in page if i['kind']=='text'];self.assertEqual(''.join(lines),value);self.assertTrue(any(stamp in line for line in lines))

    def test_empty_time_window_line_fallback_exports_notes_without_zero(self):
        payload=dict(self.p,window=dict(start='2026-11-02T00:00:00Z',end='2026-11-03T00:00:00Z',time_zone='UTC',market='fictional'))
        report=self.finish(self.submit(payload))['data']['report'];result=self.finish(self.export(dict(self.payload,report_version=report['version'])))
        md=self.bytes(result['data']['artifacts'][1]['version']).decode();self.assertIn('此窗口无可用观测记录',md);self.assertIn('未显示为0',md)
