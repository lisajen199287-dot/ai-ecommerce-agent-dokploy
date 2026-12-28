"""Explicit operator revisions of retained model responses; original jobs stay terminal."""
from pathlib import Path
import json
from .store import Failure,digest,encode,now
from .reply_generation import ReplyGeneration
from .reply_generation_spec import parse,WARNING
from .text_transport import validate_receipt

def definition():return dict(method='explicit_operator_revision_of_recorded_model_response_v1',model_quality_pass=False,automatic_reply=False,source_sha256=digest(Path(__file__).read_bytes()))

class ReplyRevisions:
    def __init__(self,store,contracts,generation=None):
        self.store,self.contracts=store,contracts;self.gen=generation or ReplyGeneration(store,contracts);self.support=self.gen.support;self.service=self.gen.service
    def guard(self,db,actor,w,write=False):return self.gen.guard(db,actor,w,write)
    def prepare(self,db,actor,w,p,current=True):
        keys={'attempt_version','conversation_version','expected_revision_version','text','emoji','knowledge_versions','confirmed_original_response','confirmed_revision_scope'}
        if not isinstance(p,dict) or set(p)!=keys or p['confirmed_original_response'] is not True or p['confirmed_revision_scope'] is not True:raise Failure(422,'需原模型记录、当前原话、明确修订文字/表情/知识及本机修订确认。')
        for key in ['attempt_version','conversation_version']:self.contracts.definition('common.schema.json','VersionRef',p[key])
        if p['expected_revision_version'] is not None:self.contracts.definition('common.schema.json','VersionRef',p['expected_revision_version'])
        self.guard(db,actor,w);attempt=self.gen.object(db,actor,w,p['attempt_version'],'support_reply_generation_attempt');ctx=self.gen.prepare(db,actor,w,attempt['payload'],current,False);response=self.gen.response(db,actor,w,attempt);validate_receipt(response,ctx['text'],ctx['model']['definition']);row,job=self.store.job(db,w,attempt['job_id'])
        if job['operation_id']!='generateReply' or job['state'] not in ['failed','succeeded'] or json.loads(row['input'])!=attempt['payload'] or job['input_versions']!=ctx['refs']:raise Failure(409,'原处理记录不是同一已结束的实际生成任务，未将提交或运行中状态当作模型响应。','version_conflict')
        if p['conversation_version']!=ctx['context']['version']:raise Failure(409,'修订原话与原模型资料版本不同，未自动更换。','version_conflict')
        if p['knowledge_versions']!=attempt['payload']['knowledge_versions']:raise Failure(409,'需逐项核对原输入知识；运营引用不冒充模型已给出引用。','version_conflict')
        try:parsed=parse(encode(dict(text=p['text'],emoji=p['emoji'],knowledge_ids=[v['id'] for v in p['knowledge_versions']])),ctx['policy']['definition'],[v['version']['id'] for v in ctx['knowledge']])
        except Failure as error:raise Failure(422,'运营修订不符合文字、表情、明确知识或未确认承诺约束：'+error.detail) from None
        return dict(context=ctx,attempt=attempt,response=response,job=job,parsed=parsed)
    def save(self,db,actor,w,p):
        self.guard(db,actor,w,True);v=self.prepare(db,actor,w,p);old=self.gen.head(db,w,'revision',p['attempt_version']['id'])
        if old!=p['expected_revision_version']:raise Failure(409,'该模型响应已有新修订，原文字与当前版本保留。','version_conflict')
        if old:self.read(db,actor,w,old['id'])
        if db.execute("SELECT count(*) FROM objects WHERE workspace=? AND kind='support_revised_reply'",(w,)).fetchone()[0]>=2000:raise Failure(413,'本空间最多2000份运营修订，历史未删除。')
        ctx=v['context'];refs=ctx['refs']+[p['attempt_version']]+([old] if old else []);provenance=self.support.provenance(db,w,ctx['context']);extra=self.service.provenance(db,w,refs);provenance['inputs']+=extra['inputs'];provenance['model_version']=ctx['model']['version'];provenance['gaps']+=[WARNING,'正文和表情由运营显式修订；原生成任务及模型协议/事实质量失败保持，不是模型通过或人工正式验收。','知识引用由运营核对原输入版本；不冒充原模型已经提供引用。']
        parsed=v['parsed'];text=parsed['text']+(' '+parsed['emoji'] if parsed['emoji'] else '');ledger=self.service.artifact(db,w,encode(dict(original_attempt_version=p['attempt_version'],original_model_response=v['response'],original_generation_job=v['job'],revision_input=p,source_versions=refs,creation='operator_revision_from_recorded_model_response',body_authored_by_model=False,knowledge_reference_source='operator_confirmed_input_versions',quality_pass=False,automatic_reply=False,delivery_verified=False)).encode(),'application/json',refs);revision=old['revision']+1 if old else 1;draft=self.store.put(db,w,'reply_draft',dict(conversation_version=p['conversation_version'],text=text,attachments=[],state='draft',provenance=provenance),revision=revision);self.contracts.definition('common.schema.json','ReplyDraft',draft)
        record=self.store.put(db,w,'support_revised_reply',dict(revision_input=p,original_input=v['attempt']['payload'],attempt_version=p['attempt_version'],original_job_id=v['job']['id'],original_job_state=v['job']['state'],original_job_problems=v['job']['problems'],reply=draft,parsed=parsed,artifact=ledger,previous_revision_version=old,engine=definition(),creation='operator_revision',body_authored_by_model=False,model_response_verified=True,quality_pass=False,delivery_verified=False,automatic_reply=False,conversation_id=ctx['context']['conversation_id'],source_versions=refs+[ledger['version'],draft['version']],created_at=now(),created_by=actor,evaluation_only=True),revision=revision);db.execute('INSERT OR REPLACE INTO reply_generation_heads VALUES(?,?,?,?)',(w,'revision',p['attempt_version']['id'],encode(record['version'])))
        evaluation=self.store.put(db,w,'support_evaluation_reply',dict(context_version=p['conversation_version'],conversation_id=ctx['context']['conversation_id'],connection_id=ctx['context']['connection_id'],consumer_id=ctx['context']['consumer_id'],source_message=None,revised_reply_version=record['version'],source_versions=[record['version']],input_versions=[record['version']],created_at=now(),created_by=actor,evaluation_only=True,creation='operator_revision',model_generation_verified=False,actual_model_response_verified=True,delivery_verified=False,meaning='实际模型响应的明确运营修订，未发送；原任务失败及质量问题保留，仅可运营复核，不计消费者满意度。'));db.execute('INSERT OR REPLACE INTO reply_generation_heads VALUES(?,?,?,?)',(w,'revision_evaluation',record['version']['id'],encode(evaluation['version'])))
        return dict(revision_version=record['version'],reply_version=draft['version'],evaluation_version=evaluation['version'],creation='operator_revision',original_job_state=v['job']['state'],quality_pass=False,automatic_reply=False,delivery_verified=False)
    def read(self,db,actor,w,identifier):
        value=self.store.object(db,w,identifier,'support_revised_reply')[0];self.gen.object(db,actor,w,value['version'],'support_revised_reply');self.prepare(db,actor,w,value['revision_input'],False);current=value['engine']==definition() and self.gen.head(db,w,'revision',value['attempt_version']['id'])==value['version']
        try:self.prepare(db,actor,w,value['revision_input'],True)
        except Failure as error:
            if error.status!=409:raise
            current=False
        return dict(value,applicability='current' if current else 'historical',evaluation_version=self.gen.head(db,w,'revision_evaluation',identifier),warning=WARNING)
    def consume(self,db,actor,w,ref,conversation):
        self.guard(db,actor,w,True);v=self.read(db,actor,w,ref['id'])
        if v['version']!=ref or v['applicability']!='current' or v['revision_input']['conversation_version']!=conversation:raise Failure(409,'修订草稿已不是当前依据；原草稿及失败记录保留。','version_conflict')
        return dict(revision_version=ref,reply=v['reply'],conversation_version=conversation,creation='operator_revision',model_generation_verified=False,original_model_response_verified=True,original_job_id=v['original_job_id'],original_job_state=v['original_job_state'],review_required=True,automatic_reply=False,delivery_verified=False,refund=False,real_handoff=False,evaluation_version=v['evaluation_version'])
    def artifact_access(self,db,actor,w,artifact):
        for r in db.execute("SELECT id FROM objects WHERE workspace=? AND kind='support_revised_reply' AND json_extract(body,'$.artifact.version.id')=?",(w,artifact['version']['id'])).fetchall():self.read(db,actor,w,r[0])
