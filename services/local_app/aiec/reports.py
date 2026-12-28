"""Fenced scheduled descriptive reports over explicitly published logical sources."""
from datetime import datetime,timezone
from decimal import Decimal,localcontext,ROUND_HALF_UP
from html import escape
from pathlib import Path
import json
from .report_sources import ReportSources
from .metric_series import build_series
from .report_time import stamp,window,shift
from .profile_schedule import validate_schedule,next_slot,latest_due,skipped_slots
from .service import Service
from .store import Failure,digest,encode,now,uid,problem

ENGINE='exact-decimal-descriptive-report-v1'
GAPS=['仅描述明确来源中的观测记录，未证明覆盖完整市场或业务；不推断因果、预测或商业有效性。','分类序列只在显式统计窗口一致时使用；时间序列采用[start,end)。','周期窗口相对创建锚点按精确UTC秒数平移，跨夏令时不等同当地自然日。']
def signature():
    return digest({name:Path(__file__).with_name(name+'.py').read_text() for name in ['reports','report_sources','report_time','metric_series']})
def distinct(refs):return list({encode(r):r for r in refs}.values())

def series_for(publication,dataset,bounds):
    gaps=[];records=[];definition=publication['definition'];label=definition['label_field']
    if publication['temporal']:
        start,end=window(bounds)
        for r in dataset['records']:
            cell=next(c['cell'] for c in r['cells'] if c['field_id']==label)
            if cell['state']!='known':raise Failure(422,'报告时间标签未知，未猜测所属窗口。')
            if start<=stamp(cell['value'])<end:records.append(r)
    elif window(publication['statistical_window'])==window(bounds) and all(publication['statistical_window'][k]==bounds[k] for k in ['market','time_zone']):records=dataset['records']
    else:gaps.append('已发布分类统计窗口与本期窗口不同，本期未沿用旧数值。')
    calc=dict(definition,aggregation='none') if not records and definition['aggregation']=='latest' else definition
    result=build_series(dataset,calc,records);result['definition']=definition
    if not records:gaps.append('此窗口无可用观测记录，未显示为0。')
    if result['known']<result['total']:gaps.append('部分来源数值未知，完整总量未知，已知部分单列。')
    if not result['unit_verified_from_source']:gaps.append('指标单位为操作人员声明，仍需业务核对。')
    return result,gaps

def describe(s):
    # Bound prose independent of label/value text; full exact numbers stay in the table artifact.
    unit=s['definition']['unit'];text=f"观测记录{s['total']}条，数值已知{s['known']}条，未知{s['total']-s['known']}条。"
    if s['summary'] is not None:text+=f" 按{s['definition']['aggregation']}口径计算的指标值：{s['summary']} {unit}。"
    elif s['known_subtotal'] is not None and s['definition']['aggregation']=='sum':text+=f" 完整总量未知；已知部分合计{s['known_subtotal']} {unit}。"
    if s['axis_kind']=='time' and len(s['points'])>=2:
        a,b=s['points'][0],s['points'][-1]
        if a['value'] is not None and b['value'] is not None:
            with localcontext() as c:
                c.prec=2400;first,last=Decimal(a['value']),Decimal(b['value']);delta=last-first
                text+=f" 首末已观测端点差值{format(delta,'f')} {unit}。"
                if first>0:
                    percent=(delta/first*100).quantize(Decimal('.0001'),rounding=ROUND_HALF_UP);text+=f" 相对首端点变化{format(percent,'f')}%（四位小数，四舍五入）。"
                else:text+=" 首端点不为正数，不计算相对变化率。"
        else:text+=" 首末观测端点含未知值，不计算端点变化。"
    text+=' 端点变化不表示全期覆盖或因果。'
    if len(text)>4000:raise Failure(413,'报告文字超过契约长度，未截断精确数值。')
    return text

