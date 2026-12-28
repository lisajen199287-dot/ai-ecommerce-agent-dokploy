"""Gateway or local copywriting. Only quoted, traceable product facts enter the catalog."""
import functools
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import threading

from . import model_gateway as gateway
from .guided_copy_infer import EXTRACT, WRITE
from .copy_review import findings
from .copy_review_library import ReviewLibrary
from .store import Failure, digest, encode, now, uid
from .text_codec import grounded_points

ROOT = Path(__file__).resolve().parents[3]
RUNNER = Path(__file__).with_name('guided_copy_infer.py')
MODEL_SHA = '061b54daade076b5d3362dac252678d17da8c68f07560be70818cace6590cb1a'
MODEL = dict(name='Qwen3-1.7B-Q8_0', sha256=MODEL_SHA, prompt_sha256=digest(RUNNER.read_bytes()))
FIELDS = {'功能':'function', '材质':'material', '适用人群':'audience', '使用场景':'scenario', '规格':'other'}
STYLES = ['促销吼叫', '场景种草', '理性说明']
LOCK = threading.Lock()


@functools.lru_cache(maxsize=1)
def model_sha(file, size, modified):
    with file.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def model_definition():
    if gateway.configured():
        return dict(name=gateway.TEXT_MODEL, sha256=digest(gateway.TEXT_MODEL), prompt_sha256=digest(EXTRACT))
    return MODEL


def infer(operation, data):
    keys = {'extract':['商品名称', *FIELDS], 'write':STYLES, 'creative':['title','text']}[operation]
    instruction = {'extract':EXTRACT, 'write':WRITE, 'creative':gateway.AD}[operation]
    if gateway.configured():
        return gateway.text_fields(instruction, data, keys, 0.05 if operation == 'extract' else 0.5)
    folder = ROOT / '.scratch' / 'ai-copy'
    model = Path(os.environ.get('AIEC_COPY_MODEL', folder / 'qwen3.gguf'))
    python = os.environ.get('AIEC_COPY_PYTHON') or (
        str(folder / 'venv/bin/python') if (folder / 'venv/bin/python').is_file() else sys.executable)
    if not model.is_file() or not Path(python).is_file():
        raise Failure(503, '这台服务器尚未配置文案模型，请联系管理员。', 'capability_unverified')
    if not LOCK.acquire(timeout=10):
        raise Failure(503, '模型正在处理其他商品，请稍后重试。')
    try:
        stat = model.stat()
        if model_sha(model, stat.st_size, stat.st_mtime_ns) != MODEL_SHA:
            raise Failure(503, '文案模型文件不完整或版本不匹配，请重新配置。')
        process = subprocess.run([python, '-I', str(RUNNER), str(model)], timeout=90,
            input=encode(dict(operation=operation, data=data, keys=keys, instruction=instruction)).encode(),
            capture_output=True, check=True)
        response = json.loads(process.stdout)
        if response.get('error') == 'too_long':
            raise Failure(422, '商品详情过长，请精简后再生成。')
        values = response['result']
        if not isinstance(values, dict) or set(values) != set(keys) or any(
                not isinstance(v, str) or len(v) > 2000 or '\0' in v for v in values.values()):
            raise ValueError()
        return {k: values[k].strip() for k in keys}
    except subprocess.TimeoutExpired:
        raise Failure(504, '生成超时，请缩短商品详情后重试。') from None
    except (OSError, subprocess.CalledProcessError, KeyError, TypeError, ValueError):
        raise Failure(502, '文案模型未返回完整内容，请重试或检查模型配置。') from None
    finally:
        LOCK.release()


def text_product(selling, db, w, text, title):
    store = selling.store
    anchor = digest(['copy-details', text])
    existing = db.execute('SELECT id FROM product_heads WHERE workspace=? AND anchor=?', (w,anchor)).fetchone()
    if existing:
        return selling.read(db, w, existing[0])['product']
    artifact = selling.artifact(db, w, text.encode(), 'text/plain', origin='unverified_upload')
    identifier = uid()
    value = dict(product_id=identifier, title=title, identity={'details': anchor},
        source_version=artifact['version'], source_record_id=artifact['version']['id'],
        source_selection=dict(kind='details_text'), details_artifact=artifact, source_url=None,
        selling_points_version=None, selling_points=[], created_at=now(), evaluation_only=True)
    product = store.put(db, w, 'canonical_product', value, origin='unverified_upload')
    head = dict(product_id=identifier, latest_version=product['version'], revision=1)
    db.execute('INSERT INTO product_heads VALUES(?,?,?,?)', (w, identifier, anchor, encode(head)))
    return product


