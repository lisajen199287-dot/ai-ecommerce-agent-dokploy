"""Structured source risk monitoring with immutable facts and versioned projections."""
from datetime import datetime,timezone
from decimal import localcontext
from pathlib import Path
from urllib.parse import parse_qsl
import hashlib,json
from .access import PolicyAccess
from .risk_news import RiskNewsReader,text
from .https_capture import url_parts
from .report_time import stamp,window
from .profile_schedule import validate_schedule,next_slot
from .service import Service
from .store import Failure,digest,encode,now,uid

RANK={'low':1,'medium':2,'high':3}
ENGINE='structured-source-risk-transition-v1'

class SupplyRisks:
    def __init__(self,store,contracts,reader=None,clock=None,notifications=None):
        self.store,self.contracts=store,contracts;self.access=PolicyAccess(store);self.reader=reader or RiskNewsReader();self.clock=clock or (lambda:datetime.now(timezone.utc));self.notifications=notifications
    def initialize(self):
        with self.store.connection() as db:db.executescript('''
CREATE TABLE IF NOT EXISTS risk_source_heads(workspace TEXT,id TEXT,ref TEXT NOT NULL,PRIMARY KEY(workspace,id));
CREATE TABLE IF NOT EXISTS risk_monitor_heads(workspace TEXT,id TEXT,ref TEXT NOT NULL,PRIMARY KEY(workspace,id));
CREATE TABLE IF NOT EXISTS risk_news_artifacts(workspace TEXT,artifact TEXT,snapshot TEXT NOT NULL,PRIMARY KEY(workspace,artifact));
CREATE TABLE IF NOT EXISTS risk_news_publications(sequence INTEGER PRIMARY KEY AUTOINCREMENT,workspace TEXT NOT NULL,source TEXT NOT NULL,ref TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS risk_event_heads(workspace TEXT,id TEXT,incident_key TEXT NOT NULL,ref TEXT NOT NULL,PRIMARY KEY(workspace,id),UNIQUE(workspace,incident_key));
CREATE TABLE IF NOT EXISTS risk_event_versions(workspace TEXT,id TEXT,revision INTEGER,ref TEXT NOT NULL,body TEXT NOT NULL,PRIMARY KEY(workspace,id,revision));
CREATE TABLE IF NOT EXISTS risk_changes(workspace TEXT,id TEXT,event TEXT NOT NULL,ordinal INTEGER NOT NULL,ref TEXT NOT NULL,body TEXT NOT NULL,PRIMARY KEY(workspace,id),UNIQUE(workspace,event,ordinal));
CREATE TABLE IF NOT EXISTS risk_change_notices(workspace TEXT,change_id TEXT,notice TEXT,proposal TEXT NOT NULL,PRIMARY KEY(workspace,change_id,notice));
CREATE TABLE IF NOT EXISTS risk_facts(workspace TEXT,source TEXT,fact_key TEXT,sha TEXT NOT NULL,body TEXT NOT NULL,PRIMARY KEY(workspace,source,fact_key));
CREATE TABLE IF NOT EXISTS risk_decisions(workspace TEXT,monitor TEXT,fact_key TEXT,window_key TEXT,body TEXT NOT NULL,PRIMARY KEY(workspace,monitor,fact_key,window_key));
CREATE TABLE IF NOT EXISTS risk_monitor_plans(workspace TEXT,id TEXT,body TEXT NOT NULL,owner TEXT,epoch INTEGER NOT NULL DEFAULT 0,lease REAL NOT NULL DEFAULT 0,PRIMARY KEY(workspace,id));
CREATE TABLE IF NOT EXISTS risk_monitor_runs(job TEXT PRIMARY KEY,workspace TEXT NOT NULL,monitor TEXT NOT NULL,slot TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS risk_acknowledgements(workspace TEXT,event TEXT,revision INTEGER,body TEXT NOT NULL,PRIMARY KEY(workspace,event,revision));
''')
    def guard(self,db,actor,w,capability='policy.read'):return self.access.guard(db,actor,w,capability)
    def signature(self):
        files=['supply_risks.py','risk_news.py','https_capture.py','risk_plans.py']
        return digest(dict(engine=ENGINE,files={f:hashlib.sha256(Path(__file__).with_name(f).read_bytes()).hexdigest() for f in files}))
    def obj(self,db,w,ref,kind):
        self.contracts.definition('common.schema.json','VersionRef',ref);v,_=self.store.object(db,w,ref['id'],kind,ref)
        if self.store.origin(db,w,ref['id'])!='first_party':raise Failure(403,'风险定义或记录已撤回。','policy_unconfirmed')
        if digest({k:x for k,x in v.items() if k!='version'})!=ref['sha256']:raise Failure(409,'风险记录摘要不同。','version_conflict')
        return v
    def source(self,db,actor,w,ref,current=False):
        self.guard(db,actor,w);v=self.obj(db,w,ref,'risk_news_source');row=db.execute('SELECT ref FROM risk_source_heads WHERE workspace=? AND id=?',(w,v['source_id'])).fetchone()
        if not row:raise Failure(404,'风险资讯来源不可访问。','not_found')
        if current and (json.loads(row[0])!=ref or not v['active'] or v['reader_configuration']!=digest(self.reader.configuration())):raise Failure(409,'资讯来源已停用、改版或原读取器登记改变。','version_conflict')
        return v
    def save_source(self,db,actor,w,identifier,p):
        self.guard(db,actor,w,'policy.execute');self.contracts.definition('common.schema.json','Id',identifier)
        if not isinstance(p,dict) or set(p)!={'name','url','provider','active','confirmed_public_or_fictional','expected_version'} or type(p['active']) is not bool or p['confirmed_public_or_fictional'] is not True:raise Failure(422,'来源需名称、HTTPS地址、明确提供者、启停及允许读取保存的公开/虚构范围确认。')
        text(p['name'],200,'来源名称');text(p['provider'],100,'提供者');parts=url_parts(p['url'])
        if any(k.lower() in ['token','access_token','api_key','apikey','authorization','password','secret'] for k,v in parse_qsl(parts.query,keep_blank_values=True)):raise Failure(422,'公开资讯地址不能包含凭据；受控凭据需使用私有适配器。')
        if any(ord(c)<32 for c in p['name']+p['provider']):raise Failure(422,'来源名称/提供者需为可读文字。')
        row=db.execute('SELECT ref FROM risk_source_heads WHERE workspace=? AND id=?',(w,identifier)).fetchone();old=json.loads(row[0]) if row else None
        if old!=p['expected_version']:raise Failure(409,'风险来源已更新，请载入当前版本。','version_conflict')
        if old:self.source(db,actor,w,old)
        if not row and db.execute('SELECT count(*) FROM risk_source_heads WHERE workspace=?',(w,)).fetchone()[0]>=100:raise Failure(413,'风险资讯来源最多100份。')
        if db.execute("SELECT count(*) FROM objects WHERE workspace=? AND kind='risk_news_source'",(w,)).fetchone()[0]>=2000:raise Failure(413,'风险来源最多2000个版本。')
        fingerprint=self.source(db,actor,w,old)['reader_configuration'] if old and not p['active'] else digest(self.reader.configuration())
        body=dict(source_id=identifier,name=p['name'].strip(),url=p['url'],provider=p['provider'],active=p['active'],reader_configuration=fingerprint,created_by=actor,created_at=now(),confirmed_public_or_fictional=True)
        value=self.store.put(db,w,'risk_news_source',body,revision=old['revision']+1 if old else 1);db.execute('INSERT OR REPLACE INTO risk_source_heads VALUES(?,?,?)',(w,identifier,encode(value['version'])));return value
    def capture_context(self,db,actor,w,ref):
        self.guard(db,actor,w,'policy.execute');return self.source(db,actor,w,ref,True)
    def capture(self,actor,w,ref):
        with self.store.connection() as db:source=self.capture_context(db,actor,w,ref)
        def check():
            with self.store.connection() as db:self.capture_context(db,actor,w,ref)
        captured=self.reader.read(source['url'],check)
        if captured['parsed']['provider']!=source['provider']:raise Failure(422,'资讯提供者与已固定来源不同，未跨提供者合并事故。')
        return captured
    def publish_news(self,db,actor,w,ref,captured):
        source=self.capture_context(db,actor,w,ref)
        if captured['parsed']['provider']!=source['provider'] or captured['receipt']['url']!=source['url']:raise Failure(409,'资讯捕获与固定来源不符。','version_conflict')
        if db.execute('SELECT count(*) FROM risk_news_publications WHERE workspace=?',(w,)).fetchone()[0]>=5000:raise Failure(413,'风险资讯快照最多5000份。')
        artifact=Service(self.store,self.contracts).artifact(db,w,captured['raw'],'application/json',[ref],origin=captured['origin'])
        observation=dict(evidence_type='web_observation',external=dict(platform='http',account_id=source['provider'],resource_type='risk_news_feed',external_id=source['url'] if len(source['url'])<=512 else 'url-sha256:'+digest(source['url'])),observed_at=captured['receipt']['observed_at'],retention='approved_persistent',policy_ref=ref)
        db.execute('INSERT INTO source_observations VALUES(?,?)',(artifact['version']['id'],encode(observation)))
        value=self.store.put(db,w,'risk_news_snapshot',dict(source_version=ref,source_id=source['source_id'],parsed=captured['parsed'],raw_artifact=artifact,receipt=captured['receipt'],source_versions=[ref,artifact['version']],created_at=now()),origin=captured['origin'])
        db.execute('INSERT INTO source_observations VALUES(?,?)',(value['version']['id'],encode(observation)))
        db.execute('INSERT INTO risk_news_publications(workspace,source,ref) VALUES(?,?,?)',(w,source['source_id'],encode(value['version'])));db.execute('INSERT INTO risk_news_artifacts VALUES(?,?,?)',(w,artifact['version']['id'],encode(value['version'])));return value
    def snapshot(self,db,actor,w,ref):
        self.guard(db,actor,w);self.contracts.definition('common.schema.json','VersionRef',ref);v,_=self.store.object(db,w,ref['id'],'risk_news_snapshot',ref)
        if self.store.origin(db,w,ref['id']) not in ['fictional','vendor_sample','vendor_test_api','first_party','unverified_upload']:raise Failure(403,'风险资讯快照来源已撤回或不可用于当前本机范围。','policy_unconfirmed')
        if digest({k:x for k,x in v.items() if k!='version'})!=ref['sha256']:raise Failure(409,'风险资讯快照摘要不同。','version_conflict')
        self.source(db,actor,w,v['source_version'])
        artifact,raw=self.store.object(db,w,v['raw_artifact']['version']['id'],'artifact',v['raw_artifact']['version'])
        if self.store.origin(db,w,artifact['version']['id']) not in ['fictional','vendor_sample','vendor_test_api','first_party','unverified_upload'] or digest(raw)!=artifact['version']['sha256'] or digest(raw)!=v['parsed']['raw_sha256']:raise Failure(403,'风险原始资讯附件已撤回或摘要不同。','policy_unconfirmed')
        return v
    def monitor(self,db,actor,w,ref,current=False):
        self.guard(db,actor,w);v=self.obj(db,w,ref,'risk_monitor');self.source(db,actor,w,v['source_version'],current);self.obj(db,w,v['rule_version'],'supply_risk_rule')
        row=db.execute('SELECT ref FROM risk_monitor_heads WHERE workspace=? AND id=?',(w,v['monitor_id'])).fetchone()
        if not row:raise Failure(404,'风险监控不可访问。','not_found')
        if current and (json.loads(row[0])!=ref or not v['enabled'] or v['runtime_signature']!=self.signature()):raise Failure(409,'风险监控暂停、改版或运行实现改变。','version_conflict')
        return v
    def save_monitor(self,db,actor,w,identifier,p):
        authority=self.guard(db,actor,w,'policy.execute');self.contracts.definition('common.schema.json','Id',identifier)
        keys={'name','source_version','destination','route','risk_types','minimum_severity','schedule','market','time_zone','maximum_source_age_seconds','enabled','notification_template','channels','authorize_self_notifications','expected_version'}
        if not isinstance(p,dict) or set(p)!=keys or type(p['enabled']) is not bool or type(p['authorize_self_notifications']) is not bool:raise Failure(422,'监控需明确来源、范围、条件、周期与本人通知范围。')
        for k,n in [('name',200),('destination',100),('route',300),('market',80),('time_zone',100)]:text(p[k],n,k)
        self.source(db,actor,w,p['source_version'],p['enabled'])
        if not isinstance(p['schedule'],dict):raise Failure(422,'风险监控周期需为明确对象。')
        validate_schedule(p['schedule'])
        if p['schedule']['time_zone']!=p['time_zone']:raise Failure(422,'监控周期和统计时区需一致。')
        if not isinstance(p['risk_types'],list) or not 1<=len(p['risk_types'])<=20 or any(not isinstance(x,str) or not x.strip() or len(x)>100 for x in p['risk_types']) or len(set(p['risk_types']))!=len(p['risk_types']) or not isinstance(p['minimum_severity'],str) or p['minimum_severity'] not in RANK:raise Failure(422,'需1至20个不重复风险类型及明确最低级别。')
        if type(p['maximum_source_age_seconds']) is not int or not 1<=p['maximum_source_age_seconds']<=2592000:raise Failure(422,'资讯截至新鲜度需为1秒至30天。')
        if not isinstance(p['channels'],list) or not p['channels'] or any(not isinstance(c,str) or c not in ['in_app','sms'] for c in p['channels']) or len(set(p['channels']))!=len(p['channels']):raise Failure(422,'需明确本人站内信/短信接口渠道。')
        from .notifications import Notifications
        notices=self.notifications or Notifications(self.store,self.contracts,risk_reader=self.reader);notices.template(db,actor,w,p['notification_template'],p['enabled'])
        receiver=notices.descriptor() if 'sms' in p['channels'] and p['enabled'] and p['authorize_self_notifications'] else None
        if 'sms' in p['channels'] and p['enabled'] and p['authorize_self_notifications'] and not receiver:raise Failure(503,'短信尚未接入，请先选择本人站内信或保存停用监控。','capability_unverified')
        row=db.execute('SELECT ref FROM risk_monitor_heads WHERE workspace=? AND id=?',(w,identifier)).fetchone();old=json.loads(row[0]) if row else None
        if old!=p['expected_version']:raise Failure(409,'风险监控已更新，请载入当前版本。','version_conflict')
        if old:self.monitor(db,actor,w,old)
        if not row and db.execute('SELECT count(*) FROM risk_monitor_heads WHERE workspace=?',(w,)).fetchone()[0]>=100:raise Failure(413,'风险监控最多100份。')
        if db.execute("SELECT count(*) FROM objects WHERE workspace=? AND kind='risk_monitor'",(w,)).fetchone()[0]>=2000:raise Failure(413,'风险监控最多2000版本。')
        rule=self.store.put(db,w,'supply_risk_rule',dict(monitor_id=identifier,destination=p['destination'],route=p['route'],risk_types=p['risk_types'],minimum_severity=p['minimum_severity'],method=ENGINE))
        body={k:v for k,v in p.items() if k!='expected_version'};body.update(monitor_id=identifier,rule_version=rule['version'],runtime_signature=self.signature(),recipient_id=actor,authority=authority,receiver=receiver,created_at=now(),source_versions=[p['source_version'],rule['version'],p['notification_template']])
        v=self.store.put(db,w,'risk_monitor',body,revision=old['revision']+1 if old else 1);db.execute('INSERT OR REPLACE INTO risk_monitor_heads VALUES(?,?,?)',(w,identifier,encode(v['version'])))
        from .risk_plans import RiskPlans
        RiskPlans(self).reset(db,actor,w,identifier,v)
        return v
    def event_core(self,db,actor,w,identifier,revision=None,ref=None):
        self.guard(db,actor,w)
        row=db.execute('SELECT * FROM risk_event_versions WHERE workspace=? AND id=? '+('AND revision=?' if revision else 'ORDER BY revision DESC LIMIT 1'),(w,identifier,revision) if revision else (w,identifier)).fetchone()
        if not row:raise Failure(404,'风险事件固定版本不可访问。','not_found')
        if self.store.origin(db,w,identifier)!='first_party':raise Failure(403,'风险事件身份已撤回。','policy_unconfirmed')
        version,body=json.loads(row['ref']),json.loads(row['body'])
        if ref is not None and ref!=version or version['sha256']!=digest(body) or version['id']!=identifier or version['revision']!=row['revision']:raise Failure(409,'风险事件语义核心与固定版本不符。','version_conflict')
        self.monitor(db,actor,w,body['monitor_version']);self.snapshot(db,actor,w,body['news_snapshot'])
        return body,version
    def change_core(self,db,actor,w,identifier):
        self.guard(db,actor,w);row=db.execute('SELECT * FROM risk_changes WHERE workspace=? AND id=?',(w,identifier)).fetchone()
        if not row:raise Failure(404,'风险变化不可访问。','not_found')
        body,ref=json.loads(row['body']),json.loads(row['ref'])
        if self.store.origin(db,w,identifier)!='first_party':raise Failure(403,'风险变化已撤回。','policy_unconfirmed')
        if digest(body)!=ref['sha256'] or ref['id']!=identifier:raise Failure(409,'风险变化语义核心摘要不同。','version_conflict')
        self.snapshot(db,actor,w,body['news_snapshot']);return body,ref
    def prepare(self,db,actor,w,p):
        authority=self.guard(db,actor,w,'policy.execute');self.contracts.input('detectSupplyChainRisks',p)
        monitor=self.monitor(db,actor,w,p['monitor_version'],True);rule=self.obj(db,w,p['rule_version'],'supply_risk_rule')
        if monitor['rule_version']!=p['rule_version'] or rule['monitor_id']!=monitor['monitor_id']:raise Failure(422,'风险规则不属于固定监控。')
        if monitor['recipient_id']!=actor or monitor['authority']!=authority:raise Failure(409,'本人通知范围或操作者权限修订已变化。','version_conflict')
        snapshot=self.snapshot(db,actor,w,p['news_snapshot'])
        if snapshot['source_version']!=monitor['source_version']:raise Failure(422,'资讯快照不是此固定来源版本。')
        start,end=window(p['window']);sstart,send=window(snapshot['parsed']['window'])
        if not sstart<=start<end<=send or any(p['window'][k]!=snapshot['parsed']['window'][k] or p['window'][k]!=monitor[k] for k in ['market','time_zone']):raise Failure(422,'窗口需在真实资讯覆盖内，市场/时区与监控一致。')
        at=self.clock().isoformat()
        from .report_time import number
        with localcontext() as arithmetic:
            arithmetic.prec=4096;age=number(at)-number(snapshot['parsed']['as_of'])
        if not 0<=age<=monitor['maximum_source_age_seconds']:raise Failure(409,'来源截至时间过期或未来，未以采集时间代替业务截至。','source_stale')
        return dict(monitor=monitor,rule=rule,snapshot=snapshot,payload=p,at=at,refs=[p[k] for k in ['news_snapshot','monitor_version','rule_version']])
    def calculate(self,context,check):
        data=context['snapshot']['parsed'];p=context['payload'];start,end=window(p['window']);groups={};gaps=[];decisions=[];rows=[]
        for n in data['news']:check();groups.setdefault(encode([data['provider'],n['id'],n['revision']]),[]).append(n)
        for key,items in groups.items():
            if len({digest(n) for n in items})>1:
                decisions.append(dict(fact_key=key,record_id=items[0]['id'],decision='excluded',reason='同一资讯修订出现冲突事实，整组隔离，旧风险保持。'));gaps.append('资讯修订冲突，不能推断风险已恢复。');continue
            n=items[0];published=collected=impact=None;issue=None
            try:
                published=stamp(n['published_at']);collected=stamp(n['collected_at'])
                if published>collected or collected>stamp(data['as_of']) or not start<=collected<end:issue='发布时间/采集可知时间未来或不在明确窗口。'
                if n['impact_start'] is not None:impact=stamp(n['impact_start'])
            except Failure:issue='来源时间未知或不是明确绝对时刻，未猜测。'
            if issue:
                decisions.append(dict(fact_key=key,record_id=n['id'],decision='excluded',reason=issue));gaps.append(issue);continue
            rows.append(dict(fact_key=key,news=n,collected=collected,sha=digest(n)))
        # Conflicting source states at the same instant are not resolved by row order.
        moments={}
        for r in rows:
            n=r['news'];key=(n['incident_id'],n['destination'],n['route'],r['collected']);moments.setdefault(key,[]).append(r)
        accepted=[]
        for items in moments.values():
            if len({encode([r['news'][k] for k in ['status','severity','risk_type','impact_start']]) for r in items})>1:
                for r in items:decisions.append(dict(fact_key=r['fact_key'],record_id=r['news']['id'],decision='held',reason='同一事故同刻来源状态/级别冲突，整组不改变旧事件。'))
                gaps.append('同刻事故来源冲突，旧状态保持。')
            else:accepted.extend(items)
        accepted.sort(key=lambda r:(r['collected'],r['news']['revision'],r['news']['id']))
        if not data['news']:gaps.append('本批没有资讯，未据此解除任何旧风险。')
        return dict(rows=accepted,decisions=decisions,gaps=gaps)
    def observed(self,value):
        try:
            stamp(value)
            return dict(state='known',value=value)
        except Failure:return dict(state='unknown',value=None,reason='来源未提供明确绝对时刻，未以接收时间补齐。')
    def evidence(self,db,w,snapshot,n):
        source=dict(id=snapshot['version']['id'],version=snapshot['version'],origin=self.store.origin(db,w,snapshot['version']['id']),evidence_type='web_observation',external=dict(platform='http',account_id=snapshot['parsed']['provider'],resource_type='risk_news_record',external_id=n['source_ref'] if len(n['source_ref'])<=512 else 'url-sha256:'+digest(n['source_ref'])),observed_at=snapshot['receipt']['observed_at'],retention='approved_persistent',policy_ref=snapshot['source_version'])
        return dict(source=source,source_record_id=n['id'],revision=str(n['revision']),quote=n['quote'],source_status=n['status'],published_at=self.observed(n['published_at']),collected_at=self.observed(n['collected_at']),impact_start=self.observed(n['impact_start']))
    def publish(self,db,actor,w,p,prepared):
        context=self.prepare(db,actor,w,p);m,s=context['monitor'],context['snapshot'];events=[];proposals=[];decisions=list(prepared['decisions']);gaps=list(prepared['gaps'])
        if db.execute('SELECT count(*) FROM risk_changes WHERE workspace=?',(w,)).fetchone()[0]+len(prepared['rows'])>20000:raise Failure(413,'风险变化记录最多20000份，旧证据未删除。')
        from .notifications import Notifications
        notices=self.notifications or Notifications(self.store,self.contracts,risk_reader=self.reader)
        for row in prepared['rows']:
            n,key=row['news'],row['fact_key'];result=dict(fact_key=key,record_id=n['id'],decision='not_matched',reason='',event_id=None)
            previous=db.execute('SELECT sha FROM risk_facts WHERE workspace=? AND source=? AND fact_key=?',(w,s['source_id'],key)).fetchone()
            if previous and previous[0]!=row['sha']:
                result.update(decision='excluded',reason='同一资讯修订与历史事实冲突，未覆盖旧证据。');decisions.append(result);gaps.append(result['reason']);continue
            if not previous:db.execute('INSERT INTO risk_facts VALUES(?,?,?,?,?)',(w,s['source_id'],key,row['sha'],encode(n)))
            window_key=digest(p['window'])
            processed=db.execute('SELECT body FROM risk_decisions WHERE workspace=? AND monitor=? AND fact_key=? AND window_key=?',(w,m['version']['id'],key,window_key)).fetchone()
            if processed:
                old=json.loads(processed[0]);result.update(decision='duplicate',reason='此固定监控/窗口已处理同一来源事实，未重复改变事件或生成通知。',event_id=old.get('event_id'));decisions.append(result)
                if old.get('event_id'):
                    head=db.execute('SELECT ref FROM risk_event_heads WHERE workspace=? AND id=?',(w,old['event_id'])).fetchone()
                    if head:events.append(json.loads(head[0]))
                continue
            incident_key='risk:'+digest([m['monitor_id'],s['parsed']['provider'],n['incident_id'],n['destination'],n['route']])
            head=db.execute('SELECT id,ref FROM risk_event_heads WHERE workspace=? AND incident_key=?',(w,incident_key)).fetchone();old=None;oldref=None
            if head:old,oldref=self.event_core(db,actor,w,head['id'],ref=json.loads(head['ref']));result['event_id']=head['id']
            if n['destination']!=m['destination'] or n['route']!=m['route'] or n['risk_type'] not in m['risk_types']:result['reason']='目的地、航线或风险类型不匹配固定监控。'
            elif old and n['id']==old['news']['id'] and n['revision']<old['news']['revision']:result.update(decision='held',reason='旧资讯修订迟到，未回退事故状态。')
            elif old and (row['collected']<stamp(old['news']['collected_at']) or row['collected']==stamp(old['news']['collected_at']) and row['sha']!=digest(old['news'])):result.update(decision='held',reason='事故观察倒退或同刻不同事实，旧状态保持。')
            elif n['status']=='unknown' or n['status']=='active' and n['severity'] is None:result.update(decision='held',reason='来源状态/严重级别未知，未触发或解除。')
            elif n['status']=='active' and RANK[n['severity']]<RANK[m['minimum_severity']]:result['reason']='未达到固定最低级别，不能据此解除旧风险。'
            elif n['status']=='cleared' and (not old or old['status']=='cleared'):result['reason']='来源明确解除，但没有相应活动风险需要再次解除。'
            elif old and row['sha']==digest(old['news']) and old['monitor_version']==m['version']:result.update(decision='duplicate',reason='事故最新来源事实未改变。')
            else:
                if not old and db.execute('SELECT count(*) FROM risk_event_heads WHERE workspace=?',(w,)).fetchone()[0]>=2000:raise Failure(413,'风险事故最多2000份。')
                identity=head['id'] if head else self.store.put(db,w,'risk_event_identity',dict(incident_key=incident_key,monitor_id=m['monitor_id']))['version']['id']
                ordinal=oldref['revision']+1 if oldref else 1
                if ordinal>1000:raise Failure(413,'单个风险事故最多1000个状态版本。')
                change_id=self.store.put(db,w,'risk_change_identity',dict(event_id=identity,ordinal=ordinal))['version']['id']
                kind='triggered' if not old else 'cleared' if n['status']=='cleared' else 'reopened' if old['status']=='cleared' else 'updated';at=context['at'];evidence=[self.evidence(db,w,s,n)]
                reason='同范围较晚来源明确解除；不是人工已核对或数据缺失。' if n['status']=='cleared' else '目的地、航线、风险类型与固定级别条件命中；来源明确声明仍有影响。'
                provenance=Service(self.store,self.contracts).provenance(db,w,[p['news_snapshot'],p['monitor_version'],p['rule_version']],p['rule_version']);provenance['gaps'].append('仅按提供者明确结构化状态/级别匹配，未独立证实外部事故或从新闻原文推断。')
                core=dict(event_id=identity,incident_key=incident_key,status=n['status'],severity=n['severity'] or 'unknown',destination=n['destination'],route=n['route'],risk_type=n['risk_type'],monitor_version=m['version'],rule_version=p['rule_version'],latest_change_id=change_id,evidence=evidence,provenance=provenance,news_snapshot=s['version'],news=n,window=p['window'],recorded_at=at)
                # Public versions bind canonical semantic records. Cyclic derived links
                # (change→event and event→latest change/proposals) are validated projections.
                ref=dict(id=identity,revision=ordinal,sha256=digest(core))
                change=dict(event_id=identity,previous_event_version=oldref,event_version=ref,kind=kind,previous_status=old['status'] if old else None,next_status=n['status'],monitor_version=m['version'],rule_version=p['rule_version'],evidence=evidence,reason=reason,recorded_at=at,news_snapshot=s['version'])
                cref=dict(id=change_id,revision=1,sha256=digest(change))
                db.execute('INSERT INTO risk_event_versions VALUES(?,?,?,?,?)',(w,identity,ordinal,encode(ref),encode(core)));db.execute('INSERT OR REPLACE INTO risk_event_heads VALUES(?,?,?,?)',(w,identity,incident_key,encode(ref)));db.execute('INSERT INTO risk_changes VALUES(?,?,?,?,?,?)',(w,change_id,identity,ordinal,encode(cref),encode(change)))
                result.update(decision=kind,reason=reason,event_id=identity);events.append(ref)
                notice_payload=dict(event_version=ref,recipient_id=actor,channels=m['channels'],template_version=m['notification_template'])
                value=notices.prepare(db,actor,w,notice_payload,subscription=m['version'] if m['authorize_self_notifications'] else None)
                for notice,proposal in zip(value['data']['notices'],value['data']['proposals']):
                    db.execute('INSERT INTO risk_change_notices VALUES(?,?,?,?)',(w,change_id,notice['id'],proposal['version']['id']));proposals.append(proposal)
                    if m['authorize_self_notifications']:
                        common=dict(proposal_version=proposal['version'],payload_sha256=proposal['payload_sha256']);review=notices.review(db,actor,w,proposal['version']['id'],dict(common,decision='approved'));notices.execute(db,actor,w,proposal['version']['id'],dict(common,review_id=review['id']))
                self.project_event(db,actor,w,identity,ordinal)
            if result['decision'] in ['held','excluded']:gaps.append(result['reason'])
            db.execute('INSERT INTO risk_decisions VALUES(?,?,?,?,?)',(w,m['version']['id'],key,window_key,encode(result)));decisions.append(result)
        provenance=Service(self.store,self.contracts).provenance(db,w,[p['news_snapshot'],p['monitor_version'],p['rule_version']],p['rule_version']);provenance['gaps'].extend(dict.fromkeys(gaps))
        unique={encode(v):v for v in events};output=dict(requirement_id='REQ-034',operation_id='detectSupplyChainRisks',data=dict(events=list(unique.values()),notification_proposals=proposals,provenance=provenance));self.contracts.definition('intelligence.schemas.json','detectSupplyChainRisksResult',output)
        artifact=self.store.put(db,w,'risk_detection',dict(input=p,result=output,decisions=decisions,created_at=context['at'],source_versions=[p['news_snapshot'],p['monitor_version'],p['rule_version']]))
        return output,artifact['version']
    def proposal_ids(self,db,w,change_id):
        return [r[0] for r in db.execute('SELECT proposal FROM risk_change_notices WHERE workspace=? AND change_id=? ORDER BY proposal',(w,change_id))]
    def project_change(self,db,actor,w,identifier):
        body,ref=self.change_core(db,actor,w,identifier);value={k:v for k,v in body.items() if k!='news_snapshot'};value.update(version=ref,notification_proposal_ids=self.proposal_ids(db,w,identifier))
        for identifier in value['notification_proposal_ids']:
            row=db.execute('SELECT context FROM notification_proposals WHERE workspace=? AND id=?',(w,identifier)).fetchone()
            if not row:raise Failure(409,'风险变化关联的通知提案缺失。','version_conflict')
            context=self.obj(db,w,json.loads(row[0]),'notification_context')
            if context['event_version']!=body['event_version'] or context['transition_version']!=ref:raise Failure(409,'通知与风险原变化不同。','version_conflict')
        self.contracts.definition('common.schema.json','RiskEventChange',value);return value
    def project_event(self,db,actor,w,identifier,revision=None):
        core,ref=self.event_core(db,actor,w,identifier,revision);change=self.project_change(db,actor,w,core['latest_change_id'])
        if change['event_id']!=identifier or change['event_version']!=ref:raise Failure(409,'风险投影与最新变化不一致。','version_conflict')
        ack=db.execute('SELECT body FROM risk_acknowledgements WHERE workspace=? AND event=? AND revision=?',(w,identifier,ref['revision'])).fetchone()
        value={k:core[k] for k in ['incident_key','status','severity','destination','route','risk_type','monitor_version','rule_version','evidence','provenance']}
        value.update(version=ref,workspace_id=w,latest_change=change['version'],notification_proposal_ids=change['notification_proposal_ids'],acknowledgement=json.loads(ack[0]) if ack else None);self.contracts.definition('common.schema.json','RiskEvent',value);return value
    def history(self,db,actor,w,identifier,revision,limit,cursor):
        core,ref=self.event_core(db,actor,w,identifier,revision)
        ids=[r[0] for r in db.execute('SELECT id FROM risk_changes WHERE workspace=? AND event=? AND ordinal<=? ORDER BY ordinal DESC',(w,identifier,ref['revision']))]
        page=self.store.page(db,actor,w,encode(dict(resource='risk_changes',event=ref,limit=limit)),ids,ref,limit,cursor)
        page['items']=[self.project_change(db,actor,w,x) for x in page['items']];return page
    def acknowledge(self,db,actor,w,identifier,p):
        self.guard(db,actor,w,'policy.execute')
        if not isinstance(p,dict) or set(p)!={'event_version','reason'}:raise Failure(422,'人工核对需固定事件版本及说明。')
        self.contracts.definition('common.schema.json','VersionRef',p['event_version'])
        text(p['reason'],1000,'核对说明');core,ref=self.event_core(db,actor,w,identifier,ref=p['event_version'])
        if core['event_id']!=identifier:raise Failure(409,'事件身份不同。','version_conflict')
        old=db.execute('SELECT body FROM risk_acknowledgements WHERE workspace=? AND event=? AND revision=?',(w,identifier,ref['revision'])).fetchone()
        if old:
            value=json.loads(old[0])
            if value['reason']!=p['reason'] or value['actor_id']!=actor:raise Failure(409,'此状态版本已有人工核对；未覆盖原记录。','version_conflict')
            return self.project_event(db,actor,w,identifier,ref['revision'])
        value=dict(actor_id=actor,event_version=ref,recorded_at=now(),reason=p['reason'])
        db.execute('INSERT INTO risk_acknowledgements VALUES(?,?,?,?)',(w,identifier,ref['revision'],encode(value)))
        return self.project_event(db,actor,w,identifier,ref['revision'])
    def result(self,db,actor,w,ref):
        value=self.obj(db,w,ref,'risk_detection');self.snapshot(db,actor,w,value['input']['news_snapshot']);self.monitor(db,actor,w,value['input']['monitor_version'])
        for event in value['result']['data']['events']:self.event_core(db,actor,w,event['id'],event['revision'],event)
        for proposal in value['result']['data']['notification_proposals']:
            notices=self.notifications
            if notices is None:
                from .notifications import Notifications
                notices=Notifications(self.store,self.contracts,risk_reader=self.reader)
            if notices.frozen(db,w,proposal['version']['id'],actor)['proposal']!=proposal:raise Failure(409,'风险检测提案与原结果不同。','version_conflict')
        return value
    def artifact_access(self,db,actor,w,artifact):
        row=db.execute('SELECT snapshot FROM risk_news_artifacts WHERE workspace=? AND artifact=?',(w,artifact['version']['id'])).fetchone()
        if row:self.snapshot(db,actor,w,json.loads(row[0]))
