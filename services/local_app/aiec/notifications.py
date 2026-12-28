"""Frozen alert notifications, self inbox and explicitly authorized local delivery."""
from datetime import datetime,timezone
import hashlib,json,time
from pathlib import Path
from .alert_rules import AlertRules
from .access import PolicyAccess
from .scenario_receiver import ReceiverClient
from .service import Service
from .store import Failure,digest,encode,now,problem,uid

ENGINE='alert-notification-self-and-owned-receiver-v1'
class Notifications:
    def __init__(self,store,contracts,receiver_profile=None,risk_reader=None):
        self.store,self.contracts=store,contracts;self.alerts=AlertRules(store,contracts);self.access=PolicyAccess(store);self.receiver=ReceiverClient(receiver_profile)
        from .notification_events import NotificationEvents
        self.risk_reader=risk_reader;self.events=NotificationEvents(self)
    def initialize(self):
        self.alerts.initialize()
        with self.store.connection() as db:db.executescript('''
CREATE TABLE IF NOT EXISTS notification_notices(id TEXT PRIMARY KEY,workspace TEXT NOT NULL,actor TEXT NOT NULL,dedup_key TEXT NOT NULL,body TEXT NOT NULL,UNIQUE(workspace,dedup_key));
CREATE TABLE IF NOT EXISTS notification_proposals(id TEXT PRIMARY KEY,workspace TEXT NOT NULL,notice TEXT NOT NULL UNIQUE,context TEXT NOT NULL,latest_review TEXT);
CREATE TABLE IF NOT EXISTS notification_reviews(id TEXT PRIMARY KEY,workspace TEXT NOT NULL,proposal TEXT NOT NULL,body TEXT NOT NULL,context TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS notification_executions(id TEXT PRIMARY KEY,workspace TEXT NOT NULL,proposal TEXT NOT NULL UNIQUE,body TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS notification_inbox(workspace TEXT,recipient TEXT,id TEXT,body TEXT NOT NULL,read_at TEXT,PRIMARY KEY(workspace,recipient,id));
CREATE TABLE IF NOT EXISTS notification_subscriptions(workspace TEXT,id TEXT,ref TEXT NOT NULL,actor TEXT NOT NULL,cursor INTEGER NOT NULL,last_error TEXT,PRIMARY KEY(workspace,id));
CREATE TABLE IF NOT EXISTS notification_deliveries(id TEXT PRIMARY KEY,workspace TEXT NOT NULL,actor TEXT NOT NULL,body TEXT NOT NULL,owner TEXT,epoch INTEGER NOT NULL DEFAULT 0,lease REAL NOT NULL DEFAULT 0);
''')
    def guard(self,db,actor,w,capability='policy.read'):return self.access.guard(db,actor,w,capability)
    def descriptor(self):
        try:return self.receiver.descriptor()
        except (OSError,ValueError,TypeError):raise Failure(503,'自有通知接收器的私有配置不可读取，未改用其他地址。','capability_unverified') from None
    def signature(self):return digest(dict(engine=ENGINE,source=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),alert=self.alerts.signature(),event_adapter=hashlib.sha256(Path(__file__).with_name('notification_events.py').read_bytes()).hexdigest(),risk=self.events.risks().signature()))
    def obj(self,db,w,ref,kind):return self.alerts.obj(db,w,ref,kind)
    def template(self,db,actor,w,ref,current=False):
        self.guard(db,actor,w);v=self.obj(db,w,ref,'notification_template')
        if current and v['runtime_signature']!=self.signature():raise Failure(409,'通知实现已变化，请核对并保存新模板。','version_conflict')
        return v
    def create_template(self,db,actor,w,p):
        self.guard(db,actor,w,'policy.prepare')
        if not isinstance(p,dict) or set(p)!={'name','prefix'} or any(not isinstance(p[k],str) or not 1<=len(p[k].strip())<=80 or any(ord(c)<32 for c in p[k]) for k in ['name','prefix']):raise Failure(422,'模板需1至80字的名称与消息前缀，正文由原事件生成。')
        if db.execute("SELECT count(*) FROM objects WHERE workspace=? AND kind='notification_template'",(w,)).fetchone()[0]>=200:raise Failure(413,'通知模板最多200份。')
        return self.store.put(db,w,'notification_template',dict(p,engine=ENGINE,runtime_signature=self.signature(),created_by=actor,created_at=now(),format='prefix,rule,state,window,exactvalues,versionrefs',evaluation_only=True))
    def notice(self,db,actor,w,identifier):
        self.guard(db,actor,w);row=db.execute('SELECT * FROM notification_notices WHERE workspace=? AND id=?',(w,identifier)).fetchone()
        if not row:raise Failure(404,'通知不可访问。','not_found')
        value=json.loads(row['body'])
        if value['recipient_id']!=actor:raise Failure(403,'本机通知仅向当前操作者本人开放。','forbidden')
        self.events.guard_event(db,actor,w,value['event_version'])
        return row,value
    def event_context(self,db,actor,w,p,current=True):
        self.guard(db,actor,w,'policy.prepare');self.contracts.input('prepareNotification',p)
        if p['recipient_id']!=actor:raise Failure(403,'本机只允许给当前测试操作者本人准备通知；真实联系人待核验。','forbidden')
        event=self.events.read(db,actor,w,p['event_version'],current)
        template=self.template(db,actor,w,p['template_version'],current)
        if current:
            elapsed=time.time()-datetime.fromisoformat(event['at']).timestamp()
            if not 0<=elapsed<=600:raise Failure(409,'事件转换已超过10分钟或晚于当前时刻，未发送过期警报。','version_conflict')
        text=template['prefix']+' · '+event['name']+' · '+event['state']+'\n'
        text+=event['window']['start']+' → '+event['window']['end']+' · '+event['window']['market']+'\n'
        text+='\n'.join(event['lines'])
        text+='\n事件'+event['version']['id']+' / 转换'+event['transition']['id']
        last=dict(version=event['transition'])
        event=dict(event=dict(version=event['version']))
        if len(text)>4000:raise Failure(413,'通知原文超过4000字符，未截断。')
        return event,last,template,text
    def prepare(self,db,actor,w,p,subscription=None):
        proposer=self.guard(db,actor,w,'policy.prepare');event,last,template,text=self.event_context(db,actor,w,p)
        out=[];proposals=[]
        for channel in p['channels']:
            key=digest(dict(event=event['event']['version'],transition=last['version'],recipient=actor,channel=channel))
            old=db.execute('SELECT id FROM notification_notices WHERE workspace=? AND dedup_key=?',(w,key)).fetchone()
            if old:
                oldp=db.execute('SELECT id FROM notification_proposals WHERE workspace=? AND notice=?',(w,old[0])).fetchone();frozen=self.frozen(db,w,oldp[0],actor)
                if frozen['context']['template_version']!=p['template_version']:raise Failure(409,'本事件/接收人/渠道已有通知；模板变更不自动再发。','version_conflict')
                out.append(frozen['notice']);proposals.append(frozen['proposal']);continue
            if db.execute('SELECT count(*) FROM notification_notices WHERE workspace=?',(w,)).fetchone()[0]>=10000:raise Failure(413,'通知最多10000份，旧通知未删除。')
            descriptor=self.descriptor() if channel=='sms' else None
            target=dict(platform='first_party',account_id=w,resource_type='in_app_inbox' if channel=='in_app' else 'owned_sms_interface_test' if descriptor else 'sms_not_connected',external_id=actor)
            context=self.store.put(db,w,'notification_context',dict(event_version=event['event']['version'],transition_version=last['version'],template_version=template['version'],recipient_id=actor,channel=channel,receiver=descriptor,proposer=proposer,subscription=subscription,created_at=now(),runtime_signature=self.signature(),text_sha256=digest(text),source_versions=[event['event']['version'],last['version'],template['version']]))
            payload=dict(kind='send_notification',recipient_id=actor,channel=channel,template_version=template['version'],text=text)
            provenance=Service(self.store,self.contracts).provenance(db,w,context['source_versions']+[context['version']]);provenance['gaps'].append('仅本站内本人通知；短信仅自有回环接口测试，真实服务/接收范围/费用仍待。')
            proposal=self.store.put(db,w,'action_proposal',dict(workspace_id=w,connection_id=descriptor['receiver_id'] if descriptor else w,kind='send_notification',target=target,before_version=event['event']['version'],payload_sha256=digest(payload),input_versions=context['source_versions']+[context['version']],currency=None,maximum_cost=None,provenance=provenance,payload=payload))
            self.contracts.definition('common.schema.json','ActionProposal',proposal)
            notice=dict(id=uid(),event_version=p['event_version'],recipient_id=actor,channel=channel,state='proposed',receipt=None);self.contracts.definition('common.schema.json','Notice',notice)
            db.execute('INSERT INTO notification_notices VALUES(?,?,?,?,?)',(notice['id'],w,actor,key,encode(notice)));db.execute('INSERT INTO notification_proposals VALUES(?,?,?,?,NULL)',(proposal['version']['id'],w,notice['id'],encode(context['version'])))
            out.append(notice);proposals.append(proposal)
        result=dict(requirement_id='REQ-039',operation_id='prepareNotification',data=dict(notices=out,proposals=proposals));self.contracts.definition('intelligence.schemas.json','prepareNotificationResult',result);return result
    def frozen(self,db,w,identifier,actor=None):
        row=db.execute('SELECT * FROM notification_proposals WHERE workspace=? AND id=?',(w,identifier)).fetchone()
        if not row:raise Failure(404,'通知提案不可访问。','not_found')
        context=self.obj(db,w,json.loads(row['context']),'notification_context');actor=actor or context['recipient_id'];_,notice=self.notice(db,actor,w,row['notice'])
        proposal,_=self.store.object(db,w,identifier,'action_proposal');proposal=self.obj(db,w,proposal['version'],'action_proposal')
        if proposal['payload_sha256']!=digest(proposal['payload']) or proposal['payload']['recipient_id']!=context['recipient_id'] or proposal['payload']['channel']!=context['channel'] or proposal['payload']['template_version']!=context['template_version'] or context['version'] not in proposal['input_versions']:raise Failure(409,'通知提案与固定上下文不同。','version_conflict')
        target=dict(platform='first_party',account_id=w,resource_type='in_app_inbox' if context['channel']=='in_app' else 'owned_sms_interface_test' if context['receiver'] else 'sms_not_connected',external_id=actor)
        if proposal['kind']!='send_notification' or proposal['workspace_id']!=w or proposal['target']!=target or proposal['before_version']!=context['event_version'] or proposal['connection_id']!=(context['receiver']['receiver_id'] if context['receiver'] else w) or proposal['input_versions']!=context['source_versions']+[context['version']] or digest(proposal['payload']['text'])!=context['text_sha256'] or proposal['currency'] is not None or proposal['maximum_cost'] is not None:raise Failure(409,'固定通知目标、原事件或正文不同。','version_conflict')
        self.template(db,actor,w,context['template_version']);self.events.historical(db,actor,w,context['event_version'],context['transition_version'])
        return dict(row=row,proposal=proposal,context=context,notice=notice)
    def current(self,db,w,frozen,query=False):
        c=frozen['context'];actor=c['recipient_id'];stamp=self.guard(db,actor,w,'policy.prepare')
        if stamp!=c['proposer'] or not query and c['runtime_signature']!=self.signature():raise Failure(409,'通知权限或实现已改变，未沿用旧批准。','version_conflict')
        p=dict(event_version=c['event_version'],recipient_id=actor,channels=[c['channel']],template_version=c['template_version'])
        if query:
            self.events.historical(db,actor,w,c['event_version'],c['transition_version']);self.template(db,actor,w,c['template_version'])
        else:
            event,last,_,text=self.event_context(db,actor,w,p,True)
            if last['version']!=c['transition_version'] or text!=frozen['proposal']['payload']['text']:raise Failure(409,'事件已改变，旧通知未继续发送。','version_conflict')
        if c['subscription']:
            plan=self.events.standing(db,actor,w,c,not query)
            if not query and not plan['enabled']:raise Failure(409,'自动通知订阅已暂停。','version_conflict')
        if c['channel']=='sms' and (not c['receiver'] or self.descriptor()!=c['receiver']):raise Failure(503,'短信服务未接入；原接收器配置需保持一致。','capability_unverified')
        return frozen
    def check(self,db,actor,w,identifier,p,capability):
        stamp=self.guard(db,actor,w,capability);f=self.frozen(db,w,identifier,actor)
        if p['proposal_version']!=f['proposal']['version'] or p['payload_sha256']!=f['proposal']['payload_sha256']:raise Failure(409,'通知提案固定版本或摘要不同。','version_conflict')
        return stamp,f
    def review(self,db,actor,w,identifier,p):
        stamp,f=self.check(db,actor,w,identifier,p,'policy.review')
        if p['decision']=='approved':self.current(db,w,f)
        expires=time.time()+600
        value=dict(id=uid(),proposal_version=f['proposal']['version'],payload_sha256=f['proposal']['payload_sha256'],reviewer_id=actor,expires_at=datetime.fromtimestamp(expires,timezone.utc).isoformat(),decision=p['decision'])
        self.contracts.definition('common.schema.json','ActionReview',value);db.execute('INSERT INTO notification_reviews VALUES(?,?,?,?,?)',(value['id'],w,identifier,encode(value),encode(dict(reviewer=stamp,expires=expires,standing_subscription=f['context']['subscription']))));db.execute('UPDATE notification_proposals SET latest_review=? WHERE workspace=? AND id=?',(value['id'],w,identifier));return value
    def execute_check(self,db,actor,w,identifier,p):
        value=self.check(db,actor,w,identifier,p,'policy.execute');row=db.execute('SELECT body,context FROM notification_reviews WHERE workspace=? AND proposal=? AND id=?',(w,identifier,p['review_id'])).fetchone()
        if not row:raise Failure(404,'通知复核记录不可访问。','not_found')
        return value
    def execute(self,db,actor,w,identifier,p):
        _,f=self.execute_check(db,actor,w,identifier,p)
        old=db.execute('SELECT body FROM notification_executions WHERE workspace=? AND proposal=?',(w,identifier)).fetchone()
        if old:
            existing=json.loads(old[0])
            if existing['review_id']!=p['review_id']:raise Failure(409,'通知已有执行，请读取原回执。','version_conflict')
            return existing
        self.current(db,w,f);row=db.execute('SELECT body,context FROM notification_reviews WHERE workspace=? AND proposal=? AND id=?',(w,identifier,p['review_id'])).fetchone();review,authority=map(json.loads,row)
        if f['row']['latest_review']!=review['id'] or review['decision']!='approved' or time.time()>=authority['expires'] or self.guard(db,review['reviewer_id'],w,'policy.review')!=authority['reviewer']:raise Failure(409,'当前最新通知复核未批准、已过期或权限变化。','version_conflict')
        execution=dict(id=uid(),proposal_version=f['proposal']['version'],review_id=review['id'],state='queued',cancel_requested=False,receipts=[],problem=None)
        if f['notice']['channel']=='in_app':
            message=self.store.put(db,w,'notification_message',dict(notice_id=f['notice']['id'],text=f['proposal']['payload']['text'],recipient_id=actor,event_version=f['context']['event_version'],transition_version=f['context']['transition_version'],created_at=now(),source_versions=f['proposal']['input_versions']))
            db.execute('INSERT INTO notification_inbox VALUES(?,?,?,?,NULL)',(w,actor,f['notice']['id'],encode(message)))
            evidence=self.store.put(db,w,'notification_receipt',dict(notice_id=f['notice']['id'],message_version=message['version'],observed_at=now(),mode='self_in_app',source_versions=[message['version']]))
            receipt=self.receipt(db,w,f,evidence,'confirmed',message['version']['id']);notice=dict(f['notice'],state='delivered',receipt=receipt);execution.update(state='confirmed',receipts=[receipt])
            db.execute('UPDATE notification_notices SET body=? WHERE workspace=? AND id=?',(encode(notice),w,notice['id']))
        else:
            payload=dict(transport='owned_loopback_test',purpose='analytics',new_cost=0,notification=f['proposal']['payload'],proposal_version=f['proposal']['version'])
            delivery=dict(id=f['notice']['id'],proposal_id=identifier,execution_id=execution['id'],revision=1,state='queued',action='post',event_key=digest(dict(notice=f['notice']['id'],proposal=f['proposal']['version'])),receiver=f['context']['receiver'],payload=payload,payload_sha256=digest(payload),attempts=[],receipt=None)
            db.execute('INSERT INTO notification_deliveries(id,workspace,actor,body) VALUES(?,?,?,?)',(delivery['id'],w,actor,encode(delivery)))
            queued_notice=dict(f['notice'],state='submitting');db.execute('UPDATE notification_notices SET body=? WHERE workspace=? AND id=?',(encode(queued_notice),w,queued_notice['id']))
        self.contracts.definition('common.schema.json','ActionExecution',execution);db.execute('INSERT INTO notification_executions VALUES(?,?,?,?)',(execution['id'],w,identifier,encode(execution)));return execution
    def receipt(self,db,w,f,evidence,state,request_id=None):
        source=dict(id=evidence['version']['id'],version=evidence['version'],origin='first_party',evidence_type='channel_receipt',external=f['proposal']['target'],observed_at=evidence['observed_at'],retention='approved_persistent',policy_ref=self.access.authority(db,w))
        r=dict(connection_id=f['proposal']['connection_id'],external_request_id=request_id,external_object=f['proposal']['target'],status=state,observed_at=evidence['observed_at'],evidence=source);self.contracts.definition('common.schema.json','ChannelReceipt',r);return r
    def execution(self,db,w,identifier,actor=None):
        row=db.execute('SELECT body,proposal FROM notification_executions WHERE workspace=? AND id=?',(w,identifier)).fetchone()
        if not row:raise Failure(404,'通知执行不可访问。','not_found')
        self.frozen(db,w,row['proposal'],actor);return json.loads(row['body'])
    def subscription(self,db,actor,w,ref,current=False):
        self.guard(db,actor,w);p=self.obj(db,w,ref,'notification_subscription');self.template(db,actor,w,p['template_version'],current);self.alerts.read_rule(db,actor,w,p['rule_version'],current)
        row=db.execute('SELECT ref FROM notification_subscriptions WHERE workspace=? AND id=?',(w,p['subscription_id'])).fetchone()
        if p['recipient_id']!=actor or not row:raise Failure(404,'通知订阅不可访问。','not_found')
        if current and json.loads(row[0])!=ref:raise Failure(409,'通知订阅版本改变。','version_conflict')
        return p
    def save_subscription(self,db,actor,w,identifier,p):
        stamp=self.guard(db,actor,w,'policy.execute');self.contracts.definition('common.schema.json','Id',identifier)
        keys={'rule_version','template_version','channels','enabled','expected_version','authorization'}
        if not isinstance(p,dict) or set(p)!=keys or type(p['enabled']) is not bool or not isinstance(p['channels'],list) or not p['channels'] or any(not isinstance(c,str) or c not in ['in_app','sms'] for c in p['channels']) or len(set(p['channels']))!=len(p['channels']) or p['authorization']!='self_and_owned_receiver_zero_cost':raise Failure(422,'订阅需明确规则/模板、本人渠道、启停、预期版本及零费用本机范围确认。')
        rule=self.alerts.read_rule(db,actor,w,p['rule_version'],p['enabled']);self.template(db,actor,w,p['template_version'],p['enabled'])
        if p['enabled'] and not rule['enabled']:raise Failure(409,'先启用当前预警规则，再授权自动通知。','version_conflict')
        descriptor=self.descriptor() if 'sms' in p['channels'] else None
        if p['enabled'] and 'sms' in p['channels'] and not descriptor:raise Failure(503,'短信未接入；只能在配置自有回环测试接收器后联调，未授权真实发送。','capability_unverified')
        row=db.execute('SELECT ref FROM notification_subscriptions WHERE workspace=? AND id=?',(w,identifier)).fetchone();old=json.loads(row[0]) if row else None
        if old!=p['expected_version']:raise Failure(409,'通知订阅已有新版本。','version_conflict')
        if old:self.subscription(db,actor,w,old)
        if not row and db.execute('SELECT count(*) FROM notification_subscriptions WHERE workspace=?',(w,)).fetchone()[0]>=200:raise Failure(413,'自动通知订阅最多200份。')
        if db.execute("SELECT count(*) FROM objects WHERE workspace=? AND kind='notification_subscription'",(w,)).fetchone()[0]>=2000:raise Failure(413,'通知订阅最多2000个版本。')
        plan=self.store.put(db,w,'notification_subscription',dict(subscription_id=identifier,rule_version=p['rule_version'],template_version=p['template_version'],channels=p['channels'],enabled=p['enabled'],recipient_id=actor,receiver=descriptor,authorization=p['authorization'],authority=stamp,created_at=now(),source_versions=[p['rule_version'],p['template_version']]),revision=old['revision']+1 if old else 1)
        cursor=db.execute('SELECT coalesce(max(sequence),0) FROM alert_transitions WHERE workspace=?',(w,)).fetchone()[0]
        db.execute('INSERT OR REPLACE INTO notification_subscriptions VALUES(?,?,?,?,?,NULL)',(w,identifier,encode(plan['version']),actor,cursor));return plan
    def automatic(self):
        with self.store.connection() as db:plans=[dict(r) for r in db.execute('SELECT * FROM notification_subscriptions ORDER BY workspace,id')]
        worked=False
        for row in plans:
            with self.store.transaction() as db:
                current=db.execute('SELECT * FROM notification_subscriptions WHERE workspace=? AND id=?',(row['workspace'],row['id'])).fetchone()
                if not current or current['ref']!=row['ref']:continue
                w,actor=row['workspace'],row['actor'];started=False
                try:
                    p=self.obj(db,w,json.loads(row['ref']),'notification_subscription')
                    if not p['enabled']:continue
                    self.guard(db,actor,w,'policy.execute')
                    if self.guard(db,actor,w,'policy.execute')!=p['authority']:raise Failure(409,'通知订阅的权限修订已变化，请重新核对。','version_conflict')
                    self.subscription(db,actor,w,p['version'],True)
                    if 'sms' in p['channels'] and self.descriptor()!=p['receiver']:raise Failure(409,'原短信测试接收器改变，未迁移自动发送。','version_conflict')
                    rows=db.execute('SELECT t.sequence,t.ref,e.ref AS event FROM alert_transitions t JOIN alert_events e ON e.id=t.event AND e.workspace=t.workspace WHERE t.workspace=? AND e.rule_version=? AND t.sequence>? ORDER BY t.sequence LIMIT 20',(w,p['rule_version']['id'],current['cursor'])).fetchall()
                    db.execute('SAVEPOINT notification_auto');started=True
                    for transition in rows:
                        t=self.obj(db,w,json.loads(transition['ref']),'alert_transition');e=self.alerts.event(db,actor,w,t['event_id'])
                        if t['kind'] in ['firing','resolved'] and e['transitions'][-1]['version']==t['version']:
                            result=self.prepare(db,actor,w,dict(event_version=e['event']['version'],recipient_id=actor,channels=p['channels'],template_version=p['template_version']),subscription=p['version'])
                            for proposal in result['data']['proposals']:
                                prior=db.execute('SELECT 1 FROM notification_executions WHERE workspace=? AND proposal=?',(w,proposal['version']['id'])).fetchone()
                                if not prior:
                                    common=dict(proposal_version=proposal['version'],payload_sha256=proposal['payload_sha256'])
                                    review=self.review(db,actor,w,proposal['version']['id'],dict(common,decision='approved'))
                                    self.execute(db,actor,w,proposal['version']['id'],dict(common,review_id=review['id']))
                        db.execute('UPDATE notification_subscriptions SET cursor=?,last_error=NULL WHERE workspace=? AND id=?',(transition['sequence'],w,row['id']));worked=True
                    db.execute('RELEASE notification_auto')
                except Failure as error:
                    # Roll back the current bounded batch, including inbox/queue/proposal writes.
                    if started:db.execute('ROLLBACK TO notification_auto');db.execute('RELEASE notification_auto')
                    db.execute('UPDATE notification_subscriptions SET last_error=? WHERE workspace=? AND id=?',(encode(dict(status=error.status,detail=error.detail)),w,row['id']))
        return worked
    def control(self,db,actor,w,identifier,p):
        self.guard(db,actor,w,'policy.execute')
        if not isinstance(p,dict) or set(p)!={'action','expected_revision'} or p['action'] not in ['query','retry'] or type(p['expected_revision']) is not int:raise Failure(422,'通知控制需查询或重试及精确修订号。')
        _,notice=self.notice(db,actor,w,identifier);row=db.execute('SELECT * FROM notification_deliveries WHERE workspace=? AND id=?',(w,identifier)).fetchone()
        if not row:raise Failure(404,'此通知没有短信接口处理任务。','not_found')
        d=json.loads(row['body'])
        if d['revision']!=p['expected_revision']:raise Failure(409,'通知处理记录已变化。','version_conflict')
        if p['action']=='query' and d['state'] not in ['unknown','failed','not_received','blocked']:raise Failure(409,'当前状态不需要查询原回执。','version_conflict')
        if p['action']=='retry' and d['state'] not in ['not_received','failed','blocked']:raise Failure(409,'结果未知须先查原回执，未另发一份。','version_conflict')
        f=self.frozen(db,w,d['proposal_id'],actor);self.current(db,w,f,p['action']=='query')
        if p['action']=='retry':self.delivery_authority(db,w,f,d['execution_id'])
        d.update(action=p['action'],state='queued',revision=d['revision']+1);db.execute('UPDATE notification_deliveries SET body=?,lease=0 WHERE workspace=? AND id=?',(encode(d),w,identifier));return d
    def delivery_authority(self,db,w,f,execution_id):
        execution=json.loads(db.execute('SELECT body FROM notification_executions WHERE workspace=? AND id=?',(w,execution_id)).fetchone()[0])
        row=db.execute('SELECT body,context FROM notification_reviews WHERE workspace=? AND id=? AND proposal=?',(w,execution['review_id'],f['proposal']['version']['id'])).fetchone()
        if not row:raise Failure(409,'原通知复核记录缺失。','version_conflict')
        review,authority=map(json.loads,row)
        if f['row']['latest_review']!=review['id'] or review['decision']!='approved' or time.time()>=authority['expires'] or self.guard(db,review['reviewer_id'],w,'policy.review')!=authority['reviewer']:raise Failure(409,'发送前原复核已撤回、过期或权限改变。','version_conflict')
    def tick(self,owner,lease_seconds=30):
        auto=self.automatic()
        with self.store.transaction() as db:
            row=db.execute("SELECT * FROM notification_deliveries WHERE lease<? AND json_extract(body,'$.state') IN ('queued','sending','querying') ORDER BY rowid LIMIT 1",(time.time(),)).fetchone()
            if not row:return auto
            w,actor=row['workspace'],row['actor'];d=json.loads(row['body']);query=d['action']=='query' or d['state'] in ['sending','querying']
            try:
                self.guard(db,actor,w,'policy.execute');f=self.frozen(db,w,d['proposal_id'],actor);self.current(db,w,f,query)
                if not query:self.delivery_authority(db,w,f,d['execution_id'])
                expected=dict(transport='owned_loopback_test',purpose='analytics',new_cost=0,notification=f['proposal']['payload'],proposal_version=f['proposal']['version'])
                if d['payload']!=expected or d['payload_sha256']!=digest(expected) or d['receiver']!=f['context']['receiver'] or d['event_key']!=digest(dict(notice=f['notice']['id'],proposal=f['proposal']['version'])):raise Failure(409,'固定通知、接收方或发送键不同。','version_conflict')
            except Failure as error:
                unknown=bool(d['attempts']);d.update(state='unknown' if unknown else 'blocked',revision=d['revision']+1,reason=error.detail)
                notice=json.loads(db.execute('SELECT body FROM notification_notices WHERE id=?',(d['id'],)).fetchone()[0]);notice['state']='unknown' if unknown else 'failed'
                execution=json.loads(db.execute('SELECT body FROM notification_executions WHERE id=?',(d['execution_id'],)).fetchone()[0]);issue=problem(Failure(503,error.detail,'outcome_unknown' if unknown else 'capability_unverified'))
                if unknown:issue['retry']='after_reconcile'
                execution.update(state='reconciling' if unknown else 'failed',problem=issue)
                db.execute('UPDATE notification_notices SET body=? WHERE id=?',(encode(notice),d['id']));db.execute('UPDATE notification_executions SET body=? WHERE id=?',(encode(execution),d['execution_id']))
                db.execute('UPDATE notification_deliveries SET body=?,lease=0 WHERE id=?',(encode(d),row['id']));return True
            epoch=row['epoch']+1;d.update(state='querying' if query else 'sending',revision=d['revision']+1);d['attempts'].append(dict(kind='query' if query else 'post',at=now(),outcome='pending'))
            db.execute('UPDATE notification_deliveries SET body=?,owner=?,epoch=?,lease=? WHERE id=?',(encode(d),owner,epoch,time.time()+lease_seconds,d['id']))
        try:result=self.receiver.request(d,query)
        except Exception:result=dict(state='unknown',receipt=None,reason='owned_receiver_outcome_unverified')
        with self.store.transaction() as db:
            row=db.execute('SELECT * FROM notification_deliveries WHERE id=?',(d['id'],)).fetchone()
            if row['owner']!=owner or row['epoch']!=epoch or row['lease']<=time.time():return True
            d=json.loads(row['body']);d['attempts'][-1].update(outcome=result['state'],finished_at=now());d.update(result,revision=d['revision']+1)
            try:
                f=self.frozen(db,w,d['proposal_id'],actor);self.current(db,w,f,True);self.guard(db,actor,w,'policy.execute')
            except Failure as error:
                d.update(state='unknown',reason=error.detail,last_response=result)
                old_notice=json.loads(db.execute('SELECT body FROM notification_notices WHERE id=?',(d['id'],)).fetchone()[0]);old_notice['state']='unknown'
                old_execution=json.loads(db.execute('SELECT body FROM notification_executions WHERE id=?',(d['execution_id'],)).fetchone()[0]);issue=problem(Failure(503,'发送期间权限或来源改变；原结果保留，先核对原回执。','outcome_unknown'));issue['retry']='after_reconcile';old_execution.update(state='reconciling',problem=issue)
                db.execute('UPDATE notification_notices SET body=? WHERE id=?',(encode(old_notice),d['id']));db.execute('UPDATE notification_executions SET body=? WHERE id=?',(encode(old_execution),d['execution_id']))
                db.execute('UPDATE notification_deliveries SET body=?,lease=0 WHERE id=?',(encode(d),d['id']))
                return True
            # A successful owned test reception is submitted, never carrier-delivered SMS.
            f=self.frozen(db,w,d['proposal_id'],actor);execution=json.loads(db.execute('SELECT body FROM notification_executions WHERE id=?',(d['execution_id'],)).fetchone()[0]);notice=f['notice']
            evidence=self.store.put(db,w,'notification_receipt',dict(notice_id=d['id'],observed_at=now(),mode='owned_sms_interface_test',result=result,carrier_delivery_confirmed=False,source_versions=f['proposal']['input_versions']))
            state=result['state'];receipt=self.receipt(db,w,f,evidence,'submitted' if state=='acknowledged' else 'rejected' if state in ['failed','not_received'] else 'unknown',result.get('receipt',{}).get('receipt_id') if result.get('receipt') else None)
            notice.update(state='submitting' if state=='acknowledged' else 'failed' if state in ['failed','not_received'] else 'unknown',receipt=receipt)
            issue=None
            if state!='acknowledged':
                issue=problem(Failure(503,'测试接收器拒绝/未收到。' if state in ['failed','not_received'] else '测试发送结果未知，先查询原回执。','capability_unverified' if state in ['failed','not_received'] else 'outcome_unknown'))
                if state not in ['failed','not_received']:issue['retry']='after_reconcile'
            execution.update(state='partial' if state=='acknowledged' else 'failed' if state in ['failed','not_received'] else 'reconciling',receipts=[receipt],problem=issue)
            self.contracts.definition('common.schema.json','Notice',notice);self.contracts.definition('common.schema.json','ActionExecution',execution)
            db.execute('UPDATE notification_notices SET body=? WHERE id=?',(encode(notice),notice['id']));db.execute('UPDATE notification_executions SET body=? WHERE id=?',(encode(execution),execution['id']));db.execute('UPDATE notification_deliveries SET body=?,lease=0 WHERE id=?',(encode(d),d['id']))
        return True
