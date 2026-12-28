"""Native NLP intent producer over source-bound public support conversations."""
from pathlib import Path
import json
from .store import Failure,digest,encode,now,uid
from .entity_extractions import EntityExtractions
from .intent_features import LOCK,VERSIONS,HYPOTHESES,CUTOFF,WARNING,HISTORY,validate,labels
def definition():
    return dict(method='fixed_multilingual_NLI_intent_v1',lock=LOCK,versions=VERSIONS,hypotheses=HYPOTHESES,entailment_cutoff=CUTOFF,performance_optimized=False,training=False,source_sha256={n:digest(Path(__file__).with_name(n).read_bytes()) for n in ['intent_classifications.py','intent_features.py','intent_spec.py','intent_transport.py','intent_infer.py','intent-model-lock.json','entity_extractions.py']})
class IntentClassifications:
    def __init__(self,store,contracts,support=None):
        self.store,self.contracts=store,contracts;self.contexts=EntityExtractions(store,contracts,support);self.support=self.contexts.support;self.service=self.support.service
    def guard(self,db,actor,w,write=False):return self.contexts.guard(db,actor,w,write)
    def object(self,db,actor,w,ref,kind):return self.contexts.object(db,actor,w,ref,kind)
    def initialize(self,enabled=None):
        self.contexts.initialize()
        with self.store.transaction() as db:
            db.execute('CREATE TABLE IF NOT EXISTS intent_classification_heads(workspace TEXT,id TEXT,ref TEXT NOT NULL,PRIMARY KEY(workspace,id))')
            if enabled is not None:db.execute("INSERT OR REPLACE INTO settings VALUES('intent_runtime',?)",(encode(dict(enabled=enabled)),))
            if enabled:
                context=self.store.context(db)
                for w in context['workspaces']:
                    key='intent_model:'+w['id'];r=db.execute('SELECT value FROM settings WHERE key=?',(key,)).fetchone();old=self.store.object(db,w['id'],json.loads(r[0])['id'],'support_intent_model')[0] if r else None
                    if not old or old['definition']!=definition():
                        v=self.store.put(db,w['id'],'support_intent_model',dict(definition=definition(),created_at=now(),evaluation_only=True));db.execute('INSERT OR REPLACE INTO settings VALUES(?,?)',(key,encode(v['version'])))
                    if not db.execute('SELECT 1 FROM intent_classification_heads WHERE workspace=?',(w['id'],)).fetchone():self.save_policy(db,context['actor'],w['id'],uid(),dict(expected_version=None,name='本机NLP意图候选',active=True,confirmed_local_processing=True))
    def head(self,db,w,identifier):
        row=db.execute('SELECT ref FROM intent_classification_heads WHERE workspace=? AND id=?',(w,identifier)).fetchone();return json.loads(row[0]) if row else None
    def policy(self,db,actor,w,ref,current=True,runtime=True):
        v=self.object(db,actor,w,ref,'support_intent_policy')
        if self.store.origin(db,w,ref['id'])!='first_party':raise Failure(403,'意图策略来源已撤回。','policy_unconfirmed')
        if current and (self.head(db,w,v['policy_id'])!=ref or not v['definition']['active']):raise Failure(409,'意图策略已暂停或改版。','version_conflict')
        if runtime and v['engine']!=definition():raise Failure(409,'意图策略实现已变化，请保存新版本。','version_conflict')
        return v
    def save_policy(self,db,actor,w,identifier,p):
        authority=self.guard(db,actor,w,True);self.contracts.definition('common.schema.json','Id',identifier)
        if not isinstance(p,dict) or set(p)!={'expected_version','name','active','confirmed_local_processing'} or type(p['active']) is not bool or p['confirmed_local_processing'] is not True or not isinstance(p['name'],str) or not 1<=len(p['name'].strip())<=200:raise Failure(422,'需完整策略名称、启停与本机处理确认。')
        if p['expected_version'] is not None:self.contracts.definition('common.schema.json','VersionRef',p['expected_version'])
        old=self.head(db,w,identifier)
        if old!=p['expected_version']:raise Failure(409,'策略已有新版本，请重新载入。','version_conflict')
        if old:self.policy(db,actor,w,old,False,False)
        if not old and db.execute('SELECT count(*) FROM intent_classification_heads WHERE workspace=?',(w,)).fetchone()[0]>=100 or db.execute("SELECT count(*) FROM objects WHERE workspace=? AND kind='support_intent_policy'",(w,)).fetchone()[0]>=2000:raise Failure(413,'每空间最多100份策略/2000版本，旧历史未删除。')
        v=self.store.put(db,w,'support_intent_policy',dict(policy_id=identifier,definition={k:x for k,x in p.items() if k!='expected_version'},engine=definition(),source_versions=[authority['authority_version']],created_at=now(),created_by=actor,evaluation_only=True),revision=old['revision']+1 if old else 1);db.execute('INSERT OR REPLACE INTO intent_classification_heads VALUES(?,?,?)',(w,identifier,encode(v['version'])));return v
    def model(self,db,actor,w,ref,current=True,runtime=True):
        v=self.object(db,actor,w,ref,'support_intent_model')
        if self.store.origin(db,w,ref['id'])!='first_party':raise Failure(403,'意图模型来源已撤回。','policy_unconfirmed')
        if current:
            head=db.execute('SELECT value FROM settings WHERE key=?',('intent_model:'+w,)).fetchone()
            if not head or json.loads(head[0])!=ref:raise Failure(409,'意图模型已改变，未自动换据。','version_conflict')
        if runtime:
            state=db.execute("SELECT value FROM settings WHERE key='intent_runtime'").fetchone()
            if not state or not json.loads(state[0])['enabled']:raise Failure(503,'本机意图模型未配置，未用人工标签冒充。','capability_unverified')
            if v['definition']!=definition():raise Failure(409,'意图模型实现已变化，未自动替换原模型。','version_conflict')
        return v
    def prepare(self,db,actor,w,p,current=True,runtime=True):
        self.contracts.input('classifyIntent',p)
        if p.get('calculation_mode')!='evaluation' or p.get('purpose')!='analytics':raise Failure(403,'意图模型仅显式本机evaluation/analytics，未授予真实客服用途。','policy_unconfirmed')
        authority=self.guard(db,actor,w);model=self.model(db,actor,w,p['model_version'],current,runtime);policy=self.policy(db,actor,w,p['evaluation_policy_version'],current,runtime);ctx=self.object(db,actor,w,p['conversation_version'],'support_context');conversation,actual=self.support.read(db,actor,w,ctx['conversation_id'],ctx['version']['id'])
        if actual['version']!=p['conversation_version']:raise Failure(409,'上下文固定摘要不同。','version_conflict')
        head=db.execute('SELECT ref FROM support_heads WHERE workspace=? AND connection=? AND conversation=?',(w,ctx['connection_id'],ctx['conversation_id'])).fetchone()
        if current and (not head or json.loads(head[0])!=ctx['version']):raise Failure(409,'原话或上下文已有新版本，未自动替换。','version_conflict')
        messages=[m for m in conversation['messages'] if m['visibility']=='public'];latest=next((m for m in reversed(messages) if m['sender']=='consumer'),None)
        if not latest:raise Failure(422,'没有可识别的顾客公开原话，未用坐席回复或私有备注代替。')
        if len(messages)>100 or sum(len(m['text'].encode()) for m in messages)>65536:raise Failure(413,'完整公开上下文超过100条/64KiB，未静默截取。')
        if any(not m['text'] or '\0' in m['text'] or any(0xd800<=ord(c)<=0xdfff for c in m['text']) for m in messages):raise Failure(422,'原话含空内容或无效Unicode，未改写。')
        source=dict(messages=[dict(id=m['id'],role=m['sender'],text=m['text']) for m in messages],latest_message_id=latest['id'],history=HISTORY)
        return dict(source=source,latest=latest,messages=messages,context=ctx,conversation=conversation,policy=policy,model=model,refs=[p['conversation_version'],p['model_version'],p['evaluation_policy_version'],authority['authority_version']],excluded_messages=[dict(id=m['id'],visibility=m['visibility'],reason='non_public_not_sent_to_model') for m in conversation['messages'] if m['visibility']!='public'])
    def capacity(self,db,w):
        if db.execute("SELECT count(*) FROM jobs WHERE workspace=? AND json_extract(body,'$.operation_id')='classifyIntent' AND json_extract(body,'$.state') IN ('queued','running')",(w,)).fetchone()[0]>=5:raise Failure(409,'当前空间已有5个意图任务。','version_conflict')
    def submit(self,db,actor,w,p):self.guard(db,actor,w,True);self.capacity(db,w);v=self.prepare(db,actor,w,p);return self.store.new_job(db,actor,w,'classifyIntent',p,v['refs'])
    def calculate(self,ctx,encoder,check):return encoder.run(ctx['source'],check)
    def publish(self,db,actor,w,p,prepared):
        ctx=self.prepare(db,actor,w,p);request=prepared.get('request')
        if not isinstance(request,dict) or set(request)!={'assets','source'} or request['source']!=ctx['source']:raise Failure(502,'意图模型实际输入与原上下文不同。','internal_error')
        validate(prepared['receipt'],request);selected=labels(prepared['receipt']);latest=ctx['latest'];evidence=[dict(source=latest['source'],field='payload.text',position=dict(start=0,end=len(latest['text'].encode('utf-16-le'))//2,offset_unit='utf16_code_unit'))]
        confidence=dict(state='unknown',value=None,reason='固定NLI相对分未校准为业务概率；完整分数留在账本。')
        intents=[dict(label=label,confidence=confidence,evidence=evidence,model_version=p['model_version'],review_required=True) for label in selected];provenance=self.support.provenance(db,w,ctx['context']);provenance.update(rule_version=p['evaluation_policy_version'],model_version=p['model_version']);provenance['gaps']+=[WARNING,'没有获授权且与该消费者可靠关联的历史行为，保持未知。']
        analysis=dict(labels=selected,latest_message_id=latest['id'],latest_quote=latest['text'],history=HISTORY,relative_scores=prepared['receipt']['units'],excluded_messages=ctx['excluded_messages'],model_quality='optimization_deferred_by_user',review_required=True,warning=WARNING)
        if db.execute("SELECT count(*) FROM objects WHERE workspace=? AND kind='support_intent_classification'",(w,)).fetchone()[0]>=2000:raise Failure(413,'每空间最多2000份意图结果，历史未删除。')
        ledger=self.service.artifact(db,w,encode(dict(input=p,features=prepared,analysis=analysis,source_versions=ctx['refs'])).encode(),'application/json',ctx['refs'])
        v=self.store.put(db,w,'support_intent_classification',dict(payload=p,analysis=analysis,public_data=dict(intents=intents,provenance=provenance),artifact=ledger,conversation_id=ctx['context']['conversation_id'],transcript_version=ctx['context']['transcript_version'],source_versions=ctx['refs']+[ledger['version']],created_at=now(),evaluation_only=True));result=self.public(v);self.contracts.definition('support.schemas.json','classifyIntentResult',result);return result,v['version']
    def public(self,v):return dict(requirement_id='REQ-043',operation_id='classifyIntent',data=v['public_data'])
    def applicable(self,db,w,v,ctx):
        model=db.execute('SELECT value FROM settings WHERE key=?',('intent_model:'+w,)).fetchone();policy=self.store.object(db,w,v['payload']['evaluation_policy_version']['id'],'support_intent_policy',v['payload']['evaluation_policy_version'])[0]
        return bool(ctx['conversation_id']==v['conversation_id'] and ctx['transcript_version']==v['transcript_version'] and model and json.loads(model[0])==v['payload']['model_version'] and self.head(db,w,policy['policy_id'])==policy['version'] and policy['definition']['active'] and policy['engine']==definition() and self.store.object(db,w,v['payload']['model_version']['id'],'support_intent_model')[0]['definition']==definition())
    def read(self,db,actor,w,identifier):
        v,_=self.store.object(db,w,identifier,'support_intent_classification');self.object(db,actor,w,v['version'],'support_intent_classification');ctx=self.prepare(db,actor,w,v['payload'],False,False);head=db.execute('SELECT ref FROM support_heads WHERE workspace=? AND connection=? AND conversation=?',(w,ctx['context']['connection_id'],ctx['context']['conversation_id'])).fetchone();latest=self.store.object(db,w,json.loads(head[0])['id'],'support_context')[0] if head else ctx['context'];current=bool(head and self.applicable(db,w,v,latest));return dict(v,result=self.public(v),applicability='same_transcript_current_model_policy' if current else 'historical',warning=WARNING)
    def guard_job(self,db,actor,w,job):
        row,current=self.store.job(db,w,job['id']);ctx=self.prepare(db,actor,w,json.loads(row['input']),False,False)
        if ctx['refs']!=current['input_versions']:raise Failure(409,'意图任务与固定输入不同。','version_conflict')
        if current['output_version']:
            v=self.read(db,actor,w,current['output_version']['id'])
            if v['version']!=current['output_version'] or v['result']!=json.loads(row['result']):raise Failure(409,'意图任务与结果不同。','version_conflict')
        return current
    def artifact_access(self,db,actor,w,v):
        for row in db.execute("SELECT id FROM objects WHERE workspace=? AND kind='support_intent_classification' AND json_extract(body,'$.artifact.version.id')=?",(w,v['version']['id'])).fetchall():self.read(db,actor,w,row[0])
    def for_transition(self,db,actor,w,ref,previous,ids):
        v=self.object(db,actor,w,ref,'support_intent_classification');ctx=self.prepare(db,actor,w,v['payload'])
        if v['payload']['conversation_version']!=previous['version'] or v['conversation_id']!=previous['conversation_id'] or ctx['latest']['id'] not in ids:raise Failure(409,'模型分类不属于本次当前会话与最新顾客原话。','version_conflict')
        return dict(labels=v['analysis']['labels'],source='model_output',model_version=v['payload']['model_version'],classification_version=v['version'],trigger_message_ids=[ctx['latest']['id']],current=True,evidence=v['public_data']['intents'][0]['evidence'])
    def validate_state(self,db,actor,w,intent):
        if not intent or intent['source']!='model_output':return
        v=self.object(db,actor,w,intent['classification_version'],'support_intent_classification');self.model(db,actor,w,v['payload']['model_version'],False,False);self.policy(db,actor,w,v['payload']['evaluation_policy_version'],False,False)
        if intent['labels']!=v['analysis']['labels'] or intent['model_version']!=v['payload']['model_version'] or intent['trigger_message_ids']!=[v['analysis']['latest_message_id']] or intent['evidence']!=v['public_data']['intents'][0]['evidence']:raise Failure(409,'持久化意图与原模型输出不同。','version_conflict')
