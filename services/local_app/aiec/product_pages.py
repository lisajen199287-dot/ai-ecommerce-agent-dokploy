"""Bounded, non-executing Product JSON-LD capture with pinned HTTPS destinations."""
from html.parser import HTMLParser
import http.client
import ipaddress
import json
from pathlib import Path
import socket
import ssl
import time
from urllib.parse import urlsplit

from .json_records import protected_file, unique_object
from .store import Failure, digest, now
from .text_codec import text_content

MAX_BODY = 2 * 1024 * 1024
METHOD = 'schema-product-jsonld-v1'


def url_parts(url):
    from .https_capture import url_parts as validate
    return validate(url)


def fixture_profile(path):
    if path is None:
        return None
    try:
        value = json.loads(protected_file(path, 65536), object_pairs_hook=unique_object)
        if (set(value) != {'profile', 'urls', 'ca_file'} or value['profile'] != 'product-page-fixture-v1'
                or not isinstance(value['urls'], list) or not 1 <= len(value['urls']) <= 20
                or len(set(value['urls'])) != len(value['urls'])):
            raise ValueError()
        for url in value['urls']:
            p = url_parts(url)
            if p.hostname not in ['localhost', '127.0.0.1']:
                raise ValueError()
        ca = Path(value['ca_file'])
        if not ca.is_absolute():
            raise ValueError()
        pem = protected_file(ca, 65536).decode('ascii')
        return dict(urls=value['urls'], ca_pem=pem)
    except (OSError, ValueError, TypeError, KeyError, UnicodeError, Failure):
        raise Failure(503, '本机虚构商品页面配置或私有文件保护不可用。', 'source_stale') from None


class JsonLd(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=False)
        self.scripts, self.current = [], None

    def handle_starttag(self, tag, attrs):
        if tag == 'script':
            values = [v for k, v in attrs if k == 'type']
            if len(values) == 1 and values[0].split(';')[0].strip().lower() == 'application/ld+json':
                if len(self.scripts) >= 32:
                    raise Failure(413, '商品页面结构化资料超过32段，未截断保存。')
                self.current = []

    def handle_data(self, data):
        if self.current is not None:
            self.current.append(data)

    def handle_endtag(self, tag):
        if tag == 'script' and self.current is not None:
            self.scripts.append(''.join(self.current));self.current = None


def product_node(body):
    try:
        parser = JsonLd();parser.feed(body.decode('utf-8-sig'));parser.close()
        if parser.current is not None:
            raise ValueError('Unclosed JSON-LD')
        products, visited = [], 0

        def walk(node, pointer, context=False, depth=0):
            nonlocal visited
            visited += 1
            if visited > 1000 or depth > 10:
                raise Failure(413, '商品页面结构层次或条目超过本机上限。')
            if isinstance(node, list):
                for i, item in enumerate(node):walk(item, pointer+'/'+str(i), context, depth+1)
            elif isinstance(node, dict):
                ctx = node.get('@context')
                if ctx is not None:
                    # No remote contexts, scripts, @id links or JSON-LD aliases are executed/resolved.
                    context = ctx in ['https://schema.org', 'https://schema.org/', 'http://schema.org', 'http://schema.org/']
                types = node.get('@type', [])
                types = [types] if isinstance(types, str) else types
                if isinstance(types, list) and any(t in ['https://schema.org/Product', 'http://schema.org/Product'] or context and t == 'Product' for t in types):
                    products.append((pointer, node))
                if '@graph' in node:walk(node['@graph'], pointer+'/@graph', context, depth+1)

        def reject(_):raise ValueError('Non-finite number')
        for i, script in enumerate(parser.scripts):
            data = json.loads(script, object_pairs_hook=unique_object, parse_int=str, parse_float=str, parse_constant=reject)
            walk(data, '/scripts/'+str(i))
        if len(products) != 1:
            raise Failure(422, '页面需包含唯一、明确的Product结构化商品；未选择或混合多个商品。')
        pointer, product = products[0]

        return pointer, product
    except Failure:
        raise
    except (ValueError, KeyError, TypeError, UnicodeError, RecursionError):
        raise Failure(422, '商品页面不是完整UTF8 JSON-LD，或名称/详情/属性无法明确读取；未保存部分商品。') from None


def parse_product(body):
    try:
        pointer, product = product_node(body)
        def text(value):
            if not isinstance(value, str) or not value.strip() or '\0' in value:
                raise ValueError('Expected explicit text')
            value.encode('utf-8')
            return value

        name, description = text(product['name']), text(product['description'])
        if len(name) > 500:
            raise ValueError('Title limit')
        fields = dict(name=name, description=description)
        for key in ['material', 'color', 'size', 'category', 'sku', 'gtin', 'gtin13', 'mpn']:
            if key in product:fields[key] = text(product[key])
        for key, sub in [('brand', 'name'), ('audience', 'audienceType')]:
            if key in product:
                value = product[key]
                fields[key] = text(value[sub] if isinstance(value, dict) else value)
        extra = product.get('additionalProperty', [])
        if isinstance(extra, dict):extra = [extra]
        if not isinstance(extra, list) or len(extra) > 40:
            raise ValueError('Property limit')
        for i, entry in enumerate(extra):
            if not isinstance(entry, dict):raise ValueError('Property value')
            fields['additionalProperty/'+str(i)] = text(entry['name'])+': '+text(entry['value'])
        details = '\n'.join(key+': '+value for key, value in fields.items())
        text_content(details.encode('utf-8'))
        return dict(title=name, details=details, fields=fields, pointer=pointer, method=METHOD)
    except Failure:
        raise
    except (ValueError, KeyError, TypeError, UnicodeError, RecursionError):
        raise Failure(422, '商品页面不是完整UTF8 JSON-LD，或名称/详情/属性无法明确读取；未保存部分商品。') from None


class PageReader:
    def __init__(self, profile_path=None):
        self.profile_path = profile_path
        self.fixture = fixture_profile(profile_path)

    def configuration(self):
        current = fixture_profile(self.profile_path)
        if current != self.fixture:
            raise Failure(409, '商品页面本机测试定义已变化，请管理员重新登记。', 'version_conflict')
        return current

    def read(self, url, check):
        captured = self.capture(url, check)
        return dict(captured, **parse_product(captured['raw']))

    def capture(self, url, check):
        from .https_capture import capture_https
        return capture_https(url,check,self.configuration,media_type='text/html',method=METHOD,label='商品页面',maximum_bytes=MAX_BODY)
