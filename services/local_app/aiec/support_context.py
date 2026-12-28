"""Signed fixture ingress and immutable source-quoted multi-turn context."""
import json
from pathlib import Path
from .access import PolicyAccess
from .conditions import instant
from .service import Service
from .store import Failure,digest,encode,now,uid
from .support_adapter import authenticate,descriptor,load_profile,PROTOCOL,MAX_BYTES
from . import support_compute

CAPABILITIES=('support.read','support.ingest_fixture','support.draft')


def implementation():
    return dict(method=support_compute.METHOD,source_sha256={n:digest(Path(__file__).with_name(n).read_bytes())
        for n in ['support_context.py','support_compute.py','support_adapter.py','support_state.py']})


class SupportContext:
    def __init__(self,store,contracts,profile_file=None):
        self.store,self.contracts,self.profile_file=store,contracts,profile_file
        self.access=PolicyAccess(store);self.service=Service(store,contracts);self.lifecycle=None;self.history=None

    def initialize(self):
        config=load_profile(self.profile_file)
        with self.store.connection() as db:
            db.executescript('''
                CREATE TABLE IF NOT EXISTS support_permissions(actor TEXT,workspace TEXT,capability TEXT,active INTEGER NOT NULL,
                    PRIMARY KEY(actor,workspace,capability));
                CREATE TABLE IF NOT EXISTS support_connections(id TEXT PRIMARY KEY,workspace TEXT,org TEXT,adapter TEXT,ref TEXT,active INTEGER NOT NULL);
                CREATE TABLE IF NOT EXISTS support_heads(workspace TEXT,connection TEXT,conversation TEXT,ref TEXT,
                    PRIMARY KEY(workspace,connection,conversation));
                CREATE TABLE IF NOT EXISTS support_message_index(workspace TEXT,connection TEXT,conversation TEXT,external_id TEXT,event_id TEXT,ref TEXT,sha TEXT,
                    PRIMARY KEY(workspace,connection,conversation,external_id),UNIQUE(workspace,connection,conversation,event_id));
                CREATE TABLE IF NOT EXISTS support_event_aliases(workspace TEXT,connection TEXT,conversation TEXT,event_id TEXT,external_id TEXT,sha TEXT,observed_at TEXT,
                    PRIMARY KEY(workspace,connection,conversation,event_id));
                CREATE TABLE IF NOT EXISTS support_ingest_commands(workspace TEXT,adapter TEXT,operation TEXT,key TEXT,sha TEXT,reply TEXT,
                    PRIMARY KEY(workspace,adapter,operation,key));
            ''')
        with self.store.transaction() as db:
            context=self.store.context(db)
            if not db.execute("SELECT 1 FROM settings WHERE key='local_support_bootstrap_v1'").fetchone():
                for w in context['workspaces']:
                    self.access.authority(db,w['id'])
                    for capability in CAPABILITIES:db.execute('INSERT OR IGNORE INTO support_permissions VALUES(?,?,?,1)',(context['actor'],w['id'],capability))
                db.execute("INSERT INTO settings VALUES('local_support_bootstrap_v1','server-created-local-fixture-operator-only')")
            for w in context['workspaces']:
                key='support_processor:'+w['id'];row=db.execute('SELECT value FROM settings WHERE key=?',(key,)).fetchone();ref=json.loads(row[0]) if row else None
                if not ref or self.store.object(db,w['id'],ref['id'],'support_processor',ref)[0]['definition']!=implementation():
                    value=self.store.put(db,w['id'],'support_processor',dict(definition=implementation(),created_at=now()))
                    db.execute('INSERT OR REPLACE INTO settings VALUES(?,?)',(key,encode(value['version'])))
            for binding in config['bindings'] if config else []:
                w=binding['workspace_id'];row=db.execute('SELECT org FROM workspaces WHERE id=?',(w,)).fetchone()
                if not row or row[0]!=binding['organization_id']:raise Failure(503,'适配器组织/空间配置不一致，未安装。','capability_unverified')
                connection=db.execute('SELECT * FROM support_connections WHERE id=?',(binding['connection_id'],)).fetchone()
                definition=dict(binding,adapter_id=config['adapter_id'],platform='http',fixture_only=True,vendor_verified=False)
                if connection:
                    saved=self.store.object(db,w,json.loads(connection['ref'])['id'],'support_connection')[0]
                    if saved['definition']!=definition:raise Failure(409,'本机实例身份已改变；旧实例未自动迁移。','version_conflict')
                    continue
                authority=self.access.authority(db,w);value=self.store.put(db,w,'support_connection',dict(definition=definition,usage_policy_ref=authority,input_versions=[authority],created_at=now()))
                db.execute('INSERT INTO support_connections VALUES(?,?,?,?,?,1)',(binding['connection_id'],w,binding['organization_id'],config['adapter_id'],encode(value['version'])))

    def guard(self,db,actor,w,capability='support.read'):
        self.store.authorize(db,actor,w);authority=self.access.authority(db,w)
        if capability not in CAPABILITIES or not db.execute('SELECT 1 FROM support_permissions WHERE actor=? AND workspace=? AND capability=? AND active=1',(actor,w,capability)).fetchone():
            raise Failure(403,'当前本机身份没有此客服测试能力。','forbidden')
        return authority

    def setup(self,db,actor,w):
        authority=self.guard(db,actor,w);config=load_profile(self.profile_file)
        binding=next((v for v in config['bindings'] if v['workspace_id']==w),None) if config else None
        if binding:self.connection(db,w,binding['connection_id'])
        return dict(state_tracking=self.lifecycle.setup(db,actor,w) if self.lifecycle else None,history_available=self.history is not None,evaluation_only=True,usage_policy_ref=authority,fixture_adapter=descriptor(dict(config,bindings=[binding])) if binding else None,
            zendesk_vendor_verified=False,maximum_messages_per_ingest=100,maximum_messages_per_conversation=1000,
            meaning='仅本机测试传输与未核验上传观察；真实Zendesk来源、消费者身份和生产用途另行核验。')

    def authenticate(self,path,method,raw,headers):
        for name in ['X-AIEC-Support-Adapter','X-AIEC-Support-Signature','Idempotency-Key']:
            if len(headers.getlist(name))!=1:raise Failure(403,'需要唯一的已核验适配器签名；运营会话不能代替来源认证。','forbidden')
        return authenticate(path,method,raw,headers,self.profile_file)

    def fixture_input(self,db,actor,w,payload,key):
        self.guard(db,actor,w,'support.ingest_fixture')
        if (not isinstance(payload,dict) or set(payload)!={'conversation_id','ingestion','confirmed'}
                or payload['confirmed'] is not True or not isinstance(key,str) or not 1<=len(key)<=200):
            raise Failure(422,'先核对明确虚构消息并保留同一次接入标识。')
        self.contracts.definition('common.schema.json','Id',payload['conversation_id'])
        self.contracts.input('ingestConversationMessages',payload['ingestion'])
        config=load_profile(self.profile_file)
        binding=next((v for v in config['bindings'] if v['workspace_id']==w),None) if config else None
        if not binding or binding['connection_id']!=payload['ingestion']['connection_id']:
            raise Failure(403,'当前经营空间未登记此本机适配器实例。','forbidden')
        _,connection=self.connection(db,w,binding['connection_id']);self.lineage(db,actor,w,[connection['version']])
        return config

    def connection(self,db,w,identifier):
        row=db.execute('SELECT * FROM support_connections WHERE id=? AND workspace=? AND active=1',(identifier,w)).fetchone()
        if not row:raise Failure(404,'客服实例不可访问。','not_found')
        actual=db.execute('SELECT org FROM workspaces WHERE id=?',(w,)).fetchone()
        if not actual or row['org']!=actual[0]:raise Failure(403,'客服实例的组织绑定未核验。','forbidden')
        ref=json.loads(row['ref']);value=self.store.object(db,w,ref['id'],'support_connection',ref)[0]
        return row,value

    def lineage(self,db,actor,w,refs,seen=None):
        self.guard(db,actor,w);pending=list(refs);seen=set() if seen is None else seen
        while pending:
            ref=pending.pop();key=encode(ref)
            if key in seen:continue
            seen.add(key)
            if len(seen)>16384:raise Failure(413,'客服依据链超过本机16384项上限，未读取前缀。')
            value,content=self.store.object(db,w,ref['id'],version=ref)
            row=db.execute('SELECT kind FROM objects WHERE id=?',(ref['id'],)).fetchone()
            if self.history and row[0] in ['support_history_retention','support_history_access']:
                self.history.policy(db,actor,w,row[0].removeprefix('support_history_'),ref)
            if content is not None:
                if digest(content)!=ref['sha256'] or value.get('byte_length')!=len(content) or value.get('download_state')!='ready':raise Failure(409,'客服附件与原固定内容不同。','version_conflict')
                if value.get('expires_at') and instant(value['expires_at'])<=instant(now()):raise Failure(409,'客服依据附件已到期。','version_conflict')
            elif row[0].startswith('support_') or row[0]=='authority':
                if digest({k:v for k,v in value.items() if k!='version'})!=ref['sha256']:raise Failure(409,'客服固定依据摘要不同。','version_conflict')
            if self.store.origin(db,w,ref['id']) not in ['unverified_upload','fictional','first_party','vendor_sample','vendor_test_api']:raise Failure(403,'客服依据来源已撤回。','policy_unconfirmed')
            pending+=value.get('input_versions',[])+value.get('source_versions',[])
            if self.lifecycle and row[0]=='support_context' and value.get('state_event_id'):
                pending.append(self.lifecycle.index_ref(db,w,value))
            elif self.lifecycle and row[0]=='support_context' and 'state_projection' in value:
                raise Failure(409,'本机状态投影缺少事件依据；未用展示值代替有效状态。','version_conflict')
            pending += [v['version'] for v in value.get('payload',{}).get('attachments',[])]

    def processor(self,db,w):
        row=db.execute('SELECT value FROM settings WHERE key=?',('support_processor:'+w,)).fetchone()
        return self.store.object(db,w,json.loads(row[0])['id'],'support_processor',json.loads(row[0]))[0]

    @staticmethod
    def source_ref(v):
        return dict(id=v['version']['id'],version=v['version'],origin='unverified_upload',evidence_type='api_response',external=v['payload']['external'],observed_at=v['received_at'],retention='approved_persistent',policy_ref=v['usage_policy_ref'])

    def raw_messages(self,db,w,transcript):
        refs=transcript['input_versions'];values=[self.store.object(db,w,r['id'],'support_raw_message',r)[0] for r in refs]
        return [dict(id=v['version']['id'],external=v['payload']['external'],conversation_id=v['conversation_id'],sender=v['payload']['sender'],visibility=v['payload']['visibility'],text=v['payload']['text'],attachments=v['payload']['attachments'],occurred_at=v['payload']['occurred_at'],received_at=v['received_at'],source=self.source_ref(v)) for v in values]

    def provenance(self,db,w,ctx):
        authority=self.access.authority(db,w);inputs=[]
        for ref in [ctx['transcript_version'],ctx['connection_version']]:
            value=self.store.object(db,w,ref['id'],version=ref)[0]
            origin='first_party' if ref==ctx['connection_version'] else 'unverified_upload'
            inputs.append(dict(id=ref['id'],version=ref,origin=origin,evidence_type='fixture',external=None,
                observed_at=value['created_at'],retention='approved_persistent',policy_ref=authority))
        return dict(inputs=inputs,as_of=ctx['created_at'],rule_version=ctx['processing_version'],model_version=None,
            gaps=['仅本机测试传输，内容来源为接入时未核验状态；当前来源与权限仍逐次检查。',
                  '消费者/订单归属、语义主题和真实处理权未核验。'])

    def read(self,db,actor,w,identifier,version_id=None):
        self.contracts.definition('common.schema.json','Id',identifier);self.guard(db,actor,w)
        if version_id:
            ctx=self.store.object(db,w,version_id,'support_context')[0]
            if ctx['conversation_id']!=identifier:raise Failure(404,'该上下文不属于当前会话。','not_found')
        else:
            rows=db.execute('SELECT ref FROM support_heads WHERE workspace=? AND conversation=?',(w,identifier)).fetchall()
            if len(rows)!=1:raise Failure(404,'会话或实例不明确，未猜测跨实例身份。','not_found')
            ref=json.loads(rows[0][0]);ctx=self.store.object(db,w,ref['id'],'support_context',ref)[0]
        self.connection(db,w,ctx['connection_id']);cache=set();self.lineage(db,actor,w,[ctx['version']],cache)
        transcript=self.store.object(db,w,ctx['transcript_version']['id'],'support_transcript',ctx['transcript_version'])[0];messages=self.raw_messages(db,w,transcript)
        value=dict(version=ctx['version'],workspace_id=w,connection_id=ctx['connection_id'],consumer_id=ctx['consumer_id'],lifecycle='active' if messages else 'new',ownership='assistant',assistant_frozen=False,messages=messages,provenance=self.provenance(db,w,ctx),topic=ctx['observations']['topic']['value'] if ctx['observations']['topic'] else '主题待核验',intent_state=None,latest_transition=None)
        if self.lifecycle:value.update(self.lifecycle.fields(db,actor,w,ctx,cache))
        self.contracts.definition('common.schema.json','Conversation',value)
        if len(encode(value).encode())>MAX_BYTES-131072:raise Failure(413,'完整会话及状态超过本机8MiB上限；未读取截断内容。')
        return value,ctx

    def ingest(self,db,w,identifier,payload,key,config,raw):
        self.contracts.input('ingestConversationMessages',payload);self.contracts.definition('common.schema.json','Id',identifier)
        if not key or len(key)>200:raise Failure(422,'需要不超过200字符的Idempotency-Key。')
        binding=next((v for v in config['bindings'] if v['workspace_id']==w and v['connection_id']==payload['connection_id']),None)
        if not binding:raise Failure(403,'适配器未绑定此经营空间和实例。','forbidden')
        actor=self.store.context(db)['actor'];authority=self.guard(db,actor,w,'support.ingest_fixture');_,connection=self.connection(db,w,payload['connection_id'])
        if connection['definition']['adapter_id']!=config['adapter_id']:raise Failure(403,'当前适配器与固定实例不同。','forbidden')
        self.lineage(db,actor,w,[connection['version']]);operation=payload['connection_id']+':'+identifier;sha=digest(payload)
        cached=db.execute('SELECT * FROM support_ingest_commands WHERE workspace=? AND adapter=? AND operation=? AND key=?',(w,config['adapter_id'],operation,key)).fetchone()
        if cached:
            if cached['sha']!=sha:raise Failure(409,'相同接入标识的消息已改变。','idempotency_conflict')
            receipt=json.loads(cached['reply']);conversation,_=self.read(db,actor,w,identifier,receipt['context_version']['id'])
            return dict(requirement_id='REQ-040',operation_id='ingestConversationMessages',data=dict(conversation=conversation,accepted=receipt['accepted'],duplicates=receipt['duplicates']))
        if db.execute('SELECT count(*) FROM support_ingest_commands WHERE workspace=?',(w,)).fetchone()[0]>=2000:raise Failure(413,'本机接入命令已到2000条上限；原幂等记录未清除。')
        head=db.execute('SELECT ref FROM support_heads WHERE workspace=? AND connection=? AND conversation=?',(w,payload['connection_id'],identifier)).fetchone();ref=json.loads(head[0]) if head else None
        if ref!=payload['expected_version']:raise Failure(409,'会话版本已改变；原消息未覆盖。','version_conflict')
        if ref is None and db.execute('SELECT count(*) FROM support_heads WHERE workspace=?',(w,)).fetchone()[0]>=50:raise Failure(413,'本机空间最多50组会话；原历史未清除。')
        previous=self.store.object(db,w,ref['id'],'support_context',ref)[0] if ref else None
        if previous:self.lineage(db,actor,w,[ref])
        old_transcript=self.store.object(db,w,previous['transcript_version']['id'],'support_transcript',previous['transcript_version'])[0] if previous else dict(input_versions=[])
        new=[];duplicates=0;seen={}
        for message in payload['messages']:
            external=message['external']
            if external['platform']!='http' or external['account_id']!=binding['account_id'] or external['resource_type']!='message':raise Failure(403,'消息外部实例与认证本机适配器不一致。','forbidden')
            if not external['external_id'].strip() or not message['source_event_id'].strip():raise Failure(422,'外部消息和事件标识不能为空。')
            try:instant(message['occurred_at'])
            except (ValueError,TypeError):raise Failure(422,'消息发生时间需为偏移已知的有效绝对时刻；-00:00不能确定先后，整批未写入。') from None
            for attachment in message['attachments']:
                self.lineage(db,actor,w,[attachment['version']])
                saved,content=self.store.object(db,w,attachment['version']['id'],version=attachment['version'])
                if content is None or any(attachment[n]!=saved.get(n) for n in ['media_type','byte_length','download_state','expires_at','source_versions']):
                    raise Failure(409,'附件声明与本机固定文件不同；整批未写入。','version_conflict')
            content=digest({k:v for k,v in message.items() if k!='source_event_id'});identity=external['external_id'];event=message['source_event_id']
            for k in [('message',identity),('event',event)]:
                if k in seen and seen[k]!=content:raise Failure(409,'同一消息或事件出现冲突内容；整批未写入。','version_conflict')
            old=list(db.execute('SELECT * FROM support_message_index WHERE workspace=? AND connection=? AND conversation=? AND (external_id=? OR event_id=?)',(w,payload['connection_id'],identifier,identity,event)))
            alias=db.execute('SELECT external_id,sha FROM support_event_aliases WHERE workspace=? AND connection=? AND conversation=? AND event_id=?',(w,payload['connection_id'],identifier,event)).fetchone()
            if alias and (alias['external_id']!=identity or alias['sha']!=content):raise Failure(409,'同一来源事件不能改指其他消息或内容。','version_conflict')
            if any(r['sha']!=content or r['external_id']!=identity for r in old):raise Failure(409,'外部消息或事件与原内容冲突；整批未写入。','version_conflict')
            if old or ('message',identity) in seen:duplicates+=1
            else:new.append(message)
            seen[('message',identity)]=content;seen[('event',event)]=content
        old_aliases={r[0] for r in db.execute('SELECT event_id FROM support_event_aliases WHERE workspace=? AND connection=? AND conversation=?',(w,payload['connection_id'],identifier))}
        alias_count=db.execute('SELECT count(*) FROM support_event_aliases WHERE workspace=?',(w,)).fetchone()[0]
        if alias_count+len({m['source_event_id'] for m in payload['messages']}-old_aliases)>4000:raise Failure(413,'本机空间来源事件记录到4000条上限；未清除去重历史。')
        if len(old_transcript['input_versions'])+len(new)>1000:raise Failure(413,'会话最多1000消息；未截断或覆盖历史。')
        count=db.execute("SELECT count(*),coalesce(sum(length(cast(json_extract(body,'$.payload') AS BLOB))),0) FROM objects WHERE workspace=? AND kind='support_raw_message'",(w,)).fetchone()
        if count[0]+len(new)>2000 or count[1]+sum(len(encode(m).encode()) for m in new)>32*1024*1024:raise Failure(413,'本机空间2000消息/32MiB原话上限，历史未清除。')
        if not new:
            if not previous:raise Failure(422,'首次会话没有新消息。')
            conversation,_=self.read(db,actor,w,identifier,ref['id'])
        else:
            refs=list(old_transcript['input_versions']);received=now()
            for message in new:
                value=self.store.put(db,w,'support_raw_message',dict(payload=message,conversation_id=identifier,connection_id=payload['connection_id'],received_at=received,adapter_id=config['adapter_id'],transport_protocol=PROTOCOL,ingress_sha256=digest(raw),usage_policy_ref=authority,input_versions=[connection['version'],* [a['version'] for a in message['attachments']]]),origin='unverified_upload')
                refs.append(value['version']);content=digest({k:v for k,v in message.items() if k!='source_event_id'})
                db.execute('INSERT INTO support_message_index VALUES(?,?,?,?,?,?,?)',(w,payload['connection_id'],identifier,message['external']['external_id'],message['source_event_id'],encode(value['version']),content))
            transcript=self.store.put(db,w,'support_transcript',dict(input_versions=refs,message_count=len(refs),created_at=received),origin='unverified_upload')
            messages=self.raw_messages(db,w,transcript)
            if len(encode(messages).encode())>MAX_BYTES-131072:raise Failure(413,'完整会话超过8MiB；整批未发布。')
            observations=support_compute.observe(messages);support_compute.verify(messages,observations);processor=self.processor(db,w)
            if len(encode(dict(messages=messages,observations=observations)).encode())>MAX_BYTES-16384:raise Failure(413,'完整上下文及引用依据超过8MiB，未截断。')
            context_body=dict(conversation_id=identifier,connection_id=payload['connection_id'],connection_version=connection['version'],consumer_id=previous['consumer_id'] if previous else uid(),previous_version=ref,transcript_version=transcript['version'],message_count=len(messages),observations=observations,processing_version=processor['version'],input_versions=[transcript['version'],connection['version'],processor['version']],created_at=received)
            pending=None
            if self.lifecycle:
                new_ids={v['external']['external_id'] for v in new};triggers=[m for m in messages if m['external']['external_id'] in new_ids]
                pending=self.lifecycle.prepare(db,actor,w,identifier,previous,triggers,transcript,'ingest_messages' if previous else 'import','本机已签名入站；保留原话和本机阶段，不证明厂商处理状态。','verified_adapter',config['adapter_id'])
                context_body=self.lifecycle.augment(db,w,context_body,pending)
            ctx=self.store.put(db,w,'support_context',context_body,origin='unverified_upload',revision=previous['version']['revision']+1 if previous else 1)
            if pending:self.lifecycle.record(db,actor,w,ctx,pending)
            db.execute('INSERT INTO support_heads VALUES(?,?,?,?) ON CONFLICT(workspace,connection,conversation) DO UPDATE SET ref=excluded.ref',(w,payload['connection_id'],identifier,encode(ctx['version'])))
            conversation,_=self.read(db,actor,w,identifier,ctx['version']['id'])
        for message in payload['messages']:
            message_sha=digest({k:v for k,v in message.items() if k!='source_event_id'})
            db.execute('INSERT OR IGNORE INTO support_event_aliases VALUES(?,?,?,?,?,?,?)',(w,payload['connection_id'],identifier,message['source_event_id'],message['external']['external_id'],message_sha,now()))
        result=dict(requirement_id='REQ-040',operation_id='ingestConversationMessages',data=dict(conversation=conversation,accepted=len(new),duplicates=duplicates))
        self.contracts.definition('support.schemas.json','ingestConversationMessagesResult',result)
        db.execute('INSERT INTO support_ingest_commands VALUES(?,?,?,?,?,?)',(w,config['adapter_id'],operation,key,sha,encode(dict(context_version=conversation['version'],accepted=len(new),duplicates=duplicates))));self.store.audit(db,actor,w,'support.messages_ingested',identifier)
        return result

    def listing(self,db,actor,w,collection,limit=20,cursor=None,conversation=None):
        self.guard(db,actor,w);cache=set();unavailable=False;items={};ids=[]
        if collection=='conversations':
            rows=db.execute('SELECT ref FROM support_heads WHERE workspace=? ORDER BY rowid DESC',(w,)).fetchall()
            refs=[json.loads(r[0]) for r in rows]
        elif collection=='history':
            self.contracts.definition('common.schema.json','Id',conversation)
            refs=[json.loads(r[0])['version'] for r in db.execute("SELECT body FROM objects WHERE workspace=? AND kind='support_context' AND json_extract(body,'$.conversation_id')=? ORDER BY created DESC,id DESC",(w,conversation))]
        elif collection=='drafts':
            self.contracts.definition('common.schema.json','Id',conversation)
            refs=[json.loads(r[0])['version'] for r in db.execute("SELECT body FROM objects WHERE workspace=? AND kind='support_draft' AND json_extract(body,'$.conversation_id')=? ORDER BY created DESC,id DESC",(w,conversation))]
        else:raise Failure(404,'客服资源不存在。','not_found')
        for ref in refs:
            try:
                self.lineage(db,actor,w,[ref],cache);v=self.store.object(db,w,ref['id'],version=ref)[0]
                self.connection(db,w,v['connection_id'])
                if collection=='drafts':value=self.draft(db,actor,w,ref['id'],cache)
                else:value=dict(conversation_id=v['conversation_id'],connection_id=v['connection_id'],version=ref,message_count=v['message_count'],created_at=v['created_at'],topic=v.get('state_projection',{}).get('topic') or (v['observations']['topic']['value'] if v['observations']['topic'] else '主题待核验'))
                ids.append(ref['id']);items[ref['id']]=value
            except Failure as error:
                if error.status not in [403,404,409]:raise
                unavailable=True
        page=self.store.page(db,actor,w,encode(dict(scope='support_'+collection,conversation=conversation,limit=limit)),ids,dict(id=w,revision=1,sha256=digest(ids)),limit,cursor)
        page['items']=[items[v] for v in page['items']];page['unavailable_history']=unavailable
        return page

    def draft_input(self,db,actor,w,payload):
        self.guard(db,actor,w,'support.draft')
        if (not isinstance(payload,dict) or set(payload)!={'conversation_id','context_version','body','confirmed'}
                or payload['confirmed'] is not True or not isinstance(payload['body'],str)
                or not 1<=len(payload['body'])<=10000 or not payload['body'].strip()):raise Failure(422,'核对当前上下文并填写1至10000字符的明确虚构人工草稿。')
        self.contracts.definition('common.schema.json','VersionRef',payload['context_version'])
        _,ctx=self.read(db,actor,w,payload['conversation_id'],payload['context_version']['id'])
        if ctx['version']!=payload['context_version']:raise Failure(409,'草稿引用的上下文摘要不同。','version_conflict')
        head=db.execute('SELECT ref FROM support_heads WHERE workspace=? AND connection=? AND conversation=?',(w,ctx['connection_id'],ctx['conversation_id'])).fetchone()
        if not head or json.loads(head[0])!=ctx['version']:raise Failure(409,'新消息已到达，先核对最新上下文；旧草稿保持原文。','version_conflict')
        return ctx

    def create_draft(self,db,actor,w,payload):
        ctx=self.draft_input(db,actor,w,payload)
        if db.execute("SELECT count(*) FROM objects WHERE workspace=? AND kind='support_draft'",(w,)).fetchone()[0]>=200:raise Failure(413,'本机200份人工草稿上限，旧原文未清除。')
        v=self.store.put(db,w,'support_draft',dict(conversation_id=ctx['conversation_id'],connection_id=ctx['connection_id'],context_version=ctx['version'],body=payload['body'],content_origin='operator_declared_fictional_unverified',input_versions=[ctx['version']],created_at=now(),created_by=actor),origin='unverified_upload')
        return self.draft(db,actor,w,v['version']['id'])

    def draft(self,db,actor,w,identifier,cache=None):
        self.guard(db,actor,w);v=self.store.object(db,w,identifier,'support_draft')[0];self.lineage(db,actor,w,[v['version']],cache);self.connection(db,w,v['connection_id'])
        head=db.execute('SELECT ref FROM support_heads WHERE workspace=? AND connection=? AND conversation=?',(w,v['connection_id'],v['conversation_id'])).fetchone()
        current=bool(head and json.loads(head[0])==v['context_version'])
        return dict(v,state='current_local_draft' if current else 'stale_context',reason='原上下文仍当前；只保存未发送的人工测试草稿。' if current else '新上下文已到达；原文保留，不能作为当前可发送答复。',sent=False,model_generated=False)
