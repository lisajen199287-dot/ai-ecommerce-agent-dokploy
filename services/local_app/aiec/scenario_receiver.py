"""Owned loopback test receiver with durable idempotency; never an ad network."""
import argparse
import hmac
import json
import os
from pathlib import Path
import re
import secrets
import sqlite3
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit
import uuid

import httpx

from .store import Failure, digest, encode, now, uid

PROTOCOL = 'aiec-owned-local-receiver-v1'
HEX = re.compile(r'[0-9a-f]{64}\Z')
MAX_BODY = 65536


def load_profile(path):
    if path is None:
        return None
    path = Path(path)
    info = path.stat()
    if not path.is_file() or info.st_uid != os.getuid() or info.st_mode & 0o077 or info.st_size > 4096:
        raise Failure(503, '本地接收器配置须由当前运行用户持有并限制为0600。', 'capability_unverified')
    try:
        value = json.loads(path.read_text())
        assert set(value) == {'protocol', 'receiver_id', 'base_url', 'token'}
        assert value['protocol'] == PROTOCOL
        uuid.UUID(value['receiver_id'])
        parsed = urlsplit(value['base_url'])
        assert parsed.scheme == 'http' and parsed.hostname == '127.0.0.1' and 1024 <= parsed.port <= 65535
        assert not parsed.path and not parsed.query and not parsed.fragment and not parsed.username and not parsed.password
        assert re.fullmatch(r'[A-Za-z0-9_-]{32,100}', value['token'])
    except (ValueError, TypeError, KeyError, AssertionError):
        raise Failure(503, '接收器配置未核验；只支持明确登记的自有回环测试服务。', 'capability_unverified') from None
    return value


def public_profile(value):
    return None if value is None else {k: value[k] for k in ['protocol', 'receiver_id', 'base_url']}


def no_duplicate_keys(pairs):
    value = {}
    for key, item in pairs:
        if key in value:
            raise ValueError('duplicate JSON key')
        value[key] = item
    return value


class ReceiverClient:
    def __init__(self, profile_file=None):
        self.profile_file = profile_file

    def descriptor(self):
        return public_profile(load_profile(self.profile_file))

    def request(self, delivery, query=False):
        config = load_profile(self.profile_file)
        if public_profile(config) != delivery['receiver']:
            raise Failure(409, '接收器登记已改变；未改用新的地址或接收方发送。', 'version_conflict')
        key, sha = delivery['event_key'], delivery['payload_sha256']
        headers = {'Authorization': 'Bearer ' + config['token'], 'X-AIEC-Receiver': '1',
            'X-AIEC-Payload-SHA256': sha}
        method = 'GET' if query else 'POST'
        path = '/v1/receipts/' + key if query else '/v1/messages'
        body = None if query else dict(protocol=PROTOCOL, receiver_id=config['receiver_id'],
            key=key, payload_sha256=sha, payload=delivery['payload'])
        try:
            with httpx.Client(trust_env=False, follow_redirects=False, timeout=2.0) as client:
                with client.stream(method, config['base_url'] + path, headers=headers, json=body) as response:
                    raw = bytearray()
                    for chunk in response.iter_bytes():
                        raw.extend(chunk)
                        if len(raw) > MAX_BODY:
                            raise ValueError('oversize receipt')
                    value = json.loads(bytes(raw), object_pairs_hook=no_duplicate_keys)
                    if (not isinstance(value, dict) or value.get('protocol') != PROTOCOL
                            or value.get('receiver_id') != config['receiver_id']
                            or value.get('key') != key or value.get('payload_sha256') != sha):
                        raise ValueError('unbound receipt')
                    if response.status_code == 200 and value.get('state') == 'accepted':
                        uuid.UUID(value['receipt_id'])
                        from .conditions import instant
                        instant(value['accepted_at'])
                        return dict(state='acknowledged', receipt=value)
                    if query and response.status_code == 200 and value.get('state') == 'not_received':
                        return dict(state='not_received', receipt=value)
                    if response.status_code == 422 and value.get('state') == 'rejected':
                        return dict(state='failed', receipt=value)
                    raise ValueError('unknown receipt state')
        except (httpx.HTTPError, ValueError, TypeError, KeyError):
            return dict(state='unknown', receipt=None, reason='response_not_verified_query_original_receipt')


def initialize(directory, port):
    directory = Path(directory)
    directory.mkdir(mode=0o700, parents=True, exist_ok=False)
    config = dict(protocol=PROTOCOL, receiver_id=uid(), base_url='http://127.0.0.1:' + str(port),
        token=secrets.token_urlsafe(32))
    path = directory / 'profile.json'
    with open(path, 'x', opener=lambda p, flags: os.open(p, flags, 0o600)) as stream:
        stream.write(encode(config))
    with sqlite3.connect(directory / 'receiver.sqlite3') as db:
        db.execute('CREATE TABLE receipts(key TEXT PRIMARY KEY,sha256 TEXT NOT NULL,payload TEXT NOT NULL,receipt TEXT NOT NULL)')
        db.execute('CREATE TABLE receiver_identity(id TEXT PRIMARY KEY)')
        db.execute('INSERT INTO receiver_identity VALUES(?)',(config['receiver_id'],))
    os.chmod(directory / 'receiver.sqlite3', 0o600)
    return path


