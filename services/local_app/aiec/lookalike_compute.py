"""Fixed mixed-feature similarity, exact ranking and a full candidate ledger."""
from collections import defaultdict
from decimal import Decimal,localcontext
from fractions import Fraction
import re

from .conditions import instant
from .store import Failure,encode

METHOD='weighted-mixed-feature-nearest-seed-v1'
MAX_ROWS=500
MAX_BYTES=8*1024*1024
NUMBER=re.compile(r'-?(?:0|[1-9][0-9]*)(?:\.[0-9]+)?\Z')


def decimal_fraction(value):
    if not isinstance(value,str) or len(value)>256 or not NUMBER.fullmatch(value):
        raise ValueError('需要有界的有限十进制文字。')
    return Fraction(Decimal(value))


def timestamp_fraction(value):
    if not isinstance(value,str) or len(value)>256:raise ValueError('时刻需要有界RFC3339文字。')
    seconds,fraction=instant(value)
    return Fraction(seconds)+Fraction(fraction)


def decimal_text(value):
    if value is None:return None
    with localcontext() as context:
        context.prec=40
        return format((Decimal(value.numerator)/Decimal(value.denominator)).quantize(Decimal('0.000000000001')),'f')


def score_value(value):
    return None if value is None else dict(decimal=decimal_text(value),numerator=str(value.numerator),denominator=str(value.denominator))


def identities(records,keys):
    groups=defaultdict(list);rejected=[]
    for record in records:
        cells={c['field_id']:c['cell'] for c in record['cells']}
        raw=[cells.get(k,{}).get('value') if cells.get(k,{}).get('state')=='known' else None for k in keys]
        if any(not isinstance(v,str) or not v.strip() or len(v.strip())>256 or any(ord(c)<32 or ord(c)==127 for c in v) for v in raw):
            rejected.append(dict(identity=None,raw_identity=raw,record_ids=[record['record_id']],reason='invalid_identity'));continue
        key=tuple(v.strip() for v in raw)
        normalized={k:dict(v,value=key[keys.index(k)]) if k in keys else v for k,v in cells.items()}
        groups[key].append(dict(cells=cells,signature=encode(normalized),record_id=record['record_id'],raw_identity=raw))
    result={};duplicates=0
    for key,rows in sorted(groups.items()):
        if len({r['signature'] for r in rows})!=1:
            rejected.append(dict(identity=list(key),raw_identities=[r['raw_identity'] for r in rows],record_ids=[r['record_id'] for r in rows],reason='conflicting_identity'));continue
        result[key]=dict(cells=rows[0]['cells'],record_ids=[r['record_id'] for r in rows],raw_identities=[r['raw_identity'] for r in rows]);duplicates+=len(rows)-1
    return result,rejected,duplicates


def component(feature,left,right):
    kind=feature['type']
    if not left or not right or left.get('state')!='known' or right.get('state')!='known':return None,'unknown_feature'
    if left.get('type')!=kind or right.get('type')!=kind:return None,'incompatible_feature_type'
    a,b=left['value'],right['value']
    try:
        if kind in ['integer','decimal','timestamp']:
            parse=timestamp_fraction if kind=='timestamp' else decimal_fraction
            low,high=parse(feature['range_min']),parse(feature['range_max'])
            if high<=low:raise ValueError('参考范围须递增。')
            return max(Fraction(0),1-abs(parse(a)-parse(b))/(high-low)),'normalized_absolute_difference'
        if kind=='text':
            if not isinstance(a,str) or not isinstance(b,str) or max(len(a),len(b))>10000:raise ValueError('非有界文字。')
            return Fraction(a==b),'exact_category'
        if kind=='boolean':
            if not isinstance(a,bool) or not isinstance(b,bool):raise ValueError('非布尔值。')
            return Fraction(a==b),'exact_boolean'
        if kind=='string_list':
            if any(not isinstance(v,list) or len(v)>1000 or any(not isinstance(i,str) or len(i)>1000 for i in v) for v in [a,b]):raise ValueError('非有界文字集合。')
            a,b=set(a),set(b);union=a|b
            return (Fraction(len(a&b),len(union)),'set_jaccard') if union else (None,'no_set_members')
    except (ValueError,TypeError,ArithmeticError):return None,'invalid_feature_value'
    return None,'unsupported_feature_type'


def pair(features,left,right):
    total=known=weighted=Fraction(0);evidence=[]
    for f in features:
        weight=decimal_fraction(f['weight']);total+=weight
        a,b=left.get(f['field_id']),right.get(f['field_id']);similarity,reason=component(f,a,b)
        if similarity is not None:known+=weight;weighted+=weight*similarity
        evidence.append(dict(field_id=f['field_id'],label=f['label'],type=f['type'],weight=f['weight'],
            seed_value=a,candidate_value=b,range_min=f['range_min'],range_max=f['range_max'],similarity=score_value(similarity),reason=reason))
    return weighted/known if known else None,known/total,evidence


