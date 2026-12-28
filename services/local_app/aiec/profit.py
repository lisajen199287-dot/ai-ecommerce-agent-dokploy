"""Local per-unit profit assumptions, exact money and immutable scenario records."""
import json
import re
from decimal import Context, Decimal, ROUND_HALF_UP, localcontext
from pathlib import Path

from .service import Service
from .store import Failure, encode, now

CURRENCIES = json.loads((Path(__file__).resolve().parents[1] / 'fixtures/currency-minor-units-20261030.json').read_text())['minor_units']
ROUNDING = dict(profile='profit_rounding_v1', currencies=CURRENCIES, mode='ROUND_HALF_UP',
                fee='price*ratio rounded once to currency minor units; supplied costs already in minor units')
FORMULA = dict(profile='unit_profit_v1', profit='price-purchase-logistics-advertising-tax-fee-other_costs',
               break_even_advertising='price-purchase-logistics-tax-fee-other_costs', margin='profit/price; undefined if price=0')
OTHER = dict(profile='manual_per_unit_extra_cost_v1', meaning='Explicit operator-entered, non-negative per-unit test assumption; not an observed platform fee')
MONEY_FIELDS = ['price', 'purchase', 'logistics', 'advertising', 'tax']


class Profit:
    def __init__(self, store, contracts):
        self.store, self.contracts = store, contracts
        self.service = Service(store, contracts)

    def initialize(self):
        with self.store.transaction() as db:
            for workspace in self.store.context(db)['workspaces']:
                key = 'profit_rules:' + workspace['id']
                refs = []
                for kind, definition in [('profit_rounding', ROUNDING), ('profit_formula', FORMULA), ('profit_other_policy', OTHER)]:
                    expected = dict(definition=definition, environment='local_test', business_confirmed=False)
                    value = None
                    for row in db.execute('SELECT body FROM objects WHERE workspace=? AND kind=?', (workspace['id'], kind)):
                        candidate = json.loads(row['body'])
                        if {k:v for k,v in candidate.items() if k != 'version'} == expected:
                            value = candidate; break
                    refs.append((value or self.store.put(db, workspace['id'], kind, expected))['version'])
                body = dict(rounding_rule_version=refs[0], formula_version=refs[1], other_cost_policy_version=refs[2],
                    currencies=CURRENCIES, rounding_mode='ROUND_HALF_UP', evaluation_only=True, business_confirmed=False)
                db.execute('INSERT INTO settings VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value', (key, encode(body)))

    def rules(self, db, workspace):
        return json.loads(db.execute('SELECT value FROM settings WHERE key=?', ('profit_rules:' + workspace,)).fetchone()[0])

    def _rule(self, db, workspace, ref, kind, current):
        self.store.object(db, workspace, ref['id'], kind, ref)
        if ref != current:
            raise Failure(409, '试算口径已变化，请刷新口径后重算；原方案仍保留。', 'version_conflict')

    def calculate(self, db, workspace, payload):
        self.contracts.input('calculateProfit', payload)
        rules = self.rules(db, workspace)
        self._rule(db, workspace, payload['rounding_rule_version'], 'profit_rounding', rules['rounding_rule_version'])
        currency = payload['price']['currency']
        if currency not in CURRENCIES:
            raise Failure(422, '该币种尚未配置本地分位口径；请选择已列明的测试币种。')
        scale = CURRENCIES[currency]
        quantum = Decimal(1).scaleb(-scale)
        costs = [payload[k] for k in MONEY_FIELDS] + [item['amount'] for item in payload['other_costs']]
        with localcontext() as context:
            context.prec = 100
            if any(m['currency'] != currency for m in costs):
                raise Failure(422, '本次所有金额必须同币种；未进行自动换汇。')
            if any(Decimal(m['amount']) != Decimal(m['amount']).quantize(quantum) for m in costs):
                raise Failure(422, '输入金额超出该币种分位，请明确修正后重算；未自动舍去输入。')
            for item in payload['other_costs']:
                label = item['name'].strip().casefold()
                if not label:
                    raise Failure(422, '额外成本名称需非空，请说明各项成本。')
                self._rule(db, workspace, item['policy_version'], 'profit_other_policy', rules['other_cost_policy_version'])
            ratio = Decimal(str(payload['platform_fee_ratio']))
            if not ratio.is_finite() or not 0 <= ratio <= 1:
                raise Failure(422, '平台费率必须为0至1的有限比例。')
            values = {k:Decimal(payload[k]['amount']) for k in MONEY_FIELDS}
            fee = (values['price'] * ratio).quantize(quantum, rounding=ROUND_HALF_UP)
            other = sum((Decimal(item['amount']['amount']) for item in payload['other_costs']), Decimal(0))
            fixed = values['purchase'] + values['logistics'] + values['tax'] + fee + other
            profit = values['price'] - fixed - values['advertising']
            def money(value):
                amount = format((value if value else abs(value)).quantize(quantum), 'f')
                if len(amount) > 40:
                    raise Failure(422, '计算结果超出当前金额范围，请缩小本次单件金额。')
                return dict(amount=amount, currency=currency)
            margin = dict(state='known', value=float(profit / values['price'])) if values['price'] else dict(
                state='not_applicable', value=None, reason='售价为0时利润率无定义；利润与成本仍可核对。')
            result = dict(requirement_id='REQ-033', operation_id='calculateProfit', data=dict(profit=money(profit),
                margin=margin, break_even_advertising=money(values['price'] - fixed), fee=money(fee), formula_version=rules['formula_version']))
            self.contracts.definition('intelligence.schemas.json', 'calculateProfitResult', result)
            return result

    def _basis(self, db, workspace, ref, record_id):
        value, _ = self.store.object(db, workspace, ref['id'], 'dataset', ref)
        record = next((r for r in value['records'] if r['record_id'] == record_id), None)
        if record is None:
            raise Failure(404, '商品规格记录不可访问。', 'not_found')
        return self._basis_from_record(db, workspace, value, record)

    def _basis_from_record(self, db, workspace, value, record):
        snapshot = value['snapshot']
        if snapshot['base_kind'] != 'product' or snapshot['created_for'] != 'analytics' or snapshot['state'] == 'quarantined':
            raise Failure(403, '当前数据版本不能作为本地商品试算依据。', 'policy_unconfirmed')
        fields = snapshot['fields']
        cells = {c['field_id']:c['cell'] for c in record['cells']}
        def field(label, required=False):
            keys = [f['id'] for f in fields if f['label'] == label]
            if len(keys) != 1:
                if required:
                    raise Failure(422, '商品字段缺失或不明确：' + label + '。')
                return None
            cell = cells[keys[0]]
            return cell['value'] if cell['state'] == 'known' else None
        price, currency = field('unit_price', True), field('currency', True)
        if not isinstance(price, str) or not re.fullmatch(r'(0|[1-9][0-9]*)(\.[0-9]{1,6})?', price) or len(price)>40:
            raise Failure(422, '该规格尚无可用的单件售价，请先核对来源。')
        if not isinstance(currency, str) or currency not in CURRENCIES:
            raise Failure(422, '该规格币种缺失或尚无本地分位口径。')
        if Decimal(price) != Decimal(price).quantize(Decimal(1).scaleb(-CURRENCIES[currency]), context=Context(prec=100)):
            raise Failure(422, '该规格售价超出币种分位，请先核对来源。')
        return dict(dataset_version=value['version'], record_id=record['record_id'], name=field('title') or record['record_id'],
            variant_title=field('variant_title'), sku=field('sku'), observed_price=dict(amount=price, currency=currency),
            store_id=field('store_id'), product_id=field('product_id'), variant_id=field('variant_id'),
            observed_at=next((v['observed_at'] for v in snapshot['provenance']['inputs'] if v['origin']=='vendor_test_api' and v['evidence_type']=='api_response'), None),
            inventory_quantity=None, inventory_note='本次利润试算不推断库存。', source_name=snapshot['name'],
            origin=self.store.origin(db, workspace, value['version']['id']))

    def products(self, db, workspace, identifier):
        value, _ = self.store.object(db, workspace, identifier, 'dataset')
        candidates = []
        for record in value['records']:
            try:
                candidates.append(dict(available=True, basis=self._basis_from_record(db, workspace, value, record), problem=None))
            except Failure as error:
                candidates.append(dict(available=False, basis=None, record_id=record['record_id'], problem=error.detail))
        return dict(dataset_version=value['version'], name=value['snapshot']['name'], items=candidates,
                    availability=self.service.availability(db, workspace, value['snapshot']))

    def save(self, db, actor, workspace, payload):
        if not isinstance(payload, dict) or set(payload) != {'name', 'basis', 'scenarios', 'costs_confirmed'}:
            raise Failure(422, '保存参数无效；请只提交本次输入及商品依据。')
        if not isinstance(payload['name'], str) or not payload['name'].strip() or len(payload['name'])>200 or payload['costs_confirmed'] is not True:
            raise Failure(422, '请填写方案名称并确认本次纳入的成本口径。')
        source = payload['basis']; basis = None
        if source is not None:
            if not isinstance(source, dict) or set(source) != {'dataset_version', 'record_id'} or not isinstance(source['record_id'], str):
                raise Failure(422, '商品依据结构无效。')
            self.contracts.definition('common.schema.json', 'VersionRef', source['dataset_version'])
            basis = self._basis(db, workspace, source['dataset_version'], source['record_id'])
        scenarios = payload['scenarios']
        if not isinstance(scenarios, list) or not 1 <= len(scenarios) <= 3:
            raise Failure(422, '一次保存1至3个明确定价情景。')
        computed, names = [], set()
        for item in scenarios:
            if not isinstance(item, dict) or set(item) != {'name', 'input'} or not isinstance(item['name'], str) or not item['name'].strip() or len(item['name'])>80 or item['name'].strip() in names:
                raise Failure(422, '定价情景名称需明确且不重复。')
            names.add(item['name'].strip())
            result = self.calculate(db, workspace, item['input'])
            if basis and item['input']['price']['currency'] != basis['observed_price']['currency']:
                raise Failure(422, '情景币种与所选商品依据不符，不能自动换汇。')
            computed.append(dict(name=item['name'].strip(), input=item['input'], result=result,
                price_is_scenario=basis is None or Decimal(item['input']['price']['amount']) != Decimal(basis['observed_price']['amount'])))
        shared = {k:v for k,v in computed[0]['input'].items() if k!='price'}
        if any({k:v for k,v in s['input'].items() if k!='price'}!=shared or s['input']['price']['currency']!=computed[0]['input']['price']['currency'] for s in computed):
            raise Failure(422, '定价比较须保持同币种、同成本与同口径。')
        rules = self.rules(db, workspace)
        refs = ([basis['dataset_version']] if basis else []) + [rules[k] for k in ['formula_version','rounding_rule_version','other_cost_policy_version']]
        body = dict(workspace_id=workspace, name=payload['name'].strip(), basis=basis, scenarios=computed,
            cost_assumptions='operator_entered_local_test', evaluation_only=True, business_confirmed=False,
            created_at=now(), created_by=actor, provenance=self.service.provenance(db, workspace, refs, rules['formula_version']))
        return self.store.put(db, workspace, 'profit_scenario', body)

    def read(self, db, workspace, identifier):
        value, _ = self.store.object(db, workspace, identifier, 'profit_scenario')
        if value['basis']:
            ref = value['basis']['dataset_version']
            source, _ = self.store.object(db, workspace, ref['id'], 'dataset', ref)
            value['availability'] = self.service.availability(db, workspace, source['snapshot'])
        else:
            value['availability'] = self.service.availability()
        return value
