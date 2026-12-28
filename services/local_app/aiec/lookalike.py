"""Persisted seed/profile feature bindings and permission-bound Lookalike jobs."""
from dataclasses import dataclass
import json
import datetime
from pathlib import Path
from . import lookalike_compute as compute
from .audiences import Audiences
from .seeds import Seeds
from .service import Service
from .store import Failure,digest,encode,now


def processing_definition():
    return dict(method=compute.METHOD,source_sha256={n:digest(Path(__file__).with_name(n).read_bytes()) for n in ['lookalike.py','lookalike_compute.py']})


@dataclass(frozen=True)
class Verified:
    job_id:str
    context_sha256:str
    report_sha256:str


class Lookalike:
    def __init__(self,store,contracts):
        self.store,self.contracts=store,contracts;self.seeds=Seeds(store,contracts);self.service=Service(store,contracts);self.audiences=Audiences(store,contracts)

    def initialize(self):
        with self.store.connection() as db:
            db.executescript('CREATE TABLE IF NOT EXISTS lookalike_artifacts(workspace TEXT,id TEXT,PRIMARY KEY(workspace,id));CREATE TABLE IF NOT EXISTS lookalike_attempts(workspace TEXT,job TEXT,body TEXT,PRIMARY KEY(workspace,job));')
        with self.store.transaction() as db:
            for w in self.store.context(db)['workspaces']:
                key='lookalike_processor:'+w['id'];row=db.execute('SELECT value FROM settings WHERE key=?',(key,)).fetchone();ref=json.loads(row[0]) if row else None
                if not ref or self.store.object(db,w['id'],ref['id'],'lookalike_processor',ref)[0]['definition']!=processing_definition():
                    value=self.store.put(db,w['id'],'lookalike_processor',dict(definition=processing_definition(),created_at=now()));db.execute('INSERT OR REPLACE INTO settings VALUES(?,?)',(key,encode(value['version'])))

    def guard(self,db,actor,w):return self.seeds.guard(db,actor,w)

    def name(self,value):
        try:
            if not value.strip() or '\0' in value:raise ValueError('name')
            value.encode('utf-8')
        except (ValueError,UnicodeError):raise Failure(422,'名称不能为空、含NUL或无效Unicode。') from None

    def processor(self,db,w):
        row=db.execute('SELECT value FROM settings WHERE key=?',('lookalike_processor:'+w,)).fetchone()
        if not row:raise Failure(503,'相似扩展解析环境未登记。','capability_unverified')
        ref=json.loads(row[0]);value=self.store.object(db,w,ref['id'],'lookalike_processor',ref)[0]
        if value['definition']!=processing_definition():raise Failure(409,'相似扩展实现已改变，请重新核对环境及算法。','version_conflict')
        return value

    def setup(self,db,actor,w):
        return dict(usage_policy_ref=self.guard(db,actor,w),processing_version=self.processor(db,w)['version'],maximum_profiles=500,maximum_seed_identities=500,maximum_features=20,evaluation_only=True,purpose='analytics',global_pool_coverage='unverified')

    def lineage(self,db,actor,w,refs,cache=None):
        validated=set() if cache is None else set(cache);expanded=set();pending=list(refs)
        while pending:
            ref=pending.pop();key=encode(ref)
            if key in expanded:continue
            expanded.add(key);self.seeds.lineage(db,actor,w,[ref],validated);value,content=self.store.object(db,w,ref['id'],version=ref)
            if content is not None and value.get('byte_length')!=len(content):raise Failure(409,'相似扩展附件的字节数与固定元数据不同。','version_conflict')
            for body in [value,value.get('snapshot',{})]:
                pending+=body.get('input_versions',[])+body.get('source_versions',[])
                pending+=[v['version'] for v in body.get('provenance',{}).get('inputs',[])]
                for name in ['mapping_version','processing_version','usage_policy_ref']:
                    if body.get(name):pending.append(body[name])
                for name in ['quality_artifact','artifact','validation_artifact','report','file']:
                    if isinstance(body.get(name),dict) and 'version' in body[name]:pending.append(body[name]['version'])
            if len(expanded)>100:raise Failure(422,'本机相似扩展来源链最多100个固定依据。')
        if cache is not None:cache.update(validated)
        return [json.loads(v) for v in sorted(validated)]

    def source(self,db,actor,w,ref):
        self.lineage(db,actor,w,[ref]);source,quality,keys=self.audiences.source(db,w,ref)
        self.contracts.dataset_records(source['records'])
        return source,quality,keys

    def validate_feature(self,db,actor,w,payload):
        self.contracts.definition('local-lookalike.schema.json','FeatureCreate',payload);self.guard(db,actor,w)
        a,qa,ka=self.source(db,actor,w,payload['seed_profile_version']);c,qc,kc=self.source(db,actor,w,payload['candidate_pool'])
        if qa['consumer_namespace']!=qc['consumer_namespace'] or ka!=kc or a['snapshot']['mapping_version']!=c['snapshot']['mapping_version']:
            raise Failure(422,'种子画像与候选画像须明确共用消费者命名空间、身份键和映射口径，不能猜测跨来源身份。')
        fields={f['id']:f for f in a['snapshot']['fields']};other={f['id']:f for f in c['snapshot']['fields']};seen=set();features=[]
        for item in payload['features']:
            key=item['field_id'];f=fields.get(key)
            if key in seen or key in ka or not f or other.get(key)!=f or f['type'] not in ['integer','decimal','timestamp','text','boolean','string_list'] or f['sensitivity']!='ordinary':raise Failure(422,'特征须为双方定义一致的普通属性，不使用身份键或敏感字段。')
            seen.add(key)
            try:
                weight=compute.decimal_fraction(item['weight'])
                if not 0<weight<=100:raise ValueError('权重须大于0且不超过100。')
                if f['type'] in ['integer','decimal','timestamp']:
                    parse=compute.timestamp_fraction if f['type']=='timestamp' else compute.decimal_fraction
                    if parse(item['range_max'])<=parse(item['range_min']):raise ValueError('参考范围须递增。')
                elif item['range_min'] is not None or item['range_max'] is not None:raise ValueError('类别和集合特征不接受数值参考范围。')
            except (ValueError,TypeError,ArithmeticError):raise Failure(422,'特征权重或参考范围与字段类型不符。') from None
            if key.startswith('behavior:') and (qa['window']!=qc['window'] or qa['behavior_data_as_of']!=qc['behavior_data_as_of']):raise Failure(422,'行为派生特征须使用相同观察窗口及资料截至。')
            features.append(dict(item,type=f['type'],label=f['label']))
        if any(f['field_id'].startswith('tag:') for f in features):
            def tag_rules(source):
                refs=[]
                for ref in source['snapshot']['input_versions']:
                    v,_=self.store.object(db,w,ref['id'],version=ref)
                    if v.get('snapshot',{}).get('kind')=='tagged_consumer':refs.append(v['snapshot']['provenance']['rule_version'])
                return sorted({encode(v) for v in refs})
            if tag_rules(a)!=tag_rules(c):raise Failure(422,'标签特征须使用同一固定标签规则口径。')
        self.name(payload['name'])
        return dict(name=payload['name'],consumer_namespace=qa['consumer_namespace'],identity_fields=ka,features=features,seed_profile_version=payload['seed_profile_version'],candidate_pool=payload['candidate_pool'],input_versions=[payload['seed_profile_version'],payload['candidate_pool']],identity_normalization='case-sensitive-edge-trim')

    def create_feature(self,db,actor,w,payload):
        value=self.validate_feature(db,actor,w,payload);return self.store.put(db,w,'lookalike_features',dict(value,created_at=now(),evaluation_only=True))

    def validate_algorithm(self,db,actor,w,payload):
        self.contracts.definition('local-lookalike.schema.json','AlgorithmCreate',payload);self.guard(db,actor,w)
        try:
            threshold=compute.decimal_fraction(payload['minimum_similarity']);coverage=compute.decimal_fraction(payload['minimum_coverage'])
            if not 0<=threshold<=1 or not 0<coverage<=1:raise ValueError('Invalid range')
        except (ValueError,TypeError,ArithmeticError):raise Failure(422,'相似度阈值须在0至1，最低特征覆盖须大于0且不超过1。') from None
        self.name(payload['name'])
        processor=self.processor(db,w)
        if payload['processing_version']!=processor['version']:raise Failure(409,'相似算法环境已改变，请核对当前实现后保存。','version_conflict')
        return processor

    def create_algorithm(self,db,actor,w,payload):
        processor=self.validate_algorithm(db,actor,w,payload)
        return self.store.put(db,w,'lookalike_algorithm',dict(payload,method=compute.METHOD,processing_version=processor['version'],input_versions=[processor['version']],implementation=processor['definition'],created_at=now(),evaluation_only=True))

    def prepare(self,db,actor,w,payload):
        self.contracts.input('expandLookalike',payload)
        if payload.get('calculation_mode','business')!='evaluation' or payload.get('purpose','advertising')!='analytics':raise Failure(403,'相似扩展的业务及广告用途未核验，请明确选择本机evaluation/analytics。','policy_unconfirmed')
        authority=self.guard(db,actor,w)
        self.store.object(db,w,payload['usage_policy_ref']['id'],'authority',payload['usage_policy_ref'])
        if authority!=payload['usage_policy_ref']:raise Failure(409,'相似扩展用途依据已改变。','version_conflict')
        refs=[payload[n] for n in ['seed_version','candidate_pool','feature_version','algorithm_version','usage_policy_ref']];guards=self.lineage(db,actor,w,refs)
        seed=self.seeds.read(db,actor,w,payload['seed_version']['id']);feature=self.store.object(db,w,payload['feature_version']['id'],'lookalike_features',payload['feature_version'])[0];algorithm=self.store.object(db,w,payload['algorithm_version']['id'],'lookalike_algorithm',payload['algorithm_version'])[0]
        if feature['candidate_pool']!=payload['candidate_pool'] or seed['consumer_namespace']!=feature['consumer_namespace'] or seed['identity_fields']!=feature['identity_fields']:raise Failure(422,'种子、特征与候选池的固定身份口径不一致。')
        if algorithm['processing_version']!=self.processor(db,w)['version'] or algorithm['implementation']!=processing_definition():raise Failure(409,'算法实现已改变，请重新核对版本后另行提交。','version_conflict')
        a,qa,ka=self.source(db,actor,w,feature['seed_profile_version']);c,qc,kc=self.source(db,actor,w,payload['candidate_pool'])
        if max(len(a['records']),len(c['records']))>500 or len(encode(a).encode())+len(encode(c).encode())>compute.MAX_BYTES:raise Failure(413,'相似扩展种子与候选画像合计最多8MiB，各最多500条，整次未截断。')
        guard_map={v['id']:v for v in guards}
        artifact_ids=[r[0] for r in db.execute("SELECT id FROM objects WHERE workspace=? AND kind='artifact' AND id IN ("+','.join('?' for _ in guard_map)+')',(w,*guard_map))]
        return dict(guards=guards,guard_artifact_ids=sorted(artifact_ids),seed=seed,feature=feature,algorithm=algorithm,seed_source=a,candidate_source=c,seed_quality=qa,candidate_quality=qc,refs=refs,exclude_seed=payload['exclude_seed'],maximum_count=payload['maximum_count'])

    def check_inputs(self,db,actor,w,payload,refs,context=None):
        if context is None:
            current=self.prepare(db,actor,w,payload)
            if current['refs']!=refs:raise Failure(409,'相似扩展的固定输入已改变。','version_conflict')
            return
        self.guard(db,actor,w)
        if context['refs']!=refs or context['algorithm']['processing_version']!=self.processor(db,w)['version']:raise Failure(409,'相似扩展固定输入或算法实现已改变。','version_conflict')
        # Resource versions are immutable through the API. During the CPU loop check
        # mutable origin/role/expiry controls; full content hashes and record schemas
        # are checked at preparation, recording and final publication.
        ids=[v['id'] for v in context['guards']]
        origins=list(db.execute('SELECT id,origin FROM origins WHERE id IN ('+','.join('?' for _ in ids)+')',ids))
        if len(origins)!=len(ids) or any(r[1] not in ['fictional','vendor_sample','vendor_test_api','first_party','unverified_upload'] for r in origins):raise Failure(403,'相似扩展来源已撤回或不能用于本机分析。','policy_unconfirmed')
        refs_by_id={v['id']:v for v in context['guards']}
        for identifier in context['guard_artifact_ids']:
            row=db.execute('SELECT body,length(content) FROM objects WHERE workspace=? AND id=?',(w,identifier)).fetchone()
            if not row:raise Failure(404,'相似扩展依据附件不可访问。','not_found')
            value=json.loads(row[0])
            if value['version']!=refs_by_id[identifier] or value.get('download_state')!='ready' or value.get('byte_length')!=row[1]:raise Failure(409,'相似扩展依据附件当前不可读取。','version_conflict')
            if value.get('expires_at'):
                try:
                    expires=datetime.datetime.fromisoformat(value['expires_at'])
                    if expires.tzinfo is None or expires<=datetime.datetime.now(datetime.timezone.utc):raise ValueError('expired')
                except (ValueError,TypeError):raise Failure(409,'相似扩展依据附件已到期或期限未知。','version_conflict') from None

    def calculate(self,context,check):return compute.calculate(context,check)

    def verify(self,context,prepared,check,job):
        # The second deterministic pass runs outside the publication transaction.
        # This rejects a corrupt intermediate without holding SQLite's write lock for pairwise work.
        if compute.calculate(context,check)!=prepared:raise Failure(502,'相似扩展处理记录与固定输入的重新计算不同。','internal_error')
        return Verified(job,digest(context),digest(prepared))

    def begin(self,db,actor,w,job,payload):
        context=self.prepare(db,actor,w,payload);old=db.execute('SELECT body FROM lookalike_attempts WHERE workspace=? AND job=?',(w,job)).fetchone();history=[]
        if old:
            previous=json.loads(old[0]);history=previous.get('previous_runs',[])+[{k:v for k,v in previous.items() if k!='previous_runs'}]
        value=dict(job_id=job,input_versions=context['refs'],state='running',started_at=now(),finished_at=None,report=None,previous_runs=history[-10:]);db.execute('INSERT OR REPLACE INTO lookalike_attempts VALUES(?,?,?)',(w,job,encode(value)))

    def record(self,db,actor,w,job,payload,prepared,verified):
        context=self.prepare(db,actor,w,payload)
        if not isinstance(verified,Verified) or verified!=Verified(job,digest(context),digest(prepared)):raise Failure(502,'相似扩展处理回执未通过固定输入核对。','internal_error')
        value=self.attempt(db,actor,w,job);artifact=self.service.artifact(db,w,encode(prepared).encode(),'application/json',context['refs'],'unverified_upload');db.execute('INSERT INTO lookalike_artifacts VALUES(?,?)',(w,artifact['version']['id']));value['report']=artifact;db.execute('UPDATE lookalike_attempts SET body=? WHERE workspace=? AND job=?',(encode(value),w,job))

    def attempt(self,db,actor,w,job):
        row=db.execute('SELECT body FROM lookalike_attempts WHERE workspace=? AND job=?',(w,job)).fetchone()
        if not row:raise Failure(404,'相似扩展任务尚无处理记录。','not_found')
        value=json.loads(row[0]);self.lineage(db,actor,w,value['input_versions'])
        for run in [value,*value.get('previous_runs',[])]:
            if run.get('report'):self.lineage(db,actor,w,[run['report']['version']])
        return value

    def state(self,db,w,job,state):
        row=db.execute('SELECT body FROM lookalike_attempts WHERE workspace=? AND job=?',(w,job)).fetchone()
        if row:
            value=json.loads(row[0]);value.update(state=state,finished_at=now());db.execute('UPDATE lookalike_attempts SET body=? WHERE workspace=? AND job=?',(encode(value),w,job))

    def publish(self,db,actor,w,job,payload,prepared,verified):
        context=self.prepare(db,actor,w,payload)
        if not isinstance(verified,Verified) or verified!=Verified(job,digest(context),digest(prepared)):raise Failure(502,'相似扩展依据已改变，未发布。','internal_error')
        attempt=self.attempt(db,actor,w,job)
        if not attempt['report']:raise Failure(409,'相似扩展尚无固定处理账本。','version_conflict')
        _,raw=self.store.object(db,w,attempt['report']['version']['id'],'artifact',attempt['report']['version'])
        if json.loads(raw)!=prepared:raise Failure(409,'保存账本与待发布扩展结果不同。','version_conflict')
        if not prepared['usable_seed_count']:raise Failure(422,'没有可用的种子画像特征，未发布扩展包；原种子及处理账本保留。')
        provenance=self.service.provenance(db,w,context['refs']);provenance['gaps']+=['仅对明确所选候选资料作本机分析，不证明全球流量覆盖、业务效果、平台匹配或广告用途。']
        package=dict(format='aiec-lookalike-package-v1',purpose='analytics',evaluation_only=True,advertising_eligibility='unverified',consumer_namespace=prepared['consumer_namespace'],identity_fields=prepared['identity_fields'],members=prepared['selected'],input_versions=context['refs'],exclude_seed=payload['exclude_seed'],method=compute.METHOD,minimum_similarity=context['algorithm']['minimum_similarity'],minimum_coverage=context['algorithm']['minimum_coverage'],validation_artifact=attempt['report'],provenance=provenance)
        artifact=self.service.artifact(db,w,encode(package).encode(),'application/json',context['refs']+[attempt['report']['version']],'unverified_upload');db.execute('INSERT INTO lookalike_artifacts VALUES(?,?)',(w,artifact['version']['id']))
        unknown_window=dict(state='unknown',value=None,reason='固定输入的技术结果没有已确认的业务效果观察窗和市场定义。')
        evaluations=[dict(key=key,definition_version=payload['algorithm_version'],value=value,unit=unit,currency=None,numerator=numerator,denominator=denominator,window=unknown_window,sources=provenance['inputs']) for key,value,unit,numerator,denominator in [('selected_candidates',dict(state='known',value=prepared['selected_count']),'count',None,None),('business_effectiveness',dict(state='unknown',value=None,reason='尚无经确认的效果样本及业务指标定义，不能把相似度当转化率。'),'ratio',None,None)]]
        for metric in evaluations:self.contracts.definition('local-lookalike.schema.json','Evaluation',metric)
        value=self.store.put(db,w,'lookalike_result',dict(job_id=job,artifact=artifact,validation_artifact=attempt['report'],input_versions=context['refs'],selected_count=prepared['selected_count'],seed_version=payload['seed_version'],candidate_pool=payload['candidate_pool'],feature_version=payload['feature_version'],algorithm_version=payload['algorithm_version'],evaluations=evaluations,provenance=provenance,created_at=now(),evaluation_only=True,advertising_eligibility='unverified',consumer_namespace=prepared['consumer_namespace']),origin='unverified_upload')
        result=dict(requirement_id='REQ-008',operation_id='expandLookalike',data=dict(expansion_version=value['version'],artifact=artifact,evaluations=evaluations,provenance=provenance));self.contracts.definition('marketing.schemas.json','expandLookalikeResult',result);self.state(db,w,job,'succeeded');return result,value['version']

    def read(self,db,actor,w,identifier,cache=None):
        value=self.store.object(db,w,identifier,'lookalike_result')[0];self.lineage(db,actor,w,[value['version']],cache)
        for key in ['artifact','validation_artifact']:self.lineage(db,actor,w,[value[key]['version']],cache)
        return value

    def artifact_access(self,db,actor,w,value):
        if db.execute('SELECT 1 FROM lookalike_artifacts WHERE workspace=? AND id=?',(w,value['version']['id'])).fetchone():self.lineage(db,actor,w,[value['version']])

    def listing(self,db,actor,w,kind,limit=20,cursor=None):
        self.guard(db,actor,w);ids=[];unavailable=False;cache=set()
        where="kind='dataset' AND json_extract(body,'$.snapshot.kind')='profile'" if kind=='profile' else 'kind=?'
        params=(w,) if kind=='profile' else (w,kind)
        for row in db.execute('SELECT id FROM objects WHERE workspace=? AND '+where+' ORDER BY created DESC,id DESC',params):
            try:
                if kind=='profile':self.source(db,actor,w,self.store.object(db,w,row[0])[0]['version'])
                elif kind=='lookalike_result':self.read(db,actor,w,row[0],cache)
                else:self.lineage(db,actor,w,[self.store.object(db,w,row[0])[0]['version']],cache)
                ids.append(row[0])
            except Failure as error:
                if error.status not in ([403,404,409,422] if kind=='profile' else [403,404,409]):raise
                unavailable=True
        page=self.store.page(db,actor,w,encode(dict(scope='lookalike_'+kind,limit=limit)),ids,dict(id=w,revision=1,sha256=digest(ids)),limit,cursor);items=[]
        for identifier in page['items']:
            try:
                value=self.store.object(db,w,identifier)[0]
                if kind=='profile':
                    source,q,keys=self.source(db,actor,w,value['version']);items.append(dict(version=value['version'],name=source['snapshot']['name'],fields=source['snapshot']['fields'],consumer_namespace=q['consumer_namespace'],identity_fields=keys,mapping_version=source['snapshot']['mapping_version'],window=q['window'],behavior_data_as_of=q['behavior_data_as_of'],state=source['snapshot']['state']))
                elif kind=='lookalike_result':
                    value=self.read(db,actor,w,identifier);items.append({k:v for k,v in value.items() if k in ['version','job_id','created_at','selected_count','consumer_namespace','evaluation_only','advertising_eligibility']})
                else:self.lineage(db,actor,w,[value['version']]);items.append(value)
            except Failure as error:
                if error.status not in ([403,404,409,422] if kind=='profile' else [403,404,409]):raise
                unavailable=True
        page.update(items=items,unavailable_history=unavailable);return page
