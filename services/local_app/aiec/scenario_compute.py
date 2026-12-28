"""Explicit scenario gates over fixed observations; no inferred demand or ad grant."""
from collections import defaultdict
from datetime import date, datetime, timezone
from fractions import Fraction
from zoneinfo import ZoneInfo

from .conditions import combine, evaluate, instant
from .store import Failure, digest, encode

METHOD = 'observed-scenario-gates-v1'
ZONES = ('UTC', 'Asia/Shanghai', 'America/New_York')
MAX_ROWS = 500
MAX_BYTES = 8 * 1024 * 1024
EPOCH = date(1970, 1, 1).toordinal() * 86400


def moment(value):
    seconds, fraction = instant(value)
    return Fraction(seconds) + Fraction(fraction)


def identity(values, size):
    if len(values) != size or any(not isinstance(v, str) or not v.strip() or len(v.strip()) > 256
            or any(ord(c) < 32 or ord(c) == 127 for c in v) for v in values):
        return None
    return tuple(v.strip() for v in values)


def gate(value, reason):
    return dict(value=value, reason=reason)


def temporal(event, source, rule, observed):
    try:
        at = moment(event['occurred_at'])
        if at > moment(source['as_of']) or at > observed:
            return gate(None, 'event_time_unknown_or_future'), None
        start, end = moment(rule['start']), moment(rule['end'])
        local = datetime.fromtimestamp(int(at) - EPOCH, timezone.utc).astimezone(ZoneInfo(rule['timezone']))
    except (ValueError, TypeError, OverflowError):
        return gate(None, 'invalid_event_time'), None
    display = local.isoformat()
    if not start <= at < end:
        return gate(False, 'outside_absolute_window'), display
    if observed - at > rule['maximum_event_age_seconds']:
        return gate(False, 'event_expired'), display
    weekday = (local.weekday() + 1) % 7
    minute = local.hour * 60 + local.minute
    if rule['daily_start'] is not None:
        clock = lambda s: int(s[:2]) * 60 + int(s[3:])
        a, b = clock(rule['daily_start']), clock(rule['daily_end'])
        in_window = a <= minute < b if a < b else minute >= a or minute < b
        if a > b and minute < b:
            weekday = (weekday - 1) % 7
        if not in_window:
            return gate(False, 'outside_local_clock'), display
    return gate(weekday in rule['weekdays'], 'local_window_start_weekday'), display


def profile_gate(record, rules, fields, quality, rule, observed):
    if record is None:
        return gate(None, 'profile_not_observed'), []
    try:
        at = moment(profile_time(quality))
        if at > observed or observed - at > rule['maximum_profile_age_seconds']:
            return gate(None, 'profile_future_or_expired'), []
    except (ValueError, TypeError, KeyError):
        return gate(None, 'profile_as_of_unknown'), []
    if rules is None:
        return gate(True, 'observed_profile_no_attribute_filter'), []
    cells = {v['field_id']: v['cell'] for v in record['cells']}
    groups = []
    for group in rules['groups']:
        conditions = []
        for condition in group['conditions']:
            cell = cells.get(condition['field'], dict(type=fields[condition['field']]['type'],
                state='unknown', value=None, reason='field_not_observed'))
            value, reason = evaluate(condition, cell)
            conditions.append(dict(condition=condition, observed=cell, value=value, reason=reason))
        groups.append(dict(combine=group['combine'], conditions=conditions,
            value=combine([v['value'] for v in conditions], group['combine'])))
    return gate(combine([v['value'] for v in groups], rules['combine']), 'fixed_profile_conditions'), groups


# Guided scenarios use an observed event, member facts and an explicit delivery window.
# These hypotheses are deterministic, separate from the optional text model.
TRIGGERS = {'cart': 'cart_abandoned', 'browse': 'repeat_view', 'rain': 'rain_commute'}
STOP_EVENTS = {'paid', 'removed_cart', 'opt_out'}


def clock_at(value):
    return datetime.fromtimestamp(float(value - EPOCH), timezone.utc).isoformat()


def suppressions(events, observed, keys):
    latest = {}
    for variants in events.values():
        for source, event in variants:
            kind = event['context']
            if kind not in STOP_EVENTS:
                continue
            who = identity(event['consumer_identity'], len(keys))
            try:
                at = moment(event['occurred_at'])
                if not who or at > min(observed, moment(source['as_of'])):
                    continue
            except (ValueError, TypeError):
                continue
            key = (who, None if kind == 'opt_out' else event['product_id'])
            if key not in latest or latest[key][0] < at:
                latest[key] = (at, kind)
    return latest


