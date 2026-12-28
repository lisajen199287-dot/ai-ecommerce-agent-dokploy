"""Original emotion producer: fixed NLI candidates combined with literal features."""
from pathlib import Path
import json
from .store import Failure,digest,encode,now,uid
from .entity_extractions import EntityExtractions
from .emotion_features import LOCK,VERSIONS,CUTOFF,HYPOTHESES,WARNING,validate,points
from .emotion_lexicon import TERMS,SOURCE

def definition():
    return dict(method='fixed_multilingual_NLI_and_literal_emotion_features_v1',lock=LOCK,versions=VERSIONS,hypotheses=HYPOTHESES,cutoff=CUTOFF,lexicon=dict(source=SOURCE,terms=TERMS,formal_business_dictionary=False),training=False,performance_optimized=False,source_sha256={n:digest(Path(__file__).with_name(n).read_bytes()) for n in ['emotions.py','emotion_spec.py','emotion_features.py','emotion_lexicon.py','emotion_infer.py','emotion_transport.py','intent-model-lock.json','intent_transport.py']})

def strategy(label):
    negative=label in ['angry','dissatisfied'];unknown=label in ['unknown','mixed']
    return dict(tone='concerned' if negative else 'unknown',detail='brief' if negative else 'default',emoji_allowed=False if negative or unknown else None,handoff_review_recommended=label=='angry',reason='先回应顾虑并核对原话与人工接续时机。' if negative else '情绪未知或混合，保持默认服务，不视为中性。' if unknown else '继续核对明确问题与真实商品/服务资料，不新增承诺。',review_required=True,automatic_reply=False,real_handoff=False)