def receiver_server(profile_file, handler_class=None):
    config = load_profile(profile_file)
    database = Path(profile_file).with_name('receiver.sqlite3')
    try:
        with sqlite3.connect(database.resolve().as_uri()+'?mode=ro',uri=True) as db:
            identities=[r[0] for r in db.execute('SELECT id FROM receiver_identity')]
        if identities != [config['receiver_id']]:raise ValueError('receiver identity mismatch')
    except (sqlite3.Error,ValueError):
        raise Failure(503,'接收器原库缺失或与配置身份不同；未新建空回执库。','capability_unverified') from None

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def send_json(self, status, value):
            raw = encode(value).encode()
            self.send_response(status)
            self.send_header('Content-Type', 'application/json')
            self.send_header('Content-Length', str(len(raw)))
            self.send_header('Cache-Control', 'no-store')
            self.send_header('X-Content-Type-Options', 'nosniff')
            self.end_headers()
            self.wfile.write(raw)

        def authorized(self):
            return (self.headers.get('Host') == urlsplit(config['base_url']).netloc
                and self.headers.get('X-AIEC-Receiver') == '1'
                and hmac.compare_digest(self.headers.get('Authorization', ''), 'Bearer ' + config['token']))

        def do_POST(self):
            if not self.authorized():
                self.send_json(403, dict(error='local_receiver_authorization_required'))
                return
            if self.path != '/v1/messages':
                self.send_json(404, dict(error='not_found'))
                return
            try:
                length = int(self.headers.get('Content-Length', '-1'))
                assert 0 < length <= MAX_BODY
                body = json.loads(self.rfile.read(length), object_pairs_hook=no_duplicate_keys)
                assert set(body) == {'protocol', 'receiver_id', 'key', 'payload_sha256', 'payload'}
                assert body['protocol'] == PROTOCOL and body['receiver_id'] == config['receiver_id']
                assert HEX.fullmatch(body['key']) and HEX.fullmatch(body['payload_sha256'])
                assert isinstance(body['payload'], dict) and digest(body['payload']) == body['payload_sha256']
                assert body['payload'].get('transport') == 'owned_loopback_test'
                assert body['payload'].get('purpose') == 'analytics' and body['payload'].get('new_cost') == 0
            except (ValueError, TypeError, AssertionError, KeyError):
                self.send_json(400, dict(error='invalid_test_payload'))
                return
            with sqlite3.connect(database, timeout=10) as db:
                db.execute('BEGIN IMMEDIATE')
                old = db.execute('SELECT sha256,receipt FROM receipts WHERE key=?', (body['key'],)).fetchone()
                if old:
                    if old[0] != body['payload_sha256']:
                        self.send_json(409, dict(error='idempotency_payload_conflict'))
                        return
                    receipt = json.loads(old[1])
                else:
                    receipt = dict(protocol=PROTOCOL, receiver_id=config['receiver_id'], key=body['key'],
                        payload_sha256=body['payload_sha256'], state='accepted', receipt_id=uid(),
                        accepted_at=now(), meaning='owned_test_receiver_persisted_not_vendor_or_consumer_delivery')
                    db.execute('INSERT INTO receipts VALUES(?,?,?,?)',
                        (body['key'], body['payload_sha256'], encode(body['payload']), encode(receipt)))
                db.commit()
            self.send_json(200, receipt)

        def do_GET(self):
            if not self.authorized():
                self.send_json(403, dict(error='local_receiver_authorization_required'))
                return
            key = self.path.removeprefix('/v1/receipts/')
            sha = self.headers.get('X-AIEC-Payload-SHA256', '')
            if self.path == '/v1/receipts/' + key and HEX.fullmatch(key) and HEX.fullmatch(sha):
                with sqlite3.connect(database, timeout=10) as db:
                    old = db.execute('SELECT sha256,receipt FROM receipts WHERE key=?', (key,)).fetchone()
                if old and old[0] != sha:
                    self.send_json(409, dict(error='idempotency_payload_conflict'))
                else:
                    value = json.loads(old[1]) if old else dict(protocol=PROTOCOL, receiver_id=config['receiver_id'],
                        key=key, payload_sha256=sha, state='not_received')
                    self.send_json(200, value)
                return
            self.send_json(404, dict(error='not_found'))

    server = ThreadingHTTPServer(('127.0.0.1', urlsplit(config['base_url']).port), handler_class(Handler) if handler_class else Handler)
    server.daemon_threads = True
    return server


def main():
    parser = argparse.ArgumentParser(description='Owned loopback-only fictional scenario test receiver')
    parser.add_argument('mode', choices=['init', 'serve'])
    parser.add_argument('--directory', type=Path)
    parser.add_argument('--port', type=int, default=8941)
    parser.add_argument('--profile-file', type=Path)
    args = parser.parse_args()
    if args.mode == 'init':
        if args.directory is None or not 1024 <= args.port <= 65535:
            parser.error('init requires a new private directory and port1024–65535')
        print(initialize(args.directory, args.port))
    else:
        if args.profile_file is None:
            parser.error('serve requires existing protected profile-file')
        server = receiver_server(args.profile_file)
        try:
            server.serve_forever(poll_interval=0.2)
        finally:
            server.server_close()


if __name__ == '__main__':
    main()