def scene_insight(rule, event, record, fields, observed, gates, stops, ident, quality):
    scene = rule['scene']
    place = (event.get('place') or '').strip()
    if scene['place']:
        match = None if not place else place.casefold() == scene['place'].strip().casefold()
        gates['place'] = gate(match, 'event_place')
    tags = []
    if record:
        for item in record['cells']:
            column = fields.get(item['field_id'], {})
            if (item['field_id'].startswith('tag:') and column.get('sensitivity') == 'ordinary'
                    and item['cell']['state'] == 'known' and item['cell']['value'] is True):
                tags.append(column['label'])
    info = dict(tags=tags[:8], is_fact=False, need=None, scheduled_at=None, expires_at=None,
                basis='scene_rules', profile_time=profile_time(quality))
    if gates['time']['value'] is not True:
        return info
    at = moment(event['occurred_at'])
    due = at + scene['delay_seconds']
    send = max(due, observed)
    info.update(scheduled_at=clock_at(send), expires_at=clock_at(min(
        at + rule['maximum_event_age_seconds'], moment(rule['end']))))
    # Check the intended send time as well as the triggering event. Do not roll a
    # night-time reminder over to an unrelated shopping period the next day.
    send_event = dict(event, occurred_at=info['scheduled_at'])
    gate_time, _ = temporal(send_event, {'as_of': info['scheduled_at']}, rule, moment(info['scheduled_at']))
    gates['send_time'] = gate(gate_time['value'], 'delivery_window')
    if (ident, None) in stops:
        gates['interest'] = gate(False, 'opt_out')
    elif (stop := stops.get((ident, event['product_id']))) and stop[0] >= at:
        gates['interest'] = gate(False, stop[1])
    else:
        gates['interest'] = gate(True, 'no_later_stop_observed')
    if any(g['value'] is not True for g in gates.values()):
        return info
    kind = scene['kind']
    age_minutes = int((observed - at) // 60)
    if kind == 'cart':
        need = ('可能在确认到手价和配送时间' if age_minutes < 60 else '可能仍在犹豫，适合提醒购物车中保留的商品')
    elif kind == 'browse':
        need = '可能在比较规格和使用体验，适合提供选购建议'
    elif kind == 'rain':
        need = '可能需要通勤防雨用品，适合介绍便携性和使用场合'
    else:
        need = scene['need']
    info.update(need=need, age_minutes=age_minutes)
    return info


def profile_time(quality):
    # A member-only snapshot has no behaviour window. The independent event
    # supplies the behaviour time, processed_at measures snapshot age only.
    return (quality.get('processed_at') if quality.get('algorithm') == 'member-profile-v1'
            else quality.get('behavior_data_as_of'))



def calculate(context, check=lambda: None):
    rule = context['rule']['definition']
    observed = moment(context['observed_at'])
    keys = context['identity_fields']
    people = defaultdict(list)
    for record in context['profile']['records']:
        cells = {v['field_id']: v['cell'] for v in record['cells']}
        values = [cells.get(k, {}).get('value') if cells.get(k, {}).get('state') == 'known' else None for k in keys]
        ident = identity(values, len(keys))
        if ident is not None:
            people[ident].append(record)
    fields = {v['id']: v for v in context['profile']['snapshot']['fields']}
    events = defaultdict(list)
    for source in context['events']:
        for event in source['events']:
            events[(source['consumer_namespace'], source['stream_id'], event['event_id'])].append((source, event))
    if sum(len(v) for v in events.values()) > MAX_ROWS:
        raise Failure(422, '场景事件合计最多500条，未截取前缀。')
    stops = suppressions(events, observed, keys) if rule.get("scene") else {}
    rows, ignored, used_bytes = [], 0, 0
    for group_key, variants in sorted(events.items()):
        check()
        unique = {}
        for source, event in variants:
            unique.setdefault(encode(event), (source, event))
        ignored += len(variants) - len(unique)
        source, event = next(iter(unique.values()))
        if len(unique)==1:
            source=dict(source,as_of=min((v[0]['as_of'] for v in variants),key=moment))
        ident = identity(event['consumer_identity'], len(keys))
        profiles = people.get(ident, [])
        signatures = {encode(sorted((v['field_id'], v['cell']['type'], v['cell']['state'], v['cell']['value'])
            for v in p['cells'])) for p in profiles}
        invalid = len(unique) != 1 or not event['event_id'].strip() or ident is None or len(signatures) > 1
        record = profiles[0] if profiles and len(signatures) == 1 else None
        time_gate, local = temporal(event, source, rule, observed)
        space = True if not rule['countries'] else None if event['country'] is None else event['country'] in rule['countries']
        condition = None if event['context'] is None or not event['context'].strip() else event['context'] in rule['contexts']
        product = True if not rule['product_ids'] else None if event['product_id'] is None or not event['product_id'].strip() else event['product_id'] in rule['product_ids']
        person, detail = profile_gate(record, rule['profile_rules'], fields, context['quality'], rule, observed)
        gates = dict(time=time_gate, space=gate(space, 'event_country_only'),
            context=gate(combine([condition, product], 'and'), 'event_context_and_product'), profile=person)
        insight = scene_insight(rule, event, record, fields, observed, gates, stops, ident, context['quality']) if rule.get('scene') else None
        truth = combine([v['value'] for v in gates.values()], 'and')
        disposition = 'invalid' if invalid else 'matched' if truth is True else 'excluded' if truth is False else 'unknown'
        event_key = digest([context['rule']['scenario_id'], rule['channel'], context['receiver_id'], *group_key])
        row = dict(event_key=event_key, event_id=event['event_id'], stream_id=source['stream_id'],
            event_source_versions=[v[0]['version'] for v in variants], identity=list(ident) if ident else None,
            raw_identity=event['consumer_identity'], event=event, event_variants=[v[1] for v in unique.values()] if len(unique) > 1 else [],
            profile_record_ids=[v['record_id'] for v in profiles], conflicting_profile=len(signatures) > 1,
            local_time=local, gates=gates, profile_conditions=detail, disposition=disposition,
            advertising_eligibility='unverified', reason='conflicting_or_invalid_identity' if invalid else 'fixed_observed_conditions')
        if insight:
            row['insight'] = insight
        used_bytes += len(encode(row).encode())
        if used_bytes > MAX_BYTES - 131072:
            raise Failure(413, '完整场景账本超过8MiB，未发布部分结果。')
        rows.append(row)
    def order(row):
        try: at = moment(row['event']['occurred_at'])
        except (ValueError, TypeError): at = Fraction(10**20)
        return at, row['event_key']
    selected = set()
    history = context.get('history', [])
    for row in sorted(rows, key=order):
        if row['disposition'] != 'matched':
            continue
        previous = [v for v in history if v['event_key'] == row['event_key'] and v['state'] != 'cancelled']
        if previous:
            state = previous[-1]['state']
            row.update(disposition={'acknowledged': 'already_received', 'unknown': 'receipt_unknown',
                'failed': 'prior_failed', 'not_received': 'prior_failed'}.get(state, 'queued'), reason='existing_fixed_delivery')
            continue
        related = [v for v in history if v['identity'] == row['identity'] and v['scenario_id'] == context['rule']['scenario_id']
            and v['target'] == context['receiver_id'] and v['consumer_namespace'] == context['consumer_namespace']]
        if rule.get('scene') and any(v['state'] == 'queued' for v in related):
            row.update(disposition='queued', reason='one_pending_per_member')
            continue
        if any(v['state'] in ['sending', 'unknown'] for v in related):
            row.update(disposition='receipt_unknown', reason='consumer_has_unknown_delivery')
            continue
        if any(v['state'] == 'acknowledged' and (moment(v['acknowledged_at']) > observed
                or observed - moment(v['acknowledged_at']) < rule['cooldown_seconds']) for v in related):
            row.update(disposition='cooldown', reason='elapsed_since_local_ack_observation')
            continue
        ident = tuple(row['identity'])
        if ident in selected:
            row.update(disposition='batch_duplicate', reason='earliest_matching_event_per_consumer')
        else:
            selected.add(ident)
    return dict(method=METHOD, observed_at=context['observed_at'], rows=rows,
        input_count=sum(len(v) for v in events.values()), duplicate_events=ignored,
        matched_count=sum(v['disposition'] == 'matched' for v in rows),
        consumer_namespace=context['consumer_namespace'], identity_fields=keys,
        inference='scene_rules' if rule.get('scene') else 'explicit_conditions_only',
        demand_prediction='scene_rule_hypothesis' if rule.get('scene') else 'unverified',
        business_effectiveness='unknown', advertising_eligibility='unverified')
