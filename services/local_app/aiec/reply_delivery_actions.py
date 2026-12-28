"""Explicit content review and a leased, query-first owned-fixture outbox."""
import base64
from datetime import datetime,timezone
import json
import time

from .store import Failure,digest,encode,now,uid,problem


class ReplyDeliveryActions:
    def __init__(self,lib):self.lib=lib;self.store=lib.store;self.contracts=lib.contracts
    def guard(self,db,actor,w,cap='policy.read'):
        self.lib.guard(db,actor,w);return self.lib.access.guard(db,actor,w,cap)
    def frozen(self,db,actor,w,identifier,current=False):
        self.guard(db,actor,w);row=db.execute('SELECT * FROM reply_delivery_proposals WHERE workspace=? AND id=?',(w,identifier)).fetchone()
        if not row:raise Failure(404,'多模态提案不可访问。','not_found')
        plan=self.lib.read(db,actor,w,json.loads(row['plan'])['id'])
        if current and plan['applicability']!='current':raise Failure(409,'当前原话、答复、规则、渠道或引擎已变化，需明确重新准备。','version_conflict')
        return row,plan
    def check(self,db,actor,w,identifier,p,cap):
        self.contracts.definition('common.schema.json','VersionRef',p['proposal_version'])
        stamp=self.guard(db,actor,w,cap);row,plan=self.frozen(db,actor,w,identifier);proposal=plan['proposal']
        if p['proposal_version']!=proposal['version'] or p['payload_sha256']!=proposal['payload_sha256']:raise Failure(409,'所复核提案版本或正文摘要不同。','version_conflict')
        return stamp,row,plan
    def review(self,db,actor,w,identifier,p):
        if not isinstance(p,dict) or set(p)!={'proposal_version','payload_sha256','decision','confirmed_owned_fixture'} or p['confirmed_owned_fixture'] is not True or p['decision'] not in ['approved','rejected']:raise Failure(422,'需固定提案/摘要、明确内容决定及自有测试范围确认。')
        stamp,row,plan=self.check(db,actor,w,identifier,p,'policy.review')
        if p['decision']=='approved':self.frozen(db,actor,w,identifier,True)
        expires=time.time()+600;value=dict(id=uid(),proposal_version=plan['proposal']['version'],payload_sha256=plan['proposal']['payload_sha256'],reviewer_id=actor,expires_at=datetime.fromtimestamp(expires,timezone.utc).isoformat(),decision=p['decision']);self.contracts.definition('common.schema.json','ActionReview',value)
        db.execute('INSERT INTO reply_delivery_reviews VALUES(?,?,?,?,?)',(value['id'],w,identifier,encode(value),encode(dict(reviewer=stamp,expires=expires))));db.execute('UPDATE reply_delivery_proposals SET latest_review=? WHERE workspace=? AND id=?',(value['id'],w,identifier));return value
    def approval(self,db,w,row,execution):
        r=db.execute('SELECT body,scope FROM reply_delivery_reviews WHERE workspace=? AND proposal=? AND id=?',(w,row['id'],execution['review_id'])).fetchone()
        if not r:raise Failure(409,'原内容审核缺失。','version_conflict')
        review,scope=map(json.loads,r)
        if row['latest_review']!=review['id'] or review['decision']!='approved' or time.time()>=scope['expires'] or self.guard(db,review['reviewer_id'],w,'policy.review')!=scope['reviewer']:raise Failure(409,'最新内容审核未批准、过期或权限修订已变化。','version_conflict')
    def execute(self,db,actor,w,identifier,p):
        if not isinstance(p,dict) or set(p)!={'proposal_version','payload_sha256','review_id','confirmed_owned_fixture'} or p['confirmed_owned_fixture'] is not True:raise Failure(422,'需固定提案、审核及自有测试发送确认。')
        self.contracts.definition('common.schema.json','Id',p['review_id']);stamp,row,plan=self.check(db,actor,w,identifier,p,'policy.execute');old=db.execute('SELECT body FROM reply_delivery_executions WHERE workspace=? AND proposal=?',(w,identifier)).fetchone()
        if old:
            v=json.loads(old[0])
            if v['review_id']!=p['review_id']:raise Failure(409,'此提案已有执行，请核对原回执，不另建发送。','version_conflict')
            return v
        self.frozen(db,actor,w,identifier,True);execution=dict(id=uid(),proposal_version=plan['proposal']['version'],review_id=p['review_id'],state='queued',cancel_requested=False,receipts=[],problem=None);self.approval(db,w,row,execution);self.contracts.definition('common.schema.json','ActionExecution',execution)
        ctx=self.lib.prepare(db,actor,w,plan['payload']);d=dict(revision=1,action='deliver',wire_started=False,delivery_key=uid(),descriptor=ctx['capability']['descriptor'],executor=stamp,attempts=[],last_response=None,known_not_received=False,real_consumer_delivery=False)
        db.execute('INSERT INTO reply_delivery_executions(id,workspace,proposal,actor,body,delivery) VALUES(?,?,?,?,?,?)',(execution['id'],w,identifier,actor,encode(execution),encode(d)));return execution
    def execution(self,db,actor,w,identifier):
        row=db.execute('SELECT * FROM reply_delivery_executions WHERE workspace=? AND id=?',(w,identifier)).fetchone()
        if not row:raise Failure(404,'回复执行不可访问。','not_found')
        self.frozen(db,actor,w,row['proposal']);return dict(execution=json.loads(row['body']),delivery=json.loads(row['delivery']))
    def save(self,db,identifier,execution,d):
        self.contracts.definition('common.schema.json','ActionExecution',execution);db.execute('UPDATE reply_delivery_executions SET body=?,delivery=?,lease=0 WHERE id=?',(encode(execution),encode(d),identifier))
    def control(self,db,actor,w,identifier,p):
        if not isinstance(p,dict) or set(p)!={'action','expected_revision'} or p['action'] not in ['query','retry','cancel'] or type(p['expected_revision']) is not int:raise Failure(422,'选择查询、重试或取消及当前修订号。')
        self.guard(db,actor,w,'policy.execute');view=self.execution(db,actor,w,identifier);e,d=view['execution'],view['delivery'];row=db.execute('SELECT * FROM reply_delivery_executions WHERE workspace=? AND id=?',(w,identifier)).fetchone()
        if d['revision']!=p['expected_revision'] or row['lease']>time.time():raise Failure(409,'执行已变化或正在核对中，先读取当前记录。','version_conflict')
        if p['action']=='cancel':
            if e['state']=='queued' and not d['wire_started']:e.update(state='cancelled',cancel_requested=True,problem=None)
            elif e['state']=='reconciling':e['cancel_requested']=True;d['action']='query';e['state']='queued'
            else:raise Failure(409,'此状态不能取消；已开始传输不能声明撤回。','version_conflict')
        elif p['action']=='query':
            if e['state'] not in ['reconciling','failed']:raise Failure(409,'当前状态无需查询原回执。','version_conflict')
            d['action']='query';e.update(state='queued',problem=None)
        else:
            if e['state']!='failed' or not d['known_not_received'] or e['cancel_requested']:raise Failure(409,'结果未知须先核对原回执，不能直接重发。','version_conflict')
            proposal_row,_=self.frozen(db,actor,w,row['proposal'],True);self.approval(db,w,proposal_row,e)
            if self.guard(db,row['actor'],w,'policy.execute')!=d['executor']:raise Failure(409,'原执行者权限修订不同，请保留原执行并重新准备提案。','version_conflict')
            d['action']='deliver';d['wire_started']=False;e.update(state='queued',problem=None)
        d['revision']+=1;self.save(db,identifier,e,d);return dict(execution=e,delivery=d)
    def wire(self,db,actor,w,plan):
        proposal=plan['proposal'];ctx=self.lib.prepare(db,actor,w,plan['payload'],False,False);media=[]
        for a in proposal['payload']['attachments']:
            self.lib.artifact_access(db,actor,w,a);saved,raw=self.store.object(db,w,a['version']['id'],'artifact',a['version'])
            if saved!=a or raw is None or digest(raw)!=a['version']['sha256'] or len(raw)!=a['byte_length']:raise Failure(409,'固定媒体原文件缺失或摘要变化，未替换。','version_conflict')
            media.append(dict(artifact=a,base64=base64.b64encode(raw).decode()))
        return dict(payload=proposal['payload'],formats=plan['selected_formats'],media=media,capability_version=ctx['capability']['provider']['version']),ctx
    def validate_response(self,value,w,connection,key,wire):
        if not isinstance(value,dict) or value.get('real_consumer_delivery') is not False or value.get('state') not in ['received','not_received']:raise Failure(502,'自有实例回执语义不可核验。','internal_error')
        receipt=value.get('receipt')
        if value['state']=='not_received':
            if receipt is not None:raise Failure(502,'未收到声明与回执冲突。','internal_error')
            return None
        expected=dict(workspace_id=w,connection_id=connection,delivery_key=key,payload_sha256=digest(wire['payload']),request_sha256=digest(wire),conversation_version=wire['payload']['conversation_version'],recipient_id=wire['payload']['recipient_id'],formats=wire['formats'],assets=[dict(version=a['artifact']['version'],media_type=a['artifact']['media_type'],byte_length=a['artifact']['byte_length']) for a in wire['media']],capability_version=wire['capability_version'],state='owned_fixture_received',fixture_only=True,vendor_verified=False,real_consumer_delivery=False)
        if not isinstance(receipt,dict) or set(receipt)!=set(expected)|{'id','observed_at'} or any(receipt[k]!=v for k,v in expected.items()):raise Failure(502,'回执的原提交键、接收人、正文、媒体或渠道版本不同。','internal_error')
        self.contracts.definition('common.schema.json','Id',receipt['id']);self.contracts.validate(dict(type='string',format='date-time'),receipt['observed_at']);return receipt
    def tick(self,owner,lease_seconds=30):
        with self.store.transaction() as db:
            row=db.execute("SELECT * FROM reply_delivery_executions WHERE lease<? AND json_extract(body,'$.state') IN ('queued','submitting') ORDER BY rowid LIMIT 1",(time.time(),)).fetchone()
            if not row:return False
            identifier,w,actor=row['id'],row['workspace'],row['actor'];e,d=json.loads(row['body']),json.loads(row['delivery']);query=d['action']=='query' or e['state']=='submitting';wire=None
            try:
                self.guard(db,actor,w,'policy.execute');proposal_row,plan=self.frozen(db,actor,w,row['proposal'],not query);wire,ctx=self.wire(db,actor,w,plan)
                if self.lib.client.descriptor(w,plan['proposal']['connection_id'])!=d['descriptor']:raise Failure(409,'原自有收件实例改变，不能转发或查询到另一实例。','version_conflict')
                if not query:
                    self.approval(db,w,proposal_row,e)
                    if self.guard(db,actor,w,'policy.execute')!=d['executor']:raise Failure(409,'原执行权限修订不同。','version_conflict')
                if len(d['attempts'])>=100:raise Failure(413,'此执行已达100次核对/发送上限，未丢弃历史。')
            except Failure as error:
                unknown=d['wire_started'];e.update(state='reconciling' if unknown else 'failed',problem=self.issue(error.detail,unknown));d.update(revision=d['revision']+1,known_not_received=not unknown);self.save(db,identifier,e,d);return True
            epoch=row['epoch']+1;d['revision']+=1;d['attempts'].append(dict(kind='query' if query else 'preflight',at=now(),outcome='pending'));e.update(state='submitting',problem=None);db.execute('UPDATE reply_delivery_executions SET body=?,delivery=?,owner=?,epoch=?,lease=? WHERE id=?',(encode(e),encode(d),owner,epoch,time.time()+max(lease_seconds,20),identifier))
        response=None;error=None;wire_started=d['wire_started']
        try:
            if not query:
                current=self.lib.client.request('capabilities',w,plan['proposal']['connection_id'],{},uid(),d['descriptor'])
                if current['capability']!=ctx['capability']['provider']:raise Failure(409,'发送前渠道支持形式已变化，需重新核对与准备。','version_conflict')
                with self.store.transaction() as db:
                    owned=db.execute('SELECT * FROM reply_delivery_executions WHERE id=?',(identifier,)).fetchone()
                    if owned['owner']!=owner or owned['epoch']!=epoch or owned['lease']<=time.time():return True
                    proposal_row,_=self.frozen(db,actor,w,row['proposal'],True);self.approval(db,w,proposal_row,e)
                    if self.guard(db,actor,w,'policy.execute')!=d['executor']:raise Failure(409,'发送前执行权限发生变化。','version_conflict')
                    wire_started=True;d['wire_started']=True;d['attempts'][-1]['kind']='deliver';db.execute('UPDATE reply_delivery_executions SET delivery=? WHERE id=?',(encode(d),identifier))
            response=self.lib.client.request('inspect' if query else 'deliver',w,plan['proposal']['connection_id'],dict(delivery_key=d['delivery_key'],payload_sha256=digest(wire['payload'])) if query else wire,uid() if query else d['delivery_key'],d['descriptor']);receipt=self.validate_response(response,w,plan['proposal']['connection_id'],d['delivery_key'],wire)
        except Exception as caught:error=caught if isinstance(caught,Failure) else Failure(503,'自有实例响应无法核验，保留原标识。','outcome_unknown')
        with self.store.transaction() as db:
            owned=db.execute('SELECT * FROM reply_delivery_executions WHERE id=?',(identifier,)).fetchone()
            if owned['owner']!=owner or owned['epoch']!=epoch or owned['lease']<=time.time():return True
            e,d=json.loads(owned['body']),json.loads(owned['delivery']);d['revision']+=1;d['wire_started']=wire_started;d['last_response']=response;d['attempts'][-1].update(finished_at=now(),outcome='unverified' if error else response['state'])
            if response is not None:
                evidence=self.store.put(db,w,'support_reply_delivery_receipt',dict(execution_id=identifier,response=response,observed_at=now(),source_versions=plan['source_versions'],real_consumer_delivery=False),origin='first_party');d['last_evidence_version']=evidence['version']
            try:
                stamp=self.guard(db,actor,w,'policy.execute');proposal_row,_=self.frozen(db,actor,w,row['proposal'],not query)
                if not query:
                    self.approval(db,w,proposal_row,e)
                    if stamp!=d['executor']:raise Failure(409,'传输期间原执行权限修订发生变化，先核对原回执。','version_conflict')
            except Failure as caught:error=caught
            if error:
                unknown=wire_started or query;e.update(state='reconciling' if unknown else 'failed',problem=self.issue(error.detail,unknown));d['known_not_received']=not unknown
            elif receipt is None:
                d['known_not_received']=True;e.update(state='cancelled' if e['cancel_requested'] else 'failed',problem=None if e['cancel_requested'] else self.issue('原标识查询确认当前未收到；重试仍需原审核及当前依据。',False))
            else:
                source=dict(id=evidence['version']['id'],version=evidence['version'],origin='first_party',evidence_type='channel_receipt',external=plan['proposal']['target'],observed_at=receipt['observed_at'],retention='approved_persistent',policy_ref=self.lib.access.authority(db,w));channel=dict(connection_id=plan['proposal']['connection_id'],external_request_id=d['delivery_key'],external_object=plan['proposal']['target'],status='partial',observed_at=receipt['observed_at'],evidence=source);self.contracts.definition('common.schema.json','ChannelReceipt',channel);e.update(state='partial',receipts=[channel],problem=None);d['known_not_received']=False
            self.save(db,identifier,e,d);return True
    @staticmethod
    def issue(detail,unknown):
        value=problem(Failure(503,detail,'outcome_unknown' if unknown else 'capability_unverified'))
        if unknown:value['retry']='after_reconcile'
        return value
