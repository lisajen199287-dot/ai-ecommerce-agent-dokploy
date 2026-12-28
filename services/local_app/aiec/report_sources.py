"""Explicit logical report sources: CAS controls and server-timed immutable publications."""
import json
from .dashboards import Dashboards
from .metric_series import build_series
from .report_time import stamp,window
from .store import Failure,digest,encode,now

class ReportSources:
    def __init__(self,store,contracts,clock):
        self.store,self.contracts,self.clock=store,contracts,clock;self.boards=Dashboards(store,contracts)
    def initialize(self):
        self.boards.initialize()
        with self.store.connection() as db:
            db.executescript('CREATE TABLE IF NOT EXISTS report_source_heads(workspace TEXT,id TEXT,ref TEXT NOT NULL,PRIMARY KEY(workspace,id));CREATE TABLE IF NOT EXISTS report_publications(sequence INTEGER PRIMARY KEY AUTOINCREMENT,workspace TEXT NOT NULL,source TEXT NOT NULL,ref TEXT NOT NULL,published_at TEXT NOT NULL);')
    def object(self,db,w,ref,kind):
        value,_=self.store.object(db,w,ref['id'],kind,ref)
        if self.store.origin(db,w,ref['id'])!='first_party':raise Failure(403,'报告定义/发布已撤回。','policy_unconfirmed')
        if digest({k:v for k,v in value.items() if k!='version'})!=ref['sha256']:raise Failure(409,'报告定义/发布摘要不同。','version_conflict')
        return value
    def source(self,db,actor,w,ref,current=False):
        self.boards.guard(db,actor,w);s=self.object(db,w,ref,'report_source');self.boards.metric(db,actor,w,s['metric_version'])
        row=db.execute('SELECT ref FROM report_source_heads WHERE workspace=? AND id=?',(w,s['source_id'])).fetchone()
        if not row:raise Failure(404,'报告来源不可访问。','not_found')
        if current and (json.loads(row[0])!=ref or not s['active']):raise Failure(409,'报告来源控制已停用或变更，旧计划未自动迁移。','version_conflict')
        return s
    def save(self,db,actor,w,identifier,p):
        self.boards.access.guard(db,actor,w,'policy.execute');self.contracts.definition('common.schema.json','Id',identifier)
        if not isinstance(p,dict) or set(p)!={'name','metric_version','active','expected_version'} or type(p['active']) is not bool or not isinstance(p['name'],str) or not 1<=len(p['name'].strip())<=200 or any(ord(c)<32 for c in p['name']):raise Failure(422,'来源需名称、固定指标、明确启停及预期版本。')
        self.contracts.definition('common.schema.json','VersionRef',p['metric_version']);self.boards.metric(db,actor,w,p['metric_version'])
        row=db.execute('SELECT ref FROM report_source_heads WHERE workspace=? AND id=?',(w,identifier)).fetchone();old=json.loads(row[0]) if row else None
        if old!=p['expected_version']:raise Failure(409,'来源已更新，请载入当前版本。','version_conflict')
        if row:self.source(db,actor,w,old)
        if db.execute("SELECT count(*) FROM objects WHERE workspace=? AND kind='report_source'",(w,)).fetchone()[0]>=2000:raise Failure(413,'报告来源最多2000个控制版本。')
        if not row and db.execute('SELECT count(*) FROM report_source_heads WHERE workspace=?',(w,)).fetchone()[0]>=200:raise Failure(413,'报告来源最多200份。')
        body=dict(source_id=identifier,name=p['name'],metric_version=p['metric_version'],active=p['active'],created_at=self.clock().isoformat(),created_by=actor)
        value=self.store.put(db,w,'report_source',body,revision=old['revision']+1 if old else 1);db.execute('INSERT OR REPLACE INTO report_source_heads VALUES(?,?,?)',(w,identifier,encode(value['version'])))
        return value
    def family(self,value):
        s=value['snapshot'];observations=s.get('provenance',{}).get('inputs',[])
        externals=sorted({encode({k:x['external'].get(k) for k in ['platform','account_id']}) for x in observations if x.get('external')})
        return dict(fields=s['fields'],mapping=s.get('mapping_version'),kind=s.get('kind'),base_kind=s.get('base_kind'),rule=s.get('provenance',{}).get('rule_version'),external_accounts=externals)
    def publish(self,db,actor,w,identifier,p):
        self.boards.access.guard(db,actor,w,'policy.execute')
        if not isinstance(p,dict) or set(p)!={'source_version','dataset_version','expected_publication','statistical_window'}:raise Failure(422,'发布需来源、数据版本、预期发布和统计窗口。')
        self.contracts.definition('common.schema.json','VersionRef',p['source_version']);self.contracts.definition('common.schema.json','VersionRef',p['dataset_version'])
        source=self.source(db,actor,w,p['source_version'],True)
        if source['source_id']!=identifier:raise Failure(422,'来源ID与固定版本不同。')
        latest=db.execute('SELECT ref FROM report_publications WHERE workspace=? AND source=? ORDER BY sequence DESC LIMIT 1',(w,identifier)).fetchone()
        if (json.loads(latest[0]) if latest else None)!=p['expected_publication']:raise Failure(409,'来源已有新发布，请刷新后核对。','version_conflict')
        self.boards.lineage(db,actor,w,[p['dataset_version']]);dataset,_=self.store.object(db,w,p['dataset_version']['id'],'dataset',p['dataset_version']);metric=self.boards.metric(db,actor,w,source['metric_version']);original,_=self.store.object(db,w,metric['definition']['source_version']['id'],'dataset',metric['definition']['source_version'])
        if self.family(dataset)!=self.family(original):raise Failure(422,'新数据与原指标的字段、映射、类型、标准化口径或外部账号不同；不能按名称猜同一来源。')
        definition=dict(metric['definition'],source_version=p['dataset_version']);series=build_series(dataset,definition)
        temporal=next(f for f in dataset['snapshot']['fields'] if f['id']==definition['label_field'])['type']=='timestamp'
        if temporal:
            if p['statistical_window'] is not None:raise Failure(422,'时间序列按逐条时刻截取，不额外声明分类统计窗口。')
            if any(stamp(point['label']) is None for point in series['points']):raise Failure(422,'时间序列标签必须为明确绝对时刻。')
            if not series['line_available'] and series['points']:raise Failure(422,'报告时间序列需完整、不重复的绝对时刻。')
        else:window(p['statistical_window'])
        if db.execute('SELECT count(*) FROM report_publications WHERE workspace=?',(w,)).fetchone()[0]>=5000:raise Failure(413,'报告来源发布最多5000份，旧发布未删除。')
        at=self.clock().isoformat();value=self.store.put(db,w,'report_publication',dict(source_id=identifier,source_version=p['source_version'],dataset_version=p['dataset_version'],dataset_fingerprint=digest(dataset),statistical_window=p['statistical_window'],published_at=at,definition=definition,temporal=temporal,source_versions=[p['dataset_version'],p['source_version']]))
        db.execute('INSERT INTO report_publications(workspace,source,ref,published_at) VALUES(?,?,?,?)',(w,identifier,encode(value['version']),at));return value
    def publication(self,db,actor,w,ref):
        v=self.object(db,w,ref,'report_publication');self.source(db,actor,w,v['source_version']);self.boards.lineage(db,actor,w,[v['dataset_version']]);data,_=self.store.object(db,w,v['dataset_version']['id'],'dataset',v['dataset_version'])
        if digest(data)!=v['dataset_fingerprint']:raise Failure(409,'报告发布的固定数据被修改。','version_conflict')
        return v,data
    def resolve(self,db,actor,w,source,asof):
        s=self.source(db,actor,w,source,True)
        for row in db.execute('SELECT ref FROM report_publications WHERE workspace=? AND source=? ORDER BY sequence DESC',(w,s['source_id'])):
            v,data=self.publication(db,actor,w,json.loads(row[0]))
            if stamp(v['published_at'])<=stamp(asof):return v,data
        raise Failure(409,'此来源在计划时点尚无已发布数据，未使用未来发布或猜最新文件。','version_conflict')
