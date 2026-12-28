"""Operator-bound MySQL records; credentials and SQL never come from browser input."""
import csv
from datetime import date, datetime, time as datetime_time
from decimal import Decimal
import io
import json
import math
from pathlib import Path
import ssl
import time

from .json_records import protected_file, unique_object
from .store import Failure, digest, now

PROFILE = 'mysql_records_readonly'
MAX_BYTES = 1024 * 1024


def identifier(value):
    return isinstance(value, str) and 1 <= len(value) <= 64 and not any(ord(c) < 32 or ord(c) == 127 for c in value)


def quoted(value):
    if not identifier(value):
        raise Failure(422, 'MySQL表、库或字段标识无效。')
    return '`' + value.replace('`', '``') + '`'


def strings(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for key, item in value.items():
            yield str(key)
            yield from strings(item)
    elif isinstance(value, list):
        for item in value:
            yield from strings(item)


def profile(path):
    try:
        value = json.loads(protected_file(path, 65536), object_pairs_hook=unique_object)
        required = {'profile','name','host','port','database','table','order_by','user','password','ca_file',
                    'account','dataset_kind','fields','identity_fields','origin','evaluation_only'}
        if not isinstance(value, dict) or set(value) != required:
            raise ValueError('Profile fields')
        if value['profile'] != PROFILE or value['origin'] != 'fictional' or value['evaluation_only'] is not True:
            raise ValueError('Fictional local evaluation only')
        if value['host'] not in ['127.0.0.1', 'localhost'] or type(value['port']) is not int or not 1 <= value['port'] <= 65535:
            raise ValueError('Fixed loopback target')
        if not identifier(value['database']) or not identifier(value['table']):
            raise ValueError('Identifiers')
        if not isinstance(value['name'], str) or not 1 <= len(value['name'].strip()) <= 100:
            raise ValueError('Name')
        if not isinstance(value['user'], str) or not 1 <= len(value['user']) <= 32 or value['user'].lower() == 'root' or any(ord(c) < 33 for c in value['user']):
            raise ValueError('Non-root reader')
        password = value['password']
        if not isinstance(password, str) or not 16 <= len(password) <= 256 or any(ord(c) < 32 for c in password):
            raise ValueError('Password')
        fields = value['fields']
        if not isinstance(fields, list) or not 1 <= len(fields) <= 40:
            raise ValueError('Fields')
        names = [field['source_field'] for field in fields]
        if any(not identifier(name) for name in names) or len(set(names)) != len(names):
            raise ValueError('Fields')
        order = value['order_by']
        if not isinstance(order, list) or not 1 <= len(order) <= 40 or len(set(order)) != len(order) or any(name not in names for name in order):
            raise ValueError('Fixed order')
        ca = Path(value['ca_file'])
        if not ca.is_absolute():
            raise ValueError('CA path')
        certificate = protected_file(ca, 65536)
        public = {key: item for key, item in value.items() if key not in ['user','password','ca_file']}
        public['ca_sha256'] = digest(certificate)
        if any(password in item for item in strings(public)):
            raise ValueError('Credential echoed in public configuration')
        value['ca_pem'] = certificate.decode('ascii')
        return value, public
    except (OSError, ValueError, TypeError, KeyError, UnicodeError, OverflowError):
        raise Failure(503, 'MySQL来源配置或本机私有文件保护不可用，请管理员核对。', 'source_stale') from None


class Sql:
    def __call__(self, configuration, maximum, check):
        try:
            import pymysql
        except ImportError:
            raise Failure(503, 'MySQL读取依赖尚未安装，请管理员核对本地环境。', 'capability_unverified') from None
        connection = None
        started = time.monotonic()

        def guard():
            check()
            if time.monotonic() - started > 30:
                raise Failure(504, 'MySQL读取已超过本次时限，未保存部分内容。', 'source_stale')

        try:
            context = ssl.create_default_context(cadata=configuration['ca_pem'])
            context.verify_flags |= ssl.VERIFY_X509_STRICT
            guard()
            connection = pymysql.connect(host=configuration['host'], port=configuration['port'], user=configuration['user'],
                password=configuration['password'], database=configuration['database'], charset='utf8mb4', ssl=context,
                connect_timeout=5, read_timeout=5, write_timeout=5, local_infile=False, autocommit=False,
                cursorclass=pymysql.cursors.DictCursor)
            with connection.cursor() as cursor:
                def execute(query, parameters=None):
                    guard();cursor.execute(query, parameters);guard()
                execute('SET SESSION TRANSACTION ISOLATION LEVEL REPEATABLE READ')
                execute('SET SESSION TRANSACTION READ ONLY')
                execute('START TRANSACTION WITH CONSISTENT SNAPSHOT, READ ONLY')
                snapshot_at = now()
                execute('SELECT @@transaction_read_only AS readonly')
                if cursor.fetchone()['readonly'] != 1:
                    raise Failure(403, 'MySQL未建立只读事务，未读取资料。', 'forbidden')
                execute('SELECT ENGINE,TABLE_TYPE FROM information_schema.TABLES WHERE TABLE_SCHEMA=%s AND TABLE_NAME=%s',
                        (configuration['database'], configuration['table']))
                if cursor.fetchone() != dict(ENGINE='InnoDB', TABLE_TYPE='BASE TABLE'):
                    raise Failure(422, '当前MySQL来源需要已登记的InnoDB基础表，以保存一致性快照。')
                execute("SHOW SESSION STATUS LIKE 'Ssl_cipher'")
                cipher = cursor.fetchone()['Value']
                if not cipher:
                    raise Failure(403, 'MySQL未核验加密连接，未读取资料。', 'forbidden')
                names = [field['source_field'] for field in configuration['fields']]
                table = quoted(configuration['database']) + '.' + quoted(configuration['table'])
                order = ','.join(quoted(name) for name in configuration['order_by'])
                lengths = ['COALESCE(OCTET_LENGTH(' + quoted(name) + '),0)' for name in names]
                cell_length = lengths[0] if len(lengths) == 1 else 'GREATEST(' + ','.join(lengths) + ')'
                suffix = ' FROM ' + table + ' ORDER BY ' + order + ' LIMIT ' + str(maximum + 1)
                preflight = ('SELECT /*+ MAX_EXECUTION_TIME(5000) */ COUNT(*) AS n, COALESCE(SUM(raw_bytes),0) AS raw_bytes, '
                    'COALESCE(MAX(cell_bytes),0) AS cell_bytes FROM (SELECT ' + '+'.join(lengths) + ' AS raw_bytes,' +
                    cell_length + ' AS cell_bytes' + suffix + ') AS limited')
                execute(preflight);sizes = {key: int(value) for key, value in cursor.fetchone().items()}
                if sizes['n'] > maximum or sizes['raw_bytes'] > MAX_BYTES or sizes['cell_bytes'] > 40000:
                    raise Failure(413, 'MySQL来源超过行数或字节上限，未截断或保存部分记录。')
                execute('SELECT /*+ MAX_EXECUTION_TIME(5000) */ ' + ','.join(quoted(name) for name in names) + suffix)
                columns = [dict(name=column[0], type_code=column[1], precision=column[4], scale=column[5]) for column in cursor.description]
                rows = list(cursor.fetchall());guard()
                if len(rows) != sizes['n']:
                    raise Failure(409, 'MySQL记录数与事务预检不一致，未发布数据。', 'source_stale')
                return rows, dict(server_version=connection.get_server_info(), tls_cipher=cipher,
                    ca_sha256=digest(configuration['ca_pem'].encode('ascii')), snapshot_started_at=snapshot_at,
                    completed_at=now(), readonly_transaction=True, isolation='REPEATABLE READ',
                    preflight=sizes, columns=columns, selected_table=configuration['database']+'.'+configuration['table'])
        except Failure:
            raise
        except pymysql.MySQLError as error:
            code = error.args[0] if error.args else None
            if code in [1044,1045,1142,1143,1227]:
                raise Failure(403, 'MySQL拒绝当前凭据或表读取权限，请管理员核对。', 'forbidden') from None
            if code in [1054,1146]:
                raise Failure(422, 'MySQL表或字段与已登记来源不一致，未保存部分记录。') from None
            raise Failure(502, 'MySQL连接、TLS核验或读取未完成，原任务与历史资料保留。', 'source_stale') from None
        except (OSError, ValueError, KeyError, TypeError):
            raise Failure(502, 'MySQL加密连接或响应不符合已登记来源，未保存部分记录。', 'source_stale') from None
        finally:
            if connection:
                connection.close()


def scalar(value):
    if value is None:
        return None
    if isinstance(value, bool):
        return 'true' if value else 'false'
    if isinstance(value, (str, int, date, datetime, datetime_time)):
        result = str(value)
    elif isinstance(value, Decimal) and value.is_finite():
        result = str(value)
    elif isinstance(value, float) and math.isfinite(value):
        result = str(value)
    else:
        raise Failure(422, 'MySQL来源包含未支持的二进制、非有限值或复杂字段。')
    if '\0' in result or len(result) > 10000:
        raise Failure(422, 'MySQL字段包含空字节或超过10000字符，未保存部分记录。')
    try:
        result.encode('utf-8')
    except UnicodeError:
        raise Failure(422, 'MySQL字段不是有效Unicode文字。') from None
    return result


class MysqlRecordsReader:
    def __init__(self, transport=None):
        self.transport = transport or Sql()

    def read(self, path, maximum, check, expected_public):
        if type(maximum) is not int or not 1 <= maximum <= 500:
            raise Failure(422, 'MySQL记录上限需为1至500。')
        configuration, public = profile(path)
        if public != expected_public:
            raise Failure(409, 'MySQL来源定义已改变，请重新核对登记版本。', 'version_conflict')
        check()
        password = configuration['password']
        try:
            rows, receipt = self.transport(configuration, maximum, check)
        finally:
            configuration.clear()
        check()
        names = [field['source_field'] for field in public['fields']]
        if not isinstance(rows, list) or len(rows) > maximum or receipt.get('readonly_transaction') is not True:
            raise Failure(502, 'MySQL记录或只读回执不符，未保存数据。', 'source_stale')
        output = io.StringIO(newline='');writer = csv.writer(output, lineterminator='\n');writer.writerow(names)
        records = []
        for row in rows:
            check()
            if not isinstance(row, dict) or set(row) != set(names):
                raise Failure(422, 'MySQL记录字段与已登记字段不一致。')
            value = {name: scalar(row[name]) for name in names}
            if any(password in item for item in strings(value)):
                raise Failure(502, 'MySQL返回了认证资料，未保存该响应或数据。', 'source_stale')
            records.append(value);writer.writerow(['' if value[name] is None else value[name] for name in names])
            if output.tell() > MAX_BYTES:
                raise Failure(413, 'MySQL派生记录超过1MB，未保存截断内容。')
        content = output.getvalue().encode('utf-8')
        raw = dict(records=records, receipt=receipt)
        if any(password in item for item in strings(receipt)):
            raise Failure(502, 'MySQL返回了认证资料，未保存该响应或数据。', 'source_stale')
        if len(content) > MAX_BYTES or len(json.dumps(raw, ensure_ascii=False).encode('utf-8')) > 2 * MAX_BYTES:
            raise Failure(413, 'MySQL响应超过界限，未保存数据。')
        return dict(raw=raw, csv=content, observed_at=receipt.get('completed_at') or now())