def chart_svg(kind,s):
    esc=lambda value:escape(str(value),quote=True)
    shapes=[];point=lambda p:(60+p['x']*.88,240-p['y']*.2)
    if kind=='line' and not s['line_available']:kind='table'
    if kind in ['line','bar']:
        for i,p in enumerate(s['points']):
            g=p['geometry']
            if not g:continue
            x,y=point(g);title=esc(p['label']+'：'+p['value']+' '+s['definition']['unit'])
            if kind=='line':
                if i and s['points'][i-1]['geometry']:
                    a,b=point(s['points'][i-1]['geometry']);shapes.append(f'<line x1="{a}" y1="{b}" x2="{x}" y2="{y}" stroke="#163f46" stroke-width="3"/>')
                shapes.append(f'<circle cx="{x}" cy="{y}" r="4" fill="#163f46"><title>{title}</title></circle>')
            else:
                zero=240-g['zero']*.2;left=60+(i+.5)*880/s['total'];width=min(36,700/s['total'])
                shapes.append(f'<rect x="{left-width/2}" y="{min(y,zero)}" width="{width}" height="{max(1,abs(y-zero))}" fill="#163f46"><title>{title}</title></rect>')
    else:
        def lines(text,x,y,size=18,characters=62):
            chunks=[str(text)[i:i+characters] for i in range(0,len(str(text)),characters)] or ['']
            shapes.append(f'<text x="{x}" y="{y}" font-size="{size}">'+''.join(f'<tspan x="{x}" dy="{0 if i==0 else 24}">{esc(part)}</tspan>' for i,part in enumerate(chunks))+'</text>')
            return len(chunks)*24
        if kind=='metric':
            label=(s['summary'] if s['summary'] is not None else '未知')+' '+s['definition']['unit']
            height=lines(label,40,85)+125
        else:
            height=85
            for p in s['points']:
                left=lines(p['label'],40,height,16,48);right=lines(p['value'] if p['value'] is not None else '未知',550,height,16,42);height+=max(left,right)+12
            if not s['points']:lines('此窗口无可用记录，未显示0。',40,height)
            height+=80
        title=esc(s['definition']['name'])
        return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1000 {height}" role="img"><title>'+title+'</title>'+f'<rect width="1000" height="{height}" fill="white"/><text x="40" y="35" font-size="18">'+title+'</text>'+''.join(shapes)+'</svg>').encode()
    title=esc(s['definition']['name'])
    return ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1000 300" role="img"><title>'+title+'</title><rect width="1000" height="300" fill="white"/><text x="40" y="35" font-size="18">'+title+'</text>'+''.join(shapes)+'<text x="40" y="285" font-size="14">缺失未补零；精确数值、单位、原始记录见结构化附件</text></svg>').encode()

