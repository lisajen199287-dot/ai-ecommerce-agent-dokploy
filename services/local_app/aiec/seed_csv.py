"""Bounded seed identities and a complete logical-record validation ledger."""
import csv
import io

from .pipeline import MAX_BYTES, MAX_ROWS
from .store import Failure

ALGORITHM = 'utf8-csv-seed-identity-tuple-trim-v1'


def validate_bytes(content):
    if not isinstance(content, bytes) or len(content) > MAX_BYTES:
        raise Failure(413, '种子CSV最多1MiB，未截断文件。')
    try:
        text = content.decode('utf-8-sig')
    except UnicodeDecodeError:
        raise Failure(422, '种子CSV需要UTF-8编码。') from None
    if '\0' in text:
        raise Failure(422, '种子CSV不能含NUL。')
    return text


def parse(content, mapping, check):
    text = validate_bytes(content)
    reader = csv.reader(io.StringIO(text, newline=''), strict=True)
    try:
        headers = next(reader)
    except (StopIteration, csv.Error):
        raise Failure(422, '种子CSV缺少有效表头。') from None
    headers = [v.strip() for v in headers]
    if not 1 <= len(headers) <= 40 or any(not v or len(v) > 200 for v in headers) or len(set(headers)) != len(headers):
        raise Failure(422, '种子CSV需要1至40个非空且不重复的表头。')
    fields = {f['target']['id']: f['source_field'] for f in mapping['fields']}
    identity_fields = mapping['identity_fields']
    columns = [fields[k] for k in identity_fields]
    if any(name not in headers for name in columns):
        raise Failure(422, '身份映射引用了种子CSV中不存在的列。')
    positions = [headers.index(name) for name in columns]
    rows, identities, exclusions, seen = [], [], [], {}
    previous_line = reader.line_num
    try:
        for number, values in enumerate(reader, 1):
            check()
            if number > MAX_ROWS:
                raise Failure(413, f'种子CSV最多{MAX_ROWS}条数据记录，未截断或发布部分集合。')
            row = dict(number=number, line_start=previous_line + 1, line_end=reader.line_num,
                raw_identity=[], identity=None, disposition='rejected', reason='', duplicate_of=None)
            previous_line = reader.line_num
            if len(values) != len(headers):
                row['reason'] = 'column_count_mismatch'
            elif any(len(v) > 10000 for v in values):
                row['reason'] = 'cell_limit_exceeded'
            else:
                raw = [values[i] for i in positions]
                identity = [v.strip() for v in raw]
                row['raw_identity'] = raw
                if any(not v for v in identity):
                    row['reason'] = 'missing_identity'
                elif any(len(v) > 256 for v in identity) or any(any(ord(c) < 32 or ord(c) == 127 for c in v) for v in raw):
                    row['reason'] = 'invalid_identity'
                else:
                    key = tuple(identity)
                    row['identity'] = identity
                    if key in seen:
                        row.update(disposition='duplicate', reason='duplicate_identity', duplicate_of=seen[key])
                    else:
                        seen[key] = number
                        identities.append(identity)
                        exclusions.append(identity)
                        row.update(disposition='valid', reason='trimmed_identity' if raw != identity else 'identity_valid')
            rows.append(row)
    except csv.Error:
        raise Failure(422, f'种子CSV在物理行{reader.line_num}附近有引号或分隔错误，未发布部分集合。') from None
    return dict(algorithm=ALGORITHM, input_count=len(rows), valid=len(identities),
        duplicates=sum(r['disposition'] == 'duplicate' for r in rows),
        rejected=sum(r['disposition'] == 'rejected' for r in rows),
        identity_fields=identity_fields, identities=identities, exclusion_identities=exclusions, rows=rows)
