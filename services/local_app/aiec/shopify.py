"""The authorized development-store product read. No caller-supplied queries or secrets."""
import ast
import csv
import io
import json
import os
import re
import stat
import urllib.error
import urllib.parse
import urllib.request
from decimal import Decimal, InvalidOperation
from pathlib import Path

from .store import Failure, now

PROFILE = 'shopify_products_readonly'
DOMAIN = 'aiec-kaixin-dev-20261029.myshopify.com'
CLIENT_ID = 'a0c4c88f278229b58beb3538499374ed'
SHOP_ID = 'gid://shopify/Shop/108834095185'
API_PATH = '/admin/api/2026-10/graphql.json'
FIELDS = ['store_id', 'product_id', 'variant_id', 'title', 'variant_title', 'sku',
          'unit_price', 'currency', 'inventory_quantity', 'status', 'updated_at']
VARIANTS = 'nodes { id title sku price compareAtPrice selectedOptions { name value } } pageInfo { hasNextPage endCursor }'
PRODUCTS = 'query Products($after:String) { shop { id name currencyCode } products(first:50,after:$after) { nodes { id title status updatedAt variants(first:100) { ' + VARIANTS + ' } } pageInfo { hasNextPage endCursor } } }'
MORE_VARIANTS = 'query Variants($id:ID!,$after:String) { shop { id name currencyCode } product(id:$id) { id variants(first:100,after:$after) { ' + VARIANTS + ' } } }'
MAX_BODY = 2 * 1024 * 1024


def credentials(path):
    path = Path(path)
    try:
        if path.is_symlink() or path.parent.is_symlink():
            raise ValueError()
        parent = path.parent.stat()
        descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(descriptor, 'r', encoding='utf-8') as stream:
            status = os.fstat(stream.fileno())
            if not stat.S_ISREG(status.st_mode) or stat.S_IMODE(status.st_mode) != 0o600 or stat.S_IMODE(parent.st_mode) != 0o700:
                raise ValueError()
            if status.st_uid != os.getuid() or parent.st_uid != os.getuid() or status.st_size > 4096:
                raise ValueError()
            data = {}
            for line in stream.read().splitlines():
                key, value = line.split('=', 1)
                if key in data:
                    raise ValueError()
                data[key] = ast.literal_eval(value)
        if set(data) != {'SHOPIFY_SHOP_DOMAIN', 'SHOPIFY_CLIENT_ID', 'SHOPIFY_CLIENT_SECRET'}:
            raise ValueError()
        if data['SHOPIFY_SHOP_DOMAIN'] != DOMAIN or data['SHOPIFY_CLIENT_ID'] != CLIENT_ID:
            raise ValueError()
        if not isinstance(data['SHOPIFY_CLIENT_SECRET'], str) or not re.fullmatch(r'[A-Za-z0-9_-]{16,256}', data['SHOPIFY_CLIENT_SECRET']):
            raise ValueError()
        return data
    except (OSError, ValueError, SyntaxError, TypeError):
        raise Failure(503, '店铺授权资料不可用；请管理员核对本机凭据及访问保护。', 'source_stale') from None


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


class Http:
    def __call__(self, path, content, headers):
        # Neither a URL nor the host can be supplied by the browser or API response.
        if path not in ['/admin/oauth/access_token', API_PATH]:
            raise Failure(403, '读取地址超出已批准范围。', 'forbidden')
        request = urllib.request.Request('https://' + DOMAIN + path, data=content, headers=headers, method='POST')
        try:
            with urllib.request.build_opener(NoRedirect()).open(request, timeout=12) as response:
                raw = response.read(MAX_BODY + 1)
                if len(raw) > MAX_BODY:
                    raise Failure(413, '渠道响应超过本地读取上限；未保存截断结果。')
                return json.loads(raw), {'status': response.status,
                    'api_version': response.headers.get('X-Shopify-API-Version'),
                    'request_id': response.headers.get('X-Request-ID'), 'response_bytes': len(raw)}
        except Failure:
            raise
        except urllib.error.HTTPError as error:
            if error.code in [401, 403]:
                raise Failure(403, '渠道拒绝当前凭据或读取范围，请重新核对店铺授权。', 'forbidden') from None
            if error.code == 429:
                raise Failure(429, '渠道暂时限流；当前任务保留，可稍后重试。', 'source_stale') from None
            raise Failure(502, '渠道读取未成功；未跟随重定向或保存不完整数据。', 'source_stale') from None
        except (OSError, ValueError, TypeError):
            raise Failure(502, '暂时无法读取渠道响应，当前输入和历史数据已保留。', 'source_stale') from None


def identifier(value, kind):
    match = re.fullmatch('gid://shopify/' + kind + r'/(\d+)', value) if isinstance(value, str) else None
    if not match:
        raise Failure(502, '渠道标识结构不符；未猜测或转换身份值。', 'source_stale')
    return match[1]


def text(value):
    if not isinstance(value, str) or len(value) > 10000 or '\0' in value:
        raise Failure(502, '渠道字段类型或长度不符。', 'source_stale')
    return value


def amount(value):
    try:
        text(value)
        number = Decimal(value)
        if not number.is_finite() or number < 0:
            raise ValueError()
        return value
    except (InvalidOperation, ValueError, TypeError):
        raise Failure(502, '渠道价格不是有效的非负十进制文本。', 'source_stale') from None