class Reports:
    def __init__(self,store,contracts,clock=None):
        self.store,self.contracts=store,contracts;self.clock=clock or (lambda:datetime.now(timezone.utc));self.sources=ReportSources(store,contracts,self.clock);self.service=Service(store,contracts)
    def initialize(self):
        self.sources.initialize()
        with self.store.connection() as db:db.executescript('CREATE TABLE IF NOT EXISTS report_plans(workspace TEXT,id TEXT,body TEXT NOT NULL,PRIMARY KEY(workspace,id));CREATE TABLE IF NOT EXISTS report_runs(job TEXT PRIMARY KEY,workspace TEXT NOT NULL,body TEXT NOT NULL);CREATE TABLE IF NOT EXISTS report_artifacts(workspace TEXT,artifact TEXT,report TEXT NOT NULL,PRIMARY KEY(workspace,artifact));')
    def model(self,db,actor,w):
        self.sources.boards.guard(db,actor,w);key='report_model:'+w;row=db.execute('SELECT value FROM settings WHERE key=?',(key,)).fetchone()
        if row:
            ref=json.loads(row[0]);value=self.sources.object(db,w,ref,'report_model')
            if value['implementation_sha256']==signature():return value
        value=self.store.put(db,w,'report_model',dict(engine=ENGINE,implementation_sha256=signature(),learned_weights=False,external_calls=False,method='Explicit source windows;exact Decimal summaries;four-place ROUND_HALF_UP endpoint percentage when first>0;no causal or forecast claims',created_at=now()))
        db.execute('INSERT OR REPLACE INTO settings VALUES(?,?)',(key,encode(value['version'])));return value
    def prepare(self,db,actor,w,p):
        self.contracts.input('generateReport',p);window(p['window']);validate_schedule(p['schedule']);self.sources.boards.access.guard(db,actor,w,'policy.execute')
        model=self.sources.object(db,w,p['model_version'],'report_model')
        if model['implementation_sha256']!=signature() or model['engine']!=ENGINE:raise Failure(409,'报告算法实现已变化，请核对新版本后重新建立计划。','version_conflict')
        board=self.sources.boards.read(db,actor,w,p['dashboard_version'])['dashboard'];bindings={}
        if not board['widgets']:raise Failure(422,'报告看板需要至少一个已保存组件。')
        if len(p['evidence_versions'])>20:raise Failure(413,'报告最多20个独立逻辑数据源，未截断。')
        for ref in p['evidence_versions']:
            source=self.sources.source(db,actor,w,ref,True);key=encode(source['metric_version'])
            if key in bindings:raise Failure(422,'同一指标只能绑定一个明确报告来源。')
            bindings[key]=source
        required={encode(widget['metric_version']) for widget in board['widgets']}
        if set(bindings)!=required:raise Failure(422,'每个看板指标需要唯一对应的报告来源；多余或缺少绑定未猜测。')
        return dict(board=board,bindings=bindings,model=model)
    def plan(self,db,w,identifier):
        row=db.execute('SELECT body FROM report_plans WHERE workspace=? AND id=?',(w,identifier)).fetchone();return json.loads(row[0]) if row else None
    def save_plan(self,db,w,p):db.execute('INSERT OR REPLACE INTO report_plans VALUES(?,?,?)',(w,p['id'],encode(p)))
    def run(self,db,w,job):
        row=db.execute('SELECT body FROM report_runs WHERE workspace=? AND job=?',(w,job)).fetchone()
        if not row:raise Failure(404,'报告任务不可访问。','not_found')
        body=json.loads(row[0]);frozen=body['frozen']
        if digest(frozen)!=body['sha256']:raise Failure(409,'报告冻结输入摘要不同。','version_conflict')
        return body
    def submit(self,db,actor,w,p,plan=None,slot=None,attempt=1,retry_of=None,frozen=None):
        context=self.prepare(db,actor,w,p);at=slot or self.clock().isoformat()
        if plan is None and p['schedule']['frequency']!='manual':
            if db.execute('SELECT count(*) FROM report_plans WHERE workspace=?',(w,)).fetchone()[0]>=200:raise Failure(413,'报告计划最多200份。')
            plan=dict(id=uid(),payload=p,active=True,actor=actor,anchor=at,next_due_at=next_slot(self.clock(),p['schedule']).isoformat(),active_job=None,last_job=None,last_error=None,last_checked_at=at,revision=1,skipped_slots=0)
        if plan and (not plan['active'] or plan['active_job']):raise Failure(409,'报告计划已暂停或有未结束任务。','version_conflict')
        bounds=shift(p['window'],at,plan['anchor']) if plan and slot else p['window']
        if frozen is None:
            publications=[self.sources.resolve(db,actor,w,s['version'],at)[0] for s in context['bindings'].values()]
            frozen=dict(as_of=at,window=bounds,publications=[v['version'] for v in publications],plan_id=plan['id'] if plan else None,plan_revision=plan['revision'] if plan else None,slot=slot)
        else:
            for ref in frozen['publications']:self.sources.publication(db,actor,w,ref)
        refs=distinct([p['dashboard_version'],p['model_version'],*p['evidence_versions'],*frozen['publications'],*[self.sources.publication(db,actor,w,r)[0]['dataset_version'] for r in frozen['publications']]])
        if len(refs)>100:raise Failure(413,'报告输入引用超过契约上限，未截断。')
        job=self.store.new_job(db,actor,w,'generateReport',p,refs,retry_of);body=dict(frozen=frozen,sha256=digest(frozen),attempt=attempt);db.execute('INSERT INTO report_runs VALUES(?,?,?)',(job['id'],w,encode(body)))
        if plan:plan.update(active_job=job['id'],last_job=job['id'],last_error=None);self.save_plan(db,w,plan)
        return job
    def execution(self,db,actor,w,job,p,current=True):
        context=self.prepare(db,actor,w,p) if current else None;run=self.run(db,w,job);f=run['frozen']
        if current and f['plan_id']:
            plan=self.plan(db,w,f['plan_id'])
            if not plan or not plan['active'] or plan['revision']!=f['plan_revision'] or plan['active_job']!=job:raise Failure(409,'报告计划已暂停或修订，旧任务不发布。','version_conflict')
        publications=[self.sources.publication(db,actor,w,ref) for ref in f['publications']]
        if context:
            keys={encode(s['version']) for s in context['bindings'].values()}
            if {encode(v['source_version']) for v,d in publications}!=keys:raise Failure(409,'报告冻结来源与计划不同。','version_conflict')
            if any(stamp(v['published_at'])>stamp(f['as_of']) for v,d in publications):raise Failure(409,'报告包含未来发布，拒绝执行。','version_conflict')
        return dict(context=context,frozen=f,publications=publications)
    def calculate(self,execution,check):
        series=[]
        for publication,data in execution['publications']:
            check();s,gaps=series_for(publication,data,execution['frozen']['window']);series.append(dict(publication=publication,series=s,gaps=gaps))
        if sum(x['series']['total'] for x in series)>5000:raise Failure(413,'报告最多5000个独立指标点，未截断。')
        return series
    def publish(self,db,actor,w,job,p,computed):
        execution=self.execution(db,actor,w,job,p);board=execution['context']['board'];f=execution['frozen'];refs=distinct([p['dashboard_version'],p['model_version'],*p['evidence_versions'],*f['publications'],*[x['publication']['dataset_version'] for x in computed]])
        if db.execute("SELECT count(*) FROM objects WHERE workspace=? AND kind='report'",(w,)).fetchone()[0]>=2000:raise Failure(413,'报告最多2000份，历史未删除。')
        provenance=self.service.provenance(db,w,refs);provenance.update(as_of=f['as_of'],model_version=p['model_version']);provenance['gaps'].extend(GAPS)
        provenance['gaps'].append('本机定义与无渠道回执的派生版本沿用fixture证据分类；origin保留原来源，不代表真实渠道读取回执。')
        evidence=provenance['inputs'];sections=[];artifacts=[];total=0
        def artifact(content,media):
            nonlocal total
            total+=len(content)
            if total>8*1024*1024:raise Failure(413,'报告附件超过8MiB，整次未发布，未截断。')
            value=self.service.artifact(db,w,content,media,refs);artifacts.append(value);return value
        structured=artifact(encode(dict(window=f['window'],as_of=f['as_of'],dashboard=board,metrics=computed,model=execution['context']['model'],gaps=GAPS)).encode(),'application/json')
        sections.append(dict(title='数据与口径',text=f"本报告按{ENGINE}确定性描述算法生成；没有训练权重或外部模型调用。报告时点{f['as_of']}。固定看板布局，显式来源的最新已发布版本；完整逐条表见结构化附件。",charts=[structured],evidence=evidence,gaps=GAPS))
        for entry in computed:
            s=entry['series'];pub=entry['publication'];source=self.sources.source(db,actor,w,pub['source_version']);charts=[]
            for widget in board['widgets']:
                if widget['metric_version']==source['metric_version']:charts.append(artifact(chart_svg(widget['kind'],s),'image/svg+xml'))
            sections.append(dict(title=s['definition']['name'],text=describe(s),charts=charts,evidence=[v for v in evidence if v['version'] in [pub['dataset_version'],pub['version'],source['version']]],gaps=entry['gaps']))
        report=dict(window=f['window'],sections=sections,source_versions=refs)
        value=self.store.put(db,w,'report',dict(report=report,provenance=provenance,job_id=job,as_of=f['as_of'],source_versions=refs,created_at=now(),evaluation_only=True,business_confirmed=False))
        # Version is supplied at the API boundary to avoid a circular report digest.
        public=dict(report,version=value['version']);result=dict(requirement_id='REQ-036',operation_id='generateReport',data=dict(report=public,provenance=provenance))
        self.contracts.definition('intelligence.schemas.json','generateReportResult',result)
        for item in artifacts:db.execute('INSERT INTO report_artifacts VALUES(?,?,?)',(w,item['version']['id'],value['version']['id']))
        return result,value['version']
    def read(self,db,actor,w,identifier):
        self.sources.boards.guard(db,actor,w);v,_=self.store.object(db,w,identifier,'report');self.sources.object(db,w,v['version'],'report')
        self.sources.boards.lineage(db,actor,w,v['source_versions'])
        for ref in v['source_versions']:
            kind=db.execute('SELECT kind FROM objects WHERE workspace=? AND id=?',(w,ref['id'])).fetchone()[0]
            if kind=='report_publication':self.sources.publication(db,actor,w,ref)
            elif kind=='dashboard':self.sources.boards.read(db,actor,w,ref)
            elif kind in ['report_model','report_source']:self.sources.object(db,w,ref,kind)
        return dict(v,report=dict(v['report'],version=v['version']))
    def artifact_access(self,db,actor,w,value):
        row=db.execute('SELECT report FROM report_artifacts WHERE workspace=? AND artifact=?',(w,value['version']['id'])).fetchone()
        if row:self.read(db,actor,w,row[0]);self.sources.boards.lineage(db,actor,w,[value['version']])
    def finished(self,db,job,state):
        run=self.run(db,job['workspace_id'],job['id']);f=run['frozen']
        if not f['plan_id']:return
        plan=self.plan(db,job['workspace_id'],f['plan_id'])
        if not plan or plan['revision']!=f['plan_revision'] or plan['active_job']!=job['id']:return
        plan.update(active_job=None,last_checked_at=self.clock().isoformat(),last_error=None if state=='succeeded' else dict(state=state,job_id=job['id'],problems=job['problems']))
        if state=='succeeded' and f['slot']:plan['next_due_at']=next_slot(datetime.fromisoformat(f['slot']),plan['payload']['schedule']).isoformat()
        self.save_plan(db,job['workspace_id'],plan)
    def tick(self):
        count=0;clock=self.clock().astimezone(timezone.utc)
        with self.store.transaction() as db:
            for row in db.execute('SELECT * FROM report_plans ORDER BY workspace,id').fetchall():
                plan=json.loads(row['body']);w=row['workspace']
                if not plan['active'] or plan['active_job'] or plan['last_error'] or clock<datetime.fromisoformat(plan['next_due_at']) or clock<datetime.fromisoformat(plan['last_checked_at']):continue
                try:
                    self.store.authorize(db,plan['actor'],w);lower=datetime.fromisoformat(plan['next_due_at']);slot=latest_due(clock,plan['payload']['schedule'],lower)
                    if not slot:continue
                    plan['skipped_slots']+=skipped_slots(lower,slot,plan['payload']['schedule']);self.submit(db,plan['actor'],w,plan['payload'],plan,slot.isoformat());count+=1
                except Failure as e:plan.update(last_error=problem(e),last_checked_at=clock.isoformat());self.save_plan(db,w,plan)
        return count
    def pause(self,db,actor,w,identifier,p):
        self.sources.boards.access.guard(db,actor,w,'policy.execute');plan=self.plan(db,w,identifier)
        if not plan:raise Failure(404,'报告计划不可访问。','not_found')
        if not isinstance(p,dict) or set(p)!={'expected_revision'} or type(p['expected_revision']) is not int or p['expected_revision']!=plan['revision']:raise Failure(409,'报告计划修订不同，请刷新。','version_conflict')
        plan.update(active=False,revision=plan['revision']+1);self.save_plan(db,w,plan)
        if plan['active_job']:
            _,job=self.store.job(db,w,plan['active_job'])
            if job['state'] in ['queued','running']:
                job.update(state='cancelled',cancel_requested=True,finished_at=now(),revision=job['revision']+1);db.execute('UPDATE jobs SET body=?,epoch=epoch+1,lease=0 WHERE id=?',(encode(job),job['id']))
        self.store.audit(db,actor,w,'report.plan.pause',identifier);return plan
    def retry_guard(self,db,actor,w,identifier,p):
        self.prepare(db,actor,w,p);f=self.run(db,w,identifier)['frozen']
        if f['plan_id']:
            plan=self.plan(db,w,f['plan_id'])
            if not plan or not plan['active'] or plan['revision']!=f['plan_revision']:raise Failure(409,'原报告计划已暂停/修订，旧重试回执不能代替有效计划。','version_conflict')
    def retry(self,db,actor,w,job,p):
        run=self.run(db,w,job['id']);f=run['frozen'];plan=self.plan(db,w,f['plan_id']) if f['plan_id'] else None
        if f['plan_id'] and plan is None:raise Failure(409,'原报告计划不存在，未自动新建。','version_conflict')
        if plan and (plan['last_job']!=job['id'] or plan['revision']!=f['plan_revision']):raise Failure(409,'计划已有更新，未重试旧报告。','version_conflict')
        return self.submit(db,actor,w,p,plan,attempt=run['attempt']+1,retry_of=job['id'],frozen=f)
