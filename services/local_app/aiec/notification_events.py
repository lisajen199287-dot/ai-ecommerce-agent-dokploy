"""Domain-specific event guards hidden behind the notification event boundary."""
import json
from .store import Failure

class NotificationEvents:
    def __init__(self,owner):self.owner=owner
    def risks(self):
        from .supply_risks import SupplyRisks
        return SupplyRisks(self.owner.store,self.owner.contracts,reader=self.owner.risk_reader,notifications=self.owner)
    def kind(self,db,w,ref):
        row=db.execute('SELECT kind FROM objects WHERE workspace=? AND id=?',(w,ref['id'])).fetchone()
        if not row:raise Failure(404,'通知原事件不可访问。','not_found')
        return row[0]
    def guard_event(self,db,actor,w,ref):
        if self.kind(db,w,ref)=='risk_event_identity':self.risks().event_core(db,actor,w,ref['id'],ref['revision'],ref)
        else:self.owner.alerts.event(db,actor,w,ref['id'])
    def read(self,db,actor,w,ref,current=False):
        if self.kind(db,w,ref)!='risk_event_identity':
            e=self.owner.alerts.event(db,actor,w,ref['id'])
            if e['event']['version']!=ref:raise Failure(409,'事件固定摘要不同。','version_conflict')
            last=e['transitions'][-1]
            if last['kind'] not in ['firing','resolved']:raise Failure(409,'人工关闭不自动发送数据恢复通知。','version_conflict')
            if current:self.owner.alerts.read_rule(db,actor,w,e['rule']['version'],True)
            return dict(version=ref,name=e['rule']['name'],transition=last['version'],state='触发' if last['kind']=='firing' else '数据已解除',at=last['at'],window=last['evaluation']['window'],lines=[o['metric_version']['id']+': '+(o['value'] if o['value'] is not None else '未知')+' '+o.get('unit','') for o in last['evaluation']['observations']])
        lib=self.risks();core,version=lib.event_core(db,actor,w,ref['id'],ref['revision'],ref)
        m=lib.monitor(db,actor,w,core['monitor_version'],current);change,cref=lib.change_core(db,actor,w,core['latest_change_id'])
        if change['event_version']!=ref:raise Failure(409,'风险事件与变化固定版本不符。','version_conflict')
        if current:
            head=db.execute('SELECT ref FROM risk_event_heads WHERE workspace=? AND id=?',(w,ref['id'])).fetchone()
            if not head or json.loads(head[0])!=ref:raise Failure(409,'风险事件已变化，旧通知未继续发送。','version_conflict')
        n=core['news']
        return dict(version=version,name=m['name'],transition=cref,state='来源已明确解除' if core['status']=='cleared' else {'triggered':'触发','updated':'来源修订','reopened':'重新触发'}[change['kind']],at=change['recorded_at'],window=core['window'],lines=[n['title'],n['quote'] if len(n['quote'])<=1000 else '完整原文见固定事件证据（'+str(len(n['quote']))+'字符）。',core['destination']+' · '+core['route']+' · '+core['risk_type']+' · '+core['severity'],'来源 '+n['source_ref'],'命中原因 '+change['reason']])
    def historical(self,db,actor,w,event,transition):
        # Historical receipt queries retain old versions and never enable a new send.
        if self.kind(db,w,event)=='risk_event_identity':
            lib=self.risks();core,ref=lib.event_core(db,actor,w,event['id'],event['revision'],event);change,cref=lib.change_core(db,actor,w,transition['id'])
            if cref!=transition or change['event_version']!=ref or core['latest_change_id']!=cref['id']:raise Failure(409,'通知与原风险变化不同。','version_conflict')
        else:
            self.owner.alerts.event(db,actor,w,event['id']);t=self.owner.obj(db,w,transition,'alert_transition')
            if t['event_id']!=event['id']:raise Failure(409,'通知与原指标转换不同。','version_conflict')
    def standing(self,db,actor,w,context,current):
        ref=context['subscription']
        if self.kind(db,w,ref)!='risk_monitor':
            return self.owner.subscription(db,actor,w,ref,current)
        m=self.risks().monitor(db,actor,w,ref,current)
        if m['recipient_id']!=actor or m['notification_template']!=context['template_version'] or context['channel'] not in m['channels'] or not m['authorize_self_notifications']:raise Failure(409,'原风险监控不包含此本人通知授权。','version_conflict')
        if current and (m['authority']!=self.owner.guard(db,actor,w,'policy.execute') or context['channel']=='sms' and m['receiver']!=self.owner.descriptor()):raise Failure(409,'原风险通知权限或接收器已改变。','version_conflict')
        return m
