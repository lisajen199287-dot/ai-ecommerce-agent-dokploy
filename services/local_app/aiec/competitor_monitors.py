"""Versioned monitor configuration; storing a target never grants collection access."""
import json
from urllib.parse import urlsplit
from .access import PolicyAccess
from .profile_schedule import validate_schedule
from .store import Failure, digest, encode, now

METRICS = {
    'price': ('价格', '保留来源币种、单位和适用商品规格，不跨口径比较。'),
    'sales': ('销量', '保留来源统计窗口和实际/估算属性，不把公开估算当成交。'),
    'rank': ('关键词排名', '各条排名需保留关键词、市场、设备和搜索引擎。'),
    'reviews': ('用户评论', '保留原文、时间和来源，不能只保留汇总评分。'),
    'ads': ('广告观察', '公开广告观察不能推定花费、转化或实际投放范围。'),
    'creators': ('达人提及', '商品提及不自动证明存在付费合作。'),
    'traffic': ('流量结构', '保留来源窗口和覆盖范围，缺失部分不按0处理。'),
}
MAX_MONITORS, MAX_VERSIONS = 200, 2000


class CompetitorMonitors:
    def __init__(self, store, contracts):
        self.store, self.contracts = store, contracts
        self.access = PolicyAccess(store)

    def initialize(self):
        with self.store.connection() as db:
            db.execute('CREATE TABLE IF NOT EXISTS competitor_monitor_heads(workspace TEXT NOT NULL,id TEXT NOT NULL,ref TEXT NOT NULL,updated_at TEXT NOT NULL,PRIMARY KEY(workspace,id))')

    def guard(self, db, actor, w, write=False):
        return self.access.guard(db, actor, w, 'policy.prepare' if write else 'policy.read')

    def setup(self, db, actor, w):
        self.guard(db, actor, w)
        return dict(metrics=[dict(id=k,label=v[0],meaning=v[1]) for k,v in METRICS.items()],
            maximum_monitors=MAX_MONITORS, maximum_versions=MAX_VERSIONS,
            can_write=bool(db.execute("SELECT 1 FROM policy_permissions WHERE actor=? AND workspace=? AND capability='policy.prepare' AND active=1",(actor,w)).fetchone()),
            collection_runtime='requires_explicit_activation', collection_authorization_granted=False,
            meaning='保存监控目标、指标、频率和启停配置；实际读取需单独绑定固定来源并激活，通知另行接通。')

    def read(self, db, actor, w, ref):
        self.guard(db, actor, w)
        value,_ = self.store.object(db,w,ref['id'],'competitor_monitor',ref)
        if digest({k:v for k,v in value.items() if k!='version'}) != ref['sha256']:
            raise Failure(409,'固定竞品监控配置摘要不同。','version_conflict')
        if self.store.origin(db,w,ref['id']) != 'first_party':
            raise Failure(403,'监控配置来源已撤回。','policy_unconfirmed')
        self.access.authority(db,w)
        row=db.execute('SELECT ref FROM competitor_monitor_heads WHERE workspace=? AND id=?',(w,value['monitor_id'])).fetchone()
        if not row:raise Failure(404,'监控配置不可访问。','not_found')
        current=json.loads(row['ref'])
        return dict(configuration=value,current_version=current,is_current=current==ref,
            collection_runtime='requires_explicit_activation',collection_authorization_granted=False)

    def current(self, db, actor, w, identifier):
        self.contracts.definition('common.schema.json','Id',identifier);self.guard(db,actor,w)
        row=db.execute('SELECT ref FROM competitor_monitor_heads WHERE workspace=? AND id=?',(w,identifier)).fetchone()
        if not row:raise Failure(404,'监控配置不可访问。','not_found')
        return self.read(db,actor,w,json.loads(row['ref']))

    def validate(self, payload):
        self.contracts.input('configureCompetitorMonitor',payload)
        url,store=payload['target_url'],payload['external_store']
        if (url is None)==(store is None):raise Failure(422,'竞品链接与店铺标识需明确选择其中一种，未猜测两者关系。')
        if url is not None:
            try:
                p=urlsplit(url)
                if (p.scheme not in ['http','https'] or not p.hostname or p.username is not None or p.password is not None
                        or not url.isascii() or any(ord(c)<33 or ord(c)==127 for c in url) or '\\' in url):raise ValueError()
                p.port
            except ValueError:raise Failure(422,'竞品链接需为完整HTTP(S)地址，无登录信息或控制字符；非ASCII路径请先编码。') from None
        else:
            if store['resource_type'] not in ['store','shop','seller']:
                raise Failure(422,'请选择店铺/商家类型的来源标识。')
            if any(not value.strip() or any(ord(c)<32 or ord(c)==127 for c in value) for value in store.values()):
                raise Failure(422,'店铺平台、来源范围及ID需非空且无控制字符。')
        metrics=payload['metrics']
        if len(set(metrics))!=len(metrics) or any(m not in METRICS for m in metrics):
            raise Failure(422,'选择已登记且不重复的监控指标。')
        validate_schedule(payload['schedule'])

    def save(self, db, actor, w, identifier, payload):
        self.contracts.definition('common.schema.json','Id',identifier);authority=self.guard(db,actor,w,True)
        self.validate(payload)
        row=db.execute('SELECT ref FROM competitor_monitor_heads WHERE workspace=? AND id=?',(w,identifier)).fetchone()
        old=self.read(db,actor,w,json.loads(row['ref'])) if row else None
        if (old['current_version'] if old else None) != payload['expected_version']:
            raise Failure(409,'监控配置已有新版本，请载入当前版本后再编辑。','version_conflict')
        body={k:v for k,v in payload.items() if k!='expected_version'}
        if old and all(old['configuration'][k]==v for k,v in body.items()):
            ref=old['current_version']
        else:
            if not old and db.execute('SELECT count(*) FROM competitor_monitor_heads WHERE workspace=?',(w,)).fetchone()[0]>=MAX_MONITORS:
                raise Failure(413,'本机经营空间最多200份监控配置，未删除旧配置。')
            if db.execute("SELECT count(*) FROM objects WHERE workspace=? AND kind='competitor_monitor'",(w,)).fetchone()[0]>=MAX_VERSIONS:
                raise Failure(413,'本机经营空间最多2000份监控配置版本，历史未截断。')
            at=now();value=self.store.put(db,w,'competitor_monitor',dict(body,monitor_id=identifier,
                metric_definitions=[dict(id=m,label=METRICS[m][0],meaning=METRICS[m][1]) for m in body['metrics']],
                usage_policy_ref=authority['authority_version'],created_at=at,created_by=actor,evaluation_only=True,
                collection_authorization_granted=False),revision=old['current_version']['revision']+1 if old else 1)
            ref=value['version'];db.execute('INSERT OR REPLACE INTO competitor_monitor_heads VALUES(?,?,?,?)',(w,identifier,encode(ref),at))
        result=dict(requirement_id='REQ-026',operation_id='configureCompetitorMonitor',data=dict(configuration_version=ref))
        self.contracts.definition('intelligence.schemas.json','configureCompetitorMonitorResult',result)
        return result

    def listing(self, db, actor, w, limit, cursor=None, identifier=None):
        self.guard(db,actor,w)
        if identifier:
            self.contracts.definition('common.schema.json','Id',identifier)
            refs=[json.loads(r[0])['version'] for r in db.execute("SELECT body FROM objects WHERE workspace=? AND kind='competitor_monitor' AND json_extract(body,'$.monitor_id')=? ORDER BY created DESC,id DESC",(w,identifier))]
        else:
            refs=[json.loads(r[0]) for r in db.execute('SELECT ref FROM competitor_monitor_heads WHERE workspace=? ORDER BY updated_at DESC,id DESC',(w,))]
        scope=encode(dict(resource='competitor-monitor-configurations',monitor=identifier,limit=limit))
        version=dict(id=w,revision=1,sha256=digest(refs));page=self.store.page(db,actor,w,scope,refs,version,limit,cursor)
        page['items']=[self.read(db,actor,w,ref) for ref in page['items']]
        return page
