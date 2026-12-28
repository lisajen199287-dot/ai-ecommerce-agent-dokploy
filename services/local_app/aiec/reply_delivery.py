"""Versioned original049 preparation: source reply, preference, media and capability."""
from datetime import datetime
from pathlib import Path
import base64
import io
import json
import time
from urllib.parse import urlsplit

from PIL import Image

from .access import PolicyAccess
from .reply_generation import ReplyGeneration
from .reply_revisions import ReplyRevisions
from .reply_fixture import ReplyFixtureClient,capabilities
from .reply_delivery_spec import formats,text_for,WARNING,FORMATS
from .speech_runtime import descriptor,validate_receipt,sha,MAX_TEXT
from .speech_transport import PinnedSpeechProcess
from .store import Failure,digest,encode,now


def signature():
    names=['reply_delivery.py','reply_delivery_spec.py','reply_delivery_actions.py','reply_delivery_routes.py','reply_fixture.py']
    return dict(method='explicit_multimodal_owned_reply_workflow_v1',source_sha256={n:digest(Path(__file__).with_name(n).read_bytes()) for n in names},quality_pass=False,real_consumer_delivery=False)


def refs(values):return list({encode(v):v for v in values}.values())


class ReplyDeliveries:
    def __init__(self,store,contracts,support=None,speech=None,profile_file=None,client=None):
        self.store,self.contracts=store,contracts;self.gen=ReplyGeneration(store,contracts,support);self.support=self.gen.support;self.service=self.gen.service;self.revisions=ReplyRevisions(store,contracts,self.gen);self.access=PolicyAccess(store);self.speech=speech or PinnedSpeechProcess();self.profile_file=profile_file or self.support.profile_file;self.client=client or ReplyFixtureClient(self.profile_file)
        from .reply_delivery_actions import ReplyDeliveryActions
        self.actions=ReplyDeliveryActions(self)
    def initialize(self,instance=False):
        with self.store.connection() as db:db.executescript('''
CREATE TABLE IF NOT EXISTS reply_delivery_heads(workspace TEXT,kind TEXT,id TEXT,ref TEXT NOT NULL,PRIMARY KEY(workspace,kind,id));
CREATE TABLE IF NOT EXISTS reply_delivery_proposals(id TEXT PRIMARY KEY,workspace TEXT NOT NULL,plan TEXT NOT NULL,latest_review TEXT);
CREATE TABLE IF NOT EXISTS reply_delivery_reviews(id TEXT PRIMARY KEY,workspace TEXT NOT NULL,proposal TEXT NOT NULL,body TEXT NOT NULL,scope TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS reply_delivery_executions(id TEXT PRIMARY KEY,workspace TEXT NOT NULL,proposal TEXT NOT NULL UNIQUE,actor TEXT NOT NULL,body TEXT NOT NULL,delivery TEXT NOT NULL,owner TEXT,epoch INTEGER NOT NULL DEFAULT 0,lease REAL NOT NULL DEFAULT 0);
''')
        if not instance:return
        runtime=self.speech.describe() if self.speech.configured else None
        profile=digest(self.client.config()) if self.profile_file is not None else None
        with self.store.transaction() as db:
            db.execute('INSERT OR REPLACE INTO settings VALUES(?,?)',('reply_delivery_runtime',encode(dict(speech_enabled=runtime is not None,fixture_profile_sha256=profile))))
            if runtime:
                for space in self.store.context(db)['workspaces']:
                    w=space['id'];key='reply_delivery_render_model:'+w;r=db.execute('SELECT value FROM settings WHERE key=?',(key,)).fetchone();old=self.store.object(db,w,json.loads(r[0])['id'],'support_reply_render_model')[0] if r else None
                    if not old or old['definition']!=runtime:
                        model=self.store.put(db,w,'support_reply_render_model',dict(definition=runtime,created_at=now(),evaluation_only=True));db.execute('INSERT OR REPLACE INTO settings VALUES(?,?)',(key,encode(model['version'])))
    def guard(self,db,actor,w,write=False):return self.gen.guard(db,actor,w,write)
    def object(self,db,actor,w,ref,kind):return self.gen.object(db,actor,w,ref,kind)
    def head(self,db,w,kind,identifier):
        r=db.execute('SELECT ref FROM reply_delivery_heads WHERE workspace=? AND kind=? AND id=?',(w,kind,identifier)).fetchone();return json.loads(r[0]) if r else None
    def set_head(self,db,w,kind,identifier,ref):db.execute('INSERT OR REPLACE INTO reply_delivery_heads VALUES(?,?,?,?)',(w,kind,identifier,encode(ref)))
    def runtime(self,db):
        r=db.execute("SELECT value FROM settings WHERE key='reply_delivery_runtime'").fetchone();return json.loads(r[0]) if r else dict(speech_enabled=False,fixture_profile_sha256=None)
    def connection(self,db,actor,w,identifier):
        self.guard(db,actor,w);_,value=self.support.connection(db,w,identifier)
        if value['definition'].get('fixture_only') is not True or value['definition'].get('vendor_verified') is not False:raise Failure(403,'当前只允许明确自有本机回复实例；真实渠道资格及用途未由本流程授予。','forbidden')
        self.object(db,actor,w,value['version'],'support_connection');return value
    def model(self,db,actor,w,ref,current=True):
        v=self.object(db,actor,w,ref,'support_reply_render_model')
        if current:
            r=db.execute('SELECT value FROM settings WHERE key=?',('reply_delivery_render_model:'+w,)).fetchone()
            if not r or json.loads(r[0])!=ref or not self.runtime(db)['speech_enabled']:raise Failure(409,'固定语音渲染版本已变化或停用，未自动换用模型。','version_conflict')
            d=v['definition'];actual=descriptor(d['library'],d['data_dir'],d['python_executable'])
            if actual!=d:raise Failure(409,'固定语音库、数据或实现已变化，未沿用旧版本。','version_conflict')
        return v
    def reply(self,db,actor,w,ref,current=True):
        draft=self.object(db,actor,w,ref,'reply_draft');self.contracts.definition('common.schema.json','ReplyDraft',draft)
        row=db.execute("SELECT id,kind FROM objects WHERE workspace=? AND kind IN ('support_generated_reply','support_revised_reply') AND json_extract(body,'$.reply.version.id')=?",(w,ref['id'])).fetchall()
        if len(row)!=1:raise Failure(422,'需要原048可追溯的实际模型草稿或其明确运营修订；不能用任意上传记录冒充答复。')
        record=self.gen.read(db,actor,w,row[0]['id']) if row[0]['kind']=='support_generated_reply' else self.revisions.read(db,actor,w,row[0]['id']);p=record['payload'] if row[0]['kind']=='support_generated_reply' else record['original_input']
        if record['reply']!=draft or draft['state']!='draft' or draft['attachments']:raise Failure(409,'原答复正文/状态/附件不同，未悄悄丢弃已有内容。','version_conflict')
        if current and record['applicability']!='current':raise Failure(409,'原答复已是历史依据，不能准备当前发送。','version_conflict')
        source=self.gen.prepare(db,actor,w,p,current,False);ctx=source['context']
        if ctx['version']!=draft['conversation_version']:raise Failure(409,'答复与当前原话版本不同。','version_conflict')
        self.contracts.definition('common.schema.json','Id',ctx['consumer_id']);connection=self.connection(db,actor,w,ctx['connection_id'])
        return dict(draft=draft,record=record,context=ctx,connection=connection,product_versions=p['product_versions'],source_versions=refs(source['refs']+[record['version'],ref]),creation='operator_revision' if row[0]['kind']=='support_revised_reply' else 'model_generated_draft',real_identity_verified=False,quality_pass=False)
    def capture_capabilities(self,db,actor,w,connection,key):
        self.guard(db,actor,w,True);conn=self.connection(db,actor,w,connection);expected=self.client.descriptor(w,connection);data=self.client.request('capabilities',w,connection,{},key,expected);self.guard(db,actor,w,True)
        if self.client.descriptor(w,connection)!=expected:raise Failure(409,'核对渠道支持形式期间登记发生变化，未保存为另一实例。','version_conflict')
        cap=data['capability'];definition=cap['definition'];base={k:definition[k] for k in ['id','revision','formats','image_types','voice_types','maximum_bytes']}
        if cap!=capabilities(base) or data.get('real_consumer_delivery') is not False:raise Failure(502,'测试渠道支持形式与签名范围不一致。','internal_error')
        value=self.store.put(db,w,'support_reply_capability',dict(connection_id=connection,provider=cap,descriptor=expected,observed_at=data['observed_at'],created_at=now(),created_by=actor,source_versions=[conn['version']],authentication='owned_profile_response_HMAC_verified',evaluation_only=True),origin='first_party');self.set_head(db,w,'capability',connection,value['version']);return value
    def capability(self,db,actor,w,ref,current=True):
        v=self.object(db,actor,w,ref,'support_reply_capability');self.connection(db,actor,w,v['connection_id']);cap=v['provider'];d=cap['definition'];base={k:d[k] for k in ['id','revision','formats','image_types','voice_types','maximum_bytes']}
        if cap!=capabilities(base) or v['descriptor']['binding']['workspace_id']!=w or v['descriptor']['binding']['connection_id']!=v['connection_id']:raise Failure(409,'渠道支持形式或所属实例不同。','version_conflict')
        if current:
            if self.head(db,w,'capability',v['connection_id'])!=ref or self.runtime(db)['fixture_profile_sha256']!=v['descriptor']['profile_sha256']:raise Failure(409,'渠道支持形式或自有实例登记已变化。','version_conflict')
            elapsed=time.time()-datetime.fromisoformat(v['observed_at']).timestamp()
            if not 0<=elapsed<=900:raise Failure(409,'渠道支持形式已超过15分钟，需明确重新核对，未默认为仍可发送。','version_conflict')
            if self.profile_file is not None and self.client.descriptor(w,v['connection_id'])!=v['descriptor']:raise Failure(409,'自有回复实例私有登记已改变。','version_conflict')
        return v
    def import_media(self,db,actor,w,metadata,content):
        self.guard(db,actor,w,True)
        if not isinstance(metadata,dict) or set(metadata)!={'product_version','declared_identity','source_url','confirmed_product_association','confirmed_reference_only'} or metadata['confirmed_product_association'] is not True or metadata['confirmed_reference_only'] is not True:raise Failure(422,'需明确商品关联及仅作参考图片的确认，不确认颜色、规格、库存或能力。')
        product=self.object(db,actor,w,metadata['product_version'],'canonical_product');self.gen.quick.products.lineage(db,w,[product['version']])
        if metadata['declared_identity']!=product['identity']:raise Failure(409,'图片声明的商品标识与所选固定商品不同，未按首项匹配。','version_conflict')
        if metadata['source_url'] is not None:
            if not isinstance(metadata['source_url'],str):raise Failure(422,'参考来源需明确HTTPS地址。')
            try:u=urlsplit(metadata['source_url'])
            except ValueError:raise Failure(422,'参考来源地址无法解析。') from None
            if not isinstance(metadata['source_url'],str) or len(metadata['source_url'])>2000 or u.scheme!='https' or not u.hostname or u.username or u.password or u.query or u.fragment:raise Failure(422,'参考来源需明确无凭据/查询串的HTTPS地址；服务端不据此访问网络。')
        if not isinstance(content,bytes) or not 0<len(content)<=2*1024*1024:raise Failure(413,'参考图片需不超过2MiB的完整原文件。')
        try:
            with Image.open(io.BytesIO(content)) as image:
                if image.format not in ['PNG','JPEG','WEBP'] or getattr(image,'n_frames',1)!=1 or not 1<=image.width*image.height<=16000000:raise ValueError('Image bounds')
                mime=Image.MIME[image.format];size=[image.width,image.height];image.verify()
        except (OSError,ValueError,KeyError,Image.DecompressionBombError):raise Failure(422,'原图片字节、类型或尺寸不可核验；未生成替代图片。') from None
        if db.execute("SELECT count(*) FROM objects WHERE workspace=? AND kind='support_reply_media'",(w,)).fetchone()[0]>=2000:raise Failure(413,'本空间最多2000份参考图片，原文件未删除。')
        artifact=self.service.artifact(db,w,content,mime,[product['version']],origin='unverified_upload');return self.store.put(db,w,'support_reply_media',dict(metadata=metadata,product_version=product['version'],artifact=artifact,pixels=size,source_versions=[product['version'],artifact['version']],created_at=now(),created_by=actor,source_verification='explicit_uploaded_capture_declaration_not_vendor_verified',evaluation_only=True),origin='unverified_upload')
    def media(self,db,actor,w,ref):
        v=self.object(db,actor,w,ref,'support_reply_media');self.object(db,actor,w,v['product_version'],'canonical_product');artifact=self.object(db,actor,w,v['artifact']['version'],'artifact')
        self.gen.quick.products.lineage(db,w,[v['product_version']])
        if artifact!=v['artifact'] or artifact['media_type'] not in ['image/png','image/jpeg','image/webp']:raise Failure(409,'固定参考图片或内容不同。','version_conflict')
        _,raw=self.store.object(db,w,artifact['version']['id'],'artifact',artifact['version'])
        if raw is None or len(raw)!=artifact['byte_length'] or digest(raw)!=artifact['version']['sha256']:raise Failure(409,'参考图片字节摘要不同。','version_conflict')
        return v
    def preference(self,db,actor,w,p):
        if p is None:return dict(formats=None,source=None,meaning='形式偏好未知；本次明确请求不证明真实消费者偏好。')
        if not isinstance(p,dict) or set(p)!={'profile_version','record_id','field_id','confirmed_fixture_association'} or p['confirmed_fixture_association'] is not True:raise Failure(422,'偏好需原004画像版本、明确记录/普通字段及人工测试关联确认。')
        facts=self.gen.profile(db,actor,w,p['profile_version'],p['record_id'],[p['field_id']]);cell=facts['facts'][0]['cell'];value=cell.get('value') if cell['state']=='known' else None;selected=[value] if isinstance(value,str) and value in FORMATS else value if isinstance(value,list) and value and all(isinstance(x,str) and x in FORMATS for x in value) and len(set(value))==len(value) else None
        return dict(formats=selected,source=facts,meaning='仅采用所选原单元格的明确形式值；不推断真实身份或其他偏好。' if selected else '所选原单元格没有明确回复形式，保持未知，不取别行或推断。')
    def policy(self,db,actor,w,ref,current=True):
        v=self.object(db,actor,w,ref,'support_reply_fallback_policy')
        if current and (self.head(db,w,'policy',v['policy_id'])!=ref or not v['definition']['active'] or v['engine']!=signature()):raise Failure(409,'回复形式规则已暂停/改版或实现变化。','version_conflict')
        return v
    def save_policy(self,db,actor,w,identifier,p):
        self.guard(db,actor,w,True);keys={'expected_version','name','active','reply_version','connection_id','capability_version','media_version','profile_selection','allow_text_fallback','confirmed_fixture_scope'}
        if not isinstance(p,dict) or set(p)!=keys or not isinstance(p['name'],str) or not 1<=len(p['name'].strip())<=200 or any(not isinstance(p[k],bool) for k in ['active','allow_text_fallback']) or p['confirmed_fixture_scope'] is not True:raise Failure(422,'完整选择固定答复/测试渠道/参考图片/偏好及文字回退范围，确认本机测试。')
        self.contracts.definition('common.schema.json','Id',identifier)
        for name in ['reply_version','capability_version','media_version','expected_version']:
            if p[name] is not None:self.contracts.definition('common.schema.json','VersionRef',p[name])
        self.contracts.definition('common.schema.json','Id',p['connection_id']);old=self.head(db,w,'policy',identifier)
        if old!=p['expected_version']:raise Failure(409,'回复形式规则已有新版本；原输入和原依据保留。','version_conflict')
        reply=self.reply(db,actor,w,p['reply_version']);cap=self.capability(db,actor,w,p['capability_version'])
        if p['connection_id']!=reply['context']['connection_id'] or p['connection_id']!=cap['connection_id']:raise Failure(409,'答复与测试渠道不是同一实例，未替换接收人。','version_conflict')
        media=self.media(db,actor,w,p['media_version']) if p['media_version'] is not None else None
        if media and media['product_version'] not in reply['product_versions']:raise Failure(409,'参考图片不是该答复明确引用的同一商品，未按标题或首图猜测。','version_conflict')
        preference=self.preference(db,actor,w,p['profile_selection']);sources=reply['source_versions']+[p['capability_version']]+([p['media_version']] if media else [])+([p['profile_selection']['profile_version']] if preference['source'] else [])
        if not old and db.execute("SELECT count(*) FROM reply_delivery_heads WHERE workspace=? AND kind='policy'",(w,)).fetchone()[0]>=100:raise Failure(413,'本空间最多100份回复形式规则。')
        value=self.store.put(db,w,'support_reply_fallback_policy',dict(policy_id=identifier,definition={k:v for k,v in p.items() if k!='expected_version'},engine=signature(),source_versions=refs(sources),created_at=now(),created_by=actor,evaluation_only=True),revision=old['revision']+1 if old else 1);self.set_head(db,w,'policy',identifier,value['version']);return value
    def prepare(self,db,actor,w,p,current=True,runtime=True):
        self.guard(db,actor,w);self.contracts.input('prepareReplyDelivery',p)
        if p.get('calculation_mode','business')!='evaluation' or p.get('purpose','customer_service')!='analytics':raise Failure(403,'当前仅授权明确本机analytics多模态流程，不授予真实客户发送权限。','forbidden')
        policy=self.policy(db,actor,w,p['fallback_policy_version'],current);d=policy['definition'];reply=self.reply(db,actor,w,p['reply_version'],current);cap=self.capability(db,actor,w,d['capability_version'],current)
        if d['reply_version']!=p['reply_version'] or d['connection_id']!=p['connection_id'] or p['connection_id']!=reply['context']['connection_id'] or cap['connection_id']!=p['connection_id']:raise Failure(409,'固定答复、原话、规则或渠道不同。','version_conflict')
        media=self.media(db,actor,w,d['media_version']) if d['media_version'] is not None else None
        if media and media['product_version'] not in reply['product_versions']:raise Failure(409,'参考图片的商品关联已不同。','version_conflict')
        preference=self.preference(db,actor,w,d['profile_selection']);model=self.model(db,actor,w,p['render_model_version'],current) if p['render_model_version'] is not None else None;voice=model is not None
        selected,reasons=formats(p['requested_formats'],cap['provider']['definition'],preference['formats'],media['artifact']['media_type'] if media else None,voice,d['allow_text_fallback']);text=text_for(reply['draft']['text'],selected)
        if 'voice' in selected and len(text)>MAX_TEXT:
            selected,reasons=formats(p['requested_formats'],cap['provider']['definition'],preference['formats'],media['artifact']['media_type'] if media else None,False,d['allow_text_fallback']);reasons.append('固定语音正文超过800字符，未截断；按明确规则回退。');text=text_for(reply['draft']['text'],selected)
        inputs=refs(reply['source_versions']+[policy['version'],cap['version']]+([media['version']] if media else [])+([model['version']] if model else [])+([d['profile_selection']['profile_version']] if preference['source'] else []))
        if len(inputs)>90:raise Failure(413,'固定多模态来源版本超过90项，未截断。')
        return dict(payload=p,reply=reply,policy=policy,capability=cap,media=media,preference=preference,model=model,selected_formats=selected,fallback_reasons=reasons,text=text,refs=inputs,engine=signature())
    def submit(self,db,actor,w,p):
        self.guard(db,actor,w,True);ctx=self.prepare(db,actor,w,p)
        if db.execute("SELECT count(*) FROM jobs WHERE workspace=? AND json_extract(body,'$.operation_id')='prepareReplyDelivery' AND json_extract(body,'$.state') IN ('queued','running')",(w,)).fetchone()[0]>=5:raise Failure(409,'本空间最多5个活动多模态准备任务。','version_conflict')
        return self.store.new_job(db,actor,w,'prepareReplyDelivery',p,ctx['refs'])
    def guard_job(self,db,actor,w,job):
        row,value=self.store.job(db,w,job['id']);ctx=self.prepare(db,actor,w,json.loads(row['input']),False,False)
        if ctx['refs']!=value['input_versions']:raise Failure(409,'多模态任务固定来源不同。','version_conflict')
        if value['output_version']:
            result=self.read(db,actor,w,value['output_version']['id'])
            if result['version']!=value['output_version'] or result['result']!=json.loads(row['result']):raise Failure(409,'任务与多模态提案固定结果不同。','version_conflict')
        return value
    def previous(self,db,actor,w,job,p):
        row=db.execute("SELECT id FROM objects WHERE workspace=? AND kind='support_reply_render_attempt' AND json_extract(body,'$.job_id')=? ORDER BY created DESC,id DESC LIMIT 1",(w,job)).fetchone()
        if not row:return None
        value=self.store.object(db,w,row[0],'support_reply_render_attempt')[0];self.object(db,actor,w,value['version'],'support_reply_render_attempt')
        if value['payload']!=p:raise Failure(409,'原渲染记录与任务固定输入不同。','version_conflict')
        return value
    def render(self,ctx,speech,check,previous=None):
        check();voice=None
        if 'voice' in ctx['selected_formats']:
            if previous:
                if previous['text']!=ctx['text'] or previous['render_model_version']!=ctx['model']['version'] or previous['engine']!=ctx['engine']:raise Failure(409,'原语音渲染记录与当前原文/版本不同，未重新生成掩盖。','version_conflict')
                voice=dict(previous=previous)
            else:
                if speech.describe()!=ctx['model']['definition']:raise Failure(409,'语音进程与所选固定渲染版本不同。','version_conflict')
                voice=speech.render(ctx['text'],check)
        check();return dict(voice=voice,selected_formats=ctx['selected_formats'],text=ctx['text'],engine=ctx['engine'])
    def record_render(self,db,actor,w,job,p,rendered):
        if rendered['voice'] is None:return None
        if 'previous' in rendered['voice']:return rendered['voice']['previous']
        self.guard(db,actor,w,True);ctx=self.prepare(db,actor,w,p);voice=rendered['voice'];receipt=dict(voice['receipt'],wave_base64=base64.b64encode(voice['content']).decode());raw=validate_receipt(receipt,ctx['text'],ctx['model']['definition']);artifact=self.service.artifact(db,w,raw,'audio/wav',ctx['refs']);return self.store.put(db,w,'support_reply_render_attempt',dict(job_id=job,payload=p,text=ctx['text'],render_model_version=ctx['model']['version'],receipt=voice['receipt'],artifact=artifact,engine=ctx['engine'],source_versions=ctx['refs']+[artifact['version']],created_at=now(),created_by=actor,quality_pass=False,evaluation_only=True))
    def publish(self,db,actor,w,p,rendered,job,attempt):
        self.guard(db,actor,w,True);ctx=self.prepare(db,actor,w,p)
        if rendered['selected_formats']!=ctx['selected_formats'] or rendered['text']!=ctx['text'] or rendered['engine']!=ctx['engine']:raise Failure(409,'准备期间固定来源或形式选择已变化。','version_conflict')
        assets=[]
        if 'image' in ctx['selected_formats']:assets.append(ctx['media']['artifact'])
        if 'voice' in ctx['selected_formats']:
            if attempt is None:raise Failure(409,'实际语音渲染记录缺失，未用空媒体占位。','version_conflict')
            self.object(db,actor,w,attempt['version'],'support_reply_render_attempt');artifact=self.object(db,actor,w,attempt['artifact']['version'],'artifact');_,content=self.store.object(db,w,artifact['version']['id'],'artifact',artifact['version']);validate_receipt(dict(attempt['receipt'],wave_base64=base64.b64encode(content).decode()),ctx['text'],ctx['model']['definition']);assets.append(artifact)
        selected=list(ctx['selected_formats']);reasons=list(ctx['fallback_reasons']);text=ctx['text'];payload=dict(kind='deliver_reply',conversation_version=ctx['reply']['context']['version'],reply_version=p['reply_version'],recipient_id=ctx['reply']['context']['consumer_id'],visibility='public',text=text,attachments=assets)
        wire_size=len(encode(dict(payload=payload,formats=selected,media=[dict(artifact=a,base64='A'*(4*((a['byte_length']+2)//3))) for a in assets],capability_version=ctx['capability']['provider']['version'])).encode())+256
        if wire_size>ctx['capability']['provider']['definition']['maximum_bytes']:
            if not ctx['policy']['definition']['allow_text_fallback'] or 'text' not in ctx['capability']['provider']['definition']['formats']:raise Failure(413,'完整媒体超过渠道字节上限且未批准文字回退，未截断。')
            selected=['text'];assets=[];text=ctx['reply']['draft']['text'];payload.update(text=text,attachments=[]);reasons.append('完整媒体超过渠道明确字节上限，按已保存规则整体回退文字。')
            if len(encode(payload).encode())+512>ctx['capability']['provider']['definition']['maximum_bytes']:raise Failure(413,'完整文字仍超过渠道字节上限，未截断。')
        self.contracts.definition('common.schema.json','ReplyDeliveryPayload',payload);source_refs=refs(ctx['refs']+([attempt['version']] if attempt else [])+[a['version'] for a in assets]);ledger=self.service.artifact(db,w,encode(dict(native_input=p,source_reply=ctx['reply'],profile_preference=ctx['preference'],capability=ctx['capability'],policy=ctx['policy'],selected_formats=selected,fallback_reasons=reasons,delivery_payload=payload,render_attempt_version=attempt['version'] if attempt else None,render_receipt=attempt['receipt'] if attempt else None,source_versions=source_refs,body_creation=ctx['reply']['creation'],model_quality_pass=False,real_consumer_delivery=False,warning=WARNING)).encode(),'application/json',source_refs);inputs=refs(source_refs+[ledger['version']]);provenance=self.service.provenance(db,w,inputs);provenance['model_version']=p['render_model_version'];provenance['gaps']+=[WARNING,'图片只作参考，不证明请求颜色、规格、库存或宣传能力。','形式偏好与真实身份未核验；语音质量未评分；准备提案不是发送或送达。'];connection=ctx['reply']['connection']['definition'];target=dict(platform='http',account_id=connection['account_id'],resource_type='owned_reply_inbox',external_id=ctx['reply']['context']['conversation_id']);proposal=self.store.put(db,w,'action_proposal',dict(workspace_id=w,connection_id=p['connection_id'],kind='deliver_reply',target=target,before_version=ctx['reply']['context']['version'],payload_sha256=digest(payload),input_versions=inputs,currency=None,maximum_cost=None,provenance=provenance,payload=payload));self.contracts.definition('common.schema.json','ActionProposal',proposal);result=dict(requirement_id='REQ-049',operation_id='prepareReplyDelivery',data=dict(proposal=proposal,selected_formats=selected,fallback_reasons=reasons,rendered_assets=assets));self.contracts.definition('support.schemas.json','prepareReplyDeliveryResult',result);value=self.store.put(db,w,'support_reply_delivery_plan',dict(payload=p,result=result,proposal=proposal,artifact=ledger,reply_creation=ctx['reply']['creation'],context_version=ctx['reply']['context']['version'],conversation_id=ctx['reply']['context']['conversation_id'],capability_version=ctx['capability']['version'],selected_formats=selected,fallback_reasons=reasons,render_attempt_version=attempt['version'] if attempt else None,source_versions=inputs+[proposal['version']],engine=ctx['engine'],created_at=now(),created_by=actor,job_id=job,evaluation_only=True,real_consumer_delivery=False));db.execute('INSERT INTO reply_delivery_proposals VALUES(?,?,?,NULL)',(proposal['version']['id'],w,encode(value['version'])));return result,value['version']
    def read(self,db,actor,w,identifier):
        value=self.store.object(db,w,identifier,'support_reply_delivery_plan')[0];self.object(db,actor,w,value['version'],'support_reply_delivery_plan');self.prepare(db,actor,w,value['payload'],False,False);proposal=self.object(db,actor,w,value['proposal']['version'],'action_proposal')
        if proposal!=value['proposal'] or proposal['payload_sha256']!=digest(proposal['payload']) or value['result']['data']['proposal']!=proposal:raise Failure(409,'固定提案与多模态准备记录不同。','version_conflict')
        current=value['engine']==signature()
        try:self.prepare(db,actor,w,value['payload'],True,False)
        except Failure as error:
            if error.status not in [409,503]:raise
            current=False
        return dict(value,applicability='current' if current else 'historical',warning=WARNING)
    def artifact_access(self,db,actor,w,artifact):
        for r in db.execute("SELECT id FROM objects WHERE workspace=? AND kind='support_reply_delivery_plan' AND json_extract(body,'$.artifact.version.id')=?",(w,artifact['version']['id'])).fetchall():self.read(db,actor,w,r[0])
        for r in db.execute("SELECT id,body FROM objects WHERE workspace=? AND kind IN ('support_reply_media','support_reply_render_attempt') AND json_extract(body,'$.artifact.version.id')=?",(w,artifact['version']['id'])).fetchall():
            value=json.loads(r['body'])
            if 'product_version' in value:self.media(db,actor,w,value['version'])
            else:
                self.object(db,actor,w,value['version'],'support_reply_render_attempt');ctx=self.prepare(db,actor,w,value['payload'],False,False);_,content=self.store.object(db,w,artifact['version']['id'],'artifact',artifact['version']);validate_receipt(dict(value['receipt'],wave_base64=base64.b64encode(content).decode()),ctx['text'],ctx['model']['definition'])
