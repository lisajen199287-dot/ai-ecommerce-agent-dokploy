"""Original056 owned local handoff, immutable context and authenticated recipient ledger."""
import json
from .store import Failure,encode,now,uid,digest
from .handoff_timings import HandoffTimings
from .support_state import projection

WARNING='仅自有本机测试实例接续；本机人工确认不证明Zendesk分派、Messaging控制权、真实消费者身份或消息送达。请求和失败均冻结机器人；结果未知先查原标识。'
class Handoffs:
 def __init__(self,store,contracts,support):
  self.store,self.contracts,self.support=store,contracts,support;self.timing=HandoffTimings(store,contracts);self.basis=self.timing.basis
 def initialize(self):
  with self.store.connection() as db:db.executescript('''CREATE TABLE IF NOT EXISTS support_handoff_heads(workspace TEXT,id TEXT,conversation TEXT,ref TEXT,PRIMARY KEY(workspace,id),UNIQUE(workspace,conversation));
   CREATE TABLE IF NOT EXISTS support_handoff_drafts(workspace TEXT,handoff TEXT,ref TEXT,PRIMARY KEY(workspace,handoff,ref));''')
 def guard(self,db,actor,w,write=False):
  self.timing.guard(db,actor,w,write)
  if write:self.support.lifecycle.guard(db,actor,w)
 def object(self,db,actor,w,ref,kind):
  self.guard(db,actor,w);self.basis.lineage(db,actor,w,[ref]);v=self.basis.object(db,w,ref,kind)[0]
  if kind.startswith('support_handoff') and self.store.origin(db,w,ref['id'])!='first_party':raise Failure(403,'本机接续记录的第一方来源未核验。','policy_unconfirmed')
  return v
 def head(self,db,w,identifier):
  r=db.execute('select ref from support_handoff_heads where workspace=? and id=?',(w,identifier)).fetchone()
  if not r:raise Failure(404,'本机接续不可访问。','not_found')
  return json.loads(r[0])
 def connection(self,db,actor,w,identifier):
  _,conn=self.support.connection(db,w,identifier);self.support.lineage(db,actor,w,[conn['version']])
  if conn['definition'].get('fixture_only') is not True or conn['definition'].get('platform')!='http':raise Failure(403,'真实渠道接续需独立已核验授权，本机流程不代替。','policy_unconfirmed')
  return conn
 def ownership(self,db,actor,w,ctx,command,reason):
  conversation,_=self.support.read(db,actor,w,ctx['conversation_id'],ctx['version']['id']);latest=next((m for m in reversed(conversation['messages']) if m['sender']=='consumer' and m['visibility']=='public'),None)
  if not latest:raise Failure(422,'接续缺公开顾客原话；未补造。')
  transcript=self.store.object(db,w,ctx['transcript_version']['id'],'support_transcript',ctx['transcript_version'])[0]
  pending=self.support.lifecycle.prepare(db,actor,w,ctx['conversation_id'],ctx,[latest],transcript,command,reason if len(reason)<=2000 else '完整接续原因保存在固定接续包；SHA256='+digest(reason),'operator_review',actor)
  body={k:v for k,v in ctx.items() if k!='version'};body.update(previous_version=ctx['version'],created_at=pending['payload']['recorded_at']);body=self.support.lifecycle.augment(db,w,body,pending)
  new=self.store.put(db,w,'support_context',body,origin=self.store.origin(db,w,ctx['version']['id']),revision=ctx['version']['revision']+1);self.support.lifecycle.record(db,actor,w,new,pending)
  db.execute('update support_heads set ref=? where workspace=? and connection=? and conversation=?',(encode(new['version']),w,ctx['connection_id'],ctx['conversation_id']));return new
 def bundle(self,db,actor,w,ctx,decision,reason):
  conversation,actual=self.support.read(db,actor,w,ctx['conversation_id'],ctx['version']['id']);complexity=self.timing.complex.read(db,actor,w,decision['payload']['complexity_version']['id']);meaning=self.timing.meanings.read(db,actor,w,complexity['payload']['meaning_version']['id']);entity_ref=meaning['payload']['entity_version'];entity=self.timing.meanings.entities.read(db,actor,w,entity_ref['id']);drafts=[]
  for row in db.execute("select body from objects where workspace=? and kind in ('support_draft','reply_draft','support_reply_revision') and (json_extract(body,'$.conversation_id')=? or json_extract(body,'$.draft.conversation_id')=?) order by created,id",(w,ctx['conversation_id'],ctx['conversation_id'])):
   v=json.loads(row[0]);self.basis.lineage(db,actor,w,[v['version']]);drafts.append(v)
  refs=[ctx['version'],decision['version'],meaning['version'],entity_ref]+[d['version'] for d in drafts]
  body=dict(conversation_id=ctx['conversation_id'],connection_id=ctx['connection_id'],conversation_version=ctx['version'],transcript_version=ctx['transcript_version'],conversation=conversation,decision_version=decision['version'],timing=decision['analysis'],meaning=meaning,entities=entity,model_context_applicability='same_transcript' if decision['transcript_version']==ctx['transcript_version'] else 'historical_for_new_messages;new_entities_unknown',drafts=drafts,reason=reason,source_versions=refs,created_at=now(),evaluation_only=True,warning=WARNING)
  if len(encode(body).encode())>7*1024*1024:raise Failure(413,'完整接续包超过7MiB；原消息、实体和草稿未截断。')
  artifact=self.timing.service.artifact(db,w,encode(body).encode(),'application/json',refs);return self.store.put(db,w,'support_handoff_context',dict(body,artifact=artifact,source_versions=refs+[artifact['version']]))
 def check_bundle(self,db,actor,w,ref):
  v=self.object(db,actor,w,ref,'support_handoff_context');artifact=v['artifact'];saved,raw=self.basis.object(db,w,artifact['version'],'artifact');expected={k:x for k,x in v.items() if k not in ['version','artifact']};expected['source_versions']=[r for r in v['source_versions'] if r!=artifact['version']]
  if saved!=artifact or raw is None or raw!=encode(expected).encode():raise Failure(409,'完整接续账本与固定接续包不同。','version_conflict')
  decision=self.timing.read(db,actor,w,v['decision_version']['id'])
  if decision['version']!=v['decision_version'] or decision['analysis']!=v['timing']:raise Failure(409,'接续包时机依据与原判断不同。','version_conflict')
  actual,_=self.support.read(db,actor,w,v['conversation_id'],v['conversation_version']['id'])
  if actual!=v['conversation']:raise Failure(409,'接续包原会话或完整消息不同。','version_conflict')
  return v
 def write(self,db,w,identifier,body,prior=None):
  value=self.store.put(db,w,'support_handoff',body,revision=prior['revision']+1 if prior else 1);db.execute('insert into support_handoff_heads values(?,?,?,?) on conflict(workspace,id) do update set ref=excluded.ref',(w,identifier,body['conversation_id'],encode(value['version'])));return value
 def read(self,db,actor,w,identifier,version=None):
  ref=version or self.head(db,w,identifier);v=self.object(db,actor,w,ref,'support_handoff')
  if v['handoff_id']!=identifier:raise Failure(404,'接续版本不属于此记录。','not_found')
  bundle=self.check_bundle(db,actor,w,v['context_version']);self.connection(db,actor,w,v['connection_id']);self.support.read(db,actor,w,v['conversation_id'],v['conversation_version']['id'])
  handoff={k:v[k] for k in ['conversation_version','state','assistant_frozen','recipient_ref','reason','context_version','receipt']};handoff['version']=v['version'];self.contracts.definition('common.schema.json','Handoff',handoff)
  current,ctx=self.support.read(db,actor,w,v['conversation_id']);drafts=[]
  for row in db.execute('select ref from support_handoff_drafts where workspace=? and handoff=? order by rowid',(w,identifier)):drafts.append(self.support.draft(db,actor,w,json.loads(row[0])['id']))
  return dict(id=identifier,version=v['version'],handoff=handoff,bundle=bundle,current_conversation=current,needs_context_refresh=bundle['transcript_version']!=ctx['transcript_version'],drafts=drafts,created_at=v['created_at'],updated_at=v['updated_at'],history=v['history'],evaluation_only=True,vendor_verified=False,warning=WARNING)
 def response(self,db,actor,w,identifier,ref):
  v=self.read(db,actor,w,identifier,ref);result=dict(requirement_id='REQ-056',operation_id='requestHandoff',data=dict(handoff=v['handoff'],transfer_proposal=None));self.contracts.definition('support.schemas.json','requestHandoffResult',result);return result
 def request(self,db,actor,w,conversation,p):
  self.guard(db,actor,w,True);self.contracts.input('requestHandoff',p);self.contracts.definition('common.schema.json','Id',conversation)
  if not p['reason'].strip():raise Failure(422,'填写实际转接原因。')
  if p['recipient_ref'] not in [None,actor]:raise Failure(403,'本机仅能分派给当前已认证经营空间成员。','forbidden')
  original,ctx=self.support.read(db,actor,w,conversation);self.connection(db,actor,w,ctx['connection_id'])
  if ctx['version']!=p['expected_conversation_version']:raise Failure(409,'会话已有新版本，请先核对。','version_conflict')
  decision=self.timing.read(db,actor,w,p['decision_version']['id'])
  if decision.get('evaluation_only') is not True or decision['version']!=p['decision_version'] or decision['payload']['conversation_version']!=ctx['version'] or decision['applicability']!='current' or decision['analysis']['decision']!='now':raise Failure(409,'需同一当前会话明确现在核对转接的固定判断；未知或延后未自动批准。','version_conflict')
  self.timing.prepare(db,actor,w,decision['payload'])
  if projection(ctx)['ownership']!='assistant' or original['assistant_frozen'] or db.execute('select 1 from support_handoff_heads where workspace=? and conversation=?',(w,conversation)).fetchone():raise Failure(409,'会话已有接续或已冻结；未重复请求。','version_conflict')
  if db.execute('select count(*) from support_handoff_heads where workspace=?',(w,)).fetchone()[0]>=200:raise Failure(413,'本机最多200条接续，旧记录保持。')
  frozen=self.ownership(db,actor,w,ctx,'handoff_requested',p['reason']);bundle=self.bundle(db,actor,w,frozen,decision,p['reason']);identifier=uid();at=now();value=self.write(db,w,identifier,dict(handoff_id=identifier,conversation_id=conversation,connection_id=ctx['connection_id'],conversation_version=frozen['version'],state='requested',assistant_frozen=True,recipient_ref=p['recipient_ref'],reason=p['reason'],context_version=bundle['version'],receipt=None,decision_version=decision['version'],created_by=actor,created_at=at,updated_at=at,history=[dict(command='request',actor=actor,at=at,reason=p['reason'],conversation_version=frozen['version'],bundle_version=bundle['version'])],source_versions=[frozen['version'],bundle['version'],decision['version']]))
  return self.response(db,actor,w,identifier,value['version'])
 def receipt(self,db,actor,w,value,state,key):
  authority=self.support.access.authority(db,w);at=now();raw=self.store.put(db,w,'support_handoff_receipt',dict(handoff_id=value['handoff_id'],actor=actor,state=state,key=key,observed_at=at,fixture_only=True,vendor_verified=False,input_versions=[value['version'],authority]));ref=raw['version'];evidence=dict(id=ref['id'],version=ref,origin='first_party',evidence_type='api_response',external=None,observed_at=at,retention='approved_persistent',policy_ref=authority)
  return dict(connection_id=value['connection_id'],external_request_id=key,external_object=None,status='confirmed' if state=='accepted' else 'rejected',observed_at=at,evidence=evidence)
 def control(self,db,actor,w,identifier,p,key):
  self.guard(db,actor,w,True)
  if not isinstance(p,dict) or set(p)!={'expected_version','expected_conversation_version','command','reason','confirmed_owned_local'} or p['confirmed_owned_local'] is not True or p['command'] not in ['accept','reject','retry','refresh'] or not isinstance(p['reason'],str) or not 1<=len(p['reason'].strip())<=2000:raise Failure(422,'需当前接续/会话版本、操作原因及本机范围确认。')
  self.contracts.definition('common.schema.json','VersionRef',p['expected_version']);self.contracts.definition('common.schema.json','VersionRef',p['expected_conversation_version']);view=self.read(db,actor,w,identifier);value=self.object(db,actor,w,view['version'],'support_handoff');_,ctx=self.support.read(db,actor,w,value['conversation_id']);command=p['command']
  if p['expected_version']!=value['version'] or p['expected_conversation_version']!=ctx['version']:raise Failure(409,'接续或会话已变化，未覆盖他人操作。','version_conflict')
  if value['recipient_ref'] not in [None,actor] or value['state'] not in (['failed'] if command=='retry' else ['requested','failed'] if command=='refresh' else ['requested']):raise Failure(409,'当前接续状态或接收人不适用此操作。','version_conflict')
  if command=='accept' and view['needs_context_refresh']:raise Failure(409,'新消息尚未同步接续包，先明确刷新完整上下文。','version_conflict')
  nextctx=self.ownership(db,actor,w,ctx,dict(accept='handoff_accepted',reject='handoff_failed',retry='handoff_retry',refresh='handoff_refresh')[command],p['reason']);body={k:v for k,v in value.items() if k!='version'};at=now();body.update(conversation_version=nextctx['version'],updated_at=at)
  if command=='refresh':body['context_version']=self.bundle(db,actor,w,nextctx,self.timing.read(db,actor,w,value['decision_version']['id']),value['reason'])['version']
  elif command in ['accept','reject']:body.update(state='human_owned' if command=='accept' else 'failed',receipt=self.receipt(db,actor,w,value,'accepted' if command=='accept' else 'rejected',key),recipient_ref=actor if command=='accept' else value['recipient_ref'])
  else:body.update(state='requested',receipt=None)
  body['history']=value['history']+[dict(command=command,actor=actor,at=at,reason=p['reason'],conversation_version=nextctx['version'],bundle_version=body['context_version'])];body['source_versions']=value['source_versions']+[value['version'],nextctx['version'],body['context_version']]+([body['receipt']['evidence']['version']] if body['receipt'] else [])
  if len(body['history'])>100:raise Failure(413,'本机单接续最多100次操作，原历史未截断。')
  return self.read(db,actor,w,identifier,self.write(db,w,identifier,body,value['version'])['version'])
 def draft(self,db,actor,w,identifier,p):
  self.guard(db,actor,w,True)
  if not isinstance(p,dict) or set(p)!={'expected_version','context_version','body','confirmed_owned_local'} or p['confirmed_owned_local'] is not True:raise Failure(422,'先核对人工接续、当前会话和明确虚构处理草稿。')
  self.contracts.definition('common.schema.json','VersionRef',p['expected_version']);self.contracts.definition('common.schema.json','VersionRef',p['context_version']);view=self.read(db,actor,w,identifier)
  if p['expected_version']!=view['version'] or view['handoff']['state']!='human_owned' or view['handoff']['recipient_ref']!=actor or view['current_conversation']['lifecycle']=='closed':raise Failure(409,'需当前已确认本机人工处理权，未把请求当接管。','version_conflict')
  v=self.support.create_draft(db,actor,w,dict(conversation_id=view['bundle']['conversation_id'],context_version=p['context_version'],body=p['body'],confirmed=True));db.execute('insert into support_handoff_drafts values(?,?,?)',(w,identifier,encode(v['version'])));return v
 def artifact_access(self,db,actor,w,artifact):
  refs=[json.loads(r[0])['version'] for r in db.execute("select body from objects where workspace=? and kind='support_handoff_context' and json_extract(body,'$.artifact.version.id')=?",(w,artifact['version']['id']))]
  for ref in refs:self.check_bundle(db,actor,w,ref)
