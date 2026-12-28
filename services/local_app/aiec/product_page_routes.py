"""Collect page outside SQLite writes, then recheck authority and publish atomically."""
import json
from urllib.parse import urlsplit

from fastapi import Request
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool

from .product_pages import PageReader
from .store import Failure, digest, encode, now


def register_product_page_routes(app, http, selling, profile_path=None):
    store, contracts = http.store, http.contracts
    reader = PageReader(profile_path)

    def publish(db, workspace, payload, captured):
        anchor = digest(['product-page-url', payload['url']])
        row = db.execute('SELECT id FROM product_heads WHERE workspace=? AND anchor=?', (workspace, anchor)).fetchone()
        old = selling.read(db, workspace, row[0]) if row else None
        if old and old['product'].get('page_receipt', {}).get('response_sha256') == captured['receipt']['response_sha256']:
            return old
        expected = payload['expected_version']
        if old and expected != old['head']['latest_version'] or not old and expected is not None:
            raise Failure(409, '链接商品已有不同内容；请载入当前商品版本后再重新采集。', 'version_conflict')
        source = selling.artifact(db, workspace, captured['raw'], 'application/octet-stream', origin=captured['origin'])
        authority = selling.authority(db, workspace)
        observation = dict(evidence_type='web_observation', external=dict(platform='http', account_id=urlsplit(payload['url']).hostname,
            resource_type='product_page', external_id=payload['url'] if len(payload['url'])<=512 else 'url-sha256:'+digest(payload['url'])), observed_at=captured['receipt']['observed_at'],
            retention='approved_persistent', policy_ref=authority)
        # PolicyAccess returns the active authority reference; retain it with the HTTP observation.
        db.execute('INSERT INTO source_observations VALUES(?,?)', (source['version']['id'], encode(observation)))
        details = selling.artifact(db, workspace, captured['details'].encode('utf-8'), 'text/plain', [source['version']], captured['origin'])
        db.execute('INSERT INTO source_observations VALUES(?,?)', (details['version']['id'], encode(observation)))
        identity = dict(source_url=payload['url'])
        if 'sku' in captured['fields']:identity['sku'] = captured['fields']['sku']
        value = dict(product_id=old['product']['product_id'] if old else None, title=captured['title'], identity=identity,
            source_version=source['version'], source_record_id=captured['pointer'], source_selection=dict(kind='product_page', method=captured['method']),
            details_artifact=details, source_url=payload['url'], page_receipt=captured['receipt'], page_fields=captured['fields'],
            selling_points_version=None, selling_points=[], created_at=now(), evaluation_only=True)
        product = store.put(db, workspace, 'canonical_product', value, origin=captured['origin'],
            revision=old['product']['version']['revision']+1 if old else 1)
        if old:
            head = dict(product_id=value['product_id'], latest_version=product['version'], revision=old['head']['revision']+1)
            db.execute('UPDATE product_heads SET body=? WHERE workspace=? AND id=?', (encode(head), workspace, value['product_id']))
        else:
            product['product_id'] = product['version']['id']
            product['version']['sha256'] = digest({k:v for k,v in product.items() if k != 'version'})
            db.execute('UPDATE objects SET body=? WHERE id=?', (encode(product), product['version']['id']))
            head = dict(product_id=product['product_id'], latest_version=product['version'], revision=1)
            db.execute('INSERT INTO product_heads VALUES(?,?,?,?)', (workspace, product['product_id'], anchor, encode(head)))
        return dict(product=product, head=head)

    @app.post('/local/workspaces/{workspace}/selling-points/url-products')
    async def collect_product(workspace: str, request: Request):
        http.query(request, [])
        payload = await http.json_body(request)
        contracts.definition('local-text.schema.json', 'ProductUrlInput', payload)
        operation, key = 'localProductFromUrl', request.headers.get('Idempotency-Key')
        if not key or len(key) > 200:raise Failure(422, '需要不超过200字符的Idempotency-Key。')
        token = http.token(request)

        def precheck(db, actor):
            selling.authority(db, workspace)
            if not payload['confirmed_public_or_fictional']:
                raise Failure(403, '需核对链接为允许本机保存的公开或虚构商品资料。', 'policy_unconfirmed')
            cached = db.execute('SELECT fingerprint,reply FROM commands WHERE workspace=? AND actor=? AND operation=? AND key=?',
                (workspace, actor, operation, key)).fetchone()
            if cached:
                if cached['fingerprint'] != digest(payload):raise Failure(409, '同一请求标识的商品链接输入不同。', 'version_conflict')
                selling.product(db, workspace, json.loads(cached['reply'])['product']['version'])

        def authorize():
            with store.connection() as db:
                actor = store.actor(db, token);store.authorize(db, actor, workspace);precheck(db, actor)

        with store.connection() as db:
            actor = http.access(db, request, workspace);precheck(db, actor)
            cached = db.execute('SELECT 1 FROM commands WHERE workspace=? AND actor=? AND operation=? AND key=?', (workspace, actor, operation, key)).fetchone()
        if cached:
            status, result = store.command(token, workspace, operation, key, payload, None, precheck)
        else:
            captured = await run_in_threadpool(reader.read, payload['url'], authorize)
            status, result = store.command(token, workspace, operation, key, payload,
                lambda db, actor:(200, publish(db, workspace, payload, captured)), precheck)
        return JSONResponse(http.envelope(workspace, result), status)

    return reader, publish