class Emotions:
    def __init__(self,store,contracts,support=None):
        self.store,self.contracts=store,contracts;self.contexts=EntityExtractions(store,contracts,support);self.support=self.contexts.support;self.service=self.support.service
    def guard(self,db,actor,w,write=False):return self.contexts.guard(db,actor,w,write)
    def object(self,db,actor,w,ref,kind):return self.contexts.object(db,actor,w,ref,kind)
    def engine(self,kind):
        if kind=='detection':return definition()
        if kind=='trajectory':
            from .emotion_trajectories import definition as trajectory_definition
            return trajectory_definition()
        raise Failure(422,'情绪策略种类无效。')
    def initialize(self,enabled=None):
        self.contexts.initialize()
        with self.store.transaction() as db:
            db.execute('CREATE TABLE IF NOT EXISTS emotion_policy_heads(workspace TEXT,kind TEXT,id TEXT,ref TEXT NOT NULL,PRIMARY KEY(workspace,kind,id))')
            if enabled is not None:db.execute("INSERT OR REPLACE INTO settings VALUES('emotion_runtime',?)",(encode(dict(enabled=enabled)),))
            if enabled:
                context=self.store.context(db)
                for w in context['workspaces']:
                    key='emotion_model:'+w['id'];row=db.execute('SELECT value FROM settings WHERE key=?',(key,)).fetchone();old=self.store.object(db,w['id'],json.loads(row[0])['id'],'support_emotion_model')[0] if row else None
                    if not old or old['definition']!=definition():
                        v=self.store.put(db,w['id'],'support_emotion_model',dict(definition=definition(),created_at=now(),evaluation_only=True));db.execute('INSERT OR REPLACE INTO settings VALUES(?,?)',(key,encode(v['version'])))
                    if not db.execute("SELECT 1 FROM emotion_policy_heads WHERE workspace=? AND kind='detection'",(w['id'],)).fetchone():self.save_policy(db,context['actor'],w['id'],'detection',uid(),dict(expected_version=None,name='本机情绪候选',active=True,confirmed_local_processing=True))
    def head(self,db,w,kind,identifier):
        row=db.execute('SELECT ref FROM emotion_policy_heads WHERE workspace=? AND kind=? AND id=?',(w,kind,identifier)).fetchone();return json.loads(row[0]) if row else None
    def policy(self,db,actor,w,kind,ref,current=True,runtime=True):
        self.engine(kind);v=self.object(db,actor,w,ref,'support_emotion_'+kind+'_policy')
        if self.store.origin(db,w,ref['id'])!='first_party':raise Failure(403,'情绪策略来源已撤回。','policy_unconfirmed')
        if current and (self.head(db,w,kind,v['policy_id'])!=ref or not v['definition']['active']):raise Failure(409,'情绪策略已暂停或改版。','version_conflict')
        if runtime and v['engine']!=self.engine(kind):raise Failure(409,'情绪策略实现已变化，请核对后保存新版本。','version_conflict')
        return v
    def save_policy(self,db,actor,w,kind,identifier,p):
        authority=self.guard(db,actor,w,True);engine=self.engine(kind);self.contracts.definition('common.schema.json','Id',identifier)
        if not isinstance(p,dict) or set(p)!={'expected_version','name','active','confirmed_local_processing'} or type(p['active']) is not bool or p['confirmed_local_processing'] is not True or not isinstance(p['name'],str) or not 1<=len(p['name'].strip())<=200:raise Failure(422,'需完整策略名称、启停和本机处理确认。')
        if p['expected_version'] is not None:self.contracts.definition('common.schema.json','VersionRef',p['expected_version'])
        old=self.head(db,w,kind,identifier)
        if old!=p['expected_version']:raise Failure(409,'情绪策略已有新版本，请重新载入。','version_conflict')
        if old:self.policy(db,actor,w,kind,old,False,False)
        if not old and db.execute('SELECT count(*) FROM emotion_policy_heads WHERE workspace=? AND kind=?',(w,kind)).fetchone()[0]>=100 or db.execute("SELECT count(*) FROM objects WHERE workspace=? AND kind=?",(w,'support_emotion_'+kind+'_policy')).fetchone()[0]>=2000:raise Failure(413,'每类最多100份策略/2000版本，旧历史保留。')
        v=self.store.put(db,w,'support_emotion_'+kind+'_policy',dict(policy_id=identifier,policy_kind=kind,definition={k:v for k,v in p.items() if k!='expected_version'},engine=engine,source_versions=[authority['authority_version']],created_at=now(),created_by=actor,evaluation_only=True),revision=old['revision']+1 if old else 1);db.execute('INSERT OR REPLACE INTO emotion_policy_heads VALUES(?,?,?,?)',(w,kind,identifier,encode(v['version'])));return v
    def model(self,db,actor,w,ref,current=True,runtime=True):
        v=self.object(db,actor,w,ref,'support_emotion_model')
        if self.store.origin(db,w,ref['id'])!='first_party':raise Failure(403,'情绪模型来源已撤回。','policy_unconfirmed')
        if current:
            row=db.execute('SELECT value FROM settings WHERE key=?',('emotion_model:'+w,)).fetchone()
            if not row or json.loads(row[0])!=ref or v['definition']!=definition():raise Failure(409,'情绪模型已改变，原模型未自动替换。','version_conflict')
        if runtime:
            state=db.execute("SELECT value FROM settings WHERE key='emotion_runtime'").fetchone()
            if not state or not json.loads(state[0])['enabled']:raise Failure(503,'情绪模型未配置，词典命中未冒充模型结果。','capability_unverified')
        return v
    def context(self,db,actor,w,ref,current=True):
        ctx=self.object(db,actor,w,ref,'support_context');conversation,actual=self.support.read(db,actor,w,ctx['conversation_id'],ref['id'])
        if actual['version']!=ref:raise Failure(409,'情绪上下文摘要不同。','version_conflict')
        head=db.execute('SELECT ref FROM support_heads WHERE workspace=? AND connection=? AND conversation=?',(w,ctx['connection_id'],ctx['conversation_id'])).fetchone()
        if current and (not head or json.loads(head[0])!=ref):raise Failure(409,'会话原话或阶段已变化，请核对当前版本。','version_conflict')
        return ctx,conversation
    def prepare(self,db,actor,w,p,current=True,runtime=True):
        self.contracts.input('detectEmotion',p)
        if p.get('calculation_mode')!='evaluation' or p.get('purpose')!='analytics':raise Failure(403,'情绪检测仅显式本机evaluation/analytics，未授予真实客服用途。','policy_unconfirmed')
        authority=self.guard(db,actor,w);model=self.model(db,actor,w,p['model_version'],current,runtime);policy=self.policy(db,actor,w,'detection',p['evaluation_policy_version'],current,runtime);ctx,conversation=self.context(db,actor,w,p['conversation_version'],current);messages=[m for m in conversation['messages'] if m['visibility']=='public'];consumers=[m for m in messages if m['sender']=='consumer']
        if not consumers:raise Failure(422,'没有顾客公开原话，未用坐席回复或私有备注代替。')
        if len(messages)>100 or sum(len(m['text'].encode()) for m in messages)>65536:raise Failure(413,'最多100条完整公开消息/64KiB，未静默截取。')
        if any(not m['text'] or '\0' in m['text'] or any(0xd800<=ord(c)<=0xdfff for c in m['text']) for m in messages):raise Failure(422,'情绪原话包含空值或无效Unicode，未改写。')
        source=dict(messages=[dict(id=m['id'],role=m['sender'],text=m['text']) for m in messages]);return dict(source=source,context=ctx,conversation=conversation,messages=messages,consumers=consumers,model=model,policy=policy,refs=[p['conversation_version'],p['model_version'],p['evaluation_policy_version'],authority['authority_version']],excluded_messages=[dict(id=m['id'],visibility=m['visibility'],reason='non_public_not_sent_to_model') for m in conversation['messages'] if m['visibility']!='public'])
    def capacity(self,db,w):
        if db.execute("SELECT count(*) FROM jobs WHERE workspace=? AND json_extract(body,'$.operation_id')='detectEmotion' AND json_extract(body,'$.state') IN ('queued','running')",(w,)).fetchone()[0]>=5:raise Failure(409,'当前空间已有5个情绪检测任务。','version_conflict')
    def submit(self,db,actor,w,p):self.guard(db,actor,w,True);self.capacity(db,w);ctx=self.prepare(db,actor,w,p);return self.store.new_job(db,actor,w,'detectEmotion',p,ctx['refs'])
    def calculate(self,ctx,encoder,check):return encoder.run(ctx['source'],check)
    def publish(self,db,actor,w,p,prepared):
        ctx=self.prepare(db,actor,w,p);request=prepared.get('request')
        if not isinstance(request,dict) or set(request)!={'assets','source'} or request['source']!=ctx['source']:raise Failure(502,'情绪模型实际输入与固定原话不同。','internal_error')
        validate(prepared['receipt'],request);items=points(ctx['source'],prepared['receipt']);by_id={m['id']:m for m in ctx['consumers']};values=[]
        for item in items:
            m=by_id[item['message_id']];evidence=[dict(source=m['source'],field='payload.text',position=dict(start=0,end=len(m['text'].encode('utf-16-le'))//2,offset_unit='utf16_code_unit'))];at=dict(state='known',value=m['occurred_at']) if m['occurred_at'] else dict(state='unknown',value=None,reason='来源未提供完整发生时间，未用接收时间替代。');classification=dict(label=item['decision']['label'],confidence=dict(state='unknown',value=None,reason='NLI相对分与词典特征未经业务概率校准。'),evidence=evidence,model_version=p['model_version'],review_required=True);values.append(dict(item,emotion=classification,at=at,strategy=strategy(classification['label'])))
        if db.execute("SELECT count(*) FROM objects WHERE workspace=? AND kind='support_emotion_result'",(w,)).fetchone()[0]>=2000:raise Failure(413,'每空间最多2000份情绪结果，历史保留。')
        provenance=self.support.provenance(db,w,ctx['context']);provenance.update(rule_version=p['evaluation_policy_version'],model_version=p['model_version']);provenance['gaps']+=[WARNING,'逐条模型仅使用该顾客消息及之前的完整公开上下文，不使用未来消息；身份关联历史未知。'];analysis=dict(messages=values,latest_message_id=ctx['consumers'][-1]['id'],relative_scores=prepared['receipt']['units'],excluded_messages=ctx['excluded_messages'],warning=WARNING,review_required=True,verified_emotional_state=False,model_quality='optimization_deferred_by_user');ledger=self.service.artifact(db,w,encode(dict(input=p,features=prepared,analysis=analysis,source_versions=ctx['refs'])).encode(),'application/json',ctx['refs']);v=self.store.put(db,w,'support_emotion_result',dict(payload=p,analysis=analysis,public_data=dict(emotion=values[-1]['emotion'],provenance=provenance),artifact=ledger,conversation_id=ctx['context']['conversation_id'],transcript_version=ctx['context']['transcript_version'],source_versions=ctx['refs']+[ledger['version']],created_at=now(),evaluation_only=True));result=self.public(v);self.contracts.definition('support.schemas.json','detectEmotionResult',result);return result,v['version']
    def public(self,v):return dict(requirement_id='REQ-046',operation_id='detectEmotion',data=v['public_data'])
    def current_parents(self,db,actor,w,v):
        self.model(db,actor,w,v['payload']['model_version'],True,False);self.policy(db,actor,w,'detection',v['payload']['evaluation_policy_version'],True,True)
    def read(self,db,actor,w,identifier):
        v,_=self.store.object(db,w,identifier,'support_emotion_result');self.object(db,actor,w,v['version'],'support_emotion_result');ctx=self.prepare(db,actor,w,v['payload'],False,False);head=db.execute('SELECT ref FROM support_heads WHERE workspace=? AND connection=? AND conversation=?',(w,ctx['context']['connection_id'],ctx['context']['conversation_id'])).fetchone();current=False
        if head:
            latest=self.store.object(db,w,json.loads(head[0])['id'],'support_context')[0]
            try:self.current_parents(db,actor,w,v);current=latest['transcript_version']==v['transcript_version']
            except Failure as error:
                if error.status!=409:raise
        return dict(v,result=self.public(v),applicability='same_transcript_current_model_policy' if current else 'historical',warning=WARNING)
    def consume(self,db,actor,w,ref,context_ref):
        v=self.read(db,actor,w,ref['id']);ctx,_=self.context(db,actor,w,context_ref,True)
        if v['version']!=ref or v['applicability']=='historical' or ctx['conversation_id']!=v['conversation_id'] or ctx['transcript_version']!=v['transcript_version']:raise Failure(409,'情绪结果不适用于当前原话。','version_conflict')
        latest=v['analysis']['messages'][-1];return dict(emotion_version=ref,context_version=ctx['version'],emotion=latest['emotion'],strategy=latest['strategy'],evaluation_only=True)
    def guard_job(self,db,actor,w,job):
        row,current=self.store.job(db,w,job['id']);ctx=self.prepare(db,actor,w,json.loads(row['input']),False,False)
        if ctx['refs']!=current['input_versions']:raise Failure(409,'情绪任务固定依据不同。','version_conflict')
        if current['output_version']:
            v=self.read(db,actor,w,current['output_version']['id'])
            if v['version']!=current['output_version'] or v['result']!=json.loads(row['result']):raise Failure(409,'情绪任务与结果不同。','version_conflict')
        return current
    def artifact_access(self,db,actor,w,v):
        for row in db.execute("SELECT id FROM objects WHERE workspace=? AND kind='support_emotion_result' AND json_extract(body,'$.artifact.version.id')=?",(w,v['version']['id'])).fetchall():self.read(db,actor,w,row[0])
