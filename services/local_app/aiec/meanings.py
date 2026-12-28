"""Join real intent/entity versions and derive source-bound semantic candidates."""
from pathlib import Path
import json
from .store import Failure,digest,encode,now
from .intent_classifications import IntentClassifications,definition as intent_definition
from .entity_extractions import definition as entity_definition
from .meaning_features import LOCK,VERSIONS,CUTOFF,WARNING,validate,references,accepted
from .meaning_spec import plan,FRAMES

def definition():
    return dict(method='fixed_NLI_semantic_relations_v1',lock=LOCK,versions=VERSIONS,cutoff=CUTOFF,performance_optimized=False,training=False,source_sha256={n:digest(Path(__file__).with_name(n).read_bytes()) for n in ['meanings.py','meaning_spec.py','meaning_features.py','meaning_infer.py','meaning_transport.py','intent-model-lock.json','intent_transport.py','intent_classifications.py','entity_extractions.py']})

class Meanings:
    def __init__(self,store,contracts,support=None):
        self.store,self.contracts=store,contracts;self.intents=IntentClassifications(store,contracts,support);self.entities=self.intents.contexts;self.support=self.intents.support;self.service=self.support.service
    def guard(self,db,actor,w,write=False):return self.intents.guard(db,actor,w,write)
    def object(self,db,actor,w,ref,kind):return self.intents.object(db,actor,w,ref,kind)
    def initialize(self,enabled=None):
        self.intents.initialize()
        with self.store.transaction() as db:
            if enabled is not None:db.execute("INSERT OR REPLACE INTO settings VALUES('meaning_runtime',?)",(encode(dict(enabled=enabled)),))
            if enabled:
                for w in self.store.context(db)['workspaces']:
                    key='meaning_model:'+w['id'];row=db.execute('SELECT value FROM settings WHERE key=?',(key,)).fetchone();old=self.store.object(db,w['id'],json.loads(row[0])['id'],'support_meaning_model')[0] if row else None
                    if not old or old['definition']!=definition():
                        v=self.store.put(db,w['id'],'support_meaning_model',dict(definition=definition(),created_at=now(),evaluation_only=True));db.execute('INSERT OR REPLACE INTO settings VALUES(?,?)',(key,encode(v['version'])))
    def model(self,db,actor,w,ref,current=True,runtime=True):
        v=self.object(db,actor,w,ref,'support_meaning_model')
        if self.store.origin(db,w,ref['id'])!='first_party':raise Failure(403,'语义模型来源已撤回。','policy_unconfirmed')
        if current:
            row=db.execute('SELECT value FROM settings WHERE key=?',('meaning_model:'+w,)).fetchone()
            if not row or json.loads(row[0])!=ref or v['definition']!=definition():raise Failure(409,'语义模型已变化，未自动换据。','version_conflict')
        if runtime:
            state=db.execute("SELECT value FROM settings WHERE key='meaning_runtime'").fetchone()
            if not state or not json.loads(state[0])['enabled']:raise Failure(503,'本机语义模型未配置，未用规则输出冒充模型推理。','capability_unverified')
        return v
    def context(self,db,actor,w,ref,current):
        ctx=self.object(db,actor,w,ref,'support_context');conversation,actual=self.support.read(db,actor,w,ctx['conversation_id'],ref['id'])
        if actual['version']!=ref:raise Failure(409,'原会话上下文摘要不同。','version_conflict')
        head=db.execute('SELECT ref FROM support_heads WHERE workspace=? AND connection=? AND conversation=?',(w,ctx['connection_id'],ctx['conversation_id'])).fetchone()
        if current and (not head or json.loads(head[0])!=ref):raise Failure(409,'原上下文已有新版本，未自动替换。','version_conflict')
        return ctx,conversation
    def parents(self,db,actor,w,p,ctx,current):
        intent=self.object(db,actor,w,p['intent_version'],'support_intent_classification');entity=self.object(db,actor,w,p['entity_version'],'entity_extraction_result')
        i=self.intents.prepare(db,actor,w,intent['payload'],False,False);e=self.entities.prepare(db,actor,w,entity['payload'],False,False)
        # State-only versions can differ; immutable transcript, connection and conversation must be identical.
        for parent in [i['context'],e['context']]:
            if any(parent[k]!=ctx[k] for k in ['connection_id','conversation_id','transcript_version']):raise Failure(409,'意图、实体与当前会话不是同一固定原话版本，不能拼接。','version_conflict')
        if current:
            self.intents.model(db,actor,w,intent['payload']['model_version'],True,False);self.intents.policy(db,actor,w,intent['payload']['evaluation_policy_version'],True,True)
            self.entities.model(db,actor,w,entity['payload']['model_version'],True,False);self.entities.policy(db,actor,w,entity['payload']['evaluation_policy_version'],True,True)
            if i['model']['definition']!=intent_definition() or e['model']['definition']!=entity_definition():raise Failure(409,'上游模型实现已变化，未把旧结果当当前。','version_conflict')
        return intent,entity,i
    def prepare(self,db,actor,w,p,current=True,runtime=True):
        self.contracts.input('resolveConversationMeaning',p)
        if p.get('calculation_mode')!='evaluation' or p.get('purpose')!='analytics':raise Failure(403,'语义解析仅显式本机evaluation/analytics，未授予真实客服用途。','policy_unconfirmed')
        authority=self.guard(db,actor,w);model=self.model(db,actor,w,p['model_version'],current,runtime);ctx,conversation=self.context(db,actor,w,p['conversation_version'],current);intent,entity,i=self.parents(db,actor,w,p,ctx,current)
        messages=[m for m in conversation['messages'] if m['visibility']=='public'];latest=next((m for m in reversed(messages) if m['sender']=='consumer'),None)
        if not latest:raise Failure(422,'没有顾客公开原话，未用坐席或私有备注替代。')
        if len(messages)>100 or sum(len(m['text'].encode()) for m in messages)>65536:raise Failure(413,'最多100条完整公开消息/64KiB，未静默截断。')
        if len(entity['analysis']['items'])>32:raise Failure(413,'本机最多32个实体候选，未截取或丢弃已有候选。')
        by_id={m['id']:m for m in messages};items=[]
        for raw in entity['analysis']['items']:
            m=by_id.get(raw['message_id']);pos=raw['position']
            if not m or pos.get('offset_unit')!='utf16_code_unit' or type(pos['start']) is not int or type(pos['end']) is not int or not 0<=pos['start']<pos['end']<=len(m['text'].encode('utf-16-le'))//2:raise Failure(409,'实体引用位置无效。','version_conflict')
            try:quote=m['text'].encode('utf-16-le')[pos['start']*2:pos['end']*2].decode('utf-16-le')
            except UnicodeError:raise Failure(409,'实体引用切断Unicode原话。','version_conflict') from None
            if quote!=raw['text']:raise Failure(409,'实体引用不等于原话。','version_conflict')
            items.append(dict(message_id=m['id'],kind=raw['kind'],text=quote,position=pos,role=m['sender']))
        refs=references(latest['text']);before={m['id'] for m in messages[:next(i for i,m in enumerate(messages) if m['id']==latest['id'])]};prior=[v for v in items if v['message_id'] in before and v['kind'] in ['product','variant','brand']];antecedents=[]
        for item in prior:
            if not any((a['kind'],a['text'])==(item['kind'],item['text']) for a in antecedents):antecedents.append(dict(kind=item['kind'],text=item['text'],mentions=[v for v in prior if (v['kind'],v['text'])==(item['kind'],item['text'])]))
        source=dict(messages=[dict(id=m['id'],role=m['sender'],text=m['text']) for m in messages],latest_message_id=latest['id'],entities=items,antecedents=antecedents,references=refs,intent_candidates=intent['analysis']['labels'],history=i['source']['history'])
        if len(plan(source))>64:raise Failure(413,'完整指代候选关系超过64对，未静默选取或强配指代。')
        return dict(source=source,context=ctx,conversation=conversation,latest=latest,messages=messages,intent=intent,entity=entity,model=model,refs=[p[k] for k in ['conversation_version','intent_version','entity_version','model_version']]+[authority['authority_version']],excluded_messages=[dict(id=m['id'],visibility=m['visibility'],reason='non_public_not_sent_to_model') for m in conversation['messages'] if m['visibility']!='public'])
    def capacity(self,db,w):
        if db.execute("SELECT count(*) FROM jobs WHERE workspace=? AND json_extract(body,'$.operation_id')='resolveConversationMeaning' AND json_extract(body,'$.state') IN ('queued','running')",(w,)).fetchone()[0]>=5:raise Failure(409,'当前空间已有5个语义解析任务。','version_conflict')
    def submit(self,db,actor,w,p):self.guard(db,actor,w,True);self.capacity(db,w);ctx=self.prepare(db,actor,w,p);return self.store.new_job(db,actor,w,'resolveConversationMeaning',p,ctx['refs'])
    def calculate(self,ctx,encoder,check):return encoder.run(ctx['source'],check)
    def analysis(self,ctx,prepared):
        s=ctx['source'];units=prepared['receipt']['units'];conditions=[];unresolved=['商品事实、价格承诺、真实消费者身份及历史行为未经核验。'];relations=[];frames=[]
        for u in units:
            rel=u['relation'];yes=accepted(u)
            if rel['kind']=='frame':frames.append(dict(kind=rel['label'],candidate=yes))
            elif rel['kind']=='condition':
                item=s['entities'][rel['entity_index']];relations.append(dict(kind='condition',candidate=yes,entity=item))
                if yes:conditions.append('原话条件候选（'+item['kind']+'，未核验）：'+item['text'])
                else:unresolved.append('实体条件尚未确认：'+item['text'][:120])
        for i,ref in enumerate(s['references']):
            matches=[s['antecedents'][u['relation']['antecedent_index']] for u in units if u['relation']['kind']=='reference' and u['relation']['reference_index']==i and accepted(u)]
            relation=dict(kind='reference',expression=ref,candidates=matches,state='candidate' if len(matches)==1 else 'ambiguous' if matches else 'unknown');relations.append(relation)
            if len(matches)==1:conditions.append('指代候选（未确认）：'+ref['text']+' → '+matches[0]['text'])
            else:unresolved.append('指代表达'+ref['text']+'：'+('多个候选，未强行选择。' if matches else '没有唯一可用先行词。'))
        if any(f['kind']=='ellipsis' and f['candidate'] for f in frames):unresolved.append('模型识别到省略候选；缺失条件需追问，未补造。')
        if any(f['kind']=='changed_constraint' and f['candidate'] for f in frames):unresolved.append('模型识别到条件变更候选；旧条件未自动覆盖或视为有效。')
        return dict(conditions=list(dict.fromkeys(conditions)),unresolved_slots=list(dict.fromkeys(unresolved)),frames=frames,relations=relations,latest_message_id=ctx['latest']['id'],latest_quote=ctx['latest']['text'],intent_candidates=s['intent_candidates'],history=s['history'],relative_scores=units,excluded_messages=ctx['excluded_messages'],review_required=True,verified_facts=False,model_quality='optimization_deferred_by_user',warning=WARNING)
    def publish(self,db,actor,w,p,prepared):
        ctx=self.prepare(db,actor,w,p);request=prepared.get('request')
        if not isinstance(request,dict) or set(request)!={'assets','source'} or request['source']!=ctx['source']:raise Failure(502,'语义模型输入与固定上下文及上游结果不同。','internal_error')
        validate(prepared['receipt'],request);analysis=self.analysis(ctx,prepared)
        if db.execute("SELECT count(*) FROM objects WHERE workspace=? AND kind='support_meaning_result'",(w,)).fetchone()[0]>=2000:raise Failure(413,'每空间最多2000份语义结果，原历史保留。')
        evidence=[dict(source=m['source'],field='payload.text',position=dict(start=0,end=len(m['text'].encode('utf-16-le'))//2,offset_unit='utf16_code_unit')) for m in ctx['messages']];provenance=self.support.provenance(db,w,ctx['context']);provenance['model_version']=p['model_version'];provenance['gaps']+=[WARNING,'语义条件及指代为候选，未自动生成或发送回复。']
        ledger=self.service.artifact(db,w,encode(dict(input=p,features=prepared,analysis=analysis,source_versions=ctx['refs'])).encode(),'application/json',ctx['refs']);v=self.store.put(db,w,'support_meaning_result',dict(payload=p,analysis=analysis,public_data=dict(resolved_conditions=analysis['conditions'],unresolved_slots=analysis['unresolved_slots'],evidence=evidence,provenance=provenance),artifact=ledger,conversation_id=ctx['context']['conversation_id'],transcript_version=ctx['context']['transcript_version'],source_versions=ctx['refs']+[ledger['version']],created_at=now(),evaluation_only=True));result=self.public(v);self.contracts.definition('support.schemas.json','resolveConversationMeaningResult',result);return result,v['version']
    def public(self,v):return dict(requirement_id='REQ-045',operation_id='resolveConversationMeaning',data=v['public_data'])
    def read(self,db,actor,w,identifier):
        v,_=self.store.object(db,w,identifier,'support_meaning_result');self.object(db,actor,w,v['version'],'support_meaning_result');ctx=self.prepare(db,actor,w,v['payload'],False,False);head=db.execute('SELECT ref FROM support_heads WHERE workspace=? AND connection=? AND conversation=?',(w,ctx['context']['connection_id'],ctx['context']['conversation_id'])).fetchone();current=False
        if head:
            latest=self.store.object(db,w,json.loads(head[0])['id'],'support_context')[0]
            try:
                self.model(db,actor,w,v['payload']['model_version'],True,False);self.parents(db,actor,w,v['payload'],latest,True);current=True
            except Failure as error:
                if error.status!=409:raise
        return dict(v,result=self.public(v),applicability='same_transcript_current_models_policies' if current else 'historical',warning=WARNING)
    def consume(self,db,actor,w,ref,context_ref):
        v=self.read(db,actor,w,ref['id']);ctx,_=self.context(db,actor,w,context_ref,True)
        if v['version']!=ref or v['applicability']=='historical' or ctx['conversation_id']!=v['conversation_id'] or ctx['transcript_version']!=v['transcript_version']:raise Failure(409,'语义结果不适用于当前原话，保留原版本供历史核对。','version_conflict')
        return dict(meaning_version=v['version'],context_version=ctx['version'],conditions=v['analysis']['conditions'],unresolved_slots=v['analysis']['unresolved_slots'],review_required=True,verified_facts=False,automatic_reply_allowed=False)
    def guard_job(self,db,actor,w,job):
        row,current=self.store.job(db,w,job['id']);ctx=self.prepare(db,actor,w,json.loads(row['input']),False,False)
        if ctx['refs']!=current['input_versions']:raise Failure(409,'语义任务固定依据不同。','version_conflict')
        if current['output_version']:
            v=self.read(db,actor,w,current['output_version']['id'])
            if v['version']!=current['output_version'] or v['result']!=json.loads(row['result']):raise Failure(409,'语义任务与结果不同。','version_conflict')
        return current
    def artifact_access(self,db,actor,w,v):
        for row in db.execute("SELECT id FROM objects WHERE workspace=? AND kind='support_meaning_result' AND json_extract(body,'$.artifact.version.id')=?",(w,v['version']['id'])).fetchall():self.read(db,actor,w,row[0])
