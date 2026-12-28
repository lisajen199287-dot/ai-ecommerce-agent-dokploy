"""Atomic same-report PDF/Markdown exports with fixed renderer and source guards."""
from pathlib import Path
import importlib.metadata
import json
from .reports import Reports,distinct,ENGINE
from .font_resources import FontResources,LOCK
from .report_markdown import markdown
from .report_pdf import pdf
from .service import Service
from .store import Failure,digest,encode,now

METHOD='same-report-a4-raster300-markdown-svg-v1'
def definition():
    return dict(method=METHOD,fonts=LOCK,runtime={'reportlab':'4.4.9','charset-normalizer':'3.5.2'},
        code={n:digest(Path(__file__).with_name(n).read_bytes()) for n in ['report_exports.py','report_pdf.py','report_markdown.py','font_resources.py','creative_render.py']},fixed_layout='A4/300dpi/lossless glyph images;PDF text is not searchable;Markdown editable',limits=dict(pages=200,text_characters=250000,pdf_bytes=64*1024*1024,markdown_bytes=16*1024*1024))

class ReportExports:
    def __init__(self,store,contracts,font_assets_dir=None):
        self.store,self.contracts=store,contracts;self.reports=Reports(store,contracts);self.fonts=FontResources(font_assets_dir);self.service=Service(store,contracts)
    def initialize(self):
        self.reports.initialize()
        with self.store.connection() as db:db.execute('CREATE TABLE IF NOT EXISTS report_export_artifacts(workspace TEXT,artifact TEXT,export TEXT NOT NULL,PRIMARY KEY(workspace,artifact))')
    def profile(self,db,actor,w):
        self.reports.sources.boards.guard(db,actor,w);body=definition();key='report_renderer:'+w;row=db.execute('SELECT value FROM settings WHERE key=?',(key,)).fetchone()
        if row:
            old=self.reports.sources.object(db,w,json.loads(row[0]),'report_renderer')
            if old['definition']==body:return old
        value=self.store.put(db,w,'report_renderer',dict(definition=body,created_at=now()));db.execute('INSERT OR REPLACE INTO settings VALUES(?,?)',(key,encode(value['version'])));return value
    def runtime(self):
        if any(importlib.metadata.version(k)!=v for k,v in definition()['runtime'].items()):raise Failure(503,'报告导出运行库版本与固定协议不同。','capability_unverified')
        return self.fonts.load()
    def prepare(self,db,actor,w,p,refs=None,runtime=True):
        self.contracts.input('exportReport',p);self.reports.sources.boards.access.guard(db,actor,w,'policy.execute')
        report=self.reports.read(db,actor,w,p['report_version']['id'])
        if report['version']!=p['report_version']:raise Failure(409,'报告版本不同，请重新载入。','version_conflict')
        profile=self.profile(db,actor,w);current=distinct([report['version'],profile['version'],*report['source_versions']])
        if refs is not None and current!=refs:raise Failure(409,'导出实现或输入已改变，旧任务没有自动迁移。','version_conflict')
        if runtime:self.runtime()
        return dict(report=report,renderer=profile,refs=current)
    def artifact(self,db,actor,w,ref):
        self.reports.artifact_access(db,actor,w,self.store.object(db,w,ref['id'],'artifact',ref)[0]);value,content=self.store.object(db,w,ref['id'],'artifact',ref)
        if content is None or digest(content)!=ref['sha256'] or len(content)!=value['byte_length']:raise Failure(409,'报告附件字节不同。','version_conflict')
        return dict(value,content=content)
    def execution(self,db,actor,w,p,refs):
        context=self.prepare(db,actor,w,p,refs);report=context['report']['report'];sections=report['sections']
        if not sections or len(sections[0]['charts'])!=1 or sections[0]['charts'][0]['media_type']!='application/json':raise Failure(422,'报告版本缺少同源结构化附件，未猜测图表数据。')
        structured_artifact=self.artifact(db,actor,w,sections[0]['charts'][0]['version'])
        try:structured=json.loads(structured_artifact['content'])
        except (ValueError,UnicodeError):raise Failure(409,'报告结构化附件无法读取。','version_conflict') from None
        if structured.get('model',{}).get('engine')!=ENGINE or structured.get('window')!=report['window'] or structured.get('as_of')!=context['report']['as_of'] or len(structured.get('metrics',[]))!=len(sections)-1:raise Failure(422,'此报告结构版本尚未支持一致导出，未重新生成内容。')
        entries=[dict(charts=[dict(structured_artifact,kind='data')],series=None)];total_points=0
        for section,item in zip(sections[1:],structured['metrics']):
            series=item['series'];publication=item['publication'];actual=self.reports.sources.publication(db,actor,w,publication['version'])[0]
            if actual!=publication or series['definition']!=publication['definition']:raise Failure(409,'报告指标与固定来源发布不同。','version_conflict')
            source=self.reports.sources.source(db,actor,w,publication['source_version']);widgets=[v for v in structured['dashboard']['widgets'] if v['metric_version']==source['metric_version']]
            if len(widgets)!=len(section['charts']) or series['definition']['name']!=section['title']:raise Failure(409,'报告图表与固定布局不同。','version_conflict')
            charts=[]
            for widget,ref in zip(widgets,section['charts']):
                artifact=self.artifact(db,actor,w,ref['version'])
                if artifact['media_type']!='image/svg+xml':raise Failure(422,'报告图表需为已生成的固定SVG。')
                charts.append(dict(artifact,kind='table' if widget['kind']=='line' and not series['line_available'] else widget['kind']))
            total_points+=len(series['points']);entries.append(dict(charts=charts,series=series))
        if total_points>5000:raise Failure(413,'导出超过5000个独立指标点，未截断。')
        return dict(context,entries=entries,font_data=self.runtime())
    def calculate(self,context,check):
        report=context['report'];check();md=markdown(report['report'],report['provenance'],context['entries']);check()
        fixed=pdf(report['report'],report['provenance'],context['entries'],context['font_data'],check);check()
        return dict(markdown=md,pdf=fixed,report_sha256=report['version']['sha256'])
    def publish(self,db,actor,w,p,prepared,refs):
        context=self.prepare(db,actor,w,p,refs);report=context['report']
        if prepared['report_sha256']!=report['version']['sha256']:raise Failure(409,'两份导出未绑定同一报告。','version_conflict')
        if db.execute("SELECT count(*) FROM objects WHERE workspace=? AND kind='report_export'",(w,)).fetchone()[0]>=2000:raise Failure(413,'报告导出最多2000组，历史未删除。')
        artifacts=[self.service.artifact(db,w,prepared['pdf']['content'],'application/pdf',refs),self.service.artifact(db,w,prepared['markdown'],'text/markdown; charset=utf-8',refs)]
        result=dict(requirement_id='REQ-037',operation_id='exportReport',data=dict(report_version=report['version'],artifacts=artifacts));self.contracts.definition('intelligence.schemas.json','exportReportResult',result)
        value=self.store.put(db,w,'report_export',dict(result=result,report_version=report['version'],renderer_version=context['renderer']['version'],source_versions=refs,pages=prepared['pdf']['pages'],layout_sha256=prepared['pdf']['layout_sha256'],created_at=now(),evaluation_only=True))
        for a in artifacts:db.execute('INSERT INTO report_export_artifacts VALUES(?,?,?)',(w,a['version']['id'],value['version']['id']))
        return result,value['version']
    def read(self,db,actor,w,identifier):
        self.reports.sources.boards.guard(db,actor,w);value,_=self.store.object(db,w,identifier,'report_export');self.reports.sources.object(db,w,value['version'],'report_export');report=self.reports.read(db,actor,w,value['report_version']['id'])
        if report['version']!=value['report_version']:raise Failure(409,'原报告摘要不同。','version_conflict')
        self.reports.sources.object(db,w,value['renderer_version'],'report_renderer');self.reports.sources.boards.lineage(db,actor,w,value['source_versions'])
        return value
    def artifact_access(self,db,actor,w,value):
        row=db.execute('SELECT export FROM report_export_artifacts WHERE workspace=? AND artifact=?',(w,value['version']['id'])).fetchone()
        if row:
            export=self.read(db,actor,w,row[0]);expected=next((v for v in export['result']['data']['artifacts'] if v['version']['id']==value['version']['id']),None)
            if expected!=value:raise Failure(409,'导出文件类型、长度或版本元数据与固定回执不同。','version_conflict')
            self.reports.sources.boards.lineage(db,actor,w,[value['version']])
