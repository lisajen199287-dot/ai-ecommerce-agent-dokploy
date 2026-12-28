"""Source-ordered discrete emotion candidate states and versioned service hints."""
from pathlib import Path
from datetime import datetime
import json
from .store import Failure,digest,encode,now,uid
from .emotions import Emotions,strategy
from .emotion_spec import WARNING

def definition():
    return dict(method='ordered_discrete_emotion_candidate_states_v1',order='original_public_consumer_message_sequence',unknown_breaks_comparison=True,source_times_only=True,automatic_reply=False,real_handoff=False,source_sha256={n:digest(Path(__file__).with_name(n).read_bytes()) for n in ['emotion_trajectories.py','emotions.py']})

class EmotionTrajectories:
    def __init__(self,store,contracts,support=None):
        self.store,self.contracts=store,contracts;self.detector=Emotions(store,contracts,support);self.support=self.detector.support;self.service=self.detector.service
    def guard(self,db,actor,w,write=False):return self.detector.guard(db,actor,w,write)
    def object(self,db,actor,w,ref,kind):return self.detector.object(db,actor,w,ref,kind)
    def initialize(self,enabled=None):
        self.detector.initialize()
        if enabled:
            with self.store.transaction() as db:
                context=self.store.context(db)
                for w in context['workspaces']:
                    if not db.execute("SELECT 1 FROM emotion_policy_heads WHERE workspace=? AND kind='trajectory'",(w['id'],)).fetchone():self.detector.save_policy(db,context['actor'],w['id'],'trajectory',uid(),dict(expected_version=None,name='本机情绪轨迹与策略提示',active=True,confirmed_local_processing=True))
    def prepare(self,db,actor,w,p,current=True):
        self.contracts.input('trackEmotionChange',p)
        if p.get('calculation_mode')!='evaluation' or p.get('purpose')!='analytics':raise Failure(403,'情绪轨迹仅显式本机evaluation/analytics，未授予真实客服用途。','policy_unconfirmed')
        authority=self.guard(db,actor,w);policy=self.detector.policy(db,actor,w,'trajectory',p['policy_version'],current,current);ctx,conversation=self.detector.context(db,actor,w,p['conversation_version'],current);messages=[m for m in conversation['messages'] if m['visibility']=='public'];consumers=[m for m in messages if m['sender']=='consumer']
        if not consumers:raise Failure(422,'没有顾客公开原话可追踪。')
        if len(messages)>100 or sum(len(m['text'].encode()) for m in messages)>65536:raise Failure(413,'本机轨迹最多100条完整公开消息/64KiB，未截取消息前缀。')
        refs=p['emotion_versions']
        if len({encode(v) for v in refs})!=len(refs):raise Failure(422,'同一情绪版本不能重复计入轨迹。')
        parents=[];sources={m['id']:[] for m in consumers};models=set();policies=set();current_sources={m['id']:m for m in consumers}
        for ref in refs:
            parent=self.detector.read(db,actor,w,ref['id'])
            if parent['version']!=ref:raise Failure(409,'轨迹情绪版本摘要不同。','version_conflict')
            original=self.detector.prepare(db,actor,w,parent['payload'],False,False);source=original['context']
            if source['conversation_id']!=ctx['conversation_id'] or source['connection_id']!=ctx['connection_id']:raise Failure(409,'情绪结果来自其他会话或渠道连接。','version_conflict')
            old=[dict(id=m['id'],role=m['sender'],text=m['text'],source=m['source']['version'],at=m['occurred_at']) for m in original['messages']];current_prefix=[dict(id=m['id'],role=m['sender'],text=m['text'],source=m['source']['version'],at=m['occurred_at']) for m in messages[:len(old)]]
            if old!=current_prefix:raise Failure(409,'情绪结果原话不是当前会话的完整历史前缀。','version_conflict')
            if current:self.detector.current_parents(db,actor,w,parent)
            models.add(encode(parent['payload']['model_version']));policies.add(encode(parent['payload']['evaluation_policy_version']))
            for point in parent['analysis']['messages']:
                m=current_sources.get(point['message_id'])
                if not m or point['quote']!=m['text']:raise Failure(409,'情绪点与当前顾客原话不同。','version_conflict')
                sources[m['id']].append(dict(result_version=ref,point=point))
            parents.append(parent)
        if len(models)!=1 or len(policies)!=1:raise Failure(409,'轨迹不能把不同模型或评测策略结果当作同一可比序列。','version_conflict')
        if any(not v for v in sources.values()):raise Failure(422,'当前有顾客消息缺少真实情绪结果，请先对完整当前上下文检测，未补造未知模型结果。')
        return dict(context=ctx,conversation=conversation,consumers=consumers,sources=sources,parents=parents,model_version=json.loads(next(iter(models))),evaluation_policy_version=json.loads(next(iter(policies))),policy=policy,refs=[p['conversation_version'],*refs,p['policy_version'],authority['authority_version']])
    def capacity(self,db,w):
        if db.execute("SELECT count(*) FROM jobs WHERE workspace=? AND json_extract(body,'$.operation_id')='trackEmotionChange' AND json_extract(body,'$.state') IN ('queued','running')",(w,)).fetchone()[0]>=5:raise Failure(409,'当前空间已有5个情绪轨迹任务。','version_conflict')
    def submit(self,db,actor,w,p):self.guard(db,actor,w,True);self.capacity(db,w);ctx=self.prepare(db,actor,w,p);return self.store.new_job(db,actor,w,'trackEmotionChange',p,ctx['refs'])
    def calculate(self,ctx,check=lambda:None):
        values=[];transitions=[];counts={};previous=None
        for message in ctx['consumers']:
            check();sources=ctx['sources'][message['id']];first=sources[0]['point'];labels={v['point']['emotion']['label'] for v in sources};classification=first['emotion']
            if len(labels)!=1:classification=dict(classification,label='unknown',confidence=dict(state='unknown',value=None,reason='同一原话存在不一致情绪候选，未强行选择。'),review_required=True)
            label=classification['label'];at=dict(state='known',value=message['occurred_at']) if message['occurred_at'] else dict(state='unknown',value=None,reason='原消息缺少完整发生时间，未用接收时间补造。');point=dict(message_id=message['id'],emotion=classification,at=at);service=strategy(label);values.append(dict(point=point,quote=message['text'],emotion_versions=[v['result_version'] for v in sources],source_labels=sorted(labels),conflict=len(labels)!=1,strategy=service))
            if previous:
                old=previous['emotion']['label'];comparable=old not in ['unknown','mixed'] and label not in ['unknown','mixed'];elapsed=dict(state='unknown',value=None,reason='原消息时间不完整或顺序与来源时钟不一致。')
                if previous['at']['state']=='known' and at['state']=='known':
                    seconds=(datetime.fromisoformat(at['value'].replace('Z','+00:00'))-datetime.fromisoformat(previous['at']['value'].replace('Z','+00:00'))).total_seconds()
                    if seconds>=0:elapsed=dict(state='known',value=seconds)
                transitions.append(dict(from_message_id=previous['message_id'],to_message_id=message['id'],from_label=old,to_label=label,comparable=comparable,changed=(old!=label) if comparable else None,elapsed_seconds=elapsed,reason='可比的模型候选标签序列，不证明真实情绪变化。' if comparable else '未知或混合候选中断比较，未当作中性。'))
                if comparable:
                    key=old+'→'+label;counts[key]=counts.get(key,0)+1
            previous=point
        return dict(points=values,transitions=transitions,transition_counts=counts,order='original_source_message_sequence',unknown_breaks_comparison=True,source_times_only=True,review_required=True,verified_emotional_state=False,warning=WARNING)
    def publish(self,db,actor,w,p,prepared):
        ctx=self.prepare(db,actor,w,p);analysis=self.calculate(ctx)
        if prepared!=analysis:raise Failure(409,'轨迹处理期间原话或固定情绪依据变化。','version_conflict')
        if db.execute("SELECT count(*) FROM objects WHERE workspace=? AND kind='support_emotion_trajectory_result'",(w,)).fetchone()[0]>=2000:raise Failure(413,'每空间最多2000份轨迹结果，历史保留。')
        provenance=self.support.provenance(db,w,ctx['context']);provenance.update(rule_version=p['policy_version'],model_version=ctx['model_version']);provenance['gaps']+=[WARNING,'轨迹按来源消息顺序，不按猜测时间排序；策略是需核对的提示，未发送或转接。'];hints=[v['point']['message_id']+'：'+v['strategy']['reason'] for v in analysis['points']];ledger=self.service.artifact(db,w,encode(dict(input=p,analysis=analysis,source_versions=ctx['refs'])).encode(),'application/json',ctx['refs']);v=self.store.put(db,w,'support_emotion_trajectory_result',dict(payload=p,analysis=analysis,public_data=dict(trajectory=[v['point'] for v in analysis['points']],strategy_adjustments=hints,provenance=provenance),artifact=ledger,conversation_id=ctx['context']['conversation_id'],transcript_version=ctx['context']['transcript_version'],source_versions=ctx['refs']+[ledger['version']],created_at=now(),evaluation_only=True));result=self.public(v);self.contracts.definition('support.schemas.json','trackEmotionChangeResult',result);return result,v['version']
    def public(self,v):return dict(requirement_id='REQ-047',operation_id='trackEmotionChange',data=v['public_data'])
    def read(self,db,actor,w,identifier):
        v,_=self.store.object(db,w,identifier,'support_emotion_trajectory_result');self.object(db,actor,w,v['version'],'support_emotion_trajectory_result');ctx=self.prepare(db,actor,w,v['payload'],False);head=db.execute('SELECT ref FROM support_heads WHERE workspace=? AND connection=? AND conversation=?',(w,ctx['context']['connection_id'],ctx['context']['conversation_id'])).fetchone();current=False
        if head:
            latest=self.store.object(db,w,json.loads(head[0])['id'],'support_context')[0]
            if latest['transcript_version']==v['transcript_version']:
                try:
                    self.detector.policy(db,actor,w,'trajectory',v['payload']['policy_version'],True,True)
                    for parent in ctx['parents']:self.detector.current_parents(db,actor,w,parent)
                    current=True
                except Failure as error:
                    if error.status!=409:raise
        return dict(v,result=self.public(v),applicability='same_transcript_current_model_policies' if current else 'historical',warning=WARNING)
    def consume(self,db,actor,w,ref,context_ref):
        v=self.read(db,actor,w,ref['id']);ctx,_=self.detector.context(db,actor,w,context_ref,True)
        if v['version']!=ref or v['applicability']=='historical' or ctx['conversation_id']!=v['conversation_id'] or ctx['transcript_version']!=v['transcript_version']:raise Failure(409,'轨迹不适用于当前原话，历史保留。','version_conflict')
        point=v['analysis']['points'][-1];return dict(trajectory_version=ref,context_version=ctx['version'],latest=point,strategy_adjustments=v['public_data']['strategy_adjustments'],automatic_reply=False,real_handoff=False,review_required=True)
    def guard_job(self,db,actor,w,job):
        row,current=self.store.job(db,w,job['id']);ctx=self.prepare(db,actor,w,json.loads(row['input']),False)
        if ctx['refs']!=current['input_versions']:raise Failure(409,'轨迹任务固定输入不同。','version_conflict')
        if current['output_version']:
            v=self.read(db,actor,w,current['output_version']['id'])
            if v['version']!=current['output_version'] or v['result']!=json.loads(row['result']):raise Failure(409,'轨迹任务与结果不同。','version_conflict')
        return current
    def artifact_access(self,db,actor,w,v):
        for row in db.execute("SELECT id FROM objects WHERE workspace=? AND kind='support_emotion_trajectory_result' AND json_extract(body,'$.artifact.version.id')=?",(w,v['version']['id'])).fetchall():self.read(db,actor,w,row[0])
