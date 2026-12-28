"""Fixed UGC, baseline, local model and atomically saved literal concept reports."""
import copy,json
from pathlib import Path
from .access import PolicyAccess
from .concept_codec import PROMPT,FIELDS,prepare as prepare_corpus,analyze,literal_candidates
from .concept_batches import batches,model_text,combine
from .conditions import instant
from .policies import Policies
from .service import Service
from .selling_points import LOCK,VERSIONS
from .store import Failure,digest,encode,now
from .text_transport import validate_receipt

GAPS=['“新/上升”仅依据固定词库及两个等长先后样本窗的原帖频次/占比，不证明全网趋势或未来需求。',
      '模型候选须有字面原文；语义、概念同义归并及业务质量仍未知，结果待复核。',
      '上传来源未证明平台事实或在历史截点已可取得；重复转载可能增加帖子数，不代表独立消费者人数。']


def runtime_definition():
    return dict(algorithm='qwen3-literal-ugc-concepts-v1',lock=LOCK,runtime_versions=VERSIONS,prompt=PROMPT,
        source_sha256={n:digest(Path(__file__).with_name(n).read_bytes()) for n in ['concepts.py','concept_codec.py','concept_batches.py','text_transport.py','text_infer.py']},
        decoding=dict(device='cpu',threads=8,do_sample=False,max_input_tokens=4096,max_new_tokens=512,enable_thinking=False),
        novelty='sample_first_or_document_share_growth_against_equal_prior_window',count='distinct_platform_post_ids',training=False)


