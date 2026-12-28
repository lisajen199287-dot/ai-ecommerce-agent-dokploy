"""Bounded, compatible fixed inputs and unambiguous record origins."""
from decimal import Decimal
from fractions import Fraction
from .conditions import instant
from .store import Failure,digest

MAX_INPUT_BYTES=8*1024*1024


def target_mapping(definition):
    """Compare declared target meaning without requiring identical raw column names.

    Keep target order, labels, types, requiredness and identity keys. All other
    mapping properties still participate; only each source_field is omitted.
    """
    return dict(definition,fields=[{k:v for k,v in field.items() if k!='source_field'} for field in definition['fields']])


def value_signature(cell):
    value=cell['value']
    if cell['state']=='known':
        if cell['type']=='decimal':value=Fraction(Decimal(value))
        elif cell['type']=='timestamp':
            try:
                seconds,fraction=instant(value);value=Fraction(seconds)+Fraction(fraction)
            except ValueError:pass  # An unknown offset cannot be equated to UTC.
    return cell['state'],cell['type'],str(value)


def load(store,db,workspace,versions,already=()):
    unique={v['id'] for v in [*already,*versions]};size=0
    # Check serialized bytes before decoding a batch of large dataset bodies.
    for identifier in unique:
        row=db.execute("SELECT length(CAST(body AS BLOB)) FROM objects WHERE id=? AND workspace=? AND kind='dataset'",(identifier,workspace)).fetchone()
        if not row:raise Failure(404,'来源快照不可访问。','not_found')
        size+=row[0]
        if size>MAX_INPUT_BYTES:raise Failure(413,'标准化来源与参考快照合计超过8MiB，未截断。')
    return [store.object(db,workspace,ref['id'],'dataset',ref)[0] for ref in versions]


def validate(sources):
    if not 1<=len(sources)<=100:raise Failure(422,'标准化需要1至100个固定来源版本。')
    if len({s['version']['id'] for s in sources})!=len(sources):raise Failure(422,'不能重复选择同一来源版本。')
    first=sources[0]['snapshot']
    for source in sources:
        snapshot=source['snapshot']
        if snapshot['state']=='quarantined':raise Failure(403,'隔离数据不能直接用于标准化。','policy_unconfirmed')
        if snapshot['kind'] in ['tagged_consumer','profile','audience']:raise Failure(422,'标签、画像和圈选结果请在对应业务流程核对，不能重新当作原始资料标准化。')
        if any(snapshot[k]!=first[k] for k in ['kind','base_kind','fields']):raise Failure(422,'合并来源的资料类型和字段定义必须一致；未猜测类型或单位。')


def rows(sources):
    multiple=len(sources)>1
    for source in sources:
        for original in source['records']:
            identifier=digest([source['version'],original['record_id']]) if multiple else original['record_id']
            yield original,identifier,dict(source_version=source['version'],source_record_id=original['record_id'],source_position=original['source_position'])


def summaries(sources):
    return [{k:s['snapshot'][k] for k in ['name','state','input_count','accepted_count','rejected_count']}|dict(version=s['version']) for s in sources]
