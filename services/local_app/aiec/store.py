import contextlib
import hashlib
import json
import secrets
import sqlite3
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

FIXTURE_PATH = Path(__file__).resolve().parents[1] / 'fixtures/fictional-products.csv'
FIXTURE_SHA256 = hashlib.sha256(FIXTURE_PATH.read_bytes()).hexdigest()


def now():
    return datetime.now(timezone.utc).isoformat()


def uid():
    return str(uuid.uuid4())


def encode(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False)


def digest(value):
    return hashlib.sha256(value if isinstance(value, bytes) else encode(value).encode()).hexdigest()


class Failure(Exception):
    def __init__(self, status, detail, code='invalid_input'):
        self.status, self.detail, self.code = status, detail, code


def problem(error):
    return dict(type='urn:aiec:problem:' + error.code, title=error.code,
                status=error.status, code=error.code, detail=error.detail,
                request_id=uid(), retry='after_fix', fields=[])


class Store:
    """One durable transaction boundary for commands, jobs, versions and audit events."""
    def __init__(self, directory):
        directory = Path(directory)
        directory.mkdir(parents=True, exist_ok=True)
        self.path = directory / 'application.sqlite3'
        with self.connection() as db:
            db.executescript('''
                CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY,value TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS workspaces(id TEXT PRIMARY KEY,org TEXT NOT NULL,name TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS members(actor TEXT,workspace TEXT,active INTEGER NOT NULL,
                    PRIMARY KEY(actor,workspace));
                CREATE TABLE IF NOT EXISTS sessions(hash TEXT PRIMARY KEY,actor TEXT NOT NULL,expires REAL NOT NULL);
                CREATE TABLE IF NOT EXISTS objects(id TEXT PRIMARY KEY,workspace TEXT NOT NULL,kind TEXT NOT NULL,
                    body TEXT NOT NULL,content BLOB,created REAL NOT NULL);
                CREATE INDEX IF NOT EXISTS objects_scope ON objects(workspace,kind,created,id);
                CREATE TABLE IF NOT EXISTS origins(id TEXT PRIMARY KEY,origin TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS source_observations(id TEXT PRIMARY KEY,body TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS credential_bindings(id TEXT PRIMARY KEY,workspace TEXT NOT NULL,
                    path TEXT NOT NULL,authority TEXT NOT NULL,mapping TEXT NOT NULL,active INTEGER NOT NULL DEFAULT 1);
                CREATE TABLE IF NOT EXISTS connections(id TEXT PRIMARY KEY,workspace TEXT NOT NULL,
                    definition TEXT NOT NULL,body TEXT NOT NULL,verified_definition TEXT,last_dataset TEXT);
                CREATE TABLE IF NOT EXISTS commands(workspace TEXT,actor TEXT,operation TEXT,key TEXT,
                    fingerprint TEXT NOT NULL,status INTEGER NOT NULL,reply TEXT NOT NULL,
                    PRIMARY KEY(workspace,actor,operation,key));
                CREATE TABLE IF NOT EXISTS jobs(id TEXT PRIMARY KEY,workspace TEXT NOT NULL,actor TEXT NOT NULL,
                    body TEXT NOT NULL,input TEXT NOT NULL,result TEXT,owner TEXT,lease REAL NOT NULL DEFAULT 0,
                    epoch INTEGER NOT NULL DEFAULT 0,created REAL NOT NULL);
                CREATE TABLE IF NOT EXISTS pages(id TEXT PRIMARY KEY,workspace TEXT NOT NULL,actor TEXT NOT NULL,
                    scope TEXT NOT NULL,items TEXT NOT NULL,version TEXT NOT NULL,expires REAL NOT NULL);
                CREATE TABLE IF NOT EXISTS audit(id INTEGER PRIMARY KEY,at TEXT,actor TEXT,workspace TEXT,
                    event TEXT,target TEXT);
                CREATE TABLE IF NOT EXISTS profile_plans(id TEXT PRIMARY KEY,workspace TEXT NOT NULL,
                    actor TEXT NOT NULL,body TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS profile_occurrences(job TEXT PRIMARY KEY,plan TEXT NOT NULL,
                    generation INTEGER NOT NULL,slot TEXT NOT NULL,attempt INTEGER NOT NULL,body TEXT NOT NULL,
                    UNIQUE(plan,generation,slot,attempt));
                CREATE TABLE IF NOT EXISTS audiences(workspace TEXT NOT NULL,id TEXT NOT NULL,body TEXT NOT NULL,
                    PRIMARY KEY(workspace,id));
                CREATE TABLE IF NOT EXISTS image_authorizations(workspace TEXT NOT NULL,context TEXT NOT NULL,body TEXT NOT NULL,
                    PRIMARY KEY(workspace,context));
                CREATE TABLE IF NOT EXISTS templates(workspace TEXT NOT NULL,id TEXT NOT NULL,body TEXT NOT NULL,
                    PRIMARY KEY(workspace,id));
                CREATE TABLE IF NOT EXISTS policy_heads(workspace TEXT NOT NULL,id TEXT NOT NULL,body TEXT NOT NULL,
                    PRIMARY KEY(workspace,id));
                CREATE TABLE IF NOT EXISTS policy_versions(workspace TEXT NOT NULL,policy TEXT NOT NULL,
                    sequence INTEGER NOT NULL,object_id TEXT NOT NULL,
                    PRIMARY KEY(workspace,policy,sequence),UNIQUE(workspace,object_id));
            ''')
        with self.transaction() as db:
            if not db.execute("SELECT 1 FROM settings WHERE key='context'").fetchone():
                actor = uid()
                contexts = [dict(id=uid(), org=uid(), name='本地测试经营空间'),
                            dict(id=uid(), org=uid(), name='第二测试经营空间')]
                for workspace in contexts:
                    db.execute('INSERT INTO workspaces VALUES(?,?,?)', tuple(workspace.values()))
                    db.execute('INSERT INTO members VALUES(?,?,1)', (actor, workspace['id']))
                db.execute('INSERT INTO settings VALUES(?,?)', ('context', encode(dict(actor=actor, workspaces=contexts))))
                policy = dict(mode='local_test_data_only', purpose='analytics', persistent=True,
                              authorization='user-approved-local-application-20261030')
                for workspace in contexts:
                    self.put(db, workspace['id'], 'authority', policy)
            # Existing local fixture data predates origin sidecars. Recover by trusted byte digest,
            # never infer that an arbitrary upload is fictional or a platform observation.
            for row in db.execute('SELECT * FROM objects WHERE id NOT IN (SELECT id FROM origins) ORDER BY created,id').fetchall():
                value = json.loads(row['body'])
                origin = 'first_party'
                if row['kind'] == 'artifact' and value['media_type'] == 'text/csv':
                    origin = self.upload_origin(row['content'])
                elif row['kind'] == 'dataset':
                    first = value['snapshot']['input_versions'][0]
                    origin = self.origin(db, row['workspace'], first['id'])
                db.execute('INSERT INTO origins VALUES(?,?)', (row['id'], origin))
        from .access import PolicyAccess
        PolicyAccess(self).initialize()

    @contextlib.contextmanager
    def connection(self):
        db = sqlite3.connect(self.path, timeout=10, isolation_level=None)
        db.row_factory = sqlite3.Row
        db.execute('PRAGMA foreign_keys=ON')
        db.execute('PRAGMA busy_timeout=10000')
        try:
            yield db
        finally:
            db.close()

    @contextlib.contextmanager
    def transaction(self):
        with self.connection() as db:
            db.execute('BEGIN IMMEDIATE')
            try:
                yield db
                db.commit()
            except BaseException:
                db.rollback()
                raise

    def context(self, db):
        return json.loads(db.execute("SELECT value FROM settings WHERE key='context'").fetchone()[0])

    def session(self):
        token = secrets.token_urlsafe(32)
        with self.transaction() as db:
            context = self.context(db)
            visible = {row['id'] for row in db.execute(
                'SELECT w.id FROM members m JOIN workspaces w ON w.id=m.workspace '
                'JOIN organization_members o ON o.org=w.org AND o.actor=m.actor '
                'WHERE m.actor=? AND m.active=1 AND o.active=1', (context['actor'],))}
            workspaces = [w for w in context['workspaces'] if w['id'] in visible]
            if not workspaces:
                raise Failure(403, '当前本地操作人没有可用经营空间。', 'policy_unconfirmed')
            db.execute('DELETE FROM sessions WHERE expires<?', (time.time(),))
            db.execute('INSERT INTO sessions VALUES(?,?,?)', (digest(token.encode()), context['actor'], time.time() + 28800))
        return dict(token=token, workspaces=workspaces, mode='local_test_data_only')

    def actor(self, db, token):
        row = db.execute('SELECT actor FROM sessions WHERE hash=? AND expires>?',
                         (digest(token.encode()), time.time())).fetchone()
        if not row:
            raise Failure(401, '本地会话已失效，请重新连接。', 'unauthenticated')
        return row['actor']

    def authorize(self, db, actor, workspace):
        if not db.execute('SELECT 1 FROM members m JOIN workspaces w ON w.id=m.workspace JOIN organization_members o ON o.org=w.org AND o.actor=m.actor WHERE m.actor=? AND m.workspace=? AND m.active=1 AND o.active=1',
                          (actor, workspace)).fetchone():
            raise Failure(404, '经营空间或对象不可访问。', 'not_found')

    def audit(self, db, actor, workspace, event, target):
        db.execute('INSERT INTO audit(at,actor,workspace,event,target) VALUES(?,?,?,?,?)',
                   (now(), actor, workspace, event, target))

    def put(self, db, workspace, kind, body, content=None, origin='first_party', revision=1):
        ref = dict(id=uid(), revision=revision, sha256=digest(content if content is not None else body))
        value = dict(body, version=ref)
        db.execute('INSERT INTO objects VALUES(?,?,?,?,?,?)',
                   (ref['id'], workspace, kind, encode(value), content, time.time()))
        db.execute('INSERT INTO origins VALUES(?,?)', (ref['id'], origin))
        return value

    @staticmethod
    def upload_origin(content):
        return 'fictional' if digest(content) == FIXTURE_SHA256 else 'unverified_upload'

    def origin(self, db, workspace, identifier):
        row = db.execute('SELECT origin FROM origins JOIN objects USING(id) WHERE id=? AND workspace=?',
                         (identifier, workspace)).fetchone()
        if not row:
            raise Failure(409, '来源分类尚未核验，请重新登记测试文件。', 'source_stale')
        return row['origin']

    def object(self, db, workspace, identifier, kind=None, version=None):
        row = db.execute('SELECT * FROM objects WHERE workspace=? AND id=?', (workspace, identifier)).fetchone()
        if not row or kind and row['kind'] != kind:
            raise Failure(404, '对象不可访问。', 'not_found')
        data = json.loads(row['body'])
        if version is not None and data['version'] != version:
            raise Failure(409, '引用版本或内容摘要已不匹配。', 'version_conflict')
        return data, row['content']

    def command(self, token, workspace, operation, key, payload, action, precheck=None, *, audit_target=None):
        if not key or len(key) > 200:
            raise Failure(422, '需要不超过200字符的Idempotency-Key。')
        fingerprint = digest(payload)
        with self.transaction() as db:
            actor = self.actor(db, token)
            self.authorize(db, actor, workspace)
            if precheck:precheck(db,actor)
            old = db.execute('SELECT * FROM commands WHERE workspace=? AND actor=? AND operation=? AND key=?',
                             (workspace, actor, operation, key)).fetchone()
            if old:
                if old['fingerprint'] != fingerprint:
                    raise Failure(409, '相同提交标识对应的内容已改变。', 'idempotency_conflict')
                return old['status'], json.loads(old['reply'])
            status, reply = action(db, actor)
            db.execute('INSERT INTO commands VALUES(?,?,?,?,?,?,?)',
                       (workspace, actor, operation, key, fingerprint, status, encode(reply)))
            if audit_target:
                target = audit_target(reply)
            elif operation.startswith('cancelJob:'):
                target = reply['job_id']
            else:
                target = reply.get('id', reply.get('version', {}).get('id', ''))
            self.audit(db, actor, workspace, operation, target)
            return status, reply

    def new_job(self, db, actor, workspace, operation, payload, refs, retry_of=None):
        job = dict(id=uid(), workspace_id=workspace, operation_id=operation, state='queued',
                   input_versions=refs, created_at=now(), finished_at=None, cancel_requested=False,
                   output_version=None, problems=[], revision=1, retry_of=retry_of)
        db.execute('INSERT INTO jobs(id,workspace,actor,body,input,created) VALUES(?,?,?,?,?,?)',
                   (job['id'], workspace, actor, encode(job), encode(payload), time.time()))
        return job

    def job(self, db, workspace, identifier):
        row = db.execute('SELECT * FROM jobs WHERE workspace=? AND id=?', (workspace, identifier)).fetchone()
        if not row:
            raise Failure(404, '任务不可访问。', 'not_found')
        return row, json.loads(row['body'])

    def page(self, db, actor, workspace, scope, items, version, limit, cursor):
        epoch=db.execute('SELECT revision FROM access_epochs WHERE actor=? AND workspace=?',(actor,workspace)).fetchone()
        if not epoch:raise Failure(409,'分页访问依据尚未核验，请重新连接。','version_conflict')
        scope=encode(dict(query=scope,access_epoch=epoch[0]))
        if cursor:
            row = db.execute('SELECT * FROM pages WHERE id=? AND workspace=? AND actor=? AND scope=? AND expires>?',
                             (cursor, workspace, actor, scope, time.time())).fetchone()
            if not row:
                raise Failure(409, '分页已过期或查询范围已改变，请刷新列表。', 'version_conflict')
            items, version = json.loads(row['items']), json.loads(row['version'])
        token = None
        if len(items) > limit:
            token = uid()
            db.execute('DELETE FROM pages WHERE expires<?', (time.time(),))
            db.execute('INSERT INTO pages VALUES(?,?,?,?,?,?,?)',
                       (token, workspace, actor, scope, encode(items[limit:]), encode(version), time.time() + 1800))
        return dict(items=items[:limit], page=dict(next_cursor=token, snapshot_version=version, has_more=token is not None))
