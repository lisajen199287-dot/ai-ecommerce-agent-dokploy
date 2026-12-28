"""Source/actor/rule-bound local state ledger and compact replay receipts."""
import json
from pathlib import Path
from .access import PolicyAccess
from .store import Failure,digest,encode,now,uid
from . import support_state


def definition():
    return dict(method='explicit-local-conversation-state-v1',allowed={k:dict(from_states=v[0],to_state=v[1]) for k,v in support_state.ALLOWED.items()},
        producer='deterministic_lifecycle_and_authenticated_intent_review',model_classification_verified=False,classifier_scope='explicit_local_NLI_candidates_require_operator_review',
        source_sha256={n:digest(Path(__file__).with_name(n).read_bytes()) for n in ['support_lifecycle.py','support_state.py']},
        maximum_events_per_conversation=support_state.MAX_EVENTS_PER_CONVERSATION,
        maximum_events_per_workspace=support_state.MAX_EVENTS_PER_WORKSPACE,
        maximum_commands_per_workspace=support_state.MAX_COMMANDS_PER_WORKSPACE)


class SupportLifecycle:
    def __init__(self,context):
        self.context=context;self.store=context.store;self.contracts=context.contracts

    def initialize(self):
        with self.store.connection() as db:
            db.executescript('''
                CREATE TABLE IF NOT EXISTS support_state_permissions(actor TEXT,workspace TEXT,active INTEGER NOT NULL,
                    PRIMARY KEY(actor,workspace));
                CREATE TABLE IF NOT EXISTS support_transitions(workspace TEXT,conversation TEXT,event_id TEXT,context TEXT,ref TEXT,
                    PRIMARY KEY(workspace,event_id),UNIQUE(workspace,context));
                CREATE TABLE IF NOT EXISTS support_transition_commands(workspace TEXT,actor TEXT,conversation TEXT,key TEXT,sha TEXT,receipt TEXT,
                    PRIMARY KEY(workspace,actor,conversation,key));
            ''')
        with self.store.transaction() as db:
            local=self.store.context(db)
            if not db.execute("SELECT 1 FROM settings WHERE key='local_support_state_bootstrap_v1'").fetchone():
                for workspace in local['workspaces']:
                    db.execute('INSERT OR IGNORE INTO support_state_permissions VALUES(?,?,1)',(local['actor'],workspace['id']))
                db.execute("INSERT INTO settings VALUES('local_support_state_bootstrap_v1','server-created-local-fixture-operator-only')")
            for workspace in local['workspaces']:
                w=workspace['id'];key='support_state_rule:'+w;row=db.execute('SELECT value FROM settings WHERE key=?',(key,)).fetchone();ref=json.loads(row[0]) if row else None
                if not ref or self.store.object(db,w,ref['id'],'support_lifecycle_rule',ref)[0]['definition']!=definition():
                    authority=PolicyAccess(self.store).authority(db,w)
                    value=self.store.put(db,w,'support_lifecycle_rule',dict(definition=definition(),usage_policy_ref=authority,input_versions=[authority],created_at=now()))
                    db.execute('INSERT OR REPLACE INTO settings VALUES(?,?)',(key,encode(value['version'])))
        self.context.lifecycle=self

    def guard(self,db,actor,w):
        self.context.guard(db,actor,w);PolicyAccess(self.store).guard(db,actor,w,'policy.review')
        if not db.execute('SELECT 1 FROM support_state_permissions WHERE actor=? AND workspace=? AND active=1',(actor,w)).fetchone():
            raise Failure(403,'当前本机身份没有客服状态复核能力。','forbidden')

    def rule(self,db,actor,w):
        self.context.guard(db,actor,w);row=db.execute('SELECT value FROM settings WHERE key=?',('support_state_rule:'+w,)).fetchone()
        if not row:raise Failure(503,'本机会话状态规则未配置。','capability_unverified')
        ref=json.loads(row[0]);self.context.lineage(db,actor,w,[ref]);return self.store.object(db,w,ref['id'],'support_lifecycle_rule',ref)[0]

    def setup(self,db,actor,w):
        rule=self.rule(db,actor,w)
        allowed=bool(db.execute('SELECT 1 FROM support_state_permissions WHERE actor=? AND workspace=? AND active=1',(actor,w)).fetchone()
            and db.execute("SELECT 1 FROM policy_permissions WHERE actor=? AND workspace=? AND capability='policy.review' AND active=1",(actor,w)).fetchone())
        return dict(rule_version=rule['version'],definition=rule['definition'],model_classification_verified=False,can_review=allowed,
            meaning='本机生命周期、人工复核与固定神经意图候选分别留存来源；模型质量、自动回复、处理权及厂商同步未核验。')

    def evidence(self,db,w,identifier,message_ids,transcript):
        if len(set(message_ids))!=len(message_ids):raise Failure(422,'触发原话编号不能重复。')
        available={v['id'] for v in transcript['input_versions']};result=[];raw=[]
        for message_id in message_ids:
            if message_id not in available:raise Failure(409,'触发原话不属于固定会话版本。','version_conflict')
            value=self.store.object(db,w,message_id,'support_raw_message')[0]
            if value['conversation_id']!=identifier:raise Failure(404,'原话不属于当前会话。','not_found')
            text=value['payload']['text'];source=self.context.source_ref(value)
            result.append(dict(source=source,field='text',position=dict(start=0,end=len(text.encode('utf-16-le'))//2,offset_unit='utf16_code_unit')));raw.append(value)
        return result,raw

    def prepare(self,db,actor,w,identifier,previous,messages,transcript,command,reason,source,actor_id,rule=None,topic=None,intent=None):
        rule=rule or self.rule(db,actor,w);old=support_state.projection(previous) if previous else None
        prior_event=None
        if previous and previous.get('state_event_id'):
            row=db.execute('SELECT ref FROM support_transitions WHERE workspace=? AND event_id=? AND context=?',(w,previous['state_event_id'],previous['version']['id'])).fetchone()
            if not row:raise Failure(409,'上一状态事件索引缺失。','version_conflict')
            prior_event=json.loads(row[0]);self.event(db,actor,w,prior_event)
        if command in ['import','ingest_messages']:
            observed=next((m['text'][:160] for m in reversed(messages) if m['visibility']=='public' and m['sender']=='consumer' and m['text'].strip()),None)
            state=support_state.arrived(old,observed,any(m['visibility']=='public' and m['sender']=='consumer' for m in messages))
        else:state=support_state.transition(old,command,topic,intent)
        evidence,raw=self.evidence(db,w,identifier,[m['id'] for m in messages],transcript)
        occurred={v['payload']['occurred_at'] for v in raw}
        source_at=dict(state='known',value=next(iter(occurred))) if source=='verified_adapter' and len(occurred)==1 else dict(state='unknown',value=None,reason='本机复核不是渠道发生事件，或本批原话没有单一来源发生时间；各原话时间单独保留。')
        event_id=uid();recorded=now()
        if intent is not None:state['intent_review_event_id']=event_id
        if previous:state['legacy_history_unverified']=old.get('legacy_history_unverified',old['tracking'].startswith('legacy_'))
        state['tracking']='owned_local_state_only'
        payload=dict(conversation_id=identifier,previous_conversation_version=previous['version'] if previous else None,
            command=command,previous_lifecycle=old['lifecycle'] if old else None,next_lifecycle=state['lifecycle'],
            previous_topic=old['topic'] if old else None,next_topic=state['topic'],
            previous_intent=old['intent_state'] if old else None,next_intent=state['intent_state'],
            trigger_message_ids=[m['id'] for m in messages],source=source,actor_id=actor_id,recorded_at=recorded,
            source_occurred_at=source_at,reason=reason,rule_version=rule['version'],evidence=evidence)
        if command in support_state.HANDOFF_OWNERSHIP:
            payload.update(previous_ownership=old['ownership'],next_ownership=state['ownership'])
        return dict(event_id=event_id,payload=payload,state_projection=state,rule=rule['version'],previous_event=prior_event)

    def augment(self,db,w,body,pending):
        body=dict(body,state_projection=pending['state_projection'],state_event_id=pending['event_id'],
            state_transition_sha=digest(pending['payload']),state_rule_version=pending['rule'])
        refs=list(body['input_versions'])+[pending['rule']]
        if pending['previous_event']:refs.append(pending['previous_event'])
        intent=pending['state_projection'].get('intent_state')
        if intent and intent['source']=='model_output':refs.append(intent['classification_version'])
        review=pending['state_projection'].get('intent_review_event_id')
        if review and review!=pending['event_id']:
            row=db.execute('SELECT ref FROM support_transitions WHERE workspace=? AND event_id=?',(w,review)).fetchone()
            if not row:raise Failure(409,'原意图复核事件不可用；未猜测来源。','version_conflict')
            refs.append(json.loads(row[0]))
        body['input_versions']=list({encode(v):v for v in refs}.values());return body

    def record(self,db,actor,w,ctx,pending):
        count=db.execute('SELECT count(*) FROM support_transitions WHERE workspace=? AND conversation=?',(w,ctx['conversation_id'])).fetchone()[0]
        if count>=support_state.MAX_EVENTS_PER_CONVERSATION or db.execute('SELECT count(*) FROM support_transitions WHERE workspace=?',(w,)).fetchone()[0]>=support_state.MAX_EVENTS_PER_WORKSPACE:
            raise Failure(413,'本机状态事件达到单会话1200/单空间3000上限；本次原话与状态整批未写入。')
        payload=dict(pending['payload'],conversation_version=ctx['version']);refs=[ctx['version'],pending['rule']]
        if payload['previous_conversation_version']:refs.append(payload['previous_conversation_version'])
        value=self.store.put(db,w,'support_transition',dict(event_id=pending['event_id'],payload=payload,input_versions=refs,created_at=payload['recorded_at']))
        public=dict(payload,version=value['version']);self.contracts.definition('common.schema.json','ConversationTransition',public)
        db.execute('INSERT INTO support_transitions VALUES(?,?,?,?,?)',(w,ctx['conversation_id'],pending['event_id'],ctx['version']['id'],encode(value['version'])))
        return public

    def event(self,db,actor,w,ref,cache=None):
        self.context.lineage(db,actor,w,[ref],cache);value=self.store.object(db,w,ref['id'],'support_transition',ref)[0];payload=value['payload'];ctx=self.store.object(db,w,payload['conversation_version']['id'],'support_context',payload['conversation_version'])[0]
        base={k:v for k,v in payload.items() if k!='conversation_version'}
        if (ctx.get('state_event_id')!=value['event_id'] or ctx.get('state_transition_sha')!=digest(base)
                or ctx.get('state_rule_version')!=payload['rule_version'] or ctx['conversation_id']!=payload['conversation_id']
                or ctx.get('previous_version')!=payload['previous_conversation_version']):
            raise Failure(409,'状态事件与固定上下文依据不同。','version_conflict')
        state=support_state.projection(ctx)
        if payload['command'] in support_state.HANDOFF_OWNERSHIP:
            expected=support_state.HANDOFF_OWNERSHIP[payload['command']]
            if payload.get('previous_ownership') not in expected[0] or payload.get('next_ownership')!=(expected[1] or payload.get('previous_ownership')) or state['ownership']!=payload.get('next_ownership'):
                raise Failure(409,'接续状态事件与原处理权不同。','version_conflict')
        if state.get('intent_state',{} ) and state['intent_state']['source']=='model_output':
            from .intent_classifications import IntentClassifications
            IntentClassifications(self.store,self.contracts,self.context).validate_state(db,actor,w,state['intent_state'])
        if any(payload[k]!=state[n] for k,n in [('next_lifecycle','lifecycle'),('next_topic','topic'),('next_intent','intent_state')]):
            raise Failure(409,'状态事件投影与固定上下文不同。','version_conflict')
        if payload['previous_conversation_version']:
            previous=self.store.object(db,w,payload['previous_conversation_version']['id'],'support_context',payload['previous_conversation_version'])[0]
            prior=support_state.projection(previous)
            if payload['command'] in support_state.HANDOFF_OWNERSHIP and prior['ownership']!=payload['previous_ownership']:
                raise Failure(409,'接续事件的原处理权与上一版本不同。','version_conflict')
            if previous['conversation_id']!=ctx['conversation_id'] or any(payload[k]!=prior[n] for k,n in [('previous_lifecycle','lifecycle'),('previous_topic','topic'),('previous_intent','intent_state')]):
                raise Failure(409,'状态事件的原阶段、主题或意图与上一版本不同。','version_conflict')
        transcript=self.store.object(db,w,ctx['transcript_version']['id'],'support_transcript',ctx['transcript_version'])[0]
        evidence,_=self.evidence(db,w,ctx['conversation_id'],payload['trigger_message_ids'],transcript)
        if payload['evidence']!=evidence:raise Failure(409,'状态事件的原话引用不同。','version_conflict')
        result=dict(payload,version=value['version']);self.contracts.definition('common.schema.json','ConversationTransition',result);return result

    def index_ref(self,db,w,ctx):
        row=db.execute('SELECT ref FROM support_transitions WHERE workspace=? AND event_id=? AND context=?',(w,ctx['state_event_id'],ctx['version']['id'])).fetchone()
        if not row:raise Failure(409,'状态事件索引缺失；未返回不完整上下文。','version_conflict')
        ref=json.loads(row[0]);value=self.store.object(db,w,ref['id'],'support_transition',ref)[0];payload=value['payload'];state=support_state.projection(ctx)
        if (value['event_id']!=ctx['state_event_id'] or payload['conversation_version']!=ctx['version']
                or payload['conversation_id']!=ctx['conversation_id'] or payload['previous_conversation_version']!=ctx.get('previous_version')
                or payload['rule_version']!=ctx['state_rule_version']
                or digest({k:v for k,v in payload.items() if k!='conversation_version'})!=ctx['state_transition_sha']
                or any(payload[k]!=state[n] for k,n in [('next_lifecycle','lifecycle'),('next_topic','topic'),('next_intent','intent_state')])):
            raise Failure(409,'状态事件与请求的固定上下文绑定不同。','version_conflict')
        return ref

    def fields(self,db,actor,w,ctx,cache=None):
        state=support_state.projection(ctx);latest=None
        if ctx.get('state_event_id'):
            row=db.execute('SELECT ref FROM support_transitions WHERE workspace=? AND event_id=? AND context=?',(w,ctx['state_event_id'],ctx['version']['id'])).fetchone()
            if not row:raise Failure(409,'状态事件记录缺失；未返回不完整投影。','version_conflict')
            ref=json.loads(row[0]);event=self.event(db,actor,w,ref,cache)
            if event['conversation_version']!=ctx['version'] or event['conversation_id']!=ctx['conversation_id']:
                raise Failure(409,'状态事件索引不属于请求的固定上下文。','version_conflict')
            latest=ref
        return dict(support_state.public_fields(state),latest_transition=latest)

    def result(self,db,actor,w,identifier,receipt):
        conversation,_=self.context.read(db,actor,w,identifier,receipt['context_version']['id'])
        event=self.event(db,actor,w,receipt['event_version']);data=dict(conversation=conversation,previous_version=receipt['previous_version'],transition=event)
        value=dict(requirement_id='REQ-041',operation_id='transitionConversation',data=data)
        self.contracts.definition('support.schemas.json','transitionConversationResult',value)
        if len(encode(value).encode())>8*1024*1024-1024:raise Failure(413,'完整状态回执超过本机8MiB上限；本次未发布截断结果。')
        return value

    def transition(self,db,actor,w,identifier,payload,key):
        self.contracts.input('transitionConversation',payload);self.contracts.definition('common.schema.json','Id',identifier);self.guard(db,actor,w)
        if not isinstance(key,str) or not 1<=len(key)<=200:raise Failure(422,'需要不超过200字符的Idempotency-Key。')
        fingerprint=digest(payload);cached=db.execute('SELECT sha,receipt FROM support_transition_commands WHERE workspace=? AND actor=? AND conversation=? AND key=?',(w,actor,identifier,key)).fetchone()
        if cached:
            if cached['sha']!=fingerprint:raise Failure(409,'原状态操作标识对应的输入已改变。','idempotency_conflict')
            receipt=json.loads(cached['receipt'])
            if receipt.get('state')=='stopped_before_recorded':raise Failure(409,'本次状态操作已在记录前停止，原阶段没有因本次操作改变。','version_conflict')
            return self.result(db,actor,w,identifier,receipt)
        self.command_capacity(db,w)
        conversation,previous=self.context.read(db,actor,w,identifier);rule=self.rule(db,actor,w)
        if payload['expected_version']!=previous['version'] or payload['rule_version']!=rule['version']:
            raise Failure(409,'会话或固定状态规则已改变；请核对最新版本。','version_conflict')
        transcript=self.store.object(db,w,previous['transcript_version']['id'],'support_transcript',previous['transcript_version'])[0]
        ids=payload['trigger_message_ids'];evidence,raw=self.evidence(db,w,identifier,ids,transcript)
        latest=next((m for m in reversed(conversation['messages']) if m['visibility']=='public' and m['sender']=='consumer'),None)
        if not latest or latest['id'] not in ids or any(v['payload']['sender']!='consumer' or v['payload']['visibility']!='public' for v in raw):
            raise Failure(409,'状态复核需包含最新顾客公开原话；内部备注或坐席回复不能代替。','version_conflict')
        update=payload.get('intent_update');intent=None
        if update:
            if update['mode']=='use_classification':
                state=db.execute("SELECT value FROM settings WHERE key='intent_runtime'").fetchone()
                if not state or not json.loads(state[0])['enabled']:raise Failure(503,'本机意图分类未配置；没有降级为人工或虚构模型结果。','capability_unverified')
                from .intent_classifications import IntentClassifications
                intent=IntentClassifications(self.store,self.contracts,self.context).for_transition(db,actor,w,update['classification_version'],previous,ids)
            else:intent=dict(labels=update['labels'],source='operator_review',model_version=None,classification_version=None,trigger_message_ids=ids,current=True,evidence=evidence)
        if not payload['reason'].strip():raise Failure(422,'填写实际复核原因。')
        messages=[next(m for m in conversation['messages'] if m['id']==i) for i in ids]
        pending=self.prepare(db,actor,w,identifier,previous,messages,transcript,payload['command'],payload['reason'],'operator_review',actor,rule,payload.get('topic'),intent)
        body={k:v for k,v in previous.items() if k!='version'};body.update(previous_version=previous['version'],created_at=pending['payload']['recorded_at'])
        body=self.augment(db,w,body,pending);ctx=self.store.put(db,w,'support_context',body,origin=self.store.origin(db,w,previous['version']['id']),revision=previous['version']['revision']+1)
        event=self.record(db,actor,w,ctx,pending);db.execute('UPDATE support_heads SET ref=? WHERE workspace=? AND connection=? AND conversation=?',(encode(ctx['version']),w,ctx['connection_id'],identifier))
        receipt=dict(context_version=ctx['version'],event_version=event['version'],previous_version=previous['version']);result=self.result(db,actor,w,identifier,receipt)
        db.execute('INSERT INTO support_transition_commands VALUES(?,?,?,?,?,?)',(w,actor,identifier,key,fingerprint,encode(receipt)));self.store.audit(db,actor,w,'support.lifecycle_transition',ctx['version']['id']);return result

    @staticmethod
    def command_capacity(db,w):
        if db.execute('SELECT count(*) FROM support_transition_commands WHERE workspace=?',(w,)).fetchone()[0]>=support_state.MAX_COMMANDS_PER_WORKSPACE:
            raise Failure(413,'本机空间4000条状态命令上限，原幂等和停止记录未清除。')

    def stop(self,db,actor,w,identifier,key,payload):
        self.contracts.input('transitionConversation',payload);self.contracts.definition('common.schema.json','Id',identifier);self.guard(db,actor,w)
        if not isinstance(key,str) or not 1<=len(key)<=200:raise Failure(422,'需要原状态操作标识。')
        fingerprint=digest(payload);row=db.execute('SELECT sha,receipt FROM support_transition_commands WHERE workspace=? AND actor=? AND conversation=? AND key=?',(w,actor,identifier,key)).fetchone()
        if row:
            if row['sha']!=fingerprint:raise Failure(409,'停止请求与原命令内容不同。','idempotency_conflict')
            stopped=json.loads(row['receipt']).get('state')=='stopped_before_recorded'
            return dict(state='stopped_before_recorded' if stopped else 'already_recorded',original_key=key,can_create_another=stopped,
                meaning='原标识已封存，晚到的同一次请求不能记录事件。' if stopped else '原命令已经记录；本操作没有撤回任何状态，请重查原回执。')
        self.command_capacity(db,w)
        db.execute('INSERT INTO support_transition_commands VALUES(?,?,?,?,?,?)',(w,actor,identifier,key,fingerprint,encode(dict(state='stopped_before_recorded',stopped_at=now()))));self.store.audit(db,actor,w,'support.lifecycle_command_stopped',key)
        return dict(state='stopped_before_recorded',original_key=key,can_create_another=True,meaning='原标识已封存，晚到的同一次请求不能记录事件。')

    def history(self,db,actor,w,identifier,version=None,limit=20,cursor=None):
        self.context.guard(db,actor,w);self.contracts.definition('common.schema.json','Id',identifier)
        if not 1<=limit<=100 or version is not None and version<1 or cursor is not None and len(cursor)>2000:
            raise Failure(422,'状态轨迹分页参数无效。')
        heads=db.execute('SELECT ref FROM support_heads WHERE workspace=? AND conversation=?',(w,identifier)).fetchall()
        if len(heads)!=1:raise Failure(404,'会话或实例不明确。','not_found')
        head=json.loads(heads[0][0]);scope=encode(dict(collection='support_state_transitions',conversation=identifier,requested_version=version,limit=limit))
        page=None
        if cursor:
            page=self.store.page(db,actor,w,scope,[],head,limit,cursor);fixed=page['page']['snapshot_version']
        elif version is None:fixed=head
        else:
            values=db.execute("SELECT body FROM objects WHERE workspace=? AND kind='support_context' AND json_extract(body,'$.conversation_id')=? AND json_extract(body,'$.version.revision')=?",(w,identifier,version)).fetchall()
            if len(values)!=1:raise Failure(409,'指定修订不存在或旧版历史修订号不唯一；请在原话历史使用完整版本引用。','version_conflict')
            fixed=json.loads(values[0][0])['version']
        _,snapshot=self.context.read(db,actor,w,identifier,fixed['id'])
        if snapshot['version']!=fixed:raise Failure(409,'分页固定上下文摘要不同。','version_conflict')
        chain=[];seen=set();ref=fixed;cache=set()
        while ref:
            if ref['id'] in seen or len(seen)>=3001:raise Failure(409,'状态轨迹的上下文链重复或超限；未读取前缀。','version_conflict')
            seen.add(ref['id']);self.context.lineage(db,actor,w,[ref],cache);ctx=self.store.object(db,w,ref['id'],'support_context',ref)[0]
            if ctx['conversation_id']!=identifier:raise Failure(409,'历史上下文链跨会话。','version_conflict')
            if ctx.get('state_event_id'):
                row=db.execute('SELECT ref FROM support_transitions WHERE workspace=? AND event_id=? AND context=?',(w,ctx['state_event_id'],ctx['version']['id'])).fetchone()
                if not row:raise Failure(409,'原状态事件索引缺失。','version_conflict')
                event=self.event(db,actor,w,json.loads(row[0]),cache)
                if event['conversation_version']!=ctx['version']:raise Failure(409,'历史事件不属于原上下文。','version_conflict')
                chain.append(event)
            ref=ctx.get('previous_version')
        events=list(reversed(chain));by_id={v['version']['id']:v for v in events};ids=list(by_id)
        if page is None:page=self.store.page(db,actor,w,scope,ids,fixed,limit,cursor)
        if any(i not in by_id for i in page['items']):raise Failure(409,'分页原事件已不可访问，先重新核对轨迹。','version_conflict')
        result=dict(items=[by_id[i] for i in page['items']],page=page['page']);self.contracts.definition('auxiliary.schemas.json','listConversationTransitionsResult',result);return result

    def service_context(self,db,actor,w,identifier,expected=None):
        conversation,ctx=self.context.read(db,actor,w,identifier)
        if expected is not None:
            self.contracts.definition('common.schema.json','Id',expected)
            if expected!=ctx['version']['id']:raise Failure(409,'后续服务引用的上下文已改变，未使用旧状态。','version_conflict')
        state=support_state.projection(ctx);tracked=state['tracking']=='owned_local_state_only'
        result=dict(context_version=ctx['version'],latest_transition=conversation['latest_transition'],
            lifecycle=conversation['lifecycle'],ownership=conversation['ownership'],assistant_frozen=conversation['assistant_frozen'],
            topic=conversation['topic'],intent_state=conversation['intent_state'],state_rule_version=ctx.get('state_rule_version'),
            can_prepare_manual_reply=tracked and conversation['lifecycle']=='active' and not conversation['assistant_frozen'],
            automatic_reply_allowed=False,model_classification_verified=False,legacy_history_unverified=state.get('legacy_history_unverified',not tracked),
            meaning='本机后续服务读取的固定状态；人工意图复核不是模型识别，closed/closing不证明问题已解决，自动回复及真实处理权另行核验。')
        intent=conversation.get('intent_state')
        if intent and intent['source']=='model_output':
            from .intent_classifications import IntentClassifications
            lib=IntentClassifications(self.store,self.contracts,self.context);lib.validate_state(db,actor,w,intent);value=self.store.object(db,w,intent['classification_version']['id'],'support_intent_classification',intent['classification_version'])[0]
            result['model_classification_applicability']='same_transcript_current_model_policy' if lib.applicable(db,w,value,ctx) and intent['current'] else 'historical'
        else:result['model_classification_applicability']='none'
        result['meaning']='本机后续服务读取固定状态；人工标签与神经模型候选分别保留原来源，需人工核对，未知行为历史不补造，自动回复未开放。'
        self.store.audit(db,actor,w,'support.service_state_consumed',ctx['version']['id']);return result
