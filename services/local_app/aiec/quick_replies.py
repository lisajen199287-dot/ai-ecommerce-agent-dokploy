"""Current-context preset queries and atomic, guarded business-service entry."""
from pathlib import Path
import json,re
from .store import Failure,digest,encode,now,uid
from .meanings import Meanings
from .selling_points import SellingPoints
from .quick_reply_presets import SOURCE,WORKFLOWS,CONDITIONS,VARIABLES,starters
from . import support_state

WARNING='预设模板与变量替换，不是模型生成或商品/身份/库存承诺。语义仍为候选，未知不补造；仅本机核对，未发送、退款或真实转接。'
PLACEHOLDER=re.compile(r'\{\{([^{}]*)\}\}')
ORDER_WORDS=re.compile(r'\b(?:order|refund)\b|订单|退款',re.I)

def definition():
    return dict(method='source_bound_contextual_presets_v1',presets_source=SOURCE,automatic_reply=False,refund=False,real_handoff=False,source_sha256={name:digest(Path(__file__).with_name(name).read_bytes()) for name in ['quick_replies.py','quick_reply_presets.py']})

def text(value,maximum,label):
    if not isinstance(value,str) or not value.strip() or len(value)>maximum or '\0' in value:raise Failure(422,label+'需要完整、有界文字。')
    try:value.encode('utf-8')
    except UnicodeError:raise Failure(422,label+'包含无效Unicode。') from None
    return value