def save_points(selling, db, w, product, text, extracted):
    store = selling.store
    if product['selling_points_version']:
        return product
    # Discard paraphrases, unsupported statements and missing values, never invent a fallback.
    quotes = [dict(category=kind, quote=extracted[k]) for k,kind in FIELDS.items()
              if extracted[k] and extracted[k] in text]
    if not quotes:
        raise Failure(422, '没有找到明确卖点，请补充商品功能、材质或适用人群后重试。')
    artifact = product['details_artifact']
    definition = model_definition()
    row = db.execute("SELECT body FROM objects WHERE workspace=? AND kind='text_model' "
                     "AND json_extract(body,'$.definition.sha256')=? AND json_extract(body,'$.definition.prompt_sha256')=? LIMIT 1",
                     (w, definition['sha256'], definition['prompt_sha256'])).fetchone()
    model = json.loads(row[0]) if row else store.put(db, w, 'text_model',
        dict(definition=definition, created_at=now(), evaluation_only=True))
    provenance = selling.service.provenance(db, w, [product['version'], model['version'], artifact['version']])
    provenance['model_version'] = model['version']
    source = provenance['inputs'][-1]
    points = grounded_points(encode(quotes), text, source)
    for point in points:
        selling.contracts.definition('common.schema.json','SellingPoint',point)
    origin = store.origin(db, w, product['version']['id'])
    response = selling.artifact(db, w, encode(extracted).encode(), 'application/json',
                                [artifact['version'], model['version']], origin)
    result = store.put(db, w, 'selling_points', dict(input_product_version=product['version'],
        model_version=model['version'], details_artifact=artifact, selling_points=points,
        raw_response=response, provenance=provenance, created_at=now(), evaluation_only=True), origin=origin)
    body = {k:v for k,v in product.items() if k != 'version'}
    body.update(selling_points=points, selling_points_version=result['version'], created_at=now())
    updated = store.put(db, w, 'canonical_product', body, origin=origin, revision=product['version']['revision']+1)
    head = selling.head(db, w, product['product_id'])
    if head['latest_version'] != product['version']:
        raise Failure(409, '商品资料已更新，请重新选择商品。')
    head.update(latest_version=updated['version'], revision=head['revision']+1)
    db.execute('UPDATE product_heads SET body=? WHERE workspace=? AND id=?', (encode(head), w, product['product_id']))
    return updated


def summary(product):
    return dict(id=product['product_id'], title=product['title'], version=product['version'],
                points=[dict(category=p['category'], claim=p['claim']) for p in product['selling_points']])


# Supplement the application's built-in and workspace dictionaries with common wording risks.
EXTRA = [('全网最低', '请核对比价范围和时间。'), ('全网第一', '请核对排名范围和依据。'),
         ('顶级', '请改用具体的商品特点。'), ('史上最强', '请避免无法核实的比较。'),
         ('零风险', '请避免绝对承诺。'), ('不掉温', '保温时长不能说明温度完全不变，请使用原文中的保温时长。'),
         ('小时不凉', '请使用商品资料中的保温时长和条件。'), ('不降温', '请核对是否有依据承诺温度不变。'),
         ('百分百有效', '请避免绝对效果承诺。'), ('绝不', '请核实能否作出无条件承诺。'), ('100%有效', '请避免绝对效果承诺。'),
         ('绝对有效', '请避免绝对效果承诺。'), ('永久有效', '请核实有效期和适用条件。')]


def review(selling, db, w, texts):
    library = ReviewLibrary(selling.store, selling.contracts)
    setup = library.setup(db, w)
    builtin = setup['builtin']['library']['entries']
    selected = setup['dictionary']['definition']['definition']['entries']
    entries = builtin + [e for e in selected if e not in builtin]
    entries += [dict(term=term, reason=reason, level='caution', language='*', case_sensitive=False)
                for term,reason in EXTRA if all(e['term'] != term for e in entries)]
    def scan(text):
        result = []
        for issue in findings(dict(language='zh-CN', headline='', body=text), dict(entries=entries), {}):
            entry = entries[int(issue['code'].split('_')[-1])-1]
            pos = issue['evidence'][0]['position']
            result.append(dict(term=entry['term'], start=pos['start'], end=pos['end'],
                               reason=('建议改成能核实的商品功能或规格。' if entry['term'] in ('最佳','国家级','最高级')
                                       else entry['reason'].split('依据：')[0].strip('。'))))
        return result
    return [scan(t) for t in texts]
