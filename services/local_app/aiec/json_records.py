"""Bounded JSON-record reader for operator-registered fictional HTTPS sources."""
import csv
import io
import json
import os
from pathlib import Path
import re
import ssl
import stat
import time
import urllib.error
import urllib.parse
import urllib.request

from .store import Failure, digest, now

PROFILE = 'json_records_readonly'
MAX_BODY = 2 * 1024 * 1024


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('Duplicate JSON key')
        result[key] = value
    return result


def protected_file(path, maximum):
    path = Path(path)
    if path.is_symlink() or path.parent.is_symlink():
        raise ValueError('Symlink')
    parent = path.parent.stat()
    descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(descriptor, 'rb') as stream:
        status = os.fstat(stream.fileno())
        if (not stat.S_ISREG(status.st_mode) or stat.S_IMODE(status.st_mode) != 0o600
                or stat.S_IMODE(parent.st_mode) != 0o700 or status.st_uid != os.getuid()
                or parent.st_uid != os.getuid() or status.st_size > maximum):
            raise ValueError('File protection')
        content = stream.read(maximum + 1)
        if len(content) > maximum:
            raise ValueError('File grew beyond bound')
        return content


def profile(path):
    try:
        value = json.loads(protected_file(path, 65536), object_pairs_hook=unique_object)
        required = {'profile', 'name', 'base_url', 'resource_path', 'authentication', 'account',
                    'dataset_kind', 'selector', 'fields', 'identity_fields', 'origin', 'evaluation_only'}
        if not isinstance(value, dict) or not required <= value.keys() or value.keys() - required - {'bearer_token', 'ca_file'}:
            raise ValueError('Profile fields')
        if value['profile'] != PROFILE or value['origin'] != 'fictional' or value['evaluation_only'] is not True:
            raise ValueError('Only explicitly fictional evaluation data')
        parsed = urllib.parse.urlsplit(value['base_url'])
        if (parsed.scheme != 'https' or not parsed.hostname or parsed.username is not None or parsed.password is not None
                or parsed.path not in ['', '/'] or parsed.query or parsed.fragment or len(value['base_url']) > 2000
                or not value['base_url'].isascii() or any(ord(c) < 33 or ord(c) == 127 for c in value['base_url'])):
            raise ValueError('HTTPS origin required')
        parsed.port
        resource = value['resource_path']
        if (not isinstance(resource, str) or not resource.startswith('/') or resource.startswith('//')
                or '#' in resource or len(resource) > 1000 or not resource.isascii() or any(ord(c) < 33 or ord(c) == 127 for c in resource)
                or urllib.parse.urlsplit(resource).scheme or '\\' in resource):
            raise ValueError('Resource path')
        if not isinstance(value['name'], str) or not 1 <= len(value['name'].strip()) <= 100:
            raise ValueError('Name')
        selector = value['selector']
        if selector is not None and (not isinstance(selector, str) or not 1 <= len(selector) <= 200):
            raise ValueError('Top-level selector')
        if value['authentication'] not in ['none', 'credential_binding']:
            raise ValueError('Authentication')
        token = value.get('bearer_token')
        if value['authentication'] == 'credential_binding':
            if not isinstance(token, str) or not 16 <= len(token) <= 4096 or not re.fullmatch(r'[A-Za-z0-9._~+/-]{16,4096}=*', token):
                raise ValueError('Bearer token')
        elif token is not None:
            raise ValueError('Unexpected token')
        public = {k: v for k, v in value.items() if k not in ['bearer_token', 'ca_file']}
        if value.get('ca_file'):
            ca = Path(value['ca_file'])
            if not ca.is_absolute():
                raise ValueError('CA path')
            public['ca_sha256'] = digest(protected_file(ca, 65536))
        return value, public
    except (OSError, ValueError, TypeError, KeyError, UnicodeError, OverflowError):
        raise Failure(503, 'API来源配置或本机访问保护不可用，请管理员核对。', 'source_stale') from None


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


