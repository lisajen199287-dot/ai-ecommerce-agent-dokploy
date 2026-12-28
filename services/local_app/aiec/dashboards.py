"""Fixed typed metric series and versioned layouts with current source checks."""
import json
from .access import PolicyAccess
from .metric_series import build_series
from .tag_knowledge import TagKnowledge
from .store import Failure, digest, encode, now

METHOD='typed-dataset-series-exact-v1'
ALLOWED_ORIGINS=['fictional','vendor_sample','vendor_test_api','first_party','unverified_upload']


class Dashboards:
    def __init__(self,store,contracts):
        self.store,self.contracts=store,contracts;self.access=PolicyAccess(store);self.knowledge=TagKnowledge(store,contracts)

    def initialize(self):
        with self.store.connection() as db:db.execute('CREATE TABLE IF NOT EXISTS dashboard_heads(workspace TEXT,id TEXT,ref TEXT NOT NULL,updated_at TEXT NOT NULL,PRIMARY KEY(workspace,id))')

    def guard(self,db,actor,w,write=False):return self.access.guard(db,actor,w,'policy.prepare' if write else 'policy.read')

    def lineage(self,db,actor,w,refs):
        self.guard(db,actor,w);pending=list(refs);seen={}
        while pending:
            ref=pending.pop();key=encode(ref)
            if key in seen:continue
            if len(seen)>=2000:raise Failure(413,'看板来源链超过2000个版本，未截断核对。')
            seen[key]=ref;value,content=self.store.object(db,w,ref['id'],version=ref)
            if self.store.origin(db,w,ref['id']) not in ALLOWED_ORIGINS:raise Failure(403,'看板指标的上游来源已撤回或不可用于本机分析。','policy_unconfirmed')
            if content is not None and digest(content)!=ref['sha256']:raise Failure(409,'看板上游附件字节与固定摘要不同。','version_conflict')
            pending.extend(value.get('source_versions',[]));pending.extend(value.get('input_versions',[]));pending.extend(s['version'] for s in value.get('provenance',{}).get('inputs',[]))
            if 'snapshot' in value:
                snapshot=value['snapshot']
                if snapshot['state']=='quarantined':raise Failure(403,'隔离资料不能用于看板。','policy_unconfirmed')
                pending.extend(snapshot['input_versions']);pending.append(snapshot['quality_artifact']['version'])
        self.knowledge.guard_dependencies(db,actor,w,refs)
        return list(seen.values())

    def series(self,db,actor,w,payload):
        self.contracts.definition('local-dashboard.schema.json','MetricInput',payload);self.lineage(db,actor,w,[payload['source_version']])
        value,_=self.store.object(db,w,payload['source_version']['id'],'dataset',payload['source_version'])
        return build_series(value,payload)

    def create_metric(self,db,actor,w,payload):
        self.guard(db,actor,w,True);body=self.series(db,actor,w,payload)
        if db.execute("SELECT count(*) FROM objects WHERE workspace=? AND kind='dashboard_metric'",(w,)).fetchone()[0]>=2000:raise Failure(413,'看板指标版本最多2000份，未删除历史。')
        value=self.store.put(db,w,'dashboard_metric',body)
        return dict(metric_version=value['version'])

    def metric(self,db,actor,w,ref):
        self.guard(db,actor,w);value,_=self.store.object(db,w,ref['id'],'dashboard_metric',ref)
        if self.store.origin(db,w,ref['id'])!='first_party':raise Failure(403,'指标定义已撤回。','policy_unconfirmed')
        if digest({k:v for k,v in value.items() if k!='version'})!=ref['sha256']:raise Failure(409,'指标版本摘要不同。','version_conflict')
        self.lineage(db,actor,w,[value['definition']['source_version']]);source,_=self.store.object(db,w,value['definition']['source_version']['id'],'dataset',value['definition']['source_version'])
        if digest(source)!=value['source_fingerprint']:raise Failure(409,'指标固定来源内容已变化，旧指标未被自动重算。','version_conflict')
        return value

    def read(self,db,actor,w,ref):
        self.guard(db,actor,w);value,_=self.store.object(db,w,ref['id'],'dashboard',ref)
        if self.store.origin(db,w,ref['id'])!='first_party':raise Failure(403,'看板版本已撤回。','policy_unconfirmed')
        if digest({k:v for k,v in value.items() if k!='version'})!=ref['sha256']:raise Failure(409,'看板版本摘要不同。','version_conflict')
        metrics={}
        for widget in value['widgets']:
            key=widget['metric_version']['id']
            if key not in metrics:metrics[key]=self.metric(db,actor,w,widget['metric_version'])
        row=db.execute('SELECT ref FROM dashboard_heads WHERE workspace=? AND id=?',(w,value['dashboard_id'])).fetchone()
        if not row:raise Failure(404,'看板不可访问。','not_found')
        current=json.loads(row[0]);return dict(dashboard=value,metrics=list(metrics.values()),current_version=current,is_current=current==ref)

    def current(self,db,actor,w,identifier):
        self.contracts.definition('common.schema.json','Id',identifier);self.guard(db,actor,w);row=db.execute('SELECT ref FROM dashboard_heads WHERE workspace=? AND id=?',(w,identifier)).fetchone()
        if not row:raise Failure(404,'看板不可访问。','not_found')
        return self.read(db,actor,w,json.loads(row[0]))

    def record_origins(self, db, w, source_ref):
        dataset, _ = self.store.object(db, w, source_ref['id'], 'dataset', source_ref)
        snapshot = dataset['snapshot']
        if snapshot.get('kind') == 'standardized':
            quality = snapshot['quality_artifact']['version']
            _, content = self.store.object(db, w, quality['id'], 'artifact', quality)
            return {
                row['record_id']: dict(dataset_version=row['source_version'],
                    record_id=row['source_record_id'], source_position=row.get('source_position'))
                for row in json.loads(content).get('rows', [])
                if row.get('disposition') == 'retained' and row.get('source_version') and row.get('source_record_id')
            }
        return {
            row['record_id']: dict(dataset_version=source_ref, record_id=row['record_id'],
                source_position=row.get('source_position'))
            for row in dataset['records']
        }

    def trace(self, db, actor, w, board_ref):
        board = self.read(db, actor, w, board_ref)
        outputs = [board_ref['id']]
        sources = {}
        metrics = []
        for metric in board['metrics']:
            definition = metric['definition']
            source_ref = definition['source_version']
            if source_ref['id'] not in sources:
                sources[source_ref['id']] = self.record_origins(db, w, source_ref)
            origins = sources[source_ref['id']]
            outputs.append(metric['version']['id'])
            metrics.append(dict(metric_version=metric['version'], source_version=source_ref,
                name=definition['name'], unit=definition['unit'], basis=definition['basis'],
                aggregation=definition['aggregation'], known=metric['known'], total=metric['total'],
                summary=metric['summary'], known_subtotal=metric['known_subtotal'],
                records=[dict(record_id=point['record_id'], value=point['value'],
                    upstream=origins.get(point['record_id'])) for point in metric['points']]))

        lineage = self.lineage(db, actor, w, [metric['source_version'] for metric in metrics])
        source_versions = {ref['id']: ref for ref in lineage}
        object_ids = list(dict.fromkeys(outputs + list(source_versions)))
        jobs = db.execute(
            """SELECT id, json_extract(body,'$.operation_id') AS operation,
                      json_extract(body,'$.output_version') AS output_version
               FROM jobs WHERE workspace=? AND json_extract(body,'$.output_version.id') IN
                   (SELECT value FROM json_each(?)) ORDER BY created,id""", (w, encode(list(source_versions))))
        producers = []
        for row in jobs:
            output = json.loads(row['output_version'])
            if output == source_versions.get(output['id']):
                producers.append(dict(id=row['id'], operation=row['operation'], output=output['id']))
        targets = object_ids + [row['id'] for row in producers]
        events = db.execute(
            """SELECT id, at, actor, event, target FROM audit WHERE workspace=?
               AND target IN (SELECT value FROM json_each(?)) ORDER BY id DESC LIMIT 1001""",
            (w, encode(targets))).fetchall()
        visible = [dict(row) for row in reversed(events[:1000])]
        truncated = len(events) > 1000
        recorded_targets = {row['target'] for row in visible}
        return dict(dashboard_version=board_ref, metrics=metrics, source_versions=lineage,
            producers=producers, events=visible, events_truncated=truncated,
            missing_audit_targets=[] if truncated else [target for target in outputs if target not in recorded_targets])

    def save(self,db,actor,w,identifier,payload):
        self.contracts.input('saveDashboard',payload);self.contracts.definition('common.schema.json','Id',identifier);authority=self.guard(db,actor,w,True)
        if not payload['name'].strip() or any(ord(c)<32 for c in payload['name']):raise Failure(422,'填写可读的非空看板名称。')
        row=db.execute('SELECT ref FROM dashboard_heads WHERE workspace=? AND id=?',(w,identifier)).fetchone();old=self.read(db,actor,w,json.loads(row[0])) if row else None
        if (old['current_version'] if old else None)!=payload['expected_version']:raise Failure(409,'看板已被修改，请载入当前版本后保存。','version_conflict')
        ids=set();occupied=set();points=0;metrics=set()
        for widget in payload['widgets']:
            if widget['id'] in ids:raise Failure(422,'组件标识不能重复。')
            ids.add(widget['id']);x,y,width,height=[widget[k] for k in ['x','y','width','height']]
            if x+width>12 or width>12 or y+height>200 or height>8:raise Failure(422,'布局为12列、最多200行，单组件高度1至8行。')
            cells={(a,b) for a in range(x,x+width) for b in range(y,y+height)}
            if cells&occupied:raise Failure(422,'图表组件不能重叠；请调整位置或尺寸。')
            occupied|=cells;metric=self.metric(db,actor,w,widget['metric_version'])
            if widget['kind']=='line' and not metric['line_available']:raise Failure(422,metric['line_unavailable_reason'])
            if widget['metric_version']['id'] not in metrics:points+=metric['total'];metrics.add(widget['metric_version']['id'])
        if points>5000:raise Failure(413,'看板合计最多5000条独立指标点，未截断。')
        body=dict(name=payload['name'],widgets=payload['widgets'])
        if old and all(old['dashboard'][k]==v for k,v in body.items()):ref=old['current_version']
        else:
            if not old and db.execute('SELECT count(*) FROM dashboard_heads WHERE workspace=?',(w,)).fetchone()[0]>=200:raise Failure(413,'经营空间最多200份看板。')
            if db.execute("SELECT count(*) FROM objects WHERE workspace=? AND kind='dashboard'",(w,)).fetchone()[0]>=2000:raise Failure(413,'看板最多2000份版本，历史未删除。')
            at=now();value=self.store.put(db,w,'dashboard',dict(body,dashboard_id=identifier,created_at=at,created_by=actor,usage_policy_ref=authority['authority_version'],evaluation_only=True),revision=old['current_version']['revision']+1 if old else 1);ref=value['version']
            db.execute('INSERT OR REPLACE INTO dashboard_heads VALUES(?,?,?,?)',(w,identifier,encode(ref),at))
        result=dict(requirement_id='REQ-035',operation_id='saveDashboard',data=dict(dashboard_version=ref));self.contracts.definition('intelligence.schemas.json','saveDashboardResult',result);return result

    def listing(self,db,actor,w,kind,limit,cursor=None,identifier=None):
        self.guard(db,actor,w)
        if kind=='metrics':refs=[json.loads(r[0])['version'] for r in db.execute("SELECT body FROM objects WHERE workspace=? AND kind='dashboard_metric' ORDER BY created DESC,id DESC",(w,))]
        elif identifier:
            self.contracts.definition('common.schema.json','Id',identifier);refs=[json.loads(r[0])['version'] for r in db.execute("SELECT body FROM objects WHERE workspace=? AND kind='dashboard' AND json_extract(body,'$.dashboard_id')=? ORDER BY created DESC,id DESC",(w,identifier))]
        else:refs=[json.loads(r[0]) for r in db.execute('SELECT ref FROM dashboard_heads WHERE workspace=? ORDER BY updated_at DESC,id DESC',(w,))]
        page=self.store.page(db,actor,w,encode(dict(resource='dashboards:'+kind,identifier=identifier,limit=limit)),refs,dict(id=w,revision=1,sha256=digest(refs)),limit,cursor)
        page['items']=[self.metric(db,actor,w,ref) if kind=='metrics' else self.read(db,actor,w,ref) for ref in page['items']];return page