class Concepts:
    def __init__(self,store,contracts):
        self.store,self.contracts=store,contracts;self.access=PolicyAccess(store);self.service=Service(store,contracts);self.policies=Policies(store,contracts)

    def initialize(self):
        definition=runtime_definition()
        with self.store.transaction() as db:
            for w in self.store.context(db)['workspaces']:
                key='concept_profile:'+w['id'];old=db.execute('SELECT value FROM settings WHERE key=?',(key,)).fetchone();ref=json.loads(old[0]) if old else None
                if not ref or self.store.object(db,w['id'],ref['id'],'concept_model',ref)[0]['definition']!=definition:
                    ref=self.store.put(db,w['id'],'concept_model',dict(definition=definition,created_at=now(),evaluation_only=True))['version'];db.execute('INSERT OR REPLACE INTO settings VALUES(?,?)',(key,encode(ref)))

    def setup(self,db,actor,w):
        self.access.guard(db,actor,w,'policy.read');ref=json.loads(db.execute('SELECT value FROM settings WHERE key=?',('concept_profile:'+w,)).fetchone()[0]);enabled=json.loads(db.execute("SELECT value FROM settings WHERE key='text_runtime'").fetchone()[0])['enabled']
        return dict(model_version=ref,enabled=enabled,model_name='Qwen3-1.7B / 原文短语候选',limits=dict(source_rows=500,posts=500,post_characters=65536,text_bytes=8*1024*1024,input_tokens=4096,candidates_per_batch=8,model_batch_items=4,model_json_bytes=2300,chunks=512),required_fields=FIELDS,review_required=True,quality_state='unknown',gaps=GAPS)

    def object(self,db,w,ref,kind=None):
        value,content=self.store.object(db,w,ref['id'],kind,ref);body=copy.deepcopy(value);body.pop('version')
        if 'snapshot' in body:body['snapshot'].pop('version',None)
        if digest(content if content is not None else body)!=ref['sha256']:raise Failure(409,'概念固定依据内容摘要不一致。','version_conflict')
        return value,content

    def lineage(self,db,actor,w,refs):
        self.access.guard(db,actor,w,'policy.read');seen=set();pending=list(refs)
        while pending:
            ref=pending.pop();key=encode(ref)
            if key in seen:continue
            if len(seen)>=200:raise Failure(422,'概念来源链超过本机200个引用上限，未截断。')
            seen.add(key);value,_=self.object(db,w,ref)
            if self.store.origin(db,w,ref['id']) not in ['fictional','vendor_sample','vendor_test_api','first_party','unverified_upload']:raise Failure(403,'当前UGC、词库或模型来源不能用于本机概念试算。','policy_unconfirmed')
            if 'download_state' in value and (value['download_state']!='ready' or value.get('expires_at') and instant(value['expires_at'])<=instant(now())):raise Failure(403,'概念来源附件已不可用或过期。','policy_unconfirmed')
            pending.extend(value.get('source_versions',[]))
            if 'snapshot' in value:
                if value['snapshot']['state']=='quarantined':raise Failure(403,'隔离UGC不能用于概念试算。','policy_unconfirmed')
                pending.extend(value['snapshot']['input_versions'])
            pending.extend(x['version'] for x in value.get('provenance',{}).get('inputs',[]))
        return seen

    def refs(self,payload):return [payload[k] for k in ['ugc_snapshot','baseline_dictionary','model_version']]

    def prepare(self,db,actor,w,payload,current=True,runtime=True):
        if payload.get('calculation_mode','business')!='evaluation' or payload.get('purpose','analytics')!='analytics' or payload.get('confirmed_public_or_fictional') is not True:raise Failure(403,'概念挖掘需明确evaluation/analytics及公开或虚构资料确认；业务用途与平台事实尚未核验。','policy_unconfirmed')
        refs=self.refs(payload);self.lineage(db,actor,w,refs);source,_=self.object(db,w,payload['ugc_snapshot'],'dataset');dictionary,_=self.object(db,w,payload['baseline_dictionary'],'policy');model,_=self.object(db,w,payload['model_version'],'concept_model')
        corpus=prepare_corpus(source,dictionary['definition'],payload['window']);batches(corpus);setup=self.setup(db,actor,w);head=self.policies.fixed(db,w,dictionary['version']['id'])['head'];changed=dict(dictionary=head['latest_definition_version']!=dictionary['version'],model=setup['model_version']!=model['version'])
        if current and any(changed.values()):raise Failure(409,'词库或概念模型已有新版本，请明确核对当前输入后重算。','version_conflict')
        if runtime and model['definition']!=runtime_definition():raise Failure(409,'概念任务的固定模型实现与当前运行代码不同。','version_conflict')
        if runtime and corpus['posts'] and not setup['enabled']:raise Failure(503,'本地文本模型未配置，原输入保留。','capability_unverified')
        return dict(payload=payload,source=source,dictionary=dictionary,model=model,corpus=corpus,refs=refs,changed=changed)

    def calculate(self,context,transport,check):
        groups=batches(context['corpus'],check);receipts=[]
        for batch in groups:
            check();text=model_text(batch);receipt=transport.run(text,context['model']['definition'],check);validate_receipt(receipt,text,context['model']['definition']);literal_candidates(receipt['raw'],batch,maximum=8,maximum_bytes=65536);receipts.append(receipt)
        raw=combine(context['corpus'],groups,receipts,context['model']['definition'],check);analyze(raw,context['corpus'],check);return dict(receipts=receipts)

    def publish(self,db,actor,w,payload,prepared):
        context=self.prepare(db,actor,w,payload);groups=batches(context['corpus']);receipts=prepared['receipts'];raw=combine(context['corpus'],groups,receipts,context['model']['definition'])
        analysis=analyze(raw,context['corpus']);origin=self.store.origin(db,w,payload['ugc_snapshot']['id']);corpus=self.service.artifact(db,w,context['corpus']['corpus'].encode(),'text/plain',context['refs'],origin=origin);provenance=self.service.provenance(db,w,context['refs'],payload['baseline_dictionary']);provenance['model_version']=payload['model_version'];provenance['gaps']+=GAPS
        source_ref=self.service.provenance(db,w,[corpus['version']])['inputs'][0];themes=[]
        for term in analysis['accepted']:
            examples=[dict(source=source_ref,field='text',position=m['position']) for m in (term['occurrences']+term['baseline_occurrences'])[:100]]
            themes.append(dict(label=term['label'],count=dict(state='known',value=term['document_frequency']),examples=examples,gaps=[f"count为本期独立原帖数{term['document_frequency']}/{term['current_total']}；基准{term['baseline_documents']}/{term['baseline_total']}篇，本期字面出现{term['occurrence_count']}次。",'页面例句最多100处；全部原文位置保存在报告附件。',*GAPS[:2]]))
        report_data=dict(payload=payload,analysis=analysis,ignored=context['corpus']['ignored'],posts=[{k:v for k,v in p.items() if k!='text'} for p in context['corpus']['all_posts']],corpus=corpus,model_receipts=receipts,model_calls=len(receipts),model_batches=[dict(index=i,segments=[{k:v for k,v in c.items() if k!='text'} for c in batch]) for i,batch in enumerate(groups)],gaps=GAPS,review_required=True,quality_state='unknown')
        report_data['candidate_source_spelling']='Exact source phrase; unique whole ASCII case-only recovery allowed, raw model receipts unchanged.'
        artifact=self.service.artifact(db,w,encode(report_data).encode(),'application/json',[*context['refs'],corpus['version']],origin=origin)
        report=self.store.put(db,w,'concept_report',dict(window=payload['window'],sections=[dict(title='新兴概念候选与原文统计',text='模型抽取字面候选；独立核对固定词库、两个等长先后窗口及逐帖频率/占比，基准不足不能判新。',charts=[artifact],evidence=provenance['inputs'],gaps=GAPS)],source_versions=[*context['refs'],corpus['version']]),origin=origin)
        result=dict(requirement_id='REQ-024',operation_id='mineConcepts',data=dict(concepts=themes,report=report,provenance=provenance));self.contracts.definition('intelligence.schemas.json','mineConceptsResult',result)
        value=self.store.put(db,w,'concept_result',dict(result=result,payload=payload,analysis=analysis,corpus=corpus,artifact=artifact,source_versions=[*context['refs'],corpus['version'],artifact['version'],report['version']],created_at=now(),quality_state='unknown',review_required=True),origin=origin);return result,value['version']

    def read(self,db,actor,w,identifier,export=False):
        value,_=self.store.object(db,w,identifier,'concept_result');self.lineage(db,actor,w,[value['version']]);context=self.prepare(db,actor,w,value['payload'],current=export,runtime=False)
        return dict(value,applicability=dict(state='historical_inputs' if any(context['changed'].values()) else 'fixed_inputs_unchanged',changed=context['changed']))

    def artifact_access(self,db,actor,w,artifact):
        row=db.execute("SELECT id FROM objects WHERE workspace=? AND kind='concept_result' AND (json_extract(body,'$.corpus.version.id')=? OR json_extract(body,'$.artifact.version.id')=?)",(w,artifact['version']['id'],artifact['version']['id'])).fetchone()
        if row:
            value=self.read(db,actor,w,row['id'],export=True);stored,content=self.object(db,w,artifact['version'],'artifact')
            if stored!=artifact or stored not in [value['corpus'],value['artifact']] or len(content)!=stored['byte_length']:raise Failure(409,'概念附件元数据或内容不一致。','version_conflict')

    def sources(self,db,actor,w,limit,cursor):
        self.access.guard(db,actor,w,'policy.read');ids=[r[0] for r in db.execute("SELECT id FROM objects WHERE workspace=? AND kind='dataset' AND json_extract(body,'$.snapshot.base_kind')='ugc' ORDER BY created DESC,id DESC",(w,))];page=self.store.page(db,actor,w,encode(dict(resource='concept_sources',limit=limit)),ids,dict(id=w,revision=1,sha256=digest(ids)),limit,cursor);items=[]
        for id in page['items']:
            value,_=self.store.object(db,w,id,'dataset');self.lineage(db,actor,w,[value['version']]);s=value['snapshot'];items.append(dict(version=value['version'],name=s['name'],state=s['state'],fields=s['fields'],accepted_count=s['accepted_count']))
        page['items']=items;return page

    def source(self,db,actor,w,identifier):
        value,_=self.store.object(db,w,identifier,'dataset');self.lineage(db,actor,w,[value['version']])
        if value['snapshot']['base_kind']!='ugc':raise Failure(422,'请选择固定UGC资料。')
        return value
