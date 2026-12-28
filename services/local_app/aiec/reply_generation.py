"""Versioned synthetic-persona association and actual fixed-model draft production."""
from pathlib import Path
import json
from .store import Failure,digest,encode,now,uid
from .quick_replies import QuickReplies
from .emotion_trajectories import EmotionTrajectories
from .selling_points import LOCK,VERSIONS
from .text_transport import validate_receipt
from .reply_generation_spec import PROMPT,WARNING,EMOJI,parse,parse_content
from . import support_state

def definition():
    return dict(method='fixed_qwen3_personalized_support_draft_v2',response_protocol='text_emoji_content_v2',knowledge_reference_source='fixed_input_versions',lock=LOCK,runtime_versions=VERSIONS,prompt=PROMPT,decoding=dict(device='cpu',threads=8,do_sample=False,max_input_tokens=4096,max_new_tokens=512,enable_thinking=False),source_sha256={n:digest(Path(__file__).with_name(n).read_bytes()) for n in ['reply_generation.py','reply_generation_spec.py','text_transport.py','text_infer.py']},performance_optimized=False,training=False)

class ReplyGeneration:
    def __init__(self,store,contracts,support=None):
        self.store,self.contracts=store,contracts;self.quick=QuickReplies(store,contracts,support);self.meanings=self.quick.meanings;self.support=self.quick.support;self.service=self.quick.service;self.trajectories=EmotionTrajectories(store,contracts,self.support);self.emotions=self.trajectories.detector
    def guard(self,db,actor,w,write=False):return self.meanings.guard(db,actor,w,write)
    def object(self,db,actor,w,ref,kind):
        if kind!='dataset':return self.meanings.object(db,actor,w,ref,kind)
        self.guard(db,actor,w);self.contracts.definition('common.schema.json','VersionRef',ref);v,_=self.store.object(db,w,ref['id'],'dataset',ref)
        # Original dataset producers append their self version to snapshot after hashing.
        snapshot={k:x for k,x in v['snapshot'].items() if k!='version'};body={k:x for k,x in v.items() if k!='version'};body['snapshot']=snapshot
        if v['snapshot'].get('version')!=ref or digest(body)!=ref['sha256']:raise Failure(409,'画像数据集固定内容摘要不同。','version_conflict')
        self.quick.products.lineage(db,w,[ref]);self.support.lineage(db,actor,w,[ref,*snapshot['input_versions'],snapshot['mapping_version'],snapshot['quality_artifact']['version']]);return v

    def initialize(self,enabled=None):
        with self.store.connection() as db:
            db.execute('CREATE TABLE IF NOT EXISTS reply_generation_heads(workspace TEXT,kind TEXT,id TEXT,ref TEXT NOT NULL,PRIMARY KEY(workspace,kind,id))')
        if enabled:
            with self.store.transaction() as db:
                for space in self.store.context(db)['workspaces']:
                    w=space['id'];key='reply_generation_model:'+w;r=db.execute('SELECT value FROM settings WHERE key=?',(key,)).fetchone();old=self.store.object(db,w,json.loads(r[0])['id'],'support_reply_generation_model')[0] if r else None
                    if not old or old['definition']!=definition():
                        model=self.store.put(db,w,'support_reply_generation_model',dict(definition=definition(),created_at=now(),evaluation_only=True));db.execute('INSERT OR REPLACE INTO settings VALUES(?,?)',(key,encode(model['version'])))
    def head(self,db,w,kind,identifier):
        r=db.execute('SELECT ref FROM reply_generation_heads WHERE workspace=? AND kind=? AND id=?',(w,kind,identifier)).fetchone();return json.loads(r[0]) if r else None
    def model(self,db,actor,w,ref,current=True,runtime=True):
        v=self.object(db,actor,w,ref,'support_reply_generation_model')
        if self.store.origin(db,w,ref['id'])!='first_party':raise Failure(403,'生成模型来源已撤回。','policy_unconfirmed')
        if current:
            r=db.execute('SELECT value FROM settings WHERE key=?',('reply_generation_model:'+w,)).fetchone()
            if not r or json.loads(r[0])!=ref or v['definition']!=definition():raise Failure(409,'回复生成模型已改变，未自动替换。','version_conflict')
        if runtime:
            r=db.execute("SELECT value FROM settings WHERE key='text_runtime'").fetchone()
            if not r or not json.loads(r[0])['enabled']:raise Failure(503,'固定文本模型未配置，未使用模板冒充生成。','capability_unverified')
        return v
    def profile(self,db,actor,w,ref,record_id,fields):
        v=self.object(db,actor,w,ref,'dataset');s=v['snapshot']
        if s['kind']!='profile' or s['base_kind']!='consumer' or s['state']=='quarantined' or s.get('created_for')!='analytics' or s.get('evaluation_only') is not True:raise Failure(422,'须引用原004生产的本机分析画像，不能用上传记录冒充。')
        producer=db.execute("SELECT body FROM jobs WHERE workspace=? AND json_extract(body,'$.operation_id')='refreshProfiles' AND json_extract(body,'$.output_version.id')=?",(w,ref['id'])).fetchone()
        if not producer or json.loads(producer[0])['state']!='succeeded':raise Failure(422,'画像没有原004成功生产任务，未采用。')
        quality,_=self.store.object(db,w,s['quality_artifact']['version']['id'],'artifact',s['quality_artifact']['version']);self.object(db,actor,w,quality['version'],'artifact')
        mapping=self.object(db,actor,w,s['mapping_version'],'policy');identities=mapping['definition']['identity_fields'];defs={f['id']:f for f in s['fields']}
        if not isinstance(fields,list) or not 1<=len(fields)<=30 or any(not isinstance(f,str) for f in fields) or len(set(fields))!=len(fields) or any(f not in defs or f in identities or defs[f].get('sensitivity')!='ordinary' for f in fields):raise Failure(422,'明确选择1至30个普通非身份画像字段，不能把整包或身份字段送给模型。')
        selected=[r for r in v['records'] if r['record_id']==record_id]
        if len(selected)!=1:raise Failure(422,'明确选择唯一画像记录，未默认首项。')
        cells={c['field_id']:c['cell'] for c in selected[0]['cells']}
        if any(f not in cells for f in fields):raise Failure(422,'选定画像字段缺少原单元格，未补造。')
        facts=[dict(field=defs[f],cell=cells[f]) for f in fields]
        if len(encode(facts).encode())>16384:raise Failure(413,'选定画像事实超过16KiB，未截断。')
        return dict(version=ref,record_id=record_id,facts=facts,source_versions=s['input_versions'],quality_artifact=s['quality_artifact'],identity_relation='explicit_operator_fixture_association_only',real_consumer_identity_verified=False)
    def policy(self,db,actor,w,ref,current=True):
        v=self.object(db,actor,w,ref,'support_reply_data_policy')
        if self.store.origin(db,w,ref['id'])!='first_party':raise Failure(403,'生成资料策略来源已撤回。','policy_unconfirmed')
        if current and (self.head(db,w,'policy',v['policy_id'])!=ref or not v['definition']['active'] or v['engine']!=definition()):raise Failure(409,'生成资料策略已暂停/改版或实现变化，未自动换据。','version_conflict')
        return v
    def policy_inputs(self,db,actor,w,p,current=True):
        ctx,conversation=self.meanings.context(db,actor,w,p['conversation_version'],current)
        _,connection=self.support.connection(db,w,ctx['connection_id'])
        if connection['definition'].get('fixture_only') is not True:raise Failure(403,'画像关系仅限明确本机测试连接，不能以人工确认代替真实消费者身份关联。','policy_unconfirmed')
        profile=self.profile(db,actor,w,p['profile_version'],p['profile_record_id'],p['profile_field_ids']);meaning=self.meanings.read(db,actor,w,p['meaning_version']['id']);trajectory=self.trajectories.read(db,actor,w,p['trajectory_version']['id']);emotion=self.emotions.read(db,actor,w,p['emotion_version']['id'])
        if meaning['version']!=p['meaning_version'] or trajectory['version']!=p['trajectory_version'] or emotion['version']!=p['emotion_version']:raise Failure(409,'真实语义或情绪版本摘要不同。','version_conflict')
        for item in [meaning,trajectory,emotion]:
            if item['conversation_id']!=ctx['conversation_id'] or item['transcript_version']!=ctx['transcript_version']:raise Failure(409,'语义/情绪/轨迹不是同一固定原话，未拼接。','version_conflict')
        if p['emotion_version'] not in trajectory['payload']['emotion_versions']:raise Failure(409,'轨迹未引用选定的实际情绪结果。','version_conflict')
        if current:self.meanings.consume(db,actor,w,p['meaning_version'],p['conversation_version']);self.emotions.consume(db,actor,w,p['emotion_version'],p['conversation_version']);self.trajectories.consume(db,actor,w,p['trajectory_version'],p['conversation_version'])
        if not isinstance(p['knowledge_versions'],list) or not 1<=len(p['knowledge_versions'])<=20 or not isinstance(p['product_versions'],list) or not 1<=len(p['product_versions'])<=10:raise Failure(413,'完整知识最多20/商品最多10份，未静默取前项。')
        if len({encode(v) for v in p['knowledge_versions']})!=len(p['knowledge_versions']) or len({encode(v) for v in p['product_versions']})!=len(p['product_versions']):raise Failure(422,'生成依据版本不能重复。')
        knowledge=[self.quick.version(db,actor,w,'knowledge',ref,current) for ref in p['knowledge_versions']];products=[self.quick.product(db,actor,w,ref,current) for ref in p['product_versions']]
        if any(v['conversation_id']!=ctx['conversation_id'] or v['connection_id']!=ctx['connection_id'] or v['transcript_version']!=ctx['transcript_version'] for v in knowledge):raise Failure(409,'生成知识必须明确绑定同一当前原话，旧关系不能带入。','version_conflict')
        linked={encode(v['definition']['product_version']) for v in knowledge if v['definition']['product_version']}
        if {encode(v) for v in p['product_versions']}!=linked:raise Failure(409,'商品引用与明确知识关系不同，未补取目录商品。','version_conflict')
        return dict(context=ctx,conversation=conversation,profile=profile,meaning=meaning,trajectory=trajectory,emotion=emotion,knowledge=knowledge,products=products)
    def save_policy(self,db,actor,w,identifier,p):
        authority=self.guard(db,actor,w,True);self.contracts.definition('common.schema.json','Id',identifier);keys={'expected_version','name','active','confirmed_local_processing','fixture_association_confirmed','conversation_version','profile_version','profile_record_id','profile_field_ids','knowledge_versions','product_versions','emotion_version','meaning_version','trajectory_version','language','tone','emoji_allowed'}
        if not isinstance(p,dict) or set(p)!=keys or p['confirmed_local_processing'] is not True or p['fixture_association_confirmed'] is not True or type(p['active']) is not bool or type(p['emoji_allowed']) is not bool or p['language'] not in ['en','zh'] or p['tone'] not in ['neutral','warm','concise'] or not isinstance(p['name'],str) or not 1<=len(p['name'].strip())<=200:raise Failure(422,'需完整版本、人工测试画像关联确认、普通画像字段和本机生成设置。')
        for key in ['conversation_version','profile_version','emotion_version','meaning_version','trajectory_version']:self.contracts.definition('common.schema.json','VersionRef',p[key])
        if not isinstance(p['profile_record_id'],str) or not 1<=len(p['profile_record_id'])<=200 or '\0' in p['profile_record_id']:raise Failure(422,'画像记录标识须为原数据集内的完整标识，不要求UUID。')
        if p['expected_version'] is not None:self.contracts.definition('common.schema.json','VersionRef',p['expected_version'])
        old=self.head(db,w,'policy',identifier)
        if old!=p['expected_version']:raise Failure(409,'资料策略已有新版本，原输入未覆盖。','version_conflict')
        if old:self.policy(db,actor,w,old,False)
        if not old and db.execute("SELECT count(*) FROM reply_generation_heads WHERE workspace=? AND kind='policy'",(w,)).fetchone()[0]>=100:raise Failure(413,'本空间最多100份资料策略，旧历史保留。')
        if db.execute("SELECT count(*) FROM objects WHERE workspace=? AND kind='support_reply_data_policy'",(w,)).fetchone()[0]>=2000:raise Failure(413,'本空间最多2000个资料策略版本，旧历史保留。')
        context=self.policy_inputs(db,actor,w,p);refs=[p['conversation_version'],p['profile_version'],p['emotion_version'],p['meaning_version'],p['trajectory_version'],*p['knowledge_versions'],*p['product_versions'],authority['authority_version']]
        v=self.store.put(db,w,'support_reply_data_policy',dict(policy_id=identifier,definition={k:x for k,x in p.items() if k!='expected_version'},engine=definition(),source_versions=refs,conversation_id=context['context']['conversation_id'],created_at=now(),created_by=actor,evaluation_only=True),revision=old['revision']+1 if old else 1);db.execute('INSERT OR REPLACE INTO reply_generation_heads VALUES(?,?,?,?)',(w,'policy',identifier,encode(v['version'])));return v
    def prepare(self,db,actor,w,p,current=True,runtime=True):
        self.contracts.input('generateReply',p)
        if p.get('calculation_mode')!='evaluation' or p.get('purpose')!='analytics':raise Failure(403,'个性化生成仅显式本机evaluation/analytics，未授予真实客服用途。','policy_unconfirmed')
        authority=self.guard(db,actor,w);policy=self.policy(db,actor,w,p['data_policy_version'],current);d=policy['definition'];model=self.model(db,actor,w,p['model_version'],current,runtime)
        for key in ['conversation_version','profile_version','knowledge_versions','product_versions','emotion_version']:
            if p[key]!=d[key]:raise Failure(409,'生成输入与显式确认的资料策略版本不同。','version_conflict')
        ctx=self.policy_inputs(db,actor,w,d,current);conversation=ctx['conversation'];state=support_state.projection(ctx['context'])
        if current and (state['tracking']!='owned_local_state_only' or conversation['lifecycle']!='active' or conversation['assistant_frozen']):raise Failure(409,'原会话状态不允许自动起草，未用生成操作释放人工接管。','version_conflict')
        messages=[dict(id=m['id'],role=m['sender'],text=m['text']) for m in conversation['messages'] if m['visibility']=='public']
        if not messages or not any(m['role']=='consumer' for m in messages) or len(messages)>100 or sum(len(m['text'].encode()) for m in messages)>65536:raise Failure(413,'完整顾客公开上下文不足或超过100条/64KiB，未截取。')
        evidence=[dict(knowledge_version=k['version'],product_version=k['definition']['product_version'],product_title=next(v['title'] for v in ctx['products'] if v['version']==k['definition']['product_version']) if k['definition']['product_version'] else None,verified_product_fact=False) for k in ctx['knowledge']]
        source=dict(public_conversation=messages,profile=ctx['profile'],knowledge=evidence,meaning=dict(version=ctx['meaning']['version'],frames=ctx['meaning']['analysis']['frames'],unresolved_slots=ctx['meaning']['analysis']['unresolved_slots']),emotion=dict(version=ctx['emotion']['version'],latest=ctx['emotion']['public_data']['emotion'],verified_state=False),trajectory=dict(version=ctx['trajectory']['version'],strategy_adjustments=ctx['trajectory']['public_data']['strategy_adjustments']),language=d['language'],tone=d['tone'],emoji_allowed=d['emoji_allowed'],allowed_emoji=EMOJI if d['emoji_allowed'] else [],unknowns=['real_identity','customer_name','true_preferences','stock','SKU','price','delivery','refund_eligibility','order_status','verified_product_capability'],warning=WARNING)
        text=encode(source)
        if len(text.encode())>65536:raise Failure(413,'完整固定生成输入超过64KiB，未截取；分词后4096token仍逐任务预检。')
        refs=[p['conversation_version'],p['profile_version'],*p['knowledge_versions'],*p['product_versions'],p['emotion_version'],p['model_version'],p['data_policy_version'],d['meaning_version'],d['trajectory_version'],authority['authority_version']]
        return dict(ctx,policy=policy,model=model,source=source,text=text,refs=refs,excluded_messages=[dict(id=m['id'],reason='non_public_not_sent_to_model') for m in conversation['messages'] if m['visibility']!='public'])
    def submit(self,db,actor,w,p):
        self.guard(db,actor,w,True);ctx=self.prepare(db,actor,w,p)
        if db.execute("SELECT count(*) FROM objects WHERE workspace=? AND kind='support_generated_reply'",(w,)).fetchone()[0]>=2000:raise Failure(413,'本空间最多2000份生成结果，旧草稿未删除。')
        if db.execute("SELECT count(*) FROM jobs WHERE workspace=? AND json_extract(body,'$.operation_id')='generateReply' AND json_extract(body,'$.state') IN ('queued','running')",(w,)).fetchone()[0]>=5:raise Failure(409,'本空间已有5个生成任务。','version_conflict')
        return self.store.new_job(db,actor,w,'generateReply',p,ctx['refs'])
    def generate(self,ctx,transport,check):
        check();response=transport.run(ctx['text'],ctx['model']['definition'],check);check();validate_receipt(response,ctx['text'],ctx['model']['definition']);return response
    def record_attempt(self,db,actor,w,job,p,response,state):
        self.guard(db,actor,w,True)
        ctx=self.prepare(db,actor,w,p,False,False)
        if db.execute("SELECT count(*) FROM objects WHERE workspace=? AND kind='support_reply_generation_attempt' AND json_extract(body,'$.job_id')=?",(w,job)).fetchone()[0]>=10:raise Failure(409,'生成任务已有10次处理记录，保留历史后显式创建重试任务。','version_conflict')
        raw=encode(dict(input=p,source=ctx['source'],response=response,source_versions=ctx['refs'],publication=state)).encode()
        if len(raw)>262144:raise Failure(502,'生成原始处理记录超过256KiB，未截断。','internal_error')
        artifact=self.service.artifact(db,w,raw,'application/json',ctx['refs']);return self.store.put(db,w,'support_reply_generation_attempt',dict(job_id=job,payload=p,artifact=artifact,state=state,source_versions=ctx['refs']+[artifact['version']],created_at=now(),evaluation_only=True))
    def response(self,db,actor,w,attempt):
        self.object(db,actor,w,attempt['version'],'support_reply_generation_attempt');self.prepare(db,actor,w,attempt['payload'],False,False);_,raw=self.store.object(db,w,attempt['artifact']['version']['id'],'artifact',attempt['artifact']['version'])
        try:return json.loads(raw)['response']
        except (ValueError,KeyError,TypeError):raise Failure(409,'原模型响应记录不可读取，未重新生成覆盖。','version_conflict') from None
    def previous_response(self,db,actor,w,job,p):
        row=db.execute("SELECT id FROM objects WHERE workspace=? AND kind='support_reply_generation_attempt' AND json_extract(body,'$.job_id')=? ORDER BY created DESC,id DESC LIMIT 1",(w,job)).fetchone()
        if not row:return None
        attempt=self.store.object(db,w,row[0],'support_reply_generation_attempt')[0]
        if attempt['payload']!=p:raise Failure(409,'原处理记录固定输入不同，未覆盖。','version_conflict')
        return attempt,self.response(db,actor,w,attempt)
    def publish(self,db,actor,w,p,response,job,attempt_ref):
        self.guard(db,actor,w,True)
        if db.execute("SELECT count(*) FROM objects WHERE workspace=? AND kind='support_generated_reply'",(w,)).fetchone()[0]>=2000:raise Failure(413,'生成结果容量已满，原始响应和旧草稿保留。')
        ctx=self.prepare(db,actor,w,p);raw=validate_receipt(response,ctx['text'],ctx['model']['definition']);knowledge_versions=[k['version'] for k in ctx['knowledge']]
        if ctx['model']['definition'].get('response_protocol')=='text_emoji_content_v2':
            parsed=dict(parse_content(raw,ctx['policy']['definition']),knowledge_ids=[v['id'] for v in knowledge_versions]);knowledge_source='fixed_input_versions';citation_status='not_requested'
        else:
            parsed=parse(raw,ctx['policy']['definition'],[v['id'] for v in knowledge_versions]);knowledge_source='model_reported';citation_status='unreviewed'
        attempt=self.object(db,actor,w,attempt_ref,'support_reply_generation_attempt');saved=self.response(db,actor,w,attempt)
        if attempt['job_id']!=job or attempt['payload']!=p or saved!=response:raise Failure(409,'生成响应与原处理记录不同，未发布。','version_conflict')
        text=parsed['text']+(' '+parsed['emoji'] if parsed['emoji'] else '')
        provenance=self.support.provenance(db,w,ctx['context']);extra=self.service.provenance(db,w,[v for v in ctx['refs'] if v!=p['conversation_version']]);provenance['inputs']+=extra['inputs'];provenance['model_version']=p['model_version'];provenance['gaps']+=[WARNING,'模型输出为未核对草稿，结构检查不证明精度、事实或业务效果达标。']
        ledger=self.service.artifact(db,w,encode(dict(input=p,source=ctx['source'],model_response=response,parsed=parsed,input_knowledge_versions=knowledge_versions,knowledge_reference_source=knowledge_source,model_citation_status=citation_status,attempt_version=attempt['version'],source_versions=ctx['refs'],excluded_messages=ctx['excluded_messages'],quality='unreviewed',automatic_reply=False,delivery_verified=False)).encode(),'application/json',ctx['refs']+[attempt['version']]);draft=self.store.put(db,w,'reply_draft',dict(conversation_version=p['conversation_version'],text=text,attachments=[],state='draft',provenance=provenance));self.contracts.definition('common.schema.json','ReplyDraft',draft)
        value=self.store.put(db,w,'support_generated_reply',dict(payload=p,reply=draft,parsed=parsed,knowledge_reference_source=knowledge_source,model_citation_status=citation_status,input_knowledge_versions=knowledge_versions,artifact=ledger,attempt_version=attempt['version'],conversation_id=ctx['context']['conversation_id'],transcript_version=ctx['context']['transcript_version'],source_versions=ctx['refs']+[attempt['version'],ledger['version'],draft['version']],created_at=now(),evaluation_only=True,review_required=True,delivery_verified=False,automatic_reply=False,quality_state='unreviewed'))
        evaluation=self.store.put(db,w,'support_evaluation_reply',dict(context_version=p['conversation_version'],conversation_id=ctx['context']['conversation_id'],connection_id=ctx['context']['connection_id'],consumer_id=ctx['context']['consumer_id'],source_message=None,generated_reply_version=value['version'],input_versions=[value['version']],source_versions=[value['version']],created_at=now(),created_by=actor,evaluation_only=True,model_generation_verified=True,delivery_verified=False,meaning='本系统模型生成的未发送草稿；仅可运营复核，不能冒充已送达答复或消费者满意度。'))
        db.execute('INSERT OR REPLACE INTO reply_generation_heads VALUES(?,?,?,?)',(w,'evaluation',value['version']['id'],encode(evaluation['version'])))
        result=self.public(value);self.contracts.definition('support.schemas.json','generateReplyResult',result);return result,value['version']
    def public(self,v):return dict(requirement_id='REQ-048',operation_id='generateReply',data=dict(reply=v['reply'],provenance=v['reply']['provenance']))
    def read(self,db,actor,w,identifier):
        v,_=self.store.object(db,w,identifier,'support_generated_reply');self.object(db,actor,w,v['version'],'support_generated_reply');self.prepare(db,actor,w,v['payload'],False,False);current=True
        try:self.prepare(db,actor,w,v['payload'],True,False)
        except Failure as error:
            if error.status!=409:raise
            current=False
        return dict(v,result=self.public(v),applicability='current' if current else 'historical',evaluation_version=self.head(db,w,'evaluation',identifier),warning=WARNING)
    def consume(self,db,actor,w,ref,context_ref):
        self.guard(db,actor,w,True);v=self.read(db,actor,w,ref['id']);ctx=self.prepare(db,actor,w,v['payload'],True,False)
        if ref!=v['version'] or context_ref!=ctx['context']['version'] or v['applicability']!='current':raise Failure(409,'回复草稿不再适用于当前会话，旧内容保留。','version_conflict')
        return dict(reply_version=ref,reply=v['reply'],context_version=context_ref,conversation_id=v['conversation_id'],review_required=True,automatic_reply=False,delivery_verified=False,refund=False,real_handoff=False,evaluation_version=v['evaluation_version'])
    def guard_job(self,db,actor,w,job):
        row,current=self.store.job(db,w,job['id']);ctx=self.prepare(db,actor,w,json.loads(row['input']),False,False)
        if current['input_versions']!=ctx['refs']:raise Failure(409,'生成任务固定输入不同。','version_conflict')
        if current['output_version']:
            v=self.read(db,actor,w,current['output_version']['id'])
            if v['version']!=current['output_version'] or v['result']!=json.loads(row['result']):raise Failure(409,'生成任务与回复版本不同。','version_conflict')
        return current
    def artifact_access(self,db,actor,w,artifact):
        for row in db.execute("SELECT id FROM objects WHERE workspace=? AND kind IN ('support_generated_reply','support_reply_generation_attempt') AND json_extract(body,'$.artifact.version.id')=?",(w,artifact['version']['id'])).fetchall():
            v=self.store.object(db,w,row[0])[0];self.object(db,actor,w,v['version'],v.get('kind') or ('support_generated_reply' if 'reply' in v else 'support_reply_generation_attempt'));self.prepare(db,actor,w,v['payload'],False,False)
