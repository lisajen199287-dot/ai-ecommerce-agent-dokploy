"""Versioned local budget recommendations, current authority and atomic reports."""
import copy,json,sys
from pathlib import Path
from datetime import datetime,timezone

from .access import PolicyAccess
from .budget_compute import ALGORITHM,GOALS,FIELDS,CURRENCIES,calculate,validate_constraints,validate_policy,units,window
from .policies import Policies
from .service import Service
from .store import Failure,digest,encode,now

WARNING='按历史单位费用产出不变的明确假设试算，不能证明新增预算的未来收益；建议待复核，不执行渠道预算变更。'


def definition():
    return dict(algorithm=ALGORITHM,python=list(sys.version_info[:2]),source_sha256={name:digest(Path(__file__).with_name(name).read_bytes()) for name in ['budget.py','budget_compute.py']},currency_minor_units=CURRENCIES,score_comparison='exact_rational',budget_arithmetic='integer_currency_minor_units',training=False,future_performance_verified=False)


class Budget:
    def __init__(self,store,contracts):
        self.store,self.contracts=store,contracts;self.access=PolicyAccess(store);self.policies=Policies(store,contracts);self.service=Service(store,contracts)

    def initialize(self):
        value=definition()
        with self.store.transaction() as db:
            for w in self.store.context(db)['workspaces']:
                key='budget_engine:'+w['id'];old=db.execute('SELECT value FROM settings WHERE key=?',(key,)).fetchone();ref=json.loads(old[0]) if old else None
                if not ref or self.store.object(db,w['id'],ref['id'],'budget_engine',ref)[0]['definition']!=value:
                    ref=self.store.put(db,w['id'],'budget_engine',dict(definition=value,created_at=now(),evaluation_only=True))['version'];db.execute('INSERT OR REPLACE INTO settings VALUES(?,?)',(key,encode(ref)))

    def setup(self,db,actor,w):
        self.access.guard(db,actor,w,'policy.read');ref=json.loads(db.execute('SELECT value FROM settings WHERE key=?',('budget_engine:'+w,)).fetchone()[0])
        return dict(engine_version=ref,objectives=list(GOALS),currencies=CURRENCIES,required_fields=FIELDS,max_records=500,max_groups=500,warning=WARNING,evaluation_only=True)

    def object(self,db,w,ref,kind=None):
        value,content=self.store.object(db,w,ref['id'],kind,ref);body=copy.deepcopy(value);body.pop('version')
        if 'snapshot' in body:body['snapshot'].pop('version',None)
        if digest(content if content is not None else body)!=ref['sha256']:raise Failure(409,'预算依据内容与固定版本摘要不同。','version_conflict')
        return value,content

    def refs(self,payload):return [payload[k] for k in ['performance_snapshot','constraints_version','allocation_policy_version','_budget_engine_version']]

    def lineage(self,db,actor,w,refs):
        self.access.guard(db,actor,w,'policy.read');seen=set();pending=list(refs)
        while pending:
            ref=pending.pop();key=encode(ref)
            if key in seen:continue
            if len(seen)>=200:raise Failure(422,'预算来源链超过本机200个固定引用上限，未截断核对。')
            seen.add(key);value,_=self.object(db,w,ref)
            if self.store.origin(db,w,ref['id']) not in ['fictional','vendor_sample','vendor_test_api','first_party','unverified_upload']:raise Failure(403,'当前表现或规则来源不能用于本机预算试算。','policy_unconfirmed')
            if 'download_state' in value and (value['download_state']!='ready' or value.get('expires_at') and datetime.fromisoformat(value['expires_at'])<=datetime.now(timezone.utc)):raise Failure(403,'预算来源附件已不可用或过期。','policy_unconfirmed')
            pending.extend(value.get('source_versions',[]))
            if 'snapshot' in value:
                if value['snapshot']['state']=='quarantined':raise Failure(403,'隔离表现来源不能用于预算建议。','policy_unconfirmed')
                pending.extend(value['snapshot']['input_versions'])
            pending.extend(x['version'] for x in value.get('provenance',{}).get('inputs',[]))
            if value.get('payload',{}).get('_budget_engine_version'):
                pending.extend(self.refs(value['payload']));pending.append(value['artifact']['version'])
        return seen

    def prepare(self,db,actor,w,payload,current=True,runtime=True):
        if payload.get('calculation_mode','business')!='evaluation' or payload.get('purpose','analytics')!='analytics' or payload.get('confirmed_assumptions') is not True:raise Failure(403,'预算建议需明确evaluation/analytics并核对本机试算假设；未授予业务或渠道预算变更。','policy_unconfirmed')
        refs=self.refs(payload);self.lineage(db,actor,w,refs);source,_=self.object(db,w,payload['performance_snapshot'],'dataset');constraints,_=self.object(db,w,payload['constraints_version'],'policy');policy,_=self.object(db,w,payload['allocation_policy_version'],'policy');engine,_=self.object(db,w,payload['_budget_engine_version'],'budget_engine')
        if constraints['definition']['kind']!='budget_constraints' or policy['definition']['kind']!='budget_allocation':raise Failure(422,'请选择预算上下限约束及预算分配口径的对应固定版本。')
        c,p=constraints['definition'],policy['definition'];validate_constraints(c);validate_policy(p)
        if payload['objective']!=p['objective']:raise Failure(422,'请求目标与所选固定预算口径不同，请明确修订口径后再计算。')
        total=units(payload['total_budget'],c['currency'])
        if sum(units(g['minimum'],c['currency']) for g in c['groups'])>total:raise Failure(422,'各广告组下限合计超过总预算，未自动降低下限。')
        if window(p['reporting_window'])[1]>=window(c['window'])[0] or p['reporting_window']['time_zone']!=c['window']['time_zone']:raise Failure(422,'统计窗须早于预算期间且时区一致，不能引入后续表现。')
        if source['snapshot']['base_kind']!='ad_performance' or source['snapshot']['state']!='ready' or source['snapshot']['created_for']!='analytics':raise Failure(422,'请使用可用且无上游隔离/拒绝记录的固定广告表现快照。')
        if len(source['records'])>500 or len(encode(source).encode())>8*1024*1024:raise Failure(422,'本机预算输入最多500条、8MiB，未截断。')
        if not {v for v in p['fields'].values() if v is not None}<={f['id'] for f in source['snapshot']['fields']}:raise Failure(422,'所选预算口径引用了表现快照中不存在的字段。')
        changed=dict(constraints=self.policies.fixed(db,w,constraints['version']['id'])['head']['latest_definition_version']!=constraints['version'],allocation_policy=self.policies.fixed(db,w,policy['version']['id'])['head']['latest_definition_version']!=policy['version'],engine=self.setup(db,actor,w)['engine_version']!=engine['version'])
        if current and any(changed.values()):raise Failure(409,'预算约束、口径或计算实现已有新版本；原任务不自动换据，请明确选择后重算。','version_conflict')
        if runtime and engine['definition']!=definition():raise Failure(409,'预算计算实现与固定任务不同。','version_conflict')
        return dict(source=source,constraints=constraints,policy=policy,engine=engine,payload=payload,refs=refs,changed=changed)

    def freeze(self,db,actor,w,payload):
        frozen=dict(payload,_budget_engine_version=self.setup(db,actor,w)['engine_version']);self.prepare(db,actor,w,frozen);return frozen

    def calculate(self,context,check):return calculate(context['source'],context['constraints']['definition'],context['policy']['definition'],context['payload']['total_budget'],check)

    def publish(self,db,actor,w,payload,prepared):
        context=self.prepare(db,actor,w,payload)
        # Check the financial invariants independently of the allocation algorithm.
        # A well-shaped but impossible processor output must not become a report.
        try:
            c=context['constraints']['definition'];currency=c['currency'];expected={key:group for group in c['groups'] for key in [encode(group['ad_group'])]};seen=set();assigned=0
            for item in prepared['allocations']:
                key=encode(item['ad_group']);group=expected[key]
                if key in seen:raise ValueError()
                seen.add(key);minimum,maximum=[units(group[k],currency) for k in ['minimum','maximum']];proposed=units(item['proposed'],currency)
                if units(item['minimum'],currency)!=minimum or units(item['maximum'],currency)!=maximum or not minimum<=proposed<=maximum:raise ValueError()
                assigned+=proposed
            if seen!=set(expected) or assigned+units(prepared['unallocated'],currency)!=units(payload['total_budget'],currency):raise ValueError()
            if prepared['evidence']['objective']!=payload['objective'] or prepared['evidence']['reporting_window']!=context['policy']['definition']['reporting_window'] or prepared['evidence']['allocation_window']!=c['window'] or prepared['evidence']['future_performance_verified'] is not False:raise ValueError()
        except (Failure,KeyError,TypeError,ValueError):raise Failure(502,'预算产物未满足固定总额、广告组、上下限、币种分位或依据协议，未发布部分建议。','internal_error') from None
        provenance=self.service.provenance(db,w,context['refs'],payload['allocation_policy_version']);provenance['gaps']+=[WARNING,'报告金额是所列预算期间总额，不是Google Ads campaign的日预算；ad_group引用不证明真实渠道资源存在。','统计窗的逐日记录覆盖不证明转化已完全回补，业务效果/质量仍未核验。']
        result=dict(requirement_id='REQ-021',operation_id='allocateBudget',data=dict(allocations=prepared['allocations'],unallocated=prepared['unallocated'],provenance=provenance));self.contracts.definition('intelligence.schemas.json','allocateBudgetResult',result)
        report=dict(result=result,payload=payload,evidence=prepared['evidence'],created_at=now(),review_required=True,quality_state='unknown',evaluation_only=True)
        artifact=self.service.artifact(db,w,encode(report).encode(),'application/json',context['refs'],origin=self.store.origin(db,w,payload['performance_snapshot']['id']))
        value=self.store.put(db,w,'budget_plan',dict(report,artifact=artifact),origin=self.store.origin(db,w,payload['performance_snapshot']['id']));return result,value['version']

    def read(self,db,actor,w,identifier,export=False):
        self.access.guard(db,actor,w,'policy.read');value,_=self.store.object(db,w,identifier,'budget_plan');self.lineage(db,actor,w,[value['version']]);context=self.prepare(db,actor,w,value['payload'],current=export,runtime=False)
        return dict(value,applicability=dict(state='historical_inputs' if any(context['changed'].values()) else 'fixed_inputs_unchanged',changed=context['changed'],explanation=WARNING))

    def artifact_access(self,db,actor,w,artifact):
        row=db.execute("SELECT id FROM objects WHERE workspace=? AND kind='budget_plan' AND json_extract(body,'$.artifact.version.id')=?",(w,artifact['version']['id'])).fetchone()
        if row:
            value=self.read(db,actor,w,row['id'],export=True);current,content=self.object(db,w,artifact['version'],'artifact')
            if current!=artifact or current!=value['artifact'] or len(content)!=current['byte_length']:raise Failure(409,'预算报告附件元数据或内容不一致。','version_conflict')

    def sources(self,db,actor,w,limit,cursor):
        self.access.guard(db,actor,w,'policy.read');ids=[r[0] for r in db.execute("SELECT id FROM objects WHERE workspace=? AND kind='dataset' AND json_extract(body,'$.snapshot.base_kind')='ad_performance' ORDER BY created DESC,id DESC",(w,))]
        page=self.store.page(db,actor,w,encode(dict(resource='budget_sources',limit=limit)),ids,dict(id=w,revision=1,sha256=digest(ids)),limit,cursor);items=[]
        for id in page['items']:
            value,_=self.store.object(db,w,id,'dataset');self.lineage(db,actor,w,[value['version']]);s=value['snapshot'];items.append(dict(version=value['version'],name=s['name'],state=s['state'],base_kind=s['base_kind'],fields=s['fields'],accepted_count=s['accepted_count'],evaluation_only=True))
        page['items']=items;return page

    def source(self,db,actor,w,identifier):
        value,_=self.store.object(db,w,identifier,'dataset');self.lineage(db,actor,w,[value['version']])
        if value['snapshot']['base_kind']!='ad_performance':raise Failure(422,'请选择广告表现资料。')
        return value
