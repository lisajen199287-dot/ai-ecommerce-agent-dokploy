"""Versioned product research inputs, source declarations and original scoring job."""
import json
from pathlib import Path
from zoneinfo import ZoneInfo,ZoneInfoNotFoundError
from .store import Failure,digest,encode,now
from .supply_demand import SupplyDemand
from .profit import Profit
from .conditions import instant
from .product_potential_compute import METHOD,COLUMNS,WARNING,readable,policy_definition,calculate

def implementation():
    return dict(method=METHOD,source_sha256={name:digest(Path(__file__).with_name(name).read_bytes()) for name in ['product_potential.py','product_potential_compute.py']},training=False,ranking='exact_rational',prediction_probability=False)

class ProductPotential:
    def __init__(self,store,contracts):
        self.store,self.contracts=store,contracts
        self.basis=SupplyDemand(store,contracts);self.access=self.basis.access;self.service=self.basis.service
        self.profit=Profit(store,contracts)
    def initialize(self):
        with self.store.connection() as db:db.execute('CREATE TABLE IF NOT EXISTS potential_heads(workspace TEXT,kind TEXT,id TEXT,ref TEXT NOT NULL,PRIMARY KEY(workspace,kind,id))')
    def object(self,db,actor,w,ref,kind=None):
        self.basis.lineage(db,actor,w,[ref]);return self.basis.object(db,w,ref,kind)[0]
    def head(self,db,w,kind,identifier):
        row=db.execute('SELECT ref FROM potential_heads WHERE workspace=? AND kind=? AND id=?',(w,kind,identifier)).fetchone()
        return json.loads(row[0]) if row else None
    def version(self,db,actor,w,ref,kind,current=False,runtime=False):
        v=self.object(db,actor,w,ref,'potential_'+kind);head=self.head(db,w,kind,v['logical_id'])
        if head is None:raise Failure(404,'新品或评分规则不可访问。','not_found')
        if current and (ref!=head or kind=='policy' and not v['definition']['active']):raise Failure(409,'新品或评分规则已更新/暂停，请载入当前版本。','version_conflict')
        if runtime and kind=='policy' and v['engine']!=implementation():raise Failure(409,'评分实现已变化，请另存规则版本。','version_conflict')
        return v
    def cost(self,db,actor,w,ref,index,currency,runtime=True):
        v=self.object(db,actor,w,ref,'profit_scenario')
        if type(index) is not int or not 0<=index<len(v['scenarios']):raise Failure(422,'需明确选择原利润方案中的单一定价情景。')
        scenario=v['scenarios'][index]
        if scenario['input']['price']['currency']!=currency:raise Failure(422,'新品币种与成本情景不同，未自动换汇。')
        if runtime and self.profit.calculate(db,w,scenario['input'])!=scenario['result']:raise Failure(409,'原利润情景与固定成本复算不符。','version_conflict')
        return v
    def save(self,db,actor,w,kind,identifier,p):
        authority=self.access.guard(db,actor,w,'policy.prepare');self.contracts.definition('common.schema.json','Id',identifier)
        if kind=='policy':policy_definition(p)
        elif kind=='product':
            keys={'title','sku','category','segment','currency','window','cost_scenario_version','cost_scenario_index','expected_version','confirmed_scope'}
            if not isinstance(p,dict) or set(p)!=keys or p['confirmed_scope'] is not True:raise Failure(422,'新品需要明确身份、范围、成本情景及匹配确认。')
            for name,limit in [('title',500),('sku',200),('category',200),('segment',200),('currency',3)]:readable(p[name],limit,name)
            self.window(p['window'])
            self.cost(db,actor,w,p['cost_scenario_version'],p['cost_scenario_index'],p['currency'])
        else:raise Failure(422,'不支持此评分准备类型。')
        old=self.head(db,w,kind,identifier)
        if old!=p['expected_version']:raise Failure(409,'已有更新版本，请载入当前内容。','version_conflict')
        if old:self.version(db,actor,w,old,kind)
        if not old and db.execute('SELECT count(*) FROM potential_heads WHERE workspace=? AND kind=?',(w,kind)).fetchone()[0]>=100:raise Failure(413,'每类评分准备最多100项。')
        if db.execute('SELECT count(*) FROM objects WHERE workspace=? AND kind=?',(w,'potential_'+kind)).fetchone()[0]>=2000:raise Failure(413,'每类准备最多2000历史版本，未删除。')
        refs=[authority['authority_version']]+([p['cost_scenario_version']] if kind=='product' else [])
        v=self.store.put(db,w,'potential_'+kind,dict(logical_id=identifier,definition={k:v for k,v in p.items() if k not in ['expected_version','confirmed_scope','confirmed_assumptions']},engine=implementation() if kind=='policy' else None,usage_policy_ref=authority['authority_version'],source_versions=refs,created_by=actor,created_at=now(),research_assumptions_only=True),revision=old['revision']+1 if old else 1)
        db.execute('INSERT OR REPLACE INTO potential_heads VALUES(?,?,?,?)',(w,kind,identifier,encode(v['version'])));return v
    def window(self,v):
        try:
            if not isinstance(v,dict) or set(v)!={'start','end','market','time_zone'}:raise ValueError()
            readable(v['market'],200,'市场');ZoneInfo(v['time_zone']);a,z=instant(v['start']),instant(v['end'])
            if a>=z or z>instant(now()):raise ValueError()
        except (ValueError,TypeError,ZoneInfoNotFoundError):raise Failure(422,'需明确市场、IANA时区和已结束的完整绝对窗口。') from None
    def source(self,db,actor,w,ref,role):
        wrapper=self.object(db,actor,w,ref,'potential_source')
        if wrapper['role']!=role:raise Failure(422,'趋势、竞争和供应链来源角色不能互换。')
        dataset=self.object(db,actor,w,wrapper['dataset_version'],'dataset');s=dataset['snapshot']
        if s['state']!='ready' or s['created_for']!='analytics' or s['kind']!='source_document' or s['base_kind']!='source_document':raise Failure(422,'评分来源需为完整可用的原始source_document。')
        fields=s['fields']
        if len(fields)!=len(COLUMNS) or {v['id'] for v in fields}!=set(COLUMNS) or any(v['type']!=('identifier' if v['id'] in ['record_id','segment'] else 'text') for v in fields):raise Failure(422,'评分来源使用明确15列协议，字段需保留原文类型。')
        if len(dataset['records'])>500 or len(encode(dataset).encode())>8388608:raise Failure(413,'评分来源最多500行/8MiB，未截断。')
        return wrapper,dataset
    def declare_source(self,db,actor,w,p):
        authority=self.access.guard(db,actor,w,'policy.prepare')
        if not isinstance(p,dict) or set(p)!={'source_version','role','confirmed_semantics'} or p['role'] not in ['trend','competition','supply'] or p['confirmed_semantics'] is not True:raise Failure(422,'需明确固定原始来源、角色和字段语义。')
        raw=self.object(db,actor,w,p['source_version'],'dataset');fingerprint=digest(dict(ref=p['source_version'],role=p['role'],protocol=list(COLUMNS),authority=authority['authority_version']))
        row=db.execute("SELECT body FROM objects WHERE workspace=? AND kind='potential_source' AND json_extract(body,'$.fingerprint')=?",(w,fingerprint)).fetchone()
        if row:
            value=json.loads(row[0]);self.source(db,actor,w,value['version'],p['role']);return value
        if db.execute("SELECT count(*) FROM objects WHERE workspace=? AND kind='potential_source'",(w,)).fetchone()[0]>=2000:raise Failure(413,'评分来源声明最多2000版。')
        value=self.store.put(db,w,'potential_source',dict(dataset_version=p['source_version'],role=p['role'],fingerprint=fingerprint,source_versions=[p['source_version'],authority['authority_version']],usage_policy_ref=authority['authority_version'],created_at=now(),created_by=actor,semantics='operator_declared_not_independently_verified'),origin=self.store.origin(db,w,p['source_version']['id']))
        self.source(db,actor,w,value['version'],p['role'])
        observation=db.execute('SELECT body FROM source_observations WHERE id=?',(p['source_version']['id'],)).fetchone()
        if observation:metadata=json.loads(observation[0])
        else:
            files=[ref for ref in raw['snapshot']['input_versions'] if db.execute("SELECT 1 FROM objects WHERE workspace=? AND id=? AND kind='artifact'",(w,ref['id'])).fetchone()]
            if len(files)!=1:raise Failure(422,'原始CSV文件身份不唯一，未猜测。')
            file=self.object(db,actor,w,files[0],'artifact')
            if file['media_type']!='text/csv':raise Failure(422,'评分入口需要明确原始CSV。')
            metadata=dict(evidence_type='file_read',external=dict(platform='csv',account_id=w,resource_type='uploaded_file',external_id=files[0]['id']),observed_at=now(),retention='approved_persistent',policy_ref=authority['authority_version'])
        db.execute('INSERT INTO source_observations VALUES(?,?)',(value['version']['id'],encode(metadata)));return value
    def prepare(self,db,actor,w,p,current=True,runtime=True):
        if not isinstance(p,dict):raise Failure(422,'需完整新品评分输入。')
        public={k:v for k,v in p.items() if k!='_analysis_as_of'};self.contracts.input('scoreProductPotential',public)
        self.access.guard(db,actor,w,'policy.read');refs=[public[k] for k in ['product_version','trend_version','competitor_version','supply_chain_version','cost_scenario_version','scoring_policy_version']];self.basis.lineage(db,actor,w,refs)
        product=self.version(db,actor,w,p['product_version'],'product',current)
        policy=self.version(db,actor,w,p['scoring_policy_version'],'policy',current,runtime)
        d=product['definition'];self.window(d['window'])
        if d['cost_scenario_version']!=p['cost_scenario_version']:raise Failure(422,'成本方案与已确认新品匹配不同。')
        cost=self.cost(db,actor,w,p['cost_scenario_version'],d['cost_scenario_index'],d['currency'],runtime)
        data={}
        for role,key in [('trend','trend_version'),('competition','competitor_version'),('supply','supply_chain_version')]:data[role]=self.source(db,actor,w,p[key],role)[1]
        asof=p.get('_analysis_as_of') or now();at=instant(asof)
        return dict(product=product,policy=policy,cost=cost,**data,refs=refs,payload=p,as_of=asof,as_of_instant=at)
    def capacity(self,db,w):
        if db.execute("SELECT count(*) FROM jobs WHERE workspace=? AND json_extract(body,'$.operation_id')='scoreProductPotential' AND json_extract(body,'$.state') IN ('queued','running')",(w,)).fetchone()[0]>=5:raise Failure(409,'当前空间已有5个评分任务，请先查看完成或停止。','version_conflict')
    def submit(self,db,actor,w,p):
        self.access.guard(db,actor,w,'policy.prepare');self.capacity(db,w);fixed=dict(p,_analysis_as_of=now());ctx=self.prepare(db,actor,w,fixed)
        return self.store.new_job(db,actor,w,'scoreProductPotential',fixed,ctx['refs'])
    def calculate(self,ctx,check):return calculate(ctx,check)
    def publish(self,db,actor,w,p,prepared):
        ctx=self.prepare(db,actor,w,p)
        if self.calculate(ctx,lambda:None)!=prepared:raise Failure(502,'评分与固定输入复算不同，整次未发布。','internal_error')
        if db.execute("SELECT count(*) FROM objects WHERE workspace=? AND kind='potential_result'",(w,)).fetchone()[0]>=2000:raise Failure(413,'评分结果最多2000份，未删除历史。')
        refs=ctx['refs'];provenance=self.service.provenance(db,w,refs,p['scoring_policy_version']);provenance['gaps'] += [WARNING]+prepared['gaps']
        ledger=self.service.artifact(db,w,encode(dict(analysis=prepared,input=p,policy=ctx['policy'],cost=ctx['cost'],source_versions=refs)).encode(),'application/json',refs)
        report=self.store.put(db,w,'potential_report',dict(window=ctx['product']['definition']['window'],sections=[dict(title='新品多维潜力研究',text=WARNING+' 四维公式、原值、权重、贡献和缺失见固定JSON账本；缺失不补零、不重分权重。',charts=[ledger],evidence=provenance['inputs'],gaps=provenance['gaps'])],source_versions=refs))
        score=dict(state='known',value=prepared['score']) if prepared['score'] is not None else dict(state='unknown',value=None,reason='维度不完整，未计算总分或重新分配缺失权重。')
        item=dict(subject_id=ctx['product']['logical_id'],score=score,reasons=[WARNING]+prepared['gaps'],evidence=provenance['inputs'])
        result=dict(requirement_id='REQ-031',operation_id='scoreProductPotential',data=dict(score=item,report=report,provenance=provenance));self.contracts.definition('intelligence.schemas.json','scoreProductPotentialResult',result)
        v=self.store.put(db,w,'potential_result',dict(payload=p,analysis=prepared,result=result,artifact=ledger,created_at=now(),source_versions=refs+[ledger['version'],report['version']]))
        return result,v['version']
    def read(self,db,actor,w,identifier):
        v,_=self.store.object(db,w,identifier,'potential_result');self.object(db,actor,w,v['version'],'potential_result');ctx=self.prepare(db,actor,w,v['payload'],False,False)
        current=all(self.head(db,w,kind,ctx[k]['logical_id'])==ctx[k]['version'] for kind,k in [('product','product'),('policy','policy')]) and ctx['policy']['definition']['active'] and ctx['policy']['engine']==implementation()
        return dict(v,applicability='fixed_current' if current else 'historical',warning=WARNING)
    def guard_job(self,db,actor,w,job):
        row,current=self.store.job(db,w,job['id']);ctx=self.prepare(db,actor,w,json.loads(row['input']),False,False)
        if ctx['refs']!=current['input_versions']:raise Failure(409,'评分任务与固定输入不同。','version_conflict')
        if current['output_version']:
            v=self.read(db,actor,w,current['output_version']['id'])
            if v['version']!=current['output_version'] or v['result']!=json.loads(row['result']):raise Failure(409,'评分任务与固定结果不同。','version_conflict')
        return current
    def artifact_access(self,db,actor,w,value):
        row=db.execute("SELECT id FROM objects WHERE workspace=? AND kind='potential_result' AND json_extract(body,'$.artifact.version.id')=?",(w,value['version']['id'])).fetchone()
        if row:
            v=self.read(db,actor,w,row[0]);artifact,content=self.basis.object(db,w,value['version'],'artifact')
            if artifact!=value or v['artifact']!=value or len(content)!=value['byte_length']:raise Failure(409,'评分附件与固定结果不同。','version_conflict')
