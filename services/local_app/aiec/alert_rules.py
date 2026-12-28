"""Versioned exact metric monitoring and a durable, source-linked event ledger."""
from datetime import datetime,timezone
from decimal import Decimal
import decimal,sys,hashlib
from pathlib import Path
import json,re
from .conditions import combine,evaluate,validate_rule_fields,validate_rule_set
from .metric_series import build_series
from .report_sources import ReportSources
from .report_time import number,stamp,window
from .store import Failure,digest,encode

ENGINE='exact-published-metric-alert-v1'
CATEGORIES={'competitor':'竞品动态','trend':'市场趋势','supply_chain':'供应链风险'}
MAX_RULES,MAX_VERSIONS,MAX_EVALUATIONS=200,2000,20000

class AlertRules:
    def __init__(self,store,contracts,clock=None):
        self.store,self.contracts=store,contracts
        self.clock=clock or (lambda:datetime.now(timezone.utc))
        self.sources=ReportSources(store,contracts,self.clock)
        self.boards=self.sources.boards
    def initialize(self):
        self.sources.initialize()
        with self.store.connection() as db:
            db.executescript('''
CREATE TABLE IF NOT EXISTS alert_rule_heads(workspace TEXT,id TEXT,ref TEXT NOT NULL,actor TEXT NOT NULL,last_checked TEXT,last_error TEXT,PRIMARY KEY(workspace,id));
CREATE TABLE IF NOT EXISTS alert_evaluations(sequence INTEGER PRIMARY KEY AUTOINCREMENT,workspace TEXT NOT NULL,rule_version TEXT NOT NULL,observation_key TEXT NOT NULL,ref TEXT NOT NULL,UNIQUE(workspace,rule_version,observation_key));
CREATE TABLE IF NOT EXISTS alert_events(workspace TEXT,id TEXT,rule_version TEXT NOT NULL,ref TEXT NOT NULL,state TEXT NOT NULL,read_at TEXT,PRIMARY KEY(workspace,id));
CREATE TABLE IF NOT EXISTS alert_transitions(sequence INTEGER PRIMARY KEY AUTOINCREMENT,workspace TEXT NOT NULL,event TEXT NOT NULL,ref TEXT NOT NULL);
''')
    def guard(self,db,actor,w,write=False):
        return self.boards.access.guard(db,actor,w,'policy.execute' if write else 'policy.read')
    def obj(self,db,w,ref,kind):
        self.contracts.definition('common.schema.json','VersionRef',ref)
        v,_=self.store.object(db,w,ref['id'],kind,ref)
        if self.store.origin(db,w,ref['id'])!='first_party':raise Failure(403,'预警定义或记录已撤回。','policy_unconfirmed')
        if digest({k:x for k,x in v.items() if k!='version'})!=ref['sha256']:raise Failure(409,'预警记录摘要不同。','version_conflict')
        return v
    def signature(self):
        files=['alert_rules.py','conditions.py','metric_series.py','report_sources.py','report_time.py']
        return digest(dict(files={f:hashlib.sha256(Path(__file__).with_name(f).read_bytes()).hexdigest() for f in files},python=list(sys.version_info[:3]),decimal=decimal.__libmpdec_version__))
    def policy(self,db,actor,w,ref,current=False):
        self.guard(db,actor,w);p=self.obj(db,w,ref,'alert_policy')
        if current and (p['engine']!=ENGINE or p['runtime_signature']!=self.signature()):raise Failure(409,'预警算法版本变化，需重新核对规则。','version_conflict')
        for binding in p['bindings']:
            s=self.sources.source(db,actor,w,binding['source_version'],current)
            if s['metric_version']!=binding['metric_version']:raise Failure(422,'监控来源绑定的指标不同。')
        return p
    def create_policy(self,db,actor,w,p):
        self.guard(db,actor,w,True)
        if not isinstance(p,dict) or set(p)!={'category','bindings','window','maximum_age_seconds'} or not isinstance(p['category'],str) or p['category'] not in CATEGORIES:raise Failure(422,'选择竞品、趋势或供应链类别及明确数据绑定、窗口和发布新鲜度。')
        window(p['window'])
        if type(p['maximum_age_seconds']) is not int or not 1<=p['maximum_age_seconds']<=2592000:raise Failure(422,'发布新鲜度需为1秒至30天；它不是业务事实的新鲜度保证。')
        if not isinstance(p['bindings'],list) or not 1<=len(p['bindings'])<=20:raise Failure(422,'每条规则绑定1至20个明确指标来源。')
        metrics=set();sources=set()
        for b in p['bindings']:
            if not isinstance(b,dict) or set(b)!={'metric_version','source_version'}:raise Failure(422,'每个绑定需固定指标与逻辑来源版本。')
            self.contracts.definition('common.schema.json','VersionRef',b['metric_version']);self.contracts.definition('common.schema.json','VersionRef',b['source_version'])
            self.boards.metric(db,actor,w,b['metric_version']);s=self.sources.source(db,actor,w,b['source_version'],True)
            if s['metric_version']!=b['metric_version'] or b['metric_version']['id'] in metrics or s['source_id'] in sources:raise Failure(422,'来源指标不匹配或重复，不能按名称猜测。')
            metrics.add(b['metric_version']['id']);sources.add(s['source_id'])
        if db.execute("SELECT count(*) FROM objects WHERE workspace=? AND kind='alert_policy'",(w,)).fetchone()[0]>=MAX_VERSIONS:raise Failure(413,'预警监控策略最多2000份。')
        return self.store.put(db,w,'alert_policy',dict(p,engine=ENGINE,runtime_signature=self.signature(),created_at=self.clock().isoformat(),created_by=actor,dedup='rule-version + immutable publication combination + fresh/stale state',source_versions=[r for b in p['bindings'] for r in b.values()],evaluation_only=True,business_confirmed=False))
    def read_rule(self,db,actor,w,ref,current=False):
        self.guard(db,actor,w);r=self.obj(db,w,ref,'alert_rule');self.policy(db,actor,w,r['dedup_policy_version'],current)
        row=db.execute('SELECT ref FROM alert_rule_heads WHERE workspace=? AND id=?',(w,r['rule_id'])).fetchone()
        if not row:raise Failure(404,'预警规则不可访问。','not_found')
        if current and json.loads(row[0])!=ref:raise Failure(409,'预警规则已有新版本。','version_conflict')
        return r
    def save(self,db,actor,w,identifier,p):
        self.guard(db,actor,w,True);self.contracts.definition('common.schema.json','Id',identifier);self.contracts.input('saveAlertRule',p)
        if not p['name'].strip() or any(ord(c)<32 for c in p['name']):raise Failure(422,'填写可读的规则名称。')
        policy=self.policy(db,actor,w,p['dedup_policy_version'],p['enabled'])
        refs=[b['metric_version'] for b in policy['bindings']]
        if len(p['metric_versions'])!=len(refs) or {encode(x) for x in p['metric_versions']}!={encode(x) for x in refs}:raise Failure(422,'规则指标需与固定监控策略完整一致。')
        fields=[dict(id=x['id'],label=x['id'],type='decimal') for x in refs]
        for rules in [p['condition'],p['resolve_condition']]:
            validate_rule_set(rules);validate_rule_fields(rules,fields)
            for g in rules['groups']:
                for c in g['conditions']:
                    if c['operator'] not in ['gte','lte','eq'] or isinstance(c['value'],bool) or not isinstance(c['value'],(str,int)) or len(str(c['value']))>500 or not re.fullmatch(r'-?[0-9]+(?:\.[0-9]+)?',str(c['value'])):raise Failure(422,'预警仅使用精确十进制eq/gte/lte条件，可组合且未知不补0。')
        trigger=p['condition'];resolve=p['resolve_condition']
        if len(trigger['groups'])==len(resolve['groups'])==1 and len(trigger['groups'][0]['conditions'])==len(resolve['groups'][0]['conditions'])==1:
            a,b=trigger['groups'][0]['conditions'][0],resolve['groups'][0]['conditions'][0]
            if a['field']==b['field'] and not a['negated'] and not b['negated'] and ((a['operator']=='gte' and b['operator']=='lte' and Decimal(str(a['value']))<=Decimal(str(b['value']))) or (a['operator']=='lte' and b['operator']=='gte' and Decimal(str(a['value']))>=Decimal(str(b['value'])))):
                raise Failure(422,'解除阈值需越过触发阈值留出间隔；不能同时命中触发和解除。')
        row=db.execute('SELECT ref FROM alert_rule_heads WHERE workspace=? AND id=?',(w,identifier)).fetchone();old=json.loads(row[0]) if row else None
        if old!=p['expected_version']:raise Failure(409,'规则已更新，请读取当前版本。','version_conflict')
        if old:self.read_rule(db,actor,w,old)
        if not row and db.execute('SELECT count(*) FROM alert_rule_heads WHERE workspace=?',(w,)).fetchone()[0]>=MAX_RULES:raise Failure(413,'最多200份预警规则。')
        if db.execute("SELECT count(*) FROM objects WHERE workspace=? AND kind='alert_rule'",(w,)).fetchone()[0]>=MAX_VERSIONS:raise Failure(413,'预警最多2000个规则版本。')
        r=self.store.put(db,w,'alert_rule',dict({k:v for k,v in p.items() if k!='expected_version'},rule_id=identifier,created_at=self.clock().isoformat(),created_by=actor,source_versions=refs+[policy['version']]),revision=old['revision']+1 if old else 1)
        db.execute('INSERT OR REPLACE INTO alert_rule_heads VALUES(?,?,?,?,NULL,NULL)',(w,identifier,encode(r['version']),actor))
        return dict(requirement_id='REQ-038',operation_id='saveAlertRule',data=dict(rule_version=r['version']))
    def current(self,db,actor,w,identifier):
        self.guard(db,actor,w);self.contracts.definition('common.schema.json','Id',identifier);row=db.execute('SELECT * FROM alert_rule_heads WHERE workspace=? AND id=?',(w,identifier)).fetchone()
        if not row:raise Failure(404,'预警规则不可访问。','not_found')
        r=self.read_rule(db,actor,w,json.loads(row['ref']))
        return dict(rule=r,policy=self.policy(db,actor,w,r['dedup_policy_version']),last_checked=row['last_checked'],last_error=json.loads(row['last_error']) if row['last_error'] else None)
    def observation(self,db,actor,w,p,at):
        points=[];keys=[]
        for b in p['bindings']:
            # A configured source must remain current, even when no publication is available.
            s=self.sources.source(db,actor,w,b['source_version'],True)
            row=db.execute('SELECT ref FROM report_publications WHERE workspace=? AND source=? ORDER BY sequence DESC LIMIT 1',(w,s['source_id'])).fetchone()
            if not row:
                points.append(dict(metric_version=b['metric_version'],state='not_connected',value=None,publication=None,source_versions=[b['source_version']],reason='来源尚无明确发布。'));keys.append([s['source_id'],'not_connected']);continue
            pub,data=self.sources.publication(db,actor,w,json.loads(row[0]))
            if stamp(pub['published_at'])>stamp(at):raise Failure(409,'来源发布晚于本次判断时刻。','version_conflict')
            fresh=number(at)-number(pub['published_at'])<=Decimal(p['maximum_age_seconds'])
            keys.append([pub['version'],'fresh' if fresh else 'stale'])
            state,reason='known',None;summary=None
            if not fresh:state,reason='stale','已超过明确发布新鲜度，不用旧值触发或解除。'
            else:
                records=data['records']
                if pub['temporal']:
                    start,end=window(p['window']);records=[r for r in records if start<=stamp(next(c['cell']['value'] for c in r['cells'] if c['field_id']==pub['definition']['label_field']))<end]
                elif pub['statistical_window']!=p['window']:raise Failure(422,'分类来源发布的市场、时区和统计窗口与规则不同。')
                series=build_series(data,pub['definition'],records) if records else None
                summary=series['summary'] if series else None
                if summary is None:state,reason='no_data','窗口为空、来源含未知或聚合不能形成完整值；未用已知部分替代。'
            points.append(dict(metric_version=b['metric_version'],state=state,value=summary,unit=pub['definition']['unit'],basis=pub['definition']['basis'],aggregation=pub['definition']['aggregation'],origin=self.store.origin(db,w,pub['dataset_version']['id']),publication=pub['version'],published_at=pub['published_at'],dataset_version=pub['dataset_version'],source_versions=[b['source_version'],pub['version'],pub['dataset_version']],reason=reason))
        return points,digest(keys)
    def match(self,rules,points):
        cells={p['metric_version']['id']:dict(type='decimal',state='known' if p['state']=='known' else 'unknown',value=p['value'],reason=p['reason']) for p in points}
        return combine([combine([evaluate(c,cells[c['field']])[0] for c in g['conditions']],g['combine']) for g in rules['groups']],rules['combine'])
    def check(self,db,actor,w,identifier,ref):
        self.guard(db,actor,w,True);r=self.read_rule(db,actor,w,ref,True)
        if r['rule_id']!=identifier:raise Failure(422,'规则标识与固定版本不同。')
        if not r['enabled']:raise Failure(409,'规则已暂停，旧事件保持。','version_conflict')
        p=self.policy(db,actor,w,r['dedup_policy_version'],True);at=self.clock().isoformat();points,key=self.observation(db,actor,w,p,at)
        old=db.execute('SELECT ref FROM alert_evaluations WHERE workspace=? AND rule_version=? AND observation_key=?',(w,ref['id'],key)).fetchone()
        if old:return dict(duplicate=True,evaluation=self.read_evaluation(db,actor,w,json.loads(old[0])))
        if db.execute('SELECT count(*) FROM alert_evaluations WHERE workspace=?',(w,)).fetchone()[0]>=MAX_EVALUATIONS:raise Failure(413,'预警判断最多20000份，旧证据未删除。')
        active=db.execute("SELECT * FROM alert_events WHERE workspace=? AND rule_version=? AND state='firing'",(w,ref['id'])).fetchone()
        hit,clear=self.match(r['condition'],points),self.match(r['resolve_condition'],points)
        kind='unknown' if hit is None or clear is None else 'conflict' if hit and clear else 'resolved' if active and clear else 'continued' if active and hit else 'held' if active else 'firing' if hit else 'normal'
        ev=self.store.put(db,w,'alert_evaluation',dict(rule_version=ref,policy_version=p['version'],engine=ENGINE,at=at,window=p['window'],category=p['category'],observations=points,condition=hit,resolve_condition=clear,kind=kind,source_versions=[ref,p['version']]+[v for x in points for v in x['source_versions']],evaluation_only=True,business_confirmed=False))
        db.execute('INSERT INTO alert_evaluations(workspace,rule_version,observation_key,ref) VALUES(?,?,?,?)',(w,ref['id'],key,encode(ev['version'])))
        if kind=='firing':
            event=self.store.put(db,w,'alert_event',dict(rule_version=ref,policy_version=p['version'],name=r['name'],category=p['category'],created_at=at,source_versions=[ev['version'],ref,p['version']]))
            event_id=event['version']['id'];db.execute('INSERT INTO alert_events VALUES(?,?,?,?,?,NULL)',(w,event_id,ref['id'],encode(event['version']),'firing'))
        elif kind=='resolved':event_id=active['id'];db.execute("UPDATE alert_events SET state='resolved' WHERE workspace=? AND id=?",(w,event_id))
        else:event_id=None
        if event_id:self.transition(db,w,event_id,kind,at,ev['version'],'达到当前固定规则的触发/解除条件；不推断业务风险原因。')
        return dict(duplicate=False,evaluation=ev,event_id=event_id)
    def read_evaluation(self,db,actor,w,ref):
        self.guard(db,actor,w);e=self.obj(db,w,ref,'alert_evaluation');self.read_rule(db,actor,w,e['rule_version'])
        for o in e['observations']:
            if o.get('publication'):self.sources.publication(db,actor,w,o['publication'])
        return e
    def transition(self,db,w,event,kind,at,evaluation,reason):
        t=self.store.put(db,w,'alert_transition',dict(event_id=event,kind=kind,at=at,evaluation_version=evaluation,reason=reason,source_versions=[evaluation]))
        db.execute('INSERT INTO alert_transitions(workspace,event,ref) VALUES(?,?,?)',(w,event,encode(t['version'])))
    def event(self,db,actor,w,identifier):
        self.guard(db,actor,w);row=db.execute('SELECT * FROM alert_events WHERE workspace=? AND id=?',(w,identifier)).fetchone()
        if not row:raise Failure(404,'预警事件不可访问。','not_found')
        e=self.obj(db,w,json.loads(row['ref']),'alert_event');r=self.read_rule(db,actor,w,e['rule_version']);ts=[]
        for t in db.execute('SELECT ref FROM alert_transitions WHERE workspace=? AND event=? ORDER BY sequence',(w,identifier)):
            v=self.obj(db,w,json.loads(t[0]),'alert_transition');v=dict(v,evaluation=self.read_evaluation(db,actor,w,v['evaluation_version']));ts.append(v)
        current=db.execute('SELECT ref FROM alert_rule_heads WHERE workspace=? AND id=?',(w,r['rule_id'])).fetchone()
        return dict(event=e,state=row['state'],read_at=row['read_at'],rule=r,is_current_rule=bool(current and json.loads(current[0])==r['version']),transitions=ts)
    def event_action(self,db,actor,w,identifier,p,close=False):
        self.guard(db,actor,w,True);e=self.event(db,actor,w,identifier)
        if close:
            if not isinstance(p,dict) or set(p)!={'reason','expected_transition'} or not isinstance(p['reason'],str) or not 1<=len(p['reason'].strip())<=300 or any(ord(c)<32 for c in p['reason']):raise Failure(422,'人工关闭需1至300字可读理由及原转换版本。')
            if e['state']!='firing' or p['expected_transition']!=e['transitions'][-1]['version']:raise Failure(409,'事件已改变，请重新读取。','version_conflict')
            self.transition(db,w,identifier,'manual_closed',self.clock().isoformat(),e['transitions'][-1]['evaluation_version'],p['reason'].strip());db.execute("UPDATE alert_events SET state='manual_closed' WHERE workspace=? AND id=?",(w,identifier))
        else:
            if p!={}:raise Failure(422,'已读不需要额外字段。')
            db.execute('UPDATE alert_events SET read_at=? WHERE workspace=? AND id=?',(self.clock().isoformat(),w,identifier))
        return self.event(db,actor,w,identifier)
    def tick(self):
        with self.store.connection() as db:heads=[dict(r) for r in db.execute('SELECT * FROM alert_rule_heads ORDER BY workspace,id')]
        worked=False
        for h in heads:
            at=self.clock().isoformat()
            if h['last_checked'] and number(at)-number(h['last_checked'])<5:continue
            with self.store.transaction() as db:
                current=db.execute('SELECT ref,last_checked FROM alert_rule_heads WHERE workspace=? AND id=?',(h['workspace'],h['id'])).fetchone()
                if not current or current['ref']!=h['ref'] or current['last_checked'] and number(at)-number(current['last_checked'])<5:continue
                try:
                    # SAVEPOINT keeps an unsuccessful check from publishing partial evidence.
                    db.execute('SAVEPOINT alert_check');r=self.obj(db,h['workspace'],json.loads(h['ref']),'alert_rule')
                    if not r['enabled']:
                        db.execute('RELEASE alert_check');continue
                    self.check(db,h['actor'],h['workspace'],h['id'],r['version']);worked=True
                    db.execute('RELEASE alert_check');error=None
                except Failure as e:
                    db.execute('ROLLBACK TO alert_check');db.execute('RELEASE alert_check');error=encode(dict(detail=e.detail,status=e.status))
                db.execute('UPDATE alert_rule_heads SET last_checked=?,last_error=? WHERE workspace=? AND id=?',(at,error,h['workspace'],h['id']))
        return worked