class Http:
    def __call__(self, configuration, check):
        headers = {'Accept': 'application/json', 'Accept-Encoding': 'identity'}
        if configuration['authentication'] == 'credential_binding':
            headers['Authorization'] = 'Bearer ' + configuration['bearer_token']
        request = urllib.request.Request(configuration['base_url'].rstrip('/') + configuration['resource_path'], headers=headers, method='GET')
        started = time.monotonic()
        try:
            context = ssl.create_default_context(cafile=configuration.get('ca_file'))
            opener = urllib.request.build_opener(NoRedirect(), urllib.request.HTTPSHandler(context=context))
            with opener.open(request, timeout=12) as response:
                if response.status != 200 or response.headers.get_content_type() != 'application/json' or response.headers.get('Content-Encoding', 'identity') != 'identity':
                    raise Failure(502, 'API状态、内容类型或编码不符合当前记录来源。', 'source_stale')
                chunks, size = [], 0
                while True:
                    check()
                    if time.monotonic() - started > 12:
                        raise Failure(502, 'API响应读取超时，未保存部分内容。', 'source_stale')
                    chunk = response.read1(min(65536, MAX_BODY + 1 - size))
                    if not chunk:
                        break
                    chunks.append(chunk);size += len(chunk)
                    if size > MAX_BODY:
                        raise Failure(413, 'API响应超过2MB，未保存截断内容。')
                body = b''.join(chunks)
                return body, dict(status=200, response_bytes=len(body), content_type='application/json')
        except Failure:
            raise
        except urllib.error.HTTPError as error:
            error.close()
            if error.code in [401, 403]:
                raise Failure(403, 'API拒绝当前读取凭据，请管理员核对。', 'forbidden') from None
            if error.code == 429:
                raise Failure(429, 'API暂时限流，原任务和历史资料保留。', 'source_stale') from None
            raise Failure(502, 'API读取未成功；未跟随重定向。', 'source_stale') from None
        except (OSError, ValueError):
            raise Failure(502, '暂时无法读取API，原任务和历史资料保留。', 'source_stale') from None


class JsonRecordsReader:
    def __init__(self, transport=None):
        self.transport = transport or Http()

    def read(self, path, maximum, check, expected_public):
        if type(maximum) is not int or not 1 <= maximum <= 500:
            raise Failure(422, 'API记录限额需为1至500，超限不截断。')
        configuration, public = profile(path)
        if public != expected_public:
            raise Failure(409, '管理员API来源定义已改变，请重新核对登记版本。', 'version_conflict')
        check()
        body, receipt = self.transport(configuration, check)
        token = configuration.pop('bearer_token', None)
        check()
        if not isinstance(body, bytes) or len(body) > MAX_BODY or receipt.get('status') != 200 or receipt.get('response_bytes') != len(body):
            raise Failure(502, 'API响应回执或长度不符，未保存数据。', 'source_stale')
        try:
            text = body.decode('utf-8')
            def reject_constant(_):
                raise ValueError('Non-finite JSON')
            data = json.loads(text, object_pairs_hook=unique_object, parse_int=str, parse_float=str, parse_constant=reject_constant)
            if token and token in json.dumps(data, ensure_ascii=False):
                raise Failure(502, 'API返回了认证资料，未保存该响应或数据。', 'source_stale')
            if public['selector'] is not None and (not isinstance(data, dict) or set(data) != {public['selector']}):
                raise ValueError('Expected a single-array envelope, no ignored pagination metadata')
            rows = data[public['selector']] if public['selector'] is not None else data
            if not isinstance(rows, list):
                raise ValueError('Expected record array')
        except (UnicodeError, ValueError, TypeError, KeyError, RecursionError):
            raise Failure(502, 'API不是约定的完整UTF-8 JSON记录数组。', 'source_stale') from None
        if len(rows) > maximum:
            raise Failure(413, 'API记录数超过本次上限，未截断或保存部分记录。')
        names = [field['source_field'] for field in public['fields']]
        output = io.StringIO(newline='')
        writer = csv.writer(output, lineterminator='\n');writer.writerow(names)
        for row in rows:
            check()
            if not isinstance(row, dict) or set(row) != set(names):
                raise Failure(422, 'API记录字段与已登记字段不一致，未保存部分记录。')
            values = []
            for name in names:
                value = row[name]
                if value is None:
                    value = ''
                elif type(value) is bool:
                    value = 'true' if value else 'false'
                if not isinstance(value, str) or '\0' in value or len(value) > 10000:
                    raise Failure(422, 'API字段须为有界标量，嵌套值需另行定义映射。')
                try:
                    value.encode('utf-8')
                except UnicodeError:
                    raise Failure(422, 'API字段含无效Unicode，未保存部分记录。') from None
                values.append(value)
            writer.writerow(values)
        content = output.getvalue().encode()
        if len(content) > 1024 * 1024:
            raise Failure(413, 'API派生记录超过1MB，未保存部分记录。')
        return dict(raw=dict(body_utf8=text, response_sha256=digest(body), receipt=receipt), csv=content, observed_at=now())
