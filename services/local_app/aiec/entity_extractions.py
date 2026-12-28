"""Source-bound neural entity candidates over original support context versions."""
from pathlib import Path
import json
from .store import Failure,digest,encode,now,uid
from .access import PolicyAccess
from .entity_features import LOCK,VERSIONS,WARNING,CUTOFF,validate,mentions,framing_exclusions
from .entity_catalogs import EntityCatalogs

def definition():
    return dict(method='pinned_neural_source_entity_mentions_v1',lock=LOCK,versions=VERSIONS,cutoff=CUTOFF,source_sha256={n:digest(Path(__file__).with_name(n).read_bytes()) for n in ['entity_extractions.py','entity_features.py','entity_infer.py','entity_words.py','entity_transport.py','entity-model-lock.json']},verified_facts=False,training=False,performance_optimized=False)

def context_service(store,contracts):
    from .support_context import SupportContext
    from .support_lifecycle import SupportLifecycle
    from .support_history import SupportHistory
    support=SupportContext(store,contracts);support.lifecycle=SupportLifecycle(support);SupportHistory(support);return support

class EntityExtractions:
    def __init__(self,store,contracts,support=None):
        self.store,self.contracts=store,contracts;self.support=support or context_service(store,contracts);self.access=PolicyAccess(store);self.catalogs=EntityCatalogs(self.support);self.service=self.support.service
    def guard(self,db,actor,w,write=False):
        self.support.guard(db,actor,w,'support.draft' if write else 'support.read');return self.access.guard(db,actor,w,'policy.prepare' if write else 'policy.read')
    def object(self,db,actor,w,ref,kind):
        self.guard(db,actor,w);self.contracts.definition('common.schema.json','VersionRef',ref);self.support.lineage(db,actor,w,[ref]);v,content=self.store.object(db,w,ref['id'],kind,ref)
        if digest(content if content is not None else {k:x for k,x in v.items() if k!='version'})!=ref['sha256']:raise Failure(409,'实体依据与固定摘要不同。','version_conflict')
        return v
    def initialize(self,enabled=None):
        self.support.initialize();self.support.lifecycle.initialize();self.support.history.initialize();self.catalogs.initialize()
        with self.store.transaction() as db:
            db.execute('CREATE TABLE IF NOT EXISTS entity_extraction_heads(workspace TEXT,id TEXT,ref TEXT NOT NULL,PRIMARY KEY(workspace,id))')
            if enabled is not None:db.execute("INSERT OR REPLACE INTO settings VALUES('entity_runtime',?)",(encode(dict(enabled=enabled)),))
            if enabled:
                context=self.store.context(db)
                for w in context['workspaces']:
                    key='entity_model:'+w['id'];r=db.execute('SELECT value FROM settings WHERE key=?',(key,)).fetchone();old=self.store.object(db,w['id'],json.loads(r[0])['id'],'entity_model')[0] if r else None
                    if old is None or old['definition']!=definition():
                        model=self.store.put(db,w['id'],'entity_model',dict(definition=definition(),created_at=now(),evaluation_only=True));db.execute('INSERT OR REPLACE INTO settings VALUES(?,?)',(key,encode(model['version'])))
                    if not db.execute('SELECT 1 FROM entity_extraction_heads WHERE workspace=?',(w['id'],)).fetchone():
                        self.save_policy(db,context['actor'],w['id'],uid(),dict(expected_version=None,name='本机原话实体候选',active=True,catalog_version=None,confirmed_local_processing=True))
    def head(self,db,w,identifier):
        row=db.execute('SELECT ref FROM entity_extraction_heads WHERE workspace=? AND id=?',(w,identifier)).fetchone();return json.loads(row[0]) if row else None
    def policy(self,db,actor,w,ref,current=True,runtime=True):
        v=self.object(db,actor,w,ref,'entity_extraction_policy')
        if self.store.origin(db,w,ref['id'])!='first_party':raise Failure(403,'实体候选策略来源已撤回。','policy_unconfirmed')
        if current and (self.head(db,w,v['policy_id'])!=ref or not v['definition']['active']):raise Failure(409,'实体候选策略已暂停或改版。','version_conflict')
        if v['definition']['catalog_version']:self.catalogs.read(db,actor,w,v['definition']['catalog_version'],current)
        if runtime and v['engine']!=definition():raise Failure(409,'实体策略实现已变化，请保存新版本，未自动换据。','version_conflict')
        return v
    def save_policy(self,db,actor,w,identifier,p):
        authority=self.guard(db,actor,w,True);self.contracts.definition('common.schema.json','Id',identifier)
        if not isinstance(p,dict) or set(p)!={'expected_version','name','active','catalog_version','confirmed_local_processing'} or type(p['active']) is not bool or p['confirmed_local_processing'] is not True or not isinstance(p['name'],str) or not 1<=len(p['name'].strip())<=200:raise Failure(422,'需完整策略名称、启停、参考版本及本机处理确认。')
        if p['expected_version'] is not None:self.contracts.definition('common.schema.json','VersionRef',p['expected_version'])
        old=self.head(db,w,identifier)
        if old!=p['expected_version']:raise Failure(409,'策略已有新版本，请重新载入。','version_conflict')
        if old:self.policy(db,actor,w,old,False,False)
        if p['catalog_version']:self.catalogs.read(db,actor,w,p['catalog_version'],True)
        refs=[authority['authority_version']]+([p['catalog_version']] if p['catalog_version'] else [])
        if not old and db.execute('SELECT count(*) FROM entity_extraction_heads WHERE workspace=?',(w,)).fetchone()[0]>=100:raise Failure(413,'每空间最多100份实体候选策略。')
        if db.execute("SELECT count(*) FROM objects WHERE workspace=? AND kind='entity_extraction_policy'",(w,)).fetchone()[0]>=2000:raise Failure(413,'策略最多2000版本，历史未删除。')
        v=self.store.put(db,w,'entity_extraction_policy',dict(policy_id=identifier,definition={k:x for k,x in p.items() if k!='expected_version'},engine=definition(),source_versions=refs,created_at=now(),created_by=actor,evaluation_only=True),revision=old['revision']+1 if old else 1);db.execute('INSERT OR REPLACE INTO entity_extraction_heads VALUES(?,?,?)',(w,identifier,encode(v['version'])));return v
    def model(self,db,actor,w,ref,current=True,runtime=True):
        v=self.object(db,actor,w,ref,'entity_model')
        if self.store.origin(db,w,ref['id'])!='first_party':raise Failure(403,'实体模型来源已撤回。','policy_unconfirmed')
        if current:
            head=db.execute('SELECT value FROM settings WHERE key=?',('entity_model:'+w,)).fetchone()
            if not head or json.loads(head[0])!=ref:raise Failure(409,'固定实体模型已变化，请重新载入。','version_conflict')
        if runtime:
            state=db.execute("SELECT value FROM settings WHERE key='entity_runtime'").fetchone()
            if not state or not json.loads(state[0])['enabled']:raise Failure(503,'实体模型未配置，未用参考词命中冒充神经提取。','capability_unverified')
            if v['definition']!=definition():raise Failure(409,'实体模型实现已变化，未自动替换原模型。','version_conflict')
        return v
    def prepare(self,db,actor,w,p,current=True,runtime=True):
        self.contracts.input('extractEntities',p)
        if p.get('calculation_mode')!='evaluation' or p.get('purpose')!='analytics':raise Failure(403,'当前实体提取仅显式本机evaluation/analytics；未授予真实客服用途。','policy_unconfirmed')
        authority=self.guard(db,actor,w);model=self.model(db,actor,w,p['model_version'],current,runtime);policy=self.policy(db,actor,w,p['evaluation_policy_version'],current,runtime);ctx=self.object(db,actor,w,p['conversation_version'],'support_context');conversation,actual=self.support.read(db,actor,w,ctx['conversation_id'],ctx['version']['id'])
        if actual['version']!=p['conversation_version']:raise Failure(409,'会话上下文摘要不同。','version_conflict')
        head=db.execute('SELECT ref FROM support_heads WHERE workspace=? AND connection=? AND conversation=?',(w,ctx['connection_id'],ctx['conversation_id'])).fetchone()
        if current and (not head or json.loads(head[0])!=ctx['version']):raise Failure(409,'原话或会话已更新，未自动使用新的上下文。','version_conflict')
        messages=[m for m in conversation['messages'] if m['visibility']=='public'];rows=[dict(key=m['id'],text=m['text']) for m in messages]
        if len(rows)>100 or sum(len(r['text'].encode()) for r in rows)>65536:raise Failure(413,'实体提取最多100条公开原话/64KiB，未静默截取会话。')
        if any(not r['text'] or '\0' in r['text'] or any(0xd800<=ord(c)<=0xdfff for c in r['text']) for r in rows):raise Failure(422,'原话含空内容或无效Unicode，未改写原文。')
        refs=[p['conversation_version'],p['model_version'],p['evaluation_policy_version'],authority['authority_version']]
        return dict(rows=rows,messages=messages,excluded_messages=[dict(id=m['id'],visibility=m['visibility'],reason='non_public_not_sent_to_model') for m in conversation['messages'] if m['visibility']!='public'],context=ctx,conversation=conversation,policy=policy,model=model,refs=refs)
    def capacity(self,db,w):
        if db.execute("SELECT count(*) FROM jobs WHERE workspace=? AND json_extract(body,'$.operation_id')='extractEntities' AND json_extract(body,'$.state') IN ('queued','running')",(w,)).fetchone()[0]>=5:raise Failure(409,'当前空间已有5个实体提取任务。','version_conflict')
    def submit(self,db,actor,w,p):self.guard(db,actor,w,True);self.capacity(db,w);ctx=self.prepare(db,actor,w,p);return self.store.new_job(db,actor,w,'extractEntities',p,ctx['refs'])
    def calculate(self,ctx,encoder,check):return encoder.run(ctx['rows'],check) if ctx['rows'] else dict(request=None,receipt=None,no_inference_reason='no_public_text')
    def publish(self,db,actor,w,p,prepared):
        ctx=self.prepare(db,actor,w,p);items=[];excluded=[]
        if ctx['rows']:
            request=prepared.get('request')
            if not isinstance(request,dict) or set(request)!={'assets','rows'} or request['rows']!=ctx['rows']:raise Failure(502,'实体模型提取请求与原会话不同。','internal_error')
            validate(prepared['receipt'],request);items=mentions(prepared['receipt'],ctx['rows']);excluded=framing_exclusions(prepared['receipt'])
        elif prepared!=dict(request=None,receipt=None,no_inference_reason='no_public_text'):raise Failure(502,'无原话任务不能产生模型结果。','internal_error')
        if db.execute("SELECT count(*) FROM objects WHERE workspace=? AND kind='entity_extraction_result'",(w,)).fetchone()[0]>=2000:raise Failure(413,'每空间最多2000份实体结果，历史未删除。')
        reference=[];catalog=ctx['policy']['definition']['catalog_version']
        if catalog:reference=[dict(message_id=r['key'],reference=self.catalogs.match(db,actor,w,catalog,r['text'])) for r in ctx['rows']]
        source={m['id']:m for m in ctx['messages']};entities=[dict(kind=v['kind'],text=v['text'],normalized_value=None,verified=False,evidence=[dict(source=source[v['message_id']]['source'],field='payload.text',position=v['position'])]) for v in items]
        provenance=self.support.provenance(db,w,ctx['context']);provenance.update(rule_version=p['evaluation_policy_version'],model_version=p['model_version']);provenance['gaps'].append(WARNING)
        analysis=dict(items=items,reference_matches=reference,framing_exclusions=excluded,excluded_messages=ctx['excluded_messages'],model_quality='optimization_deferred_by_user',review_required=True,scope='public_messages_in_fixed_context;sender_roles_preserved',sender_roles={m['id']:m['sender'] for m in ctx['messages']},warning=WARNING)
        ledger=self.service.artifact(db,w,encode(dict(input=p,features=prepared,analysis=analysis,source_versions=ctx['refs'])).encode(),'application/json',ctx['refs'])
        v=self.store.put(db,w,'entity_extraction_result',dict(payload=p,analysis=analysis,public_data=dict(entities=entities,provenance=provenance),artifact=ledger,source_versions=ctx['refs']+[ledger['version']],created_at=now(),evaluation_only=True));result=self.public(v);self.contracts.definition('support.schemas.json','extractEntitiesResult',result);return result,v['version']
    def public(self,v):return dict(requirement_id='REQ-044',operation_id='extractEntities',data=v['public_data'])
    def read(self,db,actor,w,identifier):
        v,_=self.store.object(db,w,identifier,'entity_extraction_result');self.object(db,actor,w,v['version'],'entity_extraction_result');ctx=self.prepare(db,actor,w,v['payload'],False,False);head=db.execute('SELECT ref FROM support_heads WHERE workspace=? AND connection=? AND conversation=?',(w,ctx['context']['connection_id'],ctx['context']['conversation_id'])).fetchone();model=db.execute('SELECT value FROM settings WHERE key=?',('entity_model:'+w,)).fetchone();policy=ctx['policy'];catalog=policy['definition']['catalog_version'];catalog_current=True
        if catalog:
            c=self.catalogs.read(db,actor,w,catalog);catalog_current=self.catalogs.current(db,actor,w,c['catalog_id'])['version']==catalog and c['active']
        current=bool(head and json.loads(head[0])==v['payload']['conversation_version'] and model and json.loads(model[0])==v['payload']['model_version'] and self.head(db,w,policy['policy_id'])==policy['version'] and policy['definition']['active'] and ctx['model']['definition']==definition() and policy['engine']==definition() and catalog_current)
        return dict(v,result=self.public(v),applicability='fixed_current' if current else 'historical',warning=WARNING)
    def guard_job(self,db,actor,w,job):
        row,current=self.store.job(db,w,job['id']);ctx=self.prepare(db,actor,w,json.loads(row['input']),False,False)
        if ctx['refs']!=current['input_versions']:raise Failure(409,'实体任务与固定输入不同。','version_conflict')
        if current['output_version']:
            v=self.read(db,actor,w,current['output_version']['id'])
            if v['version']!=current['output_version'] or v['result']!=json.loads(row['result']):raise Failure(409,'实体任务与结果不同。','version_conflict')
        return current
    def artifact_access(self,db,actor,w,v):
        for row in db.execute("SELECT id FROM objects WHERE workspace=? AND kind='entity_extraction_result' AND json_extract(body,'$.artifact.version.id')=?",(w,v['version']['id'])).fetchall():self.read(db,actor,w,row[0])