class ShopifyReader:
    def __init__(self, transport=None):
        self.transport = transport or Http()

    def read(self, credential_path, maximum, check):
        if not 1 <= maximum <= 500:
            raise Failure(422, '本地店铺读取支持1至500条规格；超过上限不会截断入库。')
        secret = credentials(credential_path)
        check()
        auth, auth_receipt = self.transport('/admin/oauth/access_token', urllib.parse.urlencode(dict(
            grant_type='client_credentials', client_id=CLIENT_ID,
            client_secret=secret['SHOPIFY_CLIENT_SECRET'])).encode(), {'Content-Type': 'application/x-www-form-urlencoded'})
        secret.clear()
        if auth_receipt.get('status') != 200:
            raise Failure(502, '渠道令牌请求未成功。', 'source_stale')
        if (not isinstance(auth, dict) or auth.get('scope') != 'read_products'
                or not isinstance(auth.get('access_token'), str) or not auth.get('access_token')
                or type(auth.get('expires_in')) is not int or not 0 < auth['expires_in'] <= 86400):
            raise Failure(403, '令牌读取范围与已批准的read_products不一致，已停止。', 'forbidden')
        token = auth.pop('access_token')
        requests, pages, observed, raw_bytes = [], [], now(), 0

        def query(document, variables):
            nonlocal raw_bytes
            check()
            if len(requests) >= 19:
                raise Failure(413, '本轮已达渠道请求上限，未发布部分数据。')
            value, receipt = self.transport(API_PATH, json.dumps(dict(query=document, variables=variables)).encode(),
                {'Content-Type': 'application/json', 'X-Shopify-Access-Token': token})
            check()
            if receipt.get('status') != 200 or receipt.get('api_version') != '2026-10':
                raise Failure(502, '渠道响应状态或API版本不符，未发布结果。', 'source_stale')
            if not isinstance(value, dict) or value.get('errors') or not isinstance(value.get('data'), dict):
                raise Failure(502, '渠道返回读取错误或不完整结构。', 'source_stale')
            raw_bytes += receipt.get('response_bytes', len(json.dumps(value, ensure_ascii=False).encode()))
            if raw_bytes > MAX_BODY:
                raise Failure(413, '本轮原始响应累计超过2MB；未发布部分数据。')
            pages.append(value); requests.append(receipt)
            return value['data']

        def nodes(page, limit):
            if not isinstance(page, dict) or not isinstance(page.get('nodes'), list) or len(page['nodes']) > limit:
                raise Failure(502, '渠道分页结构不符。', 'source_stale')
            return page['nodes']

        def after(page, seen):
            info = page.get('pageInfo', {})
            if info.get('hasNextPage') is False:
                return None
            cursor = info.get('endCursor')
            if info.get('hasNextPage') is not True or not isinstance(cursor, str) or not cursor or cursor in seen:
                raise Failure(502, '渠道分页断点缺失或重复，已停止。', 'source_stale')
            seen.add(cursor)
            return cursor

        rows, product_ids, variant_ids, cursors, cursor, shop = [], set(), set(), set(), None, None
        try:
            while True:
                data = query(PRODUCTS, dict(after=cursor))
                current_shop = data.get('shop', {})
                if not isinstance(current_shop, dict) or not isinstance(current_shop.get('currencyCode'), str):
                    raise Failure(502, '渠道店铺信息不完整。', 'source_stale')
                if current_shop.get('id') != SHOP_ID or not re.fullmatch('[A-Z]{3}', current_shop.get('currencyCode', '')):
                    raise Failure(403, '接口返回的店铺与已批准开发店不一致。', 'forbidden')
                text(current_shop.get('name'))
                if shop is not None and shop != current_shop:
                    raise Failure(409, '读取期间店铺资料已变化，请重新读取。', 'source_stale')
                shop = current_shop
                page = data.get('products')
                for product in nodes(page, 50):
                    pid = identifier(product.get('id'), 'Product')
                    if pid in product_ids:
                        raise Failure(502, '商品分页重复；未合并猜测结果。', 'source_stale')
                    product_ids.add(pid)
                    vpage, vcursors = product.get('variants'), set()
                    while True:
                        for variant in nodes(vpage, 100):
                            check(); vid = identifier(variant.get('id'), 'ProductVariant')
                            if vid in variant_ids:
                                raise Failure(502, '规格标识重复；未发布结果。', 'source_stale')
                            variant_ids.add(vid)
                            rows.append([identifier(SHOP_ID, 'Shop'), pid, vid, text(product.get('title')),
                                text(variant.get('title')), text(variant.get('sku') or ''), amount(variant.get('price')),
                                shop['currencyCode'], '', text(product.get('status')), text(product.get('updatedAt'))])
                            if len(rows) > maximum:
                                raise Failure(413, '规格数量超过本轮限额，未截断保存。')
                        more = after(vpage, vcursors)
                        if more is None:
                            break
                        response = query(MORE_VARIANTS, dict(id=product['id'], after=more))
                        if response.get('shop') != shop:
                            raise Failure(409, '规格分页期间店铺币种或资料变化，请重新读取。', 'source_stale')
                        part = response.get('product')
                        if not isinstance(part, dict) or part.get('id') != product['id']:
                            raise Failure(502, '规格分页返回了不同商品。', 'source_stale')
                        vpage = part.get('variants')
                cursor = after(page, cursors)
                if cursor is None:
                    break
            buf = io.StringIO(newline=''); writer = csv.writer(buf, lineterminator='\n')
            writer.writerow(FIELDS); writer.writerows(rows)
            content = buf.getvalue().encode()
            if len(content) > 1024 * 1024:
                raise Failure(413, '规格导出超过本地1MB上限，未截断保存。')
            return dict(csv=content, raw=dict(observed_at=observed, shop=shop, pages=pages, requests=requests,
                product_count=len(product_ids), variant_count=len(rows), complete=True, granted_scopes=['read_products'],
                token_expires_in=auth.get('expires_in'), environment='development'), observed_at=observed,
                row_count=len(rows), product_count=len(product_ids))
        finally:
            token = None
