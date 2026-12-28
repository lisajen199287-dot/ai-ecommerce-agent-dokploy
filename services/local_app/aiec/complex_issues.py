"""Original053: combine original045/046 and source-visible cues, never transfer ownership."""
from pathlib import Path
import json
from .store import Failure,digest,encode,now
from .meanings import Meanings
from .emotions import Emotions
from .meaning_features import validate as validate_meaning
from .emotion_features import validate as validate_emotion,points
from .complex_issue_spec import assess,WARNING
from .report_time import stamp
from .support_state import projection,public_fields


def definition():return dict(method='fixed_semantic_emotion_literal_handoff_review_v1',source_sha256={n:digest(Path(__file__).with_name(n).read_bytes()) for n in ['complex_issues.py','complex_issue_spec.py']},neural_model=False,new_neural_inference=False,training=False,performance_optimized=False,automatic_handoff=False,calibrated_probability=False)
def unique(values):return list({encode(v):v for v in values}.values())


class ComplexIssues:
    def __init__(self,store,contracts):
        self.store,self.contracts=store,contracts;self.meanings=Meanings(store,contracts);self.emotions=Emotions(store,contracts);self.support=self.meanings.support;self.service=self.support.service
    def guard(self,db,actor,w,write=False):return self.meanings.guard(db,actor,w,write)
    def object(self,db,actor,w,ref,kind):return self.meanings.object(db,actor,w,ref,kind)
    def initialize(self):
        with self.store.transaction() as db:
            db.execute('CREATE TABLE IF NOT EXISTS complex_issue_heads(workspace TEXT,id TEXT,ref TEXT NOT NULL,PRIMARY KEY(workspace,id))')
            for workspace in self.store.context(db)['workspaces']:
                w=workspace['id'];key='complex_issue_model:'+w;r=db.execute('SELECT value FROM settings WHERE key=?',(key,)).fetchone();old=self.store.object(db,w,json.loads(r[0])['id'],'support_complex_issue_model')[0] if r else None
                if old is None or old['definition']!=definition():
                    authority=self.support.access.authority(db,w);v=self.store.put(db,w,'support_complex_issue_model',dict(definition=definition(),created_at=now(),evaluation_only=True,input_versions=[authority]));db.execute('INSERT OR REPLACE INTO settings VALUES(?,?)',(key,encode(v['version'])))
    def model(self,db,actor,w,ref,current=True):
        v=self.object(db,actor,w,ref,'support_complex_issue_model')
        if self.store.origin(db,w,ref['id'])!='first_party':raise Failure(403,'组合判定实现来源已撤回。','policy_unconfirmed')
        head=db.execute('SELECT value FROM settings WHERE key=?',('complex_issue_model:'+w,)).fetchone()
        if current and (not head or json.loads(head[0])!=ref or v['definition']!=definition()):raise Failure(409,'固定组合判定实现已改版，未升级原输入。','version_conflict')
        return v
    def head(self,db,w,identifier):
        row=db.execute('SELECT ref FROM complex_issue_heads WHERE workspace=? AND id=?',(w,identifier)).fetchone();return json.loads(row[0]) if row else None
    def policy(self,db,actor,w,ref,current=True):
        v=self.object(db,actor,w,ref,'support_complex_issue_policy')
        if self.store.origin(db,w,ref['id'])!='first_party':raise Failure(403,'复杂问题策略来源已撤回。','policy_unconfirmed')
        if current and (self.head(db,w,v['policy_id'])!=ref or not v['definition']['active'] or v['engine']!=definition()):raise Failure(409,'策略已改版/暂停或实现不同，未自动换据。','version_conflict')
        self.model(db,actor,w,v['model_version'],current);return v
    def ledger(self,db,actor,w,value,kind,current):
        artifact=value['artifact'];self.object(db,actor,w,artifact['version'],'artifact');stored,raw=self.store.object(db,w,artifact['version']['id'],'artifact',artifact['version'])
        if stored!=artifact or raw is None or not 0<len(raw)<=8*1024*1024 or len(raw)!=artifact['byte_length'] or digest(raw)!=artifact['version']['sha256']:raise Failure(409,'原模型完整账本缺失、超限或摘要不同，未重新推理补造。','version_conflict')
        try:ledger=json.loads(raw)
        except (ValueError,UnicodeError):raise Failure(409,'原模型账本不是有效JSON。','version_conflict') from None
        original_refs=[v for v in value['source_versions'] if v!=artifact['version']]
        if not isinstance(ledger,dict) or set(ledger)!={'input','features','analysis','source_versions'} or ledger['input']!=value['payload'] or ledger['analysis']!=value['analysis'] or ledger['source_versions']!=original_refs:raise Failure(409,'原模型账本与固定输入、结果或版本不同。','version_conflict')
        features=ledger['features']
        if not isinstance(features,dict) or set(features)!={'request','receipt'}:raise Failure(409,'缺少原模型实际请求/响应。','version_conflict')
        if current:
            lib=self.meanings if kind=='meaning' else self.emotions;ctx=lib.prepare(db,actor,w,value['payload'],False,False);request=features['request']
            if not isinstance(request,dict) or set(request)!={'assets','source'} or request['source']!=ctx['source']:raise Failure(409,'原模型不是同一完整公开原话。','version_conflict')
            if kind=='meaning':
                validate_meaning(features['receipt'],request)
                if self.meanings.analysis(ctx,features)!=value['analysis']:raise Failure(409,'语义账本不能复核出原候选。','version_conflict')
            else:
                validate_emotion(features['receipt'],request);expected=points(ctx['source'],features['receipt']);rows=value['analysis']['messages']
                if len(rows)!=len(expected) or value['analysis']['relative_scores']!=features['receipt']['units']:raise Failure(409,'情绪账本完整范围不同。','version_conflict')
                for row,item in zip(rows,expected):
                    if any(row.get(k)!=v for k,v in item.items()) or row['emotion']['label']!=item['decision']['label'] or row['emotion']['model_version']!=value['payload']['model_version'] or row['emotion']['review_required'] is not True:raise Failure(409,'情绪候选不能由原响应复核得到。','version_conflict')
        return ledger
    def parents(self,db,actor,w,p,current=True):
        ctx,conversation=self.meanings.context(db,actor,w,p['conversation_version'],current);m=self.meanings.read(db,actor,w,p['meaning_version']['id']);e=self.emotions.read(db,actor,w,p['emotion_version']['id'])
        if m['version']!=p['meaning_version'] or e['version']!=p['emotion_version']:raise Failure(409,'原模型结果摘要不同。','version_conflict')
        for value in [m,e]:
            parent,_=self.meanings.context(db,actor,w,value['payload']['conversation_version'],False)
            if any(parent[k]!=ctx[k] for k in ['connection_id','conversation_id','transcript_version']) or value['conversation_id']!=ctx['conversation_id'] or value['transcript_version']!=ctx['transcript_version']:raise Failure(409,'语义、情绪与原会话不是同实例/会话/完整原话，不能拼接。','version_conflict')
            if current and value['applicability']=='historical':raise Failure(409,'原模型或策略不是当前版本。','version_conflict')
        messages=[{k:v[k] for k in ['id','text','sender','visibility']} for v in conversation['messages']];latest=next((v for v in reversed(conversation['messages']) if v['sender']=='consumer' and v['visibility']=='public'),None)
        if latest is None:raise Failure(422,'没有顾客公开原话。')
        if m['analysis']['latest_message_id']!=latest['id'] or e['analysis']['latest_message_id']!=latest['id']:raise Failure(409,'语义与情绪不是同一最新顾客公开消息。','version_conflict')
        self.ledger(db,actor,w,m,'meaning',current);self.ledger(db,actor,w,e,'emotion',current);return dict(context=ctx,conversation=conversation,messages=messages,latest=latest,meaning=m,emotion=e,state=public_fields(projection(ctx)))
    def history(self,db,actor,w,ref,ctx):
        """Declared event data is not a native execution receipt or consumer outcome."""
        if ref is None:return dict(version=None,state='unknown',commands=None,records=[],scope='no_trusted_handoff_history_supplied',real_consumer_history_verified=False)
        value=self.object(db,actor,w,ref,'dataset');s=value['snapshot'];required={'connection_id','conversation_id','event_id','event_kind','occurred_at'}
        if s['kind']!='event' or s.get('created_for')!='analytics' or s['state'] not in ['ready','partial'] or not required<={f['id'] for f in s['fields']}:raise Failure(422,'历史需明确事件快照及connection_id/conversation_id/event_id/event_kind/occurred_at五列；不推断映射。')
        if len(value['records'])>1000:raise Failure(413,'完整历史超过1000条，未取前缀。')
        rows=[];unknown=[];outside=0;seen={};cutoff=stamp(ctx['created_at'])
        for row in value['records']:
            cells={v['field_id']:v['cell'] for v in row['cells']};get=lambda k:cells[k]['value'] if k in cells and cells[k]['state']=='known' and isinstance(cells[k].get('value'),str) else None
            connection,conversation=get('connection_id'),get('conversation_id')
            if connection is None or conversation is None:unknown.append(row['record_id']);continue
            if connection!=ctx['connection_id'] or conversation!=ctx['conversation_id']:outside+=1;continue
            event,command,at=get('event_id'),get('event_kind'),get('occurred_at')
            if not event or command is None or at is None:unknown.append(row['record_id']);continue
            if command not in ['request_handoff','accept_handoff','resolved','failed','unknown']:raise Failure(422,'历史事件种类未经明确声明，未将关闭或购买当转接成功。')
            if stamp(at)>cutoff:raise Failure(422,'历史包含固定上下文之后的事件，未用未来记录。')
            item=dict(event_id=event,command=command,occurred_at=at)
            if event in seen:
                if seen[event]!=item:raise Failure(409,'同一历史事件有冲突内容，未自动选取。','version_conflict')
                continue
            seen[event]=item;rows.append(dict(item,source_record_id=row['record_id']))
        return dict(version=ref,state='partial' if unknown else 'known_in_declared_scope',commands=[r['command'] for r in rows],records=rows,unknown_source_record_ids=unknown,outside_declared_conversation=outside,as_of=ctx['created_at'],scope='explicit_event_snapshot_for_same_connection_conversation;declared_not_execution_receipt',real_consumer_history_verified=False)
    def save_policy(self,db,actor,w,identifier,p):
        authority=self.guard(db,actor,w,True);self.contracts.definition('common.schema.json','Id',identifier);keys={'expected_version','name','active','conversation_version','meaning_version','emotion_version','history_snapshot','confirmed_local_processing','confirmed_history_scope'}
        if not isinstance(p,dict) or set(p)!=keys or type(p['active']) is not bool or p['confirmed_local_processing'] is not True or p['confirmed_history_scope'] is not True or not isinstance(p['name'],str) or not 1<=len(p['name'].strip())<=200:raise Failure(422,'需完整固定原话/两类模型结果、明确历史范围和本机候选用途。')
        if p['expected_version'] is not None:self.contracts.definition('common.schema.json','VersionRef',p['expected_version'])
        for key in ['conversation_version','meaning_version','emotion_version']:self.contracts.definition('common.schema.json','VersionRef',p[key])
        if p['history_snapshot'] is not None:self.contracts.definition('common.schema.json','VersionRef',p['history_snapshot'])
        old=self.head(db,w,identifier)
        if old!=p['expected_version']:raise Failure(409,'复杂问题策略已有新版本，原输入保留。','version_conflict')
        if old:self.policy(db,actor,w,old,False)
        ctx=self.parents(db,actor,w,p);history=self.history(db,actor,w,p['history_snapshot'],ctx['context']);row=db.execute('SELECT value FROM settings WHERE key=?',('complex_issue_model:'+w,)).fetchone()
        if not row:raise Failure(503,'组合判断实现尚未登记，未冒充神经推理。','capability_unverified')
        model=json.loads(row[0]);self.model(db,actor,w,model)
        if db.execute("SELECT count(*) FROM objects WHERE workspace=? AND kind='support_complex_issue_policy'",(w,)).fetchone()[0]>=2000:raise Failure(413,'每空间最多2000份策略版本。')
        refs=[p[k] for k in ['conversation_version','meaning_version','emotion_version']]+[model,authority['authority_version']]+([p['history_snapshot']] if p['history_snapshot'] else []);value=self.store.put(db,w,'support_complex_issue_policy',dict(policy_id=identifier,definition={k:v for k,v in p.items() if k!='expected_version'},model_version=model,history=history,engine=definition(),source_versions=unique(refs),created_at=now(),created_by=actor,evaluation_only=True),revision=old['revision']+1 if old else 1);db.execute('INSERT OR REPLACE INTO complex_issue_heads VALUES(?,?,?)',(w,identifier,encode(value['version'])));return value
    def prepare(self,db,actor,w,p,current=True):
        self.contracts.input('detectComplexIssue',p)
        if p.get('calculation_mode','business')!='evaluation' or p.get('purpose','customer_service')!='analytics':raise Failure(403,'复杂问题识别仅明确本机evaluation/analytics，未授予真实客服或自动转接。','policy_unconfirmed')
        authority=self.guard(db,actor,w);policy=self.policy(db,actor,w,p['policy_version'],current);d=policy['definition']
        if any(d[k]!=p[k] for k in ['conversation_version','meaning_version','emotion_version']):raise Failure(409,'原四项输入与已保存策略的固定版本不同。','version_conflict')
        ctx=self.parents(db,actor,w,p,current);history=self.history(db,actor,w,d['history_snapshot'],ctx['context'])
        if history!=policy['history']:raise Failure(409,'固定历史数据或上下文范围不同。','version_conflict')
        return dict(ctx,policy=policy,history=history,model=self.model(db,actor,w,policy['model_version'],current),refs=[p[k] for k in ['conversation_version','meaning_version','emotion_version','policy_version']]+[policy['model_version'],authority['authority_version']]+([d['history_snapshot']] if d['history_snapshot'] else []))
    def capacity(self,db,w):
        if db.execute("SELECT count(*) FROM jobs WHERE workspace=? AND json_extract(body,'$.operation_id')='detectComplexIssue' AND json_extract(body,'$.state') IN ('queued','running')",(w,)).fetchone()[0]>=5:raise Failure(409,'本空间最多5个活动复杂问题任务。','version_conflict')
    def submit(self,db,actor,w,p):self.guard(db,actor,w,True);ctx=self.prepare(db,actor,w,p);self.capacity(db,w);return self.store.new_job(db,actor,w,'detectComplexIssue',p,ctx['refs'])
    def calculate(self,ctx,check):
        check();analysis=assess(ctx['messages'],ctx['meaning']['analysis']['frames'],ctx['meaning']['analysis']['relations'],ctx['emotion']['public_data']['emotion']['label'],ctx['history']['commands']);analysis['history']=ctx['history'];analysis['lifecycle']=ctx['state'];analysis['upstream_model_versions']=dict(meaning=ctx['meaning']['payload']['model_version'],emotion=ctx['emotion']['payload']['model_version'])
        if ctx['history']['state']=='partial':analysis['factors']['history'].update(state='partial',local_request_count_lower_bound=analysis['factors']['history']['local_request_count'],local_request_count=None);analysis['reasons'].append('固定历史含无法关联或时间未知的记录，只保留已知下界，未把缺失当零。')
        if ctx['state']['ownership']!='assistant' or ctx['state']['lifecycle']=='closed':analysis['reasons'].append('固定会话已由人工处理或已关闭；保留识别线索，不据此再次转接。');analysis['label']='review_existing_human_or_closed_case'
        check();return analysis
    def publish(self,db,actor,w,p,prepared):
        self.guard(db,actor,w,True);ctx=self.prepare(db,actor,w,p)
        if prepared!=self.calculate(ctx,lambda:None):raise Failure(409,'判定期间固定依据或输出不同。','version_conflict')
        if db.execute("SELECT count(*) FROM objects WHERE workspace=? AND kind='support_complex_issue_result'",(w,)).fetchone()[0]>=2000:raise Failure(413,'每空间最多2000份复杂问题结果。')
        latest=ctx['latest'];evidence=[dict(source=latest['source'],field='payload.text',position=x['position']) for x in prepared['literal_signals']]
        if not evidence:evidence=[dict(source=latest['source'],field='payload.text',position=dict(start=0,end=len(latest['text'].encode('utf-16-le'))//2,offset_unit='utf16_code_unit'))]
        classification=dict(label=prepared['label'],confidence=dict(state='unknown',value=None,reason='规则及上游模型候选的组合未经业务概率校准。'),evidence=evidence,model_version=ctx['model']['version'],review_required=True);provenance=self.support.provenance(db,w,ctx['context']);provenance.update(rule_version=p['policy_version'],model_version=ctx['model']['version']);provenance['gaps']+=[WARNING,'组合实现不新增神经推理，原语义/情绪候选与质量失败保持；声明历史不等于渠道执行回执。'];data=dict(recommendation=classification,reasons=prepared['reasons'],provenance=provenance);result=dict(requirement_id='REQ-053',operation_id='detectComplexIssue',data=data);self.contracts.definition('support.schemas.json','detectComplexIssueResult',result);ledger=self.service.artifact(db,w,encode(dict(input=p,analysis=prepared,source_versions=ctx['refs'],upstream_ledgers=dict(meaning=ctx['meaning']['artifact'],emotion=ctx['emotion']['artifact']))).encode(),'application/json',ctx['refs']);value=self.store.put(db,w,'support_complex_issue_result',dict(payload=p,result=result,analysis=prepared,artifact=ledger,conversation_id=ctx['context']['conversation_id'],transcript_version=ctx['context']['transcript_version'],source_versions=ctx['refs']+[ledger['version']],engine=definition(),created_at=now(),evaluation_only=True,actual_handoff=False));return result,value['version']
    def read(self,db,actor,w,identifier):
        value=self.store.object(db,w,identifier,'support_complex_issue_result')[0];self.object(db,actor,w,value['version'],'support_complex_issue_result');self.prepare(db,actor,w,value['payload'],False);self.contracts.definition('support.schemas.json','detectComplexIssueResult',value['result']);current=value['engine']==definition()
        try:self.prepare(db,actor,w,value['payload'],True)
        except Failure as error:
            if error.status not in [409,503]:raise
            current=False
        return dict(value,applicability='current' if current else 'historical',warning=WARNING)
    def guard_job(self,db,actor,w,job):
        row,current=self.store.job(db,w,job['id']);ctx=self.prepare(db,actor,w,json.loads(row['input']),False)
        if current['input_versions']!=ctx['refs']:raise Failure(409,'复杂问题任务固定版本不同。','version_conflict')
        if current['output_version']:
            value=self.read(db,actor,w,current['output_version']['id'])
            if value['version']!=current['output_version'] or value['result']!=json.loads(row['result']):raise Failure(409,'任务与原复杂问题结果不同。','version_conflict')
        return current
    def artifact_access(self,db,actor,w,artifact):
        for row in db.execute("SELECT id FROM objects WHERE workspace=? AND kind='support_complex_issue_result' AND json_extract(body,'$.artifact.version.id')=?",(w,artifact['version']['id'])).fetchall():self.read(db,actor,w,row[0])
