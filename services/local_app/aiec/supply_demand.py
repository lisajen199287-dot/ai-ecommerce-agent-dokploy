"""Fixed observed supply/demand analysis, reference forecast and complete lineage."""
import copy,json
from datetime import datetime,timezone
from pathlib import Path
from zoneinfo import ZoneInfo,ZoneInfoNotFoundError
from .access import PolicyAccess
from .conditions import instant
from .event_calendar import Calendar
from .service import Service
from .store import Failure,digest,encode,now
from .supply_demand_compute import METHOD,FIELDS,readable,validate_definition,calculate

WARNING='按声明的搜索量、商品数及阈值试算；来源覆盖与业务效果尚未独立验证，不保证实际蓝海或销售收益。'
def definition():
    return dict(method=METHOD,source_sha256={n:digest(Path(__file__).with_name(n).read_bytes()) for n in ['supply_demand.py','supply_demand_compute.py']},training=False,ranking='exact_rational',forecast_use='traceable_context_only_no_unit_conversion')

class SupplyDemand:
    def __init__(self,store,contracts):
        self.store,self.contracts=store,contracts;self.access=PolicyAccess(store);self.service=Service(store,contracts)
    def initialize(self):
        with self.store.connection() as db:db.execute('CREATE TABLE IF NOT EXISTS supply_demand_algorithm_heads(workspace TEXT,id TEXT,ref TEXT NOT NULL,PRIMARY KEY(workspace,id))')
    def object(self,db,w,ref,kind=None):
        self.contracts.definition('common.schema.json','VersionRef',ref)
        v,content=self.store.object(db,w,ref['id'],kind,ref);body=copy.deepcopy(v);body.pop('version')
        if 'snapshot' in body:body['snapshot'].pop('version',None)
        if digest(content if content is not None else body)!=ref['sha256']:raise Failure(409,'供需依据摘要与固定版本不同。','version_conflict')
        return v,content
    def lineage(self,db,actor,w,refs):
        authority=self.access.guard(db,actor,w,'policy.read');pending=list(refs)+[authority['authority_version']];seen=set()
        while pending:
            ref=pending.pop();key=encode(ref)
            if key in seen:continue
            if len(seen)>=200:raise Failure(413,'供需来源链超过200个固定引用，未截断。')
            seen.add(key);v,_=self.object(db,w,ref)
            permission=v.get('permission') or v.get('definition',{}).get('permission')
            if permission is not None and 'analytics' not in permission.get('purposes',[]):raise Failure(403,'当前来源未保留分析用途许可。','policy_unconfirmed')
            if self.store.origin(db,w,ref['id']) not in ['fictional','unverified_upload','vendor_sample','vendor_test_api','first_party']:raise Failure(403,'供需依据的当前来源已不可用于本机分析。','policy_unconfirmed')
            if 'download_state' in v and (v['download_state']!='ready' or v.get('expires_at') and instant(v['expires_at'])<=instant(now())):raise Failure(403,'来源附件已不可用或过期。','policy_unconfirmed')
            pending.extend(v.get('source_versions',[]));pending.extend(v.get('input_versions',[]))
            for field in ['artifact_version','evaluation_policy_version','mapping_version','usage_policy_ref']:
                if isinstance(v.get(field),dict):pending.append(v[field])
            if 'snapshot' in v:
                s=v['snapshot']
                if s['state']=='quarantined':raise Failure(403,'隔离来源不能用于供需建议。','policy_unconfirmed')
                pending.extend(s.get('input_versions',[]))
                if s.get('mapping_version'):pending.append(s['mapping_version'])
                pending.extend(x['version'] for x in s.get('provenance',{}).get('inputs',[]))
            pending.extend(x['version'] for x in v.get('provenance',{}).get('inputs',[]))
        from .tag_knowledge import TagKnowledge
        TagKnowledge(self.store,self.contracts).guard_dependencies(db,actor,w,refs)
        return authority
    def algorithm(self,db,actor,w,ref,current=False,runtime=False):
        self.lineage(db,actor,w,[ref]);v,_=self.object(db,w,ref,'supply_demand_algorithm')
        if self.store.origin(db,w,ref['id'])!='first_party':raise Failure(403,'供需算法已撤回。','policy_unconfirmed')
        row=db.execute('SELECT ref FROM supply_demand_algorithm_heads WHERE workspace=? AND id=?',(w,v['algorithm_id'])).fetchone()
        if not row:raise Failure(404,'供需算法不可访问。','not_found')
        if current and (json.loads(row[0])!=ref or not v['definition']['active']):raise Failure(409,'供需算法已暂停或改版，旧任务未自动换据。','version_conflict')
        if runtime and v['engine']!=definition():raise Failure(409,'固定供需算法实现已变化，请另存新版本。','version_conflict')
        return v
    def save_algorithm(self,db,actor,w,identifier,p):
        authority=self.access.guard(db,actor,w,'policy.prepare');self.contracts.definition('common.schema.json','Id',identifier);validate_definition(p)
        row=db.execute('SELECT ref FROM supply_demand_algorithm_heads WHERE workspace=? AND id=?',(w,identifier)).fetchone();old=json.loads(row[0]) if row else None
        if old!=p['expected_version']:raise Failure(409,'供需算法已有新版本，请载入当前内容。','version_conflict')
        if old:self.algorithm(db,actor,w,old)
        if not row and db.execute('SELECT count(*) FROM supply_demand_algorithm_heads WHERE workspace=?',(w,)).fetchone()[0]>=100:raise Failure(413,'每个空间最多100份供需算法。')
        if db.execute("SELECT count(*) FROM objects WHERE workspace=? AND kind='supply_demand_algorithm'",(w,)).fetchone()[0]>=2000:raise Failure(413,'供需算法最多2000版本，历史未删除。')
        body=dict(algorithm_id=identifier,definition={k:v for k,v in p.items() if k not in ['expected_version','confirmed_assumptions']},engine=definition(),usage_policy_ref=authority['authority_version'],confirmed_assumptions=True,created_at=now(),created_by=actor,source_versions=[authority['authority_version']])
        v=self.store.put(db,w,'supply_demand_algorithm',body,revision=old['revision']+1 if old else 1)
        db.execute('INSERT OR REPLACE INTO supply_demand_algorithm_heads VALUES(?,?,?)',(w,identifier,encode(v['version'])));return v
    def derive_metric(self,db,actor,w,p):
        authority=self.access.guard(db,actor,w,'policy.prepare')
        if not isinstance(p,dict) or set(p)!={'source_version','role','confirmed_semantics'} or p['role'] not in ['demand','supply'] or p['confirmed_semantics'] is not True:raise Failure(422,'需固定原始文档、明确需求/供给角色并确认列的含义。')
        self.lineage(db,actor,w,[p['source_version']]);source,_=self.object(db,w,p['source_version'],'dataset');s=source['snapshot']
        if s.get('base_kind')!='source_document' or s['state']!='ready' or s.get('created_for')!='analytics':raise Failure(422,'需完整可用的source_document原始观测资料，不能将缺失或部分来源当完整指标。')
        if len(encode(source).encode())>8388608:raise Failure(413,'单份供需原始观测最多8MiB，未截断。')
        fingerprint=digest(dict(source_version=p['source_version'],role=p['role'],parser=definition(),authority=authority['authority_version']))
        cached=db.execute("SELECT id FROM objects WHERE workspace=? AND kind='dataset' AND json_extract(body,'$.supply_demand_declaration_fingerprint')=?",(w,fingerprint)).fetchone()
        if cached:
            v,_=self.store.object(db,w,cached[0],'dataset');self.lineage(db,actor,w,[v['version']]);return dict(snapshot=v['snapshot'],role=p['role'],source_version=p['source_version'],values_unchanged=True,types_explicitly_derived=True)
        if db.execute("SELECT count(*) FROM objects WHERE workspace=? AND kind='dataset' AND json_extract(body,'$.supply_demand_role') IS NOT NULL",(w,)).fetchone()[0]>=2000:raise Failure(413,'每个空间最多2000份供需度量快照，旧版本未删除。')
        fields={f['id']:f for f in s['fields']}
        if not set(FIELDS)<=set(fields) or fields['count']['type'] not in ['text','identifier','integer'] or any(fields[k]['type'] not in ['text','identifier','timestamp'] for k in ['window_start','window_end','observed_at']):raise Failure(422,'原始资料需明确12列表头的整数/绝对时刻类型，未猜测字段。')
        if not 1<=len(source['records'])<=500:raise Failure(413,'每份供需度量需要1至500条原始观测。')
        from .supply_demand_compute import count
        for r in source['records']:
            cells={c['field_id']:c['cell'] for c in r['cells']}
            for k in ['count','window_start','window_end','observed_at']:
                c=cells.get(k,{})
                if c.get('type')!=fields[k]['type']:raise Failure(422,'原始记录'+r['record_id']+'的'+k+'单元类型与声明不同。')
                if c.get('state')=='known':
                    try:count(c['value'],'观测计数') if k=='count' else instant(c['value'])
                    except (ValueError,Failure):raise Failure(422,'原始记录'+r['record_id']+'的'+k+'未通过明确类型校验，原文保持。') from None
        refs=[p['source_version'],authority['authority_version']]
        declaration=self.store.put(db,w,'supply_demand_metric_definition',dict(method='explicit-whole-window-count-declaration-v1',role=p['role'],fields=list(FIELDS),confirmed_semantics=True,parser=definition(),created_at=now(),created_by=actor,source_versions=refs))
        refs=[p['source_version'],declaration['version']]
        records=copy.deepcopy(source['records']);typed_fields=copy.deepcopy(s['fields']);types=dict(count='integer',window_start='timestamp',window_end='timestamp',observed_at='timestamp')
        for f in typed_fields:
            if f['id'] in types:f['type']=types[f['id']]
        for r in records:
            for c in r['cells']:
                if c['field_id'] in types:
                    c['cell']['type']=types[c['field_id']]
                    if c['cell']['state']=='known':c['cell'].update(derivation='normalized',rule_version=declaration['version'],model_version=None)
        quality=self.service.artifact(db,w,encode(dict(input_count=len(source['records']),output_count=len(source['records']),rejected_count=0,values_unchanged=True,types_derived=types,semantic_confirmation='operator_declared_not_independently_verified',source_version=p['source_version'],role=p['role'])).encode(),'application/json',refs)
        snapshot=copy.deepcopy(s);snapshot.pop('version',None);snapshot.update(fields=typed_fields,name=('需求度量' if p['role']=='demand' else '供给度量')+' / '+p['source_version']['id'][:8],kind='metric',input_versions=refs,quality_artifact=quality,provenance=self.service.provenance(db,w,refs,declaration['version']))
        snapshot['provenance']['gaps']+=['字段及需求/供给角色由操作人声明，未独立证实实际搜索量、商品数及覆盖。']
        value=self.store.put(db,w,'dataset',dict(snapshot=snapshot,records=records,supply_demand_role=p['role'],supply_demand_source_name=s['name'],supply_demand_declaration_fingerprint=fingerprint,source_versions=refs+[quality['version']]),origin=self.store.origin(db,w,p['source_version']['id']))
        snapshot['version']=value['version'];value['snapshot']=snapshot
        self.contracts.definition('resources.schema.json','DatasetSnapshot',snapshot);self.contracts.dataset_records(value['records'])
        db.execute('UPDATE objects SET body=? WHERE id=?',(encode(value),value['version']['id']))
        observation=db.execute('SELECT body FROM source_observations WHERE id=?',(p['source_version']['id'],)).fetchone()
        if observation:metadata=json.loads(observation[0])
        else:
            files=[ref for ref in s['input_versions'] if db.execute("SELECT 1 FROM objects WHERE workspace=? AND id=? AND kind='artifact'",(w,ref['id'])).fetchone()]
            if len(files)!=1:raise Failure(422,'原始文件来源链不唯一，未猜测CSV文件身份。')
            file,_=self.object(db,w,files[0],'artifact')
            if file['media_type']!='text/csv':raise Failure(422,'此入口需要明确的原始CSV文件，未转换其他来源身份。')
            metadata=dict(evidence_type='file_read',external=dict(platform='csv',account_id=w,resource_type='uploaded_file',external_id=files[0]['id']),observed_at=now(),retention='approved_persistent',policy_ref=authority['authority_version'])
        db.execute('INSERT INTO source_observations VALUES(?,?)',(value['version']['id'],encode(metadata)))
        return dict(snapshot=snapshot,role=p['role'],source_version=p['source_version'],values_unchanged=True,types_explicitly_derived=True)
    def forecast(self,db,actor,w,ref):
        self.lineage(db,actor,w,[ref]);report,_=self.object(db,w,ref,'forecast_report');Calendar(self.store,self.contracts).lineage(db,w,report['source_versions'])
        row=db.execute("SELECT body,input,result FROM jobs WHERE workspace=? AND json_extract(body,'$.operation_id')='forecastTrends' AND json_extract(body,'$.output_version.id')=?",(w,ref['id'])).fetchone()
        if not row:raise Failure(409,'所选预测报告没有可核验的成功任务。','version_conflict')
        job=json.loads(row['body']);result=json.loads(row['result']) if row['result'] else None
        if job['state']!='succeeded' or job['output_version']!=ref or not result or result['data']['report']!=report:raise Failure(409,'预测任务与固定报告不一致。','version_conflict')
        self.contracts.definition('intelligence.schemas.json','forecastTrendsResult',result)
        model_refs=[v[k] for v in result['data']['forecasts'] for k in ['model_version','backtest_model_version'] if k in v]
        self.lineage(db,actor,w,model_refs)
        source,_=self.object(db,w,json.loads(row['input'])['sales_snapshot'])
        return dict(version=ref,report=report,mode='traceable_context_only',category=source.get('category'),source_name=source.get('name',source.get('definition',{}).get('profile')),unit_conversion_applied=False)
    def prepare(self,db,actor,w,p,current=True,runtime=True):
        if not isinstance(p,dict):raise Failure(422,'供需输入需为完整对象。')
        public={k:v for k,v in p.items() if k!='_analysis_as_of'};self.contracts.input('analyzeSupplyDemand',public)
        refs=[p[k] for k in ['demand_snapshot','supply_snapshot','forecast_version','algorithm_version']]
        authority=self.lineage(db,actor,w,refs);algo=self.algorithm(db,actor,w,p['algorithm_version'],current,runtime)
        window=p['window']
        try:
            a,z=instant(window['start']),instant(window['end']);ZoneInfo(window['time_zone'])
            as_of=p.get('_analysis_as_of') or now();asof=instant(as_of)
            if a>=z or z>asof:raise ValueError()
        except (ValueError,ZoneInfoNotFoundError):raise Failure(422,'供需窗口需为有效IANA时区的已结束完整窗口，含有效绝对时刻。') from None
        readable(window['market'],200,'市场范围')
        demand,_=self.object(db,w,p['demand_snapshot'],'dataset');supply,_=self.object(db,w,p['supply_snapshot'],'dataset')
        for v in [demand,supply]:
            s=v['snapshot']
            if s.get('kind')!='metric' or s.get('base_kind')!='source_document' or s['state']!='ready' or s.get('created_for')!='analytics':raise Failure(422,'当前供需模型需要已明确标准化的完整metric快照；原始文本、隔离/部分来源不能直接计数。')
            if len(encode(v).encode())>8388608:raise Failure(413,'单个供需快照最多8MiB，未截断。')
        if demand.get('supply_demand_role')!='demand' or supply.get('supply_demand_role')!='supply':raise Failure(422,'请选择已明确声明角色的需求和供给度量快照，不能互换或猜测。')
        forecast=self.forecast(db,actor,w,p['forecast_version'])
        if forecast['report']['window']['market']!=window['market'] or forecast['report']['window']['time_zone']!=window['time_zone']:raise Failure(422,'所选预测背景与供需分析的市场或经营时区不同，未混合范围。')
        refs=list(dict((encode(v),v) for v in refs+[authority['authority_version']]).values())
        return dict(workspace=w,payload=p,algorithm=algo,demand=demand,supply=supply,forecast=forecast,as_of=as_of,as_of_instant=asof,refs=refs,fingerprints=dict(demand=digest(demand),supply=digest(supply),forecast=digest(forecast),algorithm=digest(algo)))
    def capacity(self,db,w):
        count=db.execute("SELECT count(*) FROM jobs WHERE workspace=? AND json_extract(body,'$.operation_id')='analyzeSupplyDemand' AND json_extract(body,'$.state') IN ('queued','running')",(w,)).fetchone()[0]
        if count>=5:raise Failure(409,'当前空间已有5个供需任务，请先查看完成或停止后再提交。','version_conflict')
    def submit(self,db,actor,w,p):
        self.access.guard(db,actor,w,'policy.prepare')
        self.capacity(db,w);fixed=dict(p,_analysis_as_of=now());ctx=self.prepare(db,actor,w,fixed)
        return self.store.new_job(db,actor,w,'analyzeSupplyDemand',fixed,ctx['refs'])
    def calculate(self,ctx,check):
        value=calculate(ctx,check);value['input_fingerprints']=ctx['fingerprints'];return value
    def publish(self,db,actor,w,p,prepared):
        ctx=self.prepare(db,actor,w,p);expected=self.calculate(ctx,lambda:None)
        if prepared!=expected:raise Failure(502,'供需结果与固定来源/算法复算不一致，整次未发布。','internal_error')
        if db.execute("SELECT count(*) FROM objects WHERE workspace=? AND kind='supply_demand_result'",(w,)).fetchone()[0]>=2000:raise Failure(413,'每个空间最多2000份供需结果，未删除旧报告。')
        provenance=self.service.provenance(db,w,ctx['refs'],p['algorithm_version']);provenance['gaps']+=[WARNING,'销量预测只保留背景引用，不换算为搜索量或商品数。']
        ledger=self.service.artifact(db,w,encode(dict(analysis=prepared,input=p,algorithm=ctx['algorithm'],forecast_context=ctx['forecast'],source_versions=ctx['refs'],warning=WARNING)).encode(),'application/json',ctx['refs'])
        report=self.store.put(db,w,'supply_demand_report',dict(window=p['window'],sections=[dict(title='高需求、低竞争细分市场',text=WARNING+' 评分=100×min(搜索量/高需求阈值,1)×低竞争阈值/(低竞争阈值+商品数)。推荐须同时达到需求和竞争阈值且无缺失/歧义/覆盖不足。固定逐行计数、排除、精确有理数及原来源见附件。',charts=[ledger],evidence=provenance['inputs'],gaps=provenance['gaps'])],source_versions=ctx['refs']))
        opportunities=[];metrics=[]
        for row in prepared['rows']:
            if row['qualifies']:
                opportunities.append(dict(subject_id=row['subject_id'],score=dict(state='known',value=row['score']),reasons=[row['label']+'：搜索量'+row['demand']['count']+' ≥ '+ctx['algorithm']['definition']['minimum_searches']+'，商品数'+row['supply']['count']+' ≤ '+ctx['algorithm']['definition']['maximum_listings']+'。',WARNING],evidence=provenance['inputs']))
        for key,n in [('segments',len(prepared['rows'])),('recommended',len(opportunities)),('unscorable',sum(r['state']=='unscorable' for r in prepared['rows']))]:
            metrics.append(dict(key=key,definition_version=p['algorithm_version'],value=dict(state='known',value=n),unit='count',currency=None,numerator=None,denominator=None,window=p['window'],sources=provenance['inputs']))
        result=dict(requirement_id='REQ-030',operation_id='analyzeSupplyDemand',data=dict(opportunities=opportunities,metrics=metrics,report=report,provenance=provenance));self.contracts.definition('intelligence.schemas.json','analyzeSupplyDemandResult',result)
        v=self.store.put(db,w,'supply_demand_result',dict(payload=p,analysis=prepared,forecast_context=ctx['forecast'],artifact=ledger,result=result,created_at=now(),source_versions=ctx['refs']+[ledger['version'],report['version']]))
        return result,v['version']
    def read(self,db,actor,w,identifier):
        v,_=self.store.object(db,w,identifier,'supply_demand_result');self.lineage(db,actor,w,[v['version']]);self.prepare(db,actor,w,v['payload'],current=False,runtime=False)
        algo=self.algorithm(db,actor,w,v['payload']['algorithm_version']);row=db.execute('SELECT ref FROM supply_demand_algorithm_heads WHERE workspace=? AND id=?',(w,algo['algorithm_id'])).fetchone()
        return dict(v,applicability='fixed_current_algorithm' if json.loads(row[0])==algo['version'] and algo['definition']['active'] and algo['engine']==definition() else 'historical_algorithm',warning=WARNING)
    def guard_job(self,db,actor,w,job):
        row,current=self.store.job(db,w,job['id']);context=self.prepare(db,actor,w,json.loads(row['input']),current=False,runtime=False)
        if context['refs']!=current['input_versions']:raise Failure(409,'供需任务与原输入引用不符。','version_conflict')
        if current['output_version']:
            value=self.read(db,actor,w,current['output_version']['id'])
            if value['version']!=current['output_version'] or value['result']!=json.loads(row['result']):raise Failure(409,'供需任务与固定结果不同。','version_conflict')
        return current
    def artifact_access(self,db,actor,w,artifact):
        row=db.execute("SELECT id FROM objects WHERE workspace=? AND kind='supply_demand_result' AND json_extract(body,'$.artifact.version.id')=?",(w,artifact['version']['id'])).fetchone()
        if row:
            v=self.read(db,actor,w,row[0]);current,content=self.object(db,w,artifact['version'],'artifact')
            if current!=artifact or v['artifact']!=artifact or len(content)!=artifact['byte_length']:raise Failure(409,'供需附件与固定结果不符。','version_conflict')