class QuickReplies:
    def __init__(self,store,contracts,support=None):
        self.store,self.contracts=store,contracts;self.meanings=Meanings(store,contracts,support);self.support=self.meanings.support;self.service=self.meanings.service;self.products=SellingPoints(store,contracts)
    def guard(self,db,actor,w,write=False):return self.meanings.guard(db,actor,w,write)
    def object(self,db,actor,w,ref,kind):return self.meanings.object(db,actor,w,ref,kind)
    def initialize(self):
        self.meanings.initialize()
        with self.store.transaction() as db:
            db.execute('CREATE TABLE IF NOT EXISTS quick_reply_heads(workspace TEXT,kind TEXT,id TEXT,ref TEXT NOT NULL,PRIMARY KEY(workspace,kind,id))')
            context=self.store.context(db)
            for w in context['workspaces']:
                can_prepare=db.execute("SELECT 1 FROM support_permissions WHERE actor=? AND workspace=? AND capability='support.draft' AND active=1",(context['actor'],w['id'])).fetchone() and db.execute("SELECT 1 FROM policy_permissions WHERE actor=? AND workspace=? AND capability='policy.prepare' AND active=1",(context['actor'],w['id'])).fetchone()
                if not can_prepare:continue
                if not db.execute("SELECT 1 FROM quick_reply_heads WHERE workspace=? AND kind='rule'",(w['id'],)).fetchone():self.save(db,context['actor'],w['id'],'rule',uid(),dict(expected_version=None,name='本机上下文快捷选项',active=True,templates=starters(),confirmed_local_processing=True))
    def head(self,db,w,kind,identifier):
        row=db.execute('SELECT ref FROM quick_reply_heads WHERE workspace=? AND kind=? AND id=?',(w,kind,identifier)).fetchone();return json.loads(row[0]) if row else None
    def product(self,db,actor,w,ref,current):
        self.object(db,actor,w,ref,'canonical_product');v=self.products.product(db,w,ref)
        if current and self.products.head(db,w,v['product_id'])['latest_version']!=ref:raise Failure(409,'商品知识已有新版本，未自动替换。','version_conflict')
        return v
    def version(self,db,actor,w,kind,ref,current=True):
        if kind not in ['rule','knowledge']:raise Failure(404,'快捷准备类型不可访问。','not_found')
        v=self.object(db,actor,w,ref,'support_quick_reply_'+kind)
        if self.store.origin(db,w,ref['id'])!='first_party':raise Failure(403,'快捷准备来源已撤回。','policy_unconfirmed')
        if current and (self.head(db,w,kind,v['logical_id'])!=ref or not v['definition']['active']):raise Failure(409,'快捷规则或知识已暂停/改版。','version_conflict')
        if kind=='rule':
            if current and v['engine']!=definition():raise Failure(409,'快捷处理实现已变化，请核对并保存新规则版本。','version_conflict')
        else:
            ctx,_=self.meanings.context(db,actor,w,v['definition']['conversation_version'],False)
            if v['conversation_id']!=ctx['conversation_id']:raise Failure(409,'知识会话绑定不同。','version_conflict')
            if v['definition']['product_version']:self.product(db,actor,w,v['definition']['product_version'],current)
        return v
    def save(self,db,actor,w,kind,identifier,p,validate_only=False):
        authority=self.guard(db,actor,w,True);self.contracts.definition('common.schema.json','Id',identifier)
        common={'expected_version','name','active','confirmed_local_processing'};extra={'templates'} if kind=='rule' else {'conversation_version','product_version','confirmed_product_relation'} if kind=='knowledge' else None
        if extra is None:raise Failure(404,'快捷准备类型不可访问。','not_found')
        if not isinstance(p,dict) or set(p)!=common|extra or type(p['active']) is not bool or p['confirmed_local_processing'] is not True:raise Failure(422,'需要完整快捷准备与本机处理确认。')
        text(p['name'],200,'准备名称');old=self.head(db,w,kind,identifier)
        if p['expected_version']!=old:raise Failure(409,'快捷准备已有新版本，请保留草稿后重选。','version_conflict')
        if old:self.version(db,actor,w,kind,old,False)
        refs=[authority['authority_version']];fields={}
        if kind=='rule':
            rows=p['templates']
            if not isinstance(rows,list) or not 1<=len(rows)<=30:raise Failure(422,'需要1至30份完整预设选项。')
            seen=set()
            for row in rows:
                if not isinstance(row,dict) or set(row)!={'id','label','body','condition','registered_workflow_id','active'}:raise Failure(422,'每份模板需固定标识、名称、正文、条件、注册流程和启停。')
                self.contracts.definition('common.schema.json','Id',row['id']);text(row['label'],200,'选项名称');text(row['body'],4000,'模板正文')
                if row['id'] in seen or row['condition'] not in CONDITIONS or row['registered_workflow_id'] not in WORKFLOWS.values() or type(row['active']) is not bool:raise Failure(422,'模板标识重复、条件或服务未登记。')
                seen.add(row['id']);unknown=[m.group(1).strip() for m in PLACEHOLDER.finditer(row['body']) if m.group(1).strip() not in VARIABLES]
                if unknown or '{{' in PLACEHOLDER.sub('',row['body']) or '}}' in PLACEHOLDER.sub('',row['body']):raise Failure(422,'模板仅接受已登记的完整变量。')
            fields['engine']=definition()
        else:
            self.contracts.definition('common.schema.json','VersionRef',p['conversation_version']);ctx,_=self.meanings.context(db,actor,w,p['conversation_version'],True)
            if p['confirmed_product_relation'] is not True:raise Failure(422,'需明确核对当前会话与商品关系；不从目录首项推断。')
            if p['product_version'] is not None:
                self.contracts.definition('common.schema.json','VersionRef',p['product_version']);self.product(db,actor,w,p['product_version'],True);refs.append(p['product_version'])
            refs.append(p['conversation_version']);fields.update(conversation_id=ctx['conversation_id'],connection_id=ctx['connection_id'],transcript_version=ctx['transcript_version'])
        if db.execute('SELECT count(*) FROM objects WHERE workspace=? AND kind=?',(w,'support_quick_reply_'+kind)).fetchone()[0]>=2000:raise Failure(413,'每类快捷准备最多2000历史版本。')
        if validate_only:return None
        value=self.store.put(db,w,'support_quick_reply_'+kind,dict(logical_id=identifier,definition={k:v for k,v in p.items() if k!='expected_version'},source_versions=refs,created_at=now(),created_by=actor,evaluation_only=True,**fields),revision=old['revision']+1 if old else 1);db.execute('INSERT OR REPLACE INTO quick_reply_heads VALUES(?,?,?,?)',(w,kind,identifier,encode(value['version'])));return value
    def prepare(self,db,actor,w,p,current=True):
        self.contracts.input('suggestQuickReplies',p)
        if p.get('calculation_mode')!='evaluation' or p.get('purpose')!='analytics':raise Failure(403,'快捷选项仅显式本机evaluation/analytics，未授予真实客服用途。','policy_unconfirmed')
        authority=self.guard(db,actor,w);ctx,conversation=self.meanings.context(db,actor,w,p['conversation_version'],current);meaning=self.meanings.read(db,actor,w,p['meaning_version']['id'])
        if meaning['version']!=p['meaning_version'] or meaning['conversation_id']!=ctx['conversation_id'] or meaning['transcript_version']!=ctx['transcript_version']:raise Failure(409,'语义结果与当前原话不一致。','version_conflict')
        if current:self.meanings.consume(db,actor,w,p['meaning_version'],p['conversation_version'])
        rule=self.version(db,actor,w,'rule',p['rule_version'],current);refs=p['knowledge_versions']
        if len(refs)>20:raise Failure(413,'本机最多20份完整知识版本，未截取。')
        if len({encode(ref) for ref in refs})!=len(refs):raise Failure(422,'知识版本不能重复计入。')
        knowledge=[self.version(db,actor,w,'knowledge',ref,current) for ref in refs]
        if any(v['conversation_id']!=ctx['conversation_id'] or v['connection_id']!=ctx['connection_id'] for v in knowledge):raise Failure(409,'知识绑定来自其他会话或渠道连接。','version_conflict')
        public=[m for m in conversation['messages'] if m['visibility']=='public'];latest=next((m for m in reversed(public) if m['sender']=='consumer'),None)
        if not latest:raise Failure(422,'没有顾客公开原话，未用坐席或私有备注代替。')
        values=dict.fromkeys(VARIABLES);values['conversation_id']=ctx['conversation_id'];products={};gaps=[WARNING]
        for item in knowledge:
            if item['transcript_version']!=ctx['transcript_version']:gaps.append('知识中的商品关系来自旧原话，相关变量保持未知，请重新核对关系。');continue
            ref=item['definition']['product_version']
            if ref:products[encode(ref)]=self.product(db,actor,w,ref,current)
        if len(products)==1:values['product_name']=next(iter(products.values()))['title']
        elif len(products)>1:gaps.append('当前绑定多个不同商品，未取第一项代替唯一商品名称。')
        # Names, SKU, stock and handoff ownership are not present in this producer's verified fields.
        # The public041 service also audits consumption;queries/artifact guards use its pure state projection and identical manual-draft gate.
        state=support_state.projection(ctx)
        draft_allowed=state['tracking']=='owned_local_state_only' and conversation['lifecycle']=='active' and not conversation['assistant_frozen']
        frames=[f['kind'] for f in meaning['analysis']['frames'] if f['candidate']];features=dict(latest_public_consumer=latest['id'],latest_quote=latest['text'],meaning_frames=frames,meaning_conditions=meaning['analysis']['conditions'],meaning_unknowns=meaning['analysis']['unresolved_slots'],manual_draft_allowed=draft_allowed,order_words=bool(ORDER_WORDS.search(latest['text'])),product_relation_unambiguous=values['product_name'] is not None,handoff_record_known=False,variables={k:dict(state='unknown',value=None) if v is None else dict(state='known',value=v) for k,v in values.items()})
        return dict(context=ctx,conversation=conversation,meaning=meaning,rule=rule,knowledge=knowledge,values=values,features=features,gaps=gaps,refs=[p['conversation_version'],p['meaning_version'],p['rule_version']]+refs+[authority['authority_version']])
    def calculate(self,db,w,ctx):
        out=[];unavailable=[];features=ctx['features'];values=ctx['values']
        for row in ctx['rule']['definition']['templates']:
            if row['registered_workflow_id']==WORKFLOWS['draft'] and not features['manual_draft_allowed']:unavailable.append(dict(id=row['id'],reason='original_state_service_disallows_draft'));continue
            if row['registered_workflow_id']==WORKFLOWS['collaboration'] and not features['handoff_record_known']:unavailable.append(dict(id=row['id'],reason='handoff_record_unknown'));continue
            condition=row['condition'];eligible=row['active'] and (condition=='any' or condition=='product' and values['product_name'] is not None or condition=='stock' and values['stock_quantity'] is not None or condition=='order_words' and features['order_words'] or condition=='handoff' and features['handoff_record_known'] or condition=='meaning_question' and 'question' in features['meaning_frames'])
            if not eligible:unavailable.append(dict(id=row['id'],reason='condition_not_met_or_disabled'));continue
            missing=[]
            def replace(match):
                name=match.group(1).strip();value=values[name]
                if value is None:missing.append(name);return ''
                return value
            body=PLACEHOLDER.sub(replace,row['body'])
            if missing:unavailable.append(dict(id=row['id'],reason='unknown_variables',variables=sorted(set(missing))));continue
            if len(body)>4000:unavailable.append(dict(id=row['id'],reason='expanded_text_exceeds4000'));continue
            out.append(dict(id=row['id'],label=row['label'],draft_text=body,registered_workflow_id=row['registered_workflow_id'],input_versions=ctx['refs'][:-1]))
        provenance=self.support.provenance(db,w,ctx['context']);provenance.update(rule_version=ctx['rule']['version'],model_version=ctx['meaning']['payload']['model_version']);provenance['gaps']+=ctx['gaps']+['未展示选项：'+encode(item) for item in unavailable]
        for item in ctx['knowledge']:
            ref=item['version'];provenance['inputs'].append(dict(id=ref['id'],version=ref,origin='first_party',evidence_type='fixture',external=None,observed_at=item['created_at'],retention='approved_persistent',policy_ref=self.support.access.authority(db,w)))
        data=dict(options=out,provenance=provenance);result=dict(requirement_id='REQ-058',operation_id='suggestQuickReplies',data=data);self.contracts.definition('support.schemas.json','suggestQuickRepliesResult',result);return result,dict(features=features,unavailable=unavailable,source_versions=ctx['refs'])
    def suggest(self,db,actor,w,p):return self.calculate(db,w,self.prepare(db,actor,w,p))[0]
    def enter(self,db,actor,w,p):
        self.guard(db,actor,w,True)
        if not isinstance(p,dict) or set(p)!={'query','query_sha256','option_id','confirmed_text','expected_draft_version'} or p['confirmed_text'] is not True:raise Failure(422,'需完整原查询、摘要、选项、草稿版本和内容确认。')
        self.contracts.definition('common.schema.json','Id',p['option_id']);ctx=self.prepare(db,actor,w,p['query']);result,analysis=self.calculate(db,w,ctx)
        if digest(result)!=p['query_sha256']:raise Failure(409,'快捷选项或原依据已变化，未自动替换。','version_conflict')
        option=next((v for v in result['data']['options'] if v['id']==p['option_id']),None)
        if option is None:raise Failure(409,'原选项当前不适用。','version_conflict')
        draft=option['registered_workflow_id']==WORKFLOWS['draft'];old=self.head(db,w,'draft',ctx['context']['conversation_id'])
        if draft:
            if p['expected_draft_version']!=old:raise Failure(409,'已有另一份草稿，保留原内容后重新核对。','version_conflict')
            if old:self.object(db,actor,w,old,'support_quick_reply_service')
        elif p['expected_draft_version'] is not None:raise Failure(422,'此业务服务不替换会话草稿。')
        if db.execute("SELECT count(*) FROM objects WHERE workspace=? AND kind='support_quick_reply_use'",(w,)).fetchone()[0]>=2000:raise Failure(413,'每空间最多2000条快捷使用记录。')
        ledger=self.service.artifact(db,w,encode(dict(query=p['query'],query_result=result,analysis=analysis,selected=option,previous_draft_version=old if draft else None)).encode(),'application/json',ctx['refs'])
        service=self.store.put(db,w,'support_quick_reply_service',dict(query=p['query'],query_sha256=p['query_sha256'],option=option,workflow_id=option['registered_workflow_id'],conversation_id=ctx['context']['conversation_id'],transcript_version=ctx['context']['transcript_version'],draft_text=option['draft_text'] if draft else None,previous_draft_version=old if draft else None,source_versions=ctx['refs']+[ledger['version']],artifact=ledger,created_at=now(),evaluation_only=True,automatic_reply=False,refund=False,real_handoff=False))
        if draft:db.execute('INSERT OR REPLACE INTO quick_reply_heads VALUES(?,?,?,?)',(w,'draft',ctx['context']['conversation_id'],encode(service['version'])))
        use=self.store.put(db,w,'support_quick_reply_use',dict(query=p['query'],query_sha256=p['query_sha256'],option=option,service_version=service['version'],conversation_id=ctx['context']['conversation_id'],source_versions=ctx['refs']+[ledger['version'],service['version']],artifact=ledger,created_at=now(),evaluation_only=True))
        return dict(use_version=use['version'],service_version=service['version'],workflow_id=option['registered_workflow_id'],draft_replaced=draft,automatic_reply=False,refund=False,real_handoff=False)
    def read(self,db,actor,w,kind,identifier):
        if kind not in ['use','service']:raise Failure(404,'快捷服务类型不可访问。','not_found')
        v,_=self.store.object(db,w,identifier,'support_quick_reply_'+kind);self.object(db,actor,w,v['version'],'support_quick_reply_'+kind);ctx=self.prepare(db,actor,w,v['query'],False);current=False
        try:self.prepare(db,actor,w,v['query'],True);current=True
        except Failure as error:
            if error.status!=409:raise
        service=v if kind=='service' else self.object(db,actor,w,v['service_version'],'support_quick_reply_service')
        if service['workflow_id']==WORKFLOWS['draft'] and self.head(db,w,'draft',service['conversation_id'])!=service['version']:current=False
        return dict(v,applicability='current' if current else 'historical',warning=WARNING)
    def service_context(self,db,actor,w,ref):
        self.contracts.definition('common.schema.json','VersionRef',ref);v=self.read(db,actor,w,'service',ref['id'])
        if v['version']!=ref or v['applicability']!='current':raise Failure(409,'业务服务输入已不是当前原话依据。','version_conflict')
        self.guard(db,actor,w,True)
        return dict(service=v,current_context=self.prepare(db,actor,w,v['query'])['conversation'],action='review_draft' if v['workflow_id']==WORKFLOWS['draft'] else 'prepare_handoff_review' if v['workflow_id']==WORKFLOWS['handoff'] else 'prepare_collaboration_review',review_required=True,automatic_reply=False,refund=False,real_handoff=False)
    def guard_reply(self,db,actor,w,value):
        use=self.read(db,actor,w,'use',value['use_version']['id']);service=self.read(db,actor,w,'service',value['service_version']['id'])
        if use['version']!=value['use_version'] or service['version']!=use['service_version'] or service['version']!=value['service_version'] or service['workflow_id']!=value['workflow_id']:raise Failure(409,'原使用回执与业务服务版本不同。','version_conflict')
        return value
    def artifact_access(self,db,actor,w,artifact):
        for row in db.execute("SELECT id FROM objects WHERE workspace=? AND kind='support_quick_reply_use' AND json_extract(body,'$.artifact.version.id')=?",(w,artifact['version']['id'])).fetchall():self.read(db,actor,w,'use',row[0])
