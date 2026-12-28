"""Versioned scenario observations, immutable evaluations and a local-only outbox."""
import json
from dataclasses import dataclass
from pathlib import Path
import time

from . import scenario_compute as compute
from .conditions import validate_rule_fields, validate_rule_set
from .lookalike import Lookalike
from .scenario_receiver import ReceiverClient
from .service import Service
from .store import Failure, digest, encode, now, uid
from .scenario_demand import ScenarioDemand, definition as demand_definition


def implementation():
    return dict(method=compute.METHOD, source_sha256={n: digest(Path(__file__).with_name(n).read_bytes())
        for n in ['scenarios.py', 'scenario_compute.py', 'scenario_receiver.py', 'scenario_demand.py', 'conditions.py']},
        demand_model=demand_definition())


@dataclass(frozen=True)
class ScenarioVerified:
    job: str
    context_sha256: str
    report_sha256: str


class Scenarios:
    def __init__(self, store, contracts, receiver=None):
        self.store, self.contracts = store, contracts
        self.look = Lookalike(store, contracts)
        self.service = Service(store, contracts)
        self.receiver = receiver or ReceiverClient()
        self.demand = ScenarioDemand(store, contracts)

    def initialize(self):
        descriptor = self.receiver.descriptor()
        with self.store.connection() as db:
            db.executescript('''
                CREATE TABLE IF NOT EXISTS scenario_heads(workspace TEXT,id TEXT,version TEXT,PRIMARY KEY(workspace,id));
                CREATE TABLE IF NOT EXISTS scenario_artifacts(workspace TEXT,id TEXT,PRIMARY KEY(workspace,id));
                CREATE TABLE IF NOT EXISTS scenario_prediction_attempts(workspace TEXT,job TEXT,body TEXT,PRIMARY KEY(workspace,job));
                CREATE TABLE IF NOT EXISTS scenario_deliveries(id TEXT PRIMARY KEY,workspace TEXT,actor TEXT,
                    event_key TEXT,body TEXT,owner TEXT,epoch INTEGER NOT NULL DEFAULT 0,lease REAL NOT NULL DEFAULT 0);
                CREATE UNIQUE INDEX IF NOT EXISTS scenario_active_event ON scenario_deliveries(workspace,event_key)
                    WHERE json_extract(body,'$.state')!='cancelled';
            ''')
        with self.store.transaction() as db:
            for w in self.store.context(db)['workspaces']:
                self.register(db, w['id'], 'scenario_processor', implementation())
                self.register(db, w['id'], 'scenario_receiver', descriptor)

    def register(self, db, w, kind, definition):
        key = kind + ':' + w
        row = db.execute('SELECT value FROM settings WHERE key=?', (key,)).fetchone()
        ref = json.loads(row[0]) if row else None
        if ref and self.store.object(db, w, ref['id'], kind, ref)[0]['definition'] == definition:
            return
        value = self.store.put(db, w, kind, dict(definition=definition, created_at=now()))
        db.execute('INSERT OR REPLACE INTO settings VALUES(?,?)', (key, encode(value['version'])))

    def current(self, db, w, kind):
        row = db.execute('SELECT value FROM settings WHERE key=?', (kind + ':' + w,)).fetchone()
        if not row:
            raise Failure(503, '场景运行环境尚未登记。', 'capability_unverified')
        return self.object(db, w, json.loads(row[0]), kind)

    def object(self, db, w, ref, kind):
        value = self.store.object(db, w, ref['id'], kind, ref)[0]
        if digest({k: v for k, v in value.items() if k != 'version'}) != ref['sha256']:
            raise Failure(409, '场景固定对象与内容摘要不同。', 'version_conflict')
        return value

    def guard(self, db, actor, w):
        return self.look.guard(db, actor, w)

    def lineage(self, db, actor, w, refs, cache=None):
        guards = self.look.lineage(db, actor, w, refs, cache)
        extra = set()
        for ref in guards:
            kind = db.execute('SELECT kind FROM objects WHERE workspace=? AND id=?', (w,ref['id'])).fetchone()
            if kind and kind[0] == 'canonical_product':
                extra.update(self.demand.products.lineage(db, w, [ref]))
        return self.look.lineage(db, actor, w, guards+[json.loads(v) for v in extra], cache) if extra else guards

    def processor(self, db, w):
        value = self.current(db, w, 'scenario_processor')
        if value['definition'] != implementation():
            raise Failure(409, '场景处理实现已改变，请重新核对并保存规则。', 'version_conflict')
        return value

    def setup(self, db, actor, w):
        authority = self.guard(db, actor, w)
        target = self.current(db, w, 'scenario_receiver')
        descriptor = self.receiver.descriptor()
        if target['definition'] != descriptor:
            raise Failure(409, '本地接收器登记与运行配置不同。', 'version_conflict')
        channels = {k: dict(available=False, meaning='本项目该场景的分发适配和权限尚未就绪。')
            for k in ['google_ads', 'shopify', 'zendesk']}
        channels['local_receiver'] = dict(available=descriptor is not None,
            meaning='自有回环测试接收器，接收确认不代表厂商投放或消费者送达。')
        runtime = db.execute("SELECT value FROM settings WHERE key='text_runtime'").fetchone()
        return dict(usage_policy_ref=authority, processing_version=self.processor(db, w)['version'],
            demand_prediction=dict(model_sha256=digest(demand_definition()),
                available=bool(runtime and json.loads(runtime[0])['enabled']), maximum_events=8),
            receiver_version=target['version'] if descriptor else None, receiver=descriptor, channels=channels,
            evaluation_only=True, purpose='analytics', maximum_events=500, maximum_bytes=compute.MAX_BYTES)

    def validate_authority(self, db, actor, w, ref):
        authority = self.guard(db, actor, w)
        self.store.object(db, w, ref['id'], 'authority', ref)
        if authority != ref:
            raise Failure(409, '本机场景分析用途依据已改变。', 'version_conflict')

    def text(self, values):
        try:
            for value in values:
                if not value.strip() or '\0' in value:
                    raise ValueError('empty or NUL')
                value.encode('utf-8')
        except (ValueError, UnicodeError):
            raise Failure(422, '场景名称、内容和标识须明确且为有效Unicode，不能包含NUL。') from None

    def validate_events(self, db, actor, w, payload):
        self.contracts.definition('local-scenario.schema.json', 'EventSetCreate', payload)
        self.validate_authority(db, actor, w, payload['usage_policy_ref'])
        self.text([payload[k] for k in ['name', 'consumer_namespace', 'stream_id']])
        if compute.moment(payload['as_of']) > compute.moment(now()):
            raise Failure(422, '事件数据截至不能晚于当前处理时刻。')
        if len(encode(payload).encode()) > compute.MAX_BYTES:
            raise Failure(413, '事件资料超过8MiB，未截断。')

    def create_events(self, db, actor, w, payload):
        self.validate_events(db, actor, w, payload)
        return self.store.put(db, w, 'scenario_events', dict(payload, created_at=now(), purpose='analytics',
            input_versions=[payload['usage_policy_ref']], evaluation_only=True), origin='unverified_upload')

    def validate_rule(self, db, actor, w, payload):
        self.contracts.definition('local-scenario.schema.json', 'RuleCreate', payload)
        self.validate_authority(db, actor, w, payload['usage_policy_ref'])
        self.text([payload['name'], payload['reason'], payload['definition']['headline'], payload['definition']['body']])
        definition = payload['definition']
        self.text(definition['contexts'] + definition['product_ids'])
        if not 0 < compute.moment(definition['end']) - compute.moment(definition['start']) <= 366 * 86400:
            raise Failure(422, '绝对时间窗口须递增且不超过366天。')
        if ((definition['daily_start'] is None) != (definition['daily_end'] is None)
                or definition['daily_start'] is not None and definition['daily_start'] == definition['daily_end']):
            raise Failure(422, '日内时段须明确全天，或不同的起止时刻。')
        if scene := definition.get('scene'):
            self.text([scene['product_name'], scene['audience_name']])
            if len(definition['product_ids']) != 1 or len(definition['contexts']) != 1 or definition['channel'] != 'local_receiver' or definition.get('demand_prediction'):
                raise Failure(422, '场景试推需要一个商品、一种行为和本机收件箱。')
            if scene.get('profile_version'):
                profile, _, _ = self.look.source(db, actor, w, scene['profile_version'])
                if definition['profile_rules']:
                    validate_rule_fields(definition['profile_rules'], profile['snapshot']['fields'])
            kind, trigger = scene['kind'], definition['contexts'][0]
            if kind == 'custom':
                self.text([scene['need']])
                if trigger in compute.STOP_EVENTS:
                    raise Failure(422, '退订、移出购物车或已付款不能设为推送条件。')
            elif compute.TRIGGERS[kind] != trigger:
                raise Failure(422, '场景类型与用户行为不一致。')
            if scene['delay_seconds'] >= definition['maximum_event_age_seconds']:
                raise Failure(422, '等待时间须短于行为有效期。')
        if definition['profile_rules'] is not None:
            validate_rule_set(definition['profile_rules'])
        from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
        try:
            ZoneInfo(definition['timezone'])
        except ZoneInfoNotFoundError:
            raise Failure(503, '运行主机缺少规则所需时区数据。', 'capability_unverified') from None
        if payload['processing_version'] != self.processor(db, w)['version']:
            raise Failure(409, '场景规则未引用当前处理实现。', 'version_conflict')
        if definition.get('demand_prediction'):
            if len(definition['product_ids']) != 1:
                raise Failure(422, '单商品需求预测需明确绑定一个来源事件商品标识，不能猜测跨商品关系。')
            self.text([definition['demand_prediction']['need'], *definition['demand_prediction']['profile_fields']])
            self.demand.prepare(db, w, definition['demand_prediction'])
    def save_rule(self, db, actor, w, payload):
        self.validate_rule(db, actor, w, payload)
        head = db.execute('SELECT version FROM scenario_heads WHERE workspace=? AND id=?', (w, payload['scenario_id'])).fetchone()
        if (json.loads(head[0]) if head else None) != payload['expected_version']:
            raise Failure(409, '场景规则已有新版本，请先核对。', 'version_conflict')
        if payload['scenario_id'] is not None and head is None:
            raise Failure(404, '指定场景不存在，首次保存不提供场景标识。', 'not_found')
        if payload['scenario_id'] is None and payload['expected_version'] is not None:
            raise Failure(422, '首次规则保存不能引用旧版本。')

        if payload['scenario_id'] is None and db.execute('SELECT count(*) FROM scenario_heads WHERE workspace=?', (w,)).fetchone()[0] >= 50:
            raise Failure(422, '每个本机空间最多50组场景，旧版本不清除。')
        identifier = payload['scenario_id'] or uid()
        inputs = [payload['processing_version'], payload['usage_policy_ref']]
        if bound := payload['definition'].get('scene', {}).get('profile_version'):
            inputs.append(bound)
        if payload['definition'].get('demand_prediction'):
            inputs.append(payload['definition']['demand_prediction']['product_version'])
        value = self.store.put(db, w, 'scenario_rule', dict(payload, scenario_id=identifier, created_at=now(),
            input_versions=inputs, evaluation_only=True))
        db.execute('INSERT INTO scenario_heads VALUES(?,?,?) ON CONFLICT(workspace,id) DO UPDATE SET version=excluded.version',
            (w, identifier, encode(value['version'])))
        return value

    def rule(self, db, actor, w, ref, current=True):
        self.lineage(db, actor, w, [ref])
        value = self.object(db, w, ref, 'scenario_rule')
        if current:
            head = db.execute('SELECT version FROM scenario_heads WHERE workspace=? AND id=?', (w, value['scenario_id'])).fetchone()
            if not head or json.loads(head[0]) != ref:
                raise Failure(409, '历史规则不能发起新的触发动作，请核对当前版本。', 'version_conflict')
        return value

    def prepare(self, db, actor, w, payload, current=True, runtime=True):
        self.contracts.input('evaluateScenario', payload)
        if payload.get('calculation_mode', 'business') != 'evaluation' or payload.get('purpose', 'advertising') != 'analytics':
            raise Failure(403, '正式广告场景未开放，请明确选择本机evaluation/analytics。', 'policy_unconfirmed')
        self.validate_authority(db, actor, w, payload['usage_policy_ref'])
        rule = self.rule(db, actor, w, payload['rule_version'], current)
        processor = self.processor(db, w)
        if current and rule['processing_version'] != processor['version']:
            raise Failure(409, '规则使用的处理实现已改变，旧输入未自动迁移。', 'version_conflict')
        bound = rule['definition'].get('scene', {}).get('profile_version')
        if bound and bound != payload['profile_version']:
            raise Failure(409, '会员画像和场景设置不一致，请重新选择并保存。', 'version_conflict')
        profile, quality, keys = self.look.source(db, actor, w, payload['profile_version'])
        if rule['definition']['profile_rules'] is not None:
            validate_rule_fields(rule['definition']['profile_rules'], profile['snapshot']['fields'])
        demand = None
        if rule['definition'].get('demand_prediction'):
            demand = self.demand.prepare(db, w, rule['definition']['demand_prediction'], profile, keys, runtime, current)
        events = [self.object(db, w, ref, 'scenario_events') for ref in payload['context_sources']]
        if len({encode(ref) for ref in payload['context_sources']}) != len(events):
            raise Failure(422, '事件来源不能重复引用。')
        if any(v['consumer_namespace'] != quality['consumer_namespace'] for v in events):
            raise Failure(422, '事件和画像须明确属于相同消费者标识空间，未猜测跨来源身份。')
        try:
            if compute.moment(payload['observed_at']) > compute.moment(now()):
                raise ValueError('future')
        except (TypeError, ValueError):
            raise Failure(422, '场景核对时刻须明确且不能晚于当前时刻。') from None
        receiver_ref = payload.get('receiver_version')
        receiver = self.object(db, w, receiver_ref, 'scenario_receiver') if receiver_ref else None
        descriptor = receiver['definition'] if receiver else None
        if current:
            target = self.current(db, w, 'scenario_receiver')
            expected = target['version'] if target['definition'] is not None else None
            if rule['definition']['channel'] == 'local_receiver' and (expected != receiver_ref or runtime and target['definition'] != self.receiver.descriptor()):
                raise Failure(409, '当前本地接收器与核对引用不同。', 'version_conflict')
        if rule['definition']['channel'] != 'local_receiver' and receiver_ref is not None:
            raise Failure(422, '厂商渠道不能借用本地接收器引用。')
        refs = [payload['rule_version'], payload['profile_version'], *payload['context_sources'], payload['usage_policy_ref']]
        if demand:
            refs.append(demand['config']['product_version'])
        if receiver_ref:
            refs.append(receiver_ref)
        guards=self.lineage(db, actor, w, refs)
        guard_ids=[v['id'] for v in guards]
        artifact_ids=[r[0] for r in db.execute("SELECT id FROM objects WHERE workspace=? AND kind='artifact' AND id IN ("+','.join('?' for _ in guard_ids)+')',(w,*guard_ids))]
        if sum(len(v['events']) for v in events) > 500 or len(encode([events, profile]).encode()) > compute.MAX_BYTES:
            raise Failure(413, '事件合计500条、完整依据8MiB为当前上限，未截断。')
        history = [{k: v for k, v in json.loads(r[0]).items() if k in ['id', 'event_key', 'identity', 'state', 'acknowledged_at', 'scenario_id', 'target', 'consumer_namespace']} for r in db.execute('SELECT body FROM scenario_deliveries WHERE workspace=? ORDER BY rowid', (w,))]
        return dict(guards=guards,guard_artifact_ids=sorted(artifact_ids),rule=rule, profile=profile, quality=quality, identity_fields=keys, events=events, demand=demand,
            consumer_namespace=quality['consumer_namespace'], refs=refs, observed_at=payload['observed_at'],
            receiver=descriptor, receiver_id=descriptor['receiver_id'] if descriptor else rule['definition']['channel'], history=history)

    def check_inputs(self, db, actor, w, payload, refs, context=None):
        if context is None:
            if self.prepare(db,actor,w,payload)['refs']!=refs:
                raise Failure(409,'场景依据已改变。','version_conflict')
            return
        # Fixed content is checked at preparation and final publication. During
        # the CPU loop, inspect mutable permission/origin/head/expiry controls
        # without parsing and validating the complete profile for every event.
        self.validate_authority(db,actor,w,payload['usage_policy_ref'])
        if context.get('demand'):
            self.demand.prepare(db, w, context['demand']['config'])
        head=db.execute('SELECT version FROM scenario_heads WHERE workspace=? AND id=?',(w,context['rule']['scenario_id'])).fetchone()
        if (context['refs']!=refs or not head or json.loads(head[0])!=payload['rule_version']
                or context['rule']['processing_version']!=self.processor(db,w)['version']):
            raise Failure(409,'场景规则或处理实现已改变。','version_conflict')
        if context['receiver'] is not None:
            target=self.current(db,w,'scenario_receiver')
            if target['version']!=payload['receiver_version'] or target['definition']!=self.receiver.descriptor():
                raise Failure(409,'本机接收器配置已改变。','version_conflict')
        ids=[v['id'] for v in context['guards']]
        origins=list(db.execute('SELECT id,origin FROM origins WHERE id IN ('+','.join('?' for _ in ids)+')',ids))
        if len(origins)!=len(ids) or any(r[1] not in ['fictional','vendor_sample','vendor_test_api','first_party','unverified_upload'] for r in origins):
            raise Failure(403,'场景来源已撤回或不能用于本机分析。','policy_unconfirmed')
        by_id={v['id']:v for v in context['guards']}
        for identifier in context['guard_artifact_ids']:
            row=db.execute('SELECT body,length(content) FROM objects WHERE workspace=? AND id=?',(w,identifier)).fetchone()
            if not row:raise Failure(404,'场景依据附件不可访问。','not_found')
            value=json.loads(row[0])
            if value['version']!=by_id[identifier] or value.get('download_state')!='ready' or value.get('byte_length')!=row[1]:
                raise Failure(409,'场景依据附件当前不可读取。','version_conflict')
            if value.get('expires_at') and compute.moment(value['expires_at'])<=compute.moment(now()):
                raise Failure(403,'场景依据附件已过期。','policy_unconfirmed')

    def calculate(self, context, check, transport=None, record_response=lambda response: None, previous=None):
        report = compute.calculate(context, check)
        source = self.demand.input(context, report)
        response = None
        if source and source['event_keys']:
            if previous is not None:
                if previous['source_sha256'] != digest(source['text'].encode()):
                    raise Failure(409, '原预测响应与当前固定输入不同，未重新运行。', 'version_conflict')
                response = previous['response']
            else:
                response = transport.run(source['text'], context['demand']['definition'], check)
                record_response(response)
        report = self.demand.apply(context, report, response)
        if len(encode(report).encode()) > compute.MAX_BYTES:
            raise Failure(413, '完整场景账本超过8MiB，未发布部分结果。')
        return report

    def verify(self, context, report, check, job):
        expected = self.demand.apply(context, compute.calculate(context, check), report.get('model_response'))
        if report != expected:
            raise Failure(502, '场景账本未通过独立重算。', 'internal_error')
        return ScenarioVerified(job, digest(context), digest(report))

    def prediction_attempt(self, db, actor, w, job):
        row = db.execute('SELECT body FROM scenario_prediction_attempts WHERE workspace=? AND job=?', (w,job)).fetchone()
        if not row:
            return None
        value = json.loads(row[0])
        self.lineage(db, actor, w, value['input_versions'])
        return value

    def record_prediction(self, db, actor, w, job, context, response):
        self.lineage(db, actor, w, context['refs'])
        source = self.demand.input(context, compute.calculate(context))
        value = dict(input_versions=context['refs'], source_sha256=digest(source['text'].encode()),
            model_sha256=digest(context['demand']['definition']), response=response, recorded_at=now())
        if len(encode(value).encode()) > 131072:
            raise Failure(413, '预测原响应超过诊断上限，未发布。')
        old = self.prediction_attempt(db, actor, w, job)
        if old:
            if any(old[k] != value[k] for k in ['input_versions','source_sha256','model_sha256','response']):
                raise Failure(409, '原预测任务已有不同响应，未覆盖。', 'version_conflict')
            return old
        db.execute('INSERT INTO scenario_prediction_attempts VALUES(?,?,?)', (w,job,encode(value)))
        return value

    def publish(self, db, actor, w, job, payload, context, report, verified):
        current = self.prepare(db, actor, w, payload)
        stable = lambda v: {k: x for k, x in v.items() if k != 'history'}
        if stable(current) != stable(context):
            raise Failure(409, '场景依据已改变。', 'version_conflict')
        if not isinstance(verified, ScenarioVerified) or verified != ScenarioVerified(job, digest(context), digest(report)):
            raise Failure(502, '场景结果或处理上下文未核验。', 'internal_error')
        artifact = self.service.artifact(db, w, encode(report).encode(), 'application/json', context['refs'], 'unverified_upload')
        db.execute('INSERT INTO scenario_artifacts VALUES(?,?)', (w, artifact['version']['id']))
        channel = context['rule']['definition']['channel']
        capability = dict(channel=channel, available=channel == 'local_receiver' and context['receiver'] is not None,
            meaning='仅自有本地接收确认，不代表厂商投放或消费者送达。' if channel == 'local_receiver' else '本项目该渠道场景分发适配及权限未就绪。')
        targets = [dict(event_key=r['event_key'], identity=r['identity'], event_id=r['event_id'], stream_id=r['stream_id'])
            for r in report['rows'] if r['disposition'] == 'matched']
        dispatch_payload = dict(targets=targets, headline=context['rule']['definition']['headline'],
            body=context['rule']['definition']['body'], receiver=context['receiver'], rule_version=payload['rule_version'],
            input_versions=context['refs'], consumer_namespace=context['consumer_namespace'], identity_fields=context['identity_fields'], purpose='analytics', transport='owned_loopback_test', new_cost=0)
        provenance = self.service.provenance(db, w, context['refs'], payload['rule_version'])
        provenance['gaps'] += ['潜在需求是模型候选，效果未验证；广告许可及真实转化效果仍未确认。'
            if context.get('demand') else '需求由行为规则推断，未验证广告许可或真实转化效果。'
            if context['rule']['definition'].get('scene') else '本规则仅比较明确观察，未启用潜在需求模型；广告许可及真实转化效果未验证。']
        value = self.store.put(db, w, 'scenario_evaluation', dict(job_id=job, request=payload, input_versions=context['refs'],
            report=artifact, scenario_id=context['rule']['scenario_id'], receiver=context['receiver'],
            payload=dispatch_payload, payload_sha256=digest(dispatch_payload), targets=targets, matched_count=len(targets),
            transport_capability=capability, provenance=provenance, created_at=now(), evaluation_only=True), origin='unverified_upload')
        result = dict(requirement_id='REQ-009', operation_id='evaluateScenario', data=dict(
            matched_rule_ids=[context['rule']['scenario_id']] if targets else [], proposals=[], provenance=provenance,
            evaluation_version=value['version'], validation_artifact=artifact, transport_capability=capability))
        self.contracts.definition('marketing.schemas.json', 'evaluateScenarioResult', result)
        return result, value['version']

    def read(self, db, actor, w, identifier, cache=None):
        if cache is not None and identifier in cache['records']:
            return cache['records'][identifier]
        value = self.store.object(db, w, identifier, 'scenario_evaluation')[0]
        self.object(db, w, value['version'], 'scenario_evaluation')
        self.lineage(db, actor, w, [value['version'], value['report']['version']], cache['refs'] if cache is not None else None)
        if cache is not None:cache['records'][identifier] = value
        return value

    def artifact_access(self, db, actor, w, value):
        if db.execute('SELECT 1 FROM scenario_artifacts WHERE workspace=? AND id=?', (w, value['version']['id'])).fetchone():
            self.lineage(db, actor, w, [value['version']])

    def check_dispatch(self, db, actor, w, payload):
        self.contracts.definition('local-scenario.schema.json', 'DispatchCreate', payload)
        value = self.read(db, actor, w, payload['evaluation_version']['id'])
        if value['version'] != payload['evaluation_version'] or value['payload_sha256'] != payload['payload_sha256']:
            raise Failure(409, '核对的场景结果、内容或对象与原版本不同。', 'version_conflict')
        self.prepare(db, actor, w, value['request'])
        return value

    def dispatch(self, db, actor, w, payload):
        value = self.check_dispatch(db, actor, w, payload)
        request = dict(value['request'], observed_at=now())
        context = self.prepare(db, actor, w, request)
        if not value['transport_capability']['available'] or context['receiver'] is None:
            raise Failure(409, '所选渠道场景适配未就绪；未发送或创建投放动作。', 'capability_unverified')
        report = self.calculate(context, lambda: None,
            previous=self.prediction_attempt(db, actor, w, value['job_id']))
        eligible = [r['event_key'] for r in report['rows'] if r['disposition'] == 'matched']
        if not eligible or set(eligible) != {v['event_key'] for v in value['targets']}:
            raise Failure(409, '时效、频控或原对象已改变；整批未改换对象或发送。', 'version_conflict')
        if db.execute('SELECT count(*) FROM scenario_deliveries WHERE workspace=?', (w,)).fetchone()[0] + len(eligible) > 1000:
            raise Failure(422, '本地回执记录到1000条上限，旧幂等历史未清除。')
        output = []
        times = {r['event_key']: r['insight']['scheduled_at'] for r in report['rows'] if r.get('insight') and r['disposition']=='matched'}
        for target in value['targets']:
            fixed = dict(value['payload'], targets=[target], evaluation_version=value['version'])
            delivery = dict(id=uid(), revision=1, state='queued', action='send', event_key=target['event_key'],
                identity=target['identity'], scenario_id=value['scenario_id'], consumer_namespace=context['consumer_namespace'],
                target=context['receiver_id'], receiver=context['receiver'], evaluation_version=value['version'],
                input_versions=context['refs'], payload=fixed, payload_sha256=digest(fixed), attempts=[],
                created_at=now(), acknowledged_at=None, receipt=None, purpose='analytics', transport='owned_loopback_test')
            due = times.get(target['event_key'])
            if due:
                delivery['scheduled_at'] = due
            db.execute('INSERT INTO scenario_deliveries(id,workspace,actor,event_key,body,lease) VALUES(?,?,?,?,?,?)',
                (delivery['id'], w, actor, delivery['event_key'], encode(delivery), float(compute.moment(due) - compute.EPOCH) if due else 0))
            self.store.audit(db, actor, w, 'scenario.dispatch_queued', delivery['id'])
            output.append(delivery)
        return dict(items=output, evaluation_version=value['version'])

    def fixed_delivery(self, value, evaluation):
        targets=[v for v in evaluation['targets'] if v['event_key']==value['event_key']]
        if len(targets)!=1:
            raise Failure(409,'处理记录不属于原核对对象。','version_conflict')
        expected=dict(evaluation['payload'],targets=targets,evaluation_version=evaluation['version'])
        if (value['payload']!=expected or value['payload_sha256']!=digest(expected)
                or value['identity']!=targets[0]['identity'] or value['scenario_id']!=evaluation['scenario_id']
                or value['receiver']!=evaluation['receiver'] or value['consumer_namespace']!=expected['consumer_namespace']
                or value['target']!=evaluation['receiver']['receiver_id']):
            raise Failure(409,'处理记录与原核对载荷、身份空间或接收方不同，未使用改写内容。','version_conflict')

    def delivery(self, db, actor, w, identifier, content=True, cache=None):
        self.guard(db, actor, w)
        row = db.execute('SELECT * FROM scenario_deliveries WHERE id=? AND workspace=?', (identifier, w)).fetchone()
        if not row:
            raise Failure(404, '场景处理记录不可访问。', 'not_found')
        body = json.loads(row['body'])
        if body['id']!=row['id'] or body['event_key']!=row['event_key']:raise Failure(409,'处理记录身份不匹配。','version_conflict')
        if content:
            evaluation=self.read(db, actor, w, body['evaluation_version']['id'], cache)
            self.fixed_delivery(body,evaluation)
        return row, body

    def delivery_context(self,db,actor,w,value,evaluation,query=False):
        self.fixed_delivery(value,evaluation)
        context=self.prepare(db,actor,w,dict(evaluation['request'],observed_at=now()),current=False,runtime=False)
        if not query:
            self.rule(db,actor,w,evaluation['request']['rule_version'],current=True)
            if context['rule']['processing_version']!=self.processor(db,w)['version']:
                raise Failure(409,'原处理实现已改变，未将旧载荷迁移到新规则。','version_conflict')
        current=self.current(db,w,'scenario_receiver')['definition']
        if current!=value['receiver'] or self.receiver.descriptor()!=value['receiver']:
            raise Failure(409,'原接收方当前未核验，未改用其他接收方。','version_conflict')
        return context

    def control(self, db, actor, w, identifier, payload):
        self.contracts.definition('local-scenario.schema.json', 'DeliveryControl', payload)
        row, value = self.delivery(db, actor, w, identifier,content=payload['action']!='cancel')
        if value['revision'] != payload['expected_revision']:
            raise Failure(409, '回执记录已改变，请先刷新。', 'version_conflict')
        action, state = payload['action'], value['state']
        if action == 'cancel':
            if state not in ['queued','blocked'] or value['attempts']:
                raise Failure(409, '发送已开始或结果未知，不能保证撤回；请核对原回执。', 'version_conflict')
            value['state'] = 'cancelled'
        else:
            if action == 'query' and state not in ['unknown', 'not_received', 'failed', 'blocked']:
                raise Failure(409, '当前记录不需要查询原回执。', 'version_conflict')
            if action == 'retry' and state not in ['not_received', 'failed', 'blocked']:
                raise Failure(409, '未知结果先查询原回执，未另发一份载荷。', 'version_conflict')
            evaluation = self.read(db, actor, w, value['evaluation_version']['id'])
            context = self.delivery_context(db,actor,w,value,evaluation,query=action=='query')
            if context['receiver'] != value['receiver']:
                raise Failure(409, '接收方配置已改变，未迁移旧处理。', 'version_conflict')
            value.update(state='queued', action=action)
        value['revision'] += 1
        db.execute('UPDATE scenario_deliveries SET body=?,lease=0 WHERE id=?', (encode(value), identifier))
        self.store.audit(db, actor, w, 'scenario.' + action, identifier)
        return {k:value[k] for k in ['id','revision','state']}

    def tick(self, owner, lease_seconds=30):
        with self.store.transaction() as db:
            row = db.execute("SELECT * FROM scenario_deliveries WHERE lease<? AND json_extract(body,'$.state') IN ('queued','sending','querying') ORDER BY rowid LIMIT 1", (time.time(),)).fetchone()
            if not row:
                return False
            w, actor = row['workspace'], row['actor']
            value = json.loads(row['body'])
            query = value['action'] == 'query' or value['state'] in ['sending', 'querying']
            try:
                if value['id']!=row['id'] or value['event_key']!=row['event_key']:raise Failure(409,'处理记录身份不匹配。','version_conflict')
                self.guard(db, actor, w)
                evaluation = self.read(db, actor, w, value['evaluation_version']['id'])
                context = self.delivery_context(db,actor,w,value,evaluation,query=query)
                if context['receiver'] != value['receiver']:
                    raise Failure(409, '接收方已改变。', 'version_conflict')
                if not query:
                    report = compute.calculate(dict(context, history=[v for v in context['history'] if v['id'] != value['id']]))
                    eligible = [v for v in report['rows'] if v['disposition'] == 'matched' and v['event_key'] == value['event_key']]
                    if eligible and eligible[0].get('insight'):
                        due = float(compute.moment(eligible[0]['insight']['scheduled_at']) - compute.EPOCH)
                        if due > time.time():
                            db.execute('UPDATE scenario_deliveries SET lease=? WHERE id=?', (due, row['id']))
                            return True
                    if not eligible:
                        raise Failure(409, '发送前原事件不再满足时效或频控。', 'version_conflict')
            except Failure:
                value.update(state='unknown' if value['attempts'] else 'blocked', revision=value['revision'] + 1,
                    reason='current_authority_source_time_or_receiver_not_verified')
                db.execute('UPDATE scenario_deliveries SET body=?,lease=0 WHERE id=?', (encode(value), row['id']))
                return True
            epoch = row['epoch'] + 1
            value.update(state='querying' if query else 'sending', revision=value['revision'] + 1)
            value['attempts'].append(dict(kind='query' if query else 'post', at=now(), outcome='pending'))
            db.execute('UPDATE scenario_deliveries SET body=?,owner=?,epoch=?,lease=? WHERE id=?',
                (encode(value), owner, epoch, time.time() + lease_seconds, value['id']))
        try:
            result = self.receiver.request(value, query=query)
        except Exception:
            result = dict(state='unknown', receipt=None, reason='receiver_response_not_verified')
        with self.store.transaction() as db:
            row = db.execute('SELECT * FROM scenario_deliveries WHERE id=?', (value['id'],)).fetchone()
            if row['owner'] != owner or row['epoch'] != epoch or row['lease'] <= time.time():
                return True
            value = json.loads(row['body'])
            value['attempts'][-1].update(outcome=result['state'], finished_at=now())
            value.update(result, revision=value['revision'] + 1)
            if value['state'] == 'acknowledged':
                value['acknowledged_at'] = now()
            db.execute('UPDATE scenario_deliveries SET body=?,lease=0 WHERE id=?', (encode(value), value['id']))
            self.store.audit(db, actor, w, 'scenario.receiver_' + value['state'], value['id'])
        return True