def calculate(context,check):
    seed=context['seed'];features=context['feature']['features'];algorithm=context['algorithm']
    seed_records=context['seed_source']['records'];candidate_records=context['candidate_source']['records'];keys=seed['identity_fields']
    if max(len(seed_records),len(candidate_records),len(seed['identities']))>MAX_ROWS:raise Failure(413,'本机相似扩展最多500条种子/候选画像和500个种子标识，整次未截断。')
    seeds,seed_rejected,seed_duplicates=identities(seed_records,keys)
    candidates,candidate_rejected,candidate_duplicates=identities(candidate_records,keys)
    all_seed_ids={tuple(v) for v in seed['exclusion_identities']};wanted={tuple(v) for v in seed['identities']};usable={};missing=[]
    for who in sorted(wanted):
        check()
        row=seeds.get(who)
        if row is None:missing.append(dict(identity=list(who),reason='seed_profile_missing_or_conflicting'));continue
        # A seed with no observed comparable feature cannot anchor a similarity claim.
        _,coverage,_=pair(features,row['cells'],row['cells'])
        if coverage==0:missing.append(dict(identity=list(who),reason='seed_features_unavailable'));continue
        usable[who]=row
    threshold=decimal_fraction(algorithm['minimum_similarity']);minimum=decimal_fraction(algorithm['minimum_coverage'])
    rows=[];ranked=[];comparisons=0;ledger_bytes=0
    def append_row(row):
        nonlocal ledger_bytes
        ledger_bytes+=len(encode(row).encode())
        if ledger_bytes>MAX_BYTES:raise Failure(413,'逐特征相似依据超过本机8MiB，整次未发布扩展包。')
        rows.append(row)
    for who,candidate in sorted(candidates.items()):
        check();row=dict(identity=list(who),raw_identities=candidate['raw_identities'],record_ids=candidate['record_ids'],
            is_seed=who in all_seed_ids,disposition='',reason='',closest_seed=None,similarity=None,feature_coverage=None,features=[],rank=None)
        if context['exclude_seed'] and who in all_seed_ids:
            row.update(disposition='excluded_seed',reason='all_valid_uploaded_seed_identities_excluded');append_row(row);continue
        choices=[];diagnostic=None
        for number,(seed_id,reference) in enumerate(sorted(usable.items())):
            if number%64==0:check()
            similarity,coverage,evidence=pair(features,reference['cells'],candidate['cells']);comparisons+=1
            if diagnostic is None or (coverage,similarity if similarity is not None else -1)>(diagnostic[1],diagnostic[0] if diagnostic[0] is not None else -1):diagnostic=(similarity,coverage,seed_id,evidence)
            if similarity is not None and coverage>=minimum:choices.append((similarity,seed_id,coverage,evidence))
        if not choices:
            row.update(disposition='unknown',reason='no_usable_seed' if not usable else 'insufficient_comparable_feature_coverage')
            if diagnostic:
                similarity,coverage,seed_id,evidence=diagnostic;row.update(closest_seed=list(seed_id),similarity=score_value(similarity),feature_coverage=score_value(coverage),features=evidence)
        else:
            similarity,seed_id,coverage,evidence=sorted(choices,key=lambda v:(-v[0],v[1]))[0]
            row.update(closest_seed=list(seed_id),similarity=score_value(similarity),feature_coverage=score_value(coverage),features=evidence)
            if similarity<threshold:row.update(disposition='below_threshold',reason='similarity_below_fixed_threshold')
            else:row.update(disposition='rank_limit',reason='outside_requested_top_k');ranked.append((similarity,who,row))
        append_row(row)
    selected=[]
    for rank,(_,who,row) in enumerate(sorted(ranked,key=lambda v:(-v[0],v[1])),1):
        row['rank']=rank
        if rank<=context['maximum_count']:
            row.update(disposition='selected',reason='meets_fixed_similarity_and_feature_coverage');selected.append(dict(identity=list(who),is_seed=row['is_seed'],similarity=row['similarity'],closest_seed=row['closest_seed'],feature_coverage=row['feature_coverage'],rank=rank,advertising_eligibility='unverified'))
    result=dict(method=METHOD,input_versions=context['refs'],consumer_namespace=seed['consumer_namespace'],identity_fields=keys,
        candidate_input_count=len(candidate_records),candidate_identities=len(candidates),seed_input_count=len(wanted),usable_seed_count=len(usable),
        usable_seed_identities=[list(who) for who in sorted(usable)],missing_seeds=missing,seed_profile_rejections=seed_rejected,
        seed_profile_duplicates=seed_duplicates,candidate_rejections=candidate_rejected,candidate_duplicates=candidate_duplicates,
        comparisons=comparisons,excluded_seed_count=sum(r['disposition']=='excluded_seed' for r in rows),unknown_count=sum(r['disposition']=='unknown' for r in rows),
        below_threshold_count=sum(r['disposition']=='below_threshold' for r in rows),above_threshold_count=len(ranked),selected_count=len(selected),selected=selected,rows=rows,
        maximum_count=context['maximum_count'],exclude_seed=context['exclude_seed'],minimum_similarity=algorithm['minimum_similarity'],minimum_coverage=algorithm['minimum_coverage'],
        evaluation_only=True,advertising_eligibility='unverified',business_effectiveness='unverified')
    if len(encode(result).encode())>MAX_BYTES:raise Failure(413,'逐特征相似依据超过本机8MiB，整次未发布扩展包。')
    return result
