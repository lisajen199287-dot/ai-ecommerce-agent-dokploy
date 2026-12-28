"""Review knowledge snapshots, pinned NLP inference and immutable quoted theme reports."""
from pathlib import Path
import json,copy
from zoneinfo import ZoneInfo,ZoneInfoNotFoundError
from .store import Failure,digest,encode,now
from .conditions import instant
from .supply_demand import SupplyDemand
from .review_features import LOCK,VERSIONS,WARNING,CUTOFF,CLUSTER_COSINE,validate,summarize
FIELDS=['review_id','review_text','observed_at','source_url','published_at','product_id']
def definition():
    return dict(method='original-review-sentiment-quote-clusters-v1',lock=LOCK,versions=VERSIONS,source_sha256={n:digest(Path(__file__).with_name(n).read_bytes()) for n in ['reviews.py','review_features.py','review_infer.py','review_transport.py','review-model-lock.json']},cutoff=CUTOFF,cluster_cosine=CLUSTER_COSINE,window_basis='source_observed_at_not_review_publication',model_performance_optimized=False,training=False,generated_text=False)
class Reviews:
    def __init__(self,store,contracts):self.store,self.contracts=store,contracts;self.basis=SupplyDemand(store,contracts);self.access=self.basis.access;self.service=self.basis.service
    def initialize(self,enabled=None):
        with self.store.transaction() as db:
            if enabled is not None:db.execute("INSERT OR REPLACE INTO settings VALUES('review_runtime',?)",(encode(dict(enabled=enabled)),))
            if enabled:
                for w in self.store.context(db)['workspaces']:
                    key='review_model:'+w['id'];r=db.execute('SELECT value FROM settings WHERE key=?',(key,)).fetchone();old=self.basis.object(db,w['id'],json.loads(r[0]),'review_model')[0] if r else None
                    if old is None or old['definition']!=definition():
                        model=self.store.put(db,w['id'],'review_model',dict(definition=definition(),created_at=now(),evaluation_only=True));db.execute('INSERT OR REPLACE INTO settings VALUES(?,?)',(key,encode(model['version'])))
    def object(self,db,actor,w,ref,kind=None):self.basis.lineage(db,actor,w,[ref]);return self.basis.object(db,w,ref,kind)[0]
    def model(self,db,actor,w,ref,current=True,runtime=True):
        v=self.object(db,actor,w,ref,'review_model')
        if self.store.origin(db,w,ref['id'])!='first_party':raise Failure(403,'评论模型来源已撤回。','policy_unconfirmed')
        if current:
            head=db.execute('SELECT value FROM settings WHERE key=?',('review_model:'+w,)).fetchone()
            if not head or json.loads(head[0])!=ref:raise Failure(409,'固定评论模型已变化，请重新载入。','version_conflict')
        if runtime:
            state=db.execute("SELECT value FROM settings WHERE key='review_runtime'").fetchone()
            if not state or not json.loads(state[0])['enabled']:raise Failure(503,'本机评论模型尚未配置，未改用示例结果。','capability_unverified')
            if v['definition']!=definition():raise Failure(409,'评论实现已改变，请核对新版本。','version_conflict')
        return v
    def dataset(self,db,actor,w,ref):
        v=self.object(db,actor,w,ref,'dataset');s=v['snapshot']
        if s.get('base_kind')!='competitor_review' or s['kind'] not in ['competitor_review','standardized'] or s['state']!='ready' or s['created_for']!='analytics':raise Failure(422,'需完整可用的竞品评论资料，不能用商品标题、评分汇总或其他类型冒充原文。')
        fields={f['id']:f for f in s['fields']}
        if not set(FIELDS[:4])<=set(fields) or fields['review_text']['type']!='text' or fields['review_id']['type'] not in ['text','identifier'] or fields['observed_at']['type'] not in ['text','timestamp'] or fields['source_url']['type']!='text':raise Failure(422,'评论资料需明确review_id/review_text/observed_at/source_url列，保留原文和观测口径。')
        if len(v['records'])>100 or len(encode(v).encode())>2000000:raise Failure(413,'每次最多100条完整评论、2MB资料，未截断。')
        if v.get('review_collection_source'):
            from .competitor_collections import CompetitorCollections
            original=CompetitorCollections(self.store,self.contracts).read(db,actor,w,v['review_collection_source']['id'])
            if original['version']!=v['review_collection_source']:raise Failure(409,'竞品评论原快照已变化。','version_conflict')
        return v
    def bind(self,db,actor,w,p):
        authority=self.access.guard(db,actor,w,'policy.prepare')
        if not isinstance(p,dict) or set(p)!={'source_version','fields','confirmed_review_scope'} or p['confirmed_review_scope'] is not True or not isinstance(p['fields'],dict) or set(p['fields'])!=set(FIELDS):raise Failure(422,'需完整原资料、六项明确字段绑定及评论范围确认。')
        source=self.object(db,actor,w,p['source_version'],'dataset');original=source['snapshot'];fields={f['id']:f for f in original['fields']}
        if original.get('base_kind')!='competitor_review' or original['state']!='ready' or original['created_for']!='analytics':raise Failure(422,'需完整可用的竞品评论原资料，不能将其他资料改标为评论。')
        selected=[v for v in p['fields'].values() if v is not None]
        if len(set(selected))!=len(selected) or any(p['fields'][k] is None for k in FIELDS[:4]) or any(v not in fields for v in selected):raise Failure(422,'评论标识、原文、观测时间和来源需要不同的明确列，发表日期/商品ID可留空。')
        if any(fields[v]['type'] not in ['text','identifier','timestamp'] for v in selected) or fields[p['fields']['review_text']]['type']!='text':raise Failure(422,'评论原文需text列，不能将数值评分或其他类型当原话。')
        if len(source['records'])>100:raise Failure(413,'每份评论最多100条，未截断。')
        fingerprint=digest(dict(source=p['source_version'],fields=p['fields'],method='explicit-original-review-field-binding-v1',authority=authority['authority_version']))
        old=db.execute("SELECT id FROM objects WHERE workspace=? AND kind='dataset' AND json_extract(body,'$.review_material_fingerprint')=?",(w,fingerprint)).fetchone()
        if old:return self.dataset(db,actor,w,self.store.object(db,w,old[0],'dataset')[0]['version'])
        from .pipeline import unknown
        definition=dict(kind='field_mapping',dataset_kind='competitor_review',identity_fields=['review_id'],fields=[dict(source_field=p['fields'][k] or 'unknown:'+k,target=dict(id=k,label=k,type='identifier' if k=='review_id' else 'text',required=False)) for k in FIELDS])
        mapping=self.service.policy(db,actor,w,dict(name='评论原字段明确绑定',purpose='analytics',definition=definition))['definition']['version'];typed=[dict(f['target'],sensitivity='ordinary') for f in definition['fields']];records=[]
        for r in source['records']:
            cells={c['field_id']:c['cell'] for c in r['cells']};output=[]
            for f in typed:
                k=f['id'];cell=copy.deepcopy(cells.get(p['fields'][k],unknown(f['type'])))
                if cell.get('state')=='known':
                    if not isinstance(cell['value'],str):raise Failure(422,'绑定字段存在非文本原值，未强制转换。')
                    cell.update(type=f['type'],derivation='normalized',rule_version=mapping,model_version=None)
                else:cell['type']=f['type']
                output.append(dict(field_id=k,cell=cell))
            records.append(dict(record_id=r['record_id'],external=r['external'],source_position=r['source_position'],cells=output))
        refs=[source['version'],mapping,authority['authority_version']];quality=self.service.artifact(db,w,encode(dict(source_version=source['version'],fields=p['fields'],values_unchanged=True,types_explicitly_derived=True,input_count=len(records),output_count=len(records))).encode(),'application/json',refs)
        snapshot=dict(original);snapshot.pop('version',None);snapshot.update(name=original['name'][:175]+' / 评论字段绑定',kind='competitor_review',mapping_version=mapping,fields=typed,input_versions=refs,quality_artifact=quality,provenance=self.service.provenance(db,w,refs,mapping))
        value=self.store.put(db,w,'dataset',dict(snapshot=snapshot,records=records,review_material_fingerprint=fingerprint,review_field_binding=p['fields'],source_versions=refs+[quality['version']]),origin=self.store.origin(db,w,source['version']['id']));snapshot['version']=value['version'];value['snapshot']=snapshot
        self.contracts.definition('resources.schema.json','DatasetSnapshot',snapshot);self.contracts.dataset_records(records);db.execute('UPDATE objects SET body=? WHERE id=?',(encode(value),value['version']['id']))
        return value
    def collection(self,db,actor,w,p):
        authority=self.access.guard(db,actor,w,'policy.prepare')
        if not isinstance(p,dict) or set(p)!={'source_version','confirmed_review_scope'} or p['confirmed_review_scope'] is not True:raise Failure(422,'需原竞品采集版本及明确评论范围确认。')
        from .competitor_collections import CompetitorCollections
        from .pipeline import known,unknown
        source=CompetitorCollections(self.store,self.contracts).read(db,actor,w,p['source_version']['id'])
        if source['version']!=p['source_version']:raise Failure(409,'竞品采集原版本不同。','version_conflict')
        fingerprint=digest(dict(source=p['source_version'],method='collected-original-review-material-v1',authority=authority['authority_version']))
        old=db.execute("SELECT id FROM objects WHERE workspace=? AND kind='dataset' AND json_extract(body,'$.review_material_fingerprint')=?",(w,fingerprint)).fetchone()
        if old:return self.dataset(db,actor,w,self.store.object(db,w,old[0],'dataset')[0]['version'])
        metric=next((v for v in source['observation']['metrics'] if v['metric']=='reviews'),None)
        if not metric or metric['state']!='observed' or not isinstance(metric['value'],list):raise Failure(422,'原采集快照未提供用户评论原文，不能使用标题或汇总评分代替。')
        fields=[dict(id=k,label=k,type='identifier' if k=='review_id' else 'text',required=False,sensitivity='ordinary') for k in FIELDS]
        mapping=self.service.policy(db,actor,w,dict(name='竞品采集评论原字段',purpose='analytics',definition=dict(kind='field_mapping',dataset_kind='competitor_review',identity_fields=['review_id'],fields=[dict(source_field=f['id'],target={k:v for k,v in f.items() if k!='sensitivity'}) for f in fields])))['definition']['version']
        rows=[]
        for index,review in enumerate(metric['value']):
            values=dict(review_id=source['version']['id']+':'+str(index),review_text=review['body'],observed_at=source['receipt']['observed_at'],source_url=source['source_url'],published_at=review.get('published_at'),product_id=None)
            rows.append(dict(record_id='collection-'+str(index),external=None,source_position=metric['source_pointer']+'/'+str(index)+'/reviewBody',cells=[dict(field_id=f['id'],cell=known(f['type'],values[f['id']]) if values[f['id']] is not None else unknown(f['type'])) for f in fields]))
        refs=[source['version'],mapping,authority['authority_version']];quality=self.service.artifact(db,w,encode(dict(input_count=len(rows),output_count=len(rows),values_unchanged=True,window_basis='observation',product_identity='unknown',source_version=source['version'])).encode(),'application/json',refs)
        count=dict(state='known',value=len(rows));snapshot=dict(workspace_id=w,name='竞品采集评论 / '+source['version']['id'][:8],kind='competitor_review',base_kind='competitor_review',state='ready',mapping_version=mapping,fields=fields,input_count=count,accepted_count=count,rejected_count=dict(state='known',value=0),quality_artifact=quality,input_versions=refs,provenance=copy.deepcopy(source['provenance']),created_for='analytics',evaluation_only=True)
        if db.execute("SELECT count(*) FROM objects WHERE workspace=? AND kind='dataset' AND json_extract(body,'$.review_material_fingerprint') IS NOT NULL",(w,)).fetchone()[0]>=2000:raise Failure(413,'评论资料已达2000版，历史未删除。')
        value=self.store.put(db,w,'dataset',dict(snapshot=snapshot,records=rows,review_collection_source=source['version'],review_material_fingerprint=fingerprint,source_versions=refs+[quality['version']]),origin=self.store.origin(db,w,source['version']['id']))
        snapshot['version']=value['version'];value['snapshot']=snapshot;self.contracts.definition('resources.schema.json','DatasetSnapshot',snapshot);self.contracts.dataset_records(rows);db.execute('UPDATE objects SET body=? WHERE id=?',(encode(value),value['version']['id']))
        metadata=db.execute('SELECT body FROM source_observations WHERE id=?',(source['raw_artifact']['version']['id'],)).fetchone()
        if metadata:db.execute('INSERT INTO source_observations VALUES(?,?)',(value['version']['id'],metadata[0]))
        return value
    def prepare(self,db,actor,w,p,current=True,runtime=True):
        self.contracts.input('analyzeCompetitorReviews',p);model=self.model(db,actor,w,p['model_version'],current,runtime);source=self.dataset(db,actor,w,p['review_snapshot']);window=p['window']
        try:
            a,z=instant(window['start']),instant(window['end']);ZoneInfo(window['time_zone'])
            if a>=z:raise ValueError()
        except (ValueError,ZoneInfoNotFoundError):raise Failure(422,'评论窗口需有效绝对时刻及IANA时区，开始早于结束。') from None
        if not window['market'].strip():raise Failure(422,'需明确分析市场/语料范围。')
        records=[]
        for r in source['records']:
            cells={c['field_id']:c['cell'] for c in r['cells']};known=lambda k:cells.get(k,{}).get('value') if cells.get(k,{}).get('state')=='known' else None
            item=dict(key=r['record_id'],review_id=known('review_id'),text=known('review_text'),observed_at=known('observed_at'),source_url=known('source_url'),published_at=known('published_at'),product_id=known('product_id'),state='eligible',reason=None)
            if any(not isinstance(item[k],str) or not item[k].strip() for k in ['review_id','text','observed_at','source_url']):item.update(state='excluded',reason='原文、评论标识、来源或观测时间未知，未猜测。')
            elif '\0' in item['text'] or any(0xd800<=ord(c)<=0xdfff for c in item['text']):raise Failure(422,'评论包含无效Unicode或空字节，未静默改写。')
            else:
                try:observed=instant(item['observed_at'])
                except ValueError:item.update(state='excluded',reason='观测时间无有效时区，未猜测。')
                else:
                    if not a<=observed<z:item.update(state='outside_window',reason='资料观测时间不在[start,end)，不是评论发表日期筛选。')
            records.append(item)
        ids={}
        for item in records:
            if item['state']=='eligible':ids.setdefault(item['review_id'],[]).append(item)
        for values in ids.values():
            if len(values)<2:continue
            signatures={encode({k:v for k,v in x.items() if k not in ['key','state','reason']}) for x in values}
            for x in values if len(signatures)>1 else values[1:]:x.update(state='conflicting_id' if len(signatures)>1 else 'duplicate',reason='同标识原始内容冲突，均排除。' if len(signatures)>1 else '同标识相同原文及来源，仅计首条，保留原记录。')
        rows=[dict(key=x['key'],text=x['text']) for x in records if x['state']=='eligible']
        if sum(len(x['text'].encode()) for x in rows)>65536:raise Failure(413,'评论总原文最多64KiB，未截断。')
        authority=self.access.guard(db,actor,w,'policy.read');refs=[p['review_snapshot'],p['model_version'],authority['authority_version']]
        return dict(rows=rows,records=records,refs=refs,source=source,model=model)
    def capacity(self,db,w):
        if db.execute("SELECT count(*) FROM jobs WHERE workspace=? AND json_extract(body,'$.operation_id')='analyzeCompetitorReviews' AND json_extract(body,'$.state') IN ('queued','running')",(w,)).fetchone()[0]>=5:raise Failure(409,'当前空间已有5个评论任务，请先查看或停止。','version_conflict')
    def submit(self,db,actor,w,p):self.access.guard(db,actor,w,'policy.prepare');self.capacity(db,w);ctx=self.prepare(db,actor,w,p);return self.store.new_job(db,actor,w,'analyzeCompetitorReviews',p,ctx['refs'])
    def calculate(self,ctx,encoder,check):return encoder.run(ctx['rows'],check) if ctx['rows'] else dict(request=None,receipt=None,no_inference_reason='no_eligible_reviews')
    def provenance(self,db,w,refs,rule=None):
        value=self.service.provenance(db,w,refs,rule)
        for source in value['inputs']:
            if source['origin']!='unverified_upload' or source['evidence_type']!='fixture':continue
            pending=[source['version']];seen=set();files={};observed=None
            while pending:
                ref=pending.pop()
                if ref['id'] in seen:continue
                if len(seen)>=200:raise Failure(413,'评论文件来源链超限，未猜测。')
                seen.add(ref['id']);obj,_=self.basis.object(db,w,ref)
                if obj.get('media_type')=='text/csv':files[ref['id']]=ref
                if 'snapshot' in obj:
                    observed=observed or obj['snapshot']['provenance']['as_of'];pending.extend(obj['snapshot']['input_versions'])
                pending.extend(obj.get('source_versions',[]))
            if len(files)==1:
                file=next(iter(files.values()));source.update(evidence_type='file_read',external=dict(platform='csv',account_id=w,resource_type='uploaded_file',external_id=file['id']),observed_at=observed or source['observed_at'])
        return value
    def publish(self,db,actor,w,p,prepared):
        ctx=self.prepare(db,actor,w,p)
        if ctx['rows']:
            request=prepared.get('request')
            if not isinstance(request,dict) or set(request)!={'assets','rows'} or request['rows']!=ctx['rows']:raise Failure(502,'评论提取请求与固定资料不同。','internal_error')
            validate(prepared['receipt'],request);analysis=summarize(prepared['receipt'])
        else:
            if prepared!=dict(request=None,receipt=None,no_inference_reason='no_eligible_reviews'):raise Failure(502,'无样本任务不能产生模型特征。','internal_error')
            analysis=summarize(dict(units=[]))
        if db.execute("SELECT count(*) FROM objects WHERE workspace=? AND kind='review_analysis'",(w,)).fetchone()[0]>=2000:raise Failure(413,'每空间最多2000份评论分析，旧版本未删除。')
        analysis.update(records=ctx['records'],window_basis='source_observed_at_not_review_publication');refs=ctx['refs'];provenance=self.provenance(db,w,refs,p['model_version']);provenance['gaps'].append(WARNING)
        evidence=self.provenance(db,w,[p['review_snapshot']])['inputs'][0]
        ledger=self.service.artifact(db,w,encode(dict(input=p,features=prepared,analysis=analysis,source_versions=refs)).encode(),'application/json',refs)
        themes={}
        for kind in ['strengths','pain_points']:
            themes[kind]=[dict(label=g['label'],count=dict(state='known',value=g['distinct_reviews']),examples=[dict(source=evidence,field='review_text@'+x['key'],position=dict(start=x['utf16_start'],end=x['utf16_end'],offset_unit='utf16_code_unit')) for x in g['examples'][:100]],gaps=[WARNING,'展示模型候选归类；计数是不同原始评论数，不是总体满意率。']+(['同主题片段超过100，仅首100定位显示；完整片段均保留在特征账本。'] if len(g['examples'])>100 else [])) for g in analysis[kind]]
        report=self.store.put(db,w,'review_analysis_report',dict(window=p['window'],sections=[dict(title='评论原话优点与痛点候选',text=WARNING,charts=[ledger],evidence=provenance['inputs'],gaps=provenance['gaps'])],source_versions=refs+[ledger['version']]))
        public_data=dict(**themes,report=report,provenance=provenance)
        value=self.store.put(db,w,'review_analysis',dict(payload=p,analysis=analysis,public_data=public_data,artifact=ledger,report=report,source_versions=refs+[ledger['version'],report['version']],created_at=now(),evaluation_only=True))
        result=self.public(value);self.contracts.definition('intelligence.schemas.json','analyzeCompetitorReviewsResult',result);return result,value['version']
    def public(self,v):return dict(requirement_id='REQ-028',operation_id='analyzeCompetitorReviews',data=v['public_data'])
    def read(self,db,actor,w,identifier):
        value,_=self.store.object(db,w,identifier,'review_analysis');self.object(db,actor,w,value['version'],'review_analysis');ctx=self.prepare(db,actor,w,value['payload'],False,False);head=db.execute('SELECT value FROM settings WHERE key=?',('review_model:'+w,)).fetchone()
        return dict(value,result=self.public(value),applicability='fixed_current' if head and json.loads(head[0])==ctx['model']['version'] and ctx['model']['definition']==definition() else 'historical',warning=WARNING)
    def guard_job(self,db,actor,w,job):
        row,current=self.store.job(db,w,job['id']);ctx=self.prepare(db,actor,w,json.loads(row['input']),False,False)
        if ctx['refs']!=current['input_versions']:raise Failure(409,'评论任务与固定输入不同。','version_conflict')
        if current['output_version']:
            value=self.read(db,actor,w,current['output_version']['id'])
            if value['version']!=current['output_version'] or value['result']!=json.loads(row['result']):raise Failure(409,'评论任务与固定结果不同。','version_conflict')
        return current
    def artifact_access(self,db,actor,w,v):
        rows=db.execute("SELECT body FROM objects WHERE workspace=? AND kind='review_analysis' AND json_extract(body,'$.artifact.version.id')=?",(w,v['version']['id'])).fetchall()
        for row in rows:self.read(db,actor,w,json.loads(row[0])['version']['id'])
